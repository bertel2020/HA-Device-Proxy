from pathlib import Path

from device_proxy import traceview, zwave
from device_proxy.trace import Chunk

T = 1_800_000_000.0


def _frame(kind: int, function: int, *data: int) -> bytes:
    body = bytes([len(data) + 3, kind, function, *data])
    return b"\x01" + body + bytes([zwave.checksum(body)])


def test_frames_are_described() -> None:
    # node 12 reports its binary switch; the host switches node 5 and hears how it went
    report = _frame(0, 0x04, 0x00, 12, 3, 0x25, 0x03, 0xFF)
    send = _frame(0, 0x13, 5, 3, 0x25, 0x01, 0xFF, 0x25, 0x07)
    said = zwave.annotate(
        [
            (T, "rx", report),
            (T, "tx", b"\x06" + send),
            (T, "rx", b"\x06" + _frame(1, 0x13, 1)),
            (T, "rx", _frame(0, 0x13, 0x07, 0x01)),
            (T, "rx", _frame(1, 0xF2, 0x00)),
        ]
    )
    assert said == [
        "ApplicationCommand · node 12 · Binary Switch 0x03",
        "ACK; SendData · node 5 · Binary Switch 0x01",
        "ACK; SendData · accepted",
        "SendData · sent · no ACK",
        "function 0xF2 · response",
    ]


def test_pieces_noise_and_a_broken_checksum() -> None:
    frame = _frame(0, 0x60, 9)
    assert zwave.annotate([(T, "tx", frame[:3]), (T + 1, "tx", frame[3:])]) == [
        "",
        "RequestNodeInfo · node 9",
    ]
    # the other direction does not get in between; old pieces are given up
    assert zwave.annotate([(T, "tx", frame[:3]), (T + 9, "tx", frame)])[1].startswith("Request")
    broken = frame[:-1] + bytes([frame[-1] ^ 1])
    assert zwave.annotate([(T, "tx", broken)])[0] == "bad checksum"
    assert zwave.annotate([(T, "rx", b"\x99\x00" + _frame(1, 0x15, 1))])[0].startswith("GetVersion")
    assert zwave.annotate([(T, "open", b""), (T, "rx", b"\x15\x18")]) == ["", "NAK; CAN cancelled"]


def test_a_recording_shows_nodes_to_filter_for(tmp_path: Path) -> None:
    path = tmp_path / "stick-20270115-000000.log"
    report = _frame(0, 0x04, 0x00, 12, 2, 0x80, 0x03)
    chunks = [
        Chunk(T, "rx", report[:4]),
        Chunk(T + 1, "rx", report[4:]),
        Chunk(T + 2, "rx", b"\x15"),
    ]
    path.write_text("\n".join(c.line() for c in chunks) + "\n", encoding="utf-8")
    entries, cut = traceview.load(path)
    traceview.decode_zwave(entries)
    result = traceview.view(entries, traceview.Query(unit="12"), cut=cut)
    assert result["units"] == [12] and result["matched"] == 1
    assert traceview.view(entries, traceview.Query(faults=True))["matched"] == 1
    assert traceview.view(entries, traceview.Query(text="battery"))["matched"] == 1


def test_two_byte_node_ids_are_recognised() -> None:
    report = _frame(0, 0x04, 0x00, 0, 5, 3, 0x25, 0x03, 0xFF)
    send = _frame(0, 0x13, 0, 5, 3, 0x25, 0x01, 0xFF, 0x25, 0x07)
    update = _frame(0, 0x49, 0x84, 1, 4, 0)
    assert zwave.annotate([(T, "rx", update), (T, "rx", report), (T, "tx", send)]) == [
        "ApplicationUpdate · node 260 · status 0x84",
        "ApplicationCommand · node 5 · Binary Switch 0x03",
        "SendData · node 5 · Binary Switch 0x01",
    ]
    switch = _frame(0, 0x0B, 0x80, 2)
    assert zwave.annotate([(T, "tx", switch), (T, "tx", _frame(0, 0x60, 1, 4))])[1] == (
        "RequestNodeInfo · node 260"
    )


def test_a_false_start_holds_nothing_back_and_makes_up_nothing() -> None:
    frame = _frame(0, 0x60, 9)
    for tail in (b"\x01\xc8\x00\x22", b"\x01\x40\x07", b"\x01\xff"):
        said = zwave.annotate([(T, "tx", tail), (T + 0.5, "tx", frame)])
        assert said == ["", "RequestNodeInfo · node 9"]
    said = zwave.annotate([(T, "rx", b"\x31\x15\x18\x42" + _frame(1, 0x15, 1) + b"\x06")])
    assert said == ["GetVersion · response; ACK"]
