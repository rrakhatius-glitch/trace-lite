"""Примеры, добавленные после систематической проверки ядра подменами: каждая пара «условие — пример» закрывает место,
которое первые тесты не замечали. Ожидания посчитаны вручную по METHODOLOGY_V9."""
import math

import pytest

from rulekit import Case, D, H, MIDNIGHT, check, core, history, lg, params, rows, score, Scored

join = lambda x, y: x + y - x * y
ONE, TWO = 100 * (.25 + .5 / 3), 100 * (.25 + .5 * 2 / 3)
B20 = .5 * lg(20 / 3)
F5 = 100 * (.25 + .25 * 1.25)
K = 200_000
inn = lambda m, who, a, i: (m, who, "M", a, i)
out = lambda m, a, i, to="C": (m, "M", to, a, i)
slow = lambda step, a=K, b=K, c=K: [(0, "A", "B", a, "a"), (step, "B", "C", b, "b"), (2 * step, "C", "A", c, "c")]
HIST = history("N", 25_000, 5)
night = lambda n=5, at=0, each=25_000, gap=1: [(at + k * gap, "N", f"R{k}", each, f"s{k}") for k in range(n)]
busy = lambda day, n, each=25_000, gap=1: [(-day * D + 12 * H + k * gap, "N", f"Y{day}_{k}", each, f"y{day}_{k}") for k in range(n)]
again = lambda *minutes, amount=K: [(m, "A", "M", amount, f"p{k}") for k, m in enumerate(minutes)]
pair = [(0, "A", "M", K, "a"), (20, "M", "C", 190_000, "c")]
C = lambda *a, **k: Case(*a, start=MIDNIGHT, **k)

