"""The app's configuration: settings and connections, versioned and validated.

Stored as JSON in /data; every value has a default, so older files load. SCHEMA counts the
format; migrate() lifts older versions before they are read.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import secrets
import socket
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

from .clients import parse_connection_names, parse_names
from .i18n import LANGUAGES
from .modbus_entities import parse_entities
from .onewire_bus import parse_names as parse_onewire_names

_LOGGER = logging.getLogger(__name__)

SCHEMA = 1
NAME_MAX = 64  # characters of a connection's name
# ser2net's admin interface: a socket inside the container only, so no other program on the
# host (the app runs in the host network) can reach it; it has no authentication
ADMIN_SOCKET = "/run/ser2net-admin.sock"
INGRESS_PORT = 18399  # the web interface (config.yaml ingress_port)
RESERVED_PORTS = {INGRESS_PORT: "the app's web interface"}
LOG_LEVELS = ("info", "debug")

MODES = ("raw", "rfc2217", "telnet")
PARITIES = ("n", "e", "o", "m", "s")
LINE_STATES = ("", "on", "off")
TRACE_MODES = ("off", "rx", "tx", "both")
LISTEN = ("local", "apps", "lan", "all")
SOURCES = ("forms", "custom")
ENOCEAN_TEMPLATES = ("fam_usb", "fam14", "fgw14_usb", "usb300", "mgw_eth", "symcon_lan", "enocean")
# starting values for the devices of a vendor (PROFILES in panel-src/src/modbus.js)
MODBUS_PROFILES = (
    "mb_solaredge",
    "mb_huawei",
    "mb_fronius",
    "mb_sma",
    "mb_kostal",
    "mb_sungrow",
    "mb_victron",
)
TEMPLATES = (
    "generic",
    "ehz_sml",
    "ehz_d0",
    "zwave",
    "zigbee",
    "modbus",
    *MODBUS_PROFILES,
    *ENOCEAN_TEMPLATES,
    "onewire",
    "tcp",
    "zigbee_tcp",
)
# shared by ser2net, or by a proxy in the app (kinds.py)
KINDS = ("serial", "modbus", "enocean", "onewire", "tcp")
LINKS = {  # how a proxy reaches its device
    # "recording": a test connection, its device is a recording (playback.py)
    "modbus": ("tcp", "rtu", "rtu_tcp", "rtu_listen", "recording"),
    "enocean": ("serial", "tcp"),
    # another owserver in the network, a USB adapter of this host or a serial 1-Wire master
    # (iButtonLink LINK, Link45) on a serial bridge in the network, both with the app's own
    # owserver (onewire.py)
    "onewire": ("owserver", "usb", "link"),
    "tcp": ("tcp",),  # a device in the network, forwarded as it is (tcp.py)
}
# what owserver speaks to the serial 1-Wire master (link "link"): iButtonLink's ASCII LINK
# protocol (--link), or the binary DS2480B protocol (-d) that the LINKs also understand, as
# a DS2480B or DS9097U on a serial bridge (IP-Symcon talks to a Link45 that way)
LINK_PROTOCOLS = ("link", "ds2480b")
OWSERVER_PORT = 4304
TCP_DECODE = ("", "http")  # what the trace of a TCP forwarder reads in the bytes
HTTP_PORT = 80
# how a TCP forwarder checks the certificate of a device that speaks TLS: remember the first
# one, verify it against the system's authorities, or not at all
TLS_VERIFY = ("pin", "verify", "none")
TLS_CERTS = ("own", "ssl")  # the certificate shown to the programs: the app's or one from /ssl
SERIAL_LINKS = {"rtu", "rtu_listen", "serial"}  # the links that open a serial device of this host
ESP_PROTOCOLS = ("esp2", "esp3")
# the gateway's model for the EnOcean Eltako integration (discovery), with the protocol it
# speaks: the app only passes bytes on and cannot tell, so it is entered in the form
GATEWAY_MODELS = {
    "fam_usb": "esp2",
    "fgw14_usb": "esp2",
    "fam14": "esp2",
    "esp2": "esp2",
    "mgw_eth": "esp3",
    "symcon_lan": "esp3",
    "esp3": "esp3",
}
# the model a gateway made from a template had before there was the field
TEMPLATE_MODELS = {
    "fam_usb": "fam_usb",
    "fam14": "fam14",
    "fgw14_usb": "fgw14_usb",
    "usb300": "esp3",
    "mgw_eth": "mgw_eth",
    "symcon_lan": "symcon_lan",
}
# switch over when the gateway stops answering too, or only when its connection is gone
FALLBACK_TRIGGERS = ("probe", "disconnect")
FALLBACK_RETURNS = ("auto", "manual")
WRITE_ACCESS = ("all", "none", "listed")
# what "the fallback becomes the gateway" swaps between two EnOcean connections: the hardware
GATEWAY_HARDWARE = (
    "template",
    "model",
    "link",
    "device",
    "host",
    "host_port",
    "baud",
    "data_bits",
    "parity",
    "stop_bits",
    "rtscts",
    "xonxoff",
    "local",
    "low_latency",
    "dtr",
    "rts",
    "send_gap_ms",
)

_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"  # a name between dots
HOST = re.compile(rf"{_LABEL}(\.{_LABEL})*|\[?[0-9A-Fa-f.]*:[0-9A-Fa-f:.]*\]?")  # name, IPv4, IPv6
PRIVATE_NETWORKS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
)
# Home Assistant itself and the other apps (the Supervisor's network, IPv4 and IPv6)
APPS_NETWORKS = ("127.0.0.0/8", "::1/128", "172.30.32.0/23", "fd0c:ac1e:2100::/48")
# who may write to a new Modbus connection that names nobody: Home Assistant and the other
# apps (the panel's form starts with the same, panel-src/src/pages/edit.js)
MODBUS_WRITE_CLIENTS = "127.0.0.1, 172.30.32.0/23"
# who may connect to a new Z-Wave or Zigbee stick, or a Zigbee coordinator in the network,
# that names nobody: it has no login and takes commands, so Home Assistant and the other apps
# only (as the panel's template)
ZWAVE_CLIENTS = MODBUS_WRITE_CLIENTS
OWN_NETWORK = "own"  # in Settings.lan_networks: the network of this host
HOST_NETWORK: str | None = None  # set from the Supervisor (controller.py), e.g. 192.168.1.0/24
# options the forms set; "weitere Optionen" may not set them a second time
MANAGED_OPTIONS = {
    "max-connections",
    "kickolduser",
    "chardelay",
    "banner",
    "openstr",
    "closestr",
    "connector-retry-time",
    "remaddr",
    "trace-read",
    "trace-write",
    "trace-both",
    "trace-hexdump",
    "trace-timestamp",
}
OPTION_KEY = re.compile(r"[a-z][a-z0-9-]*")
# the further ser2net options "weitere Optionen" may set: harmless ones only. Not connback (its
# gensio string can start a program), no logins, LEDs or files.
EXTRA_OPTIONS = {
    "telnet-brk-on-sync",
    "chardelay-scale",
    "chardelay-min",
    "chardelay-max",
    "dev-to-net-bufsize",
    "net-to-dev-bufsize",
    "accepter-retry-time",
    "sendon",
    "closeon",
    "signature",
    "mdns",
    "mdns-port",
    "mdns-type",
    "mdns-domain",
    "mdns-host",
    "mdns-interface",
    "mdns-nettype",
    "mdns-name",
    "mdns-txt",
}
FILE_REFERENCE = re.compile(r"[*=]\{|\*\(")  # ser2net puts a file's content or a define here
POWER_SWITCH = re.compile(r"switch\.[a-z0-9_]{1,200}")
RS485 = re.compile(r"off|\d+:\d+(:(rts_on_send|rts_after_send|rx_during_tx|terminate_bus))*")


class ValidationError(ValueError):
    """One or more fields are wrong: {field: message}; field "" for the whole entry."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" if k else v for k, v in errors.items()))
        self.errors = errors


