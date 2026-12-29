"""M09 на сценариях: что система говорит о возможном движении денег. Эталоны — ANALYTICAL 8.3–8.10, RISK_ENGINE 5.2 и 5.5."""
import random
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import networkx as nx
import pytest

from official_file import ROOT, official_bytes
from test_m01_validation import make
from trace_aml import analyze_bytes
from trace_aml.contracts import ContractError, check, check_all
from trace_aml.flow_text import explain
from trace_aml.m02_normalization import interval, span
from trace_aml.m03_quality import ledger, opening_need
from trace_aml.m09_flow import compatibility, reconstruct

K = 100_000                                          # тысяча тенге в тиынах


def op(when, s, r, thousand, i=None):
    """when: часы от начала 2 ноября или (день, 'ЧЧ:ММ:СС')."""
    if isinstance(when, tuple): ts = f"2026-11-{when[0]:02d} {when[1]}"
    else: sec = round(when * 3600); ts = f"2026-11-{2 + sec // 86400:02d} {sec // 3600 % 24:02d}:{sec // 60 % 60:02d}:{sec % 60:02d}"
    row = dict(timestamp=ts, sender_account=s, receiver_account=r, amount=f"{thousand * 1000:.2f}", sender_account_age_days="400")
    return row if i is None else {**row, "transaction_id": i}


def run(*rows, **settings):
    r = analyze_bytes(make(*rows), params={"M09": settings} if settings else None); assert r.accepted, r.validation.issues
    check_all("C-04", r.flow.paths); check_all("C-04.link", r.flow.links); check_all("C-02", r.flow.results)
    return r


def paths(r, kind):
    return [p for p in r.flow.paths if p.kind == kind]


def ids(p):
    return [s["txn_id"] for s in p.steps]


# --- 16 сценариев
def test_01_direct_transit():
    r = run(op(10, "A", "M", 500), op(12, "M", "C", 495)); p, = r.flow.paths; x, = r.flow.links
    assert (p.kind, p.source_txn_ids, p.target_txn_ids, p.intermediate_account_ids, p.link_level, p.confidence) == ("transit", ("T1",), ("T2",), ("M",), "PROBABLE_LINK", "medium")
    assert (p.duration_s, p.passed_share, p.retained_shares) == (7200, .99, (.01,)) and p.dataset_id == r.dataset.dataset_id and p.run_id == r.run_id
    assert (p.flow_lower, p.flow_upper, p.flow_uncertain) == (0, 495 * K, 495 * K) and (p.scenario["lower"], p.scenario["upper"]) == (495 * K, 495 * K)
    assert x.scenario["opening_to_break"] == 495 * K and x.conventions == {"fifo": (495 * K,) * 2, "lifo": (495 * K,) * 2, "pro_rata": 495 * K}


@pytest.mark.parametrize("hours,q", [(6, 1), (12, .5), (12 + 1 / 60, 2 ** (-(6 + 1 / 60) / 6)), (18, .25), (24, .125)])
def test_02_delay_weakens_but_does_not_cut(hours, q):
    p, = run(op(1, "A", "M", 500), op(1 + hours, "M", "C", 495)).flow.paths
    assert p.strength == pytest.approx(q) and p.link_level == ("PROBABLE_LINK" if q >= .25 else "COMPATIBLE_SEQUENCE") and p.confidence == ("medium" if q >= .8 else "low")


def test_03_partial_transit():
    p, = run(op(1, "A", "M", 500), op(2, "M", "C", 400)).flow.paths
    assert p.strength == pytest.approx(.5) and p.retained_shares == (.2,) and any("частичный проход" in x for x in p.reasons)
    r = run(op(1, "A", "M", 500), op(2, "M", "C", 250)); x, = r.flow.links                         # половина: не транзит, но проход виден
    assert r.flow.paths == () and (x.link_level, x.compatibility, x.flow_upper) == ("COMPATIBLE_SEQUENCE", 0, 250 * K) and r.flow.results[0].value == .5


