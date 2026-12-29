"""Каждый признак: срабатывает на схеме и молчит на похожем обычном поведении."""
import pandas as pd
import pytest


def rules(r, tid):
    s = r.schemes
    return set(s.rule[[tid in ids for ids in s.transaction_ids]])


def score(r, tid):
    return r.transaction(tid).risk_score


def ring(k, step=2, keep=.98, amount=300_000):
    return [(i * step, f"N{i}", f"N{(i + 1) % k}", round(amount * keep ** i)) for i in range(k)]


@pytest.mark.parametrize("rows", [ring(3), ring(4), ring(5), ring(4, step=10), ring(4, amount=60_000), ring(3, keep=.86)])
def test_ring_detected(scenario, rows):
    r = scenario(rows)
    assert all("ret" in rules(r, f"X{i}") and score(r, f"X{i}") >= 70 for i in range(len(rows)))


@pytest.mark.parametrize("rows", [
    ring(2, keep=1), ring(4, keep=.8), ring(4, step=30), ring(6),
    [(0, "N0", "N1", 300_000), (2, "N1", "N2", 295_000), (4, "N2", "N3", 290_000)],     # не вернулись
    [(4, "N0", "N1", 300_000), (2, "N1", "N2", 295_000), (0, "N2", "N0", 290_000)],     # обратный порядок времени
    [(0, "N0", "N1", 300_000), (0, "N1", "N2", 300_000), (0, "N2", "N0", 300_000)]])    # одновременно
def test_ring_not_invented(scenario, rows):
    r = scenario(rows)
    assert "ret" not in set(r.schemes.rule)


def test_slow_ring_is_found_only_by_own_feature(scenario):
    r = scenario(ring(4, step=10))
    x = r.transaction("X3")
    assert rules(r, "X3") == {"ret"} or "chain" not in rules(r, "X3")
    assert x.risk_score >= 70 and x.risk_score - x.return_contribution < 70


def test_refund_between_two_accounts_is_not_high(scenario):
    r = scenario([(0, "N0", "N1", 300_000), (2, "N1", "N0", 300_000)])
    assert max(score(r, "X0"), score(r, "X1")) < 70


def test_chain_of_three_high_and_two_not(scenario):
    r = scenario([(0, "N0", "N1", 300_000), (1, "N1", "N2", 290_000), (2, "N2", "N3", 280_000)])
    assert all(score(r, f"X{i}") >= 70 for i in range(3))
    r = scenario([(0, "N0", "N1", 300_000), (3, "N1", "N2", 280_000)])
    assert all(40 <= score(r, f"X{i}") < 70 for i in range(2))


def test_chain_needs_time_order_and_amount(scenario):
    for rows in ([(0, "N0", "N1", 300_000), (7, "N1", "N2", 290_000), (14, "N2", "N3", 280_000)],
                 [(0, "N0", "N1", 300_000), (1, "N1", "N2", 200_000), (2, "N2", "N3", 100_000)],
                 [(0, "N0", "N1", 300_000), (1, "N1", "N2", 330_000), (2, "N2", "N3", 360_000)]):
        assert "chain" not in set(scenario(rows).schemes.rule)


def test_split_and_merge(scenario):
    r = scenario([(0, "N0", "N1", 900_000), (.5, "N1", "A1", 300_000), (.6, "N1", "A2", 290_000), (.7, "N1", "A3", 280_000),
                  (1, "A1", "N9", 295_000), (1.1, "A2", "N9", 285_000), (1.2, "A3", "N9", 275_000)])
    s = r.schemes[r.schemes.rule == "chain"].iloc[0]
    assert len(s.paths) == 3 and s.roles["N9"] == "merge" and len(s.transaction_ids) == 7


def test_sweep_vs_collection_without_payout(scenario):
    collect = [(i, f"P{i}", "COL", 20_000 + i * 1000) for i in range(6)]
    r = scenario(collect + [(10, "COL", "OUT", 130_000)])
    assert all(score(r, f"X{i}") >= 70 for i in range(7))
    r = scenario(collect)
    assert all(score(r, f"X{i}") == 0 for i in range(6))


def test_structuring(scenario):
    r = scenario([(i, "N0", "N1", 49_600 + i * 100) for i in range(3)])
    assert all(score(r, f"X{i}") >= 70 for i in range(3))
    for rows in ([(i, "N0", "N1", 50_000) for i in range(3)], [(i, "N0", "N1", 49_600) for i in range(2)],
                 [(i, "N0", f"R{i}", 49_600) for i in range(3)], [(i * 30, "N0", "N1", 49_600) for i in range(3)]):
        assert "struct" not in set(scenario(rows).schemes.rule)


def test_night_day_and_petty_bursts(scenario):
    big = [(i / 10, "N0", f"R{i}", 60_000 + i * 5000) for i in range(5)]
    assert score(scenario(big, "2026-11-10 03:00"), "X0") >= 70
    assert score(scenario(big, "2026-11-10 11:00"), "X0") < 40
    petty = [(i / 10, "N0", f"R{i}", 2000) for i in range(5)]
    assert score(scenario(petty, "2026-11-10 03:00"), "X0") == 0


def test_payroll_is_low(scenario):
    r = scenario([(i / 20, "FIRM", f"E{i}", 250_000 + i * 7000) for i in range(16)], "2026-11-10 10:00")
    assert max(score(r, f"X{i}") for i in range(16)) < 40


@pytest.mark.parametrize("amount", [300_000, 5_000_000, 500_000_000])
def test_single_large_amount_never_high(scenario, amount):
    r = scenario([(0, "U001", "M001", amount)])
    assert 40 <= score(r, "X0") < 70 and rules(r, "X0") == {"amount"}
    r = scenario([(0, "NEWBIE", "M001", amount, 1)])
    assert 40 <= score(r, "X0") < 70  # новый счёт сам по себе не поднимает уровень


def test_age_city_channel_alone_give_zero(scenario):
    assert score(scenario([(0, "N0", "M001", 5000, 0)]), "X0") == 0


def test_missing_age_does_not_break(scenario):
    rows = [(0, "N0", "N1", 300_000, ""), (1, "N1", "N2", 290_000, ""), (2, "N2", "N3", 280_000, "")]
    r = scenario(rows)
    assert "new" not in r.transaction("X1").score_parts and score(r, "X1") >= 70


def test_moderate_amount_without_history_is_not_flagged(scenario):
    assert score(scenario([(0, "N0", "M001", 25_000)]), "X0") == 0
