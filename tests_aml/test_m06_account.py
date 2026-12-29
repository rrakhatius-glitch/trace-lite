"""M06: облик счёта C-03. Пять профилей официального файла сверены прямым подсчётом по CSV."""
import csv
import io
import random
import statistics as st
from collections import Counter
from dataclasses import replace
from datetime import datetime

import pytest

from official_file import official_bytes
from test_m05_transaction import D, network, run
from test_m09_flow import op
from trace_aml import analyze_bytes
from trace_aml.contracts import ContractError, check, check_all
from trace_aml.m06_account import concentration, holding, night, overlap, through
from trace_aml.m05_transaction import HOUR
from trace_aml.profile_text import account, habit


def test_formulas_from_the_specification():
    assert through(1_000_000, 970_000) == .97 and through(5, 0) is None and concentration(dict(a=85, b=5, c=5, d=5)) == pytest.approx(.73) and concentration(dict(a=1, b=1, c=1, d=1)) == .25 and concentration({}) is None
    assert overlap({"A", "B", "C"}, {"C", "D", "E"}) == .2 and [night(h * HOUR) for h in (0, 3, 5, 6, 7, 12, 23, 23.5)] == [1, 1, 1, .5, 0, 0, 0, .5]


def test_profile_of_a_simple_account():
    r = run(op(0, "S", "A", 100), op(10, "A", "B", 40), op(20, "A", "B", 60), op(30, "S", "A", 50)); p = r.accounts.profiles["A"]
    assert (p.n_in, p.n_out, p.sum_in, p.sum_out, p.n_payers, p.n_payees, p.repeat_pairs, p.new_payees_share, p.pass_through) == (2, 2, 150_000_00, 100_000_00, 1, 1, 1, .5, pytest.approx(2 / 3))
    assert p.median_hold_h == dict(fifo=20, lifo=20, fifo_seen_share=1, lifo_seen_share=1) and p.b0_min == 0 and p.median_gap_h == 10 and p.history_status == "none" and "нужно не меньше 3" in p.missing["mad_log_out"]


def test_account_without_operations_on_one_side():
    """Нулевая активность — это «нет данных» с причиной, а не ноль и не подозрение."""
    r = run(op(0, "S", "A", 100)); p, q = r.accounts.profiles["A"], r.accounts.profiles["S"]
    assert (p.n_out, p.median_out, p.night_share, p.hhi_out, p.pass_through, p.median_hold_h) == (0, None, None, None, None, None) and p.missing["median_out"] == "исходящих операций нет" and q.missing["median_in"] == "поступлений нет" and p.missing["age_days"]
    empty = r.accounts.before("T1"); assert (empty.n_in, empty.n_out, empty.last_seen, empty.time_slice) == (0, 0, None, "as_of") and "нет данных" in account(empty)


def test_holding_equals_moving_single_coins():
    """FIFO и LIFO сверены ведением каждой монеты отдельно."""
    g = random.Random(6)
    for _ in range(300):
        t = sorted(g.sample(range(1, 60), 8)); ins = [(a * HOUR, a * HOUR, g.randint(1, 5)) for a in t if a % 2]; outs = [(a * HOUR, g.randint(1, 5)) for a in t if not a % 2]; opening = g.randint(0, 4)
        for last in (False, True):
            coins, held = [None] * opening, []
            for at, n, kind in sorted([(a, n, 1) for a, _, n in ins] + [(a, n, 0) for a, n in outs]):
                if kind: coins += [at] * n
                else:
                    for _ in range(min(n, len(coins))):
                        c = coins.pop(-1 if last else 0)
                        if c is not None: held.append((at - c) / HOUR)
            assert holding(ins, outs, opening, last) == ((st.median_low(held), len(held)) if held else (None, 0))


def test_models_of_holding_are_shown_together():
    r = run(op(0, "S", "A", 100), op(40, "S", "A", 100), op(41, "A", "B", 100)); p = r.accounts.profiles["A"]; assert (p.median_hold_h["fifo"], p.median_hold_h["lifo"]) == (41, 1) and any("ни одна не выбрана" in x for x in p.limitations)


def test_change_of_counterparties_and_activity():
    rows = [op(k * D, "A", f"P{k % 3}", 10) for k in range(9)] + [op((20 + k) * D, "A", f"N{k % 3}", 70) for k in range(6)]; r = run(*rows); p = r.accounts.profiles["A"]
    assert p.counterparty_overlap == 0 and 10 ** p.activity_change == pytest.approx(420 / 90) and p.history_status == "usable"
    early = r.accounts.before("T9"); assert early.counterparty_overlap == 1 and early.activity_change is None and early.period_to == early.cut_ts          # середина — наблюдаемого периода, не файла


def test_row_order_ids_and_repeat():
    g = random.Random(2); skip = {"dataset_id", "run_id", "profile_id", "source_transaction_ids", "dormancy_txn"}; seen = lambda p: {k: getattr(p, k) for k in p.__slots__ if k not in skip}
    for _ in range(25):
        rows = network(g); base = None
        for _ in range(3):
            g.shuffle(rows); label = [f"x{k}" for k in range(len(rows))]; g.shuffle(label); r = run(*[{**x, "transaction_id": i} for x, i in zip(rows, label)]); got = {a: seen(p) for a, p in r.accounts.profiles.items()}
            base = base or got; assert got == base
        assert sum(p.sum_out for p in r.accounts.profiles.values()) == sum(p.sum_in for p in r.accounts.profiles.values()) == sum(t.amount_minor for t in r.dataset.transactions)
    raw = official_bytes(); a, b = analyze_bytes(raw), analyze_bytes(raw); assert a.data() == b.data() and a.passport["result_hash"] == b.passport["result_hash"]