def test_04_one_in_many_out():
    r = run(op(9, "A", "M", 300), op(10, "M", "B", 150), op(11, "M", "C", 147)); p, = r.flow.paths
    assert (p.kind, ids(p), p.scenario["lower"], p.scenario["upper"], p.flow_upper, p.strength) == ("split", ["T1", "T2", "T3"], 297 * K, 297 * K, 297 * K, 1)
    assert [(x.scenario["lower"], x.scenario["upper"]) for x in r.flow.links] == [(150 * K,) * 2, (147 * K,) * 2] and p.link_level == "COMPATIBLE_SEQUENCE"      # TS-F2


def test_05_many_in_one_out():
    p, = run(op(9, "A", "M", 200), op(10, "B", "M", 300), op(11, "M", "C", 495)).flow.paths
    assert (p.kind, p.source_txn_ids, p.target_txn_ids, p.in_minor, p.out_minor, p.scenario["lower"]) == ("merge", ("T1", "T2"), ("T3",), 500 * K, 495 * K, 495 * K)


def test_06_many_in_many_out():
    p, = paths(run(op(9, "A", "M", 200), op(10, "B", "M", 300), op(11, "M", "C", 100), op(12, "M", "D", 390)), "many_to_many")
    assert (p.kind, len(p.link_ids), p.flow_upper, p.scenario["lower"], p.retained_shares) == ("many_to_many", 4, 490 * K, 490 * K, (.02,)) and p.conventions["fifo"] == p.conventions["lifo"] == (490 * K,) * 2


def test_07_possible_return():
    r = run(op(9, "A", "B", 400), op(12, "B", "A", 396)); p, = r.flow.paths
    assert (p.kind, p.return_upper, p.return_prorata, p.link_level) == ("return", .99, .99, "COMPATIBLE_SEQUENCE") and any("возврат платежа" in x for x in p.reasons)
    assert "ordinary_return" in {e["type"] for e in p.explanations}
    assert paths(run(op(9, "A", "B", 400), op(12, "C", "A", 400)), "return") == []                    # TS-R9: сумма совпала, пути нет


def test_08_salary_and_rent():
    """Известное ложное срабатывание: система показывает связь, но рядом стоит обычный платёж."""
    r = run(op((1, "10:00:00"), "РАБОТА", "M", 400), op((1, "15:00:00"), "M", "ЖИЛЬЁ", 380), op((29, "10:00:00"), "РАБОТА", "M", 400), op((29, "15:00:00"), "M", "ЖИЛЬЁ", 380))
    p = next(p for p in r.flow.paths if ids(p) == ["T3", "T4"]); usual = next(e for e in p.explanations if e["type"] == "usual_payment")
    assert usual["source_transaction_ids"] == ("T2",) and p.flow_lower == 0 and "доказать нельзя" in explain(r.flow, p.path_id)


SAME = [op(10, "A", "M", 500), op(10, "B", "M", 500)]


def test_09_simultaneous_receipts():
    r = run(*SAME, op(12, "M", "C", 495)); a, b = r.flow.links
    for x in (a, b):
        assert (x.flow_lower, x.flow_upper, x.scenario["lower"], x.scenario["upper"], x.scenario["group"], x.group_bounds) == (0, 495 * K, 0, 495 * K, (495 * K, 495 * K), (0, 495 * K))
        assert x.conventions == {"fifo": (0, 495 * K), "lifo": (0, 495 * K), "pro_rata": 24_750_000} and x.confidence == "low" and len(x.same_time_in) == 1
    m, = paths(run(*SAME, op(12, "M", "C", 990)), "merge"); assert m.scenario["lower"] == 990 * K and any("одновременно" in x for x in m.reasons)


def test_10_simultaneous_receipts_and_several_payments():
    r = run(*SAME, op(11, "M", "C", 480), op(12, "M", "D", 490)); p, = paths(r, "many_to_many")
    assert (p.scenario["lower"], p.scenario["upper"], p.flow_lower, p.flow_upper) == (970 * K, 970 * K, 0, 970 * K)
    assert all((x.scenario["lower"], x.scenario["upper"]) == (0, x.out_minor) and x.confidence == "low" for x in r.flow.links)
    r = run(*SAME, op(10, "M", "C", 480)); assert r.flow.links == r.flow.paths == () and [(u.in_txn, u.possible_upper) for u in r.flow.undetermined] == [("T1", 480 * K), ("T2", 480 * K)]


