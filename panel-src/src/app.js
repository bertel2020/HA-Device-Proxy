// The page frame: header with the sections, the router (#/…), and the app state every page reads.
// The state is polled every 2 s while the page is visible; events since the last seen one come with it.
import { LitElement, css, html } from "lit";
import { api } from "./api.js";
import { lang, setClientNames, setLang, t } from "./i18n.js";
import { base, tokens } from "./styles.js";
import { applyTheme } from "./theme.js";
import { confirmDialog, clearOf, connectionState, focused, icon, logo, recordRates, sk, skeleton, trapTab } from "./ui.js";

/** Answers every open question (dp-confirm, also in a page of a page) with "no". */
function closeQuestions(root) {
  for (const el of root.querySelectorAll("*")) {
    if (el.shadowRoot) closeQuestions(el.shadowRoot);
    if (el.localName === "dp-confirm") el._done(false);
  }
}

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 10000;
const EVENTS_KEPT = 1500;

export class DeviceProxyApp extends LitElement {
  static properties = {
    state: { state: true },
    events: { state: true },
    route: { state: true },
    offline: { state: true },
    toast: { state: true },
    importOpen: { state: true }, traceAdd: { state: true },
    searchOpen: { state: true },
    haMenu: { state: true }, // narrow inside Home Assistant: its bar is hidden, the menu button is ours
  };

