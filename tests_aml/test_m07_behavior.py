"""M07: перемена поведения. Примеры раздела 6 спецификации, пустые срабатывания на стабильных рядах, срезы. Случаи вымышленные, кроме помеченных «официальный файл»."""
import random
from math import log10
from statistics import median

import pytest

from official_file import official_bytes
from test_m05_transaction import D, past, run
from test_m09_flow import op
from trace_aml import analyze_bytes
from trace_aml import m07_behavior as m07
from trace_aml.contracts import check_all
from trace_aml.m02_normalization import span
from trace_aml.profile_text import account, operation


@pytest.fixture(scope="module")
def official():
    return analyze_bytes(official_bytes())


def ladder(*amounts): return past(*amounts, step=D)


# --- примеры спецификации
def test_cold_start_example():
    """6.2: общая медиана 10 000, своя 100 000 ₸."""
    got = [m07.blend(n, 5.0, 4.0, 5) for n in (0, 1, 3, 10)]
    assert [round(10 ** m) for m, _ in got] == [10_000, 14_678, 23_714, 46_416] and [round(u, 2) for _, u in got] == [0, .17, .38, .67]


def test_ema_example():
    """6.3: последнее значение уже втянуло всплеск, поэтому сравнивают с предыдущим."""
    assert [round(v, 1) for v in m07.ema([10, 10, 12, 40], .3)] == [10, 10, 10.6, 19.4]


def test_cusum_example():
    """6.4: перемена с шестого дня."""
    up, down = m07.cusum([10, 12, 9, 11, 10, 30, 33, 29], 5, .5, 0)
    assert [round(v, 1) for v in up] == [0, 0, 0, 0, 0, 13, 28, 40.3] and max(down) == 0


def test_smoothed_share_example():
    """6.7: 4 из 5 и 1 из 1."""
    assert round(m07.smoothed(4, 5, 1), 2) == .71 and round(m07.smoothed(1, 1, 1), 2) == .67


# --- момент перемены
QUIET = (10, 12, 9, 11, 10, 13, 10, 11)


def test_jump_is_found_where_it_starts_and_on_the_right_side():
    for more, side in ((QUIET + (90, 100, 80, 95, 110, 90, 100, 85), "up"), ((90, 100, 80, 95, 110, 90, 100, 85) + QUIET, "down")):
        r = run(*ladder(*more)); c = r.behavior.changes["A"]
        assert (c.status, c.side, c.transaction_id) == ("found", side, "T9") and r.accounts.profiles["A"].change_point_ts == r.dataset.by_id["T9"].ts_local


def test_steady_account_has_no_change():
    r = run(*ladder(*QUIET, *QUIET)); assert r.behavior.changes["A"].status == "none" and r.accounts.profiles["A"].change_point_ts is None and "не найдена" in r.accounts.profiles["A"].missing["change_point_ts"]


def test_one_big_purchase_is_not_a_change():
    """Крупная разовая покупка: 6, строка 9 спецификации. Дальше всё как прежде."""
    r = run(*ladder(*QUIET, 11, 10, 400, 12, 9, 10, 11, 12)); assert r.behavior.changes["A"].status == "none"


def test_nine_operations_are_not_enough():
    r = run(*ladder(*QUIET, 900)); assert r.behavior.changes["A"].status == "short" and "нужно не меньше 10" in r.accounts.profiles["A"].missing["change_point_ts"]


def test_one_series_is_not_a_change_of_habits():
    """Официальный файл, ACC0056: 16 операций за 20 минут, суммы внутри серии выросли. Обычного поведения до неё не видно."""
    rows = [op(100 + k / 60, "A", f"P{k}", a) for k, a in enumerate((*QUIET, 90, 100, 80, 95, 110, 90, 100, 85))]; c = run(*rows).behavior.changes["A"]
    assert c.status == "few_days" and "нужно не меньше 3" in c.reason


