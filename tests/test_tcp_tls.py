"""TLS from the forwarder to the device: nothing goes to a certificate that is not accepted."""

import asyncio
import contextlib
import os
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_tcp import Seen

from device_proxy import certs, ha_mqtt, tcp
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.model import AppConfig, Connection
from device_proxy.store import Store
from device_proxy.tcp import TcpProxy
from device_proxy.trace import TraceHub

REQUEST = b"GET /x HTTP/1.1\r\nHost: device\r\n\r\n"
ANSWER = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi"


@pytest.fixture(autouse=True)
def pins_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "tls_pins.json"
    monkeypatch.setattr(certs, "PINS_FILE", path)
    return path


def server_context(folder: Path, name: str = "device", *, expired: bool = False) -> ssl.SSLContext:
    """A device's certificate, self-signed."""
    cert, key, request = (folder / f"{name}.{ext}" for ext in ("pem", "key", "csr"))
    new = ["openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={name}"]
    subprocess.run(
        [*new, "-keyout", str(key), "-out", str(request)], check=True, capture_output=True
    )
    sign = ["openssl", "x509", "-req", "-in", str(request), "-signkey", str(key)]
    sign += ["-days", "0" if expired else "2", "-out", str(cert)]
    subprocess.run(sign, check=True, capture_output=True)
    if expired:
        time.sleep(1.1)  # ends the second it was made
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


class Device:
    """Answers each request and keeps what it was sent."""

    def __init__(self, context: ssl.SSLContext, *, answer: bytes = ANSWER) -> None:
        self.context = context
        self.answer = answer
        self.got = b""
        self.port = 0
        self.delay = 0.0
        self._server: asyncio.Server | None = None
        self._writers: list[asyncio.StreamWriter] = []

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._serve, "127.0.0.1", self.port, ssl=self.context, reuse_address=True
        )
        self.port = self._server.sockets[0].getsockname()[1]

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.append(writer)
        with contextlib.suppress(OSError):
            while data := await reader.read(65536):
                self.got += data
                if self.got.endswith(b"\r\n\r\n"):
                    await asyncio.sleep(self.delay)
                    writer.write(self.answer)
                    await writer.drain()
                    break
            writer.close()

    def close(self) -> None:
        assert self._server is not None
        self._server.close()
        for writer in self._writers:
            writer.close()


@pytest.fixture(scope="module")
def contexts(tmp_path_factory: pytest.TempPathFactory) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    folder = tmp_path_factory.mktemp("certs")
    return server_context(folder, "first"), server_context(folder, "second")


@contextlib.asynccontextmanager
async def forwarder(device: Device, **kwargs: Any) -> AsyncIterator[tuple[TcpProxy, Seen]]:
    await device.start()
    c = Connection.from_dict(
        {
            "name": "web",
            "port": 8080,
            "kind": "tcp",
            "host": "127.0.0.1",
            "host_port": device.port,
            "bind": "127.0.0.1",
            "tls_device": True,
            "tcp_decode": "http",
            **kwargs,
        }
    )
    seen = Seen()
    proxy = TcpProxy(
        replace(c, port=0),
        "all",
        lambda _level, kind, **params: seen.events.append((kind, params)),
        seen.chunks.append,
    )
    task = asyncio.create_task(proxy.run())
    while not proxy.listening:
        await asyncio.sleep(0.01)
    try:
        yield proxy, seen
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        device.close()


