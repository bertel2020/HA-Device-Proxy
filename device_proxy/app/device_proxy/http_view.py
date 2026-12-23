"""HTTP in the bytes a TCP forwarder (tcp.py) passes on, for display only: a line per request
and per answer, and passwords and tokens hidden in what the app shows. The bytes that are
forwarded and recorded stay as they are."""

from __future__ import annotations

import contextlib
import re
from collections import deque
from urllib.parse import urlsplit

HEAD_MAX = 16384  # bytes of a header block that are waited for
TARGET_MAX = 200
METHODS = (b"GET", b"HEAD", b"POST", b"PUT", b"PATCH", b"DELETE", b"OPTIONS", b"TRACE", b"CONNECT")
REQUEST = re.compile(rb"(%s) (\S+) HTTP/1\.[01]\r?\n" % b"|".join(METHODS))
STATUS = re.compile(rb"HTTP/1\.[01] (\d{3})[^\r\n]*\r?\n")
HEAD_END = re.compile(rb"\r?\n\r?\n")
# header lines whose value is a password or a session
SECRET_HEADER = re.compile(
    rb"(?im)^((?:proxy-)?authorization|cookie|set-cookie|x-[\w-]{0,40}auth[\w-]{0,40}"
    rb"|[\w-]{0,40}?(?:token|api-?key|secret)[\w-]{0,40}):([ \t]*)([^\r\n]*)"
)
# names under which an address, a form or JSON carries one
LONG_NAME = (
    rb"[\w.-]*(?:token|password|passwd|secret|api_?key|pwd|sessionid|session_id|auth)"
    rb"|pw|pass|sid|session"
)
# "key" and "pin" only in an address or a form: in JSON they mostly name something harmless
SECRET_NAME = rb"(?:" + LONG_NAME + rb"|key|pin)"
# name=value in an address or a form (at the start of a body too)
SECRET_PARAM = re.compile(rb"(?im)((?:^|[?&;])" + SECRET_NAME + rb"=)([^&\s#]+)")
# "name": "value" in JSON; the closing quote may still be to come
SECRET_JSON = re.compile(rb'(?i)("(?:' + LONG_NAME + rb')"\s*:\s*")((?:[^"\\\r\n]|\\.)+)')
# the same as a number, in JSON written into a JSON text, in an element of XML (FRITZ!Box,
# TR-064) and in a form that is itself URL encoded
SECRET_NUMBER = re.compile(rb'(?i)("(?:' + LONG_NAME + rb')"\s*:\s*)(-?\d[\d.eE+-]*)')
SECRET_NESTED = re.compile(rb'(?i)(\\"(?:' + LONG_NAME + rb')\\"\s*:\s*\\")((?:[^"\\\r\n]|\\\\)+)')
# the names of LONG_NAME with a bounded start: after "<" it may be any long run of letters
XML_NAME = (
    rb"(?:[\w.-]{0,60}?(?:token|password|passwd|secret|api_?key|pwd|sessionid|session_id|auth)"
    rb"|pw|pass|sid|session)"
)
SECRET_XML = re.compile(
    rb"(?i)(<(?:[\w-]{1,20}:)?" + XML_NAME + rb"(?:\s[^<>\r\n]{0,200})?>)([^<\r\n]+)"
)
SECRET_ENCODED = re.compile(
    rb"(?i)((?:^|[?&;=]|%26|%3F)(?:password|passwd|pwd|token|secret|api_?key|sid|pin)%3D)"
    rb'((?:(?!%26)[^&\s#"])+)'
)
# what follows the first line of a piece that starts inside a header block
HEADER_TAIL = re.compile(rb"(?:[\w-]+:[^\n]*\n)*(?:\r?\n|[\w-]+:[^\n]*\Z)")
# of a line that is not finished yet, this much of its start and end is kept
LINE_START, LINE_END = 200, 2000


# a password before the host of an address, and a key that is part of a path (Hue, webhooks)
SECRET_URL = re.compile(rb"(://)([^/\s?#\"']+)(?=@)")
SECRET_PATH = re.compile(rb"(/api/(?:webhook/)?)([A-Za-z0-9_-]{24,})")


def redact(data: bytes) -> bytes:
    """data with every password and token as asterisks, the same length. What is recognised:
    the headers above, the names in SECRET_NAME, a user and password in an address and a long
    key after /api/."""
    data = SECRET_HEADER.sub(lambda m: m[1] + b":" + m[2] + b"*" * len(m[3]), data)
    for pattern in (
        SECRET_PARAM,
        SECRET_JSON,
        SECRET_NUMBER,
        SECRET_NESTED,
        SECRET_XML,
        SECRET_ENCODED,
        SECRET_URL,
        SECRET_PATH,
    ):
        data = pattern.sub(lambda m: m[1] + b"*" * len(m[2]), data)
    return data


class Redactor:
    """redact() for the pieces of connections in the order they were read: a secret may be
    cut anywhere, so the unfinished line of each direction is looked at with what follows."""

    def __init__(self) -> None:
        self._lines: dict[tuple[str, str], bytes] = {}

    def __call__(self, direction: str, info: str, data: bytes, limit: int | None = None) -> bytes:
        """data redacted; with limit only that much of its start."""
        key = (info.rsplit(" · ", 1)[-1], direction)
        before = self._lines.get(key)
        self.note(direction, info, data)
        data = data[:limit]
        if before is None:
            return _first_piece(data)
        return redact(before + data)[len(before) :]

    def note(self, direction: str, info: str, data: bytes) -> None:
        """A piece that is not shown, but may be where the next one's secret begins."""
        key = (info.rsplit(" · ", 1)[-1], direction)
        end = data.rfind(b"\n")
        line = data[end + 1 :] if end >= 0 else self._lines.get(key, b"") + data
        if len(line) > LINE_START + LINE_END:
            line = line[:LINE_START] + line[-LINE_END:]
        self._lines[key] = line


