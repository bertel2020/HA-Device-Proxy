// One recorded file as a timeline: frames, clients, events and triggers, with search and filters.
import { css, html } from "lit";
import { api, url } from "../api.js";
import { Page } from "../app.js";
import { clientName, eventText, t } from "../i18n.js";
import { dirLabel, icon } from "../ui.js";
import { takeReplayWish } from "./trace-add.js";
import { freePort } from "./test-connection.js";

const EMPTY = { q: "", kind: "", client: "", unit: "", faults: false };

export class TraceFilePage extends Page {
  static properties = { state: { attribute: false }, connectionId: {}, file: {}, data: { state: true }, filter: { state: true }, failed: { state: true }, port: { state: true }, faults: { state: true }, other: { state: true }, diff: { state: true }, tool: { state: true }, creating: { state: true } };

  static styles = [...Page.styles, css`
    :host { display: flex; flex-direction: column; gap: 16px; }
    .crumb, .head { margin-block: 0; }
    @media (max-width: 600px) { .head .sub { display: block; font-size: calc(13px * var(--fs, 1)); } }  /* the file's name */
    .filters { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: end; }
    .filters .fld { flex: 1 1 150px; }
    .filters .fld.search { flex: 2 1 240px; }
    .filters .check { display: flex; align-items: center; gap: 8px; min-height: 44px; cursor: pointer; }
    .pager { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; padding: 10px 16px; border-bottom: 1px solid var(--line); }
    .view { max-height: 65vh; overflow: auto; padding: 8px 4px; }
    .view table { width: auto; font-family: "Roboto Mono", ui-monospace, Menlo, monospace; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--code-text); }
    .view td { border: none; padding: 2px 8px; vertical-align: top; }
    .view td.fit { width: 1%; white-space: nowrap; }
    .view td.hex { white-space: normal; overflow-wrap: anywhere; min-width: 24ch; }
    .view td.said { white-space: normal; overflow-wrap: anywhere; min-width: 32ch; }
    .dir { display: inline-block; min-width: 78px; text-align: center; border-radius: 6px; padding: 0 6px; }
    .rx { background: #1f3a52; color: #9ccbf0; } .tx { background: #4a3a1c; color: #f4c77d; } .mark { background: #2a3038; color: #c5ccd5; }
    .trigger { background: #5a2326; color: #ffb4b4; }
    tr.at td { border-top: 1px solid #8a3a3f; }
    @media (max-width: 600px) {
      .view table, .view tbody { display: block; }
      .view tr { display: grid; grid-template-columns: auto auto minmax(0, 1fr); gap: 2px 8px; padding: 5px 8px; border-bottom: 1px solid rgba(255,255,255,.07); }
      .view td { padding: 0; width: auto; }
      .view td.hex, .view td.said { grid-column: 1 / -1; min-width: 0; }
      .view .dir { min-width: 0; }
    }
  `];

