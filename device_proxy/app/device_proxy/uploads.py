"""A recording added in the panel: checked, then kept among the recordings.

The content decides, not the file name. A stored file starts with "import-": recordings belong
to a connection by their name, and no connection's file name has a hyphen, so an added file is
never written to or rotated away."""

from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import exchanges, importer, traceview

UPLOAD_MAX = traceview.READ_MAX  # more the view does not read
PREFIX = "import-"
NAME_LENGTH = 60  # of the part taken from the added file's name
# above this nothing is taken for a configuration: reading 8 MB as YAML needs over 1 GB
CONFIGURATION_MAX = 1 << 20
YEARS = range(1971, 2106)  # what the clock of a pcap file holds
LOG_END = re.compile(r"\.log(\.\d+)?$", re.IGNORECASE)


class UploadError(ValueError):
    def __init__(self, reason: str, line: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason  # empty, size, no_frames, bad_time, connections, testcase
        self.line = line


@dataclass(frozen=True)
class Summary:
    kind: str  # "modbus" or "other"
    entries: int
    first: str
    last: str
    modbus: dict[str, Any] | None  # requests, silent, units


def _is_testcase(text: str) -> bool:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return False
    return isinstance(data, dict) and data.get("format") == "device-proxy-testcase"


def _is_configuration(text: str) -> bool:
    try:
        return any(item.connection for item in importer.read(text).items)
    except Exception:  # whatever the readers make of a file that is none of theirs
        return False


def check(data: bytes) -> tuple[Summary, str]:
    """What the file holds, and its text as it is stored: without BOM and with every line
    ended, as the view drops a last line without an end. UploadError: why it is refused."""
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    if not text.strip():
        raise UploadError("empty")
    text = text.rstrip("\n") + "\n"
    if len(text.encode()) > UPLOAD_MAX:  # as stored: the view would cut off its beginning
        raise UploadError("size")
    entries = traceview.parse(text)
    if not any(e.kind in ("rx", "tx") for e in entries):
        if len(text) > CONFIGURATION_MAX:
            raise UploadError("no_frames")
        if _is_testcase(text):
            raise UploadError("testcase")
        raise UploadError("connections" if _is_configuration(text) else "no_frames")
    for number, line in enumerate(text.split("\n"), 1):
        if m := traceview.ENTRY.match(line) or traceview.TRIGGER.match(line):
            try:  # the pattern lets a month 13 through, the view would fail on it
                traceview.seconds(m.group(1))
                if int(m.group(1)[:4]) not in YEARS:
                    raise ValueError
            except (ValueError, OverflowError):
                raise UploadError("bad_time", number) from None
    found = exchanges.modbus(entries)
    modbus = (
        {
            "requests": len(found),
            "silent": sum(x.answer is None for x in found),
            "units": sorted({x.unit for x in found}),
        }
        if found
        else None
    )
    kind = "modbus" if modbus else "other"
    return Summary(kind, len(entries), entries[0].stamp, entries[-1].stamp, modbus), text


def file_name(original: str, now: float) -> str:
    base = LOG_END.sub("", original.replace("\\", "/").rsplit("/", 1)[-1])
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base)[:NAME_LENGTH].strip("_-")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    return f"{PREFIX}{base or 'recording'}-{stamp}.log"


def _write(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8") as f:  # never over a file that is there
        try:
            f.write(text)
            f.flush()
        except OSError:
            path.unlink(missing_ok=True)
            raise


def save(folder: Path, original: str, data: bytes, now: float) -> tuple[Path, Summary]:
    """UploadError: the file is refused. OSError: it could not be written."""
    summary, text = check(data)
    folder.mkdir(parents=True, exist_ok=True)
    wanted = file_name(original, now)
    for number in range(1, 100):
        path = folder / (wanted if number == 1 else f"{wanted[:-4]}-{number}.log")
        try:
            _write(path, text)
        except FileExistsError:
            continue
        return path, summary
    raise FileExistsError(wanted)
