// The texts live in device_proxy/app/device_proxy/locales/<language>.json, one file per language;
// the build (build.mjs) puts them here as __LOCALES__, with English for whatever a language leaves
// out. Events and import notes come from the app as a code plus values; they are worded here, so
// the history reads in the viewer's language.
const LOCALES = __LOCALES__;
const CODES = Object.keys(LOCALES);

/** [code, name] of every language, for the language pickers. */
export const LANGUAGES = CODES.map((code) => [code, LOCALES[code].name]);

const stored = (() => {
  try { return localStorage.getItem("device_proxy.lang"); } catch { return null; }
})();
const browser = (globalThis.navigator?.language || "en").slice(0, 2).toLowerCase();
export let lang = CODES.includes(stored) ? stored : CODES.includes(browser) ? browser : "en";
const texts = () => LOCALES[lang];

export function setLang(value) {
  lang = value;
  try { localStorage.setItem("device_proxy.lang", value); } catch { /* private window */ }
}

// The app words field errors and API answers in English; "errors" of a language holds a pattern
// for each. Compiled once, on first use.
const compiled = new Map();
const errorPatterns = () => {
  if (!compiled.has(lang)) compiled.set(lang, Object.entries(texts().errors).map(([pattern, text]) => [new RegExp(pattern), text]));
  return compiled.get(lang);
};

export function fieldError(message) {
  for (const [pattern, text] of errorPatterns()) if (pattern.test(message)) return message.replace(pattern, text);
  return message;
}

/** A number with a fraction as the language writes it; whole ones (ports, addresses) as they are. */
export const fmtNum = (value) => (typeof value === "number" && !Number.isInteger(value) ? value.toLocaleString(lang, { useGrouping: false }) : value);

const fill = (text, params = {}) =>
  text.replace(/\{(\w+)\}/g, (m, key) => {
    const value = params[key];
    if (value === undefined) return m;
    if (value === null) return "–";
    return Array.isArray(value) ? value.join(", ") : typeof value === "object" ? JSON.stringify(value) : String(fmtNum(value));
  });

export const retriesText = (n) => t(n === 0 ? "retries_0" : n === 1 ? "retries_1" : "retries_n", { n });
export const t = (key, params) => fill(texts().text[key] ?? key, params);
export const has = (key) => key in texts().text;
/** A text with a count in it: the key's "_1" text when the count is 1 ("1 Eintrag", not "1 Einträge"). */
export const tn = (key, count, params) => t(count === 1 && `${key}_1` in texts().text ? `${key}_1` : key, params);

const settingValue = (key, value) => {
  if (typeof value === "boolean") return t(value ? "histOn" : "histOff");
  if (key === "listen") return t(`net_${value}`);
  if (key === "lan_networks") return value.trim().replace(/\bown\b/, t("lanOwn")) || "–";
  if (key === "source") return value === "custom" ? t("own") : t("forms");
  return value === "" ? "–" : String(value);
};

/** "3 minutes ago" for the start of a curve that covers this many seconds. */
export const spanAgo = (seconds) => (seconds < 60 ? t("sparkSec", { n: Math.max(1, Math.round(seconds)) })
  : tn("sparkOld", Math.round(seconds / 60), { n: Math.round(seconds / 60) }));

/** What a field of a connection is called. */
export const fieldName = (key) => texts().fields?.[key] ?? key;

/** One change of a configuration version in the viewer's language. */
function changeText(c) {
  const words = texts().changes;
  if (c.connection || !c.fields) return c.fields ? `${c.connection}: ${c.fields.map(fieldName).join(", ")}` : `${c.connection || words.settings} ${words[c.change] || c.change}`;
  const names = texts().settings;
  const shown = c.fields.slice(0, 3).map((k) => {
    const name = names[k] || k;
    return c.values && k in c.values ? `${name}: ${settingValue(k, c.values[k])}` : `${name} ${words.changed}`;
  });
  return shown.join(", ") + (c.fields.length > 3 ? ` +${c.fields.length - 3}` : "");
}

/** The changes of a configuration version in the viewer's language. */
export function changesText(changes) {
  return (changes || []).map(changeText).join("; ");
}

/** What a version changed, from the configurations before and after it (of api/versions): per
 *  connection and for the settings, the old and the new value of every field that differs. */
