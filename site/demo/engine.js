// Запросы экранов: просмотр конкурсного файла идёт из готовых ответов, всё остальное считает Python в этой же вкладке.
(() => {
  const real = window.fetch.bind(window), wait = new Map(), w = new Worker("worker.js"); let live = false, ready = false, n = 0, ids;
  const box = document.createElement("div"); box.id = "engine"; box.setAttribute("role", "status"); box.innerHTML = "<b></b><span></span>";
  const css = document.createElement("style"); css.textContent = "#engine{position:fixed;right:20px;bottom:20px;z-index:60;max-width:21rem;padding:12px 16px;background:var(--deep);color:#f3f1ea;border-radius:4px;font-size:.875rem;line-height:1.4}#engine b{display:block;font-weight:600}#engine span{color:var(--deep-soft)}#engine[hidden]{display:none}.about-demo{display:block;padding:0 1.1rem 1rem;font-size:.8125rem;color:var(--deep-soft)}@media(max-width:760px){#engine{left:12px;right:12px;bottom:12px;max-width:none}}"; document.head.append(css);
  const show = (a, b) => { box.hidden = !a; box.children[0].textContent = a; box.children[1].textContent = b; };
  addEventListener("DOMContentLoaded", () => { document.body.append(box); const a = document.createElement("a"); a.className = "about-demo"; a.href = "../"; a.textContent = "Презентация проекта"; document.querySelector(".side-nav").append(a); });
  w.onmessage = ({data: m}) => {
    if (m.id) { const ok = wait.get(m.id); wait.delete(m.id); return ok(new Response(m.body, {status: m.status, headers: {"Content-Type": m.type}})); }
    if (m.step === 4) { ready = true; show(""); } else if (m.step < 0) { console.warn(m.text); show("Доступен просмотр", "Для дел, помощника и своего CSV нужен интернет: проверьте связь и обновите страницу."); } else show("Экраны уже работают", `${m.text}, шаг ${m.step} из 3. Дела, помощник и свой CSV включатся следом.`);
  };
  const ask = (method, url, body, name) => new Promise(ok => { const id = ++n; wait.set(id, ok); w.postMessage({id, method, url, body, name}, body ? [body] : []); });
  const look = {А: "A", В: "B", С: "C", Е: "E", Н: "H", К: "K", М: "M", О: "O", Р: "P", Т: "T", Х: "X", У: "Y"};
  const search = async q => { ids ||= await (await real("api/ids.json")).json(); q = q.toUpperCase().replace(/[\s_-]/g, "").replace(/[А-Я]/g, c => look[c] || c); if (q.length < 2) return []; const cut = i => i.replace(/(\D)0+(?=\d)/g, "$1"), key = cut(q); return ids.map(x => [x[0] === q ? 0 : cut(x[0]) === key ? 1 : x[0].includes(q) ? 2 : 9, x]).filter(x => x[0] < 9).sort((a, b) => a[0] - b[0] || (a[1][0] < b[1][0] ? -1 : 1)).slice(0, 8).map(([, x]) => ({id: x[0], kind: x[1], score: x[2]})); };
  const still = u => { const p = u.pathname.slice(1); return p.endsWith(".csv") ? p : p + (u.searchParams.get("depth") === "2" ? "~2" : "") + ".json"; };
  window.fetch = async (to, o = {}) => {
    if (typeof to !== "string" || !to.startsWith("/api/")) return real(to, o);
    const u = new URL(to, location.origin), post = o.method === "POST";
    if (!post && !live) { if (u.pathname === "/api/search" && !ready) return Response.json(await search(u.searchParams.get("q") || "")); if (u.pathname !== "/api/search") { const r = await real(still(u)).catch(() => null); if (r?.ok) return r; } }
    const body = post ? await new Response(o.body || "{}").arrayBuffer() : null, name = decodeURIComponent(o.headers?.["X-File-Name"] || ""), r = await ask(post ? "POST" : "GET", to, body, name);
    if (post && r.ok && u.pathname !== "/api/ask") live = true; return r;
  };
  addEventListener("click", async e => {
    const a = e.target.closest?.('a[href^="/api/"]'); if (!a) return; e.preventDefault(); const to = a.getAttribute("href"), pdf = to.endsWith(".pdf"), tab = pdf ? open("", "_blank") : null, url = URL.createObjectURL(await (await fetch(to)).blob());
    if (tab) tab.location = url; else { const d = document.createElement("a"); d.href = url; d.download = to.split("/").slice(-3).join("_").replace(/^_?api_/, ""); d.click(); }
  }, true);
})();
