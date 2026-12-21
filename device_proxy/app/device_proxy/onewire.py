"""1-Wire: an owserver (OWFS) shared with several programs, with a look at the bus.

The source is an owserver in the network (link "owserver": host and host_port), for example
the one that has the USB adapter today. Clients connect here instead, with the same
protocol: Home Assistant's onewire integration, owhttpd, pyownet scripts, other systems.

owserver already serves several clients itself; what the proxy adds is one place to see who
asks what, whether the bus answers and which devices are on it. Every client connection
gets a connection of its own to the owserver, and the bytes pass unchanged, so persistent
connections, the owserver's keepalive pings and every message type work as before. On the
way the proxy reads the message headers (24 bytes each, then the path): it counts requests,
errors and the time to the answer, writes the path to the trace, and answers a write of a
client that may not write (write_access, as for Modbus) itself with the owserver's error
-EACCES; that write never reaches the bus.

Most owserver clients (pyownet, which Home Assistant uses) open a connection for each
request. So a client here is a host, not a connection: it counts as connected from its first
request until IDLE_AFTER seconds without one, and max_clients limits the hosts.

The app reads the device list (DIRALL "/", from the owserver's cache) every PROBE_SECONDS:
that is the reachability check and the list of devices with their family.

With link "usb" the 1-Wire USB adapter (DS2490 inside the DS9490R and DS1490F) is on this
host, and the app runs its own owserver for it (OwServer): on 127.0.0.1 and a free port, so
only the proxy reaches it, and the proxy works as with an owserver in the network. owserver
takes the adapter from the kernel's ds2490 driver itself. The DS2490 is known to stop
answering after a while: WATCHDOG_MISSES device lists in a row without an answer start
owserver again, and after RESET_AFTER such restarts without an answer the adapter gets a USB
reset (as unplugging it does), at most once in RESET_PAUSE.

With link "link" the bus is on a serial 1-Wire master of iButtonLink (LINK, Link45, LinkUSB
in its LINK mode) behind a serial bridge in the network (Lantronix XPort, USR-TCP232, a
ser2net in raw mode): the app runs its own owserver for it, and the proxy works as with USB.
owserver's own --link=host:port speaks Telnet (RFC 2217) to the bridge, and a bridge in raw
TCP mode (as most XPorts are set up, and as IP-Symcon talks to them) hands its IAC bytes on
to the master. So the app keeps the TCP connection itself (LinkBridge) and gives owserver a
pseudo terminal instead: --link=/dev/pts/N, a serial LINK to owserver, every byte passed
unchanged. There is no USB reset: the watchdog only starts owserver again. With
link_protocol "ds2480b" owserver speaks the binary DS2480B protocol to the master instead
(-d /dev/pts/N): the LINKs understand it too, and a DS2480B or DS9097U on a serial bridge
speaks nothing else.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import logging
import os
import re
import socket
import struct
import termios
import time
import tty
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from . import onewire_bus
from .clients import plain_host
from .devices import UsbDevice, reset_node, usb_devices
from .modbus import keepalive, may_write
from .model import Connection, from_this_host, peer_allowed
from .trace import Chunk

_LOGGER = logging.getLogger(__name__)

EventSink = Callable[..., None]  # (level, kind, **params)
Waiting = tuple[float, str, str, dict[str, Any] | None]  # a request sent to the owserver
TraceSink = Callable[[Chunk], None]

HEADER = struct.Struct(">iiiiii")  # version, payload, type or ret, flags, size, offset
SERVER_MESSAGE = 1 << 16  # version: a message from another owserver, with tokens after it
TOKEN_SIZE = 16
MAX_TOKENS = 64
MAX_REQUEST = 65536  # payload of a request: a path and the data to write
MAX_ANSWER = 1 << 20  # payload of an answer: a large directory
PING = -1  # payload of the owserver's "still working" message, which has no body
PERSISTENCE = 0x04  # flags: the connection stays open for the next request

MSG = {
    0: "error",
    1: "nop",
    2: "read",
    3: "write",
    4: "dir",
    5: "size",
    6: "presence",
    7: "dirall",
    8: "get",
    9: "dirallslash",
    10: "getslash",
}
MSG_READ, MSG_WRITE, MSG_DIR, MSG_DIRALL = 2, 3, 4, 7
DIRS = {"dir", "dirall", "dirallslash"}

CONNECT_TIMEOUT = 5.0  # seconds to reach the owserver
PROBE_SECONDS = 30.0  # between two reads of the device list
PROBE_TIMEOUT = 10.0
SCAN_TIMEOUT = 30.0  # a search of the whole bus, not the cached list
IDLE_AFTER = 300.0  # seconds without a request: the host is no longer a client
SWEEP = 10.0  # seconds between two looks for such hosts
LISTEN_RETRY = 10.0
CLOSE_TIMEOUT = 2.0
ANSWERS_KEPT = 100  # answer times the average is taken over
CONNECTIONS_PER_HOST = 32  # open connections of one host at a time; more are refused
# a new connection must bring its first request within this time; owserver clients send it
# at once, so one that sends nothing (or half a header) only holds a place
FIRST_REQUEST = 30.0
HTTP_CLIENT = "HTTP"  # owhttpd's own connections, for the HTTP port's programs
HTTP_UNAVAILABLE = (
    b"HTTP/1.0 503 Service Unavailable\r\nContent-Type: text/plain\r\nConnection: close\r\n"
    b"\r\nowhttpd is not running\r\n"
)
BAD_SHOWN = 32  # bytes of a bad first request said in its event, as hex

OWSERVER = "owserver"
OWHTTPD = "owhttpd"
ADAPTER = ("04fa", "2490")  # vendor and product of the DS2490 (DS9490R, DS1490F)
OWSERVER_DELAYS = (1, 2, 5, 10, 30)  # seconds before starting an ended owserver again
OWSERVER_STABLE = 60.0  # a run this long resets the delay
OWSERVER_STOP = 5.0  # seconds owserver gets to end before it is killed
FIRST_PROBE = 10.0  # seconds the own owserver gets to take connections before the first look
WATCHDOG_MISSES = 2  # device lists in a row without an answer: owserver starts again
RESET_AFTER = 2  # such restarts without an answer since: the adapter gets a USB reset
RESET_PAUSE = 600.0  # at most one automatic USB reset in this many seconds
USB_BACK = 3.0  # seconds after a USB reset before owserver opens the adapter again
LOG_KEPT = 20  # owserver's last log lines in the state
WAKE = b"\r"  # to a LINK master before owserver starts: ends byte mode or a half command
# to a DS2480B (and a LINK spoken to as one) instead: from data mode back to command mode,
# where owserver's detection expects it; in command mode it changes nothing
WAKE_DS2480B = b"\xe3"
ECHO_BYTES = 16  # all of the first this many bytes back unchanged: the bridge only echoes
WAKE_SECONDS = 0.2  # its answer, if any, is dropped after this
PTY_KEPT = 65536  # bytes from the bridge kept for owserver while it reads none; older go
WRITES_KEPT = 100  # the last writes (switching an output), allowed or refused
STATISTICS_SECONDS = 60.0  # between two reads of the owserver's error counters
INFO_SECONDS = 600.0  # between two reads of the adapter's name and the owserver's version
# what the owserver says about its first adapter and itself; 2.x had /system/adapter/
INFO_PATHS = {
    "name": ("/bus.0/interface/settings/name", "/system/adapter/name.0"),
    "address": ("/bus.0/interface/settings/address", "/system/adapter/address.0"),
    "version": ("/bus.0/interface/settings/version", "/system/adapter/version.0"),
    "owserver": ("/system/configuration/version",),
}

DEVICE_ID = re.compile(r"[0-9A-F]{2}\.[0-9A-F]{12}")
# family code → the usual chip (the owserver tells the exact one in <id>/type)
FAMILIES = {
    "01": "DS1990A / DS2401",
    "02": "DS1991",
    "04": "DS1994",
    "06": "DS1993",
    "08": "DS1992",
    "0A": "DS1995",
    "0C": "DS1996",
    "05": "DS2405",
    "10": "DS18S20",
    "12": "DS2406",
    "1D": "DS2423",
    "20": "DS2450",
    "22": "DS1822",
    "26": "DS2438",
    "28": "DS18B20",
    "29": "DS2408",
    "3A": "DS2413",
    "3B": "DS1825",
    "42": "DS28EA00",
    "7E": "EDS00xx",
    "81": "DS1420",  # the ID chip inside the DS9490 and DS1490F USB adapters
    "EF": "HobbyBoards",
}


class ProtocolError(ValueError):
    """Bytes that are no owserver message: the connection is closed."""


@dataclass
class Stats:
    bytes_to_device: int = 0
    bytes_from_device: int = 0
    requests: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(("read", "write", "dir", "other"), 0)
    )
    errors: int = 0  # answers with a negative return value
    blocked: int = 0  # writes turned away (write_access)
    refused: int = 0  # connections turned away (networks, max_clients)
    bad_requests: int = 0  # connections whose first bytes were no complete request
    last_error: str = ""
    last_error_at: float = 0.0
    seen: dict[str, float] = field(default_factory=dict)  # marked as seen in the app


# the counters of trouble the app shows, and can mark as seen
PROBLEMS = ("errors", "blocked", "refused")


@dataclass
class Watchdog:
    misses: int = 0  # device lists in a row without an answer
    restarts: int = 0  # owserver started again since the bus last answered
    resets: int = 0  # USB resets since the start
    last_reset: float | None = None


@dataclass(eq=False)
class _Host:
    """One client: a host, with all its connections."""

    address: str  # the host ("192.168.1.20"); owserver clients connect again for each request
    host: str
    since: float
    last: float  # wall time of its last request
    active: float  # loop time of its last request, for IDLE_AFTER
    local: bool = False  # on this host (counts as 127.0.0.1 for write_access)
    writers: set[asyncio.StreamWriter] = field(default_factory=set)
    requests: int = 0
    errors: int = 0
    blocked: int = 0
    bytes_in: int = 0  # from the client
    bytes_out: int = 0  # to the client
    last_path: str = ""


def restart_key(c: Connection, listen: str) -> Connection:
    """What a running proxy depends on: a change of anything else does not restart it."""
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
        # read for every client or request
        max_clients=1,
        timeout=0,
        # owhttpd runs read-only unless every client may write
        write_access="all" if not c.http_port or c.write_access == "all" else "none",
        write_clients="",
    )


def request(kind: int, path: str, flags: int = 0, size: int = 0) -> bytes:
    """A client's message: header and the path ending in NUL."""
    payload = path.encode() + b"\0"
    return HEADER.pack(0, len(payload), kind, flags, size, 0) + payload


