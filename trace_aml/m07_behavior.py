"""M07. Перемена поведения счёта: C-01, C-03 -> C-02. ANALYTICAL_MODULE_SPEC, раздел 6.

Всё здесь справочно: баллов нет, в сценарии M10 ничего не передаётся. F-BI-04 (сравнение периодов) уже считают M05 и M06.
Момент перемены (F-BI-03) по формуле спецификации срабатывал на 39 % случайно перемешанных стабильных рядов, поэтому
перемена объявляется, только если среди перестановок тех же сумм такая же или большая встречается не чаще chance.
"""
from __future__ import annotations

from bisect import insort
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from math import log10
from statistics import median
from typing import Iterator, NamedTuple

import numpy as np

from .contracts import AnalyticalResult, Transaction, check
from .identity import hash_json
from .m02_normalization import CanonicalDataset, clusters, span
from .m05_transaction import MAD, middle

MODULE, VERSION = "M07", "1.0.0"
# все числа экспертные (К в спецификации), на размеченных данных не проверены
PARAMS = dict(pull=5, alpha=.3, slack=.5, limit=5, min_points=10, min_days=3, last_points=200, scale_floor=.10, shuffles=199, chance=.05, prior=1, peers=20, peer_min_history=3)
SEED = 20261229                                       # перестановки одни и те же при каждом запуске
NOT_RISK = "Показатель описывает поведение счёта, это не оценка риска."
PEER_FEATURES = ("operations", "median_out", "incoming_share", "age_days")
PEER_METRICS = {"median_gap_h": ("обычный перерыв между расходами", "hours"), "new_payees_share": ("доля операций новым получателям", "share"), "hhi_out": ("концентрация получателей", "share"), "night_share": ("доля ночных расходов", "share")}


# --- формулы раздела 6
def blend(n: int, own: float, common: float, pull: float) -> tuple[float, float]:
    """F-BI-01. Обычная сумма (log10): своя медиана вытесняет общую по мере накопления истории. Второе число — доля своей."""
    return (n * own + pull * common) / (n + pull), n / (n + pull)


def ema(values: list[float], alpha: float) -> list[float]:
    """F-BI-02. Сглаженная линия для графика. Новое значение сравнивают с предыдущей точкой: последняя его уже включает."""
    out = []
    for v in values: out.append(v if not out else alpha * v + (1 - alpha) * out[-1])
    return out


def cusum(x: list[float], base: int, slack: float, floor: float) -> tuple[list[float], list[float]]:
    """F-BI-03. Накопленное отклонение вверх и вниз от спокойного начала ряда."""
    first = sorted(x[:base]); m = middle(first); s = max(MAD * median(abs(v - m) for v in first), floor); up, down = [0.0] * base, [0.0] * base
    for v in x[base:]: z = (v - m) / s; up.append(max(0.0, up[-1] + z - slack)); down.append(max(0.0, down[-1] - z - slack))
    return up, down


def _peaks(x: np.ndarray, base: int, slack: float, floor: float) -> np.ndarray:
    """Наибольшее накопленное отклонение в каждой строке: то же, что cusum, сразу для многих перестановок."""
    m = np.median(x[:, :base], axis=1); s = np.maximum(MAD * np.median(np.abs(x[:, :base] - m[:, None]), axis=1), floor); up = np.zeros(len(x)); down = up.copy(); top = up.copy()
    for k in range(base, x.shape[1]):
        z = (x[:, k] - m) / s; up = np.maximum(0, up + z - slack); down = np.maximum(0, down - z - slack); top = np.maximum(top, np.maximum(up, down))
    return top


class Shift(NamedTuple):
    start: int                                        # первая операция после перемены
    found: int                                        # операция, на которой накопленное отклонение перешло предел
    side: str                                         # up, down
    strength: float
    chance: float                                     # доля перестановок с такой же или большей переменой


def shift(x: list[float], c: dict) -> Shift | None:
    """Перемена в ряду log10 сумм. Спокойное начало — первая половина ряда."""
    base = len(x) // 2; up, down = cusum(x, base, c["slack"], c["scale_floor"]); top = max(max(up), max(down))
    if top <= c["limit"]: return None
    side, line = ("up", up) if max(up) >= max(down) else ("down", down)
    rows = np.random.default_rng(SEED).permuted(np.tile(np.sort(np.array(x)), (c["shuffles"], 1)), axis=1)
    chance = (1 + int((_peaks(rows, base, c["slack"], c["scale_floor"]) >= top - 1e-9).sum())) / (c["shuffles"] + 1)
    if chance > c["chance"]: return None
    found = next(k for k, v in enumerate(line) if v > c["limit"])
    return Shift(next((k + 1 for k in range(found, -1, -1) if line[k] == 0), 0), found, side, top, chance)


