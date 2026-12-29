"""M10: сценарный анализ. Ожидания положительных, отрицательных и двойных случаев — в m10_cases.py, записаны до кода."""
import json
import os
import random
import subprocess
import sys
from dataclasses import fields, replace
from datetime import datetime, timedelta

import pytest

from m10_cases import B, CASES, KNOWN_ERRORS, collect, fan, hist, one, ring, routes, small
from official_file import official_bytes
from test_m01_validation import make
from test_m05_transaction import far
from trace_aml import analyze_bytes, m09_flow, m10_scenarios as m10
from trace_aml.contracts import CONTRACTS, ContractError, ScenarioFinding, check, plain
from trace_aml.m02_normalization import span
from trace_aml.scenario_catalog import CATALOG, VERDICTS
from trace_aml.scenario_text import finding, listing
from trace_aml.stories import build

IDS = ("finding_id", "result_id", "run_id", "dataset_id", "origin_key", "path_ids", "link_ids", "first_seen")
S = 1 / 3600                                          # секунда в часах


def table(rows): return [{**far(*r), "transaction_id": f"T{k:05d}"} for k, r in enumerate(rows)]


def go(rows, **conf):
    r = analyze_bytes(make(*(rows if isinstance(rows[0], dict) else table(rows))), params={"M10": conf} if conf else None); assert r.accepted, r.validation.issues
    return r


def found(r, code, where="findings"): return [x for x in getattr(r.scenarios, where) if x.code == code]


def verdict(rows, code, **conf):
    f = found(go(rows, **conf), code)
    return max(f, key=lambda x: x.time_to).verdict if f else "silent"


def body(x):
    """Содержание находки без идентификаторов, зависящих от файла."""
    d = {k: v for k, v in plain(x).items() if k not in IDS}
    return json.dumps(d, ensure_ascii=False, sort_keys=True, default=str)


def shape(x, ids=lambda i: i, accounts=lambda a: a):
    """То, что не должно зависеть от имён и порядка строк. Операции сравниваются по содержанию: полностью одинаковые различает только ID."""
    return (x.code, x.time_slice, x.verdict, x.cut_ts, x.time_from, x.time_to, tuple(sorted((s["ts"], accounts(s["from"]), accounts(s["to"]), s["amount_minor"], s["role"]) for s in x.steps)), tuple(sorted(accounts(a) for a in x.account_ids)), tuple((f["code"], f["state"]) for f in x.facts),
            tuple(sorted(o["code"] for o in x.ordinary)), tuple((a["name"], a["holds"]) for a in x.assumptions))


@pytest.fixture(scope="module")
def official(): return analyze_bytes(official_bytes(), "transactions.csv")


# M10 1.3.0. Ожидания m10_cases.py не переписаны; здесь перечислено, что изменилось и почему. Исправление разрешено владельцем после STEP-2:
# единственное поступление переслано новому получателю — это одна и та же форма, раньше она засчитывалась и как «ушло почти всё», и как «новый получатель».
# В файле нет ничего сверх формы, кроме необычной суммы, а обычная разовая помощь выглядит строка в строку так же. Находка остаётся, но простой отметкой.
CHANGED = {("СЦ-1", "П", "крупная необычная сумма ушла новому получателю через 25 минут"): "flag", ("СЦ-1", "П", "цепочка из четырёх операций"): "flag"}


# --- положительные, отрицательные и отказы
@pytest.mark.parametrize("name", CASES, ids=lambda n: f"{n[0]}-{n[1]}-{n[2]}")
def test_case_matches_expectation_written_before_code(name):
    rows, want = CASES[name]
    assert verdict(rows, name[0]) == CHANGED.get(name, want)


@pytest.mark.parametrize("name", KNOWN_ERRORS, ids=lambda n: f"{n[0]}-{n[1]}")
def test_indistinguishable_ordinary_life_is_a_recorded_error(name):
    """Обычный случай получает усиленную отметку. Это известная ошибка: по данным файла его не отличить."""
    rows, want = KNOWN_ERRORS[name]
    f = found(go(rows), name[0])[-1]
    assert f.verdict == want and CATALOG[name[0]].blind in finding(f)


