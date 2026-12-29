"""Раздел экрана «Расследование»: показывает готовые ответы M08, M10, M12–M14 и M16. Сам ничего не считает, баллы редакции 9 не читает и не меняет."""
from __future__ import annotations

import tempfile

import pandas as pd
import streamlit as st

from . import advice_text, network_text, typology
from .case_log import Actor, CaseError
from .case_text import CHECK, NOT_VERDICT, VERSION_STATUS
from .m01_validation import summary, validate
from .m02_normalization import normalize
from .m09_flow import money
from .m13_cases import Cases, queue, subject
from .m14_orchestrator import Orchestrator
from .m16_report import Reports
from .parsing import FORMULA
from .pipeline import analyze_bytes
from .safe_text import markdown as md
from .scenario_catalog import NOT_PROOF, VERDICTS

DENSE = 20                                           # операций на счёт: на более плотных файлах поиск кругов может идти минуты


@st.cache_resource(show_spinner="Ищу истории и строю связи…", max_entries=2)
def _run(raw: bytes, name: str): return analyze_bytes(raw, name)


@st.cache_data(show_spinner="Собираю доказательства и отчёт…", max_entries=20)
def _case(_run, raw: bytes, run_id: str, story_id: str) -> dict:
    """Дело живёт во временной папке: на экране остаются совет, проверки и отчёт. Решения программа не записывает."""
    me = Actor("human", "analyst")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, Cases(folder) as c:
        i = c.open(subject(_run, story_id), me, "открыто на экране «Расследование»").case_id; c.move(i, "in_review", me, "взято на экране", assignee="analyst")
        guide = Orchestrator(c); case = guide.investigate(i, _run, raw, me, "проверить, есть ли обычное объяснение"); papers = Reports(c); made = papers.create(i, me, "отчёт с экрана")
        if bad := papers.verify(i): raise CaseError("Отчёт не прошёл проверку: " + "; ".join(bad))
        return dict(advice=guide.advice(i), checks=case.checks, hypotheses=case.hypotheses, evidence=len(case.evidence), pdf=made["pdf"].read_bytes(), json=made["json"].read_bytes(), name=made["pdf"].stem)


def _list(title: str, rows, none: str = ""):
    if rows or none: st.markdown(f"**{title}**\n" + ("\n".join(f"- {md(x['text'] if isinstance(x, dict) else x)}" for x in rows) or f"\n{none}"))


def _finding(f):
    b, k = typology.balance(f), typology.card(f.code)
    st.markdown(f"#### {k['title'].capitalize()} — {VERDICTS[f.verdict][0]}")
    st.markdown(md(f"Причина: {f.verdict_reason}."))
    left, right = st.columns(2)
    with left: _list("За", b["supports"], "Самостоятельных фактов нет."); _list("Только контекст, доводом не считается", b["context"])
    with right: _list("Против", b["against"], "В файле не найдено. Это не значит, что возражений нет."); _list("Чего не хватает", b["missing"])
    st.caption(md(b["conclusion"]))
    with st.expander(f"Как устроен признак {f.code} и почему он такой"):
        st.caption(md(f"Типология: {k['typology']}. Пороги экспертные: на размеченных данных они не проверены."))
        _list("Нужны все условия", (*k["conditions"], *k["windows"])); _list("Подкрепляют", tuple(k["facts"].values())); _list("Говорит об обычном случае", tuple(k["exclusions"].values())); _list("Ограничения", k["limits"])


def _study(run, raw, story):
    key = f"study_{run.run_id}_{story.story_id}"
    if not st.session_state.get(key):
        st.button("Собрать доказательства, вопросы и отчёт", key="collect", type="primary", on_click=st.session_state.update, args=({key: True},)); return
    try: x = _case(run, raw, run.run_id, story.story_id)
    except (CaseError, OSError, ValueError, RuntimeError) as e: st.error(md(f"Собрать не удалось: {e}")); return
    a = x["advice"]; st.markdown(f"**Следующий вопрос.** " + md(a["ranking"][0]["question"] if a["ranking"] else a["stop"]["text"]))
    with st.expander("Почему этот вопрос и что изменит ответ"): st.text(advice_text.advice(a))
    _list("Проверено по файлу", [f"{c['code']} {c['question']}: {CHECK[c['status']]}. {c['text']}" for c in x["checks"]])
    _list("Версии", [f"{h['statement'].rstrip('.')}: {VERSION_STATUS[h['status']]}" for h in x["hypotheses"]])
    c = st.columns(2)
    with c[0]: st.download_button("Скачать отчёт, PDF", x["pdf"], f"{x['name']}.pdf", "application/pdf", key="story_pdf")
    with c[1]: st.download_button("Скачать отчёт, JSON", x["json"], f"{x['name']}.json", "application/json", key="story_json")
    st.caption(f"Доказательств в отчёте: {x['evidence']}, числа сверены с источниками. {NOT_VERDICT} Дело с журналом и решением ведётся командой python -m trace\\_aml case.")


