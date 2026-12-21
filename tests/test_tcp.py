"""The TCP forwarder and what it says about HTTP."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

import pytest

from device_proxy import http_view, pcap, traceview
from device_proxy.model import Connection, ValidationError
from device_proxy.tcp import TcpProxy
from device_proxy.trace import Chunk

REQUEST = (
    b"GET /index.fhtml?token=abc123 HTTP/1.1\r\nHost: x\r\n"
    b"Authorization: Basic cHZzZXJ2ZXI6c2VjcmV0\r\n\r\n"
)
ANSWER = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nSet-Cookie: id=42\r\n\r\nhi"

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Any]


class Seen:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.chunks: list[Chunk] = []
        self.faults: list[tuple[str, str]] = []

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.events]


@contextlib.asynccontextmanager
async def forwarder(handler: Handler, **kwargs: Any) -> AsyncIterator[tuple[TcpProxy, Seen]]:
    device = await asyncio.start_server(handler, "127.0.0.1", 0)
    values: dict[str, Any] = {
        "kind": "tcp",
        "host": "127.0.0.1",
        "host_port": device.sockets[0].getsockname()[1],
        "bind": "127.0.0.1",
        **kwargs,
    }
    seen = Seen()
    proxy = TcpProxy(
        replace(_blank(values), port=0),
        "all",
        lambda _level, kind, **params: seen.events.append((kind, params)),
        seen.chunks.append,
    )
    proxy.on_fault = lambda kind, text: seen.faults.append((kind, text))
    task = asyncio.create_task(proxy.run())
    while not proxy.listening:
        await asyncio.sleep(0.01)
    try:
        yield proxy, seen
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        device.close()


def _blank(values: dict[str, Any]) -> Connection:
    return Connection.from_dict({"name": "web", "port": 8080, **values})


async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    await reader.readuntil(b"\r\n\r\n")
    writer.write(ANSWER)
    await writer.drain()
    writer.close()


async def _ask(port: int, data: bytes = REQUEST) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    got = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return got


async def test_the_bytes_pass_unchanged_and_the_trace_says_what_they_are() -> None:
    async with forwarder(_serve, tcp_decode="http") as (proxy, seen):
        assert await _ask(proxy.port) == ANSWER
        assert [c.data for c in seen.chunks] == [REQUEST, ANSWER]
        request, answer = (c.info for c in seen.chunks)
        assert request.startswith("GET /index.fhtml?token=****** · 127.0.0.1:")
        assert answer.startswith("200 · ") and " ms · 2 B · 127.0.0.1:" in answer
        assert proxy.stats.requests == 1 and proxy.reachable
        assert seen.kinds() == ["client_connected"] and seen.faults == []
        assert await _ask(proxy.port) == ANSWER  # the same host: no new client
        assert seen.kinds() == ["client_connected"] and proxy.state()["requests"] == 2


async def test_without_http_any_protocol_passes_and_half_closed_too() -> None:
    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        data = await reader.read()  # until the client has sent all
        writer.write(data[::-1])
        writer.close()

    async with forwarder(echo) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(b"\x01\x02\x03")
        writer.write_eof()
        assert await asyncio.wait_for(reader.read(), 5) == b"\x03\x02\x01"
        writer.close()
        assert seen.chunks[0].info.startswith("127.0.0.1:") and proxy.stats.requests == 1


async def test_a_device_that_is_gone_is_said_once_and_again_when_back() -> None:
    async with forwarder(_serve) as (proxy, seen):
        port = proxy.c.host_port
        proxy.c = replace(proxy.c, host_port=1)
        for _ in range(2):
            with contextlib.suppress(OSError):
                await _ask(proxy.port)
        assert seen.kinds().count("tcp_down") == 1 and proxy.reachable is False
        proxy.c = replace(proxy.c, host_port=port)
        await _ask(proxy.port)
        assert seen.kinds().count("tcp_back") == 1


async def test_no_answer_and_a_server_error_start_a_capture() -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()

    async def broken(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 500 Oops\r\nContent-Length: 0\r\n\r\n")
        writer.close()

    async with forwarder(silent, tcp_decode="http", request_timeout_ms=100) as (proxy, seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(REQUEST)
        await asyncio.sleep(0.4)
        writer.close()
        assert [kind for kind, _ in seen.faults] == ["tcp_timeout"]
    async with forwarder(broken, tcp_decode="http") as (proxy, seen):
        await _ask(proxy.port)
        assert [kind for kind, _ in seen.faults] == ["http_error"]
        assert traceview.Entry("", "rx", info=seen.chunks[1].info).fault


async def test_who_may_connect_and_how_many() -> None:
    async with forwarder(_serve, remaddr="10.0.0.0/8") as (proxy, seen):
        assert await _ask(proxy.port, b"") == b""
        assert seen.kinds() == ["client_refused_network"] and proxy.stats.refused == 1


def test_passwords_and_tokens_are_hidden_for_display_only() -> None:
    shown = http_view.shown(REQUEST)
    assert shown is not None
    assert "cHZzZXJ2ZXI6c2VjcmV0" not in shown and "abc123" not in shown
    assert "Authorization: ****" in shown and len(http_view.redact(REQUEST)) == len(REQUEST)
    assert "id=42" not in (http_view.shown(ANSWER) or "")
    assert http_view.shown(bytes(range(32))) is None
    entry = traceview.Entry("", "tx", hex=REQUEST.hex(" ").upper())
    traceview.decode_tcp([entry])
    assert not entry.hex and "secret" not in entry.text and entry.matches("index.fhtml")


def test_requests_and_answers_split_and_in_a_row() -> None:
    http = http_view.Exchange()
    assert http.request(b"GET /a HTTP/1.1\r\n", 1.0) == ""
    assert http.request(b"Host: x\r\n\r\nPOST /b HTTP/1.1\r\nContent-Length: 4\r\n\r\nGE", 1.0) == (
        "GET /a, POST /b"
    )
    assert http.request(b"T ", 1.0) == ""  # still the body
    assert http.request(b"HEAD /c HTTP/1.1\r\n\r\n", 1.5) == "HEAD /c"
    assert http.answer(b"HTTP/1.1 200 OK\r\nContent-Length: 1500\r\n\r\n" + b"x" * 1000, 1.25) == (
        "200 · 250 ms · 1.5 kB"
    )
    assert http.answer(b"x" * 500, 1.3) == ""
    assert http.answer(
        b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 404 No\r\nTransfer-Encoding: chunked\r\n\r\n", 2.0
    ) == ("404 · 1000 ms · chunked")
    assert http.status == 404
    assert (
        http.answer(b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n", 2.0) == "200 · 500 ms"
    )  # HEAD: no body


def test_the_settings_of_a_tcp_connection() -> None:
    c = _blank({"kind": "tcp", "host": "192.168.1.5"})
    assert (c.host_port, c.request_timeout_ms, c.uses_device) == (80, 10000, False)
    for bad in ({"host": ""}, {"tcp_decode": "ftp"}, {"link": "rtu"}):
        with pytest.raises(ValidationError):
            _blank({"kind": "tcp", "host": "192.168.1.5", **bad})


def test_pcap_holds_the_bytes_as_they_were() -> None:
    entry = traceview.Entry(
        "2026-12-21 10:00:00.000", "tx", hex=REQUEST.hex(" ").upper(), info="192.168.1.2:5000"
    )
    data = pcap.pcap([entry], 8080)
    assert data is not None and data.endswith(REQUEST) and (8080).to_bytes(2, "big") in data
