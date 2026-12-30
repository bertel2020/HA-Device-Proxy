"""What a person starts by hand: scans, the meter check, detection, EnOcean, replay."""

from __future__ import annotations

import asyncio
import struct
import time
from collections.abc import Coroutine
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import esp, model, playback, testcase, uploads
from .admin import AdminError
from .controller_state import _LOGGER, ApplyResult, ControllerState
from .detect import detect
from .enocean import EnOceanProxy
from .enocean_tools import Capture, parse_frame, sendable
from .exchanges import Exchange
from .meter import Analysis, analyze
from .modbus import (
    DEVICE_ID_REQUEST,
    EXC_PATH,
    EXC_TARGET,
    SUNSPEC_BASES,
    SUNSPEC_COMMON,
    ModbusProxy,
    device_id,
    is_sunspec,
    read_result,
    sunspec_common,
    write_pdu,
)
from .model import (
    AppConfig,
    Connection,
    new_id,
    parse_sender_names,
    parse_unit_map,
)
from .onewire import OneWireProxy
from .replay import Replay
from .trace import recording_stem

ANALYZE_SECONDS = 30  # of trace the meter check looks at
JOBS_KEPT = 20  # finished tool runs kept for the web interface
IDENTIFY_MAX = 16  # units the scan asks who they are


def _timeout_for(found: list[Exchange]) -> int:
    """The request timeout for a test connection without an owner: the app's usual one, or
    the longest answer of the recording and a second on top."""
    longest = max((int(e.ms or 0) for e in found if e.answer is not None), default=0)
    return min(max(Connection.request_timeout_ms, longest + 1000), 60000)