def _first(err: ValidationError) -> str:
    """The first wrong field of an error, for a short log line."""
    key, message = next(iter(err.errors.items()), ("", "invalid"))
    return f"{key.rsplit('.', 1)[-1]} {message}" if key else message


# what can start an incident (a capture with lead, trace.py): the events of a connection
INCIDENT_DEFAULT = (
    "device_missing",
    "modbus_down",
    "enocean_down",
    "onewire_down",
    "tcp_down",
    "line_errors",
    "client_stuck",
    "client_dropped",
    "ser2net_restart",
    "proxy_restarted",
    # not events of the log: a single request the Modbus device did not answer or answered
    # broken, and no data for the connection's silence_minutes (serial connections)
    "modbus_timeout",
    "modbus_error",
    "no_data",
    # a TCP forwarder: a request left unanswered, a connection the device broke, a 5xx
    "tcp_timeout",
    "tcp_error",
    "http_error",
)
INCIDENT_TRIGGERS = INCIDENT_DEFAULT + (
    "client_disconnected",
    "write_blocked",
    "write_blocked_register",
    "onewire_value_85",
    "onewire_value_spike",
)


def new_id() -> str:
    return secrets.token_hex(4)


@dataclass(frozen=True)
class Connection:
    name: str
    device: str  # the serial device ("" for a Modbus device reached over the network)
    port: int  # the TCP port the clients connect to
    id: str = field(default_factory=new_id)
    enabled: bool = True
    kind: str = "serial"
    template: str = "generic"
    baud: int = 9600
    data_bits: int = 8
    parity: str = "n"
    stop_bits: int = 1
    mode: str = "raw"
    max_clients: int = 1
    # serial side
    local: bool = True
    rtscts: bool = False
    xonxoff: bool = False
    hangup_when_done: bool = False
    nobreak: bool = False
    dtr: str = ""  # "" keeps the line as it is
    rts: str = ""
    rs485: str = ""
    low_latency: bool = False  # FTDI latency_timer 1 ms
    # connection
    timeout: int = 0
    kickolduser: bool = False
    chardelay: bool = True
    remaddr: str = ""  # "" follows the global listen setting
    banner: str = ""
    openstr: str = ""
    closestr: str = ""
    connector_retry_time: int = 0  # 0: ser2net's default
    # TCP side
    nodelay: bool = False
    bind: str = ""  # "" follows the global listen setting
    extra: tuple[tuple[str, str], ...] = ()
    # app features
    keep_open: bool = False  # the app stays connected, so the device is open without clients
    stuck_disconnect: bool = False  # disconnect the clients when one stops reading
    meter_entities: bool = False  # a smart meter's readings (SML, D0) as MQTT entities
    trace: str = "off"
    notify_missing: bool = True
    notify_no_client: bool = False
    # save what went over the connection before and after something went wrong
    incident: bool = False
    incident_pre_s: int = 30
    incident_post_s: int = 10
    incident_triggers: str = ""  # "": INCIDENT_DEFAULT, else kinds separated by commas
    silence_minutes: int = 0
    # after silence_minutes without data: "" only warn, "restart" the connection, "usb" reset
    # its USB adapter as well (controller.py, at most AUTO_RESTART_MAX times in a row)
    silence_restart: str = ""
    # a switch in Home Assistant that cuts the device's power, for a power cycle by hand and
    # as the last step of the automatic restarts ("switch.usb_hub", "" for none)
    power_switch: str = ""
    # a serial connection's data: a device of this host, or a serial bridge in the network
    # (ESPHome stream server, Tasmota reading head, USR-TCP232) at host and host_port
    source: str = "device"
    # Modbus proxy (kind "modbus")
    link: str = "tcp"  # Modbus TCP, Modbus RTU on the serial device, or RTU over TCP
    host: str = ""  # the device's address for "tcp" and "rtu_tcp"
    host_port: int = 502
    request_timeout_ms: int = 3000  # for the device's answer
    connect_delay_ms: int = 0  # wait after connecting before the first request
    retries: int = 1  # further attempts when the device does not answer
    request_gap_ms: int = 0  # extra pause between two requests
    device_connections: int = 1  # connections to a network device, requests in parallel
    write_access: str = "all"  # which clients may write: "all", "none" or "listed"
    write_clients: str = ""  # for "listed": addresses or networks
    write_registers: str = ""  # writes only to these addresses ("40100-40120 47000"); "" any
    # per client, instead of write_registers ("192.168.1.20 40100-40120" per line, "*" any
    # register, "none" no register); who may write at all stays write_access
    write_rules: str = ""
    listen_max_age_s: int = 60  # rtu_listen: registers heard longer ago count as unknown
    # several devices behind this port: a client unit → another Modbus connection of the
    # app and its unit ("2=0000beef:1 3=0000cafe")
    unit_routes: str = ""
    cache_ms: int = 0  # reads answered from the last answer this long (0: always ask)
    # registers the app reads itself and offers as entities over MQTT (modbus_entities.py)
    register_entities: str = ""
    entity_seconds: int = 30
    unit_map: str = ""  # "1=3, 2=5": a client's unit 1 goes to the device's unit 3
    probe_seconds: int = 0  # read a register after this long without requests (0: off)
    probe_unit: int = 1
    probe_function: int = 3  # 3 holding or 4 input registers
    probe_address: int = 0
    # a test connection (link "recording", playback.py): answer as late and as silently as
    # the device did, the file it was made from (only shown), and whether its register
    # entities appear in Home Assistant after all
    replay_faults: bool = True
    replay_name: str = ""
    test_entities: bool = False
    # EnOcean gateway (kind "enocean", enocean.py)
    esp_protocol: str = "esp2"
    model: str = ""  # GATEWAY_MODELS; "" leaves it out of the discovery
    send_gap_ms: int = 10  # pause after each frame sent to the gateway
    replay_size: int = 1000  # radio telegrams kept while no replaying client is connected
    replay_max_age_s: int = 900
    replay_persist: bool = False  # keep the replay buffer over a restart of the app (/data)
    # a second gateway with the same base ID that takes over when this one fails: the id of
    # another EnOcean connection, which then has no port or clients of its own (enocean.py)
    fallback: str = ""
    fallback_trigger: str = "probe"
    fallback_return: str = "auto"  # back to this gateway once it runs steadily again
    fallback_listen: bool = False  # radio telegrams of both gateways, duplicates dropped
    fallback_probe_s: int = 10  # seconds between base ID reads of this gateway
    fallback_misses: int = 3  # unanswered reads in a row: it counts as failed ("probe")
    fallback_stable_s: int = 60  # seconds it must run steadily before it takes over again
    # 1-Wire (kind "onewire", onewire.py): link "owserver" at host and host_port; who may
    # write is write_access and write_clients, as for Modbus
    # link "link": the serial bridge of the LINK master at host and host_port, spoken to
    # in link_protocol (LINK_PROTOCOLS)
    # link "usb" and "link": how long the own owserver answers a read value from its cache
    # (its --timeout_volatile, 15 s by default; 0: always from the bus)
    owserver_cache_s: int = 15
    link_protocol: str = "link"
    # a port for programs that read the bus over HTTP, as OWFS's owhttpd (2121); 0: none
    http_port: int = 0
    # TCP forwarder (kind "tcp", tcp.py): the device at host and host_port; "http" reads
    # requests and answers in the trace, request_timeout_ms is how long an answer may take
    tcp_decode: str = ""
    # the device takes one connection only (tcp.py)
    single_connection: bool = False
    # TLS to the device and, only then, to the programs as well (certs.py, tcp.py)
    tls_device: bool = False
    tls_verify: str = "pin"  # TLS_VERIFY
    tls_app: bool = False
    tls_cert: str = "own"  # TLS_CERTS
    tls_ssl_cert: str = "fullchain.pem"  # for "ssl": file names in /ssl
    tls_ssl_key: str = "privkey.pem"

    @property
    def uses_device(self) -> bool:
        """Has a serial device: ser2net's connections and a proxy's on a local adapter."""
        if self.kind == "serial":
            return self.source == "device"
        return self.link in SERIAL_LINKS

    @property
    def is_test(self) -> bool:
        """Its device is a recording: nothing of it goes out to Home Assistant, in
        notifications or in statistics. The link alone decides it, there is no switch."""
        return self.kind == "modbus" and self.link == "recording"

    @property
    def onewire_usb(self) -> bool:
        """A 1-Wire bus on a USB adapter of this host: no serial device, no network address."""
        return self.kind == "onewire" and self.link == "usb"

    @property
    def onewire_own(self) -> bool:
        """A 1-Wire bus the app runs its own owserver for: a USB adapter or a LINK master."""
        return self.kind == "onewire" and self.link in ("usb", "link")

    @property
    def remote(self) -> bool:
        """Reaches its device over the network (host and host_port): a proxy, or a serial
        connection on a serial bridge."""
        return not (self.uses_device or self.onewire_usb or self.is_test)

    @property
    def upstream(self) -> str:
        """Where a proxy's device is, for messages."""
        if self.is_test:
            return self.replay_name or "recording"
        if self.uses_device:
            return f"{self.device} {self.serial_format}"
        if self.onewire_usb:
            return "USB"
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.host_port}"

    @property
    def alias(self) -> str:
        """The connection's name inside ser2net: stable when the connection is renamed."""
        return f"c_{self.id}"

    @property
    def serial_format(self) -> str:
        return f"{self.baud}{self.parity}{self.data_bits}{self.stop_bits}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["extra"] = [list(pair) for pair in self.extra]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Connection:
        if not isinstance(data, dict):
            raise ValidationError({"connection": "is not an object"})
        errors: dict[str, str] = {}
        values: dict[str, Any] = {}
        for f in fields(cls):
            if f.name not in data:
                continue
            raw = data[f.name]
            try:
                values[f.name] = _coerce(f.name, raw, f.type)
            except (TypeError, ValueError):
                errors[f.name] = "has the wrong type"
        required_fields = ["name", "port"]
        probe = replace(_BLANK, kind=values.get("kind", "serial"), link=values.get("link", "tcp"))
        if probe.uses_device:
            required_fields.append("device")
        for required in required_fields:
            if required not in values and required not in errors:
                errors[required] = "is missing"
        if errors:
            raise ValidationError(errors)
        values.setdefault("device", "")  # a proxy that reaches its device over the network
        if values.get("kind") == "modbus" and "write_access" not in data:
            # a new connection: only Home Assistant and the other apps may write (saved ones
            # from before the field keep "all", migrate)
            values["write_access"] = "listed"
            values.setdefault("write_clients", MODBUS_WRITE_CLIENTS)
        if values.get("template") in ("zwave", "zigbee", "zigbee_tcp") and "remaddr" not in data:
            values["remaddr"] = ZWAVE_CLIENTS  # saved ones always have the field
        if values.get("kind") == "onewire" and "host_port" not in data:
            values["host_port"] = OWSERVER_PORT
        if values.get("kind") == "tcp":
            values.setdefault("host_port", HTTP_PORT)
            values.setdefault("request_timeout_ms", 10000)
            if values.get("template") == "zigbee_tcp":  # only one program may control it
                values.setdefault("single_connection", True)
        if values.get("kind") == "modbus" and values.get("link") == "recording":
            # a retry would take the next recorded answer instead of repeating the silence
            values.setdefault("retries", 0)
        if "model" not in data and values.get("kind") == "enocean":
            # saved before there was the field: the model of its template, if it fits
            model = TEMPLATE_MODELS.get(values.get("template", ""), "")
            if GATEWAY_MODELS.get(model) == values.get("esp_protocol", "esp2"):
                values["model"] = model
        connection = cls(**values)
        connection.validate()
        return connection

    @property
    def incident_kinds(self) -> set[str]:
        """The events that start an incident."""
        chosen = {k.strip() for k in self.incident_triggers.split(",") if k.strip()}
        return chosen or set(INCIDENT_DEFAULT)

    def validate(self) -> None:
        e: dict[str, str] = {}
        if not self.name.strip() or len(self.name) > NAME_MAX:
            e["name"] = f"1 to {NAME_MAX} characters"
        if not re.fullmatch(r"[0-9a-f]{8}", self.id):
            e["id"] = "is not an id of this app"
        if self.kind not in KINDS:
            e["kind"] = f"one of {', '.join(KINDS)}"
        if self.uses_device and (
            not self.device.startswith("/dev/") or re.search(r"[,\s]", self.device)
        ):
            e["device"] = "a path under /dev without commas or spaces"
        if not 1 <= self.port <= 65535:
            e["port"] = "between 1 and 65535"
        elif self.port in RESERVED_PORTS:
            e["port"] = f"used by {RESERVED_PORTS[self.port]}"
        if self.template not in TEMPLATES:
            e["template"] = f"one of {', '.join(TEMPLATES)}"
        if not 50 <= self.baud <= 4_000_000:
            e["baud"] = "between 50 and 4000000"
        if self.data_bits not in (5, 6, 7, 8):
            e["data_bits"] = "5 to 8"
        if self.parity not in PARITIES:
            e["parity"] = "n, e, o, m or s"
        if self.stop_bits not in (1, 2):
            e["stop_bits"] = "1 or 2"
        if self.mode not in MODES:
            e["mode"] = f"one of {', '.join(MODES)}"
        if not 1 <= self.max_clients <= 100:
            e["max_clients"] = "between 1 and 100"
        elif self.keep_open and self.kind == "serial" and self.max_clients < 2:
            e["max_clients"] = "at least 2 when the device is kept open (the app uses one)"
        for name in ("dtr", "rts"):
            if getattr(self, name) not in LINE_STATES:
                e[name] = "on, off or empty"
        if self.rs485 and not RS485.fullmatch(self.rs485):
            e["rs485"] = "off or <delay before>:<delay after>[:<conf>]"
        if not 0 <= self.timeout <= 86400:
            e["timeout"] = "0 to 86400 seconds"
        if not 0 <= self.connector_retry_time <= 86400:
            e["connector_retry_time"] = "0 to 86400 seconds"
        if self.remaddr:
            try:
                parse_networks(self.remaddr)
            except ValueError as err:
                e["remaddr"] = str(err)
        if self.bind:
            try:
                ipaddress.ip_address(self.bind)
            except ValueError:
                e["bind"] = "an IP address of this host"
        for key, _ in self.extra:
            if not OPTION_KEY.fullmatch(key):
                e["extra"] = f"{key!r} is not an option name"
            elif key in MANAGED_OPTIONS:
                e["extra"] = f"{key} has its own field"
            elif key not in EXTRA_OPTIONS:
                e["extra"] = f"{key} is not an option allowed here"
        if any(FILE_REFERENCE.search(value) for _, value in self.extra):
            e["extra"] = "no file references"
        for name in ("banner", "openstr", "closestr"):
            if len(getattr(self, name)) > 1000:
                e[name] = "at most 1000 characters"
            elif FILE_REFERENCE.search(getattr(self, name)):
                e[name] = "no file references"
        if self.trace not in TRACE_MODES:
            e["trace"] = f"one of {', '.join(TRACE_MODES)}"
        if not 1 <= self.incident_pre_s <= 120:
            e["incident_pre_s"] = "1 to 120 seconds"
        if not 1 <= self.incident_post_s <= 60:
            e["incident_post_s"] = "1 to 60 seconds"
        if unknown := self.incident_kinds - set(INCIDENT_TRIGGERS):
            e["incident_triggers"] = f"{sorted(unknown)[0]!r} is not a trigger"
        if not 0 <= self.silence_minutes <= 1440:
            e["silence_minutes"] = "0 to 1440 minutes"
        if self.silence_restart not in ("", "restart", "usb"):
            e["silence_restart"] = "empty, restart or usb"
        elif self.silence_restart and self.kind != "serial":
            e["silence_restart"] = "only for a serial connection"
        elif self.silence_restart and not self.silence_minutes:
            e["silence_restart"] = "needs the minutes without data"
        elif self.silence_restart == "usb" and not self.uses_device:
            e["silence_restart"] = "a USB reset needs a device of this host"
        if self.power_switch and not POWER_SWITCH.fullmatch(self.power_switch):
            e["power_switch"] = "a switch entity like switch.usb_hub"
        if self.kind != "serial":
            self._validate_link(e)
        elif self.source not in ("device", "tcp"):
            e["source"] = "device or tcp"
        elif self.source == "tcp":
            self._validate_host(e)
        if self.is_test:
            self._validate_test(e)
        elif self.test_entities:
            e["test_entities"] = "only for a test connection"
        if self.kind == "modbus":
            self._validate_modbus(e)
        elif self.kind == "enocean":
            self._validate_enocean(e)
        elif self.kind == "onewire":
            self._validate_writers(e)
            if self.link_protocol not in LINK_PROTOCOLS:
                e["link_protocol"] = f"one of {', '.join(LINK_PROTOCOLS)}"
            if not 0 <= self.owserver_cache_s <= 3600:
                e["owserver_cache_s"] = "0 to 3600 seconds"
            if not 0 <= self.http_port <= 65535:
                e["http_port"] = "0 (none) or 1 to 65535"
            elif self.http_port and self.http_port == self.port:
                e["http_port"] = "is the port for the owserver programs"
            elif self.http_port in RESERVED_PORTS:
                e["http_port"] = f"used by {RESERVED_PORTS[self.http_port]}"
        elif self.http_port:
            e["http_port"] = "only for a 1-Wire connection"
        if self.kind == "tcp":
            if self.tcp_decode not in TCP_DECODE:
                e["tcp_decode"] = "empty or http"
            if not 100 <= self.request_timeout_ms <= 60000:
                e["request_timeout_ms"] = "100 to 60000 ms"
            self._validate_tls(e)
        else:
            for name in ("single_connection", "tls_device", "tls_app"):
                if getattr(self, name):
                    e[name] = "only for a network device"
        if e:
            raise ValidationError(e)

    def _validate_test(self, e: dict[str, str]) -> None:
        """What a test connection cannot do: it would use up recorded answers by itself,
        switch something real, or reach a real device."""
        if self.probe_seconds:
            e["probe_seconds"] = "not for a test connection"
        if self.power_switch:
            e["power_switch"] = "not for a test connection"
        if self.device_connections != 1:
            e["device_connections"] = "1 for a test connection"
        if self.unit_routes:
            e["unit_routes"] = "units cannot be routed to or from a test connection"

    def _validate_link(self, e: dict[str, str]) -> None:
        links = LINKS.get(self.kind, ())
        if self.link not in links:
            e["link"] = f"one of {', '.join(links)}"
        elif self.remote:
            self._validate_host(e)
        if not 1 <= self.host_port <= 65535:
            e["host_port"] = "between 1 and 65535"

    def _validate_host(self, e: dict[str, str]) -> None:
        if not HOST.fullmatch(self.host) or len(self.host) > 253:
            e["host"] = "a host name or IP address"
        elif self.host_port == self.port and self.host in (
            *("127.0.0.1", "localhost", "::1"),
            *("0.0.0.0", "::"),
        ):
            e["host_port"] = "is this connection's own port"
        elif not 1 <= self.host_port <= 65535:
            e["host_port"] = "between 1 and 65535"

    def _validate_tls(self, e: dict[str, str]) -> None:
        if self.tls_app and not self.tls_device:
            e["tls_app"] = "only with HTTPS to the device"
        if self.tls_verify not in TLS_VERIFY:
            e["tls_verify"] = f"one of {', '.join(TLS_VERIFY)}"
        if self.tls_cert not in TLS_CERTS:
            e["tls_cert"] = f"one of {', '.join(TLS_CERTS)}"
        elif self.tls_cert == "ssl":
            for name in ("tls_ssl_cert", "tls_ssl_key"):
                value = getattr(self, name)
                if value in ("", ".", "..") or re.search(r"[/\\\0]", value):
                    e[name] = "a file name in /ssl, without a path"

    def _validate_writers(self, e: dict[str, str]) -> None:
        if self.write_access not in WRITE_ACCESS:
            e["write_access"] = f"one of {', '.join(WRITE_ACCESS)}"
        elif self.write_access == "listed":
            try:
                parse_networks(self.write_clients)
            except ValueError as err:
                e["write_clients"] = str(err)

    def _validate_enocean(self, e: dict[str, str]) -> None:
        if self.esp_protocol not in ESP_PROTOCOLS:
            e["esp_protocol"] = "esp2 or esp3"
        elif self.model and self.model not in GATEWAY_MODELS:
            e["model"] = f"one of {', '.join(GATEWAY_MODELS)}"
        elif self.model and (speaks := GATEWAY_MODELS[self.model]) != self.esp_protocol:
            e["model"] = f"{self.model} speaks {speaks.upper()}, not this protocol"
        if not 0 <= self.send_gap_ms <= 1000:
            e["send_gap_ms"] = "0 to 1000 ms"
        if not 0 <= self.replay_size <= 100000:
            e["replay_size"] = "0 to 100000 telegrams"
        if not 0 <= self.replay_max_age_s <= 86400:
            e["replay_max_age_s"] = "0 to 86400 seconds"
        if self.fallback and not re.fullmatch(r"[0-9a-f]{8}", self.fallback):
            e["fallback"] = "the id of another EnOcean connection"
        elif self.fallback == self.id:
            e["fallback"] = "not the connection itself"
        if self.fallback_trigger not in FALLBACK_TRIGGERS:
            e["fallback_trigger"] = f"one of {', '.join(FALLBACK_TRIGGERS)}"
        if self.fallback_return not in FALLBACK_RETURNS:
            e["fallback_return"] = f"one of {', '.join(FALLBACK_RETURNS)}"
        if not 3 <= self.fallback_probe_s <= 300:
            e["fallback_probe_s"] = "3 to 300 seconds"
        if not 1 <= self.fallback_misses <= 20:
            e["fallback_misses"] = "between 1 and 20"
        if not 5 <= self.fallback_stable_s <= 3600:
            e["fallback_stable_s"] = "5 to 3600 seconds"
        elif (
            self.fallback_trigger == "probe"
            and self.fallback_return == "auto"
            and self.fallback_stable_s < self.fallback_probe_s
        ):  # steady needs at least two reads, or one answer would do
            e["fallback_stable_s"] = "at least the time between two reads"

    def _validate_modbus(self, e: dict[str, str]) -> None:
        if not 100 <= self.request_timeout_ms <= 60000:
            e["request_timeout_ms"] = "100 to 60000 ms"
        if not 0 <= self.connect_delay_ms <= 10000:
            e["connect_delay_ms"] = "0 to 10000 ms"
        if not 0 <= self.retries <= 5:
            e["retries"] = "0 to 5"
        if not 0 <= self.request_gap_ms <= 10000:
            e["request_gap_ms"] = "0 to 10000 ms"
        if not 1 <= self.device_connections <= 4:
            e["device_connections"] = "1 to 4"
        if self.link == "rtu_listen" and not 1 <= self.listen_max_age_s <= 3600:
            e["listen_max_age_s"] = "1 to 3600 seconds"
        if self.link in ("rtu", "rtu_listen") and self.device_connections > 1:
            e["device_connections"] = "1 for a serial device"
        if not 0 <= self.cache_ms <= 60000:
            e["cache_ms"] = "0 to 60000 ms"
        try:
            parse_unit_map(self.unit_map)
        except ValueError as err:
            e["unit_map"] = str(err)
        if self.probe_seconds and not 5 <= self.probe_seconds <= 3600:
            e["probe_seconds"] = "0 or 5 to 3600 seconds"
        if not 0 <= self.probe_unit <= 255:
            e["probe_unit"] = "0 to 255"
        elif self.probe_unit == 0 and self.link != "tcp":
            e["probe_unit"] = "not 0 on RTU: a broadcast, nothing answers it"
        if self.probe_function not in (3, 4):
            e["probe_function"] = "3 or 4"
        if not 0 <= self.probe_address <= 65535:
            e["probe_address"] = "0 to 65535"
        self._validate_writers(e)
        try:
            parse_ranges(self.write_registers)
        except ValueError as err:
            e["write_registers"] = str(err)
        try:
            parse_write_rules(self.write_rules)
        except ValueError as err:
            e["write_rules"] = str(err)
        try:
            parse_entities(self.register_entities)
        except ValueError as err:
            e["register_entities"] = str(err)
        if not 5 <= self.entity_seconds <= 3600:
            e["entity_seconds"] = "5 to 3600 seconds"
        try:
            routes = parse_routes(self.unit_routes)
        except ValueError as err:
            e["unit_routes"] = str(err)
        else:
            if self.id in {target for target, _ in routes.values()}:
                e["unit_routes"] = "not the connection itself"


