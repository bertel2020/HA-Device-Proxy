"""The data of each connection, as ser2net traces it, read along by the app.

Every connection of the forms has ser2net's trace-both on, as hex with timestamps, into a
file in /dev/shm (memory). ser2net opens trace files with a seek to the end, so a pipe does
not work; instead the app reads what is new every fraction of a second and frees the part
it has read (punching a hole: the file keeps its size, the memory is given back). Because
the trace is always on, recording, live view and "last data" never change ser2net's
configuration, so switching them never disconnects clients.

Lines look like "2026/10/20 10:44:01 term 1b 1b 1b 1b 01 01 01 01 |........|": "term" is
data from the device (rx), "tcp " data from the clients to the device (tx). ser2net also
writes OPEN (<address>) and CLOSE lines.

The Modbus proxy (modbus.py) is the app itself: it hands its requests and answers straight
to the hub (feed), with a line on each in info.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

SHM_DIR = Path("/dev/shm/ser2net-trace")
RECORD_DIR = Path("/config/trace")
LIVE_LINES = 400  # per connection, for the live view and the tools
# bytes of one connection taken between two polls: more (a download through a forwarder) would
# fill the memory and write recordings far above their size
FED_MAX = 1 << 20
READ_MAX = 1 << 20  # bytes per read
FALLBACK_LIMIT = 8 << 20  # without hole punching: start the file over above this size
# incidents: what went over a connection before and after something went wrong
PRE_SECONDS = 30.0  # kept back before a trigger ...
PRE_BYTES = 256 << 10  # ... but never more than this, per connection (the same after it)
POST_SECONDS = 10.0  # read on after the last trigger ...
POST_MAX = 60.0  # ... but never longer than this after the first one
LOCKOUT = 300.0  # s until the same kind of trigger starts an incident again
INCIDENTS_KEPT = 20  # files per connection
TRIGGERS_NOTED = 50  # per incident: a device failing for good would fill the head of the file
# what the app lists, sends and deletes; another file in the folder is left alone
TRACE_NAME = re.compile(r"[\w@+-][\w.@+-]*")
INCIDENT_NAME = re.compile(r"-incident-\d{8}-\d{6}(?:-\d+)?\.log$")
LINE = re.compile(rb"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) (term|tcp ) ((?:[0-9a-f]{2} )+)\s*\|.*\|$")
MARK = re.compile(rb"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) (OPEN|CLOSE) ?(.*)$")

_FALLOC_KEEP_SIZE_PUNCH_HOLE = 0x01 | 0x02
_fallocate: Any
try:
    _fallocate = ctypes.CDLL(None, use_errno=True).fallocate
    _fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_longlong, ctypes.c_longlong]
except (OSError, AttributeError):  # not Linux (tests on a desktop)
    _fallocate = None


def punch_hole(fd: int, length: int) -> bool:
    """Free the first length bytes of the file's storage; False when not possible."""
    if _fallocate is None or length <= 0:
        return False
    return bool(_fallocate(fd, _FALLOC_KEEP_SIZE_PUNCH_HOLE, 0, length) == 0)


def trace_path(alias: str) -> Path:
    return SHM_DIR / f"{alias}.trace"


@dataclass
class Chunk:
    ts: float
    direction: str  # "rx" from the device, "tx" to the device, "open" / "close"
    data: bytes = b""
    text: str = ""  # for open / close: what ser2net wrote
    seq: int = 0  # set by the TraceHub, increases per connection
    info: str = ""  # Modbus: what the request or answer is

    def to_dict(self) -> dict[str, object]:
        return {
            "ts": self.ts,
            "direction": self.direction,
            "hex": self.data.hex(" ").upper(),
            "text": self.text or self.data.decode("latin-1"),
            "seq": self.seq,
            "info": self.info,
        }

    def line(self) -> str:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.ts))
        stamp += f".{int(self.ts * 1000) % 1000:03d}"
        if self.direction in ("open", "close"):
            return f"{stamp} {self.direction.upper()} {self.text}"
        line = f"{stamp} {self.direction.upper()} {self.data.hex(' ').upper()}"
        return f"{line} | {self.info}" if self.info else line


def _seconds(stamp: bytes, now: float) -> float:
    parsed = time.mktime(time.strptime(stamp.decode(), "%Y/%m/%d %H:%M:%S"))
    return now if int(now) == int(parsed) else parsed  # ser2net has whole seconds only


