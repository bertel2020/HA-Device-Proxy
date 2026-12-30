import assert from "node:assert/strict";
import { test } from "node:test";

// what the build puts in, and what the modules read as they load
globalThis.__LOCALES__ = { en: {}, de: {} };
globalThis.location = { href: "http://localhost/" };
globalThis.navigator ??= { language: "en" };
const { clearOf, clientLimit, trapTab, webAddress } = await import("../src/ui.js");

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

test("a link to the device only where the browser can open one", () => {
  const tcp = { kind: "tcp", link: "tcp", host: "192.168.79.40", host_port: 443, tls_device: true };
  assert.equal(webAddress(tcp), "https://192.168.79.40/");
  assert.equal(webAddress({ ...tcp, tls_device: false, tcp_decode: "http", host_port: 8080 }), "http://192.168.79.40:8080/");
  assert.equal(webAddress({ kind: "modbus", link: "tcp", host: "192.168.79.17", host_port: 502 }), "http://192.168.79.17/");
  assert.equal(webAddress({ kind: "enocean", link: "tcp", host: "fd00::5", host_port: 5000 }), "http://[fd00::5]/");
  for (const host of ["127.0.0.1", "localhost", "::1", "172.30.32.1", "core-zigbee", "a0d7b954-ser2net", "x/y", "me@host", ""]) assert.equal(webAddress({ ...tcp, host }), "", host);
  assert.equal(webAddress({ kind: "serial", source: "local", host: "192.168.1.2" }), "");
  assert.equal(webAddress({ kind: "modbus", link: "rtu", host: "192.168.1.2" }), "");
  assert.equal(webAddress({ kind: "onewire", link: "owserver", host: "192.168.1.2", host_port: 4304 }), "");
});

test("a test connection names its recording, and says when it is gone", async () => {
  const { connectionState, proxyTarget } = await import("../src/ui.js");
  const c = { kind: "modbus", link: "recording", replay_name: "pm.log", host: "", enabled: true, test: true, modbus: { listen_error: "gone" }, recording: { missing: true } };
  assert.equal(proxyTarget(c), "pm.log");
  assert.deepEqual(connectionState(c, true), ["tcMissing", "bad"]);
});

test("with test entities on, the note does not say Home Assistant gets nothing", async () => {
  const { awayKey, testDeviceName } = await import("../src/ui.js");
  assert.deepEqual(awayKey({ name: "PM", test_entities: false, register_entities: "1 3 1 int16 none 1 - - a" }), ["tcAway", {}]);
  assert.deepEqual(awayKey({ name: "PM", test_entities: true, register_entities: "" }), ["tcAway", {}]);
  assert.deepEqual(awayKey({ name: "PM", test_entities: true, register_entities: "1 3 1 int16 none 1 - - a" }), ["tcAwayEntities", { name: "Test: PM" }]);
  assert.equal(testDeviceName("Test: PM"), "Test: PM");
});
