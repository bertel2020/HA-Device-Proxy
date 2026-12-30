"""Modbus proxy: one Modbus device shared by several Modbus TCP clients.

Many Modbus devices take only one connection at a time (inverters, heat pumps, energy
meters), and a serial RS485 bus (Modbus RTU) can only be opened by one program. Each Modbus
connection of the app listens on a TCP port of its own and speaks Modbus TCP to its clients.
Their requests go to the device one after another over one connection; each answer goes back
to the client that asked.

Towards the device:
- "tcp": Modbus TCP, like modbus-proxy. The app numbers the requests itself, so a late
  answer to a request that timed out is never handed to the next one.
- "rtu": Modbus RTU on a serial device (RS485 adapter), like mbusd.
- "rtu_tcp": Modbus RTU over TCP, e.g. an RS485-to-Ethernet converter in transparent mode.

A request the device does not answer gets Modbus exception 0x0B (gateway target device
failed to respond), one that cannot be sent because the device is not reachable 0x0A
(gateway path unavailable), as a Modbus gateway answers; the client stays connected.
Unit 0 on RTU is a broadcast: it is sent, nobody answers.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import os
import socket
import struct
import termios
import time
from bisect import bisect_left
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

from .clients import host_of, plain_host
from .detect import configure
from .modbus_entities import RegisterEntity, parse_entities, registers_of
from .modbus_entities import decode as decode_entity
from .model import (
    Connection,
    client_allowed,
    from_this_host,
    parse_ranges,
    parse_routes,
    parse_unit_map,
    parse_write_rules,
    peer_allowed,
)
from .trace import Chunk

_LOGGER = logging.getLogger(__name__)

EXC_FUNCTION = 0x01  # illegal function: the answer to a write that is not allowed
EXC_ADDRESS = 0x02  # illegal data address: a write outside the allowed registers
EXC_VALUE = 0x03  # illegal data value: e.g. more registers than one answer can carry
EXC_PATH = 0x0A  # gateway path unavailable
EXC_TARGET = 0x0B  # gateway target device failed to respond
LISTEN_RETRY = 10  # seconds between attempts to open the port
LINK_RETRY = 30  # seconds between attempts to reach a device that is not reachable
FAIL_FAST = (
    10  # s a device that could not be connected is not tried again; clients get 0x0A at once
)
SERIAL_RETRY = 5  # seconds between attempts to open a missing serial device
DOWN_AFTER = 3  # requests in a row without an answer: the device counts as not reachable
QUIET_GAP = 0.05  # s of silence that ends an RTU answer of unknown length
SETTLE_MAX = 0.5  # s an RTU line gets after a timeout or a broken answer, for late bytes
BROADCAST_WAIT = 0.1  # s the bus gets after a broadcast
# functions that only read; anything else (also a vendor's own, like 0x41) counts as a write.
# 8 (diagnostics) is one only with sub-function 0 (an echo), 43 only as 14 (read device id)
# the reads that pass without write access, with the exact length of their request: on RTU
# more bytes would go to the device as they are, e.g. a write frame behind a read
READ_LENGTHS = {1: 5, 2: 5, 3: 5, 4: 5, 7: 1, 11: 1, 12: 1, 17: 1, 24: 3}
READ_FUNCTIONS = {1, 2, 3, 4}  # answered from the cache when it is on
WRITES_KEPT = 200  # the clients' last writes, for the log
WRITES_SHOWN = 30
EXCEPTIONS_KEPT = 30  # the different exception answers (unit, function, code, registers)
FRESH = 10.0  # s: the first request within this after connecting counts as right after it
NO_ANSWER = "no answer"  # last_error of a timeout
KNOWN_KEPT = 1000  # requests remembered as answered
FAULTS_KEPT = 30  # the last requests with an attempt that failed
CACHE_SIZE = 2000  # answers kept at most
SHARED_WINDOW = 1.0  # seconds: the same read by another client this soon, a cache would answer
BUFFER_MAX = 1 << 16  # bytes from the device kept unread at most
CLOSE_TIMEOUT = 2.0  # s to wait for a closed connection to the device
KEEPALIVE = (("TCP_KEEPIDLE", 60), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 3))
# Linux sends no keepalive probes while sent data waits for its ACK (a client that is sent
# telegrams, an own request to a gateway): then this limits it, not the ~15 min retransmits
USER_TIMEOUT_MS = 90_000
BODY_TIMEOUT = 10.0  # s for the rest of a request once its header came


def keepalive(sock: socket.socket | None) -> None:
    """Notice a peer that went away without a word (power off, Wi-Fi gone) after about 90 s,
    whether the line was silent or data was waiting for the peer."""
    if sock is None:
        return
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for name, value in KEEPALIVE:
        if hasattr(socket, name):  # Linux; macOS names the first one differently
            sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    if hasattr(socket, "TCP_USER_TIMEOUT"):  # Linux
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, USER_TIMEOUT_MS)


FUNCTIONS = {
    1: "read coils",
    2: "read discrete inputs",
    3: "read holding registers",
    4: "read input registers",
    5: "write coil",
    6: "write register",
    7: "read exception status",
    8: "diagnostics",
    11: "get comm event counter",
    15: "write coils",
    16: "write registers",
    17: "report server id",
    22: "mask write register",
    23: "read/write registers",
    43: "device identification",
}
EXCEPTIONS = {
    1: "illegal function",
    2: "illegal data address",
    3: "illegal data value",
    4: "server device failure",
    5: "acknowledge",
    6: "server device busy",
    8: "memory parity error",
    10: "gateway path unavailable",
    11: "gateway target failed to respond",
}


class FrameError(Exception):
    """The device sent something that is not the answer to the request."""


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def rtu_frame(unit: int, pdu: bytes) -> bytes:
    body = bytes([unit]) + pdu
    return body + crc16(body).to_bytes(2, "little")


def rtu_length(head: bytes) -> int | None:
    """The length of an RTU answer from its first three bytes; None when they do not tell."""
    function = head[1]
    if function & 0x80:
        return 5
    if function in (1, 2, 3, 4, 12, 17, 20, 21, 23):
        return 3 + head[2] + 2  # byte count
    if function in (5, 6, 11, 15, 16):
        return 8
    if function == 22:
        return 10
    if function == 7:
        return 5
    return None


def describe(unit: int, pdu: bytes, *, request: bool) -> str:
    """One line on a request or answer for the trace."""
    if not pdu:
        return f"unit {unit}"
    function = pdu[0]
    if function & 0x80:
        code = pdu[1] if len(pdu) > 1 else 0
        name = EXCEPTIONS.get(code, "")
        return f"unit {unit} · FC{function & 0x7F:02d} exception {code:02X} {name}".rstrip()
    text = f"unit {unit} · FC{function:02d} {FUNCTIONS.get(function, '')}".rstrip()
    if request and function in (1, 2, 3, 4, 15, 16) and len(pdu) >= 5:
        address, count = struct.unpack(">HH", pdu[1:5])
        text += f" · @{address} ×{count}"
    elif request and function in (5, 6) and len(pdu) >= 5:
        address, value = struct.unpack(">HH", pdu[1:5])
        text += f" · @{address} = {value}"
    elif not request and function in (1, 2, 3, 4, 23) and len(pdu) >= 2:
        text += f" · {pdu[1]} bytes"
    return text


def answers(pdu: bytes, answer: bytes) -> bool:
    """Can this be the answer to the request? RTU has no transaction ids: a late answer to
    an earlier request must not pass for this one's."""
    function = pdu[0]
    if answer[0] & 0x80 or len(pdu) < 5 or len(answer) < 2:
        return True  # an exception, or nothing to compare
    if function in (1, 2):
        return answer[1] == (int.from_bytes(pdu[3:5], "big") + 7) // 8
    if function in (3, 4):
        return answer[1] == int.from_bytes(pdu[3:5], "big") * 2
    if function in (5, 6, 15, 16):
        return answer[1:5] == pdu[1:5]  # the echo of address and value or count
    return True


def write_span(pdu: bytes) -> tuple[int, int] | None:
    """The first address and the count a write changes; None when it cannot be told (e.g. a
    vendor's own function)."""
    function = pdu[0] if pdu else 0
    if function in (5, 6, 22) and len(pdu) >= 3:
        return int.from_bytes(pdu[1:3], "big"), 1
    if function in (15, 16) and len(pdu) >= 5:
        return int.from_bytes(pdu[1:3], "big"), int.from_bytes(pdu[3:5], "big")
    if function == 23 and len(pdu) >= 9:
        return int.from_bytes(pdu[5:7], "big"), int.from_bytes(pdu[7:9], "big")
    return None


