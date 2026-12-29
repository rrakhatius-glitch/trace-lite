"""M14. Какой вопрос задать следующим. AI_INVESTIGATION_SPEC, разделы 4 и 5.3; модели ИИ здесь нет.

Внутренние проверки по файлу M13 выполняет сразу и все, поэтому выбирать приходится только среди вопросов вне файла.
Способ: подставить каждый возможный ответ, заново посчитать версии тем же правилом C-07 и посмотреть, что изменится.
Баллов, весов и вероятностей ответа нет: взять их неоткуда. Вопросы сравниваются по трём признакам:
  1) последствие: меняется статус версии > появляется новый независимый довод > уточняется только сумма;
  2) полезен ли вопрос при любом ответе или только при одном;
  3) какие версии он проверяет; больше — только если один набор целиком содержит другой, а не по числу.
Вопрос лучше другого, если не уступает ни по одному признаку и выигрывает хотя бы по одному. Иначе порядок — открыто названное соглашение.
Ответы человека — допущения: в карточке дела статусы версий от них не меняются.
"""
from __future__ import annotations

from .case_log import Actor
from .hypotheses import NO_REPEATS, OF_SCENARIO, REGULAR, TEXT, assess
from .identity import hash_json
from .m09_flow import money
from .m13_cases import PC, Cases, told
from .scenario_catalog import CATALOG

MODULE, VERSION = "M14", "1.0.0"
LEVEL = {"status": 3, "argument": 2, "amount": 1}
WEIGHT = {"status": "может изменить статус версии", "argument": "может дать новый независимый довод", "amount": "уточнит только сумму, доводов не добавит"}
SOURCE = {"balance": "выписка банка", "relation": "история операций в банке", "document": "владелец счёта или его контрагент"}
AT_BANK = ("balance", "relation")
NEED = {"balance": "один остаток на указанный момент", "relation": "операции этих счетов за время до начала истории", "document": "сам документ; проверить его подлинность должен человек"}
REMAINS = {"balance": ("за что платили и была ли договорённость", "чьи именно деньги потратил владелец: деньги на счёте не различаются"), "relation": ("за что платили и была ли договорённость", "прежние платежи не доказывают, что и этот обычный"),
           "document": ("была ли договорённость, если документа нет: его отсутствие ничего не доказывает", "какая из обычных версий верна")}
RESULT = {True: "yes", False: "no", None: "unclear"}


# --- что следует из ответов
def _last(case) -> dict[str, dict]: return {a["request_id"]: a for a in case.answers}


def _groups(q) -> list[dict]:
    return q.get("groups") or [dict(in_txns=[x["in_txn"]], out_txns=[x["out_txn"]], threshold_minor=x["threshold_minor"]) for x in q["links"]]


def _codes(q) -> list[str]:
    """У вопросов, записанных до M14, кода нет: он восстанавливается по названию сценария."""
    return q.get("codes") or [k for k, v in CATALOG.items() if q["kind"] == "document" and f"«{v.title}»" in q["why"]]


def _conflicts(case, last) -> list[dict]:
    """Остатки, которые не могут быть верны вместе с файлом или друг с другом."""
    out, known = [], {}
    for q in case.requests:
        a = last.get(q["request_id"])
        if q["kind"] != "balance" or not a or a["minor"] is None: continue
        if a["minor"] < max(0, q["least_minor"]): out.append(dict(about=[q["request_id"]], account_id=q["account_id"], text=f"Для счёта {q['account_id']} назван остаток {money(a['minor']) if a['minor'] >= 0 else 'меньше нуля'}, а расходы в файле требуют не меньше {money(max(0, q['least_minor']))}."))
        else: known.setdefault(q["account_id"], []).append((q, a["minor"]))
    for a, rows in known.items():
        if len({m - q["least_minor"] for q, m in rows}) > 1:                       # least_minor разных моментов отличаются ровно на движение денег между ними
            out.append(dict(about=[q["request_id"] for q, _ in rows], account_id=a, text=f"Остатки счёта {a} на разные моменты не сходятся с операциями между ними: " + "; ".join(f"{money(m)} на {q['moment']}" for q, m in rows) + "."))
    return out


