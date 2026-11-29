import importlib.util
import unittest
from unittest.mock import AsyncMock, Mock, patch

from hci_fixtures import ADDRESS, COMPANY_ID, charger_readout
from test_venus_charger import make_charger_config


@unittest.skipUnless(importlib.util.find_spec("bleak"), "optional Linux BlueZ dependency")
class LinuxScannerTest(unittest.IsolatedAsyncioTestCase):
    async def test_default_linux_transport_uses_bleak_and_decodes_repeated_advertisements(self):
        from bleak.backends.device import BLEDevice
        from bleak.backends.scanner import AdvertisementData

        from victron_ble_mqtt_gateway.scanner import VictronMqttScanner

        bridge = Mock()
        scanner = VictronMqttScanner(make_charger_config().devices, bridge, "hci2")
        device = BLEDevice(ADDRESS, "Synthetic charger", None)
        advertisement = AdvertisementData(
            None, {COMPANY_ID: charger_readout()}, {}, [], None, -54, (),
        )
        with patch.object(scanner._scanner, "start", new_callable=AsyncMock) as start:
            with patch.object(scanner._scanner, "stop", new_callable=AsyncMock) as stop:
                await scanner.start()
                scanner.callback(device, advertisement)
                scanner.callback(device, advertisement)
                await scanner.stop()
                start.assert_awaited_once()
                stop.assert_awaited_once()
        self.assertEqual(bridge.publish_reading.call_count, 2)
        self.assertEqual(bridge.publish_reading.call_args.kwargs["payload"]["output_voltage1"], 12.8)

    async def test_bleak_adapter_failure_surfaces_a_startup_error(self):
        from bleak.exc import BleakError

        from victron_ble_mqtt_gateway.scanner import VictronMqttScanner

        scanner = VictronMqttScanner([], Mock())
        with patch.object(scanner._scanner, "start", side_effect=BleakError("fixture failure")):
            with self.assertRaises(SystemExit) as stop:
                await scanner.start()
        self.assertEqual(stop.exception.code, 2)
