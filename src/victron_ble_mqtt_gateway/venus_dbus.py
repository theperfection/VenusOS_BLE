from __future__ import annotations

import logging
import sys
import time
from enum import Enum
from typing import Any, Optional

from victron_ble.devices.base import ChargerError, OperationMode

from .config import AppConfig, DeviceConfig
from .topics import clean_topic_part, flatten_payload

logger = logging.getLogger(__name__)

CHARGER_OUTPUT_COUNT = 3
CHARGER_DYNAMIC_PATHS = (
    "/State", "/ErrorCode", "/NrOfOutputs", "/Temperature",
    "/Ac/In/1/Current", "/Ac/In/L1/I",
) + tuple(
    f"/Dc/{output_index}/{quantity}"
    for output_index in range(CHARGER_OUTPUT_COUNT)
    for quantity in ("Voltage", "Current", "Power")
)


class VenusDbusBridge:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.devices_by_address = {device.normalized_address: device for device in config.devices}
        self.services_by_address: dict[str, Any] = {}
        self.last_seen_by_address: dict[str, float] = {}
        self.value_paths_by_service: dict[int, list[str]] = {}
        self.timeout_source: Optional[int] = None
        self.GLib: Any = None
        self.dbus: Any = None

    def connect(self) -> None:
        self._load_venus_modules()
        for index, device in enumerate(self.config.devices):
            service = self._create_service(device, index)
            if getattr(service, "_register_later", False):
                # Claim the bus name only once every path exists, so other
                # Venus services never see a half-built device.
                service.register()
            self.services_by_address[device.normalized_address] = service

        # La scansione BlueZ e il timeout usano lo stesso contesto GLib.
        self.timeout_source = self.GLib.timeout_add_seconds(1, self._check_connected_timeouts)
        logger.info("Publishing %s Venus D-Bus service(s)", len(self.services_by_address))

    def close(self) -> None:
        if self.timeout_source is not None:
            self.GLib.source_remove(self.timeout_source)
            self.timeout_source = None
        self.services_by_address.clear()
        self.last_seen_by_address.clear()
        self.value_paths_by_service.clear()

    def publish_reading(self, address: str, name: Optional[str], rssi: Optional[int], payload: dict[str, Any]) -> None:
        normalized = address.lower()
        service = self.services_by_address[normalized]
        flat = flatten_payload(payload)
        logger.debug("Updating Venus D-Bus service for %s", normalized)
        self._update_battery_service(normalized, service, flat, rssi)

    def _load_venus_modules(self) -> None:
        vedbus_path = self.config.venus_dbus.vedbus_path
        if vedbus_path and vedbus_path not in sys.path:
            sys.path.insert(0, vedbus_path)

        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
        from vedbus import VeDbusService

        DBusGMainLoop(set_as_default=True)
        self.GLib = GLib
        self.dbus = dbus
        self.VeDbusService = VeDbusService

    def _create_service(self, device: DeviceConfig, index: int) -> Any:
        if device.device_type in ("orion_xs", "dcdc", "dc_dc"):
            return self._create_orion_xs_service(device, index)
        if device.device_type in ("smartsolar", "solar_charger", "solarcharger", "mppt"):
            return self._create_solar_charger_service(device, index)
        if device.device_type in ("smartcharger", "ac_charger", "charger"):
            return self._create_ac_charger_service(device, index)
        return self._create_battery_service(device, index)

    def _new_service(self, service_name: str) -> Any:
        # dbus.SystemBus() returns a shared connection. Multiple VeDbusService
        # instances on that connection collide on object path '/'. Use a private
        # connection per service so battery/dcdc/etc can coexist in one process.
        bus = self.dbus.SystemBus(private=True)
        try:
            # Current velib_python: register explicitly after adding the paths.
            service = self.VeDbusService(service_name, bus=bus, register=False)
            service._register_later = True
            return service
        except TypeError:
            pass
        try:
            return self.VeDbusService(service_name, bus=bus)
        except TypeError:
            logger.warning("VeDbusService does not accept a bus parameter; falling back to shared bus")
            return self.VeDbusService(service_name)

    def _add_value_path(self, service: Any, path: str) -> None:
        # A path that carries a live reading. These are cleared when the device
        # stops advertising, so a disconnected device does not keep showing its
        # last values.
        service.add_path(path, None)
        self.value_paths_by_service.setdefault(id(service), []).append(path)

    def _add_common_paths(self, service: Any, device: DeviceConfig, device_instance: int) -> None:
        service.add_path("/Mgmt/ProcessName", "victron-ble-mqtt-gateway")
        service.add_path("/Mgmt/ProcessVersion", "0.1.0")
        service.add_path("/Mgmt/Connection", "Bluetooth LE")
        service.add_path("/DeviceInstance", device_instance)
        service.add_path("/ProductName", device.name)
        service.add_path("/ProductId", int(self.config.venus_dbus.product_id))
        if device.serial:
            service.add_path("/Serial", device.serial)
        service.add_path("/Connected", 0)
        service.add_path("/CustomName", device.name)

    def _create_battery_service(self, device: DeviceConfig, index: int) -> Any:
        service_name = f"{self.config.venus_dbus.service_prefix}.battery.{clean_topic_part(device.id)}"
        device_instance = self.config.venus_dbus.device_instance_start + index
        service = self._new_service(service_name)
        self._add_common_paths(service, device, device_instance)
        self._add_value_path(service, "/Dc/0/Voltage")
        self._add_value_path(service, "/Dc/0/Current")
        self._add_value_path(service, "/Dc/0/Power")
        self._add_value_path(service, "/Dc/0/Temperature")
        self._add_value_path(service, "/Soc")
        service.add_path("/DeviceType", "battery")
        return service

    def _create_orion_xs_service(self, device: DeviceConfig, index: int) -> Any:
        service_name = f"{self.config.venus_dbus.service_prefix}.dcdc.{clean_topic_part(device.id)}"
        device_instance = self.config.venus_dbus.device_instance_start + index
        service = self._new_service(service_name)
        self._add_common_paths(service, device, device_instance)
        service.add_path("/DeviceType", "orion_xs")
        service.add_path("/Capabilities/Capabilities1", 0)
        service.add_path("/Mode", 1)
        self._add_value_path(service, "/State")
        self._add_value_path(service, "/ErrorCode")
        self._add_value_path(service, "/DeviceOffReason")
        service.add_path("/Settings/DeviceFunction", 1)
        service.add_path("/Settings/OutputBattery", 0)
        self._add_value_path(service, "/Dc/0/Voltage")
        self._add_value_path(service, "/Dc/0/Current")
        self._add_value_path(service, "/Dc/0/Power")
        self._add_value_path(service, "/Dc/In/V")
        self._add_value_path(service, "/Dc/In/I")
        self._add_value_path(service, "/Dc/In/P")
        return service

    def _create_solar_charger_service(self, device: DeviceConfig, index: int) -> Any:
        service_name = f"{self.config.venus_dbus.service_prefix}.solarcharger.{clean_topic_part(device.id)}"
        device_instance = self.config.venus_dbus.device_instance_start + index
        service = self._new_service(service_name)
        self._add_common_paths(service, device, device_instance)
        service.add_path("/DeviceType", "solarcharger")
        service.add_path("/Mode", 1)
        self._add_value_path(service, "/State")
        self._add_value_path(service, "/ErrorCode")
        self._add_value_path(service, "/Dc/0/Voltage")
        self._add_value_path(service, "/Dc/0/Current")
        self._add_value_path(service, "/Dc/0/Power")
        self._add_value_path(service, "/Yield/Power")
        self._add_value_path(service, "/Yield/User")
        self._add_value_path(service, "/History/Daily/0/Yield")
        self._add_value_path(service, "/Load/I")
        return service

    def _create_ac_charger_service(self, device: DeviceConfig, index: int) -> Any:
        service_name = f"{self.config.venus_dbus.service_prefix}.charger.{clean_topic_part(device.id)}"
        device_instance = self.config.venus_dbus.device_instance_start + index
        service = self._new_service(service_name)
        self._add_common_paths(service, device, device_instance)
        service.add_path("/DeviceType", "charger")
        for path in CHARGER_DYNAMIC_PATHS:
            self._add_value_path(service, path)
        return service

    def _check_connected_timeouts(self) -> bool:
        now = time.monotonic()
        timeout = max(1, int(self.config.venus_dbus.connected_timeout_seconds))
        for address, service in self.services_by_address.items():
            last_seen = self.last_seen_by_address.get(address)
            if last_seen is None or now - last_seen < timeout:
                continue
            logger.warning("No BLE advertisement from %s for %ss; marking disconnected", address, timeout)
            value_paths = self.value_paths_by_service[id(service)]
            if service["/DeviceType"] == "charger":
                with service as updates:
                    for path in value_paths:
                        updates[path] = None
                    updates["/Connected"] = 0
            else:
                for path in value_paths:
                    service[path] = None
                service["/Connected"] = 0
            del self.last_seen_by_address[address]
        return True

    def _update_battery_service(self, address: str, service: Any, flat: dict[str, Any], rssi: Optional[int]) -> bool:
        device_type = service["/DeviceType"]
        logger.debug("D-Bus update target device_type=%s address=%s", device_type, address)
        if device_type == "orion_xs":
            self._update_orion_xs_service(service, flat)
        elif device_type == "solarcharger":
            self._update_solar_charger_service(service, flat)
        elif device_type == "charger":
            with service as updates:
                self._update_ac_charger_service(updates, flat)
                updates["/Connected"] = 1
        else:
            self._update_battery_monitor_service(service, flat)

        if device_type != "charger":
            service["/Connected"] = 1
        self.last_seen_by_address[address] = time.monotonic()
        return False

    def _update_battery_monitor_service(self, service: Any, flat: dict[str, Any]) -> None:
        voltage = _first_number(flat, "voltage", "battery_voltage", "dc_0_voltage")
        current = _first_number(flat, "current", "battery_current", "dc_0_current")
        power = _first_number(flat, "power", "battery_power", "dc_0_power")
        soc = _first_number(flat, "soc", "state_of_charge")
        temperature = _first_number(flat, "temperature", "battery_temperature")

        if power is None and voltage is not None and current is not None:
            power = voltage * current

        logger.info("Battery values voltage=%s current=%s power=%s soc=%s temperature=%s", voltage, current, power, soc, temperature)
        if voltage is not None:
            service["/Dc/0/Voltage"] = round(voltage, 3)
        if current is not None:
            service["/Dc/0/Current"] = round(current, 3)
        if power is not None:
            service["/Dc/0/Power"] = round(power, 3)
        if soc is not None:
            service["/Soc"] = round(soc, 2)
        if temperature is not None:
            service["/Dc/0/Temperature"] = round(temperature, 2)

    def _update_solar_charger_service(self, service: Any, flat: dict[str, Any]) -> None:
        battery_voltage = _first_number(flat, "battery_voltage", "voltage", "dc_0_voltage")
        battery_current = _first_number(flat, "battery_charging_current", "current", "dc_0_current")
        solar_power = _first_number(flat, "solar_power", "yield_power")
        yield_today_wh = _first_number(flat, "yield_today")
        load_current = _first_number(flat, "external_device_load", "load_current")
        state = flat.get("charge_state") or flat.get("device_state")
        error = flat.get("charger_error")

        logger.info(
            "SmartSolar values battery_v=%s battery_a=%s solar_w=%s yield_today_wh=%s load_a=%s state=%s error=%s",
            battery_voltage,
            battery_current,
            solar_power,
            yield_today_wh,
            load_current,
            state,
            error,
        )
        if battery_voltage is not None:
            service["/Dc/0/Voltage"] = round(battery_voltage, 3)
        if battery_current is not None:
            service["/Dc/0/Current"] = round(battery_current, 3)
        if battery_voltage is not None and battery_current is not None:
            service["/Dc/0/Power"] = round(battery_voltage * battery_current, 3)
        if solar_power is not None:
            service["/Yield/Power"] = round(solar_power, 3)
        if yield_today_wh is not None:
            yield_today_kwh = yield_today_wh / 1000.0
            service["/Yield/User"] = round(yield_today_kwh, 3)
            service["/History/Daily/0/Yield"] = round(yield_today_kwh, 3)
        if load_current is not None:
            service["/Load/I"] = round(load_current, 3)
        if state is not None:
            service["/State"] = _state_to_dbus_value(state)
        if error is not None:
            service["/ErrorCode"] = _error_to_dbus_value(error)


    def _update_ac_charger_service(self, service: Any, flat: dict[str, Any]) -> None:
        state = flat.get("charge_state", flat.get("device_state"))
        charger_temperature = _first_number(flat, "temperature")
        ac_current = _first_number(flat, "ac_current")
        service["/State"] = _state_to_dbus_value(state)
        service["/ErrorCode"] = _error_to_dbus_value(flat.get("charger_error"))
        # La temperatura del caricatore non è la temperatura della batteria.
        service["/Temperature"] = round(charger_temperature, 2) if charger_temperature is not None else None
        ac_current = round(ac_current, 3) if ac_current is not None else None
        service["/Ac/In/1/Current"] = ac_current
        service["/Ac/In/L1/I"] = ac_current

        observed_output_count = None
        for output_index in range(CHARGER_OUTPUT_COUNT):
            output_number = output_index + 1
            voltage = _first_number(flat, f"output_voltage{output_number}")
            current = _first_number(flat, f"output_current{output_number}")
            base_path = f"/Dc/{output_index}"
            service[f"{base_path}/Voltage"] = round(voltage, 3) if voltage is not None else None
            service[f"{base_path}/Current"] = round(current, 3) if current is not None else None
            power = voltage * current if voltage is not None and current is not None else None
            service[f"{base_path}/Power"] = round(power, 3) if power is not None else None
            if voltage is not None or current is not None:
                observed_output_count = output_number
        service["/NrOfOutputs"] = observed_output_count


    def _update_orion_xs_service(self, service: Any, flat: dict[str, Any]) -> None:
        input_voltage = _first_number(flat, "input_voltage")
        input_current = _first_number(flat, "input_current")
        output_voltage = _first_number(flat, "output_voltage")
        output_current = _first_number(flat, "output_current")
        state = flat.get("charge_state") or flat.get("device_state")
        error = flat.get("charger_error")
        off_reason = flat.get("off_reason")

        logger.info(
            "Orion XS values in_v=%s in_a=%s out_v=%s out_a=%s state=%s error=%s off_reason=%s",
            input_voltage,
            input_current,
            output_voltage,
            output_current,
            state,
            error,
            off_reason,
        )
        if input_voltage is not None:
            service["/Dc/In/V"] = round(input_voltage, 3)
        if input_current is not None:
            service["/Dc/In/I"] = round(input_current, 3)
        if input_voltage is not None and input_current is not None:
            service["/Dc/In/P"] = round(input_voltage * input_current, 3)
        if output_voltage is not None:
            service["/Dc/0/Voltage"] = round(output_voltage, 3)
        if output_current is not None:
            service["/Dc/0/Current"] = round(output_current, 3)
        if output_voltage is not None and output_current is not None:
            service["/Dc/0/Power"] = round(output_voltage * output_current, 3)
        if state is not None:
            service["/State"] = _state_to_dbus_value(state)
        if error is not None:
            service["/ErrorCode"] = _error_to_dbus_value(error)
        if off_reason is not None:
            service["/DeviceOffReason"] = _enum_or_value(off_reason)


def _first_number(values: dict[str, Any], *keys: str) -> Optional[float]:
    for key in keys:
        value = values.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                continue
    return None


def _enum_or_value(value: Any) -> Any:
    if isinstance(value, str):
        return value
    enum_name = getattr(value, "name", None)
    if enum_name is not None:
        return enum_name.lower()
    return value


def _enum_to_dbus_value(enum_class: type[Enum], value: Any) -> Optional[int]:
    # Payloads reach the bridge with enums already turned into lower-case names
    # by DeviceDataEncoder. Venus OS expects the numeric code on /State and
    # /ErrorCode, so map the name back through the enum it came from.
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return enum_class[value.upper()].value
        except KeyError:
            pass
        try:
            return int(value)
        except ValueError:
            logger.warning("Unknown %s value %r; leaving path invalid", enum_class.__name__, value)
    return None


def _state_to_dbus_value(value: Any) -> Optional[int]:
    return _enum_to_dbus_value(OperationMode, value)


def _error_to_dbus_value(value: Any) -> Optional[int]:
    return _enum_to_dbus_value(ChargerError, value)
