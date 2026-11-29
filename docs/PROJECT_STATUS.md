# Project Status

## Working

- BlueZ scanner with asynchronous discovery recovery for Venus OS.
- Optional passive raw HCI receiver with support for both LE advertising event formats.
- Vendored Victron Instant Readout parser/decrypt path.
- Venus OS D-Bus output.
- Optional MQTT output.
- Optional InfluxDB v2 output.
- Dependency-light config parsing for Venus OS environments without `tomllib`/`tomli`.
- Venus OS 3.70 daemontools persistence via `/data/rc.local` boot hook.
- Orion XS unknown `OffReason` fallback to raw integer values.

## Validation Status

The previous installation on Cerbo GX was verified on hardware by the local session. The revision reconciled with Dewieinns and the new Bluetooth branches have Cloud test results. The performance of the raw HCI socket, native scan reuse and BMS coexistence on Cerbo GX await local hardware validation. See the [technical report](BLUETOOTH_REPORT.md).

## Supported Device Classes

- SmartShunt
- Orion XS
- Smart Battery Sense
- SmartSolar / MPPT
- SmartCharger / AC charger

## Next Good Improvements

- Improve runit logging directory creation on Venus OS.
- Add a `status` helper command that checks all configured `/Connected` paths.
- Consider a project rename if MQTT is no longer the primary output.
