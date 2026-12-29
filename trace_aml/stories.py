"""Истории: находки M10 об одних и тех же операциях показываются вместе и считаются одним сигналом. STEP-5_PLAN, раздел 4.

Находки не переписываются: у каждой остаются свои операции, промежуток времени и ID. Разные события не сливаются:
находка присоединяется только к ведущей, а не «через соседа», и только если общими стали больше половины операций меньшей из них.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .contracts import ScenarioFinding
from .identity import hash_json
from .m02_normalization import CanonicalDataset, span
from .scenario_catalog import CATALOG, ORDER


@dataclass(frozen=True)
class Story:
    story_id: str
    lead_id: str
    finding_ids: tuple[str, ...]                      # каждую можно открыть отдельно
    parts: tuple[dict, ...]                           # код, исход, свой промежуток и свои операции каждой находки
    transaction_ids: tuple[str, ...]                  # каждая операция один раз
    account_ids: tuple[str, ...]
    time_from: str
    time_to: str
    entered_minor: int                                # операции, которые точно не продолжают другую операцию истории
    entered_upper: int                                # вместе с теми, чей порядок неизвестен
    turnover_minor: int                               # сумма всех операций; это не сумма схемы
    fact_keys: tuple[str, ...]                        # разные факты; один и тот же факт двух находок здесь один раз
    verdict: str                                      # исход ведущей находки, а не новая оценка
    strongest: str                                    # самый заметный исход среди находок: по нему истории стоят в списке
    related: tuple[str, ...]                          # истории с меньшим пересечением


@dataclass(frozen=True)
class Stories:
    items: tuple[Story, ...]
    totals: dict

    def of(self, finding_id: str) -> Story: return next(s for s in self.items if finding_id in s.finding_ids)


def core(x: ScenarioFinding) -> frozenset[str]:
    return frozenset(s["txn_id"] for s in x.steps if s["role"] != "начало истории")


def entered(ds: CanonicalDataset, ops) -> tuple[int, int]:
    """Деньги, вошедшие в историю. Операция — продолжение, если раньше неё в этой истории деньги пришли на счёт её отправителя."""
    came, low, high = defaultdict(list), 0, 0
    for i in ops: came[ds.by_id[i].receiver_account_id].append(i)
    for i in ops:
        t = ds.by_id[i]; a, b = span(t); before = [span(ds.by_id[j]) for j in came.get(t.sender_account_id, ()) if j != i]
        if any(e <= a for _, e in before): continue
        high += t.amount_minor
        if not any(s < b for s, _ in before): low += t.amount_minor
    return low, high


def build(ds: CanonicalDataset, findings: tuple[ScenarioFinding, ...], share: float = .5) -> Stories:
    number = {c: n for n, c in enumerate(CATALOG)}; sets = {x.finding_id: core(x) for x in findings}
    # первыми — охватившие больше операций, при равенстве по каталогу. СЦ-9 описывает счёт и операции других находок не забирает
    rank = lambda x: (x.subject_type == "account", -len(sets[x.finding_id]), number[x.code], x.time_from, x.time_to, x.account_ids, x.finding_id)
    groups, users = {}, defaultdict(set)
    for x in sorted(findings, key=rank):
        mine = sets[x.finding_id]; near = Counter(k for i in mine for k in users[i])
        fits = [(n, k) for k, n in near.items() if n > share * min(len(mine), len(sets[k]))] if x.subject_type != "account" else []
        lead = min(fits, key=lambda r: (-r[0], list(groups).index(r[1])))[1] if fits else x.finding_id
        groups.setdefault(lead, []).append(x)
        if lead == x.finding_id:
            for i in mine: users[i].add(lead)
    rows, holders = [], defaultdict(set)
    for lead, xs in groups.items():
        ops = {s["txn_id"] for x in xs for s in x.steps}; token = "sty_" + hash_json([xs[0].run_id, sorted(x.finding_id for x in xs)])[:16]; rows.append((token, lead, xs, ops))
        for i in ops: holders[i].add(token)
    out = []
    for token, lead, xs, ops in rows:
        order = sorted(ops, key=lambda i: (span(ds.by_id[i]), ds.by_id[i].sender_account_id, ds.by_id[i].receiver_account_id, ds.by_id[i].amount_minor, i)); low, high = entered(ds, order)
        facts = {f"{f['code']}:{hash_json(sorted(f['source_transaction_ids']))[:12]}" for x in xs for f in x.facts if f["counted"]}
        out.append(Story(token, lead, tuple(x.finding_id for x in xs), tuple(dict(finding_id=x.finding_id, code=x.code, verdict=x.verdict, time_from=x.time_from, time_to=x.time_to, transaction_ids=tuple(s["txn_id"] for s in x.steps), link_ids=x.link_ids, path_ids=x.path_ids) for x in xs),
                         tuple(order), tuple(sorted({a for x in xs for a in x.account_ids})), min(ds.by_id[i].ts_local for i in order), max(ds.by_id[i].ts_local for i in order), low, high, sum(ds.by_id[i].amount_minor for i in order),
                         tuple(sorted(facts)), xs[0].verdict, min((x.verdict for x in xs), key=ORDER.index), tuple(sorted({s for i in ops for s in holders[i]} - {token}))))
    out.sort(key=lambda s: (ORDER.index(s.strongest), -s.entered_minor, s.time_from, s.time_to, s.account_ids, s.story_id))
    every = {i for s in out for i in s.transaction_ids}
    totals = dict(findings=len(findings), stories=len(out), transactions=len(every), turnover_minor=sum(ds.by_id[i].amount_minor for i in every), mentions=sum(len(x.steps) for x in findings),
                  by_verdict={v: sum(s.strongest == v for s in out) for v in ORDER}, by_code={c: {v: n for v in ORDER if (n := sum(x.code == c and x.verdict == v for x in findings))} for c in CATALOG})
    return Stories(tuple(out), totals)
