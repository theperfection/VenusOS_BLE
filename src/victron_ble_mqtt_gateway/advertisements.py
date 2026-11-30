from __future__ import annotations

import json
import logging

from victron_ble.devices import Device, detect_device_type
from victron_ble.scanner import DeviceDataEncoder

from .bridge import MultiBridge
from .config import DeviceConfig, normalize_ble_address

VICTRON_COMPANY_ID = 0x02E1
logger = logging.getLogger(__name__)


class VictronAdvertisements:
    """Decode authorized Instant Readout advertisements and publish each valid receipt."""

    def __init__(self, devices: list[DeviceConfig], bridge: MultiBridge) -> None:
        self.devices = {device.normalized_address: device for device in devices}
        self.bridge = bridge
        self._known_devices: dict[str, Device] = {}

    def receive(self, address: str, raw_data: bytes, rssi: int | None = None, name: str | None = None) -> None:
        address = normalize_ble_address(address)
        if address not in self.devices or not raw_data.startswith(b"\x10"):
            return
        try:
            device = self._get_device(address, raw_data)
            payload = json.loads(json.dumps(device.parse(raw_data), cls=DeviceDataEncoder))
        except Exception as error:
            logger.warning("Failed to parse Victron advertisement from %s (%s)", address, type(error).__name__)
            return

        self._known_devices[address] = device
        logger.debug("Parsed Victron advertisement from %s", address)
        self.bridge.publish_reading(address=address, name=name, rssi=rssi, payload=payload)

    def _get_device(self, address: str, raw_data: bytes) -> Device:
        device_klass = detect_device_type(raw_data)
        if not device_klass:
            raise ValueError("Could not identify Victron device type")
        cached = self._known_devices.get(address)
        if type(cached) is device_klass:
            return cached
        return device_klass(self.devices[address].advertisement_key)
