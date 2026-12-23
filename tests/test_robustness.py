"""Rare paths: things that run at the same time, a full disk, a connection that goes."""

import asyncio
import io
import socket
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from controller_parts import patch
from test_restart import _Admin, _controller, _kinds
from test_web import request

from device_proxy import controller_restart, diagnostics, enocean_ha
from device_proxy.admin import Client, PortStatus
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.exchanges import Exchange
from device_proxy.http_view import Exchange as HttpExchange
from device_proxy.model import AppConfig, Connection, Settings
from device_proxy.mqtt import Broker, MqttClient, _packet
from device_proxy.store import SaveError, Store
from device_proxy.trace import Chunk, Flow
from device_proxy.web import Request, Response, WebServer


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _modbus(**values: Any) -> Connection:
    return Connection(
        "Inverter",
        "",
        0,
        id="0000000a",
        kind="modbus",
        host="127.0.0.1",
        host_port=1,
        bind="127.0.0.1",
        **values,
    )


async def _stop_proxies(controller: Controller) -> None:
    for task in controller._proxy_tasks.values():
        task.cancel()
    await asyncio.gather(*controller._proxy_tasks.values(), return_exceptions=True)


# B6: two restarts of one connection at the same time


@pytest.mark.parametrize("kind", ["serial", "modbus"])
async def test_a_second_restart_does_not_lift_the_first_ones_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    device = tmp_path / "ttyUSB0"
    device.write_bytes(b"")
    serial = Connection("Stick", str(device), 3333, id="0000000a")
    c = serial if kind == "serial" else _modbus()
    controller = _controller(tmp_path, c)
    admin = _Admin()
    monkeypatch.setattr(controller, "admin", admin)
    if kind == "modbus":
        await controller._reconcile_proxies()
    done = asyncio.Event()

    async def reset(c: Connection, result: dict[str, object]) -> None:
        await done.wait()

    monkeypatch.setattr(controller, "_reset_usb", reset)
    restart = controller._restart_port if kind == "serial" else controller._restart_proxy
    first = asyncio.create_task(restart(c, True, {}))
    second = asyncio.create_task(restart(c, True, {}))  # passed the check at the same time
    with pytest.raises(ValueError, match="right now"):
        await second
    assert c.id in controller._paused  # the first still has the device
    done.set()
    await first
    assert c.id not in controller._paused
    await _stop_proxies(controller)


# B7: a power cycle while Home Assistant cannot be reached


def _silent_stick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Controller, Connection]:
    device = tmp_path / "ttyUSB0"
    device.write_bytes(b"")
    c = Connection(
        "Stick",
        str(device),
        3333,
        id="0000000a",
        silence_minutes=1,
        silence_restart="restart",
        power_switch="switch.hub",
    )
    controller = _controller(tmp_path, c)
    monkeypatch.setattr(controller, "admin", _Admin())
    controller.status[c.alias] = PortStatus(c.alias, True, c.device, [Client("192.0.2.9:4000")])
    controller.trace.flow[c.alias] = Flow()
    patch(monkeypatch, "POWER_OFF", 0)
    patch(monkeypatch, "POWER_RETRY", 0)
    patch(monkeypatch, "scan", list)
    return controller, c


@pytest.mark.parametrize("missing", [False, True])
async def test_a_power_cycle_without_home_assistant_is_not_used_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    controller, c = _silent_stick(tmp_path, monkeypatch)
    calls: list[bool] = []
    up = False

    def switch(entity: str, on: bool) -> None:
        calls.append(on)
        if not up:
            raise OSError("502 Bad Gateway")

    patch(monkeypatch, "set_switch", switch)
    if missing:
        controller.present[c.id] = False
    now = 1000.0
    while not calls:
        await controller._silence_tick(now)
        now += 61
    failed = calls.count(False)
    await controller._silence_tick(now - 60)  # not at every tick
    assert calls.count(False) == failed
    up = True
    for _ in range(3):
        await controller._silence_tick(now)
        now += 61
    assert calls[-2:] == [False, True]  # done once Home Assistant is back
    assert calls.count(False) == failed + 1


