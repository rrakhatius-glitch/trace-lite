"""TS-39: как часто сценарии M10 возникают случайно. Официальный файл читается, в памяти перемешивается один столбец; сам файл не меняется.

Меток у файла нет, поэтому это не доля ложных тревог."""
from __future__ import annotations

import csv
import io
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

SETS, COLUMN = 40, {"время": "timestamp", "получатели": "receiver_account", "суммы": "amount"}


def _one(job):
    raw, what, seed = job
    from trace_aml import analyze_bytes
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))); c = COLUMN[what]; v = [r[c] for r in rows]; random.Random(f"{what}{seed}").shuffle(v)
    for r, x in zip(rows, v): r[c] = x
    out = io.StringIO(newline=""); w = csv.DictWriter(out, rows[0].keys(), lineterminator="\n"); w.writeheader(); w.writerows(rows); r = analyze_bytes(out.getvalue().encode("utf-8"), "shuffled.csv")
    return what, sorted({(f.code, f.verdict) for f in r.scenarios.findings if f.verdict in ("strong", "flag")}) if r.accepted else None


def measure(raw: bytes) -> dict:
    jobs = [(raw, w, k) for w in COLUMN for k in range(SETS)]; strong, loud, refused = {w: Counter() for w in COLUMN}, {w: Counter() for w in COLUMN}, 0
    with ProcessPoolExecutor(3) as pool:
        for what, got in pool.map(_one, jobs, chunksize=4):
            if got is None: refused += 1; continue
            strong[what].update({c for c, v in got if v == "strong"}); loud[what].update({c for c, _ in got})
    return dict(sets=SETS, refused=refused, strong={w: dict(sorted(c.items())) for w, c in strong.items()}, strong_or_flag={w: dict(sorted(c.items())) for w, c in loud.items()})
