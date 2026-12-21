import { css, html } from "lit";
import { api, saveConnection } from "../api.js";
import { Page } from "../app.js";
import { DEFAULTS as ENOCEAN, HA_ONLY, MODELS, TEMPLATES as EO_TEMPLATES } from "../enocean.js";
import { fieldError, retriesText, t, tn } from "../i18n.js";
import { PROFILES } from "../modbus.js";
import { DEFAULTS as ONEWIRE, LINK_PORT, OWSERVER_PORT } from "../onewire.js";
import { deviceName, uniqueName } from "../names.js";
import { pickDevice, usbKind } from "../usb.js";
import { confirmDialog, effectsText, icon, navigate, proxyTarget, settingRow, skeleton, switchRow, toggle, wholeNumber } from "../ui.js";

const DEFAULTS = {
  name: "", device: "", port: 3333, enabled: true, template: "generic", baud: 9600, data_bits: 8, parity: "n", stop_bits: 1,
  mode: "raw", max_clients: 1, local: true, rtscts: false, xonxoff: false, hangup_when_done: false, nobreak: false, dtr: "", rts: "",
  rs485: "", low_latency: false, timeout: 0, kickolduser: false, chardelay: true, remaddr: "", banner: "", openstr: "", closestr: "",
  connector_retry_time: 0, nodelay: false, bind: "", extra: [], keep_open: false, stuck_disconnect: false, meter_entities: false, trace: "off",
  incident: false, incident_pre_s: 30, incident_post_s: 10, incident_triggers: "",
  notify_missing: true, notify_no_client: false, silence_minutes: 0, silence_restart: "", power_switch: "", kind: "serial", source: "device",
  link: "tcp", host: "", host_port: 502, request_timeout_ms: 3000, connect_delay_ms: 0, retries: 1, request_gap_ms: 0,
  write_access: "all", write_clients: "", write_registers: "", write_rules: "", listen_max_age_s: 60, cache_ms: 0, register_entities: "", entity_seconds: 30, unit_map: "", unit_routes: "", device_connections: 1, probe_seconds: 0, probe_unit: 1, probe_function: 3, probe_address: 0,
  esp_protocol: "esp2", model: "", send_gap_ms: 10, replay_size: 1000, replay_max_age_s: 900, replay_persist: false,
  fallback: "", fallback_trigger: "probe", fallback_return: "auto", fallback_listen: false, fallback_probe_s: 10, fallback_misses: 3, fallback_stable_s: 60,
  owserver_cache_s: 15, link_protocol: "link", http_port: 0, tcp_decode: "",
};
// new Modbus connections: only Home Assistant (127.0.0.1) and the other apps may write,
// as the app does for one that names nobody (MODBUS_WRITE_CLIENTS in model.py)
const MODBUS = { kind: "modbus", template: "modbus", link: "tcp", max_clients: 10, mode: "raw", keep_open: false, stuck_disconnect: false, silence_minutes: 0, silence_restart: "",
  write_access: "listed", write_clients: "127.0.0.1, 172.30.32.0/23" };

// a TCP forwarder: a device in the network, read as HTTP by default (the usual case)
const TCP = { kind: "tcp", template: "tcp", link: "tcp", tcp_decode: "http", host_port: 80, request_timeout_ms: 10000, max_clients: 10, mode: "raw",
  keep_open: false, stuck_disconnect: false, silence_minutes: 0, silence_restart: "" };

const LINKS = ["tcp", "rtu", "rtu_tcp", "rtu_listen"];
/** How many of these settings differ from the default (the head of a folded section). */
const changedCount = (d, keys) => keys.filter((k) => JSON.stringify(d[k] ?? "") !== JSON.stringify(DEFAULTS[k] ?? "")).length;
const onBus = (d) => d.link === "rtu" || d.link === "rtu_listen"; // a serial adapter of this host
// Z-Wave and Zigbee sticks have no login and take commands: by default only Home Assistant and the other apps
// (ZWAVE_CLIENTS in model.py, for one that names nobody)
const ZWAVE_CLIENTS = "127.0.0.1, 172.30.32.0/23";
const STICKS = ["zwave", "zigbee"]; // templates with an adapter kind of their own (usb.js)
const TEMPLATES = {
  ehz_sml: { baud: 9600, data_bits: 8, parity: "n", stop_bits: 1, max_clients: 5, chardelay: true, nodelay: false, meter_entities: true },
  ehz_d0: { baud: 9600, data_bits: 7, parity: "e", stop_bits: 1, max_clients: 5, chardelay: true, nodelay: false, meter_entities: true },
  zwave: { baud: 115200, data_bits: 8, parity: "n", stop_bits: 1, max_clients: 2, chardelay: false, nodelay: true, remaddr: ZWAVE_CLIENTS, meter_entities: false },
  // one client: a Zigbee network has one coordinator program, a second one would disturb it
  zigbee: { baud: 115200, data_bits: 8, parity: "n", stop_bits: 1, max_clients: 1, chardelay: false, nodelay: true, remaddr: ZWAVE_CLIENTS, meter_entities: false },
  generic: { baud: 9600, data_bits: 8, parity: "n", stop_bits: 1, max_clients: 1, chardelay: true, nodelay: false, meter_entities: false },
};
const BAUDS = [300, 1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600];
const MODBUS_ADVANCED = ["kickolduser", "low_latency"];
// Modbus: what is folded into "Erweitert" and counts when it differs from the default
const MODBUS_TUNING = ["register_entities", "connect_delay_ms", "request_gap_ms", "cache_ms", "device_connections", "probe_seconds", "unit_map", "unit_routes", "timeout", "kickolduser", "low_latency"];
const ENOCEAN_ADVANCED = ["kickolduser", "low_latency"];
const ONEWIRE_ADVANCED = []; // only the idle time and the trace, counted below
const ENOCEAN_BAUDS = [9600, 19200, 57600, 115200];
const BUS_GATEWAYS = ["fam14", "fgw14_usb"]; // on the RS485 bus of the series 14, not radio only
const ADVANCED = ["rtscts", "xonxoff", "hangup_when_done", "nobreak", "low_latency", "kickolduser", "nodelay", "keep_open"];

const extraText = (pairs) => pairs.map(([k, v]) => `${k}: ${v}`).join("\n");
const parseExtra = (text) => text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
  const i = l.indexOf(":");
  return i < 0 ? [l, ""] : [l.slice(0, i).trim(), l.slice(i + 1).trim()];
});
const fieldErrors = (errors) => Object.fromEntries(Object.entries(errors || {}).map(([k, v]) => [k.replace(/^connections\.\d+\./, ""), v]));

export class EditPage extends Page {
  static properties = {
    switches: { state: true }, state: { attribute: false }, connectionId: {},
    draft: { state: true }, errors: { state: true }, yaml: { state: true }, advanced: { state: true },
    otherDevice: { state: true }, replayOpen: { state: true }, fbOpen: { state: true }, yamlOpen: { state: true }, tplOpen: { state: true }, saving: { state: true }, effects: { state: true }, extraRaw: { state: true }, touched: { state: true }, warnings: { state: true },

  };

  static styles = [...Page.styles, css`
    form { display: contents; }
    .grid2 { align-items: start; }
    .fld { justify-content: flex-start; }
    /* fields side by side share the rows: label, field, hint; a label on two lines does not push its field below the others */
    .grid2 > .fld:not(:has(> :nth-child(4))) { display: grid; grid-row: span 3; grid-template-rows: subgrid; grid-template-columns: minmax(0, 1fr); row-gap: 6px; align-content: start; }
    .grid2 > .fld > .lbl { align-self: end; }
    .fx { display: flex; flex-direction: column; gap: 4px; }
    .fx:empty { display: none; }
    .errlist ul { margin: 6px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; }
    .tofield { all: unset; cursor: pointer; font-weight: 500; text-decoration: underline; text-underline-offset: 2px; }
    .tofield:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; border-radius: 4px; }
    .grp { display: flex; flex-direction: column; gap: 10px; border-top: 1px solid var(--line-2); padding-top: 16px; margin-top: 6px; }
    .grp h3 { margin: 0; font-size: calc(14px * var(--fs, 1)); font-weight: 500; }
    .grp p { margin: 0; }
    .grp p + .grid2 { margin-top: 6px; }
    .fold { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    fieldset { border: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
    legend { padding: 0; margin-bottom: 8px; font-size: calc(13px * var(--fs, 1)); font-weight: 500; }
    .opts { display: flex; flex-direction: column; container-type: inline-size; }
    .toggle-head { display: flex; align-items: center; justify-content: space-between; width: 100%; background: none; border: none; padding: 0;
      min-height: 44px; cursor: pointer; font: inherit; color: inherit; text-align: left; }
    .toggle-head .chip::after, .arrow::after { content: "›"; font-size: calc(18px * var(--fs, 1)); line-height: 1; margin-left: 2px; transition: transform .15s; }
    .toggle-head[aria-expanded="true"] .chip::after, .arrow[aria-expanded="true"]::after { transform: rotate(90deg); }
    .flow { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 6px 24px; }
    .flow li { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border-radius: 12px; background: var(--surface-2); }
    .flow li { position: relative; }
    .flow li + li::before { content: "→"; color: var(--muted); position: absolute; left: -19px; top: 50%; transform: translateY(-50%); }
    @media (max-width: 700px) { .flow { row-gap: 24px; } .flow li + li::before { content: "↓"; left: 50%; top: -17px; transform: translateX(-50%); } }
    .actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; position: sticky; bottom: var(--nav-b, 0px); z-index: 5;
      background: var(--surface); border: 1px solid var(--line); border-radius: 16px; padding: 10px 16px; box-shadow: 0 -6px 16px -8px var(--shadow-c); }
    .actions .hint { display: flex; align-items: center; gap: 8px; flex: 1 1 240px; justify-content: flex-end; }
    /* phones: the buttons in one row, so the form keeps the screen; above them text only where it tells something
       (not saved, what saving does), not the general hint; what saving does already says that it is not saved */
    @media (max-width: 600px) {
      .actions { gap: 6px 4px; padding: 8px 10px; }
      .actions .btn { padding: 0 6px; }
      .actions .btn-p { padding: 0 12px; }
      .actions .hint.quiet { display: none; }
      .actions .hint, .actions .chip { order: -1; flex: 1 1 100%; justify-content: flex-start; }
      .actions .chip { min-height: 0; padding: 0; background: none; }
      .actions:has(.hint:not(.quiet)) .chip { display: none; }
    }
  `];

