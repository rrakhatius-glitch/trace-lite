// Разметка с экранированием по умолчанию, запросы к серверу и общие мелочи.
class Safe extends String {}
const keep = v => /[а-я₸]/i.test(v) ? v.replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u00a0").replace(/ ₸/g, "\u00a0₸") : v;   // число не рвётся на строки
const esc = v => keep(String(v)).replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);
const put = v => v == null || v === false ? "" : v instanceof Safe ? v : Array.isArray(v) ? v.map(put).join("") : esc(v);
export const html = (s, ...v) => new Safe(s.reduce((a, x, i) => a + x + (i < v.length ? put(v[i]) : ""), ""));
export const $ = (q, e = document) => e.querySelector(q), $$ = (q, e = document) => [...e.querySelectorAll(q)];
export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

const memory = new Map();
export async function api(path, body) {
  if (body === undefined && memory.has(path)) return memory.get(path);
  let r;
  try { r = await fetch("/api/" + path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}); }
  catch { throw new Error("Сервер не отвечает. Проверьте, что программа запущена, и обновите страницу."); }
  const x = await r.json(); if (!r.ok) throw new Error(x.error);
  if (body === undefined && !path.startsWith("cases") && path !== "overview" && path !== "state") memory.set(path, x);
  return x;
}
export const forget = () => memory.clear();

const RU = new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 0});
export const n = v => RU.format(v), money = v => RU.format(Math.round(v)) + " ₸";
export const many = (k, a, b, c) => `${n(k)} ${k % 10 === 1 && k % 100 !== 11 ? a : k % 10 > 1 && k % 10 < 5 && (k % 100 < 12 || k % 100 > 14) ? b : c}`;
export const when = t => { const m = String(t).match(/(\d+)-(\d+)-(\d+)[ T](\d+:\d+)/); return m ? `${m[3]}.${m[2]} ${m[4]}` : t; };
export const ms = t => Date.parse(String(t).replace(" ", "T"));
export const cls = l => l === "высокий" ? "high" : l === "средний" ? "mid" : "low";
export const score = (v, l) => v == null ? html`<span class="soft">нет оценки</span>` : html`<span class="score ${cls(l)}" title="Балл ${v}, уровень ${l}. Черта на шкале: порог 70"><b>${Math.round(v)}</b><i style="--v:${v}%"></i></span>`;
export const level = l => html`<span class="level ${cls(l)}">${l}</span>`;
export const tx = i => html`<a class="id" href="#/t/${i}">${i}</a>`, acc = a => html`<a class="id" href="#/a/${a}">${a}</a>`;
export const ref = o => /^T\d/.test(o) ? tx(o) : acc(o);
export const join = (rows, by = ", ") => rows.map((x, i) => html`${i ? by : ""}${x}`);
export const linked = text => new Safe(esc(text).replace(/\b(T\d{6})\b/g, '<a class="id" href="#/t/$1">$1</a>').replace(/\b(ACC\d{4})\b/g, '<a class="id" href="#/a/$1">$1</a>'));
export const big = s => s ? s[0].toUpperCase() + s.slice(1) : "";
export const table = (head, rows, empty = "Записей нет.") => rows.length ? html`<div class="scroll"><table><thead><tr>${head.map(h => html`<th class="${h[1] || ""}">${h[0]}</th>`)}</tr></thead><tbody>${rows}</tbody></table></div>` : html`<p class="empty">${empty}</p>`;
export const kind = (k, t) => html`<span class="kind ${k}">${t}</span>`;

export const tip = {
  show(e, body) { const t = $("#tip"); t.innerHTML = body; t.hidden = false; const w = t.offsetWidth, h = t.offsetHeight; t.style.left = Math.min(innerWidth - w - 8, e.clientX + 14) + "px"; t.style.top = (e.clientY + h + 24 > innerHeight ? e.clientY - h - 10 : e.clientY + 16) + "px"; },
  hide() { $("#tip").hidden = true; }
};
