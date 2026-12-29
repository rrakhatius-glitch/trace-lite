"""TRACE Lite. Запуск: streamlit run app.py
Интерфейс только показывает AnalysisResult; баллы, граф и экспорт берутся из одного объекта."""
from pathlib import Path

import pandas as pd
import streamlit as st

from trace_lite import DataError, analyze_bytes
from trace_lite import network, view
from trace_lite.explain import money
from trace_lite.export import results_csv

DEMO = Path(__file__).parent / "data" / "transactions.csv"
PAGES = ["Обзор", "Операции", "Счета", "Сеть"]
GROUP_NAMES = {"flow": "движение денег", "behaviour": "серия операций", "amount": "сумма", "new": "новый счёт"}

st.set_page_config(page_title="TRACE Lite", layout="wide")


@st.cache_resource(show_spinner="Проверяю файл и считаю риск…", max_entries=4)
def run(raw: bytes):
    return analyze_bytes(raw)


def go(page, **state):
    st.session_state.page = page
    st.session_state.update(state)


def tx_table(t, key):
    """Таблица операций; выбор строки открывает карточку."""
    show = t[["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city",
              "risk_score", "risk_level"]].assign(reason=t.reasons.str[0])
    ev = st.dataframe(show, hide_index=True, key=key, on_select="rerun", selection_mode="single-row", column_config={
        "transaction_id": "Операция", "timestamp": st.column_config.DatetimeColumn("Время", format="DD.MM.YYYY HH:mm"),
        "sender_account": "Отправитель", "receiver_account": "Получатель",
        "amount": st.column_config.NumberColumn("Сумма, ₸", format="localized"), "channel": "Канал", "city": "Город",
        "risk_score": st.column_config.NumberColumn("Риск", format="%.1f"), "risk_level": "Уровень",
        "reason": st.column_config.TextColumn("Главная причина", width="large")})
    rows = ev.selection.rows
    return show.transaction_id.iloc[rows[0]] if rows and rows[0] < len(show) else None


def reasons(items):
    for x in items:
        st.markdown(f"- {x}")


def parts(p, score):
    if p:
        st.caption("Как получен балл: " + "; ".join(f"{GROUP_NAMES[g]} {v:.2f}" for g, v in p.items())
                   + f". 100 × (1 − произведение (1 − сила)) = {score:g}")


# ---------- данные ----------
with st.sidebar:
    st.title("TRACE Lite")
    up = st.file_uploader("CSV с операциями", type=["csv"], key="upload")
    st.caption("Если файл не выбран, открыт официальный демо-набор.")
raw, name = (up.getvalue(), up.name) if up else (DEMO.read_bytes(), DEMO.name)
try:
    r = run(raw)
except DataError as e:
    st.error(f"Файл «{name}» не принят, расчёт не выполнен.")
    for p in e.problems:
        st.markdown(f"- {p}")
    st.stop()

if st.session_state.get("sha") != r.sha256:  # новый набор: старый выбор не должен остаться на экране
    st.session_state.sha = r.sha256
    st.session_state.tx = r.transactions.sort_values("risk_score", ascending=False, kind="stable").transaction_id.iloc[0]
    st.session_state.acc = r.accounts.risk_score.idxmax()
    st.session_state.scheme = None
st.session_state.setdefault("page", PAGES[0])
t, a = r.transactions, r.accounts

with st.sidebar:
    st.radio("Раздел", PAGES, key="page")
    st.download_button("Скачать results.csv", results_csv(r), "results.csv", "text/csv", key="download")
    st.caption(f"Набор: {name}, {len(t)} операций. Отпечаток {r.sha256[:12]}")
    st.caption("Балл — сигнал для проверки, а не доказательство нарушения. Решение принимает аналитик.")
for w in r.warnings:
    st.warning(w)

