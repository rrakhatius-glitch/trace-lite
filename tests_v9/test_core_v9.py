"""Ядро приложения против замороженной редакции 9 и независимой реализации."""
import importlib.util
import random
import subprocess
import sys

import pytest

from conftest import OFFICIAL, ROOT, read
from trace_v9 import core

STAGE_C = ROOT / "stage_c"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


@pytest.fixture(scope="module")
def frozen():
    return load("frozen_core", STAGE_C / "core.py")


@pytest.mark.parametrize("part", ["a", "b"])
def test_83_checks_run_against_application_core(part):
    """Те же 83 теста редакции 9, но модуль core — тот, который использует приложение."""
    code = ("import sys, runpy; sys.path[:0]=[r'%s', r'%s']; import trace_v9.core as c; sys.modules['core']=c; sys.argv=['x','%s'];"
            "sys.stdout.reconfigure(encoding='utf-8'); g=runpy.run_path(r'%s'); log=g['log']; print(len(log), sum(x['status']=='PASS' for x in log), g['run'].__module__)") % (ROOT, STAGE_C, part, STAGE_C / "check_synthetic.py")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert out.stdout.split() == ["83", "83", "trace_v9.core"], out.stdout + out.stderr[-1500:]


def test_same_scores_as_frozen_on_official(frozen):
    rows = read(OFFICIAL); (d, r, m, a), (d0, r0, m0, a0) = core.run(rows), frozen.run(rows)
    assert core.PARAMS == frozen.PARAMS and d.id == d0.id and d.n == 1000 and len(a) == 205
    assert all(x["R"] == y["R"] and x["up"] == y["up"] for x, y in zip([*r, *m], [*r0, *m0]))
    assert all(a[k]["own"] == a0[k]["own"] and a[k]["context"] == a0[k]["context"] for k in a)


def random_rows(seed):
    rng = random.Random(seed); from datetime import datetime, timedelta
    age = {c: rng.choice(["5", "40", "500", ""]) for c in "ABCDEFG"}; out = []
    for i in range(34):
        s, r = rng.sample("ABCDEFG", 2); t = datetime(2026, 11, 1) + timedelta(minutes=rng.choice([rng.randrange(0, 5000, 7), rng.randrange(1500, 1700)]))
        out.append(dict(transaction_id=f"R{i:02d}", timestamp=str(t), sender_account=s, receiver_account=r, amount=str(rng.choice([1, 9000, 49000, 60000, 120000, 300000, 600000, 4800000])), channel="", city="", sender_account_age_days=age[s]))
    return out


@pytest.mark.parametrize("block", range(4))
def test_same_scores_on_random_data_and_contributions_add_up(frozen, block):
    for seed in range(block * 60, block * 60 + 60):
        rows = random_rows(seed); (_, r, m, a), (_, r0, m0, a0) = core.run(rows), frozen.run(rows)
        for x, y in zip([*r, *m], [*r0, *m0]):
            assert abs(x["R"] - y["R"]) < 1e-9 and abs(x["F"] - y["F"]) < 1e-12
            assert abs(sum(x["parts"].values()) - x["R"]) < 1e-6 and x["lo"] - 1e-6 <= x["R"] <= x["hi"] + 1e-6
        assert all(abs(a[k]["R"] - a0[k]["R"]) < 1e-9 for k in a)


def test_contributions_when_no_flow_wins(frozen):
    """Дефект показа: балл 86,3, а вклады давали 75. Балл прежний, вклады теперь сходятся."""
    sys.path.insert(0, str(STAGE_C)); from helpers import K, rows
    q = rows([(-d * 1440 + 600, "M", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)] + [(-1500 + i * 60, f"V{i}", "M", 800 * K, f"v{i}") for i in range(6)] + [(i * 3, "M", f"R{i}", 600 * K, f"m{i}") for i in range(8)], start="2026-11-16 02:00")
    (d, r, *_), (_, r0, *_) = core.run(q), frozen.run(q); x = d.id.index("m3")
    assert r[x]["R"] == r0[x]["R"] == pytest.approx(86.2886, abs=1e-3) and sum(r0[x]["parts"].values()) == pytest.approx(75)
    assert sum(r[x]["parts"].values()) == pytest.approx(r[x]["R"]) and r[x]["hi"] >= r[x]["R"] - 1e-9


def test_every_row_equals_independent_implementation(official):
    B = ROOT / "audit/independent/v9"; t = {x["transaction_id"]: x for x in read(B / "tx.csv")}; a = {x["account"]: x for x in read(B / "acc.csv")}
    assert set(t) == set(official.transactions.transaction_id) and set(a) == set(official.accounts.index)
    for x in official.transactions.itertuples():
        assert abs(x.retro - float(t[x.transaction_id]["retro"])) < 1e-3 and abs(x.moment - float(t[x.transaction_id]["moment"])) < 1e-3
    for x in official.accounts.itertuples():
        o = a[x.Index]["own"]
        assert (x.own != x.own) if o == "" else abs(x.own - float(o)) < 1e-3
        assert abs(x.context - float(a[x.Index]["context"] or 0)) < 1e-3
