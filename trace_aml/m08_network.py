"""M08. Сеть: связи, роли, круги, группы схем. ANALYTICAL_MODULE_SPEC, раздел 7.

Четыре слоя не смешиваются: наблюдаемая связь (операция из файла), роль (правило над операциями), предположение о схеме
(гипотеза M10) и доказанное обстоятельство — из одного CSV его не бывает. Всё здесь — контекст: баллов нет, в M10 и M12 ничего не передаётся.
Роль описывает поведение счёта в названных операциях, а не человека.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from functools import cached_property
from itertools import accumulate
from typing import NamedTuple

from . import m09_flow as m09, stories
from .contracts import AnalyticalResult, Transaction, check
from .identity import hash_json
from .m02_normalization import CanonicalDataset, span
from .m06_account import concentration

MODULE, VERSION = "M08", "1.0.0"
# числа экспертные (К в спецификации); сбор совпадает с СЦ-3, чтобы у одного слова не было двух определений
PARAMS = dict(step_hours=72, max_steps=50, pass_low=.90, pass_high=1.02, pass_hours=6, pass_min_tenge=50_000, payers=3, gather_hours=48, payout_hours=24, share=.80, payees=3, group_min_tenge=100_000, passages=2, hub_degree=20, max_window_ops=400)
HOUR = 3_600_000_000                                  # микросекунды
NOT_PERSON = "Роль относится к счёту в названных операциях. Кто им пользуется, файл не сообщает."
ONE_FILE = "Виден один файл: операции до его начала, после его конца и в других банках неизвестны."
NOT_SAME = "Порядок и суммы только совместимы с передачей; те ли это деньги, по файлу установить нельзя."
RULES = {
    "transit": ("транзит", "одно поступление и следующий за ним расход другому счёту: {pass_low:.0%}–{pass_high:.0%} суммы не позже чем через {pass_hours} ч, от {pass_min_tenge} ₸", "через счёт могли передать деньги", ("пересылка семье", "оплата за друга", "перевод между своими счетами")),
    "collector": ("сборщик", "не меньше {payers} разных плательщиков за {gather_hours} ч, затем за {payout_hours} ч ушло от {share:.0%} собранного, всего от {group_min_tenge} ₸", "счёт мог собирать деньги для дальнейшей передачи", ("магазин", "складчина", "аренда или общая покупка")),
    "distributor": ("распределитель", "одно поступление от {group_min_tenge} ₸, затем за {payout_hours} ч от {share:.0%} ушло не меньше чем {payees} получателям", "счёт мог разводить деньги по другим счетам", ("зарплата", "возврат залогов", "расчёт с исполнителями")),
    "intermediary": ("посредник разных клиентов", "не меньше {passages} отдельных транзитов, где различаются и плательщик, и получатель", "счёт мог обслуживать чужие переводы", ("бухгалтер или помощник", "передача денег родным")),
    "hub": ("крупный узел", "не меньше {hub_degree} разных контрагентов", "счёт связывает многих", ("магазин или услуги", "работодатель", "коммунальные платежи")),
}


@dataclass(frozen=True)
class Role:
    role: str
    account_id: str
    status: str                                       # observed — условие правила выполнено; refused — проверить нечем
    in_ids: tuple[str, ...]
    out_ids: tuple[str, ...]
    payers: tuple[str, ...]
    payees: tuple[str, ...]
    time_from: str
    time_to: str
    numbers: dict
    rule: str
    possible: str                                     # предположение, а не вывод
    alternatives: tuple[str, ...]
    limitations: tuple[str, ...]
    reason: str = ""
    rivals: tuple[str, ...] = ()                      # другие поступления, которые подошли бы так же
    derived_from: tuple[tuple[str, ...], ...] = ()    # роль сложена из этих эпизодов
    same_as: tuple[str, ...] = ()                     # находки M10 о тех же операциях
    basis_note: str = ""


class Step(NamedTuple):
    account_id: str
    depth: int
    via: str
    operations: tuple[tuple[str, ...], ...]
    level: str                                        # чем подтверждена связь


@dataclass(frozen=True)
class Reach:
    account_id: str
    direction: str
    steps: tuple[Step, ...]
    found: int                                        # сколько связей второго шага есть всего
    truncated: bool


@dataclass(frozen=True)
class Mutual:
    accounts: tuple[str, str]
    there: tuple[str, ...]
    back: tuple[str, ...]


@dataclass(frozen=True)
class Cycle:
    """Круг из трёх и более счетов. Каждый эпизод стоит на своих операциях; варианты на тех же операциях отдельным кругом не считаются."""
    accounts: tuple[str, ...]
    episodes: tuple[tuple[str, ...], ...]
    path_ids: tuple[str, ...]
    variants: int
    note: str = ""


class Scheme(NamedTuple):
    id: str
    accounts: frozenset
    keys: frozenset
    transaction_ids: tuple[str, ...]


@dataclass(frozen=True)
class Group:
    schemes: tuple[str, ...]
    accounts: tuple[str, ...]
    shared: tuple[str, ...]                           # ключевые счета, общие хотя бы двум схемам
    maybe: tuple[tuple[str, tuple[str, ...]], ...]    # (первая схема другой группы, общие второстепенные счета)


def key_accounts(pairs) -> frozenset:
    """Ключевые — те, кто в этих операциях и получал, и отправлял. Нет таких — единственный отправитель или единственный получатель."""
    pairs = list(pairs); out, inn = {a for a, _ in pairs}, {b for _, b in pairs}
    return frozenset(out & inn or (out if len(out) == 1 else inn if len(inn) == 1 else ()))


def group(schemes: list[Scheme]) -> tuple[Group, ...]:
    """F-NI-02. В группу объединяет только общий ключевой счёт. Общий второстепенный (например, магазин) — это «возможно связано»."""
    s = sorted(schemes, key=lambda x: x.id); parent = {x.id: x.id for x in s}; holders, near = defaultdict(list), defaultdict(list)

    def root(i):
        while parent[i] != i: parent[i] = i = parent[parent[i]]
        return i
    for x in s:
        for a in x.keys: holders[a].append(x.id)
        for a in x.accounts: near[a].append(x.id)
    for v in holders.values():
        for i in v[1:]: a, b = sorted((root(v[0]), root(i))); parent[b] = a
    rows, out = defaultdict(list), []
    for x in s: rows[root(x.id)].append(x)
    for head, xs in rows.items():
        every = set().union(*(x.accounts for x in xs)); other = defaultdict(set)
        for a in every:
            for i in near[a]:
                if root(i) != head: other[root(i)].add(a)
        out.append(Group(tuple(x.id for x in xs), tuple(sorted(every)), tuple(sorted(a for a, v in holders.items() if len(v) > 1 and root(v[0]) == head)), tuple((i, tuple(sorted(v))) for i, v in sorted(other.items()))))
    return tuple(out)


class _Episodes:
    """Роли одного счёта. Операция служит основанием не больше чем одному эпизоду: сбор, затем раздача, затем транзит."""
    def __init__(self, a: str, ins, outs, at, c: dict):
        order = lambda t, other: (at[t.transaction_id], t.amount_minor, other(t), t.transaction_id)
        self.a, self.at, self.c = a, at, c; self.ins = sorted(ins, key=lambda t: order(t, lambda t: t.sender_account_id)); self.outs = sorted(outs, key=lambda t: order(t, lambda t: t.receiver_account_id))
        self.used, self.rows, self.cut = set(), [], False; self.out_starts = [at[t.transaction_id][0] for t in self.outs]; self.in_starts = [at[t.transaction_id][0] for t in self.ins]

    def free(self, ops): return [t for t in ops if t.transaction_id not in self.used]

    def before(self, o: Transaction, hours: float):
        """Свободные поступления, законченные до начала расхода и начатые не раньше чем за hours."""
        s = self.at[o.transaction_id][0]; v = [t for t in self.free(self.ins[bisect_left(self.in_starts, s - hours * HOUR):bisect_right(self.in_starts, s)]) if self.at[t.transaction_id][1] <= s]
        self.cut |= len(v) > self.c["max_window_ops"]; return v[-self.c["max_window_ops"]:]

    def after(self, moment: int, hours: float):
        v = self.free(self.outs[bisect_left(self.out_starts, moment):bisect_right(self.out_starts, moment + int(hours * HOUR))]); self.cut |= len(v) > self.c["max_window_ops"]; return v[:self.c["max_window_ops"]]

    def add(self, role, ins, outs, **more):
        self.used.update(t.transaction_id for t in (*ins, *outs)); self.rows.append((role, ins, outs, more))

    def run(self):
        c = self.c; low = c["group_min_tenge"] * 100
        if len({t.sender_account_id for t in self.ins}) >= c["payers"]:
            for o in self.outs:
                if o.transaction_id in self.used: continue
                came = self.before(o, c["gather_hours"])
                if len({t.sender_account_id for t in came}) < c["payers"]: continue
                outs = self.after(max(self.at[t.transaction_id][1] for t in came), c["payout_hours"])
                if not outs or outs[0] is not o: continue
                sums = list(accumulate(t.amount_minor for t in outs)); total = sum(t.amount_minor for t in came)
                for k in range(len(came)):               # сначала всё окно, затем без самых старых поступлений
                    if total < low or len({t.sender_account_id for t in came[k:]}) < c["payers"]: break
                    n = bisect_right(sums, c["pass_high"] * total)
                    if n and sums[n - 1] >= c["share"] * total: self.add("collector", came[k:], outs[:n]); break
                    total -= came[k].amount_minor
        for i in self.ins:
            if i.transaction_id in self.used or i.amount_minor < low: continue
            outs = self.after(self.at[i.transaction_id][1], c["payout_hours"]); sums = list(accumulate(t.amount_minor for t in outs)); n = bisect_right(sums, c["pass_high"] * i.amount_minor)
            if n and sums[n - 1] >= c["share"] * i.amount_minor and len({t.receiver_account_id for t in outs[:n]}) >= c["payees"]: self.add("distributor", [i], outs[:n])
        fits = lambda i, o: i.amount_minor >= c["pass_min_tenge"] * 100 and i.sender_account_id != o.receiver_account_id and c["pass_low"] * i.amount_minor <= o.amount_minor <= c["pass_high"] * i.amount_minor
        for o in self.outs:
            if o.transaction_id in self.used: continue
            if near := [i for i in self.before(o, c["pass_hours"]) if fits(i, o)]: self.add("transit", near[-1:], [o], rivals=tuple(t.transaction_id for t in near[:-1]))
        for o in self.free(self.outs):                   # порядок не установить: роль не присваивается
            a, b = self.at[o.transaction_id]; near = self.ins[bisect_left(self.in_starts, a - HOUR * 24):bisect_left(self.in_starts, b)] + [t for t in self.ins[bisect_left(self.in_starts, a):bisect_right(self.in_starts, a)] if a == b]
            if same := [i for i in self.free(near) if (self.at[i.transaction_id][1] > a or self.at[i.transaction_id][0] == a) and fits(i, o)]: self.add("transit", same[:1], [o], reason="поступление и расход прошли в одно время, порядок неизвестен")
        return self.rows


@dataclass(frozen=True)
class Network:
    dataset: CanonicalDataset
    run_id: str
    flow: m09.Flow
    findings: tuple                                   # находки M10 того же среза
    stories: object
    conf: dict
    flow_conf: dict
    time_slice: str = "retro"
    cut_ts: str | None = None
    past: tuple = field(default=(), repr=False)       # находки as_of: из них собирается прошлое

    @cached_property
    def _at(self) -> dict: return {t.transaction_id: span(t) for t in self.dataset.transactions}

    @cached_property
    def _same(self) -> dict:
        d = defaultdict(set)
        for f in self.findings:
            for s in f.steps: d[s["txn_id"]].add(f.finding_id)
        return d

    @cached_property
    def _found(self) -> tuple[tuple[Role, ...], tuple[str, ...]]:
        out, cut, c = [], [], self.conf
        for a in self.dataset.accounts:
            e = _Episodes(a, self.dataset.incoming(a), self.dataset.outgoing(a), self._at, c); rows = [self.role(a, r, i, o, **more) for r, i, o, more in e.run()]
            if e.cut: cut.append(a)
            seen, chosen = (set(), set()), []            # разные и плательщик, и получатель
            for x in rows:
                if x.role == "transit" and x.status == "observed" and not (x.payers[0] in seen[0] or x.payees[0] in seen[1]): seen[0].add(x.payers[0]); seen[1].add(x.payees[0]); chosen.append(x)
            if len(chosen) >= c["passages"]:
                t = self.dataset.by_id; rows.append(self.role(a, "intermediary", [t[x.in_ids[0]] for x in chosen], [t[x.out_ids[0]] for x in chosen], derived=tuple(x.in_ids + x.out_ids for x in chosen)))
            ins, outs = self.dataset.incoming(a), self.dataset.outgoing(a)
            if len({t.sender_account_id for t in ins} | {t.receiver_account_id for t in outs}) >= c["hub_degree"]: rows.append(self.role(a, "hub", ins, outs))
            out += rows
        return tuple(out), tuple(cut)

    @property
    def roles(self) -> tuple[Role, ...]: return self._found[0]

    def role(self, a, name, ins, outs, reason="", rivals=(), derived=()) -> Role:
        title, rule, possible, usual = RULES[name]; at = self._at; ops = sorted((*ins, *outs), key=lambda t: (at[t.transaction_id], t.transaction_id)); came, went = sum(t.amount_minor for t in ins), sum(t.amount_minor for t in outs); ids = lambda v: tuple(t.transaction_id for t in v)
        numbers = dict(received_minor=came, sent_minor=went)
        if name == "hub":
            paid, got = defaultdict(int), defaultdict(int)
            for t in outs: paid[t.receiver_account_id] += t.amount_minor
            for t in ins: got[t.sender_account_id] += t.amount_minor
            numbers.update(counterparties=len({*paid, *got}), payers=len(got), payees=len(paid), hhi_in=concentration(got), hhi_out=concentration(paid))
        elif name == "intermediary": numbers.update(passages=len(derived), days=len({t.ts_local[:10] for t in outs}))
        else: numbers.update(share=round(went / came, 4), hours=round(max(0, at[ops[-1].transaction_id][0] - at[ops[0].transaction_id][0]) / HOUR, 2), other_receipts=sum(at[ops[0].transaction_id][0] <= at[t.transaction_id][0] <= at[ops[-1].transaction_id][0] for t in self.dataset.incoming(a)) - len(ins))
        votes = defaultdict(int)
        for t in ops:
            for f in self._same.get(t.transaction_id, ()): votes[f] += 1
        same = () if name == "hub" else tuple(sorted(f for f, n in votes.items() if 2 * n > len(ops))); notes = []
        if derived: notes.append("Роль сложена из уже показанных транзитов: это не новое основание.")
        if same: notes.append("Эти же операции описаны находкой M10: роль называет место счёта в ней, это не новое основание.")
        if rivals: notes.append(f"Вместо выбранного поступления может подойти и другое: {', '.join(rivals)}.")
        limits = [NOT_PERSON, ONE_FILE] + ([NOT_SAME] if name != "hub" else [])
        return Role(name, a, "refused" if reason else "observed", ids(ins), ids(outs), tuple(dict.fromkeys(t.sender_account_id for t in ins)), tuple(dict.fromkeys(t.receiver_account_id for t in outs)), ops[0].ts_local, ops[-1].ts_local, numbers, rule.format(**{k: f"{v:,}".replace(",", " ") if isinstance(v, int) else v for k, v in self.conf.items()}), possible, usual, tuple(limits), reason, rivals, derived, same, " ".join(notes))

    def of(self, account: str) -> tuple[Role, ...]: return tuple(x for x in self.roles if x.account_id == account)

    # --- связи
    def reach(self, account: str, direction: str = "out") -> Reach:
        """F-NI-01. Один-два шага с учётом времени: второй перевод начался не раньше конца первого и не позже step_hours."""
        if direction not in ("out", "in"): raise ValueError("направление: out или in")
        if account not in self.dataset.accounts: raise KeyError(account)
        ds, at = self.dataset, self._at; go = direction == "out"; side = lambda a: ds.outgoing(a) if go else ds.incoming(a); far = (lambda t: t.receiver_account_id) if go else (lambda t: t.sender_account_id); first, second = defaultdict(list), defaultdict(list); width = self.conf["step_hours"] * HOUR
        for t in side(account): first[far(t)].append(t)
        for b, ops in first.items():
            for u in side(b):
                if far(u) in (account, b): continue
                for t in ops:
                    x, y = (t, u) if go else (u, t); gap = at[y.transaction_id][0] - at[x.transaction_id][1]
                    if 0 <= gap <= width: second[far(u), b].append((x.transaction_id, y.transaction_id))
        key = lambda i: (at[i], ds.by_id[i].amount_minor, i); rows = [Step(b, 1, "", tuple((i,) for i in sorted((t.transaction_id for t in ops), key=key)), "операция из файла") for b, ops in sorted(first.items())]
        linked = {(x.in_txn, x.out_txn) for x in self.flow.links if x.link_level == "PROBABLE_LINK"} if second else set()
        more = [Step(c, 2, b, tuple(sorted(v, key=lambda p: tuple(map(key, p)))), "суммы и время совместимы с передачей" if linked & set(v) else "допустимо только по времени") for (c, b), v in second.items()]
        more.sort(key=lambda s: (s.level != "суммы и время совместимы с передачей", s.account_id, s.via)); cap = self.conf["max_steps"]
        return Reach(account, direction, tuple(rows + more[:cap]), len(more), len(more) > cap)

    @cached_property
    def mutual(self) -> tuple[Mutual, ...]:
        """Переводы в обе стороны между двумя счетами. Это не круг: третьего счёта нет."""
        d = defaultdict(list)
        for t in sorted(self.dataset.transactions, key=lambda t: (self._at[t.transaction_id], t.amount_minor, t.transaction_id)):
            if t.sender_account_id != t.receiver_account_id: d[t.sender_account_id, t.receiver_account_id].append(t.transaction_id)
        return tuple(Mutual((a, b), tuple(v), tuple(d[b, a])) for (a, b), v in sorted(d.items()) if a < b and (b, a) in d)

    @cached_property
    def cycles(self) -> tuple[Cycle, ...]:
        """Круги строит M09. Здесь варианты на общих операциях сводятся в один эпизод, а повтор круга виден как второй эпизод."""
        rows, taken = {}, {}
        t = self.dataset.by_id; start = lambda p: self._at[p.steps[0]["txn_id"]]
        for p in sorted((p for p in self.flow.paths if p.kind == "return"), key=lambda p: (start(p), -(p.return_upper or 0), len(p.steps), tuple((s["ts"], s["from"], s["to"], s["amount_minor"]) for s in p.steps))):
            ops = tuple(s["txn_id"] for s in p.steps); names = tuple(dict.fromkeys(x for s in p.steps for x in (s["from"], s["to"])))
            if len(names) < 3: continue
            if hit := next((taken[i] for i in ops if i in taken), None): rows[hit][2] += 1; continue
            k = frozenset(names); r = rows.setdefault(k, [[], [], 0, names]); r[0].append(ops); r[1].append(p.path_id); taken.update(dict.fromkeys(ops, k))
        return tuple(Cycle(r[3], tuple(r[0]), tuple(r[1]), r[2], f"тот же круг повторён: эпизодов {len(r[0])}. Повтор бывает и у обычных взаиморасчётов" if len(r[0]) > 1 else "") for r in rows.values())

    @cached_property
    def groups(self) -> tuple[Group, ...]:
        """F-NI-02 по историям M10 с отметкой. Обычные и отказанные истории схемами не считаются."""
        t = self.dataset.by_id
        return group([Scheme(s.story_id, frozenset(s.account_ids), key_accounts((t[i].sender_account_id, t[i].receiver_account_id) for i in s.transaction_ids), s.transaction_ids) for s in self.stories.items if s.strongest in ("strong", "flag")])

    def before(self, transaction_id: str) -> Network:
        """Сеть перед операцией: только операции, законченные к её началу. M09 пересчитан по ним, находки M10 взяты из среза as_of."""
        x = self.dataset.by_id[transaction_id]; moment = span(x)[0]; ops = tuple(t for t in self.dataset.transactions if span(t)[1] <= moment); ds = CanonicalDataset(self.dataset.dataset_id, self.dataset.sha256, ops, self.dataset.normalization_version); known = {t.transaction_id for t in ops}
        seen = tuple(f for f in self.past if all(s["txn_id"] in known for s in f.steps))
        return Network(ds, self.run_id, m09.reconstruct(ds, self.run_id, self.flow_conf), seen, stories.build(ds, seen), self.conf, self.flow_conf, "as_of", x.ts_local, self.past)

    # --- данные
    def records(self, account: str) -> tuple[AnalyticalResult, ...]:
        """C-02 счёта. Семейство CONTEXT: сеть сама балла не добавляет."""
        out = []
        for x in self.of(account):
            value = {"hub": x.numbers.get("counterparties"), "intermediary": x.numbers.get("passages")}.get(x.role, x.numbers.get("share")); ok = x.status == "observed"
            out.append(check("C-02", AnalyticalResult("res_" + hash_json([self.run_id, self.cut_ts, x.role, account, x.in_ids, x.out_ids])[:16], self.run_id, MODULE, "F-NI-ROLE", "account", account, f"role_{x.role}", value if ok else None, "count" if x.role in ("hub", "intermediary") else "share", "ok" if ok else "insufficient_data", "CONTEXT", "interpretation",
                                                      x.in_ids + x.out_ids, tuple(dict.fromkeys((account, *x.payers, *x.payees))), x.time_from, x.time_to, (x.reason,) if x.reason else (), (x.rule, *x.limitations, *([x.basis_note] if x.basis_note else [])), self.time_slice, self.cut_ts)))
        return tuple(out)

    def summary(self) -> dict:
        n = defaultdict(int)
        for x in self.roles: n[x.role if x.status == "observed" else "refused"] += 1
        return dict(roles={k: n[k] for k in (*RULES, "refused")}, mutual=len(self.mutual), cycles=len(self.cycles), groups=len(self.groups), joined_groups=sum(len(g.schemes) > 1 for g in self.groups), truncated=len(self._found[1]))

    def data(self) -> dict:
        return dict(summary=self.summary(), roles=[asdict(x) for x in self.roles], mutual=[asdict(x) for x in self.mutual], cycles=[asdict(x) for x in self.cycles], groups=[asdict(x) for x in self.groups], truncated=[dict(account_id=a, reason=f"операций в окне больше {self.conf['max_window_ops']}: роли найдены не все") for a in self._found[1]])


def assess(ds, run_id, flow, scenarios, conf=None, flow_conf=None) -> Network:
    return Network(ds, run_id, flow, scenarios.findings, scenarios.stories, {**PARAMS, **(conf or {})}, {**m09.PARAMS, **(flow_conf or {})}, past=scenarios.moment)