def answer(ret: int, payload: bytes = b"", flags: int = 0) -> bytes:
    """An owserver's message: header and payload."""
    return HEADER.pack(0, len(payload), ret, flags, len(payload), 0) + payload


async def _exactly(reader: asyncio.StreamReader, size: int, seen: bytearray | None) -> bytes:
    """readexactly, keeping in seen what came, also when the rest does not come."""
    if seen is None:
        return await reader.readexactly(size)
    got = bytearray()
    while len(got) < size:
        chunk = await reader.read(size - len(got))
        if not chunk:
            raise asyncio.IncompleteReadError(bytes(got), size)
        got += chunk
        seen += chunk
    return bytes(got)


async def read_request(
    reader: asyncio.StreamReader, seen: bytearray | None = None
) -> tuple[bytes, int, int, str]:
    """One client message: (all its bytes, type, flags, path); EOF before a header raises
    IncompleteReadError. seen gets the bytes read, for saying what a bad request was."""
    head = await _exactly(reader, HEADER.size, seen)
    version, payload, kind, flags, _size, _offset = HEADER.unpack(head)
    tokens = version & 0xFFFF if version & SERVER_MESSAGE else 0
    if not 0 <= payload <= MAX_REQUEST or tokens > MAX_TOKENS:
        raise ProtocolError(f"not an owserver request (payload {payload})")
    body = await _exactly(reader, payload + tokens * TOKEN_SIZE, seen)
    path = body[:payload].split(b"\0", 1)[0].decode("utf-8", "replace")
    return head + body, kind, flags, path


async def read_answer(reader: asyncio.StreamReader) -> tuple[bytes, int, int]:
    """One owserver message: (all its bytes, return value, payload length; PING for a
    keepalive)."""
    head = await reader.readexactly(HEADER.size)
    _version, payload, ret, _flags, _size, _offset = HEADER.unpack(head)
    if payload == PING:
        return head, ret, PING
    if not 0 <= payload <= MAX_ANSWER:
        raise ProtocolError(f"not an owserver answer (payload {payload})")
    return head + await reader.readexactly(payload), ret, payload


def parse_devices(payload: bytes) -> list[str]:
    """The device IDs in a DIRALL answer ("/28.A1B2C3D4E5F6,/bus.0,/settings,…")."""
    text = payload.split(b"\0", 1)[0].decode("ascii", "replace")
    found = []
    for entry in text.split(","):
        name = entry.strip().strip("/").rsplit("/", 1)[-1].upper()
        if DEVICE_ID.fullmatch(name) and name not in found:
            found.append(name)
    return found


def http_path(line: bytes) -> str:
    """The path of an HTTP request line ("GET /28.A1B2C3D4E5F6/temperature HTTP/1.1")."""
    parts = line.decode("latin-1").split()
    return parts[1][:256] if len(parts) >= 2 else line.decode("latin-1").strip()[:64]


def error_name(ret: int) -> str:
    return errno.errorcode.get(-ret, str(ret))


