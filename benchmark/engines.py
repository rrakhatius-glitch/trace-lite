"""Что отвечает система на файл. На входе только байты CSV: разметка сюда не передаётся.

Три ответа рядом: редакция 9 (баллы), M10 с M09 (сценарии и связи), пять простых правил (точка сравнения)."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from trace_aml import analyze_bytes
from trace_aml.scoring import score_bytes

from .signs import rows_of


def simple(raw: bytes) -> dict:
    """Те же пять правил, что в исследовании r06_signals.py, написаны без кода проекта."""
    T = rows_of(raw); o, i, m = defaultdict(list), defaultdict(list), defaultdict(set)
    for x in T: o[x["s"]].append(x); i[x["r"]].append(x)
    for x in T:
        rest = [u["a"] for u in o[x["s"]] if u is not x]
        if len(rest) >= 3 and x["a"] >= 1e5 and x["a"] > 3 * median(rest): m["сумма больше трёх медиан"].add(x["id"])
    for L in list(o.values()):
        for x in L:
            w = [u for u in L if 0 <= u["t"] - x["t"] <= 1]
            if len(w) >= 4: m["четыре перевода за час"] |= {u["id"] for u in w}
            for lim in (5e4, 1e5, 2e5, 5e5, 1e6):
                w = [u for u in L if 0 <= u["t"] - x["t"] <= 24 and u["r"] == x["r"] and .95 * lim <= u["a"] < lim]
                if len(w) >= 3: m["три платежа под порогом"] |= {u["id"] for u in w}
    for a, L in list(i.items()):
        for x in L:
            w = [u for u in L if 0 <= u["t"] - x["t"] <= 24]
            if len({u["s"] for u in w}) >= 5: m["пять плательщиков за сутки"] |= {u["id"] for u in w}
            for u in o.get(a, []):
                if 0 < u["t"] - x["t"] <= 6 and .9 <= u["a"] / x["a"] <= 1 and x["a"] >= 5e4: m["ушло 90–100 % за шесть часов"] |= {x["id"], u["id"]}
    return {k: sorted(v) for k, v in sorted(m.items())}


def _traced(finding, source) -> bool:
    """Каждый шаг находки обязан совпасть со строкой файла, а альтернативы и опровержения — быть названы."""
    return bool(finding.alternatives and finding.refutes) and all(s["txn_id"] in source and round(source[s["txn_id"]]["a"] * 100) == s["amount_minor"] and (source[s["txn_id"]]["s"], source[s["txn_id"]]["r"]) == (s["from"], s["to"]) for s in finding.steps)


def answer(raw: bytes) -> dict:
    v9, full = score_bytes(raw, "input.csv"), analyze_bytes(raw, "input.csv")
    if v9.result is None or not full.accepted: return dict(accepted=False, rows=0, v9=dict(retro={}, moment={}, reason={}), m10=[], links=[], unknown_order=[], simple={})
    t, source = v9.result.transactions, {x["id"]: x for x in rows_of(raw)}
    found = sorted((dict(code=f.code, verdict=f.verdict, steps=sorted(s["txn_id"] for s in f.steps), ordinary=sorted(o["code"] for o in f.ordinary), refusals=list(f.refusals), traced=_traced(f, source)) for f in full.scenarios.findings),
                   key=lambda x: (x["code"], x["steps"], x["verdict"]))
    return dict(accepted=True, rows=len(t), m10=found, simple=simple(raw), v9=dict(retro=dict(zip(t.transaction_id, map(float, t.retro))), moment=dict(zip(t.transaction_id, map(float, t.moment))), reason={i: r for i, r, x in zip(t.transaction_id, t.retro_reason, t.retro) if x >= 40}),
                links=sorted([x.in_txn, x.out_txn, x.link_level, x.confidence] for x in full.flow.links), unknown_order=sorted([x.in_txn, x.out_txn] for x in full.flow.undetermined))
