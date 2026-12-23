// 1-Wire: an owserver shared through the app (onewire.py): the form's starting values and
// the cards of the detail page (state, devices on the bus, clients).
import { LitElement, css, html } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { api } from "./api.js";
import { fieldError, lang, t, plain } from "./i18n.js";
import { base, tokens } from "./styles.js";
import { arrange, keepOrder } from "./list.js";
import { searchField, sortHead, sortPick, tableStyles } from "./table-tools.js";
import { confirmDialog, flashRow, fmtAgo, fmtBytes, fmtSince, fmtTime, lastErrorNote, proxyTarget, seenButton } from "./ui.js";

export const OWSERVER_PORT = 4304;
export const LINK_PORT = 10001; // a serial bridge's usual port (Lantronix XPort), for a LINK master
// a new connection: the owserver of another computer, writes from every client as owserver itself does
export const DEFAULTS = {
  kind: "onewire", template: "onewire", link: "owserver", device: "", host: "", host_port: OWSERVER_PORT, max_clients: 10, mode: "raw",
  keep_open: false, stuck_disconnect: false, silence_minutes: 0, silence_restart: "", power_switch: "",
  write_access: "all", write_clients: "", owserver_cache_s: 15, link_protocol: "link", http_port: 0,
};

// what the own owserver speaks to the serial master: LINK or DS2480B
export const linkName = (c) => c.link_protocol === "ds2480b" ? "DS2480B" : "LINK";

const num = (n) => (n ?? 0).toLocaleString(lang);