async def ask(port: int, data: bytes = REQUEST) -> bytes:
    """What the program gets; b"" when the forwarder cuts it off."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    try:
        return await asyncio.wait_for(reader.read(), 10)
    except ConnectionError:
        return b""
    finally:
        writer.close()


async def change_certificate(device: Device, context: ssl.SSLContext) -> None:
    device.close()
    device.context = context
    device.got = b""
    await device.start()


def tls(proxy: TcpProxy) -> dict[str, Any]:
    found = proxy.state()["tls"]
    assert found is not None
    return dict(found)


async def test_request_and_answer_are_readable_in_the_trace(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    async with forwarder(Device(contexts[0])) as (proxy, seen):
        assert await ask(proxy.port) == ANSWER
        request, answer = (c.info for c in seen.chunks)
        assert request.startswith("GET /x · tcp ") and answer.startswith("200 · ")
        assert [c.data for c in seen.chunks] == [REQUEST, ANSWER]


async def test_first_contact_pins(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        assert tls(proxy) == {"pinned": None, "offered": None, "app": None}
        assert await ask(proxy.port) == ANSWER
        pinned = certs.Pins().get(proxy.c.id, proxy.c.upstream)
        assert pinned is not None and tls(proxy)["pinned"]["fingerprint"] == pinned.fingerprint
        assert tls(proxy)["offered"] is None and pins_file.exists()
        assert await ask(proxy.port) == ANSWER  # the same certificate again
        assert "tls_cert_changed" not in seen.kinds()


async def test_changed_cert_sends_nothing(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        await ask(proxy.port)
        old = tls(proxy)["pinned"]
        await change_certificate(device, contexts[1])
        assert await ask(proxy.port) == b""
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b""
        assert seen.kinds().count("tls_cert_changed") == 1 and "tcp_down" not in seen.kinds()
        offered = tls(proxy)["offered"]
        assert offered["fingerprint"] != old["fingerprint"] and tls(proxy)["pinned"] == old
        assert proxy.reachable is False and "certificate" in proxy.stats.last_error
        pinned = certs.Pins().get(proxy.c.id, proxy.c.upstream)
        assert pinned is not None and pinned.fingerprint == old["fingerprint"]


async def test_accept_cert_lets_through(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        await ask(proxy.port)
        await change_certificate(device, contexts[1])
        await ask(proxy.port)
        fingerprint = tls(proxy)["offered"]["fingerprint"]
        assert proxy.accept_cert("00:11") is False
        assert proxy.accept_cert(fingerprint) is True
        assert tls(proxy)["offered"] is None
        assert tls(proxy)["pinned"]["fingerprint"] == fingerprint
        assert await ask(proxy.port) == ANSWER
        assert "tcp_back" in seen.kinds()
        assert proxy.accept_cert(fingerprint) is False  # nothing offered any more


async def test_the_first_of_two_certificates_at_once_stays(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two programs at first contact must not let a second certificate replace the pin."""
    describe = certs.describe

    def slow(der: bytes, *args: float) -> certs.Cert:
        time.sleep(0.5)
        return describe(der, *args)

    monkeypatch.setattr(certs, "describe", slow)
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        first = asyncio.create_task(ask(proxy.port))
        await asyncio.sleep(0.25)  # the first one has the certificate and describes it
        await change_certificate(device, contexts[1])
        second = asyncio.create_task(ask(proxy.port))
        got = [await first, await second]
        assert got[1] == b"" and seen.kinds().count("tls_cert_changed") == 1
        pinned = certs.Pins().get(proxy.c.id, proxy.c.upstream)
        assert pinned is not None and pinned.fingerprint != tls(proxy)["offered"]["fingerprint"]


async def test_a_pin_outlasts_the_forwarder(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, _seen):
        await ask(proxy.port)
        old, c = tls(proxy)["pinned"], proxy.c
    again = TcpProxy(c, "all", lambda *_a, **_k: None, lambda _chunk: None)
    task = asyncio.create_task(again.run())
    while not again.listening:
        await asyncio.sleep(0.01)
    assert tls(again)["pinned"] == old
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_damaged_pins_file_refuses_until_accepted(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    pins_file.write_text("{ not json", encoding="utf-8")
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        assert await ask(proxy.port) == b""
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b"" and pins_file.read_text(encoding="utf-8") == "{ not json"
        errors = [p["error"] for kind, p in seen.events if kind == "tcp_down"]
        assert len(errors) == 1 and "cannot read" in errors[0]
        assert proxy.accept_cert(tls(proxy)["offered"]["fingerprint"]) is True
        assert await ask(proxy.port) == ANSWER
        assert certs.Pins().get(proxy.c.id, proxy.c.upstream) is not None


async def test_a_pin_that_cannot_be_kept_refuses(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_args: object) -> None:
        raise certs.CertError("cannot write: disk full")

    monkeypatch.setattr(certs.Pins, "_save", full)
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, _seen):
        assert await ask(proxy.port) == b""
        assert device.got == b""
        assert proxy.accept_cert(tls(proxy)["offered"]["fingerprint"]) is False
        assert "disk full" in proxy.stats.last_error and tls(proxy)["offered"] is not None


async def test_verify_refuses_self_signed(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device, tls_verify="verify") as (proxy, seen):
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b"" and proxy.reachable is False
        assert "certificate" in proxy.stats.last_error.lower()
        assert seen.kinds().count("tcp_down") == 1 and not pins_file.exists()


async def test_none_takes_every_certificate_and_keeps_nothing(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device, tls_verify="none") as (proxy, seen):
        assert await ask(proxy.port) == ANSWER
        old = tls(proxy)["pinned"]
        await change_certificate(device, contexts[1])
        assert await ask(proxy.port) == ANSWER
        assert tls(proxy)["pinned"]["fingerprint"] != old["fingerprint"]
        assert not pins_file.exists() and "tls_cert_changed" not in seen.kinds()


async def test_pin_ignores_expiry_and_name(tmp_path: Path) -> None:
    device = Device(server_context(tmp_path, "somewhere.else", expired=True))
    async with forwarder(device) as (proxy, _seen):
        assert await ask(proxy.port) == ANSWER
        assert tls(proxy)["pinned"]["not_after"] < time.time()


async def test_half_closed_client_still_gets_the_answer(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tcp, "HALF_CLOSED_IDLE", 0.5)
    device = Device(contexts[0])
    device.delay = 0.2
    async with forwarder(device) as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(REQUEST)
        writer.write_eof()
        assert await asyncio.wait_for(reader.read(), 5) == ANSWER
        writer.close()
        await asyncio.sleep(0.8)
        assert proxy.state()["connections"] == 0