def test_11_not_enough_money():
    r = run(op(9, "A", "M", 100), op(10, "M", "C", 500)); x, = r.flow.links                          # TS-F5
    assert r.flow.paths == () and (x.flow_lower, x.flow_upper, x.scenario["opening"], x.scenario["lower"], x.scenario["upper"], x.scenario["opening_to_break"]) == (0, 100 * K, 400 * K, 100 * K, 100 * K, 500 * K)


def test_12_overlapping_windows():
    """Один вход в окнах двух выходов: общий объём не удваивается."""
    r = run(op(0, "A", "M", 500), op(60, "M", "C", 480), op(71, "M", "D", 490)); a, b = r.flow.links
    assert a.scenario["upper"] + b.scenario["upper"] > 500 * K and r.flow.results[0].value == 1
    assert ledger(r.dataset, "M").group({"T1"}, {"T2", "T3"})[1] == 500 * K
    assert run(op(0, "A", "M", 500), op(73, "M", "C", 495)).flow.links == () and len(run(op(0, "A", "M", 500), op(73, "M", "C", 495), window_hours=168).flow.links) == 1


def test_13_allocations_differ_and_the_reason_is_said():
    r = run(op(9, "A", "M", 300), op(10, "B", "M", 500), op(11, "M", "C", 250), op(12, "M", "D", 480)); x = r.flow.between("T2", "T4")
    assert x.conventions == {"fifo": (430 * K,) * 2, "lifo": (250 * K,) * 2, "pro_rata": 300 * K} and (x.scenario["lower"], x.scenario["upper"]) == (180 * K, 480 * K)
    text = explain(r.flow, next(p.path_id for p in r.flow.paths if ids(p) == ["T2", "T4"]))
    assert "модели расходятся" in text and "FIFO 430 000 ₸" in text and "LIFO 250 000 ₸" in text and "пропорция 300 000 ₸" in text


def view(r, names):
    """Весь результат без хэшей: операции заменены именами, не зависящими от ID."""
    n = lambda v: tuple(sorted(names[i] for i in v)); f = r.flow; lk = {x.link_id: (names[x.in_txn], names[x.out_txn]) for x in f.links}
    links = sorted((names[x.in_txn], names[x.out_txn], x.flow_lower, x.flow_upper, repr(x.scenario), repr(x.conventions), x.compatibility, x.link_level, x.confidence, n(x.rivals), n(x.same_time_in), x.group_bounds, x.reasons) for x in f.links)
    routes = sorted((p.kind, n(ids(p)), n(p.source_txn_ids), n(p.target_txn_ids), tuple(sorted(lk[x] for x in p.link_ids)), p.flow_lower, p.flow_upper, repr(p.scenario), repr(p.conventions), p.strength, p.confidence, p.return_upper, p.return_prorata, p.reasons, repr(p.timing), tuple((e["type"], e["text"]) for e in p.explanations), len(p.alternatives)) for p in f.paths)
    return links, routes, sorted((names[u.in_txn], names[u.out_txn], u.possible_upper) for u in f.undetermined), sorted((repr(n(ids(f.path[x.subject_id])) if x.subject_type == "path" else names[x.subject_id]), x.metric, x.value) for x in f.results)


def network(g, n=14, accounts="ABCDE", amounts=(100, 150, 147, 200, 297, 300, 490, 500)):
    """Плотная случайная сеть с частыми совпадениями времени. Операции различаются содержанием."""
    rows, seen = [], set()
    while len(rows) < n:
        s, r = g.sample(accounts, 2); h, a = g.choice([1, 1, 2, 3, 3, 5, 8, 20, 60]), g.choice(amounts)
        if (h, s, r, a) not in seen: seen.add((h, s, r, a)); rows.append(op(h, s, r, a) if g.random() < .85 else {**op(h, s, r, a), "timestamp": op(h, s, r, a)["timestamp"][:-3]})
    return rows


