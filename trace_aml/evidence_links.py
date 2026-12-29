"""Отношения доказательств: по общим операциям, расчётам и происхождению. STEP-6_PLAN, раздел 8.

Семейство сигнала — название темы, поэтому в отношение оно не входит. Долей, весов и коэффициентов независимости нет.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .contracts import Evidence

RELATIONS = {
    "identical": "один и тот же расчёт", "derived": "одно получено из другого", "same_route": "один маршрут: другой срез, модель или показатель", "unknown": "состав одного из наборов не восстановлен, общее исключить нельзя",
    "same_operations": "одни и те же операции: это один эпизод, а не два подтверждения", "nested": "операции одного целиком внутри другого", "partial": "часть операций общая",
    "shared_basis": "операции разные, но общая история, профиль или расчёт", "no_shared_source": "общих операций и расчётов не найдено; независимость не проверялась"}


@dataclass(frozen=True)
class Footprint:
    """На чём стоит одна запись. history — полный состав выборок; complete = False, если его не восстановить."""
    evidence_id: str
    calc_id: str | None
    route_id: str | None
    steps: frozenset
    history: frozenset = frozenset()
    sources: frozenset = frozenset()                  # (вид, ID) прямых и дальних источников
    ancestors: frozenset = frozenset()                # evidence_id прямых и дальних источников
    accounts: frozenset = frozenset()
    complete: bool = True


@dataclass(frozen=True)
class Relation:
    kind: str
    first: int
    second: int
    common: int
    shared_history: int
    shared_sources: tuple
    shared_accounts: tuple
    also: tuple = field(default=())                   # остальные найденные совпадения
    inner: str | None = None                          # для nested: чьи операции внутри

    @property
    def text(self) -> str: return RELATIONS[self.kind]


def footprint(e: Evidence, records: dict[str, Evidence], select=None) -> Footprint:
    """select(правило, без чего) восстанавливает полный состав выборки; без него большая выборка считается неполной."""
    history, complete = set(), True
    for v in (v for k, v in e.operations.items() if k != "step"): history.update(v)
    for s in e.scopes:
        if select is None: history.update(s["shown"]); complete &= s["count"] == len(s["shown"])
        else:
            try: ids = select(s)
            except Exception: complete = False; continue
            complete &= len(ids) == s["count"]; history.update(ids)
    above, sources, queue = set(), set(), [e]
    while queue:
        for s in queue.pop().sources:
            if s["type"] == "C-01": continue
            sources.add((s["type"], s["id"], s["part"])); p = s["evidence_id"]
            if p and p not in above:
                above.add(p)
                if p in records: queue.append(records[p])
                else: complete = False
    return Footprint(e.evidence_id, e.calc_id, e.route_id, frozenset(e.operations.get("step", ())), frozenset(history), frozenset(sources), frozenset(above), frozenset(a for v in e.accounts.values() for a in v), complete)


def relate(a: Footprint, b: Footprint) -> Relation:
    """Правила идут сверху вниз: первое подошедшее — отношение, остальные совпадения перечисляются рядом."""
    common = a.steps & b.steps; cross = (a.history & b.history) | (a.history & b.steps) | (a.steps & b.history); sources = a.sources & b.sources
    rules = [("identical", a.calc_id is not None and a.calc_id == b.calc_id), ("derived", a.evidence_id in b.ancestors or b.evidence_id in a.ancestors), ("same_route", a.route_id is not None and a.route_id == b.route_id), ("unknown", not (a.complete and b.complete and a.steps and b.steps)),
             ("same_operations", bool(a.steps) and a.steps == b.steps), ("nested", bool(common) and (a.steps < b.steps or b.steps < a.steps)), ("partial", bool(common)), ("shared_basis", bool(cross or sources or a.ancestors & b.ancestors))]
    found = [name for name, ok in rules if ok] or ["no_shared_source"]
    also = tuple(n for n in found[1:] if n != "partial" or not {"same_operations", "nested"} & set(found))
    return Relation(found[0], len(a.steps), len(b.steps), len(common), len(cross), tuple(sorted(sources)), tuple(sorted(a.accounts & b.accounts)), also, (a if a.steps < b.steps else b).evidence_id if "nested" in found else None)


def pairs(records: list[Evidence], everything: dict[str, Evidence], select=None) -> list[tuple[str, str, Relation]]:
    """Все пары одного утверждения или операции. Для всего файла не вызывается: пар было бы слишком много."""
    prints = [footprint(e, everything, select) for e in records]
    return [(x.evidence_id, y.evidence_id, relate(x, y)) for n, x in enumerate(prints) for y in prints[n + 1:]]


# --- версии одного вопроса: STEP-6_PLAN, 7.5
def changes(old: Evidence, new: Evidence) -> tuple[str, ...]:
    """Чем новая запись отличается от старой. Пусто — вопрос, вход, метод и ответ те же."""
    inputs = lambda e: [(s["type"], s["part"], s["hash"]) for s in e.sources]
    row = old.kind == "source_row"
    rules = (("dataset_replaced", old.dataset_id != new.dataset_id), ("input_changed", old.raw != new.raw if row else old.rows_hash != new.rows_hash), ("algorithm_changed", (old.code_hash, old.algo_version) != (new.code_hash, new.algo_version)),
             ("formula_changed", (old.formula_id, old.formula_version) != (new.formula_id, new.formula_version)), ("params_changed", old.params_hash != new.params_hash), ("source_result_changed", not row and inputs(old) != inputs(new)),
             ("slice_changed", old.cut_ts != new.cut_ts), ("environment_changed", old.environment_hash != new.environment_hash), ("value_changed", (old.value_status, old.value, old.lower, old.upper) != (new.value_status, new.value, new.lower, new.upper)))
    return tuple(name for name, ok in rules if ok)


@dataclass(frozen=True)
class Step:
    """Старая запись и её преемник. old пуст — вопрос новый; new пуст — в новом запуске такого вопроса нет."""
    old: str | None
    new: str | None
    changes: tuple[str, ...]


def compare(old: list[Evidence], new: list[Evidence]) -> list[Step]:
    """Сопоставить записи двух запусков: по вопросу, затем по моменту среза, затем по расчёту."""
    waiting: dict[str, list[Evidence]] = {}
    order = lambda e: (e.cut_ts or "", e.calc_id or "", e.evidence_id)
    for e in sorted(new, key=order): waiting.setdefault(e.claim_key, []).append(e)
    out = []

    def take(e, ok) -> bool:
        rows = waiting.get(e.claim_key, []); hit = next((x for x in rows if ok(x)), None)
        if hit is None: return False
        rows.remove(hit); out.append(Step(e.evidence_id, hit.evidence_id, changes(e, hit))); return True
    left = sorted(old, key=order)
    for ok in (lambda e: lambda x: x.evidence_id == e.evidence_id, lambda e: lambda x: x.calc_id == e.calc_id and x.cut_ts == e.cut_ts, lambda e: lambda x: x.cut_ts == e.cut_ts, lambda e: lambda x: True):
        left = [e for e in left if not take(e, ok(e))]
    return out + [Step(e.evidence_id, None, ("gone",)) for e in left] + [Step(None, e.evidence_id, ()) for rows in waiting.values() for e in rows]
