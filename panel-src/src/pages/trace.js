// All recorded files. Reading along live and switching the recording on is in the connection,
// on its "Live and recording" tab.
import { css, html, nothing } from "lit";
import { api, download, saveConnection, toConnection } from "../api.js";
import { repeat } from "lit/directives/repeat.js";
import { Page } from "../app.js";
import { FIRST_DIR, arrangeFiles, deletionPlan } from "../file-list.js";
import { t, tn } from "../i18n.js";
import { RECORD_PATH, fileActions, fileChips, fileStyles, writingFiles } from "../record.js";
import { sortHead, sortPick, tableStyles } from "../table-tools.js";
import { confirmDialog, fmtBytes, fmtTime, icon } from "../ui.js";

const STATES = [["all", "recStateAll"], ["run", "recStateRun"], ["done", "recStateDone"]];

export class TracePage extends Page {
  static properties = { state: { attribute: false }, connectionId: {}, only: { state: true }, query: { state: true }, sort: { state: true }, shows: { state: true }, picked: { state: true }, busy: { state: true } };
  static COLUMNS = [["name", "fileTh"], ["connection", "connTh"], ["modified", "changedTh"], ["size", "sizeTh"]];

  static styles = [...Page.styles, fileStyles, tableStyles, css`
    .box { padding: 0; gap: 0; overflow: hidden; }
    .box .filters { padding: 16px; }
    .box .own { padding: 16px 16px 0; justify-content: space-between; }
    .own h2 { margin: 0; }
    .own a { font-size: calc(13px * var(--fs, 1)); }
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
    .files input[type="checkbox"] { width: 17px; height: 17px; margin: 0; accent-color: var(--accent); vertical-align: middle; }
    .tick { display: inline-flex; align-items: center; justify-content: center; min-width: 24px; min-height: 24px; margin-right: 6px; vertical-align: middle; cursor: pointer; }
    @media (max-width: 600px), (pointer: coarse) { .tick { min-width: 44px; min-height: 44px; margin: -8px 0 -8px -12px; } }
    .files tr.on td { background: var(--accent-soft); }
    .files .fname { font-size: calc(13px * var(--fs, 1)); overflow-wrap: anywhere; }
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
    .foot .btn { margin-left: auto; } /* at the right, also when it wraps to a line of its own */
    @media (max-width: 600px) { .head > .btn { width: 100%; min-height: 44px; } .filters .conn, .filters .stfld { flex: 1 1 100%; } .stfld .seg { align-self: stretch; } .stfld .seg button, .stop, .picked .btn, .foot .btn { min-height: 44px; } }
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

  /** Inside a connection its files only, without the column that would name it. */
  get _columns() { return TracePage.COLUMNS.filter(([key]) => !(this.connectionId && key === "connection")).map(([key, label]) => ({ key, label: t(label), dir: FIRST_DIR[key], num: key === "size" })); }

  _pick(names, on) {
    const next = new Set(this.picked);
    names.forEach((n) => (on ? next.add(n) : next.delete(n)));
    this.picked = next;
  }

  /** Another connection in the same element: nothing ticked or searched for the last one stays. */
  willUpdate(changed) {
    if (changed.has("connectionId") && changed.get("connectionId") !== undefined) {
      Object.assign(this, { picked: new Set(), query: "", shows: "all", only: "" });
      this._focusAfter = null;
    }
  }

  /** After a button that goes away with what it did (stop, delete), the focus would be lost on the
   *  page: once the list shows the change, to that file's row or else to the search field. */
  updated() {
    const next = this._focusAfter;
    if (!next || this.state.trace_files.some((f) => next.gone.includes(f.name))) return;
    const row = next.name && this.renderRoot.querySelector(`tr[data-name="${CSS.escape(next.name)}"]`);
    if (next.stopped && row?.querySelector(".stop")) return;  // still shown as being written
    this._focusAfter = null;
    (row?.querySelector(".acts a, .acts button") || this.renderRoot.querySelector('input[type="search"]'))?.focus();
  }

  /** One file deleted with its own button (record.js): the focus goes to the row that was below. */
  afterDelete(name) {
    const rows = [...this.renderRoot.querySelectorAll("tr[data-name]")].map((r) => r.dataset.name);
    const at = rows.indexOf(name);
    this._focusAfter = { gone: [name], name: rows[at + 1] ?? rows[at - 1] };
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
      this._focusAfter = { gone: [], name: f.name, stopped: true };
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _zip(names) {
    this.busy = true;
    try { await download("api/traces/zip", { names }); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
    this.busy = false;
  }

  /** Asked first, with how many go; what is being written stays, and what was saved on problems or
   *  as an EnOcean capture only goes when ticked too (deletionPlan). */
  async _delete(files, heading, { all = false } = {}) {
    const { names, kept, special, plain } = deletionPlan(files, writingFiles(this.state), { all });
    if (!names.length) { this.toast(t("recStopFirst")); return; }
    const count = plain.length ? tn("recDeleteCount", plain.length, { n: plain.length }) : t("recDeleteNone");
    const message = [count, kept ? tn("recDeleteKept", kept, { n: kept }) : "", special.length ? tn("recDeleteSpecial", special.length, { n: special.length }) : ""].filter(Boolean).join("\n");
    const connection = this.connectionId;
    const answer = await confirmDialog(this, message, t("delete"), { heading: t(heading), danger: true,
      option: special.length ? tn("recDeleteSpecialToo", special.length, { n: special.length }) : "", needsOption: !plain.length });
    if (!answer || connection !== this.connectionId) return;
    const gone = answer.option ? names : plain;
    if (!gone.length) return;
    try {
      const { deleted, kept: stayed = [] } = await api("api/traces/delete", { method: "POST", body: { names: gone } });
      this._pick(deleted, false);
      this.toast([tn("recDeleted", deleted.length, { n: deleted.length }), stayed.length ? tn("recNotDeleted", stayed.length, { n: stayed.length }) : ""].filter(Boolean).join(" "));
      this._focusAfter = { gone: deleted };
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _row(f, writing) {
    const c = this.connection(f.connection), live = writing.has(f.name), on = this.picked.has(f.name);
    // a serial connection of an own ser2net.yaml records as that file says
    const locked = this.state.capture?.file !== f.name && this.state.source === "custom" && c?.kind === "serial";
    return html`<tr class=${on ? "on" : ""} data-name=${f.name}><td class="mono fname"><label class="tick"><input type="checkbox" aria-label="${t("recPick")} ${f.name}" .checked=${on} @change=${(e) => this._pick([f.name], e.target.checked)}></label><span
        class="rec ${live ? "live" : ""}" role=${live ? "img" : nothing} aria-label=${live ? t("recordingShort") : nothing} title=${live ? t("recordingShort") : nothing}></span>${f.name}${this.connectionId ? fileChips(f, new Set()) : ""}</td>
      ${this.connectionId ? "" : html`<td data-l=${t("connTh")}>${c ? html`<a href="#/connection/${f.connection}/live">${c.name}</a>` : html`<span class="hint">${t(f.uploaded ? "taUploaded" : "noConnection")}</span>`}${fileChips(f, new Set())}</td>`}
      <td data-l=${t("changedTh")}>${fmtTime(f.modified)}</td><td data-l=${t("sizeTh")} style="text-align:right">${fmtBytes(f.size)}</td>
      <td><div class="end">${live ? html`<button type="button" class="btn btn-s stop" ?disabled=${locked} title=${locked ? t("recLocked") : nothing} aria-label="${f.name} ${t("recStop")}" @click=${() => this._stop(f)}><i></i>${t("recStop")}</button>` : ""}
        ${fileActions(this, f, { keep: live ? t("recStopFirst") : "" })}</div></td></tr>`;
  }

  render() {
    const s = this.state;
    const id = this.connectionId;
    const all = id ? s.trace_files.filter((f) => f.connection === id) : s.trace_files;
    const writing = writingFiles(s);
    const known = s.connections.filter((c) => all.some((f) => f.connection === c.id));
    const orphan = (f) => !this.connection(f.connection) && !f.uploaded;
    const orphans = all.some(orphan), uploaded = all.some((f) => f.uploaded);
    // a connection or its last file can go while it is chosen: then all again
    const only = known.some((c) => c.id === this.only) || (this.only === "-" && orphans) || (this.only === "+" && uploaded) ? this.only : "";
    const chosen = only ? all.filter((f) => (only === "-" ? orphan(f) : only === "+" ? f.uploaded : f.connection === only)) : all;
    const found = arrangeFiles(chosen, { query: this.query, ...this.sort }, (id) => this.connection(id)?.name);
    const count = { all: found.length, run: found.filter((f) => writing.has(f.name)).length };
    count.done = count.all - count.run;
    const files = this.shows === "all" ? found : found.filter((f) => writing.has(f.name) === (this.shows === "run"));
    // what a filter hides stays ticked, but nothing happens to it
    const picked = files.filter((f) => this.picked.has(f.name));
    const hidden = all.filter((f) => this.picked.has(f.name)).length - picked.length;
    const names = files.map((f) => f.name);
    const every = names.length && names.every((n) => this.picked.has(n));
    const setSort = (sort) => { this.sort = sort; };
    const columns = this._columns;
    columns[0].lead = html`<label class="tick"><input type="checkbox" aria-label=${t("recPickAll")} .checked=${!!every} @change=${(e) => this._pick(names, e.target.checked)}></label>`;
    // a filter or a search narrows the list: the button below then deletes what is shown, and says so
    const narrowed = files.length < all.length;
    return html`
      ${id ? "" : html`<div class="head"><div><h1>${t("traceTitle")}</h1><p class="sub">${t("traceSub")}</p></div>
        <button type="button" class="btn btn-s" @click=${() => this.dispatchEvent(new CustomEvent("dp-trace-add-open", { bubbles: true, composed: true }))}>${icon("upload", 16)}${t("taTitle")}</button></div>`}
      <section class="card box listbox" aria-label=${t(id ? "recFilesOwn" : "traceTitle")}>
        ${id ? html`<div class="row own"><h2>${t("recFilesOwn")}</h2><a href="#/trace">${t("recFilesAll")}</a></div>` : ""}
        <div class="filters">
          <label class="fld grow"><span class="lbl">${t("search")}</span>
            <input class="inp" type="search" placeholder=${t("recSearchPh")} .value=${this.query} @input=${(e) => { this.query = e.target.value; }}></label>
          ${id ? "" : html`<label class="fld conn"><span class="lbl">${t("connTh")}</span>
            <select class="inp" @change=${(e) => { this.only = e.target.value; }}>
              <option value="" .selected=${!only}>${t("recAllConns")}</option>
              ${known.map((c) => html`<option value=${c.id} .selected=${only === c.id}>${c.name}</option>`)}
              ${uploaded ? html`<option value="+" .selected=${only === "+"}>${t("taUploaded")}</option>` : ""}
              ${orphans ? html`<option value="-" .selected=${only === "-"}>${t("noConnection")}</option>` : ""}</select></label>`}
          <div class="fld stfld"><span class="lbl">${t("recState")}</span><div class="seg" role="group" aria-label=${t("recState")}>${STATES.map(([key, label]) => html`<button type="button"
            aria-pressed=${this.shows === key ? "true" : "false"} @click=${() => { this.shows = key; }}>${t(label)} ${count[key]}</button>`)}</div></div>
          ${sortPick(columns, this.sort, setSort)}
        </div>
        ${picked.length || hidden ? html`<div class="picked" role="status"><b>${t("recPicked", { n: picked.length })}${hidden ? html` <span class="hint">· ${t("recPickedHidden", { n: hidden })}</span>` : ""}</b>
          ${every ? "" : html`<button type="button" class="btn btn-g" @click=${() => this._pick(names, true)}>${t("recPickAll")}</button>`}
          <button type="button" class="btn btn-s" ?disabled=${this.busy || !picked.length} @click=${() => this._zip(picked.map((f) => f.name))}>${icon("download", 16)}${t("recZip")}</button>
          <button type="button" class="btn btn-d" ?disabled=${!picked.length} @click=${() => this._delete(picked, "recDeletePicked")}>${t("delete")}</button>
          <button type="button" class="btn btn-g" @click=${() => { this.picked = new Set(); }}>${t("recPickNone")}</button></div>` : ""}
        ${files.length ? html`<div class="scroll"><table class="files sorted cards wide"><thead><tr>${sortHead(columns, this.sort, setSort)}<th><span class="sr">${t("delete")}</span></th></tr></thead>
          <tbody>${repeat(files, (f) => f.name, (f) => this._row(f, writing))}</tbody></table></div>`
    : html`<p class="hint empty">${t(all.length ? "recNoMatch" : id ? "noFilesOwn" : "noFiles")}</p>`}
        <div class="foot"><span class="hint">${t("rotation", { mb: s.settings.trace_file_mb, k: s.settings.trace_keep })} · <a href="#/settings/log">${t("change")}</a></span>
          <span class="hint">${t("recFolder")} <span class="mono">${RECORD_PATH}</span></span>
          ${files.length ? html`<button type="button" class="btn btn-d" @click=${() => this._delete(files, narrowed ? "recDeleteShownAsk" : id ? "recDeleteOwnAsk" : "recDeleteAllAsk", { all: true })}>${t(narrowed ? "recDeleteShown" : "recDeleteAll")}</button>` : ""}</div>
      </section>`;
  }
}
