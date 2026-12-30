import asyncio
import json
from pathlib import Path

import pytest
from controller_parts import patch

from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.store import Store
from device_proxy.trace import IncidentBuffer, TraceHub, write_incident
from device_proxy.web import WebServer


async def request(port: int, method: str, path: str, body: object = None) -> tuple[int, object]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    data = b"" if body is None else json.dumps(body).encode()
    writer.write(
        f"{method} /{path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(data)}\r\n\r\n".encode()
        + data
    )
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    status = int(head.split(b" ")[1])
    length = int(
        next(
            line for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")
        ).split(b":")[1]
    )
    payload = await reader.readexactly(length)
    writer.close()
    return status, json.loads(payload) if payload.startswith((b"{", b"[")) else payload


async def test_api_creates_checks_and_lists(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]

    status, created = await request(
        port,
        "POST",
        "api/connections",
        {"connection": {"name": "eHZ", "device": "/dev/null", "port": 3335}},
    )
    assert status == 200 and isinstance(created, dict) and created["rebuilt"] == ["eHZ"]
    status, refused = await request(
        port,
        "POST",
        "api/connections",
        {"connection": {"name": "x", "device": "/dev/null", "port": 0}},
    )
    assert status == 400 and isinstance(refused, dict) and set(refused["errors"]) == {"port"}
    status, state = await request(port, "GET", "api/state")
    assert status == 200 and isinstance(state, dict)
    assert [c["name"] for c in state["connections"]] == ["eHZ"]
    status, page = await request(port, "GET", "")
    assert status == 200 and b"<device-proxy>" in page  # type: ignore[operator]
    assert (await request(port, "GET", "api/nothing"))[0] == 404
    status, running = await request(port, "GET", "api/runtime")
    assert status == 200 and isinstance(running, dict) and running["connections"] == 1
    assert "tcp," in running["text"] and "admin:" in running["text"]
    other = await asyncio.start_server(lambda r, w: None, "0.0.0.0", 0)  # another program
    taken = other.sockets[0].getsockname()[1]
    status, preview = await request(
        port,
        "POST",
        "api/preview",
        {
            "connection": {
                "name": "x",
                "kind": "modbus",
                "device": "",
                "host": "1.2.3.4",
                "port": taken,
            }
        },
    )
    assert isinstance(preview, dict) and preview["warnings"] == {
        "port": "in use by another program"
    }
    other.close()
    await web.stop()


