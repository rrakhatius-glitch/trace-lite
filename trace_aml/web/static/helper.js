// Помощник: вопрос, какие инструменты вызваны, ответ по утверждениям со ссылками на объекты.
import {html, $, api, linked, kind, many} from "./lib.js";
let talk = null, busy = false;
const CASE = "case_";
export function helper(panel, button, where) {
  const here = () => { const [, k, id] = location.hash.split("/"); return ({t: {kind: "transaction", id}, a: {kind: "account", id}, net: id && {kind: "account", id}, c: {kind: "case", id}})[k] || {}; };
  const hints = () => { const h = here(); return h.kind === "account" ? [`Что известно про ${h.id}?`, "Кому он платил и кто платил ему?", "Есть ли обычное объяснение?"] : h.kind === "transaction" ? [`Почему ${h.id} отмечена?`, "Куда могли уйти деньги?", "Что говорит против?"] : h.kind === "case" ? ["Что спросить дальше?", "Какие версии проверяются?"] : ["С чего начать?", "Самые рискованные операции", "Что с возвратом через ACC0144?"]; };
  const open = async () => {
    panel.hidden = false; button.setAttribute("aria-expanded", "true"); document.body.classList.add("asking");
    if (!panel.childElementCount) { const s = (await api("state")).assistant; panel.innerHTML = html`<header><div><h2>Помощник</h2><p>${s.ai ? "Отвечает модель Claude" : "Отвечает по данным открытого файла"}, со ссылками на операции и счета. Решение принимает аналитик.</p></div><button class="link" id="shut">Закрыть</button></header><div id="talk" aria-live="polite"></div><form><label class="sr" for="q">Вопрос</label><textarea id="q" rows="2" placeholder="Спросите своими словами" maxlength="1500"></textarea><button class="go">Спросить</button></form>`; $("#shut").onclick = shut; $("form", panel).onsubmit = e => { e.preventDefault(); ask($("#q").value); }; $("#q").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask($("#q").value); } }; $("#talk").onclick = e => { const b = e.target.closest("[data-ask]"); if (b) ask(b.dataset.ask); }; suggest(); }
    $("#q").focus();
  };
  const suggest = () => { $(".hint", panel)?.remove(); $("#talk").insertAdjacentHTML("beforeend", html`<div class="hint">${hints().map(q => html`<button class="link" data-ask="${q}">${q}</button>`)}</div>`); };
  const shut = () => { panel.hidden = true; button.setAttribute("aria-expanded", "false"); document.body.classList.remove("asking"); button.focus(); };
  const args = a => Object.values(a).join(", ");
  async function ask(q) {
    q = q.trim(); if (!q || busy) return; busy = true; $("#q").value = ""; const t = $("#talk"); $(".hint", panel)?.remove(); t.insertAdjacentHTML("beforeend", html`<p class="mine">${q}</p><ul class="used"><li class="busy">Подбираю инструменты…</li></ul>`); t.scrollTop = t.scrollHeight; const used = t.lastElementChild;
    try {
      const r = await api("ask", {question: q, context: here(), conversation: talk}); talk = r.conversation;
      used.innerHTML = html`${r.tools.map(x => html`<li>${x.title}${args(x.args) ? html`: <span class="id">${args(x.args)}</span>` : ""}, ${many(x.records, "запись", "записи", "записей")}</li>`)}<li>${r.ai ? r.mode : "Подобрано из результатов анализа"}${r.rejected ? `. Отброшено без подтверждения: ${r.rejected}` : ""}</li>${r.note ? html`<li class="busy">${r.note} Ответ собран по правилам.</li>` : ""}`;
      t.insertAdjacentHTML("beforeend", html`<ul class="lines">${r.claims.map(c => html`<li>${kind(c.kind, c.kind_text)}<p>${linked(c.text)}</p></li>`)}</ul>${r.missing ? html`<p class="note soft" style="margin-top:.6rem">${r.missing}</p>` : ""}`);
    } catch (e) { used.innerHTML = html`<li class="busy">${e.message}</li>`; }
    busy = false; suggest(); used.previousElementSibling.scrollIntoView({block: "start"});
  }
  button.onclick = () => panel.hidden ? open() : shut(); addEventListener("keydown", e => { if (e.key === "Escape" && !panel.hidden) shut(); }); addEventListener("hashchange", () => { if (!panel.hidden && !busy) suggest(); }); return {open, ask};
}
