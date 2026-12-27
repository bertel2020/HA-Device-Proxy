<p align="center">
  <img src="https://raw.githubusercontent.com/bertel2020/HA-Device-Proxy/main/device_proxy/icon.png" alt="Device Proxy" width="128">
</p>

<h1 align="center">Device Proxy</h1>

<p align="center"><a href="https://bertel2020.github.io/en/projects/device-proxy.html">Project page</a> · <a href="https://bertel2020.github.io/en/">All Home Assistant projects</a></p>

<p align="center">
  Share serial, USB, Modbus, EnOcean and 1-Wire devices with several programs: ser2net, a Modbus proxy, an EnOcean proxy and an owserver proxy as a Home Assistant app.
</p>

<p align="center">
  <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-App-18BCF2.svg?logo=home-assistant&logoColor=white" alt="Home Assistant App"></a>
  <a href="device_proxy/config.yaml"><img src="https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fbertel2020%2FHA-Device-Proxy%2Fmain%2Fdevice_proxy%2Fconfig.yaml&query=%24.version&label=version" alt="Version"></a>
  <img src="https://img.shields.io/badge/arch-aarch64%20%7C%20amd64-informational" alt="Architectures">
  <a href="https://github.com/bertel2020/HA-Device-Proxy/actions/workflows/ci.yml"><img src="https://github.com/bertel2020/HA-Device-Proxy/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/bertel2020/HA-Device-Proxy" alt="License"></a>
</p>

<p align="center">
  <a href="https://buymeacoffee.com/bertel2020"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-FFDD00?logo=buy-me-a-coffee&logoColor=black" alt="Buy Me a Coffee"></a>
  <a href="https://ko-fi.com/bertel2020"><img src="https://img.shields.io/badge/Ko--fi-support-FF5E5B?logo=ko-fi&logoColor=white" alt="Ko-fi"></a>
  <a href="https://paypal.me/RobertoMartins"><img src="https://img.shields.io/badge/PayPal-donate-00457C?logo=paypal&logoColor=white" alt="PayPal"></a>
</p>

<p align="center"><em><a href="https://github.com/bertel2020/HA-Device-Proxy/blob/main/README.de.md">Deutsche Version</a></em></p>

