"""AU-01. Быстрый расчёт редакции 9 обязан давать те же связи, баллы и тексты, что и trace_v9, до последнего знака."""
import hashlib
import random
import time
from datetime import datetime, timedelta

import pandas as pd
import pytest

from official_file import ROOT, official_bytes
from rulekit import rows, to_bytes
from trace_aml.v9_fast import FastData, FastView, analyze
from trace_v9 import engine
from trace_v9.core import INF, Data, View
from trace_v9.export import candidate_csv
from trace_v9.io import load_bytes


def busy(seed, n=90, accounts=7, days=4.0, ties=True):
    """Плотная сеть: одинаковое время, суммы у границ, неизвестный возраст, возвраты плательщику, старая история."""
    g = random.Random(seed); names = [f"a{k}" for k in range(accounts)]; out = []
    amounts = [49_000, 48_500, 60_000, 99_000, 100_000, 95_000, 200_000, 190_000, 8_000, 499_000, 600_000]
    for k in range(n):
        m = g.random() * days * 1440 if g.random() < .85 else -g.random() * 40 * 1440
        m = round(m / 30) * 30 if ties and g.random() < .5 else round(m, 2)
        hub = names[0] if g.random() < .4 else None; s, r = g.sample(names, 2)
        if hub: s, r = (hub, r if r != hub else s) if g.random() < .5 else (s if s != hub else r, hub)
        if g.random() < .02: r = s
        out.append((m, s, r, g.choice(amounts) + g.choice([0, 0, 1, 777]), f"t{g.randrange(10**6):06d}_{k}"))
    table = rows(out, ages={a: g.choice(["", 5, 20, 45, 500]) for a in names})
    for x in table: x["timestamp"] = str(datetime.fromisoformat(x["timestamp"]).replace(microsecond=0)); x["sender_account_age_days"] = "" if g.random() < .1 else x["sender_account_age_days"]
    return table


def same_result(a, b):
    assert a.scored == b.scored, "разбор операций отличается"
    for name in ("transactions", "accounts", "schemes"): pd.testing.assert_frame_equal(getattr(a, name), getattr(b, name), check_exact=True)
    assert a.ends == b.ends and a.context_facts == b.context_facts and a.warnings == b.warnings and a.sha256 == b.sha256
    for part in ("nodes", "edges"): assert repr(list(getattr(a.graph, part)(data=True))) == repr(list(getattr(b.graph, part)(data=True)))      # repr: пустой балл (nan) сам себе не равен


def test_official_file_is_reproduced_byte_for_byte():
    raw = official_bytes(); ds = load_bytes(raw); new, old = analyze(ds), engine.analyze(ds)
    same_result(new, old)
    assert candidate_csv(new) == (ROOT / "results.csv").read_bytes()
    assert hashlib.sha256(candidate_csv(new)).hexdigest().startswith("80a5870691b8")
    assert candidate_csv(new, "moment") == candidate_csv(old, "moment")


@pytest.mark.parametrize("seed", range(12))
def test_busy_network_is_reproduced(seed):
    ds = load_bytes(to_bytes(busy(seed, n=60 + 10 * (seed % 4), accounts=4 + seed % 5, days=(1, 2.5, 4, 9)[seed % 4])))
    same_result(analyze(ds), engine.analyze(ds))


@pytest.mark.parametrize("seed", range(20, 24))
def test_every_link_is_the_same_at_every_moment(seed):
    """Сравниваются все связи вход->выход и возвраты, их порядок и размер, на каждом срезе."""
    table = busy(seed, n=70, accounts=4); a, b = Data(table), FastData(table); links = 0
    for cut in [INF, *sorted(set(a.t))]:
        old, new = View(a, cut), FastView(b, cut)
        for acc in {*a.s, *a.r}:
            for hours in (6, 72):
                x, y = old.allocation(acc, hours), new.allocation(acc, hours)
                assert [list(q.items()) for q in x] == [list(q.items()) for q in y]; links += len(x[0]) + len(x[1])
    assert links > 1000, "пример слишком пуст, чтобы что-то доказать"