/** The side card: is the owserver there, and what goes through. */
export function oneWireCard(c) {
  const o = c.onewire || {};
  const r = o.requests || {};
  const reach = o.reachable === true ? ["owReachable", "ok"] : o.reachable === false ? ["owUnreachable", "bad"] : ["owUnknown", ""];
  const total = Object.values(r).reduce((a, b) => a + b, 0);
  // trouble counted since it was marked as seen, if it was
  const seen = o.seen || {};
  const since = (f) => Math.max(0, (o[f] ?? 0) - (seen[f] ?? 0));
  const trouble = since("errors") + since("blocked") + since("refused");
  const counters = [["owDevices", o.present ?? (o.devices || []).length], ["owMissing", (o.missing || []).length], ["owRequests", total], ["owErrors", since("errors")], ["owBlocked", since("blocked")], ["owRefused", since("refused")]];
  return html`<section class="card" aria-labelledby="t-ow">
    <div class="row"><h2 id="t-ow">owserver</h2><span class="chip ${reach[1]}"><span class="dot"></span>${t(reach[0])}</span></div>
    <div class="kv" style="display:grid;grid-template-columns:auto 1fr;gap:6px 12px">
      <span class="hint">${t("owSource")}</span><span class="mono" style="overflow-wrap:anywhere">${c.link === "usb" ? usbSource(o) : c.link === "link" ? `${linkName(c)} · ${proxyTarget(c)}` : proxyTarget(c)}</span>
      ${o.owserver ? html`<span class="hint">${t("owOwn")}</span><span>${o.owserver.running ? t("owOwnRunning", { t: fmtSince(o.owserver.started_at) }) : o.owserver.waiting ? t("owOwnWaiting") : t("owOwnStopped")}${o.owserver.restarts ? ` · ${t("owOwnRestarts", { n: num(o.owserver.restarts) })}` : ""}${o.watchdog?.resets ? ` · ${t("owOwnResets", { n: num(o.watchdog.resets) })}` : ""}</span>` : ""}
      ${o.bridge ? html`<span class="hint">${t("owBridge")}</span><span>${o.bridge.connected ? t("owBridgeUp", { t: fmtSince(o.bridge.since) }) : html`<span class="chip warn">${t("owBridgeDown")}</span> ${plain(o.bridge.error || "")}`}${o.bridge.connects ? ` · ${t("owBridgeBytes", { s: fmtBytes(o.bridge.bytes_to_bridge), r: fmtBytes(o.bridge.bytes_from_bridge) })}` : ""}</span>` : ""}
      ${o.http ? html`<span class="hint">${t("owHttp")}</span><span>${httpText(o.http)}</span>` : ""}
      ${o.info && (o.info.name || o.info.owserver) ? html`<span class="hint">${t("owAdapter")}</span><span>${adapterText(o.info)}</span>` : ""}
      <span class="hint">${t("owAnswer")}</span><span>${o.answer_ms?.avg != null ? t("owAnswerVal", { a: num(o.answer_ms.avg), l: num(o.answer_ms.last) }) : "–"}</span>
      <span class="hint">${t("owListRead")}</span><span>${o.devices_at ? `${fmtAgo(o.devices_at)}${o.probe_ms != null ? ` · ${num(o.probe_ms)} ms` : ""}` : t("never")}</span>
      <span class="hint">${t("owKinds")}</span><span>${t("owKindsVal", { r: num(r.read), w: num(r.write), d: num(r.dir), o: num(r.other) })}</span>
      ${o.statistics ? html`<span class="hint">${t("owBusErrors")}</span><span>${t("owBusErrorsVal", { c: num(o.statistics.crc_errors), t: num(o.statistics.crc_tries), p: o.statistics.crc_share.toLocaleString(lang), b: num(o.statistics.bus_errors) })}${rising(o.statistics) ? html` <span class="chip warn">${t("owRising", { t: fmtAgo(o.statistics.rising_at) })}</span>` : ""}</span>` : ""}
    </div>
    <div class="counters">${counters.map(([k, v]) => html`<div class="well"><b style=${["owErrors", "owBlocked", "owRefused", "owMissing"].includes(k) && v ? "color:var(--warn)" : ""}>${num(v)}</b>
      <span class="hint">${t(k)}</span></div>`)}</div>
    ${trouble || seen.counters_at ? html`<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:-4px">
      ${trouble ? seenButton(c.id, "counters") : ""}${seen.counters_at ? html`<span class="hint">${t("seenCountersSince", { t: fmtTime(seen.counters_at, true) })}</span>` : ""}</div>` : ""}
    ${o.listen_error ? html`<div class="note bad">${t("mbListenError", { e: plain(o.listen_error) })}</div>` : ""}
    ${o.bridge?.echo ? html`<div class="note bad">${t("owBridgeEcho")}</div>` : ""}
    ${o.bridge?.connected && o.bridge.bytes_to_bridge && !o.bridge.bytes_from_bridge ? html`<div class="note bad">${t("owBridgeSilent")}${c.link_protocol !== "ds2480b" ? ` ${t("owBridgeTryDs2480b")}` : ""}</div>` : ""}
    ${c.link === "usb" && o.owserver && !(o.adapters || []).length ? html`<div class="note bad">${t("owAdapterGone")}</div>` : ""}
    ${o.http?.listen_error ? html`<div class="note bad">${t("mbListenError", { e: plain(o.http.listen_error) })}</div>` : ""}
    ${o.http?.owhttpd?.start_error ? html`<div class="note bad">${t("owHttpStartError", { e: o.http.owhttpd.start_error })}</div>` : ""}
    ${o.owserver?.start_error ? html`<div class="note bad">${t("owOwnStartError", { e: o.owserver.start_error })}</div>` : ""}
    ${o.owserver?.log?.length ? html`<details><summary class="hint" style="cursor:pointer">${t("owOwnLog")}</summary>
      <div class="code" style="white-space:pre-wrap;margin-top:6px">${o.owserver.log.join("\n")}</div></details>` : ""}
    ${lastErrorNote(c, o)}
  </section>`;
}

/** "port 2121 · running since 5 min · read only" for the HTTP port (owhttpd). */
const httpText = (h) => [
  t("owHttpPortVal", { p: h.port }),
  h.listening && h.owhttpd?.running ? t("owOwnRunning", { t: fmtSince(h.owhttpd.started_at) }) : t("owOwnStopped"),
  h.owhttpd?.restarts ? t("owOwnRestarts", { n: num(h.owhttpd.restarts) }) : "",
  h.owhttpd?.readonly ? t("owHttpRo") : "",
].filter(Boolean).join(" · ");

