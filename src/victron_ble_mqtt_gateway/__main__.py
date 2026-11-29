from __future__ import annotations

import argparse
import asyncio
import logging
import signal
from pathlib import Path

from .config import load_config
from .bridge import MultiBridge


def main() -> None:
    parser = argparse.ArgumentParser(description="Victron BLE Instant Readout to MQTT gateway")
    parser.add_argument("-c", "--config", required=True, help="Path to config TOML")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    asyncio.run(run(Path(args.config)))


async def run(config_path: Path) -> None:
    config = load_config(config_path)
    bridge = MultiBridge(config)
    adapter = config.bluetooth.adapter
    if config.bluetooth.backend == "hci":
        from .hci_scanner import HciVictronScanner

        scanner = HciVictronScanner(config.devices, bridge, adapter)
    elif config.venus_dbus.enabled:
        from .bluez_scanner import BluezVictronScanner

        adapter_path = "/org/bluez/" + ("hci0" if adapter == "auto" else adapter)
        scanner = BluezVictronScanner(config.devices, bridge, adapter_path)
    else:
        from .scanner import VictronMqttScanner

        scanner = VictronMqttScanner(config.devices, bridge, None if adapter == "auto" else adapter)
    stop_event = asyncio.Event()

    runs_until_stopped = getattr(scanner, "runs_until_stopped", False)
    if not runs_until_stopped:
        loop = asyncio.get_running_loop()
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(stop_signal, stop_event.set)
            except NotImplementedError:
                pass

    try:
        bridge.connect()
        await scanner.start()
        if not runs_until_stopped:
            await stop_event.wait()
    finally:
        try:
            await scanner.stop()
        finally:
            bridge.close()


if __name__ == "__main__":
    main()
