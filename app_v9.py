"""TRACE Lite, редакция 9. Запуск: streamlit run app_v9.py
Интерфейс только показывает готовый расчёт trace_aml.scoring: проверка файла -> нормализация -> ядро редакции 9 -> паспорт и выгрузка.
Напрямую в trace_v9 файл не передаётся. Stage 5 (app.py, trace_lite) здесь не используется."""
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from trace_aml import safe_text
from trace_aml.m01_validation import summary, validate
from trace_aml.m02_normalization import normalize
from trace_aml.m03_quality import assess
from trace_aml.parsing import FORMULA
from trace_aml.pipeline import _dump
from trace_aml.scoring import score_bytes
from trace_aml.v9_cards import card as explain
from trace_v9 import SLICES, VERSION
from trace_v9 import network
from trace_v9.engine import ROLE_NOTE
from trace_v9.explain import money, ru, score

DEMO = Path(__file__).parent / "data" / "transactions.csv"
PAGES = ["Обзор", "Операции", "Счета", "Сеть"]
CUT = {v: k for k, v in SLICES.items()}
PLAIN = re.compile(r"(?:[^\W_]+(?:[ _-][^\W_]+)*)?")        # имя без знаков, которые Markdown мог бы принять за разметку

st.set_page_config(page_title="TRACE Lite, редакция 9", layout="wide")


@st.cache_resource(show_spinner="Проверяю файл и считаю баллы…", max_entries=4)
def run(raw: bytes, version: str, name: str):
    """Расчёт с паспортом, замечания M01 и M03 и признак «все имена в файле простые». Имя файла — часть ключа: оно записано в паспорте."""
    s = score_bytes(raw, name); plain = False; checked = validate(raw); issues = list(checked.issues)
    if s.result is not None:
        t = s.result.transactions
        plain = all(PLAIN.fullmatch(x) for c in ("transaction_id", "sender_account", "receiver_account", "channel", "city") for x in t[c].unique())
        issues += assess(normalize(checked), s.run_id).issues                          # возможные дубли и сомнительное время ищет M03
    return s, summary(issues), plain


def go(page, **state):
    st.session_state.page = page
    st.session_state.update(state)


def shown(x):
    return "оценить нельзя" if x is None or pd.isna(x) else score(x)


def md(text):
    """Имена, ID и города из файла — чужой текст: показываются буквально. Если все они простые, экранировать нечего."""
    return str(text) if plain else safe_text.markdown(text)


def sentence(text):
    """С заглавной буквы, кроме фраз, которые начинаются с номера счёта: его менять нельзя."""
    return md(text if text.startswith(tuple(a.index)) else text[0].upper() + text[1:])


def cells(frame):
    """Таблицу можно скачать её собственной кнопкой, и Excel выполнил бы ячейку «=1+1»: перед таким значением ставится апостроф."""
    return frame.assign(**{c: frame[c].map(lambda v: "'" + v if isinstance(v, str) and v.startswith(FORMULA) else v) for c in frame if frame[c].dtype.kind not in "biufM"}) if formulas else frame