async def test_a_large_answer_to_a_slow_program_arrives_whole(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    answer = bytes(range(256)) * 40_000  # 10 MB
    async with forwarder(Device(contexts[0], answer=answer), tcp_decode="") as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(REQUEST)
        await asyncio.sleep(0.5)  # the buffers fill up, reading pauses
        assert await asyncio.wait_for(reader.read(), 20) == answer
        writer.close()


async def test_a_device_without_tls_is_not_reachable() -> None:
    async def plain(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1)
        writer.write(ANSWER)
        writer.close()

    server = await asyncio.start_server(plain, "127.0.0.1", 0)
    c = Connection.from_dict(
        {
            "name": "web",
            "port": 8080,
            "kind": "tcp",
            "host": "127.0.0.1",
            "host_port": server.sockets[0].getsockname()[1],
            "bind": "127.0.0.1",
            "tls_device": True,
        }
    )
    proxy = TcpProxy(replace(c, port=0), "all", lambda *_a, **_k: None, lambda _chunk: None)
    task = asyncio.create_task(proxy.run())
    while not proxy.listening:
        await asyncio.sleep(0.01)
    assert await ask(proxy.port) == b""
    assert proxy.reachable is False
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    server.close()


def test_which_settings_restart_the_forwarder() -> None:
    c = Connection.from_dict({"name": "web", "port": 8080, "kind": "tcp", "host": "192.168.1.5"})
    key = tcp.restart_key(c, "all")
    assert tcp.restart_key(replace(c, tls_device=True), "all") != key
    assert tcp.restart_key(replace(c, single_connection=True), "all") != key
    on = replace(c, tls_device=True)
    for change in ({"tls_verify": "verify"}, {"tls_app": True}):
        assert tcp.restart_key(replace(on, **change), "all") != tcp.restart_key(on, "all"), change
    app = replace(on, tls_app=True)
    own = tcp.restart_key(app, "all")
    assert tcp.restart_key(replace(app, tls_cert="ssl"), "all") != own
    ssl_files = replace(app, tls_cert="ssl")
    for change in ({"tls_ssl_cert": "a.pem"}, {"tls_ssl_key": "b.pem"}):
        assert tcp.restart_key(replace(ssl_files, **change), "all") != tcp.restart_key(
            ssl_files, "all"
        ), change
    # settings that do nothing as things are do not restart
    assert tcp.restart_key(replace(c, tls_verify="verify", tls_cert="ssl"), "all") == key
    assert tcp.restart_key(replace(app, tls_ssl_cert="a.pem"), "all") == own


async def test_without_tls_there_is_no_tls_state() -> None:
    c = Connection.from_dict({"name": "web", "port": 8080, "kind": "tcp", "host": "192.168.1.5"})
    proxy = TcpProxy(c, "all", lambda *_a, **_k: None, lambda _chunk: None)
    assert proxy.state()["tls"] is None and proxy.accept_cert("00") is False


@contextlib.asynccontextmanager
async def running(c: Connection, *peers: str) -> AsyncIterator[tuple[TcpProxy, Seen]]:
    """A forwarder as the controller sets it up, with the other connections that pin."""
    seen = Seen()
    proxy = TcpProxy(
        c,
        "all",
        lambda _level, kind, **params: seen.events.append((kind, params)),
        seen.chunks.append,
    )
    proxy.pin_peers = lambda: [c.id, *peers]
    task = asyncio.create_task(proxy.run())
    while not proxy.listening:
        await asyncio.sleep(0.01)
    try:
        yield proxy, seen
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def to(port: int) -> Connection:
    c = Connection.from_dict(
        {
            "name": "web",
            "port": 8080,
            "kind": "tcp",
            "host": "127.0.0.1",
            "host_port": port,
            "bind": "127.0.0.1",
            "tls_device": True,
        }
    )
    return replace(c, port=0)


async def test_accepting_on_one_connection_keeps_the_others_protected(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    one, two, three = (Device(contexts[0]) for _ in range(3))
    for device in (one, two, three):
        await device.start()
    a, b, c = to(one.port), to(two.port), to(three.port)
    ids = [a.id, b.id, c.id]
    async with running(a, *ids) as (first, _), running(b, *ids) as (second, seen):
        async with running(c, *ids) as (third, _):
            for proxy in (first, second, third):
                assert await ask(proxy.port) == ANSWER
        pins_file.write_text("{ not json", encoding="utf-8")
        assert await ask(first.port) == b""
        assert first.accept_cert(tls(first)["offered"]["fingerprint"]) is True
        assert await ask(first.port) == ANSWER
        # running: what it has in memory still counts
        await change_certificate(two, contexts[1])
        assert await ask(second.port) == b""
        await asyncio.sleep(0.1)
        assert two.got == b"" and seen.kinds().count("tls_cert_changed") == 1
        await change_certificate(two, contexts[0])
        assert await ask(second.port) == ANSWER
        assert certs.Pins().get(b.id, second.c.upstream) is not None
    # started after the loss: nothing in memory, so even the old certificate has to be accepted
    await change_certificate(three, contexts[1])
    async with running(c, *ids) as (third, seen):
        assert await ask(third.port) == b""
        await asyncio.sleep(0.1)
        assert three.got == b""
        assert "accepted again" in third.stats.last_error
        assert third.accept_cert(tls(third)["offered"]["fingerprint"]) is True
        assert await ask(third.port) == ANSWER
    # a connection added later pins on first contact as ever
    fourth_device = Device(contexts[1])
    await fourth_device.start()
    async with running(to(fourth_device.port)) as (fourth, _):
        assert await ask(fourth.port) == ANSWER
    for device in (one, two, three, fourth_device):
        device.close()


async def test_a_pins_file_deleted_while_running_does_not_pin_anew(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, seen):
        assert await ask(proxy.port) == ANSWER
        pins_file.unlink()
        await change_certificate(device, contexts[1])
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b"" and "tls_cert_changed" in seen.kinds()


async def test_a_pins_file_deleted_before_a_change_is_not_forgotten_by_a_restart(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], pins_file: Path
) -> None:
    device = Device(contexts[0])
    await device.start()
    c = to(device.port)
    async with running(c, c.id) as (proxy, _):
        assert await ask(proxy.port) == ANSWER
        old = tls(proxy)["pinned"]["fingerprint"]
        pins_file.unlink()
        await change_certificate(device, contexts[1])
        assert await ask(proxy.port) == b""
        kept = certs.Pins().get(c.id, c.upstream)
        assert kept is not None and kept.fingerprint == old
    async with running(c, c.id) as (proxy, seen):
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b"" and "tls_cert_changed" in seen.kinds()
    device.close()


async def test_a_reset_whose_certificate_cannot_be_kept_still_asks_after_a_restart(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
    pins_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pins_file.write_text("{ not json", encoding="utf-8")

    def full(*_args: object) -> None:
        raise certs.CertError("cannot write: disk full")

    device = Device(contexts[0])
    await device.start()
    c = to(device.port)
    async with running(c, c.id) as (proxy, _):
        assert await ask(proxy.port) == b""
        with monkeypatch.context() as patched:
            patched.setattr(certs.Pins, "set", full)
            assert proxy.accept_cert(tls(proxy)["offered"]["fingerprint"]) is False
        assert certs.Pins().lost(c.id)
    async with running(c, c.id) as (proxy, _):
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.1)
        assert device.got == b"" and "accepted again" in proxy.stats.last_error
        assert proxy.accept_cert(tls(proxy)["offered"]["fingerprint"]) is True
        assert await ask(proxy.port) == ANSWER
    device.close()


async def test_a_pins_file_that_cannot_be_read_is_not_touched(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
    pins_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, _seen):
        assert await ask(proxy.port) == ANSWER
        before = pins_file.read_bytes()
        read = Path.read_text

        def refused(path: Path, *args: Any, **kwargs: Any) -> str:
            if path == pins_file:
                raise PermissionError("no access")
            return read(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", refused)
        assert await ask(proxy.port) == b""
        assert proxy.accept_cert(tls(proxy)["offered"]["fingerprint"]) is False
        assert pins_file.read_bytes() == before
        assert not pins_file.with_suffix(".damaged").exists()


@pytest.mark.parametrize("mode", ["verify", "none"])
async def test_without_openssl_only_the_end_date_is_missing(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    def broken(*_args: object) -> certs.Cert:
        raise certs.CertError("openssl did not run")

    def unchecked(_c: Connection) -> ssl.SSLContext:
        # the test's device is self-signed, which "verify" would refuse by itself
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        return context

    monkeypatch.setattr(certs, "describe", broken)
    monkeypatch.setattr(certs, "device_context", unchecked)
    async with forwarder(Device(contexts[0]), tls_verify=mode) as (proxy, _seen):
        assert await ask(proxy.port) == ANSWER
        assert tls(proxy)["pinned"] is None


async def test_a_hanging_openssl_does_not_hold_the_connection(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch
) -> None:
    def hangs(*_args: object) -> certs.Cert:
        time.sleep(1)
        raise certs.CertError("late")

    monkeypatch.setattr(certs, "describe", hangs)
    monkeypatch.setattr(tcp, "DESCRIBE_TIMEOUT", 0.2)
    device = Device(contexts[0])
    async with forwarder(device) as (proxy, _seen):
        started = time.monotonic()
        assert await ask(proxy.port) == b""
        assert time.monotonic() - started < 0.8 and device.got == b""
        assert "openssl" in proxy.stats.last_error


@contextlib.asynccontextmanager
async def mute_device(*, hang_up: bool = False) -> AsyncIterator[tuple[int, list[str]]]:
    """Takes the connection and never answers the TLS greeting."""
    log: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        log.append("open")
        with contextlib.suppress(OSError):
            while await reader.read(65536) and not hang_up:
                pass
        log.append("closed")
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1], log
    finally:
        server.close()


async def test_a_handshake_cut_off_has_a_reason() -> None:
    async with mute_device(hang_up=True) as (port, _log), running(to(port)) as (proxy, _seen):
        assert await ask(proxy.port) == b""
        assert proxy.stats.last_error == "the device ended the TLS handshake"


async def test_a_handshake_that_hangs_leaves_nothing_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tcp, "CONNECT_TIMEOUT", 0.3)
    async with mute_device() as (port, log), running(to(port)) as (proxy, _seen):
        assert await ask(proxy.port) == b""
        await asyncio.sleep(0.2)
        assert log == ["open", "closed"] and proxy.state()["connections"] == 0
        assert proxy.stats.last_error == "no answer"


async def test_disconnecting_during_the_handshake_leaves_nothing_open() -> None:
    async with mute_device() as (port, log), running(to(port)) as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.sleep(0.2)
        assert log == ["open"] and proxy.disconnect_clients() == 1
        with contextlib.suppress(ConnectionError):
            assert await asyncio.wait_for(reader.read(), 2) == b""
        writer.close()
        await asyncio.sleep(0.2)
        assert log == ["open", "closed"] and proxy.state()["connections"] == 0


async def test_a_changed_certificate_reaches_home_assistant() -> None:
    assert "tls_cert_changed" in ha_mqtt.EVENT_TYPES["tcp"]


async def test_the_controller_names_the_connections_that_may_have_a_pin(tmp_path: Path) -> None:
    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"),
        EventLog(db),
        tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )
    web, off = (
        replace(to(9), id=key, name=key, port=port, tls_device=on)
        for key, port, on in (("0000000a", 15020, True), ("0000000b", 15021, False))
    )
    controller.config = AppConfig(connections=(web, off))
    try:
        await controller._reconcile_proxies()
        proxy = controller.proxies["0000000a"]
        assert isinstance(proxy, TcpProxy)
        # HTTPS switched off now may be on again later, and must not pin anew unasked
        assert list(proxy.pin_peers()) == ["0000000a", "0000000b"]
    finally:
        controller.config = AppConfig()
        await controller._reconcile_proxies()


