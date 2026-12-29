"""M05. Операция относительно собственной истории отправителя: C-01 -> C-02. ANALYTICAL_MODULE_SPEC, раздел 4.

Показатели отвечают «насколько это обычно для счёта», а не «подозрительно ли это». Баллов модуль не ставит.
Срез as_of: у операции видны только операции, которые закончились не позже её начала. Более поздних строк расчёт не читает.
Одновременные операции в историю не входят: их порядок неизвестен (MD-02). Для окон показан и второй предел, вместе с ними.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from math import inf, log10
from statistics import median
from typing import Iterator, NamedTuple

import numpy as np

from .contracts import AnalyticalResult, Transaction, check
from .identity import hash_json
from .m02_normalization import CanonicalDataset, span

MODULE, VERSION = "M05", "1.0.0"
PARAMS = dict(min_history=3, usable_history=10, scale_floor=.10, episode_hours=12, burst_minutes=60, burst_min=3, burst_share=.10, min_days=3, activity_hours=24,
              thresholds_tenge=[50_000, 100_000, 200_000, 500_000, 1_000_000], near0=.85, near1=.95, split_min_ops=4, split_min_payees=3, split_hours=24, bands_min=10,
              repeat_tolerance=.20, repeat_days=7, repeat_look=200, min_gaps=3, sources_shown=200)
MINUTE, HOUR = 60_000_000, 3_600_000_000              # микросекунды
DAY = 24 * HOUR
MAD = 1.4826


class Measure(NamedTuple):
    """Значение, число наблюдений, причина пропуска, пределы из-за неизвестного порядка, пояснение."""
    value: float | int | None
    n: int
    reason: str = ""
    upper: float | int | None = None
    note: str = ""
    lower: float | int | None = None                  # пусто — нижний предел равен значению


@dataclass(frozen=True)
class Metric:
    formula: str
    family: str
    unit: str
    title: str
    claim: str = "metric"
    base: str = "history"                             # из каких операций получен: history, burst, day, payee, self


METRICS = {
    "prior_outgoing": Metric("F-DQ-08", "CONTEXT", "count", "прошлых исходящих операций", "fact"),
    "amount_z": Metric("F-TI-01", "AMOUNT", "z", "отклонение суммы, база — вся прошлая история"),
    "amount_z_no_episode": Metric("F-TI-01", "AMOUNT", "z", "отклонение суммы, база — без последних 12 часов"),
    "amount_rank": Metric("F-TI-02", "CONTEXT", "share", "доля прошлых сумм не меньше этой"),
    "burst_count": Metric("F-TI-03", "TEMPO", "count", "операций за 60 минут вместе с этой", "fact", "burst"),
    "burst_sum": Metric("F-TI-03", "TEMPO", "tiyn", "сумма за 60 минут вместе с этой", "fact", "burst"),
    "burst_similar_days": Metric("F-TI-03", "TEMPO", "days", "прошлых дней с похожей серией"),
    "activity_count_ratio": Metric("F-BI-04", "TEMPO", "ratio", "число операций за сутки к прошлому наибольшему"),
    "activity_sum_ratio": Metric("F-BI-04", "TEMPO", "ratio", "сумма за сутки к прошлой наибольшей"),
    "split_near_threshold": Metric("F-TI-05", "STRUCT", "share", "дробление под порогом по нескольким получателям", base="day"),
    "repeat_count": Metric("F-TI-06", "CONTEXT", "count", "похожих платежей этому получателю вместе с этим", base="payee"),
    "repeat_interval_days": Metric("F-TI-06", "CONTEXT", "days", "обычный промежуток между похожими платежами", base="payee"),
    "repeat_spread": Metric("F-TI-06", "CONTEXT", "share", "разброс промежутков между похожими платежами", base="payee"),
    "payee_payments_before": Metric("F-TI-06", "CONTEXT", "count", "платежей этому получателю раньше", "fact", "payee"),
    "new_payee_share_before": Metric("F-AI-05", "CONTEXT", "share", "доля новых получателей в прошлых операциях"),
    "gap_ratio": Metric("F-AI-04", "DORMANCY", "ratio", "перерыв перед операцией к обычному"),
    "gap_days": Metric("F-AI-04", "CONTEXT", "days", "перерыв перед операцией", "fact"),
}
NOT_PROOF = "Необычно для счёта не значит подозрительно: сам по себе показатель ничего не доказывает и баллов не даёт."
SELF = "перевод самому себе: денег между счетами не переместил"


def ramp(x: float, zero: float, one: float) -> float:
    return min(1.0, max(0.0, (x - zero) / (one - zero)))


def history_status(n: int, short: int = 3, usable: int = 10) -> str:
    """none (0–2), short (3–9), usable (от 10): раздел 5.1."""
    return "none" if n < short else "short" if n < usable else "usable"


def spread(ordered: list[float], center: float) -> float:
    """MAD по упорядоченному списку без его обхода: медиана двух возрастающих рядов отклонений."""
    n, c = len(ordered), bisect_left(ordered, center)

    def kth(k: int) -> float:
        lo, hi = max(0, k - (n - c)), min(c, k)
        while lo < hi:
            i = (lo + hi) // 2
            if center - ordered[c - 1 - i] < ordered[c + k - i - 1] - center: lo = i + 1
            else: hi = i
        j = k - lo
        return min(center - ordered[c - 1 - lo] if lo < c else inf, ordered[c + j] - center if j < n - c else inf)
    return kth(n // 2) if n % 2 else (kth(n // 2 - 1) + kth(n // 2)) / 2


def middle(ordered: list) -> float:
    n = len(ordered)
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def deviation(amount: int, ordered: list[float], floor: float = .10) -> float:
    """F-TI-01. Робастное отклонение log10 суммы от медианы. Мера расстояния, не вероятность."""
    m = middle(ordered)
    return (log10(amount) - m) / max(MAD * spread(ordered, m), floor)


def _short(n: int, need: int) -> str:
    return f"мало истории: прошлых операций {n}, нужно не меньше {need}"


@dataclass(frozen=True)
class OperationFacts:
    """Показатели одной операции на момент её совершения."""
    transaction_id: str
    account_id: str
    payee_id: str
    cut_ts: str
    history: int
    history_status: str
    unclear: int                                      # операций отправителя, чей порядок с этой неизвестен
    measures: dict[str, Measure]

    def __getitem__(self, name: str) -> Measure:
        return self.measures[name]


class _Split:
    """Скользящие сутки счёта для F-TI-05: по каждому порогу число, сумма, близость и получатели."""
    def __init__(self, conf: dict):
        self.c = conf; self.limits = [v * 100 for v in conf["thresholds_tenge"]]
        self.count = [0] * len(self.limits); self.total = [0] * len(self.limits); self.near = [0.0] * len(self.limits); self.payees = [Counter() for _ in self.limits]
        self.parts = [Counter() for _ in self.limits]                     # сумма -> сколько раз: близость складывается в одном порядке

    def move(self, t: Transaction, sign: int):
        for k, limit in enumerate(self.limits):
            if t.amount_minor < limit:
                self.count[k] += sign; self.total[k] += sign * t.amount_minor; self.payees[k][t.receiver_account_id] += sign
                if t.amount_minor > self.c["near0"] * limit: self.parts[k][t.amount_minor] += sign
                for box, key in ((self.payees[k], t.receiver_account_id), (self.parts[k], t.amount_minor)):
                    if not box[key]: del box[key]

    def fits(self, k: int, amount: int) -> bool:
        return amount < self.limits[k] and self.count[k] >= self.c["split_min_ops"] and len(self.payees[k]) >= self.c["split_min_payees"] and self.total[k] >= self.limits[k]

    def value(self, amount: int) -> tuple[float, int]:
        """(сила, порог) для операции, которая уже входит в окно; порог 0 — условий нет."""
        best = (0.0, 0)
        for k, limit in enumerate(self.limits):
            if not self.fits(k, amount): continue
            near = sum(ramp(a / limit, self.c["near0"], self.c["near1"]) * m for a, m in sorted(self.parts[k].items())) / self.count[k]
            if near > best[0]: best = (near, limit)
        return best


def split_limits(prior: list[Transaction], near: list[Transaction], conf: dict) -> list[tuple[float, float]]:
    """Для каждого порога — пределы силы F-TI-05 при любом порядке одновременных операций near.

    Средняя близость может и вырасти, и упасть, поэтому проверяются добавления от больших сумм и от малых. Предел с запасом: число получателей проверено только для всех операций вместе."""
    out = []
    for limit in (v * 100 for v in conf["thresholds_tenge"]):
        old, new = (sorted(t.amount_minor for t in ops if t.amount_minor < limit) for ops in (prior, near)); close = lambda a: ramp(a / limit, conf["near0"], conf["near1"])
        possible = len({t.receiver_account_id for t in prior + near if t.amount_minor < limit}) >= conf["split_min_payees"]; low, high = 1.0, 0.0
        for order in (new, new[::-1]):
            n, total, near_sum = len(old), sum(old), sum(map(close, old))
            for a in [None, *order]:
                if a is not None: n += 1; total += a; near_sum += close(a)
                if n: low = min(low, near_sum / n)
                if possible and n >= conf["split_min_ops"] and total >= limit: high = max(high, near_sum / n)
        out.append((low, high))
    return out


class History:
    """Исходящие одного счёта. Идёт по времени и отдаёт показатели каждой операции только по прошлому."""
    def __init__(self, ops: tuple[Transaction, ...], conf: dict):
        self.c = conf
        self.span = {t.transaction_id: span(t) for t in ops}
        self.by_start = sorted(ops, key=lambda t: self.span[t.transaction_id][0]); self.by_end = sorted(ops, key=lambda t: (*self.span[t.transaction_id][::-1], t.amount_minor))
        self.starts = [self.span[t.transaction_id][0] for t in self.by_start]; self.ends = [self.span[t.transaction_id][1] for t in self.by_end]
        self.sum_start, self.sum_end = [0], [0]
        for t in self.by_start: self.sum_start.append(self.sum_start[-1] + t.amount_minor)
        for t in self.by_end: self.sum_end.append(self.sum_end[-1] + t.amount_minor)

    def window(self, x: Transaction, width: int) -> tuple[int, int, int, int]:
        """(число, сумма) операций окна, законченных до x, вместе с x; и то же вместе с операциями неизвестного порядка."""
        a, b = self.span[x.transaction_id]; first = bisect_left(self.starts, a - width); done = bisect_right(self.ends, a); last = bisect_left(self.starts, b)
        return done - first + 1, self.sum_end[done] - self.sum_start[first] + x.amount_minor, last - first, self.sum_start[last] - self.sum_start[first]

    @cached_property
    def bursts(self):
        """Для каждой операции — серия за 60 минут после неё: число, сумма, день, конец окна."""
        width = self.c["burst_minutes"] * MINUTE; last = [bisect_right(self.starts, s + width) for s in self.starts]
        return (np.array([z - k for k, z in enumerate(last)], dtype=float), np.array([float(self.sum_start[z] - self.sum_start[k]) for k, z in enumerate(last)]), np.array([s // DAY for s in self.starts]), np.array([s + width for s in self.starts]))

    def similar_days(self, x: Transaction, count: int, total: int) -> Measure:
        """F-TI-03, условия К4: сколько прошлых дней была похожая серия. Операции того же эпизода (12 часов) не считаются."""
        width = self.c["burst_minutes"] * MINUTE; a = self.span[x.transaction_id][0]
        first = self.starts[bisect_left(self.starts, a - width)]; cut = bisect_left(self.starts, first - self.c["episode_hours"] * HOUR)
        n, sums, days, until = (v[:cut] for v in self.bursts); known = len(np.unique(days))
        if known < self.c["min_days"]: return Measure(None, known, f"мало истории: прошлых дней с операциями {known}, нужно не меньше {self.c['min_days']}")
        fit = (2 * n >= count) & (sums >= self.c["burst_share"] * total)
        edge = bisect_left(self.starts, self.starts[cut - 1] - width) if cut else 0       # у последних окон срез может пройти посередине
        for k in range(edge, cut): fit[k] = 2 * (cut - k) >= count and self.sum_start[cut] - self.sum_start[k] >= self.c["burst_share"] * total if until[k] >= self.starts[cut - 1] else fit[k]
        return Measure(len(np.unique(days[fit])), known)

    def walk(self) -> Iterator[OperationFacts]:
        c, day, episode = self.c, self.c["activity_hours"] * HOUR, self.c["episode_hours"] * HOUR
        logs, amounts, quiet, gaps = [], [], [], []                       # упорядоченные прошлые: log10 сумм, суммы, log10 без эпизода, перерывы
        done = calm = past = left = 0                                     # сколько операций by_end уже вошло в каждую базу; left — вышло из суток
        newest = None; peak = [(0, 0)]                                    # peak[k] — наибольшие (число, сумма) за сутки среди первых k операций
        news, fresh = [0], {}; paid = defaultdict(list); seen = Counter()
        split = _Split(c); together: dict[tuple, list] = {}
        for x in self.by_start:
            a, b = self.span[x.transaction_id]
            while done < len(self.ends) and self.ends[done] <= a:
                t = self.by_end[done]; s = self.span[t.transaction_id][0]; done += 1
                insort(logs, log10(t.amount_minor)); insort(amounts, t.amount_minor); split.move(t, 1)
                if newest is not None: insort(gaps, max(0, s - newest))
                newest = s if newest is None else max(newest, s)
                news.append(news[-1] + fresh.pop(t.transaction_id)); insort(paid[t.receiver_account_id], (s, t.amount_minor))
            while calm < len(self.ends) and self.ends[calm] <= a - episode: insort(quiet, log10(self.by_end[calm].amount_minor)); calm += 1
            while past < len(self.ends) and self.ends[past] <= a - day:
                w = self.window(self.by_end[past], day); peak.append((max(peak[-1][0], w[2]), max(peak[-1][1], w[3]))); past += 1
            while left < done and self.starts[left] < a - c["split_hours"] * HOUR: split.move(self.by_start[left], -1); left += 1
            fresh[x.transaction_id] = not paid[x.receiver_account_id]
            unclear = bisect_left(self.starts, b) - done - 1
            yield OperationFacts(x.transaction_id, x.sender_account_id, x.receiver_account_id, x.ts_local, done, history_status(done, c["min_history"], c["usable_history"]), unclear,
                                 self.measures(x, a, b, done, logs, amounts, quiet, gaps, past, peak[-1], news[-1], paid[x.receiver_account_id], newest, split, together, unclear))
            if together and next(iter(together)) != (a, b): together = {k: v for k, v in together.items() if k == (a, b)}

    def measures(self, x, a, b, n, logs, amounts, quiet, gaps, past, peak, news, paid, newest, split, together, unclear) -> dict[str, Measure]:
        c = self.c; need = c["min_history"]; few = _short(n, need); out = {"prior_outgoing": Measure(n, n, upper=n + unclear if unclear else None)}
        note = "мало истории: вывод неустойчив" if n < c["usable_history"] else ""
        out["amount_z"] = Measure(deviation(x.amount_minor, logs, c["scale_floor"]), n, note=note) if n >= need else Measure(None, n, few)
        q = len(quiet)
        out["amount_z_no_episode"] = Measure(deviation(x.amount_minor, quiet, c["scale_floor"]), q, note="мало истории: вывод неустойчив" if q < c["usable_history"] else "") if q >= need else Measure(None, q, _short(q, need) + " без последних 12 часов")
        out["amount_rank"] = Measure((1 + n - bisect_left(amounts, x.amount_minor)) / (n + 1), n, note=note) if n >= need else Measure(None, n, few)
        count, total, count2, total2 = self.window(x, c["burst_minutes"] * MINUTE); wide = bool(unclear)
        out["burst_count"] = Measure(count, count, upper=count2 if wide else None); out["burst_sum"] = Measure(total, count, upper=total2 if wide else None)
        if count >= c["burst_min"]: out["burst_similar_days"] = self.similar_days(x, count, total)
        else: out["burst_similar_days"] = Measure(None, count, "неприменимо: серии нет" if count2 < c["burst_min"] else "серия возможна, но порядок одновременных операций неизвестен")
        count, total, count2, total2 = self.window(x, c["activity_hours"] * HOUR)
        if past >= need:
            out["activity_count_ratio"] = Measure(count / peak[0], past, upper=count2 / peak[0] if wide else None); out["activity_sum_ratio"] = Measure(total / peak[1], past, upper=total2 / peak[1] if wide else None)
        else: out["activity_count_ratio"] = out["activity_sum_ratio"] = Measure(None, past, _short(past, need) + " раньше последних суток")
        split.move(x, 1); value, limit = split.value(x.amount_minor); fits = [k for k in range(len(split.limits)) if split.fits(k, x.amount_minor)]; split.move(x, -1); low = top = None
        if wide:
            if (a, b) not in together:
                ops = self.by_start[bisect_left(self.starts, a - c["split_hours"] * HOUR):bisect_left(self.starts, b)]; old = lambda t: self.span[t.transaction_id][1] <= a
                together[a, b] = split_limits([t for t in ops if old(t)], [t for t in ops if not old(t)], c)
            both = together[a, b]; low = min(value, max((both[k][0] for k in fits), default=0.0)); top = max([value] + [both[k][1] for k, limit in enumerate(split.limits) if x.amount_minor < limit])
        out["split_near_threshold"] = Measure(value, self.window(x, c["split_hours"] * HOUR)[0], upper=top, note=f"порог {limit // 100} ₸" if limit else "", lower=low)
        out.update(self.repeats(x, a, paid))
        out["payee_payments_before"] = Measure(len(paid), n)
        out["new_payee_share_before"] = Measure(news / n, n, note=note) if n >= need else Measure(None, n, few)
        gap = a - newest if n else None; g = len(gaps)
        out["gap_days"] = Measure(gap / DAY, n) if n else Measure(None, 0, "раньше в файле операций не было: был ли покой, неизвестно")
        out["gap_ratio"] = Measure(gap / max(middle(gaps), DAY), g) if g >= c["min_gaps"] else Measure(None, g, f"мало истории: прошлых перерывов {g}, нужно не меньше {c['min_gaps']}")
        return out

    def repeats(self, x: Transaction, a: int, paid: list[tuple[int, int]]) -> dict[str, Measure]:
        """F-TI-06. Ряд похожих платежей назад от операции: сумма ±20 % от медианы ряда, между датами не меньше 7 дней."""
        c = self.c; times, sums = [a], [x.amount_minor]; k = len(paid); looked = 0
        while k and looked < c["repeat_look"]:
            k = min(k, bisect_left(paid, ((times[-1] // DAY - c["repeat_days"] + 1) * DAY, 0)))
            while k and looked < c["repeat_look"]:
                k -= 1; looked += 1; s, amount = paid[k]
                if abs(amount - median(sums)) <= c["repeat_tolerance"] * median(sums): times.append(s); insort(sums, amount); break
            else: break
        r = len(times); steps = [(p - q) / DAY for p, q in zip(times, times[1:])]; cut = f"просмотрены последние {looked} платежей" if looked >= c["repeat_look"] else ""
        out = dict(repeat_count=Measure(r, len(paid), note=cut))
        out["repeat_interval_days"] = Measure(median(steps), len(steps), note=cut) if steps else Measure(None, 0, "неприменимо: похожих платежей раньше не было")
        out["repeat_spread"] = Measure(median([abs(v - median(steps)) for v in steps]) / median(steps), len(steps), note=cut) if len(steps) > 1 else Measure(None, len(steps), "нужно не меньше трёх похожих платежей")
        return out


@dataclass(frozen=True)
class Transactions:
    """Результат M05. Записи C-02 строятся из показателей по запросу: на больших файлах их слишком много."""
    dataset: CanonicalDataset
    run_id: str
    facts: dict[str, OperationFacts]
    totals: tuple[AnalyticalResult, ...]              # F-TI-04: показатели всего файла, срез retro
    conf: dict

    def sources(self, i: str, base: str) -> tuple[str, ...]:
        """Операции, из которых получено значение, от прошлых к текущей."""
        x = self.dataset.by_id[i]; a = span(x)[0]
        back = dict(burst=self.conf["burst_minutes"] * MINUTE, day=self.conf["split_hours"] * HOUR).get(base)
        ops = [t for t in self.dataset.outgoing(x.sender_account_id) if t is not x and span(t)[1] <= a and (back is None or span(t)[0] >= a - back) and (base != "payee" or t.receiver_account_id == x.receiver_account_id)]
        return tuple(t.transaction_id for t in sorted(ops, key=lambda t: (span(t), t.receiver_account_id, t.amount_minor, t.transaction_id))) + (i,)

    def of(self, i: str) -> tuple[AnalyticalResult, ...]:
        """C-02 для одной операции."""
        x, f, out, shown = self.dataset.by_id[i], self.facts[i], [], {}
        for name, m in f.measures.items():
            d = METRICS[name]
            if d.base not in shown: shown[d.base] = self.sources(i, d.base)
            ids = shown[d.base]; cap = self.conf["sources_shown"]; limits = [f"наблюдений: {m.n}"] + ([m.note] if m.note else [])
            if len(ids) > cap: limits.append(f"показаны последние {cap} операций-источников из {len(ids)}")
            if f.unclear: limits.append(f"операций с неизвестным порядком относительно этой: {f.unclear}")
            status = "ok" if m.value is not None else "not_applicable" if m.reason.startswith(("неприменимо", "перевод")) else "insufficient_data"
            out.append(check("C-02", AnalyticalResult("res_" + hash_json([self.run_id, d.formula, name, i])[:16], self.run_id, MODULE, d.formula, "transaction", i, name, m.value, d.unit, status, d.family, d.claim, ids[-cap:], (x.sender_account_id, x.receiver_account_id),
                                                      self.dataset.by_id[ids[-cap:][0]].ts_local, x.ts_local, (m.reason,) if m.reason else (), tuple(limits) + (NOT_PROOF,), "as_of", x.ts_local,
                                                      lower=None if m.upper is None else m.value if m.lower is None else m.lower, upper=m.upper, uncertainty_kind="order_unknown" if m.upper is not None else None)))
        return tuple(out)

    def results(self) -> Iterator[AnalyticalResult]:
        yield from self.totals
        for i in self.facts: yield from self.of(i)

    def summary(self) -> dict:
        """Сколько операций получили каждый показатель. Доступность, а не находки."""
        return dict(operations=len(self.facts), history=dict(sorted(Counter(f.history_status for f in self.facts.values()).items())), available={k: sum(f.measures[k].value is not None for f in self.facts.values()) for k in METRICS})


def threshold_bands(ds: CanonicalDataset, run_id: str, conf: dict) -> tuple[AnalyticalResult, ...]:
    """F-TI-04. Избыток сумм сразу под порогом. Свойство всего файла, к отдельной операции не относится."""
    out = []; start, end = ds.period
    for tenge in conf["thresholds_tenge"]:
        limit = tenge * 100; bands = [[t for t in ds.transactions if 100 * t.amount_minor >= p * limit and 100 * t.amount_minor < q * limit] for p, q in ((90, 95), (95, 100), (100, 105))]
        n = [len(v) for v in bands]; ok = sum(n) >= conf["bands_min"]; ids = tuple(t.transaction_id for v in bands for t in v)
        out.append(check("C-02", AnalyticalResult("res_" + hash_json([run_id, "F-TI-04", tenge])[:16], run_id, MODULE, "F-TI-04", "dataset", ds.dataset_id, f"below_{tenge}_excess", n[1] / max(1, (n[0] + n[2]) / 2) if ok else None, "ratio", "ok" if ok else "insufficient_data", "STRUCT", "metric", ids, (), start, end,
                                                  () if ok else (f"операций в трёх полосах {sum(n)}, нужно не меньше {conf['bands_min']}",), (f"операций в полосах 90–95, 95–100 и 100–105 % порога: {n[0]}, {n[1]}, {n[2]}", "показатель всего файла за весь период: операции в полосах не независимы"))))
    return tuple(out)


def assess(ds: CanonicalDataset, run_id: str, params: dict | None = None) -> Transactions:
    conf = {**PARAMS, **(params or {})}; found = {}
    for a in ds.accounts:
        for f in History(ds.outgoing(a), conf).walk(): found[f.transaction_id] = f
    for t in ds.transactions:
        if t.transaction_id not in found: found[t.transaction_id] = OperationFacts(t.transaction_id, t.sender_account_id, t.receiver_account_id, t.ts_local, 0, "none", 0, {k: Measure(None, 0, SELF) for k in METRICS})
    return Transactions(ds, run_id, {t.transaction_id: found[t.transaction_id] for t in ds.transactions}, threshold_bands(ds, run_id, conf), conf)
