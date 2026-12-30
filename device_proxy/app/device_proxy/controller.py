"""Ties the app together: configuration, ser2net, its admin socket, devices and events.

Saving a configuration writes ser2net.yaml and makes ser2net reload it. ser2net keeps a
changed connection as it was while clients are connected; those clients (and only those of
the changed connections) are disconnected so the change takes effect, the others stay.

ser2net slows all clients of a connection down when one of them stops reading; a client
whose queue stays full is reported (and its connection's clients disconnected, if set).
ser2net opens a device only while a client is connected; "keep open" makes the app one.

With the settings' source "custom" the user's own ser2net.yaml is used instead of the forms;
the form connections stay saved but unused (no device checks, no keep open).

The other kinds (Modbus, EnOcean; kinds.py) are not ser2net's: each such connection runs a proxy in
the app, whatever the source. Saving restarts only the proxies whose settings changed.

Controller is put together from the parts in controller_*.py; here are its setup, saving a
configuration and the loops.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import time
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import certs, custom, health, model, playback
from .addresses import host_lan
from .admin import AdminClient, AdminError, PortStatus
from .clients import (
    KnownClients,
    host_of,
    is_local,
    named_hosts,
    parse_connection_names,
    parse_names,
    plain_host,
)
from .config import blocks, changed, remaddr_without, render
from .controller_health import HealthPart
from .controller_incidents import IncidentsPart
from .controller_ports import PortsPart
from .controller_proxies import ProxiesPart
from .controller_restart import RestartPart
from .controller_snapshot import SnapshotPart
from .controller_state import _LOGGER, Activity, ApplyResult
from .controller_tools import ToolsPart
from .db import Database
from .devices import (
    Device,
    scan,
)
from .enocean_ha import EnOceanHa
from .enocean_tools import Captures
from .events import EventLog
from .ha_mqtt import HaBridge
from .importer import ImportResult, ReadError, conflicts, merge, read, read_file
from .kinds import PROXIED, AppProxy
from .modbus import (
    ModbusProxy,
)
from .model import (
    AppConfig,
    Connection,
    Settings,
    ValidationError,
    own_address,
)
from .notify import SHOWN_FILE, Notifier
from .onewire import OneWireProxy
from .process import Ser2Net
from .replay import Replay
from .sessions import ClientSessions
from .store import SaveError, Store, quiet, summary
from .tcp import TcpProxy
from .trace import (
    IncidentBuffer,
    TraceHub,
)
from .trend import Trend, Verdict

DEVICE_POLL = 2  # seconds between device checks
STATUS_POLL = 5  # seconds between status reads from ser2net
HOUSEKEEPING = 6 * 3600  # seconds between history clean-ups
TREND_POLL = 300  # seconds between looks at how the devices answer
TRACE_POLL = 0.5  # seconds between reads of the traces
NOTIFY_POLL = 5  # seconds between checks for notifications
MQTT_KEYS = (
    "mqtt_enabled",
    "mqtt_prefix",
    "mqtt_base",
    "mqtt_host",
    "mqtt_port",
    "mqtt_user",
    "mqtt_password",
    "mqtt_tls",
)
EXCLUSIVE_MAX = 240  # minutes one host may have a connection to itself
EXCLUSIVE_GRACE = 60  # minutes a maintenance waits past its end while its host is connected
PRINTS_FILE = Path("/data/device_prints.json")  # the adapter of each connection, see moved_to
IMPORT_DIR = Path("/config/import")  # a ser2net.yaml put here is taken over at start


class CustomError(ValueError):
    """The user's ser2net.yaml cannot be used; .check has the errors."""

    def __init__(self, check: custom.CustomCheck) -> None:
        super().__init__(", ".join(e["code"] for e in check.errors))
        self.check = check


