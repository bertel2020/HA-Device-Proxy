"""The web interface behind Home Assistant's ingress: the page, its script and a JSON API.

A small HTTP/1.1 server on asyncio (no extra dependency). The app runs in the host network,
so the server binds to the host's address in the Supervisor network (172.30.32.1) when it
can, and only the Supervisor's ingress proxy (172.30.32.2) may talk to it. The page uses
relative URLs, so it works under the ingress path.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import struct
import tempfile
import time
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from . import (
    certs,
    compare,
    diagnostics,
    exchanges,
    ha_registry,
    http_view,
    pcap,
    playback,
    traceview,
    uploads,
    zwave,
)
from .clients import (
    named_hosts,
    parse_connection_names,
    parse_names,
    plain_host,
    with_connection_name,
    with_name,
    without_host,
)
from .config import block, export
from .controller import Controller, CustomError
from .enocean_tools import senders_csv
from .importer import ReadError, read_file
from .modbus import check_access, write_pdu
from .model import (
    HTTP_PORT,
    INGRESS_PORT,
    KINDS,
    AppConfig,
    Connection,
    Settings,
    ValidationError,
    new_id,
    parse_sender_names,
)
from .mqtt import Broker, check_broker, supervisor_broker
from .notify import notify_services, switch_entities
from .onewire_bus import parse_names as parse_onewire_names
from .store import PASSWORD_KEPT, QUIET_SETTINGS, VIEW_SETTINGS, SaveError, hidden
from .tcp import TcpProxy
from .trace import INCIDENT_NAME, TRACE_NAME, Chunk

_LOGGER = logging.getLogger(__name__)

BACKUP_MARK = "device_proxy_backup"
BOOT = f"{time.time():.0f}-{os.getpid()}"

INGRESS_HOSTS = ("172.30.32.1", "0.0.0.0")  # the Supervisor network first, else everywhere
INGRESS_PEERS = ("172.30.32.2",)  # the Supervisor's ingress proxy
MAX_HEADER = 16384
MAX_BODY = 1 << 20  # an imported ser2net.yaml or a backup
FILE_BLOCK = 1 << 16  # a downloaded file goes out in blocks this large
# a connection without the next request's head this long is closed (also a half sent one),
# and so is one whose body does not come in time: neither holds a connection for good
IDLE_SECONDS = 60
BODY_SECONDS = 30
UPLOAD_SECONDS = 120  # 8 MB from a phone
UPLOAD_PATH = "api/traces/add"
STATIC = {
    "": ("index.html", "text/html; charset=utf-8"),
    "app.js": ("app.js", "text/javascript; charset=utf-8"),
}


# a forwarder passes on streams: what one answer of the live view holds of them
LIVE_CHUNK = 4096  # bytes shown of one piece
LIVE_BYTES = 512 * 1024  # of all new pieces, the newest ones


def _live_tcp(heard: list[Chunk], after: int) -> list[dict[str, object]]:
    budget, first = LIVE_BYTES, len(heard)
    while first and budget > 0 and heard[first - 1].seq > after:
        first -= 1
        budget -= min(len(heard[first].data), LIVE_CHUNK)
    redact = http_view.Redactor()
    chunks = []
    for index, ch in enumerate(heard):
        if index < first:  # not sent: only what a secret may begin in
            redact.note(ch.direction, ch.info, ch.data)
            continue
        hidden = redact(ch.direction, ch.info, ch.data, LIVE_CHUNK)
        cut = len(ch.data) > LIVE_CHUNK
        chunk = replace(ch, data=b"").to_dict()
        if (text := http_view.shown(hidden)) is not None:
            chunk["text"], chunk["hex"] = text + (" …" if cut else ""), ""
        else:
            chunk["text"] = hidden.decode("latin-1")
            chunk["hex"] = hidden.hex(" ").upper() + (" …" if cut else "")
        chunks.append(chunk)
    return chunks


class HttpError(Exception):
    def __init__(self, status: int, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.details = details


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    body: bytes
    params: dict[str, str] = field(default_factory=dict)

    def json(self) -> dict[str, Any]:
        try:
            data = json.loads(self.body or b"{}")
        except ValueError:
            raise HttpError(400, "the body is not JSON") from None
        if not isinstance(data, dict):
            raise HttpError(400, "the body is not a JSON object")
        return data


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = "application/json"
    headers: dict[str, str] = field(default_factory=dict)
    # a file sent after the head in blocks, its first length bytes (body stays empty)
    file: Path | None = None
    length: int = 0
    temporary: bool = False  # made for this answer: removed after it


def ok(data: Any = None, status: int = 200) -> Response:
    return Response(status, json.dumps(data, ensure_ascii=False, default=str).encode())


Handler = Callable[[Request], Awaitable[Response]]


def _zip_files(paths: list[Path]) -> Path:
    """The files in a new ZIP among the temporary files; one still recorded as far as it is."""
    handle, name = tempfile.mkstemp(prefix="recordings-", suffix=".zip")
    archive = Path(name)
    try:
        with os.fdopen(handle, "wb") as out, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for path in paths:
                z.write(path, path.name)
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
    return archive


def _own_certificate() -> dict[str, object] | None:
    """state["tls_own"]; None without a certificate and when it cannot be read (in a thread)."""
    try:
        found = certs.own_info()
    except certs.CertError as err:
        _LOGGER.debug("%s", err)
        return None
    if found is None:
        return None
    cert, names = found
    return {"fingerprint": cert.fingerprint, "not_after": cert.not_after, "names": names}


def _number(query: dict[str, str], name: str, default: Any, kind: Callable[[str], Any]) -> Any:
    """A number from the query string; a bad one is the caller's mistake (400)."""
    try:
        return kind(query.get(name) or "") if query.get(name) else default
    except ValueError:
        raise HttpError(400, f"{name} must be a number") from None


REASONS = {
    200: "OK",
    400: "Bad Request",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict",
    413: "Payload Too Large",
    500: "Internal Server Error",
    507: "Insufficient Storage",
}