def write_shape_ok(pdu: bytes) -> bool:
    """Is a write of a known function exactly as long as its counts say? Like READ_LENGTHS
    for the reads: on RTU more bytes would go to the device as they are, e.g. a second frame
    behind an allowed write, and the register check only sees the head."""
    function = pdu[0] if pdu else 0
    if function in (5, 6):
        return len(pdu) == 5
    if function == 22:
        return len(pdu) == 7
    if function in (15, 16):
        if len(pdu) < 6:
            return False
        count, size = int.from_bytes(pdu[3:5], "big"), pdu[5]
        if function == 15:
            right = 1 <= count <= 1968 and size == (count + 7) // 8
        else:
            right = 1 <= count <= 123 and size == 2 * count
        return right and len(pdu) == 6 + size
    if function == 23:
        if len(pdu) < 10:
            return False
        reads, writes, size = (
            int.from_bytes(pdu[3:5], "big"),
            int.from_bytes(pdu[7:9], "big"),
            pdu[9],
        )
        return (
            1 <= reads <= 125
            and 1 <= writes <= 121
            and size == 2 * writes
            and len(pdu) == 10 + size
        )
    return True  # a vendor's own function: its shape is not known


def request_span(pdu: bytes) -> tuple[int, int] | None:
    """The first address and the count a request asks for or changes; None when it cannot
    be told."""
    if pdu and pdu[0] in (1, 2, 3, 4) and len(pdu) >= 5:
        return int.from_bytes(pdu[1:3], "big"), int.from_bytes(pdu[3:5], "big")
    return write_span(pdu)


def _request_key(unit: int, pdu: bytes) -> tuple[Any, ...]:
    return (unit, pdu[0] if pdu else 0, *(request_span(pdu) or (None, None)))


