"""M16: отчёт по делу. Проверяется, что у каждого утверждения есть источник, что отчёт не меняется и что пробелы не спрятаны. Случаи вымышлены."""
import copy
import json
import re

import pytest

from m10_cases import B, CASES, hist
from test_m13_cases import ME, TRANSIT, load
from test_m14_orchestrator import CHAIN, WIDE, begin, by, say
from trace_aml.case_log import CaseError
from trace_aml.m13_cases import Cases, subject
from trace_aml.m16_report import SECTIONS, Reports, Sources, build, lines, unsupported
from trace_aml.pdf import text_of

SAME_MINUTE = [*hist("M"), (B, "A", "M", 300), (B, "M", "X", 294)]


@pytest.fixture
def c(tmp_path):
    with Cases(tmp_path) as x: yield x


def text(r, code=None): return "\n".join(lines(r, code))
def rows(r, code): return [x for b in next(s for s in r["sections"] if s["code"] == code)["blocks"] for x in b.get("rows", [b])]
def finish(c, o, case, outcome="monitor", reason="повторов схемы нет"):
    case = c.move(case.case_id, "ready_for_review", ME, "данных не будет"); return c.close(case.case_id, ME, outcome, reason, [next(x["evidence_id"] for x in case.evidence if x["role"] == "supports")], case.version)


# --- содержание
def test_every_statement_has_a_source_and_every_number_is_found_in_it(c):
    o, r, raw, case = begin(c, TRANSIT); rep = build(c, case.case_id); assert [s["code"] for s in rep["sections"]] == list("ABCDEFGHI") == [k for k, _ in SECTIONS]
    with Sources(c, rep) as s: assert unsupported(rep, s) == []
    for sec in rep["sections"]:
        for b in sec["blocks"]:
            for x in b.get("rows", [b] if b["type"] == "p" else []): assert x["sources"] or x["kind"] == "note", x


@pytest.mark.parametrize("spoil", ["сумма", "операция", "источник", "слово", "те же деньги", "без источника", "дата", "довод против"])
def test_invented_content_is_refused(c, spoil):
    o, r, raw, case = begin(c, WIDE if spoil != "довод против" else [*hist("M"), (50, "M", "X", 15), (B, "A", "M", 300), (B + 25 / 60, "M", "X", 294)]); rep = copy.deepcopy(build(c, case.case_id)); row = rows(rep, "C")[0]; row = next(x for x in rows(rep, "C") if x["kind"] == "fact" and "cells" in x)
    if spoil == "сумма": row["cells"] = [re.sub(r"\d+ 000 ₸", "261 000 ₸", v) for v in row["cells"]]
    if spoil == "операция": row["cells"][1] = "T999999"
    if spoil == "источник": row["sources"] = [["transaction", "T999999"]]
    if spoil == "слово": row["cells"][2] += " отмывание денег"
    if spoil == "те же деньги": row["cells"][2] += " те же деньги"
    if spoil == "без источника": row["sources"] = []
    if spoil == "дата": row["cells"][0] = "2026-01-01 00:00:00"
    if spoil == "довод против":
        gone = {i for h in case.hypotheses for i in h["contradicting"]}; assert gone
        for s in rep["sections"]:
            for b in s["blocks"]:
                if "rows" in b: b["rows"] = [x for x in b["rows"] if not gone & {i for _, i in x["sources"]}]
            s["blocks"] = [b for b in s["blocks"] if b["type"] != "p" or not gone & {i for _, i in b["sources"]}]
    with Sources(c, rep) as s: assert unsupported(rep, s)


def test_case_without_decision_says_so(c):
    o, r, raw, case = begin(c, TRANSIT); rep = build(c, case.case_id); assert "Решения нет" in text(rep, "H") and not any(x.get("kind") == "decision" for s in "ABCDEFGHI" for x in rows(rep, s)) and "нужны внешние данные" in text(rep, "B")


def test_decision_and_its_history_are_taken_from_the_journal(c):
    o, r, raw, case = begin(c, TRANSIT); case = finish(c, o, case); c.move(case.case_id, "reopened", ME, "пришла жалоба", cause="complaint"); rep = build(c, case.case_id); t = text(rep, "H")
    assert "наблюдать" in t and "повторов схемы нет" in t and "analyst-1" in t and "открыто снова" in t and "пришла жалоба" in t and "вторым лицом не проводилась" in t
    assert any(k == "event" for x in rows(rep, "H") if x["kind"] == "decision" for k, _ in x["sources"])


