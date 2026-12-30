// What the panel search offers and how a query finds it. No imports, so Node loads it directly.

const GROUPS = ["connections", "devices", "pages", "actions"];

const text = (words) => words.filter(Boolean).join(" ").toLowerCase();
const entry = (group, title, sub, icon, more, ...words) => ({ group, title, sub, icon, ...more, hay: text([title, ...words]) });

/** Names one entry across searches, to keep it chosen. */
export const keyOf = (e) => `${e.group} ${e.href || e.act}`;

/** The devices behind a connection, each with the tab that lists it. */
function devicesOf(c, senders, names, t) {
  // a name hides the ID: it goes on the second line, so that a hit by ID shows why and equal names differ
  const device = (tab, id, title, sub = title === id ? c.name : `${c.name} · ${id}`, ...words) =>
    // found by the connection too, and an ID also when typed without its dashes, dots or colons
    entry("devices", title, sub, c.kind, { href: `#/connection/${c.id}/${tab}/${id}` }, id, String(id).replace(/[-.:]/g, ""), c.name, ...words);
  if (c.kind === "onewire") return (c.onewire?.devices || []).map((d) =>
    device("devices", d.id, names.onewire[d.id] || d.id, undefined, d.chip || d.type || d.family));
  if (c.kind === "enocean") return (senders[c.id] || []).map((s) => device("senders", s.id, s.name || s.id));
  if (c.kind === "modbus") return (c.modbus?.units || []).map((u) => device("registers", u.unit, `${t("mbUnit")} ${u.unit}`, c.name));
  return [];
}

export function paletteEntries({ connections, senders, names, pages, t }) {
  const out = [];
  for (const c of connections) {
    const words = [c.name, t(`kindName_${c.kind}`), c.port, c.device, c.host,
      ...(c.addresses || []).flatMap((a) => Object.values(a.urls || {}))];
    const base = `#/connection/${c.id}`;
    out.push(entry("connections", c.name, `${t(`kindName_${c.kind}`)} · ${c.port}${c.test ? ` · ${t("tcChip")}` : ""}`, c.kind, { href: base }, ...words, c.test ? t("tcGroup") : ""));
    out.push(...devicesOf(c, senders, names, t));
    for (const [tab, key, icon] of [["live", "palLive", "pulse"], ["settings", "palSettings", "gear"]])
      out.push(entry("actions", t(key), c.name, icon, { href: `${base}/${tab}`, onQuery: text(words) }, ...words));
  }
  for (const p of pages) out.push(entry("pages", p.title, "", "file", { href: p.href }));
  out.push(entry("actions", t("addConnection"), "", "plus", { href: "#/edit/new" }));
  out.push(entry("actions", t("importTitle"), "", "upload", { act: "import" }));
  out.push(entry("actions", t("taTitle"), "", "upload", { act: "add-trace" }, t("taWords")));
  return out;
}

/**
 * Every word of the query has to occur, as it is written; without one only pages and general actions.
 * An action of a connection (onQuery: that connection's words) also needs one word that fits the connection.
 * The hit named by keep stays listed: beyond the limit it takes the last place of its group.
 */
export function searchPalette(query, entries, limit = 6, keep = "") {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = entries.filter((e) => (words.length
    ? words.every((w) => e.hay.includes(w)) && (!e.onQuery || words.some((w) => e.onQuery.includes(w)))
    : !e.onQuery && (e.group === "pages" || e.group === "actions")));
  const cut = (all) => (all.findIndex((e) => keyOf(e) === keep) < limit ? all.slice(0, limit)
    : [...all.slice(0, limit - 1), all.find((e) => keyOf(e) === keep)]);
  return GROUPS.map((group) => ({ group, items: cut(hits.filter((e) => e.group === group)) }))
    .filter((g) => g.items.length);
}
