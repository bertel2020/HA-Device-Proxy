import { css, html } from "lit";
import { api, saveConnection, toConnection, url } from "../api.js";
import { Page } from "../app.js";
import { lang, t, tn } from "../i18n.js";
import { confirmDialog, dirLabel, fmtBytes, fmtTime, icon, hexLines, navigate, toggle } from "../ui.js";

const MODES = ["off", "rx", "tx", "both"];
const KEEP = 400;
// what can start an incident, per kind of connection (model.py INCIDENT_TRIGGERS)
const TRIGGERS = {
  serial: ["device_missing", "line_errors", "no_data", "client_stuck", "ser2net_restart", "client_disconnected"],
  modbus: ["device_missing", "modbus_down", "modbus_timeout", "modbus_error", "proxy_restarted", "write_blocked", "write_blocked_register", "client_disconnected"],
  enocean: ["device_missing", "enocean_down", "client_dropped", "proxy_restarted", "client_disconnected"],
  onewire: ["device_missing", "onewire_down", "onewire_value_85", "onewire_value_spike", "proxy_restarted", "client_disconnected"],
  tcp: ["tcp_down", "tcp_timeout", "tcp_error", "http_error", "proxy_restarted", "client_disconnected"],
};
// as INCIDENT_DEFAULT in model.py: what is chosen while the setting is empty
const DEFAULT_TRIGGERS = ["device_missing", "modbus_down", "enocean_down", "onewire_down", "line_errors", "client_stuck",
  "client_dropped", "ser2net_restart", "proxy_restarted", "modbus_timeout", "modbus_error", "no_data",
  "tcp_down", "tcp_timeout", "tcp_error", "http_error"];
const isIncident = (name) => /-incident-\d{8}-\d{6}(-\d+)?\.log$/.test(name);
const PATH = "/addon_configs/…_device_proxy/trace/"; // the slug's first part is not known here: shown, not copied

export class TracePage extends Page {
  static properties = { state: { attribute: false }, selected: {}, chunks: { state: true }, paused: { state: true }, ascii: { state: true } };

  static styles = [...Page.styles, css`
    .picker { display: block; max-width: 480px; margin-bottom: 14px; }
    .files td { vertical-align: middle; padding: 5px 8px; }
    .files .fname { white-space: nowrap; font-size: calc(13px * var(--fs, 1)); }
    .files .chip { margin-left: 8px; }
    .files .acts { display: flex; justify-content: flex-end; gap: 2px; }
    .iconbtn { all: unset; box-sizing: border-box; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 10px; cursor: pointer; color: var(--muted); }
    .iconbtn:hover:not([disabled]) { background: var(--accent-soft); color: var(--accent-hover); }
    .iconbtn.del:hover:not([disabled]) { background: var(--bad-soft); color: var(--bad); }
    .iconbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .iconbtn[disabled] { opacity: .4; cursor: not-allowed; }
    .modes { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 16px; border-bottom: 1px solid var(--line); }
    .triggers { border: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 4px 16px; }
    .triggers legend { padding: 0; margin-bottom: 6px; font-weight: 500; font-size: calc(13px * var(--fs, 1)); }
    .triggers label { display: flex; align-items: center; gap: 8px; min-height: 32px; font-size: calc(14px * var(--fs, 1)); cursor: pointer; }
    .view { max-height: 460px; overflow: auto; padding: 8px 4px; }
    .view table { width: auto; font-family: "Roboto Mono", ui-monospace, Menlo, monospace; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--code-text); }
    .view td { border: none; padding: 2px 8px; white-space: pre; vertical-align: top; }
    .view td.hex, .view td.asc { white-space: pre; }
    .view td.fit { width: 1%; }
    /* a minimum width: "anywhere" lets an auto table squeeze the column down to one character */
    .view td.hex.frame { white-space: normal; overflow-wrap: anywhere; min-width: 24ch; }
    .dir { display: inline-block; min-width: 78px; white-space: nowrap; text-align: center; border-radius: 6px; padding: 0 6px; }
    .rx { background: #1f3a52; color: #9ccbf0; } .tx { background: #4a3a1c; color: #f4c77d; } .mark { background: #2a3038; color: #c5ccd5; }
    /* phones: frames with decoded info in two lines (time, direction, info; below them the bytes), no scrolling sideways */
    @media (max-width: 600px) {
      .ctl .seg button { padding: 0 8px; }
      .ctl .btn { padding: 0 6px; }
      .modes .seg { display: grid; grid-template-columns: 1fr 1fr; width: 100%; }
      .view table.frames, .view table.frames tbody { display: block; }
      .view table.frames tr { display: grid; grid-template-columns: auto auto minmax(0, 1fr); align-items: baseline; gap: 2px 8px; padding: 5px 8px; border-bottom: 1px solid rgba(255,255,255,.07); }
      .view table.frames td { padding: 0; width: auto; }
      .view table.frames td.info { white-space: normal; overflow-wrap: anywhere; }
      .view table.frames td.hex, .view table.frames td.asc, .view table.frames td.long { grid-column: 1 / -1; min-width: 0; }
      .view table.frames .dir { min-width: 0; }
      .view table:not(.frames), .view table:not(.frames) tbody { display: block; }
      .view table:not(.frames) tr { display: grid; grid-template-columns: auto auto minmax(0, 1fr); align-items: baseline; gap: 2px 8px; padding: 5px 8px; }
      .view table:not(.frames) td { padding: 0; width: auto; }
      .view table:not(.frames) td.hex { grid-column: 1 / 3; }
    }
  `];

