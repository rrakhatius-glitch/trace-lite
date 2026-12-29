"""Кандидат в results.csv: ретроспективный балл. Официальный results.csv не затрагивается. Балл на момент — в as_of_time.csv."""
import csv, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.stdout.reconfigure(encoding="utf-8")
from core import read, run, level
rows = read(HERE.parent / "data/transactions.csv"); d, r, m, _ = run(rows); ix = {t: i for i, t in enumerate(d.id)}
for name, src in (("results_candidate.csv", r), ("as_of_time.csv", m)):
    with open(HERE / name, "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h); w.writerow(["transaction_id", "risk_score"]); w.writerows((x["transaction_id"], repr(round(src[ix[x["transaction_id"]]]["R"], 6))) for x in rows)
    z = read(HERE / name); ids = [x["transaction_id"] for x in z]
    assert list(z[0]) == ["transaction_id", "risk_score"] and len(z) == 1000 == len(set(ids)) and set(ids) == {x["transaction_id"] for x in rows} and all(0 <= float(x["risk_score"]) <= 100 for x in z)
    assert all(level(float(x["risk_score"])) == level(src[ix[x["transaction_id"]]]["R"]) for x in z)
    print(name, "1000 строк, ID совпадают, уровни после округления те же")