CASES = [
    # К1: общий пул, возвраты, отрезки
    Case("k1_partial_refund", "часть входа возвращена плательщику", [inn(0, "A", K, "a"), out(10, 50_000, "r", "A"), out(20, 140_000, "c")], {"a": 0}, "невозвращённая часть 75 %, переслано 70 % входа"),
    Case("k1_pool_after_refund", "возврат третьему не мешает увидеть пересылку", [inn(0, "A", 100_000, "a"), inn(5, "E", 100_000, "e"), inn(10, "B", 100_000, "b"), out(15, 100_000, "r", "E"), out(30, 180_000, "c")], {"a": ONE, "b": ONE, "e": 0}, "без возврата: 180 из 200 тыс., 90 %"),
    Case("k1_refund_is_not_output", "возврат третьему не увеличивает долю пересылки", [inn(0, "A", 100_000, "a"), inn(5, "E", 100_000, "e"), inn(10, "B", 100_000, "b"), out(15, 100_000, "r", "E"), out(30, 160_000, "c")], {"a": 0, "b": ONE}, "без возврата: 160 из 200 тыс., 80 %"),
    Case("k1_pool_output_6h", "пул: выход ровно через 6 часов", [inn(0, "A", 100_000, "a"), inn(10, "B", 100_000, "b"), out(6 * H, 180_000, "c")], {"a": 25}, "граница 6 часов включена"),
    Case("k1_pool_input_6h", "пул: чужое поступление ровно через 6 часов", [inn(0, "A", 100_000, "a"), inn(10, "B", 100_000, "b"), out(30, 180_000, "c"), inn(6 * H, "E", 100_000, "e")], {"a": 0}, "в пуле 300 тыс., ушло 60 %"),
    Case("k1_pool_same_second", "выход в секунду поступления в пул не входит", [inn(0, "A", 100_000, "a"), out(0, 100_000, "o"), out(10, 50_000, "c", "E")], {"a": 0}, "после входа ушло 50 %"),
    Case("k1_two_inputs_two_outputs", "одновременные входы, два выхода подряд", [inn(0, "A", 100_000, "a"), inn(0, "B", 100_000, "b"), out(10, 100_000, "c1"), out(20, 90_000, "c2", "E")], {"a": ONE, "b": ONE, "c1": ONE, "c2": ONE}, "каждый вход ушёл на 95 %"),
    Case("k1_own_input_only", "медленная и быстрая пересылки не смешиваются", [inn(0, "A", 100_000, "a"), out(9 * H, 95_000, "c1"), inn(9 * H + 10, "B", 100_000, "b"), out(9 * H + 15, 95_000, "c2", "E")], {"c1": 12.5, "c2": ONE}, "выход c1 относится к входу 9-часовой давности"),
    Case("k1_weakest_link", "сила цепочки по слабейшему звену", [(0, "A", "M1", K, "a"), (20, "M1", "M2", 190_000, "b"), (40, "M2", "C", 161_500, "c")], {"a": ONE, "b": ONE, "c": TWO / 2}, "второе звено переслало 85 %"),
    Case("k1_middle_own_money", "посредник добавил столько же своих денег", [(0, "A", "M1", 100_000, "a"), (20, "M1", "M2", K, "b"), (40, "M2", "C", 190_000, "c")], {"a": ONE, "b": ONE, "c": ONE}, "покрытие 50 % рвёт длинную цепочку, короткие отрезки остаются"),
    Case("k1_upper_bound_half", "верхняя граница при условии 0,5", [inn(0, "A", K, "a"), out(20, 170_000, "c")], {"a": ONE / 2, "a^": TWO / 2}, "неизвестный факт тоже умножается на условие", ages=dict(M="")),
    Case("k1_counter_same_day", "второй прежний платёж ровно сутки назад", again(-20 * D, -D) + pair, {"a": ONE}, "учитываются платежи старше суток"),
    Case("k1_counter_minus_20", "прежние суммы меньше на 20 %", again(-20 * D, -15 * D, amount=160_000) + pair, {"a": ONE / 2}, "допуск включён"),
    Case("k1_counter_minus_21", "прежние суммы меньше на 21 %", again(-20 * D, -15 * D, amount=158_000) + pair, {"a": ONE}, "вне допуска"),
    Case("k1_counter_forwarded_80", "прежние деньги пересланы ровно на 80 %", again(-20 * D, -15 * D) + [out(-20 * D + 20, 160_000, "q0"), out(-15 * D + 20, 160_000, "q1")] + pair, {"a": ONE}, "для нормы нужно меньше 80 %"),
    Case("k1_counter_forwarded_slowly", "прежние деньги пересланы через 11 часов", again(-20 * D, -15 * D) + [out(-20 * D + 11 * H, 190_000, "q0"), out(-15 * D + 11 * H, 190_000, "q1")] + pair, {"a": ONE}, "важна доля, а не скорость"),
    # К2
    Case("k2_step_50k", "первый перевод 55 000, дальше 50 000", slow(13 * H, 55_000, 50_000, 50_000), {"a": 0}, "шаг не больше 50 000 ₸ не продолжает маршрут"),
    # К3
    Case("k3_72h", "первый платёж за 72 часа до вывода", [(k * 12 * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(72 * H, "S", "P", 190_000, "o")], {"b0": 50, "b4": 50, "o": 50}, "окна 48 и 24 часа складываются"),
    Case("k3_counter_forwarded_80", "прежний оборот выведен на 80 %", [(-20 * D, f"V{k}", "S", 40_000, f"v{k}") for k in range(5)] + [(-20 * D + H, "S", "W", 160_000, "w")] + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {"b0": 50}, "для нормы нужно меньше 80 %"),
    # К4
    C("k4_episode_after_12h_1m", "третий день истории — через 12 ч 1 мин после серии", history("N", 25_000, 2) + night(gap=0) + [(12 * H + 1, "N", "Y", 25_000, "y")], {"s0": F5}, "уже отдельная история"),
    C("k4_usual_60m", "прежние серии длились ровно 60 минут", HIST + busy(9, 3, gap=30) + busy(8, 3, gap=30) + night(5, 12 * H), {"s0": 0}, "граница часа включена"),
    C("k4_usual_exact_half", "прежние серии ровно вдвое короче", HIST + busy(9, 3) + busy(8, 3) + night(6, 12 * H), {"s0": 0}, "3 из 6 достаточно"),
    C("k4_usual_exact_10_percent", "прежние серии ровно 10 % суммы", history("N", 100_000) + busy(9, 4, 12_500) + busy(8, 4, 12_500) + night(5, 12 * H, 100_000), {"s0:series": 0}, "50 000 из 500 000 ₸ достаточно"),
    C("k4_usual_three_days", "похожие серии были в три дня", HIST + busy(9, 3) + busy(8, 3) + busy(7, 3) + night(5, 12 * H), {"s0": 0}, "непривычность не бывает отрицательной"),
    C("k4_nightmost_operation", "в дне истории берётся самая ночная операция", [((-20 + k) * D + 10 * H, "N", f"H{k}", 25_000, f"h{k}") for k in range(4)] + [((-20 + k) * D + 2 * H, "N", f"G{k}", 25_000, f"g{k}") for k in range(2)] + night(), {"s0": 25}, "ночь была в 2 днях из 4: T = 0"),
    C("k4_mostly_night", "ночь в 3 днях из 4", [((-20 + k) * D + (2 * H if k < 3 else 10 * H), "N", f"H{k}", 25_000, f"h{k}") for k in range(4)] + night(), {"s0": 25}, "T не бывает отрицательным"),
    C("k4_2230", "серия в 22:30", HIST + night(5, -90, gap=0), {"s0": 25}, "ночь ещё не началась"),
    C("k4_0430", "серия в 04:30", HIST + night(5, 270, gap=0), {"s0": F5}, "ночь не больше 1"),
    # К5
    Case("k5_other_payment_between", "между платежами обычный перевод 30 000", [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)] + [(100, "S", "Q", 30_000, "z")], {"s0": 75, "s4": 75, "z": 0}, "далёкая от порога сумма в серию не входит"),
    Case("k5_counter_24h", "второй прежний платёж ровно за 24 часа", [(-20 * D, "S", "Q", 49_000, "p0"), (-D, "S", "Q", 49_000, "p1")] + [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)], {"s4": 62.5}, "учитываются платежи старше суток, такой один"),
    # К6
    Case("k6_median_4", "медиана четырёх разных сумм", [(-20 * D + k * D, "S", f"h{k}", a, f"h{k}") for k, a in enumerate((10_000, 20_000, 40_000, 80_000))] + [(0, "S", "Z", K, "x")], {"x": 50 * lg(K / 30_000 / 3)}, "среднее двух средних: 30 000"),
    Case("k6_median_5", "медиана пяти разных сумм", [(-20 * D + k * D, "S", f"h{k}", a, f"h{k}") for k, a in enumerate((90_000, 10_000, 40_000, 20_000, 80_000))] + [(0, "S", "Z", K, "x")], {"x": 50 * lg(5 / 3)}, "средняя: 40 000"),
    # взаимодействие
    Case("mix_ring_middle_size", "крупная сумма посредника кольца не добавляется", history("B", 10_000) + slow(13 * H), {"b": 100 * (.5 + .35 * (1 + 22 / 24) / 2)}, "в кольце cover = 1 даже после 12 часов"),
    Case("mix_ring_support", "кольцо с одним подтверждённым фактом из двух остаётся потоком", history("A", 10_000) + slow(24 * H), {"a": 100 * join(.675, B20)}, "support для К2 всегда 1: 0,675 ⊕ К6"),
    Case("mix_collect_support", "крупный платёж одного из плательщиков", history("B0", 10_000) + [(0, "B0", "S", K, "b0")] + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(1, 5)] + [(14 * H, "S", "P", 342_000, "o")], {"b0": 100 * (.5 * .5 + .5 * join(.5, B20)), "b1": 50}, "один факт из двух: support = 0,5"),
    Case("mix_collect_output_size", "крупная сумма вывода не добавляется к сбору", history("S", 10_000) + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {"o": 50}, "вывод оплачен собранными деньгами"),
    Case("mix_first_operation_foreign_money", "первая операция маршрута сама оплачена чужими деньгами", history("A", 10_000) + [(-H, "X", "A", 400_000, "in"), (0, "A", "M1", K, "a"), (20, "M1", "M2", 190_000, "b"), (40, "M2", "C", 181_000, "c")], {"a": 75}, "cover = 1: сумма не добавляется, иначе было бы 85,3", ages=dict(M1=10, M2=10)),
    # второй проход
    Case("k1_streams_do_not_mix", "две пересылки через одного посредника", [inn(0, "A", K, "a"), out(10, 190_000, "c"), inn(60, "B", K, "b"), out(70, 190_000, "g", "N"), (90, "N", "Z", 181_000, "h")], {"a": ONE, "c": ONE, "b": TWO, "g": TWO, "h": TWO}, "деньги A ушли к C; продолжение через N относится только к деньгам B"),
    Case("k1_pool_output_1m", "пул: выход через минуту после поступления", [inn(0, "A", 100_000, "a"), inn(.5, "B", 100_000, "b"), out(1, 180_000, "c")], {"a": ONE}, "позже поступления, значит входит"),
    Case("k2_no_facts", "кольцо без единого факта: 48 часов, вернулось 90 %", history("A", 10_000) + slow(24 * H, K, K, 180_000), {"a": 100 * join(.5, B20)}, "для К2 подтверждение фактами не требуется: support = 1"),
    Case("k3_counter_within_48h", "прежние 5 плательщиков за ровно 48 часов", [(-20 * D + k * 12 * H, f"V{k}", "S", 40_000, f"v{k}") for k in range(5)] + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {"b0": 25}, "граница включена: оборот привычен"),
    Case("k3_counter_over_48h", "прежние 5 плательщиков за 48 ч 30 мин", [(-20 * D + k * 12 * H + (30 if k == 4 else 0), f"V{k}", "S", 40_000, f"v{k}") for k in range(5)] + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {"b0": 50}, "в одно окно попадают только четверо"),
    Case("k3_counter_13d12h", "прежний оборот 13,5 дня назад", [(-13 * D - 12 * H + k * H, f"V{k}", "S", 40_000, f"v{k}") for k in range(5)] + [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {"b0": 50}, "меньше 14 дней"),
    C("k4_episode_counts_from_last", "платёж через 11 ч 55 мин после последнего перевода серии", history("N", 25_000, 2) + night(5, gap=10) + [(12 * H + 35, "N", "Y", 25_000, "y")], {"s0": 0}, "тот же эпизод: истории только два дня, факты неизвестны"),
    Case("k5_counter_from_first", "прежний платёж за 13 дней 23 часа до первого перевода серии", [(-14 * D + H, "S", "Q", 49_000, "p0"), (-9 * D, "S", "Q", 49_000, "p1")] + [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)], {"s0": 62.5, "s4": 62.5}, "14 дней считаются до первого перевода"),
    Case("mix_cover_ignores_delay", "крупная сумма пересылки через 9 часов", history("M", 10_000) + pair[:1] + [out(9 * H, 190_000, "c")], {"c": 50 * lg(19 / 3)}, "вывод целиком оплачен чужими деньгами: берётся большее, а не сумма", ages=dict(M=10)),
    Case("mix_unknown_age_support", "возраст посредника неизвестен", history("A", 10_000) + pair, {"a": 100 * (.5 * ONE / 100 + .5 * join(ONE / 100, B20)), "a^": 100 * join(TWO / 100, B20)}, "неизвестный факт не считается подтверждённым: support = 0,5; верхняя граница считает его выполненным", ages=dict(M="")),
    Case("k2_step_50400", "промежуточный перевод чуть выше 50 000", slow(13 * H, 55_000, 50_400, 50_400), {"a": 100 * .1 * (.5 + .35 * ((50.4 / 55 - .9) / .05 + 22 / 24) / 2)}, "шаг больше 50 000 ₸ продолжает маршрут; существенность первого перевода 0,1"),
    C("k4_usual_frequency_unusual_time", "частые серии днём привычны, ночью их не было", HIST + busy(9, 3) + busy(8, 3) + busy(7, 3) + night(5, gap=0), {"s0": 50}, "H = 0 (не меньше), T = 1: 0,25+0,5/2"),
    C("k4_upper_bound_without_history", "дневная серия без истории", night(5, 12 * H), {"s0": 0, "s0^": 25}, "частота неизвестна: в балле 0, в верхней границе 1"),
]


