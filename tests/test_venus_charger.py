import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from victron_ble_mqtt_gateway.bluez_scanner import BluezVictronScanner, VICTRON_COMPANY_ID
from victron_ble_mqtt_gateway.config import (
    AppConfig, BridgeConfig, DeviceConfig, InfluxConfig, MqttConfig, VenusDbusConfig,
)
from victron_ble_mqtt_gateway.venus_dbus import CHARGER_DYNAMIC_PATHS, VenusDbusBridge


class FakeService(dict):
    def __init__(self, name, bus, register):
        super().__init__()
        self.name = name
        self.initial_registration = register
        self.registered_paths = None

    def add_path(self, path, value):
        self[path] = value

    def register(self):
        self.registered_paths = set(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def make_charger_config():
    device = DeviceConfig(
        id="test_charger",
        name="Test Charger",
        address="02:00:00:00:00:01",
        advertisement_key=bytes(range(16)).hex(),
        device_type="smartcharger",
    )
    return AppConfig(
        MqttConfig(), InfluxConfig(), VenusDbusConfig(connected_timeout_seconds=10),
        BridgeConfig(), [device],
    )


class ChargerBridgeTest(unittest.TestCase):
    def setUp(self):
        self.config = make_charger_config()
        self.address = self.config.devices[0].normalized_address
        self.bridge = VenusDbusBridge(self.config)
        self.bridge.GLib = Mock()
        self.bridge.dbus = Mock()
        self.bridge.VeDbusService = FakeService
        with patch.object(self.bridge, "_load_venus_modules"):
            self.bridge.connect()
        self.service = self.bridge.services_by_address[self.address]
        self.addCleanup(self.bridge.close)

    def publish(self, **payload):
        self.bridge.publish_reading(self.address, None, None, payload)

    def test_register_after_exporting_complete_read_only_charger(self):
        self.assertEqual(len(self.bridge.services_by_address), 1)
        self.assertTrue(self.service.name.startswith("com.victronenergy.charger."))
        self.assertFalse(self.service.initial_registration)
        self.assertIn("/DeviceInstance", self.service.registered_paths)
        self.assertTrue(set(CHARGER_DYNAMIC_PATHS).issubset(self.service.registered_paths))
        self.assertNotIn("/Mode", self.service)
        self.assertNotIn("/Dc/0/Temperature", self.service)
        self.assertNotIn("/Ac/In/L1/P", self.service)

    def test_real_zero_and_calculated_power_remain_numeric(self):
        self.publish(charge_state=0, charger_error="no_error", output_voltage1=12.8,
                     output_current1=2.5, output_voltage3=12.7, ac_current=0,
                     temperature=29)
        self.assertIs(type(self.service["/State"]), int)
        self.assertEqual(self.service["/State"], 0)
        self.assertIs(type(self.service["/ErrorCode"]), int)
        self.assertEqual(self.service["/ErrorCode"], 0)
        self.assertEqual(self.service["/Dc/0/Power"], 32.0)
        self.assertEqual(self.service["/Ac/In/L1/I"], 0.0)
        self.assertEqual(self.service["/Ac/In/1/Current"], 0.0)
        self.assertEqual(self.service["/Temperature"], 29.0)
        self.assertIsNone(self.service["/Dc/2/Power"])
        self.assertEqual(self.service["/NrOfOutputs"], 3)

    def test_missing_fields_clear_old_values_and_outputs(self):
        self.publish(charge_state="bulk", charger_error="no_error", output_voltage2=12,
                     output_current2=1, temperature=22, ac_current=2)
        self.publish(output_voltage1=12.5)
        self.assertEqual(self.service["/NrOfOutputs"], 1)
        self.assertEqual(self.service["/Connected"], 1)
        for path in ("/State", "/ErrorCode", "/Temperature", "/Ac/In/L1/I",
                     "/Dc/0/Power", "/Dc/1/Voltage", "/Dc/1/Current", "/Dc/1/Power"):
            self.assertIsNone(self.service[path], path)

    def test_timeout_invalidates_every_dynamic_value_and_recovery_repopulates(self):
        readings = dict(charge_state="repeated_absorption", charger_error="no_error",
                        temperature=22, ac_current=1, output_voltage1=14.4,
                        output_current1=3, output_voltage2=14.4, output_current2=2,
                        output_voltage3=14.4, output_current3=1)
        with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=100):
            self.publish(**readings)
        with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=109):
            self.bridge._check_connected_timeouts()
        self.assertEqual(self.service["/Connected"], 1)
        with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=110):
            self.bridge._check_connected_timeouts()
        self.assertEqual(self.service["/Connected"], 0)
        self.assertTrue(all(self.service[path] is None for path in CHARGER_DYNAMIC_PATHS))
        self.publish(**readings)
        self.assertEqual(self.service["/Connected"], 1)
        self.assertEqual(self.service["/State"], 246)
        self.assertEqual(self.service["/Dc/0/Power"], 43.2)

    def test_timeout_preserves_fork_invalidation_for_other_device_types(self):
        examples = {
            "battery": ({"voltage": 12.5, "current": 1.0}, "/Dc/0/Current"),
            "smartsolar": ({"battery_voltage": 12.5, "battery_charging_current": 2.0}, "/Dc/0/Current"),
            "orion_xs": ({"input_voltage": 12.5, "input_current": 3.0}, "/Dc/In/I"),
        }
        for device_type, (readings, measured_path) in examples.items():
            with self.subTest(device_type=device_type):
                device = replace(self.config.devices[0], device_type=device_type)
                bridge = VenusDbusBridge(replace(self.config, devices=[device]))
                bridge.GLib, bridge.dbus = Mock(), Mock()
                bridge.VeDbusService = FakeService
                with patch.object(bridge, "_load_venus_modules"):
                    bridge.connect()
                self.addCleanup(bridge.close)
                service = bridge.services_by_address[self.address]
                with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=100):
                    bridge.publish_reading(self.address, None, None, readings)
                self.assertIsNotNone(service[measured_path])
                with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=110):
                    bridge._check_connected_timeouts()
                self.assertEqual(service["/Connected"], 0)
                self.assertIsNone(service[measured_path])

    def test_live_partial_snapshots_clear_derived_and_missing_values(self):
        examples = {
            "battery": (
                {"voltage": 12.5, "current": 1, "soc": 90},
                {"voltage": 12.5},
                ("/Dc/0/Current", "/Dc/0/Power", "/Soc"),
            ),
            "smartsolar": (
                {"battery_voltage": 12.5, "battery_charging_current": 2, "yield_today": 100, "charge_state": "bulk"},
                {"battery_voltage": 12.5, "charge_state": 0},
                ("/Dc/0/Current", "/Dc/0/Power", "/Yield/User", "/History/Daily/0/Yield"),
            ),
            "orion_xs": (
                {"input_voltage": 12.5, "input_current": 3, "off_reason": 129, "charge_state": "bulk"},
                {"input_voltage": 12.5, "charge_state": 0},
                ("/Dc/In/I", "/Dc/In/P", "/DeviceOffReason"),
            ),
        }
        for device_type, (complete, partial, stale_paths) in examples.items():
            with self.subTest(device_type=device_type):
                device = replace(self.config.devices[0], device_type=device_type)
                bridge = VenusDbusBridge(replace(self.config, devices=[device]))
                bridge.GLib, bridge.dbus = Mock(), Mock()
                bridge.VeDbusService = FakeService
                with patch.object(bridge, "_load_venus_modules"):
                    bridge.connect()
                self.addCleanup(bridge.close)
                service = bridge.services_by_address[self.address]
                bridge.publish_reading(self.address, None, None, complete)
                self.assertTrue(all(service[path] is not None for path in stale_paths))
                bridge.publish_reading(self.address, None, None, partial)
                self.assertEqual(service["/Connected"], 1)
                self.assertTrue(all(service[path] is None for path in stale_paths))
                if "/State" in service:
                    self.assertEqual(service["/State"], 0)

    def test_duplicate_reading_refreshes_expiry_without_adding_power(self):
        readings = {"output_voltage1": 12.8, "output_current1": 2.5}
        for timestamp in (100, 109):
            with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=timestamp):
                self.publish(**readings)
        with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=110):
            self.bridge._check_connected_timeouts()
        self.assertEqual(self.service["/Connected"], 1)
        self.assertEqual(self.service["/Dc/0/Power"], 32)
        with patch("victron_ble_mqtt_gateway.venus_dbus.time.monotonic", return_value=119):
            self.bridge._check_connected_timeouts()
        self.assertEqual(self.service["/Connected"], 0)
        self.publish(**readings)
        self.assertEqual(self.service["/Dc/0/Power"], 32)


