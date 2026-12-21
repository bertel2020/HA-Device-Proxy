"""A Modbus recording played back as a device."""

from __future__ import annotations

import asyncio
import struct

import pytest

from device_proxy import exchanges, traceview
from device_proxy.modbus import rtu_frame
from device_proxy.replay import Replay

READ = bytes.fromhex("0300000002")  # two holding registers at 0


def tcp(tid: int, unit: int, pdu: bytes) -> str:
    return (struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu).hex(" ").upper()


def line(second: str, kind: str, data: str, info: str = "unit 1 read") -> str:
    return f"2026-12-21 10:00:{second} {kind} {data} | {info}\n"


def recorded() -> list[traceview.Entry]:
    return traceview.parse(
        line("00.000", "TX", tcp(1, 1, READ))
        + line("00.020", "RX", tcp(1, 1, bytes.fromhex("030400010002")))
        + line("01.000", "TX", tcp(2, 1, READ))
        + line("01.050", "RX", tcp(2, 1, bytes.fromhex("030400030004")))
        + line("02.000", "TX", tcp(3, 1, READ))  # never answered
        + line("03.000", "TX", rtu_frame(2, READ).hex(" ").upper(), "unit 2 read")
        + line("03.010", "RX", rtu_frame(2, b"\x83\x02").hex(" ").upper(), "unit 2 exception")
    )


def test_requests_are_paired_with_their_answers() -> None:
    found = exchanges.modbus(recorded())
    assert [(x.unit, x.answer) for x in found] == [
        (1, bytes.fromhex("030400010002")),
        (1, bytes.fromhex("030400030004")),
        (1, None),
        (2, b"\x83\x02"),
    ]
    assert found[1].ms == pytest.approx(50, abs=1)


def test_the_bytes_of_a_serial_connection_are_no_requests() -> None:
    assert not exchanges.modbus(traceview.parse(line("00.000", "TX", tcp(1, 1, READ), "")))


def test_answers_come_in_their_order_and_start_again() -> None:
    replay = Replay(exchanges.modbus(recorded()), faults=True)
    got = [replay.answer(1, READ)[0] for _ in range(4)]
    first, second = bytes.fromhex("030400010002"), bytes.fromhex("030400030004")
    assert got == [first, second, None, first]

    replay = Replay(exchanges.modbus(recorded()), faults=False)
    assert [replay.answer(1, READ) for _ in range(3)] == [(first, 0), (second, 0), (first, 0)]


def test_what_was_not_recorded() -> None:
    replay = Replay(exchanges.modbus(recorded()), faults=False)
    write = bytes.fromhex("0600010005")
    assert replay.answer(1, write)[0] == write  # acknowledged, nothing is written anywhere
    assert replay.answer(1, bytes.fromhex("0300100001"))[0] == b"\x83\x02"
    assert replay.answer(9, READ)[0] == b"\x83\x0b"
    assert replay.unknown == 3


async def test_over_tcp() -> None:
    replay = Replay(exchanges.modbus(recorded()), faults=False)
    await replay.start(0)
    assert replay._server is not None
    port = replay._server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(struct.pack(">HHHB", 77, 0, len(READ) + 1, 1) + READ)
    head = await reader.readexactly(7)
    assert struct.unpack(">HHHB", head) == (77, 0, 7, 1)
    assert await reader.readexactly(6) == bytes.fromhex("030400010002")
    await replay.stop()
    assert await reader.read() == b""
    writer.close()