@params(CASES)
def test_gap(case):
    check(case)


def with_ages(ops, ages):
    """ages: возраст в отдельных строках, а не по счёту."""
    t = rows(ops)
    for r in t: r["sender_account_age_days"] = str(ages.get(r["transaction_id"], ""))
    return t


def test_age_is_median_of_rows():
    """Логика: противоречивый возраст — медиана дат открытия. Строки M дают 10, 45,5 и 500 дней на одну дату; средняя даёт новизну 0,5."""
    s = Scored(with_ages(pair + [(20, "M", "Y", 1_000, "y"), (20, "M", "W", 1_000, "w")], dict(c=10, y=45.5, w=500)))
    assert s.get("a") == pytest.approx(100 * (.25 + .5 * 1.5 / 3), abs=.02)


def test_age_median_of_five_rows():
    """Логика: из пяти разных дат открытия берётся третья: 45,5 дня, новизна 0,5."""
    more = [(20, "M", f"Y{k}", 1_000, f"y{k}") for k in range(4)]
    s = Scored(with_ages(pair + more, dict(c=10, y0=20, y1=45.5, y2=400, y3=500)))
    assert s.get("a") == pytest.approx(100 * (.25 + .5 * 1.5 / 3), abs=.02)


def test_future_age_is_not_used_at_the_moment():
    """Логика: возраст из более поздней строки не известен на момент операции."""
    s = Scored(with_ages(pair + [(21, "M", "Z", 1_000, "z")], dict(z=5)))
    assert s.get("c@m") == pytest.approx(ONE) and s.get("c") == pytest.approx(TWO)


