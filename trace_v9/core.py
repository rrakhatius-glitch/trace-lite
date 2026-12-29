"""Аналитическое ядро, редакция 9. Копия stage_c/core.py; баллы идентичны.
Единственное отличие — разложение вкладов и границы, когда побеждает вариант «потока нет»."""
import csv
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from functools import lru_cache

H, DAY, INF = 3600, 86400, float("inf")
PARAMS = dict(
    transit_lo=.25, transit_hi=.75, ring_lo=.50, ring_hi=.85, collect_lo=.25, collect_hi=.75,
    series_lo=.25, series_hi=.75, threshold_lo=.50, threshold_hi=.75, amount_hi=.50, no_history=.45,
    counter=.50, context_lo=.25, context_hi=.75,
    material0=50_000, material1=100_000, large0=250_000, large1=500_000,
    pass0=.80, pass1=.90, cover0=.50, cover1=.90, delay1=6.0, delay0=12.0, fast1=1.0, fast0=2.0, new1=31.0, new0=60.0,
    past=.10, ratio=3.0, ratio_span=10.0, band=.95)
LIMITS = (50_000, 100_000, 200_000, 500_000, 1_000_000)


def ramp(x, zero, one):
    """0 в точке zero, 1 в точке one, линейно между ними (работает в обе стороны)."""
    return min(1.0, max(0.0, (x - zero) / (one - zero)))


def blend(x, y, rho):
    """rho=1: полная зависимость, берётся максимум. rho=0: независимые части, x+y-xy."""
    return rho * max(x, y) + (1 - rho) * (x + y - x * y)


def split(x, y, rho):
    """Доли x и y в blend: максимум целиком сильнейшему, остальное по логарифмам. Сумма = blend."""
    top = max(x, y)
    a = rho * (top if x >= y else 0)
    b = rho * (0 if x >= y else top)
    u = x + y - x * y
    if u > 0:
        lx, ly = -math.log1p(-min(x, .999999999)), -math.log1p(-min(y, .999999999))
        a += (1 - rho) * u * lx / (lx + ly)
        b += (1 - rho) * u * ly / (lx + ly)
    return a, b


def problems(rows):
    """Ошибки входа: такие строки нельзя молча оценить. Пустой возраст ошибкой не является."""
    bad, seen = [], set()
    for k, r in enumerate(rows, 1):
        get = lambda c: str(r.get(c) if r.get(c) is not None else "").strip()
        i = get("transaction_id")
        if not i: bad.append((k, "нет transaction_id"))
        elif i in seen: bad.append((k, f"повтор {i}"))
        seen.add(i)
        bad += [(k, f"нет {c}") for c in ("sender_account", "receiver_account") if not get(c)]
        try:
            a = Decimal(get("amount")); ok = a.is_finite() and a > 0 and a * 100 == int(a * 100)
        except (ArithmeticError, ValueError): ok = False
        if not ok: bad.append((k, "сумма не положительное число с точностью до тиына"))
        try: ok = datetime.fromisoformat(get("timestamp")).tzinfo is None
        except ValueError: ok = False
        if not ok: bad.append((k, "время не распознано"))
        if get("sender_account_age_days"):
            try: ok = 0 <= float(get("sender_account_age_days")) < INF
            except ValueError: ok = False
            if not ok: bad.append((k, "возраст счёта не распознан"))
    return bad