class _View:
    """Дело вместе с ответами. given — {request_id: остаток | True | False}; None значит «неясно» и ничего не меняет."""

    def __init__(self, case, given: dict):
        self.case, self.given = case, given; self.balance = {q["account_id"]: given[q["request_id"]] - q["least_minor"] for q in case.requests if q["kind"] == "balance" and given.get(q["request_id"]) is not None}
        self.versions, self.amounts = {}, {}
        for ep in case.episodes: self._episode(ep["episode"], [x for x in case.evidence if x["episode"] == ep["episode"]], set(ep["codes"]))

    def _state(self, q, g) -> bool | None:
        """Хватало ли своих денег, чтобы обойтись без этих поступлений. Остаток на один момент задаёт его и на все остальные моменты счёта."""
        return None if q["account_id"] not in self.balance else self.balance[q["account_id"]] + q["least_minor"] >= g["threshold_minor"]

    def _finding(self, core: set) -> tuple[bool, frozenset, int] | None:
        """(держится ли путь денег, счета с известным остатком, число нужных счетов). Путь держится, пока есть проход от входа до выхода через счета, где своих денег не хватало."""
        gs = [(q["account_id"], g, self._state(q, g)) for q in self.case.requests if q["kind"] == "balance" for g in _groups(q) if {*g["in_txns"], *g["out_txns"]} <= core]
        if not gs: return None
        nexts, starts, ends = {}, core - {o for _, g, _ in gs for o in g["out_txns"]}, core - {i for _, g, _ in gs for i in g["in_txns"]}
        for _, g, enough in gs:
            for i in g["in_txns"] if not enough else (): nexts.setdefault(i, set()).update(g["out_txns"])
        seen, queue = set(starts), list(starts)
        while queue:
            for o in nexts.get(queue.pop(), ()):
                if o not in seen: seen.add(o); queue.append(o)
        return bool({o for v in nexts.values() for o in v} & ends & seen), frozenset(a for a, _, s in gs if s is not None), len({a for a, _, _ in gs})

    def _episode(self, ep: str, items: list[dict], all_codes: set):
        extra, cores = [], {}; codes = {x["code"] for x in items if x["code"] in CATALOG}
        for x in items:
            if x["code"] in CATALOG: cores.setdefault((x["finding"], x["code"]), set()).update(x["core"])
        ops = {i for v in cores.values() for i in v}; mine = [q for q in self.case.requests if q["kind"] != "balance" and self.given.get(q["request_id"]) is not None and set(_codes(q)) & codes and (not q.get("transaction_ids") or set(q["transaction_ids"]) & ops)]
        pairs = [q for q in self.case.requests if q["kind"] == "relation" and set(_codes(q)) & codes and set(q["transaction_ids"]) & ops]; strangers = all(self.given.get(q["request_id"]) is False for q in pairs)      # «прежних отношений не было» — вывод обо всех парах, а не об одной
        papers = {c for q in mine if q["kind"] == "document" and self.given[q["request_id"]] for c in _codes(q)}

        def put(i, code, core, role, family, name, **more): extra.append(dict(evidence_id=f"answer:{i}", finding=i, code=code, core=sorted(core), role=role, family=family, metric=f"{code}:{name}", countable=False, value=1, value_status="ok", valid=True, statement="", notes=[], **more))
        for q in mine:
            for code in sorted(set(_codes(q)) & codes):
                core = next(v for (_, c), v in cores.items() if c == code)
                if q["kind"] == "document" and self.given[q["request_id"]]:
                    same = {c for c in codes if OF_SCENARIO.get(c) == OF_SCENARIO.get(code)}; put(q["request_id"], code, core, "contradicts", "DOC", "document", decisive=same <= papers)      # документ об одном сценарии не отменяет версию, если она держится и на другом
                elif q["kind"] == "relation" and (self.given[q["request_id"]] or strangers): put(q["request_id"], code, core, *(("contradicts", CATALOG[code].family, "such_sums") if self.given[q["request_id"]] else ("context", "CONTEXT", "no_such_before")))
        routes = {}
        for (fid, code), core in cores.items():
            row = self._finding(core)
            if row and OF_SCENARIO.get(code): self.amounts[ep, fid] = (OF_SCENARIO[code], row, sorted(core)); routes.setdefault(OF_SCENARIO[code], []).append((fid, code, core, row[0]))
        for rows in routes.values():                                                # свои деньги на одном пути не объясняют остальные пути той же версии
            if not any(holds for *_, holds in rows): put(rows[0][0], rows[0][1], rows[0][2], "contradicts", "FLOW", "own_money")
        for h in assess(ep, [*items, *extra]): self.versions[ep, h["type"]] = dict(status=h["status"], **{"for": list(h["families_for"]), "against": list(h["families_against"])})
        for c in sorted(codes - set(OF_SCENARIO)): self.versions[ep, c] = dict(status="explained" if c in papers else "unexplained", **{"for": [], "against": []})      # признак без своей версии: СЦ-6, СЦ-7

    def picture(self) -> list[dict]: return [dict(episode=ep, type=k, statement=name(k), **v) for (ep, k), v in self.versions.items() if k != "H-INSUFF"]


