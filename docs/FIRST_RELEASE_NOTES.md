# Draft notes for the first VenusOS_BLE fork release

Version and release date are pending release review. This is a community fork, with gateway and Venus mapping work originating in MK4001 and fixes inherited through Dewieinns. The vendored parser originates in `keshavdv/victron-ble`. [Upstream attribution](../README.md#about-this-fork)

## Changes

- Venus BlueZ discovery and filtering automatically retry transient failures. BlueZ remains the default.
- Missing measurement fields and stale readings are invalidated. Valid repeated announcements refresh availability. Each charger publishes a single contribution to the Venus DC power balance.
- Optional passive HCI receives complete legacy and extended LE reports. It uses the same Instant Readout decoder and requires an external scan on the same controller. Native Bluetooth Sensors supplied that scan on the tested Cerbo with Continuous scanning off.
- Inherited installer and supervision fixes cover boot-hook repair, service registration and graceful stops. [Changelog](../CHANGELOG.md)

## Devices and requirements

The mapped device families include SmartShunt and battery monitors, Smart Battery Sense, Orion XS, SmartSolar MPPT and SmartCharger AC devices. Venus OS deployment uses Python, D-Bus, PyGObject/GLib, cryptography and Victron `velib_python`. BlueZ is used for BlueZ discovery. Linux HCI requires raw LE Meta reception privileges, normally `CAP_NET_RAW`. Linux without Venus D-Bus uses Bleak for the default BlueZ path. MQTT and InfluxDB require their optional clients if enabled. [Supported devices](SUPPORTED_DEVICES.md) · [Requirements and usage](../README.md)

## Verification and limits

The reliability revision `bfc3efd` passed 25 Cloud tests and short BlueZ hardware testing. The HCI revision `26e258a` passed 39 Cloud tests, isolated D-Bus integration and short BlueZ and HCI hardware trials with an IP22 on Cerbo GX, Venus OS 3.85, ARMv7l and Python 3.12.15. SystemCalc counted charger DC once and rollback succeeded. Prior Raspberry Pi tests are inherited evidence for earlier revisions.

HCI needs a working external scan. Extended fragments are discarded. The short sequential hardware runs do not establish a general performance ranking. BLE BMS/GATT, prolonged operation, radio-loss recovery, Cerbo reboot persistence, hardware `NotReady`, GUI v2 and per-attribute VRM checks are still pending. [Detailed validation report](BLUETOOTH_REPORT.md#cerbo-gx-hardware-validation)

## Install and roll back

Follow the Venus deployment guide for the existing supervised service. Start with the default BlueZ configuration. To test HCI, enable and verify an external scan, choose the same controller in the gateway, and check for fresh D-Bus readings. To return to BlueZ, stop the gateway, remove the optional Bluetooth section or select `backend = "bluez"`, and restart. Restore the previous tested revision and private configuration if rolling back the code. [Deployment and rollback](VENUS_OS.md)
