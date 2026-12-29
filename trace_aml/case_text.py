"""Карточка дела простыми словами. Факты, версии, пробелы и решение человека показаны раздельно; числа берутся из дела."""
from __future__ import annotations

from .contracts import Case
from .m09_flow import money
from .m13_cases import OUTCOMES, REOPEN, SHORTCUT, STATUSES, told
from .scenario_catalog import VERDICTS

VERSION_STATUS = {"open": "открыта: доводов нет ни за, ни против", "plausible": "возможна", "supported": "подкреплена", "contested": "спорная", "rejected": "отклонена"}
SURE = {None: "", "low": ", основание одно", "medium": ", оснований несколько", "high": ", есть документ"}
STOP = {"STOP-A": "все версии получили окончательный статус", "STOP-B": "по файлу проверено всё, что могло изменить версии", "STOP-E": "данные противоречат друг другу"}
CHECK = {"answered": "ответ есть", "unanswered": "в файле ответа нет", "unavailable": "проверка недоступна"}
NOT_VERDICT = "Дело — повод и ход проверки, а не вывод о нарушении. Баллов риска здесь нет, решение принимает человек."


def line(c: Case) -> str:
    return f"{c.case_id}  {STATUSES[c.status]}  «{c.title}»  {VERDICTS[c.priority['verdict']][0]}, вошло {money(c.priority['entered_minor'])}, операций {len(c.transaction_ids)}" + (f", исполнитель {c.assignee}" if c.assignee else "")


def queue(rows: list[dict], cases: dict[frozenset, Case]) -> str:
    out = ["ОЧЕРЕДЬ: порядок M10, это не оценка риска"]
    for n, q in enumerate(rows, 1):
        case = cases.get(frozenset(q["transaction_ids"])); out += ["", f"{n}. {q['story_id']}  «{q['title']}» — {VERDICTS[q['verdict']][0]}", f"   ключевые счета: {', '.join(q['focus_accounts'])}; вошло {money(q['entered_minor'])}; {q['time_from']} — {q['time_to']}"]
        if case: out.append(f"   дело {case.case_id}: {STATUSES[case.status]}")
        if q["same_focus"]: out.append(f"   тот же ключевой счёт ещё в историях: {', '.join(q['same_focus'])}")
        if q["shared"]: out.append("   подсказка, общий второстепенный счёт: " + "; ".join(f"{', '.join(x['account_ids'])} — {x['story_id']}" for x in q["shared"][:3]) + (f" и ещё {len(q['shared']) - 3}" if len(q["shared"]) > 3 else ""))
    return "\n".join(out)


