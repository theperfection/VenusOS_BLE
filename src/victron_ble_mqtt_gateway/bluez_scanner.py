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
DBUS = "org.freedesktop.DBus"
UNSUPPORTED_FILTER_ERRORS = {
    "org.bluez.Error.NotSupported",
    "org.freedesktop.DBus.Error.UnknownMethod",
}
MAX_RETRY_SECONDS = 60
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
        self.signal_sources: list[int] = []
        self.retry_source: int | None = None
        self.retry_seconds = 1
        self.discovery_generation = 0
        self.discovery_active = False
        self.stopping = False

    async def start(self) -> None:
        DBusGMainLoop(set_as_default=True)
        self.mainloop = GLib.MainLoop()
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            self.signal_sources.append(
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, stop_signal, self._quit_on_signal, stop_signal)
            )
        self.bus = dbus.SystemBus(private=True)
        self.adapter = dbus.Interface(
            self.bus.get_object(BLUEZ, self.adapter_path, introspect=False, follow_name_owner_changes=True),
            ADAPTER_IFACE,
        )

        for signal_name, handler in (
            ("InterfacesAdded", self._interfaces_added),
            ("InterfacesRemoved", self._interfaces_removed),
        ):
            self.bus.add_signal_receiver(
                handler, dbus_interface=OBJECT_MANAGER_IFACE, signal_name=signal_name, bus_name=BLUEZ,
            )
        self.bus.add_signal_receiver(
            self._properties_changed,
            dbus_interface=PROPERTIES_IFACE,
            signal_name="PropertiesChanged",
            path_keyword="path",
            bus_name=BLUEZ,
        )
        self.bus.add_signal_receiver(
            self._owner_changed, dbus_interface=DBUS, signal_name="NameOwnerChanged",
            bus_name=DBUS, path="/org/freedesktop/DBus", arg0=BLUEZ,
        )

        logger.info("Listening for live Victron BLE advertisements from %s device(s)", len(self.devices))
        self.retry_source = GLib.idle_add(self._attempt_discovery)
        self.mainloop.run()

    def _attempt_discovery(self) -> bool:
        self.retry_source = None
        generation = self.discovery_generation
        discovery_filter = dbus.Dictionary(
            {"Transport": dbus.String("le", variant_level=1),
             "DuplicateData": dbus.Boolean(True, variant_level=1)},
            signature="sv",
        )

        def start_discovery(filter_error: str | None = None) -> None:
            def started() -> None:
                if generation != self.discovery_generation:
                    return
                self.discovery_active = True
                self.retry_seconds = 1
                logger.info("BlueZ LE discovery active on %s", self.adapter_path)
                if filter_error is not None:
                    self._retry_discovery(generation, "SetDiscoveryFilter", filter_error)

            self.adapter.StartDiscovery(reply_handler=started, error_handler=start_failed, timeout=8)

        def filter_succeeded() -> None:
            if generation != self.discovery_generation:
                return
            if self.discovery_active:
                self.retry_seconds = 1
            else:
                start_discovery()

        def start_failed(error: dbus.DBusException) -> None:
            if generation != self.discovery_generation:
                return
            error_name = error.get_dbus_name()
            if error_name == "org.bluez.Error.InProgress":
                # BlueZ 5.72 uses this when this sender already has a
                # discovery client or its request is still pending. Release
                # only this sender's session before trying again.
                self.adapter.StopDiscovery(
                    reply_handler=lambda: self._retry_discovery(generation, "StartDiscovery", error_name),
                    error_handler=lambda _: self._retry_discovery(generation, "StartDiscovery", error_name),
                    timeout=5,
                )
            else:
                self._retry_discovery(generation, "StartDiscovery", error_name)

        def filter_failed(error: dbus.DBusException) -> None:
            if generation != self.discovery_generation:
                return
            error_name = error.get_dbus_name() or type(error).__name__
            if error_name in UNSUPPORTED_FILTER_ERRORS:
                logger.warning("BlueZ LE discovery filter unavailable (%s)", error_name)
                if not self.discovery_active:
                    start_discovery()
            elif self.discovery_active:
                self._retry_discovery(generation, "SetDiscoveryFilter", error_name)
            else:
                # An adapter can accept discovery even when filtering fails.
                # Restore the filter asynchronously if the session starts.
                start_discovery(filter_error=error_name)

        self.adapter.SetDiscoveryFilter(
            discovery_filter, reply_handler=filter_succeeded, error_handler=filter_failed, timeout=5,
        )
        return False

    def _retry_discovery(self, generation: int, operation: str, error_name: str | None) -> None:
        if generation != self.discovery_generation:
            return
        delay = self.retry_seconds
        self.retry_seconds = min(delay * 2, MAX_RETRY_SECONDS)
        logger.warning("BlueZ %s failed on %s (%s); retrying in %ss", operation, self.adapter_path, error_name, delay)
        self.retry_source = GLib.timeout_add_seconds(delay, self._attempt_discovery)

    def _invalidate_discovery(self) -> None:
        self.discovery_generation += 1
        self.discovery_active = False
        if self.retry_source is not None:
            GLib.source_remove(self.retry_source)
            self.retry_source = None

    def _restart_discovery(self) -> None:
        if self.stopping:
            return
        self._invalidate_discovery()
        self.retry_seconds = 1
        self.retry_source = GLib.idle_add(self._attempt_discovery)

    def _quit_on_signal(self, stop_signal: int) -> bool:
        logger.info("Received signal %s; stopping", stop_signal)
        self.stopping = True
        self._invalidate_discovery()
        if self.mainloop is not None:
            self.mainloop.quit()
        return True

    async def stop(self) -> None:
        self.stopping = True
        self._invalidate_discovery()
        try:
            # BlueZ releases discovery and filters when our private sender
            # disconnects, including a StartDiscovery still in flight.
            if self.bus is not None:
                self.bus.close()
                self.bus = None
        finally:
            for source_id in self.signal_sources:
                GLib.source_remove(source_id)
            self.signal_sources.clear()

    def _owner_changed(self, name: str, old_owner: str, new_owner: str) -> None:
        self._restart_discovery()

    def _interfaces_added(self, path: str, interfaces: dict[str, Any]) -> None:
        if path == self.adapter_path and ADAPTER_IFACE in interfaces:
            self._restart_discovery()
        props = interfaces.get(DEVICE_IFACE)
        if props:
            self._handle_device(path, props)

    def _interfaces_removed(self, path: str, interfaces: list[str]) -> None:
        if path == self.adapter_path and ADAPTER_IFACE in interfaces:
            self._restart_discovery()

    def _properties_changed(self, interface: str, changed: dict[str, Any], invalidated: list[str], path: str | None = None) -> None:
        if interface == DEVICE_IFACE:
            self._handle_device(path or "", changed)
        elif interface == ADAPTER_IFACE and path == self.adapter_path and "Powered" in changed:
            self._restart_discovery()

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
