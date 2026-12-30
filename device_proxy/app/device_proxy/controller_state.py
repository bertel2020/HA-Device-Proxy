"""What the parts of the controller (controller.py, controller_*.py) share: its attributes, and
for the type check the methods one part calls in another."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .admin import AdminClient, PortStatus
from .clients import (
    KnownClients,
)
from .devices import (
    Device,
)
from .enocean import EnOceanProxy
from .enocean_ha import EnOceanHa
from .enocean_tools import Capture, Captures
from .events import Event, EventLog
from .ha_mqtt import HaBridge
from .kinds import AppProxy
from .modbus import (
    ModbusProxy,
)
from .model import (
    AppConfig,
    Connection,
)
from .notify import Notifier
from .process import Ser2Net
from .replay import Replay
from .sessions import ClientSessions
from .store import Change, Store
from .trace import (
    Chunk,
    IncidentBuffer,
    TraceHub,
)
from .trend import Trend, Verdict

_LOGGER = logging.getLogger("device_proxy.controller")  # one name for all parts


@dataclass
class ApplyResult:
    changes: list[Change]
    rebuilt: list[str]  # names of the connections ser2net set up again
    disconnected: list[str]  # names of the connections whose clients had to reconnect


@dataclass
class Activity:
    """What the app sees of a connection between status reads."""

    kept_open: bool = False
    bytes_kept: int = 0  # read by the app's own client
    last_data: float = 0.0
    stuck_since: dict[str, float] = field(default_factory=dict)
    stuck_reported: set[str] = field(default_factory=set)


class ControllerState:
    store: Store
    known_clients: KnownClients
    prints_file: Path
    names_file: Path
    _kept_names: dict[str, tuple[str, str]]
    exclusive: dict[str, tuple[str, float]]
    events: EventLog
    sessions: ClientSessions
    config_file: Path
    custom_file: Path
    import_dir: Path
    config: AppConfig
    _written: dict[str, str]
    ser2net: Ser2Net
    admin: AdminClient
    present: dict[str, bool]
    status: dict[str, PortStatus]
    activity: dict[str, Activity]
    internal: set[str]
    _keepers: dict[str, asyncio.Task[None]]
    trace: TraceHub
    incidents: dict[str, IncidentBuffer]
    _incident_events: dict[str, deque[tuple[float, str]]]
    _incident_failed: set[str]
    _incident_names: dict[str, str]
    _silent: set[str]
    devices: list[Device]
    lan_ip: str | None
    lan_net: str | None
    client_since: dict[tuple[str, str], float]
    rates: dict[str, tuple[float, int, int, float, float]]
    line_errors: dict[str, dict[str, int] | None]
    _line_base: dict[str, dict[str, int]]
    line_seen: dict[str, dict[str, float]]
    latency: dict[str, str]
    ser2net_version: str
    notifier: Notifier
    jobs: dict[str, dict[str, object]]
    _tasks: set[asyncio.Task[None]]
    _restarts: list[float]
    _custom_invalid: bool
    _since: dict[tuple[str, str], float]
    _line_rise: dict[str, float]
    _paused: set[str]
    _auto: dict[str, list[Any]]
    _missing_cycled: set[str]
    _missing_failed: dict[str, tuple[int, float]]
    _left_off: dict[str, tuple[Connection, float]]
    _unwritten: bool
    proxies: dict[str, AppProxy]
    copying: set[str]
    _proxy_tasks: dict[str, asyncio.Task[None]]
    _proxy_failed: dict[str, float]
    health_file: Path
    _listened: set[tuple[str, str]]
    panel_url: str
    mqtt: HaBridge
    enocean_ha: EnOceanHa
    captures: Captures
    replay: Replay | None
    trend: Trend
    degraded: dict[str, Verdict]
    _judged: dict[str, float]
    _mqtt_task: asyncio.Task[None] | None
    _lock: asyncio.Lock
    last_change: dict[str, object] | None
    _stop: asyncio.Event
    _running: bool
    prints: dict[str, dict[str, str]]

    # configuration

    @property
    def uses_custom(self) -> bool:
        return self.config.settings.source == "custom"

    @property
    def active(self) -> tuple[Connection, ...]:
        """The form connections ser2net shares (none while the user's own file is used)."""
        return () if self.uses_custom else self.config.serial

    @property
    def with_device(self) -> tuple[Connection, ...]:
        """The connections in use that open a serial device (ser2net's and the proxies')."""
        return tuple(c for c in self.active + self.config.proxied if c.uses_device)

    def _connection(self, alias: str) -> Connection | None:
        return next((c for c in self.config.connections if c.alias == alias), None)

    if TYPE_CHECKING:  # defined in the part named after what they do

        async def apply(
            self, new: AppConfig | Callable[[AppConfig], AppConfig], source: str
        ) -> ApplyResult:
            raise NotImplementedError

        def _on_the_list(self, address: str) -> bool:
            raise NotImplementedError

        def _client_seen(self, connection_id: str | None, name: str, address: str) -> None:
            raise NotImplementedError

        async def _reconcile_proxies(self) -> list[str]:
            raise NotImplementedError

        def _serves(self, c: Connection, config: AppConfig | None = None) -> str:
            raise NotImplementedError

        def _capture_ends(self, proxy: EnOceanProxy) -> None:
            raise NotImplementedError

        async def _proxy_tick(self) -> None:
            raise NotImplementedError

        def port_problem(self, c: Connection, port: int | None = None) -> str | None:
            raise NotImplementedError

        def moved_to(self, c: Connection) -> list[dict[str, object]]:
            raise NotImplementedError

        async def _device_tick(self) -> None:
            raise NotImplementedError

        def _apply_latency(self, only: set[str] | None = None) -> None:
            raise NotImplementedError

        def _file_names(self) -> dict[str, str]:
            raise NotImplementedError

        def _trace_files(self) -> list[dict[str, object]]:
            raise NotImplementedError

        def trace_connection(self, file_name: str) -> str | None:
            raise NotImplementedError

        async def _trace_tick(self) -> None:
            raise NotImplementedError

        def _incident_event(self, event: Event) -> None:
            raise NotImplementedError

        def _incident_fault(
            self, connection_id: str, kind: str, text: str, *, lead: list[Chunk] | None = None
        ) -> None:
            raise NotImplementedError

        async def _save_incident(self, connection_id: str, *, now_over: bool = False) -> None:
            raise NotImplementedError

        async def _apply_ser2net(self) -> None:
            raise NotImplementedError

        async def _trend_tick(self) -> None:
            raise NotImplementedError

        async def read_status(self) -> None:
            raise NotImplementedError

        def _rate(self, alias: str, rx: int, tx: int, now: float) -> None:
            raise NotImplementedError

        def _lasting(
            self, connection_id: str, condition: str, active: bool, now: float
        ) -> float | None:
            raise NotImplementedError

        def _quiet_since(self, c: Connection, device_open: bool, now: float) -> float | None:
            raise NotImplementedError

        async def _notify_tick(self) -> None:
            raise NotImplementedError

        async def restart_connection(
            self, connection_id: str, source: str, *, usb: bool = False, power: bool = False
        ) -> dict[str, object]:
            raise NotImplementedError

        async def _silence_tick(self, now: float | None = None) -> None:
            raise NotImplementedError

        def _still_at_work(self, c: Connection, host: str, until: float) -> bool:
            raise NotImplementedError

        def _exclusive_info(self, connection_id: str) -> dict[str, object] | None:
            raise NotImplementedError

        async def end_exclusive(self, connection_id: str, reason: str = "by_hand") -> bool:
            raise NotImplementedError

        def enocean_switch(self, connection_id: str, to: str) -> dict[str, object]:
            raise NotImplementedError

        async def _end_replay(self) -> None:
            raise NotImplementedError

        def stop_capture(self) -> dict[str, object] | None:
            raise NotImplementedError

        def _capture_full(self, capture: Capture) -> None:
            raise NotImplementedError

        def _capture_failed(self, capture: Capture, error: str) -> None:
            raise NotImplementedError

        def _modbus_proxy(self, connection_id: str) -> ModbusProxy | None:
            raise NotImplementedError

        def working(self, c: Connection) -> bool:
            raise NotImplementedError

        async def _let_go(self, removed: set[str]) -> None:
            raise NotImplementedError

        def _reconcile_keepers(self) -> None:
            raise NotImplementedError