# --- границы: ровно на пороге форма есть, шаг за порог — нет
FUND = (B - 4, "Z", "A", 300)
EDGE = {
    "СЦ-1 сумма": ("СЦ-1", lambda ok: [(B, "A", "M", 50 if ok else 49.99), (B + 1, "M", "X", 49)]),
    "СЦ-1 задержка 18 ч": ("СЦ-1", lambda ok: [(B, "A", "M", 300), (B + 18 + (0 if ok else S), "M", "X", 294)]),
    "СЦ-2 сумма": ("СЦ-2", lambda ok: [(B, "S", "M1", 100 if ok else 99.99), (B + 1, "M1", "M2", 99), (B + 2, "M2", "S", 98)]),
    "СЦ-2 доля 90 %": ("СЦ-2", lambda ok: [(B, "S", "M1", 100), (B + 1, "M1", "M2", 95), (B + 2, "M2", "S", 90 if ok else 89.99)]),
    "СЦ-3 окно 48 ч": ("СЦ-3", lambda ok: [(B - (0 if ok else S), "p1", "K", 50), (B + 10, "p2", "K", 50), (B + 48, "p3", "K", 50), (B + 50, "K", "Z", 145)]),
    "СЦ-3 вывод 24 ч": ("СЦ-3", lambda ok: [*collect(3, 50), (B + 26 + (0 if ok else S), "K", "Z", 145)]),
    "СЦ-3 доля 80 %": ("СЦ-3", lambda ok: [*collect(3, 50), (B + 5, "K", "Z", 120 if ok else 119.99)]),
    "СЦ-3 сумма": ("СЦ-3", lambda ok: [(B, "p0", "K", 40), (B + 1, "p1", "K", 40), (B + 2, "p2", "K", 20 if ok else 19.99), (B + 5, "K", "Z", 99)]),
    "СЦ-4 нижний край": ("СЦ-4", lambda ok: [(B + k, "A", f"r{k}", 42.5 if ok or k else 42.49) for k in range(4)]),
    "СЦ-4 сам порог": ("СЦ-4", lambda ok: [(B + k, "A", f"r{k}", 49.99 if ok or k else 50) for k in range(4)]),
    "СЦ-4 окно 24 ч": ("СЦ-4", lambda ok: [(B + 8 * k + (0 if ok or k < 3 else S), "A", f"r{k}", 45) for k in range(4)]),
    "СЦ-4 три получателя": ("СЦ-4", lambda ok: [(B + k, "A", f"r{k % (3 if ok else 2)}", 45) for k in range(4)]),
    "СЦ-5 нижний край": ("СЦ-5", lambda ok: one([47.5 if ok else 47.49, 48, 49])),
    "СЦ-5 окно 24 ч": ("СЦ-5", lambda ok: one([48, 48.5, 49], 12 + (0 if ok else S))),
    "СЦ-6 окно 60 мин": ("СЦ-6", lambda ok: [(B + k / 3 + (0 if ok or k < 3 else S), "A", f"n{k}", 20 + k) for k in range(4)]),
    "СЦ-7 перерыв 14 дней": ("СЦ-7", lambda ok: [*hist("A", 6, 24), (120 + 14 * 24 - (0 if ok else S), "A", "n", 600)]),
    "СЦ-7 сумма": ("СЦ-7", lambda ok: [*hist("A"), (240 + 960, "A", "n", 300 if ok else 299.99)]),
    "СЦ-7 поступление за 72 ч": ("СЦ-7", lambda ok: [*hist("A"), (240 + 960 - 72 - (0 if ok else S), "Z", "A", 650), (240 + 960, "A", "n", 600)]),
    "СЦ-8 ветка": ("СЦ-8", lambda ok: [(B + k, "S", f"m{k}", a) for k, a in enumerate((60, 60, 30 if ok else 29.99))] + [(B + 5 + k, f"m{k}", "T", a) for k, a in enumerate((59, 59, 29))]),
    "СЦ-8 доля 85 %": ("СЦ-8", lambda ok: [(B + k, "S", f"m{k}", 100) for k in range(3)] + [(B + 5 + k, f"m{k}", "T", 85 if ok or k else 84.99) for k in range(3)]),
    "СЦ-9 шаг 24 ч": ("СЦ-9", lambda ok: [(B, "a", "M", 90), (B + 24 + (0 if ok else S), "M", "w", 89), (B + 72, "b", "M", 91), (B + 75, "M", "x", 90)]),
    "СЦ-9 сутки между маршрутами": ("СЦ-9", lambda ok: [(B, "a", "M", 90), (B + 1, "M", "w", 89), (B + 24 - (0 if ok else S), "b", "M", 91), (B + 25, "M", "x", 90)]),
}


