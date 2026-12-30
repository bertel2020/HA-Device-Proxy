"""A test connection: a Modbus connection whose device is a recording."""

from __future__ import annotations

import asyncio
import struct
import threading
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from device_proxy import modbus, playback
from device_proxy.kinds import PROXIED
from device_proxy.model import AppConfig, Connection, ValidationError

FIXTURE = Path(__file__).parent / "data" / "pm3255.log"
CURRENT = struct.pack(">BHH", 3, 2999, 2)  # seven recorded answers, the last one silent


def test_connection(**values: Any) -> Connection:
    data = {
        "name": "Test: pm3255",
        "port": 1502,
        "kind": "modbus",
        "link": "recording",
        "replay_name": "pm3255.log",
        **values,
    }
    return Connection.from_dict(data)


def real_connection(**values: Any) -> Connection:
    data = {"name": "Real", "port": 1503, "kind": "modbus", "host": "192.0.2.1", **values}
    return Connection.from_dict(data)


test_connection.__test__ = False  # type: ignore[attr-defined]


def errors(data: dict[str, Any] | None = None, **values: Any) -> dict[str, str]:
    with pytest.raises(ValidationError) as caught:
        test_connection(**{**(data or {}), **values})
    return caught.value.errors


# the model


def test_is_test_only_for_recordings() -> None:
    assert test_connection().is_test
    assert not real_connection().is_test
    assert not Connection("s", "/dev/null", 3333).is_test
    assert test_connection().retries == 0  # or a retry takes the next recorded value
    assert test_connection().test_entities is False


def test_needs_no_host() -> None:
    a, b = test_connection(), test_connection(name="Test: other", port=1504)
    assert not a.remote and not a.uses_device
    AppConfig(connections=(a, b)).validate()


def test_entities_switch_only_for_tests() -> None:
    assert test_connection(test_entities=True).test_entities
    with pytest.raises(ValidationError) as caught:
        real_connection(test_entities=True)
    assert "test_entities" in caught.value.errors


def test_register_entities_allowed_on_a_test() -> None:
    line = "1 3 2999 float32 none 1 A current Current"
    assert test_connection(register_entities=line).register_entities == line


def test_no_probe() -> None:
    assert "probe_seconds" in errors(probe_seconds=30)


def test_no_power_switch_and_one_link() -> None:
    assert "power_switch" in errors(power_switch="switch.usb_hub")
    assert "device_connections" in errors(device_connections=2)


def test_no_route_from_a_test() -> None:
    real = real_connection(id="0000beef")
    assert "unit_routes" in errors(unit_routes=f"2={real.id}:1")


def test_no_route_to_a_test() -> None:
    test = test_connection(id="0000cafe")
    real = real_connection(unit_routes="2=0000cafe:1")
    with pytest.raises(ValidationError) as caught:
        AppConfig(connections=(test, real)).validate()
    assert "connections.1.unit_routes" in caught.value.errors


def test_only_modbus() -> None:
    with pytest.raises(ValidationError) as caught:
        Connection.from_dict(
            {"name": "x", "port": 1, "kind": "tcp", "link": "recording", "host": "h"}
        )
    assert "link" in caught.value.errors


def test_upstream_names_the_recording() -> None:
    assert test_connection().upstream == "pm3255.log"


def test_an_older_app_keeps_the_rest() -> None:
    real = real_connection()
    unknown = {**test_connection().to_dict(), "link": "from_the_future"}
    config, dropped = AppConfig.salvage({"connections": [real.to_dict(), unknown]})
    assert [c.name for c in config.connections] == ["Real"]
    assert len(dropped) == 1


def test_reported_leaves_tests_out() -> None:
    config = AppConfig(connections=(real_connection(), test_connection()))
    assert [c.name for c in config.reported] == ["Real"]
    assert len(config.proxied) == 2


# the proxy


@pytest.fixture(autouse=True)
def recordings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "test_recordings"
    monkeypatch.setattr(playback, "RECORDINGS_DIR", folder)
    return folder


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Client:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer, self.tid = reader, writer, 0

    async def ask(self, pdu: bytes, unit: int = 1) -> bytes:
        self.tid += 1
        self.writer.write(struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, unit) + pdu)
        head = await asyncio.wait_for(self.reader.readexactly(7), 5)
        tid, _, length, _ = struct.unpack(">HHHB", head)
        assert tid == self.tid
        return await self.reader.readexactly(length - 1)


