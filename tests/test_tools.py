import asyncio
import json
from pathlib import Path
from typing import Any

from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.diagnostics import redact
from device_proxy.events import EventLog
from device_proxy.meter import analyze, crc_x25
from device_proxy.model import AppConfig, Connection
from device_proxy.notify import Notifier
from device_proxy.store import Store
from device_proxy.trace import TraceHub

ENTRY = bytes.fromhex("7707 0100010800ff 6500 1c0104 01 621e 52ff 69000000000aff4a2b 01")


def sml(body: bytes, *, good: bool = True) -> bytes:
    data = bytes.fromhex("1b1b1b1b01010101") + body + bytes.fromhex("1b1b1b1b1a00")
    crc = crc_x25(data) ^ (0 if good else 1)
    return data + bytes([crc & 0xFF, crc >> 8])


def test_sml_and_d0() -> None:
    result = analyze(b"\x00\x12" + sml(ENTRY) + sml(ENTRY, good=False))
    assert (result.protocol, result.telegrams, result.valid) == ("sml", 2, 1)
    reading = result.readings[0]
    assert (reading.obis, reading.unit) == ("1-0:1.8.0", "Wh")
    assert abs(float(reading.value) - 18450282.7) < 0.01
    d0 = analyze(b"/EBZ5DD3BZ06ETA\r\n\r\n1-0:1.8.0*255(012345.678*kWh)\r\n!\r\n")
    assert (d0.protocol, d0.valid) == ("d0", 1)
    assert d0.readings[0].value == 12345.678 and d0.readings[0].unit == "kWh"


def test_notifications_wait_and_go_away(tmp_path: Path, monkeypatch: Any) -> None:
    db = Database(tmp_path / "h.db")
    controller = Controller(
        Store(db, tmp_path / "c.json"),
        EventLog(db),
        tmp_path / "s.yaml",
        trace=TraceHub(tmp_path / "t", tmp_path / "shm"),
    )
    c = Connection("eHZ", "/dev/ttyGONE", 3335)
    controller.config = AppConfig(connections=(c,))
    controller.present[c.id] = False
    sent: list[tuple[str, dict[str, Any]]] = []
    now = [1000.0]
    notifier = Notifier(clock=lambda: now[0])
    notifier.available = True

    async def fake_call(path: str, data: dict[str, Any]) -> bool:
        sent.append((path, data))
        return True

    monkeypatch.setattr(notifier, "_send", fake_call)

    async def run() -> None:
        problems = controller.problems(now=now[0])
        assert "device_proxy_" + c.id + "_missing" in problems
        await notifier.update(problems, grace=30, dismiss=True)
        assert sent == []  # within the first minute after the start
        now[0] += 90
        await notifier.update(controller.problems(now=now[0]), grace=30, dismiss=True)
        assert [p for p, _ in sent] == ["services/persistent_notification/create"]
        assert "Gerät fehlt" in sent[0][1]["title"]
        controller.present[c.id] = True
        await notifier.update(controller.problems(now=now[0]), grace=30, dismiss=True)
        assert sent[-1][0] == "services/persistent_notification/dismiss"

    asyncio.run(run())


def test_diagnostics_hide_addresses() -> None:
    data = {"remaddr": "192.168.0.0/16,0", "client": "192.168.1.20:50114", "v6": "fd00:1:2::5"}
    assert redact(data) == {
        "remaddr": "192.168.0.0/16,0",
        "client": "x.x.x.x:50114",
        "v6": "x:x::x",
    }


def test_diagnostics_hide_host_names_and_the_notify_service() -> None:
    import io
    import zipfile

    from device_proxy.diagnostics import build

    config = {
        "settings": {"notify_service": "mobile_app_anna"},
        "connections": [{"kind": "modbus", "host": "wechselrichter.fritz.box", "name": "WR"}],
    }
    data = build(
        version="1",
        ser2net_version="4",
        snapshot={"connections": [{"upstream": "wechselrichter.fritz.box:502", "clients": []}]},
        config=config,
        runtime_yaml="",
        events=[{"message": "mobile_app_anna told"}],
    )
    text = "".join(
        zipfile.ZipFile(io.BytesIO(data)).read(n).decode()
        for n in zipfile.ZipFile(io.BytesIO(data)).namelist()
    )
    assert "wechselrichter" not in text and "anna" not in text
    assert "host-1:502" in text and "notify-service" in text