/** "DS9490 · version 3 · owserver 3.2p4" from what the owserver says about itself. */
const adapterText = (info) => [info.name, info.version ? t("owAdapterVersion", { v: info.version }) : "", info.owserver ? `owserver ${info.owserver}` : ""].filter(Boolean).join(" · ");

const usbSource = (o) => {
  const a = (o.adapters || [])[0];
  return a ? `${a.product || "DS2490"} · USB ${a.place}` : "USB · –";
};

const RISING = 3600; // s: counters that went up within this time get a chip
const rising = (st) => st.rising_at && Date.now() / 1000 - st.rising_at < RISING;
const TEMPERATURE = /^(temperature(9|10|11|12)?|fasttemp)$/;

/** "28.A1B2C3D4E5F6 Living room" per line (the setting onewire_names) → {ID: name}. */
export function names(text) {
  const out = {};
  for (const line of (text || "").split("\n")) {
    const [id, ...rest] = line.trim().split(/\s+/);
    if (id && rest.length) out[id.toUpperCase()] = rest.join(" ");
  }
  return out;
}

/** A value as it reads best: a temperature in °C, anything else as the owserver says it. */
function formatted(prop, v) {
  const number = Number(v.value);
  return TEMPERATURE.test(prop) && !Number.isNaN(number) ? `${number.toLocaleString(lang, { maximumFractionDigits: 2 })} °C` : v.value;
}

/** The value to show in the row: a temperature first, else the property read last. */
function main(d) {
  const entries = Object.entries(d.values || {});
  return entries.find(([p]) => TEMPERATURE.test(p)) || entries.sort((a, b) => b[1].at - a[1].at)[0];
}

/** The devices on the bus: also the known ones that are missing now, with names of your own. */
export class OneWireDevices extends LitElement {
  static properties = { connection: { attribute: false }, settings: { attribute: false }, find: { attribute: false }, edit: { state: true }, error: { state: true }, open: { state: true }, query: { state: true }, sort: { state: true },
    scanning: { state: true }, scanned: { state: true } };

  static styles = [tokens, base, tableStyles, css`
    :host { display: block; }
    td, th { font-size: calc(13px * var(--fs, 1)); vertical-align: top; }
    .id { font-family: "Roboto Mono", ui-monospace, Menlo, monospace; white-space: nowrap; }
    .chips { display: flex; flex-wrap: wrap; gap: 4px; }
    .more { min-height: 24px; padding: 0 6px; margin-left: 4px; font-size: max(10.5px, calc(12px * var(--fs, 1))); }
    tr.values td { padding-top: 0; border-top: 0; }
    .all { display: grid; grid-template-columns: auto auto 1fr; gap: 2px 12px; font-size: max(10.5px, calc(12px * var(--fs, 1))); }
  `];

  constructor() {
    super();
    this.query = "";
    this.sort = { key: "name", dir: 1 };
  }

  _columns(named) {
    return [
      { key: "name", label: t("owName"), dir: 1, value: (d) => named[d.id] },
      { key: "id", label: t("owId"), dir: 1, value: (d) => d.id },
      { key: "chip", label: t("owChip"), dir: 1, value: (d) => d.chip || d.type || d.family },
      { key: "value", label: t("owValue"), dir: -1, value: (d) => (d.present && main(d) ? Number(main(d)[1].value) : null) },
      // what needs a look first: missing, then with a hint
      { key: "state", label: t("owState"), dir: -1, value: (d) => (d.missing_since ? 2 : this._chips(d).length ? 1 : 0) },
    ];
  }

  /** The device the search asked for; one that is gone meanwhile just leaves the list shown. */
  async updated(changed) {
    if (!changed.has("find") || !this.find) return;
    this.query = "";
    await this.updateComplete;
    flashRow(this.renderRoot, this.find);
    this.dispatchEvent(new CustomEvent("dp-found", { bubbles: true, composed: true }));
  }

