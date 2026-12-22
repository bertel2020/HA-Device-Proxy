import { css, html, svg } from "lit";
import { api, url, useMovedDevice } from "../api.js";
import { linkName } from "../onewire.js";
import { Page } from "../app.js";
import { clientName, lang, plain, t, tn } from "../i18n.js";
import { changeNote, confirmDialog, connectionState, movedNote, mqttNote, fmtAgo, fmtRate, fmtSince, fmtSerial, icon, navigate, proxyTarget, rateHistory, sparkline, toggle } from "../ui.js";

const KINDS = ["serial", "modbus", "enocean", "onewire", "tcp"];
const FILTER_KEY = "device_proxy.filter";
const CLIENTS_SHOWN = 3; // more go to the detail page
const GRIP = html`<svg width="10" height="16" viewBox="0 0 10 16" fill="currentColor" aria-hidden="true">${[3, 8, 13].map((y) => svg`<circle cx="2.5" cy=${y} r="1.4"></circle><circle cx="7.5" cy=${y} r="1.4"></circle>`)}</svg>`;

/** Who may connect, in one short phrase: the network setting with its networks. */
function reach(s) {
  const { listen, lan_networks: list = "" } = s.settings;
  if (listen !== "lan") return t(`listen_${listen}`);
  const n = list.split(/[\s,;]+/).filter(Boolean).length;
  return n === 0 ? t("listen_lan_none") : n === 1 ? t("netLanOneShort") : t("netLanNShort", { n });
}

