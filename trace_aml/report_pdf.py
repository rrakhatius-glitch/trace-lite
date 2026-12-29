"""Вид отчёта M16 на странице. Содержание не меняет: только расставляет готовые блоки."""
from __future__ import annotations

from .m16_report import KIND, names, shown
from .pdf import FILL, HEAD, INK, SIDE, SOFT, W, Doc

TONE = {"fact": (0.10, 0.42, 0.30), "calc": (0.13, 0.33, 0.60), "hypothesis": (0.62, 0.36, 0.05), "assumption": (0.62, 0.36, 0.05), "answer": (0.55, 0.20, 0.45), "decision": (0.11, 0.23, 0.39), "gap": (0.64, 0.18, 0.16), "conflict": (0.64, 0.18, 0.16), "quote": (0.55, 0.20, 0.45), "record": SOFT, "note": SOFT}
OWN = ("Источник",)                                   # в таблице с такой колонкой источник печатается сам


def cell(text: str, size: float = 8) -> list:
    """Строки, начатые табуляцией, — мелкие служебные сведения."""
    return [(t[1:], size - 1.4, False, SOFT) if t.startswith("\t") else (t, size, False, INK) for t in text.split("\n")]


def page(r: dict, digest: str) -> bytes:
    d = Doc(f"Отчёт по делу {r['case_id']}, версия {r['no']}", f"{r['case_id']} · отчёт, версия {r['no']} · JSON {digest[:16]}")
    d.put(SIDE, d.y, "TRACE LITE · ОТЧЁТ ПО ДЕЛУ", 8, True, SOFT); d.y -= 6; d.heading(r["title"], 0)
    half = (W - 2 * SIDE) / 3; d.row([(SIDE + 8 + half * k, half - 12, d.cells([(a, 7, False, SOFT), (b, 9, True, HEAD)], half - 12)) for k, (a, b) in enumerate((("СОСТОЯНИЕ ДЕЛА", r["status"]), ("ВЕРСИЯ ОТЧЁТА", f"{r['no']} от {r['created_at'][:10]}"), ("ДЕЛО", r["case_id"])))], 6, FILL, False)
    d.y -= 4; d.row([(SIDE, W - 2 * SIDE, d.cells([("Отчёт показывает повод и ход проверки. Он не устанавливает нарушение и никого не обвиняет.", 8, False, SOFT)], W - 2 * SIDE))], line=False)
    for s in r["sections"]:
        d.heading(f"{s['code']}. {s['title']}")
        for b in s["blocks"]:
            if b["type"] == "head": d.heading(b["text"], 2)
            elif b["type"] == "p":
                if b["kind"] == "note": d.need(105 if b is not s["blocks"][-1] else 0); d.row([(SIDE, W - 2 * SIDE, d.cells([(b["text"], 8, False, SOFT)], W - 2 * SIDE))], line=False); continue
                wide = W - 2 * SIDE - 88; d.row([(SIDE, 82, d.cells([(KIND[b["kind"]], 7, True, TONE[b["kind"]])], 82)), (SIDE + 88, wide, d.cells([(b["text"], 9, False, INK), (f"Источник: {names(r, b)}", 6.8, False, SOFT)], wide))], 2.5, line=False)
            else:
                rows, rest = shown(b); own = b["columns"][-1] in OWN
                d.table(b["columns"], b["shares"], [[*(cell(c) for c in x["cells"]), *([[(names(r, x), 7, False, SOFT)]] if own else [])] for x in rows])
                if rest: d.row([(SIDE, W - 2 * SIDE, d.cells([(rest, 8, True, SOFT)], W - 2 * SIDE))], line=False)
    return d.save()