TEXT_MAX = 4000  # characters of a chunk the app shows


def _first_piece(data: bytes) -> bytes:
    """redact() where nothing came before: a file or the lines kept may begin inside a header
    block, with the rest of a secret whose name is gone. Its first line is hidden whole."""
    end = data.find(b"\n")
    if end < 0 or data.startswith((*METHODS, b"HTTP/")) or not HEADER_TAIL.match(data, end + 1):
        return redact(data)
    line = data[:end].rstrip(b"\r")
    return b"*" * len(line) + redact(data)[len(line) :]


def shown(data: bytes) -> str | None:
    """A piece, already redacted, as text, or None when it is not text."""
    text = data[: TEXT_MAX * 4].decode("utf-8", "replace")
    cut = len(text) > TEXT_MAX or len(data) > TEXT_MAX * 4
    text = text[:TEXT_MAX]
    odd = sum(1 for c in text if c == "\ufffd" or (c < " " and c not in "\r\n\t"))
    if not text or odd * 10 > len(text):
        return None
    return text.replace("\r\n", "\n") + (" …" if cut else "")


def _header(head: bytes, name: bytes) -> str:
    match = re.search(rb"(?im)^%s:[ \t]*([^\r\n]*)" % name, head)
    return match[1].decode("latin-1").strip() if match else ""


def _length(head: bytes) -> int | None:
    """The Content-Length, None without a usable one."""
    value = _header(head, b"content-length")
    return int(value) if re.fullmatch("[0-9]{1,18}", value) else None


def size_text(size: int) -> str:
    return f"{size} B" if size < 1000 else f"{size / 1000:.1f} kB"


class Exchange:
    """The requests and answers of one connection, as far as their header blocks tell: where
    a body ends is known from Content-Length or the last chunk; otherwise the next request
    or status line is the next one."""

    def __init__(self) -> None:
        self.waiting: deque[tuple[str, float]] = deque(maxlen=32)  # method, when asked
        self.status = 0  # of the answer the last call of answer() described
        self.interim = False  # the last call of answer() ended with a 1xx
        self._request = bytearray()
        self._answer = bytearray()
        self._request_body = 0  # bytes of the body still to come
        self._answer_body = 0

    def request(self, data: bytes, now: float) -> str:
        """The line for what the client sent, "" when no request starts in it."""
        if self._request_body:
            taken = min(self._request_body, len(data))
            self._request_body -= taken
            data = data[taken:]
        if not self._request and not (data and _may_be(data)):
            return ""
        self._request += data
        lines = []
        while match := REQUEST.match(self._request):
            end = HEAD_END.search(self._request)
            if end is None:
                break
            head = bytes(self._request[: end.end()])
            method = match[1].decode()
            target = redact(match[2]).decode("latin-1")
            if target.startswith("http://"):
                with contextlib.suppress(ValueError):  # a broken address: shown as sent
                    parts = urlsplit(target)
                    target = parts.path + (f"?{parts.query}" if parts.query else "")
            lines.append(f"{method} {target[:TARGET_MAX]}")
            self.waiting.append((method, now))
            body = _length(head) or 0
            rest = len(self._request) - end.end()
            self._request_body = max(0, body - rest)
            del self._request[: end.end() + min(body, rest)]
        if len(self._request) > HEAD_MAX or (self._request and not _may_be(self._request)):
            self._request.clear()
        return ", ".join(lines)

    def answer(self, data: bytes, now: float) -> str:
        """The line for what the device sent ("200 · 34 ms · 1.2 kB"), "" when no answer
        starts in it."""
        self.status = 0
        self.interim = False
        if self._answer_body:
            taken = min(self._answer_body, len(data))
            self._answer_body -= taken
            data = data[taken:]
        if not self._answer and not data.startswith(b"HTTP/"[: len(data)]):
            return ""
        self._answer += data
        lines = []
        while match := STATUS.match(self._answer):
            end = HEAD_END.search(self._answer)
            if end is None:
                break
            head = bytes(self._answer[: end.end()])
            status = int(match[1])
            self.interim = 100 <= status < 200 and status != 101
            if self.interim:  # "go on", early hints: the answer comes after it
                del self._answer[: end.end()]
                continue
            method, asked = self.waiting.popleft() if self.waiting else ("", 0.0)
            parts = [str(status)]
            if asked:
                parts.append(f"{round((now - asked) * 1000)} ms")
            length = _length(head)
            bodiless = method == "HEAD" or status in (101, 204, 304)
            body = 0 if bodiless else length or 0
            if length is not None and not bodiless:
                parts.append(size_text(body))
            elif _header(head, b"transfer-encoding").lower() == "chunked":
                parts.append("chunked")
            if encoding := _header(head, b"content-encoding"):
                parts.append(encoding)
            lines.append(" · ".join(parts))
            self.status = max(self.status, status)
            rest = len(self._answer) - end.end()
            self._answer_body = max(0, body - rest)
            del self._answer[: end.end() + min(body, rest)]
        if len(self._answer) > HEAD_MAX or not self._answer.startswith(
            b"HTTP/"[: len(self._answer)]
        ):
            self._answer.clear()
        return ", ".join(lines)


def _may_be(data: bytes | bytearray) -> bool:
    """Can this still become a request line and its headers?"""
    return any(data.startswith(m[: len(data)]) for m in METHODS)