class Running:
    def __init__(self) -> None:
        self.tasks: list[asyncio.Task[None]] = []
        self.clients: list[Client] = []
        self.events: list[str] = []

    async def start(self, **values: Any) -> tuple[playback.PlaybackProxy, Client]:
        values.setdefault("request_timeout_ms", 300)
        c = test_connection(port=free_port(), bind="127.0.0.1", **values)
        if not (playback.RECORDINGS_DIR / f"{c.id}.log").exists() and values.get("copy", True):
            playback.keep_copy(FIXTURE, c.id)
        proxy = PROXIED["modbus"].build(
            c, "local", lambda _level, kind, **_: self.events.append(kind), lambda _chunk: None
        )
        assert isinstance(proxy, playback.PlaybackProxy)
        self.tasks.append(asyncio.create_task(proxy.run()))
        for _ in range(200):
            if proxy.listening or proxy.listen_error:
                break
            await asyncio.sleep(0.01)
        if not proxy.listening:
            return proxy, None  # type: ignore[return-value]
        client = Client(*await asyncio.open_connection("127.0.0.1", c.port))
        self.clients.append(client)
        return proxy, client

    async def stop(self) -> None:
        for client in self.clients:
            client.writer.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


@pytest.fixture
async def running() -> AsyncIterator[Running]:
    run = Running()
    yield run
    await run.stop()


def value(answer: bytes) -> float:
    assert answer[:2] == b"\x03\x04", answer.hex()
    return float(struct.unpack(">f", answer[2:])[0])


def recording(tmp_path: Path, *answers: tuple[int, str | None]) -> Path:
    """One request (CURRENT) asked again and again; (ms until answered, registers or None)."""
    lines = []
    for n, (ms, hex_values) in enumerate(answers):
        ask = struct.pack(">HHHB", n + 1, 0, len(CURRENT) + 1, 1) + CURRENT
        lines.append(f"2026-12-30 12:00:{n:02d}.000 TX {ask.hex(' ').upper()} | unit 1")
        if hex_values is not None:
            pdu = bytes.fromhex("0304" + hex_values)
            got = struct.pack(">HHHB", n + 1, 0, len(pdu) + 1, 1) + pdu
            lines.append(f"2026-12-30 12:00:{n:02d}.{ms:03d} RX {got.hex(' ').upper()} | unit 1")
    path = tmp_path / "made.log"
    path.write_text("\n".join(lines) + "\n")
    return path


async def test_issue_25_over_the_proxy(running: Running) -> None:
    """Six answers of 2999, 3027, ... then the silence: 0x0B, not the next value."""
    proxy, client = await running.start()
    asked = [2999, 3027, 3059, 3109, 2999, 3059, 2999]
    got = [await client.ask(struct.pack(">BHH", 3, a, 2)) for a in asked]
    assert [value(a) for a in got[:6]] == [12.375, 230.5, 4.25, 50.03125, 0.0, -2.75]
    assert got[6] == b"\x83\x0b"
    assert proxy.state()["failed"] == 1


async def test_a_retry_takes_the_next_answer(running: Running) -> None:
    """Why the default is 0 retries."""
    _, client = await running.start(retries=1)
    first = await client.ask(CURRENT)
    second = await client.ask(CURRENT)
    third = await client.ask(CURRENT)  # silent in the recording: asked again, answered
    assert (value(first), value(second), value(third)) == (12.375, 0.0, 12.375)


async def test_write_access_nobody(running: Running) -> None:
    proxy, client = await running.start(write_access="none")
    assert await client.ask(struct.pack(">BHH", 6, 1, 5)) == b"\x86\x01"
    assert proxy.replay is not None and proxy.replay.requests == 0


async def test_a_late_answer_is_not_the_next_ones(running: Running, tmp_path: Path) -> None:
    path = recording(tmp_path, (500, "00000001"), (10, "00000002"))
    c = test_connection()
    playback.keep_copy(path, c.id)
    proxy, client = await running.start(id=c.id, request_timeout_ms=150)
    assert await client.ask(CURRENT) == b"\x83\x0b"
    await asyncio.sleep(0.5)  # the late one would be here by now
    assert await client.ask(CURRENT) == bytes.fromhex("030400000002")


