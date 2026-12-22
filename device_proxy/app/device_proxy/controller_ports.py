"""Serial devices and ser2net's ports: presence, status, stuck clients, keeping open."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import json
import os
import socket
import time

from .admin import AdminError, PortStatus
from .controller_state import _LOGGER, Activity, ControllerState
from .devices import (
    device_for,
    fingerprint,
    line_counters,
    moved,
    scan,
    set_low_latency,
)
from .model import (
    Connection,
)

STUCK_BYTES = 4096  # a client with this much waiting ...
STUCK_SECONDS = 30  # ... for this long does not read
KEEP_OPEN_RETRY = 5  # seconds
INTERNAL_LINGER = 10.0  # s an own client's address stays known after it closed


class PortsPart(ControllerState):
    def port_problem(self, c: Connection, port: int | None = None) -> str | None:
        """Why the connection's port (or another of its ports: the HTTP port) cannot be
        opened right now (another program has it), None when it can or when this app holds
        it for this connection already."""
        port = c.port if port is None else port
        current = self.config.connection(c.id)
        if (
            current
            and current.enabled
            and current.bind == c.bind
            and port in (current.port, current.http_port)
        ):
            return None  # this connection's own port
        host = c.bind or ("127.0.0.1" if self.config.settings.listen == "local" else "")
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the servers do
            try:
                sock.bind((host, port))
            except PermissionError:
                return None  # a low port, not the app's question here
            except OSError as err:
                if err.errno == errno.EADDRINUSE:
                    return "in use by another program"
                if err.errno == errno.EADDRNOTAVAIL:
                    return "the bind address is not on this host"
                return None
        # a program listening on one address only may leave the bind above free
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex((host or "127.0.0.1", port)) == 0:
                return "in use by another program"
        return None

    # devices

    def check_devices(self) -> None:
        prints = dict(self.prints)
        back: set[str] = set()
        for c in self.with_device:
            if not c.enabled:
                self.present.pop(c.id, None)
                continue
            present = os.path.exists(c.device)
            before = self.present.get(c.id)
            self.present[c.id] = present
            device = device_for(c.device, self.devices) if present else None
            if device is not None and (print_ := fingerprint(device)):
                prints[c.id] = print_
            if present == before:
                continue
            if present:
                back.add(c.id)
                kind = "device_back" if before is False else "device"
                self.events.emit(
                    "info",
                    kind,
                    connection=c.id,
                    name=c.name,
                    device=c.device,
                    target=os.path.realpath(c.device),
                )
            else:
                self.events.emit(
                    "warning", "device_missing", connection=c.id, name=c.name, device=c.device
                )
        self._save_prints(prints)
        if back:
            self._apply_latency(back)

    def _save_prints(self, prints: dict[str, dict[str, str]]) -> None:
        prints = {k: v for k, v in prints.items() if self.config.connection(k)}
        if prints == self.prints:
            return
        self.prints = prints
        try:
            self.prints_file.write_text(json.dumps(prints), encoding="utf-8")
        except OSError as err:
            _LOGGER.debug("Adapters not saved: %s", err)

    def moved_to(self, c: Connection) -> list[dict[str, object]]:
        """A missing device's adapter plugged in elsewhere: the free adapters it may be."""
        print_ = self.prints.get(c.id)
        if not c.uses_device or self.present.get(c.id) is not False or not print_:
            return []
        paths = [o.device for o in self.config.connections if o.uses_device]
        used = {*paths, *(os.path.realpath(p) for p in paths)}
        return [d.to_dict() for d in moved(print_, self.devices, used)]

    async def _device_tick(self) -> None:
        self.devices = await asyncio.to_thread(scan)
        self.check_devices()
        self.events.flush_bursts()

    def _apply_latency(self, only: set[str] | None = None) -> None:
        """The FTDI latency of 1 ms; again for `only` these connections when their adapter came
        back (plugged in again, a USB reset): the kernel starts it at 16 ms."""
        for c in self.with_device:
            if only is not None and c.id not in only:
                continue
            if not (c.enabled and c.low_latency):
                self.latency.pop(c.id, None)
                continue
            result = set_low_latency(c.device)
            if result != self.latency.get(c.id) and result == "read_only":
                self.events.emit("warning", "latency_read_only", connection=c.id, name=c.name)
            self.latency[c.id] = result

    # status and stuck clients

    async def read_status(self) -> None:
        if not self.admin.connected.is_set():
            return
        try:
            ports = await self.admin.showport()
        except AdminError as err:
            _LOGGER.debug("Status not read: %s", err)
            return
        self.status = {p.alias: p for p in ports}
        # clients ser2net dropped without a word (a restart): no entry stays for ever
        live = {(p.alias, cl.address) for p in ports for cl in p.clients}
        recent = time.time() - 60  # just connected, maybe not in this answer yet
        self.client_since = {
            k: since for k, since in self.client_since.items() if k in live or since > recent
        }
        now = time.monotonic()
        for port in ports:
            self._rate(port.alias, port.bytes_from_device, port.bytes_to_device, now)
            c = self._connection(port.alias)
            if c is not None:
                await self._check_stuck(c, port, now)
                if port.clients and self.present.get(c.id):
                    await self._read_line_errors(c)

    def _rate(self, alias: str, rx: int, tx: int, now: float) -> None:
        before = self.rates.get(alias)
        if before is None or rx < before[1] or tx < before[2]:
            self.rates[alias] = (now, rx, tx, 0.0, 0.0)
            return
        seconds = max(now - before[0], 0.001)
        self.rates[alias] = (
            now,
            rx,
            tx,
            (rx - before[1]) / seconds,
            (tx - before[2]) / seconds,
        )

    async def _read_line_errors(self, c: Connection) -> None:
        counters = await asyncio.to_thread(line_counters, c.device)
        if counters is None:
            self.line_errors[c.id] = None
            return
        base = self._line_base.get(c.id)
        if base is None or any(counters[k] < base[k] for k in counters):
            base = self._line_base[c.id] = counters  # first read or the adapter came back
            self.line_seen.pop(c.id, None)
        delta = {k: counters[k] - base[k] for k in counters}
        before = self.line_errors.get(c.id) or {}
        if sum(delta.values()) > sum(before.values()):
            self.events.emit("warning", "line_errors", connection=c.id, name=c.name, **delta)
            self._line_rise[c.id] = time.time()
        self.line_errors[c.id] = delta

    async def _check_stuck(self, c: Connection, port: PortStatus, now: float) -> None:
        activity = self.activity.setdefault(c.id, Activity())
        current = {client.address for client in port.clients}
        for address in list(activity.stuck_since):
            if address not in current:
                activity.stuck_since.pop(address)
                activity.stuck_reported.discard(address)
        for client in port.clients:
            if client.address in self.internal:
                continue
            if client.queued < STUCK_BYTES:
                activity.stuck_since.pop(client.address, None)
                activity.stuck_reported.discard(client.address)
                continue
            since = activity.stuck_since.setdefault(client.address, now)
            if now - since < STUCK_SECONDS or client.address in activity.stuck_reported:
                continue
            activity.stuck_reported.add(client.address)
            self.events.emit(
                "warning",
                "client_stuck",
                connection=c.id,
                name=c.name,
                address=client.address,
                queued=client.queued,
            )
            if c.stuck_disconnect:
                # ser2net can only disconnect all clients of a connection, not one
                try:
                    await self.admin.disconnect(c.alias)
                except AdminError as err:
                    _LOGGER.warning("Could not disconnect %s: %s", c.name, err)
                else:
                    self.events.emit(
                        "warning",
                        "stuck_disconnected",
                        connection=c.id,
                        name=c.name,
                        address=client.address,
                    )

    # keeping devices open

    def _wanted_keepers(self) -> set[str]:
        return {
            c.id
            for c in self.active
            if c.enabled
            and c.keep_open
            and c.id not in self._paused
            and not (c.kind == "serial" and c.id in self.exclusive)  # one host alone
        }

    async def _let_go(self, removed: set[str]) -> None:
        """Before ser2net reads its file again, the clients of the connections that go away
        are disconnected (the app's own ones too): ser2net 4.6 keeps a connection that is in
        use at the reload, and when it was in use at an earlier reload as well, it starts
        that earlier configuration again once the client leaves, so the port stays open."""
        wanted = self._wanted_keepers()
        gone = [self._keepers.pop(i) for i in list(self._keepers) if i not in wanted]
        for task in gone:
            task.cancel()
        await asyncio.gather(*gone, return_exceptions=True)
        if not removed:
            return

        async def busy() -> set[str]:
            ports = await self.admin.showport()
            free = ("unconnected", "closed")  # closed: switched off
            return {p.alias for p in ports if p.alias in removed and p.session not in free}

        try:
            for alias in await busy():
                with contextlib.suppress(AdminError):  # the session ended meanwhile
                    await self.admin.disconnect(alias)
            deadline = time.monotonic() + 3
            while await busy() and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
        except AdminError as err:
            _LOGGER.warning("Could not disconnect the clients of removed connections: %s", err)

    def _reconcile_keepers(self) -> None:
        wanted = self._wanted_keepers()
        for connection_id in list(self._keepers):
            if connection_id not in wanted:
                self._keepers.pop(connection_id).cancel()
                self.activity.setdefault(connection_id, Activity()).kept_open = False
        for connection_id in wanted - self._keepers.keys():
            self._keepers[connection_id] = asyncio.create_task(self._keep_open(connection_id))

    async def _keep_open(self, connection_id: str) -> None:
        failed = False
        activity = self.activity.setdefault(connection_id, Activity())
        while not self._stop.is_set():
            # ser2net (re)starting, at the app's start too: no attempt, so no keep_open_failed
            await self.admin.connected.wait()
            c = self.config.connection(connection_id)
            if c is None:
                return
            host = c.bind if c.bind and c.bind not in ("0.0.0.0", "::") else "127.0.0.1"
            family = socket.AF_INET6 if ":" in host else socket.AF_INET
            sock = socket.socket(family, socket.SOCK_STREAM)
            address = ""
            try:
                sock.setblocking(False)
                sock.bind((host, 0))
                own = sock.getsockname()
                address = (
                    f"[{own[0]}]:{own[1]}" if family == socket.AF_INET6 else f"{own[0]}:{own[1]}"
                )
                self.internal.add(address)  # before connecting: ser2net reports it at once
                await asyncio.get_running_loop().sock_connect(sock, (host, c.port))
                reader, writer = await asyncio.open_connection(sock=sock)
            except OSError as err:  # also a bind address this host does not have
                sock.close()
                self.internal.discard(address)
                if not failed:
                    failed = True
                    self.events.emit(
                        "warning", "keep_open_failed", connection=c.id, name=c.name, error=str(err)
                    )
                await asyncio.sleep(KEEP_OPEN_RETRY)
                continue
            except BaseException:  # cancelled while connecting
                sock.close()
                self.internal.discard(address)
                raise
            failed = False
            activity.kept_open = True
            try:
                while data := await reader.read(4096):
                    activity.bytes_kept += len(data)
                    activity.last_data = time.time()
            except OSError:
                pass
            finally:
                activity.kept_open = False
                writer.close()
                # ser2net tells of the disconnect after this: still the app's own client then
                asyncio.get_running_loop().call_later(
                    INTERNAL_LINGER, self.internal.discard, address
                )
            await asyncio.sleep(KEEP_OPEN_RETRY)
