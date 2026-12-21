"""A device that slowly gets worse."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from device_proxy.controller import Controller
from device_proxy.db import Database
from device_proxy.events import EventLog
from device_proxy.modbus import ModbusProxy
from device_proxy.model import AppConfig, Connection
from device_proxy.store import Store
from device_proxy.trace import TraceHub
from device_proxy.trend import Counters, Trend, Verdict

HOUR = 3600.0
NOW = 1000 * 24 * HOUR


def fill(trend: Trend, *, ms: float, failed: int, hours: range) -> None:
    """100 answered requests an hour, the hours counted back from NOW."""
    for back in hours:
        trend.sample("a", object(), Counters(100, ms / 1000 * 100, failed), NOW - back * HOUR)


def test_nothing_is_said_without_enough_before() -> None:
    trend = Trend(None)
    fill(trend, ms=200, failed=0, hours=range(30))
    assert trend.judge("a", NOW) is None


def test_slower_and_back_to_normal() -> None:
    trend = Trend(None)
    fill(trend, ms=50, failed=1, hours=range(24, 120))
    fill(trend, ms=60, failed=1, hours=range(24))
    assert trend.judge("a", NOW) == Verdict()

    trend = Trend(None)
    fill(trend, ms=50, failed=1, hours=range(24, 120))
    fill(trend, ms=200, failed=1, hours=range(24))
    verdict = trend.judge("a", NOW)
    assert verdict is not None and verdict.slower is not None and verdict.failing is None
    assert [round(v) for v in verdict.slower] == [200, 50]

    # 1.8 times as long: nothing new, but what was said is not over yet
    trend = Trend(None)
    fill(trend, ms=50, failed=1, hours=range(24, 120))
    fill(trend, ms=90, failed=1, hours=range(24))
    assert trend.judge("a", NOW) == Verdict()
    still = trend.judge("a", NOW, verdict)
    assert still is not None and still.slower is not None


def test_more_requests_fail() -> None:
    trend = Trend(None)
    fill(trend, ms=50, failed=1, hours=range(24, 120))
    fill(trend, ms=50, failed=20, hours=range(24))
    verdict = trend.judge("a", NOW)
    assert verdict is not None and verdict.failing is not None and verdict.slower is None


def test_one_bad_hour_is_no_trend() -> None:
    trend = Trend(None)
    fill(trend, ms=50, failed=0, hours=range(1, 120))
    fill(trend, ms=5000, failed=0, hours=range(1))
    assert trend.judge("a", NOW) == Verdict()


def test_only_what_is_new_counts_and_old_hours_go(tmp_path: Path) -> None:
    trend = Trend(Database(tmp_path / "history.db"))
    proxy = object()
    trend.sample("a", proxy, Counters(10, 1.0, 0), NOW)
    trend.sample("a", proxy, Counters(15, 1.5, 1), NOW)
    trend.sample("a", proxy, Counters(50, 9.0, 1), NOW, keep=False)  # the device was away
    trend.sample("a", proxy, Counters(51, 9.1, 1), NOW)

    def total() -> tuple[int, int]:
        assert trend.db is not None
        sql = "SELECT sum(answered), sum(failed) FROM response_hours"
        return tuple(trend.db.execute(sql).fetchone())

    assert total() == (16, 1)
    trend.prune(NOW + 20 * 24 * HOUR)
    assert total() == (None, None)


def test_the_app_says_so_once_and_notifies(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    events = EventLog(db)
    controller = Controller(
        Store(db, tmp_path / "config.json"),
        events,
        tmp_path / "ser2net.yaml",
        custom_file=tmp_path / "own.yaml",
        trace=TraceHub(tmp_path / "trace", tmp_path / "shm"),
    )
    c = Connection("Meter", "", 1502, kind="modbus", link="tcp", host="192.0.2.1", id="0000abcd")
    controller.config = AppConfig().with_connection(c)
    proxy = ModbusProxy(c, "local", lambda *a, **k: None, lambda *a, **k: None)
    controller.proxies[c.id] = proxy
    for back in range(120):  # 200 ms in the last day, 50 ms before
        seconds = 20.0 if back < 24 else 5.0
        controller.trend.sample(c.id, object(), Counters(100, seconds, 0), NOW - back * HOUR)

    controller.watch_trend(NOW)
    controller.watch_trend(NOW + 300)
    said = [e for e in events.live if e.kind.startswith("response_")]
    assert [(e.kind, e.params["ms"], e.params["usual"]) for e in said] == [
        ("response_slower", 200, 50)
    ]
    assert f"device_proxy_{c.id}_slower" in controller.problems(NOW)
    # the connection now only listens: nothing is left to say it about
    controller.config = AppConfig().with_connection(replace(c, link="rtu_listen"))
    controller.watch_trend(NOW + 600)
    assert not controller.degraded
