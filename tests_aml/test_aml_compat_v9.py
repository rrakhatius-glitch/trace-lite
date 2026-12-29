"""Совместимость с редакцией 9 и MD-02. Код trace_v9 только вызывается."""
import csv
import random

import pytest

from official_file import ROOT, official_bytes, official_rows
from test_m01_validation import make
from trace_aml import analyze_bytes
from trace_aml.compat_v9 import _orders, assess_v9, compare


@pytest.fixture(scope="module")
def official():
    run = analyze_bytes(official_bytes()); return run, assess_v9(run)


def test_official_scores_match_the_approved_file(official):
    approved = {r["transaction_id"]: float(r["risk_score"]) for r in csv.DictReader(open(ROOT / "results.csv", encoding="utf-8-sig"))}
    mine = {a.subject_id: a for a in official[1].assessments if a.time_slice == "retro"}
    assert set(mine) == set(approved) and all(abs(mine[i].score - v) < .0051 for i, v in approved.items()) and all(a.official for a in mine.values())
    assert not any(a.official for a in official[1].assessments if a.time_slice == "as_of") and official[1].order_check == "not_needed"


def test_two_paths_agree_on_the_official_file(official):
    c = compare(official_bytes(), official[0])
    assert c["scores_compared"] == 2000 and c["facts_compared"] == 410 and c["score_differences"] == c["facts_differences"] == c["undecided_by_order"] == []


def test_two_paths_agree_on_other_spelling():
    """Пробелы, T вместо пробела и лишние нули: исправленная запись даёт те же баллы, что и исходная."""
    rows = official_rows()[:150]; g = random.Random(5)
    for r in rows:
        if g.random() < .3: r["timestamp"] = r["timestamp"].replace(" ", "T")
        if g.random() < .3: r["amount"] = f"{float(r['amount']):.2f}"
        if g.random() < .3: r["city"] = f" {r['city']} "
        if g.random() < .2: r["sender_account_age_days"] = ""
    raw = make(*rows); c = compare(raw, analyze_bytes(raw))
    assert c["scores_compared"] == 300 and c["score_differences"] == c["facts_differences"] == []


def test_different_decisions_are_shown_not_hidden():
    raw = make({}, dict(amount="1e3")); c = compare(raw, analyze_bytes(raw))
    assert (c["old_accepts"], c["new_accepts"], c["same_decision"]) == (True, False, False)


def test_quality_never_changes_the_score():
    """Те же операции с пустым городом, странным каналом и пробелами: качество хуже, баллы те же."""
    rows = official_rows()[:200]; clean = assess_v9(analyze_bytes(make(*rows)))
    dirty = analyze_bytes(make(*[{**r, "city": "", "channel": " голубь "} for r in rows])); assert dirty.quality.can("transit") == "allowed" and {d.name: d.status for d in dirty.quality.dimensions}["completeness"] == "problem"
    assert assess_v9(dirty).raw_scores == clean.raw_scores


# --- MD-02
def collect(first, second, order=1):
    """Пять плательщиков на счёт S, первые два платежа одинаковы и приходят в одну секунду, затем вывод."""
    row = lambda i, t, s, r, a: dict(transaction_id=i, timestamp=f"2026-11-03 {t}", sender_account=s, receiver_account=r, amount=str(a), sender_account_age_days="400")
    rows = [row(first, "00:00:00", "B0", "S", 40_000), row(second, "00:00:00", "B1", "S", 40_000)] + [row(f"m{k}", f"0{k}:00:00", f"B{k}", "S", 40_000) for k in (2, 3, 4)] + [row("w", "14:00:00", "S", "P", 160_000)]
    return analyze_bytes(make(*rows[::order]))


def view(run, names):
    return [(n, a.time_slice, a.score, round(a.lower, 6), round(a.upper, 6)) for n, i in names.items() for a in assess_v9(run).assessments if a.subject_id == i]


def test_old_core_still_depends_on_id():
    """Сам дефект на месте: редакция 9 не менялась."""
    a, b = assess_v9(collect("a", "b")).raw_scores["retro"], assess_v9(collect("b", "a")).raw_scores["retro"]
    assert sorted((a["a"], a["b"])) == [0, 18.75] and a["a"] == b["a"] and a["b"] == b["b"]


def test_equal_payments_in_one_second_get_one_answer():
    """MD-02: ответ не зависит ни от ID, ни от порядка строк и одинаков для обоих платежей."""
    base = view(collect("a", "b"), {"B0": "a", "B1": "b", "w": "w"})
    assert view(collect("b", "a"), {"B0": "b", "B1": "a", "w": "w"}) == base == view(collect("a", "b", -1), {"B0": "a", "B1": "b", "w": "w"}) == view(collect("z9", "01"), {"B0": "z9", "B1": "01", "w": "w"})
    first, second = ([x[2:] for x in base if x[0] == n and x[1] == "retro"] for n in ("B0", "B1"))
    assert first == second == [(None, 0, 18.75)]