# HTTPS to the programs


@pytest.fixture(scope="module")
def own_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("own") / "tls"


@pytest.fixture
def own(own_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The app's certificate, made once for all tests."""
    monkeypatch.setattr(certs, "TLS_DIR", own_dir)
    certs.ensure_own(None)
    return own_dir / certs.OWN_CERT


@pytest.fixture
def ssl_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "ssl"
    path.mkdir()
    monkeypatch.setattr(certs, "SSL_DIR", path)
    return path


def put_certificate(folder: Path) -> None:
    server_context(folder, "new")
    os.replace(folder / "new.pem", folder / "fullchain.pem")
    os.replace(folder / "new.key", folder / "privkey.pem")


def program(trusted: Path | None = None) -> ssl.SSLContext:
    if trusted is not None:
        return ssl.create_default_context(cafile=str(trusted))
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    return context


async def ask_tls(port: int, context: ssl.SSLContext) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=context)
    writer.write(REQUEST)
    try:
        return await asyncio.wait_for(reader.read(), 10)
    finally:
        writer.close()


async def shown(port: int) -> bytes:
    """The certificate the forwarder shows."""
    _reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=program())
    der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
    writer.close()
    return bytes(der)


async def until(condition: Any) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def rejected(seen: Seen) -> list[dict[str, Any]]:
    return [p for kind, p in seen.events if kind == "tls_client_rejected"]