def parse_lines(lines: list[bytes], now: float) -> list[Chunk]:
    chunks: list[Chunk] = []
    for line in lines:
        if m := LINE.match(line):
            direction = "rx" if m.group(2) == b"term" else "tx"
            data = bytes.fromhex(m.group(3).decode())
            ts = _seconds(m.group(1), now)
            last = chunks[-1] if chunks else None
            if last and last.direction == direction and last.ts == ts and len(last.data) < 64:
                last.data += data  # ser2net writes 8 bytes a line; join them back up
            else:
                chunks.append(Chunk(ts, direction, data))
        elif m := MARK.match(line):
            text = m.group(3).decode(errors="replace").strip()
            chunks.append(Chunk(_seconds(m.group(1), now), m.group(2).decode().lower(), b"", text))
    return chunks


class TraceTail:
    """Reads what ser2net appended to one trace file since the last call."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.offset = 0
        self.partial = b""

    def read(self, now: float | None = None) -> list[Chunk]:
        try:
            fd = os.open(self.path, os.O_RDWR)
        except FileNotFoundError:
            return []
        try:
            size = os.fstat(fd).st_size
            if size < self.offset:  # started over
                self.offset, self.partial = 0, b""
            os.lseek(fd, self.offset, os.SEEK_SET)
            data = os.read(fd, READ_MAX)
            self.offset += len(data)
            if not punch_hole(fd, self.offset - self.offset % 4096) and size > FALLBACK_LIMIT:
                os.ftruncate(fd, 0)  # loses what ser2net writes in this very moment
                self.offset = 0
        finally:
            os.close(fd)
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()
        return parse_lines(lines, time.time() if now is None else now)


def _incident_trigger(path: Path) -> str:
    """What started the incident, from the head of its file ("" when not readable)."""
    try:
        with path.open("rb") as f:
            head = f.read(400).decode(errors="replace")
    except OSError:
        return ""
    found = re.search(r"^# trigger: ([a-z0-9_]+)$", head, re.M)
    return found.group(1) if found else ""


def recording_stem(name: str) -> str:
    """The connection's part of a file name: "pump-20261109-104012.log" → "pump".

    Also "pump.log.1" of older versions, "pump-capture-20261109-104012.jsonl" and
    "pump-incident-20261109-104012.log"."""
    base = re.split(r"\.(?:log|jsonl)", name)[0]
    return re.sub(r"-(?:capture-|incident-)?\d{8}-\d{6}(?:-\d+)?$", "", base)


class Recorder:
    """Writes the chunks of one connection to files in the config folder.

    A file is named after the moment it began and keeps that name; when it is full the next one
    begins. The newest is the running one, and files of older versions count as the oldest."""

    def __init__(
        self,
        directory: Path,
        name: str,
        *,
        max_bytes: int,
        keep: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.directory = directory
        self.name = name
        self.max_bytes = max_bytes
        self.keep = keep
        self.clock = clock
        self.target: Path | None = None  # the file the last write went to
        self._mine = re.compile(re.escape(name) + r"(?:-\d{8}-\d{6}\.log|\.log(?:\.\d+)?)")

    def files(self) -> list[Path]:
        """This connection's recordings, oldest first."""
        found = [p for p in self.directory.iterdir() if self._mine.fullmatch(p.name)]
        return sorted(found, key=lambda p: (p.stat().st_mtime, p.name))

    def _new_file(self) -> Path:
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        return self.directory / f"{self.name}-{stamp}.log"

    def write(self, chunks: list[Chunk], mode: str, *, fresh: bool = False) -> bool:
        """fresh: the recording was just switched on, so it begins a file of its own.
        False when none of the chunks is recorded in this mode."""
        wanted = {"rx": {"rx"}, "tx": {"tx"}, "both": {"rx", "tx"}}.get(mode, set())
        lines = [
            c.line() for c in chunks if c.direction in wanted or c.direction in ("open", "close")
        ]
        if not lines:
            return False
        self.directory.mkdir(parents=True, exist_ok=True)
        files = self.files()
        target = files[-1] if files and files[-1].name.endswith(".log") else None
        if target is not None and target.name == f"{self.name}.log":
            target = None  # of an older version: when it began is not known
        if fresh or target is None or target.stat().st_size >= self.max_bytes:
            target = self._new_file()
        with target.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.target = target
        for old in self.files()[: -(self.keep + 1)]:
            old.unlink(missing_ok=True)
        return True