  static styles = [tokens, base, css`
    :host { display: block; min-height: 100vh; background: var(--bg); }
    header { box-shadow: var(--lift-1); position: sticky; top: 0; z-index: 5; background: color-mix(in srgb, var(--surface) 88%, transparent); backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px); border-bottom: 1px solid var(--line); }
    .bar { max-width: var(--page-max); margin: 0 auto; padding: 0 24px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0 24px; }
    .menubtn { margin-left: -8px; color: var(--text); }
    .brand { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; padding: 10px 0; min-height: 60px; min-width: 0; flex: 1 1 0; }
    .ident { display: flex; align-items: center; gap: 12px; min-width: 0; max-width: 100%; }
    /* the title gives way first: its chips wrap under the name, so the tabs stay on the row */
    .brand .name { flex: none; }
    /* one line under the name: what runs, and the version; ser2net's version in the tooltip. The problems count stands at the tab. */
    .status { display: flex; align-items: center; gap: 6px; font-size: calc(13px * var(--fs, 1)); white-space: nowrap; }
    .status.ok { color: var(--ok); } .status.bad { color: var(--bad); }
    .status .ver { color: var(--muted); }
    .brand .name { display: flex; flex-direction: column; }
    .brand b { font-size: calc(18px * var(--fs, 1)); display: block; line-height: 1.2; white-space: nowrap; }
    /* the sections as tabs with a line under the chosen one, as in fritzbox-network */
    nav { flex: none; display: flex; gap: 4px; align-self: stretch; max-width: 100%; overflow-x: auto; scrollbar-width: none; }
    nav a { display: inline-flex; align-items: center; gap: 8px; min-height: 56px; padding: 0 14px; font-weight: 500; color: var(--muted); text-decoration: none; white-space: nowrap;
      border-bottom: 2px solid transparent; margin-bottom: -1px; transition: color .15s, border-color .15s; }
    nav a:hover { color: var(--text); }
    nav a:focus-visible { outline-offset: -3px; } /* the row clips what stands outside a tab */
    nav a[aria-current="page"] { color: var(--accent-hover); border-bottom-color: var(--accent); }
    nav a svg { opacity: .85; }
    nav .count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--warn-soft); color: var(--warn);
      font-size: max(10.5px, calc(11px * var(--fs, 1))); font-weight: 600; line-height: 1; }
    .iconbtn { display: inline-grid; place-items: center; width: 40px; height: 40px; border-radius: 50%; border: none; background: none; color: var(--muted); cursor: pointer; padding: 0; }
    .iconbtn:hover, .iconbtn[aria-expanded="true"], .iconbtn[aria-current="page"] { background: var(--accent-soft); color: var(--accent-hover); }
    /* search and settings at the right end of the header, as in fritzbox-network */
    .header-end { flex: none; display: flex; align-items: center; gap: 4px; margin-right: -8px; }
    .header-end svg { display: block; width: 24px; height: 24px; }
    /* beside the tabs the icons follow as closely as each other, not at the bar's gap */
    @media (min-width: 961px) { .header-end { margin-left: -20px; } }
    @media (max-width: 600px), (pointer: coarse) {
      .header-end .iconbtn { width: 44px; height: 44px; }
      .header-end svg { width: 20px; height: 20px; }
    }
    /* wide screens: lists and detail pages use up to 1600 px (three columns), forms stay readable */
    :host { --page-max: 1600px; }
    main { max-width: var(--page-max); margin: 0 auto; padding: 24px 24px 56px; }
    main > dp-edit, main > dp-settings { display: block; max-width: 1152px; }
    .offline { max-width: var(--page-max); margin: 12px auto 0; padding: 0 24px; }
    .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: var(--text); color: var(--surface);
      padding: 12px 18px; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,.25); width: max-content; max-width: min(560px, calc(100vw - 32px)); box-sizing: border-box; z-index: 10; }
    /* the sections need about 900 px beside the title; below that the tabs get a row of their own */
    @media (max-width: 960px) { nav { order: 3; flex: 1 1 100%; } nav a { min-height: 44px; } }
    @media (max-width: 600px) {
      :host { --nav-b: calc(60px + env(safe-area-inset-bottom, 0px)); }
      /* a backdrop-filter would hold the fixed bar inside the header */
      header { backdrop-filter: none; -webkit-backdrop-filter: none; background: var(--surface); }
      .bar, main, .offline { padding-left: 16px; padding-right: 16px; }
      /* the chips wrap under the name */
      .bar { flex-wrap: nowrap; gap: 0 8px; }
      /* the buttons at the right take their room: the name gives way and the status line is cut short */
      .brand .name { flex: 0 1 auto; min-width: 0; overflow: hidden; }
      .brand b, .status .what { overflow: hidden; text-overflow: ellipsis; }
      .status .dot, .status .ver { flex: none; }
      .status .what { min-width: 0; }
      main { padding-bottom: calc(var(--nav-b) + 32px); }
      nav { position: fixed; left: 0; right: 0; bottom: 0; z-index: 6; gap: 2px; padding: 4px 4px max(4px, env(safe-area-inset-bottom, 0px)); overflow: visible;
        order: 0; background: var(--surface); border-top: 1px solid var(--line); }
      nav a { position: relative; flex: 1 1 auto; min-width: 0; flex-direction: column; justify-content: center; gap: 2px; min-height: 52px; height: 52px; padding: 4px 2px;
        border-radius: 14px; border-bottom: none; margin-bottom: 0; font-size: max(10.5px, calc(11px * var(--fs, 1))); }
      nav a span.nl { max-width: 100%; overflow: hidden; text-overflow: ellipsis; }
      nav a[aria-current="page"] { background: var(--accent-soft); }
      nav a svg { width: 22px; height: 22px; opacity: 1; }
      nav .count { position: absolute; top: 4px; left: calc(50% + 6px); min-width: 16px; height: 16px; padding: 0 4px; font-size: 10px; box-shadow: 0 0 0 2px var(--surface); }
      .toast { bottom: calc(var(--nav-b) + 16px); }
    }
    /* very narrow: the version stays in the tooltip */
    @media (max-width: 420px) {
      .status .ver { display: none; }
      /* less air, so that the app's name stays whole beside the menu button */
      .bar { padding: 0 12px; gap: 0 4px; }
      .ident { gap: 8px; }
      .header-end { gap: 0; }
    }
  `];

  constructor() {
    super();
    this.state = null;
    this.events = [];
    this.offline = false;
    this.toast = "";
    this._seq = 0;
    this.importOpen = false;
    this.searchOpen = false;
    this._onKey = (e) => this._searchKey(e);
    this.route = this._parse();
    this._hash = location.hash;
    this._onHash = () => {
      this.searchOpen = false;
      // a question asked on the page left (delete these files? start the detection?) goes with it
      if (!this._asking) closeQuestions(this.renderRoot);
      this._leave();
    };
  }

  /** #/trace/<id> was the live view of a connection: it is that connection's tab now. An unknown
   *  id shows the recordings. */
  willUpdate() {
    const { page, id, search } = this.route;
    if (!this.state || !id) return;
    const known = () => this.state.connections.some((c) => c.id === id);
    let to = "";
    if (page === "trace" && !search) to = known() ? `#/connection/${id}/live` : "#/trace";
    // #/edit/<id> is the connection's "Settings" tab, #/edit/<id>/fallback with that section open
    else if (page === "edit" && id !== "new") to = known() ? `#/connection/${id}/settings${search ? `/${search}` : ""}` : "#/edit/new";
    if (!to) return;
    history.replaceState(null, "", to);
    this._hash = location.hash;
    this.route = this._parse();
  }