async def test_a_power_cycle_that_keeps_failing_is_given_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, c = _silent_stick(tmp_path, monkeypatch)
    calls: list[bool] = []

    def broken(entity: str, on: bool) -> None:
        calls.append(on)
        raise OSError("400 no such switch")

    patch(monkeypatch, "set_switch", broken)
    controller.present[c.id] = False
    for step in range(20):
        await controller._silence_tick(1000.0 + 61 * step)
    assert calls == [False] * controller_restart.POWER_CYCLE_TRIES


async def test_a_switch_left_off_is_switched_on_when_home_assistant_is_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, c = _silent_stick(tmp_path, monkeypatch)
    state = {"on": True, "up": True}

    def switch(entity: str, on: bool) -> None:
        if not state["up"]:
            raise OSError("502 Bad Gateway")
        state["on"] = on
        if not on:
            state["up"] = False  # e.g. Home Assistant restarts right then

    patch(monkeypatch, "set_switch", switch)
    result = await controller.restart_connection(c.id, "ui", power=True)
    assert result["power_error"] and not state["on"]
    await controller._silence_tick(1000.0)
    assert not state["on"]
    state["up"] = True
    await controller._silence_tick(1000.0 + controller_restart.POWER_ON_AGAIN)
    assert state["on"] and "power_cycled" in [k for k, _ in _kinds(controller)]


# B8: a full disk


