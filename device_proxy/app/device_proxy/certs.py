"""TLS for network devices: the app's own certificate, /ssl, and remembered devices.

The app's certificate is made with the openssl program, once; after that only when asked to,
since every program has to trust a new one again. All that fails here raises CertError.
"""

from __future__ import annotations

import builtins
import hashlib
import ipaddress
import json
import logging
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .model import Connection

_LOGGER = logging.getLogger(__name__)

TLS_DIR = Path("/data/tls")  # the app's own certificate and its key
PINS_FILE = Path("/data/tls_pins.json")  # the remembered certificates of devices
SSL_DIR = Path("/ssl")  # Home Assistant's certificates, read only
OWN_CERT = "cert.pem"
OWN_KEY = "key.pem"
OWN_DAYS = 3650
OWN_NAMES = ("IP:127.0.0.1", "IP:172.30.32.1", "DNS:homeassistant.local")
ALPN = ["http/1.1"]  # HTTP/2 would make the trace unreadable
OPENSSL_TIMEOUT = 60.0
LOST = {"lost": True}  # in the pins file: there was a certificate, it went with a damaged file

_own_lock = threading.Lock()
_pins_lock = threading.Lock()


class CertError(Exception):
    """A certificate or the remembered ones cannot be used: the message says why."""


class DamagedError(CertError):
    """The remembered certificates were read and are not usable."""


@dataclass(frozen=True)
class Cert:
    fingerprint: str  # SHA-256, "AB:CD:…"
    not_after: float
    since: float  # when the app first saw it


def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).digest().hex(":").upper()


def describe(der: bytes, timeout: float = OPENSSL_TIMEOUT) -> Cert:
    args = ["x509", "-inform", "DER", "-noout", "-enddate"]
    out = _openssl(args, der, timeout).decode(errors="replace")
    try:
        not_after = ssl.cert_time_to_seconds(out.strip().removeprefix("notAfter="))
    except ValueError as err:
        raise CertError(f"openssl gave no end date: {out.strip()!r}") from err
    return Cert(fingerprint(der), float(not_after), time.time())


def device_context(c: Connection) -> ssl.SSLContext:
    """For the connection to the device; "pin" compares the certificate after the handshake."""
    if c.tls_verify == "verify":
        context = ssl.create_default_context()
    else:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    context.set_alpn_protocols(ALPN)
    return context


def _server_files(c: Connection) -> tuple[Path, Path]:
    if c.tls_cert == "ssl":
        return SSL_DIR / c.tls_ssl_cert, SSL_DIR / c.tls_ssl_key
    return TLS_DIR / OWN_CERT, TLS_DIR / OWN_KEY


def server_stamp(c: Connection) -> tuple[int | None, ...]:
    """Changes when the files of server_context() do: their modification times."""
    stamp: list[int | None] = []
    for path in _server_files(c):
        try:
            stamp.append(path.stat().st_mtime_ns)
        except OSError:
            stamp.append(None)
    return tuple(stamp)


def server_context(c: Connection, lan_ip: str | None, *, make: bool = True) -> ssl.SSLContext:
    """For the programs. Made anew each time, so renewed files in /ssl are used. Without make a
    missing certificate of the app is an error instead of a new one."""
    if c.tls_cert == "own" and make:
        cert, key = ensure_own(lan_ip)
    else:
        cert, key = _server_files(c)
        for path in (cert, key):
            if not path.is_file():
                raise CertError(f"{path} is missing")

    def no_password() -> str:
        # without this OpenSSL would ask on the terminal
        raise CertError(f"{key} is protected by a password")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert, key, password=no_password)
    except (OSError, ValueError) as err:  # ssl.SSLError is an OSError
        raise CertError(f"cannot use certificate {cert} with key {key}: {err}") from err
    context.set_alpn_protocols(ALPN)
    return context


def ensure_own(lan_ip: str | None) -> tuple[Path, Path]:
    """The app's certificate and key, made if there is none yet."""
    with _own_lock:
        cert, key = TLS_DIR / OWN_CERT, TLS_DIR / OWN_KEY
        try:
            if not _there(cert):
                _make_own(lan_ip)
            elif not _there(key):
                raise CertError(f"{key} is missing: make the certificate anew")
            else:
                key.chmod(0o600)
        except OSError as err:
            raise CertError(f"cannot keep the certificate in {TLS_DIR}: {err}") from err
        return cert, key


def _there(path: Path) -> bool:
    """Unlike Path.exists(), which says False for any error: a passing one must not replace the
    certificate every program trusts."""
    try:
        path.stat()
    except FileNotFoundError:
        return False
    return True


