import os
import re
import time
from pathlib import Path

import pytest

from device_proxy import testcase
from device_proxy.config import blocks
from device_proxy.devices import scan
from device_proxy.model import AppConfig, Connection
from device_proxy.trace import (
    Chunk,
    IncidentBuffer,
    Recorder,
    TraceHub,
    TraceTail,
    recording_stem,
    write_incident,
)

NOW = time.time()
STAMP = time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(NOW)).encode()
TRACE = (
    STAMP
    + b" OPEN (ipv4,127.0.0.1,40000)\n"
    + STAMP
    + b" term 1b 1b 1b 1b 01 01 01 01 |........|\n"
    + STAMP
    + b" term 76 05                   |v.|\n"
    + STAMP
    + b" tcp  70 69 6e 67             |ping|\n"
    + STAMP
    + b" term 1b"  # not complete yet
)


def test_trace_is_read_along_and_recorded(tmp_path: Path) -> None:
    path = tmp_path / "c_0000000a.trace"
    path.write_bytes(TRACE)
    tail = TraceTail(path)
    chunks = tail.read(now=NOW)
    assert [(c.direction, c.data) for c in chunks] == [
        ("open", b""),
        ("rx", bytes.fromhex("1b1b1b1b010101017605")),
        ("tx", b"ping"),
    ]
    with path.open("ab") as f:
        f.write(b" 1b |.|\n")
    assert [c.data for c in tail.read(now=NOW)] == [b"\x1b\x1b"]

    folder = tmp_path / "trace"
    mtimes = iter(range(1000, 1100, 10))
    times = iter(range(1_794_000_000, 1_794_000_100, 10))
    recorder = Recorder(folder, "ehz", max_bytes=40, keep=2, clock=lambda: float(next(times)))
    for _ in range(4):
        assert recorder.write(chunks, "rx")
        os.utime(recorder.files()[-1], (0, next(mtimes)))
    # every write passes 40 bytes here, so each begins a file; the newest and 2 older ones stay
    names = [p.name for p in recorder.files()]
    assert len(names) == 3 and all(re.fullmatch(r"ehz-\d{8}-\d{6}\.log", n) for n in names)
    assert names == sorted(names)
    newest = (folder / names[-1]).read_text()
    assert " RX 1B 1B 1B 1B 01 01 01 01 76 05" in newest and " TX " not in newest


def test_switching_the_recording_does_not_touch_ser2net() -> None:
    c = Connection("eHZ", "/dev/ttyUSB0", 3335, id="0000000a")
    on = Connection("eHZ", "/dev/ttyUSB0", 3335, id="0000000a", trace="both")
    assert blocks(AppConfig(connections=(c,))) == blocks(AppConfig(connections=(on,)))
    assert (
        "trace-both: /dev/shm/ser2net-trace/c_0000000a.trace"
        in blocks(AppConfig(connections=(c,)))["c_0000000a"]
    )


def test_devices_with_and_without_serial_number(tmp_path: Path) -> None:
    dev, sys = tmp_path / "dev", tmp_path / "sys"
    for tty, serial, port in (
        ("ttyUSB0", "A10K3QF2", "1.2"),
        ("ttyUSB1", "", "1.3"),
        ("ttyUSB2", "", "1.4"),
    ):
        (dev / tty).parent.mkdir(parents=True, exist_ok=True)
        (dev / tty).write_text("")
        usb = sys / "devices" / "usb1" / port
        node = usb / f"{port}:1.0" / tty
        node.mkdir(parents=True)
        (usb / "idVendor").write_text("0403" if serial else "1a86")
        (usb / "idProduct").write_text("6001" if serial else "7523")
        if serial:
            (usb / "serial").write_text(serial)
        driver = sys / "bus" / "drivers" / ("ftdi_sio" if serial else "ch341-uart")
        driver.mkdir(parents=True, exist_ok=True)
        (node / "driver").symlink_to(driver)
        tty_class = sys / "class" / "tty" / tty
        tty_class.mkdir(parents=True)
        (tty_class / "device").symlink_to(node)
        by = dev / "serial" / "by-path"
        by.mkdir(parents=True, exist_ok=True)
        (by / f"usb-0:{port}:1.0-port0").symlink_to(dev / tty)
    by_id = dev / "serial" / "by-id"
    by_id.mkdir()
    (by_id / "usb-FTDI_FT232R_A10K3QF2-if00-port0").symlink_to(dev / "ttyUSB0")
    found = {Path(d.tty).name: d for d in scan(dev, sys)}
    assert found["ttyUSB0"].ftdi and not found["ttyUSB0"].ambiguous
    assert found["ttyUSB0"].stable.endswith("by-id/usb-FTDI_FT232R_A10K3QF2-if00-port0")
    assert found["ttyUSB1"].ambiguous and found["ttyUSB2"].ambiguous
    assert found["ttyUSB1"].stable.endswith("by-path/usb-0:1.3:1.0-port0")