def name(kind: str) -> str: return TEXT[kind][0] if kind in TEXT else f"Признак: {CATALOG[kind].title}."


def _difference(a: _View, b: _View) -> list[dict]:
    """Что изменилось. Отклонённая версия закрыта: новые доводы против неё пользы не дают."""
    out = []
    for (ep, k), old in a.versions.items():
        new = b.versions[ep, k]
        if k == "H-INSUFF" or old == new or (old["status"] == new["status"] == "rejected"): continue
        out.append(dict(type=k, episode=ep, statement=name(k), before=old, after=new, level="status" if old["status"] != new["status"] else "argument"))
    for key, (kind, old, core) in a.amounts.items():
        new = b.amounts[key][1]
        if old == new or not old[0] or a.versions[key[0], kind]["status"] == "rejected" or any(e["type"] == kind and e["episode"] == key[0] and e["level"] == "status" for e in out): continue
        note = f"обязательного объёма по всему пути {', '.join(core[:6])}{' …' if len(core) > 6 else ''} нет: путь мог обойтись своими деньгами" if not new[0] else "станет известно, сколько денег обязательно прошло" if len(new[1]) == new[2] else f"станет известна одна из частей пути: счетов с остатком {len(new[1])} из {new[2]}"
        out.append(dict(type=kind, episode=key[0], statement=name(kind), before=None, after=None, level="amount", note=note))
    return out


# --- вопросы и их сравнение
def _outcomes(q) -> list[tuple[str, object]]:
    if q["kind"] != "balance": return [("да", True), ("нет", False)]
    least = max(0, q["least_minor"]); points = sorted({least, *(g["threshold_minor"] for g in _groups(q) if g["threshold_minor"] > least)})
    return [((f"меньше {money(points[k + 1])}" if k == 0 else f"от {money(v)} и меньше {money(points[k + 1])}") if k + 1 < len(points) else f"не меньше {money(v)}", v) for k, v in enumerate(points)]


def _better(a: dict, b: dict) -> bool:
    x, y = (LEVEL[a["consequence"]], a["any_answer_helps"]), (LEVEL[b["consequence"]], b["any_answer_helps"]); s, t = set(map(tuple, a["touches"])), set(map(tuple, b["touches"]))
    return x[0] >= y[0] and x[1] >= y[1] and s >= t and (x != y or s != t)


def _custom(q: dict) -> tuple:
    """Соглашение для несравнимых вопросов, а не измеренная польза: сначала то, что может изменить версии, а не только сумму; дальше польза при любом ответе, данные самого банка, последствие, меньший порог, номер."""
    return (q["consequence"] == "amount", not q["any_answer_helps"], q["kind"] not in AT_BANK, -LEVEL[q["consequence"]], q["threshold_minor"] or 0, q["request_id"])


def _rank(rows: list[dict]) -> list[dict]:
    out, left = [], list(rows)
    while left: front = sorted((q for q in left if not any(_better(x, q) for x in left)), key=_custom); out += front; left = [q for q in left if q not in front]
    return out