# ---------- Обзор ----------
if st.session_state.page == "Обзор":
    st.header("Обзор")
    n = t.risk_level.value_counts()
    c = st.columns([2, 2, 3, 3, 3])
    c[0].metric("Операций", f"{len(t)}")
    c[1].metric("Счетов", f"{len(a)}")
    c[2].metric("Общая сумма", money(t.amount.sum()))
    c[3].metric("Высокий риск (70–100)", int(n.get("высокий", 0)))
    c[4].metric("Средний риск (40–69)", int(n.get("средний", 0)))
    st.subheader("Схемы для проверки")
    q = r.schemes[(r.schemes.risk_score >= 40) & ~r.schemes.rule.isin(["amount", "rare"])].sort_values(
        ["risk_score", "start"], ascending=[False, True])
    # Кольцо и цепочка из тех же операций — одна схема, а не две задачи аналитику.
    ringed = [set(i) for i in q.transaction_ids[q.rule == "ret"]]
    q = q[[rule != "chain" or not any(set(i) <= x for x in ringed) for rule, i in zip(q.rule, q.transaction_ids)]]
    if q.empty:
        st.info("Схем со средним или высоким риском не найдено.")
    for s in q.itertuples():
        x, y, z = st.columns([1, 7, 2], vertical_alignment="center")
        x.markdown(f"**{s.risk_score:g}**")
        y.markdown(f"**{s.title}.** {s.description}  \n{len(s.transaction_ids)} опер., {s.start:%d.%m.%Y %H:%M}")
        z.button("Показать на графе", key=f"open_{s.scheme_id}", on_click=go, args=("Сеть",), kwargs=dict(scheme=s.scheme_id))
    st.subheader("Счета с наибольшим риском")
    top = a[a.risk_score >= 40].sort_values("risk_score", ascending=False).reset_index()
    st.dataframe(top.assign(roles=top.roles.str.join(", "))[["account", "risk_score", "risk_level", "roles"]], hide_index=True,
                 column_config={"account": "Счёт", "risk_score": "Риск", "risk_level": "Уровень", "roles": "Роли"})

# ---------- Операции ----------
elif st.session_state.page == "Операции":
    st.header("Операции")
    c = st.columns([2, 2, 3])
    lv = c[0].multiselect("Уровень риска", ["высокий", "средний", "низкий"], key="f_level", placeholder="Все")
    text = c[1].text_input("Операция или счёт", key="f_text").strip().upper()
    order = c[2].radio("Порядок", ["Сначала рискованные", "Как в файле"], horizontal=True, key="f_order")
    f = t[t.risk_level.isin(lv)] if lv else t
    if text:
        f = f[f[["transaction_id", "sender_account", "receiver_account"]].apply(
            lambda s: s.str.upper().str.contains(text, regex=False)).any(axis=1)]
    if order == "Сначала рискованные":
        f = f.sort_values("risk_score", ascending=False, kind="stable")
    st.caption(f"Показано {len(f)} из {len(t)}. Выберите строку, чтобы открыть карточку.")
    if picked := tx_table(f, "tx_table"):
        st.session_state.tx = picked
    x = r.transaction(st.session_state.tx)
    st.subheader(f"{x.transaction_id}: риск {x.risk_score:g}, {x.risk_level}")
    st.markdown(f"{x.timestamp:%d.%m.%Y %H:%M}, **{money(x.amount)}**, {x.sender_account} → {x.receiver_account}, {x.channel}, {x.city}")
    reasons(x.reasons)
    parts(x.score_parts, x.risk_score)
    if x.return_contribution > 0:
        st.info(f"Вклад признака «Возврат к источнику»: +{x.return_contribution:g} балла. "
                f"Без него было бы {x.risk_score - x.return_contribution:g}.")
    st.markdown(f"Риск отправителя **{x.sender_risk:g}**, риск получателя **{x.receiver_risk:g}**. "
                "Они считаются по собственной роли каждого счёта, а не по баллу операции.")
    if x.sender_possible_victim:
        st.info("Отправитель может быть пострадавшим: дальнейшее движение денег не повышает риск его счёта.")
    b = st.columns(3)
    b[0].button(f"Отправитель {x.sender_account}", on_click=go, args=("Счета",), kwargs=dict(acc=x.sender_account), key="to_sender")
    b[1].button(f"Получатель {x.receiver_account}", on_click=go, args=("Счета",), kwargs=dict(acc=x.receiver_account), key="to_receiver")
    linked = [s for s in x.scheme_ids if r.schemes.set_index("scheme_id").rule[s] not in ("amount", "rare")]
    if linked:
        b[2].button("Схема на графе", on_click=go, args=("Сеть",), kwargs=dict(scheme=linked[0]), key="to_scheme")
        ids = {i for s in linked for i in r.schemes.set_index("scheme_id").transaction_ids[s]} - {x.transaction_id}
        st.markdown("**Связанные операции**")
        st.dataframe(t[t.transaction_id.isin(ids)][["transaction_id", "timestamp", "sender_account", "receiver_account",
                                                    "amount", "risk_score"]], hide_index=True, key="linked")

