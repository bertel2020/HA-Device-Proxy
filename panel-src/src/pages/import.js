import { css, html } from "lit";
import { api } from "../api.js";
import { Page } from "../app.js";
import { noteText, t, tn } from "../i18n.js";
import { clientLimit, confirmDialog, effectsOf, fmtSerial, focused, icon, modbusTarget, radioKeys, radioTab, trapTab, withEffects } from "../ui.js";

const RECORDED = /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (RX|TX) /m; // a line of a recording

/** A missing device that also has an unstable name is one note, not two. */
const joinNotes = (notes) => notes.flatMap((n) => {
  if (n.code === "device_unstable" && notes.some((m) => m.code === "device_missing" && m.device === n.device)) return [];
  return n.code === "device_missing" && notes.some((m) => m.code === "device_unstable" && m.device === n.device)
    ? [{ ...n, code: "device_missing_unstable" }] : [n];
});

/** The import as a dialog over any page: choose a file, check the preview, done. */
export class ImportDialog extends Page {
  static properties = {
    state: { attribute: false }, text: { state: true }, preview: { state: true }, replaceAll: { state: true },
    take: { state: true }, choice: { state: true }, done: { state: true }, recording: { state: true }, error: { state: true }, busy: { state: true },
  };

  static styles = [...Page.styles, css`
    .back { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: flex-start; justify-content: center; z-index: 20; padding: 24px 16px; overflow-y: auto; }
    .box { background: var(--surface); border-radius: 16px; padding: 22px; max-width: 760px; width: 100%; display: flex; flex-direction: column; gap: 16px; }
    .box > section.card { border: 0; padding: 0; box-shadow: none; background: none; }
    .steps { list-style: none; margin: 0 0 20px; padding: 0; display: flex; flex-wrap: wrap; gap: 8px; }
    .steps li { display: flex; align-items: center; gap: 8px; min-height: 36px; padding: 0 14px 0 6px; border-radius: 18px; font-weight: 500;
      background: var(--surface); border: 1px solid var(--line); color: var(--muted); }
    .steps li.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-hover); }
    .steps li.past { color: var(--accent-hover); }
    .num { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50%; font-size: max(10.5px, calc(12px * var(--fs, 1))); background: var(--line); color: var(--muted); }
    .on .num, .past .num { background: var(--accent); color: var(--on-accent); }
    .drop { border: 2px dashed var(--input-line); border-radius: 16px; padding: 32px 20px; display: flex; flex-direction: column; align-items: center; gap: 12px; text-align: center; background: var(--surface-2); }
    .drop.over { border-color: var(--accent); background: var(--accent-soft); }
    .formats p { margin: 6px 0 0; }
    .imp { min-width: 680px; }
    .imp td.nm { min-width: 130px; }
    .imp td.dev { font-size: max(10.5px, calc(12px * var(--fs, 1))); overflow-wrap: break-word; min-width: 120px; max-width: 200px; }
    .allt { display: none; }
    @media (max-width: 640px) {
      .steps { flex-wrap: nowrap; margin-bottom: 14px; }
      .steps li:not(.on) .stl { display: none; }
      .steps li:not(.on) { padding-right: 6px; }
      .imp { min-width: 0; }
      .imp, .imp thead, .imp tbody, .imp thead tr { display: block; }
      .imp thead th:not(:first-child) { display: none; }
      .imp thead th { display: block; border: 0; padding: 0 0 8px; }
      .allt { display: inline; margin-left: 8px; font-weight: 400; }
      .imp .all { display: flex; align-items: center; }
      .imp tbody tr { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: 4px 8px; border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; margin-bottom: 10px; }
      .imp td { display: block; border: 0; padding: 0; }
      .imp td:not(:first-child) { grid-column: 2; }
      .imp td.nm, .imp td.dev { min-width: 0; max-width: none; }
      .imp td[data-l]::before { content: attr(data-l) ": "; color: var(--muted); font-family: system-ui, sans-serif; }
      .imp .chip { white-space: normal; height: auto; min-height: 24px; padding-block: 3px; border-radius: 14px; }
      .imp td[data-l]:empty { display: none; }
    }
    /* the room below the dialog is its own margin: with a padding of the scrolling box the sticky
       buttons would stand that much higher, and the list would show through below them */
    .back { padding-bottom: 0; }
    .box { margin-bottom: 24px; flex: none; height: max-content; }
    label.btn:focus-within { outline: 3px solid var(--focus); outline-offset: 2px; }
    .foot { position: sticky; bottom: 0; z-index: 1; background: var(--surface); border-top: 1px solid var(--line-2); padding: 14px 0 6px; }
    .gone { background: var(--warn-soft); color: var(--warn); border: 1px solid var(--warn-line); border-radius: var(--control-radius); padding: 10px 12px; font-size: calc(13px * var(--fs, 1)); }
    .sum { display: flex; gap: 10px; flex-wrap: wrap; }
    .sum div { flex: 1; min-width: 100px; background: var(--surface-2); border-radius: 12px; padding: 10px 14px; display: flex; flex-direction: column; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .sum b { font-size: calc(var(--num-l) * var(--fs, 1)); font-weight: 500; color: var(--text, inherit); }
    td .notes { margin: 6px 0 0; padding-left: 16px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
  `];

