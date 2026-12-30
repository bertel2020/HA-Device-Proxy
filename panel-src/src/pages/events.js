import { css, html } from "lit";
import { api } from "../api.js";
import { Page } from "../app.js";
import { eventText, lang, t, tn } from "../i18n.js";
import { fmtTime, icon } from "../ui.js";

const LEVELS = ["info", "warning", "error"];
const LOADED = 2000; // entries asked from the history
const SHOWN = 500;   // lines drawn
const STATS_REFRESH = 60000; // ms

export class EventsPage extends Page {
  static properties = {
    state: { attribute: false }, events: { attribute: false }, preset: {}, search: {}, conn: { state: true }, range: { state: true },
    query: { state: true }, levels: { state: true }, paused: { state: true }, stats: { state: true }, history: { state: true }, allStats: { state: true },
  };

  static styles = [...Page.styles, css`
    .stab { margin-bottom: 20px; gap: 12px; }
    .stab h2 { font-size: calc(14px * var(--fs, 1)); font-weight: 500; margin: 0; }
    .short { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
    .short li { position: relative; display: flex; flex-direction: column; min-width: min(220px, 100%); padding: 10px 12px; border-radius: 12px; border: 1px solid var(--line);
      background: linear-gradient(light-dark(var(--surface), color-mix(in srgb, var(--head), #fff 5%)), var(--head)); box-shadow: var(--lift-1); overflow-wrap: anywhere;
      transition: transform .15s, box-shadow .15s; }
    .short li:hover { transform: translateY(-1px); box-shadow: var(--lift-2); }
    .short a::after { content: ""; position: absolute; inset: 0; border-radius: inherit; }
    @media (prefers-reduced-motion: reduce) { .short li { transition: none; } .short li:hover { transform: none; } }
    .filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; margin-bottom: 20px; }
    /* one field like the others: as high, with a label; a dot says the level, the tint that it shows */
    .lvfld .seg { min-height: 42px; flex-wrap: nowrap; }
    .lvfld .seg button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; white-space: nowrap; color: var(--muted); }
    .lvfld .seg button[aria-pressed="true"] { background: var(--accent-soft); color: var(--text); font-weight: 700; }
    .lvfld .seg button .dot { color: var(--accent); }
    .lvfld .seg button.warning .dot { color: var(--warn); }
    .lvfld .seg button.error .dot { color: var(--bad); }
    .lvfld .seg button[aria-pressed="false"] .dot { opacity: .35; }
    .lvfld .seg button[aria-pressed="true"]:focus-visible { outline-color: var(--accent); }
    .log { max-height: max(320px, calc(100vh - 330px)); overflow: auto; }
    .dayrow { padding: 9px 16px; font-size: max(10.5px, calc(12px * var(--fs, 1))); font-weight: 500; color: var(--muted); background: var(--head); border-block: 1px solid var(--line); position: sticky; top: 0; }
    .name { font-weight: 500; color: inherit; text-decoration: none; }
    a.name:hover { text-decoration: underline; }
    .line { display: grid; grid-template-columns: 130px 78px minmax(0, 1fr); gap: 12px; align-items: baseline; padding: 8px 16px; border-bottom: 1px solid var(--line-2); }
    @media (max-width: 600px) { .line { grid-template-columns: auto auto; } .line > :last-child { grid-column: 1 / -1; } .line > .chip { justify-self: start; } }
    .statcards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 16px; }
    .statcards .card { border: 1px solid var(--line-2); box-shadow: none; }
    .fig { font-size: calc(var(--num-l) * var(--fs, 1)); font-weight: 300; letter-spacing: -.02em; line-height: 1.25; font-variant-numeric: tabular-nums; }
    /* label above, figure below: the figures stand on one line however the labels wrap */
    .figs { display: flex; gap: 20px; }
    .figs > div { display: flex; flex-direction: column; justify-content: space-between; min-width: 0; }
    .figs > div:last-child { flex: none; }
    .fig { white-space: nowrap; }
    .bars { display: flex; align-items: flex-end; gap: 2px; height: 36px; }
    .bars span { flex: 1; min-width: 2px; border-radius: 2px; background: var(--line); }
    @media (max-width: 600px) { .lvfld { width: 100%; } .lvfld .seg { align-self: stretch; } .lvfld .seg button, .filters .inp, .card .btn { min-height: 44px; } }
  `];

