"""A device that slowly gets worse: answer times and the share of requests without a good
answer, per connection and hour, the last day against the two weeks before it.

Often a cable, a power supply or one program too many, long before the device is gone."""

from __future__ import annotations

import sqlite3
import statistics
from dataclasses import dataclass

from .db import TABLES, Database

RECENT = 24  # hours looked at ...
USUAL = 14 * 24  # ... against this many before them
USUAL_DAYS = 3  # of those, this many must have requests
RECENT_MIN = 100  # requests, below them nothing is said
USUAL_MIN = 500
SLOWER = 2.0  # times the usual answer time ...
SLOWER_BY = 20.0  # ... and at least this many ms more
BETTER = 1.5  # back to normal below this many times the usual
MORE = 0.05  # this much more of the requests without a good answer
FEWER = 0.025  # back to normal below this much more


@dataclass
class Counters:
    """What a connection counted since its proxy started."""

    answered: int = 0
    seconds: float = 0.0  # the answer times of those, added up
    failed: int = 0  # requests without an answer or with a broken one


@dataclass
class Verdict:
    slower: tuple[float, float] | None = None  # (ms now, usually)
    failing: tuple[float, float] | None = None  # (share now, usually)


class Trend:
    def __init__(self, db: Database | None) -> None:
        self.db = db
        self._memory: sqlite3.Connection | None = None
        if db is None:
            self._memory = sqlite3.connect(":memory:", isolation_level=None)
            self._memory.executescript(TABLES)
        self._seen: dict[str, tuple[object, Counters]] = {}  # → (whose, counted until now)

    def _execute(self, sql: str, params: tuple[object, ...] = ()) -> sqlite3.Cursor:
        if self.db is not None:
            return self.db.execute(sql, params)
        assert self._memory is not None
        return self._memory.execute(sql, params)

    def sample(
        self, connection: str, owner: object, counted: Counters, now: float, *, keep: bool = True
    ) -> None:
        """Add what came since the last sample. owner: whose counters these are; new ones
        start at nought. keep False: the device is away, which is reported as such."""
        before_owner, before = self._seen.get(connection, (None, Counters()))
        if before_owner is not owner:
            before = Counters()
        self._seen[connection] = owner, counted
        answered = counted.answered - before.answered
        failed = counted.failed - before.failed
        if not keep or answered < 0 or failed < 0 or not answered + failed:
            return
        self._execute(
            "INSERT INTO response_hours (connection, hour, answered, seconds, failed) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (connection, hour) DO UPDATE SET "
            "answered = answered + excluded.answered, seconds = seconds + excluded.seconds, "
            "failed = failed + excluded.failed",
            (connection, int(now // 3600), answered, counted.seconds - before.seconds, failed),
        )

    def prune(self, now: float) -> None:
        self._execute(
            "DELETE FROM response_hours WHERE hour <= ?", (int(now // 3600) - RECENT - USUAL,)
        )

    def judge(self, connection: str, now: float, was: Verdict | None = None) -> Verdict | None:
        """None: too little to tell. was: the last verdict, which ends only when things are
        clearly better, so it does not come and go around the limit."""
        was = was or Verdict()
        hour = int(now // 3600)
        rows = self._execute(
            "SELECT hour, answered, seconds, failed FROM response_hours "
            "WHERE connection = ? AND hour > ?",
            (connection, hour - RECENT - USUAL),
        ).fetchall()
        recent = [r for r in rows if r[0] > hour - RECENT]
        usual = [r for r in rows if r[0] <= hour - RECENT]
        if (
            sum(r[1] + r[3] for r in recent) < RECENT_MIN
            or sum(r[1] + r[3] for r in usual) < USUAL_MIN
            or len({r[0] // 24 for r in usual}) < USUAL_DAYS
        ):
            return None
        verdict = Verdict()
        # the middle of the hours' averages: one bad hour is not a trend
        times = [[r[2] / r[1] * 1000 for r in part if r[1]] for part in (recent, usual)]
        if all(times):
            ms, normal = (statistics.median(t) for t in times)
            limit = normal * (BETTER if was.slower else SLOWER)
            if ms > max(limit, normal + SLOWER_BY):
                verdict.slower = ms, normal
        share, normal = (
            sum(r[3] for r in p) / sum(r[1] + r[3] for r in p) for p in (recent, usual)
        )
        if share > normal + (FEWER if was.failing else MORE):
            verdict.failing = share, normal
        return verdict