@pytest.mark.parametrize("amount,age", [("0.01", "0"), ("0.5", "0.5"), (".50", "12.5")])
def test_smallest_valid_values(amount, age):
    """Логика: один тиын и возраст 0 допустимы."""
    t = rows(pair); t[0].update(amount=amount, sender_account_age_days=age)
    assert core.problems(t) == []


@pytest.mark.parametrize("age", ["-0.5", "inf", "nan", "abc"])
def test_core_refuses_bad_age(age):
    """Логика: отрицательный, бесконечный и нечисловой возраст ядро называет проблемой. Обоснование: METHODOLOGY_V9, раздел 1."""
    t = rows(pair); t[0]["sender_account_age_days"] = age
    assert [k for k, _ in core.problems(t)] == [1]


def test_exact_split_and_range():
    """Логика: вклад делится пропорционально −ln(1−x), границы: max(F;B) и F ⊕ B. F = 0,75, B = 0,5·lg(20/3)."""
    s = score(history("A", 10_000) + [(0, "A", "M1", K, "a"), (20, "M1", "M2", 190_000, "b"), (40, "M2", "C", 181_000, "c")], ages=dict(M1=10, M2=10)); r = s.retro[s.ix["a"]]
    total, lf, lb = 100 * join(.75, B20), -math.log(.25), -math.log(1 - B20)
    assert r["parts"]["transit"] == pytest.approx(total * lf / (lf + lb)) and r["parts"]["size"] == pytest.approx(total * lb / (lf + lb))
    assert (r["lo"], r["hi"]) == (pytest.approx(75), pytest.approx(total))
    big = score(history("A", 10_000) + [(0, "A", "M", 300_000, "a"), (20, "M", "C", 285_000, "c")]); q = big.retro[big.ix["a"]]
    assert q["lo"] == pytest.approx(50) and q["F"] == pytest.approx(ONE / 100)


