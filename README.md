# Victron BLE D-Bus Gateway

Community-maintained Python gateway for Victron Energy Instant Readout BLE advertisements.

It listens for encrypted Victron BLE advertisements, decrypts them locally using the configured advertisement keys, and publishes the decoded values as native Venus OS D-Bus services. MQTT and InfluxDB outputs are still available, but the main target is now Venus OS: the devices can appear in the Venus GUI and can be forwarded naturally by the Victron stack.

The project vendors the BLE parser logic from [`victron_ble`](https://github.com/keshavdv/victron-ble) and avoids package installs on Venus OS where possible. Advertisement keys are not brute-forced: each key must be retrieved from VictronConnect for a device you own/administer.

## About this fork

This repository builds on [Dewieinns/VenusOS_BLE](https://github.com/Dewieinns/VenusOS_BLE), itself a fork of [mk4001/VenusOS_BLE](https://github.com/mk4001/VenusOS_BLE). The gateway, its Venus D-Bus mappings and its documentation are MK4001's work; the BLE parser is [keshavdv/victron-ble](https://github.com/keshavdv/victron-ble). Dewieinns added fixes found while running it against a Blue Smart IP65 12/5 charger on a Raspberry Pi 3B with Venus OS v3.85, each on its own branch and offered upstream as a pull request:

| Branch | Fix |
|---|---|
| `fix/rc-local-boot-hook` | The `/data/rc.local` hook was written with broken quoting, so the service did not return after a reboot. |
| `fix/numeric-state-and-error` | `/State` and `/ErrorCode` were published as strings for many values; Venus OS expects numeric codes. |
| `fix/charger-output-count` | `/NrOfOutputs` was fixed at 3; it now follows the outputs the charger actually reports. |
| `fix/clear-values-on-disconnect` | Readings stayed at their last values after a device stopped advertising (upstream issue #3). |
| `fix/vedbus-register` | Services claimed their D-Bus name before their paths existed. |
| `fix/clean-shutdown` | The process ignored SIGTERM, so `svc -d` / `svc -t` could not stop it. |
| `chore/gitignore-and-lf` | Ignore Python caches and the live `config.toml`; keep LF endings for the Venus scripts. |

The table documents the inherited fixes. [Project status](docs/PROJECT_STATUS.md) records validation for this repository.

## Current Status

BlueZ and HCI passed short hardware tests with a Blue Smart IP22 12/30 on Cerbo GX running Venus OS 3.85, ARMv7l and Python 3.12.15. Both backends decoded and published telemetry to D-Bus. SystemCalc counted the charger's DC power once, and rollback restored valid readings on the original BlueZ installation. The [project status](docs/PROJECT_STATUS.md#validation-status) lists the remaining hardware tests.

Earlier Raspberry Pi tests covered Venus OS 3.70/3.73/3.80-class installations with Python 3.12. The Venus D-Bus path does not require `pip`.

Supported D-Bus device mappings:

| Device family | `device_type` | Venus service | Main paths |
| --- | --- | --- | --- |
| SmartShunt / battery monitor | `battery` | `com.victronenergy.battery.<id>` | `/Dc/0/Voltage`, `/Dc/0/Current`, `/Dc/0/Power`, `/Soc` |
| Smart Battery Sense | `battery` | `com.victronenergy.battery.<id>` | `/Dc/0/Voltage`, `/Dc/0/Temperature` |
| Orion XS DC-DC charger | `orion_xs` | `com.victronenergy.dcdc.<id>` | `/Dc/0/*`, `/Dc/In/*`, `/State`, `/ErrorCode` |
| SmartSolar / MPPT | `smartsolar` | `com.victronenergy.solarcharger.<id>` | `/Dc/0/*`, `/Yield/Power`, `/History/Daily/0/Yield` |
| SmartCharger / AC charger | `smartcharger` | `com.victronenergy.charger.<id>` | `/Dc/0..2/*`, `/Ac/In/1/Current`, `/Temperature` |

Other Victron Instant Readout payloads may already parse via the vendored `victron_ble` package, but may need a D-Bus mapping before the Venus GUI can use them properly.

## Hardware Target

- Cerbo GX, verified on Venus OS 3.85 with ARMv7l
- Raspberry Pi running Venus OS, tested with Raspberry Pi 3B+
- Raspberry Pi Zero 2 W / 3 / 4 / 5 running regular Linux
- Any Linux host with BlueZ and Bluetooth LE support

BLE range matters. If a device is configured but remains `/Connected = 0`, move the Raspberry Pi closer or improve the antenna/radio placement before debugging the parser.

## Venus OS Quick Start

Copy the project to Venus OS:

```bash
scp -r . root@venus.local:/data/victron-ble-dbus
```

On Venus OS:

```bash
cd /data/victron-ble-dbus
cp examples/config.venus.example.toml config.toml
vi config.toml
PYTHONPATH=src python3 -m victron_ble_mqtt_gateway --config config.toml -v
```

When the manual run works, install the daemontools service:

```bash
cd /data/victron-ble-dbus
./venus-os/install-service.sh
```

On Venus OS 3.70 the runtime `/service` directory may not keep custom service links across reboot. The installer also writes a persistent boot hook in `/data/rc.local` that recreates `/service/victron-ble-dbus` and starts the service after boot.

After install, verify:

```bash
svstat /service/victron-ble-dbus
dbus -y | grep -i -E 'smartshunt|orion|sense|solar|charger'
```

Service control on Venus OS:

```bash
svc -u /service/victron-ble-dbus   # start/up
svc -d /service/victron-ble-dbus   # stop/down
svc -t /service/victron-ble-dbus   # terminate/restart
```

Stop a manual foreground run with Ctrl+C.

## Configuration

Each device needs:

- `id`: stable local identifier used in D-Bus service names and MQTT topics
- `name`: readable name shown in D-Bus paths such as `/ProductName` and `/CustomName`
- `address`: BLE MAC address
- `advertisement_key`: 32-character hex Instant Readout key from VictronConnect
- `device_type`: D-Bus mapping type; defaults to `battery`

Example:

```toml
[[devices]]
id = "smartshunt"
name = "SmartShunt"
address = "AA:BB:CC:DD:EE:FF"
advertisement_key = "0123456789abcdef0123456789abcdef"
device_type = "battery"
```

Known `device_type` values:

```text
battery       SmartShunt, BMV-like monitors, Smart Battery Sense fallback
orion_xs      Orion XS / DC-DC charger mapping
smartsolar    SmartSolar / MPPT mapping
smartcharger  AC charger mapping
```

Aliases accepted by the code include `dcdc`, `dc_dc`, `solar_charger`, `solarcharger`, `mppt`, `ac_charger`, and `charger`.

### Bluetooth backend

Existing configurations use BlueZ. BlueZ is the chosen Bluetooth stack for the Cerbo GX deployment with BLE BMS, and reliability is the active review path. Passive HCI development is on hold. The configuration below documents the retained trial backend. [BlueZ operating architecture](docs/BLUEZ_ARCHITECTURE.md)

The passive Linux HCI receiver can be selected with:

```toml
[bluetooth]
backend = "hci"
adapter = "auto"
```

HCI requires an external scan running on the same controller. On Cerbo GX, native `dbus-ble-sensors` supplied the scan with **Bluetooth Sensors** enabled and **Continuous scanning** disabled. Verify that the scan delivers LE advertising reports while the gateway is stopped. BlueZ's `Discovering` property reflects BlueZ-managed discovery and cannot establish whether the controller is receiving reports. [Enable and verify native Bluetooth scanning](docs/VENUS_OS.md#enable-and-verify-native-bluetooth-scanning).

The listener needs PyGObject/GLib and the process needs permission to receive raw LE Meta events (normally `CAP_NET_RAW` on Linux). `auto` opens one controller, trying available indexes in ascending order. Set `adapter = "hci0"` or another controller name to pin the receiver to the controller used by the scanner. With the native BlueZ backend, the default Venus controller is `hci0`.

When the scan stops, HCI waits for traffic to resume and D-Bus measurements expire normally. To roll back, set `backend = "bluez"` or remove the entire `[bluetooth]` section, then restart the gateway. See the [Venus OS deployment guide](docs/VENUS_OS.md) for scan ownership and rollback details.

## D-Bus Checks

List services:

```bash
dbus -y | grep -i -E 'battery|dcdc|solar|charger'
```

Check representative values:

```bash
dbus -y com.victronenergy.battery.smartshunt /Connected GetValue
dbus -y com.victronenergy.battery.smartshunt /Dc/0/Voltage GetValue

dbus -y com.victronenergy.dcdc.orion_xs /Dc/0/Voltage GetValue
dbus -y com.victronenergy.dcdc.orion_xs /Dc/In/V GetValue

dbus -y com.victronenergy.battery.smart_battery_sense /Dc/0/Temperature GetValue

dbus -y com.victronenergy.solarcharger.smartsolar /Yield/Power GetValue

dbus -y com.victronenergy.charger.smartcharger /Dc/0/Current GetValue
dbus -y com.victronenergy.charger.smartcharger /Temperature GetValue
```

The bridge sets `/Connected` to `0` and clears live readings when no valid Victron advertisement is received for `connected_timeout_seconds`.

For Orion XS, unknown `OffReason` values are kept as raw integers instead of failing the parse. For example, `/DeviceOffReason = 129` is valid output when the device reports a newer or undocumented off reason.

## Regular Linux / MQTT / InfluxDB

On regular Raspberry Pi OS or another Linux distribution, install the package in a virtual environment:

```bash
sudo apt update
sudo apt install -y python3-venv bluetooth bluez
python3 -m venv .venv
. .venv/bin/activate
pip install .
cp examples/config.example.toml config.toml
victron-ble-mqtt-gateway --config config.toml -v
```

MQTT and InfluxDB outputs are optional. They can be enabled alongside or instead of Venus D-Bus in `config.toml`. Install `paho-mqtt` or `influxdb-client` for the outputs you enable. A Linux installation using BlueZ without Venus D-Bus uses `bleak`. The HCI receiver uses the system GLib introspection bindings. The vendored Instant Readout parser uses `cryptography`.

### MQTT

With `base_topic = "victron"` and `id = "smartshunt"`:

```text
victron/gateway/status
victron/smartshunt/status
victron/smartshunt/state
victron/smartshunt/voltage
victron/smartshunt/current
victron/smartshunt/soc
victron/smartshunt/rssi
victron/smartshunt/updated_at
```

### InfluxDB v2

The gateway can write to InfluxDB v2.x, including InfluxDB 2.5.1, using the `/api/v2/write` API.

```toml
[influxdb]
enabled = true
url = "http://influxdb.example.invalid:8086"
token = "paste-your-influxdb-token-here"
org = "home"
bucket = "victron"
measurement = "victron_ble"
```

## Systemd

For non-Venus Linux installs, an example unit is provided:

```bash
sudo cp systemd/victron-ble-mqtt-gateway.service /etc/systemd/system/
sudo cp config.toml /etc/victron-ble-mqtt-gateway.toml
sudo systemctl daemon-reload
sudo systemctl enable --now victron-ble-mqtt-gateway
journalctl -u victron-ble-mqtt-gateway -f
```

## Getting Advertisement Keys

In VictronConnect:

1. Open the device.
2. Open settings.
3. Open Product Info.
4. Enable Instant Readout over Bluetooth.
5. Open/show Instant Readout details.
6. Copy the MAC address and advertisement key.

Keep keys private. Do not commit real keys to GitHub.

## Troubleshooting

### No Bluetooth adapter

If startup fails with `No powered Bluetooth adapters found`, BlueZ does not see an enabled adapter.

```bash
sudo systemctl enable --now bluetooth
rfkill list bluetooth
sudo rfkill unblock bluetooth
bluetoothctl show
```

Inside `bluetoothctl`, if `Powered: no`:

```text
power on
quit
```

On Raspberry Pi, also check that Bluetooth is not disabled in `/boot/firmware/config.txt` or `/boot/config.txt` with an overlay such as `dtoverlay=disable-bt`.

### Venus OS service disappears after reboot

On some Venus OS 3.70 installations `/service/victron-ble-dbus` is not persistent after reboot. Run the installer from `/data/victron-ble-dbus`; it writes a boot hook to `/data/rc.local`:

```bash
cd /data/victron-ble-dbus
./venus-os/install-service.sh
cat /data/rc.local
```

After reboot, check:

```bash
svstat /service/victron-ble-dbus
dbus -y | grep -i -E 'smartshunt|orion|sense|solar|charger'
```

If the service link is missing, run `/data/rc.local` manually to diagnose:

```bash
sh -x /data/rc.local
ls -l /service/victron-ble-dbus
```

### BlueZ discovery methods missing on Venus OS

The gateway retries failed discovery asynchronously, from 1 second up to 60 seconds between attempts. It keeps listening for live BlueZ device events during retries. When a build reports that discovery filtering is unsupported, the gateway also tries discovery without a filter. The gateway uses a private D-Bus connection for discovery so BlueZ can release that session when the process stops.

An announcement can refresh device availability even when its measurements are identical to the previous announcement. RSSI-only updates do not refresh availability. A valid reading also clears individual D-Bus measurement paths when the device reports those measurements as unavailable.

### Device configured but values stay empty

- Confirm the address matches the BLE MAC from Instant Readout details.
- Confirm the `advertisement_key` is exactly 32 hex characters.
- Run with `-v` and look for `Parsed Victron advertisement from ...`.
- Move the Raspberry Pi closer to the Victron devices.
- Check `/Connected`; `0` means no valid advertisement has been seen within the timeout.

### Bus name already exists

Stop any previous foreground run with Ctrl+C or send SIGTERM to its process. To stop the supervised instance, use `svc -d /service/victron-ble-dbus`.

## Project maintenance

See the [changelog](CHANGELOG.md), [contribution guide](CONTRIBUTING.md), [security policy](SECURITY.md) and [release policy](docs/RELEASE_POLICY.md).
