"""Границы и учётные модели M09 на одном счёте. Ответ сверяется с NetworkX и с прямым перебором порядков, а не с самим модулем."""
import random
from fractions import Fraction
from itertools import permutations

import networkx as nx
import pytest

from trace_aml.flow_ledger import Entry, Ledger

T = 1000


def entries(rows, tag):
    """rows: (час, сумма) или (начало, конец, сумма)."""
    return [Entry(f"{tag}{k}", int(r[0] * T), int((r[1] if len(r) == 3 else r[0]) * T) + (0 if len(r) == 3 else 1), r[-1]) for k, r in enumerate(rows)]


def ledger(ins, outs, opening=None):
    return Ledger(entries(ins, "i"), entries(outs, "o"), opening)


# (входы, выходы, остаток, вход, выход, LIFO, FIFO, пропорция, границы) — таблица раздела 8.3, тыс. ₸
TABLE = [
    ([(10, 5000), (11, 5000)], [(12, 4950)], 0, "i0", "o0", 0, 4950, 2475, (0, 4950)),
    ([(10, 5000), (11, 5000)], [(12, 4950)], 0, "i1", "o0", 4950, 0, 2475, (0, 4950)),
    ([(10, 5000)], [(12, 4950)], 0, "i0", "o0", 4950, 4950, 4950, (4950, 4950)),
    ([(10, 5000)], [(12, 4950)], 1000, "i0", "o0", 4950, 3950, 4125, (3950, 4950)),
    ([(10, 5000)], [(12, 4950)], 4950, "i0", "o0", 4950, 0, 2487, (0, 4950)),
    ([(9, 3000), (10, 5000)], [(11, 2500), (12, 4800)], 0, "i1", "o1", 2500, 4300, 3000, (1800, 4800)),
]


@pytest.mark.parametrize("ins,outs,opening,i,o,lifo,fifo,share,bounds", TABLE)
def test_table_of_the_specification(ins, outs, opening, i, o, lifo, fifo, share, bounds):
    b = ledger(ins, outs, opening)
    assert b.pair(i, o) == bounds and b.conventions(i, o) == {"fifo": (fifo, fifo), "lifo": (lifo, lifo), "pro_rata": share}


def test_examples_ts_f():
    b = ledger([(9, 3000)], [(10, 1500), (11, 1470)], 0); assert (b.pair("i0", "o0"), b.pair("i0", "o1")) == ((1500, 1500), (1470, 1470))            # TS-F2
    b = ledger([(9, 5000), (9.5, 5000)], [(10, 4950)], 0); assert b.pair("i0", "o0") == b.pair("i1", "o0") == (0, 4950)                                # TS-F3
    for opening, want in ((None, (1000, 1000)), (4500, (500, 1000)), (5000, (0, 1000)), (9000, (0, 1000))):                                            # TS-F5
        b = ledger([(9, 1000)], [(10, 5000)], opening); assert b.pair("i0", "o0") == want
    assert ledger([(9, 1000)], [(10, 5000)]).opening == 4000 and ledger([(9, 1000)], [(10, 5000)]).opening_to_break("i0", "o0") == 5000
    assert ledger([(11, 1000)], [(10, 500)]).order("i0", "o0") == "after"                                                                              # TS-F6
    b = ledger([(10, 1000)], [(10, 500)]); assert b.order("i0", "o0") == "unknown" and b.opening == 500 == b.need_strict and b.need_min == 0             # TS-F7


def test_opening_that_contradicts_the_file_is_refused():
    with pytest.raises(ValueError, match="противоречит"): ledger([(9, 1000)], [(10, 5000)], 3999)


# --- независимые решения
def by_networkx(ins, outs, opening, allowed, I, O):
    """min и max потока из I в O как поток минимальной стоимости. None, если решения нет."""
    answer = []
    for sign in (1, -1):
        g = nx.DiGraph(); need = sum(o.amount for o in outs)
        g.add_node("s", demand=-need); g.add_node("t", demand=need); g.add_edge("s", "b", capacity=opening, weight=0)
        for o in outs: g.add_edge("b", o.id, capacity=need, weight=0); g.add_edge(o.id, "t", capacity=o.amount, weight=0)
        for i in ins:
            g.add_edge("s", i.id, capacity=i.amount, weight=0)
            for o in outs:
                if allowed(i, o): g.add_edge(i.id, o.id, capacity=need, weight=sign * (i.id in I and o.id in O))
        try: answer.append(sign * nx.network_simplex(g)[0])
        except nx.NetworkXUnfeasible: return None
    return tuple(answer)


def random_case(g, n=4, m=4, hours=6):
    minute = lambda h: (h, h + 2, g.randrange(1, 9)) if g.random() < .3 else (h, g.randrange(1, 9))
    return [minute(g.randrange(hours)) for _ in range(g.randrange(1, n))], [minute(g.randrange(hours)) for _ in range(g.randrange(1, m))]


def orders(ins, outs):
    """Все последовательности, совместимые с промежутками времени."""
    every = [*ins, *outs]
    for p in permutations(every):
        if all(not (b.end <= a.start) for k, a in enumerate(p) for b in p[k + 1:]): yield p


