"""A test connection: a Modbus proxy whose device is a recording.

Everything behind the port is the real proxy (clients, write access, retries, live view);
only the link to the device is replaced by one that answers from a copy of the recording,
by the rules of a playback (replay.py). The copy is made when the connection is created, as
the original may be rotated away, deleted or still growing."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import struct
from pathlib import Path
from typing import Any

from . import exchanges, modbus, traceview
from .modbus_entities import parse_entities
from .replay import Replay

_LOGGER = logging.getLogger(__name__)

RECORDINGS_DIR = Path("/data/test_recordings")


def copy_path(connection_id: str) -> Path:
    return RECORDINGS_DIR / f"{connection_id}.log"


def keep_copy(source: Path, connection_id: str) -> None:
    """Keep what the view reads of the recording: its end, when it is larger."""
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - traceview.READ_MAX))
        data = f.read(traceview.READ_MAX)
    if size > traceview.READ_MAX:
        data = data[data.find(b"\n") + 1 :]  # not half a line
    path = copy_path(connection_id)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def drop(connection_ids: set[str]) -> None:
    """The copies of connections that are gone."""
    for connection_id in connection_ids:
        with contextlib.suppress(OSError):
            copy_path(connection_id).unlink(missing_ok=True)


def drop_others(named: set[str]) -> None:
    """Delete the copies (and half-written ones) of every connection not named."""
    for path in [*RECORDINGS_DIR.glob("*.log"), *RECORDINGS_DIR.glob("*.tmp")]:
        if path.stem not in named:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


def answers_without_faults(connection_id: str) -> bool:
    """False when the copy holds requests but not one answer: with the faults left out,
    nothing could be played. A copy that is gone or empty is another matter."""
    try:
        found = read_exchanges(copy_path(connection_id))
    except (OSError, ValueError):
        return True
    return not found or Replay(found, faults=False).known > 0


def read_exchanges(path: Path) -> list[exchanges.Exchange]:
    entries, _cut = traceview.load(path)
    return exchanges.modbus(entries)


def not_recorded(replay: Replay, register_entities: str) -> list[str]:
    """The names of the register entities whose request the recording does not hold."""
    return [
        e.name
        for e in parse_entities(register_entities)
        if not replay.has(e.unit, struct.pack(">BHH", e.function, e.address, e.count))
    ]


class RecordingLink(modbus.Link):
    """Takes Modbus TCP frames and answers them from the recording."""

    def __init__(self, replay: Replay) -> None:
        super().__init__()
        self.replay = replay
        self._open = False
        self._pending: set[asyncio.TimerHandle] = set()

    @property
    def is_open(self) -> bool:
        return self._open

    async def open(self, timeout: float) -> None:
        self.buffer.clear()
        self._open = True

    async def write(self, data: bytes) -> None:
        if not self._open:
            raise ConnectionError("connection to the device closed")
        tid, _, _, unit = struct.unpack(">HHHB", data[:7])
        answer, delay = self.replay.answer(unit, data[7:])
        if answer is None:  # silent, as the device was
            return
        frame = struct.pack(">HHHB", tid, 0, len(answer) + 1, unit) + answer
        if not delay:
            self._received(frame)
            return

        def deliver() -> None:
            self._pending.discard(handle)
            self._received(frame)

        handle = asyncio.get_running_loop().call_later(delay, deliver)
        self._pending.add(handle)

    async def close(self) -> None:
        for handle in self._pending:
            handle.cancel()
        self._pending.clear()
        self.buffer.clear()
        self._open = False
        self._lost()


class PlaybackProxy(modbus.ModbusProxy):
    """A Modbus proxy that loads the copy of its recording first. Without a usable copy it
    does not listen and says why."""

    replay: Replay | None = None
    missing = False

    async def run(self) -> None:
        try:
            await self._load()
        except asyncio.CancelledError:
            await self._shutdown()  # a tool's request may be waiting already
            raise
        await super().run()

    async def _load(self) -> None:
        try:
            found = await asyncio.to_thread(read_exchanges, copy_path(self.c.id))
        except (OSError, ValueError) as err:
            _LOGGER.warning("%s: recording not read: %s", self.c.name, err)
            found = []
        # no unit map here: the proxy has mapped a client's unit before it asks its device
        replay = Replay(found, faults=self.c.replay_faults)
        if not replay.known:
            self.missing, self._stopped = True, True  # who asks is told at once
            self.listen_error = "the recording is missing"
            self.on_event("error", "recording_missing", file=self.c.replay_name)
            await self._shutdown()  # ... also who asked while the copy was read
            await asyncio.Event().wait()  # until the connection is changed or switched off
        self.replay = replay
        self.paths = [modbus._Path(self.c, RecordingLink(replay))]

    def not_recorded(self, register_entities: str) -> list[str]:
        """The names of the register entities whose request the recording does not hold."""
        return not_recorded(self.replay, register_entities) if self.replay else []

    def recording(self) -> dict[str, Any]:
        replay = self.replay
        return {
            "name": self.c.replay_name,
            "known": replay.known if replay else 0,
            "requests": replay.requests if replay else 0,
            "unknown": replay.unknown if replay else 0,
            "missing": self.missing,
            "not_recorded": self.not_recorded(self.c.register_entities),
        }
