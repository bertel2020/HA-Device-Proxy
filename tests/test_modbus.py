import asyncio
import socket
import struct
from dataclasses import replace

import pytest

from device_proxy import exchanges, modbus, traceview
from device_proxy.modbus import ClientInfo, ModbusProxy, Scheduler, _Job, crc16, rtu_frame
from device_proxy.model import Connection, parse_unit_map
from device_proxy.trace import Chunk


async def _device(rtu: bool, ignore: set[int], connections: int = 1, late_first: bool = False):
    """A Modbus device on a TCP port that takes this many connections and answers slowly;
    holding register n holds n * 10. Requests for units in ignore get no answer; with
    late_first the first answer comes very late."""
    busy = asyncio.Semaphore(connections)
    late = [late_first]

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if busy.locked():
            writer.close()
            return
        async with busy:
            while True:
                try:
                    if rtu:
                        frame = await reader.readexactly(8)
                        unit, pdu = frame[0], frame[1:6]
                    else:
                        head = await reader.readexactly(7)
                        tid, _, length, unit = struct.unpack(">HHHB", head)
                        pdu = await reader.readexactly(length - 1)
                except asyncio.IncompleteReadError:
                    return
                if unit in ignore:
                    continue
                await asyncio.sleep(0.3 if late and late.pop() else 0.02)
                address, count = struct.unpack(">HH", pdu[1:5])
                body = bytes([3, count * 2]) + b"".join(
                    struct.pack(">H", (address + i) * 10) for i in range(count)
                )
                if rtu:
                    writer.write(rtu_frame(unit, body))
                else:
                    writer.write(struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body)
                await writer.drain()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


async def _read(port: int, tid: int, unit: int, address: int) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(struct.pack(">HHHBBHH", tid, 0, 6, unit, 3, address, 2))
    head = await reader.readexactly(7)
    got_tid, _, length, _ = struct.unpack(">HHHB", head)
    body = await reader.readexactly(length - 1)
    writer.close()
    assert got_tid == tid
    return body


def test_crc_of_a_known_frame() -> None:
    assert crc16(bytes.fromhex("010300000001")).to_bytes(2, "little") == bytes.fromhex("840a")


async def _run(link: str) -> None:
    device = await _device(link == "rtu_tcp", ignore={9})
    device_port = device.sockets[0].getsockname()[1]
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        link=link,
        host="127.0.0.1",
        host_port=device_port,
        max_clients=10,
        bind="127.0.0.1",
        request_timeout_ms=300,
        retries=0,
        unit_map="2=1",  # clients asking unit 2 reach unit 1
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    faults: list[tuple[str, str]] = []
    proxy.on_fault = lambda kind, text: faults.append((kind, text))
    task = asyncio.create_task(proxy.run())
    for _ in range(50):
        if proxy._server is not None:
            break
        await asyncio.sleep(0.02)
    assert proxy._server is not None
    port = proxy._server.sockets[0].getsockname()[1]

    # several clients at once over the device's single connection, each gets its own answer
    answers = await asyncio.gather(*(_read(port, 100 + n, 1 + n % 2, n) for n in range(6)))
    for n, body in enumerate(answers):
        assert body == bytes([3, 4]) + struct.pack(">HH", n * 10, (n + 1) * 10)
    # no answer from the device: a gateway exception, and the next request works again
    assert await _read(port, 7, 9, 0) == bytes([0x83, 0x0B])
    assert (await _read(port, 8, 1, 5))[2:4] == struct.pack(">H", 50)
    assert proxy.stats.answered == 7 and proxy.stats.timeouts == 1
    assert (proxy.stats.timed, proxy.stats.lost) == (7, 1)
    assert (proxy.units[1].answered, proxy.units[9].failed) == (7, 1)
    assert faults == [("modbus_timeout", "unit 9: no answer")]
    (fault,) = proxy.state()["fault_log"]
    assert (fault["unit"], fault["function"], fault["address"], fault["count"]) == (9, 3, 0, 2)
    assert (fault["error"], fault["waited_ms"], fault["attempts"]) == ("no answer", 300, 1)
    assert not fault["answered"] and not fault["fresh"] and not fault["known"]
    assert fault["last"] and not fault["outage"]
    assert fault["client"].startswith("127.0.0.1:") and fault["ts"] <= proxy.stats.last_error_at
    assert events.count("client_connected") == 8
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_modbus_tcp_device_for_several_clients() -> None:
    await _run("tcp")


async def test_modbus_rtu_over_tcp() -> None:
    await _run("rtu_tcp")


async def test_writes_are_refused_without_write_access() -> None:
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=1,
        bind="127.0.0.1",
        write_access="listed",
        write_clients="192.168.1.5",
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(struct.pack(">HHHBBHH", 1, 0, 6, 1, 6, 100, 7))  # write register 100 = 7
    assert await reader.readexactly(9) == struct.pack(">HHHB", 1, 0, 3, 1) + bytes([0x86, 1])
    writer.close()
    assert proxy.stats.blocked == 1 and proxy.stats.requests == 0
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_cache_answers_the_same_read_once() -> None:
    device = await _device(False, ignore=set())
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        max_clients=10,
        host_port=device.sockets[0].getsockname()[1],
        cache_ms=1000,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    answers = await asyncio.gather(*(_read(port, n, 1, 4) for n in range(5)))  # at once
    answers.append(await _read(port, 9, 1, 4))  # a moment later
    assert len(set(answers)) == 1
    assert proxy.stats.requests == 1 and proxy.stats.cached == 5
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_clients_take_turns() -> None:
    scheduler = Scheduler()
    loop = asyncio.get_running_loop()
    for key, n in [("busy", 1), ("busy", 2), ("busy", 3), ("other", 1)]:
        scheduler.put(key, _Job(n, b"", ClientInfo(key, 0), loop.create_future()))
    order = [(job.client.address, job.unit) for job in [await scheduler.get() for _ in range(4)]]
    assert order == [("busy", 1), ("other", 1), ("busy", 2), ("busy", 3)]


async def test_probe_finds_a_device_that_stops_answering() -> None:
    device = await _device(False, ignore={1})  # takes the connection, never answers unit 1
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        retries=0,
        host_port=device.sockets[0].getsockname()[1],
        request_timeout_ms=100,
        probe_seconds=5,
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    task = asyncio.create_task(proxy.run())  # quiet since the start: probes at once
    for _ in range(100):
        if proxy.reachable is False:
            break
        await asyncio.sleep(0.05)
    assert proxy.reachable is False and proxy.stats.probes == 1 and proxy.stats.requests == 0
    assert "modbus_down" in events
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


