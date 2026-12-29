"""Карточка доказательства простыми словами: ответы на четырнадцать вопросов STEP-6_PLAN, 20.1. Числа берутся из записи и не пересчитываются."""
from __future__ import annotations

from collections import Counter

from .contracts import Evidence
from .evidence_links import RELATIONS, pairs
from .m09_flow import money
from .m12_evidence import EvidenceSet

STATUS = {"pending": "проверена не полностью", "verified": "проверена", "rejected": "отклонена проверкой"}
CURRENT = {"current": "относится к текущему анализу", "not_current": "не относится к текущему анализу"}
VERIFIED = "«Проверена» значит, что ссылки и расчёт верны. Подозрение это не подтверждает."
ROLE = {"supports": "за", "contradicts": "против", "context": "справка", "unknown": "неизвестно"}
SLICE = {"as_of": "на момент", "retro": "по всему файлу", None: "срез не применяется"}
OPS = {"step": "операции", "history": "сравнивались с", "funding": "откуда могли прийти деньги", "rival": "другие возможные источники"}
STATE = {"ok": "посчитано", "insufficient_data": "посчитать нельзя: мало данных", "not_applicable": "посчитать нельзя: неприменимо", "not_computed": "не рассчитывалось", "error": "расчёт завершился ошибкой"}
CHANGE = {"dataset_replaced": "заменён набор", "input_changed": "изменились строки этого вывода", "algorithm_changed": "изменился код", "formula_changed": "изменилась формула", "params_changed": "изменились настройки", "source_result_changed": "изменился исходный результат", "slice_changed": "другой момент среза",
          "environment_changed": "другая версия библиотек", "value_changed": "изменилось значение", "gone": "в новом запуске такого вывода нет"}
KIND = {"calculation": "расчёт", "source_row": "строка файла", "document": "документ", "analyst_note": "заметка аналитика"}
MODEL = {"bounds": "границы", "fifo": "FIFO", "lifo": "LIFO", "pro_rata": "пропорция", "single": "одна модель"}
CAP = 20


def _list(ids) -> str: return ", ".join(ids[:CAP]) + (f" и ещё {len(ids) - CAP}" if len(ids) > CAP else "")
def _lines(rows, none: str) -> list[str]: return [f"  - {r}" for r in rows] or [f"  {none}"]


def _number(e: Evidence, v) -> str: return "—" if v is None else money(v) if e.unit == "KZT_minor" else f"{v:.6g}"


def value(e: Evidence) -> str:
    if e.kind != "calculation": return KIND[e.kind]
    if e.value_status != "ok": return STATE[e.value_status]
    if e.unit == "flag": return "да" if e.value else "нет"
    limits = f"от {_number(e, e.lower)} до {_number(e, e.upper)}" if e.lower is not None and not e.value == e.lower == e.upper else ""
    return _number(e, e.value) + (f" ({limits})" if limits else "") if e.value is not None else limits


def head(e: Evidence) -> str:
    return f"{e.evidence_id}  {KIND[e.kind]}" + (f", {e.metric}, {MODEL[e.model]}, {SLICE[e.time_slice]}" + (f" {e.cut_ts}" if e.cut_ts else "") if e.kind == "calculation" else "") + f" — {STATUS[e.verification['status']]}"