async def test_https_on_both_sides(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port, ssl=program(own))
        assert writer.get_extra_info("ssl_object").selected_alpn_protocol() is None
        writer.write(REQUEST)
        # the device closes after its answer: the program is told at once
        assert await asyncio.wait_for(reader.read(), 10) == ANSWER
        writer.close()
        assert [c.data for c in seen.chunks] == [REQUEST, ANSWER]
        assert await ask_tls(proxy.port, program(own)) == ANSWER
        assert not rejected(seen)


async def test_plain_http_to_tls_port(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device, tls_app=True) as (proxy, seen):
        assert await ask(proxy.port) == b""
        await until(lambda: rejected(seen))
        assert rejected(seen) == [{"address": "127.0.0.1"}]
        assert not device._writers and not seen.chunks and not proxy.clients
        assert "client_connected" not in seen.kinds()
        assert await ask_tls(proxy.port, program(own)) == ANSWER


async def test_rejecting_client_is_reported_once_a_minute(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tcp.REJECT_REPORT_EVERY == 60
    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, seen):

        async def refuse() -> None:
            with pytest.raises(ssl.SSLCertVerificationError):
                await ask_tls(proxy.port, ssl.create_default_context())

        await refuse()
        await refuse()
        await asyncio.sleep(0.2)
        assert len(rejected(seen)) == 1
        monkeypatch.setattr(tcp, "REJECT_REPORT_EVERY", 0.1)
        await refuse()
        await until(lambda: len(rejected(seen)) == 2)


