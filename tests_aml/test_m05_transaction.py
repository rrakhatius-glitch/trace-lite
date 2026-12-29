"""M05: операция на фоне прошлой истории счёта. Все случаи вымышленные, кроме помеченных «официальный файл»."""
import random
import statistics as st
from datetime import datetime, timedelta
from itertools import combinations
from math import log10

import pytest

from official_file import official_bytes
from test_m01_validation import make
from test_m09_flow import op
from trace_aml import analyze_bytes
from trace_aml.contracts import check_all
from trace_aml.m02_normalization import span
from trace_aml.m05_transaction import DAY, HOUR, METRICS, NOT_PROOF, deviation, spread
from trace_aml.profile_text import operation

D = 24                                                # часов в дне


def run(*rows, **m05):
    r = analyze_bytes(make(*rows), params={"M05": m05} if m05 else None); assert r.accepted, r.validation.issues
    return r


def far(when, *rest):
    """То же, что op, но для срока больше месяца."""
    return {**op(0, *rest), "timestamp": (datetime.fromisoformat(op(0, *rest)["timestamp"]) + timedelta(hours=when)).isoformat(sep=" ")}


def last(r):
    return r.operations.facts[max(r.operations.facts, key=lambda i: (span(r.dataset.by_id[i]), len(i), i))]


def past(*amounts, step=2 * D, to="P", start=0):
    """Прошлые операции счёта A каждые step часов, суммы в тысячах."""
    return [op(start + k * step, "A", f"{to}{k}", a) for k, a in enumerate(amounts)]


# --- примеры спецификации
def test_unusual_and_usual_large_amount():
    """TS-07, TS-08: 300 000 при истории 8–15 тыс. даёт 12,6; та же сумма при привычных 280–310 тыс. не отклоняется."""
    f = last(run(*past(8, 9.5, 10, 12, 15), op(300, "A", "X", 300))); assert f["amount_z"].value == pytest.approx(12.58, abs=.01) and f["amount_rank"].value == pytest.approx(1 / 6) and f["amount_z"].n == 5
    assert abs(last(run(*past(280, 310, 295, 305), op(300, "A", "X", 300)))["amount_z"].value) < .1
    assert last(run(*past(10, 10, 10, 10, 12), op(300, "A", "X", 30)))["amount_z"].value == pytest.approx(4.77, abs=.01)        # MAD = 0, работает нижний предел


def test_first_operation_has_nothing_to_compare_with():
    """TS-09: нет истории — нет показателя, а не ноль и не повышенный риск."""
    r = run(op(1, "A", "X", 300)); f = last(r); empty = {k for k, m in f.measures.items() if m.value is None}
    assert f.history_status == "none" and {"amount_z", "amount_z_no_episode", "amount_rank", "gap_ratio", "gap_days", "activity_sum_ratio", "new_payee_share_before"} <= empty and all(f[k].reason and f[k].n < 3 for k in empty)
    got = {x.metric: x for x in r.operations.of("T1")}; assert got["amount_z"].status == "insufficient_data" and got["amount_z"].value is None and "прошлых операций 0" in got["amount_z"].missing[0] and got["amount_z"].limitations[0] == "наблюдений: 0"
    assert got["burst_similar_days"].status == "not_applicable" and "Нельзя рассчитать" in operation(r.operations, "T1")


@pytest.mark.parametrize("n,status", [(0, "none"), (2, "none"), (3, "short"), (9, "short"), (10, "usable")])
def test_history_is_counted_and_named(n, status):
    f = last(run(*past(*[10 + k for k in range(n)]), op(900 / 2, "A", "X", 20))); assert (f.history, f.history_status, f["prior_outgoing"].value) == (n, status, n) and (f["amount_z"].value is None) == (n < 3) and (n < 3 or bool(f["amount_z"].note) == (n < 10))


def test_split_between_many_payees():
    """F-TI-05: 6 по 49 000 шести людям за 3 часа. Сила у порога меняется плавно, одному получателю условие не выполнено."""
    pay = lambda a, who: last(run(*[op(k / 2, "A", who(k), a) for k in range(6)]))["split_near_threshold"]
    many = lambda k: f"P{k}"
    assert pay(49, many)[:2] == (1, 6) and "50000" in pay(49, many).note and pay(46.999, many).value == pytest.approx(.8998, abs=1e-4) and pay(49.99999, many).value == 1 and pay(40, many).value == 0
    assert pay(49, lambda k: "P").value == 0 and pay(49, lambda k: f"P{k % 2}").value == 0
    assert last(run(*[op(k * 9, "A", f"P{k}", 49) for k in range(6)]))["split_near_threshold"].value == 0                       # за сутки только три


