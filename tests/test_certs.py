"""Certificates: the app's own one, the ones in /ssl, and the remembered ones of devices."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import ssl
import stat
import subprocess
import time
from pathlib import Path

import pytest

from device_proxy import certs
from device_proxy.certs import Cert, CertError, Pins
from device_proxy.model import Connection

LAN_IP = "192.168.7.20"


@pytest.fixture(autouse=True)
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(certs, "TLS_DIR", tmp_path / "tls")
    monkeypatch.setattr(certs, "PINS_FILE", tmp_path / "tls_pins.json")
    monkeypatch.setattr(certs, "SSL_DIR", tmp_path / "ssl")
    (tmp_path / "ssl").mkdir()
    return tmp_path


def connection(**values: object) -> Connection:
    return Connection(name="heater", device="", port=4000, kind="tcp", **values)  # type: ignore[arg-type]


def der(cert: Path) -> bytes:
    return ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii"))


def pair(folder: Path, cert_name: str, key_name: str) -> None:
    """A certificate and key made for a test, as somebody's /ssl would have them."""
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
        + ["-subj", "/CN=test", "-keyout", str(folder / key_name), "-out", str(folder / cert_name)],
        check=True,
        capture_output=True,
    )


async def handshake(server: ssl.SSLContext, client: ssl.SSLContext, name: str) -> str | None:
    """Connects the two over loopback: the protocol agreed on."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"ok")
        writer.close()

    listener = await asyncio.start_server(serve, "127.0.0.1", 0, ssl=server)
    try:
        port = listener.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=client, server_hostname=name
        )
        assert await reader.read() == b"ok"
        protocol: str | None = writer.get_extra_info("ssl_object").selected_alpn_protocol()
        writer.close()
        return protocol
    finally:
        listener.close()


# the app's own certificate


def test_own_certificate_names_lifetime_and_key_rights(dirs: Path) -> None:
    cert, key = certs.ensure_own(LAN_IP)
    assert cert.parent == key.parent == dirs / "tls"
    names = subprocess.run(
        ["openssl", "x509", "-in", str(cert), "-noout", "-ext", "subjectAltName"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for name in ("127.0.0.1", "172.30.32.1", "DNS:homeassistant.local", LAN_IP):
        assert name in names
    assert certs.describe(der(cert)).not_after - time.time() >= 3649 * 86400
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert sorted(p.name for p in (dirs / "tls").iterdir()) == sorted([cert.name, key.name])


@pytest.mark.parametrize("lan_ip", [None, "", "not an address", "127.0.0.1"])
def test_own_certificate_without_a_usable_lan_address(lan_ip: str | None) -> None:
    cert, _ = certs.ensure_own(lan_ip)
    assert cert.is_file()


def test_key_is_never_readable_by_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever openssl and the umask do: the key is only ever in a folder of the app's own."""
    seen: list[int] = []
    run = subprocess.run

    def watch(command: list[str], **kwargs: object) -> object:
        result = run(command, **kwargs)  # type: ignore[call-overload]
        if "-keyout" in command:
            key = Path(command[command.index("-keyout") + 1])
            seen.append(stat.S_IMODE(key.parent.stat().st_mode))
        return result

    monkeypatch.setattr(certs.subprocess, "run", watch)
    old = os.umask(0)
    try:
        _, key = certs.ensure_own(None)
    finally:
        os.umask(old)
    assert seen == [0o700]
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(key.parent.stat().st_mode) == 0o700


def test_own_certificate_is_kept_until_regenerated() -> None:
    cert, key = certs.ensure_own(LAN_IP)
    first = certs.describe(der(cert)).fingerprint
    key.chmod(0o644)  # as a restored file might be
    certs.ensure_own("192.168.9.9")
    assert certs.describe(der(cert)).fingerprint == first
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    certs.regenerate_own(LAN_IP)
    assert certs.describe(der(cert)).fingerprint != first
    assert stat.S_IMODE(key.stat().st_mode) == 0o600


