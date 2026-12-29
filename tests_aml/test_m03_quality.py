"""M03: каждый внесённый дефект найден, чистые данные без замечаний, качество не создаёт риска."""
import statistics

import pytest

from official_file import official_bytes, official_rows
from test_m01_validation import make
from test_m02_normalization import at
from trace_aml.contracts import check_all
from trace_aml.m01_validation import validate
from trace_aml.m02_normalization import normalize
from trace_aml.m03_quality import assess, opening_need

RUN = "run_" + "0" * 16
quality = lambda *rows: assess(normalize(validate(make(*rows))), RUN)
codes = lambda q: {i.code for i in q.issues}
dim = lambda q, n: next(d for d in q.dimensions if d.name == n)
move = lambda t, s, r, a, **k: at(t, sender_account=s, receiver_account=r, amount=str(a), **k)


@pytest.fixture(scope="module")
def official():
    return assess(normalize(validate(official_bytes())), RUN)


def test_official_file(official):
    """Числа F-DQ-01 записаны в спецификации 27.12.2026, до появления модуля."""
    need = [r.value for r in official.results if r.metric == "opening_balance_min"]
    assert len(need) == 205 and sum(v > 0 for v in need) == 129 and statistics.median(need) == 1_292_000 and max(need) == 461_300_000
    assert need == [r.value for r in official.results if r.metric == "opening_balance_strict"]
    assert codes(official) == set() and [d.status for d in official.dimensions] == ["ok"] * 5 + ["attention"]
    assert max(r.value for r in official.results if r.metric == "age_disagreement" and r.value is not None) < 1.0
    assert official.can("balance") == official.can("owner") == "impossible" and official.can("transit") == "allowed" and official.can("amount") == "limited"


def test_every_metric_follows_the_contract_and_carries_no_risk(official):
    check_all("C-02", official.results)
    assert {r.signal_family for r in official.results} == {"QUALITY"} and len({r.result_id for r in official.results}) == len(official.results)
    assert not any("risk" in r.metric or "score" in r.metric for r in official.results)
    known = {r.result_id for r in official.results}
    assert all(set(x.result_ids) <= known for x in (*official.dimensions, *official.fitness))


def test_opening_balance():
    """Пример спецификации: +50 000, −80 000, +20 000 → 30 000 ₸. Одновременные 100 и 100: 0 осторожно, 100 строго."""
    d = normalize(validate(make(move("10:00:00", "A", "M", 50_000), move("11:00:00", "M", "B", 80_000), move("12:00:00", "A", "M", 20_000))))
    assert opening_need(d, "M", False) == opening_need(d, "M", True) == 3_000_000
    d = normalize(validate(make(move("10:00:00", "A", "M", 100), move("10:00:00", "M", "B", 100))))
    assert (opening_need(d, "M", False), opening_need(d, "M", True)) == (0, 10_000)


DEFECTS = [
    ("copy", [at("10:00:00"), at("10:00:00")], "IN-D01", "duplicates"), ("copy_other_form", [at("10:00:00", amount="100"), at("10:00:00", amount="100.0")], "IN-D02", "duplicates"),
    ("near", [at("10:00:00"), at("10:01:00")], "IN-D03", "duplicates"), ("copy_other_channel", [at("10:00:00"), at("10:00:00", channel="web")], "IN-D03", "duplicates"),
    ("two_time_forms", [at("10:00:00"), dict(timestamp="2026-11-02T10:00:00")], "IN-T02", "time"), ("midnight", [at("00:00:00", receiver_account=f"R{k}") for k in range(10)], "IN-T06", "time"),
    ("wrong_year", [at("10:00:00"), dict(timestamp="2028-11-01 10:00:00")], "IN-T12", "time"), ("same_second", [at("10:00:00", receiver_account="B"), at("10:00:00", receiver_account="C")], "IN-T14", "time"),
    ("extra_digits", [at(f"1{k}:00:00", receiver_account=f"R{k}") for k in range(10)] + [at("20:00:00", amount="1000501")], "IN-A15", "validity"),
    ("age_jumps", [at("10:00:00"), dict(timestamp="2026-11-02 10:00:00", sender_account_age_days="50")], "IN-Y05", "time"),
]