def test_14_15_row_order_and_ids_do_not_matter():
    """MD-02: перестановка строк и новые ID дают тот же результат целиком — связи, границы, модели, пути, тексты."""
    g = random.Random(9); simultaneous = 0
    for _ in range(60):
        rows = network(g); base = None
        for _ in range(3):
            order = list(range(len(rows))); g.shuffle(order); label = [f"x{k}" for k in range(len(rows))]; g.shuffle(label)
            r = run(*[{**rows[k], "transaction_id": label[k]} for k in order]); got = view(r, {label[k]: k for k in order})
            base = base or got; assert got == base
        simultaneous += bool(r.flow.undetermined) or any(x.same_time_in for x in r.flow.links)
    assert simultaneous > 40


def test_15_equal_payments_get_equal_answers():
    """Два платежа, одинаковых во всём, кроме ID."""
    r = run(op(1, "A", "M", 200, "z"), op(1, "A", "M", 200, "a"), op(2, "M", "C", 195, "k"), op(3, "M", "D", 190, "b")); f = r.flow
    for o in ("k", "b"):
        x, y = f.between("z", o), f.between("a", o); assert (x.flow_upper, x.scenario, x.conventions, x.compatibility, x.confidence) == (y.flow_upper, y.scenario, y.conventions, y.compatibility, y.confidence)


def test_16_second_run_is_the_same():
    raw = make(*network(random.Random(1))); a, b = analyze_bytes(raw), analyze_bytes(raw); assert a.data() == b.data() and a.passport["result_hash"] == b.passport["result_hash"]
    assert analyze_bytes(raw, params={"M09": {"window_hours": 24}}).run_id != a.run_id


# --- возврат: RISK_ENGINE 5.2
RETURNS = [
    ("кольцо", [op(0, "A", "B", 250), op(3, "B", "C", 247.5), op(4.7, "C", "A", 245)], .98, .98),
    ("две ветки", [op(0, "A", "B", 300), op(1, "B", "C", 150), op(1.5, "B", "D", 147), op(3, "C", "A", 148), op(4, "D", "A", 145)], 293 / 300, 293 / 300),
    ("чужие деньги", [op(0, "A", "B", 100), op(1, "X", "B", 900), op(2, "B", "C", 500), op(3, "C", "A", 100)], 1, .10),
    ("прямой", [op(0, "A", "B", 400), op(3, "B", "A", 396)], .99, .99),
    ("удержание 12 %", [op(0, "A", "B", 250), op(2, "B", "C", 220), op(3, "C", "A", 193.6)], .7744, .7744),
    ("шесть счетов", [op(0, "A", "B", 100), op(1, "B", "C", 99), op(2, "C", "D", 98), op(3, "D", "E", 97.5), op(4, "E", "F", 97), op(5, "F", "A", 96)], .96, .96),
]


@pytest.mark.parametrize("name,rows,upper,share", RETURNS, ids=[r[0] for r in RETURNS])
def test_return_table(name, rows, upper, share):
    p = [p for p in paths(run(*rows), "return") if p.source_txn_ids == ("T1",)]
    assert p and all(x.return_upper == pytest.approx(upper) and x.return_prorata == pytest.approx(share) for x in p) and all(x.flow_upper <= upper * p[0].in_minor + 1 for x in p)


def test_return_outside_the_window():
    rows = [op(0, "A", "B", 250), op(40, "B", "C", 249), op(80, "C", "A", 245)]
    assert paths(run(*rows), "return") == [] and paths(run(*rows, window_hours=168), "return")[0].return_upper == .98


def by_operations(rows, start, window=72):
    """Другая запись той же задачи: узлы — операции, а не счета во времени."""
    g, home, first = nx.DiGraph(), rows[start].sender_account_id, rows[start]
    t = {k: interval(x) for k, x in enumerate(rows)}; until = t[start][0] + timedelta(hours=window)
    g.add_edge("s", ("o", start), capacity=first.amount_minor); g.add_node("t")
    use = [k for k, x in enumerate(rows) if k != start and x.sender_account_id != home and t[k][0] >= t[start][1] and t[k][0] <= until]
    for k in [start, *use]:
        g.add_edge(("o", k), ("z", k), capacity=rows[k].amount_minor)
        if k != start and rows[k].receiver_account_id == home: g.add_edge(("z", k), "t")
        for j in use:
            if rows[k].receiver_account_id == rows[j].sender_account_id and t[k][1] <= t[j][0]: g.add_edge(("z", k), ("o", j))
    return nx.maximum_flow_value(g, "s", "t") / first.amount_minor