def test_notifications_update_retry_and_follow_the_language() -> None:
    from device_proxy.notify import RETRY_AFTER

    sent: list[tuple[str, dict[str, Any]]] = []
    now = [1000.0]
    notifier = Notifier(clock=lambda: now[0])
    notifier.available = True
    ok = [False]

    async def fake(path: str, data: dict[str, Any]) -> bool:
        sent.append((path, data))
        return ok[0]

    notifier._send = fake  # type: ignore[method-assign]

    async def run() -> None:
        now[0] += 90
        kwargs: dict[str, Any] = {"grace": 0, "dismiss": True, "service": "phone"}
        await notifier.update({"k": ("T", "one")}, **kwargs)
        assert len(sent) == 1  # failed
        await notifier.update({"k": ("T", "one")}, **kwargs)
        assert len(sent) == 1  # not again at once
        now[0] += RETRY_AFTER
        ok[0] = True
        await notifier.update({"k": ("T", "one")}, **kwargs)
        assert [p for p, _ in sent[1:]] == [
            "services/persistent_notification/create",
            "services/notify/phone",
        ]
        await notifier.update({"k": ("T", "two")}, **kwargs)
        assert sent[-1][0] == "services/persistent_notification/create"
        assert sent[-1][1]["message"] == "two"
        await notifier.update({}, **kwargs, resolved_message=True, language="en")
        assert sent[-1][1]["message"] == "OK again"

    asyncio.run(run())


def test_diagnostics_hide_the_own_mqtt_broker_and_its_login() -> None:
    import io
    import zipfile

    from device_proxy.diagnostics import build

    config = {
        "settings": {
            "mqtt_host": "emqx.example.org",
            "mqtt_user": "anna",
            "mqtt_password": "geheim",
        },
        "connections": [],
    }
    data = build(
        version="1",
        ser2net_version="4",
        snapshot={"error": "cannot reach emqx.example.org", "settings": dict(config["settings"])},
        config=config,
        runtime_yaml="",
        events=[],
    )
    archive = zipfile.ZipFile(io.BytesIO(data))
    text = "".join(archive.read(n).decode() for n in archive.namelist())
    assert "emqx.example" not in text and "geheim" not in text and "anna" not in text
    assert "mqtt-host" in text


def test_diagnostics_hide_names_in_earlier_config_changes() -> None:
    """A config_changed event carries the new values of the settings: earlier names of
    clients and senders, notify services and brokers must not reach the ZIP either."""
    import io
    import zipfile

    from device_proxy import store
    from device_proxy.diagnostics import build
    from device_proxy.model import Settings

    planted = Settings.from_dict(
        {
            "client_names": "192.168.1.20 Robertos Laptop",
            "sender_names": "FE-E9-12-34 Schlafzimmer Anna",
            "notify_service": "mobile_app_annas_iphone",
            "mqtt_host": "broker.familie-muster.de",
        }
    )
    items = store.changes(AppConfig(), AppConfig(settings=planted))
    (values,) = [item["values"] for item in items]
    assert "client_names" not in values and "sender_names" not in values  # not kept at all
    old_event = {  # as an older version kept it
        "kind": "config_changed",
        "params": {
            "changes": [
                {"connection": None, "change": "settings", "values": planted.to_dict()},
            ]
        },
    }
    now = AppConfig(settings=Settings(notify_service="mobile_app_other")).to_dict()
    data = build(
        version="1",
        ser2net_version="4",
        snapshot={"settings": now["settings"], "connections": []},
        config=now,
        runtime_yaml="",
        events=[{"kind": "config_changed", "params": {"changes": items}}, old_event],
    )
    archive = zipfile.ZipFile(io.BytesIO(data))
    text = "".join(archive.read(n).decode() for n in archive.namelist())
    for name in ("Robertos", "Schlafzimmer", "annas_iphone", "familie-muster", "mobile_app_other"):
        assert name not in text, name
    assert "notify_service" in text  # that it changed stays


