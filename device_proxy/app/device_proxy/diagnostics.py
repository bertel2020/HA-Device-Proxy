"""A ZIP for bug reports: versions, configuration, status, devices, recent events.

IP addresses are replaced (of clients and the host; only the default private ranges and
loopback stay), host names of Modbus devices, owservers and the notify service are replaced,
the names given to 1-Wire devices are left out of the events (their IDs stay), fingerprints of
certificates and the names of certificate files in /ssl are left out, and clients are counted,
not listed, so the file can be attached to an issue.
"""

from __future__ import annotations

import io
import ipaddress
import json
import os
import platform
import re
import shutil
import time
import zipfile
from typing import Any

from .store import PRIVATE_SETTINGS, SECRET_SETTINGS, hidden

IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IPV6 = re.compile(r"[0-9A-Fa-f]*:[0-9A-Fa-f:]*:[0-9A-Fa-f]*")
FINGERPRINT = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2}\b")  # SHA-256
# a file in /ssl in the messages of certs.py: up to what follows the name there
SSL_FILE = re.compile(
    r"/ssl/.+?(?= is missing| is protected | holds no | with key |: |'(?:$|[\s:,)])|$)"
)
TLS_FILES = {"tls_ssl_cert", "tls_ssl_key"}
KEEP = {"127.0.0.0", "127.0.0.1", "10.0.0.0", "172.16.0.0", "192.168.0.0", "0.0.0.0"}
KEEP6 = {"::1", "::", "fc00::", "fe80::"}


def _v6(match: re.Match[str]) -> str:
    text = match.group(0)
    try:
        ipaddress.IPv6Address(text)
    except ValueError:
        return text  # a time, a MAC or the like
    return text if text in KEEP6 else "x:x::x"


def redact(value: Any) -> Any:
    if isinstance(value, str):
        text = IPV4.sub(lambda m: m.group(0) if m.group(0) in KEEP else "x.x.x.x", value)
        return IPV6.sub(_v6, text)
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value


# settings whose value is personal: masked wherever they stand, also in the values of a
# config_changed event (the current notify service and broker are replaced by name below, an
# earlier one only here)
MASKED = SECRET_SETTINGS | PRIVATE_SETTINGS | {"notify_service", "mqtt_host"}


def masked(value: Any) -> Any:
    """The value with the set values of the MASKED keys replaced, at any depth."""
    if isinstance(value, dict):
        return {k: "***" if k in MASKED and v else masked(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [masked(v) for v in value]
    return value


def without_certificates(value: Any) -> Any:
    """The value without fingerprints of certificates and names of files in /ssl, at any depth."""
    if isinstance(value, str):
        return SSL_FILE.sub("/ssl/***", FINGERPRINT.sub("***", value))
    if isinstance(value, dict):
        return {
            k: "***" if k in TLS_FILES and v else without_certificates(v)
            for k, v in value.items()
            if not (k == "fingerprint" and isinstance(v, str))
        }
    if isinstance(value, list | tuple):
        return [without_certificates(v) for v in value]
    return value


def unnamed(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """1-Wire events without the names given to the devices: the ID instead of the label."""
    out = []
    for event in events:
        params = event.get("params") or {}
        label, device = params.get("label"), params.get("device")
        if isinstance(label, str) and isinstance(device, str) and label != device:
            event = {
                **event,
                "params": {**params, "label": device},
                "message": str(event.get("message", "")).replace(label, device),
            }
        out.append(event)
    return out


ADDRESS = re.compile(r"[0-9A-Fa-f:.\[\]]+")
HOST_PORT = re.compile(r"([\w.-]+):\d+")  # "target" and "broker" of an event


def private_names(config: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, str]:
    """Host names of devices, also of earlier ones in the events, and the notify service →
    what stands in the file."""
    names: dict[str, str] = {}
    hosts = [str(c.get("host") or "") for c in config.get("connections", [])]
    for event in events:
        params = event.get("params") or {}
        for key in ("target", "broker"):
            if found := HOST_PORT.fullmatch(str(params.get(key) or "")):
                hosts.append(found[1])
    for host in hosts:
        if host and host not in names and not ADDRESS.fullmatch(host):  # not an address
            names[host] = f"host-{len(names) + 1}"
    settings = config.get("settings") or {}
    service = str(settings.get("notify_service") or "")
    if service:
        names[service] = "notify-service"
    broker = str(settings.get("mqtt_host") or "")
    if broker and not ADDRESS.fullmatch(broker):
        names[broker] = "mqtt-host"
    return names


def build(
    *,
    version: str,
    ser2net_version: str,
    snapshot: dict[str, Any],
    config: dict[str, Any],
    runtime_yaml: str,
    events: list[dict[str, Any]],
) -> bytes:
    snapshot = dict(snapshot)
    config = {**config, "settings": hidden(config.get("settings") or {}, SECRET_SETTINGS, "***")}
    snapshot["settings"] = hidden(snapshot.get("settings") or {}, SECRET_SETTINGS, "***")
    for c in snapshot.get("connections", []):
        c["clients"] = len(c.get("clients", []))  # how many, not who
        c.pop("addresses", None)
    snapshot.pop("lan_ip", None)
    snapshot.pop("lan_net", None)
    snapshot["new_clients"] = len(snapshot.get("new_clients", []))
    snapshot["blocked_clients"] = len(snapshot.get("blocked_clients", []))
    snapshot["known_clients"] = len(snapshot.get("known_clients", []))
    for settings in (config["settings"], snapshot["settings"]):
        if settings.get("client_names"):
            settings["client_names"] = "***"  # addresses and personal names
        if settings.get("connection_client_names"):
            settings["connection_client_names"] = "***"
        if settings.get("sender_names"):
            settings["sender_names"] = "***"  # the rooms of a home
        if settings.get("onewire_names"):
            settings["onewire_names"] = "***"
    shm = shutil.disk_usage("/dev/shm") if os.path.isdir("/dev/shm") else None
    about = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "app": version,
        "ser2net": ser2net_version,
        "python": platform.python_version(),
        "system": platform.platform(),
        "dev_shm_free_mb": round(shm.free / 2**20, 1) if shm else None,
    }
    files = {
        "about.json": about,
        "status.json": snapshot,
        "config.json": config,
        "events.json": masked(unnamed(events)),
    }
    names = private_names(config, events)

    def clean(text: str) -> str:
        for private in sorted(names, key=len, reverse=True):
            text = re.sub(rf"(?<![\w.-]){re.escape(private)}(?![\w-])", names[private], text)
        return text

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            text = json.dumps(
                redact(without_certificates(data)), ensure_ascii=False, indent=1, default=str
            )
            archive.writestr(name, clean(text))
        archive.writestr("ser2net.yaml", clean(redact(runtime_yaml)))
    return buffer.getvalue()
