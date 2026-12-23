"""Restarting a connection, by hand or without data: USB reset and power cycle."""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from pathlib import Path

from . import onewire
from .admin import AdminError
from .controller_state import _LOGGER, ControllerState
from .devices import (
    reset_node,
    scan,
    usb_devices,
    usb_node,
    usb_reset,
)
from .enocean import EnOceanProxy
from .model import (
    Connection,
)
from .notify import set_switch
from .onewire import OneWireProxy

USB_BACK = 10  # seconds a reset USB adapter may take to come back
AUTO_RESTART_MAX = 3  # restarts in a row without data, then the app only warns
POWER_OFF = 5  # seconds a power cycle keeps the device off
POWER_ON_TRIES = 3  # the switch must come back on: asked again when that fails
POWER_RETRY = 2  # seconds between those attempts
POWER_BACK = 30  # seconds a device may take to come back after the power was off
POWER_ON_AGAIN = 30  # seconds between attempts to switch a device on again that stayed off
POWER_CYCLE_TRIES = 3  # automatic power cycles that did not switch off, then no more
BUSY = "a tool or a restart is using the connection right now"


def _not_switched_off(result: dict[str, object]) -> bool:
    """A power cycle whose switch could not even be switched off: nothing happened."""
    return "power_error" in result and "power" not in result