def smoothed(k: int, n: int, prior: float) -> float:
    """F-BI-06. Доля без уверенности по одному наблюдению."""
    return (prior + k) / (2 * prior + n)


# --- момент перемены у счёта
@dataclass(frozen=True)
class Change:
    """F-BI-03 для одного счёта. status: found, none, short, few_days, order_unknown."""
    status: str
    points: int
    reason: str = ""
    side: str | None = None
    start_ts: str | None = None
    found_ts: str | None = None
    transaction_id: str | None = None                 # пусто, если первая операция не определена: несколько прошли одновременно
    strength: float | None = None
    chance: float | None = None
    days_after: int | None = None                     # дней с операциями после перемены: один день — возможно, разовая серия
    source_transaction_ids: tuple[str, ...] = ()


def change(ops: list[Transaction], c: dict) -> Change:
    """Перемена сумм расходов. Если ответ зависит от порядка одновременных операций, он не выбирается."""
    n = len(ops)
    if n < c["min_points"]: return Change("short", n, f"мало истории: исходящих {n}, нужно не меньше {c['min_points']}")
    groups = clusters(ops); shown = sorted(ops, key=lambda t: t.ts_local)[-c["last_points"]:]; days = len({t.ts_local[:10] for t in shown[:len(shown) // 2]})
    if days < c["min_days"]: return Change("few_days", n, f"спокойное начало занимает дней: {days}, нужно не меньше {c['min_days']}; внутри одной серии обычного поведения не видно")
    seen = []
    for turn in (1, -1):                              # одновременные — по возрастанию и по убыванию сумм: два крайних порядка
        row = [(t, g) for g in groups for t in sorted(g, key=lambda t: (turn * t.amount_minor, t.transaction_id))][-c["last_points"]:]; s = shift([log10(t.amount_minor) for t, _ in row], c); ids = tuple(t.transaction_id for t, _ in row)
        if s is None: seen.append(Change("none", n, "перемена обычной суммы не найдена", source_transaction_ids=ids)); continue
        (first, g), (_, h) = row[s.start], row[s.found]; when = lambda g: min((span(t), t.ts_local) for t in g)[1]
        seen.append(Change("found", n, "", s.side, when(g), when(h), first.transaction_id if len(g) == 1 else None, round(s.strength, 6), s.chance, len({t.ts_local[:10] for t, _ in row[s.start:]}), ids))
        if len(groups) == n: break
    if len({(x.status, x.side, x.start_ts) for x in seen}) > 1: return Change("order_unknown", n, "ответ зависит от порядка одновременных операций, а он неизвестен")
    return seen[0]


# --- результат модуля
class Typical(NamedTuple):
    """F-BI-01 для одной операции на момент её совершения."""
    minor: float | None                               # обычная сумма, тиыны
    weight: float                                     # доля своей истории в ней
    own: int                                          # своих прошлых операций
    common: int                                       # прошлых операций всего файла
    note: str = ""


class Forwarded(NamedTuple):
    """F-BI-06: сколько поступлений счёта имеют вероятную связь M09 с расходом."""
    passed: int
    receipts: int
    share: float


@dataclass(frozen=True)
class Peers:
    """F-BI-05. Группа похожих счетов. compared: показатель -> (у счёта, медиана группы, разброс группы, доля случайных групп не шире)."""
    account_id: str
    status: str                                       # ok, refused, insufficient_data
    reason: str = ""
    members: tuple[str, ...] = ()
    compared: dict | None = None
    chance: float | None = None

    def __post_init__(self):
        if self.compared is None: object.__setattr__(self, "compared", {})


@dataclass(frozen=True)
class Behavior:
    dataset: CanonicalDataset
    run_id: str
    accounts: object                                  # M06
    changes: dict[str, Change]                        # счета с расходами, срез retro; облик в прошлом считает M06 той же функцией
    typical: dict[str, Typical]                       # операции, срез as_of
    forwarded: dict[str, Forwarded]                   # счета с поступлениями и расходами, срез retro
    conf: dict

    def line(self, account: str) -> list[tuple[tuple[str, ...], str, float, float]]:
        """F-BI-02 для графика: (операции, время, сумма, линия до неё). Одновременные операции — одна точка со средней суммой."""
        groups = defaultdict(list)
        for t in self.dataset.outgoing(account): groups[span(t)].append(t)
        rows = [(tuple(sorted(t.transaction_id for t in g)), g[0].ts_local, sum(t.amount_minor for t in g) / len(g)) for _, g in sorted(groups.items())]; smooth = ema([v for *_, v in rows], self.conf["alpha"])
        return [(*r, smooth[max(0, k - 1)]) for k, r in enumerate(rows)]

    @cached_property
    def _table(self):
        """Счета, у которых известны все признаки подбора, их нормированные признаки и показатели для сравнения."""
        known = [p for p in self.accounts.profiles.values() if p.n_out >= self.conf["peer_min_history"] and p.age_days is not None and p.age_days > 0]
        x = np.array([[log10(p.n_in + p.n_out), log10(p.median_out), p.n_in / (p.n_in + p.n_out), log10(p.age_days)] for p in known]).reshape(len(known), len(PEER_FEATURES))
        if known: m = np.median(x, axis=0); s = MAD * np.median(np.abs(x - m), axis=0); x = (x - m) / np.where(s > 0, s, 1)
        return {p.account_id: k for k, p in enumerate(known)}, [p.account_id for p in known], x, {k: np.array([getattr(p, k) for p in known], dtype=float) for k in PEER_METRICS}

    def _chance(self, name: str, size: int, width: float) -> float:
        """Доля случайных групп того же размера, у которых разброс не больше: если таких много, подбор ничего не дал."""
        key = name, size
        if key not in self._random:
            v = self._table[3][name]; g = np.random.default_rng(SEED); rows = np.array([v[g.permutation(len(v))[:size]] for _ in range(self.conf["shuffles"])]); self._random[key] = np.median(np.abs(rows - np.median(rows, axis=1)[:, None]), axis=1)
        return (1 + int((self._random[key] <= width + 1e-12).sum())) / (self.conf["shuffles"] + 1)

    @cached_property
    def _random(self) -> dict: return {}

    def peers(self, account: str) -> Peers:
        index, names, x, values = self._table; need = self.conf["peers"]
        if account not in index: return Peers(account, "insufficient_data", f"нужны не меньше {self.conf['peer_min_history']} расходов и известный возраст")
        if len(names) <= need: return Peers(account, "insufficient_data", f"счетов с известными признаками {len(names)}, для группы нужно больше {need}")
        me = index[account]; far = np.sqrt(((x - x[me]) ** 2).sum(axis=1)); far[me] = np.inf; edge = np.sort(far)[need - 1]; group = np.flatnonzero(far <= edge); compared = {}      # равные по расстоянию входят все
        for name in PEER_METRICS:
            v = values[name][group]; m = float(np.median(v)); width = float(np.median(np.abs(v - m))); chance = min(1.0, self._chance(name, len(group), width) * len(PEER_METRICS))        # поправка: показателей несколько
            if chance <= self.conf["chance"]: compared[name] = (float(values[name][me]), m, width, chance)
        members = tuple(names[k] for k in group)
        if not compared: return Peers(account, "refused", "группа не однороднее случайной: сравнивать с ней нельзя", members)
        return Peers(account, "ok", "", members, compared, max(v[3] for v in compared.values()))

    def _record(self, formula, kind, subject, metric, value, unit, ids, accounts, times, reason="", limits=(), cut=None, status=None) -> AnalyticalResult:
        status = status or ("ok" if value is not None else "insufficient_data")
        return check("C-02", AnalyticalResult("res_" + hash_json([self.run_id, formula, metric, subject])[:16], self.run_id, MODULE, formula, kind, subject, metric, value, unit, status, "CONTEXT", "metric", tuple(ids), tuple(accounts), *times,
                                              (reason,) if reason else (), (*limits, NOT_RISK), "as_of" if cut else "retro", cut))

    def of(self, account: str) -> tuple[AnalyticalResult, ...]:
        """C-02 счёта за весь файл."""
        out, times = [], self.dataset.period
        if c := self.changes.get(account):
            limits = [f"операций: {c.points}"] + ([f"та же или большая перемена есть в {100 * c.chance:.1f} % перестановок"] if c.chance else []) + ([f"просмотрены последние {self.conf['last_points']} операций"] if c.points > self.conf["last_points"] else [])
            value = None if c.status in ("short", "few_days", "order_unknown") else 0 if c.status == "none" else c.strength if c.side == "up" else -c.strength
            out.append(self._record("F-BI-03", "account", account, "amount_shift", value, "z", c.source_transaction_ids, (account,), (c.start_ts or times[0], times[1]), c.reason if value is None else "", limits))
        if f := self.forwarded.get(account): out.append(self._record("F-BI-06", "account", account, "forwarded_share", f.share, "share", (t.transaction_id for t in self.dataset.incoming(account)), (account,), times, limits=[f"поступлений {f.receipts}, с вероятной связью {f.passed}"]))
        p = self.peers(account)
        for name in PEER_METRICS:
            v = p.compared.get(name); why = p.reason or "по этому показателю группа не однороднее случайной"
            out.append(self._record("F-BI-05", "account", account, f"peer_{name}", v[1] if v else None, PEER_METRICS[name][1], (), (account, *p.members), times, "" if v else why, [f"похожих счетов {len(p.members)}"], status=None if v else "insufficient_data" if p.status == "insufficient_data" else "not_applicable"))
        return tuple(out)

    def of_operation(self, i: str) -> tuple[AnalyticalResult, ...]:
        """C-02 операции на момент её совершения."""
        t, v = self.dataset.by_id[i], self.typical[i]; none = "раньше в файле операций не было"; limits = [f"своих прошлых операций {v.own}, во всём файле {v.common}"] + ([v.note] if v.note else [])
        row = lambda name, value, unit: self._record("F-BI-01", "transaction", i, name, value, unit, (i,), (t.sender_account_id,), (t.ts_local, t.ts_local), none if value is None else "", limits, t.ts_local)
        return row("typical_amount", v.minor, "tiyn"), row("amount_to_typical", t.amount_minor / v.minor if v.minor else None, "ratio"), row("own_history_weight", v.weight, "share")

    def results(self) -> Iterator[AnalyticalResult]:
        for a in self.dataset.accounts: yield from self.of(a)
        for i in self.typical: yield from self.of_operation(i)

    def summary(self) -> dict:
        n = Counter(c.status for c in self.changes.values())
        return dict(change=dict(possible=sum(n.values()) - n["short"] - n["few_days"], **{k: n[k] for k in ("found", "none", "order_unknown", "few_days", "short")}), typical=sum(t.minor is not None for t in self.typical.values()), short_history=sum(t.own < 3 for t in self.typical.values()), forwarded=len(self.forwarded))

    def data(self) -> dict:
        return dict(summary=self.summary(), changes={a: {k: list(v) if isinstance(v, tuple) else v for k, v in vars(c).items()} for a, c in self.changes.items() if c.status != "short"}, forwarded={a: f._asdict() for a, f in self.forwarded.items()}, typical={i: list(t) for i, t in self.typical.items()}, typical_fields=list(Typical._fields))


def typical_sums(ds: CanonicalDataset, c: dict) -> dict[str, Typical]:
    """F-BI-01. Общая и своя медианы только по операциям, законченным до начала этой."""
    at = {t.transaction_id: span(t) for t in ds.transactions}; ends = sorted(ds.transactions, key=lambda t: at[t.transaction_id][1]); done = 0; everyone, own, out = [], defaultdict(list), {}
    for t in sorted(ds.transactions, key=lambda t: at[t.transaction_id][0]):
        while done < len(ends) and at[ends[done].transaction_id][1] <= at[t.transaction_id][0]: v = log10(ends[done].amount_minor); insort(everyone, v); insort(own[ends[done].sender_account_id], v); done += 1
        mine = own[t.sender_account_id]; n = len(mine)
        if not done: out[t.transaction_id] = Typical(None, 0.0, 0, 0, "мало истории"); continue
        m, w = blend(n, middle(mine) if n else 0.0, middle(everyone), c["pull"]); out[t.transaction_id] = Typical(10 ** m, w, n, done, "мало истории: сумма ближе к общей по файлу" if n < 3 else "")
    return {t.transaction_id: out[t.transaction_id] for t in ds.transactions}


def assess(ds: CanonicalDataset, run_id: str, accounts, flow, params: dict | None = None) -> Behavior:
    conf = {**PARAMS, **(params or {})}; passed = defaultdict(set)
    for x in flow.links:
        if x.link_level == "PROBABLE_LINK": passed[x.account_id].add(x.in_txn)
    both = [a for a in ds.accounts if ds.incoming(a) and ds.outgoing(a)]
    return Behavior(ds, run_id, accounts, {a: change(ds.outgoing(a), conf) for a in ds.accounts if ds.outgoing(a)}, typical_sums(ds, conf), {a: Forwarded(len(passed[a]), len(ds.incoming(a)), smoothed(len(passed[a]), len(ds.incoming(a)), conf["prior"])) for a in both}, conf)