def test_unit_map() -> None:
    assert parse_unit_map("1=3, 2->5") == {1: 3, 2: 5}


async def test_several_connections_to_the_device() -> None:
    device = await _device(False, ignore=set(), connections=2)
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        max_clients=10,
        host_port=device.sockets[0].getsockname()[1],
        device_connections=2,
    )
    traced: list[Chunk] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, traced.append)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    answers = await asyncio.gather(*(_read(port, n, 1, n) for n in range(8)))
    assert [a[2:4] for a in answers] == [struct.pack(">H", n * 10) for n in range(8)]
    assert proxy.state()["links_open"] == 2 and proxy.stats.failed == 0
    # the recording of it says which connection each frame took, so the pairs come out right
    lines = "".join(
        f"2026-12-21 10:00:{n / 1000:06.3f} {ch.direction.upper()} {ch.data.hex(' ').upper()}"
        f" | {ch.info}\n"
        for n, ch in enumerate(traced)
    )
    assert "· link 1 ·" in lines and "· link 2 ·" in lines
    pairs = exchanges.modbus(traceview.parse(lines))
    assert len(pairs) == 8
    for x in pairs:
        assert x.answer is not None and x.answer[2:4] == struct.pack(
            ">H", int.from_bytes(x.pdu[1:3], "big") * 10
        )
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_request_answered_by_its_retry_is_not_lost() -> None:
    device = await _device(False, ignore=set(), connections=2, late_first=True)
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        request_timeout_ms=150,
        retries=1,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    assert (await _read(port, 1, 1, 5))[2:4] == struct.pack(">H", 50)
    assert (proxy.stats.timeouts, proxy.stats.timed, proxy.stats.lost) == (1, 1, 0)
    (fault,) = proxy.state()["fault_log"]
    assert fault["answered"] and fault["fresh"] and fault["attempts"] == 1
    assert fault["known"] and fault["last"] and proxy.stats.missed == 1
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_failing_request_does_not_stop_the_proxy() -> None:
    device = await _device(False, ignore=set())
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
    )
    failures = [RuntimeError("a bug")]

    def trace(chunk: object) -> None:
        if failures:
            raise failures.pop()

    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, trace)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    assert await _read(port, 1, 1, 0) == bytes([0x83, 0x0B])  # the bug: an exception ...
    assert (await _read(port, 2, 1, 3))[2:4] == struct.pack(">H", 30)  # ... and on it goes
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_late_rtu_answer_is_not_taken_for_the_next_one() -> None:
    device = await _device(True, ignore=set(), late_first=True)
    c = Connection(
        "Bus",
        "",
        0,
        kind="modbus",
        link="rtu_tcp",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        request_timeout_ms=100,
        retries=0,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    assert await _read(port, 1, 1, 0) == bytes([0x83, 0x0B])  # too late
    assert (await _read(port, 2, 1, 5))[2:6] == struct.pack(">HH", 50, 60)  # not its answer
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


def test_only_known_reads_pass_without_write_access() -> None:
    from device_proxy.modbus import is_write

    assert not is_write(bytes.fromhex("030000000a"))
    assert not is_write(bytes.fromhex("0800001234"))  # diagnostics: echo
    assert not is_write(bytes.fromhex("140e" + "06000100020001" * 2))  # read file record
    # a read with a write frame behind it (RTU passes the bytes on as they are)
    smuggled = (
        bytes.fromhex("0300000001") + bytes.fromhex("840a") + rtu_frame(1, b"\x06\x00\x64\xbe\xef")
    )
    assert is_write(smuggled)
    assert is_write(bytes.fromhex("0300000001ff"))
    assert not is_write(bytes.fromhex("2b0e0100"))  # read device identification
    assert is_write(bytes.fromhex("06000100ff"))
    assert is_write(bytes.fromhex("0800010000"))  # diagnostics: restart
    assert is_write(bytes.fromhex("41000100"))  # a vendor's own function
    assert is_write(bytes.fromhex("2b0d0000"))  # MEI type other than 14


def test_the_write_tool_builds_the_four_write_requests() -> None:
    import pytest

    from device_proxy.modbus import write_pdu

    assert write_pdu(5, 7, [1]).hex() == "050007ff00"
    assert write_pdu(5, 7, [0]).hex() == "0500070000"
    assert write_pdu(6, 40017, [300]).hex() == "069c51012c"
    assert write_pdu(15, 0, [1, 0, 1, 1, 0, 0, 0, 0, 1]).hex() == "0f00000009020d01"
    assert write_pdu(16, 2, [1, 65535]).hex() == "1000020002040001ffff"
    for bad in (
        (3, 0, [1]),
        (6, 0, [65536]),
        (5, 0, [2]),
        (6, 0, [1, 2]),
        (16, 65535, [1, 2]),
        (16, 0, []),
    ):
        with pytest.raises(ValueError):
            write_pdu(*bad)


def test_an_unusual_baud_rate_is_an_error_not_a_crash() -> None:
    import pytest

    from device_proxy.detect import configure

    with pytest.raises(OSError, match="baud rate 12345"):
        configure(0, 12345, 8, "n", 1)
    with pytest.raises(OSError, match="parity"):
        configure(0, 9600, 8, "m", 1)


async def test_clients_get_an_answer_at_once_while_the_device_is_not_reachable() -> None:
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    closed_port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()  # nothing listens here now
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        retries=3,
        host_port=closed_port,
        request_timeout_ms=100,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    for _ in range(3):  # the first request finds out, the others are turned away at once
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(struct.pack(">HHHBBHH", 1, 0, 6, 1, 3, 0, 1))
        assert await asyncio.wait_for(reader.readexactly(9), 2) == struct.pack(
            ">HHHB", 1, 0, 3, 1
        ) + bytes([0x83, 0x0A])
        writer.close()
    assert proxy.reachable is False and proxy.stats.failed == 3
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_a_termios_error_is_an_oserror(tmp_path: object) -> None:
    import os
    import tempfile

    import pytest

    from device_proxy.detect import configure

    with tempfile.TemporaryFile() as f, pytest.raises(OSError):  # not a tty
        configure(f.fileno(), 9600, 8, "n", 1)
    assert os.name == "posix"


def test_host_names_with_empty_or_long_labels_are_refused() -> None:
    import pytest

    from device_proxy.model import ValidationError

    for host in ("a..b", ".", "a.", "-a", "a" * 64 + ".de"):
        with pytest.raises(ValidationError):
            Connection("WR", "", 15020, kind="modbus", host=host, host_port=502).validate()
    for host in ("wr.local", "192.168.1.5", "a" * 63, "[fd00::1]"):
        Connection("WR", "", 15020, kind="modbus", host=host, host_port=502).validate()


async def test_kickolduser_keeps_the_limit() -> None:
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=9,
        max_clients=1,
        kickolduser=True,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    writers = []
    for _ in range(3):
        _reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writers.append(writer)
        await asyncio.sleep(0.05)
        assert len(proxy.clients) == 1
    for writer in writers:
        writer.close()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_device_identification_and_sunspec_are_read() -> None:
    from device_proxy.modbus import device_id, is_sunspec, sunspec_common

    answer = bytes([0x2B, 0x0E, 1, 1, 0, 0, 3])
    for object_id, text in ((0, b"SolarEdge"), (1, b"SE10K"), (2, b"0004.0019")):
        answer += bytes([object_id, len(text)]) + text
    assert device_id(answer) == {"vendor": "SolarEdge", "product": "SE10K", "revision": "0004.0019"}
    assert device_id(bytes([0xAB, 1])) == {}  # an exception
    assert device_id(answer[:12]) == {"vendor": "Sol"}  # cut short: what is there

    assert is_sunspec(b"\x03\x04SunS")
    assert not is_sunspec(b"\x03\x04\x00\x00\x00\x00") and not is_sunspec(None)

    def padded(text: bytes, regs: int) -> bytes:
        return text.ljust(regs * 2, b"\x00")

    regs = (
        struct.pack(">HH", 1, 66)
        + padded(b"Fronius", 16)
        + padded(b"Symo 10.0-3-M", 16)
        + padded(b"", 8)
        + padded(b"1.2.3", 8)
    )
    assert sunspec_common(bytes([3, len(regs)]) + regs) == {
        "vendor": "Fronius",
        "product": "Symo 10.0-3-M",
        "revision": "1.2.3",
    }
    assert sunspec_common(bytes([3, len(regs)]) + b"\x00\x02" + regs[2:]) == {}  # not model 1


async def test_maintenance_lets_one_host_in_only() -> None:
    import pytest

    device = await _device(False, ignore=set())
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        max_clients=10,
        bind="127.0.0.1",
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    task = asyncio.create_task(proxy.run())
    for _ in range(50):
        if proxy._server is not None:
            break
        await asyncio.sleep(0.02)
    assert proxy._server is not None
    port = proxy._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    await asyncio.sleep(0.05)
    proxy.only = "192.0.2.7"  # a service laptop: this host is out now
    assert proxy.disconnect_clients(keep="192.0.2.7") == 1
    assert await reader.read() == b""
    with pytest.raises((asyncio.IncompleteReadError, ConnectionError)):
        await _read(port, 1, 1, 0)
    assert events[-1] == "client_refused_exclusive"
    proxy.only = None
    assert (await _read(port, 2, 1, 1))[:2] == bytes([3, 4])
    writer.close()

    proxy.refuse = lambda host, _name: host == "127.0.0.1"
    with pytest.raises((asyncio.IncompleteReadError, ConnectionError)):
        await _read(port, 1, 1, 0)
    assert events[-1] == "client_refused_blocked"
    proxy.refuse = lambda _host, _name: False
    proxy.c = replace(proxy.c, remaddr="192.0.2.0/24")
    with pytest.raises((asyncio.IncompleteReadError, ConnectionError)):
        await _read(port, 1, 1, 0)
    assert events[-1] == "client_refused_network"
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


def test_write_ranges() -> None:
    import pytest

    from device_proxy.modbus import in_ranges, write_span, written_values
    from device_proxy.model import parse_ranges

    ranges = parse_ranges("40100-40120, 47000")
    assert ranges == [(40100, 40120), (47000, 47000)]
    for bad in ("40120-40100", "abc", "70000"):
        with pytest.raises(ValueError):
            parse_ranges(bad)
    six = struct.pack(">BHH", 6, 40110, 300)
    sixteen = struct.pack(">BHHB", 16, 40120, 2, 4) + struct.pack(">HH", 1, 2)
    assert write_span(six) == (40110, 1) and written_values(six) == [300]
    assert write_span(sixteen) == (40120, 2) and written_values(sixteen) == [1, 2]
    assert in_ranges(write_span(six), ranges)
    assert not in_ranges(write_span(sixteen), ranges)  # 40120 is in, 40121 is not
    assert not in_ranges(write_span(bytes([0x41, 1])), ranges)  # a vendor's own: unknown


async def test_a_write_outside_the_allowed_registers_is_refused() -> None:
    device = await _device(False, ignore=set())
    c = Connection(
        "Heat pump",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        bind="127.0.0.1",
        write_registers="100-110",
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    task = asyncio.create_task(proxy.run())
    for _ in range(50):
        if proxy._server is not None:
            break
        await asyncio.sleep(0.02)
    assert proxy._server is not None
    port = proxy._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(struct.pack(">HHHBBHH", 1, 0, 6, 1, 6, 200, 5))
    head = await reader.readexactly(7)
    body = await reader.readexactly(struct.unpack(">HHHB", head)[2] - 1)
    assert body == bytes([0x86, 0x02])
    assert events.count("write_blocked_register") == 1
    assert proxy.writes[-1]["result"] == "outside" and proxy.writes[-1]["address"] == 200
    writer.close()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_units_routed_to_another_connection() -> None:
    import pytest

    from device_proxy.model import AppConfig, ValidationError, parse_routes

    assert parse_routes("2=0000beef:1 3=0000cafe") == {2: ("0000beef", 1), 3: ("0000cafe", 3)}
    with pytest.raises(ValueError):
        parse_routes("2=meter")
    inverter, meter = await _device(False, ignore=set()), await _device(False, ignore=set())

    def connection(name: str, device: asyncio.Server, cid: str, **extra: object) -> Connection:
        return Connection(
            name,
            "",
            0,
            id=cid,
            kind="modbus",
            host="127.0.0.1",
            host_port=device.sockets[0].getsockname()[1],
            bind="127.0.0.1",
            **extra,  # type: ignore[arg-type]
        )

    b = connection("Meter", meter, "0000beef", write_access="none")
    a = connection("Gateway", inverter, "0000aaaa", unit_routes="2=0000beef:1")
    with pytest.raises(ValidationError):  # a route to a connection that is not there
        AppConfig(connections=(a,)).validate()
    proxy_b = ModbusProxy(b, "lan", lambda *a, **k: None, lambda ch: None)
    proxy_a = ModbusProxy(a, "lan", lambda *a, **k: None, lambda ch: None)
    proxy_a.router = {"0000beef": proxy_b}.get
    tasks = [asyncio.create_task(p.run()) for p in (proxy_a, proxy_b)]
    try:
        for _ in range(50):
            if proxy_a._server is not None and proxy_b._server is not None:
                break
            await asyncio.sleep(0.02)
        assert proxy_a._server is not None
        port = proxy_a._server.sockets[0].getsockname()[1]
        assert (await _read(port, 1, 2, 7))[2:4] == struct.pack(">H", 70)  # through B
        assert proxy_b.units[1].answered == 1 and 2 not in proxy_a.units
        assert (await _read(port, 2, 1, 3))[2:4] == struct.pack(">H", 30)  # A's own device
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(struct.pack(">HHHBBHH", 3, 0, 6, 2, 6, 1, 1))  # B allows no writes
        head = await reader.readexactly(7)
        assert await reader.readexactly(struct.unpack(">HHHB", head)[2] - 1) == bytes([0x86, 1])
        writer.close()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        inverter.close()
        meter.close()


def test_check_access_names_the_rule_that_decides() -> None:
    from device_proxy.modbus import check_access, write_pdu

    def modbus(**values: object) -> Connection:
        base = {"name": "PV", "port": 1502, "kind": "modbus", "host": "10.0.0.9", "id": "0000000a"}
        return Connection.from_dict({**base, **values})

    read = struct.pack(">BHH", 3, 40000, 2)
    write = write_pdu(6, 40100, [1])
    lan = "lan:192.168.1.0/24"
    pv = modbus()  # new: Home Assistant and the apps may write
    assert check_access(pv, lan, "192.168.1.50", 1, read, {}) == {
        "connect": True,
        "write": False,
        "allowed": True,
        "why": "read",
    }
    assert check_access(pv, lan, "192.168.1.50", 1, write, {})["why"] == "write_access"
    assert check_access(pv, lan, "172.30.32.5", 1, write, {})["allowed"] is True
    assert check_access(pv, lan, "10.9.9.9", 1, read, {}) == {"connect": False, "why": "network"}
    own = modbus(remaddr="10.9.9.0/24")
    assert check_access(own, lan, "192.168.1.50", 1, read, {})["why"] == "own_rule"
    local = modbus(bind="127.0.0.1")
    assert check_access(local, lan, "192.168.1.50", 1, read, {})["why"] == "bind"
    assert check_access(local, lan, "127.0.0.1", 1, read, {})["connect"] is True
    limited = modbus(write_access="all", write_registers="40000-40050")
    assert check_access(limited, lan, "192.168.1.50", 1, write, {})["why"] == "registers"
    listening = modbus(write_access="all", link="rtu_listen", device="/dev/ttyUSB0")
    assert check_access(listening, lan, "192.168.1.50", 1, write, {})["why"] == "listen_only"
    # a routed unit: the write must pass the other connection's rules too
    heat = modbus(name="WP", id="0000000b", write_access="none", port=1503, host="10.0.0.8")
    router = modbus(write_access="all", unit_routes="2=0000000b:1")
    result = check_access(router, lan, "192.168.1.50", 2, write, {"0000000b": heat})
    assert (result["allowed"], result["why"], result["by"], result["route"]) == (
        False,
        "write_access",
        "WP",
        "WP",
    )
    assert check_access(router, lan, "192.168.1.50", 1, write, {"0000000b": heat})["allowed"]
    assert check_access(router, lan, "192.168.1.50", 2, read, {})["why"] == "no_route"


async def test_a_host_name_that_does_not_resolve_or_hangs() -> None:
    """DNS away or slow: the clients get an exception within the time limit, the proxy goes
    on, and the state says what happened in words."""
    import socket
    import time
    from unittest import mock

    def unknown(*args: object, **kwargs: object) -> list[object]:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    def hanging(*args: object, **kwargs: object) -> list[object]:
        time.sleep(1.5)
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")

    for lookup in (unknown, hanging):
        c = Connection(
            "Inverter",
            "",
            0,
            kind="modbus",
            host="inverter.home",
            host_port=502,
            bind="127.0.0.1",
            request_timeout_ms=300,
            retries=0,
        )
        proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
        with mock.patch("socket.getaddrinfo", lookup):
            task = asyncio.create_task(proxy.run())
            async with asyncio.timeout(3):
                while proxy._server is None:
                    await asyncio.sleep(0.02)
            port = proxy._server.sockets[0].getsockname()[1]
            started = time.monotonic()
            async with asyncio.timeout(2):
                answer = await _read(port, 1, 1, 0)
            assert answer[0] == 0x83 and answer[1] in (0x0A, 0x0B)
            assert time.monotonic() - started < 1.0  # the time limit, not the lookup's
            assert not task.done() and proxy.reachable is False
            assert "inverter.home" in proxy.stats.last_error, proxy.stats.last_error
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_a_device_that_cannot_be_connected_keeps_turning_clients_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also after DOWN_AFTER failed connects: a client does not wait for another attempt."""
    monkeypatch.setattr(modbus, "FAIL_FAST", 0.2)
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    closed_port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    c = Connection(
        "Inverter", "", 0, kind="modbus", host="127.0.0.1", retries=0,
        host_port=closed_port, request_timeout_ms=100,
    )  # fmt: skip
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    path = proxy.paths[0]
    tries: list[int] = []
    opened = path.link.open

    async def counted(timeout: float) -> None:
        tries.append(1)
        await opened(timeout)

    monkeypatch.setattr(path.link, "open", counted)
    worker = asyncio.create_task(proxy._work(path))
    client = ClientInfo("192.0.2.1:5", 0)
    read = bytes([3, 0, 0, 0, 1])
    for _ in range(modbus.DOWN_AFTER):  # each after FAIL_FAST: tried again
        assert await proxy.request(1, read, client) == bytes([0x83, 0x0A])
        await asyncio.sleep(0.25)
    assert len(tries) == modbus.DOWN_AFTER
    assert await proxy.request(1, read, client) == bytes([0x83, 0x0A])
    assert await proxy.request(1, read, client) == bytes([0x83, 0x0A])
    assert len(tries) == modbus.DOWN_AFTER + 1  # the first after the pause, then at once
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)


async def test_a_write_of_the_write_tool_empties_the_cache() -> None:
    registers = {0: 111}

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while True:
            try:
                head = await reader.readexactly(7)
            except asyncio.IncompleteReadError:
                return
            tid, _, length, unit = struct.unpack(">HHHB", head)
            pdu = await reader.readexactly(length - 1)
            address, value = struct.unpack(">HH", pdu[1:5])
            if pdu[0] == 6:
                registers[address] = value
                body = pdu
            else:
                body = bytes([3, 2]) + struct.pack(">H", registers[address])
            writer.write(struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body)

    device = await asyncio.start_server(handle, "127.0.0.1", 0)
    c = Connection(
        "Inverter", "", 0, kind="modbus", host="127.0.0.1", cache_ms=10000,
        host_port=device.sockets[0].getsockname()[1],
    )  # fmt: skip
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    worker = asyncio.create_task(proxy._work(proxy.paths[0]))
    client = ClientInfo("192.0.2.1:5", 0)
    read = bytes([3, 0, 0, 0, 1])
    assert await proxy.request(1, read, client) == bytes([3, 2, 0, 111])
    await proxy.ask(1, modbus.write_pdu(6, 0, [222]))
    assert await proxy.request(1, read, client) == bytes([3, 2, 0, 222])  # not the cached 111
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)
    device.close()


async def test_a_client_that_stops_in_the_middle_of_a_request_frees_its_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(modbus, "BODY_TIMEOUT", 0.2)
    c = Connection(
        "Inverter", "", 0, kind="modbus", host="127.0.0.1", bind="127.0.0.1", max_clients=1,
        host_port=1,
    )  # fmt: skip
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(struct.pack(">HHHB", 1, 0, 6, 1))  # the header, then nothing
    while not proxy.clients:
        await asyncio.sleep(0.01)
    sock = next(iter(proxy.clients.values())).writer.get_extra_info("socket")
    assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
    assert await asyncio.wait_for(reader.read(), 2) == b""  # closed by the proxy
    assert not proxy.clients
    writer.close()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_connection_the_device_closed_is_closed_on_our_side_too() -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()  # the device ends an idle connection

    device = await asyncio.start_server(handle, "127.0.0.1", 0)
    link = modbus.TcpLink("127.0.0.1", device.sockets[0].getsockname()[1])
    await link.open(1)
    old = link._writer
    assert old is not None
    while link.is_open:
        await asyncio.sleep(0.01)
    await link.open(1)
    assert old.transport.is_closing()  # not left in CLOSE_WAIT
    await link.close()
    device.close()


async def test_a_client_waiting_for_the_same_read_stops_with_the_proxy() -> None:
    """With the cache on, B waits for A's read; cancelling both must end B too."""
    c = Connection("Inverter", "", 0, kind="modbus", host="127.0.0.1", host_port=1, cache_ms=1000)
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    read = bytes([3, 0, 0, 0, 1])
    a = asyncio.create_task(proxy.request(1, read, ClientInfo("192.0.2.1:1", 0)))
    await asyncio.sleep(0)
    b = asyncio.create_task(proxy.request(1, read, ClientInfo("192.0.2.2:1", 0)))
    await asyncio.sleep(0)
    a.cancel()
    b.cancel()
    await asyncio.wait([a, b], timeout=1)
    assert a.done() and b.done()


def test_registers_per_client() -> None:
    from device_proxy.modbus import (
        EXC_ADDRESS,
        EXC_FUNCTION,
        check_access,
        write_pdu,
        write_refusal,
    )

    base = Connection(
        "PV",
        "",
        1502,
        id="0000000a",
        kind="modbus",
        host="10.0.0.9",
        write_access="all",
        write_registers="100-110",
        write_rules="192.168.1.20 200-210\n192.168.1.30 none\n192.168.1.0/24 *\n127.0.0.1 300",
    )
    inside, charging, other = write_pdu(6, 105, [1]), write_pdu(6, 205, [1]), write_pdu(6, 999, [1])
    evcc = "192.168.1.20"
    assert write_refusal(base, evcc, False, charging) is None
    assert write_refusal(base, evcc, False, inside) == EXC_ADDRESS  # its line replaces the rest
    assert write_refusal(base, "192.168.1.30", False, charging) == EXC_ADDRESS  # none
    assert write_refusal(base, "192.168.1.99", False, other) is None  # the network: any
    assert write_refusal(base, "10.1.1.1", False, inside) is None  # no line: the registers
    assert write_refusal(base, "10.1.1.1", False, charging) == EXC_ADDRESS
    assert write_refusal(base, "10.1.1.2", True, write_pdu(6, 300, [1])) is None  # on this host
    # a line does not let anyone write
    listed = replace(base, write_access="listed", write_clients="10.1.1.1")
    assert write_refusal(listed, evcc, False, charging) == EXC_FUNCTION
    assert write_refusal(replace(base, write_access="none"), evcc, False, charging) == EXC_FUNCTION

    done = check_access(base, "all", evcc, 1, charging, {})
    assert (done["allowed"], done["rule"]) == (True, evcc)
    refused = check_access(base, "all", evcc, 1, inside, {})
    assert (refused["why"], refused["rule"]) == ("registers", evcc)
    assert "rule" not in check_access(base, "all", "10.1.1.1", 1, inside, {})


async def test_the_proxy_keeps_to_the_registers_of_each_client() -> None:
    from device_proxy.modbus import EXC_ADDRESS, write_pdu

    c = Connection(
        "PV",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=9,
        bind="127.0.0.1",
        write_access="all",
        write_rules="127.0.0.1 200-210",
    )
    proxy = ModbusProxy(c, "lan", lambda *a, **k: None, lambda chunk: None)
    asked: list[bytes] = []

    async def request(unit: int, pdu: bytes, client: ClientInfo) -> bytes:
        asked.append(pdu)
        return pdu

    proxy.request = request  # type: ignore[method-assign]
    await proxy._start_server()
    port = proxy._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    for tid, pdu in enumerate((write_pdu(6, 205, [1]), write_pdu(6, 105, [1])), 1):
        writer.write(struct.pack(">HHHB", tid, 0, len(pdu) + 1, 1) + pdu)
        head = await asyncio.wait_for(reader.readexactly(7), 2)
        answer = await reader.readexactly(head[5] - 1)
        if tid == 2:
            assert answer == bytes([0x86, EXC_ADDRESS])
    assert asked == [write_pdu(6, 205, [1])]
    assert [w["result"] for w in proxy.writes] == ["written", "outside"]
    writer.close()
    await proxy._shutdown()
    assert replace(c, write_rules="") != c


def test_write_rules_are_checked_and_need_no_restart() -> None:
    from device_proxy.model import ValidationError, parse_write_rules

    assert parse_write_rules("10.0.0.1 1-5 9\n\n10.0.0.0/8 *\n::1 none") == [
        ("10.0.0.1", [(1, 5), (9, 9)]),
        ("10.0.0.0/8", None),
        ("::1", []),
    ]
    new = {"name": "M", "port": 1502, "kind": "modbus", "host": "10.0.0.9"}
    for wrong in ("10.0.0.1", "nohost 1-5", "10.0.0.1 abc", "10.0.0.1 5-1"):
        with pytest.raises(ValidationError) as err:
            Connection.from_dict({**new, "write_rules": wrong})
        assert "write_rules" in err.value.errors
    c = Connection.from_dict(new)
    assert modbus.restart_key(c, "lan") == modbus.restart_key(
        replace(c, write_rules="10.0.0.1 *"), "lan"
    )


async def test_each_client_shows_its_share_and_its_wait() -> None:
    device = await _device(False, ignore=set())
    c = Connection(
        "Inverter", "", 0, kind="modbus", host="127.0.0.1", bind="127.0.0.1", max_clients=10,
        host_port=device.sockets[0].getsockname()[1], cache_ms=1000,
    )  # fmt: skip
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    first, second = ClientInfo("192.0.2.1:1", 0), ClientInfo("192.0.2.2:1", 0)
    read = bytes([3, 0, 0, 0, 1])
    other = bytes([3, 0, 1, 0, 1])
    await asyncio.gather(proxy.request(1, read, first), proxy.request(1, other, second))
    await proxy.request(1, read, first)  # from the cache: no time of the device, no wait
    assert first.requests == 2 and first.cached == 1 and second.cached == 0
    assert first.busy >= 0.02 and second.busy >= 0.02 and first.time_avg >= 0.02
    assert second.wait_avg >= 0.015 > first.wait_avg  # the second waited for the first
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_register_entities_find_a_device_that_is_back() -> None:
    """Clients drove the device "down" and left: the entities' read brings it back."""
    device = await _device(False, ignore=set())
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        bind="127.0.0.1",
        register_entities="1 3 10 uint16 none 1 - - Test\n1 3 11 uint16 none 1 - - Other",
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    proxy._entity_loop = asyncio.Event().wait  # the rounds by hand
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    proxy._down("no answer")
    await proxy._entity_round()
    assert proxy.reachable is True and events == ["modbus_down", "modbus_back"]
    assert proxy.entity_values == {"reg_1_3_10": 100, "reg_1_3_11": 110}
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_serial_adapter_that_comes_back_is_found(tmp_path: object, monkeypatch) -> None:
    """The USB adapter was missing (connecting failed): once the line opens again the state is
    unknown, and the first answer makes it reachable, with modbus_back."""
    import os
    import pty
    from pathlib import Path

    monkeypatch.setattr(modbus, "SERIAL_RETRY", 0.05)
    path = Path(str(tmp_path)) / "ttyFAKE"
    c = Connection(
        "Meter",
        str(path),
        0,
        kind="modbus",
        link="rtu",
        bind="127.0.0.1",
        register_entities="1 3 10 uint16 none 1 - - Test",
        request_timeout_ms=300,
        retries=0,
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    proxy._entity_loop = asyncio.Event().wait
    task = asyncio.create_task(proxy.run())
    while proxy.reachable is not False:
        await asyncio.sleep(0.01)
    assert proxy._down_on_connect and events == ["modbus_down"]

    master, slave = pty.openpty()
    path.symlink_to(os.ttyname(slave))
    buffer = bytearray()

    def readable() -> None:
        buffer.extend(os.read(master, 256))
        while len(buffer) >= 8:
            frame = bytes(buffer[:8])
            del buffer[:8]
            count = int.from_bytes(frame[4:6], "big")
            os.write(master, rtu_frame(frame[0], bytes([3, 2 * count]) + b"\x12\x34" * count))

    asyncio.get_running_loop().add_reader(master, readable)
    try:
        for _ in range(100):
            if proxy.paths[0].link.is_open:
                break
            await asyncio.sleep(0.02)
        assert proxy.reachable is None and not proxy._down_on_connect  # the line, not the device
        await proxy._entity_round()
        assert proxy.reachable is True and proxy.entity_values == {"reg_1_3_10": 0x1234}
        assert events == ["modbus_down", "modbus_back"]
    finally:
        asyncio.get_running_loop().remove_reader(master)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        os.close(master)
        os.close(slave)


def test_a_write_must_be_as_long_as_its_counts_say() -> None:
    """The register check only sees the head of a write: whatever stands behind it (a second
    RTU frame, more registers than counted) would reach the device unchecked."""
    from device_proxy.modbus import EXC_ADDRESS, EXC_VALUE, write_pdu, write_refusal, write_shape_ok

    c = Connection(
        "WP", "", 15020, kind="modbus", host="192.0.2.5", write_access="all", write_registers="16"
    )
    host = "192.168.1.9"
    allowed = struct.pack(">BHH", 6, 16, 1)
    assert write_refusal(c, host, False, allowed) is None
    smuggled = allowed + crc16(bytes([1]) + allowed).to_bytes(2, "little")
    smuggled += rtu_frame(1, struct.pack(">BHH", 6, 999, 0xBEEF))
    assert write_refusal(c, host, False, smuggled) == EXC_VALUE
    two = struct.pack(">BHHB", 16, 16, 1, 4) + b"\x00\x01\xbe\xef"  # count 1, two registers
    assert write_refusal(c, host, False, two) == EXC_VALUE
    assert write_refusal(c, host, False, write_pdu(16, 16, [7])) is None
    assert write_refusal(c, host, False, write_pdu(16, 16, [7, 8])) == EXC_ADDRESS
    # also without any register rule
    anyone = replace(c, write_registers="")
    assert write_refusal(anyone, host, False, smuggled) == EXC_VALUE
    assert write_refusal(anyone, host, False, write_pdu(15, 0, [1] * 9)) is None

    good = [
        write_pdu(5, 1, [1]),
        write_pdu(6, 1, [1]),
        write_pdu(15, 1, [1] * 1968),
        write_pdu(16, 1, [1] * 123),
        struct.pack(">BHHH", 22, 1, 0xFF00, 0x0001),
        struct.pack(">BHHHHB", 23, 0, 2, 10, 2, 4) + b"\x00\x01\x00\x02",
        bytes([0x41, 1, 2, 3]),  # a vendor's own: its shape is not known
    ]
    bad = [
        write_pdu(5, 1, [1]) + b"\x00",
        write_pdu(6, 1, [1])[:4],
        struct.pack(">BHHB", 15, 0, 9, 1) + b"\xff",  # 9 coils need 2 bytes
        struct.pack(">BHHB", 15, 0, 1969, 247) + bytes(247),
        struct.pack(">BHHB", 16, 0, 0, 0),
        struct.pack(">BHHB", 16, 0, 124, 248) + bytes(248),
        write_pdu(16, 1, [1, 2]) + b"\x00\x03",
        struct.pack(">BHHH", 22, 1, 0xFF00, 0x0001) + b"\x00",
        struct.pack(">BHHHHB", 23, 0, 2, 10, 2, 4) + b"\x00\x01",  # data missing
        struct.pack(">BHHHHB", 23, 0, 2, 10, 1, 4) + b"\x00\x01\x00\x02",  # 1 register, 4 bytes
    ]
    assert all(write_shape_ok(pdu) for pdu in good)
    assert not any(write_shape_ok(pdu) for pdu in bad)


async def test_a_write_with_something_behind_it_is_refused() -> None:
    device = await _device(False, ignore=set())
    c = Connection(
        "Heat pump",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        bind="127.0.0.1",
        write_access="all",
        write_registers="16",
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    port = proxy._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    pdu = struct.pack(">BHHB", 16, 16, 1, 4) + b"\x00\x01\xbe\xef"
    writer.write(struct.pack(">HHHB", 1, 0, len(pdu) + 1, 1) + pdu)
    head = await reader.readexactly(7)
    assert await reader.readexactly(struct.unpack(">HHHB", head)[2] - 1) == bytes([0x90, 0x03])
    assert proxy.writes[-1]["result"] == "blocked" and proxy.stats.blocked == 1
    writer.close()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_device_that_takes_connections_but_does_not_answer_goes_down() -> None:
    """Connecting failed once (the app started first); later the device takes connections but
    does not answer (the dongle awake, the inverter asleep): every request connects anew, and
    that must not count as an answer, or the device stays "reachable" for good."""
    device = await _device(False, ignore={1})
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        bind="127.0.0.1",
        request_timeout_ms=100,
        retries=0,
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    proxy._down("connection refused", connect=True)
    proxy._connect_failed_at = float("-inf")  # not just now: no fail fast
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    client = ClientInfo("192.168.1.5:5000", 0.0)
    for _ in range(modbus.DOWN_AFTER):
        answer = await proxy.request(1, bytes([3, 0, 10, 0, 1]), client)
        assert answer == bytes([0x83, modbus.EXC_TARGET])
    assert proxy.reachable is False
    assert events == ["modbus_down", "modbus_back", "modbus_down"]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


async def test_a_stopped_proxy_answers_whoever_waits() -> None:
    """A request routed from another connection or a scan waits for this proxy: when it stops
    (a restart), the waiting requests get an answer, and later ones get it at once."""
    device = await _device(False, ignore={1})
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        bind="127.0.0.1",
        request_timeout_ms=5000,
        retries=0,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    client = ClientInfo("192.168.1.5:5000", 0.0)
    pdu = bytes([3, 0, 10, 0, 1])
    running = asyncio.create_task(proxy.request(1, pdu, client))  # at the device
    waiting = asyncio.create_task(proxy.request(1, bytes([3, 0, 11, 0, 1]), client))  # queued
    await asyncio.sleep(0.2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    gone = bytes([0x83, modbus.EXC_PATH])
    assert await asyncio.wait_for(asyncio.gather(running, waiting), 1) == [gone, gone]
    assert await asyncio.wait_for(proxy.request(1, pdu, client), 1) == gone
    device.close()


def test_exception_answers_are_kept_by_request_and_bounded() -> None:
    c = Connection("Inverter", "", 0, kind="modbus", link="tcp", host="127.0.0.1", host_port=1)
    proxy = ModbusProxy(c, "lan", lambda *a, **k: None, lambda ch: None)
    client = ClientInfo("192.168.1.5:40000", 0)
    read = struct.pack(">BHH", 3, 37066, 4)
    for _ in range(3):
        proxy._log_exception(client, 2, read, bytes([0x83, 0x02]))
    proxy._log_exception(client, 2, struct.pack(">BHH", 6, 47000, 9), bytes([0x86, 0x03]))
    log = proxy.state()["exception_log"]
    assert [(e["unit"], e["function"], e["code"], e["address"], e["count"]) for e in log] == [
        (2, 3, 2, 37066, 4),
        (2, 6, 3, 47000, 1),
    ]
    assert log[0]["times"] == 3 and log[0]["name"] == "illegal data address"
    proxy._log_exception(client, 2, read, bytes([0x83, 0x02]))  # most recent again: last
    assert proxy.state()["exception_log"][-1]["times"] == 4
    for address in range(modbus.EXCEPTIONS_KEPT + 5):
        proxy._log_exception(client, 1, struct.pack(">BHH", 4, address, 1), bytes([0x84, 0x02]))
    log = proxy.state()["exception_log"]
    assert len(log) == modbus.EXCEPTIONS_KEPT and log[-1]["address"] == modbus.EXCEPTIONS_KEPT + 4


def _proxy() -> ModbusProxy:
    c = Connection("Inverter", "", 0, kind="modbus", link="tcp", host="127.0.0.1", host_port=1)
    return ModbusProxy(c, "lan", lambda *a, **k: None, lambda ch: None)


def _lose(proxy: ModbusProxy, client: ClientInfo, unit: int, address: int) -> None:
    proxy._error(modbus.NO_ANSWER)
    pdu, at = struct.pack(">BHH", 3, address, 1), proxy.stats.last_error_at
    proxy._log_fault(modbus._Fault(client, unit, pdu, modbus.NO_ANSWER, at, 3.0, 2, False), False)


def test_failed_requests_are_kept_bounded_the_last_one_last() -> None:
    proxy, client = _proxy(), ClientInfo("192.168.1.5:40000", 0)
    for address in range(modbus.FAULTS_KEPT + 5):
        _lose(proxy, client, 1, address)
    log = proxy.state()["fault_log"]
    assert len(log) == modbus.FAULTS_KEPT and log[-1]["address"] == modbus.FAULTS_KEPT + 4
    assert [f["last"] for f in log] == [False] * (modbus.FAULTS_KEPT - 1) + [True]
    assert proxy.stats.missed == 0 and all(f["outage"] for f in log)
    assert len(proxy.units[1].streak) == modbus.DOWN_AFTER  # a dead unit does not pile up


def test_an_error_without_a_request_has_no_details() -> None:
    proxy, client = _proxy(), ClientInfo("192.168.1.5:40000", 0)
    _lose(proxy, client, 1, 0)
    proxy._error(modbus.NO_ANSWER)  # the next request's first attempt, not over yet
    assert not any(f["last"] for f in proxy.state()["fault_log"])


def test_single_timeouts_count_by_request_and_the_probe_not_at_all() -> None:
    proxy, client = _proxy(), ClientInfo("192.168.1.5:40000", 0)
    for _ in range(4):
        _lose(proxy, client, 1, 0)
        proxy.units[1].streak.clear()  # answered in between
    _lose(proxy, proxy._probe, 7, 0)
    assert proxy.stats.missed == 4
    assert not any(f["outage"] for f in proxy.state()["fault_log"])


async def test_an_outage_is_no_pattern_of_timeouts() -> None:
    ignore: set[int] = set()
    device = await _device(False, ignore=ignore, connections=2)
    c = Connection(
        "Inverter",
        "",
        0,
        kind="modbus",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        request_timeout_ms=100,
        retries=1,
    )
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: None, lambda ch: None)
    task = asyncio.create_task(proxy.run())
    client = ClientInfo("192.168.1.5:40000", 0)

    async def ask(unit: int) -> bytes | None:
        return await proxy.request(unit, struct.pack(">BHH", 3, 5, 1), client)

    for unit in (1, 2):
        assert (await ask(unit))[0] == 3
    ignore.update({1, 2})  # connections are taken, but nobody answers
    for _ in range(4):
        await ask(1)
    ignore.clear()
    for unit in (1, 2):
        assert (await ask(unit))[0] == 3
    log = proxy.state()["fault_log"]
    assert len(log) == 4 and all(f["outage"] and f["known"] for f in log)
    assert not any(f["fresh"] for f in log)  # the proxy itself had closed the connection
    assert proxy.stats.missed == 0 and proxy.stats.timeouts == 8
    ignore.add(2)  # one unit goes away, the other goes on
    for _ in range(4):
        await ask(2)
        await ask(1)
    log = proxy.state()["fault_log"]
    assert proxy.reachable and all(f["outage"] for f in log[-4:]) and proxy.stats.missed == 0
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()


def test_changed_timing_is_noted_with_the_counters_of_then() -> None:
    c = Connection("Inverter", "", 0, kind="modbus", link="tcp", host="127.0.0.1", host_port=1)
    proxy = ModbusProxy(c, "lan", lambda *a, **k: None, lambda ch: None)
    proxy.stats.requests, proxy.stats.missed = 400, 14
    proxy.use(replace(c, name="Roof"))  # nothing to do with timeouts
    assert proxy.c.name == "Roof" and proxy.state()["tuned"] == {}
    for change in (
        {"request_timeout_ms": 6000},
        {"connect_delay_ms": 1000},
        {"retries": 2},
        {"cache_ms": 1000},
        {"unit_map": "2=1"},
        {"unit_routes": "3=0123abcd"},
    ):
        proxy.stats.tuned = {}
        proxy.use(replace(proxy.c, **change))
        tuned = proxy.state()["tuned"]
        assert (tuned["requests"], tuned["missed"]) == (400, 14) and tuned["at"]


def test_trouble_marked_as_seen_counts_again_from_there() -> None:
    c = Connection("Inverter", "", 0, kind="modbus", link="tcp", host="127.0.0.1", host_port=1)
    proxy = ModbusProxy(c, "lan", lambda *a, **k: None, lambda ch: None)
    s = proxy.stats
    s.requests, s.exceptions, s.timeouts = 400, 20, 3
    unit = proxy.units.setdefault(2, modbus.UnitStats(failed=5))
    proxy._error("[Errno 111] Connect call failed")
    first = s.last_error_at
    assert proxy.state()["seen"] == {}
    proxy.acknowledge("counters")
    proxy.acknowledge("last_error")
    seen = proxy.state()["seen"]
    assert (seen["exceptions"], seen["timeouts"], seen["errors"]) == (20, 3, 0)
    assert seen["requests"] == 400  # the tips' shares count from here too
    assert proxy.state()["units"][0]["failed_seen"] == 5  # the table's column too
    unit.failed += 1
    assert proxy.state()["units"][0]["failed"] == 6
    assert seen["counters_at"] and seen["last_error_at"] == first
    s.exceptions += 1  # the panel shows 21 - 20; the totals stay
    assert proxy.state()["exceptions"] == 21
    s.last_error_at = first + 1  # a newer error: shown again
    assert proxy.state()["last_error_at"] > proxy.state()["seen"]["last_error_at"]
    with pytest.raises(ValueError):
        proxy.acknowledge("everything")


def test_reads_a_cache_would_answer_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    c = Connection("Inverter", "", 0, kind="modbus", link="tcp", host="127.0.0.1", host_port=1)
    proxy = ModbusProxy(c, "lan", lambda *a, **k: None, lambda ch: None)
    ha, evcc = ClientInfo("10.0.0.2:1", 0), ClientInfo("10.0.0.3:1", 0)
    read, other = struct.pack(">BHH", 3, 100, 2), struct.pack(">BHH", 3, 200, 2)
    now = [1000.0]
    monkeypatch.setattr(modbus.time, "monotonic", lambda: now[0])
    proxy._note_shared(1, read, ha)
    proxy._note_shared(1, read, ha)  # the same client again: a cache does not help it
    proxy._note_shared(1, other, evcc)  # other registers
    proxy._note_shared(2, read, evcc)  # another unit
    assert proxy.stats.shared == 0
    proxy._note_shared(1, read, evcc)  # the same read by another client at once
    now[0] += modbus.SHARED_WINDOW + 0.1
    proxy._note_shared(1, read, ha)  # too late for a cache of a second
    assert proxy.state()["shared"] == 1


async def test_a_broadcast_is_no_answer_of_the_device() -> None:
    """Unit 0 on RTU: nobody answers, so it says nothing about the device. A dead device on
    a bus where a client sends broadcasts (e.g. to set the time) stays down, without a
    modbus_back after every broadcast."""
    device = await _device(True, ignore={0, 1})
    c = Connection(
        "Bus",
        "",
        0,
        kind="modbus",
        link="rtu_tcp",
        host="127.0.0.1",
        bind="127.0.0.1",
        host_port=device.sockets[0].getsockname()[1],
        request_timeout_ms=100,
        retries=0,
    )
    events: list[str] = []
    proxy = ModbusProxy(c, "lan", lambda level, kind, **p: events.append(kind), lambda ch: None)
    task = asyncio.create_task(proxy.run())
    while proxy._server is None:
        await asyncio.sleep(0.01)
    client = ClientInfo("192.168.1.5:5000", 0.0)
    for _ in range(modbus.DOWN_AFTER):
        await proxy.request(1, bytes([3, 0, 10, 0, 1]), client)
    assert proxy.reachable is False and events == ["modbus_down"]
    answered = proxy.stats.answered
    assert await proxy.request(0, bytes([6, 0, 1, 0, 5]), client) is None
    assert proxy.reachable is False and events == ["modbus_down"]
    assert proxy.stats.answered == answered
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    device.close()