def test_no_money_is_created_or_lost():
    d = FastData(busy(31, n=120, accounts=5)); v = FastView(d)
    for acc in {*d.s, *d.r}:
        for hours in (6, 72):
            used_in, used_out = {}, {}
            for part in v.allocation(acc, hours):
                for (i, j), x in part.items():
                    assert x >= 0 and d.t[i] < d.t[j] and d.t[j] - d.t[i] <= hours * 3600
                    used_in[i] = used_in.get(i, 0) + x; used_out[j] = used_out.get(j, 0) + x
            assert all(x <= d.a[i] + 1e-3 for i, x in {**used_in, **used_out}.items())


def test_cards_are_the_same():
    ds = load_bytes(to_bytes(busy(41, n=60, accounts=5))); new, old = analyze(ds), engine.analyze(ds)
    for i in old.transactions.transaction_id:
        for cut in ("retro", "moment"): assert new.card(i, cut) == old.card(i, cut)


def hub(kind, n=400):
    g = random.Random(7); month = 30 * 1440
    if kind == "month": return [(month * (k // 2) / (n // 2) + 6 * (k % 2), *((f"p{k // 2 % 50}", "HUB") if k % 2 == 0 else ("HUB", f"r{k // 2 % 50}")), 20_000 + g.randrange(90_000), f"t{k:04d}") for k in range(n)]
    if kind == "shop": return [(month * k / n, *((f"B{g.randrange(80)}", "SHOP") if k % 50 else ("SHOP", "SUP")), g.randrange(1000, 20_000) if k % 50 else 480_000, f"t{k:04d}") for k in range(n)]
    return [(60 * k / n, "A", f"r{k % 40}", 5000 + k, f"t{k:04d}") for k in range(n)]


@pytest.mark.parametrize("kind", ["month", "shop", "hour"])
def test_400_payments_of_one_account_take_under_two_seconds(kind):
    table = [dict(r, timestamp=r["timestamp"][:19]) for r in rows(hub(kind))]; ds = load_bytes(to_bytes(table)); spent = []
    for _ in range(3):                                           # лучшее из трёх: чужая нагрузка на компьютер не должна решать исход
        start = time.perf_counter(); analyze(ds); spent.append(time.perf_counter() - start)
        if spent[-1] < 2: break
    assert min(spent) < 2, f"{kind}: {min(spent):.2f} с"


@pytest.mark.parametrize("kind", ["month", "shop", "hour"])
def test_hub_of_100_payments_is_reproduced(kind):
    table = [dict(r, timestamp=r["timestamp"][:19]) for r in rows(hub(kind, 100))]; ds = load_bytes(to_bytes(table))
    same_result(analyze(ds), engine.analyze(ds))


def test_unordered_time_is_refused_not_miscounted():
    """AU-07: разная запись времени ломает сортировку старого ядра. Быстрый расчёт в таком случае останавливается."""
    table = busy(51, n=20, ties=False); table[3]["timestamp"] = "20261101T100000"
    with pytest.raises(ValueError, match="порядок"): FastData(table)


def written_cases():
    """Все ручные примеры К1–К6 из STEP-0: каждый обязан дать тот же полный разбор."""
    import importlib
    from rulekit import Case
    seen = {}
    for path in sorted((ROOT / "tests_aml").glob("test_step1_*.py")):
        for name, value in vars(importlib.import_module(path.stem)).items():
            for case in value if isinstance(value, (list, tuple)) else ():
                if isinstance(case, Case): seen[f"{path.stem[11:]}:{case.name}"] = case
    return seen


def test_every_written_example_is_reproduced():
    cases = written_cases(); assert len(cases) >= 200, len(cases)
    counters = set()
    for name, case in cases.items():
        ds = load_bytes(to_bytes(rows(case.ops, case.start, case.ages))); a, b = analyze(ds), engine.analyze(ds)
        assert a.scored == b.scored and candidate_csv(a) == candidate_csv(b), name
        counters |= {k for scored in b.scored.values() for s in scored for k, c in s["criteria"].items() if c and c["counter"]}
    assert counters == {"transit", "collect", "threshold"}, "примеры должны включать все контрсигналы"