async def test_poll_reads_in_a_thread_and_updates_state_in_the_loop(tmp_path: Path) -> None:
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    hub.feed("a", Chunk(1.0, "rx", b"abc"))
    new = await hub.poll({"a": ("a", "both")}, 1 << 20, 1)
    assert [c.data for c in new["a"]] == [b"abc"]
    assert hub.flow["a"].rx_bytes == 3 and [c.seq for c in hub.live["a"]] == [1]
    assert len(list((tmp_path / "rec").glob("a-*.log"))) == 1
    await hub.poll({}, 1 << 20, 1)
    assert "a" not in hub.live


async def test_a_recording_that_cannot_be_written_does_not_stop_the_live_view(
    tmp_path: Path,
) -> None:
    (tmp_path / "rec").write_text("a file where the folder should be")
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    hub.feed("a", Chunk(1.0, "rx", b"abc"))
    hub.feed("b", Chunk(1.0, "rx", b"xyz"))
    new = await hub.poll({"a": ("a", "both"), "b": ("b", "off")}, 1 << 20, 1)
    assert [c.data for c in new["a"]] == [b"abc"] and [c.data for c in new["b"]] == [b"xyz"]
    assert hub.flow["b"].rx_bytes == 3


def _recorder(folder: Path, name: str = "ehz", **kwargs: int) -> tuple[Recorder, list[float]]:
    """A recorder with a clock of its own: the list holds "now"."""
    now = [1_794_000_000.0]
    limits = {"max_bytes": 1 << 20, "keep": 3, **kwargs}
    return Recorder(folder, name, **limits, clock=lambda: now[0]), now


def _write(recorder: Recorder, now: list[float], **kwargs: bool) -> Path:
    assert recorder.write([Chunk(now[0], "rx", b"x")], "rx", **kwargs)
    path = recorder.files()[-1]
    os.utime(path, (now[0], now[0]))
    now[0] += 10
    return path


def test_a_recording_goes_on_in_its_file_and_a_switch_begins_a_new_one(tmp_path: Path) -> None:
    recorder, now = _recorder(tmp_path)
    first = _write(recorder, now)
    assert _write(recorder, now) == first  # a restart of the app: still the same file
    second = _write(recorder, now, fresh=True)
    assert second != first and second.name > first.name
    assert [p.name for p in recorder.files()] == [first.name, second.name]


def test_files_above_the_limit_go_also_when_it_was_lowered_and_old_names_with_them(
    tmp_path: Path,
) -> None:
    tmp_path.joinpath("ehz.log").write_text("old running\n")
    tmp_path.joinpath("ehz.log.1").write_text("old\n")
    os.utime(tmp_path / "ehz.log", (100, 100))
    os.utime(tmp_path / "ehz.log.1", (50, 50))
    for keep_alone in ("ehzweiter.log", "ehz-capture-20261109-104012.jsonl", "ehz-2.log"):
        tmp_path.joinpath(keep_alone).write_text("not this connection's recording\n")
    recorder, now = _recorder(tmp_path, keep=2)
    new = _write(recorder, now)  # an old file does not go on: when it began is not known
    assert re.fullmatch(r"ehz-\d{8}-\d{6}\.log", new.name)
    assert [p.name for p in recorder.files()] == ["ehz.log.1", "ehz.log", new.name]
    second = _write(recorder, now, fresh=True)
    assert [p.name for p in recorder.files()] == ["ehz.log", new.name, second.name]
    lowered, now = _recorder(tmp_path, keep=0)
    now[0] += 100
    third = _write(lowered, now, fresh=True)
    assert [p.name for p in lowered.files()] == [third.name]
    assert all((tmp_path / n).exists() for n in ("ehzweiter.log", "ehz-2.log"))
    assert (tmp_path / "ehz-capture-20261109-104012.jsonl").exists()