def free_port() -> int:
    """A port nothing listens on now, on 127.0.0.1 (for the own owserver)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def adapter_args(c: Connection, tty_path: str = "") -> list[str]:
    """owserver's arguments for the connection's bus master: -u the first USB adapter,
    --link the LINK master on the pseudo terminal of its LinkBridge, -d the same master
    spoken to as a DS2480B."""
    if c.link == "link":
        return ["-d", tty_path] if c.link_protocol == "ds2480b" else [f"--link={tty_path}"]
    return ["-u"]


class LinkBridge:
    """The serial bridge of a LINK master as a serial device for owserver: a pseudo
    terminal (path) whose bytes go over plain TCP to host:port and back, unchanged. The
    connection is kept while the app runs and made again when it ends; bytes owserver sends
    meanwhile are dropped, as on a cable that is out. owserver only starts once it is there
    (ready), and on_up says when it is there again after it ended.

    A master that answers sends back other bytes than it gets (its version, the replies to
    owserver's detection). If every byte comes back unchanged, something only echoes: a
    master stuck in a mode that puts each byte on the bus (LINK byte mode, DS2480B data
    mode) or a bridge that hears itself (RS485 two-wire): echo says so."""

    def __init__(
        self,
        host: str,
        port: int,
        on_up: Callable[[], None] | None = None,
        wake: bytes = WAKE,
    ) -> None:
        self.host, self.port = host, port
        self.on_up = on_up or (lambda: None)  # connected again (not the first time)
        self.wake = wake  # sent to the master before owserver starts (ready)
        self._sent = bytearray()  # sent on this connection, not yet back (echo)
        self._echoed = 0  # bytes back unchanged on this connection
        self._answered = False  # a byte came back that was not sent: the master answers
        self._up = asyncio.Event()
        self._pending = bytearray()  # from the bridge, not yet taken by the pseudo terminal
        self._writing = False  # waiting for the pseudo terminal to take more
        self.path = ""  # the pseudo terminal owserver opens (/dev/pts/N)
        self.connected = False
        self.since: float | None = None  # connected or not since
        self.error = ""  # why it is not connected
        self.connects = 0
        self.bytes_to_bridge = self.bytes_from_bridge = 0
        self._master = self._slave = -1
        self._writer: asyncio.StreamWriter | None = None

    def open(self) -> None:
        self._master, self._slave = os.openpty()
        # the app keeps the slave open too: owserver closing it (when it ends) would end
        # the master's reads with EIO
        tty.setraw(self._slave)
        os.set_blocking(self._master, False)
        self.path = os.ttyname(self._slave)

    def close(self) -> None:
        for fd in (self._master, self._slave):
            if fd >= 0:
                with contextlib.suppress(OSError):
                    os.close(fd)
        self._master = self._slave = -1

    def flush(self) -> None:
        """Before owserver starts: nothing left over from the one before."""
        self._pending.clear()
        if self._slave >= 0:
            with contextlib.suppress(OSError):
                termios.tcflush(self._slave, termios.TCIOFLUSH)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        loop.add_reader(self._master, self._from_pty)
        failures = 0
        try:
            while True:
                try:
                    reader, writer = await asyncio.wait_for(
                        asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT
                    )
                except (OSError, TimeoutError) as err:
                    self._state(False, _text(err) if isinstance(err, OSError) else "no answer")
                    await asyncio.sleep(OWSERVER_DELAYS[min(failures, len(OWSERVER_DELAYS) - 1)])
                    failures += 1
                    continue
                failures = 0
                keepalive(writer.get_extra_info("socket"))
                self.connects += 1
                self._writer = writer
                self._sent.clear()
                self._echoed, self._answered = 0, False
                self._state(True, "")
                self._up.set()
                if self.connects > 1:
                    self.on_up()  # owserver looks for the master again
                try:
                    while data := await reader.read(4096):
                        self.bytes_from_bridge += len(data)
                        self._compare(data)
                        self._to_pty(data)
                    error = "closed by the bridge"
                except OSError as err:
                    error = _text(err)
                finally:
                    self._up.clear()
                    self._writer = None
                    writer.close()
                self._state(False, error)
                await asyncio.sleep(OWSERVER_DELAYS[0])
        finally:
            loop.remove_reader(self._master)
            if self._writing:
                loop.remove_writer(self._master)
                self._writing = False
            if self._writer is not None:
                self._writer.close()
                self._writer = None

    async def ready(self) -> None:
        """Before owserver starts: wait for the bridge, wake the master, drop what is left.
        A raw TCP bridge cannot pass the BREAK owserver sends for that, so wake stands in
        (a CR for LINK, 0xE3 for DS2480B)."""
        await self._up.wait()
        self._send(self.wake)
        await asyncio.sleep(WAKE_SECONDS)
        self.flush()

    @property
    def echo(self) -> bool:
        """Everything that came back on this connection was what the app sent."""
        return self.connected and not self._answered and self._echoed >= ECHO_BYTES

    def _send(self, data: bytes) -> None:
        if self._writer is None or not data:
            return
        self.bytes_to_bridge += len(data)
        self._writer.write(data)
        if not self._answered:
            self._sent += data
            del self._sent[:-PTY_KEPT]

    def _compare(self, data: bytes) -> None:
        """Bytes from the bridge against those sent: the same in the same order is an echo."""
        if self._answered:
            return
        if data == self._sent[: len(data)]:
            del self._sent[: len(data)]
            self._echoed += len(data)
        else:
            self._answered = True
            self._sent.clear()

    def _to_pty(self, data: bytes) -> None:
        self._pending += data
        if len(self._pending) > PTY_KEPT:  # owserver reads none: the oldest go
            del self._pending[: len(self._pending) - PTY_KEPT]
        self._write_pty()

    def _write_pty(self) -> None:
        """As much as the pseudo terminal takes; the rest when it takes more."""
        while self._pending:
            try:
                n = os.write(self._master, self._pending)
            except BlockingIOError:
                break
            except OSError:  # closed
                self._pending.clear()
                break
            del self._pending[:n]
        loop = asyncio.get_running_loop()
        if self._pending and not self._writing:
            loop.add_writer(self._master, self._write_pty)
            self._writing = True
        elif not self._pending and self._writing:
            loop.remove_writer(self._master)
            self._writing = False

    def _from_pty(self) -> None:
        try:
            data = os.read(self._master, 4096)
        except OSError:  # BlockingIOError: nothing there after all
            return
        self._send(data)

    def _state(self, connected: bool, error: str) -> None:
        if connected != self.connected or self.since is None:
            self.since = time.time()
            if connected:
                _LOGGER.info("serial bridge %s:%s connected", self.host, self.port)
            else:
                _LOGGER.warning("serial bridge %s:%s: %s", self.host, self.port, error)
        self.connected, self.error = connected, error

    def state(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "since": self.since,
            "error": self.error,
            "connects": self.connects,
            "path": self.path,
            "bytes_to_bridge": self.bytes_to_bridge,
            "bytes_from_bridge": self.bytes_from_bridge,
            "echo": self.echo,
        }


class OwServer:
    """The app's own owserver on the USB adapter or the LINK master: started again when it
    ends."""

    name = "owserver"

    def __init__(
        self,
        port: int,
        on_exit: Callable[[int | None, float], None],
        binary: str = "",
        cache_s: int = 15,
        adapter: Callable[[], list[str]] | None = None,
        before_start: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.port = port
        self.adapter = adapter or (lambda: ["-u"])  # adapter_args()
        self.before_start = before_start or _nothing  # waited for before each start
        self.waiting = False  # in before_start
        self.cache_s = cache_s  # --timeout_volatile: a read value answered from the cache
        self.on_exit = on_exit  # (exit code, seconds until the next start)
        self.binary = binary or OWSERVER
        self.restarts = 0  # after it ended by itself
        self.starts = 0
        self.started_at: float | None = None
        self.last_exit: int | None = None
        self.start_error = ""
        self.log: deque[str] = deque(maxlen=LOG_KEPT)
        self._proc: asyncio.subprocess.Process | None = None
        self._again = False  # restart() asked for it: no delay, no event
        self._started = asyncio.Event()  # a new owserver process is there
        self._paused = False  # restart_with(): no new start until the adapter is reset
        self._resume = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def command(self) -> list[str]:
        # the bus master (adapter_args); errors to stderr (2), which the app logs
        return [
            self.binary, "--foreground", "--error_print=2", "--error_level=1",
            *self.adapter(), "-p", f"127.0.0.1:{self.port}", f"--timeout_volatile={self.cache_s}",
        ]  # fmt: skip

    async def run(self) -> None:
        failures = 0
        loop = asyncio.get_running_loop()
        try:
            while True:
                while self._paused:
                    self._resume.clear()
                    await self._resume.wait()
                started = loop.time()
                code = await self._run_once()
                if self._again:
                    self._again = False
                    continue
                if loop.time() - started >= OWSERVER_STABLE:
                    failures = 0
                delay = OWSERVER_DELAYS[min(failures, len(OWSERVER_DELAYS) - 1)]
                failures += 1
                self.restarts += 1
                self.on_exit(code, delay)
                await asyncio.sleep(delay)
        finally:
            # also when cancelled a second time while waiting: owserver must not stay
            await asyncio.shield(self.terminate())

    async def _run_once(self) -> int | None:
        self.waiting = True
        try:
            await self.before_start()
        finally:
            self.waiting = False
        # a free port for each start: one taken meanwhile by another program would keep
        # owserver from listening on every start again
        self.port = free_port()
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self.command(),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as err:
            self.start_error = str(err)
            self.last_exit = None
            return None
        self.start_error, self.started_at = "", time.time()
        self.starts += 1
        self._started.set()
        assert self._proc.stdout is not None
        while True:
            try:
                raw = await self._proc.stdout.readline()
            except ValueError:  # a line over 64 KiB
                continue
            if not raw:
                break
            if line := raw.decode(errors="replace").strip():
                self.log.append(line)
                _LOGGER.info("%s: %s", self.name, line)
        self.last_exit = await self._proc.wait()
        return self.last_exit

    async def restart(self) -> None:
        """End owserver; run() starts it again at once (waited for, up to OWSERVER_STOP)."""
        if not self.running:
            return
        self._again = True
        self._started.clear()
        await self.terminate()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._started.wait(), OWSERVER_STOP)

    async def restart_with(self, between: Callable[[], None]) -> None:
        """End owserver, run between (in a thread), start it again after USB_BACK."""
        running = self.running
        self._again = running
        self._started.clear()
        self._paused = True
        await self.terminate()
        try:
            await asyncio.to_thread(between)
        finally:
            await asyncio.sleep(USB_BACK)  # the adapter comes back on the bus
            self._paused = False
            self._resume.set()
        if running:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._started.wait(), OWSERVER_STOP)

    async def terminate(self) -> None:
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), OWSERVER_STOP)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    def state(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "waiting": self.waiting,
            "port": self.port,
            "started_at": self.started_at if self.running else None,
            "restarts": self.restarts,
            "last_exit": self.last_exit,
            "start_error": self.start_error,
            "log": list(self.log),
        }


class OwHttpd(OwServer):
    """owhttpd for programs that read the bus over HTTP (port 2121 in OWFS): on 127.0.0.1 and
    a free port, asking the proxy's inner port (server_port), so its requests go through
    the proxy like any client's. readonly: no writes over HTTP (write_access is not "all";
    owhttpd cannot tell the computers behind it apart)."""

    name = "owhttpd"

    def __init__(
        self,
        server_port: Callable[[], int],
        on_exit: Callable[[int | None, float], None],
        readonly: bool,
        binary: str = "",
    ) -> None:
        super().__init__(0, on_exit, binary or OWHTTPD)
        self.server_port = server_port
        self.readonly = readonly

    def command(self) -> list[str]:
        return [
            self.binary, "--foreground", "--error_print=2", "--error_level=1",
            "-s", f"127.0.0.1:{self.server_port()}", "-p", f"127.0.0.1:{self.port}",
            *(["--readonly"] if self.readonly else []),
        ]  # fmt: skip

    def state(self) -> dict[str, Any]:
        return {**super().state(), "readonly": self.readonly}


class OneWireProxy:
    def __init__(
        self,
        c: Connection,
        listen: str,
        on_event: EventSink,
        on_trace: TraceSink,
    ) -> None:
        self.c = c
        self.listen = listen
        self.key = restart_key(c, listen)
        self.on_event = on_event
        self.on_trace = on_trace
        self.stats = Stats()
        self.clients: dict[str, _Host] = {}
        self.only: str | None = None
        self.refuse: Callable[[str, str], bool] = lambda _host, _name: False
        self.listening = False
        self.listen_error = ""
        self.reachable: bool | None = None
        self.reachable_since = time.time()
        self.devices: list[str] = []
        self.devices_at: float | None = None
        self.bus = onewire_bus.Bus(c.id)  # known, missing and new devices, values, counters
        self.info: dict[str, str] = {}  # INFO_PATHS: the adapter's name, address, version
        self._info_at = -INFO_SECONDS
        self.probe_ms: float | None = None
        self.port = c.port  # the port listened on (tests: the one the system picked for 0)
        self._answers: deque[float] = deque(maxlen=ANSWERS_KEPT)  # ms
        self._last_answer_ms: float | None = None
        self._server: asyncio.Server | None = None
        self._open = 0  # client connections now
        self.writes: deque[dict[str, Any]] = deque(maxlen=WRITES_KEPT)
        self._own: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None  # ask()
        self._own_lock = asyncio.Lock()
        # link "link": the TCP connection to the master's serial bridge, for owserver
        self.bridge = (
            LinkBridge(
                c.host,
                c.host_port,
                self._bridge_up,
                WAKE_DS2480B if c.link_protocol == "ds2480b" else WAKE,
            )
            if c.link == "link"
            else None
        )
        self._bridge_restart: asyncio.Task[None] | None = None
        bridge = self.bridge
        # link "usb" and "link": the own owserver, the adapters found, the watchdog's counts
        self.owserver = (
            OwServer(
                free_port(),
                self._owserver_ended,
                cache_s=c.owserver_cache_s,
                adapter=lambda: adapter_args(c, bridge.path if bridge else ""),
                before_start=bridge.ready if bridge else None,
            )
            if c.onewire_own
            else None
        )
        self.adapters: list[UsbDevice] = []
        # http_port: owhttpd behind the app's own HTTP port, asking the inner port
        self.owhttpd = (
            OwHttpd(
                lambda: self._inner_port,
                self._owhttpd_ended,
                readonly=c.write_access != "all",
            )
            if c.http_port
            else None
        )
        self.http_listening = False
        self.http_listen_error = ""
        self._http: asyncio.Server | None = None  # the HTTP port for the programs
        self._inner: asyncio.Server | None = None  # owhttpd's owserver, 127.0.0.1 only
        self._inner_port = 0
        self._http_host = _Host(HTTP_CLIENT, "127.0.0.1", time.time(), time.time(), 0.0, True)
        self.find_adapters: Callable[[], list[UsbDevice]] = lambda: usb_devices(*ADAPTER)
        self.reset_adapter: Callable[[str], None] = lambda node: reset_node(Path(node))
        self.watchdog = Watchdog()
        self._reset_at = -RESET_PAUSE  # loop time of the last automatic USB reset

    # running

    async def run(self) -> None:
        failed = False
        tasks: list[asyncio.Task[None]] = []
        try:
            while self._server is None:
                try:
                    await self._start_server()
                except OSError as err:
                    self.listen_error = str(err)
                    if not failed:
                        failed = True
                        self.on_event("error", "listen_failed", port=self.c.port, error=str(err))
                    await asyncio.sleep(LISTEN_RETRY)
            tasks = [
                asyncio.create_task(self._probe_loop()),
                asyncio.create_task(self._sweep_loop()),
                asyncio.create_task(self._statistics_loop()),
            ]
            if self.bridge is not None:
                try:
                    self.bridge.open()  # before owserver, which opens its pseudo terminal
                except OSError as err:  # owserver says it too: no --link device
                    self.bridge.error = f"no pseudo terminal: {err}"
                else:
                    tasks.append(asyncio.create_task(self.bridge.run()))
            if self.owserver is not None:
                tasks.append(asyncio.create_task(self.owserver.run()))
            if self.owhttpd is not None:
                tasks.append(asyncio.create_task(self._http_run()))
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self._bridge_restart is not None:
                self._bridge_restart.cancel()
                await asyncio.gather(self._bridge_restart, return_exceptions=True)
            if self.bridge is not None:
                self.bridge.close()
            await self._shutdown()

    async def _start_server(self) -> None:
        host = self.c.bind or ("127.0.0.1" if self.listen == "local" else None)
        self._server = await asyncio.start_server(
            self._client, host, self.c.port, reuse_address=True
        )
        sockets = sorted(self._server.sockets, key=lambda s: s.family != socket.AF_INET)
        self.port = int(sockets[0].getsockname()[1])
        self.listening, self.listen_error = True, ""

    async def _shutdown(self) -> None:
        self.listening = self.http_listening = False
        self._drop_own()
        servers = [s for s in (self._server, self._http, self._inner) if s is not None]
        for server in servers:
            server.close()
        for client in [*self.clients.values(), self._http_host]:
            for writer in list(client.writers):
                writer.transport.abort()
        for server in servers:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(server.wait_closed(), CLOSE_TIMEOUT)

    # the owserver

    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if self.owserver is not None:
            host, port = "127.0.0.1", self.owserver.port
        else:
            host, port = self.c.host, self.c.host_port
        try:
            return await asyncio.wait_for(asyncio.open_connection(host, port), CONNECT_TIMEOUT)
        except TimeoutError:
            raise ConnectionError("no answer") from None
        except ConnectionRefusedError:
            if self.owserver is None:
                raise
            # not "Connect call failed ('127.0.0.1', 50063)": the port is the app's own,
            # what helps is why its owserver is not there
            raise ConnectionError(self._own_missing()) from None

    def _bridge_up(self) -> None:
        """The serial bridge is back: owserver looks for the LINK master again, woken."""
        if self.owserver is not None and self.owserver.running:
            self._bridge_restart = asyncio.get_running_loop().create_task(self.owserver.restart())

    def _own_missing(self) -> str:
        """Why the own owserver does not take connections, in a line."""
        assert self.owserver is not None
        if self.owserver.waiting:
            return "the own owserver waits for the serial bridge"
        if self.owserver.running:
            return "the own owserver is not listening yet"
        reason = self.owserver.start_error or (self.owserver.log[-1] if self.owserver.log else "")
        missing = "the own owserver is not running"
        return f"{missing}: {reason}" if reason else missing

    def _emit(self, events: list[onewire_bus.Event]) -> None:
        for level, kind, values in events:
            self.on_event(level, kind, **values)

    async def ask(self, kind: int, path: str, size: int = 0) -> tuple[int, bytes]:
        """One request of the app itself: (return value, payload). They share one kept
        connection (the owserver's persistence), not one each: the statistics alone are a
        dozen a minute. One the owserver has closed meanwhile is tried once more anew."""
        async with self._own_lock:
            for again in (False, True):
                fresh = self._own is None
                try:
                    async with asyncio.timeout(PROBE_TIMEOUT):
                        if self._own is None:
                            self._own = await self._connect()
                        reader, writer = self._own
                        writer.write(request(kind, path, PERSISTENCE, size))
                        await writer.drain()
                        while True:
                            data, ret, payload = await read_answer(reader)
                            if payload != PING:
                                break
                except (OSError, asyncio.IncompleteReadError, ProtocolError):
                    self._drop_own()
                    if fresh or again:
                        raise
                    continue  # the kept one was gone (owserver restarted): once anew
                except TimeoutError:
                    self._drop_own()
                    raise
                if not HEADER.unpack(data[: HEADER.size])[3] & PERSISTENCE:
                    self._drop_own()  # this owserver does not keep it
                return ret, data[HEADER.size :]
        raise AssertionError("not reached")

    def _drop_own(self) -> None:
        if self._own is not None:
            self._own[1].close()
            self._own = None

    async def read_info(self) -> None:
        """Name, address and version of the owserver's first adapter, and its own version;
        what it does not have stays out."""
        info: dict[str, str] = {}
        for key, paths in INFO_PATHS.items():
            for path in paths:
                try:
                    ret, payload = await self.ask(MSG_READ, path, 512)
                except (OSError, TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                    return
                text = payload.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
                if ret >= 0 and text and text.isprintable():
                    info[key] = text[:128]
                    break
        self.info = info

    async def read_statistics(self) -> None:
        """The owserver's error counters (CRC, bus); left out when it has none."""
        values: dict[str, int] = {}
        for name in onewire_bus.STATISTICS:
            try:
                ret, payload = await self.ask(MSG_READ, f"/statistics/errors/{name}", 32)
            except (OSError, TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                return
            if ret < 0:
                continue
            text = payload.split(b"\0", 1)[0].strip()
            if text.isdigit():
                values[name] = int(text)
        if values:
            self.bus.counted(values)

    async def _statistics_loop(self) -> None:
        if self.owserver is not None:
            await self._owserver_ready()
        while True:
            if not self.reachable:  # the first device list may not be there yet
                await asyncio.sleep(5)
                continue
            await self.read_statistics()
            await asyncio.sleep(STATISTICS_SECONDS)

    def forget(self, device_id: str) -> bool:
        return self.bus.forget(device_id)

    async def _owserver_ready(self) -> None:
        """Wait until the own owserver takes connections, up to FIRST_PROBE: no "not
        reachable" while it starts."""
        deadline = asyncio.get_running_loop().time() + FIRST_PROBE
        while asyncio.get_running_loop().time() < deadline:
            try:
                _reader, writer = await self._connect()
            except OSError:
                await asyncio.sleep(0.2)
                continue
            writer.close()
            return

    async def _probe_loop(self) -> None:
        if self.owserver is not None:
            await self._owserver_ready()
        while True:
            await self.probe()
            await self.look_after()
            await asyncio.sleep(PROBE_SECONDS)

    async def scan(self) -> dict[str, Any]:
        """Search the bus now (uncached), not the owserver's cached list: for wiring."""
        if not await self.probe(uncached=True):
            raise ValueError(self.stats.last_error or "the owserver does not answer")
        return {"devices": list(self.devices), "ms": self.probe_ms}

    async def probe(self, uncached: bool = False) -> bool:
        """Read the device list: is the owserver there, and what is on the bus."""
        loop = asyncio.get_running_loop()
        started = loop.time()
        writer = None
        try:
            async with asyncio.timeout(SCAN_TIMEOUT if uncached else PROBE_TIMEOUT):
                reader, writer = await self._connect()
                writer.write(request(MSG_DIRALL, "/uncached/" if uncached else "/"))
                await writer.drain()
                while True:
                    _data, ret, payload = await read_answer(reader)
                    if payload != PING:
                        break
                body = _data[HEADER.size :]
        except (OSError, TimeoutError, asyncio.IncompleteReadError, ProtocolError) as err:
            self._down(_text(err))
            return False
        finally:
            if writer is not None:
                writer.close()
        if ret < 0:
            self._down(f"device list: {error_name(ret)}")
            return False
        self.probe_ms = round((loop.time() - started) * 1000, 1)
        self.devices, self.devices_at = parse_devices(body), time.time()
        self._up()
        self._emit(self.bus.listed(self.devices, count=not uncached))
        untyped = self.bus.needs_type()
        for device_id in untyped:  # the exact chip, once per device
            try:
                answered, chip = await self.ask(MSG_READ, f"/{device_id}/type", 32)
            except (OSError, TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                break  # next time
            self.bus.typed(device_id, answered, chip)
        if untyped:
            self.bus.save()  # the chips, once for all of them
        for device_id in self.bus.needs_power():  # once per sensor and run, as it is listed
            try:
                answered, supply = await self.ask(MSG_READ, f"/{device_id}/power", 8)
            except (OSError, TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                break  # next time
            self.bus.powered(device_id, answered, supply)
        if loop.time() - self._info_at >= INFO_SECONDS:
            self._info_at = loop.time()
            await self.read_info()
        return True

    # the own owserver (link "usb" and "link")

    def _owserver_ended(self, code: int | None, delay: float) -> None:
        assert self.owserver is not None
        error = self.owserver.start_error or (self.owserver.log[-1] if self.owserver.log else "")
        self.on_event("warning", "onewire_owserver_ended", code=code, delay=delay, error=error)

    async def look_after(self) -> None:
        """The watchdog, after each look at the device list: owserver again, then a USB
        reset (only for a USB adapter), when the bus keeps not answering."""
        if self.owserver is None:
            return
        if self.c.onewire_usb:
            self.adapters = await asyncio.to_thread(self.find_adapters)
        w = self.watchdog
        if self.reachable is not False:
            w.misses = w.restarts = 0
            return
        w.misses += 1
        if w.misses < WATCHDOG_MISSES:
            return
        w.misses = 0
        loop = asyncio.get_running_loop()
        if (
            w.restarts >= RESET_AFTER
            and self.c.onewire_usb
            and self.adapters
            and loop.time() - self._reset_at >= RESET_PAUSE
        ):
            self._reset_at = loop.time()
            w.restarts = 0
            with contextlib.suppress(OSError, ValueError):  # said by usb_reset's event
                await self.usb_reset(reason="watchdog")
            return
        w.restarts += 1
        if self.owserver.running:  # one that ended is started again by OwServer anyway
            self.on_event("warning", "onewire_restarted", reason="no answer")
            await self.owserver.restart()

    async def usb_reset(self, reason: str = "manual") -> str:
        """End owserver, reset the adapter, let owserver open it again; the adapter's place.
        Raises ValueError without an adapter, OSError when the reset fails."""
        if self.owserver is None or not self.c.onewire_usb:
            raise ValueError("the bus is not on a USB adapter of this host")
        self.adapters = await asyncio.to_thread(self.find_adapters)
        if not self.adapters:
            raise ValueError("no 1-Wire USB adapter found")
        adapter = self.adapters[0]
        owserver = self.owserver
        try:
            # owserver lets the adapter go; reset; owserver opens it again (run() starts it)
            await owserver.restart_with(lambda: self.reset_adapter(adapter.node))
        except OSError as err:
            self.on_event("error", "onewire_usb_reset_failed", place=adapter.place, error=str(err))
            raise
        self.watchdog.resets += 1
        self.watchdog.last_reset = time.time()
        self.on_event("warning", "onewire_usb_reset", place=adapter.place, reason=reason)
        return adapter.place

    def _up(self) -> None:
        if self.reachable is not True:
            if self.reachable is False:
                self.on_event("info", "onewire_back", target=self.c.upstream)
            self.reachable, self.reachable_since = True, time.time()

    def _down(self, error: str) -> None:
        if self.bridge is not None and not self.bridge.connected and self.bridge.error:
            error = f"serial bridge {self.c.upstream}: {self.bridge.error}"
        self.stats.last_error, self.stats.last_error_at = error, time.time()
        if self.reachable is not False:
            self.reachable, self.reachable_since = False, time.time()
            self.on_event("warning", "onewire_down", target=self.c.upstream, error=error)

    # clients

    async def _sweep_loop(self) -> None:
        while True:
            await asyncio.sleep(SWEEP)
            self.sweep()

    def sweep(self) -> None:
        """Hosts without a request for IDLE_AFTER and no open connection are gone."""
        now = asyncio.get_running_loop().time()
        for key, client in list(self.clients.items()):
            if not client.writers and now - client.active >= IDLE_AFTER:
                del self.clients[key]
                self.on_event(
                    "info",
                    "client_disconnected",
                    address=client.address,
                    bytes_to_client=client.bytes_out,
                    bytes_from_client=client.bytes_in,
                )

    def _allowed(self, writer: asyncio.StreamWriter) -> tuple[str, bool] | None:
        """(host, on this host) of a new connection, or None when it is turned away."""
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
        return host, from_this_host(peer, sock)

    def _client_for(self, host: str, local: bool) -> _Host | None:
        """The client of a host that sent its first request; None: one too many."""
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
        now = time.time()
        client = _Host(host, host, now, now, asyncio.get_running_loop().time(), local)
        self.clients[host] = client
        self.on_event("info", "client_connected", address=host)
        return client

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        allowed = self._allowed(writer)
        if allowed is None:
            writer.close()
            return
        keepalive(writer.get_extra_info("socket"))
        self._open += 1
        try:
            seen = bytearray()
            try:
                limit = min(self.c.timeout, FIRST_REQUEST) if self.c.timeout else FIRST_REQUEST
                first = await asyncio.wait_for(read_request(reader, seen), limit)
            except (asyncio.IncompleteReadError, TimeoutError, OSError, ProtocolError) as err:
                # connected and said nothing (a port check): no client, nothing to say; bytes
                # that are no owserver request are said, the program speaks something else
                if seen:
                    self._bad_request(allowed[0], seen, err)
                return
            client = self._client_for(*allowed)
            if client is None:
                return
            await self._serve(client, reader, writer, first)
        finally:
            writer.close()
            self._open -= 1

    async def _serve(
        self,
        client: _Host,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        first: tuple[bytes, int, int, str],
    ) -> None:
        """A client's connection after its first request: to the owserver and back."""
        upstream: asyncio.StreamWriter | None = None
        pumps: list[asyncio.Task[None]] = []
        client.writers.add(writer)
        try:
            try:
                up_reader, upstream = await self._connect()
            except OSError as err:  # ConnectionError too
                self._down(_text(err))
                return
            waiting: deque[Waiting] = deque()  # (loop time, type, path, a write's entry)
            pumps = [
                asyncio.create_task(
                    self._requests(client, reader, writer, upstream, waiting, first)
                ),
                asyncio.create_task(self._answers_to(client, up_reader, writer, waiting)),
            ]
            await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            if upstream is not None:
                upstream.close()
            client.writers.discard(writer)
            client.active = asyncio.get_running_loop().time()

    # owhttpd (http_port): programs that read the bus over HTTP

    async def _http_run(self) -> None:
        """The inner port for owhttpd, owhttpd itself and the HTTP port for the programs."""
        assert self.owhttpd is not None
        self._inner = await asyncio.start_server(self._inner_client, "127.0.0.1", 0)
        self._inner_port = int(self._inner.sockets[0].getsockname()[1])
        owhttpd = asyncio.create_task(self.owhttpd.run())
        failed = False
        try:
            while self._http is None:
                host = self.c.bind or ("127.0.0.1" if self.listen == "local" else None)
                try:
                    self._http = await asyncio.start_server(
                        self._http_client, host, self.c.http_port, reuse_address=True
                    )
                except OSError as err:
                    self.http_listen_error = str(err)
                    if not failed:
                        failed = True
                        self.on_event(
                            "error", "listen_failed", port=self.c.http_port, error=str(err)
                        )
                    await asyncio.sleep(LISTEN_RETRY)
            self.http_listening, self.http_listen_error = True, ""
            await owhttpd
        finally:
            owhttpd.cancel()
            await asyncio.gather(owhttpd, return_exceptions=True)

    def _owhttpd_ended(self, code: int | None, delay: float) -> None:
        assert self.owhttpd is not None
        error = self.owhttpd.start_error or (self.owhttpd.log[-1] if self.owhttpd.log else "")
        self.on_event("warning", "onewire_owhttpd_ended", code=code, delay=delay, error=error)

    async def _inner_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """owhttpd's owserver connection: one client "HTTP" that is never listed itself (the
        computers behind it are, on the HTTP port)."""
        try:
            try:
                first = await asyncio.wait_for(read_request(reader), FIRST_REQUEST)
            except (asyncio.IncompleteReadError, TimeoutError, OSError, ProtocolError):
                return
            await self._serve(self._http_host, reader, writer, first)
        finally:
            writer.close()

    async def _http_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """A program on the HTTP port: the same rules as on the owserver port, then the bytes
        to owhttpd and back unchanged."""
        allowed = self._allowed(writer)
        if allowed is None:
            writer.close()
            return
        self._open += 1
        client: _Host | None = None
        upstream: asyncio.StreamWriter | None = None
        pumps: list[asyncio.Task[None]] = []
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), FIRST_REQUEST)
            except (TimeoutError, OSError, ValueError):
                return
            if not line:
                return  # a port check
            client = self._client_for(*allowed)
            if client is None:
                return
            assert self.owhttpd is not None
            try:
                up_reader, up_writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", self.owhttpd.port), CONNECT_TIMEOUT
                )
            except (OSError, TimeoutError):
                writer.write(HTTP_UNAVAILABLE)
                await writer.drain()
                return
            upstream = up_writer
            client.writers.add(writer)
            path = http_path(line)
            loop = asyncio.get_running_loop()
            client.requests += 1
            client.last, client.active, client.last_path = time.time(), loop.time(), path
            self._trace("tx", line, f"http {path} · {client.address}")
            pumps = [
                asyncio.create_task(self._pipe(reader, up_writer, client, line, inbound=True)),
                asyncio.create_task(self._pipe(up_reader, writer, client, b"", inbound=False)),
            ]
            await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            if upstream is not None:
                upstream.close()
            writer.close()
            if client is not None:
                client.writers.discard(writer)
                client.active = asyncio.get_running_loop().time()
            self._open -= 1

    @staticmethod
    async def _pipe(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        client: _Host,
        first: bytes,
        inbound: bool,
    ) -> None:
        with contextlib.suppress(OSError):
            data = first
            while True:
                if data:
                    writer.write(data)
                    if inbound:
                        client.bytes_in += len(data)
                    else:
                        client.bytes_out += len(data)
                    await writer.drain()
                data = await reader.read(65536)
                if not data:
                    if inbound and writer.can_write_eof():
                        # the program sent all it will: owhttpd still answers, the other
                        # direction ends the connection
                        writer.write_eof()
                        await asyncio.get_running_loop().create_future()
                    return

    async def _requests(
        self,
        client: _Host,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        upstream: asyncio.StreamWriter,
        waiting: deque[Waiting],
        message: tuple[bytes, int, int, str],
    ) -> None:
        loop = asyncio.get_running_loop()
        with contextlib.suppress(asyncio.IncompleteReadError, OSError, ProtocolError, TimeoutError):
            while True:
                data, kind, _flags, path = message
                name = MSG.get(kind, f"type {kind}")
                client.requests += 1
                client.bytes_in += len(data)
                client.last, client.active, client.last_path = time.time(), loop.time(), path
                bucket = "dir" if name in DIRS else name if name in ("read", "write") else "other"
                self.stats.requests[bucket] += 1
                self._trace("tx", data, f"{name} {path} · {client.address}")
                entry = None
                if kind == MSG_WRITE:  # who switched what, also when it was refused
                    entry = {"at": time.time(), "client": client.address, "path": path,
                             "value": written(data), "result": "…"}  # fmt: skip
                    self.writes.append(entry)
                if entry is not None and not may_write(self.c, client.host, client.local):
                    entry["result"] = "EACCES"
                    client.blocked += 1
                    self.stats.blocked += 1
                    self.on_event(
                        "warning", "onewire_write_blocked", address=client.address, path=path
                    )
                    refusal = answer(-errno.EACCES)
                    writer.write(refusal)  # no persistence: the client connects again
                    client.bytes_out += len(refusal)
                    self._trace("rx", refusal, f"EACCES {path} · {client.address}")
                    await writer.drain()
                    return
                upstream.write(data)
                self.stats.bytes_to_device += len(data)
                waiting.append((loop.time(), name, path, entry))
                await upstream.drain()
                message = await asyncio.wait_for(read_request(reader), self.c.timeout or None)

    async def _answers_to(
        self,
        client: _Host,
        up_reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        waiting: deque[Waiting],
    ) -> None:
        loop = asyncio.get_running_loop()
        with contextlib.suppress(asyncio.IncompleteReadError, OSError, ProtocolError):
            while True:
                data, ret, payload = await read_answer(up_reader)
                writer.write(data)
                client.bytes_out += len(data)
                self.stats.bytes_from_device += len(data)
                if payload == PING:
                    await writer.drain()
                    continue
                self._up()
                sent, name, path, entry = waiting[0] if waiting else (loop.time(), "?", "", None)
                if ret < 0:
                    client.errors += 1
                    self.stats.errors += 1
                    self.stats.last_error = f"{error_name(ret)} {path}"
                    self.stats.last_error_at = time.time()
                # a directory comes as one message per entry and an empty one at the end
                if waiting and (name != "dir" or payload == 0 or ret < 0):
                    waiting.popleft()
                    if entry is not None:
                        entry["result"] = "ok" if ret >= 0 else error_name(ret)
                    ms = round((loop.time() - sent) * 1000, 1)
                    self._answers.append(ms)
                    self._last_answer_ms = ms
                if name in ("read", "get"):
                    error = error_name(ret) if ret < 0 else ""
                    self._emit(self.bus.answered(path, ret, data[HEADER.size :], error))
                self._trace("rx", data, f"{_said(name, path, ret, data)} · {client.address}")
                await writer.drain()

    def _bad_request(self, host: str, seen: bytearray, err: BaseException) -> None:
        """A connection whose first bytes are no complete owserver request."""
        if isinstance(err, ProtocolError):
            reason = "not an owserver request"
        elif isinstance(err, TimeoutError):
            reason = "the rest of the request did not come"
        else:
            reason = "closed before the request was complete"
        self.stats.bad_requests += 1
        self._trace("tx", bytes(seen), f"incomplete request · {host}")
        self.on_event(
            "warning",
            "onewire_bad_request",
            address=host,
            reason=reason,
            bytes=len(seen),
            data=bytes(seen[:BAD_SHOWN]).hex(" "),
        )

    def _trace(self, direction: str, data: bytes, info: str) -> None:
        self.on_trace(Chunk(time.time(), direction, data, info=info))

    def disconnect_clients(self, keep: str | None = None) -> int:
        """Close the open connections (the programs connect again)."""
        count = 0
        for client in self.clients.values():
            if client.host == keep:
                continue
            for writer in list(client.writers):
                writer.close()
                count += 1
        return count

    def disconnect_host(self, host: str) -> int:
        client = self.clients.get(host)
        if client is None:
            return 0
        writers = list(client.writers)
        for writer in writers:
            writer.close()
        return len(writers)

    def acknowledge(self, what: str) -> None:
        """Seen in the app: the trouble counters from 0 again, or the last error hidden
        until the next one."""
        s = self.stats
        if what == "counters":
            s.seen.update({k: getattr(s, k) for k in PROBLEMS}, counters_at=time.time())
        elif what == "last_error":
            s.seen["last_error_at"] = s.last_error_at
        else:
            raise ValueError("counters or last_error")

    def state(self) -> dict[str, Any]:
        s = self.stats
        answers = list(self._answers)
        return {
            "source": self.c.link,
            "owserver": self.owserver.state() if self.owserver is not None else None,
            "adapters": [
                {"place": a.place, "product": a.product, "driver": a.driver} for a in self.adapters
            ],
            "watchdog": asdict(self.watchdog) if self.owserver is not None else None,
            "bridge": self.bridge.state() if self.bridge is not None else None,
            "listening": self.listening,
            "listen_error": self.listen_error,
            "http": (
                {
                    "port": self.c.http_port,
                    "listening": self.http_listening,
                    "listen_error": self.http_listen_error,
                    "owhttpd": self.owhttpd.state(),
                    "requests": self._http_host.requests,
                }
                if self.owhttpd is not None
                else None
            ),
            "reachable": self.reachable,
            "reachable_since": self.reachable_since,
            "target": self.c.upstream,
            "last_error": s.last_error,
            "last_error_at": s.last_error_at or None,
            "seen": dict(s.seen),
            # also the known ones that are missing now, first
            "devices": [
                {**row, "type": row["chip"] or FAMILIES.get(row["family"], "")}
                for row in self.bus.rows()
            ],
            "present": len(self.devices),
            "missing": self.bus.missing(),
            "statistics": self.bus.statistics_state(),
            "info": dict(self.info),
            "writes": [dict(w) for w in reversed(self.writes)],  # the newest first
            "devices_at": self.devices_at,
            "probe_ms": self.probe_ms,
            "requests": dict(s.requests),
            "errors": s.errors,
            "blocked": s.blocked,
            "refused": s.refused,
            "bad_requests": s.bad_requests,
            "answer_ms": {
                "last": self._last_answer_ms,
                "avg": round(sum(answers) / len(answers), 1) if answers else None,
            },
            "connections": self._open,
        }


# what the app shows of a 1-Wire connection (kinds.py)


def loaded(c: Connection) -> dict[str, Any]:
    """The values of the "onewire_loaded" event at start."""
    return {"target": c.upstream, "port": c.port, "max_clients": c.max_clients}


def client_row(client: _Host) -> dict[str, Any]:
    return {
        "address": client.address,
        "since": client.since,
        "bytes_to_client": client.bytes_out,
        "bytes_from_client": client.bytes_in,
        "requests": client.requests,
        "errors": client.errors,
        "blocked": client.blocked,
        "last_request": client.last,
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
        f"{prefix}/sensor/{key}/onewire_devices/config": entity(
            "onewire_devices",
            value_template="{{ value_json.onewire_devices }}",
            state_class="measurement",
            icon="mdi:thermometer-lines",
        ),
        f"{prefix}/sensor/{key}/onewire_missing/config": entity(
            "onewire_missing",
            value_template="{{ value_json.onewire_missing }}",
            state_class="measurement",
            icon="mdi:thermometer-off",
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
    return {
        "reachable": state["reachable"] is True,
        "onewire_devices": state["present"],
        "onewire_missing": len(state["missing"]),
        "requests": sum(state["requests"].values()),
    }


def written(data: bytes) -> str:
    """The value a write request carries after its path, as text when it is one."""
    payload = HEADER.unpack(data[: HEADER.size])[1]
    value = data[HEADER.size : HEADER.size + payload].partition(b"\0")[2]
    text = value.decode("ascii", "replace")
    return text[:40] if value.isascii() and text.isprintable() else value[:20].hex(" ")


def _said(name: str, path: str, ret: int, data: bytes) -> str:
    """An answer for the trace: the error, or for a read the value ("21.5")."""
    if ret < 0:
        return f"{error_name(ret)} {path}"
    value = data[HEADER.size :].split(b"\0", 1)[0]
    if name in ("read", "get") and 0 < len(value) <= 40 and value.isascii():
        text = value.decode().strip()
        if text.isprintable():
            return f"{name} {path} = {text}"
    return f"{name} {path}"


async def _nothing() -> None:
    return None


def _text(err: BaseException) -> str:
    if isinstance(err, TimeoutError):
        return "no answer"
    if isinstance(err, asyncio.IncompleteReadError):
        return "connection closed"
    return str(err) or type(err).__name__
