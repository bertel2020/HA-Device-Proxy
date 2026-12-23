// All recorded files. Reading along live and switching the recording on is in the connection,
// on its "Live and recording" tab.
import { css, html, nothing } from "lit";
import { Page } from "../app.js";
import { FIRST_DIR, arrangeFiles } from "../file-list.js";
import { t } from "../i18n.js";
import { RECORD_PATH, fileActions, fileChips, fileStyles, writingFiles } from "../record.js";
import { searchField, sortHead, sortPick, tableStyles } from "../table-tools.js";
import { fmtBytes, fmtTime } from "../ui.js";

export class TracePage extends Page {
  static properties = { state: { attribute: false }, only: { state: true }, query: { state: true }, sort: { state: true } };
  static COLUMNS = [["name", "fileTh"], ["connection", "connTh"], ["modified", "changedTh"], ["size", "sizeTh"]];

  static styles = [...Page.styles, fileStyles, tableStyles, css`
    .filters { margin-bottom: 14px; }
    .files { table-layout: auto; }
    .files td { vertical-align: middle; padding: 5px 8px; }
    .files .fname { font-size: calc(13px * var(--fs, 1)); overflow-wrap: anywhere; }
    .files .chip { margin-left: 8px; }
  `];

  constructor() {
    super();
    this.only = "";
    this.query = "";
    this.sort = { key: "modified", dir: -1 };
  }

  get _columns() { return TracePage.COLUMNS.map(([key, label]) => ({ key, label: t(label), dir: FIRST_DIR[key], num: key === "size" })); }

  _table(files, writing) {
    const name = (id) => this.connection(id)?.name;
    return html`<div class="scroll"><table class="files sorted cards wide"><thead><tr>${sortHead(this._columns, this.sort, (sort) => { this.sort = sort; })}<th><span class="sr">${t("delete")}</span></th></tr></thead>
      <tbody>${files.map((f) => html`<tr><td class="mono fname">${f.name}</td>
        <td data-l=${t("connTh")}>${name(f.connection) ? html`<a href="#/connection/${f.connection}/live">${name(f.connection)}</a>` : html`<span class="hint">${t("noConnection")}</span>`}${fileChips(f, writing)}</td>
        <td data-l=${t("changedTh")}>${fmtTime(f.modified)}</td><td data-l=${t("sizeTh")} style="text-align:right">${fmtBytes(f.size)}</td>
        <td>${fileActions(this, f)}</td></tr>`)}</tbody></table></div>`;
  }

  render() {
    const s = this.state;
    const all = s.trace_files;
    const known = s.connections.filter((c) => all.some((f) => f.connection === c.id));
    const orphans = all.some((f) => !this.connection(f.connection));
    // a connection or its last file can go while it is chosen: then all again
    const only = known.some((c) => c.id === this.only) || (this.only === "-" && orphans) ? this.only : "";
    const chosen = only ? all.filter((f) => (only === "-" ? !this.connection(f.connection) : f.connection === only)) : all;
    const files = arrangeFiles(chosen, { query: this.query, ...this.sort }, (id) => this.connection(id)?.name);
    const filtered = this.query.trim() && !files.length;
    const writing = writingFiles(s);
    const now = files.filter((f) => writing.has(f.name)), done = files.filter((f) => !writing.has(f.name));
    return html`
      <div class="head"><div><h1>${t("traceTitle")}</h1><p class="sub">${t("traceSub")}</p></div></div>
      <div class="listbox"><div class="filters">
      <label class="fld"><span class="lbl">${t("connTh")}</span>
        <select class="inp" @change=${(e) => { this.only = e.target.value; }}>
          <option value="" .selected=${!only}>${t("recAllConns")}</option>
          ${known.map((c) => html`<option value=${c.id} .selected=${only === c.id}>${c.name}</option>`)}
          ${orphans ? html`<option value="-" .selected=${only === "-"}>${t("noConnection")}</option>` : ""}</select></label>
      ${searchField(this.query, t("recSearchPh"), (q) => { this.query = q; })}
      ${sortPick(this._columns, this.sort, (sort) => { this.sort = sort; })}
      </div>
      </div>
      <div class="stack">
        <section class="card" aria-labelledby="t-now">
          <div class="row"><h2 id="t-now">${t("recNow")}${now.length ? ` · ${now.length}` : ""}</h2>
            <span class="hint">${t("rotation", { mb: s.settings.trace_file_mb, k: s.settings.trace_keep })} · <a href="#/settings/log">${t("change")}</a></span></div>
          ${now.length ? this._table(now, writing) : html`<p class="hint" style="margin:0">${t(filtered ? "recNoMatch" : "recNowNone")}</p>`}
        </section>
        <section class="card" aria-labelledby="t-done">
          <h2 id="t-done">${t("recDone")}</h2>
          ${done.length ? this._table(done, writing) : html`<p class="hint" style="margin:0">${t(filtered ? "recNoMatch" : all.length ? "recDoneNone" : "noFiles")}</p>`}
        </section>
        <p class="hint mono" style="margin:0;overflow-wrap:anywhere">${RECORD_PATH}</p>
      </div>`;
  }
}