def by_mixing(ds, start, window=72):
    """Пропорциональное смешивание прямым ведением всех счетов сразу."""
    rows = ds.transactions; t = {k: interval(x) for k, x in enumerate(rows)}; until = t[start][0] + timedelta(hours=window); home = rows[start].sender_account_id
    total = {a: Fraction(opening_need(ds, a, True)) for a in ds.accounts}; mark = {a: Fraction(0) for a in ds.accounts}; sent, back = {}, Fraction(0)
    moments = sorted({x for v in t.values() for x in v})
    for now in moments:
        for k, x in enumerate(rows):
            if t[k][1] == now:
                total[x.receiver_account_id] += x.amount_minor; m = Fraction(x.amount_minor) if k == start else sent.get(k, Fraction(0))
                if x.receiver_account_id == home: back += m
                else: mark[x.receiver_account_id] += m
        before = {a: (mark[a], total[a]) for a in ds.accounts}
        for k, x in enumerate(rows):
            if t[k][0] == now:
                a = x.sender_account_id; total[a] -= x.amount_minor
                if k != start and now <= until and before[a][1]: sent[k] = before[a][0] * x.amount_minor / before[a][1]; mark[a] -= sent[k]
    return float(back / rows[start].amount_minor)


def test_return_numbers_equal_two_other_programs():
    g, checked = random.Random(12), 0
    for _ in range(80):
        r = run(*network(g, 12)); rows = r.dataset.transactions; place = {x.transaction_id: k for k, x in enumerate(rows)}
        for p in paths(r, "return"):
            k = place[p.source_txn_ids[0]]; assert p.return_upper == pytest.approx(by_operations(rows, k)) and p.return_prorata == pytest.approx(by_mixing(r.dataset, k)) and p.return_prorata <= p.return_upper + 1e-9; checked += 1
        found = {p.source_txn_ids[0] for p in paths(r, "return")}                                       # и ничего крупного не пропущено
        assert all(by_operations(rows, k) < .5 for k, x in enumerate(rows) if x.transaction_id not in found)
    assert checked > 100


# --- инварианты
def test_invariants_on_random_networks():
    g = random.Random(3); seen = {}
    for _ in range(120):
        r = run(*network(g, g.choice([8, 16, 24]), g.choice(["ABC", "ABCDEF"]))); f, tx = r.flow, r.dataset.by_id; used, paid = {}, {}
        for x in f.links:
            i, o, c = tx[x.in_txn], tx[x.out_txn], x.conventions
            assert i.receiver_account_id == o.sender_account_id == x.account_id and x.in_time < x.out_time and 0 < x.delay_s <= 72 * 3600
            low, high = x.scenario["lower"], x.scenario["upper"]
            assert 0 == x.flow_lower <= low <= high <= x.flow_upper == min(i.amount_minor, o.amount_minor) and low <= c["pro_rata"] <= high and all(low <= c[m][0] <= c[m][1] <= high for m in ("fifo", "lifo"))
            used[x.in_txn] = used.get(x.in_txn, 0) + c["pro_rata"]; paid[x.out_txn] = paid.get(x.out_txn, 0) + c["pro_rata"]
            assert x.confidence != "high" and x.link_level in ("PROBABLE_LINK", "COMPATIBLE_SEQUENCE")
        assert all(v <= tx[i].amount_minor for i, v in {**used}.items()) and all(v <= tx[o].amount_minor for o, v in paid.items())
        for p in f.paths:
            seen[p.kind] = seen.get(p.kind, 0) + 1; links = [f.link[x] for x in p.link_ids]
            assert p.flow_lower == 0 <= p.scenario["lower"] <= p.scenario["upper"] <= p.flow_upper <= min(p.in_minor, p.out_minor) and p.time_from < p.time_to and p.strength <= 1
            assert p.kind in ("split", "merge", "many_to_many") or not links or p.kind == "return" or p.strength == min(x.compatibility for x in links)
            assert not (p.link_level == "PROBABLE_LINK" and any(x.link_level != "PROBABLE_LINK" for x in links)) and set(p.alternatives) <= set(f.path) - {p.path_id}
            if p.kind == "chain": times = [s["ts"] for s in p.steps]; assert times == sorted(set(times)) and all(a["to"] == b["from"] for a, b in zip(p.steps, p.steps[1:]))
    assert set(seen) == {"transit", "split", "merge", "many_to_many", "chain", "return"}