  _refresh() { this.dispatchEvent(new CustomEvent("dp-refresh", { bubbles: true, composed: true })); }

  async _save() {
    try {
      await api("api/onewire/names", { method: "PUT", body: { names: this.edit } });
      this.edit = undefined;
      this.error = "";
      this._refresh();
    } catch (err) { this.error = fieldError((err.data.errors || {}).onewire_names || err.message); }
  }

  /** A fresh search of the bus (uncached): what is wired right now. */
  async _scan() {
    this.scanning = true;
    this.error = "";
    try {
      const r = await api(`api/tools/${this.connection.id}/onewire/scan`, { method: "POST" });
      this.scanned = t("owScanned", { n: r.devices.length, ms: num(Math.round(r.ms)) });
      this._refresh();
    } catch (err) { this.scanned = ""; this.error = `${t("owScanFailed")}: ${err.message}`; }
    this.scanning = false;
  }

  async _forget(d, label) {
    if (!(await confirmDialog(this, t("owForgetAsk", { d: label }), t("owForget"), { danger: true }))) return;
    try {
      await api(`api/tools/${this.connection.id}/onewire/forget`, { method: "POST", body: { device: d.id } });
      this._refresh();
    } catch (err) { this.error = err.message; }
  }

  /** The main value, and a button for all the others the programs read. */
  _value(d) {
    const found = main(d);
    if (!found) return html`<span class="hint">${t("owNoValue")}</span>`;
    const [prop, v] = found, more = Object.keys(d.values).length - 1, open = this.open?.has(d.id);
    const toggle = () => { const next = new Set(this.open || []); if (open) next.delete(d.id); else next.add(d.id); this.open = next; };
    return html`${TEMPERATURE.test(prop) ? formatted(prop, v) : `${prop} = ${formatted(prop, v)}`} <span class="hint">· ${fmtAgo(v.at)}</span>${more ? html`<button class="btn btn-g more" aria-expanded=${open ? "true" : "false"}
      @click=${toggle}>${open ? t("owLess") : t("owMore", { n: more })}</button>` : ""}`;
  }

  _chips(d) {
    const out = [];
    if (d.transient) out.push(html`<span class="chip ${d.present ? "ok" : ""}" title=${t("owIButtonHint")}>${d.present ? t("owIButtonOn") : t("owIButtonOff", { t: fmtAgo(d.last) })}</span>`);
    else if (d.missing_since) out.push(html`<span class="chip bad">${t("owMissingSince", { t: fmtSince(d.missing_since) })}</span>`);
    if (d.new && !d.missing_since) out.push(html`<span class="chip info">${t("owNew")}</span>`);
    if (d.bad) out.push(html`<span class="chip warn" title=${t(d.power === "parasite" ? "owBadParasite" : "owBadHint")}>${t("owBad", { n: num(d.bad), t: fmtAgo(d.bad_at) })}</span>`);
    if (d.power === "parasite") out.push(html`<span class="chip ${d.bad ? "warn" : ""}" title=${t("owParasiteHint")}>${t("owParasite")}</span>`);
    if (d.spikes) out.push(html`<span class="chip warn" title=${t("owSpikeHint")}>${t("owSpike", { n: num(d.spikes), v: Number(d.spike_value).toLocaleString(lang), t: fmtAgo(d.spike_at) })}</span>`);
    if (d.frozen) out.push(html`<span class="chip warn" title=${t("owFrozenHint")}>${t("owFrozen")}</span>`);
    if (d.errors) out.push(html`<span class="chip warn" title=${plain(d.last_error || "")}>${t("owDeviceErrors", { n: num(d.errors) })}</span>`);
    return out;
  }

