import { css, html } from "lit";
import { api, saveConnection } from "../api.js";
import { Page } from "../app.js";
import { DEFAULTS as ENOCEAN, HA_ONLY, MODELS, TEMPLATES as EO_TEMPLATES } from "../enocean.js";
import { fieldError, fieldName, retriesText, t, tn } from "../i18n.js";
import { PROFILES } from "../modbus.js";
import { DEFAULTS as ONEWIRE, LINK_PORT, OWSERVER_PORT } from "../onewire.js";
import { deviceName, uniqueName } from "../names.js";
import { pickDevice, usbKind } from "../usb.js";
import { clientLimit, confirmDialog, copyText, effectsText, icon, navigate, proxyTarget, settingRow, skeleton, switchRow, toggle, wholeNumber, withUnit, webAddress } from "../ui.js";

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
  replay_faults: true, replay_name: "", test_entities: false, fallback: "", fallback_trigger: "probe", fallback_return: "auto", fallback_listen: false, fallback_probe_s: 10, fallback_misses: 3, fallback_stable_s: 60,
  owserver_cache_s: 15, link_protocol: "link", http_port: 0, tcp_decode: "", single_connection: false,
  tls_device: false, tls_verify: "pin", tls_app: false, tls_cert: "own", tls_ssl_cert: "fullchain.pem", tls_ssl_key: "privkey.pem",
};
// new Modbus connections: only Home Assistant (127.0.0.1) and the other apps may write,
// as the app does for one that names nobody (MODBUS_WRITE_CLIENTS in model.py)
const MODBUS = { kind: "modbus", template: "modbus", link: "tcp", max_clients: 10, mode: "raw", keep_open: false, stuck_disconnect: false, silence_minutes: 0, silence_restart: "",
  write_access: "listed", write_clients: "127.0.0.1, 172.30.32.0/23" };

// Z-Wave and Zigbee sticks and coordinators have no login and take commands: by default only Home Assistant
// and the other apps (ZWAVE_CLIENTS in model.py, for one that names nobody)
const ZWAVE_CLIENTS = "127.0.0.1, 172.30.32.0/23";

// a TCP forwarder: a device in the network, read as HTTP by default (the usual case)
const TCP_TEMPLATES = {
  tcp: { host_port: 80, tcp_decode: "http", request_timeout_ms: 10000, max_clients: 10, tls_device: false, tls_app: false, single_connection: false },
  // a Zigbee coordinator in the network: like a stick, only one program may control it, and it may be
  // quiet for long, so no idle limit
  zigbee_tcp: { host_port: 6638, tcp_decode: "", tls_device: false, tls_app: false, single_connection: true, timeout: 0, remaddr: ZWAVE_CLIENTS },
};
const TCP = { kind: "tcp", template: "tcp", link: "tcp", ...TCP_TEMPLATES.tcp, mode: "raw",
  keep_open: false, stuck_disconnect: false, silence_minutes: 0, silence_restart: "" };

const LINKS = ["tcp", "rtu", "rtu_tcp", "rtu_listen"];
const onBus = (d) => d.link === "rtu" || d.link === "rtu_listen"; // a serial adapter of this host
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
const ENOCEAN_BAUDS = [9600, 19200, 57600, 115200];
const BUS_GATEWAYS = ["fam14", "fgw14_usb"]; // on the RS485 bus of the series 14, not radio only

const extraText = (pairs) => pairs.map(([k, v]) => `${k}: ${v}`).join("\n");
const parseExtra = (text) => text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
  const i = l.indexOf(":");
  return i < 0 ? [l, ""] : [l.slice(0, i).trim(), l.slice(i + 1).trim()];
});
/** Who may write to a Modbus or 1-Wire connection, as the proxy decides it (modbus.py may_write):
 *  "only these" with nobody listed lets nobody write, and the registers limit any rule. */
function writeRule(c) {
  const listed = c.write_access === "listed", empty = listed && !(c.write_clients || "").trim();
  if (c.write_access === "none" || empty) return t(empty ? "waListedEmpty" : "wa_none");
  const rule = listed ? html`${t("wa_listed")} · <span class="mono">${c.write_clients}</span>` : t("waAllEffective");
  const limited = c.write_registers ? html`${rule} · ${t("mbWriteRegsShort", { r: c.write_registers })}` : rule;
  const own = (c.write_rules || "").split("\n").filter((l) => l.trim()).length;
  return own ? html`${limited} · ${t("mbWriteRulesShort", { n: own })}` : limited;
}

const fieldErrors = (errors) => Object.fromEntries(Object.entries(errors || {}).map(([k, v]) => [k.replace(/^connections\.\d+\./, ""), v]));

