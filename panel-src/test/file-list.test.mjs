import { test } from "node:test";
import assert from "node:assert/strict";
import { arrangeFiles, deletionPlan, forDeletion, isSpecial, nextSort, freeName } from "../src/file-list.js";

const names = { a: "Zähler", b: "Heizung" };
const name = (id) => names[id];
const files = [
  { name: "a-2.log", connection: "a", modified: 20, size: 5 },
  { name: "b-10.log", connection: "b", modified: 30, size: 1 },
  { name: "b-9.log", connection: "b", modified: 10, size: 9 },
];
const run = (query, key, dir) => arrangeFiles(files, { query, key, dir }, name).map((f) => f.name);

test("sorts by each column, numbers in names by value", () => {
  assert.deepEqual(run("", "modified", -1), ["b-10.log", "a-2.log", "b-9.log"]);
  assert.deepEqual(run("", "size", 1), ["b-10.log", "a-2.log", "b-9.log"]);
  assert.deepEqual(run("", "name", 1), ["a-2.log", "b-9.log", "b-10.log"]);
  // equal connections: the newest first
  assert.deepEqual(run("", "connection", 1), ["b-10.log", "b-9.log", "a-2.log"]);
});

test("filters by file name or connection, every word", () => {
  assert.deepEqual(run("heiz", "modified", -1), ["b-10.log", "b-9.log"]);
  assert.deepEqual(run("HEIZ 9", "modified", -1), ["b-9.log"]);
  assert.deepEqual(run("nichts", "modified", -1), []);
});

test("a column starts in its natural direction and turns on the second click", () => {
  assert.deepEqual(nextSort({ key: "modified", dir: -1 }, "name"), { key: "name", dir: 1 });
  assert.deepEqual(nextSort({ key: "name", dir: 1 }, "name"), { key: "name", dir: -1 });
  assert.deepEqual(nextSort({ key: "name", dir: 1 }, "size"), { key: "size", dir: -1 });
});

test("what is being written is never deleted with others", () => {
  assert.deepEqual(forDeletion(files, new Set(["a-2.log"])), { names: ["b-10.log", "b-9.log"], kept: 1 });
});

test("saved excerpts and EnOcean captures are told apart from plain recordings", () => {
  const mixed = ["pump-20261223-080000.log", "pump-incident-20261223-080100.log", "pump-incident-20261223-080100-2.log", "fam14-20261223.jsonl", "pump.log.1"].map((name) => ({ name }));
  assert.deepEqual(mixed.filter(isSpecial).map((f) => f.name), ["pump-incident-20261223-080100.log", "pump-incident-20261223-080100-2.log", "fam14-20261223.jsonl"]);
});

test("saved files of a list only go when ticked; a selection of them alone goes as picked", () => {
  const plainOne = { name: "a.log" }, saved = { name: "a-incident-20260101-120000.log" }, eo = { name: "x.jsonl" };
  const writing = new Set(["w.log"]);
  const all = [plainOne, saved, eo, { name: "w.log" }];
  assert.deepEqual(deletionPlan(all, writing, { all: true }), { names: ["a.log", saved.name, "x.jsonl"], kept: 1, special: [saved.name, "x.jsonl"], plain: ["a.log"] });
  assert.deepEqual(deletionPlan([plainOne, saved], writing).plain, ["a.log"]);
  assert.deepEqual(deletionPlan([saved, eo], writing).special, []);
  assert.deepEqual(deletionPlan([saved, eo], writing, { all: true }).plain, []);
});

test("a new connection gets a name no other has", () => {
  assert.equal(freeName("Test: a", []), "Test: a");
  assert.equal(freeName("Test: a", ["test: A", "Test: a 2"]), "Test: a 3");
  assert.equal(freeName("x".repeat(64), ["x".repeat(64)]), `${"x".repeat(62)} 2`);
});