  render() {
    const o = this.connection.onewire || {};
    const devices = o.devices || [];
    const named = names(this.settings?.onewire_names);
    const columns = this._columns(named);
    let rows = arrange(devices, { query: this.query, dir: this.sort.dir, value: columns.find((c) => c.key === this.sort.key).value,
      text: (d) => `${named[d.id] || ""} ${d.id} ${d.chip || d.type || d.family}`, tie: (a, b) => a.id.localeCompare(b.id) });
    if (this.edit) rows = keepOrder(rows, this._order || [], (d) => d.id);
    const setSort = (sort) => { this.sort = sort; this._order = arrange(rows, { dir: sort.dir, value: columns.find((c) => c.key === sort.key).value }).map((d) => d.id); };
    return html`<section class="card" aria-labelledby="t-owdev">
      <div class="row"><h2 id="t-owdev">${t("owDevicesTitle")}</h2><span class="hint" style="font-size: calc(13px * var(--fs, 1))">${t("owDevicesSub")}</span></div>
      ${devices.length ? html`<div style="display:flex;flex-wrap:wrap;gap:8px">
        ${this.edit ? html`<button class="btn btn-s" @click=${() => this._save()}>${t("eoSendersSave")}</button>
          <button class="btn btn-g" @click=${() => { this.edit = undefined; this.error = ""; }}>${t("cancel")}</button>`
        : html`<button class="btn btn-g" @click=${() => { this._order = rows.map((d) => d.id); this.edit = {}; }}>${t("owNamesEdit")}</button>
          <button class="btn btn-g" ?disabled=${this.scanning} title=${t("owScanHint")} @click=${() => this._scan()}>${this.scanning ? t("owScanning") : t("owScan")}</button>`}</div>
        ${this.scanned ? html`<div class="note ok" role="status">${this.scanned}</div>` : ""}
        ${this.error ? html`<div class="note bad" role="alert">${this.error}</div>` : ""}
        <div class="listbox">
        <div class="filters">${searchField(this.query, t("owSearch"), (q) => { this.query = q; })}
          ${sortPick(columns, this.sort, setSort)}
          <span class="hint count" role="status">${t("shownOf", { n: rows.length, m: devices.length })}</span></div>
        ${rows.length ? "" : html`<p class="hint">${t("listNoMatch")}</p>`}
        <div class="scroll" ?hidden=${!rows.length}><table class="sorted cards wide"><thead><tr>${sortHead(columns, this.sort, setSort)}<th></th></tr></thead>
        <tbody>${repeat(rows, (d) => d.id, (d) => {
          const label = named[d.id] ? `${named[d.id]} (${d.id})` : d.id;
          return html`<tr data-find=${d.id}>
            <td>${this.edit ? html`<input class="inp" style="min-width:140px" maxlength="64" aria-label="${t("owName")} ${d.id}" .value=${this.edit[d.id] ?? named[d.id] ?? ""}
              @input=${(e) => { this.edit = { ...this.edit, [d.id]: e.target.value }; }}>` : named[d.id] || html`<span class="hint nocard">–</span><span class="id cardlbl">${d.id}</span>`}</td>
            <td data-l=${t("owId")} class=${this.edit || named[d.id] ? "" : "nocard"}><span class="id">${d.id}</span></td>
            <td data-l=${t("owChip")}>${d.chip || html`${d.type || d.family} <span class="hint" title=${t("owChipUsualHint")}>${t("owChipUsual")}</span>`}${d.family === "81" ? html`<br><span class="hint">${t("owAdapterChip")}</span>` : ""}</td>
            <td data-l=${t("owValue")}>${!d.present ? html`<span class="hint">${t("owLastSeen", { t: fmtAgo(d.last) })}</span>` : this._value(d)}</td>
            <td data-l=${t("owState")}>${this._chips(d).length ? html`<div class="chips">${this._chips(d)}</div>` : ""}</td>
            <td>${d.missing_since || (d.transient && !d.present) ? html`<button class="btn btn-g" style="min-height:28px" @click=${() => this._forget(d, label)}>${t("owForget")}</button>` : ""}</td></tr>
            ${this.open?.has(d.id) ? html`<tr class="values"><td></td><td colspan="5"><div class="all">${Object.entries(d.values || {}).sort(([a], [b]) => a.localeCompare(b))
              .map(([prop, v]) => html`<span class="mono">${prop}</span><span>${formatted(prop, v)}</span><span class="hint">${fmtAgo(v.at)}</span>`)}</div></td></tr>` : ""}`;
        })}</tbody></table></div></div>
        <p class="hint" style="margin:0">${t("owValuesHint")}</p>`
        : html`<p class="hint" style="font-size: calc(14px * var(--fs, 1))">${o.reachable === false ? t("owNoList") : o.devices_at ? t("owNoDevices") : t("owNotRead")}</p>`}
    </section>`;
  }
}

