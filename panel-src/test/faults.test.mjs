import assert from "node:assert/strict";
import { test } from "node:test";
import { earlierFaults, faultAdvice, lastFault } from "../src/faults.js";

const C = { request_timeout_ms: 3000, connect_delay_ms: 0, request_gap_ms: 0, retries: 1, cache_ms: 0 };
const fault = (over = {}) => ({ ts: 100, client: "10.0.0.5:4000", unit: 1, function: 3, address: 40069, count: 40, error: "no answer", waited_ms: 3000, attempts: 1, answered: true, fresh: false, known: true, outage: false, last: false, ...over });
// the last entry is the one the last error is about, as the app marks it
const state = ({ fault_log = [fault()], ...over } = {}) => ({ reachable: true, last_answer: 200, requests: 412, answered: 412, missed: 3, time_max_ms: 310, units: [{ unit: 1, answered: 412, failed: 0, last_answer: 200 }], seen: {}, ...over,
  fault_log: fault_log.map((f, i) => ({ ...f, last: i === fault_log.length - 1 })) });
const lostTen = { requests: 100, missed: 10 };

test("a rare timeout the retry made up for needs nothing", () => {
  assert.deepEqual(faultAdvice(C, state()), { key: "advRare", values: { n: 3, r: 412 } });
});

test("a rare one the client noticed: a retry when there is none", () => {
  const m = state({ fault_log: [fault({ answered: false })] });
  assert.equal(faultAdvice(C, m).key, "advRareLost");
  assert.deepEqual(faultAdvice({ ...C, retries: 0 }, m).set, { retries: 1 });
});

test("few requests give no advice yet", () => {
  assert.deepEqual(faultAdvice(C, state({ requests: 12 })), { key: "advFew", values: { n: 12, m: 50 } });
});

test("answers close to the timeout: a longer one, never above what the form takes", () => {
  assert.deepEqual(faultAdvice(C, state({ ...lostTen, time_max_ms: 2870 })).set, { request_timeout_ms: 6000 });
  assert.deepEqual(faultAdvice({ ...C, request_timeout_ms: 50000 }, state({ ...lostTen, time_max_ms: 49000 })).set, { request_timeout_ms: 60000 });
  assert.notEqual(faultAdvice({ ...C, request_timeout_ms: 60000 }, state({ ...lostTen, time_max_ms: 59000 })).key, "advTimeout");
});

test("only right after connecting: a pause there", () => {
  const f = fault({ fresh: true, answered: false });
  assert.deepEqual(faultAdvice(C, state({ ...lostTen, fault_log: [f, f, f] })).set, { connect_delay_ms: 1000 });
  // one in between was not: the pause would not have helped it
  assert.deepEqual(faultAdvice(C, state({ ...lostTen, fault_log: [f, f, f, fault()] })).set, { request_gap_ms: 50 });
});

test("a fast device that drops requests: a pause between them, until that is long enough", () => {
  assert.deepEqual(faultAdvice({ ...C, request_gap_ms: 100 }, state(lostTen)).set, { request_gap_ms: 200 });
  assert.equal(faultAdvice({ ...C, request_gap_ms: 1000 }, state(lostTen)).key, "advDrops");
});

test("a queue of requests clients repeat: the cache", () => {
  assert.deepEqual(faultAdvice(C, state({ ...lostTen, queue_max: 8, shared: 30 })).set, { cache_ms: 1000 });
});

test("a unit that never answered, and a register that never does", () => {
  const f = fault({ unit: 9, answered: false, known: false, outage: true });
  const units = [{ unit: 1, answered: 90, failed: 0, last_answer: 200 }, { unit: 9, answered: 0, failed: 3, last_answer: null }];
  assert.deepEqual(faultAdvice(C, state({ units, fault_log: [f, f, f] })), { key: "advUnit", values: { u: 9 } });
  assert.equal(faultAdvice(C, state({ units, fault_log: [f, f, f] }), true).key, "advUnitMapped");
  const g = fault({ answered: false, known: false });
  assert.equal(faultAdvice(C, state({ fault_log: [g, g, g] })).key, "advRegister");
  assert.notEqual(faultAdvice(C, state({ fault_log: [g, g, { ...g, known: true }] })).key, "advRegister"); // answered before
});

test("a unit that answered before and is gone now, and back again", () => {
  const f = fault({ unit: 2, answered: false, outage: true });
  const units = (at) => [{ unit: 1, answered: 300, failed: 0, last_answer: 200 }, { unit: 2, answered: 300, failed: 12, last_answer: at }];
  assert.deepEqual(faultAdvice(C, state({ missed: 0, units: units(90), fault_log: [f, f, f] })), { key: "advUnitGone", values: { u: 2, t: 90 } });
  assert.equal(faultAdvice(C, state({ missed: 0, units: units(210), fault_log: [f, f, f] })).key, "advOutage");
});