class Data:
    def __init__(self, rows, params=None):
        """rows: словари с колонками официального CSV."""
        if bad := problems(rows):
            raise ValueError("Ошибки во входных данных: " + "; ".join(f"строка {k}: {t}" for k, t in bad[:10]))
        self.p = {**PARAMS, **(params or {})}
        rows = sorted(rows, key=lambda r: (r["timestamp"].replace("T", " "), r["transaction_id"]))
        self.id = [r["transaction_id"] for r in rows]
        self.s = [r["sender_account"] for r in rows]
        self.r = [r["receiver_account"] for r in rows]
        self.a = [int(Decimal(str(r["amount"])) * 100) for r in rows]          # тиыны, целые числа
        base = datetime(2000, 1, 1)
        self.t = [(datetime.fromisoformat(r["timestamp"]) - base).total_seconds() for r in rows]
        self.age = [float(r["sender_account_age_days"]) if str(r["sender_account_age_days"]).strip() else None for r in rows]
        self.n = len(rows)
        self.out, self.inn = defaultdict(list), defaultdict(list)
        for i in range(self.n):
            if self.s[i] != self.r[i]:                                         # самоперевод исключён
                self.out[self.s[i]].append(i)
                self.inn[self.r[i]].append(i)
        self._rings = {}

    def rings(self, j):
        """Кольца, которые замыкает операция j: зависят только от прошлого."""
        if j in self._rings:
            return self._rings[j]
        p, found, origin = self.p, [], self.r[j]

        def fit(prev, nxt):
            x = self.a[nxt] / self.a[prev]
            return ramp(x, .75, .85) * ramp(x, 1.10, 1.02)

        def back(path, q):
            head = path[0]
            for i in self.inn[self.s[head]]:
                if not (self.t[i] < self.t[head] and self.t[j] - self.t[i] <= 72 * H):
                    continue
                f = min(q, fit(i, head))
                if f <= 0 or self.a[i] / 100 <= p["material0"]:
                    continue
                if self.s[i] == origin:
                    if len(path) >= 2:
                        found.append(((i, *path), f))
                elif len(path) < 4 and self.s[i] not in {self.r[k] for k in path} | {self.s[k] for k in path}:
                    back((i, *path), f)

        if self.s[j] != origin:
            back((j,), 1.0)
        self._rings[j] = found
        return found


