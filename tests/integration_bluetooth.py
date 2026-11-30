"""Run with dbus-run-session and a public checkout of Victron velib_python."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from hci_fixtures import (
    ADDRESS, COMPANY_ID, FIXTURE_KEY, advertising_event, charger_readout,
    extended_report, legacy_report, manufacturer_element,
)

ADAPTER_PATH = "/org/bluez/hci0"
DEVICE_PATH = ADAPTER_PATH + "/dev_" + ADDRESS.replace(":", "_")
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
FIXTURE = "org.example.BluetoothFixture"
SERVICE = "com.victronenergy.charger.synthetic"


class FakeDevice(dbus.service.Object):
    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changes, invalidated):
        pass


class FakeAdapter(dbus.service.Object):
    def __init__(self, bus_name, bus):
        super().__init__(bus_name, ADAPTER_PATH)
        self.device = FakeDevice(bus_name, DEVICE_PATH)
        self.starts = 0
        self.sessions = set()
        bus.add_signal_receiver(
            self.owner_changed, signal_name="NameOwnerChanged",
            dbus_interface="org.freedesktop.DBus", bus_name="org.freedesktop.DBus",
        )

    def owner_changed(self, name, old_owner, new_owner):
        if not new_owner:
            self.sessions.discard(old_owner)

    @dbus.service.method(ADAPTER, in_signature="a{sv}")
    def SetDiscoveryFilter(self, filters):
        assert filters == {"Transport": "le", "DuplicateData": True}
        if self.starts == 0:
            raise dbus.DBusException("Synthetic filter failure", name="org.bluez.Error.Failed")

    @dbus.service.method(ADAPTER, sender_keyword="sender")
    def StartDiscovery(self, sender=None):
        self.starts += 1
        if self.starts == 1:
            raise dbus.DBusException("Synthetic unavailable adapter", name="org.bluez.Error.NotReady")
        self.sessions.add(sender)

    @dbus.service.method(FIXTURE, out_signature="uu")
    def Counts(self):
        return self.starts, len(self.sessions)

    @dbus.service.method(FIXTURE, in_signature="ay")
    def Advertise(self, payload):
        self.device.PropertiesChanged(
            DEVICE,
            {"ManufacturerData": dbus.Dictionary({dbus.UInt16(COMPANY_ID): dbus.ByteArray(payload)},
                                                 signature="qv", variant_level=1)},
            [],
        )


def serve_bluez():
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus(private=True)
    name = dbus.service.BusName("org.bluez", bus, do_not_queue=True)
    FakeAdapter(name, bus)
    GLib.MainLoop().run()


def run_hci(config, inherited_descriptor):
    from victron_ble_mqtt_gateway.__main__ import main

    descriptor = int(inherited_descriptor)
    os.set_blocking(descriptor, False)
    sys.argv = [sys.argv[0], "-c", config]
    with patch("victron_ble_mqtt_gateway.hci_scanner.open_raw_socket", return_value=descriptor):
        with patch("victron_ble_mqtt_gateway.hci_scanner.list_controllers", return_value=[0]):
            main()


def wait_for(predicate, process, description, timeout=8):
    expires = time.monotonic() + timeout
    while time.monotonic() < expires:
        if process.poll() is not None:
            raise RuntimeError(f"{description}: process exited with {process.returncode}")
        if predicate():
            return
        time.sleep(0.03)
    raise TimeoutError(description)


def stop(process, stop_signal):
    if process.poll() is None:
        process.send_signal(stop_signal)
    try:
        return process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise


def exercise_telemetry(bus, gateway, send):
    def value(path):
        return bus.get_object(SERVICE, path, introspect=False).GetValue(
            dbus_interface="com.victronenergy.BusItem", timeout=2,
        )

    wait_for(lambda: bus.name_has_owner(SERVICE), gateway, "D-Bus registration")
    exported = {name for name in bus.list_names() if name.endswith(".synthetic")}
    assert exported == {SERVICE}, exported
    assert value("/Connected") == 0
    initial_frame = charger_readout()
    send(initial_frame, False)
    wait_for(lambda: value("/Connected") == 1, gateway, "initial encrypted sample")
    assert value("/Dc/0/Power") == 32.0
    assert value("/NrOfOutputs") == 1
    assert isinstance(value("/State"), dbus.Int32)
    assert len(value("/Dc/1/Power")) == 0

    # Repeat identical bytes across a full expiry interval.
    keepalive_until = time.monotonic() + 2.2
    while time.monotonic() < keepalive_until:
        send(initial_frame, False)
        time.sleep(0.2)
        assert value("/Connected") == 1
        assert value("/Dc/0/Power") == 32.0

    wait_for(lambda: value("/Connected") == 0, gateway, "expiry during radio silence")
    assert len(value("/Dc/0/Power")) == 0
    assert len(value("/NrOfOutputs")) == 0
    send(initial_frame, True)
    wait_for(lambda: value("/Connected") == 1, gateway, "recovery with an identical encrypted sample")
    assert value("/Dc/0/Power") == 32.0


def integration(velib_path, with_hci=True):
    bus_address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    assert bus_address.startswith("unix:")
    env = {**os.environ, "DBUS_SYSTEM_BUS_ADDRESS": bus_address}
    bus = dbus.bus.BusConnection(bus_address)
    assert not bus.name_has_owner("org.bluez")
    python = [sys.executable, "-B"]
    this_file = str(Path(__file__).resolve())

    with tempfile.TemporaryDirectory() as temporary:
        config = Path(temporary) / "fixture.toml"
        old_config = f"""