  constructor() {
    super();
    this.text = "";
    this.replaceAll = false;
    this.take = new Set();
    this.choice = {};
  }

  async _file(file) {
    if (!file) return;
    this.recording = null;
    this.error = "";
    // the preview takes 1 MB: a larger recording is told by its beginning
    // a little less: in the request every line end takes two bytes
    if (file.size > 900_000 && RECORDED.test(await file.slice(0, 65536).text())) {
      this.text = "";
      this._chosen = null;
      this.recording = file;
      return;
    }
    this._chosen = file;
    this.text = await file.text();
    this._preview();
  }

  _toRecordings() {
    const file = this.recording;
    this._close();
    this.dispatchEvent(new CustomEvent("dp-trace-add-open", { bubbles: true, composed: true, detail: { file } }));
  }

  async _preview() {
    this.error = "";
    try {
      const preview = await api("api/import/preview", { method: "POST", body: { text: this.text } });
      if (!preview.items.length) {
        if (preview.notes.some((n) => n.code === "recording")) {
          this.recording = this._chosen ?? new File([this.text], "recording.log");
          return;
        }
        this.error = [t("importNone"), ...preview.notes.filter((n) => n.code !== "no_connections").map(noteText)].join(" ");
        return;
      }
      this.preview = preview;
      this.take = new Set(this.preview.items.filter((i) => i.connection && !Object.keys(i.conflicts).length).map((i) => i.alias));
      this.choice = Object.fromEntries(this.preview.items.filter((i) => Object.keys(i.conflicts).length).map((i) => [i.alias, "skip"]));
    } catch (err) {
      this.error = err.data?.note ? noteText(err.data.note) : err.message;
    }
  }

  async _apply() {
    if (this._applying) return;  // a double click: one import, not two
    this._applying = true;
    try { await this._import(); } finally { this._applying = false; }
  }

  async _import() {
    const take = this.preview.items.filter((i) => this._taken(i)).map((i) => i.alias);
    const replaced = this.replaceAll ? this.state.connections.length : take.filter((a) => this.choice[a] === "replace").length;
    const effects = await effectsOf("api/import/effects", { text: this.text, replace_all: this.replaceAll, take, on_conflict: this.choice });
    if ((replaced || effects) && !(await confirmDialog(this, withEffects(replaced ? tn("importReplaceConfirm", replaced, { n: replaced }) : t("importEffectsConfirm"), effects), replaced ? t("importReplace") : t("confirm")))) return;
    this.busy = true;
    try {
      const result = await api("api/import", { method: "POST", body: { text: this.text, replace_all: this.replaceAll, take, on_conflict: this.choice } });
      this.done = result;
      this.refresh();
    } catch (err) {
      this.toast(`${t("error")}: ${err.data?.note ? noteText(err.data.note) : err.message}`);
    } finally {
      this.busy = false;
    }
  }

