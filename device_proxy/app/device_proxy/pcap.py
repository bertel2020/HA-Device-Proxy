"""The Modbus frames of a recorded file as a pcap file, for Wireshark.

A recording holds what went between the app and the device, each frame with the client that
caused it. It is written as Modbus TCP (RTU frames get an MBAP head instead of their CRC) in
made-up IP and TCP packets: from the client's address to a stand-in for the device on port 502,
so Wireshark reads it as Modbus and tells the clients apart."""

from __future__ import annotations

import ipaddress
import re
import struct
from dataclasses import dataclass

from .modbus import crc16
from .traceview import Entry, seconds

PORT = 502
RAW_IP = 101  # link type: a packet starts with its IP header
ADDRESS = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-fA-F:.%\w]+\]):(\d{1,5})\b")


@dataclass
class _Stream:
    sent: int = 1  # next sequence number of the client's side ...
    received: int = 1  # ... and of the device's
    tid: int = 0  # the last request's, for RTU answers


def _checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f">{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return int(~total & 0xFFFF)


def _mbap(data: bytes, stream: _Stream, request: bool) -> bytes | None:
    """The frame as Modbus TCP; None for one that is neither (a broken answer).

    Each frame is read by its shape, not by the connection's link: a file may hold what went
    over it before the link was changed. An RTU read of two registers at address 0 looks like a
    Modbus TCP head, so a valid CRC counts first (a TCP frame has one by chance 1 in 65536)."""
    rtu = len(data) >= 4 and crc16(data[:-2]) == int.from_bytes(data[-2:], "little")
    length = int.from_bytes(data[4:6], "big")
    tcp = len(data) >= 8 and data[2:4] == b"\0\0" and length == len(data) - 6
    if not rtu:
        return data if tcp else None
    if request:
        stream.tid = (stream.tid + 1) & 0xFFFF
    return struct.pack(">HHH", stream.tid, 0, len(data) - 2) + data[:-2]


def _packet(
    source: bytes, target: bytes, ports: tuple[int, int], seq: int, ack: int, data: bytes
) -> bytes:
    tcp = struct.pack(">HHIIBBHHH", *ports, seq, ack, 5 << 4, 0x18, 65535, 0, 0) + data
    if len(source) == 4:
        pseudo = source + target + struct.pack(">BBH", 0, 6, len(tcp))
    else:
        pseudo = source + target + struct.pack(">IxxxB", len(tcp), 6)
    tcp = tcp[:16] + struct.pack(">H", _checksum(pseudo + tcp)) + tcp[18:]
    if len(source) == 4:
        head = (
            struct.pack(">BBHHHBBH", 0x45, 0, 20 + len(tcp), 0, 0x4000, 64, 6, 0) + source + target
        )
        return head[:10] + struct.pack(">H", _checksum(head)) + head[12:] + tcp
    return struct.pack(">IHBB", 6 << 28, len(tcp), 6, 64) + source + target + tcp


def _endpoints(info: str) -> tuple[bytes, int, bytes]:
    """The client's address and port and the stand-in for the device, of the same family."""
    found = ADDRESS.findall(info)
    host, port = found[-1] if found else ("10.0.0.2", "1")  # the app's own requests
    try:
        address = ipaddress.ip_address(host.strip("[]").split("%")[0])
    except ValueError:
        address = ipaddress.ip_address("10.0.0.2")
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    device = "10.0.0.1" if address.version == 4 else "fd00::1"
    return address.packed, int(port) & 0xFFFF, ipaddress.ip_address(device).packed


def pcap(entries: list[Entry], stream_port: int = 0) -> bytes | None:
    """None when the lines hold no Modbus frame.

    stream_port: the device's port of a TCP forwarder's recording, whose bytes go as they are."""
    device_port = stream_port or PORT
    out = [struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, RAW_IP)]
    streams: dict[tuple[bytes, int], _Stream] = {}
    epochs: dict[str, int] = {}  # a second's epoch: working it out per frame is slow
    for e in entries:
        if e.kind not in ("rx", "tx") or not e.hex:
            continue
        client, port, device = _endpoints(e.info)
        stream = streams.setdefault((client, port), _Stream())
        request = e.kind == "tx"
        frame: bytes | None = bytes.fromhex(e.hex.replace(" ", ""))
        if not stream_port:
            frame = _mbap(bytes.fromhex(e.hex.replace(" ", "")), stream, request)
        if frame is None:
            continue
        if request:
            packet = _packet(
                client, device, (port, device_port), stream.sent, stream.received, frame
            )
            stream.sent = (stream.sent + len(frame)) & 0xFFFFFFFF
        else:
            packet = _packet(
                device, client, (device_port, port), stream.received, stream.sent, frame
            )
            stream.received = (stream.received + len(frame)) & 0xFFFFFFFF
        second = e.stamp[:19]
        if second not in epochs:
            epochs[second] = int(seconds(f"{second}.000"))
        micro = int(e.stamp[20:23]) * 1000
        out.append(struct.pack("<IIII", epochs[second], micro, len(packet), len(packet)) + packet)
    return b"".join(out) if len(out) > 1 else None
