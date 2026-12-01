"""The 1-Wire proxy against a fake owserver."""

import asyncio
import contextlib
import errno
import os
import struct
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path

import pytest

from device_proxy import onewire, onewire_bus
from device_proxy.devices import UsbDevice, usb_devices
from device_proxy.kinds import PROXIED
from device_proxy.model import AppConfig, Connection, ValidationError
from device_proxy.onewire import (
    HEADER,
    MSG_DIR,
    MSG_DIRALL,
    MSG_WRITE,
    OneWireProxy,
    ProtocolError,
    answer,
    parse_devices,
    request,
)

MSG_READ = 2
SENSOR = "28.A1B2C3D4E5F6"
ADAPTER = "81.0000005F2A1B"
SWITCH = "3A.112233445566"
# the proxy closed the connection (a reset when the request was not read yet)
CLOSED = (asyncio.IncompleteReadError, ConnectionError)
DIRALL = f"/{SENSOR},/{ADAPTER},/{SWITCH},/bus.0,/settings,/system,/statistics,/structure"


class FakeOwserver:
    """Answers DIRALL, DIR, READ and WRITE like owserver; keeps the connection open only when
    the request asks for persistence, and sends a ping before slow answers."""

    def __init__(self) -> None:
        self.requests: list[tuple[int, str, bytes]] = []
        self.values = {
            f"/{SENSOR}/temperature": b"     21.5",
            f"/{SWITCH}/PIO.A": b"0",
            f"/{SENSOR}/power": b"           0",
            f"/{SWITCH}/type": b"DS2413",
            "/bus.0/interface/settings/name": b"DS9490",
            "/system/configuration/version": b"3.2p4",
            "/statistics/errors/CRC8_errors": b"           3",
            "/statistics/errors/CRC8_tries": b"         300",
        }
        self.ping = False
        self.served: list[tuple[int, int, str]] = []  # (connection, type, path)
        self.writers: set[asyncio.StreamWriter] = set()
        self.dirall = DIRALL
        self.connections = 0
        self._server: asyncio.Server | None = None
        self.port = 0

    async def start(self) -> "FakeOwserver":
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        connection = self.connections
        self.writers.add(writer)
        try:
            while True:
                head = await reader.readexactly(HEADER.size)
                _version, payload, kind, flags, _size, _offset = HEADER.unpack(head)
                body = await reader.readexactly(payload)
                path, _, data = body.partition(b"\0")
                self.requests.append((kind, path.decode(), data))
                self.served.append((connection, kind, path.decode()))
                keep = flags & onewire.PERSISTENCE
                if self.ping:
                    writer.write(HEADER.pack(0, -1, 0, 0, 0, 0))
                for message in self._answer(kind, path.decode(), data):
                    writer.write(message[:12] + struct.pack(">i", keep) + message[16:])
                await writer.drain()
                if not keep:
                    break
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.writers.discard(writer)
            writer.close()

    def _answer(self, kind: int, path: str, data: bytes) -> list[bytes]:
        if kind == MSG_DIRALL:
            return [answer(0, self.dirall.encode() + b"\0")]
        if kind == MSG_DIR:
            return [answer(0, f"/{SENSOR}".encode()), answer(0, f"/{SWITCH}".encode()), answer(0)]
        if kind == MSG_READ:
            value = self.values.get(path)
            return [answer(-errno.ENOENT)] if value is None else [answer(len(value), value)]
        if kind == MSG_WRITE:
            self.values[path] = data
            return [answer(0)]
        return [answer(-errno.EINVAL)]


class Setup:
    def __init__(self, server: FakeOwserver, proxy: OneWireProxy) -> None:
        self.server, self.proxy = server, proxy
        self.events: list[tuple[str, dict[str, object]]] = []
        self.trace: list[onewire.Chunk] = []

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.events]