@pytest.mark.parametrize("name", EDGE)
def test_boundary_is_included_and_next_step_is_not(name):
    code, rows = EDGE[name]
    assert verdict(rows(True), code) != "silent" and verdict(rows(False), code) == "silent"


@pytest.mark.parametrize("n, want", [(0, "refused"), (2, "refused"), (3, "strong")])
def test_split_needs_three_past_payments(n, want):
    assert verdict([*hist("A", n), FUND, *small(6)], "СЦ-4") == want


@pytest.mark.parametrize("n, want", [(4, "refused"), (5, "flag")])
def test_sleep_needs_five_past_payments(n, want):
    assert verdict([*hist("A", n), (240 + 960, "A", "n", 600)], "СЦ-7") == want


def test_self_transfer_and_record_without_seconds_and_age():
    rows = table([*hist("M"), (B, "A", "M", 300), (B + .2, "M", "M", 295), (B + 1, "M", "X", 294)]); rows[-1]["timestamp"] = rows[-1]["timestamp"][:16]; rows[-1]["sender_account_age_days"] = ""
    assert [len(x.steps) for x in found(go(rows), "СЦ-1")] == [2]


@pytest.mark.parametrize("change", [dict(city="Город"), dict(channel="web"), dict(sender_account_age_days="0")])
def test_context_alone_never_creates_a_scenario(change):
    rows = [{**r, **change} for r in table([*hist("A", 8), (B, "A", "new", 900)])]
    assert not go(rows).scenarios.findings


# --- исходы
def test_new_payees_alone_are_not_enough():
    """СЦ-В2: два контекстных факта не дают усиленной отметки."""
    d = m10.Draft(); d.fact("a", "", True, context=True); d.fact("b", "", True, context=True)
    judge = lambda d: m10.Scan.verdict(None, d, [f for f in d.facts if f["counted"]])[0]
    assert judge(d) == "flag"
    d.fact("c", "", True); assert judge(d) == "strong"
    d.capped = "предел"; assert judge(d) == "flag"
    d.usual("x", "", ()); assert judge(d) == "ordinary"
    d.refusals.append("нет данных"); assert judge(d) == "refused"


def test_low_prorata_return_is_kept_but_capped():
    """СЦ-В1: возврат остаётся, усиленной отметки нет, причина названа."""
    rows, _ = CASES["СЦ-2", "П", "на пути много чужих денег: P меньше 0,75"]; f = found(go(rows), "СЦ-2")[0]
    assert f.numbers["P"] < .75 <= f.numbers["U"] and f.verdict == "flag" and "пропорциональном" in f.verdict_reason


def test_unusual_amount_must_hold_in_both_ti1_bases():
    """СЦ-В3. Перед пересылкой за час прошла другая крупная сумма: базы расходятся."""
    rows = [*[(48 * k, "M", f"s{k}", a) for k, a in enumerate((9, 9.5, 10))], *[(B - 6 + k, "M", f"b{k}", 280 + k) for k in range(5)], (B, "A", "M", 300), (B + .4, "M", "X", 294)]
    f = found(go(rows), "СЦ-1")[0]; z = f.numbers["ti1"]; facts = {x["code"]: x for x in f.facts}
    assert z["all_history"] < 3 <= z["without_recent"]
    assert not facts["unusual_amount"]["counted"] and "ti1_dependent" in facts and "TI-1" in facts["ti1_dependent"]["text"]
    assert {a["name"] for a in f.assumptions} >= {"TI-1: база — вся история", "TI-1: база без последних 12 часов"}


