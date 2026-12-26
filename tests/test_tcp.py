"""The TCP forwarder and what it says about HTTP."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

import pytest

from device_proxy import http_view, pcap, tcp, testcase, traceview, web
from device_proxy.model import Connection, ValidationError
from device_proxy.tcp import TcpProxy
from device_proxy.trace import Chunk
from device_proxy.web import _live_tcp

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
        self.run: asyncio.Task[None]  # the forwarder's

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
    task = seen.run = asyncio.create_task(proxy.run())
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
        assert request.startswith("GET /index.fhtml?token=****** · tcp 127.0.0.1:")
        assert answer.startswith("200 · ") and " ms · 2 B · tcp 127.0.0.1:" in answer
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
        assert seen.chunks[0].info.startswith("tcp 127.0.0.1:") and proxy.stats.requests == 1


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
    hidden = http_view.redact(REQUEST)
    assert b"cHZzZXJ2ZXI6c2VjcmV0" not in hidden and b"abc123" not in hidden
    assert b"Authorization: ****" in hidden and len(hidden) == len(REQUEST)
    assert b"id=42" not in http_view.redact(ANSWER)
    for secret in (
        b"GET /a?usr=x&pwd=S3CRET HTTP/1.1",
        b"GET /a?pass=S3CRET HTTP/1.1",
        b"GET /a;jsessionid=S3CRET HTTP/1.1",
        b"\r\n\r\npassword=S3CRET&x=1",
        b'{"access_token": "S3CRET"}',
        b'{"password":"S3CRET',
    ):
        assert b"S3CRET" not in http_view.redact(secret), secret
    assert http_view.redact(b"?author=me&monkey=1") == b"?author=me&monkey=1"
    assert http_view.shown(bytes(range(32))) is None
    entry = traceview.Entry("", "tx", hex=REQUEST.hex(" ").upper())
    traceview.decode_tcp([entry])
    assert not entry.hex and "cHZz" not in entry.text and entry.matches("index.fhtml")


def test_a_secret_cut_anywhere_stays_hidden() -> None:
    data = b"GET / HTTP/1.1\r\nAuthorization: Bearer SECRETTOKEN\r\n\r\n"
    for cut in range(1, len(data)):
        redact = http_view.Redactor()
        first, second = redact("tx", "a", data[:cut]), redact("tx", "a", data[cut:])
        assert b"SECRET" not in first + second and b"TOKEN" not in first + second, cut
        redact = http_view.Redactor()
        redact.note("tx", "a", data[:cut])
        assert b"TOKEN" not in redact("tx", "a", data[cut:]), cut


async def test_disconnecting_and_stopping_close_the_device_side_too() -> None:
    closed: list[int] = []

    async def stays(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()  # the client's end, or the forwarder's
        with contextlib.suppress(OSError):
            while not writer.is_closing():  # a device that does not close by itself
                writer.write(b".")
                await writer.drain()
                await asyncio.sleep(0.02)
        closed.append(1)

    async with forwarder(stays) as (proxy, _seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(b"x")
        await asyncio.sleep(0.1)
        assert proxy.disconnect_clients() == 1
        await asyncio.sleep(0.2)
        assert proxy.state()["connections"] == 0 and closed == [1]
        writer.close()


async def test_the_idle_limit_leaves_a_transfer_in_one_direction_alone() -> None:
    async def stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1)
        for _ in range(8):
            writer.write(b"frame")
            await writer.drain()
            await asyncio.sleep(0.3)
        writer.close()

    async with forwarder(stream, timeout=1) as (proxy, _seen):
        assert await _ask(proxy.port, b"x") == b"frame" * 8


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


def test_one_connection_only_is_for_network_devices() -> None:
    tcp_device = {"kind": "tcp", "host": "192.168.1.5"}
    assert _blank(tcp_device).single_connection is False
    assert _blank({**tcp_device, "single_connection": True}).single_connection is True
    with pytest.raises(ValidationError) as err:
        _blank({"device": "/dev/zero", "single_connection": True})
    assert "single_connection" in err.value.errors


def test_pcap_holds_the_bytes_as_they_were() -> None:
    entry = traceview.Entry(
        "2026-12-21 10:00:00.000", "tx", hex=REQUEST.hex(" ").upper(), info="192.168.1.2:5000"
    )
    data = pcap.pcap([entry], 8080)
    assert data is not None and data.endswith(REQUEST) and (8080).to_bytes(2, "big") in data


def test_a_recording_is_known_without_its_connection() -> None:
    line = traceview.Entry("", "tx", info="GET /a · tcp 192.168.1.2:5000")
    assert traceview.is_tcp([line])
    assert not traceview.is_tcp([traceview.Entry("", "tx", info="read · 192.168.1.2:5000")])


async def test_a_closed_client_does_not_leave_the_device_side_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def deaf(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()
        await asyncio.sleep(30)  # never closes by itself, never sends

    monkeypatch.setattr(tcp, "HALF_CLOSED_IDLE", 0.2)
    async with forwarder(deaf) as (proxy, _seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(b"x")
        writer.close()
        await asyncio.sleep(0.6)
        assert proxy.state()["connections"] == 0


def test_a_broken_content_length_and_early_hints() -> None:
    for length in (b"\xb2", b"9" * 5000):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: " + length + b"\r\n\r\n"
        assert http_view.Exchange().answer(head, 1.0).startswith("200") or len(head) > 1000
    http = http_view.Exchange()
    assert http.request(b"GE", 1.0) == ""
    assert http.request(b"T /a HTTP/1.1\r\n\r\nHEAD /b HTTP/1.1\r\n\r\n", 1.0) == "GET /a, HEAD /b"
    assert http.answer(b"HTTP/1.1 103 Early Hints\r\n\r\n", 1.0) == "" and http.interim
    assert len(http.waiting) == 2


def test_passwords_in_addresses_and_keys_in_paths_are_hidden() -> None:
    for line in (
        b"GET http://admin:S3CRET@host/a HTTP/1.1",
        b"GET /api/S3CRETabcdefghijklmnopqrstuvwx/lights HTTP/1.1",
        b"POST /api/webhook/S3CRETabcdefghijklmnopqrstuvwx HTTP/1.1",
    ):
        hidden = http_view.redact(line)
        assert b"S3CRET" not in hidden and len(hidden) == len(line), line
    assert http_view.redact(b"GET /api/states/sensor.a HTTP/1.1").count(b"*") == 0
    assert not traceview.Entry("", "tx", info="GET /error · tcp 1.2.3.4:5").fault


async def test_a_slow_upload_is_not_an_unanswered_request() -> None:
    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        await reader.readexactly(5)
        writer.write(ANSWER)
        writer.close()

    async with forwarder(device, tcp_decode="http", request_timeout_ms=300) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(b"POST /u HTTP/1.1\r\nContent-Length: 5\r\n\r\n")
        for _ in range(5):
            await asyncio.sleep(0.15)
            writer.write(b"x")
        await asyncio.wait_for(reader.read(), 5)
        writer.close()
        assert seen.faults == []


async def test_the_live_view_holds_only_so_much_of_a_stream() -> None:
    chunks = [Chunk(0, "rx", bytes(16384), seq=n, info="tcp a:1") for n in range(1, 401)]
    sent = _live_tcp(chunks, 0)
    assert len(sent) == web.LIVE_BYTES // web.LIVE_CHUNK and sent[-1]["seq"] == 400
    assert str(sent[-1]["hex"]).endswith(" …")
    assert [c["seq"] for c in _live_tcp(chunks, 399)] == [400]


def test_a_window_that_begins_inside_a_secret_hides_that_line() -> None:
    for start in (b"rer SECRET\r\n\r\n", b"orization: Bearer SECRET\r\nHost: x\r\n\r\n"):
        assert b"SECRET" not in http_view.Redactor()("tx", "a", start), start
    for plain in (ANSWER, b"hello\nworld\n", b'{"key": "temperature", "pin": 5}'):
        assert http_view.Redactor()("rx", "a", plain) == http_view.redact(plain)
    assert (
        http_view.redact(b'{"key": "temperature", "pin": 5}') == b'{"key": "temperature", "pin": 5}'
    )


def test_a_test_case_is_without_the_client() -> None:
    c = _blank({"kind": "tcp", "host": "192.168.1.5"})
    chunks = [Chunk(1.0, "tx", b"x", info=i) for i in ("GET /a · tcp 1.2.3.4:5", "tcp 1.2.3.4:5")]
    case = testcase.build(c, chunks, base_id=None, anonymised=True)
    assert [f["info"] for f in case["frames"]] == ["GET /a", ""]


@pytest.mark.parametrize(
    "text",
    [
        b"<SessionInfo><SID>0123456789abcdef</SID>",
        b'<u:NewPassword xmlns="x">hunter2</u:NewPassword>',
        b"apikey: hunter2\r\n",
        b"X-Plex-Token: hunter2\r\n",
        b"Private-Token: hunter2\r\n",
        b'{"password":123456789}',
        b'{"body":"{\\"password\\":\\"hunter2\\"}"}',
        b"data=user%3Dx%26password%3Dhunter2",
    ],
)
def test_more_shapes_of_a_secret_are_hidden(text: bytes) -> None:
    hidden = http_view.redact(text)
    assert len(hidden) == len(text) and b"*" in hidden
    for secret in (b"hunter2", b"0123456789abcdef", b"123456789"):
        assert secret not in hidden


def test_a_long_line_is_redacted_quickly() -> None:
    for start in (b"", b"<", b'"', b"x-"):
        data = start + b"a" * 16384
        began = time.perf_counter()
        assert http_view.redact(data) == data
        assert time.perf_counter() - began < 0.5, start


# one connection at a time (single_connection)


async def _echo_and_stay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """A device that does not close by itself, not even when the program has."""
    with contextlib.suppress(OSError):
        while data := await reader.read(1000):
            writer.write(data)
            await writer.drain()
        await asyncio.sleep(30)


async def _says(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, data: bytes) -> bool:
    writer.write(data)
    return await asyncio.wait_for(reader.read(1000), 2) == data


async def _until_free(proxy: TcpProxy) -> None:
    async with asyncio.timeout(1):
        while proxy.state()["connections"]:
            await asyncio.sleep(0.01)


async def test_a_second_connection_is_refused_and_the_first_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tcp, "PLACE_WAIT", 1)
    reached: list[int] = []

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reached.append(1)
        await _echo_and_stay(reader, writer)

    async with forwarder(device, single_connection=True, max_clients=5) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"one")
        idle = proxy.clients["10.0.0.9"] = tcp._Host("10.0.0.9", time.time(), 0)
        second, second_writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.sleep(0.1)
        assert proxy.stats.refused == 0 and await _says(reader, writer, b"meanwhile")
        assert await asyncio.wait_for(second.read(), 2) == b""
        assert seen.kinds() == ["client_connected", "client_refused"]
        assert proxy.stats.refused == 1 and proxy.state()["connections"] == 1
        assert proxy.clients["10.0.0.9"] is idle  # who is refused takes no one's place
        assert await _says(reader, writer, b"two") and reached == [1]
        second_writer.close()
        writer.close()


async def test_the_place_is_free_as_soon_as_the_program_closes() -> None:
    async with forwarder(_echo_and_stay, single_connection=True) as (proxy, seen):
        for _ in range(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
            assert await _says(reader, writer, b"hello")
            writer.close()
            await _until_free(proxy)
        assert "client_refused" not in seen.kinds()


async def test_another_host_may_follow_at_once() -> None:
    async with forwarder(_echo_and_stay, single_connection=True, max_clients=1) as (proxy, seen):
        now = asyncio.get_running_loop().time()
        proxy.clients["10.0.0.9"] = tcp._Host("10.0.0.9", time.time(), now)
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"hello")
        assert set(proxy.clients) == {"127.0.0.1"}
        gone = [p["address"] for kind, p in seen.events if kind == "client_disconnected"]
        assert gone == ["10.0.0.9"]
        writer.close()


async def test_a_device_that_is_gone_does_not_keep_the_place() -> None:
    async with forwarder(_serve, single_connection=True) as (proxy, seen):
        proxy.c = replace(proxy.c, host_port=1)
        for _ in range(2):
            with contextlib.suppress(OSError):
                await _ask(proxy.port)
            await _until_free(proxy)
        assert "tcp_down" in seen.kinds() and "client_refused" not in seen.kinds()


async def test_the_last_bytes_of_the_device_still_arrive() -> None:
    data = bytes(range(250)) * 800

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1)
        writer.write(data)
        writer.close()

    async with forwarder(device, single_connection=True) as (proxy, _seen):
        assert await _ask(proxy.port, b"x") == data
        await _until_free(proxy)


async def test_the_last_bytes_of_the_program_still_arrive() -> None:
    data = bytes(range(250)) * 800
    got: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(0.2)
        got.set_result(await reader.read())
        writer.close()

    async with forwarder(device, single_connection=True) as (proxy, _seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(data)
        writer.close()
        assert await asyncio.wait_for(got, 5) == data


async def test_the_place_is_free_only_once_the_device_side_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device that takes nothing more does not get a second connection beside the first."""
    monkeypatch.setattr(tcp, "CLOSE_TIMEOUT", 0.3)
    upstreams: list[asyncio.StreamWriter] = []
    connect = TcpProxy._connect

    async def large_buffer(self: TcpProxy) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        reader, upstream = await connect(self)
        upstream.transport.set_write_buffer_limits(high=10**8)  # all of it waits in the app
        upstreams.append(upstream)
        return reader, upstream

    async def deaf(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.transport.pause_reading()  # type: ignore[attr-defined]
        await asyncio.sleep(30)

    monkeypatch.setattr(TcpProxy, "_connect", large_buffer)
    async with forwarder(deaf, single_connection=True) as (proxy, _seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(bytes(8_000_000))
        await writer.drain()
        writer.close()
        async with asyncio.timeout(5):
            while not upstreams or not upstreams[0].is_closing():
                await asyncio.sleep(0.01)
        assert proxy.state()["connections"] == 1  # still sending
        await _until_free(proxy)
        await asyncio.sleep(0)
        assert upstreams[0].transport.get_write_buffer_size() == 0


async def test_a_program_that_connects_again_at_once_gets_through() -> None:
    async with forwarder(_echo_and_stay, single_connection=True) as (proxy, seen):
        for n in range(50):
            reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
            assert await _says(reader, writer, b"hello %d" % n)
            writer.close()
        assert "client_refused" not in seen.kinds() and proxy.stats.refused == 0


async def test_of_several_waiting_exactly_one_gets_the_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tcp, "PLACE_WAIT", 0.5)
    reached: list[int] = []

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reached.append(1)
        await _echo_and_stay(reader, writer)

    async def wait(port: int) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writers.append(writer)
        writer.write(b"early")  # sent while it waits
        try:
            return await reader.read(1000)
        except ConnectionError:  # refused with its bytes unread
            return b""

    writers: list[asyncio.StreamWriter] = []
    async with forwarder(device, single_connection=True) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"hello")
        waiting = [asyncio.create_task(wait(proxy.port)) for _ in range(3)]
        await asyncio.sleep(0.1)
        assert reached == [1] and proxy.stats.refused == 0
        writer.close()
        got = await asyncio.wait_for(asyncio.gather(*waiting), 3)
        assert sorted(got) == [b"", b"", b"early"] and reached == [1, 1]
        assert seen.kinds().count("client_refused") == proxy.stats.refused == 2
        for other in writers:
            other.close()