def test_diagnostics_hide_fingerprints_and_certificate_files() -> None:
    import io
    import zipfile

    from device_proxy.diagnostics import build
    from device_proxy.events import message

    prints = [":".join([pair] * 32) for pair in ("A1", "B2", "C3", "D4")]
    app, pinned, offered, earlier = (
        {"fingerprint": p, "not_after": 2000000000.0, "since": 1000.0} for p in prints
    )
    files = {"tls_ssl_cert": "anna's home.pem", "tls_ssl_key": "anna.key"}
    missing = "/ssl/anna's home.pem is missing"
    unusable = "cannot use certificate /ssl/anna's home.pem with key /ssl/anna.key: [SSL] mismatch"
    denied = "cannot read /ssl/anna.key: [Errno 13] Permission denied: '/ssl/anna.key'"
    changed = {"target": "192.168.1.5:443", "fingerprint": earlier["fingerprint"]}
    failed = {"port": 8443, "error": "/ssl/annas old one.pem is missing"}
    snapshot = {
        "connections": [
            {
                **files,
                "clients": [],
                "tcp": {
                    "listen_error": missing,
                    "last_error": unusable,
                    "tls": {"app": app, "pinned": pinned, "offered": offered},
                },
            },
            {"clients": [], "tcp": {"last_error": denied, "tls": None}},
        ],
    }
    data = build(
        version="1",
        ser2net_version="4",
        snapshot=snapshot,
        config={"settings": {}, "connections": [{"kind": "tcp", "name": "web", **files}]},
        runtime_yaml="",
        events=[
            {"kind": kind, "params": params, "message": message(kind, params)}
            for kind, params in (("tls_cert_changed", changed), ("listen_failed", failed))
        ]
        + [{"kind": "config_changed", "params": {"changes": [{"values": files}]}}],
    )
    archive = zipfile.ZipFile(io.BytesIO(data))
    text = "".join(archive.read(n).decode() for n in archive.namelist())
    assert "anna" not in text and "home.pem" not in text
    for print_ in prints:
        assert print_ not in text and print_[:11] not in text
    status = json.loads(archive.read("status.json"))
    first, second = (c["tcp"] for c in status["connections"])
    assert first["tls"]["pinned"] == {"not_after": 2000000000.0, "since": 1000.0}
    assert first["listen_error"] == "/ssl/*** is missing"
    assert first["last_error"] == (
        "cannot use certificate /ssl/*** with key /ssl/***: [SSL] mismatch"
    )
    assert second["last_error"].endswith("Permission denied: '/ssl/***'")
    assert "tls_cert_changed" in text and "has changed" in text  # that it happened stays


def test_own_mqtt_broker_settings_are_checked() -> None:
    import pytest

    from device_proxy.model import Settings, ValidationError

    settings = Settings.from_dict({"mqtt_host": "emqx", "mqtt_port": 8883, "mqtt_tls": True})
    assert (settings.mqtt_host, settings.mqtt_port, settings.mqtt_tls) == ("emqx", 8883, True)
    with pytest.raises(ValidationError):
        Settings.from_dict({"mqtt_host": "not a host"})
    with pytest.raises(ValidationError):
        Settings.from_dict({"mqtt_port": 0})


def test_a_full_disk_does_not_move_the_history_aside(tmp_path: Path) -> None:
    import sqlite3

    import pytest

    from device_proxy.db import Database
    from device_proxy.events import EventLog

    db = Database(tmp_path / "h.db")

    class Full:
        def execute(self, sql: str, params: tuple[object, ...] = ()) -> None:
            raise sqlite3.OperationalError("database or disk is full")

        def close(self) -> None:
            pass

    real, db.conn = db.conn, Full()  # type: ignore[assignment]
    with pytest.raises(sqlite3.OperationalError):
        db.execute("SELECT 1")
    assert not list(tmp_path.glob("h.db.damaged-*"))
    log = EventLog(db)
    log.emit("info", "app_started", connections=0, active=0)  # not kept, but no error
    db.conn = real


def test_meter_readings_become_entity_values() -> None:
    from device_proxy.meter import Analysis, Reading, entity_values

    analysis = Analysis(
        readings=[
            Reading("1-0:1.8.0", 12345678.9, "Wh"),
            Reading("1-0:16.7.0", 1.5, "kW"),
            Reading("1-0:96.1.0", "abc"),
        ]
    )
    assert entity_values(analysis) == {
        "meter_import": 12345.6789,
        "meter_export": None,
        "meter_power": 1500.0,
    }


