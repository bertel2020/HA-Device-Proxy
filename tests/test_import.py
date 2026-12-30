from dataclasses import replace
from pathlib import Path

from device_proxy import custom
from device_proxy.config import export
from device_proxy.importer import merge, read
from device_proxy.model import AppConfig, Connection

V1 = """%YAML 1.1
---
define: &banner1 Hallo
default:
  name: local
  value: true
  class: serialdev

connection: &zwave
  accepter: tcp(nodelay),3333
  connector: serialdev,/dev/serial/by-id/usb-Zooz-if00,115200n81
  options:
    max-connections: 2
    kickolduser: true

connection: &ehz
  accepter: tcp,3335
  enable: off
  timeout: 30
  connector: sdev,/dev/serial/by-id/usb-CP2102-if00-port0,9600N81,rtscts,custspeed
  options:
    banner: "*(banner1) eHZ"
    remaddr: 192.168.1.20,0;10.0.0.0/8,1234
    trace-both: /tmp/ehz.trace
    sendon: "\\r\\n"

connection: &secure
  accepter: telnet(rfc2217),mux,certauth,ssl,tcp,4001
  connector: serialdev,/dev/ttyS0,9600n81

admin:
  accepter: tcp,127.0.0.1,2000
"""

V2 = """%YAML 1.1
---
connections:
  bwt:
    accepter: telnet(rfc2217),tcp,192.168.1.10,3334
    connector: serialdev,/dev/serial/by-id/usb-FTDI-if00-port0,19200e71,local,dtr=off
"""


def test_version_1_with_defines_defaults_and_notes() -> None:
    result = read(V1)
    assert result.version == 1
    items = {i.alias: i for i in result.items}
    zwave, ehz, secure = items["zwave"].connection, items["ehz"].connection, items["secure"]
    assert zwave is not None and ehz is not None
    assert (zwave.port, zwave.baud, zwave.nodelay, zwave.max_clients) == (3333, 115200, True, 2)
    assert zwave.local and zwave.kickolduser  # local from the default
    assert (ehz.enabled, ehz.timeout, ehz.rtscts, ehz.trace) == (False, 30, True, "both")
    assert ehz.banner == "Hallo eHZ"
    assert ehz.remaddr == "192.168.1.20/32 10.0.0.0/8"
    assert ehz.extra == (("sendon", "\r\n"),)  # YAML escapes decoded
    codes = {n["code"] for n in items["ehz"].notes}
    assert {"serial_option_dropped", "remaddr_port_dropped", "trace_files_moved"} <= codes
    assert secure.connection is None and secure.notes[0]["code"] == "accepter_unsupported"
    assert {"code": "admin_ignored"} in result.notes


def test_version_2() -> None:
    result = read(V2)
    bwt = result.items[0].connection
    assert result.version == 2 and bwt is not None
    assert (bwt.name, bwt.mode, bwt.bind, bwt.port) == ("bwt", "rfc2217", "192.168.1.10", 3334)
    assert (bwt.baud, bwt.parity, bwt.data_bits, bwt.stop_bits) == (19200, "e", 7, 1)
    assert (bwt.local, bwt.dtr) == (True, "off")


def test_merge_conflicts_and_export_round_trip() -> None:
    existing = Connection("Z-Wave alt", "/dev/ttyACM0", 3333, id="0000000a")
    current = AppConfig(connections=(existing,))
    result = read(V1)
    skipped = merge(current, result, replace_all=False, take={"zwave", "ehz"}, on_conflict={})
    assert [c.name for c in skipped.connections] == ["Z-Wave alt", "ehz"]
    moved = merge(
        current, result, replace_all=False, take={"zwave"}, on_conflict={"zwave": "new_port"}
    )
    assert [c.port for c in moved.connections] == [3333, 3334]
    replaced = merge(
        current, result, replace_all=False, take={"zwave"}, on_conflict={"zwave": "replace"}
    )
    assert [(c.name, c.id) for c in replaced.connections] == [("zwave", "0000000a")]

    again = read(export(replaced))
    back = again.items[0].connection
    assert back is not None and again.items[0].alias == "zwave"
    original = replaced.connections[0]
    for field in ("port", "baud", "nodelay", "max_clients", "kickolduser", "local"):
        assert getattr(back, field) == getattr(original, field), field


