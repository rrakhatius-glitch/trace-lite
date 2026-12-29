"""STEP-4, разделы 6 и 7: каталог типологий, трудные сети, неотличимые пары. Ответы записаны до запуска; случаи вымышленные, стенд — авторский."""
import json
import re
from pathlib import Path

import pytest

from official_file import ROOT, official_bytes
from test_m09_flow import ids, op, paths
from test_m05_transaction import run
from trace_aml import analyze_bytes, typology
from trace_aml.case_log import Actor
from trace_aml.m10_scenarios import PARAMS
from trace_aml.m13_cases import Cases, subject
from trace_aml.scenario_catalog import CATALOG

ME = Actor("human", "analyst")
LABELS = {x["id"]: x for x in json.loads((ROOT / "benchmark/labels.json").read_text(encoding="utf-8"))}
SAME = [(k, x["twin"]) for k, x in LABELS.items() if x["same"]]
read = lambda k: (ROOT / f"benchmark/input/{k}.csv").read_bytes()


# --- каталог
def test_every_typology_has_all_parts():
    assert set(typology.CARDS) == set(CATALOG)
    for code in CATALOG:
        c = typology.card(code); assert all(c[k] for k in ("conditions", "facts", "exclusions", "alternatives", "windows", "needs", "limits", "outside")), code
        text = typology.text(code); assert "{" not in text and code in text and "вероятност" not in text.lower()


def test_numbers_of_the_card_are_the_numbers_of_the_detector():
    assert "не меньше 3 разных плательщиков за 48 ч" in typology.text("СЦ-3") and "не меньше 4 разных плательщиков за 48 ч" in typology.text("СЦ-3", {**PARAMS, "collect_payers": 4})


def test_card_names_every_fact_and_exclusion_the_detector_uses():
    """Каталог сверяется с кодом M10: новый факт или исключение без строки в каталоге будет замечен."""
    src = (ROOT / "trace_aml/m10_scenarios.py").read_text(encoding="utf-8"); used = {k: set(re.findall(rf'd\.{k}\("(\w+)"', src)) for k in ("fact", "usual")}
    known = lambda part: {k for c in typology.CARDS.values() for k in c[part]}; assert used["fact"] - known("facts") == set() and used["usual"] - known("exclusions") == set()
    for raw in [official_bytes(), *(read(k) for k in ("TY01-H3", "TY02-H2", "TY03-H1", "TY04-H1", "TY06-H1", "TY07-H1", "TY08-H1"))]:
        for f in analyze_bytes(raw).scenarios.by_id.values(): assert {x["code"] for x in f.facts} <= set(typology.CARDS[f.code]["facts"]) and {x["code"] for x in f.ordinary} <= set(typology.CARDS[f.code]["exclusions"]), f.code


def test_every_finding_shows_for_against_and_missing():
    for f in analyze_bytes(official_bytes()).scenarios.by_id.values():
        b = typology.balance(f); assert b["missing"] and b["conclusion"] and not {x["code"] for x in b["supports"]} & {x["code"] for x in b["against"]}
        assert [x["code"] for x in b["supports"]] == [x["code"] for x in f.facts if x["counted"] and x["kind"] == "fact"]      # контекст и повтор формы доводом не считаются
        assert ("недостаточно" in b["conclusion"]) == (f.verdict in ("strong", "flag"))


# --- неотличимые пары
@pytest.mark.parametrize("ordinary,suspicious", SAME)
def test_identical_files_get_no_groundless_conclusion(ordinary, suspicious, tmp_path):
    a, b = read(ordinary), read(suspicious); assert a == b; r = analyze_bytes(a); lead = [f for f in r.scenarios.by_id.values() if f.verdict in ("strong", "flag")]; assert lead
    for f in lead: t = typology.balance(f)["conclusion"]; assert "недостаточно" in t and CATALOG[f.code].blind in t
    with Cases(tmp_path) as c:
        story = next(s for s in r.scenarios.stories.items if s.strongest in ("strong", "flag")); case = c.open(subject(r, story.story_id), ME, "двойник"); case = c.move(case.case_id, "in_review", ME, "беру", assignee="analyst")
        case = c.investigate(case.case_id, r, a, ME, "чем это отличается от обычной жизни"); h = {x["type"]: x["status"] for x in case.hypotheses}
        assert all(s != "supported" for k, s in h.items() if k in ("H-TRANSIT", "H-RETURN", "H-COLLECT", "H-STRUCT")) and h["H-INSUFF"] in ("plausible", "supported") and h["H-BUSINESS"] != "rejected" and case.status == "needs_more_data"


