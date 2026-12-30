import { css, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { api, saveConnection, toConnection, url, useMovedDevice } from "../api.js";
import { Page } from "../app.js";
import { issues, issuesCard, mainOf, meterCards, statusCard } from "../enocean.js";
import { clientsTable as owClients, oneWireCard, writesCard as owWrites } from "../onewire.js";
import { earlierFaults, faultAdvice, lastFault } from "../faults.js";
import { DEVICE_CLASSES, TYPES, entityLine, fmtValue, identity, profileTiming, rows as decodeRows, sensorYaml, swapsFor, timingTips, width } from "../modbus.js";
import { clientName, eventText, has, lang, t, tn, plain, fmtNum, spanAgo } from "../i18n.js";
import { modeLabel } from "../record.js";
import { arrange } from "../list.js";
import { CARDS } from "../styles.js";
import { searchField, sortHead, tableStyles } from "../table-tools.js";
import { awayKey, changeNote, clientLabel, clientLimit, confirmDialog, movedNote, foldCard, switchRow, toolsCard, connectionState, copyText, dirLabel, fmtAgo, fmtBytes, fmtRate, fmtTime, flashRow, icon, jumpTo, lastErrorNote, hexLines, seenButton, toggle, webAddress, wholeNumber, withUnit } from "../ui.js";
import { certificatesCard, offered } from "../tls.js";

const LIVE_MS = 1000;
// the proxy's words for frames that are no radio telegram
const eoInfo = (info) => info.replace(/^(answer|bus|command)\b/, (w) => t(`eoKind_${w}`));
const SAMPLES = 90; // 3 minutes of state polls

const perSecond = (rate) => tn("mbRateNow", Math.round(rate * 10) / 10, { n: (Math.round(rate * 10) / 10).toLocaleString(lang) });
const perMinute = (kind, n) => `${n.toLocaleString(lang)} ${tn(`pkt_${kind}`, n)}/min`;

/** The line counters shown: [text key, field of line_errors]. */
const LINE_ERRORS = [["frame", "frame"], ["parity", "parity"], ["overrun", "overrun"], ["brk", "break"], ["bufOverrun", "buffer_overrun"]];

export class DetailPage extends Page {
  static properties = {
    state: { attribute: false }, events: { attribute: false }, connectionId: {}, tab: { attribute: false }, sub: { attribute: false },
    chunks: { state: true }, regQuery: { state: true }, regSort: { state: true }, paused: { state: true }, ascii: { state: true }, copied: { state: true },
    meter: { state: true }, job: { state: true }, search: { state: true }, dir: { state: true },
    mbForm: { state: true }, mbResult: { state: true }, acForm: { state: true }, acResult: { state: true }, wrForm: { state: true }, wrResult: { state: true }, scan: { state: true }, scanForm: { state: true }, mbDecode: { state: true }, mbEntity: { state: true }, maint: { state: true }, faultOpen: { state: true }, restarting: { state: true },
  };

  static styles = [...Page.styles, tableStyles, css`
    .clients > .scroll { margin-inline: -20px; }
    .clients thead th { border-top: 1px solid var(--line); border-radius: 0; padding-block: 11px; }
    .clients thead tr > :first-child { padding-left: 20px; }
    .clients thead tr > :last-child { padding-right: 20px; }
    /* edge to edge the box is 40 px wider than elsewhere: cards from 580 and 880 px (the Modbus table needs about 880) */
    @container (max-width: 580px) {
${CARDS(".clients table.cards")}      .clients table.cards tbody tr { padding-inline: 20px; }
    }
    @container (max-width: 880px) {
${CARDS(".clients table.cards.wide")}      .clients table.cards.wide tbody tr { padding-inline: 20px; }
    }
    @container (min-width: 581px) { .clients table:not(.wide) tbody tr > :first-child { padding-left: 20px; } .clients table:not(.wide) tbody tr > :last-child { padding-right: 20px; } }
    @container (min-width: 881px) { .clients table.wide tbody tr > :first-child { padding-left: 20px; } .clients table.wide tbody tr > :last-child { padding-right: 20px; } }
    .quiet { padding: 16px 20px; }
    .quiet .note-s { font-size: calc(13px * var(--fs, 1)); color: var(--muted); line-height: 1.35; padding-top: 4px; }
    .kv { display: grid; grid-template-columns: minmax(110px, 170px) minmax(0, 1fr); gap: 10px 16px; }
    .kv > :nth-child(odd) { color: var(--muted); }
    .tabs { display: flex; gap: 4px; overflow-x: auto; overflow-y: hidden; scrollbar-width: none; border-bottom: 1px solid var(--line); margin-bottom: 20px; }
    .tabs button { display: inline-flex; flex: none; align-items: center; gap: 7px; min-height: 46px; padding: 0 14px; border: none; border-bottom: 2px solid transparent; background: none;
      font: inherit; font-weight: 500; color: var(--muted); white-space: nowrap; cursor: pointer; }
    .tabs button:hover { color: var(--text); }
    .tabs button[aria-selected="true"] { color: var(--accent-hover); border-bottom-color: var(--accent); }
    .tabs button:focus-visible { outline-offset: -3px; } /* the row clips what stands outside a tab */
    .tabs .count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--neutral-soft); color: var(--neutral);
      font-size: max(10.5px, calc(11px * var(--fs, 1))); font-weight: 600; line-height: 1; }
    .tabs .count.warn { background: var(--warn-soft); color: var(--warn); }
    @media (max-width: 600px) { .tabs { flex-wrap: wrap; overflow: visible; } .tabs button { padding: 0 10px; } }
    .panel[hidden] { display: none; }
    /* the last error's details, below its line in the same note */
    .fault { flex: 1 0 100%; color: var(--text); border-top: 1px solid var(--warn-line); margin-top: 8px; padding-top: 10px; }
    .note.bad .fault { border-color: var(--bad-line); }
    .fault[hidden] { display: none; }
    .fault .kv { grid-template-columns: minmax(76px, max-content) minmax(0, 1fr); gap: 4px 14px; font-size: calc(13px * var(--fs, 1)); }
    .fault .kv > * { overflow-wrap: anywhere; }
    .fault .adv { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; border-top: inherit; margin-top: 10px; padding-top: 10px; }
    .fault .adv > span { flex: 1; min-width: min(100%, 220px); }
    .seen.more svg { transition: transform .15s; } .seen.more[aria-expanded="true"] svg { transform: rotate(180deg); }
    .headnotes { margin: 8px 0 20px; }
    .headnotes:empty { display: none; } /* no notes: the tabs close up to the head */
    .ov .pair { align-items: start; }  /* a short card beside a long one does not stretch into empty space */
    /* under a curve: how far back it goes, the middle, now; only the middle may wrap */
    .axis { flex-wrap: nowrap; font-size: max(10.5px, calc(12px * var(--fs, 1))); }
    .axis > :not(:nth-child(2)) { flex: none; white-space: nowrap; }
    .axis > :nth-child(2) { text-align: center; }
    /* the overview: what happens left, the addresses beside it; on a narrow screen the addresses before the events */
    .ov { display: grid; grid-template-columns: minmax(0, 1fr); gap: 20px; }
    .ov > * { min-width: 0; display: flex; flex-direction: column; gap: 20px; }
    @media (min-width: 1100px) {
      .ov { grid-template-columns: minmax(0, 1fr) minmax(320px, 400px); grid-template-rows: auto 1fr; align-items: start; }
      .ov > .ov-side { grid-column: 2; grid-row: 1 / span 2; }
    }
    /* "Live and recording": the live view, the recording and the files beside it */
    .lv { display: grid; grid-template-columns: minmax(0, 1fr); gap: 20px; align-items: start; }
    .lv > * { min-width: 0; }
    @media (min-width: 1100px) { .lv { grid-template-columns: minmax(0, 1fr) minmax(320px, 420px); } }
    .lv-strip { display: none; }
    .short { display: none; }
    @media (max-width: 600px) { .long { display: none; } .short { display: inline; } }
    @media (max-width: 1099px) {
      .lv-strip { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
      .lv-strip .btn { min-height: 44px; }
    }
    .live { max-height: max(340px, 60vh); overflow: auto; white-space: normal; }
    .live table { font-family: "Roboto Mono", ui-monospace, Menlo, monospace; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--code-text); }
    .live td { border: none; padding: 2px 8px; white-space: pre; vertical-align: top; }
    .live .info { white-space: normal; overflow-wrap: anywhere; }
    .live td.fit { width: 1%; }
    .live td.frame { white-space: normal; overflow-wrap: anywhere; }
    .live td.frame .info { display: inline-block; margin-right: 16px; }
    @media (max-width: 600px) {
      .live table, .live tbody { display: block; }
      .live tr { display: grid; grid-template-columns: auto auto minmax(0, 1fr); align-items: baseline; gap: 2px 8px; padding: 5px 8px; }
      .live td { padding: 0; }
      .live td.frame .info { display: block; }  /* the bytes start a line of their own, not after the text */
      .live td.fit { width: auto; }
      .live td.hex { grid-column: 1 / 3; }
      .live td.frame { grid-column: 1 / -1; }
    }
    .dir { display: inline-block; min-width: 78px; white-space: nowrap; text-align: center; border-radius: 6px; padding: 0 6px; }
    .rx { background: #1f3a52; color: #9ccbf0; } .tx { background: #4a3a1c; color: #f4c77d; } .mark { background: #2a3038; color: #c5ccd5; }
    ol { list-style: none; margin: 0; padding: 0; }
    ol.recent { display: grid; grid-template-columns: max-content auto 1fr; column-gap: 10px; row-gap: 10px; align-items: baseline; }
    ol.recent li { display: contents; }
    ol.recent time { color: var(--muted); font-size: calc(13px * var(--fs, 1)); font-variant-numeric: tabular-nums; white-space: nowrap; }
    ol.recent .dot { align-self: center; }
    ol.recent .txt { overflow-wrap: anywhere; min-width: 0; }
    .grid4 { display: grid; grid-template-columns: 1fr 2fr 1fr 1fr; gap: 10px; }
    .grid5 { display: grid; grid-template-columns: repeat(4, 1fr) 7rem; gap: 10px; align-items: end; }
    .grid5 > .btn:last-child { grid-column: 5; justify-self: end; }
    @media (max-width: 560px) { .grid4, .grid5 { grid-template-columns: 1fr 1fr; } .grid4 > :nth-child(2), .grid5 > label:has(select) { grid-column: span 2; } .grid5 > .btn:last-child { grid-column: span 2; justify-self: end; } }

  `];

  constructor() {
    super();
    this.chunks = [];
    this.regQuery = "";
    this.regSort = { key: "name", dir: 1 };
    this.paused = false;
    this.ascii = true;
    this.search = "";
    this.dir = "";
    this._samples = [];
    this._after = 0;
    this.mbForm = { unit: 1, function: 3, address: 0, count: 10 };
    this.acForm = { host: "", unit: 1, function: 6, address: 0, count: 1 };
    this.mbDecode = { type: "float32", swap: "none", scale: 1 };
    this.mbEntity = { name: "", uom: "", deviceClass: "", address: null };
    this.maint = { host: "", minutes: 30 };
    this.wrForm = { unit: 1, function: 6, address: 0, values: "0" };
    this.scanForm = { first: 1, last: 247, timeout_ms: 200 };
    this.tab = "";
    this._visited = new Set();  // the tabs shown so far: built once, then only hidden, so what was typed stays
    this.addEventListener("dp-jump", (e) => this._jump(e.detail));
    // the device of the address has been shown: without it there, the same jump works again
    this.addEventListener("dp-found", () => this._go(this.tab));
  }

  /** Another tab: its address replaces this one, so "back" leaves the connection and a reload stays. */
  _go(tab) {
    this.tab = tab;  // at once, so updateComplete waits for the tab; the route follows
    history.replaceState(null, "", `#/connection/${this.connectionId}${tab === "overview" ? "" : `/${tab}`}`);
    this.dispatchEvent(new CustomEvent("dp-tab", { bubbles: true, composed: true }));
  }

  // the form of the "Settings" tab: leaving the connection asks first, its own tabs and links do not
  _dirty() { return !!this.renderRoot.querySelector("dp-edit")?._dirty(); }
  discard() { this.renderRoot.querySelector("dp-edit")?.discard(); }
  _keeps(hash) {
    const [page, id] = hash.replace(/^#\/?/, "").split("/");
    return (page === "connection" || page === "edit") && id === this.connectionId;
  }

  /** A link to a card: its tab first, then the card (opened if it is folded). */
  async _jump(id) {
    this._go(id === "mbexceptions" || id === "mbread" ? "registers" : "overview");
    await this.updateComplete;
    const target = this.renderRoot.getElementById(id);
    const fold = target?.querySelector("details");
    if (fold) fold.open = true;
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  _tabKeys(e, keys) {
    const at = keys.indexOf(e.target.closest('[role="tab"]')?.dataset.tab);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1 + keys.length, Home: 0, End: keys.length - 1 }[e.key];
    if (at < 0 || to === undefined) return;
    e.preventDefault();
    const next = keys[to % keys.length];
    this.renderRoot.querySelector(`[data-tab="${next}"]`).focus();
    this._go(next);
  }

  updated(changed) {
    // the units are rows of this page; the other devices are shown by their own lists (.find)
    if (this.tab === "registers" && this.sub && ["sub", "tab", "connectionId"].some((k) => changed.has(k))) {
      flashRow(this.renderRoot, this.sub);
      this._go(this.tab);
    }
    if (!changed.has("tab") && !changed.has("connectionId")) return;
    if (this.tab === "live") this._poll();
    // a phone's tab row scrolls: the chosen one stays in view
    const row = this.renderRoot.querySelector(".tabs"), now = row?.querySelector('[aria-selected="true"]');
    if (!now) return;
    const box = row.getBoundingClientRect(), own = now.getBoundingClientRect();
    if (own.left < box.left) row.scrollLeft -= box.left - own.left;
    else if (own.right > box.right) row.scrollLeft += own.right - box.right;
  }

  connectedCallback() {
    super.connectedCallback();
    this._timer = setInterval(() => this._poll(), LIVE_MS);
    this._poll();
    if (this.connectionId) this._resumeJobs();  // the same page shown again
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._timer);
    this._stopJobs();
    if (this.job?.state === "running") this.job = null;  // followed on when shown again
    if (this.scan?.state === "running") this.scan = null;
  }

  /** The polls of tool runs (baud rate, scan): they belong to the connection shown. */
  _jobPoll(job, set) {
    const id = this.connectionId;
    let misses = 0;  // polls in a row that failed: one lost answer does not end the run
    let asking = false;  // a slow answer: the next poll waits, an older "running" never follows "done"
    let ended = false;
    const end = () => { ended = true; clearInterval(timer); this._jobs.delete(timer); };
    const timer = setInterval(async () => {
      if (asking || ended) return;
      asking = true;
      try {
        const result = await api(`api/jobs/${job}`);
        if (ended) return;
        if (this.connectionId !== id) { this._stopJobs(); return; }
        misses = 0;
        set(result);
        if (result.state !== "running") end();
      } catch (err) {
        if (ended) return;
        if (this.connectionId !== id) { this._stopJobs(); return; }
        if (err.status !== 404 && ++misses < 5) return;  // 404: the app started anew, the run is gone
        end();
        set({ state: "failed", error: err.message, done: 0, total: 0, results: [] });
      } finally { asking = false; }
    }, 1000);
    (this._jobs ||= new Set()).add(timer);
  }

  /** A run started before (the page left and opened again, another browser): followed on. */
  async _resumeJobs() {
    const id = this.connectionId;
    let running;
    try { running = await api(`api/tools/${id}/jobs`); } catch { return; }  // the run only shows later
    if (this.connectionId !== id) return;
    if (running.detect && !this.job) {
      this.job = { state: "running", done: 0, total: 0 };
      this._jobPoll(running.detect, (result) => { this.job = result; });
    }
    if (running.scan && !this.scan) {
      this.scan = { state: "running", done: 0, total: 0, results: [] };
      this._jobPoll(running.scan, (result) => { this.scan = result; });
    }
  }

  _stopJobs() {
    for (const timer of this._jobs || []) clearInterval(timer);
    this._jobs?.clear();
  }

  willUpdate(changed) {
    if (changed.has("connectionId")) {
      this.regQuery = ""; this.chunks = []; this._after = 0; this._samples = []; this._rqSamples = []; this._rq = null; this.search = ""; this.dir = "";
      this.job = this.scan = this.meter = this.mbResult = this.wrResult = null; this.copied = this.faultOpen = false;
      this._stopJobs();
      this._visited.clear();
      if (this.connectionId) this._resumeJobs();
    }
    if (changed.has("state") && this.state) {
      if (this._boot && this.state.boot !== this._boot) { this.chunks = []; this._after = 0; }  // the app restarted
      this._boot = this.state.boot;
    }
    if (changed.has("state") || changed.has("connectionId")) {  // another connection: its first value at once
      const c = this.connection(this.connectionId);
      const now = Date.now() / 1000;
      if (c) this._samples = [...this._samples, { t: now, v: c.data_rate || 0, packets: c.packet_rate || 0 }].slice(-SAMPLES);
      if (c && c.kind === "modbus" && c.modbus && typeof c.modbus.requests === "number") {
        const last = this._rq;
        if (last && now > last.t && c.modbus.requests >= last.n) this._rqSamples = [...(this._rqSamples || []), { t: now, v: (c.modbus.requests - last.n) / (now - last.t) }].slice(-SAMPLES);
        this._rq = { t: now, n: c.modbus.requests };
      }
    }
  }

  async _poll() {
    if (this.paused || !this.connectionId || document.hidden || this.tab !== "live") return;
    this.requestUpdate();
    if (this._polling) return;  // the last one is still on its way
    const id = this.connectionId, after = this._after;
    this._polling = true;
    try {
      const fresh = await api(`api/live/${id}?after=${after}`);
      if (fresh.length && id === this.connectionId && after === this._after) {  // not for another one
        this._after = fresh[fresh.length - 1].seq;
        this.chunks = [...this.chunks, ...fresh].slice(-400);
      }
    } catch { /* shown by the frame */ } finally { this._polling = false; }
  }

  async _enable(c, enabled) {
    if (!enabled && c.clients.length && !(await confirmDialog(this, tn("offConfirm", c.clients.length, { n: c.name, c: c.clients.length }), t("switchOff")))) return;
    try {
      await api(`api/connections/${c.id}/enabled`, { method: "POST", body: { enabled } });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _checkMeter() {
    const id = this.connectionId;  // the answer belongs to it, not to one shown meanwhile
    try {
      const meter = await api(`api/tools/${id}/meter`);
      if (id !== this.connectionId) return;
      this.meter = meter; this.meterAt = Date.now() / 1000;
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _detect() {
    const id = this.connectionId;
    if (!(await confirmDialog(this, t("baudConfirm"), t("start"))) || id !== this.connectionId) return;
    try {
      const { job } = await api(`api/tools/${id}/detect`, { method: "POST" });
      if (id !== this.connectionId) return;  // shown again, the run is followed there (_resumeJobs)
      this.job = { state: "running", done: 0, total: 0 };
      this._jobPoll(job, (result) => { this.job = result; });
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _useCandidate(c, r) {
    try {
      await saveConnection({ ...toConnection(c), baud: r.baud, data_bits: r.data_bits, parity: r.parity, stop_bits: r.stop_bits });
      this.toast(t("saved"));
      this.job = null;
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  // a test connection: where its answers come from, and whether Home Assistant gets its registers

  async _testEntities(c, on) {
    try {
      await saveConnection({ ...toConnection(c), test_entities: on });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _deleteTest(c) {
    if (!(await confirmDialog(this, t("deleteConfirm", { n: c.name }), t("delete"), { danger: true }))) return;
    try {
      await api(`api/connections/${c.id}`, { method: "DELETE" });
      this.toast(t("connDeleted", { n: c.name }));
      this.refresh();
      location.hash = "#/connections";
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _testNote(c) {
    const r = c.recording || {};
    if (r.missing) {
      return html`<div class="note bad" role="alert"><b>${t("tcMissing")}</b> · ${t("tcMissingHint")}
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px"><button class="btn btn-d" @click=${() => this._deleteTest(c)}>${t("delete")}</button>
          <a class="btn btn-s" href="#/trace">${t("traceTitle")}</a></div></div>`;
    }
    const mqtt = this.state.settings.mqtt_enabled && this.state.mqtt.connected;
    return html`<div class="note info"><b style="overflow-wrap:anywhere">${t("tcSource", { file: c.replay_name })}</b><br>${t(...awayKey(c))} ${t("tcWarn")}</div>
      ${c.register_entities ? html`<section class="card" aria-label=${t("tcEntities")}><div class="rows">${switchRow({ label: t("tcEntities"),
        hint: mqtt ? `${t("tcEntitiesHint")} ${t("tcEntitiesUse")}` : t("tcEntitiesNoMqtt"), checked: !!c.test_entities,
        disabled: !mqtt && !c.test_entities, onChange: (v) => this._testEntities(c, v) })}</div>
        ${r.not_recorded?.length ? html`<p class="hint" style="margin:0;color:var(--warn)">${t("tcNotRecorded", { lines: r.not_recorded.join(", ") })}</p>` : ""}</section>` : ""}`;
  }

  async _useMoved(c, d) {
    if (!(await confirmDialog(this, t("movedAsk", { n: c.name, d: d.stable }), t("movedUse")))) return;
    try {
      await useMovedDevice(c, d);
      this.toast(t("saved"));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** How much of the device's time went to this client, among those connected. */
  _share(c, client) {
    const total = c.clients.reduce((sum, cl) => sum + cl.busy, 0);
    if (!total) return "–";
    const percent = Math.round((client.busy / total) * 100);
    return html`<span style="display:flex;align-items:center;gap:8px;min-width:90px"><span style="flex:1;height:6px;border-radius:3px;background:var(--line);overflow:hidden"><span style="display:block;height:100%;width:${percent}%;background:var(--accent)"></span></span><span>${percent} %</span></span>`;
  }

  /** How long this client's answers took: one bar per range, the numbers as its title. */
  _times(client) {
    const times = client.times || [], most = Math.max(...times, 0);
    if (!most) return "–";
    const ranges = ["≤10 ms", "≤50 ms", "≤100 ms", "≤500 ms", "≤1 s", ">1 s"];
    const text = times.map((n, i) => `${ranges[i]}: ${n}`).join(" · ");
    return html`<span role="img" aria-label=${text} title=${text} style="display:inline-flex;align-items:flex-end;gap:2px;height:18px">${times.map((n) =>
      html`<span style="width:6px;height:${n ? Math.max(2, Math.round((n / most) * 18)) : 1}px;background:${n ? "var(--accent)" : "var(--line)"}"></span>`)}</span>`;
  }

  /** In one sentence whether the clients get in each other's way; a device does one thing at a time. */
  _sharing(c) {
    const asking = c.clients.filter((cl) => cl.requests > cl.cached);
    const answer = (c.modbus || {}).time_avg_ms;
    if (asking.length < 2 || !answer) return "";
    const worst = asking.reduce((a, b) => (b.wait_avg_ms > a.wait_avg_ms ? b : a));
    // taking turns, a request waits for at most one request of each of the others
    const busy = worst.wait_avg_ms > asking.length * answer;
    return html`<p class="hint" style="margin:8px 0 0;${busy ? "color:var(--warn)" : ""}">${busy
      ? t("mbSharingBusy", { n: clientName(worst.address, c.id) || worst.address, w: worst.wait_avg_ms, a: answer })
      : t("mbSharingOk", { w: worst.wait_avg_ms })}</p>`;
  }

  /** The clients' last writes: who changed what, and what was refused. */
  _writeLog(c) {
    const writes = [...((c.modbus || {}).writes || [])].reverse();
    if (!writes.length) return "";
    const cls = { written: "ok", failed: "warn", blocked: "bad", outside: "bad" };
    return foldCard("device_proxy.mbwrites", "t-writes", t("mbWrites"), t("mbWritesSub", { n: writes.length }), html`
      <div class="scroll"><table><thead><tr><th>${t("timeTh")}</th><th>${t("clientTh")}</th><th>Unit</th><th>FC</th><th>${t("mbAddress")}</th><th>${t("mbValues")}</th><th></th></tr></thead>
        <tbody>${writes.map((w) => html`<tr><td style="white-space:nowrap">${fmtTime(w.ts, false, true)}</td>
          <td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${w.client}${clientName(w.client, c.id) ? html` <b style="font-family:inherit;font-weight:500">${clientName(w.client, c.id)}</b>` : ""}</td>
          <td>${w.unit}</td><td>${String(w.function).padStart(2, "0")}</td><td class="mono">${w.address ?? "–"}${w.count > 1 ? ` ×${w.count}` : ""}</td>
          <td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${w.values.join(", ") || "–"}</td><td><span class="chip ${cls[w.result]}">${t(`wr_${w.result}`)}</span></td></tr>`)}</tbody></table></div>
      ${c.write_registers ? html`<p class="hint" style="margin:0">${t("mbWriteRegistersNow", { r: c.write_registers })}</p>` : ""}`, false, "", true);
  }

  /** The device's exception answers: which unit, function and registers, how often, so a
   * harmless "illegal data address" can be told from a wrong value or a failing device. */
  _exceptionLog(c) {
    const seen = [...((c.modbus || {}).exception_log || [])].reverse();
    if (!seen.length) return "";
    const cls = { 1: "warn", 2: "", 3: "warn" };
    return foldCard("device_proxy.mbexceptions", "t-exc", t("mbExcLog"), tn("mbExcLogSub", seen.length, { n: seen.length }), html`
      <div class="scroll"><table class="cards wide"><thead><tr><th>${t("mbExcTh")}</th><th>Unit</th><th>FC</th><th>${t("mbAddress")}</th><th style="text-align:right">${t("mbExcTimes")}</th><th>${t("timeTh")}</th><th>${t("clientTh")}</th></tr></thead>
        <tbody>${seen.map((e) => html`<tr><td><span class="chip ${cls[e.code] ?? "bad"}">${e.code.toString(16).toUpperCase().padStart(2, "0")} · ${has(`ex_${e.code}`) ? t(`ex_${e.code}`) : t("ex_other")}</span></td>
          <td data-l="Unit">${e.unit}</td><td data-l="FC">${String(e.function).padStart(2, "0")}</td><td data-l=${t("mbAddress")} class="mono">${e.address ?? "–"}${e.count > 1 ? `–${e.address + e.count - 1}` : ""}</td>
          <td data-l=${t("mbExcTimes")} style="text-align:right">${e.times.toLocaleString(lang)}</td>
          <td data-l=${t("timeTh")} style="white-space:nowrap">${fmtTime(e.ts, false, true)}${e.times > 1 ? html` <span class="hint">${t("mbExcFirst", { t: fmtTime(e.first, false, true) })}</span>` : ""}</td>
          <td data-l=${t("clientTh")} class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${e.client}${clientName(e.client, c.id) ? html` <b style="font-family:inherit;font-weight:500">${clientName(e.client, c.id)}</b>` : ""}</td></tr>`)}</tbody></table></div>
      <p class="hint" style="margin:0">${t("mbExcLogHint")}</p>`, false, "mbexceptions", true);
  }

  _exclusiveNote(c) {
    const x = c.exclusive;
    if (!x) return "";
    const left = Math.max(1, Math.round((x.until * 1000 - Date.now()) / 60000));
    // past its time, still connected: ending now would cut it off (ser2net), so it waits
    const text = Date.now() >= x.until * 1000 && x.latest > x.until
      ? t("maintWaiting", { h: x.host, t: fmtTime(x.latest) })
      : t("maintActive", { h: x.host, m: left });
    return html`<div class="note warn" role="status" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
      <span style="flex:1;min-width:0">${text}</span>
      <button class="btn btn-s" @click=${() => this._endExclusive(c)}>${t("maintEnd")}</button></div>`;
  }

  /** One computer alone for a while (service tool, firmware update), the others kept out. */
  _maintenance(c) {
    if (c.exclusive || !c.enabled || (c.kind === "serial" && this.state.source === "custom")) return "";
    const f = this.maint;
    const hosts = [...new Set(c.clients.map((cl) => cl.address.replace(/^\[?(.*?)\]?:\d+$/, "$1")))];
    return foldCard("device_proxy.maint", "t-maint", t("maint"), t("maintSub"), html`
      <p class="hint" style="margin:0">${t("maintText")}</p>
      ${hosts.length ? html`<div style="display:flex;flex-wrap:wrap;gap:6px">${hosts.map((h) => html`<button class="chip ${f.host === h ? "info" : ""}" style="cursor:pointer;border:none" @click=${() => { this.maint = { ...f, host: h }; }}>${h}${clientName(`${h}:0`, c.id) ? ` · ${clientName(`${h}:0`, c.id)}` : ""}</button>`)}</div>` : ""}
      <div class="grid4" style="grid-template-columns:2fr 1fr auto;align-items:end">
        <label class="fld"><span class="lbl">${t("maintHost")}</span><input class="inp mono" placeholder="192.168.1.35" .value=${f.host} @input=${(e) => { this.maint = { ...f, host: e.target.value.trim() }; }}></label>
        <label class="fld"><span class="lbl">${t("maintMinutes")}</span><select class="inp" @change=${(e) => { this.maint = { ...f, minutes: Number(e.target.value) }; }}>
          ${[15, 30, 60, 120, 240].map((m) => html`<option value=${m} .selected=${f.minutes === m}>${m} min</option>`)}</select></label>
        <button class="btn btn-s" ?disabled=${!f.host} @click=${() => this._startExclusive(c)}>${t("maintStart")}</button>
      </div>`, false, "", true);
  }

  async _startExclusive(c) {
    const f = this.maint;
    if (!(await confirmDialog(this, t("maintAsk", { n: c.name, h: f.host, m: f.minutes }), t("maintStart")))) return;
    try {
      await api(`api/connections/${c.id}/exclusive`, { method: "POST", body: f });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _endExclusive(c) {
    try {
      await api(`api/connections/${c.id}/exclusive`, { method: "DELETE" });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _disconnect(c) {
    if (!(await confirmDialog(this, t("disconnectAsk", { n: c.name }), t("disconnectClients")))) return;
    try {
      const { count } = await api(`api/connections/${c.id}/disconnect`, { method: "POST" });
      this.toast(t("disconnected", { n: count }));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** Close the device or proxy and open it again; for a USB adapter also a USB reset. */
  _restart(c) {
    if (!c.enabled || (c.kind === "serial" && this.state.source === "custom")) return "";
    const usb = (c.device && c.usb && c.usb.vendor_id && (c.kind !== "serial" || c.source === "device"))
      || (c.kind === "onewire" && c.link === "usb" && !!(c.onewire?.adapters || []).length);
    const busy = this.restarting === c.id;
    return foldCard("device_proxy.restart", "t-restart", t("restartTitle"), t("restartSub"), html`
      <p class="hint" style="margin:0">${t("restartText")}${usb ? ` ${t("usbResetText")}` : ""}</p>
      ${c.silence_restart ? html`<p class="hint" style="margin:0">${t("restartAuto", { m: c.silence_minutes, a: t(`silenceRestart_${c.silence_restart}`) })}</p>` : ""}
      <div style="display:flex;flex-wrap:wrap;gap:8px">
        <button class="btn btn-s" ?disabled=${busy} @click=${() => this._doRestart(c, false)}>${t("restartBtn")}</button>
        ${usb ? html`<button class="btn btn-g" ?disabled=${busy} @click=${() => this._doRestart(c, true)}>${t("usbResetBtn")}</button>` : ""}
        ${c.power_switch ? html`<button class="btn btn-g" ?disabled=${busy} @click=${() => this._doPower(c)}>${t("powerBtn")}</button>` : ""}
      </div>`, false, "", true);
  }

  async _doPower(c) {
    if (!(await confirmDialog(this, t("powerAsk", { n: c.name, s: c.power_switch, c: c.clients.length }), t("powerBtn")))) return;
    this.restarting = c.id;
    try {
      const r = await api(`api/connections/${c.id}/restart`, { method: "POST", body: { power: true } });
      this.toast(r.power_error ? `${t("powerFailed")}: ${r.power_error}` : t("powerDone"));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
    this.restarting = null;
  }

  async _doRestart(c, usb) {
    const ask = tn(usb ? "usbResetAsk" : "restartAsk", c.clients.length, { n: c.name, c: c.clients.length });
    if (!(await confirmDialog(this, ask, t(usb ? "usbResetBtn" : "restartBtn")))) return;
    this.restarting = c.id;
    try {
      const r = await api(`api/connections/${c.id}/restart`, { method: "POST", body: { usb } });
      this.toast(r.usb_error ? `${t("usbResetFailed")}: ${r.usb_error}` : t(usb ? "usbResetDone" : "restartDone"));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
    this.restarting = null;
  }

  async _mbRead() {
    const id = this.connectionId, form = { ...this.mbForm };  // "add as entity" must not land in another one
    try {
      const result = await api(`api/tools/${id}/modbus/read`, { method: "POST", body: form });
      if (id === this.connectionId) this.mbResult = { ...result, form };
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _mbWrite(c) {
    const f = this.wrForm;
    const values = f.values.split(/[\s,;]+/).filter(Boolean).map(Number);
    if (!values.length || values.some((v) => !Number.isInteger(v))) { this.toast(`${t("error")}: ${t("mbValues")}`); return; }
    const shown = values.length > 6 ? `${values.slice(0, 6).join(", ")} …` : values.join(", ");
    if (!(await confirmDialog(this, t("mbWriteAsk", { n: c.name, u: f.unit, f: String(f.function).padStart(2, "0"), a: f.address, v: shown }), t("mbWriteBtn")))) return;
    const id = this.connectionId;
    try {
      const result = await api(`api/tools/${id}/modbus/write`, { method: "POST", body: { unit: f.unit, function: f.function, address: f.address, values } });
      if (id === this.connectionId) this.wrResult = { ...result, form: { ...f }, values };
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _mbScan() {
    const id = this.connectionId;
    try {
      const { job } = await api(`api/tools/${id}/modbus/scan`, { method: "POST", body: this.scanForm });
      if (id !== this.connectionId) return;
      this.scan = { state: "running", done: 0, total: this.scanForm.last - this.scanForm.first + 1, results: [] };
      this._jobPoll(job, (result) => { this.scan = result; });
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _access() {
    const id = this.connectionId;
    let result;
    try {
      result = await api(`api/tools/${id}/modbus/access`, { method: "POST", body: this.acForm });
    } catch (err) {
      result = { error: err.message };
    }
    if (id === this.connectionId) this.acResult = result;
  }

  /** The answer of the access check in words: who decides and what the client gets. */
  _accessText(r) {
    if (r.error) return html`<div class="note bad">${plain(r.error)}</div>`;
    const route = r.route ? ` ${t("acRoute", { r: r.route })}` : "";
    if (!r.connect) return html`<div class="note bad">${t(`ac_${r.why}`, { b: r.bind })}</div>`;
    const own = r.rule ? ` ${t("acByRule", { c: r.rule })}` : "";
    if (r.allowed) return html`<div class="note ok">${t(r.write ? "ac_write" : "ac_read")}${own}${route}</div>`;
    return html`<div class="note warn">${t(`ac_${r.why}`, { by: r.by, r: r.route })}${own}${r.why === "no_route" ? "" : route}</div>`;
  }

  _num(form, key, label, prop, unit = "") {
    return html`<label class="fld"><span class="lbl">${label}</span>${withUnit(html`<input class="inp" inputmode="numeric" .value=${String(form[key])}
      @input=${(e) => { this[prop] = { ...this[prop], [key]: wholeNumber(e, this[prop][key]) }; }}>`, unit)}</label>`;
  }

  /** The timing of the vendor the scan found; the port stays, the device answers on it. */
  async _useProfile(c, profile) {
    const timing = profileTiming(profile);
    if (!(await confirmDialog(this, t("mbProfileAsk", { p: t(`tpl_${profile}`), t: timing.request_timeout_ms, d: timing.connect_delay_ms, g: timing.request_gap_ms }), t("mbProfileApply")))) return;
    try {
      await saveConnection(toConnection({ ...c, template: profile, ...timing }));
      this.toast(t("mbProfileDone"));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** The register entities with their last values (the app reads them itself). */
  _registerValues(c) {
    const rows = (c.register_entities || "").split("\n").map((l) => l.trim().split(/\s+/)).filter((p) => p.length >= 9);
    if (!rows.length) return html`<section class="card" aria-labelledby="t-mbent"><h2 id="t-mbent">${t("mbEntities")}</h2><p class="hint">${t("mbEntitiesNone")}</p></section>`;
    const values = (c.modbus || {}).entity_values || {};
    const all = rows.map((p) => ({ name: p.slice(8).join(" "), unit: p[0], address: p[2], uom: p[6], value: values[`reg_${p[0]}_${p[1]}_${p[2]}`] }));
    const columns = [{ key: "name", label: "Name", dir: 1 }, { key: "unit", label: "Unit", dir: 1 }, { key: "address", label: t("mbAddress"), dir: 1 }, { key: "value", label: t("mbValue"), dir: -1, num: true }];
    const { key, dir } = this.regSort;
    const shown = arrange(all, { query: this.regQuery, dir, text: (r) => `${r.name} ${r.address}`, value: (r) => (key === "unit" || key === "address" ? Number(r[key]) : r[key]) });
    return foldCard("device_proxy.mbentities", "t-mbent", t("mbEntities"), tn("mbEntitiesCard", rows.length, { n: rows.length, s: c.entity_seconds }), html`
      <div class="filters">${searchField(this.regQuery, t("mbEntitiesSearch"), (q) => { this.regQuery = q; })}
        <span class="hint count" role="status">${t("shownOf", { n: shown.length, m: all.length })}</span></div>
      ${shown.length ? html`<div class="scroll"><table class="sorted"><thead><tr>${sortHead(columns, this.regSort, (sort) => { this.regSort = sort; })}</tr></thead>
        <tbody>${shown.map((r) => html`<tr><td>${r.name}</td><td class="mono">${r.unit}</td><td class="mono">${r.address}</td>
          <td style="text-align:right">${r.value === null || r.value === undefined ? "–" : html`${fmtValue(r.value)}${r.uom !== "-" ? ` ${r.uom}` : ""}`}</td></tr>`)}</tbody></table></div>`
        : html`<p class="hint">${t("listNoMatch")}</p>`}`, false, "", true);
  }

  /** The decoded register as an entity: one more line in the connection's register_entities. */
  async _mbAddEntity(c, r, list, swap) {
    const d = this.mbDecode, e = this.mbEntity;
    if (!e.name.trim()) { this.toast(t("mbEntityNoName")); return; }
    const address = e.address !== null && list.some((row) => row.address === e.address) ? e.address : list[0].address;
    const type = d.type, count = type === "string" ? r.values.length : width(type, r.values.length);
    const line = entityLine({ unit: r.form.unit, fc: r.form.function, address, type, swap, scale: d.scale, count, uom: e.uom, deviceClass: e.deviceClass, name: e.name });
    const lines = (c.register_entities || "").trimEnd();
    try {
      await saveConnection(toConnection({ ...c, register_entities: lines ? `${lines}\n${line}` : line }));
      this.toast(t("mbEntityAdded"));
      this.mbEntity = { name: "", uom: "", deviceClass: "", address: null };
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** The registers read as one data type, with a sensor for Home Assistant to copy. */
  _mbDecoded(r, c) {
    const d = this.mbDecode, swaps = swapsFor(d.type);
    const swap = swaps.includes(d.swap) ? d.swap : "none";
    const n = width(d.type, r.values.length), list = decodeRows(r.values, r.form.address, d.type, swap, d.scale);
    const yaml = sensorYaml({ unit: r.form.unit, fc: r.form.function, address: r.form.address, type: d.type, swap, scale: d.scale, count: r.values.length });
    const hex4 = (v) => v.toString(16).toUpperCase().padStart(4, "0");
    return html`<details class="fold" style="border-top:1px solid var(--line-2);padding-top:10px" ?open=${this._decodeOpen} @toggle=${(e) => { this._decodeOpen = e.target.open; }}>
      <summary>${t("mbDecode")}</summary>
      <p class="hint">${t("mbDecodeSub")}</p>
      <div class="grid4" style="margin-top:8px">
        <label class="fld"><span class="lbl">${t("mbType")}</span><select class="inp" @change=${(e) => { this.mbDecode = { ...d, type: e.target.value }; }}>
          ${TYPES.map((v) => html`<option value=${v} .selected=${d.type === v}>${v}</option>`)}</select></label>
        <label class="fld"><span class="lbl">${t("mbSwap")}</span><select class="inp" @change=${(e) => { this.mbDecode = { ...d, swap: e.target.value }; }}>
          ${swaps.map((v) => html`<option value=${v} .selected=${swap === v}>${t(`swap_${v}`)}</option>`)}</select></label>
        <label class="fld"><span class="lbl">${t("mbScale")}</span><input class="inp" inputmode="decimal" .value=${String(d.scale)}
          @change=${(e) => { const v = Number(String(e.target.value).replace(",", ".")); this.mbDecode = { ...d, scale: Number.isFinite(v) && v !== 0 ? v : 1 }; }}></label>
      </div>
      ${list.length ? html`<div class="scroll"><table style="min-width:360px"><thead><tr><th>${t("mbAddress")}</th><th>${t("mbRegisters")}</th><th style="text-align:right">${t("mbValue")}</th></tr></thead>
        <tbody>${list.map((row) => html`<tr><td class="mono">${row.address}</td><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${row.regs.map(hex4).join(" ")}</td><td style="text-align:right">${fmtValue(row.value)}</td></tr>`)}</tbody></table></div>`
        : html`<p class="hint">${t("mbDecodeShort", { n })}</p>`}
      ${list.length ? html`<div class="grp" style="margin-top:10px"><h3>${t("mbEntityAdd")}</h3><p class="hint">${t("mbEntityAddSub")}</p>
        <div class="grid4" style="margin-top:8px">
          <label class="fld"><span class="lbl">Name</span><input class="inp" maxlength="64" .value=${this.mbEntity.name} @input=${(e) => { this.mbEntity = { ...this.mbEntity, name: e.target.value }; }}></label>
          ${list.length > 1 ? html`<label class="fld"><span class="lbl">${t("mbAddress")}</span><select class="inp" @change=${(e) => { this.mbEntity = { ...this.mbEntity, address: Number(e.target.value) }; }}>
            ${list.map((row) => html`<option value=${row.address} .selected=${this.mbEntity.address === row.address}>${row.address}</option>`)}</select></label>` : ""}
          <label class="fld"><span class="lbl">${t("mbEntityUom")}</span><input class="inp" maxlength="16" placeholder="W" .value=${this.mbEntity.uom} @input=${(e) => { this.mbEntity = { ...this.mbEntity, uom: e.target.value }; }}></label>
          <label class="fld"><span class="lbl">${t("mbEntityClass")}</span><select class="inp" @change=${(e) => { this.mbEntity = { ...this.mbEntity, deviceClass: e.target.value }; }}>
            <option value="" .selected=${!this.mbEntity.deviceClass}>–</option>${DEVICE_CLASSES.map((v) => html`<option value=${v} .selected=${this.mbEntity.deviceClass === v}>${v}</option>`)}</select></label>
        </div>
        <div style="margin-top:8px"><button class="btn btn-s" @click=${() => this._mbAddEntity(c, r, list, swap)}>${t("mbEntityAdd")}</button></div></div>` : ""}
      <div class="row" style="margin:8px 0"><p class="hint" style="margin:0;flex:1">${t("mbSensorYaml", { a: r.form.address })}</p>${this._copyBtn("mb-sensor", yaml)}</div>
      <div class="code">${yaml}</div>
    </details>`;
  }

  _exText(code) {
    return code === null || code === undefined ? t("mbNoAnswer") : t("mbException", { c: code.toString(16).toUpperCase().padStart(2, "0"), n: has(`ex_${code}`) ? t(`ex_${code}`) : t("ex_other") });
  }

  _modbusRegisters(c) {
    const f = this.mbForm, r = this.mbResult, w = this.wrForm, wr = this.wrResult;
    const locked = c.write_access === "none";
    const same = !!(wr && wr.ok && wr.readback && wr.readback.ok && wr.readback.values.length === wr.values.length && wr.readback.values.every((v, i) => v === wr.values[i]));
    const signed = (v) => (v > 32767 ? v - 65536 : v);
    const hex4 = (v) => `0x${v.toString(16).toUpperCase().padStart(4, "0")}`;
    return foldCard("device_proxy.mbrw", "t-mbrw", t("mbRwTitle"), t("mbRwSub"), html`
      <div><b style="font-weight:500">${t("mbReadTitle")}</b><p class="hint">${t("mbReadSub")}</p></div>
      <div class="grid5">
        ${this._num(f, "unit", t("mbUnit"), "mbForm")}
        <label class="fld"><span class="lbl">${t("mbFunction")}</span><select class="inp" @change=${(e) => { this.mbForm = { ...f, function: Number(e.target.value) }; }}>
          ${[3, 4, 1, 2].map((v) => html`<option value=${v} .selected=${f.function === v}>${t(`fc_${v}`)}</option>`)}</select></label>
        ${this._num(f, "address", t("mbAddress"), "mbForm")}
        ${this._num(f, "count", t("mbCount"), "mbForm")}
        <button class="btn btn-s" ?disabled=${!c.enabled} @click=${this._mbRead}>${t("mbReadBtn")}</button>
      </div>
      ${r ? r.ok ? html`<div class="scroll"><table style="min-width:360px"><thead><tr><th>${t("mbAddress")}</th>
          ${r.form.function >= 3 ? html`<th style="text-align:right">${t("mbUnsigned")}</th><th style="text-align:right">${t("mbSigned")}</th><th style="text-align:right">Hex</th>` : html`<th style="text-align:right">${t("mbBit")}</th>`}</tr></thead>
          <tbody>${r.values.map((v, i) => html`<tr><td class="mono">${r.form.address + i}</td>
            ${r.form.function >= 3 ? html`<td style="text-align:right">${v}</td><td style="text-align:right">${signed(v)}</td><td class="mono" style="text-align:right">${hex4(v)}</td>` : html`<td style="text-align:right">${v}</td>`}</tr>`)}</tbody></table></div>
          <p class="hint">${t("mbReadTime", { ms: r.time_ms })}</p>
          ${r.form.function >= 3 ? this._mbDecoded(r, c) : ""}`
        : html`<div class="note warn">${this._exText(r.exception)}</div>` : ""}
      <div style="border-top:1px solid var(--line-2);padding-top:12px"><b style="font-weight:500">${t("mbWriteTitle")}</b><p class="hint">${t("mbWriteToolSub")}</p></div>
      <div class="grid5">
        ${this._num(w, "unit", t("mbUnit"), "wrForm")}
        <label class="fld"><span class="lbl">${t("mbFunction")}</span><select class="inp" @change=${(e) => { this.wrForm = { ...w, function: Number(e.target.value) }; }}>
          ${[6, 16, 5, 15].map((v) => html`<option value=${v} .selected=${w.function === v}>${t(`fcw_${v}`)}</option>`)}</select></label>
        ${this._num(w, "address", t("mbAddress"), "wrForm")}
        <label class="fld"><span class="lbl">${t("mbValues")}</span><input class="inp mono" .value=${w.values} placeholder=${w.function === 5 || w.function === 15 ? "1" : "300"}
          @input=${(e) => { this.wrForm = { ...w, values: e.target.value }; }}></label>
        <button class="btn btn-s" ?disabled=${!c.enabled || locked} @click=${() => this._mbWrite(c)}>${t("mbWriteBtn")}</button>
      </div>
      ${locked ? html`<p class="hint">${t("mbWriteLocked")} <a href="#/edit/${c.id}">${t("edit")}</a></p>` : ""}
      ${wr ? wr.ok ? html`<div class="note ok">${t("mbWritten", { ms: wr.time_ms })}${wr.readback && wr.readback.ok ? html` · ${t("mbReadback", { v: wr.readback.values.join(", ") })}
          · <b>${same ? t("mbReadbackSame") : t("mbReadbackDiff")}</b>` : ""}</div>`
        : html`<div class="note warn">${this._exText(wr.exception)}</div>` : ""}
    `, !!r, "mbread", true);
  }

  _modbusTools(c) {
    const sc = this.scan;
    return toolsCard("device_proxy.mbtools", "t-mtools", t("mbToolsSub"), html`
      <div class="row"><div><b style="font-weight:500">${t("mbScanTitle")}</b><p class="hint">${t("mbScanSub")}</p></div></div>
      <div class="grid5">
        ${this._num(this.scanForm, "first", t("mbFirst"), "scanForm")}
        ${this._num(this.scanForm, "last", t("mbLast"), "scanForm")}
        ${this._num(this.scanForm, "timeout_ms", t("mbScanTimeout"), "scanForm", "ms")}
        <button class="btn btn-s" ?disabled=${!c.enabled || (sc && sc.state === "running")} @click=${this._mbScan}>${t("start")}</button>
      </div>
      ${sc ? html`${sc.state === "running" ? html`<p class="hint" role="status">${sc.phase === "identify" ? t("mbIdentifying") : t("detecting", { d: sc.done, t: sc.total })}</p>` : ""}
        ${sc.state === "failed" ? html`<div class="note bad">${t("error")}: ${sc.error}</div>` : ""}
        ${sc.results.length ? html`<div style="display:flex;flex-wrap:wrap;gap:6px">${sc.results.map((u) => html`<button class="chip ${u.exception === null ? "ok" : "info"}" style="cursor:pointer;border:none"
          title=${u.exception === null ? "" : this._exText(u.exception)} @click=${() => { this.mbForm = { ...this.mbForm, unit: u.unit }; this._jump("mbread"); }}>Unit ${u.unit}</button>`)}</div>`
          : sc.state === "done" ? html`<p class="hint">${t("mbScanNone")}</p>` : ""}
        ${sc.results.map((u) => [u, identity(u)]).filter(([, id]) => id).map(([u, id]) => html`<div class="well" style="display:flex;flex-direction:column;gap:2px">
          <div><b style="font-weight:500">Unit ${u.unit} · ${[id.vendor, id.product].filter(Boolean).join(" ")}</b>${id.revision ? html` <span class="hint">${id.revision}</span>` : ""}</div>
          ${id.sunspec !== null ? html`<span class="hint">${t("mbSunspec", { a: id.sunspec })}</span>` : ""}
          ${id.integration ? html`<span class="hint">${t("mbIntegration", { i: id.integration })}</span>` : ""}
          ${id.profile && c.template !== id.profile ? html`<div style="margin-top:6px"><button class="btn btn-g" @click=${() => this._useProfile(c, id.profile)}>${t("mbProfileUse", { p: t(`tpl_${id.profile}`) })}</button></div>` : ""}</div>`)}` : ""}
      <div style="border-top:1px solid var(--line-2);padding-top:12px"><b style="font-weight:500">${t("acTitle")}</b><p class="hint">${t("acSub")}</p></div>
      <div class="grid5">
        <label class="fld"><span class="lbl">${t("acHost")}</span><input class="inp mono" .value=${this.acForm.host} placeholder="192.168.1.50"
          @input=${(e) => { this.acForm = { ...this.acForm, host: e.target.value.trim() }; }} @keydown=${(e) => { if (e.key === "Enter") this._access(); }}></label>
        ${this._num(this.acForm, "unit", t("mbUnit"), "acForm")}
        <label class="fld"><span class="lbl">${t("mbFunction")}</span><select class="inp" @change=${(e) => { this.acForm = { ...this.acForm, function: Number(e.target.value) }; }}>
          ${[3, 4, 1, 2].map((v) => html`<option value=${v} .selected=${this.acForm.function === v}>${t(`fc_${v}`)}</option>`)}
          ${[6, 16, 5, 15].map((v) => html`<option value=${v} .selected=${this.acForm.function === v}>${t(`fcw_${v}`)}</option>`)}</select></label>
        ${this._num(this.acForm, "address", t("mbAddress"), "acForm")}
        <button class="btn btn-s" ?disabled=${!this.acForm.host} @click=${this._access}>${t("acCheck")}</button>
      </div>
      ${this.acResult ? this._accessText(this.acResult) : ""}
    `, !!sc || !!this.acResult);
  }

  _tools(c) {
    const m = this.meter, job = this.job;
    const best = job && job.state === "done" ? job.results.filter((r) => r.score >= 0.6) : [];
    const fmt = (r) => `${r.baud} ${r.data_bits}${r.parity.toUpperCase()}${r.stop_bits}`;
    const value = (r) => typeof r.value === "number" && r.unit === "Wh" ? `${(r.value / 1000).toLocaleString(lang, { maximumFractionDigits: 3 })} kWh` : `${r.value} ${r.unit}`;
    const blocked = !c.enabled ? "toolOff" : c.present === false ? "toolMissing" : "";
    const meterFirst = ["ehz_sml", "ehz_d0"].includes(c.template) || !!(m && m.bytes && m.protocol !== "unknown");
    const meter = (head) => html`<div class="row ${head ? "" : "sep"}"><div><b style="font-weight:500">${t("meterCheck")}</b>${blocked ? "" : html`<p class="hint">${t("meterCheckSub")}</p>`}${blocked ? html`<p class="hint" style="color:var(--bad)">${t(blocked)}</p>` : ""}</div>
        <button class="btn btn-s" ?disabled=${!!blocked} @click=${this._checkMeter}>${t("toolCheck")}</button></div>
      ${m ? m.bytes ? html`<div class="well" style="display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center"><span class="chip ${m.protocol === "unknown" ? "warn" : "info"}">${t(`proto_${m.protocol}`)}</span>
            ${m.telegrams ? html`<span class="chip">${tn("telegrams", m.telegrams, { n: m.telegrams })}</span>
              <span class="chip ${m.valid === m.telegrams ? "ok" : "warn"}">${t(m.protocol === "sml" ? "validCrc" : "validD0", { n: m.valid })}</span>` : ""}
            ${this.meterAt ? html`<span class="hint" style="margin-left:auto">${t("checkedAt", { t: fmtTime(this.meterAt, false) })}</span>` : ""}</div>
          ${m.readings.length ? html`<table><tbody>${m.readings.slice(0, 12).map((r) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${r.obis}</td><td>${r.name ? t(`obis_${r.obis}`) : ""}</td><td style="text-align:right">${value(r)}</td></tr>`)}</tbody></table>` : ""}
        </div>` : html`<div class="well hint" style="font-size: calc(13px * var(--fs, 1))">${t("noData30")} ${t("noData30Help")} <a href="#/edit/${c.id}">${t("edit")}</a></div>` : ""}`;
    const baud = (head) => html`<div class="row ${head ? "" : "sep"}"><div><b style="font-weight:500">${t("baudDetect")}</b>${blocked ? html`<p class="hint" style="color:var(--bad)">${t(blocked)}</p>` : html`<p class="hint">${t("baudDetectSub")}</p>`}</div>
        <button class="btn btn-s" ?disabled=${!!blocked || (job && job.state === "running")} @click=${this._detect}>${t("toolStart")}</button></div>
      ${job ? job.state === "running" ? html`<p class="hint" role="status">${t("detecting", { d: job.done, t: job.total || "…" })}</p>`
        : job.state === "failed" ? html`<div class="note bad">${t("error")}: ${job.error}</div>`
        : best.length ? html`<div class="note ok"><b>${t("detected", { b: best[0].baud, f: fmt(best[0]).split(" ")[1] })}</b> · ${t(`proto_${best[0].protocol}`)}</div>
          <div class="hint">${t("candidates")}:</div>
          ${best.slice(0, 3).map((r) => html`<div class="row well"><span class="mono">${fmt(r)}</span><span class="hint">${t("score")} ${Math.round(r.score * 100)} %</span>
            <button class="btn btn-g" @click=${() => this._useCandidate(c, r)}>${t("applyThis")}</button></div>`)}`
        : html`<div class="note warn">${t("noDetect")}</div>` : ""}`;
    if (c.source === "tcp") return toolsCard("device_proxy.tools.serial", "t-tools", t("toolsSubSerial"), meter(true), !!m);
    return toolsCard("device_proxy.tools.serial", "t-tools", t("toolsSubSerial"), meterFirst ? html`${meter(true)}${baud(false)}` : html`${baud(true)}
        <details class="sep fold" ?open=${!!m}><summary>${t("moreTools")}</summary><div style="margin-top:10px;display:flex;flex-direction:column;gap:12px">${meter(true)}</div></details>`, !!m || !!job);
  }

  _copyBtn(key, text) {
    const label = this.copied === key ? t("copied") : t("copy");
    return html`<button class="btn btn-g" style="min-height:32px;padding:0 8px" aria-label=${label} title=${label} @click=${() => this._copy(key, text)}>${icon(this.copied === key ? "check" : "copy", 16)}</button>`;
  }

  async _copy(key, text) {
    if (await copyText(text)) { this.copied = key; setTimeout(() => { if (this.copied === key) this.copied = ""; }, 2000); }
  }

  _matches(ch) {
    if (this.dir && ch.direction !== this.dir) return false;
    const q = this.search.trim().toLowerCase().replace(/[\s:-]/g, "");
    if (!q) return true;
    return (ch.info || "").toLowerCase().replace(/[\s:-]/g, "").includes(q) || (ch.hex || "").toLowerCase().replace(/\s/g, "").includes(q);
  }

  async _take(hex) {
    this._go("tools");
    await this.updateComplete;
    const tools = this.renderRoot.querySelector("dp-enocean-tools");
    if (!tools) return;
    await tools.updateComplete;
    const fold = tools.renderRoot.querySelector("details");
    if (fold) fold.open = true;
    tools.take(hex);
    tools.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  _live(kind) {
    const modbus = kind === "modbus", enocean = kind === "enocean", onewire = kind === "onewire";
    const asked = modbus || onewire; // lines are requests and answers: the badge says so
    const all = this.chunks.slice().reverse(); // newest first, like the event log
    const rows = (enocean ? all.filter((ch) => this._matches(ch)) : all).slice(0, 200);
    const sender = (info) => (info.match(/[0-9A-F]{2}(-[0-9A-F]{2}){3}/) || [])[0];
    // a Modbus line ends in the client's address; with one client only it is said once in the subtitle
    const via = (info = "") => (info.match(/ · (\[?[0-9a-f.:]+\]?:\d+)$/i) || [])[1];
    const clients = new Set(modbus ? rows.map((ch) => via(ch.info)).filter(Boolean) : []);
    const only = clients.size === 1 ? [...clients][0] : "";
    const infoOf = (ch) => (only && via(ch.info) === only ? ch.info.slice(0, -(only.length + 3)) : ch.info);
    return html`<section class="card" aria-labelledby="t-live">
      <div class="row"><div><h2 id="t-live">${t("live")}</h2><p class="hint">${t(kind === "tcp" ? "liveSubTcp" : enocean ? "liveSubEo" : modbus ? "liveSubMb" : onewire ? "liveSubOw" : "liveSub")}${only ? ` ${t("liveClientOnly", { a: only })}` : ""}</p>
          <p class="hint">${t("liveCap", { n: 400 })}${rows.length ? ` · ${tn("linesShown", rows.length, { n: rows.length })}` : ""}${this.paused ? ` · ${t("paused")}` : ""}</p></div>
        <div style="display:flex;flex-wrap:wrap;gap:4px">
          ${modbus || enocean || onewire || kind === "tcp" ? "" : html`<button class="btn btn-g" aria-pressed=${this.ascii ? "true" : "false"} @click=${() => { this.ascii = !this.ascii; }}>${this.ascii ? t("hexOnly") : t("hexAscii")}</button>`}
          <button class="btn btn-g" @click=${() => { this.paused = !this.paused; }}>${this.paused ? t("resume") : t("pause")}</button>
          <button class="btn btn-g" ?disabled=${!this.chunks.length} @click=${() => { this.chunks = []; }}>${t("clearView")}</button>
          <a class="btn btn-g" href=${url(`api/tools/${this.connectionId}/testcase`)} download title=${t(enocean ? "testcaseTipEo" : modbus || onewire ? "testcaseTipMb" : "testcaseTipSerial")}>${t("testcase")}</a>
        </div></div>
      ${enocean ? html`<div class="row" style="justify-content:flex-start;gap:8px">
        <input class="inp" style="flex:1 1 200px" type="search" aria-label=${t("eoSearch")} placeholder=${t("eoSearch")} .value=${this.search} @input=${(e) => { this.search = e.target.value; }}>
        <div class="seg" role="group" aria-label=${t("eoDirection")}>${[["", t("eoBoth")], ["rx", t("dir_rx")], ["tx", t("dir_tx")]].map(([v, l]) => html`<button type="button" aria-pressed=${this.dir === v ? "true" : "false"} @click=${() => { this.dir = v; }}>${l}</button>`)}</div>
        ${this.search || this.dir ? html`<span class="hint">${t("eoShown", { n: rows.length, m: all.length })}</span>` : ""}</div>` : ""}
      ${rows.length ? html`<div class="code live" style="padding:8px 4px"><table><tbody>
        ${rows.map((ch) => html`<tr>
          <td class="fit" style="color:#8f9ba8">${new Date(ch.ts * 1000).toLocaleTimeString(lang, { hour12: false })}.${String(Math.floor(ch.ts * 1000) % 1000).padStart(3, "0")}</td>
          <td class="fit"><span class="dir ${ch.direction === "rx" ? "rx" : ch.direction === "tx" ? "tx" : "mark"}">${dirLabel(ch.direction, asked ? "modbus" : kind)}</span></td>
          <td class=${ch.info ? "frame" : "hex"}>${ch.info ? html`<div class="info" style="color:#9fb3c8">${enocean && sender(ch.info) ? html`<a href="#" style="color:inherit" title=${t("eoOnlySender")}
            @click=${(e) => { e.preventDefault(); this.search = sender(ch.info); }}>${ch.info}</a>` : eoInfo(infoOf(ch))}</div>` : ""}${ch.direction === "open" || ch.direction === "close" ? ch.text : ch.hex ? (ch.info ? ch.hex : hexLines(ch.hex.split(" "), " ")) : html`<div style="white-space:pre-wrap;overflow-wrap:anywhere">${ch.text}</div>`}${enocean ? html`<div style="display:flex;gap:4px;margin-top:2px"><button class="btn btn-g" style="min-height:24px;padding:0 6px;font-size: max(10.5px, calc(12px * var(--fs, 1)));color:#9ccbf0" @click=${() => this._copy(`f${ch.seq}`, ch.hex)}>${this.copied === `f${ch.seq}` ? t("copied") : t("copy")}</button>
            <button class="btn btn-g tap" style="min-height:24px;padding:0 6px;font-size: max(10.5px, calc(12px * var(--fs, 1)));color:#9ccbf0" @click=${() => this._take(ch.hex)}>${t("eoTake")}</button></div>` : ""}</td>
          ${!ch.info && !enocean && kind !== "tcp" && this.ascii && ch.hex ? html`<td style="color:#9fb3c8">${hexLines(ch.text.replace(/[^\x20-\x7e]/g, ".").split(""), "")}</td>` : ""}
        </tr>`)}</tbody></table></div>` : html`<div class="well hint" style="font-size: calc(14px * var(--fs, 1))">${t(enocean ? (all.length ? "eoNoMatch" : "liveEmptyEo") : modbus ? "liveEmptyMb" : onewire ? "liveEmptyOw" : "liveEmpty")}</div>`}
    </section>`;
  }

  /** Where the recording stands, above the live view where its card is further down. */
  _recStrip(c) {
    const toCard = async () => {
      const panel = this.renderRoot.querySelector("dp-record");
      await panel?.updateComplete;
      const card = panel?.renderRoot.getElementById("record");
      card?.scrollIntoView({ behavior: "smooth", block: "center" });
      card?.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    };
    return html`<div class="well lv-strip"><span>${c.trace === "off" ? t("recStripOff") : html`<span class="dot" style="display:inline-block;color:var(--accent);margin-right:6px"></span>${t("recording", { m: modeLabel(c, c.trace) })}`}</span>
      <button class="btn btn-s" @click=${toCard}>${t("recChange")}</button></div>`;
  }

  _haSnippet(c) {
    const ha = c.addresses.find((a) => a.target === "ha");
    if (!ha || !ha.reachable) return "";
    const yaml = `modbus:\n  - name: ${JSON.stringify(c.name)}\n    type: tcp\n    host: ${ha.host}\n    port: ${c.port}\n    # ${t("haSnippetComment")}`;
    return foldCard("device_proxy.hasnippet", "t-ha", t("haSnippet"), t("haFoldSub"), html`
      <p class="hint" style="margin:0">${t("haUiSteps", { h: ha.host, p: c.port })}</p>
      <p class="hint" style="margin:0">${t("haUnitHint")} <a href="https://www.home-assistant.io/integrations/modbus/" target="_blank" rel="noopener">${t("haDocs")}</a></p>
      <details class="fold" style="border-top:1px solid var(--line-2);padding-top:10px"><summary>${t("haYamlSummary")}</summary>
        <div class="row" style="margin:8px 0"><p class="hint" style="margin:0;flex:1">${t("haYamlSub")}</p>
          ${this._copyBtn("ha-yaml", yaml)}</div>
        <div class="code">${yaml}</div></details>
    `, false, "", !matchMedia("(max-width: 600px)").matches);
  }

  /** Under the head: what to enter in Home Assistant, without opening the card with all addresses. */
  _headAddress(c) {
    const ha = c.addresses.find((a) => a.target === "ha");
    const url = ha?.reachable ? Object.values(ha.urls)[0] : "";
    const web = webAddress(c);
    if (!url && !web) return "";
    const line = (label, value) => html`<div style="display:flex;flex-wrap:wrap;align-items:center;gap:2px 8px">
      <span class="hint">${label}</span><span style="display:inline-flex;align-items:center;gap:4px;min-width:0">${value}</span></div>`;
    return html`<div style="display:flex;flex-direction:column;gap:4px;margin:-8px 0 4px">
      ${url ? line(t("headAddress"), html`<span class="mono" style="overflow-wrap:anywhere">${url}</span>${this._copyBtn("head", url)}`) : ""}
      ${web ? line(t("headDevice"), html`<a class="mono" style="overflow-wrap:anywhere" href=${web} target="_blank" rel="noopener">${web} ${icon("external", 14)}</a>`) : ""}</div>`;
  }

  _addresses(c) {
    return foldCard("device_proxy.addresses", "t-addr", t("addresses"), t("addressesSub"), html`
      <div class="addrs">
              ${c.addresses.map((a) => html`<div class="well">
                <div class="row" style="justify-content:flex-start;gap:8px"><span class="dot" style="color:${a.reachable ? "var(--ok)" : "var(--muted)"}"></span>
                  <b style="font-weight:500;${a.reachable ? "" : "color:var(--muted)"}">${t(`target_${a.target}`)}</b></div>
                ${Object.entries(a.urls).map(([k, u]) => html`<div class="row" style="gap:4px;margin-top:4px">
                  <span class="mono" style="font-size: calc(13px * var(--fs, 1));overflow-wrap:anywhere">${u}</span>
                  ${this._copyBtn(`${a.target}${k}`, u)}</div>`)}
                ${a.reachable ? "" : html`<div class="hint" style="margin-top:2px">${a.host ? html`${t(`why_${a.why}`, { a: c.remaddr })}${a.why === "network" ? html` <a href="#/settings/net">${t("settingsTitle")}</a>` : html` <a href="#/edit/${c.id}">${t("edit")}</a>`}` : t("lanUnknown")}</div>`}
              </div>`)}
    </div>
    `, false, "addresses", !matchMedia("(max-width: 600px)").matches);
  }

  /** The last error's details for lastErrorNote; null when nothing is known beyond its text. */
  _fault(c, m) {
    const last = lastFault(m), mapped = !!c.unit_map || this.state.connections.some((x) => (x.unit_routes || "").includes(c.id)), advice = faultAdvice(c, m, mapped);
    if (!last && !advice) return null;
    return { open: !!this.faultOpen, toggle: () => { this.faultOpen = !this.faultOpen; }, body: () => this._faultBody(c, m, last, advice) };
  }

  _faultBody(c, m, f, advice) {
    const asked = (x) => `Unit ${x.unit} · FC${String(x.function).padStart(2, "0")}${x.address == null ? "" : ` · ${t("mbAddress")} ${x.address}${x.count > 1 ? `–${x.address + x.count - 1}` : ""}`}`;
    const ms = (v) => Math.round(v).toLocaleString(lang);
    const earlier = f ? earlierFaults(m, f) : [];
    const [field, value] = Object.entries(advice?.set || {})[0] || [];
    const values = Object.fromEntries(Object.entries(advice?.values || {}).map(([k, v]) => [k, k === "t" ? fmtTime(v) : v.toLocaleString(lang)]));
    return html`${f ? html`<div class="kv">
        <span>${t("faultAsked")}</span><span>${asked(f)}</span>
        <span>${t("clientTh")}</span><span>${f.client === "probe" ? t("faultProbe") : clientName(f.client, c.id) || f.client}</span>
        ${f.error === "no answer" ? html`<span>${t("faultWaited")}</span><span>${ms(f.waited_ms)} ms${m.time_max_ms ? ` ${t("faultUsual", { a: ms(m.time_avg_ms), m: ms(m.time_max_ms) })}` : ""}</span>` : ""}
        <span>${t("faultEnd")}</span><span>${f.answered ? t("faultRetried", { n: f.attempts + 1 }) : `${tn(f.error === "no answer" ? "faultLost" : "faultBroken", f.attempts, { n: f.attempts })}${f.client === "probe" ? "" : `, ${t("faultClient")}`}`}</span>
        ${earlier.length ? html`<span>${t("faultEarlier")}</span><span>${earlier.slice(0, 3).map(({ fault: x, times }) => html`<div>${fmtTime(x.ts, true, true)} · ${asked(x)}${x.error === f.error ? "" : ` · ${plain(x.error)}`}${times > 1 ? ` · ${times}×` : ""}</div>`)}${earlier.length > 3 ? html`<div class="hint">${t("faultMore", { n: earlier.length - 3 })}</div>` : ""}</span>` : ""}
      </div>` : ""}
      ${advice ? html`<div class="adv" style=${f ? "" : "border:0;margin:0;padding:0"}><span><b style="font-weight:500">${t(`${advice.key}T`, values)}</b> ${t(advice.key, values)}</span>
        ${field ? html`<button class="btn btn-s" @click=${() => this._suggest(advice)}>${t(`set_${field}`, { v: value.toLocaleString(lang) })}</button>` : ""}</div>` : ""}`;
  }

  /** A suggested setting: filled in in the "Settings" tab, to be looked at and saved there. */
  async _suggest({ set, sec }) {
    this._go("settings");
    await this.updateComplete;
    const form = this.renderRoot.querySelector("dp-edit");
    await form.updateComplete;
    await form.suggest(set, sec);
  }

  _modbusCard(m, c) {
    const tips = timingTips(c, m);
    const reach = m.reachable === true ? ["mbReachable", "ok"] : m.reachable === false ? ["mbUnreachable", "bad"] : ["mbUnknown", ""];
    const rq = this._rqSamples || [];
    // counted since they were marked as seen, if they were
    const seen = m.seen || {};
    const problems = [["timeouts", "mbTimeouts"], ["exceptions", "mbExceptions"], ["errors", "mbErrors"], ["blocked", "mbBlocked"]]
      .map(([f, k]) => [k, Math.max(0, (m[f] ?? 0) - (seen[f] ?? 0))]).filter(([, v]) => v);
    const excLog = (m.exception_log || []).length;
    const summary = !m.requests ? t("mbNoRequests") : m.answered === m.requests ? (m.exceptions ? t("mbAllAnsweredExc", { e: m.exceptions.toLocaleString(lang) }) : t("mbAllAnswered")) : t("mbSomeAnswered", { a: m.answered });
    const rate = rq.length ? rq.slice(-5).reduce((sum, x) => sum + x.v, 0) / Math.min(rq.length, 5) : 0;
    return html`<section class="card" aria-labelledby="t-mb">
      <div class="row"><h2 id="t-mb">${t("mbStats")}</h2><span class="chip ${reach[1]}"><span class="dot"></span>${t(reach[0])}</span></div>
      <div class="big">${(m.requests ?? 0).toLocaleString(lang)}<small>${summary}</small></div>
      <dp-curve .samples=${rq} .text=${(x) => perSecond(x.v)} label=${t("mbRate")}></dp-curve>
      <div class="row hint axis"><span>${spanAgo((this._rqSamples?.length || 1) * 2)}</span><span>${perSecond(rate)}</span><span>${t("sparkNow")}</span></div>
      <div class="row hint"><span>${t("mbTime")}</span><span>${m.answered ? t("mbTimeVal", { a: m.time_avg_ms, m: m.time_max_ms }) : "–"}</span></div>
      <div class="row hint"><span>${t("mbLastAnswer")}</span><span>${m.last_answer ? fmtAgo(m.last_answer) : t("never")}</span></div>
      ${problems.length || m.cached || m.probes || (m.queue ?? 0) > 1 ? html`<div style="display:flex;flex-wrap:wrap;gap:6px">
        ${problems.map(([k, v]) => k === "mbExceptions" && excLog
          ? html`<button class="chip warn" @click=${(ev) => jumpTo(ev, "mbexceptions")} title=${t("jumpExceptions")}>${v} ${t(k)}${icon("link", 13)}</button>`
          : html`<span class="chip warn">${v} ${t(k)}</span>`)}
        ${problems.length ? seenButton(c.id, "counters") : ""}
        ${problems.length && seen.counters_at ? html`<span class="hint" style="align-self:center">${t("seenSince", { t: fmtTime(seen.counters_at, true) })}</span>` : ""}
        ${m.cached ? html`<span class="chip">${m.cached} ${t("mbCached")}</span>` : ""}${m.probes ? html`<span class="chip">${m.probes} ${t("mbProbes")}</span>` : ""}
        ${(m.queue ?? 0) > 1 ? html`<span class="chip">${t("mbQueue")} ${m.queue} / ${m.queue_max ?? 0}</span>` : ""}</div>` : ""}
      ${m.listen_error ? html`<div class="note bad">${t("mbListenError", { e: plain(m.listen_error) })}</div>` : ""}
      ${m.listen ? html`<div style="display:flex;flex-direction:column;gap:6px;border-top:1px solid var(--line-2);padding-top:10px">
        <b style="font-weight:500">${t("mbListenTitle")}</b>
        ${m.listen.frames ? html`<span class="hint">${t("mbListenVal", { f: m.listen.frames.toLocaleString(lang), r: m.listen.registers.toLocaleString(lang), t: m.listen.last_frame ? fmtAgo(m.listen.last_frame) : "–" })}</span>
          <div style="display:flex;flex-wrap:wrap;gap:6px">${m.listen.ranges.map((r) => html`<span class="chip mono" title=${fmtAgo(r.heard)}>Unit ${r.unit} · FC0${r.function} · ${r.first}${r.last > r.first ? `–${r.last}` : ""}</span>`)}</div>`
          : html`<div class="note warn">${t("mbListenNone")}</div>`}
        ${m.listen.dropped ? html`<span class="hint">${tn("mbListenDropped", m.listen.dropped, { n: m.listen.dropped.toLocaleString(lang) })}</span>` : ""}</div>` : ""}
      ${lastErrorNote(c, m, this._fault(c, m))}
      ${tips.length ? html`<div style="display:flex;flex-direction:column;gap:6px;border-top:1px solid var(--line-2);padding-top:10px">
        <b style="font-weight:500">${t("tipsTitle")}</b>
        ${tips.map(([key, values]) => html`<div class="note ${key === "tipCacheSaves" ? "ok" : "info"}">${t(key, values)}${key === "tipExceptions" && excLog
          ? html` <a href="#" @click=${(ev) => jumpTo(ev, "mbexceptions")}>${t("jumpExceptions")}</a>` : ""}</div>`)}
        <p class="hint" style="margin:0">${t("tipsHint")} <a href="#/edit/${c.id}">${t("edit")}</a></p></div>` : ""}
    </section>`;
  }

  /** The clients' requests per device behind the proxy (unit ID). */
  _units(m) {
    if (!(m.units || []).length) return "";
    return html`<section class="card" aria-labelledby="t-units">
      <div class="row"><h2 id="t-units">${t("mbUnits")}</h2><span class="hint">${t("mbUnitsSub")}</span></div>
      <div class="scroll"><table class="cards"><thead><tr><th>${t("mbUnit")}</th><th style="text-align:right">${t("mbRequests")}</th>
        <th style="text-align:right" title=${t("mbTipExceptions")}>${t("mbExceptions")}</th><th style="text-align:right" title=${t("mbTipFailed")}>${t("mbFailed")}</th><th style="text-align:right">${t("mbTimeShort")}</th><th>${t("mbLastAnswer")}</th></tr></thead>
        <tbody>${m.units.map((u) => html`<tr data-find=${u.unit}><td class="mono"><span class="cardlbl">${t("mbUnit")} </span>${u.unit}</td><td data-l=${t("mbRequests")} style="text-align:right">${u.requests}</td>
          <td data-l=${t("mbExceptions")} style="text-align:right">${u.exceptions}</td><td data-l=${t("mbFailed")} style="text-align:right;${u.failed > (u.failed_seen ?? 0) ? "color:var(--warn)" : ""}">${u.failed}</td>
          <td data-l=${t("mbTimeShort")} style="text-align:right">${u.answered ? `${fmtNum(u.time_avg_ms)} ms` : "–"}</td><td data-l=${t("mbLastAnswer")}>${u.last_answer ? fmtAgo(u.last_answer) : t("never")}</td></tr>`)}</tbody></table></div>
    </section>`;
  }

  /** In the head: the fallback of this gateway, or whose fallback it is. */
  _fallbackChip(c) {
    const e = c.enocean || {}, fb = e.fallback;
    if (e.serves) {
      const main = mainOf(c, this.state.connections);
      return html`<a class="chip info" href=${main ? `#/connection/${main.id}` : "#/connections"} style="text-decoration:none">${t("fbChipServes", { a: e.serves })}</a>`;
    }
    if (!fb || fb.active === "fallback") return ""; // on the fallback the state chip says it
    const [cls, text] = fb.ready ? ["ok", t("stFbStandby")] : ["bad", t("eoI_fbUnready", { b: fb.name || "?" })];
    return html`<span class="chip ${cls}"><span class="dot"></span>${text}</span>`;
  }

  render() {
    const s = this.state;
    const c = this.connection(this.connectionId);
    if (!c) return html`<p class="crumb"><a href="#/connections">${t("connectionsTitle")}</a></p><p>${t("error")}</p>`;
    const [stateKey, stateClass] = connectionState(c, s.ser2net_running);
    const recent = this.events.filter((e) => e.connection === c.id).slice(-6).reverse();
    const le = c.line_errors;
    // line errors counted since they were marked as seen, if they were
    const lineSeen = c.line_errors_seen || {};
    const lineSince = (f) => Math.max(0, ((le || {})[f] ?? 0) - (lineSeen[f] ?? 0));
    const lineTrouble = LINE_ERRORS.some(([, f]) => lineSince(f));
    const usb = c.usb;
    const modbus = c.kind === "modbus", m = c.modbus || {}, serial = c.kind === "serial";
    const enocean = c.kind === "enocean", eo = c.enocean || {};
    const onewire = c.kind === "onewire", tcp = c.kind === "tcp", tc = c.tcp || {};
    const clientsCard =           html`<section class="card clients" aria-labelledby="t-clients">
            <div class="row"><h2 id="t-clients">${t("clients")}</h2><span style="display:flex;gap:10px;align-items:center"><span class="hint" style="font-size: calc(13px * var(--fs, 1))">${t("clientsOf", { n: c.clients.length, m: clientLimit(c) })}</span>
              ${c.clients.length ? html`<button class="btn btn-g" style="min-height:32px" @click=${() => this._disconnect(c)}>${t("disconnectClients")}</button>` : ""}</span></div>
            ${c.clients.length && modbus ? html`<div class="scroll"><table class="cards wide"><thead><tr>
              <th>${t("clientTh")}</th><th>${t("sinceTh")}</th><th style="text-align:right">${t("mbRequests")}</th><th style="text-align:right" title=${t("mbTipPerMinute")}>${t("mbPerMinute")}</th><th title=${t("mbTipShare")}>${t("mbShare")}</th><th style="text-align:right" title=${t("mbTipAnswer")}>${t("mbAnswer")}</th><th title=${t("mbTipTimes")}>${t("mbTimes")}</th><th style="text-align:right" title=${t("mbTipWait")}>${t("mbWait")}</th><th style="text-align:right" title=${t("mbTipFailed")}>${t("mbFailed")}</th><th style="text-align:right" title=${t("mbTipBlocked")}>${t("mbBlocked")}</th></tr></thead>
              <tbody>${c.clients.map((cl) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${cl.address}${clientLabel(this, cl.address, c.id)}</td><td data-l=${t("sinceTh")}>${cl.since ? fmtTime(cl.since) : "–"}</td>
                <td data-l=${t("mbRequests")} style="text-align:right;white-space:nowrap">${cl.requests}${cl.cached ? html` <span class="hint">· ${t("mbCachedShort", { n: cl.cached })}</span>` : ""}</td>
                <td data-l=${t("mbPerMinute")} style="text-align:right">${cl.per_minute ?? "–"}</td>
                <td data-l=${t("mbShare")}>${this._share(c, cl)}</td>
                <td data-l=${t("mbAnswer")} style="text-align:right;white-space:nowrap">${cl.time_avg_ms ? `${fmtNum(cl.time_avg_ms)} ms` : "–"}</td><td data-l=${t("mbTimes")}>${this._times(cl)}</td><td data-l=${t("mbWait")} style="text-align:right;white-space:nowrap">${cl.requests > cl.cached ? `${fmtNum(cl.wait_avg_ms)} ms` : "–"}</td>
                <td data-l=${t("mbFailed")} style="text-align:right;${cl.failed > (cl.failed_seen ?? 0) ? "color:var(--warn)" : ""}">${cl.failed}</td><td data-l=${t("mbBlocked")} style="text-align:right">${cl.blocked}</td></tr>`)}</tbody></table></div>${this._sharing(c)}`
            : c.clients.length && tcp ? html`<div class="scroll"><table class="cards"><thead><tr>
              <th>${t("clientTh")}</th><th>${t("sinceTh")}</th><th style="text-align:right">${t("mbRequests")}</th><th style="text-align:right">${t("tcpErrors")}</th><th>${t("tcpLast")}</th><th style="text-align:right">${t("toClient")}</th><th style="text-align:right">${t("fromClient")}</th></tr></thead>
              <tbody>${c.clients.map((cl) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${cl.address}${clientLabel(this, cl.address, c.id)}</td><td data-l=${t("sinceTh")}>${cl.since ? fmtTime(cl.since) : "–"}</td>
                <td data-l=${t("mbRequests")} style="text-align:right">${cl.requests}</td><td data-l=${t("tcpErrors")} style="text-align:right">${cl.errors}</td><td data-l=${t("tcpLast")} class="mono" style="overflow-wrap:anywhere">${cl.last_path || "–"}</td>
                <td data-l=${t("toClient")} style="text-align:right">${fmtBytes(cl.bytes_to_client)}</td><td data-l=${t("fromClient")} style="text-align:right">${fmtBytes(cl.bytes_from_client)}</td></tr>`)}</tbody></table></div>`
            : c.clients.length && onewire ? owClients(c, (address) => clientLabel(this, address, c.id))
            : c.clients.length && enocean ? html`<div class="scroll"><table class="cards"><thead><tr>
              <th>${t("clientTh")}</th><th>${t("sinceTh")}</th><th>${t("eoReplay")}</th><th style="text-align:right">${t("toClient")}</th><th style="text-align:right">${t("fromClient")}</th></tr></thead>
              <tbody>${c.clients.map((cl) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${cl.address}${clientLabel(this, cl.address, c.id)}</td><td data-l=${t("sinceTh")}>${cl.since ? fmtTime(cl.since) : "–"}</td>
                <td data-l=${t("eoReplay")}>${cl.replay ? html`<span class="chip info">${t("eoReplayChip")}</span>` : "–"}</td>
                <td data-l=${t("toClient")} style="text-align:right">${fmtBytes(cl.bytes_to_client)}</td><td data-l=${t("fromClient")} style="text-align:right">${fmtBytes(cl.bytes_from_client)}</td></tr>`)}</tbody></table></div>`
            : c.clients.length ? html`<div class="scroll"><table class="cards"><thead><tr>
              <th>${t("clientTh")}</th><th>${t("sinceTh")}</th><th style="text-align:right">${t("toClient")}</th><th style="text-align:right">${t("fromClient")}</th><th style="text-align:right">${t("queued")}</th></tr></thead>
              <tbody>${c.clients.map((cl) => html`<tr>
                <td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${cl.address}${clientLabel(this, cl.address, c.id)} ${cl.stuck ? html`<span class="chip bad">${t("stuck", { a: "" })}</span>` : ""}</td>
                <td data-l=${t("sinceTh")}>${cl.since ? fmtTime(cl.since) : "–"}</td><td data-l=${t("toClient")} style="text-align:right">${fmtBytes(cl.bytes_to_client)}</td>
                <td data-l=${t("fromClient")} style="text-align:right">${fmtBytes(cl.bytes_from_client)}</td><td data-l=${t("queued")} style="text-align:right">${fmtBytes(cl.queued)}</td></tr>`)}</tbody></table></div>`
              : html`<p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("noClients")}</p>`}
          </section>`;
    const stateCard = tcp ? html`<section class="card" aria-labelledby="t-tcpstate">
            <div class="row"><h2 id="t-tcpstate">${t("tcpState")}</h2></div>
            <div class="counters">
              <div class="well"><span class="hint">${t("mbRequests")}</span><b>${tc.requests ?? 0}</b></div>
              <div class="well"><span class="hint">${t("tcpErrors")}</span><b style=${tc.errors > (tc.seen?.errors ?? 0) ? "color:var(--warn)" : ""}>${tc.errors ?? 0}</b></div>
              <div class="well"><span class="hint">${t("tcpRefused")}</span><b>${tc.refused ?? 0}</b></div></div>
            ${tc.last_error ? html`<p class="hint" style="margin:0;overflow-wrap:anywhere">${t("tcpLastError", { e: tc.last_error, t: fmtTime(tc.last_error_at) })}</p>` : ""}
          </section>` : modbus ? this._modbusCard(m, c) : enocean ? statusCard(c) : onewire ? oneWireCard(c) : html`<section class="card" aria-labelledby="t-line">
            <div class="row"><h2 id="t-line">${t("line")}</h2>
              ${le && !lineTrouble ? html`<span class="chip ok">${t("noLineErrors")}</span>` : ""}</div>
            ${le ? html`<div class="counters">
              ${LINE_ERRORS.map(([k, f]) => [k, lineSince(f)]).map(([k, v]) =>
                html`<div class="well"><span class="hint">${t(k)}</span><b style=${v ? "color:var(--warn)" : ""}>${v}</b></div>`)}</div>
              ${lineTrouble || lineSeen.at ? html`<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">
                ${lineTrouble ? seenButton(c.id, "counters") : ""}${lineSeen.at ? html`<span class="hint">${t("seenCountersSince", { t: fmtTime(lineSeen.at, true) })}</span>` : ""}</div>` : ""}`
              : ""}
            <p class="hint" style="margin:0">${le || !c.clients.length || c.line_errors !== null ? t("lineClosed") : t("lineUnsupported")}</p>
          </section>`;
    const rateCard = html`<section class="card rate" aria-labelledby="t-rate">
            <h2 id="t-rate">${t("dataFromDevice")}</h2>
            <div style="display:flex;flex-wrap:wrap;gap:8px 48px">
              <div><div class="big">${fmtRate(c.data_rate)}</div><span class="hint">${t("dataRate")}</span></div>
              <div><div class="big">${c.packet_rate.toLocaleString(lang)}<small>/min</small></div><span class="hint">${tn(`pkt_${c.kind}`, c.packet_rate)}</span></div></div>
            <dp-curve .samples=${this._samples} .text=${(x) => `${fmtRate(x.v)} · ${perMinute(c.kind, x.packets)}`} label=${t("dataFromDevice")}></dp-curve>
            <div class="row hint axis"><span>${spanAgo((this._samples.length - 1) * 2)}</span><span>${t("sparkPeak", { r: fmtRate(Math.max(...this._samples.map((x) => x.v), 0)) })} · ${perMinute(c.kind, Math.max(...this._samples.map((x) => x.packets), 0))}</span><span>${t("sparkNow")}</span></div>
            <div class="row hint"><span>${t("lastData")}: ${c.last_data ? fmtAgo(c.last_data) : t("never")}</span><span>${t("sinceStart", { b: `${fmtBytes(c.bytes_seen)} · ${c.packets_from_device.toLocaleString(lang)} ${tn(`pkt_${c.kind}`, c.packets_from_device)}` })}</span></div>
          </section>`;
    const recentCard = html`<section class="card" id="recent" aria-labelledby="t-recent">
            <div class="row"><h2 id="t-recent">${t("recent")}</h2><a href="#/events/${c.id}" style="font-size: calc(13px * var(--fs, 1))">${t("allEventsOf", { n: c.name })}</a></div>
            ${recent.length ? html`<ol class="recent">${recent.map((e) => html`<li><time>${fmtTime(e.ts)}</time><span class="dot" style="color:${e.level === "warning" ? "var(--warn)" : e.level === "error" ? "var(--bad)" : "var(--ok)"}"></span>
              <span class="txt">${eventText(e)}${e.count > 1 ? html` <span class="chip">${t("summed", { n: e.count, time: fmtTime(e.last_ts, true, true) })}</span>` : ""}</span></li>`)}</ol>`
              : html`<p class="hint">${t("noEntries")}</p>`}
          </section>`;
    // no data yet and no line counters: one slim card instead of two half-empty ones; the curve and the counters come with the data
    const quiet = !c.last_data && !le;
    const quietCard = html`<section class="card quiet" aria-label=${t("dataFromDevice")}>
            <div class="counters">
              <div class="well"><span class="hint">${t("dataFromDevice")}</span><b>${fmtRate(c.data_rate)}</b></div>
              <div class="well"><span class="hint">${t("tileLast")}</span><b>${t("never")}</b></div>
              <div class="well"><span class="hint">${t("line")}</span><span class="note-s">${!c.clients.length || c.line_errors !== null ? t("lineClosed") : t("lineUnsupported")}</span></div>
            </div></section>`;

    // every kind shows the data from its device; before the first data the state stands alone
    const beside = (card) => (c.last_data ? html`<div class="pair">${rateCard}${card}</div>` : card);
    const overview = () => {
      const figures = enocean ? html`
          ${c.fallback ? html`<div class="pair"><dp-eo-gateways .connection=${c} .connections=${s.connections}></dp-eo-gateways>${stateCard}</div>${c.last_data ? rateCard : ""}` : beside(stateCard)}
          ${meterCards(c)}`
        : tcp || modbus || onewire ? beside(stateCard)
        : quiet ? quietCard : html`<div class="pair">${rateCard}${stateCard}</div>`;
      return html`
        ${enocean ? issuesCard(issues(c, s.capture, mainOf(c, s.connections))) : ""}
        ${offered(c) ? certificatesCard(this, c, s) : ""}
        <div class="ov">
          <div>${figures}${clientsCard}</div>
          <div class="ov-side">${offered(c) ? "" : certificatesCard(this, c, s)}${this._addresses(c)}${modbus && !c.test ? this._haSnippet(c) : ""}</div>
          <div>${recentCard}</div>
        </div>`;
    };
    const toolsTab = () => html`
      ${c.test ? html`<div class="note warn">${t("tcTools")}</div>` : ""}
      ${modbus ? this._modbusTools(c) : enocean ? html`<dp-enocean-tools .connection=${c} .capture=${s.capture}></dp-enocean-tools>`
        : onewire || tcp || s.source === "custom" ? "" : this._tools(c)}
      ${this._restart(c)}
      ${this._maintenance(c)}`;

    // the same order for every kind; only the middle tab is the kind's own
    const excUnseen = Math.max(0, (m.exceptions ?? 0) - (m.seen?.exceptions ?? 0));
    const devices = (c.onewire?.devices || []).length, missing = (c.onewire?.missing || []).length;
    const badge = (n, warn, label = "") => (n ? html`<span class="count ${warn ? "warn" : ""}" title=${label || nothing}>${n.toLocaleString(lang)}</span>` : "");
    const tabs = [
      ["overview", t("tabOverview"), "", overview],
      ["live", html`<span class="long">${t("tabLive")}</span><span class="short">${t("tabLiveShort")}</span>`, c.trace !== "off" ? html`<span class="dot" style="color:var(--accent)" role="img" aria-label=${t("recordingShort")}></span>` : "",
        () => html`${this._recStrip(c)}<div class="lv">${this._live(c.kind)}<dp-record .state=${s} .connectionId=${c.id}></dp-record></div>`],
      modbus ? ["registers", t("tabRegisters"), badge(excUnseen, true, t("mbExceptions")),
        () => html`${this._exceptionLog(c)}${this._units(m)}${this._modbusRegisters(c)}${this._registerValues(c)}${this._writeLog(c)}`] : null,
      enocean ? ["senders", t("tabSenders"), "", () => html`<dp-eo-senders .connection=${c} .active=${this.tab === "senders"} .find=${this.tab === "senders" ? this.sub || "" : ""}></dp-eo-senders>`] : null,
      onewire ? ["devices", t("tabDevices"), badge(devices, missing > 0),
        () => html`<dp-ow-devices .connection=${c} .settings=${s.settings} .find=${this.tab === "devices" ? this.sub || "" : ""}></dp-ow-devices>${owWrites(c, s.settings, (address) => clientLabel(this, address, c.id))}`] : null,
      // without the own ser2net.yaml's serial connections and switched-off ones there may be nothing to do
      (serial ? s.source !== "custom" : modbus || enocean || c.enabled) ? ["tools", t("tools"), "", toolsTab] : null,
      ["settings", t("settingsTitle"), "", () => html`<dp-edit .state=${s} .connectionId=${c.id} .sub=${this.tab === "settings" ? this.sub || "" : ""}></dp-edit>`],
    ].filter(Boolean);
    const keys = tabs.map(([key]) => key);
    const active = keys.includes(this.tab) ? this.tab : "overview";
    this._visited.add(active);
    return html`
      <p class="crumb"><a href="#/connections">${t("connectionsTitle")}</a> › ${c.name}</p>
      <div class="head" style="margin-top:12px">
        <div class="row" style="justify-content:flex-start"><h1>${c.name}</h1>
          <span class="chip ${stateClass}"><span class="dot"></span>${t(stateKey)}</span>
          ${c.test ? html`<span class="chip info">${t("tcChip")}</span>` : ""}
          ${c.kept_open ? html`<span class="chip info">${t("keptOpen")}</span>` : ""}
          <span class="hint" style="font-size: calc(13px * var(--fs, 1))">${tn("clientsLine", clientLimit(c), { n: c.clients.length, m: clientLimit(c) })}</span>
          ${c.trace !== "off" ? html`<a class="chip info" href="#/connection/${c.id}/live" style="text-decoration:none" title=${t("recording", { m: modeLabel(c, c.trace) })}><span class="dot"></span>${t("recordingShort")}</a>` : ""}
          ${enocean ? html`<span class="chip">${c.esp_protocol.toUpperCase()}</span>${eo.base_id ? html`<span class="chip info mono">Base-ID ${eo.base_id}</span>` : ""}${this._fallbackChip(c)}` : ""}</div>
        <div class="row">
          ${toggle(c.enabled, t("switchLabel", { name: c.name }), (v) => this._enable(c, v), s.source === "custom" && c.kind === "serial")}
        </div>
      </div>
      ${this._headAddress(c)}
      <div class="stack headnotes">${changeNote(this, s, c.id)}${movedNote(c, (d) => this._useMoved(c, d))}${this._exclusiveNote(c)}${c.test ? this._testNote(c) : ""}</div>
      <div class="tabs" role="tablist" aria-label=${c.name} @keydown=${(e) => this._tabKeys(e, keys)}>
        ${tabs.map(([key, label, mark]) => html`<button type="button" role="tab" id="tab-${key}" data-tab=${key} aria-controls="panel-${key}" aria-selected=${key === active ? "true" : "false"}
          tabindex=${key === active ? "0" : "-1"} @click=${() => this._go(key)}>${label}${mark}</button>`)}
      </div>
      ${repeat(tabs, ([key]) => key, ([key, , , content]) => html`<div class="panel stack" role="tabpanel" id="panel-${key}" aria-labelledby="tab-${key}" ?hidden=${key !== active}>${this._visited.has(key) ? content() : ""}</div>`)}`;
  }
}