def tx_table(t, key):
    """Оба балла всегда рядом; причина и уровень — для выбранного среза."""
    key = f"{key}_{hash((r.sha256, cut, tuple(t.transaction_id)))}"          # Streamlit помнит номер строки: другой набор строк — новый выбор
    show = t[["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "retro", "moment"]].assign(level=t[cut + "_level"], reason=t[cut + "_reason"])
    ev = st.dataframe(cells(show), hide_index=True, key=key, on_select="rerun", selection_mode="single-row", column_config={
        "transaction_id": "Операция", "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM.YYYY HH:mm"), "sender_account": "Отправитель", "receiver_account": "Получатель",
        "amount": st.column_config.NumberColumn("Сумма, ₸", format="localized"), "channel": "Канал", "city": "Город", "retro": st.column_config.NumberColumn("Ретроспектива", format="%.1f"),
        "moment": st.column_config.NumberColumn("На момент", format="%.1f"), "level": f"Уровень ({SLICES[cut].lower()})", "reason": st.column_config.TextColumn("Главное основание", width="large")})
    rows = ev.selection.rows
    return t.transaction_id.iloc[rows[0]] if rows and rows[0] < len(show) else None


def card(c):
    """Фактические основания одного среза."""
    st.markdown(f"**{SLICES[c['slice']]}: {score(c['score'])}, {c['level']}**")
    for kind, text in c["marks"]:
        (st.warning if kind == "unstable" else st.info)(md(text))
    for w in c["why"]:
        st.markdown(md(w))
    for e in c["counted"]:
        st.markdown(f"**{e['title']}, {ru(e['points'])} балла.** {sentence(e['lead'])}")
        st.markdown("\n".join(f"- {md(n)}: {md(v)}" + (f" — **{s}**" if s else "") for n, v, s in e["facts"]))
        for n in e["notes"]: st.markdown(f"- {md(n)}")
        st.caption(f"Сила: {md(e['formula'])}. " + ("Сравнение с операциями: " if e["name"] == "size" else "Операции-основания: ") + (md(", ".join(e["operations"])) or "нет"))
    if c.get("combination"): st.caption(md(c["combination"]))
    if c["other"]:
        st.markdown("Найдено, но баллов не добавило:")
        st.markdown("\n".join(f"- {e['title']}: {md(e['lead'])}. Причина: {md(e['zero'])}" for e in c["other"]))
    if c["checks"]:
        st.markdown("Проверено и не подтвердилось:")
        st.markdown("\n".join(f"- {md(x)}" for x in c["checks"]))
    if c["future"]:
        st.caption(f"На балл повлияли более поздние операции ({len(c['future'])}): {md(', '.join(c['future']))}")


# ---------- данные ----------
with st.sidebar:
    st.title("TRACE Lite")
    st.caption(f"Методология: {VERSION}.")
    up = st.file_uploader("CSV с операциями", type=["csv"], key="upload")
    st.caption("Если файл не выбран, открыт официальный демо-набор.")
raw, name = (up.getvalue(), up.name) if up else (DEMO.read_bytes(), DEMO.name)
scoring, notes, plain = run(raw, VERSION, name)
r, passport, files = scoring.result, scoring.passport, scoring.files
formulas = {"IN-I10", "IN-O04"} & set(passport["issues"]["by_code"])
give_passport = lambda: st.download_button("Скачать паспорт расчёта", _dump(passport), "passport.json", "application/json", key="download_passport", help="run_id, хэши файла, ядра и результатов, все пороги, состояние проверки")
if r is None:                                                # до ядра файл не дошёл
    if passport["status"] == "rejected": st.error(f"Файл «{safe_text.markdown(name)}» не принят, расчёт не выполнен.")
    else: st.error(md(f"Файл «{name}»: {passport['export']['reason']}."))
    for w in notes: st.markdown(f"- {md(w)}")
    with st.sidebar: give_passport()
    st.stop()
t, a = r.transactions, r.accounts
if st.session_state.get("sha") != r.sha256:  # новый набор: старый выбор не должен остаться на экране
    st.session_state.sha = r.sha256
    st.session_state.tx = t.sort_values("retro", ascending=False, kind="stable").transaction_id.iloc[0]
    st.session_state.acc = a.risk.fillna(-1).idxmax()
    st.session_state.scheme = None
    st.session_state.update(f_level=[], f_text="")            # фильтры прежнего файла тоже не переносятся
st.session_state.setdefault("page", PAGES[0])

with st.sidebar:
    st.radio("Раздел", PAGES, key="page")
    cut = CUT[st.radio("Срез", list(SLICES.values()), key="slice", help="На момент операции — только данные, известные тогда. Ретроспектива — весь файл, включая более поздние операции.")]
    if passport["export"]["allowed"]:
        st.download_button("Скачать кандидат (ретроспектива)", files["results.csv"], "results_candidate.csv", "text/csv", key="download")
        st.download_button("Скачать баллы на момент операции", files["as_of_time.csv"], "as_of_time.csv", "text/csv", key="download_moment")
    else: st.warning(md(passport["export"]["reason"][0].upper() + passport["export"]["reason"][1:] + "."))
    give_passport()
    st.caption(f"Набор: {safe_text.markdown(name)}, операций {len(t)}. Отпечаток {r.sha256[:12]}")
    st.caption(f"Расчёт {scoring.run_id}")
    st.caption("Балл — экспертный индекс для очереди проверки, а не вероятность преступления. Решение принимает аналитик.")
for w in notes:
    st.warning(md(w))
if formulas: st.info("В таблицах перед значениями, которые начинаются со знака формулы, стоит апостроф. В исходном файле его нет.")
S = r.schemes.set_index("scheme_id")
order = lambda c: a.sort_values(c, ascending=False, kind="stable", na_position="last").index.tolist()
acc_col = "risk" if cut == "retro" else "own"
acc_name = lambda n: f"{n}, {shown(a[acc_col][n])}"

# ---------- Обзор ----------
if st.session_state.page == "Обзор":
    st.header("Обзор")
    n = t[cut + "_level"].value_counts(); m = t.amount.sum()
    c = st.columns([2, 2, 3, 2, 2, 2])
    c[0].metric("Операций", f"{len(t)}"); c[1].metric("Счетов", f"{len(a)}"); c[2].metric("Общая сумма", money(round(m * 100)))
    for k, lv in enumerate(("высокий", "средний", "низкий")): c[3 + k].metric(f"{lv.capitalize()} риск", int(n.get(lv, 0)))
    st.caption(f"Срез: {SLICES[cut].lower()}")
    if cut == "retro":
        st.subheader("Схемы для проверки")
        q = r.schemes[r.schemes.retro >= 40].sort_values(["retro", "start"], ascending=[False, True])
        if q.empty: st.info("Схем со средним или высоким риском не найдено.")
        for s in q.itertuples():
            x, y, z = st.columns([1, 7, 2], vertical_alignment="center")
            x.markdown(f"**{score(s.retro)}**")
            y.markdown(f"**{s.title}.** {sentence(s.description)}  \n{len(s.operations)} опер., {s.start:%d.%m.%Y %H:%M}")
            z.button("Показать на графе", key=f"open_{s.scheme_id}", on_click=go, args=("Сеть",), kwargs=dict(scheme=s.scheme_id))
    else:
        st.info("Схемы собираются по всему месяцу и показаны только в ретроспективе. Ниже операции, заметные уже в момент перевода.")
        tx_table(t[t.moment >= 40].sort_values("moment", ascending=False, kind="stable"), "moment_table")
    st.subheader("Счета с наибольшим баллом")
    top = a[a[acc_col] >= 40].sort_values(acc_col, ascending=False).reset_index()
    st.dataframe(cells(top.assign(roles=top.roles.str.join(", "))[["account", acc_col, *(["source"] if cut == "retro" else ["own_operation"]), "roles"]]), hide_index=True, key="top_accounts", column_config={
        "account": "Счёт", acc_col: st.column_config.NumberColumn("Балл", format="%.1f"), "source": "Источник балла", "own_operation": "Операция", "roles": "Роли (нейтрально)"})

# ---------- Операции ----------
elif st.session_state.page == "Операции":
    st.header("Операции")
    c = st.columns([2, 2, 3])
    lv = c[0].multiselect("Уровень риска", ["высокий", "средний", "низкий"], key="f_level", placeholder="Все")
    text = c[1].text_input("Операция или счёт", key="f_text").strip().upper()
    how = c[2].radio("Порядок", ["Сначала рискованные", "Как в файле"], horizontal=True, key="f_order")
    f = t[t[cut + "_level"].isin(lv)] if lv else t
    if text:
        f = f[f[["transaction_id", "sender_account", "receiver_account"]].apply(lambda s: s.str.upper().str.contains(text, regex=False)).any(axis=1)]
    if how == "Сначала рискованные": f = f.sort_values(cut, ascending=False, kind="stable")
    st.caption(f"Показано {len(f)} из {len(t)}. Выберите строку, чтобы открыть карточку.")
    if picked := tx_table(f, "tx_table"): st.session_state.tx = picked
    x = r.transaction(st.session_state.tx)
    st.subheader(f"{md(x.transaction_id)}: ретроспектива {score(x.retro)}, на момент операции {score(x.moment)}")
    st.markdown(f"{x.timestamp:%d.%m.%Y %H:%M}, **{money(round(x.amount * 100))}**, {md(x.sender_account)} → {md(x.receiver_account)}, {md(x.channel)}, {md(x.city)}")
    for tab, k in zip(st.tabs(list(SLICES.values())), SLICES):
        with tab: card(explain(r, x.transaction_id, k))
    roles = [f"{S.title[s]}: {md(n)} — {S.roles[s][n]}" for s in x.scheme_ids for n in dict.fromkeys((x.sender_account, x.receiver_account)) if n in S.roles[s]]
    if roles:
        st.markdown("Роли счетов: " + "; ".join(roles) + ". " + ROLE_NOTE)
    b = st.columns(3)
    b[0].button(f"Отправитель {md(x.sender_account)}", on_click=go, args=("Счета",), kwargs=dict(acc=x.sender_account), key="to_sender")
    b[1].button(f"Получатель {md(x.receiver_account)}", on_click=go, args=("Счета",), kwargs=dict(acc=x.receiver_account), key="to_receiver")
    if x.scheme_ids:
        b[2].button("Схема на графе", on_click=go, args=("Сеть",), kwargs=dict(scheme=x.scheme_ids[0]), key="to_scheme")
        ids = {i for s in x.scheme_ids for i in S.operations[s]} - {x.transaction_id}
        st.markdown("**Связанные операции**")
        st.dataframe(cells(t[t.transaction_id.isin(ids)][["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "retro", "moment"]]), hide_index=True, key="linked")

# ---------- Счета ----------
elif st.session_state.page == "Счета":
    st.header("Счета")
    st.selectbox("Счёт", order(acc_col), key="acc", format_func=acc_name)
    x = a.loc[st.session_state.acc]
    st.subheader(f"{md(x.name)}: {shown(x.risk)}" + (f", {x.risk_level}" if x.risk_level != "не оценён" else ""))
    st.caption(f"Источник балла: {x.source}. Итог — большее из двух величин ниже.")
    c = st.columns(2)
    c[0].metric("Собственные действия, на момент операций", shown(x.own)); c[1].metric("Контекст получателя, ретроспектива", score(x.context))
    if pd.isna(x.own): st.markdown("Исходящих операций нет: собственные действия оценить нельзя.")
    elif x.own_operation:
        k = explain(r, x.own_operation, "moment")
        st.markdown(f"Наибольший балл собственных операций у **{md(x.own_operation)}**: " + "; ".join(f"{e['title'].lower()} — {md(e['lead'])}" for e in k["counted"]))
    else: st.markdown("Ни одна собственная операция не дала баллов.")
    if x.context > 0:
        st.markdown("На счёте остановились деньги схем: " + md(", ".join(dict.fromkeys(i for i, _, _ in r.ends[x.name]))))
        st.markdown("\n".join(f"- {md(n)}: **{'нет данных' if f is None else ru(100 * f) + '%'}**" for n, f in r.context_facts[x.name]))
        st.caption("Контекст описывает полученные деньги, а не поведение владельца.")
    if x.roles: st.markdown(f"Роли: {', '.join(x.roles)}. " + ROLE_NOTE)
    c = st.columns(3)
    c[0].metric("Исходящие", f"{x.out_count}", money(round(x.out_sum * 100)), delta_color="off", delta_arrow="off")
    c[1].metric("Входящие", f"{x.in_count}", money(round(x.in_sum * 100)), delta_color="off", delta_arrow="off")
    c[2].metric("Возраст к концу файла", "неизвестен" if pd.isna(x.age) else f"{int(x.age)} дн.")
    st.button("Показать связи", on_click=go, args=("Сеть",), kwargs=dict(scheme=None), key="to_net")
    if picked := tx_table(t[(t.sender_account == x.name) | (t.receiver_account == x.name)], f"acc_table_{x.name}"):
        st.button(f"Открыть {md(picked)}", on_click=go, args=("Операции",), kwargs=dict(tx=picked), key="open_tx")

# ---------- Сеть ----------
else:
    st.header("Сеть")
    sid = st.session_state.get("scheme")
    if sid:
        s = S.loc[sid]
        st.button("Перейти к связям счёта", on_click=go, args=("Сеть",), kwargs=dict(scheme=None), key="leave_scheme")
        st.subheader(s.title)
        st.markdown(sentence(s.description))
        st.markdown("Роли: " + "; ".join(f"{md(n)} — {v}" for n, v in s.roles.items()) + ". " + ROLE_NOTE)
        if cut == "moment": st.info("Состав схемы известен только в ретроспективе. Баллы на графе — на момент операций.")
        g = network.scheme_graph(r, sid); pos, sel = network.flow_layout(g), None
    else:
        c = st.columns([3, 2, 3])
        c[0].selectbox("Счёт", order(acc_col), key="acc", format_func=acc_name)
        depth = c[1].radio("Шагов", [1, 2], horizontal=True, key="depth")
        every = c[2].checkbox("На 2-м шаге показывать и счета с низким риском", key="show_all", disabled=depth == 1)
        sel = st.session_state.acc
        g, dist = network.ego(r, sel, depth, cut, risky_only=depth == 2 and not every)
        st.caption(f"Счетов на графе: {len(g)} из {len(network.neighbours(r, sel, depth))}. Входящих у {md(sel)}: {a.in_count[sel]}, исходящих: {a.out_count[sel]}. Срез: {SLICES[cut].lower()}.")
        pos = network.rings_layout(dist)
    ev = st.plotly_chart(safe_text.figure(g, pos, cut, sel), key=f"graph_{r.sha256[:8]}_{cut}_{sid}_{sel}_{len(g)}", on_select="rerun", selection_mode="points", config={"displaylogo": False, "scrollZoom": True})
    if hit := [p["customdata"][0] for p in ev.selection.points if p.get("customdata")]:
        st.markdown(f"Выбран **{md(hit[0])}**: {shown(a[acc_col][hit[0]])}")
        st.button(f"Открыть счёт {md(hit[0])}", on_click=go, args=("Счета",), kwargs=dict(acc=hit[0]), key="open_node")
    st.markdown("**Переводы на графе**")
    ids = {k for _, _, k in g.edges(keys=True)}
    if picked := tx_table(t[t.transaction_id.isin(ids)].sort_values("timestamp"), f"net_table_{r.sha256[:8]}_{sid}_{sel}_{len(g)}"):
        st.button(f"Открыть {md(picked)}", on_click=go, args=("Операции",), kwargs=dict(tx=picked), key="net_open_tx")
