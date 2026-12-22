// Renders the README screenshots (German and English) from the dev server with headless Chrome.
//   node tools/screenshots.mjs [output dir, default screenshots]
// Needs Google Chrome (macOS path below, or CHROME=/path) and Node 22+; starts and stops the dev
// server (tools/dev_server.py, port 8401) and the browser itself. The status line is patched to
// show a running ser2net and the current app version.
// The dev server has no MQTT broker; its note is hidden, as after "Hide". Stop other dev servers
// first: they hold the same device ports, and the pictures would show them as taken.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const OUT = process.argv[2] || "screenshots";
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const VERSION = /^version: "(.+)"/m.exec(fs.readFileSync(path.join(ROOT, "device_proxy/config.yaml"), "utf8"))[1];
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const BASE = "http://127.0.0.1:8401/";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const server = spawn(path.join(ROOT, ".venv/bin/python"), ["tools/dev_server.py", "8401"], { cwd: ROOT, stdio: "ignore" });
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "dp-chrome-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1280,1000", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
let stopped = false;
const stop = () => {
  if (stopped) return;
  stopped = true;
  server.kill();
  chrome.kill();
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5 }); } catch { /* the temp folder goes with the system */ }
};
process.on("exit", stop);
// Chrome picks a free port and notes it in its profile, so a browser left over elsewhere cannot get in the way
let devtools;
for (let i = 0; i < 60; i++) {  // wait for both
  try {
    await fetch(BASE + "api/state");
    devtools = `http://127.0.0.1:${fs.readFileSync(path.join(profile, "DevToolsActivePort"), "utf8").split("\n")[0]}`;
    await fetch(devtools + "/json/version");
    break;
  } catch { await sleep(500); }
}

const targets = await (await fetch(devtools + "/json/list")).json();
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0;
const pending = new Map();
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
};
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
const evalJs = async (expression) => (await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result?.result?.value;

const FIND = `const f=(r,fn)=>{for(const e of r.querySelectorAll('*')){if(fn(e))return e;if(e.shadowRoot){const x=f(e.shadowRoot,fn);if(x)return x}}};`;
// the status as it would look on a running system
const PATCH = `(() => { let polls = 0;
  // Two entries under "Needs attention" are enough for a picture (the moved adapter and the Modbus
  // errors): the other broken examples appear healthy, and the data rates move so the curves show.
  const calm = (d) => {
    polls++;
    const overview = !location.hash.startsWith("#/connection/");
    d.new_clients = [];
    d.connections.forEach((c, i) => {
      const m = c[c.kind] || {};
      if (m.reachable === false) { Object.assign(m, { reachable: true, connected: true, last_error: null }); c.present = true; c.last_data = Date.now() / 1000; }
      if (c.tcp?.tls) delete c.tcp.tls.offered;
      if (overview && c.kind === "onewire") m.missing = [];
      if (c.enabled && c.present !== false) c.rate_from_device = Math.round(40 + 25 * Math.sin(polls * 0.9 + i) + 12 * Math.sin(polls * 2.3 + i * 2));
    });
  };
  const orig = window.fetch.bind(window); window.fetch = async (u, o) => { const r = await orig(u, o);
  if (String(u).includes("api/state")) { const d = await r.clone().json(); d.version = "${VERSION}"; d.ser2net_running = true; d.ser2net_version = "4.6.11";
    calm(d);
    return new Response(JSON.stringify(d), { status: 200, headers: { "content-type": "application/json" } }); } return r; }; })();`;

const state = await (await fetch(BASE + "api/state")).json();
const by = (name) => state.connections.find((c) => c.name === name).id;
const IDS = { ehz: by("eHZ SML"), zwave: by("Z-Wave-Gateway"), modbus: by("SolarEdge SE10K"), eo: by("FAM-USB"), ow: by("1-Wire-Bus") };

await send("Page.enable");
await send("Page.addScriptToEvaluateOnNewDocument", { source: PATCH });

async function shot(file, height, prepare) {
  await send("Emulation.setDeviceMetricsOverride", { width: 1280, height, deviceScaleFactor: 2, mobile: false });
  await prepare();
  await sleep(file.endsWith("import.png") ? 2500 : 24000);  // some polls, for the data curves
  const r = await send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(`${OUT}/${file}`, Buffer.from(r.result.data, "base64"));
  console.log("wrote", file);
}

const go = async (lang, hash) => {
  await send("Page.navigate", { url: BASE });
  await sleep(800);
  await evalJs(`localStorage.setItem('device_proxy.lang','${lang}'); localStorage.setItem('device_proxy.mqtt_note_hidden','1'); location.hash='${hash}'; location.reload(); 1`);
  await sleep(2500);
};

// Both languages show the same state: wait until the missing 1-Wire sensor is noticed (after two device
// lists, about 30 s) and Modbus has the 50 requests its tips need.
for (let i = 0; ; i++) {
  const s = await (await fetch(BASE + "api/state")).json();
  const conn = (id) => s.connections.find((c) => c.id === id);
  if ((conn(IDS.ow).onewire?.missing || []).length && (conn(IDS.modbus).modbus?.requests || 0) >= 60) break;
  if (i >= 180) throw new Error("the simulated devices did not produce the expected data");
  await sleep(1000);
}

for (const lang of ["de", "en"]) {
  fs.mkdirSync(`${OUT}/${lang}`, { recursive: true });
  const dir = (f) => `${lang}/${f}`;
  await shot(dir("overview.png"), 1352, () => go(lang, "#/connections"));
  await shot(dir("modbus.png"), 1000, () => go(lang, `#/connection/${IDS.modbus}`));
  await shot(dir("edit.png"), 1000, () => go(lang, `#/connection/${IDS.zwave}/settings`));
  await shot(dir("trace.png"), 1000, () => go(lang, `#/connection/${IDS.ehz}/live`));
  await shot(dir("enocean.png"), 1000, () => go(lang, `#/connection/${IDS.eo}`));
  await shot(dir("onewire.png"), 1150, () => go(lang, `#/connection/${IDS.ow}`));
  await shot(dir("import.png"), 1000, async () => {
    await go(lang, "#/connections");
    const yaml = "%YAML 1.1\\n---\\nconnection: &ehz\\n  accepter: tcp,3335\\n  connector: serialdev,/dev/serial/by-id/usb-CP2102-if00-port0,9600n81\\nconnection: &bwt\\n  accepter: tcp,3999\\n  connector: serialdev,/dev/serial/by-id/usb-FTDI-if00-port0,19200e71\\nconnection: &zwave\\n  accepter: tcp,3333\\n  connector: serialdev,/dev/serial/by-id/usb-Zooz-if00,115200n81\\n";
    await evalJs(`(async()=>{${FIND} const app=f(document,e=>e.tagName==='DEVICE-PROXY'); app.dispatchEvent(new CustomEvent('dp-import-open')); await new Promise(r=>setTimeout(r,500));
      const ta=f(document,e=>e.tagName==='TEXTAREA'); ta.value="${yaml}"; ta.dispatchEvent(new Event('input',{bubbles:true})); await new Promise(r=>setTimeout(r,200));
      const b=f(document,e=>e.tagName==='BUTTON'&&e.classList.contains('btn-p')&&!e.disabled&&e.closest('section')); b.click(); return 1})()`);
  });
}
ws.close();
stop();
process.exit(0);