def test_every_compatible_chain_is_found():
    """Полный перебор последовательностей на малых сетях: каждая совместимая цепочка входит в найденный путь."""
    g, total = random.Random(5), 0
    for _ in range(60):
        r = run(*network(g, 16, "ABCDEFG", (480, 485, 490, 495, 500))); f = r.flow; found = [ids(p) for p in f.paths if p.kind in ("chain", "return")]; good = {(x.in_txn, x.out_txn) for x in f.links if x.compatibility > 0}; tx = r.dataset.by_id
        for a in tx:
            for b in tx:
                for c in tx:
                    if (a, b) in good and (b, c) in good and len({tx[a].sender_account_id, tx[a].receiver_account_id, tx[b].receiver_account_id, tx[c].receiver_account_id}) == 4 and span(tx[c])[0] - span(tx[a])[0] <= 72 * 3600 * 10 ** 6:
                        total += 1; assert any("".join(f"<{x}>" for x in (a, b, c)) in "".join(f"<{x}>" for x in p) for p in found), (a, b, c)
    assert total > 20


# --- остальное
def test_known_opening_gives_obligatory_volume():
    d = run(op(9, "A", "M", 500), op(12, "M", "C", 495)); q = reconstruct(d.dataset, d.run_id, openings={"M": 100 * K}); x, = q.links
    assert (x.flow_lower, x.flow_upper, x.flow_uncertain) == (395 * K, 495 * K, 100 * K) and "не меньше 395 000 ₸" in explain(q, q.paths[0].path_id) and q.paths[0].confidence != "high"
    with pytest.raises(ValueError, match="противоречит"): reconstruct(d.dataset, d.run_id, openings={"C": -1, "M": -1})
    with pytest.raises(ValueError, match="нет в файле"): reconstruct(d.dataset, d.run_id, openings={"нет": 1})


def test_limits_are_said_aloud():
    """TS-F9: много операций в окне — «найдены не все», а не «связей нет»."""
    rows = [op(1 + k / 1000, f"S{k}", "M", 100 + k) for k in range(300)] + [op(3, "M", "C", 390)]; r = run(*rows)
    assert {(x["where"], x["account_id"], x["count"]) for x in r.flow.truncated} == {("account", "M", 1), ("weak", "M", 135)} and "только ближайшие" in r.flow.truncated[0]["reason"] and r.passport["results"]["flow"]["truncated"] == 2
    assert {x.in_txn for x in r.flow.links if x.compatibility > 0} == {f"T{k}" for k in range(1, 301) if k > 100 and compatibility(390 / (99 + k), 2 - (k - 1) / 1000) > 0} and sum(x.compatibility == 0 for x in r.flow.links) == 20
    chain = [op(k, f"N{k}", f"N{k + 1}", 500 - k) for k in range(9)]; r = run(*chain)                    # длиннее пяти: части перекрываются, предел отмечен
    c = paths(r, "chain"); assert all(p.truncated for p in c[:1]) and {i for p in c for i in ids(p)} == {f"T{k}" for k in range(1, 10)} and any(x["where"] == "route" for x in r.flow.truncated)


def test_confirmed_is_impossible_without_a_document():
    r = run(op(10, "A", "M", 500), op(12, "M", "C", 495))
    with pytest.raises(ContractError, match="документ"): check("C-04", replace(r.flow.paths[0], link_level="CONFIRMED"))
    with pytest.raises(ContractError): check("C-04.link", replace(r.flow.links[0], flow_lower=10 ** 12))


def test_compatibility_formula():
    assert [round(compatibility(*v), 4) for v in ((.99, 1), (.80, 1), (.75, 1), (1.06, 1), (1.10, 1), (1, 0), (1, 72))] == [1, .5, 0, .5, 0, 0, round(2 ** -11, 4)]