async def test_blocked_host_stays_out_with_tls(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    device = Device(contexts[0])
    async with forwarder(device, tls_app=True) as (proxy, seen):
        proxy.refuse = lambda _host, _name: True
        with pytest.raises(OSError):
            await ask_tls(proxy.port, program(own))
        assert "client_refused_blocked" in seen.kinds() and not rejected(seen)
        assert not device._writers


async def test_new_files_in_ssl_are_used_without_restart(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], ssl_dir: Path
) -> None:
    put_certificate(ssl_dir)
    async with forwarder(Device(contexts[0]), tls_app=True, tls_cert="ssl") as (proxy, _seen):
        old = await shown(proxy.port)
        assert await shown(proxy.port) == old
        put_certificate(ssl_dir)
        new = await shown(proxy.port)
        assert new != old
        # a renewal that left unusable files: the certificate in use stays
        (ssl_dir / "privkey.pem").write_text("half written", encoding="utf-8")
        assert await shown(proxy.port) == new
        assert proxy.listening and "privkey.pem" in proxy.stats.last_error
        (ssl_dir / "fullchain.pem").unlink()
        assert await shown(proxy.port) == new


async def test_missing_cert_does_not_listen(ssl_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tcp, "LISTEN_RETRY", 0.1)
    seen = Seen()
    c = replace(to(9), tls_app=True, tls_cert="ssl")
    proxy = TcpProxy(
        c, "all", lambda _level, kind, **p: seen.events.append((kind, p)), seen.chunks.append
    )
    task = asyncio.create_task(proxy.run())
    await until(lambda: proxy.listen_error)
    await asyncio.sleep(0.3)
    assert proxy.listening is False and proxy._server is None
    assert "fullchain.pem" in proxy.listen_error
    assert seen.kinds() == ["listen_failed"]
    put_certificate(ssl_dir)  # tried again, like a busy port
    await until(lambda: proxy.listening)
    assert proxy.listen_error == "" and await shown(proxy.port)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_failing_openssl_does_not_listen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> bytes:
        raise certs.CertError("openssl did not run")

    monkeypatch.setattr(certs, "TLS_DIR", tmp_path / "tls")
    monkeypatch.setattr(certs, "_openssl", broken)
    proxy = TcpProxy(
        replace(to(9), tls_app=True), "all", lambda *_a, **_k: None, lambda _chunk: None
    )
    task = asyncio.create_task(proxy.run())
    await until(lambda: proxy.listen_error)
    assert proxy.listening is False and "openssl" in proxy.listen_error
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_hanging_handshake_gives_its_place_back(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tcp, "CONNECT_TIMEOUT", 1.0)
    monkeypatch.setattr(tcp, "CONNECTIONS_PER_HOST", 2)
    async with forwarder(Device(contexts[0]), tls_app=True, max_clients=1) as (proxy, seen):
        silent = [await asyncio.open_connection("127.0.0.1", proxy.port) for _ in range(2)]
        await asyncio.sleep(0.1)
        assert not proxy.clients and proxy.state()["connections"] == 0
        with pytest.raises(OSError):  # as many at once as a host may have connections
            await ask_tls(proxy.port, program(own))
        assert proxy.stats.refused == 1
        for reader, writer in silent:
            with contextlib.suppress(ConnectionError):
                assert await asyncio.wait_for(reader.read(), 3) == b""
            writer.close()
        assert len(rejected(seen)) == 1
        assert await ask_tls(proxy.port, program(own)) == ANSWER


@pytest.mark.parametrize("how", ["disconnect_host", "disconnect_clients", "stop"])
async def test_a_handshake_in_progress_can_be_ended(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, how: str
) -> None:
    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.sleep(0.1)
        if how == "disconnect_host":
            proxy.disconnect_host("127.0.0.1")
        elif how == "disconnect_clients":
            proxy.disconnect_clients()
        if how != "stop":
            with contextlib.suppress(ConnectionError):
                assert await asyncio.wait_for(reader.read(), 2) == b""
            assert not rejected(seen)
    with contextlib.suppress(ConnectionError):
        assert await asyncio.wait_for(reader.read(), 2) == b""
    writer.close()


async def test_a_greeting_that_comes_before_the_certificate_is_ready_is_not_lost(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    load = certs.server_context

    def slow(c: Connection, lan_ip: str | None, **kwargs: bool) -> ssl.SSLContext:
        time.sleep(0.3)
        return load(c, lan_ip, **kwargs)

    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, _seen):
        monkeypatch.setattr(certs, "server_context", slow)
        os.utime(own)  # loaded again for the next connection
        assert await ask_tls(proxy.port, program(own)) == ANSWER