export class ConnectionsPage extends Page {
  _openImport() { this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true })); }

  static properties = { state: { attribute: false }, busy: { state: true }, filter: { state: true }, moving: { state: true } };

  static styles = [...Page.styles, css`
    /* the figures of all connections as tiles: the label above, the value, a small line below (as in fritzbox-network) */
    .band { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 16px 24px; padding: 16px 20px; margin-bottom: 16px; }
    .tile { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
    .tile b { font-size: calc(var(--num-l) * var(--fs, 1)); font-weight: 300; letter-spacing: -.02em; line-height: 1.25; font-variant-numeric: tabular-nums;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tile b.txt { font-size: calc(var(--num-text) * var(--fs, 1)); font-weight: 400; letter-spacing: 0; line-height: 1.35; padding: 3px 0; white-space: normal; }
    .tile small { font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .tile.warn b { color: var(--warn); } .tile.ok b { color: var(--ok); }
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 480px), 1fr)); gap: 16px; }
    .group { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; margin: 8px 0 -4px; font-size: calc(14px * var(--fs, 1)); font-weight: 500; color: var(--muted); }
    .group:first-child { margin-top: 0; }
    .conn.pair-start { grid-column-start: 1; }
    .conn { position: relative; overflow: hidden; transition: box-shadow .15s, border-color .15s; }
    .conn::before { content: ""; position: absolute; inset: 0 auto 0 0; width: 4px; background: var(--ok); }
    .conn.st-warn::before { background: var(--warn); } .conn.st-bad::before { background: var(--bad); } .conn.st-info::before { background: var(--accent); }
    .conn.st-off::before, .conn.off::before { background: var(--input-line); }
    .conn[data-go] { cursor: pointer; }
    .conn:hover { border-color: var(--input-line); box-shadow: 0 2px 4px var(--shadow-c), 0 12px 28px -12px var(--shadow-c); }
    .kind { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 10px; background: var(--accent-soft); color: var(--accent-hover); flex: none; }
    .conn.off { background: var(--surface-2); }
    .why { font-size: calc(13px * var(--fs, 1)); color: var(--muted); }
    .top { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
    .title { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
    .title h2 { font-size: calc(18px * var(--fs, 1)); }
    .dev { font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); overflow-wrap: anywhere; margin-top: 6px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .clients { border-top: 1px solid var(--line-2); padding-top: 12px; display: flex; flex-direction: column; gap: 8px; }
    /* clients, data and last data as tiles; the curve under the rate */
    .figs { border-top: 1px solid var(--line-2); padding-top: 12px; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
    .figs .tile b { font-size: calc(var(--num-m) * var(--fs, 1)); }
    .figs .tile b small { font-size: calc(13px * var(--fs, 1)); color: var(--muted); font-weight: 400; letter-spacing: 0; }
    .figs .tile b.when { font-size: calc(16px * var(--fs, 1)); font-weight: 400; letter-spacing: 0; line-height: 1.7; }
    .figs .tile b.none { color: var(--muted); }
    .figs .tile svg { margin-top: 4px; max-width: 100%; }
    .client { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; }
    .tech { font-size: calc(13px * var(--fs, 1)); color: var(--muted); }
    .iconbtn { all: unset; box-sizing: border-box; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 10px; cursor: pointer; color: var(--muted); }
    .iconbtn:hover { background: var(--line); color: var(--text); }
    .iconbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; }
    .empty { text-align: center; padding: 48px 20px; align-items: center; }
    .filters { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
    .filters button { min-height: 32px; padding: 0 12px; border-radius: 16px; border: 1px solid var(--input-line); background: var(--surface);
      color: var(--text); font: inherit; font-size: calc(13px * var(--fs, 1)); cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
    .filters button[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-hover); }
    /* a kind's chip: the pill around the filter button and the grip that moves it */
    .kchip { display: inline-flex; align-items: center; border-radius: 16px; border: 1px solid var(--input-line); background: var(--surface); transition: opacity .15s; }
    .kchip:has(> button[aria-pressed="true"]) { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-hover); }
    .filters .kchip > button { border: 0; background: none; color: inherit; padding-right: 2px; }
    .grip { display: grid; place-items: center; width: 24px; height: 28px; margin-right: 3px; border-radius: 14px; color: var(--muted); opacity: .55;
      cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; }
    .grip:hover, .grip:focus-visible, .kchip.moving .grip { opacity: 1; color: var(--text); background: var(--line); }
    .grip:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
    .kchip.moving { opacity: .6; } .kchip.moving .grip { cursor: grabbing; }
    @media (max-width: 600px), (pointer: coarse) {
      .filters button { min-height: 42px; border-radius: 22px; }
      .kchip { border-radius: 22px; }
      .grip { width: 32px; height: 40px; border-radius: 20px; }
      .iconbtn { width: 44px; height: 44px; }
    }
    /* phones: the filters in one row that scrolls, as the sections of the settings */
    @media (max-width: 600px) {
      .filters { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; margin: 0 -16px 12px; padding: 4px 16px; }
      .filters > * { flex: none; }
      .imp { width: 44px; padding: 0; } /* the sign alone, so both buttons stay in one row */
      .imp span { display: none; }
    }
  `];

  constructor() {
    super();
    try { this.filter = localStorage.getItem(FILTER_KEY) || "all"; } catch { this.filter = "all"; }
  }

  /** The kinds in the order set for the panel; the ones it leaves out follow as usual. */
  _kinds() {
    if (this._order && this._order.join(" ") === (this.state.settings.kind_order || "").trim().split(/\s+/).join(" ")) this._order = null;
    const set = this._order || (this.state.settings.kind_order || "").split(/\s+/).filter((k) => KINDS.includes(k));
    return [...new Set([...set, ...KINDS])];
  }

  /** Moves a kind to where another one is, shown at once, saved in the proxy. */
  _move(kind, to) {
    const order = this._kinds();
    const from = order.indexOf(kind), at = order.indexOf(to);
    if (from < 0 || at < 0 || from === at) return false;
    order.splice(from, 1);
    order.splice(at, 0, kind);
    this._order = order;
    this.requestUpdate();
    return true;
  }

  async _saveOrder() {
    if (!this._order) return;
    try {
      await api("api/settings", { method: "PUT", body: { settings: { kind_order: this._order.join(" ") } } });
      this.toast(t("kindMoved"));
      this.refresh();
    } catch (err) {
      this._order = null;
      this.requestUpdate();
      this.toast(`${t("error")}: ${err.message}`);
    }
  }

  /** Dragging a chip by its grip: over another chip it takes that one's place. */
  _grab(e, kind) {
    if (e.button !== 0) return;
    e.preventDefault();
    const grip = e.currentTarget;
    grip.setPointerCapture(e.pointerId);
    this.moving = kind;
    let moved = false;
    const move = (ev) => {
      const over = [...this.renderRoot.querySelectorAll(".kchip")].find((el) => {
        const r = el.getBoundingClientRect();
        return el.dataset.kind !== kind && ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top - 4 && ev.clientY <= r.bottom + 4;
      });
      if (over && this._move(kind, over.dataset.kind)) moved = true;
    };
    const done = () => {
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", done);
      grip.removeEventListener("pointercancel", done);
      this.moving = "";
      if (moved) this._saveOrder();
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", done);
    grip.addEventListener("pointercancel", done);
  }

  async _key(e, kind, shown) {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const to = shown[shown.indexOf(kind) + step];
    if (!to || !this._move(kind, to)) return;
    await this.updateComplete;
    this.renderRoot.querySelector(`.kchip[data-kind="${kind}"] .grip`)?.focus();
    clearTimeout(this._keyTimer); // one save for a few presses in a row
    this._keyTimer = setTimeout(() => this._saveOrder(), 600);
  }

  _filter(kind) {
    this.filter = kind;
    try { localStorage.setItem(FILTER_KEY, kind); } catch { /* private window */ }
  }

  async _enable(c, enabled) {
    if (!enabled && c.clients.length && !(await confirmDialog(this, tn("offConfirm", c.clients.length, { n: c.name, c: c.clients.length }), t("switchOff")))) return;
    this.busy = c.id;
    try {
      await api(`api/connections/${c.id}/enabled`, { method: "POST", body: { enabled } });
      this.refresh();
    } catch (err) {
      this.toast(`${t("error")}: ${err.message}`);
    } finally {
      this.busy = "";
    }
  }

  async _useMoved(c, d) {
    if (!(await confirmDialog(this, t("movedAsk", { n: c.name, d: d.stable }), t("movedUse")))) return;
    try {
      await useMovedDevice(c, d);
      this.toast(t("saved"));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  _card(c, running, own, pairStart = false) {
    if (c.kind !== "serial") own = false; // the app's own proxies work with an own ser2net.yaml too
    const [stateKey, stateClass] = connectionState(c, running);
    const off = !c.enabled, missing = c.enabled && c.present === false;
    const errors = c.line_errors ? Object.values(c.line_errors).reduce((a, b) => a + b, 0) : 0;
    const modbus = c.kind === "modbus", m = c.modbus || {};
    const enocean = c.kind === "enocean", eo = c.enocean;
    const onewire = c.kind === "onewire", ow = c.onewire;
    const tcp = c.kind === "tcp";
    const proxied = c.kind !== "serial";
    const chips = tcp ? [c.tcp_decode === "http" ? "HTTP" : "TCP", `Port ${c.port}`]
      : modbus ? [t(`link_${c.link}`), `Port ${c.port}`]
      : enocean ? [`${c.esp_protocol.toUpperCase()} · ${c.link === "serial" ? c.baud : "TCP"}`, `Port ${c.port}`]
      : onewire ? [c.link === "usb" ? t("owLink_usb") : c.link === "link" ? linkName(c) : "owserver", `Port ${c.port}`]
      : [fmtSerial(c), c.mode, `Port ${c.port}`];
    if (modbus && (c.link === "rtu" || c.link === "rtu_listen")) chips.splice(1, 0, fmtSerial(c));
    if (modbus && m.answered) chips.push(t("mbAvg", { ms: m.time_avg_ms }));
    if (enocean && eo) chips.push(t("eoDutyChip", { p: eo.duty_cycle.of_limit.toLocaleString(lang) }));
    if (enocean && eo && eo.base_id) chips.push(`ID ${eo.base_id}`);
    if (onewire && ow && ow.devices_at) chips.push(t("owDevicesN", { n: ow.devices.length }));
    const fallbackOf = enocean && eo?.serves ? eo.serves : "";
    const fallback = enocean && c.fallback ? (this.state.connections.find((x) => x.id === c.fallback) || {}).name : "";
    if (c.nodelay && !proxied) chips.push("nodelay");
    if (c.latency === "set" || c.latency === "already") chips.push("FTDI 1 ms");
    const tech = [t(`kind_${c.kind}`), ...chips].join(" · ");
    const stuck = c.clients.filter((cl) => cl.stuck);
    const live = c.enabled && (c.present || proxied);
    const quiet = c.last_data && c.silence_minutes && Date.now() / 1000 - c.last_data >= c.silence_minutes * 60;
    const recording = c.trace !== "off" ? t("recording", { m: t(`${modbus || onewire ? "trmb" : "tr"}_${c.trace}`) }) : "";
    const hasChips = fallbackOf || fallback || recording || c.kept_open || (enocean && (c.clients.some((cl) => cl.replay) || (eo && eo.duty_cycle.of_limit >= 80))) || errors || c.latency === "read_only" || (modbus && m.failed) || stuck.length;
    return html`<section class="card conn st-${stateClass || "off"} ${off ? "off" : ""} ${pairStart ? "pair-start" : ""}" aria-label=${c.name} data-go
      @click=${(e) => { if (!e.target.closest("a, button, input, label")) navigate(`#/connection/${c.id}`); }}>
      <div class="top">
        <div style="min-width:0">
          <div class="title"><span class="kind" title=${t(`kind_${c.kind}`)}>${icon(c.kind, 20)}</span><h2>${c.name}</h2><span class="chip ${stateClass}"><span class="dot"></span>${t(stateKey)}</span></div>
          <div class="dev mono">${proxied ? proxyTarget(c) : c.device}${c.tty && c.tty !== c.device ? html` → ${c.tty}` : ""}</div>
        </div>
        ${toggle(c.enabled, t("switchLabel", { name: c.name }), (v) => this._enable(c, v), own || this.busy === c.id)}
      </div>
      <div class="tech">${tech}</div>
      ${hasChips ? html`      <div class="chips">
        ${fallbackOf ? html`<span class="chip info">${t("fbChipServes", { a: fallbackOf })}</span>` : ""}
        ${fallback ? html`<span class="chip ${eo?.fallback?.active === "fallback" ? "warn" : eo?.fallback?.ready ? "" : "bad"}">${eo?.fallback?.active === "fallback" ? t("eoI_fallback", { b: fallback }) : t("fbChipHas", { b: fallback })}</span>` : ""}
        ${recording ? html`<span class="chip info"><span class="dot"></span>${recording}</span>` : ""}
        ${c.kept_open ? html`<span class="chip info">${t("keptOpen")}</span>` : ""}
        ${enocean && c.clients.some((cl) => cl.replay) ? html`<span class="chip info">${t("eoReplayChip")}</span>` : ""}
        ${enocean && eo && eo.duty_cycle.of_limit >= 80 ? html`<span class="chip bad">${t("eoDutyHigh")}</span>` : ""}
        ${errors ? html`<span class="chip warn">${t("lineErrors", { n: errors })}</span>` : ""}
        ${c.latency === "read_only" ? html`<span class="chip warn">${t("latencyRO")}</span>` : ""}
        ${modbus && m.failed ? html`<span class="chip warn">${t("mbFailedN", { n: m.failed })}</span>` : ""}
        ${stuck.map((cl) => html`<span class="chip bad">${t("stuck", { a: cl.address })}</span>`)}
      </div>` : ""}
      <div class="figs">
        <div class="tile"><span class="label">${t("tileClients")}</span><b>${c.clients.length}<small> / ${c.max_clients}</small></b></div>
        <div class="tile"><span class="label">${t("tileData")}</span>${live
          ? html`<b>${fmtRate(c.rate_from_device)}</b>${sparkline(rateHistory(c.id), { w: 120, h: 22, label: t("dataFromDevice") })}` : html`<b class="none">–</b>`}</div>
        <div class="tile ${stateClass === "ok" ? quiet ? "warn" : c.last_data ? "ok" : "" : ""}"><span class="label">${t("tileLast")}</span><b class="when">${c.last_data ? fmtAgo(c.last_data) : t("never")}</b></div>
      </div>
      ${c.clients.length ? html`<div class="clients">
        ${c.clients.slice(0, CLIENTS_SHOWN).map((cl) => html`<div class="client"><span><span class="mono" style="font-size: calc(13px * var(--fs, 1))">${cl.address}</span>${clientName(cl.address, c.id) ? html` <b style="font-family:inherit;font-weight:500">${clientName(cl.address, c.id)}</b>` : ""}</span>
          <span class="hint">${cl.since ? t("since", { t: fmtSince(cl.since) }) : ""}</span></div>`)}
        ${c.clients.length > CLIENTS_SHOWN ? html`<a class="hint" href="#/connection/${c.id}">${t("moreClients", { n: c.clients.length - CLIENTS_SHOWN })}</a>` : ""}
      </div>` : off ? html`<div class="why">${t("disabledText")}</div>`
        : missing ? html`<div class="why">${t("missingHint", { d: c.device })}</div>${movedNote(c, (d) => this._useMoved(c, d))}`
        : proxied && (c[c.kind] || {}).reachable === false ? html`<div class="why">${t(enocean ? "eoDownText" : onewire ? "owDownText" : "mbDownText", { e: plain((c[c.kind] || {}).last_error || "?") })}</div>` : ""}
      <div class="foot">
        <span></span>
        <div style="display:flex;gap:4px;align-items:center"><a class="btn btn-s" href="#/connection/${c.id}">${t("details")}</a>
          <a class="iconbtn" href="#/edit/${c.id}" aria-label=${t("edit")} title=${t("edit")}>${icon("pencil", 18)}</a></div>
      </div>
    </section>`;
  }

  render() {
    const s = this.state;
    const own = s.source === "custom";
    const all = s.connections;
    const kinds = this._kinds(); // in the order set for the panel
    const counts = Object.fromEntries(KINDS.map((k) => [k, all.filter((c) => c.kind === k).length]));
    const isBad = (c) => connectionState(c, s.ser2net_running)[1] === "bad";
    const problems = all.filter(isBad).length;
    const filter = this.filter === "problems" ? (problems ? "problems" : "all") : this.filter !== "all" && counts[this.filter] ? this.filter : "all";
    const shown = filter === "all" ? all : filter === "problems" ? all.filter(isBad) : all.filter((c) => c.kind === filter);
    // a gateway and its fallback (both shown) belong together
    const fallbacks = new Map(all.filter((c) => c.kind === "enocean" && c.fallback).map((c) => [c.fallback, c.id]));
    const paired = new Set(shown.filter((c) => c.fallback && fallbacks.get(c.fallback) === c.id && shown.some((x) => x.id === c.fallback)).map((c) => c.id));
    // by kind (as the filters), pairs first so each fills a row of its own, switched off ones
    // last, then by name: a card stays where it is when a problem comes or goes
    const sorted = [...shown].sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind)
      || Number(!paired.has(a.id)) - Number(!paired.has(b.id))
      || Number(!a.enabled) - Number(!b.enabled) || a.name.localeCompare(b.name, lang, { numeric: true, sensitivity: "base" }));
    // the fallback right after the gateway it stands in for, the gateway starts a row
    const list = sorted.filter((c) => !fallbacks.has(c.id) || !paired.has(fallbacks.get(c.id)))
      .flatMap((c) => [c, ...sorted.filter((x) => x.id === c.fallback && paired.has(c.id))]);
    const grouped = new Set(list.map((c) => c.kind)).size > 1; // a heading per kind
    const active = all.filter((c) => c.enabled).length;
    const clients = all.reduce((n, c) => n + c.clients.length, 0);
    const errors = all.reduce((n, c) => n + (c.line_errors ? Object.values(c.line_errors).reduce((a, b) => a + b, 0) : 0), 0);
    const brokenNote = changeNote(this, s);
    const brokerNote = mqttNote(this, s);
    return html`
      <div class="head">
        <div><h1>${t("connectionsTitle")}</h1><p class="sub">${t("connectionsSub")}</p></div>
        <div style="display:flex;flex-wrap:wrap;gap:8px">
          ${all.length ? html`<button class="btn btn-s imp" aria-label=${t("srcImport")} title=${t("srcImport")} @click=${this._openImport}>${icon("upload")}<span>${t("srcImport")}</span></button>` : ""}
          <a class="btn btn-p" href="#/edit/new">${icon("plus")}${t("addConnection")}</a>
        </div>
      </div>
      ${own ? html`<div class="note info" style="margin-bottom:20px">
        <b>${t("customActive")}</b> · ${t("customActiveText")}
        ${s.custom_ports.map((p) => html` <span class="chip">${p.alias} · ${p.clients.length}</span>`)}
        · <a href="#/settings">${t("toSettings")}</a></div>` : ""}
      ${brokenNote ? html`<div style="margin-bottom:20px">${brokenNote}</div>` : ""}
      ${brokerNote ? html`<div style="margin-bottom:20px">${brokerNote}</div>` : ""}
      <section class="card band" aria-label=${t("connectionsTitle")}>
        <div class="tile"><span class="label">${t("navConnections")}</span><b>${active}</b><small>${t("bandOf", { n: all.length })}</small></div>
        <div class="tile ${problems ? "warn" : "ok"}"><span class="label">${t("tileState")}</span>
          ${problems ? html`<b>${problems}</b><small>${t("bandProblems")}</small>` : html`<b class="txt">${t("bandFine")}</b>`}</div>
        <div class="tile"><span class="label">${t("tileClients")}</span><b>${clients}</b><small>${t("bandClients")}</small></div>
        ${errors ? html`<div class="tile warn"><span class="label">${t("tileErrors")}</span><b>${errors}</b></div>` : ""}
        <div class="tile"><span class="label">${t("tileReach")}</span><b class="txt">${reach(s)}</b>
          <small><a href="#/settings" @click=${(e) => { e.preventDefault(); navigate("#/settings"); setTimeout(() => window.scrollTo(0, 0)); }}>${t("changeBtn")}</a></small></div>
      </section>
      ${KINDS.filter((k) => counts[k]).length > 1 || problems ? html`<div class="filters" role="group" aria-label=${t("filterLabel")}>
        <button aria-pressed=${filter === "all" ? "true" : "false"} @click=${() => this._filter("all")}>${t("filterAll", { n: all.length })}</button>
        ${problems ? html`<button aria-pressed=${filter === "problems" ? "true" : "false"} style="color:var(--warn)" @click=${() => this._filter("problems")}>${t("filterProblems", { n: problems })}</button>` : ""}
        ${kinds.filter((k) => counts[k]).map((k, _, shownKinds) => html`<span class="kchip ${this.moving === k ? "moving" : ""}" data-kind=${k}>
          <button aria-pressed=${filter === k ? "true" : "false"} @click=${() => this._filter(k)}>${icon(k, 16)}${t(`filter_${k}`, { n: counts[k] })}</button>
          ${shownKinds.length > 1 ? html`<span class="grip" role="button" tabindex="0" title=${t("kindMove", { n: t(`group_${k}`) })} aria-label=${t("kindMove", { n: t(`group_${k}`) })}
            @pointerdown=${(e) => this._grab(e, k)} @keydown=${(e) => this._key(e, k, shownKinds)}>${GRIP}</span>` : ""}</span>`)}
      </div>` : ""}
      ${list.length ? html`<div class="cards">${list.map((c, i) => [
        grouped && c.kind !== list[i - 1]?.kind ? html`<h2 class="group">${icon(c.kind, 18)}${t(`group_${c.kind}`)}</h2>` : "",
        this._card(c, s.ser2net_running, own, paired.has(c.id))])}</div>` : html`
        <section class="card empty"><h2>${t("emptyTitle")}</h2><p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("emptyText")}</p>
          <div style="display:flex;flex-wrap:wrap;gap:8px;justify-content:center">
            <button class="btn btn-s" @click=${this._openImport}>${icon("upload")}${t("emptyImport")}</button>
            <a class="btn btn-p" href="#/edit/new">${icon("plus")}${t("addConnection")}</a></div></section>`}`;
  }
}
