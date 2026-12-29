"""M08: связи, роли, круги и группы схем. Ответы записаны до запуска. Случаи вымышленные, кроме помеченных «официальный файл»."""
import random

import pytest

from official_file import official_bytes
from test_m05_transaction import run
from test_m09_flow import op
from trace_aml import analyze_bytes
from trace_aml import m08_network as m08
from trace_aml.contracts import check_all
from trace_aml.network_text import account


@pytest.fixture(scope="module")
def official(): return analyze_bytes(official_bytes())


def roles(r, a=None): return sorted((x.role, x.account_id) for x in r.network.roles if x.status == "observed" and a in (None, x.account_id))
def one(r, role, a): x, = [x for x in r.network.roles if (x.role, x.account_id, x.status) == (role, a, "observed")]; return x


PASS = [op(0, "S", "M", 300), op(2, "M", "T", 294)]
GATHER = [op(k, f"P{k}", "C", 100) for k in range(4)] + [op(6, "C", "Z", 390)]
SPREAD = [op(0, "S", "D", 400)] + [op(1 + k, "D", f"R{k}", 95) for k in range(4)]


# --- роли
def test_transit_is_one_passage():
    x = one(run(*PASS), "transit", "M")
    assert (x.in_ids, x.out_ids, x.payers, x.payees, x.numbers["share"], x.numbers["hours"]) == (("T1",), ("T2",), ("S",), ("T",), .98, 2) and roles(run(*PASS)) == [("transit", "M")]


def test_collector_and_distributor():
    x, y = one(run(*GATHER), "collector", "C"), one(run(*SPREAD), "distributor", "D")
    assert (len(x.payers), x.payees, x.numbers["share"]) == (4, ("Z",), .975) and (y.payers, len(y.payees), y.numbers["share"]) == (("S",), 4, .95)
    assert roles(run(*GATHER)) == [("collector", "C")] and roles(run(*SPREAD)) == [("distributor", "D")]


def test_intermediary_needs_two_separate_passages_between_different_people():
    twice = [*PASS, op(100, "K", "M", 200), op(101, "M", "L", 196)]; assert roles(run(*twice)) == [("intermediary", "M"), ("transit", "M"), ("transit", "M")]
    x = one(run(*twice), "intermediary", "M"); assert x.derived_from and x.numbers["passages"] == 2 and "не новое основание" in x.basis_note
    same = [*PASS, op(100, "S", "M", 300), op(102, "M", "T", 294)]; assert ("intermediary", "M") not in roles(run(*same))      # одна и та же пара снова: повторяющийся платёж, а не разные клиенты


def test_nobody_gets_a_role_without_grounds():
    assert roles(run(op(0, "S", "M", 300), op(30, "M", "T", 294))) == []                   # через 30 часов
    assert roles(run(op(0, "S", "M", 300), op(2, "M", "T", 150))) == []                    # ушла половина
    assert roles(run(op(0, "S", "M", 300), op(2, "M", "T", 500))) == []                    # ушло больше, чем пришло
    assert roles(run(op(2, "S", "M", 300), op(0, "M", "T", 294))) == []                    # выход раньше входа
    assert roles(run(op(0, "S", "M", 300), op(2, "M", "S", 294))) == []                    # деньги вернулись плательщику: это взаимная связь
    assert roles(run(op(0, "S", "C", 100), op(1, "S", "C", 100), op(2, "S", "C", 100), op(3, "C", "Z", 290))) == []       # один плательщик трижды — не сбор


def test_same_second_gives_a_refusal_and_not_a_role():
    r = run(op(0, "S", "M", 300), op(0, "M", "T", 294)); x, = r.network.roles; assert (x.role, x.status) == ("transit", "refused") and "порядок" in x.reason


def test_one_operation_supports_one_episode_of_an_account():
    """Сбор — это не ещё и четыре транзита; общий выход двум входам не засчитывается дважды."""
    r = run(op(0, "S", "M", 300), op(1, "K", "M", 300), op(2, "M", "T", 294)); x = one(r, "transit", "M"); assert x.in_ids == ("T2",) and x.rivals == ("T1",) and "может" in x.basis_note
    for rows in (GATHER, SPREAD, PASS):
        used = [i for x in run(*rows).network.roles if not x.derived_from for i in x.in_ids + x.out_ids]; assert len(used) == len(set(used))


