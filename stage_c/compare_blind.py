"""Сверка с независимой реализацией по каждой операции и счёту. python stage_c/compare_blind.py <папка>"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.stdout.reconfigure(encoding="utf-8")
from core import run, read, level, View
B = Path(sys.argv[1]); d, r, m, a = run(read(HERE.parent / "data/transactions.csv")); v = View(d); t = {x["transaction_id"]: x for x in read(B / "tx.csv")}
f = lambda z: None if z in ("", None) else float(z)
print("операций у обоих:", d.n == len(t) and set(d.id) == set(t), "счетов:", set(a) == {x["account"] for x in read(B / "acc.csv")})
cols = dict(retro=lambda i: r[i]["R"], moment=lambda i: m[i]["R"], k4=lambda i: (r[i]["criteria"]["series"] or dict(s=0))["s"], k6=lambda i: r[i]["size"]["full"])
for k, g in cols.items():
    q = [(d.id[i], round(g(i), 4), round(f(t[d.id[i]][k]) or 0, 4)) for i in range(d.n)]; z = [x for x in q if abs(x[1] - x[2]) > 1e-3]
    print(k, "расхождений", len(z), "с другим уровнем", sum(level(x[1]) != level(x[2]) for x in z) if k in ("retro", "moment") else "", z[:12])
o = {x["account"]: x for x in read(B / "acc.csv")}
for k in ("own", "context"):
    z = [(n, x[k], f(o[n][k])) for n, x in a.items() if ((x[k] is None) != (f(o[n][k]) is None) and k == "own") or abs((x[k] or 0) - (f(o[n][k]) or 0)) > 1e-3]; print("счета", k, "расхождений", len(z), z[:12])
print("связанные поступления совпали:", {d.id[i] for i in range(d.n) if v.linked_inflow(i)} == {x["transaction_id"] for x in read(B / "marks.csv") if x["mark"] == "linked_inflow"})