async def test_the_controller_gives_the_lan_address(tmp_path: Path, own: Path) -> None:
    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"),
        EventLog(db),
        tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )
    web = replace(to(9), id="0000000a", port=15022)
    controller.config = AppConfig(connections=(web,))
    try:
        await controller._reconcile_proxies()
        proxy = controller.proxies["0000000a"]
        assert isinstance(proxy, TcpProxy) and proxy.lan_ip is None
        controller.lan_ip = "192.168.1.9"  # found out later
        await controller._reconcile_proxies()
        assert proxy.lan_ip == "192.168.1.9"
    finally:
        controller.config = AppConfig()
        await controller._reconcile_proxies()


BIG = bytes(range(256)) * 40_000  # 10 MB, more than the buffers on the way hold


def read_late(port: int, context: ssl.SSLContext, pause: float) -> bytes:
    """A program with a small receive buffer that starts reading only after a while."""
    plain = socket.socket()
    plain.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
    plain.settimeout(20)
    plain.connect(("127.0.0.1", port))
    with context.wrap_socket(plain, server_hostname="127.0.0.1") as program_side:
        program_side.sendall(REQUEST)
        time.sleep(pause)
        got = bytearray()
        while data := program_side.recv(65536):
            got += data
    return bytes(got)


@pytest.mark.parametrize("size", [1_000_000, len(BIG)])
async def test_a_slow_program_gets_all_of_it_after_the_device_has_closed(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
    own: Path,
    monkeypatch: pytest.MonkeyPatch,
    size: int,
) -> None:
    monkeypatch.setattr(tcp, "CLOSE_TIMEOUT", 0.3)
    answer = BIG[:size]
    async with forwarder(Device(contexts[0], answer=answer), tls_app=True, tcp_decode="") as (
        proxy,
        _seen,
    ):
        got = await asyncio.to_thread(read_late, proxy.port, program(own), 1.5)
        assert len(got) == len(answer) and got == answer
        await until(lambda: proxy.state()["connections"] == 0)


@pytest.mark.parametrize("how", ["disconnect_host", "disconnect_clients", "maintenance", "stop"])
async def test_a_program_that_does_not_read_is_cut_off_at_once(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, how: str
) -> None:
    device = Device(contexts[0], answer=BIG)
    started = 0.0
    async with forwarder(device, tls_app=True, tcp_decode="") as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port, ssl=program(own))
        writer.write(REQUEST)
        await asyncio.sleep(1.0)  # what is left waits to be read
        assert proxy.state()["connections"] == 1
        started = time.monotonic()
        if how == "disconnect_host":
            assert proxy.disconnect_host("127.0.0.1") == 1
        elif how == "disconnect_clients":
            assert proxy.disconnect_clients() == 1
        elif how == "maintenance":
            assert proxy.disconnect_clients(keep="192.0.2.1") == 1
        if how != "stop":
            await until(lambda: proxy.state()["connections"] == 0)
    assert time.monotonic() - started < 1.5 and proxy.state()["connections"] == 0
    writer.transport.abort()


async def test_a_rejected_program_reaches_home_assistant() -> None:
    assert "tls_client_rejected" in ha_mqtt.EVENT_TYPES["tcp"]


async def test_certificate_files_that_hang_do_not_hold_up_a_program(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hangs(*_args: object, **_kwargs: object) -> ssl.SSLContext:
        time.sleep(1)
        raise certs.CertError("late")

    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, seen):
        monkeypatch.setattr(certs, "server_context", hangs)
        monkeypatch.setattr(tcp, "CONNECT_TIMEOUT", 0.3)
        os.utime(own)
        started = time.monotonic()
        assert await ask_tls(proxy.port, program(own)) == ANSWER
        assert time.monotonic() - started < 0.9
        assert "in time" in proxy.stats.last_error and not rejected(seen)


async def test_a_deleted_own_certificate_is_not_made_anew_while_one_is_in_use(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(certs, "TLS_DIR", tmp_path / "tls")
    async with forwarder(Device(contexts[0]), tls_app=True) as (proxy, _seen):
        old = await shown(proxy.port)
        cert = tmp_path / "tls" / certs.OWN_CERT
        cert.unlink()
        assert await shown(proxy.port) == old
        assert not cert.exists()
        assert "cert.pem is missing" in proxy.stats.last_error


async def test_what_is_left_to_send_after_the_device_closed_can_be_cut_off(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    device = Device(contexts[0], answer=BIG[:1_000_000])
    async with forwarder(device, tls_app=True, tcp_decode="") as (proxy, seen):
        program_side = asyncio.create_task(
            asyncio.to_thread(read_late, proxy.port, program(own), 2.0)
        )
        await until(lambda: len(b"".join(c.data for c in seen.chunks)) > 1_000_000)
        await asyncio.sleep(0.3)  # the pumps are done, the connection still sends
        assert proxy.state()["connections"] == 1
        assert proxy.disconnect_host("127.0.0.1") == 1
        await until(lambda: proxy.state()["connections"] == 0)
        with contextlib.suppress(OSError):
            got = await program_side
            # Linux takes the whole megabyte into its own buffers: nothing is left here to drop.
            # That the rest is dropped where there is one: test_a_program_that_does_not_read_...
            assert sys.platform == "linux" or len(got) < 1_000_000


@pytest.mark.parametrize("tls_app", [False, True])
async def test_a_closed_program_does_not_keep_a_connection_to_the_device(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext],
    monkeypatch: pytest.MonkeyPatch,
    own: Path,
    tls_app: bool,
) -> None:
    """TLS cannot end one direction: a device that keeps the connection open is not told."""
    monkeypatch.setattr(tcp, "ANSWERED_IDLE", 0.2, raising=False)

    class KeepAlive(Device):
        ended = 0

        async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            self._writers.append(writer)
            with contextlib.suppress(OSError):
                while data := await reader.read(65536):
                    self.got += data
                    writer.write(self.answer)
                    await writer.drain()
            type(self).ended += 1
            writer.close()

    device = KeepAlive(contexts[0])
    client: dict[str, Any] = {"ssl": program(own)} if tls_app else {}
    async with forwarder(device, tls_app=tls_app) as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port, **client)
        writer.write(REQUEST)
        assert await asyncio.wait_for(reader.read(len(ANSWER)), 5) == ANSWER
        writer.close()
        for _ in range(100):
            if KeepAlive.ended and not proxy.state()["connections"]:
                break
            await asyncio.sleep(0.02)
        assert (KeepAlive.ended, proxy.state()["connections"]) == (1, 0)


