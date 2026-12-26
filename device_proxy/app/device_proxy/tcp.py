"""TCP forwarder: a device in the network behind a port of the app, for looking at what goes
to and from it. Every client connection gets a connection of its own to the device and the
bytes pass unchanged, in both directions, so HTTP, WebSocket and any other TCP protocol work.
Without tls_device, TLS passes too and stays unreadable.

With tls_device the app speaks TLS to the device itself, so the trace is readable. Nothing of a
client goes to the device before its certificate is accepted (certs.py). With tls_app too, the
programs speak TLS to the app; who may not connect is turned away before the handshake, and a
client counts only once it has succeeded. TLS cannot end one direction alone (asyncio), so there
a client that ends only its direction loses the answer.

With tcp_decode "http" the trace says what a request and its answer are (http_view.py), and
an answer that does not come or says 5xx starts a capture.

HTTP clients open connections often. So a client here is a host, not a connection, as for
1-Wire: it counts as connected from its first bytes until IDLE_AFTER seconds without a
connection, and max_clients limits the hosts.

With single_connection only one connection at a time gets through, from whatever host, and it ends
as soon as one side closes: for devices that only one program may control. Another one waits up
to PLACE_WAIT for the place, so that a program that closes and connects again is not refused. Its
host is no longer a client after SWEEP seconds without a connection: the place is free."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any, cast

from . import certs
from .clients import plain_host
from .http_view import Exchange
from .modbus import keepalive
from .model import Connection, peer_allowed
from .trace import Chunk

_LOGGER = logging.getLogger(__name__)

EventSink = Callable[..., None]  # (level, kind, **params)
TraceSink = Callable[[Chunk], None]

CONNECT_TIMEOUT = 5.0
DESCRIBE_TIMEOUT = 5.0  # s for openssl to read a device's certificate
IDLE_AFTER = 300.0  # seconds without a connection: the host is no longer a client
SWEEP = 10.0  # s between two looks for such hosts; with single_connection also their limit
LISTEN_RETRY = 10.0
CLOSE_TIMEOUT = 2.0
# s a program waits for the only place (single_connection): longer than the last one takes to end,
# except with TLS on both sides, where the two closings may take CLOSE_TIMEOUT each
PLACE_WAIT = CLOSE_TIMEOUT + 1
CONNECTIONS_PER_HOST = 32
# s without bytes after which a connection ends once one side has sent all it had: a client
# that closed looks the same as one that only ended its direction, and a device may stay silent
HALF_CLOSED_IDLE = 60.0
# TLS cannot end one direction, so a device behind it is not told that the program closed: once
# it has answered, its connection is not held that long (CONNECTIONS_PER_HOST would fill up)
ANSWERED_IDLE = 5.0
REJECT_REPORT_EVERY = 60.0  # s between two events about one host's failed TLS handshakes
BLOCK = 16384
MARK = "tcp "  # before the client in a trace line (traceview.is_tcp)


@dataclass
class Stats:
    bytes_to_device: int = 0
    bytes_from_device: int = 0
    requests: int = 0  # HTTP requests; without tcp_decode: connections
    errors: int = 0  # 5xx answers, unanswered requests, connections the device broke
    refused: int = 0  # connections turned away (networks, all places taken)
    last_error: str = ""
    last_error_at: float = 0.0
    seen: dict[str, float] = field(default_factory=dict)


PROBLEMS = ("errors", "refused")


@dataclass(eq=False)
class _Host:
    """One client: a host, with all its connections."""

    address: str
    since: float
    active: float  # loop time it was last seen, for sweep
    writers: set[asyncio.StreamWriter] = field(default_factory=set)
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)  # one per connection
    requests: int = 0
    errors: int = 0
    bytes_in: int = 0  # from the client
    bytes_out: int = 0  # to the client
    last_request: float = 0.0
    last_path: str = ""


@dataclass(eq=False)
class _Link:
    """One client connection and its connection to the device."""

    client: _Host
    name: str  # "tcp 192.168.1.20:51234", at the end of every trace line
    http: Exchange | None
    timer: asyncio.TimerHandle | None = None  # for the answer to the last request
    active: float = 0.0  # loop time of the last bytes in either direction, for the idle limit
    asked: str = ""  # the request line waiting for its answer
    answered: bool = False  # the device said something after the program's last bytes


def _load_server(
    c: Connection, lan_ip: str | None, make: bool
) -> tuple[ssl.SSLContext, certs.Cert | None]:
    """The context for the programs and the certificate it shows them (in a thread)."""
    context = certs.server_context(c, lan_ip, make=make)
    try:
        shown = certs.server_cert(c)
    except certs.CertError as err:  # only for the panel: the connection works without
        _LOGGER.warning("%s: %s", c.name, err)
        shown = None
    return context, shown


def restart_key(c: Connection, listen: str) -> Connection:
    """What a running forwarder depends on: a change of anything else does not restart it."""
    # a TLS setting counts only while it is in use
    ssl_files = c.tls_app and c.tls_cert == "ssl"
    return replace(
        c,
        name="",
        trace="off",
        notify_missing=False,
        notify_no_client=False,
        incident=False,
        incident_pre_s=30,
        incident_post_s=10,
        incident_triggers="",
        silence_minutes=0,
        silence_restart="",
        power_switch="",
        template="generic",
        remaddr=f"{c.remaddr}|{listen}",
        # read for every connection or request
        max_clients=1,
        timeout=0,
        tcp_decode="",
        request_timeout_ms=3000,
        tls_verify=c.tls_verify if c.tls_device else "pin",
        tls_cert=c.tls_cert if c.tls_app else "own",
        tls_ssl_cert=c.tls_ssl_cert if ssl_files else "",
        tls_ssl_key=c.tls_ssl_key if ssl_files else "",
    )


class TcpProxy:
    def __init__(
        self, c: Connection, listen: str, on_event: EventSink, on_trace: TraceSink
    ) -> None:
        self.c = c
        self.listen = listen
        self.key = restart_key(c, listen)
        self.on_event = on_event
        self.on_trace = on_trace
        self.on_fault: Callable[[str, str], None] = lambda _kind, _text: None
        self.stats = Stats()
        self.clients: dict[str, _Host] = {}
        self.only: str | None = None
        self.refuse: Callable[[str, str], bool] = lambda _host, _name: False
        self.listening = False
        self.listen_error = ""
        self.reachable: bool | None = None  # as the last connection found it
        self.reachable_since = time.time()
        self.port = c.port  # the port listened on (tests: the one the system picked for 0)
        self._server: asyncio.Server | None = None
        self._stopping = False  # run() has ended or is about to
        self._open = 0
        self._free = asyncio.Event()  # set when the last connection has ended
        self.lan_ip: str | None = None  # for the app's certificate, set by the controller
        self._context: ssl.SSLContext | None = None  # for the programs (tls_app)
        self._app_cert: certs.Cert | None = None  # the one _context shows them
        self._stamp: tuple[int | None, ...] = ()  # of the files _context was made from
        self._failed_stamp: tuple[int | None, ...] | None = None  # of files that are unusable
        # connections in their TLS handshake or waiting for the only place, not yet a client's
        self._greeting: dict[asyncio.Task[Any], tuple[str, asyncio.StreamWriter]] = {}
        self._rejected: dict[str, float] = {}  # host: when its failed handshake was last said
        self.pins = certs.Pins()
        # the connections that have certificates to lose, should the pins file be damaged
        self.pin_peers: Callable[[], Iterable[str]] = lambda: ()
        self._accepted: certs.Cert | None = None  # the device's certificate last let through
        self._offered: certs.Cert | None = None  # one that was refused, until accept_cert

    # running

    async def run(self) -> None:
        failed = self._stopping = False
        if self.c.tls_device and self.c.tls_verify == "pin":
            with contextlib.suppress(certs.CertError):  # said by the first connection
                self._accepted = self.pins.get(self.c.id, self.c.upstream)
        try:
            while self._server is None:
                try:
                    if self.c.tls_app:  # without a certificate the port stays closed
                        await self._server_context()
                    await self._start_server()
                except (OSError, certs.CertError) as err:
                    self.listen_error = str(err)
                    if not failed:
                        failed = True
                        self.on_event("error", "listen_failed", port=self.c.port, error=str(err))
                    await asyncio.sleep(LISTEN_RETRY)
            while True:
                await asyncio.sleep(SWEEP)
                self.sweep()
        finally:
            # first: a connection just accepted, whose task has not begun, is in no list below
            self._stopping = True
            self.listening = False
            server, self._server = self._server, None
            if server is not None:
                server.close()
                tasks = [t for client in self.clients.values() for t in client.tasks]
                tasks += list(self._greeting)
                self._end_greetings()
                for client in self.clients.values():
                    self._end(client, abort=True)
                if tasks:
                    await asyncio.wait(tasks, timeout=CLOSE_TIMEOUT)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(server.wait_closed(), CLOSE_TIMEOUT)

    async def _start_server(self) -> None:
        host = self.c.bind or ("127.0.0.1" if self.listen == "local" else None)
        self._server = await asyncio.start_server(
            self._client, host, self.c.port, reuse_address=True
        )
        sockets = sorted(self._server.sockets, key=lambda s: s.family != socket.AF_INET)
        self.port = int(sockets[0].getsockname()[1])
        self.listening, self.listen_error = True, ""

    async def _server_context(self) -> ssl.SSLContext:
        """For the programs, made anew when its files have changed. Unusable new files leave
        the one in use: never plain text, and a renewal halfway does not stop anyone."""
        stamp = certs.server_stamp(self.c)
        if self._context is not None and stamp == self._stamp:
            return self._context
        first = self._context is None
        # with one in use a deleted own certificate is not made anew: programs trust the old one
        loading = asyncio.to_thread(_load_server, self.c, self.lan_ip, first)
        try:
            # the first one may take as long as openssl needs: no program waits for it yet
            context, shown = await asyncio.wait_for(loading, None if first else CONNECT_TIMEOUT)
        except (certs.CertError, TimeoutError) as err:
            if self._context is None:
                raise
            if stamp != self._failed_stamp:
                self._failed_stamp = stamp
                reason = str(err) or "the certificate files could not be read in time"
                self.stats.last_error, self.stats.last_error_at = reason, time.time()
                _LOGGER.warning("%s: %s; the certificate in use stays", self.c.name, reason)
            return self._context
        self._context, self._stamp, self._failed_stamp = context, stamp, None
        self._app_cert = shown
        return context

    async def refresh_certificate(self) -> None:
        """After the app's certificate was made anew: at once, not with the next program."""
        if self._context is not None:  # without one, run() is still trying
            await self._server_context()

    # clients

    def sweep(self) -> None:
        now = asyncio.get_running_loop().time()
        idle = SWEEP if self.c.single_connection else IDLE_AFTER
        for key, client in list(self.clients.items()):
            if not client.writers and now - client.active >= idle:
                self._forget(key)

    def _forget(self, key: str) -> None:
        """A host without a connection is no longer a client."""
        client = self.clients.pop(key)
        self.on_event(
            "info",
            "client_disconnected",
            address=client.address,
            bytes_to_client=client.bytes_out,
            bytes_from_client=client.bytes_in,
        )

    def _allowed(self, writer: asyncio.StreamWriter) -> str | None:
        """The host of a new connection, or None when it is turned away."""
        peer = writer.get_extra_info("peername") or ("?", 0)
        host = plain_host(str(peer[0]))
        if self.refuse(host, self.c.name):
            self.on_event("info", "client_refused_blocked", address=host)
            return None
        sock = writer.get_extra_info("sockname")
        if not peer_allowed(self.c.remaddr, self.listen, peer, sock):
            self.stats.refused += 1
            self.on_event("warning", "client_refused_network", address=host)
            return None
        if self.only and host != self.only:
            self.on_event("info", "client_refused_exclusive", address=host, only=self.only)
            return None
        return host

    def _too_many(self, host: str) -> bool:
        client = self.clients.get(host)
        held = len(client.writers) if client else 0
        held += sum(other == host for other, _ in self._greeting.values())
        if held < CONNECTIONS_PER_HOST:
            return False
        self.stats.refused += 1
        return True

    async def _greet(self, host: str, writer: asyncio.StreamWriter) -> bool:
        """The TLS handshake with a program. False: it is not let in."""
        # at once, before the first await: what is read now would be lost to the handshake
        raw = cast(asyncio.Transport, writer.transport)
        raw.pause_reading()
        if self._too_many(host):
            return False
        task = asyncio.current_task()
        assert task is not None
        self._greeting[task] = (host, writer)
        done = False
        try:
            context = await self._server_context()
            # the timeout of the shutdown also bounds the sending of what is left at the end
            await asyncio.wait_for(
                writer.start_tls(context, ssl_shutdown_timeout=HALF_CLOSED_IDLE), CONNECT_TIMEOUT
            )
            done = True
        except (OSError, TimeoutError):  # ssl.SSLError is an OSError
            self._reject(host)
        except asyncio.CancelledError:  # by _end_greetings
            pass
        finally:
            del self._greeting[task]
            if not done:
                raw.abort()
        return done

    def _reject(self, host: str) -> None:
        now = asyncio.get_running_loop().time()
        self._rejected = {
            h: at for h, at in self._rejected.items() if now - at < REJECT_REPORT_EVERY
        }
        if host not in self._rejected:
            self._rejected[host] = now
            self.on_event("warning", "tls_client_rejected", address=host)

    def _end_greetings(self, wanted: Callable[[str], bool] = lambda _host: True) -> None:
        for task, (host, writer) in list(self._greeting.items()):
            if wanted(host):
                writer.transport.abort()
                task.cancel()

    async def _wait_for_place(
        self, host: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bool:
        """Until the only place is free, for PLACE_WAIT at most: _client_for then says whether it
        is. False: the program is not to have it. What it sends meanwhile stays in the reader."""
        if self._too_many(host):
            return False
        task = asyncio.current_task()
        assert task is not None
        self._greeting[task] = (host, writer)
        try:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(PLACE_WAIT):
                    while self._open:  # another one that waited may have been first
                        await self._free.wait()
        except asyncio.CancelledError:  # by _end_greetings
            return False
        finally:
            del self._greeting[task]
        # a program that has gone meanwhile must not take the place, nor reach the device
        return bool(self._open) or not (reader.at_eof() or reader.exception())

    def _client_for(self, host: str) -> _Host | None:
        """The client a new connection belongs to, or None when there is no place for it.
        Without await until _client has counted it: of two at once only one gets the place."""
        if self.c.single_connection:
            if self._open:
                self.stats.refused += 1
                self.on_event("warning", "client_refused", address=host)
                return None
            for other in [key for key in self.clients if key != host]:
                self._forget(other)  # none has a connection: the next program need not wait
        client = self.clients.get(host)
        if client is not None:
            if len(client.writers) >= CONNECTIONS_PER_HOST:
                self.stats.refused += 1
                return None
            return client
        if len(self.clients) >= self.c.max_clients:
            self.stats.refused += 1
            self.on_event("warning", "client_refused", address=host)
            return None
        client = self.clients[host] = _Host(host, time.time(), asyncio.get_running_loop().time())
        self.on_event("info", "client_connected", address=host)
        return client

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._stopping:
            writer.transport.abort()
            return
        host = self._allowed(writer)
        if host is not None and self.c.tls_app and not await self._greet(host, writer):
            host = None
        if host is not None and self.c.single_connection and self._open:
            # no await between its end and _client_for: the place is still free then
            if not await self._wait_for_place(host, reader, writer):
                host = None
        if self._stopping:  # meanwhile: nothing would end this connection any more
            writer.transport.abort()
            return
        client = None if host is None else self._client_for(host)
        if client is None:
            writer.close()
            return
        peer = writer.get_extra_info("peername") or ("?", 0)
        shown = f"[{client.address}]" if ":" in client.address else client.address
        link = _Link(
            client,
            f"{MARK}{shown}:{peer[1]}",
            Exchange() if self.c.tcp_decode == "http" else None,
        )
        sock = writer.get_extra_info("socket")
        keepalive(sock)
        client.writers.add(writer)
        task = asyncio.current_task()
        assert task is not None
        client.tasks.add(task)
        self._open += 1
        self._free.clear()
        try:
            # cancelled by _end: closed below like a connection that ended
            with contextlib.suppress(asyncio.CancelledError):
                await self._forward(link, reader, writer)
        finally:
            if link.timer is not None:
                link.timer.cancel()
            try:
                writer.close()
                if self.c.tls_app:
                    # TLS still has to send what it holds, for up to HALF_CLOSED_IDLE: until then
                    # the connection stays one of the client's, so that _end can cut it off
                    with contextlib.suppress(OSError, TimeoutError, asyncio.CancelledError):
                        if self.c.single_connection:  # the next program waits for the place
                            await self._wait_closed(writer, sock)
                        else:
                            await writer.wait_closed()
            finally:  # whatever the closing raises: the place must not be lost
                client.tasks.discard(task)
                client.writers.discard(writer)
                client.active = asyncio.get_running_loop().time()
                self._open -= 1
                if not self._open:
                    self._free.set()

    async def _wait_closed(self, writer: asyncio.StreamWriter, sock: Any) -> None:
        """Let a closed connection send what it holds, but for no longer than CLOSE_TIMEOUT: what
        a slow receiver has not taken by then is lost, the place counts for more. sock: the
        writer's, from before it was closed (a closed TLS transport no longer names it)."""
        try:
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), CLOSE_TIMEOUT)
        finally:
            # timed out or cancelled; a transport that has closed by itself cannot be aborted
            if sock is not None and sock.fileno() != -1:
                writer.transport.abort()

    async def _forward(
        self, link: _Link, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            up_reader, upstream = await asyncio.wait_for(self._connect(), CONNECT_TIMEOUT)
        except (OSError, TimeoutError, ValueError) as err:  # ValueError: no usable TLS name
            reason = str(err) or "the device ended the TLS handshake"
            self._down("no answer" if isinstance(err, TimeoutError) else reason)
            writer.transport.abort()  # as the device would: no answer, not an empty one
            return
        sock = upstream.get_extra_info("socket")
        # before the pumps: no byte of the client goes to a certificate that is not accepted
        if self.c.tls_device and not await self._cert_accepted(upstream):
            upstream.close()
            writer.transport.abort()
            if self.c.single_connection:
                await self._wait_closed(upstream, sock)
            return
        self._up()
        link.active = asyncio.get_running_loop().time()
        keepalive(sock)
        if link.http is None:
            self.stats.requests += 1
            link.client.requests += 1
        pumps = [
            asyncio.create_task(self._pipe(link, reader, upstream, to_device=True)),
            asyncio.create_task(self._pipe(link, up_reader, writer, to_device=False)),
        ]
        try:
            loop = asyncio.get_running_loop()
            pending = set(pumps)
            while pending:
                left = None
                untold = len(pending) == 1 and pumps[0].done() and not upstream.can_write_eof()
                if len(pending) == 1:  # half closed
                    left = max(link.active + self._half_closed(link, untold) - loop.time(), 0)
                    if untold:  # the answer may still come: look again then
                        left = min(left, ANSWERED_IDLE)
                done, pending = await asyncio.wait(
                    pending, timeout=left, return_when=asyncio.FIRST_COMPLETED
                )
                if not done and loop.time() - link.active >= self._half_closed(link, untold):
                    break
                if any(not task.result() for task in done):  # broken, not just ended
                    break
                if done and self.c.single_connection:
                    break  # what this side sent is on its way, the place is for the next one
        finally:
            for pump in pumps:
                pump.cancel()
            upstream.close()  # first: cancelled again, the wait below would not come back
            await asyncio.gather(*pumps, return_exceptions=True)
            if self.c.single_connection:  # the device must not see the next one beside this
                await self._wait_closed(upstream, sock)

    def _half_closed(self, link: _Link, untold: bool) -> float:
        """s without bytes after which a half closed connection ends; untold: the program
        closed and the device could not be told."""
        answered = link.answered and not (link.http and link.http.waiting)
        return ANSWERED_IDLE if untold and answered else HALF_CLOSED_IDLE

    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        reader, upstream = await asyncio.open_connection(self.c.host, self.c.host_port)
        try:
            if self._is_itself(upstream):  # before TLS, which would only wait for itself
                raise OSError("the target is this connection's own port")
            if self.c.tls_device:
                await upstream.start_tls(
                    certs.device_context(self.c),
                    server_hostname=self.c.host,
                    ssl_shutdown_timeout=CLOSE_TIMEOUT,
                )
        except BaseException:  # cancelled too
            upstream.transport.abort()
            raise
        return reader, upstream

    async def _cert_accepted(self, upstream: asyncio.StreamWriter) -> bool:
        """May the client's bytes go to the device that showed this certificate?"""
        try:
            der = upstream.get_extra_info("ssl_object").getpeercert(binary_form=True)
            if self.c.tls_verify == "pin":
                return self._matches_pin(await self._described(der))
            try:  # "verify" was done by the handshake, the certificate is only shown
                self._accepted = await self._described(der)
            except certs.CertError:
                self._accepted = None
            return True
        except certs.CertError as err:
            self._down(str(err))
            return False
        except BaseException:
            upstream.close()
            raise

    async def _described(self, der: bytes) -> certs.Cert:
        fingerprint = certs.fingerprint(der)
        for known in (self._accepted, self._offered):
            if known is not None and known.fingerprint == fingerprint:
                return known  # no openssl run for every connection
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(certs.describe, der, DESCRIBE_TIMEOUT), DESCRIBE_TIMEOUT
            )
        except TimeoutError as err:
            raise certs.CertError("openssl did not read the certificate in time") from err

    def _matches_pin(self, cert: certs.Cert) -> bool:
        """Compares with the remembered certificate, remembering this one on first contact.
        Without await: of two connections at once only the first can be the first contact."""
        try:
            pinned = self.pins.get(self.c.id, self.c.upstream)
            if pinned is None:
                # in "pin" mode _accepted is of this target (restart_key): the file lost it
                pinned = self._accepted
                if pinned is None:
                    if self.pins.lost(self.c.id):
                        raise certs.CertError(
                            "the remembered certificate was lost and has to be accepted again"
                        )
                    pinned = cert
                # also when this is another one: a restart must not take it for the first
                self.pins.set(self.c.id, self.c.upstream, pinned)
        except certs.CertError:
            self._offered = cert  # accept_cert is the way out
            raise
        self._accepted = pinned
        if pinned.fingerprint == cert.fingerprint:
            self._offered = None
            return True
        if self._offered is None or self._offered.fingerprint != cert.fingerprint:
            self.on_event(
                "error", "tls_cert_changed", target=self.c.upstream, fingerprint=cert.fingerprint
            )
        self._offered = cert
        self.stats.last_error = "the certificate of the device has changed"
        self.stats.last_error_at = time.time()
        if self.reachable is not False:  # without tcp_down: tls_cert_changed says it
            self.reachable, self.reachable_since = False, time.time()
        return False

    def accept_cert(self, fingerprint: str) -> bool:
        """Remember the refused certificate, if it is still the one the user saw."""
        cert = self._offered
        if cert is None or cert.fingerprint != fingerprint:
            return False
        try:
            try:
                self.pins.set(self.c.id, self.c.upstream, cert)
            except certs.CertError:
                # only a damaged file is replaced, and only here; this connection is noted as
                # lost too, should its certificate not get into the new file
                self.pins.reset(self.pin_peers())
                self.pins.set(self.c.id, self.c.upstream, cert)
        except certs.CertError as err:
            self.stats.last_error, self.stats.last_error_at = str(err), time.time()
            return False
        self._accepted, self._offered = cert, None
        return True

    def _tls_state(self) -> dict[str, Any] | None:
        if not self.c.tls_device:
            return None
        return {
            "pinned": asdict(self._accepted) if self._accepted else None,
            "offered": asdict(self._offered) if self._offered else None,
            # the certificate shown to programs
            "app": asdict(self._app_cert) if self._app_cert else None,
        }

    def _is_itself(self, upstream: asyncio.StreamWriter) -> bool:
        """Did the connection to the device arrive at this forwarder again (the host's own
        address or name as the target)?"""
        peer = upstream.get_extra_info("peername")
        sock = upstream.get_extra_info("sockname")
        if not peer or not sock or peer[1] != self.port or peer[0] != sock[0]:
            return False
        return not self.c.bind or self.c.bind == peer[0]

    async def _pipe(
        self,
        link: _Link,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        to_device: bool,
    ) -> bool:
        """One direction until its sender ends (True: the other one may go on) or the
        connection is over (False)."""
        loop = asyncio.get_running_loop()
        while True:
            left = link.active + self.c.timeout - loop.time() if self.c.timeout else None
            try:
                data = await asyncio.wait_for(reader.read(BLOCK), left)
            except TimeoutError:
                if loop.time() - link.active < self.c.timeout:
                    continue  # the other direction had something meanwhile
                return False  # the connection's own idle limit
            except OSError as err:
                if not to_device:
                    self._fault(link, "tcp_error", f"the device broke the connection: {err}")
                return False
            if not data:
                # TLS cannot end one direction: a program is told the device is done by
                # closing, and one that closed its TLS gets no answer any more
                if not writer.can_write_eof() if not to_device else self.c.tls_app:
                    return False
                with contextlib.suppress(OSError):
                    if writer.can_write_eof():
                        writer.write_eof()
                return True
            link.active = loop.time()
            if to_device:
                self._from_client(link, data)
            else:
                self._from_device(link, data)
            try:
                writer.write(data)
                await writer.drain()  # a slow reader: read on only once it has this
                link.active = loop.time()
            except OSError:
                return False

    def _from_client(self, link: _Link, data: bytes) -> None:
        now = time.time()
        client = link.client
        link.answered = False
        client.bytes_in += len(data)
        self.stats.bytes_to_device += len(data)
        line = link.http.request(data, now) if link.http else ""
        if line:
            count = line.count(", ") + 1
            client.requests += count
            self.stats.requests += count
            client.last_path = line
            if link.timer is None:
                link.asked = line
                self._expect(link, line)
        elif link.timer is not None:  # more of the request: the answer is due after all of it
            link.timer.cancel()
            self._expect(link, link.asked)
        client.last_request = now
        self._trace("tx", data, line, link)

    def _expect(self, link: _Link, request: str) -> None:
        link.timer = asyncio.get_running_loop().call_later(
            self.c.request_timeout_ms / 1000, self._unanswered, link, request
        )

    def _unanswered(self, link: _Link, request: str) -> None:
        link.timer = None
        seconds = f"{self.c.request_timeout_ms / 1000:g}"
        self._fault(link, "tcp_timeout", f"no answer within {seconds} s: {request}")

    def _from_device(self, link: _Link, data: bytes) -> None:
        link.answered = True
        link.client.bytes_out += len(data)
        self.stats.bytes_from_device += len(data)
        line = link.http.answer(data, time.time()) if link.http else ""
        if link.timer is not None:
            link.timer.cancel()
            link.timer = None
            if link.http and link.http.interim:  # "go on": the answer is still to come
                self._expect(link, link.asked)
        self._trace("rx", data, line, link)
        if link.http and link.http.status >= 500:
            self._fault(link, "http_error", line)

    def _fault(self, link: _Link, kind: str, text: str) -> None:
        link.client.errors += 1
        self.stats.errors += 1
        self.stats.last_error, self.stats.last_error_at = text, time.time()
        self.on_fault(kind, f"{text} · {link.name}")

    def _trace(self, direction: str, data: bytes, line: str, link: _Link) -> None:
        info = f"{line} · {link.name}" if line else link.name
        self.on_trace(Chunk(time.time(), direction, data, info=info))

    def _up(self) -> None:
        if self.reachable is not True:
            if self.reachable is False:
                self.on_event("info", "tcp_back", target=self.c.upstream)
            self.reachable, self.reachable_since = True, time.time()

    def _down(self, error: str) -> None:
        self.stats.last_error, self.stats.last_error_at = error, time.time()
        if self.reachable is not False:
            self.reachable, self.reachable_since = False, time.time()
            self.on_event("warning", "tcp_down", target=self.c.upstream, error=error)

    def _end(self, client: _Host, *, abort: bool = False) -> int:
        """Close a host's connections, those to the device too: a device may never close its
        side just because the client's ended. With TLS to the client they are cut off: closing
        would wait for a client that does not read."""
        writers = list(client.writers)
        for writer in writers:
            if abort or self.c.tls_app:
                writer.transport.abort()
            else:
                writer.close()
        for task in list(client.tasks):
            task.cancel()
        return len(writers)

    def disconnect_clients(self, keep: str | None = None) -> int:
        self._end_greetings(lambda host: host != keep)
        return sum(self._end(c) for c in list(self.clients.values()) if c.address != keep)

    def disconnect_host(self, host: str) -> int:
        self._end_greetings(lambda other: other == host)
        client = self.clients.get(host)
        return 0 if client is None else self._end(client)

    def acknowledge(self, what: str) -> None:
        s = self.stats
        if what == "counters":
            s.seen.update({k: getattr(s, k) for k in PROBLEMS}, counters_at=time.time())
        elif what == "last_error":
            s.seen["last_error_at"] = s.last_error_at
        else:
            raise ValueError("counters or last_error")

    def state(self) -> dict[str, Any]:
        s = self.stats
        return {
            "listening": self.listening,
            "listen_error": self.listen_error,
            "reachable": self.reachable,
            "reachable_since": self.reachable_since,
            "target": self.c.upstream,
            "requests": s.requests,
            "errors": s.errors,
            "refused": s.refused,
            "last_error": s.last_error,
            "last_error_at": s.last_error_at or None,
            "seen": dict(s.seen),
            "connections": self._open,
            "tls": self._tls_state(),
        }


