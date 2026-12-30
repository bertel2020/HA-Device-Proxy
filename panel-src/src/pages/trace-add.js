import { css, html } from "lit";
import { api } from "../api.js";
import { Page } from "../app.js";
import { t } from "../i18n.js";
import { fmtBytes, focused, icon, trapTab } from "../ui.js";

const MAX = 8 * 1024 * 1024; // as the app takes it (uploads.py)
let replayWanted = "";

/** Whether the view of this file is to open with "play back as a device", asked once. */
export function takeReplayWish(file) {
  const wanted = replayWanted === file;
  if (wanted) replayWanted = "";
  return wanted;
}

/** "Add a recording" as a dialog over any page: choose a file, the app checks and keeps it. */
export class TraceAddDialog extends Page {
  static properties = { state: { attribute: false }, start: { attribute: false }, file: { state: true }, result: { state: true }, error: { state: true }, busy: { state: true } };

  static styles = [...Page.styles, css`
    .back { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: flex-start; justify-content: center; z-index: 20; padding: 24px 16px; overflow-y: auto; }
    .box { background: var(--surface); border-radius: 16px; padding: 22px; max-width: 520px; width: 100%; height: max-content; display: flex; flex-direction: column; gap: 16px; }
    .box p { margin: 0; }
    .drop { border: 2px dashed var(--input-line); border-radius: 16px; padding: 28px 16px; display: flex; flex-direction: column; align-items: center; gap: 12px; text-align: center; background: var(--surface-2); }
    .drop.over { border-color: var(--accent); background: var(--accent-soft); }
    label.btn:focus-within { outline: 3px solid var(--focus); outline-offset: 2px; }
    .name { overflow-wrap: anywhere; }
    .end { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
  `];

  firstUpdated() {
    this._before = focused(); // gets the focus back when the dialog closes
    this.renderRoot.querySelector(".box").focus();
    if (this.start) this._file(this.start);
  }

  updated(changed) {
    if (!["result", "error", "busy"].some((k) => changed.has(k))) return;
    const box = this.renderRoot.querySelector(".box");
    if (!box.matches(":focus-within, :focus")) box.focus();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._before?.focus?.();
  }

  _close() { this.dispatchEvent(new CustomEvent("dp-trace-add-close", { bubbles: true, composed: true })); }

  async _file(file) {
    if (!file || this.busy) return;
    this.file = file;
    this.error = null;
    this.result = null;
    if (file.size > MAX) { this.error = { text: t("taErr_size") }; return; }
    this.busy = true;
    try {
      this.result = await api(`api/traces/add?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      this.refresh();
    } catch (err) {
      const why = err.data?.details;
      const text = why?.reason ? t(`taErr_${why.reason}`, { n: why.line }) : err.status === 413 ? t("taErr_size") : err.message;
      this.error = { text, reason: why?.reason };
    } finally {
      this.busy = false;
    }
  }

  _view(replay) {
    if (replay) replayWanted = this.result.name;
    location.hash = `#/trace/-/${encodeURIComponent(this.result.name)}`;
    this._close();
  }

  _toImport() {
    this._close();
    this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true }));
  }

  _choose() {
    return html`<p class="hint">${t("taSub")}</p>
      <div class="drop" @dragover=${(e) => { e.preventDefault(); e.currentTarget.classList.add("over"); }}
        @dragleave=${(e) => e.currentTarget.classList.remove("over")}
        @drop=${(e) => { e.preventDefault(); e.currentTarget.classList.remove("over"); this._file(e.dataTransfer.files[0]); }}>
        ${icon("upload", 32)}<span>${t("taDrop")}</span>
        <label class="btn btn-p">${t("chooseFile")}<input type="file" class="sr" @change=${(e) => { this._file(e.target.files[0]); e.target.value = ""; }}></label>
      </div>
      <p class="hint">${t("taLimit")}</p>`;
  }

  _done() {
    const r = this.result, m = r.modbus;
    return html`<div class="note ok" role="status"><b>${t("taDone")}</b>
        <div class="name mono">${r.name}</div>
        ${m ? html`<div>${t("taModbus", { n: m.requests, u: m.units.join(", "), s: m.silent })}</div>` : ""}</div>
      <div class="end"><button class="btn btn-g" @click=${this._close}>${t("close")}</button>
        <button class="btn ${m ? "btn-s" : "btn-p"}" @click=${() => this._view(false)}>${t("taView")}</button>
        ${m ? html`<button class="btn btn-p" @click=${() => this._view(true)}>${t("rpTitle")}</button>` : ""}</div>`;
  }

  render() {
    return html`<div class="back" @keydown=${(e) => { if (e.key === "Escape") this._close(); else trapTab(e, this.renderRoot.querySelector(".box")); }}>
      <div class="box" role="dialog" aria-modal="true" aria-labelledby="t-add" tabindex="-1">
        <div class="row"><h2 id="t-add" style="margin:0">${t("taTitle")}</h2>
          <button class="btn btn-g" aria-label=${t("close")} @click=${this._close}>${icon("x")}</button></div>
        ${this.file && (this.busy || this.error) ? html`<p class="name mono">${this.file.name} · ${fmtBytes(this.file.size)}</p>` : ""}
        ${this.busy ? html`<p role="status">${t("taChecking")}</p>` : this.result ? this._done() : this._choose()}
        ${this.error ? html`<div class="note bad" role="alert">${this.error.text} ${t("taNothing")}</div>
          ${this.error.reason === "connections" ? html`<div class="end"><button class="btn btn-s" @click=${this._toImport}>${t("importTitle")}</button></div>` : ""}` : ""}
      </div></div>`;
  }
}
