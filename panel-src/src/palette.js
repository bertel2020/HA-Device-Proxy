// The panel search: a window over any page with connections, the devices behind them, pages and
// actions. It opens things only. What it offers and how a query finds it: palette-entries.js.
import { LitElement, css, html } from "lit";
import { api } from "./api.js";
import { t } from "./i18n.js";
import { names } from "./onewire.js";
import { keyOf, paletteEntries, searchPalette } from "./palette-entries.js";
import { MENU } from "./pages/settings.js";
import { base, tokens } from "./styles.js";
import { focused, icon, trapTab } from "./ui.js";

export class PanelSearch extends LitElement {
  static properties = {
    state: { attribute: false },
    query: { state: true },
    senders: { state: true }, // {connection id: the EnOcean senders heard}, as the answers come
    sel: { state: true }, // the key of the chosen entry, so that late senders do not move the choice
  };

  static styles = [tokens, base, css`
    .back { position: fixed; inset: 0; z-index: 15; display: flex; justify-content: center; align-items: flex-start; padding: 10vh 16px 16px;
      background: color-mix(in srgb, var(--code-bg) 55%, transparent); }
    .box { display: flex; flex-direction: column; width: 100%; max-width: 600px; max-height: min(560px, 80vh); overflow: hidden;
      background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); }
    .field { display: flex; align-items: center; gap: 12px; padding: 0 16px; min-height: 58px; border-bottom: 1px solid var(--line); color: var(--muted); flex: none; }
    .field svg { flex: none; }
    input { flex: 1; min-width: 0; border: 0; background: none; font: inherit; font-size: max(16px, calc(16px * var(--fs, 1))); color: var(--text); padding: 12px 0; outline: none; text-overflow: ellipsis; }
    input::placeholder { color: var(--muted); }
    input:focus-visible { outline: none; } /* the line under the field shows the focus */
    .field:focus-within { box-shadow: inset 0 -2px 0 var(--accent); }
    kbd { font-family: inherit; font-size: max(10.5px, calc(11px * var(--fs, 1))); line-height: 1; padding: 4px 6px; border: 1px solid var(--line); border-radius: 6px;
      background: var(--surface-2); color: var(--muted); white-space: nowrap; }
    .shut { display: none; }
    .list { overflow-y: auto; overscroll-behavior: contain; padding: 6px 8px 8px; min-height: 0; }
    .list:empty { display: none; }
    .group .label { display: block; padding: 10px 8px 4px; }
    .opt { display: flex; align-items: center; gap: 12px; min-height: 48px; padding: 6px 8px; border-radius: var(--control-radius); cursor: pointer; scroll-margin: 8px; }
    .opt[aria-selected="true"] { background: var(--accent-soft); }
    .ic { display: grid; place-items: center; width: 32px; height: 32px; flex: none; border-radius: 8px; background: var(--neutral-soft); color: var(--neutral); }
    .opt[aria-selected="true"] .ic { background: var(--accent); color: var(--on-accent); }
    .words { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
    .words span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .words .hint { font-size: max(10.5px, calc(12px * var(--fs, 1))); }
    .none { padding: 24px 16px; color: var(--muted); text-align: center; overflow-wrap: anywhere; }
    .keys { display: flex; flex-wrap: wrap; gap: 6px 16px; padding: 10px 16px; border-top: 1px solid var(--line); flex: none;
      color: var(--muted); font-size: max(10.5px, calc(12px * var(--fs, 1))); }
    .keys span { display: inline-flex; align-items: center; gap: 6px; }
    @media (max-width: 600px) {
      .back { padding: 0; }
      .box { max-width: none; max-height: 85vh; max-height: 85dvh; border-width: 0 0 1px; border-radius: 0 0 var(--radius) var(--radius); }
      .field { padding-right: 8px; }
      .field kbd, .keys { display: none; }
      .shut { display: inline-grid; place-items: center; width: 44px; height: 44px; flex: none; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; padding: 0; }
    }
  `];

  constructor() {
    super();
    this.query = "";
    this.senders = {};
    this.sel = "";
    this._hits = [];
  }

  connectedCallback() {
    super.connectedCallback();
    this._before = focused(); // gets the focus back when the search closes
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._before?.focus?.();
  }

  firstUpdated() {
    this.renderRoot.querySelector("input").focus();
    for (const c of this.state.connections.filter((c) => c.kind === "enocean")) this._loadSenders(c.id);
  }

  async _loadSenders(id) {
    try {
      const rows = await api(`api/tools/${id}/enocean/senders`, { timeout: 10000 });
      this.senders = { ...this.senders, [id]: rows };
    } catch { /* the rest of the search works without them */ }
  }

