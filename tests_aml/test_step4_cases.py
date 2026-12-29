"""STEP-4: эталонные дела (AI_INVESTIGATION_SPEC, раздел 12) и сквозной путь CSV → отчёт. Случаи вымышлены, автор тот же, что у программы."""
import json

import pytest

import step4_case as F
from m10_cases import B, hist, ring
from test_m13_cases import ME, hyp, load, study
from test_m14_orchestrator import WIDE
from test_m16_report import text
from trace_aml.case_log import CaseError
from trace_aml.m08_network import Network
from trace_aml.m13_cases import Cases, subject
from trace_aml.m14_orchestrator import Orchestrator
from trace_aml.m16_report import NAMES, Reports


@pytest.fixture
def c(tmp_path):
    with Cases(tmp_path) as x: yield x


# --- эталонные дела, которых не было в тестах прежних этапов напрямую
def test_ring_without_balances_is_only_plausible(c):
    _, _, case = study(c, [*hist("S"), *ring()]); h = hyp(case, "H-RETURN"); assert h["status"] == "plausible" and hyp(case, "H-INSUFF")["status"] != "rejected" and case.status == "needs_more_data"


RENT = [*hist("M"), *[r for k in range(4) for r in ((B - 168 * k, "JOB", "M", 300), (B - 168 * k + .4, "M", "HOME", 294))]]


def test_regular_rent_is_a_contract_and_not_a_transit(c):
    _, _, case = study(c, RENT); assert (hyp(case, "H-CONTRACT")["status"], hyp(case, "H-TRANSIT")["status"], hyp(case, "H-TRANSIT")["families_for"]) == ("plausible", "rejected", [])


def test_rent_with_an_unusual_sum_stays_open_with_its_contradiction(c):
    """Аренду платили и раньше, но сумма необычна для счёта: по таблице 5.3 (S = 1, X = 1) версия остаётся возможной, довод против виден рядом."""
    _, _, case = study(c, [*hist("M"), (B - 336, "M", "HOME", 294), (B - 168, "M", "HOME", 294), (B, "JOB", "M", 300), (B + .4, "M", "HOME", 294)]); h = hyp(case, "H-TRANSIT")
    assert (h["status"], h["confidence"], h["families_for"], h["families_against"]) == ("plausible", "low", ["AMOUNT"], ["FLOW"]) and hyp(case, "H-CONTRACT")["status"] == "plausible"


@pytest.mark.parametrize("rows", [[*hist("A"), (B, "A", "Q", 48), (B, "A", "Q", 48), (B + 1, "A", "Q", 48.5), (B + 2, "A", "Q", 49)], [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 147), (B + .4, "M", "X", 147)]])
def test_exact_copies_open_the_version_of_a_data_error(c, rows):
    _, _, case = study(c, rows); h = hyp(case, "H-DATAERR"); assert h["status"] == "plausible" and list(h["families_for"]) == ["QUALITY"] and "подтверждение источника данных" in h["missing"]


def test_new_payee_with_little_history_adds_no_argument(c):
    _, _, case = study(c, [(B, "A", "M", 300), (B + .4, "M", "X", 294)]); h = hyp(case, "H-TRANSIT"); assert len(h["families_for"]) <= 1 and h["confidence"] in (None, "low") and hyp(case, "H-INSUFF")["status"] in ("plausible", "supported")


def test_fan_seen_from_two_sides_is_one_argument(c):
    r, raw = load(WIDE); s = r.scenarios.stories.items[0]; _, _, case = study(c, WIDE)
    assert len(s.parts) > 1 and (hyp(case, "H-TRANSIT")["families_for"], hyp(case, "H-TRANSIT")["status"]) == (["FLOW"], "plausible")
    assert len({i for x in r.scenarios.stories.items for i in x.transaction_ids}) == r.scenarios.stories.totals["transactions"]


# --- сквозной путь
def pick(r, *names):
    """История, в операциях которой участвуют все названные счета."""
    return next(s for s in r.scenarios.stories.items if set(names) <= set(s.account_ids))


