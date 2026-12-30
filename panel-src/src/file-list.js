// Which recorded files a list shows and in what order.
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
// text reads from A on, times and sizes from the newest and largest
export const FIRST_DIR = { name: 1, connection: 1, modified: -1, size: -1 };

export const nextSort = (now, key) => ({ key, dir: now.key === key ? -now.dir : FIRST_DIR[key] });

export function arrangeFiles(files, { query = "", key, dir }, connectionName) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const text = (f) => `${f.name} ${connectionName(f.connection) || ""}`.toLowerCase();
  const value = { name: (f) => f.name, connection: (f) => connectionName(f.connection) || "", modified: (f) => f.modified, size: (f) => f.size }[key];
  const compare = (a, b) => (typeof a === "number" ? a - b : collator.compare(a, b));
  return files.filter((f) => words.every((w) => text(f).includes(w)))
    .sort((a, b) => dir * compare(value(a), value(b)) || b.modified - a.modified);
}

/** Of these files the ones that may go, and how many stay as they are still written. */
export function forDeletion(files, writing) {
  const names = files.filter((f) => !writing.has(f.name)).map((f) => f.name);
  return { names, kept: files.length - names.length };
}

/** Saved because something went wrong, or a capture for PCT14: often wanted longer. */
export const isSpecial = (f) => /-incident-\d{8}-\d{6}(-\d+)?\.log$/.test(f.name) || f.name.endsWith(".jsonl");

/** What a delete of these files does: the ordinary ones go, the saved ones only when the box
 *  is ticked, so they never go along unnoticed. A selection of saved ones alone was ticked one
 *  by one: they go like any other. all: a delete of a whole list, not of a selection. */
export function deletionPlan(files, writing, { all = false } = {}) {
  const { names, kept } = forDeletion(files, writing);
  let special = names.filter((name) => isSpecial({ name }));
  if (!all && special.length === names.length) special = [];
  return { names, kept, special, plain: names.filter((name) => !special.includes(name)) };
}

/** wanted, or with a number behind it when another connection has it (the app ignores case). */
export function freeName(wanted, taken) {
  const used = new Set(taken.map((n) => n.toLowerCase()));
  let name = wanted;
  for (let n = 2; used.has(name.toLowerCase()); n += 1) name = `${wanted.slice(0, 63 - String(n).length)} ${n}`;
  return name;
}