class ToolsPart(ControllerState):
    # tools

    def analyze(self, connection_id: str) -> dict[str, object]:
        """What the device sent in the last seconds, read as a smart meter (SML or D0)."""
        return self.meter(connection_id).to_dict()

    def meter(self, connection_id: str) -> Analysis:
        c = self.config.connection(connection_id)
        if c is None:
            return Analysis()
        cutoff = time.time() - ANALYZE_SECONDS
        data = b"".join(
            ch.data
            for ch in self.trace.live.get(c.alias, ())
            if ch.direction == "rx" and ch.ts >= cutoff
        )
        return analyze(data)

    async def modbus_read(
        self, connection_id: str, unit: int, function: int, address: int, count: int
    ) -> dict[str, object]:
        """Read registers or coils through a Modbus connection's proxy (in turn with the
        clients)."""
        proxy = self._modbus(connection_id)
        limit = 125 if function in (3, 4) else 2000
        if function not in (1, 2, 3, 4) or not 1 <= count <= limit:
            raise ValueError(f"function 1 to 4, 1 to {limit} values")
        if not 1 <= unit <= 255 or not 0 <= address <= 65535 or address + count > 65536:
            raise ValueError("unit 1 to 255, address 0 to 65535")
        started = time.monotonic()
        answer = await proxy.ask(unit, struct.pack(">BHH", function, address, count))
        result = read_result(function, count, answer)
        return {**result, "time_ms": round((time.monotonic() - started) * 1000, 1)}

    async def modbus_write(
        self, connection_id: str, unit: int, function: int, address: int, values: list[int]
    ) -> dict[str, object]:
        """Write coils or registers through a Modbus connection's proxy, then read them back.
        A connection whose write access is "none" stays locked for the tool too."""
        proxy = self._modbus(connection_id)
        if proxy.c.write_access == "none":
            raise ValueError("writing is locked for this connection")
        if not 1 <= unit <= 255:
            raise ValueError("unit 1 to 255")
        pdu = write_pdu(function, address, values)
        started = time.monotonic()
        answer = await proxy.ask(unit, pdu)
        time_ms = round((time.monotonic() - started) * 1000, 1)
        if not answer or answer[0] & 0x80:
            code = answer[1] if answer and len(answer) > 1 else None
            result: dict[str, object] = {"ok": False, "exception": code, "time_ms": time_ms}
        else:
            result = {"ok": True, "time_ms": time_ms}
        self.events.emit(
            "info" if result["ok"] else "warning",
            "tool_write" if result["ok"] else "tool_write_failed",
            connection=connection_id,
            unit=unit,
            function=function,
            address=address,
            values=" ".join(str(v) for v in values[:8]) + (" …" if len(values) > 8 else ""),
        )
        if result["ok"]:
            back = await proxy.ask(
                unit,
                struct.pack(">BHH", 1 if function in (5, 15) else 3, address, len(values)),
            )
            result["readback"] = read_result(1 if function in (5, 15) else 3, len(values), back)
        return result

    def start_scan(self, connection_id: str, first: int, last: int, timeout_ms: int) -> str:
        """Find the unit ids that answer, e.g. on an RS485 bus."""
        proxy = self._modbus(connection_id)
        if not 1 <= first <= last <= 247 or not 50 <= timeout_ms <= 5000:
            raise ValueError("units 1 to 247, timeout 50 to 5000 ms")
        job_id = self._new_job(connection_id, "scan", last - first + 1)
        self._spawn(job_id, self._scan(job_id, proxy, range(first, last + 1), timeout_ms / 1000))
        return job_id

    def _enocean(self, connection_id: str) -> EnOceanProxy:
        proxy = self.proxies.get(connection_id)
        if not isinstance(proxy, EnOceanProxy):
            raise ValueError("the connection is not active")
        return proxy

    async def onewire_scan(self, connection_id: str) -> dict[str, Any]:
        """Search the 1-Wire bus now, not the owserver's cached list."""
        proxy = self.proxies.get(connection_id)
        if not isinstance(proxy, OneWireProxy):
            raise ValueError("the connection is not active")
        return await proxy.scan()

    def onewire_forget(self, connection_id: str, device: str) -> bool:
        """A 1-Wire device taken off the bus on purpose: not missing any more."""
        proxy = self.proxies.get(connection_id)
        if not isinstance(proxy, OneWireProxy):
            raise ValueError("the connection is not active")
        return proxy.forget(device)

    def testcase(self, connection_id: str, anonymised: bool) -> dict[str, Any]:
        """The connection's last frames as a test case (testcase.py)."""
        c = self.config.connection(connection_id)
        if c is None:
            raise ValueError("no such connection")
        proxy = self.proxies.get(connection_id)
        base_id = proxy.base_id or proxy.known_base_id if isinstance(proxy, EnOceanProxy) else None
        chunks = list(self.trace.live.get(c.alias, ()))
        return testcase.build(c, chunks, base_id=base_id, anonymised=anonymised)

    def enocean_senders(self, connection_id: str) -> list[dict[str, Any]]:
        names = parse_sender_names(self.config.settings.sender_names)
        return [
            {**row, "name": names.get(row["id"], "")}
            for row in self._enocean(connection_id).senders_list()
        ]

    async def enocean_send(self, connection_id: str, text: str) -> dict[str, object]:
        """Send one frame as the app; the gateway's answer, if the frame expects one."""
        proxy = sendable(self._enocean(connection_id))
        frame = parse_frame(proxy.protocol, text)
        answer = await proxy.request(frame)
        return {
            "sent": frame.hex(" ").upper(),
            "answer": answer.hex(" ").upper() if answer else None,
        }

    async def enocean_test(self, connection_id: str, count: int) -> dict[str, object]:
        if not 1 <= count <= 100:
            raise ValueError("count: 1 to 100")
        return await sendable(self._enocean(connection_id)).gateway_test(count)

    async def enocean_base_id(self, connection_id: str, text: str) -> dict[str, object]:
        """Change the gateway's base ID; the answer and the base ID read back."""
        proxy = sendable(self._enocean(connection_id))
        raw = esp.parse_base_id(text)
        result = await proxy.set_base_id(raw)
        self.events.emit(
            "info" if result == "ok" else "warning",
            "base_id_set" if result == "ok" else "base_id_failed",
            connection=proxy.c.id,
            base_id=raw.hex("-").upper(),
            result=result,
        )
        return {
            "result": result,
            "base_id": proxy.base_id,
            "writes_left": proxy.base_id_writes_left,
        }

    def enocean_switch(self, connection_id: str, to: str) -> dict[str, object]:
        """Switch a gateway to its fallback or back by hand."""
        proxy = self._enocean(connection_id)
        proxy.switch(to)
        return {"active": proxy.active}

    async def enocean_promote(
        self, connection_id: str, old: str, names: bool = False
    ) -> ApplyResult:
        """The fallback's hardware becomes the gateway's (e.g. the gateway broke): the
        connection keeps its port, clients and history, and its clients stay connected; the
        old hardware goes to the fallback's connection, which is then switched off, kept as
        fallback or deleted. names: the two names are swapped too (they name the hardware)."""
        if old not in ("off", "keep", "delete"):
            raise ValueError("old: off, keep or delete")
        swapped: list[tuple[str, str]] = []

        def build(config: AppConfig) -> AppConfig:
            main = config.connection(connection_id)
            fallback = config.connection(main.fallback) if main and main.fallback else None
            if main is None or fallback is None:
                raise ValueError("the gateway has no fallback")
            mine = {f: getattr(main, f) for f in model.GATEWAY_HARDWARE}
            theirs = {f: getattr(fallback, f) for f in model.GATEWAY_HARDWARE}
            if names:
                mine["name"], theirs["name"] = main.name, fallback.name
            config = config.with_connection(replace(main, **theirs))
            config = config.with_connection(
                replace(fallback, **mine, enabled=fallback.enabled and old != "off")
            )
            if old == "delete":
                config = config.without_connection(fallback.id)
            config.validate()
            swapped[:] = [(fallback.upstream, main.upstream)]
            return config

        result = await self.apply(build, "ui")
        new, previous = swapped[0]
        self.events.emit(
            "info",
            "enocean_fallback_promoted",
            connection=connection_id,
            new=new,
            old=previous,
            action=old,
            names=names,
        )
        return result

    # a connection that answers from a recording

    async def create_test(
        self,
        source: Path,
        found: list[Exchange],
        name: str,
        port: int,
        *,
        faults: bool,
        test_entities: bool,
    ) -> dict[str, Any]:
        """A test connection with its own copy of the recording. ValueError: why it cannot."""
        owner_id = self.trace_connection(source.name)
        owner = self.config.connection(owner_id) if owner_id else None
        replay = Replay(found, faults=faults)
        if not replay.known:
            raise ValueError("no Modbus request with an answer in this file")
        if not name:
            stem = recording_stem(source.name).removeprefix(uploads.PREFIX)
            name = f"Test: {owner.name if owner else stem}"[: model.NAME_MAX]
        connection = Connection.from_dict(
            {
                "id": new_id(),
                "name": name,
                "port": port,
                "kind": "modbus",
                "link": "recording",
                "replay_name": source.name,
                "replay_faults": faults,
                "max_clients": 10,
                "request_timeout_ms": owner.request_timeout_ms if owner else _timeout_for(found),
                "test_entities": test_entities,
                "unit_map": owner.unit_map if owner else "",
                "register_entities": owner.register_entities if owner else "",
            }
        )

        def build(config: AppConfig) -> AppConfig:
            config = config.with_connection(connection)
            config.validate()
            return config

        build(self.config)  # a wrong name or port: nothing is copied
        if problem := self.port_problem(connection):
            raise model.ValidationError({"port": f"port {port} cannot be opened: {problem}"})
        self.copying.add(connection.id)  # not yet named: housekeeping leaves it alone
        try:
            await asyncio.to_thread(playback.keep_copy, source, connection.id)
            await self.apply(build, "ui")
        finally:
            self.copying.discard(connection.id)
            if self.config.connection(connection.id) is None:  # not saved
                playback.drop({connection.id})
        missing = playback.not_recorded(replay, connection.register_entities)
        return {"id": connection.id, "not_recorded": missing}

    # a recording played back as a device

    async def start_replay(
        self, file: str, exchanges: list[Exchange], port: int, *, faults: bool
    ) -> dict[str, Any]:
        """One at a time: a new one ends the one that runs. ValueError: why it cannot."""
        owner = self.trace_connection(file)
        connection = owner and self.config.connection(owner)
        unit_map = parse_unit_map(connection.unit_map) if connection else {}
        replay = Replay(exchanges, faults=faults, unit_map=unit_map)
        replay.refuse = self.known_clients.refused
        if not replay.known:
            raise ValueError("no Modbus request with an answer in this file")
        async with self._lock:
            used = dict(model.RESERVED_PORTS)
            used[self.config.settings.enocean_status_port] = "the EnOcean status"
            for c in self.config.connections:
                used[c.port] = c.name
                if c.kind == "onewire" and c.http_port:
                    used[c.http_port] = c.name
            if port in used:
                raise ValueError(f"port {port} is used by {used[port]}")
            await self._end_replay()
            replay.file = file
            try:
                await replay.start(port, self.config.settings.access)
            except OSError as err:
                raise ValueError(f"port {port} cannot be opened: {err.strerror or err}") from None
            replay.on_end = self._replay_over
            self.replay = replay
            self.events.emit("info", "replay_started", file=file, port=port)
            return replay.to_dict()

    def _replay_over(self) -> None:
        """Its time is up."""
        task = asyncio.create_task(self.stop_replay())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop_replay(self) -> None:
        async with self._lock:
            await self._end_replay()

    async def _end_replay(self) -> None:
        replay, self.replay = self.replay, None
        if replay is None:
            return
        await replay.stop()
        self.events.emit(
            "info",
            "replay_stopped",
            file=replay.file,
            requests=replay.requests,
            unknown=replay.unknown,
        )

    def start_capture(self, connection_id: str, exclusive_peer: str | None) -> dict[str, object]:
        proxy = self._enocean(connection_id)
        capture = self.captures.start(proxy, exclusive_peer, self._file_names().get(proxy.c.id))
        self.events.emit(
            "info",
            "capture_locked" if exclusive_peer else "capture_started",
            connection=proxy.c.id,
            name=proxy.c.name,
            file=capture.path.name,
            peer=exclusive_peer,
        )
        return capture.to_dict()

    def stop_capture(self) -> dict[str, object] | None:
        capture = self.captures.stop()
        if capture is None:
            return None
        self.events.emit(
            "info",
            "capture_stopped",
            connection=capture.connection,
            name=capture.name,
            file=capture.path.name,
            frames=capture.frames,
        )
        return capture.to_dict()

    def _capture_full(self, capture: Capture) -> None:
        self.events.emit(
            "warning",
            "capture_full",
            connection=capture.connection,
            name=capture.name,
            file=capture.path.name,
            frames=capture.frames,
        )

    def _capture_failed(self, capture: Capture, error: str) -> None:
        self.events.emit(
            "error",
            "capture_failed",
            connection=capture.connection,
            name=capture.name,
            file=capture.path.name,
            frames=capture.frames,
            error=error,
        )

    def _modbus_proxy(self, connection_id: str) -> ModbusProxy | None:
        """The running proxy of a Modbus connection, for units routed to it; never a test
        connection's, whose values are recorded ones."""
        proxy = self.proxies.get(connection_id)
        return proxy if isinstance(proxy, ModbusProxy) and not proxy.c.is_test else None

    def _modbus(self, connection_id: str) -> ModbusProxy:
        proxy = self.proxies.get(connection_id)
        if not isinstance(proxy, ModbusProxy):
            raise ValueError("the connection is not active")
        return proxy

    def running_jobs(self, connection_id: str) -> dict[str, str]:
        """The tool runs of this connection still running, as tool → job id: a page opened
        again (or another browser) follows a run started before."""
        return {
            str(j["tool"]): job_id
            for job_id, j in self.jobs.items()
            if j.get("connection") == connection_id and j["state"] == "running" and "tool" in j
        }

    def _new_job(self, connection_id: str, tool: str, total: int) -> str:
        """A tool run, one at a time per connection; finished ones beyond the last 20 go."""
        if any(
            j.get("connection") == connection_id and j["state"] == "running"
            for j in self.jobs.values()
        ):
            raise ValueError("already running")
        finished = [k for k, j in self.jobs.items() if j["state"] != "running"]
        for key in finished[: max(0, len(finished) - JOBS_KEPT)]:
            del self.jobs[key]
        job_id = new_id()
        self.jobs[job_id] = {
            "connection": connection_id,
            "tool": tool,
            "state": "running",
            "done": 0,
            "total": total,
            "results": [],
        }
        return job_id

    def _spawn(self, job_id: str, coro: Coroutine[Any, Any, None]) -> None:
        """A tool run in the background, kept referenced until it ends (asyncio holds it
        weakly); an unexpected error ends the run instead of leaving it running forever."""

        async def run() -> None:
            try:
                await coro
            except Exception as err:
                _LOGGER.exception("Tool run failed")
                job = self.jobs.get(job_id)
                if job is not None and job.get("state") == "running":
                    job["state"], job["error"] = "failed", str(err) or type(err).__name__

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _scan(self, job_id: str, proxy: ModbusProxy, units: range, timeout: float) -> None:
        job = self.jobs[job_id]
        found: list[dict[str, object]] = []
        job["results"] = found
        try:
            for done, unit in enumerate(units, 1):
                answer = await proxy.ask(unit, b"\x03\x00\x00\x00\x01", timeout=timeout, retries=0)
                job["done"] = done
                code = answer[1] if answer and answer[0] & 0x80 and len(answer) > 1 else None
                if code == EXC_PATH:
                    raise ConnectionError(proxy.stats.last_error or "device not reachable")
                if answer and code != EXC_TARGET:
                    found.append({"unit": unit, "exception": code})
            job["phase"] = "identify"
            for entry in found[:IDENTIFY_MAX]:
                entry.update(
                    await self._identify(proxy, int(str(entry["unit"])), max(timeout, 1.0))
                )
            job["state"] = "done"
        except (OSError, ConnectionError) as err:
            job["state"], job["error"] = "failed", str(err)
        except asyncio.CancelledError:
            job["state"], job["error"] = "failed", "stopped"
            raise

    @staticmethod
    async def _identify(proxy: ModbusProxy, unit: int, timeout: float) -> dict[str, object]:
        """What a unit the scan found says about itself: its device identification and, for
        inverters and meters, the SunSpec common model."""
        info: dict[str, object] = {}
        ident = device_id(await proxy.ask(unit, DEVICE_ID_REQUEST, timeout=timeout, retries=0))
        if ident:
            info["ident"] = ident
        for base in SUNSPEC_BASES:
            mark = await proxy.ask(
                unit, struct.pack(">BHH", 3, base, 2), timeout=timeout, retries=0
            )
            if is_sunspec(mark):
                common = await proxy.ask(
                    unit,
                    struct.pack(">BHH", 3, base + 2, SUNSPEC_COMMON),
                    timeout=timeout,
                    retries=0,
                )
                info["sunspec"] = {"base": base, **sunspec_common(common)}
                break
        return info

    def start_detect(self, connection_id: str) -> str:
        """Find the baud rate of a pushing meter; ser2net lets go of the device meanwhile."""
        c = self.config.connection(connection_id)
        if c is None:
            raise ValueError("no such connection")
        if c.kind != "serial" or not c.uses_device:
            raise ValueError("only for a serial device of this host")
        if connection_id in self._paused:  # both would switch the port off and on again
            raise ValueError("a tool or a restart is using the connection right now")
        job_id = self._new_job(connection_id, "detect", 0)  # may refuse: nothing paused then
        self._paused.add(c.id)  # now, not once the job runs: a restart in between waits
        self._spawn(job_id, self._detect(job_id, c))
        return job_id

    async def _detect(self, job_id: str, c: Connection) -> None:
        job = self.jobs[job_id]
        self._paused.add(c.id)
        keeper = self._keepers.pop(c.id, None)
        if keeper is not None:
            keeper.cancel()
        try:
            await self.admin.command(f"setportenable {c.alias} off")
            await asyncio.sleep(0.5)  # let ser2net close the device

            def progress(done: int, total: int, candidate: object) -> None:
                job["done"], job["total"] = done, total

            results = await asyncio.to_thread(detect, c.device, progress)
            job["results"] = [r.to_dict() for r in results]
            job["state"] = "done"
        except (OSError, AdminError) as err:
            job["state"], job["error"] = "failed", str(err)
        finally:
            self._paused.discard(c.id)
            current = self.config.connection(c.id)  # it may have been switched off meanwhile
            if current is not None and current.enabled:
                try:
                    await self.admin.command(f"setportenable {c.alias} on")
                except AdminError as err:
                    _LOGGER.warning("Could not switch %s on again: %s", c.name, err)
            self._reconcile_keepers()
