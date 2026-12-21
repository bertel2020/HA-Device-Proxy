"""Incidents: the events of a connection start a capture, and its settings."""

import time
from dataclasses import replace
from pathlib import Path

import pytest

from device_proxy import enocean, modbus, onewire
from device_proxy.admin import Client, PortStatus
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.model import AppConfig, Connection, ValidationError
from device_proxy.store import Store
from device_proxy.trace import Chunk, TraceHub


def _controller(tmp_path: Path, *connections: Connection) -> Controller:
    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"),
        EventLog(db),
        tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )
    controller.config = AppConfig(connections=connections)
    controller.events.listeners.append(controller._incident_event)  # as run() does
    return controller


def _serial(name: str = "pump", **kwargs: object) -> Connection:
    return Connection(name, "/dev/ttyUSB0", 3333, **kwargs)  # type: ignore[arg-type]


def _feed(controller: Controller, c: Connection, data: bytes) -> None:
    controller.trace.feed(c.alias, Chunk(time.time(), "rx", data))


def _files(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "t").glob("*-incident-*.log"))


def _end_of_post_run(controller: Controller, c: Connection) -> None:
    later = time.time() + 1000
    controller.incidents[c.id].clock = lambda: later


async def test_an_event_of_the_connection_saves_the_frames_around_it(tmp_path: Path) -> None:
    c = _serial(incident=True)
    controller = _controller(tmp_path, c)
    _feed(controller, c, b"\x01")
    await controller._trace_tick()
    controller.events.emit("warning", "device_missing", connection=c.id, name=c.name, device="x")
    _feed(controller, c, b"\x02")
    await controller._trace_tick()
    assert _files(tmp_path) == []  # still reading on
    _end_of_post_run(controller, c)
    await controller._trace_tick()
    [name] = _files(tmp_path)
    text = (tmp_path / "t" / name).read_text()
    assert name.startswith("pump-incident-")
    assert "# trigger: device_missing" in text and "RX 01" in text and "RX 02" in text
    assert " EVENT " in text


async def test_only_chosen_triggers_and_only_where_switched_on(tmp_path: Path) -> None:
    on = _serial(incident=True, incident_triggers="line_errors")
    off = replace(_serial("meter"), port=3334)
    controller = _controller(tmp_path, on, off)
    await controller._trace_tick()
    assert list(controller.incidents) == [on.id]
    controller.events.emit("warning", "device_missing", connection=on.id, name=on.name, device="x")
    assert not controller.incidents[on.id].capturing
    controller.events.emit("warning", "line_errors", connection=off.id, name=off.name)
    assert not controller.incidents[on.id].capturing
    controller.events.emit("warning", "line_errors", connection=on.id, name=on.name)
    assert controller.incidents[on.id].capturing


async def test_ser2net_ending_concerns_the_serial_connections(tmp_path: Path) -> None:
    serial = _serial(incident=True)
    bus = Connection("inverter", "", 5020, kind="modbus", host="10.0.0.2", incident=True)
    controller = _controller(tmp_path, serial, bus)
    await controller._trace_tick()
    controller.events.emit("warning", "ser2net_restart", code=1, delay=1.0)
    assert controller.incidents[serial.id].capturing
    assert not controller.incidents[bus.id].capturing


async def test_switching_off_saves_what_was_running(tmp_path: Path) -> None:
    c = _serial(incident=True)
    controller = _controller(tmp_path, c)
    _feed(controller, c, b"\x07")
    await controller._trace_tick()
    controller.events.emit("warning", "line_errors", connection=c.id, name=c.name)
    controller.config = AppConfig(connections=(replace(c, incident=False),))
    await controller._trace_tick()
    assert controller.incidents == {} and len(_files(tmp_path)) == 1


def test_the_settings_are_checked() -> None:
    _serial(incident=True, incident_triggers="line_errors, client_disconnected").validate()
    for field, value in (
        ("incident_pre_s", 0),
        ("incident_post_s", 61),
        ("incident_triggers", "line_errors,coffee"),
    ):
        with pytest.raises(ValidationError) as err:
            _serial(**{field: value}).validate()
        assert field in err.value.errors


@pytest.mark.parametrize(
    ("module", "kind"), [(modbus, "modbus"), (enocean, "enocean"), (onewire, "onewire")]
)
def test_changing_them_restarts_no_proxy(module: object, kind: str) -> None:
    before = Connection("a", "", 5020, kind=kind, host="10.0.0.2")
    after = replace(before, incident=True, incident_pre_s=5, incident_triggers="line_errors")
    key = module.restart_key  # type: ignore[attr-defined]
    assert key(before, "all") == key(after, "all")


async def test_a_failed_modbus_attempt_is_a_trigger(tmp_path: Path) -> None:
    c = Connection("inverter", "", 5020, kind="modbus", host="10.0.0.2", incident=True)
    controller = _controller(tmp_path, c)
    await controller._trace_tick()
    controller._incident_fault(c.id, "modbus_timeout", "unit 1: no answer")
    assert controller.incidents[c.id].capturing
    _end_of_post_run(controller, c)
    await controller._trace_tick()
    [name] = _files(tmp_path)
    text = (tmp_path / "t" / name).read_text()
    assert "# trigger: modbus_timeout" in text and "EVENT unit 1: no answer" in text


async def test_silence_saves_what_was_heard_last_once(tmp_path: Path) -> None:
    c = _serial(incident=True, silence_minutes=5)
    controller = _controller(tmp_path, c)
    old = time.time() - 900
    controller.trace.feed(c.alias, Chunk(old, "rx", b"\x42"))  # long before the lead
    await controller._trace_tick()
    assert not controller.incidents[c.id].capturing  # the device is not open
    controller.status[c.alias] = PortStatus(c.alias, True, c.device, clients=[Client("10.0.0.3:1")])
    controller._since[(c.id, "open")] = old  # open since then
    await controller._trace_tick()
    assert controller.incidents[c.id].capturing
    _end_of_post_run(controller, c)
    await controller._trace_tick()
    [name] = _files(tmp_path)
    assert "RX 42" in (tmp_path / "t" / name).read_text()
    controller.incidents[c.id].lockout = 0
    await controller._trace_tick()
    assert not controller.incidents[c.id].capturing  # the same silence: not again


async def test_a_capture_is_saved_when_its_connection_is_deleted(tmp_path: Path) -> None:
    c = _serial(incident=True)
    controller = _controller(tmp_path, c)
    _feed(controller, c, b"\x01")
    await controller._trace_tick()
    controller.events.emit("warning", "line_errors", connection=c.id, name=c.name)
    controller.config = AppConfig()
    await controller._trace_tick()
    [name] = _files(tmp_path)
    assert name.startswith("pump-incident-") and not controller.incidents