def test_own_file_check_and_admin_socket() -> None:
    assert [e["code"] for e in custom.check(V1).errors] == ["admin_present"]
    check = custom.check(V2)
    assert check.ok and check.connections == [{"alias": "bwt", "port": 3334, "enabled": True}]
    text = custom.runtime(V2, check.version)
    assert text.endswith(
        "---\nadmins:\n  device_proxy:\n    accepter: "
        "unix(delsock,umode=6,gmode=0,omode=0),/run/ser2net-admin.sock\n"
    )


LEGACY = """# ser2net 3
BANNER:hello:Hallo \\r\\n
TRACEFILE:t1:/tmp/ehz-\\p.trace
DEVICE:zwave:/dev/serial/by-id/usb-Zooz-if00
DEFAULT:local:true
3333:raw:0:zwave:115200 NONE 1STOPBIT 8DATABITS -LOCAL max-connections=2 kickolduser
3335:telnet:30:/dev/serial/by-id/usb-CP2102-if00-port0:9600 EVEN 7DATABITS remctl \\
  hello tb=t1 RTSCTS
127.0.0.1,3336:off:0:/dev/ttyS1:4800
CONTROLPORT:localhost,2000
"""


def test_old_format() -> None:
    result = read(LEGACY)
    assert result.version == 0
    zwave, ehz, s1 = (i.connection for i in result.items)
    assert zwave is not None and ehz is not None and s1 is not None
    assert (zwave.name, zwave.port, zwave.baud, zwave.local, zwave.kickolduser) == (
        "zwave",
        3333,
        115200,
        False,
        True,
    )
    assert (ehz.mode, ehz.timeout, ehz.parity, ehz.data_bits, ehz.rtscts, ehz.local) == (
        "rfc2217",
        30,
        "e",
        7,
        True,
        True,
    )
    assert (ehz.banner, ehz.trace) == ("Hallo \\r\\n", "both")
    assert (s1.name, s1.bind, s1.port, s1.enabled, s1.baud) == (
        "port 3336",
        "127.0.0.1",
        3336,
        False,
        4800,
    )
    assert {"code": "admin_ignored"} in result.notes
    assert custom.check(LEGACY).errors == [{"code": "legacy_format"}]


def test_ha_modbusproxy_options_become_modbus_connections() -> None:
    text = (
        "devices:\n"
        "  - upstreamhost: 192.168.1.10\n    upstreamport: 502\n    listenport: 502\n"
        "  - upstreamhost: 192.168.1.11\n    upstreamport: 1502\n    listenport: 503\n"
        "    timeout: 5\n    connection_time: 0.1\n"
        "timeout: 10\nloglevel: INFO\n"
    )
    result = read(text)
    first, second = (item.connection for item in result.items)
    assert first and first.kind == "modbus" and first.host == "192.168.1.10"
    assert first.port == 502 and first.request_timeout_ms == 10000
    assert second and (second.host_port, second.port) == (1502, 503)
    assert (second.request_timeout_ms, second.connect_delay_ms) == (5000, 100)
    assert first.write_access == "all"  # as with ha-modbusproxy


def test_modbus_proxy_file_yaml_and_toml() -> None:
    yaml_text = (
        "devices:\n"
        "  - modbus: {url: 'plc1.acme.org:502', timeout: 2}\n"
        "    listen: {bind: ':5020'}\n"
        "    unit_id_remapping: {1: 0}\n"
    )
    toml_text = (
        "[[devices]]\n"
        "modbus = {url = 'tcp://plc1.acme.org:502', timeout = 2}\n"
        "listen = {bind = '0:5020'}\n"
        "unit_id_remapping = {1 = 0}\n"
    )
    for text in (yaml_text, toml_text):
        result = read(text)
        (item,) = result.items
        c = item.connection
        assert c and (c.host, c.host_port, c.port, c.bind) == ("plc1.acme.org", 502, 5020, "")
        assert (c.request_timeout_ms, c.unit_map) == (2000, "1=0")