class View:
    """Срез данных: операции с временем не позже cut. cut=INF — ретроспектива."""

    def __init__(self, d, cut=INF):
        self.d, self.p, self.cut, self.end = d, d.p, cut, bisect_right(d.t, cut)
        for name in ("allocation", "passed", "windows"):
            setattr(self, name, lru_cache(None)(getattr(self, "_" + name)))

    def out(self, a):
        x = self.d.out.get(a, []); return x[:bisect_left(x, self.end)]

    def inn(self, a):
        x = self.d.inn.get(a, []); return x[:bisect_left(x, self.end)]

    def age(self, a, at):
        """Возраст на дату at только по строкам среза; None — неизвестен."""
        born = [self.d.t[i] - self.d.age[i] * DAY for i in self.d.out.get(a, []) if i < self.end and self.d.age[i] is not None]
        return (at - sorted(born)[len(born) // 2]) / DAY if born else None

    def newness(self, a, at):
        x = self.age(a, at)
        return None if x is None else ramp(x, self.p["new0"], self.p["new1"])

    def material(self, total):
        return ramp(total / 100, self.p["material0"], self.p["material1"])

    def _allocation(self, acc, hours):
        """Связи вход->выход: каждый тиын один раз, сначала поздние входы; возврат сначала гасит вход того же плательщика."""
        d, W = self.d, hours * H
        ins, outs = self.inn(acc), self.out(acc)
        left, links, back = {}, defaultdict(float), defaultdict(float)

        def spread(I, J, into):
            a, b = sum(left[i] for i in I), sum(need[j] for j in J)
            if a <= 1e-9 or b <= 1e-9:
                return
            m, A, B = min(a, b), {i: left[i] / a for i in I}, {j: need[j] / b for j in J}
            for i in I:
                for j in J:
                    into[i, j] += m * A[i] * B[j]
            for i in I:
                left[i] -= m * A[i]
            for j in J:
                need[j] -= m * B[j]

        k = 0
        for t in sorted({d.t[j] for j in outs}):
            while k < len(ins) and d.t[ins[k]] < t:
                left[ins[k]] = float(d.a[ins[k]]); k += 1
            need = {j: float(d.a[j]) for j in outs if d.t[j] == t}
            live = [i for i in left if t - d.t[i] <= W and left[i] > 1e-9]
            times = sorted({d.t[i] for i in live}, reverse=True)
            for payer in sorted({d.r[j] for j in need}):
                for past in times:
                    spread([i for i in live if d.t[i] == past and d.s[i] == payer], [j for j in need if d.r[j] == payer], back)
            for past in times:
                spread([i for i in live if d.t[i] == past], list(need), links)
        return dict(links), dict(back)

    # --- К1
    def _passed(self, i):
        """(доля ушедшего с учётом задержки, выполненность условия) для входа i."""
        d, acc = self.d, self.d.r[i]
        links, back = self.allocation(acc, self.p["delay0"])
        mine = [(v, ramp(d.t[j] - d.t[i], self.p["delay0"] * H, self.p["delay1"] * H)) for (a, j), v in links.items() if a == i]
        moved = sum(v for v, _ in mine)
        by_link, timely = moved / d.a[i], sum(v * q for v, q in mine) / moved if moved > 1e-9 else 0.0
        w = self.p["delay1"] * H
        near = lambda k: abs(d.t[k] - d.t[i]) <= w
        ins = sum(d.a[k] for k in self.inn(acc) if near(k)) - sum(v for (a, _), v in back.items() if near(a))
        outs = [j for j in self.out(acc) if 0 < d.t[j] - d.t[i] <= w]
        out = sum(d.a[j] for j in outs) - sum(v for (_, j), v in back.items() if j in outs)
        own_left = d.a[i] - sum(v for (a, _), v in back.items() if a == i)
        pool = min(1.0, out / ins) * own_left / d.a[i] if ins > 1e-6 else 0.0
        share = min(1.0, max(by_link, pool))
        go = lambda x: ramp(x, self.p["pass0"], self.p["pass1"])
        return share, max(go(by_link) * timely, go(pool)) * self.material(sum(d.a[k] for k in self.inn(acc) if near(k)))

    def nexts(self, i):
        links, _ = self.allocation(self.d.r[i], self.p["delay0"])
        return [j for (a, j), v in links.items() if a == i and v > 0]

    def prevs(self, j):
        links, _ = self.allocation(self.d.s[j], self.p["delay0"])
        return [i for (i, b), v in links.items() if b == j and v > 0]

    def covered(self, j, sources=None):
        """Доля операции j, оплаченная входами, которые ушли дальше."""
        links, _ = self.allocation(self.d.s[j], self.p["delay0"])
        return min(1.0, sum(v for (i, b), v in links.items() if b == j and self.passed(i)[1] > 0) / self.d.a[j])

    def funded(self, j):
        """Доля операции j, оплаченная недавними поступлениями, даже если они переслены не полностью; связь слабеет от 6 к 12 ч."""
        d, p = self.d, self.p
        links, _ = self.allocation(d.s[j], p["delay0"])
        return min(1.0, sum(v * ramp(d.t[j] - d.t[i], p["delay0"] * H, p["delay1"] * H) for (i, b), v in links.items() if b == j) / d.a[j])

    def regular_pair(self, i, days, times):
        """Контрсигнал: та же пара, сумма ±20%, times разных дней, первый не менее days назад, деньги не пересылались."""
        d = self.d
        old = [k for k in self.out(d.s[i]) if d.r[k] == d.r[i] and d.t[k] < d.t[i] - DAY and abs(d.a[k] / d.a[i] - 1) <= .2 and self.passed(k)[0] < self.p["pass0"]]
        return len({d.t[k] // DAY for k in old}) >= times and d.t[i] - min(d.t[k] for k in old) >= days * DAY

    def transit(self, x):
        """Все отрезки из 2 или 3 переводов, содержащие x. Длиннее не нужно: факт «два посредника» уже полон."""
        d, p = self.d, self.p
        seg = {(x, j) for j in self.nexts(x)} | {(i, x) for i in self.prevs(x)}
        seg |= {(x, j, k) for j in self.nexts(x) for k in self.nexts(j)} | {(i, x, j) for i in self.prevs(x) for j in self.nexts(x)}
        seg |= {(h, i, x) for i in self.prevs(x) for h in self.prevs(i)}
        found = []
        for s in sorted(seg):
            fit = min(self.passed(i)[1] for i in s[:-1])
            need_cover = list(s[1:-1]) + ([x] if s[-1] == x else [])
            for j in need_cover:
                fit = min(fit, ramp(self.covered(j), p["cover0"], p["cover1"]))
            if fit <= 0:
                continue
            mids = [d.r[i] for i in s[:-1]]
            fresh = [self.newness(m, d.t[i]) for m, i in zip(mids, s)]
            facts = [("два посредника подряд", float(len(mids) >= 2)),
                     ("каждый шаг не дольше часа", min(ramp(d.t[b] - d.t[a], p["fast0"] * H, p["fast1"] * H) for a, b in zip(s, s[1:]))),
                     ("посредники новые", None if None in fresh and 0.0 not in fresh else min(f for f in fresh if f is not None))]
            counter = self.regular_pair(s[0], 14, 2)
            c = self.make("transit", facts, fit, counter, s, 2)
            c["cover"] = 0.0 if s[0] == x else self.covered(x)
            found.append(c)
        return found

    def make(self, name, facts, fit, counter, ops, need):
        lo, hi = self.p[name + "_lo"], self.p[name + "_hi"]
        total = lambda unknown: sum(unknown if f is None else f for _, f in facts)
        k = fit * (self.p["counter"] if counter else 1)
        if name == "series":
            h, t, q, new = (f for _, f in facts)
            z = lambda h, t: new * (lo * max(h, t) + (hi - lo) * t * (1 + h * q) / 2) * k
            return dict(name=name, facts=facts, fit=fit, counter=counter, ops=tuple(ops), s=z(h or 0, t or 0), up=z(1 if h is None else h, self.now if t is None else t), support=1.0, cover=0.0)
        s = (lo + (hi - lo) * total(0) / len(facts)) * k
        up = (lo + (hi - lo) * total(1) / len(facts)) * k
        return dict(name=name, facts=facts, fit=fit, counter=counter, ops=tuple(ops), s=s, up=up, support=1.0 if need == 0 else min(1.0, total(0) / need), cover=0.0)

    # --- К2
    def ring(self, x):
        d, best = self.d, None
        closers = [x] if self.cut < INF else self.ring_index().get(x, [])
        for j in closers:
            for path, fit in d.rings(j):
                if x not in path:
                    continue
                facts = [("вернулось не менее 95%", ramp(d.a[path[-1]] / d.a[path[0]], .90, .95)),
                         ("весь маршрут не дольше суток", ramp(d.t[path[-1]] - d.t[path[0]], 48 * H, 24 * H))]
                c = self.make("ring", facts, fit * self.material(d.a[path[0]]), False, path, 0)
                c["cover"] = 0.0 if x == path[0] else 1.0
                if best is None or c["s"] > best["s"]:
                    best = c
        return best

    def ring_index(self):
        if not hasattr(self, "_ri"):
            self._ri = defaultdict(list)
            for j in range(self.end):
                for x in {k for path, _ in self.d.rings(j) for k in path}:
                    self._ri[x].append(j)
        return self._ri

    # --- К3
    def _windows(self, acc):
        d, p, ins = self.d, self.p, self.inn(acc)
        links, _ = self.allocation(acc, 72)
        out = []
        for k, first in enumerate(ins):
            G = [i for i in ins[k:] if d.t[i] - d.t[first] <= 48 * H]
            payers = len({d.s[i] for i in G})
            if payers < 4:
                continue
            last, total = d.t[G[-1]], sum(d.a[i] for i in G)
            use = {(i, j): v for (i, j), v in links.items() if i in set(G) and d.t[j] <= last + 24 * H}
            moved = sum(use.values())
            fit = ramp(payers, 3, 5) * ramp(moved / total, p["pass0"], p["pass1"]) * self.material(total)
            if fit <= 0:
                continue
            to = defaultdict(float)
            for (_, j), v in use.items():
                to[d.r[j]] += v
            top = max(sorted(to), key=lambda a: to[a])
            known = self.paid_before(acc, top, d.t[first], to[top])
            old = [i for i in ins if d.t[i] <= d.t[first] - 14 * DAY and self.passed(i)[0] < p["pass0"]]
            counter = any(len({d.s[i] for i in old if 0 <= d.t[i] - d.t[o] <= 48 * H}) >= 5 for o in old)
            facts = [("сборщик новый", self.newness(acc, last)), ("почти всё ушло одному новому получателю", 0.0 if known else ramp(to[top] / moved, .80, .90))]
            outs = sorted({j for _, j in use})
            c = self.make("collect", facts, fit, counter, sorted(G + outs), 2)
            c["outs"] = {j: sum(v for (_, b), v in use.items() if b == j) / d.a[j] for j in outs}
            out.append(c)
        return out

    def collect(self, x):
        best = None
        for acc, leg in ((self.d.r[x], "in"), (self.d.s[x], "out")):
            for w in self.windows(acc):
                if x not in w["ops"] or (leg == "out") != (x in w["outs"]):
                    continue
                c = dict(w)
                if leg == "out":
                    c["cover"] = min(1.0, w["outs"][x]); q = ramp(c["cover"], self.p["cover0"], self.p["cover1"])
                    c["s"] *= q; c["up"] *= q
                if best is None or c["s"] > best["s"]:
                    best = c
        return best

    def paid_before(self, sender, receiver, before, amount):
        """Получатель прежний, если ранее ему ушло не менее 10% того, что уходит сейчас: символический платёж привычности не создаёт."""
        d = self.d
        return sum(d.a[j] for j in self.out(sender) if d.r[j] == receiver and d.t[j] < before) >= self.p["past"] * amount

    # --- К4
    def series(self, x):
        d, p, own = self.d, self.p, self.out(self.d.s[x])
        best = None
        for first in own:
            if not 0 <= d.t[x] - d.t[first] <= H:
                continue
            w = [j for j in own if 0 <= d.t[j] - d.t[first] <= H]
            fit = ramp(len(w), 2, 4) * self.material(sum(d.a[j] for j in w))
            if x not in w or fit <= 0:
                continue
            c = self.make("series", self.series_facts(own, w), fit, False, w, 0)
            if best is None or c["s"] > best["s"]:
                best = c
        return best

    def series_facts(self, own, w):
        """Отклонения серии w от поведения самого счёта. None — истории меньше трёх дней, оценить нельзя."""
        d = self.d; start = d.t[w[0]]
        total, now = sum(d.a[j] for j in w), sum(self.night(d.t[j]) for j in w) / len(w)
        other = [j for j in own if d.t[j] < start - 12 * H or d.t[j] > d.t[w[-1]] + 12 * H]    # без того же эпизода
        days = defaultdict(list)
        for j in other:
            days[d.t[j] // DAY].append(j)
        known, similar = len(days) >= 3, set()
        for j in other:
            g = [k for k in other if 0 <= d.t[k] - d.t[j] <= H]
            if 2 * len(g) >= len(w) and sum(d.a[k] for k in g) >= self.p["past"] * total:
                similar.add(d.t[j] // DAY)
        frequency = 1 - min(1.0, len(similar) / 2) if known else None
        usual = sum(max(self.night(d.t[j]) for j in day) for day in days.values()) / len(days) if days else 0
        time = 0.0 if now == 0 else now * (1 - min(1.0, 2 * usual)) if known else None
        to = defaultdict(int)
        for j in w:
            to[d.r[j]] += d.a[j]
        strangers = sum(v for r, v in to.items() if not self.paid_before(d.s[w[0]], r, start, v)) / total
        self.now = now
        return [("частота непривычна для счёта", frequency), ("время непривычно для счёта", time), ("интенсивность", ramp(len(w), 4, 8)), ("доля новых получателей", strangers)]

    @staticmethod
    def night(t):
        h = (t % DAY) / H
        return h - 23 if h >= 23 else 1.0 if h <= 5 else max(0.0, (7 - h) / 2)

    # --- К5
    def threshold(self, x):
        d, p, best = self.d, self.p, None
        pair = [j for j in self.out(d.s[x]) if d.r[j] == d.r[x]]
        for limit in LIMITS:
            q = lambda j: ramp(d.a[j] / (limit * 100), p["band"] - .01, p["band"]) if d.a[j] < limit * 100 else 0.0
            same = [j for j in pair if q(j) > 0]
            if x not in same:
                continue
            for first in same:
                w = [j for j in same if 0 <= d.t[j] - d.t[first] <= DAY]
                if x not in w:
                    continue
                fit = ramp(len(w), 2, 3) * min(q(j) for j in w) * self.material(sum(d.a[j] for j in w))
                if fit <= 0:
                    continue
                known = self.paid_before(d.s[x], d.r[x], d.t[w[0]], sum(d.a[j] for j in w))
                old = [j for j in same if d.t[j] < d.t[w[0]] - DAY]
                counter = len({d.t[j] // DAY for j in old}) >= 2 and d.t[w[0]] - d.t[old[0]] >= 14 * DAY
                c = self.make("threshold", [("пять и более переводов", ramp(len(w), 3, 5)), ("раньше этой паре не платили", 0.0 if known else 1.0)], fit, counter, w, 0)
                if best is None or c["s"] > best["s"]:
                    best = c
        return best

    # --- К6
    def size(self, x, same_plan):
        """(сила, известная по истории; полная сила; r; число операций сравнения)"""
        d, p = self.d, self.p
        rest = sorted(d.a[j] for j in self.out(d.s[x]) if j != x and j not in same_plan)
        w = min(1.0, len(rest) / 3)
        hist, r = 0.0, None
        if rest:
            m = len(rest)
            med = (rest[m // 2] + rest[(m - 1) // 2]) / 2
            r = d.a[x] / med
            hist = p["amount_hi"] * self.material(d.a[x]) * min(1.0, max(0.0, math.log(r / p["ratio"]) / math.log(p["ratio_span"])))
        counter = any(d.r[j] == d.r[x] and d.t[x] - d.t[j] >= 7 * DAY and abs(d.a[j] / d.a[x] - 1) <= .2 for j in self.out(d.s[x]) if d.t[j] < d.t[x])
        k = p["counter"] if counter else 1.0
        none = p["no_history"] * ramp(d.a[x] / 100, p["large0"], p["large1"])
        return dict(known=w * hist * k, full=(w * hist + (1 - w) * none) * k, ratio=r, n=len(rest), counter=counter)

    def size_range(self, x, same_plan):
        """К6 при удалении любой одной операции истории: насколько вывод держится на одной строке."""
        base = self.size(x, same_plan)
        rest = [j for j in self.out(self.d.s[x]) if j != x and j not in same_plan]
        z = [base["full"]] + [self.size(x, set(same_plan) | {j})["full"] for j in rest] if len(rest) > 3 else [base["full"]]
        return min(z), max(z)

    def linked_inflow(self, x):
        """Нейтральная отметка без баллов: ранее пришла почти такая же крупная сумма, а между ними счёт почти ничего не тратил.
        Окно 12 ч – 14 дней: более быстрые случаи разбирает К1."""
        d, out = self.d, []
        for i in self.inn(d.s[x]):
            wait = d.t[x] - d.t[i]
            if self.p["delay0"] * H < wait <= 14 * DAY and d.a[i] >= self.p["material1"] * 100 and .9 <= d.a[x] / d.a[i] <= 1:
                spent = sum(d.a[j] for j in self.out(d.s[x]) if d.t[i] < d.t[j] < d.t[x])
                came = sum(d.a[j] for j in self.inn(d.s[x]) if j != i and d.t[i] <= d.t[j] < d.t[x])
                if max(spent, came) <= .1 * d.a[i]:
                    out.append(dict(inflow=i, share=d.a[x] / d.a[i], days=wait / DAY, spent_between=spent / d.a[i]))
        return out

    def score(self, x):
        """Полный разбор одной операции в этом срезе."""
        if self.d.s[x] == self.d.r[x]:
            return dict(R=0.0, parts={}, F=0.0, B=0.0, B_known=0.0, rho=1.0, lo=0.0, hi=0.0, up=0.0, criteria={}, size=None, flow=None)
        c4, c5 = self.series(x), self.threshold(x)
        plan = set(c4["ops"] if c4 else ()) | set(c5["ops"] if c5 else ())
        c6 = self.size(x, plan)
        s4, s5 = (c["s"] if c else 0.0 for c in (c4, c5))
        k6, f6 = c6["known"], c6["full"]
        # Темп и размер независимы, только пока операция оплачена своими деньгами: раздача чужих объясняет оба
        joint = lambda cover: blend(s4, k6, cover)
        behaviour = lambda cover: max(s5, joint(cover))
        paid = max(self.covered(x), self.funded(x))                                                 # чужие деньги остаются чужими при любом выбранном отрезке
        flows = [dict(c, cover=max(c["cover"], paid)) for c in (*self.transit(x), self.ring(x), self.collect(x)) if c]
        none, best = max(behaviour(paid), f6), None
        for c in flows:
            rho, own = 1 - (1 - c["cover"]) * c["support"], behaviour(c["cover"])
            r = max(blend(c["s"], own, rho), f6)
            if best is None or r > best["R"]:
                best = dict(R=r, c=c, rho=rho, cover=c["cover"])
        F = best["c"]["s"] if best else 0.0
        if best is None or none > best["R"]:                                   # вариант «потока нет»: балл дают только действия отправителя
            best = dict(R=none, c=None, rho=1.0, cover=paid)
        known = behaviour(best["cover"]); full = max(known, f6)
        mixed = blend(F, known, best["rho"]) if best["c"] else known
        parts = defaultdict(float)
        if full >= mixed and full > known:
            parts["size"] = full
        else:
            fx, bx = split(F, known, best["rho"]) if best["c"] else (0.0, known)
            if fx: parts[best["c"]["name"]] += fx
            if bx:
                if s5 >= joint(best["cover"]): parts["threshold"] += bx
                else:
                    a, b = split(s4, k6, best["cover"])
                    if a: parts["series"] += bx * a / joint(best["cover"])
                    if b: parts["size"] += bx * b / joint(best["cover"])
        up_b = max(c5["up"] if c5 else 0, blend(c4["up"] if c4 else 0, k6, 0.0), f6)
        up = max([up_b] + [blend(c["up"], max(c5["up"] if c5 else 0, blend(c4["up"] if c4 else 0, k6, 0)), c["cover"]) for c in flows])
        return dict(R=100 * best["R"], parts={k: 100 * v for k, v in parts.items()}, F=F, B=full, B_known=known, rho=best["rho"],
                    lo=100 * max(F, full), hi=100 * max(blend(F, known, 0.0), full), up=100 * max(up, best["R"]),
                    criteria=dict(series=c4, threshold=c5, **{c["name"]: c for c in sorted(flows, key=lambda c: (c is best["c"], c["s"]))}), size=c6, flow=best["c"]["name"] if best["c"] else None)


def level(r):
    return "High" if r >= 70 else "Medium" if r >= 40 else "Low"


def accounts(d, retro, moment, view):
    """Собственные действия (срез на момент) и подтверждённый контекст получателя (ретроспектива) раздельно."""
    out = {}
    for a in sorted({*d.s, *d.r}):
        own = [(moment[i]["R"], i) for i in d.out.get(a, [])]
        ends = []
        for i in d.inn.get(a, []):
            for name, c in retro[i]["criteria"].items():
                if not c or name == "series" or c["s"] <= 0:
                    continue
                last = c["ops"][-1] == i if name in ("transit", "ring") else True if name == "threshold" else i in c["outs"]
                if last and view.passed(i)[0] < d.p["pass0"]:
                    ends.append((c["s"], i, name, c))
        ctx, facts = 0.0, []
        if ends:
            ids = {i for _, i, _, _ in ends}
            total = sum(d.a[i] for i in d.inn[a])
            ring = any(n == "ring" and d.s[c["ops"][0]] == a for _, _, n, c in ends)
            top = max(ends)[1]
            facts = [("несколько независимых ветвей или возврат своих денег", 1.0 if ring else ramp(len({d.s[i] for i in ids}), 1, 2)),
                     ("почти все поступления из схем", ramp(sum(d.a[i] for i in ids) / total, .50, .90) if len(d.inn[a]) >= 3 else None),
                     ("счёт новый", view.newness(a, d.t[top]))]
            lo, hi = d.p["context_lo"], d.p["context_hi"]
            ctx = 100 * (lo + (hi - lo) * sum(f or 0 for _, f in facts) / 3) * min(1.0, max(ends)[0] / .75)
        o = max(own)[0] if own else None
        out[a] = dict(own=o, own_count=sum(r >= 40 for r, _ in own), sent=len(own), context=ctx, facts=facts, R=max(o or 0.0, ctx),
                      in_scheme=bool(ends) or any(retro[i]["F"] > 0 for i in d.out.get(a, []) + d.inn.get(a, [])))
    return out


def read(path):
    return list(csv.DictReader(open(path, encoding="utf-8-sig")))


def run(rows, params=None, with_moment=True, with_accounts=True):
    d = Data(rows, params)
    v = View(d)
    retro = [v.score(i) for i in range(d.n)]
    moment = [View(d, d.t[i]).score(i) for i in range(d.n)] if with_moment else None
    return d, retro, moment, accounts(d, retro, moment, v) if with_moment and with_accounts else None
