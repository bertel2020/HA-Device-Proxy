"""What differs between two Modbus recordings."""

from __future__ import annotations

from device_proxy.compare import compare
from device_proxy.exchanges import Exchange

READ = bytes.fromhex("0300100002")  # two holding registers at 16
OK = bytes.fromhex("030400010002")


def x(answer: bytes | None, ms: float = 10, pdu: bytes = READ, unit: int = 1) -> Exchange:
    return Exchange("2026-12-21 10:00:00.000", unit, pdu, answer, None if answer is None else ms)


def test_the_same_behaviour_is_no_difference() -> None:
    found = compare([x(OK), x(OK)], [x(OK, ms=15)])
    assert (found["rows"], found["same"]) == ([], 1)


def test_what_changed_comes_weightiest_first() -> None:
    coils = bytes.fromhex("0100000002")
    before = [x(OK), x(OK, unit=2), x(OK, unit=3), x(b"\x01\x01\x01", pdu=coils), x(OK, unit=5)]
    now = [
        x(bytes.fromhex("030400010009")),
        x(None, unit=2),
        x(b"\x83\x02", unit=3),
        x(b"\x01\x01\x03", pdu=coils),
        x(OK, unit=6),
    ]
    rows = compare(before, now)["rows"]
    assert [(r["unit"], r["what"]) for r in rows] == [
        (2, ["silent"]),
        (3, ["exception"]),
        (6, ["new"]),
        (5, ["gone"]),
        (1, ["values"]),
        (1, ["values"]),
    ]
    changed = sorted(r["values"] for r in rows if r["what"] == ["values"])
    assert changed == [[[1, 0, 1]], [[17, 2, 9]]]


def test_slower_needs_twice_the_time_and_20_ms() -> None:
    assert compare([x(OK, ms=5)], [x(OK, ms=15)])["rows"] == []
    assert compare([x(OK, ms=30)], [x(OK, ms=90)])["rows"][0]["what"] == ["slower"]
    assert compare([x(OK, ms=100)], [x(OK, ms=150)])["rows"] == []