def test_new_case_has_no_evidence_and_no_invented_values(c):
    r, raw = load(TRANSIT); case = c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "первая"); rep = build(c, case.case_id); assert "ещё не собраны" in text(rep, "E") and "₸" not in text(rep, "D") and "Решения нет" in text(rep, "H")


def test_contradictory_answer_is_shown_and_is_not_a_fact(c):
    o, r, raw, case = begin(c, [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 30, "M", "Y", 100)]); q = by(o.advice(case.case_id), "balance"); say(o, r, case, q, minor=50_000_00); rep = build(c, case.case_id)
    assert "противоречит" in text(rep, "G") and "50 000 ₸" in text(rep, "D") and all(x["kind"] == "answer" for s in "BCDEFGHI" for x in rows(rep, s) if "50 000 ₸" in "".join(x.get("cells", [x.get("text", "")])) and "94 000 ₸" not in "".join(x.get("cells", [x.get("text", "")])))
    assert "50 000 ₸" not in text(rep, "B").split("Установлено")[1].split("Не установлено")[0]


def test_unanswered_and_unclear_questions_are_listed(c):
    o, r, raw, case = begin(c, TRANSIT); say(o, r, case, by(o.advice(case.case_id), "document"), text="нетипичная бумага"); t = text(build(c, case.case_id), "G"); assert "нетипичная бумага" in t and "не проверен" in t and "не задан" in t


def test_versions_show_both_sides_and_one_family_is_one_argument(c):
    o, r, raw, case = begin(c, [*hist("M"), (50, "M", "X", 15), (B, "A", "M", 300), (B + 25 / 60, "M", "X", 294)]); t = text(build(c, case.case_id), "F"); assert all(h["type"] in t for h in case.hypotheses) and "Против" in t and "считаются одним доводом" in t
    assert not re.search(r"уверенност\w* \d|вероятност\w* \d", text(build(c, case.case_id)))


def test_order_is_not_invented(c):
    o, r, raw, case = begin(c, SAME_MINUTE); t = text(build(c, case.case_id), "C"); assert "порядок не установлен" in t
    o, r, raw, case = begin(c, CHAIN); assert "порядок не установлен" not in text(build(c, case.case_id), "C")


def test_flow_bounds_and_models_are_taken_from_m09(c):
    o, r, raw, case = begin(c, TRANSIT); rep = build(c, case.case_id); t = text(rep, "D"); x, = [x for x in r.flow.links if x.account_id == "M" and x.out_minor == 294_000_00 and x.in_minor == 300_000_00]
    assert "0 ₸" in t and "294 000 ₸" in t and "FIFO" in t and "соглашени" in t and "взаимозаменяемы" in t and x.flow_upper == 294_000_00


# --- целостность
def test_old_report_does_not_change_and_new_one_is_a_new_version(c):
    o, r, raw, case = begin(c, TRANSIT); m = Reports(c); a = m.create(case.case_id, ME, "для жюри"); before = (a["json"].read_bytes(), a["pdf"].read_bytes()); assert m.verify(case.case_id, 1) == []
    finish(c, o, c.get(case.case_id)); assert m.verify(case.case_id, 1) == [] and (a["json"].read_bytes(), a["pdf"].read_bytes()) == before
    b = m.create(case.case_id, ME, "после решения"); assert b["no"] == 2 and m.verify(case.case_id, 2) == [] and "наблюдать" in text(m.load(case.case_id, 2), "H") and "Решения нет" in text(m.load(case.case_id, 1), "H")
    assert m.load(case.case_id, 2)["basis"]["event_n"] > m.load(case.case_id, 1)["basis"]["event_n"] and c.problems() == []


def test_report_does_not_change_the_case_the_human_has_seen(c):
    o, r, raw, case = begin(c, TRANSIT); case = c.move(case.case_id, "ready_for_review", ME, "данных не будет"); Reports(c).create(case.case_id, ME, "перед решением"); assert c.get(case.case_id).version == case.version
    assert c.close(case.case_id, ME, "monitor", "решение по отчёту", [case.evidence[0]["evidence_id"]], case.version).status == "closed"