def _full_disk(controller: Controller, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*args: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.replace", full)


async def test_a_block_on_a_full_disk_is_written_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Connection("Stick", "/dev/ttyUSB0", 3333, id="0000000a")
    controller = _controller(tmp_path, c)
    controller.write_config()
    before = controller.config_file.read_text()
    with monkeypatch.context() as m:
        _full_disk(controller, m)
        with pytest.raises(SaveError):
            await controller.block_client("192.168.1.9")
        await controller._proxy_tick()  # still full: the tick goes on
    assert "client_blocked" in [k for k, _ in _kinds(controller)]
    assert controller.config_file.read_text() == before
    await controller._proxy_tick()
    assert controller.config_file.read_text() != before  # the host is left out of remaddr


async def test_maintenance_ends_on_a_full_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Connection("Stick", "/dev/ttyUSB0", 3333, id="0000000a")
    controller = _controller(tmp_path, c)
    await controller.set_exclusive(c.id, "192.0.2.7", 5)
    with monkeypatch.context() as m:
        _full_disk(controller, m)
        with pytest.raises(SaveError):
            await controller.end_exclusive(c.id)
    assert "exclusive_off" in [k for k, _ in _kinds(controller)]
    await controller._proxy_tick()
    assert "192.0.2.7" not in controller.config_file.read_text()


async def test_a_switch_from_home_assistant_on_a_full_disk_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Connection("Stick", "/dev/null", 3333, id="0000000a")
    controller = _controller(tmp_path, c)

    async def full(*args: Any) -> None:
        raise SaveError(28, "configuration not saved: No space left on device")

    monkeypatch.setattr(controller, "apply", full)
    await controller.mqtt._message("device_proxy/0000000a/enabled/set", b"OFF")
    assert "switch_failed" in [k for k, _ in _kinds(controller)]


# B9: the gateways are announced while the last one is deleted


async def test_an_announcement_on_its_way_does_not_overtake_the_withdrawal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = Connection(
        "Gateway", "", _port(), id="0000000a", kind="enocean", link="tcp", host="192.0.2.5"
    )
    controller = _controller(tmp_path, gateway)
    controller.config = replace(controller.config, settings=Settings(enocean_status_port=_port()))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test")
    monkeypatch.setattr(enocean_ha, "STATUS_RETRY", 0)
    offered: set[str] = set()
    release = asyncio.Event()
    loop = asyncio.get_running_loop()

    def supervisor(path: str, payload: Any = None, method: str = "") -> Any:
        if path == "/addons/self/info":
            return {"data": {"hostname": "app"}}
        if method == "DELETE":
            offered.clear()
            return None
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(5)  # slow Supervisor
        offered.add("uuid-1")
        return {"data": {"uuid": "uuid-1"}}

    monkeypatch.setattr(enocean_ha, "_supervisor", supervisor)
    ha = controller.enocean_ha
    ha._announce_failed_at = 0.0
    retry = asyncio.create_task(ha.retry())
    await asyncio.sleep(0.05)
    controller.config = replace(controller.config, connections=())
    update = asyncio.create_task(ha.update())
    await asyncio.sleep(0.05)
    release.set()
    await asyncio.gather(retry, update)
    assert not offered
    await ha.stop()


# B10: new credentials of the broker


async def test_new_broker_credentials_are_asked_for_again() -> None:
    users: list[bytes] = []
    accepted = asyncio.Event()

    async def server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        _, _, body = await MqttClient._read(reader)
        good = b"new" in body
        users.append(b"new" if good else b"old")
        writer.write(_packet(2, 0, bytes([0, 0 if good else 4])))
        await writer.drain()
        if good:
            accepted.set()
            await reader.read()
        writer.close()

    broker = await asyncio.start_server(server, "127.0.0.1", 0)
    port = broker.sockets[0].getsockname()[1]

    async def nothing(*args: Any) -> None:
        pass

    async def refresh() -> Broker | None:
        return Broker("127.0.0.1", port, "new", "secret")

    client = MqttClient("x", nothing, nothing)
    stop = asyncio.Event()
    task = asyncio.create_task(
        client.run(Broker("127.0.0.1", port, "old", "secret"), stop, refresh=refresh)
    )
    await asyncio.wait_for(accepted.wait(), 6)
    stop.set()
    await asyncio.wait_for(task, 5)
    broker.close()
    assert users == [b"old", b"new"]


# B11: the app's own keep-open client is not counted


@pytest.mark.parametrize("others", [0, 2])
async def test_disconnect_does_not_count_the_own_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, others: int
) -> None:
    c = Connection("Stick", "/dev/ttyUSB0", 3333, id="0000000a")
    controller = _controller(tmp_path, c)
    controller.internal.add("127.0.0.1:5")
    clients = [Client("127.0.0.1:5"), *[Client(f"192.0.2.{i}:4000") for i in range(others)]]

    class Admin:
        async def reload(self) -> None:
            pass

        async def showport(self, alias: str | None = None) -> list[PortStatus]:
            return [PortStatus(c.alias, True, c.device, clients, pending="reconfigured")]

        async def disconnect(self, alias: str) -> None:
            pass

    monkeypatch.setattr(controller, "admin", Admin())
    assert await controller.disconnect_clients(c.id, "ui") == others
    disconnected = await controller._reload({c.alias})
    assert disconnected == (["Stick"] if others else [])
    counts = [p["count"] for k, p in _kinds(controller) if k == "clients_reconnect"]
    assert counts == ([others] if others else [])


# B12: the imported file cannot be renamed


async def test_an_import_that_cannot_be_renamed_does_not_end_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller = _controller(tmp_path)
    controller.import_dir = tmp_path / "import"
    controller.import_dir.mkdir()
    (controller.import_dir / "ser2net.yaml").write_text(
        "connection: &a\n  accepter: tcp,3333\n  connector: serialdev,/dev/ttyUSB0,9600n81,local\n"
    )

    def refused(self: Path, target: Path) -> Path:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "replace", refused)
    await controller.import_folder()


# B13: the browser goes away while a ZIP is sent


