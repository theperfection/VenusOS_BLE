# VenusOS_BLE Bluetooth technical report

## Scope and revisions

The work started at `7f35006a06c502802758b76f8d6d31144294c9dd` on `fix/reliability`. The target is Cerbo GX with Venus OS 3.85, ARMv7l, Python 3.12.15, BlueZ 5.72, GLib, D-Bus and daemontools. An earlier installation was validated locally with a Blue Smart IP22 12/30 for GUI v2, VRM, DC power balance, measurement expiry and recovery, service management and installation. The public candidates passed Cloud checks and short hardware trials. Those results cover different revisions and scopes.

## Bluetooth architecture

| Function | BlueZ D-Bus | Passive HCI receiver |
| --- | --- | --- |
| Reception | Live `ObjectManager.InterfacesAdded` and `Device1.PropertiesChanged` events with `ManufacturerData` on the selected controller. | Local copies of LE Meta events via `HCI_CHANNEL_RAW`, including legacy and extended reports. |
| Scan ownership | One session and filter per D-Bus sender. BlueZ coordinates clients using its API. | An external service controls scan parameters and runs the scan. The gateway reads incoming reports. |
| Repeats | `DuplicateData=true` requests repeated data notifications. Other stack layers can still affect delivered events. | Delivered reports depend on controller and scanner policy. Each valid report refreshes measurement age, including repeated values. |
| GATT | BMS clients can connect through BlueZ or another stack. Connections and scanning share radio scheduling. | The gateway opens no GATT connections. Reception resumes on incoming events after a scan interruption. |
| Measurement validity | Venus uses monotonic time since the last valid decode. | Same expiry logic. Controller silence is a separate diagnostic. |