class WebServer:
    def __init__(
        self,
        controller: Controller,
        *,
        port: int = INGRESS_PORT,
        hosts: tuple[str, ...] = INGRESS_HOSTS,
        peers: tuple[str, ...] | None = INGRESS_PEERS,
        version: str = "",
    ) -> None:
        self._viewing = asyncio.Lock()  # one recorded file is read at a time
        self.c = controller
        self.port = port
        self.hosts = hosts
        self.peers = None if peers is None else set(peers)
        self.version = version
        self.routes: list[tuple[str, re.Pattern[str], Handler]] = []
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()  # open connections (keep-alive)
        self._route("GET", r"api/state", self.state)
        self._route("GET", r"api/events", self.events)
        self._route("GET", r"api/history", self.history)
        self._route("GET", r"api/stats", self.stats)
        self._route("GET", r"api/live/(?P<id>[0-9a-f]{8})", self.live)
        self._route("POST", r"api/connections", self.create)
        self._route("PUT", r"api/connections/(?P<id>[0-9a-f]{8})", self.update)
        self._route("DELETE", r"api/connections/(?P<id>[0-9a-f]{8})", self.delete)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/enabled", self.enable)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/disconnect", self.disconnect)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/acknowledge", self.acknowledge)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/restart", self.restart)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/exclusive", self.exclusive)
        self._route("DELETE", r"api/connections/(?P<id>[0-9a-f]{8})/exclusive", self.end_exclusive)
        self._route(
            "POST", r"api/connections/(?P<id>[0-9a-f]{8})/certificate", self.accept_certificate
        )
        self._route("GET", r"api/tls/certificate", self.own_certificate)
        self._route("POST", r"api/tls/certificate", self.new_certificate)
        self._route("POST", r"api/preview", self.preview)
        self._route("PUT", r"api/settings", self.settings)
        self._route("POST", r"api/settings/effects", self.settings_effects)
        self._route("POST", r"api/import/preview", self.import_preview)
        self._route("POST", r"api/import/effects", self.import_effects)
        self._route("POST", r"api/import", self.run_import)
        self._route("GET", r"api/export", self.export)
        self._route("GET", r"api/backup", self.backup)
        self._route("POST", r"api/restore/preview", self.restore_preview)
        self._route("POST", r"api/restore", self.restore_backup)
        self._route("GET", r"api/runtime", self.runtime_yaml)
        self._route("POST", r"api/mqtt/test", self.mqtt_test)
        self._route("GET", r"api/mqtt/entity-ids", self.entity_ids)
        self._route("POST", r"api/mqtt/entity-ids", self.rename_entity_ids)
        self._route("GET", r"api/custom", self.get_custom)
        self._route("POST", r"api/custom/check", self.check_custom)
        self._route("PUT", r"api/custom", self.put_custom)
        self._route("GET", r"api/versions", self.versions)
        self._route("GET", r"api/versions/(?P<id>\d{1,15})", self.version_config)
        self._route("POST", r"api/versions/(?P<id>\d{1,15})/restore", self.restore)
        self._route("GET", r"api/versions/(?P<id>\d{1,15})/effects", self.restore_effects)
        self._route("POST", r"api/connections/(?P<id>[0-9a-f]{8})/incident", self.incident)
        self._route("POST", r"api/traces/zip", self.trace_zip)
        self._route("POST", UPLOAD_PATH, self.add_trace)
        self._route("POST", r"api/traces/delete", self.delete_traces)
        self._route("GET", r"api/trace/(?P<name>[^/]+)/view", self.trace_view)
        self._route("GET", r"api/trace/(?P<name>[^/]+)/pcap", self.trace_pcap)
        self._route("GET", r"api/trace/(?P<name>[^/]+)/compare", self.trace_compare)
        self._route("POST", r"api/trace/(?P<name>[^/]+)/replay", self.start_replay)
        self._route("POST", r"api/trace/(?P<name>[^/]+)/connection", self.create_test)
        self._route("DELETE", r"api/replay", self.stop_replay)
        self._route("GET", r"api/trace/(?P<name>[^/]+)", self.trace_file)
        self._route("DELETE", r"api/trace/(?P<name>[^/]+)", self.delete_trace)
        self._route("GET", r"api/tools/(?P<id>[0-9a-f]{8})/meter", self.meter)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/detect", self.detect)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/modbus/read", self.modbus_read)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/modbus/access", self.modbus_access)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/modbus/write", self.modbus_write)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/modbus/scan", self.modbus_scan)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/send", self.enocean_send)
        self._route("GET", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/senders", self.enocean_senders)
        self._route(
            "GET", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/senders\.csv", self.enocean_senders_csv
        )
        self._route("PUT", r"api/enocean/sender-names", self.enocean_sender_names)
        self._route("PUT", r"api/onewire/names", self.onewire_names)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/onewire/forget", self.onewire_forget)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/onewire/scan", self.onewire_scan)
        self._route("GET", r"api/tools/(?P<id>[0-9a-f]{8})/testcase", self.testcase)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/test", self.enocean_test)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/base_id", self.enocean_base_id)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/capture", self.capture_start)
        self._route("POST", r"api/tools/(?P<id>[0-9a-f]{8})/enocean/switch", self.enocean_switch)
        self._route(
            "POST", r"api/connections/(?P<id>[0-9a-f]{8})/promote_fallback", self.promote_fallback
        )
        self._route("POST", r"api/capture/stop", self.capture_stop)
        self._route("GET", r"api/jobs/(?P<job>[0-9a-f]{8})", self.job)
        self._route("GET", r"api/tools/(?P<id>[0-9a-f]{8})/jobs", self.running_jobs)
        self._route("GET", r"api/notify/services", self.notify_services)
        self._route("GET", r"api/ha/switches", self.ha_switches)
        self._route("GET", r"api/clients/history", self.client_history)
        self._route("POST", r"api/clients/known", self.known_client)
        self._route("POST", r"api/clients/name", self.client_name)
        self._route("POST", r"api/clients/forget", self.forget_client)
        self._route("POST", r"api/clients/block", self.block_client)
        self._route("POST", r"api/clients/unblock", self.unblock_client)
        self._route("GET", r"api/diagnostics", self.diagnostics)

    def _route(self, method: str, pattern: str, handler: Handler) -> None:
        self.routes.append((method, re.compile(pattern + "$"), handler))

    async def start(self) -> None:
        for host in self.hosts:
            try:
                self._server = await asyncio.start_server(self._handle, host, self.port)
            except OSError as err:
                _LOGGER.debug("Web interface not on %s: %s", host, err)
                continue
            _LOGGER.info("Web interface on %s:%s", host, self.port)
            return
        _LOGGER.error("Web interface could not start on port %s", self.port)

    async def stop(self) -> None:
        """Stops at once: an open panel keeps its connection for up to IDLE_SECONDS and,
        while it polls, for good, and wait_closed() waits for every connection."""
        if self._server is None:
            return
        self._server.close()
        for writer in list(self._writers):
            writer.transport.abort()
        try:
            await asyncio.wait_for(self._server.wait_closed(), 2)
        except TimeoutError:
            _LOGGER.debug("Web interface: connections still open at the stop")
        self._server = None

    # HTTP

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        if self.peers is not None and (not peer or peer[0] not in self.peers):
            writer.close()
            return
        self._writers.add(writer)
        try:
            while True:
                request = await self._read(reader)
                if request is None:
                    break
                response = await self._dispatch(request)
                try:
                    self._write(writer, response)
                    await writer.drain()
                    if response.file is not None:
                        await self._send_file(writer, response.file, response.length)
                finally:  # also when the browser is gone before the first byte
                    if response.file is not None and response.temporary:
                        response.file.unlink(missing_ok=True)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except HttpError as err:
            self._write(writer, ok({"error": str(err)}, err.status))
        finally:
            self._writers.discard(writer)
            writer.close()

    async def _read(self, reader: asyncio.StreamReader) -> Request | None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE_SECONDS)
        except (asyncio.IncompleteReadError, TimeoutError):
            return None
        except asyncio.LimitOverrunError:
            raise HttpError(413, "headers too large") from None
        if len(head) > MAX_HEADER:
            raise HttpError(413, "headers too large")
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, _ = lines[0].split(" ", 2)
        except ValueError:
            raise HttpError(400, "bad request line") from None
        headers = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if sep:
                headers[name.strip().lower()] = value.strip()
        try:
            length = int(headers.get("content-length", "0") or 0)
        except ValueError:
            raise HttpError(400, "bad Content-Length") from None
        if length < 0:
            raise HttpError(400, "bad Content-Length")
        url = urlsplit(target)
        path = unquote(url.path).lstrip("/")
        upload = method.upper() == "POST" and path == UPLOAD_PATH
        if length > (uploads.UPLOAD_MAX if upload else MAX_BODY):
            raise HttpError(413, "body too large")
        seconds = UPLOAD_SECONDS if upload else BODY_SECONDS
        try:
            body = await asyncio.wait_for(reader.readexactly(length), seconds) if length else b""
        except TimeoutError:
            return None
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        return Request(method.upper(), path, query, body)

    async def _dispatch(self, request: Request) -> Response:
        if request.method == "GET" and request.path in STATIC:
            return self._static(request.path)
        allowed = False
        for method, pattern, handler in self.routes:
            match = pattern.match(request.path)
            if not match:
                continue
            allowed = True
            if method != request.method:
                continue
            request.params = match.groupdict()
            try:
                return await handler(request)
            except HttpError as err:
                return ok({"error": str(err), "details": err.details}, err.status)
            except ValidationError as err:
                return ok({"error": "invalid", "errors": err.errors}, 400)
            except SaveError as err:  # a full disk: nothing changed, and the page says why
                return ok({"error": err.strerror}, 507)
            except Exception:
                _LOGGER.exception("Web interface: %s %s failed", request.method, request.path)
                return ok({"error": "internal error, see the app log"}, 500)
        return ok({"error": "not allowed" if allowed else "not found"}, 405 if allowed else 404)

    def _static(self, path: str) -> Response:
        name, content_type = STATIC[path]
        body = resources.files(__package__).joinpath("web", name).read_bytes()
        return Response(200, body, content_type, {"Cache-Control": "no-cache"})

    @staticmethod
    def _write(writer: asyncio.StreamWriter, response: Response) -> None:
        reason = REASONS.get(response.status, "OK")
        head = [
            f"HTTP/1.1 {response.status} {reason}",
            f"Content-Type: {response.content_type}",
            f"Content-Length: {response.length if response.file else len(response.body)}",
            "X-Content-Type-Options: nosniff",
            *(f"{k}: {v}" for k, v in response.headers.items()),
        ]
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + response.body)

    @staticmethod
    async def _send_file(writer: asyncio.StreamWriter, path: Path, length: int) -> None:
        """A large file without holding it in memory or blocking the app while reading:
        block by block, each one after the client took the last (a client gone ends it)."""
        with path.open("rb") as f:
            while length > 0:
                block = await asyncio.to_thread(f.read, min(FILE_BLOCK, length))
                if not block:  # shortened meanwhile: the client sees the connection end
                    raise ConnectionError(f"{path.name} became shorter")
                writer.write(block)
                await writer.drain()
                length -= len(block)

    # API

    async def state(self, request: Request) -> Response:
        data = self.c.snapshot()
        data["version"] = self.version
        data["ser2net_version"] = self.c.ser2net_version
        data["events_seq"] = self.c.events.seq
        data["boot"] = BOOT  # a new one after a restart: the page's sequence numbers start over
        data["tls_own"] = await asyncio.to_thread(_own_certificate)
        return ok(data)

    async def events(self, request: Request) -> Response:
        after = _number(request.query, "after", 0, int)
        return ok([e.to_dict() for e in self.c.events.since(after)])

    async def history(self, request: Request) -> Response:
        events = self.c.events.history(
            connection=request.query.get("connection") or None,
            since=_number(request.query, "since", 0.0, float),
            limit=max(1, min(_number(request.query, "limit", 500, int), 5000)),  # -1: no limit
            contains=request.query.get("contains") or None,
        )
        return ok([e.to_dict() for e in events])

    async def stats(self, request: Request) -> Response:
        days = min(max(_number(request.query, "days", 30, int), 1), 365)
        tests = {c.id for c in self.c.config.connections if c.is_test}
        return ok({"days": days, "connections": self.c.events.stats(days, skip=tests)})

    async def live(self, request: Request) -> Response:
        after = _number(request.query, "after", 0, int)
        heard = self.c.live(request.params["id"], limit=400)
        if self._is_tcp(request.params["id"]):
            return ok(_live_tcp(heard, after))
        chunks = [ch.to_dict() for ch in heard]
        if self._is_zwave(request.params["id"]):
            lines = zwave.annotate([(ch.ts, ch.direction, ch.data) for ch in heard])
            for chunk, line in zip(chunks, lines, strict=True):
                chunk["info"] = chunk["info"] or line
        return ok([ch for ch in chunks if int(str(ch["seq"])) > after])

    def _is_zwave(self, connection_id: str) -> bool:
        c = self.c.config.connection(connection_id)
        return c is not None and c.kind == "serial" and c.template == "zwave"

    def _is_tcp(self, connection_id: str) -> bool:
        c = self.c.config.connection(connection_id)
        return c is not None and c.kind == "tcp"

    def _connection_from(self, data: Any, connection_id: str) -> Connection:
        if not isinstance(data, dict):
            raise HttpError(400, "a connection object is needed")
        return Connection.from_dict({**data, "id": connection_id})

    async def _save(self, build: Callable[[AppConfig], AppConfig], source: str = "ui") -> Response:
        def checked(current: AppConfig) -> AppConfig:
            config = build(current)
            config.validate()
            return config

        result = await self.c.apply(checked, source)
        return ok(asdict(result))

    async def create(self, request: Request) -> Response:
        connection = self._connection_from(request.json().get("connection"), new_id())
        if connection.is_test:  # it needs the copy of a recording (create_test)
            raise ValidationError({"link": "a test connection is created from a recording"})
        response = await self._save(lambda config: config.with_connection(connection))
        response.body = json.dumps({**json.loads(response.body), "id": connection.id}).encode()
        return response

    async def update(self, request: Request) -> Response:
        connection_id = request.params["id"]
        current = self.c.config.connection(connection_id)
        if current is None:
            raise HttpError(404, "no such connection")
        connection = self._connection_from(request.json().get("connection"), connection_id)
        if current.is_test and connection.is_test:  # what it was made from stays
            connection = replace(connection, replay_name=current.replay_name)
            if not connection.replay_faults and not await asyncio.to_thread(
                playback.answers_without_faults, connection_id
            ):
                raise ValidationError(
                    {"replay_faults": "no Modbus request with an answer in this file"}
                )
        return await self._save(lambda config: config.with_connection(connection))

    async def delete(self, request: Request) -> Response:
        connection_id = request.params["id"]
        if self.c.config.connection(connection_id) is None:
            raise HttpError(404, "no such connection")
        return await self._save(lambda config: config.without_connection(connection_id))

    async def enable(self, request: Request) -> Response:
        connection_id = request.params["id"]
        if self.c.config.connection(connection_id) is None:
            raise HttpError(404, "no such connection")
        enabled = bool(request.json().get("enabled"))

        def build(config: AppConfig) -> AppConfig:
            current = config.connection(connection_id)
            if current is None:
                raise HttpError(404, "no such connection")
            return config.with_connection(replace(current, enabled=enabled))

        return await self._save(build)

    async def disconnect(self, request: Request) -> Response:
        try:
            return ok({"count": await self.c.disconnect_clients(request.params["id"], "ui")})
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def acknowledge(self, request: Request) -> Response:
        what = request.json().get("what")
        if what not in ("counters", "last_error"):
            raise HttpError(400, "what: counters or last_error")
        try:
            self.c.acknowledge(request.params["id"], what)
        except ValueError as err:
            raise HttpError(409, str(err)) from None
        return ok()

    async def restart(self, request: Request) -> Response:
        usb, power = request.json().get("usb", False), request.json().get("power", False)
        if not isinstance(usb, bool) or not isinstance(power, bool):
            raise HttpError(400, "usb and power: true or false")
        try:
            result = await self.c.restart_connection(
                request.params["id"], "ui", usb=usb, power=power
            )
        except ValueError as err:
            raise HttpError(409, str(err)) from None
        return ok(result)

    async def exclusive(self, request: Request) -> Response:
        data = request.json()
        if not isinstance(data, dict) or not isinstance(data.get("host"), str):
            raise HttpError(400, "host and minutes needed")
        (minutes,) = self._ints(data, "minutes")
        try:
            await self.c.set_exclusive(request.params["id"], data["host"], minutes)
        except ValueError as err:
            raise HttpError(409, str(err)) from None
        return ok()

    async def end_exclusive(self, request: Request) -> Response:
        await self.c.end_exclusive(request.params["id"])
        return ok()

    async def accept_certificate(self, request: Request) -> Response:
        """Remember the refused certificate of a device: exactly the one the user saw."""
        connection_id = request.params["id"]
        if self.c.config.connection(connection_id) is None:
            raise HttpError(404, "no such connection")
        fingerprint = request.json().get("fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint:
            raise HttpError(400, "fingerprint: the one of the offered certificate")
        proxy = self.c.proxies.get(connection_id)
        if not isinstance(proxy, TcpProxy):
            raise HttpError(409, "no certificate of a device is waiting here")
        if proxy.accept_cert(fingerprint):
            return ok()
        offered = (proxy.state()["tls"] or {}).get("offered")
        if offered and offered["fingerprint"] == fingerprint:  # it could not be written
            raise HttpError(507, proxy.stats.last_error)
        raise HttpError(409, "this is not the certificate the device shows now")

    async def own_certificate(self, request: Request) -> Response:
        """The app's certificate without its key, for the programs that are to trust it."""
        try:
            pem = await asyncio.to_thread(certs.own_pem)
        except certs.CertError as err:
            raise HttpError(500, str(err)) from None
        if pem is None:
            raise HttpError(404, "the app has no certificate of its own yet")
        return Response(
            200,
            pem,
            "application/x-x509-ca-cert",
            {"Content-Disposition": 'attachment; filename="device-proxy.crt"'},
        )

    async def new_certificate(self, request: Request) -> Response:
        try:
            await self.c.new_own_certificate()
        except certs.CertError as err:
            raise HttpError(500, str(err)) from None
        return ok(await asyncio.to_thread(_own_certificate))

    async def preview(self, request: Request) -> Response:
        data = request.json().get("connection") or {}
        if not isinstance(data, dict):
            raise HttpError(400, "a connection object is needed")
        connection_id = str(data.get("id") or "00000000")
        try:
            connection = self._connection_from(data, connection_id)
        except ValidationError as err:
            return ok({"yaml": "", "errors": err.errors})
        others = self.c.config.without_connection(connection_id).with_connection(connection)
        try:
            others.validate()
            errors: dict[str, str] = {}
        except ValidationError as err:
            index = next(i for i, c in enumerate(others.connections) if c.id == connection_id)
            prefix = f"connections.{index}."
            errors = {k[len(prefix) :]: v for k, v in err.errors.items() if k.startswith(prefix)}
        warnings: dict[str, str] = {}
        if "port" not in errors and (problem := self.c.port_problem(connection)):
            warnings["port"] = problem
        if (
            connection.http_port
            and "http_port" not in errors
            and (problem := self.c.port_problem(connection, connection.http_port))
        ):
            warnings["http_port"] = problem
        proxy = self.c.proxies.get(connection_id)
        if connection.is_test and isinstance(proxy, playback.PlaybackProxy) and not errors:
            if missing := proxy.not_recorded(connection.register_entities):
                warnings["register_entities"] = ", ".join(missing)
        # what saving does to the running connections (only a valid change gets saved)
        effects = [] if errors else self.c.effects(others)
        text = ""
        if connection.kind == "serial":  # not the app's own proxies
            text = block(connection, self.c.config.settings.access, trace=False)
        return ok({"yaml": text, "errors": errors, "warnings": warnings, "effects": effects})

    @staticmethod
    def _settings_patch(request: Request) -> dict[str, Any]:
        data = request.json().get("settings")
        if not isinstance(data, dict):
            raise HttpError(400, "a settings object is needed")
        if data.get("mqtt_password") == PASSWORD_KEPT:
            data = {k: v for k, v in data.items() if k != "mqtt_password"}
        return data

    async def settings_effects(self, request: Request) -> Response:
        """What saving these settings would do to the running connections."""
        config = self.c.config
        settings = Settings.from_dict(
            {**config.settings.to_dict(), **self._settings_patch(request)}
        )
        return ok({"effects": self.c.effects(replace(config, settings=settings))})

    async def settings(self, request: Request) -> Response:
        data = self._settings_patch(request)

        def build(config: AppConfig) -> AppConfig:  # from the settings as they are by then
            settings = Settings.from_dict({**config.settings.to_dict(), **data})
            if settings.source == "custom" and not self.c.custom_file.exists():
                raise HttpError(409, "save your own ser2net.yaml first")
            return replace(config, settings=settings)

        return await self._save(build)

    async def import_preview(self, request: Request) -> Response:
        text = str(request.json().get("text", ""))
        try:
            result, collisions = await self.c.preview(text)
        except ReadError as err:
            return ok({"error": "unreadable", "note": err.note}, 400)
        return ok(
            {
                "version": result.version,
                "notes": result.notes,
                "items": [
                    {
                        "alias": item.alias,
                        "connection": item.connection.to_dict() if item.connection else None,
                        "notes": item.notes,
                        "conflicts": collisions.get(item.alias, {}),
                    }
                    for item in result.items
                ],
            }
        )

    @staticmethod
    def _import_choice(data: dict[str, Any]) -> tuple[set[str] | None, dict[str, str]]:
        take, on_conflict = data.get("take"), data.get("on_conflict") or {}
        if take is not None and not isinstance(take, list):
            raise HttpError(400, "take is a list of names")
        if not isinstance(on_conflict, dict):
            raise HttpError(400, "on_conflict is an object")
        return (
            {str(alias) for alias in take} if take is not None else None,
            {str(k): str(v) for k, v in on_conflict.items()},
        )

    async def import_effects(self, request: Request) -> Response:
        """What taking over this choice of the file would do to the running connections."""
        data = request.json()
        take, on_conflict = self._import_choice(data)
        try:
            config = await self.c.imported(
                str(data.get("text", "")),
                replace_all=bool(data.get("replace_all")),
                take=take,
                on_conflict=on_conflict,
            )
        except ReadError as err:
            return ok({"error": "unreadable", "note": err.note}, 400)
        except ValidationError:
            return ok({"effects": []})  # taking it over is refused anyway, with the reason
        return ok({"effects": self.c.effects(config)})

    async def run_import(self, request: Request) -> Response:
        data = request.json()
        take, on_conflict = self._import_choice(data)
        try:
            result = await self.c.run_import(
                str(data.get("text", "")),
                replace_all=bool(data.get("replace_all")),
                take=take,
                on_conflict=on_conflict,
            )
        except ReadError as err:
            return ok({"error": "unreadable", "note": err.note}, 400)
        return ok(asdict(result))

    async def export(self, request: Request) -> Response:
        text = export(self.c.config, include_disabled=request.query.get("disabled", "1") != "0")
        stamp = time.strftime("%Y%m%d-%H%M")
        return Response(
            200,
            text.encode(),
            "application/x-yaml; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="ser2net-{stamp}.yaml"'},
        )

    async def backup(self, request: Request) -> Response:
        """Everything the app was set up with, as one file (with the MQTT login)."""
        stamp = time.strftime("%Y%m%d-%H%M")
        body = {
            "app": BACKUP_MARK,
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "config": self.c.config.to_dict(),
        }
        return Response(
            200,
            json.dumps(body, ensure_ascii=False, indent=1).encode(),
            "application/json; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="device-proxy-backup-{stamp}.json"'},
        )

    @staticmethod
    def _backup_config(request: Request) -> tuple[str, AppConfig]:
        try:
            data = json.loads(str(request.json().get("text", "")))
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("app") != BACKUP_MARK:
            raise HttpError(400, "not a backup of this app")
        if not isinstance(config := data.get("config"), dict):  # no config: not "delete all"
            raise HttpError(400, "not a backup of this app")
        return str(data.get("created", "")), AppConfig.from_dict(config)

    def _custom_only_if_there(self, config: AppConfig) -> AppConfig:
        """A backup or version made with an own ser2net.yaml, where there is none (e.g. a
        new install): the forms, as saving the settings would insist on, too."""
        if config.settings.source == "custom" and not self.c.custom_file.exists():
            return replace(config, settings=replace(config.settings, source="forms"))
        return config

    async def restore_preview(self, request: Request) -> Response:
        created, config = self._backup_config(request)
        kinds = {k: sum(1 for c in config.connections if c.kind == k) for k in KINDS}
        return ok(
            {"created": created, "kinds": kinds, "total": len(config.connections)}
            | {"current": len(self.c.config.connections), "effects": self.c.effects(config)}
        )

    async def restore_backup(self, request: Request) -> Response:
        _, config = self._backup_config(request)
        config = self._custom_only_if_there(config)
        return await self._save(lambda _: config, "restore")

    async def entity_ids(self, request: Request) -> Response:
        """Which entity IDs would get the prefix, and who uses them."""
        try:
            return ok({"rows": await ha_registry.preview()})
        except ha_registry.FAILED as err:
            return ok({"error": str(err) or type(err).__name__}, 502)

    async def rename_entity_ids(self, request: Request) -> Response:
        try:
            renamed, failed = await ha_registry.rename()
        except ha_registry.FAILED as err:
            return ok({"error": str(err) or type(err).__name__}, 502)
        self.c.events.emit("info", "entity_ids_renamed", count=renamed, failed=len(failed))
        return ok({"renamed": renamed, "failed": failed})

    async def mqtt_test(self, request: Request) -> Response:
        """Try the broker of the form (or the Supervisor's when the host is empty)."""
        data = request.json()
        host = str(data.get("host") or "").strip()
        if host:
            try:
                port = int(data.get("port") or 1883)
            except (TypeError, ValueError):
                return ok({"ok": False, "error": "port"}, 400)
            if not 1 <= port <= 65535:
                return ok({"ok": False, "error": "port"}, 400)
            broker = Broker(
                host,
                port,
                str(data.get("user") or ""),
                self._password(data.get("password")),
                bool(data.get("tls")),
            )
        else:
            found = await asyncio.to_thread(supervisor_broker)
            if found is None:
                return ok({"ok": False, "target": "", "error": "no broker offered"})
            broker = found
        error = await check_broker(broker)
        return ok({"ok": not error, "target": f"{broker.host}:{broker.port}", "error": error})

    async def runtime_yaml(self, request: Request) -> Response:
        """The ser2net.yaml the app hands to ser2net right now."""
        try:
            text = self.c.config_file.read_text(encoding="utf-8")
        except OSError:
            return ok({"text": "", "connections": 0, "ts": None})
        ts = self.c.config_file.stat().st_mtime
        return ok({"text": text, "connections": len(self.c._written), "ts": ts})

    async def get_custom(self, request: Request) -> Response:
        try:
            text = read_file(self.c.custom_file)
        except OSError:
            text = export(self.c.config)  # a start: the current connections
        return ok(
            {
                "text": text,
                "check": asdict(await self.c.check_custom(text)),
                "exists": self.c.custom_file.exists(),
            }
        )

    async def check_custom(self, request: Request) -> Response:
        return ok(asdict(await self.c.check_custom(str(request.json().get("text", "")))))

    async def put_custom(self, request: Request) -> Response:
        data = request.json()
        try:
            result = await self.c.save_custom(str(data.get("text", "")), use=bool(data.get("use")))
        except CustomError as err:
            return ok({"error": "invalid", "check": asdict(err.check)}, 400)
        return ok(asdict(result))

    def _password(self, value: object) -> str:
        """The password of a form; the saved one when the form kept it."""
        if value == PASSWORD_KEPT:
            return self.c.config.settings.mqtt_password
        return str(value or "")

    async def versions(self, request: Request) -> Response:
        return ok(self.c.store.versions())

    async def version_config(self, request: Request) -> Response:
        config = self.c.store.version(int(request.params["id"]))
        if config is None:
            raise HttpError(404, "no such version")
        data = config.to_dict()
        data["settings"] = hidden(data["settings"], {"mqtt_password"}, PASSWORD_KEPT)
        return ok(data)

    async def restore_effects(self, request: Request) -> Response:
        config = self.c.store.version(int(request.params["id"]))
        if config is None:
            raise HttpError(404, "no such version")
        return ok({"effects": self.c.effects(config)})

    async def restore(self, request: Request) -> Response:
        config = self.c.store.version(int(request.params["id"]))
        if config is None:
            raise HttpError(404, "no such version")

        def build(current: AppConfig) -> AppConfig:  # what has no versions stays as it is
            kept = {k: getattr(current.settings, k) for k in QUIET_SETTINGS | VIEW_SETTINGS}
            return self._custom_only_if_there(
                replace(config, settings=replace(config.settings, **kept))
            )

        return await self._save(build, "restore")

    def _trace_path(self, name: str) -> Any:
        if (
            not TRACE_NAME.fullmatch(name)  # no path, quote or line break
            or not (".log" in name or name.endswith(".jsonl"))
        ):
            raise HttpError(400, "not a trace file")
        path = self.c.trace.record_dir / name
        if path.is_symlink() or not path.is_file():  # /config is the user's: no way out
            raise HttpError(404, "no such file")
        return path

    async def trace_file(self, request: Request) -> Response:
        path = self._trace_path(request.params["name"])
        return Response(
            200,
            b"",
            "text/plain; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="{path.name}"'},
            file=path,
            length=path.stat().st_size,  # one still recorded: as far as it is now
        )

    def _chosen_traces(self, request: Request) -> tuple[list[Path], list[str]]:
        """The files of the body's names, and the names that are gone; a wrong name refuses all."""
        names = request.json().get("names")
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise HttpError(400, "names: a list of file names")
        paths, gone = [], []
        for name in dict.fromkeys(names):
            try:
                paths.append(self._trace_path(name))
            except HttpError as err:
                if err.status != 404:
                    raise
                gone.append(name)
        return paths, gone

    async def trace_zip(self, request: Request) -> Response:
        """Several recordings as one file, written to the disk: they can be hundreds of MB."""
        paths, gone = self._chosen_traces(request)
        if gone:
            raise HttpError(404, f"no such file: {gone[0]}")
        archive = await asyncio.to_thread(_zip_files, paths)
        stamp = time.strftime("%Y%m%d-%H%M")
        return Response(
            200,
            b"",
            "application/zip",
            {"Content-Disposition": f'attachment; filename="device-proxy-recordings-{stamp}.zip"'},
            file=archive,
            length=archive.stat().st_size,
            temporary=True,
        )

    async def delete_traces(self, request: Request) -> Response:
        paths, gone = self._chosen_traces(request)
        capture = self.c.captures.current
        deleted, kept = [], gone
        for path in paths:
            if capture is not None and capture.path.name == path.name:
                kept.append(path.name)  # still being written
                continue
            try:
                os.unlink(path)
            except FileNotFoundError:  # rotated away meanwhile
                kept.append(path.name)
                continue
            deleted.append(path.name)
        return ok({"deleted": deleted, "kept": kept})

    async def trace_view(self, request: Request) -> Response:
        """A recorded file as a timeline, one page of what matches."""
        path = self._trace_path(request.params["name"])
        if ".log" not in path.name:
            raise HttpError(400, "not a recording")
        ask = request.query
        kind, unit = ask.get("kind", ""), ask.get("unit", "")
        if kind not in ("", "rx", "tx", "marks"):
            raise HttpError(400, "kind: rx, tx or marks")
        if unit and not (unit.isascii() and unit.isdigit()):
            raise HttpError(400, "unit: a number")
        query = traceview.Query(
            text=ask.get("q", "")[:100],
            kind=kind,
            client=ask.get("client", "")[:60],
            unit=unit,
            faults=ask.get("faults") == "1",
            start=_number(ask, "start", 0, int) if "start" in ask else None,
        )
        try:
            # one at a time: a large file takes memory and time on a small board
            async with self._viewing:
                entries, cut = await asyncio.to_thread(traceview.load, path)
                owner = self.c.trace_connection(path.name)
                if owner and self._is_zwave(owner):
                    await asyncio.to_thread(traceview.decode_zwave, entries)
                if traceview.is_tcp(entries):
                    await asyncio.to_thread(traceview.decode_tcp, entries)
                extra = self._file_events(path.name, traceview.span(entries))
                found = await asyncio.to_thread(
                    traceview.view, entries, query, cut=cut, extra=extra
                )
        except FileNotFoundError:  # rotated away meanwhile
            raise HttpError(404, "no such file") from None
        return ok(found)

    async def trace_pcap(self, request: Request) -> Response:
        """A Modbus recording for Wireshark."""
        path = self._trace_path(request.params["name"])
        owner = self.c.trace_connection(path.name)
        connection = owner and self.c.config.connection(owner)
        if ".log" not in path.name or (connection and connection.kind not in ("modbus", "tcp")):
            raise HttpError(400, "not a Modbus or TCP recording")
        try:
            async with self._viewing:
                entries, _cut = await asyncio.to_thread(traceview.load, path)
                stream = 0
                if traceview.is_tcp(entries):  # also of a connection renamed or deleted
                    stream = HTTP_PORT
                    if connection and connection.kind == "tcp":
                        stream = connection.host_port
                data = await asyncio.to_thread(pcap.pcap, entries, stream)
        except FileNotFoundError:
            raise HttpError(404, "no such file") from None
        if data is None:
            raise HttpError(409, "no frames for pcap in this file")
        name = path.name.replace(".log", "") + ".pcap"
        return Response(
            200,
            data,
            "application/vnd.tcpdump.pcap",
            {"Content-Disposition": f'attachment; filename="{name}"'},
        )

    async def trace_compare(self, request: Request) -> Response:
        """What is different in this Modbus recording compared with another one."""
        paths = [
            self._trace_path(n) for n in (request.query.get("with", ""), request.params["name"])
        ]
        if any(".log" not in p.name for p in paths):
            raise HttpError(400, "not a recording")
        before, now = [await self._exchanges(p) for p in paths]
        if not before or not now:
            raise HttpError(409, "no Modbus request in one of the files")
        return ok(await asyncio.to_thread(compare.compare, before, now))

    async def start_replay(self, request: Request) -> Response:
        """A Modbus recording answers as the device, on a port of its own."""
        path = self._trace_path(request.params["name"])
        if ".log" not in path.name:
            raise HttpError(400, "not a recording")
        data = request.json()
        port, faults = data.get("port"), data.get("faults", True)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise HttpError(400, "port: between 1 and 65535")
        if not isinstance(faults, bool):
            raise HttpError(400, "faults: true or false")
        found = await self._exchanges(path)
        try:
            return ok(await self.c.start_replay(path.name, found, port, faults=faults))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def create_test(self, request: Request) -> Response:
        """A test connection made from a Modbus recording."""
        path = self._trace_path(request.params["name"])
        if ".log" not in path.name:
            raise HttpError(400, "not a recording")
        data = request.json()
        port, faults = data.get("port"), data.get("faults", True)
        entities, name = data.get("test_entities", False), data.get("name", "")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise HttpError(400, "port: between 1 and 65535")
        if not isinstance(faults, bool) or not isinstance(entities, bool):
            raise HttpError(400, "faults and test_entities: true or false")
        if not isinstance(name, str):
            raise HttpError(400, "name: a text")
        found = await self._exchanges(path)
        try:
            return ok(
                await self.c.create_test(
                    path, found, name.strip(), port, faults=faults, test_entities=entities
                )
            )
        except (ValidationError, SaveError):
            raise
        except ValueError as err:
            raise HttpError(409, str(err)) from None
        except OSError as err:
            return ok({"error": err.strerror or str(err)}, 507)

    async def add_trace(self, request: Request) -> Response:
        """A recording added in the panel; the body is the file."""
        original = request.query.get("name", "")
        folder = self.c.trace.record_dir
        try:
            async with self._viewing:  # one large file at a time
                path, found = await asyncio.to_thread(
                    uploads.save, folder, original, request.body, time.time()
                )
        except uploads.UploadError as err:
            details = {"reason": err.reason, "line": err.line}
            raise HttpError(400, "not a recording", details) from None
        except OSError as err:
            return ok({"error": err.strerror or str(err)}, 507)
        return ok(
            {
                "name": path.name,
                "kind": found.kind,
                "entries": found.entries,
                "from": found.first,
                "to": found.last,
                "modbus": found.modbus,
            }
        )

    async def stop_replay(self, request: Request) -> Response:
        await self.c.stop_replay()
        return ok({"stopped": True})

    async def _exchanges(self, path: Path) -> list[exchanges.Exchange]:
        try:
            async with self._viewing:
                entries, _cut = await asyncio.to_thread(traceview.load, path)
                return await asyncio.to_thread(exchanges.modbus, entries)
        except FileNotFoundError:
            raise HttpError(404, "no such file") from None

    def _file_events(self, name: str, span: tuple[float, float] | None) -> list[traceview.Entry]:
        """A recording has the frames only: the app's events of its time, from the history.
        An incident has its own."""
        connection_id = self.c.trace_connection(name)
        connection = connection_id and self.c.config.connection(connection_id)
        if span is None or not connection or INCIDENT_NAME.search(name):
            return []
        since, until = span[0], span[1] + 1
        history = self.c.events.history
        events = history(connection=connection.id, since=since, until=until, limit=2000)
        # the app's own: they stop every connection
        shared = ["app_started", "app_stopped"]
        if connection.kind == "serial":
            shared.append("ser2net_restart")
        events += [
            e
            for e in history(since=since, until=until, kinds=shared, limit=200)
            if e.connection is None
        ]
        return [
            traceview.Entry(traceview.stamp_of(e.ts), "event", text=e.message, event=e.to_dict())
            for e in events
        ]

    async def meter(self, request: Request) -> Response:
        if self.c.config.connection(request.params["id"]) is None:
            raise HttpError(404, "no such connection")
        return ok(self.c.analyze(request.params["id"]))

    async def detect(self, request: Request) -> Response:
        try:
            return ok({"job": self.c.start_detect(request.params["id"])})
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    @staticmethod
    def _ints(data: Any, *keys: str) -> list[int]:
        try:
            return [int(data[k]) for k in keys]
        except (KeyError, TypeError, ValueError):
            raise HttpError(400, f"numbers needed: {', '.join(keys)}") from None

    async def modbus_read(self, request: Request) -> Response:
        unit, function, address, count = self._ints(
            request.json(), "unit", "function", "address", "count"
        )
        try:
            return ok(
                await self.c.modbus_read(request.params["id"], unit, function, address, count)
            )
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def modbus_access(self, request: Request) -> Response:
        """May a client at this address read or write this, by the saved rules?"""
        data = request.json()
        unit, function, address, count = self._ints(data, "unit", "function", "address", "count")
        host = str(data.get("host", "")).strip()
        config = self.c.config
        c = config.connection(request.params["id"])
        if c is None or c.kind != "modbus":
            raise HttpError(404, "no such Modbus connection")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise HttpError(400, "an IP address is needed") from None
        if not 0 <= unit <= 255 or not 0 <= address <= 65535 or not 1 <= count <= 2000:
            raise HttpError(400, "unit 0 to 255, address 0 to 65535, count 1 to 2000")
        try:
            if function in (5, 6, 15, 16):
                many = 1 if function in (5, 6) else min(count, 123)
                pdu = write_pdu(function, address, [0] * many)
            elif function in (1, 2, 3, 4):
                pdu = struct.pack(">BHH", function, address, count)
            else:
                raise ValueError("function 1 to 6, 15 or 16")
        except ValueError as err:
            raise HttpError(400, str(err)) from None
        if plain_host(host) in self.c.known_clients.blocked:
            return ok({"connect": False, "why": "blocked"})
        others = {x.id: x for x in config.connections if x.kind == "modbus"}
        return ok(check_access(c, config.settings.access, host, unit, pdu, others))

    async def modbus_write(self, request: Request) -> Response:
        data = request.json()
        unit, function, address = self._ints(data, "unit", "function", "address")
        try:
            values = [int(v) for v in data["values"]]
        except (KeyError, TypeError, ValueError):
            raise HttpError(400, "numbers needed: values") from None
        try:
            return ok(
                await self.c.modbus_write(request.params["id"], unit, function, address, values)
            )
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def modbus_scan(self, request: Request) -> Response:
        first, last, timeout_ms = self._ints(request.json(), "first", "last", "timeout_ms")
        try:
            return ok({"job": self.c.start_scan(request.params["id"], first, last, timeout_ms)})
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def running_jobs(self, request: Request) -> Response:
        return ok(self.c.running_jobs(request.params["id"]))

    async def job(self, request: Request) -> Response:

        job = self.c.jobs.get(request.params["job"])
        if job is None:
            raise HttpError(404, "no such job")
        return ok(job)

    async def client_history(self, request: Request) -> Response:
        host = plain_host(request.query.get("host", "").strip())
        days = min(max(_number(request.query, "days", 7, int), 1), 365)
        now = time.time()
        return ok(
            {
                "host": host,
                "days": days,
                "now": now,
                "rows": self.c.sessions.history(host, now - days * 86400),
            }
        )

    async def known_client(self, request: Request) -> Response:
        data = request.json()
        host = data.get("host") if isinstance(data, dict) else None
        if not isinstance(host, str) or not self.c.acknowledge_client(host):
            raise HttpError(404, "no such new client")
        return ok()

    async def client_name(self, request: Request) -> Response:
        """A host's name for all connections, or with "connection" (its id) for that one only:
        Home Assistant's integrations all come from the same address."""
        data = request.json()
        host, name = (data.get("host"), data.get("name")) if isinstance(data, dict) else (0, 0)
        if not isinstance(host, str) or not isinstance(name, str):
            raise HttpError(400, "an IP address and a name are needed")
        connection = data.get("connection") if isinstance(data, dict) else None
        if connection is not None and not isinstance(connection, str):
            raise HttpError(400, "a connection id is needed")
        host = plain_host(host.strip())
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise HttpError(400, "an IP address is needed") from None

        def build(config: AppConfig) -> AppConfig:
            ids = {c.id for c in config.connections}
            if connection is not None and connection not in ids:
                raise HttpError(404, "no such connection")
            try:
                if connection is None:
                    key, names = "client_names", with_name(config.settings.client_names, host, name)
                else:
                    key = "connection_client_names"
                    names = with_connection_name(
                        config.settings.connection_client_names, connection, host, name, ids
                    )
            except ValueError as err:
                raise HttpError(400, str(err)) from None
            values = {**config.settings.to_dict(), key: names}
            return replace(config, settings=Settings.from_dict(values))

        return await self._save(build)

    async def forget_client(self, request: Request) -> Response:
        data = request.json()
        host = data.get("host") if isinstance(data, dict) else None
        if not isinstance(host, str):
            raise HttpError(400, "an IP address is needed")
        host = plain_host(host.strip())
        known = self.c.known_clients.forget(host)
        self.c.sessions.forget(host)
        settings = self.c.config.settings
        named = named_hosts(
            parse_names(settings.client_names),
            parse_connection_names(settings.connection_client_names),
        )
        if host not in named:
            if not known:
                raise HttpError(404, "no such client")
            return ok()

        def build(config: AppConfig) -> AppConfig:
            values = {
                **config.settings.to_dict(),
                "client_names": with_name(config.settings.client_names, host, ""),
                "connection_client_names": without_host(
                    config.settings.connection_client_names, host
                ),
            }
            return replace(config, settings=Settings.from_dict(values))

        return await self._save(build)

    async def block_client(self, request: Request) -> Response:
        data = request.json()
        host = data.get("host") if isinstance(data, dict) else None
        if not isinstance(host, str):
            raise HttpError(400, "an IP address is needed")
        try:
            serial_unaffected = await self.c.block_client(host.strip())
        except ValueError as err:
            raise HttpError(400, str(err)) from None
        # the own ser2net.yaml goes to ser2net as it is: its ports still let the host in
        return ok({"serial_unaffected": serial_unaffected})

    async def unblock_client(self, request: Request) -> Response:
        data = request.json()
        host = data.get("host") if isinstance(data, dict) else None
        if not isinstance(host, str) or not await self.c.unblock_client(host):
            raise HttpError(404, "no such blocked client")
        return ok()

    async def ha_switches(self, request: Request) -> Response:
        return ok(await asyncio.to_thread(switch_entities))

    async def notify_services(self, request: Request) -> Response:
        return ok(await asyncio.to_thread(notify_services))

    async def diagnostics(self, request: Request) -> Response:
        try:
            runtime = self.c.config_file.read_text(encoding="utf-8")
        except OSError:
            runtime = ""
        data = diagnostics.build(
            version=self.version,
            ser2net_version=self.c.ser2net_version,
            snapshot=self.c.snapshot(),
            config=self.c.config.to_dict(),
            runtime_yaml=runtime,
            events=[e.to_dict() for e in self.c.events.history(limit=500)],
        )
        stamp = time.strftime("%Y%m%d-%H%M")
        return Response(
            200,
            data,
            "application/zip",
            {"Content-Disposition": f'attachment; filename="device-proxy-diagnostics-{stamp}.zip"'},
        )

    async def testcase(self, request: Request) -> Response:
        """The last frames as a file for an issue (tools/dev_server.py plays it back)."""
        try:
            case = self.c.testcase(request.params["id"], request.query.get("keep_ids") != "1")
        except ValueError as err:
            raise HttpError(404, str(err)) from None
        stamp = time.strftime("%Y%m%d-%H%M")
        kind = case["connection"]["kind"]
        return Response(
            200,
            json.dumps(case, indent=1).encode(),
            "application/json; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="testcase-{kind}-{stamp}.json"'},
        )

    async def enocean_senders_csv(self, request: Request) -> Response:
        try:
            rows = self.c.enocean_senders(request.params["id"])
        except ValueError as err:
            raise HttpError(404, str(err)) from None
        stamp = time.strftime("%Y%m%d-%H%M")
        return Response(
            200,
            senders_csv(rows),
            "text/csv; charset=utf-8",
            {"Content-Disposition": f'attachment; filename="enocean-senders-{stamp}.csv"'},
        )

    async def enocean_sender_names(self, request: Request) -> Response:
        """Names for sender IDs, all in one saved version of the configuration; an empty name
        takes it away, the IDs not named here stay."""
        names = request.json().get("names")
        if not isinstance(names, dict) or not all(isinstance(v, str) for v in names.values()):
            raise HttpError(400, "names: sender IDs and their names")

        def build(config: AppConfig) -> AppConfig:
            merged = parse_sender_names(config.settings.sender_names)
            for sender, name in names.items():
                merged.pop(sender.upper(), None)
                if name.strip():
                    merged[sender.upper()] = " ".join(name.split())
            text = "\n".join(f"{sender} {name}" for sender, name in merged.items())
            settings = Settings.from_dict({**config.settings.to_dict(), "sender_names": text})
            return replace(config, settings=settings)

        return await self._save(build)

    async def onewire_names(self, request: Request) -> Response:
        """Names for 1-Wire IDs, as enocean_sender_names: an empty name takes it away."""
        names = request.json().get("names")
        if not isinstance(names, dict) or not all(isinstance(v, str) for v in names.values()):
            raise HttpError(400, "names: 1-Wire IDs and their names")

        def build(config: AppConfig) -> AppConfig:
            merged = parse_onewire_names(config.settings.onewire_names)
            for device, name in names.items():
                merged.pop(device.upper(), None)
                if name.strip():
                    merged[device.upper()] = " ".join(name.split())
            text = "\n".join(f"{device} {name}" for device, name in merged.items())
            settings = Settings.from_dict({**config.settings.to_dict(), "onewire_names": text})
            return replace(config, settings=settings)

        return await self._save(build)

    async def onewire_scan(self, request: Request) -> Response:
        try:
            return ok(await self.c.onewire_scan(request.params["id"]))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def onewire_forget(self, request: Request) -> Response:
        device = request.json().get("device")
        if not isinstance(device, str):
            raise HttpError(400, "device: a 1-Wire ID")
        try:
            return ok({"forgotten": self.c.onewire_forget(request.params["id"], device)})
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def enocean_senders(self, request: Request) -> Response:
        try:
            return ok(self.c.enocean_senders(request.params["id"]))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def enocean_send(self, request: Request) -> Response:
        data = request.json()
        if not isinstance(data, dict) or not isinstance(data.get("hex"), str):
            raise HttpError(400, "hex: the frame as hex digits")
        try:
            return ok(await self.c.enocean_send(request.params["id"], data["hex"]))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def enocean_test(self, request: Request) -> Response:
        (count,) = self._ints(request.json(), "count")
        try:
            return ok(await self.c.enocean_test(request.params["id"], count))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def enocean_base_id(self, request: Request) -> Response:
        data = request.json()
        base_id = data.get("base_id") if isinstance(data, dict) else None
        if not isinstance(base_id, str):
            raise HttpError(400, "base_id: like FF-AB-CD-80")
        try:
            return ok(await self.c.enocean_base_id(request.params["id"], base_id))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def enocean_switch(self, request: Request) -> Response:
        data = request.json()
        to = data.get("to") if isinstance(data, dict) else None
        if to not in ("main", "fallback"):
            raise HttpError(400, "to: main or fallback")
        try:
            return ok(self.c.enocean_switch(request.params["id"], str(to)))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def promote_fallback(self, request: Request) -> Response:
        data = request.json()
        old = data.get("old") if isinstance(data, dict) else None
        if old not in ("off", "keep", "delete"):
            raise HttpError(400, "old: off, keep or delete")
        if self.c.config.connection(request.params["id"]) is None:
            raise HttpError(404, "no such connection")
        try:
            result = await self.c.enocean_promote(
                request.params["id"], str(old), names=data.get("names") is True
            )
        except ValueError as err:
            raise HttpError(409, str(err)) from None
        return ok(asdict(result))

    async def capture_start(self, request: Request) -> Response:
        data = request.json()
        peer = data.get("exclusive_peer") if isinstance(data, dict) else None
        if peer is not None and not isinstance(peer, str):
            raise HttpError(400, "exclusive_peer: an address or nothing")
        try:
            return ok(self.c.start_capture(request.params["id"], peer or None))
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def capture_stop(self, request: Request) -> Response:
        return ok(self.c.stop_capture())

    async def incident(self, request: Request) -> Response:
        try:
            return ok({"seconds": self.c.capture_incident(request.params["id"])})
        except ValueError as err:
            raise HttpError(409, str(err)) from None

    async def delete_trace(self, request: Request) -> Response:
        path = self._trace_path(request.params["name"])
        capture = self.c.captures.current
        if capture is not None and capture.path.name == path.name:
            raise HttpError(409, "the capture is still writing this file: stop it first")
        os.unlink(path)
        return ok({"deleted": request.params["name"]})
