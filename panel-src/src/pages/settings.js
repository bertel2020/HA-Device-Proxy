import { css, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { api, url } from "../api.js";
import { Page } from "../app.js";
import { LANGUAGES, changesText, fieldError, lang, noteText, t, tn, plain, configDiff } from "../i18n.js";
import { look, MODES, SCHEMES, setLook, SIZES } from "../theme.js";
import { takeSaved } from "../drafts.js";
import { confirmDialog, copyText, effectsOf, effectsText, fmtAgo, fmtBytes, fmtDuration, fmtTime, icon, brand, radioKeys, radioTab, settingRow, switchRow, wholeNumber, withEffects } from "../ui.js";

const REPEATS = 3; // from this many connections in a row a client counts as coming back all the time
const ROWS_SHOWN = 8;
const HISTORY_REFRESH = 30000; // ms, while a computer is open
const NUMBERS = ["history_days", "trace_file_mb", "trace_keep", "debounce_count", "debounce_minutes"];
// the settings collected in the draft and saved with the one bar, with the page each is on; the
// others (the source, what is done with a computer, language and look) take effect when chosen
const PAGES = {
  net: ["listen", "lan_networks"],
  clients: ["notify_new_clients"],
  notify: ["notify_grace", "no_client_minutes", "notify_service", "notify_language", "notify_dismiss", "notify_resolved", "notify_stuck", "notify_line_errors", "notify_degraded", "notify_ser2net"],
  mqtt: ["mqtt_enabled", "mqtt_prefix", "mqtt_base", "mqtt_interval", "mqtt_host", "mqtt_port", "mqtt_user", "mqtt_password", "mqtt_tls"],
  enocean: ["enocean_discovery", "enocean_status_port"],
  log: ["log_level", ...NUMBERS],
};
// the home networks have their own draft (lanDraft), compared as one text
const DRAFT_KEYS = Object.values(PAGES).flat().filter((k) => k !== "lan_networks");
// what a field the app refuses is called, for the message
const FIELD_LABELS = {
  notify_grace: "rowNotifyGrace", no_client_minutes: "rowNoClient", mqtt_interval: "rowMqttInterval",
  enocean_status_port: "eoStatusPort", history_days: "rowHistoryDays", debounce_count: "rowDebCount",
  debounce_minutes: "rowDebMinutes", trace_file_mb: "rowTraceMb", trace_keep: "traceKeep",
  mqtt_host: "mqttHost", mqtt_port: "mqttPort", mqtt_prefix: "mqttPrefix", mqtt_base: "mqttBase",
};
// the menu: groups of pages, the address of each is #/settings/<id>
export const MENU = [
  ["grpAccess", [["net", "sNetNav"], ["clients", "sClients"]]],
  ["setGrpHa", [["notify", "sNotify"], ["mqtt", "sMqtt"], ["enocean", "sEnocean"]]],
  ["setGrpData", [["backup", "sBackup"], ["hist", "sHistory"], ["log", "sLogging"]]],
  ["appSide", [["look", "sLook"], ["src", "sSourceNav"], ["about", "sAbout"]]],
];
const PAGE_TITLES = Object.fromEntries(MENU.flatMap(([, pages]) => pages));
const words = (text) => (text || "").split(/[\s,;]+/).filter(Boolean);

// the defaults of the settings shown as rows, as in Settings (model.py); a value that differs is marked
// (test_web.py checks that they match)
export const SETTING_DEFAULTS = {
  notify_new_clients: true, notify_stuck: true, notify_line_errors: false, notify_degraded: true, notify_ser2net: true, notify_grace: 30, no_client_minutes: 2,
  notify_dismiss: true, notify_resolved: false, mqtt_enabled: true, mqtt_tls: false, mqtt_interval: 10, enocean_discovery: true,
  enocean_status_port: 9199, history_days: 30, trace_file_mb: 5, trace_keep: 10,
};

export class SettingsPage extends Page {
  static properties = {
    state: { attribute: false }, section: {}, mqttIds: { state: true }, clientOpen: { state: true }, clientRange: { state: true }, clientHist: { state: true }, clientAll: { state: true }, blockAdd: { state: true }, draft: { state: true }, custom: { state: true }, customText: { state: true }, customCheck: { state: true }, customOpen: { state: true },
    versions: { state: true }, open: { state: true }, histAll: { state: true }, runtime: { state: true }, exportDisabled: { state: true }, ownBroker: { state: true }, mqttTest: { state: true }, copied: { state: true }, lanDraft: { state: true }, lanInput: { state: true }, lanErr: { state: true }, diffs: { state: true }, services: { state: true }, saving: { state: true }, errors: { state: true },
  };

  static styles = [...Page.styles, css`
    .about-head { flex-direction: row; flex-wrap: wrap; align-items: center; gap: 12px 32px; }
    .about-head h2 { margin: 0; }
    .brand { display: inline-flex; align-items: center; gap: 14px; }
    .brand > span { display: flex; flex-direction: column; }
    .brand .word { font-size: calc(30px * var(--fs, 1)); font-weight: 700; line-height: 1.1; letter-spacing: -.01em; color: var(--text); }
    .brand .word b { color: var(--accent); }
    .brand .claim { font-size: calc(11px * var(--fs, 1)); font-weight: 500; letter-spacing: .06em; color: var(--muted); }
    .about-head > div { min-width: 0; overflow-wrap: anywhere; }
    .about-pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 20px; }
    .links { display: flex; flex-direction: column; }
    .links a { display: flex; align-items: center; gap: 10px; min-height: 44px; color: var(--text); text-decoration: none; }
    .links a + a { border-top: 1px solid var(--line-2); }
    .links a:hover { color: var(--accent-hover); }
    .gives { display: grid; justify-content: start; gap: 8px; }
    @media (max-width: 600px) { .gives { justify-content: stretch; } }
    .cl-list { border: 1px solid var(--line-2); border-radius: 12px; overflow: hidden; }
    .cl-item + .cl-item { border-top: 1px solid var(--line-2); }
    .cl-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; width: 100%; min-height: 60px; padding: 10px 14px; background: none; border: 0; color: inherit; font: inherit; text-align: left; }
    button.cl-head { cursor: pointer; }
    button.cl-head:hover { background: var(--surface-2); }
    .cl-dot { flex: none; width: 10px; height: 10px; border-radius: 50%; background: var(--line); }
    .cl-dot.on { background: var(--ok); } .cl-dot.new { background: var(--warn); } .cl-dot.blocked { background: var(--bad); }
    .cl-who { flex: 1 1 170px; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
    .cl-title { font-weight: 500; overflow-wrap: anywhere; }
    .cl-sub { font-size: calc(13px * var(--fs, 1)); color: var(--muted); overflow-wrap: anywhere; }
    .cl-acts { display: flex; flex-wrap: wrap; gap: 8px; margin-left: auto; }
    .cl-chev { flex: none; display: flex; color: var(--muted); transition: transform .15s; }
    .cl-chev.open { transform: rotate(180deg); }
    .cl-more { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 8px 12px; padding: 8px 14px 14px 36px; }
    .cl-hist { flex: 1 1 100%; min-width: 0; display: flex; flex-direction: column; gap: 16px; margin-top: 8px; }
    .cl-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; }
    .cl-tile { background: var(--surface-2); border-radius: 10px; padding: 9px 11px; display: flex; flex-direction: column; gap: 1px; min-width: 0; }
    .cl-tile b { font-weight: 500; font-size: calc(15px * var(--fs, 1)); overflow-wrap: anywhere; }
    .cl-sec { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; font-weight: 500; }
    .cl-seg { flex: none; }
    .choices.quad { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    @media (max-width: 600px) { .choices.quad { grid-template-columns: minmax(0, 1fr); } }
    .cl-seg button { min-height: 30px; padding: 0 12px; }
    .cl-lane { display: grid; grid-template-columns: minmax(0, 150px) minmax(0, 1fr); align-items: center; gap: 10px; margin-bottom: 6px; }
    .cl-lane > span { font-size: calc(13px * var(--fs, 1)); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .cl-track { position: relative; height: 16px; background: var(--surface-2); border-radius: 3px; overflow: hidden; }
    .cl-track i { position: absolute; top: 0; bottom: 0; min-width: 2px; background: var(--ok); }
    .cl-track i.repeat { background: var(--warn); min-width: 3px; } .cl-track i.refused { background: var(--bad); min-width: 3px; }
    .cl-axis { display: flex; justify-content: space-between; margin-left: 160px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .cl-legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .cl-legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; background: var(--c); }
    .cl-rows { display: flex; flex-direction: column; }
    .cl-r { display: grid; grid-template-columns: 112px 104px minmax(0, 1fr) 112px; gap: 10px; align-items: center; padding: 7px 0; border-top: 1px solid var(--line-2); font-size: calc(13px * var(--fs, 1)); }
    .cl-r.th { border: 0; padding: 0 0 5px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .cl-r .chip { min-height: 20px; padding: 0 8px; font-size: max(10.5px, calc(12px * var(--fs, 1))); margin-left: 6px; }
    .cl-links { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin-top: 8px; }
    @media (max-width: 600px) {
      .cl-more { padding-left: 14px; }
      .cl-lane { grid-template-columns: minmax(0, 96px) minmax(0, 1fr); } .cl-axis { margin-left: 106px; }
      .cl-r { grid-template-columns: 1fr 1fr; } .cl-r.th { display: none; }
      .cl-r > :nth-child(3) { grid-column: 1 / -1; grid-row: 2; }
    }
    .cl-more .fld { flex: 1 1 200px; max-width: 320px; }
    .cl-add { display: flex; flex-wrap: wrap; gap: 8px; }
    .cl-add .inp { flex: 1 1 200px; width: auto; }
    .layout { display: flex; flex-wrap: wrap; gap: 24px; align-items: flex-start; }
    .side { flex: 1 1 236px; display: flex; flex-direction: column; gap: 14px; }
    .side .sgrp { display: flex; flex-direction: column; gap: 2px; }
    .side .sgrp > .label { padding: 4px 12px; font-size: max(11.5px, calc(12px * var(--fs, 1))); font-weight: 700; color: var(--text); }
    .side a { display: flex; align-items: center; gap: 8px; min-height: 40px; padding: 0 12px; border-radius: 10px; text-decoration: none; color: var(--neutral); }
    .side a:hover { background: var(--line); color: var(--text); }
    .side a .sname { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow-wrap: anywhere; }
    .side a .ssum, .side a .go, .back { display: none; }
    .content { flex: 999 1 640px; min-width: 0; display: flex; flex-direction: column; gap: 20px; }
    .savebar { position: sticky; bottom: calc(var(--nav-b, 0px) + 8px); z-index: 4; display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px 12px;
      padding: 12px 16px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; box-shadow: 0 4px 16px var(--shadow-c); }
    .swatch { display: inline-block; width: 12px; height: 12px; margin-right: 8px; border-radius: 50%; border: 1px solid var(--muted); vertical-align: -1px; }
    .seg button[aria-pressed="true"] .swatch { border-color: var(--on-accent); }
    .swatch.ozean { background: #0a6aa8; } .swatch.wald { background: #0f7a6b; } .swatch.graphit { background: #2f3a48; }
    .savebar .what { flex: 1 1 200px; min-width: 0; }
    /* beside the content (not wrapped above it) the menu stays in view while scrolling; without a
       page in the address the first one is shown */
    @media (min-width: 864px) {
      .layout { flex-wrap: nowrap; }
      .side { position: sticky; top: 80px; max-height: calc(100vh - 100px); overflow-y: auto; }
      .side .sgrp + .sgrp { border-top: 1px solid var(--line); padding-top: 12px; }
      .side a[aria-current="page"], .layout.index .side a.first { background: var(--accent); color: var(--on-accent); font-weight: 500; }
    }
    /* phone and narrow tablet: the list of pages with what each is set to, or one page with the way back */
    @media (max-width: 863px) {
      .side, .content { flex: 1 1 100%; }
      .layout.index .content, .layout:not(.index) .side { display: none; }
      .side .sgrp { gap: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; overflow: hidden; }
      .side .sgrp > .label { padding: 10px 14px 4px; }
      .side a { min-height: 56px; padding: 6px 14px; border-radius: 0; border-top: 1px solid var(--line-2); color: var(--text); }
      .side a .ssum { display: block; font-size: calc(13px * var(--fs, 1)); color: var(--muted); }
      .side a .go { display: flex; color: var(--muted); transform: rotate(-90deg); }
      .back { display: inline-flex; align-items: center; min-height: 44px; margin: -8px 0 0; align-self: flex-start; }
      .savebar .btn, .seg button, .content .btn, .content .inp:not(textarea), .content .chk { min-height: 44px; }
    }
    ol { list-style: none; margin: 0; padding: 0; }
    li { border-top: 1px solid var(--line-2); padding: 12px 0; display: flex; flex-direction: column; gap: 10px; }
    ol.hist li { padding: 0; gap: 0; }
    .acts { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
    .act { all: unset; box-sizing: border-box; display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; border: 1px solid var(--input-line); border-radius: 12px; cursor: pointer; }
    .act:hover { background: var(--surface-2); }
    .act:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .act b { display: flex; align-items: center; gap: 8px; font-weight: 500; font-size: calc(14px * var(--fs, 1)); }
    .act span { font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .act.on { background: var(--accent-soft); border-color: var(--accent); }
    .act.on b { color: var(--accent-hover); }
    pre.runtime { margin: 0; max-height: 420px; overflow: auto; font-size: max(10.5px, calc(12px * var(--fs, 1))); line-height: 1.6; white-space: pre; }
    details.expert > summary { cursor: pointer; font-size: calc(14px * var(--fs, 1)); font-weight: 500; color: var(--accent-hover); display: flex; align-items: center; gap: 8px; min-height: 32px; }
    details.expert > summary::before { content: "›"; font-size: calc(20px * var(--fs, 1)); line-height: 1; transition: transform .15s; }
    details.expert[open] > summary::before { transform: rotate(90deg); }
    .expert-body { display: flex; flex-direction: column; gap: 12px; margin-top: 12px; }
    .grp { display: flex; flex-direction: column; gap: 10px; border-top: 1px solid var(--line-2); padding-top: 16px; }
    .grp h3 { margin: 0; font-size: calc(14px * var(--fs, 1)); font-weight: 500; }
    .pills { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .sentence { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: calc(14px * var(--fs, 1)); }
    .sentence .num { width: 72px; text-align: center; padding: 0 8px; }
    .scard .grid2 { align-items: start; }
    .scard .fld { justify-content: flex-start; }
    .fld .hint { color: var(--muted); }
    .inp:disabled { opacity: .5; cursor: not-allowed; }
    .day { font-size: max(10.5px, calc(12px * var(--fs, 1))); font-weight: 500; color: var(--muted); margin: 14px 0 4px; }
    .day:first-child { margin-top: 0; }
    .hrow { all: unset; box-sizing: border-box; width: 100%; display: flex; align-items: center; gap: 10px; min-height: 40px; cursor: pointer; border-radius: 8px; }
    .hrow:hover { background: var(--line-2); }
    .hrow:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    .hrow .chev { flex: none; width: 7px; height: 7px; margin: 0 4px 0 8px; border-right: 2px solid var(--muted); border-bottom: 2px solid var(--muted); transform: rotate(-45deg); transition: transform .15s; }
    .hrow[aria-expanded="true"] .chev { transform: rotate(45deg); }
    .hrow .tm { flex: none; width: 44px; font-size: calc(13px * var(--fs, 1)); color: var(--muted); font-variant-numeric: tabular-nums; }
    .hrow .tx { flex: 1; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
    .hbody { display: flex; flex-direction: column; gap: 10px; padding: 4px 0 12px 69px; align-items: flex-start; }
    .ptitle h2 { margin: 0; font-size: calc(20px * var(--fs, 1)); }
    .ptitle p { margin: 4px 0 0; }
    .scard { gap: 14px; }
    .chead { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
    .chead > i { display: grid; place-items: center; width: 38px; height: 38px; border-radius: 11px; background: var(--accent-soft); color: var(--accent); flex: none; }
    .chead > div { flex: 1 1 160px; min-width: 0; }
    .chead h3 { margin: 0; font-size: calc(16px * var(--fs, 1)); }
    .chead p { margin: 0; font-size: calc(13px * var(--fs, 1)); color: var(--muted); }
    .lines { display: flex; flex-direction: column; }
    .line-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 24px; padding: 10px 0; border-top: 1px solid var(--line-2); }
    .line-row:first-child { border-top: 0; padding-top: 0; }
    .line-row > div:first-child { flex: 1 1 200px; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
    .line-row .ctl { width: auto; min-width: 200px; }
    .line-row > .btn { min-width: calc(184px * var(--fs, 1)); } /* below each other: one width, whatever they say */
    .filebtn { cursor: pointer; }
    .filebtn:focus-within { outline: 2px solid var(--accent); outline-offset: 2px; }
    .mqtt-more { display: flex; flex-direction: column; gap: 20px; }
    .store { background: var(--surface-2); border-radius: 12px; padding: 14px 16px; }
    .files { display: flex; gap: 3px; margin-top: 10px; }
    .files i { flex: 1; height: 8px; border-radius: 3px; background: var(--accent); opacity: .35; }
    .files i:first-child { opacity: 1; }
    /* appearance and language: every choice at the right end and of one width, its fields alike */
    .scard .seg:not(.cl-seg), .line-row .wide-ctl { width: min(100%, calc(480px * var(--fs, 1))); }
    .scard .seg:not(.cl-seg) { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin-left: auto; }
    .line-row .wide-ctl { margin-left: auto; }
    textarea.editor { min-height: 260px; font-size: max(10.5px, calc(12px * var(--fs, 1))); line-height: 1.6; background: var(--code-bg); color: var(--code-text); border-color: var(--code-bg); }
  `];

  connectedCallback() {
    super.connectedCallback();
    this.clientRange ??= 7;
    this.exportDisabled = true;
    this.open = -1;
    this.diffs = {};
    this._loadVersions();
    this._loadCustom();
    api("api/notify/services").then((list) => { this.services = list; }).catch(() => { this.services = []; });
    this._leave = (e) => { if (this._dirty()) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", this._leave);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("beforeunload", this._leave);
  }

  /** The collected settings that differ from the saved ones. */
  _changed() {
    const d = this.draft, s = this.state?.settings;
    if (!d || !s) return [];
    const keys = DRAFT_KEYS.filter((k) => d[k] !== s[k]);
    if (this.lanDraft && this._lanText() !== words(s.lan_networks).join(" ")) keys.push("lan_networks");
    return keys;
  }

  /** Changes not saved yet: collected settings or the own ser2net.yaml. */
  _dirty() {
    const own = this.custom && (this.customText ?? "") !== (this.custom.text ?? "");
    return this._changed().length > 0 || !!own;
  }

  discardText = "discardSettingsConfirm";  // what the frame asks before leaving

  /** The pages of the settings share one draft: going from one to the other asks nothing. */
  _keeps(hash) { return /^#\/settings(\/|$)/.test(hash); }

  /** The frame leaves the page after asking: the changes are given up. */
  discard() {
    this._reset();
    if (this.custom) this.customText = this.custom.text;
  }

  _reset() {
    this.draft = { ...this.state.settings };
    this.lanDraft = null;
    this.errors = {};
    this.lanErr = "";
    this.lanInput = "";
    this.ownBroker = undefined;
    this.mqttTest = null;
  }

  willUpdate(changed) {
    if (!this.draft && this.state) this.draft = { ...this.state.settings };
    else if (this.draft && changed.has("state")) this._follow(changed.get("state")?.settings);
    // from the note: no broker was found, so one is to be entered
    if (changed.has("section") && this.section === "mqtt" && this.ownBroker === undefined && this.state && !this.state.mqtt.broker) this.ownBroker = true;
    if (changed.has("clientOpen") || changed.has("clientRange")) { this.clientAll = false; this._loadClientHistory(); }
    else if (changed.has("state") && this.clientOpen && Date.now() - this._histAt > HISTORY_REFRESH) this._loadClientHistory(true);
  }

  /** What was not edited here follows the saved settings, so a change made elsewhere is neither
   *  shown as unsaved nor written back. */
  _follow(before) {
    if (!before) return;
    const next = {};
    for (const k of DRAFT_KEYS) if (this.draft[k] === before[k] && this.state.settings[k] !== before[k]) next[k] = this.state.settings[k];
    if (Object.keys(next).length) this.draft = { ...this.draft, ...next };
  }

  async _loadClientHistory(quiet = false) {
    const host = this.clientOpen, days = this.clientRange;
    this._histAt = Date.now();
    if (!host) return;
    try {
      const data = await api(`api/clients/history?host=${encodeURIComponent(host)}&days=${days}`);
      if (this.clientOpen === host && this.clientRange === days) this.clientHist = data;
    } catch (err) { if (!quiet) this.toast(`${t("error")}: ${err.message}`); }
  }

  /** After a restore: the form shows the restored settings, not the ones before. */
  async _afterRestore() {
    this.refresh();
    this._loadVersions();
    this.lanDraft = null;
    try { this.draft = { ...(await api("api/state")).settings }; } catch { this.draft = null; }
  }

  async _loadVersions() {
    try { this.versions = await api("api/versions"); } catch { this.versions = []; }
  }

  _brokerMode(own) {
    this.ownBroker = own;
    if (!own) this.draft = { ...this.draft, mqtt_host: "" };
    this.mqttTest = null;
  }

  async _testBroker() {
    const d = this.draft;
    this.mqttTest = { busy: true };
    try {
      const body = { host: this.ownBroker ?? !!d.mqtt_host ? d.mqtt_host : "", port: d.mqtt_port, user: d.mqtt_user, password: d.mqtt_password, tls: d.mqtt_tls };
      this.mqttTest = await api("api/mqtt/test", { method: "POST", body });
    } catch (err) {
      this.mqttTest = { ok: false, error: err.message };
    }
  }

  async _toggleRuntime() {
    if (this.runtime) { this.runtime = null; return; }
    try { this.runtime = await api("api/runtime"); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _copyRuntime() {
    if (await copyText(this.runtime?.text || "")) { this.copied = true; setTimeout(() => { this.copied = false; }, 2000); }
  }

  /** sent: the text just saved; what was typed meanwhile stays in the editor. */
  async _loadCustom(sent = undefined) {
    try {
      this.custom = await api("api/custom");
      if (sent !== undefined && this.customText !== sent) return;
      this.customText = this.custom.text;
      this.customCheck = this.custom.exists ? this.custom.check : null;
    } catch { /* stays empty */ }
  }

  async _knownClient(host) {
    try {
      await api("api/clients/known", { method: "POST", body: { host } });
      this.clientOpen = host;  // known now: it can be named right away
      this._focusName = host;
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** A name field: saved when it is left; with a connection, the name on that one only. */
  async _nameClient(host, field, before, connection = undefined) {
    try {
      await api("api/clients/name", { method: "POST", body: { host, name: field.value, ...(connection ? { connection } : {}) } });
      this.toast(t("saved"));
      this.refresh();
    } catch (err) {
      field.value = before;
      this.toast(`${t("error")}: ${err.message}`);
    }
  }

  _nameField(host, name, placeholder) {
    return html`<label class="fld"><span class="lbl">${t("clientNamePlaceholder")}</span><input class="inp" data-name=${host} maxlength="40" .value=${name} placeholder=${placeholder} aria-label=${t("clientNameFor", { h: host })} @change=${(e) => this._nameClient(host, e.target, name)} @keydown=${(e) => { if (e.key === "Enter") e.target.blur(); }}></label>`;
  }

  /** A name on one connection only, before the one for all; empty: the one for all applies. */
  _connectionNameFields(r, placeholder) {
    if (!r.connections?.length) return "";
    return html`<div style="flex-basis:100%;display:flex;flex-wrap:wrap;align-items:flex-end;gap:8px 12px"><span class="hint" style="flex-basis:100%">${t("clientNamesHereHint")}</span>
      ${r.connections.map((c) => html`<label class="fld"><span class="lbl">${t("clientNameOn", { c: c.name })}</span><input class="inp" maxlength="40" .value=${c.client_name} placeholder=${placeholder}
        aria-label=${t("clientNameOnFor", { h: r.host, c: c.name })} @change=${(e) => this._nameClient(r.host, e.target, c.client_name, c.id)} @keydown=${(e) => { if (e.key === "Enter") e.target.blur(); }}></label>`)}</div>`;
  }

  _checkIds = async () => {
    this.mqttIds = { busy: true };
    try { this.mqttIds = await api("api/mqtt/entity-ids"); } catch (err) { this.mqttIds = { error: err.message }; }
  };

  _applyIds = async () => {
    const count = this.mqttIds.rows.filter((r) => !r.conflict).length;
    if (!(await confirmDialog(this, t("mqttIdsConfirm", { n: count }), t("mqttIdsApply")))) return;
    this.mqttIds = { busy: true };
    try { this.mqttIds = { done: await api("api/mqtt/entity-ids", { method: "POST" }) }; } catch (err) { this.mqttIds = { error: err.message }; }
  };

  _idsResult() {
    const ids = this.mqttIds;
    if (!ids) return "";
    if (ids.busy) return html`<span class="hint">${t("mqttIdsChecking")}</span>`;
    if (ids.error) return html`<span class="chip bad" style="white-space:normal">${plain(ids.error)}</span>`;
    if (ids.done) return html`<div style="display:flex;flex-direction:column;gap:6px"><span><span class="chip ok">${t("mqttIdsDone", { n: ids.done.renamed })}</span></span>
      ${ids.done.failed.length ? html`<span class="hint" style="color:var(--warn)">${t("mqttIdsFailed", { list: ids.done.failed.map((f) => `${f.old} (${plain(f.error)})`).join(", ") })}</span>` : ""}</div>`;
    if (!ids.rows.length) return html`<span class="hint">${t("mqttIdsNone")}</span>`;
    const used = ids.rows.filter((r) => r.used).length;
    return html`<span class="hint">${t("mqttIdsCount", { n: ids.rows.length })}</span>
      ${used ? html`<span class="hint" style="color:var(--warn)">${t("mqttIdsWarn", { n: used })}</span>` : ""}
      <div style="max-height:260px;overflow:auto"><table><tbody>${ids.rows.map((r) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)));overflow-wrap:anywhere">${r.old}</td><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)));overflow-wrap:anywhere">${r.new}</td>
        <td style="white-space:nowrap">${r.conflict ? html`<span class="chip bad">${t("mqttIdsTaken")}</span>` : r.used ? html`<span class="chip warn">${t("mqttIdsUsed", { n: r.used })}</span>` : ""}</td></tr>`)}</tbody></table></div>
      <div><button class="btn btn-p" @click=${this._applyIds}>${t("mqttIdsApply")}</button></div>`;
  }

  updated() {
    if (!this._focusName) return;
    const field = this.renderRoot.querySelector(`[data-name="${this._focusName}"]`);
    if (field) { field.focus(); this._focusName = null; }
  }

  /** The first line of a row (the name) and the address and state below it. */
  _clientWho(title, host, state) {
    const named = title && title !== host;
    return html`<span class="cl-who"><span class="cl-title ${named ? "" : "mono"}">${named ? title : host}</span>
      <span class="cl-sub">${named ? html`<span class="mono">${host}</span> · ` : ""}${state}</span></span>`;
  }

  /** New, known and blocked computers in one list; a known one opens to be named. */
  _clientList(s) {
    const rows = [
      ...(s.new_clients || []).map((n) => ({ ...n, kind: "new" })),
      ...(s.known_clients || []).map((c) => ({ ...c, kind: "known" })),
      ...(s.blocked_clients || []).map((b) => ({ ...b, kind: "blocked" })),
    ];
    return html`${rows.length ? html`<div class="cl-list">${repeat(rows, (r) => r.host, (r) => html`<div class="cl-item">${this._clientRow(r)}</div>`)}</div>` : ""}
      ${s.new_clients_full ? html`<span class="hint">${t("newClientsFull")}</span>` : ""}
      ${this.blockAdd ? html`<div class="grp" style="gap:8px"><div class="cl-add">
          <input id="block-host" class="inp mono" placeholder="192.168.1.50" aria-label=${t("blockAddress")} @keydown=${(e) => { if (e.key === "Enter") this._blockClient(e.target.value); }}>
          <button class="btn btn-d" @click=${() => this._blockClient(this.renderRoot.getElementById("block-host").value)}>${t("newClientBlock")}</button>
          <button class="btn btn-g" @click=${() => { this.blockAdd = false; }}>${t("cancel")}</button></div>
        <span class="hint">${t("blockHint")}${s.source === "custom" ? ` ${t("blockCustom")}` : ""}</span></div>`
    : html`<div><button class="btn btn-g" style="padding-left:0" @click=${() => { this.blockAdd = true; }}>${icon("plus", 16)}${t("blockManual")}</button></div>`}`;
  }

  _clientRow(r) {
    if (r.kind === "new") {
      return html`<div class="cl-head"><span class="cl-dot new"></span>
        ${this._clientWho("", r.host, t("newClientAt", { c: r.connection, t: fmtTime(r.first) }))}
        <span class="chip warn">${t("clientNew")}</span>
        <span class="cl-acts"><button class="btn btn-s" @click=${() => this._knownClient(r.host)}>${t("newClientKnown")}</button>
          <button class="btn btn-d" @click=${() => this._blockClient(r.host)}>${t("newClientBlock")}</button></span></div>`;
    }
    if (r.kind === "blocked") {
      const state = `${t("blockedSince", { t: fmtTime(r.since) })}${r.refused ? ` · ${t("blockedRefused", { n: r.refused, a: fmtAgo(r.refused_last) })}` : ""}`;
      return html`<div class="cl-head"><span class="cl-dot blocked"></span>
        ${this._clientWho(r.name, r.host, state)}
        <span class="chip bad">${t("blockedClients")}</span>
        <span class="cl-acts"><button class="btn btn-s" @click=${() => this._unblockClient(r.host)}>${t("blockRelease")}</button></span></div>`;
    }
    const open = this.clientOpen === r.host;
    const auto = r.auto ? t(`clientAutoName_${r.auto}`) : "";
    return html`<button class="cl-head" aria-expanded=${open ? "true" : "false"} @click=${() => { this.clientOpen = open ? null : r.host; }}>
        <span class="cl-dot ${r.connected ? "on" : ""}"></span>
        ${this._clientWho(r.name || auto, r.host, this._clientWhere(r))}
        <span class="cl-chev ${open ? "open" : ""}">${icon("chevron", 18)}</span></button>
      ${open ? html`<div class="cl-more">
        ${this._nameField(r.host, r.name, auto || t("clientNamePlaceholder"))}
        ${this._connectionNameFields(r, r.name || auto || t("clientNamePlaceholder"))}
        ${r.auto ? html`<span class="hint" style="align-self:center">${t("clientAutoHint")}</span>` : html`<span class="cl-acts">
          <button class="btn btn-d" @click=${() => this._blockClient(r.host)}>${t("newClientBlock")}</button>
          ${r.connected ? "" : html`<button class="btn btn-g" @click=${() => this._forgetClient(r.host)}>${t("clientForget")}</button>`}</span>`}
        ${this._clientHistory(r)}
      </div>` : ""}`;
  }

  /** What the rows of the time shown add up to. */
  _historyTiles(h, visits, refused) {
    const open = visits.filter((v) => v.end === null);
    const tiles = [];
    if (open.length) tiles.push([t("clHistSince"), fmtDuration(h.now - Math.min(...open.map((v) => v.start)))]);
    else if (visits.length) tiles.push([t("clHistLastSeen"), fmtTime(Math.max(...visits.map((v) => v.end)))]);
    tiles.push([t("clHistCount"), visits.reduce((n, v) => n + v.count, 0)]);
    tiles.push([t("clHistSeries"), visits.filter((v) => v.count >= REPEATS).length]);
    if (refused.length) tiles.push([t("clHistRefused"), refused.reduce((n, v) => n + v.count, 0)]);
    const sum = (key) => fmtBytes(visits.reduce((n, v) => n + v[key], 0));
    tiles.push([t("clHistData"), `${sum("to_client")} / ${sum("from_client")}`]);
    return html`<div class="cl-tiles">${tiles.map(([label, value]) => html`<div class="cl-tile"><span class="hint">${label}</span><b>${value}</b></div>`)}</div>`;
  }

  /** One line per connection, a bar for every row; what stands out is drawn last, on top. */
  _historyLanes(h, from) {
    const span = h.now - from;
    const pos = (ts) => Math.max(0, Math.min(100, ((ts - from) / span) * 100));
    const lanes = new Map();
    for (const row of h.rows) lanes.set(row.connection, [...(lanes.get(row.connection) || []), row]);
    const level = (row) => (row.refused ? 2 : row.count >= REPEATS ? 1 : 0);
    const lanesByName = [...lanes.values()].sort((a, b) => a[0].name.localeCompare(b[0].name));
    const ticks = h.days === 1 ? 4 : 7;
    const label = (i) => {
      if (i === ticks) return t("clHistNow");
      const d = new Date((from + (span * i) / ticks) * 1000);
      return h.days === 1 ? d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString(lang, { weekday: "short" });
    };
    return html`${lanesByName.map((rows) => html`<div class="cl-lane"><span title=${rows[0].name}>${rows[0].name}</span>
        <div class="cl-track" role="img" aria-label=${rows[0].name}>${[...rows].sort((a, b) => level(a) - level(b)).map((row) => {
          const end = row.end ?? h.now;
          return html`<i class=${["", "repeat", "refused"][level(row)]} style="left:${pos(row.start)}%;width:${pos(end) - pos(row.start)}%" title="${fmtTime(row.start)} – ${row.end === null ? t("clHistRunning") : fmtTime(end)}"></i>`;
        })}</div></div>`)}
      <div class="cl-axis">${Array.from({ length: ticks + 1 }, (_, i) => html`<span>${label(i)}</span>`)}</div>
      <div class="cl-legend"><span style="--c:var(--ok)">${t("clHistOn")}</span><span style="--c:var(--warn)">${t("clHistRepeat")}</span><span style="--c:var(--bad)">${t("clHistOff")}</span></div>`;
  }

  _historyRow(h, row) {
    const times = row.count > 1 ? `${row.count}× ` : "";
    const chips = row.refused ? html`<span class="chip bad">${times}${t(`clHistWhy_${row.refused}`)}</span>`
      : html`${row.end === null ? html`<span class="chip ok">${t("clHistRunning")}</span>` : ""}
        ${row.count >= REPEATS ? html`<span class="chip warn">${t("clHistRepeats", { n: row.count })}</span>` : ""}
        ${row.unknown ? html`<span class="chip">${t("clHistUnknownEnd")}</span>` : ""}`;
    return html`<div class="cl-r"><span class="mono">${fmtTime(row.start)}</span>
      <span>${row.refused ? "–" : fmtDuration((row.end ?? h.now) - row.start)}</span>
      <span>${row.name}${chips}</span>
      <span class="hint">${row.refused ? "–" : `${fmtBytes(row.to_client)} / ${fmtBytes(row.from_client)}`}</span></div>`;
  }

  /** When and where a computer was connected. */
  _clientHistory(r) {
    const h = this.clientHist?.host === r.host ? this.clientHist : null;
    if (!h) return html`<div class="cl-hist hint">${t("loading")}</div>`;
    const from = h.now - h.days * 86400;
    const visits = h.rows.filter((row) => !row.refused), refused = h.rows.filter((row) => row.refused);
    const shown = this.clientAll ? h.rows : h.rows.slice(0, ROWS_SHOWN);
    const events = r.host.includes(":") ? `[${r.host}]` : `${r.host}:`;
    return html`<div class="cl-hist">
      ${h.rows.length ? this._historyTiles(h, visits, refused) : ""}
      <div><div class="cl-sec"><span>${t("clHistWhen")}</span>
        <div class="seg cl-seg">${[[7, "clHistWeek"], [1, "clHistDay"]].map(([days, key]) => html`<button aria-pressed=${days === this.clientRange ? "true" : "false"} @click=${() => { this.clientRange = days; }}>${t(key)}</button>`)}</div></div>
        ${h.rows.length ? this._historyLanes(h, from) : html`<span class="hint">${t("clHistEmpty")}</span>`}</div>
      ${h.rows.length ? html`<div><div class="cl-sec">${t("clHistRecent")}</div>
        <div class="cl-rows"><div class="cl-r th"><span>${t("clHistStart")}</span><span>${t("clHistDuration")}</span><span>${t("clHistConnection")}</span><span>${t("clHistData")}</span></div>
        ${shown.map((row) => this._historyRow(h, row))}</div>
        <div class="cl-links">${h.rows.length > shown.length ? html`<button class="btn btn-g" @click=${() => { this.clientAll = true; }}>${t("clHistMore", { n: h.rows.length })}</button>` : ""}
          <a href="#/events//${encodeURIComponent(events)}">${t("clHistEvents")}</a></div></div>` : ""}
    </div>`;
  }

  /** Where a known client was last. */
  _clientWhere(c) {
    if (c.auto) return t(c.connected ? `clientAuto_${c.auto}` : "clientNow");
    if (c.connected) return t("clientConnected", { c: c.connection });
    if (c.last) return t("clientLast", { c: c.connection, a: fmtAgo(c.last) });
    return c.first ? t("clientFirst", { t: fmtTime(c.first) }) : t("clientNeverSeen");
  }

  async _forgetClient(host) {
    if (!(await confirmDialog(this, t("clientForgetAsk", { h: host }), t("clientForget"), { danger: true }))) return;
    try {
      await api("api/clients/forget", { method: "POST", body: { host } });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _blockClient(host) {
    host = host.trim();
    if (!host || !(await confirmDialog(this, t("blockAsk", { h: host }), t("newClientBlock")))) return;
    try {
      const result = await api("api/clients/block", { method: "POST", body: { host } });
      if (result?.serial_unaffected) this.toast(t("blockSerialNote", { h: host }));
      this.blockAdd = false;
      this.clientOpen = null;
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _unblockClient(host) {
    try {
      await api("api/clients/unblock", { method: "POST", body: { host } });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** One of the three choices of the look: it takes effect at once and stays in this browser. */
  _lookChoice(label, key, values) {
    const now = look()[key];
    return html`<div class="line-row"><div><span class="lbl">${t(label)}</span></div><div class="seg" role="group" aria-label=${t(label)}>${values.map((v) => html`<button type="button"
      aria-pressed=${now === v ? "true" : "false"} @click=${() => { setLook({ [key]: v }); this.requestUpdate(); }}>${key === "scheme" ? html`<i class="swatch ${v}"></i>` : ""}${t(`${key}_${v}`)}</button>`)}</div></div>`;
  }

  /** The one save bar: which pages have changes, give them up or save them all. */
  _saveBar() {
    const changed = this._changed();
    if (!changed.length) return "";
    const pages = Object.entries(PAGES).filter(([, keys]) => keys.some((k) => changed.includes(k))).map(([id]) => t(PAGE_TITLES[id]));
    return html`<div class="savebar" role="region" aria-label=${t("unsaved")}>
      <span class="what" role="status"><span class="chip warn">${t("unsaved")}</span> <span class="hint">${pages.join(", ")}</span></span>
      <button type="button" class="btn btn-g" ?disabled=${this.saving} @click=${() => this._reset()}>${t("discard")}</button>
      <button type="button" class="btn btn-p" ?disabled=${this.saving} @click=${() => this._saveAll()}>${t("save")}</button></div>`;
  }

  /** A change of who may connect drops the clients: it asks first, with what it does. */
  async _saveAll() {
    const patch = Object.fromEntries(this._changed().map((k) => [k, k === "lan_networks" ? this._lanText() : this.draft[k]]));
    this.saving = true;
    try {
      if ("listen" in patch || "lan_networks" in patch) {
        const effects = await effectsOf("api/settings/effects", { settings: patch });
        if (!(await confirmDialog(this, withEffects(t("listen" in patch ? "listenConfirm" : "lanConfirm"), effects), t("confirm")))) return;
      }
      // the home networks changed again during the save stay as a change
      if (await this._saveSettings(patch) && "lan_networks" in patch && this._lanText() === patch.lan_networks) this.lanDraft = null;
    } finally { this.saving = false; }
  }

  async _saveSettings(patch) {
    this.errors = {};
    try {
      await api("api/settings", { method: "PUT", body: { settings: patch } });
      this.toast(t("saved"));
      this.refresh();
      this._loadVersions();
      await this._syncSaved(patch);
      return true;
    } catch (err) {
      if (!err.data.errors) this.toast(`${t("error")}: ${err.message}`);
      else await this._showErrors(Object.fromEntries(Object.entries(err.data.errors).map(([k, v]) => [k, fieldError(v)])));
      return false;
    }
  }

  /** The messages at their fields; the toast says which field, the cursor goes to the first one
   *  on this page. */
  async _showErrors(errors) {
    this.errors = errors;
    this.toast(Object.entries(errors).map(([k, v]) => (FIELD_LABELS[k] ? `${t(FIELD_LABELS[k])}: ${v}` : v)).join("; "));
    await this.updateComplete;
    const field = this.renderRoot.querySelector('.content [aria-invalid="true"]');
    const folded = field?.closest("details");
    if (folded) folded.open = true;
    field?.focus({ preventScroll: true });
    field?.scrollIntoView({ block: "center" }); // clear of the save bar and the toast
  }

  /** The error line under a field, and what ties the two together for a screen reader. */
  _err(key) {
    const message = this.errors?.[key];
    return { invalid: !!message, describedBy: message ? `e-s-${key}` : "",
      err: message ? html`<span class="err" id="e-s-${key}">${message}</span>` : "" };
  }

  /** A field that is typed in again has no error any more. */
  _clearError(key) {
    if (this.errors?.[key]) this.errors = { ...this.errors, [key]: "" };
  }

  /** After saving: the saved fields take the values as stored (a password comes back masked), so the card no longer shows "not saved". */
  async _syncSaved(sent) {
    try {
      this.draft = takeSaved(this.draft, sent, (await api("api/state")).settings);
    } catch { /* the next status refresh compares again */ }
  }

  /** The home network list: "own" (this host's network) and the networks added. */
  _lan() {
    if (this.lanDraft) return this.lanDraft;
    const items = (this.state.settings.lan_networks || "").split(/[\s,;]+/).filter(Boolean);
    return { own: items.includes("own"), nets: items.filter((x) => x !== "own") };
  }

  _lanText(l = this._lan()) {
    return [l.own ? "own" : "", ...l.nets].filter(Boolean).join(" ");
  }

  _lanAdd() {
    const v = this.lanInput.trim(), l = this._lan();
    const valid = /^(\d{1,3}\.){3}\d{1,3}(\/\d{1,2})?$/.test(v) && v.split("/")[0].split(".").every((n) => +n <= 255) && (v.split("/")[1] ?? 0) <= 32 || /^[0-9a-f:]+:[0-9a-f:]*(\/\d{1,3})?$/i.test(v);
    if (!valid) { this.lanErr = t("lanErrFormat"); return; }
    if (/\/0$/.test(v)) { this.lanErr = t("lanErrAll"); return; }
    if (l.nets.includes(v)) { this.lanErr = t("lanErrDup"); return; }
    this.lanDraft = { ...l, nets: [...l.nets, v] };
    this.lanInput = "";
    this.lanErr = "";
  }

  _chooseListen(v) {
    if (v === this.draft.listen) return;
    const saved = words(this.state.settings.lan_networks).sort().join(" ");
    const legacy = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"].join(" ");
    // Home network starts with just this host's network; a list the user built stays
    this.lanDraft = v === "lan" && v !== this.state.settings.listen && (!saved || saved === legacy) ? { own: true, nets: [] } : null;
    this.lanErr = "";
    this.draft = { ...this.draft, listen: v };
  }

  /** Back from an own ser2net.yaml: asks as the other way round does, also on an arrow key. */
  async _useForms() {
    if (this.state.settings.source !== "custom") return;
    if (!(await confirmDialog(this, t("formsConfirm"), t("confirm")))) return;
    this._saveSettings({ source: "forms" });
  }

  async _useOwn() {
    if (this.state.settings.source === "custom") return;
    if (!(await confirmDialog(this, t("ownConfirm"), t("confirm")))) return;
    this._saveSettings({ source: "custom" });
  }

  _edited(e) {
    this.customText = e.target.value;
    this.customCheck = null;
    clearTimeout(this._checkTimer);
    this._checkTimer = setTimeout(() => this._check(), 500);
  }

  async _check() {
    const text = this.customText;
    try {
      const check = await api("api/custom/check", { method: "POST", body: { text } });
      if (text === this.customText) this.customCheck = check;  // else typed on: its own check follows
    } catch (err) { this.toast(err.message); }
  }

  async _fill() {
    if (this.customText && this.customText.trim() !== (this.custom?.text || "").trim() && !(await confirmDialog(this, t("fillConfirm"), t("fillDo")))) return;
    try { this.customText = await api("api/export?disabled=1"); this._check(); } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _chooseOwn() {
    if (this.custom?.exists) this._useOwn(); else this.customOpen = true;
  }

  async _saveCustom(use) {
    const text = this.customText;
    try {
      await api("api/custom", { method: "PUT", body: { text, use } });
      this.toast(t("saved"));
      this.refresh();
      this._loadCustom(text);
      this._loadVersions();
    } catch (err) {
      if (err.data.check) this.customCheck = err.data.check; else this.toast(`${t("error")}: ${err.message}`);
    }
  }

  async _toggleDiff(group) {
    const v = group.ids[0];
    if (this.open === v.id) { this.open = -1; return; }
    this.open = v.id;
    if (this.diffs[v.id] !== undefined) return;
    const before = this.versions[this.versions.indexOf(group.ids[group.ids.length - 1]) + 1];
    try {
      const after = await api(`api/versions/${v.id}`);
      const prior = before ? await api(`api/versions/${before.id}`) : { connections: [] };
      this.diffs = { ...this.diffs, [v.id]: configDiff(prior, after) };
    } catch { this.diffs = { ...this.diffs, [v.id]: "–" }; }
  }

  /** The versions newest first, equal neighbours as one row, under day headings. */
  async _restoreFile(e) {
    const input = e.target;
    const file = input.files[0];
    input.value = "";
    if (!file) return;
    const text = await file.text();
    try {
      const p = await api("api/restore/preview", { method: "POST", body: { text } });
      const kinds = ["serial", "modbus", "enocean", "onewire", "tcp"].filter((k) => p.kinds[k]).map((k) => `${p.kinds[k]} ${t(`kindName_${k}`)}`).join(", ");
      const question = t("backupConfirm", { when: p.created || "–", n: p.total, kinds: kinds || "–", cur: p.current });
      if (!(await confirmDialog(this, this._andUnsaved(withEffects(question, effectsText(p.effects))), t("restoreDo")))) return;
      await api("api/restore", { method: "POST", body: { text } });
      this.toast(t("restoreDone"));
      this._afterRestore();
    } catch (err) {
      this.toast(`${t("error")}: ${err.data?.errors ? Object.values(err.data.errors).map(fieldError).join("; ") : err.message}`);
    }
  }

  _history() {
    const groups = [];
    for (const v of this.versions || []) {
      const text = this._changeLine(v), last = groups[groups.length - 1];
      if (last && last.text === text && last.source === v.source) last.ids.push(v);
      else groups.push({ text, source: v.source, ids: [v] });
    }
    return groups;
  }

  _day(ts) {
    const d = new Date(ts * 1000), today = new Date();
    if (d.toDateString() === today.toDateString()) return t("today");
    if (d.toDateString() === new Date(today.getTime() - 86400000).toDateString()) return t("yesterday");
    return d.toLocaleDateString(lang, { weekday: "short", day: "2-digit", month: "2-digit" });
  }

  _historyRows() {
    const groups = this._history();
    const shown = this.histAll ? groups : groups.slice(0, 5);
    let day = "";
    const rows = shown.map((g) => {
      const v = g.ids[0], label = this._day(v.ts), open = this.open === v.id, first = v === this.versions[0];
      const heading = label !== day ? html`<div class="day">${label}</div>` : "";
      day = label;
      return html`${heading}<li>
        <button class="hrow" aria-expanded=${open ? "true" : "false"} @click=${() => this._toggleDiff(g)}>
          <span class="chev"></span><span class="tm">${fmtTime(v.ts, false)}</span><span class="tx">${g.text}</span>
          ${g.ids.length > 1 ? html`<span class="chip">${g.ids.length}×</span>` : ""}
          ${v.source !== "ui" ? html`<span class="chip">${t(`src_${v.source}`)}</span>` : ""}
          ${first ? html`<span class="chip info">${t("current")}</span>` : ""}</button>
        ${open ? html`<div class="hbody">
          <div class="code" style="background:var(--surface-2);color:var(--text);align-self:stretch">${this.diffs[v.id] ?? t("loading")}</div>
          ${first ? "" : html`<button class="btn btn-s" @click=${() => this._restore(v)}>${t("restore")}</button>`}</div>` : ""}
      </li>`;
    });
    const rest = groups.length - 5;
    return html`<ol class="hist">${rows}</ol>${rest > 0 ? html`<div><button class="btn btn-g" @click=${() => { this.histAll = !this.histAll; }}>${this.histAll ? t("histLess") : tn("histMore", rest, { n: rest })}</button></div>` : ""}`;
  }

  /** A restore shows the restored settings: what is not saved here goes, so the question says it. */
  _andUnsaved(question) {
    return this._changed().length ? `${question}\n\n${t("restoreUnsaved")}` : question;
  }

  async _restore(v) {
    const effects = await effectsOf(`api/versions/${v.id}/effects`);
    if (!(await confirmDialog(this, this._andUnsaved(withEffects(t("restoreConfirm"), effects)), t("restore")))) return;
    try {
      await api(`api/versions/${v.id}/restore`, { method: "POST" });
      this.toast(t("saved"));
      this._afterRestore();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _changeLine(v) {
    return changesText(v.changes) || v.summary;
  }

  /** A yes/no setting of the draft as a row with a switch; saved with its section. */
  _switch(key, label, hint = "", disabled = false) {
    return switchRow({ label, hint, checked: this.draft[key], base: SETTING_DEFAULTS[key], disabled, onChange: (v) => { this.draft = { ...this.draft, [key]: v }; } });
  }

  /** A number of the draft as a row, its unit after the field; saved with its section. */
  _number(key, label, { unit = "", hint = "", disabled = false } = {}) {
    return settingRow({ id: `s-${key}`, label, hint, unit, base: SETTING_DEFAULTS[key], disabled, value: this.draft[key], ...this._err(key),
      onValue: (v) => { this._clearError(key); this.draft = { ...this.draft, [key]: v }; } });
  }

  /** Help and info: what runs, where to get help, and how to support the project. */
  _about(s) {
    const repo = "https://github.com/bertel2020/HA-Device-Proxy";
    const doc = (name) => `${repo}/blob/main/device_proxy/${name}${lang === "de" ? ".de" : ""}.md`;
    const row = (symbol, key, href) => html`<a href=${href} target="_blank" rel="noopener">${icon(symbol)}${t(key)}</a>`;
    const give = (symbol, label, href) => html`<a class="btn btn-s" href=${href} target="_blank" rel="noopener">${icon(symbol)}${label}</a>`;
    return html`
      <section id="about" class="card about-head" aria-labelledby="t-app">
        <h2 id="t-app" aria-label=${t("appTitle")}>${brand()}</h2>
        <div>
          <p class="hint">Version ${s.version} · ser2net ${s.ser2net_version || "?"} (GPL-2.0) · ${t("license")}</p>
          <a href=${repo} target="_blank" rel="noopener">${t("sourceCode")}</a>
        </div>
      </section>
      <div class="about-pair">
        <section class="card" aria-labelledby="t-help">
          <h2 id="t-help">${t("helpTitle")}</h2>
          <div class="links">
            ${row("book", "helpDocs", doc("DOCS"))}
            ${row("list", "helpNews", doc("CHANGELOG"))}
            ${row("bug", "reportIssue", `${repo}/issues/new/choose`)}
            <a href=${url("api/diagnostics")} download>${icon("download")}${t("diagDownload")}</a>
          </div>
          <p class="hint">${t("diagPrivacy")}</p>
          <details><summary>${t("diagContents")}</summary>
            <ul class="hint">${["diagVersions", "diagConfig", "diagStatus", "diagEvents", "diagYaml"].map((k) => html`<li>${t(k)}</li>`)}</ul>
          </details>
        </section>
        <section class="card" aria-labelledby="t-support">
          <h2 id="t-support">${t("supportTitle")}</h2>
          <p>${t("supportText")}</p>
          <div class="gives">
            ${give("star", t("supportStar"), repo)}
            ${give("coffee", "Buy Me a Coffee", "https://buymeacoffee.com/bertel2020")}
            ${give("heart", "Ko-fi", "https://ko-fi.com/bertel2020")}
            ${give("card", "PayPal", "https://paypal.me/RobertoMartins")}
          </div>
        </section>
      </div>`;
  }

  /** Per page one line of what is set, for the list on a narrow screen, and what needs a look. */
  _summaries(lanSub, gateways) {
    const s = this.state, v = s.settings;
    const known = s.known_clients?.length || 0, blocked = s.blocked_clients?.length || 0, fresh = s.new_clients?.length || 0;
    const chip = (text, cls = "warn") => html`<span class="chip ${cls}">${text}</span>`;
    return {
      net: [v.listen === "lan" ? `${t("net_lan")} · ${lanSub}` : t(`net_${v.listen}`)],
      clients: [t("setSumClients", { k: known, b: blocked }), fresh ? chip(t("setSumNew", { n: fresh })) : ""],
      notify: [v.notify_service ? t("setSumPhone", { s: v.notify_service }) : t("setSumBell")],
      mqtt: [!v.mqtt_enabled ? t("mqttStateOff") : v.mqtt_host ? t("mqttOwn") : t("mqttAuto"), v.mqtt_enabled && !s.mqtt.broker ? chip(t("mqttStateNone")) : ""],
      enocean: [gateways ? tn("eoStatusOn", gateways, { n: gateways }) : t("eoStatusOff")],
      backup: [t("setSumBackup")],
      hist: [this.versions ? tn("setSumHist", this.versions.length, { n: this.versions.length }) : ""],
      log: [t("setSumLog", { d: v.history_days, mb: v.trace_file_mb })],
      look: [[`scheme_${look().scheme}`, `mode_${look().mode}`, `size_${look().size}`].map((k) => t(k)).concat(LANGUAGES.find(([code]) => code === lang)?.[1]).join(", ")],
      src: [t(v.source === "custom" ? "srcOwnOn" : "srcForms")],
      about: [t("setSumAbout", { v: s.version })],
    };
  }

  /** A page's title with what it is about. */
  _title(title, sub = "", id = "") {
    return html`<div class="ptitle"><h2 id=${id}>${title}</h2>${sub ? html`<p class="hint">${sub}</p>` : ""}</div>`;
  }

  /** One card of a settings page: sign, heading, a line about it, a badge, then what is set. */
  _card({ id, sign, title, sub = "", badge = "", anchor = "" }, body) {
    return html`<section id=${anchor} class="card scard" aria-labelledby=${id}>
      <div class="chead"><i>${icon(sign, 21)}</i><div><h3 id=${id}>${title}</h3>${sub ? html`<p>${sub}</p>` : ""}</div>${badge}</div>
      ${body}</section>`;
  }

  /** A row with a button or a field at its end. */
  _line(label, control, hint = "") {
    return html`<div class="line-row"><div><span class="lbl">${label}</span>${hint ? html`<span class="hint">${hint}</span>` : ""}</div>${control}</div>`;
  }

  /** Who may connect; saved with the bar, after asking. */
  _netPage(s, d, lan, lanSub, deviating) {
    return html`
        ${this._title(t("sNet"), t("sNetSub"), "t-net")}
        ${this._card({ id: "t-reach", anchor: "net", sign: "lock", title: t("netCard"), sub: t("netChangeHint") }, html`
          <div class="choices quad" role="radiogroup" aria-labelledby="t-reach" @keydown=${radioKeys}>${["local", "apps", "lan", "all"].map((v) => html`<button type="button" class="choice" role="radio"
            aria-checked=${d.listen === v ? "true" : "false"} tabindex=${radioTab(d.listen === v)} @click=${() => this._chooseListen(v)}>
            <b style="font-weight:500">${t(`net_${v}`)}${v === "lan" ? html` <span class="chip" style="min-height:20px;padding:0 8px;font-size: max(10.5px, calc(12px * var(--fs, 1)))">${t("netDefault")}</span>` : ""}</b><span class="hint">${v === "lan" ? lanSub : t(`netsub_${v}`)}</span></button>`)}</div>
          ${d.listen === "all" ? html`<div class="note bad" role="alert">${t("netWarn")}</div>` : ""}
          ${deviating ? html`<div class="hint" style="font-size: calc(13px * var(--fs, 1))">${deviating === 1 ? t("netDeviateOne") : t("netDeviateMany", { n: deviating })} <a href="#/connections">${t("netDeviateLink")}</a></div>` : ""}
        `)}
        ${d.listen === "lan" ? this._card({ id: "t-lan", sign: "globe", title: t("lanTitle"), sub: t("lanSub") }, html`
            <div class="pills">
              <label class="chip ${lan.own ? "info" : ""}" style="cursor:pointer;min-height:34px;gap:8px"><input type="checkbox" .checked=${lan.own} @change=${(e) => { this.lanDraft = { ...lan, own: e.target.checked }; }}>
                <span style="font-weight:500">${t("lanOwn")}</span><span class="mono">${s.lan_net || ""}</span></label>
              ${lan.nets.map((n) => html`<span class="chip info" style="min-height:34px"><span class="mono">${n}</span>
                <button type="button" style="all:unset;cursor:pointer;display:inline-flex;color:inherit" aria-label=${t("lanRemove")} @click=${() => { this.lanDraft = { ...lan, nets: lan.nets.filter((x) => x !== n) }; }}>${icon("x")}</button></span>`)}
            </div>
            ${lan.own && !s.lan_net ? html`<div class="hint">${t("lanOwnUnknown")}</div>` : ""}
            ${!lan.own && !lan.nets.length ? html`<div class="note warn" role="note">${t("lanNone")}</div>` : ""}
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              <input class="inp mono" style="max-width:220px" placeholder="192.168.80.0/24" aria-label=${t("lanAdd")} .value=${this.lanInput || ""}
                @input=${(e) => { this.lanInput = e.target.value; this.lanErr = ""; }} @keydown=${(e) => { if (e.key === "Enter") this._lanAdd(); }}>
              <button class="btn btn-s" @click=${() => this._lanAdd()}>${t("lanAdd")}</button>
            </div>
            ${this.lanErr ? html`<div class="note bad" role="alert">${this.lanErr}</div>` : ""}
            <div><button type="button" class="btn btn-g" style="padding-left:0" @click=${() => { this.lanDraft = { own: false, nets: ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"] }; }}>${t("lanPrivate")}</button></div>
        `) : ""}`;
  }

  render() {
    const s = this.state, d = this.draft;
    if (!d) return "";
    const own = s.source === "custom";
    const conns = s.connections || [];
    const noClient = conns.some((c) => c.notify_no_client);
    const deviating = conns.filter((c) => c.bind || c.remaddr).length;
    const lan = this._lan();
    const lanSaved = words(s.settings.lan_networks).length;
    const lanSub = lanSaved === 0 ? t("netsub_lan_none") : lanSaved === 1 ? t("netsub_lan_one") : t("netsub_lan_many", { n: lanSaved });
    const ownBroker = this.ownBroker ?? !!d.mqtt_host;
    const page = PAGE_TITLES[this.section] ? this.section : "";
    const shown = page || "net";
    const advanced = d.mqtt_prefix !== "homeassistant" || d.mqtt_base !== "device_proxy" || d.mqtt_interval !== 10;
    const mqttChip = !s.settings.mqtt_enabled ? html`<span class="chip">${t("mqttStateOff")}</span>`
      : !s.mqtt.broker ? html`<span class="chip warn">${t("mqttStateNone")}</span>`
      : html`<span class="chip ${s.mqtt.connected ? "ok" : "warn"}">${s.mqtt.connected ? t("mqttConnected") : t("mqttDisconnected")}</span>`;
    const gateways = conns.filter((c) => c.kind === "enocean" && c.enabled).length;
    const eoStatus = s.enocean_status;
    const check = this.customCheck;
    const ready = !!check && !check.errors.length && !!(this.customText || "").trim();
    const summaries = this._summaries(lanSub, gateways);
    return html`<h1 class="sr">${t("settingsTitle")}</h1>
      <div class="layout ${page ? "" : "index"}">
      <nav class="side" aria-label=${t("settingsTitle")}>${MENU.map(([group, pages]) => html`<div class="sgrp"><span class="label">${t(group)}</span>
        ${pages.map(([id, k]) => html`<a href="#/settings/${id}" class=${id === "net" ? "first" : ""} aria-current=${page === id ? "page" : "false"}>
          <span class="sname">${t(k)}<span class="ssum">${summaries[id][0]}</span></span>${summaries[id][1] || ""}<span class="go">${icon("chevron", 18)}</span></a>`)}</div>`)}</nav>
      <div class="content">
        <a class="back" href="#/settings">\u2039 ${t("settingsTitle")}</a>
        ${shown === "net" ? this._netPage(s, d, lan, lanSub, deviating) : ""}
        ${shown === "clients" ? html`
        ${this._title(t("sClients"), t("sClientsSub"))}
        ${this._card({ id: "t-clients", anchor: "clients", sign: "users", title: t("clientsCard") }, this._clientList(s))}
        ${this._card({ id: "t-newclients", sign: "bell", title: t("newClientsCard") }, html`
          <div class="rows">${switchRow({ label: t("notifyNewClients"), checked: d.notify_new_clients, base: SETTING_DEFAULTS.notify_new_clients, onChange: (v) => { this.draft = { ...this.draft, notify_new_clients: v }; } })}</div>`)}` : ""}

        ${shown === "backup" ? html`
        ${this._title(t("sBackup"), t("sBackupSub"))}
        ${this._card({ id: "t-backup", anchor: "backup", sign: "download", title: t("backupCard") }, html`
          <div class="lines">
            ${this._line(t("backupMake"), html`<a class="btn btn-p" href=${url("api/backup")} download>${icon("download")}${t("download")}</a>`, t("backupMakeSub"))}
            ${this._line(t("backupRestore"), html`<label class="btn btn-s filebtn">${icon("upload")}${t("chooseFile")}
              <input type="file" class="sr" accept=".json,application/json" @change=${this._restoreFile}></label>`, t("backupRestoreSub"))}
          </div>`)}
        ${this._card({ id: "t-others", sign: "upload", title: t("backupOthers") }, html`
          <div class="lines">
            ${this._line(t("srcImport"), html`<button class="btn btn-s" @click=${() => this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true }))}>${icon("upload")}${t("chooseFile")}</button>`, t("srcImportSub"))}
            ${this._line(t("srcExportYaml"), html`<a class="btn btn-s" href=${url(`api/export?disabled=${this.exportDisabled ? 1 : 0}`)} download>${icon("download")}${t("download")}</a>`, t("srcExportSub"))}
          </div>
          <label class="chk" style="min-height:24px"><input type="checkbox" .checked=${this.exportDisabled} @change=${(e) => { this.exportDisabled = e.target.checked; }}><span class="hint" style="font-size: calc(13px * var(--fs, 1))">${t("exportDisabled")}</span></label>`)}` : ""}

        ${shown === "hist" ? html`
        ${this._title(t("sHistory"))}
        ${this._card({ id: "t-hist", anchor: "hist", sign: "clock", title: t("histCard"), sub: t("sHistorySub") }, this._historyRows())}` : ""}

        ${shown === "notify" ? html`
        ${this._title(t("sNotify"), t("sNotifySub"))}
        ${this._card({ id: "t-nwhat", anchor: "notify", sign: "bell", title: t("nWhat") }, html`
            <div class="rows">${[["notify_stuck", "notifyStuck"], ["notify_line_errors", "notifyLine"], ["notify_degraded", "notifyDegraded"], ["notify_ser2net", "notifySer2net"]].map(([k, l]) => this._switch(k, t(l)))}</div>
            <div class="pills">${[["notify_missing", "nMissing"], ["notify_no_client", "nNoClient"], ["silence_minutes", "nNoData"]].map(([k, l]) => {
              const n = conns.filter((c) => c[k]).length;
              return html`<span class="chip ${n ? "ok" : ""}">${t(l)} · ${t("nOf", { n, m: conns.length })}</span>`;
            })}<a href="#/connections" style="font-size: calc(13px * var(--fs, 1))">${t("nPerConnection")}</a></div>
        `)}
        ${this._card({ id: "t-nwhen", sign: "clock", title: t("nWhen") }, html`
            <div class="rows">
              ${this._number("notify_grace", t("rowNotifyGrace"), { unit: "s", hint: t("notifyGraceHint") })}
              ${this._number("no_client_minutes", t("rowNoClient"), { unit: "min", hint: noClient ? t("noClientHint") : t("noClientOff"), disabled: !noClient })}
            </div>
        `)}
        ${this._card({ id: "t-nwhere", sign: "send", title: t("nWhere"), sub: t("nBell") }, html`
            <div class="rows">${this._switch("notify_dismiss", t("notifyDismiss"))}</div>
            <div class="grid2">
              <label class="fld"><span class="lbl">${t("notifyService")}</span><select class="inp" @change=${(e) => { this.draft = { ...d, notify_service: e.target.value }; }}>
                <option value="" .selected=${!d.notify_service}>${t("notifyNone")}</option>
                ${[...new Set([...(this.services || []), ...(d.notify_service ? [d.notify_service] : [])])].map((sv) => html`<option value=${sv} .selected=${d.notify_service === sv}>notify.${sv}</option>`)}</select></label>
              <label class="fld"><span class="lbl">${t("notifyLanguage")}</span><select class="inp" @change=${(e) => { this.draft = { ...d, notify_language: e.target.value }; }}>
                ${LANGUAGES.map(([code, name]) => html`<option value=${code} .selected=${d.notify_language === code}>${name}</option>`)}</select><span class="hint">${t("notifyLanguageHint")}</span></label>
            </div>
            <div class="rows">${this._switch("notify_resolved", t("notifyResolved"), d.notify_service ? "" : t("notifyResolvedNeeds"), !d.notify_service)}</div>
        `)}` : ""}

        ${shown === "mqtt" ? html`
        ${this._title(t("sMqtt"), t("sMqttSub"))}
        ${this._card({ id: "t-mqtt", anchor: "mqtt", sign: "send", title: t("mqttCard"), badge: mqttChip }, html`
          <div class="rows">${this._switch("mqtt_enabled", t("mqttOn"))}</div>
          <details class="expert"><summary>${t("mqttWhat")}</summary>
            <ul class="hint" style="margin:8px 0 0;padding-left:18px">${["mqttWhatSerial", "mqttWhatModbus", "mqttWhatEnocean", "mqttWhatEvents"].map((k) => html`<li style="border:0;padding:0;display:list-item">${t(k)}</li>`)}</ul></details>
        `)}
        <div class="mqtt-more" style=${d.mqtt_enabled ? "" : "opacity:.5"} ?inert=${!d.mqtt_enabled}>
        ${this._card({ id: "t-broker", sign: "globe", title: t("mqttBrokerTitle") }, html`
              <div class="choices" role="radiogroup" aria-label=${t("mqttBrokerTitle")} @keydown=${radioKeys}>${[[false, "mqttAuto", "mqttAutoSub"], [true, "mqttOwn", "mqttOwnSub"]].map(([own, k, sub]) => html`
                <button type="button" class="choice" role="radio" aria-checked=${ownBroker === own ? "true" : "false"} tabindex=${radioTab(ownBroker === own)} @click=${() => this._brokerMode(own)}>
                  <b style="font-weight:500">${t(k)}</b><span class="hint">${t(sub)}</span></button>`)}</div>
              ${ownBroker ? html`
                <div class="grid2">
                  <label class="fld"><span class="lbl">${t("mqttHost")}</span><input aria-invalid=${this._err("mqtt_host").invalid ? "true" : "false"} aria-describedby=${this._err("mqtt_host").describedBy || nothing} class="inp mono" .value=${d.mqtt_host} @input=${(e) => { this._clearError("mqtt_host"); this.draft = { ...this.draft, mqtt_host: e.target.value.trim() }; }}>${this._err("mqtt_host").err}</label>
                  <label class="fld"><span class="lbl">${t("mqttPort")}</span><input aria-invalid=${this._err("mqtt_port").invalid ? "true" : "false"} aria-describedby=${this._err("mqtt_port").describedBy || nothing} class="inp" inputmode="numeric" .value=${String(d.mqtt_port)} @input=${(e) => { this._clearError("mqtt_port"); this.draft = { ...this.draft, mqtt_port: wholeNumber(e, d.mqtt_port) }; }}><span class="hint">${t("mqttTlsHint")}</span>${this._err("mqtt_port").err}</label>
                  <label class="fld"><span class="lbl">${t("mqttUser")}</span><input class="inp" autocomplete="off" .value=${d.mqtt_user} @input=${(e) => { this.draft = { ...this.draft, mqtt_user: e.target.value }; }}></label>
                  <label class="fld"><span class="lbl">${t("mqttPassword")}</span><input class="inp" type="password" autocomplete="new-password" .value=${d.mqtt_password} @input=${(e) => { this.draft = { ...this.draft, mqtt_password: e.target.value }; }}></label>
                </div>
                <div class="rows">${this._switch("mqtt_tls", t("mqttTls"))}</div>`
                : html`<div class="hint">${s.mqtt.broker ? t("mqttFound", { b: s.mqtt.broker }) : t("mqttNoneFound")}</div>`}
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><button class="btn btn-s" ?disabled=${this.mqttTest?.busy} @click=${this._testBroker}>${t("mqttTest")}</button>
                ${this.mqttTest ? this.mqttTest.busy ? html`<span class="hint">${t("mqttTesting")}</span>`
                  : this.mqttTest.ok ? html`<span class="chip ok">${t("mqttTestOk", { target: this.mqttTest.target })}</span>`
                  : html`<span class="chip bad" style="white-space:normal">${t("mqttTestFail", { e: plain(this.mqttTest.error) })}</span>` : ""}</div>
              ${s.mqtt.error && d.mqtt_enabled ? html`<div class="hint">${plain(s.mqtt.error)}</div>` : ""}
            <details class="expert" ?open=${advanced}>
              <summary>${t("mqttAdvanced")}${advanced ? html` <span class="hint">· ${t("mqttAdvancedSet")}</span>` : ""}</summary>
              <div class="expert-body">
                <div class="grid2">
                  <label class="fld"><span class="lbl">${t("mqttPrefix")}</span><input aria-invalid=${this._err("mqtt_prefix").invalid ? "true" : "false"} aria-describedby=${this._err("mqtt_prefix").describedBy || nothing} class="inp mono" .value=${d.mqtt_prefix} @input=${(e) => { this._clearError("mqtt_prefix"); this.draft = { ...this.draft, mqtt_prefix: e.target.value }; }}><span class="hint">${t("mqttPrefixHint")}</span>${this._err("mqtt_prefix").err}</label>
                  <label class="fld"><span class="lbl">${t("mqttBase")}</span><input aria-invalid=${this._err("mqtt_base").invalid ? "true" : "false"} aria-describedby=${this._err("mqtt_base").describedBy || nothing} class="inp mono" .value=${d.mqtt_base} @input=${(e) => { this._clearError("mqtt_base"); this.draft = { ...this.draft, mqtt_base: e.target.value }; }}>${this._err("mqtt_base").err}</label>
                </div>
                <div class="rows">${this._number("mqtt_interval", t("rowMqttInterval"), { unit: "s" })}</div>
                <p class="hint">${t("mqttNames")}</p>
              </div>
            </details>
        `)}
        ${this._card({ id: "t-ids", sign: "file", title: t("mqttIdsTitle"), sub: t("mqttIdsHint") }, html`
              <div><button class="btn btn-s" ?disabled=${this.mqttIds?.busy} @click=${this._checkIds}>${t("mqttIdsCheck")}</button></div>
              ${this._idsResult()}
        `)}
        </div>` : ""}

        ${shown === "enocean" ? html`
        ${this._title(t("sEnocean"), t("sEnoceanSub"))}
        ${this._card({ id: "t-enocean", anchor: "enocean", sign: "enocean", title: t("eoCard"), badge: gateways ? html`<span class="chip ok">${tn("eoStatusOn", gateways, { n: gateways })}</span>` : html`<span class="chip">${t("eoStatusOff")}</span>` }, html`
          ${gateways ? "" : html`<div class="note" style="display:flex;gap:8px;align-items:center">${icon("info")}<span>${t("eoNoGateway")} <a href="#/edit/new">${t("addConnection")}</a></span></div>`}
          ${eoStatus?.port && !eoStatus.listening ? html`<div class="note bad" role="alert">${t("eoStatusClosed", { port: eoStatus.port, e: plain(eoStatus.error || "?") })}</div>` : ""}
          <div class="rows">${this._switch("enocean_discovery", t("eoDiscovery"), t("eoDiscoveryHint"))}</div>
          <details class="expert" ?open=${d.enocean_status_port !== 9199}>
            <summary>${t("eoAdvanced")}${d.enocean_status_port !== 9199 ? html` <span class="hint">· ${t("eoPortCustom")}</span>` : ""}</summary>
            <div class="expert-body">
              <div class="rows">${this._number("enocean_status_port", t("eoStatusPort"), { hint: t("eoStatusPortHint") })}</div>
            </div>
          </details>
        `)}` : ""}

        ${shown === "log" ? html`
        ${this._title(t("sLogging"), t("logSub"))}
        ${this._card({ id: "t-log", anchor: "log", sign: "file", title: t("logAddon") }, html`
          <div class="lines">${this._line(t("logLevel"), html`<select class="inp ctl" aria-label=${t("logLevel")} @change=${(e) => { this.draft = { ...d, log_level: e.target.value }; }}>
            ${[["info", "logNormal"], ["debug", "logDebug"]].map(([v, k]) => html`<option value=${v} .selected=${d.log_level === v}>${t(k)}</option>`)}</select>`, t("logHint"))}</div>`)}
        ${this._card({ id: "t-ev", sign: "list", title: t("evTitle") }, html`
          <div class="rows">
            ${this._number("history_days", t("rowHistoryDays"), { unit: t("unitDays"), hint: t("historyDaysHint") })}
            ${this._number("debounce_count", t("rowDebCount"), { hint: t("rowDebCountHint") })}
            ${this._number("debounce_minutes", t("rowDebMinutes"), { unit: "min", hint: t("debHint") })}
          </div>`)}
        ${this._card({ id: "t-tr", sign: "pulse", title: t("trTitle"), sub: t("trHint") }, html`
          <div class="rows">
            ${this._number("trace_file_mb", t("rowTraceMb"), { unit: "MB" })}
            ${this._number("trace_keep", t("traceKeep"))}
          </div>
          <div class="store" role="status"><span>${t("traceCalc", { mb: d.trace_file_mb * (1 + d.trace_keep), size: d.trace_file_mb, files: 1 + d.trace_keep })}</span>
            <div class="files" aria-hidden="true">${Array.from({ length: Math.min(1 + (d.trace_keep || 0), 21) }, () => html`<i></i>`)}</div></div>`)}` : ""}

        ${shown === "look" ? html`
        ${this._title(t("sLook"), t("lookHint"))}
        ${this._card({ id: "t-look", anchor: "look", sign: "palette", title: t("lookCard") }, html`
            <div class="lines">
${this._lookChoice("lookScheme", "scheme", SCHEMES)}
            ${this._lookChoice("lookMode", "mode", MODES)}
            ${this._lookChoice("lookSize", "size", Object.keys(SIZES))}
          </div>`)}
        ${this._card({ id: "t-lang", sign: "globe", title: t("language") }, html`
          <div class="lines">${this._line(t("language"), html`<select class="inp ctl wide-ctl" aria-label=${t("language")} @change=${(e) => this.dispatchEvent(new CustomEvent("dp-lang", { detail: e.target.value, bubbles: true, composed: true }))}>
                ${LANGUAGES.map(([code, name]) => html`<option value=${code} .selected=${lang === code}>${name}</option>`)}</select>`)}</div>`)}` : ""}
        ${shown === "src" ? html`
        ${this._title(t("sSource"), t("sSourceSub"), "t-src")}
        ${this._card({ id: "t-source", anchor: "src", sign: "file", title: t("srcCard") }, html`
          <div class="choices" role="radiogroup" aria-labelledby="t-source" @keydown=${radioKeys}>
            <button type="button" class="choice" role="radio" aria-checked=${!own ? "true" : "false"} tabindex=${radioTab(!own)} @click=${() => this._useForms()}>
              <b style="font-weight:500">${t("srcForms")}</b><span class="hint">${t("srcFormsSub")}</span></button>
            <button type="button" class="choice" role="radio" aria-checked=${own ? "true" : "false"} tabindex=${radioTab(own)} @click=${() => this._chooseOwn()}>
              <b style="font-weight:500">${t("srcOwn")}</b><span class="hint">${own ? t("srcOwnOn") : this.custom?.exists ? t("srcOwnSaved") : t("srcOwnNone")}</span></button>
          </div>
        `)}
        ${this._card({ id: "t-files", sign: "chip", title: t("filesCard") }, html`
          <div><a href="#/settings/src" @click=${(e) => { e.preventDefault(); this._toggleRuntime(); }}>${this.runtime ? t("runtimeHide") : t("srcRuntime")}</a></div>
          ${this.runtime ? html`
            <div class="row"><div style="flex:1;min-width:220px"><b style="font-weight:500">${t("runtimeTitle")}</b><p class="hint" style="margin-top:4px">${t("runtimeHint")}</p></div>
              <div style="display:flex;gap:8px"><button class="btn btn-s" @click=${this._copyRuntime}>${icon("copy")}${this.copied ? t("copied") : t("copy")}</button></div></div>
            <pre class="code runtime">${this.runtime.text || "–"}</pre>
            <div class="hint">${this.runtime.ts ? `${fmtTime(this.runtime.ts)} · ` : ""}${tn("runtimeConns", this.runtime.connections, { n: this.runtime.connections })} · ${t("runtimeFoot")}</div>` : ""}
          ${own || this.customOpen ? html`
            <div class="expert-body">
              ${own ? html`<div class="note warn" role="note">${t("ownWarn")}</div>` : ""}
              <div class="hint">${t("ownHint")}</div>
              <textarea class="inp mono editor" aria-label="ser2net.yaml" .value=${this.customText || ""} @input=${(e) => this._edited(e)}></textarea>
              <div class="row">
                ${check ? check.errors.length ? html`<div class="note bad" style="flex:1" role="alert">${check.errors.map((n) => html`<div>${noteText(n)}</div>`)}</div>`
                  : html`<span class="chip ok">${tn("checkOk", check.connections.length, { n: check.connections.length })}</span>` : html`<span class="hint">${t("checking")}</span>`}
                <button class="btn btn-g" @click=${() => this._fill()}>${t("fillForms")}</button>
              </div>
              ${check && check.notes.length ? html`<div class="hint">${check.notes.map((n) => html`<div>${noteText(n)}</div>`)}</div>` : ""}
              <div class="row" style="justify-content:flex-end;gap:12px;align-items:flex-start">
                <div style="text-align:right"><button class="btn btn-s" ?disabled=${!ready} @click=${() => this._saveCustom(false)}>${t("saveFile")}</button><div class="hint" style="margin-top:2px">${t("saveFileHint")}</div></div>
                <div style="text-align:right"><button class="btn btn-p" ?disabled=${!ready} @click=${() => this._saveCustom(true)}>${t("saveUse")}</button><div class="hint" style="margin-top:2px">${t("saveUseHint")}</div></div>
              </div>
            </div>` : html`<div class="row" style="border-top:1px solid var(--line-2);padding-top:12px">
              <span class="hint">${this.custom?.exists ? t("ownEditHint") : t("ownCreateHint")}</span>
              <button class="btn btn-s" @click=${() => { this.customOpen = true; if (!this.custom?.exists) this._check(); }}>${this.custom?.exists ? t("ownEdit") : t("ownCreate")}</button></div>`}
        `)}` : ""}

        ${shown === "about" ? this._about(s) : ""}
        ${this._saveBar()}
      </div></div>`;
  }
}
