// Small helpers shared by the pages: formats, icons, the switch, copying, confirming.
import { html, nothing, svg } from "lit";
import { api } from "./api.js";
import { autoClientName, clientHost, clientName, connectionClientName, lang, ownClientName, t, plain } from "./i18n.js";

/** The mark of device_proxy/icon.png (tools/render_images.py): a D-sub socket fanning out to three clients. */
const mark = () => svg`<rect width="128" height="128" rx="28" fill="#0A6AA8"></rect>
  <path fill="none" stroke="#FFFFFF" stroke-width="7.5" stroke-linecap="round" stroke-linejoin="round"
    d="M18.6 49Q18 45 22 45H66Q70 45 69.4 49L65.1 79Q64.5 83 60.5 83H27.5Q23.5 83 22.9 79ZM67.3 64H103M79 64L98 36M79 64L98 92"></path>
  <g fill="#FFFFFF">${[[98, 36], [103.5, 64], [98, 92]].map(([x, y]) => svg`<circle cx=${x} cy=${y} r="9.5"></circle>`)}
    ${[[31, 57.5], [44, 57.5], [57, 57.5], [37.5, 70.5], [50.5, 70.5]].map(([x, y]) => svg`<circle cx=${x} cy=${y} r="4"></circle>`)}</g>`;

export const logo = (size = 36) => html`<svg width=${size} height=${size} viewBox="0 0 128 128" aria-hidden="true" style="flex:none">${mark()}</svg>`;

/** The logo with its wordmark, as device_proxy/logo.png, in the colours of the scheme shown. */
export const brand = () => html`<span class="brand">
  <svg width="72" height="72" viewBox="0 0 128 128" aria-hidden="true">${mark()}</svg>
  <span><span class="word">Device<b>Proxy</b></span><span class="claim">SERIAL · MODBUS · NETWORK</span></span></span>`;

const ICONS = {
  lock: "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  users: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20a6 6 0 0 1 12 0M16 11a3 3 0 0 0 0-6M17 14a5 5 0 0 1 4 6",
  bell: "M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
  send: "M4 12l16-8-6 16-3-7z",
  chip: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  palette: "M12 3a9 9 0 1 0 0 18c2 0 1-3 3-3h3a3 3 0 0 0 3-3c0-7-4-12-9-12zM8 10h.01M12 7h.01M16 10h.01",
  plus: "M12 5v14M5 12h14",
  book: "M12 6v15M12 6C10 4.5 7 4 3 4v15c4 0 7 .5 9 2 2-1.5 5-2 9-2V4c-4 0-7 .5-9 2z",
  bug: "M9 9V7a3 3 0 0 1 6 0v2M7 10h10v4a5 5 0 0 1-10 0zM12 12v7M3 13h4M17 13h4M4 20l4-3M20 20l-4-3M4 7l4 4M20 7l-4 4",
  star: "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z",
  coffee: "M4 9h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5zM17 10h1a3 3 0 0 1 0 6h-1M8 3v3M12 3v3",
  heart: "M12 20s-8-4.9-8-11a4.5 4.5 0 0 1 8-2.8A4.5 4.5 0 0 1 20 9c0 6.1-8 11-8 11z",
  card: "M3 6h18v12H3zM3 10h18M7 15h3",
  menu: "M4 6h16M4 12h16M4 18h16",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
  chevron: "M6 9l6 6 6-6",
  check: "M5 12l5 5L20 7",
  upload: "M12 15V3M7 8l5-5 5 5M5 21h14",
  x: "M6 6l12 12M18 6L6 18",
  pencil: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  download: "M12 3v12M7 10l5 5 5-5M5 21h14",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  copy: "M9 9h12v12H9zM5 15V5a2 2 0 0 1 2-2h10",
  external: "M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5",
  warn: "M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  info: "M12 16v-4M12 8h.01M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5",
  serial: "M3 8h14l-2 8H5zM7 12h.01M10 12h.01M13 12h.01M17 12h4",
  modbus: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01M12 10v4",
  enocean: "M12 13v8M9 21h6M8.5 9.5a5 5 0 0 1 7 0M5.6 6.6a9 9 0 0 1 12.8 0M12 13h.01",
  onewire: "M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0zM2 21h4M18 21h4M6 21c0-1 .5-2 1.5-2.5M18 21c0-1-.5-2-1.5-2.5",
  tcp: "M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4",
  plug: "M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  pulse: "M22 12h-4l-3 9L9 3l-3 9H2",
  gear: "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  link: "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7",
};

