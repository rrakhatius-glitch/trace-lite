"""Балл счёта из баллов К1–К6: свои действия «на момент» и контекст получателя, METHODOLOGY_V9, раздел 5."""
import pytest

from rulekit import D, H, core, history, rows, score

chain = history("A", 200_000) + [(0, "A", "M1", 200_000, "a"), (20, "M1", "M2", 190_000, "b"), (40, "M2", "C", 181_000, "c")]
NEW = dict(M1=10, M2=10)
five = [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)]
CONTEXT = [
    ("chain_end", "последний получатель полной цепочки", chain, NEW, "C", 25, "фактов нет: 0,25"),
    ("weak_chain_end", "последний получатель слабой цепочки", [(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")], {}, "C", 25 * (.25 + .5 / 3) / .75, "масштаб s/0,75"),
    ("new_receiver", "последний получатель новый", chain + [(5 * D, "C", "Z", 1_000, "z")], {**NEW, "C": 8}, "C", 100 * (.25 + .5 / 3), "факт «счёт новый»; возраст известен из более поздней строки"),
    ("two_branches", "две независимые ветви", chain + [(0, "E", "K1", 200_000, "e"), (20, "K1", "K2", 190_000, "f"), (40, "K2", "C", 181_000, "g")], {**NEW, "K1": 10, "K2": 10}, "C", 100 * (.25 + .5 / 3), "факт «несколько ветвей»"),
    ("own_money_back", "деньги вернулись своему счёту", [(0, "A", "B", 200_000, "a"), (H, "B", "C", 196_000, "b"), (2 * H, "C", "A", 192_000, "c")], {}, "A", 100 * (.25 + .5 / 3), "возврат своих денег; масштаб не выше 1"),
    ("share_known", "три поступления, все из схемы", five, {}, "Q", 100 * (.25 + .5 / 3), "доля поступлений 100 %"),
    ("share_70", "из схемы 70 % поступлений", five + [(-9 * D, "W", "Q", 105_000, "w")], {}, "Q", 100 * (.25 + .5 * .5 / 3), "ramp(50→90 %) = 0,5"),
    ("forwarded_80", "получатель переслал 80 %", five + [(5 * H, "Q", "Z", 196_000, "z")], {}, "Q", 0, "деньги на счёте не остановились"),
    ("payer_to_collector", "плательщик сборщику", [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], {}, "S", 0, "сборщик переслал деньги, контекста нет"),
    ("collector_end", "получатель выведенного", [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], dict(S=10), "P", 25, "деньги сбора остановились здесь"),
    ("night_series", "получатель ночной серии", history("N", 25_000, 5) + [(15 * H + k, "N", f"R{k}", 25_000, f"s{k}") for k in range(8)], {}, "R0", 0, "для К4 контекст не начисляется"),
]


@pytest.mark.parametrize("name,logic,ops,ages,acc,want,why", CONTEXT, ids=[c[0] for c in CONTEXT])
def test_receiver_context(name, logic, ops, ages, acc, want, why):
    """Логика: контекст последнего получателя — доля подтверждённых фактов. Вход: таблица CONTEXT. Обоснование: METHODOLOGY_V9, раздел 5."""
    assert score(ops, ages=ages).accounts[acc]["context"] == pytest.approx(want, abs=.02), f"{logic}: {why}"


def test_own_score_is_taken_at_the_moment():
    """Логика: свои действия — наибольший балл «на момент». Обоснование: M1 узнаёт о полной цепочке лишь позже."""
    a = score(chain, ages=NEW).accounts
    assert a["M1"]["own"] == pytest.approx(100 * (.25 + .5 * 2 / 3), abs=.02) and a["M2"]["own"] == pytest.approx(75) and a["A"]["own"] == 0


def test_no_outgoing_means_not_scored():
    """Логика: нет исходящих — None, а не 0. Обоснование: недостаток данных не равен низкому риску."""
    a = score(chain, ages=NEW).accounts
    assert a["C"]["own"] is None and a["C"]["R"] == pytest.approx(25)


def test_account_takes_larger_part():
    """Логика: итог счёта — большее из двух величин, а не сумма."""
    x = score(five + [(5 * D, "Q", "Z", 600_000, "z")]).accounts["Q"]
    assert x["own"] == pytest.approx(45) and x["context"] == pytest.approx(100 * (.25 + .5 / 3), abs=.02) and x["R"] == pytest.approx(45)


@pytest.mark.parametrize("wait,amount,extra,found", [(12 * H, 190_000, [], 0), (12 * H + 1, 190_000, [], 1), (14 * D, 190_000, [], 1), (14 * D + 1, 190_000, [], 0), (D, 180_000, [], 1), (D, 179_000, [], 0), (D, 201_000, [], 0),
                                                       (D, 190_000, [(H, "S", "Y", 20_000, "y")], 1), (D, 190_000, [(H, "S", "Y", 21_000, "y")], 0), (D, 190_000, [(H, "W", "S", 21_000, "w")], 0)])
def test_linked_inflow_mark(wait, amount, extra, found):
    """Логика: нейтральная отметка «связанное поступление»: 12 ч – 14 дней, 90–100 % суммы, между ними не больше 10 %. Баллов не даёт."""
    s = score([(0, "P", "S", 200_000, "in"), *extra, (wait, "S", "Z", amount, "x")])
    assert len(core.View(s.d).linked_inflow(s.ix["x"])) == found