def test_bounds_equal_the_union_of_all_possible_orders():
    """Определение границ с неизвестным порядком проверяется буквально: перебираются все порядки, каждый решает NetworkX."""
    g, checked = random.Random(4), 0
    for _ in range(70):
        ins, outs = random_case(g); b = ledger(ins, outs); ins, outs = entries(ins, "i"), entries(outs, "o"); best = {}
        for p in {tuple(x.id for x in p) for p in orders(ins, outs)}:
            place = {x: k for k, x in enumerate(p)}
            for i in ins:
                for o in outs:
                    r = by_networkx(ins, outs, b.opening, lambda a, c: place[a.id] < place[c.id], {i.id}, {o.id}); assert r is not None      # при строгом остатке возможен любой порядок
                    lo, hi = best.get((i.id, o.id), r); best[i.id, o.id] = (min(lo, r[0]), max(hi, r[1]))
        for (i, o), want in best.items():
            if b.order(i, o) == "before": assert b.pair(i, o) == want; checked += 1
    assert checked > 60


def test_bounds_equal_networkx_for_pairs_and_groups():
    g = random.Random(8)
    for _ in range(250):
        ins, outs = random_case(g, 7, 7, 12); base = ledger(ins, outs); b = ledger(ins, outs, base.opening + g.choice([0, 0, 1, 5])); ins, outs = entries(ins, "i"), entries(outs, "o")
        may = lambda i, o: i.start < o.end
        i, o = g.choice(ins), g.choice(outs)
        if b.order(i.id, o.id) == "before": assert b.pair(i.id, o.id) == by_networkx(ins, outs, b.opening, may, {i.id}, {o.id})
        I, O = ({x.id for x in g.sample(s, g.randrange(1, len(s) + 1))} for s in (ins, outs))
        assert b.group(I, O) == by_networkx(ins, outs, b.opening, may, I, O)


def simulate(ins, outs, opening, rule):
    """Прямое ведение счёта в дробях: вход доступен после конца своего промежутка, выход списывается в начале своего."""
    pool, x = [["b", Fraction(opening)]], {}
    for _, _, _, kind, e in sorted([(i.end, 0, k, "in", i) for k, i in enumerate(ins)] + [(o.start, 1, k, "out", o) for k, o in enumerate(outs)], key=lambda r: r[:3]):
        if kind == "in": pool.append([e.id, Fraction(e.amount)]); continue
        total, left = sum(v for _, v in pool), Fraction(e.amount)
        for lot in pool if rule == "fifo" else reversed(pool):
            take = lot[1] * e.amount / total if rule == "pro_rata" else min(lot[1], left)
            lot[1] -= take; left -= take; x[lot[0], e.id] = take
        assert left == 0
    return x


def test_conventions_equal_a_direct_simulation_in_every_inner_order():
    """FIFO и LIFO внутри одной секунды не выбирают порядок: показан точный диапазон по всем порядкам."""
    g = random.Random(6)
    for _ in range(150):
        ins, outs = [(g.randrange(5), g.randrange(1, 9)) for _ in range(g.randrange(1, 5))], [(g.randrange(5), g.randrange(1, 9)) for _ in range(g.randrange(1, 4))]
        b = ledger(ins, outs); ins, outs = entries(ins, "i"), entries(outs, "o")
        for rule in ("fifo", "lifo", "pro_rata"):
            seen = {}
            for p in permutations(ins):
                for q in permutations(outs):
                    for k, v in simulate(p, q, b.opening, rule).items(): seen.setdefault(k, []).append(v)
            for i in ins:
                for o in outs:
                    if b.order(i.id, o.id) != "before": continue
                    got = b.conventions(i.id, o.id)[rule]; values = seen[i.id, o.id]; low, high = b.pair(i.id, o.id)
                    if rule == "pro_rata": assert len(set(values)) == 1 and got == int(values[0]) and int(low) <= got <= high
                    else: assert got[0] <= min(values) and max(values) <= got[1] and low <= got[0] and got[1] <= high


def test_money_is_kept():
    """TS-F1: 1000 случайных счетов. Пропорция целыми тиынами не создаёт денег ни на входе, ни на выходе."""
    g = random.Random(1)
    for _ in range(1000):
        b = ledger(*random_case(g, 6, 6, 8)); used, paid = {}, {}
        for i in b.ins:
            for o in b.outs:
                if b.order(i, o) != "before": continue
                low, high = b.pair(i, o); c = b.conventions(i, o); assert 0 <= low <= high <= min(b.ins[i].amount, b.outs[o].amount)
                assert low <= c["pro_rata"] <= high and all(low <= c[r][0] <= c[r][1] <= high for r in ("fifo", "lifo"))
                used[i] = used.get(i, 0) + c["pro_rata"]; paid[o] = paid.get(o, 0) + c["pro_rata"]
        assert all(v <= b.ins[i].amount for i, v in used.items()) and all(v <= b.outs[o].amount for o, v in paid.items())


def test_long_account_stays_exact():
    """Пропорция через тысячи операций: ошибка округления не накапливается."""
    g = random.Random(2); ins = [(k, g.randrange(10 ** 6, 10 ** 9)) for k in range(120)]; outs = [(k + .5, g.randrange(10 ** 5, 10 ** 8)) for k in range(120)]
    b = ledger(ins, outs); exact = simulate(entries(ins, "i"), entries(outs, "o"), b.opening, "pro_rata")
    for i, o in (("i0", "o119"), ("i60", "o61"), ("i5", "o90")): assert b.conventions(i, o)["pro_rata"] == int(exact[i, o])