def test_words_do_not_exceed_the_level():
    r = analyze_bytes(official_bytes())
    for p in r.flow.paths:
        text = explain(r.flow, p.path_id); assert "может быть и другой источник" in text and "по файлу доказать нельзя" in text and "не вероятность" in text
        assert not any(w in text.lower() for w in ("преступ", "отмыв", "доказано", "вероятность преступления", "мошен"))


def test_official_file():
    """8.8 и 5.3: возврат от 100 000 ₸ с U ≥ 0,9 — только у T000367 и T000755, те же кольца, что в редакции 9."""
    r = analyze_bytes(official_bytes()); f = r.flow; big = {p.source_txn_ids[0]: p for p in paths(r, "return") if p.return_upper >= .9 and p.in_minor >= 100 * K}
    assert {k: round(p.return_upper, 2) for k, p in big.items()} == {"T000367": .98, "T000755": .97} and ids(big["T000367"]) == ["T000367", "T000380", "T000381"] and big["T000367"].flow_upper == 245 * K
    assert f.truncated == () and f.undetermined == () and r.passport["results"]["flow"]["paths"]["chain"] == len(paths(r, "chain"))


def test_hidden_weak_links_do_not_change_paths():
    """Ограничение вывода слабых связей меняет только список связей: пути, их объёмы и показатели прежние."""
    g = random.Random(21); hidden = 0
    for _ in range(40):
        rows = network(g, 24, "ABC"); a, b = run(*rows, max_weak=200), run(*rows, max_weak=0); names = {i: i for i in a.dataset.by_id}; x, y = view(a, names), view(b, names)
        assert x[1:] == y[1:]; hidden += len(x[0]) - len(y[0])
    assert hidden > 100


def test_example_from_the_manual():
    r = analyze_bytes((ROOT / "trace_aml/examples/flow.csv").read_bytes()); p, = paths(r, "return"); x = r.flow.between("in2", "out2")
    assert ids(p) == ["in2", "out2", "back"] and p.return_upper == .94 and (x.scenario["lower"], x.scenario["upper"]) == (180 * K, 480 * K) and x.conventions["pro_rata"] == 300 * K
    part = next(e for p in r.flow.paths if ids(p) == ["in2", "out2"] for e in p.explanations if e["type"] == "partial_source"); assert part["source_transaction_ids"] == ("in1",)      # in1 мог оплатить часть out2


def test_route_does_not_pass_one_account_twice():
    r = run(op(1, "A", "B", 500), op(2, "B", "C", 499), op(3, "C", "B", 498), op(4, "B", "D", 497)); found = [ids(p) for p in paths(r, "chain")]
    assert ["T1", "T2", "T3", "T4"] not in found and ["T1", "T2", "T3"] not in found
    assert all(len({s["from"] for s in p.steps}) == len(p.steps) for p in r.flow.paths if p.kind == "chain")


def test_chain_is_not_repeated_by_its_parts():
    r = run(*[op(k, f"N{k}", f"N{k + 1}", 500 - k) for k in range(5)]); assert [ids(p) for p in paths(r, "chain")] == [["T1", "T2", "T3", "T4", "T5"]]


def test_cut_route_is_never_medium():
    rows = [op(k, f"N{k}", f"N{k + 1}", 500 - k) for k in range(7)]; assert [(p.truncated, p.confidence) for p in paths(run(*rows), "chain")][0] == (True, "low")
    assert [(p.truncated, p.confidence) for p in paths(run(*rows[:5]), "chain")] == [(False, "medium")]


def test_chain_lower_bound_subtracts_the_other_money():
    """На B было 100, на C — 50 тысяч. Из 500, пришедших на C, от A обязаны быть 400, а дальше обязаны уйти 445: общих не меньше 400 + 445 − 500."""
    d = run(op(1, "A", "B", 500), op(2, "B", "C", 500), op(3, "C", "D", 495)); q = reconstruct(d.dataset, d.run_id, openings={"B": 100 * K, "C": 50 * K}); p, = [p for p in q.paths if p.kind == "chain"]
    a, b = (q.link[x] for x in p.link_ids); assert (a.flow_lower, b.flow_lower, p.flow_lower, p.flow_upper) == (400 * K, 445 * K, 345 * K, 495 * K)


