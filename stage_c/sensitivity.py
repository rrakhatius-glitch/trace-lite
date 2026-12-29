"""Чувствительность методологии v2: веса, пороги, критерии, факты и малые изменения входа.
python stage_c/sensitivity.py -> sensitivity.csv"""
import csv, random, sys
from collections import Counter
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; sys.path[:0] = [str(HERE)]
import core
from core import run, read, level, PARAMS, View
sys.stdout.reconfigure(encoding="utf-8"); ROWS = read(ROOT / "data/transactions.csv"); log = []
calc = lambda p=None: [x["R"] for x in run(ROWS, p, with_moment=False)[1]]
BASE = calc(); L0 = [level(x) for x in BASE]; W = [k for k in PARAMS if k.endswith(("_lo", "_hi")) or k in ("no_history", "counter")]


def row(kind, name, change, new):
    lv = Counter(map(level, new)); diff = [abs(a - b) for a, b in zip(new, BASE)]
    log.append(dict(kind=kind, name=name, change=change, low=lv["Low"], medium=lv["Medium"], high=lv["High"], level_changed=sum(level(a) != b for a, b in zip(new, L0)), max_score_change=round(max(diff), 2), changed_scores=sum(x > 1e-9 for x in diff)))
    return log[-1]


PART = sys.argv[1]
if PART == "params":
    print("база", Counter(L0), "высоких ниже 80:", sum(70 <= x < 80 for x in BASE), "ровно 75:", sum(abs(x - 75) < 1e-9 for x in BASE))
    for s in (.8, .9, .95, 1.05, 1.1, 1.2):
        print("все веса ×", s, row("все веса", "все", f"×{s}", calc({k: min(.95, PARAMS[k] * s) for k in W})))
    for k in W + ["material0", "material1", "large0", "large1", "pass0", "pass1", "delay1", "delay0", "fast1", "fast0", "new1", "new0", "ratio"]:
        for s in (.8, .9, 1.1, 1.2):
            q = {k: PARAMS[k] * s}
            if k in ("pass0", "pass1"): q = {k: PARAMS[k] + (s - 1) / 4}              # доли: ±2,5 и ±5 п.п.
            z = {**PARAMS, **q}
            if z["pass0"] >= z["pass1"] or z["material0"] >= z["material1"] or z["new0"] <= z["new1"] or z["delay0"] <= z["delay1"] or z["large0"] >= z["large1"]: continue
            r = row("один параметр", k, f"{q[k]:.4g}", calc(q))
            if r["level_changed"]: print("  ", k, r["change"], "L/M/H", r["low"], r["medium"], r["high"], "сменили уровень", r["level_changed"], "макс. сдвиг", r["max_score_change"])
if PART == "random":
    rng = random.Random(11); hs = {}
    for spread in (.05, .10, .20):
        h = [sum(x >= 70 for x in calc({k: min(.95, PARAMS[k] * rng.uniform(1 - spread, 1 + spread)) for k in W})) for _ in range(60)]
        hs[spread] = h; print("все веса случайно ±", spread, "высоких: мин", min(h), "медиана", sorted(h)[30], "макс", max(h))
        log.append(dict(kind="случайно", name="все веса", change=f"±{spread}", low="", medium="", high=f"{min(h)}–{max(h)}, медиана {sorted(h)[30]}", level_changed="", max_score_change="", changed_scores=""))
if PART == "facts":
    print("--- выключаем критерий")
    real = {n: getattr(View, n) for n in ("transit", "ring", "collect", "series", "threshold", "size")}
    for n in real:
        setattr(View, n, (lambda self, x: [] if n == "transit" else None) if n != "size" else (lambda self, x, plan: dict(known=0.0, full=0.0, ratio=None, n=0, counter=False)))
        r = row("без критерия", n, "выкл", calc()); setattr(View, n, real[n]); print("  без", n, "L/M/H", r["low"], r["medium"], r["high"], "сменили уровень", r["level_changed"], "макс. сдвиг", r["max_score_change"])
    print("--- считаем факт неподтверждённым"); mk = View.make
    for name, count in dict(transit=3, ring=2, collect=2, series=4, threshold=2).items():
        for z in range(count):
            def patched(self, nm, facts, *a, _z=z, _n=name): return mk(self, nm, [(t, 0.0) if nm == _n and i == _z else (t, f) for i, (t, f) in enumerate(facts)], *a)
            View.make = patched; r = row("без факта", f"{name}[{z}]", "=0", calc()); print("  ", name, "факт", z + 1, "L/M/H", r["low"], r["medium"], r["high"], "сменили уровень", r["level_changed"], "макс. сдвиг", r["max_score_change"])
    View.make = mk
    print("--- малое изменение входа (синтетика), наибольший скачок")
    from helpers import rows, hist, K  # noqa
    def scan(name, build, values, pick):
        R = [run(build(v))[1] for v in values]; R = [x[pick]["R"] for x in R]
        j = max(range(1, len(R)), key=lambda i: abs(R[i] - R[i - 1])); step = abs(R[j] - R[j - 1])
        print(f"  {name}: {min(R):.1f}–{max(R):.1f}, скачок {step:.2f} между {values[j-1]} и {values[j]}")
        log.append(dict(kind="малый шаг входа", name=name, change=f"{values[j-1]}→{values[j]}", low="", medium="", high="", level_changed="", max_score_change=round(step, 2), changed_scores=""))
    tr = lambda amt=490 * K, d1=20, age=5, first=500 * K: rows(hist("A", 200 * K) + [(0, "A", "M1", first), (d1, "M1", "M2", amt), (d1 + 20, "M2", "C", amt)], ages=dict(M1=age, M2=age))
    scan("К1 переслано, шаг 1000 ₸", tr, list(range(380 * K, 500 * K, K)), 3)
    scan("К1 задержка, шаг 5 мин", lambda v: tr(d1=v), list(range(5, 800, 5)), 3)
    scan("К1 возраст посредников, шаг 1 день", lambda v: tr(age=v), list(range(1, 90)), 3)
    scan("К6 сумма, шаг 1000 ₸", lambda v: rows(hist("A", 20 * K, 5) + [(0, "A", "B", v)]), list(range(20 * K, 700 * K, K)), 5)
    scan("К4 час начала, шаг 5 мин", lambda v: rows([(-8640 + 1440 * i, "N", f"H{i}", 25 * K) for i in range(5)] + [(v + i * 3, "N", f"R{i}", 25 * K) for i in range(6)], start="2026-11-16 12:00"), list(range(0, 1440, 5)), 5)
    scan("К4 число операций, шаг 1", lambda v: rows([(-8040 + 1440 * i, "N", f"H{i}", 25 * K) for i in range(5)] + [(i * 3, "N", f"R{i}", 25 * K) for i in range(v)], start="2026-11-16 02:00"), list(range(1, 13)), 5)
    scan("К5 сумма около 50 000, шаг 100 ₸", lambda v: rows([(i * 65, "S", "Q", v) for i in range(5)]), list(range(46_500, 50_500, 100)), 0)
    scan("К3 число плательщиков, шаг 1", lambda v: rows([(i * 30, f"V{i}", "HH", 30 * K) for i in range(v)] + [(600, "HH", "D", 30 * K * v)], ages=dict(HH=7)), list(range(1, 12)), 0)
with open(HERE / f"sensitivity_{PART}.csv", "w", newline="", encoding="utf-8-sig") as h:
    w = csv.DictWriter(h, log[0].keys()); w.writeheader(); w.writerows(log)