/** A grey bar that stands for a line of text or a figure while a page loads. */
export const sk = (w = "100%", h = 10, r = 5) => html`<span class="sk" style="width:${w};height:${h}px;border-radius:${r}px"></span>`;

const skRows = () => html`<section class="card">${sk("25%", 14)}${[0, 1, 2].map((i) => html`<div class="sk-row">${sk(`${30 + i * 12}%`, 12)}${sk("52px", 24, 12)}</div>`)}</section>`;
const skFields = (n) => html`<div class="grid2">${Array.from({ length: n }, () => html`<div class="sk-fld">${sk("40%", 9)}${sk("100%", 42, 10)}</div>`)}</div>`;

/** The placeholder of a page while its data loads, in the shape of the page: the title is real where it is known. */
export function skeleton(page, title = "") {
  const head = html`<div style="display:flex;flex-direction:column;gap:10px">${title ? html`<h1>${title}</h1>` : sk("45%", 28, 8)}${sk("60%", 10)}</div>`;
  const body = {
    connections: () => html`${head}${skRows()}${skRows()}`,
    connection: () => html`${sk("160px", 9)}${head}<div class="pair">${[0, 1].map(() => html`<section class="card">${sk("40%", 14)}${sk("30%", 30)}${sk("100%", 60, 8)}</section>`)}</div>
      <section class="card">${sk("30%", 14)}${sk("100%", 9)}${sk("80%", 9)}</section>`,
    edit: () => html`${sk("160px", 9)}${sk("40%", 28, 8)}<section class="card">${sk("25%", 14)}${skFields(1)}</section><section class="card">${sk("30%", 14)}${skFields(2)}${skFields(2)}</section>`,
    events: () => html`${head}<div class="sk-row">${sk("180px", 40, 10)}${sk("100%", 40, 10)}</div>
      <section class="card">${Array.from({ length: 6 }, (_, i) => html`<div class="sk-row">${sk("70px", 9)}${sk("54px", 20, 10)}${sk(`${40 + (i * 11) % 45}%`, 9)}</div>`)}</section>`,
    settings: () => html`<div class="sk-side"><div style="display:flex;flex-direction:column;gap:14px">${[0, 1, 2, 3, 4, 5].map((i) => sk(`${50 + (i * 9) % 35}%`, 10))}</div>
      <section class="card">${sk("35%", 14)}${sk("70%", 9)}${skFields(2)}${sk("100%", 60, 10)}</section></div>`,
    trace: () => html`${head}${sk("320px", 42, 10)}<section class="card">${sk("40%", 14)}${sk("100%", 160, 10)}</section>`,
  }[page] || (() => html`${head}<section class="card">${sk("40%", 14)}${sk("100%", 9)}</section>`);
  return html`<div class="skel" aria-busy="true"><span class="sr">${t("loading")}</span>${body()}</div>`;
}