def card(i: str, s: EvidenceSet, select=None, versions: list[Evidence] = (), events: list[dict] = ()) -> str:
    """s — набор, в котором есть сама запись, её источники и утверждения; versions и events есть, если запись взята из базы."""
    e = s.records[i]; v, c = e.verification, e.currency; mine = [r for r in s.roles if r.evidence_id == i]; about = s.of_claim(i)
    out = [head(e), "", e.statement, f"Значение: {value(e)}", f"Можно считать доводом: {'да' if e.countable else 'нет'} — {e.countable_reason}"]
    out += [f"Роль: {ROLE[r.role]} — для «{s.records[r.claim_id].statement}» ({r.claim_id})" for r in mine]
    out += ["", "ОПЕРАЦИИ"] + [f"  {OPS[k]}: {_list(x)}" for k, x in e.operations.items()]
    for x in e.scopes: out.append(f"  выборка «{x['text']}»: {x['count']}" + (f", показаны последние {len(x['shown'])}" if x["count"] > len(x["shown"]) else "") + "".join(f"; не вошло {d['count']} ({d['reason']})" for d in x["excluded"]))
    out += ["", "ФОРМУЛА", f"  {e.formula_id}, модуль {e.module_id}" if e.formula_id else "  расчёта нет"]
    out += ["", "ВЕРСИЯ", f"  модуль {e.algo_version}, формула {e.formula_version}, код {e.code_hash[:12]}, библиотеки {', '.join(f'{k} {x}' for k, x in (s.run['environment'] or {}).items())}" if e.code_hash else "  не применяется", f"  маршрут {e.route_id or '—'}, расчёт {e.calc_id or '—'}, запуск {e.run_id or '—'}"]
    params = next((m["params"] for m in (s.run["manifest"] or {}).get("modules", ()) if m["module_id"] == e.module_id), None)
    out += ["", "ПАРАМЕТРЫ", f"  хэш {e.params_hash[:12]}; " + "; ".join(f"{k} = {x}" for k, x in params.items()) if e.params_hash and params else f"  хэш {e.params_hash[:12]}" if e.params_hash else "  настроек нет"]
    result = {k["code"]: k for k in v["checks"]}; say = dict(**{"pass": "совпало", "fail": "НЕ СОВПАЛО", "not_possible": "проверить не удалось", "not_applicable": "не применяется"})
    out += ["", "ПОВТОР"] + ([f"  повтор запуска: {say[result['V-03б']['result']]}" + (f" ({result['V-03б']['text']})" if result["V-03б"]["text"] else "")] if "V-03б" in result else ["  не выполнялся"]) + ([f"  отдельная формула от строк файла: {say[result['V-03в']['result']]}" + (f" ({result['V-03в']['text']})" if result["V-03в"]["text"] else "")] if "V-03в" in result else [])
    out += ["", "ЧТО БЫЛО ИЗВЕСТНО", f"  {SLICE[e.time_slice]}" + (f" {e.cut_ts}: более поздних операций расчёт не видел" if e.cut_ts else ""), f"  вход {(e.input_hash or e.content_hash)[:12]}"]
    unknown = [x.statement for r, x in about if r.role == "unknown"]
    out += ["", "ЧЕГО НЕТ"] + _lines([*e.missing, *(f"неизвестно: {t}" for t in unknown)], "пробелов не записано") + [f"  - {x['name']}: {STATE[x['status']]}" + (f" — {x['reason']}" if x["reason"] else "") for x in e.siblings if x["status"] != "ok"]
    near = [f"{x['name']}" for x in e.siblings if x["status"] == "ok"]
    out += ["", "ОГРАНИЧЕНИЯ"] + _lines([*(x["text"] for x in e.uncertainty), *e.limitations], "не записаны") + ([f"  рядом посчитаны и другие варианты: {', '.join(near)}; ни один не выбран"] if near else []) + ([f"  замечание к строке {x['transaction_id']}: {x['text']} (на вывод не влияет)" for x in e.data_quality[:CAP]])
    if e.confidence: out.append(f"  совместимость связи: {dict(low='низкая', medium='средняя', high='высокая')[e.confidence]} — {e.confidence_basis}. Это не вероятность.")
    out += ["", "ДРУГИЕ ОБЪЯСНЕНИЯ"] + _lines(e.alternatives, "не записаны: запись ничего не утверждает о причинах")
    against = [f"{x.statement} ({x.evidence_id})" for r, x in about if r.role == "contradicts"]
    out += ["", "ЧТО ПРОТИВ"] + _lines(against, "обычных объяснений в файле не найдено; это не довод «за»" if about else "запись не утверждение: возражения ищутся к находке")
    if about: out += ["  за:"] + _lines([f"{x.statement} ({x.evidence_id})" for r, x in about if r.role == "supports"], "нет")
    group = [x for r, x in about if x.countable] if about else [e, *(x for r in mine for q, x in s.of_claim(r.claim_id) if x.countable and x.evidence_id != i)]
    out += ["", "ПЕРЕСЕЧЕНИЯ", f"  ключ операций {e.data_key}, вместе с семейством {e.signal_family} — {e.origin_key}"]
    found = [p for p in pairs(group[:CAP], s.records, select) if about or i in p[:2]]
    out += [f"  {a} и {b}: {r.text}; операций {r.first} и {r.second}, общих {r.common}" + (f"; также: {'; '.join(RELATIONS[k] for k in r.also)}" if r.also else "") for a, b, r in found] or ["  сравнивать не с чем"]
    if found: out.append("  Разные семейства сами по себе независимости не означают.")
    out += ["", "ЧТО ИЗМЕНИЛОСЬ", f"  {CURRENT[c['status']]}: {c['reason']}"] + [f"  - {CHANGE[x]}" for x in c["changes"]] + ([f"  преемник {c['successor_id']}"] if c["successor_id"] else []) + [f"  другая версия {x.evidence_id}: {value(x)}, запуск {x.run_id}, {CURRENT[x.currency['status']]}" for x in versions if x.evidence_id != i]
    counts = Counter(k["result"] for k in v["checks"])
    out += ["", "ПОЧЕМУ ТАКОЙ СТАТУС", f"  {STATUS[v['status']]}: {v['reason']}"] + ([f"  проверок пройдено {counts['pass']}, не применяются {counts['not_applicable']}, не удалось {counts['not_possible']}, не совпало {counts['fail']}"] if v["checks"] else []) + ([f"  {VERIFIED}"] if v["status"] == "verified" else []) + [f"  {x['at']}  {x['state']}: {x['reason']}" for x in events]
    out += ["", "ПУТЬ ДО СТРОК ФАЙЛА"] + [f"  {t}: строка {r['line']}, хэш {r['hash'][:12]}" for t, r in list(s.run["source_rows"].items()) if t in e.operations.get("step", ())][:CAP] + [f"  источник {x['type']} {x['id']}" + (f", часть {x['part']}" if x["part"] else "") + (f" → {x['evidence_id']}" if x["evidence_id"] else "") for x in e.sources]
    return "\n".join(out + [f"  файл SHA-256 {s.run['sha256']}"])


