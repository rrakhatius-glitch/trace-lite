"""M15: что помощник знает о деле. Записи по слоям, псевдонимы вместо счетов и операций, предел размера.

Ничего не считает заново: берёт строки файла и доказательства M12, версии M13, вопросы M14 и события журнала M17 на названный момент.
Каждая запись до выдачи сверяется с первоисточником той же проверкой, что и отчёт M16. Не сошлась — контекста нет.
"""
from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from .advice_text import CHOICE, FAMILY, effect
from .case_log import CaseError, state_hash
from .hypotheses import TEXT
from .identity import hash_json
from .m09_flow import money
from .m13_cases import OUTCOMES, REOPEN, SHORTCUT, STATUSES, _case, told
from .m14_orchestrator import WEIGHT, Orchestrator, _conflicts, _last
from .m16_report import VERSION_STATUS, Sources, _minor, _order, clock, unsupported

FORMAT, LIMIT = "assistant-context-1.0", 16000                   # знаков текста; предел технический, на модели не подбирался
LAYERS = {"source": "строка файла", "fact": "факт из файла", "calc": "расчёт программы", "hypothesis": "версия, не факт", "conflict": "противоречие", "gap": "неизвестно", "answer": "ответ человека, не проверен", "assumption": "допущение", "decision": "решение человека", "record": "запись дела"}
TYPES = {"operation": "объяснение операции", "account": "что известно о счёте", "chain": "цепочка переводов", "versions": "сравнение версий", "conflicts": "противоречия", "unknowns": "что неизвестно", "next": "следующий вопрос"}
PREFIX = {"source": "T", "calc": "E", "hypothesis": "H"}


class ContextError(CaseError):
    """Контекст не собран. code — причина отказа помощника."""
    def __init__(self, code: str, text: str): super().__init__(text); self.code = code


class ReadOnly:
    """Дела только для чтения: других методов у помощника нет, поэтому изменить дело ему нечем."""
    class _Log:
        def __init__(self, log): self.rows, self.state = log.rows, log.state
        def __getattr__(self, name): raise CaseError(f"M15 только читает дело: действия «{name}» у него нет.")

    def __init__(self, cases): self.folder, self.log, self.get, self.evidence_store = cases.folder, self._Log(cases.log), cases.get, cases.evidence_store; self._evidence_now = cases._evidence_now
    def __getattr__(self, name): raise CaseError(f"M15 только читает дело: действия «{name}» у него нет.")


# --- псевдонимы
def _any(ids): return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True)) + r")(?![\w-])") if ids else re.compile(r"(?!)")


class Aliases:
    """T1, T2 вместо операций, A1, A2 вместо счетов. Таблица нигде не хранится: её заново строит код по журналу дела."""

    def __init__(self, operations, accounts, real):
        self.real = set(real) | set(operations) | set(accounts)
        if short := [i for i in self.real if re.fullmatch(r"\d{1,4}", i)]: raise ContextError("identifiers", f"В данных есть короткие числовые идентификаторы ({len(short)}). Их нельзя надёжно отличить от сумм и количеств, поэтому скрыть их нельзя.")
        if both := set(operations) & set(accounts): raise ContextError("identifiers", f"Одинаковые номера у счёта и операции: {len(both)}. Псевдонимы были бы неоднозначны.")
        self.of = {}
        for letter, ids in (("T", operations), ("A", accounts)):
            while any(f"{letter}{n}" in self.real for n in range(1, len(ids) + 1)): letter += "x"
            self.of.update({i: f"{letter}{n}" for n, i in enumerate(dict.fromkeys(ids), 1)})
        self.back = {v: k for k, v in self.of.items()}; self.operations = {self.of[i] for i in operations}; self.accounts = {self.of[i] for i in accounts}; self._hide, self._show, self._real = _any(self.of), _any(self.back), _any(self.real)

    def hide(self, text: str) -> str: return self._hide.sub(lambda m: self.of[m.group()], text)
    def show(self, text: str) -> str: return self._show.sub(lambda m: self.back[m.group()], text)
    def leaks(self, text: str) -> list[str]: return sorted(set(self._real.findall(text)))
    def named(self, text: str) -> set[str]: return set(self._show.findall(text))


