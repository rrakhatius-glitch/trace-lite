"""Деньги одного счёта: границы связи входа и выхода и три учётные модели. F-FR-02.

Операция известна с точностью до промежутка [start, end). Вход мог предшествовать выходу, если in.start < out.end,
и точно предшествовал, если in.end <= out.start.

Границы. Каждому допустимому порядку отвечает своя задача распределения. Все они вложены в одну: каждый вход происходит в начале
своего промежутка, каждый выход — в конце. Поэтому границы этой задачи и есть границы по всем порядкам. Доступные выходам входы
в ней вложены друг в друга, и вместо общей задачи потока достаточно условия Холла по начальным отрезкам времени:
    upper = min(вход, выход, наименьший остаток между ними)
    lower = max(0; выход + все более ранние выходы, которым этот вход недоступен − остаток на начало − все остальные доступные входы)
Для наборов операций точный ответ даёт жадный проход с двумя кошельками. Обе формулы сверены в тестах с network_simplex.

Учётные модели FIFO, LIFO и пропорция считаются в строгом порядке: входу верят в конце промежутка, выходу — в начале.
Операции с одинаковым временем образуют один лот; доля операции внутри лота показана диапазоном.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from decimal import Context, Decimal
from functools import cached_property
from typing import Iterable, Iterator

_CTX = Context(prec=60, Emin=-999_999_999, Emax=999_999_999)
_TINY = Decimal("1e-20")


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    start: int
    end: int
    amount: int


class Ledger:
    """opening=None: берётся need_strict — наименьший остаток, при котором возможен любой порядок одновременных операций."""

    def __init__(self, ins: Iterable[Entry], outs: Iterable[Entry], opening: int | None = None):
        self.ins, self.outs = {e.id: e for e in ins}, {e.id: e for e in outs}
        # вложенная задача: входы раньше всего, выходы позже всего; при равенстве выход идёт первым (вход ему недоступен)
        self.events = sorted([(o.end, 0, o) for o in self.outs.values()] + [(i.start, 1, i) for i in self.ins.values()], key=lambda r: r[:2])
        self._times = [r[:2] for r in self.events]
        self.place, self.balance, self.came, self.went = {}, [], [], []        # после события k: остаток без начального, сумма входов, сумма выходов
        came = went = 0
        for k, (_, kind, e) in enumerate(self.events):
            self.place[kind, e.id] = k
            if kind: came += e.amount
            else: went += e.amount
            self.balance.append(came - went); self.came.append(came); self.went.append(went)
        self.need_min = max(0, -min(self.balance, default=0))
        low = total = 0
        self.strict = sorted([(i.end, 0, i) for i in self.ins.values()] + [(o.start, 1, o) for o in self.outs.values()], key=lambda r: (*r[:2], r[2].start, r[2].end))
        for _, kind, e in self.strict: total += -e.amount if kind else e.amount; low = min(low, total)
        self.need_strict = -low
        if opening is not None and opening < self.need_min:
            raise ValueError(f"Начальный остаток {opening} тиынов противоречит файлу: нужно не меньше {self.need_min}.")
        self.opening = self.need_strict if opening is None else opening

    def order(self, i: str, o: str) -> str:
        a, b = self.ins[i], self.outs[o]
        return "before" if a.end <= b.start else "after" if a.start >= b.end else "unknown"

    # --- границы
    def _before(self, series: list[int], time: int, kind: int) -> int:
        k = bisect_left(self._times, (time, kind))
        return series[k - 1] if k else 0

    def lower_at_zero(self, i: str, o: str) -> int:
        """Нижняя граница до сравнения с нулём при нулевом начальном остатке; остаток вычитается из неё один к одному."""
        a, b = self.ins[i], self.outs[o]
        return b.amount + self._before(self.went, a.start, 1) - (self._before(self.came, b.end, 0) - a.amount)

    def pair(self, i: str, o: str, slack: int | None = None) -> tuple[int, int]:
        """(lower, upper) для одной связи. slack — уже найденный наименьший остаток между операциями."""
        a, b = self.ins[i], self.outs[o]
        if a.start >= b.end: return 0, 0
        if slack is None:
            first, last = self.place[1, i], bisect_left(self._times, (b.end, 0))
            slack = min((self.balance[k] for k in range(first + 1, last) if not self.events[k][1]), default=None)
        upper = min(a.amount, b.amount) if slack is None else min(a.amount, b.amount, slack + self.opening)
        return max(0, self.lower_at_zero(i, o) - self.opening), upper

    def opening_to_break(self, i: str, o: str) -> int | None:
        """B0*: остаток, при котором связь перестаёт быть обязательной. None — она необязательна уже при наименьшем."""
        x = self.lower_at_zero(i, o)
        return x if x > self.opening else None

    def back(self, o: str, since: int, limit: int) -> Iterator[list[tuple[Entry, int | None]] | None]:
        """Входы перед выходом o от ближних к дальним, группами с одним временем начала, вместе с наименьшим остатком между ними.

        Группа не делится: если с ней входов станет больше limit, выдаётся None и просмотр заканчивается."""
        k, slack, count = bisect_left(self._times, (self.outs[o].end, 0)) - 1, None, 0
        while k >= 0 and self.events[k][0] >= since:
            time, kind, _ = self.events[k]
            if not kind: slack = self.balance[k] if slack is None else min(slack, self.balance[k]); k -= 1; continue
            first = bisect_left(self._times, (time, 1)); count += k - first + 1
            if count > limit: yield None; return
            yield [(self.events[n][2], slack) for n in range(first, k + 1)]
            k = first - 1

    def group(self, I: set[str], O: set[str]) -> tuple[int, int]:
        """Точные границы общего потока из набора входов I в набор выходов O."""
        first = min(self.place[1, i] for i in I); last = max(self.place[0, o] for o in O)
        if last < first: return 0, 0
        ends = []
        for largest in (False, True):
            other = self.opening + (self.balance[first - 1] if first else 0); marked = total = 0; k = first
            while k <= last:
                time, kind, e = self.events[k]
                if kind:
                    if e.id in I: marked += e.amount
                    else: other += e.amount
                    k += 1; continue
                chosen = rest = 0
                while k < len(self.events) and self._times[k] == (time, 0):          # одновременные выходы — одна группа
                    x = self.events[k][2]
                    if x.id in O: chosen += x.amount
                    else: rest += x.amount
                    k += 1
                take = min(marked, chosen) if largest else max(0, chosen - other)
                total += take; marked -= take; other -= chosen - take
                take = max(0, rest - other) if largest else min(marked, rest)
                marked -= take; other -= rest - take
            ends.append(total)
        return ends[0], ends[1]

    # --- учётные модели
    @cached_property
    def _model(self) -> dict | None:
        """None, если такого порядка не допускает заданный остаток."""
        if self.opening < self.need_strict: return None
        lots, in_lot, out_lot = [], {}, {}                        # лот: [вид, сумма, начало в очереди]
        came, went = self.opening, 0
        pool, factor, epoch, share_in, share_out = Decimal(self.opening), Decimal(1), 0, {}, {}
        stack, lifo = [[-1, self.opening]], {}
        k = 0
        while k < len(self.strict):
            time, kind, e = self.strict[k]; key, members = (e.start, e.end), []
            while k < len(self.strict) and self.strict[k][:2] == (time, kind) and (self.strict[k][2].start, self.strict[k][2].end) == key: members.append(self.strict[k][2]); k += 1
            total, n = sum(x.amount for x in members), len(lots)
            if not kind:
                for x in members: in_lot[x.id] = n; share_in[x.id] = (epoch, factor)
                lots.append((total, came)); came += total; pool += total; stack.append([n, total]); continue
            for x in members: out_lot[x.id] = n; share_out[x.id] = (epoch, _CTX.divide(factor, pool))
            lots.append((total, went)); went += total
            if pool == total: epoch += 1; factor = Decimal(1)                  # счёт опустел: прежние входы дальше не участвуют
            else: factor = _CTX.multiply(factor, _CTX.divide(pool - total, pool))
            pool -= total; left = total
            while left:
                take = min(left, stack[-1][1]); lifo[stack[-1][0], n] = take; left -= take; stack[-1][1] -= take
                if not stack[-1][1]: stack.pop()
        return dict(lots=lots, in_lot=in_lot, out_lot=out_lot, share_in=share_in, share_out=share_out, lifo=lifo)

    @cached_property
    def blurred(self) -> bool:
        """Есть однородные операции, промежутки которых пересекаются, но не совпадают: FIFO и LIFO для них не определены."""
        for side in (self.ins, self.outs):
            end, key = -1, None
            for e in sorted(side.values(), key=lambda e: (e.start, e.end)):
                if e.start < end and (e.start, e.end) != key: return True
                if e.end > end: end, key = e.end, (e.start, e.end)
        return False

    def conventions(self, i: str, o: str) -> dict | None:
        """{fifo: (от, до), lifo: (от, до), pro_rata: число}. Это договорённости учёта, а не факты."""
        m = self._model
        if m is None: return None
        a, b = self.ins[i], self.outs[o]
        (e1, f1), (e2, f2) = m["share_in"][i], m["share_out"][o]
        share = 0 if e1 != e2 else int(_CTX.add(_CTX.multiply(Decimal(a.amount) * b.amount, _CTX.divide(f2, f1)), _TINY))
        if self.blurred:
            both = self.pair(i, o)
            return dict(fifo=both, lifo=both, pro_rata=share)
        L, M = m["in_lot"][i], m["out_lot"][o]; (size_in, p), (size_out, q) = m["lots"][L], m["lots"][M]

        def inside(flow):
            return max(0, flow - (size_in - a.amount) - (size_out - b.amount)), min(a.amount, b.amount, flow)
        return dict(fifo=inside(max(0, min(p + size_in, q + size_out) - max(p, q))), lifo=inside(m["lifo"].get((L, M), 0)), pro_rata=share)

    def pool_before(self, o: str) -> int:
        """Остаток перед списанием в строгом порядке: знаменатель пропорции."""
        return self._pools[o]

    @cached_property
    def _pools(self) -> dict[str, int]:
        out, total, last, base = {}, self.opening, None, 0
        for time, kind, e in self.strict:
            if not kind: total += e.amount; last = None; continue
            if last != time: last, base = time, total
            out[e.id] = base; total -= e.amount
        return out
