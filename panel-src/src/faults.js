// The last Modbus error in detail, and what may help against the timeouts: from the requests that
// failed (fault_log in modbus.py) and the counters. No imports, so Node loads it directly.

const MIN_REQUESTS = 50; // below that a share says nothing
const SHARE = 0.02; // of the requests: from here on timeouts are more than a hiccup
const SAME = 3; // failed requests that make a pattern
const TIMEOUT_MAX = 60000, DELAY_MAX = 10000, GAP_MAX = 1000; // ms, what is worth suggesting

const roundUp = (ms, step) => Math.ceil(ms / step) * step;

/** The failed request the last error is about, or undefined (connecting failed, or not over yet). */
export const lastFault = (m) => (m.fault_log || []).find((f) => f.last);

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
 *  with its section of the form; null when the last error is another one and timeouts are rare.
 *  A share counts the clients' requests, without those of an outage (missed in modbus.py).
 *  mapped: unit ids are changed on the way, so the client may ask for another one. */
export function faultAdvice(c, m, mapped = false) {
  const last = lastFault(m), timedOut = last?.error === "no answer", probe = last?.client === "probe";
  if (m.reachable === false) return last ? { key: "advDown", values: {} } : null;
  // counted since a setting that bears on timeouts changed, or since the counters were marked
  // as seen, whichever is later; but an error from before "seen" keeps its numbers
  const tuned = m.tuned?.at ? m.tuned : null, before = timedOut && tuned && last.ts <= tuned.at;
  const marked = { ...m.seen, at: m.seen?.counters_at || 0 };
  const base = before || marked.at <= (tuned?.at || 0) || (last && last.ts <= marked.at) ? tuned || { at: 0 } : marked;
  const since = (f) => Math.max(0, (m[f] || 0) - (base[f] ?? 0));
  const faults = (m.fault_log || []).filter((f) => f.error === "no answer" && f.client !== "probe" && f.ts > base.at);
  const asked = since("requests"), missed = since("missed");
  const share = asked >= MIN_REQUESTS ? missed / asked : 0;
  if (!timedOut && share < SHARE) return null;

  if (timedOut && !probe && !before && !last.answered) {
    // a unit that does not answer while others do: never yet, or no longer
    const units = m.units || [], unit = units.find((u) => u.unit === last.unit);
    const lost = faults.filter((f) => f.unit === last.unit && !f.answered && f.ts > (unit?.last_answer || 0));
    if (unit && lost.length >= SAME && (unit.last_answer || 0) < last.ts) {
      if (!unit.answered && (m.last_answer || 0) > last.ts) return { key: mapped ? "advUnitMapped" : "advUnit", values: { u: last.unit } };
      if (unit.answered && units.some((u) => u !== unit && (u.last_answer || 0) > last.ts)) return { key: "advUnitGone", values: { u: last.unit, t: unit.last_answer } };
    }
    // one request that never got an answer while the unit answers others
    const same = faults.filter((f) => ["unit", "function", "address", "count"].every((k) => f[k] === last[k]));
    if (last.address != null && !last.known && same.length >= SAME && (unit?.last_answer || 0) > last.ts) return { key: "advRegister", values: { u: last.unit } };
  }

  if (share >= SHARE) {
    const p = Math.round(share * 100), timeout = c.request_timeout_ms, slow = m.time_max_ms || 0;
    const single = faults.filter((f) => !f.outage);
    const raised = Math.min(TIMEOUT_MAX, roundUp(Math.max(slow * 2, timeout + 1000), 500));
    if (slow >= timeout * 0.7 && raised > timeout) return { key: "advTimeout", values: { p, m: Math.round(slow) }, set: { request_timeout_ms: raised }, sec: "pace" };
    const delay = Math.min(DELAY_MAX, Math.max(1000, (c.connect_delay_ms || 0) * 2));
    if (single.length >= SAME && single.every((f) => f.fresh && !f.answered) && delay > (c.connect_delay_ms || 0)) return { key: "advDelay", values: { p }, set: { connect_delay_ms: delay }, sec: "pace" };
    if (!c.cache_ms && (m.queue_max || 0) >= 5 && (m.shared || 0) / m.requests >= 0.1) return { key: "advCache", values: { p, q: m.queue_max }, set: { cache_ms: 1000 }, sec: "cache" };
    const gap = Math.max(50, (c.request_gap_ms || 0) * 2);
    if (gap <= GAP_MAX) return { key: "advGap", values: { p, m: Math.round(slow) }, set: { request_gap_ms: gap }, sec: "pace" };
    return { key: "advDrops", values: { p, m: Math.round(slow) } };
  }

  if (probe && !last.known) return { key: "advProbe", values: { u: last.unit } };
  // over only once the unit asked has answered again; the probe has no unit counters
  const back = probe ? (m.last_answer || 0) > last.ts : ((m.units || []).find((u) => u.unit === last.unit)?.last_answer || 0) > last.ts;
  if ((probe || last.outage) && back) return { key: "advOutage", values: {} };
  if (before) {
    // as many requests as had three timeouts before the change: fewer without one may be chance
    const enough = Math.max(MIN_REQUESTS, Math.ceil((3 * (tuned.requests || 0)) / Math.max(1, tuned.missed || 0)));
    return { key: asked < enough ? "advChanged" : "advQuiet", values: { n: asked, m: enough, t: tuned.at } };
  }
  if (probe || last.outage) return { key: "advAway", values: { u: last.unit } };
  if (asked < MIN_REQUESTS) return { key: "advFew", values: { n: asked, m: MIN_REQUESTS } };
  const lost = faults.some((f) => !f.answered && !f.outage);
  if (lost && !c.retries) return { key: "advRetry", values: {}, set: { retries: 1 }, sec: "pace" };
  return { key: lost ? "advRareLost" : "advRare", values: { n: missed, r: asked } };
}
