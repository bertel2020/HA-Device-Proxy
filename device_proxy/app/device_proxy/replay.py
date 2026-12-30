"""A recording as a device: a Modbus TCP server that answers from what a device once said,
to look into a fault without the hardware, or to try a client while the real device runs on.

Each request (unit and PDU) gets its recorded answers in their order, then from the start
again. Nothing reaches a device: a write is only acknowledged."""

from __future__ import annotations

import asyncio
import contextlib
import struct
import time
from collections.abc import Callable
from typing import Any

from .clients import plain_host
from .exchanges import Exchange
from .modbus import EXC_ADDRESS, EXC_FUNCTION, EXC_TARGET, exception, is_write
from .model import peer_allowed

HOUR = 3600.0  # s after which a playback ends by itself: nobody should forget an open port
MAX_CLIENTS = 10
DELAY_MAX = 10.0  # s a recorded answer time is kept at most


class Replay:
    def __init__(
        self, exchanges: list[Exchange], *, faults: bool, unit_map: dict[int, int] | None = None
    ) -> None:
        """faults: keep the device's answer times and leave unanswered what it did.
        unit_map: the connection's, from a client's unit to the device's, which is recorded."""
        self.faults = faults
        self.unit_map = unit_map or {}
        self._answers: dict[tuple[int, bytes], list[Exchange]] = {}
        for x in exchanges:
            if x.answer is None and not faults:
                continue
            self._answers.setdefault((x.unit, x.pdu), []).append(x)
        self.units = sorted({unit for unit, _ in self._answers})
        self._next: dict[tuple[int, bytes], int] = {}
        self.file = ""
        self.port = 0
        self.since = 0.0
        self.requests = 0
        self.unknown = 0  # requests the recording has no answer for
        self.on_end: Callable[[], None] = lambda: None
        self.refuse: Callable[[str, str], bool] = lambda _host, _name: False  # blocked hosts
        self._server: asyncio.Server | None = None
        self._clients: set[asyncio.StreamWriter] = set()
        self._timer: asyncio.TimerHandle | None = None
        self._listen = "local"

    @property
    def known(self) -> int:
        return len(self._answers)

    def has(self, unit: int, pdu: bytes) -> bool:
        return (unit, pdu) in self._answers

    def answer(self, unit: int, pdu: bytes) -> tuple[bytes | None, float]:
        """(the answer's PDU or None for silence, seconds to wait before it)."""
        self.requests += 1
        unit = self.unit_map.get(unit, unit)
        recorded = self._answers.get((unit, pdu))
        if recorded:
            at = self._next.get((unit, pdu), 0)
            self._next[unit, pdu] = (at + 1) % len(recorded)
            x = recorded[at]
            delay = min((x.ms or 0.0) / 1000, DELAY_MAX) if self.faults else 0.0
            return x.answer, delay
        self.unknown += 1
        if unit not in self.units:
            return exception(pdu, EXC_TARGET), 0.0
        if pdu[0] in (5, 6) and len(pdu) >= 5:
            return pdu[:5], 0.0  # the echo a device answers a write with
        if pdu[0] in (15, 16) and len(pdu) >= 5:
            return pdu[:5], 0.0
        return exception(pdu, EXC_FUNCTION if is_write(pdu) else EXC_ADDRESS), 0.0

    async def start(self, port: int, listen: str = "local", lasts: float = HOUR) -> None:
        """listen: who may connect, as for the connections. Raises OSError when the port
        cannot be opened."""
        self._listen = listen
        host = "127.0.0.1" if listen == "local" else None
        self._server = await asyncio.start_server(self._client, host, port, reuse_address=True)
        self.port, self.since = port, time.time()
        self._timer = asyncio.get_running_loop().call_later(
            lasts, lambda: self.on_end()
        )  # set later

    async def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        if self._server is None:
            return
        server, self._server = self._server, None
        server.close()
        for writer in list(self._clients):
            writer.transport.abort()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(server.wait_closed(), 2)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer, sock = writer.get_extra_info("peername"), writer.get_extra_info("sockname")
        if (
            len(self._clients) >= MAX_CLIENTS
            or not peer_allowed("", self._listen, peer, sock)
            or self.refuse(str(peer[0]), "playback")
        ):
            writer.close()
            return
        self._clients.add(writer)
        try:
            while True:
                head = await reader.readexactly(7)
                tid, protocol, length, unit = struct.unpack(">HHHB", head)
                if protocol != 0 or not 2 <= length <= 254:
                    break  # not Modbus TCP
                pdu = await reader.readexactly(length - 1)
                answer, delay = self.answer(unit, pdu)
                if delay:
                    await asyncio.sleep(delay)
                if answer is None:
                    continue
                writer.write(struct.pack(">HHHB", tid, 0, len(answer) + 1, unit) + answer)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._clients.discard(writer)
            writer.close()

    def disconnect_host(self, host: str) -> None:
        for writer in list(self._clients):
            peer = writer.get_extra_info("peername")
            if peer and plain_host(str(peer[0])) == host:
                writer.transport.abort()

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "port": self.port,
            "faults": self.faults,
            "since": self.since,
            "units": self.units,
            "known": self.known,
            "requests": self.requests,
            "unknown": self.unknown,
            "clients": len(self._clients),
        }