def test_regular_payment_is_recognised():
    """F-TI-06: 30 000 каждые 7 дней. Платёж на 5 минут раньше и сумма на 10 % больше ряда не рвут."""
    f = last(run(*[op(10 + 7 * D * k, "A", "ДОМ", 30) for k in range(3)])); assert [f[k].value for k in ("repeat_count", "repeat_interval_days", "repeat_spread", "payee_payments_before")] == [3, 7, 0, 2]
    f = last(run(*[op(10 + 7 * D * k, "A", "ДОМ", 30) for k in range(5)])); assert f["repeat_count"].value == 5 and f["amount_z"].value == 0
    assert last(run(op(10, "A", "ДОМ", 30), op(10 + 7 * D - 1 / 12, "A", "ДОМ", 33)))["repeat_count"].value == 2
    assert last(run(op(10, "A", "ДОМ", 30), op(10 + 7 * D, "A", "ДОМ", 40)))["repeat_count"].value == 1 and last(run(op(10, "A", "ДОМ", 30), op(10 + 5 * D, "A", "ДОМ", 30)))["repeat_count"].value == 1

    for row in ((90, 100, 120), (130, 118, 100)):     # первый платёж далёк от последнего, но близок к медиане ряда (TI-2)
        assert last(run(*[op(10 + 7 * D * k, "A", "ДОМ", a) for k, a in enumerate(row)]))["repeat_count"].value == 3


def test_series_is_compared_with_other_days():
    """F-TI-03: пачка из 4 платежей. У одного счёта такие пачки бывали, у другого нет."""
    burst = lambda h, a=20: [op(h + k / 10, "A", f"Q{h}{k}", a) for k in range(4)]
    usual, new = last(run(*burst(10), *burst(10 + 3 * D), *burst(10 + 6 * D), *burst(10 + 9 * D))), last(run(*past(20, 20, 20), *burst(10 + 9 * D)))
    assert (usual["burst_count"].value, usual["burst_similar_days"][:2]) == (4, (3, 3)) and (new["burst_count"].value, new["burst_similar_days"][:2]) == (4, (0, 3))
    assert last(run(*past(20, 20), *burst(10 + 9 * D)))["burst_similar_days"].value is None


# --- перемены поведения
def test_awakening_on_synthetic_data():
    """TS-11, вымышленный счёт: обычный перерыв 48 ч, молчание 696 ч, затем 3 × 200 000. Отметки нет, есть только показатель."""
    rows = [far(48 * k, "A", f"P{k}", 10) for k in range(5)] + [far(192 + 696 + k, "A", f"N{k}", 200) for k in range(3)]; r = run(*rows); f = r.operations.facts["T6"]
    assert f["gap_ratio"][:2] == (14.5, 4) and f["gap_days"].value == 29 and r.operations.facts["T7"]["gap_ratio"].value < .1
    p = r.accounts.profiles["A"]; assert (p.dormancy_ratio, p.dormancy_txn, p.sum_after_gap) == (14.5, "T6", 600_000_00)
    assert r.accounts.before("T6").dormancy_ratio == 1 and r.accounts.before("T7").sum_after_gap == 200_000_00                 # будущие траты в облик на момент не попали


def test_account_seen_first_in_the_middle_is_not_awake():
    """TS-12: до первой операции счёта ничего не известно, «пробуждение» не утверждается."""
    r = run(op(1, "Z", "Y", 10), op(20 * D, "A", "X", 300)); f = r.operations.facts["T2"]; assert f["gap_days"].value is None and "неизвестно" in f["gap_days"].reason and r.accounts.profiles["A"].dormancy_ratio is None


def test_sudden_activity_is_measured_against_own_maximum():
    f = last(run(*past(10, 10, 10, 10), *[op(20 * D + k, "A", f"N{k}", 50) for k in range(6)])); assert f["activity_count_ratio"][:2] == (6, 4) and f["activity_sum_ratio"].value == 30