  constructor() {
    super();
    this.conn = "";
    this.range = 0; // days shown, 0: all that is kept
    this.query = "";
    this.contains = ""; // without it the DOM's Node.contains went to the server as the search
    this.levels = new Set(LEVELS);
    this.paused = null;
    this.history = null;
    this.allStats = false;
  }

  willUpdate(changed) {
    let load = !this.hasUpdated;
    // #/events//<search>, from the card Clients: everything of one computer
    if (changed.has("search") && (this.search || this.contains)) {
      this.query = this.contains = this.search || "";
      if (this.search) { this.range = 0; this.conn = ""; this.paused = null; }
      load = true;
    }
    // #/events/<connection>
    if (changed.has("preset") && (this.preset || "") !== this.conn && (this.preset || changed.get("preset"))) { this.conn = this.preset || ""; load = true; }
    if (load) { this.paused = null; this._loadHistory(); }  // a pause holds the lines of the old filter
    else if (changed.has("state") && !this.paused && Date.now() - this._statsAt > STATS_REFRESH) this._loadStats();
  }

  /** The stored entries for the connection and search chosen; what happens later comes with the
   *  app's own events. */
  async _loadHistory() {
    const since = Date.now() / 1000 - this.state.settings.history_days * 86400;
    const seq = (this._seq = (this._seq || 0) + 1);
    this.history = null;
    this._loadStats();
    try {
      const history = await api(`api/history?since=${since}&limit=${LOADED}${this.conn ? `&connection=${this.conn}` : ""}${this.contains ? `&contains=${encodeURIComponent(this.contains)}` : ""}`);
      if (seq !== this._seq) return; // an answer for an older filter: a newer one is on its way
      this.history = history;
    } catch (err) {
      if (seq !== this._seq) return;
      this.history = [];
      this.toast(`${t("error")}: ${err.message}`);
    }
  }