  /** Whether a row is imported: with "replace all" its checkbox, otherwise a conflicting row by the choice under it. */
  _taken(item) {
    if (!item.connection) return false;
    if (this.replaceAll || !Object.keys(item.conflicts).length) return this.take.has(item.alias);
    return (this.choice[item.alias] || "skip") !== "skip";
  }

  /** Switching between merge and "replace all": a conflicting row keeps what was chosen for it, as a checkbox or as a choice. */
  _mode(replaceAll) {
    if (replaceAll === this.replaceAll) return;
    const conflicting = this.preview.items.filter((i) => i.connection && Object.keys(i.conflicts).length);
    const take = new Set(this.take), choice = { ...this.choice };
    for (const item of conflicting) {
      if (replaceAll) {
        if ((choice[item.alias] || "skip") !== "skip") take.add(item.alias);
        else take.delete(item.alias);
      } else {
        if (!take.has(item.alias)) choice[item.alias] = "skip";
        take.delete(item.alias);
      }
    }
    this.take = take;
    this.choice = choice;
    this.replaceAll = replaceAll;
  }

  _steps(step) {
    return html`<ol class="steps" aria-label=${t("importTitle")}>${["stepChoose", "stepPreview", "stepDone"].map((k, i) => html`<li class=${i === step ? "on" : i < step ? "past" : ""} aria-current=${i === step ? "step" : "false"}>
      <span class="num">${i < step ? "✓" : i + 1}</span><span class="stl">${t(k)}</span></li>`)}</ol>`;
  }

  _choose() {
    return html`<section class="card" aria-labelledby="t-file"><h2 id="t-file">${t("importChoose")}</h2>
      <div class="drop" @dragover=${(e) => { e.preventDefault(); e.currentTarget.classList.add("over"); }}
        @dragleave=${(e) => e.currentTarget.classList.remove("over")}
        @drop=${(e) => { e.preventDefault(); e.currentTarget.classList.remove("over"); this._file(e.dataTransfer.files[0]); }}>
        ${icon("upload", 40)}<b style="font-size: calc(16px * var(--fs, 1));font-weight:500">${t("importDrop")}</b>
        <label class="btn btn-p">${t("chooseFile")}<input type="file" class="sr" accept=".yaml,.yml,.conf,.json,text/plain" @change=${(e) => this._file(e.target.files[0])}></label>
      </div>
      <details class="formats fold"><summary>${t("formatsMore")}</summary><p class="hint">${t("importFormats")}</p></details>
      <label class="fld"><span class="lbl">${t("pasteHere")}</span>
        <textarea class="inp mono" rows="6" .value=${this.text} @input=${(e) => { this.text = e.target.value; this.recording = this._chosen = null; }}></textarea></label>
      ${this.error ? html`<div class="note bad" role="alert">${this.error}</div>` : ""}
      ${this.recording ? html`<div class="note warn" role="status">${t("importIsRecording")}
        <div style="margin-top:8px"><button class="btn btn-s" @click=${this._toRecordings}>${t("importToTraces")}</button></div></div>` : ""}
      <div class="row" style="justify-content:flex-end;gap:8px"><button class="btn btn-g" @click=${this._close}>${t("cancel")}</button>
        <button class="btn btn-p" ?disabled=${!this.text.trim()} @click=${this._preview}>${t("readPreview")}</button></div>
    </section>`;
  }

  _result(item) {
    if (!item.connection) return html`<span class="chip bad">${t("resNo")}</span>`;
    if (Object.keys(item.conflicts).length && !this.replaceAll) {
      const c = item.conflicts;
      const same = c.port && c.port === c.device;  // one connection holds both the port and the device
      return html`${Object.entries(c).filter(([k]) => !(same && k === "device")).map(([k, v]) => html`<div><span class="chip bad">${t(same && k === "port" ? "confl_port_device" : `confl_${k}`, { p: item.connection.port, n: v })}</span></div>`)}`;
    }
    return item.notes.length ? html`<span class="chip warn">${t("resNotes")}</span>` : html`<span class="chip ok">${t("resOk")}</span>`;
  }