def test_the_connection_of_a_recording_file_is_found_by_its_name() -> None:
    for name in (
        "pump.log",
        "pump.log.1",
        "pump-20261109-104012.log",
        "pump-capture-20261109-104012.jsonl",
        "pump-capture-20261109-104012-2.jsonl",
    ):
        assert recording_stem(name) == "pump"
    assert recording_stem("pump-2.log") == "pump-2"


async def test_switching_a_recording_on_begins_a_file(tmp_path: Path) -> None:
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    folder = tmp_path / "rec"

    async def poll(mode: str, at: int) -> None:
        hub.feed("a", Chunk(1.0, "rx", b"abc"))
        await hub.poll({"a": ("a", mode)}, 1 << 20, 3)
        for path in folder.glob("a-*.log"):
            if path.stat().st_mtime > at:
                os.utime(path, (at, at))

    await poll("both", 100)  # the first poll after a start goes on in the newest file
    start = sorted(folder.glob("a-*.log"))
    assert len(start) == 1
    first = start[0]
    await poll("both", 200)
    assert sorted(folder.glob("a-*.log")) == [first]
    await poll("off", 300)
    time.sleep(1.1)  # the name has the second it began
    await poll("both", 400)
    assert len(list(folder.glob("a-*.log"))) == 2


def _buffer(**kwargs: float) -> tuple[IncidentBuffer, list[float]]:
    now = [1000.0]
    return IncidentBuffer(clock=lambda: now[0], **kwargs), now  # type: ignore[arg-type]


def _rx(ts: float, data: bytes = b"\x01") -> Chunk:
    return Chunk(ts, "rx", data)


def test_an_incident_has_the_lead_and_what_follows() -> None:
    buffer, now = _buffer(pre_seconds=30, post_seconds=10)
    buffer.add([_rx(960), _rx(975), _rx(999)])  # the first is older than the lead
    assert buffer.trigger("modbus_down")
    now[0] = 1005
    buffer.add([_rx(1005)])
    assert buffer.take() is None  # still reading
    now[0] = 1010
    incident = buffer.take()
    assert incident is not None and not incident.truncated
    assert [c.ts for c in incident.chunks] == [975, 999, 1005]
    assert incident.triggers == [(1000.0, "modbus_down")]
    assert buffer.take() is None and not buffer.capturing


def test_the_size_limit_holds_before_and_after_a_trigger() -> None:
    buffer, now = _buffer(max_bytes=100)  # a chunk of one byte counts 33
    buffer.add([_rx(1000, bytes([n])) for n in range(10)])
    buffer.trigger("line_errors")
    buffer.add([_rx(1000, bytes([n])) for n in range(10, 20)])
    incident = buffer.take(now_over=True)
    assert incident is not None and incident.truncated
    assert [c.data[0] for c in incident.chunks] == [7, 8, 9, 10, 11, 12]


def test_further_triggers_extend_up_to_the_limit() -> None:
    buffer, now = _buffer(post_seconds=10, post_max=25)
    buffer.trigger("device_missing")
    for at in (1008, 1016, 1024):
        now[0] = at
        assert buffer.take() is None
        assert buffer.trigger("device_missing")  # noted, although of the same kind
    now[0] = 1025  # 25 s after the first one, not 10 s after the last
    incident = buffer.take()
    assert incident is not None and len(incident.triggers) == 4


def test_the_same_kind_is_locked_out_for_a_while() -> None:
    buffer, now = _buffer(lockout=300)
    assert buffer.trigger("modbus_down")
    assert buffer.take(now_over=True) is not None
    now[0] = 1100
    assert not buffer.trigger("modbus_down")
    assert buffer.trigger("line_errors")  # another kind has its own
    assert buffer.take(now_over=True) is not None
    now[0] = 1300
    assert not buffer.trigger("modbus_down")  # 200 s after it last came up
    now[0] = 1600
    assert buffer.trigger("modbus_down")


def test_a_fault_that_goes_on_gives_one_incident() -> None:
    buffer, now = _buffer(lockout=300)
    captures = 0
    for step in range(360):  # an hour of one timeout every 10 s
        now[0] = 1000 + step * 10
        buffer.trigger("modbus_timeout")
        captures += buffer.take() is not None
    assert captures == 1


