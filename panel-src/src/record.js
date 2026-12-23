// Recording to file: the settings of one connection (its "Live and recording" tab) and the parts
// of the file list that the Recordings page shows too.
import { css, html } from "lit";
import { api, saveConnection, toConnection, url } from "./api.js";
import { Page } from "./app.js";
import { t } from "./i18n.js";
import { confirmDialog, fmtBytes, fmtTime, icon, toggle } from "./ui.js";

const MODES = ["off", "rx", "tx", "both"];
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
export const isIncident = (name) => /-incident-\d{8}-\d{6}(-\d+)?\.log$/.test(name);
export const RECORD_PATH = "/addon_configs/…_device_proxy/trace/"; // the slug's first part is not known here: shown, not copied

/** What a recording mode is called for this kind of connection. */
export const modeLabel = (c, mode) => t(c.kind === "modbus" || c.kind === "onewire" ? `trmb_${mode}` : `tr_${mode}`);

/** The newest file a connection's recording writes to (incidents are files of their own). */
const newest = (s, id) => s.trace_files.filter((f) => f.connection === id && f.name.includes(".log") && !isIncident(f.name)).sort((a, b) => b.modified - a.modified)[0];

/** The names of the files being written now. */
export const writingFiles = (s) => new Set([...s.connections.filter((c) => c.trace !== "off").map((c) => newest(s, c.id)?.name), s.capture?.file].filter(Boolean));

/** Why a file is there, as chips. */
export const fileChips = (f, writing) => html`${writing.has(f.name) ? html`<span class="chip info">${t("recordingShort")}</span>` : ""}${isIncident(f.name)
  ? html`<span class="chip warn">${t("incChip")}${f.trigger ? `: ${t(`incT_${f.trigger}`)}` : ""}</span>` : ""}`;

async function deleteFile(page, name) {
  if (!(await confirmDialog(page, t("deleteFile", { n: name }), t("delete")))) return;
  try { await api(`api/trace/${encodeURIComponent(name)}`, { method: "DELETE" }); page.refresh(); } catch (err) { page.toast(`${t("error")}: ${err.message}`); }
}

/** View, download and delete of one file; the running EnOcean recording is kept. */
export const fileActions = (page, f, { keep = "" } = {}) => {
  const why = page.state.capture?.file === f.name ? t("eoI_capture") : keep; // why it cannot be deleted now
  return html`<div class="acts">
    ${f.name.includes(".log") ? html`<a class="iconbtn" href="#/trace/${f.connection || "-"}/${encodeURIComponent(f.name)}" title=${t("tfView")} aria-label="${f.name} ${t("tfView")}">${icon("eye", 18)}</a>` : ""}
    <a class="iconbtn" href=${url(`api/trace/${encodeURIComponent(f.name)}`)} download title=${t("download")} aria-label="${f.name} ${t("download")}">${icon("download", 18)}</a>
    <button class="iconbtn del" ?disabled=${!!why} title=${why || t("delete")} aria-label="${f.name} ${t("delete")}" @click=${() => deleteFile(page, f.name)}>${icon("trash", 18)}</button></div>`;
};

export const fileStyles = css`
  .acts { display: flex; justify-content: flex-end; gap: 2px; }
  .iconbtn { all: unset; box-sizing: border-box; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 10px; cursor: pointer; color: var(--muted); }
  .iconbtn:hover:not([disabled]) { background: var(--accent-soft); color: var(--accent-hover); }
  .iconbtn.del:hover:not([disabled]) { background: var(--bad-soft); color: var(--bad); }
  .iconbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .iconbtn[disabled] { opacity: .4; cursor: not-allowed; }
  @media (max-width: 600px) { .iconbtn { width: 44px; height: 44px; } }
`;

/** Recording of one connection: to file, by itself on problems, and its files. */
export class RecordPanel extends Page {
  static properties = { state: { attribute: false }, connectionId: {} };

  static styles = [...Page.styles, fileStyles, css`
    :host { display: flex; flex-direction: column; gap: 20px; }
    .seg { flex-wrap: wrap; }
    .triggers { border: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 4px 16px; }
    .triggers legend { padding: 0; margin-bottom: 6px; font-weight: 500; font-size: calc(13px * var(--fs, 1)); }
    .triggers label { display: flex; align-items: center; gap: 8px; min-height: 32px; font-size: calc(14px * var(--fs, 1)); cursor: pointer; }
    ul { list-style: none; margin: 0; padding: 0; }
    li { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 12px; padding: 8px 0; border-top: 1px solid var(--line-2); }
    li .what { flex: 1 1 200px; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
    li .what .mono { font-size: calc(13px * var(--fs, 1)); overflow-wrap: anywhere; }
    @media (max-width: 600px) {
      .seg { display: grid; grid-template-columns: 1fr 1fr; width: 100%; }
      .seg button, .triggers label, .btn { min-height: 44px; }
    }
  `];

