"""Закрытые таблицы M12: формулы, нужные модули, роли фактов, выборки фактов M10, технические статусы. Незнакомый код — ошибка, а не догадка."""
from __future__ import annotations

from dataclasses import dataclass

from .m05_transaction import METRICS

HOUR = 3_600_000_000                                  # микросекунды

# --- происхождение
NEEDS = {"M03": ("M01", "M02", "M03"), "M05": ("M01", "M02", "M05"), "M06": ("M01", "M02", "M05", "M06"), "M09": ("M01", "M02", "M03", "M09"), "M10": ("M01", "M02", "M03", "M05", "M06", "M09", "M10"), "V9": ("M01", "M02")}
HOLD = "C-03.median_hold_h"                            # у срока удержания в документах нет своего кода формулы: назван по полю контракта
_version = lambda *ids: dict.fromkeys(ids, "1.0")
FORMULAS = {
    "M03": _version(*(f"F-DQ-0{n}" for n in range(1, 9))), "M05": _version("F-TI-04", *(m.formula for m in METRICS.values())), "M06": _version("F-AI-01", "F-AI-02", "F-AI-04", "F-AI-05", "F-BI-04", HOLD),
    "M09": _version(*(f"F-FR-0{n}" for n in range(1, 6))), "M10": _version(*(f"СЦ-{n}" for n in range(1, 10))), "V9": _version("V9", "MD-02")}

# --- роль относительно находки: STEP-6_PLAN, 9.2
_ROLES = {("fact", "yes"): "supports", ("fact", "no"): "context", ("fact", "unknown"): "unknown", ("context", "yes"): "context", ("context", "no"): "context", ("context", "unknown"): "unknown"}
ROLE_WHY = {"supports": "проверка выполнена, ответ «да»", "context": "справка: сама по себе ни за, ни против", "unknown": "проверить нечем: это ни за, ни против", "contradicts": "в файле найдено обычное объяснение"}


def role_of(kind: str, state: str) -> str:
    """Роль факта M10. Найденное обычное объяснение — отдельный вид записи с ролью contradicts."""
    return _ROLES[kind, state]


# --- технический статус: STEP-6_PLAN, 11.2
_NEXT = {"pending": ("pending", "verified", "rejected"), "verified": ("verified", "rejected"), "rejected": ()}
RESULTS = ("pass", "fail", "not_possible", "not_applicable")


def decide(results) -> str:
    """results — исходы обязательных проверок; None — такой проверки нет."""
    seen = list(results)
    if bad := set(seen) - {*RESULTS, None}: raise ValueError(f"неизвестный исход проверки: {bad}")
    if "fail" in seen: return "rejected"
    return "verified" if "pass" in seen and not {None, "not_possible"} & set(seen) else "pending"


def may_become(old: str, new: str) -> bool:
    if old not in _NEXT or new not in _NEXT: raise ValueError(f"неизвестный технический статус: {old} → {new}")
    return new in _NEXT[old]


# --- на чём стоит факт M10: (сценарий, код) -> функция, которая возвращает (выборки, показатели M05 и M06). STEP-6_PLAN, 7.4
@dataclass(frozen=True)
class Case:
    """Находка глазами таблицы: операции формы, их время, момент анализа и настройки."""
    ops: tuple[str, ...]
    at: dict[str, tuple[int, int]]
    sender: dict[str, str]
    receiver: dict[str, str]
    cut: int | None
    conf: dict
    window: int
    roles: dict[str, str]

    @property
    def begin(self) -> int: return min(self.at[i][0] for i in self.ops)
    @property
    def pairs(self) -> list[tuple[str, str]]: return list(zip(self.ops, self.ops[1:]))
    @property
    def home(self) -> str: return self.sender[self.ops[0]]

    def role(self, name: str) -> list[str]: return [i for i in self.ops if self.roles[i] == name]


def moves(side: str, *accounts: str, since=None, start_by=None, end_by=None, party=None) -> dict:
    """Правило выборки: операции счетов, начавшиеся в [since, start_by] и закончившиеся к end_by. Время — микросекунды."""
    return dict(rule="moves", side=side, accounts=sorted(accounts), since=since, start_by=start_by, end_by=end_by, party=party)


def _forwarded(x: Case):
    out = []
    for _, o in x.pairs:
        a, t = x.sender[o], x.at[o][0]; low = t - x.conf["forward_hours"] * HOUR
        out += [moves("in", a, since=low, start_by=t, end_by=t), moves("out", a, since=low, start_by=t, end_by=x.cut)]
    return out, ()