def test_large_node_is_a_description():
    rows = [op(k, f"P{k}", "SHOP", 5 + k) for k in range(20)]; x = one(run(*rows), "hub", "SHOP"); assert x.numbers["counterparties"] == 20 and any("магазин" in t for t in x.alternatives)
    assert roles(run(*rows[:-1])) == []


def test_every_role_shows_all_required_parts(official):
    for x in official.network.roles:
        assert x.role in m08.RULES and x.in_ids + x.out_ids and x.time_from <= x.time_to and x.numbers and x.rule and x.alternatives and x.limitations and x.account_id not in (*x.payers, *x.payees)
        assert x.possible and x.status in ("observed", "refused") and (x.reason != "") == (x.status == "refused")
        text = account(official.network, x.account_id).lower(); assert not any(w in text for w in ("преступ", "отмыв", "мошен", "владелец счёта", "confirmed", "дроп"))


def test_role_on_operations_of_a_finding_is_not_a_second_argument(official):
    x = next(x for x in official.network.roles if "T000380" in x.out_ids and x.role == "transit"); assert x.same_as and "не новое основание" in x.basis_note and set(x.same_as) <= set(official.scenarios.by_id)


# --- связи и круги
def test_reach_respects_time():
    """F-NI-01: A→B в 10:00, B→C в 09:00. Обычный граф говорит «C через два шага», временной — нет."""
    late = run(op(10, "A", "B", 100), op(9, "B", "C", 100)); good = run(op(9, "A", "B", 100), op(10, "B", "C", 100)); far = run(op(0, "A", "B", 100), op(80, "B", "C", 100))
    two = lambda r: [(s.account_id, s.via, s.operations) for s in r.network.reach("A", "out").steps if s.depth == 2]
    assert two(late) == [] == two(far) and two(good) == [("C", "B", (("T1", "T2"),))] and [s.account_id for s in late.network.reach("A", "out").steps] == ["B"]
    assert [(s.account_id, s.depth) for s in good.network.reach("C", "in").steps] == [("B", 1), ("A", 2)]


def test_reach_is_cut_openly():
    rows = [op(0, "A", "H", 100)] + [op(1 + k / 10, "H", f"R{k:02d}", 1) for k in range(60)]; x = run(*rows).network.reach("A", "out"); assert x.truncated and x.found > len([s for s in x.steps if s.depth == 2]) == 50


def test_there_and_back_is_mutual_and_not_a_circle():
    r = run(op(0, "A", "B", 200), op(5, "B", "A", 196), op(50, "A", "B", 200), op(55, "B", "A", 196)); m, = r.network.mutual
    assert m.accounts == ("A", "B") and (m.there, m.back) == (("T1", "T3"), ("T2", "T4")) and r.network.cycles == ()


RING = [op(0, "A", "B", 300), op(2, "B", "C", 295), op(4, "C", "A", 290)]


def test_circle_and_its_repeat():
    r = run(*RING); x, = r.network.cycles; assert x.accounts == ("A", "B", "C") and x.episodes == (("T1", "T2", "T3"),)
    again = [dict(t) for t in (op(200, "A", "B", 300), op(202, "B", "C", 295), op(204, "C", "A", 290))]; x, = run(*RING, *again).network.cycles; assert len(x.episodes) == 2 and "повтор" in x.note
    assert run(*RING, op(2.5, "B", "C", 295)).network.cycles[0].accounts == ("A", "B", "C") and len(run(*RING, op(2.5, "B", "C", 295)).network.cycles) == 1        # лишний платёж той же пары второго круга не создаёт
    assert run(op(4, "A", "B", 300), op(2, "B", "C", 295), op(0, "C", "A", 290)).network.cycles == ()                                                        # стрелки замкнуты, но время идёт назад


# --- группы схем
def test_groups_need_a_common_key_account():
    """F-NI-02. Общий ключевой счёт объединяет, просто общий счёт — только «возможно связано», ничего общего — раздельно."""
    a, b, c = m08.Scheme("a", frozenset("SMT"), frozenset("M"), ("1",)), m08.Scheme("b", frozenset("KML"), frozenset("M"), ("2",)), m08.Scheme("c", frozenset("QRT"), frozenset("R"), ("3",))
    d = m08.Scheme("d", frozenset("XYZ"), frozenset("Y"), ("4",)); g = m08.group([d, c, b, a]); assert [x.schemes for x in g] == [("a", "b"), ("c",), ("d",)] and g[0].shared == ("M",) and g[0].maybe == (("c", ("T",)),) and g[2].maybe == ()