export const icon = (name, size = 18) => html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${svg`<path d=${ICONS[name]}></path>`}</svg>`;

export function fmtBytes(n) {
  if (n === null || n === undefined) return "–";
  const units = ["B", "kB", "MB", "GB"];
  let value = n, unit = 0;
  while (value >= 1000 && unit < units.length - 1) { value /= 1000; unit++; }
  return `${value.toLocaleString(lang, { maximumFractionDigits: unit ? 1 : 0 })} ${units[unit]}`;
}

const RATE_KEPT = 30; // about a minute of state polls
const rates = new Map();

/** Remember the data rate of every connection from each state poll, so a card has a curve when the page opens. */
export function recordRates(connections) {
  const ids = new Set(connections.map((c) => c.id));
  for (const id of rates.keys()) if (!ids.has(id)) rates.delete(id);
  for (const c of connections) rates.set(c.id, [...(rates.get(c.id) || []), c.data_rate || 0].slice(-RATE_KEPT));
}

export const rateHistory = (id) => rates.get(id) || [];

/** A small area curve of the values, scaled to their peak. */
export function sparkline(values, { w = 84, h = 26, label = "" } = {}) {
  const v = values.length > 1 ? values : [0, 0];
  const max = Math.max(...v, 1), step = w / (v.length - 1);
  const points = v.map((x, i) => `${(i * step).toFixed(1)},${(h - 2 - (x / max) * (h - 5)).toFixed(1)}`).join(" L");
  return html`<svg viewBox="0 0 ${w} ${h}" width=${w} height=${h} role="img" aria-label=${label} style="flex:none">
    ${svg`<path d="M0,${h} L${points} L${w},${h} Z" fill="var(--accent-soft)"></path>
    <path d="M${points}" fill="none" stroke="var(--accent)" stroke-width="1.5" stroke-linejoin="round"></path>`}</svg>`;
}

// something that came must not read as nothing beside its packets
export const fmtRate = (bytesPerSecond) => (bytesPerSecond > 0 && bytesPerSecond < 1 ? "< 1 B/s" : `${fmtBytes(Math.round(bytesPerSecond || 0))}/s`);

/** What saving does to the running connections, in one line ("" when nothing). */
export function effectsText(list) {
  if (!list || !list.length) return "";
  return `${t("effLead")} ${list.map((e) => t(e.effect === "stop" ? "effStop" : "effRestart", { n: e.name })
    + (e.clients ? t(e.effect === "stop" ? "effClientsStop" : "effClients", { c: e.clients }) : "")).join(" · ")}`;
}

/** effectsText of an effects check before a confirm; "" when the check fails. */
export async function effectsOf(path, body) {
  try {
    return effectsText((await api(path, body === undefined ? {} : { method: "POST", body })).effects);
  } catch { return ""; }
}

/** A confirm question with what it does to the running connections after it. */
export const withEffects = (question, effects) => (effects ? `${question} ${effects}.` : question);

/** Connections that worked before the last change of the configuration and do not now. */
export function brokenByChange(s) {
  const change = s.last_change;
  if (!change || Date.now() / 1000 - change.ts > 86400) return [];
  return s.connections.filter((c) => change.working.includes(c.id) && connectionState(c, s.ser2net_running)[1] === "bad");
}

const MQTT_HIDDEN = "device_proxy.mqtt_note_hidden";
const mqttHidden = () => { try { return !!localStorage.getItem(MQTT_HIDDEN); } catch { return false; } };

/** The way to the broker when the entities cannot reach Home Assistant. Without any broker that may
 * be just as wanted (MQTT is on by default), so that note can be hidden; a lost broker cannot. */
export function mqttNote(page, s) {
  if (!s.settings.mqtt_enabled || s.mqtt.connected) return "";
  const lost = s.mqtt.broker && s.mqtt.error;
  if (s.mqtt.broker ? !lost : mqttHidden()) return "";
  const hide = () => { try { localStorage.setItem(MQTT_HIDDEN, "1"); } catch { /* private window */ } page.requestUpdate(); };
  const open = () => { page._mqttOpen = true; page.requestUpdate(); };
  return html`<div class="note foldnote ${lost ? "warn" : "info"} ${page._mqttOpen ? "open" : ""}" role="status" style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between">
    <span class="txt">${lost ? t("mqttNoteLost", { b: s.mqtt.broker, e: plain(s.mqtt.error) }) : t("mqttNoteNone")}</span>
    <button class="btn btn-g more" aria-expanded="false" @click=${open}>${t("noteMore")}</button>
    <span class="acts" style="display:flex;gap:8px;align-items:center">${lost ? "" : html`<button class="btn btn-g" @click=${hide}>${t("mqttNoteHide")}</button>`}<a class="btn btn-s" href="#/settings/mqtt" style="text-decoration:none">${t(lost ? "mqttNoteCheck" : "mqttNoteSet")}</a></span></div>`;
}

/** The way back after a change that broke a connection: the configuration before it. */
export function changeNote(page, s, only = "") {
  const broken = brokenByChange(s).filter((c) => !only || c.id === only);
  if (!broken.length) return "";
  const restore = async () => {
    if (!(await confirmDialog(page, t("restoreConfirm"), t("restore")))) return;
    try {
      await api(`api/versions/${s.last_change.version}/restore`, { method: "POST" });
      page.toast(t("saved"));
      page.refresh();
    } catch (err) { page.toast(`${t("error")}: ${err.message}`); }
  };
  return html`<div class="note warn" role="status" style="display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between">
    <span>${t("brokenByChange", { n: broken.map((c) => c.name).join(", "), t: fmtTime(s.last_change.ts, false) })}</span>
    <button class="btn btn-s" @click=${restore}>${t("restoreBefore")}</button></div>`;
}

export function fmtTime(ts, withDate = true, seconds = false) {
  if (!ts) return t("never");
  const d = new Date(ts * 1000);
  const today = new Date();
  const time = d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}) });
  if (!withDate || d.toDateString() === today.toDateString()) return time;
  const yesterday = new Date(today.getTime() - 86400000);
  if (d.toDateString() === yesterday.toDateString()) return `${t("yesterday")} ${time}`;
  return `${d.toLocaleDateString(lang, { day: "2-digit", month: "2-digit" })} ${time}`;
}

export function fmtAgo(ts) {
  if (!ts) return t("never");
  const seconds = Math.max(0, Date.now() / 1000 - ts);
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  if (seconds < 60) return rtf.format(-Math.floor(seconds), "second");
  if (seconds < 3600) return rtf.format(-Math.floor(seconds / 60), "minute");
  if (seconds < 86400) return rtf.format(-Math.floor(seconds / 3600), "hour");
  return rtf.format(-Math.floor(seconds / 86400), "day");
}

/** How long since a moment, for "since …" texts: "seit 30 Min", not "seit vor 30 Minuten". */
export const fmtSince = (ts) => fmtDuration(Date.now() / 1000 - ts);

/** How long, in the two largest units that matter. */
export function fmtDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return t("durSeconds", { s });
  const m = Math.floor(s / 60), h = Math.floor(m / 60), d = Math.floor(h / 24);
  if (d) return t("durDays", { d, h: h % 24 });
  return h ? t("durHours", { h, m: m % 60 }) : t("durMinutes", { m });
}

/** The whole number typed into a field; anything but digits keeps the old value (and shows it again), never NaN. */
export function wholeNumber(e, old) {
  const text = e.target.value.trim();
  if (/^\d*$/.test(text)) return Number(text || 0);
  e.target.value = String(old ?? "");
  return old;
}

/** How many clients a connection takes at a time. */
export const clientLimit = (c) => (c.single_connection ? 1 : c.max_clients);

/** Where a proxy's device is: the serial device or host:port. */
/** Items joined sixteen to a line, so hex and ASCII break at the same bytes. */
/** Bytes in lines of 16, on a phone of 8: hex and ASCII then fit side by side. */
export const hexLines = (items, sep) => {
  const n = matchMedia("(max-width: 600px)").matches ? 8 : 16;
  return Array.from({ length: Math.ceil(items.length / n) }, (_, i) => items.slice(i * n, i * n + n).join(sep)).join("\n");
};

/** The badge word of a live line: the direction as seen from the device, or the Modbus request/answer. */
export const dirLabel = (direction, kind) => (direction === "rx" || direction === "tx" ? t(`${kind === "modbus" || kind === "onewire" ? "dirmb" : "dir"}_${direction}`) : direction.toUpperCase());

export const usesDevice = (c) => (c.kind === "serial" && c.source !== "tcp") || c.link === "rtu" || c.link === "rtu_listen" || c.link === "serial";
/** A test connection's device in Home Assistant: its name always starts with "Test: ". */
export const testDeviceName = (name) => (name.startsWith("Test: ") ? name : `Test: ${name}`);

/** What Home Assistant gets from a test connection, as a text key with its values. */
export const awayKey = (c) => (c.test_entities && (c.register_entities || "").trim()
  ? ["tcAwayEntities", { name: testDeviceName(c.name) }] : ["tcAway", {}]);

export const proxyTarget = (c) => c.link === "recording" ? c.replay_name : usesDevice(c) ? c.device : c.kind === "onewire" && c.link === "usb" ? "USB" : `${c.host.includes(":") ? `[${c.host}]` : c.host}:${c.host_port}`;
export const modbusTarget = proxyTarget;

/** The device's own web page, or "" where there is none to open: a device at this host, or an
 * address the browser cannot reach (this host's loopback, Home Assistant's inner network, an app's
 * name). HTTP(S) devices have it at their port; for other network devices and gateways it is a
 * guess, port 80 of the same host. */
export function webAddress(c) {
  const host = (c.host || "").trim();
  if (usesDevice(c) || (c.kind === "onewire" && c.link !== "link") || !/^[\w.:-]+$/.test(host)) return "";
  if (/^(localhost$|127\.|0\.0\.0\.0$|::1?$|172\.30\.3[23]\.|(core|local|[0-9a-f]{8})-)/i.test(host)) return "";
  const own = c.kind === "tcp" && (c.tls_device || c.tcp_decode === "http");
  const at = host.includes(":") ? `[${host}]` : host;
  try { return new URL(own ? `${c.tls_device ? "https" : "http"}://${at}:${c.host_port}/` : `http://${at}/`).href; } catch { return ""; }
}

