// All recorded files. Reading along live and switching the recording on is in the connection,
// on its "Live and recording" tab.
import { css, html, nothing } from "lit";
import { api, download, saveConnection, toConnection } from "../api.js";
import { repeat } from "lit/directives/repeat.js";
import { Page } from "../app.js";
import { FIRST_DIR, arrangeFiles, forDeletion } from "../file-list.js";
import { t, tn } from "../i18n.js";
import { RECORD_PATH, fileActions, fileChips, fileStyles, writingFiles } from "../record.js";
import { sortHead, sortPick, tableStyles } from "../table-tools.js";
import { confirmDialog, fmtBytes, fmtTime, icon } from "../ui.js";

const STATES = [["all", "recStateAll"], ["run", "recStateRun"], ["done", "recStateDone"]];

export class TracePage extends Page {
  static properties = { state: { attribute: false }, only: { state: true }, query: { state: true }, sort: { state: true }, shows: { state: true }, picked: { state: true }, busy: { state: true } };
  static COLUMNS = [["name", "fileTh"], ["connection", "connTh"], ["modified", "changedTh"], ["size", "sizeTh"]];

  static styles = [...Page.styles, fileStyles, tableStyles, css`
    .box { padding: 0; gap: 0; overflow: hidden; }
    .box .filters { padding: 16px; }
    .box .filters .fld { max-width: none; }
    .filters .grow { flex: 3 1 240px; }
    .filters .conn { flex: 1 1 200px; }
    .filters .stfld { flex: none; }
    .stfld .seg { min-height: 42px; flex-wrap: nowrap; }
    .stfld .seg button { min-height: 40px; white-space: nowrap; color: var(--muted); }
    .stfld .seg button[aria-pressed="true"] { background: var(--accent-soft); color: var(--text); font-weight: 700; }
    .stfld .seg button[aria-pressed="true"]:focus-visible { outline-color: var(--accent); }
    .picked { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 10px 16px; background: var(--accent-soft); border-top: 1px solid var(--line-2); }
    .picked b { margin-right: auto; }
    .files { table-layout: auto; }
    .files td { vertical-align: middle; padding: 5px 8px; }
    .files tr > :first-child { padding-left: 16px; }
    .files thead th { border-top: 1px solid var(--line-2); white-space: nowrap; }
    .files thead th input { margin-right: 10px; }
    .files input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--accent); vertical-align: middle; }
    .files tr.on td { background: var(--accent-soft); }
    .files .fname { font-size: calc(13px * var(--fs, 1)); overflow-wrap: anywhere; }
    .files .fname input { margin-right: 10px; }
    .rec { display: inline-block; width: 9px; height: 9px; margin-right: 8px; border-radius: 50%; }
    .rec.live { background: var(--bad); animation: rec 1.6s infinite; }
    @keyframes rec { 50% { opacity: .35; } }
    @media (prefers-reduced-motion: reduce) { .rec.live { animation: none; } }
    .files .chip { margin-left: 8px; }
    @container (max-width: 780px) { .box .scroll { padding: 0 16px; } .files tr > :first-child { padding-left: 0; } }
    .files .end { display: flex; justify-content: flex-end; align-items: center; gap: 8px; }
    .stop { min-height: 30px; white-space: nowrap; }
    .stop i { width: 9px; height: 9px; border-radius: 2px; background: var(--bad); }
    .empty { margin: 0; padding: 28px 16px; text-align: center; }
    .foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 24px; padding: 12px 16px; background: var(--surface-2); }
    .foot .mono { overflow-wrap: anywhere; }
    @media (max-width: 600px) { .filters .conn, .filters .stfld { flex: 1 1 100%; } .stfld .seg { align-self: stretch; } .stfld .seg button, .stop, .picked .btn, .foot .btn { min-height: 44px; } }
  `];

  constructor() {
    super();
    this.only = "";
    this.query = "";
    this.sort = { key: "modified", dir: -1 };
    this.shows = "all";
    this.picked = new Set();
    this.busy = false;
  }

  get _columns() { return TracePage.COLUMNS.map(([key, label]) => ({ key, label: t(label), dir: FIRST_DIR[key], num: key === "size" })); }

  _pick(names, on) {
    const next = new Set(this.picked);
    names.forEach((n) => (on ? next.add(n) : next.delete(n)));
    this.picked = next;
  }

