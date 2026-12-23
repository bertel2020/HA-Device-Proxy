"""Several recordings at once: as one ZIP, or deleted."""

import io
import zipfile
from pathlib import Path

import pytest_asyncio
from test_web import request

from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.store import Store
from device_proxy.trace import TraceHub
from device_proxy.web import WebServer


@pytest_asyncio.fixture
async def site(tmp_path: Path):  # type: ignore[no-untyped-def]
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
    records = tmp_path / "trace"
    records.mkdir()
    (records / "a.log").write_bytes(b"alpha\n" * 20000)
    (records / "b.log").write_bytes(b"beta\n")
    (tmp_path / "secret").write_text("token")
    (records / "link.log").symlink_to(tmp_path / "secret")
    yield web._server.sockets[0].getsockname()[1], records
    await web.stop()


async def test_the_chosen_recordings_come_as_one_zip(site: tuple[int, Path]) -> None:
    port, _ = site
    status, body = await request(port, "POST", "api/traces/zip", {"names": ["a.log", "b.log"]})
    assert status == 200 and isinstance(body, bytes)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        assert z.namelist() == ["a.log", "b.log"]
        assert z.read("a.log") == b"alpha\n" * 20000


async def test_a_bad_or_missing_name_gives_no_zip_and_deletes_nothing(
    site: tuple[int, Path],
) -> None:
    port, records = site
    for names in ([], "a.log", [5], ["../secret"], ["link.log"]):
        status, _ = await request(port, "POST", "api/traces/zip", {"names": names})
        assert status in (400, 404), names
    for names in ([], ["a.log", "../secret"]):
        assert (await request(port, "POST", "api/traces/delete", {"names": names}))[0] == 400
    assert (records / "a.log").exists()


async def test_several_recordings_are_deleted_at_once(site: tuple[int, Path]) -> None:
    port, records = site
    # one that went meanwhile does not stop the others
    status, body = await request(
        port, "POST", "api/traces/delete", {"names": ["a.log", "gone.log", "b.log"]}
    )
    assert status == 200 and body == {"deleted": ["a.log", "b.log"], "kept": ["gone.log"]}
    assert not (records / "a.log").exists() and not (records / "b.log").exists()
