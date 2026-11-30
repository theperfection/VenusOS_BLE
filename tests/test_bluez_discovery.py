import asyncio
import signal
import unittest
from unittest.mock import Mock, patch

import dbus

from victron_ble_mqtt_gateway.bluez_scanner import ADAPTER_IFACE, BluezVictronScanner


class BluezDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.glib = self.enter_patch("victron_ble_mqtt_gateway.bluez_scanner.GLib")
        self.glib.idle_add.return_value = 11
        self.glib.timeout_add_seconds.return_value = 12
        self.scanner = BluezVictronScanner([], Mock())
        self.scanner.adapter = Mock()
        self.scanner.bus = Mock()

    def enter_patch(self, target):
        patcher = patch(target)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def attempt(self):
        self.scanner._attempt_discovery()
        filters = self.scanner.adapter.SetDiscoveryFilter.call_args
        self.assertEqual(filters.args[0], {"Transport": "le", "DuplicateData": True})
        filters.kwargs["reply_handler"]()
        return self.scanner.adapter.StartDiscovery.call_args.kwargs

    def test_not_ready_retries_with_bounded_backoff_and_recovers(self):
        for delay in (1, 2, 4, 8, 16, 32, 60, 60):
            discovery = self.attempt()
            discovery["error_handler"](dbus.DBusException(name="org.bluez.Error.NotReady"))
            self.glib.timeout_add_seconds.assert_called_with(delay, self.scanner._attempt_discovery)
        self.attempt()["reply_handler"]()
        self.scanner.adapter.StopDiscovery.assert_not_called()
        self.scanner._properties_changed(ADAPTER_IFACE, {"Powered": False}, [], self.scanner.adapter_path)
        self.glib.idle_add.assert_called_once_with(self.scanner._attempt_discovery)
        self.attempt()["error_handler"](dbus.DBusException(name="org.bluez.Error.NotReady"))
        self.glib.timeout_add_seconds.assert_called_with(1, self.scanner._attempt_discovery)

    def test_filter_can_recover_after_discovery_starts(self):
        self.scanner._attempt_discovery()
        callbacks = self.scanner.adapter.SetDiscoveryFilter.call_args.kwargs
        callbacks["error_handler"](dbus.DBusException(name="org.bluez.Error.Failed"))
        self.scanner.adapter.StartDiscovery.call_args.kwargs["reply_handler"]()
        self.glib.timeout_add_seconds.assert_called_once_with(1, self.scanner._attempt_discovery)
        self.scanner._attempt_discovery()
        callbacks = self.scanner.adapter.SetDiscoveryFilter.call_args.kwargs
        callbacks["error_handler"](dbus.DBusException(name="org.bluez.Error.NotReady"))
        self.glib.timeout_add_seconds.assert_called_with(2, self.scanner._attempt_discovery)
        self.scanner._attempt_discovery()
        self.scanner.adapter.SetDiscoveryFilter.call_args.kwargs["reply_handler"]()
        self.scanner.adapter.StartDiscovery.assert_called_once()
        self.assertEqual(self.glib.timeout_add_seconds.call_count, 2)

    def test_unknown_filter_method_still_allows_discovery(self):
        self.scanner._attempt_discovery()
        callbacks = self.scanner.adapter.SetDiscoveryFilter.call_args.kwargs
        callbacks["error_handler"](dbus.DBusException(name="org.freedesktop.DBus.Error.UnknownMethod"))
        self.scanner.adapter.StartDiscovery.call_args.kwargs["reply_handler"]()
        self.glib.timeout_add_seconds.assert_not_called()

    def test_in_progress_releases_only_own_request_then_retries(self):
        self.attempt()["error_handler"](dbus.DBusException(name="org.bluez.Error.InProgress"))
        self.glib.timeout_add_seconds.assert_not_called()
        self.scanner.adapter.StopDiscovery.call_args.kwargs["reply_handler"]()
        self.glib.timeout_add_seconds.assert_called_once_with(1, self.scanner._attempt_discovery)

    def test_name_owner_change_reprobes_and_ignores_prior_reply(self):
        old_callbacks = self.attempt()
        self.scanner._owner_changed("org.bluez", ":1.1", ":1.2")
        old_callbacks["error_handler"](dbus.DBusException(name="org.bluez.Error.NotReady"))
        self.glib.timeout_add_seconds.assert_not_called()
        self.glib.idle_add.assert_called_once_with(self.scanner._attempt_discovery)

    def test_shutdown_cancels_retry_and_closes_private_bus(self):
        bus = self.scanner.bus
        self.scanner.mainloop = Mock()
        self.scanner.signal_sources = [13, 14]
        callbacks = self.attempt()
        callbacks["error_handler"](dbus.DBusException(name="org.bluez.Error.NotReady"))
        self.scanner._quit_on_signal(signal.SIGTERM)
        self.scanner.mainloop.quit.assert_called_once()
        self.glib.source_remove.assert_called_once_with(12)
        callbacks["reply_handler"]()
        asyncio.run(self.scanner.stop())
        bus.close.assert_called_once()
        self.scanner.adapter.StopDiscovery.assert_not_called()
        self.assertEqual([call.args[0] for call in self.glib.source_remove.call_args_list], [12, 13, 14])

    def test_shutdown_during_filter_prevents_start_discovery(self):
        self.scanner._attempt_discovery()
        callbacks = self.scanner.adapter.SetDiscoveryFilter.call_args.kwargs
        self.scanner._quit_on_signal(signal.SIGINT)
        callbacks["reply_handler"]()
        self.scanner.adapter.StartDiscovery.assert_not_called()