async def _until(condition: Callable[[], bool], timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture(autouse=True)
def device_book(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The devices seen go to a file of the test, not to /data."""
    path = tmp_path / "onewire_devices.json"
    monkeypatch.setattr(onewire_bus, "KNOWN_FILE", path)
    return path


@pytest.fixture
async def setup() -> AsyncIterator[Setup]:
    server = await FakeOwserver().start()
    c = Connection(
        "1-Wire", "", 0, kind="onewire", link="owserver", host="127.0.0.1",
        host_port=server.port, max_clients=5,
    )  # fmt: skip
    proxy = OneWireProxy(c, "all", lambda *a, **k: None, lambda chunk: None)
    result = Setup(server, proxy)
    proxy.on_event = lambda level, kind, **params: result.events.append((kind, params))
    proxy.on_trace = result.trace.append
    task = asyncio.create_task(proxy.run())
    await _until(lambda: proxy.listening and proxy.reachable is True)
    yield result
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await server.stop()


async def ask(
    port: int, kind: int, path: str, data: bytes = b"", flags: int = 0
) -> tuple[int, bytes]:
    """One request over a connection of its own, as pyownet does: (return value, payload)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    payload = path.encode() + b"\0" + data
    writer.write(HEADER.pack(0, len(payload), kind, flags, len(data), 0) + payload)
    try:
        while True:
            head = await reader.readexactly(HEADER.size)
            _version, length, ret, _flags, _size, _offset = HEADER.unpack(head)
            if length != -1:
                return ret, await reader.readexactly(length)
    finally:
        writer.close()


# the protocol


def test_messages_and_the_device_list() -> None:
    message = request(MSG_DIRALL, "/")
    assert HEADER.unpack(message[:24]) == (0, 2, MSG_DIRALL, 0, 0, 0)
    assert message[24:] == b"/\0"
    assert parse_devices(DIRALL.encode() + b"\0") == [SENSOR, ADAPTER, SWITCH]
    assert parse_devices(b"/uncached/28.a1b2c3d4e5f6,/28.A1B2C3D4E5F6") == [SENSOR]
    assert parse_devices(b"") == []


async def test_a_request_that_is_no_owserver_message_is_refused() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(HEADER.pack(0, 10_000_000, MSG_READ, 0, 0, 0))
    with pytest.raises(ProtocolError):
        await onewire.read_request(reader)
    reader = asyncio.StreamReader()  # from another owserver: 16-byte tokens after the path
    reader.feed_data(
        HEADER.pack(onewire.SERVER_MESSAGE | 1, 2, MSG_READ, 0, 0, 0) + b"/\0" + b"t" * 16
    )
    data, kind, _flags, path = await onewire.read_request(reader)
    assert (len(data), kind, path) == (24 + 2 + 16, MSG_READ, "/")


# the proxy


async def test_the_device_list_and_reachability(setup: Setup) -> None:
    state = setup.proxy.state()
    assert state["reachable"] is True
    assert [(d["id"], d["type"]) for d in state["devices"]] == [
        (SENSOR, "DS18B20"),
        (SWITCH, "DS2413"),
        (ADAPTER, "DS1420"),
    ]
    assert (state["present"], state["missing"]) == (3, [])
    assert setup.proxy.probe_ms is not None
    c = setup.proxy.c
    setup.proxy.c = replace(c, host_port=1)  # nothing listens there
    await setup.proxy.probe()
    assert setup.proxy.reachable is False
    assert setup.kinds()[-1] == "onewire_down"
    assert setup.proxy.state()["last_error"]
    setup.proxy.acknowledge("last_error")
    state = setup.proxy.state()
    assert state["seen"]["last_error_at"] == state["last_error_at"]
    setup.proxy.stats.errors = 4
    setup.proxy.acknowledge("counters")
    seen = setup.proxy.state()["seen"]
    assert (seen["errors"], seen["blocked"], seen["refused"]) == (4, 0, 0) and seen["counters_at"]
    with pytest.raises(ValueError):
        setup.proxy.acknowledge("everything")
    setup.proxy.c = c
    await setup.proxy.probe()
    assert setup.kinds()[-1] == "onewire_back"


async def test_reads_pass_through_and_a_host_is_one_client(setup: Setup) -> None:
    port = setup.proxy.port
    assert await ask(port, MSG_READ, f"/{SENSOR}/temperature") == (9, b"     21.5")
    assert await ask(port, MSG_READ, f"/{SENSOR}/temperature") == (9, b"     21.5")
    ret, _ = await ask(port, MSG_READ, "/10.000000000000/temperature")
    assert ret == -errno.ENOENT
    assert list(setup.proxy.clients) == ["127.0.0.1"]  # three connections, one client
    assert setup.kinds().count("client_connected") == 1
    state = setup.proxy.state()
    assert state["requests"]["read"] == 3
    assert state["errors"] == 1
    assert state["last_error"] == "ENOENT /10.000000000000/temperature"
    assert state["answer_ms"]["avg"] is not None
    row = PROXIED["onewire"].client_row(setup.proxy.clients["127.0.0.1"])
    assert (row["requests"], row["errors"], row["last_path"]) == (
        3,
        1,
        "/10.000000000000/temperature",
    )
    infos = [chunk.info for chunk in setup.trace]
    assert f"read /{SENSOR}/temperature · 127.0.0.1" in infos  # the request
    assert f"read /{SENSOR}/temperature = 21.5 · 127.0.0.1" in infos  # the answer
    assert "ENOENT /10.000000000000/temperature · 127.0.0.1" in infos


async def test_a_persistent_connection_with_pings_and_a_directory(setup: Setup) -> None:
    setup.server.ping = True
    reader, writer = await asyncio.open_connection("127.0.0.1", setup.proxy.port)
    flags = onewire.PERSISTENCE

    async def message() -> tuple[int, int, bytes]:
        head = await reader.readexactly(HEADER.size)
        _version, length, ret, got_flags, _size, _offset = HEADER.unpack(head)
        return ret, got_flags, await reader.readexactly(max(length, 0))

    writer.write(request(MSG_DIR, "/", flags))
    received = [await message() for _ in range(4)]  # a ping, two entries, the end
    assert received[0][2] == b"" and received[-1] == (0, flags, b"")
    assert [r[2] for r in received[1:3]] == [f"/{SENSOR}".encode(), f"/{SWITCH}".encode()]
    writer.write(request(MSG_READ, f"/{SWITCH}/PIO.A", flags, 1))  # the same connection
    received = [await message() for _ in range(2)]
    assert received[1][2] == b"0"
    # both requests on one connection to the owserver (the app's own requests, such as the
    # sensors' supply, may run meanwhile on others)
    (dir_on,) = [n for n, kind, path in setup.server.served if kind == MSG_DIR]
    (read_on,) = [n for n, kind, path in setup.server.served if path == f"/{SWITCH}/PIO.A"]
    assert dir_on == read_on
    assert setup.proxy.state()["connections"] == 1
    writer.close()
    await _until(lambda: setup.proxy.state()["connections"] == 0)


async def test_writes_only_from_allowed_clients(setup: Setup) -> None:
    port, path = setup.proxy.port, f"/{SWITCH}/PIO.A"
    assert (await ask(port, MSG_WRITE, path, b"1"))[0] == 0  # write_access "all"
    assert setup.server.values[path] == b"1"
    setup.proxy.c = replace(setup.proxy.c, write_access="listed", write_clients="192.168.1.5")
    assert (await ask(port, MSG_WRITE, path, b"0"))[0] == -errno.EACCES
    assert setup.server.values[path] == b"1"  # never reached the owserver
    assert (await ask(port, MSG_READ, path))[1] == b"1"  # reading still works
    setup.proxy.c = replace(setup.proxy.c, write_clients="127.0.0.1")
    assert (await ask(port, MSG_WRITE, path, b"0"))[0] == 0
    assert setup.proxy.state()["blocked"] == 1
    assert ("onewire_write_blocked", {"address": "127.0.0.1", "path": path}) in setup.events
    # every write in the log, the newest first, with its value and how it ended
    log = [(w["path"], w["value"], w["result"]) for w in setup.proxy.state()["writes"]]
    assert log == [(path, "0", "ok"), (path, "0", "EACCES"), (path, "1", "ok")]


async def test_clients_refused_and_gone(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    port = setup.proxy.port
    setup.proxy.c = replace(setup.proxy.c, remaddr="192.168.1.0/24")
    with pytest.raises(CLOSED):
        await ask(port, MSG_READ, f"/{SENSOR}/temperature")
    assert setup.kinds()[-1] == "client_refused_network"
    setup.proxy.c = replace(setup.proxy.c, remaddr="", max_clients=1)
    setup.proxy.clients["192.168.1.9"] = onewire._Host("192.168.1.9", "192.168.1.9", 0, 0, 0)
    with pytest.raises(CLOSED):
        await ask(port, MSG_READ, f"/{SENSOR}/temperature")
    assert setup.kinds()[-1] == "client_refused"
    # a port check (connect, say nothing) is no client
    del setup.proxy.clients["192.168.1.9"]
    _reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.close()
    await asyncio.sleep(0.05)
    assert setup.proxy.clients == {}
    await ask(port, MSG_READ, f"/{SENSOR}/temperature")
    await _until(lambda: not setup.proxy.clients["127.0.0.1"].writers)  # its connection ended
    monkeypatch.setattr(onewire, "IDLE_AFTER", 0.0)
    setup.proxy.sweep()
    assert setup.proxy.clients == {}
    assert setup.kinds()[-1] == "client_disconnected"


async def test_an_unreachable_owserver_closes_the_client(setup: Setup) -> None:
    setup.proxy.c = replace(setup.proxy.c, host_port=1)
    with pytest.raises(CLOSED):
        await ask(setup.proxy.port, MSG_READ, f"/{SENSOR}/temperature")
    assert setup.proxy.reachable is False
    assert setup.kinds()[-1] == "onewire_down"


# configuration


def test_a_onewire_connection_from_the_form() -> None:
    c = Connection.from_dict(
        {"name": "1-Wire", "port": 4304, "kind": "onewire", "link": "owserver", "host": "vm"}
    )
    assert (c.host_port, c.write_access, c.uses_device, c.upstream) == (
        4304,
        "all",
        False,
        "vm:4304",
    )
    with pytest.raises(ValidationError) as err:
        replace(c, link="serial").validate()
    assert "link" in err.value.errors
    with pytest.raises(ValidationError) as err:
        replace(c, write_access="listed", write_clients="nope").validate()
    assert "write_clients" in err.value.errors
    with pytest.raises(ValidationError) as err:
        replace(c, host="127.0.0.1").validate()  # itself
    assert "host_port" in err.value.errors
    two = AppConfig(connections=(c, replace(c, id="0000000c", name="B", port=4305)))
    with pytest.raises(ValidationError) as err:
        two.validate()
    assert "connections.1.host" in err.value.errors


def test_a_change_of_access_or_name_keeps_the_proxy_running() -> None:
    c = Connection("1-Wire", "", 4304, kind="onewire", link="owserver", host="vm", host_port=4304)
    key = onewire.restart_key(c, "all")
    same = replace(c, name="Bus", write_access="none", max_clients=3, timeout=60)
    assert onewire.restart_key(same, "all") == key
    assert onewire.restart_key(replace(c, host="other"), "all") != key
    assert onewire.restart_key(replace(c, remaddr="127.0.0.1"), "all") != key


def test_entities() -> None:
    c = Connection("1-Wire", "", 4304, kind="onewire", link="owserver", host="vm")
    entities = onewire.mqtt_entities("homeassistant", c, lambda key, **kw: {"key": key, **kw})
    keys = {"reachable", "onewire_devices", "onewire_missing", "requests"}
    assert {e["key"] for e in entities.values()} == keys
    state = {
        "reachable": True,
        "present": 2,
        "missing": ["28.A"],
        "requests": {"read": 4, "dir": 1},
    }
    assert onewire.mqtt_state(state) == {
        "reachable": True,
        "onewire_devices": 2,
        "onewire_missing": 1,
        "requests": 5,
    }


# the USB adapter of this host, with the app's own owserver (link "usb")

FAKE = Path(__file__).with_name("fake_owserver.py")


@pytest.fixture
def fake_owserver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """owserver is the fake: a script the app starts as it would start owserver; the
    arguments of every start go to the returned file."""
    script = tmp_path / "owserver"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    script.chmod(0o755)
    starts = tmp_path / "starts.txt"
    monkeypatch.setattr(onewire, "OWSERVER", str(script))
    monkeypatch.setattr(onewire, "FIRST_PROBE", 5.0)
    monkeypatch.setattr(onewire, "OWSERVER_DELAYS", (0.1,))
    monkeypatch.setattr(onewire, "USB_BACK", 0.1)
    monkeypatch.setenv("FAKE_OWSERVER_LOG", str(starts))
    monkeypatch.delenv("FAKE_OWSERVER_MODE", raising=False)
    return starts


def usb_bus() -> Connection:
    return Connection("1-Wire", "", 0, kind="onewire", link="usb", max_clients=5)


USB_ADAPTER = UsbDevice("1-1.2", "/dev/bus/usb/001/004", "DS1490F 2-in-1 Fob", "ds2490")


async def _running(c: Connection, events: list[str]) -> tuple[OneWireProxy, asyncio.Task[None]]:
    proxy = OneWireProxy(c, "all", lambda level, kind, **p: events.append(kind), lambda ch: None)
    proxy.find_adapters = lambda: [USB_ADAPTER]
    task = asyncio.create_task(proxy.run())
    return proxy, task


async def _stop(task: asyncio.Task[None]) -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_the_own_owserver_on_the_usb_adapter(fake_owserver: Path) -> None:
    events: list[str] = []
    proxy, task = await _running(usb_bus(), events)
    try:
        await _until(lambda: proxy.reachable is True, 10)
        assert proxy.owserver is not None and proxy.owserver.running
        args = fake_owserver.read_text().split()
        assert args[args.index("-p") + 1] == f"127.0.0.1:{proxy.owserver.port}"
        assert "-u" in args and "--foreground" in args
        assert "--timeout_volatile=15" in args  # the cache for read values
        await proxy.owserver.restart()  # each start picks a free port again
        await _until(lambda: len(fake_owserver.read_text().splitlines()) == 2)
        again = fake_owserver.read_text().splitlines()[1].split()
        assert again[again.index("-p") + 1] == f"127.0.0.1:{proxy.owserver.port}"
        await proxy._owserver_ready()
        assert proxy.devices == ["28.A1B2C3D4E5F6", "81.0000005F2A1B"]
        assert await ask(proxy.port, MSG_READ, "/28.A1B2C3D4E5F6/temperature") == (9, b"     21.5")
        await proxy.look_after()
        state = proxy.state()
        assert state["source"] == "usb" and state["owserver"]["running"]
        assert state["adapters"] == [
            {"place": "1-1.2", "product": "DS1490F 2-in-1 Fob", "driver": "ds2490"}
        ]
        assert "owserver ready" in state["owserver"]["log"]
    finally:
        await _stop(task)
    await _until(lambda: not proxy.owserver.running)  # ended with the connection


async def test_an_owserver_that_ends_starts_again(
    fake_owserver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_OWSERVER_MODE", "fail")
    monkeypatch.setattr(onewire, "PROBE_SECONDS", 0.2)
    # The reason is in last_error only from a probe while no owserver runs: while one
    # starts, it is "not listening yet". A pause between the starts longer than the time
    # between two probes catches one in every pause, however long the fake takes to fail
    # (with 0.1 s and a slow runner, the probes could keep landing in the starts).
    monkeypatch.setattr(onewire, "OWSERVER_DELAYS", (0.5,))
    # owserver starting again by itself, not the watchdog: its restarts come without a
    # pause and would leave no time without an owserver at all
    monkeypatch.setattr(onewire, "WATCHDOG_MISSES", 1_000_000)
    events: list[str] = []
    proxy, task = await _running(usb_bus(), events)
    try:
        await _until(lambda: proxy.owserver is not None and proxy.owserver.restarts >= 2, 10)
        assert "onewire_owserver_ended" in events
        assert proxy.owserver.last_exit == 1
        assert "Could not open the USB adapter" in proxy.owserver.log[-1]
        # the reason, not "Connect call failed ('127.0.0.1', <the internal port>)"
        await _until(lambda: "Could not open the USB adapter" in proxy.state()["last_error"], 10)
        assert proxy.state()["last_error"].startswith("the own owserver is not running: ")
        assert "127.0.0.1" not in proxy.state()["last_error"]
        monkeypatch.setenv("FAKE_OWSERVER_MODE", "")  # the adapter is back
        await _until(lambda: proxy.reachable is True, 10)
    finally:
        await _stop(task)


async def test_the_watchdog_restarts_owserver_then_resets_the_adapter(
    fake_owserver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onewire, "PROBE_SECONDS", 3600)  # the test looks itself
    monkeypatch.setattr(onewire, "PROBE_TIMEOUT", 0.3)
    monkeypatch.setenv("FAKE_OWSERVER_MODE", "hang")  # the DS2490 stopped answering
    events: list[str] = []
    resets: list[str] = []
    proxy, task = await _running(usb_bus(), events)
    proxy.reset_adapter = resets.append
    try:
        assert proxy.owserver is not None
        await _until(lambda: proxy.reachable is False, 10)
        starts = lambda: proxy.owserver.starts  # noqa: E731
        for _round in range(onewire.RESET_AFTER):
            for _miss in range(onewire.WATCHDOG_MISSES):
                await proxy.probe()
                await proxy.look_after()
            assert events[-1] == "onewire_restarted"
        await _until(lambda: proxy.owserver.running and starts() == 1 + onewire.RESET_AFTER, 10)
        assert "onewire_owserver_ended" not in events  # a restart on purpose is no failure
        monkeypatch.setenv("FAKE_OWSERVER_MODE", "")  # after the reset the adapter answers
        for _miss in range(onewire.WATCHDOG_MISSES):
            await proxy.probe()
            await proxy.look_after()
        assert resets == ["/dev/bus/usb/001/004"]
        assert events[-1] == "onewire_usb_reset" and proxy.watchdog.resets == 1
        await _until(lambda: proxy.owserver.running and starts() == 2 + onewire.RESET_AFTER, 10)
        for _try in range(50):  # the new owserver is listening soon
            await proxy.probe()
            if proxy.reachable:
                break
            await asyncio.sleep(0.1)
        await proxy.look_after()
        assert proxy.reachable is True
        assert (proxy.watchdog.misses, proxy.watchdog.restarts) == (0, 0)
    finally:
        await _stop(task)


# a LINK master (Link45) behind a serial bridge, with the app's own owserver (link "link")


def link_bus(port: int = 10001, protocol: str = "link") -> Connection:
    return (
        Connection("1-Wire", "", 0, kind="onewire", link="link", host="127.0.0.1", host_port=port)
        if protocol == "link"
        else replace(link_bus(port), link_protocol=protocol)
    )


@pytest.fixture
async def bridge_port() -> AsyncIterator[tuple[int, list[bytes]]]:
    """A serial bridge in raw TCP mode: what it gets goes to the list, "?" is answered."""
    got: list[bytes] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(100):
            got.append(data)
            if b"?" in data:
                writer.write(b"LINK v1.6\r\n")
                await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1], got
    server.close()


async def test_the_own_owserver_on_a_link_master(
    fake_owserver: Path, bridge_port: tuple[int, list[bytes]]
) -> None:
    events: list[str] = []
    proxy, task = await _running(link_bus(bridge_port[0]), events)
    proxy.find_adapters = lambda: pytest.fail("no USB adapter is looked for")  # type: ignore[assignment]
    try:
        await _until(lambda: proxy.reachable is True, 10)
        assert proxy.owserver is not None and proxy.owserver.running
        assert proxy.bridge is not None and proxy.bridge.path
        args = fake_owserver.read_text().split()
        assert f"--link={proxy.bridge.path}" in args and "-u" not in args
        assert args[args.index("-p") + 1] == f"127.0.0.1:{proxy.owserver.port}"
        assert "--timeout_volatile=15" in args
        await proxy.look_after()
        state = proxy.state()
        assert state["source"] == "link" and state["adapters"] == []
        assert state["bridge"]["connected"] and state["bridge"]["connects"] == 1
        assert b"".join(bridge_port[1]) == onewire.WAKE  # the master woken before owserver
        with pytest.raises(ValueError):
            await proxy.usb_reset()
    finally:
        await _stop(task)
    assert proxy.bridge._master == -1  # the pseudo terminal is closed with the connection


async def test_the_own_owserver_on_a_link_master_as_a_ds2480b(
    fake_owserver: Path, bridge_port: tuple[int, list[bytes]]
) -> None:
    proxy, task = await _running(link_bus(bridge_port[0], "ds2480b"), [])
    try:
        await _until(lambda: proxy.reachable is True, 10)
        assert proxy.bridge is not None
        args = fake_owserver.read_text().split()
        assert args[args.index("-d") + 1] == proxy.bridge.path
        assert not any(a.startswith("--link") for a in args)
        # to command mode before owserver looks for the DS2480B, not a CR
        assert b"".join(bridge_port[1]) == onewire.WAKE_DS2480B
    finally:
        await _stop(task)


async def _bridge_hears(answer: bool) -> tuple[onewire.LinkBridge, bool]:
    """A bridge that sends back what it gets, or answers with a byte of its own first."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(100):
            writer.write((b"!" if answer else b"") + data)
            await writer.drain()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    bridge = onewire.LinkBridge("127.0.0.1", server.sockets[0].getsockname()[1])
    bridge.open()
    task = asyncio.create_task(bridge.run())
    fd = os.open(bridge.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        await _until(lambda: bridge.connected)
        for _ in range(4):  # as owserver's detection: a few bytes at a time
            os.write(fd, b"\xc1\x17\x45\x5b\x0f")
            await asyncio.sleep(0.05)
        await _until(lambda: bridge.bytes_from_bridge >= 20)
        return bridge, bridge.echo  # while it is connected
    finally:
        os.close(fd)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bridge.close()
        server.close()


async def test_the_link_bridge_tells_a_master_that_only_echoes() -> None:
    bridge, echo = await _bridge_hears(answer=False)
    assert bridge.bytes_to_bridge == bridge.bytes_from_bridge == 20 and echo


async def test_the_link_bridge_tells_a_master_that_answers() -> None:
    bridge, echo = await _bridge_hears(answer=True)
    assert bridge.bytes_from_bridge > bridge.bytes_to_bridge and not echo


async def test_the_link_bridge_passes_bytes_unchanged(bridge_port: tuple[int, list[bytes]]) -> None:
    port, got = bridge_port
    bridge = onewire.LinkBridge("127.0.0.1", port)
    bridge.open()
    task = asyncio.create_task(bridge.run())
    fd = os.open(bridge.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)  # as owserver does
    try:
        await _until(lambda: bridge.connected)
        os.write(fd, b"\xff\x00 ?")  # no Telnet: an 0xFF goes as it is
        await _until(lambda: b"".join(got) == b"\xff\x00 ?")
        answer = b""

        async def read_answer() -> bool:
            nonlocal answer
            with contextlib.suppress(BlockingIOError):
                answer += os.read(fd, 100)
            return answer == b"LINK v1.6\r\n"

        for _ in range(100):
            if await read_answer():
                break
            await asyncio.sleep(0.02)
        assert answer == b"LINK v1.6\r\n"
        assert (bridge.bytes_to_bridge, bridge.bytes_from_bridge) == (4, 11)
    finally:
        os.close(fd)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bridge.close()


async def test_a_link_bridge_that_is_not_there(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onewire, "OWSERVER_DELAYS", (0.05,))
    bridge = onewire.LinkBridge("127.0.0.1", onewire.free_port())  # nothing listens
    bridge.open()
    task = asyncio.create_task(bridge.run())
    try:
        await _until(lambda: bridge.error != "")
        assert not bridge.connected and bridge.connects == 0
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bridge.close()


async def test_owserver_waits_for_the_serial_bridge(
    fake_owserver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onewire, "OWSERVER_DELAYS", (0.05,))
    events: list[str] = []
    proxy, task = await _running(link_bus(onewire.free_port()), events)  # nothing listens
    try:
        assert proxy.owserver is not None and proxy.bridge is not None
        await _until(lambda: proxy.bridge.error != "" and proxy.owserver.waiting)
        await proxy.probe()
        assert not fake_owserver.exists() or fake_owserver.read_text() == ""  # not started
        assert proxy.state()["owserver"]["waiting"]
        assert proxy.state()["last_error"].startswith("serial bridge 127.0.0.1:")
    finally:
        await _stop(task)


async def test_owserver_starts_again_when_the_bridge_is_back(fake_owserver: Path) -> None:
    got: list[bytes] = []
    connections = 0

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        if connections == 1:  # the bridge drops the first connection
            got.append(await reader.read(100))
            await asyncio.sleep(0.3)
            writer.close()
            return
        while data := await reader.read(100):
            got.append(data)
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    events: list[str] = []
    proxy, task = await _running(link_bus(server.sockets[0].getsockname()[1]), events)
    try:
        assert proxy.owserver is not None and proxy.bridge is not None
        await _until(lambda: proxy.owserver.starts == 2, 15)  # looks for the master again
        assert proxy.bridge.connects == 2
        await _until(lambda: b"".join(got) == onewire.WAKE * 2)  # woken each time
    finally:
        await _stop(task)
        server.close()


async def test_the_link_bridge_keeps_what_the_pseudo_terminal_cannot_take_yet() -> None:
    blob = bytes(range(256)) * 80  # more than a pseudo terminal's buffer

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(blob)
        await writer.drain()
        await reader.read(100)
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    bridge = onewire.LinkBridge("127.0.0.1", server.sockets[0].getsockname()[1])
    bridge.open()
    task = asyncio.create_task(bridge.run())
    fd = os.open(bridge.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        await _until(lambda: bridge.bytes_from_bridge == len(blob))
        got = b""
        for _ in range(500):
            with contextlib.suppress(BlockingIOError):
                got += os.read(fd, 65536)
            if len(got) >= len(blob):
                break
            await asyncio.sleep(0.01)
        assert got == blob
    finally:
        os.close(fd)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bridge.close()
        server.close()


async def test_the_watchdog_only_restarts_owserver_for_a_link_master(
    fake_owserver: Path, monkeypatch: pytest.MonkeyPatch, bridge_port: tuple[int, list[bytes]]
) -> None:
    monkeypatch.setattr(onewire, "PROBE_SECONDS", 3600)  # the test looks itself
    monkeypatch.setattr(onewire, "PROBE_TIMEOUT", 0.3)
    monkeypatch.setenv("FAKE_OWSERVER_MODE", "hang")  # the master behind the bridge is silent
    events: list[str] = []
    resets: list[str] = []
    proxy, task = await _running(link_bus(bridge_port[0]), events)
    proxy.reset_adapter = resets.append
    try:
        assert proxy.owserver is not None
        await _until(lambda: proxy.reachable is False, 10)
        for _round in range(onewire.RESET_AFTER + 2):
            for _miss in range(onewire.WATCHDOG_MISSES):
                await proxy.probe()
                await proxy.look_after()
            assert events[-1] == "onewire_restarted"
            await _until(lambda: proxy.owserver.running, 10)
        assert resets == [] and proxy.watchdog.resets == 0
    finally:
        await _stop(task)


def test_a_link_bus_needs_the_bridge_address() -> None:
    c = Connection.from_dict(
        {"name": "Bus", "port": 4304, "kind": "onewire", "link": "link", "host": "xport"}
    )
    assert (c.onewire_own, c.onewire_usb, c.remote, c.upstream) == (True, False, True, "xport:4304")
    c.validate()
    with pytest.raises(ValidationError) as err:
        replace(c, host="").validate()
    assert "host" in err.value.errors
    assert onewire.adapter_args(c, "/dev/pts/3") == ["--link=/dev/pts/3"]
    assert onewire.adapter_args(usb_bus()) == ["-u"]


def test_a_link_master_can_be_spoken_to_as_a_ds2480b() -> None:
    values = {"name": "Bus", "port": 4304, "kind": "onewire", "link": "link", "host": "xport"}
    assert Connection.from_dict(values).link_protocol == "link"  # saved before the field
    c = Connection.from_dict(values | {"link_protocol": "ds2480b"})
    assert onewire.adapter_args(c, "/dev/pts/3") == ["-d", "/dev/pts/3"]
    assert Connection.from_dict(c.to_dict()).link_protocol == "ds2480b"
    with pytest.raises(ValidationError) as err:
        replace(c, link_protocol="ascii").validate()
    assert "link_protocol" in err.value.errors


def test_a_usb_bus_needs_no_address_and_only_one_is_allowed() -> None:
    c = Connection.from_dict({"name": "Bus", "port": 4304, "kind": "onewire", "link": "usb"})
    assert (c.onewire_usb, c.remote, c.uses_device, c.upstream) == (True, False, False, "USB")
    other = replace(c, id="0000000e", name="Bus 2", port=4305)
    with pytest.raises(ValidationError) as err:
        AppConfig(connections=(c, other)).validate()
    assert err.value.errors == {"connections.1.link": "the USB adapter is used by Bus"}
    AppConfig(connections=(c, replace(other, link="owserver", host="vm"))).validate()
    AppConfig(connections=(c, replace(other, enabled=False))).validate()  # a spare, switched off
    with pytest.raises(ValidationError) as err:
        replace(c, owserver_cache_s=-1).validate()
    assert "owserver_cache_s" in err.value.errors
    # another cache time starts the own owserver again with it
    key = onewire.restart_key(c, "all")
    assert onewire.restart_key(replace(c, owserver_cache_s=60), "all") != key
    owserver = onewire.OwServer(4304, lambda code, delay: None, "owserver", cache_s=0)
    assert owserver.command()[-1] == "--timeout_volatile=0"


def test_usb_devices_from_sysfs(tmp_path: Path) -> None:
    devices = tmp_path / "sys" / "bus" / "usb" / "devices"
    for name, vendor, product, driver in (
        ("1-1.2", "04fa", "2490", "ds2490"),
        ("1-1.3", "0403", "6001", "ftdi_sio"),
    ):
        d = devices / name
        (d / f"{name}:1.0").mkdir(parents=True)
        for key, value in (("idVendor", vendor), ("idProduct", product), ("busnum", "1"),
                           ("devnum", "4"), ("product", "DS1490F")):  # fmt: skip
            (d / key).write_text(value + "\n")
        drivers = tmp_path / "drivers" / driver
        drivers.mkdir(parents=True)
        (d / f"{name}:1.0" / "driver").symlink_to(drivers)
    (devices / "1-1.2:1.0").mkdir()  # an interface, not a device
    found = usb_devices("04fa", "2490", tmp_path / "dev", tmp_path / "sys")
    assert found == [UsbDevice("1-1.2", str(tmp_path / "dev/bus/usb/001/004"), "DS1490F", "ds2490")]


async def test_values_and_counters_reach_the_state(setup: Setup) -> None:
    port = setup.proxy.port
    await ask(port, MSG_READ, f"/{SENSOR}/temperature")
    await setup.proxy.read_statistics()
    state = setup.proxy.state()
    sensor = next(d for d in state["devices"] if d["id"] == SENSOR)
    assert sensor["values"]["temperature"]["value"] == "21.5" and sensor["type"] == "DS18B20"
    assert state["statistics"]["crc_errors"] == 3 and state["statistics"]["crc_share"] == 1.0
    assert sensor["power"] == "parasite"  # asked once when it was listed
    switch = next(d for d in state["devices"] if d["id"] == SWITCH)
    assert (switch["chip"], switch["type"]) == ("DS2413", "DS2413")  # said by the owserver
    assert (sensor["chip"], sensor["type"]) == ("", "DS18B20")  # not said: the usual one
    # what the owserver says about its adapter; what it does not have (address) stays out
    assert state["info"] == {"name": "DS9490", "owserver": "3.2p4"}
    # the owserver no longer lists the switch: missing after MISSING_AFTER lists
    setup.server.dirall = f"/{SENSOR},/{ADAPTER}"
    for _ in range(onewire_bus.MISSING_AFTER):
        await setup.proxy.probe()
    assert setup.proxy.state()["missing"] == [SWITCH]
    assert ("onewire_device_missing", {"device": SWITCH}) in setup.events
    assert setup.proxy.forget(SWITCH) and setup.proxy.state()["missing"] == []


async def test_a_search_of_the_bus_now(setup: Setup) -> None:
    result = await setup.proxy.scan()
    assert result["devices"] == [SENSOR, ADAPTER, SWITCH] and result["ms"] is not None
    assert (MSG_DIRALL, "/uncached/", b"") in setup.server.requests  # not the cached list
    setup.proxy.c = replace(setup.proxy.c, host_port=1)
    with pytest.raises(ValueError):
        await setup.proxy.scan()


async def test_a_connection_that_sends_no_request_is_closed(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(onewire, "FIRST_REQUEST", 0.2)
    reader, writer = await asyncio.open_connection("127.0.0.1", setup.proxy.port)
    writer.write(request(MSG_READ, f"/{SENSOR}/temperature")[:10])  # half a header, then silence
    await _until(lambda: setup.proxy.state()["connections"] == 1)
    assert await asyncio.wait_for(reader.read(), 2) == b""  # closed by the proxy
    await _until(lambda: setup.proxy.state()["connections"] == 0)
    assert setup.proxy.clients == {}  # it never asked: no client
    writer.close()
    kind, values = setup.events[-1]  # half a header is said, with the bytes
    assert kind == "onewire_bad_request"
    assert values["reason"] == "the rest of the request did not come"
    half = request(MSG_READ, f"/{SENSOR}/temperature")[:10]
    assert values["bytes"] == 10 and values["data"] == half.hex(" ")


async def test_bytes_that_are_no_owserver_request_are_said(setup: Setup) -> None:
    port = setup.proxy.port
    # a port check says nothing
    _reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.close()
    await asyncio.sleep(0.05)
    assert "onewire_bad_request" not in setup.kinds()
    # the header and part of the path, then the program closes
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request(MSG_READ, f"/{SENSOR}/temperature")[:30])
    writer.write_eof()
    assert await asyncio.wait_for(reader.read(), 2) == b""
    await _until(lambda: "onewire_bad_request" in setup.kinds())
    values = setup.events[-1][1]
    assert values["reason"] == "closed before the request was complete" and values["bytes"] == 30
    writer.close()
    # another protocol (HTTP to the owserver's port)
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    assert await asyncio.wait_for(reader.read(), 2) == b""
    await _until(lambda: setup.proxy.stats.bad_requests == 2)
    values = setup.events[-1][1]
    assert values["reason"] == "not an owserver request" and values["bytes"] == 24
    assert values["data"].startswith("47 45 54 20")  # "GET "
    assert setup.proxy.clients == {} and setup.proxy.state()["bad_requests"] == 2
    writer.close()


async def test_the_apps_own_requests_share_one_connection(setup: Setup) -> None:
    await setup.proxy.read_statistics()
    await setup.proxy.read_info()
    own = [
        n for n, kind, path in setup.server.served if path.startswith(("/statistics", "/system"))
    ]
    assert own and len(set(own)) == 1  # a dozen requests, one connection
    # the owserver closes it (a restart): the next request goes on a new one
    for writer in list(setup.server.writers):
        writer.transport.abort()
    ret, value = await setup.proxy.ask(MSG_READ, "/statistics/errors/CRC8_errors", 32)
    assert ret >= 0 and value.strip() == b"3"


# the HTTP port (http_port): owhttpd behind the app, for programs that read over HTTP

FAKE_HTTPD = Path(__file__).with_name("fake_owhttpd.py")


@pytest.fixture
def fake_owhttpd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """owhttpd is the fake; the arguments of every start go to the returned file."""
    script = tmp_path / "owhttpd"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_HTTPD}" "$@"\n')
    script.chmod(0o755)
    starts = tmp_path / "httpd_starts.txt"
    monkeypatch.setattr(onewire, "OWHTTPD", str(script))
    monkeypatch.setattr(onewire, "OWSERVER_DELAYS", (0.1,))
    monkeypatch.setenv("FAKE_OWHTTPD_LOG", str(starts))
    return starts


async def http_get(port: int, path: str) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.0\r\nHost: x\r\n\r\n".encode())
    try:
        data = await asyncio.wait_for(reader.read(), 5)
    except ConnectionError:  # closed with the request unread: a reset
        data = b""
    writer.close()
    return data


async def _with_http(setup: Setup, **changes: object) -> tuple[OneWireProxy, asyncio.Task[None]]:
    """A second proxy on the fake owserver of setup, with an HTTP port."""
    c = replace(setup.proxy.c, http_port=onewire.free_port(), **changes)  # type: ignore[arg-type]
    proxy = OneWireProxy(c, "all", lambda *a, **k: None, lambda chunk: None)
    proxy.on_event = lambda level, kind, **params: setup.events.append((kind, params))
    task = asyncio.create_task(proxy.run())
    await _until(lambda: proxy.http_listening and proxy.owhttpd is not None, 5)
    assert proxy.owhttpd is not None
    owhttpd = proxy.owhttpd
    await _until(lambda: owhttpd.running and bool(owhttpd.log), 5)  # it said "ready"
    return proxy, task


async def test_programs_read_over_http_through_the_proxy(setup: Setup, fake_owhttpd: Path) -> None:
    proxy, task = await _with_http(setup, write_access="none")
    try:
        args = fake_owhttpd.read_text().split()
        assert args[args.index("-s") + 1] == f"127.0.0.1:{proxy._inner_port}"
        assert "--readonly" in args  # not every client may write
        answer_ = await http_get(proxy.c.http_port, f"/{SENSOR}/temperature")
        assert answer_.startswith(b"HTTP/1.0 200 OK") and answer_.endswith(b"21.5")
        # the program is the client, owhttpd's own connection is not listed
        assert list(proxy.clients) == ["127.0.0.1"]
        client = proxy.clients["127.0.0.1"]
        assert client.last_path == f"/{SENSOR}/temperature" and client.bytes_out > 0
        assert (MSG_READ, f"/{SENSOR}/temperature", b"") in setup.server.requests
        assert proxy.bus.devices[SENSOR].values["temperature"].text == "21.5"  # seen on the way
        state = proxy.state()["http"]
        assert state["listening"] and state["owhttpd"]["running"] and state["requests"] == 1
        assert state["owhttpd"]["readonly"] is True
        assert "403" in (await http_get(proxy.c.http_port, f"/{SWITCH}/PIO.A?PIO.A=1")).decode()
        # a port check on the HTTP port is no client
        proxy.clients.clear()
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.c.http_port)
        writer.close()
        await asyncio.sleep(0.05)
        assert proxy.clients == {}
    finally:
        await _stop(task)
    owhttpd = proxy.owhttpd
    await _until(lambda: not owhttpd.running, 5)  # owhttpd ends with the proxy


async def test_the_http_port_has_the_rules_of_the_owserver_port(
    setup: Setup, fake_owhttpd: Path
) -> None:
    proxy, task = await _with_http(setup, remaddr="192.168.1.0/24")
    try:
        assert "--readonly" not in fake_owhttpd.read_text()  # write_access "all"
        assert await http_get(proxy.c.http_port, f"/{SENSOR}/temperature") == b""
        assert setup.kinds()[-1] == "client_refused_network" and proxy.clients == {}
    finally:
        await _stop(task)


async def test_without_owhttpd_the_http_port_says_so(setup: Setup, fake_owhttpd: Path) -> None:
    proxy, task = await _with_http(setup)
    try:
        assert proxy.owhttpd is not None
        await proxy.owhttpd.terminate()  # ended, and not started again yet
        proxy.owhttpd.port = onewire.free_port()
        assert b"503" in await http_get(proxy.c.http_port, "/")
    finally:
        await _stop(task)


def test_the_http_port_in_the_configuration() -> None:
    c = Connection.from_dict(
        {"name": "Bus", "port": 4304, "kind": "onewire", "link": "owserver", "host": "vm"}
    )
    assert c.http_port == 0
    replace(c, http_port=2121).validate()
    for port in (4304, 70000, 18399):
        with pytest.raises(ValidationError) as err:
            replace(c, http_port=port).validate()
        assert "http_port" in err.value.errors
    with pytest.raises(ValidationError) as err:
        Connection.from_dict(
            {"name": "S", "port": 9000, "device": "/dev/x", "http_port": 1}
        ).validate()
    assert err.value.errors["http_port"] == "only for a 1-Wire connection"
    other = Connection.from_dict(
        {"name": "Bus 2", "port": 2121, "kind": "onewire", "link": "owserver", "host": "pi"}
    )
    with pytest.raises(ValidationError) as err:
        AppConfig(connections=(replace(c, http_port=2121), other)).validate()
    assert err.value.errors == {"connections.1.port": "also used by Bus"}
    # writing over HTTP follows write_access: a change starts owhttpd again
    with_http = replace(c, http_port=2121)
    key = onewire.restart_key(with_http, "all")
    assert onewire.restart_key(replace(with_http, write_access="none"), "all") != key
    assert onewire.restart_key(replace(c, write_access="none"), "all") == onewire.restart_key(
        c, "all"
    )
    assert onewire.http_path(b"GET /28.A1B2C3D4E5F6/temperature HTTP/1.1\r\n") == (
        "/28.A1B2C3D4E5F6/temperature"
    )