  /** The recording of a file that is written now: an EnOcean capture, else the connection's. */
  async _stop(f) {
    try {
      if (this.state.capture?.file === f.name) await api("api/capture/stop", { method: "POST" });
      else {
        const c = this.connection(f.connection);
        await saveConnection({ ...toConnection(c), trace: "off" });
        this.toast(t("recStopped", { n: c.name }));
      }
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _zip(names) {
    this.busy = true;
    try { await download("api/traces/zip", { names }); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
    this.busy = false;
  }

  /** Asked first, with how many go; what is being written stays. */
  async _delete(files, question) {
    const { names, kept } = forDeletion(files, writingFiles(this.state));
    if (!names.length) { this.toast(t("recStopFirst")); return; }
    const message = [t(question), tn("recDeleteCount", names.length, { n: names.length }), kept ? tn("recDeleteKept", kept, { n: kept }) : ""].filter(Boolean).join(" ");
    if (!(await confirmDialog(this, message, t("delete")))) return;
    try {
      const { deleted } = await api("api/traces/delete", { method: "POST", body: { names } });
      this._pick(deleted, false);
      this.toast(tn("recDeleted", deleted.length, { n: deleted.length }));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _row(f, writing) {
    const c = this.connection(f.connection), live = writing.has(f.name), on = this.picked.has(f.name);
    // a serial connection of an own ser2net.yaml records as that file says
    const locked = this.state.capture?.file !== f.name && this.state.source === "custom" && c?.kind === "serial";
    return html`<tr class=${on ? "on" : ""}><td class="mono fname"><input type="checkbox" aria-label="${t("recPick")} ${f.name}" .checked=${on} @change=${(e) => this._pick([f.name], e.target.checked)}><span
        class="rec ${live ? "live" : ""}" role=${live ? "img" : nothing} aria-label=${live ? t("recordingShort") : nothing} title=${live ? t("recordingShort") : nothing}></span>${f.name}</td>
      <td data-l=${t("connTh")}>${c ? html`<a href="#/connection/${f.connection}/live">${c.name}</a>` : html`<span class="hint">${t("noConnection")}</span>`}${fileChips(f, new Set())}</td>
      <td data-l=${t("changedTh")}>${fmtTime(f.modified)}</td><td data-l=${t("sizeTh")} style="text-align:right">${fmtBytes(f.size)}</td>
      <td><div class="end">${live ? html`<button type="button" class="btn btn-s stop" ?disabled=${locked} title=${locked ? t("recLocked") : nothing} aria-label="${f.name} ${t("recStop")}" @click=${() => this._stop(f)}><i></i>${t("recStop")}</button>` : ""}
        ${fileActions(this, f, { keep: live ? t("recStopFirst") : "" })}</div></td></tr>`;
  }

  render() {
    const s = this.state;
    const all = s.trace_files;
    const writing = writingFiles(s);
    const known = s.connections.filter((c) => all.some((f) => f.connection === c.id));
    const orphans = all.some((f) => !this.connection(f.connection));
    // a connection or its last file can go while it is chosen: then all again
    const only = known.some((c) => c.id === this.only) || (this.only === "-" && orphans) ? this.only : "";
    const chosen = only ? all.filter((f) => (only === "-" ? !this.connection(f.connection) : f.connection === only)) : all;
    const found = arrangeFiles(chosen, { query: this.query, ...this.sort }, (id) => this.connection(id)?.name);
    const count = { all: found.length, run: found.filter((f) => writing.has(f.name)).length };
    count.done = count.all - count.run;
    const files = this.shows === "all" ? found : found.filter((f) => writing.has(f.name) === (this.shows === "run"));
    const picked = all.filter((f) => this.picked.has(f.name));
    const names = files.map((f) => f.name);
    const every = names.length && names.every((n) => this.picked.has(n));
    const setSort = (sort) => { this.sort = sort; };
    const columns = this._columns;
    columns[0].lead = html`<input type="checkbox" aria-label=${t("recPickAll")} .checked=${!!every} @change=${(e) => this._pick(names, e.target.checked)}>`;
    return html`
      <div class="head"><div><h1>${t("traceTitle")}</h1><p class="sub">${t("traceSub")}</p></div></div>
      <section class="card box listbox" aria-label=${t("traceTitle")}>
        <div class="filters">
          <label class="fld grow"><span class="lbl">${t("search")}</span>
            <input class="inp" type="search" placeholder=${t("recSearchPh")} .value=${this.query} @input=${(e) => { this.query = e.target.value; }}></label>
          <label class="fld conn"><span class="lbl">${t("connTh")}</span>
            <select class="inp" @change=${(e) => { this.only = e.target.value; }}>
              <option value="" .selected=${!only}>${t("recAllConns")}</option>
              ${known.map((c) => html`<option value=${c.id} .selected=${only === c.id}>${c.name}</option>`)}
              ${orphans ? html`<option value="-" .selected=${only === "-"}>${t("noConnection")}</option>` : ""}</select></label>
          <div class="fld stfld"><span class="lbl">${t("recState")}</span><div class="seg" role="group" aria-label=${t("recState")}>${STATES.map(([key, label]) => html`<button type="button"
            aria-pressed=${this.shows === key ? "true" : "false"} @click=${() => { this.shows = key; }}>${t(label)} ${count[key]}</button>`)}</div></div>
          ${sortPick(columns, this.sort, setSort)}
        </div>
        ${picked.length ? html`<div class="picked" role="status"><b>${t("recPicked", { n: picked.length })}</b>
          ${every ? "" : html`<button type="button" class="btn btn-g" @click=${() => this._pick(names, true)}>${t("recPickAll")}</button>`}
          <button type="button" class="btn btn-s" ?disabled=${this.busy} @click=${() => this._zip(picked.map((f) => f.name))}>${icon("download", 16)}${t("recZip")}</button>
          <button type="button" class="btn btn-d" @click=${() => this._delete(picked, "recDeletePicked")}>${t("delete")}</button>
          <button type="button" class="btn btn-g" @click=${() => { this.picked = new Set(); }}>${t("recPickNone")}</button></div>` : ""}
        ${files.length ? html`<div class="scroll"><table class="files sorted cards wide"><thead><tr>${sortHead(columns, this.sort, setSort)}<th><span class="sr">${t("delete")}</span></th></tr></thead>
          <tbody>${repeat(files, (f) => f.name, (f) => this._row(f, writing))}</tbody></table></div>`
    : html`<p class="hint empty">${t(all.length ? "recNoMatch" : "noFiles")}</p>`}
        <div class="foot"><span class="hint">${t("rotation", { mb: s.settings.trace_file_mb, k: s.settings.trace_keep })} · <a href="#/settings/log">${t("change")}</a></span>
          <span class="hint mono">${RECORD_PATH}</span>
          ${all.length ? html`<button type="button" class="btn btn-d" @click=${() => this._delete(all, "recDeleteAllAsk")}>${t("recDeleteAll")}</button>` : ""}</div>
      </section>`;
  }
}