@pytest.mark.parametrize("what", ["json", "pdf", "нет файла", "оба"])
def test_changed_document_is_found(c, what):
    o, r, raw, case = begin(c, TRANSIT); m = Reports(c); a = m.create(case.case_id, ME, "для жюри")
    if what in ("json", "оба"): a["json"].write_bytes(a["json"].read_bytes().replace("300 000 ₸".encode(), "100 000 ₸".encode()))
    if what in ("pdf", "оба"): a["pdf"].write_bytes(a["pdf"].read_bytes() + b" ")
    if what == "нет файла": a["pdf"].unlink()
    assert m.verify(case.case_id, 1)


def test_changed_journal_is_found_by_the_report(c, tmp_path):
    import sqlite3
    o, r, raw, case = begin(c, TRANSIT); m = Reports(c); m.create(case.case_id, ME, "для жюри"); db = sqlite3.connect(tmp_path / "cases.db"); db.execute("drop trigger event_update"); db.execute("update event set reason='другая причина' where n=1"); db.commit(); db.close(); assert m.verify(case.case_id, 1)


def test_unfinished_report_is_neither_kept_nor_blocks_the_next(c, monkeypatch):
    o, r, raw, case = begin(c, TRANSIT); m = Reports(c); monkeypatch.setattr("trace_aml.m16_report.render", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError): m.create(case.case_id, ME, "сбой")
    monkeypatch.undo(); assert m.create(case.case_id, ME, "ещё раз")["no"] == 1 and len(list((c.folder / "reports" / case.case_id).iterdir())) == 2


def test_unknown_report_and_case_are_explained(c):
    with pytest.raises(CaseError, match="нет"): Reports(c).create("case_x", ME, "x")
    o, r, raw, case = begin(c, TRANSIT)
    with pytest.raises(CaseError, match="Отчёта"): Reports(c).load(case.case_id, 3)
    with pytest.raises(CaseError, match="ичин"): Reports(c).create(case.case_id, ME, " ")


# --- PDF
def test_pdf_contains_the_whole_text_and_nothing_leaves_the_page(c):
    o, r, raw, case = begin(c, WIDE); a = Reports(c).create(case.case_id, ME, "для жюри"); pages = text_of(a["pdf"].read_bytes()); flat = re.sub(r"\s", "", "".join(t for p in pages for *_, t in p)); rep = Reports(c).load(case.case_id, 1)
    for x in lines(rep): assert re.sub(r"\s", "", x) in flat, x
    assert all(30 <= x and x + w <= 566 and 20 <= y <= 822 for p in pages for x, y, w, _ in p)


def test_large_case_keeps_its_structure(c):
    big = [*((B + .2 * k, f"payer-with-a-very-long-identifier-{k:04d}", "K", 40 + k % 7) for k in range(150)), (B + 31, "K", "X", 6000)]; o, r, raw, case = begin(c, big); assert len(case.transaction_ids) >= 150
    a = Reports(c).create(case.case_id, ME, "большое дело"); pages = text_of(a["pdf"].read_bytes()); assert len(pages) > 5 and all(30 <= x and x + w <= 566 and 20 <= y <= 822 for p in pages for x, y, w, _ in p)
    flat = re.sub(r"\s", "", "".join(t for p in pages for *_, t in p)); assert all(i in flat for i in case.transaction_ids) and "payer-with-a-very-long-identifier-0149" in flat and Reports(c).verify(case.case_id, 1) == []


def test_commands_create_show_and_check(tmp_path, capsys):
    from trace_aml.__main__ import main
    with Cases(tmp_path) as c: case = begin(c, TRANSIT)[3].case_id
    go = lambda *a: (main(["case", "--folder", str(tmp_path), *a]), capsys.readouterr()); code, x = go("report", case, "--reason", "для жюри"); assert code == 0 and ".pdf" in x.out
    code, x = go("report-show", case); assert code == 0 and "РЕШЕНИЕ" in x.out.upper(); assert go("report-check", case, "--no", "1")[0] == 0; code, x = go("report-show", case, "--no", "7"); assert code == 2 and "Отчёта" in x.err
    p = next((tmp_path / "reports" / case).glob("*.pdf")); p.write_bytes(p.read_bytes()[:-1]); code, x = go("report-check", case); assert code == 1 and "изменён" in x.out


