// The curve of a detail page: the values of the last minutes, and what each was and when, for the
// pointer, a tap or the arrow keys. An element of its own, so that moving over it draws only itself.
import { LitElement, css, html, nothing, svg } from "lit";
import { fmtTime } from "./ui.js";

const H = 70;

/** The index of the value next to a place on the curve (0 to 1 from the left). */
export const nearest = (at, n) => Math.max(0, Math.min(n - 1, Math.round(at * (n - 1))));

/** The place a key goes to, or null for one that is not for the curve. */
export function step(at, key, n) {
  if (key === "Home") return 0;
  if (key === "End") return 1;
  const by = { ArrowLeft: -1, ArrowRight: 1 }[key];
  return by ? nearest((nearest(at, n) + by) / Math.max(1, n - 1), n) / Math.max(1, n - 1) : null;
}

/** Where the label starts: centred on x, but inside the curve. */
export const besides = (x, label, width) => Math.max(0, Math.min(width - label, x - label / 2));

/** samples: [{ t: seconds, v: the value drawn }], text(sample): what the label says of one. */
export class Curve extends LitElement {
  static properties = { samples: { attribute: false }, text: { attribute: false }, label: {}, at: { state: true } };

  static styles = css`
    :host { display: block; }
    .c { position: relative; height: ${H}px; touch-action: pan-y; }
    .c:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; border-radius: 4px; }
    svg { display: block; }
    .line, .dot, .tip { position: absolute; pointer-events: none; }
    .line { top: 0; bottom: 0; width: 1px; background: var(--muted); }
    .dot { width: 8px; height: 8px; margin: -4px 0 0 -4px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 0 2px var(--surface); }
    .tip { bottom: calc(100% + 1px); left: 0; z-index: 1; max-width: 100%; box-sizing: border-box; padding: 2px 9px; white-space: nowrap; background: var(--surface); color: var(--text);
      border: 1px solid var(--input-line); border-radius: var(--control-radius); font-size: calc(13px * var(--fs, 1)); line-height: 1.25; font-variant-numeric: tabular-nums; }
    .tip b { display: block; font-weight: 500; overflow: hidden; text-overflow: ellipsis; }
    .tip time { display: block; color: var(--muted); font-size: max(10.5px, calc(12px * var(--fs, 1))); }
  `;

  constructor() {
    super();
    this.samples = [];
    this.at = null; // the place shown, 0 to 1: it stays under the pointer while the curve moves on
    this._said = "";
  }

  _point(e) {
    const box = e.currentTarget.getBoundingClientRect();
    if (box.width) this.at = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
  }

  _down(e) {
    this._point(e);
    e.currentTarget.focus({ preventScroll: true, focusVisible: false }); // a tap elsewhere then hides the label
  }

  _hide() { this.at = null; }

  // said once per key: the curve moves on every other second, and that must not be read out
  _say() {
    const s = this.samples[nearest(this.at, this.samples.length)];
    this._said = s ? `${fmtTime(s.t, false, true)}, ${this.text(s)}` : "";
  }

  _focus() {
    this.at ??= 1;
    this._say();
  }

  _key(e) {
    if (e.key === "Escape" && this.at !== null) {
      e.stopPropagation();
      this._hide();
      return;
    }
    const at = step(this.at ?? 1, e.key, this.samples.length);
    if (at === null) return;
    e.preventDefault();
    this.at = at;
    this._say();
  }

  updated() {
    const tip = this.renderRoot.querySelector(".tip");
    if (!tip) return;
    const width = tip.parentElement.clientWidth;
    tip.style.left = `${besides(this._x * width, tip.offsetWidth, width)}px`;
  }

  render() {
    const n = this.samples.length;
    const values = n > 1 ? this.samples.map((s) => s.v) : [0, 0];
    const max = Math.max(...values, 1);
    const y = (v) => H - 4 - (v / max) * (H - 14);
    const points = values.map((v, i) => `${((i * 300) / (values.length - 1)).toFixed(1)},${y(v).toFixed(1)}`).join(" L");
    const drawing = html`<svg viewBox="0 0 300 ${H}" preserveAspectRatio="none" width="100%" height=${H} aria-hidden="true">
      ${svg`<path d="M0,${H} L${points} L300,${H} Z" fill="var(--accent-soft)"></path>
      <path d="M${points}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"></path>`}</svg>`;
    if (n < 2) return html`<div class="c" role="img" aria-label=${this.label}>${drawing}</div>`;
    const i = nearest(this.at ?? 1, n), s = this.samples[i];
    this._x = i / (n - 1);
    const left = `left:${(this._x * 100).toFixed(2)}%`;
    return html`<div class="c" tabindex="0" role="slider" aria-label=${this.label} aria-valuemin="0" aria-valuemax=${n - 1} aria-valuenow=${i} aria-valuetext=${this._said || nothing}
      @pointermove=${this._point} @pointerdown=${this._down} @pointerleave=${(e) => { if (e.pointerType === "mouse") this._hide(); }} @pointercancel=${this._hide}
      @focus=${this._focus} @blur=${this._hide} @keydown=${this._key}>${drawing}
      ${this.at === null ? "" : html`<div class="line" style=${left}></div><div class="dot" style="${left};top:${y(s.v).toFixed(1)}px"></div>
        <div class="tip" aria-hidden="true"><time>${fmtTime(s.t, false, true)}</time><b>${this.text(s)}</b></div>`}</div>`;
  }
}