  /** Going to another page: a form with unsaved changes asks first. */
  async _leave() {
    if (this._asking) {  // asked again meanwhile: the form stays, the answer goes to the newest address
      if (location.hash !== this._hash) {
        this._target = location.hash;
        history.replaceState(null, "", this._hash || "#/");
      }
      return;
    }
    const page = this.renderRoot?.querySelector("main > *");
    // a link within the page shown keeps its form (a connection's tabs): nothing to ask
    if (location.hash !== this._hash && !page?._keeps?.(location.hash) && page?._dirty?.()) {
      this._target = location.hash;
      history.replaceState(null, "", this._hash || "#/");  // stay on the form while asking
      this._asking = true;
      const leave = await confirmDialog(page, t(page.discardText || "discardConfirm"), t("discard"));
      this._asking = false;
      if (!leave) return;
      page.discard?.();
      history.replaceState(null, "", this._target);
    }
    this._hash = location.hash;
    this.importOpen = false;  // a dialog over the page left goes with it (#/import opens it again)
    this.route = this._parse();
    window.scrollTo(0, 0);
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("hashchange", this._onHash);
    window.addEventListener("keydown", this._onKey);
    this.addEventListener("dp-refresh", () => this.refresh());
    // a tab of the connection page changed the address in place: the route follows, the page stays where it is
    this.addEventListener("dp-tab", () => { this._hash = location.hash; this.route = this._parse(); });
    this.addEventListener("dp-toast", (e) => this.showToast(e.detail));
    // after what was focused went away with its page (a deleted connection)
    this.addEventListener("dp-focus-page", () => this.renderRoot.querySelector("main").focus({ preventScroll: true }));
    this.addEventListener("dp-import-open", () => { this.importOpen = true; });
    this.addEventListener("dp-import-close", () => { this.importOpen = false; });
    this.addEventListener("dp-trace-add-open", (e) => { this.traceAdd = { file: e.detail?.file }; });
    this.addEventListener("dp-trace-add-close", () => { this.traceAdd = null; });
    this.addEventListener("dp-palette-close", () => { this.searchOpen = false; });
    this.addEventListener("dp-lang", (e) => { setLang(e.detail); document.documentElement.lang = e.detail; this.requestUpdate(); this._relayLang(); });
    document.documentElement.lang = lang;
    this._haSubscribe();
    this._loadHistory();
    this.refresh();
    this._onVisible = () => { if (!document.hidden) { applyTheme(); this.refresh(); } };
    document.addEventListener("visibilitychange", this._onVisible);
    applyTheme();
    // a tick while the last request still runs is left out
    this._timer = setInterval(() => { if (!document.hidden && !this._polling) { applyTheme(); this.refresh(); } }, POLL_MS);
  }

  /** Inside Home Assistant on a phone: HA's own bar with the menu button and the app's name is
   *  hidden (its kiosk mode, only while narrow, else the sidebar would stay closed on a desktop);
   *  our header gets the menu button instead and saves the height of that bar. HA versions
   *  without these messages ignore them and keep their bar. */
  _haSubscribe() {
    if (window.parent === window) return;
    this._onHaMessage = (e) => {
      if (e.source !== window.parent || e.data?.type !== "home-assistant/properties") return;
      const narrow = !!e.data.narrow;
      if (narrow === !!this.haMenu) return;
      this.haMenu = narrow;
      window.parent.postMessage({ type: "home-assistant/unsubscribe-properties" }, "*");
      window.parent.postMessage({ type: "home-assistant/subscribe-properties", kioskMode: narrow }, "*");
    };
    window.addEventListener("message", this._onHaMessage);
    window.parent.postMessage({ type: "home-assistant/subscribe-properties" }, "*");
  }