def _question(case, base: _View, q: dict) -> dict:
    outcomes = [dict(answer=label, effects=_difference(base, _View(case, {**base.given, q["request_id"]: v}))) for label, v in _outcomes(q)]; levels = [e["level"] for x in outcomes for e in x["effects"]]
    touches = sorted({(e["episode"], e["type"]) for x in outcomes for e in x["effects"]}); say = {x["evidence_id"]: f"{told(x)} ({', '.join(x['core'][:4])}{' …' if len(x['core']) > 4 else ''})" for x in case.evidence}; facts, gaps = [], []
    for h in case.hypotheses:
        if (h["episode"], h["type"]) in touches: facts += [dict(evidence_id=i, side=side, type=h["type"], text=say[i]) for side, ids in (("за", h["supporting"]), ("против", h["contradicting"])) for i in ids]
    facts += [dict(evidence_id=x["evidence_id"], side="за", type=x["code"], text=say[x["evidence_id"]]) for x in case.evidence if (x["episode"], x["code"]) in touches and x["role"] == "supports" and x["valid"]]
    codes = sorted({c for ep in case.episodes if ep["episode"] in {e for e, _ in touches} for c in ep["codes"]})
    return dict(request_id=q["request_id"], kind=q["kind"], account_id=q["account_id"], threshold_minor=q["threshold_minor"], least_minor=None if q["least_minor"] is None else max(0, q["least_minor"]), question=q["question"], why=q["why"], transaction_ids=q.get("transaction_ids", []), outcomes=outcomes,
                consequence=max(levels, key=LEVEL.get) if levels else None, any_answer_helps=all(x["effects"] for x in outcomes), touches=[list(t) for t in touches], facts=facts, source=SOURCE[q["kind"]], needs=NEED[q["kind"]], remains=list(REMAINS[q["kind"]]), alternatives=list(dict.fromkeys(a for c in codes for a in CATALOG[c].alternatives)))


def _urgent(kind: str, question: str, why: str, about=(), account=None) -> dict:
    return dict(request_id=about[0] if about else None, about=list(about), kind=kind, account_id=account, threshold_minor=None, least_minor=None, question=question, why=why, transaction_ids=[], outcomes=[], consequence=None, any_answer_helps=False, touches=[], facts=[], source="", needs="", remains=["ответы на остальные вопросы"], alternatives=[])


def _useless(base: _View, q: dict) -> str:
    if q["kind"] == "balance" and q["account_id"] in base.balance: return "остаток этого счёта уже известен: на другой момент он следует из операций файла; второй нужен только для сверки"
    if q["kind"] == "balance": return "путь денег уже мог обойтись своими деньгами или версия закрыта: этот остаток вывод не изменит"
    return "ни один ответ не изменит ни версии, ни доводы"


STEP = {"new": "дело не взято в работу", "reopened": "дело открыто снова: его нужно взять в работу", "in_review": "проверка не начата", "evidence_gathering": "сбор доказательств не закончен", "hypothesis_testing": "сравнение версий не закончено"}
FINAL = ("supported", "rejected", "explained")


