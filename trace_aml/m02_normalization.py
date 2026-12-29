"""M02. Записи файла -> канонические операции C-01.

Деньги — целые тиыны. Время — местное, пояс не угадывается. Исходные значения и номер строки сохраняются.

Политика одинакового времени. Запись «10:00:05» означает «в течение этой секунды», «10:00» — «в течение этой минуты».
Если промежутки двух операций пересекаются, их порядок неизвестен. Такие операции получают общий time_group,
в котором порядок может быть неизвестен; relation() отвечает "unknown", и ни ID, ни порядок строк ответа не меняют. Место записи внутри группы нужно
только для одинакового вывода и смысла не несёт: последующие модули обязаны спрашивать relation() или идти по groups().
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cached_property

from . import parsing as p
from .contracts import Transaction, Transform, check
from .identity import dataset_id, hash_json
from .m01_validation import Validation

MODULE, VERSION = "M02", "1.0.1"
PARAMS = dict(currency="KZT", currency_source="assumed", timezone_policy="local_unknown", same_time_policy="order_unknown")
RULES = {
    "trim": "убраны обычные пробелы по краям",
    "age_unknown": "возраст не распознан и считается неизвестным",
    "empty_to_null": "пустое значение записано как отсутствующее",
}
WIDTH = {"minute": timedelta(minutes=1), "second": timedelta(seconds=1), "subsecond": timedelta(microseconds=1)}

EPOCH, MICROSECOND = datetime(1970, 1, 1), timedelta(microseconds=1)


class NotAccepted(ValueError):
    """Нормализовать можно только принятый файл."""


def _parse(v: str) -> datetime:
    return datetime.fromisoformat(v)


@dataclass(frozen=True)
class CanonicalDataset:
    dataset_id: str
    sha256: str
    transactions: tuple[Transaction, ...]
    normalization_version: str = VERSION

    @cached_property
    def by_id(self) -> dict[str, Transaction]:
        return {t.transaction_id: t for t in self.transactions}

    @cached_property
    def by_line(self) -> dict[int, Transaction]:
        return {t.source_line: t for t in self.transactions}

    @cached_property
    def accounts(self) -> tuple[str, ...]:
        return tuple(sorted({a for t in self.transactions for a in (t.sender_account_id, t.receiver_account_id)}))

    @cached_property
    def _moves(self) -> tuple[dict, dict]:
        out, inn = defaultdict(list), defaultdict(list)
        for t in self.transactions:
            if t.sender_account_id != t.receiver_account_id:              # перевод себе денег не перемещает
                out[t.sender_account_id].append(t); inn[t.receiver_account_id].append(t)
        return {k: tuple(v) for k, v in out.items()}, {k: tuple(v) for k, v in inn.items()}

    def outgoing(self, account: str) -> tuple[Transaction, ...]:
        return self._moves[0].get(account, ())

    def incoming(self, account: str) -> tuple[Transaction, ...]:
        return self._moves[1].get(account, ())

    @cached_property
    def groups(self) -> tuple[tuple[Transaction, ...], ...]:
        """Операции по возрастанию времени: между группами порядок известен, внутри группы его уточняет relation()."""
        g = defaultdict(list)
        for t in self.transactions: g[t.time_group].append(t)
        return tuple(tuple(g[k]) for k in sorted(g))

    @cached_property
    def period(self) -> tuple[str, str]:
        times = [t.ts_local for t in self.transactions]
        return min(times), max(times)

    @cached_property
    def content_hash(self) -> str:
        """Хэш содержания. Не зависит от порядка строк и вида записи; dataset_id зависит от каждого байта файла."""
        return hash_json([[t.transaction_id, t.ts_local, t.ts_precision, t.sender_account_id, t.receiver_account_id, t.amount_minor, t.sender_age_days, t.channel, t.city] for t in self.transactions])


def interval(t: Transaction) -> tuple[datetime, datetime]:
    """Промежуток [начало, конец), внутри которого произошла операция."""
    start = _parse(t.ts_local)
    return start, start + WIDTH[t.ts_precision]


def span(t: Transaction) -> tuple[int, int]:
    """Тот же промежуток в целых микросекундах."""
    a, b = interval(t)
    return (a - EPOCH) // MICROSECOND, (b - EPOCH) // MICROSECOND


def relation(a: Transaction, b: Transaction) -> str:
    """'before', 'after' или 'unknown', если данные не позволяют установить порядок."""
    (a0, a1), (b0, b1) = interval(a), interval(b)
    return "before" if a1 <= b0 else "after" if b1 <= a0 else "unknown"


def clusters(ops) -> list[list[Transaction]]:
    """Разбить операции по времени: между частями порядок известен, внутри части у каждой операции есть пара с неизвестным порядком.

    Для выводов об одном счёте передавайте только его операции: иначе чужая запись без секунд свяжет то, что различимо."""
    out, end = [], datetime.min
    for t in sorted(ops, key=lambda t: t.ts_local):
        a, b = interval(t)
        if a >= end: out.append([])
        out[-1].append(t); end = max(end, b)
    return out


def _order(t: Transaction):
    """ID стоит последним: он различает только операции, одинаковые во всём остальном."""
    return (t.ts_local, t.ts_precision, t.sender_account_id, t.receiver_account_id, t.amount_minor, t.channel or "", t.city or "", -1.0 if t.sender_age_days is None else t.sender_age_days, t.transaction_id)


def normalize(v: Validation, params: dict | None = None) -> CanonicalDataset:
    if not v.accepted:
        raise NotAccepted("Файл отклонён проверкой M01, нормализация невозможна.")
    conf = {**PARAMS, **(params or {})}
    if (conf["timezone_policy"], conf["same_time_policy"]) != (PARAMS["timezone_policy"], PARAMS["same_time_policy"]):
        raise ValueError("Другая политика времени пока не реализована.")
    ds, draft = dataset_id(v.sha256), []
    for r in v.records:
        clean, changes = {}, []
        for c in p.COLUMNS:
            clean[c] = p.trim(r.raw[c])
            if clean[c] != r.raw[c]: changes.append(Transform(c, "trim", r.raw[c], clean[c]))
        when, precision, _ = p.timestamp(clean["timestamp"])
        age, _ = p.age(clean["sender_account_age_days"])
        if age is None: changes.append(Transform("sender_account_age_days", "age_unknown", r.raw["sender_account_age_days"], None))
        for c in ("channel", "city"):
            if not clean[c]: changes.append(Transform(c, "empty_to_null", r.raw[c], None))
        draft.append(dict(
            dataset_id=ds, transaction_id=clean["transaction_id"], ts_raw=r.raw["timestamp"], ts_local=when.isoformat(" "), ts_precision=precision, tz_status="unknown",
            sender_account_id=clean["sender_account"], receiver_account_id=clean["receiver_account"], amount_minor=p.amount(clean["amount"])[0],
            currency=conf["currency"], currency_source=conf["currency_source"], sender_age_days=age, channel=clean["channel"] or None, city=clean["city"] or None,
            quality_flags=r.flags, source_line=r.line, raw=dict(r.raw), transforms=tuple(changes)))
    records = sorted((Transaction(**d, time_group=0) for d in draft), key=_order)
    return CanonicalDataset(ds, v.sha256, tuple(check("C-01", replace(t, time_group=n)) for n, part in enumerate(clusters(records)) for t in part))