  async _loadStats() {
    this._statsAt = Date.now();
    try { this.stats = await api(`api/stats?days=${Math.min(this.state.settings.history_days, 30)}`); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** Stored and live entries as one list, each once: a repeat that was counted on keeps its row
   *  with the highest count. */
  _merged() {
    const rows = new Map();
    const add = (e) => {
      const key = e.id ?? `s${e.seq}`, old = rows.get(key);
      rows.set(key, old ? { ...old, count: Math.max(old.count, e.count), last_ts: Math.max(old.last_ts, e.last_ts) } : e);
    };
    for (const e of this.history || []) add(e);
    for (const e of this.events) if (!this.contains || JSON.stringify(e.params).includes(this.contains)) add(e);
    return [...rows.values()];
  }

  _dayLabel(ts) {
    const key = new Date(ts * 1000).toDateString();
    const today = new Date().toDateString(), yesterday = new Date(Date.now() - 86400000).toDateString();
    if (key === today) return t("today");
    if (key === yesterday) return t("yesterday");
    return new Date(key).toLocaleDateString(lang, { weekday: "short", day: "2-digit", month: "2-digit" });
  }

  _who(e) {
    const known = e.connection && this.state.connections.find((c) => c.id === e.connection);
    return known ? html`<a class="name" href="#/connection/${e.connection}">[${e.name}]</a>${known.test ? html` <span class="chip info">${t("tcChip")}</span>` : ""}` : html`<b class="name">[${e.name}]</b>`;
  }

  /** The entries of the period, connection and search; the level is left to the caller. */
  _filtered(list) {
    const q = this.query.trim().toLowerCase();
    const days = Math.min(this.range || Infinity, this.state.settings.history_days);
    const since = this.range === 1 ? new Date().setHours(0, 0, 0, 0) / 1000 : Date.now() / 1000 - days * 86400;
    return list.filter((e) => Math.max(e.ts, e.last_ts) >= since && (!this.conn || e.connection === this.conn)
      && (!q || `${e.name} ${eventText(e)}`.toLowerCase().includes(q)));
  }

  _list(lines, total) {
    const color = { info: "info", warning: "warn", error: "bad" };
    return html`<div class="log" role="log">${lines.map((e, i) => html`${i === 0 || this._dayLabel(lines[i - 1].ts) !== this._dayLabel(e.ts) ? html`<div class="dayrow">${this._dayLabel(e.ts)}</div>` : ""}<div class="line">
        <span class="mono hint">${fmtTime(e.ts, false, true)}</span><span class="chip ${color[e.level]}" style="justify-content:center">${t(`lv_${e.level}`)}</span>
        <span style="overflow-wrap:anywhere">${this._who(e)} ${eventText(e)}${e.count > 1 ? html` <span class="chip">${t("summed", { n: e.count, time: fmtTime(e.last_ts, true, true) })}</span>` : ""}</span></div>`)}
        ${lines.length ? "" : html`<p class="hint" style="padding:32px 16px;text-align:center;font-size: calc(14px * var(--fs, 1))">${t(this.history ? "noEntries" : "loading")}</p>`}
        ${total > lines.length ? html`<p class="hint" style="padding:12px 16px;font-size: calc(13px * var(--fs, 1))">${tn("moreEntries", total - lines.length, { n: total - lines.length })}</p>` : ""}</div>`;
  }

  _figures(st, days) {
    return html`<div class="figs">
      <div><div class="label">${tn("drops", days, { d: days })}</div><div class="fig">${st.drops}</div></div>
      <div><div class="label">${t("availability")}</div><div class="fig">${this._percent(st)} %</div></div></div>`;
  }

  _percent(st) { return (st.availability * 100).toLocaleString(lang, { maximumFractionDigits: 2 }); }

  /** Who dropped out, in one line each; every connection with its days on demand. */
  _stability() {
    if (!this.stats) return "";
    const days = this.stats.days;
    const rows = this.state.connections.filter((c) => !c.test && (!this.conn || c.id === this.conn))
      .map((c) => [c, this.stats.connections[c.id] || { drops: 0, availability: 1, per_day: Array(days).fill(0) }]);
    if (!rows.length) return "";
    const dropped = rows.filter(([, st]) => st.drops).sort((a, b) => b[1].drops - a[1].drops);
    const all = this.allStats;
    return html`<section class="card stab" aria-labelledby="t-stab">
      <div class="row" style="flex-wrap:wrap;gap:8px 16px"><h2 id="t-stab">${tn("stabTitle", days, { d: days })}</h2>
        <span class="chip ${dropped.length ? "warn" : "ok"}">${t("stabCount", { n: rows.length - dropped.length, m: rows.length })}</span>
        <button class="btn btn-g" style="margin-left:auto" aria-expanded=${all ? "true" : "false"} @click=${() => { this.allStats = !all; }}>${all ? t("stabLess") : tn("stabAll", rows.length, { n: rows.length })}</button></div>
      ${all ? html`<div class="statcards">${rows.map(([c, st]) => {
        const max = Math.max(...st.per_day, 1);
        return html`<section class="card" aria-label=${c.name} style="gap:10px">
          <div class="row" style="flex-wrap:nowrap"><b style="font-weight:500;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title=${c.name}>${c.name}</b><span class="chip ${st.drops ? "warn" : "ok"}" style="flex:none">${st.drops ? t("unstable", { n: st.drops }) : t("stable")}</span></div>
          ${this._figures(st, days)}
          <div class="bars" role="img" aria-label="${tn("drops", days, { d: days })}: ${st.drops}">${st.per_day.map((v, i) => html`<span title="${this._dayLabel(Date.now() / 1000 - (days - 1 - i) * 86400)}: ${v ? t("unstable", { n: v }) : t("stable")}" style="height:${v ? 20 + (v / max) * 80 : 8}%;${v ? "background:var(--warn)" : ""}"></span>`)}</div>
          <div class="row hint" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))"><span>${tn("daysAgo", days, { d: days })}</span><span>${t("today")}</span></div>
        </section>`;
      })}</div>` : dropped.length ? html`<ul class="short">${dropped.map(([c, st]) => html`<li><a class="name" href="#/connection/${c.id}">${c.name}</a>
        <span class="hint">${t("stabLine", { n: st.drops, p: this._percent(st) })}</span></li>`)}</ul>` : ""}
    </section>`;
  }

  /** From the card Clients the history holds that client's entries only; typing leaves that. */
  _search(value) {
    this.query = value;
    if (this.contains && value !== this.contains) { this.contains = ""; this.paused = null; this._loadHistory(); }
  }

  render() {
    const keep = this.state.settings.history_days;
    const base = this._filtered(this.paused || this._merged());
    const counts = Object.fromEntries(LEVELS.map((lv) => [lv, base.filter((e) => e.level === lv).length]));
    const all = base.filter((e) => this.levels.has(e.level)).sort((a, b) => b.ts - a.ts);
    const periods = [[1, t("today")], ...(keep > 7 ? [[7, tn("lastDays", 7, { d: 7 })]] : []), [0, tn("lastDays", keep, { d: keep })]];
    return html`
      <div class="head"><div><h1>${t("eventsTitle")}</h1><p class="sub">${t("eventsSub")}</p></div>
        <button class="btn btn-s" @click=${() => { this.paused = this.paused ? null : this._merged(); }}>${this.paused ? t("resume") : t("pause")}</button></div>
      ${this._stability()}
      <div class="filters">
        <label class="fld"><span class="lbl">${t("navConnections")}</span>
          <select class="inp" @change=${(e) => { this.conn = e.target.value; this.paused = null; this._loadHistory(); }}>
            <option value="" .selected=${!this.conn}>${t("allConnections")}</option>
            ${this.state.connections.map((c) => html`<option value=${c.id} .selected=${this.conn === c.id}>${c.name}</option>`)}</select></label>
        <label class="fld"><span class="lbl">${t("period")}</span>
          <select class="inp" @change=${(e) => { this.range = Number(e.target.value); }}>
            ${periods.map(([days, label]) => html`<option value=${days} .selected=${this.range === days}>${label}</option>`)}</select></label>
        <label class="fld" style="flex:1 1 220px"><span class="lbl">${t("search")}</span>
          <input class="inp" type="search" .value=${this.query} placeholder=${t("searchPh")} @input=${(e) => this._search(e.target.value)}></label>
        <div class="fld lvfld"><span class="lbl">${t("levelGroup")}</span><div class="seg" role="group" aria-label=${t("levelGroup")}>${LEVELS.map((lv) => html`<button type="button" class=${lv} aria-pressed=${this.levels.has(lv) ? "true" : "false"}
          @click=${() => { const s = new Set(this.levels); s.has(lv) ? s.delete(lv) : s.add(lv); this.levels = s; }}><i class="dot"></i>${t(`lv_${lv}`)}${counts[lv] ? html` <span>${counts[lv]}</span>` : ""}</button>`)}</div></div>
      </div>
      <section class="card" style="padding:0;gap:0;overflow:hidden" aria-label=${t("eventsTitle")}>
        <div class="row" style="padding:12px 16px;border-bottom:1px solid var(--line)">
          <span class="hint" style="font-size: calc(13px * var(--fs, 1));display:flex;align-items:center;gap:8px"><span class="dot" style="color:${this.paused ? "var(--muted)" : "var(--ok)"}"></span>
            ${this.paused ? t("paused") : t("liveState")} · ${tn("entries", all.length, { n: all.length })}</span>
          <span class="hint" style="font-size: calc(13px * var(--fs, 1))">${tn("retention", keep, { d: keep })}</span></div>
        ${this._list(all.slice(0, SHOWN), all.length)}
      </section>`;
  }
}