  async _save(c, patch, done = "") {
    try {
      await saveConnection({ ...toConnection(c), ...patch });
      if (done) this.toast(done);
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); this.requestUpdate(); }
  }

  _mode(c, trace) {
    if (c.trace !== trace) this._save(c, { trace }, trace === "off" ? t("recStopped", { n: c.name }) : t("recStarted", { n: c.name, m: modeLabel(c, trace) }));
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
      <div class="row" style="flex-wrap:nowrap"><div><h2 id="t-inc">${t("incTitle")}</h2><p class="hint" style="margin:4px 0 0">${t("incSub")}</p></div>
        ${toggle(c.incident, t("incTitle"), (v) => this._save(c, { incident: v }), locked)}</div>
      ${c.incident ? html`<div class="grid2">${number("incident_pre_s", "incPre", 120)}${number("incident_post_s", "incPost", 60)}</div>
        <fieldset class="triggers"><legend>${t("incTriggers")}</legend>
          ${TRIGGERS[c.kind].map((k) => html`<label><input type="checkbox" ?disabled=${locked} .checked=${chosen.has(k)}
            @change=${(e) => this._trigger(c, k, e.target.checked)}> ${t(`incT_${k}`)}</label>`)}</fieldset>
        ${c.kind === "serial" && chosen.has("no_data") && !c.silence_minutes ? html`<p class="hint" style="margin:0">${t("incNoSilence")} <a href="#/edit/${c.id}">${t("change")}</a></p>` : ""}
        <div><button class="btn btn-s" ?disabled=${locked} @click=${() => this._now(c)}>${t("incNow")}</button></div>` : ""}
    </section>`;
  }

  render() {
    const s = this.state, c = this.connection(this.connectionId);
    if (!c) return "";
    const locked = s.source === "custom" && c.kind === "serial";
    const file = c.trace !== "off" ? newest(s, c.id) : null;
    const writing = writingFiles(s);
    const files = s.trace_files.filter((f) => f.connection === c.id).sort((a, b) => b.modified - a.modified);
    return html`
      <section class="card" id="record" aria-labelledby="t-rec">
        <div class="row"><h2 id="t-rec">${t("recMode")}</h2>${c.trace !== "off" ? html`<span class="chip info"><span class="dot"></span>${t("recordingShort")}</span>` : ""}</div>
        <div class="seg" role="group" aria-label="${t("traceMode")} ${c.name}">${MODES.map((m) => html`<button type="button" aria-pressed=${c.trace === m ? "true" : "false"}
          ?disabled=${locked} @click=${() => this._mode(c, m)}>${m === "off" ? t("off") : modeLabel(c, m)}</button>`)}</div>
        <p class="hint" style="margin:0">${t(locked ? "recLocked" : "recNote")}</p>
        ${file ? html`<p class="hint" style="margin:0">${t("recFile")}: <span class="mono" style="overflow-wrap:anywhere">${file.name}</span> · ${fmtBytes(file.size)}</p>` : ""}
      </section>
      ${this._incidents(c, locked)}
      <section class="card" aria-labelledby="t-own">
        <div class="row"><h2 id="t-own">${t("recFilesOwn")}</h2><a href="#/trace" style="font-size: calc(13px * var(--fs, 1))">${t("recFilesAll")}</a></div>
        ${files.length ? html`<ul>${files.map((f) => html`<li><span class="what"><span class="mono">${f.name}</span>
            <span class="hint">${fmtBytes(f.size)} · ${fmtTime(f.modified)}</span><span class="chips">${fileChips(f, writing)}</span></span>${fileActions(this, f)}</li>`)}</ul>`
          : html`<p class="hint" style="margin:0">${t("noFilesOwn")}</p>`}
        <p class="hint" style="margin:0">${t("rotation", { mb: s.settings.trace_file_mb, k: s.settings.trace_keep })} · <a href="#/settings/log">${t("change")}</a></p>
      </section>`;
  }
}