`Discovering` reports BlueZ-managed discovery. An externally controlled raw HCI scan may be invisible to it. GATT scheduling, firmware, the controller and kernel policy can affect scanning. A passive raw socket shares event delivery without acquiring the controller. Linux can restrict the LE Meta filter mask for unprivileged clients, so the gateway checks the effective mask. [API Adapter di BlueZ 5.72](https://github.com/bluez/bluez/blob/5.72/doc/org.bluez.Adapter.rst) · [Gestione della discovery in BlueZ 5.72](https://github.com/bluez/bluez/blob/5.72/src/adapter.c) · [Socket HCI Linux](https://github.com/torvalds/linux/blob/v6.6/net/bluetooth/hci_sock.c)

### Native scanning and coexistence

The public `dbus-ble-sensors` source at `b2d17e7` (v0.37) manages HCI controllers and configures passive LE scanning with a 15 × 0.625 ms window. Its interval is 90 units or 15 with Continuous scanning. It tries a random local address before falling back to a public address, disables duplicate filtering and periodically re-enables the scan every ten seconds. Those parameters describe the inspected source. On the tested Venus OS 3.85 system, native reception worked with Continuous scanning disabled. [Sorgente Victron `ble-scan.c`](https://github.com/victronenergy/dbus-ble-sensors/blob/b2d17e762f9ebdd246f1328260b0acc950ca49c0/src/ble-scan.c)

Victron issue #12 describes conflicting discovery state when raw HCI scan commands run alongside BlueZ D-Bus. PR #13 addresses Bluetooth 5 controllers that reject extended procedures when legacy scanning is configured. Parsing extended reports does not resolve that interaction. Coexistence with the actual BMS drivers and repeated GATT connections is pending. [dbus-ble-sensors #12](https://github.com/victronenergy/dbus-ble-sensors/issues/12) · [dbus-ble-sensors #13](https://github.com/victronenergy/dbus-ble-sensors/pull/13) · [Venus #1597](https://github.com/victronenergy/venus/issues/1597)

### MiSaren reference and licensing

MiSaren `63c0cec` uses libc through `ctypes` for Python builds without `socket.AF_BLUETOOTH`. It filters LE Meta events, parses both report formats, integrates with GLib and discovers controllers via sysfs. Its listener opens multiple controllers and tests recovery using socket pairs and synthetic frames. Its watchdog and device-control code can send commands affecting the global scan. This fork uses a single controller, checks the effective filter, validates lengths and multiple reports, and monitors silence and socket availability. [Listener MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/victronble/hci.py) · [Architettura e test MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/docs/design.md)

This repository and MiSaren use MIT. The vendored parser is attributed to `keshavdv/victron-ble` under the Unlicense. Venus already provides the MIT-licensed `velib_python` dependency. The inspected `dbus-ble-sensors` root and scan source did not contain a license declaration. MiSaren, BlueZ, Victron and Linux are technical references. The receiver is implemented in this repository against the protocol and Linux ABI. [Licenza MiSaren](https://github.com/MiSaren/venus-os-victron-ble/blob/63c0cec1b927f2e3dc7f9e7cbb16e541de17ffb4/LICENSE) · [Licenza del parser](https://github.com/keshavdv/victron-ble/blob/main/LICENSE) · [Licenza velib_python](https://github.com/victronenergy/velib_python/blob/master/LICENSE)

### When an external scan is unavailable

| Strategy | Status |
| --- | --- |
| Reuse an external scan | Implemented. The scanner must use the same controller. |
| Wait and resume on incoming traffic | Implemented. Telemetry expires during silence. Reports from other manufacturers can indicate radio activity. `/Connected` requires a valid report from the configured device. |
| Automatic BlueZ fallback | Deferred. Silence can reflect a missing scan, low traffic, duplicate filtering or a GATT pause. Explicit `backend = "bluez"` remains available. |
| Raw HCI scan commands | Deferred. These can change global scan state and affect other scanners or GATT. |

## Reliability and upstream differences

- **BlueZ discovery.** The starting revision used synchronous calls and could continue after a first error. GLib now retries asynchronously with delays of 1, 2, 4, 8, 16, 32 and up to 60 seconds. Live events remain subscribed. Filtering can recover after discovery starts. Adapter availability or BlueZ owner changes invalidate old replies. On `InProgress`, the private sender releases its own session where possible before retrying. SIGTERM and SIGINT cancel retries, and closing the private connection releases its discovery.
- **Venus telemetry.** A valid report clears unavailable battery, SmartSolar and Orion XS measurements. Derived power clears when an input is unavailable. Numeric zero is preserved. Absence of announcements invalidates dynamic paths after timeout. RSSI updates without manufacturer data do not refresh validity.
- **Linux without Venus D-Bus.** The inherited path imported the missing `BaseScanner`. The Linux BlueZ path now uses Bleak's public API and the shared decoder. MQTT and InfluxDB retain their output structure through the existing bridge.
- **HCI.** The receiver validates HCI framing and manufacturer data and accepts configured Victron Instant Readout devices. It shares AES-CTR decoding and outputs, integrates bounded socket reads with GLib, and reopens a lost socket. It drops malformed or truncated reports and fragmented extended payloads. AES-CTR uses the existing one-byte key check.
- **Inherited Git history.** Dewieinns `3d26f1b` already includes boot hook, numeric state, output count, registration, expiry and shutdown fixes. The reconciled fork baseline adds boot repairs, AC charger expiry, a private BlueZ connection and the audit. The AC mapping preserves one charger service and calculates DC power per output. SystemCalc sums voltage times current from output 0 of charger services. MK4001 PR #2 proposed a parallel `dcsource` mapping and is outside this change. [Dewieinns](https://github.com/Dewieinns/VenusOS_BLE/tree/3d26f1b932153ea34d7cf994afa5a9b16f8cf9f6) · [mk4001 #2](https://github.com/mk4001/VenusOS_BLE/pull/2) · [mk4001 #3](https://github.com/mk4001/VenusOS_BLE/issues/3) · [mk4001 #11](https://github.com/mk4001/VenusOS_BLE/issues/11) · [Aggregazione charger in SystemCalc](https://github.com/victronenergy/dbus-systemcalc-py/blob/11c6f8d07f835cc773c3cd7d4c25ac3fe2aec033/dbus_systemcalc.py#L691-L711)

## Automated verification

The table reports statement and branch coverage for `src`. Isolated D-Bus integration runs independently of pytest.

| Check | Baseline `7f35006` | Reliability `bfc3efd` | HCI `3683956` |
| --- | --- | --- | --- |
| Tests passed | 16 | 25 | 39, including two tests with Bleak 1.1.1 installed outside the checkout |
| Overall coverage | 50% | 54% | 69% |
| `bluez_scanner.py` | 49% | 76% | 79% |
| `venus_dbus.py` | 79% | 88% | 88% |
| `hci.py` / `hci_scanner.py` / `advertisements.py` | — | — | 94% / 83% / 95% |
| Python and shell syntax | OK | OK | OK |
| ShellCheck 0.10.0 | OK | OK | OK |
| Ruff 0.13.2 | One unused import in `influxdb.py` | OK | OK |
| Isolated D-Bus integration | Original Cloud fixture, reception and expiry with simulated discovery | Repository fixture in BlueZ mode, recovering from a filter error and `NotReady` | Repository fixture, BlueZ and HCI |

Cloud uses Python 3.12.14. The integration uses actual `velib_python`, a synthetic AES-CTR charger and an isolated bus. It verifies release of just the gateway's BlueZ session, numeric state, a single charger service, 32 W with repeated reports, expiry, recovery with identical bytes and clean shutdown. A socket pair feeds H4 legacy and extended events to GLib. Unit tests cover controller loss and return, an insufficient HCI filter, malformed or multiple reports and exit during retries. Installer and audit tests are included.

Run integration with Python, dbus-python, PyGObject, cryptography and a public `velib_python` checkout.

```sh
PYTHONPATH=src dbus-run-session -- python3 -B tests/integration_bluetooth.py "$VELIB_PATH"
```

Use `--bluez-only` to exercise just BlueZ. The current fixture covers asynchronous discovery and private-session cleanup. The original Cloud fixture assumed one discovery attempt and an explicit stop call.

### Publication audit

The full-clone audit used Gitleaks 8.30.1, reachable Git objects and the worktree. The functional HCI commit was audited with both feature and reliability refs and covered 294 objects, 411 contents and 119 paths. Run the existing audit on the exact published refs for each change and complete the private review locally. The local session conducted the Cerbo operations.

## Configuration and rollback

BlueZ is the default. Select `backend = "hci"` under `[bluetooth]` for passive reception. `adapter = "auto"` chooses one openable controller starting at the lowest index. Pin the controller when needed, such as `adapter = "hci0"`. A raw socket can open without an external scan. Receiving LE Meta normally requires `CAP_NET_RAW`.

For rollback, stop the gateway, set `backend = "bluez"` or remove the Bluetooth section and restart. If necessary, restore the previously verified revision with the service stopped. Check `/Connected` and fresh readings. [Venus deployment guide](VENUS_OS.md#passive-hci-reception)

## Cerbo GX hardware validation

The local trial verified receipt, decoding and D-Bus publication for a Blue Smart IP22 12/30 on Venus OS 3.85, ARMv7l, kernel 6.12.90-venus-6 and Python 3.12.15. BlueZ passed on `bfc3efd66538d8005a88049ae1cb70f799168c77` and `26e258a3a1d92130a58ebd803c5e6874a59970bc`. HCI passed on `26e258a3a1d92130a58ebd803c5e6874a59970bc` with native scanning on the same controller, including raw socket opening and the LE Meta filter on ARMv7l. The source is the anonymized local hardware report.

### Initial session with native Bluetooth Sensors off

BlueZ discovery owned the scan while the gateway was running. With the gateway stopped and the controller powered, a passive observer saw zero reports in 14 s. HCI with no external scan saw zero reports, reported silence and remained disconnected with invalid measurements. During 38 s of passive observation, no HCI commands, discovery requests, GATT connections or ATT writes were observed. Restarting the supervised HCI gateway reopened the socket without initiating discovery. The reliability candidate's BlueZ restart recovered telemetry in about 4.15 s. Switching from HCI without a scan back to BlueZ recovered it in about 8.1 s.

| Configuration | Duration (s) | Valid reports (total / per minute) | Mean / median / maximum interval (s) | D-Bus measurement events | Gateway CPU mean / peak (% of one core) | RSS mean / peak (KiB) | PSS mean / peak (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BlueZ baseline | 68.15 | 6 / 5.28 | 11.06 / 11.19 / 14.63 | 2 | 0.160 / 1.002 | 26,544 / 26,544 | 13,794 / 13,831 |
| BlueZ reliability candidate | 68.20 | 6 / 5.28 | 11.03 / 10.98 / 12.90 | 0 | 0.147 / 1.004 | 26,235 / 26,236 | 13,721 / 13,741 |
| HCI without scanning | 68.16 | 0 / 0 | — | 0 | 0.044 / 1.000 | 24,500 / 24,504 | 12,413 / 12,431 |
| HCI candidate in BlueZ mode | 40.14 | 4 / 5.98 | 10.16 / 9.93 / 11.01 | 0 | 0.175 / 1.003 | 26,288 / 26,288 | 13,798 / 13,799 |

In table order, total system CPU mean / peak was 8.91 / 34.50%, 19.63 / 63.92%, 7.81 / 25.87% and 9.13 / 20.60%. System RAM mean / peak was 335,892 / 336,444, 338,981 / 347,436, 337,184 / 340,848 and 340,048 / 340,208 KiB. Median BlueZ RSSI ranged from −36 to −34 dBm. Distinct reports could decode to identical values. No consecutive pair was byte-identical.

### Independent native scan and same-revision comparison

With Bluetooth Sensors enabled and Continuous scanning off, the native log showed `dbus-ble-sensors` opening `hci0`. With the gateway stopped and no auxiliary scanners running, a passive raw observer counted 140 LE reports in 38.02 s, including 38 valid charger reports, while `Discovering=false`. Before enabling Bluetooth Sensors, a separate 30.18 s window showed zero LE reports with `Discovering=true`. The cause of the earlier silence remains unknown. Treat `Discovering` as BlueZ state and observed LE reports as evidence of reception. [Enable and verify the native scan](VENUS_OS.md#enable-and-verify-native-bluetooth-scanning)

| Backend | Duration (s) | Valid reports (total / per minute) | Mean / median / maximum interval (s) | Identical consecutive reports | D-Bus measurement events |
| --- | ---: | ---: | ---: | ---: | ---: |
| HCI | 180.18 | 172 / 57.28 | 1.034 / 0.790 / 3.936 | 28 | 1 |
| BlueZ | 180.15 | 231 / 76.94 | 0.782 / 0.162 / 10.048 | 147 | 1 |

| Backend | Gateway CPU mean / peak (% of one core) | RSS mean / peak (KiB) | PSS mean / peak (KiB) | System CPU mean / peak (%) | System RAM mean / peak (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| HCI | 1.031 / 54.585 | 26,612 / 26,636 | 13,977 / 14,053 | 11.464 / 62.564 | 336,575 / 344,744 |
| BlueZ | 1.650 / 62.545 | 26,174 / 26,188 | 13,720 / 13,803 | 12.706 / 48.958 | 336,184 / 338,316 |

Each backend emitted one initial D-Bus measurement event and the charger remained connected. There were no timeouts or decoding errors in the observed windows. The raw observer counted 604 LE reports during HCI and 1,656 during BlueZ. In the BlueZ window, 245 raw reports were valid for the charger and 231 were exposed through D-Bus. Median RSSI was −38 dBm during HCI and −42 dBm during BlueZ.

The trial used one sequential three-minute window per backend, a single Cerbo and one charger. Radio traffic, RSSI and background load differed. Report rates include repeats and depend on where they were measured. CPU peaks include startup. HCI had lower mean CPU and higher mean RSS and PSS in these windows. These observations do not quantify run-to-run variability or establish a general backend ranking. The HCI no-scan window measures idle waiting. The runs did not isolate the contribution of byte-identical reports to keeping telemetry fresh.

### SystemCalc, integrations and rollback

Both backends produced one charger service, preserved `DeviceInstance` and created no duplicate `dcsource`. Voltage, current, state and error code were available. Derived DC power matched the single SystemCalc charger contribution. AC measurement and temperature were unavailable in the observed packets. Initially invalid readings became valid when reports arrived.

The VRM logger contacted the server with error 0 and an empty queue. GUI v2, the CAN BMS service and Bluetooth processes stayed active in the supplemental session. This evidence is separate from visual GUI v2 validation, individual VRM attributes and BLE BMS/GATT coexistence.

Rollback restored the original BlueZ revision, configuration and permissions, valid telemetry and the original disabled Bluetooth Sensors and Continuous scanning settings. The boot hook was preserved. The trial did not restart Cerbo or BlueZ or reset the controller.

## Pending hardware validation

- Active BLE BMS coexistence, including GATT connections and reconnections on the same controller.
- Long-duration testing and repeated performance comparisons under comparable conditions.
- Expiry and recovery after real radio or scan loss after acquiring telemetry.
- Persistence across a Cerbo reboot.
- Recovery from `NotReady` on real hardware. The Cloud fixture already covers it.
- Visual GUI v2 and individual VRM attributes on the candidate revisions.

## Public history and review

| Branch | Published changes |
| --- | --- |
| `fix/reliability` | `9d60f7e` retries discovery and clears unavailable readings. `bfc3efd` recovers filtering after discovery starts. |
| `feature/hci-backend` | `3683956` adds the passive backend and shared decoding. `26e258a` is the short hardware test revision. `00b6a96` documents that trial. |

The first review compares `main` with `fix/reliability`, including the reconciled baseline already in `7f35006`. The new reliability-only delta is `7f35006..fix/reliability`. The HCI review uses `fix/reliability` as base. Retarget it only after verifying its diff against an integrated reliability branch. If integration uses a squash, prepare a separate review branch with just the HCI commits. Upstream publication requires approval.
