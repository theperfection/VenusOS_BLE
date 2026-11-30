# Venus OS Deployment

This project can run directly on Venus OS and publish decoded Victron BLE Instant Readout values as local D-Bus services.

## Directory Layout

Recommended install path:

```bash
/data/victron-ble-dbus
```

The daemontools service scripts in `venus-os/` assume that path.

## Manual Test

```bash
cd /data/victron-ble-dbus
cp examples/config.venus.example.toml config.toml
vi config.toml
PYTHONPATH=src python3 -m victron_ble_mqtt_gateway --config config.toml -v
```

A healthy run logs parsed advertisements and D-Bus updates.

## Service Install

```bash
cd /data/victron-ble-dbus
./venus-os/install-service.sh
svc -u /service/victron-ble-dbus
```

The installer creates the runtime service link:

```text
/service/victron-ble-dbus -> /data/victron-ble-dbus/venus-os/service
```

On Venus OS 3.70 this link may disappear after reboot because `/service` can be rebuilt. The installer also writes an idempotent boot hook to `/data/rc.local` so the link is recreated and the service is started at boot.

Verify the hook:

```bash
cat /data/rc.local
```

Expected block:

```sh
# BEGIN victron-ble-dbus
mkdir -p /var/log/victron-ble-dbus
if [ ! -e "/service/victron-ble-dbus" ] && [ ! -L "/service/victron-ble-dbus" ]; then
  ln -s "/data/victron-ble-dbus/venus-os/service" "/service/victron-ble-dbus"
fi
if [ "$(readlink "/service/victron-ble-dbus" 2>/dev/null)" = "/data/victron-ble-dbus/venus-os/service" ]; then
  svc -u "/service/victron-ble-dbus" 2>/dev/null || true
fi
# END victron-ble-dbus
```

Stop/restart:

```bash
svc -d /service/victron-ble-dbus
svc -t /service/victron-ble-dbus
```

## Reboot Persistence Test

Reboot persistence remains pending on the Cerbo GX candidate revisions. After installing, reboot Venus OS and check that the service and D-Bus services return:

```bash
reboot
```

After reconnecting:

```bash
svstat /service/victron-ble-dbus
dbus -y | grep -i -E 'smartshunt|orion|sense|solar|charger'
```

Expected service status:

```text
/service/victron-ble-dbus: up (pid ...) ... seconds
```

If `/service/victron-ble-dbus` is missing, run:

```bash
sh -x /data/rc.local
ls -l /service/victron-ble-dbus
svstat /service/victron-ble-dbus
```

If a foreground test process is still alive and keeps a D-Bus name busy, stop it with Ctrl+C or SIGTERM.

## D-Bus Service Names

```text
com.victronenergy.battery.<id>
com.victronenergy.dcdc.<id>
com.victronenergy.solarcharger.<id>
com.victronenergy.charger.<id>
```

List active services:

```bash
dbus -y | grep -i -E 'battery|dcdc|solar|charger'
```

## Health Checks

```bash
dbus -y com.victronenergy.battery.smartshunt /Connected GetValue
dbus -y com.victronenergy.dcdc.orion_xs /Connected GetValue
dbus -y com.victronenergy.solarcharger.smartsolar /Connected GetValue
dbus -y com.victronenergy.charger.smartcharger /Connected GetValue
```

`1` means a valid advertisement has been decoded recently. `0` means no advertisement was received within `connected_timeout_seconds`.

## Notes

- Venus OS already includes `dbus`, `gi`, and Victron `vedbus.py`.
- The Venus D-Bus mode does not require MQTT, InfluxDB, `bleak`, or `pip`.
- BLE placement matters. Move the Raspberry Pi closer before assuming a parser/config problem.


## BlueZ Compatibility Notes

The scanner retries failed BlueZ discovery calls while continuing to listen for live device events. If discovery filtering is unsupported, it tries starting discovery without the filter. Recovery from `NotReady` passed in the isolated integration fixture. Reproducing that recovery on Cerbo GX hardware remains pending.

