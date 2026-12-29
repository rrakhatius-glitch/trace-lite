"""Экран против Result: каждое число и основание берётся из того же объекта."""
import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from conftest import ROOT, other_file
from trace_v9 import analyze_bytes
from trace_v9.explain import score


@pytest.fixture(scope="module")
def app():
    at = AppTest.from_file(str(ROOT / "app_v9.py"), default_timeout=60).run(); assert not at.exception
    return at


def page(at, name, **state):
    for k, v in state.items(): at.session_state[k] = v
    at.session_state["page"] = name; at.run(); assert not at.exception, at.exception
    return at


def words(at): return "\n".join(str(x.value) for k in ("header", "subheader", "markdown", "caption", "info", "warning") for x in getattr(at, k))


def cut(at, name): at.sidebar.radio(key="slice").set_value(name).run(); assert not at.exception


def test_overview_and_slices(app, official):
    page(app, "Обзор"); cut(app, "Ретроспектива"); m = {x.label: x.value for x in app.metric}
    assert (m["Операций"], m["Счетов"], m["Высокий риск"], m["Средний риск"], m["Низкий риск"], m["Общая сумма"]) == ("1000", "205", "76", "23", "901", "52 570 190 ₸")
    assert len([b for b in app.button if (b.key or "").startswith("open_V")]) == (official.schemes.retro >= 40).sum() == 16
    cut(app, "На момент операции"); m = {x.label: x.value for x in app.metric}; assert (m["Высокий риск"], m["Средний риск"], m["Низкий риск"]) == ("23", "31", "946")
    assert not [b for b in app.button if (b.key or "").startswith("open_V")] and len(app.dataframe[0].value) == 54
    cut(app, "Ретроспектива")


def test_all_1000_rows_in_both_slices(app, official):
    t = official.transactions; page(app, "Операции"); app.radio(key="f_order").set_value("Как в файле").run()
    for name, c in (("Ретроспектива", "retro"), ("На момент операции", "moment")):
        cut(app, name); s = app.dataframe[0].value
        assert s.transaction_id.tolist() == t.transaction_id.tolist() and s.retro.tolist() == t.retro.tolist() and s.moment.tolist() == t.moment.tolist()
        assert s.level.tolist() == t[c + "_level"].tolist() and s.reason.tolist() == t[c + "_reason"].tolist()
    cut(app, "Ретроспектива"); app.radio(key="f_order").set_value("Сначала рискованные").run()


def check_card(app, official, tid):
    x = official.transaction(tid); page(app, "Операции", tx=tid); text = words(app)
    assert f"{tid}: ретроспектива {score(x.retro)}, на момент операции {score(x.moment)}" in text
    for tab, k in zip(app.tabs, ("retro", "moment")):
        c = official.card(tid, k); shown = "\n".join(str(v.value) for n in ("markdown", "caption", "info", "warning") for v in getattr(tab, n))
        assert score(c["score"]) in shown and c["level"] in shown
        for e in c["counted"]:
            assert e["lead"][1:] in shown and e["formula"] in shown and all(v in shown for _, v, _ in e["facts"]) and all(o in shown for o in e["operations"])
        for e in c["other"]: assert e["lead"] in shown and e["zero"] in shown
        for v in [*c["why"], *c["checks"], *(m for _, m in c["marks"])]: assert v in shown
        assert all(o in shown for o in c["future"]) and (k == "retro" or "более поздние" not in shown)


@pytest.mark.parametrize("block", range(4))
def test_cards_of_all_high_and_medium(app, official, block):
    t = official.transactions; ids = [*t[(t.retro >= 40) | (t.moment >= 40)].transaction_id, "T000569", *t[t.retro == 0].transaction_id[::60], *t[(t.retro > 0) & (t.retro < 40)].transaction_id[::3]]
    assert len(ids) >= 120
    for tid in ids[block::4]: check_card(app, official, tid)


def test_t000569_on_screen(app):
    page(app, "Операции", tx="T000569"); assert any("Уровень неустойчив" in w.value and "36,9 до 40,7" in w.value for w in app.warning) and "T000569: ретроспектива 36,9, на момент операции 36,9" in words(app)


@pytest.mark.parametrize("block", range(4))
def test_all_205_accounts(app, official, block):
    names = official.accounts.index.tolist(); assert len(names) == 205
    for a in names[block::4]:
        x = official.accounts.loc[a]; page(app, "Счета", acc=a); text = words(app); m = {v.label: v.value for v in app.metric}
        want = "оценить нельзя" if pd.isna(x.risk) else score(x.risk); assert f"{a}: {want}" in text and x.source in text
        assert m["Собственные действия, на момент операций"] == ("оценить нельзя" if pd.isna(x.own) else score(x.own)) and m["Контекст получателя, ретроспектива"] == score(x.context)
        if x.own_operation: assert x.own_operation in text and official.card(x.own_operation, "moment")["counted"][0]["lead"] in text
        for r in x.roles: assert r in text and "не доказывает нарушения" in text