export const fmtSerial = (c) => `${c.baud} ${c.data_bits}${c.parity.toUpperCase()}${c.stop_bits}`;

export const toggle = (checked, label, onChange, disabled = false) => html`<button type="button" class="switch" role="switch"
  aria-checked=${checked ? "true" : "false"} aria-label=${label} ?disabled=${disabled} @click=${() => onChange(!checked)}><span></span></button>`;

/** After a change that redraws a row: the focus back to its field, or to its switch when the field is gone. */
const refocus = (row) => requestAnimationFrame(() => row?.querySelector("input, .switch")?.focus());

/** A full-width field with its unit beside it; used inside a label, so the unit is part of the field's name. */
export const withUnit = (input, unit) => unit ? html`<span class="unit wide">${input}<span>${unit}</span></span>` : input;

/** One setting as a row: name and explanation left, a narrow field with its unit (and a switch) right.
 * on: 0 means off, the switch sets this value or 0. base: the default; a value that differs is marked,
 * with a link back to it. err: the field's error line (its id is describedBy). An emptied field changes
 * nothing until a number is typed; leaving it empty shows the value again. */
export function settingRow({ id, label, hint = "", value, onValue, unit = "", on = null, base, err = "", invalid = false, describedBy = "", disabled = false }) {
  const off = on !== null && !value, changed = base !== undefined && value !== base;
  const was = on !== null && !base ? t("rowDefaultOff") : t("rowDefault", { v: `${base}${unit ? ` ${unit}` : ""}` });
  const input = (e) => {
    if (!e.target.value.trim()) return; // being retyped: not 0, which would switch it off
    const v = wholeNumber(e, value);
    onValue(v);
    if (on !== null && !v) refocus(e.target.closest(".srow"));
  };
  return html`<div class="fld srow ${disabled ? "off" : ""}">
    <div class="stext"><span class="lblrow">${off ? html`<span class="lbl">${label}</span>` : html`<label class="lbl" for=${id}>${label}</label>`}${changed ? html`<span class="chip info">${t("rowChanged")}</span>` : ""}</span>
      ${hint || changed ? html`<span class="hint">${hint}${changed ? html` <button type="button" class="reset" ?disabled=${disabled} @click=${(e) => { const row = e.target.closest(".srow"); onValue(base); refocus(row); }}>${was}</button>` : ""}</span>` : ""}
      ${err}</div>
    <div class="sctl">
      ${off ? "" : html`<span class="unit"><input class="inp" id=${id} .value=${String(value ?? "")} inputmode="numeric" ?disabled=${disabled}
        aria-invalid=${invalid ? "true" : "false"} aria-describedby=${[unit ? `${id}-unit` : "", describedBy].filter(Boolean).join(" ") || nothing} @input=${input}
        @blur=${(e) => { if (!e.target.value.trim()) e.target.value = String(value ?? ""); }}><span id=${`${id}-unit`}>${unit}</span></span>`}
      ${on !== null ? toggle(!off, off ? label : t("rowSwitchOf", { n: label }), (v) => onValue(v ? on : 0), disabled) : ""}
    </div></div>`;
}