def test_fr2_characteristics_do_not_change_anything(monkeypatch):
    rows, want = CASES["СЦ-3", "П", "шесть новых плательщиков, вывод 96 %"]; a = found(go(rows), "СЦ-3")[0]
    assert set(a.numbers["fr2_seconds"]) == {"full", "sync", "weighted"} and a.verdict == want
    monkeypatch.setattr(m09_flow._Flow, "timing", lambda self, I, O: dict(full_s=1., sync_s=1., weighted_s=1., collect_s=0., payout_s=0., strength_basis="full", validated=False, compatibility=dict(full=self.joint(I, O), sync=.0, weighted=.0)))
    r = go(rows); b = found(replace(r, scenarios=m10.assess(r.dataset, r.run_id, r.operations, r.accounts, r.flow)), "СЦ-3")[0]
    assert b.numbers["fr2_seconds"] == dict(full=1., sync=1., weighted=1.) and (b.verdict, b.facts, b.ordinary, b.assumptions) == (a.verdict, a.facts, a.ordinary, a.assumptions)


def test_fund_is_the_same_for_every_series_scenario():
    """Поступление после начала серии её не оплачивало."""
    late = [*hist("A"), (B + 1, "Z", "A", 300), *small(6)]
    assert next(f for f in found(go(late), "СЦ-4")[0].facts if f["code"] == "single_funding")["state"] == "no"


def test_mostly_direct_return_is_not_a_circle():
    """Две трети вернулись напрямую, через второго посредника — меньше трети: кольца нет."""
    assert verdict([*hist("S"), (B, "S", "M1", 300), (B + 1, "M1", "S", 200), (B + 2, "M1", "M2", 95), (B + 3, "M2", "S", 94)], "СЦ-2") == "silent"


# --- временная утечка
def cut_rows(rows, moment): return [r for r in rows if r["timestamp"] <= moment]


@pytest.mark.parametrize("name", CASES, ids=lambda n: f"{n[0]}-{n[1]}-{n[2]}")
def test_as_of_does_not_change_when_the_future_is_cut_off(name):
    """Находка as_of на обрезанном файле та же, что на полном; до завершения формы её нет."""
    rows = table(CASES[name][0] + [(B + 60, "S", "future", 500), (B + 61, "future", "S", 495), (B + 62, "zz", "X", 77)]); full = go(rows).scenarios.moment
    for t in sorted({r["timestamp"] for r in rows})[::3] + [x.cut_ts for x in full]:
        if len(part := cut_rows(rows, t)) > 1: assert sorted(map(body, go(part).scenarios.moment)) == sorted(body(x) for x in full if x.cut_ts <= t), t


def test_official_as_of_equals_file_cut_at_that_moment(official):
    lines = official_bytes().decode("utf-8-sig").splitlines(); head, rows = lines[0], lines[1:]; k = head.split(",").index("timestamp"); full = official.scenarios.moment
    moments = sorted({x.cut_ts for x in full}); assert len(moments) > 15
    for t in moments:
        part = analyze_bytes("\n".join([head, *(r for r in rows if r.split(",")[k] <= t)]).encode())
        assert sorted(map(body, part.scenarios.moment)) == sorted(body(x) for x in full if x.cut_ts <= t), t


