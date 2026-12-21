"""HTTP in the bytes a TCP forwarder (tcp.py) passes on, for display only: a line per request
and per answer, and passwords and tokens hidden in what the app shows. The bytes that are
forwarded and recorded stay as they are."""

from __future__ import annotations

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
    rb"(?im)^((?:proxy-)?authorization|cookie|set-cookie|x-api-key|x-auth-token):"
    rb"([ \t]*)([^\r\n]*)"
)
# parameters of the address that are one
SECRET_PARAM = re.compile(
    rb"(?i)([?&](?:[\w-]*(?:token|password|passwd|secret|apikey|api_key|auth)|key|pw|sid)=)"
    rb"([^&\s#]+)"
)


def redact(data: bytes) -> bytes:
    """data with every password and token as asterisks, the same length."""
    data = SECRET_HEADER.sub(lambda m: m[1] + b":" + m[2] + b"*" * len(m[3]), data)
    return SECRET_PARAM.sub(lambda m: m[1] + b"*" * len(m[2]), data)


TEXT_MAX = 4000  # characters of a chunk the app shows


def shown(data: bytes) -> str | None:
    """A chunk as text with its secrets hidden, or None when it is not text."""
    text = redact(data).decode("utf-8", "replace")
    odd = sum(1 for c in text if c == "\ufffd" or (c < " " and c not in "\r\n\t"))
    if not text or odd * 10 > len(text):
        return None
    text = text.replace("\r\n", "\n")
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX] + " …"


def _header(head: bytes, name: bytes) -> str:
    match = re.search(rb"(?im)^%s:[ \t]*([^\r\n]*)" % name, head)
    return match[1].decode("latin-1").strip() if match else ""


def size_text(size: int) -> str:
    return f"{size} B" if size < 1000 else f"{size / 1000:.1f} kB"


class Exchange:
    """The requests and answers of one connection, as far as their header blocks tell: where
    a body ends is known from Content-Length or the last chunk; otherwise the next request
    or status line is the next one."""

    def __init__(self) -> None:
        self.waiting: deque[tuple[str, float]] = deque(maxlen=32)  # method, when asked
        self.status = 0  # of the answer the last call of answer() described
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
        if not self._request and not data.startswith(METHODS):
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
                parts = urlsplit(target)
                target = parts.path + (f"?{parts.query}" if parts.query else "")
            lines.append(f"{method} {target[:TARGET_MAX]}")
            self.waiting.append((method, now))
            length = _header(head, b"content-length")
            body = int(length) if length.isdigit() else 0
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
            if status == 100:  # "go on": the answer comes after it
                del self._answer[: end.end()]
                continue
            method, asked = self.waiting.popleft() if self.waiting else ("", 0.0)
            parts = [str(status)]
            if asked:
                parts.append(f"{round((now - asked) * 1000)} ms")
            length = _header(head, b"content-length")
            bodiless = method == "HEAD" or status in (204, 304)
            body = int(length) if length.isdigit() and not bodiless else 0
            if length.isdigit() and not bodiless:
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


def _may_be(data: bytearray) -> bool:
    """Can this still become a request line and its headers?"""
    return any(data.startswith(m[: len(data)]) for m in METHODS)
