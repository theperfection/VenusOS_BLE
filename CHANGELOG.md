# Changelog

## Unreleased

### Inherited changes

- The gateway and Venus OS mappings originate in MK4001's project. The vendored Instant Readout parser originates in `keshavdv/victron-ble`.
- The Dewieinns baseline carries fixes for service boot hooks, numeric D-Bus state and error values, charger output counts, D-Bus registration, stale readings and graceful shutdown. See the [upstream attribution and inherited fixes](README.md#about-this-fork).

### Fork reliability

- Recover Venus BlueZ discovery and filtering asynchronously with bounded retry intervals and a private discovery session.
- Clear unavailable measurement paths and derived power. Repeated valid announcements keep telemetry fresh.
- Preserve a single charger service per device. The reconciled baseline also repairs an existing managed boot hook.

### Optional HCI reception

- Keep BlueZ as the default and offer receive-only raw HCI as an opt-in backend. HCI needs an external scan on the same controller.
- Reuse the Venus native Bluetooth Sensors scan with Continuous scanning off in the configuration tested on Cerbo GX.
- Handle complete legacy and extended advertising reports, retry controller sockets, and share the decoder and publishing paths with BlueZ.

### Validation

- The reliability checkpoint passed 25 Cloud tests and a short BlueZ trial on Cerbo GX. The HCI checkpoint passed 39 Cloud tests and short BlueZ and HCI trials on Cerbo GX with Venus OS 3.85, ARMv7l and Python 3.12.15.
- Both paths published one IP22 charger contribution to SystemCalc. Rollback restored valid BlueZ telemetry. See the [hardware methods and measurements](docs/BLUETOOTH_REPORT.md#cerbo-gx-hardware-validation).
- BLE BMS and GATT coexistence, long-duration stability, expiry and recovery after real radio loss, restart persistence across a Cerbo reboot, physical `NotReady`, GUI v2 and per-attribute VRM validation remain open.