def _unusual(x: Case):
    outs = x.ops[1:]
    return [moves("out", x.sender[o], end_by=x.at[o][0]) for o in outs], [("M05", o, n) for o in outs for n in ("amount_z", "amount_z_no_episode")]


_before = lambda side, account, moment=None: lambda x: ([moves(side, account(x), end_by=x.begin if moment is None else moment(x))], ())
_steps = lambda x: ((), ())
_funding = lambda x: ([moves("in", x.home, since=x.begin - x.conf["fund_hours"] * HOUR, start_by=x.begin, end_by=x.begin)], ())
_home = lambda x: x.home
_last = lambda x: x.at[x.ops[-1]][0]
_middle = lambda x: sorted({x.receiver[i] for i in x.ops} - {x.home})
_collector = lambda x: x.receiver[x.role("сбор")[0]]
_burst = lambda name: lambda x: ([moves("out", x.home, end_by=x.begin)], [("M05", x.ops[-1], name)])

FACTS = {
    ("СЦ-1", "most_forwarded"): _forwarded, ("СЦ-1", "unusual_amount"): _unusual, ("СЦ-1", "ti1_dependent"): _unusual,
    ("СЦ-1", "quicker_than_usual"): lambda x: ([moves("both", x.sender[o], end_by=x.at[o][0]) for _, o in x.pairs], [("M06", o, x.sender[o]) for _, o in x.pairs]),
    ("СЦ-1", "new_payee"): _before("out", lambda x: x.sender[x.ops[-1]], _last),
    ("СЦ-2", "fast_circle"): _steps, ("СЦ-2", "new_intermediaries"): _before("out", _home),
    ("СЦ-2", "little_foreign"): lambda x: ([moves("in", *_middle(x), since=x.begin, start_by=max(x.at[i][1] for i in x.ops), end_by=x.cut)], ()),
    ("СЦ-3", "new_payers"): _before("in", _collector), ("СЦ-3", "many_payers"): _steps, ("СЦ-3", "never_so_many"): _before("in", _collector),
    ("СЦ-3", "new_payee"): _before("out", _collector, lambda x: min(x.at[i][0] for i in x.role("вывод"))),
    ("СЦ-4", "single_funding"): _funding, ("СЦ-4", "new_payees"): _before("out", _home),
    ("СЦ-4", "payees_forwarded"): lambda x: ([moves("out", *{x.receiver[i] for i in x.ops}, since=x.begin, start_by=max(x.at[i][0] for i in x.ops) + x.window, end_by=x.cut)], ()),
    ("СЦ-5", "single_funding"): _funding, ("СЦ-5", "no_such_before"): _before("out", _home),
    ("СЦ-6", "single_funding"): _funding, ("СЦ-6", "no_similar_days"): _burst("burst_similar_days"), ("СЦ-6", "activity_grew"): _burst("activity_count_ratio"),
    ("СЦ-7", "new_payer"): lambda x: ([moves("in", x.home, since=x.begin - x.conf["sleep_quiet_hours"] * HOUR, start_by=x.begin, end_by=x.begin)], ()), ("СЦ-7", "several_payees"): _steps, ("СЦ-7", "new_payees"): _before("out", _home),
    ("СЦ-8", "equal_retention"): _steps, ("СЦ-8", "synchronous"): _steps, ("СЦ-8", "new_intermediaries"): _before("out", _home),
    ("СЦ-9", "most_forwarded"): lambda x: ([moves("in", x.receiver[x.role("вход маршрута")[0]], end_by=x.cut)], ()), ("СЦ-9", "different_days"): _steps, ("СЦ-9", "equal_retention"): _steps, ("СЦ-9", "many_sides"): _steps}
# обычное объяснение, для которого нужен показатель M05
ORDINARY = {"known_or_popular": ("repeat_interval_days",), "usual_bursts": ("burst_similar_days",)}
ORDINARY_CODES = frozenset("known_or_popular mutual_payments known_payers shop same_people payees_paid_before above_threshold same_series equal_sums usual_bursts known_payees known_payee such_sums popular_receiver same_pairs popular_receivers small_part".split())
FAMILY = {"unusual_amount": "AMOUNT", "ti1_dependent": "AMOUNT"}                    # остальные факты берут семейство находки, контекст — CONTEXT
# роль чужих операций, на которые ссылается факт; остальные чужие операции — история сравнения
OUTSIDE = {"single_funding": "funding", "new_payer": "funding", "little_foreign": "rival"}