def test_self_transfer_is_empty():
    """Логика: перевод себе 900 000 ₸ не получает баллов, вкладов и критериев. Обоснование: деньги никуда не ушли."""
    s = score([(0, "A", "A", 900_000, "x")]); r = s.retro[0]
    assert all(r[k] == 0 for k in ("R", "F", "B", "B_known", "lo", "hi", "up")) and r["parts"] == {} and r["criteria"] == {} and r["rho"] == 1


def test_size_stability_range():
    """Логика: К6 без каждой одной операции истории. Медиана 20 000 становится 30 000 или 10 000; при трёх операциях разброс не считается."""
    ops = [(-20 * D + k * D, "S", f"h{k}", a, f"h{k}") for k, a in enumerate((10_000, 10_000, 30_000, 30_000))] + [(0, "S", "Z", K, "x")]
    s = score(ops); v = core.View(s.d); x = s.ix["x"]
    assert v.size_range(x, set()) == (pytest.approx(.5 * lg(20 / 9)), pytest.approx(B20))
    assert v.size_range(x, {s.ix["h0"]}) == (pytest.approx(.5 * lg(20 / 9)),) * 2


def test_linked_inflow_borders_and_values():
    """Логика: отметка показывает долю 100 %, 2 дня и 5 % потраченного; поступление 99 999 ₸ её не создаёт. Обоснование: граница 100 000 ₸."""
    f = lambda ops: (lambda s: core.View(s.d).linked_inflow(s.ix["x"]))(score(ops))
    same = f([(0, "P", "S", 100_000, "in"), (H, "S", "Y", 5_000, "y"), (2 * D, "S", "Z", 100_000, "x"), (2 * D, "S", "W", 50_000, "w")])
    assert len(same) == 1 and same[0]["share"] == 1 and same[0]["days"] == 2 and same[0]["spent_between"] == pytest.approx(.05)
    assert f([(0, "P", "S", 99_999, "in"), (D, "S", "Z", 95_000, "x")]) == []


