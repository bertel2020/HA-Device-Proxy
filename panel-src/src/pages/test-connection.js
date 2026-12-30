// "Create test connection": a Modbus recording becomes a connection of its own.
import { css, html } from "lit";
import { api } from "../api.js";
import { Page } from "../app.js";
import { freeName } from "../file-list.js";
import { fieldError, t } from "../i18n.js";
import { focused, icon, switchRow, trapTab, testDeviceName } from "../ui.js";

/** The first port from 1502 on that no connection has. */
export function freePort(connections) {
  const used = new Set(connections.flatMap((c) => [c.port, c.http_port]));
  let port = 1502;
  while (used.has(port)) port += 1;
  return port;
}

export class TestCreateDialog extends Page {
  static properties = { state: { attribute: false }, file: {}, name: { state: true }, port: { state: true }, faults: { state: true }, entities: { state: true }, errors: { state: true }, busy: { state: true } };

  static styles = [...Page.styles, css`
    .back { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: flex-start; justify-content: center; z-index: 20; padding: 24px 16px; overflow-y: auto; }
    .box { background: var(--surface); border-radius: 16px; padding: 22px; max-width: 520px; width: 100%; height: max-content; display: flex; flex-direction: column; gap: 16px; }
    .box p { margin: 0; }
    .check { display: flex; align-items: center; gap: 8px; min-height: 44px; cursor: pointer; }
    .end { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
    .file { overflow-wrap: anywhere; }
  `];

  constructor() {
    super();
    this.faults = true;
    this.entities = false;
    this.errors = [];
  }

  willUpdate() {
    if (this.port === undefined && this.state) this.port = freePort(this.state.connections);
    if (this.name === undefined && this.state) {
      const owner = this.state.trace_files.find((f) => f.name === this.file)?.connection;
      const from = this.connection(owner)?.name || this.file.replace(/^import-/, "").replace(/(-capture|-incident)?-\d{8}-\d{6}(-\d+)?\.[a-z]+.*$/, "");
      this.name = freeName(`Test: ${from.replace(/^Test: /, "")}`.slice(0, 64), this.state.connections.map((c) => c.name));
    }
  }

  firstUpdated() {
    this._before = focused(); // gets the focus back when the dialog closes
    this.renderRoot.querySelector(".box").focus();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._before?.focus?.();
  }

  _close() { this.dispatchEvent(new CustomEvent("dp-test-close", { bubbles: true, composed: true })); }

  async _create(e) {
    e.preventDefault();
    if (this.busy) return;
    this.busy = true;
    this.errors = [];
    try {
      const made = await api(`api/trace/${encodeURIComponent(this.file)}/connection`, { method: "POST",
        body: { name: this.name.trim(), port: this.port, faults: this.faults, test_entities: this.entities } });
      if (made.not_recorded.length) this.toast(t("tcNotRecorded", { lines: made.not_recorded.join(", ") }));
      this.refresh();
      location.hash = `#/connection/${made.id}`;
      this._close();
    } catch (err) {
      const fields = Object.values(err.data?.errors || {});
      this.errors = fields.length ? fields.map(fieldError) : [fieldError(err.message)];
    } finally {
      this.busy = false;
    }
  }

  render() {
    const mqtt = this.state.settings.mqtt_enabled && this.state.mqtt.connected;
    return html`<div class="back" @keydown=${(e) => { if (e.key === "Escape") this._close(); else trapTab(e, this.renderRoot.querySelector(".box")); }}>
      <form class="box" role="dialog" aria-modal="true" aria-labelledby="t-test" tabindex="-1" @submit=${this._create} novalidate>
        <div class="row"><h2 id="t-test" style="margin:0">${t("tcCreate")}</h2>
          <button type="button" class="btn btn-g" aria-label=${t("close")} @click=${this._close}>${icon("x")}</button></div>
        <p class="hint file">${t("tcSource", { file: this.file })}</p>
        <label class="fld"><span class="lbl">${t("name")}</span><input class="inp" maxlength="64" .value=${this.name} @input=${(e) => { this.name = e.target.value; }}></label>
        <label class="fld"><span class="lbl">${t("rpPort")}</span><input class="inp" type="number" min="1" max="65535" .value=${String(this.port)} @input=${(e) => { this.port = Number(e.target.value); }}></label>
        <label class="check"><input type="checkbox" .checked=${this.faults} @change=${(e) => { this.faults = e.target.checked; }}> ${t("rpFaults")}</label>
        <div class="rows">${switchRow({ label: t("tcEntities"), hint: mqtt ? `${t("tcEntitiesHint")} ${t("tcEntitiesUse")}` : t("tcEntitiesNoMqtt"),
          checked: this.entities, disabled: !mqtt, onChange: (v) => { this.entities = v; } })}</div>
        <div class="note info">${this.entities ? t("tcAwayEntities", { name: testDeviceName(this.name.trim()) }) : t("tcAway")} ${t("tcWarn")}</div>
        ${this.errors.length ? html`<div class="note bad" role="alert">${this.errors.map((x) => html`<div>${x}</div>`)}</div>` : ""}
        <div class="end"><button type="button" class="btn btn-g" @click=${this._close}>${t("cancel")}</button>
          <button class="btn btn-p" ?disabled=${this.busy}>${t("tcCreate")}</button></div>
      </form></div>`;
  }
}