async def test_backup_and_restore(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    await request(
        port,
        "POST",
        "api/connections",
        {"connection": {"name": "eHZ", "device": "/dev/null", "port": 3335}},
    )
    status, backup = await request(port, "GET", "api/backup")
    assert status == 200 and isinstance(backup, dict)
    text = json.dumps(backup)
    await request(port, "DELETE", f"api/connections/{backup['config']['connections'][0]['id']}")
    status, preview = await request(port, "POST", "api/restore/preview", {"text": text})
    assert status == 200 and isinstance(preview, dict)
    assert preview["total"] == 1 and preview["kinds"]["serial"] == 1 and preview["current"] == 0
    assert (await request(port, "POST", "api/restore/preview", {"text": "{}"}))[0] == 400
    assert (await request(port, "POST", "api/restore/preview", {"text": "nonsense"}))[0] == 400
    assert (await request(port, "POST", "api/restore", {"text": text}))[0] == 200
    status, state = await request(port, "GET", "api/state")
    assert isinstance(state, dict) and [c["name"] for c in state["connections"]] == ["eHZ"]
    await web.stop()


async def test_the_mqtt_password_stays_on_the_server(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    secret = {"mqtt_host": "emqx", "mqtt_user": "anna", "mqtt_password": "geheim"}
    assert (await request(port, "PUT", "api/settings", {"settings": secret}))[0] == 200
    status, state = await request(port, "GET", "api/state")
    assert isinstance(state, dict) and "geheim" not in json.dumps(state)
    kept = state["settings"]["mqtt_password"]
    assert kept and state["settings"]["mqtt_user"] == "anna"
    # the form sends back what it got, with another change: the password stays
    status, _ = await request(
        port, "PUT", "api/settings", {"settings": {**state["settings"], "mqtt_port": 1884}}
    )
    assert status == 200
    assert controller.config.settings.mqtt_password == "geheim"
    assert controller.config.settings.mqtt_port == 1884
    status, versions = await request(port, "GET", "api/versions")
    assert isinstance(versions, list)
    for v in versions:
        _, config = await request(port, "GET", f"api/versions/{v['id']}")
        assert "geheim" not in json.dumps(config)
    await web.stop()


async def test_bodies_of_the_wrong_shape_and_trace_links(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    assert (await request(port, "PUT", "api/settings", [1, 2]))[0] == 400
    assert (await request(port, "POST", "api/import", {"text": "", "take": 5}))[0] == 400
    assert (await request(port, "POST", "api/import", {"text": "", "on_conflict": [1]}))[0] == 400
    seen = "api/connections/0000abcd/acknowledge"
    assert (await request(port, "POST", seen, {"what": "all"}))[0] == 400
    assert (await request(port, "POST", seen, {"what": "counters"}))[0] == 409  # not running
    backup = json.dumps({"app": "device_proxy_backup", "config": "x"})
    assert (await request(port, "POST", "api/restore/preview", {"text": backup}))[0] == 400
    backup = json.dumps({"app": "device_proxy_backup", "config": {"connections": [5]}})
    assert (await request(port, "POST", "api/restore/preview", {"text": backup}))[0] == 400
    (tmp_path / "trace").mkdir()
    (tmp_path / "secret").write_text("token")
    (tmp_path / "trace" / "x.log").symlink_to(tmp_path / "secret")
    assert (await request(port, "GET", "api/trace/x.log"))[0] == 404
    assert (await request(port, "GET", "api/trace/a%22b.log"))[0] == 400
    big = bytes(range(256)) * 1000  # several blocks and a short last one
    (tmp_path / "trace" / "big.log").write_bytes(big)
    assert await request(port, "GET", "api/trace/big.log") == (200, big)
    # saving by hand needs the capture to run; its file shows with what started it
    assert (await request(port, "POST", "api/connections/0000abcd/incident"))[0] == 409
    controller.incidents["0000abcd"] = IncidentBuffer()
    assert await request(port, "POST", "api/connections/0000abcd/incident") == (
        200,
        {"seconds": 10},
    )
    incident = controller.incidents["0000abcd"].take(now_over=True)
    assert incident is not None
    name = write_incident(tmp_path / "trace", "pump", incident).name
    entry = next(f for f in controller.trace.files() if f["name"] == name)
    assert entry["trigger"] == "manual"
    status, seen = await request(port, "GET", f"api/trace/{name}/view?faults=1&q=manual")
    assert status == 200 and seen["matched"] == 1  # type: ignore[index, call-overload]
    assert (await request(port, "GET", f"api/trace/{name}/view?unit=x"))[0] == 400
    assert (await request(port, "GET", "api/trace/x.log/view"))[0] == 404  # the link again
    for n in range(3):
        controller.events.emit("info", "settings_saved", n=n)
    status, history = await request(port, "GET", "api/history?limit=-1")
    assert status == 200 and len(history) == 1  # type: ignore[arg-type]  # not unlimited
    await web.stop()


async def test_a_request_that_does_not_come_closes_the_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from device_proxy import web as web_module

    monkeypatch.setattr(web_module, "IDLE_SECONDS", 0.2)
    monkeypatch.setattr(web_module, "BODY_SECONDS", 0.2)
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    for sent in (
        b"",
        b"GET /api/sta",
        b"POST /api/settings HTTP/1.1\r\nContent-Length: 9\r\n\r\n{",
    ):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(sent)
        assert await asyncio.wait_for(reader.read(), 2) == b""  # closed, nothing answered
        writer.close()
    assert (await request(port, "GET", "api/state"))[0] == 200  # the others are served
    await web.stop()


async def test_effects_before_settings_imports_and_restores(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    connection = {"name": "eHZ", "device": "/dev/null", "port": 3335}
    assert (await request(port, "POST", "api/connections", {"connection": connection}))[0] == 200
    controller.write_config()  # as running: eHZ is set up
    status, answer = await request(
        port, "POST", "api/settings/effects", {"settings": {"listen": "all"}}
    )
    assert status == 200 and answer == {
        "effects": [{"name": "eHZ", "effect": "restart", "clients": 0}]
    }
    status, answer = await request(
        port, "POST", "api/settings/effects", {"settings": {"listen": "x"}}
    )
    assert status == 400
    text = (
        "connections:\n  meter:\n    accepter: tcp,3336\n"
        "    connector: serialdev,/dev/zero,9600n81\n"
    )
    status, answer = await request(
        port, "POST", "api/import/effects", {"text": text, "replace_all": True}
    )
    assert status == 200 and answer == {
        "effects": [{"name": "eHZ", "effect": "stop", "clients": 0}]
    }
    status, answer = await request(port, "POST", "api/import/effects", {"text": text})
    assert status == 200 and answer == {"effects": []}  # added next to it: nothing restarts
    status, versions = await request(port, "GET", "api/versions")
    assert isinstance(versions, list) and versions
    status, answer = await request(port, "GET", f"api/versions/{versions[0]['id']}/effects")
    assert status == 200 and answer == {"effects": []}  # the version that runs
    assert (await request(port, "GET", "api/versions/999/effects"))[0] == 404
    await web.stop()


async def test_a_full_disk_saves_nothing_and_says_so(tmp_path: Path) -> None:
    import errno
    import os
    import sqlite3

    db = Database(tmp_path / "history.db")
    store = Store(db, tmp_path / "config.json")
    controller = Controller(
        store,
        EventLog(db),
        tmp_path / "ser2net.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    first = {"name": "eHZ", "device": "/dev/null", "port": 3335}
    assert (await request(port, "POST", "api/connections", {"connection": first}))[0] == 200
    saved = (tmp_path / "config.json").read_text()

    def full(fd: int) -> None:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    real_fsync = os.fsync
    os.fsync = full  # type: ignore[assignment]
    try:
        second = {"name": "Z-Wave", "device": "/dev/zero", "port": 3333}
        status, answer = await request(port, "POST", "api/connections", {"connection": second})
    finally:
        os.fsync = real_fsync
    assert status == 507 and isinstance(answer, dict) and "not saved" in answer["error"]
    assert [c.name for c in controller.config.connections] == ["eHZ"]  # nothing changed
    assert (tmp_path / "config.json").read_text() == saved and not (
        tmp_path / "config.tmp"
    ).exists()

    # the file is written, the history is full: the change counts all the same
    real_execute = db.execute

    def history_full(sql: str, params: tuple[object, ...] = ()) -> sqlite3.Cursor:
        if sql.startswith(("INSERT INTO config_versions", "DELETE FROM config_versions")):
            raise sqlite3.OperationalError("database or disk is full")
        return real_execute(sql, params)

    db.execute = history_full  # type: ignore[method-assign]
    status, _ = await request(port, "POST", "api/connections", {"connection": second})
    db.execute = real_execute  # type: ignore[method-assign]
    assert status == 200 and len(controller.config.connections) == 2
    assert "Z-Wave" in (tmp_path / "config.json").read_text()
    await web.stop()


async def test_sender_names_are_saved_together_and_kept(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    path = "api/enocean/sender-names"
    names = {"fe-e9-12-34": "Kitchen\n switch", "FF-00-00-01": "Door"}
    status, _ = await request(port, "PUT", path, {"names": names})
    assert status == 200
    assert controller.config.settings.sender_names == (
        "FE-E9-12-34 Kitchen switch\nFF-00-00-01 Door"
    )
    status, _ = await request(port, "PUT", path, {"names": {"FF-00-00-01": " "}})
    assert status == 200  # an empty name takes it away, the others stay
    assert controller.config.settings.sender_names == "FE-E9-12-34 Kitchen switch"
    status, _ = await request(port, "PUT", path, {"names": {"nope": "x"}})
    assert status in (400, 422)
    assert controller.config.settings.sender_names == "FE-E9-12-34 Kitchen switch"
    status, _ = await request(port, "PUT", path, {"names": "x"})
    assert status == 400
    await web.stop()


async def test_wrong_input_is_a_400_and_a_backup_without_config_deletes_nothing(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    await request(
        port,
        "POST",
        "api/connections",
        {"connection": {"name": "eHZ", "device": "/dev/null", "port": 3335}},
    )
    assert (await request(port, "POST", "api/preview", {"connection": [1]}))[0] == 400
    assert (await request(port, "GET", "api/versions/99999999999999999999999"))[0] == 404
    status, answer = await request(port, "POST", "api/mqtt/test", {"host": "x", "port": 99999999})
    assert status == 400 and isinstance(answer, dict) and answer["error"] == "port"
    empty = json.dumps({"app": "device_proxy_backup"})
    assert (await request(port, "POST", "api/restore", {"text": empty}))[0] == 400
    deep = {"text": "a: " + "[" * 100000}
    assert (await request(port, "POST", "api/import/preview", deep))[0] in (200, 400)
    # a backup made with an own ser2net.yaml, on an install without one: the forms
    status, backup = await request(port, "GET", "api/backup")
    assert isinstance(backup, dict)
    backup["config"]["settings"]["source"] = "custom"
    status, _ = await request(port, "POST", "api/restore", {"text": json.dumps(backup)})
    assert status == 200 and controller.config.settings.source == "forms"
    status, state = await request(port, "GET", "api/state")
    assert isinstance(state, dict) and [c["name"] for c in state["connections"]] == ["eHZ"]
    await web.stop()


async def test_the_stop_does_not_wait_for_an_open_panel(tmp_path: Path) -> None:
    """A panel keeps its connection open and polls: the stop must not wait for it."""
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET /api/state HTTP/1.1\r\nHost: x\r\n\r\n")
    await reader.readuntil(b"\r\n\r\n")  # answered; the connection stays open (keep-alive)
    await asyncio.wait_for(web.stop(), 3)
    writer.close()


async def test_client_names_on_one_connection(tmp_path: Path) -> None:
    """Home Assistant's integrations all come from the same address: a name on one connection
    goes before the one for all, and the other connections keep theirs."""
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    for name, number, device in (("Battery", 3335, "/dev/null"), ("Meter", 3336, "/dev/zero")):
        status, _ = await request(
            port,
            "POST",
            "api/connections",
            {"connection": {"name": name, "device": device, "port": number}},
        )
        assert status == 200
    battery, meter = (c.id for c in controller.config.connections)
    path = "api/clients/name"
    assert (await request(port, "POST", path, {"host": "192.168.1.20", "name": "Box"}))[0] == 200
    body = {"host": "192.168.1.20", "name": "Viper", "connection": battery}
    assert (await request(port, "POST", path, body))[0] == 200
    settings = controller.config.settings
    assert settings.client_names == "192.168.1.20 Box"
    assert settings.connection_client_names == f"{battery} 192.168.1.20 Viper"
    row = next(r for r in controller.snapshot()["known_clients"] if r["host"] == "192.168.1.20")  # type: ignore[union-attr]
    assert row["name"] == "Box"
    assert row["connections"] == [{"id": battery, "name": "Battery", "client_name": "Viper"}]
    body = {"host": "192.168.1.20", "name": "x", "connection": "nope"}
    assert (await request(port, "POST", path, body))[0] == 404
    body = {"host": "192.168.1.20", "name": "x", "connection": 5}
    assert (await request(port, "POST", path, body))[0] == 400
    assert meter not in controller.config.settings.connection_client_names
    # removed from the list: no name is left anywhere
    status, _ = await request(port, "POST", "api/clients/forget", {"host": "192.168.1.20"})
    assert status == 200
    assert controller.config.settings.client_names == ""
    assert controller.config.settings.connection_client_names == ""
    await web.stop()


def test_the_panel_knows_the_settings_defaults() -> None:
    """The settings page marks a value that differs from the default (SETTING_DEFAULTS in
    panel-src/src/pages/settings.js); those must be Settings' own."""
    import re
    from dataclasses import fields

    from device_proxy.model import Settings

    source = (Path(__file__).parents[1] / "panel-src/src/pages/settings.js").read_text("utf-8")
    block = re.search(r"SETTING_DEFAULTS = \{(.*?)\};", source, re.S)
    assert block is not None
    panel = {k: json.loads(v) for k, v in re.findall(r"(\w+): (true|false|\d+)", block.group(1))}
    defaults = {f.name: f.default for f in fields(Settings)}
    assert panel and {k: defaults[k] for k in panel} == panel


async def test_line_errors_marked_as_seen_count_from_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    await request(
        port,
        "POST",
        "api/connections",
        {"connection": {"name": "eHZ", "device": "/dev/null", "port": 3335}},
    )
    c = controller.config.connections[0]
    seen = f"api/connections/{c.id}/acknowledge"
    assert (await request(port, "POST", seen, {"what": "counters"}))[0] == 409  # nothing read
    keys = ("frame", "parity", "overrun", "break", "buffer_overrun")
    read = {**dict.fromkeys(keys, 0), "parity": 5}  # what the kernel counted before the start
    patch(monkeypatch, "line_counters", lambda device: dict(read))
    await controller._read_line_errors(c)  # the base
    read["parity"] = 8
    await controller._read_line_errors(c)
    assert (await request(port, "POST", seen, {"what": "last_error"}))[0] == 409
    assert (await request(port, "POST", seen, {"what": "counters"}))[0] == 200
    assert controller.line_seen[c.id]["parity"] == 3 and controller.line_seen[c.id]["at"]
    assert controller.line_errors[c.id] == {**dict.fromkeys(keys, 0), "parity": 3}  # totals
    read["parity"] = 1  # the adapter came back: counts and the mark start anew
    await controller._read_line_errors(c)
    assert c.id not in controller.line_seen
    await web.stop()


async def upload(port: int, path: str, data: bytes, length: int = 0) -> tuple[int, dict]:
    """length: only announce a body of this size, as the app refuses it unread."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    head = f"POST /{path} HTTP/1.1\r\nHost: x\r\nContent-Length: {length or len(data)}\r\n\r\n"
    writer.write(head.encode() + data)
    answer = await reader.readuntil(b"\r\n\r\n")
    size = int(answer.lower().split(b"content-length:")[1].split(b"\r\n")[0])
    payload = await reader.readexactly(size)
    writer.close()
    return int(answer.split(b" ")[1]), json.loads(payload)


async def test_upload_of_a_recording(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    port = web._server.sockets[0].getsockname()[1]
    frames = (Path(__file__).parent / "data" / "pm3255.log").read_bytes()

    status, added = await upload(port, "api/traces/add?name=pm3255.log", frames)
    assert status == 200 and added["name"].startswith("import-pm3255-")
    assert added["modbus"] == {"requests": 7, "silent": 1, "units": [1]}
    [listed] = controller._trace_files()
    assert listed["uploaded"] is True and listed["connection"] is None

    large = frames + b"# x\n" * 700_000  # nearly 3 MB
    status, _ = await upload(port, "api/traces/add?name=big.log", large)
    assert status == 200
    too_large = 8 * 1024 * 1024 + 1
    status, _ = await upload(port, "api/traces/add?name=huge.log", b"", too_large)
    assert status == 413
    status, _ = await upload(port, "api/import/preview", b"", len(large))
    assert status == 413  # every other path keeps its limit
    status, refused = await upload(port, "api/traces/add?name=x.log", b"nothing here")
    assert status == 400 and refused["details"] == {"reason": "no_frames", "line": 0}
    assert len(controller._trace_files()) == 2
    await web.stop()
