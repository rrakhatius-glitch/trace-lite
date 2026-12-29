"""Общее для тестов M12: сборка, проверка, подделка записи и случайные файлы. Ожиданий здесь нет, они в m12_cases.py."""
import random
from dataclasses import asdict
from functools import lru_cache

from m10_cases import B
from official_file import official_bytes
from test_m01_validation import make
from test_m10_scenarios import table
from trace_aml import analyze_bytes
from trace_aml.evidence_checks import Checker
from trace_aml.m12_evidence import Builder, keys, seal


def run(raw, params=None):
    r = analyze_bytes(raw, "f.csv", params); assert r.accepted, r.validation.issues
    return r


class Kit:
    """Запуск, его доказательства, отдельный повтор и проверки."""
    def __init__(self, raw, params=None, request=()):
        self.raw, self.builder = raw, Builder(run(raw, params)).main()
        for what in request: self.builder.request(what)
        self.replay = Builder(run(raw, params)); self.set = self.builder.set(); self.checker = Checker(self.builder, self.replay, raw); self.records = self.set.records

    def verdicts(self): return {i: self.checker.verify(e) for i, e in self.records.items()}
    def find(self, **want): return [e for e in self.records.values() if all(getattr(e, k) == v for k, v in want.items())]
    def finding(self, code, slice_, *ops): return next(e for e in self.records.values() if e.claim_type == "hypothesis" and e.formula_id == code and e.time_slice == slice_ and set(ops) <= set(e.operations["step"]))


@lru_cache(None)
def official(): return Kit(official_bytes(), request=("T000380", "ACC0144", "T000755"))


@lru_cache(None)
def from_rows(rows, params=()): return Kit(make(*table(list(rows))), {k: dict(v) for k, v in params} or None)


def forge(e, change, *more, follow=False):
    """Подменить поле и заново проставить хэш и ID. follow — пересчитать и производные ключи: так поступил бы внимательный подделыватель."""
    d = asdict(e); change(d, *more)
    if follow: d.update(keys(d))
    return seal(d)


def result(verdict, code): return next(c["result"] for c in verdict["checks"] if c["code"] == code)


def noise(seed):
    """Плотный случайный файл: немного счетов, частые совпадения времени, переводы себе. Плотнее, чем файлы, на которых M10 проверялся раньше."""
    g = random.Random(seed); n = g.randint(30, 90); acc = [f"a{k}" for k in range(g.randint(4, 9))]; step = g.choice([1 / 60, .25, 1]); rows = []; t = B
    for _ in range(n):
        s, r = g.sample(acc, 2) if g.random() > .03 else [acc[0]] * 2
        rows.append((t, s, r, g.choice([g.randint(5, 900), 98, 99, 490, 500, 250]))); t += g.choice([0, step, step * g.randint(1, 20), g.randint(1, 30)])
    return tuple(rows)
