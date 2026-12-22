"""The web routes for HTTPS: accepting a device's certificate and the app's own one."""

import asyncio
import socket
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from test_tcp_tls import Device, server_context, until
from test_web import request

from device_proxy import certs
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.model import Connection
from device_proxy.store import Store
from device_proxy.tcp import TcpProxy
from device_proxy.trace import TraceHub
from device_proxy.web import WebServer


@pytest.fixture(autouse=True)
def tls_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(certs, "TLS_DIR", tmp_path / "tls")
    monkeypatch.setattr(certs, "PINS_FILE", tmp_path / "tls_pins.json")


@dataclass
class App:
    controller: Controller
    port: int

    async def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        return await request(self.port, method, path, body)

    async def state(self) -> dict[str, Any]:
        status, state = await self.call("GET", "api/state")
        assert status == 200
        return state

    async def connect(self, **values: object) -> str:
        """A network device's connection, listening; its id."""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        connection = {"name": "web", "device": "", "kind": "tcp", "host": "127.0.0.1"}
        connection |= {"port": port, "bind": "127.0.0.1", "tls_device": True, **values}
        status, created = await self.call("POST", "api/connections", {"connection": connection})
        assert status == 200, created
        proxy = self.proxy(created["id"])
        await until(lambda: proxy.listening)
        return str(created["id"])

    def proxy(self, connection_id: str) -> TcpProxy:
        proxy = self.controller.proxies[connection_id]
        assert isinstance(proxy, TcpProxy)
        return proxy