def test_first_of_simultaneous_operations_is_not_chosen():
    """MD-02: после перерыва две операции одной секунды. Перерыв показан, операция не названа."""
    rows = [op(48 * k, "A", f"P{k}", 10) for k in range(5)] + [op(500, "A", "X", 70), op(500, "A", "Y", 80)]; p = run(*rows).accounts.profiles["A"]
    assert p.dormancy_txn is None and p.sum_after_gap == 150_000_00 and p.dormancy_ratio == pytest.approx(308 / 48) and "не названа" in " ".join(p.limitations) and "перед операцией" not in account(p)


def test_contract_refuses_a_silent_gap():
    p = run(op(0, "S", "A", 100)).accounts.profiles["A"]
    for bad in (dict(missing={k: v for k, v in p.missing.items() if k != "median_out"}), dict(cut_ts="2026-11-01 00:00:00"), dict(n_in=5), dict(hhi_in=2.0)):
        with pytest.raises(ContractError): check("C-03", replace(p, **bad))


def test_habit_does_not_change_the_path():
    r = run(op(0, "A", "ДОМ", 100), op(1, "S", "M", 5), op(2, "M", "ДОМ", 5), op(48, "M", "ДОМ", 6), op(96, "M", "ДОМ", 5), op(200, "S", "M", 100), op(203, "M", "ДОМ", 99)); p = next(p for p in r.flow.paths if p.kind == "transit" and p.steps[0]["txn_id"] == "T6"); h = r.habits[p.path_id]
    assert (h.payments, h.with_history, h.to_known) == (("T7",), 1, 1) and p.strength == 1 and all(x.signal_family == "CONTEXT" for x in h.results) and "На риск не влияет" in habit(h, r.operations); assert set(r.habits) == set(r.flow.path)


@pytest.mark.parametrize("name", ["ACC0126", "ACC0109", "ACC0019", "ACC0055", "ACC0174"])
def test_official_profile_equals_direct_count(name):
    r = analyze_bytes(official_bytes()); p = r.accounts.profiles[name]; rows = list(csv.DictReader(io.StringIO(official_bytes().decode("utf-8-sig")))); money = lambda x: round(float(x["amount"]) * 100)
    out, inn = [x for x in rows if x["sender_account"] == name], [x for x in rows if x["receiver_account"] == name]; when = sorted(datetime.fromisoformat(x["timestamp"]) for x in out)
    paid, got = Counter(), Counter()
    for x in out: paid[x["receiver_account"]] += money(x)
    for x in inn: got[x["sender_account"]] += money(x)
    assert (p.n_out, p.n_in, p.sum_out, p.sum_in, p.n_payees, p.n_payers) == (len(out), len(inn), sum(paid.values()), sum(got.values()), len(paid), len(got)) and p.active_days == len({w.date() for w in when})
    assert p.median_out == (st.median(map(money, out)) if out else None) and p.median_in == (st.median(map(money, inn)) if inn else None) and p.median_gap_h == (pytest.approx(st.median((b - a).total_seconds() / 3600 for a, b in zip(when, when[1:]))) if len(when) > 1 else None)
    assert p.hhi_out == (pytest.approx(sum((v / sum(paid.values())) ** 2 for v in paid.values())) if out else None) and p.last_seen == max(x["timestamp"] for x in out + inn) and p.repeat_pairs == sum(v > 1 for v in Counter(x["receiver_account"] for x in out).values())


def test_official_accounts():
    """Официальный файл: сумма по счетам равна сумме по операциям, хватает истории у 27 счетов."""
    r = analyze_bytes(official_bytes()); v = r.accounts.profiles.values(); check_all("C-03", v); assert len(v) == 205 and sum(p.sum_out for p in v) == sum(p.sum_in for p in v) == 5_257_019_000 and r.accounts.summary()["history_out"]["usable"] == 27
    assert sum(p.n_out == 0 for p in v) == 24 and sum(p.n_in == 0 for p in v) == 16 and sum(p.counterparty_overlap is not None for p in v) == 104 and sum(p.b0_min > 0 for p in v) == 129


def test_account_names_do_not_matter():
    """Счета переименованы: показатели операций и облики те же. Сети вымышленные и официальный файл."""
    g = random.Random(12); skip = {"dataset_id", "run_id", "profile_id", "account_id"}; seen = lambda p: {k: getattr(p, k) for k in p.__slots__ if k not in skip and k != "source_transaction_ids"}
    official = list(csv.DictReader(io.StringIO(official_bytes().decode("utf-8-sig"))))
    for rows in [*(network(g) for _ in range(15)), official]:
        rows = [{**x, "transaction_id": f"T{k}"} for k, x in enumerate(rows)]; names = sorted({x[c] for x in rows for c in ("sender_account", "receiver_account")}); other = [f"N{k:04d}" for k in range(len(names))]; g.shuffle(other); new = dict(zip(names, other))
        a, b = run(*rows), run(*[{**x, "sender_account": new[x["sender_account"]], "receiver_account": new[x["receiver_account"]]} for x in rows])
        assert all(a.operations.facts[i].measures == b.operations.facts[i].measures for i in a.operations.facts) and all(seen(p) == seen(b.accounts.profiles[new[n]]) for n, p in a.accounts.profiles.items())