def test_graph_pages(app, official):
    for s in official.schemes.itertuples():
        page(app, "Сеть", scheme=s.scheme_id); text = words(app); assert all(f"{n} — {r}" in text for n, r in s.roles.items()) and set(app.dataframe[0].value.transaction_id) == set(s.operations)
    page(app, "Сеть", scheme=None, acc="ACC0188"); assert "18 из 18" in words(app)
    app.radio(key="depth").set_value(2).run(); app.checkbox(key="show_all").check().run(); assert not app.exception and "126 из 126" in words(app)


def test_navigation(app):
    page(app, "Операции", tx="T000381"); app.button(key="to_scheme").click().run(); assert app.session_state["page"] == "Сеть" and "Возврат к источнику" in words(app)
    page(app, "Операции", tx="T000381"); app.button(key="to_receiver").click().run(); assert app.session_state["page"] == "Счета" and "ACC0071" in app.subheader[0].value


def test_upload_replaces_everything(official):
    at = AppTest.from_file(str(ROOT / "app_v9.py"), default_timeout=60).run(); new = analyze_bytes(other_file())
    page(at, "Операции", tx="T000569"); at.text_input(key="f_text").set_value("T000214").run(); at.file_uploader(key="upload").set_value(("other.csv", other_file(), "text/csv")).run(); assert not at.exception
    assert at.text_input(key="f_text").value == ""
    at.radio(key="f_order").set_value("Как в файле").run(); s = at.dataframe[0].value; assert s.retro.tolist() == new.transactions.retro.tolist() and s.moment.tolist() == new.transactions.moment.tolist() and len(s) == 400
    top = new.transactions.sort_values("retro", ascending=False, kind="stable").transaction_id.iloc[0]; assert at.session_state["tx"] == top and new.sha256[:12] in "".join(c.value for c in at.sidebar.caption)
    at.file_uploader(key="upload").set_value(("bad.csv", b"a,b\n1,2\n", "text/csv")).run(); assert not at.exception and "не принят" in at.error[0].value and not at.dataframe and not at.metric
    at.file_uploader(key="upload").set_value(None).run(); at.sidebar.radio(key="page").set_value("Операции").run(); at.radio(key="f_order").set_value("Как в файле").run()
    assert at.dataframe[0].value.retro.tolist() == official.transactions.retro.tolist()


def test_no_probability_or_accusation_wording(app):
    for name in ("Обзор", "Операции", "Счета", "Сеть"):
        page(app, name); text = words(app).lower(); assert not re.search(r"мошенник|преступник|отмыв", text)
        for m in re.finditer("вероятност", text): assert text[max(0, m.start() - 10):m.start()].strip().endswith(("не", "а не"))


@pytest.mark.parametrize("fixed", [False, True])
def test_selected_row_does_not_jump_to_another_operation(monkeypatch, fixed):
    """Streamlit хранит выбор как номер строки по ключу таблицы. Старый вариант (ключ один на все срезы и фильтры) обязан ошибаться, новый — нет."""
    from types import SimpleNamespace as N
    import streamlit as st
    chosen, seen, draw = {}, [], st.dataframe

    def table(data, key=None, on_select=None, selection_mode=None, **kw):
        draw(data, **kw)
        if on_select: seen.append(key); return N(selection=N(rows=chosen.get(key, [])))
    monkeypatch.setattr(st, "dataframe", table)
    src = (ROOT / "app_v9.py").read_text(encoding="utf-8"); line = [x for x in src.splitlines() if x.strip().startswith('key = f"{key}_')]; assert len(line) == 1
    src = src.replace("Path(__file__).parent", f"Path(r'{ROOT}')")
    at = AppTest.from_string(src if fixed else src.replace(line[0], ""), default_timeout=60).run(); page(at, "Операции")
    chosen[seen[-1]] = [3]; at.run(); first = at.session_state["tx"]; assert first == at.dataframe[0].value.transaction_id.iloc[3]
    cut(at, "На момент операции"); assert (at.session_state["tx"] == first) is fixed
    if fixed:
        at.radio(key="f_order").set_value("Как в файле").run(); assert at.session_state["tx"] == first
        at.text_input(key="f_text").set_value("ACC0188").run(); assert at.session_state["tx"] == first and not at.exception
