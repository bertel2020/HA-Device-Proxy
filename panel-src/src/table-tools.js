// Headings that sort, the search field above a table and, where its rows turn into cards, a choice
// of the order. A column: { key, label, dir: the first direction (1 or -1), num: right-aligned }.
import { css, html, nothing } from "lit";
import { t } from "./i18n.js";
import { turn } from "./list.js";

export const sortHead = (columns, sort, onSort) => columns.map((c) => {
  const on = sort.key === c.key;
  return html`<th aria-sort=${on ? (sort.dir > 0 ? "ascending" : "descending") : nothing} style=${c.num ? "text-align:right" : ""}>${c.lead || ""}
    <button type="button" @click=${() => onSort(turn(sort, c.key, c.dir))}>${c.label}<i aria-hidden="true">${on ? (sort.dir > 0 ? "▲" : "▼") : "↕"}</i></button></th>`;
});

export const sortPick = (columns, sort, onSort) => html`<label class="fld sortpick"><span class="lbl">${t("sortBy")}</span>
  <select class="inp" @change=${(e) => { const [key, dir] = e.target.value.split(":"); onSort({ key, dir: Number(dir) }); }}>
    ${columns.flatMap((c) => [c.dir, -c.dir].map((dir) => html`<option value="${c.key}:${dir}" .selected=${sort.key === c.key && sort.dir === dir}>${c.label} ${dir > 0 ? "▲" : "▼"}</option>`))}</select></label>`;

export const searchField = (query, placeholder, onInput) => html`<label class="fld"><span class="lbl">${t("search")}</span>
  <input class="inp" type="search" placeholder=${placeholder} .value=${query} @input=${(e) => onInput(e.target.value)}></label>`;

export const tableStyles = css`
  .filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; }
  .filters .fld { flex: 1 1 220px; max-width: 320px; }
  .filters .count { margin-left: auto; }
  .filters[hidden] { display: none; }
  /* headings that do not read as a line of the list */
  table.sorted thead th { background: var(--surface-2); padding: 0 8px; border-bottom: 2px solid var(--input-line); }
  table.sorted thead th button { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; padding: 0; border: 0; background: none; cursor: pointer; white-space: nowrap;
    font: inherit; font-size: max(10.5px, calc(12px * var(--fs, 1))); font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--text); }
  table.sorted thead th i { font-style: normal; color: var(--muted); opacity: .5; }
  table.sorted thead th[aria-sort] i { color: var(--accent); opacity: 1; }
  /* the choice of the order: only where the rows are cards, without headings (as styles.js has it) */
  .listbox { container-type: inline-size; display: flex; flex-direction: column; gap: 12px; }
  .sortpick { display: none; }
  @container (max-width: 780px) { .sortpick { display: flex; } }
`;
