import { css, html, svg } from "lit";
import { api, useMovedDevice } from "../api.js";
import { inOrder } from "../list.js";
import { linkName, names } from "../onewire.js";
import { Page } from "../app.js";
import { acceptButton, offered, offeredShort, offeredText } from "../tls.js";
import { clientName, has, lang, plain, t, tn } from "../i18n.js";
import { changeNote, clientLimit, confirmDialog, connectionState, mqttNote, fmtAgo, fmtRate, fmtSince, fmtSerial, fmtTime, icon, markSeen, navigate, proxyTarget, rateHistory, sparkline, toggle, usesDevice, webAddress } from "../ui.js";

const KINDS = ["serial", "modbus", "enocean", "onewire", "tcp"];
const FILTER_KEY = "device_proxy.filter";
const ATTENTION_PHONE = 3; // more are behind a button on a phone
const GRIP = html`<svg width="10" height="16" viewBox="0 0 10 16" fill="currentColor" aria-hidden="true">${[3, 8, 13].map((y) => svg`<circle cx="2.5" cy=${y} r="1.4"></circle><circle cx="7.5" cy=${y} r="1.4"></circle>`)}</svg>`;

/** Who may connect, in one short phrase: the network setting with its networks. */
function reach(s) {
  const { listen, lan_networks: list = "" } = s.settings;
  if (listen !== "lan") return t(`listen_${listen}`);
  const n = list.split(/[\s,;]+/).filter(Boolean).length;
  return n === 0 ? t("listen_lan_none") : n === 1 ? t("netLanOneShort") : t("netLanNShort", { n });
}

const stateOf = (c, running) => connectionState(c, running)[0];
const isNote = (c, running) => stateOf(c, running) === "stRunningNote";

/** What a 1-Wire bus or a Modbus device has to say for "Running with a note". */
function noteText(c, settings) {
  const m = c[c.kind] || {};
  if (c.kind === "onewire") {
    const named = names(settings.onewire_names);
    const gone = (m.devices || []).filter((d) => m.missing.includes(d.id));
    const list = m.missing.map((id) => named[id] || id);
    const since = gone.length === 1 && gone[0].missing_since;
    const text = list.length === 1 ? (since ? t("attOwMissing_1", { n: list[0], t: fmtSince(since) }) : t("attOwMissing_1b", { n: list[0] }))
      : t("attOwMissing", { c: list.length, n: list.join(", ") });
    const rising = m.statistics?.rising_at && Date.now() / 1000 - m.statistics.rising_at < 3600; // as on the detail page
    return rising ? `${text}, ${t("attBusErrors")}` : text;
  }
  const since = (f) => Math.max(0, (m[f] ?? 0) - (m.seen?.[f] ?? 0));
  const exceptions = since("exceptions"), timeouts = since("timeouts");
  const last = (m.exception_log || []).at(-1);
  const parts = [];
  if (exceptions) {
    let text = tn("attExc", exceptions, { n: exceptions.toLocaleString(lang) });
    if (last) {
      const name = has(`ex_${last.code}`) ? t(`ex_${last.code}`) : t("ex_other");
      const to = last.address === null || last.address === undefined ? "" : last.count > 1 ? `${last.address}–${last.address + last.count - 1}` : `${last.address}`;
      text += ` (${to ? `${t("attRegister", { r: to })}, ` : ""}${name})`;
    }
    parts.push(text);
  }
  if (timeouts) parts.push(tn("attTimeouts", timeouts, { n: timeouts.toLocaleString(lang) }));
  return parts.join(", ");
}