def _cost(c: Chunk) -> int:
    """About what a chunk takes in memory and in a file."""
    return len(c.data) + len(c.info) + len(c.text) + 32


@dataclass
class Incident:
    """A finished capture: the triggers (time, kind) and the chunks around them."""

    triggers: list[tuple[float, str]]
    chunks: list[Chunk]
    truncated: bool = False  # more came after the trigger than is kept


class IncidentBuffer:
    """One connection's last seconds, and the capture running after a trigger.

    add() takes everything the trace reads; trigger() starts a capture with what is held
    back; take() hands it out when its time is over."""

    def __init__(
        self,
        *,
        pre_seconds: float = PRE_SECONDS,
        max_bytes: int = PRE_BYTES,
        post_seconds: float = POST_SECONDS,
        post_max: float = POST_MAX,
        lockout: float = LOCKOUT,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.pre_seconds = pre_seconds
        self.max_bytes = max_bytes
        self.post_seconds = post_seconds
        self.post_max = post_max
        self.lockout = lockout
        self.clock = clock
        self._pre: deque[Chunk] = deque()
        self._pre_bytes = 0
        self._running: Incident | None = None
        self._after_bytes = 0
        self._until = 0.0
        self._seen: dict[str, float] = {}  # kind → when it last came up

    @property
    def capturing(self) -> bool:
        return self._running is not None

    def add(self, chunks: list[Chunk]) -> None:
        for c in chunks:
            if self._running is not None:
                if self._after_bytes + _cost(c) > self.max_bytes:
                    self._running.truncated = True
                else:
                    self._running.chunks.append(c)
                    self._after_bytes += _cost(c)
            # held back also while capturing: the next incident has its lead too
            self._pre.append(c)
            self._pre_bytes += _cost(c)
        self._trim()

    def _trim(self) -> None:
        oldest = self.clock() - self.pre_seconds
        while self._pre and (self._pre_bytes > self.max_bytes or self._pre[0].ts < oldest):
            self._pre_bytes -= _cost(self._pre.popleft())

    def trigger(self, kind: str, *, lead: list[Chunk] | None = None, force: bool = False) -> bool:
        """False when nothing came of it: this kind came up a short while ago.

        The lockout counts from the last time, not from the last capture: a fault that goes
        on (a device that stays silent) gives one file, not one every few minutes that pushes
        the others out. While a capture runs, every trigger is noted in it and makes it run on.
        force: asked for by hand, no lockout.
        lead: what to start with instead of the last seconds, e.g. the last frames heard
        before a long silence (as many of the newest as fit the size limit)."""
        now = self.clock()
        last, self._seen[kind] = self._seen.get(kind), now
        if self._running is None:
            if not force and last is not None and now - last < self.lockout:
                return False
            self._trim()
            self._running = Incident([], list(self._pre) if lead is None else self._newest(lead))
            self._after_bytes = 0
        if len(self._running.triggers) < TRIGGERS_NOTED:
            self._running.triggers.append((now, kind))
        first = self._running.triggers[0][0]
        self._until = min(now + self.post_seconds, first + self.post_max)
        return True

    def _newest(self, chunks: list[Chunk]) -> list[Chunk]:
        size, start = 0, len(chunks)
        while start and size + _cost(chunks[start - 1]) <= self.max_bytes:
            start -= 1
            size += _cost(chunks[start])
        return chunks[start:]

    def take(self, *, now_over: bool = False) -> Incident | None:
        """The capture, once its time is over (now_over: at once, e.g. the app stops)."""
        if self._running is None or (not now_over and self.clock() < self._until):
            return None
        done, self._running = self._running, None
        return done


def write_incident(
    directory: Path,
    name: str,
    incident: Incident,
    *,
    events: list[tuple[float, str]] | None = None,
    keep: int = INCIDENTS_KEPT,
) -> Path:
    """Write an incident to "<name>-incident-<date>-<time>.log" and remove the oldest ones.

    events: (time, text) lines of the app, put between the frames by their time."""
    first, kind = incident.triggers[0]
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(first))
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{name}-incident-{stamp}.log"
    number = 1
    while target.exists():
        number += 1
        target = directory / f"{name}-incident-{stamp}-{number}.log"

    lines = [f"# connection: {name}", f"# trigger: {kind}"]
    lines += [
        f"# trigger at {Chunk(ts, 'open', text=k).line()[:23]}: {k}" for ts, k in incident.triggers
    ]
    if incident.truncated:
        lines.append("# cut off: more came after the trigger than is kept")
    timed = [(c.ts, c.line()) for c in incident.chunks]
    timed += [(ts, f"{Chunk(ts, 'open').line()[:23]} EVENT {text}") for ts, text in events or []]
    lines += [line for _, line in sorted(timed, key=lambda t: t[0])]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    mine = re.compile(re.escape(name) + r"-incident-\d{8}-\d{6}(?:-\d+)?\.log")
    files = sorted(
        (p for p in directory.iterdir() if mine.fullmatch(p.name)),
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    for old in files[: -max(keep, 1)]:
        old.unlink(missing_ok=True)
    return target


@dataclass
class Flow:
    """What went through a connection, as the trace shows it."""

    rx_bytes: int = 0
    tx_bytes: int = 0
    last_rx: float = 0.0
    last_tx: float = 0.0
    seq: int = 0
    # what came from the device, one per chunk: a telegram, an answer or a data block
    rx_packets: int = 0
    rx_recent: deque[list[int]] = field(default_factory=deque)  # [second, packets, bytes]

    def count_rx(self, ts: float, size: int) -> None:
        self.rx_packets += 1
        second = int(ts)
        if self.rx_recent and self.rx_recent[-1][0] == second:
            self.rx_recent[-1][1] += 1
            self.rx_recent[-1][2] += size
        else:
            self.rx_recent.append([second, 1, size])
        self._forget(ts)

    def rx_per_minute(self, now: float) -> int:
        """Packets of the last 60 seconds."""
        self._forget(now)
        return sum(n for _, n, _ in self.rx_recent)

    def rx_bytes_per_second(self, now: float) -> float:
        """The data rate as a mean of the last 60 seconds, over the same time as the packets."""
        self._forget(now)
        return sum(size for _, _, size in self.rx_recent) / 60

    def _forget(self, now: float) -> None:
        while self.rx_recent and self.rx_recent[0][0] <= now - 60:
            self.rx_recent.popleft()


class TraceHub:
    """All connections' traces: live lines, byte counts and the recordings."""

    def __init__(self, record_dir: Path = RECORD_DIR, shm_dir: Path = SHM_DIR) -> None:
        self.record_dir = record_dir
        self.shm_dir = shm_dir
        self.tails: dict[str, TraceTail] = {}
        self.live: dict[str, deque[Chunk]] = {}
        self.flow: dict[str, Flow] = {}
        self.fed: dict[str, list[Chunk]] = {}  # from the Modbus proxy, until the next poll
        self._fed_bytes: dict[str, int] = {}
        self._left_out: dict[str, dict[str, int]] = {}  # alias → direction → bytes over FED_MAX
        self._not_recorded: set[str] = set()  # recordings that failed (the thread's own)
        self._switched_off: set[str] = set()  # the next recording begins a file (the thread's own)
        self._running: dict[str, Path] = {}  # alias → the file recorded into (the thread's own)
        # incident file → (mtime, trigger): files() runs with every status request
        self._triggers: dict[str, tuple[float, str]] = {}

    def prepare(self) -> None:
        self.shm_dir.mkdir(parents=True, exist_ok=True)

    def feed(self, alias: str, chunk: Chunk) -> None:
        pending = self.fed.setdefault(alias, [])
        taken = self._fed_bytes.get(alias, 0) + len(chunk.data)
        if len(pending) < LIVE_LINES * 10 and (taken <= FED_MAX or not chunk.data):
            pending.append(chunk)
            self._fed_bytes[alias] = taken
        elif chunk.data:
            out = self._left_out.setdefault(alias, {})
            out[chunk.direction] = out.get(chunk.direction, 0) + len(chunk.data)

    async def poll(
        self, aliases: dict[str, tuple[str, str]], max_bytes: int, keep: int
    ) -> dict[str, list[Chunk]]:
        """Read all traces. aliases: alias → (file name for recordings, trace mode).

        The files are read and the recordings written in a thread; everything the rest of
        the app reads (live lines, flows) is only touched here in the event loop."""
        jobs: list[tuple[str, str, str, TraceTail | None, list[Chunk]]] = []
        left_out = self._left_out
        self._left_out, self._fed_bytes = {}, {}
        for alias, (file_name, mode) in aliases.items():
            if alias in self.fed:
                chunks = self.fed.pop(alias)
                for direction, size in left_out.get(alias, {}).items():
                    note = f"{size / 1e6:.1f} MB not recorded: more than the trace takes"
                    chunks.append(Chunk(chunks[-1].ts, direction, info=note))
                jobs.append((alias, file_name, mode, None, chunks))
            else:
                tail = self.tails.setdefault(alias, TraceTail(self.shm_dir / f"{alias}.trace"))
                jobs.append((alias, file_name, mode, tail, []))
        read = await asyncio.to_thread(self._read, jobs, max_bytes, keep)
        new: dict[str, list[Chunk]] = {}
        for alias, chunks in read:
            flow = self.flow.setdefault(alias, Flow())
            for c in chunks:
                flow.seq += 1
                c.seq = flow.seq
                if c.direction == "rx":
                    flow.rx_bytes += len(c.data)
                    flow.last_rx = c.ts
                    flow.count_rx(c.ts, len(c.data))
                elif c.direction == "tx":
                    flow.tx_bytes += len(c.data)
                    flow.last_tx = c.ts
            for direction, size in left_out.get(alias, {}).items():  # counted all the same
                if direction == "rx":
                    flow.rx_bytes += size
                    flow.count_rx(chunks[-1].ts, size)
                elif direction == "tx":
                    flow.tx_bytes += size
            self.live.setdefault(alias, deque(maxlen=LIVE_LINES)).extend(chunks)
            new[alias] = chunks
        for alias in {*self.tails, *self.live, *self.fed}:
            if alias not in aliases:
                self.tails.pop(alias, None)
                self.live.pop(alias, None)
                self.fed.pop(alias, None)
        return new

    def _read(
        self,
        jobs: list[tuple[str, str, str, TraceTail | None, list[Chunk]]],
        max_bytes: int,
        keep: int,
    ) -> list[tuple[str, list[Chunk]]]:
        """The thread's part: file reads and recordings, nothing shared with the loop."""
        result: list[tuple[str, list[Chunk]]] = []
        for alias, file_name, mode, tail, chunks in jobs:
            if mode == "off":
                self._switched_off.add(alias)
            if tail is not None:
                try:
                    chunks = tail.read()
                except OSError as err:
                    _LOGGER.debug("Trace of %s not read: %s", alias, err)
                    continue
            if not chunks:
                continue
            if mode != "off":
                recorder = Recorder(self.record_dir, file_name, max_bytes=max_bytes, keep=keep)
                running = self._running.get(alias)
                # deleted while running: not to be continued in an older one
                gone = running is not None and not running.exists()
                try:
                    if recorder.write(chunks, mode, fresh=gone or alias in self._switched_off):
                        self._switched_off.discard(alias)
                    if recorder.target is not None:
                        self._running[alias] = recorder.target
                    self._not_recorded.discard(alias)
                except OSError as err:  # e.g. a full disk: the live view goes on
                    if alias not in self._not_recorded:
                        self._not_recorded.add(alias)
                        _LOGGER.warning("Recording of %s not written: %s", file_name, err)
            result.append((alias, chunks))
        return result

    def files(self) -> list[dict[str, object]]:
        if not self.record_dir.is_dir():
            return []
        found: list[dict[str, object]] = []
        for p in sorted(self.record_dir.iterdir()):
            if (
                TRACE_NAME.fullmatch(p.name)
                and (".log" in p.name or p.name.endswith(".jsonl"))
                and p.is_file()
            ):
                stat = p.stat()
                entry: dict[str, object] = {
                    "name": p.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                }
                if INCIDENT_NAME.search(p.name):
                    known = self._triggers.get(p.name)
                    if known is None or known[0] != stat.st_mtime:
                        known = self._triggers[p.name] = (stat.st_mtime, _incident_trigger(p))
                    entry["trigger"] = known[1]
                found.append(entry)
        for name in self._triggers.keys() - {str(e["name"]) for e in found}:
            del self._triggers[name]
        return found
