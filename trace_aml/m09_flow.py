"""M09. Реконструкция возможного движения денег: C-01 -> C-04 и C-02. ANALYTICAL_MODULE_SPEC, раздел 8.

Модуль отвечает «куда деньги могли уйти и насколько это однозначно». Он не находит те же самые деньги и не ставит баллов.
Порядок: связи внутри счёта -> границы -> разделение и объединение -> маршруты -> возврат -> другие объяснения.

Одновременные операции (решение по MD-02): порядок не выбирается. Вход и выход одного времени не связываются, а попадают в undetermined.
Границы остальных связей считаются по всем возможным порядкам.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cached_property
from heapq import heappop, heappush

import networkx as nx

from .contracts import AnalyticalResult, FlowLink, FlowPath, Transaction, check
from .flow_ledger import Ledger
from .identity import hash_json
from .m02_normalization import CanonicalDataset, span
from .m03_quality import Quality, ledger

MODULE, VERSION = "M09", "1.2.0"
PARAMS = dict(window_hours=72, delay_free_hours=6, half_life_hours=6, probable_q=.25, single_q=.8, max_account_ops=200, max_weak=20, max_steps=5, max_routes=50,
              return_min_tenge=100_000, return_report=.5, max_flow_ops=2000)
HOUR = 3_600_000_000                                  # микросекунды
TITLES = dict(transit="транзит", split="разветвление", merge="объединение", many_to_many="несколько входов и выходов", chain="цепочка", **{"return": "возможный возврат"})
NOT_SAME = "Деньги взаимозаменяемы: связь не означает, что переданы те же самые тенге."
TIMING = "Вопрос FR-2 открыт: какая из трёх временных характеристик набора полезнее, на размеченных данных не проверено. Близость последнего входа к первому выходу не доказывает сбор средств и не повышает риск."
UNKNOWN = "Начальный остаток и полнота файла неизвестны, поэтому обязательный объём связи равен 0: может быть и другой источник."


@dataclass(frozen=True, slots=True)
class Undetermined:
    """Вход и выход одного счёта в одно время. Связь не утверждается, но и не исключается."""
    account_id: str
    in_txn: str
    out_txn: str
    possible_upper: int


@dataclass(frozen=True)
class Flow:
    links: tuple[FlowLink, ...]
    paths: tuple[FlowPath, ...]
    results: tuple[AnalyticalResult, ...]
    undetermined: tuple[Undetermined, ...]
    truncated: tuple[dict, ...]                     # где достигнут предел: там «найдены не все», а не «других нет»

    @cached_property
    def link(self) -> dict[str, FlowLink]:
        return {x.link_id: x for x in self.links}

    @cached_property
    def path(self) -> dict[str, FlowPath]:
        return {x.path_id: x for x in self.paths}

    def between(self, in_txn: str, out_txn: str) -> FlowLink | None:
        return next((x for x in self.links if x.in_txn == in_txn and x.out_txn == out_txn), None)

    def of(self, transaction_id: str) -> tuple[FlowPath, ...]:
        return tuple(p for p in self.paths if any(s["txn_id"] == transaction_id for s in p.steps))

    def summary(self) -> dict:
        kinds = Counter(p.kind for p in self.paths)
        return dict(links=len(self.links), probable_links=sum(x.link_level == "PROBABLE_LINK" for x in self.links), paths={k: kinds[k] for k in TITLES}, undetermined_pairs=len(self.undetermined), truncated=len(self.truncated))


def ramp(x: float, zero: float, one: float) -> float:
    return min(1.0, max(0.0, (x - zero) / (one - zero)))


def compatibility(ratio: float, delay_hours: float, free: float = 6, half_life: float = 6) -> float:
    """F-FR-01. Мера совместимости суммы и времени, не вероятность. После 6 ч ослабевает вдвое каждые 6 ч."""
    if delay_hours <= 0: return 0.0
    return ramp(ratio, .75, .85) * ramp(ratio, 1.10, 1.02) * 2 ** (-max(0.0, delay_hours - free) / half_life)


def money(minor: int) -> str:
    whole, part = divmod(minor, 100)
    return f"{whole:,}".replace(",", " ") + (f",{part:02d}" if part else "") + " ₸"


class _Flow:
    def __init__(self, ds: CanonicalDataset, run_id: str, conf: dict, quality: Quality | None, openings: dict[str, int]):
        self.ds, self.run_id, self.c, self.openings = ds, run_id, conf, openings
        self.tx = ds.by_id
        self.window = int(conf["window_hours"] * HOUR)
        if not 0 < conf["window_hours"] <= 168: raise ValueError("Окно M09 должно быть от 0 до 168 часов.")
        self.span = {t.transaction_id: span(t) for t in ds.transactions}
        self.ledgers: dict[str, Ledger] = {}
        self.links: dict[tuple[str, str], FlowLink] = {}
        self.next: dict[str, list[FlowLink]] = defaultdict(list)          # совместимые продолжения операции
        self.before: dict[str, list[str]] = defaultdict(list)
        self.twins: dict[str, dict] = {}
        self.outs_after: dict[str, list[str]] = defaultdict(list)         # все выходы в окне после входа
        self.undetermined, self.paths, self.results = [], {}, []
        self.limits: dict[tuple, dict] = {}
        self.good: dict[str, list[str]] = {}                               # выход -> совместимые входы, в том числе одновременные с ним
        self.cache, self.last = {}, {}
        self.usual = defaultdict(list)                                    # пара счетов -> [(конец операции, ID)]
        for t in ds.transactions: self.usual[t.sender_account_id, t.receiver_account_id].append((self.span[t.transaction_id][1], t.transaction_id))
        for v in self.usual.values(): v.sort()
        self.data_limits = tuple(r for f in quality.fitness if f.analysis == "flow_bounds" for r in f.reasons if "остатков нет" not in r) if quality else ()

    # --- основа
    def limited(self, where: str, account: str, operation: str, reason: str):
        """Предел поиска: одна запись на счёт и вид предела, сколько раз достигнут и первый пример."""
        self.limits.setdefault((where, account, reason), dict(where=where, account_id=account, transaction_id=operation, reason=reason, count=0))["count"] += 1

    def key(self, i: str):
        """Порядок вывода задают данные; ID различает только операции, одинаковые во всём остальном."""
        t = self.tx[i]
        return (*self.span[i], t.sender_account_id, t.receiver_account_id, t.amount_minor, i)

    def delay(self, a: str, b: str) -> int:
        return self.span[b][0] - self.span[a][0]

    def q(self, inside: int, outside: int, delay: int) -> float:
        return compatibility(outside / inside, delay / HOUR, self.c["delay_free_hours"], self.c["half_life_hours"])

    def bounds(self, a: str, I: set[str], O: set[str], low: int, high: int) -> tuple[int, int, dict]:
        """(lower, upper, сценарий). При неизвестном остатке lower = 0, а upper ограничен только суммами."""
        b = self.ledgers[a]; scenario = dict(opening=b.opening, lower=low, upper=high)
        if a in self.openings: return low, high, scenario
        return 0, min(sum(b.ins[i].amount for i in I), sum(b.outs[o].amount for o in O)), scenario

    # --- F-FR-01, F-FR-02: связи
    def account(self, a: str, only: set[str] | None = None):
        ins, outs = self.ds.incoming(a), self.ds.outgoing(a)
        b = self.ledgers[a] = ledger(self.ds, a, self.openings.get(a))
        if not ins or not outs: return
        twins = self.twins[a] = defaultdict(list)
        for i in b.ins.values(): twins[i.start, i.end].append(i.id)
        limit = self.c["max_account_ops"]
        for o in sorted(b.outs if only is None else only, key=self.key):
            found, unclear = [], []
            for group in b.back(o, b.outs[o].start - self.window, limit):
                if group is None: self.limited("account", a, o, f"в окне больше {limit} входов: проверены только ближайшие"); break
                for i, slack in group:
                    if i.end <= b.outs[o].start: found.append((i, slack))
                    else: unclear.append(i.id)
            self.undetermined += [Undetermined(a, i, o, min(b.ins[i].amount, b.outs[o].amount)) for i in unclear]
            strength = {i.id: self.q(i.amount, b.outs[o].amount, b.outs[o].start - i.start) for i, _ in found}
            maybe = [i for i in unclear if ramp(b.outs[o].amount / b.ins[i].amount, .75, .85) * ramp(b.outs[o].amount / b.ins[i].amount, 1.10, 1.02) > 0]
            self.good[o] = [i for i, q in strength.items() if q > 0] + maybe
            shared, weak, last = {}, 0, None
            for i, slack in found:                                       # от ближних к дальним; одновременные не разделяются
                self.outs_after[i.id].append(o); self.before[o].append(i.id)
                if not strength[i.id]:
                    if weak >= self.c["max_weak"] and i.start != last: self.limited("weak", a, o, f"связи, несовместимые по сумме, показаны только ближайшие ({self.c['max_weak']}): остальные возможны по деньгам, но ничем не выделяются"); continue
                    weak += 1; last = i.start
                x = self.link(a, i.id, o, slack, shared)
                if x.compatibility > 0: self.next[i.id].append(x)

    def link(self, a: str, i: str, o: str, slack: int | None = None, shared: dict | None = None) -> FlowLink:
        """Связь из уже построенных или новая: набору нужны и те слабые связи, которые отдельно не показаны."""
        if (i, o) not in self.links:
            b = self.ledgers[a]; e = b.ins[i]
            self.links[i, o] = self.make_link(b, a, i, o, slack, self.pair_q(i, o), [j for j in self.good[o] if j != i], [j for j in self.twins[a][e.start, e.end] if j != i], {} if shared is None else shared)
        return self.links[i, o]

    def pair_q(self, i: str, o: str) -> float:
        return self.q(self.tx[i].amount_minor, self.tx[o].amount_minor, self.delay(i, o))

    def make_link(self, b, a, i, o, slack, q, rivals, same, shared) -> FlowLink:
        t, u, c = self.tx[i], self.tx[o], self.c
        low, high, scenario = self.bounds(a, {i}, {o}, *b.pair(i, o, slack))
        scenario["opening_to_break"] = b.opening_to_break(i, o)
        group = None
        if same:
            key = b.ins[i].start, b.ins[i].end
            if key not in shared: shared[key] = b.group({i, *same}, {o})
            scenario["group"] = shared[key]
            group = shared[key] if a in self.openings else (0, min(b.ins[i].amount + sum(b.ins[j].amount for j in same), b.outs[o].amount))
        level = "PROBABLE_LINK" if q >= c["probable_q"] else "COMPATIBLE_SEQUENCE"
        trust = "medium" if q >= c["single_q"] and not rivals else "low"          # high требует подтверждённых остатка и полноты
        ratio = u.amount_minor / t.amount_minor; delay = self.delay(i, o) / 1e6
        reasons = [f"выход через {_hours(delay)} после входа", f"выход составляет {ratio:.1%} входа"]
        if rivals: reasons.append(f"есть другие совместимые входы: {len(rivals)}")
        if same: reasons.append(f"одновременно пришло ещё входов: {len(same)}; делить выход между ними по файлу нельзя")
        return check("C-04.link", FlowLink("lnk_" + hash_json([self.run_id, i, o])[:16], a, i, o, t.ts_local, u.ts_local, t.amount_minor, u.amount_minor, delay, round(ratio, 6), q, low, high, high - low, scenario,
                                           b.conventions(i, o), level, trust, tuple(sorted(rivals, key=self.key)), tuple(sorted(same, key=self.key)), group, tuple(reasons)))

    # --- сборка C-04
    def add(self, kind: str, ops: list[str], links: list[FlowLink], source, target, between, bounds, strength, formulas, *, retained, conventions=None, level="COMPATIBLE_SEQUENCE", trust="low", reasons=(), limits=(), explanations=(), truncated=False, returned=(None, None), timing=None):
        ops = sorted(ops, key=self.key); path = "flw_" + hash_json([self.run_id, kind, ops])[:16]
        low, high, scenario = bounds
        first, last = min(self.span[i][0] for i in source), max(self.span[i][0] for i in target)
        inside, outside = sum(self.tx[i].amount_minor for i in source), sum(self.tx[i].amount_minor for i in target)
        steps = tuple(dict(txn_id=i, **{"from": self.tx[i].sender_account_id, "to": self.tx[i].receiver_account_id}, ts=self.tx[i].ts_local, amount_minor=self.tx[i].amount_minor, level="OBSERVED") for i in ops)
        books = {a: self.ledgers[a] for a in between}; given = all(a in self.openings for a in between)
        assumptions = dict(opening_balance={a: self.openings.get(a, "unknown") for a in between}, balance_min={a: b.need_min for a, b in books.items()}, balance_strict={a: b.need_strict for a, b in books.items()}, complete=False)
        breaks = [f"на счёте {a} до начала файла было не меньше {money(x)}: тогда связь необязательна" for a, x in scenario.get("break", {}).items()]
        breaks += ["документ показывает другое назначение или другой источник платежа", "в файле нет части операций этих счетов"]
        base = [NOT_SAME] + ([] if given else [UNKNOWN]) + ["Полный объём файла не подтверждён."] + list(self.data_limits)
        self.paths[path] = FlowPath(path, self.ds.dataset_id, self.run_id, "retro", kind, tuple(sorted(source, key=self.key)), tuple(sorted(target, key=self.key)), tuple(between), steps, tuple(x.link_id for x in links),
                                    min(self.tx[i].ts_local for i in source), max(self.tx[i].ts_local for i in target), (last - first) / 1e6, inside, outside, round(outside / inside, 6), tuple(retained), low, high, high - low,
                                    {k: v for k, v in scenario.items() if k != "break"}, "bounds", conventions, strength, level, trust, assumptions, (), tuple(explanations), tuple(breaks), tuple(reasons), tuple(base) + tuple(limits),
                                    dict(module_id=MODULE, version=VERSION, formula_ids=list(formulas)), *returned, truncated, timing)
        return path

    def explain(self, links: list[FlowLink], outs: list[str], returning=False) -> list[dict]:
        """8.7. Другие объяснения, которые файл не позволяет отбросить."""
        out = []
        rivals = sorted({j for x in links for j in x.rivals} - {x.in_txn for x in links}, key=self.key)
        if rivals: out.append(dict(type="other_source", text=f"выход мог быть оплачен другим входом, подходящих входов: {len(rivals)}", source_transaction_ids=tuple(rivals[:20])))
        inside = {x.in_txn for x in links}
        partly = sorted({i for o in outs for i in self.before.get(o, ())} - inside - set(rivals) - set(outs), key=self.key)
        if partly: out.append(dict(type="partial_source", text=f"часть суммы могла прийти из других поступлений за окно, их {len(partly)}", source_transaction_ids=tuple(partly[-20:])))
        out.append(dict(type="own_money", text="выход мог быть оплачен деньгами, которые уже были на счёте", source_transaction_ids=()))
        earlier = []
        for o in outs:
            t = self.tx[o]; same = self.usual[t.sender_account_id, t.receiver_account_id]; k = bisect_right(same, (self.span[o][0], "\U0010ffff"))
            earlier += [j for _, j in same[max(0, k - 20):k] if j not in outs]
        if earlier: out.append(dict(type="usual_payment", text=f"тем же получателям платили и раньше, показано прежних операций: {len(set(earlier))}; это может быть обычный платёж", source_transaction_ids=tuple(sorted(set(earlier), key=self.key)[-20:])))
        if returning: out.append(dict(type="ordinary_return", text="возврат долга, отмена покупки, взаимозачёт или общий бюджет выглядят так же", source_transaction_ids=()))
        out.append(dict(type="coincidence", text="суммы и время могли совпасть случайно", source_transaction_ids=()))
        return out

    # --- транзит, F-FR-01
    def transit(self):
        for i in sorted(self.next, key=self.key):
            for x in self.next[i]:
                if self.tx[x.in_txn].sender_account_id == self.tx[x.out_txn].receiver_account_id: continue             # прямой возврат строит returns()
                partial = [f"частичный проход: дальше ушло {x.ratio:.1%}"] if x.ratio < .85 else []
                self.add("transit", [i, x.out_txn], [x], [i], [x.out_txn], [x.account_id], (x.flow_lower, x.flow_upper, self.scenario(x)), x.compatibility, ("F-FR-01", "F-FR-02", "F-FR-05"), retained=[_keep(x.in_minor, x.out_minor)],
                         conventions=x.conventions, level=x.link_level, trust=x.confidence, reasons=x.reasons + tuple(partial), explanations=self.explain([x], [x.out_txn]))

    @staticmethod
    def scenario(x: FlowLink) -> dict:
        s = x.scenario
        return dict(opening=s["opening"], lower=s["lower"], upper=s["upper"], **{"break": {x.account_id: s["opening_to_break"]} if s["opening_to_break"] else {}})

    # --- разветвление и объединение, F-FR-04
    def joint(self, I: list[str], O: list[str]) -> float:
        """Совместимость набора: общие суммы и самый долгий разрыв, от первого входа до последнего выхода."""
        inside, outside = sum(self.tx[i].amount_minor for i in I), sum(self.tx[o].amount_minor for o in O)
        return self.q(inside, outside, max(self.span[o][0] for o in O) - min(self.span[i][0] for i in I))

    def timing(self, I: list[str], O: list[str]) -> dict:
        """FR-2. Три временные характеристики набора рядом. Сила набора берётся из полной длительности; остальные две только описывают."""
        amount = lambda ops: sum(self.tx[x].amount_minor for x in ops)
        mean = lambda ops: Fraction(sum(self.span[x][0] * self.tx[x].amount_minor for x in ops), amount(ops))
        first_in, last_in, first_out, last_out = (f(self.span[x][0] for x in ops) for f, ops in ((min, I), (max, I), (min, O), (max, O)))
        gaps = dict(full=last_out - first_in, sync=first_out - last_in, weighted=mean(O) - mean(I))
        return dict(**{f"{k}_s": float(v / 10 ** 6) for k, v in gaps.items()}, collect_s=(last_in - first_in) / 1e6, payout_s=(last_out - first_out) / 1e6,
                    compatibility={k: self.q(amount(I), amount(O), v if k != "weighted" else float(v)) for k, v in gaps.items()}, strength_basis="full", validated=False)

    def pattern(self, a: str, I: list[str], O: list[str], q: float):
        b = self.ledgers[a]; links = [self.link(a, i, o) for i in I for o in O if o in self.window_outs[i]]
        kind = "split" if len(I) == 1 else "merge" if len(O) == 1 else "many_to_many"
        low, high, scenario = self.bounds(a, set(I), set(O), *b.group(set(I), set(O)))
        model = [x.conventions for x in links if x.conventions]; total_in, total_out = sum(self.tx[i].amount_minor for i in I), sum(self.tx[o].amount_minor for o in O)
        books = {r: (max(0, sum(m[r][0] for m in model)), min(total_in, total_out, sum(m[r][1] for m in model))) for r in ("fifo", "lifo")} if len(model) == len(links) else None
        if books: books["pro_rata"] = sum(m["pro_rata"] for m in model)
        reasons = [f"входов {len(I)}, выходов {len(O)}", f"вместе дальше ушло {total_out / total_in:.1%}, удержано {_keep(total_in, total_out):.1%}", f"от первого входа до последнего выхода {_hours((max(self.span[o][0] for o in O) - min(self.span[i][0] for i in I)) / 1e6)}"]
        spans = Counter(self.span[i] for i in I)
        if max(spans.values()) > 1: reasons.append("часть входов пришла одновременно: показан общий объём, без деления между ними")
        inside = {*I, *O}
        self.add(kind, I + O, links, I, O, [a], (low, high, scenario), q, ("F-FR-02", "F-FR-04", "F-FR-05"), retained=[_keep(total_in, total_out)], conventions=books, reasons=reasons,
                 limits=("Связи внутри набора нельзя складывать: они делят одни и те же деньги.", TIMING), timing=self.timing(I, O), explanations=self.explain([replace(x, rivals=tuple(r for r in x.rivals if r not in inside)) for x in links], O))

    def patterns(self, a: str):
        """Подряд идущие операции: один вход и ближайшие выходы, ближайшие входы и один выход, блок входов и следующий блок выходов."""
        b = self.ledgers[a]
        weak = lambda i, o: self.pair_q(i, o) == 0

        def best(fixed, others, split):
            """Самый совместимый набор подряд идущих операций. Одновременные входят только вместе."""
            chosen, group, k = None, [], 0
            while k < len(others):
                span = self.span[others[k]]
                while k < len(others) and self.span[others[k]] == span: group.append(others[k]); k += 1
                if len(group) > self.c["max_account_ops"]: break
                if not all(weak(*((fixed, x) if split else (x, fixed))) for x in group): break       # отдельная пара уже объяснена транзитом
                q = self.joint([fixed] if split else group, group if split else [fixed])
                if len(group) > 1 and q > 0 and (chosen is None or q > chosen[0]): chosen = (q, list(group))
                total = sum(self.tx[x].amount_minor for x in group); base = self.tx[fixed].amount_minor
                if (total >= 1.10 * base) if split else (base <= .75 * total): break      # дальше набор только растёт
            return chosen
        for i in sorted(b.ins, key=self.key):
            if (r := best(i, sorted(self.outs_after.get(i, ()), key=self.key), True)): self.pattern(a, [i], r[1], r[0])
        for o in sorted(b.outs, key=self.key):
            if (r := best(o, sorted(self.before.get(o, ()), key=self.key, reverse=True), False)): self.pattern(a, r[1], [o], r[0])
        blocks = []                                                      # чередование: блок входов, блок выходов
        for _, kind, e in b.strict:
            if not blocks or blocks[-1][0] != kind: blocks.append((kind, []))
            blocks[-1][1].append(e.id)
        for (k1, I), (_, O) in zip(blocks, blocks[1:]):
            if k1 or len(I) < 2 or len(O) < 2 or len(I) + len(O) > self.c["max_account_ops"]: continue
            first = min(self.span[i][0] for i in I); I, O = sorted(I, key=self.key), sorted(O, key=self.key)
            if max(self.span[o][0] for o in O) - first > self.window or not all(o in self.window_outs[i] for i in I for o in O): continue
            q = self.joint(I, O)
            if q > 0: self.pattern(a, I, O, q)

    # --- маршруты, F-FR-03
    def chains(self):
        order = lambda x: (-x.compatibility, x.delay_s, -x.out_minor, self.tx[x.out_txn].receiver_account_id, x.out_txn)
        for v in self.next.values(): v.sort(key=order)
        shown = set()                                                    # части уже показанных цепочек; объемлющая всегда начинается раньше
        for i in sorted(self.next, key=self.key):
            found, cut = self.search(i, False)
            for ops, links in found:
                if tuple(ops) in shown: continue
                shown |= {tuple(ops[a:z]) for a in range(len(ops)) for z in range(a + 3, len(ops) + 1)}
                self.route("chain", ops, links, cut)
            if self.may_return(i):
                found, cut = self.search(i, True)
                for ops, links in found: self.route("return", ops, links, cut)

    def search(self, start: str, returning: bool):
        """Глубина до 5 операций, счёт не повторяется, весь маршрут в окне. Возвращает маршруты и признак предела."""
        home, found, cut = self.tx[start].sender_account_id, [], False
        stack = [([start], [], frozenset({home, self.tx[start].receiver_account_id}))]
        checked = 0
        while stack:
            ops, links, seen = stack.pop(); checked += 1; more = []
            if len(found) >= self.c["max_routes"] or checked > 40 * self.c["max_routes"]: cut = True; break
            for x in self.next.get(ops[-1], ()):
                to = self.tx[x.out_txn].receiver_account_id
                if self.delay(start, x.out_txn) > self.window: continue
                if to == home:
                    if returning: found.append((ops + [x.out_txn], links + [x]))
                elif to not in seen: more.append((ops + [x.out_txn], links + [x], seen | {to}))
            if len(ops) == self.c["max_steps"] and more: cut, more = True, []
            if not more and not returning and len(ops) > 2: found.append((ops, links))
            stack += reversed(more)
        if cut: self.limited("route", home, start, f"предел маршрута: {self.c['max_steps']} операций или {self.c['max_routes']} маршрутов от одной операции")
        return found[:self.c["max_routes"]], cut

    def route(self, kind: str, ops: list[str], links: list[FlowLink], cut: bool):
        """Маршрут не сильнее худшего звена: наименьшая совместимость, самый слабый уровень."""
        strength = min(x.compatibility for x in links); kept = [_keep(x.in_minor, x.out_minor) for x in links]
        high, low = min(x.flow_upper for x in links), links[0].flow_lower
        s_high, s_low = min(x.scenario["upper"] for x in links), links[0].scenario["lower"]
        for x in links[1:]:                                              # из суммы звена пройти дальше обязано не меньше, чем lower₁ + lower₂ − сумма
            low, s_low = max(0, low + x.flow_lower - x.in_minor), max(0, s_low + x.scenario["lower"] - x.in_minor)
        reasons = [f"{len(ops)} операции подряд, время растёт на каждом шаге", f"самое слабое звено: совместимость {strength:.2f}"]
        if len(kept) > 1 and max(kept) - min(kept) <= .002 and min(kept) > 0: reasons.append(f"удержание на каждом шаге почти одинаково: {min(kept):.1%}–{max(kept):.1%}")
        breaks = {}
        for x in links:
            if x.scenario["opening_to_break"]: breaks[x.account_id] = x.scenario["opening_to_break"]
        returned = (None, None)
        if kind == "return":
            u, p, _, _ = self.back_flow(ops[0]); returned = (u, p)
            reasons += self.return_facts(ops[0], [ops[-1]], u, p)
        self.add(kind, ops, links, [ops[0]], [ops[-1]], [x.account_id for x in links], (low, high, dict(opening={x.account_id: x.scenario["opening"] for x in links}, lower=s_low, upper=s_high, **{"break": breaks})), strength,
                 ("F-FR-01", "F-FR-02", "F-FR-03", "F-FR-04", "F-FR-05"), retained=kept, level="COMPATIBLE_SEQUENCE", trust="low" if cut or any(x.confidence == "low" for x in links) else "medium",
                 reasons=reasons, limits=("Нижняя граница маршрута осторожная: она складывается из границ звеньев.",), explanations=self.explain(links, ops[1:], kind == "return"), truncated=cut, returned=returned)

    # --- возврат, RISK_ENGINE, раздел 5: U и P
    def may_return(self, start: str) -> bool:
        """Дешёвая проверка: мог ли источник вообще получить за окно заметную часть суммы."""
        t = self.tx[start]; times, sums = self.income[t.sender_account_id]
        a, b = bisect_left(times, self.span[start][1]), bisect_right(times, self.span[start][0] + self.window)
        return sums[b] - sums[a] >= self.c["return_report"] * t.amount_minor

    def back_flow(self, start: str):
        """(U, P, операции потока, обрезано). U — наибольший возврат по всем веткам сразу; P — доля при полном смешивании денег."""
        if start in self.cache: return self.cache[start]
        t = self.tx[start]; home, amount, until = t.sender_account_id, t.amount_minor, self.span[start][0] + self.window
        heap, taint, ops, cut, seen = [(self.span[start][1], 0, 0, start)], {}, [], False, set()
        moved = {start: Fraction(amount)}; reached = set(); back = Fraction(0); n = 0

        def open_account(a, since):
            nonlocal n, cut
            starts, outs = self.spent[a]
            for k in range(bisect_left(starts, since), len(starts)):
                if starts[k] > until: break
                if len(seen) >= self.c["max_flow_ops"]: cut = True; break
                if outs[k] not in seen: seen.add(outs[k]); n += 1; heappush(heap, (starts[k], 1, n, outs[k]))
        while heap:                                                      # события по времени: зачисление раньше списания
            time, kind, _, op = heappop(heap); x = self.tx[op]
            if kind == 0:
                to = x.receiver_account_id; part = moved[op]
                if to == home: back += part; continue
                taint[to] = taint.get(to, 0) + part
                if to not in reached: reached.add(to); open_account(to, time)
                continue
            a = x.sender_account_id; pool = self.ledgers[a].pool_before(op)
            if self.last.get((a, "t")) != (start, time): self.last[a, "t"] = (start, time); self.last[a, "v"] = taint.get(a, Fraction(0))
            part = min(taint.get(a, Fraction(0)), self.last[a, "v"] * x.amount_minor / pool) if pool else Fraction(0)
            if part.denominator.bit_length() > 256: part = Fraction(int(part * 10 ** 20), 10 ** 20)      # длинные дроби: вниз до 10^-20 тиына
            taint[a] = taint.get(a, Fraction(0)) - part; moved[op] = part; ops.append(op)
            n += 1; heappush(heap, (self.span[op][1], 0, n, op))
        total, used = self.max_return(start, ops) if any(self.tx[o].receiver_account_id == home for o in ops) else (0, [])
        out = self.cache[start] = (total / amount, float(back / amount), used, cut)
        return out

    def max_return(self, start: str, ops: list[str]):
        """Максимальный поток на графе «счёт в момент времени». Деньги могут ждать на счёте сколько угодно."""
        home = self.tx[start].sender_account_id; g = nx.DiGraph(); marks = defaultdict(set)
        g.add_edge("s", (self.tx[start].receiver_account_id, self.span[start][1]), capacity=self.tx[start].amount_minor); marks[self.tx[start].receiver_account_id].add(self.span[start][1])
        for o in ops:
            x = self.tx[o]; a, z = (x.sender_account_id, self.span[o][0]), (x.receiver_account_id, self.span[o][1])
            marks[a[0]].add(a[1])
            if z[0] != home: marks[z[0]].add(z[1])
            g.add_edge(a, ("op", o), capacity=x.amount_minor); g.add_edge(("op", o), "t" if z[0] == home else z, capacity=x.amount_minor)
        for a, times in marks.items():
            times = sorted(times)
            for p, q in zip(times, times[1:]): g.add_edge((a, p), (a, q))
        if "t" not in g: return 0, []
        value, flow = nx.maximum_flow(g, "s", "t", flow_func=nx.algorithms.flow.dinitz)
        return value, [o for o in ops if sum(flow[("op", o)].values()) > 0]

    def return_facts(self, start, last, u, p) -> list[str]:
        t = self.tx[start]; total = sum(self.tx[o].amount_minor for o in last)
        return [f"деньги пришли обратно на {t.sender_account_id}: {total / t.amount_minor:.1%} исходной суммы", f"по всем веткам вместе могло вернуться до {u:.1%}; при полном смешивании денег — {p:.1%}",
                "прямой возврат тем же счётом: чаще всего это возврат платежа" if len(last) == 1 and self.tx[last[0]].sender_account_id == t.receiver_account_id else "возврат через другие счета"]

    def returns(self):
        """Возвраты, которые не видны как одна цепочка: несколько веток или разные суммы на шагах."""
        known = {frozenset(s["txn_id"] for s in p.steps) for p in self.paths.values() if p.kind == "return"}
        for t in sorted(self.ds.transactions, key=lambda t: self.key(t.transaction_id)):
            i = t.transaction_id
            if t.sender_account_id == t.receiver_account_id or t.amount_minor < self.c["return_min_tenge"] * 100 or not self.may_return(i): continue
            u, p, used, cut = self.back_flow(i)
            if cut: self.limited("return", t.sender_account_id, i, f"при поиске возврата проверены первые {self.c['max_flow_ops']} операций")
            if u < self.c["return_report"] or frozenset([i, *used]) in known: continue
            last = [o for o in used if self.tx[o].receiver_account_id == t.sender_account_id]; ops = [i, *used]; inside = set(ops)
            links = [self.link(self.tx[o].sender_account_id, a, o) for a in ops for o in used if a != o and o in self.window_outs.get(a, ())]
            between = sorted({self.tx[o].sender_account_id for o in used}); value = round(u * t.amount_minor)
            q = self.q(t.amount_minor, sum(self.tx[o].amount_minor for o in last), max(self.span[o][0] for o in last) - self.span[i][0])
            notes = [] if p >= .1 else ["при полном смешивании денег вернулось бы мало: связь держится на том, что счета-посредники получали и чужие деньги"]
            self.add("return", ops, links, [i], last, between, (0, value, dict(opening={a: self.ledgers[a].opening for a in between}, lower=0, upper=value)), min(q, 1.0), ("F-FR-02", "F-FR-03", "F-FR-04"), retained=[_keep(t.amount_minor, value)],
                     reasons=self.return_facts(i, last, u, p) + notes, limits=("Нижняя граница для возврата по веткам не рассчитывается и принята равной 0.", "Общий поток по всем веткам; складывать его с другими путями нельзя."),
                     explanations=self.explain([replace(x, rivals=tuple(r for r in x.rivals if r not in inside)) for x in links], used, True), truncated=cut, returned=(u, p))

    # --- показатели C-02, F-FR-04
    def metrics(self):
        for i in sorted(self.outs_after, key=self.key):
            t = self.tx[i]; outs, total = [], 0
            for o in sorted(self.outs_after[i], key=self.key):            # ближайших выходов, которых хватает на всю сумму, достаточно
                if total >= t.amount_minor and self.span[o] != self.span[outs[-1]]: break
                outs.append(o); total += self.tx[o].amount_minor
            share = min(1.0, total / t.amount_minor)
            self.results.append(check("C-02", AnalyticalResult("res_" + hash_json([self.run_id, "F-FR-04", i])[:16], self.run_id, MODULE, "F-FR-04", "transaction", i, "pass_through_upper", share, "share", "ok", "FLOW", "metric", (i, *outs), (t.receiver_account_id,),
                                                               t.ts_local, max(self.tx[o].ts_local for o in outs), (), (f"верхняя граница за {self.c['window_hours']} ч: сколько этого поступления могло уйти дальше; остаток счёта неизвестен",))))

    def timing_results(self, paths: list[FlowPath]):
        """Каждая характеристика — отдельный C-02 семейства CONTEXT: оно по RISK_ENGINE баллов не даёт."""
        for p in paths:
            for k in ("full", "sync", "weighted") if p.timing else ():
                self.results.append(check("C-02", AnalyticalResult("res_" + hash_json([self.run_id, "FR-2", k, p.path_id])[:16], self.run_id, MODULE, "F-FR-04", "path", p.path_id, f"set_{k}_compatibility", p.timing["compatibility"][k], "share", "ok", "CONTEXT", "metric",
                                                                   tuple(s["txn_id"] for s in p.steps), p.intermediate_account_ids, p.time_from, p.time_to, (), (TIMING,))))

    def run(self) -> Flow:
        for a in self.ds.accounts: self.account(a)
        self.window_outs = {i: set(v) for i, v in self.outs_after.items()}
        self.spent, self.income = {}, {}
        for a in self.ds.accounts:
            outs = sorted((t.transaction_id for t in self.ds.outgoing(a)), key=self.key); self.spent[a] = ([self.span[o][0] for o in outs], outs)
            ins = sorted((t.transaction_id for t in self.ds.incoming(a)), key=self.key); sums = [0]
            for i in ins: sums.append(sums[-1] + self.tx[i].amount_minor)
            self.income[a] = ([self.span[i][0] for i in ins], sums)
        self.transit()
        for a in self.ds.accounts:
            if self.ledgers[a].ins and self.ledgers[a].outs: self.patterns(a)
        self.chains(); self.returns(); self.metrics()
        users = defaultdict(list)
        for p in self.paths.values():
            for s in p.steps: users[s["txn_id"]].append(p.path_id)
        done = []
        for p in self.paths.values():
            near = Counter(x for s in p.steps for x in users[s["txn_id"]] if x != p.path_id)
            done.append(check("C-04", replace(p, alternatives=tuple(x for x, _ in sorted(near.items(), key=lambda r: (-r[1], r[0]))[:20]))))
        order = {k: n for n, k in enumerate(TITLES)}
        done.sort(key=lambda p: (order[p.kind], [self.key(s["txn_id"]) for s in p.steps]))
        self.timing_results(done)
        links = sorted(self.links.values(), key=lambda x: (self.key(x.out_txn), self.key(x.in_txn)))
        return Flow(tuple(links), tuple(done), tuple(self.results), tuple(sorted(self.undetermined, key=lambda u: (self.key(u.out_txn), self.key(u.in_txn)))), tuple(self.limits.values()))


def _keep(inside: int, outside: int) -> float:
    return round(max(0.0, 1 - outside / inside), 6)


def _hours(seconds: float) -> str:
    h, m = divmod(int(seconds) // 60, 60)
    return f"{h} ч {m} мин" if h or m else f"{seconds:g} с"


def reconstruct(ds: CanonicalDataset, run_id: str, params: dict | None = None, quality: Quality | None = None, openings: dict[str, int] | None = None) -> Flow:
    """openings — известные начальные остатки счетов в тиынах. Без них обязательный объём любой связи равен 0."""
    if bad := set(openings or {}) - set(ds.accounts): raise ValueError(f"Остаток указан для счёта, которого нет в файле: {', '.join(sorted(bad)[:3])}")
    return _Flow(ds, run_id, {**PARAMS, **(params or {})}, quality, openings or {}).run()


def version(run_id: str, x: FlowLink | FlowPath, cut_ts: str | None, basis: dict, links: dict[str, str] | None = None) -> FlowLink | FlowPath:
    """Тот же расчёт под собственным ID: версия собрана не по всему файлу, а по операциям basis. Числа не меняются.

    links — новые ID связей пути. Пересекающиеся пути такой версии не сохраняются, поэтому остаётся только их число."""
    where = ["retro" if cut_ts is None else "as_of", cut_ts, basis]; own = dict(time_slice=where[0], cut_ts=cut_ts, basis=basis)
    if isinstance(x, FlowLink): return check("C-04.link", replace(x, link_id="lnk_" + hash_json([run_id, x.in_txn, x.out_txn, *where])[:16], **own))
    lost = (f"В этой версии расчёта есть ещё пути с теми же операциями: {len(x.alternatives)}. Отдельно они не сохранены.",) if x.alternatives else ()
    return check("C-04", replace(x, path_id="flw_" + hash_json([run_id, x.kind, [s["txn_id"] for s in x.steps], *where])[:16], link_ids=tuple(links[i] for i in x.link_ids), alternatives=(), limitations=x.limitations + lost, **own))


def links_of(ds: CanonicalDataset, run_id: str, account: str, outs: set[str], params: dict | None = None) -> tuple[dict[tuple[str, str], FlowLink], bool]:
    """Связи только указанных выходов счёта, те же, что дал бы полный расчёт по этим операциям, и признак достигнутого предела."""
    f = _Flow(ds, run_id, {**PARAMS, **(params or {})}, None, {}); f.account(account, outs)
    return f.links, bool(f.limits)