Use `/Connected` to determine whether the gateway is receiving valid readings. When a reading omits an unavailable measurement, its D-Bus path becomes invalid even while the device remains connected. When readings stop entirely, all dynamic measurements are invalidated at the configured timeout.


## Passive HCI Reception

The raw socket and LE Meta filter worked on Cerbo GX with Venus OS 3.85, ARMv7l and Python 3.12.15. HCI requires an external scanner active on the same controller. BlueZ remains the default.

### Enable and verify native Bluetooth scanning

1. In the Cerbo GX console, open **Settings → Integrations → Bluetooth Sensors** and turn on **Enable**. In the section for Bluetooth adapters, identify the controller to use. Keep **Continuous scanning** off for the configuration tested on Venus OS 3.85. [Victron Cerbo GX configuration manual](https://www.victronenergy.com/media/pg/Cerbo_GX/en/configuration.html)
2. Stop the gateway with `svc -d /service/victron-ble-dbus` and confirm it is down with `svstat /service/victron-ble-dbus`. Keep `dbus-ble-sensors` running. Check its local log for the controller it opened.
3. With the gateway stopped, observe the controller with a receive-only HCI monitor. Where BlueZ's monitor tool is available, run `btmon --index 0` locally for `hci0` and inspect events for **LE Advertising Report** or **LE Extended Advertising Report**. Use the number for the controller you intend to use. Stop the monitor with Ctrl+C. Keep raw events and device identifiers local.
4. Check that advertising reports arrive with the gateway down. The hardware trial saw 140 LE reports in 38.02 seconds on `hci0`, including 38 valid charger reports, while BlueZ showed `Discovering=false`. A separate window showed zero LE reports in 30.18 seconds with `Discovering=true`. That window does not establish the cause of the silence. Use observed reports to verify reception and use `/Connected` after startup to confirm valid readings from the configured device.

### Select the HCI backend

With the gateway stopped, add this section once to the existing configuration:

```toml
[bluetooth]
backend = "hci"
adapter = "auto"
```

Start the service with `svc -u /service/victron-ble-dbus`. The log reports the selected HCI index. With multiple controllers, use an explicit `adapter` such as `"hci0"` if the native scan and the desired devices use that controller. Automatic selection keeps the first controller it could open in ascending index order while its socket remains usable. It selects again when that controller disappears or its socket fails. A pinned controller is reopened when its index becomes available.

HCI receives LE Advertising Report and LE Extended Advertising Report events. It accepts complete, well-formed reports for configured devices. Fragmented extended payloads are discarded. Controller or scanner duplicate filtering can still affect what reaches userspace. The gateway considers each valid received announcement fresh, including identical measurements.

The Linux raw socket subscribes to local events. Scan ownership remains with the external scanner, and the HCI backend only reads its socket. On a system with no active scan, the receiver waits and reports sustained silence. Silence can also indicate an absence of radio traffic. If `/Connected` drops to zero, check that the external scanner is running on the selected controller and that the charger can be heard. See the [technical report](BLUETOOTH_REPORT.md) for scan management alternatives and hardware checks.

### Roll back the gateway to BlueZ

1. Stop the gateway with `svc -d /service/victron-ble-dbus`.
2. Set `backend = "bluez"` or remove `[bluetooth]` to restore the legacy defaults. Review any explicit controller selection when changing backends.
3. Restart with `svc -u /service/victron-ble-dbus` and confirm `/Connected = 1` and fresh readings. Roll back the installed code to the previously validated revision if needed. Keep the gateway stopped while replacing the code.

The hardware trial restored the original BlueZ revision, configuration and permissions, and confirmed valid telemetry. The boot hook was preserved. Bluetooth Sensors and Continuous scanning were restored to their initial disabled settings during the trial. Restore your own recorded settings when rolling back.