class Orchestrator:
    def __init__(self, cases: Cases): self.cases = cases

    # --- совет
    def advice(self, case_id: str, case=None) -> dict:
        """Совет по текущему состоянию дела. Только чтение: одинаковое дело даёт одинаковый совет."""
        case = case or self.cases.get(case_id); last = _last(case); out = dict(case_id=case_id, choice=None, ranking=[], rivals=[], set_aside=[], done=[], unavailable=[], picture=[], conditional=False, stop=None)
        if case.status == "closed": return dict(out, stop=dict(code="closed", text="Дело закрыто человеком. Новые вопросы появятся, если его открыть снова."))
        if case.status in STEP and not (case.status == "hypothesis_testing" and case.hypotheses): return dict(out, stop=dict(code="step", text=STEP[case.status].capitalize() + "."))
        if not case.evidence: return dict(out, stop=dict(code="STOP-E", text=("В этом запуске истории дела нет, доказательства собрать не из чего. Сверьте файл и настройки." if any(q["kind"] == "lost" for q in case.requests) else "История есть, но расчётов по ней нет: порядок операций или их связь по файлу не установлены. Поможет выписка с точным временем.") + " Это нехватка данных, а не опровержение."))
        now = self.cases._evidence_now(case_id); stale = sum(now.get(x["evidence_id"]) != ("verified", "current") for x in case.evidence if x["valid"])
        if stale: return dict(out, choice="blocking", ranking=[_urgent("recollect", "Соберите доказательства заново.", f"Записей, которые больше не относятся к текущему анализу: {stale}. Вопросы, построенные на них, могли потерять смысл.")])
        conflicts = _conflicts(case, last); bad = {i for x in conflicts for i in x["about"]}; asked = {q["request_id"]: q for q in case.requests}
        value = lambda i: last[i]["minor"] if last[i]["minor"] is not None else last[i].get("found")
        base = _View(case, {i: value(i) for i in last if i in asked and i not in bad}); rows, aside = [], []
        for q in case.requests:
            if q["request_id"] in last or q["kind"] not in SOURCE: continue
            r = None if q["kind"] == "balance" and q["account_id"] in base.balance else _question(case, base, q)
            if r and r["consequence"]: rows.append(r)
            else: aside.append(dict(request_id=q["request_id"], kind=q["kind"], question=q["question"], reason=_useless(base, q)))
        rows = _rank(rows); rivals = [q["request_id"] for q in rows[1:] if not _better(rows[0], q)]
        urgent = [_urgent("contradiction", f"Проверьте ответ об остатке счёта {x['account_id']}.", x["text"] + " Либо остаток назван неверно, либо в файле не все операции счёта. Пока это не выяснено, ответ в расчётах не участвует.", x["about"], x["account_id"]) for x in conflicts]
        out.update(ranking=[*urgent, *rows], choice="blocking" if urgent else None if not rows else "by_convention" if rivals else "clear" if len(rows) > 1 else "only", rivals=[] if urgent else rivals, set_aside=aside, picture=base.picture(), conditional=any(v is not None for v in base.given.values()),
                   done=[dict(request_id=i, question=asked[i]["question"], result="contradiction" if i in bad else money(last[i]["minor"]) if last[i]["minor"] is not None else RESULT[last[i].get("found")], source=last[i]["reason"]) for i in last if i in asked],
                   unavailable=[dict(code=k["code"], text=f"{k['question']}: {k['text']}") for k in case.checks if k["status"] == "unavailable"])
        if not out["ranking"]:
            final = all(v["status"] in FINAL for v in out["picture"]); out["stop"] = dict(code="STOP-A" if final else "STOP-B", text="Все версии получили окончательный статус, если ответы верны." if final else "Полезных вопросов не осталось: ни один доступный ответ не изменит версии. Это предел данных, а не подтверждение подозрения.")
        return out

    # --- действия: M13 ведёт дело, M14 решает, остались ли полезные вопросы
    def _record(self, case):
        """Совет попадает в журнал, только если он изменился: видно, что программа предлагала перед каждым решением человека."""
        if case.status == "closed": return case
        a = self.advice(case.case_id, case); note = dict(basis=hash_json(a), version=VERSION, choice=a["choice"], next=[q["request_id"] or q["kind"] for q in a["ranking"]], set_aside=[q["request_id"] for q in a["set_aside"]], stop=a["stop"] and a["stop"]["code"])
        if (case.advice or {}).get("basis") == note["basis"]: return case
        return self.cases.advise(case.case_id, note, f"следующий шаг: {a['ranking'][0]['question']}" if a["ranking"] else f"{a['stop']['code']}: {a['stop']['text']}")

    def _left(self, case):
        a = self.advice(case.case_id, case); return len(a["ranking"]), a["stop"] and a["stop"]["code"], a["stop"] and a["stop"]["text"]

    def investigate(self, case_id: str, run, raw: bytes, actor: Actor, goal: str = ""): return self._record(self.cases.investigate(case_id, run, raw, actor, goal, self._left))

    def answer(self, case_id: str, run, request_id: str, actor: Actor, source: str, **value): return self._record(self.cases.answer(case_id, run, request_id, actor, source, **value))

    def proceed(self, case_id: str, run, raw: bytes, actor: Actor, reason: str = "ответы добавлены"):
        """Пересчитать дело с новыми ответами: дальше либо следующий вопрос, либо «готово к решению»."""
        if self.cases.get(case_id).status == "needs_more_data": self.cases.move(case_id, "evidence_gathering", actor, reason)
        return self.investigate(case_id, run, raw, actor)
