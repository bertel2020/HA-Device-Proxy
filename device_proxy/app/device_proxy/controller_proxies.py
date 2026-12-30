"""The app's own proxies (kinds.py): start, stop, restart, events and health."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from functools import partial

from . import certs, health, onewire_bus
from .controller_state import _LOGGER, ControllerState
from .enocean import EnOceanProxy, hardware_key
from .kinds import PROXIED
from .modbus import (
    ModbusProxy,
)
from .model import (
    AppConfig,
    Connection,
)
from .onewire import OneWireProxy
from .onewire_bus import parse_names as parse_onewire_names
from .tcp import TcpProxy
from .trace import (
    Chunk,
)

REFUSED_REASONS = {
    "client_refused": "full",
    "client_refused_network": "network",
    "client_refused_exclusive": "exclusive",
}
PROXY_RESTART = 30  # seconds before a proxy that ended by an error starts again


class ProxiesPart(ControllerState):
    # the app's proxies (kinds.py)

    async def _reconcile_proxies(self) -> list[str]:
        """Start, restart and stop the proxies to match the configuration; the names of
        the connections that were (re)started or stopped."""
        listen = self.config.settings.access
        wanted = {c.id: c for c in self.config.proxied if c.enabled}
        # the devices seen on 1-Wire buses that were deleted (switched off ones stay)
        onewire_bus.prune({c.id for c in self.config.connections if c.kind == "onewire"})
        touched: list[str] = []
        swapped: list[tuple[EnOceanProxy, Connection]] = []
        for connection_id, proxy in list(self.proxies.items()):
            c = wanted.get(connection_id)
            if c is not None and bool(self._serves(c)) == bool(getattr(proxy, "serves", "")):
                if proxy.key == PROXIED[c.kind].restart_key(c, listen):
                    # name, trace or notifications changed: no restart
                    if isinstance(proxy, ModbusProxy):
                        proxy.use(c)
                    else:
                        proxy.c = c
                    if isinstance(proxy, TcpProxy):
                        proxy.lan_ip = self.lan_ip
                    if isinstance(proxy, EnOceanProxy):
                        proxy.serves = self._serves(c)
                    continue
                if isinstance(proxy, EnOceanProxy) and hardware_key(
                    proxy.c, listen
                ) == hardware_key(c, listen):
                    # other gateway hardware (e.g. swapped with the fallback): the port and
                    # the clients stay; every link is let go before any is opened again
                    await proxy.release_link()
                    swapped.append((proxy, c))
                    continue
            if isinstance(proxy, EnOceanProxy):
                self._capture_ends(proxy)
            task = self._proxy_tasks.pop(connection_id)
            self._proxy_failed.pop(connection_id, None)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)  # frees the port
            del self.proxies[connection_id]
            self._listened -= {(connection_id, "port"), (connection_id, "http")}
            touched.append(proxy.c.name if c is None else c.name)
        for proxy, c in swapped:
            proxy.use_hardware(c)
            proxy.serves = self._serves(c)
        for connection_id, c in wanted.items():
            if connection_id in self.proxies or connection_id in self._paused:
                continue  # paused: a restart of it starts it again when its adapter is back
            build = PROXIED[c.kind].build
            proxy = build(c, listen, self._proxy_event(connection_id), self._proxy_trace(c))
            proxy.only = (
                self.exclusive[connection_id][0] if connection_id in self.exclusive else None
            )
            proxy.refuse = self.known_clients.refused
            if isinstance(proxy, ModbusProxy):
                proxy.router = self._modbus_proxy
            if isinstance(proxy, (ModbusProxy, TcpProxy)):
                proxy.on_fault = partial(self._incident_fault, connection_id)
            if isinstance(proxy, TcpProxy):
                proxy.pin_peers = self._pinning
                proxy.lan_ip = self.lan_ip
            if isinstance(proxy, EnOceanProxy):
                proxy.serves = self._serves(c)  # a fallback: no port of its own
            self.proxies[connection_id] = proxy
            task = asyncio.create_task(proxy.run())
            task.add_done_callback(partial(self._proxy_ended, connection_id))
            self._proxy_tasks[connection_id] = task
            if c.name not in touched:
                touched.append(c.name)
        self._wire_fallbacks()
        return touched

    async def new_own_certificate(self) -> None:
        """Make the app's certificate anew (certs.CertError when that fails); the forwarders
        that show it do so at once, without a restart: their clients stay."""
        await asyncio.to_thread(certs.regenerate_own, self.lan_ip)
        for proxy in list(self.proxies.values()):
            if isinstance(proxy, TcpProxy) and proxy.c.tls_app and proxy.c.tls_cert == "own":
                await proxy.refresh_certificate()

    def _pinning(self) -> list[str]:
        """The connections that may have a remembered certificate (certs.Pins), also from
        before HTTPS to their device was switched off."""
        return [c.id for c in self.config.connections if c.kind == "tcp"]

    def _serves(self, c: Connection, config: AppConfig | None = None) -> str:
        """The name of the gateway this EnOcean connection is the fallback of, or ""."""
        main = (config or self.config).fallback_of(c.id) if c.kind == "enocean" else None
        return main.name if main is not None else ""

    def _wire_fallbacks(self) -> None:
        """Attach each EnOcean gateway's fallback proxy (again after either restarted)."""
        for proxy in self.proxies.values():
            if not isinstance(proxy, EnOceanProxy) or proxy.serves:
                continue
            fallback = self.proxies.get(proxy.c.fallback) if proxy.c.fallback else None
            proxy.attach_fallback(fallback if isinstance(fallback, EnOceanProxy) else None)
            known = self.config.connection(proxy.c.fallback) if proxy.c.fallback else None
            proxy.fallback_label = known.name if known is not None else ""

    def _proxy_ended(self, connection_id: str, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (err := task.exception()) is not None:
            _LOGGER.error("Proxy ended, starts again in %d s", PROXY_RESTART, exc_info=err)
            self._proxy_failed[connection_id] = time.monotonic()
            c = self.config.connection(connection_id)
            self.events.emit(
                "error",
                "proxy_failed",
                connection=connection_id,
                name=c.name if c else connection_id,
                error=str(err) or type(err).__name__,
                delay=PROXY_RESTART,
            )

    async def _restart_failed(self) -> None:
        """Start a proxy again that an unexpected error has ended."""
        now = time.monotonic()
        due = [i for i, at in self._proxy_failed.items() if now - at >= PROXY_RESTART]
        if not due:
            return
        async with self._lock:
            for connection_id in due:
                self._proxy_failed.pop(connection_id, None)
                task = self._proxy_tasks.get(connection_id)
                if task is None or not task.done():
                    continue
                del self._proxy_tasks[connection_id]
                proxy = self.proxies.pop(connection_id)
                if isinstance(proxy, EnOceanProxy):
                    self._capture_ends(proxy)
            await self._reconcile_proxies()
            for connection_id in due:
                if connection_id in self.proxies and (c := self.config.connection(connection_id)):
                    self.events.emit(
                        "info", "proxy_restarted", connection=connection_id, name=c.name
                    )

    def _proxy_event(self, connection_id: str) -> Callable[..., None]:
        def emit(level: str, kind: str, **params: object) -> None:
            c = self.config.connection(connection_id)
            name = c.name if c else connection_id
            to_client, from_client = (
                params.pop("bytes_to_client", None),
                params.pop("bytes_from_client", None),
            )
            if c is not None and c.kind == "onewire" and "device" in params:
                device = str(params["device"])
                named = parse_onewire_names(self.config.settings.onewire_names).get(device)
                params["label"] = f"{named} ({device})" if named else device
            self.events.emit(level, kind, connection=connection_id, name=name, **params)
            address = str(params.get("address", ""))
            if kind == "client_connected":
                self._client_seen(connection_id, name, address)
                if self._on_the_list(address):
                    self.sessions.connected(address, connection_id, name)
            elif kind == "client_disconnected":
                self.known_clients.touch(address, name)
                self.sessions.disconnected(
                    address,
                    connection_id,
                    to_client if isinstance(to_client, int) else None,
                    from_client if isinstance(from_client, int) else None,
                )
            elif kind in REFUSED_REASONS and self._on_the_list(address):
                self.sessions.refused(address, connection_id, name, REFUSED_REASONS[kind])

        return emit

    def _proxy_trace(self, c: Connection) -> Callable[[Chunk], None]:
        def feed(chunk: Chunk) -> None:
            self.trace.feed(c.alias, chunk)

        return feed

    def _capture_ends(self, proxy: EnOceanProxy) -> None:
        capture = self.captures.current
        if capture is not None and capture.connection == proxy.c.id:
            self.stop_capture()

    async def _proxy_tick(self) -> None:
        for connection_id, (host, until) in list(self.exclusive.items()):
            c = self.config.connection(connection_id)
            if c is not None and time.time() < until:
                continue
            if c is not None and self._still_at_work(c, host, until):
                continue  # e.g. a firmware update that takes longer: not cut off midway
            await self.end_exclusive(connection_id, "expired")
        now = time.monotonic()
        for proxy in self.proxies.values():
            if isinstance(proxy, TcpProxy):
                proxy.lan_ip = self.lan_ip
            s = proxy.stats
            self._rate(proxy.c.alias, s.bytes_from_device, s.bytes_to_device, now)
        await self._restart_failed()
        if self._unwritten:
            with contextlib.suppress(OSError):  # still no room: the next tick
                await self._apply_ser2net()
        await self.enocean_ha.retry()
        with contextlib.suppress(OSError):  # only the Docker health check reads it
            health.write(self._not_listening(), self.health_file)

    def _not_listening(self) -> list[str]:
        """The connections whose ports make the app unhealthy: an EnOcean gateway that does
        not listen; any other proxy only once its port has listened and then stopped, as a
        port another program holds from the start stays taken after a restart of the app."""
        down = []
        for connection_id, proxy in self.proxies.items():
            if proxy.c.is_test:  # a test's port must not restart the app
                continue
            if isinstance(proxy, EnOceanProxy):
                if not proxy.listening and not proxy.serves:
                    down.append(proxy.c.name)
                continue
            ports = {"port": proxy.listening}
            if isinstance(proxy, OneWireProxy) and proxy.c.http_port:
                ports["http"] = proxy.http_listening
            for port, listening in ports.items():
                if listening:
                    self._listened.add((connection_id, port))
                elif (connection_id, port) in self._listened:
                    down.append(proxy.c.name)
                    break
        return down
