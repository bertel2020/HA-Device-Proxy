import assert from "node:assert/strict";
import { test } from "node:test";
import { earlierFaults, faultAdvice, lastFault } from "../src/faults.js";

const C = { request_timeout_ms: 3000, connect_delay_ms: 0, request_gap_ms: 0, retries: 1, cache_ms: 0 };
const fault = (over = {}) => ({ ts: 100, client: "10.0.0.5:4000", unit: 1, function: 3, address: 40069, count: 40, error: "no answer", waited_ms: 3000, attempts: 1, answered: true, fresh: false, again: true, ...over });
const state = (over = {}) => ({ reachable: true, last_error: "no answer", last_error_at: 100, last_answer: 200, requests: 412, answered: 412, timeouts: 3, time_max_ms: 310, units: [{ unit: 1, answered: 412, failed: 0 }], fault_log: [fault()], seen: {}, ...over });
const lostTen = { requests: 100, timeouts: 10 };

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
  const f = fault({ unit: 9, answered: false, again: false });
  const units = [{ unit: 1, answered: 90, failed: 0 }, { unit: 9, answered: 0, failed: 3 }];
  assert.deepEqual(faultAdvice(C, state({ units, fault_log: [f] })), { key: "advUnit", values: { u: 9 } });
  const g = fault({ answered: false, again: false });
  assert.equal(faultAdvice(C, state({ fault_log: [g, g, g] })).key, "advRegister");
  assert.notEqual(faultAdvice(C, state({ fault_log: [g, g, { ...g, again: true }] })).key, "advRegister"); // an outage, over
});

test("a device that is down, and an error that is no timeout", () => {
  assert.equal(faultAdvice(C, state({ reachable: false })).key, "advDown");
  assert.equal(faultAdvice(C, state({ last_error: "bad CRC", fault_log: [fault({ error: "bad CRC" })] })), null);
  assert.equal(faultAdvice(C, state({ fault_log: [], last_error: "refused" })), null);
  assert.equal(faultAdvice(C, {}), null);
});

test("counted since seen, but an error from before keeps its numbers", () => {
  const seen = { counters_at: 150, requests: 400, timeouts: 3 };
  assert.deepEqual(faultAdvice(C, state({ seen })).values, { n: 3, r: 412 });
  assert.deepEqual(faultAdvice(C, state({ seen, timeouts: 4, fault_log: [fault(), fault({ ts: 160 })] })), { key: "advFew", values: { n: 12, m: 50 } });
});

test("the last error's request, and the earlier ones by request", () => {
  const log = [fault({ ts: 1 }), fault({ ts: 2, unit: 2 }), fault({ ts: 3 }), fault({ ts: 4 })];
  const m = state({ fault_log: log });
  assert.equal(lastFault(m), log[3]);
  assert.deepEqual(earlierFaults(m, log[3]).map((g) => [g.fault.ts, g.times]), [[3, 2], [2, 1]]);
  assert.equal(lastFault(state({ last_error: "refused" })), undefined);
});
