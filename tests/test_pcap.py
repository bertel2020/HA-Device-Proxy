import struct

from device_proxy.listen import ListenProxy
from device_proxy.modbus import ClientInfo, crc16
from device_proxy.pcap import _checksum, pcap
from device_proxy.traceview import Entry

STAMP = "2026-12-21 10:00:00.250"


def _packets(data: bytes) -> list[bytes]:
    assert struct.unpack("<I", data[:4])[0] == 0xA1B2C3D4
    out, at = [], 24
    while at < len(data):
        length = struct.unpack("<I", data[at + 8 : at + 12])[0]
        out.append(data[at + 16 : at + 16 + length])
        at += 16 + length
    return out


def _frame(kind: str, data: bytes, address: str = "192.168.1.5:5000") -> Entry:
    return Entry(STAMP, kind, hex=data.hex(" ").upper(), info=f"unit 1 · FC03 · {address}")


def test_tcp_and_rtu_frames_become_modbus_tcp_packets() -> None:
    request = bytes.fromhex("000100000006010300640002")
    rtu = bytes.fromhex("010300640002")
    rtu += crc16(rtu).to_bytes(2, "little")
    data = pcap([_frame("tx", request), _frame("rx", rtu), _frame("rx", b"\x01\x02\x03")])
    assert data is not None
    first, second = _packets(data)  # the broken one is left out
    assert first[40:] == request
    assert first[12:16] == bytes([192, 168, 1, 5]) and first[22:24] == (502).to_bytes(2, "big")
    assert second[40:46] == bytes.fromhex("000000000006")  # an MBAP head instead of the CRC
    for packet in (first, second):
        assert _checksum(packet[:20]) == 0
        pseudo = packet[12:20] + struct.pack(">BBH", 0, 6, len(packet) - 20)
        assert _checksum(pseudo + packet[20:]) == 0
    # the answer acknowledges what the request sent
    assert struct.unpack(">I", second[28:32])[0] == 1 + len(request)


def test_ipv6_and_a_file_without_modbus() -> None:
    request = bytes.fromhex("000100000006010300640002")
    data = pcap([_frame("tx", request, "[fd00::7]:40000")])
    assert data is not None
    assert _packets(data)[0][0] >> 4 == 6
    assert pcap([_frame("rx", b"\x1b\x1b\x1b\x1b")]) is None


def test_requests_per_minute_and_answer_times() -> None:
    client = ClientInfo("192.168.1.5:5000", 0)
    client.count()
    client.count()
    client.recent.appendleft([0, 50])  # long ago
    client.count()
    assert (client.requests, client.per_minute()) == (3, 3)
    for took in (0.005, 0.01, 0.2, 5):
        client.took(took)
    assert client.times == [2, 0, 0, 1, 0, 1]


def test_a_read_that_looks_like_a_modbus_tcp_head_is_rtu() -> None:
    read = bytes.fromhex("010300000002c40b")  # two registers at address 0
    data = pcap([_frame("tx", read)])
    assert data is not None
    assert _packets(data)[0][40:] == bytes.fromhex("000100000006010300000002")


def test_listening_tells_requests_from_answers() -> None:
    proxy = ListenProxy.__new__(ListenProxy)
    proxy._asked = None

    def frame(text: str) -> bytes:
        data = bytes.fromhex(text)
        return data + crc16(data).to_bytes(2, "little")

    write = frame("010600000002")  # request and answer look the same
    assert [proxy._is_request(write), proxy._is_request(write)] == [True, False]
    assert proxy._is_request(frame("010100000018"))
    assert not proxy._is_request(frame("010103aabbcc"))  # an answer of eight bytes
    assert proxy._is_request(frame("01100000000102002a"))
    assert not proxy._is_request(frame("011000000001"))
    # a repeat is no answer: a read at 0x0300 looks like one, a broadcast has none
    read = frame("010303000001")
    assert [proxy._is_request(read), proxy._is_request(read)] == [True, True]
    every = frame("000600000002")
    assert [proxy._is_request(every), proxy._is_request(every)] == [True, True]
    assert proxy._is_request(write)
    proxy._asked = (write, proxy._asked[1] - 0.3)  # the master waited, then wrote again
    assert proxy._is_request(write)


def test_a_file_from_before_and_after_the_link_was_changed() -> None:
    request = bytes.fromhex("000100000006010300640002")
    rtu = bytes.fromhex("010300640002")
    rtu += crc16(rtu).to_bytes(2, "little")
    data = pcap([_frame("tx", request), _frame("tx", rtu)])
    assert data is not None
    first, second = _packets(data)
    assert first[40:] == request and second[46:] == rtu[:-2]