def written_values(pdu: bytes) -> list[int]:
    """What a write sets (the first 8 values), for the log."""
    function = pdu[0]
    if function == 6 and len(pdu) >= 5:
        return [int.from_bytes(pdu[3:5], "big")]
    if function == 5 and len(pdu) >= 5:
        return [1 if pdu[3] == 0xFF else 0]
    if function == 16 and len(pdu) >= 6:
        data = pdu[6 : 6 + 16]
        return [int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data) - 1, 2)]
    if function == 15 and len(pdu) >= 7:
        count = int.from_bytes(pdu[3:5], "big")
        return [
            (pdu[6 + i // 8] >> (i % 8)) & 1 for i in range(min(count, 8)) if 6 + i // 8 < len(pdu)
        ]
    return []


def in_ranges(span: tuple[int, int] | None, ranges: list[tuple[int, int]]) -> bool:
    if span is None:
        return False
    first, count = span
    last = first + max(count, 1) - 1
    return any(a <= first and last <= b for a, b in ranges)


def is_write(pdu: bytes) -> bool:
    """Anything but a known read of the right length (a broken read counts as a write)."""
    if not pdu:
        return False
    function = pdu[0]
    if function == 8:  # sub-function 0: return query data (an echo of two bytes)
        return pdu[1:3] != b"\x00\x00" or len(pdu) != 5
    if function == 43:  # MEI type 14: read device identification
        return pdu[1:2] != b"\x0e" or len(pdu) != 4
    if function == 20:  # read file record: a byte count and sub-requests of 7 bytes
        return len(pdu) < 2 or pdu[1] != len(pdu) - 2 or pdu[1] % 7 != 0
    return READ_LENGTHS.get(function) != len(pdu)


def read_result(function: int, count: int, answer: bytes | None) -> dict[str, Any]:
    """What a read (functions 1–4) brought, for the tools."""
    if not answer:
        return {"ok": False, "exception": None}
    if answer[0] & 0x80:
        code = answer[1] if len(answer) > 1 else 0
        return {"ok": False, "exception": code, "name": EXCEPTIONS.get(code, "")}
    data = answer[2 : 2 + answer[1]] if len(answer) > 1 else b""
    if function in (3, 4):
        values = [int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data) - 1, 2)]
    else:
        values = [(data[i // 8] >> (i % 8)) & 1 for i in range(min(count, len(data) * 8))]
    return {"ok": True, "values": values, "hex": data.hex(" ").upper()}


# identifying a device the scan found: its device identification (FC43/14, basic objects) and
# the SunSpec marker that inverters and meters keep at one of these addresses
DEVICE_ID_REQUEST = b"\x2b\x0e\x01\x00"
DEVICE_ID_OBJECTS = {0: "vendor", 1: "product", 2: "revision"}
SUNSPEC_BASES = (40000, 0, 50000)
SUNSPEC_MARK = b"SunS"
SUNSPEC_COMMON = 50  # registers after the marker: ID, L, Mn, Md, Opt, Vr (not the serial)


def _id_text(data: bytes) -> str:
    return data.replace(b"\x00", b" ").decode("latin-1").strip()


def device_id(answer: bytes | None) -> dict[str, str]:
    """Vendor, product code and revision from an answer to DEVICE_ID_REQUEST."""
    if not answer or len(answer) < 7 or answer[0] != 0x2B or answer[1] != 0x0E:
        return {}
    found: dict[str, str] = {}
    pos = 7
    for _ in range(answer[6]):
        if pos + 2 > len(answer):
            break
        object_id, size = answer[pos], answer[pos + 1]
        text = _id_text(answer[pos + 2 : pos + 2 + size])
        pos += 2 + size
        if object_id in DEVICE_ID_OBJECTS and text:
            found[DEVICE_ID_OBJECTS[object_id]] = text
    return found


def is_sunspec(answer: bytes | None) -> bool:
    """The answer to reading two registers at a SunSpec base: "SunS"."""
    return answer is not None and answer[:2] == b"\x03\x04" and answer[2:6] == SUNSPEC_MARK


def sunspec_common(answer: bytes | None) -> dict[str, str]:
    """Manufacturer, model and version from the SunSpec common model (ID 1) after the marker."""
    if not answer or answer[0] != 3 or len(answer) < 2 + 100:
        return {}
    data = answer[2:]
    if int.from_bytes(data[0:2], "big") != 1:
        return {}
    fields = {"vendor": data[4:36], "product": data[36:68], "revision": data[84:100]}
    return {k: text for k, v in fields.items() if (text := _id_text(v))}


WRITE_TOOL_FUNCTIONS = (5, 6, 15, 16)


def write_pdu(function: int, address: int, values: list[int]) -> bytes:
    """The request of the write tool: one coil or register (5, 6) or a run of them (15, 16)."""
    if function not in WRITE_TOOL_FUNCTIONS:
        raise ValueError("function 5, 6, 15 or 16")
    if not 0 <= address <= 65535:
        raise ValueError("address 0 to 65535")
    single = function in (5, 6)
    limit = 1 if single else 1968 if function == 15 else 123
    if not 1 <= len(values) <= limit:
        raise ValueError(f"{'one value' if single else f'1 to {limit} values'}")
    if address + len(values) > 65536:
        raise ValueError("address 0 to 65535")
    coils = function in (5, 15)
    if any(not 0 <= v <= (1 if coils else 65535) for v in values):
        raise ValueError("values 0 or 1" if coils else "values 0 to 65535")
    if function == 5:
        return struct.pack(">BHH", 5, address, 0xFF00 if values[0] else 0)
    if function == 6:
        return struct.pack(">BHH", 6, address, values[0])
    if function == 15:
        packed = bytearray((len(values) + 7) // 8)
        for i, v in enumerate(values):
            packed[i // 8] |= v << (i % 8)
        return struct.pack(">BHHB", 15, address, len(values), len(packed)) + bytes(packed)
    return struct.pack(">BHHB", 16, address, len(values), len(values) * 2) + b"".join(
        struct.pack(">H", v) for v in values
    )


def exception(pdu: bytes, code: int) -> bytes:
    return bytes([(pdu[0] if pdu else 0) | 0x80, code])


# links: byte streams to the device


class Link:
    """A byte stream to the device with an input buffer the framers read from."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self._data = asyncio.Event()
        self.last_activity = 0.0  # loop time of the last byte in or out

    @property
    def is_open(self) -> bool:
        raise NotImplementedError

    async def open(self, timeout: float) -> None:
        raise NotImplementedError

    async def write(self, data: bytes) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError

    def _received(self, data: bytes) -> None:
        if len(self.buffer) > BUFFER_MAX:  # a device that sends without being asked
            self.buffer.clear()
        self.buffer += data
        self.last_activity = asyncio.get_running_loop().time()
        self._data.set()

    def _lost(self) -> None:
        self._data.set()  # wakes up a waiting read, which then sees the link closed

    def discard(self) -> int:
        """Drop what came in without being asked for (a late answer, noise)."""
        count = len(self.buffer)
        self.buffer.clear()
        return count

    async def _wait(self, deadline: float) -> None:
        if not self.is_open:
            raise ConnectionError("connection to the device closed")
        self._data.clear()
        left = deadline - asyncio.get_running_loop().time()
        if left <= 0:
            raise TimeoutError
        await asyncio.wait_for(self._data.wait(), left)

    async def read_some(self, deadline: float) -> bytes:
        """What came in, waiting until something does."""
        while not self.buffer:
            await self._wait(deadline)
        data = bytes(self.buffer)
        self.buffer.clear()
        return data

    async def read_exactly(self, count: int, deadline: float) -> bytes:
        while len(self.buffer) < count:
            await self._wait(deadline)
        data = bytes(self.buffer[:count])
        del self.buffer[:count]
        return data

    async def read_quiet(self, gap: float, deadline: float) -> bytes:
        """Everything until the line has been quiet for gap seconds."""
        loop = asyncio.get_running_loop()
        while not self.buffer:
            await self._wait(deadline)
        while True:
            try:
                await self._wait(min(deadline, loop.time() + gap))
            except TimeoutError:
                break
        data = bytes(self.buffer)
        self.buffer.clear()
        return data


class TcpLink(Link):
    def __init__(self, host: str, port: int) -> None:
        super().__init__()
        self.host = host
        self.port = port
        self._writer: asyncio.StreamWriter | None = None
        self._pump: asyncio.Task[None] | None = None

    @property
    def is_open(self) -> bool:
        return self._writer is not None and self._pump is not None and not self._pump.done()

    async def open(self, timeout: float) -> None:
        if self._writer is not None:  # the device closed it (EOF): close our end too
            await self.close()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout
            )
        except socket.gaierror as err:  # DNS: say which name, the system's text does not
            raise ConnectionError(f"host name {self.host} not found ({err.strerror})") from err
        except TimeoutError as err:  # no connection (or a name server that does not answer)
            raise ConnectionError(
                f"{self.host}:{self.port} not reached within {timeout:g} s"
            ) from err
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            keepalive(sock)  # a gateway that loses power sends no RST
        self.buffer.clear()
        self._writer = writer
        self._pump = asyncio.create_task(self._read(reader))

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while data := await reader.read(4096):
                self._received(data)
        except OSError:
            pass
        finally:
            self._lost()

    async def write(self, data: bytes) -> None:
        if self._writer is None:
            raise ConnectionError("not connected")
        self._writer.write(data)
        await self._writer.drain()
        self.last_activity = asyncio.get_running_loop().time()

    async def close(self) -> None:
        if self._pump is not None:
            self._pump.cancel()
        if self._writer is not None:
            self._writer.close()
            with contextlib.suppress(OSError, TimeoutError):  # a cancel goes through
                await asyncio.wait_for(self._writer.wait_closed(), CLOSE_TIMEOUT)
        self._writer = self._pump = None


class SerialLink(Link):
    def __init__(self, device: str, baud: int, data_bits: int, parity: str, stop_bits: int) -> None:
        super().__init__()
        self.device = device
        self.settings = (baud, data_bits, parity, stop_bits)
        self.fd: int | None = None
        bits = 1 + data_bits + (0 if parity == "n" else 1) + stop_bits
        self.char_time = bits / baud
        # Modbus RTU: 3.5 characters of silence between frames, fixed 1.75 ms above 19200 baud
        self.frame_gap = 3.5 * self.char_time if baud <= 19200 else 0.00175

    @property
    def is_open(self) -> bool:
        return self.fd is not None

    async def open(self, timeout: float) -> None:
        fd = os.open(self.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(fd, termios.TIOCEXCL)  # no other program opens it meanwhile
            configure(fd, *self.settings)
        except BaseException:
            os.close(fd)
            raise
        self.buffer.clear()
        self.fd = fd
        asyncio.get_running_loop().add_reader(fd, self._readable)

    def _readable(self) -> None:
        if self.fd is None:
            return
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if data:
            self._received(data)
        else:  # unplugged
            self._close_fd()
            self._lost()

    async def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            if self.fd is None:
                raise ConnectionError("device closed")
            try:
                view = view[os.write(self.fd, view) :]
            except BlockingIOError:
                await asyncio.sleep(0.001)
        # the bytes are on their way: the line is busy until they are out
        loop = asyncio.get_running_loop()
        self.last_activity = loop.time() + len(data) * self.char_time

    def _close_fd(self) -> None:
        if self.fd is not None:
            with contextlib.suppress(Exception):
                asyncio.get_running_loop().remove_reader(self.fd)
            with contextlib.suppress(OSError):
                os.close(self.fd)
            self.fd = None

    async def close(self) -> None:
        self._close_fd()


# framers: Modbus over a link


class TcpFramer:
    """Modbus TCP towards the device, with the app's own transaction ids."""

    def __init__(self, link: Link) -> None:
        self.link = link
        self.tid = 0

    async def exchange(
        self,
        unit: int,
        pdu: bytes,
        timeout: float,
        trace: Callable[[str, bytes, str], None],
        settle: float = SETTLE_MAX,
    ) -> bytes | None:
        self.tid = (self.tid + 1) & 0xFFFF
        frame = struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, unit) + pdu
        self.link.discard()
        trace("tx", frame, describe(unit, pdu, request=True))
        await self.link.write(frame)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            head = await self.link.read_exactly(7, deadline)
            tid, protocol, length, answer_unit = struct.unpack(">HHHB", head)
            if protocol != 0 or not 2 <= length <= 254:
                raise ConnectionError("the device does not speak Modbus TCP")
            body = await self.link.read_exactly(length - 1, deadline)
            trace("rx", head + body, describe(answer_unit, body, request=False))
            if tid == self.tid:
                return body
            # a late answer to an earlier request: wait for the right one


class RtuFramer:
    """Modbus RTU towards the device, over a serial device or a TCP connection."""

    def __init__(self, link: Link, gap: float) -> None:
        self.link = link
        self.gap = gap  # silence before a request, seconds
        self.char_time = getattr(link, "char_time", 0.0)

    async def exchange(
        self,
        unit: int,
        pdu: bytes,
        timeout: float,
        trace: Callable[[str, bytes, str], None],
        settle: float = SETTLE_MAX,
    ) -> bytes | None:
        loop = asyncio.get_running_loop()
        wait = self.link.last_activity + self.gap - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self.link.discard()
        frame = rtu_frame(unit, pdu)
        trace("tx", frame, describe(unit, pdu, request=True))
        await self.link.write(frame)
        if unit == 0:  # broadcast: no answer
            await asyncio.sleep(BROADCAST_WAIT)
            return None
        deadline = loop.time() + len(frame) * self.char_time + timeout
        try:
            head = await self.link.read_exactly(3, deadline)
            length = rtu_length(head)
            if length is None:
                data = head + await self.link.read_quiet(max(QUIET_GAP, self.gap), deadline)
            else:
                data = head + await self.link.read_exactly(length - 3, deadline)
            body = data[1:-2]
            trace("rx", data, describe(data[0], body, request=False))
            if len(data) < 5 or crc16(data[:-2]) != int.from_bytes(data[-2:], "little"):
                raise FrameError("CRC wrong")
            if data[0] != unit or data[1] & 0x7F != pdu[0] or not answers(pdu, body):
                raise FrameError("answer to another request")
        except (TimeoutError, FrameError):
            # what is still on its way (a late answer, the rest of a broken one) must not
            # be taken for the next request's answer
            await asyncio.sleep(settle)
            self.link.discard()
            raise
        return body


# the proxy


# upper bounds of the answer times counted per client; one more for everything slower
TIME_BINS_MS = (10, 50, 100, 500, 1000)


@dataclass
class ClientInfo:
    address: str
    since: float
    requests: int = 0
    failed: int = 0
    failed_seen: int = 0  # failed when the counters were marked as seen in the app
    blocked: int = 0
    bytes_in: int = 0
    bytes_out: int = 0
    cached: int = 0  # of the requests: answered without asking the device
    busy: float = 0.0  # seconds the device was taken up by this client's requests
    time_avg: float = 0.0  # seconds the device took to answer, moving average
    wait_avg: float = 0.0  # seconds a request waited until the device was free, moving average
    # [second, requests in it] of the last minute, and the answers by how long they took
    recent: deque[list[int]] = field(default_factory=deque)
    times: list[int] = field(default_factory=lambda: [0] * (len(TIME_BINS_MS) + 1))

    def count(self) -> None:
        second = int(time.monotonic())
        self.requests += 1
        if self.recent and self.recent[-1][0] == second:
            self.recent[-1][1] += 1
        else:
            self.recent.append([second, 1])
        while self.recent[0][0] <= second - 60:
            self.recent.popleft()

    def per_minute(self) -> int:
        since = int(time.monotonic()) - 60
        return sum(n for second, n in self.recent if second > since)

    def took(self, seconds: float) -> None:
        self.times[bisect_left(TIME_BINS_MS, seconds * 1000)] += 1


def _moving(average: float, value: float) -> float:
    return value if not average else average * 0.9 + value * 0.1


@dataclass
class Stats:
    requests: int = 0
    answered: int = 0
    exceptions: int = 0  # answered with a Modbus exception by the device
    timeouts: int = 0
    missed: int = 0  # the clients' requests with a timeout, but those of an outage
    errors: int = 0  # broken answers and lost connections
    failed: int = 0  # requests the clients got 0x0A / 0x0B for
    blocked: int = 0  # writes refused by the write protection
    cached: int = 0  # reads answered from the cache or together with the same request
    shared: int = 0  # with the cache off: reads another client made the same SHARED_WINDOW before
    probes: int = 0  # the app's own reads to see whether the device answers
    bytes_to_device: int = 0
    bytes_from_device: int = 0
    time_avg: float = 0.0  # seconds, moving average
    time_max: float = 0.0
    queue_max: int = 0
    # requests but the tools': answered (and the seconds they took), or not after all retries
    time_sum: float = 0.0
    timed: int = 0
    lost: int = 0
    last_answer: float = 0.0
    last_error: str = ""
    last_error_at: float = 0.0
    # marked as seen in the app: the counters shown start again from here, the last error
    # stays hidden until a newer one; with the proxy (and its counters) they start anew
    seen: dict[str, float] = field(default_factory=dict)
    # when a setting that bears on timeouts last changed ("at"), and the counters then
    tuned: dict[str, float] = field(default_factory=dict)


# the counters of trouble the app shows, and can mark as seen
PROBLEMS = ("timeouts", "exceptions", "errors", "blocked")
# settings that take effect without a restart, after which old timeouts say little
TUNING = (
    "request_timeout_ms",
    "connect_delay_ms",
    "retries",
    "cache_ms",
    "unit_map",
    "unit_routes",
)


@dataclass
class UnitStats:
    """The clients' requests to one unit id (one device on an RS485 bus)."""

    requests: int = 0
    answered: int = 0
    exceptions: int = 0
    failed: int = 0
    failed_seen: int = 0  # failed when the counters were marked as seen in the app
    time_avg: float = 0.0
    last_answer: float = 0.0
    # the faults since its last answer, up to DOWN_AFTER: from then on it is an outage
    streak: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self, unit: int) -> dict[str, Any]:
        return {
            "unit": unit,
            "requests": self.requests,
            "answered": self.answered,
            "exceptions": self.exceptions,
            "failed": self.failed,
            "failed_seen": self.failed_seen,
            "time_avg_ms": round(self.time_avg * 1000, 1),
            "last_answer": self.last_answer or None,
        }


@dataclass
class _Client:
    info: ClientInfo
    writer: asyncio.StreamWriter
    task: asyncio.Task[Any] | None = field(default=None, repr=False)


EventSink = Callable[..., None]  # (level, kind, **params)
TraceSink = Callable[[Chunk], None]


def may_write(c: Connection, host: str, local: bool = False) -> bool:
    """local: the client is on this host (from_this_host), so it counts as 127.0.0.1 too."""
    if c.write_access == "listed":
        listed = c.write_clients
        return bool(listed) and (
            client_allowed(listed, "all", host)
            or (local and client_allowed(listed, "all", "127.0.0.1"))
        )
    return c.write_access == "all"


def write_rule(
    c: Connection, host: str, local: bool = False
) -> tuple[str, list[tuple[int, int]] | None] | None:
    """The line of write_rules for this client, the first that fits; it replaces
    write_registers for that client."""
    for client, ranges in parse_write_rules(c.write_rules):
        if client_allowed(client, "all", host) or (
            local and client_allowed(client, "all", "127.0.0.1")
        ):
            return client, ranges
    return None


def write_refusal(c: Connection, host: str, local: bool, pdu: bytes) -> int | None:
    """The exception a client's write gets from this connection's rules, None when it may
    pass."""
    if not may_write(c, host, local):
        return EXC_FUNCTION
    if not write_shape_ok(pdu):
        return EXC_VALUE
    rule = write_rule(c, host, local)
    ranges = rule[1] if rule else parse_ranges(c.write_registers) if c.write_registers else None
    if ranges is not None and not in_ranges(write_span(pdu), ranges):
        return EXC_ADDRESS
    return None


def check_access(
    c: Connection, listen: str, host: str, unit: int, pdu: bytes, others: dict[str, Connection]
) -> dict[str, Any]:
    """What a client at this address may do with this request, and which rule decides it: the
    same checks the proxy makes (a client on this host is taken as 127.0.0.1)."""
    local = host in ("127.0.0.1", "::1")
    bind = c.bind or ("127.0.0.1" if listen == "local" else "")
    if (bind.startswith("127.") or bind == "::1") and not local:
        return {"connect": False, "why": "bind", "bind": bind}
    if not client_allowed(c.remaddr, listen, host):
        return {"connect": False, "why": "own_rule" if c.remaddr else "network"}
    write = is_write(pdu)
    result: dict[str, Any] = {"connect": True, "write": write}
    route = parse_routes(c.unit_routes).get(unit)
    target = others.get(route[0]) if route else None
    if route:
        result["route"] = target.name if target else route[0]
        if target is None:
            return {**result, "allowed": False, "why": "no_route"}
    if not write:
        return {**result, "allowed": True, "why": "read"}
    if c.link == "rtu_listen":
        return {**result, "allowed": False, "why": "listen_only"}
    for rules in (c, target):
        if rules is None:
            continue
        code = write_refusal(rules, host, local, pdu)
        if code is not None:
            why = {EXC_FUNCTION: "write_access", EXC_ADDRESS: "registers"}.get(code, "malformed")
            rule = write_rule(rules, host, local) if code == EXC_ADDRESS else None
            return {
                **result,
                "allowed": False,
                "why": why,
                "by": rules.name,
                **({"rule": rule[0]} if rule else {}),
            }
    rule = write_rule(c, host, local)
    return {**result, "allowed": True, "why": "write", **({"rule": rule[0]} if rule else {})}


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
        replay_name="",  # shown only
        test_entities=False,  # read for every round
        low_latency=False,
        remaddr=f"{c.remaddr}|{listen}",
        # read for every request or client: no restart needed
        max_clients=1,
        kickolduser=False,
        timeout=0,
        request_timeout_ms=0,
        retries=0,
        connect_delay_ms=0,
        write_access="all",
        write_clients="",
        write_registers="",
        write_rules="",
        register_entities="",
        entity_seconds=0,
        listen_max_age_s=0,
        unit_routes="",
        cache_ms=0,
        unit_map="",
        probe_seconds=0,
        probe_unit=1,
        probe_function=3,
        probe_address=0,
    )


@dataclass
class _Job:
    unit: int
    pdu: bytes
    client: ClientInfo
    future: asyncio.Future[bytes | None]
    timeout: float | None = None  # seconds, instead of the connection's
    retries: int | None = None
    queued_at: float = 0.0  # loop time


class _Fault(NamedTuple):
    """A request with attempts that failed."""

    client: ClientInfo
    unit: int
    pdu: bytes
    error: str  # of the last failed attempt
    at: float
    timeout: float  # seconds each attempt waited
    attempts: int
    fresh: bool  # the first one came right after connecting


class Scheduler:
    """The requests waiting for the device. The clients take turns (round robin) and each
    client's requests stay in order, so a client that asks without a pause cannot hold up
    the others."""

    def __init__(self) -> None:
        self._queues: dict[str, deque[_Job]] = {}
        self._turn: deque[str] = deque()
        self._ready = asyncio.Event()
        self.size = 0

    def put(self, key: str, job: _Job) -> None:
        queue = self._queues.get(key)
        if queue is None:
            queue = self._queues[key] = deque()
            self._turn.append(key)
        queue.append(job)
        self.size += 1
        self._ready.set()

    async def get(self) -> _Job:
        while not self.size:
            self._ready.clear()
            await self._ready.wait()
        key = self._turn.popleft()
        queue = self._queues[key]
        job = queue.popleft()
        self.size -= 1
        if queue:
            self._turn.append(key)
        else:
            del self._queues[key]
        return job

    def drain(self) -> list[_Job]:
        """All waiting requests, taken out (when the proxy stops)."""
        jobs = [job for queue in self._queues.values() for job in queue]
        self._queues.clear()
        self._turn.clear()
        self.size = 0
        return jobs


class _Path:
    """One connection to the device, with its framing."""

    def __init__(self, c: Connection, link: Link | None = None) -> None:
        if link is not None:  # a test connection's recording (playback.py)
            self.link: Link = link
        elif c.link in ("rtu", "rtu_listen"):
            self.link = SerialLink(c.device, c.baud, c.data_bits, c.parity, c.stop_bits)
        else:
            self.link = TcpLink(c.host, c.host_port)
        if c.link in ("tcp", "recording"):
            self.framer: TcpFramer | RtuFramer = TcpFramer(self.link)
        else:
            gap = getattr(self.link, "frame_gap", 0.0) + c.request_gap_ms / 1000
            self.framer = RtuFramer(self.link, gap)
        self.last_request = 0.0
        self.fresh_until = 0.0  # loop time until which the first request is right after connecting
        self.cut = False  # closed by the proxy after a timeout: the next connect is no fresh start


class ModbusProxy:
    def __init__(
        self, c: Connection, listen: str, on_event: EventSink, on_trace: TraceSink
    ) -> None:
        self.c = c
        self.listen = listen
        self.key = restart_key(c, listen)
        self.on_event = on_event
        self.on_trace = on_trace
        count = 1 if c.link in ("rtu", "rtu_listen") else c.device_connections  # one line
        self.paths = [_Path(c) for _ in range(count)]
        self.gap = c.request_gap_ms / 1000 if c.link == "tcp" else 0.0  # RTU: in the framer
        self.scheduler = Scheduler()
        self.stats = Stats()
        self.clients: dict[str, _Client] = {}
        self.only: str | None = None  # maintenance: only this host may connect
        self.refuse: Callable[[str, str], bool] = lambda _host, _name: False  # (host, name)
        self.writes: deque[dict[str, Any]] = deque(maxlen=WRITES_KEPT)  # the clients' writes
        # the device's exception answers, one entry per unit, function, code and registers;
        # the most recent last
        self.exception_log: dict[tuple[Any, ...], dict[str, Any]] = {}
        # the last requests with an attempt that failed, for the details of the last error
        self.fault_log: deque[dict[str, Any]] = deque(maxlen=FAULTS_KEPT)
        self._last_fault: dict[str, Any] | None = None  # the one last_error is about
        self._known: dict[tuple[Any, ...], None] = {}  # requests answered so far, bounded
        # the proxy of another connection, for units routed there (set by the controller)
        self.router: Callable[[str], ModbusProxy | None] = lambda connection_id: None
        # one attempt at a request failed: ("modbus_timeout" or "modbus_error", what)
        self.on_fault: Callable[[str, str], None] = lambda _kind, _text: None
        self.listening = False
        self.listen_error = ""
        self.reachable: bool | None = None
        self.reachable_since = time.time()
        self._failures = 0  # requests in a row without an answer
        self._down_on_connect = False  # not reachable because connecting failed
        self._stopped = False  # stopped: requests (e.g. routed from another proxy) fail at once
        self._back_due = False  # unknown after a serial line came back: modbus_back still due
        self._connect_failed_at = float("-inf")  # loop time of the last failed attempt

        self._server: asyncio.Server | None = None
        self._workers: list[asyncio.Task[None]] = []
        self.units: dict[int, UnitStats] = {}
        self._probe = ClientInfo("probe", time.time())  # the app's own client for probes
        self.tool = ClientInfo("app", time.time())  # ... and for the tools
        self._last_exchange = 0.0
        self._cache: dict[tuple[int, bytes], tuple[float, bytes]] = {}  # → (time, answer)
        self._writes = 0  # writes so far: a read answered across a write is not cached
        self._last_reads: dict[tuple[int, bytes], tuple[float, str]] = {}  # → (time, client)
        self._inflight: dict[tuple[int, bytes], asyncio.Future[bytes | None]] = {}
        self.entity_values: dict[str, float | int | str | None] = {}  # register_entities

    # running

    async def run(self) -> None:
        """Listen for clients and keep the device's connection; until cancelled."""
        failed = False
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
            self._workers = [asyncio.create_task(self._work(path)) for path in self.paths]
            self._workers.append(asyncio.create_task(self._probe_loop()))
            self._workers.append(asyncio.create_task(self._entity_loop()))
            await asyncio.gather(*self._workers)
        finally:
            for worker in self._workers:
                worker.cancel()
            await asyncio.gather(*self._workers, return_exceptions=True)
            await self._shutdown()

    async def _start_server(self) -> None:
        host = self.c.bind or ("127.0.0.1" if self.listen == "local" else None)
        self._server = await asyncio.start_server(
            self._client, host, self.c.port, reuse_address=True
        )
        self.listening, self.listen_error = True, ""

    async def _work(self, path: _Path) -> None:
        """Takes the waiting requests to the device over one connection, one at a time."""
        idle = SERIAL_RETRY if self.c.link == "rtu" else LINK_RETRY
        await self._keep_link(path)
        while True:
            try:
                job = await asyncio.wait_for(self.scheduler.get(), idle)
            except TimeoutError:
                await self._keep_link(path)
                continue
            if job.future.done():
                continue  # the client went away meanwhile
            try:
                answer = await self._exchange(path, job)
            except asyncio.CancelledError:  # the proxy stops: whoever waits gets an answer
                if not job.future.done():
                    job.future.set_result(exception(job.pdu, EXC_PATH))
                raise
            except Exception:  # a bug must not stop the worker: the proxy would hang
                _LOGGER.exception("%s: request failed", self.c.name)
                await path.link.close()
                answer = exception(job.pdu, EXC_TARGET)
            if not job.future.done():
                job.future.set_result(answer)

    async def _probe_loop(self) -> None:
        """With probes on, read one register after probe_seconds without a request: the
        state stays right without clients, and an idle connection is not closed."""
        while True:
            seconds = self.c.probe_seconds
            if not seconds:
                await asyncio.sleep(SERIAL_RETRY)  # look again: probes may be switched on
                continue

            quiet = asyncio.get_running_loop().time() - self._last_exchange
            if quiet < seconds:
                await asyncio.sleep(seconds - quiet)
                continue
            pdu = struct.pack(">BHH", self.c.probe_function, self.c.probe_address, 1)
            await self._queued(self.c.probe_unit, pdu, self._probe)
            self._last_exchange = asyncio.get_running_loop().time()  # also when it failed

    @property
    def _entity_lines(self) -> str:
        """The registers to read by itself: a test connection's only while they are entities,
        as every read uses up a recorded answer."""
        return "" if self.c.is_test and not self.c.test_entities else self.c.register_entities

    @property
    def may_route(self) -> bool:
        """A recording's proxy never passes a request on to another connection."""
        return not self.c.is_test

    async def _entity_loop(self) -> None:
        """Read the registers that are entities in Home Assistant, every entity_seconds."""
        while True:
            await self._entity_round()
            await asyncio.sleep(self.c.entity_seconds if self._entity_lines else SERIAL_RETRY)

    async def _entity_round(self) -> None:
        entities = parse_entities(self._entity_lines)
        values: dict[str, float | int | str | None] = {}
        probed = False
        for entity in entities:
            if self.reachable is False:  # the clients come first while it is away ...
                if probed:
                    values[entity.key] = None
                    continue
                probed = True  # ... one read a round finds out when it is back
            try:
                registers = await self._entity_registers(entity)
            except Exception:  # a bug in one must not stop the others or the proxy
                _LOGGER.exception("%s: reading %s failed", self.c.name, entity.name)
                registers = None
            values[entity.key] = None if registers is None else decode_entity(registers, entity)
        self.entity_values = values

    async def _entity_registers(self, entity: RegisterEntity) -> list[int] | None:
        pdu = struct.pack(">BHH", entity.function, entity.address, entity.count)
        return registers_of(await self.ask(entity.unit, pdu), entity)

    async def _keep_link(self, path: _Path) -> None:
        """Connect when the device is not known to be reachable (a serial device: always)."""
        if path.link.is_open or (self.c.link != "rtu" and self.reachable is True):
            return  # a device that closed an idle connection is connected on the next request
        try:
            await self._connect(path)
        except Exception as err:  # also a host name that cannot be looked up at all
            self._down(_text(err), connect=True)

    async def _shutdown(self) -> None:
        self._stopped = True
        for job in self.scheduler.drain():  # e.g. a client of another proxy, a scan
            if not job.future.done():
                job.future.set_result(exception(job.pdu, EXC_PATH))
        if self._server is not None:
            self._server.close()
        for client in list(self.clients.values()):
            client.writer.close()
            if client.task is not None:
                client.task.cancel()
        if self._server is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2)
        self._server = None
        self.listening = False
        for path in self.paths:
            await path.link.close()

    # the device

    async def _connect(self, path: _Path) -> None:
        await path.link.open(self.c.request_timeout_ms / 1000)
        path.fresh_until = 0.0 if path.cut else asyncio.get_running_loop().time() + FRESH
        path.cut = False
        _LOGGER.debug("%s: connected to %s", self.c.name, self.c.upstream)
        if self.c.connect_delay_ms:
            await asyncio.sleep(self.c.connect_delay_ms / 1000)
        if self.c.link != "rtu" and (self.reachable is None or self._down_on_connect):
            # reachable again; a device that takes connections but does not answer only
            # counts once it answers (a serial device: always)
            self._down_on_connect = False  # the next connects do not count as answers
            self._up()
        elif self.c.link == "rtu" and self._down_on_connect:
            # the serial adapter is back; whether the device answers is not known yet
            self._down_on_connect = False
            self._back_due = self._back_due or self.reachable is False
            self.reachable, self.reachable_since = None, time.time()

    def _up(self) -> None:
        self._failures = 0
        if self.reachable is not True:
            if self.reachable is False or self._back_due:
                self.on_event("info", "modbus_back", target=self.c.upstream)
            self.reachable, self.reachable_since = True, time.time()
            self._back_due = False

    def _down(self, error: str, *, connect: bool = False) -> None:
        self.stats.last_error, self.stats.last_error_at = error, time.time()
        for stats in self.units.values():
            self._outage(stats.streak)
        if connect:
            self._last_fault = None  # no request's error
        self._down_on_connect = connect
        if connect:
            self._connect_failed_at = asyncio.get_running_loop().time()
        if self.reachable is not False:
            self.reachable, self.reachable_since = False, time.time()
            if not self._back_due:  # still away since its modbus_down
                self.on_event("warning", "modbus_down", target=self.c.upstream, error=error)
            self._back_due = False

    def _trace(self, address: str, path: int) -> Callable[[str, bytes, str], None]:
        # several connections to the device use the same transaction ids: say which one, so
        # a recording's answers can be told apart
        link = f" · link {path + 1}" if len(self.paths) > 1 else ""

        def write(direction: str, data: bytes, info: str) -> None:
            if direction == "tx":
                self.stats.bytes_to_device += len(data)
            else:
                self.stats.bytes_from_device += len(data)
            self.on_trace(Chunk(time.time(), direction, data, info=f"{info}{link} · {address}"))

        return write

    async def request(self, unit: int, pdu: bytes, client: ClientInfo) -> bytes | None:
        """The device's answer (PDU) to a request; None for a broadcast.

        With the cache on, a read is answered from an answer to the same read that is at
        most cache_ms old, and the same read while one is on its way waits for that one.
        A write empties the cache."""
        if not (self.c.cache_ms and pdu and pdu[0] in READ_FUNCTIONS):
            if pdu and pdu[0] in READ_FUNCTIONS:
                self._note_shared(unit, pdu, client)
            return await self._queued(unit, pdu, client)
        key = (unit, pdu)
        now = asyncio.get_running_loop().time()
        hit = self._cache.get(key)
        if hit is not None and now - hit[0] <= self.c.cache_ms / 1000:
            self.stats.cached += 1
            client.count()
            client.cached += 1
            return hit[1]
        pending = self._inflight.get(key)
        if pending is not None:
            try:
                answer = await asyncio.shield(pending)
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if not pending.cancelled() or (task is not None and task.cancelling()):
                    raise  # this client went away (or the proxy stops)
            else:
                self.stats.cached += 1
                client.count()
                client.cached += 1
                return answer
        future: asyncio.Future[bytes | None] = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        writes = self._writes
        try:
            answer = await self._queued(unit, pdu, client)
            future.set_result(answer)
        finally:
            if not future.done():
                future.cancel()
            self._inflight.pop(key, None)
        if answer and not answer[0] & 0x80 and writes == self._writes:  # no write meanwhile
            if len(self._cache) >= CACHE_SIZE:
                self._cache.clear()
            self._cache[key] = (asyncio.get_running_loop().time(), answer)
        return answer

    def _note_shared(self, unit: int, pdu: bytes, client: ClientInfo) -> None:
        """Count the reads a cache would have answered: the same read by another client
        within SHARED_WINDOW, so the tip to switch the cache on is measured, not guessed."""
        key, now = (unit, pdu), time.monotonic()
        last = self._last_reads.get(key)
        if last is not None and now - last[0] <= SHARED_WINDOW and last[1] != client.address:
            self.stats.shared += 1
        if len(self._last_reads) >= CACHE_SIZE:
            self._last_reads.clear()
        self._last_reads[key] = (now, client.address)

    async def _queued(
        self,
        unit: int,
        pdu: bytes,
        client: ClientInfo,
        *,
        timeout: float | None = None,
        retries: int | None = None,
    ) -> bytes | None:
        if self._stopped:
            return exception(pdu, EXC_PATH)
        future: asyncio.Future[bytes | None] = asyncio.get_running_loop().create_future()
        now = asyncio.get_running_loop().time()
        self.scheduler.put(client.address, _Job(unit, pdu, client, future, timeout, retries, now))
        self.stats.queue_max = max(self.stats.queue_max, self.scheduler.size)
        try:
            return await future
        finally:
            if not future.done():
                future.cancel()  # the worker skips it
            if is_write(pdu):  # whoever wrote (a client, the write tool): the cache is old
                self._writes += 1
                self._cache.clear()

    async def _exchange(self, path: _Path, job: _Job) -> bytes | None:
        """One request to the device, with the retries. The app's own requests (probe,
        tools) are not counted as the clients'; the tools' do not change the state."""
        loop = asyncio.get_running_loop()
        stats, client, unit, pdu = self.stats, job.client, job.unit, job.pdu
        probe, tool = client is self._probe, client is self.tool
        counted = not (probe or tool)
        per_unit = self.units.setdefault(unit, UnitStats()) if counted else UnitStats()
        if probe:
            stats.probes += 1
        elif not tool:
            stats.requests += 1
            client.count()
            per_unit.requests += 1
        if self.gap and (wait := path.last_request + self.gap - loop.time()) > 0:
            await asyncio.sleep(wait)
        if counted:
            client.wait_avg = _moving(client.wait_avg, loop.time() - job.queued_at)
        timeout = job.timeout or self.c.request_timeout_ms / 1000
        # a scan asks units that are not there: no late answers to wait for
        settle = min(timeout, SETTLE_MAX) if job.timeout else SETTLE_MAX
        retries = self.c.retries if job.retries is None else job.retries
        code = EXC_TARGET
        trace = self._trace(client.address, self.paths.index(path))
        error = ""
        if (
            not path.link.is_open
            and self._down_on_connect
            and not (probe or tool)
            and loop.time() - self._connect_failed_at < FAIL_FAST
        ):  # the device was just tried: do not make the client wait for it again
            stats.failed += 1
            client.failed += 1
            per_unit.failed += 1
            return exception(pdu, EXC_PATH)
        connect_failed = False
        # attempts that failed, the last one's error and when
        failed, last_fault, failed_at, fresh = 0, "", 0.0, False
        for attempt in range(1 + retries):
            if not path.link.is_open:
                try:
                    await self._connect(path)
                except Exception as err:
                    self._down(_text(err), connect=True)
                    code, connect_failed = EXC_PATH, True
                    break  # connecting again at once would only make the client wait longer
            started, error = loop.time(), ""
            fresh = fresh or (attempt == 0 and started < path.fresh_until)
            path.fresh_until = 0.0
            try:
                answer = await path.framer.exchange(unit, pdu, timeout, trace, settle)

            except TimeoutError:
                stats.timeouts += not tool
                error, code = NO_ANSWER, EXC_TARGET
                # a recording answers in Modbus TCP: a late answer must not stay for the next
                if self.c.link in ("tcp", "recording") and not tool:
                    await path.link.close()  # start over with a fresh connection
                    path.cut = True
                continue
            except FrameError as err:
                stats.errors += 1
                error, code = str(err), EXC_TARGET
                continue
            except (OSError, ConnectionError) as err:
                stats.errors += 1
                error, code = _text(err), EXC_PATH
                await path.link.close()
                continue
            finally:
                path.last_request = self._last_exchange = loop.time()
                if counted:  # a timeout keeps the device from the others just the same
                    client.busy += path.last_request - started
                if error and not tool:
                    self._error(error)
                    failed, last_fault, failed_at = failed + 1, error, stats.last_error_at
                    kind = "modbus_timeout" if error == "no answer" else "modbus_error"
                    self.on_fault(kind, f"unit {unit}: {error}")
            if answer is None:  # a broadcast: no device answers it, so it tells nothing of one
                return None
            elapsed = loop.time() - started
            if not tool:
                stats.last_answer = time.time()
                stats.time_avg = (
                    elapsed if not stats.time_avg else stats.time_avg * 0.9 + elapsed * 0.1
                )
                stats.time_max = max(stats.time_max, elapsed)
                stats.time_sum += elapsed
                stats.timed += 1
            if counted:
                stats.answered += 1
                client.time_avg = _moving(client.time_avg, elapsed)
                client.took(elapsed)
                per_unit.answered += 1
                per_unit.last_answer = time.time()
                per_unit.time_avg = (
                    elapsed if not per_unit.time_avg else per_unit.time_avg * 0.9 + elapsed * 0.1
                )
                if answer and answer[0] & 0x80:
                    stats.exceptions += 1
                    per_unit.exceptions += 1
                    self._log_exception(client, unit, pdu, answer)
            if counted:
                per_unit.streak.clear()
            if not tool:
                self._answered(unit, pdu)
            if failed:
                self._log_fault(
                    _Fault(client, unit, pdu, last_fault, failed_at, timeout, failed, fresh), True
                )
            self._up()
            return answer
        if tool:
            return exception(pdu, code)
        if failed:
            self._log_fault(
                _Fault(client, unit, pdu, last_fault, failed_at, timeout, failed, fresh), False
            )
        stats.lost += 1
        if not probe:
            stats.failed += 1
            client.failed += 1
            per_unit.failed += 1
        self._failures += 1
        # a probe has had its retries already; after a failed connect _down has been told
        # (and the next clients are turned away at once for FAIL_FAST)
        if (probe or self._failures >= DOWN_AFTER) and not connect_failed:
            self._down(stats.last_error or "no answer")
        return exception(pdu, code)

    async def ask(
        self, unit: int, pdu: bytes, *, timeout: float | None = None, retries: int | None = None
    ) -> bytes | None:
        """A request of the app's tools: in turn with the clients, not counted for them."""
        return await self._queued(unit, pdu, self.tool, timeout=timeout, retries=retries)

    def _error(self, text: str) -> None:
        self.stats.last_error, self.stats.last_error_at = text, time.time()
        self._last_fault = None  # until its request is over
        _LOGGER.debug("%s: %s", self.c.name, text)

    # the clients

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        host = str(peer[0])
        address = f"[{host}]:{peer[1]}" if ":" in host else f"{host}:{peer[1]}"
        sock = writer.get_extra_info("sockname")
        if self.refuse(host, self.c.name):  # counted there
            self.on_event("info", "client_refused_blocked", address=address)
            writer.close()
            return
        if not peer_allowed(self.c.remaddr, self.listen, peer, sock):
            self.on_event("warning", "client_refused_network", address=address)
            writer.close()
            return
        if self.only and host != self.only:
            self.on_event("info", "client_refused_exclusive", address=address, only=self.only)
            writer.close()
            return
        if len(self.clients) >= self.c.max_clients:
            if not self.c.kickolduser:
                self.on_event("warning", "client_refused", address=address)
                writer.close()
                return
            oldest = min(self.clients.values(), key=lambda cl: cl.info.since)
            oldest.writer.close()
            if oldest.task is not None:
                oldest.task.cancel()  # also while it waits for an answer
            self.clients.pop(oldest.info.address, None)  # its place is free now
        keepalive(writer.get_extra_info("socket"))  # a client that vanished frees its place
        client = _Client(ClientInfo(address, time.time()), writer, asyncio.current_task())
        self.clients[address] = client
        self.on_event("info", "client_connected", address=address)
        try:
            await self._serve(reader, writer, client.info, host, from_this_host(peer, sock))
        except (asyncio.IncompleteReadError, ConnectionError, OSError, TimeoutError):
            pass
        except ValueError as err:
            _LOGGER.info("%s: client %s closed: %s", self.c.name, address, err)
        finally:
            if self.clients.get(address) is client:
                self.clients.pop(address)
            writer.close()
            self.on_event(
                "info",
                "client_disconnected",
                address=address,
                bytes_to_client=client.info.bytes_out,
                bytes_from_client=client.info.bytes_in,
            )

    def may_write(self, host: str, local: bool = False) -> bool:
        return may_write(self.c, host, local)

    async def _serve(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        info: ClientInfo,
        host: str,
        local: bool = False,
    ) -> None:
        idle = self.c.timeout or None
        mapped: tuple[str, dict[int, int]] = ("", {})
        routed: tuple[str, dict[int, tuple[str, int]]] = ("", {})
        while True:
            head = await asyncio.wait_for(reader.readexactly(7), idle)
            tid, protocol, length, unit = struct.unpack(">HHHB", head)
            if protocol != 0 or not 2 <= length <= 254:
                raise ValueError("not Modbus TCP")
            pdu = await asyncio.wait_for(reader.readexactly(length - 1), BODY_TIMEOUT)
            info.bytes_in += len(head) + len(pdu)
            if mapped[0] != self.c.unit_map:  # changes without a restart
                mapped = (self.c.unit_map, parse_unit_map(self.c.unit_map))
            device_unit = mapped[1].get(unit, unit)
            if routed[0] != self.c.unit_routes:
                routed = (self.c.unit_routes, parse_routes(self.c.unit_routes))
            write = is_write(pdu)
            route = routed[1].get(unit) if self.may_route else None
            answer: bytes | None
            if route is not None:
                answer = await self._routed(route, pdu, info, host, local, write)
            elif write and (code := self.write_refusal(host, local, pdu)) is not None:
                self.stats.blocked += 1
                info.blocked += 1
                if code == EXC_FUNCTION:
                    self.on_event("warning", "write_blocked", address=info.address, function=pdu[0])
                elif code == EXC_ADDRESS:
                    span = write_span(pdu)
                    self.on_event(
                        "warning",
                        "write_blocked_register",
                        address=info.address,
                        function=pdu[0],
                        register=span[0] if span else "?",
                    )
                # EXC_VALUE: a write whose length does not fit its counts, never sent on
                answer = exception(pdu, code)
                self._log_write(info, unit, pdu, "outside" if code == EXC_ADDRESS else "blocked")
            else:
                answer = await self.request(device_unit, pdu, info)
                if write:
                    failed = answer is None or bool(answer[0] & 0x80)
                    self._log_write(info, unit, pdu, "failed" if failed else "written")

            if answer is None:
                continue
            frame = struct.pack(">HHHB", tid, 0, len(answer) + 1, unit) + answer
            writer.write(frame)
            await writer.drain()
            info.bytes_out += len(frame)

    def write_refusal(self, host: str, local: bool, pdu: bytes) -> int | None:
        return write_refusal(self.c, host, local, pdu)

    async def _routed(
        self,
        route: tuple[str, int],
        pdu: bytes,
        info: ClientInfo,
        host: str,
        local: bool,
        write: bool,
    ) -> bytes | None:
        """A unit that lives on another connection of the app: its proxy asks the device,
        in turn with its own clients; a write must pass both connections' rules."""
        target = self.router(route[0])
        self.stats.requests += 1
        if target is None:
            self.stats.failed += 1
            return exception(pdu, EXC_PATH)
        if write:
            code = self.write_refusal(host, local, pdu) or target.write_refusal(host, local, pdu)
            if code is not None:
                self.stats.blocked += 1
                info.blocked += 1
                self._log_write(
                    info, route[1], pdu, "outside" if code == EXC_ADDRESS else "blocked"
                )
                return exception(pdu, code)
        answer = await target.request(route[1], pdu, info)
        if answer is not None and not answer[0] & 0x80:
            self.stats.answered += 1
        elif answer is not None:
            self.stats.exceptions += 1
            self._log_exception(info, route[1], pdu, answer)
        if write:
            failed = answer is None or bool(answer[0] & 0x80)
            self._log_write(info, route[1], pdu, "failed" if failed else "written")
        return answer

    def _log_write(self, info: ClientInfo, unit: int, pdu: bytes, result: str) -> None:
        span = write_span(pdu)
        self.writes.append(
            {
                "ts": time.time(),
                "client": info.address,
                "unit": unit,
                "function": pdu[0],
                "address": span[0] if span else None,
                "count": span[1] if span else None,
                "values": written_values(pdu),
                "result": result,
            }
        )

    def _log_exception(self, info: ClientInfo, unit: int, pdu: bytes, answer: bytes) -> None:
        """Which request an exception answered, so a harmless "illegal data address" can be
        told from a wrong value or a failing device; the same one again only counts up."""
        code = answer[1] if len(answer) > 1 else 0
        span = request_span(pdu)
        key = (unit, pdu[0] if pdu else 0, code, span)
        now = time.time()
        entry = self.exception_log.pop(key, None) or {
            "first": now,
            "times": 0,
            "unit": unit,
            "function": key[1],
            "code": code,
            "name": EXCEPTIONS.get(code, ""),
            "address": span[0] if span else None,
            "count": span[1] if span else None,
        }
        entry.update(ts=now, client=info.address, times=entry["times"] + 1)
        self.exception_log[key] = entry  # to the end: the most recent
        while len(self.exception_log) > EXCEPTIONS_KEPT:
            del self.exception_log[next(iter(self.exception_log))]

    def _log_fault(self, f: _Fault, answered: bool) -> None:
        """What was asked, and whether a further attempt brought the answer."""
        probe = f.client is self._probe
        key = _request_key(f.unit, f.pdu)
        entry: dict[str, Any] = {
            "ts": f.at,
            "client": f.client.address,
            "unit": f.unit,
            "function": key[1],
            "address": key[2],
            "count": key[3],
            "error": f.error,
            "waited_ms": round(f.timeout * 1000),
            "attempts": f.attempts,
            "answered": answered,
            "fresh": f.fresh,
            "known": key in self._known,  # the same request was answered before or later
            "outage": False,  # one of several in a row: the unit or the device was away
        }
        self.fault_log.append(entry)
        if f.at >= self.stats.last_error_at:
            self._last_fault = entry
        if probe:
            return
        self.stats.missed += f.error == NO_ANSWER
        if answered:
            return
        streak = self.units.setdefault(f.unit, UnitStats()).streak
        if len(streak) < DOWN_AFTER:
            streak.append(entry)
        if self.reachable is False or len(streak) >= DOWN_AFTER:
            self._outage([*streak, entry])

    def _outage(self, faults: list[dict[str, Any]]) -> None:
        """The device or a unit was away: that is no pattern of timeouts to tune against."""
        for fault in faults:
            if not fault["outage"]:
                fault["outage"] = True
                self.stats.missed -= fault["error"] == NO_ANSWER

    def _answered(self, unit: int, pdu: bytes) -> None:
        key = _request_key(unit, pdu)
        if key in self._known:
            return
        if len(self._known) >= KNOWN_KEPT:
            del self._known[next(iter(self._known))]
        self._known[key] = None
        for fault in self.fault_log:
            if (fault["unit"], fault["function"], fault["address"], fault["count"]) == key:
                fault["known"] = True

    # state

    def disconnect_clients(self, keep: str | None = None) -> int:
        """Close every client's connection (they may connect again); keep: a host whose
        clients stay."""
        clients = [c for c in self.clients.values() if not keep or host_of(c.info.address) != keep]
        for client in clients:
            client.writer.close()
        return len(clients)

    def disconnect_host(self, host: str) -> int:
        """Close the connections of this host's clients."""
        clients = [c for c in self.clients.values() if plain_host(host_of(c.info.address)) == host]
        for client in clients:
            client.writer.close()
        return len(clients)

    def use(self, c: Connection) -> None:
        """Changed settings that need no restart."""
        if any(getattr(c, key) != getattr(self.c, key) for key in TUNING):
            s = self.stats
            s.tuned = {"at": time.time(), "requests": s.requests, "missed": s.missed}
        self.c = c

    def acknowledge(self, what: str) -> None:
        """Seen in the app: the trouble counters from 0 again, or the last error hidden
        until the next one."""
        s = self.stats
        if what == "counters":
            s.seen.update(
                {k: getattr(s, k) for k in (*PROBLEMS, "requests", "missed")},
                counters_at=time.time(),
            )
            for unit in self.units.values():  # the tables' "no answer" too
                unit.failed_seen = unit.failed
            for client in self.clients.values():
                client.info.failed_seen = client.info.failed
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
            "linked": any(path.link.is_open for path in self.paths),
            "links_open": sum(path.link.is_open for path in self.paths),
            "requests": s.requests,
            "answered": s.answered,
            "exceptions": s.exceptions,
            "timeouts": s.timeouts,
            "missed": s.missed,
            "errors": s.errors,
            "failed": s.failed,
            "blocked": s.blocked,
            "cached": s.cached,
            "shared": s.shared,
            "probes": s.probes,
            "units": [self.units[u].to_dict(u) for u in sorted(self.units)],
            "time_avg_ms": round(s.time_avg * 1000, 1),
            "time_max_ms": round(s.time_max * 1000, 1),
            "queue": self.scheduler.size,
            "queue_max": s.queue_max,
            "writes": list(self.writes)[-WRITES_SHOWN:],
            "exception_log": list(self.exception_log.values()),
            "fault_log": [{**f, "last": f is self._last_fault} for f in self.fault_log],
            "entity_values": dict(self.entity_values),
            "last_answer": s.last_answer or None,
            "last_error": s.last_error,
            "last_error_at": s.last_error_at or None,
            "seen": dict(s.seen),
            "tuned": dict(s.tuned),
        }