test("an outage that is over needs no setting, however few requests there were", () => {
  const f = fault({ answered: false, outage: true });
  for (const requests of [20, 334]) assert.deepEqual(faultAdvice({ ...C, retries: 0 }, state({ requests, missed: 0, fault_log: Array(30).fill(f) })), { key: "advOutage", values: {} });
  // real timeouts beside it still count, and only their pattern
  const fresh = fault({ answered: false, fresh: true });
  assert.equal(faultAdvice(C, state({ ...lostTen, fault_log: [f, f, f, fresh, fresh, fresh] })).key, "advDelay");
});

test("a unit that has not answered since is not said to be back", () => {
  const f = fault({ unit: 9, answered: false, known: false, outage: true });
  const units = [{ unit: 1, answered: 90, failed: 0, last_answer: 200 }, { unit: 9, answered: 0, failed: 3, last_answer: null }];
  const m = state({ missed: 0, units, fault_log: [f, f, f] });
  assert.equal(faultAdvice(C, { ...m, tuned: { at: 150, requests: 400, missed: 0 } }).key, "advChanged");
  assert.deepEqual(faultAdvice(C, state({ missed: 0, units, fault_log: [f, f] })), { key: "advAway", values: { u: 9 } });
});

test("the app's own probe says nothing about the clients", () => {
  const f = fault({ client: "probe", answered: false, known: false });
  assert.deepEqual(faultAdvice(C, state({ missed: 0, fault_log: [f, f, f] })), { key: "advProbe", values: { u: 1 } });
  assert.equal(faultAdvice(C, state({ missed: 0, fault_log: [{ ...f, known: true }] })).key, "advOutage");
});

test("a device that is down, and an error that is no timeout", () => {
  assert.equal(faultAdvice(C, state({ reachable: false })).key, "advDown");
  assert.equal(faultAdvice(C, state({ fault_log: [fault({ error: "bad CRC" })] })), null);
  assert.equal(faultAdvice(C, state({ fault_log: [] })), null);
  assert.equal(faultAdvice(C, {}), null);
});

test("counted since seen, but an error from before keeps its numbers", () => {
  const seen = { counters_at: 150, requests: 400, missed: 3 };
  assert.deepEqual(faultAdvice(C, state({ seen })).values, { n: 3, r: 412 });
  assert.deepEqual(faultAdvice(C, state({ seen, missed: 4, fault_log: [fault(), fault({ ts: 160 })] })), { key: "advFew", values: { n: 12, m: 50 } });
});

test("a suggestion that was saved is not followed by the next one from the old timeouts", () => {
  const fresh = fault({ fresh: true, answered: false }), lost = fault({ answered: false });
  for (const [c, m] of [
    [C, state({ ...lostTen, time_max_ms: 2870 })],
    [C, state({ ...lostTen, fault_log: [fresh, fresh, fresh] })],
    [C, state({ ...lostTen, queue_max: 8, shared: 30 })],
    [{ ...C, retries: 0 }, state({ fault_log: [lost] })],
  ]) {
    const { set } = faultAdvice(c, m), now = { ...c, ...set };
    const tuned = { at: 150, requests: m.requests, missed: m.missed };
    const enough = Math.max(50, Math.ceil(3 * m.requests / m.missed));
    assert.deepEqual(faultAdvice(now, { ...m, tuned }), { key: "advChanged", values: { n: 0, m: enough, t: 150 } });
    const later = { ...m, tuned, requests: m.requests + enough };
    assert.deepEqual(faultAdvice(now, later), { key: "advQuiet", values: { n: enough, m: enough, t: 150 } });
    // marked as seen after the change: still about the change
    assert.equal(faultAdvice(now, { ...later, seen: { counters_at: 160, requests: later.requests, missed: m.missed } }).key, "advQuiet");
  }
});

test("after a rare timeout fifty quiet requests prove nothing", () => {
  const m = state({ missed: 1, requests: 5050, tuned: { at: 150, requests: 5000, missed: 1 } });
  assert.deepEqual(faultAdvice(C, m), { key: "advChanged", values: { n: 50, m: 15000, t: 150 } });
});

test("new timeouts after a change count from the change", () => {
  const m = state({ requests: 500, missed: 14, tuned: { at: 150, requests: 400, missed: 10 }, fault_log: [fault(), fault({ ts: 160 })] });
  assert.deepEqual(faultAdvice(C, m), { key: "advGap", values: { p: 4, m: 310 }, set: { request_gap_ms: 50 }, sec: "pace" });
  assert.equal(faultAdvice(C, { ...m, requests: 430 }).key, "advFew");
});

test("the last error's request, and the earlier ones by request", () => {
  const log = [fault({ ts: 1 }), fault({ ts: 2, unit: 2 }), fault({ ts: 3 }), fault({ ts: 4 })];
  const m = state({ fault_log: log });
  assert.equal(lastFault(m).ts, 4);
  assert.deepEqual(earlierFaults(m, lastFault(m)).map((g) => [g.fault.ts, g.times]), [[3, 2], [2, 1]]);
  assert.equal(lastFault(state({ fault_log: [] })), undefined);
});