/** A yes/no setting as a row with a switch; base: the default, a value that differs is marked, with a link back to it. */
export function switchRow({ label, hint = "", checked, onChange, base, disabled = false }) {
  const changed = base !== undefined && !!checked !== !!base;
  return html`<div class="fld srow ${disabled ? "off" : ""}">
    <div class="stext"><span class="lblrow"><span class="lbl">${label}</span>${changed ? html`<span class="chip info">${t("rowChanged")}</span>` : ""}</span>
      ${hint || changed ? html`<span class="hint">${hint}${changed ? html` <button type="button" class="reset" ?disabled=${disabled} @click=${(e) => { const row = e.target.closest(".srow"); onChange(!!base); refocus(row); }}>${t(base ? "rowDefaultOn" : "rowDefaultOff")}</button>` : ""}</span>` : ""}</div>
    <div class="sctl">${toggle(!!checked, label, onChange, disabled)}</div></div>`;
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const done = document.execCommand("copy");
    area.remove();
    return done;
  }
}

/** Running, but something to look at: a 1-Wire device that is missing, or Modbus exceptions and
 * timeouts that came since the counters were marked as seen. */
const hasNote = (c) => {
  const m = c[c.kind] || {};
  if (c.kind === "onewire") return !!m.missing?.length;
  return c.kind === "modbus" && ["timeouts", "exceptions"].some((f) => (m[f] ?? 0) > (m.seen?.[f] ?? 0));
};

