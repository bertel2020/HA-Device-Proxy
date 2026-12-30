"""What is wrong or getting worse, and the notifications about it."""

from __future__ import annotations

import re
import time

from . import i18n
from .controller_state import ControllerState
from .enocean import EnOceanProxy
from .modbus import (
    ModbusProxy,
)
from .model import (
    Connection,
)
from .onewire import OneWireProxy
from .onewire_bus import parse_names as parse_onewire_names
from .trend import RECENT, Counters, Verdict

NOTIFY_EACH_CLIENT = 5  # more new clients than this: one notification for all of them
DUTY_NOTE = 80  # % of the EnOcean duty cycle limit: notification
NOTES = i18n.section("notifications")
REASONS = i18n.section("reasons")  # why a gateway went on through its fallback, or not


class HealthPart(ControllerState):
    # devices that slowly get worse

    async def _trend_tick(self) -> None:
        self.watch_trend(time.time())

    def watch_trend(self, now: float) -> None:
        self.trend.prune(now)
        watched = {
            c.id for c in self.config.reported if c.kind == "modbus" and c.link != "rtu_listen"
        }
        for connection_id in list(self.degraded):
            judged = self._judged.get(connection_id, now)
            if connection_id not in watched or now - judged > RECENT * 3600:
                del self.degraded[connection_id]  # nothing left to say it about
        for c in self.config.reported:
            proxy = self.proxies.get(c.id)
            if not isinstance(proxy, ModbusProxy) or c.link == "rtu_listen":
                continue  # listening asks nothing: no answer times of its own
            stats = proxy.stats
            counted = Counters(stats.timed, stats.time_sum, stats.lost)
            away = proxy.reachable is False
            self.trend.sample(c.id, stats, counted, now, keep=not away)
            was = self.degraded.get(c.id, Verdict())
            verdict = None if away else self.trend.judge(c.id, now, was)
            if verdict is None:
                continue  # too little to tell: what was said stays
            self.degraded[c.id], self._judged[c.id] = verdict, now
            self._say_trend(c, was, verdict)

    def _say_trend(self, c: Connection, was: Verdict, now: Verdict) -> None:
        def say(level: str, kind: str, **params: object) -> None:
            self.events.emit(level, kind, connection=c.id, name=c.name, **params)

        if now.slower and not was.slower:
            ms, usual = now.slower
            say("warning", "response_slower", ms=round(ms), usual=round(usual))
        if now.failing and not was.failing:
            share, usual = now.failing
            say("warning", "response_failing", share=round(share * 100), usual=round(usual * 100))
        if (was.slower or was.failing) and not (now.slower or now.failing):
            say("info", "response_normal")

    # notifications

    def _lasting(
        self, connection_id: str, condition: str, active: bool, now: float
    ) -> float | None:
        """Since when the condition holds (None when it does not)."""
        key = (connection_id, condition)
        if not active:
            self._since.pop(key, None)
            return None
        return self._since.setdefault(key, now)

    def problems(self, now: float | None = None) -> dict[str, tuple[str, str]]:
        """The notifications there should be right now: id → (title, message)."""
        now = time.time() if now is None else now
        settings = self.config.settings
        texts = NOTES[settings.notify_language]
        reasons = REASONS[settings.notify_language]
        found: dict[str, tuple[str, str]] = {}

        def add(key: str, kind: str, **values: object) -> None:
            title, message = texts[kind]
            found[key] = (title.format(**values), message.format(**values))

        def clock(ts: float) -> str:
            return time.strftime("%d.%m. %H:%M", time.localtime(ts))

        if settings.notify_new_clients and len(self.known_clients.new) > NOTIFY_EACH_CLIENT:
            add("device_proxy_new_clients", "new_clients", count=len(self.known_clients.new))
        elif settings.notify_new_clients:
            for host, entry in self.known_clients.new.items():
                add(
                    f"device_proxy_client_{re.sub(r'[^0-9a-f]', '_', host.lower())}",
                    "new_client",
                    host=host,
                    address=entry.get("address", host),
                    name=entry.get("connection", "?"),
                    since=clock(float(str(entry.get("first", now)))),
                )

        for c in self.config.reported:
            proxy = self.proxies.get(c.id)
            if proxy is None:
                continue
            worse = self.degraded.get(c.id)
            if settings.notify_degraded and worse and worse.slower:
                ms, usual = worse.slower
                add(
                    f"device_proxy_{c.id}_slower",
                    "slower",
                    name=c.name,
                    ms=round(ms),
                    usual=round(usual),
                )
            if settings.notify_degraded and worse and worse.failing:
                share, usual = worse.failing
                add(
                    f"device_proxy_{c.id}_failing",
                    "failing",
                    name=c.name,
                    share=round(share * 100),
                    usual=round(usual * 100),
                )
            missing = c.uses_device and self.present.get(c.id) is False
            if c.notify_missing and (since := self._lasting(c.id, "missing", missing, now)):
                add(
                    f"device_proxy_{c.id}_missing",
                    "missing",
                    name=c.name,
                    device=c.device,
                    since=clock(since),
                )
            fallback = proxy.fallback_info() if isinstance(proxy, EnOceanProxy) else None
            # running on the fallback: that notification says it, with the reason
            down = not missing and proxy.reachable is False
            down = down and not (fallback and fallback["active"] == "fallback")
            if c.notify_missing and (since := self._lasting(c.id, "unreachable", down, now)):
                add(
                    f"device_proxy_{c.id}_unreachable",
                    "unreachable",
                    name=c.name,
                    target=c.upstream,
                    error=proxy.stats.last_error or "?",
                    since=clock(proxy.reachable_since),
                )
            if proxy.listen_error:
                add(
                    f"device_proxy_{c.id}_listen",
                    "listen",
                    name=c.name,
                    port=c.port,
                    error=proxy.listen_error,
                )
            since = self._lasting(c.id, "no_client", proxy.listening and not proxy.clients, now)
            if c.notify_no_client and since and now - since >= settings.no_client_minutes * 60:
                add(f"device_proxy_{c.id}_no_client", "no_client", name=c.name, since=clock(since))
            if (
                isinstance(proxy, OneWireProxy)
                and c.notify_missing
                and (gone := proxy.bus.missing())
            ):
                names = parse_onewire_names(settings.onewire_names)
                add(
                    f"device_proxy_{c.id}_onewire_missing",
                    "onewire_missing",
                    name=c.name,
                    count=len(gone),
                    devices=", ".join(f"{names[d]} ({d})" if d in names else d for d in gone),
                )
            if isinstance(proxy, EnOceanProxy):
                share = proxy.duty_cycle()["of_limit"]
                if share >= DUTY_NOTE:
                    add(f"device_proxy_{c.id}_duty", "duty", name=c.name, share=round(share))
            if fallback and fallback["active"] == "fallback":
                add(
                    f"device_proxy_{c.id}_fallback",
                    "fallback",
                    name=c.name,
                    fallback=fallback["name"] or "?",
                    reason=reasons.get(fallback["reason"], fallback["reason"]),
                    since=clock(fallback["active_since"]),
                )
            elif fallback and not fallback["ready"] and c.notify_missing:
                add(
                    f"device_proxy_{c.id}_fallback_unready",
                    "fallback_unready",
                    name=c.name,
                    fallback=fallback["name"] or "?",
                    reason=reasons.get(fallback["not_ready"], fallback["not_ready"]),
                )
        for c in self.active:
            if not c.enabled:
                continue
            port = self.status.get(c.alias)
            activity = self.activity.get(c.id)
            clients = [
                cl for cl in (port.clients if port else []) if cl.address not in self.internal
            ]
            device_open = bool(port and port.clients)
            missing = self.present.get(c.id) is False
            if c.notify_missing and (since := self._lasting(c.id, "missing", missing, now)):
                add(
                    f"device_proxy_{c.id}_missing",
                    "missing",
                    name=c.name,
                    device=c.device,
                    since=clock(since),
                )
            idle = not missing and self.ser2net.running and not clients
            since = self._lasting(c.id, "no_client", idle, now)
            if c.notify_no_client and since and now - since >= settings.no_client_minutes * 60:
                add(f"device_proxy_{c.id}_no_client", "no_client", name=c.name, since=clock(since))
            quiet_since = self._quiet_since(c, device_open, now)
            if c.silence_minutes and quiet_since is not None:
                if now - quiet_since >= c.silence_minutes * 60:
                    add(
                        f"device_proxy_{c.id}_silence",
                        "silence",
                        name=c.name,
                        since=clock(quiet_since),
                    )
            if settings.notify_stuck and activity and activity.stuck_reported:
                address = sorted(activity.stuck_reported)[0]
                add(f"device_proxy_{c.id}_stuck", "stuck", name=c.name, address=address)
            rise = self._line_rise.get(c.id)
            if settings.notify_line_errors and rise and now - rise < 600:
                count = sum((self.line_errors.get(c.id) or {}).values())
                add(f"device_proxy_{c.id}_line_errors", "line_errors", name=c.name, count=count)
        recent = [t for t in self._restarts if now - t < 600]
        if settings.notify_ser2net and len(recent) >= 3:
            add("device_proxy_restarts", "ser2net", count=len(recent))
        if self.uses_custom and self._custom_invalid:
            add("device_proxy_custom_invalid", "custom")
        return found

    def _quiet_since(self, c: Connection, device_open: bool, now: float) -> float | None:
        """Since when the open device has sent nothing (None while it is closed)."""
        opened = self._lasting(c.id, "open", device_open, now)
        if opened is None:
            return None
        flow = self.trace.flow.get(c.alias)
        last = flow.last_rx if flow and flow.last_rx else None
        return max(last or opened, opened)

    async def _notify_tick(self) -> None:
        settings = self.config.settings
        await self.notifier.update(
            self.problems(),
            grace=settings.notify_grace,
            dismiss=settings.notify_dismiss,
            service=settings.notify_service,
            resolved_message=settings.notify_resolved,
            language=settings.notify_language,
        )
