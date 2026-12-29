"""Общие средства тестов правил К1–К6 (STEP-1). Проект только читается.

Case — один пример: проверяемая логика, входные операции, ожидаемый результат и обоснование.
Ожидания посчитаны вручную по stage_c/METHODOLOGY_V9.md и записаны арифметикой, без вызова функций ядра.
Примеры придумал автор проекта: это не независимая проверка и не доказательство верности методики.

Ключи ожиданий: "a" — балл операции a в ретроспективе; "a@m" — на момент операции;
"a:collect" — сила одного критерия × 100 (0, если критерий не сработал); "a^" — верхняя граница балла.
"""
import csv
import io
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest

from trace_v9 import core

H, D = 60, 1440                       # минуты
DAY_START, MIDNIGHT = "2026-11-16 09:00", "2026-11-16 00:00"
COLUMNS = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "sender_account_age_days"]


def rows(ops, start=DAY_START, ages=None):
    """ops: (минуты от start, отправитель, получатель, сумма в тенге, ID). Возраст счёта по умолчанию 500 дней."""
    base = datetime.fromisoformat(start)
    return [dict(transaction_id=i, timestamp=str(base + timedelta(minutes=m)), sender_account=s, receiver_account=r, amount=str(a),
                 channel="card", city="Aktobe", sender_account_age_days=str((ages or {}).get(s, 500))) for m, s, r, a, i in ops]


def to_bytes(table, columns=COLUMNS):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, columns, lineterminator="\n"); w.writeheader(); w.writerows(table)
    return out.getvalue().encode("utf-8")


def history(acc, amount, n=3, first=-20 * D + 10 * H, tag="h"):
    """n одиночных дневных платежей в разные дни разным получателям."""
    return [(first + k * D, acc, f"{acc}_{tag}{k}", amount, f"{acc}_{tag}{k}") for k in range(n)]


def lg(x):
    return math.log(x) / math.log(10)


@dataclass(frozen=True)
class Case:
    name: str
    logic: str                        # проверяемая логика
    ops: list                         # входные данные
    want: dict                        # ожидаемый результат
    why: str                          # обоснование ожидания
    ages: dict = field(default_factory=dict)
    start: str = DAY_START


class Scored:
    def __init__(self, table):
        self.d, self.retro, self.moment, self.accounts = core.run(table)
        self.ix = {t: k for k, t in enumerate(self.d.id)}

    def get(self, key):
        if key.endswith("^"): return self.retro[self.ix[key[:-1]]]["up"]
        if key.endswith("@m"): return self.moment[self.ix[key[:-2]]]["R"]
        if ":" in key:
            i, name = key.split(":"); c = self.retro[self.ix[i]]["criteria"].get(name)
            return 100 * c["s"] if c else 0.0
        return self.retro[self.ix[key]]["R"]


def score(ops, start=DAY_START, ages=None):
    return Scored(rows(ops, start, ages))


def check(case):
    s = score(case.ops, case.start, case.ages)
    got = {k: s.get(k) for k in case.want}
    bad = {k: (round(got[k], 4), round(v, 4)) for k, v in case.want.items() if abs(got[k] - v) > .02}
    assert not bad, f"{case.logic}. Получено и ожидалось: {bad}. Обоснование: {case.why}"


def params(cases):
    names = [c.name for c in cases]
    assert len(set(names)) == len(names), "имена примеров повторяются"
    return pytest.mark.parametrize("case", cases, ids=names)