def test_local_rebuild_equals_full_rebuild_of_the_cut_file(official):
    ds, checked = official.dataset, 0; scan = m10.scan(ds, official.run_id, official.operations, official.accounts, official.flow)
    for x in official.scenarios.moment:
        if x.code not in ("СЦ-1", "СЦ-3", "СЦ-8"): continue
        cut = max(span(ds.by_id[i])[1] for i in x.completed_by); whole = scan.rebuild([i for i, (_, b) in scan.at.items() if b <= cut]); there = {l.link_id: l for l in whole.links}
        steps = [s["txn_id"] for s in x.steps]; near = [(i, o) for i in steps for o in steps if ds.by_id[i].receiver_account_id == ds.by_id[o].sender_account_id and span(ds.by_id[i])[1] <= span(ds.by_id[o])[0]]
        for l in filter(None, (scan.link(i, o, cut) for i, o in near)): assert plain(l) == plain(there[l.link_id]); checked += 1
    assert checked > 30


def test_what_happens_later_is_visible_only_in_the_whole_file():
    rows, _ = CASES["СЦ-4", "П", "получатели переслали дальше"]; r = go(rows)
    state = lambda x: next(f["state"] for f in x.facts if f["code"] == "payees_forwarded")
    assert [state(x) for x in found(r, "СЦ-4", "moment")] == ["no"] and [state(x) for x in found(r, "СЦ-4")] == ["yes"]
    shop = [*hist("S"), *hist("T"), *fan(4), *[(B + 100 + k, f"c{k}", "T", 25) for k in range(6)]]; r = go(shop)
    assert found(r, "СЦ-8", "moment")[0].verdict == "strong" and found(r, "СЦ-8")[0].verdict == "ordinary"


def test_later_spending_does_not_rewrite_the_link_at_the_moment():
    """Позже счёт тратит больше, чем получил: значит, остаток был. На момент пересылки этого ещё не видно."""
    r = go([(B, "A", "M", 300), (B + 1, "M", "X", 294), (B + 200, "M", "Y", 900)]); fifo = lambda x: next(a["holds"] for a in x.assumptions if "FIFO" in a["name"])
    assert fifo(found(r, "СЦ-1", "moment")[0]) is True and fifo(found(r, "СЦ-1")[0]) is False


# --- одновременные операции
def test_withdrawals_of_one_second_enter_together():
    rows = [*hist("K"), *collect(3, 50), *[(B + 5, "K", f"z{k}", 70) for k in range(3)]]
    assert sum(s["role"] == "вывод" for s in found(go(rows), "СЦ-3")[0].steps) == 3


def test_identical_operation_left_out_is_named():
    rows = [*hist("S"), (B, "S", "M1", 300), (B + 1, "M1", "M2", 297), (B + 1, "M1", "M2", 297), (B + 4, "M2", "S", 294)]
    f = found(go(rows), "СЦ-2")[0]; assert len(f.steps) == 3 and any("полностью такие же операции" in t for t in f.limitations)


def test_record_without_seconds_is_not_history_of_the_same_minute():
    """Платёж записан без секунд в ту же минуту: был ли он раньше, неизвестно, поэтому прошлым он не считается."""
    rows = table([*hist("M"), (B - 1, "A", "M", 300), (B, "M", "X", 5), (B + .5 / 60, "M", "X", 294)]); rows[-2]["timestamp"] = rows[-2]["timestamp"][:16]
    f = max(found(go(rows), "СЦ-1"), key=lambda x: x.time_to)
    assert next(x["state"] for x in f.facts if x["code"] == "new_payee") == "yes"


@pytest.mark.parametrize("code, rows, at", [
    ("СЦ-1", [*hist("M"), (B, "A", "M", 300)], (B, "M", "X", 294)),
    ("СЦ-3", [*hist("K"), *collect(2, 60), (B + 5, "p9", "K", 60)], (B + 5, "K", "Z", 170)),
    ("СЦ-9", [(B, "a", "M", 90), (B + 1, "M", "w", 89), (B + 72, "b", "M", 91)], (B + 72, "M", "x", 90))])
def test_unknown_order_is_refused_because_orders_disagree(code, rows, at):
    """Один порядок даёт форму, другой нет — поэтому отказ, а не выбор."""
    move = lambda d: (at[0] + d, *at[1:])
    assert verdict([*rows, move(S)], code) not in ("silent", "refused") and verdict([*rows, move(-S)], code) == "silent"
    f = found(go([*rows, at]), code)[0]
    assert f.verdict == "refused" and "одно время" in f.verdict_reason and [a["holds"] for a in f.assumptions if "порядок" in a["name"]] == [False]


