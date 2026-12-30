"""Nothing of a test connection goes out. A productive connection with the same troubles is
in every test, so none passes because nothing at all would be reported."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from test_web import request

from device_proxy import ha_mqtt, playback
from device_proxy.clients import KnownClients
from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import Event, EventLog
from device_proxy.kinds import PROXIED
from device_proxy.model import AppConfig, Connection
from device_proxy.replay import Replay
from device_proxy.store import Store
from device_proxy.trace import TraceHub
from device_proxy.trend import Verdict
from device_proxy.web import WebServer

FIXTURE = Path(__file__).parent / "data" / "pm3255.log"
LINE = "1 3 2999 float32 none 1 kWh energy Energie"
REAL, TEST = "0000aaaa", "0000bbbb"


def real(**values: Any) -> Connection:
    return Connection.from_dict(
        {
            "id": REAL,
            "name": "Real",
            "port": free_port(),
            "kind": "modbus",
            "host": "192.0.2.1",
            "bind": "127.0.0.1",
            "register_entities": LINE,
            "notify_no_client": True,
            **values,
        }
    )


def test(**values: Any) -> Connection:
    return Connection.from_dict(
        {
            "id": TEST,
            "name": "Test: pm3255",
            "port": free_port(),
            "kind": "modbus",
            "link": "recording",
            "bind": "127.0.0.1",
            "replay_name": "pm3255.log",
            "register_entities": LINE,
            "notify_no_client": True,
            **values,
        }
    )


test.__test__ = False  # type: ignore[attr-defined]


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(autouse=True)
def recordings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(playback, "RECORDINGS_DIR", tmp_path / "test_recordings")
    playback.keep_copy(FIXTURE, TEST)


def make_controller(tmp_path: Path, *connections: Connection) -> Controller:
    db = Database(tmp_path / "history.db")
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        EventLog(db),
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
        known_clients=KnownClients(tmp_path / "known.json"),
        prints_file=tmp_path / "prints.json",
        notify_file=None,
    )
    controller.health_file = tmp_path / "health"
    controller.config = AppConfig(connections=connections)
    return controller


def proxies(controller: Controller) -> None:
    """A proxy for each connection, not running."""
    for c in controller.config.proxied:
        proxy = PROXIED[c.kind].build(c, "local", lambda *_a, **_k: None, lambda _chunk: None)
        if isinstance(proxy, playback.PlaybackProxy):
            proxy.replay = Replay(playback.read_exchanges(playback.copy_path(c.id)), faults=False)
        controller.proxies[c.id] = proxy


@pytest.fixture
def both(tmp_path: Path) -> Controller:
    controller = make_controller(tmp_path, real(), test())
    proxies(controller)
    return controller


class Published:
    def __init__(self, controller: Controller) -> None:
        self.bridge = ha_mqtt.HaBridge(controller)
        controller.mqtt = self.bridge
        self.sent: list[tuple[str, Any]] = []
        self.bridge.client.publish = self.publish  # type: ignore[method-assign]
        self.bridge.client.connected.set()

    async def publish(self, topic: str, payload: Any, retain: bool = False) -> None:
        self.sent.append((topic, payload))

    def about(self, connection_id: str) -> list[tuple[str, Any]]:
        return [(t, p) for t, p in self.sent if connection_id in t]


def configs(controller: Controller, connection_id: str) -> dict[str, dict[str, Any]]:
    bridge = ha_mqtt.HaBridge(controller)
    return {t: c for t, c in bridge.configs().items() if connection_id in t}


def switched(controller: Controller, **values: Any) -> None:
    c = controller.config.connection(TEST)
    assert c is not None
    controller.config = controller.config.with_connection(replace(c, **values))
    controller.proxies[TEST].use(controller.config.connection(TEST))  # type: ignore[attr-defined]


# Home Assistant


async def test_no_mqtt_config(both: Controller) -> None:
    assert configs(both, REAL)
    assert not configs(both, TEST)


async def test_no_mqtt_state(both: Controller) -> None:
    published = Published(both)
    await published.bridge.publish_states(force=True)
    assert published.about(REAL)
    assert not published.about(TEST)


@pytest.mark.parametrize("entities", [False, True])
async def test_no_mqtt_event(both: Controller, entities: bool) -> None:
    switched(both, test_entities=entities)
    published = Published(both)
    for connection_id in (REAL, TEST):
        published.bridge.send_event(
            Event(time.time(), "warning", connection_id, "x", "modbus_down", {})
        )
    await asyncio.sleep(0.05)
    assert [t for t, _ in published.sent] == [f"device_proxy/{REAL}/event"]


@pytest.mark.parametrize("entities", [False, True])
async def test_mqtt_command_is_ignored(both: Controller, entities: bool) -> None:
    switched(both, test_entities=entities)
    published = Published(both)
    switches: list[str] = []
    presses: list[str] = []

    async def apply(new: Any, source: str) -> None:
        switches.append(source)

    async def press(connection_id: str, action: str) -> None:
        presses.append(connection_id)

    both.apply = apply  # type: ignore[assignment]
    both.press = press  # type: ignore[method-assign]
    for connection_id in (REAL, TEST):
        await published.bridge._message(f"device_proxy/{connection_id}/enabled/set", b"OFF")
        await published.bridge._message(f"device_proxy/{connection_id}/restart/press", b"PRESS")
    await asyncio.sleep(0.05)
    assert switches == ["mqtt"] and presses == [REAL]


async def test_retained_config_is_removed(both: Controller) -> None:
    published = Published(both)
    retained = json.dumps({"availability": [{"topic": "device_proxy/status"}]}).encode()
    stale = f"homeassistant/sensor/device_proxy_{TEST}/requests/config"
    kept = f"homeassistant/sensor/device_proxy_{REAL}/requests/config"
    await published.bridge._stale_config(stale, retained)
    await published.bridge._stale_config(kept, retained)
    assert published.sent == [(stale, b"")]


# the switch "test entities"


async def test_switch_off_polls_nothing(both: Controller) -> None:
    asked: list[int] = []

    async def ask(unit: int, pdu: bytes, **_: Any) -> None:
        asked.append(unit)

    productive, testing = both.proxies[REAL], both.proxies[TEST]
    productive.ask = ask  # type: ignore[attr-defined]
    testing.ask = ask  # type: ignore[attr-defined]
    await testing._entity_round()  # type: ignore[attr-defined]
    assert not asked and testing.entity_values == {}  # type: ignore[attr-defined]
    await productive._entity_round()  # type: ignore[attr-defined]
    assert asked == [1]
    switched(both, test_entities=True)
    await testing._entity_round()  # type: ignore[attr-defined]
    assert asked == [1, 1]


async def test_switch_on_publishes_only_registers(both: Controller) -> None:
    switched(both, test_entities=True)
    found = configs(both, TEST)
    assert list(found) == [f"homeassistant/sensor/device_proxy_{TEST}/reg_1_3_2999/config"]
    kinds = {t.split("/")[1] for t in configs(both, REAL)}
    assert {"switch", "button", "event", "binary_sensor", "sensor"} <= kinds

    published = Published(both)
    both.proxies[TEST].entity_values = {"reg_1_3_2999": 12.375}  # type: ignore[attr-defined]
    await published.bridge.publish_states(force=True)
    [(topic, payload)] = published.about(TEST)
    assert topic == f"device_proxy/{TEST}/state"
    assert json.loads(payload) == {"reg_1_3_2999": 12.375}  # no client count, no counters
    [(_, productive)] = published.about(REAL)
    assert "clients" in json.loads(productive)


async def test_no_state_class(both: Controller) -> None:
    switched(both, test_entities=True)
    [config] = configs(both, TEST).values()
    assert "state_class" not in config
    assert config["device_class"] == "energy" and config["unit_of_measurement"] == "kWh"
    productive = configs(both, REAL)[
        f"homeassistant/sensor/device_proxy_{REAL}/reg_1_3_2999/config"
    ]
    assert productive["state_class"] == "total_increasing"


async def test_device_name_starts_with_test(both: Controller) -> None:
    for name, shown in (("Pumpe", "Test: Pumpe"), ("Test: Pumpe", "Test: Pumpe")):
        switched(both, test_entities=True, name=name)
        [config] = configs(both, TEST).values()
        assert config["device"]["name"] == shown
        assert config["device"]["model"] == "Device Proxy · Test"
        assert config["default_entity_id"] == "sensor.device_proxy_test_pumpe_energie"
    device = next(iter(configs(both, REAL).values()))["device"]
    assert device["name"] == "Real" and device["model"] != "Device Proxy · Test"


async def test_switch_off_again_clears_retained(both: Controller) -> None:
    switched(both, test_entities=True)
    published = Published(both)
    await published.bridge.announce()
    await published.bridge.publish_states()
    published.sent.clear()
    switched(both, test_entities=False)
    await published.bridge.announce()
    await published.bridge.publish_states()
    assert sorted(published.sent) == [
        (f"device_proxy/{TEST}/state", b""),
        (f"homeassistant/sensor/device_proxy_{TEST}/reg_1_3_2999/config", b""),
    ]


async def test_delete_clears_retained(both: Controller) -> None:
    switched(both, test_entities=True)
    published = Published(both)
    await published.bridge.announce()
    await published.bridge.publish_states()
    published.sent.clear()
    both.config = both.config.without_connection(TEST)
    del both.proxies[TEST]
    await published.bridge.announce()
    await published.bridge.publish_states()
    assert (f"homeassistant/sensor/device_proxy_{TEST}/reg_1_3_2999/config", b"") in published.sent
    assert (f"device_proxy/{TEST}/state", b"") in published.sent
    assert not published.about(REAL)  # unchanged: nothing to send again


# notifications and statistics


def troubled(controller: Controller) -> None:
    for connection_id, proxy in controller.proxies.items():
        proxy.reachable, proxy.listening = False, True
        proxy.listen_error = "busy"
        controller.degraded[connection_id] = Verdict(slower=(500, 100), failing=(0.5, 0.0))


@pytest.mark.parametrize("entities", [False, True])
async def test_no_notifications(both: Controller, entities: bool) -> None:
    switched(both, test_entities=entities)
    troubled(both)
    now = time.time()
    both.problems(now)
    found = both.problems(now + 3600)
    for kind in ("slower", "failing", "unreachable", "listen", "no_client"):
        assert f"device_proxy_{REAL}_{kind}" in found, kind
    assert not [key for key in found if TEST in key]


async def test_a_new_client_is_still_said(both: Controller) -> None:
    both.known_clients.new["192.168.1.9"] = {
        "first": time.time(),
        "connection": "Test: pm3255",
        "address": "192.168.1.9:5000",
    }
    assert "device_proxy_client_192_168_1_9" in both.problems()


async def test_no_trend(both: Controller) -> None:
    sampled: list[str] = []
    both.trend.sample = (  # type: ignore[method-assign]
        lambda connection_id, *_a, **_k: sampled.append(connection_id)
    )
    both.degraded[TEST] = Verdict(slower=(500, 100))
    both.watch_trend(time.time())
    assert sampled == [REAL]
    assert TEST not in both.degraded


async def test_no_availability(both: Controller) -> None:
    for c in both.config.proxied:
        both.events.emit("warning", "modbus_down", connection=c.id, name=c.name, error="x")
    web = WebServer(both, port=0, hosts=("127.0.0.1",), peers=None)
    await web.start()
    assert web._server is not None
    try:
        status, found = await request(
            web._server.sockets[0].getsockname()[1], "GET", "api/stats?days=1"
        )
    finally:
        await web.stop()
    assert status == 200 and isinstance(found, dict)
    assert list(found["connections"]) == [REAL]
    # the events themselves stay in the history
    assert {e.connection for e in both.events.history()} == {REAL, TEST}


async def test_health_stays_good(both: Controller) -> None:
    for proxy in both.proxies.values():
        proxy.listening = True
    assert both._not_listening() == []
    for proxy in both.proxies.values():
        proxy.listening = False
    assert both._not_listening() == ["Real"]


@pytest.fixture
async def running(tmp_path: Path) -> AsyncIterator[Controller]:
    controller = make_controller(tmp_path)
    await controller.apply(AppConfig(connections=(real(), test())), "ui")
    await asyncio.sleep(0.1)
    yield controller
    await controller.apply(AppConfig(), "ui")


async def test_not_in_last_change(running: Controller) -> None:
    c = running.config.connection(REAL)
    assert c is not None
    await running.apply(running.config.with_connection(replace(c, max_clients=7)), "ui")
    assert running.last_change is not None and running.last_change["working"] == [REAL]
    before = running.last_change
    t = running.config.connection(TEST)
    assert t is not None
    await running.apply(running.config.with_connection(replace(t, max_clients=7)), "ui")
    await running.apply(running.config.without_connection(TEST), "ui")
    assert running.last_change is before


# unit routing: both ways closed, also for a configuration that slipped past the checks


async def test_routing_never_crosses(both: Controller) -> None:
    assert both._modbus_proxy(REAL) is both.proxies[REAL]
    assert both._modbus_proxy(TEST) is None
    testing = both.proxies[TEST]
    assert testing.may_route is False  # type: ignore[attr-defined]
    assert both.proxies[REAL].may_route is True  # type: ignore[attr-defined]


# retained states that outlive the switch or the connection


RETAINED = json.dumps({"availability": [{"topic": "device_proxy/status"}]}).encode()


def sensor(connection_id: str, key: str) -> str:
    return f"homeassistant/sensor/device_proxy_{connection_id}/{key}/config"


@pytest.mark.parametrize("entities", [False, True])
async def test_connecting_clears_a_state_without_the_switch(
    both: Controller, entities: bool
) -> None:
    """The switch went off while the broker was away."""
    switched(both, test_entities=entities)
    published = Published(both)

    async def subscribe(topic: str) -> None:
        pass

    published.bridge.client.subscribe = subscribe  # type: ignore[method-assign]
    await published.bridge._connected()
    state = (f"device_proxy/{TEST}/state", b"")
    assert (state in published.sent) is not entities
    assert (f"device_proxy/{REAL}/state", b"") not in published.sent


async def test_a_deleted_connections_state_goes_with_its_config(both: Controller) -> None:
    published = Published(both)
    await published.bridge._stale_config(sensor("0000dead", "reg_1_3_2999"), RETAINED)
    assert published.sent == [
        (sensor("0000dead", "reg_1_3_2999"), b""),
        ("device_proxy/0000dead/state", b""),
    ]
    published.sent.clear()
    # an entity less of a connection that stays: its state stays
    await published.bridge._stale_config(sensor(REAL, "gone"), RETAINED)
    # another app's, and another installation's
    await published.bridge._stale_config("homeassistant/sensor/other/x/config", RETAINED)
    other = json.dumps({"availability": [{"topic": "other/status"}]}).encode()
    await published.bridge._stale_config(sensor("0000dead", "x"), other)
    assert published.sent == [(sensor(REAL, "gone"), b"")]


async def test_switching_mqtt_off_clears_the_states(both: Controller) -> None:
    switched(both, test_entities=True)
    published = Published(both)
    await published.bridge.announce()
    await published.bridge.publish_states()
    published.sent.clear()
    await published.bridge.clear(set(published.bridge.configs()))  # MQTT stays: nothing goes
    assert published.sent == []
    await published.bridge.clear(set())
    for connection_id in (REAL, TEST):
        assert (f"device_proxy/{connection_id}/state", b"") in published.sent


async def test_deleted_while_publishing(both: Controller) -> None:
    published = Published(both)

    async def publish(topic: str, payload: Any, retain: bool = False) -> None:
        published.sent.append((topic, payload))
        both.config = both.config.without_connection(TEST)  # during the first await

    published.bridge.client.publish = publish  # type: ignore[method-assign]
    await published.bridge.publish_states(force=True)
    assert published.about(REAL)
    assert not published.about(TEST)