async def test_a_zip_that_cannot_be_sent_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = WebServer(_controller(tmp_path), port=0, hosts=("127.0.0.1",), peers=None)
    archive = tmp_path / "recordings.zip"
    archive.write_bytes(b"x" * 10)
    requests = [Request("POST", "api/traces/zip", {}, b"")]

    async def read(reader: object) -> Request | None:
        return requests.pop() if requests else None

    async def dispatch(request: Request) -> Response:
        return Response(200, b"", "application/zip", file=archive, length=10, temporary=True)

    class Gone:
        def get_extra_info(self, name: str) -> None:
            return None

        def write(self, data: bytes) -> None:
            pass

        async def drain(self) -> None:
            raise ConnectionResetError

        def close(self) -> None:
            pass

    monkeypatch.setattr(web, "_read", read)
    monkeypatch.setattr(web, "_dispatch", dispatch)
    await web._handle(None, Gone())  # type: ignore[arg-type]
    assert not archive.exists()


# B14: the running recording is deleted


async def test_a_deleted_recording_is_not_continued_in_an_old_one(tmp_path: Path) -> None:
    hub = _controller(tmp_path).trace
    hub.prepare()

    async def record(data: bytes) -> None:
        hub.feed("a", Chunk(1.0, "rx", data))
        await hub.poll({"a": ("pump", "both")}, 1 << 20, 3)

    await record(b"new")
    (running,) = hub.record_dir.iterdir()
    old = hub.record_dir / "pump-20000101-000000.log"
    old.write_text("old\n")
    import os

    os.utime(old, (1, 1))
    running.unlink()
    await record(b"after")
    assert old.read_text() == "old\n"
    assert len(list(hub.record_dir.iterdir())) == 2


# B15: a connection of the same name goes


def _named(number: int, name: str) -> Connection:
    return Connection(name, f"/dev/ttyUSB{number}", 3333 + number, id=f"0000000{number}")


def test_a_deleted_namesake_keeps_its_file_name_to_itself(tmp_path: Path) -> None:
    first, second = _named(1, "Pumpe-1"), _named(2, "Pumpe 1")

    def app(*connections: Connection) -> Controller:
        db = Database(tmp_path / "h.db")
        controller = Controller(
            Store(db, tmp_path / "c.json"),
            EventLog(db),
            tmp_path / "s.yaml",
            prints_file=tmp_path / "prints.json",
        )
        controller.config = AppConfig(connections=connections)
        return controller

    controller = app(first, second)
    before = {first.id: "pumpe_1", second.id: "pumpe_1_2"}
    assert controller._file_names() == before  # as before an update
    controller.config = AppConfig(connections=(second,))
    assert controller._file_names() == {second.id: "pumpe_1_2"}
    again = app(second)  # also after a restart of the app
    assert again._file_names() == {second.id: "pumpe_1_2"}
    again.config = AppConfig(connections=(second, first))
    assert again._file_names() == before


def test_a_renamed_connection_gets_the_new_file_name(tmp_path: Path) -> None:
    first, second = _named(1, "Pump"), _named(2, "Meter")
    controller = _controller(tmp_path, first, second)
    controller._file_names()
    renamed = replace(first, name="Meter!")
    controller.config = AppConfig(connections=(renamed, second))
    assert controller._file_names() == {first.id: "meter_2", second.id: "meter"}


# B16: a request line with a broken address


def test_a_broken_address_in_a_request_does_not_raise() -> None:
    line = HttpExchange().request(b"GET http://[ HTTP/1.1\r\nHost: x\r\n\r\n", 1.0)
    assert line == "GET http://["


# B17: blocked hosts and the playback