/** The state of a connection as one word plus a chip class. */
export function connectionState(c, ser2netRunning) {
  if (!c.enabled) return ["stDisabled", ""];
  if (c.present === false) return ["stMissing", "bad"];
  if (c.kind !== "serial") {
    const m = c[c.kind] || {};
    if (c.recording?.missing) return ["tcMissing", "bad"];
    if (m.listen_error) return ["stPortBusy", "bad"];
    if (m.serves) return !m.connected ? ["stConnecting", "warn"] : ["stFbStandby", "info"];
    if (m.fallback?.active === "fallback") return ["stOnFallback", "warn"];
    if (!m.listening) return ["stStarting", "warn"];
    if (m.reachable === false) return ["stUnreachable", "bad"];
    if (m.exclusive_peer) return ["stReserved", "info"];
    if (c.kind === "enocean" && !m.connected) return ["stConnecting", "warn"];
    return hasNote(c) ? ["stRunningNote", "warn"] : ["stRunning", "ok"];
  }
  if (!ser2netRunning) return ["stWaiting", "warn"];
  if (c.pending === "reconfigured") return ["stPending", "info"];
  return ["stRunning", "ok"];
}

/** A link to a card of the connection page: the page shows the card's tab and scrolls to it. */
export function jumpTo(ev, id) {
  ev.preventDefault();
  ev.currentTarget.dispatchEvent(new CustomEvent("dp-jump", { detail: id, bubbles: true, composed: true }));
}

/** Trouble marked as seen, for everyone who looks: "counters" start again from 0,
 * the "last_error" stays hidden until the next one. */
export async function markSeen(ev, id, what) {
  const from = ev.currentTarget;
  const say = (name, detail) => from.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
  try {
    await api(`api/connections/${id}/acknowledge`, { method: "POST", body: { what } });
    say("dp-refresh");
  } catch (err) { say("dp-toast", `${t("error")}: ${err.message}`); }
}

/** The button that marks trouble as seen. */
export const seenButton = (id, what) => html`<button class="seen" @click=${(ev) => markSeen(ev, id, what)}
  title=${t(what === "counters" ? "seenCounters" : "seenLastError")}>${icon("check", 15)}${t("seen")}</button>`;

/** "Last error: … · 08:36:34" with its details to fold out ({ open, toggle, body }), without any
 * a link to the recent events on the page, and a button to mark it as seen; hidden once seen, until a newer error comes. A device that is down still
 * has it: that error is not over. */