@dataclass(frozen=True)
class Package:
    """context — единственное, что видит поставщик ответа. sources и aliases остаются у кода."""
    context: dict
    sources: dict
    aliases: Aliases


# --- сбор записей
class _Collector:
    def __init__(self, view: ReadOnly, src: Sources, type_: str, targets: list[str]):
        self.src, self.s, self.type, self.targets = src, src.state, type_, targets; s = self.s; self.case, self.rows, self.seen = _case(s), [], {}
        now = view._evidence_now(s["case_id"]); self.full = {x["evidence_id"]: src.get("evidence", x["evidence_id"]) for x in s["evidence"]}
        self.good = {i for i, e in self.full.items() if e and now.get(i) == ("verified", "current")}; self.stale = sorted(set(self.full) - self.good); self.items = {}
        for x in s["evidence"]:
            if x["evidence_id"] in self.good: self.items.setdefault(x["evidence_id"], []).append(x)
        self.stored = {i: (a, b) for i, a, b in src.store.all("select transaction_id, json_extract(raw,'$.sender_account'), json_extract(raw,'$.receiver_account') from source_row where dataset_id=?", s["dataset_id"])} if src.store else {}
        self.order = _order({i: src.get("transaction", i)["timestamp"] for i in s["transaction_ids"]}) if all(i in self.stored for i in s["transaction_ids"]) else []
        live = dataclasses.replace(self.case, status="ready_for_review") if self.case.status in ("closed", "reopened", "in_review") and self.case.hypotheses else self.case
        self.advice = Orchestrator(view).advice(s["case_id"], live); self.conflicts = _conflicts(self.case, _last(self.case)); self.answers = list(zip([e for e in src.events.values() if e["action"] == "answer"], s["answers"], strict=True))

    # запись: must — без неё ответ исказил бы дело, поэтому сокращать её нельзя
    def add(self, layer, text, sources, must=True, derived=(), links=None) -> int:
        key = (layer, text)
        if key in self.seen: old = self.rows[self.seen[key]]; old["must"] |= must; old["sources"] += [v for v in map(list, sources) if v not in old["sources"]]; return self.seen[key]
        self.seen[key] = len(self.rows); self.rows.append(dict(layer=layer, text=text, sources=[list(v) for v in sources], must=must, derived=list(derived), links=links or {})); return self.seen[key]

    def step(self, i) -> tuple: return tuple(self.full[i]["operations"].get("step", ()))
    def ops_text(self, ids) -> tuple[str, list]:
        ids = list(ids); return (", ".join(ids), []) if len(ids) <= 6 else (", ".join(ids[:6]) + f" … всего {len(ids)}", [dict(how="count", value=len(ids), of=[["transaction", v] for v in ids])])

    def operation(self, i, must=True):
        t = self.src.get("transaction", i); self.add("source", f"Операция {i}: {t['timestamp']}, {t['sender_account']} → {t['receiver_account']}, {money(_minor(t['amount']))}, строка файла {t['source_line']}.", [["transaction", i]], must)
        if near := next((v for k, v in self.order if k == i), []): names, more = self.ops_text(near); self.add("gap", f"По времени файла нельзя установить порядок операции {i} и операций: {names}.", [["transaction", v] for v in (i, *near)], True, more)

    def finding(self, i, must=None) -> int:
        """Роль записи в деле решает, что это: расчёт или неизвестное. Справочная запись обязательной не бывает, кроме границ движения денег."""
        x, e = self.items[i], self.full[i]; roles = {v["role"] for v in x}; ops, more = self.ops_text(self.step(i)); bounds = e["model"] == "bounds" and e["metric"] in ("linked_amount", "return_share")
        return self.add("gap" if roles == {"unknown"} else "calc", told(x[0]).rstrip(".") + "." + (f" Операции: {ops}." if ops else ""), [["evidence", i], ["item", i], *([["transaction", v] for v in self.step(i)] if more else [])], bool(roles - {"context"}) or bounds if must is None else must, more)

    def version(self, h) -> int:
        fam = lambda k: ", ".join(FAMILY[f] for f in h[k]) or "нет"; me = [["hypothesis", h["hypothesis_id"]]]
        if h["type"] == "H-INSUFF": return self.add("hypothesis", f"{h['type']}. {h['statement']} Статус: {VERSION_STATUS[h['status']]}. Это сообщение о пробеле, а не вывод о счетах.", me, links={"for": [], "against": []})
        side = lambda k: [self.finding(i, True) for i in h[k] if i in self.good]; ep = next((e for e in self.s["episodes"] if e["episode"] == h["episode"]), None); about, more = self.ops_text(ep["transaction_ids"]) if ep and len(self.s["episodes"]) > 1 else ("", [])
        links = {"for": side("supporting"), "against": side("contradicting")}
        n = self.add("hypothesis", f"{h['type']}. {h['statement']} Статус: {VERSION_STATUS[h['status']]}. Виды доводов за: {fam('families_for')}; против: {'решающее опровержение' if h['decisive'] and not h['families_against'] else fam('families_against')}." + (f" Опровергло бы: {TEXT[h['type']][1]}." if h["status"] != "rejected" and TEXT[h["type"]][1] else "") + (f" Операции: {about}." if about else ""), [*me, *([["case", "episodes"]] if about else []), *([["transaction", i] for i in ep["transaction_ids"]] if more else [])], True, more, links)
        if h["status"] != "rejected":
            for g in TEXT[h["type"]][2]: self.add("gap", f"Нет в файле: {g}.", me)
        return n

    def versions(self, only=None):
        for h in self.s["hypotheses"]:
            if only is None or h["type"] != "H-INSUFF" and only & {*h["supporting"], *h["contradicting"]}: self.version(h)

    def answer(self, e, x):
        q = self.src.get("question", x["request_id"]); bad = any(x["request_id"] in v["about"] for v in self.conflicts); value = money(x["minor"]) if x["minor"] is not None else x["text"] if x.get("found") is not None else "дан текстом; слова человека помощнику не передаются"
        self.add("answer", f"{q['question'] if q else 'Вопрос, которого больше нет в деле.'} Ответ: {value}. Документом не подтверждён." + (" Отсутствие документа ничего не доказывает." if q and q["kind"] == "document" and x.get("found") is False else ""), [["event", e["event_id"]], *([["question", x["request_id"]]] if q else [])])
        if x.get("effect") and not bad: self.add("assumption", f"Если ответ верен. {x['effect']['text']}", [["event", e["event_id"]], ["case", "answers"]])

    def question(self, q, full=False):
        if not q["request_id"] or not q["outcomes"]: self.add("record", f"{q['question']} {q['why']}", [*(["question", i] for i in q["about"]), ["case", "answers"], ["case", "requests"]]) if q["kind"] != "recollect" else None; return
        me = [["question", q["request_id"]]]; self.add("gap", f"{q['question']} {q['why']} Вопрос {WEIGHT[q['consequence']]}; " + ("полезен при любом ответе." if q["any_answer_helps"] else "полезен не при любом ответе."), me)
        for o in q["outcomes"] if full else (): self.add("assumption", f"Если ответ «{o['answer']}»: " + ("; ".join(dict.fromkeys(map(effect, o["effects"]))) or "ничего не изменится, и это не довод в пользу подозрения") + ".", [*me, ["case", "hypotheses"], ["case", "episodes"]])

    def common(self):
        """То, без чего любой ответ вводил бы в заблуждение: состояние, решение, противоречия, устаревшие основания."""
        s = self.s; self.add("record", f"Состояние дела: {STATUSES[s['status']]}.", [["case", "status"]])
        for e in self.src.events.values():
            p = e["payload"]
            if e["action"] == "move" and p["to"] in ("closed", "reopened"): self.add("decision", f"{clock(e['ts'])} (UTC) человек " + (f"закрыл дело: {OUTCOMES[p['outcome']] if p.get('outcome') else SHORTCUT[p['cause']]}" if p["to"] == "closed" else f"открыл дело снова: {REOPEN[p['cause']]}") + ". Обоснование помощнику не передаётся.", [["event", e["event_id"]]])
        for x in self.conflicts: self.add("conflict", f"{x['text']} Либо остаток назван неверно, либо в файле не все операции счёта. Пока это не выяснено, ответ в расчётах не участвует.", [["case", "answers"], ["case", "requests"], *(["question", i] for i in x["about"])])
        if self.stale: of = [["item", i] for i in self.stale]; self.add("gap", f"Записей доказательств, которые отклонены проверкой или не относятся к текущему анализу: {len(of)}. Они не использованы, а статусы версий посчитаны ещё с ними.", of, True, [dict(how="count", value=len(of), of=of)])

    def by_steps(self, keep) -> set: return {i for i in self.items if keep(set(self.step(i)))}
    def answers_about(self, ops, accounts=()):
        for e, x in self.answers:
            q = self.src.get("question", x["request_id"])
            if q and (set(q["transaction_ids"]) & set(ops) or {q["account_id"], *q.get("accounts", ())} & set(accounts)): self.answer(e, x)

    def collect(self):
        self.common(); getattr(self, f"_{self.type}")(); return self.rows

    def _operation(self):
        i = self.targets[0]; mine = self.by_steps(lambda v: i in v); self.operation(i); [self.finding(k) for k in self.items if k in mine]; self.versions(mine); self.answers_about([i])

    def _account(self):
        a = self.targets[0]; ops = [i for i, _ in self.order if a in self.stored[i]]; row = next(x for x in self.s["accounts"] if x["account_id"] == a); src = [["transaction", i] for i in ops]
        self.add("fact", f"Счёт {a}: {row['role']}; внутри операций дела получил {money(row['received_minor'])}, отправил {money(row['sent_minor'])}.", [*src, ["case", "accounts"]]); [self.operation(i) for i in ops]
        mine = self.by_steps(lambda v: bool(v & set(ops))); [self.finding(k) for k in self.items if k in mine]; self.versions(mine); self.answers_about((), [a])
        self.add("gap", "Балла риска в деле нет: это ядро его не считает. Признаки описывают операции, а не человека.", [["case", "evidence"]])

    def _chain(self):
        ops = self.targets or [i for i, _ in self.order]; ops = [i for i, _ in self.order if i in ops]; mine = self.by_steps(lambda v: len(v) > 1 and v <= set(ops)); [self.operation(i) for i in ops]
        whole = [k for k in self.items if k in mine and self.full[k]["metric"] == "linked_amount" and self.full[k]["model"] == "bounds"]; [self.finding(k) for k in self.items if k in mine]
        if not whole: names, more = self.ops_text(ops); self.add("gap", f"Связь денег между этими операциями программа не считала: {names}. Это не значит, что связи нет.", [["transaction", i] for i in ops], True, more)
        self.versions(mine); self.answers_about(ops)

    def _versions(self):
        self.versions(); both = {}
        for h in self.s["hypotheses"]:
            for side in ("supporting", "contradicting"):
                for i in h[side]: both.setdefault(i, {}).setdefault(side, []).append(h)
        for i, x in both.items():
            if len(x) == 2 and i in self.good: self.add("calc", f"Одна и та же запись говорит за {', '.join(dict.fromkeys(h['type'] for h in x['supporting']))} и против {', '.join(dict.fromkeys(h['type'] for h in x['contradicting']))}: {told(self.items[i][0])}", [["evidence", i], ["item", i], *(["hypothesis", h["hypothesis_id"]] for v in x.values() for h in v)])
        for q in self.advice["ranking"]: self.question(q)
        [self.answer(e, x) for e, x in self.answers]

    def _conflicts(self):
        [self.answer(e, x) for e, x in self.answers]
        for h in self.s["hypotheses"]:
            if h["contradicting"]: self.version(h)
        if not self.conflicts: self.add("record", "Программа сверяет с файлом только названные остатки. Среди них противоречий не найдено; других видов противоречий она не ищет.", [["case", "answers"], ["case", "requests"]])

    def _unknowns(self):
        for h in self.s["hypotheses"]:
            for g in TEXT[h["type"]][2] if h["type"] != "H-INSUFF" and h["status"] != "rejected" else (): self.add("gap", f"Нет в файле: {g}.", [["hypothesis", h["hypothesis_id"]]])
        for i, x in self.items.items():
            if any(v["role"] == "unknown" for v in x): self.finding(i)
        for q in self.advice["ranking"]: self.question(q)
        for k in self.s["checks"]:
            if k["status"] != "answered": self.add("gap", f"{k['question']}: {k['text']}", [["check", k["code"]]])

    def _next(self):
        a = self.advice; top = a["ranking"][:1]
        if self.s["status"] == "closed": self.add("record", "Чтобы продолжить проверку, дело должен открыть снова человек.", [["case", "status"]])
        if not top: self.add("record", f"Следующего вопроса нет. {a['stop']['text']}", [["case", "requests"], ["case", "hypotheses"]]); return
        self.question(top[0], True)
        if a["choice"]: self.add("record", f"О первом вопросе: {CHOICE[a['choice']]}", [["case", "requests"]])
        for q in a["ranking"][1:]: self.question(q)


