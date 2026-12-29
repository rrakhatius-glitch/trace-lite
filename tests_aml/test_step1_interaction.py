"""Взаимодействие К1–К6: R = 100·max{ρ·max(F;B) + (1−ρ)·(F ⊕ B); К6}, ρ = 1 − (1 − cover)·support."""
import random

import pytest

from rulekit import Case, D, H, MIDNIGHT, check, core, history, lg, params, rows, score, Scored

join = lambda x, y: x + y - x * y
B20, B19 = .5 * lg(20 / 3), .5 * lg(19 / 3)
NEW = dict(M1=10, M2=10)
chain = [(0, "A", "M1", 200_000, "a"), (20, "M1", "M2", 190_000, "b"), (40, "M2", "C", 181_000, "c")]
N_HIST = history("N", 25_000, 5)
K4_5, K6_4 = .25 + .25 * 1.25, .5 * lg(4 / 3)
payout = lambda hours: N_HIST + [(-hours * H, "X", "N", 1_000_000, "in")] + [(0, "N", f"R{k}", 100_000, f"s{k}") for k in range(5)]

CASES = [
    Case("flow_and_own_size", "первая операция маршрута: поток и своя крупная сумма независимы", history("A", 10_000) + chain, {"a": 100 * join(.75, B20), "a@m": 100 * B20}, "cover=0, support=1, ρ=0: F ⊕ B", ages=NEW),
    Case("weak_flow", "поток подтверждён наполовину", history("A", 10_000) + chain[:1] + [(20, "M1", "C", 190_000, "c")], {"a": 100 * (.5 * (.25 + .5 / 3) + .5 * join(.25 + .5 / 3, B20))}, "один факт: support=0,5, ρ=0,5"),
    Case("forwarded_size_not_added", "посредник: крупная сумма — следствие чужих денег", history("M", 10_000) + [(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")], {"c": 100 * (.25 + .5 / 3)}, "cover=1: берётся большее из 41,67 и 40,08"),
    Case("weak_flow_never_lowers", "слабый поток не снижает балл суммы", history("M", 10_000) + [(0, "A", "M", 200_000, "a"), (9 * H, "M", "C", 190_000, "c")], {"c": 100 * B19}, "поток даёт 12,5, сумма — 40,08"),
    Case("ring_over_transit", "К1 и К2 на одних деньгах", [(0, "A", "B", 200_000, "a"), (H, "B", "C", 196_000, "b"), (2 * H, "C", "A", 192_000, "c")], {"b": 85, "b:transit": 100 * (.25 + .5 * 2 / 3)}, "берётся сильнейшее, а не сумма"),
    Case("ring_and_own_size", "первая операция кольца и необычная сумма", history("A", 10_000) + [(0, "A", "B", 200_000, "a"), (H, "B", "C", 196_000, "b"), (2 * H, "C", "A", 192_000, "c")], {"a": 100 * join(.85, B20), "b": 85}, "у первой операции cover=0, у остальных 1"),
    Case("collect_over_transit", "К1 и К3 на одних деньгах", [(k * 10, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(90, "S", "P", 190_000, "o")], {"o": 75, "o:transit": 100 * (.25 + .5 * 2 / 3)}, "К3 даёт 75; К1 на тех же деньгах — 58,33 (быстро и посредник новый)", ages=dict(S=10)),
    Case("series_and_size_own_money", "серия и сумма за свои деньги", N_HIST + payout(0)[6:], {"s0": 100 * join(K4_5, K6_4)}, "свои деньги: К4 ⊕ К6", start=MIDNIGHT),
    Case("series_and_size_foreign", "та же серия за полученные час назад деньги", payout(1), {"s0": 100 * K4_5}, "cover=1: берётся большее", start=MIDNIGHT),
    Case("series_and_size_9h", "деньги получены 9 часов назад", payout(9), {"s0": 50 * (K4_5 + join(K4_5, K6_4))}, "связь ослабла вдвое: среднее двух случаев", start=MIDNIGHT),
    Case("series_and_size_12h", "деньги получены 12 часов назад", payout(12), {"s0": 100 * join(K4_5, K6_4)}, "через 12 часов деньги считаются своими", start=MIDNIGHT),
    Case("series_not_own_history", "крупная серия не входит в свою историю сумм", history("N", 10_000) + [(k, "N", f"R{k}", 200_000, f"s{k}") for k in range(8)], {"s0": 100 * join(.25, B20)}, "сравнение только с прежними 10 000: 0,25 ⊕ 0,41"),
    Case("threshold_not_added", "серия из платежей под порогом", history("S", 10_000) + [(k * 5, "S", "Q", 49_000, f"s{k}") for k in range(5)], {"s0": 75, "s0:series": 25}, "К5 и К4 описывают одни платежи: берётся большее"),
    Case("threshold_and_flow", "отправитель платит под порогом, получатель пересылает", [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(3)] + [(150, "Q", "C", 140_000, "c")],
         {"s0:threshold": 62.5, "s2": 100 * (.5 * .625 + .5 * join(.625, .25 + .5 / 3))}, "у последнего платежа поток с одним фактом: ρ=0,5"),
    Case("self_transfer", "перевод самому себе", history("A", 10_000) + [(0, "A", "A", 900_000, "x")], {"x": 0, "x@m": 0}, "не оценивается"),
    Case("self_transfer_not_history", "переводы самому себе не создают историю", [(-20 * D + k * D, "S", "S", 10_000, f"i{k}") for k in range(5)] + [(0, "S", "Z", 200_000, "x")], {"x": 0}, "исключены из потоков и истории"),
]


@params(CASES)
def test_interaction(case):
    check(case)


ALL_RULES = [(CASES[0], "a"), (CASES[1], "a"), (CASES[5], "a"), (CASES[7], "s0"), (CASES[9], "s0"), (CASES[11], "s0"), (CASES[13], "s2")]


@pytest.mark.parametrize("case,key", ALL_RULES, ids=[c.name for c, _ in ALL_RULES])
def test_contributions_sum_to_score(case, key):
    """Логика: вклады критериев складываются ровно в балл. Обоснование: METHODOLOGY_V9, раздел 4 «Вклад»."""
    s = score(case.ops, case.start, case.ages); r = s.retro[s.ix[key]]
    assert len(r["parts"]) >= 2 and all(v > 0 for v in r["parts"].values())
    assert sum(r["parts"].values()) == pytest.approx(r["R"], abs=1e-9)
    assert r["lo"] - 1e-9 <= r["R"] <= r["hi"] + 1e-9 <= r["up"] + 2e-9


@pytest.mark.parametrize("value,name", [(0, "Low"), (39.999999, "Low"), (40, "Medium"), (69.999999, "Medium"), (70, "High"), (100, "High")])
def test_level_borders(value, name):
    """Логика: уровни по неокруглённому баллу. Обоснование: шкала организаторов 0–39, 40–69, 70–100."""
    assert core.level(value) == name


# --- свойства на случайных наборах: ожидание — равенство двух расчётов, а не заранее известное число
def random_table(seed, n=30):
    g = random.Random(seed); ops = []
    ages = {a: g.choice([5, 40, 500, ""]) for a in "ABCDEF"}
    for k in range(n):
        s, r = g.sample("ABCDEF", 2)
        ops.append((g.choice([g.randrange(0, 6000, 10), g.randrange(1400, 1700, 5)]), s, r, g.choice([9_000, 25_000, 49_000, 60_000, 120_000, 200_000, 600_000]), f"T{k:02d}"))
    return rows(ops, ages=ages), g


by_id = lambda s, part: {i: getattr(s, part)[k]["R"] for i, k in s.ix.items()}
SEEDS = range(12)


@pytest.mark.parametrize("seed", SEEDS)
def test_order_and_names_do_not_matter(seed):
    """Логика: порядок строк и имена счетов и операций не влияют. Обоснование: METHODOLOGY_V9, раздел 3."""
    table, g = random_table(seed); base = Scored(table)
    acc = dict(zip("ABCDEF", g.sample("UVWXYZ", 6))); ids = dict(zip(base.ix, g.sample([f"Q{k:02d}" for k in range(len(table))], len(table))))
    other = [{**r, "transaction_id": ids[r["transaction_id"]], "sender_account": acc[r["sender_account"]], "receiver_account": acc[r["receiver_account"]]} for r in table]
    g.shuffle(other); s = Scored(other)
    for part in ("retro", "moment"):
        a, b = by_id(base, part), by_id(s, part)
        assert {i: round(v, 6) for i, v in a.items()} == {i: round(b[ids[i]], 6) for i in a}


@pytest.mark.parametrize("seed", SEEDS)
def test_moment_equals_file_cut_at_that_moment(seed):
    """Логика: балл на момент равен ретроспективе файла, обрезанного на этой операции. Обоснование: будущее не используется."""
    table, _ = random_table(seed); full = Scored(table); m = by_id(full, "moment")
    for r in table[::3]:
        cut = Scored([q for q in table if q["timestamp"] <= r["timestamp"]])
        assert cut.get(r["transaction_id"]) == pytest.approx(m[r["transaction_id"]], abs=1e-6)


@pytest.mark.parametrize("seed", SEEDS)
def test_range_money_and_neutral_fields(seed):
    """Логика: 0 ≤ R ≤ 98,2; деньги не тратятся дважды; город и канал не влияют. Обоснование: METHODOLOGY_V9, разделы 1, 3, 4."""
    table, _ = random_table(seed); s = Scored(table)
    assert all(0 <= x["R"] <= 98.2 and abs(sum(x["parts"].values()) - x["R"]) < 1e-6 for x in s.retro + s.moment)
    v = core.View(s.d)
    for acc in "ABCDEF":
        for hours in (12, 72):
            links, back = v.allocation(acc, hours); used_in, used_out = {}, {}
            for (i, j), x in [*links.items(), *back.items()]:
                assert x >= 0 and 0 < s.d.t[j] - s.d.t[i] <= hours * 3600 and s.d.r[i] == acc == s.d.s[j]
                used_in[i] = used_in.get(i, 0) + x; used_out[j] = used_out.get(j, 0) + x
            assert all(x <= s.d.a[k] + 1e-3 for x_ in (used_in, used_out) for k, x in x_.items())
    other = Scored([{**r, "channel": "web", "city": "Almaty"} for r in table])
    assert by_id(other, "retro") == by_id(s, "retro") and by_id(other, "moment") == by_id(s, "moment")