def test_unclear_order_is_named_as_the_reason_and_not_a_lost_story(c):
    o, r, raw, case = begin(c, SAME_MINUTE); assert case.stop_reason == "STOP-E" and "порядок операций" in case.last_reason + o.advice(case.case_id)["stop"]["text"] and "истории дела нет" not in text(build(c, case.case_id))


def test_a_contradiction_comes_first_in_the_summary_and_in_the_next_step(c):
    o, r, raw, case = begin(c, [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 30, "M", "Y", 100)]); say(o, r, case, by(o.advice(case.case_id), "balance"), minor=50_000_00); x = build(c, case.case_id)
    assert "противоречит" in text(x, "B"); t = text(x, "G"); assert "Следующий шаг: Проверьте ответ" in t and "сейчас предложен первым" not in t and "ответ уже есть" in t


def test_report_is_not_recorded_when_the_case_changed_meanwhile(c, monkeypatch):
    import trace_aml.m16_report as m
    o, r, raw, case = begin(c, TRANSIT); old = m.render
    def late(*a): c.comment(case.case_id, ME, "успели дописать"); return old(*a)
    monkeypatch.setattr(m, "render", late)
    with pytest.raises(CaseError, match="Дело изменилось"): Reports(c).create(case.case_id, ME, "отчёт")
    assert not list((c.folder / "reports").rglob("*.*")) and not c.get(case.case_id).reports


def test_overlapping_times_have_no_order_and_different_seconds_do():
    from trace_aml.m16_report import _order
    assert dict(_order({"a": "2026-11-18 16:00", "b": "2026-11-18 16:00:30", "c": "2026-11-18 16:01:00"})) == {"a": ["b"], "b": ["a"], "c": []}
    assert dict(_order({"a": "2026-11-18 16:00:00", "b": "2026-11-18 16:00:01"})) == {"a": [], "b": []}


def test_a_derived_number_is_recounted(c):
    o, r, raw, case = begin(c, TRANSIT); rep = build(c, case.case_id); x = next(x for x in rows(rep, "B") if x.get("derived")); d = x["derived"][0]; x["text"] = x["text"].replace(f": {d['value']},", ": 77,"); d["value"] = 77
    with Sources(c, rep) as s: assert any("производное" in v for v in unsupported(rep, s))


# --- по замечаниям постороннего читателя PDF
def test_a_closed_ring_is_not_called_a_proven_return(c):
    o, r, raw, case = begin(c, next(v for (k, _, _), (v, w) in CASES.items() if k == "СЦ-2" and w in ("flag", "strong"))); assert any("позже сам получил" in a["role"] for a in case.accounts) and all("вернулись деньги" not in a["role"] for a in case.accounts); assert "вернулись деньги" not in text(build(c, case.case_id))


@pytest.mark.parametrize("extra, minor, words", [((B - 40, "Z", "M", 20), 1_000_00, "Откуда нижняя граница 20 000 ₸"), ((B + 30, "M", "Y", 100), 50_000_00, "нельзя повторить по строкам")])
def test_the_least_balance_is_traced_or_the_gap_is_named(c, extra, minor, words):
    o, r, raw, case = begin(c, sorted([*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), extra])); say(o, r, case, next(q for q in case.requests if q["kind"] == "balance"), minor=minor); rep = build(c, case.case_id)
    t = text(rep, "G"); assert words in t and any(x.get("kind") == "conflict" for x in rows(rep, "B")) and any(x.get("kind") == "conflict" for x in rows(rep, "D"))
    with Sources(c, rep) as s: assert unsupported(rep, s) == []


def test_closing_without_an_answer_is_explained(c):
    o, r, raw, case = begin(c, TRANSIT); finish(c, o, case, "needs_info", "не хватило выписки"); rep = build(c, case.case_id)
    assert "без вывода о версиях" in text(rep, "B") and "открыть снова" in text(rep, "G") and "программа его не проверяла" in text(rep, "H")


def test_each_argument_names_its_operations_and_the_journal_explains_itself(c):
    o, r, raw, case = begin(c, TRANSIT); rep = build(c, case.case_id); against = [x for x in rows(rep, "F") if x.get("cells", [""])[0] in ("За", "Против") and any(k == "evidence" for k, _ in x["sources"])]
    assert against and all("операции: " in x["cells"][1] for x in against); assert "Запись об этом отчёте" in text(rep, "G") and "на начало файла" in text(rep, "D")
