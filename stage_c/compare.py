"""Сравнение версий по 1000 операциям и счетам: Stage 5, редакция 6, редакция 9. python stage_c/compare.py -> comparison_*.csv"""
import csv, sys
from collections import Counter, defaultdict
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; sys.path[:0] = [str(HERE), str(ROOT)]; sys.stdout.reconfigure(encoding="utf-8")
from core import Data, View, read, run, level, DAY
from trace_lite import analyze_file
d, r, m, a = run(read(ROOT / "data/transactions.csv")); v = View(d)
s5 = {x["transaction_id"]: float(x["risk_score"]) for x in read(ROOT / "results.csv")}; e6 = {x["transaction_id"]: x for x in read(ROOT / "audit/shadow/shadow_transactions.csv")}
o5 = analyze_file(ROOT / "data/transactions.csv").accounts.risk_score; o6 = {x["account"]: x for x in read(ROOT / "audit/shadow/shadow_accounts.csv")}
lv = {"Low": 0, "Medium": 1, "High": 2}; rows = []
for i in range(d.n):
    t = d.id[i]; c4 = r[i]["criteria"]["series"]; plan = {k for n in ("series", "threshold") if r[i]["criteria"].get(n) for k in r[i]["criteria"][n]["ops"]}
    lo, hi = v.size_range(i, plan); only = max(r[i]["parts"], key=r[i]["parts"].get, default="") == "size" and r[i]["F"] == 0 and not (c4 and c4["s"])
    unstable = only and level(100 * lo) != level(100 * hi); link = v.linked_inflow(i); marks = (["уровень неустойчив"] if unstable else []) + [f"связанное поступление {d.id[l['inflow']]}" for l in link] + (["привычность серии оценить нельзя"] if c4 and c4["facts"][0][1] is None else [])
    why = "" if abs(r[i]["R"] - float(e6[t]["retro"])) < 1e-4 else ("К4: частота без отклонения от поведения счёта не даёт баллов" if c4 else "Доля недавних чужих денег: сумма складывается с потоком чуть слабее")
    rows.append(dict(transaction_id=t, stage5=s5[t], edition6_retro=float(e6[t]["retro"]), v9_retro=round(r[i]["R"], 4), v9_moment=round(m[i]["R"], 4), v9_upper=round(r[i]["up"], 2), level5=level(s5[t]), level6=e6[t]["level_retro"], level9=level(r[i]["R"]), level9_moment=level(m[i]["R"]), change_from_6=why, marks="; ".join(marks), size_range=f"{100*lo:.1f}–{100*hi:.1f}" if only else ""))
acc = [dict(account=k, stage5=round(float(o5[k]), 2), edition6=float(o6[k]["risk"]), v9=round(x["R"], 4), own="" if x["own"] is None else round(x["own"], 4), context=round(x["context"], 4), level5=level(float(o5[k])), level6=o6[k]["level"], level9=level(x["R"])) for k, x in a.items()]
for n, z in (("transactions", rows), ("accounts", acc)):
    with open(HERE / f"comparison_{n}.csv", "w", newline="", encoding="utf-8-sig") as h: w = csv.DictWriter(h, z[0].keys()); w.writeheader(); w.writerows(z)
c = lambda z, k: {l: sum(x[k] == l for x in z) for l in lv}
print("операции", {k: c(rows, k) for k in ("level5", "level6", "level9", "level9_moment")}); print("счета", {k: c(acc, k) for k in ("level5", "level6", "level9")})
for p in ("level5", "level6"): print(p, "-> 9 операции", dict(Counter((x[p], x["level9"]) for x in rows if x[p] != x["level9"])), "| счета", dict(Counter((x[p], x["level9"]) for x in acc if x[p] != x["level9"])))
print("баллы: 6 -> 9 изменились", sum(bool(x["change_from_6"]) for x in rows), "отправители", dict(Counter(d.s[i] for i in range(d.n) if rows[i]["change_from_6"]))); print("Stage 5 -> 9 изменились", sum(abs(x["stage5"] - x["v9_retro"]) > .01 for x in rows), "выше", sum(x["v9_retro"] > x["stage5"] + .01 for x in rows), "средний сдвиг", round(sum(x["v9_retro"] - x["stage5"] for x in rows) / d.n, 2))
print("счета 6 -> 9:", [(x["account"], x["edition6"], x["v9"]) for x in acc if abs(x["edition6"] - x["v9"]) > .01])
print("отметки", Counter(k.split(" T0")[0] for x in rows for k in x["marks"].split("; ") if k)); print("неустойчивые", [(x["transaction_id"], x["v9_retro"], x["size_range"]) for x in rows if "неустойчив" in x["marks"]])