def parse_ranges(text: str) -> list[tuple[int, int]]:
    """ "40100-40120 47000" → [(40100, 40120), (47000, 47000)]; raises ValueError."""
    ranges = []
    for item in re.split(r"[\s,;]+", text.strip()):
        if not item:
            continue
        first, _, last = item.partition("-")
        try:
            a, b = int(first), int(last or first)
        except ValueError:
            raise ValueError(f"'{item}' is not an address or a range like 40100-40120") from None
        if not 0 <= a <= b <= 65535:
            raise ValueError(f"'{item}': addresses 0 to 65535, the first not above the last")
        ranges.append((a, b))
    return ranges


SENDER_ID = re.compile(r"[0-9A-Fa-f]{2}(-[0-9A-Fa-f]{2}){3}")
SENDER_NAME_LENGTH = 40


def parse_sender_names(text: str) -> dict[str, str]:
    """ "FE-E9-12-34 Kitchen switch" per line → {id in capitals: name}; raises ValueError."""
    names: dict[str, str] = {}
    for line in text.splitlines():
        sender, _, name = line.strip().partition(" ")
        if not sender:
            continue
        name = " ".join(name.split())
        if not SENDER_ID.fullmatch(sender):
            raise ValueError(f"'{sender}' is not a sender ID like FE-E9-12-34")
        if not 1 <= len(name) <= SENDER_NAME_LENGTH:
            raise ValueError(f"'{sender}': a name of 1 to {SENDER_NAME_LENGTH} characters")
        names[sender.upper()] = name
    return names


