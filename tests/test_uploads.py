"""Recordings added in the panel: what is accepted, under which name they are kept."""

import errno
from pathlib import Path

import pytest

from device_proxy import traceview, uploads
from device_proxy.trace import TRACE_NAME, recording_stem

PM3255 = (Path(__file__).parent / "data" / "pm3255.log").read_bytes()
NOW = 1798632000.0


def reason(data: bytes) -> tuple[str, int]:
    with pytest.raises(uploads.UploadError) as err:
        uploads.check(data)
    return err.value.reason, err.value.line


def test_modbus_recording_is_summed_up() -> None:
    summary, text = uploads.check(PM3255)
    assert summary.kind == "modbus"
    assert summary.modbus == {"requests": 7, "silent": 1, "units": [1]}
    assert summary.first == "2026-12-30 12:00:00.000"
    assert text.endswith("\n")


def test_windows_line_ends_and_a_missing_last_newline() -> None:
    data = b"\xef\xbb\xbf" + PM3255.split(b"# end")[0].rstrip().replace(b"\n", b"\r\n")
    summary, text = uploads.check(data)
    assert summary.modbus is not None and summary.modbus["silent"] == 1
    assert "\r" not in text and text.endswith("unit 1\n")


def test_other_protocols_are_accepted() -> None:
    summary, _ = uploads.check(b"2026-12-30 12:00:00.000 RX 1B 1B 1B 1B\n")
    assert summary.kind == "other" and summary.modbus is None


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"  \n", "empty"),
        (b"2026-12-30 12:00:00.000 EVENT started\n", "no_frames"),
        (b"a,b,c\n1,2,3\n", "no_frames"),
        (
            b"connection: &c\n  accepter: tcp,3000\n  connector: serialdev,/dev/ttyUSB0\n",
            "connections",
        ),
        (b'{"format": "device-proxy-testcase", "frames": []}', "testcase"),
    ],
)
def test_says_why_it_is_refused(data: bytes, expected: str) -> None:
    assert reason(data)[0] == expected


@pytest.mark.parametrize("stamp", [b"2026-13-01 12:00:00.000", b"2026-02-30 12:00:00.000"])
def test_impossible_time(stamp: bytes) -> None:
    data = b"2026-12-30 12:00:00.000 RX 01\n" + stamp + b" RX 02\n"
    assert reason(data) == ("bad_time", 2)


@pytest.mark.parametrize(
    "original", ["../../x.log", "Übersicht Pumpe.log.1", "", "a" * 300, "..", "x\ny.log"]
)
def test_file_name_is_safe(original: str) -> None:
    name = uploads.file_name(original, NOW)
    assert TRACE_NAME.fullmatch(name) and name.startswith("import-") and name.endswith(".log")
    assert len(name) <= 100 and recording_stem(name).startswith("import-")


def test_same_second_twice(tmp_path: Path) -> None:
    first, _ = uploads.save(tmp_path, "x.log", PM3255, NOW)
    second, _ = uploads.save(tmp_path, "x.log", PM3255, NOW)
    assert first != second and first.is_file() and second.is_file()


def test_refused_file_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(uploads.UploadError):
        uploads.save(tmp_path / "trace", "x.log", b"nothing", NOW)
    assert not (tmp_path / "trace").exists()


def test_full_disk_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(uploads, "_write", full)
    with pytest.raises(OSError, match="No space"):
        uploads.save(tmp_path, "x.log", PM3255, NOW)
    assert not list(tmp_path.iterdir())


def test_a_large_foreign_file_is_not_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    # the YAML reader takes over a gigabyte for 8 MB
    monkeypatch.setattr(uploads.importer, "read", lambda _: pytest.fail("parsed"))
    assert reason(b"- a\n" * 300_000)[0] == "no_frames"


def test_too_large_as_it_would_be_stored() -> None:
    line = b"2026-12-30 12:00:00.000 RX 01 | "
    data = line + b"\xff" * (3 * 1024 * 1024) + b"\n"  # each such byte is stored as three
    assert reason(data)[0] == "size"


@pytest.mark.parametrize("year", [b"1900", b"2200"])
def test_a_year_outside_the_clock(year: bytes) -> None:
    assert reason(year + b"-12-30 12:00:00.000 RX 01\n") == ("bad_time", 1)


@pytest.mark.parametrize("hex_bytes", [b"00 01", b""])
def test_an_endless_unit_number(hex_bytes: bytes) -> None:
    data = b"2026-12-30 12:00:00.000 RX " + hex_bytes + b" | unit " + b"9" * 5000 + b"\n"
    summary, text = uploads.check(data)
    assert summary.modbus is None
    assert traceview.UNIT.findall(text) == []
