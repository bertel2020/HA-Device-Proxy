"""What Home Assistant's EnOcean Eltako integration gets from the app's EnOcean gateways.

The same contract as the EnOcean Proxy app had, so the integration works with either:

- Supervisor discovery (service "enocean_eltako"): one message lists every active gateway
  with port, protocol and model (when one is set), plus the app's host name and status port.
  The Supervisor keeps one message per app and service, so a message per gateway would replace
  the previous one. It is sent again whenever that list changes, and withdrawn when no gateway
  is left.
- A read-only status on its own port (settings.enocean_status_port, 9199): the integration
  polls GET /api/status for its gateway cards (connected, programs, air time, replay, lock).
  No frames, no actions. The app runs in the host network, so only Home Assistant and the
  other apps may ask (127.0.0.1, 172.30.32.0/23); the LAN is refused.

"app" and "api" tell the integration it is talking to this app; "version" is the app's own.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import urllib.request
from typing import TYPE_CHECKING, Any

from .enocean import EnOceanProxy, _port
from .model import APPS_NETWORKS, AppConfig, Connection, peer_allowed

if TYPE_CHECKING:
    from .controller import Controller

_LOGGER = logging.getLogger(__name__)

API = 1  # the version of this contract
SERVICE = "enocean_eltako"
SUPERVISOR = "http://supervisor"
STATUS_PEERS = ", ".join(APPS_NETWORKS)
MAX_REQUEST = 8192
STATUS_RETRY = 30  # seconds between attempts to open a taken status port


def gateways(config: AppConfig) -> list[Connection]:
    """The gateways Home Assistant is told about: the active EnOcean connections, without
    those that are another gateway's fallback (they have no port of their own)."""
    return [
        c
        for c in config.proxied
        if c.kind == "enocean" and c.enabled and config.fallback_of(c.id) is None
    ]


def discovery_config(hostname: str, status_port: int, items: list[Connection]) -> dict[str, Any]:
    return {
        "app": "device_proxy",  # the integration names it and may move gateways over to it
        "host": hostname,
        "status_port": status_port,
        "replay": True,
        "gateways": [discovery_gateway(c) for c in items],
    }


def discovery_gateway(c: Connection) -> dict[str, Any]:
    item: dict[str, Any] = {"name": c.name, "port": c.port, "protocol": c.esp_protocol}
    if c.model:  # the integration uses it only when it fits the protocol
        item["model"] = c.model
    return item


def gateway_status(c: Connection, proxy: EnOceanProxy | None) -> dict[str, Any]:
    """One gateway, with the fields of the EnOcean Proxy app's status."""
    state = proxy.state() if proxy is not None else None
    fallback = state["fallback"] if state else None
    return {
        "name": c.name,
        "port": c.port,
        "protocol": c.esp_protocol,
        "connected": bool(state and state["connected"]),
        "connected_since": state["connected_since"] if state else None,
        "last_error": (state["last_error"] or None) if state else None,
        "base_id": state["base_id"] if state else None,
        "clients": [
            {"peer": client.host, "replay": client.replay}
            for client in (proxy.clients.values() if proxy is not None else [])
        ],
        "stats": state["frames"] if state else {},
        "queue": state["queue"] if state else 0,
        "replay": state["replay"] if state else None,
        "exclusive_peer": state["exclusive_peer"] if state else None,
        "duty_cycle": state["duty_cycle"] if state else {},
        # whose gateway the clients use; older readers ignore these
        "active": fallback["active"] if fallback else "main",
        "fallback": {
            "name": fallback["name"],
            "ready": fallback["ready"],
            "not_ready": fallback["not_ready"],
            "base_id": fallback["base_id"],
            "since": fallback["active_since"] if fallback["active"] == "fallback" else None,
        }
        if fallback
        else None,
    }


def status(controller: Controller) -> dict[str, Any]:
    items = []
    for c in gateways(controller.config):
        proxy = controller.proxies.get(c.id)
        items.append(gateway_status(c, proxy if isinstance(proxy, EnOceanProxy) else None))
    return {
        "app": "device_proxy",
        "api": API,
        "version": os.environ.get("APP_VERSION", "dev"),
        "now": time.time(),
        "gateways": items,
    }


def _supervisor(path: str, payload: dict[str, Any] | None = None, method: str = "") -> Any:
    request = urllib.request.Request(
        f"{SUPERVISOR}{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}",
            "Content-Type": "application/json",
        },
        method=method or ("POST" if payload is not None else "GET"),
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read()
    return json.loads(body) if body else None


