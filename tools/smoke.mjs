// Opens every page of the web interface with the demo data in headless Chrome and fails when one
// is broken.
//   node tools/smoke.mjs
// Needs Google Chrome (or CHROME=/path), Node 22+ and the Python environment of the tests
// (.venv, or PYTHON=/path). Starts and stops the dev server (tools/dev_server.py) on a free web
// port, with the example connections' ports moved so that a running dev server does not matter.
//
// The pages are found by following the links and the tabs of the connections, so a new page is
// covered without a change here. Reported: script errors, console errors, failed requests, a page
// that stays empty or keeps loading, "undefined" and the like in the text, and on the phone a page
// wider than the screen. Two runs: German on a desktop, English on a phone.
import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const venv = path.join(ROOT, ".venv/bin/python");
const PYTHON = process.env.PYTHON || (fs.existsSync(venv) ? venv : "python3");
const CHROME = process.env.CHROME || (process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "google-chrome");
const RUNS = [
  { lang: "de", width: 1280, height: 900, mobile: false },
  { lang: "en", width: 375, height: 812, mobile: true },
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const freePort = () => new Promise((res) => { const s = net.createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => res(port)); }); });

const port = await freePort();
const BASE = `http://127.0.0.1:${port}/`;
const server = spawn(PYTHON, ["tools/dev_server.py", String(port), "2000"], { cwd: ROOT, stdio: ["ignore", "ignore", "pipe"] });
let serverLog = "";
server.stderr.on("data", (d) => { serverLog = (serverLog + d).slice(-4000); });
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "dp-smoke-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, ...(process.env.CI ? ["--no-sandbox"] : []), "about:blank"], { stdio: "ignore" });
for (const child of [server, chrome]) child.on("error", (e) => { console.error(e.message); process.exit(1); });
let stopped = false;
process.on("exit", () => {
  if (stopped) return;
  stopped = true;
  server.kill();
  chrome.kill();
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5 }); } catch { /* the temp folder goes with the system */ }
});

let devtools, ready = false;
for (let i = 0; i < 60 && !ready; i++) {  // wait for both
  try {
    if (!(await fetch(BASE + "api/state")).ok) throw new Error("not yet");
    devtools = `http://127.0.0.1:${fs.readFileSync(path.join(profile, "DevToolsActivePort"), "utf8").split("\n")[0]}`;
    await fetch(devtools + "/json/version");
    ready = true;
  } catch { await sleep(500); }
}
if (!ready) { console.error(`dev server or Chrome did not start\n${serverLog}`); process.exit(1); }

const targets = await (await fetch(devtools + "/json/list")).json();
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0;
const pending = new Map();
const requests = new Map();  // under way: id → when it started
const failures = [];  // { where, what }
let where = "start";
const fail = (what) => {
  if (failures.some((f) => f.where === where && f.what === what)) return;
  failures.push({ where, what });
  console.error(`FAIL ${where}: ${what}`);
};
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id) { pending.get(d.id)?.(d); pending.delete(d.id); return; }
  const p = d.params;
  if (d.method === "Runtime.exceptionThrown") fail(`script error: ${(p.exceptionDetails.exception?.description || p.exceptionDetails.text).split("\n").slice(0, 2).join(" ")}`);
  if (d.method === "Runtime.consoleAPICalled" && p.type === "error") fail(`console error: ${p.args.map((a) => a.value ?? a.description).join(" ")}`);
  if (d.method === "Network.requestWillBeSent") requests.set(p.requestId, Date.now());
  if (d.method === "Network.loadingFinished" || d.method === "Network.loadingFailed") requests.delete(p.requestId);
  if (d.method === "Network.responseReceived" && p.response.status >= 400 && !p.response.url.endsWith("/favicon.ico")) fail(`request failed: ${p.response.status} ${p.response.url.replace(BASE, "")}`);
};
const send = (method, params = {}) => new Promise((res, rej) => {
  const i = ++id;
  // a browser that stops answering fails the test instead of hanging it
  const timer = setTimeout(() => rej(new Error(`no answer to ${method} on ${where}`)), 20000);
  pending.set(i, (d) => { clearTimeout(timer); res(d); });
  ws.send(JSON.stringify({ id: i, method, params }));
});
const evalJs = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.result?.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text);
  return r.result?.result?.value;
};

