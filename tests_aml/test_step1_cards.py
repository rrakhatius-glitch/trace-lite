"""Карточка показывает те же величины правил, что использовал расчёт. Обоснование: причина обязана соответствовать данным.
Неверные формулировки карточек (AU-03, AU-09) лежат в test_step1_known_defects.py."""
import pytest

from rulekit import H, history, rows, to_bytes
from trace_v9 import analyze_bytes


def result(ops, ages=None):
    return analyze_bytes(to_bytes(rows(ops, ages=ages)))


def text(card, name):
    return next(e for e in card["counted"] + card["other"] if e["name"] == name)


def test_transit_card_numbers():
    """Логика: доли и покрытие. Вход 140 000, выход 200 000: вход ушёл целиком, выход оплачен чужими на 70 %."""
    c = result([(0, "A", "M", 140_000, "a"), (20, "M", "C", 200_000, "c")]).card("c", "retro"); e = text(c, "transit")
    assert "Сама операция оплачена пересланными деньгами на 70%" in e["notes"] and "Отправлено дальше: M — 100%" in e["notes"]
    assert e["operations"] == ("a", "c") and [f[2] for f in e["facts"]] == ["не подтверждён", "подтверждён", "не подтверждён"]


def test_refused_transit_names_the_real_limit():
    """Логика: названный порог равен порогу правила. Ушло 75 %, нужно больше 80 %."""
    c = result([(0, "A", "M", 200_000, "a"), (20, "M", "C", 150_000, "c")]).card("a", "retro")
    assert any("M переслал дальше 75%" in x and "нужно больше 80%" in x for x in c["checks"]) and c["score"] == 0


CARDS = [
    ("ring", [(0, "A", "B", 200_000, "a"), (H, "B", "C", 196_000, "b"), (2 * H, "C", "A", 192_000, "c")], "c", 85, ("a", "b", "c"), "96%"),
    ("collect", [(k * H, f"B{k}", "S", 40_000, f"b{k}") for k in range(5)] + [(14 * H, "S", "P", 190_000, "o")], "o", 50, ("b0", "b1", "b2", "b3", "b4", "o"), "P получил 100% выведенного"),
    ("series", history("N", 25_000, 5) + [(15 * H + k, "N", f"R{k}", 25_000, f"s{k}") for k in range(8)], "s0", 75, tuple(f"s{k}" for k in range(8)), "8 переводов за час"),
    ("threshold", [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(5)], "s0", 75, tuple(f"s{k}" for k in range(5)), "раньше сопоставимо не платили"),
    ("size", history("A", 10_000) + [(0, "A", "Z", 300_000, "x")], "x", 50, ("A_h0", "A_h1", "A_h2"), "в 30 раза"),
]


@pytest.mark.parametrize("name,ops,tid,want,sources,phrase", CARDS, ids=[c[0] for c in CARDS])
def test_card_names_operations_value_and_fact(name, ops, tid, want, sources, phrase):
    """Логика: балл таблицы, вклад, список операций-оснований и измеренный факт согласованы для каждого правила."""
    r = result(ops); c = r.card(tid, "retro"); e = text(c, name)
    assert c["score"] == pytest.approx(want) == r.transaction(tid).retro and e["points"] == pytest.approx(want)
    assert tuple(sorted(e["operations"])) == tuple(sorted(sources)) and any(phrase in value for _, value, _ in e["facts"])


def test_six_decimals_are_kept():
    """Логика: балл операции хранит шесть знаков: 0,25+0,5/3 = 41,666667. Обоснование: уровень берётся по неокруглённому баллу."""
    r = result([(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")])
    assert r.transaction("c").retro == pytest.approx(125 / 3, abs=1e-6) and r.card("c", "retro")["score"] == pytest.approx(125 / 3, abs=1e-6)