def test_two_bases_of_usual_amount_are_both_shown():
    """TI-1 открыт. Шесть крупных подряд делают друг друга «нормой»; база без последних 12 часов этого не допускает."""
    f = last(run(*past(10, 11, 12, 10), *[op(20 * D + k / 2, "A", f"N{k}", 300) for k in range(6)])); a, b = f["amount_z"], f["amount_z_no_episode"]
    assert a.value < 1 < 10 < b.value and (a.n, b.n) == (9, 4); r = run(*past(10, 11, 12, 10), *[op(20 * D + k / 2, "A", f"N{k}", 300) for k in range(6)]); assert "TI-1" in operation(r.operations, "T10") and "TI-1" in r.passport["limitations"]["new_core_questions"]


# --- время
def test_simultaneous_operations_are_not_history():
    """MD-02: шесть платежей одной секунды. Значение — без остальных, верхний предел — вместе с ними."""
    r = run(*[op(5, "A", f"P{k}", 49) for k in range(6)])
    for f in r.operations.facts.values():
        assert (f.history, f.unclear) == (0, 5) and f["burst_count"][:1] + f["burst_count"][3:4] == (1, 6) and (f["split_near_threshold"].value, f["split_near_threshold"].upper) == (0, 1) and "порядок" in f["burst_similar_days"].reason
    x = next(x for x in r.operations.of("T1") if x.metric == "burst_count"); assert (x.lower, x.value, x.upper, x.uncertainty_kind) == (1, 1, 6, "order_unknown")


def network(g, n=30, accounts="ABCD", hours=(0, .3, .5, 24, 24.2, 24.4, 48, 49, 50, 100, 168, 170, 172, 240, 268, 336, 337, 400, 504), amounts=(1, 10, 11, 30, 46, 49, 49.5, 95, 99, 300, 900)):
    """Плотная сеть: совпадения времени, запись без секунд, повторы сумм и получателей, пропуски возраста."""
    rows, seen = [], set()
    while len(rows) < n:
        s, r = g.sample(accounts, 2); h = g.choice(hours) + g.choice([0, 0, 1 / 60, 1 / 120]); a = g.choice(amounts)
        if (h, s, r, a) in seen: continue
        seen.add((h, s, r, a)); x = op(h, s, r, a)
        if g.random() < .15: x["timestamp"] = x["timestamp"][:-3]
        if g.random() < .2: x["sender_account_age_days"] = ""
        rows.append(x)
    return rows


def value(m):
    return m.value, m.n, m.reason, m.upper


def test_no_future_is_used():
    """TS-20. Для каждой операции: файл обрезан сразу после неё — показатели и облик счёта на этот момент те же. Чужое будущее тоже не влияет."""
    g, checked = random.Random(20), 0
    for _ in range(25):
        rows = [{**x, "transaction_id": f"T{k}"} for k, x in enumerate(network(g))]; full = run(*rows); at = {i: span(t) for i, t in full.dataset.by_id.items()}
        for i in g.sample(sorted(at), 8):
            seen = [x for x in rows if at[x["transaction_id"]][0] < at[i][1]]; other = [op(3000 + k, "A", "BCD"[k % 3], 999, f"F{k}") for k in range(5)]
            for part in (run(*seen), run(*seen, *[{**x, "timestamp": x["timestamp"].replace("2026-11", "2026-12").replace("2026-12-", "2027-01-")[:7] + "-01 00:00:00"} for x in other])):
                assert part.operations.facts[i] == full.operations.facts[i]; a, b = part.accounts.before(i), full.accounts.before(i)
                skip = {"dataset_id", "run_id", "profile_id"}; assert {k: getattr(a, k) for k in a.__slots__ if k not in skip} == {k: getattr(b, k) for k in b.__slots__ if k not in skip}
            checked += 1; assert all(at[s][1] <= at[i][0] or s == i for s in full.operations.sources(i, "history"))
    assert checked == 200


