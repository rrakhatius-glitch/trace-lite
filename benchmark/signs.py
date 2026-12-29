"""Есть ли в данных сценария заявленные признаки. Считается прямо по строкам, без кода TRACE: проверяется сам сценарий, а не система."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

ROUND = (50_000, 100_000, 200_000, 500_000, 1_000_000)
H = 3600


def rows_of(raw: bytes):
    import csv, io
    return [dict(id=r["transaction_id"], t=datetime.fromisoformat(r["timestamp"]).timestamp() / H, s=r["sender_account"], r=r["receiver_account"], a=float(r["amount"]), age=int(r["sender_account_age_days"]))
            for r in csv.DictReader(io.StringIO(raw.decode("utf-8")))]


def measure(raw: bytes, pattern: list[str]) -> list[str]:
    every = rows_of(raw); mine = set(pattern); p = sorted((x for x in every if x["id"] in mine), key=lambda x: x["t"]); rest = [x for x in every if x["id"] not in mine]
    outs, ins = defaultdict(list), defaultdict(list)
    for x in p: outs[x["s"]].append(x); ins[x["r"]].append(x)
    outs, ins, found = dict(outs), dict(ins), set()
    for m in set(outs) & set(ins):
        for o in outs[m]:
            got = [i for i in ins[m] if 0 < o["t"] - i["t"] <= 24]
            if not got: continue
            share = sum(u["a"] for u in outs[m] if got[0]["t"] < u["t"] <= got[0]["t"] + 24) / sum(i["a"] for i in got); wait = min(o["t"] - i["t"] for i in got)
            if .8 <= share <= 1.02: found.add("быстрый выход" if wait <= 12 else "медленный выход")
            elif .4 <= share < .8 and wait <= 12: found.add("быстрый выход частью")
    if "быстрый выход" in found: found -= {"быстрый выход частью", "медленный выход"}

    def longest(x, seen):
        return 1 + max((longest(y, seen | {y["r"]}) for y in outs.get(x["r"], []) if 0 < y["t"] - x["t"] <= 72 and .8 <= y["a"] / x["a"] <= 1.02 and y["r"] not in seen), default=0)
    if max(longest(x, {x["s"], x["r"]}) for x in p) >= 3: found.add("цепочка")
    first = p[0]
    if len({x["s"] for x in p}) >= 3 and any(x["r"] == first["s"] for x in p) and first["t"] < p[-1]["t"]:
        share = sum(x["a"] for x in p if x["r"] == first["s"]) / first["a"]; found.add("кольцо" if share >= .9 else "кольцо частью")
    for name, hours in (("много плательщиков", 48), ("много плательщиков за неделю", 168)):
        if any(len({y["s"] for y in L if 0 <= y["t"] - x["t"] <= hours}) >= 4 for L in ins.values() for x in L): found.add(name)
    if "много плательщиков" in found: found.discard("много плательщиков за неделю")
    if any(x["age"] <= 30 for x in p if x["s"] in ins): found.add("новый счёт")
    for L in outs.values():
        if any(sum(.94 * lim <= x["a"] < lim for x in L) >= 3 for lim in ROUND): found.add("суммы под порогом")
        if any(sum(0 <= y["t"] - x["t"] <= 1 for y in L) >= 4 for x in L): found.add("серия за час")
        before = [x["t"] for x in rest if x["s"] == L[0]["s"] and x["t"] < L[0]["t"]]
        if len(before) >= 5 and L[0]["t"] - max(before) >= 14 * 24 and sum(x["a"] for x in L if x["t"] - L[0]["t"] <= 24) >= 300_000: found.add("пробуждение")
    for s in outs:
        to = defaultdict(set)
        for x in outs[s]:
            for y in outs.get(x["r"], []):
                if 0 < y["t"] - x["t"] <= 72 and y["r"] != s: to[y["r"]].add(x["r"])
        if any(len(v) >= 3 for v in to.values()): found.add("веер и сбор")
    if any((x["s"], x["r"]) == (y["s"], y["r"]) and x["t"] - y["t"] >= 168 for x in p for y in rest): found.add("платили раньше")
    return sorted(found)