def targets_of(state: dict, stored: dict, type_: str, ids: list[str]) -> list[str]:
    """Номера из вопроса, проверенные по делу. Неизвестный номер — отказ, а не догадка о похожем."""
    if type_ not in TYPES: raise ContextError("unclear", f"Такого вида ответа нет. Есть: {', '.join(TYPES)}.")
    ids = list(dict.fromkeys(ids)); acc = type_ == "account"; known, seen = (set(state["account_ids"]), {a for v in stored.values() for a in v}) if acc else (set(state["transaction_ids"]), set(stored))
    if gone := [i[:60] for i in ids if i not in known | seen]: raise ContextError("unknown_object", (f"Счёта «{gone[0]}» в деле нет." if acc else f"Операции «{gone[0]}» в деле нет.") + " Сведений об этом номере нет; есть ли он в исходном файле, дело не показывает.")
    if out := [i[:60] for i in ids if i not in known]: raise ContextError("outside_case", (f"Счёт «{out[0]}» в это дело не входит" if acc else f"Операция «{out[0]}» в это дело не входит") + ": строки сохранены только для сравнения с прошлым. Выводов об этом номере в деле нет.")
    if type_ in ("operation", "account") and len(ids) != 1: raise ContextError("unclear", f"Для этого ответа нужен ровно один номер {'счёта' if acc else 'операции'}.")
    if type_ == "chain" and len(ids) == 1: raise ContextError("unclear", "Цепочка — это хотя бы две операции. Без номеров берутся все операции дела.")
    if type_ not in ("operation", "account", "chain") and ids: raise ContextError("unclear", "Этот ответ даётся по делу целиком. Уберите номера или спросите об операции или счёте.")
    return ids