def simple(ds, i):
    """Те же показатели другой программой: прямо по определению, без скользящих окон."""
    x = ds.by_id[i]; at = {t.transaction_id: span(t) for t in ds.transactions}; a, b = at[i]; amt = lambda o: o.amount_minor
    own = [t for t in ds.transactions if t.sender_account_id == x.sender_account_id and t is not x]; prior = [t for t in own if at[t.transaction_id][1] <= a]; near = [t for t in own if at[t.transaction_id][1] > a and at[t.transaction_id][0] < b]
    since = lambda ops, h, end=a: [t for t in ops if at[t.transaction_id][0] >= end - h * HOUR]; out = {"prior_outgoing": len(prior)}
    def z(ops):
        if len(ops) < 3: return None
        y = [log10(amt(t)) for t in ops]; m = st.median(y); return (log10(amt(x)) - m) / max(1.4826 * st.median(abs(v - m) for v in y), .1)
    out["amount_z"] = z(prior); out["amount_z_no_episode"] = z([t for t in prior if at[t.transaction_id][1] <= a - 12 * HOUR]); out["amount_rank"] = (1 + sum(amt(t) >= amt(x) for t in prior)) / (len(prior) + 1) if len(prior) > 2 else None
    w = since(prior, 1) + [x]; out["burst_count"] = len(w); out["burst_sum"] = sum(map(amt, w)); out["burst_similar_days"] = None
    if len(w) >= 3:
        start = min(at[t.transaction_id][0] for t in w); old = [t for t in own if at[t.transaction_id][0] < start - 12 * HOUR]; days = {at[t.transaction_id][0] // DAY for t in old}
        like = {at[t.transaction_id][0] // DAY for t in old if (s := [u for u in old if 0 <= at[u.transaction_id][0] - at[t.transaction_id][0] <= HOUR]) and 2 * len(s) >= len(w) and 10 * sum(map(amt, s)) >= sum(map(amt, w))}
        out["burst_similar_days"] = len(like) if len(days) >= 3 else None
    early = [t for t in prior if at[t.transaction_id][1] <= a - DAY]; day = since(prior, 24) + [x]
    around = lambda e: [t for t in own if at[e.transaction_id][0] - DAY <= at[t.transaction_id][0] < at[e.transaction_id][1]]
    out["activity_count_ratio"] = len(day) / max(len(around(e)) for e in early) if len(early) > 2 else None; out["activity_sum_ratio"] = sum(map(amt, day)) / max(sum(map(amt, around(e))) for e in early) if len(early) > 2 else None
    def split(ops):
        best = 0
        for limit in (5e6, 1e7, 2e7, 5e7, 1e8):
            s = [t for t in ops if amt(t) < limit]
            if amt(x) < limit and len(s) >= 4 and len({t.receiver_account_id for t in s}) >= 3 and sum(map(amt, s)) >= limit: best = max(best, st.fmean(min(1, max(0, (amt(t) / limit - .85) / .1)) for t in s))
        return best
    out["split_near_threshold"] = split(day); out["orders"] = [split(day + list(s)) for n in range(len(near) + 1) for s in combinations(near, n)] if 0 < len(near) < 7 else None
    out["payee_payments_before"] = sum(t.receiver_account_id == x.receiver_account_id for t in prior)
    out["new_payee_share_before"] = sum(not any(u.receiver_account_id == t.receiver_account_id and at[u.transaction_id][1] <= at[t.transaction_id][0] for u in own) for t in prior) / len(prior) if len(prior) > 2 else None
    out["gap_days"] = (a - max(at[t.transaction_id][0] for t in prior)) / DAY if prior else None
    return out


def test_every_number_equals_a_direct_count():
    g, met = random.Random(8), set()
    for k in range(90):
        r = run(*(network(g, 30, "ABC") if k % 3 else network(g, 30, "ABCDE", [j / 2 for j in range(80)] if k % 2 else [5, 6, 7, 8], [44, 46, 49, 49.5, 95, 99])))      # каждая третья сеть — суммы у порогов, часть из них одновременно
        for i, f in r.operations.facts.items():
            for k, v in simple(r.dataset, i).items():
                if k == "orders":                     # предел обязан накрывать любой порядок одновременных операций
                    if v: x = next(x for x in r.operations.of(i) if x.metric == "split_near_threshold"); assert x.lower - 1e-9 <= min(v) and max(v) <= x.upper + 1e-9, (i, v, x); met |= {k} if len(set(v)) > 2 else set()
                    continue
                m = f[k].value; assert (m is None) == (v is None) and (v is None or m == pytest.approx(v)), (k, i, m, v)
                if v: met.add(k)
    assert {"burst_similar_days", "split_near_threshold", "activity_sum_ratio", "orders"} <= met


def test_row_order_and_ids_do_not_matter():
    g = random.Random(15)
    for _ in range(25):
        rows = network(g); base = None
        for _ in range(3):
            order = list(range(len(rows))); g.shuffle(order); label = [f"x{k}" for k in order]; g.shuffle(label); name = dict(zip(label, order))
            r = run(*[{**rows[k], "transaction_id": i} for i, k in zip(label, order)]); got = {name[i]: (f.history, f.unclear, {k: value(m) for k, m in f.measures.items()}) for i, f in r.operations.facts.items()}
            base = base or got; assert got == base


# --- границы значений
def test_spread_equals_the_usual_median():
    g = random.Random(4)
    for _ in range(500):
        v = sorted(g.choice([g.random(), 1, 2, 2.5]) for _ in range(g.randint(1, 40))); m = st.median(v); assert spread(v, m) == pytest.approx(st.median(abs(x - m) for x in v), abs=1e-12)


def test_extreme_amounts_and_empty_fields():
    """От 1 тиына до предела ввода: показатели конечны, пропуски возраста, канала и города не мешают."""
    rows = [{**op(48 * k, "A", "X", 1), "amount": a, "sender_account_age_days": "", "channel": "", "city": ""} for k, a in enumerate(["0.01", "1000000000000", "0.01", "1000000000000", "0.01"])]
    r = run(*rows); check_all("C-02", list(r.operations.results())); assert all(abs(f["amount_z"].value) < 150 for f in r.operations.facts.values() if f["amount_z"].value is not None) and r.accounts.profiles["A"].age_days is None


def test_transfer_to_oneself_is_not_an_outgoing_payment():
    r = run(op(1, "A", "A", 100), op(50, "A", "B", 100)); assert all(m.value is None for m in r.operations.facts["T1"].measures.values()) and r.operations.facts["T2"].history == 0


# --- смысл
def test_metrics_are_not_evidence():
    """Новый получатель, сумма и активность — только показатели: ни балла, ни уровня, ни слов обвинения."""
    r = run(*past(8, 9.5, 10, 12, 15), op(300, "A", "X", 300)); got = r.operations.of("T6"); assert all(x.limitations[-1] == NOT_PROOF and x.time_slice == "as_of" and x.cut_ts == x.time_to for x in got)
    assert METRICS["payee_payments_before"].family == METRICS["new_payee_share_before"].family == "CONTEXT" and not any(w in k for k in r.data() for w in ("score", "risk")) and r.passport["results"].get("score") is None
    text = operation(r.operations, "T6").lower(); assert "баллов не даёт" in text and not any(w in text for w in ("преступ", "мошен", "отмыв", "вероятност"))


def test_official_file_operations():
    """Официальный файл: доступность показателей и полосы у порога. Числа совпадают с независимым подсчётом при подготовке этапа."""
    r = analyze_bytes(official_bytes()); s = r.operations.summary(); assert s["history"] == {"none": 467, "short": 453, "usable": 80} and s["available"]["amount_z"] == 533 and s["available"]["gap_ratio"] == 418
    assert [(x.value, x.status) for x in r.operations.totals][:2] == [(14, "ok"), (None, "insufficient_data")] and all(x.time_slice == "retro" and x.subject_type == "dataset" for x in r.operations.totals)
    ds = r.dataset
    for i in list(ds.by_id)[::23]:
        for k, v in simple(ds, i).items():
            if k != "orders": assert r.operations.facts[i][k].value == (None if v is None else pytest.approx(v))
    n = check_all("C-02", list(r.operations.results())); assert len(n) == 1000 * len(METRICS) + 5
    assert not [f for f in r.operations.facts.values() if f["gap_ratio"].value is not None and f["gap_ratio"].value >= 10 and f["gap_days"].value >= 14]          # «пробуждений» в файле нет


def test_city_channel_and_age_do_not_enter_the_comparison():
    g = random.Random(5); rows = network(g); other = [{**x, "city": g.choice(["Алматы", "", "Астана"]), "channel": g.choice(["", "card"]), "sender_account_age_days": g.choice(["", "3", "900"])} for x in rows]
    a, b = run(*rows).operations.facts, run(*other).operations.facts; assert all(value(a[i][k]) == value(b[i][k]) for i in a for k in METRICS)


def test_silence_before_a_usual_payment_is_only_a_description():
    """Обычный случай: отпуск на 40 дней, затем привычная аренда. Перерыв виден, но сумма обычная, получатель прежний, и текст ничего не утверждает."""
    r = run(*[far(48 * k, "A", "ДОМ", 100) for k in range(5)], far(192 + 40 * D, "A", "ДОМ", 100)); f = r.operations.facts["T6"]
    assert f["gap_ratio"].value == 20 and f["amount_z"].value == 0 and f["payee_payments_before"].value == 5 and "Необычно для счёта не значит подозрительно" in operation(r.operations, "T6")