  willUpdate() {
    const s = this.state;
    const pages = [
      ...["Connections", "Events", "Trace"].map((p) => ({ title: t(`nav${p}`), href: `#/${p.toLowerCase()}` })),
      ...MENU.flatMap(([, list]) => list.map(([id, key]) => ({ title: `${t("settingsTitle")} › ${t(key)}`, href: `#/settings/${id}` }))),
    ];
    const entries = paletteEntries({ connections: s.connections, senders: this.senders, names: { onewire: names(s.settings.onewire_names) }, pages, t });
    this._groups = searchPalette(this.query, entries, 6, this.sel);
    this._hits = this._groups.flatMap((g) => g.items);
    if (!this._hits.some((e) => keyOf(e) === this.sel)) this.sel = this._hits.length ? keyOf(this._hits[0]) : "";
  }

  updated(changed) {
    if (changed.has("sel")) this.renderRoot.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }

  _close() { this.dispatchEvent(new CustomEvent("dp-palette-close", { bubbles: true, composed: true })); }

  _open(e) {
    // while still in the page, so that the frame gets the event
    if (e.act === "import") this.dispatchEvent(new CustomEvent("dp-import-open", { bubbles: true, composed: true }));
    if (e.act === "add-trace") this.dispatchEvent(new CustomEvent("dp-trace-add-open", { bubbles: true, composed: true }));
    this._close();
    if (e.href) location.hash = e.href; // the frame asks first when a form has unsaved changes
  }

  _keys(e) {
    if (e.isComposing) return;
    const n = this._hits.length;
    const at = this._hits.findIndex((h) => keyOf(h) === this.sel);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (n) this.sel = keyOf(this._hits[(at + (e.key === "ArrowDown" ? 1 : -1) + n) % n]);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (at >= 0) this._open(this._hits[at]);
    } else if (e.key === "Tab") {
      e.preventDefault();
      e.stopPropagation(); // else trapTab moves the focus from the field to the close button
      const groups = this._groups, g = groups.findIndex((x) => x.items.includes(this._hits[at]));
      if (g >= 0) this.sel = keyOf(groups[(g + (e.shiftKey ? -1 : 1) + groups.length) % groups.length].items[0]);
    }
  }

  render() {
    let i = 0;
    let active = "";
    const option = (e) => {
      const id = `opt-${i++}`, on = keyOf(e) === this.sel;
      if (on) active = id;
      return html`<div class="opt" role="option" id=${id} aria-selected=${on ? "true" : "false"}
        @mousemove=${() => { this.sel = keyOf(e); }} @click=${() => this._open(e)}>
        <span class="ic">${icon(e.icon, 18)}</span><span class="words"><span>${e.title}</span>${e.sub ? html`<span class="hint">${e.sub}</span>` : ""}</span></div>`;
    };
    const groups = this._groups.map((g) => html`<div class="group" role="group" aria-labelledby="g-${g.group}">
      <span class="label" role="presentation" id="g-${g.group}">${t(`palGroup_${g.group}`)}</span>${g.items.map(option)}</div>`);
    return html`<div class="back" @click=${(e) => { if (e.target === e.currentTarget) this._close(); }}
      @keydown=${(e) => { if (e.key === "Escape") { e.preventDefault(); this._close(); } else trapTab(e, this.renderRoot.querySelector(".box")); }}>
      <div class="box" role="dialog" aria-modal="true" aria-label=${t("palOpen")}
        @mousedown=${(e) => { if (e.target.localName !== "input") e.preventDefault(); /* the field keeps the focus */ }}>
        <div class="field">${icon("search", 20)}
          <input type="text" role="combobox" aria-label=${t("palHint")} aria-expanded="true" aria-controls="list" aria-autocomplete="list" aria-activedescendant=${active}
            placeholder=${t("palHint")} autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" .value=${this.query}
            @input=${(e) => { this.query = e.target.value; this.sel = ""; }} @keydown=${this._keys}>
          <kbd>Esc</kbd><button type="button" class="shut" aria-label=${t("close")} @click=${this._close}>${icon("x", 20)}</button></div>
        <div class="list" id="list" role="listbox" aria-label=${t("palOpen")}>${groups}</div>
        ${this._hits.length ? "" : html`<div class="none" role="status">${t("palNone", { q: this.query.trim() })}</div>`}
        <div class="keys"><span><kbd>↑↓</kbd>${t("palChoose")}</span><span><kbd>⏎</kbd>${t("palEnter")}</span><span><kbd>Tab</kbd>${t("palSwitch")}</span><span><kbd>Esc</kbd>${t("palClose")}</span></div>
      </div></div>`;
  }
}
