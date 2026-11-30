import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hci_fixtures import ADDRESS, FIXTURE_KEY

from victron_ble_mqtt_gateway.config import BluetoothConfig, load_config


class BluetoothConfigTest(unittest.TestCase):
    def load(self, extra=""):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "fixture.toml"
            config.write_text(f"""
[[devices]]
id = "fixture"
name = "Synthetic device"
address = "{ADDRESS}"
advertisement_key = "{FIXTURE_KEY.hex()}"
""" + extra)
            return load_config(config)

    def test_existing_config_defaults_to_bluez(self):
        config = self.load()
        self.assertEqual(config.bluetooth, BluetoothConfig("bluez", "auto"))
        self.assertEqual(config.devices[0].normalized_address, ADDRESS)
        self.assertTrue(config.venus_dbus.enabled)

    def test_both_toml_readers_accept_hci_and_explicit_adapter(self):
        options = '\n[bluetooth]\nbackend = "hci"\nadapter = "hci2"\n'
        self.assertEqual(self.load(options).bluetooth, BluetoothConfig("hci", "hci2"))
        with patch("victron_ble_mqtt_gateway.config.tomllib", None):
            self.assertEqual(self.load(options).bluetooth, BluetoothConfig("hci", "hci2"))

    def test_invalid_backend_adapter_and_reserved_controller_are_rejected(self):
        for options in ('backend = "unknown"', 'adapter = "hci65535"', 'adapter = "hci01"', "adapter = 1"):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.load("\n[bluetooth]\n" + options + "\n")
