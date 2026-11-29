from __future__ import annotations

import json
import logging
import signal
from typing import Any

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
from victron_ble.devices import Device, detect_device_type
from victron_ble.scanner import DeviceDataEncoder

from .config import DeviceConfig, normalize_ble_address
from .bridge import MultiBridge

logger = logging.getLogger(__name__)

BLUEZ = "org.bluez"
DEVICE_IFACE = "org.bluez.Device1"
ADAPTER_IFACE = "org.bluez.Adapter1"
PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"
OBJECT_MANAGER_IFACE = "org.freedesktop.DBus.ObjectManager"
VICTRON_COMPANY_ID = 0x02E1


class BluezVictronScanner:
    # start() runs the GLib main loop itself and returns only once stopped.
    runs_until_stopped = True

    def __init__(self, devices: list[DeviceConfig], bridge: MultiBridge, adapter_path: str = "/org/bluez/hci0") -> None:
        self.devices = {device.normalized_address: device for device in devices}
        self.bridge = bridge
        self.adapter_path = adapter_path
        self.bus: Any = None
        self.adapter: Any = None
        self.mainloop: Any = None
        self._known_devices: dict[str, Device] = {}
        self.discovery_started = False
        self.signal_sources: list[int] = []

    async def start(self) -> None:
        DBusGMainLoop(set_as_default=True)
        self.mainloop = GLib.MainLoop()
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            self.signal_sources.append(
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, stop_signal, self._quit_on_signal, stop_signal)
            )
        self.bus = dbus.SystemBus(private=True)
        self.adapter = dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), ADAPTER_IFACE)

        self.bus.add_signal_receiver(
            self._interfaces_added,
            dbus_interface=OBJECT_MANAGER_IFACE,
            signal_name="InterfacesAdded",
            bus_name=BLUEZ,
        )
        self.bus.add_signal_receiver(
            self._properties_changed,
            dbus_interface=PROPERTIES_IFACE,
            signal_name="PropertiesChanged",
            path_keyword="path",
            bus_name=BLUEZ,
        )

        logger.info("Starting BlueZ LE discovery on %s", self.adapter_path)
        discovery_filter = dbus.Dictionary(
            {
                dbus.String("Transport"): dbus.String("le", variant_level=1),
                dbus.String("DuplicateData"): dbus.Boolean(True, variant_level=1),
            },
            signature="sv",
        )
        try:
            self.adapter.SetDiscoveryFilter(discovery_filter, timeout=5)
        except Exception as exc:
            logger.warning("BlueZ SetDiscoveryFilter failed; continuing without discovery filter: %s", exc)
        try:
            self.adapter.StartDiscovery(timeout=8)
            self.discovery_started = True
        except Exception as exc:
            logger.warning("BlueZ StartDiscovery failed; continuing with existing BlueZ device events: %s", exc)

        logger.info("Listening for live Victron BLE advertisements from %s device(s)", len(self.devices))
        self.mainloop.run()

    def _quit_on_signal(self, stop_signal: int) -> bool:
        logger.info("Received signal %s; stopping", stop_signal)
        if self.mainloop is not None:
            self.mainloop.quit()
        return True

    async def stop(self) -> None:
        try:
            if self.discovery_started:
                self.adapter.StopDiscovery(timeout=5)
        except dbus.DBusException:
            logger.exception("Failed to stop BlueZ discovery")
        finally:
            self.discovery_started = False
            if self.bus is not None:
                self.bus.close()
                self.bus = None
            for source_id in self.signal_sources:
                GLib.source_remove(source_id)
            self.signal_sources.clear()

    def _interfaces_added(self, path: str, interfaces: dict[str, Any]) -> None:
        props = interfaces.get(DEVICE_IFACE)
        if props:
            self._handle_device(path, props)

    def _properties_changed(self, interface: str, changed: dict[str, Any], invalidated: list[str], path: str | None = None) -> None:
        if interface == DEVICE_IFACE:
            self._handle_device(path or "", changed)

    def _handle_device(self, path: str, props: dict[str, Any]) -> None:
        if not path.startswith(f"{self.adapter_path}/dev_"):
            return
        address = _address_from_props_or_path(props, path)
        normalized_address = normalize_ble_address(address or "")
        if normalized_address not in self.devices:
            return

        manufacturer = props.get("ManufacturerData")
        if not manufacturer or VICTRON_COMPANY_ID not in manufacturer:
            return

        raw_data = bytes(manufacturer[VICTRON_COMPANY_ID])
        if not raw_data.startswith(b"\x10"):
            return
        rssi = props.get("RSSI")
        name = props.get("Name") or props.get("Alias")
        try:
            device = self._get_device(normalized_address, raw_data)
            parsed = device.parse(raw_data)
            payload = json.loads(json.dumps(parsed, cls=DeviceDataEncoder))
        except Exception as error:
            logger.warning("Failed to parse Victron advertisement from %s (%s)", address, type(error).__name__)
            return

        logger.debug("Parsed Victron advertisement from %s", address)
        self.bridge.publish_reading(address=normalized_address, name=name, rssi=int(rssi) if rssi is not None else None, payload=payload)

    def _get_device(self, address: str, raw_data: bytes) -> Device:
        normalized = normalize_ble_address(address)
        if normalized not in self._known_devices:
            device_config = self.devices[normalized]
            device_klass = detect_device_type(raw_data)
            if not device_klass:
                raise ValueError("Could not identify Victron device type")
            self._known_devices[normalized] = device_klass(device_config.advertisement_key)
        return self._known_devices[normalized]


def _address_from_props_or_path(props: dict[str, Any], path: str) -> str | None:
    address = props.get("Address")
    if address:
        return str(address)
    marker = "/dev_"
    if marker in path:
        return path.rsplit(marker, 1)[1].replace("_", ":")
    return None
