// The last Modbus error in detail, and what may help against the timeouts: from the requests that
// failed (fault_log in modbus.py) and the counters. No imports, so Node loads it directly.

const MIN_REQUESTS = 50; // below that a share says nothing
const SHARE = 0.02; // of the requests: from here on timeouts are more than a hiccup
const SAME = 3; // failed requests that make a pattern
const TIMEOUT_MAX = 60000, DELAY_MAX = 10000, GAP_MAX = 1000; // ms, what is worth suggesting

const roundUp = (ms, step) => Math.ceil(ms / step) * step;

/** The failed request the last error is about, or undefined (connecting failed: no request). */
export const lastFault = (m) => (m.fault_log || []).findLast((f) => f.error === m.last_error);

/** The earlier failed requests, the same one only once: [{ fault, times }], the newest first. */
export function earlierFaults(m, last) {
  const groups = new Map();
  for (const f of [...(m.fault_log || [])].reverse()) {
    if (f === last) continue;
    const key = [f.unit, f.function, f.address, f.count, f.error].join();
    const group = groups.get(key);
    if (group) group.times += 1; else groups.set(key, { fault: f, times: 1 });
  }
  return [...groups.values()];
}

/** What to do about the timeouts: { key, values, set?, sec? }, the text, and the setting to change
 *  with its section of the form; null when the last error is another one and timeouts are rare. */
export function faultAdvice(c, m) {
  const last = lastFault(m), timedOut = last?.error === "no answer";
  if (m.reachable === false) return last ? { key: "advDown", values: {} } : null;
  // since the counters were marked as seen, unless the error shown is from before
  const seen = last && last.ts <= (m.seen?.counters_at || 0) ? {} : m.seen || {};
  const since = (f) => Math.max(0, (m[f] || 0) - (seen[f] ?? 0));
  const faults = (m.fault_log || []).filter((f) => f.error === "no answer" && f.ts > (seen.counters_at || 0));
  const asked = since("requests"), timeouts = since("timeouts");
  const share = asked >= MIN_REQUESTS ? timeouts / asked : 0;
  if (!timedOut && share < SHARE) return null;

  // one unit or one request that never gets an answer while the device answers others
  if (timedOut && !last.answered && (m.last_answer || 0) > last.ts) {
    const unit = (m.units || []).find((u) => u.unit === last.unit);
    if (unit && !unit.answered && unit.failed >= SAME) return { key: "advUnit", values: { u: last.unit } };
    const same = faults.filter((f) => ["unit", "function", "address", "count"].every((k) => f[k] === last[k]));
    if (last.address != null && same.length >= SAME && same.every((f) => !f.answered && !f.again)) return { key: "advRegister", values: { u: last.unit } };
  }
  if (asked < MIN_REQUESTS) return { key: "advFew", values: { n: asked, m: MIN_REQUESTS } };

  if (share >= SHARE) {
    const p = Math.round(share * 100), timeout = c.request_timeout_ms, slow = m.time_max_ms || 0;
    const raised = Math.min(TIMEOUT_MAX, roundUp(Math.max(slow * 2, timeout + 1000), 500));
    if (slow >= timeout * 0.7 && raised > timeout) return { key: "advTimeout", values: { p, m: Math.round(slow) }, set: { request_timeout_ms: raised }, sec: "pace" };
    const delay = Math.min(DELAY_MAX, Math.max(1000, (c.connect_delay_ms || 0) * 2));
    if (faults.length >= SAME && faults.every((f) => f.fresh && !f.answered) && delay > (c.connect_delay_ms || 0)) return { key: "advDelay", values: { p }, set: { connect_delay_ms: delay }, sec: "pace" };
    if (!c.cache_ms && (m.queue_max || 0) >= 5 && (m.shared || 0) / m.requests >= 0.1) return { key: "advCache", values: { p, q: m.queue_max }, set: { cache_ms: 1000 }, sec: "cache" };
    const gap = Math.max(50, (c.request_gap_ms || 0) * 2);
    if (gap <= GAP_MAX) return { key: "advGap", values: { p, m: Math.round(slow) }, set: { request_gap_ms: gap }, sec: "pace" };
    return { key: "advDrops", values: { p, m: Math.round(slow) } };
  }
  const lost = faults.filter((f) => !f.answered).length;
  if (lost && !c.retries) return { key: "advRetry", values: {}, set: { retries: 1 }, sec: "pace" };
  return { key: lost ? "advRareLost" : "advRare", values: { n: timeouts, r: asked } };
}
