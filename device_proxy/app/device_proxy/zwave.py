"""Readable lines for a Z-Wave stick's Serial API, for the live view and recorded files.

Only for showing: the recording keeps the bytes. A frame may arrive in pieces, so the bytes
are put together per direction, and the line stands at the piece that completes the frame.
Node ids are one byte, or two on sticks switched to Long Range numbering. Which of the two is
told by the switch itself or, when that is not among the bytes, by a node field starting with 0:
there is no node 0."""

from __future__ import annotations

SOF, ACK, NAK, CAN = 0x01, 0x06, 0x15, 0x18
SINGLE = {ACK: "ACK", NAK: "NAK", CAN: "CAN cancelled"}
GAP = 2.0  # s after which the start of a frame is given up (ser2net's stamps are whole seconds)

FUNCTIONS = {
    0x02: "GetInitData",
    0x03: "ApplNodeInformation",
    0x04: "ApplicationCommand",
    0x05: "GetControllerCapabilities",
    0x06: "SetTimeouts",
    0x07: "GetCapabilities",
    0x08: "SoftReset",
    0x0A: "SerialApiStarted",
    0x0B: "SerialApiSetup",
    0x13: "SendData",
    0x14: "SendDataMulti",
    0x15: "GetVersion",
    0x16: "SendDataAbort",
    0x1C: "GetRandom",
    0x20: "MemoryGetId",
    0x41: "GetNodeProtocolInfo",
    0x42: "SetDefault",
    0x46: "AssignReturnRoute",
    0x47: "DeleteReturnRoute",
    0x48: "RequestNodeNeighborUpdate",
    0x49: "ApplicationUpdate",
    0x4A: "AddNodeToNetwork",
    0x4B: "RemoveNodeFromNetwork",
    0x50: "SetLearnMode",
    0x51: "AssignSucReturnRoute",
    0x54: "SetSucNodeId",
    0x56: "GetSucNodeId",
    0x60: "RequestNodeInfo",
    0x61: "RemoveFailedNode",
    0x62: "IsFailedNode",
    0x63: "ReplaceFailedNode",
    0x80: "GetRoutingInfo",
    0xA8: "ApplicationCommand",
    0xA9: "SendData",
}
# functions whose request from the host begins with the node it is about
ABOUT_A_NODE = (0x41, 0x46, 0x47, 0x48, 0x51, 0x60, 0x61, 0x62, 0x63, 0x80)
COMMAND_CLASSES = {
    0x20: "Basic",
    0x22: "Application Status",
    0x25: "Binary Switch",
    0x26: "Multilevel Switch",
    0x30: "Binary Sensor",
    0x31: "Multilevel Sensor",
    0x32: "Meter",
    0x33: "Color Switch",
    0x40: "Thermostat Mode",
    0x43: "Thermostat Setpoint",
    0x55: "Transport Service",
    0x59: "Association Group Info",
    0x5A: "Device Reset Locally",
    0x5B: "Central Scene",
    0x5E: "Z-Wave Plus Info",
    0x60: "Multi Channel",
    0x62: "Door Lock",
    0x6C: "Supervision",
    0x70: "Configuration",
    0x71: "Notification",
    0x72: "Manufacturer Specific",
    0x73: "Powerlevel",
    0x75: "Protection",
    0x7A: "Firmware Update",
    0x80: "Battery",
    0x84: "Wake Up",
    0x85: "Association",
    0x86: "Version",
    0x8E: "Multi Channel Association",
    0x98: "Security",
    0x9F: "Security 2",
}
TRANSMIT = {0: "ok", 1: "no ACK", 2: "failed", 3: "failed, network busy", 4: "no route"}


def checksum(body: bytes | bytearray) -> int:
    """Over everything between SOF and the checksum (length, type, function, data)."""
    result = 0xFF
    for byte in body:
        result ^= byte
    return result


def _command(data: bytes) -> str:
    """ "Binary Switch 0x03" from a command class and its command."""
    if not data:
        return ""
    name = COMMAND_CLASSES.get(data[0], f"class 0x{data[0]:02X}")
    return f"{name} 0x{data[1]:02X}" if len(data) > 1 else name


def numbering(function: int, data: bytes, *, from_stick: bool) -> int:
    """What a frame tells about the length of node ids: 1, 2 or 0 for nothing."""
    if function == 0x0B and not from_stick and data[:1] == b"\x80" and len(data) >= 2:
        return 2 if data[1] == 2 else 1  # SetNodeIDType
    at = None  # where a node field starts
    if function in (0x04, 0xA8) and from_stick:
        at = 1
    elif (function in (0x13, 0xA9) or function in ABOUT_A_NODE) and not from_stick:
        at = 0
    return 2 if at is not None and len(data) > at + 1 and data[at] == 0 else 0