def test_notifications_are_dismissed_after_a_restart_and_a_failed_dismiss_again(
    tmp_path: Path,
) -> None:
    from device_proxy.notify import QUIET_AFTER_START, RETRY_AFTER

    sent: list[tuple[str, str]] = []
    ok = [True]
    now = [1000.0]
    path = tmp_path / "notifications.json"

    def notifier() -> Notifier:
        n = Notifier(clock=lambda: now[0], path=path)
        n.available = True

        async def fake(target: str, data: dict[str, Any]) -> bool:
            sent.append((target.rsplit("/", 1)[1], data.get("notification_id", "")))
            return ok[0]

        n._send = fake  # type: ignore[method-assign]
        return n

    async def run() -> None:
        kwargs: dict[str, Any] = {"grace": 0, "dismiss": True}
        first = notifier()
        now[0] += QUIET_AFTER_START
        await first.update({"gone": ("T", "m"), "stays": ("T", "m")}, **kwargs)
        assert sent == [("create", "gone"), ("create", "stays")]

        sent.clear()  # the app restarts; "gone" is over meanwhile
        second = notifier()
        await second.update({"stays": ("T", "m")}, **kwargs)
        assert sent == []  # not in the first minute: it may still be there
        now[0] += QUIET_AFTER_START
        ok[0] = False
        await second.update({"stays": ("T", "m")}, **kwargs)
        assert ("dismiss", "gone") in sent
        assert ("create", "stays") in sent  # its text again, no second push
        sent.clear()
        ok[0] = True
        now[0] += RETRY_AFTER
        await second.update({"stays": ("T", "m")}, **kwargs)
        assert ("dismiss", "gone") in sent  # tried again
        assert json.loads(path.read_text()) == ["stays"]

    asyncio.run(run())


def test_diagnostics_of_a_onewire_bus_keep_the_bus_and_hide_who() -> None:
    """The 1-Wire state is in the ZIP (devices, counters, owserver log, writes), without the
    names of the devices, the addresses of the clients or the owserver's host name."""
    import io
    import zipfile

    from device_proxy.diagnostics import build
    from device_proxy.model import Connection, Settings

    bus = Connection("Bus", "", 4304, kind="onewire", link="owserver", host="vm-keller.fritz.box")
    settings = Settings(onewire_names="28.A1B2C3D4E5F6 Kinderzimmer Lena")
    config = AppConfig(settings=settings, connections=(bus,)).to_dict()
    row = {
        **bus.to_dict(),
        "clients": [{"address": "192.168.1.20"}],
        "onewire": {
            "devices": [
                {"id": "28.A1B2C3D4E5F6", "bad": 2, "values": {"temperature": {"value": "85"}}}
            ],
            "writes": [{"client": "192.168.1.20", "path": "/3A.112233445566/PIO.A", "value": "1"}],
            "owserver": {"log": ["accepted 192.168.1.20 from vm-keller.fritz.box"]},
        },
    }
    event = {
        "kind": "onewire_device_missing",
        "params": {"device": "28.A1B2C3D4E5F6", "label": "Kinderzimmer Lena (28.A1B2C3D4E5F6)"},
        "message": "1-Wire device missing: Kinderzimmer Lena (28.A1B2C3D4E5F6)",
    }
    data = build(
        version="1",
        ser2net_version="4",
        snapshot={"settings": config["settings"], "connections": [row]},
        config=config,
        runtime_yaml="",
        events=[event],
    )
    archive = zipfile.ZipFile(io.BytesIO(data))
    text = "".join(archive.read(n).decode() for n in archive.namelist())
    for private in ("Kinderzimmer", "Lena", "192.168.1.20", "vm-keller"):
        assert private not in text, private
    status = json.loads(archive.read("status.json"))
    (ow,) = [c["onewire"] for c in status["connections"]]
    assert ow["devices"][0]["bad"] == 2 and ow["writes"][0]["path"] == "/3A.112233445566/PIO.A"
    (missing,) = json.loads(archive.read("events.json"))
    assert missing["message"] == "1-Wire device missing: 28.A1B2C3D4E5F6"


def test_a_notification_whose_update_failed_is_still_dismissed() -> None:
    """The text changes while Home Assistant restarts (the update fails), then the problem
    ends: the old text is still in Home Assistant and goes away."""
    sent: list[str] = []
    now = [1000.0]
    notifier = Notifier(clock=lambda: now[0])
    notifier.available = True
    ok = [True]

    async def fake(path: str, data: dict[str, Any]) -> bool:
        sent.append(path)
        return ok[0]

    notifier._send = fake  # type: ignore[method-assign]

    async def run() -> None:
        now[0] += 90
        kwargs: dict[str, Any] = {"grace": 0, "dismiss": True, "service": ""}
        await notifier.update({"k": ("T", "3 devices missing")}, **kwargs)
        assert sent == ["services/persistent_notification/create"]
        ok[0] = False
        await notifier.update({"k": ("T", "4 devices missing")}, **kwargs)
        assert len(sent) == 2  # the update failed
        ok[0] = True
        await notifier.update({}, **kwargs)
        assert sent[-1] == "services/persistent_notification/dismiss"

    asyncio.run(run())