def _table(run, ids):
    """Excel выполнил бы ячейку «=1+1» из скачанной таблицы: перед таким значением ставится апостроф, как на странице баллов."""
    cell = lambda v: "'" + v if isinstance(v, str) and v.startswith(FORMULA) else v; ops = [run.dataset.by_id[i] for i in ids]
    st.dataframe(pd.DataFrame([{"Операция": cell(t.transaction_id), "Время": t.ts_local, "Отправитель": cell(t.sender_account_id), "Получатель": cell(t.receiver_account_id), "Сумма, ₸": t.amount_minor / 100} for t in ops]), hide_index=True, key="story_ops")


def show(raw: bytes, name: str):
    st.header("Расследование"); st.caption(f"{NOT_PROOF} Баллы редакции 9 от этого раздела не меняются.")
    checked = validate(raw)
    if not checked.accepted:
        st.error("Файл не принят, расчёт не выполнен."); st.markdown("\n".join(f"- {md(x)}" for x in summary(checked.issues))); return
    ds = normalize(checked)
    if len(ds.transactions) > DENSE * len(ds.accounts) and st.session_state.get("dense_ok") != (hash(raw), name):
        st.warning("В файле много операций на каждый счёт: расчёт может занять несколько минут."); st.button("Всё равно рассчитать", key="run_stories", on_click=st.session_state.update, args=({"dense_ok": (hash(raw), name)},)); return
    run = _run(raw, name); items = run.scenarios.stories.items
    if not items: st.info("Историй не найдено. Это не значит, что файл безопасен: проверены только девять форм."); return
    rows = {q["story_id"]: q for q in queue(run)}; label = lambda n: f"{n + 1}. {rows[items[n].story_id]['title']} — {VERDICTS[items[n].strongest][0]}, вошло {money(items[n].entered_minor)}, операций {len(items[n].transaction_ids)}"
    if st.session_state.get("story_of") != run.run_id: st.session_state.update(story_of=run.run_id, story=0)
    left, right = st.columns([5, 1], vertical_alignment="bottom")
    left.selectbox("История, по порядку проверки", range(len(items)), key="story", format_func=label, help="Сначала усиленные отметки, затем более крупные суммы. Это порядок очереди, а не оценка риска.")
    n = st.session_state.story; right.button("Следующая", key="next_story", disabled=n + 1 >= len(items), on_click=st.session_state.update, args=({"story": n + 1},))
    s = items[n]; st.markdown(md(f"{s.time_from} — {s.time_to}. Счета: {', '.join(s.account_ids[:12])}" + (f" и ещё {len(s.account_ids) - 12}" if len(s.account_ids) > 12 else "")))
    st.subheader("1. Что произошло"); _table(run, s.transaction_ids)
    st.subheader("2. Почему отмечено и что говорит против")
    for i in s.finding_ids: _finding(run.scenarios.by_id[i])
    st.subheader("3. Место счетов в сети"); mine = set(s.transaction_ids); roles = [x for a in s.account_ids for x in run.network.of(a) if mine & {*x.in_ids, *x.out_ids}]
    if not roles: st.markdown("Ни одно правило роли по этим операциям не выполнено.")
    for x in roles[:12]: st.markdown(f"**{md(x.account_id)}**\n" + "\n".join(f"- {md(t.strip())}" for t in network_text.role(x)))
    if len(roles) > 12: st.caption(f"Показаны 12 ролей из {len(roles)}.")
    st.subheader("4. Что проверить дальше"); _study(run, raw, s)
