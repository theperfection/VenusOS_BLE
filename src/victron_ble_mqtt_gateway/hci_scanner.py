from __future__ import annotations

import logging
import os
import signal
import time

from gi.repository import GLib

from .advertisements import VICTRON_COMPANY_ID, VictronAdvertisements
from .bridge import MultiBridge
from .config import DeviceConfig
from .hci import MAX_HCI_EVENT_SIZE, list_controllers, manufacturer_data, open_raw_socket, parse_advertising_event

logger = logging.getLogger(__name__)
CONTROLLER_CHECK_SECONDS = 5
SILENCE_WARNING_SECONDS = 60
MAX_EVENTS_PER_DISPATCH = 32


class HciVictronScanner:
    runs_until_stopped = True

    def __init__(self, devices: list[DeviceConfig], bridge: MultiBridge, adapter: str = "auto") -> None:
        self.readings = VictronAdvertisements(devices, bridge)
        self.requested_controller = None if adapter == "auto" else int(adapter[3:])
        self.mainloop = GLib.MainLoop()
        self.signal_sources: list[int] = []
        self.refresh_source: int | None = None
        self.controller: int | None = None
        self.descriptor: int | None = None
        self.io_source: int | None = None
        self.last_report = 0.0
        self.warned_silence = False
        self.last_controller_error = None
        self.continuations: set[tuple[str, int, int, bool]] = set()

    async def start(self) -> None:
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            self.signal_sources.append(
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, stop_signal, self._quit_on_signal, stop_signal)
            )
        self._refresh_controller()
        self.refresh_source = GLib.timeout_add_seconds(CONTROLLER_CHECK_SECONDS, self._refresh_controller)
        self.mainloop.run()

    def _quit_on_signal(self, stop_signal: int) -> bool:
        logger.info("Received signal %s; stopping", stop_signal)
        self.mainloop.quit()
        return True

    async def stop(self) -> None:
        for source_id in self.signal_sources:
            GLib.source_remove(source_id)
        self.signal_sources.clear()
        if self.refresh_source is not None:
            GLib.source_remove(self.refresh_source)
            self.refresh_source = None
        self._close_controller()

    def _refresh_controller(self) -> bool:
        try:
            controllers = list_controllers()
        except OSError as error:
            self._warn_controller(f"Cannot enumerate Bluetooth controllers: {error.strerror}")
            return True
        if self.requested_controller is not None:
            controllers = [self.requested_controller] if self.requested_controller in controllers else []
        if self.controller is not None and self.controller not in controllers:
            logger.warning("Bluetooth controller hci%s removed", self.controller)
            self._close_controller()
        if self.descriptor is None:
            self._attach_controller(controllers)
        elif not self.warned_silence and time.monotonic() - self.last_report >= SILENCE_WARNING_SECONDS:
            self.warned_silence = True
            logger.warning("No LE advertising reports on hci%s; waiting for an external scan or radio traffic",
                           self.controller)
        return True

    def _attach_controller(self, controllers: list[int]) -> None:
        error_message = "Waiting for a Bluetooth controller"
        if self.requested_controller is not None:
            error_message += f" hci{self.requested_controller}"
        for controller in controllers:
            try:
                descriptor = open_raw_socket(controller)
            except OSError as error:
                error_message = f"Cannot listen on hci{controller}: {error.strerror}"
                continue
            try:
                self.io_source = GLib.io_add_watch(
                    descriptor, GLib.PRIORITY_DEFAULT,
                    GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP | GLib.IO_NVAL, self._read_events,
                )
            except BaseException:
                os.close(descriptor)
                raise
            self.descriptor = descriptor
            self.controller = controller
            self.last_report = time.monotonic()
            self.warned_silence = False
            self.last_controller_error = None
            logger.info("Listening passively for LE advertising reports on hci%s", controller)
            return
        self._warn_controller(error_message)

    def _warn_controller(self, message: str) -> None:
        if message != self.last_controller_error:
            self.last_controller_error = message
            logger.warning("%s", message)

    def _close_controller(self) -> None:
        if self.io_source is not None:
            GLib.source_remove(self.io_source)
            self.io_source = None
        if self.descriptor is not None:
            os.close(self.descriptor)
            self.descriptor = None
        self.controller = None
        self.continuations.clear()

    def _read_events(self, descriptor: int, condition: GLib.IOCondition) -> bool:
        try:
            if condition & (GLib.IO_ERR | GLib.IO_HUP | GLib.IO_NVAL):
                raise OSError("socket watch reported an error")
            for _ in range(MAX_EVENTS_PER_DISPATCH):
                packet = os.read(descriptor, MAX_HCI_EVENT_SIZE)
                if not packet:
                    raise OSError("socket closed")
                self._handle_event(packet)
        except BlockingIOError:
            return True
        except OSError as error:
            logger.warning("Lost HCI socket on hci%s (%s); waiting to reopen", self.controller, error)
            # GLib removes this watch when the callback returns False.
            self.io_source = None
            self._close_controller()
            return False
        return True

    def _handle_event(self, packet: bytes) -> None:
        reports = parse_advertising_event(packet)
        if reports:
            self.last_report = time.monotonic()
            if self.warned_silence:
                logger.info("LE advertising reports resumed on hci%s", self.controller)
                self.warned_silence = False

        for report in reports:
            if report.address not in self.readings.devices or report.data_status == 3:
                continue
            if report.data_status == 1:
                # Fragmented extended data is unsupported. Remember the source
                # until the final fragment so a plausible TLV in its tail is ignored.
                if report.fragment_key is not None:
                    self.continuations.add(report.fragment_key)
                continue
            if report.fragment_key in self.continuations:
                self.continuations.remove(report.fragment_key)
                continue
            if report.data_status:
                continue
            raw_data = manufacturer_data(report.data, VICTRON_COMPANY_ID)
            if raw_data is not None:
                self.readings.receive(report.address, raw_data, report.rssi)