async def test_a_blocked_host_does_not_get_the_playback(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    exchange = Exchange("", 1, b"\x03\x00\x00\x00\x01", b"\x03\x02\x00\x07", 1.0)
    await controller.start_replay("x.log", [exchange], _port(), faults=False)
    assert controller.replay is not None
    ask = b"\x00\x01\x00\x00\x00\x06\x01\x03\x00\x00\x00\x01"
    reader, writer = await asyncio.open_connection("127.0.0.1", controller.replay.port)
    writer.write(ask)
    assert await asyncio.wait_for(reader.read(50), 2)
    # 127.0.0.1 cannot be blocked from the panel: put on the list directly
    controller.known_clients.block("127.0.0.1")
    controller.replay.disconnect_host("127.0.0.1")
    assert await asyncio.wait_for(reader.read(50), 2) == b""
    writer.close()
    reader, writer = await asyncio.open_connection("127.0.0.1", controller.replay.port)
    writer.write(ask)
    try:
        assert await asyncio.wait_for(reader.read(50), 2) == b""
    except ConnectionError:
        pass
    writer.close()
    await controller.stop_replay()


# B18: host names of earlier devices in old events


def test_diagnostics_hide_the_hosts_of_old_events() -> None:
    events = [
        {"kind": kind, "params": params, "message": message}
        for kind, params, message in (
            ("tcp_down", {"target": "camera-bedroom.fritz.box:80"}, "camera-bedroom.fritz.box:80"),
            ("mqtt_lost", {"broker": "broker-attic.lan:1883"}, "to broker-attic.lan:1883"),
            ("modbus_down", {"target": "/dev/ttyUSB0 9600n81"}, "/dev/ttyUSB0 9600n81"),
            ("onewire_back", {"target": "USB"}, "USB"),
        )
    ]
    data = diagnostics.build(
        version="1",
        ser2net_version="1",
        snapshot={},
        config={},
        runtime_yaml="",
        events=events,
    )
    text = zipfile.ZipFile(io.BytesIO(data)).read("events.json").decode()
    assert "camera-bedroom" not in text and "broker-attic" not in text
    assert "/dev/ttyUSB0 9600n81" in text and '"USB"' in text


# B19, F2: deleting several recordings


@pytest_asyncio.fixture
async def site(tmp_path: Path):  # type: ignore[no-untyped-def]
    controller = _controller(tmp_path)
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    records = tmp_path / "t"
    records.mkdir()
    (records / "a.log").write_bytes(b"alpha\n")
    (records / "b.log").write_bytes(b"beta\n")
    yield web._server.sockets[0].getsockname()[1], records, controller
    await web.stop()


async def test_a_recording_rotated_away_meanwhile_does_not_stop_the_others(
    site: tuple[int, Path, Controller], monkeypatch: pytest.MonkeyPatch
) -> None:
    port, records, _ = site
    import os

    unlink = os.unlink

    def rotated(path: Any, *args: Any, **kwargs: Any) -> None:
        unlink(path, *args, **kwargs)
        if Path(path).name == "a.log":
            raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(os, "unlink", rotated)
    status, body = await request(port, "POST", "api/traces/delete", {"names": ["a.log", "b.log"]})
    assert status == 200 and body == {"deleted": ["b.log"], "kept": ["a.log"]}


async def test_a_file_with_a_foreign_name_is_not_listed(
    site: tuple[int, Path, Controller],
) -> None:
    port, records, controller = site
    (records / "pump (1).log").write_bytes(b"copy\n")
    names = [str(f["name"]) for f in controller.trace.files()]
    assert names == ["a.log", "b.log"]
    status, _ = await request(port, "POST", "api/traces/delete", {"names": names})
    assert status == 200 and (records / "pump (1).log").exists()


# B20: a job that cannot be made leaves nothing paused


async def test_a_detection_that_does_not_start_leaves_nothing_paused(tmp_path: Path) -> None:
    c = Connection("Meter", "/dev/ttyUSB0", 3333, id="0000000a")
    controller = _controller(tmp_path, c)
    controller._new_job(c.id, "detect", 0)  # one still running
    with pytest.raises(ValueError, match="already running"):
        controller.start_detect(c.id)
    assert c.id not in controller._paused