def describe(kind: int, function: int, data: bytes, *, from_stick: bool, width: int = 1) -> str:
    """One line on a data frame (kind: 0 request, 1 response; width: bytes of a node id)."""
    name = FUNCTIONS.get(function, f"function 0x{function:02X}")
    parts = [name, "response" if kind == 1 else ""]

    def node(at: int) -> str:
        number = int.from_bytes(data[at : at + width], "big")
        return f"node {number}" if number else ""

    def command(at: int) -> str:
        """The command whose length is at data[at]."""
        return _command(data[at + 1 : at + 1 + data[at]])

    if function == 0x04 and from_stick and len(data) > 1 + width:
        parts = [name, node(1), command(1 + width)]
    elif function == 0xA8 and from_stick and len(data) > 1 + 2 * width:
        parts = [name, node(1 + width), command(1 + 2 * width)]
    elif function in (0x13, 0xA9):
        skip = width if function == 0xA9 else 0  # the bridge names the sending node first
        if not from_stick and len(data) > skip + width:
            parts = [name, node(skip), command(skip + width)]
        elif kind == 1 and data:
            parts = [name, "accepted" if data[0] else "failed: not accepted"]
        elif len(data) >= 2:  # the callback once it went over the air
            parts = [name, "sent", TRANSMIT.get(data[1], f"status {data[1]}")]
    elif function == 0x49 and from_stick and len(data) > width:
        parts = [name, node(1), f"status 0x{data[0]:02X}"]
    elif function in ABOUT_A_NODE and not from_stick and len(data) >= width:
        parts = [name, node(0)]
    return " · ".join(p for p in parts if p)


# a frame found in the bytes (kind, function, data), or the word for what stood there
_Found = str | tuple[int, int, bytes]


class _Stream:
    def __init__(self) -> None:
        self.buffer = bytearray()
        self.last = 0.0
        self.synced = True  # False while looking for the next frame: single bytes mean nothing

    def _length(self, at: int) -> int:
        """Of the whole frame starting at a SOF: 0 when it cannot be one, -1 when its first
        bytes are still to come."""
        head = self.buffer[at + 1 : at + 3]
        if (head and head[0] < 3) or (len(head) > 1 and head[1] > 1):
            return 0
        return head[0] + 2 if len(head) > 1 else -1

    def _whole(self, at: int) -> bool:
        length = self._length(at)
        if length <= 0 or len(self.buffer) < at + length:
            return False
        return checksum(self.buffer[at + 1 : at + length - 1]) == self.buffer[at + length - 1]

    def feed(self, ts: float, data: bytes) -> list[_Found]:
        if ts - self.last > GAP:
            self.buffer.clear()
            self.synced = True
        self.last = ts
        self.buffer += data
        found: list[_Found] = []
        while self.buffer:
            first = self.buffer[0]
            if first != SOF:
                if first in SINGLE and self.synced:
                    found.append(SINGLE[first])
                else:
                    self.synced = False  # noise, or the middle of a frame
                del self.buffer[0]
                continue
            length = self._length(0)
            if length == 0:
                self.synced = False
                del self.buffer[0]
            elif length < 0 or len(self.buffer) < length:
                # a 0x01 among other bytes must not hold back the frames after it
                later = next(
                    (
                        i
                        for i in range(1, len(self.buffer))
                        if self.buffer[i] == SOF and self._whole(i)
                    ),
                    0,
                )
                if not later:
                    break  # the rest is still to come
                del self.buffer[:later]
            elif self._whole(0):
                found.append((self.buffer[2], self.buffer[3], bytes(self.buffer[4 : length - 1])))
                del self.buffer[:length]
                self.synced = True
            else:
                if self.synced:
                    found.append("bad checksum")
                self.synced = False
                del self.buffer[0]
        return found


def annotate(chunks: list[tuple[float, str, bytes]]) -> list[str]:
    """A line for each (time, "rx" from the stick or "tx" to it, bytes), "" where no frame
    ends."""
    streams = {"rx": _Stream(), "tx": _Stream()}
    found = [
        (direction == "rx", streams[direction].feed(ts, data) if direction in streams else [])
        for ts, direction, data in chunks
    ]
    # first how long node ids are (the last word on it counts), then the lines
    width = 1
    for from_stick, frames in found:
        for f in frames:
            if not isinstance(f, str):
                width = numbering(f[1], f[2], from_stick=from_stick) or width
    return [
        "; ".join(
            f if isinstance(f, str) else describe(*f, from_stick=from_stick, width=width)
            for f in frames
        )
        for from_stick, frames in found
    ]
