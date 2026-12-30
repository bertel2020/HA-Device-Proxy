"""The kinds of connection beside ser2net's "serial" ones (Modbus, EnOcean, 1-Wire): each runs a
proxy in the app.

A kind says how its proxy is built, which changes restart it, and what it adds to the
state, the start events and Home Assistant's entities. The controller and the MQTT bridge
go through this table, so a new kind adds an entry here instead of branches there.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from . import enocean, listen, modbus, onewire, playback, tcp
from .model import Connection
from .trace import Chunk

EventSink = Callable[..., None]  # (level, kind, **params)
TraceSink = Callable[[Chunk], None]
Entity = Callable[..., dict[str, Any]]  # (key, **config) → an entity's discovery config


class ProxyStats(Protocol):
    bytes_to_device: int
    bytes_from_device: int
    last_error: str


class AppProxy(Protocol):
    """What the app needs of a running proxy."""

    c: Connection
    key: Connection  # restart_key() when it was started
    listening: bool
    listen_error: str
    reachable: bool | None  # None: not known yet
    reachable_since: float

    @property
    def stats(self) -> ProxyStats: ...

    @property
    def clients(self) -> Mapping[str, Any]: ...

    async def run(self) -> None: ...

    def state(self) -> dict[str, Any]: ...

    only: str | None  # the one host that may connect for now (maintenance)
    refuse: Callable[[str, str], bool]  # (host, connection name): is this host blocked?

    def disconnect_clients(self, keep: str | None = None) -> int: ...

    def disconnect_host(self, host: str) -> int: ...


@dataclass(frozen=True)
class Kind:
    icon: str  # of the switch entity
    build: Callable[[Connection, str, EventSink, TraceSink], AppProxy]
    restart_key: Callable[[Connection, str], Connection]
    loaded: Callable[[Connection], dict[str, Any]]  # values of the "<kind>_loaded" event
    client_row: Callable[[Any], dict[str, Any]]  # a client in the state
    mqtt_entities: Callable[[str, Connection, Entity], dict[str, dict[str, Any]]]
    mqtt_state: Callable[[dict[str, Any]], dict[str, Any]]  # from state()


# model.KINDS lists "serial" and these
PROXIED: dict[str, Kind] = {
    "modbus": Kind(
        icon="mdi:lan",
        build=lambda c, *args: {
            "rtu_listen": listen.ListenProxy,
            "recording": playback.PlaybackProxy,
        }.get(c.link, modbus.ModbusProxy)(c, *args),
        restart_key=modbus.restart_key,
        loaded=modbus.loaded,
        client_row=modbus.client_row,
        mqtt_entities=modbus.mqtt_entities,
        mqtt_state=modbus.mqtt_state,
    ),
    "enocean": Kind(
        icon="mdi:radio-tower",
        build=enocean.EnOceanProxy,
        restart_key=enocean.restart_key,
        loaded=enocean.loaded,
        client_row=enocean.client_row,
        mqtt_entities=enocean.mqtt_entities,
        mqtt_state=enocean.mqtt_state,
    ),
    "onewire": Kind(
        icon="mdi:thermometer-lines",
        build=onewire.OneWireProxy,
        restart_key=onewire.restart_key,
        loaded=onewire.loaded,
        client_row=onewire.client_row,
        mqtt_entities=onewire.mqtt_entities,
        mqtt_state=onewire.mqtt_state,
    ),
    "tcp": Kind(
        icon="mdi:swap-horizontal",
        build=tcp.TcpProxy,
        restart_key=tcp.restart_key,
        loaded=tcp.loaded,
        client_row=tcp.client_row,
        mqtt_entities=tcp.mqtt_entities,
        mqtt_state=tcp.mqtt_state,
    ),
}