async def test_a_program_that_left_while_waiting_does_not_reach_the_device() -> None:
    reached: list[int] = []

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reached.append(1)
        await _echo_and_stay(reader, writer)

    async with forwarder(device, single_connection=True) as (proxy, _seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"hello")
        _reader, left = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.sleep(0.05)
        left.close()
        await asyncio.sleep(0.05)
        writer.close()
        await asyncio.sleep(0.2)
        assert reached == [1] and proxy.state()["connections"] == 0 and not proxy._greeting


@pytest.mark.parametrize("how", ["disconnect_host", "disconnect_clients", "stop"])
async def test_a_program_that_waits_for_the_place_can_be_ended(how: str) -> None:
    async with forwarder(_echo_and_stay, single_connection=True) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"hello")
        second, second_writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.sleep(0.1)
        assert len(proxy._greeting) == 1
        if how == "disconnect_host":
            proxy.disconnect_host("127.0.0.1")
        elif how == "disconnect_clients":
            proxy.disconnect_clients(keep="192.0.2.1")  # as maintenance does
        if how != "stop":
            await _until_free(proxy)
            await asyncio.sleep(0.05)
            assert proxy.state()["connections"] == 0 and proxy.stats.refused == 0
    assert not proxy._greeting and "client_refused" not in seen.kinds()
    with contextlib.suppress(ConnectionError):
        assert await asyncio.wait_for(second.read(), 1) == b""
    second_writer.close()
    writer.close()