  _haMenuToggle() { window.parent.postMessage({ type: "home-assistant/toggle-menu" }, "*"); }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("hashchange", this._onHash);
    window.removeEventListener("keydown", this._onKey);
    document.removeEventListener("visibilitychange", this._onVisible);
    clearInterval(this._timer);
    if (this._onHaMessage) {
      window.removeEventListener("message", this._onHaMessage);
      window.parent.postMessage({ type: "home-assistant/unsubscribe-properties" }, "*");
    }
  }

  /** ⌘K or Ctrl K opens and closes the search. */
  _searchKey(e) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "k") return;
    e.preventDefault();
    if (e.repeat) return;
    if (this.searchOpen) this.searchOpen = false;
    else this._openSearch();
  }

  /** Not over another dialog: the import, a question (dp-confirm) or any other modal one. */
  _openSearch() {
    const modal = (root) => [...root.querySelectorAll("*")].some((el) => el.localName === "dp-confirm"
      || el.getAttribute("aria-modal") === "true" || (el.shadowRoot && modal(el.shadowRoot)));
    if (this.state && !this.importOpen && !this._asking && !modal(this.renderRoot)) this.searchOpen = true;
  }

  _relayLang() {
    this.renderRoot.querySelectorAll("main > *").forEach((el) => el.requestUpdate && el.requestUpdate());
  }

  _parse() {
    const parts = (location.hash.replace(/^#\/?/, "") || "connections").split("/");
    if (parts[0] === "import") {  // the old page address: the dialog over the connections
      this.importOpen = true;
      history.replaceState(null, "", "#/connections");
      return { page: "connections", id: "" };
    }
    let search = parts[2] || "";
    try { search = decodeURIComponent(search); } catch { /* a cut or typed address: as it is */ }
    return { page: parts[0], id: parts[1] || "", search, sub: parts[3] || "" };
  }

  async _loadHistory() {
    try {
      const history = await api("api/history?limit=300");
      const known = new Set(this.events.map((e) => e.id));
      this.events = [...history.reverse().filter((e) => !known.has(e.id)), ...this.events];
    } catch { /* the live events still come */ }
  }

  /** One status request at a time, so an older answer never overwrites a newer one; a refresh
   *  asked for meanwhile (after a save) follows it. */
  async refresh() {
    if (this._polling) { this._again = true; return; }
    this._polling = true;
    try { await this._poll(); } finally { this._polling = false; }
    if (this._again) { this._again = false; this.refresh(); }
  }

  async _poll() {
    try {
      const opts = { timeout: POLL_TIMEOUT_MS };
      const [state, events] = await Promise.all([api("api/state", opts), api(`api/events?after=${this._seq}`, opts)]);
      recordRates(state.connections);
      if (this._boot && state.boot !== this._boot) {  // the app restarted: its numbers start over
        this._seq = 0;
        this.events = [];
        this._loadHistory();
      }
      this._boot = state.boot;
      setClientNames(state.settings.client_names, state.lan_ip, state.settings.connection_client_names);
      this.state = state;
      if (events.length) {
        this._seq = events[events.length - 1].seq;
        const byId = new Map(this.events.map((e, i) => [e.id ?? `s${e.seq}`, i]));
        const list = [...this.events];
        for (const e of events) {
          const key = e.id ?? `s${e.seq}`;
          // a repeat only counts on: the row stays as it was written, as in the history
          if (byId.has(key)) { const old = list[byId.get(key)]; list[byId.get(key)] = { ...old, count: Math.max(old.count, e.count), last_ts: Math.max(old.last_ts, e.ts), seq: e.seq }; }
          else { byId.set(key, list.length); list.push(e); }
        }
        this.events = list.slice(-EVENTS_KEPT);
      }
      this.offline = false;
    } catch {
      this.offline = true;
    }
  }

  showToast(text) {
    this.toast = text;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => { this.toast = ""; }, 4500);
  }

  /** Once the toast is drawn: above a save bar or a form's buttons, also in a page of a page. */
  async updated(changed) {
    if (!changed.has("toast") || !this.toast) return;
    const bar = (root) => {
      for (const el of root.querySelectorAll("*")) {
        if (el.matches(".actions, .savebar") && getComputedStyle(el).position === "sticky") return el;
        const inside = el.shadowRoot && bar(el.shadowRoot);
        if (inside) return inside;
      }
      return null;
    };
    await new Promise(requestAnimationFrame); // the page draws what came with the toast
    const above = clearOf(bar(this.renderRoot)?.getBoundingClientRect(), window.innerHeight);
    const toast = this.renderRoot.querySelector(".toast");
    if (toast) toast.style.bottom = above === null ? "" : `${above}px`;
  }

  _page() {
    const { page, id } = this.route;
    const s = this.state, ev = this.events;
    if (!s) {  // the first state is on its way: the page's shape, with the title where it needs no data
      const titles = { connections: "connectionsTitle", events: "eventsTitle", trace: "traceTitle", settings: "settingsTitle" };
      const key = ["connection", "edit", "events", "trace", "settings"].includes(page) ? page : "connections";
      return skeleton(key, titles[key] ? t(titles[key]) : "");
    }
    switch (page) {
      case "connection": return html`<dp-detail .state=${s} .events=${ev} .connectionId=${id} .tab=${this.route.search} .sub=${this.route.sub}></dp-detail>`;
      case "edit": return html`<dp-edit .state=${s} .connectionId=${id}></dp-edit>`;
      case "events": return html`<dp-events .state=${s} .events=${ev} .preset=${id} .search=${this.route.search}></dp-events>`;
      case "trace": return this.route.search  // #/trace/<connection or "-">/<file>: one recording
        ? html`<dp-tracefile .state=${s} .connectionId=${id} .file=${this.route.search}></dp-tracefile>`
        : html`<dp-trace .state=${s}></dp-trace>`;
      case "settings": return html`<dp-settings .state=${s} .section=${id}></dp-settings>`;
      default: return html`<dp-connections .state=${s}></dp-connections>`;
    }
  }

  render() {
    const s = this.state;
    const page = this.route.page;
    const section = ["connection", "edit"].includes(page) ? "connections" : page;
    const tab = (key, label, symbol, count = 0) => html`<a href="#/${key}" aria-current=${section === key ? "page" : "false"}>${icon(symbol, 16)}<span
      class="nl">${t(label)}</span>${count ? html`<span class="count" aria-label=${t("problems", { n: count })}>${count}</span>` : ""}</a>`;
    const running = s && s.ser2net_running;
    // the line says "Running"; only a stopped ser2net that serial connections need (or the own
    // ser2net.yaml) is named, problems of single connections count at the tab
    const serial = s && (s.source === "custom" || s.connections.some((c) => c.kind === "serial"));
    const problems = s ? s.connections.filter((c) => !c.test && connectionState(c, running)[1] === "bad").length : 0;
    return html`
      <header><div class="bar">
        <div class="brand"><div class="ident">${this.haMenu ? html`<button class="iconbtn menubtn" aria-label=${t("haMenu")} title=${t("haMenu")} @click=${this._haMenuToggle}>${icon("menu", 22)}</button>` : ""}${logo()}<div class="name"><b>${t("appTitle")}</b>
          ${s ? html`<span class="status ${serial && !running ? "bad" : "ok"}" title=${`App ${s.version}${serial ? ` · ser2net ${s.ser2net_version || "?"}` : ""}`}><span
            class="dot"></span><span class="what">${t(serial && !running ? "notRunning" : "appRunning")}</span><span class="ver">· App ${s.version}</span></span>` : html`<span style="margin-top:5px">${sk("130px", 9)}</span>`}</div></div>
          ${s && s.capture ? html`<a class="chip info" href="#/connection/${s.capture.connection}/tools" style="text-decoration:none"><span class="dot"></span>${t("captureChip", { n: s.capture.name })}</a>` : ""}
        </div>

        <nav aria-label=${t("navMain")}>
          ${tab("connections", "navConnections", "plug", problems)}${tab("events", "navEvents", "list")}${tab("trace", "navTrace", "pulse")}
        </nav>
        <div class="header-end">
          <button type="button" class="iconbtn find" title=${t("palOpen")} aria-label=${t("palOpen")} aria-haspopup="dialog" aria-expanded=${this.searchOpen ? "true" : "false"}
            aria-keyshortcuts="Meta+K Control+K" @click=${this._openSearch}>${icon("search", 24)}</button>
          <a class="iconbtn gear" href="#/settings" title=${t("navSettings")} aria-label=${t("navSettings")} aria-current=${section === "settings" ? "page" : "false"}>${icon("gear", 24)}</a>
        </div>
      </div></header>
      ${this.offline ? html`<div class="offline"><div class="note warn" role="status">${t("connectionLost")}</div></div>` : ""}
      <main tabindex="-1">${this._page()}</main>
      ${this.importOpen && s ? html`<dp-import .state=${s}></dp-import>` : ""}
      ${this.traceAdd && s ? html`<dp-trace-add .state=${s} .start=${this.traceAdd.file}></dp-trace-add>` : ""}
      ${this.searchOpen && s ? html`<dp-palette .state=${s}></dp-palette>` : ""}
      ${this.toast ? html`<div class="toast" role="status">${this.toast}</div>` : ""}`;
  }
}