def test_account_counts_and_flags():
    """Логика: свои действия — наибольший балл; считаются операции от 40; участие в схеме — отметка."""
    a = score(history("A", 10_000) + [(0, "A", "Z", 190_000, "x")]).accounts["A"]                    # 40,08
    assert a["own"] == pytest.approx(50 * lg(19 / 3)) and (a["own_count"], a["sent"], a["in_scheme"]) == (1, 4, False)
    assert score(history("A", 10_000) + [(0, "A", "Z", 185_000, "x")]).accounts["A"]["own_count"] == 0   # 39,50
    s = score(pair + [(0, "E", "G", 1_000, "e")]).accounts
    assert [s[k]["in_scheme"] for k in "AMCEG"] == [True, True, True, False, False]


def test_context_of_slow_ring_and_three_receipts():
    """Логика: медленное кольцо даёт контекст 41,67; три платежа под порогом — (0,25+0,5/3)·0,625/0,75. Обоснование: масштаб s/0,75, не выше 1."""
    assert score(slow(13 * H)).accounts["A"]["context"] == pytest.approx(ONE)
    three = score([(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(3)]).accounts["Q"]["context"]
    assert three == pytest.approx(ONE * .625 / .75)


def test_partial_runs():
    """Логика: ядро считает и без среза «на момент» или без счетов; отключённая часть — None. Обоснование: пустое не равно нулю."""
    t = rows(pair)
    assert core.run(t, with_accounts=False)[3] is None and core.run(t, with_moment=False)[2:] == (None, None)


def test_equal_parts_keep_the_sum():
    """Логика: при равных силах и полной зависимости вклады в сумме равны 0,5, а не 0 и не 1. Обоснование: сумма вкладов равна баллу."""
    assert sum(core.split(.5, .5, 1)) == .5


def test_scale_uses_strongest_scheme():
    """Логика: у Q сильная серия К5 и слабая пересылка: два факта (ветви, доля) и масштаб по сильнейшей схеме, 0,25+0,5·2/3."""
    s = score([(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)] + [(-5 * D, "A", "M", K, "a"), (-5 * D + 20, "M", "Q", 190_000, "c")])
    assert s.accounts["Q"]["context"] == pytest.approx(TWO)


def test_scheme_flag_needs_one_operation():
    """Логика: отметка участия стоит, даже если другая операция счёта обычна. Обоснование: участие, а не доля."""
    assert score(pair + [(10 * D, "M", "Y", 1_000, "y")]).accounts["M"]["in_scheme"] is True


def test_error_text_names_ten_lines():
    """Логика: ядро называет первые 10 неверных строк из 12. Обоснование: сообщение остаётся читаемым, отказ полный."""
    with pytest.raises(ValueError) as e:
        core.run(rows([(k, "A", "B", "abc", f"x{k}") for k in range(12)]))
    assert str(e.value).count("строка") == 10
