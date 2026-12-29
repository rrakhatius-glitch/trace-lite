"""Карточка операции редакции 9 с исправленными фразами (AU-03, AU-09). Баллы, критерии и формулы берутся из trace_v9 без изменений.

Исправлено четыре утверждения, которые противоречили расчёту:
1) сумма называлась единственным признаком, хотя балл давали два;  2) дневная серия объяснялась ночью;
3) после прямого возврата A→B→A говорилось «возврата не найдено»;  4) на момент операции говорилось о том, что получатель сделал позже.
"""
from __future__ import annotations

from trace_v9.core import H
from trace_v9.explain import money, percent, ru, score, span
from trace_v9.engine import FLOWS, SLICES

ONLY, SERIES, SPREAD, NIGHT = "Почему не High. Единственный признак — сумма;", "Почему не High. Ночь, скорость и новые получатели", "Независимых признаков для High не хватает: получатели серии переслали дальше", "Ночное время само по себе"
MOVED, NONE = "Движение денег: ", "Возврата и сбора не найдено"
RETURN_WINDOW = 72 * H                               # то же окно, что у колец К2


def _why(lines, c, s, cut):
    out = []
    for w in lines:
        if w.startswith(ONLY):
            also = [e for e in c["other"] if e["strength"] > 1e-9]
            if len(c["counted"]) > 1:
                w = "Почему не High. Балл дают вместе: " + "; ".join(f"{e['title'].lower()} — {ru(e['points'])}" for e in c["counted"]) + ". Для High нужно 70."
            elif also:
                w = "Почему не High. Балл даёт только сумма; одна она не поднимается выше 50. Найдены и другие признаки, но баллов они не добавили: " + ", ".join(e["title"].lower() for e in also) + "."
        elif w.startswith(SERIES) and not s["criteria"]["series"]["facts"][1][1]:
            w = w.replace("Ночь, скорость и новые получатели", "Скорость и новые получатели", 1)
        elif w.startswith(NIGHT) and not s["criteria"]["series"]["facts"][1][1]: continue
        elif w.startswith(SPREAD) and cut == "moment":
            w = w.replace("получатели серии переслали дальше", "к этому моменту получатели серии переслали дальше", 1)
        out.append(w)
    return out


def _direct_return(v, x):
    """Ближайший встречный платёж той же пары в пределах 72 ч, если он виден в этом срезе."""
    d = v.d; there = [j for j in v.out(d.r[x]) if d.r[j] == d.s[x] and j != x and 0 < abs(d.t[j] - d.t[x]) <= RETURN_WINDOW]
    return min(there, key=lambda j: abs(d.t[j] - d.t[x]), default=None)


def _checks(lines, v, x, cut):
    d, out = v.d, []
    for w in lines:
        if w.startswith(MOVED):
            if cut == "moment":
                w = f"{MOVED}что {d.r[x]} сделает с этими деньгами дальше, на момент операции ещё неизвестно; операция оплачена недавними поступлениями на {percent(v.funded(x))}. {NONE}"
            if (j := _direct_return(v, x)) is not None:
                a, b = (x, j) if d.t[x] < d.t[j] else (j, x)
                w = w.replace(NONE, f"Есть прямой возврат: {d.r[a]} перевёл {d.s[a]} {money(d.a[b])} ({d.id[b]}) через {span(d.t[b] - d.t[a])} после {money(d.a[a])} ({d.id[a]}). Кольцом К2 он не считается: для него нужны хотя бы три счёта. Сбора не найдено")
        out.append(w)
    return out


def card(result, transaction_id: str, cut: str) -> dict:
    c = result.card(transaction_id, cut); x = result.index(transaction_id); d = result.data
    if d.s[x] == d.r[x]: return c
    return {**c, "why": _why(c["why"], c, result.scored[cut][x], cut), "checks": _checks(c["checks"], result.view(x, cut), x, cut)}


def text(c: dict) -> str:
    """Карточка обычным текстом: разметка из имён счетов здесь ничего не значит."""
    out = [f"{c['transaction_id']}: {score(c['score'])} из 100, уровень {c['level']}. Срез: {SLICES[c['slice']].lower()}"]
    for e in c["counted"]:
        out += ["", f"{e['title']}, {ru(e['points'])} балла: {e['lead']}"] + [f"  {n}: {v}" + (f" ({s})" if s else "") for n, v, s in e["facts"]] + [f"  {n}" for n in e["notes"]]
        out.append("  " + ("Сравнение с операциями: " if e["name"] == "size" else "Операции-основания: ") + (", ".join(e["operations"]) or "нет"))
    for title, lines in (("Вывод:", c["why"]), ("Найдено, но баллов не добавило:", [f"{e['title']}: {e['zero']}" for e in c["other"]]), ("Проверено и не подтвердилось:", c["checks"]), ("Отметки без баллов:", [t for _, t in c["marks"]])):
        if lines: out += ["", title] + [f"  {x}" for x in lines]
    return "\n".join(out + ["", "Балл — экспертный индекс для очереди проверки, а не вероятность преступления."])
