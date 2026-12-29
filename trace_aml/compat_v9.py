"""Режим совместимости с редакцией 9. trace_v9 только вызывается, его код и правила не меняются.

to_v9()          канонические операции -> Dataset старого ядра
assess_v9()      баллы старого ядра в виде C-05 с проверкой зависимости от порядка одновременных операций
compare()        старый путь (CSV -> trace_v9) против нового (CSV -> M01 -> M02 -> trace_v9)

MD-02. Старое ядро упорядочивает операции одной секунды по ID. Здесь оно запускается на разных порядках таких операций.
Если балл меняется, он не назначается: score пуст, а lower и upper показывают найденный разброс.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import permutations, product
from math import factorial, prod

from trace_v9 import engine as v9
from trace_v9.io import DataError, Dataset, load_bytes

from .contracts import RiskAssessment, Transaction, check
from .identity import hash_json
from .m02_normalization import CanonicalDataset
from .pipeline import RunResult

APPROVED_SHA256 = "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"      # файл, для которого утверждён results.csv
SLICES = {"retro": "retro", "moment": "as_of"}
LEVEL = {russian: name for name, russian in v9.LEVELS.items()}
FULL_ORDER = 24                                      # столько порядков и меньше перебираются полностью


def _money(minor: int) -> str:
    whole, part = divmod(minor, 100)
    return f"{whole}.{part:02d}" if part else str(whole)


def to_v9(ds: CanonicalDataset, ids: dict[str, str] | None = None) -> Dataset:
    """Восемь строковых колонок в порядке исходного файла. Неизвестный возраст — пустая строка."""
    rows = []
    for t in sorted(ds.transactions, key=lambda t: t.source_line):
        age = "" if t.sender_age_days is None else t.raw["sender_account_age_days"].strip(" ")
        rows.append(dict(transaction_id=ids[t.transaction_id] if ids else t.transaction_id, timestamp=t.ts_local, sender_account=t.sender_account_id, receiver_account=t.receiver_account_id,
                         amount=_money(t.amount_minor), channel=t.channel or "", city=t.city or "", sender_account_age_days=age))
    return Dataset(tuple(rows), ds.sha256, ())


def _linked(ds: CanonicalDataset) -> tuple[list[list[Transaction]], bool]:
    """Наборы связанных операций с одной отметкой времени. Второе значение: есть ли пересечения, которые старое ядро всё равно упорядочит."""
    found, blurred = [], False
    for group in ds.groups:
        if len(group) < 2: continue
        parent = {t.transaction_id: t.transaction_id for t in group}

        def top(i):
            while parent[i] != i: i = parent[i]
            return i
        by_account = {}
        for t in group:
            if t.sender_account_id == t.receiver_account_id: continue
            for a in (t.sender_account_id, t.receiver_account_id): parent[top(t.transaction_id)] = top(by_account.setdefault(a, t.transaction_id))
        sets = defaultdict(list)
        for t in group: sets[top(t.transaction_id)].append(t)
        for s in sets.values():
            if len(s) < 2: continue
            blurred |= len({t.ts_local for t in s}) > 1
            found.append(s)
    return found, blurred


def _orders(sizes: list[int]) -> tuple[list[tuple], bool]:
    """Порядки внутри каждого набора: все сочетания, если их не больше FULL_ORDER, иначе повороты и развороты."""
    if prod(factorial(min(n, 20)) for n in sizes) <= FULL_ORDER:
        return list(product(*(permutations(range(n)) for n in sizes))), True
    turns = [tuple(tuple((k + s) % n for k in range(n)) for n in sizes) for s in range(min(max(sizes), FULL_ORDER // 2))]
    return turns + [tuple(o[::-1] for o in t) for t in turns], False


def _same(t: Transaction):
    """Операции с одинаковым ключом различаются только ID и местом в файле."""
    return (t.ts_local, t.ts_precision, t.sender_account_id, t.receiver_account_id, t.amount_minor, t.channel, t.city, t.sender_age_days)


def order_ranges(ds: CanonicalDataset, base: dict[str, dict[str, float]]) -> tuple[dict, str, int]:
    """Разброс баллов при разных порядках одновременных операций: ({срез: {ID: (от, до)}}, полнота, число порядков)."""
    ranges = {cut: {i: (v, v) for i, v in scores.items()} for cut, scores in base.items()}
    sets, blurred = _linked(ds)
    if not sets: return ranges, "not_needed", 0
    place = {t.transaction_id: k for k, t in enumerate(ds.transactions)}               # порядок M02 задан данными, не ID
    orders, complete = _orders([len(s) for s in sets])
    for order in orders:
        rank = dict(place)
        for s, turn in zip(sets, order):
            slots = sorted(place[t.transaction_id] for t in s)
            for slot, k in zip(slots, turn): rank[s[k].transaction_id] = slot
        ids = {i: f"T{k:09d}" for i, k in rank.items()}; back = {v: k for k, v in ids.items()}
        table = v9.analyze(to_v9(ds, ids)).transactions
        for cut in ranges:
            for i, value in zip(table.transaction_id, table[cut]):
                low, high = ranges[cut][back[i]]; ranges[cut][back[i]] = (min(low, float(value)), max(high, float(value)))
    twins = defaultdict(list)                                                             # неотличимые операции получают один разброс
    for s in sets:
        for t in s: twins[_same(t)].append(t.transaction_id)
    for cut in ranges:
        for group in twins.values():
            both = (min(ranges[cut][i][0] for i in group), max(ranges[cut][i][1] for i in group))
            for i in group: ranges[cut][i] = both
    return ranges, "complete" if complete and not blurred else "partial", len(orders)


@dataclass(frozen=True)
class V9Assessment:
    assessments: tuple[RiskAssessment, ...]
    order_check: str                                  # not_needed, complete, partial
    orders_tried: int
    raw_scores: dict                                  # {срез: {ID: балл}} старого ядра без вмешательства

    def get(self, transaction_id: str, time_slice: str = "retro") -> RiskAssessment:
        return next(a for a in self.assessments if a.subject_id == transaction_id and a.time_slice == time_slice)


def assess_v9(run: RunResult) -> V9Assessment:
    """Баллы старого ядра на данных нового слоя. Качество данных в балл не входит."""
    if not run.accepted: raise ValueError("Файл отклонён проверкой M01, расчёт невозможен.")
    ds, result = run.dataset, v9.analyze(to_v9(run.dataset))
    table = result.transactions
    base = {cut: dict(zip(table.transaction_id, map(float, table[cut]))) for cut in SLICES}
    ranges, checked, tried = order_ranges(ds, base)
    flags = ("проверены не все порядки одновременных операций: разброс может быть шире",) if checked == "partial" else ()
    out = []
    for cut, time_slice in SLICES.items():
        levels = {i: LEVEL[name] for i, name in zip(table.transaction_id, table[f"{cut}_level"])}; why = dict(zip(table.transaction_id, table[f"{cut}_reason"]))
        for t in ds.transactions:
            i = t.transaction_id; low, high = ranges[cut][i]; fixed = high - low < 1e-9
            reasons = ({"formula_id": "V9", "text": why[i], "source_transaction_ids": (i,)},) if fixed else ({"formula_id": "MD-02", "text": "балл зависит от порядка одновременных операций, а порядок в данных не указан", "source_transaction_ids": (i,)},)
            out.append(check("C-05", RiskAssessment(
                "asm_" + hash_json([run.run_id, v9.VERSION, time_slice, i])[:16], run.run_id, "v9", time_slice, "transaction", i, base[cut][i] if fixed else None, levels[i] if fixed else "not_assessed",
                {}, low, high, reasons, (), flags, "sufficient" if fixed else "insufficient", fixed and cut == "retro" and ds.sha256 == APPROVED_SHA256)))
    return V9Assessment(tuple(out), checked, tried, base)


def compare(raw: bytes, run: RunResult) -> dict:
    """Сравнить два пути на одном файле. Различия не исправляются, а перечисляются."""
    try:
        old = v9.analyze(load_bytes(raw)); refusal = None
    except DataError as e:
        old, refusal = None, e.problems
    out = dict(run_id=run.run_id, engine=v9.VERSION, old_accepts=old is not None, new_accepts=run.accepted, old_refusal=refusal)
    if old is None or not run.accepted:
        return {**out, "same_decision": out["old_accepts"] == out["new_accepts"], "scores_compared": 0, "score_differences": [], "facts_differences": []}
    new = assess_v9(run); a = old.transactions.set_index("transaction_id"); differences = []
    for cut in SLICES:
        for i, value in new.raw_scores[cut].items():
            if abs(value - float(a.at[i, cut])) > 1e-9: differences.append(dict(transaction_id=i, slice=cut, old=float(a.at[i, cut]), new=value))
    ds, facts = run.dataset, []
    for account in ds.accounts:                        # потоки каждого счёта посчитаны двумя независимыми программами
        row = old.accounts.loc[account]
        for column, value in (("out_count", len(ds.outgoing(account))), ("in_count", len(ds.incoming(account)))):
            if int(row[column]) != value: facts.append(dict(account_id=account, fact=column, old=int(row[column]), new=value))
    undecided = [dict(transaction_id=x.subject_id, slice=x.time_slice, lower=x.lower, upper=x.upper, old=new.raw_scores["retro" if x.time_slice == "retro" else "moment"][x.subject_id]) for x in new.assessments if x.score is None]
    return {**out, "same_decision": True, "scores_compared": 2 * len(ds.transactions), "score_differences": differences, "facts_compared": 2 * len(ds.accounts), "facts_differences": facts,
            "order_check": new.order_check, "orders_tried": new.orders_tried, "undecided_by_order": undecided}
