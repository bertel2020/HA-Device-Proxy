"""Test connections created, changed and deleted through the web interface."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from test_playback_isolation import free_port, make_controller
from test_web import request

from device_proxy import playback
from device_proxy.importer import ImportItem, ImportResult, merge
from device_proxy.model import Connection
from device_proxy.web import WebServer

FIXTURE = Path(__file__).parent / "data" / "pm3255.log"
UPLOADED = "import-pm3255-20261230-141210.log"
LINE = "1 3 2999 float32 none 1 A current Strom"


class App:
    def __init__(self, tmp_path: Path) -> None:
        self.controller = make_controller(tmp_path)
        self.web = WebServer(self.controller, port=0, hosts=("127.0.0.1",), peers=None)
        self.port = 0

    async def ask(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        return await request(self.port, method, path, body)

    async def create(self, file: str = UPLOADED, **values: Any) -> tuple[int, Any]:
        body = {"name": "Test: pm3255", "port": free_port(), **values}
        return await self.ask("POST", f"api/trace/{file}/connection", body)

    async def real(self, name: str = "Quelle", **values: Any) -> str:
        connection = {
            "name": name,
            "kind": "modbus",
            "host": "192.0.2.1",
            "port": free_port(),
            **values,
        }
        status, made = await self.ask("POST", "api/connections", {"connection": connection})
        assert status == 200, made
        return str(made["id"])

    async def connection(self, connection_id: str) -> dict[str, Any]:
        _, state = await self.ask("GET", "api/state")
        [found] = [c for c in state["connections"] if c["id"] == connection_id]
        return dict(found)

    async def loaded(self, connection_id: str) -> dict[str, Any]:
        """The connection once its copy is read (in a thread): listening, or found missing."""
        async with asyncio.timeout(5):
            while True:
                shown = await self.connection(connection_id)
                if shown["running"] or shown["recording"]["missing"]:
                    return shown
                await asyncio.sleep(0.01)


def copies() -> list[str]:
    folder = playback.RECORDINGS_DIR
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@pytest.fixture
async def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[App]:
    monkeypatch.setattr(playback, "RECORDINGS_DIR", tmp_path / "test_recordings")
    made = App(tmp_path)
    folder = made.controller.trace.record_dir
    folder.mkdir(parents=True)
    shutil.copy(FIXTURE, folder / UPLOADED)
    await made.web.start()
    assert made.web._server is not None
    made.port = made.web._server.sockets[0].getsockname()[1]
    yield made
    await made.controller.apply(type(made.controller.config)(), "ui")
    await made.web.stop()


async def test_create_from_a_recording(app: App) -> None:
    source = await app.real(unit_map="5=1", register_entities=LINE)
    shutil.copy(FIXTURE, app.controller.trace.record_dir / "quelle-20261230-120000.log")
    status, made = await app.create("quelle-20261230-120000.log")
    assert status == 200, made
    assert made["not_recorded"] == []
    c = app.controller.config.connection(made["id"])
    assert c is not None and c.is_test and c.id != source
    assert (c.retries, c.test_entities, c.replay_faults) == (0, False, True)
    assert c.max_clients == 10  # as for any Modbus connection: several programs may try it
    assert (c.unit_map, c.register_entities) == ("5=1", LINE)
    assert c.replay_name == "quelle-20261230-120000.log"
    assert copies() == [f"{c.id}.log"]
    shown = await app.loaded(c.id)
    assert shown["test"] is True
    assert shown["recording"]["missing"] is False and shown["recording"]["known"] == 4


async def test_entity_not_recorded_is_warned(app: App) -> None:
    await app.real(register_entities=f"{LINE}\n1 3 4000 int16 none 1 - - Fehlt")
    shutil.copy(FIXTURE, app.controller.trace.record_dir / "quelle-20261230-120000.log")
    status, made = await app.create("quelle-20261230-120000.log")
    assert status == 200 and made["not_recorded"] == ["Fehlt"]
    shown = await app.loaded(made["id"])
    assert shown["recording"]["not_recorded"] == ["Fehlt"]
    edited = {**shown, "register_entities": "1 3 4001 int16 none 1 - - Neu"}
    status, preview = await app.ask("POST", "api/preview", {"connection": edited})
    assert status == 200 and preview["warnings"]["register_entities"] == "Neu"


async def test_no_modbus_in_it(app: App) -> None:
    (app.controller.trace.record_dir / "zaehler-20261230-120000.log").write_text(
        "2026-12-30 12:00:00.000 RX 1B 1B 1B\n"
    )
    status, refused = await app.create("zaehler-20261230-120000.log")
    assert status == 409, refused
    assert copies() == [] and app.controller.config.connections == ()


async def test_port_taken(app: App) -> None:
    other_id = await app.real()
    other = app.controller.config.connection(other_id)
    assert other is not None
    status, refused = await app.create(port=other.port)
    assert status == 400 and "port" in str(refused)
    listener = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    status, refused = await app.create(port=listener.sockets[0].getsockname()[1])
    listener.close()
    assert status == 400 and "port" in refused["errors"]
    assert copies() == []


@pytest.mark.parametrize(
    "body", [{"port": "x"}, {"port": 1502, "faults": 1}, {"port": 1502, "test_entities": "on"}]
)
async def test_create_checks_its_input(app: App, body: dict[str, Any]) -> None:
    status, _ = await app.ask("POST", f"api/trace/{UPLOADED}/connection", body)
    assert status == 400 and copies() == []


async def test_create_without_a_recording(app: App) -> None:
    connection = {"name": "x", "kind": "modbus", "link": "recording", "port": free_port()}
    status, refused = await app.ask("POST", "api/connections", {"connection": connection})
    assert status == 400 and "link" in refused["errors"]
    assert app.controller.config.connections == ()


async def test_link_cannot_change(app: App) -> None:
    real_id = await app.real(register_entities=LINE)
    _, made = await app.create()
    productive = await app.connection(real_id)
    testing = await app.connection(made["id"])
    status, refused = await app.ask(
        "PUT", f"api/connections/{real_id}", {"connection": {**productive, "link": "recording"}}
    )
    assert status == 400 and ".link" in str(refused), refused
    status, refused = await app.ask(
        "PUT",
        f"api/connections/{made['id']}",
        {"connection": {**testing, "link": "tcp", "host": "192.0.2.9"}},
    )
    assert status == 400 and ".link" in str(refused), refused
    assert not app.controller.config.connection(real_id).is_test  # type: ignore[union-attr]
    assert app.controller.config.connection(made["id"]).is_test  # type: ignore[union-attr]


async def test_a_backup_cannot_turn_a_connection_into_a_test(app: App) -> None:
    real_id = await app.real()
    _, backup = await app.ask("GET", "api/backup")
    [c] = backup["config"]["connections"]
    c["link"] = "recording"
    status, refused = await app.ask("POST", "api/restore", {"text": json.dumps(backup)})
    assert status == 400, refused
    assert not app.controller.config.connection(real_id).is_test  # type: ignore[union-attr]


async def test_no_unit_route_to_or_from_a_test(app: App) -> None:
    real_id = await app.real()
    _, made = await app.create()
    for connection_id, target in ((real_id, made["id"]), (made["id"], real_id)):
        shown = await app.connection(connection_id)
        status, refused = await app.ask(
            "PUT",
            f"api/connections/{connection_id}",
            {"connection": {**shown, "unit_routes": f"2={target}:1"}},
        )
        assert status == 400 and "unit_routes" in str(refused), refused


async def test_deleting_removes_the_copy(app: App) -> None:
    _, one = await app.create()
    _, two = await app.create(name="Test: two")
    status, _ = await app.ask("DELETE", f"api/connections/{one['id']}")
    assert status == 200 and copies() == [f"{two['id']}.log"]


async def test_an_older_version_keeps_the_copy(app: App) -> None:
    """Going back to before the test connection and forward again brings it back whole."""
    await app.real()
    _, versions = await app.ask("GET", "api/versions")
    before = versions[0]["id"]
    _, made = await app.create()
    _, versions = await app.ask("GET", "api/versions")
    with_test = versions[0]["id"]
    status, _ = await app.ask("POST", f"api/versions/{before}/restore", {})
    assert status == 200 and app.controller.config.connection(made["id"]) is None
    assert copies() == [f"{made['id']}.log"]
    await app.ask("POST", f"api/versions/{with_test}/restore", {})
    await asyncio.sleep(0.1)
    assert (await app.connection(made["id"]))["recording"]["missing"] is False


async def test_source_may_be_deleted(app: App) -> None:
    _, made = await app.create()
    (app.controller.trace.record_dir / UPLOADED).unlink()
    status, _ = await app.ask(
        "POST", f"api/connections/{made['id']}/restart", {"usb": False, "power": False}
    )
    assert status == 200
    shown = await app.loaded(made["id"])
    assert shown["recording"]["missing"] is False and shown["running"]


async def test_restore_without_the_copy(app: App) -> None:
    await app.real()
    _, made = await app.create()
    _, backup = await app.ask("GET", "api/backup")
    await app.ask("DELETE", f"api/connections/{made['id']}")
    assert copies() == []
    status, restored = await app.ask("POST", "api/restore", {"text": json.dumps(backup)})
    assert status == 200, restored
    shown = await app.loaded(made["id"])
    assert shown["recording"]["missing"] is True and not shown["running"]
    assert [c.name for c in app.controller.config.reported] == ["Quelle"]


async def test_diagnostics_hold_no_recording(app: App) -> None:
    _, made = await app.create()
    status, data = await app.ask("GET", "api/diagnostics")
    assert status == 200
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        everything = b"".join(archive.read(n) for n in archive.namelist())
    assert b"01 03 04 41 46" not in everything
    assert json.loads(zipfile.ZipFile(io.BytesIO(data)).read("config.json"))["connections"]


def with_import(port: int, name: str = "Zähler") -> Any:
    item = ImportItem("z", Connection(name, "/dev/ttyUSB9", port))
    return ImportResult(4, [item])


async def test_import_replaces_a_test_connection(app: App) -> None:
    _, made = await app.create()
    port = app.controller.config.connection(made["id"]).port  # type: ignore[union-attr]
    real_id = await app.real(name="Echt")
    real_port = app.controller.config.connection(real_id).port  # type: ignore[union-attr]
    merged = merge(
        app.controller.config,
        with_import(port),
        replace_all=False,
        take=["z"],
        on_conflict={"z": "replace"},
    )
    [new] = [c for c in merged.connections if c.name == "Zähler"]
    assert new.id != made["id"] and not new.is_test
    await app.controller.apply(merged, "import")
    assert app.controller.config.connection(made["id"]) is None
    # a real one's id is still taken over
    merged = merge(
        app.controller.config,
        with_import(real_port, "Neu"),
        replace_all=False,
        take=["z"],
        on_conflict={"z": "replace"},
    )
    assert [c.id for c in merged.connections if c.name == "Neu"] == [real_id]


def slow_recording(app: App, name: str, ms: int) -> str:
    lines = FIXTURE.read_text().splitlines()[:2]
    lines[1] = lines[1].replace("12:00:00.020", f"12:00:{ms // 1000:02d}.{ms % 1000:03d}")
    (app.controller.trace.record_dir / name).write_text("\n".join(lines) + "\n")
    return name


async def test_timeout_of_the_owner_or_of_the_recording(app: App) -> None:
    await app.real(request_timeout_ms=12000)
    shutil.copy(FIXTURE, app.controller.trace.record_dir / "quelle-20261230-120000.log")
    for file, expected in (
        ("quelle-20261230-120000.log", 12000),
        (UPLOADED, 3000),
        (slow_recording(app, "import-slow-20261230-120000.log", 7500), 8500),
    ):
        status, made = await app.create(file, name=f"Test: {expected}")
        assert status == 200, made
        c = app.controller.config.connection(made["id"])
        assert c is not None and c.request_timeout_ms == expected, file


async def test_orphan_copies_are_removed(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    _, made = await app.create()
    folder = playback.RECORDINGS_DIR
    for name in ("0000dead.log", "0000dead.tmp"):
        (folder / name).write_text("x")
    # unreadable versions: nothing is deleted
    store = app.controller.store
    monkeypatch.setattr(store, "version", lambda _id: (_ for _ in ()).throw(ValueError()))
    await app.controller._housekeeping()
    assert len(copies()) == 3
    monkeypatch.undo()
    monkeypatch.setattr(playback, "RECORDINGS_DIR", folder)
    await app.controller._housekeeping()
    assert copies() == [f"{made['id']}.log"]


async def test_a_copy_being_made_is_no_orphan(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    keep = playback.keep_copy
    loop = asyncio.get_running_loop()

    def keep_and_clean(source: Path, connection_id: str) -> None:
        keep(source, connection_id)
        asyncio.run_coroutine_threadsafe(app.controller._housekeeping(), loop).result(5)

    monkeypatch.setattr(playback, "keep_copy", keep_and_clean)
    status, made = await app.create()
    assert status == 200 and copies() == [f"{made['id']}.log"]


async def test_faults_cannot_go_off_without_any_answer(app: App) -> None:
    asked = FIXTURE.read_text().splitlines()[0]
    file = "import-still-20261230-120000.log"
    (app.controller.trace.record_dir / file).write_text(asked + "\n")
    status, made = await app.create(file)
    assert status == 200, made
    shown = await app.connection(made["id"])
    status, refused = await app.ask(
        "PUT",
        f"api/connections/{made['id']}",
        {"connection": {**shown, "replay_faults": False}},
    )
    assert status == 400, refused
    assert "no Modbus request with an answer" in refused["errors"]["replay_faults"]
    status, _ = await app.ask(
        "PUT", f"api/connections/{made['id']}", {"connection": {**shown, "max_clients": 3}}
    )
    assert status == 200