def test_independent_schemes_are_not_joined_through_a_shop():
    """Две независимые пересылки заканчиваются в одном магазине."""
    rows = [op(0, "S1", "M1", 300), op(1, "M1", "SHOP", 294), op(50, "S2", "M2", 300), op(51, "M2", "SHOP", 294)]; g = run(*rows).network.groups
    assert len(g) == 2 and all(x.maybe and x.maybe[0][1] == ("SHOP",) and x.shared == () for x in g)


def test_common_node_of_two_schemes_is_found():
    rows = [*PASS, op(100, "K", "M", 200), op(101, "M", "L", 196)]; g, = run(*rows).network.groups; assert g.shared == ("M",) and len(g.schemes) >= 2


def test_groups_of_edition_nine():
    """Официальный файл, раздел 7.1: 17 схем → 10 групп по любому общему счёту (5, 3, 2 и семь одиночных) и 16 — по ключевому."""
    from trace_v9.engine import analyze_bytes as edition9
    r = edition9(official_bytes()); at = r.transactions.set_index("transaction_id"); s = []
    for x in r.schemes.itertuples():
        t = at.loc[list(x.operations)]; every = frozenset(t.sender_account) | frozenset(t.receiver_account); s.append(m08.Scheme(x.scheme_id, every, m08.key_accounts(zip(t.sender_account, t.receiver_account)), tuple(x.operations)))
    any_ = m08.group([m08.Scheme(x.id, x.accounts, x.accounts, x.transaction_ids) for x in s]); assert len(s) == 17 and sorted((len(g.schemes) for g in any_), reverse=True) == [5, 3, 2] + [1] * 7
    ops = [i for x in s for i in x.transaction_ids]; assert len(ops) == len(set(ops)) and len(m08.group(s)) >= 15


# --- порядок строк, прошлое, числа
def test_rows_order_and_ids_change_nothing():
    rows = [*PASS, *[op(20 + k, f"P{k}", "C", 100) for k in range(4)], op(26, "C", "Z", 390), *[op(100 + t, a, b, v) for t, a, b, v in ((0, "A", "B", 300), (2, "B", "E", 295), (4, "E", "A", 290))]]; g = random.Random(5)
    def look(r):
        k = lambda ids: tuple((r.dataset.by_id[i].ts_local, r.dataset.by_id[i].sender_account_id) for i in ids)
        return sorted((x.role, x.account_id, x.status, k(x.in_ids), k(x.out_ids), repr(x.numbers)) for x in r.network.roles), [(x.accounts, tuple(map(k, x.episodes))) for x in r.network.cycles], sorted((x.accounts, x.shared) for x in r.network.groups)
    want = look(run(*rows))
    for _ in range(4): g.shuffle(rows); assert look(run(*rows)) == want


def test_past_does_not_see_the_future():
    rows = [*PASS, op(100, "K", "M", 200), op(101, "M", "L", 196), op(200, "Q", "W", 1)]; full = run(*rows)
    see = lambda n: sorted((x.role, x.account_id, x.in_ids, x.out_ids) for x in n.roles)
    for k in range(2, 6):
        a, b = full.network.before(f"T{k}"), run(*rows[:k]).network.before(f"T{k}"); assert see(a) == see(b) and a.time_slice == "as_of" and a.cut_ts == full.dataset.by_id[f"T{k}"].ts_local and [g.accounts for g in a.groups] == [g.accounts for g in b.groups]
    assert see(full.network.before("T4")) == [("transit", "M", ("T1",), ("T2",))]


def test_official_file(official):
    """Официальный файл: два известных кольца — T000367 и T000755; роли не превращаются в баллы."""
    n = official.network; assert {e[0] for c in n.cycles for e in c.episodes} >= {"T000367", "T000755"} and sum("ACC0144" in c.accounts for c in n.cycles) == 1
    v = [x for a in official.dataset.accounts for x in n.records(a)]; check_all("C-02", v); assert v and {x.signal_family for x in v} == {"CONTEXT"} and len({x.result_id for x in v}) == len(v)
    assert "CONFIRMED" not in repr(n.data())


def test_network_changes_nothing_in_scenarios(official):
    other = analyze_bytes(official_bytes(), params={"M08": {"payers": 2, "hub_degree": 5}}); key = lambda r: [(f.code, f.verdict, f.time_slice, tuple(s["txn_id"] for s in f.steps)) for f in r.scenarios.by_id.values()]
    assert key(other) == key(official) and len(other.network.roles) != len(official.network.roles)
