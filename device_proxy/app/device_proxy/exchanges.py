"""The requests of a Modbus recording with their answers, for playing it back and comparing.

The frames are read by their shape (RTU by its CRC, else Modbus TCP), as pcap does: a file
may hold what went over a connection before its link was changed."""

from __future__ import annotations

from dataclasses import dataclass

from .modbus import answers, crc16
from .traceview import Entry, seconds


@dataclass
class Exchange:
    stamp: str  # when the request went out
    unit: int
    pdu: bytes
    answer: bytes | None = None  # the answer's PDU; None: there was none
    ms: float | None = None  # until the answer came


@dataclass
class _Frame:
    unit: int
    pdu: bytes
    tid: int | None  # None: RTU


def _frame(data: bytes) -> _Frame | None:
    if len(data) >= 4 and crc16(data[:-2]) == int.from_bytes(data[-2:], "little"):
        return _Frame(data[0], data[1:-2], None)
    length = int.from_bytes(data[4:6], "big")
    if len(data) >= 8 and data[2:4] == b"\0\0" and length == len(data) - 6:
        return _Frame(data[6], data[7:], int.from_bytes(data[:2], "big"))
    return None  # a broken answer: the request counts as not answered


def modbus(entries: list[Entry]) -> list[Exchange]:
    """In the order of the requests. Only lines that name a unit: those of a Modbus
    connection, not the bytes of a serial one."""
    found: list[Exchange] = []
    open_: dict[int | None, tuple[Exchange, float]] = {}  # tid → (request, sent)
    for e in entries:
        if e.kind not in ("rx", "tx") or not e.hex or "unit " not in e.info:
            continue
        frame = _frame(bytes.fromhex(e.hex.replace(" ", "")))
        if frame is None:
            continue
        if e.kind == "tx":
            exchange = Exchange(e.stamp, frame.unit, frame.pdu)
            found.append(exchange)
            open_[frame.tid] = exchange, seconds(e.stamp)
            continue
        asked = open_.get(frame.tid)
        if asked is None:
            continue
        exchange, sent = asked
        if frame.unit != exchange.unit or frame.pdu[0] & 0x7F != exchange.pdu[0]:
            continue
        if not answers(exchange.pdu, frame.pdu):
            continue
        del open_[frame.tid]
        exchange.answer = frame.pdu
        exchange.ms = max(0.0, (seconds(e.stamp) - sent) * 1000)
    return found