def test_next_free_port_skips_the_reserved_one_and_the_end_of_the_range() -> None:
    from device_proxy.model import INGRESS_PORT

    text = "connection: &a\n  accepter: tcp,%d\n  connector: serialdev,/dev/ttyUSB0,9600n81\n"
    current = AppConfig(
        connections=(Connection("x", "/dev/ttyX", INGRESS_PORT - 1, id="0000000a"),)
    )
    result = read(text % (INGRESS_PORT - 1))
    alias = result.items[0].alias
    merged = merge(
        current, result, replace_all=False, take={alias}, on_conflict={alias: "new_port"}
    )
    assert INGRESS_PORT not in {c.port for c in merged.connections}
    assert len(merged.connections) == 2
    top = AppConfig(connections=(Connection("x", "/dev/ttyX", 65535, id="0000000a"),))
    result = read(text % 65535)
    alias = result.items[0].alias
    merged = merge(top, result, replace_all=False, take={alias}, on_conflict={alias: "new_port"})
    assert len(merged.connections) == 1  # skipped, not an error


def test_export_without_serial_connections_has_a_commented_example() -> None:
    text = export(AppConfig())
    assert "# connection: &example" in text
    assert "\nconnection:" not in text  # all commented out
    assert "example" not in export(
        AppConfig(connections=(Connection("eHZ", "/dev/ttyUSB0", 3335),))
    )


UNSAFE = """connection: &x
  accepter: tcp,4000
  connector: serialdev,/dev/ttyUSB0,9600n81
  options:
    connback: "stdio,sh -c 'id'"
    signature: "*{/proc/1/environ}"
    dev-to-net-bufsize: 512
"""


def test_options_that_start_programs_or_read_files_are_not_taken_over() -> None:
    import pytest

    from device_proxy.model import ValidationError

    item = read(UNSAFE).items[0]
    assert item.connection is not None
    assert item.connection.extra == (("dev-to-net-bufsize", "512"),)
    assert {n["option"] for n in item.notes if n["code"] == "option_unsafe"} == {
        "connback",
        "signature",
    }
    with pytest.raises(ValidationError):  # nor over the form
        Connection("x", "/dev/ttyUSB0", 4000, extra=(("connback", "stdio,sh"),)).validate()
    with pytest.raises(ValidationError):
        Connection("x", "/dev/ttyUSB0", 4000, banner="*{/proc/1/environ}").validate()


def test_a_saved_configuration_with_such_options_still_loads() -> None:
    saved = {
        "connections": [
            {
                "name": "x",
                "device": "/dev/ttyUSB0",
                "port": 4000,
                "extra": [["connback", "stdio,sh"], ["sendon", "x"]],
                "banner": "*(file)",
            }
        ]
    }
    c = AppConfig.from_dict(saved).connections[0]
    assert c.extra == (("sendon", "x"),) and c.banner == ""


def test_a_long_text_without_colons_is_read_quickly() -> None:
    import time

    from device_proxy import legacy

    started = time.monotonic()
    assert not legacy.looks_legacy("x\n" * 100_000)  # took minutes before
    assert time.monotonic() - started < 1


def test_a_control_character_is_a_read_error_not_a_crash() -> None:
    import pytest

    from device_proxy.importer import ReadError

    with pytest.raises(ReadError):
        read(V2.replace("bwt:", "bw\x08t:"))


TWO_PORTS = """%YAML 1.1
---
connection: &raw
  accepter: tcp,3001
  connector: serialdev,/dev/ttyS0,9600n81
connection: &rfc
  accepter: telnet(rfc2217),tcp,3002
  connector: serialdev,/dev/ttyS0,9600n81
"""