def summary(s: EvidenceSet, verdicts: dict[str, dict]) -> str:
    n, t = Counter(e.kind for e in s.records.values()), Counter(v["status"] for v in verdicts.values()); r = Counter(x.role for x in s.roles); a = Counter(x.status for x in s.absent)
    out = [f"Доказательства: записей {len(s.records)} — расчётов {n['calculation']}, строк файла {n['source_row']}", "  проверка: " + ", ".join(f"{STATUS[k]} — {t[k]}" for k in STATUS if t[k])]
    out += [f"  роли у находок: за — {r['supports']}, против — {r['contradicts']}, справка — {r['context']}, неизвестно — {r['unknown']}", f"  результата нет: не рассчитывалось — {a['not_computed']}, ошибок сборки — {a['error']}", f"  {VERIFIED}"]
    waiting = Counter(v["reason"] for v in verdicts.values() if v["status"] != "verified")
    return "\n".join(out + [f"  не подтверждено {k}: {x}" for x, k in waiting.most_common(5)] + [f"  ошибка сборки {x.source_type} {x.source_id}: {x.reason}" for x in s.errors[:5]])


def saved(x: dict) -> str:
    out = [f"База: добавлено записей {x['added']}, уже было {x['repeated']}"]
    if x["conflicts"]: out.append(f"  разные числа у одного расчёта, отклонено: {len(x['conflicts'])}")
    if x["opened"]: out.append(f"  запуск {x['run_id']} стал текущим: у этого набора он первый")
    elif x["current"]: out.append(f"  запуск {x['run_id']} текущий")
    else: out += [f"  запуск {x['run_id']} сохранён рядом, текущим остаётся {x['compared_with']}", *(f"  {t}" for t in steps(x["steps"])), "  сделать новый запуск текущим: --make-current --reason \"причина\""]
    return "\n".join(out)


def steps(rows) -> list[str]:
    n = Counter("новый вывод" if x.old is None else " + ".join(CHANGE[c] for c in x.changes) or "без изменений" for x in rows)
    return [f"{k}: {v}" for k, v in n.most_common()]