def card(c: Case, similar=(), tip: dict | None = None) -> str:
    out = [line(c), f"Версия дела {c.version}. {NOT_VERDICT}"]
    if c.goal: out.append(f"Цель: {c.goal}")
    out += ["", "СЧЕТА В ЭТИХ ОПЕРАЦИЯХ"] + [f"  {'*' if a['account_id'] in c.focus_accounts else ' '} {a['account_id']}  {a['role']}; получил {money(a['received_minor'])} ({a['received']}), отправил {money(a['sent_minor'])} ({a['sent']})" for a in sorted(c.accounts, key=lambda a: a["account_id"] not in c.focus_accounts)] + ["  * — ключевой счёт"]
    for r in c.related: out.append(f"  ключевой счёт {', '.join(sorted(set(r['focus_accounts']) & set(c.focus_accounts)))} есть и в другой истории: «{r['title']}», {r['time_from']}")
    for s in similar: out.append(f"  тот же ключевой счёт в деле {s['case_id']} ({STATUSES[s['status']]}): объединять ли их, решает человек")
    if c.checks: out += ["", "ПРОВЕРКИ"] + [f"  {k['code']} {k['question']} — {CHECK[k['status']]}. {k['text']}" for k in c.checks]
    say = {x["evidence_id"]: f"{told(x)} ({', '.join(x['core'][:5])}{' …' if len(x['core']) > 5 else ''}) [{x['evidence_id']}]" for x in c.evidence}
    for ep in c.episodes:
        hs = [h for h in c.hypotheses if h["episode"] == ep["episode"]]
        if not hs: continue
        out += ["", f"ВЕРСИИ об операциях {', '.join(ep['transaction_ids'][:12])}" + (f" и ещё {len(ep['transaction_ids']) - 12}" if len(ep["transaction_ids"]) > 12 else "")]
        for h in hs:
            out.append(f"  {h['type']}  {h['statement']} — {VERSION_STATUS[h['status']]}{SURE[h['confidence']]}")
            out += [f"      за: {say[i]}" for i in h["supporting"]] if h["type"] != "H-INSUFF" else []
            out += [f"      против: {say[i]}" for i in h["contradicting"]]
            out += [f"      неизвестно: {t}" for t in h["missing"]]
            if h["status"] not in ("rejected",) and h["type"] != "H-INSUFF": out.append(f"      опровергло бы: {h['refuted_by']}")
    answered = {a["request_id"]: a for a in c.answers}
    if c.requests:
        out += ["", "ЧТО ЗАПРОСИТЬ ВНЕ ФАЙЛА"]
        for q in c.requests:
            a = answered.get(q["request_id"]); out += [f"  {q['request_id']}  {q['question']}", f"      {q['why']}"]
            if a: out.append(f"      ОТВЕТ ({a['reason']}): {money(a['minor']) if a['minor'] is not None else a['text']}. Программа документ не проверяла." + (f" {a['effect']['text']}" if a["effect"] else ""))
        if c.joint: out.append(f"  {c.joint['text']}")
    if c.stop_reason: out += ["", f"ОСТАНОВКА {c.stop_reason}: {STOP.get(c.stop_reason, 'см. причину')}"]
    if c.decisions: out += ["", "РЕШЕНИЯ"] + [f"  {d['at']}  {d['by']}: " + (OUTCOMES[d["outcome"]] if d["outcome"] else SHORTCUT[d["cause"]]) + f" — {d['reason']}" + (f"; основания: {', '.join(d['evidence_ids'])}" if d["evidence_ids"] else "") + f"; человек видел версию {d['seen_version']}" for d in c.decisions] + ["  Проверка вторым лицом не проводилась."]
    if c.comments: out += ["", "ЗАМЕТКИ"] + [f"  {x['at']}  {x['by']}: {x['reason']}" for x in c.comments]
    out += ["", "ДАЛЬШЕ"]
    if tip: out.append((f"  предложение программы: {tip['ranking'][0]['question']}" + (f" [{tip['ranking'][0]['request_id']}]" if tip["ranking"][0]["request_id"] else "")) if tip["ranking"] else f"  {tip['stop']['text']}"); out.append(f"  почему и что ещё полезно: case next {c.case_id}")
    if tip and not tip["ranking"] and c.status == "needs_more_data" and tip["stop"]["code"] != "STOP-E": return "\n".join(out + [f"  пересчитать дело с ответами: case investigate {c.case_id} --file файл.csv"])
    return "\n".join(out + [f"  {NEXT[c.status].format(id=c.case_id, v=c.version)}"])


NEXT = {
    "new": "взять в работу: case take {id} --actor имя --reason \"…\"", "in_review": "начать проверку: case investigate {id} --file файл.csv --goal \"…\"; дубль закрывают так: case close {id} --cause duplicate --reason \"…\"",
    "evidence_gathering": "продолжить проверку: case investigate {id} --file файл.csv", "hypothesis_testing": "продолжить проверку: case investigate {id} --file файл.csv",
    "needs_more_data": "записать ответ: case answer {id} --request req_… --balance сумма (или --yes, --no, --text \"…\") --reason источник, затем case investigate; если данных не будет: case no-data {id} --reason \"…\"",
    "ready_for_review": "решение: case close {id} --outcome …  --evidence evd_… --seen {v} --reason \"…\"; вернуть на проверку: case back {id} --reason \"…\"",
    "closed": "открыть снова: case reopen {id} --cause " + "|".join(REOPEN) + " --reason \"…\"", "reopened": "взять в работу: case take {id} --actor имя --reason \"…\""}


def history(events) -> str:
    who = {"human": "человек", "system": "программа", "ai": "ИИ"}
    return "\n".join([f"{e.ts}  {who[e.actor_type]} {e.actor_id}  {'ОТКАЗ' if e.action == 'denied' else e.action}: {e.reason}" for e in events])