async def test_only_one_of_two_programs_in_the_handshake_gets_the_place(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tcp, "PLACE_WAIT", 0.2)
    device = Device(contexts[0])
    device.delay = 1.5
    async with forwarder(device, tls_app=True, single_connection=True) as (proxy, seen):
        got = await asyncio.gather(
            *(ask_tls(proxy.port, program(own)) for _ in range(2)), return_exceptions=True
        )
        assert got.count(ANSWER) == 1 and device.got == REQUEST
        assert seen.kinds().count("client_refused") == 1 and proxy.stats.refused == 1


async def test_a_program_that_does_not_read_does_not_keep_the_only_place(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tcp, "CLOSE_TIMEOUT", 0.3)
    device = Device(contexts[0], answer=BIG[:1_000_000])
    async with forwarder(device, tls_app=True, tcp_decode="", single_connection=True) as (
        proxy,
        seen,
    ):
        late = asyncio.create_task(asyncio.to_thread(read_late, proxy.port, program(own), 2.0))
        await until(lambda: len(b"".join(c.data for c in seen.chunks)) > 1_000_000)
        async with asyncio.timeout(1.2):  # not only once the program reads
            while proxy.state()["connections"]:
                await asyncio.sleep(0.01)
        with contextlib.suppress(OSError):
            await late


async def test_what_a_program_sends_while_it_waits_for_the_place_is_kept(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    device = Device(contexts[0])
    device.delay = 0.3
    async with forwarder(device, tls_app=True, single_connection=True) as (proxy, seen):
        got = await asyncio.gather(*(ask_tls(proxy.port, program(own)) for _ in range(2)))
        assert got == [ANSWER, ANSWER] and device.got == REQUEST * 2
        assert "client_refused" not in seen.kinds()


async def test_a_refused_certificate_frees_the_place_once_the_device_side_is_closed(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], monkeypatch: pytest.MonkeyPatch
) -> None:
    upstreams: list[tuple[asyncio.StreamWriter, socket.socket]] = []
    still_open: list[bool] = []
    accepted, wait = TcpProxy._cert_accepted, TcpProxy._client

    async def note(self: TcpProxy, upstream: asyncio.StreamWriter) -> bool:
        upstreams.append((upstream, upstream.get_extra_info("socket")))
        return await accepted(self, upstream)

    async def ended(self: TcpProxy, *streams: Any) -> None:
        await wait(self, *streams)
        still_open.append(upstreams[-1][1].fileno() != -1)

    monkeypatch.setattr(TcpProxy, "_cert_accepted", note)
    monkeypatch.setattr(TcpProxy, "_client", ended)
    device = Device(contexts[0])
    async with forwarder(device, single_connection=True) as (proxy, seen):
        assert await ask(proxy.port) == ANSWER
        await change_certificate(device, contexts[1])
        assert await ask(proxy.port) == b""
        await until(lambda: len(still_open) == 2)
        assert "tls_cert_changed" in seen.kinds() and still_open == [False, False]


async def test_disconnecting_a_tls_program_frees_the_only_place(
    contexts: tuple[ssl.SSLContext, ssl.SSLContext], own: Path
) -> None:
    errors: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, context: errors.append(context))
    device = Device(contexts[0], answer=BIG)
    async with forwarder(device, tls_app=True, tcp_decode="", single_connection=True) as (
        proxy,
        _seen,
    ):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port, ssl=program(own))
        writer.write(REQUEST)
        await asyncio.sleep(0.5)  # what is left waits to be read
        assert proxy.disconnect_clients() == 1
        await until(lambda: proxy.state()["connections"] == 0)
        writer.transport.abort()
        await asyncio.sleep(0.05)
        assert errors == []