const DEVICE = /([0-9A-F]{2}\.[0-9A-F]{12})\/?(.*)$/i;

/** The last writes (switching an output, a setting), allowed or refused, the newest first. */
export function writesCard(c, settings, label) {
  const writes = (c.onewire || {}).writes || [];
  if (!writes.length) return "";
  const named = names(settings?.onewire_names);
  const result = (r) => r === "ok" ? html`<span class="chip ok">${t("owWriteOk")}</span>`
    : r === "EACCES" ? html`<span class="chip bad" title=${t("owWriteRefusedHint")}>${t("owWriteRefused")}</span>`
    : r === "…" ? html`<span class="chip">${t("owWritePending")}</span>` : html`<span class="chip warn">${r}</span>`;
  return html`<section class="card" aria-labelledby="t-owwr">
    <div class="row"><h2 id="t-owwr">${t("owWrites")}</h2><span class="hint" style="font-size: calc(13px * var(--fs, 1))">${t("owWritesSub")}</span></div>
    <div class="scroll"><table class="cards"><thead><tr><th>${t("owWriteAt")}</th><th>${t("clientTh")}</th><th>${t("owWriteWhat")}</th><th>${t("owValue")}</th><th>${t("owState")}</th></tr></thead>
      <tbody>${writes.map((w) => {
        const [, id, prop] = DEVICE.exec(w.path) || [];
        const what = id ? html`${named[id.toUpperCase()] || html`<span class="mono">${id.toUpperCase()}</span>`} <span class="mono hint">${prop}</span>` : html`<span class="mono">${w.path}</span>`;
        return html`<tr><td style="white-space:nowrap">${fmtTime(w.at, false, true)}</td>
          <td data-l=${t("clientTh")} class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${w.client}${label(w.client)}</td>
          <td data-l=${t("owWriteWhat")}>${what}</td><td data-l=${t("owValue")} class="mono">${w.value}</td><td data-l=${t("owState")}>${result(w.result)}</td></tr>`;
      })}</tbody></table></div>
  </section>`;
}

/** The clients: one row per computer (owserver clients connect again for each request). */
export function clientsTable(c, label) {
  return html`<div class="scroll"><table class="cards"><thead><tr>
    <th>${t("clientTh")}</th><th>${t("sinceTh")}</th><th style="text-align:right">${t("mbRequests")}</th><th style="text-align:right">${t("owErrors")}</th>
    <th style="text-align:right">${t("owBlocked")}</th><th>${t("owLast")}</th></tr></thead>
    <tbody>${c.clients.map((cl) => html`<tr><td class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)))">${cl.address}${label(cl.address)}</td>
      <td data-l=${t("sinceTh")}>${cl.since ? fmtTime(cl.since) : "–"}</td><td data-l=${t("mbRequests")} style="text-align:right">${num(cl.requests)}</td>
      <td data-l=${t("owErrors")} style="text-align:right;${cl.errors ? "color:var(--warn)" : ""}">${num(cl.errors)}</td><td data-l=${t("owBlocked")} style="text-align:right">${num(cl.blocked)}</td>
      <td data-l=${t("owLast")}><span class="mono" style="font-size: max(10.5px, calc(12px * var(--fs, 1)));overflow-wrap:anywhere">${cl.last_path || "–"}</span>${cl.last_request ? html` <span class="hint">· ${fmtAgo(cl.last_request)}</span>` : ""}</td></tr>`)}</tbody></table></div>
    <p class="hint" style="margin:0">${t("owClientsHint")}</p>`;
}