def test_incident_files_are_written_cleaned_up_and_kept_apart(tmp_path: Path) -> None:
    buffer, now = _buffer(lockout=0)
    recording = tmp_path / "pump-20261109-104012.log"
    other = tmp_path / "pump-2-incident-20261109-104012.log"  # of the connection "pump-2"
    recording.write_text("x")
    other.write_text("x")
    written = []
    for n in range(4):
        buffer.add([_rx(now[0] - 1, b"\xab")])
        buffer.trigger("modbus_down")
        incident = buffer.take(now_over=True)
        assert incident is not None
        events = [(now[0], "Modbus device not reached")]
        written.append(write_incident(tmp_path, "pump", incident, events=events, keep=2))
        os.utime(written[-1], (now[0], now[0]))
        now[0] += 1 if n else 0  # the first two in the same second
    assert [p.exists() for p in written] == [False, False, True, True]
    assert len({p.name for p in written}) == 4
    assert recording.exists() and other.exists()
    text = written[-1].read_text()
    assert "# trigger: modbus_down" in text
    assert text.index("RX AB") < text.index("EVENT Modbus device not reached")
    assert recording_stem(written[-1].name) == "pump"
    recorder = Recorder(tmp_path, "pump", max_bytes=1000, keep=0)
    assert recorder.files() == [recording]  # an incident is not the running recording


async def test_packets_from_the_device_are_counted_with_a_rate_of_the_last_minute(
    tmp_path: Path,
) -> None:
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    for ts, direction in ((900.0, "rx"), (990.0, "rx"), (990.5, "rx"), (995.0, "tx")):
        hub.feed("a", Chunk(ts, direction, b"x"))
    hub.feed("a", Chunk(996.0, "open", text="(ipv4,127.0.0.1,1)"))
    await hub.poll({"a": ("a", "off")}, 1 << 20, 1)
    flow = hub.flow["a"]
    assert flow.rx_packets == 3  # neither what went to the device nor the open mark
    assert flow.rx_per_minute(1000.0) == 2
    assert flow.rx_per_minute(1100.0) == 0 and flow.rx_packets == 3


def test_ten_older_recordings_are_kept_unless_set_otherwise() -> None:
    assert AppConfig().settings.trace_keep == 10
    assert AppConfig.from_dict({"settings": {"trace_keep": 3}}).settings.trace_keep == 3


async def test_the_data_rate_is_the_mean_of_the_last_minute(tmp_path: Path) -> None:
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    hub.feed("a", Chunk(900.0, "rx", b"x" * 600))
    hub.feed("a", Chunk(990.0, "rx", b"x" * 90))
    hub.feed("a", Chunk(990.5, "rx", b"x" * 30))
    hub.feed("a", Chunk(995.0, "tx", b"x" * 600))
    await hub.poll({"a": ("a", "off")}, 1 << 20, 1)
    flow = hub.flow["a"]
    assert flow.rx_bytes == 720
    assert flow.rx_bytes_per_second(1000.0) == 2.0  # 120 bytes in 60 s, not what went before
    assert flow.rx_bytes_per_second(1100.0) == 0.0


@pytest.mark.parametrize("kind", ["serial", "modbus", "enocean", "onewire", "tcp"])
def test_a_test_case_of_every_kind_leaves_out_the_client(kind: str) -> None:
    c = Connection("x", "/dev/null", 3335, id="0000000a", kind=kind)
    chunk = Chunk(100.0, "rx", b"\x01\x02", info="unit 1 · tcp 192.168.1.5:5000")
    case = testcase.build(c, [chunk], base_id=None, anonymised=False)
    assert "192.168.1.5" not in case["frames"][0]["info"]
    assert case["frames"][0]["info"] == ("unit 1" if kind in ("modbus", "onewire", "tcp") else "")


async def test_more_than_the_trace_takes_is_noted_and_still_counted(tmp_path: Path) -> None:
    hub = TraceHub(tmp_path / "rec", tmp_path / "shm")
    piece = b"x" * 16384
    for _ in range(1000):  # 16 MB between two polls
        hub.feed("a", Chunk(100.0, "rx", piece))
    read = await hub.poll({"a": ("cam", "both")}, 5 << 20, 2)
    assert sum(len(c.data) for c in read["a"]) <= 1 << 20
    assert hub.flow["a"].rx_bytes == 1000 * len(piece)  # the rate is of all of it
    (file,) = (tmp_path / "rec").iterdir()
    assert file.stat().st_size < 5 << 20
    assert "not recorded" in file.read_text().splitlines()[-1]