@pytest.mark.parametrize("name,who,kind,code", [("сбор", ("K", "Z1"), "H-COLLECT", "collector"), ("круг", ("S", "M1", "M2"), "H-RETURN", "transit"), ("аренда", ("W", "HOME"), "H-TRANSIT", None)])
def test_from_csv_to_the_report(c, tmp_path, name, who, kind, code):
    r, raw = load(F.rows()); t = r.dataset.by_id; assert r.accepted and len(t) == len(F.rows())
    # сеть и маршруты стоят на операциях файла
    story = pick(r, *who); roles = [x for a in who for x in r.network.of(a) if x.status == "observed" and x.role != "hub"]
    for x in roles: assert set(x.in_ids + x.out_ids) <= set(t) and all(t[i].receiver_account_id == x.account_id for i in x.in_ids) and all(t[i].sender_account_id == x.account_id for i in x.out_ids)
    if code: assert any(x.role == code and set(x.in_ids + x.out_ids) & set(story.transaction_ids) for x in roles)
    for p in r.flow.paths: assert {s["txn_id"] for s in p.steps} <= set(t)
    # дело, доказательства, версии, вопросы
    o = Orchestrator(c); case = c.open(subject(r, story.story_id), ME, "сквозной случай"); i = case.case_id; c.move(i, "in_review", ME, "беру", assignee="analyst-1"); case = o.investigate(i, r, raw, ME, "проверить " + name)
    with c.evidence_store() as store:
        for x in case.evidence: assert set(json.loads(json.dumps(x["core"]))) <= set(t)
    ids = {x["evidence_id"] for x in case.evidence}; h = hyp(case, kind); assert set(h["supporting"]) | set(h["contradicting"]) <= ids and h["status"] != "supported" and h["missing"] and case.status == "needs_more_data"
    if name == "аренда": assert h["contradicting"] and hyp(case, "H-CONTRACT")["status"] == "plausible"
    a = o.advice(i); assert a["ranking"] or a["stop"]
    # решение принимает человек, без причины его нет
    case = c.move(i, "ready_for_review", ME, "внешних данных не будет"); good = [x["evidence_id"] for x in case.evidence if x["role"] in ("supports", "contradicts")][:2]; n = len(c.get(i).decisions)
    with pytest.raises(CaseError): c.close(i, ME, "monitor", " ", good, case.version)
    assert len(c.get(i).decisions) == n; case = c.close(i, ME, "monitor", "данных банка нет, наблюдать за повтором", good, case.version)
    # отчёт
    rep = Reports(c); out = rep.create(i, ME, "итог"); assert rep.verify(i, out["no"]) == [] and out["json"].exists() and out["pdf"].read_bytes().startswith(b"%PDF"); body = text(rep.load(i, 1))
    assert all(NAMES.get(m["module_id"]) for m in r.passport["modules"])                                        # у каждого модуля в отчёте есть название
    raw_ids = {x for x in case.transaction_ids}; assert all(x in body for x in raw_ids) and "monitor" not in body and "наблюдать за повтором" in body
    assert not any(w in body.lower() for w in ("виновен", "преступник", "отмывание", "confirmed", "вероятность мошен")); before = out["json"].read_bytes(); rep.create(i, ME, "повтор"); assert out["json"].read_bytes() == before and rep.verify(i, 1) == []
    with Cases(tmp_path) as again: assert again.get(i) == c.get(i) and again.problems() == []


def test_the_same_file_gives_the_same_chain():
    look = lambda r: (r.run_id, r.network.data(), [s.story_id for s in r.scenarios.stories.items], [p.path_id for p in r.flow.paths]); a, b = load(F.rows())[0], load(F.rows())[0]; assert look(a) == look(b) and isinstance(a.network, Network)


def test_broken_chain_and_exact_copy_stay_visible_without_a_verdict(c):
    r, _ = load(F.rows()); assert not [f for f in r.scenarios.by_id.values() if {"Q1", "Q2"} & {s["from"] for s in f.steps}] and r.network.of("Q2") == ()
    assert r.passport["results"]["quality"]["duplicates"] == "attention" and len(r.dataset.by_id) == len(F.rows())      # строка-двойник замечена и не удалена