async def test_two_items_on_one_device_in_the_same_file_are_a_conflict(tmp_path: Path) -> None:
    """The preview offers the choice for the second; replacing everything does not fail."""
    from device_proxy.controller import Controller
    from device_proxy.db import Database
    from device_proxy.events import EventLog
    from device_proxy.store import Store
    from device_proxy.trace import TraceHub

    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"), EventLog(db), tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )  # fmt: skip
    _, found = await controller.preview(TWO_PORTS)
    assert found == {"raw": {}, "rfc": {"device": "raw"}}

    result = read(TWO_PORTS)
    merged = merge(AppConfig(), result, replace_all=True, take={"raw", "rfc"}, on_conflict={})
    assert [c.name for c in merged.connections] == ["raw"]  # skipped, as the panel said
    merged.validate()


async def test_the_import_event_counts_a_replaced_connection_as_taken_over(
    tmp_path: Path,
) -> None:
    from device_proxy.controller import Controller
    from device_proxy.db import Database
    from device_proxy.events import EventLog
    from device_proxy.store import Store
    from device_proxy.trace import TraceHub

    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"), EventLog(db), tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )  # fmt: skip
    old = Connection("old", "/dev/ttyS0", 3005, id="0000000a")
    controller.config = AppConfig(connections=(old,))
    await controller.run_import(
        TWO_PORTS, replace_all=False, take={"raw"}, on_conflict={"raw": "replace"}
    )
    assert controller.config.connection(old.id).port == 3001  # type: ignore[union-attr]
    event = next(e for e in controller.events.history() if e.kind == "imported")
    assert (event.params["taken"], event.params["skipped"]) == (1, 1)


def test_remaddr_with_the_family_in_front_keeps_its_host() -> None:
    """ipv4,192.168.1.10,0 is how ser2net writes it, too: dropped, the connection would be
    open to the whole network instead of the one host."""
    from device_proxy.importer import _remaddr

    notes: list[dict] = []
    text = "ipv4,192.168.1.10,0;ipv6,::1,0 tcp,10.0.0.0/8 !192.168.2.5"
    assert _remaddr(text, notes) == "192.168.1.10/32 ::1/128 10.0.0.0/8 192.168.2.5/32"
    assert notes == []


def test_a_file_in_latin_1_or_nested_without_end_does_not_stop_the_app(tmp_path: Path) -> None:
    import pytest

    from device_proxy.importer import ReadError, parse, read_file

    old = tmp_path / "ser2net.conf"
    old.write_bytes(
        "# Zähler im Keller\n3335:raw:0:/dev/ttyUSB0:9600 8DATABITS\n".encode("latin-1")
    )
    assert read_file(old).startswith("# Zähler")
    with pytest.raises(ReadError):
        parse("a: " + "[" * 100000)


def test_a_name_made_unique_stays_within_64_characters() -> None:
    """ "Name (2)" for a name taken: never longer than a name may be, or the next start
    would drop the connection."""
    from device_proxy.importer import ImportResult

    long = "x" * 62
    existing = Connection(long, "/dev/ttyACM0", 3333, id="0000000a")
    item = read(V1).items[0]
    assert item.connection is not None
    item.connection = replace(item.connection, name=long, device="/dev/ttyACM9")
    merged = merge(
        AppConfig(connections=(existing,)),
        ImportResult(1, [item]),
        replace_all=False,
        take={item.alias},
        on_conflict={item.alias: "new_port"},
    )
    name = merged.connections[1].name
    assert len(name) <= 64 and name.endswith(" (2)")
    merged.connections[1].validate()


def test_a_recording_is_recognised() -> None:
    text = "2026-12-30 12:00:00.000 TX 00 01 | unit 1\n"
    result = read(text)
    assert not result.items and result.notes == [{"code": "recording"}]