/** Base for the pages: shared styles and helpers to talk to the frame. */
export class Page extends LitElement {
  static styles = [tokens, base, css`:host { display: block; } .head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 16px; margin-bottom: 20px; }`];

  refresh() { this.dispatchEvent(new CustomEvent("dp-refresh", { bubbles: true, composed: true })); }

  toast(text) { this.dispatchEvent(new CustomEvent("dp-toast", { detail: text, bubbles: true, composed: true })); }

  connection(id) { return this.state?.connections.find((c) => c.id === id); }
}

export class DeviceProxyConfirm extends LitElement {
  // choice: a check box below the field, { label, checked, texts: [unchecked, checked] }: the
  // field shows the text that belongs to it, the answer is { text, checked }
  static properties = { message: {}, confirmLabel: {}, text: {}, hintText: {}, choice: { attribute: false },
    heading: {}, danger: {}, option: { attribute: false }, needsOption: { attribute: false }, ticked: { state: true } };

  static styles = [tokens, base, css`
    .back { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: center; justify-content: center; z-index: 20; padding: 16px; }
    .box { background: var(--surface); border-radius: 16px; padding: 24px; max-width: 440px; width: 100%; display: flex; flex-direction: column; gap: 20px; }
    .actions { display: flex; justify-content: flex-end; gap: 8px; }
    .btn-bad { background: var(--bad); color: var(--on-bad); }
  `];

