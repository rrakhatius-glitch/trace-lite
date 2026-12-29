// Управление установленным Chrome через DevTools: без сторонних пакетов. Нужен Node 22 или новее.
import {spawn} from "node:child_process"; import {mkdtempSync, rmSync, existsSync, createReadStream} from "node:fs"; import {tmpdir} from "node:os"; import {join, resolve, dirname, extname, sep} from "node:path"; import {fileURLToPath} from "node:url"; import {createServer} from "node:http";
export const HERE = dirname(fileURLToPath(import.meta.url)), ROOT = resolve(HERE, "..");
const BROWSERS = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];
export const sleep = ms => new Promise(r => setTimeout(r, ms));
export async function chrome({width = 1440, height = 810, scale = 1, headless = true, args = []} = {}) {
  const bin = BROWSERS.find(p => p && existsSync(p)); if (!bin) throw new Error("Chrome не найден. Укажите путь в переменной CHROME."); const dir = mkdtempSync(join(tmpdir(), "trace-"));
  const p = spawn(bin, [...headless ? ["--headless=new"] : [], "--remote-debugging-port=0", `--user-data-dir=${dir}`, "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--mute-audio", "--force-color-profile=srgb", "--autoplay-policy=no-user-gesture-required", ...args, "about:blank"], {stdio: ["ignore", "ignore", "pipe"]});
  const url = await new Promise((ok, no) => { let s = ""; p.stderr.on("data", d => { s += d; const m = s.match(/ws:\/\/\S+/); if (m) ok(m[0]); }); p.on("exit", () => no(new Error("Chrome не запустился"))); });
  const list = await (await fetch(`http://${new URL(url).host}/json`)).json(), ws = new WebSocket(list.find(t => t.type === "page").webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
  let n = 0; const wait = new Map(); ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) { const [ok, no] = wait.get(m.id); wait.delete(m.id); m.error ? no(new Error(m.error.message)) : ok(m.result); } };
  const send = (method, params = {}) => new Promise((ok, no) => { wait.set(++n, [ok, no]); ws.send(JSON.stringify({id: n, method, params})); });
  await send("Page.enable"); await send("Runtime.enable"); await send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: scale, mobile: false});
  const run = async code => { const r = await send("Runtime.evaluate", {expression: code, awaitPromise: true, returnByValue: true}); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; };
  const until = async (code, ms = 60000) => { const t = Date.now(); while (!await run(code).catch(() => false)) { if (Date.now() - t > ms) throw new Error("Не дождались: " + code); await sleep(80); } };
  const go = async u => { await send("Page.navigate", {url: u}); await sleep(150); await until("document.readyState === 'complete'"); };
  const shot = async (o = {}) => Buffer.from((await send("Page.captureScreenshot", {format: "png", ...o})).data, "base64");
  return {send, run, until, go, shot, async close() { await send("Browser.close").catch(() => {}); await sleep(400); try { rmSync(dir, {recursive: true, force: true}); } catch {} }};
}
/** Отдельный запуск рабочего места: дела пишутся во временную папку, рабочая папка не трогается. */
export async function workspace(port = 8531) {
  const folder = mkdtempSync(join(tmpdir(), "trace-cases-")), py = [join(ROOT, ".venv/Scripts/python.exe"), join(ROOT, ".venv/bin/python")].find(existsSync) || "python";
  const p = spawn(py, ["-B", "-m", "trace_aml.web", "--no-browser", "--port", String(port), "--cases", folder], {cwd: ROOT, stdio: "ignore", env: {...process.env, PYTHONUTF8: "1"}}), base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 200; i++) { try { if ((await fetch(base + "/api/state")).ok) return {base, close() { p.kill(); }}; } catch {} await sleep(200); } throw new Error("Рабочее место не запустилось");
}
export function files(root, port = 0) {
  const T = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".mp4": "video/mp4", ".json": "application/json", ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"};
  const s = createServer((q, r) => { const f = resolve(root, "." + decodeURIComponent(new URL(q.url, "http://x").pathname)); if (!f.startsWith(resolve(root) + sep) || !existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"Content-Type": T[extname(f)] || "application/octet-stream"}); createReadStream(f).pipe(r); });
  return new Promise(ok => s.listen(port, "127.0.0.1", () => ok({base: `http://127.0.0.1:${s.address().port}`, close: () => s.close()})));
}
