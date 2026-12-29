"""Быстрый расчёт редакции 9 (AU-01). Правила, пороги и формулы берутся из trace_v9, здесь меняется только способ поиска.

Прежнее ядро для каждой операции заново раскладывает деньги счёта и строит все окна. Но раскладка зависит только от прошлого:
для среза на момент t она равна началу полной раскладки. Поэтому каждый счёт раскладывается один раз, а срез читает начало списка.

Совпадение нужно до последнего знака, поэтому слагаемые складываются в том же порядке, что и в прежнем ядре:
сумма дробных чисел зависит от порядка. Проверка — tests_aml/test_v9_fast.py: связи, баллы, тексты и таблицы сравниваются с trace_v9.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right, insort
from collections import defaultdict
from itertools import accumulate
from types import FunctionType, SimpleNamespace

from trace_v9 import engine, explain
from trace_v9.core import DAY, H, INF, LIMITS, Data, View, ramp

EPS = 1e-9
MARGIN = 1.0                                         # секунда запаса при поиске границ; точное условие проверяется отдельно


def _split_equal(items, key):
    """Подряд идущие элементы с одинаковым ключом."""
    out = []
    for x in items:
        if out and key(out[-1][-1]) == key(x): out[-1].append(x)
        else: out.append([x])
    return out


class _Book:
    """Раскладка денег одного счёта: те же действия и тот же порядок, что в View._allocation, но один раз на весь файл."""

    def __init__(self, d: FastData, acc: str, hours: float):
        window, ins, outs = hours * H, d.inn.get(acc, []), d.out.get(acc, [])
        self.links, self.back = [], []                               # (вход, выход, сумма) в порядке появления
        self.links_t, self.links_at, self.back_t, self.back_at = [], [0], [], [0]      # время группы и где она начинается
        left, live, k = {}, {}, 0                                    # live: время входа -> входы с остатком

        def spread(I, J, need, into):
            a, b = sum([left[i] for i in I]), sum([need[j] for j in J])
            if a <= EPS or b <= EPS: return
            m, A, B = min(a, b), [left[i] / a for i in I], [need[j] / b for j in J]
            for i, x in zip(I, A):
                part = m * x
                for j, y in zip(J, B): into.append((i, j, part * y))
            for i, x in zip(I, A): left[i] -= m * x
            for j, y in zip(J, B): need[j] -= m * y

        for J in _split_equal(outs, lambda j: d.t[j]):
            t = d.t[J[0]]
            while k < len(ins) and d.t[ins[k]] < t:
                left[ins[k]] = float(d.a[ins[k]]); live.setdefault(d.t[ins[k]], []).append(ins[k]); k += 1
            for past in list(live):                                  # истёкшие и пустые входы больше не понадобятся
                live[past] = [i for i in live[past] if left[i] > EPS] if t - past <= window else []
                if not live[past]: del live[past]
            need, times = {j: float(d.a[j]) for j in J}, sorted(live, reverse=True)
            for payer in sorted({d.r[j] for j in J}):
                pair = d.pairs.get((payer, acc))
                if pair is None: continue
                mine = [j for j in J if d.r[j] == payer]
                own = [i for i in pair.ops[bisect_left(pair.t, t - window - MARGIN):bisect_left(pair.t, t)] if t - d.t[i] <= window and left[i] > EPS]
                for I in reversed(_split_equal(own, lambda i: d.t[i])): spread(I, mine, need, self.back)
            for past in times:
                if sum(need.values()) <= EPS: break
                spread(live[past], J, need, self.links)
            if len(self.back) > self.back_at[-1]: self.back_t.append(t); self.back_at.append(len(self.back))
            if len(self.links) > self.links_at[-1]: self.links_t.append(t); self.links_at.append(len(self.links))
        self.by_in, self.by_out, self.back_in = defaultdict(list), defaultdict(list), defaultdict(list)
        for i, j, v in self.links: self.by_in[i].append((j, v)); self.by_out[j].append((i, v))
        for i, j, v in self.back: self.back_in[i].append((j, v))

    def links_until(self, t): return self.links_at[bisect_right(self.links_t, t)]
    def back_until(self, t): return self.back_at[bisect_right(self.back_t, t)]


class _Ops:
    """Операции в порядке времени и накопленные суммы: сумма любого отрезка без перебора."""

    def __init__(self, d, ops):
        self.ops, self.t, self.cum = ops, [d.t[i] for i in ops], [0, *accumulate(d.a[i] for i in ops)]

    def total(self, a, b): return self.cum[b] - self.cum[a]


class _Sent(_Ops):
    """Исходящие счёта с днями и ночным временем для К4."""

    def __init__(self, d, ops):
        super().__init__(d, ops)
        self.night, self.day = [View.night(t) for t in self.t], [t // DAY for t in self.t]
        self.starts = [k for k in range(len(ops)) if k == 0 or self.day[k] != self.day[k - 1]]
        self.first_same = [bisect_left(self.t, t) for t in self.t]
        self.hour_end = [bisect_right(self.t, H, key=lambda x, t=t: x - t) for t in self.t]

    def day_peaks(self, a, b):
        """Самое ночное время каждого дня на отрезке [a, b)."""
        if a >= b: return []
        k = bisect_right(self.starts, a) - 1; out = []
        while k < len(self.starts) and self.starts[k] < b:
            end = self.starts[k + 1] if k + 1 < len(self.starts) else len(self.ops)
            out.append(max(self.night[max(a, self.starts[k]):min(b, end)])); k += 1
        return out


class _Shares(dict):
    """Доли выводов окна К3. to — сколько ушло каждому получателю, в порядке появления: нужно тексту объяснения."""
    to: tuple = ()


class FastData(Data):
    """Данные прежнего ядра плюс заготовки, общие для всех срезов."""

    def __init__(self, rows, params=None):
        super().__init__(rows, params)
        if any(a > b for a, b in zip(self.t, self.t[1:])):
            raise ValueError("Нарушен порядок времени: операции записаны в разном виде. Передайте данные через проверку M01 и нормализацию M02.")
        found = defaultdict(list)
        for ops in self.out.values():
            for i in ops: found[self.s[i], self.r[i]].append(i)
        self.pairs = {k: _Ops(self, v) for k, v in found.items()}
        self._books, self._sent, self._got, self._memo, self._near, self._moving, self._collect = {}, {}, {}, {}, {}, {}, {}
        self._full = None

    @property
    def full(self) -> FastView:
        if self._full is None: self._full = FastView(self)
        return self._full

    def book(self, acc, hours):
        if (acc, hours) not in self._books: self._books[acc, hours] = _Book(self, acc, hours)
        return self._books[acc, hours]

    def sent(self, acc):
        if acc not in self._sent: self._sent[acc] = _Sent(self, self.out.get(acc, []))
        return self._sent[acc]

    def got(self, acc):
        if acc not in self._got: self._got[acc] = _Ops(self, self.inn.get(acc, []))
        return self._got[acc]

    def ordered(self, kind, acc, n, value):
        """Упорядоченные значения первых n исходящих. Срезы идут вперёд, поэтому список дополняется, а не строится заново."""
        ops = self.out.get(acc, []); key = (kind, acc, n == len(ops)); have, values = self._moving.get(key, (0, []))
        if have > n: have, values = 0, []
        if n - have > 32: values = sorted(values + [x for i in ops[have:n] if (x := value(i)) is not None])
        else:
            for i in ops[have:n]:
                if (x := value(i)) is not None: insort(values, x)
        self._moving[key] = (n, values)
        return values

    def rings(self, j):
        if j in self._rings: return self._rings[j]
        p, found, origin, t, a = self.p, [], self.r[j], self.t, self.a

        def fit(prev, nxt):
            x = a[nxt] / a[prev]
            return ramp(x, .75, .85) * ramp(x, 1.10, 1.02)

        def back(path, q):
            head = path[0]; got = self.got(self.s[head])
            for i in got.ops[bisect_left(got.t, t[j] - 72 * H - MARGIN):bisect_left(got.t, t[head])]:
                if not (t[i] < t[head] and t[j] - t[i] <= 72 * H): continue
                f = min(q, fit(i, head))
                if f <= 0 or a[i] / 100 <= p["material0"]: continue
                if self.s[i] == origin:
                    if len(path) >= 2: found.append(((i, *path), f))
                elif len(path) < 4 and self.s[i] not in {self.r[k] for k in path} | {self.s[k] for k in path}: back((i, *path), f)

        if self.s[j] != origin: back((j,), 1.0)
        self._rings[j] = found
        return found


class FastView(View):
    """Срез прежнего ядра. Переопределён только поиск; score, transit, ring и make — исходные."""

    def __init__(self, d: FastData, cut=INF):
        self.d, self.p, self.cut, self.end = d, d.p, cut, bisect_right(d.t, cut)
        self._passed_here, self._covered_here, self._funded_here, self._windows_here = {}, {}, {}, {}

    # --- деньги
    def allocation(self, acc, hours):
        b = self.d.book(acc, hours)
        return ({(i, j): v for i, j, v in b.links[:b.links_until(self.cut)]}, {(i, j): v for i, j, v in b.back[:b.back_until(self.cut)]})

    def windows(self, acc): return self._windows(acc)

    def passed(self, i):
        if i not in self._passed_here: self._passed_here[i] = self._passed(i)
        return self._passed_here[i]

    def _passed(self, i):
        d, p, acc = self.d, self.p, self.d.r[i]
        t0, w, sent, got = d.t[i], p["delay1"] * H, d.sent(acc), d.got(acc); since = lambda t: t - t0
        near_a, near_b = bisect_left(got.t, -w, key=since), min(bisect_right(got.t, w, key=since), bisect_left(got.ops, self.end))
        seen = bisect_left(sent.ops, self.end)
        out_a, out_b = bisect_right(sent.t, 0, key=since), min(bisect_right(sent.t, w, key=since), seen)
        last = min(bisect_right(sent.t, w + p["delay0"] * H + MARGIN, key=since), seen)     # позже этой операции ничего не изменится
        key = (i, near_b, last)
        if key in d._memo: return d._memo[key]
        book = d.book(acc, p["delay0"])
        mine = [(v, ramp(d.t[j] - t0, p["delay0"] * H, p["delay1"] * H)) for j, v in book.by_in.get(i, ()) if j < self.end]
        moved = sum(v for v, _ in mine)
        by_link, timely = moved / d.a[i], sum(v * q for v, q in mine) / moved if moved > 1e-9 else 0.0
        until = min(self.cut, t0 + w + p["delay0"] * H + MARGIN)
        back = book.back[book.back_at[bisect_left(book.back_t, t0 - w - MARGIN)]:book.back_until(until)]
        incoming = got.total(near_a, near_b)
        ins = incoming - sum(v for a, _, v in back if abs(d.t[a] - t0) <= w)
        out = sent.total(out_a, out_b) - sum(v for _, j, v in back if 0 < d.t[j] - t0 <= w)
        own_left = d.a[i] - sum(v for j, v in book.back_in.get(i, ()) if j < self.end)
        pool = min(1.0, out / ins) * own_left / d.a[i] if ins > 1e-6 else 0.0
        share = min(1.0, max(by_link, pool))
        go = lambda x: ramp(x, p["pass0"], p["pass1"])
        d._memo[key] = share, max(go(by_link) * timely, go(pool)) * self.material(incoming)
        return d._memo[key]

    def nexts(self, i): return [j for j, v in self.d.book(self.d.r[i], self.p["delay0"]).by_in.get(i, ()) if j < self.end and v > 0]
    def prevs(self, j): return [i for i, v in self.d.book(self.d.s[j], self.p["delay0"]).by_out.get(j, ()) if v > 0]

    def covered(self, j, sources=None):
        if j not in self._covered_here:
            links = self.d.book(self.d.s[j], self.p["delay0"]).by_out.get(j, ())
            self._covered_here[j] = min(1.0, sum(v for i, v in links if self.passed(i)[1] > 0) / self.d.a[j])
        return self._covered_here[j]

    def funded(self, j):
        if j not in self._funded_here:
            d, p = self.d, self.p
            self._funded_here[j] = min(1.0, sum(v * ramp(d.t[j] - d.t[i], p["delay0"] * H, p["delay1"] * H) for i, v in d.book(d.s[j], p["delay0"]).by_out.get(j, ())) / d.a[j])
        return self._funded_here[j]

    # --- история счёта
    def age(self, a, at):
        d = self.d; born = d.ordered("age", a, bisect_left(d.out.get(a, []), self.end), lambda i: None if d.age[i] is None else d.t[i] - d.age[i] * DAY)
        return (at - born[len(born) // 2]) / DAY if born else None

    def paid_before(self, sender, receiver, before, amount):
        pair = self.d.pairs.get((sender, receiver))
        paid = pair.total(0, min(bisect_left(pair.t, before), bisect_left(pair.ops, self.end))) if pair else 0
        return paid >= self.p["past"] * amount

    def regular_pair(self, i, days, times):
        """Прежние платежи пары старше суток, поэтому их судьба в этом срезе уже окончательна и общая для всех срезов."""
        d, key = self.d, ("regular", i, days, times)
        if key not in d._memo:
            pair = d.pairs[d.s[i], d.r[i]]
            old = [k for k in pair.ops[:bisect_left(pair.t, d.t[i] - DAY)] if abs(d.a[k] / d.a[i] - 1) <= .2 and self.passed(k)[0] < self.p["pass0"]]
            d._memo[key] = len({d.t[k] // DAY for k in old}) >= times and d.t[i] - min(d.t[k] for k in old) >= days * DAY
        return d._memo[key]

    # --- К3
    def _regular_since(self, acc):
        """Самый ранний момент, к которому счёт уже получал от пяти плательщиков за 48 ч и не пересылал."""
        d, key = self.d, ("trade", acc)
        if key not in d._memo:
            old, best = [i for i in d.got(acc).ops if d.full.passed(i)[0] < self.p["pass0"]], INF
            for a, o in enumerate(old):
                payers = set()
                for i in old[a:]:
                    if d.t[i] - d.t[o] > 48 * H: break
                    payers.add(d.s[i])
                    if len(payers) >= 5: best = min(best, d.t[i]); break
            d._memo[key] = best
        return d._memo[key]

    def _payers(self, acc, k, end):
        """Число разных плательщиков среди поступлений [k, end). Больше пяти различать не нужно: ramp(x, 3, 5) уже равен 1."""
        d, key = self.d, ("payers", acc, k)
        if key not in d._memo:
            seen, places = set(), []
            for n, i in enumerate(d.got(acc).ops[k:], k):
                if d.s[i] not in seen:
                    seen.add(d.s[i]); places.append(n)
                    if len(places) == 5: break
            d._memo[key] = places
        return bisect_left(d._memo[key], end)

    def _window(self, acc, k):
        """Окно сбора, которое начинается с поступления k: всё, кроме списка операций."""
        if (acc, k) in self._windows_here: return self._windows_here[acc, k]
        self._windows_here[acc, k] = c = self._build_window(acc, k)
        return c

    def _build_window(self, acc, k):
        d, p, got = self.d, self.p, self.d.got(acc); first = got.t[k]; since = lambda t: t - first
        whole = bisect_right(got.t, 48 * H, key=since); end = min(whole, bisect_left(got.ops, self.end))
        payers = self._payers(acc, k, end)
        if payers < 4: return None
        last, total = got.t[end - 1], got.total(k, end); start = ramp(payers, 3, 5)
        if start * self.material(total) <= 0: return None
        sent, until = d.sent(acc), min(self.cut, last + 24 * H)
        if sent.total(bisect_right(sent.t, first), bisect_right(sent.t, until)) < (p["pass0"] - 1e-6) * total: return None      # ушло меньше порога даже без раскладки
        book = d.book(acc, 72); stop = book.links_until(until); full = self.cut == INF
        state = d._collect.get((acc, k, full))
        if state is None or state["at"] > stop: state = d._collect[acc, k, full] = dict(at=book.links_until(first), values=[], to=defaultdict(float), outs={})
        lo, hi, values, to, outs = got.ops[k], got.ops[whole - 1], state["values"], state["to"], state["outs"]
        for i, j, v in book.links[state["at"]:stop]:
            if lo <= i <= hi: values.append(v); to[d.r[j]] += v; outs[j] = None
        state["at"] = max(stop, state["at"]); moved = sum(values)
        fit = start * ramp(moved / total, p["pass0"], p["pass1"]) * self.material(total)
        if fit <= 0: return None
        peak = max(to.values()); top = min(a for a, v in to.items() if v == peak)
        known = self.paid_before(acc, top, first, to[top]); counter = self._regular_since(acc) <= first - 14 * DAY
        facts = [("сборщик новый", self.newness(acc, last)), ("почти всё ушло одному новому получателю", 0.0 if known else ramp(to[top] / moved, .80, .90))]
        c = self.make("collect", facts, fit, counter, (), 2); c["outs"] = {}
        return dict(c=c, k=k, end=end, last=last, outs=tuple(sorted(outs)), to=tuple(to.items()))

    def _share(self, acc, w, j):
        got = self.d.got(acc); lo, hi = got.ops[w["k"]], got.ops[w["end"] - 1]
        return sum(v for i, v in self.d.book(acc, 72).by_out.get(j, ()) if lo <= i <= hi) / self.d.a[j]

    def collect(self, x):
        d, p, t, best = self.d, self.p, self.d.t[x], None
        for acc, leg in ((d.r[x], "in"), (d.s[x], "out")):
            got = d.got(acc)
            for k in range(bisect_left(got.t, t - (48 if leg == "in" else 72) * H - MARGIN), bisect_right(got.t, t)):
                if (w := self._window(acc, k)) is None: continue
                if leg == "in":
                    if not got.ops[k] <= x <= got.ops[w["end"] - 1]: continue
                    s = w["c"]["s"]
                else:
                    if not (got.t[k] < t <= w["last"] + 24 * H) or (at := bisect_left(w["outs"], x)) == len(w["outs"]) or w["outs"][at] != x: continue
                    cover = min(1.0, self._share(acc, w, x)); q = ramp(cover, p["cover0"], p["cover1"]); s = w["c"]["s"] * q
                if best is None or s > best[0]: best = (s, acc, w, None if leg == "in" else (cover, q))
        if best is None: return None
        s, acc, w, out = best; c = dict(w["c"]); shares = _Shares((j, self._share(acc, w, j)) for j in w["outs"]); shares.to = w["to"]
        c["ops"], c["outs"] = tuple(sorted([*d.got(acc).ops[w["k"]:w["end"]], *w["outs"]])), shares
        if out: c["cover"] = out[0]; c["s"] *= out[1]; c["up"] *= out[1]
        return c

    # --- К4
    def series(self, x):
        d, acc = self.d, self.d.s[x]; sent = d.sent(acc); t = d.t[x]; seen = bisect_left(sent.ops, self.end); best = None; done = None
        for k in range(bisect_left(sent.t, t - H - MARGIN), bisect_right(sent.t, t)):
            if not 0 <= t - sent.t[k] <= H: continue
            a, b = sent.first_same[k], min(sent.hour_end[k], seen)
            if (a, b) == done: continue                                              # то же окно второй раз лучше не станет
            done = (a, b); fit = ramp(b - a, 2, 4) * self.material(sent.total(a, b))
            if fit <= 0: continue
            c = self.make("series", self._series_facts(acc, a, b, seen), fit, False, (), 0)
            if best is None or c["s"] > best[0]["s"]: best = (c, a, b)
        return dict(best[0], ops=tuple(sent.ops[best[1]:best[2]])) if best else None

    def _series_facts(self, acc, a, b, seen):
        d, key = self.d, ("series", acc, a, b, seen)
        if key not in d._memo:
            sent, n = d.sent(acc), b - a; total, now = sent.total(a, b), sum(sent.night[a:b]) / n
            before, after = bisect_left(sent.t, sent.t[a] - 12 * H), min(bisect_right(sent.t, sent.t[b - 1] + 12 * H), seen)
            days, usual = self._usual(acc, before, after, seen); known = days >= 3
            frequency = 1 - min(1.0, self._similar(sent, before, after, seen, n, self.p["past"] * total) / 2) if known else None
            time = 0.0 if now == 0 else now * (1 - min(1.0, 2 * usual)) if known else None
            d._memo[key] = now, [("частота непривычна для счёта", frequency), ("время непривычно для счёта", time), ("интенсивность", ramp(n, 4, 8)), ("доля новых получателей", self._strangers(acc, a)[n - 1] / total)]
        self.now, facts = d._memo[key]
        return facts

    def _usual(self, acc, before, after, seen):
        d, key = self.d, ("usual", acc, before, after, seen)
        if key not in d._memo:
            sent = d.sent(acc); peaks = sent.day_peaks(0, before) + sent.day_peaks(after, seen)
            d._memo[key] = len(peaks), sum(peaks) / len(peaks) if peaks else 0
        return d._memo[key]

    @staticmethod
    def _similar(sent, before, after, seen, n, enough):
        """В скольких других днях была похожая серия. Больше двух считать незачем: частота уже привычна."""
        days = set()
        for a, b in ((0, before), (after, seen)):
            for k in range(a, b):
                if sent.day[k] in days: continue
                lo, hi = sent.first_same[k], min(sent.hour_end[k], b)
                if 2 * (hi - lo) >= n and sent.total(lo, hi) >= enough:
                    days.add(sent.day[k])
                    if len(days) == 2: return 2
        return len(days)

    def _strangers(self, acc, a):
        """Сколько ушло непривычным получателям, если серия начата операцией a: по одному итогу на каждую длину серии."""
        d, key = self.d, ("strangers", acc, a)
        if key not in d._memo:
            sent, past = d.sent(acc), self.p["past"]; start, to, paid, new, total, out = sent.t[a], defaultdict(int), {}, set(), 0, []
            for j in sent.ops[a:sent.hour_end[a]]:
                r = d.r[j]
                if r not in paid: pair = d.pairs[acc, r]; paid[r] = pair.total(0, bisect_left(pair.t, start))
                if r in new: total -= to[r]; new.discard(r)
                to[r] += d.a[j]
                if not paid[r] >= past * to[r]: total += to[r]; new.add(r)
                out.append(total)
            d._memo[key] = out
        return d._memo[key]

    # --- К5
    def threshold(self, x):
        d, p, s, r, t, best = self.d, self.p, self.d.s[x], self.d.r[x], self.d.t[x], None
        for limit in LIMITS:
            if d.a[x] >= limit * 100 or not (q := self._below(x, limit)) > 0: continue
            if (s, r, limit) not in d._near: d._near[s, r, limit] = self._near(s, r, limit)
            same, fits = d._near[s, r, limit]; seen = bisect_left(same.ops, self.end); done = None
            for k in range(bisect_left(same.t, t - DAY - MARGIN), bisect_right(same.t, t)):
                since = lambda u, first=same.t[k]: u - first
                if not 0 <= t - same.t[k] <= DAY: continue
                a, b = bisect_left(same.t, same.t[k]), min(bisect_right(same.t, DAY, key=since), seen)
                if (a, b) == done: continue
                done = (a, b); total = same.total(a, b); fit = ramp(b - a, 2, 3) * min(fits[a:b]) * self.material(total)
                if fit <= 0: continue
                first = same.t[a]; known, old = self.paid_before(s, r, first, total), bisect_left(same.t, first - DAY)
                counter = old > 0 and same.t[0] // DAY != same.t[old - 1] // DAY and first - same.t[0] >= 14 * DAY
                c = self.make("threshold", [("пять и более переводов", ramp(b - a, 3, 5)), ("раньше этой паре не платили", 0.0 if known else 1.0)], fit, counter, (), 0)
                if best is None or c["s"] > best[0]["s"]: best = (c, same.ops[a:b])
        return dict(best[0], ops=tuple(best[1])) if best else None

    def _below(self, j, limit): return ramp(self.d.a[j] / (limit * 100), self.p["band"] - .01, self.p["band"])

    def _near(self, s, r, limit):
        d = self.d; ops = [j for j in d.pairs[s, r].ops if d.a[j] < limit * 100 and self._below(j, limit) > 0]
        return _Ops(d, ops), [self._below(j, limit) for j in ops]

    # --- К6
    def size(self, x, same_plan):
        d, p, acc = self.d, self.p, self.d.s[x]; n = bisect_left(d.out.get(acc, []), self.end)
        values = d.ordered("amount", acc, n, lambda i: d.a[i])
        skipped = {j for j in same_plan if j < self.end and d.s[j] == acc and d.r[j] != acc} | {x}
        m, places, shift = n - len(skipped), [], {}
        for v in sorted(d.a[j] for j in skipped): places.append(bisect_left(values, v) + shift.get(v, 0)); shift[v] = shift.get(v, 0) + 1

        def nth(k):
            for q in places:
                if q <= k: k += 1
            return values[k]
        w = min(1.0, m / 3); hist, r = 0.0, None
        if m:
            med = (nth(m // 2) + nth((m - 1) // 2)) / 2; r = d.a[x] / med
            hist = p["amount_hi"] * self.material(d.a[x]) * min(1.0, max(0.0, math.log(r / p["ratio"]) / math.log(p["ratio_span"])))
        pair = d.pairs[acc, d.r[x]]
        counter = any(d.t[x] - d.t[j] >= 7 * DAY and abs(d.a[j] / d.a[x] - 1) <= .2 for j in pair.ops[:bisect_left(pair.t, d.t[x] - 7 * DAY + MARGIN)])
        k = p["counter"] if counter else 1.0
        none = p["no_history"] * ramp(d.a[x] / 100, p["large0"], p["large1"])
        return dict(known=w * hist * k, full=(w * hist + (1 - w) * none) * k, ratio=r, n=m, counter=counter)


class FastResult(engine.Result):
    """Тот же результат; карточки открывают срез быстрым способом."""

    def view(self, x, cut): return FastView(self.data, INF if cut == "retro" else self.data.t[x])


class _Totals:
    """Срез для текста о сборе: вместо тысяч связей — по одной строке на получателя с той же суммой и в том же порядке."""

    def __init__(self, view, c):
        d, outs = view.d, c["outs"]; first = next(i for i in c["ops"] if i not in outs); one = {}
        for j in outs: one.setdefault(d.r[j], j)
        self._view, self._links = view, {(first, one[r]): v for r, v in outs.to}

    def allocation(self, acc, hours): return self._links, {}
    def __getattr__(self, name): return getattr(self._view, name)


def _criterion(v, x, c):
    return explain.criterion(_Totals(v, c) if c["name"] == "collect" and isinstance(c["outs"], _Shares) else v, x, c)


def _components(items):
    """То же объединение и тот же порядок групп, что в engine._components, но без сравнения каждой группы с каждой."""
    groups, home = {}, {}
    for n, ops in enumerate(items):
        hit = sorted({home[i] for i in ops if i in home}); new = set(ops).union(*(groups.pop(g) for g in hit))
        groups[n] = new
        for i in new: home[i] = n
    return list(groups.values())


# Те же функции engine.py: исполняется их исходный код, но вместо Data, View и поиска групп он видит быстрые замены.
_space = {**vars(engine), "Data": FastData, "View": FastView, "Result": FastResult, "_components": _components, "ex": SimpleNamespace(**{**vars(explain), "criterion": _criterion})}
for _name in ("_schemes", "_ends", "analyze"):
    _f = getattr(engine, _name); _space[_name] = FunctionType(_f.__code__, _space, _name, _f.__defaults__, _f.__closure__)
analyze = _space["analyze"]
analyze.__doc__ = "Dataset -> Result. Тот же расчёт, что trace_v9.engine.analyze."


def work(ds) -> tuple[float, str, int]:
    """Грубая оценка времени в секундах до расчёта: (оценка, самый нагруженный счёт, число его операций).

    Время растёт не от размера файла, а от числа операций одного счёта за 48–72 ч и за час. Множители — замеры на одном компьютере."""
    d = FastData(ds.rows); total, worst = 0.0, (0.0, "", 0)
    for acc in {*d.out, *d.inn}:
        got, sent = d.got(acc).t, d.sent(acc); windows = sum(bisect_right(got, t + 48 * H) - k for k, t in enumerate(got))
        hour = sum(e - k for k, e in enumerate(sent.hour_end)); links = sum((bisect_left(got, t) - bisect_left(got, t - 72 * H)) ** 2 for t in sent.t)
        cost = 2e-5 * (windows + hour) + 4e-7 * links + 1e-4 * (len(got) + len(sent.ops)); total += cost; worst = max(worst, (cost, acc, len(got) + len(sent.ops)))
    return total, worst[1], worst[2]
