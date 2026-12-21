"""A recorded file as a timeline: frames, clients coming and going, the app's events and what
triggered an incident, with search and filters.

The file is read as a whole (the recorder and the incident buffer keep it small) and only one
page of it is handed out."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PAGE = 1000  # entries handed out at a time
READ_MAX = 64 << 20  # never more of one file: its end, when it is larger

ENTRY = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) (RX|TX|OPEN|CLOSE|EVENT)(?: (.*))?$")
TRIGGER = re.compile(r"^# trigger at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}): ([a-z0-9_]+)$")
UNIT = re.compile(r"\bunit (\d+)\b")
# a client's address with its port, IPv4 or bracketed IPv6
CLIENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-fA-F:.%\w]+\]):\d{1,5}\b")
# what a frame's description says when something went wrong (owserver answers with errno names)
FAULT = re.compile(
    r"\bexception\b|\bno answer\b|\bincomplete\b|\brefused\b|\berror\b|"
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
            return bool(FAULT.search(self.info))
        if self.event is not None:
            return self.event.get("level") in FAULT_LEVELS
        return self.kind in ("event", "trigger")  # an incident's own notes are all of interest

    def haystack(self) -> str:
        parts = [self.stamp, self.info, self.text]
        if self.hex:
            data = bytes.fromhex(self.hex.replace(" ", ""))
            parts += [self.hex, self.hex.replace(" ", "")]
            parts.append(data.decode("latin-1"))
        if self.event is not None:
            parts += [str(self.event.get("message", "")), str(self.event.get("kind", ""))]
        return "\n".join(parts).lower()


@dataclass
class Query:
    text: str = ""
    kind: str = ""  # "", "rx", "tx" or "marks" (everything that is not a frame)
    client: str = ""  # host of a client
    unit: str = ""
    faults: bool = False
    start: int | None = None  # first entry of the page, among the matching ones
    extra: list[Entry] = field(default_factory=list)  # from the history

    @property
    def filtered(self) -> bool:
        return bool(self.text or self.kind or self.client or self.unit or self.faults)


def stamp_of(ts: float) -> str:
    base = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    return f"{base}.{int(ts * 1000) % 1000:03d}"


def parse(text: str) -> list[Entry]:
    entries: list[Entry] = []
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
            entries.append(Entry(m.group(1), "trigger", text=m.group(2)))
    return entries


def _hosts(entry: Entry) -> set[str]:
    if entry.kind not in ("rx", "tx", "open", "close"):
        return set()
    return set(CLIENT.findall(f"{entry.info} {entry.text}"))


def _mentions(entry: Entry, host: str) -> bool:
    said = f"{entry.info} {entry.text}"
    if entry.event is not None:
        said += f" {entry.event.get('message', '')}"
    return bool(re.search(rf"(?<![\d.]){re.escape(host)}(?![\d.])", said))


def view(path: Path, query: Query) -> dict[str, Any]:
    """One page of a file's timeline, and what can be filtered for."""
    with path.open("rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - READ_MAX))
        entries = parse(f.read(READ_MAX).decode(errors="replace"))
    if entries and query.extra:
        first, last = entries[0].stamp, entries[-1].stamp
        entries += [e for e in query.extra if first <= e.stamp <= last]
    entries.sort(key=lambda e: e.stamp)  # stable: lines of the same moment keep their order

    clients: set[str] = set()
    units: set[int] = set()
    for e in entries:
        clients |= _hosts(e)
        units.update(int(u) for u in UNIT.findall(e.info))

    needle = query.text.lower()
    unit = re.compile(rf"\bunit {re.escape(query.unit)}\b") if query.unit else None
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
        and (not needle or needle in e.haystack())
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
        "cut": size > READ_MAX,
        "clients": sorted(clients),
        "units": sorted(units),
    }