def test_unknown_order_is_reported():
    run = collect("a", "b"); r = assess_v9(run); a = r.get("a")
    assert (r.order_check, r.orders_tried, a.level, a.data_sufficiency, a.official) == ("complete", 2, "not_assessed", "insufficient", False) and "порядка" in a.reasons[0]["text"]
    assert run.quality.can("collect") == "limited" and any(i.code == "IN-T14" for i in run.quality.issues)
    assert len(compare(make(*[t.raw for t in run.dataset.transactions]), run)["undecided_by_order"]) >= 2


def test_copies_of_one_payment_get_one_answer():
    """Полностью одинаковые строки, отличающиеся только ID."""
    rows = official_rows()[:120]; twin = dict(rows[40]); g = random.Random(2); seen = set()
    for ids in (("x1", "x2", "x3"), ("x3", "x1", "x2"), ("9", "a", "0")):
        copies = [{**twin, "transaction_id": i} for i in ids]; table = [r for r in rows if r is not rows[40]] + copies; g.shuffle(table)
        r = assess_v9(analyze_bytes(make(*table))); answers = {(a.score, a.lower, a.upper) for i in ids for a in [r.get(i)]}
        assert len(answers) == 1; seen |= answers
    assert len(seen) == 1


def test_orders():
    for sizes, count, full in (([2], 2, True), ([4], 24, True), ([2, 2, 2], 8, True), ([3, 3], 24, False), ([5], 10, False), ([40], 24, False)):
        orders, complete = _orders(sizes)
        assert complete == full and (len(set(orders)) == count or not full) and len(orders) <= 24
        assert all(sorted(turn) == list(range(n)) for order in orders for turn, n in zip(order, sizes))


def test_partial_check_is_said_aloud():
    rows = [dict(transaction_id=f"T{k}", sender_account=f"B{k}", receiver_account="S") for k in range(6)]
    r = assess_v9(analyze_bytes(make(*rows)))
    assert r.order_check == "partial" and all("не все порядки" in a.analyst_flags[0] for a in r.assessments)


def test_answers_do_not_depend_on_id_near_the_collect_rule():
    """MD-02 на случайных наборах: полная проверка порядка даёт один ответ при любых ID, и неопределённость действительно встречается."""
    g, undecided, full = random.Random(11), 0, 0
    for _ in range(25):
        n = g.choice([5, 6]); hours = sorted([0, 0] + [g.choice([0, 1, 2, 3, 30, 47]) for _ in range(n - 2)])
        rows = [dict(timestamp=f"2026-11-{3 + h // 24:02d} {h % 24:02d}:00:00", sender_account=f"B{k}", receiver_account="S", amount="40000", sender_account_age_days="400") for k, h in enumerate(hours)]
        h = hours[-1] + g.choice([1, 10]); rows.append(dict(timestamp=f"2026-11-{3 + h // 24:02d} {h % 24:02d}:00:00", sender_account="S", receiver_account="P", amount=str(40_000 * (n - 1)), sender_account_age_days="400"))
        answers = []
        for _ in range(2):
            ids = [f"i{k}" for k in range(len(rows))]; g.shuffle(ids)
            r = assess_v9(analyze_bytes(make(*[{**x, "transaction_id": i} for x, i in zip(rows, ids)])))
            answers.append([(a.score, round(a.lower, 6), round(a.upper, 6)) for i in ids for a in [r.get(i)]])
        if r.order_check == "complete": full += 1; assert answers[0] == answers[1]
        undecided += any(a[0] is None for a in answers[0])
    assert full >= 10 and undecided >= 5


def test_equal_payments_get_one_answer_even_when_orders_are_too_many():
    """Пять одновременных поступлений — 120 порядков, перебраны не все. Два одинаковых платежа B0 всё равно не различаются."""
    pay = lambda t, s, a, r="S": dict(timestamp=f"2026-11-03 {t}", sender_account=s, receiver_account=r, amount=str(a), sender_account_age_days="400")
    rows = [pay("00:00:00", "B0", 40000), pay("00:00:00", "B0", 40000), pay("00:00:00", "B1", 20000), pay("00:00:00", "B2", 40000), pay("00:00:00", "B3", 40000), pay("02:00:00", "C0", 40000), pay("02:00:00", "C1", 40000), pay("14:00:00", "S", 180000, "P")]
    r = assess_v9(analyze_bytes(make(*rows))); a, b = r.get("T1"), r.get("T2")
    assert r.order_check == "partial" and (a.score, a.lower, a.upper) == (b.score, b.lower, b.upper) and a.score is None and a.upper > 2