export class ConnectionsPage extends Page {
  _openImport() { this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true })); }

  static properties = { state: { attribute: false }, busy: { state: true }, filter: { state: true }, moving: { state: true }, allAttention: { state: true } };

  static styles = [...Page.styles, css`
    :host { container-type: inline-size; }
    .head { align-items: center; }
    .head .sub a { white-space: nowrap; }
    .page { display: flex; flex-direction: column; gap: 16px; }
    .page > .head { margin-bottom: 4px; }
    .head > .title-phone { display: none; }
    .badge { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--warn-soft); color: var(--warn);
      font-size: max(10.5px, calc(11px * var(--fs, 1))); font-weight: 600; }
    .badge.soft { background: var(--line); color: var(--neutral); }
    /* what needs attention: one line each, with the next step */
    .att { gap: 6px; }
    /* one entry alone is a single line in its colour, without a heading; a longer list stays a plain card */
    .att.warn { background: var(--warn-soft); border-color: var(--warn-line); --att-line: var(--warn-line); }
    .att.bad { background: var(--bad-soft); border-color: var(--bad-line); --att-line: var(--bad-line); }
    .att.one { padding-block: 8px; gap: 0; box-shadow: var(--lift-1); }
    .att.one li { padding: 0; }
    .att.one .sign { display: none; }
    .kindof { font-weight: 600; }
    .att.warn .kindof { color: var(--warn); } .att.bad .kindof { color: var(--bad); }
    .att ul { list-style: none; margin: 0; padding: 0; }
    .att li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 0; border-bottom: 1px solid var(--att-line, var(--line-2)); }
    .att li:last-child { border-bottom: 0; }
    .sign { display: grid; place-items: center; width: 32px; height: 32px; border-radius: var(--control-radius); flex: none; background: var(--accent-soft); color: var(--accent-hover); }
    .sign.bad { background: var(--bad-soft); color: var(--bad); } .sign.warn { background: var(--warn-soft); color: var(--warn); }
    .what { flex: 1 1 360px; min-width: 0; overflow-wrap: anywhere; }
    .what b { font-weight: 500; }
    .what .sep, .what .rest { color: var(--muted); }
    .what .short { display: none; }
    .what .mono { font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--text); }
    .what .path { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin-top: 4px; }
    .acts { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
    .acts .btn { min-height: 36px; }
    .att .go { display: none; }
    .att .more { display: none; }
    .filters { display: flex; flex-wrap: wrap; gap: 6px; }
    .filters button { min-height: 34px; padding: 0 13px; border-radius: 17px; border: 1px solid var(--input-line); background: var(--surface);
      color: var(--text); font: inherit; font-size: calc(13px * var(--fs, 1)); cursor: pointer; display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
    .filters button { box-shadow: var(--lift-1); }
    .filters button.warn { color: var(--warn); }
    .filters button[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-hover); }
    /* a group per kind: a table where there is room, else a list */
    .grp { transition: opacity .15s; }
    .grp.moving { opacity: .6; }
    /* the heading of a group and its columns on a light tint, edge to edge */
    .wide { padding: 0; overflow: hidden; }
    .wide thead th { padding-block: 14px; border-radius: 0; }
    .wide tr > :first-child { padding-left: 12px; }
    .wide tr > :last-child { padding-right: 16px; }
    .wide table { table-layout: fixed; }
    .wide th, .wide td { vertical-align: middle; }
    .num { font-weight: 500; font-variant-numeric: tabular-nums; }
    .wide tbody th { font-weight: 400; color: var(--text); font-size: inherit; border-bottom: 1px solid var(--line-2); padding: 9px 8px; }
    .wide tbody td { padding: 9px 8px; overflow-wrap: anywhere; }
    .wide tbody tr:last-child > * { border-bottom: 0; }
    .wide tbody tr { cursor: pointer; }
    .wide tbody tr:hover, .list li:hover { background: var(--surface-2); }
    .gtitle { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .gtitle .name { display: inline-flex; align-items: center; gap: 8px; color: var(--text); font-size: calc(17px * var(--fs, 1)); }
    .gtitle .name svg { color: var(--muted); width: calc(22px * var(--fs, 1)); height: calc(22px * var(--fs, 1)); }
    .gtitle .n { color: var(--muted); font-weight: 400; }
    .grip { display: grid; place-items: center; width: 24px; height: 28px; border-radius: var(--control-radius); color: var(--muted); opacity: .6;
      cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; }
    .grip:hover, .grip:focus-visible, .grp.moving .grip { opacity: 1; color: var(--text); background: var(--line); }
    .grip:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
    .grp.moving .grip { cursor: grabbing; }
    .who { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
    .who a { color: var(--text); font-size: calc(15px * var(--fs, 1)); font-weight: 500; text-decoration: none; overflow-wrap: anywhere; }
    .who a:hover { color: var(--accent-hover); text-decoration: underline; }
    .line { display: block; margin-top: 3px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); overflow-wrap: anywhere; }
    .small { display: block; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); }
    .linerow { display: flex; align-items: center; gap: 6px; min-width: 0; }
    .linerow .line { min-width: 0; }
    .weblink { flex: none; display: grid; place-items: center; width: 24px; height: 20px; margin-top: 2px; border-radius: 6px; }
    .weblink:hover { background: var(--accent-soft); }
    .one { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .quiet { color: var(--warn); }
    .dim { color: var(--muted); }
    .last { display: flex; justify-content: flex-end; align-items: center; gap: 4px; }
    .iconbtn { all: unset; box-sizing: border-box; flex: none; display: grid; place-items: center; width: 32px; height: 32px; border-radius: var(--control-radius); cursor: pointer; color: var(--muted); }
    .iconbtn:hover { background: var(--line); color: var(--text); }
    .iconbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .narrow { display: none; }
    .list { padding: 0; gap: 0; overflow: hidden; }
    .list ul { list-style: none; margin: 0; padding: 0; }
    .list li { display: flex; align-items: center; gap: 12px; padding: 0 14px 0 0; border-bottom: 1px solid var(--line-2); }
    .list li:last-child { border-bottom: 0; }
    .list .row-link { flex: 1; min-width: 0; min-height: 64px; display: flex; flex-direction: column; justify-content: center; gap: 3px; padding: 9px 0 9px 14px; color: var(--text); text-decoration: none; }
    .list .top { display: flex; min-width: 0; }
    .list .top b { font-weight: 500; font-size: calc(15px * var(--fs, 1)); min-width: 0; }
    .list .line { margin: 0; font-size: calc(13px * var(--fs, 1)); }
    /* switched off: the name and the figures step back; the chip and the switch say why */
    .wide tr.off td, .wide tr.off .who a, .list li.off .top b { color: var(--muted); }
    /* the state as a bar at the left of each row, in the colour of its chip, which keeps the words */
    .list li, .wide tbody th { position: relative; }
    :where(.list li, .wide tbody th) { --state: var(--input-line); } /* :where, so that the state wins */
    .s-ok, .s-ok th { --state: var(--ok); } .s-warn, .s-warn th { --state: var(--warn); }
    .s-bad, .s-bad th { --state: var(--bad); } .s-info, .s-info th { --state: var(--accent); }
    .list li::before, .wide tbody th::before { content: ""; position: absolute; top: 8px; bottom: 8px; width: 5px; border-radius: 3px; background: var(--state); }
    .list li::before { left: 6px; }
    .wide tbody th::before { left: 12px; }
    .list .row-link { padding-left: 20px; }
    .wide tr > th:first-child { padding-left: 27px; }
    /* one height for every row: nothing in it wraps, long texts end in an ellipsis */
    .wide tbody tr { height: 64px; }
    .wide tbody th, .wide tbody td { padding-top: 4px; padding-bottom: 4px; }
    .wide .who { flex-wrap: nowrap; min-width: 0; }
    .wide .who a { min-width: 60px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .wide .line, .list .line, .list .top b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    /* one line of chips: what does not fit goes to a second line that is cut off, whole chips at a time */
    .marks { display: flex; flex-wrap: wrap; align-content: flex-start; gap: 12px 4px; min-width: 0; max-height: calc(22px * max(1, var(--fs, 1))); overflow: hidden; }
    .wide .marks { flex: 1; }
    .marks .chip { flex: none; min-height: 22px; padding: 0 9px; white-space: nowrap; }
    .marks .chip.state { flex: 0 1 auto; min-width: 0; max-width: 100%; }
    .chip.state .txt { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .who > .chip.state { flex: none; }
    .under { display: flex; margin-top: 3px; min-width: 0; }
    .under .chip { min-width: 0; min-height: 22px; }
    .data { display: flex; flex-direction: column; align-items: flex-start; }
    .data b { font-weight: 500; }
    .data svg { max-width: 100%; height: auto; } /* a narrow column: the curve shrinks, not into the next one */
    .wide tbody tr.child th:first-child { padding-left: 52px; }
    .wide .child .arrow { left: 32px; }
    .list li.child .row-link { padding-left: 44px; }
    .child .arrow { position: absolute; left: 20px; top: 50%; transform: translateY(-60%); color: var(--muted); font-size: calc(18px * var(--fs, 1)); }
    .list li .row-link { min-height: 84px; }
    .side { flex: none; min-width: 60px; padding: 8px 0; display: flex; flex-direction: column; align-items: center; gap: 4px; font-size: max(10.5px, calc(12px * var(--fs, 1))); color: var(--muted); white-space: nowrap; }
    .empty { text-align: center; padding: 48px 20px; align-items: center; }
    @container (max-width: 920px) {
      .wide { display: none; }
      .narrow { display: flex; flex-direction: column; gap: 6px; }
    }
    @media (max-width: 600px), (pointer: coarse) {
      .filters button { min-height: 44px; border-radius: 22px; }
      .iconbtn { width: 44px; height: 44px; }
      .side .weblink { width: 44px; height: 44px; margin: 0; }
      .grip { width: 44px; height: 44px; }
      .acts .btn { min-height: 44px; }
    }
    @media (max-width: 600px) {
      /* the summary stays on a phone too, small */
      .head .sub { display: block; font-size: calc(13px * var(--fs, 1)); margin-top: 2px; }
      .head > div:first-child { flex: 1 1 100%; order: 2; }
      .head h1 { display: none; }
      .head > .title-phone { display: block; flex: 1; }
      .page > .head { gap: 4px 8px; }
      /* the filters in one row that scrolls, as the sections of the settings */
      .filters { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; margin: 0 -16px; padding: 4px 16px 8px; }
      .filters > * { flex: none; }
      .imp, .add { width: 44px; min-height: 44px; padding: 0; } /* the signs alone, beside the title */
      .imp span, .add span { display: none; }
      .att { padding: 14px; }
      .att .later, .att-sub { display: none; }
      .att.all .later { display: flex; }
      .att .more { display: flex; justify-content: center; min-height: 44px; }
      .att li { flex-wrap: nowrap; align-items: flex-start; gap: 4px 12px; }
      .att li.client { flex-wrap: wrap; }
      .what { flex: 1 1 0; }
      .what b { display: block; }
      .what .sep, .what .full { display: none; }
      .what .short { display: block; font-size: calc(13px * var(--fs, 1)); color: var(--muted); }
      .att li .acts { display: none; }
      .att li.client .acts { display: flex; flex: 1 1 100%; justify-content: flex-end; }
      .att .go { display: grid; }
      .go svg { transform: rotate(-90deg); }
    }
  `];

  constructor() {
    super();
    try { this.filter = localStorage.getItem(FILTER_KEY) || "all"; } catch { this.filter = "all"; }
  }

  /** The kinds in the order set for the panel; the ones it leaves out follow as usual. */
  _kinds() {
    const saved = this.state.settings.kind_order || "";
    // done once the state has it, or has another order than at the save: then someone else's counts
    if (this._order && (this._order.join(" ") === saved.trim().split(/\s+/).join(" ") || (this._savedOver !== undefined && this._savedOver !== saved))) this._order = null;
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
    this._savedOver = undefined;
    this.requestUpdate();
    return true;
  }

  async _saveOrder() {
    if (!this._order) return;
    this._savedOver = this.state.settings.kind_order || "";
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

  /** Dragging a group by its grip: over another group's heading it takes that one's place. */
  _grab(e, kind) {
    if (e.button !== 0) return;
    e.preventDefault();
    const grip = e.currentTarget;
    grip.setPointerCapture(e.pointerId);
    this.moving = kind;
    let moved = false, last = "";
    const move = (ev) => {
      const over = [...this.renderRoot.querySelectorAll(".grp")].find((el) => {
        const r = el.getBoundingClientRect();
        return el.dataset.kind !== this.moving && el.dataset.kind !== "test" && ev.clientY >= r.top - 8 && ev.clientY <= r.top + 56;
      })?.dataset.kind;
      if (over && over !== last && this._move(kind, over)) moved = true;
      last = over || "";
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
    // the heading of the table or of the list, whichever shows
    [...this.renderRoot.querySelectorAll(`.grp[data-kind="${kind}"] .grip`)].find((el) => el.offsetParent)?.focus();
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


  async _known(host) {
    try {
      await api("api/clients/known", { method: "POST", body: { host } });
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  async _block(host) {
    if (!(await confirmDialog(this, t("blockAsk", { h: host }), t("newClientBlock")))) return;
    try {
      const result = await api("api/clients/block", { method: "POST", body: { host } });
      if (result?.serial_unaffected) this.toast(t("blockSerialNote", { h: host }));
      this.refresh();
    } catch (err) { this.toast(`${t("error")}: ${err.message}`); }
  }

  /** What needs attention, the worst first: problems, running on a fallback, notes, new computers.
   * It comes from the state alone, so an entry leaves by itself once it is over. */
  _attention(s) {
    const items = [];
    const add = (rank, c, cls, full, short, acts, extra = "") => items.push({ rank, c, cls, full, short, acts, extra });
    const open = (c, label = t("attOpen")) => html`<a class="btn btn-s" href="#/connection/${c.id}" aria-label="${c.name}: ${label}">${label}</a>`;
    for (const c of s.connections) {
      if (c.test) continue; // a test is nobody's problem
      const [key, cls] = connectionState(c, s.ser2net_running);
      const m = c[c.kind] || {};
      if (key === "stMissing") {
        const found = c.moved_to || [];
        if (found.length) {
          add(0, c, "bad", html`${t(found.length === 1 ? "attMoved" : "attMovedMany")} ${found.map((d) => html`<span class="path"><span class="mono" title=${[d.product, d.serial].filter(Boolean).join(" · ")}>${d.stable}</span>
              <span class="acts"><button class="btn btn-s" aria-label="${c.name}: ${t("movedUse")} ${d.stable}" @click=${() => this._useMoved(c, d)}>${t("movedUse")}</button></span></span>`)}`,
            t("attMovedShort"), "");
        } else add(0, c, "bad", html`${t(key)}. ${t("missingHint", { d: c.device })}`, t(key), open(c));
      } else if (offered(c)) {
        add(0, c, "bad", offeredText(c), offeredShort(c), html`${acceptButton(this, c)}${open(c)}`);
      } else if (cls === "bad") {
        const why = m.listen_error || (m.reachable === false && m.last_error ? plain(m.last_error) : "");
        const link = key === "stUnreachable" && !usesDevice(c)
          ? html`<a class="btn btn-s" href="#/edit/${c.id}" aria-label="${c.name}: ${t("attCheckAddr")}">${t("attCheckAddr")}</a>` : open(c);
        add(0, c, "bad", `${t(key)}${why ? `: ${why}` : ""}`, t(key), link);
      } else if (key === "stOnFallback") {
        const other = s.connections.find((x) => x.id === c.fallback)?.name;
        const text = other ? t("eoI_fallback", { b: other }) : t(key);
        add(1, c, "warn", text, text, open(c));
      } else if (key === "stRunningNote") {
        const text = noteText(c, s.settings);
        const short = c.kind === "onewire" ? tn("attGone", m.missing.length, { n: m.missing.length }) : text.replace(/ \(.*\)/, "");
        add(2, c, "warn", text, short, c.kind === "onewire" ? open(c, t("attDevices"))
          : html`<button class="btn btn-g" aria-label="${c.name}: ${t("seen")}" title=${t("seenCounters")} @click=${(e) => markSeen(e, c.id, "counters")}>${icon("check")}${t("seen")}</button>${open(c, t("attView"))}`);
      }
      for (const cl of c.clients.filter((x) => x.stuck)) add(1, c, "bad", t("stuck", { a: cl.address }), t("stuck", { a: cl.address }), open(c));
    }
    items.sort((a, b) => a.rank - b.rank);
    for (const n of s.new_clients || []) {
      const text = t("newClientAt", { c: n.connection, t: fmtTime(n.first) });
      items.push({ name: t("attNewClient", { h: n.host }), cls: "", full: text, short: text, client: true,
        acts: html`<button class="btn btn-d" aria-label="${t("newClientBlock")}: ${n.host}" @click=${() => this._block(n.host)}>${t("newClientBlock")}</button>
          <button class="btn btn-s" aria-label="${t("newClientKnown")}: ${n.host}" @click=${() => this._known(n.host)}>${t("newClientKnown")}</button>` });
    }
    return items;
  }

  _attentionCard(s) {
    const items = this._attention(s);
    if (!items.length) return "";
    const later = items.length - ATTENTION_PHONE;
    // problems are what the tab and the filter count; new computers are named on their own, the rest are notes
    const problems = items.filter((x) => x.rank === 0).length, computers = items.filter((x) => x.client).length;
    const notes = items.length - problems - computers;
    const one = items.length === 1;
    const tone = !one ? "" : items[0].cls;
    const kindOf = problems ? tn("attProblems", 1, { n: 1 }) : computers ? tn("attComputers", 1, { n: 1 }) : tn("attNotes", 1, { n: 1 });
    return html`<section class="card att ${tone} ${one ? "one" : ""} ${this.allAttention ? "all" : ""}" aria-labelledby="t-att">
      ${one ? html`<h2 id="t-att" class="sr">${t("attTitle")}</h2>` : html`<div class="row"><div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px"><h2 id="t-att">${t("attTitle")}</h2>${problems ? html`<span class="badge">${tn("attProblems", problems, { n: problems })}</span>` : ""}${notes ? html`<span class="badge soft">${tn("attNotes", notes, { n: notes })}</span>` : ""}${computers ? html`<span class="badge soft">${tn("attComputers", computers, { n: computers })}</span>` : ""}</div>
        <span class="hint att-sub">${t("attSub")}</span></div>`}
      <ul>${items.map((x, i) => {
        const name = x.name || x.c.name;
        return html`<li class="${x.client ? "client" : ""} ${i >= ATTENTION_PHONE ? "later" : ""}">
          <span class="sign ${x.cls}">${icon(x.client ? "plug" : x.c.kind)}</span>
          <div class="what" title=${one ? t("attSub") : ""}>${one ? html`<span class="kindof">${kindOf}<span class="sep"> · </span></span>` : ""}<b>${name}</b><span class="sep"> · </span><span class="full ${x.cls ? "" : "rest"}">${x.full}</span><span class="short">${x.short}</span></div>
          ${x.acts ? html`<div class="acts">${x.acts}</div>` : ""}
          ${x.client ? "" : html`<a class="iconbtn go" href="#/connection/${x.c.id}" aria-label=${t("attOpenOf", { n: name })}>${icon("chevron")}</a>`}</li>`;
      })}</ul>
      ${later > 0 ? html`<button class="btn btn-g more" aria-expanded=${this.allAttention ? "true" : "false"} @click=${() => { this.allAttention = !this.allAttention; }}>${this.allAttention ? t("attLess") : tn("attMore", later, { n: later })}</button>` : ""}
    </section>`;
  }

  /** Where the device is and how it is spoken to, the line under the name. */
  _target(c) {
    if (c.test) return t("tcSource", { file: c.replay_name });
    if (c.kind === "serial") return `${c.device}${c.tty && c.tty !== c.device ? ` → ${c.tty}` : ""} · ${fmtSerial(c)}${c.mode !== "raw" ? ` · ${c.mode}` : ""}`;
    const target = `${proxyTarget(c)}${usesDevice(c) && c.tty && c.tty !== c.device ? ` → ${c.tty}` : ""}`;
    if (c.kind === "tcp") return `${c.tls_device ? "HTTPS" : c.tcp_decode === "http" ? "HTTP" : "TCP"} · ${target}`;
    if (c.kind === "onewire") return c.link === "usb" ? t("owLink_usb") : `${c.link === "link" ? linkName(c) : "owserver"} ${target}`;
    if (c.kind === "enocean") return `${target} · ${c.esp_protocol.toUpperCase()}${c.link === "serial" ? ` ${c.baud}` : ""}`;
    return `${target}${c.link === "rtu" || c.link === "rtu_listen" ? ` · ${fmtSerial(c)}` : ""}`;
  }

  /** What is worth a look beside the state, as small chips. */
  _flags(c) {
    const eo = c.kind === "enocean" ? c.enocean : null, m = c.kind === "modbus" ? c.modbus || {} : {};
    const errors = c.line_errors ? Object.values(c.line_errors).reduce((a, b) => a + b, 0) : 0;
    const fallback = c.kind === "enocean" && c.fallback ? this.state.connections.find((x) => x.id === c.fallback)?.name : "";
    const active = eo?.fallback?.active === "fallback";
    return html`${c.test ? html`<span class="chip info">${t("tcChip")}</span>` : ""}
      ${fallback && !active && !eo?.fallback?.ready ? html`<span class="chip bad">${t("fbChipHas", { b: fallback })}</span>` : ""}
      ${c.kept_open ? html`<span class="chip info">${t("keptOpen")}</span>` : ""}
      ${eo && c.clients.some((cl) => cl.replay) ? html`<span class="chip info">${t("eoReplayChip")}</span>` : ""}
      ${eo && eo.duty_cycle.of_limit >= 80 ? html`<span class="chip bad">${t("eoDutyHigh")}</span>` : ""}
      ${errors ? html`<span class="chip warn">${t("lineErrors", { n: errors })}</span>` : ""}
      ${c.latency === "read_only" ? html`<span class="chip warn">${t("latencyRO")}</span>` : ""}
      ${m.failed ? html`<span class="chip warn">${t("mbFailedN", { n: m.failed })}</span>` : ""}
      ${c.clients.filter((cl) => cl.stuck).map((cl) => html`<span class="chip bad">${t("stuck", { a: cl.address })}</span>`)}`;
  }

  /** The data rate from the device with its curve of the last minute. */
  _data(c) {
    const live = c.enabled && (c.kind === "serial" ? c.present : c.present !== false) && c[c.kind]?.reachable !== false;
    if (!live) return null;
    const history = rateHistory(c.id);
    return { rate: fmtRate(c.data_rate), packets: c.packet_rate.toLocaleString(lang), unit: tn(`pkt_${c.kind}`, c.packet_rate), curve: (w, h) => (history.some((v) => v) ? sparkline(history, { w, h, label: t("dataFromDevice") }) : "") };
  }

  /** What is no warning but worth knowing, as small chips beside the state. */
  _hints(c) {
    if (!c.enabled) return "";
    const m = c[c.kind] || {}, out = [];
    if (c.kind === "enocean" && m.duty_cycle?.ms) out.push(t("eoDutyChip", { p: m.duty_cycle.of_limit.toLocaleString(lang) }));
    if (c.kind === "onewire" && m.missing?.length) out.push(tn("attGone", m.missing.length, { n: m.missing.length }));
    const recording = c.trace !== "off"
      ? html`<span class="chip" title=${t("recording", { m: t(`${c.kind === "modbus" || c.kind === "onewire" ? "trmb" : "tr"}_${c.trace}`) })}>${t("ovRecording")}</span>` : "";
    return html`${out.map((x) => html`<span class="chip">${x}</span>`)}${recording}`;
  }

  /** The state chip, the lines under the name and the address Home Assistant uses. */
  _row(c, running, hasFallbackRow) {
    const [key, cls] = connectionState(c, running);
    const ha = c.addresses?.find((a) => a.target === "ha");
    const url = ha?.reachable ? Object.values(ha.urls)[0] : "";
    const serves = c.kind === "enocean" ? c.enocean?.serves : "";
    // named under the gateway only where the fallback has no row of its own right below
    const fallback = !hasFallbackRow && c.kind === "enocean" && c.fallback && c.enocean?.fallback?.ready && key !== "stOnFallback"
      ? this.state.connections.find((x) => x.id === c.fallback)?.name : "";
    const quiet = (cls === "ok" || key === "stRunningNote") && c.last_data && c.silence_minutes && Date.now() / 1000 - c.last_data >= c.silence_minutes * 60;
    // a fallback that stands by says whose it is in the chip, in any other state in the line below
    const standby = key === "stFbStandby" && !!serves;
    return { key, cls, address: url, quiet, serves, standby,
      label: standby ? t("fbChipServes", { a: serves }) : t(key),
      sub: `${serves && !standby ? `${t("ovFor", { a: serves })} · ` : ""}${this._target(c)}${fallback ? ` · ${t("ovFallback", { b: fallback })}` : ""}` };
  }

  _clientNames(c) {
    return c.clients.map((cl) => ({ short: clientName(cl.address, c.id) || cl.address,
      long: `${cl.address}${clientName(cl.address, c.id) ? ` ${clientName(cl.address, c.id)}` : ""}${cl.since ? ` · ${t("since", { t: fmtSince(cl.since) })}` : ""}` }));
  }

  _webLink(c) {
    const web = webAddress(c);
    return web ? html`<a class="weblink" href=${web} target="_blank" rel="noopener" title=${web} aria-label=${t("webUiOf", { n: c.name })}>${icon("external", 14)}</a>` : "";
  }

  _chip(r, label = r.label) {
    return html`<span class="chip state ${r.cls}" title=${label}><span class="dot"></span><span class="txt">${label}</span></span>`;
  }

  _tableRow(c, s, own, { child, hasFallbackRow }) {
    const r = this._row(c, s.ser2net_running, hasFallbackRow), data = this._data(c), who = this._clientNames(c);
    const below = child && r.standby;
    return html`<tr class="s-${r.cls || "off"} ${c.enabled ? "" : "off"} ${child ? "child" : ""}" @click=${(e) => { if (!e.target.closest("a, button, input, label")) navigate(`#/connection/${c.id}`); }}>
      <th scope="row">${child ? html`<span class="arrow" aria-hidden="true">↳</span>` : ""}
        <span class="who"><a href="#/connection/${c.id}" title=${c.name}>${c.name}</a>${below ? "" : this._chip(r)}<span class="marks">${this._flags(c)}${this._hints(c)}</span></span>
        ${below ? html`<span class="under">${this._chip(r)}</span>` : html`<span class="linerow"><span class="line mono" title=${r.sub}>${r.sub}</span>${this._webLink(c)}</span>`}</th>
      <td>${c.clients.length}<span class="dim"> / ${clientLimit(c)}</span>${who.length ? html`<span class="small one" title=${who.map((w) => w.long).join("\n")}>${who.map((w) => w.short).join(", ")}</span>` : ""}</td>
      <td>${data ? html`<b class="num">${data.packets}</b><span class="dim"> /min</span><span class="small one">${data.unit}</span>` : html`<span class="dim">–</span>`}</td>
      <td>${data ? html`<span class="data"><b>${data.rate}</b>${data.curve(104, 22)}</span>` : html`<span class="dim">–</span>`}</td>
      <td class=${r.quiet ? "quiet" : c.last_data ? "" : "dim"}>${c.last_data ? fmtAgo(c.last_data) : t("never")}</td>
      <td><div class="last">${toggle(c.enabled, t("switchLabel", { name: c.name }), (v) => this._enable(c, v), own || this.busy === c.id)}
        <a class="iconbtn" href="#/edit/${c.id}" aria-label="${c.name}: ${t("edit")}" title=${t("edit")}>${icon("pencil")}</a></div></td>
    </tr>`;
  }

  _listRow(c, s, own, { child, hasFallbackRow }) {
    const r = this._row(c, s.ser2net_running, hasFallbackRow), data = this._data(c), m = c[c.kind] || {};
    const facts = [r.serves ? "" : `:${c.port}`, r.serves && !r.standby ? t("ovFor", { a: r.serves }) : t("ovClientsOf", { n: c.clients.length, m: clientLimit(c) }),
      c.kind === "modbus" && c.enabled && m.answered ? `Ø ${m.time_avg_ms.toLocaleString(lang)} ms` : "",
      c.kind === "serial" && c.last_data ? fmtAgo(c.last_data) : ""].filter(Boolean).join(" · ");
    return html`<li class="s-${r.cls || "off"} ${c.enabled ? "" : "off"} ${child ? "child" : ""}">
      ${child ? html`<span class="arrow" aria-hidden="true">↳</span>` : ""}
      <a class="row-link" href="#/connection/${c.id}">
        <span class="top"><b>${c.name}</b></span>
        <span class="marks">${this._chip(r, r.key === "stRunningNote" ? t("stNoteShort") : r.label)}${this._flags(c)}${this._hints(c)}</span>
        <span class="line ${r.quiet ? "quiet" : ""}">${facts}</span></a>
      <div class="side">${toggle(c.enabled, t("switchLabel", { name: c.name }), (v) => this._enable(c, v), own || this.busy === c.id)}
        ${data ? html`${data.curve(56, 18)}<span>${data.rate}</span><span title=${data.unit}>${data.packets} /min</span>` : ""}
        ${this._webLink(c)}</div>
    </li>`;
  }

  /** One kind: its heading with the grip, then a table or, where there is little room, a list. */
  _group(kind, list, s, own, shownKinds) {
    const test = kind === "test"; // the tests' own group: always last, not to be moved
    const title = test ? t("tcGroup") : t(`group_${kind}`);
    // a fallback listed right below the gateway it stands in for is shown as its child
    const under = (a, b) => !!a && !!b && a.kind === "enocean" && a.fallback === b.id;
    const place = (c, i) => ({ child: under(list[i - 1], c), hasFallbackRow: under(c, list[i + 1]) });
    const rowsOwn = kind === "serial" && own; // the app's own proxies work with an own ser2net.yaml too
    const heading = html`<span class="gtitle">${!test && shownKinds.length > 1 ? html`<span class="grip" role="button" tabindex="0" title=${t("kindMove", { n: title })} aria-label=${t("kindMove", { n: title })}
      @pointerdown=${(e) => this._grab(e, kind)} @keydown=${(e) => this._key(e, kind, shownKinds)}>${GRIP}</span>` : ""}
      <span class="name" role="heading" aria-level="2">${icon(test ? "modbus" : kind, 22)}${title}</span><span class="n">${list.length}</span></span>`;
    return html`<div class="grp ${this.moving === kind ? "moving" : ""}" data-kind=${kind}>
      <section class="card wide" aria-label=${title}><table><colgroup><col style="width:40%"><col style="width:12%"><col style="width:12%"><col><col style="width:13%"><col style="width:120px"></colgroup>
        <thead><tr><th scope="col">${heading}</th><th scope="col">${t("tileClients")}</th><th scope="col">${t("ovPackets")}</th><th scope="col">${t("ovData")}</th><th scope="col">${t("tileLast")}</th><th scope="col" style="text-align:right">${t("ovActive")}</th></tr></thead>
        <tbody>${list.map((c, i) => this._tableRow(c, s, rowsOwn, place(c, i)))}</tbody></table></section>
      <div class="narrow">${heading}<section class="card list" aria-label=${title}><ul>${list.map((c, i) => this._listRow(c, s, rowsOwn, place(c, i)))}</ul></section></div>
    </div>`;
  }

  render() {
    const s = this.state;
    const own = s.source === "custom";
    const all = s.connections;
    const kinds = this._kinds(); // in the order set for the panel
    const real = all.filter((c) => !c.test), tests = all.length - real.length;
    const counts = Object.fromEntries(KINDS.map((k) => [k, real.filter((c) => c.kind === k).length]));
    const isBad = (c) => !c.test && connectionState(c, s.ser2net_running)[1] === "bad";
    const problems = all.filter(isBad).length;
    const notes = real.filter((c) => isNote(c, s.ser2net_running)).length;
    const filter = this.filter === "problems" ? (problems ? "problems" : "all") : this.filter === "notes" ? (notes ? "notes" : "all")
      : this.filter === "test" ? (tests ? "test" : "all") : this.filter !== "all" && counts[this.filter] ? this.filter : "all";
    const shown = filter === "all" ? all : filter === "problems" ? all.filter(isBad)
      : filter === "notes" ? real.filter((c) => isNote(c, s.ser2net_running)) : filter === "test" ? all.filter((c) => c.test) : real.filter((c) => c.kind === filter);
    // a gateway and its fallback (both shown) belong together
    const fallbacks = new Map(all.filter((c) => c.kind === "enocean" && c.fallback).map((c) => [c.fallback, c.id]));
    const paired = new Set(shown.filter((c) => c.fallback && fallbacks.get(c.fallback) === c.id && shown.some((x) => x.id === c.fallback)).map((c) => c.id));
    // a row stays where it is when a problem comes or goes, or when it is switched off or on
    const sorted = inOrder(shown, kinds, paired, lang);
    // the fallback right after the gateway it stands in for
    const list = sorted.filter((c) => !fallbacks.has(c.id) || !paired.has(fallbacks.get(c.id)))
      .flatMap((c) => [c, ...sorted.filter((x) => x.id === c.fallback && paired.has(c.id))]);
    const shownKinds = kinds.filter((k) => list.some((c) => !c.test && c.kind === k));
    const shownTests = list.filter((c) => c.test);
    const active = all.filter((c) => c.enabled).length;
    const clients = all.reduce((n, c) => n + c.clients.length, 0);
    const errors = all.reduce((n, c) => n + (c.line_errors ? Object.values(c.line_errors).reduce((a, b) => a + b, 0) : 0), 0);
    const brokenNote = changeNote(this, s);
    const brokerNote = mqttNote(this, s);
    const pill = (key, label, cls = "") => html`<button class=${cls} aria-pressed=${filter === key ? "true" : "false"} @click=${() => this._filter(key)}>${label}</button>`;
    return html`<div class="page">
      <div class="head">
        <div><h1>${t("connectionsTitle")}</h1>${all.length ? html`<p class="sub">${active === all.length ? t("ovActiveAll", { n: active }) : t("ovActiveOf", { a: active, n: all.length })} · ${tn("ovClients", clients, { n: clients })}${errors ? ` · ${t("lineErrors", { n: errors })}` : ""} · ${t("ovReach", { r: reach(s) })} ·
          <a href="#/settings/net" aria-label=${t("ovReachChange")} @click=${(e) => { e.preventDefault(); navigate("#/settings/net"); setTimeout(() => window.scrollTo(0, 0)); }}>${t("changeBtn")}</a></p>` : ""}</div>
        <h1 class="title-phone">${t("connectionsTitle")}</h1>
        <div style="display:flex;flex-wrap:wrap;gap:8px">
          ${all.length ? html`<button class="btn btn-s imp" aria-label=${t("srcImport")} title=${t("srcImport")} @click=${this._openImport}>${icon("upload")}<span>${t("srcImport")}</span></button>` : ""}
          <a class="btn btn-p add" href="#/edit/new" aria-label=${t("addConnection")}>${icon("plus")}<span>${t("addConnection")}</span></a>
        </div>
      </div>
      ${own ? html`<div class="note info">
        <b>${t("customActive")}</b> · ${t("customActiveText")}
        ${s.custom_ports.map((p) => html` <span class="chip">${p.alias} · ${p.clients.length}</span>`)}
        · <a href="#/settings/src">${t("toSettings")}</a></div>` : ""}
      ${brokenNote}
      ${brokerNote}
      ${this._attentionCard(s)}
      ${KINDS.filter((k) => counts[k]).length > 1 || problems || notes || tests ? html`<div class="filters" role="group" aria-label=${t("filterLabel")}>
        ${pill("all", t("filterAll", { n: all.length }))}
        ${problems ? pill("problems", t("filterProblems", { n: problems }), "warn") : ""}
        ${notes ? pill("notes", t("filterNotes", { n: notes }), "warn") : ""}
        ${kinds.filter((k) => counts[k]).map((k) => pill(k, html`${icon(k, 16)}${t(`filter_${k}`, { n: counts[k] })}`))}
        ${tests ? pill("test", t("tcFilter", { n: tests })) : ""}
      </div>` : ""}
      ${list.length ? [...shownKinds.map((k) => this._group(k, list.filter((c) => !c.test && c.kind === k), s, own, shownKinds)),
        shownTests.length ? this._group("test", shownTests, s, own, shownKinds) : ""] : html`
        <section class="card empty"><h2>${t("emptyTitle")}</h2><p class="hint" style="font-size: calc(14px * var(--fs, 1))">${t("emptyText")}</p>
          <div style="display:flex;flex-wrap:wrap;gap:8px;justify-content:center">
            <button class="btn btn-s" @click=${this._openImport}>${icon("upload")}${t("emptyImport")}</button>
            <a class="btn btn-p" href="#/edit/new">${icon("plus")}${t("addConnection")}</a></div></section>`}</div>`;
  }
}