  firstUpdated() {
    this._before = focused();  // gets the focus back when the dialog closes
    // the text to type, else Cancel: never a box that widens what is deleted
    (this.renderRoot.querySelector("input.inp") || this.renderRoot.querySelector(".btn-g")).focus();
  }

  _answer() {
    const text = this.renderRoot.querySelector("input.inp").value;
    return this.choice ? { text, checked: this.choice.checked } : text;
  }

  _choose(checked) {
    const field = this.renderRoot.querySelector("input.inp");
    // what was typed stays; an unchanged field follows the box
    if (field.value === this.choice.texts[this.choice.checked ? 1 : 0]) field.value = this.choice.texts[checked ? 1 : 0];
    this.choice = { ...this.choice, checked };
  }

  _done(value) {
    this._before?.focus?.();
    this.dispatchEvent(new CustomEvent("done", { detail: value }));
  }

  render() {
    return html`<div class="back" @keydown=${(e) => { if (e.key === "Escape") this._done(false); else trapTab(e, this.renderRoot.querySelector(".box")); }}>
      <div class="box" role="alertdialog" aria-modal="true" aria-label=${this.heading || t("confirm")}>
        ${this.heading ? html`<h2 style="margin:0;font-size: calc(17px * var(--fs, 1))">${this.heading}</h2>` : ""}
        <p style="white-space:pre-line">${this.message}</p>
        ${this.option ? html`<label class="chk"><input type="checkbox" class="opt" @change=${(e) => { this.ticked = e.target.checked; }}><span>${this.option}</span></label>` : ""}
        ${this.text === undefined ? "" : html`<input class="inp" maxlength="40" aria-label=${this.message} .value=${this.text} placeholder=${this.hintText || ""}
          @keydown=${(e) => { if (e.key === "Enter") this._done(this._answer()); }}>`}
        ${this.choice ? html`<label class="chk"><input type="checkbox" .checked=${this.choice.checked} @change=${(e) => this._choose(e.target.checked)}><span>${this.choice.label}</span></label>` : ""}
        <div class="actions"><button class="btn btn-g" @click=${() => this._done(false)}>${t("cancel")}</button>
          <button class="btn ${this.danger ? "btn-bad" : "btn-p"}" ?disabled=${!!this.option && this.needsOption && !this.ticked} @click=${() => this._done(this.option ? { option: this.renderRoot.querySelector(".opt").checked } : this.text === undefined ? true : this._answer())}>${this.confirmLabel}</button></div>
      </div></div>`;
  }
}
