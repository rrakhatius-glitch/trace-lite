"""M03. Насколько верить принятым данным и какие расчёты по ним возможны.

Результат — показатели C-02 семейства QUALITY, замечания, шесть сторон качества и список пригодности.
Это не признаки риска: модуль не создаёт баллов, а плохие данные не делают счёт подозрительным.
Формулы F-DQ-01…04 — ANALYTICAL_MODULE_SPEC, 3.2. F-DQ-05…08 добавлены здесь и описаны в README.
Пороги в PARAMS — экспертные, на размеченных данных не проверялись.
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import parsing as p
from .contracts import INFO, WARNING, AnalyticalResult, Issue, Transaction, check
from .flow_ledger import Entry, Ledger
from .identity import hash_json
from .m02_normalization import CanonicalDataset, clusters, span

MODULE, VERSION = "M03", "1.0.1"
PARAMS = dict(duplicate_seconds=60, min_compared=3, min_history_days=3, min_behavior_ops=10, midnight_count=10, midnight_share=.2,
              isolated_days=365, amount_ratio=1000, amount_min_ops=10, age_tolerance_days=1.5)

CATALOG = {
    "IN-D01": (WARNING, "одинаковые операции с разными ID", "проверьте, не загружена ли строка дважды; настоящие одинаковые платежи тоже бывают"),
    "IN-D02": (WARNING, "одинаковые операции, записанные по-разному", "проверьте, не склеены ли два источника"),
    "IN-D03": (WARNING, "похожие операции с разницей до минуты", "проверьте, не дубль ли это"),
    "IN-T02": (WARNING, "время записано то через пробел, то через T", "возможно, склеены два источника; порядок определён по самому времени"),
    "IN-T06": (WARNING, "много операций ровно в полночь", "возможно, время не записано: ночной признак ненадёжен"),
    "IN-T12": (WARNING, "операция отстоит от остальных больше чем на год", "проверьте год"),
    "IN-T14": (INFO, "связанные операции в одно и то же время", "их порядок неизвестен, система его не выдумывает"),
    "IN-A15": (WARNING, "сумма в 1000 раз больше обычной для файла", "проверьте, нет ли лишних цифр"),
    "IN-Y05": (WARNING, "возраст счёта не согласуется с датами операций", "проверьте возраст: признак нового счёта для этого счёта ненадёжен"),
}
# открытые вопросы METHODOLOGY_DEFECTS.md, которые затрагивают будущие правила
OPEN = {"К1": ("MQ-04", "MQ-06", "MQ-07"), "К2": (), "К3": ("MD-02", "MQ-03"), "К4": ("MQ-02",), "К5": ("MD-01",), "К6": ("MQ-02",), "контекст": ("MQ-04", "MQ-05", "MQ-07")}


@dataclass(frozen=True, slots=True)
class Dimension:
    """Одна сторона качества. result_ids ведут к показателям, из которых сделан вывод."""
    name: str
    title: str
    status: str                     # ok, attention, problem
    explanation: str
    result_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Fitness:
    """Пригодность данных для одного вида расчёта."""
    analysis: str
    title: str
    used_by: str
    status: str                     # allowed, limited, impossible
    reasons: tuple[str, ...]
    covered: int | None             # для скольких объектов данных хватает
    total: int | None
    result_ids: tuple[str, ...]
    open_questions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Quality:
    results: tuple[AnalyticalResult, ...]
    issues: tuple[Issue, ...]
    dimensions: tuple[Dimension, ...]
    fitness: tuple[Fitness, ...]

    def metric(self, name: str, subject: str | None = None) -> AnalyticalResult:
        return next(r for r in self.results if r.metric == name and (subject is None or r.subject_id == subject))

    def can(self, analysis: str) -> str:
        return next(f.status for f in self.fitness if f.analysis == analysis)


def ledger(ds: CanonicalDataset, account: str, opening: int | None = None) -> Ledger:
    """Операции одного счёта для расчёта остатков и границ."""
    entry = lambda t: Entry(t.transaction_id, *span(t), t.amount_minor)
    return Ledger(map(entry, ds.incoming(account)), map(entry, ds.outgoing(account)), opening)


def opening_need(ds: CanonicalDataset, account: str, strict: bool) -> int:
    """F-DQ-01. Наименьшие деньги, которые должны были быть на счёте до начала файла, тиыны.

    Если порядок операций счёта неизвестен: strict=False — сначала поступления (осторожно), True — сначала расходы."""
    b = ledger(ds, account)
    return b.need_strict if strict else b.need_min


class _Assessor:
    def __init__(self, ds: CanonicalDataset, run_id: str, conf: dict):
        self.ds, self.run_id, self.c = ds, run_id, conf
        self.tx, self.n = ds.transactions, len(ds.transactions)
        self.start, self.end = ds.period
        self.time = {t.transaction_id: datetime.fromisoformat(t.ts_local) for t in self.tx}
        self.results: list[AnalyticalResult] = []
        self.issues: list[Issue] = []

    # --- записи
    def add(self, formula, metric, value, unit, tx=(), accounts=(), subject=None, claim="metric", missing=(), limits=()) -> str:
        kind, name = ("account", subject) if subject is not None else ("dataset", self.ds.dataset_id)
        ids = tuple(t.transaction_id for t in tx); times = sorted(t.ts_local for t in tx)
        r = AnalyticalResult("res_" + hash_json([self.run_id, formula, metric, name])[:16], self.run_id, MODULE, formula, kind, name, metric, value, unit, "insufficient_data" if value is None else "ok",
                             "QUALITY", claim, ids, tuple(accounts), times[0] if times else self.start, times[-1] if times else self.end, tuple(missing), tuple(limits))
        self.results.append(check("C-02", r))
        return r.result_id

    def flag(self, code, ops, column=None, detail="", value=None):
        severity, title, advice = CATALOG[code]
        for t in ops:
            self.issues.append(Issue(code, severity, title[0].upper() + title[1:] + (f": {detail}" if detail else ""), advice, t.source_line, column, p.show(value(t)) if value else None))

    # --- показатели набора
    def completeness(self):
        """F-DQ-02: доля заполненных значений. В списке операций — те, где значения нет."""
        self.full = {}
        for field, column in (("sender_age_days", "sender_account_age_days"), ("channel", "channel"), ("city", "city")):
            gaps = [t for t in self.tx if getattr(t, field) is None]
            self.full[column] = (1 - len(gaps) / self.n, self.add("F-DQ-02", f"completeness.{column}", 1 - len(gaps) / self.n, "share", gaps))

    def duplicates(self):
        """F-DQ-03: одинаковые стороны и сумма, разница времени не больше порога."""
        groups = defaultdict(list)
        for t in self.tx: groups[t.sender_account_id, t.receiver_account_id, t.amount_minor].append(t)
        found: dict[str, dict[str, Transaction]] = {"IN-D01": {}, "IN-D02": {}, "IN-D03": {}}
        limit = timedelta(seconds=self.c["duplicate_seconds"])
        raw = lambda t: [t.raw[c] for c in p.COLUMNS[1:]]
        for g in groups.values():
            if len(g) < 2: continue
            g.sort(key=lambda t: self.time[t.transaction_id])
            alike = defaultdict(list)
            for t in g: alike[t.ts_local, t.channel, t.city, t.sender_age_days].append(t)
            exact = {}
            for same in alike.values():
                if len(same) > 1:
                    literal = Counter(map(tuple, map(raw, same)))
                    for t in same: exact[t.transaction_id] = "IN-D01" if literal[tuple(raw(t))] > 1 else "IN-D02"; found[exact[t.transaction_id]][t.transaction_id] = t
            for a, b in zip(g, g[1:]):
                if self.time[b.transaction_id] - self.time[a.transaction_id] <= limit:
                    for t in (a, b):
                        if t.transaction_id not in exact: found["IN-D03"][t.transaction_id] = t
        for code, ops in found.items(): self.flag(code, ops.values(), detail="", value=lambda t: t.transaction_id)
        every = {i: t for ops in found.values() for i, t in ops.items()}
        self.dup = (len(every), self.add("F-DQ-03", "possible_duplicates", len(every), "count", every.values(), limits=("два честных одинаковых платежа тоже попадают сюда",)))

    def calendar(self):
        """F-DQ-04: дни без операций, доля полуночных отметок, оторванные операции."""
        days = {x.date() for x in self.time.values()}
        self.span = (max(days) - min(days)).days + 1
        empty = self.span - len(days)
        self.gap = self.add("F-DQ-04", "days_without_operations", empty, "days")
        self.days = self.add("F-DQ-04", "period_days", self.span, "days")
        midnight = [t for t in self.tx if t.ts_local.endswith(" 00:00:00")]
        share = len(midnight) / self.n
        self.no_clock = len(midnight) >= self.c["midnight_count"] and share >= self.c["midnight_share"]
        self.midnight = self.add("F-DQ-04", "midnight_share", share, "share", midnight)
        if self.no_clock: self.flag("IN-T06", midnight, "timestamp")
        seq = sorted(self.tx, key=lambda t: self.time[t.transaction_id]); far = timedelta(days=self.c["isolated_days"]); alone = []
        for k, t in enumerate(seq):
            near = [abs(self.time[t.transaction_id] - self.time[o.transaction_id]) for o in seq[max(0, k - 1):k] + seq[k + 1:k + 2]]
            if near and min(near) > far: alone.append(t)
        self.flag("IN-T12", alone, "timestamp", value=lambda t: t.ts_raw)
        self.alone = (len(alone), self.add("F-DQ-04", "isolated_operations", len(alone), "count", alone))
        forms = {"T" in t.ts_raw for t in self.tx}
        if len(forms) > 1: self.flag("IN-T02", [t for t in self.tx if "T" in t.ts_raw], "timestamp", value=lambda t: t.ts_raw)
        self.mixed = len(forms) > 1

    def simultaneity(self):
        """F-DQ-05: операции одного счёта, порядок которых установить нельзя."""
        both, incoming, linked = set(), set(), {}
        for a in self.ds.accounts:
            for part in clusters(self.ds.incoming(a) + self.ds.outgoing(a)):
                if len(part) < 2: continue
                linked.update({t.transaction_id: t for t in part})
                came = sum(t.receiver_account_id == a for t in part)
                if 0 < came < len(part): both.add(a)
                if came > 1: incoming.add(a)
        self.flag("IN-T14", linked.values(), "timestamp", value=lambda t: t.ts_raw)
        minute = [t for t in self.tx if t.ts_precision == "minute"]
        self.unordered = (len(linked), self.add("F-DQ-05", "unordered_linked_operations", len(linked), "count", linked.values(), sorted(both | incoming)))
        self.in_out, self.in_in = both, incoming
        self.minute = (len(minute), self.add("F-DQ-05", "operations_without_seconds", len(minute), "count", minute))

    def values(self):
        """F-DQ-06: операции без предупреждений о значениях и суммы, похожие на опечатку."""
        amounts = [t.amount_minor for t in self.tx]
        self.outliers = 0
        if self.n < self.c["amount_min_ops"]:
            self.outlier = self.add("F-DQ-06", "amount_outliers", None, "count", missing=(f"нужно не менее {self.c['amount_min_ops']} операций",))
        else:
            median = statistics.median(amounts); big = [t for t in self.tx if t.amount_minor > self.c["amount_ratio"] * median]
            self.flag("IN-A15", big, "amount", value=lambda t: t.raw["amount"])
            self.outliers, self.outlier = len(big), self.add("F-DQ-06", "amount_outliers", len(big), "count", big)
        marked = [t for t in self.tx if any(not c.startswith(("IN-N", "IN-I12")) for c in t.quality_flags)]
        self.valid = (1 - len(marked) / self.n, self.add("F-DQ-06", "rows_without_warnings", 1 - len(marked) / self.n, "share", marked))

    def identifiers(self):
        """F-DQ-07: счета, которые можно перепутать на вид."""
        doubt = [t for t in self.tx if {"IN-I07", "IN-I08"} & set(t.quality_flags)]
        groups = defaultdict(set)
        for a in self.ds.accounts: groups[p.skeleton(a)].add(a)
        alike = sorted(a for g in groups.values() if len(g) > 1 for a in g)
        self.alike = (len(alike), len(doubt), self.add("F-DQ-07", "accounts_that_look_alike", len(alike), "count", doubt, alike, limits=("счета не объединяются: одинаковый вид не доказывает одного владельца",)))

    # --- показатели счетов
    def account_metrics(self):
        """F-DQ-01 и F-DQ-08 по каждому счёту: невидимые деньги, объём истории, согласованность возраста."""
        c = self.c; self.enough = Counter(); self.senders = 0; self.age_bad = []; self.unseen = 0
        for a in self.ds.accounts:
            went, came = self.ds.outgoing(a), self.ds.incoming(a); ops = went + came
            books = ledger(self.ds, a); soft = books.need_min
            self.unseen += soft > 0
            self.add("F-DQ-01", "opening_balance_min", soft, "tiyn", ops, (a,), a, limits=("это не остаток и не признак риска: нижняя граница денег, которых не видно в файле",))
            self.add("F-DQ-01", "opening_balance_strict", books.need_strict, "tiyn", ops, (a,), a, limits=("при неизвестном порядке расход считается раньше поступления",))
            days = len({self.time[t.transaction_id].date() for t in went})
            self.add("F-DQ-08", "outgoing_count", len(went), "count", went, (a,), a, "fact")
            self.add("F-DQ-08", "outgoing_days", days, "days", went, (a,), a, "fact")
            if went:
                self.senders += 1
                self.enough["amount"] += len(went) > c["min_compared"]        # сама операция и не меньше трёх для сравнения
                self.enough["tempo"] += days > c["min_history_days"]
                self.enough["behavior"] += len(went) >= c["min_behavior_ops"]
            aged = [t for t in self.tx_by_sender.get(a, ()) if t.sender_age_days is not None]
            if len(aged) < 2:
                self.add("F-DQ-08", "age_disagreement", None, "days", aged, (a,), a, missing=("нужны две операции с известным возрастом",))
            else:                                                              # дата открытия по каждой строке должна совпадать
                opened = [self.time[t.transaction_id] - timedelta(days=t.sender_age_days) for t in aged]
                spread = (max(opened) - min(opened)) / timedelta(days=1)
                self.add("F-DQ-08", "age_disagreement", round(spread, 6), "days", aged, (a,), a)
                if spread > c["age_tolerance_days"]: self.age_bad.append(a); self.flag("IN-Y05", aged, "sender_account_age_days", f"счёт {p.show(a)}", lambda t: t.raw["sender_account_age_days"])
            self.enough["age"] += bool(aged) and a not in self.age_bad
        total = len(self.ds.accounts)
        self.history = self.add("F-DQ-08", "senders_with_amount_history", self.enough["amount"], "accounts")
        self.tempo = self.add("F-DQ-08", "senders_with_day_history", self.enough["tempo"], "accounts")
        self.behavior = self.add("F-DQ-08", "senders_with_behavior_history", self.enough["behavior"], "accounts")
        self.aged = self.add("F-DQ-08", "accounts_with_known_age", self.enough["age"], "accounts", limits=(f"всего счетов {total}; возраст указан только у отправителей",))
        self.hidden = self.add("F-DQ-01", "accounts_with_unseen_money", self.unseen, "accounts")

    # --- выводы
    def dimensions(self) -> tuple[Dimension, ...]:
        say = lambda bad, problem=False: "problem" if problem else "attention" if bad else "ok"
        empty = [c for c, (v, _) in self.full.items() if v < 1]
        part = lambda k: f"{self.enough[k]} из {self.senders}"
        unclear = self.unordered[0] or self.minute[0] or self.no_clock or self.alone[0] or self.mixed or self.age_bad
        return (
            Dimension("completeness", "Полнота", say(empty, any(v < .5 for v, _ in self.full.values())), "Все необязательные поля заполнены." if not empty else "Есть пропуски: " + ", ".join(f"{c} — {self.full[c][0]:.1%} заполнено" for c in empty) + ".", tuple(i for _, i in self.full.values())),
            Dimension("validity", "Корректность значений", say(self.valid[0] < 1 or self.outliers, self.valid[0] < .5), f"Без предупреждений {self.valid[0]:.1%} операций; сумм, похожих на опечатку: {self.outliers}.", (self.valid[1], self.outlier)),
            Dimension("time", "Время", say(unclear, self.no_clock), f"Порядок неизвестен у {self.unordered[0]} связанных операций; без секунд — {self.minute[0]}; оторванных от остальных — {self.alone[0]}; счетов с несогласованным возрастом — {len(self.age_bad)}."
                      + (" Время, похоже, не записано." if self.no_clock else "") + (" Время записано в двух видах." if self.mixed else ""), (self.unordered[1], self.minute[1], self.midnight, self.alone[1], self.gap)),
            Dimension("identifiers", "Идентификаторы", say(self.alike[0]), "Похожих на вид счетов нет." if not self.alike[0] else f"Счетов, которые можно перепутать: {self.alike[0]}. Они не объединены.", (self.alike[2],)),
            Dimension("duplicates", "Дубликаты", say(self.dup[0]), "Возможных дублей нет." if not self.dup[0] else f"Операций, похожих на дубль: {self.dup[0]}. Они не удалены.", (self.dup[1],)),
            Dimension("history", "История", say(self.enough["amount"] < self.senders, not self.enough["amount"]), f"Для сравнения сумм истории хватает у {part('amount')} отправителей, для сравнения дней — у {part('tempo')}, для поиска перемен — у {part('behavior')}.", (self.history, self.tempo, self.behavior)),
        )

    def fitness(self) -> tuple[Fitness, ...]:
        out, accounts = [], len(self.ds.accounts)

        def add(analysis, title, used, reasons=(), covered=None, total=None, ids=(), rules=(), impossible=False):
            status = "impossible" if impossible or covered == 0 else "limited" if reasons or (covered is not None and covered < total) else "allowed"
            open_ = tuple(sorted({q for r in rules for q in OPEN[r]}))
            out.append(Fitness(analysis, title, used, status, tuple(r for r in reasons if r), covered, total, tuple(ids), open_))
        few = lambda k, need: [f"{need}: хватает у {self.enough[k]} из {self.senders} отправителей"] if self.enough[k] < self.senders else []
        order = [f"поступление и расход в одно время, счетов: {len(self.in_out)}; связь между ними не строится"] if self.in_out else []
        ties = [f"одновременные поступления, счетов: {len(self.in_in)}; окно сбора нельзя начинать с одного из них"] if self.in_in else []
        look = [f"состав схем зависит от написания похожих счетов, их {self.alike[0]}"] if self.alike[0] else []
        dups = [f"похожих на дубль операций: {self.dup[0]}; при удвоении строк сила серии растёт"] if self.dup[0] else []
        clock = ["время, похоже, не записано"] if self.no_clock else []
        when = (self.unordered[1], self.alike[2])
        add("transit", "Пересылка полученного", "К1, M09", order + look + clock, ids=when, rules=["К1"])
        add("ring", "Возврат по кругу", "К2, M09", order + look + clock, ids=when, rules=["К2"])
        add("collect", "Сбор и вывод", "К3, M09", order + ties + look + clock, ids=when, rules=["К3"])
        add("series", "Необычная серия", "К4, M05", few("tempo", "нужны операции ещё в 3 днях") + dups + clock, self.enough["tempo"], self.senders, (self.tempo, self.dup[1]), ["К4"])
        add("threshold", "Платежи под порогом", "К5, M05", dups + look, ids=(self.dup[1], self.alike[2]), rules=["К5"])
        add("amount", "Необычная сумма", "К6, M05", few("amount", "нужны ещё 3 операции для сравнения"), self.enough["amount"], self.senders, (self.history,), ["К6"])
        add("night", "Ночное время", "К4, M05", ["часовой пояс не указан: время считается местным"] + clock, ids=(self.midnight,))
        add("account_age", "Новизна счёта", "К1, К3, M06", [f"возраст известен и согласован у {self.enough['age']} из {accounts} счетов"] if self.enough["age"] < accounts else [], self.enough["age"], accounts, (self.aged, self.full["sender_account_age_days"][1]), ["контекст"])
        add("behavior_change", "Перемена поведения", "M07", few("behavior", "нужно не менее 10 исходящих операций"), self.enough["behavior"], self.senders, (self.behavior, self.days))
        add("network", "Сеть связей", "M08", look, ids=(self.alike[2],))
        add("flow_bounds", "Границы потока денег", "M09", ["остатков нет: известна только верхняя граница связи, нижняя равна 0"] + ([f"у {self.unseen} из {accounts} счетов видны расходы сверх поступлений файла"] if self.unseen else []) + order, ids=(self.hidden,))
        add("balance", "Остатки на счетах", "M09", ["остатков нет в исходных данных"], ids=(self.hidden,), impossible=True)
        add("owner", "Владелец счёта", "M04", ["сведений о владельцах нет в исходных данных"], impossible=True)
        return tuple(out)

    def run(self) -> Quality:
        self.tx_by_sender = defaultdict(list)
        for t in self.tx: self.tx_by_sender[t.sender_account_id].append(t)
        for step in (self.completeness, self.duplicates, self.calendar, self.simultaneity, self.values, self.identifiers, self.account_metrics): step()
        dims, fit = self.dimensions(), self.fitness()
        return Quality(tuple(self.results), tuple(sorted(self.issues, key=lambda i: (i.severity != WARNING, i.line, i.code))), dims, fit)


def assess(ds: CanonicalDataset, run_id: str, params: dict | None = None) -> Quality:
    return _Assessor(ds, run_id, {**PARAMS, **(params or {})}).run()
