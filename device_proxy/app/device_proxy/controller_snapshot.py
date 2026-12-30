"""The state for the web interface."""

from __future__ import annotations

import ipaddress
import os
import time
from typing import Any

from . import onewire
from .addresses import addresses
from .clients import (
    host_of,
    local_kind,
    named_hosts,
    parse_connection_names,
    parse_names,
    plain_host,
)
from .controller_state import ControllerState
from .devices import (
    device_for,
    usb_devices,
)
from .kinds import PROXIED
from .model import (
    Connection,
)
from .playback import PlaybackProxy
from .store import PASSWORD_KEPT, hidden


class SnapshotPart(ControllerState):
    # the state for the web interface

    def _client_rows(
        self,
        connections: list[dict[str, Any]],
        names: dict[str, str],
        connection_names: dict[str, dict[str, str]],
    ) -> list[dict[str, object]]:
        """The known hosts for the settings; Home Assistant and the apps only while connected.
        "connections": those a host has a name of its own on (it is given on the connection's
        page), with that name."""
        live: dict[str, str] = {}
        for c in connections:
            for client in c["clients"]:
                live.setdefault(plain_host(host_of(str(client["address"]))), str(c["name"]))
        known = self.known_clients
        rows: list[tuple[tuple[bool, int, int], dict[str, object]]] = []
        hosts = {*known.known, *named_hosts(names, connection_names), *live}
        for host in hosts - known.blocked.keys() - known.new.keys():
            auto = local_kind(host, self.lan_ip)
            if auto and host not in live:
                continue
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                continue  # the app's own clients have no address
            last = known.last.get(host, {})
            row = {
                "host": host,
                "name": names.get(host, ""),
                "connections": [
                    {"id": c["id"], "name": c["name"], "client_name": own}
                    for c in connections
                    if (own := connection_names.get(c["id"], {}).get(host))
                ],
                "auto": auto,
                "connected": host in live,
                "connection": live.get(host) or last.get("connection", ""),
                "last": last.get("time"),
                "first": known.known.get(host),
            }
            rows.append(((auto is not None, ip.version, int(ip)), row))
        return [row for _, row in sorted(rows, key=lambda item: item[0])]

    def snapshot(self) -> dict[str, object]:
        """Everything the status pages show, in one JSON-ready structure."""
        settings = self.config.settings
        client_names = parse_names(settings.client_names)
        attempts = self.known_clients.attempts
        connections = []
        for c in self.config.connections:
            if c.kind in PROXIED:
                connections.append(self._proxy_snapshot(c))
                continue
            port = self.status.get(c.alias)
            flow = self.trace.flow.get(c.alias)
            rate = self.rates.get(c.alias)
            activity = self.activity.get(c.id)
            device = device_for(c.device, self.devices) if self.present.get(c.id) else None
            clients = [
                {
                    "address": cl.address,
                    "since": self.client_since.get((c.alias, cl.address)),
                    "bytes_to_client": cl.bytes_to_client,
                    "bytes_from_client": cl.bytes_from_client,
                    "queued": cl.queued,
                    "stuck": bool(activity and cl.address in activity.stuck_reported),
                }
                for cl in (port.clients if port else [])
                if cl.address not in self.internal
            ]
            connections.append(
                {
                    **c.to_dict(),
                    "alias": c.alias,
                    "present": self.present.get(c.id),
                    "tty": device.tty if device else None,
                    "usb": device.to_dict() if device else None,
                    "running": bool(port and port.enabled) and not self.uses_custom,
                    "pending": port.pending if port else None,
                    "clients": clients,
                    "kept_open": bool(activity and activity.kept_open),
                    "bytes_from_device": port.bytes_from_device if port else 0,
                    "bytes_to_device": port.bytes_to_device if port else 0,
                    "rate_from_device": rate[3] if rate else 0.0,
                    "rate_to_device": rate[4] if rate else 0.0,
                    "last_data": flow.last_rx if flow else None,
                    "packets_from_device": flow.rx_packets if flow else 0,
                    "packet_rate": flow.rx_per_minute(time.time()) if flow else 0,
                    "data_rate": flow.rx_bytes_per_second(time.time()) if flow else 0.0,
                    "bytes_seen": flow.rx_bytes if flow else 0,
                    "line_errors": self.line_errors.get(c.id),
                    "line_errors_seen": self.line_seen.get(c.id),
                    "moved_to": self.moved_to(c),
                    "exclusive": self._exclusive_info(c.id),
                    "latency": self.latency.get(c.id),
                    "addresses": addresses(c, settings, self.lan_ip),
                }
            )
        used = {
            os.path.realpath(c.device): c.name for c in self.config.connections if c.uses_device
        }
        return {
            "ser2net_running": self.ser2net.running and self.admin.connected.is_set(),
            "source": settings.source,
            "settings": hidden(settings.to_dict(), {"mqtt_password"}, PASSWORD_KEPT),
            "lan_ip": self.lan_ip,
            "lan_net": self.lan_net,
            "new_clients": [{"host": h, **entry} for h, entry in self.known_clients.new.items()],
            "new_clients_full": self.known_clients.new_full,
            "known_clients": self._client_rows(
                connections, client_names, parse_connection_names(settings.connection_client_names)
            ),
            "blocked_clients": [
                {
                    "host": h,
                    "since": since,
                    "name": client_names.get(h),
                    "refused": attempt.count if (attempt := attempts.get(h)) else 0,
                    "refused_last": attempt.last if attempt else None,
                }
                for h, since in self.known_clients.blocked.items()
            ],
            "connections": connections,
            "custom_ports": [
                {"alias": p.alias, "clients": [cl.address for cl in p.clients]}
                for p in self.status.values()
            ]
            if self.uses_custom
            else [],
            "devices": [{**d.to_dict(), "used_by": used.get(d.tty)} for d in self.devices],
            # 1-Wire USB adapters (no serial port), for the form's source "USB adapter"
            "onewire_adapters": [
                {"place": a.place, "product": a.product, "driver": a.driver}
                for a in usb_devices(*onewire.ADAPTER)
            ],
            "trace_files": self._trace_files(),
            "mqtt": self.mqtt.state,
            "capture": self.captures.current.to_dict() if self.captures.current else None,
            "replay": self.replay.to_dict() if self.replay else None,
            "enocean_status": self.enocean_ha.state(),
            "last_change": self.last_change,
        }

    def working(self, c: Connection) -> bool:
        """Does the connection do its job right now: open port, device there and reachable."""
        if not c.enabled or (c.uses_device and self.present.get(c.id) is False):
            return False
        if c.kind in PROXIED:
            proxy = self.proxies.get(c.id)
            serves = bool(getattr(proxy, "serves", ""))  # a fallback gateway: no port of its own
            return bool(proxy and (proxy.listening or serves) and proxy.reachable is not False)
        port = self.status.get(c.alias)
        return not self.uses_custom and self.ser2net.running and bool(port and port.enabled)

    def _proxy_snapshot(self, c: Connection) -> dict[str, object]:
        """A proxied connection; its proxy's state() under the kind's name ("modbus": ...)."""
        kind = PROXIED[c.kind]
        proxy = self.proxies.get(c.id)
        flow = self.trace.flow.get(c.alias)
        rate = self.rates.get(c.alias)
        present = self.present.get(c.id) if c.uses_device else None
        device = device_for(c.device, self.devices) if present else None
        state = proxy.state() if proxy else None
        test: dict[str, object] = {}
        if c.is_test:
            test["test"] = True
            if isinstance(proxy, PlaybackProxy):
                test["recording"] = proxy.recording()
        return {
            **c.to_dict(),
            **test,
            "alias": c.alias,
            "present": present,
            "tty": device.tty if device else None,
            "usb": device.to_dict() if device else None,
            "running": bool(proxy and (proxy.listening or getattr(proxy, "serves", ""))),
            "pending": None,
            "clients": [kind.client_row(cl) for cl in (proxy.clients.values() if proxy else [])],
            "kept_open": False,
            "bytes_from_device": proxy.stats.bytes_from_device if proxy else 0,
            "bytes_to_device": proxy.stats.bytes_to_device if proxy else 0,
            "rate_from_device": rate[3] if rate else 0.0,
            "rate_to_device": rate[4] if rate else 0.0,
            "last_data": flow.last_rx if flow else None,
            "packets_from_device": flow.rx_packets if flow else 0,
            "packet_rate": flow.rx_per_minute(time.time()) if flow else 0,
            "data_rate": flow.rx_bytes_per_second(time.time()) if flow else 0.0,
            "bytes_seen": flow.rx_bytes if flow else 0,
            "line_errors": None,
            "line_errors_seen": None,
            "moved_to": self.moved_to(c),
            "exclusive": self._exclusive_info(c.id),
            "latency": self.latency.get(c.id),
            "addresses": addresses(c, self.config.settings, self.lan_ip),
            c.kind: state,
        }