# what the app shows of a TCP connection (kinds.py)


def loaded(c: Connection) -> dict[str, Any]:
    """The values of the "tcp_loaded" event at start."""
    places = 1 if c.single_connection else c.max_clients
    return {"target": c.upstream, "port": c.port, "max_clients": places}


def client_row(client: _Host) -> dict[str, Any]:
    return {
        "address": client.address,
        "since": client.since,
        "bytes_to_client": client.bytes_out,
        "bytes_from_client": client.bytes_in,
        "requests": client.requests,
        "errors": client.errors,
        "last_request": client.last_request,
        "last_path": client.last_path,
        "connections": len(client.writers),
        "queued": 0,
        "stuck": False,
    }


def mqtt_entities(
    prefix: str, c: Connection, entity: Callable[..., dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    key = f"device_proxy_{c.id}"
    return {
        f"{prefix}/binary_sensor/{key}/reachable/config": entity(
            "reachable",
            value_template="{{ 'ON' if value_json.reachable else 'OFF' }}",
            device_class="connectivity",
        ),
        f"{prefix}/sensor/{key}/requests/config": entity(
            "requests",
            value_template="{{ value_json.requests }}",
            state_class="total_increasing",
            icon="mdi:swap-vertical",
            entity_category="diagnostic",
        ),
    }


def mqtt_state(state: dict[str, Any]) -> dict[str, Any]:
    return {"reachable": state["reachable"] is True, "requests": state["requests"]}