def test_series_in_one_second_does_not_depend_on_order():
    rows = [*hist("A"), FUND, *[(B, "A", f"r{k}", 45 + .3 * k) for k in range(6)]]; r = go(rows)
    assert found(r, "СЦ-4")[0].verdict == "strong" and len(found(r, "СЦ-4", "moment")) == 1 and len(found(r, "СЦ-4", "moment")[0].completed_by) == 6


# --- перестановки и повтор
MIXED = CASES["СЦ-4", "П", "получатели переслали дальше"][0] + [(h + 700, *x) for h, *x in CASES["СЦ-2", "П", "кольцо из трёх счетов за 4 часа"][0]] + [(h, *x) for h, *x in CASES["СЦ-3", "П", "шесть новых плательщиков, вывод 96 %"][0]]


@pytest.mark.parametrize("seed", range(4))
def test_row_order_ids_and_account_names_do_not_matter(seed):
    rng, rows = random.Random(seed), table(MIXED); base = go(rows).scenarios
    names = sorted({r[k] for r in rows for k in ("sender_account", "receiver_account")}); fresh = [f"N{k:04d}" for k in range(len(names))]; rng.shuffle(fresh); acc = dict(zip(names, fresh))
    ids = {r["transaction_id"]: f"Z{k:05d}" for k, r in enumerate(rng.sample(rows, len(rows)))}
    moved = [{**r, "transaction_id": ids[r["transaction_id"]], "sender_account": acc[r["sender_account"]], "receiver_account": acc[r["receiver_account"]]} for r in rng.sample(rows, len(rows))]
    other = go(moved).scenarios
    for side in ("moment", "findings"): assert sorted(shape(x, ids.get, acc.get) for x in getattr(base, side)) == sorted(shape(x) for x in getattr(other, side))
    assert sorted(tuple(sorted(ids[i] for i in s.transaction_ids)) for s in base.stories.items) == sorted(tuple(sorted(s.transaction_ids)) for s in other.stories.items)


def test_shift_by_whole_weeks_changes_only_dates():
    rows = table(MIXED); later = [{**r, "timestamp": (datetime.fromisoformat(r["timestamp"]) + timedelta(weeks=5)).isoformat(sep=" ")} for r in rows]
    cut = lambda x: (x.code, x.verdict, tuple(s["txn_id"] for s in x.steps), tuple((f["code"], f["state"]) for f in x.facts))
    assert list(map(cut, go(rows).scenarios.findings)) == list(map(cut, go(later).scenarios.findings))


