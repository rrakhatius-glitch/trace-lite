"""M10. Сценарный анализ: C-01…C-04 -> C-02.scenario. ANALYTICAL_MODULE_SPEC, разделы 9 и 13; STEP-5_PLAN.

Модуль отвечает «на что похожа группа операций и чем ещё её можно объяснить». Баллов риска он не ставит.
Два среза не смешиваются. as_of — момент, когда форма впервые сложилась: видны только операции, закончившиеся к этому моменту,
а связи M09 собираются заново по ним. retro — весь файл. Порядок одновременных операций не выбирается (MD-02).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import cached_property
from statistics import median

import networkx as nx

from . import m09_flow as m09
from .contracts import AnalyticalResult, FlowPath, ScenarioFinding, check
from .identity import hash_json
from .m02_normalization import CanonicalDataset, span
from .m05_transaction import Transactions
from .m06_account import Accounts
from .m09_flow import Flow, FlowLink, money
from .scenario_catalog import CATALOG, NOT_PROOF
from .stories import Stories, build

MODULE, VERSION = "M10", "1.3.0"
PARAMS = dict(
    thresholds_tenge=[50_000, 100_000, 200_000, 500_000, 1_000_000], min_history=3, usable_history=10, known_days=7, popular_payers=5, duplicate_seconds=60, z_unusual=3, convention_share=.75, max_window_ops=400,
    forward_q=.25, forward_min_tenge=50_000, forward_share=.80, forward_hours=72, quick_hold=.25,
    return_u=.90, return_p=.75, return_min_tenge=100_000, return_fast_hours=24, foreign_share=.25, return_max_ops=2000,
    collect_payers=3, collect_hours=48, collect_out_hours=24, collect_share=.80, collect_min_tenge=100_000, collect_many=5, collect_new=.80, collect_usual=2,
    split_near=.85, split_ops=4, split_payees=3, split_hours=24, fund_hours=24, fund_share=.80,
    pair_near=.95, pair_ops=3, pair_hours=24,
    burst_ops=4, burst_minutes=60, burst_days=3, burst_growth=3, burst_usual=2,
    sleep_days=14, sleep_ratio=10, sleep_quiet_hours=72, sleep_out_hours=24, sleep_min_tenge=300_000, sleep_amount=5, sleep_ops=5, sleep_similar=.80,
    fan_branches=3, fan_branch_tenge=30_000, fan_total_tenge=100_000, fan_hours=72, fan_low=.85, fan_high=1.02, fan_spread=.01, fan_sync_hours=6,
    hub_sources=2, hub_payees=2, hub_step_hours=24, hub_low=.90, hub_min_tenge=50_000, hub_between_hours=24, hub_forward=.80, hub_days=3, hub_equal=3, hub_many=3, hub_week_days=6, hub_small=.30)
MINUTE, HOUR = 60_000_000, 3_600_000_000              # микросекунды
DAY = 24 * HOUR
BASE = (NOT_PROOF, "Пороги экспертные: на размеченных данных они не проверены.", "Проверено на случаях автора; случаев другого автора нет.")


@dataclass(frozen=True)
class Used:
    """Связи и пути M09, на которых построена находка, в той версии, которая была посчитана."""
    links: tuple[FlowLink, ...]
    paths: tuple[FlowPath, ...]


@dataclass
class Form:
    """Одно выполнение условий сценария. done — когда завершилась последняя нужная операция; более поздних строк форма не требует."""
    code: str
    key: tuple
    ops: tuple[str, ...]
    done: int
    data: dict = field(default_factory=dict)


@dataclass
class Draft:
    """Что проверка узнала о форме к моменту анализа."""
    conditions: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    ordinary: list = field(default_factory=list)
    refusals: list = field(default_factory=list)
    numbers: dict = field(default_factory=dict)
    assumptions: list = field(default_factory=list)
    limits: list = field(default_factory=list)
    links: list = field(default_factory=list)
    roles: dict = field(default_factory=dict)
    paths: list = field(default_factory=list)
    capped: str = ""
    truncated: bool = False

    def need(self, text: str, met: bool = True): self.conditions.append(dict(text=text, met=met))

    def fact(self, code: str, text: str, holds: bool | None, ops=(), context=False, unknown="", counts=True):
        """holds None — проверить нечем: это не факт и не обычное объяснение. counts=False — верно, но нового к форме не добавляет: показано, а в силу не засчитано."""
        state = "unknown" if holds is None else "yes" if holds else "no"
        self.facts.append(dict(code=code, text=text if holds is not None else f"{text}: {unknown}", state=state, kind="context" if context else "fact", counted=counts and state == "yes", source_transaction_ids=tuple(ops)))

    def usual(self, code: str, text: str, ops): self.ordinary.append(dict(code=code, text=text, source_transaction_ids=tuple(ops)))

    def assume(self, name: str, holds: bool | None, text: str): self.assumptions.append(dict(name=name, holds=holds, text=text))


def pct(x: float) -> str:
    return f"{100 * x:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " %"


def hours(us: int) -> str:
    return m09._hours(us / 1e6)


class _Recount(m09._Flow):
    """Расчёт M09 без изменений. Поток зависит только от операции и списка операций, поэтому одинаковые потоки разных пересчётов решаются один раз."""
    def __init__(self, ds, run_id, conf, solved: dict):
        super().__init__(ds, run_id, conf, None, {}); self.solved = solved

    def max_return(self, start, ops):
        key = start, tuple(ops)
        if key not in self.solved: self.solved[key] = super().max_return(start, ops)
        return self.solved[key]


class Scan:
    def __init__(self, ds: CanonicalDataset, run_id: str, tx: Transactions, accounts: Accounts, flow: Flow, conf: dict, flow_conf: dict):
        self.ds, self.run_id, self.tx, self.accounts, self.flow, self.c, self.flow_conf = ds, run_id, tx, accounts, flow, conf, flow_conf
        self.t = ds.by_id; self.at = {i: span(t) for i, t in self.t.items()}
        order = lambda ops: sorted((t.transaction_id for t in ops), key=self.key)
        self.outs = {a: order(ds.outgoing(a)) for a in ds.accounts}; self.ins = {a: order(ds.incoming(a)) for a in ds.accounts}
        self.outs_at = {a: [self.at[i][0] for i in v] for a, v in self.outs.items()}; self.ins_at = {a: [self.at[i][0] for i in v] for a, v in self.ins.items()}
        self.pair = defaultdict(list)
        for a, v in self.outs.items():
            for i in v: self.pair[a, self.t[i].receiver_account_id].append(i)
        self.payers = {a: sorted({self.t[i].sender_account_id for i in v}) for a, v in self.ins.items()}
        self.link_of = {(x.in_txn, x.out_txn): x for x in flow.links}
        self.next, self.back = defaultdict(list), defaultdict(list)
        for x in flow.links: self.next[x.in_txn].append(x); self.back[x.out_txn].append(x)
        self.short = {l["account_id"] for l in flow.truncated}
        self.books, self.cut_short, self.holds, self.used, self.near = {}, set(), {}, {}, {}

    # --- основа
    def key(self, i: str):
        t = self.t[i]
        return (*self.at[i], t.sender_account_id, t.receiver_account_id, t.amount_minor, i)

    def amount(self, ops) -> int: return sum(self.t[i].amount_minor for i in ops)
    def start(self, ops) -> int: return min(self.at[i][0] for i in ops)
    def end(self, ops) -> int: return max(self.at[i][1] for i in ops)
    def to(self, i): return self.t[i].receiver_account_id
    def by(self, i): return self.t[i].sender_account_id

    def between(self, side: str, a: str, low: int, high: int, cut: int | None = None) -> list[str]:
        """Операции счёта, начавшиеся в [low, high] и закончившиеся к моменту анализа."""
        ops, at = (self.outs, self.outs_at) if side == "out" else (self.ins, self.ins_at)
        found = ops[a][bisect_left(at[a], low):bisect_right(at[a], high)]
        return found if cut is None else [i for i in found if self.at[i][1] <= cut]

    def before(self, ops: list[str], moment: int) -> list[str]:
        """Только то, что закончилось раньше: одновременное сюда не входит."""
        out = []
        for i in ops:
            if self.at[i][0] >= moment: break
            if self.at[i][1] <= moment: out.append(i)
        return out

    def paid(self, a: str, b: str, moment: int, days: float = 0) -> list[str]:
        return self.before(self.pair.get((a, b), []), moment - int(days * DAY))

    def known(self, a: str, b: str, begin: int, end: int, cut: int | None, days: float | None = None) -> list[str]:
        """Платил ли a счёту b вне этого эпизода. На момент видно только прошлое. По всему файлу повтор через неделю и позже значит то же, что и неделей раньше:
        иначе первый эпизод повторяющейся истории судился бы строже второго."""
        old = self.paid(a, b, begin, self.c["known_days"] if days is None else days)
        if old or cut is not None: return old
        return [i for i in self.pair.get((a, b), []) if self.at[i][0] >= end + self.c["known_days"] * DAY][:1]

    def when(self, ops, begin: int) -> str:
        """Когда был повтор: до эпизода, после него или и так и так."""
        later = [i for i in ops if self.at[i][0] >= begin]
        return "раньше" if not later else "позже (на момент самих операций этого видно не было)" if len(later) == len(ops) else "раньше или позже"

    def history(self, a: str, moment: int) -> int: return len(self.before(self.outs[a], moment))

    def seen(self, i: str, cut: int | None) -> bool: return cut is None or self.at[i][1] <= cut

    def novelty(self, d: Draft, code: str, text: str, a: str, others, moment: int, ops=(), counts=True):
        """Новизна получателя — контекст: одна она усиленной отметки не даёт (СЦ-В2). Без истории она неизвестна."""
        n = self.history(a, moment); fresh = not any(self.paid(a, b, moment) for b in others)
        d.fact(code, text, None if n < self.c["min_history"] else fresh, ops, True, f"неизвестно, раньше у счёта {a} только {n} расходов", counts)

    def popular(self, a: str, others: set[str], cut: int | None) -> list[str]:
        """Первые платежи счёту от плательщиков, не связанных со сценарием. Видны только те, что были к моменту анализа."""
        out = []
        for p in self.payers[a]:
            if p in others or p == a: continue
            first = self.pair[p, a][0]
            if self.seen(first, cut): out.append(first)
        return out

    def funding(self, a: str, ops) -> list[str]:
        """Одно поступление за сутки до серии, которого хватает на её основную часть."""
        first, total = self.start(ops), self.amount(ops)
        found = [i for i in self.between("in", a, first - self.c["fund_hours"] * HOUR, first) if self.at[i][1] <= first and self.t[i].amount_minor >= self.c["fund_share"] * total]
        return found[-1:]

    def twins(self, ops) -> list[str]:
        """Возможные дубли F-DQ-03 внутри набора: лишние операции с теми же сторонами и суммой в пределах минуты."""
        last, extra = {}, []
        for i in sorted(ops, key=self.key):
            t = self.t[i]; k = (t.sender_account_id, t.receiver_account_id, t.amount_minor)
            if k in last and self.at[i][0] - last[k] <= self.c["duplicate_seconds"] * 1_000_000: extra.append(i)
            last[k] = self.at[i][0]
        return extra

    # --- M09 на момент анализа
    def link(self, i: str, o: str, cut: int | None) -> FlowLink | None:
        """Связь входа и выхода. Для среза as_of M09 считает её заново по операциям счёта, закончившимся к моменту анализа."""
        if cut is None: return self.link_of.get((i, o))
        a = self.to(i)
        if (o, cut) not in self.books:
            ops = [k for k in {*self.outs[a], *self.ins[a]} if self.at[k][1] <= cut]
            self.books[o, cut], limited = m09.links_of(self.part(ops), self.run_id, a, {o}, self.flow_conf)
            if limited: self.cut_short.add((a, cut))
        return self.books[o, cut].get((i, o))

    @cached_property
    def recounts(self) -> tuple[dict, dict]: return {}, {}              # готовые пересчёты по набору операций и решённые потоки

    def rebuild(self, ops) -> Flow:
        made, solved = self.recounts; ops = frozenset(ops)
        if ops not in made: made[ops] = _Recount(self.part(ops), self.run_id, {**m09.PARAMS, **self.flow_conf}, solved).run()
        return made[ops]

    def part(self, ops) -> CanonicalDataset:
        return CanonicalDataset(self.ds.dataset_id, self.ds.sha256, tuple(self.t[i] for i in sorted(ops, key=self.key)), self.ds.normalization_version)

    def money_checks(self, d: Draft, pairs: list[tuple[str, str]], cut: int | None, weakest: bool):
        """Сколько суммы выхода дал вход при каждой договорённости учёта. weakest — деньги должны пройти все звенья подряд."""
        links = [x for i, o in pairs if (x := self.link(i, o, cut))]
        d.links += links
        if not links: return
        if any(x.account_id in self.short if cut is None else (x.account_id, cut) in self.cut_short for x in links): d.truncated = True
        rivals = sorted({r for x in links for r in x.rivals} - {i for i, _ in pairs}, key=self.key)
        if rivals: d.limits.append(f"Те же выходы мог оплатить и другой вход: подходящих ещё {len(rivals)}.")
        need = [x.scenario["opening_to_break"] for x in links if x.scenario.get("opening_to_break")]
        d.assume("начальный остаток", False, "остаток счетов неизвестен" + (f"; если на счёте было не меньше {money(min(need))}, выход мог быть оплачен своими деньгами" if need else "; выход мог быть оплачен своими деньгами"))
        for name, title in (("fifo", "сначала тратятся старые деньги (FIFO)"), ("lifo", "сначала тратятся новые деньги (LIFO)"), ("pro_rata", "деньги смешиваются поровну (пропорция)")):
            if not all(x.conventions for x in links): d.assume(title, None, "модель учёта для этих операций не рассчитана"); continue
            low = [x.conventions[name] if name == "pro_rata" else x.conventions[name][0] for x in links]
            share = min(v / x.out_minor for v, x in zip(low, links)) if weakest else min(1.0, sum(low) / self.amount({x.out_txn for x in links}))
            d.assume(title, share >= self.c["convention_share"], f"из этих поступлений оплачено не меньше {pct(share)} выхода")

    # --- СЦ-1. Быстрая пересылка
    def forward_forms(self):
        c = self.c; least = c["forward_min_tenge"] * 100; strong = {}
        for x in self.flow.links:
            if x.compatibility >= c["forward_q"] and self.by(x.in_txn) != self.to(x.out_txn): strong[x.in_txn, x.out_txn] = x
        follows = {o for (i, o) in strong if self.t[i].amount_minor >= least}
        first = [Form("СЦ-1", (i, o), (i, o), self.at[o][1]) for (i, o) in strong if self.t[i].amount_minor >= least and i not in follows]
        whole = []
        for p in self.flow.paths:
            if p.kind != "chain": continue
            run = []
            for i, o in zip(*(lambda s: (s, s[1:]))([s["txn_id"] for s in p.steps])):
                if (i, o) in strong and (run or self.t[i].amount_minor >= least): run = (run or [i]) + [o]
                else: whole.append(tuple(run)); run = []
            whole.append(tuple(run))
        whole = {w for w in whole if len(w) > 2}; inside = {pair for w in whole for pair in zip(w, w[1:])}
        parts = {w[a:z] for w in whole for a in range(len(w)) for z in range(a + 3, len(w) + 1)} - whole
        parts = {w for w in parts if any(w != v and any(v[k:k + len(w)] == w for k in range(len(v))) for v in whole)}
        full = [Form("СЦ-1", w, w, self.at[w[-1]][1]) for w in whole - parts]
        full += [Form("СЦ-1", (i, o), (i, o), self.at[o][1]) for (i, o) in strong if self.t[i].amount_minor >= least and (i, o) not in inside]
        busy = {o for _, o in strong}
        for u in self.flow.undetermined:
            ratio = self.t[u.out_txn].amount_minor / self.t[u.in_txn].amount_minor
            if u.out_txn not in busy and self.t[u.in_txn].amount_minor >= least and self.by(u.in_txn) != self.to(u.out_txn) and m09.ramp(ratio, .75, .85) * m09.ramp(ratio, 1.10, 1.02) >= c["forward_q"]:
                f = Form("СЦ-1", (u.in_txn, u.out_txn), (u.in_txn, u.out_txn), max(self.at[u.in_txn][1], self.at[u.out_txn][1]), dict(unknown=True)); first.append(f); full.append(f)
        more = self.parcel_forms()
        return first + more[0], full + more[1]

    def parcels(self, fixed: str, split: bool):
        """Одно поступление и его части (split) или одна выплата и поступления перед ней: [(операции набора, совместимость целиком)] по мере роста набора.
        Правило набора — как в M09: подряд идущие операции, одновременные только вместе, полная длительность, а отдельно объяснённая пара набор прекращает."""
        t, a = self.t[fixed], self.to(fixed) if split else self.by(fixed); (lo, hi), window = self.at[fixed], self.flow_conf["window_hours"] * HOUR
        ops, at = (self.outs[a], self.outs_at[a]) if split else (self.ins[a], self.ins_at[a]); other = self.to if split else self.by; skip = {a, self.by(fixed) if split else self.to(fixed)}
        q = lambda inside, outside, delay: m09.compatibility(outside / inside, delay / HOUR, self.flow_conf["delay_free_hours"], self.flow_conf["half_life_hours"])

        def grow(exact: bool):
            """exact — берутся только операции с известным порядком; иначе и те, что прошли одновременно с основной."""
            k, step, group, total, taken = (bisect_left(at, lo), 1, [], 0, False) if split else (bisect_right(at, hi) - 1, -1, [], 0, False)
            while 0 <= k < len(ops) and abs(at[k] - lo) <= window and len(group) <= self.flow_conf["max_account_ops"]:
                here, wave = self.at[ops[k]], []
                while 0 <= k < len(ops) and self.at[ops[k]] == here: wave.append(ops[k]); k += step
                sure = here[0] >= hi if split else here[1] <= lo
                if exact and not sure: continue
                wave = [i for i in wave if other(i) not in skip]
                if not wave: continue
                pair = lambda i: q(t.amount_minor, self.t[i].amount_minor, here[0] - lo) if split else q(self.t[i].amount_minor, t.amount_minor, lo - here[0])
                if sure and any(pair(i) > 0 for i in wave): return
                group += wave; total += self.amount(wave); taken |= not sure
                delay = max(1, abs((max if split else min)(self.at[i][0] for i in group) - lo)); value = q(t.amount_minor, total, delay) if split else q(total, t.amount_minor, delay)
                if len(group) > 1: yield tuple(group), value, taken
                if (total >= 1.10 * t.amount_minor) if split else (t.amount_minor <= .75 * total): return
        return grow

    def parcel_forms(self):
        """Пересылка частями: одно поступление ушло несколькими платежами или одну выплату собрали из поступлений. Та же история второй раз не заводится: сбор от трёх и более плательщиков — это СЦ-3, серия под порогом после одного поступления — СЦ-4 и СЦ-5."""
        c, first, full = self.c, [], []; least = c["forward_min_tenge"] * 100; series = defaultdict(list)
        for w in (*self.split_windows(), *self.pair_windows()): series[w.key[0]].append((frozenset(w.ops), w.done))
        def told(f, by=None): return any(o <= ops and (by is None or done <= by) for o in (frozenset(f.data["outs"]),) for ops, done in series[self.by(f.data["outs"][0])])
        for i in sorted(self.t, key=self.key):
            if self.by(i) == self.to(i): continue
            for split in (True, False):
                def form(group, unknown):
                    ins, outs = ((i,), group) if split else (group, (i,)); ops = tuple(sorted((*ins, *outs), key=self.key))
                    return Form("СЦ-1", ops, ops, self.end(ops), dict(ins=tuple(sorted(ins, key=self.key)), outs=tuple(sorted(outs, key=self.key)), **(dict(unknown=True) if unknown else {})))
                fits = lambda group: self.amount((i,) if split else group) >= least and (split or len({self.by(k) for k in group}) < c["collect_payers"])
                grow = self.parcels(i, split); rows = [(g, v) for g, v, _ in grow(True) if v >= c["forward_q"] and fits(g)]
                if rows:
                    f, g = form(rows[0][0], False), form(max(rows, key=lambda r: (r[1], -len(r[0])))[0], False)
                    if len(f.data["outs"]) == 1 or not told(f, f.done): first.append(f)
                    if len(g.data["outs"]) == 1 or not told(g): full.append(g)
                    continue
                vague = [g for g, v, taken in grow(False) if taken and v >= c["forward_q"] and fits(g)]
                if vague: f = form(vague[0], True); first.append(f); full.append(f)
        return first, full

    def forward(self, f: Form, cut: int | None) -> Draft:
        c, d = self.c, Draft(); begin, end = self.start(f.ops), self.end(f.ops); parts = "ins" in f.data; ins, outs = (f.data["ins"], f.data["outs"]) if parts else (f.ops[:1], f.ops[-1:]); pairs = [(i, o) for i in ins for o in outs] if parts else list(zip(f.ops, f.ops[1:]))
        legs = [(self.to(ins[0]), ins, outs)] if parts else [(self.to(i), (i,), (o,)) for i, o in pairs]          # счёт, что на него пришло, что с него ушло
        d.roles = {i: "вход" if i in ins else "выход" if i in outs else "промежуточный шаг" for i in f.ops}
        ratios = [self.amount(o) / self.amount(i) for _, i, o in legs]; delays = [max(self.at[k][0] for k in o) - min(self.at[k][0] for k in i) for _, i, o in legs]
        d.numbers = dict(passed_shares=[round(r, 4) for r in ratios], delays_h=[round(x / HOUR, 3) for x in delays]) | (dict(parts_in=len(ins), parts_out=len(outs)) if parts else {})
        d.need(f"вход {money(self.amount(ins))}, нужно от {money(c['forward_min_tenge'] * 100)}")
        if f.data.get("unknown"):
            d.need("выход позже входа", False); d.refusals.append("вход и выход прошли в одно время: что было раньше, по файлу неизвестно" + ("; без этой части условий пересылки нет" if parts else ""))
            d.assume("порядок одновременных операций", False, "если выход был раньше входа, пересылки нет"); return d
        if parts: d.need(f"поступлений {len(ins)}, платежей {len(outs)}: за {hours(delays[0])} от первого поступления до последнего платежа вместе ушло {pct(ratios[0])}")
        else: d.need("; ".join(f"через {hours(x)} дальше ушло {pct(r)}" for x, r in zip(delays, ratios)))
        links = [self.link(i, o, cut) for i, o in pairs]
        if parts: d.need(f"совместимость набора целиком по сумме и времени {self.together(ins, outs):.2f}, нужно от {c['forward_q']}")
        elif all(links): d.need(f"совместимость связи по сумме и времени {min(x.compatibility for x in links):.2f}, нужно от {c['forward_q']}")
        if len(ins) == 1:
            sent = [o for _, _, went in legs for o in went]; self.unusual(d, sent)
            full, quick, extra = [], [], False
            for (m, i, o), delay in zip(legs, delays):
                at = max(self.at[k][0] for k in o); low = at - c["forward_hours"] * HOUR; start = min(o, key=self.key)
                came = [x for x in self.between("in", m, low, at) if self.at[x][1] <= at]; went = self.between("out", m, low, at, cut)
                full.append(self.amount(went) / self.amount(came)); extra |= self.amount(o) < c["forward_share"] * self.amount(came)
                if start not in self.holds: self.holds[start] = self.accounts.before(start, m).median_hold_h    # облик перед операцией от среза не зависит
                hold = self.holds[start]
                quick.append(None if not hold else delay / HOUR <= c["quick_hold"] * min(hold["fifo"], hold["lifo"]))
            # если доля набирается одной этой пересылкой, факт повторяет форму: он показан как справка и второй раз не засчитан
            d.fact("most_forwarded", f"за {c['forward_hours']} ч до выхода со счёта ушло не меньше {pct(c['forward_share'])} поступивших денег" + ("" if extra else "; других крупных поступлений не было, поэтому это повторяет саму пересылку"), min(full) >= c["forward_share"], (*ins, outs[-1]) if parts else f.ops, not extra, counts=extra)
            d.fact("quicker_than_usual", "деньги пробыли на счёте не больше четверти его обычного срока", None if None in quick else all(quick), f.ops, unknown="обычный срок неизвестен")
        else: d.limits.append("Для нескольких поступлений вместе необычность суммы и срока не считается, поэтому усиленной отметки у такой формы не бывает.")
        m = legs[-1][0]; self.novelty(d, "new_payee", "раньше этому получателю счёт не платил" if len(outs) == 1 else "раньше ни одному из этих получателей счёт не платил", m, {self.to(o) for o in outs}, min(self.at[o][0] for o in outs), outs, False)
        why = {}
        for m, i, went in legs:
            for o in went:
                x = self.to(o); givers = {self.by(k) for k in i}; back = [self.known(m, p, begin, end, cut) for p in sorted(givers)]
                old = self.known(m, x, begin, end, cut) or (sum(back, []) if all(back) else [])
                fans = self.popular(x, {m, *givers}, cut); regular = self.tx.facts[o]["repeat_interval_days"].value
                found = (f"известные стороны: счёт платил им через неделю или {self.when(old, begin)}" if self.when(old, begin) != "раньше" else "известные стороны: счёт платил им неделю назад или раньше", old) if old else \
                    (f"получателю {x} платят и другие счета: {len(fans)}", fans) if len(fans) >= c["popular_payers"] else (f"регулярный платёж, раз в {regular:.0f} дн.", [o]) if regular is not None else None
                if found: why[o] = found
        rest = tuple(o for _, _, went in legs for o in went if o not in why)
        # у пересылки частями обычной считается вся форма, когда необъяснённые части сами условий пересылки не выполняют
        if not rest or parts and self.together(ins, rest) < c["forward_q"]:
            for text, ops in dict((t, (t, o)) for t, o in why.values()).values(): d.usual("known_or_popular", text, ops[:20])
        self.money_checks(d, pairs, cut, not parts)
        d.assume("порядок одновременных операций", True, "порядок шагов известен")
        if len(legs) > 1:
            kept = [1 - r for r in ratios]
            if max(kept) - min(kept) <= .002 and min(kept) > 0: d.numbers["equal_retention"] = round(sum(kept) / len(kept), 4)
        return d

    def together(self, ins, outs) -> float:
        """Совместимость набора целиком, как в M09: общие суммы и самый долгий разрыв."""
        delay = max(self.at[o][0] for o in outs) - min(self.at[i][0] for i in ins)
        return m09.compatibility(self.amount(outs) / self.amount(ins), delay / HOUR, self.flow_conf["delay_free_hours"], self.flow_conf["half_life_hours"])

    def unusual(self, d: Draft, ops: list[str]):
        """TI-1 открыт: факт засчитан, только если сумма необычна в обеих базах (СЦ-В3). Обе оценки показаны."""
        need, rows = self.c["z_unusual"], []
        for o in ops:
            a, b = (self.tx.facts[o][k].value for k in ("amount_z", "amount_z_no_episode"))
            if a is not None and b is not None: rows.append((min(a, b), o, a, b, a >= need, b >= need))
        if not rows: d.fact("unusual_amount", "сумма необычна для счёта", None, ops, unknown="мало прошлых расходов"); return
        _, o, a, b, x, y = max(rows); text = f"отклонение суммы {o}: {a:.1f} по всей истории и {b:.1f} без последних 12 часов, нужно от {need} в обеих базах"
        d.numbers["ti1"] = dict(transaction_id=o, all_history=a, without_recent=b)
        d.fact("unusual_amount", text, x and y, [o])
        if x != y: d.fact("ti1_dependent", "необычность суммы зависит от открытого вопроса TI-1 и потому не засчитана", False, [o])

    # --- СЦ-2. Возврат к отправителю
    def circle(self, s: str, cut: int | None):
        """Лучший путь M09 от операции s обратно к её отправителю не меньше чем через двух посредников: (путь, прямые возвраты, пересчёт M09, счета)."""
        c, home, first = self.c, self.by(s), self.to(s); until = self.at[s][0] + self.flow_conf["window_hours"] * HOUR
        reach, queue, ops = {first}, [(first, self.at[s][1])], set()
        while queue and len(ops) <= c["return_max_ops"]:
            a, since = queue.pop(0)
            for o in self.between("out", a, since, until, cut):
                if o in ops: continue
                ops.add(o); b = self.to(o)
                if b != home and b not in reach: reach.add(b); queue.append((b, self.at[o][1]))
        direct = [o for o in ops if self.by(o) == first and self.to(o) == home]
        if not any(self.to(o) == home for o in ops if o not in direct): return None, direct, None, reach
        near = {i for a in reach for i in (*self.outs[a], *self.ins[a]) if self.seen(i, cut)} - set(direct)
        if not self.may_close(s, near, until): return None, direct, None, reach
        flow = self.rebuild(near); paths = [p for p in flow.paths if p.kind == "return" and p.source_txn_ids == (s,) and len(p.steps) > 2 and p.return_upper is not None]
        return (max(paths, key=lambda p: (min(1.0, p.out_minor / p.in_minor), -len(p.steps), tuple(self.key(x["txn_id"]) for x in p.steps))) if paths else None), direct, flow, reach

    def may_close(self, s: str, near, until: int) -> bool:
        """Могла ли вернуться нужная доля. Поток считается по всем операциям сразу, а M09 берёт из них часть: его ответ не больше. Отказ здесь избавляет от пересчёта M09."""
        home, since, g, marks = self.by(s), self.at[s][1], nx.DiGraph(), defaultdict(set); g.add_edge("s", (self.to(s), since), capacity=self.t[s].amount_minor); marks[self.to(s)].add(since)
        for o in near:
            (a, z), x, y = self.at[o], self.by(o), self.to(o)
            if x in (home, y) or not since <= a <= until: continue
            g.add_edge((x, a), ("op", o), capacity=self.t[o].amount_minor); g.add_edge(("op", o), "t" if y == home else (y, z), capacity=self.t[o].amount_minor); marks[x].add(a)
            if y != home: marks[y].add(z)
        for a, times in marks.items(): times = sorted(times); g.add_edges_from(((a, p), (a, q)) for p, q in zip(times, times[1:]))
        return "t" in g and nx.maximum_flow_value(g, "s", "t", flow_func=nx.algorithms.flow.dinitz) >= self.c["return_u"] * self.t[s].amount_minor

    def circle_forms(self):
        """Два среза отбираются отдельно: по всему файлу — от возвратов M09, на момент — только по операциям, которые к нему закончились."""
        c, first, full = self.c, [], []
        ok = lambda p: p is not None and p.return_upper >= c["return_u"]; ops = lambda p: tuple(x["txn_id"] for x in p.steps); large = lambda s: self.t[s].amount_minor >= c["return_min_tenge"] * 100
        for s in sorted({p.source_txn_ids[0] for p in self.flow.paths if p.kind == "return"}, key=self.key):
            if not large(s): continue
            p, direct, *made = self.circle(s, None)
            if ok(p): full.append(Form("СЦ-2", (s,), ops(p), self.end(ops(p)), dict(path=p, direct=direct, made=made)))
        for s in sorted(self.t, key=self.key):
            home = self.by(s)
            if not large(s) or home == self.to(s): continue
            for cut in sorted({self.at[i][1] for i in self.between("in", home, self.at[s][1], self.at[s][0] + self.flow_conf["window_hours"] * HOUR)}):
                q, direct, *made = self.circle(s, cut)
                if ok(q): first.append(Form("СЦ-2", (s,), ops(q), cut, dict(path=q, direct=direct, made=made))); break
        return first, full

    def circle_check(self, f: Form, cut: int | None) -> Draft:
        c, d, p = self.c, Draft(), f.data["path"]; s, home = f.ops[0] if f.ops[0] in p.source_txn_ids else p.source_txn_ids[0], self.by(p.source_txn_ids[0]); begin = self.at[s][0]
        middle = sorted({self.to(i) for i in f.ops} - {home}); last = [i for i in f.ops if self.to(i) == home]
        d.roles = {i: "отправка" if i == s else "возврат" if i in last else "промежуточный шаг" for i in f.ops}
        d.numbers = dict(U=round(p.return_upper, 6), P=round(p.return_prorata, 6), branches=len(last), intermediaries=len(middle))
        d.need(f"отправлено {money(self.t[s].amount_minor)}, нужно от {money(c['return_min_tenge'] * 100)}"); d.need(f"посредников {len(middle)}, нужно не меньше 2")
        d.need(f"могло вернуться до {pct(p.return_upper)}, нужно от {pct(c['return_u'])}")
        lasted = self.at[max(last, key=self.key)][0] - begin
        came = [i for a in middle for i in self.between("in", a, begin, self.end(f.ops), cut) if i not in f.ops]; own = self.t[s].amount_minor
        d.fact("fast_circle", f"весь круг занял {hours(lasted)}, предел {c['return_fast_hours']} ч", lasted <= c["return_fast_hours"] * HOUR, f.ops)
        d.fact("little_foreign", f"за это время посредники получили со стороны {money(self.amount(came))}, это {pct(self.amount(came) / own)} отправленной суммы", self.amount(came) <= c["foreign_share"] * own, came[:20] or f.ops)
        self.novelty(d, "new_intermediaries", "раньше отправитель посредникам не платил", home, middle, begin, [s])
        ends = {self.to(s)} | {self.by(i) for i in last}
        old = [x for a in sorted(ends) if (there := self.known(home, a, begin, self.end(f.ops), cut)) and (here := self.known(a, home, begin, self.end(f.ops), cut)) for x in (there[-1], here[-1])]
        if old: d.usual("mutual_payments", f"стороны {self.when(old, begin)} платили друг другу в обе стороны: похоже на взаиморасчёт", old)
        d.assume("деньги смешиваются поровну (пропорция)", p.return_prorata >= c["return_p"], f"вернулось бы {pct(p.return_prorata)}")
        d.assume("начальный остаток", False, "остаток посредников неизвестен: вернуться могли и другие деньги")
        d.assume("порядок одновременных операций", True, "порядок шагов известен")
        if p.return_prorata < c["return_p"]: d.capped = f"при пропорциональном делении вернулась бы меньшая часть, чем {pct(c['return_p'])}: усиленная отметка не ставится"
        if f.data["direct"]: d.limits.append(f"Прямой возврат от первого посредника в расчёт не вошёл: операций {len(f.data['direct'])}.")
        d.paths, d.truncated = [p.path_id], p.truncated
        return d

    # --- СЦ-3. Сбор с многих и вывод. Окна — как в редакции 9 (СЦ-В4); три характеристики FR-2 только показываются
    def collect_at(self, a: str, last: str, cut: int | None) -> Form | None:
        """Сбор, который заканчивается входом last, и первые выводы после него. Кто заплатил позже вывода, сюда не входит."""
        c = self.c; end = self.at[last][0]
        came = [i for i in self.between("in", a, end - c["collect_hours"] * HOUR, end, cut)]
        if len({self.by(i) for i in came}) < c["collect_payers"] or len(came) > c["max_window_ops"]: return None
        total = self.amount(came); done = self.end(came)
        if total < c["collect_min_tenge"] * 100: return None
        went, maybe, sent = [], False, 0; later = bisect_right(self.ins_at[a], end); after = self.between("out", a, end, end + c["collect_out_hours"] * HOUR, cut)
        for n, o in enumerate(after):
            if not went and later < len(self.ins[a]) and self.at[self.ins[a][later]][1] <= self.at[o][0]: return None      # до вывода заплатил ещё кто-то: сбор заканчивается им
            if self.at[o][0] < done: maybe = True
            went.append(o); sent += self.t[o].amount_minor
            if n + 1 < len(after) and self.at[after[n + 1]][0] == self.at[o][0]: continue                    # одновременные выводы входят только вместе
            if sent >= c["collect_share"] * total: return Form("СЦ-3", (a,), (*came, *went), self.end(came + went), dict(ins=came, outs=went, unknown=maybe))
        return None

    def collect_forms(self):
        found = []
        for a in self.ds.accounts:
            if len(self.payers[a]) < self.c["collect_payers"] or not self.outs[a]: continue
            firm, soft = [], []
            for last in self.ins[a]:
                if (f := self.collect_at(a, last, None)): (soft if f.data["unknown"] else firm).append(f)
            used = {o for f in firm for o in f.data["outs"]}
            found += firm + [f for f in soft if not used & set(f.data["outs"])]
        return self.episodes(found, lambda fs: max(fs, key=lambda f: (not f.data["unknown"], len({self.by(i) for i in f.data["ins"]}), self.amount(f.data["ins"]), [self.key(i) for i in f.ops])))

    def collect(self, f: Form, cut: int | None) -> Draft:
        c, d, a = self.c, Draft(), f.key[0]; came, went = f.data["ins"], f.data["outs"]; begin = self.start(came); payers = sorted({self.by(i) for i in came}); payees = sorted({self.to(o) for o in went})
        d.roles = {**{i: "сбор" for i in came}, **{o: "вывод" for o in went}}; total, sent = self.amount(came), self.amount(went)
        d.numbers = dict(payers=len(payers), collected=total, sent=sent, collect_h=round((self.at[came[-1]][0] - begin) / HOUR, 3))
        d.need(f"плательщиков {len(payers)} за {hours(self.at[came[-1]][0] - begin)}, нужно не меньше {c['collect_payers']} за {c['collect_hours']} ч"); d.need(f"собрано {money(total)}, нужно от {money(c['collect_min_tenge'] * 100)}")
        d.need(f"после последнего взноса ушло {pct(sent / total)}, нужно не меньше {pct(c['collect_share'])} за {c['collect_out_hours']} ч")
        if sent > 1.02 * total: d.limits.append("Ушло больше, чем собрано: часть вывода оплачена другими деньгами.")
        if f.data["unknown"]:
            d.need("все взносы раньше вывода", False); d.refusals.append("последний взнос и вывод прошли в одно время: без этого взноса условий сбора нет")
            d.assume("порядок одновременных операций", False, "если вывод был раньше взноса, сбора нет"); return d
        n_in, known = len(self.before(self.ins[a], begin)), [x[-1] for p in payers if (x := self.paid(p, a, begin))]
        d.fact("new_payers", f"впервые платят {len(payers) - len(known)} из {len(payers)} плательщиков", None if n_in < c["min_history"] else len(payers) - len(known) >= c["collect_new"] * len(payers), came, unknown=f"раньше у счёта только {n_in} поступлений")
        d.fact("many_payers", f"плательщиков {len(payers)}, порог {c['collect_many']}", len(payers) >= c["collect_many"], came)
        usual, peak = self.past_collections(a, begin)
        d.fact("never_so_many", f"раньше за {c['collect_hours']} ч платили не больше {peak} счетов", None if n_in < c["min_history"] else peak < len(payers), came, unknown=f"раньше у счёта только {n_in} поступлений")
        if len(payees) == 1: self.novelty(d, "new_payee", "вывод ушёл одному новому получателю", a, payees, self.at[went[0]][0], went)
        again = [x[-1] for p in payers if (x := self.known(p, a, begin, self.end(f.ops), cut, 0))]
        if len(again) >= c["collect_payers"]: d.usual("known_payers", f"платили и {self.when(again, begin)}: {len(again)} плательщиков", again)
        if len(usual) >= c["collect_usual"]: d.usual("shop", f"такие сборы бывали без вывода: {len(usual)}; похоже на торговлю", [i for u in usual for i in u][:20])
        t = m09._Flow(self.part([*came, *went]), self.run_id, self.flow_conf, None, {}).timing(came, went)
        d.numbers["fr2_seconds"] = {k: t[f"{k}_s"] for k in ("full", "sync", "weighted")}
        d.limits.append(f"FR-2 открыт: весь набор длился {m09._hours(t['full_s'])}, от последнего взноса до вывода {m09._hours(t['sync_s'])}, между средними моментами {m09._hours(t['weighted_s'])}. На исход ни одно число не влияет.")
        d.limits.append("Окна сбора взяты из редакции 9: это рабочее правило отбора, а не научно подтверждённая методика.")
        late = [i for i in self.between("in", a, self.at[came[-1]][0] + 1, self.at[went[-1]][0], cut) if i not in came]
        if late: d.limits.append(f"Между взносами и концом вывода пришло ещё поступлений: {len(late)}; часть вывода могла быть оплачена ими.")
        self.money_checks(d, [(i, o) for i in came for o in went], cut, False)
        d.assume("порядок одновременных операций", True, "все взносы раньше вывода")
        self.without_twins(d, f.ops, lambda kept: len({self.by(i) for i in came if i in kept}) >= c["collect_payers"])
        return d

    def past_collections(self, a: str, moment: int):
        """Прошлые сборы, после которых деньги не вывели, и наибольшее прошлое число плательщиков за окно."""
        c, ops = self.c, self.before(self.ins[a], moment); usual, peak, busy = [], 0, -1; count, k = Counter(), 0
        for n, i in enumerate(ops):
            count[self.by(i)] += 1
            while self.at[ops[k]][0] < self.at[i][0] - c["collect_hours"] * HOUR:
                count[self.by(ops[k])] -= 1; count += Counter(); k += 1
            peak = max(peak, len(count))
            if len(count) >= c["collect_payers"] and self.at[ops[k]][0] > busy:
                end = self.at[i][0]; until = min(moment, end + c["collect_out_hours"] * HOUR)
                if self.amount(x for x in self.between("out", a, end, until, moment)) < c["collect_share"] * self.amount(ops[k:n + 1]): usual.append(ops[k:n + 1]); busy = end
        return usual, peak

    # --- СЦ-4 и СЦ-5. Платежи под порогом
    def near_windows(self, code: str, near: float, width: float, enough, group) -> list[Form]:
        if code in self.near: return self.near[code]
        found = self.near[code] = []
        for limit in self.c["thresholds_tenge"]:
            L = limit * 100; rows = defaultdict(list)
            for i, t in self.t.items():
                if near * L <= t.amount_minor < L and t.sender_account_id != t.receiver_account_id: rows[group(t)].append(i)
            for key, ops in rows.items():
                ops.sort(key=self.key); a = 0
                for n, i in enumerate(ops):
                    while self.at[ops[a]][0] < self.at[i][0] - width * HOUR: a += 1
                    if n + 1 < len(ops) and self.at[ops[n + 1]][0] == self.at[i][0]: continue     # одновременные входят только вместе
                    window = ops[a:n + 1]
                    if enough(window, L): found.append(Form(code, (*key, limit), tuple(window), self.end(window)))
        return found

    def split_windows(self):
        c = self.c
        return self.near_windows("СЦ-4", c["split_near"], c["split_hours"], lambda w, L: len(w) >= c["split_ops"] and len({self.to(i) for i in w}) >= c["split_payees"] and self.amount(w) >= L, lambda t: (t.sender_account_id,))

    def split_forms(self): return self.episodes(self.split_windows(), self.join)

    def split(self, f: Form, cut: int | None) -> Draft:
        c, d = self.c, Draft(); a, limit = f.key; ops = f.ops; begin, last = self.start(ops), self.at[max(ops, key=self.key)][0]; payees = sorted({self.to(i) for i in ops}); n = self.history(a, begin)
        d.roles = {i: "платёж под порогом" for i in ops}; self.near_numbers(d, ops, limit)
        d.need(f"платежей {len(ops)}, нужно не меньше {c['split_ops']} за {c['split_hours']} ч"); d.need(f"получателей {len(payees)}, нужно не меньше {c['split_payees']}"); d.need(f"каждый от {pct(c['split_near'])} порога {money(limit * 100)}, но ниже него; вместе {money(self.amount(ops))}")
        if n < c["min_history"]: d.refusals.append(f"раньше у счёта только {n} расходов, нужно не меньше {c['min_history']}: обычны ли такие платежи, неизвестно")
        self.funded(d, a, ops)
        self.novelty(d, "new_payees", "все получатели новые для счёта", a, payees, begin, ops)
        passed = {}
        for i in ops:
            for x in self.next[i]:
                if x.compatibility >= c["forward_q"] and self.seen(x.out_txn, cut) and self.to(x.out_txn) != a: passed.setdefault(self.to(i), x.out_txn)
        d.fact("payees_forwarded", f"переслали деньги дальше {len(passed)} из {len(payees)} получателей", len(passed) >= 2, sorted(passed.values(), key=self.key))
        enough = max(3, (len(payees) + 1) // 2)
        old = [x[-1] for p in payees if (x := self.known(a, p, begin, self.end(ops), cut))]
        if len(old) >= enough: d.usual("same_people", f"тем же людям платили с разрывом от недели {self.when(old, begin)}: {len(old)} из {len(payees)}", old)
        back = [x[-1] for p in payees if (x := self.paid(p, a, begin))]
        if len(back) >= enough: d.usual("payees_paid_before", f"эти получатели раньше сами платили счёту: {len(back)}", back)
        self.above(d, a, begin, limit, cut, None)
        d.assume("порядок одновременных операций", True, "число платежей за сутки от порядка не зависит")
        self.without_twins(d, ops, lambda kept: len(kept) >= c["split_ops"] and len({self.to(i) for i in kept}) >= c["split_payees"])
        return d

    def pair_windows(self):
        c = self.c
        return self.near_windows("СЦ-5", c["pair_near"], c["pair_hours"], lambda w, L: len(w) >= c["pair_ops"], lambda t: (t.sender_account_id, t.receiver_account_id))

    def pair_forms(self): return self.episodes(self.pair_windows(), self.join)

    def pair_check(self, f: Form, cut: int | None) -> Draft:
        c, d = self.c, Draft(); a, b, limit = f.key; ops = f.ops; begin = self.start(ops); n = self.history(a, begin); L = limit * 100
        d.roles = {i: "платёж под порогом" for i in ops}; self.near_numbers(d, ops, limit)
        d.need(f"платежей одному получателю {len(ops)}, нужно не меньше {c['pair_ops']} за {c['pair_hours']} ч"); d.need(f"каждый от {pct(c['pair_near'])} порога {money(L)}, но ниже него")
        extra = self.twins(ops)
        if len(ops) - len(extra) < c["pair_ops"]: d.refusals.append(f"возможные дубли записи: {len(extra)}; без них платежей меньше {c['pair_ops']}")
        self.funded(d, a, ops)
        band = [i for i in self.before(self.outs[a], begin) if c["pair_near"] * L <= self.t[i].amount_minor < L]
        d.fact("no_such_before", f"раньше платежей чуть ниже {money(L)}: {len(band)}", None if n < c["min_history"] else not band, ops, unknown=f"неизвестно, обычны ли они: раньше только {n} расходов")
        old = [i for i in self.paid(a, b, begin, c["known_days"]) if i in set(band)]
        if len(old) < c["pair_ops"] and cut is None: old = [i for i in self.pair[a, b] if self.at[i][0] >= self.end(ops) + c["known_days"] * DAY and c["pair_near"] * L <= self.t[i].amount_minor < L]
        if len(old) >= c["pair_ops"]: d.usual("same_series", f"такие же платежи этому получателю были с разрывом от недели {self.when(old, begin)}: {len(old)}", old[-20:])
        # плательщик, который сам платит этому получателю чуть ниже того же порога, обычную торговлю не показывает
        fans = [i for i in self.popular(b, {a}, cut) if not any(c["pair_near"] * L <= self.t[k].amount_minor < L and self.seen(k, cut) for k in self.pair[self.by(i), b])]
        if len(fans) >= c["popular_payers"]: d.usual("popular_receiver", f"получателю платят и другие счета: {len(fans)}; похоже на продавца", fans[:20])
        if len({self.t[i].amount_minor for i in ops}) == 1: d.usual("equal_sums", "все суммы равны: похоже на одинаковую цену или лимит", ops)
        self.above(d, a, begin, limit, cut, b)
        d.limits.append(f"MD-01 открыт: наименьшая близость к порогу {pct(d.numbers['nearness_min'])}, средняя {pct(d.numbers['nearness_mean'])}. Какая из них важнее, не решено.")
        d.assume("порядок одновременных операций", True, "число платежей за сутки от порядка не зависит")
        self.without_twins(d, ops, lambda kept: len(kept) >= c["pair_ops"])
        return d

    def near_numbers(self, d: Draft, ops, limit: int):
        near = [self.t[i].amount_minor / (limit * 100) for i in ops]
        d.numbers = dict(threshold_tenge=limit, payments=len(ops), total=self.amount(ops), nearness_min=round(min(near), 6), nearness_mean=round(sum(near) / len(near), 6))

    def funded(self, d: Draft, a: str, ops):
        paid = self.funding(a, ops)
        d.fact("single_funding", f"серию могло оплатить одно поступление {money(self.t[paid[0]].amount_minor)}" if paid else f"одного поступления на {pct(self.c['fund_share'])} серии за {self.c['fund_hours']} ч до неё нет", bool(paid), paid)

    def above(self, d: Draft, a: str, begin: int, limit: int, cut: int | None, to: str | None):
        big = [i for i in self.between("out", a, begin, begin + DAY, cut) if self.t[i].amount_minor >= limit * 100 and (to is None or self.to(i) == to)]
        if big: d.usual("above_threshold", f"в те же сутки есть перевод не ниже порога: {money(max(self.t[i].amount_minor for i in big))}; порога не избегали", big[:20])

    def without_twins(self, d: Draft, ops, enough):
        extra = set(self.twins(ops))
        d.assume("возможные дубли записей", True if not extra else bool(enough({i for i in ops if i not in extra})), f"возможных дублей {len(extra)}")

    # --- СЦ-6. Необычная серия
    def burst_forms(self):
        c, found = self.c, []
        for a, ops in self.outs.items():
            k = 0
            for n, i in enumerate(ops):
                while self.at[ops[k]][0] < self.at[i][0] - c["burst_minutes"] * MINUTE: k += 1
                if n + 1 < len(ops) and self.at[ops[n + 1]][0] == self.at[i][0]: continue
                if n + 1 - k >= c["burst_ops"]: found.append(Form("СЦ-6", (a,), tuple(ops[k:n + 1]), self.end(ops[k:n + 1])))
        return self.episodes(found, self.join)

    def burst(self, f: Form, cut: int | None) -> Draft:
        c, d, a, ops = self.c, Draft(), f.key[0], f.ops; begin = self.start(ops); last = max(ops, key=self.key); m = self.tx.facts[last]
        today = self.t[min(ops, key=self.key)].ts_local[:10]; days = {self.t[i].ts_local[:10] for i in self.before(self.outs[a], begin)} - {today}
        similar, growth = m["burst_similar_days"], m["activity_count_ratio"]
        d.roles = {i: "платёж серии" for i in ops}
        d.numbers = dict(payments=len(ops), lasted_min=round((self.at[last][0] - begin) / MINUTE, 2), past_days=len(days), similar_days=similar.value, growth=growth.value, night_share=round(sum(int(self.t[i].ts_local[11:13]) < 6 for i in ops) / len(ops), 4))
        d.need(f"платежей {len(ops)} за {hours(self.at[last][0] - begin)}, нужно не меньше {c['burst_ops']} за {c['burst_minutes']} мин")
        if len(days) < c["burst_days"]: d.refusals.append(f"прошлых дней с расходами {len(days)}, нужно не меньше {c['burst_days']}: сравнить серию не с чем")
        elif similar.value is None: d.refusals.append("похожие прошлые дни посчитать нельзя: " + (similar.reason or "нет данных"))
        d.fact("no_similar_days", f"похожих серий в прошлые дни: {similar.value}", None if similar.value is None or len(days) < c["burst_days"] else similar.value == 0, ops, unknown="прошлых дней мало")
        d.fact("activity_grew", f"операций за сутки в {growth.value:.1f} раза больше прошлого наибольшего" if growth.value is not None else "число операций за сутки", None if growth.value is None else growth.value >= c["burst_growth"], ops, unknown="сравнить не с чем")
        self.funded(d, a, ops)
        if similar.value is not None and similar.value >= c["burst_usual"]: d.usual("usual_bursts", f"похожие серии были в {similar.value} прошлых дня", self.before(self.outs[a], begin)[-20:])
        old = [x[-1] for p in sorted({self.to(i) for i in ops}) if (x := self.paid(a, p, begin))]
        if len(old) == len({self.to(i) for i in ops}): d.usual("known_payees", "всем этим получателям платили и раньше", old[:20])
        d.limits.append("Доля ночных операций дана справочно: часовой пояс неизвестен.")
        d.assume("порядок одновременных операций", True, "число платежей за час от порядка не зависит")
        self.without_twins(d, ops, lambda kept: len(kept) >= c["burst_ops"])
        return d

    # --- СЦ-7. Пробуждение
    def wake_forms(self):
        c, found = self.c, []
        for a, ops in self.outs.items():
            gaps, amounts = [], []
            for n, i in enumerate(ops):
                if n:
                    prev, gap = ops[n - 1], self.at[i][0] - self.at[ops[n - 1]][0]
                    if gap >= c["sleep_days"] * DAY and gaps and gap >= c["sleep_ratio"] * median(gaps) and self.at[prev][1] <= self.at[i][0]:
                        if not self.between("in", a, self.at[prev][1], self.at[i][0] - c["sleep_quiet_hours"] * HOUR - 1):
                            total, big, usual = 0, 0, median(amounts); went = self.between("out", a, self.at[i][0], self.at[i][0] + c["sleep_out_hours"] * HOUR)
                            for k, o in enumerate(went):
                                total += self.t[o].amount_minor; big = max(big, self.t[o].amount_minor)
                                if k + 1 < len(went) and self.at[went[k + 1]][0] == self.at[o][0]: continue
                                if total >= c["sleep_min_tenge"] * 100 and big >= c["sleep_amount"] * usual:
                                    data = dict(gap=gap, usual_gap=median(gaps), usual=usual, prior=n, prev=prev)
                                    found.append(Form("СЦ-7", (a, i), tuple(went[:k + 1]), self.end(went[:k + 1]), data))
                    gaps.append(gap)
                amounts.append(self.t[i].amount_minor)
        return self.episodes(found, self.join)

    def wake(self, f: Form, cut: int | None) -> Draft:
        c, d, a, ops, x = self.c, Draft(), f.key[0], f.ops, f.data; begin = self.start(ops); payees = sorted({self.to(i) for i in ops}); big = max(ops, key=lambda i: (self.t[i].amount_minor, self.key(i)))
        d.roles = {i: "расход после перерыва" for i in ops}
        d.numbers = dict(gap_days=round(x["gap"] / DAY, 3), usual_gap_days=round(x["usual_gap"] / DAY, 3), total=self.amount(ops), usual_amount=x["usual"], prior_payments=x["prior"])
        d.need(f"расходов не было {x['gap'] / DAY:.1f} дн., нужно не меньше {c['sleep_days']} дн. и {c['sleep_ratio']} обычных перерывов (обычный {x['usual_gap'] / DAY:.1f} дн.)"); d.need(f"поступлений за это время не было, последние {c['sleep_quiet_hours']} ч не в счёт")
        d.need(f"за сутки ушло {money(self.amount(ops))}, нужно от {money(c['sleep_min_tenge'] * 100)}"); d.need(f"наибольший платёж в {self.t[big].amount_minor / x['usual']:.1f} раза больше обычного, нужно в {c['sleep_amount']} раз")
        if x["prior"] < c["sleep_ops"]: d.refusals.append(f"до перерыва только {x['prior']} расхода, нужно не меньше {c['sleep_ops']}: обычный ритм неизвестен")
        came = [i for i in self.between("in", a, begin - c["sleep_quiet_hours"] * HOUR, begin) if self.at[i][1] <= begin]; new = [i for i in came if not self.paid(self.by(i), a, self.at[i][0])]
        d.fact("new_payer", "перед расходом деньги пришли от нового плательщика" if new else "поступления от нового плательщика перед расходом нет", bool(new), new[:20])
        d.fact("several_payees", f"получателей {len(payees)}", len(payees) > 1, ops)
        self.novelty(d, "new_payees", "все получатели новые для счёта", a, payees, begin, ops)
        if (old := self.paid(a, self.to(big), begin)): d.usual("known_payee", "главному получателю платили и раньше", old[-20:])
        if (alike := [i for i in self.before(self.outs[a], begin) if self.t[i].amount_minor >= c["sleep_similar"] * self.t[big].amount_minor]): d.usual("such_sums", "такие суммы бывали и до перерыва", alike[-20:])
        d.limits.append("Перерыв виден только в этом файле: счётом могли пользоваться через другие каналы.")
        d.assume("порядок одновременных операций", True, "перерыв и сумма за сутки от порядка не зависят")
        self.without_twins(d, ops, lambda kept: self.amount(kept) >= c["sleep_min_tenge"] * 100)
        return d

    # --- СЦ-8. Веер и сбор у третьего лица
    def fan_forms(self):
        c, rows, found = self.c, defaultdict(dict), []
        for x in self.flow.links:
            s, t = self.by(x.in_txn), self.to(x.out_txn)
            if s != t and c["fan_low"] <= x.ratio <= c["fan_high"] and x.in_minor >= c["fan_branch_tenge"] * 100 and x.delay_s <= c["fan_hours"] * 3600:
                old = rows[s, t].get(x.out_txn)
                if old is None or (x.delay_s, self.key(x.in_txn)) < (old.delay_s, self.key(old.in_txn)): rows[s, t][x.out_txn] = x       # у выхода один вход: ближайший
        for key, legs in rows.items():
            legs = sorted(legs.values(), key=lambda x: self.key(x.out_txn))
            if len({x.account_id for x in legs}) < c["fan_branches"]: continue
            for n, x in enumerate(legs):
                if n + 1 < len(legs) and self.at[legs[n + 1].out_txn][0] == self.at[x.out_txn][0]: continue
                low = self.at[x.out_txn][0] - c["fan_hours"] * HOUR; taken, best = set(), {}
                for y in reversed(legs[:n + 1]):
                    if self.at[y.in_txn][0] >= low and y.account_id not in best and y.in_txn not in taken: best[y.account_id] = y; taken.add(y.in_txn)
                pairs = [(y.in_txn, y.out_txn) for y in best.values()]
                if len(best) >= c["fan_branches"] and self.amount(i for i, _ in pairs) >= c["fan_total_tenge"] * 100:
                    ops = tuple(sorted({i for p in pairs for i in p}, key=self.key)); found.append(Form("СЦ-8", key, ops, self.end(ops), dict(pairs=sorted(pairs, key=lambda p: self.key(p[1])))))

        def join(forms):
            out, pairs = self.join(forms), {}
            for f in forms: pairs.update({o: i for i, o in f.data["pairs"]})
            return replace(out, data=dict(pairs=sorted(((i, o) for o, i in pairs.items()), key=lambda p: self.key(p[1]))))
        return self.episodes(found, join)

    def fan(self, f: Form, cut: int | None) -> Draft:
        c, d = self.c, Draft(); s, t = f.key; pairs = f.data["pairs"]; ins, outs = [i for i, _ in pairs], [o for _, o in pairs]; middle = sorted({self.to(i) for i in ins}); begin = self.start(ins)
        kept = [1 - self.t[o].amount_minor / self.t[i].amount_minor for i, o in pairs]; steps = [self.at[o][0] for o in outs]
        d.roles = {**{i: "веер" for i in ins}, **{o: "сбор" for o in outs}}
        d.numbers = dict(branches=len(middle), sent=self.amount(ins), received=self.amount(outs), retained=[round(k, 4) for k in kept], source=s, target=t)
        d.need(f"посредников {len(middle)}, нужно не меньше {c['fan_branches']}"); d.need(f"по веткам дальше ушло {pct(1 - max(kept))}–{pct(1 - min(kept))}, нужно {pct(c['fan_low'])}–{pct(c['fan_high'])}"); d.need(f"через посредников прошло {money(self.amount(ins))}, нужно от {money(c['fan_total_tenge'] * 100)}")
        own = set(f.ops); rest = [i for i in (*self.ins[t], *self.outs[t]) if i not in own and self.seen(i, cut)]
        if not rest: d.refusals.append(f"о получателе {t} в файле больше ничего нет: магазин это или частное лицо, неизвестно")
        d.fact("equal_retention", f"удержание по веткам различается на {100 * (max(kept) - min(kept)):.1f} пункта", max(kept) - min(kept) <= c["fan_spread"], f.ops)
        d.fact("synchronous", f"вторые шаги сошлись за {hours(max(steps) - min(steps))}, предел {c['fan_sync_hours']} ч", max(steps) - min(steps) <= c["fan_sync_hours"] * HOUR, outs)
        self.novelty(d, "new_intermediaries", "раньше отправитель посредникам не платил", s, middle, begin, ins)
        fans = self.popular(t, {s, *middle}, cut)
        if len(fans) >= c["popular_payers"]: d.usual("popular_receiver", f"получателю платят и другие, не связанные с отправителем: {len(fans)}; похоже на продавца", fans[:20])
        old = [x[-1] for m in middle if (x := self.known(s, m, begin, self.end(f.ops), cut))]
        if len(old) >= max(3, (len(middle) + 1) // 2): d.usual("same_people", f"этим же людям отправитель платил с разрывом от недели {self.when(old, begin)}: {len(old)}", old)
        origin = [x for x in self.between("in", s, begin - c["fan_hours"] * HOUR, begin) if self.at[x][1] <= begin and self.t[x].amount_minor >= c["fund_share"] * self.amount(ins)]
        if origin: d.roles[origin[-1]] = "начало истории"; d.numbers["origin"] = origin[-1]
        self.money_checks(d, pairs, cut, False)
        d.assume("порядок одновременных операций", True, "порядок шагов в каждой ветке известен")
        return d

    # --- СЦ-9. Общий посредник: признак счёта
    def routes(self, a: str, soft=False, cut: int | None = None) -> list[tuple[str, str]]:
        """Каждому расходу — ближайшее ещё не занятое поступление. Операция входит только в один маршрут. cut — известно только то, что к нему закончилось."""
        c, used, out = self.c, set(), []
        for o in self.outs[a]:
            if not self.seen(o, cut): continue
            t = self.t[o]; best = None
            for i in reversed(self.between("in", a, self.at[o][0] - c["hub_step_hours"] * HOUR, self.at[o][0] + (HOUR if soft else 0), cut)):
                late = self.at[i][1] > self.at[o][0]
                if (late and (not soft or self.at[i][0] >= self.at[o][1])) or i in used or self.t[i].amount_minor < c["hub_min_tenge"] * 100 or self.by(i) == t.receiver_account_id: continue
                if c["hub_low"] <= t.amount_minor / self.t[i].amount_minor <= 1: best = i; break
            if best: used.add(best); out.append((best, o))
        return out

    def hub_enough(self, routes) -> bool:
        c = self.c
        return len({self.by(i) for i, _ in routes}) >= c["hub_sources"] and len({self.to(o) for _, o in routes}) >= c["hub_payees"] and max(self.at[i][0] for i, _ in routes) - min(self.at[i][0] for i, _ in routes) >= c["hub_between_hours"] * HOUR

    def hub_forms(self):
        """По всему файлу — одна форма счёта. На момент — первая с ясным порядком, а если раньше неё условия сложились только при неизвестном порядке, то и та."""
        first, full = [], []
        for a in self.ds.accounts:
            if len(self.payers[a]) < self.c["hub_sources"]: continue
            form = lambda rows, unknown: Form("СЦ-9", (a,), tuple(sorted({i for r in rows for i in r}, key=self.key)), self.end([i for r in rows for i in r]), dict(pairs=rows, unknown=unknown))
            whole = {soft: self.routes(a, soft) for soft in (False, True)}; enough = {soft: bool(v) and self.hub_enough(v) for soft, v in whole.items()}
            if enough[False] or enough[True]: full.append(form(whole[not enough[False]], not enough[False]))
            clear = self.hub_first(a, False, whole[False], None); vague = self.hub_first(a, True, whole[True], clear and self.end([i for r in clear for i in r]))
            first += [form(rows, unknown) for rows, unknown in ((vague, True), (clear, False)) if rows]
        return first, full

    def hub_first(self, a: str, soft: bool, whole, before: int | None):
        """Маршруты в первый момент, когда их хватило; before — только раньше этого момента."""
        ops = (*self.outs[a], *self.ins[a]); even = len({self.at[i][1] - self.at[i][0] for i in ops}) == 1
        if even and not (whole and self.hub_enough(whole)): return None                        # при записях одной точности новые операции прежних маршрутов не меняют
        for cut in sorted({self.end(r) for r in whole} if even else {self.at[i][1] for i in ops}):
            if before is not None and cut >= before: return None
            rows = [r for r in whole if self.end(r) <= cut] if even else self.routes(a, soft, cut)
            if rows and self.hub_enough(rows): return rows
        return None

    def hub(self, f: Form, cut: int | None) -> Draft:
        c, d, a, pairs = self.c, Draft(), f.key[0], f.data["pairs"]; ins, outs = [i for i, _ in pairs], [o for _, o in pairs]; sources, payees = {self.by(i) for i in ins}, {self.to(o) for o in outs}
        came = [i for i in self.ins[a] if self.seen(i, cut)]; share = self.amount(ins) / self.amount(came); days = {self.t[i].ts_local[:10] for i in ins}; kept = sorted(1 - self.t[o].amount_minor / self.t[i].amount_minor for i, o in pairs)
        d.roles = {**{i: "вход маршрута" for i in ins}, **{o: "выход маршрута" for o in outs}}
        d.numbers = dict(routes=len(pairs), sources=len(sources), payees=len(payees), days=len(days), forwarded_share=round(share, 4))
        d.need(f"источников {len(sources)} и получателей {len(payees)}, нужно не меньше {c['hub_sources']} и {c['hub_payees']}"); d.need(f"маршрутов {len(pairs)}, шаг до {c['hub_step_hours']} ч, дальше уходит {pct(c['hub_low'])}–100 %"); d.need(f"между первым и последним маршрутом {hours(max(self.at[i][0] for i in ins) - min(self.at[i][0] for i in ins))}, нужно от {c['hub_between_hours']} ч")
        if f.data["unknown"]:
            d.refusals.append("поступление и расход одного из маршрутов прошли в одно время: без него условий не хватает"); d.assume("порядок одновременных операций", False, "если расход был раньше поступления, маршрута нет"); return d
        same = max((sum(x <= k <= x + c["fan_spread"] for k in kept) for x in kept), default=0)
        d.fact("most_forwarded", f"переслано {pct(share)} всех поступлений, порог {pct(c['hub_forward'])}", share >= c["hub_forward"], f.ops)
        d.fact("different_days", f"маршруты в {len(days)} разных дня, порог {c['hub_days']}", len(days) >= c["hub_days"], ins)
        d.fact("equal_retention", f"почти одинаковое удержание на {same} маршрутах, порог {c['hub_equal']}", same >= c["hub_equal"], f.ops)
        d.fact("many_sides", f"источников {len(sources)}, получателей {len(payees)}, порог {c['hub_many']} и {c['hub_many']}", min(len(sources), len(payees)) >= c["hub_many"], f.ops)
        when = defaultdict(list)
        for i, o in pairs: when[self.by(i), self.to(o)].append(i)
        weekly = [v for v in when.values() if max(self.at[i][0] for i in v) - min(self.at[i][0] for i in v) >= c["hub_week_days"] * DAY]
        if 2 * len(weekly) >= len(when): d.usual("same_pairs", f"одни и те же пары повторяются по неделям: {len(weekly)} из {len(when)}", [i for v in weekly for i in v][:20])
        fans = {p: self.popular(p, {a, *sources}, cut) for p in sorted(payees)}
        if all(len(v) >= c["popular_payers"] for v in fans.values()): d.usual("popular_receivers", "получателям платят и многие другие", [v[0] for v in fans.values()])
        if share < c["hub_small"]: d.usual("small_part", f"пересылка — малая часть оборота счёта: {pct(share)}", ins[:20])
        d.limits.append("Это признак счёта. На отдельные операции он не переносится.")
        self.money_checks(d, pairs, cut, False)
        d.assume("порядок одновременных операций", True, "порядок шагов в каждом маршруте известен")
        return d

    # --- эпизоды, исход, запись
    @staticmethod
    def join(forms: list[Form]) -> Form:
        ops = {}
        for f in forms: ops.update(dict.fromkeys(f.ops))
        last = max(forms, key=lambda f: f.done)
        return replace(last, ops=tuple(ops))

    def episodes(self, forms: list[Form], combine):
        """Окна с общей операцией — один эпизод. Первое обнаружение определяется по времени и от будущих окон не зависит."""
        first, full, groups = [], [], defaultdict(list)
        for f in forms: groups[f.key].append(f)
        for rows in groups.values():
            rows.sort(key=lambda f: (f.done, [self.key(i) for i in f.ops])); home, parts, n = {}, {}, 0
            while n < len(rows):
                wave = [f for f in rows[n:] if f.done == rows[n].done]; n += len(wave)
                for f in wave:                                           # сначала связываем всё, что сложилось в этот момент
                    near = sorted({home[i] for i in f.ops if i in home})
                    k = near[0] if near else len(parts) and max(parts) + 1
                    parts.setdefault(k, []).append(f)
                    for other in near[1:]: parts[k] += parts.pop(other)
                    for g in parts[k]:
                        for i in g.ops: home[i] = k
                for v in parts.values():
                    if min(f.done for f in v) == rows[n - 1].done: first.append(combine(v))
            full += [combine(v) for v in parts.values()]
        order = lambda f: (f.done, [self.key(i) for i in f.ops])
        return sorted(first, key=order), sorted(full, key=order)

    def verdict(self, d: Draft, counted: list) -> tuple[str, str]:
        if d.refusals: return "refused", "; ".join(d.refusals)
        if d.ordinary: return "ordinary", "; ".join(x["text"] for x in d.ordinary)
        firm = [f for f in counted if f["kind"] == "fact"]; n = f"подкрепляющих фактов {len(counted)}"
        if len(counted) < 2: return "flag", f"{n}, для усиленной отметки нужно не меньше двух"
        if not firm: return "flag", f"{n}, но все они только о новых получателях"
        return ("flag", d.capped) if d.capped else ("strong", f"{n}, обычного объяснения в файле не найдено")

    def versions(self, f: Form, d: Draft, cut: int | None, cut_ts: str | None) -> Used:
        """Связи и пути находки. Пересобранные не по всему файлу получают свой ID: под прежним открылись бы другие числа."""
        basis = lambda accounts, skip=(): dict(rule="accounts_until", accounts=sorted(accounts), until=cut, excluded=sorted(skip))
        if cut is not None: d.links = [m09.version(self.run_id, x, cut_ts, basis([x.account_id])) for x in d.links]
        if not d.paths: return Used(tuple(d.links), ())
        p, (flow, reach) = f.data["path"], f.data["made"]; where = basis(reach, f.data["direct"])        # круг СЦ-2 собран без прямых возвратов в обоих срезах
        links = {i: m09.version(self.run_id, flow.link[i], cut_ts, where) for i in p.link_ids}
        path = m09.version(self.run_id, p, cut_ts, where, {i: x.link_id for i, x in links.items()}); d.paths = [path.path_id]
        return Used((*d.links, *links.values()), (path,))

    def finding(self, f: Form, cut: int | None, check_form, first_seen=()) -> ScenarioFinding:
        k, d = CATALOG[f.code], check_form(f, cut); ops = tuple(sorted(f.ops, key=self.key)); steps = tuple(sorted({*ops, *d.roles}, key=self.key))
        verdict, reason = self.verdict(d, [x for x in d.facts if x["counted"]])
        if "ti1" in d.numbers:
            others = [x for x in d.facts if x["counted"] and x["code"] != "unusual_amount"]; unusual = next(x for x in d.facts if x["code"] == "unusual_amount"); need = self.c["z_unusual"]
            for title, name in (("TI-1: база — вся история", "all_history"), ("TI-1: база без последних 12 часов", "without_recent")):
                v, _ = self.verdict(d, others + ([unusual] if d.numbers["ti1"][name] >= need else [])); d.assume(title, v == verdict, "исход тот же" if v == verdict else "исход был бы другим")
        accounts = tuple(sorted({a for i in steps for a in (self.by(i), self.to(i))})); begin = self.start(ops); slice_ = "retro" if cut is None else "as_of"
        done = self.end(ops) if cut is None else cut; closing = tuple(i for i in ops if self.at[i][1] == done)
        cut_ts = None if cut is None else max(self.t[i].ts_local for i in closing)
        used = self.versions(f, d, cut, cut_ts)
        token = hash_json([self.run_id, f.code, slice_, f.key if f.code in ("СЦ-4", "СЦ-5") else None, ops])[:16]; origin = hash_json([sorted(ops), k.family])[:16]
        same = sorted({j for i in steps for j in self.pair[self.by(i), self.to(i)] if j not in steps and self.at[j] == self.at[i] and self.t[j].amount_minor == self.t[i].amount_minor and self.seen(j, cut)}, key=self.key)
        if same: d.limits.append(f"В файле есть полностью такие же операции той же секунды: {', '.join(same[:5])}. Какая из них входит в находку, определить нельзя, показана одна из них.")
        limits = [*BASE, *d.limits] + (["Поиск M09 достиг предела: найдены не все пути."] if d.truncated else []) + ([d.capped[0].upper() + d.capped[1:] + "."] if d.capped else [])
        self.used[f"scn_{token}"] = used
        return check("C-02.scenario", ScenarioFinding(
            f"scn_{token}", f"res_{token}", self.ds.dataset_id, self.run_id, f.code, k.title, k.typology, k.family, "hypothesis", slice_, cut_ts, closing, tuple(first_seen), k.subject, f.key[0] if k.subject == "account" else ops[0], verdict, reason,
            tuple(dict(txn_id=i, **{"from": self.by(i), "to": self.to(i)}, ts=self.t[i].ts_local, amount_minor=self.t[i].amount_minor, role=d.roles.get(i, "шаг")) for i in steps), accounts,
            self.t[ops[0]].ts_local, max(self.t[i].ts_local for i in ops), tuple(d.conditions), tuple(d.facts), tuple(d.ordinary), tuple(d.refusals), k.alternatives, k.refutes, tuple(d.assumptions),
            {a: self.history(a, begin) for a in accounts}, d.numbers, tuple(d.paths), tuple(x.link_id for x in d.links), None if not d.links else "COMPATIBLE_SEQUENCE" if any(x.link_level != "PROBABLE_LINK" for x in d.links) else "PROBABLE_LINK", d.truncated, origin, tuple(limits)))

    # --- почему сценарий не сработал
    def absence(self, i: str) -> dict[str, str]:
        """Для каждого сценария — ближайшее к операции значение и чего не хватило. Смотрит на весь файл."""
        c, t, (at, _) = self.c, self.t[i], self.at[i]; a, b = t.sender_account_id, t.receiver_account_id; out = {}
        if a == b: return {k: "перевод самому себе: денег между счетами не переместил" for k in CATALOG}
        links = self.back[i] + self.next[i]
        if links:
            x = max(links, key=lambda x: (x.compatibility, -x.delay_s, x.out_txn, x.in_txn))
            out["СЦ-1"] = f"ближайшая пара {x.in_txn} → {x.out_txn}: вход {money(x.in_minor)}, через {m09._hours(x.delay_s)} ушло {pct(x.ratio)}, совместимость {x.compatibility:.2f}; нужно от {money(c['forward_min_tenge'] * 100)} и {c['forward_q']}" + ("; деньги вернулись отправителю, это прямой возврат" if self.by(x.in_txn) == self.to(x.out_txn) else "")
        else: out["СЦ-1"] = "нет ни входа перед этой операцией, ни выхода после неё в пределах 72 ч"
        back = [p for p in self.flow.paths if p.kind == "return" and p.source_txn_ids == (i,)]
        out["СЦ-2"] = f"могло вернуться до {pct(max(p.return_upper for p in back))}, посредников {max(len({s['to'] for s in p.steps} - {a}) for p in back)}; нужно {pct(c['return_u'])} и не меньше двух" if back else "возврата хотя бы половины суммы отправителю не найдено"
        payers = {x: len({self.by(k) for k in self.between("in", x, at - c["collect_hours"] * HOUR, at)}) for x in (a, b)}; x = max(payers, key=lambda x: (payers[x], x))
        out["СЦ-3"] = f"счёту {x} за {c['collect_hours']} ч платили {payers[x]} плательщиков, нужно {c['collect_payers']}" if payers[x] < c["collect_payers"] else f"плательщиков у счёта {x} {payers[x]}, но собрано меньше {money(c['collect_min_tenge'] * 100)} или за {c['collect_out_hours']} ч не ушло {pct(c['collect_share'])}"
        limit = next((L for L in c["thresholds_tenge"] if c["split_near"] * L * 100 <= t.amount_minor < L * 100), None)
        for code, near, name in (("СЦ-4", c["split_near"], "split"), ("СЦ-5", c["pair_near"], "pair")):
            if limit is None or t.amount_minor < near * limit * 100: out[code] = f"сумма {money(t.amount_minor)} не попадает под порог (от {pct(near)} порога, но ниже него)"; continue
            row = [k for k in self.between("out", a, at - DAY, at + DAY) if near * limit * 100 <= self.t[k].amount_minor < limit * 100 and (name == "split" or self.to(k) == b)]; best = self.densest(row, i, DAY)
            out[code] = f"таких платежей за сутки {len(best)}" + (f" {len({self.to(k) for k in best})} получателям; нужно {c['split_ops']} и {c['split_payees']}" if name == "split" else f"; нужно {c['pair_ops']}")
        near = self.densest(self.between("out", a, at - c["burst_minutes"] * MINUTE, at + c["burst_minutes"] * MINUTE), i, c["burst_minutes"] * MINUTE)
        out["СЦ-6"] = f"за {c['burst_minutes']} мин у счёта {len(near)} расходов, нужно {c['burst_ops']}"
        gap = self.tx.facts[i]["gap_days"]; day = self.amount(self.between("out", a, at, at + DAY))
        out["СЦ-7"] = (f"перерыв перед операцией {gap.value:.1f} дн., нужно не меньше {c['sleep_days']} и {c['sleep_ratio']} обычных перерывов" if gap.value is not None else f"перерыв неизвестен: {gap.reason or 'раньше расходов не было'}") + f"; за сутки ушло {money(day)}, нужно от {money(c['sleep_min_tenge'] * 100)}"
        sides = {(self.by(x.in_txn), self.to(x.out_txn)) for x in links if c["fan_low"] <= x.ratio <= c["fan_high"]}; most = 0
        for s, z in sides:
            most = max(most, len({x.account_id for o in self.ins[z] for x in self.back[o] if self.by(x.in_txn) == s and c["fan_low"] <= x.ratio <= c["fan_high"]}))
        out["СЦ-8"] = f"посредников между теми же двумя счетами {most}, нужно {c['fan_branches']}" if most else "операция не входит в двухшаговый перевод с подходящими суммами"
        rows = {x: self.routes(x) for x in (a, b)}; x = max(rows, key=lambda x: (len(rows[x]), x))
        out["СЦ-9"] = f"у счёта {x} маршрутов {len(rows[x])}, источников {len({self.by(k) for k, _ in rows[x]})}, получателей {len({self.to(k) for _, k in rows[x]})}; нужно по {c['hub_sources']} и не меньше {c['hub_between_hours']} ч между маршрутами"
        return out

    def densest(self, ops: list[str], i: str, width: int) -> list[str]:
        """Самое полное окно заданной длины, в которое входит операция i."""
        best = []
        for first in ops:
            low = self.at[first][0]; row = [k for k in ops if low <= self.at[k][0] <= low + width]
            if i in row and len(row) > len(best): best = row
        return best

    def run(self) -> tuple[tuple[ScenarioFinding, ...], tuple[ScenarioFinding, ...]]:
        moment, whole = [], []
        for forms, how in ((self.forward_forms, self.forward), (self.circle_forms, self.circle_check), (self.collect_forms, self.collect), (self.split_forms, self.split), (self.pair_forms, self.pair_check),
                           (self.burst_forms, self.burst), (self.wake_forms, self.wake), (self.fan_forms, self.fan), (self.hub_forms, self.hub)):
            first, full = (sorted(v, key=lambda f: (f.done, [self.key(i) for i in f.ops], f.key[-1] if f.code in ("СЦ-4", "СЦ-5") else 0)) for v in forms())
            early = [self.finding(f, f.done, how) for f in first]; users = defaultdict(list)
            for x in early:
                for s in x.steps: users[s["txn_id"]].append(x)
            for f in full:
                near = {x.finding_id: x for i in f.ops for x in users[i] if f.code != "СЦ-4" or x.numbers["threshold_tenge"] == f.key[-1]}
                whole.append(self.finding(f, None, how, [x.finding_id for x in sorted(near.values(), key=lambda x: (x.cut_ts, x.finding_id))]))
            moment += early; self.books.clear()
        return tuple(moment), tuple(whole)


def result(x: ScenarioFinding) -> AnalyticalResult:
    """Та же находка как C-02: число засчитанных фактов. Это не балл и не вероятность."""
    refused = x.verdict == "refused"
    return check("C-02", AnalyticalResult(x.result_id, x.run_id, MODULE, x.code, x.subject_type, x.subject_id, "supporting_facts", None if refused else sum(f["counted"] for f in x.facts), "count", "insufficient_data" if refused else "ok", x.signal_family, "hypothesis",
                                          tuple(s["txn_id"] for s in x.steps), x.account_ids, x.time_from, x.time_to, x.refusals, x.limitations, x.time_slice, x.cut_ts))


@dataclass(frozen=True)
class Scenarios:
    """Два среза отдельно: moment — на момент, когда форма сложилась; findings — по всему файлу. Истории собраны из findings."""
    moment: tuple[ScenarioFinding, ...]
    findings: tuple[ScenarioFinding, ...]
    stories: Stories
    used: dict[str, Used] = field(default_factory=dict)

    def versions(self) -> Used:
        """Связи и пути, собранные не по всему файлу: в Flow их нет."""
        rows = [self.used[x.finding_id] for x in (*self.moment, *self.findings) if x.finding_id in self.used]
        return Used(tuple({x.link_id: x for u in rows for x in u.links if x.basis}.values()), tuple({x.path_id: x for u in rows for x in u.paths if x.basis}.values()))

    @cached_property
    def by_id(self) -> dict[str, ScenarioFinding]: return {x.finding_id: x for x in (*self.moment, *self.findings)}

    def of(self, transaction_id: str) -> list[ScenarioFinding]: return [x for x in self.findings if any(s["txn_id"] == transaction_id for s in x.steps)]

    def summary(self) -> dict: return dict(self.stories.totals, first_detections=len(self.moment))


def assess(ds: CanonicalDataset, run_id: str, tx: Transactions, accounts: Accounts, flow: Flow, conf: dict | None = None, flow_conf: dict | None = None) -> Scenarios:
    s = scan(ds, run_id, tx, accounts, flow, conf, flow_conf); moment, whole = s.run()
    return Scenarios(moment, whole, build(ds, whole), s.used)


def scan(ds, run_id, tx, accounts, flow, conf=None, flow_conf=None) -> Scan:
    return Scan(ds, run_id, tx, accounts, flow, {**PARAMS, **(conf or {})}, {**m09.PARAMS, **(flow_conf or {})})
