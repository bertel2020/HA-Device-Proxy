"""The requests of a Modbus recording with their answers, for playing it back and comparing.

The frames are read by their shape (RTU by its CRC, or Modbus TCP): a file may hold what went
over a connection before its link was changed. The unit the line names decides between the two,
as a frame of the one kind can look like the other by chance."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .modbus import answers, crc16
from .traceview import Entry, seconds

UNIT = re.compile(r"\bunit (\d{1,5})\b")
# which of several connections to the device a frame went over
LINK = re.compile(r" · link (\d+)(?= · |$)")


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


def _frame(data: bytes, unit: int) -> _Frame | None:
    """None: a broken answer, so the request counts as not answered."""
    found: list[_Frame] = []
    if len(data) >= 4 and crc16(data[:-2]) == int.from_bytes(data[-2:], "little"):
        found.append(_Frame(data[0], data[1:-2], None))
    length = int.from_bytes(data[4:6], "big")
    if len(data) >= 8 and data[2:4] == b"\0\0" and length == len(data) - 6:
        found.append(_Frame(data[6], data[7:], int.from_bytes(data[:2], "big")))
    return next((f for f in found if f.unit == unit), None)


def modbus(entries: list[Entry]) -> list[Exchange]:
    """In the order of the requests. Only lines that name a unit: those of a Modbus
    connection, not the bytes of a serial one."""
    found: list[Exchange] = []
    untold: set[int] = set()  # id() of those whose answer cannot be told: left out at the end
    # the request waiting on each connection to the device, by its tid and unit (which also
    # tells concurrent ones apart in recordings that do not name the connection)
    open_: dict[tuple[str, int | None, int], tuple[Exchange, float]] = {}
    for e in entries:
        named = UNIT.search(e.info)
        if e.kind not in ("rx", "tx") or not e.hex or not named:
            continue
        frame = _frame(bytes.fromhex(e.hex.replace(" ", "")), int(named.group(1)))
        if frame is None:
            continue
        link = m.group(1) if (m := LINK.search(e.info)) else ""
        key = link, frame.tid, frame.unit
        if e.kind == "tx":
            # over TCP a retry has a new tid: the same one, still open and on no named
            # connection, is another connection's, and whose answer is whose cannot be told
            if frame.tid is not None and not link and key in open_:
                untold.add(id(open_.pop(key)[0]))
                continue
            exchange = Exchange(e.stamp, frame.unit, frame.pdu)
            found.append(exchange)
            open_[key] = exchange, seconds(e.stamp)
            continue
        asked = open_.get(key)
        if asked is None:
            continue
        exchange, sent = asked
        if frame.pdu[0] & 0x7F != exchange.pdu[0] or not answers(exchange.pdu, frame.pdu):
            continue
        del open_[key]
        exchange.answer = frame.pdu
        exchange.ms = max(0.0, (seconds(e.stamp) - sent) * 1000)
    return [x for x in found if id(x) not in untold]