  constructor() {
    super();
    this.chunks = [];
    this.paused = false;
    this.ascii = true;
    this._after = 0;
  }

  connectedCallback() {
    super.connectedCallback();
    this._timer = setInterval(() => this._poll(), 1000);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._timer);
  }

  willUpdate(changed) {
    if (changed.has("selected")) { this.chunks = []; this._after = 0; }
    if (changed.has("state") && this.state) {
      if (this._boot && this.state.boot !== this._boot) { this.chunks = []; this._after = 0; }  // the app restarted
      this._boot = this.state.boot;
    }
    if (!this.selected && this.state?.connections.length) this.selected = this.state.connections[0].id;
  }

  async _poll() {
    if (this.paused || !this.selected || document.hidden || this._polling) return;
    const id = this.selected, after = this._after;
    this._polling = true;
    try {
      const fresh = await api(`api/live/${id}?after=${after}`);
      if (fresh.length && id === this.selected && after === this._after) {  // not for another one
        this._after = fresh[fresh.length - 1].seq; this.chunks = [...this.chunks, ...fresh].slice(-KEEP);
      }
    } catch { /* shown by the frame */ } finally { this._polling = false; }
  }

  async _mode(c, trace) {
    if (c.trace === trace) return;
    try {
      await saveConnection({ ...toConnection(c), trace });
      this.toast(trace === "off" ? t("recStopped", { n: c.name }) : t("recStarted", { n: c.name, m: this._label(c, trace) }));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _save(c, patch) {
    try {
      await saveConnection({ ...toConnection(c), ...patch });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); this.requestUpdate(); }
  }

  _chosen(c) {
    const own = (c.incident_triggers || "").split(",").map((k) => k.trim()).filter(Boolean);
    return new Set(own.length ? own : DEFAULT_TRIGGERS);
  }

  _trigger(c, kind, on) {
    const chosen = this._chosen(c);
    if (on) chosen.add(kind); else chosen.delete(kind);
    const same = chosen.size === DEFAULT_TRIGGERS.length && DEFAULT_TRIGGERS.every((k) => chosen.has(k));
    this._save(c, { incident_triggers: same ? "" : [...chosen].join(",") });
  }

  async _now(c) {
    try {
      const { seconds } = await api(`api/connections/${c.id}/incident`, { method: "POST" });
      this.toast(t("incSaving", { s: seconds }));
      setTimeout(() => this.refresh(), (seconds + 1) * 1000);
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _incidents(c, locked) {
    const number = (key, label, max) => html`<label class="fld"><span class="lbl">${t(label)}</span>
      <input class="inp" type="number" min="1" max=${max} ?disabled=${locked} .value=${String(c[key])}
        @change=${(e) => this._save(c, { [key]: Math.min(max, Math.max(1, Math.round(Number(e.target.value)) || c[key])) })}></label>`;
    const chosen = this._chosen(c);
    return html`<section class="card" aria-labelledby="t-inc">
      <div class="row"><div><h2 id="t-inc">${t("incTitle")} · ${c.name}</h2><p class="hint" style="margin:4px 0 0">${t("incSub")}</p></div>
        ${toggle(c.incident, t("incTitle"), (v) => this._save(c, { incident: v }), locked)}</div>
      ${c.incident ? html`<div class="grid2">${number("incident_pre_s", "incPre", 120)}${number("incident_post_s", "incPost", 60)}</div>
        <fieldset class="triggers"><legend>${t("incTriggers")}</legend>
          ${TRIGGERS[c.kind].map((k) => html`<label><input type="checkbox" ?disabled=${locked} .checked=${chosen.has(k)}
            @change=${(e) => this._trigger(c, k, e.target.checked)}> ${t(`incT_${k}`)}</label>`)}</fieldset>
        ${c.kind === "serial" && chosen.has("no_data") && !c.silence_minutes ? html`<p class="hint" style="margin:0">${t("incNoSilence")} <a href="#/edit/${c.id}">${t("change")}</a></p>` : ""}
        <div><button class="btn btn-s" ?disabled=${locked} @click=${() => this._now(c)}>${t("incNow")}</button></div>` : ""}
    </section>`;
  }

  _label(c, mode) { return t(c.kind === "modbus" || c.kind === "onewire" ? `trmb_${mode}` : `tr_${mode}`); }

  async _delete(name) {
    if (!(await confirmDialog(this, t("deleteFile", { n: name }), t("delete")))) return;
    try { await api(`api/trace/${encodeURIComponent(name)}`, { method: "DELETE" }); this.refresh(); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  render() {
    const s = this.state;
    const current = this.connection(this.selected);
    const files = s.trace_files;
    const rows = this.chunks.slice(-200);
    const newest = (id) => files.filter((f) => f.connection === id && f.name.includes(".log") && !isIncident(f.name)).sort((a, b) => b.modified - a.modified)[0];
    const file = current && current.trace !== "off" ? newest(current.id) : null;
    const writing = new Set([...s.connections.filter((c) => c.trace !== "off").map((c) => newest(c.id)?.name), s.capture?.file]);
    const locked = s.source === "custom" && current?.kind === "serial";
    const name = (id) => s.connections.find((c) => c.id === id)?.name;
    return html`
      <div class="head"><div><h1>${t("traceTitle")}</h1><p class="sub">${t("traceSub")}</p></div></div>
      <label class="fld picker"><span class="lbl">${t("connTh")}</span>
        <select class="inp" @change=${(e) => navigate(`#/trace/${e.target.value}`)}>
          ${s.connections.map((c) => html`<option value=${c.id} .selected=${c.id === this.selected}>${c.trace === "off" ? c.name : `● ${c.name} · ${t("recording", { m: this._label(c, c.trace) })}`}</option>`)}</select></label>
      <div class="cols">
        <div class="main-col">
          <section class="card" style="padding:0;gap:0;overflow:hidden" aria-labelledby="t-view">
            <div class="row" style="padding:14px 16px;border-bottom:1px solid var(--line)">
              <div><h2 id="t-view">${t("liveView")}${current ? html` · ${current.name}` : ""}</h2>
                <p class="hint" style="margin:2px 0 0">${t("liveCap", { n: KEEP })}${this.chunks.length ? ` · ${tn("linesShown", rows.length, { n: rows.length })}` : ""}${this.paused ? ` · ${t("paused")}` : ""}</p></div>
              <div class="ctl" style="display:flex;gap:4px;flex-wrap:wrap">
                ${current && current.kind !== "serial" ? "" : html`<div class="seg" role="group" aria-label=${t("liveView")}>${[[false, "hexOnly"], [true, "hexAscii"]].map(([v, k]) => html`<button type="button" aria-pressed=${this.ascii === v ? "true" : "false"} @click=${() => { this.ascii = v; }}>${t(k)}</button>`)}</div>`}
                <button class="btn btn-g" @click=${() => { this.paused = !this.paused; }}>${this.paused ? t("resume") : t("pause")}</button>
                <button class="btn btn-g" ?disabled=${!this.chunks.length} @click=${() => { this.chunks = []; }}>${t("clearView")}</button></div></div>
            ${current ? html`<div class="modes"><span style="font-weight:500">${t("recMode")}</span>
              <div class="seg" role="group" aria-label="${t("traceMode")} ${current.name}">${MODES.map((m) => html`<button type="button" aria-pressed=${current.trace === m ? "true" : "false"}
                ?disabled=${locked} @click=${() => this._mode(current, m)}>${m === "off" ? t("off") : this._label(current, m)}</button>`)}</div>
              <span class="hint">${t("recNote")}</span>
              ${file ? html`<span class="hint" style="flex-basis:100%">${t("recFile")}: <span class="mono">${file.name}</span> · ${fmtBytes(file.size)}
                <a href=${url(`api/trace/${encodeURIComponent(file.name)}`)} download aria-label="${file.name} ${t("download")}">${t("download")}</a></span>` : ""}</div>` : ""}
            ${rows.length ? html`<div class="code view" style="border-radius:0"><table class=${rows.some((ch) => ch.info) ? "frames" : ""}><tbody>${rows.slice().reverse().map((ch) => html`<tr>
              <td class="fit" style="color:#8f9ba8">${this._time(ch.ts)}</td>
              <td class="fit"><span class="dir ${ch.direction === "rx" ? "rx" : ch.direction === "tx" ? "tx" : "mark"}">${dirLabel(ch.direction, current && current.kind)}</span></td>
              ${ch.info ? html`<td class="fit info ${ch.info.length > 21 ? "long" : ""}" style="color:#9fb3c8">${ch.info}</td>` : ""}<td class="hex ${ch.info ? "frame" : ""}">${ch.hex ? (ch.info ? ch.hex : hexLines(ch.hex.split(" "), " ")) : current && current.kind === "tcp" ? html`<div style="white-space:pre-wrap;overflow-wrap:anywhere;min-width:24ch">${ch.text}</div>` : ch.text}</td>${!ch.info && this.ascii && ch.hex && current?.kind !== "tcp" ? html`<td class="asc" style="color:#9fb3c8">${hexLines(ch.text.replace(/[^\x20-\x7e]/g, ".").split(""), "")}</td>` : ""}</tr>`)}</tbody></table></div>`
              : html`<p class="hint" style="padding:32px 20px;text-align:center;font-size: calc(14px * var(--fs, 1))">${t(current && current.kind === "modbus" ? "liveEmptyMb" : current && current.kind === "enocean" ? "liveEmptyEo" : current && current.kind === "onewire" ? "liveEmptyOw" : "liveEmpty")}</p>`}
          </section>
          ${current ? this._incidents(current, locked) : ""}
          <section class="card" aria-labelledby="t-files">
            <div class="row"><h2 id="t-files">${t("recFiles")}</h2>
              <span class="hint mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${PATH}</span></div>
            <p class="hint" style="margin:0">${t("rotation", { mb: s.settings.trace_file_mb, k: s.settings.trace_keep })} · <a href="#/settings">${t("change")}</a></p>
            ${files.length ? html`<div class="scroll"><table class="files cards wide" style="min-width:640px"><thead><tr><th>${t("fileTh")}</th><th>${t("connTh")}</th><th>${t("changedTh")}</th><th style="text-align:right">${t("sizeTh")}</th><th><span class="sr">${t("delete")}</span></th></tr></thead>
              <tbody>${[...files].sort((a, b) => b.modified - a.modified).map((f) => { const capturing = s.capture && s.capture.file === f.name; return html`<tr><td class="mono fname">${f.name}</td>
                <td data-l=${t("connTh")}>${f.connection && name(f.connection) ? html`<a href="#/trace/${f.connection}">${name(f.connection)}</a>` : html`<span class="hint">${t("noConnection")}</span>`}${writing.has(f.name) ? html`<span class="chip info">${t("recordingShort")}</span>` : ""}${isIncident(f.name) ? html`<span class="chip warn">${t("incChip")}${f.trigger ? `: ${t(`incT_${f.trigger}`)}` : ""}</span>` : ""}</td>
                <td data-l=${t("changedTh")}>${fmtTime(f.modified)}</td><td data-l=${t("sizeTh")} style="text-align:right">${fmtBytes(f.size)}</td>
                <td><div class="acts">
                  ${f.name.includes(".log") ? html`<a class="iconbtn" href="#/trace/${f.connection || "-"}/${encodeURIComponent(f.name)}" title=${t("tfView")} aria-label="${f.name} ${t("tfView")}">${icon("eye", 18)}</a>` : ""}
                  <a class="iconbtn" href=${url(`api/trace/${encodeURIComponent(f.name)}`)} download title=${t("download")} aria-label="${f.name} ${t("download")}">${icon("download", 18)}</a>
                  <button class="iconbtn del" ?disabled=${capturing} title=${capturing ? t("eoI_capture") : t("delete")} aria-label="${f.name} ${t("delete")}" @click=${() => this._delete(f.name)}>${icon("trash", 18)}</button></div></td></tr>`; })}</tbody></table></div>`
              : html`<p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("noFiles")}</p>`}
          </section>
        </div>
      </div>`;
  }

  _time(ts) {
    const d = new Date(ts * 1000);
    return `${d.toLocaleTimeString(lang, { hour12: false })}.${String(d.getMilliseconds()).padStart(3, "0")}`;
  }
}