  _previewView() {
    const p = this.preview;
    const takeable = p.items.filter((i) => i.connection);
    const count = takeable.filter((i) => this._taken(i)).length;
    return html`<section class="card" aria-labelledby="t-prev">
      <div class="row"><div style="display:flex;align-items:center;gap:12px">${icon("file", 28)}
        <div><h2 id="t-prev">${t(`format_${p.version}`)}</h2><span class="hint">${tn("found", p.items.length, { n: p.items.length })}</span></div></div>
        <button class="btn btn-g" @click=${() => { this.preview = null; }}>${t("otherFile")}</button></div>
      <div class="choices" role="radiogroup" aria-label=${t("importMode")} @keydown=${radioKeys}>${[[false, "merge", "mergeSub"], [true, "replaceAll", "replaceAllSub"]].map(([v, k, sub]) => html`
        <button type="button" class="choice" role="radio" aria-checked=${this.replaceAll === v ? "true" : "false"} tabindex=${radioTab(this.replaceAll === v)} @click=${() => this._mode(v)}>
          <b style="font-weight:500">${t(k)}</b><span class="hint">${t(sub)}</span></button>`)}</div>
      ${this.replaceAll && this.state.connections.length ? html`<div class="gone" role="alert"><b style="font-weight:500">${t("willGo")}</b> ${this.state.connections.map((c) => c.name).join(", ")}</div>` : ""}
      ${p.notes.length ? html`<div class="note warn"><b>${t("fileNotes")}</b>${p.notes.map((n) => html`<div>${noteText(n)}</div>`)}</div>` : ""}
      <div class="scroll"><table class="imp"><thead><tr><th><label class="all"><input type="checkbox" style="width:18px;height:18px;accent-color:var(--accent)" aria-label="${t("takeAll")}" .checked=${count > 0 && count === takeable.filter((i) => !Object.keys(i.conflicts).length || this.replaceAll).length} @change=${(e) => this._all(e.target.checked, takeable)}><span class="allt">${t("takeAll")}</span></label></th><th>${t("name")}</th><th>${t("port")}</th><th>${t("device")}</th><th>${t("result")}</th></tr></thead>
        <tbody>${p.items.map((item) => {
          const c = item.connection;
          const conflict = Object.keys(item.conflicts).length && !this.replaceAll;
          return html`<tr>
            <td>${c && !conflict ? html`<input type="checkbox" style="width:18px;height:18px;accent-color:var(--accent)" aria-label="${item.alias} ${t("take")}"
              .checked=${this.take.has(item.alias)} @change=${(e) => { const s = new Set(this.take); e.target.checked ? s.add(item.alias) : s.delete(item.alias); this.take = s; }}>` : ""}</td>
            <td class="nm"><b style="font-weight:500">${item.alias}</b>${c ? html`<div class="hint">${this._kind(c)} · ${tn("importMax", clientLimit(c), { n: clientLimit(c) })}${c.enabled ? "" : ` · ${t("importOff")}`}</div>` : ""}</td>
            <td class="mono" data-l=${t("port")}>${c ? c.port : ""}</td>
            <td class="mono dev" data-l=${t("device")}>${c ? (c.kind !== "serial" ? modbusTarget(c) : c.device) : ""}</td>
            <td>${this._result(item)}
              ${item.notes.length ? html`<ul class="notes">${joinNotes(item.notes).map((n) => html`<li>${noteText(n)}</li>`)}</ul>` : ""}
              ${conflict ? html`<label class="fld" style="margin-top:8px"><span class="hint">${t("onConflict")}</span>
                <select class="inp" style="min-height:36px" @change=${(e) => { this.choice = { ...this.choice, [item.alias]: e.target.value }; }}>
                  ${["skip", "replace", "new_port"].filter((v) => v !== "new_port" || !item.conflicts.device).map((v) => html`<option value=${v} .selected=${this.choice[item.alias] === v}>${t(`c_${v}`)}</option>`)}
                </select></label>` : ""}
            </td></tr>`;
        })}</tbody></table></div>
      <div class="row foot">
        <span class="hint" style="font-size: calc(13px * var(--fs, 1))">${t("selected", { n: count, m: p.items.length })}</span>
        <div style="display:flex;gap:8px"><button class="btn btn-g" @click=${this._close}>${t("cancel")}</button>
          <button class="btn btn-p" ?disabled=${!count || this.busy} @click=${this._apply}>${t("apply", { n: count })}</button></div>
      </div></section>`;
  }