@pytest.fixture
async def app(tmp_path: Path) -> AsyncIterator[App]:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    web = WebServer(controller, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    yield App(controller, web._server.sockets[0].getsockname()[1])
    tasks = list(controller._proxy_tasks.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await web.stop()


async def refused(app: App, tmp_path: Path) -> tuple[str, str]:
    """A connection whose device shows another certificate than the remembered one; the id
    and the offered fingerprint."""
    device = Device(server_context(tmp_path))
    await device.start()
    connection_id = await app.connect(host_port=device.port)
    proxy = app.proxy(connection_id)
    certs.Pins().set(connection_id, proxy.c.upstream, certs.Cert("AA:BB", 2e9, 1.0))
    _, writer = await asyncio.open_connection("127.0.0.1", proxy.port)
    await until(lambda: proxy.state()["tls"]["offered"] is not None)
    writer.close()
    device.close()
    return connection_id, proxy.state()["tls"]["offered"]["fingerprint"]


async def test_accepting_takes_exactly_the_posted_certificate(app: App, tmp_path: Path) -> None:
    connection_id, offered = await refused(app, tmp_path)
    path = f"api/connections/{connection_id}/certificate"
    assert (await app.call("POST", "api/connections/0000abcd/certificate", {}))[0] == 404
    for body in ({}, {"fingerprint": 5}, {"fingerprint": ""}):
        assert (await app.call("POST", path, body))[0] == 400
    status, answer = await app.call("POST", path, {"fingerprint": "AA:BB"})
    assert status == 409 and answer["error"]
    target = app.proxy(connection_id).c.upstream
    pinned = certs.Pins().get(connection_id, target)
    assert pinned is not None and pinned.fingerprint == "AA:BB"
    assert (await app.call("GET", path))[0] == 405
    assert (await app.call("POST", path, {"fingerprint": offered}))[0] == 200
    pinned = certs.Pins().get(connection_id, target)
    assert pinned is not None and pinned.fingerprint == offered
    assert (await app.call("POST", path, {"fingerprint": offered}))[0] == 409  # done already
    # a deleted connection loses its remembered certificate
    assert (await app.call("DELETE", f"api/connections/{connection_id}"))[0] == 200
    assert certs.Pins().get(connection_id, target) is None


async def test_accepting_says_why_it_could_not_be_kept(
    app: App, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection_id, offered = await refused(app, tmp_path)

    def full(*_: object) -> None:
        raise certs.CertError("cannot write the pins: disk full")

    monkeypatch.setattr(certs.Pins, "_save", full)
    path = f"api/connections/{connection_id}/certificate"
    status, answer = await app.call("POST", path, {"fingerprint": offered})
    assert status == 507 and "disk full" in answer["error"]


async def test_a_connection_without_a_forwarder_has_no_certificate_to_accept(app: App) -> None:
    status, created = await app.call(
        "POST",
        "api/connections",
        {"connection": {"name": "eHZ", "device": "/dev/null", "port": 3335}},
    )
    path = f"api/connections/{created['id']}/certificate"
    assert (await app.call("POST", path, {"fingerprint": "AA"}))[0] == 409


async def test_the_own_certificate_is_shown_downloaded_and_made_anew(app: App) -> None:
    assert (await app.state())["tls_own"] is None
    status, answer = await app.call("GET", "api/tls/certificate")
    assert status == 404 and answer["error"]
    assert not certs.TLS_DIR.exists()  # asking makes none

    status, made = await app.call("POST", "api/tls/certificate")
    assert status == 200
    own = (await app.state())["tls_own"]
    assert set(own) == {"fingerprint", "not_after", "names"} and own == made
    assert own["names"] == ["127.0.0.1", "172.30.32.1", "homeassistant.local"]
    status, pem = await app.call("GET", "api/tls/certificate")
    assert status == 200 and pem.startswith(b"-----BEGIN CERTIFICATE-----")
    assert b"PRIVATE KEY" not in pem
    # whatever else ends up in the file, a key never leaves
    cert, key = certs.TLS_DIR / certs.OWN_CERT, certs.TLS_DIR / certs.OWN_KEY
    cert.write_bytes(key.read_bytes() + cert.read_bytes())
    status, pem = await app.call("GET", "api/tls/certificate")
    assert status == 200 and b"BEGIN CERTIFICATE" in pem and b"PRIVATE KEY" not in pem

    app.controller.lan_ip = "192.168.1.9"
    status, anew = await app.call("POST", "api/tls/certificate")
    assert status == 200 and anew["fingerprint"] != own["fingerprint"]
    assert "192.168.1.9" in anew["names"] and (await app.state())["tls_own"] == anew


async def test_the_state_reads_the_certificate_with_openssl_once(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await app.call("POST", "api/tls/certificate"))[0] == 200
    run, calls = certs._openssl, []

    def counted(*args: Any, **kwargs: Any) -> bytes:
        calls.append(args)
        return run(*args, **kwargs)

    monkeypatch.setattr(certs, "_openssl", counted)
    certs.ensure_own(None)
    first = (await app.state())["tls_own"]
    assert (await app.state())["tls_own"] == first and len(calls) <= 1


async def test_without_openssl_the_api_says_so_and_the_state_still_works(
    app: App, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    certs.TLS_DIR.mkdir()  # a certificate nobody has read yet
    (certs.TLS_DIR / certs.OWN_CERT).write_text(
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"
    )
    monkeypatch.setenv("PATH", str(tmp_path))
    assert (await app.state())["tls_own"] is None
    status, answer = await app.call("POST", "api/tls/certificate")
    assert status == 500 and "openssl" in answer["error"]
    assert (await app.state())["tls_own"] is None


async def test_the_forwarder_shows_the_certificate_the_programs_get(app: App) -> None:
    connection_id = await app.connect(host_port=443, tls_app=True)

    async def shown() -> tuple[str, str]:
        state = await app.state()
        (c,) = [c for c in state["connections"] if c["id"] == connection_id]
        return c["tcp"]["tls"]["app"]["fingerprint"], state["tls_own"]["fingerprint"]

    before, own = await shown()
    assert before == own
    assert (await app.call("POST", "api/tls/certificate"))[0] == 200
    after, own = await shown()  # at once, without a program connecting
    assert after == own != before


def test_of_a_chain_in_ssl_the_first_certificate_is_the_one_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("leaf", "issuer"):
        server_context(tmp_path, name)
    leaf, issuer = ((tmp_path / f"{name}.pem").read_text() for name in ("leaf", "issuer"))
    (tmp_path / "fullchain.pem").write_text(leaf + issuer)
    monkeypatch.setattr(certs, "SSL_DIR", tmp_path)
    c = Connection("web", "", 8443, kind="tcp", tls_device=True, tls_app=True, tls_cert="ssl")
    der = ssl.PEM_cert_to_DER_cert(leaf)
    assert certs.server_cert(c).fingerprint == certs.fingerprint(der)