  constructor() {
    super();
    this.filter = { ...EMPTY };
    this.data = null;
    this.failed = "";
    this.faults = true;
    this.other = "";
    this.diff = null;
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this._typing);
  }

  willUpdate(changed) {
    if (changed.has("file")) { this.filter = { ...EMPTY }; this.data = null; this.other = ""; this.diff = null; this.creating = false; this.tool = takeReplayWish(this.file) ? "replay" : ""; this.port = undefined; this._load(); }
    if (this.port === undefined && this.state) this.port = freePort(this.state.connections);
  }

  /** start: the first entry of the page among the matching ones; without it the server picks. */
  async _load(start, top = false) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(this.filter)) if (value) query.set(key, value === true ? "1" : value);
    if (start !== undefined) query.set("start", String(Math.max(0, start)));
    const asked = this._asked = (this._asked || 0) + 1;
    try {
      const data = await api(`api/trace/${encodeURIComponent(this.file)}/view?${query}`);
      if (asked !== this._asked) return;  // an older answer: the filter has changed since
      this.data = data; this.failed = "";
      await this.updateComplete;
      this._scroll(start === undefined, top);
    } catch (err) { if (asked === this._asked) this.failed = err.message; }
  }

  /** A new result: to the trigger if it has one, else to the end (the newest). */
  _scroll(jump, top) {
    const view = this.renderRoot.querySelector(".view");
    if (!view) return;
    const at = jump && view.querySelector("tr.at");
    view.scrollTop = at ? at.offsetTop - view.clientHeight / 3 : top ? 0 : view.scrollHeight;
  }

  _set(patch, wait = false) {
    this.filter = { ...this.filter, ...patch };
    clearTimeout(this._typing);
    if (wait) this._typing = setTimeout(() => this._load(), 300);
    else this._load();
  }

  async _replay(start) {
    try {
      if (start) await api(`api/trace/${encodeURIComponent(this.file)}/replay`, { method: "POST", body: { port: this.port, faults: this.faults } });
      else await api("api/replay", { method: "DELETE" });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _replayCard() {
    const r = this.state.replay;
    return html`<section class="card" aria-labelledby="t-replay">
      <div><h2 id="t-replay">${t("rpTitle")}</h2><p class="hint" style="margin:4px 0 0">${t("rpHint")}</p></div>
      ${r ? html`<div class="row"><div><strong style="overflow-wrap:anywhere">${t("rpRuns", { file: r.file, port: r.port })}</strong>
          <p class="hint" style="margin:4px 0 0">${t("rpStats", { known: r.known, n: r.requests, u: r.unknown, c: r.clients })}</p></div>
        <button class="btn btn-s" @click=${() => this._replay(false)}>${t("rpStop")}</button></div>` : ""}
      ${r?.file === this.file ? "" : html`<div><b style="font-weight:500">${t("tcQuick")}</b><p class="hint" style="margin:4px 0 0">${t("tcQuickHint")}</p></div>
      <div class="filters">
        <label class="fld"><span class="lbl">${t("rpPort")}</span><input class="inp" type="number" min="1" max="65535" .value=${String(this.port)} @input=${(e) => { this.port = Number(e.target.value); }}></label>
        <label class="check"><input type="checkbox" .checked=${this.faults} @change=${(e) => { this.faults = e.target.checked; }}> ${t("rpFaults")}</label>
        <button class="btn btn-s" @click=${() => this._replay(true)}>${t("rpStart")}</button></div>`}
      <div style="border-top:1px solid var(--line-2);padding-top:14px" class="row"><div style="flex:1 1 260px"><b style="font-weight:500">${t("tcCreate")}</b><p class="hint" style="margin:4px 0 0">${t("tcCreateHint")}</p></div>
        <button class="btn btn-s" @click=${() => { this.creating = true; }}>${t("tcCreate")}</button></div>
    </section>`;
  }

  async _compare(other) {
    this.other = other;
    this.diff = null;
    if (!other) return;
    try {
      const diff = await api(`api/trace/${encodeURIComponent(this.file)}/compare?with=${encodeURIComponent(other)}`);
      if (this.other === other) this.diff = diff;
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _compareCard() {
    // the files of this connection first, the newest first
    const files = this.state.trace_files.filter((f) => f.name.includes(".log") && f.name !== this.file && [undefined, "modbus"].includes(this.connection(f.connection)?.kind))
      .sort((a, b) => (b.connection === this.connectionId) - (a.connection === this.connectionId) || b.modified - a.modified);
    const d = this.diff;
    const numbers = (key, s) => t(key, { asked: s.asked, silent: s.silent, exc: Object.values(s.exceptions).reduce((a, b) => a + b, 0), ms: s.ms ?? "–" });
    return html`<section class="card" aria-labelledby="t-compare">
      <div><h2 id="t-compare">${t("cmTitle")}</h2><p class="hint" style="margin:4px 0 0">${t("cmHint")}</p></div>
      <label class="fld"><span class="lbl">${t("cmWith")}</span>
        <select class="inp" @change=${(e) => this._compare(e.target.value)}><option value="" .selected=${!this.other}>${t("cmChoose")}</option>
          ${files.map((f) => html`<option value=${f.name} .selected=${this.other === f.name}>${f.name}</option>`)}</select></label>
      ${!d ? "" : html`<p class="hint" style="margin:0">${t("cmBefore")}: ${numbers("cmTotal", d.before)}<br>${t("cmNow")}: ${numbers("cmTotal", d.now)}</p>
        ${d.rows.length ? html`<div class="scroll"><table class="cards wide" style="min-width:640px"><thead><tr><th>${t("cmReq")}</th><th>${t("cmDiff")}</th><th>${t("cmBefore")}</th><th>${t("cmNow")}</th></tr></thead>
          <tbody>${d.rows.map((r) => html`<tr><td class="mono" style="overflow-wrap:anywhere">${r.request}</td>
            <td data-l=${t("cmDiff")}><span class="chips">${r.what.map((w) => html`<span class="chip ${w === "silent" || w === "exception" ? "bad" : w === "values" ? "info" : "warn"}">${t(`cm_${w}`)}</span>`)}</span>
              ${r.values.length ? html`<div class="hint mono">${r.values.map(([a, x, y]) => html`<div>@${a}: ${x} → ${y}</div>`)}${r.more ? html`<div>+${r.more}</div>` : ""}</div>` : ""}</td>
            <td data-l=${t("cmBefore")}>${r.before ? numbers("cmSide", r.before) : "–"}</td>
            <td data-l=${t("cmNow")}>${r.now ? numbers("cmSide", r.now) : "–"}</td></tr>`)}</tbody></table></div>
          <p class="hint" style="margin:0">${t("cmSame", { n: d.same })}${d.cut ? html` · ${t("cmMore", { n: d.cut })}` : ""}</p>`
          : html`<p style="margin:0">${t("cmNone", { n: d.same })}</p>`}`}
    </section>`;
  }

  _row(e, kind) {
    const time = html`<td class="fit" style="color:#8f9ba8" title=${e.stamp}>${e.stamp.slice(11)}</td>`;
    if (e.kind === "rx" || e.kind === "tx") {
      return html`<tr>${time}<td class="fit"><span class="dir ${e.kind}">${dirLabel(e.kind, kind)}</span></td>
        <td class="said" style="color:#9fb3c8">${e.info || ""}</td><td class="hex">${e.hex || html`<div style="white-space:pre-wrap">${e.text}</div>`}</td></tr>`;
    }
    if (e.kind === "trigger") {
      return html`<tr class="at">${time}<td class="fit"><span class="dir trigger">${t("tfTrigger")}</span></td><td class="said" colspan="2">${t(`incT_${e.text}`)}</td></tr>`;
    }
    const said = e.event ? eventText(e.event) : e.text;
    const label = e.kind === "open" ? t("tfOpen") : e.kind === "close" ? t("tfClose") : t("tfEvent");
    return html`<tr>${time}<td class="fit"><span class="dir mark">${label}</span></td><td class="said" colspan="2">${said}</td></tr>`;
  }

  render() {
    const d = this.data, f = this.filter;
    const connection = this.connection(this.connectionId);
    const kind = connection?.kind;
    const modbus = kind === "modbus" || (!connection && d?.modbus);
    // a playback of this file that runs keeps its card open
    const playing = this.state.replay?.file === this.file;
    const tool = (key, label) => html`<button class="btn btn-s" aria-expanded=${this.tool === key || (key === "replay" && playing) ? "true" : "false"}
      @click=${() => { this.tool = this.tool === key ? "" : key; }}>${label}</button>`;
    const select = (key, label, options) => html`<label class="fld"><span class="lbl">${label}</span>
      <select class="inp" @change=${(e) => this._set({ [key]: e.target.value })}>${options.map(([v, l]) => html`<option value=${v} .selected=${f[key] === v}>${l}</option>`)}</select></label>`;
    return html`
      <p class="crumb"><a href="#/trace">${t("traceTitle")}</a> ›
        ${connection ? html`<a href="#/connection/${connection.id}/live">${connection.name}</a>` : html`${t(this.state.trace_files.find((f) => f.name === this.file)?.uploaded ? "taUploaded" : "noConnection")}`}</p>
      <div class="head" style="margin-top:12px"><div style="min-width:0"><h1>${connection ? t("tfTitleOf", { n: connection.name }) : t("tfTitle")}</h1><p class="sub mono" style="overflow-wrap:anywhere">${this.file}</p></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          ${modbus ? html`${tool("replay", `${t("rpTitle")} …`)}${tool("compare", `${t("cmTitle")} …`)}` : ""}
          ${kind === "modbus" || kind === "tcp" ? html`<a class="btn btn-g" href=${url(`api/trace/${encodeURIComponent(this.file)}/pcap`)} download title=${t("tfPcapHint")}>${t("tfPcap")}</a>` : ""}
          <button class="btn btn-g" @click=${() => this._load(this.data?.start)}>${t("tfReload")}</button>
          <a class="btn btn-s" href=${url(`api/trace/${encodeURIComponent(this.file)}`)} download>${icon("download", 16)} ${t("download")}</a></div></div>
      ${modbus ? [this.tool === "replay" || playing ? this._replayCard() : "", this.tool === "compare" ? this._compareCard() : ""] : ""}
      ${this.creating ? html`<dp-test-create .state=${this.state} .file=${this.file} @dp-test-close=${() => { this.creating = false; }}></dp-test-create>` : ""}
      <section class="card"><div class="filters">
        <label class="fld search"><span class="lbl">${t("tfSearch")}</span>
          <input class="inp" type="search" maxlength="100" placeholder=${t("tfSearchHint")} .value=${f.q} @input=${(e) => this._set({ q: e.target.value }, true)}></label>
        ${select("kind", t("tfShow"), [["", t("tfAll")], ["rx", dirLabel("rx", kind)], ["tx", dirLabel("tx", kind)], ["marks", t("tfMarks")]])}
        ${d?.clients.length || f.client ? select("client", t("clientTh"), [["", t("tfAll")], ...(d?.clients || []).map((c) => [c, `${c} ${clientName(`${c}:0`, this.connectionId) ? `(${clientName(`${c}:0`, this.connectionId)})` : ""}`.trim()])]) : ""}
        ${d?.units.length || f.unit ? select("unit", t("tfUnit"), [["", t("tfAll")], ...(d?.units || []).map((u) => [String(u), String(u)])]) : ""}
        <label class="check"><input type="checkbox" .checked=${f.faults} @change=${(e) => this._set({ faults: e.target.checked })}> ${t("tfFaults")}</label>
      </div>
      ${f.client && connection?.kind === "serial" ? html`<p class="hint" style="margin:0">${t("tfSerialClient")}</p>` : ""}</section>
      <section class="card" style="padding:0;gap:0;overflow:hidden">
        ${this.failed ? html`<p class="hint" style="padding:24px 16px">${t("error")}: ${this.failed}</p>`
          : !d ? html`<p class="hint" style="padding:24px 16px">…</p>`
          : html`<div class="pager"><span class="hint" aria-live="polite">${t("tfCount", { a: d.matched ? d.start + 1 : 0, b: d.start + d.entries.length, n: d.matched, m: d.total })}${d.cut ? html` · ${t("tfCut")}` : ""}</span>
              <span style="display:flex;gap:4px"><button class="btn btn-g" ?disabled=${!d.start} @click=${() => this._load(d.start - d.page)}>${t("tfOlder")}</button>
                <button class="btn btn-g" ?disabled=${d.start + d.entries.length >= d.matched} @click=${() => this._load(d.start + d.page, true)}>${t("tfNewer")}</button></span></div>
            ${d.entries.length ? html`<div class="code view" style="border-radius:0"><table><tbody>${d.entries.map((e) => this._row(e, kind))}</tbody></table></div>`
              : html`<p class="hint" style="padding:32px 20px;text-align:center">${t("tfNothing")}</p>`}`}
      </section>`;
  }
}
