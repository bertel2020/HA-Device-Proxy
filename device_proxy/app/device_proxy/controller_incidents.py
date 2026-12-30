"""Trace files and incidents: what went over a connection before and after something went wrong."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections import deque

from . import uploads
from .config import readable_alias
from .controller_state import _LOGGER, ControllerState
from .events import Event
from .model import (
    Connection,
)
from .trace import (
    POST_MAX,
    Chunk,
    Incident,
    IncidentBuffer,
    recording_stem,
    write_incident,
)


class IncidentsPart(ControllerState):
    # traces

    def _file_names(self) -> dict[str, str]:
        """Connection id → the name of its recording files, for every connection: numbered in
        the order of the configuration, and kept while the connection keeps its name, so one
        that is switched off or deleted does not hand its name ("pump_1") to another of the
        same name ("Pump-1" is "pump_1_2"), whose recordings would then end up among its
        files, and the oldest of them deleted."""
        names: dict[str, str] = {}
        taken: set[str] = set()
        bases = {c.id: readable_alias(c.name, set()) for c in self.config.connections}
        for c in self.config.connections:  # first those that have one for this name
            base, name = self._kept_names.get(c.id, ("", ""))
            if base == bases[c.id] and name not in taken:
                names[c.id] = name
                taken.add(name)
        for c in self.config.connections:
            if c.id not in names:
                names[c.id] = readable_alias(c.name, taken)
        kept = {i: (bases[i], name) for i, name in names.items()}
        if any(self._kept_names.get(i) != entry for i, entry in kept.items()):
            self._kept_names.update(kept)  # the deleted ones stay, for a restore
            self._save_names()
        return {c.id: names[c.id] for c in self.config.connections}

    def _load_names(self) -> dict[str, tuple[str, str]]:
        try:
            data = json.loads(self.names_file.read_text(encoding="utf-8"))
            return {str(i): (str(base), str(name)) for i, (base, name) in data.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _save_names(self) -> None:
        tmp = self.names_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self._kept_names), encoding="utf-8")
            os.replace(tmp, self.names_file)
        except OSError as err:  # kept in memory until the next change
            _LOGGER.warning("Names of the recordings not saved: %s", err)

    def _trace_names(self) -> list[tuple[Connection, str]]:
        """Enabled connection → the name of its recording files."""
        names = self._file_names()
        return [(c, names[c.id]) for c in self.active + self.config.proxied if c.enabled]

    def _trace_files(self) -> list[dict[str, object]]:
        """The recordings, each with the connection it belongs to (if it still exists)."""
        owner = {name: connection_id for connection_id, name in self._file_names().items()}
        files = []
        for f in self.trace.files():
            name = str(f["name"])
            entry = {**f, "connection": owner.get(recording_stem(name))}
            if name.startswith(uploads.PREFIX):
                entry["uploaded"] = True
            files.append(entry)
        return files

    def trace_connection(self, file_name: str) -> str | None:
        """The id of the connection a recorded file belongs to."""
        stem = recording_stem(file_name)
        return next((i for i, name in self._file_names().items() if name == stem), None)

    async def _trace_tick(self) -> None:
        settings = self.config.settings
        named = self._trace_names()
        aliases = {c.alias: (name, c.trace) for c, name in named}
        new = await self.trace.poll(aliases, settings.trace_file_mb << 20, settings.trace_keep)
        await self._incident_tick(named, new)

    # incidents: what went over a connection before and after something went wrong

    async def _incident_tick(
        self, named: list[tuple[Connection, str]], new: dict[str, list[Chunk]]
    ) -> None:
        wanted = {c.id: c for c, _ in named if c.incident}
        self._incident_names.update({c.id: name for c, name in named if c.incident})
        for connection_id in list(self.incidents):
            if connection_id not in wanted:  # switched off: what runs is still saved
                await self._save_incident(connection_id, now_over=True)
                del self.incidents[connection_id]
                self._incident_events.pop(connection_id, None)
                self._silent.discard(connection_id)
                self._incident_names.pop(connection_id, None)
        for connection_id, c in wanted.items():
            buffer = self.incidents.get(connection_id)
            if buffer is None:
                buffer = self.incidents[connection_id] = IncidentBuffer()
            buffer.pre_seconds = c.incident_pre_s
            buffer.post_seconds = c.incident_post_s
            buffer.post_max = max(POST_MAX, c.incident_post_s)
            buffer.add(new.get(c.alias, []))
            self._incident_silence(c, buffer)
            await self._save_incident(connection_id)

    def _incident_event(self, event: Event) -> None:
        """An event of the log: noted for the connection's file, and maybe its trigger."""
        for connection_id, buffer in self.incidents.items():
            c = self.config.connection(connection_id)
            if c is None:
                continue
            # ser2net ending is the matter of every connection it serves
            shared = event.connection is None and event.kind == "ser2net_restart"
            if event.connection != connection_id and not (shared and c.kind == "serial"):
                continue
            self._note_incident(connection_id, event.ts, event.message)
            if event.kind in c.incident_kinds:
                buffer.trigger(event.kind)

    def _incident_silence(self, c: Connection, buffer: IncidentBuffer) -> None:
        """A trigger once, when an open serial device has been silent for its minutes."""
        if c.kind != "serial" or not c.silence_minutes:
            return
        now = time.time()
        port = self.status.get(c.alias)
        quiet = self._quiet_since(c, bool(port and port.clients), now)
        if quiet is None or now - quiet < c.silence_minutes * 60:
            self._silent.discard(c.id)
        elif c.id not in self._silent:
            self._silent.add(c.id)
            # what was heard last is older than the lead: take it from the live lines
            last = list(self.trace.live.get(c.alias, ()))
            text = f"no data for {c.silence_minutes} min"
            self._incident_fault(c.id, "no_data", text, lead=last)

    def _incident_fault(
        self, connection_id: str, kind: str, text: str, *, lead: list[Chunk] | None = None
    ) -> None:
        """A trigger that is not an event of the log."""
        buffer = self.incidents.get(connection_id)
        c = self.config.connection(connection_id)
        if buffer is None or c is None:
            return
        self._note_incident(connection_id, time.time(), text)
        if kind in c.incident_kinds:
            buffer.trigger(kind, lead=lead)

    def _note_incident(self, connection_id: str, ts: float, text: str) -> None:
        self._incident_events.setdefault(connection_id, deque(maxlen=200)).append((ts, text))

    def capture_incident(self, connection_id: str) -> int:
        """Save the last seconds by hand; the seconds until the file is there."""
        buffer = self.incidents.get(connection_id)
        if buffer is None:
            raise ValueError("the capture of incidents is not running for this connection")
        self._note_incident(connection_id, time.time(), "saved by hand")
        buffer.trigger("manual", force=True)
        return round(buffer.post_seconds)

    async def _save_incident(self, connection_id: str, *, now_over: bool = False) -> None:
        buffer = self.incidents[connection_id]
        incident = buffer.take(now_over=now_over)
        name = self._file_names().get(connection_id) or self._incident_names.get(connection_id)
        if incident is None or name is None:
            return
        # the events of the whole lead, also those before the first frame in it
        lead = incident.triggers[0][0] - buffer.pre_seconds
        since = min([lead, *(chunk.ts for chunk in incident.chunks)])
        events = [e for e in self._incident_events.get(connection_id, ()) if e[0] >= since]
        try:
            await asyncio.to_thread(self._write_incident, name, incident, events)
            self._incident_failed.discard(connection_id)
        except OSError as err:  # e.g. a full disk
            if connection_id not in self._incident_failed:
                self._incident_failed.add(connection_id)
                _LOGGER.warning("Incident of %s not written: %s", name, err)

    def _write_incident(
        self, name: str, incident: Incident, events: list[tuple[float, str]]
    ) -> None:
        write_incident(self.trace.record_dir, name, incident, events=events)

    def live(self, connection_id: str, limit: int = 200) -> list[Chunk]:
        c = self.config.connection(connection_id)
        if c is None:
            return []
        return list(self.trace.live.get(c.alias, ()))[-limit:]
