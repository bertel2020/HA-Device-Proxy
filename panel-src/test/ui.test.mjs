import assert from "node:assert/strict";
import { test } from "node:test";

// what the build puts in, and what the modules read as they load
globalThis.__LOCALES__ = { en: {}, de: {} };
globalThis.location = { href: "http://localhost/" };
globalThis.navigator ??= { language: "en" };
const { clearOf, clientLimit, trapTab } = await import("../src/ui.js");

test("a toast stands above a bar at the bottom of the window", () => {
  assert.equal(clearOf({ top: 638, bottom: 752 }, 812), 186);
  assert.equal(clearOf(undefined, 812), null);  // no bar: where it always is
  assert.equal(clearOf({ top: 200, bottom: 260 }, 812), null);  // a short page, the bar up high
  assert.equal(clearOf({ top: 900, bottom: 960 }, 812), null);  // below the window
});

test("a device with one connection at a time has room for one client, whatever its limit says", () => {
  assert.equal(clientLimit({ max_clients: 10, single_connection: true }), 1);
  assert.equal(clientLimit({ max_clients: 10, single_connection: false }), 10);
  assert.equal(clientLimit({ max_clients: 4 }), 4);
});

test("Shift+Tab from the dialog itself goes to its last control, not behind it", () => {
  const taken = [];
  const item = (name) => ({ name, focus: () => taken.push(name) });
  const items = [item("first"), item("last")];
  const box = { querySelectorAll: () => items, contains: () => true };
  globalThis.document = { activeElement: box };
  let stopped = false;
  trapTab({ key: "Tab", shiftKey: true, preventDefault: () => { stopped = true; } }, box);
  delete globalThis.document;
  assert.deepEqual([stopped, taken], [true, ["last"]]);
});