async def test_waiting_programs_of_one_host_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tcp, "CONNECTIONS_PER_HOST", 2)
    async with forwarder(_echo_and_stay, single_connection=True) as (proxy, _seen):
        opened = [await asyncio.open_connection("127.0.0.1", proxy.port) for _ in range(3)]
        assert await asyncio.wait_for(opened[2][0].read(), 1) == b""
        assert proxy.stats.refused == 1 and len(proxy._greeting) == 1
        for _reader, writer in opened:
            writer.close()


async def test_a_device_that_takes_the_rest_late_gets_all_of_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect = TcpProxy._connect

    async def large_buffer(self: TcpProxy) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        reader, upstream = await connect(self)
        upstream.transport.set_write_buffer_limits(high=10**8)  # all of it waits in the app
        return reader, upstream

    size = 0
    ended = asyncio.Event()

    async def late(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal size
        writer.transport.pause_reading()  # type: ignore[attr-defined]
        await asyncio.sleep(0.5)
        writer.transport.resume_reading()  # type: ignore[attr-defined]
        while data := await reader.read(65536):
            size += len(data)
        writer.close()
        ended.set()

    errors: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, context: errors.append(context))
    monkeypatch.setattr(TcpProxy, "_connect", large_buffer)
    async with forwarder(late, single_connection=True) as (proxy, _seen):
        _reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        writer.write(bytes(8_000_000))
        writer.close()
        await asyncio.wait_for(ended.wait(), 5)
        await _until_free(proxy)
        assert size == 8_000_000 and errors == []


