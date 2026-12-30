import { test } from "node:test";
import assert from "node:assert/strict";
import { keyOf, paletteEntries, searchPalette } from "../src/palette-entries.js";

const t = (k) => k;
const connections = [
  { id: "a", name: "Haus", kind: "onewire", port: 4304, addresses: [],
    onewire: { devices: [{ id: "28.A1B2C3D4E5F6", chip: "DS18B20" }] } },
  { id: "b", name: "OG", kind: "enocean", port: 5000, addresses: [] },
  { id: "c", name: "Zähler Keller", kind: "modbus", port: 502, addresses: [], modbus: { units: [{ unit: 3 }] } },
];
const entries = paletteEntries({
  connections, senders: { b: [{ id: "05-12-34-AB", name: "" }] },
  names: { onewire: { "28.A1B2C3D4E5F6": "Heizraum Keller" } },
  pages: [{ href: "#/events", title: "Ereignisse" }], t,
});
const find = (q, group) => searchPalette(q, entries).find((g) => g.group === group)?.items ?? [];

test("devices of all three kinds lead to their tab", () => {
  assert.equal(find("heizraum", "devices")[0].href, "#/connection/a/devices/28.A1B2C3D4E5F6");
  assert.equal(find("05-12", "devices")[0].title, "05-12-34-AB");
  assert.equal(find("05-12", "devices")[0].href, "#/connection/b/senders/05-12-34-AB");
  assert.equal(find("3", "devices").find((e) => e.href.startsWith("#/connection/c")).href, "#/connection/c/registers/3");
});
test("all words must match, case ignored, groups in order", () => {
  assert.deepEqual(searchPalette("KELLER", entries).map((g) => g.group), ["connections", "devices", "actions"]);
  assert.deepEqual(searchPalette("keller ereignisse", entries), []);
});
test("without a query: pages and general actions only", () => {
  const groups = searchPalette("   ", entries);
  assert.deepEqual(groups.map((g) => g.group), ["pages", "actions"]);
  assert.ok(groups[1].items.every((e) => !e.onQuery));
});
test("special characters are literal, missing data does not fail", () => {
  assert.deepEqual(searchPalette("(", entries), []);
  assert.doesNotThrow(() => paletteEntries({
    connections: [{ id: "x", name: "leer", kind: "onewire", port: 1, onewire: null }],
    senders: {}, names: { onewire: {} }, pages: [], t,
  }));
});
test("six per group at most", () => {
  const many = Array.from({ length: 9 }, (_, i) => ({ href: `#/${i}`, title: `Seite ${i}` }));
  const all = paletteEntries({ connections: [], senders: {}, names: { onewire: {} }, pages: many, t });
  assert.equal(searchPalette("seite", all)[0].items.length, 6);
});
test("the chosen hit stays listed when late hits push it beyond six", () => {
  const two = [{ id: "a", name: "A", kind: "enocean", port: 1 }, { id: "b", name: "B", kind: "enocean", port: 2 }];
  const sender = (id) => ({ id, name: "" });
  const build = (senders) => paletteEntries({ connections: two, senders, names: { onewire: {} }, pages: [], t });
  const b = { b: [sender("05-B1")] };
  const chosen = searchPalette("05-", build(b))[0].items[0];
  const late = build({ ...b, a: Array.from({ length: 8 }, (_, i) => sender(`05-A${i}`)) });
  const items = searchPalette("05-", late, 6, keyOf(chosen))[0].items;
  assert.deepEqual(items.map((e) => e.title), ["05-A0", "05-A1", "05-A2", "05-A3", "05-A4", "05-B1"]);
  assert.equal(searchPalette("05-", late, 6, "devices gone")[0].items.at(-1).title, "05-A5");
});
test("connections are found by kind, port, path, host and address", () => {
  const [e] = paletteEntries({
    connections: [{ id: "p", name: "Gas", kind: "tcp", port: 7777, device: "/dev/ttyUSB0", host: "Meter.LAN",
      addresses: [{ urls: { raw: "tcp://192.168.1.5:7777" } }] }],
    senders: {}, names: { onewire: {} }, pages: [], t,
  });
  for (const q of ["gas", "kindname_tcp", "7777", "ttyusb0", "meter.lan", "192.168.1.5"])
    assert.equal(searchPalette(q, [e])[0]?.items[0].href, "#/connection/p", q);
});
test("a 1-Wire device is found by its chip and shows its connection", () => {
  const [device] = find("ds18b20", "devices");
  assert.equal(device.title, "Heizraum Keller");
  assert.equal(device.sub, "Haus · 28.A1B2C3D4E5F6");
});
test("actions open a place, those of a connection need a query that fits it", () => {
  const general = searchPalette("", entries).find((g) => g.group === "actions").items;
  assert.deepEqual(general.map((e) => [e.href, e.act]), [["#/edit/new", undefined], [undefined, "import"], [undefined, "add-trace"]]);
  assert.deepEqual(find("haus", "actions").map((e) => e.href), ["#/connection/a/live", "#/connection/a/settings"]);
  assert.deepEqual(find("haus pallive", "actions").map((e) => e.href), ["#/connection/a/live"]);
  assert.deepEqual(find("pallive", "actions"), []);
});
test("a named device shows its ID on the second line", () => {
  assert.equal(find("heizraum", "devices")[0].sub, "Haus · 28.A1B2C3D4E5F6");
  assert.equal(find("05-12", "devices")[0].sub, "OG");
  const named = paletteEntries({ connections, senders: { b: [{ id: "05-12-34-AB", name: "Taster" }] }, names: { onewire: {} }, pages: [], t });
  assert.equal(searchPalette("05-12", named)[0].items[0].sub, "OG · 05-12-34-AB");
  assert.equal(searchPalette("28.a1", named)[0].items[0].sub, "Haus");
  assert.equal(find("mbunit", "devices")[0].sub, "Zähler Keller");
});
test("devices are found by their connection and by an ID written without separators", () => {
  assert.equal(find("og", "devices")[0].href, "#/connection/b/senders/05-12-34-AB");
  assert.equal(find("0512", "devices")[0].title, "05-12-34-AB");
  assert.equal(find("a1b2c3", "devices")[0].title, "Heizraum Keller");
  assert.equal(find("haus heizraum", "devices").length, 1);
});

test("a test connection says so, and is found by its group", () => {
  const entries = paletteEntries({ connections: [{ id: "t1", name: "Zähler alt", kind: "modbus", port: 1502, test: true }], senders: {}, names: { onewire: {} }, pages: [], t: (k) => k });
  const [found] = searchPalette("tcGroup", entries);
  assert.equal(found.items[0].sub, "kindName_modbus · 1502 · tcChip");
});