def test_certificate_without_its_key_is_not_replaced_unasked() -> None:
    cert, key = certs.ensure_own(None)
    before = cert.read_bytes()
    key.unlink()
    with pytest.raises(CertError, match=key.name):
        certs.ensure_own(None)
    assert cert.read_bytes() == before


def test_key_left_without_certificate_is_replaced() -> None:
    cert, key = certs.ensure_own(None)
    cert.unlink()  # a first generation that stopped half way
    certs.ensure_own(None)
    assert cert.is_file() and key.is_file()


def test_failing_openssl_says_why_and_keeps_the_old_one(
    dirs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cert, key = certs.ensure_own(None)
    before = cert.read_bytes(), key.read_bytes()

    def fail(command: list[str], **kwargs: object) -> object:
        return subprocess.CompletedProcess(command, 1, b"", b"No space left on device\n")

    monkeypatch.setattr(certs.subprocess, "run", fail)
    with pytest.raises(CertError, match="No space left on device"):
        certs.regenerate_own(None)
    assert (cert.read_bytes(), key.read_bytes()) == before
    assert len(list((dirs / "tls").iterdir())) == 2


@pytest.mark.parametrize(
    "error", [FileNotFoundError("openssl"), subprocess.TimeoutExpired("openssl", 1)]
)
def test_openssl_that_cannot_run(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(command: list[str], **kwargs: object) -> object:
        raise error

    monkeypatch.setattr(certs.subprocess, "run", fail)
    with pytest.raises(CertError, match="openssl"):
        certs.ensure_own(None)


def test_folder_that_cannot_be_made(dirs: Path) -> None:
    (dirs / "tls").write_text("in the way")
    with pytest.raises(CertError, match="tls"):
        certs.ensure_own(None)


# describing a certificate


def test_describe(dirs: Path) -> None:
    pair(dirs, "c.pem", "k.pem")
    data = der(dirs / "c.pem")
    cert = certs.describe(data)
    assert cert.fingerprint == hashlib.sha256(data).digest().hex(":").upper()
    assert 86400 < cert.not_after - time.time() <= 2 * 86400 + 60
    assert abs(cert.since - time.time()) < 60


def test_describe_something_else() -> None:
    with pytest.raises(CertError):
        certs.describe(b"not a certificate")


# contexts


def test_device_context_checks_only_in_verify_mode() -> None:
    checked = certs.device_context(connection(tls_device=True, tls_verify="verify"))
    assert checked.verify_mode == ssl.CERT_REQUIRED and checked.check_hostname
    for mode in ("pin", "none"):
        context = certs.device_context(connection(tls_device=True, tls_verify=mode))
        assert context.verify_mode == ssl.CERT_NONE and not context.check_hostname


async def test_own_certificate_is_accepted_by_a_program_that_trusts_it() -> None:
    server = certs.server_context(connection(tls_device=True, tls_app=True), LAN_IP)
    client = ssl.create_default_context(cafile=str(certs.ensure_own(LAN_IP)[0]))
    client.verify_flags |= ssl.VERIFY_X509_STRICT
    client.set_alpn_protocols(["h2", "http/1.1"])
    assert await handshake(server, client, "homeassistant.local") == "http/1.1"


def signed_by_own(folder: Path, names: str) -> ssl.SSLContext:
    """What somebody with the key of the app's certificate could make: one for other names."""
    cert, key = certs.ensure_own(None)
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
    command += ["-subj", "/CN=other", "-CA", str(cert), "-CAkey", str(key)]
    command += ["-addext", f"subjectAltName={names}", "-addext", "basicConstraints=CA:FALSE"]
    command += ["-keyout", str(folder / "other.key"), "-out", str(folder / "other.pem")]
    subprocess.run(command, check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "other.pem", folder / "other.key")
    return context


@pytest.mark.parametrize("lan_ip", [None, LAN_IP, "fd00:1:2::5"])
@pytest.mark.parametrize(
    ("names", "host"),
    [
        ("DNS:example.com", "example.com"),
        ("IP:93.184.216.34", "93.184.216.34"),
        ("IP:2001:db8::1", "2001:db8::1"),
        ("DNS:homeassistant.local,DNS:example.com", "example.com"),
    ],
)
async def test_the_key_of_the_own_certificate_vouches_for_nothing_else(
    dirs: Path, lan_ip: str | None, names: str, host: str
) -> None:
    trusted = certs.ensure_own(lan_ip)[0]
    client = ssl.create_default_context(cafile=str(trusted))
    with pytest.raises(ssl.SSLCertVerificationError, match="permitted subtree violation"):
        await handshake(signed_by_own(dirs, names), client, host)
    # for its own names it does: it is the constraint that refuses the others
    await handshake(signed_by_own(dirs, "IP:127.0.0.1"), client, "127.0.0.1")


@pytest.mark.parametrize("lan_ip", [None, LAN_IP, "fd00:1:2::5"])
async def test_the_own_certificate_is_good_for_each_of_its_names(lan_ip: str | None) -> None:
    server = certs.server_context(connection(tls_device=True, tls_app=True), lan_ip)
    client = ssl.create_default_context(cafile=str(certs.ensure_own(lan_ip)[0]))
    client.verify_flags |= ssl.VERIFY_X509_STRICT
    names = ["homeassistant.local", "127.0.0.1", "172.30.32.1", *([lan_ip] if lan_ip else [])]
    for name in names:
        await handshake(server, client, name)


def test_the_own_certificate_cannot_make_authorities() -> None:
    text = subprocess.run(
        ["openssl", "x509", "-in", str(certs.ensure_own(None)[0]), "-noout", "-text"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "CA:TRUE, pathlen:0" in text and "Name Constraints: critical" in text


async def test_both_contexts_speak_http_1_1_only() -> None:
    server = certs.server_context(connection(tls_device=True, tls_app=True), None)
    client = certs.device_context(connection(tls_device=True))
    assert await handshake(server, client, "localhost") == "http/1.1"


async def test_certificate_from_ssl_and_its_renewal(dirs: Path) -> None:
    c = connection(tls_device=True, tls_app=True, tls_cert="ssl")
    for _ in range(2):
        pair(dirs / "ssl", "fullchain.pem", "privkey.pem")
        client = ssl.create_default_context(cafile=str(dirs / "ssl" / "fullchain.pem"))
        client.check_hostname = False
        await handshake(certs.server_context(c, None), client, "test")
    assert not (dirs / "tls").exists()


@pytest.mark.parametrize("missing", ["fullchain.pem", "privkey.pem"])
def test_missing_file_in_ssl(dirs: Path, missing: str) -> None:
    pair(dirs / "ssl", "fullchain.pem", "privkey.pem")
    (dirs / "ssl" / missing).unlink()
    with pytest.raises(CertError, match=missing):
        certs.server_context(connection(tls_cert="ssl"), None)


def test_key_that_does_not_fit(dirs: Path) -> None:
    pair(dirs / "ssl", "fullchain.pem", "other.pem")
    pair(dirs / "ssl", "other-cert.pem", "privkey.pem")
    with pytest.raises(CertError, match="privkey.pem"):
        certs.server_context(connection(tls_cert="ssl"), None)


def test_key_with_a_password_does_not_ask(dirs: Path) -> None:
    ssl_dir = dirs / "ssl"
    pair(ssl_dir, "fullchain.pem", "plain.pem")
    subprocess.run(
        ["openssl", "pkey", "-in", str(ssl_dir / "plain.pem"), "-aes256", "-passout", "pass:test"]
        + ["-out", str(ssl_dir / "privkey.pem")],
        check=True,
        capture_output=True,
    )
    with pytest.raises(CertError, match="password"):
        certs.server_context(connection(tls_cert="ssl"), None)


def test_public_pem_never_spans_a_key(tmp_path: Path) -> None:
    pair(tmp_path, "c.pem", "k.pem")
    cert, key = ((tmp_path / name).read_bytes() for name in ("c.pem", "k.pem"))
    begin, end = b"-----BEGIN CERTIFICATE-----\n", b"-----END CERTIFICATE-----\n"
    file = tmp_path / "mixed.pem"
    file.write_bytes(begin + b"MIIB\n" + key + cert)  # the first one was cut off
    assert certs.public_pem(file) == cert
    file.write_bytes(begin + key + end)
    with pytest.raises(CertError, match="no certificate"):
        certs.public_pem(file)


# remembered certificates

CERT = Cert(fingerprint="AB:CD", not_after=2000000000.0, since=1000.0)


def test_pins_are_kept_per_connection_and_target(dirs: Path) -> None:
    assert Pins().get("a", "heater:443") is None
    Pins().set("a", "heater:443", CERT)
    Pins().set("b", "meter:443", CERT)
    assert Pins().get("a", "heater:443") == CERT
    assert Pins().get("a", "heater:8443") is None
    assert Pins().get("c", "heater:443") is None
    Pins().prune({"b"})
    assert Pins().get("a", "heater:443") is None
    assert Pins().get("b", "meter:443") == CERT
    assert [p.name for p in dirs.iterdir() if p.name.startswith("tls_pins")] == ["tls_pins.json"]


def test_pins_in_a_given_file(dirs: Path) -> None:
    Pins(dirs / "else" / "pins.json").set("a", "heater:443", CERT)
    assert Pins(dirs / "else" / "pins.json").get("a", "heater:443") == CERT
    assert not (dirs / "tls_pins.json").exists()


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"\xff\xfe",
        b"[]",
        json.dumps({"a": "text"}).encode(),
        json.dumps({"a": {"target": "heater:443"}}).encode(),
        json.dumps(
            {"a": {"target": "heater:443", "fingerprint": 1, "not_after": 1, "since": 1}}
        ).encode(),
    ],
)
def test_damaged_pins_are_not_forgotten(dirs: Path, content: bytes) -> None:
    file = dirs / "tls_pins.json"
    file.write_bytes(content)
    with pytest.raises(CertError, match="tls_pins.json"):
        Pins().get("a", "heater:443")
    with pytest.raises(CertError):
        Pins().set("b", "meter:443", CERT)
    Pins().prune(set())
    assert file.read_bytes() == content


def test_pins_that_cannot_be_read_or_written(dirs: Path) -> None:
    (dirs / "tls_pins.json").mkdir()
    with pytest.raises(CertError):
        Pins().get("a", "heater:443")
    (dirs / "file").write_text("x")
    with pytest.raises(CertError, match="pins.json"):
        Pins(dirs / "file" / "pins.json").set("a", "heater:443", CERT)


def test_a_certificate_that_cannot_be_looked_at_is_not_made_anew(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cert, _key = certs.ensure_own(None)
    before = cert.read_bytes()
    real = Path.stat

    def stat(path: Path, **kwargs: bool) -> os.stat_result:
        if path == cert:
            raise PermissionError("no access")
        return real(path, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(CertError, match="no access"):
        certs.ensure_own(None)
    monkeypatch.undo()
    assert cert.read_bytes() == before


def test_reset_only_replaces_a_damaged_file_and_says_what_was_lost(tmp_path: Path) -> None:
    path = tmp_path / "pins.json"
    pins = Pins(path)
    pins.set("a", "host:1", Cert("AA", 1.0, 2.0))
    pins.reset(["a", "b"])
    assert pins.get("a", "host:1") == Cert("AA", 1.0, 2.0) and not pins.lost("a")
    path.write_text("{ not json", encoding="utf-8")
    pins.reset(["a", "b"])
    assert pins.get("a", "host:1") is None
    assert pins.lost("a") and pins.lost("b") and not pins.lost("c")
    assert (tmp_path / "pins.damaged").read_text(encoding="utf-8") == "{ not json"
    pins.set("a", "host:1", Cert("BB", 1.0, 2.0))
    assert not pins.lost("a") and pins.lost("b")


def test_reset_leaves_a_file_that_cannot_be_read(tmp_path: Path) -> None:
    (tmp_path / "pins.json").mkdir()  # reading it is an OSError
    with pytest.raises(CertError):
        Pins(tmp_path / "pins.json").reset(["a"])
    assert (tmp_path / "pins.json").is_dir() and not (tmp_path / "pins.damaged").exists()
