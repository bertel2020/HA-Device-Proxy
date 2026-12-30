# Device Proxy

*[Deutsche Fassung](https://github.com/bertel2020/HA-Device-Proxy/blob/main/device_proxy/DOCS.de.md)*

The app shares devices with several programs at once:

- **Serial and USB devices** connected to Home Assistant on TCP ports, using
  [ser2net 4](https://github.com/cminyard/ser2net). Home Assistant integrations, other apps
  and programs elsewhere in the network connect to these ports instead of opening the device
  themselves – for example Z-Wave JS (`tcp://host:port`), ZHA and other pyserial-based
  integrations (`socket://host:port`) or a smart meter integration (host and port).
- **Modbus devices** through the app's own Modbus proxy: a device that accepts only one
  connection (many inverters, heat pumps, batteries, energy meters) or an RS485 bus with
  Modbus RTU gets a Modbus TCP port that several clients use at the same time – like the
  ha-modbusproxy app, plus Modbus RTU (see [Modbus devices](#modbus-devices)).
- **EnOcean gateways** (FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH …) through the app's own
  EnOcean proxy: several programs (Home Assistant, eo_man, PCT14) share one gateway (see
  [EnOcean gateways](#enocean-gateways)).
- **1-Wire buses** through an owserver (OWFS): the programs that read the sensors connect to the
  app instead of the owserver, over HTTP as with owhttpd too if needed, and the app shows which
  devices are on the bus and who asks what (see [1-Wire buses](#1-wire-buses)).

Everything is set up on the app's page in the sidebar (**Device Proxy**). The app has no options
of its own, so its **Configuration** tab in the Supervisor is empty on purpose: open **Device Proxy**
in the sidebar instead.

## Getting started

1. Install the app and start it; open **Device Proxy** in the sidebar.
2. Either **import** your existing configuration (on the **Connections** page or while adding:
   ser2net 4 `ser2net.yaml`, ser2net 3 `ser2net.conf` or the options of ha-modbusproxy), or
   **add a connection** in three steps: choose a device that was found or the kind; check what
   is needed (template, name, device or address, port, who may connect; everything else is at
   its default and can be opened per area); **Create and start**. The third step shows the
   address to enter and waits for the first client.
3. Point the clients at the address the connection shows (**Overview → Addresses**):

| Client | Address |
|---|---|
| Home Assistant integrations | `127.0.0.1` and the port |
| Other apps (e.g. Z-Wave JS UI) | `172.30.32.1` and the port – in the Supervisor network 127.0.0.1 is the app itself |
| Other computers | the host's LAN address and the port |

Saving a connection rebuilds only that connection; all others keep their clients. The form
warns when the chosen port is already taken by another program (e.g. a still running
ha-modbusproxy); saving works anyway, the connection starts once the port is free.


## Search

The magnifier at the top, or ⌘K (Ctrl K on Windows and Linux), opens the search from any page.
The keys work while the focus is in the app: click into the page first if Home Assistant has it.
It does not open over another dialog. ↑ and ↓ choose a hit, Enter opens it, Tab goes to the next
group (Shift+Tab to the one before) and Esc closes. On a phone the search fills the width and you
tap a hit.

| Group | Found by | Opens |
|---|---|---|
| **Connections** | name, kind, port, device path or address | the connection's overview |
| **Devices**: 1-Wire | name, ID, chip | the connection's **Devices** tab |
| **Devices**: EnOcean | name, ID | the **Senders** tab |
| **Devices**: Modbus | unit ID | the **Registers** tab |
| **Pages** | the title of a main page or of a section in the settings | that page |
| **Actions** | **Add connection**, **Import connections**; per connection **Watch live** and **Open settings** | the place where you do it |

Upper and lower case do not matter; of several words all have to occur. Each group shows at most
six hits, so type more if one is missing. Before you type, only pages and the two general actions
are offered; the actions of a connection appear once your words fit that connection. After opening
a device its row is brought into view and marked for a moment. The search never starts or changes
anything by itself, it only takes you there.

What it does not find:

- **EnOcean:** only senders heard since the app started. A named sender that has been silent since
  then is missing, because it belongs to no connection.
- **Modbus** devices have no names; the unit IDs that have been asked for since the app started are
  listed.
- **Z-Wave and Zigbee:** no devices, the app only passes the data through.
- If the list of EnOcean senders cannot be fetched, the search shows everything else, without a
  message.

## Connections

**Needs attention** stands at the top as soon as something is wrong, one line each with the next
step: a missing device (with **Use this one** when its adapter is plugged in elsewhere), one that
cannot be reached (**Check address**), a port that is taken, a gateway running on its fallback, a
client that does not read, a connection with a note (**Seen** for Modbus) and a new computer
(**Known** or **Block**). An entry leaves by itself once it is dealt with. On a phone the first
three show in short form, the rest behind "Show more".

**The list** below shows the connections grouped by kind (serial, Modbus, EnOcean, 1-Wire,
network). Each row has a bar on the left in the colour of its state (green running, blue fallback
or reserved, orange waiting or with a note, red error, grey off) and shows the state, clients, the packet rate (what came from the device in the last minute: telegrams with EnOcean,
answers with Modbus and 1-Wire, data packets otherwise), the data rate from the device (mean of the last minute) with
its curve, the last data and the switch. Beside the state stand small hints such as "recording", the
air time for EnOcean or missing 1-Wire devices. All rows are equally high: what does not fit is
cut short or left out and is on the connection's page, as are the counters (telegrams, requests,
reads). On a phone and in narrow windows each connection is a short row with its state, port,
clients, data rate, packet rate and switch. The buttons above filter by kind, by **problems** or by **notes**.
To put the kinds in an order of your own, drag a group by the grip ⠿ in its heading, or pick the
grip with Tab and move it with the arrow keys; the app keeps the order for every browser and
device. Within a kind, a gateway and its fallback come first, together, the fallback indented
below it as **Fallback of …**, the rest follow by name; a row stays where it is when a problem
comes or goes and when you switch the connection off or on.

**Templates** fill in the fields; everything stays editable. **Device**: the list shows each
serial adapter with its stable name (`/dev/serial/by-id/…`), vendor, product and serial
number. Identical adapters without a serial number (many CH340) are told apart by their USB
port (`/dev/serial/by-path/…`); the app warns about them.

**A serial bridge in the network**: under **Device → Where the data comes from → Network (TCP)**
a connection takes its data from a serial bridge instead of a device of this host, e.g. an
ESPHome stream server, a Tasmota reading head or a USR-TCP232. Such bridges usually accept one
client only; the app connects to the bridge (only while it has clients itself) and shares it.
Baud rate and format are set on the bridge; the tools that need the device itself (baud rate
detection, line errors, FTDI latency) are not offered.

**An adapter on another port**: the app remembers which adapter each connection had (vendor,
product and serial number). When the device is missing and a free adapter of the same kind is
plugged in (on another USB port, in the VM under another number), the Connections page and the
connection's page say so, with a button to take it over; with several such adapters you pick the right
one. An adapter with a serial number is only offered when the serial number matches.

ser2net's options are in the areas **Serial interface**, **Handling of clients** and **Further options**, all optional: flow control (RTS/CTS, XON/XOFF), modem
lines (`local`), DTR/RTS on open, RS485, timeout, retry time, allowed clients (`remaddr`),
banner, open and close strings, `nodelay`, a bind address, FTDI latency and further ser2net
options as `name: value` lines. **Preview** shows the resulting `ser2net.yaml` part.

Settings like these are rows throughout the editor and the settings page: name and
explanation on the left, a narrow field with its unit or a switch on the right. Where 0 means
"off" or "never", a switch turns the setting on with a sensible value. A value that differs from
the default is marked **changed** with a link back to the default. A closed area shows in one line what is set there.

### A connection's page

At the top are the name, the state, the address for Home Assistant and the on/off switch, below
them the tabs. Every tab has its own address, so reloading stays on it, and "back" leaves the
connection.

**Recordings** holds the files of all connections in one list. Filter by connection and **State**
(all, running, finished) and search for file name or connection; a click on a column heading sorts,
a second one turns the order round (on a phone choose the order under **Sort**). What is recording
now carries a red dot and can be ended with **Stop**. Download selected files together as a ZIP or
delete them; **Delete all** deletes, after asking, every finished file; excerpts
saved on problems and EnOcean captures only if you tick them there. With a filter or search the
button reads **Delete shown** and deletes only the files shown. Running recordings are never
deleted that way. Hidden files of a selection are left alone. The same list, limited to one
connection, is on its **Live and recording** tab.

The lists of **EnOcean senders**, **1-Wire devices** and **Registers as entities** can be sorted
and searched the same way.

| Tab | What it holds |
|---|---|
| **Overview** | state and counters, **Data from the device** with its curve (once data came; pointing at it or tapping it shows time and value), clients, recent events, addresses; for Modbus also **Use in Home Assistant** |
| **Live and recording** (on a phone **Live**) | the live data, recording to file, **Capture on faults**, the files of this connection |
| **Registers** (Modbus) | exceptions, figures per unit ID, read and write registers, register entities, writes |
| **Senders** (EnOcean) | who has sent |
| **Devices** (1-Wire) | the devices on the bus, writes |
| **Tools** | the tools of the kind, **Restart**, **Maintenance** (left out when there is nothing to do) |
| **Settings** | shows and changes the setup: one line per area with what applies; **Change** opens its fields, **Save** and **Discard** appear once something is changed; **Delete** below |

### Who may connect

The **Settings** are eleven short pages in four groups (Access, Home Assistant, Data, App), each
with its own address; on a phone first as a list that shows what is set on each. Changes collect
across the pages and are **saved** or **discarded** together in one bar; if who may connect
changes, saving asks first. What is done with a client, language and look, and the choice of the
`ser2net.yaml` apply at once.

**Settings → Who may connect** applies to all connections without their own bind address or
`remaddr`:

- **Home Assistant only** – 127.0.0.1, this host only.
- **Home Assistant and apps** – also the other apps (e.g. Z-Wave JS UI), 127.0.0.0/8,
  172.30.32.0/23 and fd0c:ac1e:2100::/48 (IPv6), but nothing from the LAN.
- **Home network** (default) – Home Assistant, its apps and the networks listed under
  **Allowed networks**. "My network" (the host's network, read from the Supervisor) is
  predefined; add further networks such as `192.168.80.0/24` or use the private ranges. An
  empty list lets only Home Assistant and the apps in. Installations from before this list
  existed keep the private ranges (10/8, 172.16/12, 192.168/16).
- **Anyone** – no limit. ser2net has no login: whoever reaches the port can read and control
  the device.

A **Z-Wave or Zigbee stick** and a **Zigbee coordinator** in the network start with a rule of their own,
because they take commands without a login:
Home Assistant and the apps only (`127.0.0.1, 172.30.32.0/23` under **Allowed clients**). Empty the field to let **Who may connect** decide.

The **Zigbee** template allows one client, because a Zigbee network has one program in charge of
the coordinator. ZHA connects with `socket://host:port`, Zigbee2MQTT with `tcp://host:port`. It
sets 115200 baud, which fits most sticks; a stick that needs hardware flow control gets RTS/CTS
under **Serial interface**. If your coordinator is in the network, see
[Zigbee coordinator in the network](#zigbee-coordinator-in-the-network).

### Several clients on one device

A connection can allow several clients. Every client gets all data from the device; what the
clients send goes to the device unchanged and unordered. This suits devices that only send
(smart meters, GPS). For devices that answer requests (Z-Wave, many heat pumps) it works
only while one client at a time sends; for Modbus RTU use a Modbus connection instead, which
puts the requests in order.

When one client stops reading, ser2net slows down **all** clients of that connection. The
app reports such a client; optionally it disconnects the connection's clients (ser2net
cannot disconnect a single one) so they connect again.

### Keeping a device open

ser2net opens a device only while a client is connected. With **keep the device open** the
app stays connected itself, so "no data" warnings, line errors and the tools work without a
client. It takes one of the connection's client places.

## Modbus devices

A Modbus connection listens on a TCP port of its own and speaks Modbus TCP to its clients
(Home Assistant's Modbus integration, SolarEdge Modbus, evcc, ioBroker …). All their requests
go to the device one after another over a single connection; each answer goes back to the
client that asked. The app numbers the requests towards the device itself, so a late answer
to a request that timed out never reaches the next client. Waiting clients take turns: a
client that asks without a pause cannot hold up the others.


**Device profiles** fill in the port and the timing for devices of a vendor (SolarEdge, Huawei
SUN2000, Fronius, SMA, Kostal Plenticore, Sungrow, Victron GX). They are starting values and stay
editable; the unit id is set in the client, and the profile shows the usual one. When **Scan the
bus** recognizes a vendor, it offers its timing; the port stays as it is there.

**Connection to the device**

| Kind | For | Settings |
|---|---|---|
| Modbus TCP | a device in the network | address and port (502) |
| Modbus RTU (serial) | an RS485 adapter on this host | device, baud rate and format |
| RTU over TCP | an RS485-to-Ethernet converter in transparent mode | address and port |
| Listen on RS485 | a bus that has a master already | device, baud rate and format, how long values stay valid |

With Modbus RTU the app opens the adapter itself (not through ser2net) and keeps the pause
of 3.5 characters between frames that RTU needs. Unit 0 is a broadcast: it is sent, nobody
answers. RTU has no transaction ids, so an answer must fit its request (unit, function,
byte count, the echo of a write), and after a timeout or a broken answer the line gets
half a second for late bytes before the next request – a late answer never reaches the
wrong client.

**Listen on RS485** is for a bus where a master asks already, e.g. an inverter polling its
energy meter or a heat pump's controller its modules: a second master would disturb them.
The app only listens, it never sends on the bus. It tells the frames apart by their CRC (the
pauses between frames get lost behind USB adapters), pairs each read (functions 3 and 4) with
its answer and keeps the registers, also those the master writes (6, 16). Modbus TCP clients
read them: a read is answered when every register asked for was heard within "Values valid
for" (60 s by default), else with exception 0B, as from a gateway whose device is away. Only
what the master reads can be read; writing is refused with exception 01. The status card
shows the frames heard and which registers of which units are known.

**Clients side by side**: The table of clients shows for each client the requests, its share of the
device's time, the average answer time and how long its requests wait for the device to be free,
each since it connected. A sentence below says whether the clients slow each other down: a device
answers one request after the other and the clients take turns, so a request normally waits for at
most one of each of the others. EnOcean and serial connections have no such queue between clients.
The table also shows the requests of the last minute and how the device's answer times are spread (≤10 ms to over 1 s).

**Settings**: port for the clients (502 by default; each connection needs its own), number
of clients, answer timeout, further attempts, a pause after connecting (ha-modbusproxy's
`connection_time`, for devices that need a moment) and a pause between requests for slow
devices. Under **Handling of clients**: disconnect idle clients and replace the oldest client when all
places are taken. Allowed clients and a bind address are in the **Network access** card – **Who may connect** applies as for serial devices.

**Probe**: optionally the app reads one register (unit, function 3 or 4, address) after a
set time without requests. The state "reachable" is then right without clients, and devices
that close idle connections keep theirs. A probe that gets no answer (after its retries)
marks the device not reachable at once. Probes are counted on their own, not as requests.

**Cache**: when several clients read the same registers (Home Assistant, evcc, a SolarEdge
integration …), a cache time of e.g. 500 ms lets the device answer each read only once in
that time; the same read while one is on its way waits for that answer. Only reads
(functions 1–4) are cached, never exceptions; a write empties the cache. Off by default; it is
switched on under **Cache → Cache reads**. Whether it pays off the proxy measures while it
is off: how many reads another client made the same in the second before (see the tips below).

**Connections to the device**: for a network device that allows several connections at
once (up to 4), the requests can run in parallel over that many connections – faster with
many clients. Leave it at 1 for devices that take one connection only (most inverters);
Modbus RTU always has one line.

**Write access**: Modbus has no login – whoever reaches the port could change registers. Per
connection: all clients may write (as with ha-modbusproxy), only listed addresses or
networks, or nobody. A new connection starts with "only these": `127.0.0.1` (Home
Assistant) and `172.30.32.0/23` (other apps); connections imported from ha-modbusproxy
keep "all clients", so nothing changes for their clients. Only known reads pass (functions
1–4, 7, 11, 12, 17, 20, 24, the diagnostics echo and reading the device identification), and
only with the exact length of that request; everything else – writes, vendor functions such
as Huawei's 0x41 – gets exception 0x01 and is counted and logged. Reading stays open to all
allowed clients. A connection created without this field (over the API, by a script) starts
with "only these" too; one saved before the field existed keeps "all clients". The
connection's page shows who may really write: every client that may connect, the listed ones,
nobody when "only these" lists nobody, the registers it is limited to and, for units of other
connections, their rule as well.

**Registers that may be written** (with write access "All" or "Listed"): addresses and ranges,
e.g. `40100-40120 47000`. A write that changes anything outside, or whose addresses cannot be
told (a vendor's own function), is refused with exception 02, so e.g. evcc may set the
charging registers of an inverter but nothing else. Coils and registers count by their
address alike. The card **Writes** on the connection's page lists the clients' last 200
writes: when, who, unit, function, address, values and whether they were written, refused
by the device, not allowed or outside the allowed registers.

**Registers per client**: one line per client under the registers, an address or network and then
its registers, `*` for any or `none` for no register, e.g. `192.168.1.20 40100-40120` lets evcc set
the charging registers while `127.0.0.1 *` leaves Home Assistant free. The first line that fits
applies instead of **Registers that may be written**. A line does not let anyone write: who may
write at all is still decided by the write access. **Check access** names the line that applies.

**Units of other connections** (under **Units**): one port for several devices, as many
energy managers and evcc expect a single Modbus gateway. Each line names a unit asked here,
another Modbus connection of the app and the unit there, e.g. unit 2 → "Meter" (unit 1). A
client asking unit 2 is answered by that connection's device, in turn with its own clients
and with its cache; a write must be allowed by both connections (write access and registers).
Only one step: a connection whose units are routed elsewhere routes none of its own. While
the other connection is off, the client gets exception 0A.

**Unit ids**: under **Units** the unit a client asks for can be rewritten
(`client=device`, e.g. `1=3, 2=5`), for clients that always ask unit 1 while the device
answers on another one. Imported from modbus-proxy's `unit_id_remapping`.

**When the device does not answer** the client gets Modbus exception 0x0B ("gateway target
device failed to respond"), when it cannot be reached 0x0A ("gateway path unavailable") – the
answers a Modbus gateway gives; the client stays connected. After three requests in a row
without an answer the device counts as not reachable (event, notification, entity). A
device that is not reachable is tried again every 30 seconds; a device that closed an idle
connection is connected again with the next request.

**Status**: reachable, clients with their requests, requests, answered, exceptions,
timeouts, errors, queue and answer time (average and maximum), the last error; per unit id
(each device on an RS485 bus) requests, exceptions, unanswered requests and answer time.
After 50 requests the card gives **tips** from these numbers: a shorter timeout when the
device always answers fast (so an outage shows sooner), the cache when at least 10 % of the requests repeat another client's read of the
second before (with that share), and what a long queue or many exceptions mean. They are
suggestions, not settings: check them against the device's documentation.

**Details of the last error**: for a Modbus request that failed, "Details" shows unit, function
and registers, the client, how long the proxy waited, whether a further attempt helped, and the
requests before it (the app keeps the last 30 until the connection starts anew). For timeouts it
says below what to do:

- **Nothing to do** or **Keep an eye on it** when only a few requests were affected; without
  retries, the suggestion to allow one more attempt.
- **A passing outage** when three or more requests in a row got no answer and the device answers
  again. Such requests do not count for the suggestions.
- **Change a setting** when otherwise at least 2 % of the requests are affected (from 50 requests
  on): a longer answer timeout, a pause after connecting or between requests, or the cache.
- **Check something**: the unit id or registers that have never answered, a unit that no longer
  answers, or the app's own probe; when the whole device is not reachable, its power, the network
  or cable, and its address.

The button beside a suggestion fills the value in in the **Settings** tab; it is saved only there.
After that the suggestions count anew, and the note says how many requests went without a timeout
since then and from when on that is more than chance. A changed pause between requests restarts the
connection: counters, last error and details then start empty.

**Running with a note**: a running connection shows this instead of "Running" when a known
1-Wire device is missing, or a Modbus one had exceptions or timeouts since the last "Seen". It
does not count as a problem; the Connections page has the filter **Notes** for it.

**Seen**: once a problem is over, say after a short outage of the device, "Seen" next to the
timeouts, exceptions, errors and refused writes marks them as seen: they count from 0 again,
with "since …", and the suggestions on timeouts and the tip on exceptions count from there (only after 50 new
requests again); "no answer" per unit and per client stays as a total but is orange again only
when new ones come. "Seen" on the last error hides it until a new one comes. The app keeps the
mark, so every browser shows the same; it holds until the connection starts anew. The totals
in the statistics and the **Exceptions** card keep everything. While the device is not
reachable, the last error has no "Seen": that error is not over. The exceptions count and its
tip jump to the **Exceptions** card in the **Registers** tab, the link icon on the last error (where there are no details) to
the recent events in the **Overview** tab.

**Exceptions**: the card lists what the device answered with an exception, since the app
started: exception code and name, unit, function, registers, how often, when last and since
when, and which client asked. The same request with the same answer counts up instead of adding
a row (the 30 most recent kinds are kept). So a harmless `02 illegal data address` – a client
asks for a register this model does not have – can be told from `03 illegal data value` or a
device failure (`04` and up).
The live view and the recordings show each request and answer as hex with unit, function,
register and count (e.g. `unit 1 · FC03 read holding registers · @40000 ×4`).

Tools on a Modbus connection's page (reading and writing in the **Registers** tab, scan and access
check in the **Tools** tab):

- **Read registers**: unit, function (holding or input registers, coils, discrete inputs),
  address (from 0, as in the frame) and count; the values as unsigned, signed and hex. The
  request waits its turn with the clients' and does not use the cache. **Decode values** reads
  the registers as 16, 32 or 64 bit integers, floats or text, with the register and byte order
  ("swap") and a factor as in Home Assistant's Modbus integration, and gives the matching
  sensor to copy into `configuration.yaml`.
- **Write registers**: function 5 or 15 (coils) or 6 or 16 (registers), address and value(s),
  several separated by commas. A dialog asks first; afterwards the value is read back and
  compared. Each write is an event in the log. The tool stays locked when the connection's
  write access is "Nobody".
- **Scan the bus**: which unit ids answer (it reads register 0, an exception counts as an
  answer too). The units found can be taken over into "read registers". Afterwards each unit
  found is asked who it is: its device identification (function 43) and, for inverters and
  meters, the SunSpec common model at register 40000, 0 or 50000. Vendor, model and version
  are shown, with a fitting integration where one is known.

- **Check access**: a client's IP address, unit, function and register; the answer says
  whether it may connect, read and write and which rule decides – the bind address, the
  connection's allowed clients, **Who may connect**, the write access, the registers, or a
  unit sent on to another connection. Nothing is sent; a client on this host counts as
  127.0.0.1. It checks the saved rules, the same the proxy applies.

Tool requests are not counted as the clients'. Only "write registers" changes the device.

**Registers as entities**: for a device without an integration the app can read registers itself
and offer them as sensors over MQTT, without any YAML. Under **Read registers → Decode values**
find the right type, swap and scale, give the value a name, a unit and a device class and press
**Add as an entity**. The list is under **Registers as entities** with one line per
entity (`unit function address type swap scale unit class name`, e.g.
`1 3 40083 int16 none 0.1 W power AC power`, `-` for no unit or class), at most 50, read every
30 seconds by default. Each read goes to the device in turn with the clients and is not counted
as theirs; on a connection that listens on RS485 the values come from what was heard, and nothing
is sent. While the device is not reachable the entities are unknown. A unit that does not fit the
device class is refused by Home Assistant; it then says so in its log.

**Use in Home Assistant**: most devices have an integration of their own (e.g. SolarEdge
Modbus). Add it under **Settings → Devices & services → Add integration**, choose the network
connection (Modbus TCP) and enter the host and port the details page shows (`127.0.0.1` and the
connection's port, each with a copy button). The unit id (called device id in some integrations)
is the one of the device, usually 1. Only if no integration supports your device, use a Modbus
hub in `configuration.yaml`: the details page has the snippet to copy (`type: tcp`, host, port);
add the sensors as the Modbus integration's documentation describes (`address` and
`device_address`, the unit id).

Saving restarts only Modbus connections whose device or proxy settings changed; their
clients connect again. Name, trace and notifications change without a restart.

## EnOcean gateways

An EnOcean connection shares one EnOcean gateway (FAM-USB, FAM14, FGW14-USB, USB300/TCM310,
PioTek MGW-ETH, Symcon LAN …) with several programs: the
[EnOcean Eltako integration](https://github.com/bertel2020/HA-Enocean-Eltako), the old
`eltako` integration, eo_man or PCT14 over the network. It takes over everything the
[EnOcean Proxy app](https://github.com/bertel2020/HA-Enocean-Proxy) did (an import of that app's options is not offered). The app opens the
gateway itself (not through ser2net) and offers it on a TCP port as raw ESP2 or ESP3 frames,
like ser2net would.

- Every telegram from the gateway goes to every program. Frames a program sends are queued
  and go to the gateway one at a time, whole, with a short pause (**Pause between frames
  sent**), so two programs never interleave. Frames are not echoed to the other programs.
- The gateway's answer to a command (base ID, settings …) goes back to the program that
  asked; FAM14 bus traffic (ESP2 ORG ≥ F0) goes to all.
- While the gateway is away, programs stay connected and their frames are dropped; the app
  reconnects by itself (1, 2, 5, 10, 30 s).
- A program that stops reading is disconnected before its data piles up (256 KiB).

**Templates** set protocol, model, baud rate and kind of connection; everything stays
changeable:

| Template | Protocol | Model | Connection |
|---|---|---|---|
| FAM-USB | ESP2 | `fam_usb` | USB, 9600 baud |
| FAM14, FGW14-USB | ESP2 | `fam14`, `fgw14_usb` | USB, 57600 baud |
| USB300 / TCM310 | ESP3 | `esp3` | USB, 57600 baud |
| PioTek MGW-ETH | ESP3 | `mgw_eth` | TCP, port 5100 (one session only: share it through this app) |
| Symcon LAN | ESP3 | `symcon_lan` | TCP, port 5000 |

**Model**: the gateway's model goes to the EnOcean Eltako integration with the discovery
(Eltako FAM-USB, FGW14-USB or FAM14, PioTek MGW-ETH, Symcon LAN, or another ESP2 or ESP3
gateway). The app cannot tell it by itself, as it only passes bytes on: the template sets it,
and the field **Model** under "Gateway" changes it. It must fit the protocol: ESP2 for
`fam_usb`, `fgw14_usb`, `fam14` and `esp2`, ESP3 for `mgw_eth`, `symcon_lan` and `esp3`; the
field offers only those of the chosen protocol. Left empty, the discovery goes without it.
Gateways saved before version 1.0.0 take the model of their template when it fits.

**Who may connect**: new gateways follow this setting, like the other kinds, so a PC
with eo_man or PCT14 in the home network can connect at once. To limit one gateway, enter
addresses or networks under **Allowed clients**, or press "Only Home Assistant and apps"
(`127.0.0.1, 172.30.32.0/23`). Home Assistant reaches a discovered gateway by the app's host
name, which is the host's LAN address, so it comes from that address and not from 127.0.0.1;
a connection from the host to its own address counts as 127.0.0.1 all the same (also for the
status port and the Modbus proxy).

**Replay**: the EnOcean Eltako integration asks for it (`EOPX REPLAY TS`) after every
connect. Radio telegrams that arrive while no such program is connected, e.g. during a Home
Assistant restart, are kept (1000 telegrams, 15 minutes by default) and handed over with their
reception time. **Keep the buffer on disk** keeps them over a restart of this app too
(`/data/replay`).

**Discovery and status**: the app announces its active gateways to the EnOcean Eltako
integration with name, port, protocol and model, e.g. `{"name": "PioTek MGW-ETH", "port": 9100,
"protocol": "esp3", "model": "mgw_eth"}`; the integration offers each one for setup with replay
switched on. A read-only status
(port 9199, Home Assistant and the apps only) feeds the integration's gateway cards. Both are
under **Settings → EnOcean**, which also says when the status port could not be opened. If the
integration shows "proxy status not reachable", check it in the terminal app with
`curl http://<host name of this app>:9199/api/status`; from the LAN the connection is reset on
purpose.

**The detail page** shows what is wrong in plain words (gateway away, port taken, air time,
frames dropped (also because of a lock), programs refused or disconnected, no program connected), every
frame live with its kind and sender (search, direction, a click on an ID shows only that
sender, copy, take over into "send"), the air time of the last hour against the 1 % limit
(a notification at 80 %), counters and the replay buffer, and the base ID once the gateway
told it. The senders are in the **Senders** tab, the other tools in the **Tools** tab:

- **Senders** (a tab of its own): every sender ID heard since the start with its kind (RPS,
  1BS, 4BS, VLD), how many telegrams, when last, through how many repeaters and, with an ESP3
  gateway, the reception in dBm (above −75 good, below −88 weak); with a fallback also which
  gateway heard it. "New" marks senders first heard more than 5 minutes after the start, so a
  new switch's ID is found by pressing it once; "own" marks the gateway's base ID range.
  With **Edit names** each sender gets a name, for all gateways, saved together in one step;
  **Download as CSV** gives the list as a file. Diagnostics leave the names out.
- **Gateway test**: reads the base ID ten times; nothing goes over the air.
- **Change base ID**: sets the gateway's base ID (FF-80-00-00 to FF-FF-FF-80, last byte 00 or 80).
  The gateway keeps it in flash and allows only a few changes (10 for TCM 300 modules such as the
  USB300); ESP3 gateways report how many are left, shown next to the base ID. Taught-in actuators
  know the old ID and must be taught in again.
- **Send a frame**: one whole frame as hex, checked while you type (sync, length, ESP2
  checksum, ESP3 CRCs), with a button to add or fix the checksum; the answer is shown.
- **Record frames (PCT14)**: a single recording of every frame in both directions as JSON lines (time, gateway, direction, kind,
  program, hex) into the trace folder, at most 50 MB; listed, downloaded and deleted under
  **Recordings** and on the **Live and recording** tab. Optionally only one program may send meanwhile, e.g. PCT14 reading a FAM14:
  the frames of the other programs (Home Assistant too) are dropped and not sent later, and
  the app's own tools do not send meanwhile. The fallback check pauses then too, and that
  program's frames go to this gateway only, never through the fallback gateway.

### Fallback gateway

A second gateway can stand in when one fails. Both must report the **same base ID**: the
actuators are taught in to the sender IDs of the first gateway (base ID + 0 … 127), and only a
gateway with that base ID sends from them. The app does not set a base ID for this; it reads
both and compares them. Both gateways speak the same protocol.

1. Set the second gateway up as a normal EnOcean connection and check it there (gateway test,
   base ID, live frames).
2. In the first gateway's form, under **Fallback gateway**, pick it at "When it fails, take over
   with". The app shows whether the base IDs match and asks before it saves, because the second
   gateway changes its role.

While a connection is another gateway's fallback, its port is closed (connected clients are
disconnected), it is not offered to the EnOcean Eltako integration, and its own replay rests.
It stays connected and reads its base ID every minute; its page, live frames, gateway test and
air time stay. Picking "No fallback" again makes it a normal gateway with its own port.

**Switching**: the first gateway reads its base ID every 10 s. When its connection is gone, or
three reads stay unanswered ("gone or silent"; "gone only" waits for the connection to drop),
its programs go on through the fallback: they stay connected to the same port, their frames are
sent by the fallback, its answers and radio telegrams come back to them. Commands unanswered at
that moment are not repeated (the event says how many); the integration decides. The fallback
is only used when it is connected, has answered lately and reports the same base ID; the app
keeps the first gateway's base ID, so this is checked while it is away too. Back to the first
gateway: automatically once it has run steadily for 60 s and nothing waits at the fallback, or
by hand only. If you switched to the fallback yourself, it goes back by hand only. If the
fallback fails, it goes back to the first gateway at once, even if that one is not running yet;
when the fallback returns, it stands in again. The three times (check every 10 s, 3 failed
reads, 60 s steady) are set per gateway in the form under **Fallback gateway → Change**. The card
**Gateways** on the first gateway's page shows both, which one is in use,
and switches by hand.

**Hear both gateways** (optional): the programs get the radio telegrams of both gateways, for
more range. A telegram that the other gateway brought within 200 ms is dropped (compared
without signal strength and repeater count), and so is what the gateway at rest hears from the
own sender IDs: that is the other gateway's own sending. The card shows what came first through
which gateway.

**Swap the gateway** (the first gateway is broken for good): on the card
**Gateways**. The first gateway's connection keeps its port, allowed clients, replay, discovery
and history; only the hardware (template, model, kind of link, device or host and port, baud
rate) is swapped between the two connections. The programs stay connected, the integration
notices nothing, and the replay bridges the short gap. Afterwards the old hardware is switched
off (default), kept as fallback, or its connection deleted. When the names describe the
gateway, **Swap the names too** swaps them as well. The config history can undo it.

## 1-Wire buses

A 1-Wire connection shares an owserver (OWFS) and shows what happens on the bus. Home
Assistant's 1-Wire integration, owhttpd, pyownet scripts and other systems connect to the
app's port instead of the owserver, with the same protocol. The default port is 4304, the usual
owserver port, so a program only needs the new address.

### Source

- **owserver in the network**: an owserver on another computer or VM, for example the one that
  has the USB adapter today. Any adapter that owserver supports works.
- **USB adapter of this host**: a DS9490R or DS1490F (USB ID 04fa:2490) plugged into Home
  Assistant's computer or passed through to its VM. The app runs its own owserver for it (see
  [The app's own owserver](#the-apps-own-owserver)). The form says whether it finds the
  adapter; only one connection at a time can use it (a switched-off second one may stay as a
  spare).
- **LINK master in the network**: an iButtonLink LINK or Link45 (serial) behind a serial
  bridge such as a Lantronix XPort, with its address and port (often 10001). The app runs its
  own owserver for it as well (see [A LINK master behind a serial bridge](#a-link-master-behind-a-serial-bridge)).

Every request goes to the owserver unchanged, so the owserver's cache, persistent connections
and all message types work as before. On the way the app counts requests and errors, measures
the answer time and shows each request with its path in the live data and the trace (a read
with the value it got). Every 30 seconds it reads the device list from the owserver: that is the
reachability check. When the owserver does not answer, the connection shows **not reachable**
and the app notifies you if **Notify when the device is missing or does not answer** is on.

### Devices on the bus

The card **Devices on the bus** lists every device the owserver names:

- **Name**: one of your own, with **Edit names**; events and notifications use it.
- **Chip**: as the owserver names it (asked once per device), until then the usual chip of its
  family, marked "(usual)". Family 81 is the ID chip inside the USB adapter.
- **Last value**: the one your programs read last; the app reads no values itself, so the bus
  carries nothing extra. **+N values** shows all the others read from the device, such as the
  outputs of a DS2408 or the humidity and voltage of a DS2438.
- **State**: what the app noticed (below).

The app remembers the devices, also over restarts. One that is missing from the device list
twice in a row (about a minute) shows as **missing since**, and the app notifies you with its
name if **Notify when the device is missing or does not answer** is on; one taken off on purpose
is removed with **Forget**. A device that appears later is marked **new** for a day. iButtons
on the reader of a DS1490F (families 01, 02, 04, 06, 08, 0A, 0C) come and go: they never count as
missing, the list says when one was on the reader last.

**Search the bus now** searches the bus at once instead of the owserver's cached list, handy
while wiring. It does not count towards "missing".

### Faults on the bus

- **85 °C**: the value of a DS18x20 whose conversion did not finish, usually parasite power, a
  long bus or a loose contact. Counted with the time of the last one.
- **Parasite power**: for each temperature sensor the app asks the owserver once whether it has
  a wire of its own for VDD. Parasite power is the usual cause of 85 °C; the hint says so.
- **Value does not move**: the same temperature for 2 hours and 20 reads (also on a DS2438): a
  cache set too long or a sensor that hangs. A working sensor moves by 1/16 °C now and then.
- **Outliers**: a single temperature more than 10 °C off that is back at the next read, such as
  127.94 °C: a read garbled on a long or noisy line. Now and then is harmless; often points to
  the bus.
- **Bus errors**: the owserver card shows the owserver's CRC and bus errors since it started,
  with a hint when they rise, and the adapter's name and version and the owserver's version as
  the owserver reports them.
- **Errors and refused**: errors, refused writes and refused connections are counted by the app
  itself. "Seen" counts them from 0 again, "Seen" on the last error hides it until the next one;
  as described for Modbus.

85 °C and outliers are also events, at most once an hour per device.

### Clients and write access

Most owserver programs open a new connection for each request. A client is therefore a computer,
not a connection: it counts as connected from its first request until it has asked nothing for
5 minutes, and **Computers at most** limits the computers. A connection that sends no request
within 30 seconds is closed. When a program sends something that is no complete owserver request
(another protocol, say, or it closes in the middle of the request), the events show “No owserver
request” with the computer, the reason and the first bytes received; that is how you find a
program that never becomes a client. A plain port check (connect, send nothing) stays silent.

**Write access**: owserver has no login, so whoever reaches it may switch outputs (DS2408,
DS2413) or change settings. **All clients** keeps it so. **Only these** lets the addresses given
write, **Nobody** makes the bus read only. A refused write gets the error EACCES from the app and
never reaches the bus; the event log names the client and the path. The card **Writes** lists the
last 100 writes since the start with client, device, value and result, also the refused ones.

### HTTP port (owhttpd)

Some programs do not read the bus over the owserver protocol but over HTTP from OWFS's owhttpd,
usually on port 2121 (1-Wire modules for IP-Symcon, for example). For them the connection has the
**HTTP port (owhttpd)**; 0 means none. The app then runs owhttpd itself and passes the requests on to
it; owhttpd asks through the app, like any other program. The HTTP port has the same **Allowed
clients**, **Computers at most** and blocked computers as the owserver port, and the program shows
up under its own address among the clients. The values read, 85 °C and the other hints under
**Devices on the bus** come in just the same.

Writing over HTTP needs **Write access: All clients**. With **Only these** and **Nobody** owhttpd
runs read only, because behind owhttpd the app no longer sees which computer writes. The owserver
card shows whether owhttpd runs, and **Addresses** gives the HTTP address.

### Moving from an owserver on another computer

1. Add a 1-Wire connection with that owserver's address as the source.
2. Point the programs to the app one at a time: in Home Assistant, set up the 1-Wire integration
   with the host of Home Assistant and the connection's port. Each one can go back to the old
   address until all of them work.
3. Move the USB adapter to Home Assistant: in Proxmox, pass it (USB ID 04fa:2490) through to
   Home Assistant's VM instead of the old one, and switch the connection's source to **USB
   adapter of this host**. The programs keep their address and port.
4. Switch the owserver on the old computer off.

### The app's own owserver

With the source **USB adapter of this host** the app runs owserver itself, on 127.0.0.1 only;
the programs reach the bus through the connection's port as before. owserver takes the adapter
from the kernel's ds2490 driver itself.

The DS2490 in these adapters is known to stop answering after a while. When the device list
stays unanswered twice in a row (about a minute), the app starts owserver again; after two such
restarts without an answer it gives the adapter a USB reset, as if it were unplugged, at most
once in 10 minutes. **USB reset** on the connection's page and the button in Home Assistant do
that by hand; the clients and what the app knows about the bus stay. The owserver card shows
whether owserver runs, its restarts and resets and its last messages.

Under **Source**, **Cache for read values** sets how long the own owserver answers a value
from its cache instead of asking the bus (15 s by default; switched off, every read goes to the
bus). When several
programs read the same sensors, a value around their poll interval saves bus time; reads of
`/uncached/` always go to the bus.

### A LINK master behind a serial bridge

With the source **LINK master in the network** the app connects to the serial bridge itself and
hands its own owserver a virtual serial port; owserver talks to the master over it as if it were
plugged in. The bridge receives the master's bytes unchanged. (owserver's own network LINK
would speak Telnet to the bridge, which a bridge in raw TCP mode passes on to the master as
garbage.) Settings at the bridge:

- raw TCP (TCP server, no Telnet/RFC 2217), the port entered in the connection (XPort: often
  10001)
- 9600 baud, 8N1, no flow control, as the LINK expects
- only one client: the app holds the connection the whole time. Programs that talked to the
  bridge directly until now (IP-Symcon, for example) read the bus through the app instead: over
  the connection's owserver port or over the **HTTP port (owhttpd)**.

**Protocol to the master** decides how owserver talks to it: **LINK** uses iButtonLink's ASCII
commands (`owserver --link`), **DS2480B** the binary protocol of a DS2480B/DS9097U
(`owserver -d`). The LINK and Link45 understand both; IP-Symcon talks to them as a DS2480B. If
the master does not answer with LINK, try DS2480B. DS2480B is also the setting for a DS2480B
or DS9097U behind a serial bridge. Before owserver starts, the app sends the master a 0xE3 with
DS2480B instead of the carriage return, which brings a DS2480B back from data mode to command
mode.

owserver only starts once the bridge is connected, and again each time the bridge comes back.
Before each start the app sends the master a carriage return, which ends a byte mode or a half
command left over from another program: owserver's own BREAK for that cannot pass a raw TCP
bridge.

The owserver card shows whether the **serial bridge** is connected and, if not, why, along with
the bytes sent to and received from the master. If the app sends but nothing comes back, the card
says so: then check the bridge's serial settings above and that the master is plugged in. If
every byte comes back unchanged, the card says that the bridge only echoes: the master is
usually stuck in a mode that passes everything on to the bus, and only taking its power away
once gets it out; otherwise the XPort's serial interface is set to RS485 (two-wire) instead of
RS232 and hears itself. When
the bus stops answering, the app starts owserver again, as with USB; there is no USB reset here.

## Network devices (TCP, HTTP)

For looking at what is said to a device in the network: the app takes the connections and passes
them on to the device unchanged. Add it under **Add connection → Network device** with the
device's address and port and a free port of the app. Then enter Home Assistant's address and
that port in the program (for example in the integration) instead of the device's.

- With **HTTP** (the default) the trace shows method and address of each request and status,
  time and size of each answer, with headers and body as text below. With **Bytes only** any
  other TCP protocol works. **HTTPS** passes through but stays unreadable, unless **The device
  speaks HTTPS** is on (see below).
- **Passwords and tokens** are shown as asterisks: in the Authorization and Cookie headers and
  those with token, API key, secret or auth in their name, and under the usual names (`password`,
  `pwd`, `pass`, `token`, `apikey`, session ids and the like) in address, form, JSON and XML; also user and password before the host of an address and
  long keys after `/api/`. A secret under another name or in compressed content
  is not recognised. **The recording file and the pcap export hold them in clear text:** check such files
  before passing them on.
- **Capture on faults** starts when the device is not reachable or breaks the connection, with
  HTTP also when an answer does not come or says 5xx.
- Once one side has sent all it has and no bytes come for 60 seconds, the app ends the
  connection. If the device speaks HTTPS, has answered and the program closed its connection,
  the app frees the one to the device after 5 seconds already. With **One connection only** the
  connection ends as soon as one side closes.
- When more comes than the recording takes (a large download, say), everything is passed on;
  the live view and the recording note how much is missing there.
- The app knows whether the device is reachable only once a program connects: it does not ask by
  itself. A device that switches off at night is therefore reported unreachable every day.
- A request's `Host` header names the app instead of the device, and a redirect by the device to
  its own address bypasses the app.

### HTTPS

Two switches of a connection let the app take part in the encryption, so that the trace is
readable:

| Switches | Program to app | App to device | For |
|---|---|---|---|
| neither | passed through | passed through | looking at bytes only; HTTPS stays unreadable |
| **The device speaks HTTPS** | unencrypted | HTTPS | programs that can use `http://` |
| and **Programs connect with HTTPS** | HTTPS | HTTPS | programs that only speak HTTPS |

Switching on **The device speaks HTTPS** changes the device's port from 80 to 443; check it if
your device uses another one.

**Certificate of the device.** It is checked before anything a program sends goes to the device.

- **Remember** (the default): the app saves the fingerprint at the first contact. Make that first
  connection in a network you trust. Expiry and name of the certificate do not matter here.
- **Verify**: issuer (the certificate authorities known to the app's system), name (the address
  entered for the device) and expiry have to be right. A self-signed certificate is refused.
- **Do not verify**: any certificate is accepted, so another computer could pose as the device
  unnoticed.

**A changed certificate** (only with **Remember**), for example after a firmware update or a
renewal by the device: the app refuses the connection, reports an event and lists the connection
under **Needs attention**. Once you know why it changed, choose **Accept new certificate**
there or on the connection's page; it shows the old and the new fingerprint and the expiry.
The button appears once a program has tried to connect. Changing the address or port of the
device drops the remembered certificate, and the next one is saved as at the first contact.

**Damaged file of remembered certificates.** If the file is damaged, the app does not start over
silently: connections with **Remember** are refused until you accept a certificate. Accepting
replaces the file and so forgets the certificates of the other connections, which then ask again;
one whose **The device speaks HTTPS** is off asks once you switch it on. A connection that has
reached its device since it was last started still knows its certificate and asks only if it
differs.

**Certificate of the app** (only with **Programs connect with HTTPS**):

- **Made by the app** (the default): one self-signed certificate for all connections, valid for
  10 years, for `homeassistant.local`, `127.0.0.1`, `172.30.32.1` and the LAN address of Home
  Assistant. Programs have to reach the app under one of these.
- **From /ssl**: a certificate and key of Home Assistant (by default `fullchain.pem` and
  `privkey.pem`; a key with a password cannot be used). Enter only the names of files directly in
  `/ssl`; subfolders do not work. Programs have to reach the app under a name in that certificate.
  Renewed files are used without a restart. Without usable files the connection does not listen and
  says why; if they become unusable while it runs, the certificate in use stays.

**Trusting the app's certificate.** On the connection's **Overview**, card **Certificates**, choose
**Download** (`device-proxy.crt`, the certificate without its key). Compare the fingerprint with the
one on the card. If possible, import it only into the one program that needs it: its own setting for
a certificate or CA file. Only if it has none, import it as a trusted certificate authority into the
certificate store of the browser or computer it runs on; then everything that uses that store trusts
it. A program that offers none of this can only connect if it lets you switch off its certificate
check. If the LAN address of Home Assistant changes, the card says so and offers **Make anew**;
afterwards every program has to import the new certificate. It is never made anew by itself. The
certificate and its key are part of Home Assistant's backups, so programs keep trusting the app
after a restore.

**What the key can do.** Whoever has the key, for example from a backup, can pose as the app to
every program that trusts the certificate, and read and change what it sends. The key can also sign
further certificates, but only for the names and addresses the app's certificate is made for:
`homeassistant.local` (and names below it), `127.0.0.1`, `172.30.32.1` and the LAN address. It is
of no use for other websites; programs that check certificates refuse those. `127.0.0.1` is the
program's own computer, wherever that is. Keep backups safe, and if one gets into the wrong hands,
remove the certificate from all programs.

The address to copy starts with `https://` when programs connect with HTTPS. A program that
rejects the certificate, or speaks plain HTTP to such a port, is listed as a warning, at most
once a minute per computer.

**Limits**

- The trace shows HTTPS in clear text, passwords included, just as with HTTP (see above).
- Without **Programs connect with HTTPS**, everything between program and app is unencrypted.
  Cookies marked `Secure` are not sent back by a program over HTTP, so a login can fail.
- Devices that ask for a client certificate do not work.
- The app speaks HTTP/1.1, not HTTP/2.
- With **Programs connect with HTTPS**, a program that ends only its sending direction and then
  waits for the answer loses that answer: an encrypted connection cannot end one direction alone.

### Zigbee coordinator in the network

For coordinators that are in the network (LAN or Wi-Fi), for example from SMLIGHT:

1. **Add connection → Network device**, choose **Template** **Zigbee coordinator** and enter the
   coordinator's address. The template sets device port 6638, a free port of the app from 6638 on,
   **Bytes only**, only Home Assistant and the apps under **Allowed clients**, and switches
   **One connection only** on.
2. Enter Home Assistant's address and the app's port in your Zigbee program: in ZHA
   `socket://host:port`, in Zigbee2MQTT `tcp://host:port`. Do not use the coordinator's address,
   or the app cannot protect it. If Zigbee2MQTT runs on another computer, add its address under
   **Allowed clients**.

Only one program ever controls a coordinator. The switch **One connection only** is there for
every network device under **Access → Network access**:

- There is only one connection at a time, from whatever host. **Max. clients** does not apply
  then.
- A second one waits up to 3 seconds for the place, so that a restarted program gets
  through. Otherwise it is refused and reported as an event. The running connection stays.
- As soon as one side closes, the place is free.
- If a program vanishes without a word (a power failure, say), the place is free after about
  90 seconds.
- Switching it on or off restarts the connection.

A recording shows the raw bytes, not decoded Zigbee. Firmware version, temperature and the
like come from Home Assistant's SMLIGHT integration, not from this app.

## Maintenance: one computer alone

On a connection's page, **Maintenance** lets one computer (its IP address; the hosts of the
clients connected are offered) use the connection alone for 15 minutes to 4 hours, e.g. for
the vendor's service program, PCT14 or a firmware update over RFC2217. All other clients,
Home Assistant too, are disconnected and refused meanwhile; a bar on the page says how long it
lasts and ends it early. When the time is up, and at the latest when the app restarts, every
allowed client may connect again. For ser2net's connections the clients reconnect once at the
start and once at the end; if the maintenance computer is still connected when the time is up,
the maintenance waits for it to leave (up to an hour more), so a longer firmware update is not
cut off. With **Keep the device open**, the device is not kept open during a maintenance.

## Restart and USB reset

When a device hangs, **Restart** on a connection's page restarts it: the device is closed and
opened again (for Modbus, EnOcean and 1-Wire the proxy), all clients are disconnected and connect again.
For a USB adapter of this host, **USB reset** also resets the adapter, as if it were unplugged
and plugged in again, only without cutting the power. That often helps when the adapter's chip
hangs (FTDI, CP210x, CH340). A hung firmware in the device itself sometimes still needs a power
cycle, e.g. with a switchable socket on the USB hub. After the reset the adapter may get another
tty number; with the path under `/dev/serial/by-id` the connection finds it again. For a 1-Wire
bus on a USB adapter of this host, **USB reset** resets the adapter without restarting the
connection (see [The app's own owserver](#the-apps-own-owserver)).

Automatically: in a serial connection's form, **Then** sets what happens after the minutes
without data ("Warn when no data for"): only warn, restart the connection, or USB reset and
restart. It only counts while the device is open (a client connected or **Keep the device
open**). If there is still no data after three restarts in a row, only the warning stays until
data comes again. Every restart is in the history.

**Power cycle**: when a restart and a USB reset are not enough, a switch in Home Assistant can
cut the power, e.g. a switchable socket on the USB hub. Enter it under **Power** in the
connection's form (for every kind of connection). A button **Power cycle** then appears next to
**Restart**: the device is closed, the switch goes off for 5 seconds and on again, and the
device is opened again. With automatic restarts set up, one power cycle follows the three
restarts that did not help. A device that stays missing as long as the minutes without data
gets its power cycled once too, since restarts cannot help there. Choose a switch that nothing else depends on, and never the one that
feeds Home Assistant itself.

Both are also buttons in Home Assistant (see below).

**The whole app**: with **Watchdog** switched on on the app's page in Home Assistant, the app is
restarted when it stays unhealthy: ser2net no longer answers, the app hangs, an EnOcean gateway
does not take clients on its port, or a Modbus, 1-Wire or network port that was listening has
stopped. A port another program holds from the start does not count, since a restart would not
free it; the connection says that it cannot be opened.

## Status, traces and line errors

- **Status**: device present (and which adapter it is), clients with address, time and bytes,
  data rate and the last data from the device.
- **Live data and traces**: ser2net traces every connection into memory and the app reads
  along. The live view works at any time and takes no client place. **Recording** to files
  (from the device, to the device or both) is switched per connection on its **Live and recording** tab without touching
  ser2net – no client is disconnected. Files:
  `/addon_configs/<…>_device_proxy/trace/<name>-<start date>.log`, a new file each time recording is
  switched on and when the size is reached, the oldest above the limit are deleted
  (**Settings → Retention and logging**).
- **Capture on faults** (on the **Live and recording** tab, per connection, off at first): the app holds the
  last 30 seconds back and saves them, with the 10 seconds after, when something goes wrong:
  the device is missing or not reachable, a Modbus request gets no or a broken answer, line
  errors, no data for the minutes set under "Warn when no data for", a restart of ser2net or
  the proxy, and others you choose. **Save now** does it by hand. No client is disconnected.
  The file (`<name>-incident-<date>.log`, listed with the recordings) holds the frames and the
  app's events between them. Before and after hold 256 KB each at most, so on a very busy line
  the file reaches back less far than set. A fault of the same kind starts a new file only once it
  has not come up for 5 minutes, so a device that stays silent gives one file; at most 20 are
  kept per connection. Like recordings they contain the data and
  the clients' addresses, and they are not in Home Assistant's backups.
- **Viewing a file** (the eye in the list of files): the recording or incident as a timeline of
  frames, events of the app, clients coming and going and, in an incident, the trigger. Search
  for text, hex, a register or a sender ID, and filter by direction, client, unit or faults. A
  serial connection's data names no client, so filtering by one shows only the lines naming it.
  Events are searched by their English text and their values. Of a file larger than 8 MB the
  last 8 MB are shown; download it for the rest.
- **For Wireshark** (**As pcap** on a viewed Modbus file): the traffic between the app and the
  device as Modbus TCP packets, from the address of the client that asked to a stand-in for the
  device on port 502. RTU frames get a Modbus TCP head instead of their checksum; broken answers
  are left out, and so are requests answered from the cache, which never reach the device. The
  app's own requests and what was heard on a bus come from the made-up address 10.0.0.2. Like
  the view, the export holds the last 8 MB of a larger file.
- **Z-Wave sticks** (connections made from the Z-Wave template): the live view and opened files
  say in words what the Serial API frames are, e.g. the function, the node, the command class
  and whether a message reached it; search and the node filter work on that. The recorded file
  itself keeps the bytes only. Sticks that number nodes with two bytes (Long Range
  regions) are recognised from their frames. Not decoded: encrypted payloads.
- **Line errors** (frame, parity, overrun, break) come from the adapter's driver while the
  device is open. Rising numbers usually mean a wrong baud rate or format. Not every driver
  counts them. Once the cause is fixed, "Seen" counts them from 0 again on the page; the Home
  Assistant sensor and the notification keep counting since the start.
- **FTDI latency**: FTDI adapters wait 16 ms before passing data on; "low latency" sets 1 ms
  (better for Z-Wave). If the system does not let the app change it, the app says so.

### Adding a recording

**Recordings → Add a recording** (also in the search) takes a `.log` file of this app, for
example one from an issue. The app checks it and keeps it under a name that starts with
`import-`; it belongs to no connection and is not rotated away. 8 MB at most. A Modbus
recording can be played back right away. A file dropped on **Import connections** is
recognised and passed on. Test cases (`.json`) cannot be added.

### Playing a recording back as a device

In the view of a Modbus recording, **Play back as a device** starts a Modbus TCP server on a
free port that answers as the recorded device did. This lets you reproduce a fault without the
hardware, or try a program while the real device runs on. Nothing reaches a device.

- Each request (unit and content) gets its recorded answers in their order, then from the start
  again. With **With answer times and missing answers** the app waits as the device did and
  stays silent where it did.
- What was not recorded: a write (functions 5, 6, 15, 16) is acknowledged, anything else gets a
  Modbus exception; an unknown unit answers "target device failed to respond" (0x0B). A read
  has to be recorded exactly as asked, a part of a range does not count.
- A connection's unit mapping applies to the playback too: clients ask the same unit as usual.
- Who may connect is who may connect by the settings. Only one playback runs at a time, and it
  ends by itself after an hour.

### Test connection

**Create test connection** (in the same card) turns a Modbus recording into a connection of its
own that stays: its device is the recording. Programs and write access can be tried against it,
with clients, write protection and live view as on a real connection. The app keeps a copy of the
recording (at most its last 8 MB), so the original may be rotated away or deleted. The unit map
and the register lines come from the connection the file belongs to.

- Nothing of it goes out: no entities, no notifications, no availability statistics, and units
  cannot be routed between test and real connections. In the list, test connections form a group
  of their own and do not count as problems. Programs you connect to their port yourself get
  recorded values.
- Retries are 0: a retry would take the next recorded answer instead of repeating the device's
  silence.
- A test connection stays one, and a real one never becomes one.
- **Add test entities to Home Assistant** (needs MQTT, off at first): the register entities appear
  on a device of their own, "Test: …", without long-term statistics; Home Assistant still records
  its normal history. Each poll uses up the next recorded value. Switching it off or deleting the
  connection removes the device and its entities.
- App backups do not hold the copies. After restoring one, the connection says that the recording
  is missing: delete it and create it again. A backup with a test connection cannot be restored in
  older versions.

### Comparing two recordings

"It worked yesterday": in the view of a Modbus recording, choose another file under
**Compare**, best one from a day when everything worked. Each request (unit and content) is
compared, the weightiest first: missing answers, new exceptions, requests that are new or no
longer made, slower answers (more than twice as long and at least 20 ms more) and other values,
with address, old and new value.

### When a device slowly gets worse

For each Modbus connection the app remembers, hour by hour, how long the answers take and how
many requests get no good answer. Every 5 minutes it holds the last 24 hours against the two
weeks before them and reports when answers take more than twice as long (and at least 20 ms
longer) or the share of failures is more than 5 percentage points higher. A cable, a power
supply or a new client is often behind it.

- Reported as an event and as a notification (switch off under Settings → Notifications:
  "A device gets slower or fails more often").
- It takes requests on at least 3 days before, so after an update a few days pass before the
  app can say anything.
- If it stays slow, that becomes the new normal after about a week.
- A device that is not reachable does not count; the app reports that as an outage. Connections
  that only listen are not watched.

## Tools for smart meters

In a connection's **Tools** tab:

- **Check meter data** reads the last 30 seconds as SML (binary, each telegram's CRC
  checked) or D0 (text) and shows the readings, e.g. the import total.
- **Detect baud rate** listens at each speed and format in turn and offers the best matches
  to take over. ser2net lets go of the device meanwhile (up to about a minute): the
  connection's clients are disconnected and connect again afterwards. Nothing is sent to the
  device, so it works with meters that push their data.

**Meter readings as entities** (on the **Settings** tab under **App**, on by default with the eHZ
templates): with MQTT the connection's device in Home Assistant gets "Meter reading import"
and "Meter reading export" in kWh and "Power" in W, ready for the Energy dashboard. The app
reads them from the data the meter sends anyway (SML only from telegrams with a correct CRC),
so no extra integration and no client place is needed; but ser2net opens the device only
while a client is connected, so with no other client switch on **Keep the device open**.

## Events and history

**Events** is one list: the stored history, going on live, newest first, with filters for
connection, period, text and level and a button to pause. Above it stands the stability over up to
30 days in short (which connections dropped how often and how available they are); **Show all**
shows every connection with bars per day. Repeating events, such as
a stick that keeps dropping out, are summed up per client; the row says how often and when last.
With Modbus, EnOcean and 1-Wire, refused clients appear
too: all places taken, network not allowed, maintenance or blocked. With serial connections
ser2net decides by itself and does not tell the app. The start and end of the app, MQTT and
problems with the configuration, the history or the list of blocked clients are here as well. A
warning means something needs attention; your own actions are info. The history is kept 30 days by
default.
**Settings → Configuration history** keeps the last 25 configurations with their
differences; each one can be restored. Client names and the notification about new computers
make no version and stay as they are when a version is restored.

**Before saving** the connection form names the running connections that saving sets up again
or stops and how many clients have to connect again ("only this connection" is not always
so: a fallback or **Who may connect** touches others). The same goes for the questions before a
change to **Who may connect** or the home networks, an import, and restoring a version or a
backup. **After saving**: when a connection that worked before stops working (device not
reachable, port taken), the connections page and the connection's page say so, with **Restore
the version before** – the configuration as it was before the change, in one step.

## Clients

**Settings → Clients** shows new, known and blocked computers in one list. The dot in front gives
the state: green connected, grey not connected, yellow new, red blocked. A click on a known
computer opens the field for the name, saved when you leave it; in the details of a connection the
pencil next to a client does the same. The name shows next to the address in the lists of clients and
in the events. This host is called Home Assistant by itself, addresses in the Supervisor network
App; a name of your own goes first.

A name can also hold on one connection only, for example when several integrations of Home
Assistant come from the same address: the pencil on a connection's page offers **Only on this
connection**, and an opened client in **Settings → Clients** lists such names to change or
remove them. Such a name goes before the one for all connections; left empty, that one applies again.

Below it is the computer's history: a timeline per connection over 7 days or 24 hours and the recent
connections with duration and data. Short visits close together, from a polling client or when the
connection keeps dropping, are summed up in one row and marked yellow. Refused attempts (red) exist
for Modbus, EnOcean and 1-Wire; on serial connections the amount of data is as exact as the last status read.
The history is kept as long as the event history and goes when the computer is removed.

The ports have no login, so a computer that connects for the first time is reported: an event and,
unless switched off there, a notification in Home Assistant. It stays at the top of the list as
**New** until you mark it as **Known** or give it a name. The list holds at most 50 new computers,
from six on one notification covers them. Home Assistant, its apps and this host always count as
known and are in the list only while connected; after the first start (or the update that brought
this) the app takes the clients of the first ten minutes as known without a word.

**Block** keeps a computer away from every connection until you allow it again with **Release**; it
works from the list or with **Block an IP address**. It is disconnected at once. ser2net cannot drop
a single client, so on serial connections that would let it in, all clients reconnect once when you
block or release it. A block applies to the IP address: a device that gets a new one is no longer
blocked. Home Assistant, its apps and this host cannot be blocked. Ports of an own `ser2net.yaml`
are not covered. With Modbus, EnOcean and 1-Wire the line shows how often the computer was refused since
the start; ser2net does not report that.

**Remove** takes a computer that is not connected off the list, with its name; if it connects again
it counts as new. Diagnostics leave out the names and addresses of clients.

## Notifications

Problems appear under Home Assistant's bell: one notification per connection and problem,
updated instead of repeated, and removed when the problem is gone (can be switched off).
Optionally a notify service (e.g. the companion app on a phone) gets them too.

- Per connection (in the connection's form): device missing (for Modbus also: not
  reachable), no client connected (after a few minutes), no data from the device for a set
  time (serial devices, only while the device is open). A Modbus port that cannot be opened
  is always reported. An EnOcean gateway: not reachable, and air time at 80 % of the limit;
  with a fallback: running on the fallback (instead of "not reachable", with the reason), and
  the fallback not ready (switched off, not connected, other base ID, not answering). A 1-Wire
  bus: owserver not reachable, and devices missing from the bus (with their names).
- For all (**Settings → Notifications**): a client stops reading, line errors rise, ser2net
  keeps restarting, your own `ser2net.yaml` cannot be used.

A problem is reported only after it lasted the grace time (30 s by default) and not in the
first minute after the app started.

## Entities in Home Assistant (MQTT)

With an MQTT broker in Home Assistant (e.g. the Mosquitto add-on) the app creates one device
per connection through MQTT discovery. Usually nothing to set up: the broker comes from the
Supervisor. Another broker (host, port, user, password, TLS) can be set under **Settings →
MQTT entities**, where the entities can also be switched off.

| Entity | Content |
|---|---|
| Device connected | the device is plugged in |
| Clients | connected clients |
| Data rate | bytes per second from the device |
| Data from the device | bytes since ser2net started |
| Last data | when the device last sent something |
| Line errors | errors counted by the driver since the start |
| Active (switch) | turns the connection on and off |
| Disconnect clients (button) | closes the connections of all clients; they may connect again |
| Restart connection (button) | closes the device and opens it again, the clients connect again |
| USB reset (button) | only with a device of this host: resets the USB adapter and restarts |
| Power cycle (button) | only with a power switch set: cuts the power for 5 seconds and restarts |

A Modbus connection has: its registers as entities (see above), device reachable, clients, requests, unanswered requests, answer
time, the switch and the buttons. An EnOcean gateway has: gateway reachable, clients, telegrams
from the gateway, air time (share of the 1 % limit), the switch and the buttons; with a fallback
also "Fallback gateway active" (a problem while it stands in), "Active gateway" (the name of the
one in use), "Fallback gateway ready" and the buttons "Switch to the fallback gateway" and "Back
to its own gateway" (as on the card **Gateways**). "Gateway reachable" stays the gateway's own
hardware. A 1-Wire bus has: device reachable (the owserver), clients, 1-Wire devices, missing
1-Wire devices, requests, the switch and the buttons, with a USB adapter of this host also
**USB reset**. The values of the sensors come from Home Assistant's 1-Wire integration, not from
the app.

The buttons are meant for automations, e.g. restarting a stick that hangs.
**Disconnect clients** is also on a connection's page, next to its clients.

**Entity IDs**: New entities are called `sensor.device_proxy_<connection>_<entity>`. Existing ones
keep their ID until you change them under **Settings → MQTT entities → Entity IDs**. The preview names every
change and where automations, scripts, scenes or groups use the ID. There, and in dashboards and
templates, you have to enter the new IDs yourself.

**Events as triggers**: Each connection has an entity "Events". Its attribute `event_type` says what
happened, such as `modbus_down`, `device_missing`, `client_new`, `write_blocked`,
`onewire_device_missing`, `onewire_value_85`, `tls_cert_changed` or `tls_client_rejected`, along with details
like `address` and `message`. Repeats the app sums up are not sent one by one. A trigger is a state
change of this entity with the condition `trigger.to_state.attributes.event_type == 'modbus_down'`.

Plus a device **Device Proxy** with "ser2net running". Without a broker nothing changes, the Connections page only says so and the note can be hidden. A
broker of your own such as EMQX is not found by itself and has to be entered. Prefix
(`homeassistant`), base topic (`device_proxy`) and the update interval are in **Settings → MQTT
entities**; the entity names follow the language of the notifications. Two installations on
the same broker each need a base topic of their own.

## Coming from ha-modbusproxy

Copy the options of ha-modbusproxy (its **Configuration** tab → ⋮ → **Edit in YAML**) and
paste them under **Settings → Back up and transfer → Import**; each device becomes a Modbus connection
with the same ports, timeout and `connection_time`. A modbus-proxy configuration file
(YAML or TOML, `devices` with `modbus: url`, `listen: bind` and `unit_id_remapping`) works
too. At the start a file
`import/modbus-proxy.yaml` in the app's config folder is taken over like a ser2net file.

**Stop ha-modbusproxy first**: both apps listen on the host's network, so only one can have
port 502. The clients (e.g. the Modbus integration) need no change when the ports stay.

## Taking over an existing configuration

A ser2net 4 `ser2net.yaml` (version 1 or 2, with defines and defaults) or a ser2net 3
`ser2net.conf` can be imported:

- in the web interface: choose or paste the file, check the preview (what is taken over,
  what collides with an existing connection, what cannot be taken over) and choose per
  collision: replace, new port or skip;
- or at the start: put the file into the app's config folder as `import/ser2net.yaml` or
  `import/ser2net.conf` (`/addon_configs/<…>_device_proxy/import/`). Collisions are skipped, the
  app log lists all notes and the file is renamed to `….imported-<time>`.

`/dev/ttyUSB3` and the like are replaced by their stable by-id (else by-path) name. Not
taken over: other accepters than TCP (SSL, SCTP, UDP, mux, certauth), other devices than
serial ports, unknown serial options, rotators, LEDs and admin sections. Unknown ser2net
options become further options.

Keep the old ports and the clients need no change. Stop the old ser2net first – both cannot
listen on the same port.

ser2net ignores the modem lines only with `local`; the forms set it for new connections, an
import keeps what the file says.

**Export as ser2net YAML** writes the serial connections as a ser2net 4 `ser2net.yaml` for any
ser2net; Modbus, EnOcean and 1-Wire connections are not part of it, because the app serves them
itself.

## Backup and restore

**Settings → Back up and transfer** saves everything the app was set up with – all
connections (serial, Modbus, EnOcean, 1-Wire) and the settings, with the names of the 1-Wire
devices – as one JSON file. **Restore from
backup** shows what the file holds and replaces the current configuration after you confirm;
the old state stays in the configuration history. The file contains the MQTT login, so do not
pass it on. Client names are in it, the list of known and blocked computers is not, and neither are
certificates, keys and remembered fingerprints. The app's data is also part of Home Assistant's own backups, except the recorded
traces and EnOcean captures (the folder `trace/`), which can be large.

## Using your own ser2net.yaml

For setups the forms cannot express, **Settings → ser2net.yaml → Own file**
uses your file as it is (`/addon_configs/<…>_device_proxy/ser2net.yaml`, editable in the app with
a check). It must not contain an admin section: the app adds its own. Status, events,
history, notifications and MQTT keep working, with ser2net's connection names; the forms,
"keep open" and the meter tools are not used meanwhile. Modbus, EnOcean and 1-Wire connections
are not ser2net's and keep working; their ports must not appear in your file.

Your file is used without limits, so it can do anything ser2net can – including options such
as `connback`, which can start programs. Whoever can write the app's config folder (e.g.
over Samba) can do that as well; the forms and the import only take harmless further options.

## Proxmox

When Home Assistant runs as a VM, pass the USB adapters through to the VM. Identical
adapters without a serial number can only be told apart when they are passed through by
USB port, not by vendor and product ID. If a stick keeps disconnecting, try switching the
USB3 option of the passed-through device. A 1-Wire USB adapter (DS9490R, DS1490F) is passed
through the same way (USB ID 04fa:2490); it must not be passed through to another VM at the same
time.

## Test cases for issues

**As a test case** in a connection's live data downloads its last few hundred frames as a
file to attach to an issue, so an odd inverter or gateway can be looked at without the
hardware. Client addresses are left out; EnOcean sender IDs and the base ID are replaced by
made-up ones (the checksums computed again). Modbus registers stay as they are, and a smart
meter's telegrams contain the meter's number: look before you share. The development server
plays a test case back as a device: `python tools/dev_server.py 8399 --replay file.json`.

## Diagnostics

**Settings → Help and info → Download diagnostics** gets a ZIP with versions, configuration, status,
devices and the recent events. IP addresses, host names and the MQTT login are replaced,
fingerprints of certificates and the names of certificate files are left out, and clients are only
counted. For a 1-Wire bus it holds the devices with their values and faults, the owserver's counters
and last messages and the writes, with the IDs of the devices but without the names you gave them.
Connection names and device paths stay in (a `/dev/serial/by-id/…` path contains the adapter's
serial number): take a quick look before you attach it to a public issue.

## When something does not work

| What you see | What to check |
|---|---|
| Device missing | Is the adapter passed through to the VM? Does it show in the device list? Plugged into another port: the page offers to take it over. |
| Waiting for ser2net | The app log: ser2net reports why it does not start (e.g. a port in use). |
| A client is refused | **Who may connect** or `remaddr`: is the client's address allowed? |
| Data looks like noise | Baud rate or format: use **Detect baud rate** or the template. |
| Line errors rise | Same as noise; also the cable or the USB3 option in Proxmox. |
| All clients slow | A client stopped reading (marked on the connection). |
| "Change pending" | ser2net applies a change when the clients reconnect; the app disconnects them. |
| Modbus "port in use" | Another app (e.g. ha-modbusproxy) still listens on the port: stop it. |
| Modbus "not reachable" | Address and port of the device; does the device allow only one connection that another program still holds? |
| Modbus answers 0x0B, or the page shows timeouts | The device does not answer in time: **Details** on the last error (**Overview** tab) shows the request and what to do. For RTU also check baud rate, format and wiring (A/B). |
| 1-Wire "not reachable" | Source owserver: address and port, is the owserver running? Source USB: is the adapter passed through (the form says whether it finds it)? The owserver card shows owserver's last messages. |
| 1-Wire sensor missing | Wiring and pull-up; **Search the bus now** after fixing it. Taken off on purpose: **Forget**. |
| 1-Wire 85 °C or outliers | Parasite power (the chip says so), a long or star-shaped bus, too many sensors converting at once; a third wire for VDD helps. |

## Files

| Path | Content |
|---|---|
| `/addon_configs/<…>_device_proxy/ser2net.yaml` | your own configuration (optional) |
| `/addon_configs/<…>_device_proxy/import/` | a file to take over at the start (`ser2net.yaml`, `ser2net.conf`, `modbus-proxy.yaml`) |
| `/addon_configs/<…>_device_proxy/trace/` | recorded traces and EnOcean captures (`.jsonl`), not in Home Assistant's backups |
| `/ssl/` | Home Assistant's certificates, read only: for connections with **From /ssl** |
| app data (in the backup) | connections, settings, history, configuration versions, known and blocked clients, the 1-Wire devices seen per connection, the app's certificate and key, the remembered certificates of devices |
