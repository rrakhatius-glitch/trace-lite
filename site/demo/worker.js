// Расчёт TRACE Lite в браузере: тот же код Python, что и в локальной версии, без сервера.
const V = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/"; importScripts(V + "pyodide.js");
const F = "https://cdn.jsdelivr.net/npm/dejavu-fonts-ttf@2.37.3/ttf/", TO = "/usr/share/fonts/truetype/dejavu/";   // шрифт для PDF-отчёта
const say = (step, text) => postMessage({step, text});
const boot = (async () => {
  say(1, "Загружаю Python"); const code = fetch("app.zip").then(r => { if (!r.ok) throw new Error("app.zip"); return r.arrayBuffer(); }), py = await loadPyodide({indexURL: V});
  say(2, "Загружаю библиотеки"); await py.loadPackage(["numpy", "pandas", "sqlite3"], {messageCallback() {}}); py.unpackArchive(await code, "zip", {extractDir: "/app"});
  const type = Promise.all(["DejaVuSans.ttf", "DejaVuSans-Bold.ttf"].map(async n => { const r = await fetch(F + n); if (r.ok) { py.FS.mkdirTree(TO); py.FS.writeFile(TO + n, new Uint8Array(await r.arrayBuffer())); } })).catch(() => {});
  say(3, "Считаю сеть и маршруты"); await py.runPythonAsync(await (await fetch("bridge.py")).text()); await type; say(4, ""); return py.globals.get("call");
})();
boot.catch(e => postMessage({step: -1, text: String(e?.message || e).slice(-900)}));
onmessage = async ({data: {id, method, url, body, name}}) => {
  try { const call = await boot, r = call(method, url, body ? new Uint8Array(body) : null, name || ""), [status, type, bytes] = r.toJs(); r.destroy(); const copy = bytes.slice(); postMessage({id, status, type, body: copy.buffer}, [copy.buffer]); }
  catch (e) { postMessage({id, status: 500, type: "application/json", body: new TextEncoder().encode(JSON.stringify({error: "Расчётный модуль не загрузился. Проверьте интернет и обновите страницу."})).buffer}); }
};