def parse_write_rules(text: str) -> list[tuple[str, list[tuple[int, int]] | None]]:
    """ "192.168.1.20 40100-40120" per line → (client, ranges), None for "*" (any register), an
    empty list for "none"; raises ValueError."""
    rules: list[tuple[str, list[tuple[int, int]] | None]] = []
    for line in text.splitlines():
        client, _, registers = line.strip().partition(" ")
        registers = registers.strip()
        if not client:
            continue
        if not registers:
            raise ValueError(f"'{line.strip()}': a client and its registers, * or none")
        parse_networks(client)
        rules.append(
            (
                client,
                None
                if registers == "*"
                else []
                if registers == "none"
                else parse_ranges(registers),
            )
        )
    return rules


_BLANK = Connection(name="", device="", port=0, id="00000000")  # for derived properties


@dataclass(frozen=True)
class Settings:
    listen: str = "lan"
    lan_networks: str = OWN_NETWORK  # with listen "lan": "own" and networks, space separated
    log_level: str = "info"
    source: str = "forms"  # "custom": the user's own ser2net.yaml is used as it is
    history_days: int = 30
    trace_file_mb: int = 5
    trace_keep: int = 10
    debounce_count: int = 3  # this many of one event within debounce_minutes ...
    debounce_minutes: int = 5  # ... are summed up into one
    # notifications in Home Assistant
    notify_grace: int = 30  # seconds a problem must last
    notify_dismiss: bool = True  # remove the notification when the problem is gone
    notify_service: str = ""  # e.g. mobile_app_phone, "" for none
    notify_resolved: bool = False  # also tell the notify service when it is over
    notify_stuck: bool = True
    notify_line_errors: bool = False
    notify_degraded: bool = True  # a device answers slower or worse than usual
    notify_ser2net: bool = True
    notify_language: str = "de"
    no_client_minutes: int = 2
    # names for client addresses ("192.168.1.20 evcc" per line), and a notification when a
    # host connects that was never seen before
    client_names: str = ""
    # names on one connection only ("a1b2c3d4 127.0.0.1 evcc" per line: connection id,
    # address, name), before those of client_names
    connection_client_names: str = ""
    notify_new_clients: bool = True
    # names for EnOcean sender IDs ("FE-E9-12-34 Kitchen switch" per line), for all gateways
    sender_names: str = ""
    onewire_names: str = ""  # "28.A1B2C3D4E5F6 Living room" per line (onewire_bus.py)
    # entities in Home Assistant over MQTT discovery
    mqtt_enabled: bool = True  # only with a broker in Home Assistant
    mqtt_prefix: str = "homeassistant"
    mqtt_base: str = "device_proxy"
    mqtt_interval: int = 10  # seconds between state updates
    mqtt_host: str = ""  # "" = the broker the Supervisor offers
    mqtt_port: int = 1883
    mqtt_user: str = ""
    mqtt_password: str = ""
    mqtt_tls: bool = False
    # EnOcean gateways for the EnOcean Eltako integration (enocean_ha.py)
    enocean_discovery: bool = True
    enocean_status_port: int = 9199  # read-only status, for Home Assistant and the apps only
    # the panel's order of the kinds (filters and groups of the connection list), space
    # separated; kinds left out follow in their usual order
    kind_order: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def access(self) -> str:
        """What the proxies and ser2net get as "listen": with "lan" the networks are in it
        ("lan:10.0.0.0/8 192.168.1.0/24"), so a change of them restarts what depends on it."""
        if self.listen != "lan":
            return self.listen
        return "lan:" + " ".join(str(n) for n in lan_networks(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        if not isinstance(data, dict):
            raise ValidationError({"settings": "is not an object"})
        errors: dict[str, str] = {}
        values: dict[str, Any] = {}
        for f in fields(cls):
            if f.name in data:
                try:
                    values[f.name] = _coerce(f.name, data[f.name], f.type)
                except (TypeError, ValueError):
                    errors[f.name] = "has the wrong type"
        if errors:
            raise ValidationError(errors)
        settings = cls(**values)
        e: dict[str, str] = {}
        if settings.listen not in LISTEN:
            e["listen"] = f"one of {', '.join(LISTEN)}"
        try:
            lan_networks_of(settings.lan_networks)
        except ValueError as err:
            e["lan_networks"] = str(err)
        if settings.log_level not in LOG_LEVELS:
            e["log_level"] = f"one of {', '.join(LOG_LEVELS)}"
        if settings.source not in SOURCES:
            e["source"] = f"one of {', '.join(SOURCES)}"
        if not 1 <= settings.history_days <= 365:
            e["history_days"] = "1 to 365 days"
        if not 1 <= settings.trace_file_mb <= 100:
            e["trace_file_mb"] = "1 to 100 MB"
        if not 0 <= settings.trace_keep <= 20:
            e["trace_keep"] = "0 to 20 files"
        if not 2 <= settings.debounce_count <= 100:
            e["debounce_count"] = "2 to 100"
        if not 1 <= settings.debounce_minutes <= 120:
            e["debounce_minutes"] = "1 to 120 minutes"
        if not 0 <= settings.notify_grace <= 3600:
            e["notify_grace"] = "0 to 3600 seconds"
        if settings.notify_service and not re.fullmatch(r"[a-z0-9_]+", settings.notify_service):
            e["notify_service"] = "a notify service name like mobile_app_phone"
        if settings.notify_language not in LANGUAGES:
            e["notify_language"] = f"one of {', '.join(LANGUAGES)}"
        if not 1 <= settings.no_client_minutes <= 1440:
            e["no_client_minutes"] = "1 to 1440 minutes"
        try:
            parse_names(settings.client_names)
        except ValueError as err:
            e["client_names"] = str(err)
        try:
            parse_connection_names(settings.connection_client_names)
        except ValueError as err:
            e["connection_client_names"] = str(err)
        try:
            parse_sender_names(settings.sender_names)
        except ValueError as err:
            e["sender_names"] = str(err)
        try:
            parse_onewire_names(settings.onewire_names)
        except ValueError as err:
            e["onewire_names"] = str(err)
        for key in ("mqtt_prefix", "mqtt_base"):
            if not re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", getattr(settings, key)):
                e[key] = "an MQTT topic without wildcards"
        if settings.mqtt_host and not re.fullmatch(r"[A-Za-z0-9_.:\[\]-]+", settings.mqtt_host):
            e["mqtt_host"] = "a host name or address"
        if not 1 <= settings.mqtt_port <= 65535:
            e["mqtt_port"] = "1 to 65535"
        if not 2 <= settings.mqtt_interval <= 3600:
            e["mqtt_interval"] = "2 to 3600 seconds"
        if not 1024 <= settings.enocean_status_port <= 65535:
            e["enocean_status_port"] = "1024 to 65535"
        elif settings.enocean_status_port in RESERVED_PORTS:
            e["enocean_status_port"] = f"used by {RESERVED_PORTS[settings.enocean_status_port]}"
        order = settings.kind_order.split()
        if any(k not in KINDS for k in order) or len(set(order)) != len(order):
            e["kind_order"] = f"each of {', '.join(KINDS)} at most once"
        if e:
            raise ValidationError(e)
        return settings


@dataclass(frozen=True)
class AppConfig:
    settings: Settings = field(default_factory=Settings)
    connections: tuple[Connection, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "settings": self.settings.to_dict(),
            "connections": [c.to_dict() for c in self.connections],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        if not isinstance(data, dict):
            raise ValidationError({"config": "is not an object"})
        data = migrate(data)
        errors: dict[str, str] = {}
        try:
            settings = Settings.from_dict(data.get("settings", {}))
        except ValidationError as err:
            settings = Settings()
            errors.update({f"settings.{k}": v for k, v in err.errors.items()})
        connections = []
        items = data.get("connections", [])
        if not isinstance(items, list):
            errors["connections"] = "is not a list"
            items = []
        for index, item in enumerate(items):
            try:
                connections.append(Connection.from_dict(item))
            except ValidationError as err:
                errors.update({f"connections.{index}.{k}": v for k, v in err.errors.items()})
        if errors:
            raise ValidationError(errors)
        config = cls(settings, tuple(connections)).with_known_fallbacks()
        config.validate()
        return config

    @classmethod
    def salvage(cls, data: Any) -> tuple[AppConfig, list[str]]:
        """What of an invalid configuration is still valid (stricter checks of a new version,
        a hand-edited file): settings that fail go back to their default, connections that
        fail are left out. Not everything lost at once, so the HA entities of the others stay.
        Returns the configuration and what was left out, for the log."""
        if not isinstance(data, dict):
            return cls(), ["the whole configuration (not an object)"]
        dropped: list[str] = []
        try:
            data = migrate(data)
        except ValidationError:
            # a newer version's configuration (the app went back a version; the file itself
            # is set aside): what this version knows of it, rather than a start that fails
            dropped.append(f"what schema {data.get('schema')!r} has beyond {SCHEMA}")
        raw = data.get("settings", {})
        raw = dict(raw) if isinstance(raw, dict) else {}
        while True:
            try:
                settings = Settings.from_dict(raw)
                break
            except ValidationError as err:
                bad = [k for k in err.errors if k in raw]
                if not bad:
                    settings = Settings()
                    dropped.append("all settings")
                    break
                for key in bad:
                    dropped.append(f"setting {key} ({err.errors[key]})")
                    del raw[key]
        items = data.get("connections", [])
        candidates: list[Connection] = []
        for index, item in enumerate(items if isinstance(items, list) else []):
            try:
                candidates.append(Connection.from_dict(item))
            except ValidationError as err:
                name = item.get("name") if isinstance(item, dict) else None
                dropped.append(f"connection {name or index + 1} ({_first(err)})")
        kept: list[Connection] = []
        for _ in range(2):  # twice: a fallback or a route may name one that comes later
            waiting = [c for c in candidates if c not in kept]
            for c in waiting:
                try:
                    cls(settings, (*kept, c)).with_known_fallbacks().validate()
                except ValidationError:
                    continue
                kept.append(c)
        order = {id(c): i for i, c in enumerate(candidates)}
        kept.sort(key=lambda c: order[id(c)])
        for c in candidates:
            if c not in kept:
                try:
                    cls(settings, (*kept, c)).with_known_fallbacks().validate()
                    reason = "conflict"
                except ValidationError as err:
                    reason = _first(err)
                dropped.append(f"connection {c.name} ({reason})")
        config = cls(settings, tuple(kept)).with_known_fallbacks()
        try:
            config.validate()
        except ValidationError:  # in another order the kept ones may clash after all
            return cls(settings), [*dropped, "all connections"]
        return config, dropped

    def validate(self) -> None:
        e: dict[str, str] = {}
        seen: dict[str, dict[Any, str]] = {
            "port": {},
            "device": {},
            "name": {},
            "id": {},
            "host": {},
        }
        status_port = self.settings.enocean_status_port
        enocean = any(c.kind == "enocean" for c in self.connections)
        usb_bus = ""  # the 1-Wire connection on the USB adapter
        for index, c in enumerate(self.connections):
            if enocean and c.port == status_port:
                e[f"connections.{index}.port"] = "used by the status for the EnOcean integration"
            checks: list[tuple[str, Any]] = [("port", c.port), ("id", c.id)]
            if c.http_port:
                checks.append(("http_port", c.http_port))
            if c.uses_device:
                checks.append(("device", c.device))
            if c.remote:
                # two proxies for one device would take its connections from each other
                checks.append(("host", (c.host.lower(), c.host_port)))
            if c.onewire_usb and c.enabled:
                # the app's owserver opens the USB adapter; a second one running would fight
                # it (a switched off one may stay, as a spare)
                if usb_bus:
                    e[f"connections.{index}.link"] = f"the USB adapter is used by {usb_bus}"
                usb_bus = usb_bus or c.name
            for key, value in checks:
                group = "port" if key == "http_port" else key  # one port, one program
                if value in seen[group]:
                    e[f"connections.{index}.{key}"] = f"also used by {seen[group][value]}"
                seen[group].setdefault(value, c.name)
            folded = c.name.strip().casefold()
            if folded in seen["name"]:
                e[f"connections.{index}.name"] = "another connection has this name"
            seen["name"].setdefault(folded, c.name)
        self._validate_fallbacks(e)
        self._validate_routes(e)
        if e:
            raise ValidationError(e)

    def _validate_routes(self, e: dict[str, str]) -> None:
        """Units routed to other Modbus connections of the app, one step only (no chains)."""
        for index, c in enumerate(self.connections):
            if c.kind != "modbus" or not c.unit_routes:
                continue
            try:
                routes = parse_routes(c.unit_routes)
            except ValueError:
                continue  # said by the connection's own check
            for target, _ in routes.values():
                other = self.connection(target)
                key = f"connections.{index}.unit_routes"
                if other is None or other.kind != "modbus":
                    e[key] = f"{target} is not a Modbus connection of this app"
                elif other.is_test or c.is_test:
                    e[key] = "units cannot be routed to or from a test connection"
                elif other.unit_routes:
                    e[key] = f"{other.name} routes units of its own"

    def _validate_fallbacks(self, e: dict[str, str]) -> None:
        """A fallback gateway is another EnOcean connection with the same protocol, serves
        one gateway only, and has no fallback of its own (no chains, no rings)."""
        taken: dict[str, str] = {}  # fallback id → the name of the gateway it serves
        for index, c in enumerate(self.connections):
            if not c.fallback or c.kind != "enocean":
                continue
            key = f"connections.{index}.fallback"
            other = self.connection(c.fallback)
            if other is None or other.kind != "enocean":
                e[key] = "not an EnOcean connection of this app"
            elif other.esp_protocol != c.esp_protocol:
                e[key] = f"{other.name} speaks {other.esp_protocol.upper()}, not this protocol"
            elif other.fallback:
                e[key] = f"{other.name} has a fallback of its own"
            elif c.fallback in taken:
                e[key] = f"{other.name} is the fallback of {taken[c.fallback]} already"
            elif self.fallback_of(c.id) is not None:
                e[key] = "this gateway is itself the fallback of another one"
            taken.setdefault(c.fallback, c.name)

    def with_known_fallbacks(self) -> AppConfig:
        """Without fallbacks that name a connection which is not there (a backup or an import
        without it): that gateway goes on without one."""
        ids = {c.id for c in self.connections}
        gone = [c for c in self.connections if c.fallback and c.fallback not in ids]
        for c in gone:
            _LOGGER.warning("%s: fallback %s is not there, goes on without", c.name, c.fallback)
        if not gone:
            return self
        return replace(
            self,
            connections=tuple(
                replace(c, fallback="") if c in gone else c for c in self.connections
            ),
        )

    def fallback_of(self, connection_id: str) -> Connection | None:
        """The EnOcean gateway this connection is the fallback of, or None."""
        return next(
            (
                c
                for c in self.connections
                if c.kind == "enocean" and c.fallback == connection_id and c.id != connection_id
            ),
            None,
        )

    @property
    def serial(self) -> tuple[Connection, ...]:
        """The connections ser2net shares."""
        return tuple(c for c in self.connections if c.kind == "serial")

    @property
    def proxied(self) -> tuple[Connection, ...]:
        """The connections of the app's own proxies (Modbus, EnOcean)."""
        return tuple(c for c in self.connections if c.kind != "serial")

    @property
    def reported(self) -> tuple[Connection, ...]:
        """The proxies' connections that may be told about outside the app: not the tests."""
        return tuple(c for c in self.proxied if not c.is_test)

    @property
    def modbus(self) -> tuple[Connection, ...]:
        """The connections of the app's Modbus proxy."""
        return tuple(c for c in self.connections if c.kind == "modbus")

    def connection(self, connection_id: str) -> Connection | None:
        return next((c for c in self.connections if c.id == connection_id), None)

    def with_connection(self, connection: Connection) -> AppConfig:
        """This config with the connection added, or replaced when its id exists."""
        items = [c for c in self.connections if c.id != connection.id]
        index = next((i for i, c in enumerate(self.connections) if c.id == connection.id), None)
        items.insert(len(items) if index is None else index, connection)
        return replace(self, connections=tuple(items))

    def without_connection(self, connection_id: str) -> AppConfig:
        """This config without the connection; a gateway it was the fallback of loses it."""
        return replace(
            self,
            connections=tuple(
                replace(c, fallback="") if c.fallback == connection_id else c
                for c in self.connections
                if c.id != connection_id
            ),
        )


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    schema = data.get("schema", SCHEMA)
    if not isinstance(schema, int) or schema > SCHEMA:
        raise ValidationError({"schema": f"version {schema} is newer than this app knows"})
    # no older versions yet; lift them here one step at a time when SCHEMA grows
    settings = data.get("settings")
    if isinstance(settings, dict) and "lan_networks" not in settings:
        # before the list existed "lan" meant every private network, IPv6 too: keep that
        # (this host and the apps are always in)
        private = [n for n in PRIVATE_NETWORKS if n not in APPS_NETWORKS]
        data = {**data, "settings": {**settings, "lan_networks": " ".join(private)}}
    connections = data.get("connections")
    if isinstance(connections, list):
        data = {**data, "connections": [_old_write_access(_without_unsafe(c)) for c in connections]}
    return data


def _old_write_access(item: Any) -> Any:
    """A Modbus connection saved before it had a write access: every client could write,
    and so it stays (a new one without the field only lets Home Assistant and the apps)."""
    if isinstance(item, dict) and item.get("kind") == "modbus" and "write_access" not in item:
        return {**item, "write_access": "all"}
    return item


def _without_unsafe(item: Any) -> Any:
    """A saved connection without the ser2net options that are no longer allowed (before
    this check every option name passed), so the configuration still loads."""
    if not isinstance(item, dict):
        return item
    extra = item.get("extra")
    if isinstance(extra, list):
        kept = [
            pair
            for pair in extra
            if not (
                isinstance(pair, list | tuple)
                and len(pair) == 2
                and (
                    str(pair[0]) not in EXTRA_OPTIONS | MANAGED_OPTIONS
                    or FILE_REFERENCE.search(str(pair[1]))
                )
            )
        ]
        if len(kept) != len(extra):
            _LOGGER.warning("%s: ser2net options left out: %s", item.get("name"), extra)
            item = {**item, "extra": kept}
    for name in ("banner", "openstr", "closestr"):
        if FILE_REFERENCE.search(str(item.get(name) or "")):
            _LOGGER.warning("%s: %s left out, it read a file", item.get("name"), name)
            item = {**item, name: ""}
    return item


def lan_networks_of(text: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network | str]:
    """The entries of Settings.lan_networks: "own" stays a string, the rest are networks."""
    items: list[ipaddress.IPv4Network | ipaddress.IPv6Network | str] = []
    for item in re.split(r"[,;\s]+", text.strip()):
        if item == OWN_NETWORK:
            items.append(OWN_NETWORK)
        elif item:
            for network in parse_networks(item):
                if network.prefixlen == 0:
                    raise ValueError(
                        f"{item} would let everyone in; choose “Anyone” under “Who may connect”"
                    )
                items.append(network)
    return items


def lan_networks(settings: Settings) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """The networks besides this host and the apps that may connect with listen "lan"; the
    host's own network is the private networks when the Supervisor did not tell it."""
    result: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in lan_networks_of(settings.lan_networks):
        if item == OWN_NETWORK:
            own = [HOST_NETWORK] if HOST_NETWORK else list(PRIVATE_NETWORKS[1:4])
            found = [ipaddress.ip_network(n, strict=False) for n in own]
        else:
            found = [item] if not isinstance(item, str) else []
        result += [n for n in found if n not in result]
    return result


def listen_networks(listen: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """The networks a listen value ("apps", "lan", "lan:<networks>") lets in; "lan" alone is
    every private network. Home Assistant and the apps are always in."""
    apps = [ipaddress.ip_network(n) for n in APPS_NETWORKS]
    if listen == "apps":
        return apps
    listed = (
        parse_networks(listen[4:])
        if listen.startswith("lan:") and listen[4:].strip()
        else [ipaddress.ip_network(n) for n in PRIVATE_NETWORKS]
        if listen == "lan"
        else []
    )
    return apps + [n for n in listed if n not in apps]


def client_allowed(remaddr: str, listen: str, address: str) -> bool:
    """May a client from this address connect (remaddr, else the global listen setting)?"""
    if remaddr:
        networks = parse_networks(remaddr)
    elif listen == "apps" or listen.startswith("lan"):
        networks = listen_networks(listen)
    else:
        return True
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in n for n in networks if n.version == ip.version)


def from_this_host(peer: Any, sock: Any) -> bool:
    """A connection whose client has the address it connected to, or another address of this
    host, comes from this host. Home Assistant and the apps in the host network reach the app by
    its host name (the discovery's "host"), which is the host's LAN address or its address in the
    Supervisor network (IPv4 or IPv6), so they come from there and not from 127.0.0.1."""
    if not (peer and sock):
        return False
    return str(peer[0]) == str(sock[0]) or own_address(str(peer[0]))


def own_address(host: str) -> bool:
    """Is this an address of this host? Only those can be bound to (the app runs in the host
    network, so that is the host's)."""
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        host, ip = str(ip.ipv4_mapped), ip.ipv4_mapped
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.bind((host, 0))
    except OSError:
        return False
    return True


def peer_allowed(remaddr: str, listen: str, peer: Any, sock: Any) -> bool:
    """client_allowed for a connection (peername, sockname): one from this host also counts as
    127.0.0.1, so "Home Assistant only" lets in Home Assistant under the host name too."""
    host = str(peer[0]) if peer else "?"
    if client_allowed(remaddr, listen, host):
        return True
    return from_this_host(peer, sock) and client_allowed(remaddr, listen, "127.0.0.1")


def parse_unit_map(text: str) -> dict[int, int]:
    """ "1=3, 2=5" → {1: 3, 2: 5}: the unit a client asks for → the device's unit."""
    result: dict[int, int] = {}
    for item in re.split(r"[,;\s]+", text.strip()):
        if not item:
            continue
        match = re.fullmatch(r"(\d{1,3})(?:=|->|→)(\d{1,3})", item)
        if not match or not all(0 <= int(n) <= 255 for n in match.groups()):
            raise ValueError(f"{item!r} is not unit=unit (0 to 255)")
        client, device = int(match.group(1)), int(match.group(2))
        if client in result:
            raise ValueError(f"unit {client} twice")
        result[client] = device
    return result


def parse_routes(text: str) -> dict[int, tuple[str, int]]:
    """ "2=0000beef:1 3=0000cafe" → {2: ("0000beef", 1), 3: ("0000cafe", 3)}: the unit a
    client asks for → another connection and the unit there (the same when left out)."""
    result: dict[int, tuple[str, int]] = {}
    for item in re.split(r"[,;\s]+", text.strip()):
        if not item:
            continue
        match = re.fullmatch(r"(\d{1,3})=([0-9a-f]{8})(?::(\d{1,3}))?", item)
        if not match:
            raise ValueError(f"{item!r} is not unit=connection or unit=connection:unit")
        unit = int(match.group(1))
        target_unit = int(match.group(3) or unit)
        if not (1 <= unit <= 247 and 1 <= target_unit <= 247):
            raise ValueError(f"{item!r}: units 1 to 247")
        if unit in result:
            raise ValueError(f"unit {unit} twice")
        result[unit] = (match.group(2), target_unit)
    return result


def parse_networks(text: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Addresses or networks separated by commas, semicolons or spaces."""
    networks = []
    for item in re.split(r"[,;\s]+", text.strip()):
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            raise ValueError(f"{item!r} is not an address or network") from None
    if not networks:
        raise ValueError("no address or network given")
    return networks


def _coerce(name: str, value: Any, kind: Any) -> Any:
    kind = str(kind)
    if kind == "bool":
        if not isinstance(value, bool):
            raise TypeError(name)
        return value
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int | str):
            raise TypeError(name)
        return int(value)
    if kind == "str":
        if not isinstance(value, str):
            raise TypeError(name)
        return value
    if name == "extra":
        pairs = []
        for item in value:
            key, text = item
            if not isinstance(key, str) or not isinstance(text, str):
                raise TypeError(name)
            pairs.append((key, text))
        return tuple(pairs)
    raise TypeError(name)