def test_repeat_and_new_process_give_the_same_hash(official, tmp_path):
    file = tmp_path / "t.csv"; file.write_bytes(official_bytes()); code = "import sys; from trace_aml import analyze_file; print(analyze_file(sys.argv[1]).passport['result_hash'])"
    for seed in ("1", "2"):
        out = subprocess.run([sys.executable, "-B", "-c", code, str(file)], capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": seed}, check=True).stdout.strip()
        assert out == official.passport["result_hash"]


# --- двойной учёт
def test_same_operations_are_one_story_and_counted_once():
    """СЦ-4 и СЦ-8 на одних операциях: один сигнал, обе находки открываются."""
    rows = [*hist("A"), *hist("T"), FUND, *small(4), *[(B + 6 + .5 * k, f"r{k}", "T", (47 - .3 * k) * .99) for k in range(4)]]; r = go(rows); st = r.scenarios.stories
    s = st.of(found(r, "СЦ-8")[0].finding_id)
    assert {p["code"] for p in s.parts} >= {"СЦ-4", "СЦ-8", "СЦ-1"} - ({"СЦ-1"} if not found(r, "СЦ-1") else set()) and len(set(s.transaction_ids)) == len(s.transaction_ids)
    assert s.entered_minor == s.entered_upper == 300_000_00 and all(i in r.scenarios.by_id for i in s.finding_ids)
    parts = {p["finding_id"]: p for p in s.parts}
    for i in s.finding_ids: x = r.scenarios.by_id[i]; assert (parts[i]["time_from"], parts[i]["time_to"]) == (x.time_from, x.time_to) and parts[i]["transaction_ids"] == tuple(y["txn_id"] for y in x.steps)


def test_transit_inside_a_ring_is_not_a_second_signal():
    r = go(CASES["СЦ-2", "П", "кольцо из трёх счетов за 4 часа"][0]); st = r.scenarios.stories
    assert len(st.items) == 1 and st.items[0].lead_id == found(r, "СЦ-2")[0].finding_id and st.items[0].entered_minor == 300_000_00 and st.totals["mentions"] > st.totals["transactions"] == 3


def fake(ds, base, ops, code="СЦ-1"):
    t = ds.by_id; steps = tuple(dict(txn_id=i, **{"from": t[i].sender_account_id, "to": t[i].receiver_account_id}, ts=t[i].ts_local, amount_minor=t[i].amount_minor, role="шаг") for i in ops)
    return replace(base, finding_id="scn_" + code + "-".join(ops), code=code, steps=steps)


def test_half_overlap_and_neighbours_of_neighbours_stay_apart():
    """СЦ-В5: ровно половина не объединяет; история не растёт «через соседа»."""
    r = go([(k, "a", f"b{k}", 10 + k) for k in range(12)] + CASES["СЦ-1", "П", "истории у посредника нет"][0]); ds = r.dataset; base = r.scenarios.findings[0]; i = [t.transaction_id for t in ds.transactions]
    f = lambda *ops: fake(ds, base, [i[k] for k in ops]); groups = lambda *xs: sorted(len(s.finding_ids) for s in build(ds, xs).items)
    assert groups(f(0, 1, 2, 3), f(2, 3, 4, 5)) == [1, 1] and groups(f(0, 1, 2, 3), f(1, 2, 3, 4)) == [2]
    st = build(ds, (f(0, 1, 2, 3, 4, 5), f(3, 4, 5, 6, 7), f(6, 7, 8)))       # второй примыкает к первому, третий пересекается только со вторым
    assert sorted(len(s.finding_ids) for s in st.items) == [1, 2] and all(s.related for s in st.items) and st.totals["transactions"] == 9


def test_account_sign_does_not_absorb_operations():
    r = go(CASES["СЦ-9", "П", "четыре маршрута в разные дни, один процент"][0]); st = r.scenarios.stories; hub = found(r, "СЦ-9")[0]
    assert hub.subject_type == "account" and hub.subject_id == "M" and st.of(hub.finding_id).finding_ids == (hub.finding_id,) and st.totals["transactions"] == 8


def test_entered_money_is_a_range_when_order_is_unknown():
    from trace_aml.stories import entered
    ds = go([(0, "a", "b", 100), (0, "b", "c", 90), (5, "c", "d", 80)]).dataset
    assert entered(ds, [t.transaction_id for t in ds.transactions]) == (100_000_00, 190_000_00)


def test_official_totals_count_each_operation_once(official):
    st, t = official.scenarios.stories, official.dataset.by_id; every = [i for x in official.scenarios.findings for i in {s["txn_id"] for s in x.steps}]
    assert st.totals["transactions"] == len(set(every)) < len(every) and st.totals["turnover_minor"] == sum(t[i].amount_minor for i in set(every))
    assert sorted(i for s in st.items for i in s.finding_ids) == sorted(x.finding_id for x in official.scenarios.findings)
    s = next(s for s in st.items if "T000803" in s.transaction_ids); assert len(s.transaction_ids) == 7 and s.entered_minor == 900_000_00


# --- не Risk Engine, контракты, остальные модули
def test_no_score_no_accusation_and_other_modules_untouched(official):
    assert not {"score", "risk", "probability"} & {f.name for f in fields(ScenarioFinding)}
    text = "\n".join(finding(x) for x in official.scenarios.by_id.values()) + listing(official.scenarios.stories, official.scenarios.by_id)
    assert not [w for w in ("мошенни", "преступ", "отмыва", "дроп", "виновн") if w in text.lower()]
    assert "не подтверждённое нарушение" in VERDICTS["strong"][1].replace("а не", "не") and all(x.claim_type == "hypothesis" for x in official.scenarios.by_id.values())
    before = json.dumps([plain(x) for x in official.flow.paths] + [plain(x) for x in official.accounts.profiles.values()], sort_keys=True, default=str)
    m10.assess(official.dataset, official.run_id, official.operations, official.accounts, official.flow)
    assert before == json.dumps([plain(x) for x in official.flow.paths] + [plain(x) for x in official.accounts.profiles.values()], sort_keys=True, default=str)


def test_contract_rejects_groundless_verdicts(official):
    x = next(x for x in official.scenarios.findings if x.verdict == "strong"); bad = [dict(facts=()), dict(ordinary=(dict(code="a", text="", source_transaction_ids=()),)), dict(verdict="refused"), dict(verdict="ordinary"), dict(cut_ts=x.time_to), dict(claim_type="fact"), dict(verdict="confirmed")]
    for change in bad:
        with pytest.raises(ContractError): check("C-02.scenario", replace(x, **change))
    assert CONTRACTS["C-02.scenario"].producers == "M10"


def test_every_finding_explains_itself(official):
    for x in official.scenarios.by_id.values():
        assert x.conditions and x.alternatives and x.refutes and x.limitations and x.verdict_reason and x.assumptions
        assert all(f["state"] != "unknown" or not f["counted"] for f in x.facts)


def test_absence_is_explained_for_every_scenario(official):
    scan = m10.scan(official.dataset, official.run_id, official.operations, official.accounts, official.flow)
    for i in list(official.dataset.by_id)[::25]: why = scan.absence(i); assert set(why) == set(CATALOG) and all(why.values())


def test_command_line_opens_story_finding_and_operation(tmp_path):
    file = tmp_path / "t.csv"; file.write_bytes(make(*table(MIXED))); cli = lambda *a: subprocess.run([sys.executable, "-B", "-m", "trace_aml", str(file), *a], capture_output=True, text=True, encoding="utf-8")
    text = cli("--scenarios").stdout; story = next(w for w in text.split() if w.startswith("sty_")); one_ = next(w for w in text.split() if w.startswith("scn_"))
    assert "Подкрепляющие факты" in cli("--scenario", story).stdout and "Ограничения" in cli("--scenario", one_).stdout and "Почему не сработали" in cli("--scenario", table(MIXED)[0]["transaction_id"]).stdout
    assert cli("--scenario", "нет").returncode == 2


def test_example_file_shows_each_scenario_and_its_ordinary_twin():
    """Вымышленный файл для показа. В именах счетов номер сценария: S — подозрительный вариант, N — обычный двойник."""
    from pathlib import Path
    import trace_aml
    r = analyze_bytes((Path(trace_aml.__file__).parent / "examples" / "scenarios.csv").read_bytes())
    for k in range(1, 10):
        for side, want in (("S", "strong"), ("N", "ordinary")):
            f = [x for x in found(r, f"СЦ-{k}") if all(a.startswith(f"DEMO-{k}{side}-") for a in x.account_ids)]
            assert max(f, key=lambda x: x.time_to).verdict == ("flag" if (k, side) == (1, "S") else want), (k, side)          # СЦ-1 1.3.0: см. CHANGED


# --- официальный файл: описание, а не качество
def test_official_file_counts(official):
    c = official.scenarios.stories.totals["by_code"]
    assert c == {"СЦ-1": {"strong": 1, "flag": 11, "ordinary": 1}, "СЦ-2": {"strong": 1, "flag": 1}, "СЦ-3": {"flag": 2}, "СЦ-4": {}, "СЦ-5": {"flag": 3}, "СЦ-6": {"flag": 1, "refused": 5}, "СЦ-7": {}, "СЦ-8": {"refused": 1}, "СЦ-9": {}}
