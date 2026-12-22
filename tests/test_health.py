"""Which connections' ports make the Docker health check fail (controller._not_listening)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

from device_proxy import health
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.model import AppConfig, Connection
from device_proxy.store import Store
from device_proxy.trace import TraceHub


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def _controller(tmp_path: Path, connection: Connection) -> Controller:
    db = Database(tmp_path / "h.db")
    store = Store(db, tmp_path / "c.json")
    config = AppConfig(connections=(connection,))
    store.save(AppConfig(), config, "test")
    controller = Controller(
        store, EventLog(db), tmp_path / "s.yaml", trace=TraceHub(tmp_path / "t", tmp_path / "shm")
    )
    controller.health_file = tmp_path / "health.json"
    controller.config = config
    return controller


async def _stop(controller: Controller) -> None:
    for task in controller._proxy_tasks.values():
        task.cancel()
    await asyncio.gather(*controller._proxy_tasks.values(), return_exceptions=True)


def _modbus(port: int) -> Connection:
    return Connection(
        "M", "", port, kind="modbus", template="modbus",
        host="127.0.0.1", host_port=1, bind="127.0.0.1",
    )  # fmt: skip


async def _written(controller: Controller) -> list[str]:
    await controller._proxy_tick()
    return json.loads(controller.health_file.read_text())["not_listening"]


async def test_a_port_that_stops_listening_is_reported(tmp_path: Path) -> None:
    connection = _modbus(15041)
    controller = _controller(tmp_path, connection)
    try:
        await controller._reconcile_proxies()
        proxy = controller.proxies[connection.id]
        await _until(lambda: proxy.listening)
        assert await _written(controller) == []
        task = controller._proxy_tasks[connection.id]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert await _written(controller) == ["M"]
        assert not health.proxies_ok(controller.health_file)
    finally:
        await _stop(controller)


async def test_a_port_taken_from_the_start_is_not(tmp_path: Path) -> None:
    """A restart of the app would not free it: it must not restart over and over."""
    other = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 15042)
    connection = _modbus(15042)
    controller = _controller(tmp_path, connection)
    try:
        await controller._reconcile_proxies()
        proxy = controller.proxies[connection.id]
        await _until(lambda: bool(proxy.listen_error))
        assert await _written(controller) == []
    finally:
        await _stop(controller)
        other.close()
