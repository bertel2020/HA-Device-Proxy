"""A recorded file as a timeline: frames, clients coming and going, the app's events and what
triggered an incident, with search and filters.

A recording can be large (trace_file_mb), so only its end is read, and only one page of what
matches is handed out. The lines stay in the file's order: their stamps are local times, which
repeat when the clocks are set back."""

from __future__ import annotations

import heapq
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import http_view, zwave

PAGE = 1000  # entries handed out at a time
READ_MAX = 8 << 20  # never more of one file: its end, when it is larger (a small board)

ENTRY = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) (RX|TX|OPEN|CLOSE|EVENT)(?: (.*))?$")
TRIGGER = re.compile(r"^# trigger at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}): ([a-z0-9_]+)$")
UNIT = re.compile(r"\b(?:unit|node) (\d{1,5})\b")  # Modbus units, Z-Wave nodes
# a client's address with its port, IPv4 or bracketed IPv6
CLIENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-fA-F:.%\w]+\]):\d{1,5}\b")
# ser2net names a client of a serial connection as "(ipv4,192.168.1.7,40000)"
SER2NET = re.compile(r"\((?:ipv4|ipv6),([^,()]+),\d+\)")
# the 1-Wire proxy names it without a port: "read /path · 192.168.1.7"
BARE = re.compile(r"· (\d{1,3}(?:\.\d{1,3}){3})$")
# what a frame's description says when something went wrong (owserver answers with errno names)
FAULT = re.compile(
    r"\bexception\b|\bno answer\b|\bincomplete\b|\brefused\b|\berror\b|"
    r"(?:^|, )5\d\d(?= · )|"
    r"\bNAK\b|\bcancelled\b|\bno ACK\b|\bno route\b|\bfailed\b|\bbad checksum\b|"
    r"\bE(?:NOENT|ACCES|IO|INVAL|NODEV|NOTDIR|ISDIR|ROFS|NOMSG|BUSY|RANGE|PERM|FAULT|AGAIN|"
    r"NOTSUP|MSGSIZE|BADMSG|CONNABORTED|ADDRINUSE|ADDRNOTAVAIL)\b",
    re.IGNORECASE,
)
FAULT_LEVELS = ("warning", "error")


@dataclass
class Entry:
    stamp: str  # "2026-12-21 09:11:23.456", the app's local time; sorts as text
    kind: str  # rx, tx, open, close, event, trigger
    hex: str = ""
    info: str = ""
    text: str = ""  # open / close / event: what was written; trigger: its kind
    event: dict[str, Any] | None = None  # from the history: the panel words it itself

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"stamp": self.stamp, "kind": self.kind}
        for key in ("hex", "info", "text", "event"):
            if value := getattr(self, key):
                data[key] = value
        return data

    @property
    def fault(self) -> bool:
        if self.kind in ("rx", "tx"):
            if self.kind == "tx" and self.info.rsplit(" · ", 1)[-1].startswith("tcp "):
                return False  # a request: an address with "error" in it is none
            return bool(FAULT.search(self.info))
        if self.event is not None:
            return self.event.get("level") in FAULT_LEVELS
        return self.kind in ("event", "trigger")  # an incident's own notes are all of interest

    def matches(self, needle: str) -> bool:
        """needle in lower case. Hex without spaces counts only from the start of a byte."""
        if needle in self.haystack():
            return True
        compact = needle.replace(" ", "")
        if not self.hex or len(compact) % 2 or not re.fullmatch(r"[0-9a-f]+", compact):
            return False
        return " ".join(compact[i : i + 2] for i in range(0, len(compact), 2)) in self.hex.lower()

    def haystack(self) -> str:
        parts = [self.stamp, self.info, self.text]
        if self.hex:
            data = bytes.fromhex(self.hex.replace(" ", ""))
            parts += [self.hex, data.decode("latin-1")]
        if self.event is not None:
            parts += [str(self.event.get("message", "")), str(self.event.get("kind", ""))]
            parts += [str(v) for v in (self.event.get("params") or {}).values()]
        return "\n".join(parts).lower()


@dataclass
class Query:
    text: str = ""
    kind: str = ""  # "", "rx", "tx" or "marks" (everything that is not a frame)
    client: str = ""  # host of a client
    unit: str = ""
    faults: bool = False
    start: int | None = None  # first entry of the page, among the matching ones

    @property
    def filtered(self) -> bool:
        return bool(self.text or self.kind or self.client or self.unit or self.faults)


def stamp_of(ts: float) -> str:
    base = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    return f"{base}.{int(ts * 1000) % 1000:03d}"


def parse(text: str) -> list[Entry]:
    entries: list[Entry] = []
    triggers: list[Entry] = []  # in the head of the file: put where they happened
    for line in text.split("\n"):
        if m := ENTRY.match(line):
            stamp, word, rest = m.group(1), m.group(2), m.group(3) or ""
            kind = word.lower()
            if kind in ("rx", "tx"):
                data, _, info = rest.partition(" | ")
                if not re.fullmatch(r"(?:[0-9A-F]{2}(?: |$))*", data):
                    continue  # a line cut in half while the file is written
                entries.append(Entry(stamp, kind, hex=data.strip(), info=info))
            else:
                entries.append(Entry(stamp, kind, text=rest))
        elif m := TRIGGER.match(line):
            triggers.append(Entry(m.group(1), "trigger", text=m.group(2)))
    return list(heapq.merge(triggers, entries, key=lambda e: e.stamp))