/** No request under way for 300 ms, at most 5 s: then the page has what it asked for. */
async function settle() {
  let quiet = 0;
  for (let t = 0; t < 5000 && quiet < 300; t += 100) {
    await sleep(100);
    // one a reload has cut off is never reported as ended
    for (const [key, since] of requests) if (Date.now() - since > 3000) requests.delete(key);
    quiet = requests.size ? 0 : quiet + 100;
  }
}

// What the page shows, through all shadow roots: its visible text, the links and tabs in it
const LOOK = `(() => {
  const app = document.querySelector("device-proxy");
  const main = app?.shadowRoot?.querySelector("main");
  const out = { text: "", links: [], tabs: [], loading: false, width: document.documentElement.scrollWidth };
  const walk = (node, inMain) => {
    if (node.nodeType === Node.TEXT_NODE) { if (inMain) out.text += " " + node.textContent; return; }
    if (node.nodeType === Node.ELEMENT_NODE) {
      if (node.localName === "style" || node.localName === "script") return;
      if (node.localName === "a" && node.getAttribute("href")?.startsWith("#/")) out.links.push(node.getAttribute("href"));
      if (node.getAttribute("role") === "tab" && node.dataset.tab) out.tabs.push(node.dataset.tab);
      const style = getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden") return;
      if (node.classList.contains("sk")) out.loading = true;
      inMain ||= node === main;
    }
    for (const child of (node.shadowRoot || node).childNodes) walk(child, inMain);
  };
  walk(document.body, false);
  out.text = out.text.replace(/\\s+/g, " ").trim();
  return out;
})()`;

await send("Page.enable");
await send("Runtime.enable");
await send("Network.enable");

