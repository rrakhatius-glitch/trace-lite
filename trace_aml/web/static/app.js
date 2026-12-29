import {html, $, $$, api, forget, tip} from "./lib.js";
import * as P from "./pages.js";
import {helper} from "./helper.js";

const NAV = [["Мониторинг", [["", "Обзор"], ["tx", "Операции"], ["acc", "Счета"]]], ["Анализ", [["net", "Сеть"], ["flows", "Маршруты"], ["k", "Признаки"], ["behaviour", "Поведение"]]], ["Расследование", [["cases", "Дела"], ["journal", "Журнал и отчёты"]]], ["Система", [["about", "Данные и методика"]]]], OF = {t: "tx", a: "acc", r: "flows", f: "k", s: "cases", c: "cases"};
const ROUTE = {"": P.overview, tx: P.transactions, t: P.transaction, acc: P.accounts, a: P.account, net: P.network, flows: P.flows, r: P.flow, k: P.typologies, f: P.finding, behaviour: P.behaviour, s: P.story, cases: P.cases, c: P.kase, journal: P.journal, about: P.about};
const page = $("#page"), trail = () => JSON.parse(sessionStorage.getItem("trail") || "[]"); let stop = null, turn = 0;

/** Путь расследования: какие объекты уже открыты, чтобы вернуться без поиска. */
function remember(title) { const h = location.hash, [, k, id] = h.split("/"); let t = trail(); if (id && !["k", "tx", "acc"].includes(k)) { t = t.filter(x => x[0] !== h); t.push([h, title]); t = t.slice(-7); sessionStorage.setItem("trail", JSON.stringify(t)); } $("#trail").innerHTML = t.length ? html`${t.map(([u, v]) => html`<a href="${u}" ${u === h ? new String('aria-current="page"') : ""}>${v}</a>`)}<button class="link" id="wipe">Очистить путь</button>` : ""; if ($("#wipe")) $("#wipe").onclick = () => { sessionStorage.removeItem("trail"); $("#trail").innerHTML = ""; }; }

async function show(keep) {
  const mine = ++turn, [, k = "", id] = location.hash.split("/").map(decodeURIComponent), make = ROUTE[k], y = scrollY; tip.hide();
  $("#nav").innerHTML = html`${NAV.map(([g, list]) => html`<p>${g}</p>${list.map(([u, t]) => html`<a href="#/${u}" ${(OF[k] ?? k) === u ? new String('aria-current="page"') : ""}>${t}${count[u] ? html`<span>${count[u]}</span>` : ""}</a>`)}`)}`;
  const wait = setTimeout(() => { if (mine === turn && !keep) page.innerHTML = html`<p class="wait">Загружаю…</p>`; }, 250);
  try { if (!make) throw new Error("Такой страницы нет."); const v = await make(id); if (mine !== turn) return; stop?.(); stop = null; page.innerHTML = v.body; document.title = `${v.title} — TRACE Lite`; remember(v.title); stop = v.after?.(page) || null; if (keep) scrollTo(0, y); else { scrollTo(0, 0); page.focus({preventScroll: true}); } }
  catch (e) { if (mine !== turn) return; console.error(e); page.innerHTML = html`<div class="head"><h1>Не получилось открыть</h1></div><div class="bad"><p>${e.message}</p><p><a href="#/">Вернуться к обзору</a></p></div>`; }
  finally { clearTimeout(wait); }
}
addEventListener("hashchange", () => show()); addEventListener("again", async () => { await source().catch(() => {}); show(true); });
document.addEventListener("click", e => { const r = e.target.closest("tr[data-go]"); if (r && !e.target.closest("a,button,input") && !String(getSelection())) location.hash = r.dataset.go; });

/** Какой файл открыт и загрузка другого. Прежний файл остаётся открытым, если новый не подошёл. */
const count = {};
async function source() {
  const o = await api("overview"), s = o.state; Object.assign(count, {tx: s.transactions, acc: s.accounts, k: "", cases: o.stories.length ? `${o.cases.length} из ${o.stories.length}` : ""}); $("#source").innerHTML = html`<b>${s.file}</b>${s.official ? "Конкурсный файл, сумма совпала" : "Свой файл"}<br><label for="file">Загрузить другой CSV</label><input class="sr" type="file" id="file" accept=".csv,text/csv">`;
  $("#file").onchange = async e => {
    const f = e.target.files[0]; if (!f) return; turn++; stop?.(); stop = null; page.innerHTML = html`<div class="head"><div><h1>Анализирую «${f.name}»</h1><p>Проверяю файл, считаю баллы, сеть, маршруты и признаки. Обычно это меньше минуты.</p></div></div>`; scrollTo(0, 0);
    try { const r = await fetch("/api/file", {method: "POST", headers: {"X-File-Name": encodeURIComponent(f.name)}, body: f}), x = await r.json(); if (!r.ok) throw new Error(x.error); forget(); sessionStorage.clear(); await source(); if (location.hash.length > 2) location.hash = "#/"; else show(); }
    catch (x) { page.innerHTML = html`<div class="head"><div><h1>Файл не открыт</h1><p>Прежний файл остаётся в работе.</p></div></div><div class="bad" role="alert">${x.message}</div><div class="acts"><button class="plain" id="back">Вернуться</button></div>`; $("#back").onclick = () => show(); $("#file").value = ""; }
  };
}

const find = $("#find"), found = $("#found"); let at = 0, rows = [];
const paint = () => { found.hidden = !rows.length; find.setAttribute("aria-expanded", rows.length > 0); found.innerHTML = html`${rows.map((r, i) => html`<li role="option" aria-selected="${i === at}" data-i="${i}"><span class="id">${r.id}</span>${r.score == null ? "" : html`<span class="num">${Math.round(r.score)}</span>`}</li>`)}`; };
const pick = i => { const r = rows[i]; if (r) { location.hash = `#/${r.kind === "account" ? "a" : "t"}/${r.id}`; find.value = ""; rows = []; paint(); find.blur(); } };
find.oninput = async () => { const q = find.value; at = 0; rows = q.trim().length > 1 ? await api("search?q=" + encodeURIComponent(q)) : []; if (q === find.value) paint(); };
find.onkeydown = e => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : -1) + rows.length) % (rows.length || 1); paint(); } else if (e.key === "Enter") pick(at); else if (e.key === "Escape") { rows = []; paint(); } };
found.onmousedown = e => { const li = e.target.closest("li"); if (li) { e.preventDefault(); pick(+li.dataset.i); } }; find.onblur = () => setTimeout(() => { rows = []; paint(); }, 100);
window.traceHelper = helper($("#helper"), $("#ask")); source().catch(() => {}).finally(() => show());
