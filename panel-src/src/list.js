// Searching and sorting the rows of a table.
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
const missing = (v) => v === null || v === undefined || v === "";

/** The next sort after a click on a heading: the same one turns, another starts its own way. */
export const turn = (now, key, firstDir) => ({ key, dir: now.key === key ? -now.dir : firstDir });

/** The rows with every word of the search in their text, by value(row); what has none stands last. */
export function arrange(rows, { query = "", dir, value, text, tie }) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return rows.filter((row) => !words.length || words.every((w) => text(row).toLowerCase().includes(w)))
    .sort((a, b) => {
      const x = value(a), y = value(b);
      if (missing(x) || missing(y)) return missing(x) - missing(y) || (tie ? tie(a, b) : 0);
      return dir * (typeof x === "number" ? x - y : collator.compare(x, y)) || (tie ? tie(a, b) : 0);
    });
}

/** The rows in the order of the ids seen before, unknown ones after them. */
export function keepOrder(rows, order, id) {
  const at = (row) => { const i = order.indexOf(id(row)); return i < 0 ? order.length : i; };
  return [...rows].sort((a, b) => at(a) - at(b));
}

/** The connections by kind, pairs of a gateway and its fallback first, then by name. Whether one is
 * switched on does not count: its row, and the switch in it, stays where it is. */
export const inOrder = (rows, kinds, paired, lang) => [...rows].sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind)
  || Number(!paired.has(a.id)) - Number(!paired.has(b.id))
  || a.name.localeCompare(b.name, lang, { numeric: true, sensitivity: "base" }));
