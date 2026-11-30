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

BlueZ passed on `bfc3efd` and `26e258a`. HCI passed on `26e258a` with the native Bluetooth Sensors scan running on the same controller and Continuous scanning disabled. The test used a Blue Smart IP22 12/30 on Cerbo GX with Venus OS 3.85, ARMv7l, kernel 6.12.90-venus-6 and Python 3.12.15. ARMv7l reception through the raw socket and LE Meta filter was verified.

A passive observer captured LE reports on `hci0` while the gateway was stopped. Both backends published one charger service and SystemCalc counted its DC contribution once. Rollback restored the original BlueZ revision, settings and valid telemetry. BlueZ remains the default backend. The [technical report](BLUETOOTH_REPORT.md#collaudo-hardware-su-cerbo-gx) records the resource measurements and the limits of the short, sequential comparison.

The operating architecture uses BlueZ for both Victron advertising and BMS GATT. Short follow-up trials exercised the two gateway candidates with an active Humsienk BMS. Reliability is the active review path, while HCI development and review are on hold. The pending candidate checks below are being pursued for BlueZ. [Architecture decision](BLUEZ_ARCHITECTURE.md)

### Pending hardware validation

- Repeated BLE BMS GATT reconnects, gateway lifecycle checks and measured telemetry gaps after the short coexistence trials.
- Long-duration operation.
- Telemetry expiry and recovery after real radio or scanner loss.
- Persistence across a Cerbo reboot.
- Recovery from `NotReady` on real hardware.
- Visual GUI v2 validation and verification of individual VRM attributes on the candidate revisions. The VRM logger contacted the server with an empty queue during the test.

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
