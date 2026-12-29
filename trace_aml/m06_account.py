"""M06. Облик счёта: C-01 -> C-03. ANALYTICAL_MODULE_SPEC, раздел 5.

Облик описывает, что для счёта обычно. Риска он не измеряет и баллов не ставит.
Без cut — весь файл (retro). С cut — только операции, которые закончились не позже этого времени (as_of).
Показатель без данных равен None, причина записана в missing.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from math import log10
from statistics import median

from .contracts import AccountProfile, Transaction, check
from .flow_ledger import Entry, Ledger
from .identity import hash_json
from .m02_normalization import EPOCH, MICROSECOND, CanonicalDataset, span
from .m05_transaction import DAY, HOUR, Transactions, history_status, ramp, spread
from . import m07_behavior as m07

MODULE, VERSION = "M06", "1.1.0"
PARAMS = dict(min_history=3, usable_history=10, new_full_days=31, new_zero_days=60, half_counterparties=3, half_operations=5, after_gap_hours=24)
LATER = {"roles": "роли считает M08: run.network.of(счёт)", "neighbors_1": "соседей считает M08: run.network.reach(счёт)", "scheme_ids": "схемы строит M10, модуль не реализован",
         "risk_v9_as_of": "балл редакции 9 здесь не рассчитывается: он в C-05 адаптера", "risk_v9_retro": "балл редакции 9 здесь не рассчитывается: он в C-05 адаптера", "case_ids": "дела ведёт M13, модуль не реализован", "decisions": "решения ведёт M13, модуль не реализован"}
NOT_RISK = "Облик описывает обычное поведение и не является оценкой риска."
ZONE = "Часовой пояс не указан: доля ночных операций условна."


def night(t: int) -> float:
    """Правило редакции 9: ночь с 0 до 5 часов, плавные края 23–24 и 5–7."""
    h = t % DAY / HOUR
    return h - 23 if h >= 23 else 1.0 if h <= 5 else max(0.0, (7 - h) / 2)


def concentration(sums: dict[str, int]) -> float | None:
    """F-AI-02. HHI по суммам: 1 — один контрагент, 1/k — k равных."""
    total = sum(sums.values())
    return sum(v * v for v in sums.values()) / (total * total) if total else None


def through(came: int, went: int) -> float | None:
    """F-AI-01. Проходимость: меньшая сторона к большей."""
    return min(came, went) / max(came, went) if came and went else None


def overlap(a: set, b: set) -> float:
    """F-AI-05. Доля общих контрагентов."""
    return len(a & b) / len(a | b)


def holding(ins: list[tuple[int, int, int]], outs: list[tuple[int, int]], opening: int, last: bool) -> tuple[float | None, int]:
    """Сколько часов деньги лежат на счёте по FIFO или LIFO (last): медиана по тенге и сумма, для которой источник виден.

    ins — (начало, конец промежутка, сумма), outs — (время, сумма). Сначала расход, потом приход того же времени: порядок неизвестен, и такая пара не связывается."""
    pool = deque([[None, opening]] if opening else []); found = Counter()
    joined = defaultdict(lambda: [0, Counter()])
    for t, a in outs: joined[t][0] += a
    for start, end, a in ins: joined[end][1][start] += a
    for t in sorted(joined):
        out, came = joined[t]
        while out and pool:
            lot = pool[-1 if last else 0]; part = min(out, lot[1]); out -= part; lot[1] -= part
            if lot[0] is not None: found[t - lot[0]] += part
            if not lot[1]: pool.pop() if last else pool.popleft()
        pool.extend([start, a] for start, a in sorted(came.items()))
    total = sum(found.values()); run = 0
    for hold in sorted(found):
        run += found[hold]
        if 2 * run >= total: return hold / HOUR, total
    return None, 0


@dataclass(frozen=True)
class Accounts:
    """Результат M06: облик каждого счёта за весь файл и облик на любой момент по запросу."""
    dataset: CanonicalDataset
    run_id: str
    transactions: Transactions
    profiles: dict[str, AccountProfile]
    conf: dict
    edges: tuple[int, int]                            # начало первой и последней операции файла

    def before(self, transaction_id: str, account: str | None = None) -> AccountProfile:
        """Облик счёта (по умолчанию отправителя) перед операцией, без неё самой и всего более позднего."""
        x = self.dataset.by_id[transaction_id]
        return build(self.dataset, self.run_id, account or x.sender_account_id, self.transactions, self.conf, self.edges, span(x)[0], x.ts_local)

    def summary(self) -> dict:
        v = self.profiles.values(); fields = ("pass_through", "median_hold_h", "dormancy_ratio", "counterparty_overlap", "activity_change", "age_days")
        return dict(accounts=len(self.profiles), history_out=dict(sorted(Counter(p.history_status for p in v).items())), history_in=dict(sorted(Counter(p.history_status_in for p in v).items())), available={k: sum(getattr(p, k) is not None for p in v) for k in fields})


def build(ds: CanonicalDataset, run_id: str, account: str, tx: Transactions, c: dict, edges: tuple[int, int], cut: int | None = None, cut_ts: str | None = None) -> AccountProfile:
    known = lambda ops: [t for t in ops if cut is None or span(t)[1] <= cut]
    went, came = known(ds.outgoing(account)), known(ds.incoming(account)); at = {t.transaction_id: span(t)[0] for t in went + came}
    time = lambda t: at[t.transaction_id]
    missing = dict(LATER); order = lambda ops: sorted(ops, key=lambda t: (time(t), t.sender_account_id, t.receiver_account_id, t.amount_minor, t.transaction_id))
    went, came = order(went), order(came); times = sorted(map(time, went))

    def need(name, value, reason):
        if value is None: missing[name] = reason
        return value
    paid, got = Counter(), Counter()
    for t in went: paid[t.receiver_account_id] += t.amount_minor
    for t in came: got[t.sender_account_id] += t.amount_minor
    sum_in, sum_out = sum(got.values()), sum(paid.values()); no_out, no_in = "исходящих операций нет", "поступлений нет"
    logs = sorted(log10(t.amount_minor) for t in went); few = f"мало истории: исходящих {len(went)}, нужно не меньше {c['min_history']}"
    gaps = [b - a for a, b in zip(times, times[1:])]
    facts = [tx.facts[t.transaction_id] for t in went]
    # возраст: дата открытия — медиана по строкам среза, как в редакции 9
    aged = sorted(time(t) - t.sender_age_days * DAY for t in went if t.sender_age_days is not None)
    first, final = edges if cut is None else (edges[0], cut)
    age = need("age_days", (final - aged[len(aged) // 2]) / DAY if aged else None, "возраст указан только у отправителей, известных операций нет")
    new = need("newness", None if age is None else ramp(age, c["new_zero_days"], c["new_full_days"]), "возраст неизвестен")
    # удержание денег
    books = Ledger([Entry(t.transaction_id, *span(t), t.amount_minor) for t in came], [Entry(t.transaction_id, *span(t), t.amount_minor) for t in went])
    ins, outs = [(*span(t), t.amount_minor) for t in came], [(time(t), t.amount_minor) for t in went]
    hold = None
    if ins and outs:
        (f, fs), (l, ls) = (holding(ins, outs, books.need_strict, last) for last in (False, True))
        if f is not None and l is not None: hold = dict(fifo=f, lifo=l, fifo_seen_share=fs / sum_out, lifo_seen_share=ls / sum_out)
    need("median_hold_h", hold, "нет расхода после поступления" if ins and outs else "нужны и поступления, и расходы")
    # перерыв
    longest = max((f for f in facts if f["gap_ratio"].value is not None), key=lambda f: (f["gap_ratio"].value, f["gap_days"].value, -at[f.transaction_id]), default=None)
    same = [f for f in facts if longest and span(ds.by_id[f.transaction_id])[0] == at[longest.transaction_id] and f["gap_ratio"].value == longest["gap_ratio"].value]
    awake = None
    if longest:
        start = at[longest.transaction_id]; awake = sum(t.amount_minor for t in went if start <= time(t) <= start + c["after_gap_hours"] * HOUR)
    need("dormancy_ratio", longest, "нужны операция и не меньше трёх прошлых перерывов; что было до начала файла, неизвестно")
    # половины наблюдаемого периода: в as_of середина считается до cut, а не до конца файла
    middle = (first + final) / 2; halves = [[t for t in went + came if (time(t) <= middle) == early] for early in (True, False)]
    people = [{t.receiver_account_id if t.sender_account_id == account else t.sender_account_id for t in h} for h in halves]
    common = need("counterparty_overlap", overlap(*people) if min(map(len, people)) >= c["half_counterparties"] else None, f"контрагентов в половинах периода {len(people[0])} и {len(people[1])}, нужно не меньше {c['half_counterparties']} в каждой")
    spent = [[t.amount_minor for t in h if t.sender_account_id == account] for h in halves]
    change = need("activity_change", log10(sum(spent[1]) / sum(spent[0])) if min(map(len, spent)) >= c["half_operations"] else None, f"исходящих в половинах периода {len(spent[0])} и {len(spent[1])}, нужно не меньше {c['half_operations']} в каждой")
    moved = m07.change(went, c["behavior"])                              # F-BI-03: та же функция в обоих срезах, в as_of — только прошлое
    stamp = lambda t: (EPOCH + t * MICROSECOND).isoformat(sep=" ")
    status = history_status(len(went), c["min_history"], c["usable_history"]); limits = [NOT_RISK, ZONE]
    if status != "usable": limits.append(f"Исходящих операций {len(went)}: для устойчивых выводов нужно не меньше {c['usable_history']}.")
    if books.need_min: limits.append("Расходы больше видимых поступлений: часть денег пришла до начала файла или не попала в него.")
    if len(same) > 1: limits.append(f"После наибольшего перерыва одновременно прошло операций: {len(same)}. Какая первая, неизвестно, поэтому операция не названа.")
    if hold and hold["fifo"] != hold["lifo"]: limits.append("Срок удержания зависит от учётной модели: показаны FIFO и LIFO, ни одна не выбрана.")
    return check("C-03", AccountProfile(
        "acc_" + hash_json([run_id, account, cut_ts])[:16], ds.dataset_id, run_id, account, "retro" if cut is None else "as_of", cut_ts, stamp(first), stamp(final),
        age, need("age_source", "sender_account_age_days" if aged else None, "возраст неизвестен"), new,
        len(came), len(went), sum_in, sum_out, need("median_in", median(t.amount_minor for t in came) if came else None, no_in), need("median_out", median(t.amount_minor for t in went) if went else None, no_out),
        need("mad_log_out", spread(logs, median(logs)) if len(logs) >= c["min_history"] else None, few),
        len({t // DAY for t in times}), need("median_gap_h", median(gaps) / HOUR if gaps else None, "нужны две исходящие операции"), need("max_gap_h", max(gaps) / HOUR if gaps else None, "нужны две исходящие операции"),
        need("night_share", sum(sorted(map(night, times))) / len(times) if times else None, no_out), need("last_seen", stamp(max(at.values())) if at else None, "операций нет"),
        len(got), len(paid), need("new_payees_share", sum(not f["payee_payments_before"].value for f in facts) / len(facts) if facts else None, no_out), sum(v > 1 for v in Counter(t.receiver_account_id for t in went).values()),
        need("hhi_in", concentration(got), no_in), need("hhi_out", concentration(paid), no_out),
        need("pass_through", through(sum_in, sum_out), "неприменимо: нужны и поступления, и расходы"), hold, books.need_min,
        longest["gap_ratio"].value if longest else None, longest.transaction_id if len(same) == 1 else None, awake, common, change,
        need("change_point_ts", moved.start_ts, moved.reason), None, None, None, None, None, None, None,
        status, history_status(len(came), c["min_history"], c["usable_history"]), missing, tuple(limits), tuple(t.transaction_id for t in order(went + came)), dict(module_id=MODULE, version=VERSION, formula_ids=["F-AI-01", "F-AI-02", "F-AI-04", "F-AI-05", "F-BI-03", "F-BI-04"])))


def profile(ds: CanonicalDataset, run_id: str, tx: Transactions, params: dict | None = None, behavior: dict | None = None) -> Accounts:
    conf = {**PARAMS, **(params or {}), "behavior": {**m07.PARAMS, **(behavior or {})}}
    edges = min(span(t)[0] for t in ds.groups[0]), max(span(t)[0] for t in ds.groups[-1])
    return Accounts(ds, run_id, tx, {a: build(ds, run_id, a, tx, conf, edges) for a in ds.accounts}, conf, edges)
