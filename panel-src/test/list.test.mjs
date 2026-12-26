import { test } from "node:test";
import assert from "node:assert/strict";
import { arrange, inOrder, keepOrder, turn } from "../src/list.js";

const rows = [{ id: "b", name: "Fühler 10", dbm: -60 }, { id: "a", name: "", dbm: null }, { id: "c", name: "Fühler 9", dbm: -80 }];
const value = { name: (r) => r.name, dbm: (r) => r.dbm };
const ids = (opts) => arrange(rows, { value: value[opts.key], text: (r) => `${r.id} ${r.name}`, ...opts }).map((r) => r.id);

test("numbers in names by value, and what is missing stands last both ways", () => {
  assert.deepEqual(ids({ key: "name", dir: 1 }), ["c", "b", "a"]);
  assert.deepEqual(ids({ key: "name", dir: -1 }), ["b", "c", "a"]);
  assert.deepEqual(ids({ key: "dbm", dir: -1 }), ["b", "c", "a"]);
  assert.deepEqual(ids({ key: "dbm", dir: 1 }), ["c", "b", "a"]);
});

test("every word of the search has to be there", () => {
  assert.deepEqual(ids({ key: "name", dir: 1, query: "FÜHL 10" }), ["b"]);
});

test("a second click turns the order, another column starts its own way", () => {
  assert.deepEqual(turn({ key: "name", dir: 1 }, "name", 1), { key: "name", dir: -1 });
  assert.deepEqual(turn({ key: "name", dir: 1 }, "dbm", -1), { key: "dbm", dir: -1 });
});

test("while names are typed the rows stay where they are, new ones at the end", () => {
  const now = [{ id: "c" }, { id: "new" }, { id: "a" }];
  assert.deepEqual(keepOrder(now, ["a", "b", "c"], (r) => r.id).map((r) => r.id), ["a", "c", "new"]);
});

test("connections stand by kind, pairs first, then by name, and switching one off does not move it", () => {
  const all = [
    { id: "a", kind: "enocean", name: "Gateway 10", enabled: true }, { id: "b", kind: "enocean", name: "Gateway 9", enabled: true },
    { id: "c", kind: "serial", name: "Zähler", enabled: true }, { id: "d", kind: "enocean", name: "Werkstatt", enabled: true },
  ];
  const order = (rows) => inOrder(rows, ["serial", "enocean"], new Set(["d"]), "de").map((c) => c.id);
  assert.deepEqual(order(all), ["c", "d", "b", "a"]);
  assert.deepEqual(order(all.map((c) => (c.id === "b" ? { ...c, enabled: false } : c))), ["c", "d", "b", "a"]);
});
