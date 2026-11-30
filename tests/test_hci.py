import asyncio
import ctypes
import errno
import os
import socket
import struct
import unittest
from unittest.mock import Mock, patch

from hci_fixtures import (
    ADDRESS, COMPANY_ID, OTHER_ADDRESS, advertising_event, charger_readout,
    extended_report, legacy_report, manufacturer_element,
)
from test_venus_charger import make_charger_config

from victron_ble_mqtt_gateway.hci import HCI_EVENT_FILTER, manufacturer_data, open_raw_socket, parse_advertising_event
from victron_ble_mqtt_gateway.hci_scanner import HciVictronScanner


class HciEventTest(unittest.TestCase):
    def test_legacy_batch_and_rssi_unavailable(self):
        first = manufacturer_element(charger_readout())
        second = manufacturer_element(b"other data", company_id=0xFFFF)
        reports = parse_advertising_event(advertising_event(
            legacy_report(first), legacy_report(second, OTHER_ADDRESS, 127),
        ))
        self.assertEqual([(report.address, report.rssi, report.data) for report in reports],
                         [(ADDRESS, -60, first), (OTHER_ADDRESS, None, second)])
        self.assertIsNone(manufacturer_data(reports[1].data, COMPANY_ID))

    def test_extended_batch_ignores_anonymous_report_and_keeps_complete_entries(self):
        element = manufacturer_element(charger_readout())
        reports = parse_advertising_event(advertising_event(
            extended_report(element, address_type=0xFF),
            extended_report(element, address=OTHER_ADDRESS, status=2),
            extended_report(element, address_type=2), subevent=0x0D,
        ))
        self.assertEqual([(report.address, report.data_status, report.rssi) for report in reports],
                         [(OTHER_ADDRESS, 2, -59), (ADDRESS, 0, -59)])

    def test_wrong_event_lengths_and_short_second_reports_are_rejected(self):
        for subevent, generate in ((2, legacy_report), (0x0D, extended_report)):
            report = generate(manufacturer_element(charger_readout()))
            packet = advertising_event(report, subevent=subevent)
            for malformed in (packet[:-1], packet + b"\0", advertising_event(report, report[:-1], subevent=subevent),
                              advertising_event(report, subevent=0x10)):
                with self.subTest(subevent=subevent, size=len(malformed)):
                    self.assertEqual(parse_advertising_event(malformed), [])

    def test_manufacturer_ad_structure_is_strict_and_ignores_other_types(self):
        raw = charger_readout()
        valid = bytes((2, 1, 6)) + manufacturer_element(b"other", 0xFFFF) + manufacturer_element(raw)
        self.assertEqual(manufacturer_data(valid + bytes(2), COMPANY_ID), raw)
        for malformed in (valid[:-1], valid + b"\x03\xff\xe1", valid + b"\x00\x01", b"\x01\xff"):
            self.assertIsNone(manufacturer_data(malformed, COMPANY_ID))


class HciSocketTest(unittest.TestCase):
    @patch("victron_ble_mqtt_gateway.hci.ctypes.CDLL")
    def test_socket_bind_filter_and_failure_cleanup(self, load_libc):
        libc = load_libc.return_value
        libc.socket.return_value = 17
        libc.bind.return_value = libc.setsockopt.return_value = libc.getsockopt.return_value = 0

        def filter_readback(descriptor, level, option, buffer, size):
            ctypes.memmove(buffer, HCI_EVENT_FILTER, len(HCI_EVENT_FILTER))
            return 0

        libc.getsockopt.side_effect = filter_readback
        self.assertEqual(open_raw_socket(2), 17)
        libc.socket.assert_called_once_with(31, socket.SOCK_RAW | socket.SOCK_NONBLOCK | socket.SOCK_CLOEXEC, 1)
        libc.bind.assert_called_once_with(17, struct.pack("=HHH", 31, 2, 0), 6)
        libc.setsockopt.assert_called_once_with(17, 0, 2, HCI_EVENT_FILTER, len(HCI_EVENT_FILTER))
        with patch("victron_ble_mqtt_gateway.hci.os.close") as close:
            libc.getsockopt.side_effect = None  # Kernel masked out the LE Meta event.
            with self.assertRaises(PermissionError):
                open_raw_socket(2)
            libc.bind.return_value = -1
            with patch("victron_ble_mqtt_gateway.hci.ctypes.get_errno", return_value=errno.ENODEV):
                with self.assertRaises(OSError) as failure:
                    open_raw_socket(2)
            self.assertEqual(failure.exception.errno, errno.ENODEV)
            self.assertEqual([call.args for call in close.call_args_list], [(17,), (17,)])