def build_context(view: ReadOnly, case_id: str, type: str, ids=(), limit: int = LIMIT, event_n: int | None = None) -> Package:
    """Контекст на момент записи event_n (без неё — на сейчас). Одинаковое дело и вопрос дают одинаковый контекст."""
    view.get(case_id); n = event_n or [n for n, e, _ in view.log.rows() if e.object_id == case_id][-1]; base = dict(case_id=case_id, basis=dict(event_n=n), modules=[], labels={})
    with Sources(view, base) as src:
        s = src.state; stored = {i for i, in src.store.all("select transaction_id from source_row where dataset_id=?", s["dataset_id"])} if src.store else set()
        if not s["evidence"] or not set(s["transaction_ids"]) <= stored: raise ContextError("no_evidence", "Доказательства по делу не собраны, отвечать не на чем. Это не означает, что подозрительного нет. Сначала выполните case investigate.")
        if not any(src.get("evidence", x["evidence_id"]) for x in s["evidence"]): raise ContextError("no_evidence", "Доказательства, на которые ссылается дело, не найдены в базе. Это не означает, что подозрительного нет.")
        k = _Collector(view, src, type, []); k.targets = targets_of(s, k.stored, type, list(ids)); rows = k.collect()
        report = dict(labels={}, sections=[dict(code="K", blocks=[dict({"type": "p"}, kind="fact" if r["layer"] == "source" else r["layer"], text=r["text"], sources=r["sources"], derived=r["derived"]) for r in rows])])
        if bad := [x for x in unsupported(report, src) if not x.startswith("потеряны доводы")]: raise ContextError("unverified", f"Контекст не выдан: запись не подтверждена источником. {bad[0]}")      # полноту доводов «против» здесь держит must
        first = [i for i, _ in k.order]; texts = "\n".join(r["text"] for r in rows); all_ops = set(k.stored); accounts = {a for v in k.stored.values() for a in v} | set(s["account_ids"]); found = _any(all_ops | accounts).findall(texts)
        al = Aliases(list(dict.fromkeys([*first, *(i for i in found if i in all_ops)])), list(dict.fromkeys([*(a for i in first for a in k.stored[i]), *(i for i in found if i in accounts and i not in all_ops)])), all_ops | accounts); long = [len(al.hide(r["text"])) for r in rows]
        if (need := sum(v for r, v in zip(rows, long) if r["must"])) > limit: raise ContextError("too_large", f"Обязательные записи занимают {need} знаков, предел — {limit}. Сокращать их нельзя: пропали бы противоречия или доводы. Спросите об одной операции или счёте.")
        size, kept, lost = need, [], {}
        for j, r in enumerate(rows):
            if r["must"] or size + long[j] <= limit: size += 0 if r["must"] else long[j]; kept.append(j)
            else: lost[r["layer"]] = lost.get(r["layer"], 0) + 1
        count, name = {}, {}
        for j in kept:
            r = rows[j]; p = PREFIX.get(r["layer"], "N")
            if r["layer"] == "source": name[j] = al.of[r["sources"][0][1]]; continue
            count[p] = count.get(p, 0) + 1; name[j] = f"{p}{count[p]}"
            while name[j] in al.real or name[j] in al.back: count[p] += 1; name[j] = f"{p}{count[p]}"
        entries = [dict(id=name[j], layer=rows[j]["layer"], text=al.hide(rows[j]["text"]), must=rows[j]["must"], links={a: [name[v] for v in b if v in name] for a, b in rows[j]["links"].items()}) for j in kept]
        if any(al.show(e["text"]) != rows[j]["text"] for e, j in zip(entries, kept)): raise ContextError("identifiers", "Псевдонимы не удалось заменить обратно без потерь.")
        ctx = dict(format=FORMAT, type=type, targets=[al.of[i] for i in k.targets], basis=dict(case_id=case_id, event_n=n, case_version=s["version"], state_hash=state_hash(s)), layers={x: LAYERS[x] for x in LAYERS if any(e["layer"] == x for e in entries)}, entries=entries, omitted=[dict(layer=a, count=b) for a, b in lost.items()], evidence=dict(used=len(k.good), outdated=len(k.stale)), limit=limit, size=size)
        if leak := al.leaks("\n".join([*(e["text"] for e in entries), *ctx["targets"]])): raise ContextError("identifiers", f"В контексте остался настоящий идентификатор ({len(leak)}). Контекст не выдан.")
        return Package(ctx, {name[j]: rows[j]["sources"] for j in kept}, al)


def context_hash(context: dict) -> str: return hash_json(context)