async def test_a_closing_that_fails_does_not_lose_the_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fails(*_args: object) -> None:
        raise RuntimeError("closing")

    asyncio.get_running_loop().set_exception_handler(lambda _loop, _context: None)
    monkeypatch.setattr(TcpProxy, "_forward", fails)
    monkeypatch.setattr(TcpProxy, "_wait_closed", fails)
    async with forwarder(_serve, single_connection=True) as (proxy, seen):
        proxy.c = replace(proxy.c, tls_app=True)  # as far as the closing is concerned

        async def greeted(*_args: object) -> bool:
            return True

        monkeypatch.setattr(proxy, "_greet", greeted)
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        await asyncio.wait_for(reader.read(), 2)
        writer.close()
        assert seen.kinds() == ["client_connected"] and proxy.state()["connections"] == 0
        assert not proxy.clients["127.0.0.1"].writers and not proxy.clients["127.0.0.1"].tasks


@pytest.mark.parametrize("single", [True, False])
async def test_with_one_place_a_host_that_closed_is_soon_no_client(single: bool) -> None:
    """The place is free at once: "1 / 1" for minutes would be wrong."""
    async with forwarder(_echo_and_stay, single_connection=single) as (proxy, seen):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
        assert await _says(reader, writer, b"hello")
        client = proxy.clients["127.0.0.1"]
        client.active -= tcp.IDLE_AFTER
        proxy.sweep()
        assert proxy.clients  # connected, however long ago it said something
        proxy.disconnect_host("127.0.0.1")
        await _until_free(proxy)
        client.active = asyncio.get_running_loop().time() - tcp.SWEEP + 5
        proxy.sweep()
        assert proxy.clients  # it may come back at once
        client.active -= 5
        proxy.sweep()
        assert bool(proxy.clients) is not single
        assert ("client_disconnected" in seen.kinds()) is single
        client.active -= tcp.IDLE_AFTER
        proxy.sweep()
        assert not proxy.clients and seen.kinds().count("client_disconnected") == 1
        writer.close()