def _text(err: BaseException) -> str:
    if isinstance(err, TimeoutError):
        return "no answer"
    return str(err) or type(err).__name__


# what the app shows of a Modbus connection (kinds.py)


def loaded(c: Connection) -> dict[str, Any]:
    """The values of the "modbus_loaded" event at start."""
    return {
        "link": c.link.upper().replace("_", " over "),
        "target": c.upstream,
        "port": c.port,
        "max_clients": c.max_clients,
    }


def client_row(client: _Client) -> dict[str, Any]:
    info = client.info
    return {
        "address": info.address,
        "since": info.since,
        "bytes_to_client": info.bytes_out,
        "bytes_from_client": info.bytes_in,
        "requests": info.requests,
        "cached": info.cached,
        "blocked": info.blocked,
        "failed": info.failed,
        "failed_seen": info.failed_seen,
        "busy": round(info.busy, 3),
        "time_avg_ms": round(info.time_avg * 1000, 1),
        "wait_avg_ms": round(info.wait_avg * 1000, 1),
        "per_minute": info.per_minute(),
        "times": list(info.times),
        "queued": 0,
        "stuck": False,
    }


def _register_entity(entity: Callable[..., dict[str, Any]], e: RegisterEntity) -> dict[str, Any]:
    """A register's sensor; a text has no unit or class."""
    extra = {
        "unit_of_measurement": e.unit_of_measurement,
        "device_class": e.device_class,
        "state_class": None if e.is_text else e.state_class,
    }
    return entity(
        e.key,
        name=e.name,
        value_template=f"{{{{ value_json.{e.key} }}}}",
        **{k: v for k, v in extra.items() if v},
    )


