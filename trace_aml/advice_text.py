"""Совет M14 простыми словами."""
from __future__ import annotations

from .m14_orchestrator import WEIGHT

STATUS = {"open": "открыта", "plausible": "возможна", "supported": "подкреплена", "contested": "спорная", "rejected": "отклонена", "unexplained": "не объяснён", "explained": "объяснён"}
FAMILY = {"FLOW": "движение денег", "TEMPO": "темп", "STRUCT": "суммы у порога", "AMOUNT": "необычная сумма", "DORMANCY": "перерыв", "DOC": "документ", "CONTEXT": "контекст"}
CHOICE = {"clear": "Этот вопрос не уступает остальным ни по одному признаку и выигрывает хотя бы по одному.", "only": "Других полезных вопросов нет.", "blocking": "Это нужно решить до остальных вопросов.",
          "by_convention": "Бесспорно лучшего вопроса нет: у каждого из первых своё преимущество. Порядок между ними — соглашение: сначала вопросы, способные изменить версии, а не только сумму; среди них — полезный при любом ответе, затем данные самого банка, затем более сильное последствие, затем меньший порог."}
DONE = {"yes": "да", "no": "нет", "unclear": "ответ неясен, вывода из него нет", "contradiction": "противоречит файлу или другому ответу"}


def effect(e: dict) -> str:
    if e["level"] == "amount": return f"{e['type']}: {e['note']}"
    a, b = e["before"], e["after"]; more = [FAMILY[f] for f in b["against"] if f not in a["against"]]
    return f"{e['type']} «{e['statement'].rstrip('.')}»: " + (f"{STATUS[a['status']]} → {STATUS[b['status']]}" if a["status"] != b["status"] else f"статус прежний ({STATUS[a['status']]})") + (f", новый довод против: {', '.join(more)}" if more else "")


def advice(a: dict) -> str:
    out = []
    if a["ranking"]:
        q = a["ranking"][0]; out += ["СЛЕДУЮЩИЙ ШАГ" + (f"  {q['request_id']}" if q["request_id"] else ""), f"  {q['question']}", *([f"  Речь об операциях: {', '.join(q['transaction_ids'][:12])}{' …' if len(q['transaction_ids']) > 12 else ''}"] if q["kind"] == "document" else []), "", "Почему сейчас", f"  {q['why']}"]
        if q["outcomes"]:
            out.append(f"  Вопрос {WEIGHT[q['consequence']]}; " + ("полезен при любом ответе." if q["any_answer_helps"] else "полезен не при любом ответе.")); out += [f"  {CHOICE[a['choice']]}", "", "Какие версии затрагивает"]
            for x in q["outcomes"]: out += [f"  Ответ «{x['answer']}»:"] + ([f"    {t}" for t in dict.fromkeys(map(effect, x["effects"]))] or ["    ничего не изменит. Это не довод в пользу подозрения."])
            out += ["", "Что уже известно"] + ([f"  {f['side']} {f['type']}: {f['text']} [{f['evidence_id']}]" for f in q["facts"]] or ["  доводов по этим версиям в файле нет"])
            out += ["", "Что нужно", f"  {q['needs']}. Источник: {q['source']}.", "", "Останется неизвестным"] + [f"  {t}" for t in q["remains"]]
            out += ["", "Обычные объяснения", f"  {'; '.join(q['alternatives'])}"]
        else: out.append(f"  {CHOICE[a['choice']]}")
        if a["ranking"][1:]: out += ["", "ДРУГИЕ ПОЛЕЗНЫЕ ВОПРОСЫ"] + [f"  {q['request_id']}  {q['question']}\n      {WEIGHT[q['consequence']]}; " + ("при любом ответе" if q["any_answer_helps"] else "не при любом ответе") + ("; не хуже первого" if q["request_id"] in a["rivals"] else "") for q in a["ranking"][1:]]
    else: out += [f"СЛЕДУЮЩЕГО ВОПРОСА НЕТ ({a['stop']['code']})", f"  {a['stop']['text']}"]
    if a["conditional"]: out += ["", "ВЕРСИИ, ЕСЛИ ОТВЕТЫ ВЕРНЫ (документы программа не проверяла, статусы в деле не изменены)"] + [f"  {p['type']}  {p['statement']} — {STATUS[p['status']]}" + (f"; против: {', '.join(FAMILY[f] for f in p['against'])}" if p["against"] else "") for p in a["picture"]]
    if a["done"]: out += ["", "УЖЕ СПРОШЕНО"] + [f"  {d['request_id']}  {d['question']} — {DONE.get(d['result'], d['result'])} ({d['source']})" for d in a["done"]]
    if a["set_aside"]: out += ["", "СПРАШИВАТЬ НЕ НУЖНО"] + [f"  {d['request_id']}  {d['question']} — {d['reason']}" for d in a["set_aside"]]
    if a["unavailable"]: out += ["", "НЕДОСТУПНЫЕ ПРОВЕРКИ"] + [f"  {d['code']}  {d['text']}" for d in a["unavailable"]]
    return "\n".join(out)