async def test_without_faults_no_waiting(running: Running, tmp_path: Path) -> None:
    path = recording(tmp_path, (900, "00000001"), (0, None))
    c = test_connection()
    playback.keep_copy(path, c.id)
    _, client = await running.start(id=c.id, replay_faults=False, request_timeout_ms=150)
    for _ in range(3):  # the unanswered one is left out too
        assert await client.ask(CURRENT) == bytes.fromhex("030400000001")


async def test_restart_begins_again(running: Running) -> None:
    proxy, client = await running.start()
    assert value(await client.ask(CURRENT)) == 12.375
    await running.stop()
    running.clients.clear()
    _, client = await running.start(id=proxy.c.id)
    assert value(await client.ask(CURRENT)) == 12.375


def test_what_restarts_it() -> None:
    c = test_connection()
    key = modbus.restart_key(c, "local")
    assert modbus.restart_key(replace(c, test_entities=True, name="x"), "local") == key
    assert modbus.restart_key(replace(c, replay_faults=False), "local") != key


@pytest.mark.parametrize("content", [None, "no frames here\n"])
async def test_missing_copy(running: Running, recordings: Path, content: str | None) -> None:
    c = test_connection()
    if content is not None:
        recordings.mkdir(parents=True)
        (recordings / f"{c.id}.log").write_text(content)
    proxy, client = await running.start(id=c.id, copy=False)
    assert client is None and not proxy.listening
    assert proxy.listen_error
    assert proxy.recording()["missing"] is True
    assert "recording_missing" in running.events
    # nobody waits for a device that is not there
    assert await asyncio.wait_for(proxy.ask(1, CURRENT), 1) == b"\x83\x0a"


async def test_unit_map(running: Running) -> None:
    """The proxy maps the unit; the recording must not map it a second time."""
    _, client = await running.start(unit_map="5=1, 1=9")
    assert value(await client.ask(CURRENT, unit=5)) == 12.375


async def test_close_cancels_a_pending_answer(tmp_path: Path) -> None:
    from device_proxy import exchanges, traceview
    from device_proxy.replay import Replay

    entries, _ = traceview.load(recording(tmp_path, (500, "00000001")))
    link = playback.RecordingLink(Replay(exchanges.modbus(entries), faults=True))
    await link.open(1)
    await link.write(struct.pack(">HHHB", 1, 0, len(CURRENT) + 1, 1) + CURRENT)
    await link.close()
    await asyncio.sleep(0.6)
    assert not link.is_open and not link.buffer


async def test_entities_not_recorded(running: Running) -> None:
    lines = "1 3 2999 float32 none 1 A current Strom\n1 3 4000 int16 none 1 - - Fehlt"
    proxy, _ = await running.start(register_entities=lines)
    assert proxy.recording()["not_recorded"] == ["Fehlt"]
    assert proxy.recording()["known"] == 4
    assert proxy.recording()["missing"] is False


def test_the_copy_is_the_end_of_a_large_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recordings: Path
) -> None:
    source = tmp_path / "big.log"
    source.write_bytes(b"first line\nsecond line\nthird line\n")
    monkeypatch.setattr(playback.traceview, "READ_MAX", 20)
    playback.keep_copy(source, "0000abcd")
    assert (recordings / "0000abcd.log").read_bytes() == b"third line\n"
    playback.drop({"0000abcd"})
    assert not list(recordings.iterdir())


@pytest.mark.parametrize("cancel", [True, False])
async def test_a_request_waiting_for_the_copy_is_answered(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    """Cancelled while loading, or the copy turns out to be gone."""
    release = threading.Event()

    def slow(_path: Path) -> list[Any]:
        release.wait(5)
        return []

    monkeypatch.setattr(playback, "read_exchanges", slow)
    proxy = PROXIED["modbus"].build(
        test_connection(), "local", lambda *_a, **_k: None, lambda _chunk: None
    )
    task = asyncio.create_task(proxy.run())
    waiting = asyncio.create_task(proxy.ask(1, CURRENT))  # type: ignore[attr-defined]
    await asyncio.sleep(0.05)
    if cancel:
        task.cancel()
    release.set()
    try:
        assert await asyncio.wait_for(waiting, 1) == b"\x83\x0a"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