# --- трудные сети
def test_two_known_rings():
    r = analyze_bytes(official_bytes()); big = {ids(p)[0]: p for p in paths(r, "return") if p.return_upper >= .9}; assert set(big) == {"T000367", "T000755"}
    assert [s["amount_minor"] // 100 for s in big["T000367"].steps] == [250_000, 247_500, 245_000] and round(big["T000367"].return_upper, 2) == .98 and (round(big["T000755"].return_upper, 2), round(big["T000755"].return_prorata, 2)) == (.97, .30)


def test_schemes_that_share_an_account_stay_two_stories():
    r = run(op(0, "S", "M", 300), op(1, "M", "T", 294), op(100, "K", "M", 500), op(101, "M", "L", 490)); s = [x for x in r.scenarios.stories.items if r.scenarios.by_id[x.lead_id].code == "СЦ-1"]
    assert len(s) == 2 and not set(s[0].transaction_ids) & set(s[1].transaction_ids) and any(g.shared == ("M",) for g in r.network.groups)


def test_busy_node_does_not_create_routes_between_strangers():
    rows = [op(k * 5, f"P{k:02d}", "SHOP", 7 + k % 5) for k in range(40)] + [op(210, "SHOP", "SUP", 150)]; r = run(*rows)
    assert not [f for f in r.scenarios.by_id.values() if f.verdict == "strong"] and {x.role for x in r.network.roles} == {"hub"} and all("SHOP" not in c.accounts for c in r.network.cycles)


def test_long_route_is_cut_and_says_so():
    names = [f"N{k}" for k in range(10)]; r = run(*[op(k, a, b, 500 - k) for k, (a, b) in enumerate(zip(names, names[1:]))]); longest = max(paths(r, "chain"), key=lambda p: len(p.steps)); assert len(longest.steps) == 5
    cut = [p for p in paths(r, "chain") if p.truncated]; assert cut and any(x["where"] == "route" and "предел маршрута" in x["reason"] for x in r.flow.truncated) and r.flow.summary()["truncated"]


def test_dense_network_has_a_limit_with_a_reason():
    rows = [op(k / 50, f"A{k % 9}", f"A{(k * 4 + 1 + k // 9) % 9}", 300 + k % 7) for k in range(60) if k % 9 != (k * 4 + 1 + k // 9) % 9]; r = run(*rows); t = r.flow.truncated
    assert t and all(x["reason"] and x["account_id"] for x in t) and len(r.flow.paths) < 60 * len(r.dataset.accounts)


def test_incomplete_chain_and_long_pause_are_not_completed():
    r = run(op(0, "A", "B", 300), op(100, "B", "C", 297), op(101, "C", "D", 294)); assert not paths(r, "chain") and {p.intermediate_account_ids for p in paths(r, "transit")} == {("C",)}      # между A→B и B→C прошло 100 ч


def test_repeated_transfer_does_not_multiply_the_ring():
    ring = [op(0, "A", "B", 300), op(2, "B", "C", 295), op(4, "C", "A", 290)]; r = run(*ring, op(1, "A", "B", 300), op(3, "B", "C", 295), op(5, "C", "A", 290)); c, = r.network.cycles; assert len(c.episodes) <= 2 and len({i for e in c.episodes for i in e}) == sum(map(len, c.episodes))
    returns = [s for s in r.scenarios.stories.items if r.scenarios.by_id[s.lead_id].code == "СЦ-2"]; used = [i for s in returns for i in s.transaction_ids]; assert len(used) == len(set(used))


def test_flow_is_not_recounted_for_circles_that_cannot_close(monkeypatch):
    """Плотная сеть: M10 заново запускает M09 только там, где круг на 90 % возможен. Отсев не должен терять круги: они сверены полным пересчётом."""
    import random
    from trace_aml import m10_scenarios as m10
    g = random.Random(1); rows = [op(round(g.random() * 168, 3), *(lambda p: (f"A{p[0]}", f"A{p[1]}"))(g.sample(range(9), 2)), round(10 ** g.uniform(1, 2.8))) for _ in range(90)]
    made, whole = [], m10.Scan.rebuild; monkeypatch.setattr(m10.Scan, "rebuild", lambda self, ops: made.append(1) or whole(self, ops)); look = lambda r: [(f.code, f.verdict, f.time_slice, f.cut_ts, tuple(s["txn_id"] for s in f.steps)) for f in r.scenarios.by_id.values()]
    quick = look(run(*rows)); n = len(made); made.clear(); monkeypatch.setattr(m10.Scan, "may_close", lambda *_: True); full = look(run(*rows)); circles = sum(x[0] == "СЦ-2" for x in quick)
    assert sorted(map(repr, quick)) == sorted(map(repr, full)) and circles >= 4 and n < len(made) and n <= 2 * circles


def test_early_moment_of_a_circle_is_not_lost():
    """Плотный файл, на котором прежний отсев по сумме возвратов терял ранний момент круга, и расчёт падал."""
    import random
    g = random.Random(6); n = g.choice([40, 60, 80]); rows = [op(round(g.random() * g.choice([48, 96, 168]), 3), *(lambda p: (f"A{p[0]}", f"A{p[1]}"))(g.sample(range(g.choice([5, 7, 9])), 2)), round(10 ** g.uniform(1.7, 2.8))) for _ in range(n)]
    found = [f for f in run(*rows).scenarios.moment if f.code == "СЦ-2"]; assert found and all(any(s["ts"] == f.cut_ts for s in f.steps) for f in found)


def test_same_flow_is_solved_once_in_all_recounts(monkeypatch):
    """В плотной сети круги пересобираются десятки раз. Один и тот же поток M10 решает один раз, а M09 остаётся прежним."""
    import random
    from collections import Counter
    from trace_aml import m09_flow as m09, m10_scenarios as m10
    solved, whole, inside = Counter(), m09._Flow.max_return, []; scenarios = m10.assess
    def counted(self, start, ops):
        if inside: solved[start, tuple(ops)] += 1
        return whole(self, start, ops)
    def watched(*a, **k):
        inside.append(1)
        try: return scenarios(*a, **k)
        finally: inside.pop()
    monkeypatch.setattr(m09._Flow, "max_return", counted); monkeypatch.setattr(m10, "assess", watched)
    g = random.Random(1); rows = [op(round(g.random() * 168, 3), *(lambda p: (f"A{p[0]}", f"A{p[1]}"))(g.sample(range(9), 2)), round(10 ** g.uniform(1, 2.8))) for _ in range(90)]
    assert sum(f.code == "СЦ-2" for f in run(*rows).scenarios.by_id.values()) >= 4 and len(solved) > 20 and max(solved.values()) == 1
