from pathlib import Path

from device_proxy import traceview
from device_proxy.trace import Chunk, Incident, write_incident

T = 1_800_000_000.0


def _incident(tmp_path: Path) -> Path:
    chunks = [
        Chunk(T, "tx", b"\x01\x03", info="unit 1 · FC03 · @100 ×2 · 192.168.1.5:5000"),
        Chunk(T + 1, "rx", b"\x01\x83", info="unit 1 · FC03 exception 02 · 192.168.1.5:5000"),
        Chunk(T + 3, "tx", b"AB", info="unit 12 · FC03 · @7 ×1 · 192.168.1.50:6000"),
    ]
    incident = Incident([(T + 2, "modbus_timeout")], chunks)
    return write_incident(tmp_path, "pump", incident, events=[(T + 2, "unit 1: no answer")])


def _kinds(result: dict[str, object]) -> list[str]:
    return [e["kind"] for e in result["entries"]]  # type: ignore[attr-defined]


def test_an_incident_is_one_timeline_with_its_trigger(tmp_path: Path) -> None:
    result = traceview.view(_incident(tmp_path), traceview.Query())
    assert _kinds(result) == ["tx", "rx", "trigger", "event", "tx"]
    assert result["clients"] == ["192.168.1.5", "192.168.1.50"]
    assert result["units"] == [1, 12]
    assert result["total"] == result["matched"] == 5


def test_search_and_filters(tmp_path: Path) -> None:
    path = _incident(tmp_path)

    def found(**ask: object) -> list[str]:
        return _kinds(traceview.view(path, traceview.Query(**ask)))  # type: ignore[arg-type]

    assert found(unit="1") == ["tx", "rx", "event"]  # not unit 12
    assert found(client="192.168.1.5") == ["tx", "rx"]  # not 192.168.1.50
    assert found(kind="rx") == ["rx"]
    assert found(kind="marks") == ["trigger", "event"]
    assert found(faults=True) == ["rx", "trigger", "event"]
    assert found(text="@7") == ["tx"]
    assert found(text="4142") == ["tx"]  # hex without spaces
    assert found(text="ab", kind="tx") == ["tx"]  # the bytes as text


def test_pages_and_history_events(tmp_path: Path, monkeypatch: object) -> None:
    monkeypatch.setattr(traceview, "PAGE", 10)  # type: ignore[attr-defined]
    path = tmp_path / "pump-20270115-000000.log"
    lines = [Chunk(T + i, "rx", bytes([i])).line() for i in range(25)]
    path.write_text("\n".join(lines) + "\n2027-01-15 09:00:00.000 RX 0", encoding="utf-8")
    result = traceview.view(path, traceview.Query())
    assert (result["start"], result["matched"], len(result["entries"])) == (15, 25, 10)
    assert traceview.view(path, traceview.Query(start=-5))["start"] == 0

    def event(ts: float) -> traceview.Entry:
        data = {"level": "warning", "message": "restarted"}
        return traceview.Entry(traceview.stamp_of(ts), "event", event=data)

    query = traceview.Query(extra=[event(T + 5.5), event(T - 100)], faults=True)
    result = traceview.view(path, query)
    assert result["matched"] == 1  # the one from within the file's time
