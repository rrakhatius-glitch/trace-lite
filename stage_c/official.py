"""Теневой расчёт всех 1000 операций в двух срезах и сравнение со Stage 5. results.csv не меняется.
python stage_c/official.py -> transactions_v9.csv, accounts_v9.csv"""
import csv, sys
from collections import Counter, defaultdict
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; sys.path[:0] = [str(HERE), str(ROOT)]
from core import run, read, level
sys.stdout.reconfigure(encoding="utf-8")
d, retro, moment, acc = run(read(ROOT / "data/transactions.csv"))
old = {r["transaction_id"]: float(r["risk_score"]) for r in read(ROOT / "results.csv")}
OLD = {r["transaction_id"]: r for r in read(ROOT / "audit/high_risk_91.csv")}
lv = lambda x: Counter(level(v) for v in x)
names = dict(transit="транзит", ring="возврат", collect="сбор", series="серия", threshold="под порогом", size="сумма")
out = []
for i in range(d.n):
    r, m = retro[i], moment[i]
    fut = sorted({d.id[k] for c in r["criteria"].values() if c for k in c["ops"] if d.t[k] > d.t[i]})
    out.append(dict(transaction_id=d.id[i], stage5=old[d.id[i]], moment=round(m["R"], 6), retro=round(r["R"], 6), level5=level(old[d.id[i]]), level_moment=level(m["R"]), level_retro=level(r["R"]),
                    main="+".join(names[k] for k, v in sorted(r["parts"].items(), key=lambda z: -z[1]) if v > 0), contributions="; ".join(f"{names[k]} {v:.1f}" for k, v in sorted(r["parts"].items(), key=lambda z: -z[1])),
                    F=round(r["F"], 4), B=round(r["B"], 4), rho=round(r["rho"], 3), low_bound=round(r["lo"], 2), high_bound=round(r["hi"], 2), upper_if_known=round(r["up"], 2),
                    future_operations=" ".join(fut)))
with open(HERE / "transactions_v9.csv", "w", newline="", encoding="utf-8-sig") as h:
    w = csv.DictWriter(h, out[0].keys()); w.writeheader(); w.writerows(out)
rows = [dict(account=a, own_actions="" if v["own"] is None else round(v["own"], 4), sent=v["sent"], own_medium_or_high=v["own_count"], recipient_context=round(v["context"], 4), in_scheme=v["in_scheme"], risk=round(v["R"], 4), level=level(v["R"])) for a, v in acc.items()]
with open(HERE / "accounts_v9.csv", "w", newline="", encoding="utf-8-sig") as h:
    w = csv.DictWriter(h, rows[0].keys()); w.writeheader(); w.writerows(rows)
print("Stage 5   ", dict(lv(old.values()))); print("на момент ", dict(lv(x["moment"] for x in out))); print("ретро     ", dict(lv(x["retro"] for x in out)))
print("переходы Stage5 -> ретро", dict(Counter((x["level5"], x["level_retro"]) for x in out if x["level5"] != x["level_retro"])))
print("переходы момент -> ретро", dict(Counter((x["level_moment"], x["level_retro"]) for x in out if x["level_moment"] != x["level_retro"])))
g = defaultdict(list)
for x in out:
    if x["level5"] != "Low" or x["level_retro"] != "Low": g[OLD.get(x["transaction_id"], {}).get("q1_signals", "не был высоким"), x["main"], x["level5"], x["level_retro"]].append(x)
for k, v in sorted(g.items(), key=lambda z: -len(z[1])): print(len(v), k, "stage5", sorted({x["stage5"] for x in v})[:3], "ретро", sorted({round(x["retro"], 1) for x in v}), "момент", sorted({round(x["moment"], 1) for x in v})[:8], [x["transaction_id"] for x in v][:4])
print("шесть крупных", {i: next((x["stage5"], round(x["moment"], 1), round(x["retro"], 1), x["main"]) for x in out if x["transaction_id"] == i) for i in "T000315 T000365 T000507 T000569 T000904 T000927".split()})
print("счета", dict(lv(v["R"] for v in acc.values())), "без исходящих", sum(v["own"] is None for v in acc.values()), "контекст>0", {a: (None if v["own"] is None else round(v["own"], 1), round(v["context"], 1)) for a, v in acc.items() if v["context"] > 0})
