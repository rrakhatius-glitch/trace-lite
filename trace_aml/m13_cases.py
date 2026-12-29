"""M13. Дела: от находок M10 к проверке, запросу недостающих данных и решению человека. AI_INVESTIGATION_SPEC, раздел 8.

Программа собирает доказательства M12, считает статусы версий и останавливается там, где файл больше ничего не скажет.
Закрывает и открывает дело только человек. Балла риска здесь нет. Все действия — события журнала M17 (case_log.py).
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .case_log import Actor, CaseError, CaseLog, state_hash
from .contracts import Case, Hypothesis, check, plain
from .evidence_checks import REPLAY_LIMIT, Checker
from .evidence_store import Store
from .hypotheses import OF_SCENARIO, SUSPICIOUS, assess
from .identity import hash_json
from .m02_normalization import span
from .m03_quality import ledger
from .m09_flow import money, reconstruct
from .m12_evidence import Builder
from .scenario_catalog import CATALOG, ORDER, VERDICTS
from .stories import core

MODULE, VERSION = "M13", "1.0.0"
STATUSES = {"new": "новое", "in_review": "на рассмотрении", "evidence_gathering": "сбор доказательств", "hypothesis_testing": "сравнение версий", "needs_more_data": "нужны внешние данные",
            "ready_for_review": "готово к решению", "closed": "закрыто", "reopened": "открыто снова"}
TRANSITIONS = {                                       # кто может; всё, чего здесь нет, запрещено
    ("new", "in_review"): "human", ("in_review", "evidence_gathering"): "human", ("in_review", "closed"): "human", ("evidence_gathering", "hypothesis_testing"): "system", ("evidence_gathering", "needs_more_data"): "system",
    ("hypothesis_testing", "evidence_gathering"): "system", ("hypothesis_testing", "needs_more_data"): "system", ("hypothesis_testing", "ready_for_review"): "system", ("needs_more_data", "evidence_gathering"): "human",
    ("needs_more_data", "ready_for_review"): "human", ("ready_for_review", "closed"): "human", ("ready_for_review", "evidence_gathering"): "human", ("closed", "reopened"): "human", ("reopened", "in_review"): "human"}
OUTCOMES = {"needs_info": "нужны сведения", "no_concern": "вопросов нет", "monitor": "наблюдать", "escalate": "передать на углублённую проверку"}
REOPEN = {"new_operations": "новые операции", "document": "документ", "calculation_error": "ошибка расчёта", "complaint": "жалоба"}
SHORTCUT = {"duplicate": "дубль", "mistake": "ошибочное дело"}
STOPS = ("STOP-A", "STOP-B", "STOP-C", "STOP-D", "STOP-F", "STOP-G")
ROUNDS = 3                                            # столько раз программа может вернуться к сбору: AI, 8.2
CHECKS = {"CH-01": "Хватает ли данных", "CH-02": "Необычно ли это для счёта", "CH-03": "Были ли такие платежи раньше", "CH-04": "Куда могли уйти деньги", "CH-05": "Однозначна ли связь денег", "CH-06": "Есть ли возврат",
          "CH-07": "Роль счёта и соседей", "CH-08": "Зависит ли балл от одного порога", "CH-09": "Когда это можно было заметить"}
ANSWERS = {                                           # какие показатели отвечают на проверку
    "CH-02": "unusual_amount ti1_dependent amount_z amount_z_no_episode never_so_many no_similar_days activity_grew burst_similar_days activity_count_ratio quicker_than_usual".split(),
    "CH-03": "new_payee new_payees new_payers new_payer new_intermediaries no_such_before known_or_popular mutual_payments known_payers same_people payees_paid_before same_series known_payees known_payee such_sums same_pairs repeat_interval_days usual_bursts".split(),
    "CH-04": "compatibility most_forwarded equal_retention synchronous payees_forwarded many_payers".split(), "CH-05": ["linked_amount"], "CH-06": "return_share fast_circle little_foreign".split(),
    "CH-07": "many_sides popular_receiver popular_receivers shop single_funding several_payees different_days small_part".split()}
PC = Actor("system", "trace_aml")
who_names = {"human": "только человек", "system": "только программа"}


def told(x: dict) -> str:
    """Текст доказательства вместе с ответом: «нет» не должно читаться как утверждение."""
    return ("нет: " if x["unit"] == "flag" and x["value"] == 0 and x["value_status"] == "ok" else "") + x["statement"]


# --- счета и предмет дела
def account_roles(ds, ops) -> list[dict]:
    """Что делал каждый счёт внутри этих операций. Порядок — только по времени, номера операций его не заменяют."""
    rows = defaultdict(lambda: dict(got=[], sent=[]))
    for i in ops:
        t = ds.by_id[i]; rows[t.receiver_account_id]["got"].append(t); rows[t.sender_account_id]["sent"].append(t)
    out = []
    for a, r in sorted(rows.items()):
        pairs = [(span(x), span(y)) for x in r["got"] for y in r["sent"] if x is not y]
        after, before, unclear = any(x[1] <= y[0] for x, y in pairs), any(y[1] <= x[0] for x, y in pairs), any(x[1] > y[0] and y[1] > x[0] for x, y in pairs)
        role = "отправитель" if not r["got"] else "получатель" if not r["sent"] else "посредник" if after else "отправитель, который позже сам получил перевод" if before and not unclear else "получал и отправлял, порядок неизвестен"
        amount = lambda v: sum(t.amount_minor for t in v)
        out.append(dict(account_id=a, role=role, received_minor=amount(r["got"]), sent_minor=amount(r["sent"]), received=len(r["got"]), sent=len(r["sent"])))
    return out


def focus_of(f) -> list[str]:
    """Ключевые счета находки: те, о чьём поведении она говорит. Остальные стороны — связанные."""
    if f.subject_type == "account": return [f.subject_id]
    s = [x for x in f.steps if x["role"] != "начало истории"]
    if f.code == "СЦ-1": return sorted({x["to"] for x in s} & {x["from"] for x in s})
    if f.code == "СЦ-3": return sorted({x["to"] for x in s if x["role"] == "сбор"})
    if f.code == "СЦ-8": return sorted({x["from"] for x in s if x["role"] == "веер"} | {x["to"] for x in s if x["role"] == "сбор"})
    return [s[0]["from"]]                             # СЦ-2 — кому вернулось; СЦ-4…7 — чьи расходы


def _story(run, story_id: str):
    s = next((x for x in run.scenarios.stories.items if x.story_id == story_id), None)
    if s is None: raise CaseError(f"Истории «{story_id}» в этом запуске нет. Список: --scenarios или case queue.")
    return s


def queue(run) -> list[dict]:
    """Истории по порядку M10 с ключевыми счетами. same_focus — тот же ключевой счёт; shared — общий второстепенный, это только подсказка."""
    items = run.scenarios.stories.items; focus = {s.story_id: focus_of(run.scenarios.by_id[s.lead_id]) for s in items}
    return [dict(story_id=s.story_id, title=CATALOG[run.scenarios.by_id[s.lead_id].code].title, verdict=s.strongest, entered_minor=s.entered_minor, time_from=s.time_from, time_to=s.time_to, focus_accounts=focus[s.story_id], transaction_ids=list(s.transaction_ids),
                 same_focus=[x.story_id for x in items if x is not s and set(focus[x.story_id]) & set(focus[s.story_id])],
                 shared=[dict(story_id=x.story_id, account_ids=sorted(set(x.account_ids) & set(s.account_ids))) for x in items if x is not s and set(x.account_ids) & set(s.account_ids) and not set(focus[x.story_id]) & set(focus[s.story_id])]) for s in items]


def subject(run, *story_ids: str) -> dict:
    """Предмет дела. Несколько историй объединяет только человек, назвав их сам."""
    if not story_ids: raise CaseError("Не названа ни одна история.")
    stories = [_story(run, i) for i in dict.fromkeys(story_ids)]; rows = {x["story_id"]: x for x in queue(run)}; by = run.scenarios.by_id
    order = lambda ops: sorted(ops, key=lambda i: (span(run.dataset.by_id[i]), i)); ops = order({i for s in stories for i in s.transaction_ids}); focus = sorted({a for s in stories for a in rows[s.story_id]["focus_accounts"]})
    near = [rows[k] for k in dict.fromkeys(k for s in stories for k in rows[s.story_id]["same_focus"]) if k not in story_ids]
    return dict(title=f"{rows[stories[0].story_id]['title']}: {', '.join(focus[:3])}" + (" и другие" if len(focus) > 3 else ""), focus_accounts=focus, account_ids=sorted({a for s in stories for a in s.account_ids}), transaction_ids=ops,
                accounts=account_roles(run.dataset, ops), priority=dict(verdict=min((s.strongest for s in stories), key=ORDER.index), entered_minor=sum(s.entered_minor for s in stories)),
                episodes=[dict(episode="ep_" + hash_json(sorted(s.transaction_ids))[:16], codes=sorted({p["code"] for p in s.parts}), transaction_ids=list(s.transaction_ids), time_from=s.time_from, time_to=s.time_to,
                               noticed=sorted({by[k].cut_ts for f in s.finding_ids for k in by[f].first_seen})) for s in stories],
                related=[dict(title=x["title"], transaction_ids=x["transaction_ids"], focus_accounts=x["focus_accounts"], time_from=x["time_from"]) for x in near], dataset_id=run.dataset.dataset_id, run_id=run.run_id)


# --- чего не хватает и что изменил бы ответ
def _before(ds, account: str, moment: int) -> int:
    """Сколько файл добавил на счёт до этого момента, тиыны."""
    return sum(t.amount_minor for t in ds.incoming(account) if span(t)[1] <= moment) - sum(t.amount_minor for t in ds.outgoing(account) if span(t)[1] <= moment)


def _blurred(ds, account: str, moment: int) -> bool: return any(span(t)[0] < moment < span(t)[1] for t in (*ds.incoming(account), *ds.outgoing(account)))


def _need_own(ds, account: str, ins, outs) -> int | None:
    """Наименьший остаток на начало файла, при котором расходы outs могли обойтись без поступлений ins. Границу даёт формула M09, здесь только поиск её нуля."""
    low = ledger(ds, account).need_min; free = lambda v: ledger(ds, account, v).group(set(ins), set(outs))[0] == 0
    if free(low): return None
    high = low + sum(ds.by_id[o].amount_minor for o in outs)
    while not free(high): low, high = high, high * 2
    while high - low > 1: mid = (low + high) // 2; low, high = (low, mid) if free(mid) else (mid, high)
    return high


PAIRS = {                                             # чего M10 не смог узнать из истории файла: о каких платежах спросить
    "new_payers": ("Платили ли раньше эти счета счёту {to}?", "сбор"), "new_payees": ("Платил ли счёт {who} раньше этим получателям?", ""), "new_intermediaries": ("Платил ли счёт {who} раньше этим счетам?", "first"),
    "new_payee": ("Платил ли счёт {who} счёту {to} раньше?", "last"), "no_such_before": ("Делал ли счёт {who} раньше такие же платежи счёту {to}?", "")}


def _relation(run, f) -> dict | None:
    """Вопрос о прежних отношениях, если в файле мало прошлых операций. Когда история есть, на него уже ответил M10."""
    code = next((k for k in PAIRS if any(x["code"] == k and x["state"] == "unknown" for x in f.facts)), None)
    if code is None: return None
    steps = [x for x in f.steps if x["role"] != "начало истории"]; text, part = PAIRS[code]; got, sent = {x["to"] for x in steps}, {x["from"] for x in steps}
    about = [x for x in steps if x["role"] == "сбор"] if part == "сбор" else [x for x in steps if x["from"] == steps[0]["from"]] if part == "first" else [x for x in steps if x["to"] == steps[-1]["to"] and x["from"] in got] if part == "last" else [x for x in steps if x["from"] == (f.subject_id if f.subject_id in sent else steps[0]["from"])]
    if not about: return None
    name = lambda v: ", ".join(sorted(v)[:12]) + (f" и ещё {len(v) - 12}" if len(v) > 12 else ""); who, to = {x["from"] for x in about}, {x["to"] for x in about}; start = min(x["ts"] for x in steps)
    listed = {"new_payers": who, "new_payees": to, "new_intermediaries": to}.get(code)
    return dict(kind="relation", codes=[f.code], transaction_ids=[x["txn_id"] for x in about], accounts=sorted(who | to), moment=start, question=text.format(who=name(who), to=name(to)) + (f" Речь о счетах: {name(listed)}." if listed else "") + f" Нужны операции до {start}, которых нет в файле.",
                why="В файле слишком мало прошлых операций, чтобы отличить первое знакомство от обычных отношений.")


def requests(run, findings) -> list[dict]:
    """Точные вопросы к тем, у кого есть данные вне файла. Порог остатка следует из границ M09, а не назначается."""
    ds, links, groups, out = run.dataset, run.flow.link, defaultdict(dict), []; order = lambda i: (span(ds.by_id[i]), i)
    full = lambda **q: dict(dict(account_id=None, before_txn=None, moment=None, threshold_minor=None, least_minor=None, links=[], groups=[], codes=[], transaction_ids=[], accounts=[]), **q)
    for f in findings:
        mine = defaultdict(list)
        for k in f.link_ids: mine[links[k].account_id].append(links[k])
        for a, xs in mine.items():
            ins, outs = tuple(sorted({x.in_txn for x in xs}, key=order)), tuple(sorted({x.out_txn for x in xs}, key=order)); groups[a, ins[0]].setdefault((ins, outs), []).extend(xs)
    for (a, i), sets in sorted(groups.items(), key=lambda r: (order(r[0][1]), r[0])):
        t = ds.by_id[i]; moment = span(t)[0]; own = {k: _need_own(ds, a, *k) for k in sets}
        if _blurred(ds, a, moment) or all(v is None for v in own.values()): continue     # запись без секунд накрывает этот момент, или связь необязательна при любом остатке
        net, least = _before(ds, a, moment), ledger(ds, a).need_min; rows = [dict(in_txns=list(k[0]), out_txns=list(k[1]), threshold_minor=v + net) for k, v in sorted(own.items()) if v is not None]
        pairs = {(x.in_txn, x.out_txn): dict(in_txn=x.in_txn, out_txn=x.out_txn, in_minor=x.in_minor, out_minor=x.out_minor) for k in own if own[k] is not None for x in sets[k]}
        top = max(r["threshold_minor"] for r in rows); many = max(len(r["in_txns"]) for r in rows)
        out.append(full(request_id="req_" + hash_json(["balance", ds.dataset_id, a, i])[:12], kind="balance", account_id=a, before_txn=i, moment=t.ts_local, threshold_minor=top, least_minor=least + net, links=[pairs[k] for k in sorted(pairs)], groups=rows, accounts=[a], transaction_ids=sorted({x for r in rows for x in (*r["in_txns"], *r["out_txns"])}, key=order),
                        question=f"Сколько было на счёте {a} перед операцией {i} ({t.ts_local})?",
                        why=f"Если не меньше {money(top)}, расход мог обойтись без {'этого поступления' if many == 1 else f'этих поступлений ({many})'}. Если меньше, часть расхода обязательно оплачена {'им' if many == 1 else 'ими'}." + (f" Меньше {money(least + net)} быть не могло: не хватило бы на расходы из файла." if least + net > 0 else "")))
    seen = {}
    for f in findings:
        if f.verdict != "ordinary" and (q := _relation(run, f)): q = seen.setdefault((q["question"]), q); q["codes"] = sorted({*q["codes"], f.code})
    out += [full(request_id="req_" + hash_json(["relation", ds.dataset_id, q["question"]])[:12], **q) for q in seen.values()]; asked = any(q["kind"] == "balance" for q in out)
    for code in dict.fromkeys(f.code for f in findings if f.verdict != "ordinary"):
        papers = [x for x in CATALOG[code].refutes if "остат" not in x or not asked]; ops = sorted({s["txn_id"] for f in findings if f.code == code for s in f.steps})
        if papers: out.append(full(request_id="req_" + hash_json(["document", ds.dataset_id, code, ops])[:12], kind="document", codes=[code], transaction_ids=sorted({i for f in findings if f.code == code for i in core(f)}, key=order),
                                   question=f"Есть ли что-нибудь из этого: {'; '.join(papers)}?", why=f"Это опровергло бы сценарий «{CATALOG[code].title}»."))
    return out


def balance_effect(run, request: dict, minor: int) -> dict:
    """Что следует из остатка, если он верен и в файле есть все операции счёта. Считает та же формула F-FR-02, что и в M09."""
    ds, a = run.dataset, request["account_id"]; opening = minor - _before(ds, a, span(ds.by_id[request["before_txn"]])[0]); least = ledger(ds, a).need_min
    if minor < 0 or opening < least:
        return dict(status="contradiction", minor=minor, links=[], text=f"Остаток {money(minor) if minor >= 0 else 'меньше нуля'} противоречит файлу: нужно не меньше {money(least - opening + minor)}. Либо в файле не все операции счёта, либо остаток назван на другой момент.")
    book, rows, text = ledger(ds, a, opening), [], []; short = lambda v: ", ".join(v[:4]) + (f" и ещё {len(v) - 4}" if len(v) > 4 else "")
    for x in request.get("groups") or [dict(in_txns=[x["in_txn"]], out_txns=[x["out_txn"]]) for x in request["links"]]:
        ins, outs = x["in_txns"], x["out_txns"]; low, high = book.group(set(ins), set(outs)); spent = sum(ds.by_id[o].amount_minor for o in outs); rows.append(dict(in_txns=ins, out_txns=outs, lower_minor=low, upper_minor=high))
        text.append(f"из {'поступления' if len(ins) == 1 else 'поступлений'} {short(ins)} в {'расход' if len(outs) == 1 else 'расходы'} {short(outs)} ушло от {money(low)} до {money(high)}" + (" — можно было обойтись и без этих поступлений" if not low else f", то есть не меньше {100 * low // spent}% расхода"))
    return dict(status="ok", minor=minor, links=rows, text="При таком остатке " + "; ".join(text) + ". Верно, если остаток точен и в файле есть все операции счёта.")


def joint_effect(run, asked: list[dict], answers: list[dict]) -> dict | None:
    """Все названные остатки вместе. Для цепочки одного звена мало: обязательный объём считается по всем посредникам сразу, прежней функцией M09."""
    ds, last, start = run.dataset, {a["request_id"]: a["minor"] for a in answers}, defaultdict(dict); known = [q for q in asked if q["kind"] == "balance" and last.get(q["request_id"]) is not None]
    if not known: return None
    for q in known: start[q["account_id"]][q["before_txn"]] = last[q["request_id"]] - _before(ds, q["account_id"], span(ds.by_id[q["before_txn"]])[0])
    waiting = sorted({q["account_id"] for q in asked if q["kind"] == "balance"} - set(start))
    if odd := [a for a, v in sorted(start.items()) if len(set(v.values())) > 1]:
        return dict(status="contradiction", unknown_accounts=waiting, paths=[], text=f"Остатки счёта {', '.join(odd)} на разные моменты не сходятся с операциями между ними: в файле не все операции счёта или один из остатков неверен.")
    if any(min(v.values()) < ledger(ds, a).need_min for a, v in start.items()): return dict(status="contradiction", unknown_accounts=waiting, paths=[], text="Остаток противоречит файлу: см. ответ.")
    conf = next(m["params"] for m in run.passport["modules"] if m["module_id"] == "M09"); flow = reconstruct(ds, run.run_id, conf, run.quality, {a: next(iter(v.values())) for a, v in start.items()}); ops = {i for q in asked for x in q["links"] for i in (x["in_txn"], x["out_txn"])}
    paths = [dict(kind=p.kind, transaction_ids=[s["txn_id"] for s in p.steps], lower_minor=p.flow_lower, upper_minor=p.flow_upper) for p in flow.paths if p.kind in ("chain", "return") and {s["txn_id"] for s in p.steps} <= ops and set(p.intermediate_account_ids) <= set(start)]
    name = {"chain": "по цепочке", "return": "по кругу обратно отправителю"}
    text = "; ".join(f"{name[x['kind']]} {' → '.join(x['transaction_ids'])} прошло от {money(x['lower_minor'])} до {money(x['upper_minor'])}" for x in paths) or ("для вывода о цепочке нужны остатки всех посредников" if waiting else "остатки друг другу не противоречат; объёмы — в ответах выше")
    return dict(status="ok", unknown_accounts=waiting, paths=paths, text=f"Все названные остатки вместе: {text}. Верно, если остатки точны и в файле есть все операции этих счетов.")


# --- журнал -> дело
def _reduce(s: dict | None, e, p: dict) -> dict:
    who = f"{e.actor_type}:{e.actor_id}"; stamp = dict(at=e.ts, by=who, reason=e.reason)
    if e.action == "open":
        if s is not None: raise ValueError("дело уже открыто")
        return dict(case_id=e.object_id, version=1, status="new", created_by=who, created_at=e.ts, assignee=None, goal=None, plan=[], checks=[], evidence=[], hypotheses=[], requests=[], answers=[], joint=None, comments=[], decisions=[], rounds=0, considered=0, stop_reason=None, last_reason=e.reason, **p)
    if s is None: raise ValueError("дела нет")
    if e.action == "report": return dict(s, reports=[*s.get("reports", []), dict(p, at=e.ts, by=who)])        # отчёт дело не меняет: версия, которую видел человек, остаётся прежней
    s = dict(s, version=s["version"] + 1, last_reason=e.reason)
    if e.action == "comment": s["comments"] = [*s["comments"], stamp]
    elif e.action == "answer": s["answers"] = [*s["answers"], dict(stamp, **p)]
    elif e.action == "gather": s.update(p)
    elif e.action == "advise": s["advice"] = p
    elif e.action == "evaluate": s.update(hypotheses=p["hypotheses"], requests=p["requests"], joint=p["joint"], answers=[dict(a, effect=x) for a, x in zip(s["answers"], p["effects"], strict=True)])
    elif e.action == "move":
        old, to = s["status"], p["to"]; s.update(status=to, stop_reason=p.get("stop_reason"))
        if to == "in_review": s["assignee"] = p["assignee"]
        if to == "evidence_gathering":
            if old == "in_review": s.update(goal=p["goal"], plan=p["plan"], rounds=0)
            if old == "hypothesis_testing": s["rounds"] += 1
        if to == "needs_more_data": s["considered"] = len(s["answers"])
        if to == "closed": s["decisions"] = [*s["decisions"], dict(stamp, outcome=p.get("outcome"), cause=p.get("cause"), evidence_ids=p.get("evidence_ids", []), seen_version=s["version"] - 1)]
    else: raise ValueError(f"незнакомое действие {e.action}")
    return s


def _case(s: dict) -> Case:
    fixed = {"advice": None, "reports": (), **{k: tuple(v) if isinstance(v, list) else v for k, v in s.items()}}
    return check("C-08", Case(**{f: fixed[f] for f in Case.__dataclass_fields__}))


def _need(ok, text: str):
    if not ok: raise CaseError(text)


class Cases:
    """Папка с делами. Доказательства лежат рядом, в evidence.db модуля M12."""

    def __init__(self, folder: str | Path): self.folder = Path(folder); self.log = CaseLog(self.folder, _reduce)
    def close_files(self): self.log.close()
    def __enter__(self): return self
    def __exit__(self, *_): self.log.close()
    def evidence_store(self, create: bool = False) -> Store: return Store(self.folder, create)
    def events(self, case_id: str | None = None): return [e for _, e, _ in self.log.rows() if case_id in (None, e.object_id)]
    def problems(self, mark=None) -> list[str]: return self.log.problems(mark)

    def get(self, case_id: str) -> Case:
        s = self.log.state(case_id)
        if s is None: raise CaseError(f"Дела {case_id} нет.")
        return _case(s)

    def list(self) -> list[Case]:
        """Незакрытые — первыми, внутри по порядку M10. Это очередь, а не оценка риска."""
        states, _, bad = self.log.replay(); _need(not bad, "".join(bad))
        return sorted(map(_case, states.values()), key=lambda c: (c.status == "closed", ORDER.index(c.priority["verdict"]), -c.priority["entered_minor"], c.case_id))

    def _do(self, case_id, action, actor, reason, payload, guard) -> Case:
        def whole(state, states):
            _need(action == "open" or state is not None, f"Дела {case_id} нет."); _need((reason or "").strip(), "Не указана причина."); guard(state, states)
        return _case(self.log.commit(case_id, action, actor, reason, payload, whole))

    # --- действия человека
    def open(self, about: dict, actor: Actor, reason: str) -> Case:
        case_id = "case_" + hash_json([about["dataset_id"], sorted(about["transaction_ids"])])[:12]

        def guard(state, states):
            _need(actor.kind == "human", "Дело открывает только человек.")
            same = next((k for k, s in states.items() if set(s["transaction_ids"]) == set(about["transaction_ids"])), None)
            _need(same is None, f"Об этих операциях уже есть дело {same} ({STATUSES[states[same]['status']] if same else ''}). Закрытое дело открывают снова, второго не заводят.")
        return self._do(case_id, "open", actor, reason, about, guard)

    def similar(self, case_id: str) -> list[dict]:
        """Другие дела с тем же ключевым счётом. Объединяет их человек."""
        me = self.get(case_id); return [dict(case_id=c.case_id, status=c.status, account_ids=sorted(set(c.focus_accounts) & set(me.focus_accounts))) for c in self.list() if c.case_id != case_id and set(c.focus_accounts) & set(me.focus_accounts)]

    def comment(self, case_id: str, actor: Actor, text: str) -> Case:
        return self._do(case_id, "comment", actor, text, {}, lambda s, _: _need(s["status"] != "closed", "Дело закрыто: сначала откройте его снова."))

    def answer(self, case_id: str, run, request_id: str, actor: Actor, source: str, minor: int | None = None, text: str | None = None, found: bool | None = None) -> Case:
        """Ответ извне: остаток в тиынах или текст. Программа считает следствия, но документ не проверяет и доказательством ответ не называет."""
        q = next((x for x in self.get(case_id).requests if x["request_id"] == request_id), None); effect = None
        if found is not None and not text: text = "да" if found else "нет"
        if q and q["kind"] == "balance" and minor is not None and run is not None: effect = self._effect(run, q, minor)

        def guard(s, _):
            _need(actor.kind == "human", "Внешние данные вносит только человек."); _need(s["status"] == "needs_more_data", "Ответы принимаются, когда дело ждёт внешние данные."); _need(q, f"Вопроса {request_id} в деле нет.")
            _need((minor is None) != (not (text or "").strip()), "Нужно либо число, либо текст ответа."); _need(minor is None or q["kind"] == "balance", "На этот вопрос отвечают «да», «нет» или текстом."); _need(found is None or q["kind"] in ("document", "relation"), "На этот вопрос не отвечают «да» или «нет».")
            _need(minor is None or effect, "Чтобы посчитать следствия остатка, нужен тот же CSV-файл.")
        return self._do(case_id, "answer", actor, source, dict(request_id=request_id, minor=minor, text=text, effect=effect, **({} if found is None else dict(found=found))), guard)

    def advise(self, case_id: str, advice: dict, reason: str) -> Case:
        """Записать предложение M14. Это совет программы: статус дела и версии он не меняет."""
        return self._do(case_id, "advise", PC, reason, advice, lambda s, _: _need(s["status"] != "closed", "Дело закрыто."))

    def record_report(self, case_id: str, actor: Actor, reason: str, note: dict) -> Case:
        """Записать хэши готового отчёта M16. Если дело успело измениться, отчёт уже не о нём."""
        return self._do(case_id, "report", actor, reason, note, lambda s, _: (_need(actor.kind == "human", "Отчёт заказывает человек."), _need(state_hash(s) == note["basis"]["state_hash"], "Дело изменилось, пока готовился отчёт. Сформируйте его ещё раз."), _need(note["no"] not in {x["no"] for x in s.get("reports", ())}, f"Отчёт {note['no']} уже есть.")))

    def _effect(self, run, q, minor):
        _need(q["before_txn"] in run.dataset.by_id and all(x["out_txn"] in run.dataset.by_id for x in q["links"]), "В этом файле нет операций, о которых был вопрос."); return balance_effect(run, q, minor)

    def close(self, case_id: str, actor: Actor, outcome: str, reason: str, evidence_ids: list[str], seen: int) -> Case:
        """Решение привязано к версии дела, которую человек видел: если дело успело измениться, решение не принимается."""
        return self.move(case_id, "closed", actor, reason, outcome=outcome, evidence_ids=list(evidence_ids), seen=seen)

    def move(self, case_id: str, to: str, actor: Actor, reason: str, **p) -> Case:
        now = self._evidence_now(case_id) if to in ("closed", "hypothesis_testing", "ready_for_review") else {}
        return self._do(case_id, "move", actor, reason, dict(p, to=to), lambda s, _: self._allowed(s, to, actor, p, now))

    def _evidence_now(self, case_id) -> dict[str, tuple[str, str]]:
        s = self.log.state(case_id)
        if not s or not s["evidence"] or not (self.folder / "evidence.db").exists(): return {}
        with self.evidence_store() as st: return {i: (e.verification["status"], e.currency["status"]) for i in {x["evidence_id"] for x in s["evidence"]} if (e := st.get(i))}

    def _allowed(self, s, to, actor, p, now):
        old = s["status"]; _need((old, to) in TRANSITIONS, f"Перейти из «{STATUSES[old]}» в «{STATUSES.get(to, to)}» нельзя."); kind = TRANSITIONS[old, to]
        _need(actor.kind == kind, f"Этот переход делает {who_names[kind]}.")
        if to == "in_review": _need((p.get("assignee") or "").strip(), "Не назначен исполнитель (assignee)."); Actor("human", p["assignee"]).valid()
        if (old, to) == ("in_review", "evidence_gathering"):
            plan = p.get("plan") or []; _need((p.get("goal") or "").strip(), "Не записана цель проверки."); _need(set(plan) <= set(CHECKS), "В плане незнакомая проверка."); _need("CH-01" in plan and set(plan) & set(ANSWERS), "В плане нужны CH-01 и хотя бы одна проверка, которая может опровергнуть подозрение.")
        if (old, to) == ("in_review", "closed"): _need(p.get("cause") in SHORTCUT, "Без проверки закрывают только дубль или ошибочное дело: укажите cause = duplicate или mistake."); return
        if to == "hypothesis_testing": _need(s["evidence"], "Нет ни одного доказательства."); self._fresh(s, now)
        if (old, to) == ("evidence_gathering", "needs_more_data"): _need(p.get("stop_reason") == "STOP-E" or s["requests"], "Не записано, каких данных не хватает.")
        if (old, to) == ("hypothesis_testing", "evidence_gathering"): _need(p.get("checks") and set(p["checks"]) <= set(CHECKS), "Не названа проверка, которая может изменить вывод."); _need(s["rounds"] < ROUNDS, f"Программа уже возвращалась к сбору {ROUNDS} раза.")
        if (old, to) == ("hypothesis_testing", "needs_more_data"): _need(s["hypotheses"], "Версии не посчитаны."); _need(p.get("stop_reason") == "STOP-E" or s["requests"], "Не записано, каких данных не хватает.")
        if (old, to) == ("hypothesis_testing", "ready_for_review"):
            types = {h["type"] for h in s["hypotheses"]}; _need(len(types) >= 2 and types & {"H-BUSINESS", "H-CONTRACT"}, "Нужны хотя бы две версии, одна из них обычная."); _need(p.get("stop_reason") in STOPS, "Не названа причина остановки."); self._fresh(s, now)
        if (old, to) == ("needs_more_data", "evidence_gathering"): _need(len(s["answers"]) > s["considered"], "Новые данные не добавлены: сначала запишите ответ.")
        if (old, to) == ("ready_for_review", "closed"):
            ids = p.get("evidence_ids") or []; _need(p.get("outcome") in OUTCOMES, f"Решение должно быть одним из: {', '.join(OUTCOMES)}."); _need(p.get("seen") == s["version"], f"Дело изменилось: сейчас версия {s['version']}. Посмотрите его ещё раз.")
            _need(ids and set(ids) <= {x["evidence_id"] for x in s["evidence"]}, "Решение ссылается на доказательства этого дела: нужно хотя бы одно."); bad = [i for i in ids if now.get(i) != ("verified", "current")]
            _need(not bad, f"Доказательство {', '.join(bad[:3])} не проверено или больше не относится к текущему анализу.")
        if to == "reopened": _need(p.get("cause") in REOPEN, f"Укажите причину открытия (cause): {', '.join(REOPEN)}.")

    def _fresh(self, s, now): _need(all(now.get(x["evidence_id"]) == ("verified", "current") for x in s["evidence"] if x["valid"]), "Часть доказательств больше не относится к текущему анализу: соберите их заново.")

    # --- работа программы
    def collect(self, run, raw: bytes):
        """Собрать, проверить и сохранить доказательства запуска. Возвращает набор и итоги проверок."""
        from .pipeline import analyze_bytes
        _need(run.accepted, "Файл отклонён проверкой M01: расследовать нечего."); params = {m["module_id"]: m["params"] for m in run.passport["modules"]}
        b = Builder(run).main(); b2 = Builder(analyze_bytes(raw, run.passport["file"]["name"], params)) if len(run.dataset.transactions) <= REPLAY_LIMIT else None
        with self.evidence_store(True) as st:
            checker = Checker(b, b2, raw, {r for r, in st.all("select run_id from run")}); s = b.set(); verdicts = {i: checker.verify(e) for i, e in s.records.items()}
            st.save(s, verdicts, {s.records[i].content_hash for i, v in verdicts.items() if v["status"] == "verified"})
        return s, verdicts

    def require_current(self, run):
        with self.evidence_store() as st: _need(run.run_id in st.current_runs().values(), f"Запуск {run.run_id} сохранён, но не текущий. Сделайте его текущим (--make-current с причиной) или возьмите текущий файл и настройки.")

    def find(self, run, episode: dict):
        """Та же история в этом запуске: те же операции или больше половины общих."""
        mine = set(episode["transaction_ids"]); best = max(run.scenarios.stories.items, key=lambda s: (len(mine & set(s.transaction_ids)), -len(s.transaction_ids), s.story_id), default=None)
        return best if best and 2 * len(mine & set(best.transaction_ids)) > min(len(mine), len(best.transaction_ids)) else None

    def items(self, run, found, episode: dict) -> list[dict]:
        """Доказательства эпизода: срез по всему файлу, каждая запись один раз для каждой своей находки."""
        s, verdicts = found; story = self.find(run, episode); out = []
        if story is None: return out
        claims = {e.sources[0]["id"]: e for e in s.records.values() if e.claim_type == "hypothesis" and e.time_slice == "retro"}; roles = defaultdict(list)
        for r in s.roles: roles[r.claim_id].append(r)

        def row(e, f, claim, role): return dict(evidence_id=e.evidence_id, content_hash=e.content_hash, episode=episode["episode"], claim_id=claim, finding=claim, code=f, role=role, family=e.signal_family, metric=e.metric or "", model=e.model, countable=e.countable, value=e.value, lower=e.lower, upper=e.upper, unit=e.unit,
                                                value_status=e.value_status or "ok", valid=verdicts[e.evidence_id]["status"] == "verified", statement=e.statement, notes=[])
        for k in story.finding_ids:
            f = run.scenarios.by_id[k]; claim = claims[k]; ops = sorted(core(f))
            for r in sorted(roles[claim.evidence_id], key=lambda r: r.evidence_id):
                e = s.records[r.evidence_id]; payers = {run.dataset.by_id[i].sender_account_id for i in e.operations.get("history", ())}
                # M10 кладёт под один код две разные вещи: «этой стороне уже платили» (плательщик один) и «получателю платят многие»
                tie = None if ":known_or_popular" not in (e.metric or "") else "popular" if len(payers) > 1 else "regular"; out.append(dict(row(e, f.code, claim.evidence_id, r.role), core=ops, tie=tie))
        for e in s.records.values():
            if e.kind == "source_row" and e.subject_id in story.transaction_ids and any(q["code"] == "F-DQ-03" for q in e.data_quality): out.append(dict(row(e, "M03", e.evidence_id, "context"), family="QUALITY", metric="F-DQ-03", core=[e.subject_id]))
        return out

    def gather(self, case_id: str, run, raw: bytes) -> Case:
        case = self.get(case_id); found = self.collect(run, raw); self.require_current(run); items = [x for ep in case.episodes for x in self.items(run, found, ep)]
        lost = [ep["episode"] for ep in case.episodes if self.find(run, ep) is None]; asked = [dict(request_id="req_" + hash_json(["lost", run.run_id, k])[:12], kind="lost", account_id=None, before_txn=None, moment=None, threshold_minor=None, least_minor=None, links=[],
                                                                                                    question="В этом запуске такой истории больше нет. Что изменилось: файл, код или настройки?", why="Без находки доказательства собрать нельзя.") for k in lost]
        payload = dict(evidence=items, checks=self._checks(run, case, items), requests=asked, dataset_id=run.dataset.dataset_id, run_id=run.run_id)
        return self._do(case_id, "gather", PC, f"собрано доказательств: {len({x['evidence_id'] for x in items})}", payload, lambda s, _: _need(s["status"] == "evidence_gathering", "Доказательства собирают только на этапе сбора."))

    def _checks(self, run, case, items) -> list[dict]:
        out = []
        for c in case.plan:
            mine = [x for x in items if x["metric"].partition(":")[2].partition("#")[0] in ANSWERS.get(c, ()) or x["metric"] in ANSWERS.get(c, ())]; ids = list(dict.fromkeys(x["evidence_id"] for x in mine)); known = [x for x in mine if x["value_status"] == "ok" and x["valid"]]
            if c == "CH-01":
                ops = set(case.transaction_ids) & set(run.dataset.by_id); begin = min((span(run.dataset.by_id[i])[0] for i in ops), default=0); past = {a["account_id"]: sum(span(t)[1] <= begin for t in run.dataset.outgoing(a["account_id"])) for a in case.accounts if a["sent"]}
                odd = [f"{t}: {n}" for m, t in (("possible_duplicates", "возможных дублей"), ("unordered_linked_operations", "операций с неизвестным порядком")) if (n := len(ops & {i for r in run.quality.results if r.metric == m for i in r.source_transaction_ids}))]
                row = ("answered", "Прошлых расходов у отправителей: " + ", ".join(f"{a} — {n}" for a, n in sorted(past.items(), key=lambda x: (x[0] not in case.focus_accounts, x[0]))[:8]) + (f" и ещё {len(past) - 8} счетов" if len(past) > 8 else "") + "." + (" В деле " + "; ".join(odd) + "." if odd else "") + " Остатков, назначения платежей и сведений о владельцах в файле нет.", [])
            elif c == "CH-05": row = ("answered" if known else "unanswered", " ".join(dict.fromkeys(x["statement"] for x in known if x["model"] == "bounds")) or "Связи денег между операциями не посчитаны.", ids)
            elif c == "CH-07":
                near = len(case.related); row = ("answered", "; ".join(f"{a['account_id']}: {a['role']}" for a in case.accounts if a["account_id"] in case.focus_accounts) + f". Других историй с этими ключевыми счетами: {near}." + "".join(f" {told(x)}" for x in known if x["metric"].startswith("СЦ-")), ids)
            elif c == "CH-08": row = ("unavailable", "Чувствительность балла считает M11, он не реализован.", [])
            elif c == "CH-09": times = [t for ep in case.episodes for t in ep["noticed"]]; row = ("answered", "Впервые форма сложилась: " + ", ".join(times) + "." if times else "На момент операций форма ещё не была видна: она заметна только по всему файлу.", [])
            else: row = ("answered" if known else "unanswered", " ".join(dict.fromkeys(told(x) for x in (known or mine) if x["metric"].startswith("СЦ-"))) or (f"Показателей посчитано: {len(known)}." if known else "Данных для ответа в файле нет."), ids)
            out.append(dict(code=c, question=CHECKS[c], status=row[0], text=row[1], evidence_ids=row[2]))
        return out

    def evaluate(self, case_id: str, run) -> Case:
        case = self.get(case_id); inv = "inv_" + hash_json([case_id, case.rounds, len(case.answers), case.run_id])[:12]; old = {h["hypothesis_id"]: h["version"] for h in case.hypotheses}; hs, asked = [], {}
        _need(run.run_id == case.run_id, "Версии считаются по тому же запуску, что и доказательства.")
        for ep in case.episodes:
            items = [x for x in case.evidence if x["episode"] == ep["episode"]]
            for h in assess(ep["episode"], items, inv): h = dict(h, version=old.get(h["hypothesis_id"], 0) + 1); hs.append(plain(check("C-07", Hypothesis(**h))))
            if story := self.find(run, ep): asked.update({q["request_id"]: q for q in requests(run, [run.scenarios.by_id[k] for k in story.finding_ids])})
        effects = [self._effect(run, asked[a["request_id"]], a["minor"]) if a["minor"] is not None and a["request_id"] in asked else a["effect"] for a in case.answers]
        return self._do(case_id, "evaluate", PC, f"версий: {len(hs)}, вопросов: {len(asked)}", dict(hypotheses=hs, requests=list(asked.values()), effects=effects, joint=joint_effect(run, list(asked.values()), case.answers)), lambda s, _: _need(s["status"] == "hypothesis_testing", "Версии сравнивают после сбора доказательств."))

    def plan_for(self, case: Case) -> list[str]:
        codes = {c for ep in case.episodes for c in ep["codes"]}; flow = {"СЦ-1", "СЦ-2", "СЦ-3", "СЦ-8", "СЦ-9"} & codes
        return ["CH-01", "CH-02", "CH-03", *(["CH-04", "CH-05"] if flow else []), *(["CH-06"] if "СЦ-2" in codes else []), "CH-07", "CH-09"]

    def investigate(self, case_id: str, run, raw: bytes, actor: Actor, goal: str = "", stop=None) -> Case:
        """Весь машинный отрезок: сбор, проверка, версии, вопросы, остановка. Прерванный продолжается с последнего записанного шага.
        stop(case) -> (сколько полезных вопросов осталось, код остановки, причина) даёт M14; без него ждём ответа на каждый вопрос."""
        self.log.backup(); case = self.get(case_id)
        if case.status == "in_review": case = self.move(case_id, "evidence_gathering", actor, "начата проверка", goal=goal, plan=self.plan_for(case))
        if case.status == "evidence_gathering":
            case = self.gather(case_id, run, raw)
            if not case.evidence: return self.move(case_id, "needs_more_data", PC, "истории в этом запуске нет" if any(q["kind"] == "lost" for q in case.requests) else "история есть, но расчётов по ней нет: порядок операций или их связь не установлены", stop_reason="STOP-E")
            case = self.move(case_id, "hypothesis_testing", PC, "доказательства собраны и проверены")
        _need(case.status == "hypothesis_testing", f"Проверку нельзя начать из состояния «{STATUSES[case.status]}».")
        if case.run_id != run.run_id: raise CaseError("Дело остановлено на другом запуске: возьмите тот же файл и настройки.")
        case = self.evaluate(case_id, run); last = {a["request_id"]: a for a in case.answers}
        if any((a["effect"] or {}).get("status") == "contradiction" for a in last.values()) or (case.joint or {}).get("status") == "contradiction": return self.move(case_id, "needs_more_data", PC, "ответ противоречит файлу", stop_reason="STOP-E")
        left, code, why = stop(case) if stop else (sum(q["request_id"] not in last for q in case.requests), "STOP-B", "по файлу проверено всё, что могло изменить версии")
        if left: return self.move(case_id, "needs_more_data", PC, f"дальше нужны внешние данные, вопросов: {left}")
        return self.move(case_id, "ready_for_review", PC, why, stop_reason=code)

    def attention(self, run=None) -> list[dict]:
        """Дела, где основания изменились или схема повторилась. Программа только предлагает: статус меняет человек."""
        out = []
        for c in self.list():
            why = []; now = self._evidence_now(c.case_id); used = {x["evidence_id"] for x in c.evidence if x["valid"]}
            if n := sum(now.get(i, ("", ""))[1] != "current" for i in used): why.append(f"доказательств больше не относится к текущему анализу: {n} из {len(used)}")
            if n := sum(now.get(i, ("",))[0] == "rejected" for i in used): why.append(f"доказательств отклонено проверкой: {n}")
            if run:
                known = [set(c.transaction_ids), *(set(x["transaction_ids"]) for x in c.related)]
                fresh = [q for q in queue(run) if set(q["focus_accounts"]) & set(c.focus_accounts) and not any(2 * len(k & set(q["transaction_ids"])) > min(len(k), len(q["transaction_ids"])) for k in known)]
                why += [f"новая история с тем же ключевым счётом {', '.join(sorted(set(q['focus_accounts']) & set(c.focus_accounts)))}: «{q['title']}», {q['time_from']}" for q in fresh]
            if why: out.append(dict(case_id=c.case_id, status=c.status, reasons=why))
        return out