def register_configs(
    prefix: str,
    c: Connection,
    entity: Callable[..., dict[str, Any]],
    *,
    statistics: bool = True,
) -> dict[str, dict[str, Any]]:
    """The register entities. statistics=False: without state_class, so Home Assistant keeps
    no long-term statistics of them (a test connection's recorded values)."""
    configs = {}
    for e in parse_entities(c.register_entities):
        config = _register_entity(entity, e)
        if not statistics:
            config.pop("state_class", None)
        configs[f"{prefix}/sensor/device_proxy_{c.id}/{e.key}/config"] = config
    return configs


def mqtt_entities(
    prefix: str, c: Connection, entity: Callable[..., dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    key = f"device_proxy_{c.id}"
    registers = register_configs(prefix, c, entity)
    return {
        **registers,
        f"{prefix}/binary_sensor/{key}/reachable/config": entity(
            "reachable",
            value_template="{{ 'ON' if value_json.reachable else 'OFF' }}",
            device_class="connectivity",
        ),
        f"{prefix}/sensor/{key}/requests/config": entity(
            "requests",
            value_template="{{ value_json.requests }}",
            state_class="total_increasing",
            icon="mdi:swap-horizontal",
        ),
        f"{prefix}/sensor/{key}/failed/config": entity(
            "failed",
            value_template="{{ value_json.failed }}",
            state_class="total_increasing",
            icon="mdi:alert-circle-outline",
            entity_category="diagnostic",
        ),
        f"{prefix}/sensor/{key}/answer_time/config": entity(
            "answer_time",
            value_template="{{ value_json.answer_time }}",
            unit_of_measurement="ms",
            device_class="duration",
            state_class="measurement",
            entity_category="diagnostic",
        ),
    }


def mqtt_state(state: dict[str, Any]) -> dict[str, Any]:
    """The entities' values from the proxy's state()."""
    return {
        "reachable": state["reachable"] is True,
        "requests": state["requests"],
        "failed": state["failed"],
        "answer_time": state["time_avg_ms"] if state["answered"] else None,
        **state.get("entity_values", {}),
    }
