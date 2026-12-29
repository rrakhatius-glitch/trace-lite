"""Карточка сценария и истории простыми словами. Отдельно: факты, чего не хватило, другие объяснения и от чего зависит вывод."""
from __future__ import annotations

from .contracts import ScenarioFinding
from .m09_flow import money
from .scenario_catalog import CATALOG, NOT_PROOF, ORDER, VERDICTS
from .stories import Stories, Story

STATE = {"yes": "да", "no": "нет", "unknown": "неизвестно"}
SLICE = {"as_of": "на момент, когда форма сложилась", "retro": "по всему файлу"}


def head(x: ScenarioFinding) -> str:
    return f"{x.finding_id}  {x.code} «{x.title}» — {VERDICTS[x.verdict][0]}; операций {len(x.steps)}, {x.time_from} — {x.time_to}"


def finding(x: ScenarioFinding, early: tuple[ScenarioFinding, ...] = ()) -> str:
    k = CATALOG[x.code]; mark = lambda f: "" if f["kind"] == "fact" else " (контекст: сам по себе основанием не служит)"
    out = [head(x), f"Срез: {SLICE[x.time_slice]}" + (f", {x.cut_ts}" if x.cut_ts else "") + f". Форму завершила операция {', '.join(x.completed_by)}.", f"Исход: {VERDICTS[x.verdict][0]} — {VERDICTS[x.verdict][1]}.", f"Почему: {x.verdict_reason}.", "", "Операции:"]
    out += [f"  {s['txn_id']}  {s['ts']}  {s['from']} → {s['to']}  {money(s['amount_minor'])}  {s['role']}" for s in x.steps]
    out += ["", "Условия формы:"] + [f"  [{'да' if c['met'] else 'нет'}] {c['text']}" for c in x.conditions]
    if x.facts: out += ["", "Подкрепляющие факты:"] + [f"  [{STATE[f['state']]}] {f['text']}{mark(f)}" for f in x.facts]
    out += ["", "Обычное объяснение в файле:"] + ([f"  {o['text']} ({', '.join(o['source_transaction_ids'][:5])})" for o in x.ordinary] or ["  не проверялось: нет данных для вывода" if x.verdict == "refused" else "  не найдено; это не значит, что его нет"])
    out += [f"Похоже выглядят и обычные случаи: {', '.join(x.alternatives)}.", f"По файлу неотличимо: {k.blind}.", f"Файл не подтверждает: {k.compatible}.", f"Вывод опровергли бы: {', '.join(x.refutes)}."]
    if x.assumptions:
        known = [a for a in x.assumptions if a["holds"] is not None]; bad = [a["name"] for a in known if not a["holds"]]
        out += ["", f"От чего зависит вывод: держится в {len(known) - len(bad)} проверках из {len(known)}" + (f", не держится: {'; '.join(bad)}" if bad else "") + ". Это перебор допущений, а не вероятность."]
        out += [f"  [{'держится' if a['holds'] else 'неизвестно' if a['holds'] is None else 'не держится'}] {a['name']}: {a['text']}" for a in x.assumptions]
    if early:
        out += ["", "Когда форму можно было заметить:"] + [f"  {e.cut_ts}, операция {', '.join(e.completed_by)}: {VERDICTS[e.verdict][0]} — {e.verdict_reason}" for e in early]
    return "\n".join(out + ["", "Ограничения:"] + [f"  - {t}" for t in x.limitations])


def story(s: Story, by_id: dict[str, ScenarioFinding]) -> str:
    lead = by_id[s.lead_id]; low, high = money(s.entered_minor), money(s.entered_upper)
    out = [f"{s.story_id}  {lead.code} «{lead.title}» — {VERDICTS[s.verdict][0]}", f"  операций {len(s.transaction_ids)}, счетов {len(s.account_ids)}, {s.time_from} — {s.time_to}", f"  вошло {low if low == high else low + ' — ' + high}; сумма всех операций {money(s.turnover_minor)}, это не сумма схемы", f"  почему: {lead.verdict_reason}"]
    if s.strongest != s.verdict: out.append(f"  внутри есть находка с исходом «{VERDICTS[s.strongest][0]}»")
    if len(s.parts) > 1: out += ["  те же операции с другой стороны (второй раз не считаются):"] + [f"    {head(by_id[p['finding_id']])}" for p in s.parts[1:]]
    else: out.append(f"  находка {s.lead_id}")
    if s.related: out.append(f"  есть общие операции с историями: {', '.join(s.related)}")
    return "\n".join(out)


def listing(st: Stories, by_id: dict[str, ScenarioFinding]) -> str:
    t = st.totals; out = [f"Сценарии: историй {t['stories']}, находок {t['findings']}, разных операций {t['transactions']}.", NOT_PROOF]
    for v in ORDER:
        if rows := [s for s in st.items if s.strongest == v]: out += ["", f"{VERDICTS[v][0].upper()}: {VERDICTS[v][1]}.", ""] + [story(s, by_id) + "\n" for s in rows]
    if none := [f"{c} «{CATALOG[c].title}»" for c, n in t["by_code"].items() if not n]: out += ["", "Формы в файле не найдены: " + "; ".join(none) + "."]
    return "\n".join(out)


def operation(i: str, found: list[ScenarioFinding], absent: dict[str, str]) -> str:
    out = [f"Сценарии для операции {i}:"] + ([f"  {head(x)}" for x in found] or ["  ни один сценарий не найден"])
    return "\n".join(out + ["", "Почему не сработали остальные:"] + [f"  {c} «{CATALOG[c].title}»: {text}" for c, text in absent.items()])
