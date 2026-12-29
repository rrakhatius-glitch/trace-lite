"""71 сценарий исследования (ANALYTICAL_MODULE_SPEC, 13.9). Описания берутся из research без изменений, здесь только запись в общий вид.

Прототип разыгрывал каждый сценарий 60 раз; в стенде заморожен один розыгрыш (начальное число SEED), поэтому неустойчивые случаи могут отличаться."""
from __future__ import annotations

import importlib
import random
import re
import sys
from collections import Counter
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent / "research" / "FINAL_SYSTEM_DESIGN" / "reproducibility"
SEED = 2026
CODE = {"ОП-1": ("СЦ-2", "TY-02"), "ОП-2": ("СЦ-4", "TY-04"), "ОП-3": ("СЦ-7", "TY-06"), "ОП-4": (None, "TY-01"), "ОП-5": (None, "TY-01"), "ОП-6": (None, "TY-03"), "ОП-7": ("СЦ-8", "TY-07"), "ОП-8": ("СЦ-9", "TY-01")}
WORD = {"усиленная": "strong", "отметка": "flag", "обычное": "ordinary", "отказ": "refused", "молчит": "silent"}


def recorded() -> dict:
    """Исход прототипа: тот, что получен чаще всего в 60 розыгрышах."""
    out = {}
    for line in (HOME / "results" / "r06_op_scenarios.txt").read_text(encoding="utf-8").splitlines():
        if m := re.match(r"(ОП-\d) ([ПО]) (.+?) (\{.*\})", line): out[m[1], m[2], m[3]] = {WORD[k]: int(n) for k, n in re.findall(r"'(\S+)': (\d+)", m[4])}
    return out


def cases() -> list[dict]:
    folder = str(HOME / "scripts" / "op_prototype"); sys.path.insert(0, folder)
    try: made = importlib.import_module("cases8").gen(random.Random(SEED))
    finally: sys.path.remove(folder)
    was, out = recorded(), []
    for n, ((op, kind, title), rows) in enumerate(made.items(), 1):
        votes = was[op, kind, title]; code, ty = CODE[op]
        out.append(dict(id=f"S71-{n:02d}", typology=ty, kind=kind, form="исследование", title=f"{op}: {title}", ops=[], life=[tuple(r) for r in rows], ages={}, links=[], never=[], signs=[], reasons=[], codes=[code] if code else [], ordinary=[],
                        why="описание из исследования", limit="Операции истории в исходнике не размечены: судим только весь файл.", twin="", same=False, prototype=max(votes, key=votes.get), prototype_votes=votes))
    assert len(out) == 71, len(out)
    return out