class EnOceanHa:
    """Keeps the discovery message and the status server in line with the configuration."""

    def __init__(self, controller: Controller) -> None:
        self.c = controller
        self.port: int | None = None  # where the status server listens
        self.listen_error = ""
        self._server: asyncio.Server | None = None
        self._announced: dict[str, Any] | None = None
        self._uuid: str | None = None  # of the discovery message
        self._hostname: str | None = None
        self._failed_at = 0.0  # when the status port could not be opened
        self._announce_failed_at: float | None = None  # the Supervisor did not take it then
        self._discovery = asyncio.Lock()  # one message to the Supervisor at a time

    async def update(self) -> None:
        """After the start and every change of the configuration."""
        config = self.c.config
        settings = config.settings
        items = gateways(config)
        await self._serve(settings.enocean_status_port if items else None)
        async with self._discovery:
            if settings.enocean_discovery and items:
                await self._announce(items)
            else:
                await self._withdraw()

    async def stop(self) -> None:
        await self._serve(None)

    def state(self) -> dict[str, Any]:
        """For the panel: whether the integration can reach the status (port None: no gateway)."""
        return {
            "port": self.port,
            "listening": self._server is not None,
            "error": self.listen_error or None,
        }

    # status server

    async def _serve(self, port: int | None) -> None:
        if port == self.port and (self._server is not None or port is None):
            return
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None
        self.port = port
        if port is not None:
            await self._listen(port, report=True)

    async def retry(self) -> None:
        """Open the status port again that was taken (e.g. by the old EnOcean Proxy app), and
        announce the gateways again that the Supervisor did not take (e.g. slow at boot)."""
        if self._server is None and self.port is not None:
            if time.monotonic() - self._failed_at >= STATUS_RETRY:
                await self._listen(self.port, report=False)
        async with self._discovery:  # a change meanwhile withdraws after this, not before
            failed_at = self._announce_failed_at
            if failed_at is not None and time.monotonic() - failed_at >= STATUS_RETRY:
                items = gateways(self.c.config)
                if self.c.config.settings.enocean_discovery and items:
                    await self._announce(items)
                else:
                    self._announce_failed_at = None

    async def _listen(self, port: int, *, report: bool) -> None:
        try:
            self._server = await asyncio.start_server(self._handle, None, port, reuse_address=True)
        except OSError as err:
            self._failed_at = time.monotonic()
            self.listen_error = str(err)
            if report:
                self.c.events.emit(
                    "error", "listen_failed", name="EnOcean status", port=port, error=str(err)
                )
            return
        if self.listen_error:
            _LOGGER.info("EnOcean status on port %s now", port)
        self.listen_error = ""
        self.port = _port(self._server)  # tests: 0 → a free port

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        sock = writer.get_extra_info("sockname")
        where = f"{peer[0]}:{peer[1]} → {sock[0]}:{sock[1]}" if sock else f"{peer[0]}:{peer[1]}"
        try:
            async with asyncio.timeout(5):
                head = await reader.readuntil(b"\r\n\r\n")
            if len(head) > MAX_REQUEST:
                _LOGGER.warning("EnOcean status: request from %s too long", where)
                return
            line, *headers = head.decode("latin-1").split("\r\n")
            # read before refusing: closing with the request unread would reset the connection
            if not peer_allowed(STATUS_PEERS, "all", peer, sock):
                reason = (
                    f"{peer[0]} is not in {STATUS_PEERS} and not an address of this host "
                    f"({sock[0] if sock else '?'})"
                )
                host = next(
                    (h.split(":", 1)[1].strip() for h in headers if h.lower().startswith("host:")),
                    "-",
                )
                _LOGGER.warning(
                    "EnOcean status: %s refused, Host %s, %s: %s", where, host, line, reason
                )
                self._reply(
                    writer, "403 Forbidden", f"forbidden: {reason}\n".encode(), "text/plain"
                )
                await writer.drain()
                return
            method, path, *_ = line.split(" ")
            if method == "GET" and path.split("?")[0].strip("/") == "api/status":
                try:
                    code, body = "200 OK", json.dumps(status(self.c)).encode()
                except Exception:
                    _LOGGER.exception("EnOcean status: the status for %s failed", where)
                    code, body = "500 Internal Server Error", b"status failed"
                    kind = "text/plain"
                else:
                    kind = "application/json"
            else:
                _LOGGER.info("EnOcean status: %s asked for %s, not found", where, line)
                code, body, kind = "404 Not Found", b"not found", "text/plain"
            self._reply(writer, code, body, kind)
            await writer.drain()
        except TimeoutError:
            _LOGGER.warning("EnOcean status: no complete request from %s within 5 s", where)
        except asyncio.IncompleteReadError as err:
            _LOGGER.warning(
                "EnOcean status: %s closed after %s bytes of request", where, len(err.partial)
            )
        except asyncio.LimitOverrunError:
            _LOGGER.warning("EnOcean status: request from %s too long", where)
        except (OSError, ValueError) as err:
            _LOGGER.warning("EnOcean status: %s failed: %r", where, err)
        except Exception:
            _LOGGER.exception("EnOcean status: handling %s failed", where)
        finally:
            writer.close()

    @staticmethod
    def _reply(writer: asyncio.StreamWriter, code: str, body: bytes, kind: str) -> None:
        writer.write(
            f"HTTP/1.1 {code}\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n".encode()
            + body
        )

    # discovery

    async def _announce(self, items: list[Connection]) -> None:
        if "SUPERVISOR_TOKEN" not in os.environ:
            return
        try:
            if self._hostname is None:
                info = await asyncio.to_thread(_supervisor, "/addons/self/info")
                self._hostname = str(info["data"]["hostname"])
            config = discovery_config(
                self._hostname, self.c.config.settings.enocean_status_port, items
            )
            if config == self._announced:
                self._announce_failed_at = None
                return
            answer = await asyncio.to_thread(
                _supervisor, "/discovery", {"service": SERVICE, "config": config}
            )
            self._uuid = (answer or {}).get("data", {}).get("uuid") or self._uuid
            self._announced = config
            self._announce_failed_at = None
            _LOGGER.info("Announced %d EnOcean gateway(s) to Home Assistant", len(items))
        except (OSError, KeyError, TypeError, ValueError) as err:
            if self._announce_failed_at is None:  # once, not every half minute
                _LOGGER.warning(
                    "Could not announce the EnOcean gateways to Home Assistant: %s", err
                )
            self._announce_failed_at = time.monotonic()

    async def _withdraw(self) -> None:
        self._announce_failed_at = None  # nothing to announce any more
        if self._uuid is None or "SUPERVISOR_TOKEN" not in os.environ:
            self._announced = None
            return
        try:
            await asyncio.to_thread(_supervisor, f"/discovery/{self._uuid}", None, "DELETE")
            self._uuid = self._announced = None
        except (OSError, ValueError) as err:
            _LOGGER.warning("Could not withdraw the EnOcean discovery: %s", err)
