import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const load = (code) => JSON.parse(readFileSync(new URL(`../../device_proxy/app/device_proxy/locales/${code}.json`, import.meta.url), "utf8"));
globalThis.__LOCALES__ = { de: load("de"), en: load("en") };
globalThis.navigator ??= { language: "de" };
Object.defineProperty(globalThis, "navigator", { value: { language: "de" }, configurable: true });
const { changesText, configDiff, fieldName, fmtNum, plain, spanAgo, t, tn } = await import("../src/i18n.js");

test("a field of a connection has a name, not its key", () => {
  assert.equal(fieldName("host_port"), "Port des Geräts");
  assert.equal(fieldName("trace"), "Aufzeichnung");
  assert.equal(fieldName("something_new"), "something_new");
});

test("the history names fields in words", () => {
  const text = changesText([{ connection: "Zähler", change: "changed", fields: ["host_port", "trace"] },
    { connection: null, change: "settings", fields: ["client_names", "onewire_names"], values: {} }]);
  assert.doesNotMatch(text, /host_port|client_names|onewire_names/);
});

test("every field and setting of the app has a name in both languages", () => {
  const model = readFileSync(new URL("../../device_proxy/app/device_proxy/model.py", import.meta.url), "utf8");
  const names = (cls) => [...model.split(`\nclass ${cls}:`)[1].split(/\n    (?:def|@)/)[0].matchAll(/^    (\w+):/gm)].map((m) => m[1]);
  for (const [code, locale] of Object.entries(globalThis.__LOCALES__)) {
    assert.deepEqual(names("Connection").filter((k) => !locale.fields[k]), [], `${code}.fields`);
    assert.deepEqual(names("Settings").filter((k) => k !== "kind_order" && !locale.settings[k]), [], `${code}.settings`);
  }
});

test("a change to a value another connection has too is shown, with where it is", () => {
  const before = { settings: { history_days: 30 }, connections: [{ id: "a", name: "A", trace: "off" }, { id: "b", name: "FAM-USB", trace: "file" }] };
  const after = { settings: { history_days: 30 }, connections: [{ id: "a", name: "A", trace: "off" }, { id: "b", name: "FAM-USB", trace: "off" }] };
  assert.equal(configDiff(before, after), "FAM-USB\n- Aufzeichnung: file\n+ Aufzeichnung: off");
});

test("added and removed connections and changed settings", () => {
  const text = configDiff({ settings: { history_days: 30 }, connections: [{ id: "a", name: "A" }] },
    { settings: { history_days: 7 }, connections: [{ id: "b", name: "B" }] });
  assert.equal(text, "+ B\n- A\nEinstellungen\n- Historie (Tage): 30\n+ Historie (Tage): 7");
  assert.equal(configDiff({ settings: {}, connections: [] }, { settings: {}, connections: [] }), "(–)");
});

test("technical errors in plain words", () => {
  const de = (s) => plain(s);
  assert.equal(de("[Errno 61] Connect call failed ('10.0.0.5', 502)"), "Verbindung abgelehnt: auf 10.0.0.5:502 lauscht niemand");
  assert.match(de("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate (_ssl.c:1032)"), /^Zertifikat.*selbst signiert/);
  assert.match(de("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: IP address mismatch, certificate is not valid for '10.0.0.5'. (_ssl.c:1000)"), /^Zertifikat.*Adresse/);
  assert.equal(de("[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1000)"), "Das Gerät spricht kein TLS");
  assert.equal(de("the certificate of the device has changed"), "Das Zertifikat des Geräts hat sich geändert");
  assert.equal(de("[Errno 104] Connection reset by peer"), "Verbindung vom Gerät zurückgesetzt");
  assert.equal(de("connection lost"), "Verbindung verloren");
  assert.equal(de("no answer within 5 s: GET /status"), "keine Antwort in 5 s: GET /status");
  assert.equal(de("no answer"), "keine Antwort");
  assert.equal(de("something else"), "something else");
});

test("numbers with a comma in German, whole ones as they are", () => {
  assert.equal(fmtNum(22.2), "22,2");
  assert.equal(fmtNum(4333), 4333);
  assert.equal(t("mbTimeVal", { a: 0.7, m: 22.2 }), "0,7 / 22,2 ms");
});

test("how far back the curve goes", () => {
  assert.equal(spanAgo(2), "vor 2 Sekunden");
  assert.equal(spanAgo(60), "vor 1 Minute");
  assert.equal(spanAgo(178), "vor 3 Minuten");
});

test("one request per second is named in the singular", () => {
  assert.equal(tn("mbRateNow", 1, { n: "1" }), "1 Anfrage/s");
  assert.equal(tn("mbRateNow", 2.4, { n: "2,4" }), "2,4 Anfragen/s");
});