export function lastErrorNote(c, s, more = null) {
  if (!s.last_error || (s.seen?.last_error_at != null && (s.last_error_at || 0) <= s.seen.last_error_at)) return "";
  const down = s.reachable === false;
  return html`<div class="note ${down ? "bad" : "warn"} acts">
    <span>${t("mbLastError")}: ${plain(s.last_error)}${s.last_error_at ? ` · ${fmtTime(s.last_error_at, true, true)}` : ""}</span>
    ${more ? html`<button class="seen more" aria-expanded=${more.open ? "true" : "false"} aria-controls="fault" @click=${more.toggle}>${t("faultDetails")}${icon("chevron", 15)}</button>`
      : html`<button class="seen" @click=${(ev) => jumpTo(ev, "recent")} title=${t("jumpRecent")} aria-label=${t("jumpRecent")}>${icon("link", 15)}</button>`}
    ${down ? "" : seenButton(c.id, "last_error")}
    ${more ? html`<div id="fault" class="fault" ?hidden=${!more.open}>${more.open ? more.body() : ""}</div>` : ""}</div>`;
}

/** A foldable card that remembers in the browser whether it was opened; `sectionId` is the anchor to jump to,
 * `open` whether it is open while nothing was chosen. */
export function foldCard(key, id, title, sub, body, force = false, sectionId = "", open = false) {
  let pref = null;
  try { pref = localStorage.getItem(key); } catch { /* private window */ }
  return html`<section class="card" id=${sectionId || nothing} aria-labelledby=${id}>
    <style>
      .tc > summary { cursor: pointer; display: flex; align-items: center; gap: 8px; list-style: none; border-radius: 10px; margin: -6px -8px; padding: 6px 8px; }
      .tc > summary::-webkit-details-marker { display: none; }
      .tc > summary:hover { background: var(--surface-2); }
      .tc .chev { margin-left: auto; flex: none; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-hover); font-size: calc(13px * var(--fs, 1)); font-weight: 500; }
      .tc .chev svg { transition: transform .15s; }
      .tc[open] .chev svg { transform: rotate(180deg); }
      .tc .chev .on { display: none; } .tc[open] .chev .on { display: inline; } .tc[open] .chev .off { display: none; }
    </style>
    <details class="tc" ?open=${pref === "1" || (pref === null && open) || force} @toggle=${(e) => {
      const byHand = e.target._byHand;
      e.target._byHand = false; // one click, one toggle: what opens it later is not the user's
      if (pref === null && e.target.open === open) return; // opened by itself: nothing chosen yet
      if (force && e.target.open && !byHand) return; // forced open: an earlier fold stays chosen
      try { localStorage.setItem(key, e.target.open ? "1" : "0"); } catch { /* private window */ } }}>
      <summary @click=${(e) => { e.currentTarget.parentElement._byHand = true; }}><span style="min-width:0"><h2 id=${id} style="display:inline">${title}</h2> <span class="hint">· ${sub}</span></span>
        <span class="chev"><span class="off">${t("toolsShow")}</span><span class="on">${t("toolsHide")}</span>${icon("chevron", 18)}</span></summary>
      <div style="display:flex;flex-direction:column;gap:12px;margin-top:16px">${body}</div>
    </details>
  </section>`;
}

/** The Tools card. */
export const toolsCard = (key, id, sub, body, force = false) => foldCard(key, id, t("tools"), sub, body, force, "", true);

/** The row [data-find="<id>"], a device the search found: to the middle of the page and marked for a
 *  moment. false as long as there is no such row. */
export function flashRow(root, id) {
  const row = root.querySelector(`[data-find="${CSS.escape(String(id))}"]`);
  if (!row) return false;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  row.style.background = "var(--accent-soft)";
  clearTimeout(row._flash);
  row._flash = setTimeout(() => { row.style.background = ""; }, 2000);
  return true;
}

export const navigate = (hash) => { location.hash = hash; };

/** The focused element, also inside shadow roots. */
export function focused() {
  let el = document.activeElement;
  while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
  return el;
}

/** How far from the bottom of the window a toast stands so as not to cover a bar there (the save
 *  bar of the settings, the buttons of the form); null: no bar in the way. */
export function clearOf(bar, height) {
  return bar && bar.top > height * 0.6 && bar.top < height ? Math.round(height - bar.top + 12) : null;
}

/** Keeps Tab inside a dialog's box. */
/** Arrow keys, Home and End in a radio group (role="radiogroup"), as with native radio
 *  buttons: the next or previous choice is focused and chosen. Tab reaches the group once,
 *  at its chosen button (tabindex from radioTab). */