export class EditPage extends Page {
  static properties = {
    switches: { state: true }, state: { attribute: false }, connectionId: {}, sub: { attribute: false },
    draft: { state: true }, errors: { state: true }, yaml: { state: true }, opened: { state: true }, step: { state: true }, made: { state: true }, copied: { state: true },
    otherDevice: { state: true }, saving: { state: true }, effects: { state: true }, extraRaw: { state: true }, touched: { state: true }, warnings: { state: true },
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
    .grpcard { gap: 0; padding-top: 16px; padding-bottom: 8px; }
    .grpcard > h2 { margin-bottom: 4px; }
    .sec + .sec { border-top: 1px solid var(--line-2); }
    .sec h3 { margin: 0; font-size: calc(14px * var(--fs, 1)); font-weight: 400; }
    .sec-head { all: unset; box-sizing: border-box; display: grid; grid-template-columns: minmax(0, 220px) minmax(0, 1fr) auto; align-items: center; gap: 2px 16px; width: 100%; min-height: 52px; padding: 8px 0; cursor: pointer; }
    .sec { scroll-margin-top: 84px; } /* below the page header, which stays in view */
    .sec-head:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; border-radius: 6px; }
    .sec-head:hover .sec-act { text-decoration: underline; }
    .sec-t { font-weight: 500; }
    .sec-sum { color: var(--muted); overflow-wrap: anywhere; min-width: 0; }
    .sec-act { color: var(--accent); font-weight: 500; font-size: calc(13px * var(--fs, 1)); }
    .sec-web { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: baseline; margin: -10px 0 0 236px; padding-bottom: 10px; overflow-wrap: anywhere; font-size: calc(13px * var(--fs, 1)); }
    @media (max-width: 700px) { .sec-web { margin-left: 0; } }
    .sec-body { display: flex; flex-direction: column; gap: 12px; padding: 4px 0 16px; }
    .sec-body[hidden] { display: none; }
    @media (max-width: 700px) {
      .sec-head { grid-template-columns: minmax(0, 1fr) auto; }
      .sec-t { grid-column: 1; grid-row: 1; } .sec-act { grid-column: 2; grid-row: 1 / span 2; } .sec-sum { grid-column: 1; grid-row: 2; }
    }
    .fact { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: calc(13px * var(--fs, 1)); overflow-wrap: anywhere; }
    .fact > :first-child { color: var(--muted); }
    .quick { display: flex; flex-wrap: wrap; gap: 8px; }
    .quick.end { margin-left: auto; }
    .steps { list-style: none; margin: 0 0 20px; padding: 0; display: flex; flex-wrap: wrap; gap: 8px 24px; }
    .steps li { display: flex; align-items: center; gap: 8px; color: var(--muted); }
    .steps li[aria-current="step"] { color: var(--text); font-weight: 500; }
    .steps .num { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; border: 1px solid var(--input-line); font-size: calc(13px * var(--fs, 1)); }
    .steps li[aria-current="step"] .num { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
    .steps li.done .num { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-hover); }
    .found { list-style: none; margin: 0; padding: 0; }
    .found li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; padding: 10px 0; border-top: 1px solid var(--line-2); }
    .found .what { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; flex: 1 1 260px; min-width: 0; }
    .found .what b { font-weight: 500; }
    .found .what .hint { flex-basis: 100%; overflow-wrap: anywhere; }
    .chosen { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 20px; }
    :host { max-width: 960px; }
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
      .btn, .seg button, .choice, .sec-head { min-height: 44px; }
      /* a new connection: "create and start" first, the way back is the breadcrumb */
      .actions .cancel { display: none; }
      .actions .quick.end { flex: 1 1 100%; justify-content: flex-end; }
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
    else if (changed.has("sub") && this.sub) { this._open(this.sub); this._jump = this.sub; }
    else if (changed.has("state")) this._sync();
  }

  /** The form lives on in the connection's tab while other things change the connection (the switch,
   * recording, tools): what was not edited here follows, what was edited stays. */
  _sync() {
    const now = this.draft?.id && this.connection(this.draft.id);
    if (!now) return;
    const orig = JSON.parse(this._orig), draft = { ...this.draft };
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    let changed = false;
    for (const key of Object.keys(orig)) {
      if (same(now[key], orig[key])) continue;
      if (same(draft[key], orig[key])) {
        draft[key] = now[key];
        if (key === "extra") this.extraRaw = extraText(now.extra);
        if (key === "device") this.otherDevice = !!now.device && !this.state.devices.some((d) => d.stable === now.device || d.by_id.includes(now.device) || d.by_path.includes(now.device));
      }
      orig[key] = now[key];
      changed = true;
    }
    if (!changed) return;
    this._orig = JSON.stringify(orig);
    this.draft = draft;
    this._preview();
  }

  /** "Discard" in the tab: back to what is saved. */
  _reset() {
    this.discard();
    this.draft = undefined;
    const opened = this.opened;
    this._load();
    this.opened = opened;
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
    this.opened = new Set(this.sub ? [this.sub] : []);
    this._jump = this.sub;
    this._openedFor = "";
    this._drafts = {};
    this.step = 1;
    this.picked = "";
    if (!existing) this._suggestName();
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
    if (kind === "tcp") return { ...TCP, port: this._autoPortFrom(8080), device: "" };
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

  /** The first free port from this one on, remembered so a template picked later may replace it but never one typed by hand. */
  _autoPortFrom(port) {
    const ports = this.state.connections.map((c) => c.port);
    while (ports.includes(port)) port++;
    this._autoPort = port;
    return port;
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
    const base = d.kind === "tcp" ? t(d.template === "zigbee_tcp" ? "nameTpl_zigbee" : "kind_tcp") : d.kind === "onewire" ? t("kind_onewire") : d.kind === "enocean" ? fromDevice || (d.template && d.template !== "enocean" ? t(`tpl_${d.template}`) : t("kind_enocean"))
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
    // what was filled in for a kind comes back when it is chosen again
    this._drafts[this.draft.kind] = this.draft;
    const kept = this._drafts[kind];
    this._set(kept || { ...DEFAULTS, ...this._fresh(kind), name: this.draft.name, enabled: this.draft.enabled });
    this.touched = new Set(); // a new connection: no errors before typing
    if (kept) return;
    if (kind === "modbus" && this.draft.name === this._auto) this.draft = { ...this.draft, name: "" }; // a serial suggestion says nothing about it
    this._suggestName();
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
    // the list of errors names the fields as their labels do, which are only there once drawn
    const listed = Object.keys(this._shown()).join();
    if (listed !== this._listed) { this._listed = listed; this.requestUpdate(); }
    // an error in a field of a closed section opens it (once for each set of errors: closed again by hand, it stays closed)
    const keys = Object.keys(this._shown()).join();
    if (keys !== this._openedFor) {
      this._openedFor = keys;
      const shut = Object.keys(this._shown()).map((k) => this.renderRoot.querySelector(`#e-${k}`)?.closest(".sec")?.dataset.sec).filter((k) => k && !this.opened.has(k));
      if (shut.length) this.opened = new Set([...this.opened, ...shut]);
    }
    if (!this._jump) return;
    const target = this.renderRoot.querySelector(`[data-sec="${this._jump}"]`);
    if (!target) return;
    this._jump = "";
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

  async _save(e, enabled = true) {
    e.preventDefault();
    if (this.saving) return;  // a double click or a repeated Enter: one request, not two
    this.saving = true;
    if (!this.draft.id && this.draft.enabled !== enabled) this.draft = { ...this.draft, enabled };
    if (!(await this._confirmFallback())) { this.saving = false; return; }
    this.touched = new Set(Object.keys(DEFAULTS));
    const sent = this.draft;  // what is typed while the save is on its way stays unsaved
    try {
      const result = await saveConnection(sent);
      let text = result.rebuilt.length ? t("savedRebuilt", { n: result.rebuilt.join(", ") }) : t("saved");
      if (result.disconnected.length) text += t("savedReconnect", { n: result.disconnected.join(", ") });
      this.toast(text);
      this.refresh();
      this._orig = JSON.stringify(sent); // saved: leaving the form asks nothing
      if (!sent.id) { this.discard(); this.made = result.id; this._toStep(3); }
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
    if (!(await confirmDialog(this, t("deleteConfirm", { n: d.name }) + note, t("delete"), { danger: true })) || this.draft.id !== d.id) return;
    try {
      await api(`api/connections/${d.id}`, { method: "DELETE" });
      this.toast(t("connDeleted", { n: d.name }));
      this.refresh();
      this.discard(); // deleted: the unsaved changes went with it, leaving asks nothing
      this.dispatchEvent(new CustomEvent("dp-focus-page", { bubbles: true, composed: true }));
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
      return box?.querySelector(".lbl, legend")?.textContent.trim() || fieldName(k);
    };
    return html`<div class="note bad errlist"><b>${t("errorsTitle")}</b><ul>${shown.map(([k, v]) => html`<li><button type="button" class="tofield"
      @click=${() => this._toField(k)}>${label(k)}</button>: ${fieldError(v)}</li>`)}</ul></div>`;
  }

  /** Values suggested elsewhere on the page: filled in, not saved, with their section opened. */
  async suggest(patch, sec) {
    this._set(patch);
    this._open(sec);
    await this.updateComplete;
    const box = this.renderRoot.querySelector(`[data-sec="${sec}"]`);
    box?.scrollIntoView({ behavior: "smooth", block: "start" });
    box?.querySelector(`input[aria-describedby~="e-${Object.keys(patch)[0]}"]`)?.focus({ preventScroll: true });
  }

  /** To a field with an error: opens its section, scrolls to it and focuses it. */
  async _toField(key) {
    const at = this.renderRoot.querySelector(`#e-${key}`);
    const sec = at?.closest(".sec")?.dataset.sec;
    if (sec) { this._open(sec); await this.updateComplete; }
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
    const said = w && (key === "register_entities" ? t("tcNotRecorded", { lines: w }) : t("portWarn", { w: fieldError(w) }));
    return w ? html`<span class="hint" id="e-${key}" style="color:var(--warn)">${said}</span>` : "";
  }

  _input(key, label, { type = "text", hint = "", mono = false, number = false, disabled = false, unit = "" } = {}) {
    const value = this.draft[key];
    return html`<label class="fld"><span class="lbl">${label}</span>
      ${withUnit(html`<input class="inp ${mono ? "mono" : ""}" type=${type} .value=${String(value ?? "")} inputmode=${number ? "numeric" : "text"} ?disabled=${disabled}
        aria-invalid=${this._shown()[key] ? "true" : "false"} aria-describedby="e-${key}"
        @input=${(e) => this._set({ [key]: number ? wholeNumber(e, value) : e.target.value })}>`, unit)}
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

  _trace() {
    const d = this.draft;
    return html`<label class="fld"><span class="lbl">${t("traceMode")}</span><select class="inp" @change=${(e) => this._set({ trace: e.target.value })}>
      ${["off", "rx", "tx", "both"].map((v) => html`<option value=${v} .selected=${d.trace === v}>${t(d.kind === "modbus" || d.kind === "onewire" ? `trmb_${v}` : `tr_${v}`)}</option>`)}</select></label>`;
  }

  /** Units that live on other Modbus connections: one port for several devices. */
  _routes(d) {
    const others = this.state.connections.filter((c) => c.kind === "modbus" && c.id !== d.id && !c.unit_routes && !c.test);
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

  /** Units sent on to another connection: a write must pass that connection's rule too. */
  _routedWrites(c) {
    const targets = [...new Set((c.unit_routes || "").split(/[,;\s]+/).filter(Boolean).map((item) => item.split("=")[1]?.split(":")[0]))];
    return targets.map((id) => {
      const other = this.state.connections.find((x) => x.id === id);
      return other ? html`<br>${t("mbRouteWrite", { n: other.name })} ${writeRule(other)}` : "";
    });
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

  // ---- the pieces of the form -------------------------------------------------------------

  /** One setting area as a row with its summary; its fields open below. They are always in the
   * page (only hidden), so an error finds its field and nothing typed is lost. */
  _sec(key, title, summary, body) {
    const web = key === "device" ? webAddress(this.draft) : ""; // the section that names the device
    const open = this.opened.has(key);
    return html`<div class="sec" data-sec=${key}>
      <h3><button type="button" class="sec-head" id="h-${key}" aria-expanded=${open ? "true" : "false"} aria-controls="s-${key}" @click=${() => this._open(key, !open)}>
        <span class="sec-t">${title}</span><span class="sec-sum">${summary}</span><span class="sec-act">${open ? t("closeA") : t("changeBtn")}</span></button></h3>
      ${web ? html`<p class="sec-web"><a href=${web} target="_blank" rel="noopener">${t("webUi")} ${icon("external", 14)}</a> <span class="hint">${web}</span></p>` : ""}
      <div class="sec-body" id="s-${key}" role="group" aria-labelledby="h-${key}" ?hidden=${!open}>${body}</div></div>`;
  }

  _open(key, open = true) {
    const next = new Set(this.opened);
    if (open) next.add(key); else next.delete(key);
    this.opened = next;
  }

  _group(title, ...rows) {
    return html`<section class="card grpcard" aria-label=${title}><h2>${title}</h2>${rows}</section>`;
  }

  /** A read-only fact below a section's fields (what the app found, not a setting). */
  _fact(label, value) {
    return html`<p class="fact"><span>${label}</span><span>${value}</span></p>`;
  }

  /** What differs from the default among these, as words; "Standard" when nothing does. */
  _diffs(items) {
    const d = this.draft;
    const out = items.filter(([k]) => JSON.stringify(d[k] ?? "") !== JSON.stringify(DEFAULTS[k] ?? ""))
      .map(([k, label, fmt]) => (fmt ? `${t(label)} ${fmt(d[k])}` : t(label)));
    return out.length ? out.join(" · ") : t("secStd");
  }

  _netSummary(d) {
    return `${t("port")} ${d.port}${d.kind === "serial" ? ` · ${d.mode}` : ""} · ${this._who(d)}`;
  }

  /** Who may connect, in a few words. */
  _who(d) {
    const s = this.state.settings;
    const bind = d.bind ? `${t("bind")} ${d.bind} · ` : "";
    if (d.bind && (d.bind.startsWith("127.") || d.bind === "::1")) return bind + (d.remaddr ? t("whoOwn", { a: d.remaddr }) : t("listen_local"));
    if (d.remaddr) return bind + t("whoOwn", { a: d.remaddr });
    if (s.listen !== "lan") return bind + t(`listen_${s.listen}`);
    const nets = (s.lan_networks || "").split(/[\s,;]+/).filter(Boolean).map((x) => (x === "own" ? this.state.lan_net || t("lanOwn") : x));
    return bind + (nets.length ? t("listen_lan_n", { nets: nets.join(", ") }) : t("listen_lan_none"));
  }

  /** The allowed clients with their shortcuts, and what the network setting makes of an empty field. */
  _remaddrField() {
    const d = this.draft, resting = d.kind === "enocean" && !!this._mainOf();
    const hint = d.kind === "enocean" ? t("eoAllowedHint") : d.kind === "serial" && STICKS.includes(d.template) ? `${t("remaddrHint")} ${t("remaddrZwave")}` : t("remaddrHint");
    const quick = (d.kind === "enocean" && !resting) || d.kind === "onewire";
    return html`${this._input("remaddr", t("allowed"), { mono: true, hint, disabled: resting })}
      ${quick && (d.remaddr !== HA_ONLY || d.remaddr) ? html`<div class="quick">
        ${d.remaddr !== HA_ONLY ? html`<button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: HA_ONLY })}>${t("eoHaOnly")}</button>` : ""}
        ${d.remaddr ? html`<button type="button" class="btn btn-g" @click=${() => this._set({ remaddr: "" })}>${t("eoFollowGlobal")}</button>` : ""}</div>` : ""}`;
  }

  _followsNote() {
    return html`<span class="hint">${this._follows(this.draft)}</span>${this._bindWarn(this.draft)}`;
  }

  _bindField() {
    return this._input("bind", t("bind"), { mono: true, hint: t("bindHint"), disabled: this.draft.kind === "enocean" && !!this._mainOf() });
  }

  _portField() {
    const d = this.draft;
    const [label, hint] = { modbus: ["mbPort", "mbPortHint"], enocean: ["eoPort", "eoPortHint"], onewire: ["owPort", "owPortHint"] }[d.kind] || ["port", "portHint"];
    return this._input("port", t(label), { number: true, hint: t(hint), disabled: d.kind === "enocean" && !!this._mainOf() });
  }

  _maxField() {
    const d = this.draft;
    const [label, hint] = { modbus: ["maxClients", "mbClientsHint"], enocean: ["maxClients", "eoClientsHint"], onewire: ["owMaxClients", "owMaxClientsHint"], tcp: ["maxClients", "tcpMaxHint"] }[d.kind] || ["maxClients", "maxClientsHint"];
    return this._input("max_clients", t(label), { number: true, hint: t(hint), disabled: d.kind === "enocean" && !!this._mainOf() });
  }

  _powerFields() {
    const d = this.draft;
    return html`<p class="hint">${t("powerSub")}</p>
      <label class="fld"><span class="lbl">${t("powerSwitch")}</span>
        <input class="inp mono" list="dp-switches" placeholder="switch.usb_hub" aria-invalid=${this._shown().power_switch ? "true" : "false"} .value=${d.power_switch || ""} @input=${(e) => this._set({ power_switch: e.target.value.trim() })}>
        <datalist id="dp-switches">${(this.switches || []).map((s) => html`<option value=${s}></option>`)}</datalist>
        ${this._err("power_switch")}<span class="hint">${t("powerSwitchHint")}</span></label>`;
  }

  _watchGroup(chosen) {
    const d = this.draft;
    if (d.link === "recording") return ""; // no notifications, no power switch: it records on its tab
    const serial = d.kind === "serial";
    const alerts = [["notify_missing", "o_notify_missing"], ["notify_no_client", "o_notify_no_client"], ...(serial ? [["stuck_disconnect", "o_stuck_disconnect"]] : [])]
      .filter(([k]) => d[k]).map(([, label]) => t(label));
    if (serial && d.silence_minutes) alerts.push(`${t("rowSilence")} ${d.silence_minutes} min`);
    return this._group(t("grpWatch"),
      this._sec("alerts", t("alerts"), alerts.length ? alerts.join(" · ") : t("secNone"), html`
        <div class="opts">${this._check("notify_missing")}${this._check("notify_no_client")}${serial ? this._check("stuck_disconnect") : ""}</div>
        ${serial ? html`<div class="opts">${this._row("silence_minutes", t("rowSilence"), { unit: "min", on: 30, hint: t("rowSilenceHint") })}</div>
          ${d.silence_minutes || d.silence_restart ? html`<div class="grid2">
          <label class="fld"><span class="lbl">${t("silenceRestart")}</span><select class="inp" aria-invalid=${this._shown().silence_restart ? "true" : "false"} @change=${(e) => this._set({ silence_restart: e.target.value })}>
            ${["", "restart", ...(d.source === "device" || d.silence_restart === "usb" ? ["usb"] : [])].map((v) => html`<option value=${v} .selected=${(d.silence_restart || "") === v}>${t(`silenceRestart_${v || "off"}`)}</option>`)}</select>
            ${this._err("silence_restart")}<span class="hint">${t("silenceRestartHint")}</span></label></div>` : ""}` : ""}`),
      d.kind === "onewire" ? "" : this._sec("power", t("powerTitle"), d.power_switch || t("secNoSwitch"), this._powerFields()),
      // an existing connection records on its "Live and recording" tab; there is none for it with the own ser2net.yaml
      d.id && !(serial && this.state.source === "custom") ? "" : this._sec("trace", t("grpTrace"), t(d.kind === "modbus" || d.kind === "onewire" ? `trmb_${d.trace}` : `tr_${d.trace}`), this._trace()));
  }

  _clientHandling(d, rows) {
    const summary = this._diffs([["timeout", "rowIdle", (v) => `${v} s`], ["kickolduser", "rowKick"], ...(d.kind === "serial" ? [["connector_retry_time", "rowRetry", (v) => `${v} s`], ["chardelay", "o_chardelay"], ["nodelay", "o_nodelay"], ["banner", "banner"], ["openstr", "openstr"], ["closestr", "closestr"]] : [])]);
    return this._sec("clients", t("secClients"), summary, rows);
  }

  /** Name, and for a new connection nothing else: the template stands above. */
  _nameSection(title, templates) {
    const d = this.draft, tpl = d.template ? t(`tpl_${d.template}`) : t("tplNone");
    return this._sec("name", title, templates ? `${d.name} · ${t("tplCurrent", { t: tpl })}` : d.name, html`
      ${this._input("name", t("name"), d.kind === "serial" ? { hint: t("deviceSub") } : {})}${templates || ""}`);
  }

  // ---- Modbus -----------------------------------------------------------------------------

  _mbTarget(chosen) {
    const d = this.draft;
    return html`<div class="fld"><span class="lbl" id="l-link">${t("mbLink")}</span>
        <div class="seg" role="group" aria-labelledby="l-link">${LINKS.map((l) => html`<button type="button" aria-pressed=${d.link === l ? "true" : "false"}
          @click=${() => this._set(l === "rtu" || l === "rtu_listen" ? { link: l, device_connections: 1, device: d.device || this._autoPick("") } : { link: l })}>${t(`link_${l}`)}</button>`)}</div>
        <span class="hint">${t(`linksub_${d.link}`)}</span></div>
      ${onBus(d) ? html`${this._devicePicker(chosen)}<div class="grid2">${this._serialFormat()}</div>` : html`<div class="grid2">
        ${this._input("host", t("mbHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`}`;
  }

  _modbusGroups(chosen, live) {
    const d = this.draft, c = this.connection(this.connectionId);
    const target = onBus(d) ? `${d.device || "–"} · ${d.baud} ${d.data_bits}${d.parity.toUpperCase()}${d.stop_bits}` : `${d.host || "–"}:${d.host_port}`;
    const pace = [d.link === "rtu_listen" ? `${t("mbListenAge")} ${d.listen_max_age_s} s` : t("mbConf2", { s: Math.round(d.request_timeout_ms / 100) / 10, r: retriesText(d.retries) }),
      d.request_gap_ms ? t("mbGapShort", { ms: d.request_gap_ms }) : "", d.connect_delay_ms ? `${t("rowConnectDelay")} ${d.connect_delay_ms} ms` : "",
      d.device_connections > 1 ? `${t("mbLinks")} ${d.device_connections}` : ""].filter(Boolean).join(" · ");
    const listen = d.link === "rtu_listen", test = d.link === "recording";
    const mqtt = this.state.settings.mqtt_enabled && this.state.mqtt.connected;
    const units = [d.unit_map ? `${t("mbUnitMapShort")} ${d.unit_map}` : "", d.unit_routes ? `${t("mbRoutes")} ${d.unit_routes.split(/[,;\s]+/).filter(Boolean).length}` : ""].filter(Boolean).join(" · ");
    const entities = (d.register_entities || "").split("\n").filter((l) => l.trim()).length;
    return html`
      ${this._group(t("grpDevice"),
        live ? this._nameSection(t(test ? "secName" : "secNameProfile"), test ? "" : this._mbProfiles()) : "",
        this._sec("device", t("mbDevice"), `${t(`link_${d.link}`)}${live ? ` · ${test ? d.replay_name : target}` : ""}`, html`
          ${test ? html`<p class="hint" style="overflow-wrap:anywhere">${t("tcSource", { file: d.replay_name })}. ${t("linksub_recording")}</p>
            <div class="rows">${this._switchRow("replay_faults", t("rpFaults"))}</div>` : live ? this._mbTarget(chosen) : ""}
          ${onBus(d) && c?.tty ? this._fact(t("resolved"), c.tty) : ""}`),
        this._sec("pace", t("secPace"), pace, html`
          ${listen ? html`<div class="grid2">${this._input("listen_max_age_s", t("mbListenAge"), { number: true, unit: "s", hint: t("mbListenAgeHint") })}</div>` : html`<div class="grid2">
            ${this._input("request_timeout_ms", t("mbTimeout"), { number: true, unit: "ms", hint: t("mbTimeoutHint") })}
            ${this._input("retries", t("mbRetries"), { number: true, hint: t("mbRetriesHint") })}</div>`}
          <div class="rows">
            ${test ? "" : this._row("connect_delay_ms", t("rowConnectDelay"), { unit: "ms", hint: onBus(d) ? "" : t("mbConnectDelayHint") })}
            ${this._row("request_gap_ms", t("rowGap"), { unit: "ms", hint: t("rowGapHint") })}
            ${onBus(d) || test ? "" : this._row("device_connections", t("mbLinks"), { hint: t("mbLinksHint") })}
            ${onBus(d) && (chosen && chosen.ftdi || d.low_latency) ? this._switchRow("low_latency", t("rowLowLatency"), t("rowLowLatencyHint")) : ""}
          </div>
          ${c?.device_connections > 1 ? this._fact(t("mbLinksShort"), t("mbLinksVal", { o: c.modbus?.links_open ?? 0, n: c.device_connections })) : ""}`),
        this._sec("cache", t("secCache"), d.cache_ms ? `${d.cache_ms} ms` : t("off"), html`<div class="rows">${this._row("cache_ms", t("rowCache"), { unit: "ms", on: 1000, hint: t("rowCacheHint") })}</div>`))}

      ${this._group(t("grpAccess"),
        this._sec("net", t("secNet"), this._netSummary(d), html`<p class="hint">${t("ifNetSub")}</p>
          <div class="grid2">${live ? this._portField() : ""}${this._maxField()}</div>
          ${live ? this._remaddrField() : ""}${this._bindField()}${this._followsNote()}`),
        listen ? "" : this._sec("write", t("mbWrite"), html`${writeRule(d)}${this._routedWrites(d)}`, html`
          <p class="hint">${t("mbWriteSub")}</p>
          <div class="seg" role="group" aria-label=${t("mbWrite")}>${["all", "listed", "none"].map((v) => html`<button type="button" aria-pressed=${d.write_access === v ? "true" : "false"}
            @click=${() => this._set({ write_access: v })}>${t(`wa_${v}`)}</button>`)}</div>
          <span class="hint">${t(`wasub_${d.write_access}`)}</span>
          ${d.write_access === "listed" ? this._input("write_clients", t("mbWriteClients"), { mono: true, hint: t("mbWriteClientsHint") }) : ""}
          ${d.write_access === "none" ? "" : this._input("write_registers", t("mbWriteRegisters"), { mono: true, hint: t("mbWriteRegistersHint") })}
          ${d.write_access === "none" ? "" : html`<label class="fld"><span class="lbl">${t("mbWriteRules")}</span>
            <textarea class="inp mono" rows="3" spellcheck="false" aria-invalid=${this._shown().write_rules ? "true" : "false"} placeholder="192.168.1.20 40100-40120&#10;127.0.0.1 *" .value=${d.write_rules || ""} @input=${(e) => this._set({ write_rules: e.target.value })}></textarea>
            ${this._err("write_rules")}<span class="hint">${t("mbWriteRulesHint")}</span></label>`}`),
        this._clientHandling(d, html`<div class="rows">
          ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}
          ${this._switchRow("kickolduser", t("rowKick"), t("rowKickHint"))}</div>`))}

      ${this._group(t("grpData"),
        this._sec("units", t("grpUnits"), units || t("secUnitsSame"), html`
          ${this._input("unit_map", t("mbUnitMap"), { mono: true, hint: t("mbUnitMapHint") })}
          ${test ? "" : this._routes(d)}`),
        this._sec("entities", t("mbEntities"), entities ? tn("secEntitiesN", entities, { n: entities }) : t("secNone"), html`
          <p class="hint">${t("mbEntitiesSub")}</p>
          <label class="fld"><span class="lbl">${t("mbEntitiesField")}</span>
            <textarea class="inp mono" rows="4" spellcheck="false" aria-invalid=${this._shown().register_entities ? "true" : "false"} placeholder="1 3 40083 int16 none 0.1 W power AC" .value=${d.register_entities || ""} @input=${(e) => this._set({ register_entities: e.target.value })}></textarea>
            ${this._err("register_entities")}<span class="hint">${t("mbEntitiesHint")}</span></label>
          <div class="rows">${this._row("entity_seconds", t("rowEntitySeconds"), { unit: "s", hint: t("mbEntitySecondsHint") })}
            ${test ? switchRow({ label: t("tcEntities"), hint: mqtt ? `${t("tcEntitiesHint")} ${t("tcEntitiesUse")}` : t("tcEntitiesNoMqtt"),
              checked: !!d.test_entities, disabled: !mqtt && !d.test_entities, onChange: (v) => this._set({ test_entities: v }) }) : ""}</div>`),
        test ? "" : this._sec("probe", t("mbProbe"), d.probe_seconds ? t("mbProbeVal", { s: d.probe_seconds, u: d.probe_unit, f: d.probe_function, a: d.probe_address }) : t("off"), html`
          <div class="rows">${this._row("probe_seconds", t("rowProbe"), { unit: "s", on: 60, hint: t("mbProbeSub") })}</div>
          <div class="grid2">${d.probe_seconds ? html`${this._input("probe_unit", t("mbUnit"), { number: true })}
            <label class="fld"><span class="lbl">${t("mbFunction")}</span><select class="inp" @change=${(e) => this._set({ probe_function: Number(e.target.value) })}>
              ${[3, 4].map((f) => html`<option value=${f} .selected=${d.probe_function === f}>${t(`fc_${f}`)}</option>`)}</select></label>
            ${this._input("probe_address", t("mbAddress"), { number: true, hint: t("mbAddressHint") })}` : ""}</div>`))}`;
  }

  // ---- templates --------------------------------------------------------------------------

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

  /** The app's port only changes for a new connection, and only one that was not typed by hand. */
  _tcpTemplate(k) {
    const d = this.draft, tpl = TCP_TEMPLATES[k];
    const patch = { template: k, ...this._usable("max_clients", 1, 100), ...this._usable("request_timeout_ms", 100, 60000), ...this._appTls(false), ...tpl,
      remaddr: tpl.remaddr ?? (d.remaddr === ZWAVE_CLIENTS ? "" : d.remaddr) };
    if (!d.id && (!d.port || d.port === this._autoPort)) patch.port = this._autoPortFrom(k === "zigbee_tcp" ? 6638 : 8080);
    this._set(patch);
    if (!d.id) this._suggestName();
  }

  /** The template choices; for an existing connection a pick asks first because it overwrites fields. */
  _tplChoices(title, sub, keys, apply, ask = "tplConfirm") {
    const d = this.draft, existing = !!d.id;
    const pick = async (k) => {
      if (existing && !(await confirmDialog(this, t(ask), t("tplApply")))) return;
      apply(k);
    };
    // step 2 of a new connection: one line, the fields below stay in view
    if (!existing) {
      const known = keys.includes(d.template);
      return html`<label class="fld"><span class="lbl">${title}</span><select class="inp" @change=${(e) => { if (e.target.value) apply(e.target.value); }}>
        ${known ? "" : html`<option value="" selected>${t("tplNone")}</option>`}
        ${keys.map((k) => html`<option value=${k} .selected=${d.template === k}>${t(`tpl_${k}`)} · ${t(`tplsub_${k}`)}</option>`)}</select>
        <span class="hint">${sub}</span></label>`;
    }
    return html`<fieldset><legend>${title}</legend><span class="hint">${sub}</span>
      <div class="choices">${keys.map((k) => html`<button type="button" class="choice" aria-pressed=${d.template === k ? "true" : "false"}
        @click=${() => pick(k)}><b style="font-weight:500">${t(`tpl_${k}`)}</b><span class="hint">${t(`tplsub_${k}`)}</span></button>`)}</div></fieldset>`;
  }

  _mbProfiles() {
    return this._tplChoices(t("mbProfile"), t("mbProfileSub"), Object.keys(PROFILES), (k) => this._set({ template: k, link: "tcp", device_connections: 1, ...PROFILES[k] }));
  }

  _eoTemplates() {
    return this._tplChoices(t("eoTemplate"), t("eoTemplateSub"), Object.keys(EO_TEMPLATES), (k) => this._eoTemplate(k));
  }

  _serialTemplates() {
    return this._tplChoices(t("template"), t("templateSub"), Object.keys(TEMPLATES), (k) => this._serialTemplate(k));
  }

  _tcpTemplates() {
    return this._tplChoices(t("template"), t("templateSub"), Object.keys(TCP_TEMPLATES), (k) => this._tcpTemplate(k), "tplConfirmTcp");
  }

  // ---- EnOcean ----------------------------------------------------------------------------

  _eoTarget(chosen) {
    const d = this.draft;
    return html`<div class="fld"><span class="lbl" id="l-eolink">${t("eoLink")}</span>
        <div class="seg" role="group" aria-labelledby="l-eolink">${["serial", "tcp"].map((l) => html`<button type="button" aria-pressed=${d.link === l ? "true" : "false"}
          @click=${() => this._set(l === "serial" ? { link: l, device: d.device || this._autoPick("enocean") } : { link: l })}>${t(`eolink_${l}`)}</button>`)}</div>
        ${this._err("link")}</div>
      ${d.link === "serial" ? this._devicePicker(chosen) : html`<div class="grid2">
        ${this._input("host", t("mbHost"), { mono: true, hint: t("eoHostHint") })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`}`;
  }

  _enoceanGroups(chosen, live) {
    const d = this.draft, c = this.connection(this.connectionId);
    const resting = !!this._mainOf(); // a fallback: its port and clients rest
    const serial = d.link === "serial";
    const fallback = this.state.connections.find((x) => x.id === d.fallback);
    const main = this._mainOf();
    return html`
      ${this._group(t("grpDevice"),
        live ? this._nameSection(t("secNameTpl"), this._eoTemplates()) : "",
        this._sec("device", t("eoGateway"), `${d.esp_protocol.toUpperCase()}${live ? ` · ${serial ? d.device || "–" : `${d.host || "–"}:${d.host_port}`}` : ""}${serial ? ` · ${d.baud}` : ""} · ${t("eoGap")} ${d.send_gap_ms} ms`, html`
          ${live ? this._eoTarget(chosen) : ""}
          <div class="fld"><span class="lbl" id="l-eoproto">${t("eoProtocol")}</span>
            <div class="seg" role="group" aria-labelledby="l-eoproto">${["esp2", "esp3"].map((p) => html`<button type="button" aria-pressed=${d.esp_protocol === p ? "true" : "false"}
              @click=${() => this._set({ esp_protocol: p, ...(d.model && MODELS[d.model] !== p ? { model: "" } : {}) })}>${p.toUpperCase()}</button>`)}</div>
            <span class="hint">${t(`eoproto_${d.esp_protocol}`)}</span></div>
          <label class="fld"><span class="lbl">${t("eoModel")}</span><select class="inp" aria-invalid=${this._shown().model ? "true" : "false"} aria-describedby="e-model" @change=${(e) => this._set({ model: e.target.value })}>
            <option value="" .selected=${!d.model}>${t("eoModelNone")}</option>
            ${Object.keys(MODELS).filter((m) => MODELS[m] === d.esp_protocol || m === d.model).map((m) => html`<option value=${m} .selected=${m === d.model}>${t(`eomodel_${m}`)}</option>`)}</select>
            ${this._err("model")}<span class="hint">${t("eoModelHint")}</span></label>
          ${serial ? html`<label class="fld"><span class="lbl">${t("baud")}</span><select class="inp" @change=${(e) => this._set({ baud: Number(e.target.value) })}>
              ${[...new Set([...ENOCEAN_BAUDS, d.baud])].sort((a, b) => a - b).map((b) => html`<option value=${b} .selected=${b === d.baud}>${b}</option>`)}</select>
              ${this._err("baud")}</label>` : ""}
          <div class="grid2">${this._input("send_gap_ms", t("eoGap"), { number: true, unit: "ms", hint: t("eoGapHint") })}</div>
          ${serial && c?.tty ? this._fact(t("resolved"), c.tty) : ""}`),
        this._sec("fallback", t("fbTitle"), main ? t("fbIsFallback", { a: main.name }) : fallback ? fallback.name : t("fbNone"), this._fallbackFields()),
        this._sec("replay", t("eoReplay"), t("eoReplaySum", { n: d.replay_size, m: Math.round(d.replay_max_age_s / 60), p: d.replay_persist ? t("eoReplayDisk") : t("eoReplayMem") }), html`
          <p class="hint">${t("eoReplaySub")}</p>
          <div class="rows">
            ${this._row("replay_size", t("rowReplaySize"), { unit: t("unitTelegrams") })}
            ${settingRow({ id: "f-replay_max_age_s", label: t("rowReplayAge"), unit: "min", value: Math.round(d.replay_max_age_s / 60), base: Math.round(DEFAULTS.replay_max_age_s / 60),
              onValue: (v) => this._set({ replay_max_age_s: v * 60 }), err: this._err("replay_max_age_s"), invalid: !!this._shown().replay_max_age_s, describedBy: "e-replay_max_age_s" })}
            ${this._switchRow("replay_persist", t("eoPersist"), t("eoPersistHint"))}
          </div>`))}

      ${this._group(t("grpAccess"),
        this._sec("net", t("secNet"), this._netSummary(d), html`<p class="hint">${t("ifNetSub")}</p>
          ${resting ? html`<div class="note info">${t("fbPortNote", { a: this._mainOf().name })}</div>` : ""}
          <div class="grid2">${live ? this._portField() : ""}${this._maxField()}</div>
          ${live ? this._remaddrField() : ""}${this._bindField()}${this._followsNote()}`),
        this._clientHandling(d, html`<div class="rows">
          ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}
          ${this._switchRow("kickolduser", t("rowKick"), t("rowKickHint"))}
          ${serial && (chosen && chosen.ftdi || d.low_latency) ? this._switchRow("low_latency", t("rowLowLatency"), t("rowLowLatencyHint")) : ""}</div>`))}`;
  }

  /** EnOcean: the fallback gateway, picked from the other EnOcean connections. */
  _fallbackFields() {
    const d = this.draft, main = this._mainOf();
    if (main) return html`<div class="note info">${t("fbIsFallback", { a: main.name })} <a href="#/connection/${main.id}">${t("fbToMain", { a: main.name })}</a></div>`;
    const all = this.state.connections;
    const taken = new Set(all.filter((c) => c.kind === "enocean" && c.fallback && c.id !== d.id).map((c) => c.fallback));
    const candidates = all.filter((c) => c.kind === "enocean" && c.id !== d.id && c.esp_protocol === d.esp_protocol && !c.fallback && !taken.has(c.id));
    const chosen = all.find((c) => c.id === d.fallback);
    const mine = this.connection(this.connectionId)?.enocean?.base_id, theirs = chosen?.enocean?.base_id;
    const base = !chosen ? "" : mine && theirs ? (mine === theirs ? ["ok", t("fbBaseSame", { id: mine })] : ["bad", t("fbBaseDiffers", { b: chosen.name, theirs, mine })]) : ["info", t("fbBaseUnknown")];
    const seg = (key, values) => html`<div class="seg" role="group" aria-labelledby="l-${key}">${values.map((v) => html`<button type="button" aria-pressed=${d[key] === v ? "true" : "false"}
      @click=${() => this._set({ [key]: v })}>${t(`${key === "fallback_trigger" ? "fbtrig" : "fbret"}_${v}`)}</button>`)}</div>`;
    return html`<p class="hint">${t("fbSub")}</p>
      ${candidates.length || chosen ? html`<label class="fld"><span class="lbl">${t("fbPick")}</span>
        <select class="inp" aria-invalid=${this._shown().fallback ? "true" : "false"} @change=${(e) => this._set({ fallback: e.target.value })}>
          <option value="" .selected=${!d.fallback}>${t("fbNone")}</option>
          ${[...new Set([...(chosen ? [chosen] : []), ...candidates])].map((c) => html`<option value=${c.id} .selected=${d.fallback === c.id}>${c.name} · ${proxyTarget(c)}</option>`)}
        </select>${this._err("fallback")}<span class="hint">${t("fbPickHint")}</span></label>`
        : html`<div class="note info">${t("fbNoCandidates", { p: d.esp_protocol.toUpperCase() })}</div>`}
      ${base ? html`<div class="note ${base[0]}">${base[1]}</div>` : ""}
      ${BUS_GATEWAYS.includes(d.template) ? html`<div class="note warn">${t("fbBusMain", { t: t(`tpl_${d.template}`) })}</div>` : ""}
      ${chosen && BUS_GATEWAYS.includes(chosen.template) ? html`<div class="note warn">${t("fbBusFallback", { b: chosen.name, t: t(`tpl_${chosen.template}`) })}</div>` : ""}
      ${d.fallback ? html`<div><b style="font-weight:500">${t("fbSwitching")}</b><p class="hint">${t("fbSwitchingSub")}</p></div>
        <div class="grid2">
          <div class="fld"><span class="lbl" id="l-fallback_trigger">${t("fbTrigger")}</span>${seg("fallback_trigger", ["probe", "disconnect"])}<span class="hint">${t(`fbtrigsub_${d.fallback_trigger}`, { s: d.fallback_probe_s, n: d.fallback_misses })}</span></div>
          <div class="fld"><span class="lbl" id="l-fallback_return">${t("fbReturn")}</span>${seg("fallback_return", ["auto", "manual"])}<span class="hint">${t(`fbretsub_${d.fallback_return}`, { s: d.fallback_stable_s })}</span></div></div>
        <div class="rows">
          ${d.fallback_trigger === "probe" ? html`${this._row("fallback_probe_s", t("rowFbProbe"), { unit: "s", hint: t("fbProbeHint") })}
            ${this._row("fallback_misses", t("fbMisses"), { unit: "×", hint: t("fbMissesHint", { t: d.fallback_probe_s * d.fallback_misses }) })}` : ""}
          ${d.fallback_return === "auto" ? this._row("fallback_stable_s", t("rowFbStable"), { unit: "s", hint: t("fbStableHint") }) : ""}
          ${this._switchRow("fallback_listen", t("fbListen"), t("fbListenHint"))}
        </div>` : ""}`;
  }

  // ---- 1-Wire -----------------------------------------------------------------------------

  _owTarget() {
    const d = this.draft;
    return html`<div class="fld"><span class="lbl" id="t-owsrc">${t("owSource")}</span>
        <div class="seg" role="group" aria-labelledby="t-owsrc">${["owserver", "usb", "link"].map((v) => html`<button type="button" aria-pressed=${d.link === v ? "true" : "false"}
          @click=${() => this._set({ link: v, ...this._owPort(v) })}>${t(`owLink_${v}`)}</button>`)}</div>
        <span class="hint">${t(`owLinkSub_${d.link}`)}</span>${this._err("link")}</div>
      ${d.link === "usb" ? this._owAdapters() : d.link === "link" ? html`<div class="grid2">${this._input("host", t("owLinkHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("owLinkHostPort"), { number: true, hint: t("owLinkHostPortHint") })}</div>
        <div class="fld"><span class="lbl" id="t-owproto">${t("owProto")}</span>
        <div class="seg" role="group" aria-labelledby="t-owproto">${["link", "ds2480b"].map((v) => html`<button type="button" aria-pressed=${(d.link_protocol || "link") === v ? "true" : "false"}
          @click=${() => this._set({ link_protocol: v })}>${t(`owProto_${v}`)}</button>`)}</div>
        <span class="hint">${t(`owProtoSub_${d.link_protocol || "link"}`)}</span>${this._err("link_protocol")}</div>`
        : html`<div class="grid2">${this._input("host", t("owHost"), { mono: true, hint: t("mbHostHint") })}${this._input("host_port", t("owHostPort"), { number: true, hint: t("owHostPortHint") })}</div>`}`;
  }

  _onewireGroups(live) {
    const d = this.draft;
    const own = d.link === "usb" || d.link === "link"; // the app's own owserver
    const source = d.link === "usb" ? t("owLink_usb") : `${t(`owLink_${d.link}`)} · ${d.host || "–"}:${d.host_port}`;
    return html`
      ${this._group(t("grpDevice"),
        live ? this._nameSection(t("secName")) : "",
        live || own ? this._sec("device", t("owSource"), live ? source : d.owserver_cache_s ? `${t("owCache")} ${d.owserver_cache_s} s` : `${t("owCache")} ${t("owCacheOff")}`, html`
          ${live ? this._owTarget() : ""}
          ${own ? html`<div class="rows">${this._row("owserver_cache_s", t("rowOwCache"), { unit: "s", on: 15, hint: t("owCacheHint") })}</div>` : ""}`) : "")}

      ${this._group(t("grpAccess"),
        this._sec("net", t("secNet"), this._netSummary(d), html`<p class="hint">${t("owNetSub")}</p>
          <div class="grid2">${live ? this._portField() : ""}${this._maxField()}</div>
          ${this._input("http_port", t("owHttpPort"), { number: true, hint: d.http_port && d.write_access !== "all" ? `${t("owHttpPortHint")} ${t("owHttpReadonly")}` : t("owHttpPortHint") })}
          ${live ? this._remaddrField() : ""}${this._bindField()}${this._followsNote()}`),
        this._sec("write", t("mbWrite"), writeRule(d), html`
          <p class="hint">${t("owWriteSub")}</p>
          <div class="seg" role="group" aria-label=${t("mbWrite")}>${["all", "listed", "none"].map((v) => html`<button type="button" aria-pressed=${d.write_access === v ? "true" : "false"}
            @click=${() => this._set(v === "listed" && !d.write_clients ? { write_access: v, write_clients: HA_ONLY } : { write_access: v })}>${t(`wa_${v}`)}</button>`)}</div>
          <span class="hint">${t(`owwasub_${d.write_access}`)}</span>
          ${d.write_access === "listed" ? this._input("write_clients", t("mbWriteClients"), { mono: true, hint: t("mbWriteClientsHint") }) : ""}`),
        this._clientHandling(d, html`<div class="rows">${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("owIdleHint") })}</div>`))}`;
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

  // ---- TCP forwarder ----------------------------------------------------------------------

  _tcpTarget() {
    return html`<div class="grid2">${this._input("host", t("mbHost"), { mono: true })}${this._input("host_port", t("mbHostPort"), { number: true })}</div>`;
  }

  /** HTTPS to the device; the usual port of the device goes with it. Off: none to the programs either. */
  _deviceTls(on) {
    const port = this.draft.host_port;
    this._set({ tls_device: on, ...(on ? (port === 80 ? { host_port: 443 } : {}) : { ...(port === 443 ? { host_port: 80 } : {}), ...this._appTls(false) }) });
  }

  /** Off: a file name the form no longer shows must not keep it from being saved. */
  _appTls(on) {
    const fix = on ? {} : Object.fromEntries(["tls_ssl_cert", "tls_ssl_key"].filter((k) => [".", "..", ""].includes(this.draft[k]) || /[/\\\0]/.test(this.draft[k])).map((k) => [k, DEFAULTS[k]]));
    return { tls_app: on, ...fix };
  }

  /** A number the form no longer shows must not keep it from being saved: one out of range becomes the usual one. */
  _usable(key, min, max) {
    const value = this.draft[key];
    return value >= min && value <= max ? {} : { [key]: TCP[key] };
  }

  _tlsFields() {
    const d = this.draft;
    const choice = (key, label, options, hint) => html`<div class="fld"><span class="lbl" id="l-${key}">${label}</span>
        <div class="seg" role="group" aria-labelledby="l-${key}">${options.map(([v, l]) => html`<button type="button" aria-pressed=${d[key] === v ? "true" : "false"} @click=${() => this._set({ [key]: v })}>${l}</button>`)}</div>
        ${hint ? html`<span class="hint">${hint}</span>` : ""}${this._err(key)}</div>`;
    return html`<div class="opts">${switchRow({ label: t("tlsDevice"), checked: !!d.tls_device, base: false, onChange: (v) => this._deviceTls(v) })}</div>${this._err("tls_device")}
      ${d.tls_device ? html`
        ${choice("tls_verify", t("tlsVerify"), [["pin", t("tlsVerify_pin")], ["verify", t("tlsVerify_verify")], ["none", t("tlsVerify_none")]], t(`tlsVerifyHint_${d.tls_verify}`))}
        <div class="opts">${switchRow({ label: t("tlsApp"), checked: !!d.tls_app, base: false, onChange: (v) => this._set(this._appTls(v)) })}</div>${this._err("tls_app")}
        ${d.tls_app ? html`${choice("tls_cert", t("tlsCert"), [["own", t("tlsCert_own")], ["ssl", t("tlsCert_ssl")]], t(`tlsCertHint_${d.tls_cert}`))}
          ${d.tls_cert === "ssl" ? html`<div class="grid2">${this._input("tls_ssl_cert", t("tlsSslCert"), { mono: true })}${this._input("tls_ssl_key", t("tlsSslKey"), { mono: true })}</div>` : ""}`
          : html`<div class="note warn" role="note">${t("tlsPlain")}</div>`}` : ""}`;
  }

  _tcpGroups(live) {
    const d = this.draft, single = !!d.single_connection;
    return html`
      ${this._group(t("grpDevice"),
        live ? this._nameSection(t("secNameTpl"), this._tcpTemplates()) : "",
        this._sec("device", t("tcpDevice"), [live ? `${d.host || "–"}:${d.host_port}` : "", d.tls_device ? "HTTPS" : "", d.tcp_decode !== "http" ? t("tcpDecodeNone") : d.tls_device ? "" : "HTTP"].filter(Boolean).join(" · "), html`
          <p class="hint">${t("tcpDeviceSub")}</p>
          ${live ? this._tcpTarget() : ""}
          ${this._tlsFields()}
          <div class="fld"><span class="lbl" id="l-decode">${t("tcpDecode")}</span>
            <div class="seg" role="group" aria-labelledby="l-decode">${[["http", "HTTP"], ["", t("tcpDecodeNone")]].map(([v, l]) => html`<button type="button" aria-pressed=${d.tcp_decode === v ? "true" : "false"} @click=${() => this._set({ tcp_decode: v })}>${l}</button>`)}</div>
            <span class="hint">${t(d.tcp_decode === "http" ? "tcpDecodeHttpHint" : "tcpDecodeNoneHint")}</span>${this._err("tcp_decode")}</div>
          ${d.tcp_decode === "http" ? this._input("request_timeout_ms", t("tcpTimeout"), { number: true, unit: "ms", hint: t("tcpTimeoutHint") }) : ""}`))}

      ${this._group(t("grpAccess"),
        this._sec("net", t("secNet"), this._netSummary(d), html`<p class="hint">${t("ifNetSub")}</p>
          ${live || !single ? html`<div class="grid2">${live ? this._portField() : ""}${single ? "" : this._maxField()}</div>` : ""}
          <div class="opts">${switchRow({ label: t("singleConn"), hint: t("singleConnHint"), checked: single, base: !!TCP_TEMPLATES[d.template]?.single_connection,
            onChange: (v) => this._set({ single_connection: v, ...(v ? this._usable("max_clients", 1, 100) : {}) }) })}</div>
          ${live ? this._remaddrField() : ""}${this._bindField()}${this._followsNote()}`),
        this._clientHandling(d, html`<div class="rows">${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: t("rowIdleHint") })}</div>`))}`;
  }

  // ---- serial -----------------------------------------------------------------------------

  _serialTarget(chosen) {
    const d = this.draft;
    return html`<div class="fld"><span class="lbl" id="l-source">${t("dataSource")}</span>
        <div class="seg" role="group" aria-labelledby="l-source">${["device", "tcp"].map((v) => html`<button type="button" aria-pressed=${d.source === v ? "true" : "false"}
          @click=${() => this._set(v === "device" ? { source: v, device: d.device || this._autoPick(STICKS.includes(d.template) ? d.template : "") } : { source: v, host_port: d.host_port === 502 ? 8888 : d.host_port })}>${t(`source_${v}`)}</button>`)}</div>
        <span class="hint">${t(`sourcesub_${d.source}`)}</span>${this._err("source")}</div>
      ${d.source === "tcp" ? this._tcpTarget() : this._devicePicker(chosen)}`;
  }

  _serialGroups(chosen, live) {
    const d = this.draft, c = this.connection(this.connectionId), usb = c?.usb;
    const format = `${d.baud} ${d.data_bits}${d.parity.toUpperCase()}${d.stop_bits}`;
    const lines = this._diffs([["local", "o_local"], ["rtscts", "o_rtscts"], ["xonxoff", "o_xonxoff"], ["hangup_when_done", "o_hangup_when_done"], ["nobreak", "o_nobreak"], ["low_latency", "o_low_latency"], ["dtr", "dtr"], ["rts", "rts"], ["rs485", "rs485"]]);
    const app = this._diffs([["keep_open", "o_keep_open"], ["meter_entities", "o_meter_entities"]]);
    return html`
      ${this._group(t("grpDevice"),
        live ? this._nameSection(t("secNameTpl"), this._serialTemplates()) : "",
        live ? this._sec("device", t("devicePick"), d.source === "tcp" ? `${t("source_tcp")} · ${d.host || "–"}:${d.host_port}` : d.device || "–", html`
          ${this._serialTarget(chosen)}
          ${d.source === "device" && c?.tty ? this._fact(t("resolved"), c.tty) : ""}
          ${d.source === "device" && usb ? this._fact(t("usb"), `${[usb.manufacturer, usb.product].filter(Boolean).join(" · ") || `${usb.vendor_id}:${usb.product_id}`}${usb.serial ? ` · ${t("serialNo")} ${usb.serial}` : ""}${usb.driver ? ` · ${usb.driver}` : ""}`) : ""}`) : "",
        d.source === "tcp" ? "" : this._sec("if", t("ifSerial"), `${format}${lines === t("secStd") ? "" : ` · ${lines}`}`, html`
          <p class="hint">${t("ifSerialSub", { f: format })}</p>
          <div class="grid2">${this._serialFormat()}</div>
          <fieldset><legend>${t("serialSide")}</legend>
            <div class="opts">${["local", "rtscts", "xonxoff", "hangup_when_done", "nobreak"].map((k) => this._check(k))}
              ${chosen && chosen.ftdi || d.low_latency ? this._check("low_latency") : ""}</div>
            <div class="grid2">
              ${["dtr", "rts"].map((k) => html`<label class="fld"><span class="lbl">${t(k)}</span><select class="inp" @change=${(e) => this._set({ [k]: e.target.value })}>
                ${[["", t("lineDefault")], ["on", t("on")], ["off", t("off")]].map(([v, l]) => html`<option value=${v} .selected=${d[k] === v}>${l}</option>`)}</select></label>`)}
              ${this._input("rs485", t("rs485"), { mono: true, hint: t("rs485Hint") })}
            </div></fieldset>`))}

      ${this._group(t("grpAccess"),
        this._sec("net", t("secNet"), this._netSummary(d), html`<p class="hint">${t("ifNetSub")}</p>
          <div class="grid2">${live ? this._portField() : ""}${this._maxField()}</div>
          <div class="fld"><span class="lbl" id="l-mode">${t("mode")}</span>
            <div class="seg" role="group" aria-labelledby="l-mode">${["raw", "rfc2217", "telnet"].map((m) => html`<button type="button" aria-pressed=${d.mode === m ? "true" : "false"} @click=${() => this._set({ mode: m })}>${m === "rfc2217" ? "RFC2217" : m}</button>`)}</div>
            <span class="hint">${t(`mode_${d.mode}`)}</span></div>
          ${live ? this._remaddrField() : ""}${this._bindField()}${this._followsNote()}`),
        this._clientHandling(d, html`<div class="opts">
            ${this._row("timeout", t("rowIdle"), { unit: "s", on: 300, hint: html`${t("rowIdleHint")} <span class="mono">timeout</span>` })}
            ${this._row("connector_retry_time", t("rowRetry"), { unit: "s", hint: html`${t("rowRetryHint")} <span class="mono">connector-retry-time</span>` })}
            ${this._check("kickolduser")}${this._check("chardelay")}</div>
          <div class="grid2">${this._input("banner", t("banner"))}${this._input("openstr", t("openstr"), { mono: true })}${this._input("closestr", t("closestr"), { mono: true })}</div>
          <fieldset><legend>${t("tcpSide")}</legend><div class="opts">${this._check("nodelay")}</div></fieldset>`))}

      ${this._group(t("grpData"),
        this._sec("app", t("appSide"), app, html`
          <div class="opts">${this._check("keep_open")}${this._check("meter_entities")}</div>
          ${d.meter_entities ? html`<span class="hint">${t("meterEntitiesHint")}</span>` : ""}`),
        this._sec("expert", t("extra"), d.extra.length ? tn("secExtraN", d.extra.length, { n: d.extra.length }) : t("secNone"), html`
          <label class="fld"><span class="lbl">${t("extra")}</span>
            <textarea class="inp mono" rows="3" .value=${this.extraRaw} aria-invalid=${this._shown().extra ? "true" : "false"}
              @input=${(e) => { this.extraRaw = e.target.value; this._set({ extra: parseExtra(e.target.value) }); }}></textarea>
            ${this._err("extra")}<span class="hint">${t("extraHint")}</span></label>`))}`;
  }

  // ---- what saving makes of it ------------------------------------------------------------

  _flow(items) {
    return html`<ol class="flow">${items.map(([head, sub, mono]) => html`<li><b>${head}</b><span class="hint ${mono ? "mono" : ""}" style=${mono ? "overflow-wrap:anywhere" : ""}>${sub}</span></li>`)}</ol>`;
  }

  _previewGroup() {
    const d = this.draft, most = clientLimit(d), clients = [tn("mbFlowClients", most, { n: most })];
    let title = t("mbPreview"), body;
    if (d.kind === "serial") {
      title = t("preview");
      body = html`<p class="hint">${t("previewSub")}</p><div class="code" style="white-space:pre-wrap">${this.yaml ? this.yaml.replace(/([,;])(?=\S)/g, "$1\u200b") : "…"}</div>`;
    } else if (d.kind === "modbus") {
      const target = onBus(d) ? `${d.device || "–"} · ${d.baud} ${d.data_bits}${d.parity.toUpperCase()}${d.stop_bits}` : `${d.host || "–"}:${d.host_port}`;
      body = html`<p class="hint">${t("mbPreviewSub")}</p>${this._flow([[...clients, `Modbus TCP → ${t("port")} ${d.port}`],
        [t("mbFlowQueue"), t("mbFlowQueueSub", { ms: d.request_timeout_ms, r: retriesText(d.retries) })], [t(`link_${d.link}`), d.link === "recording" ? d.replay_name : target, true]])}
        ${this._follows(d) ? html`<div class="note info">${this._follows(d)}</div>` : ""}`;
    } else if (d.kind === "enocean") {
      const target = d.link === "serial" ? `${d.device || "–"} · ${d.baud}` : `${d.host || "–"}:${d.host_port}`;
      body = html`<p class="hint">${t("eoPreviewSub")}</p>${this._flow([[...clients, t("eoFlowClients", { p: d.port })],
        [t("eoFlowQueue"), t("eoFlowQueueSub", { ms: d.send_gap_ms })], [`${d.esp_protocol.toUpperCase()} · ${t(`eolink_${d.link}`)}`, target, true]])}
        ${d.bind && d.bind.startsWith("127.") ? html`<div class="note info">${this._follows(d)}</div>`
          : html`<div class="note ${d.remaddr && d.remaddr !== HA_ONLY ? "warn" : "info"}">${!d.remaddr ? this._follows(d) : d.remaddr === HA_ONLY ? t("eoHaOnlyNote") : t("eoLanNote", { a: d.remaddr })}</div>`}`;
    } else if (d.kind === "onewire") {
      const source = d.link === "usb" ? t("owFlowUsb") : d.link === "link" ? t(d.link_protocol === "ds2480b" ? "owFlowDs2480b" : "owFlowLink", { a: `${d.host || "–"}:${d.host_port}` }) : `${d.host || "–"}:${d.host_port}`;
      body = html`<p class="hint">${t("owPreviewSub")}</p>${this._flow([[...clients, t("owFlowClients", { p: d.port })],
        [t("owFlowProxy"), t(`owFlowWrite_${d.write_access}`)], ["owserver", source, true]])}
        ${this._follows(d) ? html`<div class="note info">${this._follows(d)}</div>` : ""}`;
    } else {
      body = this._flow([[...clients, `${d.tls_app ? "HTTPS" : "TCP"} → ${t("port")} ${d.port}`], [d.tls_device ? "HTTPS" : d.tcp_decode === "http" ? "HTTP" : "TCP", `${d.host || "–"}:${d.host_port}`, true]]);
    }
    return html`<section class="card grpcard" aria-label=${title}>${this._sec("preview", title, t("secPreview"), body)}</section>`;
  }

  _groups(chosen, live) {
    const d = this.draft;
    const own = d.kind === "modbus" ? this._modbusGroups(chosen, live) : d.kind === "enocean" ? this._enoceanGroups(chosen, live)
      : d.kind === "onewire" ? this._onewireGroups(live) : d.kind === "tcp" ? this._tcpGroups(live) : this._serialGroups(chosen, live);
    return html`${own}${this._watchGroup(chosen)}${this._previewGroup()}`;
  }

  /** The fields a new connection cannot do without (or that are worth a look), all visible. */
  _primary(chosen) {
    const d = this.draft;
    const templates = d.kind === "serial" ? this._serialTemplates() : d.kind === "modbus" ? this._mbProfiles() : d.kind === "enocean" ? this._eoTemplates() : d.kind === "tcp" ? this._tcpTemplates() : "";
    const target = d.kind === "serial" ? this._serialTarget(chosen) : d.kind === "modbus" ? this._mbTarget(chosen) : d.kind === "enocean" ? this._eoTarget(chosen)
      : d.kind === "onewire" ? this._owTarget() : this._tcpTarget();
    return html`<section class="card" aria-labelledby="t-main">
      <h2 id="t-main">${t("newMissing")}</h2>
      ${templates}
      ${this._input("name", t("name"), d.kind === "serial" ? { hint: t("deviceSub") } : {})}
      ${target}
      ${this._portField()}
      ${this._remaddrField()}${this._followsNote()}
    </section>`;
  }

  _deviceLabel(d) {
    const what = [d.manufacturer, d.product].filter(Boolean).join(" ") || d.driver || d.tty;
    const serial = d.serial ? `${t("serialNo")} ${d.serial}` : t("noSerial");
    const used = d.used_by && d.used_by !== this.draft.name ? ` (${t("usedBy", { n: d.used_by })})` : "";
    const kind = usbKind(d) ? ` · ${t(`usb_${usbKind(d)}`)}` : "";
    return `${what}${kind} · ${serial} · ${d.tty}${used}`;
  }

  // ---- the three steps of a new connection ------------------------------------------------

  async _toStep(step) {
    this.step = step;
    await this.updateComplete;
    this.renderRoot.querySelector("[aria-current='step']")?.scrollIntoView({ block: "nearest" });
    this.renderRoot.querySelector(".stepfocus")?.focus();
  }

  /** A found adapter: its kind and device are filled in already. */
  _useFound(x) {
    const kind = usbKind(x);
    this.picked = x.stable;
    this._kind(kind === "enocean" ? "enocean" : "serial");
    this.otherDevice = false;
    if (kind === "enocean") this._set({ device: x.stable, link: "serial" });
    else {
      const template = STICKS.includes(kind) ? kind : this.draft.template;
      const patch = { source: "device", device: x.stable };
      this._set(patch);
      if (template !== this.draft.template) this._serialTemplate(template);
      this._set(patch);
    }
    this._suggestName();
    this._toStep(2);
  }

  _useKind(kind) {
    this.picked = "";
    this._kind(kind);
    this._toStep(2);
  }

  _useOneWireAdapter() {
    this.picked = "";
    this._kind("onewire");
    this._set({ link: "usb", ...this._owPort("usb") });
    this._toStep(2);
  }

  _steps() {
    return html`<ol class="steps" aria-label=${t("newSteps")}>${["newStep1", "newStep2", "newStep3"].map((k, i) => html`<li
      aria-current=${this.step === i + 1 ? "step" : "false"} class=${i + 1 < this.step ? "done" : ""}><span class="num">${i + 1 < this.step ? icon("check", 14) : i + 1}</span>${t(k)}</li>`)}</ol>`;
  }

  _step1() {
    const free = this.state.devices.filter((x) => !x.used_by);
    const wires = this.state.connections.some((c) => c.kind === "onewire" && c.link === "usb") ? [] : this.state.onewire_adapters || [];
    const what = (x) => [x.manufacturer, x.product].filter(Boolean).join(" ") || x.driver || x.tty;
    return html`
      <section class="card" aria-labelledby="t-found">
        <div><h2 id="t-found" class="stepfocus" tabindex="-1">${t("newFound")}</h2><p class="hint" style="margin-top:4px">${t("newFoundSub")}</p></div>
        ${free.length || wires.length ? html`<ul class="found">
          ${free.map((x) => html`<li><span class="what"><b>${what(x)}</b>${usbKind(x) ? html`<span class="chip info">${t(`usb_${usbKind(x)}`)}</span>` : ""}
              <span class="hint mono">${x.stable}</span><span class="hint">${x.serial ? `${t("serialNo")} ${x.serial}` : t("noSerial")} · ${x.tty}</span></span>
            <button type="button" class="btn btn-s" aria-label=${t("newPickOf", { n: `${what(x)} ${x.tty}` })} @click=${() => this._useFound(x)}>${t("newPick")}</button></li>`)}
          ${wires.map((a) => html`<li><span class="what"><b>${a.product || "DS2490"}</b><span class="chip info">${t("kind_onewire")}</span><span class="hint">${a.place}</span></span>
            <button type="button" class="btn btn-s" aria-label=${t("newPickOf", { n: a.product || "DS2490" })} @click=${this._useOneWireAdapter}>${t("newPick")}</button></li>`)}
        </ul>` : html`<p class="hint">${t("newFoundNone")}</p>`}
      </section>
      <section class="card" aria-labelledby="t-kind">
        <div><h2 id="t-kind">${t("newByKind")}</h2><p class="hint" style="margin-top:4px">${t("newByKindSub")}</p></div>
        <div class="choices">${["serial", "modbus", "enocean", "onewire", "tcp"].map((k) => html`<button type="button" class="choice" @click=${() => this._useKind(k)}>
          <b style="font-weight:500;display:flex;align-items:center;gap:8px">${icon(k, 18)}${t(`kind_${k}`)}</b><span class="hint">${t(`kindsub_${k}`)}</span></button>`)}</div>
      </section>`;
  }

  _step3() {
    const c = this.connection(this.made);
    if (!c) return html`<p class="hint" role="status">${t("loading")}</p>`;
    const more = () => { this.made = ""; this._load(); this._toStep(1); };
    return html`
      <div class="note ${c.enabled ? "ok" : "info"} stepfocus" tabindex="-1" role="status">${t(c.enabled ? "newMadeRuns" : "newMadeOff", { n: c.name, p: c.port })}</div>
      <section class="card" aria-labelledby="t-enter">
        <div><h2 id="t-enter">${t("newEnter")}</h2><p class="hint" style="margin-top:4px">${t("newEnterSub")}</p></div>
        <div class="addrs">${(c.addresses || []).map((a) => html`<div class="well">
          <div class="row" style="justify-content:flex-start;gap:8px"><span class="dot" style="color:${a.reachable ? "var(--ok)" : "var(--muted)"}"></span><b style="font-weight:500">${t(`target_${a.target}`)}</b></div>
          ${Object.entries(a.urls).map(([k, u]) => html`<div class="row" style="gap:4px;margin-top:4px"><span class="mono" style="overflow-wrap:anywhere">${u}</span>
            <button type="button" class="btn btn-g" aria-label="${t("copy")}: ${u}" @click=${() => this._copy(`${a.target}${k}`, u)}>${icon(this.copied === `${a.target}${k}` ? "check" : "copy", 16)}</button></div>`)}
          ${a.reachable ? "" : html`<div class="hint" style="margin-top:2px">${a.host ? t(`why_${a.why}`, { a: c.remaddr }) : t("lanUnknown")}</div>`}</div>`)}</div>
      </section>
      ${c.enabled ? html`<section class="card" aria-labelledby="t-first">
        <h2 id="t-first">${c.clients.length ? t("newConnected") : t("newWaiting")}</h2>
        <p class="hint" role="status">${c.clients.length ? c.clients.map((cl) => cl.address).join(" · ") : t("newWaitingSub")}</p>
      </section>` : ""}
      <div class="quick">
        <a class="btn btn-p" href="#/connection/${c.id}">${t("newDone")}</a>
        ${c.kind === "modbus" || c.kind === "enocean" ? html`<a class="btn btn-s" href="#/connection/${c.id}/tools">${t("newTest")}</a>` : ""}
        <button type="button" class="btn btn-g" @click=${more}>${t("newMore")}</button>
      </div>`;
  }

  async _copy(key, text) {
    if (await copyText(text)) { this.copied = key; setTimeout(() => { if (this.copied === key) this.copied = ""; }, 2000); }
  }

  // ---- render -----------------------------------------------------------------------------

  _form(body, isNew) {
    const d = this.draft;
    return html`<form class="main-col" @submit=${this._save} novalidate>
      ${body}
      ${this._errorList()}
      ${isNew ? html`<div class="actions">
          <a class="btn btn-g cancel" href="#/connections" @click=${(e) => this._cancel(e, "#/connections")}>${t("cancel")}</a>
          ${this._effects(true)}
          <div class="quick end">
            <button type="button" class="btn btn-g" ?disabled=${this.saving} @click=${(e) => this._save(e, false)}>${t("newSaveOnly")}</button>
            <button type="submit" class="btn btn-p" ?disabled=${this.saving}>${t("newStart")}</button></div></div>`
        : html`${this._dirty() || Object.keys(this._shown()).length ? html`<div class="actions">
          ${this._dirty() ? html`<span class="chip warn">${t("unsaved")}</span>` : ""}
          ${this._effects(false)}
          <div class="quick end">
            <button type="button" class="btn btn-g" @click=${this._reset}>${t("discard")}</button>
            <button type="submit" class="btn btn-p" ?disabled=${this.saving}>${t("save")}</button></div></div>` : ""}
          <div><button type="button" class="btn btn-d" @click=${this._delete}>${t("delete")} ${d.name}</button></div>`}
    </form>`;
  }

  render() {
    const d = this.draft;
    if (!d) return skeleton("edit");
    const chosen = this.state.devices.find((x) => x.stable === d.device || x.by_id.includes(d.device) || x.by_path.includes(d.device));
    if (d.id) {
      // inside the connection's "Settings" tab: the page's head, state and switch are above
      const custom = d.kind === "serial" && this.state.source === "custom"; // no switch in the head then
      return this._form(html`${custom ? html`<section class="card" aria-labelledby="t-on"><div class="fold"><div><h2 id="t-on">${t("enabled")}</h2><p class="hint" style="margin-top:4px">${t("enabledSub")}</p></div>
        ${toggle(d.enabled, t("enabled"), (v) => this._set({ enabled: v }))}</div></section>` : ""}${this._groups(chosen, true)}`, false);
    }
    const head = html`<p class="crumb"><a href="#/connections" @click=${(e) => this._cancel(e, "#/connections")}>${t("connectionsTitle")}</a> › ${t("newConnection")}</p>
      <div class="head" style="margin-top:12px"><h1>${t("newConnection")}</h1>
        ${this.step === 1 ? html`<button type="button" class="btn btn-s" @click=${() => this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true }))}>${icon("upload", 16)}${t("newImport")}</button>` : ""}</div>
      ${this._steps()}`;
    if (this.step === 3) return html`${head}<div class="stack">${this._step3()}</div>`;
    if (this.step === 1) return html`${head}<div class="stack">${this._step1()}</div>`;
    const found = chosen && this.picked === chosen.stable;
    return html`${head}
      <div class="well chosen"><span class="stepfocus" tabindex="-1">${icon(d.kind, 18)} <b style="font-weight:500">${found ? [chosen.manufacturer, chosen.product].filter(Boolean).join(" ") || chosen.driver || chosen.tty : t(`kind_${d.kind}`)}</b>
        ${found ? html`<span class="hint"> · ${t(`kind_${d.kind}`)} · ${chosen.tty}</span>` : ""}</span>
        <button type="button" class="btn btn-g" @click=${() => this._toStep(1)}>${t("newOther")}</button></div>
      <div class="cols">${this._form(html`${this._primary(chosen)}<div><h2>${t("newRest")}</h2><p class="hint" style="margin-top:4px">${t("newRestSub")}</p></div>${this._groups(chosen, false)}`, true)}</div>`;
  }
}