class Controller(
    IncidentsPart,
    HealthPart,
    ToolsPart,
    RestartPart,
    SnapshotPart,
    ProxiesPart,
    PortsPart,
):
    def __init__(
        self,
        store: Store,
        events: EventLog,
        config_file: Path,
        *,
        custom_file: Path = custom.PATH,
        import_dir: Path = IMPORT_DIR,
        trace: TraceHub | None = None,
        known_clients: KnownClients | None = None,
        prints_file: Path = PRINTS_FILE,
        notify_file: Path | None = SHOWN_FILE,
    ) -> None:
        self.store = store
        self.known_clients = known_clients or KnownClients()
        self.prints_file = prints_file
        # maintenance: connection id → (the one host that may connect, until when); ends with
        # an app restart, so access always comes back
        self.exclusive: dict[str, tuple[str, float]] = {}
        try:  # the adapter each connection had last, to find it again on another port
            self.prints: dict[str, dict[str, str]] = json.loads(prints_file.read_text())
        except (OSError, ValueError):
            self.prints = {}
        self.events = events
        self.sessions = ClientSessions(events.db)
        self.config_file = config_file
        self.custom_file = custom_file
        self.import_dir = import_dir
        self.config = store.load()
        self._written: dict[str, str] = {}  # what ser2net got last: alias → block
        self.ser2net = Ser2Net(config_file, on_exit=self._ser2net_ended)
        self.admin = AdminClient(self._admin_event)
        self.present: dict[str, bool] = {}
        self.status: dict[str, PortStatus] = {}  # alias → last status from ser2net
        self.activity: dict[str, Activity] = {}  # connection id → activity
        self.internal: set[str] = set()  # addresses of the app's own clients
        self._keepers: dict[str, asyncio.Task[None]] = {}
        self.trace = trace or TraceHub()
        # connection id → (its name, safe for a file; the one its recordings have)
        self.names_file = prints_file.with_name("file_names.json")
        self._kept_names = self._load_names()
        # connection id → its lead and running capture, for those with incident switched on
        self.incidents: dict[str, IncidentBuffer] = {}
        self._incident_events: dict[str, deque[tuple[float, str]]] = {}
        self._incident_failed: set[str] = set()  # warned: could not be written
        # the file name of each capture, for one whose connection is deleted while it runs
        self._incident_names: dict[str, str] = {}
        self._silent: set[str] = set()  # without data: has had its trigger for this silence
        self.devices: list[Device] = []
        self.lan_ip: str | None = None
        self.lan_net: str | None = None
        self.client_since: dict[tuple[str, str], float] = {}  # (alias, address) → time
        self.rates: dict[str, tuple[float, int, int, float, float]] = {}  # alias → t, rx, tx, r/s
        self.line_errors: dict[str, dict[str, int] | None] = {}  # connection id → since start
        self._line_base: dict[str, dict[str, int]] = {}
        # line errors marked as seen in the app: the counts then and when; gone with the base
        self.line_seen: dict[str, dict[str, float]] = {}
        self.latency: dict[str, str] = {}  # connection id → result of set_low_latency
        self.ser2net_version = ""
        self.notifier = Notifier(path=notify_file)
        self.jobs: dict[str, dict[str, object]] = {}  # tool runs: id → state
        self._tasks: set[asyncio.Task[None]] = set()  # the tool runs' tasks
        self._presses: set[asyncio.Task[None]] = set()  # buttons pressed in Home Assistant
        self._pressing = asyncio.Lock()  # one after the other
        self._restarts: list[float] = []
        self._custom_invalid = False
        self._since: dict[tuple[str, str], float] = {}  # (connection id, condition) → since
        self._line_rise: dict[str, float] = {}  # connection id → last rise of line errors
        self._paused: set[str] = set()  # connections a tool or a restart has taken over
        # automatic restarts without data: connection id → [last restart, count, gave up]
        self._auto: dict[str, list[Any]] = {}
        self._missing_cycled: set[str] = set()  # power cycled for a missing device, once
        # connection id → [failed cycles that did not switch off, when the last one was]
        self._missing_failed: dict[str, tuple[int, float]] = {}
        # switch → (connection, last asked): switched off, and did not come back on
        self._left_off: dict[str, tuple[Connection, float]] = {}
        self._unwritten = False  # ser2net's file is older than the configuration
        self.proxies: dict[str, AppProxy] = {}  # connection id → running proxy
        self.copying: set[str] = set()  # test connections whose recording is being copied
        self._proxy_tasks: dict[str, asyncio.Task[None]] = {}
        self._proxy_failed: dict[str, float] = {}  # connection id → when its proxy ended
        self.health_file = health.HEALTH_FILE
        self._listened: set[tuple[str, str]] = set()  # (connection id, port): has listened
        self.events.listeners.append(lambda event: self.mqtt.send_event(event))
        self.events.listeners.append(self._incident_event)
        self.panel_url = ""  # the link to this app in Home Assistant, for its devices
        self.mqtt = HaBridge(self)
        self.enocean_ha = EnOceanHa(self)
        self.captures = Captures(self.trace.record_dir)
        self.captures.on_full = self._capture_full
        self.captures.on_failed = self._capture_failed
        self.replay: Replay | None = None
        self.trend = Trend(events.db)
        self.degraded: dict[str, Verdict] = {}  # connection id → what is worse than usual
        self._judged: dict[str, float] = {}  # connection id → when that was last looked at
        self._mqtt_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.last_change: dict[str, object] | None = None  # see apply()
        self._stop = asyncio.Event()
        self._running = False  # start() has begun: MQTT may be started

    def _runtime(self) -> tuple[str, dict[str, str]]:
        if not self.uses_custom:
            config = self._for_ser2net(self.config)
            return render(config), blocks(config)
        try:
            text = read_file(self.custom_file)
        except OSError as err:
            self.events.emit(
                "error", "custom_invalid", errors=[{"code": "unreadable", "error": str(err)}]
            )
            self._custom_invalid = True
            return render(AppConfig()), {}
        check = custom.check(text)
        if not check.ok:
            self.events.emit("error", "custom_invalid", errors=check.errors)
            self._custom_invalid = True
            return render(AppConfig()), {}  # admin socket only, nothing shared
        self._custom_invalid = False
        return custom.runtime(text, check.version), custom.blocks(text)

    def write_config(self) -> None:
        self._unwritten = True
        text, written = self._runtime()
        tmp = self.config_file.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.config_file)
        self._written = written  # only what ser2net can read
        self._unwritten = False
        _LOGGER.debug("Configuration for ser2net:\n%s", text)

    def apply_log_level(self) -> None:
        level = logging.DEBUG if self.config.settings.log_level == "debug" else logging.INFO
        logging.getLogger().setLevel(level)

    def _names(self, alias: str) -> tuple[str | None, str]:
        c = None if self.uses_custom else self._connection(alias)
        return (c.id, c.name) if c else (None, alias)

    async def start(self, stop: asyncio.Event) -> None:
        self._stop, self._running = stop, True
        self.apply_log_level()
        self.trace.prepare()
        self.lan_ip, self.lan_net = await asyncio.to_thread(host_lan)
        model.HOST_NETWORK = self.lan_net  # before the first ser2net.yaml and proxy
        self.write_config()
        await self.import_folder()
        active = [c for c in self.config.connections if c.enabled]
        self.events.emit(
            "info",
            "app_started",
            version=os.environ.get("APP_VERSION", "dev"),
            connections=len(self.config.connections),
            active=len(active),
        )
        for c in self.config.proxied:
            self.events.emit(
                "info",
                f"{c.kind}_loaded",
                connection=c.id,
                name=c.name,
                state="active" if c.enabled else "disabled",
                **PROXIED[c.kind].loaded(c),
            )
        for c in self.config.serial:
            self.events.emit(
                "info",
                "connection_loaded",
                connection=c.id,
                name=c.name,
                state="active" if c.enabled else "disabled",
                device=c.device,
                format=c.serial_format,
                mode=c.mode,
                port=c.port,
                max_clients=c.max_clients,
            )
        self._reconcile_keepers()
        await self._reconcile_proxies()
        await self.enocean_ha.update()
        self.devices = scan()
        self._apply_latency()
        self.ser2net_version = await self.ser2net.version()
        self._start_mqtt()
        try:
            await asyncio.gather(
                self.ser2net.run(stop),
                self.admin.run(stop),
                self._loop(stop, TRACE_POLL, self._trace_tick),
                self._loop(stop, DEVICE_POLL, self._device_tick),
                self._loop(stop, NOTIFY_POLL, self._notify_tick),
                self._loop(stop, STATUS_POLL, self.read_status),
                self._loop(stop, STATUS_POLL, self._proxy_tick),
                self._loop(stop, STATUS_POLL, self._silence_tick),
                self._loop(stop, STATUS_POLL, self._sessions_tick),
                self._loop(stop, HOUSEKEEPING, self._housekeeping),
                self._loop(stop, STATUS_POLL, self._report_problems),
                self._loop(stop, TREND_POLL, self._trend_tick),
            )
        finally:
            # also when one of them failed: the others and MQTT end too, and the app exits
            # (and is started again) instead of serving the panel without its proxies
            stop.set()
            self.events.emit("info", "app_stopped")
            for task in self._keepers.values():
                task.cancel()
            for task in self._proxy_tasks.values():
                task.cancel()
            await asyncio.gather(*self._proxy_tasks.values(), return_exceptions=True)
            await self._end_replay()
            self.sessions.shutdown()
            for connection_id in list(self.incidents):
                await self._save_incident(connection_id, now_over=True)
            await self.enocean_ha.stop()
            if self._mqtt_task is not None:
                await asyncio.gather(self._mqtt_task, return_exceptions=True)
            # to their end: a power cycle still has to switch the device on again
            await asyncio.gather(*self._presses, return_exceptions=True)
            await self._switch_back_on(float("inf"))

    async def apply(
        self, new: AppConfig | Callable[[AppConfig], AppConfig], source: str
    ) -> ApplyResult:
        """Save and use a new configuration (already validated). A function builds it from
        the configuration as it is once this change has its turn, so changes made at the
        same time do not overwrite each other."""
        async with self._lock:
            old, before = self.config, self._written
            self._file_names()  # noted before one of them may go
            if callable(new):
                new = new(old)
            self._refuse_flips(old, new)
            working = [c.id for c in old.connections if not c.is_test and self.working(c)]
            version = self.store.latest_id()
            items = self.store.save(old, new, source)
            tests_only = old.settings == new.settings and [
                c for c in old.connections if not c.is_test
            ] == [c for c in new.connections if not c.is_test]
            if items and not quiet(items) and not tests_only:
                # the configuration before, while it is the last change: what to go back to
                # when a connection that worked stops working (the panel offers it)
                self.last_change = (
                    {"ts": time.time(), "version": version, "working": working}
                    if version is not None
                    else None
                )
            self.config = new
            self.events.debounce_count = new.settings.debounce_count
            self.events.window = new.settings.debounce_minutes * 60
            touched: set[str] = set()
            disconnected: list[str] = []
            # saved: whatever fails now, the proxies and entities still follow the new
            # configuration, and the history has the change
            try:
                self.known_clients.named(self._named_hosts(new.settings))
                try:
                    self.write_config()
                except OSError as err:
                    raise SaveError(
                        err.errno,
                        f"configuration saved, but not written for ser2net: {err.strerror or err}",
                    ) from err
                touched = changed(before, self._written)
                self.apply_log_level()
                self._apply_latency()
                if [getattr(old.settings, k) for k in MQTT_KEYS] != [
                    getattr(new.settings, k) for k in MQTT_KEYS
                ]:
                    await self._restart_mqtt()
                if touched and self.ser2net.running:
                    await self._let_go(before.keys() - self._written.keys())
                    disconnected = await self._reload(touched)
            finally:
                try:
                    self._reconcile_keepers()
                    restarted = await self._reconcile_proxies()
                    # after the proxies stopped: none writes a removed one's again
                    kept = {c.id for c in new.connections}
                    if {c.id for c in old.connections} - kept:
                        certs.Pins().prune(kept)
                    self._drop_recordings(old, new, source)
                    await self.enocean_ha.update()
                finally:
                    if items:
                        self.events.emit(
                            "info", "config_changed", summary=summary(items), changes=items
                        )
            names = sorted(self._names(alias)[1] for alias in touched if alias in self._written)
            names += sorted(
                c.name for c in old.connections if c.alias in touched and not new.connection(c.id)
            )
            names += sorted(restarted)
            return ApplyResult(items, names, disconnected)

    @staticmethod
    def _refuse_flips(old: AppConfig, new: AppConfig) -> None:
        """A connection stays what it is, a test or a real one, however the change comes
        (the form, a backup, an earlier version): clients, history and entities know it."""
        for index, c in enumerate(new.connections):
            previous = old.connection(c.id)
            if previous is not None and previous.is_test != c.is_test:
                key = f"connections.{index}.link"
                raise ValidationError(
                    {key: "a connection cannot become a test connection or stop being one"}
                )

    def _drop_recordings(self, old: AppConfig, new: AppConfig, source: str) -> None:
        """The copies go with their connections. Going back to an earlier state keeps those
        a kept version still names, to come forward again."""
        gone = {c.id for c in old.connections if c.is_test} - {c.id for c in new.connections}
        if gone and source == "restore":
            named = self.store.test_ids()
            gone = set() if named is None else gone - named
        playback.drop(gone)

    def effects(self, new: AppConfig) -> list[dict[str, object]]:
        """What saving new would do to the running connections, decided as apply() decides
        it but without doing it: the ones set up again or stopped, each with the clients
        that have to connect again. Connections that only start are left out."""
        found: list[dict[str, object]] = []
        if not self.uses_custom and new.settings.source != "custom":  # the own file: its page
            after = blocks(self._for_ser2net(new))
            for alias in sorted(changed(self._written, after)):
                if alias not in self._written:
                    continue
                port = self.status.get(alias)
                clients = [
                    cl for cl in (port.clients if port else []) if cl.address not in self.internal
                ]
                found.append(
                    {
                        "name": self._names(alias)[1],
                        "effect": "restart" if alias in after else "stop",
                        "clients": len(clients),
                    }
                )
        listen = new.settings.access
        wanted = {c.id: c for c in new.proxied if c.enabled}
        for connection_id, proxy in self.proxies.items():
            c = wanted.get(connection_id)
            if (
                c is not None
                and proxy.key == PROXIED[c.kind].restart_key(c, listen)
                and bool(self._serves(c, new)) == bool(getattr(proxy, "serves", ""))
            ):
                continue
            found.append(
                {
                    "name": proxy.c.name if c is None else c.name,
                    "effect": "stop" if c is None else "restart",
                    "clients": len(proxy.clients),
                }
            )
        return found

    async def check_custom(self, text: str) -> custom.CustomCheck:
        """The file as it is, and the ports the app's proxies hold already (in a thread: a
        large file must not stop the proxies)."""
        ports = {c.port: c.name for c in self.config.proxied if c.enabled}
        return await asyncio.to_thread(custom.check, text, ports)

    async def save_custom(self, text: str, *, use: bool) -> ApplyResult:
        """Save the user's own ser2net.yaml; with use=True switch to it."""
        check = await self.check_custom(text)
        if not check.ok:
            raise CustomError(check)

        def build(config: AppConfig) -> AppConfig:
            # in turn with other changes: the file and the settings as they are by then
            self.custom_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.custom_file.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.custom_file)
            if not use:
                return config
            return replace(config, settings=replace(config.settings, source="custom"))

        result = await self.apply(build, "custom")
        self.events.emit("info", "custom_saved", connections=len(check.connections))
        return result

    # import

    async def preview(self, text: str) -> tuple[ImportResult, dict[str, dict[str, str]]]:
        """What an import would bring, and the existing connections each item collides with."""
        result = await asyncio.to_thread(read, text)  # a large file must not stop the proxies
        # also with an item before it in the same file (two ports on one serial device)
        seen, found = list(self.config.connections), {}
        for item in result.items:
            found[item.alias] = conflicts(AppConfig(connections=tuple(seen)), item)
            if item.connection is not None:
                seen.append(item.connection)
        return result, found

    async def imported(
        self,
        text: str,
        *,
        replace_all: bool,
        take: set[str] | None = None,
        on_conflict: dict[str, str] | None = None,
    ) -> AppConfig:
        """The configuration an import would make, without saving it (as run_import builds it)."""
        result = await asyncio.to_thread(read, text)
        wanted = take if take is not None else {i.alias for i in result.items if i.connection}
        return merge(
            self.config, result, replace_all=replace_all, take=wanted, on_conflict=on_conflict or {}
        )

    async def run_import(
        self,
        text: str,
        *,
        replace_all: bool,
        take: set[str] | None = None,
        on_conflict: dict[str, str] | None = None,
    ) -> ApplyResult:
        result = await asyncio.to_thread(read, text)
        wanted = take if take is not None else {i.alias for i in result.items if i.connection}
        built: list[AppConfig] = []

        def build(config: AppConfig) -> AppConfig:
            merged = merge(
                config, result, replace_all=replace_all, take=wanted, on_conflict=on_conflict or {}
            )
            built.append(merged)
            return merged

        before = {c.id: c for c in self.config.connections}
        applied = await self.apply(build, "import")
        # added, or replaced (a replacing item keeps the old id): taken over either way
        taken = [c for c in built[-1].connections if before.get(c.id) != c]
        self.events.emit(
            "info",
            "imported",
            taken=len(taken),
            skipped=len(result.items) - len(taken),
            notes=sum(len(i.notes) for i in result.items),
        )
        return applied

    async def import_folder(self) -> None:
        """Take over a ser2net.yaml, an old ser2net.conf or a modbus-proxy.yaml (options of
        ha-modbusproxy) put into the config folder's import/ (merge, no overwrite)."""
        names = ("ser2net.yaml", "ser2net.conf", "modbus-proxy.yaml")
        found = [self.import_dir / n for n in names]
        source = next((f for f in found if f.is_file()), None)
        if source is None:
            return
        try:
            text = read_file(source)
            result, collisions = await self.preview(text)
            for item in result.items:
                for note in item.notes:
                    _LOGGER.info("Import %s: %s", item.alias, note)
                if collisions.get(item.alias):
                    _LOGGER.warning(
                        "Import %s: skipped, collides with %s", item.alias, collisions[item.alias]
                    )
            for note in result.notes:
                _LOGGER.info("Import: %s", note)
            await self.run_import(text, replace_all=False)
        except (OSError, ValueError, ValidationError) as err:  # ReadError is a ValueError
            note = err.note if isinstance(err, ReadError) else {"code": "error", "error": str(err)}
            self.events.emit("error", "import_failed", error=note)
            return
        done = source.with_name(f"{source.name}.imported-{int(time.time())}")
        try:
            source.replace(done)
        except OSError as err:  # taken over all the same; the next start skips what collides
            _LOGGER.warning("%s taken over, but not renamed: %s", source.name, err)

    async def _reload(self, touched: set[str]) -> list[str]:
        try:
            await self.admin.reload()
        except AdminError as err:
            _LOGGER.warning("Reload over the admin socket failed (%s), sending SIGHUP", err)
            self.ser2net.reload()
            return []
        disconnected = []
        try:
            for port in await self.admin.showport():
                if port.alias in touched and port.clients and port.pending != "retained":
                    await self.admin.disconnect(port.alias)
                    count = self._others(port)
                    if not count:  # only the app's own keep-open client
                        continue
                    connection_id, name = self._names(port.alias)
                    disconnected.append(name)
                    self.events.emit(
                        "info",
                        "clients_reconnect",
                        connection=connection_id,
                        name=name,
                        count=count,
                    )
        except AdminError as err:
            _LOGGER.warning("Could not check the changed connections: %s", err)
        return disconnected

    def _others(self, port: PortStatus) -> int:
        """The clients of a port without the app's own."""
        return sum(cl.address not in self.internal for cl in port.clients)

    # events from ser2net

    def _admin_event(self, kind: str, alias: str, address: str) -> None:
        if address in self.internal:
            _LOGGER.debug("Own client %s: %s on %s", address, kind, alias)
            return
        connection_id, name = self._names(alias)
        if kind == "new connection":
            self.client_since[(alias, address)] = time.time()
        else:
            self.client_since.pop((alias, address), None)
            self.known_clients.touch(address, name)
            self.sessions.disconnected(address, connection_id or alias)
        event = "client_connected" if kind == "new connection" else "client_disconnected"
        self.events.emit("info", event, connection=connection_id, name=name, address=address)
        if event == "client_connected":
            self._client_seen(connection_id, name, address)
            if self._on_the_list(address):
                self.sessions.connected(address, connection_id or alias, name)

    def _on_the_list(self, address: str) -> bool:
        """A host the card Clients can show; a scan of the network does not fill the history."""
        host = plain_host(host_of(address))
        known = self.known_clients
        return host in known.known or host in known.new or is_local(host, self.lan_ip)

    def _client_seen(self, connection_id: str | None, name: str, address: str) -> None:
        names = self._named_hosts(self.config.settings)
        if self.known_clients.seen(address, name, names, self.lan_ip):
            self.events.emit(
                "warning", "client_new", connection=connection_id, name=name, address=address
            )

    @staticmethod
    def _named_hosts(settings: Settings) -> set[str]:
        return named_hosts(
            parse_names(settings.client_names),
            parse_connection_names(settings.connection_client_names),
        )

    def acknowledge_client(self, host: str) -> bool:
        return self.known_clients.acknowledge(host)

    async def block_client(self, host: str) -> bool:
        """Keep this host out of every connection; its clients are disconnected at once. With
        ser2net all clients of a connection reconnect: it cannot drop a single one. True when
        the block does not reach serial ports: those of the own ser2net.yaml, which ser2net
        gets as it is."""
        host = plain_host(host)
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise ValueError("an IP address") from None
        if is_local(host, self.lan_ip) or own_address(host):
            raise ValueError("Home Assistant, its apps and this host cannot be blocked")
        if any(host == only for only, _ in self.exclusive.values()):
            raise ValueError("this host is in maintenance")
        serial_unaffected = self.uses_custom and bool(self._written)
        if not self.known_clients.block(host):
            return serial_unaffected
        for proxy in self.proxies.values():
            proxy.disconnect_host(host)
        if self.replay is not None:
            self.replay.disconnect_host(host)
        kind = "client_blocked_not_custom" if serial_unaffected else "client_blocked"
        try:
            await self._apply_ser2net()
        finally:  # blocked, also when ser2net's file waits for room on the disk
            self.events.emit("info", kind, address=host)
        return serial_unaffected

    async def unblock_client(self, host: str) -> bool:
        if not self.known_clients.unblock(host):
            return False
        try:
            await self._apply_ser2net()
        finally:
            self.events.emit("info", "client_unblocked", address=host)
        return True

    def _ser2net_ended(self, code: int | None, delay: float) -> None:
        if error := self.ser2net.start_error:
            self.events.emit("error", "ser2net_start_failed", error=error, delay=delay)
        else:
            self.events.emit("warning", "ser2net_restart", code=code, delay=delay)
        now = time.time()
        self._restarts = [t for t in self._restarts if now - t < 600] + [now]

    # MQTT

    def _start_mqtt(self) -> None:
        if not self._running:
            return  # a change saved before start(): start() starts MQTT with it
        self.mqtt = HaBridge(self)
        self._mqtt_task = asyncio.create_task(self.mqtt.run(self._stop))

    async def _restart_mqtt(self) -> None:
        if self._mqtt_task is not None and not self._mqtt_task.done():
            keep = set(HaBridge(self).configs()) if self.config.settings.mqtt_enabled else set()
            try:
                await asyncio.wait_for(self.mqtt.clear(keep), 5)
            except Exception as err:  # the broker is away: the next start clears what it can
                _LOGGER.info("MQTT: old entities not cleared: %s", err)
        if self._mqtt_task is not None:
            self._mqtt_task.cancel()
            try:
                await self._mqtt_task
            except asyncio.CancelledError:
                pass
            except Exception:  # how the old one ended must not stop the new settings
                _LOGGER.exception("MQTT had stopped with an error")
        self._start_mqtt()

    def acknowledge(self, connection_id: str, what: str) -> None:
        """Trouble seen in the app: its counters from 0 again, or the last error hidden
        until the next one; for everyone who looks, until the proxy starts anew."""
        proxy = self.proxies.get(connection_id)
        if isinstance(proxy, (ModbusProxy, OneWireProxy, TcpProxy)):
            proxy.acknowledge(what)
            return
        counts = self.line_errors.get(connection_id)
        if proxy is not None or counts is None:
            raise ValueError("the connection is not active")
        if what != "counters":
            raise ValueError("a serial connection has only counters")
        self.line_seen[connection_id] = {**counts, "at": time.time()}

    async def disconnect_clients(self, connection_id: str, source: str) -> int:
        """Close the connections of all clients of a connection; they may connect again."""
        c = self.config.connection(connection_id)
        if c is None or not c.enabled:
            raise ValueError("the connection is not active")
        proxy = self.proxies.get(connection_id)
        if proxy is not None:
            count = proxy.disconnect_clients()
        elif c.kind == "serial" and not self.uses_custom:
            try:
                ports = await self.admin.showport(c.alias)
                count = sum(self._others(p) for p in ports)
                if any(p.clients for p in ports):
                    await self.admin.disconnect(c.alias)
            except AdminError as err:  # ser2net (re)starting: a 409 for the panel, not a 500
                raise ValueError(f"ser2net: {err}") from None
        else:
            raise ValueError("the connection is not active")
        self.events.emit(
            "info", "clients_disconnected", connection=c.id, name=c.name, count=count, by=source
        )
        return count

    # maintenance: one host alone

    def _for_ser2net(self, config: AppConfig) -> AppConfig:
        """ser2net's connections keep the blocked hosts out, and those in maintenance accept
        their one host only."""
        if blocked := list(self.known_clients.blocked):
            for port in config.connections:
                if port.kind == "serial":
                    limit = remaddr_without(port, config.settings.access, blocked)
                    config = config.with_connection(replace(port, remaddr=limit))
        for connection_id, (host, _) in self.exclusive.items():
            c = config.connection(connection_id)
            if c is not None and c.kind == "serial":
                net = f"{host}/128" if ":" in host else f"{host}/32"
                # not kept open meanwhile: the app's own client (127.0.0.1) is a host too
                config = config.with_connection(replace(c, remaddr=net, keep_open=False))
        return config

    def _still_at_work(self, c: Connection, host: str, until: float) -> bool:
        """ser2net disconnects the clients of a connection whose remaddr changes, the host of
        the maintenance too: so the maintenance waits for it to leave (EXCLUSIVE_GRACE at
        most). The app's own proxies keep it connected when the maintenance ends."""
        if c.kind != "serial" or time.time() >= until + EXCLUSIVE_GRACE * 60:
            return False
        port = self.status.get(c.alias)
        return port is not None and any(
            plain_host(host_of(cl.address)) == host for cl in port.clients
        )

    def _exclusive_info(self, connection_id: str) -> dict[str, object] | None:
        if connection_id not in self.exclusive:
            return None
        host, until = self.exclusive[connection_id]
        c = self.config.connection(connection_id)
        # ser2net's: past its time it waits for the host to leave, until "latest" at most
        latest = until + EXCLUSIVE_GRACE * 60 if c is not None and c.kind == "serial" else until
        return {"host": host, "until": until, "latest": latest}

    async def set_exclusive(self, connection_id: str, host: str, minutes: int) -> None:
        """Only this host may use the connection for a while, e.g. a service tool or a
        firmware update; the other clients are disconnected and kept out."""
        c = self.config.connection(connection_id)
        if c is None or not c.enabled:
            raise ValueError("the connection is not active")
        try:
            host = str(ipaddress.ip_address(host))
        except ValueError:
            raise ValueError("an IP address") from None
        if host in self.known_clients.blocked:
            raise ValueError("this host is blocked")
        if not 1 <= minutes <= EXCLUSIVE_MAX:
            raise ValueError(f"1 to {EXCLUSIVE_MAX} minutes")
        if c.kind == "serial" and self.uses_custom:
            raise ValueError("not with an own ser2net.yaml")
        self.exclusive[connection_id] = (host, time.time() + minutes * 60)
        try:
            await self._apply_exclusive(connection_id)
        finally:
            self.events.emit(
                "info", "exclusive_on", connection=c.id, name=c.name, host=host, minutes=minutes
            )

    async def end_exclusive(self, connection_id: str, reason: str = "by_hand") -> bool:
        if self.exclusive.pop(connection_id, None) is None:
            return False
        try:
            await self._apply_exclusive(connection_id)
        finally:
            c = self.config.connection(connection_id)
            self.events.emit(
                "info",
                "exclusive_off",
                connection=connection_id,
                name=c.name if c else connection_id,
                reason=reason,
            )
        return True

    async def _apply_exclusive(self, connection_id: str) -> None:
        host = self.exclusive[connection_id][0] if connection_id in self.exclusive else None
        proxy = self.proxies.get(connection_id)
        if proxy is not None:
            proxy.only = host
            if host:
                proxy.disconnect_clients(keep=host)
            return
        self._reconcile_keepers()  # none during the maintenance of a serial connection
        await self._apply_ser2net()

    async def _apply_ser2net(self) -> None:
        async with self._lock:  # a remaddr changes, the clients of that connection reconnect
            before = self._written
            try:
                self.write_config()
            except OSError as err:  # _proxy_tick tries again
                raise SaveError(
                    err.errno, f"not written for ser2net yet: {err.strerror or err}"
                ) from err
            touched = changed(before, self._written)
            if touched and self.ser2net.running:
                await self._reload(touched)

    def in_turn(self, press: Coroutine[Any, Any, None]) -> None:
        """Runs a button press beside the MQTT task, which must not wait for it: a restart
        takes the configuration lock, and new MQTT settings hold it while they end that
        task (a deadlock otherwise)."""

        async def run() -> None:
            async with self._pressing:
                await press

        task = asyncio.create_task(run())
        self._presses.add(task)
        task.add_done_callback(self._presses.discard)

    async def press(self, connection_id: str, action: str) -> None:
        """A button of the connection's device in Home Assistant (MQTT)."""
        if action == "disconnect":
            await self.disconnect_clients(connection_id, "mqtt")
        elif action in ("restart", "usb_reset"):
            await self.restart_connection(connection_id, "mqtt", usb=action == "usb_reset")
        elif action == "power_cycle":
            await self.restart_connection(connection_id, "mqtt", power=True)
        elif action in ("to_fallback", "to_main"):
            self.enocean_switch(connection_id, action.removeprefix("to_"))
        else:
            raise ValueError(f"no such button: {action}")

    # housekeeping

    async def _sessions_tick(self) -> None:
        live: dict[tuple[str, str], tuple[int, int]] = {}
        for alias, port in self.status.items():
            connection = self._names(alias)[0] or alias
            for cl in port.clients:
                if cl.address not in self.internal:
                    live[(connection, cl.address)] = (cl.bytes_to_client, cl.bytes_from_client)
        for connection_id, proxy in self.proxies.items():
            client_row = PROXIED[proxy.c.kind].client_row
            for row in map(client_row, proxy.clients.values()):
                live[(connection_id, row["address"])] = (
                    row["bytes_to_client"],
                    row["bytes_from_client"],
                )
        # without ser2net's answer nobody can say who is gone
        self.sessions.tick(live, check_gone=self.admin.connected.is_set())

    async def _report_problems(self) -> None:
        """What went wrong before the events could say so, or below them."""
        sources: list[Store | KnownClients | Database] = [self.store, self.known_clients]
        if self.events.db is not None:
            sources.append(self.events.db)
        for source in sources:
            found, source.problems = source.problems, []
            for kind, params in found:
                self.events.emit("error", kind, **params)

    async def _housekeeping(self) -> None:
        days = self.config.settings.history_days
        self.sessions.prune(days)
        if removed := self.events.prune(days):
            _LOGGER.info("History: %s entries older than %s days removed", removed, days)
        self._drop_orphan_recordings()

    def _drop_orphan_recordings(self) -> None:
        """Copies neither the configuration nor a kept version names (e.g. after a version
        aged out, or a crash while one was made)."""
        if (named := self.store.test_ids()) is None:
            return
        named |= {c.id for c in self.config.connections if c.is_test} | self.copying
        playback.drop_others(named)

    @staticmethod
    async def _loop(
        stop: asyncio.Event, seconds: float, step: Callable[[], Awaitable[None]]
    ) -> None:
        while not stop.is_set():
            try:
                await step()
            except Exception:  # a failing step must not stop the others
                _LOGGER.exception("Background step %s failed", getattr(step, "__name__", step))
            try:
                await asyncio.wait_for(stop.wait(), seconds)
            except TimeoutError:
                pass