@pytest.mark.parametrize("when", ["accepted", "let in"])
@pytest.mark.parametrize("single", [True, False])
async def test_a_connection_accepted_while_stopping_does_not_reach_the_device(
    single: bool, when: str
) -> None:
    reached: list[int] = []

    async def device(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reached.append(1)
        await _echo_and_stay(reader, writer)

    async with forwarder(device, single_connection=single) as (proxy, seen):
        asked: list[str] = []
        proxy.refuse = lambda host, _name: bool(asked.append(host))

        async def stop() -> None:
            seen.run.cancel()
            await asyncio.gather(seen.run, return_exceptions=True)

        async def let_in_late(*_args: Any) -> bool:
            await stop()
            return True

        async def accepted(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            if when == "accepted":  # its task has its first turn only after the stop
                await stop()
            else:  # the stop comes at the end of its handshake
                proxy.c = replace(proxy.c, tls_app=True)
                proxy._greet = let_in_late  # type: ignore[method-assign]
            await proxy._client(reader, writer)

        # a server of its own, so that the order is the same every time
        server = await asyncio.start_server(accepted, "127.0.0.1", 0)
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.write(b"hello")
        with contextlib.suppress(ConnectionError):
            assert await asyncio.wait_for(reader.read(), 2) == b""
        assert not reached and not proxy.clients and seen.events == []
        assert len(asked) == (when == "let in")
        writer.close()
        server.close()


async def test_a_forwarder_that_was_stopped_can_run_again() -> None:
    async with forwarder(_serve, single_connection=True) as (proxy, seen):
        seen.run.cancel()
        await asyncio.gather(seen.run, return_exceptions=True)
        assert not proxy.listening
        again = asyncio.create_task(proxy.run())
        try:
            async with asyncio.timeout(2):
                while not proxy.listening:
                    await asyncio.sleep(0.01)
            assert await _ask(proxy.port) == ANSWER
        finally:
            again.cancel()
            await asyncio.gather(again, return_exceptions=True)


def test_the_start_event_names_one_client_for_a_single_connection() -> None:
    c = _blank({"kind": "tcp", "host": "192.168.1.5", "max_clients": 5})
    assert tcp.loaded(c)["max_clients"] == 5
    assert tcp.loaded(replace(c, single_connection=True))["max_clients"] == 1