def test_simultaneous_payments_enter_a_pattern_only_together():
    """Два из трёх одновременных платежей дали бы 98 %, но выбрать их по файлу нельзя."""
    rows = [op(1, "A", "M", 300), op(2, "M", "B", 150), op(2, "M", "C", 145), op(2, "M", "D", 200)]
    assert run(*rows).flow.paths == () and [ids(p) for p in run(*rows[:3]).flow.paths] == [["T1", "T2", "T3"]]


def test_usual_payment_is_an_earlier_one_not_a_part_of_the_path():
    p, = run(op(1, "A", "M", 300), op(2, "M", "B", 150), op(3, "M", "B", 145)).flow.paths; assert "usual_payment" not in {e["type"] for e in p.explanations}


# --- FR-2: три временные характеристики набора
def test_three_times_of_a_set():
    """Сбор 20 часов, вывод через час: полная длительность 21 ч, окно 1 ч, среднее 200·21 + 300·1 = 4500 / 500 = 9 ч."""
    r = run(op(0, "A", "M", 200), op(20, "B", "M", 300), op(21, "M", "C", 490)); p, = paths(r, "merge"); t = p.timing; q = t["compatibility"]
    assert (t["full_s"], t["sync_s"], t["weighted_s"], t["collect_s"], t["payout_s"]) == (21 * 3600, 3600, 9 * 3600, 20 * 3600, 0)
    assert q == pytest.approx(dict(full=2 ** -2.5, sync=1, weighted=2 ** -.5)) and p.strength == q["full"] and p.confidence == "low" and t["validated"] is False
    text = explain(r.flow, p.path_id); assert "характеристики расходятся: входы собирались 20 ч 0 мин" in text and "на риск не влияет" in text and "не доказывает сбор средств" in text
    s, = paths(run(op(0, "A", "M", 500), op(1, "M", "B", 200), op(21, "M", "C", 290)), "split"); assert s.timing["payout_s"] == 20 * 3600 and s.timing["weighted_s"] == pytest.approx((200 + 21 * 290) / 490 * 3600)


def test_timing_is_context_and_never_the_strength():
    """Вариант Б хранится отдельно: в C-02 он CONTEXT, а подставить его вместо силы контракт не даёт."""
    r = run(op(0, "A", "M", 200), op(20, "B", "M", 300), op(21, "M", "C", 490)); p, = paths(r, "merge"); got = {x.metric: x for x in r.flow.results if x.subject_type == "path"}
    assert set(got) == {"set_full_compatibility", "set_sync_compatibility", "set_weighted_compatibility"} and all(x.signal_family == "CONTEXT" and x.subject_id == p.path_id and "FR-2" in x.limitations[0] for x in got.values())
    with pytest.raises(ContractError, match="FR-2"): check("C-04", replace(p, strength=p.timing["compatibility"]["sync"]))
    with pytest.raises(ContractError, match="timing"): check("C-04", replace(p, timing=None))


def test_timing_parts_add_up_on_random_networks():
    g, seen = random.Random(31), 0
    for _ in range(80):
        for p in run(*network(g, 20)).flow.paths:
            if p.kind in ("split", "merge", "many_to_many"):
                t = p.timing; seen += 1; assert t["collect_s"] + t["sync_s"] + t["payout_s"] == pytest.approx(t["full_s"]) == pytest.approx(p.duration_s)
                assert t["sync_s"] <= t["weighted_s"] <= t["full_s"] and t["compatibility"]["sync"] >= t["compatibility"]["weighted"] >= t["compatibility"]["full"] == p.strength
            else: assert p.timing is None
    assert seen > 50


def test_timing_on_the_official_file():
    f = analyze_bytes(official_bytes()).flow; q = {p.steps[0]["txn_id"]: tuple(round(v, 2) for v in p.timing["compatibility"].values()) for p in f.paths if p.timing}
    assert {k: q[k] for k in ("T000274", "T000659", "T000617", "T000942", "T000803")} == {"T000274": (.06, 1, .32), "T000659": (.06, 1, .36), "T000617": (.1, .91, .36), "T000942": (.06, .76, .24), "T000803": (1, 1, 1)}
