"""Рабочее место аналитика: экран получает те же числа, что в модулях и в официальном файле, и ничего не меняет в расчётах."""
import csv
import io
import json
from pathlib import Path

import pytest

from trace_aml.case_log import CaseError
from trace_aml.web.workspace import NotFound, Workspace

ROOT = Path(__file__).resolve().parent.parent
RAW = (ROOT / "data" / "transactions.csv").read_bytes()
RETURN = ("T000367", "T000380", "T000381")


@pytest.fixture(scope="module")
def ws(tmp_path_factory): return Workspace(RAW, "transactions.csv", tmp_path_factory.mktemp("дела"))


def test_scores_on_screen_equal_official_file(ws):
    official = {r["transaction_id"]: float(r["risk_score"]) for r in csv.DictReader(io.StringIO((ROOT / "results.csv").read_text(encoding="utf-8-sig")))}
    rows = ws.transactions()["rows"]
    assert len(rows) == 1000 and {r["id"]: r["score"] for r in rows} == official
    assert ws.state()["official"] is True


def test_everything_is_json(ws):
    f = ws.run.scenarios.findings[0]; p = ws.run.flow.paths[0]
    for x in (ws.state(), ws.overview(), ws.transactions(), ws.accounts(), ws.transaction("T000380"), ws.account("ACC0144"), ws.network(), ws.neighbours("ACC0144", 2), ws.flows(), ws.flow(p.path_id), ws.typologies(), ws.finding(f.finding_id), ws.cases()):
        json.dumps(x, ensure_ascii=False, allow_nan=False)


def test_transaction_links_to_every_module(ws):
    x = ws.transaction("T000380")
    assert x["score"] == 85 and x["sender"] == "ACC0144" and x["receiver"] == "ACC0066"
    assert x["card"]["counted"][0]["title"] == "Возврат к источнику"
    assert x["moment_card"]["score"] != x["card"]["score"] or x["moment_card"]["future"] == []
    assert any(f["code"] == "СЦ-2" for f in x["findings"]) and any(p["kind"] == "return" for p in x["paths"]) and x["stories"]


def test_neighbours_one_and_two_steps(ws):
    one, two = ws.neighbours("ACC0144", 1), ws.neighbours("ACC0144", 2)
    direct = {t.sender_account_id for t in ws.run.dataset.incoming("ACC0144")} | {t.receiver_account_id for t in ws.run.dataset.outgoing("ACC0144")}
    assert {n["id"] for n in one["nodes"]} == direct | {"ACC0144"}
    assert {n["id"] for n in one["nodes"]} < {n["id"] for n in two["nodes"]}
    assert all(n["depth"] <= 2 for n in two["nodes"]) and all({e["from"], e["to"]} <= {n["id"] for n in two["nodes"]} for e in two["edges"])
    with pytest.raises(NotFound): ws.neighbours("НЕТ", 1)


def test_flow_separates_fact_from_possible(ws):
    p = next(x for x in ws.flows()["rows"] if x["kind"] == "return" and RETURN[0] in x["transactions"])
    d = ws.flow(p["id"])
    assert all(s["level"] == "OBSERVED" for s in d["steps"]) and d["lower"] == "0 ₸" and d["alternatives"] and d["explanations"]
    assert "доказат" in d["conclusion"] or "совместима" in d["conclusion"]


def test_finding_has_both_sides(ws):
    f = next(f for f in ws.run.scenarios.findings if f.code == "СЦ-2" and f.verdict == "strong"); d = ws.finding(f.finding_id)
    assert d["supports"] and d["missing"] and d["alternatives"] and d["card"]["conditions"] and "against" in d


def test_case_from_story_to_report(ws):
    story = next(s for s in ws.overview()["stories"] if set(s["transaction_ids"]) == set(RETURN))
    c = ws.open_case(story["story_id"]); i = c["id"]
    assert c["status"] == "needs_more_data" and c["advice"]["next"]["question"] and len(c["hypotheses"]) >= 2 and c["evidence"]
    assert [e["action"] for e in c["journal"]][0] == "дело открыто"
    assert ws.open_case(story["story_id"])["id"] == i                       # второе дело о том же не заводится
    q = next(q for q in [c["advice"]["next"], *c["advice"]["others"]] if q["kind"] == "document")
    after = ws.answer(i, q["request_id"], "договор займа показан", found=True)
    assert any(d["request_id"] == q["request_id"] for d in after["advice"]["done"]) and len(after["journal"]) > len(c["journal"])
    r = ws.report(i); assert r["problems"] == [] and ws.report_file(i, r["no"], "pdf")[:4] == b"%PDF" and json.loads(ws.report_file(i, r["no"], "json"))
    assert any(x["id"] == i for x in ws.cases()["rows"])


def test_program_never_closes_a_case(ws):
    c = ws.cases()["rows"][0]
    with pytest.raises(CaseError): ws.close_case(c["id"], "no_concern", "", c["version"], [])
    assert ws.case(c["id"])["status"] != "closed"


def test_search_forgives_typos(ws):
    assert ws.search("acc144")[0]["id"] == "ACC0144" and ws.search("T380")[0]["id"] == "T000380" and ws.search("АСС0144")[0]["id"] == "ACC0144"      # кириллицей
    assert ws.search("zzz") == []


def test_rejected_file_says_why(tmp_path):
    with pytest.raises(ValueError, match="Файл не принят"): Workspace(b"a,b\n1,2\n", "bad.csv", tmp_path)