class BluezScannerTest(unittest.TestCase):
    def test_repeated_events_are_accepted_only_from_configured_adapter_and_address(self):
        config = make_charger_config()
        bridge = Mock()
        scanner = BluezVictronScanner(config.devices, bridge)
        scanner.readings._get_device = Mock()
        scanner.readings._get_device.return_value.parse.return_value = {"output_voltage1": 12.5}
        props = {"ManufacturerData": {VICTRON_COMPANY_ID: bytes([16, 1, 2, 3])}}
        device_suffix = config.devices[0].address.replace(":", "_")
        scanner._handle_device(f"/org/bluez/hci1/dev_{device_suffix}", props)
        scanner._handle_device("/org/bluez/hci0/dev_02_00_00_00_00_02", props)
        bridge.publish_reading.assert_not_called()
        for _ in range(2):
            scanner._handle_device(f"/org/bluez/hci0/dev_{device_suffix}", props)
        scanner._handle_device(f"/org/bluez/hci0/dev_{device_suffix}", {"RSSI": -50})
        self.assertEqual(bridge.publish_reading.call_count, 2)

    def test_failed_parse_cannot_publish_or_log_encrypted_frame(self):
        config = make_charger_config()
        bridge = Mock()
        scanner = BluezVictronScanner(config.devices, bridge)
        scanner.readings._get_device = Mock(side_effect=ValueError("private text"))
        device_suffix = config.devices[0].address.replace(":", "_")
        raw_frame = bytes([16, 123, 45, 67])
        with self.assertLogs("victron_ble_mqtt_gateway.advertisements") as log_output:
            scanner._handle_device(
                f"/org/bluez/hci0/dev_{device_suffix}",
                {"ManufacturerData": {VICTRON_COMPANY_ID: raw_frame}},
            )
        self.assertNotIn(raw_frame.hex(), log_output.output[0])
        self.assertNotIn("private text", log_output.output[0])
        bridge.publish_reading.assert_not_called()
