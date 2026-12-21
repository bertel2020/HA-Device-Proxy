"""Two Modbus recordings side by side: what is different in this one compared with another,
e.g. one from a day when everything worked.

Requests are matched by unit and PDU. What counts, the weightiest first: answers that no
longer come, new exceptions, requests only one file has, slower answers, other values."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from .exchanges import Exchange
from .modbus import describe

ROWS_MAX = 300  # differences handed out
SLOWER = 2.0  # times the median answer time ...
SLOWER_BY = 20.0  # ... and at least this many ms more
SHARE = 0.1  # the share of unanswered or refused requests that counts as a change
ORDER = ("silent", "exception", "new", "gone", "slower", "values")
REGISTERS = 8  # changed values shown per request


@dataclass
class _Side:
    asked: int = 0
    silent: int = 0
    exceptions: dict[int, int] = field(default_factory=dict)  # code → times
    times: list[float] = field(default_factory=list)
    values: bytes | None = None  # the last good answer

    def add(self, x: Exchange) -> None:
        self.asked += 1
        if x.answer is None:
            self.silent += 1
            return
        if x.ms is not None:
            self.times.append(x.ms)
        if x.answer[0] & 0x80:
            code = x.answer[1] if len(x.answer) > 1 else 0
            self.exceptions[code] = self.exceptions.get(code, 0) + 1
        else:
            self.values = x.answer

    @property
    def median(self) -> float | None:
        return round(statistics.median(self.times), 1) if self.times else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "asked": self.asked,
            "silent": self.silent,
            "exceptions": {str(k): v for k, v in sorted(self.exceptions.items())},
            "ms": self.median,
        }


def _sides(exchanges: list[Exchange]) -> dict[tuple[int, bytes], _Side]:
    sides: dict[tuple[int, bytes], _Side] = {}
    for x in exchanges:
        sides.setdefault((x.unit, x.pdu), _Side()).add(x)
    return sides


def _changed_values(pdu: bytes, old: bytes, new: bytes) -> list[list[int]]:
    """[address, before, now] of the registers or coils that differ; reads only."""
    function = pdu[0]
    if function not in (1, 2, 3, 4) or len(pdu) < 5:
        return []
    address, count = int.from_bytes(pdu[1:3], "big"), int.from_bytes(pdu[3:5], "big")
    if function in (3, 4):
        a, b = (
            [int.from_bytes(d[i : i + 2], "big") for i in range(2, len(d) - 1, 2)]
            for d in (old, new)
        )
    else:
        a, b = ([byte >> bit & 1 for byte in d[2:] for bit in range(8)][:count] for d in (old, new))
    return [[address + i, x, y] for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y]


def _what(old: _Side, new: _Side) -> list[str]:
    found: list[str] = []
    if new.silent / new.asked - old.silent / old.asked > SHARE:
        found.append("silent")
    refused_old = sum(old.exceptions.values()) / old.asked
    refused_new = sum(new.exceptions.values()) / new.asked
    if set(new.exceptions) - set(old.exceptions) or refused_new - refused_old > SHARE:
        found.append("exception")
    before, now = old.median, new.median
    if (
        before is not None
        and now is not None
        and now > before * SLOWER
        and now - before > SLOWER_BY
    ):
        found.append("slower")
    return found


def _total(exchanges: list[Exchange]) -> dict[str, Any]:
    side = _Side()
    for x in exchanges:
        side.add(x)
    return side.to_dict() | {
        "from": exchanges[0].stamp if exchanges else "",
        "to": exchanges[-1].stamp if exchanges else "",
    }


def compare(before: list[Exchange], now: list[Exchange]) -> dict[str, Any]:
    old, new = _sides(before), _sides(now)
    rows: list[dict[str, Any]] = []
    for key in old.keys() | new.keys():
        unit, pdu = key
        a, b = old.get(key), new.get(key)
        values: list[list[int]] = []
        if a is None:
            what = ["new"]
        elif b is None:
            what = ["gone"]
        else:
            what = _what(a, b)
            if a.values is not None and b.values is not None and a.values != b.values:
                values = _changed_values(pdu, a.values, b.values)
                what.append("values")
        if not what:
            continue
        rows.append(
            {
                "unit": unit,
                "request": describe(unit, pdu, request=True),
                "what": what,
                "before": a.to_dict() if a else None,
                "now": b.to_dict() if b else None,
                "values": values[:REGISTERS],
                "more": max(0, len(values) - REGISTERS),
            }
        )
    rows.sort(key=lambda r: (ORDER.index(r["what"][0]), r["unit"], r["request"]))
    return {
        "before": _total(before),
        "now": _total(now),
        "same": len(old.keys() | new.keys()) - len(rows),
        "rows": rows[:ROWS_MAX],
        "cut": max(0, len(rows) - ROWS_MAX),
    }