let pages = 0;
for (const run of RUNS) {
  const label = `${run.lang} ${run.width} px`;
  await send("Emulation.setDeviceMetricsOverride", { width: run.width, height: run.height, deviceScaleFactor: 1, mobile: run.mobile });
  where = `${label} start`;
  await send("Page.navigate", { url: BASE });
  await settle();
  await evalJs(`localStorage.setItem('device_proxy.lang','${run.lang}'); location.hash='#/connections'; location.reload(); 1`);
  await sleep(500);
  requests.clear();
  await settle();

  const queue = ["#/connections", "#/events", "#/trace", "#/settings", "#/edit/new"];
  const seen = new Set();
  while (queue.length) {
    const hash = queue.shift();
    if (seen.has(hash)) continue;
    seen.add(hash);
    where = `${label} ${hash}`;
    const began = Date.now();
    await evalJs(`location.hash=${JSON.stringify(hash)}; 1`);
    await settle();
    let look = await evalJs(LOOK);
    if (look.loading || look.text.length < 40) { await sleep(2000); look = await evalJs(LOOK); }
    pages++;
    if (process.env.SMOKE_VERBOSE) console.log(where, `${((Date.now() - began) / 1000).toFixed(1)} s`);
    if (look.loading) fail("still loading");
    if (look.text.length < 40) fail(`page (almost) empty: "${look.text}"`);
    const junk = /(^|[^\w.-])(undefined|NaN|\[object \w+\])($|[^\w.-])/.exec(look.text);
    if (junk) fail(`"${junk[2]}" in the text: …${look.text.slice(Math.max(0, junk.index - 40), junk.index + 60)}…`);
    if (run.mobile && look.width > run.width) fail(`${look.width} px wide, the screen has ${run.width}`);
    const connection = /^#\/connection\/[^/]+$/.test(hash);
    if (connection && !look.tabs.length) fail("no tabs on the connection page");
    if (connection) queue.push(...look.tabs.map((tab) => `${hash}/${tab}`));
    queue.push(...look.links);
  }

  where = `${label} import dialog`;
  await evalJs(`location.hash='#/connections'; 1`);
  await settle();
  await evalJs(`document.querySelector('device-proxy').dispatchEvent(new CustomEvent('dp-import-open')); 1`);
  await settle();
  const dialog = `!!document.querySelector('device-proxy').shadowRoot.querySelector('dp-import')`;
  if (!(await evalJs(`(() => { const find = (r) => [...r.querySelectorAll('*')].some((e) => e.localName === 'textarea' || (e.shadowRoot && find(e.shadowRoot))); return find(document); })()`))) fail("the dialog did not open");
  await evalJs(`location.hash='#/events'; 1`);
  await settle();
  if (await evalJs(dialog)) fail("the dialog stayed open over another page");
  await evalJs(`location.hash='#/import'; 1`);
  await settle();
  if (!(await evalJs(dialog))) fail("the old address #/import did not open the dialog");

  // the panel search, with real key events; it does not open over a dialog
  where = `${label} search`;
  const field = `(() => { const q = (r) => r?.querySelector('dp-palette')?.shadowRoot?.querySelector('input[role=combobox]'); return !!q(document.querySelector('device-proxy').shadowRoot); })()`;
  const press = async (key, code, windowsVirtualKeyCode, modifiers = 0) => {
    for (const type of ["rawKeyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key, code, windowsVirtualKeyCode, modifiers });
    await settle();
  };
  await evalJs(`document.querySelector('device-proxy').dispatchEvent(new CustomEvent('dp-import-close')); 1`);
  await settle();
  await press("k", "KeyK", 75, 2); // 2: Ctrl
  if (!(await evalJs(field))) fail("the search did not open");
  await press("Escape", "Escape", 27);
  if (await evalJs(field)) fail("the search did not close");
  // the demo's HTTPS device shows another certificate than remembered: asked with both fingerprints
  where = `${label} certificate dialog`;
  await evalJs(`location.reload(); 1`);
  await sleep(500);
  await evalJs(`location.hash='#/connection/000075aa'; 1`);
  await settle();
  const DEEP = `const deep = (r, test) => { for (const e of r.querySelectorAll('*')) { if (test(e)) return e; const found = e.shadowRoot && deep(e.shadowRoot, test); if (found) return found; } };`;
  const asked = await evalJs(`(async () => { ${DEEP}
    let button;  // the state is polled: give it a moment
    for (let i = 0; i < 50 && !button; i++) {
      button = deep(document, (e) => e.localName === 'button' && /Neues Zertifikat übernehmen|Accept new certificate/.test(e.textContent));
      if (!button) await new Promise((r) => setTimeout(r, 100));
    }
    if (!button) return "no button to accept";
    button.click();
    await new Promise((r) => setTimeout(r, 300));
    const dialog = deep(document, (e) => e.localName === 'dp-confirm');
    if (!dialog) return "the dialog did not open";
    const prints = dialog.shadowRoot.textContent.match(/([0-9A-F]{2}:){31}[0-9A-F]{2}/g) || [];
    dialog.shadowRoot.querySelector('.btn-g').click();
    return prints.length === 2 && prints[0] !== prints[1] ? "" : "not two fingerprints: " + prints.length;
  })()`);
  if (asked) fail(asked);

  // without these the run proves nothing: the crawl has to reach the pages behind links and tabs
  where = `${label} coverage`;
  for (const [name, pattern] of [["connections", /^#\/connection\/[^/]+$/], ["connection tabs", /^#\/connection\/[^/]+\/\w+/], ["settings pages", /^#\/settings\/\w+/], ["a recording", /^#\/trace\/[^/]+\/./]]) {
    if (![...seen].some((h) => pattern.test(h))) fail(`not reached: ${name}`);
  }
  console.log(`${label}: ${seen.size} pages`);
}

console.log(failures.length ? `${failures.length} problems in ${pages} pages` : `ok: ${pages} pages`);
ws.close();
process.exit(failures.length ? 1 : 0);
