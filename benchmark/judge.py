"""Сверка ответа с разметкой. Правила одинаковы для своих и для чужих сценариев.

П (построено как подозрительное): нужно поднять на проверку. О (обычная жизнь): высокого уровня быть не должно. Н: вывода сделать нельзя.
Редакция 9: от 70 — найдено, от 40 — замечено. M10: усиленная отметка — найдено, простая — замечено. Простые правила уровней не имеют."""
from __future__ import annotations

RANK = {"strong": 0, "flag": 1, "ordinary": 2, "refused": 3}
MISSED = ("пропущено", "принято за обычное", "отказ от вывода")
WRONG = ("ложная тревога", "вывод без данных")


def _v9(x, a):
    score = a["v9"]["retro"]; mine = x["pattern"] or list(score); top = max(mine, key=lambda i: (score.get(i, 0), i), default=None); best = score.get(top, 0) if x["kind"] == "П" else max(score.values(), default=0)
    level = 0 if best >= 70 else 1 if best >= 40 else 2
    word = {"П": ("найдено", "замечено", "пропущено"), "О": ("ложная тревога", "лишнее внимание", "тихо"), "Н": ("вывод без данных", "лишнее внимание", "тихо")}[x["kind"]][level]
    reason = a["v9"]["reason"].get(top, "").split(":")[0]
    return dict(outcome=word, score=round(best, 1), moment=round(max((a["v9"]["moment"].get(i, 0) for i in (mine if x["kind"] == "П" else a["v9"]["moment"])), default=0), 1), reason=reason,
                explained=(reason in x["reasons"]) if x["kind"] == "П" and x.get("reasons") and level < 2 else None, chain=[sum(score.get(i, 0) >= 40 for i in x["pattern"]), len(x["pattern"])],
                noise=sorted(i for i, s in score.items() if s >= 70 and i not in x["pattern"]) if x["pattern"] else [])


def _m10(x, a):
    mine, known = set(x["pattern"]), x.get("codes") or []; touch = [f for f in a["m10"] if not mine or mine & set(f["steps"])]
    own = [f for f in touch if not known or f["code"] in known]; best = min(own, key=lambda f: RANK[f["verdict"]], default=None); verdict = best["verdict"] if best else None
    other = sorted({f["code"] for f in touch if f not in own and f["verdict"] in ("strong", "flag")}); loud = min((RANK[f["verdict"]] for f in a["m10"]), default=9)
    if x["kind"] == "П":
        word = "найдено" if verdict == "strong" else "замечено" if verdict == "flag" else "под другим названием" if other else {"ordinary": "принято за обычное", "refused": "отказ от вывода"}.get(verdict, "пропущено")
    elif x["kind"] == "О": word = {0: "ложная тревога", 1: "лишнее внимание", 2: "объяснено", 3: "отказ от вывода"}.get(loud, "тихо")
    else: word = {0: "вывод без данных", 1: "вывод без данных", 3: "верный отказ"}.get(loud, "тихо")
    used = {i for f in own if f["verdict"] in ("strong", "flag") for i in f["steps"]}; said = {c for f in touch for c in f["ordinary"]}
    return dict(outcome=word, codes=sorted({f"{f['code']} {f['verdict']}" for f in touch}), other=other, chain=[len(used & mine), len(mine)], foreign=sorted(used - mine) if mine else [],
                explained=bool(said & set(x["ordinary"])) if x.get("ordinary") else None, traced=all(f["traced"] for f in a["m10"]),
                noise=sorted({i for f in a["m10"] if mine and f["verdict"] == "strong" and not mine & set(f["steps"]) for i in f["steps"]}))


def one(x: dict, a: dict) -> dict:
    """x — метка, a — ответ engines.answer. Число всегда идёт вместе со знаменателем: chain = [найдено операций, всего в истории]."""
    x = {"links": [], "never": [], "ordinary": [], **x}; mine, got = set(x["pattern"]), {tuple(p[:2]) for p in a["links"]}; want, never = {tuple(p) for p in x["links"]}, {tuple(p) for p in x["never"]}
    flagged = {i for v in a["simple"].values() for i in v}; hit = bool(flagged & mine if x["kind"] == "П" and mine else flagged)
    return dict(id=x["id"], kind=x["kind"], v9=_v9(x, a), m10=_m10(x, a), simple=dict(outcome={"П": ("пропущено", "найдено"), "О": ("тихо", "ложная тревога"), "Н": ("тихо", "вывод без данных")}[x["kind"]][hit], rules=sorted(a["simple"])),
                links=dict(found=len(want & got), expected=len(want), impossible=len(never & got), extra=len({p for p in got if set(p) <= mine} - want - never) if want else 0))