class RestartPart(ControllerState):
    # restarting a connection, also with a USB reset of its adapter

    async def restart_connection(
        self, connection_id: str, source: str, *, usb: bool = False, power: bool = False
    ) -> dict[str, object]:
        """Close the connection's device or proxy and open it again, e.g. for a hanging
        stick; with usb, the adapter is reset in between, as if unplugged; with power, the
        connection's switch in Home Assistant cuts the power for a moment. The clients are
        disconnected and may connect again."""
        c = self.config.connection(connection_id)
        if c is None or not c.enabled:
            raise ValueError("the connection is not active")
        if c.kind == "serial" and self.uses_custom:
            raise ValueError("not with an own ser2net.yaml")
        if connection_id in self._paused:
            raise ValueError(BUSY)
        proxy = self.proxies.get(connection_id)
        if usb and not power and isinstance(proxy, OneWireProxy) and c.onewire_usb:
            # the 1-Wire adapter: only the own owserver lets it go and opens it again; the
            # proxy, its clients and what it knows about the bus stay (onewire_usb_reset)
            try:
                return {"usb": await proxy.usb_reset(reason=source), "usb_error": None}
            except OSError as err:  # said by the proxy's event
                return {"usb": None, "usb_error": str(err)}
        if usb and c.onewire_usb:  # the 1-Wire adapter itself, no serial device
            if not await asyncio.to_thread(usb_devices, *onewire.ADAPTER):
                raise ValueError("no 1-Wire USB adapter found")
        elif usb:
            if not c.uses_device:
                raise ValueError("a USB reset needs a device of this host")
            await asyncio.to_thread(usb_node, c.device)  # ValueError: not there, not USB
        if power and not c.power_switch:
            raise ValueError("the connection has no power switch")
        result: dict[str, object] = {"usb": None, "usb_error": None}
        if c.kind == "serial":
            await self._restart_port(c, usb, result, power)
        else:
            await self._restart_proxy(c, usb, result, power)
        self.events.emit(
            "warning" if source == "auto" else "info",  # by itself: something was wrong
            "connection_restarted",
            connection=c.id,
            name=c.name,
            by=source,
            usb=str(result["usb"] or ""),
        )
        if result["usb_error"]:
            self.events.emit(
                "warning",
                "usb_reset_failed",
                connection=c.id,
                name=c.name,
                error=str(result["usb_error"]),
            )
        return result

    async def _restart_port(
        self, c: Connection, usb: bool, result: dict[str, object], power: bool = False
    ) -> None:
        """ser2net closes the device (and drops the clients) and opens it again."""
        if c.id in self._paused:  # another one passed the check at the same time
            raise ValueError(BUSY)
        self._paused.add(c.id)
        keeper = self._keepers.pop(c.id, None)
        if keeper is not None:
            keeper.cancel()
            await asyncio.gather(keeper, return_exceptions=True)
        try:
            await self.admin.command(f"setportenable {c.alias} off")
            await asyncio.sleep(0.5)  # let ser2net close the device
            if usb:
                await self._reset_usb(c, result)
            if power:
                await self._power_cycle(c, result)
        except AdminError as err:
            raise ValueError(f"ser2net: {err}") from None
        finally:
            self._paused.discard(c.id)
            current = self.config.connection(c.id)
            if current is not None and current.enabled:
                try:
                    await self.admin.command(f"setportenable {c.alias} on")
                except AdminError as err:
                    _LOGGER.warning("Could not switch %s on again: %s", c.name, err)
            self._reconcile_keepers()

    async def _restart_proxy(
        self, c: Connection, usb: bool, result: dict[str, object], power: bool = False
    ) -> None:
        """The app's proxy stops (closing the device and the clients) and starts again.
        The configuration is not locked while the adapter is reset or the power cycled (up
        to a minute): saving meanwhile starts no proxy for it, it is paused."""
        mine = False  # another restart's pause is not this one's to lift
        try:
            async with self._lock:
                if c.id in self._paused:
                    raise ValueError(BUSY)
                proxy = self.proxies.get(c.id)
                task = self._proxy_tasks.pop(c.id, None)
                if proxy is None or task is None:
                    raise ValueError("the connection is not active")
                self._paused.add(c.id)
                mine = True
                if isinstance(proxy, EnOceanProxy):
                    self._capture_ends(proxy)
                self._proxy_failed.pop(c.id, None)
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)  # frees device and port
                del self.proxies[c.id]
            if usb:
                await self._reset_usb(c, result)
            if power:
                await self._power_cycle(c, result)
        finally:
            if mine:
                async with self._lock:
                    self._paused.discard(c.id)
                    await self._reconcile_proxies()

    async def _reset_usb(self, c: Connection, result: dict[str, object]) -> None:
        """USB reset of the connection's adapter; waits until its device is back."""
        if c.onewire_usb:  # no serial device: the 1-Wire adapter itself (owserver ended)
            try:
                adapters = await asyncio.to_thread(usb_devices, *onewire.ADAPTER)
                if not adapters:
                    raise ValueError("no 1-Wire USB adapter found")
                await asyncio.to_thread(reset_node, Path(adapters[0].node))
            except (OSError, ValueError) as err:
                result["usb_error"] = str(err)
                _LOGGER.warning("USB reset of %s failed: %s", c.name, err)
                return
            result["usb"] = adapters[0].place
            await asyncio.sleep(onewire.USB_BACK)
            return
        try:
            result["usb"] = await asyncio.to_thread(usb_reset, c.device)
        except (OSError, ValueError) as err:
            result["usb_error"] = str(err)
            _LOGGER.warning("USB reset of %s failed: %s", c.name, err)
            return
        await asyncio.sleep(1)  # the adapter goes away first
        deadline = time.monotonic() + USB_BACK
        while not os.path.exists(c.device) and time.monotonic() < deadline:
            await asyncio.sleep(0.5)
        self.devices = await asyncio.to_thread(scan)
        self._apply_latency({c.id})  # back faster than the device check notices it gone

    async def _power_cycle(self, c: Connection, result: dict[str, object]) -> None:
        """The connection's switch in Home Assistant off, a few seconds, on again; then waits
        for a device of this host. Whatever happens, the switch is asked to come back on."""
        try:
            await asyncio.to_thread(set_switch, c.power_switch, False)
        except (OSError, ValueError) as err:
            self._power_failed(c, result, err)
            return
        result["power"] = c.power_switch
        try:
            await asyncio.sleep(POWER_OFF)
        except asyncio.CancelledError:  # the app stops: the device must not stay off
            with contextlib.suppress(OSError, ValueError):
                set_switch(c.power_switch, True)
            raise
        for attempt in range(POWER_ON_TRIES):
            try:
                await asyncio.to_thread(set_switch, c.power_switch, True)
                break
            except (OSError, ValueError) as err:
                if attempt == POWER_ON_TRIES - 1:
                    self._power_failed(c, result, err)
                    self._left_off[c.power_switch] = (c, 0.0)  # asked again by _switch_back_on
                    return
                await asyncio.sleep(POWER_RETRY)
        self._power_cycled(c)
        if c.uses_device:
            deadline = time.monotonic() + POWER_BACK
            while not os.path.exists(c.device) and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
            self.devices = await asyncio.to_thread(scan)
            self._apply_latency({c.id})

    def _power_cycled(self, c: Connection) -> None:
        self._left_off.pop(c.power_switch, None)
        self.events.emit(
            "info", "power_cycled", connection=c.id, name=c.name, switch=c.power_switch
        )

    async def _switch_back_on(self, now: float) -> None:
        """Switches a power cycle left off (Home Assistant was away): asked until they are on."""
        for switch, (c, asked) in list(self._left_off.items()):
            if now - asked < POWER_ON_AGAIN or c.id in self._paused:
                continue
            self._left_off[switch] = (c, now)
            try:
                await asyncio.to_thread(set_switch, switch, True)
            except (OSError, ValueError) as err:
                _LOGGER.debug("%s is still off: %s", switch, err)
                continue
            self._power_cycled(c)

    def _power_failed(self, c: Connection, result: dict[str, object], err: Exception) -> None:
        result["power_error"] = str(err)
        _LOGGER.warning("Power cycle of %s failed: %s", c.name, err)
        self.events.emit(
            "warning",
            "power_cycle_failed",
            connection=c.id,
            name=c.name,
            switch=c.power_switch,
            error=str(err),
        )

    async def _silence_tick(self, now: float | None = None) -> None:
        """Restart the connections that want it after their minutes without data; after
        AUTO_RESTART_MAX restarts in a row without data the power is cycled once, if the
        connection has a switch for that, and then only the warning stays."""
        now = time.time() if now is None else now
        await self._switch_back_on(now)
        for c in self.active:
            if not (c.enabled and c.silence_minutes and c.silence_restart):
                self._auto.pop(c.id, None)
                self._missing_cycled.discard(c.id)
                continue
            if c.id in self._paused:
                continue
            if await self._missing_power_cycle(c, now):
                continue
            port = self.status.get(c.alias)
            quiet = self._quiet_since(c, bool(port and port.clients), now)
            # the last restart, restarts in a row, gave up, the power was cycled, failed cycles
            state = self._auto.setdefault(c.id, [0.0, 0, False, False, 0])
            flow = self.trace.flow.get(c.alias)
            if flow and flow.last_rx and flow.last_rx > state[0]:
                state[1:] = [0, False, False, 0]  # data since then: counts anew
            if quiet is None:
                continue
            if now - max(quiet, state[0]) < c.silence_minutes * 60:
                continue
            if state[1] >= AUTO_RESTART_MAX and c.power_switch and not state[3]:
                state[0], state[3] = now, True
                try:
                    result = await self.restart_connection(c.id, "auto", power=True)
                except ValueError as err:
                    self._auto_restart_failed(c, err)
                    continue
                if _not_switched_off(result):
                    state[4] += 1
                    state[3] = state[4] >= POWER_CYCLE_TRIES  # else again after the minutes
                continue
            if state[1] >= AUTO_RESTART_MAX:
                if not state[2]:
                    state[2] = True
                    self.events.emit(
                        "warning",
                        "auto_restart_gave_up",
                        connection=c.id,
                        name=c.name,
                        count=state[1],
                    )
                continue
            state[0], state[1] = now, state[1] + 1
            try:
                await self.restart_connection(c.id, "auto", usb=c.silence_restart == "usb")
            except ValueError as err:
                self._auto_restart_failed(c, err)

    async def _missing_power_cycle(self, c: Connection, now: float) -> bool:
        """A device of this host that stays gone for the minutes without data: the power is
        cycled once, if the connection has a switch for that (a stick that dropped off the
        bus never opens, so the silence check below would not see it). True while missing."""
        missing = c.uses_device and self.present.get(c.id) is False
        since = self._lasting(c.id, "missing", missing, now)
        if since is None:
            self._missing_cycled.discard(c.id)
            self._missing_failed.pop(c.id, None)
            return False
        failed, last = self._missing_failed.get(c.id, (0, since))
        if (
            c.power_switch
            and c.id not in self._missing_cycled
            and now - last >= c.silence_minutes * 60
        ):
            self._missing_cycled.add(c.id)
            try:
                result = await self.restart_connection(c.id, "auto", power=True)
            except ValueError as err:
                self._auto_restart_failed(c, err)
                return True
            if _not_switched_off(result):
                self._missing_failed[c.id] = (failed + 1, now)
                if failed + 1 < POWER_CYCLE_TRIES:
                    self._missing_cycled.discard(c.id)
        return True

    def _auto_restart_failed(self, c: Connection, err: Exception) -> None:
        _LOGGER.warning("Automatic restart of %s failed: %s", c.name, err)
        self.events.emit(
            "warning", "auto_restart_failed", connection=c.id, name=c.name, error=str(err)
        )