def test_change_seen_on_one_day_is_called_possibly_a_single_series():
    rows = ladder(*QUIET) + [op(300 + k / 60, "A", f"R{k}", a) for k, a in enumerate((90, 100, 80, 95, 110, 90, 100, 85))]; r = run(*rows); c = r.behavior.changes["A"]
    assert (c.status, c.transaction_id, c.days_after) == ("found", "T9", 1) and "разовая серия" in account(r.accounts.profiles["A"], r.behavior)
    r = run(*ladder(*QUIET, 90, 100, 80, 95, 110, 90, 100, 85)); assert r.behavior.changes["A"].days_after == 8 and "разовая серия" not in account(r.accounts.profiles["A"], r.behavior)


def test_random_order_of_steady_sums_rarely_gives_a_change():
    """Формула без проверки перестановками срабатывала на 39 % таких рядов. Допуск 5 %, на 400 рядах с запасом 9 %."""
    g = random.Random(11); rows = [[g.gauss(4.5, .5) for _ in range(g.randint(10, 18))] for _ in range(400)]
    raw = sum(max(map(max, m07.cusum(x, len(x) // 2, .5, .1))) > 5 for x in rows); kept = sum(m07.shift(x, m07.PARAMS) is not None for x in rows)
    assert raw > 80 and kept <= 36


def test_large_shift_is_usually_seen():
    """Суммы вырастают в 20 раз с середины ряда из 16 операций."""
    g = random.Random(12); assert sum(m07.shift([g.gauss(4, .4) + (1.3 if i >= 8 else 0) for i in range(16)], m07.PARAMS) is not None for _ in range(100)) >= 80


def test_simultaneous_operations_do_not_choose_the_answer():
    """Перемена, которая зависит от порядка одновременных операций, не объявляется."""
    rows = [op(k * D, "A", f"P{k}", a) for k, a in enumerate(QUIET)] + [op(300, "A", f"R{k}", a) for k, a in enumerate((90, 100, 80, 95, 110, 90, 100, 85))]
    r = run(*rows); c = r.behavior.changes["A"]; assert (c.status, c.transaction_id) == ("found", None) and c.start_ts == r.dataset.by_id["T9"].ts_local         # когда — известно, какая из восьми первая — нет
    mixed = ladder(10, 10, 10) + [op(200, "A", f"R{k}", a) for k, a in enumerate([10] * 12 + [900] * 5)]; assert run(*mixed).behavior.changes["A"].status == "order_unknown"


def test_rows_order_and_ids_change_nothing():
    rows = ladder(*QUIET, 90, 100, 80, 95, 110, 90, 100, 85); a = run(*rows).behavior.changes["A"]; g = random.Random(3)
    for _ in range(3):
        g.shuffle(rows); b = run(*rows).behavior.changes["A"]; assert (a.status, a.side, a.start_ts, a.found_ts, a.strength, a.chance) == (b.status, b.side, b.start_ts, b.found_ts, b.strength, b.chance)


# --- срез as_of
def test_past_does_not_see_the_future():
    """В прошлом перемены ещё нет. Облик перед операцией одинаков с будущими строками и без них."""
    rows = ladder(*QUIET, 90, 100, 80, 95, 110, 90, 100, 85); full = run(*rows)
    assert full.accounts.before("T9").change_point_ts is None and full.accounts.before("T16").change_point_ts == full.dataset.by_id["T9"].ts_local
    for k in (9, 12, 15):
        part = run(*rows[:k]); assert part.accounts.before(f"T{k}").change_point_ts == full.accounts.before(f"T{k}").change_point_ts and part.behavior.typical[f"T{k}"] == full.behavior.typical[f"T{k}"]


def test_typical_sum_uses_only_the_finished_past():
    r = run(op(0, "X", "Y", 10), op(1, "X", "Y", 10), op(2, "A", "B", 100), op(3, "A", "B", 100), op(3, "Z", "B", 900)); t = r.behavior.typical
    assert t["T1"].minor is None and (t["T3"].own, t["T3"].weight, round(t["T3"].minor)) == (0, 0, 10_000_00)
    own, common = log10(100_000_00), median([log10(10_000_00)] * 2 + [log10(100_000_00)]); assert t["T4"].own == 1 and t["T4"].minor == pytest.approx(10 ** ((own + 5 * common) / 6)) and "мало истории" in t["T4"].note        # T5 идёт одновременно с T4 и не видна


# --- доля пересланных и похожие счета
def test_forwarded_share_counts_receipts():
    r = run(*[x for k in range(4) for x in (op(k * 100, f"S{k}", "A", 100), op(k * 100 + 1, "A", f"R{k}", 97))], op(500, "S9", "A", 100)); f = r.behavior.forwarded["A"]
    assert (f.passed, f.receipts, round(f.share, 2)) == (4, 5, .71) and "B" not in r.behavior.forwarded and r.behavior.forwarded.get("S0") is None


def test_group_is_refused_when_accounts_are_not_alike(official):
    few = run(*ladder(*QUIET)).behavior.peers("A"); assert few.status == "insufficient_data" and few.members == ()
    seen = [official.behavior.peers(a) for a in official.dataset.accounts]; assert {p.status for p in seen} <= {"ok", "insufficient_data", "refused"} and any(p.status == "refused" for p in seen)
    for p in seen:
        if p.status == "ok": assert len(p.members) >= 20 and p.account_id not in p.members and p.chance <= .05
        assert all(c not in m07.PEER_FEATURES for c in p.compared)                          # проверяемое не входит в признаки подбора


# --- данные, вывод, официальный файл
def test_records_are_valid_and_neutral(official):
    v = [x for a in official.dataset.accounts for x in official.behavior.of(a)] + [x for i in list(official.dataset.by_id)[:60] for x in official.behavior.of_operation(i)]
    check_all("C-02", v); assert v and {x.signal_family for x in v} == {"CONTEXT"} and all(m07.NOT_RISK in x.limitations for x in v) and len({x.result_id for x in v}) == len(v)


def test_official_file(official):
    """Официальный файл: момент перемены можно искать у 27 счетов, новым операциям хватает общей базы."""
    s = official.behavior.summary(); c = official.behavior.changes
    assert len(c) == 181 and sum(x.status != "short" for x in c.values()) == 27 and sum(x.status == "few_days" for x in c.values()) == 5 and s["change"]["possible"] == 22 and [a for a, x in c.items() if x.status == "found"] == ["ACC0188"] and c["ACC0188"].days_after == 4
    assert sum(t.own < 3 for t in official.behavior.typical.values()) == 467 and sum(t.minor is None for t in official.behavior.typical.values()) <= 3
    assert all(official.accounts.profiles[a].change_point_ts == x.start_ts for a, x in c.items())


def test_scenarios_do_not_depend_on_behavior(official):
    """M07 — справка: другие его настройки не меняют ни одной находки M10."""
    other = analyze_bytes(official_bytes(), params={"M07": {"limit": 1, "chance": .9, "pull": 1}}); key = lambda r: [(f.code, f.verdict, f.time_slice, tuple(s["txn_id"] for s in f.steps)) for f in (*r.scenarios.moment, *r.scenarios.findings)]
    assert key(other) == key(official) and other.behavior.summary() != official.behavior.summary()


def test_cards_say_it_in_plain_words():
    r = run(*ladder(*QUIET, 90, 100, 80, 95, 110, 90, 100, 85)); text = account(r.accounts.profiles["A"], r.behavior); assert "Суммы расходов выросли" in text and "не оценка риска" in text
    short = run(op(0, "X", "Y", 10), op(1, "A", "B", 100)); assert "своих прошлых операций 0" in operation(short.operations, "T2", short.behavior)