  _all(on, takeable) {
    this.take = new Set(on ? takeable.filter((i) => !Object.keys(i.conflicts).length || this.replaceAll).map((i) => i.alias) : []);
  }

  _kind(c) {
    if (c.kind === "modbus") return t(`link_${c.link}`);
    if (c.kind === "enocean") return `${c.esp_protocol.toUpperCase()} · ${t(`eolink_${c.link}`)}`;
    if (c.kind === "onewire") return "owserver";
    if (c.kind === "tcp") return c.tcp_decode === "http" ? "HTTP" : "TCP";
    return `${fmtSerial(c)} · ${c.mode === "raw" ? t("modeRaw") : c.mode === "rfc2217" ? "RFC 2217" : c.mode}`;
  }

  _done() {
    const n = (kind) => this.done.changes.filter((c) => c.connection && c.change === kind).length;
    const added = n("added"), changed = n("changed"), removed = n("removed");
    const skipped = Math.max(0, this.preview.items.length - added - changed);
    const taken = new Set(this.done.changes.filter((c) => c.connection && c.change !== "removed").map((c) => c.connection));
    const off = this.preview.items.filter((i) => i.connection && !i.connection.enabled && taken.has(i.connection.name)).map((i) => i.connection.name);
    return html`<section class="card"><h2>${t("doneHead")}</h2>
      <div class="sum">${[["added", added], ["changed", changed], ...(removed ? [["removed", removed]] : []), ["skipped", skipped]].map(([k, v]) => html`<div><b>${v}</b>${t(`sum_${k}`)}</div>`)}</div>
      ${off.length ? html`<p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("doneOff", { n: off.join(", ") })}</p>` : ""}
      <p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("doneText")}</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn btn-p" href="#/connections" @click=${this._close}>${t("toConnections")}</a><a class="btn btn-s" href="#/settings/hist" @click=${this._close}>${t("sHistory")}</a></div></section>`;
  }

  _close() {
    this.dispatchEvent(new CustomEvent("dp-import-close", { bubbles: true, composed: true }));
  }

  firstUpdated() {
    this._before = focused();  // gets the focus back when the dialog closes
    this.renderRoot.querySelector(".box").focus();
  }

  /** A new step, or a button that was busy, leaves the focus on the page, where neither Esc nor
   *  the Tab trap reaches: back to the dialog. */
  updated(changed) {
    if (!["preview", "done", "busy"].some((k) => changed.has(k))) return;
    const box = this.renderRoot.querySelector(".box");
    if (!this.busy && !box.matches(":focus-within, :focus")) box.focus();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._before?.focus?.();
  }

  render() {
    const step = this.done ? 2 : this.preview ? 1 : 0;
    return html`<div class="back" @keydown=${(e) => { if (e.key === "Escape") this._close(); else trapTab(e, this.renderRoot.querySelector(".box")); }}>
      <div class="box" role="dialog" aria-modal="true" aria-labelledby="t-imp" tabindex="-1">
        <div class="row"><h2 id="t-imp" style="margin:0">${t("importTitle")}</h2>
          <button class="btn btn-g" aria-label=${t("close")} @click=${this._close}>${icon("x")}</button></div>
        ${this._steps(step)}
        ${this.done ? this._done()
          : this.preview ? this._previewView() : this._choose()}
      </div></div>`;
  }
}