[venus_dbus]
enabled = true
vedbus_path = "{velib_path}"
connected_timeout_seconds = 2

[[devices]]
id = "synthetic"
name = "Synthetic charger"
address = "{ADDRESS}"
advertisement_key = "{FIXTURE_KEY.hex()}"
device_type = "smartcharger"
"""
        config.write_text(old_config)
        with subprocess.Popen([*python, this_file, "--bluez"], env=env) as bluez:
            try:
                wait_for(lambda: bus.name_has_owner("org.bluez"), bluez, "fixture setup")
                adapter = bus.get_object("org.bluez", ADAPTER_PATH, introspect=False)
                fixture = dbus.Interface(adapter, FIXTURE)
                with subprocess.Popen([*python, "-m", "victron_ble_mqtt_gateway", "-c", str(config)], env=env) as gateway:
                    try:
                        wait_for(lambda: fixture.Counts() == (2, 1), gateway, "discovery after NotReady")
                        adapter.StartDiscovery(dbus_interface=ADAPTER)
                        assert fixture.Counts() == (3, 2)
                        exercise_telemetry(bus, gateway, lambda payload, extended: fixture.Advertise(dbus.ByteArray(payload)))
                    finally:
                        assert stop(gateway, signal.SIGTERM) == 0
                wait_for(lambda: fixture.Counts() == (3, 1), bluez, "release of gateway session only")
                assert not bus.name_has_owner(SERVICE)
                if not with_hci:
                    print("Private D-Bus passed for BlueZ with real velib_python and synthetic charger traffic.")
                    return
                config.write_text(old_config + '\n[bluetooth]\nbackend = "hci"\nadapter = "hci0"\n')
                receiver, sender = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
                with receiver, sender:
                    with subprocess.Popen(
                        [*python, this_file, "--hci", str(config), str(receiver.fileno())],
                        env=env, pass_fds=(receiver.fileno(),),
                    ) as gateway:
                        receiver.close()

                        def send_hci(payload, extended):
                            element = manufacturer_element(payload)
                            report = extended_report(element) if extended else legacy_report(element)
                            sender.send(advertising_event(report, subevent=0x0D if extended else 2))

                        try:
                            exercise_telemetry(bus, gateway, send_hci)
                            assert fixture.Counts() == (3, 1)
                        finally:
                            assert stop(gateway, signal.SIGINT) == 0
                    assert not bus.name_has_owner(SERVICE)
            finally:
                stop(bluez, signal.SIGTERM)
    print("Private D-Bus passed for BlueZ and HCI with real velib_python and synthetic charger traffic.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--bluez"]:
        serve_bluez()
    elif sys.argv[1] == "--hci":
        run_hci(*sys.argv[2:])
    else:
        integration(Path(sys.argv[1]).resolve(), with_hci="--bluez-only" not in sys.argv[2:])