export function radioKeys(e) {
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!step && e.key !== "Home" && e.key !== "End") return;
  const radios = [...e.currentTarget.querySelectorAll('[role="radio"]')].filter((r) => !r.disabled);
  const at = radios.indexOf(e.target.closest('[role="radio"]'));
  if (at < 0) return;
  e.preventDefault();
  const next = radios[e.key === "Home" ? 0 : e.key === "End" ? radios.length - 1 : (at + step + radios.length) % radios.length];
  next.focus();
  if (next.getAttribute("aria-checked") !== "true") next.click();
}

export const radioTab = (checked) => (checked ? "0" : "-1");

export function trapTab(e, box) {
  if (e.key !== "Tab" || !box) return;
  const items = [...box.querySelectorAll('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')].filter((el) => !el.disabled);
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1], now = focused();
  // the box itself has the focus right after it opens
  if (e.shiftKey && (now === first || now === box || !box.contains(now))) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && (now === last || !box.contains(now))) { e.preventDefault(); first.focus(); }
}

/** Asks for a text in the page: the text, or false when cancelled. */
export function textDialog(host, message, confirmLabel, text, hintText = "", choice = undefined) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dp-confirm");
    Object.assign(dialog, { message, confirmLabel, text, hintText, choice });
    dialog.addEventListener("done", (e) => { dialog.remove(); resolve(e.detail); });
    (host.shadowRoot || document.body).appendChild(dialog);
  });
}

/** A confirm dialog in the page (window.confirm is blocked in some frames). */
/** The name of a client in a list and the pencil that changes it. */
export function clientLabel(page, address, connection = "") {
  const name = clientName(address, connection);
  const rename = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const host = clientHost(address);
    const own = connectionClientName(address, connection), all = ownClientName(address);
    // on a connection: its own name or the one for all (Home Assistant's integrations share an address)
    const choice = connection ? { label: t("clientNameHere"), checked: !!own, texts: [all, own] } : undefined;
    const answer = await textDialog(page, t("clientRename", { h: host }), t("save"), connection ? (own || all) : all, autoClientName(address), choice);
    if (answer === false) return;
    const save = (body) => api("api/clients/name", { method: "POST", body: { host, ...body } });
    try {
      if (!choice) await save({ name: answer });
      else if (answer.checked) await save({ name: answer.text, connection });
      else {
        await save({ name: answer.text });
        if (own) await save({ name: "", connection }); // the name for all applies here again
      }
      page.refresh();
    } catch (err) { page.toast(`${t("error")}: ${err.message}`); }
  };
  return html` <span style="white-space:nowrap">${name ? html`<b style="font-family:inherit;font-weight:500">${name}</b>` : ""}<button class="iconbtn tap" style="width:26px;height:26px;margin-left:4px;vertical-align:middle" aria-label=${t("clientRename", { h: clientHost(address) })} title=${t("clientRenameShort")} @click=${rename}>${icon("pencil", 14)}</button></span>`;
}

/** A missing device's adapter plugged in elsewhere: one button per adapter it may be. */
export function movedNote(c, use) {
  const found = c.moved_to || [];
  if (c.present !== false || !found.length) return nothing;
  return html`<div class="note warn" role="note" style="display:flex;flex-direction:column;gap:8px" @click=${(e) => e.stopPropagation()}>
    <span>${t(found.length === 1 ? "movedOne" : "movedMany", { d: c.device })}</span>
    ${found.map((d) => html`<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <span class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)));overflow-wrap:anywhere;flex:1;min-width:0">${d.stable}${d.product ? html` <span class="hint">· ${d.product}${d.serial ? ` · ${d.serial}` : ""}</span>` : ""}</span>
      <button class="btn btn-s" @click=${(e) => { e.preventDefault(); use(d); }}>${t("movedUse")}</button></div>`)}
  </div>`;
}

// more: { heading, danger: red button, option: a check box; the answer is then { option } }
export function confirmDialog(host, message, confirmLabel, more = {}) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dp-confirm");
    dialog.message = message;
    dialog.confirmLabel = confirmLabel || t("confirm");
    Object.assign(dialog, more);
    dialog.addEventListener("done", (e) => { dialog.remove(); resolve(e.detail); });
    (host.shadowRoot || document.body).appendChild(dialog);
  });
}