# ---------- Счета ----------
elif st.session_state.page == "Счета":
    st.header("Счета")
    names = a.sort_values("risk_score", ascending=False, kind="stable").index.tolist()
    st.selectbox("Счёт", names, key="acc", format_func=lambda n: f"{n}, риск {a.risk_score[n]:g}")
    x = a.loc[st.session_state.acc]
    st.subheader(f"{x.name}: риск {x.risk_score:g}, {x.risk_level}")
    reasons(x.reasons)
    parts(x.score_parts, x.risk_score)
    if x.possible_victim:
        st.info("Возможный пострадавший: чужие действия после его перевода не повышают риск этого счёта.")
    if x.return_contribution > 0:
        st.info(f"Вклад признака «Возврат к источнику»: +{x.return_contribution:g} балла.")
    c = st.columns(3)
    c[0].metric("Исходящие", f"{x.out_count}", money(x.out_sum), delta_color="off", delta_arrow="off")
    c[1].metric("Входящие", f"{x.in_count}", money(x.in_sum), delta_color="off", delta_arrow="off")
    c[2].metric("Возраст счёта", "неизвестен" if pd.isna(x.min_age_days) else f"{x.min_age_days:.0f} дн")
    st.button("Показать связи", on_click=go, args=("Сеть",), kwargs=dict(scheme=None), key="to_net")
    if picked := tx_table(t[(t.sender_account == x.name) | (t.receiver_account == x.name)], f"acc_table_{x.name}"):
        st.button(f"Открыть {picked}", on_click=go, args=("Операции",), kwargs=dict(tx=picked), key="open_tx")

# ---------- Сеть ----------
else:
    st.header("Сеть")
    sid = st.session_state.get("scheme")
    if sid:
        s = r.schemes.set_index("scheme_id").loc[sid]
        st.button("Перейти к связям счёта", on_click=go, args=("Сеть",), kwargs=dict(scheme=None), key="leave_scheme")
        st.subheader(s.title)
        st.markdown(s.description)
        g = network.scheme_graph(r, sid)
        for p in s.paths:
            st.markdown("Маршрут: " + " → ".join(network.route(r, p)))
        pos, sel = view.flow_layout(g), None
    else:
        names = a.sort_values("risk_score", ascending=False, kind="stable").index.tolist()
        c = st.columns([3, 2, 3])
        c[0].selectbox("Счёт", names, key="acc", format_func=lambda n: f"{n}, риск {a.risk_score[n]:g}")
        depth = c[1].radio("Шагов", [1, 2], horizontal=True, key="depth")
        every = c[2].checkbox("На 2-м шаге показывать и счета с низким риском", key="show_all", disabled=depth == 1)
        sel = st.session_state.acc
        g, dist = network.ego(r, sel, depth, risky_only=depth == 2 and not every)
        full = len(network.neighbours(r, sel, depth))
        st.caption(f"Счетов на графе: {len(g)} из {full}. Входящих у {sel}: {a.in_count[sel]}, исходящих: {a.out_count[sel]}.")
        pos = view.rings_layout(dist)
    ev = st.plotly_chart(view.figure(g, pos, sel), key=f"graph_{sid}_{sel}_{len(g)}", on_select="rerun", selection_mode="points",
                         config={"displaylogo": False, "scrollZoom": True})
    hit = [p["customdata"][0] for p in ev.selection.points if p.get("customdata")]
    if hit:
        n = hit[0]
        st.markdown(f"Выбран **{n}**: риск {a.risk_score[n]:g}. {a.reasons[n][0]}")
        st.button(f"Открыть счёт {n}", on_click=go, args=("Счета",), kwargs=dict(acc=n), key="open_node")
    st.markdown("**Переводы на графе**")
    ids = {k for _, _, k in g.edges(keys=True)}
    if picked := tx_table(t[t.transaction_id.isin(ids)].sort_values("timestamp"), f"net_table_{sid}_{sel}_{len(g)}"):
        st.button(f"Открыть {picked}", on_click=go, args=("Операции",), kwargs=dict(tx=picked), key="net_open_tx")