def regenerate_own(lan_ip: str | None) -> None:
    with _own_lock:
        try:
            _make_own(lan_ip)
        except OSError as err:
            raise CertError(f"cannot keep the certificate in {TLS_DIR}: {err}") from err


def _make_own(lan_ip: str | None) -> None:
    names = list(OWN_NAMES)
    try:
        lan = f"IP:{ipaddress.ip_address(lan_ip or '')}"
        if lan not in names:
            names.append(lan)
    except ValueError:
        pass  # no LAN address known
    TLS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    TLS_DIR.chmod(0o700)
    # openssl writes into a folder only the app can enter: the key is never open to others
    with tempfile.TemporaryDirectory(dir=TLS_DIR) as folder:
        cert, key = Path(folder, OWN_CERT), Path(folder, OWN_KEY)
        command = ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(OWN_DAYS)]
        command += ["-subj", "/CN=Device Proxy", "-keyout", str(key), "-out", str(cert)]
        # a certificate programs can trust by itself, also under strict checking
        for extension in (
            f"subjectAltName={','.join(names)}",
            "basicConstraints=critical,CA:TRUE",
            "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign",
            "extendedKeyUsage=serverAuth",
        ):
            command += ["-addext", extension]
        _openssl(command)
        key.chmod(0o600)
        # the key first: stopped between the two, a first certificate is just made again
        os.replace(key, TLS_DIR / OWN_KEY)
        os.replace(cert, TLS_DIR / OWN_CERT)


def _openssl(args: list[str], data: bytes = b"", timeout: float = OPENSSL_TIMEOUT) -> bytes:
    try:
        result = subprocess.run(
            ["openssl", *args], input=data, capture_output=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as err:
        raise CertError(f"openssl did not run: {err}") from err
    if result.returncode != 0:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        reason = " / ".join(lines[-3:]) or f"exit code {result.returncode}"
        raise CertError(f"openssl failed: {reason}")
    return result.stdout


class Pins:
    """The remembered certificate of each connection's device, with the address it was at.

    A damaged file is never treated as empty: that would trust whatever answers next.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path or PINS_FILE

    def get(self, connection_id: str, target: str) -> Cert | None:
        entry = self._load().get(connection_id)
        if entry is None or entry.get("target") != target:
            return None
        return Cert(entry["fingerprint"], float(entry["not_after"]), float(entry["since"]))

    def lost(self, connection_id: str) -> bool:
        """Was its certificate lost? Then the next one must not be taken without asking."""
        return self._load().get(connection_id) == LOST

    def set(self, connection_id: str, target: str, cert: Cert) -> None:
        with _pins_lock:
            entries = self._load()
            entries[connection_id] = {"target": target, **asdict(cert)}
            self._save(entries)

    def reset(self, lost: Iterable[str] = ()) -> None:
        """Replaces a damaged file, when the user asks to remember anew, and notes the
        connections whose certificates went with it. A file that is fine stays, and so does one
        that could not be read: that may pass."""
        with _pins_lock:
            try:
                self._load()
            except DamagedError as err:
                _LOGGER.warning("%s: kept as %s", err, self.path.with_suffix(".damaged"))
                try:
                    shutil.copyfile(self.path, self.path.with_suffix(".damaged"))
                except OSError as failed:
                    raise CertError(f"cannot replace {self.path}: {failed}") from failed
                self._save({connection_id: dict(LOST) for connection_id in lost})

    def prune(self, connection_ids: builtins.set[str]) -> None:  # set() is a method here
        """Forgets removed connections; a damaged file is left as it is."""
        with _pins_lock:
            try:
                entries = self._load()
                kept = {k: v for k, v in entries.items() if k in connection_ids}
                if len(kept) != len(entries):
                    self._save(kept)
            except CertError as err:
                _LOGGER.warning("%s", err)

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except OSError as err:
            raise CertError(f"cannot read {self.path}: {err}") from err
        except ValueError as err:
            raise DamagedError(f"cannot read {self.path}: {err}") from err
        if not isinstance(data, dict) or not all(_is_entry(v) for v in data.values()):
            raise DamagedError(f"cannot read {self.path}: not a list of certificates")
        return data

    def _save(self, entries: dict[str, dict[str, Any]]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(entries), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as err:
            raise CertError(f"cannot write {self.path}: {err}") from err


def _is_entry(value: object) -> bool:
    return value == LOST or (
        isinstance(value, dict)
        and all(isinstance(value.get(k), str) for k in ("target", "fingerprint"))
        and all(isinstance(value.get(k), int | float) for k in ("not_after", "since"))
    )