@pytest.mark.parametrize("name,rows,code,side", DEFECTS, ids=[d[0] for d in DEFECTS])
def test_inserted_defect_is_found(name, rows, code, side):
    """Кроме самого дефекта, в части примеров есть его прямое следствие: одно время или возраст, который не вырос за два года."""
    also = {"copy": {"IN-T14"}, "copy_other_form": {"IN-T14"}, "copy_other_channel": {"IN-T14"}, "midnight": {"IN-T14"}, "wrong_year": {"IN-Y05"}}
    q = quality(*rows)
    assert codes(q) == {code} | also.get(name, set()) and dim(q, side).status != "ok"


def test_just_outside_the_limits():
    assert codes(quality(at("10:00:00"), at("10:01:01"))) == set()
    assert codes(quality(at("10:00:00"), dict(timestamp="2026-11-02 21:00:00", sender_account_age_days="100"))) == set()       # 1,46 дня
    assert codes(quality(*[at("00:00:00", receiver_account=f"R{k}", sender_account=f"S{k}") for k in range(9)])) == set()


def test_missing_values_limit_only_what_needs_them():
    q = quality(*[at(f"{h}:00:00", sender_account_age_days="", city="") for h in range(10, 15)])
    assert q.can("account_age") == "impossible" and q.can("transit") == "allowed" and dim(q, "completeness").status == "problem"
    assert q.metric("completeness.city").value == 0 and len(q.metric("completeness.city").source_transaction_ids) == 5


def test_history_decides_what_can_be_compared():
    q = quality(*[dict(timestamp=f"2026-11-0{d} 10:00:00") for d in range(1, 5)])
    assert (q.can("amount"), q.can("series"), q.can("behavior_change")) == ("allowed", "allowed", "impossible")
    q = quality(*[dict(timestamp=f"2026-11-0{d} 10:00:00") for d in range(1, 4)])
    assert (q.can("amount"), q.can("series")) == ("impossible", "impossible")


def test_simultaneous_receipts_limit_collect_only():
    q = quality(at("10:00:00", sender_account="B0", receiver_account="S"), at("10:00:00", sender_account="B1", receiver_account="S"))
    assert q.can("collect") == "limited" and q.can("transit") == "allowed"
    assert next(f for f in q.fitness if f.analysis == "collect").open_questions == ("MD-02", "MQ-03")
    assert next(f for f in q.fitness if f.analysis == "threshold").open_questions == ("MD-01",)


def test_quality_does_not_depend_on_row_order_or_id():
    """MD-02 на уровне M03: перестановка строк и обмен ID у одновременных операций не меняют показатели."""
    rows = official_rows()[:200]
    same = [at("10:00:00", sender_account=s, receiver_account="S", amount=a) for s, a in (("B0", "100"), ("B1", "250"))] + [at("10:00:01", sender_account="S", receiver_account="P", amount="300")]
    def view(ids, step=1):
        q = quality(*[{**r, "transaction_id": i} for r, i in zip(same, ids)][::step])
        return [(r.metric, r.subject_id if r.subject_type == "account" else "", r.value) for r in q.results], [(d.name, d.status, d.explanation) for d in q.dimensions], [(f.analysis, f.status, f.reasons) for f in q.fitness]
    assert view("abz") == view("baz") == view("zab") == view("abz", -1)
    a, b = quality(*rows), quality(*reversed(rows))
    assert [(r.metric, r.value, r.source_transaction_ids) for r in a.results] == [(r.metric, r.value, r.source_transaction_ids) for r in b.results] and a.fitness != ()


def test_stranger_does_not_blur_a_known_order():
    """Чужая операция без секунд пересекается с обеими, но порядок 10:00:10 и 10:00:50 на счёте M известен."""
    rows = [move("10:00:10", "M", "B", 100), move("10:00:50", "A", "M", 100), move("10:00", "X", "Y", 5)]
    d = normalize(validate(make(*rows)))
    assert opening_need(d, "M", False) == opening_need(d, "M", True) == 10_000 and "IN-T14" not in codes(quality(*rows))


def test_age_tolerance_is_a_day_and_a_half():
    later = lambda t: codes(quality(at("10:00:00"), dict(timestamp=t, sender_account_age_days="100")))
    assert later("2026-11-02 21:59:00") == set() and later("2026-11-02 22:01:00") == {"IN-Y05"}
