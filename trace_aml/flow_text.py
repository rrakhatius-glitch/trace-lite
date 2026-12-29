"""Пояснение пути C-04 для аналитика: операции, связи, границы, варианты, другие объяснения, вывод."""
from __future__ import annotations

from .contracts import FlowPath
from .m09_flow import TITLES, Flow, _hours, money

LEVEL = {"OBSERVED": "наблюдается в файле", "PROBABLE_LINK": "вероятная связь", "COMPATIBLE_SEQUENCE": "совместимая последовательность", "CONFIRMED": "подтверждено документом"}
TRUST = {"high": "высокая", "medium": "средняя", "low": "низкая"}


def _range(v) -> str:
    return money(v[0]) if v[0] == v[1] else f"от {money(v[0])} до {money(v[1])}"


def _models(c: dict | None) -> str:
    if c is None: return "учётные модели при таком остатке не определены"
    text = f"FIFO {_range(c['fifo'])}; LIFO {_range(c['lifo'])}; пропорция {money(c['pro_rata'])}"
    same = c["fifo"] == c["lifo"] == (c["pro_rata"],) * 2
    return text + (" — модели согласны" if same else " — модели расходятся: ответ зависит от того, какие деньги считать ушедшими первыми")


def timing_text(p: FlowPath) -> list[str]:
    """FR-2: три характеристики набора и причина расхождения."""
    t = p.timing; q = t["compatibility"]; f = lambda k: f"{_hours(t[k + '_s'])}, совместимость {q[k]:.2f}"
    out = [f"  полная длительность, от первого входа до последнего выхода: {f('full')} — от неё зависит сила набора", f"  окно синхронизации, от последнего входа до первого выхода: {f('sync')}", f"  средний разрыв с учётом сумм: {f('weighted')}"]
    if max(q.values()) - min(q.values()) < .1: return out + ["  характеристики согласны"]
    long = [f"входы собирались {_hours(t['collect_s'])}"] * (t["collect_s"] > 0) + [f"выплаты шли {_hours(t['payout_s'])}"] * (t["payout_s"] > 0)
    seen = " и ".join(["сколько собирались деньги"] * (t["collect_s"] > 0) + ["сколько шли выплаты"] * (t["payout_s"] > 0))
    return out + [f"  характеристики расходятся: {', '.join(long)}. Окно синхронизации не видит, {seen}. Какая характеристика полезнее, на размеченных данных не проверено"]


def conclusion(p: FlowPath) -> str:
    """Вывод не сильнее уровня связи и не называет деньги теми же самыми."""
    high = money(p.flow_upper)
    if p.kind == "return":
        text = f"Последовательность совместима с возвратом до {p.return_upper:.0%} суммы."
    else:
        text = f"{TITLES[p.kind].capitalize()}: по этому пути могло пройти до {high}."
    if p.flow_lower: return text + f" При указанных остатках не меньше {money(p.flow_lower)} связано при любом распределении."
    s = p.scenario
    own = f" Если бы остатки были наименьшими возможными, обязательными были бы {money(s['lower'])}." if s["lower"] else ""
    return text + " Обязательный объём — 0 ₸: может быть и другой источник." + own + " Что это те же деньги, по файлу доказать нельзя."


def explain(flow: Flow, path_id: str) -> str:
    p = flow.path[path_id]
    out = [f"{TITLES[p.kind].capitalize()} {p.path_id}", f"Уровень: {LEVEL[p.link_level]}. Уверенность: {TRUST[p.confidence]}. Совместимость: {p.strength:.2f} из 1, это не вероятность.", "", "Операции (факт из файла):"]
    out += [f"  {s['txn_id']}  {s['ts']}  {s['from']} → {s['to']}  {money(s['amount_minor'])}" for s in p.steps]
    if p.link_ids:
        out += ["", "Возможные связи (расчёт):"]
        for n in p.link_ids:
            x = flow.link[n]
            out += [f"  {x.in_txn} → {x.out_txn} на счёте {x.account_id}: {'; '.join(x.reasons)}. {LEVEL[x.link_level].capitalize()}, совместимость {x.compatibility:.2f}",
                    f"    границы: от {money(x.flow_lower)} до {money(x.flow_upper)}; при наименьшем остатке {money(x.scenario['opening'])} — {_range((x.scenario['lower'], x.scenario['upper']))}", f"    {_models(x.conventions)}"]
            if x.same_time_in: out.append(f"    вместе с одновременными входами: {_range(x.scenario['group'])} при наименьшем остатке; доля каждого неизвестна")
    out += ["", f"Весь путь: {_hours(p.duration_s)}, в начале {money(p.in_minor)}, в конце {money(p.out_minor)} ({p.passed_share:.1%}).", f"  связано при всех вариантах: {money(p.flow_lower)}; зависит от варианта: {money(p.flow_uncertain)}; наибольший объём: {money(p.flow_upper)}"]
    if p.conventions is not None: out.append(f"  {_models(p.conventions)}")
    if p.timing: out += ["", "Время набора (описание, на риск не влияет):"] + timing_text(p)
    if p.return_upper is not None: out.append(f"  возврат: до {p.return_upper:.1%} по всем веткам вместе; при полном смешивании денег {p.return_prorata:.1%}")
    out += ["", "Почему показан:"] + [f"  - {r}" for r in p.reasons] + ["Другие объяснения:"] + [f"  - {e['text']}" + (f" ({', '.join(e['source_transaction_ids'][:5])})" if e["source_transaction_ids"] else "") for e in p.explanations]
    out += ["Что опровергло бы связь (допущение):"] + [f"  - {b}" for b in p.breaks] + ["Ограничения:"] + [f"  - {x}" for x in p.limitations]
    if p.alternatives: out.append(f"Пути с теми же операциями, их суммы складывать нельзя: {', '.join(p.alternatives[:5])}" + (f" и ещё {len(p.alternatives) - 5}" if len(p.alternatives) > 5 else ""))
    return "\n".join(out + ["", "Вывод: " + conclusion(p)])
