"""Экран app_v9.py идёт по единому пути: M01 -> M02 -> быстрое ядро -> v9_cards -> безопасная выгрузка. Проверяется сам экран (AppTest)."""
import csv
import hashlib
import io
import json
import re

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import trace_v9
from official_file import ROOT, official_bytes, official_rows
from rulekit import D, H, history, rows, to_bytes
from test_bad_files import FILES, expected
from trace_aml import safe_text, scoring, v9_cards
from trace_aml.scoring import check_folder, score_bytes
from trace_v9.explain import score

PAGES = ["Обзор", "Операции", "Счета", "Сеть"]
digest = lambda b: hashlib.sha256(b).hexdigest()
flow = [(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c"), (50, "C", "D", 180_000, "d")]


@pytest.fixture
def saved(monkeypatch):
    """Что именно отдают кнопки скачивания: {ключ: (имя, байты)} последнего показа."""
    out, real = {}, st.download_button
    def button(label, data, file_name=None, *a, key=None, **k): out[key] = (file_name, bytes(data)); return real(label, data, file_name, *a, key=key, **k)
    monkeypatch.setattr(st, "download_button", button); return out


def start(): at = AppTest.from_file(str(ROOT / "app_v9.py"), default_timeout=60).run(); assert not at.exception, at.exception; return at


def upload(at, raw, name="x.csv"): at.file_uploader(key="upload").set_value((name, raw, "text/csv")).run(); assert not at.exception, at.exception; return at


def page(at, name, **state):
    for k, v in state.items(): at.session_state[k] = v
    at.session_state["page"] = name; at.run(); assert not at.exception, at.exception; return at


def cut(at, name): at.sidebar.radio(key="slice").set_value(name).run(); assert not at.exception


def texts(at): return [str(x.value) for k in ("header", "subheader", "markdown", "caption", "info", "warning", "error") for x in getattr(at, k)] + [str(b.label) for b in at.button]


def plain(s): return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", s).replace(safe_text.JOIN, "")      # как текст выглядит на экране


def shown(at): return plain("\n".join(texts(at)))


def renamed(names, ops=flow, **more): t = to_bytes([dict(r, sender_account=names.get(r["sender_account"], r["sender_account"]), receiver_account=names.get(r["receiver_account"], r["receiver_account"]), **more) for r in rows(ops)]); return t


# --- экран действительно пользуется новым путём
def test_screen_goes_through_the_new_path_and_never_the_old_one(monkeypatch):
    st.cache_resource.clear(); calls = []
    def spy(owner, name, tag): real = getattr(owner, name); monkeypatch.setattr(owner, name, lambda *a, **k: (calls.append(tag), real(*a, **k))[1])
    for module, name in ((trace_v9, "analyze_bytes"), (trace_v9, "analyze_file"), (trace_v9.io, "load_bytes"), (trace_v9.engine, "analyze"), (trace_v9.export, "candidate_csv"), (trace_v9.network, "scheme_graph")):
        if name != "scheme_graph" and hasattr(module, name): monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail("старый путь"))
    spy(scoring.m01, "validate", "M01"); spy(scoring.m02, "normalize", "M02"); spy(scoring, "analyze", "ядро"); spy(v9_cards, "card", "карточка"); spy(safe_text, "figure", "граф")
    at = start(); assert calls.index("M01") < calls.index("M02") < calls.index("ядро") and calls.count("ядро") == 1 and "карточка" not in calls
    page(at, "Операции"); assert calls.count("карточка") == 2; page(at, "Сеть"); assert calls.count("граф") == 1
    calls.clear(); upload(at, to_bytes(rows(flow))); assert "M01" in calls and calls.count("ядро") == 1


def test_rejected_file_never_reaches_the_core(monkeypatch, saved):
    at = start(); monkeypatch.setattr(scoring, "analyze", lambda ds: pytest.fail("ядро получило отклонённый файл")); st.cache_resource.clear(); saved.clear()
    bad = to_bytes([dict(rows(flow)[0], amount="1e400"), *rows(flow)[1:]]); upload(at, bad, "плохой.csv")
    assert "не принят" in at.error[0].value and "IN-A" in shown(at) and "amount" in shown(at) and "строки: 2" in shown(at)
    assert not at.metric and not at.dataframe and not at.sidebar.radio and set(saved) == {"download_passport"}
    p = json.loads(saved["download_passport"][1]); assert p["status"] == "rejected" and p["files"] == {} and p["results"] is None and p["file"]["sha256"] == digest(bad)


@pytest.mark.parametrize("part", range(4))
def test_every_bad_file_on_the_screen(part):
    at = start()
    for k, ((group, name, raw, *_), (_, accepted, codes)) in list(enumerate(zip(FILES, expected())))[part::4]:
        upload(at, raw, f"{k}.csv"); text = shown(at)
        if accepted:
            assert not at.error and at.metric, name
            for p in PAGES[1:]: page(at, p)
            page(at, "Обзор")
        else: assert "не принят" in at.error[0].value and not at.metric and not at.dataframe, name
        assert all(c in text for c in codes), (name, codes, text)


# --- официальный набор
def test_official_numbers_and_downloads(saved):
    at = start(); page(at, "Операции"); at.radio(key="f_order").set_value("Как в файле").run(); s = at.dataframe[0].value
    official = {r["transaction_id"]: float(r["risk_score"]) for r in csv.DictReader(io.StringIO((ROOT / "results.csv").read_text(encoding="utf-8")))}
    assert len(s) == 1000 and dict(zip(s.transaction_id, s.retro)) == official
    assert saved["download"][1] == (ROOT / "results.csv").read_bytes()
    moment = {r["transaction_id"]: float(r["risk_score"]) for r in csv.DictReader(io.StringIO(saved["download_moment"][1].decode()))}; assert moment == dict(zip(s.transaction_id, s.moment))
    assert saved["download_moment"][1] == trace_v9.export.candidate_csv(trace_v9.analyze_bytes(official_bytes()), "moment")


def test_downloaded_passport_describes_the_downloaded_files(saved, tmp_path):
    at = start(); p = json.loads(saved["download_passport"][1]); s = score_bytes(official_bytes(), "transactions.csv")
    assert p["run_id"] == s.run_id and p["run_id"] in shown(at) and p["official"] is True and p["status"] == "accepted" and p["file"]["sha256"] == digest(official_bytes())
    assert p["files"]["results.csv"]["sha256"] == digest(saved["download"][1]) and p["files"]["as_of_time.csv"]["sha256"] == digest(saved["download_moment"][1])
    assert p["params"] == json.loads(json.dumps(s.passport["params"])) and len(p["params"]["inside_code"]) == len(scoring.THRESHOLDS) and p["engine"]["core_is_approved"]
    for name, key in (("results.csv", "download"), ("as_of_time.csv", "download_moment"), ("passport.json", "download_passport")): (tmp_path / name).write_bytes(saved[key][1])
    assert check_folder(tmp_path, official_bytes()) == []


def test_same_bytes_under_another_name_keep_the_run_but_not_the_name(saved):
    at = start(); upload(at, to_bytes(rows(flow)), "один.csv"); a = json.loads(saved["download_passport"][1]); upload(at, to_bytes(rows(flow)), "два.csv"); b = json.loads(saved["download_passport"][1])
    assert a["run_id"] == b["run_id"] and (a["file"]["name"], b["file"]["name"]) == ("один.csv", "два.csv")


# --- карточки
def check_card(at, r, tid):
    page(at, "Операции", tx=tid)
    for tab, k in zip(at.tabs, ("retro", "moment")):
        c = v9_cards.card(r, tid, k); text = plain("\n".join(str(v.value) for n in ("markdown", "caption", "info", "warning") for v in getattr(tab, n)))
        assert f"{score(c['score'])}, {c['level']}" in text
        for e in c["counted"]: assert e["lead"][1:] in text and e["formula"] in text and all(v in text for _, v, _ in e["facts"]) and all(o in text for o in e["operations"])
        for line in [*c["why"], *c["checks"], *(m for _, m in c["marks"]), *(e["zero"] for e in c["other"])]: assert line in text, (tid, k, line)


@pytest.mark.parametrize("part", range(4))
def test_cards_of_the_official_file(part):
    at = start(); r = score_bytes(official_bytes()).result; t = r.transactions
    changed = [i for i in t.transaction_id if any(r.card(i, k) != v9_cards.card(r, i, k) for k in ("retro", "moment"))]
    ids = list(dict.fromkeys([*t[(t.retro >= 40) | (t.moment >= 40)].transaction_id, *changed[::12], *t[t.retro < 40].transaction_id[::60]])); assert len(ids) > 120
    for i in ids[part::4]: check_card(at, r, i)


def test_corrected_reasons_are_on_the_screen():
    at = start(); series = history("N", 25_000, 5) + [(k, "N", f"R{k}", 500_000, f"s{k}") for k in range(8)]
    page(upload(at, to_bytes(rows(series))), "Операции", tx="s0"); text = plain("\n".join(x.value for x in at.tabs[0].markdown)); assert "Балл дают вместе" in text and "Единственный признак" not in text
    page(upload(at, to_bytes(rows([(0, "A", "B", 200_000, "a"), (H, "B", "A", 200_000, "b")]))), "Операции", tx="b"); assert "прямой возврат" in shown(at) and "Возврата и сбора не найдено" not in shown(at)


# --- чужой текст
HOSTILE = {"A": "**A**", "M": "<b>M</b>", "C": "[C](http://evil.test)", "D": ":red[D]$x$"}


def test_foreign_text_is_literal_everywhere(monkeypatch):
    figures, real = [], st.plotly_chart; monkeypatch.setattr(st, "plotly_chart", lambda f, **k: (figures.append(f), real(f, **k))[1])
    t = [dict(r, transaction_id=i) for r, i in zip(rows([(k, HOSTILE[a], HOSTILE[b], m, i) for k, a, b, m, i in flow]), ("`T1`", "$T2$", "_T3_"))]
    at = upload(start(), to_bytes([dict(r, city="![x](http://evil.test/p.png)", channel="www.evil.test") for r in t]), "**f**<b>.csv")
    raw = ["**A**", "<b>M", "[C](", "http://evil", ":red[", "$x$", "![x]", "www.evil", "`T1`", "$T2$", "_T3_", "**f**"]; seen = []
    def look():
        for x in texts(at): seen.append(x); assert not [w for w in raw if w in x], x
    for c in ("На момент операции", "Ретроспектива"):
        cut(page(at, "Обзор"), c); look()
        for i in ("`T1`", "$T2$", "_T3_"): page(at, "Операции", tx=i); look()
        for a in HOSTILE.values(): page(at, "Счета", acc=a); look(); page(at, "Сеть", acc=a, scheme=None); look()
    page(at, "Сеть", scheme=score_bytes(to_bytes(t)).result.schemes.scheme_id.iloc[0]); look()
    everything = plain("\n".join(seen)); assert all(w in everything for w in ("**A**", "<b>M</b>", "[C](http://evil.test)", ":red[D]$x$", "`T1`", "**f**<b>.csv"))
    labels = " ".join(str(x) for f in figures for tr in f.data for x in [*(tr.text or ()), *(tr.hovertext or ())]); assert "<b>M</b>" not in labels and "$x$" not in labels and "&lt;b&gt;M" in labels
    assert {c[0] for f in figures for tr in f.data if tr.customdata is not None for c in tr.customdata} == set(HOSTILE.values())


def test_lower_case_account_is_not_renamed():
    ops = [(k, f"p{k}", "shop", 40_000, f"i{k}") for k in range(5)] + [(30, "shop", "out", 190_000, "o")]
    at = page(upload(start(), to_bytes(rows(ops))), "Операции", tx="o"); assert "shop получил" in shown(at) and "Shop" not in shown(at); page(at, "Обзор"); assert "Shop" not in shown(at)
    page(at, "Сеть", scheme="V001"); assert "Shop" not in shown(at)


# --- формулы
def test_formula_id_stops_the_download_but_not_the_screen(saved):
    at = start(); saved.clear(); t = rows(flow); t[0]["transaction_id"] = "=1+1"; upload(at, to_bytes(t))
    assert set(saved) == {"download_passport"} and "ыгрузка остановлена" in shown(at) and at.metric
    p = json.loads(saved["download_passport"][1]); assert p["export"]["allowed"] is False and p["files"] == {}
    page(at, "Операции", tx="=1+1"); assert "=1+1: ретроспектива" in shown(at) and "'=1+1" in at.dataframe[0].value.transaction_id.tolist() and "=1+1" not in at.dataframe[0].value.transaction_id.tolist()


@pytest.mark.parametrize("name", ["=cmd|/C calc!A0", "@SUM(A1)", "-5+3", "+7"])
def test_formula_in_a_table_cannot_run_after_the_built_in_export(saved, name):
    """У таблиц Streamlit есть своя кнопка CSV, она ничего не экранирует: опасная ячейка показывается с апострофом."""
    at = upload(start(), renamed({"M": name}, city=name)); assert "download" in saved and "апостроф" in shown(at)
    for p in PAGES:
        page(at, p, acc=name, scheme=None)
        for d in at.dataframe:
            for column in d.value.select_dtypes(exclude="number"): assert not [v for v in d.value[column].astype(str) if v[:1] in "=+-@"], (p, column)
    page(at, "Обзор"); assert f"'{name}" in at.dataframe[-1].value.astype(str).to_numpy().ravel().tolist() or at.dataframe[-1].value.empty


def test_picked_row_opens_the_real_id(monkeypatch):
    from types import SimpleNamespace as N
    draw, pick = st.dataframe, []
    def table(data, key=None, on_select=None, selection_mode=None, **k):
        draw(data, **k)
        if on_select: return N(selection=N(rows=pick))
    monkeypatch.setattr(st, "dataframe", table); t = rows(flow); t[1]["transaction_id"] = "=1+1"; at = page(upload(start(), to_bytes(t)), "Операции", f_order="Как в файле")
    pick.append(1); at.run(); assert not at.exception and at.session_state["tx"] == "=1+1"


# --- отказ от слишком долгого расчёта
def test_too_heavy_file_is_explained(monkeypatch, saved):
    at = start(); monkeypatch.setattr(scoring, "MAX_WORK", 0); st.cache_resource.clear(); saved.clear(); upload(at, to_bytes(rows(flow)))
    assert "асчёт не начат" in shown(at) and not at.metric and not at.dataframe and set(saved) == {"download_passport"}; st.cache_resource.clear()