Device Proxy is a Home Assistant app (formerly add-on) that makes a device usable by several programs at once. Serial and USB devices (smart meter reading heads, Z-Wave or Zigbee sticks, RS232 devices) are shared over TCP with [ser2net 4](https://github.com/cminyard/ser2net). Modbus devices (Modbus TCP, Modbus RTU on RS485, RTU over TCP) are shared with several Modbus TCP clients through the app's own Modbus proxy. EnOcean gateways (FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH, Symcon LAN …) are shared through its own EnOcean proxy, with replay for Home Assistant restarts. A 1-Wire bus is shared through an owserver (OWFS): one in the network, or the app's own on a USB adapter of this host or on a LINK master (Link45) behind a serial bridge, with the devices on the bus and who asks what.

Everything is set up in a web interface in the sidebar: no YAML, no command line. The app's **Configuration** tab in the Supervisor stays empty on purpose; everything is in the sidebar entry **Device Proxy**. Status, live data, traces and events show what is happening on the line.

## Screenshots

<p align="center">
  <img src="screenshots/en/overview.png" alt="Connections overview" width="100%">
</p>

| Modbus device | Edit a connection |
| --- | --- |
| ![Modbus device](screenshots/en/modbus.png) | ![Edit a connection](screenshots/en/edit.png) |

| Live and recording | Import |
| --- | --- |
| ![Live and recording](screenshots/en/trace.png) | ![Import](screenshots/en/import.png) |

<p align="center">
  <img src="screenshots/en/enocean.png" alt="EnOcean gateway" width="100%">
</p>

<p align="center">
  <img src="screenshots/en/onewire.png" alt="1-Wire bus" width="100%">
</p>

## Why Device Proxy?

Many devices accept only one connection: a USB reading head on the smart meter, a Z-Wave stick, an inverter's Modbus TCP port, an RS485 bus. As soon as a second program wants the data (a second Home Assistant, evcc, an energy manager, a diagnostic tool), they get in each other's way or one of them loses.

Device Proxy sits in between. It holds the device and lets several clients use it, in turn where the protocol needs it, and shows who is connected and whether data flows. Configuration that used to live in a `ser2net.yaml` or in the options of separate apps is in one place.

## Highlights

- **Connections in a web interface**, grouped by kind in an order of your own: device from a list with stable names, templates (smart meter SML or D0, Z-Wave or Zigbee stick, Modbus), all important ser2net options and a live `ser2net.yaml` preview. Saving rebuilds only that connection; the others keep their clients.
- **Modbus proxy**: one Modbus device or RS485 bus for several Modbus TCP clients. Requests go to the device one after another and each answer back to the client that asked; timeouts, retries and pauses are adjustable, with starting values for inverters from SolarEdge, Huawei (SUN2000), Fronius, SMA, Kostal (Plenticore), Sungrow and Victron (GX). Writes only from Home Assistant and apps by default, and limited to certain registers per client if you like, a cache for reads (with a tip when clients really read the same), exceptions per unit and register, a bus scan, a register reader that turns a register into a Home Assistant entity without YAML, and an access check that tells whether a client may read or write and which rule decides. It can also only listen on an RS485 bus that has a master already and serve what it hears.
- **EnOcean gateways**: one FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH or Symcon LAN for the EnOcean Eltako integration, eo_man and PCT14 at once. Whole frames in turn, answers to the program that asked, telegrams missed during a Home Assistant restart replayed with their reception time, discovery by the integration with the gateway's model. Live frames with sender and kind, a list of senders with names of your own and a CSV export, air time against the 1 % limit, gateway test, changing the base ID (with the changes left), sending a checked frame, captures with a lock for PCT14. A second gateway with the same base ID can stand in when one fails, without the programs reconnecting. Replaces the EnOcean Proxy app.
- **1-Wire buses**: an owserver (OWFS) for Home Assistant's 1-Wire integration, owhttpd and other systems on the usual port 4304, from an owserver in the network or from a USB adapter (DS9490R, DS1490F) on Home Assistant with the app's own owserver, which is started again and the adapter reset when the DS2490 hangs, or from an iButtonLink LINK or Link45 behind a serial bridge such as a Lantronix XPort, also with the app's own owserver. Every request passes unchanged. The devices on the bus with names of your own, exact chip and the values your programs read; missing and new devices are marked and missing ones notified, iButtons on the reader come and go. Faults are spotted: the 85 °C of an unfinished conversion, sensors on parasite power, values that do not move, outliers, CRC and bus errors of the owserver. A search of the bus at once for wiring, requests and errors per computer, each read with its value in the live data, a log of the writes (who switched which output), and writes only from the computers you name.
- **Status at a glance**: device present, clients with address and bytes, data rate, last data, line errors from the driver, Modbus requests and answer times; clients that stop reading are spotted; after a failed Modbus request, what was asked and whether there is anything to do.
- **Live data and traces** without taking a client place, decoded for Modbus and in words for Z-Wave; recording to rotating files without disconnecting anyone, or only around a fault. Recordings open in the panel as a timeline with search and filters; Modbus recordings can be compared, played back as a device and downloaded as pcap for Wireshark.
- **Network devices**: HTTP or other TCP forwarded unchanged to a device and recorded, with passwords and tokens hidden on screen; one connection at a time if you like, with a template for Zigbee coordinators in the network.
- **Slow decline**: a notification when a Modbus device answers slower or fails more often than in the weeks before.
- **Smart meter tools**: SML (with CRC check) and D0 decoded, baud rate detection.
- **Backup and restore** of the whole configuration as one file (**Settings → Back up and transfer**), and **import and export**: ser2net 4 `ser2net.yaml`, ser2net 3 `ser2net.conf`, the options of the ha-modbusproxy app or a modbus-proxy file, with a preview. Or use your own `ser2net.yaml` as it is.
- **When a device hangs**: restart a connection, reset its USB adapter or cut its power through a switch in Home Assistant; by hand, from Home Assistant or automatically when no data comes.
- **Before and after saving**: the form and the questions name the running connections a change sets up again or stops and how many clients that disconnects; when a connection that worked stops after a change, one click restores the version before.
- **Events and history** (30 days, drops and availability), configuration history with differences and restore.
- **Notifications** in Home Assistant, optionally to a phone, and **entities over MQTT discovery**: one device per connection with its state and a switch.
- German and English, light and dark (following Home Assistant's theme), phone width.

## Quick start

**Requirement:** Home Assistant OS. Device Proxy is an app and needs the Supervisor, it does not run on Home Assistant Container.

1. Add this repository to Home Assistant with the button below, or under **Settings → Apps → App store → ⋮ → Repositories** with `https://github.com/bertel2020/HA-Device-Proxy`.

   [![Add the repository to My Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fbertel2020%2FHA-Device-Proxy)

2. Install **Device Proxy** and start it. Home Assistant downloads a prebuilt image for amd64 or aarch64.
3. Open **Device Proxy** in the sidebar and add a connection in three steps: pick the device or kind, check the settings, **Create and start**. The third step, and later **Overview → Addresses** on the connection's page, show the address to enter in the integration, for example `tcp://127.0.0.1:3333`, a Modbus host and port, or for the 1-Wire integration the host and port 4304.
4. Coming from ser2net or ha-modbusproxy? **Import** on the **Connections** page (also offered when adding, and under **Settings → Back up and transfer**) takes over the existing configuration with a preview.

Every page, every setting and help when something does not work: **[documentation](device_proxy/DOCS.md)** (also shown in Home Assistant on the app's Documentation tab); in German: **[Anleitung](device_proxy/DOCS.de.md)**.

## Safety in short

- The ports are plain TCP without a login. By default clients are accepted from Home Assistant, its apps and the host's own network ("My network"); the Z-Wave and Zigbee templates limit them to Home Assistant and its apps. Under **Settings → Who may connect** this can be narrowed to Home Assistant (and apps) only, and further home networks can be listed.
- Modbus connections let only Home Assistant and the apps write by default; other clients can only read. The connection's page shows who may really write, and **Tools → Check access** tells it for any address. The allowed clients of every kind follow **Who may connect** unless a connection names its own.
- ser2net's admin interface is reachable from inside the app only; the web interface is reached through Home Assistant (Ingress).
- A computer that connects for the first time is reported. Under **Settings → Clients** it gets a name or is blocked from every connection.
- 1-Wire connections let every client write, as owserver itself does; **Only these** or **Nobody** limit it, and refused writes never reach the bus.
- Diagnostics leave out IP addresses, host names, the MQTT login and personal names, also the names of 1-Wire devices.
- Found a security problem? Please report it privately, see [SECURITY.md](SECURITY.md).

## Changelog

See [device_proxy/CHANGELOG.md](device_proxy/CHANGELOG.md) for the release notes (German: [CHANGELOG.de.md](device_proxy/CHANGELOG.de.md)); Home Assistant shows them before an update.

## Development

```bash
python -m pip install -r requirements_test.txt
ruff check .
mypy
python -m pytest
```

The web interface is built from `panel-src/` (`npm ci && node build.mjs` there); `tools/dev_server.py` runs it on a desktop with example connections, and with `--replay file.json` plays back a test case downloaded from a connection's live data. `tools/smoke.mjs` opens every page of it in headless Chrome, in German on a desktop and in English on a phone, and fails on script errors, empty pages or pages too wide (needs Google Chrome and Node 22; also in CI). `tools/screenshots.mjs` renders the screenshots above, `tools/render_images.py` draws `icon.png` and `logo.png`, `tools/social-preview.html` the GitHub social preview `screenshots/social-preview.png` (render command at its top). `tools/soak_test.py` (Modbus), `tools/soak_enocean.py` (EnOcean with a fallback) and `tools/soak_onewire.py` (1-Wire with an owserver that goes away or hangs) run the proxies for minutes under load and faults and check fixed limits; [tests/HARDWARE.md](tests/HARDWARE.md) lists the checks that need real devices.

### Translations

Each language is one file, `device_proxy/app/device_proxy/locales/<code>.json`, with the web interface, notifications and Home Assistant entity names. To add a language, copy `en.json` to a file named with its two-letter code (e.g. `fr.json`), set `name` and translate the values; keys and `{placeholders}` stay as they are. Whatever is left out appears in English. Then run `node build.mjs` in `panel-src/`, and the language shows up in both language pickers. The section `errors` translates the app's English error messages by pattern; see `de.json`.

## Thanks

The EnOcean part builds on the work of others:

- [grimmpp](https://github.com/grimmpp) (Philipp Grimm) for [home-assistant-eltako](https://github.com/grimmpp/home-assistant-eltako), [eltako14bus](https://github.com/grimmpp/eltako14bus) and [esp2_gateway_adapter](https://github.com/grimmpp/esp2_gateway_adapter), the origin of the Eltako support. `eltako14bus` goes back to Christian Amsüss and Energy Harvesting Solutions (2016–2020).
- [chrysn](https://github.com/chrysn), Johannes Bosecker, Cedric Van Labeke and LHBL2003, who contributed to `home-assistant-eltako`.
- Kimmo Huoman ([kipe/enocean](https://github.com/kipe/enocean), via the fork [mak-gitdev/enocean](https://github.com/mak-gitdev/enocean)) for the EnOcean protocol library.

## Disclaimer

Device Proxy is a privately developed, free open-source project and is provided without warranty or guarantee. Use is at your own risk; in particular, no guarantee can be given for error-free operation, for the availability of the shared devices or for the correctness of the data passed through. **Device Proxy passes data and commands from clients to your devices, including writes to Modbus devices such as inverters or heat pumps. Check who may connect and write before you share a device on the network.**

## License

This project is released under the [MIT License](LICENSE).
Copyright 2026 Roberto / bertel2020.
ser2net and gensio (both GPL-2.0, see their repositories) are built from their releases into the image.