def _hosts(entry: Entry) -> set[str]:
    if entry.kind not in ("rx", "tx", "open", "close"):
        return set()
    said = f"{entry.info} {entry.text}"
    found = set(CLIENT.findall(said)) | set(SER2NET.findall(said))
    return found | set(BARE.findall(entry.info))


def _mentions(entry: Entry, host: str) -> bool:
    said = f"{entry.info} {entry.text}"
    if entry.event is not None:
        said += f" {entry.event.get('message', '')}"
    return bool(re.search(rf"(?<![\d.]){re.escape(host)}(?![\d.])", said))


def load(path: Path) -> tuple[list[Entry], bool]:
    """The file's lines, and whether only its end was read."""
    with path.open("rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - READ_MAX))
        data = f.read(READ_MAX)
    text = data.decode(errors="replace")
    # the last line is still being written when it has no end yet
    return parse(text[: text.rfind("\n") + 1]), size > READ_MAX


def seconds(stamp: str) -> float:
    return time.mktime(time.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S")) + int(stamp[20:]) / 1000


def span(entries: list[Entry]) -> tuple[float, float] | None:
    """From when to when the file goes, for the history's events."""
    if not entries:
        return None

    return seconds(entries[0].stamp), seconds(entries[-1].stamp)


def decode_zwave(entries: list[Entry]) -> None:
    """Fill in what a Z-Wave stick's frames say (a serial recording has the bytes only)."""
    frames = [e for e in entries if e.kind in ("rx", "tx")]
    epochs: dict[str, float] = {}
    chunks = []
    for e in frames:
        second = e.stamp[:19]
        if second not in epochs:
            epochs[second] = seconds(f"{second}.000")
        data = bytes.fromhex(e.hex.replace(" ", ""))
        chunks.append((epochs[second] + int(e.stamp[20:23]) / 1000, e.kind, data))
    for e, line in zip(frames, zwave.annotate(chunks), strict=True):
        e.info = e.info or line


def is_tcp(entries: list[Entry]) -> bool:
    """A TCP forwarder's recording, by its lines: the connection may be renamed or gone."""
    return any(
        e.kind in ("rx", "tx") and e.info.rsplit(" · ", 1)[-1].startswith("tcp ") for e in entries
    )


def decode_tcp(entries: list[Entry]) -> None:
    """A TCP forwarder's frames as text where they are text, passwords and tokens hidden."""
    redact = http_view.Redactor()
    for e in entries:
        if e.kind not in ("rx", "tx") or not e.hex:
            continue
        hidden = redact(e.kind, e.info, bytes.fromhex(e.hex.replace(" ", "")))
        if (text := http_view.shown(hidden)) is not None:
            e.text, e.hex = text, ""
        else:
            e.hex = hidden.hex(" ").upper()


def view(
    entries: list[Entry], query: Query, *, cut: bool = False, extra: list[Entry] | None = None
) -> dict[str, Any]:
    """One page of a file's timeline, and what can be filtered for.

    extra: events from the history, put between the lines by their time."""
    if extra:
        by_time = sorted(extra, key=lambda e: e.stamp)
        entries = list(heapq.merge(entries, by_time, key=lambda e: e.stamp))

    clients: set[str] = set()
    units: set[int] = set()
    for e in entries:
        clients |= _hosts(e)
        units.update(int(u) for u in UNIT.findall(e.info))

    needle = query.text.lower()
    unit = re.compile(rf"\b(?:unit|node) {re.escape(query.unit)}\b") if query.unit else None
    found = [
        e
        for e in entries
        if (
            not query.kind
            or (e.kind not in ("rx", "tx") if query.kind == "marks" else e.kind == query.kind)
        )
        and (not query.faults or e.fault)
        and (unit is None or unit.search(f"{e.info} {e.text}"))
        and (not query.client or _mentions(e, query.client))
        and (not needle or e.matches(needle))
    ]

    start = query.start
    if start is None:  # an incident opens around its trigger, else at the end
        at = next((i for i, e in enumerate(found) if e.kind == "trigger"), None)
        start = len(found) - PAGE
        if at is not None and not query.filtered:
            start = min(start, at - PAGE // 2)
    start = max(0, min(start, max(0, len(found) - 1)))
    return {
        "entries": [e.to_dict() for e in found[start : start + PAGE]],
        "start": start,
        "matched": len(found),
        "total": len(entries),
        "page": PAGE,
        "cut": cut,
        "clients": sorted(clients),
        "units": sorted(units),
        # a Modbus connection's lines name a unit: they can be played back and compared
        "modbus": any(e.kind in ("rx", "tx") and e.hex and "unit " in e.info for e in entries),
    }