  connectedCallback() {
    super.connectedCallback();
    this._leave = (e) => { if (this._dirty()) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", this._leave);
    api("api/ha/switches").then((list) => { this.switches = list; }).catch(() => { this.switches = []; });
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("beforeunload", this._leave);
  }

  /** Has the form been changed since it was loaded? */
  _dirty() { return !!this.draft && JSON.stringify(this.draft) !== this._orig; }

  /** The frame leaves the page after asking: the changes are given up. */
  discard() { this._orig = JSON.stringify(this.draft); }

  async _cancel(e, href) {
    if (!this._dirty()) return;
    e.preventDefault();
    if (await confirmDialog(this, t("discardConfirm"), t("discard"))) { this._orig = JSON.stringify(this.draft); navigate(href); }
  }

  willUpdate(changed) {
    if (changed.has("connectionId") || (this.draft === undefined && this.state)) this._load();
  }

  _load() {
    const existing = this.connection(this.connectionId);
    if (existing) {
      const draft = {};
      for (const key of [...Object.keys(DEFAULTS), "id"]) draft[key] = existing[key];
      this.draft = draft;
    } else {
      this.draft = { ...DEFAULTS, ...this._fresh("serial") };
    }
    this.extraRaw = extraText(this.draft.extra);
    this.otherDevice = !!this.draft.device && !this.state.devices.some((d) => d.stable === this.draft.device || d.by_id.includes(this.draft.device) || d.by_path.includes(this.draft.device));
    this.errors = {};
    this.touched = new Set(existing ? Object.keys(DEFAULTS) : []);
    const flags = { modbus: MODBUS_ADVANCED, enocean: ENOCEAN_ADVANCED, onewire: ONEWIRE_ADVANCED }[this.draft.kind] || ADVANCED;
    this.advanced = this.draft.kind === "modbus" ? MODBUS_TUNING.concat("trace").some((k) => this.draft[k] !== (DEFAULTS[k] ?? "off"))
      : flags.some((k) => this.draft[k]) || !!(this.draft.unit_map || this.draft.extra.length || this.draft.timeout || this.draft.trace !== "off");
    this.replayOpen = this.draft.replay_size !== DEFAULTS.replay_size || this.draft.replay_max_age_s !== DEFAULTS.replay_max_age_s || this.draft.replay_persist;
    this.fbOpen = this.draft.fallback_trigger !== DEFAULTS.fallback_trigger || this.draft.fallback_return !== DEFAULTS.fallback_return || this.draft.fallback_listen || ["fallback_probe_s", "fallback_misses", "fallback_stable_s"].some((k) => this.draft[k] !== DEFAULTS[k]);
    this._jump = location.hash.endsWith("/fallback");
    if (!existing) this._suggestName();
    this.tplOpen = false;
    this._orig = JSON.stringify(this.draft);
    this._preview();
  }

  /** Port and device for a new connection of this kind. */
  _fresh(kind) {
    const ports = this.state.connections.map((c) => c.port);
    if (kind === "modbus") {
      let port = 502;
      while (ports.includes(port)) port++;
      return { ...MODBUS, port, device: "" };
    }
    if (kind === "tcp") {
      let port = 8080;
      while (ports.includes(port)) port++;
      return { ...TCP, port, device: "" };
    }
    if (kind === "onewire") {
      let port = OWSERVER_PORT;
      while (ports.includes(port)) port++;
      return { ...ONEWIRE, port };
    }
    if (kind === "enocean") {
      let port = 9100;
      while (ports.includes(port)) port++;
      return { ...ENOCEAN, port, device: this._autoPick("enocean") };
    }
    const serial = ports.filter((p) => p >= 1024);
    return { kind: "serial", template: "generic", ...TEMPLATES.generic, port: serial.length ? Math.max(...serial) + 1 : 3333, device: this._autoPick("") };
  }

  /** A free adapter that fits (usb.js), remembered so a template picked later may replace it but never one picked by hand. */
  _autoPick(want) {
    this._autoDevice = pickDevice(this.state.devices, want);
    return this._autoDevice;
  }

  /** The device to keep, or the adapter fitting the template when the device is still empty or the last automatic pick. */
  _fitDevice(want) {
    const d = this.draft;
    return d.id || (d.device && d.device !== this._autoDevice) ? d.device : this._autoPick(want);
  }

  /** A name from the template, else from the chosen device, as long as the name is empty or still the last suggestion. */
  _suggestName() {
    const d = this.draft;
    if (d.kind === "modbus" || (d.name && d.name !== this._auto)) return;
    const x = (d.kind === "serial" ? d.source === "device" : d.link === "serial")
      && this.state.devices.find((v) => v.stable === d.device || v.by_id.includes(d.device) || v.by_path.includes(d.device));
    const fromDevice = x ? deviceName(x.manufacturer, x.product) : "";
    const base = d.kind === "tcp" ? t("kind_tcp") : d.kind === "onewire" ? t("kind_onewire") : d.kind === "enocean" ? fromDevice || (d.template && d.template !== "enocean" ? t(`tpl_${d.template}`) : t("kind_enocean"))
      : (d.template !== "generic" && t(`nameTpl_${d.template}`)) || fromDevice || t("nameTpl_generic");
    this._auto = uniqueName(base, this.state.connections.map((c) => c.name));
    this.draft = { ...d, name: this._auto };
  }

  /** Who may connect when the connection has no limit of its own: the network setting. */
  _follows(d) {
    if (d.bind && !d.bind.startsWith("127.")) return "";
    if (d.bind) return t("netLocalBind", { a: d.bind });
    if (d.remaddr) return t("netOwn", { a: d.remaddr });
    const s = this.state.settings, n = (s.lan_networks || "").split(/[\s,;]+/).filter(Boolean).length;
    const what = s.listen === "lan" ? (n === 1 ? t("netLanOne") : t("netLanN", { n })) : t(`net_${s.listen}`);
    return t("netFollows", { what });
  }

  /** A bind address of 127.x lets only this host in, so allowed clients elsewhere can never connect. */
  _bindWarn(d) {
    if (!d.bind || !d.bind.startsWith("127.")) return "";
    const outside = (d.remaddr || "").split(/[\s,;]+/).filter((x) => x && !x.startsWith("127.") && x !== "::1" && x !== "localhost");
    return outside.length ? html`<div class="note warn" role="status">${t("bindWarn", { b: d.bind, a: outside.join(", ") })}</div>` : "";
  }

  _kind(kind) {
    if (kind === this.draft.kind) return;
    this.otherDevice = false;
    this._set({ ...DEFAULTS, ...this._fresh(kind), name: this.draft.name, enabled: this.draft.enabled });
    if (!this.draft.id) {
      this.touched = new Set(); // a new connection: no errors before typing
      if (kind === "modbus" && this.draft.name === this._auto) this.draft = { ...this.draft, name: "" }; // a serial suggestion says nothing about it
      this._suggestName();
    }
  }

  _set(patch) {
    this.draft = { ...this.draft, ...patch };
    this.touched = new Set([...this.touched, ...Object.keys(patch)]);
    clearTimeout(this._pt);
    this._pt = setTimeout(() => this._preview(), 300);
  }

  async _preview() {
    const seq = (this._seq = (this._seq || 0) + 1);
    try {
      const result = await api("api/preview", { method: "POST", body: { connection: this.draft } });
      if (seq !== this._seq) return; // an answer for an older draft: a newer one is on its way
      this.yaml = result.yaml;
      this.errors = fieldErrors(result.errors);
      this.warnings = result.warnings || {};
      this.effects = result.effects;
    } catch { /* keep the last preview */ }
  }

  /** What saving does to the running connections, from the last preview of the form. */
  _effects(isNew) {
    const list = this._dirty() ? this.effects || [] : [];
    const text = list.length ? effectsText(list)
      : isNew ? t("saveHintNew") : this.effects && this._dirty() ? t("effNone") : t("saveHint");
    const clients = list.some((e) => e.clients);
    return html`<span class="hint ${list.length ? "" : "quiet"}" role="status" style=${clients ? "color:var(--warn)" : ""}>${icon(clients ? "warn" : "info", 16)}${text}</span>`;
  }

  updated() {
    // an error in a field of the folded advanced part: the part opens, so the field and its label are on the page
    // (once for each set of errors: closed again by hand, it stays closed)
    const keys = Object.keys(this._shown()).join();
    if (keys !== this._openedFor) {
      this._openedFor = keys;
      if (!this.advanced && Object.keys(this._shown()).some((k) => !this.renderRoot.querySelector(`#e-${k}`))) this.advanced = true;
    }
    if (!this._jump) return;
    const target = this.renderRoot.getElementById("fallback");
    if (!target) return;
    this._jump = false;
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /** The gateway this connection is the fallback of (from the state), or undefined. */
  _mainOf() {
    const d = this.draft;
    return d.id ? this.state.connections.find((c) => c.kind === "enocean" && c.fallback === d.id && c.id !== d.id) : undefined;
  }

  /** Before a gateway becomes the fallback: what changes for it. */
  async _confirmFallback() {
    const d = this.draft, before = this.connection(this.connectionId);
    if (d.kind !== "enocean" || !d.fallback || (before && before.fallback === d.fallback)) return true;
    const b = this.state.connections.find((c) => c.id === d.fallback);
    if (!b) return true;
    const mine = before?.enocean?.base_id, theirs = b.enocean?.base_id;
    const base = mine && theirs ? (mine === theirs ? t("fbBaseSame", { id: mine }) : t("fbBaseDiffers", { b: b.name, theirs, mine })) : t("fbBaseUnknown");
    const clients = b.clients.length ? tn("fbConfirmClients", b.clients.length, { n: b.clients.length }) : "";
    // the integration asks for the replay: a client with it is most likely its entry for B
    const integration = t(b.clients.some((cl) => cl.replay) ? "fbConfirmIntegration" : "fbConfirmIntegrationMaybe", { b: b.name });
    return confirmDialog(this, `${t("fbConfirm", { a: d.name, b: b.name, p: b.port, clients, base })} ${integration}`, t("fbConfirmBtn"));
  }

  async _save(e) {
    e.preventDefault();
    if (this.saving) return;  // a double click or a repeated Enter: one request, not two
    this.saving = true;
    if (!(await this._confirmFallback())) { this.saving = false; return; }
    this.touched = new Set(Object.keys(DEFAULTS));
    try {
      const result = await saveConnection(this.draft);
      let text = result.rebuilt.length ? t("savedRebuilt", { n: result.rebuilt.join(", ") }) : t("saved");
      if (result.disconnected.length) text += t("savedReconnect", { n: result.disconnected.join(", ") });
      this.toast(text);
      this.refresh();
      this.discard(); // saved: leaving the form asks nothing
      navigate(`#/connection/${this.draft.id || result.id}`);
    } catch (err) {
      this.errors = fieldErrors(err.data.errors);
      this.toast(err.data.errors ? t("errorsBelow") : `${t("error")}: ${err.message}`);
      if (err.data.errors) {  // to the first field with an error, in the order of the page
        await this.updateComplete;
        const first = this.renderRoot.querySelector(".err[id^='e-']")?.id.slice(2) || Object.keys(this._shown())[0];
        if (first) this._toField(first);
      }
    } finally {
      this.saving = false;
    }
  }

  async _delete() {
    const d = this.draft, main = this._mainOf(), fallback = d.fallback && this.state.connections.find((c) => c.id === d.fallback);
    const note = main ? ` ${t("fbDeleteNote", { n: d.name, a: main.name })}` : fallback ? ` ${t("fbDeleteMain", { b: fallback.name })}` : "";
    if (!(await confirmDialog(this, t("deleteConfirm", { n: d.name }) + note, t("delete")))) return;
    try {
      await api(`api/connections/${this.draft.id}`, { method: "DELETE" });
      this.refresh();
      this.discard(); // deleted: the unsaved changes went with it, leaving asks nothing
      navigate("#/connections");
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** The errors of the form in one list: each with its field's label (from the field on the page), a click goes to the field. */
  _errorList() {
    const shown = Object.entries(this._shown());
    if (!shown.length) return "";
    const label = (k) => {
      const at = this.renderRoot?.querySelector(`#e-${k}`);
      const box = at?.closest(".fld") || at?.parentElement;
      return box?.querySelector(".lbl, legend")?.textContent.trim() || k;
    };
    return html`<div class="note bad errlist"><b>${t("errorsTitle")}</b><ul>${shown.map(([k, v]) => html`<li><button type="button" class="tofield"
      @click=${() => this._toField(k)}>${label(k)}</button>: ${fieldError(v)}</li>`)}</ul></div>`;
  }

  /** To a field with an error: opens the advanced part when the field is in it, scrolls to it and focuses it. */
  async _toField(key) {
    let at = this.renderRoot.querySelector(`#e-${key}`);
    if (!at && !this.advanced) { this.advanced = true; await this.updateComplete; at = this.renderRoot.querySelector(`#e-${key}`); }
    const box = at?.closest(".fld") || at?.parentElement;
    if (!box) return;
    box.scrollIntoView({ block: "center" });
    box.querySelector("input, select, textarea, button")?.focus({ preventScroll: true });
  }

  _shown() { return Object.fromEntries(Object.entries(this.errors).filter(([k]) => this.touched.has(k))); }

  _err(key) {
    const e = this._shown();
    if (e[key]) return html`<span class="err" id="e-${key}">${fieldError(e[key])}</span>`;
    const w = (this.warnings || {})[key];
    return w ? html`<span class="hint" id="e-${key}" style="color:var(--warn)">${t("portWarn", { w: fieldError(w) })}</span>` : "";
  }

  _input(key, label, { type = "text", hint = "", mono = false, number = false, disabled = false } = {}) {
    const value = this.draft[key];
    return html`<label class="fld"><span class="lbl">${label}</span>
      <input class="inp ${mono ? "mono" : ""}" type=${type} .value=${String(value ?? "")} inputmode=${number ? "numeric" : "text"} ?disabled=${disabled}
        aria-invalid=${this._shown()[key] ? "true" : "false"} aria-describedby="e-${key}"
        @input=${(e) => this._set({ [key]: number ? wholeNumber(e, value) : e.target.value })}>
      <span class="fx">${this._err(key)}${hint ? html`<span class="hint">${hint}</span>` : ""}</span></label>`;
  }

  /** One setting of the draft as a row (settingRow): the default from DEFAULTS. */
  _row(key, label, { hint = "", unit = "", on = null } = {}) {
    return settingRow({ id: `f-${key}`, label, hint, unit, on, value: this.draft[key], base: DEFAULTS[key], onValue: (v) => this._set({ [key]: v }),
      err: this._err(key), invalid: !!this._shown()[key], describedBy: `e-${key}` });
  }

  /** A yes/no setting of the draft as a row with a switch. */
  _switchRow(key, label, hint = "") {
    return switchRow({ label, hint, checked: !!this.draft[key], base: !!DEFAULTS[key], onChange: (v) => this._set({ [key]: v }) });
  }

  /** What differs from the default in Modbus: Erweitert, short, for its head. */
  _mbChanged(d) {
    const ms = (v) => `${v} ms`, s = (v) => `${v} s`;
    const items = [
      ["connect_delay_ms", "rowConnectDelay", ms], ["request_gap_ms", "rowGap", ms], ["cache_ms", "rowCache", ms],
      ["device_connections", "mbLinks", String], ["timeout", "rowIdle", s], ["kickolduser", "rowKick", null],
      ["low_latency", "rowLowLatency", null], ["unit_map", "mbUnitMap", null], ["unit_routes", "mbRoutes", null],
      ["register_entities", "mbEntities", null], ["probe_seconds", "mbProbe", s], ["trace", "grpTrace", (v) => `· ${t(`trmb_${v}`)}`],
    ];
    return items.filter(([k]) => d[k] !== (DEFAULTS[k] ?? "off")).map(([k, label, fmt]) => (fmt ? `${t(label)} ${fmt(d[k])}` : t(label)));
  }

  _trace() {
    const d = this.draft;
    return html`<label class="fld"><span class="lbl">${t("traceMode")}</span><select class="inp" @change=${(e) => this._set({ trace: e.target.value })}>
      ${["off", "rx", "tx", "both"].map((v) => html`<option value=${v} .selected=${d.trace === v}>${t(d.kind === "modbus" || d.kind === "onewire" ? `trmb_${v}` : `tr_${v}`)}</option>`)}</select></label>`;
  }

  /** Units that live on other Modbus connections: one port for several devices. */
  _routes(d) {
    const others = this.state.connections.filter((c) => c.kind === "modbus" && c.id !== d.id && !c.unit_routes);
    const rows = (d.unit_routes || "").split(/[\s,;]+/).filter(Boolean).map((item) => {
      const m = item.match(/^(\d+)=([0-9a-f]{8})(?::(\d+))?$/) || [];
      return { unit: m[1] || "", target: m[2] || "", targetUnit: m[3] || m[1] || "" };
    });
    const save = (list) => this._set({ unit_routes: list.filter((r) => r.unit && r.target).map((r) => `${r.unit}=${r.target}${r.targetUnit && r.targetUnit !== r.unit ? `:${r.targetUnit}` : ""}`).join(" ") });
    const change = (i, patch) => save(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
    return html`<div class="fld"><span class="lbl">${t("mbRoutes")}</span>
      <span class="hint">${others.length ? t("mbRoutesHint") : t("mbRoutesNone")}</span>
      ${rows.map((r, i) => html`<div style="display:grid;grid-template-columns:5rem 1fr 5rem auto;gap:8px;align-items:end;margin-top:6px">
        <label class="fld"><span class="lbl">${t("mbRouteUnit")}</span><input class="inp" inputmode="numeric" .value=${r.unit} @change=${(e) => change(i, { unit: e.target.value.trim() })}></label>
        <label class="fld"><span class="lbl">${t("mbRouteTarget")}</span><select class="inp" @change=${(e) => change(i, { target: e.target.value })}>
          ${others.map((c) => html`<option value=${c.id} .selected=${c.id === r.target}>${c.name}</option>`)}</select></label>
        <label class="fld"><span class="lbl">${t("mbRouteDeviceUnit")}</span><input class="inp" inputmode="numeric" .value=${r.targetUnit} @change=${(e) => change(i, { targetUnit: e.target.value.trim() })}></label>
        <button type="button" class="btn btn-g" aria-label=${t("lanRemove")} @click=${() => save(rows.filter((_, j) => j !== i))}>${icon("x")}</button></div>`)}
      ${others.length ? html`<div><button type="button" class="btn btn-s" style="margin-top:6px" @click=${() => {
        const used = new Set(rows.map((r) => Number(r.unit)));
        const unit = String([...Array(247).keys()].map((n) => n + 2).find((n) => !used.has(n)) || 2);
        save([...rows, { unit, target: others[0].id, targetUnit: "1" }]);
      }}>${t("mbRouteAdd")}</button></div>` : ""}
      ${this._err("unit_routes")}</div>`;
  }

  /** A yes/no option as a row with a switch; ser2net's own options show their name below. */
  _check(key, plain = false) {
    const option = !plain && !["keep_open", "stuck_disconnect", "meter_entities"].includes(key) && !key.startsWith("notify");
    return this._switchRow(key, t(`o_${key}`), option ? html`<span class="mono">${key.replace(/_/g, "-")}</span>` : "");
  }

  _devicePicker(chosen) {
    const d = this.draft, devices = this.state.devices;
    return html`<label class="fld"><span class="lbl">${t("devicePick")}</span>
        <select class="inp" aria-invalid=${this._shown().device ? "true" : "false"} @change=${(e) => {
          if (e.target.value === "__other") { this.otherDevice = true; return; }
          this.otherDevice = false; this._set({ device: e.target.value });
          if (!d.id) this._suggestName();
        }}>
          ${d.device ? "" : html`<option value="" selected>–</option>`}
          ${devices.map((x) => html`<option value=${x.stable} .selected=${!this.otherDevice && chosen === x}>${this._deviceLabel(x)}</option>`)}
          <option value="__other" .selected=${this.otherDevice}>${t("deviceOther")}</option>
        </select>
        ${this.otherDevice ? html`<input class="inp mono" .value=${d.device} placeholder="/dev/serial/by-id/…" @input=${(e) => this._set({ device: e.target.value })}>` : html`<span class="hint mono" style="overflow-wrap:anywhere">${d.device}</span>`}
        ${this._err("device")}</label>
      ${chosen && chosen.ambiguous ? html`<div class="note warn" role="note">${t("ambiguous")}</div>` : ""}
      ${chosen && !d.id && d.kind === "serial" && usbKind(chosen) === "enocean" ? html`<div class="note warn" role="note" style="display:flex;gap:12px;align-items:center;justify-content:space-between">
        <span>${t("usbEnoceanHint")}</span><button type="button" class="btn btn-s" style="white-space:nowrap" @click=${() => this._kind("enocean")}>${t("usbEnoceanUse")}</button></div>` : ""}`;
  }

  _serialFormat() {
    const d = this.draft;
    return html`<label class="fld"><span class="lbl">${t("baud")}</span><select class="inp" @change=${(e) => this._set({ baud: Number(e.target.value) })}>
        ${[...new Set([...BAUDS, d.baud])].sort((a, b) => a - b).map((b) => html`<option value=${b} .selected=${b === d.baud}>${b}</option>`)}</select>${this._err("baud")}</label>
      <label class="fld"><span class="lbl">${t("dataBits")} · ${t("parityF")} · ${t("stopBits")}</span>
        <div style="display:flex;gap:6px">
          <select class="inp" aria-label=${t("dataBits")} @change=${(e) => this._set({ data_bits: Number(e.target.value) })}>${[5, 6, 7, 8].map((v) => html`<option .selected=${v === d.data_bits}>${v}</option>`)}</select>
          <select class="inp" aria-label=${t("parityF")} @change=${(e) => this._set({ parity: e.target.value })}>${["n", "e", "o", "m", "s"].map((v) => html`<option value=${v} .selected=${v === d.parity}>${v.toUpperCase()}</option>`)}</select>
          <select class="inp" aria-label=${t("stopBits")} @change=${(e) => this._set({ stop_bits: Number(e.target.value) })}>${[1, 2].map((v) => html`<option .selected=${v === d.stop_bits}>${v}</option>`)}</select>
        </div></label>`;
  }

  _modbusSections(chosen) {
    const d = this.draft;
    const advancedCount = changedCount(d, MODBUS_TUNING.concat("trace"));
    return html`
      <section class="card" aria-labelledby="t-mdev">
        <h2 id="t-mdev">${t("mbDevice")}</h2>
        <div class="fld"><span class="lbl" id="l-link">${t("mbLink")}</span>
          <div class="seg" role="group" aria-labelledby="l-link">${LINKS.map((l) => html`<button type="button" aria-pressed=${d.link === l ? "true" : "false"}
            @click=${() => this._set(l === "rtu" || l === "rtu_listen" ? { link: l, device_connections: 1, device: d.device || this._autoPick("") } : { link: l })}>${t(`link_${l}`)}</button>`)}</div>

          <span class="hint">${t(`linksub_${d.link}`)}</span></div>
        ${onBus(d) ? html`${this._devicePicker(chosen)}<div class="grid2">${this._serialFormat()}</div>` : html`<div class="grid2">
          ${this._input("host", t("mbHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`}
        ${d.link === "rtu_listen" ? html`<div class="grid2">${this._input("listen_max_age_s", t("mbListenAge"), { number: true, hint: t("mbListenAgeHint") })}</div>` : html`<div class="grid2">
          ${this._input("request_timeout_ms", t("mbTimeout"), { number: true, hint: t("mbTimeoutHint") })}
          ${this._input("retries", t("mbRetries"), { number: true, hint: t("mbRetriesHint") })}
        </div>`}
      </section>

      <section class="card" aria-labelledby="t-proxy">
        <div><h2 id="t-proxy">${t("ifNetOnly")}</h2><p class="hint" style="margin-top:4px">${t("ifNetSub")}</p></div>
        <div class="grid2">
          ${this._input("port", t("mbPort"), { number: true, hint: t("mbPortHint") })}
          ${this._input("max_clients", t("maxClients"), { number: true, hint: t("mbClientsHint") })}
        </div>
        ${this._input("remaddr", t("allowed"), { mono: true, hint: t("remaddrHint") })}
        ${this._input("bind", t("bind"), { mono: true, hint: t("bindHint") })}
        <span class="hint">${this._follows(d)}</span>${this._bindWarn(d)}
      </section>

      ${d.link === "rtu_listen" ? "" : html`<section class="card" aria-labelledby="t-write">

        <div><h2 id="t-write">${t("mbWrite")}</h2><p class="hint" style="margin-top:4px">${t("mbWriteSub")}</p></div>
        <div class="seg" role="group" aria-labelledby="t-write">${["all", "listed", "none"].map((v) => html`<button type="button" aria-pressed=${d.write_access === v ? "true" : "false"}
          @click=${() => this._set({ write_access: v })}>${t(`wa_${v}`)}</button>`)}</div>
        <span class="hint">${t(`wasub_${d.write_access}`)}</span>
        ${d.write_access === "listed" ? this._input("write_clients", t("mbWriteClients"), { mono: true, hint: t("mbWriteClientsHint") }) : ""}
        ${d.write_access === "none" ? "" : this._input("write_registers", t("mbWriteRegisters"), { mono: true, hint: t("mbWriteRegistersHint") })}
        ${d.write_access === "none" ? "" : html`<label class="fld"><span class="lbl">${t("mbWriteRules")}</span>
          <textarea class="inp mono" rows="3" spellcheck="false" aria-invalid=${this._shown().write_rules ? "true" : "false"} placeholder="192.168.1.20 40100-40120&#10;127.0.0.1 *" .value=${d.write_rules || ""} @input=${(e) => this._set({ write_rules: e.target.value })}></textarea>
          ${this._err("write_rules")}<span class="hint">${t("mbWriteRulesHint")}</span></label>`}
      </section>`}

      <section class="card" aria-labelledby="t-adv">
        <button type="button" class="toggle-head" aria-expanded=${this.advanced ? "true" : "false"} @click=${() => { this.advanced = !this.advanced; }}>
          <span><h2 id="t-adv">${t("tuning")}</h2><span class="hint">${t("tuningSubMb")}</span></span>
          <span class="chip">${advancedCount ? t("tuningSet", { n: advancedCount }) : t("tuningNone")} · ${this.advanced ? t("closeA") : t("open")}</span></button>
        ${!this.advanced && advancedCount ? html`<div class="changed">${this._mbChanged(d).map((x) => html`<span class="chip info">${x}</span>`)}</div>` : ""}
        ${this.advanced ? html`
          <div class="grp"><h3>${t("grpPace")}</h3>
            <div class="rows">
              ${this._row("connect_delay_ms", t("rowConnectDelay"), { unit: "ms", hint: onBus(d) ? "" : t("mbConnectDelayHint") })}
              ${this._row("request_gap_ms", t("rowGap"), { unit: "ms", hint: t("rowGapHint") })}
              ${this._row("cache_ms", t("rowCache"), { unit: "ms", on: 1000, hint: t("rowCacheHint") })}
              ${onBus(d) ? "" : this._row("device_connections", t("mbLinks"), { hint: t("mbLinksHint") })}
              ${onBus(d) && (chosen && chosen.ftdi || d.low_latency) ? this._switchRow("low_latency", t("rowLowLatency"), t("rowLowLatencyHint")) : ""}
            </div></div>
          <div class="grp"><h3>${t("grpClients")}</h3>
            <div class="rows">
              ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}
              ${this._switchRow("kickolduser", t("rowKick"), t("rowKickHint"))}
            </div></div>
          <div class="grp"><h3>${t("grpUnits")}</h3>
            ${this._input("unit_map", t("mbUnitMap"), { mono: true, hint: t("mbUnitMapHint") })}
            ${this._routes(d)}</div>
          <div class="grp"><h3>${t("mbEntities")}</h3><p class="hint">${t("mbEntitiesSub")}</p>
            <label class="fld"><span class="lbl">${t("mbEntitiesField")}</span>
              <textarea class="inp mono" rows="4" spellcheck="false" aria-invalid=${this._shown().register_entities ? "true" : "false"} placeholder="1 3 40083 int16 none 0.1 W power AC" .value=${d.register_entities || ""} @input=${(e) => this._set({ register_entities: e.target.value })}></textarea>
              ${this._err("register_entities")}<span class="hint">${t("mbEntitiesHint")}</span></label>
            <div class="rows">${this._row("entity_seconds", t("rowEntitySeconds"), { unit: "s", hint: t("mbEntitySecondsHint") })}</div></div>
          <div class="grp"><h3>${t("mbProbe")}</h3>
            <div class="rows">${this._row("probe_seconds", t("rowProbe"), { unit: "s", on: 60, hint: t("mbProbeSub") })}</div>
            <div class="grid2">
              ${d.probe_seconds ? html`${this._input("probe_unit", t("mbUnit"), { number: true })}
                <label class="fld"><span class="lbl">${t("mbFunction")}</span><select class="inp" @change=${(e) => this._set({ probe_function: Number(e.target.value) })}>
                  ${[3, 4].map((f) => html`<option value=${f} .selected=${d.probe_function === f}>${t(`fc_${f}`)}</option>`)}</select></label>
                ${this._input("probe_address", t("mbAddress"), { number: true, hint: t("mbAddressHint") })}` : ""}
            </div></div>
          <div class="grp"><h3>${t("grpTrace")}</h3>${this._trace()}</div>` : ""}
      </section>

      <section class="card" aria-labelledby="t-app">
        <h2 id="t-app">${t("alerts")}</h2>
        <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}</div>
      </section>`;
  }

  _eoTemplate(k) {
    const d = this.draft, tpl = EO_TEMPLATES[k];
    const patch = { template: k, ...tpl };
    if (tpl.link === "serial") patch.device = this._fitDevice("enocean");
    this._set(patch);
    if (!d.id) this._suggestName();
  }

  _serialTemplate(k) {
    const d = this.draft, patch = { template: k, ...TEMPLATES[k], remaddr: TEMPLATES[k].remaddr ?? (d.remaddr === ZWAVE_CLIENTS ? "" : d.remaddr) };
    if (d.source === "device") patch.device = this._fitDevice(STICKS.includes(k) ? k : "");
    this._set(patch);
    if (!d.id) this._suggestName();
  }

  /** The template card: the choices for a new connection; for an existing one folded, and a pick asks first because it overwrites fields. */
  _tplCard(id, title, sub, keys, apply) {
    const d = this.draft, existing = !!d.id;
    if (existing && !this.tplOpen) {
      return html`<section class="card" aria-labelledby=${id}>
        <div class="fold"><div><h2 id=${id}>${title}</h2><p class="hint" style="margin-top:4px">${t("tplCurrent", { t: d.template ? t(`tpl_${d.template}`) : t("tplNone") })}</p></div>
          <button type="button" class="btn btn-g" @click=${() => { this.tplOpen = true; }}>${t("changeBtn")}</button></div>
      </section>`;
    }
    const pick = async (k) => {
      if (existing && !(await confirmDialog(this, t("tplConfirm"), t("tplApply")))) return;
      apply(k);
    };
    return html`<section class="card" aria-labelledby=${id}>
      <div><h2 id=${id}>${title}</h2><p class="hint" style="margin-top:4px">${sub}</p></div>
      <div class="choices">${keys.map((k) => html`<button type="button" class="choice" aria-pressed=${d.template === k ? "true" : "false"}
        @click=${() => pick(k)}><b style="font-weight:500">${t(`tpl_${k}`)}</b><span class="hint">${t(`tplsub_${k}`)}</span></button>`)}</div>
    </section>`;
  }

  _mbProfiles() {
    return this._tplCard("t-mbtpl", t("mbProfile"), t("mbProfileSub"), Object.keys(PROFILES), (k) => this._set({ template: k, link: "tcp", device_connections: 1, ...PROFILES[k] }));
  }

  _eoTemplates() {
    return this._tplCard("t-eotpl", t("eoTemplate"), t("eoTemplateSub"), Object.keys(EO_TEMPLATES), (k) => this._eoTemplate(k));
  }

  _enoceanSections(chosen) {
    const d = this.draft;
    const resting = !!this._mainOf(); // a fallback: its port and clients rest
    const serial = d.link === "serial";
    const advancedCount = changedCount(d, [...ENOCEAN_ADVANCED, "timeout", "trace"]);
    return html`
      <section class="card" aria-labelledby="t-eogw">
        <h2 id="t-eogw">${t("eoGateway")}</h2>
        <div class="grid2">
          <div class="fld"><span class="lbl" id="l-eolink">${t("eoLink")}</span>
            <div class="seg" role="group" aria-labelledby="l-eolink">${["serial", "tcp"].map((l) => html`<button type="button" aria-pressed=${d.link === l ? "true" : "false"}
              @click=${() => this._set(l === "serial" ? { link: l, device: d.device || this._autoPick("enocean") } : { link: l })}>${t(`eolink_${l}`)}</button>`)}</div>
            ${this._err("link")}</div>
          <div class="fld"><span class="lbl" id="l-eoproto">${t("eoProtocol")}</span>
            <div class="seg" role="group" aria-labelledby="l-eoproto">${["esp2", "esp3"].map((p) => html`<button type="button" aria-pressed=${d.esp_protocol === p ? "true" : "false"}
              @click=${() => this._set({ esp_protocol: p, ...(d.model && MODELS[d.model] !== p ? { model: "" } : {}) })}>${p.toUpperCase()}</button>`)}</div>
            <span class="hint">${t(`eoproto_${d.esp_protocol}`)}</span></div>
        </div>
        <label class="fld"><span class="lbl">${t("eoModel")}</span><select class="inp" aria-invalid=${this._shown().model ? "true" : "false"} aria-describedby="e-model" @change=${(e) => this._set({ model: e.target.value })}>
          <option value="" .selected=${!d.model}>${t("eoModelNone")}</option>
          ${Object.keys(MODELS).filter((m) => MODELS[m] === d.esp_protocol || m === d.model).map((m) => html`<option value=${m} .selected=${m === d.model}>${t(`eomodel_${m}`)}</option>`)}</select>
          ${this._err("model")}<span class="hint">${t("eoModelHint")}</span></label>
        ${serial ? html`${this._devicePicker(chosen)}
          <label class="fld"><span class="lbl">${t("baud")}</span><select class="inp" @change=${(e) => this._set({ baud: Number(e.target.value) })}>
            ${[...new Set([...ENOCEAN_BAUDS, d.baud])].sort((a, b) => a - b).map((b) => html`<option value=${b} .selected=${b === d.baud}>${b}</option>`)}</select>
            ${this._err("baud")}</label>` : html`<div class="grid2">
          ${this._input("host", t("mbHost"), { mono: true, hint: t("eoHostHint") })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`}
        <div class="grid2">${this._input("send_gap_ms", t("eoGap"), { number: true, hint: t("eoGapHint") })}</div>
      </section>

      ${this._fallbackSection()}

      <section class="card" aria-labelledby="t-eoproxy">
        <div><h2 id="t-eoproxy">${t("ifNetOnly")}</h2><p class="hint" style="margin-top:4px">${t("ifNetSub")}</p></div>
        ${this._mainOf() ? html`<div class="note info">${t("fbPortNote", { a: this._mainOf().name })}</div>` : ""}
        <div class="grid2">
          ${this._input("port", t("eoPort"), { number: true, hint: t("eoPortHint"), disabled: resting })}
          ${this._input("max_clients", t("maxClients"), { number: true, hint: t("eoClientsHint"), disabled: resting })}
        </div>
        ${this._input("remaddr", t("allowed"), { mono: true, hint: t("eoAllowedHint"), disabled: resting })}
        ${!resting && (d.remaddr !== HA_ONLY || d.remaddr) ? html`<div style="display:flex;flex-wrap:wrap;gap:8px">
          ${d.remaddr !== HA_ONLY ? html`<button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: HA_ONLY })}>${t("eoHaOnly")}</button>` : ""}
          ${d.remaddr ? html`<button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: "" })}>${t("eoFollowGlobal")}</button>` : ""}</div>` : ""}
        ${this._input("bind", t("bind"), { mono: true, hint: t("bindHint"), disabled: resting })}
        <span class="hint">${this._follows(d)}</span>${this._bindWarn(d)}
      </section>

      <section class="card" aria-labelledby="t-eoreplay">
        <div class="fold"><div><h2 id="t-eoreplay">${t("eoReplay")}</h2><p class="hint" style="margin-top:4px">${t("eoReplaySum", { n: d.replay_size, m: Math.round(d.replay_max_age_s / 60), p: d.replay_persist ? t("eoReplayDisk") : t("eoReplayMem") })}</p></div>
          <button type="button" class="btn btn-g" aria-expanded=${this.replayOpen ? "true" : "false"} @click=${() => { this.replayOpen = !this.replayOpen; }}>${this.replayOpen ? t("closeA") : t("changeBtn")}</button></div>
        ${this.replayOpen ? html`<p class="hint">${t("eoReplaySub")}</p>
        <div class="rows">
          ${this._row("replay_size", t("rowReplaySize"), { unit: t("unitTelegrams") })}
          ${settingRow({ id: "f-replay_max_age_s", label: t("rowReplayAge"), unit: "min", value: Math.round(d.replay_max_age_s / 60), base: Math.round(DEFAULTS.replay_max_age_s / 60),
            onValue: (v) => this._set({ replay_max_age_s: v * 60 }), err: this._err("replay_max_age_s"), invalid: !!this._shown().replay_max_age_s, describedBy: "e-replay_max_age_s" })}
          ${this._switchRow("replay_persist", t("eoPersist"), t("eoPersistHint"))}
        </div>` : ""}
      </section>

      <section class="card" aria-labelledby="t-adv">
        <button type="button" class="toggle-head" aria-expanded=${this.advanced ? "true" : "false"} @click=${() => { this.advanced = !this.advanced; }}>
          <span><h2 id="t-adv">${t("eoAccess")}</h2><span class="hint">${t("eoAccessSub")}</span></span>
          <span class="chip">${advancedCount ? t("tuningSet", { n: advancedCount }) : t("tuningNone")} · ${this.advanced ? t("closeA") : t("open")}</span></button>
        ${this.advanced ? html`
          <div class="rows">
            ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}
            ${this._switchRow("kickolduser", t("rowKick"), t("rowKickHint"))}
            ${serial && (chosen && chosen.ftdi || d.low_latency) ? this._switchRow("low_latency", t("rowLowLatency"), t("rowLowLatencyHint")) : ""}
          </div>
          ${this._trace()}` : ""}
      </section>

      <section class="card" aria-labelledby="t-app">
        <h2 id="t-app">${t("alerts")}</h2>
        <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}</div>
      </section>`;
  }

  /** EnOcean: the fallback gateway, picked from the other EnOcean connections. */
  _fallbackSection() {
    const d = this.draft, main = this._mainOf();
    if (main) {
      return html`<section class="card" id="fallback" aria-labelledby="t-fb">
        <h2 id="t-fb">${t("fbTitle")}</h2>
        <div class="note info">${t("fbIsFallback", { a: main.name })} <a href="#/connection/${main.id}">${t("fbToMain", { a: main.name })}</a></div>
      </section>`;
    }
    const all = this.state.connections;
    const taken = new Set(all.filter((c) => c.kind === "enocean" && c.fallback && c.id !== d.id).map((c) => c.fallback));
    const candidates = all.filter((c) => c.kind === "enocean" && c.id !== d.id && c.esp_protocol === d.esp_protocol && !c.fallback && !taken.has(c.id));
    const chosen = all.find((c) => c.id === d.fallback);
    const mine = this.connection(this.connectionId)?.enocean?.base_id, theirs = chosen?.enocean?.base_id;
    const base = !chosen ? "" : mine && theirs ? (mine === theirs ? ["ok", t("fbBaseSame", { id: mine })] : ["bad", t("fbBaseDiffers", { b: chosen.name, theirs, mine })]) : ["info", t("fbBaseUnknown")];
    const seg = (key, values) => html`<div class="seg" role="group" aria-labelledby="l-${key}">${values.map((v) => html`<button type="button" aria-pressed=${d[key] === v ? "true" : "false"}
      @click=${() => this._set({ [key]: v })}>${t(`${key === "fallback_trigger" ? "fbtrig" : "fbret"}_${v}`)}</button>`)}</div>`;
    return html`<section class="card" id="fallback" aria-labelledby="t-fb">
      <div><h2 id="t-fb">${t("fbTitle")}</h2><p class="hint" style="margin-top:4px">${t("fbSub")}</p></div>
      ${candidates.length || chosen ? html`<label class="fld"><span class="lbl">${t("fbPick")}</span>
        <select class="inp" aria-invalid=${this._shown().fallback ? "true" : "false"} @change=${(e) => this._set({ fallback: e.target.value })}>
          <option value="" .selected=${!d.fallback}>${t("fbNone")}</option>
          ${[...new Set([...(chosen ? [chosen] : []), ...candidates])].map((c) => html`<option value=${c.id} .selected=${d.fallback === c.id}>${c.name} · ${proxyTarget(c)}</option>`)}
        </select>${this._err("fallback")}<span class="hint">${t("fbPickHint")}</span></label>`
        : html`<div class="note info">${t("fbNoCandidates", { p: d.esp_protocol.toUpperCase() })}</div>`}
      ${base ? html`<div class="note ${base[0]}">${base[1]}</div>` : ""}
      ${BUS_GATEWAYS.includes(d.template) ? html`<div class="note warn">${t("fbBusMain", { t: t(`tpl_${d.template}`) })}</div>` : ""}
      ${chosen && BUS_GATEWAYS.includes(chosen.template) ? html`<div class="note warn">${t("fbBusFallback", { b: chosen.name, t: t(`tpl_${chosen.template}`) })}</div>` : ""}
      ${d.fallback ? html`<div class="fold"><div><b style="font-weight:500">${t("fbSwitching")}</b><p class="hint" style="margin-top:4px">${t("fbSwitchingSub")}</p></div>
          <button type="button" class="btn btn-g" aria-expanded=${this.fbOpen ? "true" : "false"} @click=${() => { this.fbOpen = !this.fbOpen; }}>${this.fbOpen ? t("closeA") : t("changeBtn")}</button></div>
        ${this.fbOpen ? html`<div class="grid2">
          <div class="fld"><span class="lbl" id="l-fallback_trigger">${t("fbTrigger")}</span>${seg("fallback_trigger", ["probe", "disconnect"])}<span class="hint">${t(`fbtrigsub_${d.fallback_trigger}`, { s: d.fallback_probe_s, n: d.fallback_misses })}</span></div>
          <div class="fld"><span class="lbl" id="l-fallback_return">${t("fbReturn")}</span>${seg("fallback_return", ["auto", "manual"])}<span class="hint">${t(`fbretsub_${d.fallback_return}`, { s: d.fallback_stable_s })}</span></div></div>
          <div class="rows">
            ${d.fallback_trigger === "probe" ? html`${this._row("fallback_probe_s", t("rowFbProbe"), { unit: "s", hint: t("fbProbeHint") })}
              ${this._row("fallback_misses", t("fbMisses"), { unit: "×", hint: t("fbMissesHint", { t: d.fallback_probe_s * d.fallback_misses }) })}` : ""}
            ${d.fallback_return === "auto" ? this._row("fallback_stable_s", t("rowFbStable"), { unit: "s", hint: t("fbStableHint") }) : ""}
            ${this._switchRow("fallback_listen", t("fbListen"), t("fbListenHint"))}
          </div>` : ""}` : ""}
    </section>`;
  }

  /** 1-Wire: the owserver to share, the port for the programs, who may write. */
  _onewireSections() {
    const d = this.draft;
    const own = d.link === "usb" || d.link === "link"; // the app's own owserver
    const advancedCount = changedCount(d, ["timeout", "trace", ...(own ? ["owserver_cache_s"] : [])]);
    return html`
      <section class="card" aria-labelledby="t-owsrc">
        <h2 id="t-owsrc">${t("owSource")}</h2>
        <div class="seg" role="group" aria-labelledby="t-owsrc">${["owserver", "usb", "link"].map((v) => html`<button type="button" aria-pressed=${d.link === v ? "true" : "false"}
          @click=${() => this._set({ link: v, ...this._owPort(v) })}>${t(`owLink_${v}`)}</button>`)}</div>
        <span class="hint">${t(`owLinkSub_${d.link}`)}</span>${this._err("link")}
        ${d.link === "usb" ? this._owAdapters() : d.link === "link" ? html`<div class="grid2">${this._input("host", t("owLinkHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("owLinkHostPort"), { number: true, hint: t("owLinkHostPortHint") })}</div>
          <span class="hint" id="t-owproto">${t("owProto")}</span>
          <div class="seg" role="group" aria-labelledby="t-owproto">${["link", "ds2480b"].map((v) => html`<button type="button" aria-pressed=${(d.link_protocol || "link") === v ? "true" : "false"}
            @click=${() => this._set({ link_protocol: v })}>${t(`owProto_${v}`)}</button>`)}</div>
          <span class="hint">${t(`owProtoSub_${d.link_protocol || "link"}`)}</span>${this._err("link_protocol")}`
          : html`<div class="grid2">${this._input("host", t("owHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("owHostPort"), { number: true, hint: t("owHostPortHint") })}</div>`}
      </section>

      <section class="card" aria-labelledby="t-owproxy">
        <div><h2 id="t-owproxy">${t("ifNetOnly")}</h2><p class="hint" style="margin-top:4px">${t("owNetSub")}</p></div>
        <div class="grid2">
          ${this._input("port", t("owPort"), { number: true, hint: t("owPortHint") })}
          ${this._input("max_clients", t("owMaxClients"), { number: true, hint: t("owMaxClientsHint") })}
        </div>
        ${this._input("http_port", t("owHttpPort"), { number: true, hint: d.http_port && d.write_access !== "all" ? `${t("owHttpPortHint")} ${t("owHttpReadonly")}` : t("owHttpPortHint") })}
        ${this._input("remaddr", t("allowed"), { mono: true, hint: t("remaddrHint") })}
        ${d.remaddr !== HA_ONLY ? html`<div style="display:flex;flex-wrap:wrap;gap:8px"><button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: HA_ONLY })}>${t("eoHaOnly")}</button>
          ${d.remaddr ? html`<button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: "" })}>${t("eoFollowGlobal")}</button>` : ""}</div>` : html`<div style="display:flex;flex-wrap:wrap;gap:8px"><button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: "" })}>${t("eoFollowGlobal")}</button></div>`}
        ${this._input("bind", t("bind"), { mono: true, hint: t("bindHint") })}
        <span class="hint">${this._follows(d)}</span>${this._bindWarn(d)}
      </section>

      <section class="card" aria-labelledby="t-write">
        <div><h2 id="t-write">${t("mbWrite")}</h2><p class="hint" style="margin-top:4px">${t("owWriteSub")}</p></div>
        <div class="seg" role="group" aria-labelledby="t-write">${["all", "listed", "none"].map((v) => html`<button type="button" aria-pressed=${d.write_access === v ? "true" : "false"}
          @click=${() => this._set(v === "listed" && !d.write_clients ? { write_access: v, write_clients: HA_ONLY } : { write_access: v })}>${t(`wa_${v}`)}</button>`)}</div>
        <span class="hint">${t(`owwasub_${d.write_access}`)}</span>
        ${d.write_access === "listed" ? this._input("write_clients", t("mbWriteClients"), { mono: true, hint: t("mbWriteClientsHint") }) : ""}
      </section>

      <section class="card" aria-labelledby="t-adv">
        <button type="button" class="toggle-head" aria-expanded=${this.advanced ? "true" : "false"} @click=${() => { this.advanced = !this.advanced; }}>
          <span><h2 id="t-adv">${t("tuning")}</h2><span class="hint">${t("owTuningSub")}</span></span>
          <span class="chip">${advancedCount ? t("tuningSet", { n: advancedCount }) : t("tuningNone")} · ${this.advanced ? t("closeA") : t("open")}</span></button>
        ${this.advanced ? html`
          <div class="rows">
            ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("owIdleHint") })}
            ${own ? this._row("owserver_cache_s", t("rowOwCache"), { unit: "s", on: 15, hint: t("owCacheHint") }) : ""}
          </div>
          ${this._trace()}` : ""}
      </section>

      <section class="card" aria-labelledby="t-app">
        <h2 id="t-app">${t("alerts")}</h2>
        <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}</div>
      </section>`;
  }

  /** The usual port when the source changes: an owserver's 4304, a serial bridge's 10001
   * (Lantronix XPort); a port typed in by hand stays. */
  _owPort(link) {
    const port = this.draft.host_port, usual = { owserver: OWSERVER_PORT, link: LINK_PORT }[link];
    return usual && [OWSERVER_PORT, LINK_PORT].includes(port) ? { host_port: usual } : {};
  }

  /** The 1-Wire USB adapters this host has (no serial port, so not in the device list). */
  _owAdapters() {
    const found = this.state.onewire_adapters || [];
    if (!found.length) return html`<div class="note warn">${t("owAdapterNone")}</div>`;
    return html`${found.map((a, i) => html`<div class="note ${i ? "warn" : "ok"}">${t(i ? "owAdapterMore" : "owAdapterFound", { p: a.product || "DS2490", place: a.place })}
      ${!i && a.driver && a.driver !== "usbfs" ? html`<br><span class="hint">${t("owKernelDriver", { d: a.driver })}</span>` : ""}</div>`)}`;
  }

  _onewirePreview() {
    const d = this.draft;
    return html`<section class="card" aria-labelledby="t-prev">
      <div><h2 id="t-prev">${t("mbPreview")}</h2><p class="hint" style="margin-top:4px">${t("owPreviewSub")}</p></div>
      <ol class="flow">
        <li><b>${tn("mbFlowClients", d.max_clients, { n: d.max_clients })}</b><span class="hint">${t("owFlowClients", { p: d.port })}</span></li>
        <li><b>${t("owFlowProxy")}</b><span class="hint">${t(`owFlowWrite_${d.write_access}`)}</span></li>
        <li><b>owserver</b><span class="hint mono" style="overflow-wrap:anywhere">${d.link === "usb" ? t("owFlowUsb") : d.link === "link" ? t(d.link_protocol === "ds2480b" ? "owFlowDs2480b" : "owFlowLink", { a: `${d.host || "–"}:${d.host_port}` }) : `${d.host || "–"}:${d.host_port}`}</span></li>
      </ol>
      ${this._follows(d) ? html`<div class="note info">${this._follows(d)}</div>` : ""}
      ${this._errorList()}
    </section>`;
  }

  _enoceanPreview() {
    const d = this.draft;
    const target = d.link === "serial" ? `${d.device || "–"} · ${d.baud}` : `${d.host || "–"}:${d.host_port}`;
    return html`<section class="card" aria-labelledby="t-prev">
      <div><h2 id="t-prev">${t("mbPreview")}</h2><p class="hint" style="margin-top:4px">${t("eoPreviewSub")}</p></div>
      <ol class="flow">
        <li><b>${tn("mbFlowClients", d.max_clients, { n: d.max_clients })}</b><span class="hint">${t("eoFlowClients", { p: d.port })}</span></li>
        <li><b>${t("eoFlowQueue")}</b><span class="hint">${t("eoFlowQueueSub", { ms: d.send_gap_ms })}</span></li>
        <li><b>${d.esp_protocol.toUpperCase()} · ${t(`eolink_${d.link}`)}</b><span class="hint mono" style="overflow-wrap:anywhere">${target}</span></li>
      </ol>
      ${d.bind && d.bind.startsWith("127.") ? html`<div class="note info">${this._follows(d)}</div>`
        : html`<div class="note ${d.remaddr && d.remaddr !== HA_ONLY ? "warn" : "info"}">${!d.remaddr ? this._follows(d) : d.remaddr === HA_ONLY ? t("eoHaOnlyNote") : t("eoLanNote", { a: d.remaddr })}</div>`}
      ${this._errorList()}
    </section>`;
  }

  /** TCP forwarder: the device, the port for the programs, what the trace reads. */
  _tcpSections() {
    const d = this.draft;
    return html`<section class="card" aria-labelledby="t-tcp">
        <div><h2 id="t-tcp">${t("tcpDevice")}</h2><p class="hint" style="margin-top:4px">${t("tcpDeviceSub")}</p></div>
        <div class="grid2">${this._input("host", t("mbHost"), { mono: true })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>
        <div class="fld"><span class="lbl" id="l-decode">${t("tcpDecode")}</span>
          <div class="seg" role="group" aria-labelledby="l-decode">${[["http", "HTTP"], ["", t("tcpDecodeNone")]].map(([v, l]) => html`<button type="button" aria-pressed=${d.tcp_decode === v ? "true" : "false"} @click=${() => this._set({ tcp_decode: v })}>${l}</button>`)}</div>
          <span class="hint">${t(d.tcp_decode === "http" ? "tcpDecodeHttpHint" : "tcpDecodeNoneHint")}</span>${this._err("tcp_decode")}</div>
        ${d.tcp_decode === "http" ? this._input("request_timeout_ms", t("tcpTimeout"), { number: true, hint: t("tcpTimeoutHint") }) : ""}
      </section>
      <section class="card" aria-labelledby="t-net">
        <div><h2 id="t-net">${t("ifNetOnly")}</h2><p class="hint" style="margin-top:4px">${t("ifNetSub")}</p></div>
        <div class="grid2">${this._input("port", t("port"), { number: true, hint: t("portHint") })}${this._input("max_clients", t("maxClients"), { number: true, hint: t("tcpMaxHint") })}</div>
        ${this._input("remaddr", t("allowed"), { mono: true, hint: t("remaddrHint") })}
        ${this._input("bind", t("bind"), { mono: true, hint: t("bindHint") })}
        <span class="hint">${this._follows(d)}</span>${this._bindWarn(d)}
        <div class="opts">${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}</div>
        <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}</div>
        ${this._trace()}
      </section>`;
  }

  _tcpPreview() {
    const d = this.draft;
    return html`<section class="card" aria-labelledby="t-prev">
      <div><h2 id="t-prev">${t("mbPreview")}</h2></div>
      <ol class="flow">
        <li><b>${tn("mbFlowClients", d.max_clients, { n: d.max_clients })}</b><span class="hint">TCP → ${t("port")} ${d.port}</span></li>
        <li><b>${d.tcp_decode === "http" ? "HTTP" : "TCP"}</b><span class="hint mono" style="overflow-wrap:anywhere">${d.host || "–"}:${d.host_port}</span></li>
      </ol>
      ${this._errorList()}
    </section>`;
  }

  _modbusPreview() {
    const d = this.draft;
    const target = onBus(d) ? `${d.device || "–"} · ${d.baud} ${d.data_bits}${d.parity.toUpperCase()}${d.stop_bits}` : `${d.host || "–"}:${d.host_port}`;
    return html`<section class="card" aria-labelledby="t-prev">
      <div><h2 id="t-prev">${t("mbPreview")}</h2><p class="hint" style="margin-top:4px">${t("mbPreviewSub")}</p></div>
      <ol class="flow">
        <li><b>${tn("mbFlowClients", d.max_clients, { n: d.max_clients })}</b><span class="hint">Modbus TCP → ${t("port")} ${d.port}</span></li>
        <li><b>${t("mbFlowQueue")}</b><span class="hint">${t("mbFlowQueueSub", { ms: d.request_timeout_ms, r: retriesText(d.retries) })}</span></li>
        <li><b>${t(`link_${d.link}`)}</b><span class="hint mono" style="overflow-wrap:anywhere">${target}</span></li>
      </ol>
      ${this._follows(d) ? html`<div class="note info">${this._follows(d)}</div>` : ""}
      ${this._errorList()}
    </section>`;
  }

  _deviceLabel(d) {
    const what = [d.manufacturer, d.product].filter(Boolean).join(" ") || d.driver || d.tty;
    const serial = d.serial ? `${t("serialNo")} ${d.serial}` : t("noSerial");
    const used = d.used_by && d.used_by !== this.draft.name ? ` (${t("usedBy", { n: d.used_by })})` : "";
    const kind = usbKind(d) ? ` · ${t(`usb_${usbKind(d)}`)}` : "";
    return `${what}${kind} · ${serial} · ${d.tty}${used}`;
  }

  render() {
    const d = this.draft;
    if (!d) return skeleton("edit");
    const devices = this.state.devices;
    const chosen = devices.find((x) => x.stable === d.device || x.by_id.includes(d.device) || x.by_path.includes(d.device));
    const advancedCount = changedCount(d, [...ADVANCED, "local", "chardelay", "meter_entities", "dtr", "rts", "rs485", "timeout", "connector_retry_time", "banner", "openstr", "closestr", "extra", "trace"]);
    const isNew = !d.id;
    return html`
      <p class="crumb"><a href="#/connections">${t("connectionsTitle")}</a> › ${isNew ? t("newConnection") : d.name}</p>
      <h1 style="margin:12px 0 20px">${isNew ? t("newConnection") : t("editConnection")}</h1>
      <div class="cols"><form class="main-col" @submit=${this._save} novalidate>
        ${isNew ? html`<section class="card" aria-labelledby="t-kind">
          <div><h2 id="t-kind">${t("kind")}</h2><p class="hint" style="margin-top:4px">${t("kindSub")}</p></div>
          <div class="choices">${["serial", "modbus", "enocean", "onewire", "tcp"].map((k) => html`<button type="button" class="choice" aria-pressed=${d.kind === k ? "true" : "false"}
            @click=${() => this._kind(k)}><b style="font-weight:500;display:flex;align-items:center;gap:8px">${icon(k, 18)}${t(`kind_${k}`)}</b><span class="hint">${t(`kindsub_${k}`)}</span></button>`)}</div>
        </section>` : ""}
        ${d.kind !== "serial" ? html`${d.kind === "enocean" ? this._eoTemplates() : d.kind === "modbus" ? this._mbProfiles() : ""}<section class="card" aria-labelledby="t-base">
          <h2 id="t-base">${t("basics")}</h2>
          ${this._input("name", t("name"))}
        </section>${d.kind === "tcp" ? this._tcpSections() : d.kind === "modbus" ? this._modbusSections(chosen) : d.kind === "onewire" ? this._onewireSections() : this._enoceanSections(chosen)}` : html`
        ${this._tplCard("t-tpl", t("template"), t("templateSub"), Object.keys(TEMPLATES), (k) => this._serialTemplate(k))}

        <section class="card" aria-labelledby="t-base">
          <h2 id="t-base">${t("basics")}</h2>
          ${this._input("name", t("name"), { hint: t("deviceSub") })}
        </section>

        <section class="card" aria-labelledby="t-dev">
          <h2 id="t-dev">${t("devicePick")}</h2>
          <div class="fld"><span class="lbl" id="l-source">${t("dataSource")}</span>
            <div class="seg" role="group" aria-labelledby="l-source">${["device", "tcp"].map((v) => html`<button type="button" aria-pressed=${d.source === v ? "true" : "false"}
              @click=${() => this._set(v === "device" ? { source: v, device: d.device || this._autoPick(STICKS.includes(d.template) ? d.template : "") } : { source: v, host_port: d.host_port === 502 ? 8888 : d.host_port })}>${t(`source_${v}`)}</button>`)}</div>
            <span class="hint">${t(`sourcesub_${d.source}`)}</span>${this._err("source")}</div>
          ${d.source === "tcp" ? html`<div class="grid2">${this._input("host", t("mbHost"), { mono: true })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`
            : this._devicePicker(chosen)}
        </section>

        ${d.source === "tcp" ? "" : html`<section class="card" aria-labelledby="t-if">
          <div><h2 id="t-if">${t("ifSerial")}</h2><p class="hint" style="margin-top:4px">${t("ifSerialSub", { f: `${d.baud} ${d.data_bits}${d.parity.toUpperCase()}${d.stop_bits}` })}</p></div>
          <div class="grid2">${this._serialFormat()}</div>
        </section>`}

        <section class="card" aria-labelledby="t-net">
          <div><h2 id="t-net">${t("ifNetOnly")}</h2><p class="hint" style="margin-top:4px">${t("ifNetSub")}</p></div>
          <div class="grid2">
            ${this._input("port", t("port"), { number: true, hint: t("portHint") })}
            ${this._input("max_clients", t("maxClients"), { number: true, hint: t("maxClientsHint") })}
          </div>
          <div class="fld"><span class="lbl" id="l-mode">${t("mode")}</span>
            <div class="seg" role="group" aria-labelledby="l-mode">${["raw", "rfc2217", "telnet"].map((m) => html`<button type="button" aria-pressed=${d.mode === m ? "true" : "false"} @click=${() => this._set({ mode: m })}>${m === "rfc2217" ? "RFC2217" : m}</button>`)}</div>
            <span class="hint">${t(`mode_${d.mode}`)}</span></div>
          ${this._input("remaddr", t("allowed"), { mono: true, hint: STICKS.includes(d.template) ? `${t("remaddrHint")} ${t("remaddrZwave")}` : t("remaddrHint") })}
          ${this._input("bind", t("bind"), { mono: true, hint: t("bindHint") })}
          <span class="hint">${this._follows(d)}</span>${this._bindWarn(d)}
        </section>

        <section class="card" aria-labelledby="t-adv">
          <button type="button" class="toggle-head" aria-expanded=${this.advanced ? "true" : "false"} @click=${() => { this.advanced = !this.advanced; }}>
            <span><h2 id="t-adv">${t("advanced")}</h2><span class="hint">${t("advancedSub")}</span></span>
            <span class="chip">${advancedCount ? t("tuningSet", { n: advancedCount }) : t("tuningNone")} · ${this.advanced ? t("closeA") : t("open")}</span></button>
          ${this.advanced ? html`
            <fieldset><legend>${t("appSide")}</legend>
              <div class="opts">${this._check("keep_open")}${this._check("meter_entities")}</div>
              ${d.meter_entities ? html`<span class="hint">${t("meterEntitiesHint")}</span>` : ""}
              ${this._trace()}</fieldset>
            <fieldset><legend>${t("serialSide")}</legend>
              <div class="opts">${["local", "rtscts", "xonxoff", "hangup_when_done", "nobreak"].map((k) => this._check(k))}
                ${chosen && chosen.ftdi || d.low_latency ? this._check("low_latency") : ""}</div>
              <div class="grid2">
                ${["dtr", "rts"].map((k) => html`<label class="fld"><span class="lbl">${t(k)}</span><select class="inp" @change=${(e) => this._set({ [k]: e.target.value })}>
                  ${[["", t("lineDefault")], ["on", t("on")], ["off", t("off")]].map(([v, l]) => html`<option value=${v} .selected=${d[k] === v}>${l}</option>`)}</select></label>`)}
                ${this._input("rs485", t("rs485"), { mono: true, hint: t("rs485Hint") })}
              </div></fieldset>
            <fieldset><legend>${t("connectionSide")}</legend>
              <div class="opts">
                ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: html`${t("rowIdleHint")} <span class="mono">timeout</span>` })}
                ${this._row("connector_retry_time", t("rowRetry"), { unit: "s", hint: html`${t("rowRetryHint")} <span class="mono">connector-retry-time</span>` })}
                ${this._check("kickolduser")}${this._check("chardelay")}</div>
              <div class="grid2">${this._input("banner", t("banner"))}${this._input("openstr", t("openstr"), { mono: true })}${this._input("closestr", t("closestr"), { mono: true })}</div>
            </fieldset>
            <fieldset><legend>${t("tcpSide")}</legend>
              <div class="opts">${this._check("nodelay")}</div>
            </fieldset>
            <label class="fld"><span class="lbl">${t("extra")}</span>
              <textarea class="inp mono" rows="3" .value=${this.extraRaw} aria-invalid=${this._shown().extra ? "true" : "false"}
                @input=${(e) => { this.extraRaw = e.target.value; this._set({ extra: parseExtra(e.target.value) }); }}></textarea>
              ${this._err("extra")}<span class="hint">${t("extraHint")}</span></label>` : ""}
        </section>

        <section class="card" aria-labelledby="t-app">
          <h2 id="t-app">${t("alerts")}</h2>
          <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}${this._check("stuck_disconnect")}</div>
          <div class="opts">${this._row("silence_minutes", t("rowSilence"), { unit: "min", on: 30, hint: t("rowSilenceHint") })}</div>
          ${d.silence_minutes || d.silence_restart ? html`<div class="grid2">
            <label class="fld"><span class="lbl">${t("silenceRestart")}</span><select class="inp" aria-invalid=${this._shown().silence_restart ? "true" : "false"} @change=${(e) => this._set({ silence_restart: e.target.value })}>
              ${["", "restart", ...(d.source === "device" || d.silence_restart === "usb" ? ["usb"] : [])].map((v) => html`<option value=${v} .selected=${(d.silence_restart || "") === v}>${t(`silenceRestart_${v || "off"}`)}</option>`)}</select>
              ${this._err("silence_restart")}<span class="hint">${t("silenceRestartHint")}</span></label></div>` : ""}
        </section>`}

        ${d.kind === "onewire" ? "" : html`<section class="card" aria-labelledby="t-power">
          <div><h2 id="t-power">${t("powerTitle")}</h2><p class="hint" style="margin-top:4px">${t("powerSub")}</p></div>
          <label class="fld"><span class="lbl">${t("powerSwitch")}</span>
            <input class="inp mono" list="dp-switches" placeholder="switch.usb_hub" aria-invalid=${this._shown().power_switch ? "true" : "false"} .value=${d.power_switch || ""} @input=${(e) => this._set({ power_switch: e.target.value.trim() })}>
            <datalist id="dp-switches">${(this.switches || []).map((s) => html`<option value=${s}></option>`)}</datalist>
            ${this._err("power_switch")}<span class="hint">${t("powerSwitchHint")}</span></label>
        </section>`}

        <section class="card" aria-labelledby="t-on">
          <div class="fold"><div><h2 id="t-on">${isNew ? t("startNow") : t("enabled")}</h2><p class="hint" style="margin-top:4px">${isNew ? t("startNowSub") : t("enabledSub")}</p></div>
            ${toggle(d.enabled, isNew ? t("startNow") : t("enabled"), (v) => this._set({ enabled: v }))}</div>
        </section>

        ${d.kind === "tcp" ? this._tcpPreview() : d.kind === "modbus" ? this._modbusPreview() : d.kind === "enocean" ? this._enoceanPreview() : d.kind === "onewire" ? this._onewirePreview() : html`<section class="card" aria-labelledby="t-prev">
          <div class="fold"><div><h2 id="t-prev">${t("preview")}</h2><p class="hint" style="margin-top:4px">${t("previewSub")}</p></div>
            <button type="button" class="btn btn-g arrow" aria-expanded=${this.yamlOpen ? "true" : "false"} @click=${() => { this.yamlOpen = !this.yamlOpen; }}>${this.yamlOpen ? t("closeA") : t("open")}</button></div>
          ${this.yamlOpen ? html`<div class="code" style="white-space:pre-wrap">${this.yaml ? this.yaml.replace(/([,;])(?=\S)/g, "$1\u200b") : "…"}</div>` : ""}
          ${this._errorList()}
        </section>`}

        <div class="actions">
          ${isNew ? "" : html`<button type="button" class="btn btn-d" @click=${this._delete}>${t("delete")}</button>`}
          ${this._dirty() ? html`<span class="chip warn">${t("unsaved")}</span>` : ""}
          ${this._effects(isNew)}
          <div style="display:flex;gap:8px;margin-left:auto">
            <a class="btn btn-g" href=${isNew ? "#/connections" : `#/connection/${d.id}`} @click=${(e) => this._cancel(e, isNew ? "#/connections" : `#/connection/${d.id}`)}>${t("cancel")}</a>
            <button type="submit" class="btn btn-p" ?disabled=${this.saving}>${t("save")}</button>
          </div>
        </div>
      </form></div>`;
  }
}