export function configDiff(before, after) {
  const show = (v) => (typeof v === "object" && v !== null ? JSON.stringify(v) : v === "" ? "–" : String(v));
  const fields = (a, b, name) => Object.keys({ ...a, ...b }).filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k]))
    .flatMap((k) => [...(k in a ? [`- ${name(k)}: ${show(a[k])}`] : []), ...(k in b ? [`+ ${name(k)}: ${show(b[k])}`] : [])]);
  const old = new Map((before.connections || []).map((c) => [c.id, c]));
  const out = [];
  for (const c of after.connections || []) {
    const was = old.get(c.id);
    old.delete(c.id);
    if (!was) { out.push(`+ ${c.name}`); continue; }
    const lines = fields(was, c, fieldName);
    if (lines.length) out.push(c.name, ...lines);
  }
  for (const c of old.values()) out.push(`- ${c.name}`);
  const { kind_order: _a, ...a } = before.settings || {}, { kind_order: _b, ...b } = after.settings || {};
  const lines = fields(a, b, (k) => texts().settings[k] || k);
  if (lines.length) out.push(texts().changes.settings, ...lines);
  return out.join("\n") || "(–)";
}

// [what the app or OpenSSL says, the key in "system", the key there of a reason it names]
const PLAIN = [
  [/\[SSL: CERTIFICATE_VERIFY_FAILED\][^\n]*?(?:self[- ]signed certificate)[^\n]*?\(_ssl\.c:\d+\)/g, "cert_untrusted", "cert_self_signed"],
  [/\[SSL: CERTIFICATE_VERIFY_FAILED\][^\n]*?unable to get (?:local )?issuer certificate[^\n]*?\(_ssl\.c:\d+\)/g, "cert_untrusted", "cert_unknown_ca"],
  [/\[SSL: CERTIFICATE_VERIFY_FAILED\][^\n]*?certificate has expired[^\n]*?\(_ssl\.c:\d+\)/g, "cert_untrusted", "cert_expired"],
  [/\[SSL: CERTIFICATE_VERIFY_FAILED\][^\n]*?(?:Hostname|IP address) mismatch[^\n]*?\(_ssl\.c:\d+\)/g, "cert_untrusted", "cert_mismatch"],
  [/\[SSL: (?:WRONG_VERSION_NUMBER|UNKNOWN_PROTOCOL|PACKET_LENGTH_TOO_LONG|RECORD_LAYER_FAILURE)\][^\n]*?\(_ssl\.c:\d+\)/g, "no_tls"],
  [/the device ended the TLS handshake/g, "tls_ended"],
  [/the certificate of the device has changed/g, "cert_changed"],
  [/the remembered certificate was lost and has to be accepted again/g, "cert_lost"],
  [/openssl did not read the certificate in time/g, "cert_slow"],
  [/\[Errno (?:104|54|32)\] (?:Connection reset by peer|Broken pipe)/g, "reset"],
  [/\bconnection to the device closed\b|\bdevice closed\b/g, "closed"],
  [/\bconnection lost\b/gi, "lost"],
];

/** Technical error texts of the system in plain words. */
export function plain(text) {
  const words = texts().system;
  return PLAIN.reduce((out, [pattern, key, reason]) => out.replace(pattern, () => fill(words[key], reason ? { reason: words[reason] } : {})), String(text))
    .replace(/\bno answer within ([\d.]+) s: /g, (_, seconds) => fill(words.no_answer_within, { seconds, request: "" }))
    .replace(/^no answer$/, () => words.no_answer)
    .replace(/\[Errno (?:61|111)\] Connect call failed \('([^']+)', (\d+)\)/g, (_, host, port) => fill(words.refused, { host, port }))
    .replace(/\[Errno (?:113|65)\][^)]*/g, () => words.no_route)
    .replace(/host name (\S+) not found \([^)]*\)/g, (_, host) => fill(words.host_not_found, { host }))
    .replace(/(\S+) not reached within ([\d.]+) s/g, (_, target, seconds) => fill(words.not_reached, { target, seconds }))
    .replace(/\btimed out\b/g, () => words.timed_out);
}

export function eventText(event) {
  return plain(rawEventText(event));
}

