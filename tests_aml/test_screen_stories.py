"""Раздел «Расследование» экрана: истории M10, обоснование, роли M08, порядок проверки и отчёт. Баллы редакции 9 он не меняет."""
import json

import pytest

import step4_case as F
from official_file import ROOT
from streamlit.testing.v1 import AppTest
from test_app_screen import saved, shown  # noqa: F401
from test_m13_cases import load
from trace_aml import screen_stories, typology


@pytest.fixture(scope="module")
def case(): return load(F.rows())


def start(): at = AppTest.from_file(str(ROOT / "trace_aml" / "page_stories.py"), default_timeout=60).run(); assert not at.exception, at.exception; return at


def opened(raw, name="x.csv"): at = start(); at.file_uploader(key="stories_upload").set_value((name, raw, "text/csv")).run(); assert not at.exception, at.exception; return at


def test_stories_are_shown_in_the_order_of_the_module_with_both_sides_and_reasons(case):
    r, raw = case; at = opened(raw); box = at.selectbox(key="story"); st = r.scenarios.stories.items
    assert len(box.options) == len(st) and all(o.startswith(f"{n}. ") for n, o in enumerate(box.options, 1))
    for n, s in enumerate(st):
        at.selectbox(key="story").select_index(n).run(); assert not at.exception; text = shown(at)
        for i in s.finding_ids:
            f = r.scenarios.by_id[i]; b = typology.balance(f); k = typology.card(f.code)
            assert f.verdict_reason in text and all(x["text"] in text for part in ("supports", "context", "against") for x in b[part]) and all(x in text for x in b["missing"])
            assert all(x in text for x in (*k["conditions"], *k["facts"].values(), *k["exclusions"].values(), *k["limits"]))
    assert "баллов риска" in text.lower() and "не вывод о нарушении" in text


def test_next_button_leads_through_the_queue_and_stops_at_the_end(case):
    r, raw = case; at = opened(raw); n = len(r.scenarios.stories.items)
    for k in range(1, n): at.button(key="next_story").click().run(); assert at.selectbox(key="story").value == k
    assert at.button(key="next_story").disabled


def test_roles_of_the_network_are_shown_with_an_ordinary_explanation(case):
    r, raw = case; at = opened(raw); k = next(n for n, s in enumerate(r.scenarios.stories.items) if "K" in s.account_ids and any(x.account_id == "K" for x in r.network.roles))
    at.selectbox(key="story").select_index(k).run(); text = shown(at); role = r.network.of("K")[0]; assert role.rule in text and "Обычное объяснение" in text and "Предположение, не вывод" in text


def test_evidence_questions_and_report_come_from_the_case_modules(case, saved):
    r, raw = case; at = opened(raw); assert "story_pdf" not in saved
    at.button(key="collect").click().run(); assert not at.exception, at.exception; text = shown(at)
    assert "Следующий вопрос" in text and "решение принимает человек" in text.lower() and "CH-01" in text
    name, body = saved["story_pdf"]; assert name.endswith(".pdf") and body.startswith(b"%PDF"); report = json.loads(saved["story_json"][1]); assert not report.get("decisions") and report["sections"]
    at.selectbox(key="story").select_index(1).run(); saved.clear(); at.run(); assert "story_pdf" not in saved      # отчёт прежней истории не остаётся под новой


def test_common_entry_opens_the_untouched_score_screen_first(monkeypatch):
    monkeypatch.setattr(screen_stories, "analyze_bytes", lambda *a, **k: pytest.fail("расчёт историй нужен только на странице «Расследование»"))
    at = AppTest.from_file(str(ROOT / "trace_aml" / "app.py"), default_timeout=60).run(); assert not at.exception and at.header[0].value == "Обзор" and "Методология" in shown(at)


def test_official_file_opens_and_a_dense_one_waits_for_a_click(monkeypatch):
    at = start(); assert len(at.selectbox(key="story").options) == 19
    from rulekit import to_bytes, rows
    monkeypatch.setattr(screen_stories, "analyze_bytes", lambda *a, **k: pytest.fail("плотный файл не должен считаться без нажатия"))
    dense = to_bytes(rows([(k * 600, f"A{k % 4}", f"A{(k + 1 + k // 4 % 3) % 4}", 10_000 + k, f"t{k}") for k in range(100)])); at = opened(dense); assert "может занять несколько минут" in shown(at) and at.button(key="run_stories")


def test_file_without_stories_says_so_and_names_from_the_file_are_literal(case):
    from rulekit import to_bytes, rows
    at = opened(to_bytes(rows([(0, "A", "B", 5_000, "a")]))); assert "историй не найдено" in shown(at).lower()
    r, raw = load([(t, a.replace("K", "[K](http://x)"), b.replace("K", "[K](http://x)"), m) for t, a, b, m in F.rows()]); at = opened(raw)
    for n in range(len(r.scenarios.stories.items)):
        at.selectbox(key="story").select_index(n).run(); assert not at.exception and "](http://x)" not in "\n".join(str(m.value) for m in at.markdown)