class HciReceptionTest(unittest.TestCase):
    def setUp(self):
        self.bridge = Mock()
        self.scanner = HciVictronScanner(make_charger_config().devices, self.bridge, "hci2")

    def test_authorized_encrypted_duplicates_and_parse_failures(self):
        raw = charger_readout()
        encoded = manufacturer_element(raw)
        self.scanner._handle_event(advertising_event(
            legacy_report(encoded, OTHER_ADDRESS),
            legacy_report(manufacturer_element(raw, 0xFFFF)),
            legacy_report(manufacturer_element(b"\x11" + raw[1:])),
        ))
        self.bridge.publish_reading.assert_not_called()
        self.scanner._handle_event(advertising_event(legacy_report(encoded), legacy_report(encoded)))
        calls = self.bridge.publish_reading.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0].kwargs["payload"]["output_voltage1"], 12.8)
        self.assertEqual(calls[0].kwargs["payload"]["output_current1"], 2.5)
        wrong_key_hint = raw[:7] + bytes([255]) + raw[8:]
        with self.assertLogs("victron_ble_mqtt_gateway.advertisements"):
            self.scanner._handle_event(advertising_event(legacy_report(manufacturer_element(wrong_key_hint))))
        self.assertEqual(self.bridge.publish_reading.call_count, 2)

    def test_extended_fragments_and_truncation_do_not_publish_even_with_plausible_tail(self):
        element = manufacturer_element(charger_readout())
        self.scanner._handle_event(advertising_event(
            extended_report(element, status=1), extended_report(element),
            extended_report(element, status=2), extended_report(element, status=3), subevent=0x0D,
        ))
        self.bridge.publish_reading.assert_not_called()
        self.scanner._handle_event(advertising_event(extended_report(element), subevent=0x0D))
        self.bridge.publish_reading.assert_called_once()

    @patch("victron_ble_mqtt_gateway.hci_scanner.GLib")
    @patch("victron_ble_mqtt_gateway.hci_scanner.list_controllers")
    @patch("victron_ble_mqtt_gateway.hci_scanner.open_raw_socket")
    def test_wait_for_requested_adapter_and_recover_from_loss_and_scan_silence(self, open_socket, controllers, glib):
        controllers.return_value = [1]
        glib.io_add_watch.return_value = 17
        glib.IO_IN, glib.IO_ERR, glib.IO_HUP, glib.IO_NVAL = 1, 8, 16, 32
        scanner = self.scanner
        scanner._refresh_controller()
        open_socket.assert_not_called()
        controllers.return_value = [1, 2]
        reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        replacement_reader, replacement_writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with reader, writer, replacement_reader, replacement_writer:
            reader.setblocking(False)
            replacement_reader.setblocking(False)
            first_fd = reader.detach()
            open_socket.return_value = first_fd
            scanner._refresh_controller()
            self.addCleanup(lambda: asyncio.run(scanner.stop()))
            open_socket.assert_called_once_with(2)
            with patch("victron_ble_mqtt_gateway.hci_scanner.time.monotonic", return_value=scanner.last_report + 61):
                with self.assertLogs("victron_ble_mqtt_gateway.hci_scanner") as silence:
                    scanner._refresh_controller()
                self.assertIn("waiting for an external scan", silence.output[0])
            open_socket.assert_called_once()
            payload = advertising_event(legacy_report(manufacturer_element(charger_readout())))
            writer.send(payload)
            self.assertTrue(scanner._read_events(first_fd, glib.IO_IN))
            self.assertFalse(scanner.warned_silence)
            self.bridge.publish_reading.assert_called_once()
            self.assertFalse(scanner._read_events(first_fd, glib.IO_HUP))
            with self.assertRaises(OSError):
                os.fstat(first_fd)
            controllers.return_value = []
            scanner._refresh_controller()
            self.assertIsNone(scanner.descriptor)
            controllers.return_value = [2]
            open_socket.return_value = replacement_reader.detach()
            scanner._refresh_controller()
            replacement_writer.send(payload)
            self.assertTrue(scanner._read_events(scanner.descriptor, glib.IO_IN))
            self.assertEqual(self.bridge.publish_reading.call_count, 2)
            last_fd = scanner.descriptor
            asyncio.run(scanner.stop())
            glib.source_remove.assert_called_once_with(17)
            with self.assertRaises(OSError):
                os.fstat(last_fd)

    @patch("victron_ble_mqtt_gateway.hci_scanner.open_raw_socket")
    @patch("victron_ble_mqtt_gateway.hci_scanner.list_controllers", return_value=[0, 2, 5])
    def test_auto_uses_first_available_then_stays_on_one_controller(self, controllers, open_socket):
        reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with reader, writer:
            open_socket.side_effect = [OSError(errno.ENODEV, "unavailable"), reader.detach()]
            scanner = HciVictronScanner([], self.bridge)
            self.addCleanup(lambda: asyncio.run(scanner.stop()))
            scanner._refresh_controller()
            self.assertEqual(scanner.controller, 2)
            scanner._refresh_controller()
            self.assertEqual([call.args for call in open_socket.call_args_list], [(0,), (2,)])
