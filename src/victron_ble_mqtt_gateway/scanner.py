from __future__ import annotations

import logging

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakError

from .advertisements import VICTRON_COMPANY_ID, VictronAdvertisements
from .bridge import MultiBridge
from .config import DeviceConfig

logger = logging.getLogger(__name__)


class VictronMqttScanner:
    """Preserve the Bleak adapter for existing Linux configurations without Venus D-Bus."""

    def __init__(self, devices: list[DeviceConfig], bridge: MultiBridge, adapter: str | None = None) -> None:
        self.readings = VictronAdvertisements(devices, bridge)
        options = {"adapter": adapter} if adapter is not None else {}
        self._scanner = BleakScanner(
            detection_callback=self.callback, bluez={"filters": {"DuplicateData": True}}, **options,
        )

    async def start(self) -> None:
        logger.info("Scanning for Victron Instant Readout advertisements from %s device(s)", len(self.readings.devices))
        try:
            await self._scanner.start()
        except BleakError as error:
            logger.error("BlueZ discovery could not start; check BlueZ, rfkill and the selected adapter")
            raise SystemExit(2) from error

    async def stop(self) -> None:
        await self._scanner.stop()

    def callback(self, device: BLEDevice, advertisement: AdvertisementData) -> None:
        manufacturer = advertisement.manufacturer_data
        if VICTRON_COMPANY_ID in manufacturer:
            self.readings.receive(
                device.address, manufacturer[VICTRON_COMPANY_ID], advertisement.rssi, device.name,
            )