// the names given to client addresses (Settings → Clients): "192.168.1.20 evcc" per line
// and those on one connection only: "a1b2c3d4 127.0.0.1 evcc" per line, before the others
let clientNames = new Map();
let connectionNames = new Map();
let ownClient = "";

const nameLines = (text = "") => text.split("\n").map((l) => l.split("#")[0].trim()).filter(Boolean)
  .map((l) => { const i = l.indexOf(" "); return i < 0 ? ["", ""] : [l.slice(0, i), l.slice(i + 1).trim()]; }).filter(([h, n]) => h && n);

export function setClientNames(text = "", own = "", perConnection = "") {
  ownClient = own || "";
  clientNames = new Map(nameLines(text));
  connectionNames = new Map();
  for (const [connection, rest] of nameLines(perConnection)) {
    const [[host, name] = []] = nameLines(rest);
    if (host) connectionNames.set(`${connection} ${host}`, name);
  }
}

/** The host of a client "192.168.1.20:50114" or "[fe80::1]:50114". */
export function clientHost(address = "") {
  return address.startsWith("[") ? address.slice(1).split("]")[0] : (address.match(/:/g) || []).length === 1 ? address.split(":")[0] : address;
}

/** The name Home Assistant and the apps have without being named, else "". */
export function autoClientName(address = "") {
  const host = clientHost(address);
  if (host === ownClient || host === "::1" || host.startsWith("127.")) return "Home Assistant";
  return /^172\.30\.3[23]\./.test(host) || host.startsWith("fd0c:ac1e:2100:") ? "App" : "";
}

/** The name given to a client on this connection only, "" when it has none there. */
export const connectionClientName = (address = "", connection = "") =>
  (connection && connectionNames.get(`${connection} ${clientHost(address)}`)) || "";

/** The name given to a client (on this connection, else for all), "" when it has none of its own. */
export const ownClientName = (address = "", connection = "") =>
  connectionClientName(address, connection) || clientNames.get(clientHost(address)) || "";

/** The name of a client "192.168.1.20:50114" or "[fe80::1]:50114" (on a connection, its id), "" when it has none. */
export function clientName(address = "", connection = "") {
  return ownClientName(address, connection) || autoClientName(address);
}

function rawEventText(event) {
  const p = event.params || {};
  return [p.address, p.host, p.only, p.peer].reduce((text, who) => named(text, who, event.connection), templatedText(event));
}

function templatedText(event) {
  const template = texts().events[event.kind];
  if (!template) return event.message;
  const params = { ...event.params };
  if (params.state) params.state = texts().states[params.state] || params.state;
  if (event.kind === "config_changed" && params.changes) params.summary = changesText(params.changes);
  if (params.error === "no answer") params.error = texts().system.no_answer;
  if ((event.kind === "button_failed" || event.kind === "switch_failed") && params.error) params.error = fieldError(params.error);
  if (/^enocean_fa(il|ll)/.test(event.kind) && params.reason) params.reason = t(`fbReason_${params.reason}`);
  if (event.kind === "enocean_fallback_promoted") {
    params.action = t(`fbAction_${params.action}`);
    params.names = params.names ? t("fbActionNames") : "";
  }
  if (event.kind === "clients_disconnected" || event.kind === "connection_restarted") params.by = t(`by_${params.by}`);
  if (event.kind === "connection_restarted" && params.usb) params.by = `${params.by}, ${t("byUsb")}`;
  if (event.kind === "auto_restart_failed") params.error = fieldError(params.error);
  if (event.kind === "exclusive_off") params.reason = t(`exReason_${params.reason}`);
  if (Array.isArray(params.errors)) params.errors = params.errors.map((n) => (n?.code ? noteText(n) : String(n))).join("; ");
  if (params.error?.code) params.error = noteText(params.error);
  return fill(template, params);
}

function named(text, address, connection) {
  if (typeof address !== "string") return text; // a tool's write has a register number here
  const name = clientName(address, connection || "");
  return name && address ? text.replace(address, `${address} (${name})`) : text;
}

export function noteText(note) {
  const template = texts().notes[note.code];
  if (!template) return note.code;
  const params = { ...note };
  if (params.errors && typeof params.errors === "object") {
    params.errors = Object.entries(params.errors).map(([k, v]) => (k ? `${k}: ${v}` : v)).join("; ");
  }
  return fill(template, params);
}
