"""M15. Помощник аналитика без модели ИИ: объясняет дело по его же записям и отказывает, когда объяснять нечем.

Вопрос → вид ответа → контекст с псевдонимами → черновик поставщика → проверка → показ с настоящими номерами → запись в свой журнал.
Сейчас поставщик один — шаблон: это отбор и порядок проверенных записей, а не рассуждение. Модели, сети и ключей здесь нет.
Дело помощник только читает (ReadOnly). Его журнал лежит отдельно: папка assistant рядом с делами, тот же цепной журнал, что в M17.
"""
from __future__ import annotations

import json
import re

from .assistant_answer import KINDS, REASON, TemplateProvider, request, verify
from .assistant_context import LAYERS, LIMIT, TYPES, ContextError, ReadOnly, build_context, context_hash
from .case_log import Actor, CaseError, CaseLog
from .identity import canonical_json, code_hash

MODULE, VERSION, FORMAT = "M15", "1.0.0", "assistant-1.0"
CODE = code_hash("assistant_context.py", "assistant_answer.py", "m15_assistant.py")
AUTHORITY = "Помощник не принимает решений, не меняет версии, доказательства и баллы и никого не признаёт виновным. Это делает человек: case close, case reopen, case answer. Помощник может показать, что известно и чего не хватает."
UNCLEAR = "Вопрос не удалось однозначно отнести к одному виду ответа. Назовите вид: " + ", ".join(f"{k} — {v}" for k, v in TYPES.items()) + "."
DECIDE = re.compile(r"\b(?:закр(?:ой|ыть|ойте)|откр(?:ой|ойте|ыть)|прими(?:те)?|принять|вынес(?:и|ти)|реши(?:те)?\b|подтверди|отклони|измени|исправь|повысь|понизь|поставь|удали|заблокир|признай|виновен|виноват|виновн|преступ|мошенни)", re.I)
TOPIC = {"conflicts": r"противореч|не сход", "unknowns": r"неизвестн|не хватает|пробел|чего нет|не установлен", "next": r"следующ|что дальше|что спросить|какой вопрос|что делать", "versions": r"верси|гипотез|альтернатив", "chain": r"цепоч|маршрут|\bпуть|\bпути|движени\w* денег|связаны"}


def recognise(text: str, operations, accounts) -> tuple[str, list[str]]:
    """Вид ответа и номера по словам вопроса. Правила простые и видимые: подошло несколько видов или ни одного — отказ, а не угадывание."""
    text = " ".join((text or "").split())
    names = lambda ids: [i for i in sorted(ids, key=lambda i: text.find(i)) if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", text)]
    ops, acc = names(operations), names(accounts); rest = text
    for i in sorted([*ops, *acc], key=len, reverse=True): rest = re.sub(rf"(?<![\w-]){re.escape(i)}(?![\w-])", " ", rest)      # слова внутри номера вопросом не считаются
    if DECIDE.search(rest): raise ContextError("authority", AUTHORITY)
    if strange := re.search(r"(?<![\w-])[A-Za-z]{1,5}[-_]?\d{3,}(?![\w-])", rest): raise ContextError("unknown_object", f"Номера «{strange.group()}» в деле нет. Сведений о нём нет; есть ли он в исходном файле, дело не показывает.")
    topics = [k for k, v in TOPIC.items() if re.search(v, rest, re.I)]
    if ops and acc or len(acc) > 1 or len(topics) > 1: raise ContextError("unclear", UNCLEAR)
    if topics == ["chain"] and not acc or not topics and len(ops) > 1: return "chain", ops
    if topics and (ops or acc): raise ContextError("unclear", UNCLEAR)
    if topics: return topics[0], []
    if ops: return "operation", ops
    if acc: return "account", acc
    raise ContextError("unclear", UNCLEAR)


def _reduce(s, e, p): return dict(answers=(s or {}).get("answers", 0) + 1, version=(s or {}).get("version", 0) + 1)


class Assistant:
    def __init__(self, cases, provider=None, limit: int = LIMIT): self.view, self.provider, self.limit, self._log, self.folder = ReadOnly(cases), provider or TemplateProvider(), limit, None, cases.folder / "assistant"

    @property
    def log(self) -> CaseLog:
        self._log = self._log or CaseLog(self.folder, _reduce); return self._log

    def close(self): self._log and self._log.close()

    # --- ответ
    def ask(self, case_id: str, actor: Actor, text: str | None = None, type: str | None = None, ids=()) -> dict:
        if actor.valid().kind != "human": raise CaseError("Помощника спрашивает только человек.")
        self.view.get(case_id); s = self.view.log.state(case_id); ids, words, pack = list(ids), type is None, None
        try:
            if type is None: type, ids = recognise(text, *self._known(s)) if not ids else (_ for _ in ()).throw(ContextError("unclear", "К номерам нужен вид ответа: --type."))
            pack = build_context(self.view, case_id, type, ids, self.limit)
        except ContextError as e: return self._refuse(case_id, actor, type, words, e.code, str(e))
        draft, who, fallback = None, self.provider, None
        try:
            out = who.ask(request(pack.context)); fallback = None if out.get("stop") == "complete" else f"поставщик не закончил ответ: {str(out.get('stop'))[:40]}"; draft = out.get("parsed")
        except Exception as e: fallback = f"ошибка поставщика: {e.__class__.__name__}"
        got = verify(draft, pack.context, pack.aliases) if not fallback else None; tried = got["rejected"] if got else []
        if got and got["schema"]: fallback = got["schema"]
        elif got and not got["drafted"]: fallback = "ни одно утверждение черновика не прошло проверку"
        if fallback: who = TemplateProvider(); got = verify(who.ask(request(pack.context))["parsed"], pack.context, pack.aliases)
        c = pack.context; refs = list(dict.fromkeys(r for x in got["claims"] for r in x["refs"])); used = {r: [i for k, i in pack.sources[r] if k in ("evidence", "hypothesis", "question", "event")] for r in refs}
        links = {e["id"]: e["links"] for e in c["entries"] if any(e["links"].values())}; got["claims"] = [dict(x, links=links[x["refs"][0]]) if x["kind"] == "hypothesis" and x["refs"][0] in links else x for x in got["claims"]]
        rec = dict(format=FORMAT, module=dict(version=VERSION, code_hash=CODE), case_id=case_id, request=dict(type=type, targets=c["targets"], from_words=words), context=dict(hash=context_hash(c), limit=c["limit"], size=c["size"], omitted=c["omitted"], evidence=c["evidence"], **c["basis"]), provider=dict(name=who.name, version=who.version, ai=who.ai), fallback=fallback, status="answered", refusal=None,
                   claims=got["claims"], sources=used, checks=dict(claims=len(got["claims"]), added_by_code=got["added"], unused=got["unused"], rejected=tried or got["rejected"]))
        if leak := pack.aliases.leaks(canonical_json({k: v for k, v in rec.items() if k not in ("format", "case_id")})): raise CaseError(f"Ответ не записан и не выдан: в записи остался настоящий идентификатор ({len(leak)}).")
        return self._save(case_id, actor, rec, pack.aliases)

    def _known(self, s) -> tuple[set, set]:
        if not (self.view.folder / "evidence.db").exists(): return set(s["transaction_ids"]), set(s["account_ids"])
        with self.view.evidence_store() as st: rows = st.all("select transaction_id, json_extract(raw,'$.sender_account'), json_extract(raw,'$.receiver_account') from source_row where dataset_id=?", s["dataset_id"])
        return {r[0] for r in rows} | set(s["transaction_ids"]), {a for r in rows for a in r[1:]} | set(s["account_ids"])

    def _refuse(self, case_id, actor, type_, words, code, text) -> dict:
        """Отказ тоже записывается, но без текста вопроса и номеров: в них может быть что угодно."""
        rec = dict(format=FORMAT, module=dict(version=VERSION, code_hash=CODE), case_id=case_id, request=dict(type=type_ if type_ in TYPES else None, targets=[], from_words=words), context=None, provider=None, fallback=None, status="refused", refusal=code, claims=[], sources={}, checks=dict(claims=0, added_by_code=0, unused=0, rejected=[]))
        return dict(self._save(case_id, actor, rec, None), shown=f"ОТВЕТА НЕТ\n  {text}")

    def _save(self, case_id, actor, rec, al) -> dict:
        state = self.log.commit(case_id, "ask", actor, f"вопрос помощнику: {rec['request']['type'] or 'вид не определён'}", rec, lambda *_: None)
        return dict(rec, no=state["answers"], type=rec["request"]["type"], ai=bool(rec["provider"] and rec["provider"]["ai"]), rejected=rec["checks"]["rejected"], shown=al.show(text_of(rec)) if al else "")

    # --- журнал помощника
    def history(self, case_id: str) -> list[dict]:
        if not self.folder.exists(): return []
        if bad := self.log.problems(): raise CaseError(bad[0] + " Ответы из повреждённого журнала не показываются.")
        return [dict(json.loads(p), no=n, at=e.ts, actor=e.actor_id) for n, (e, p) in enumerate([(e, p) for _, e, p in self.log.rows() if e.object_id == case_id and e.action == "ask"], 1)]

    def record(self, case_id, no=None) -> dict:
        rows = self.history(case_id)
        if not rows or no is not None and not 1 <= no <= len(rows): raise CaseError("Такого ответа помощника нет.")
        return rows[(no or len(rows)) - 1]

    def show(self, case_id: str, no: int | None = None) -> str:
        """Старый ответ с настоящими номерами. Таблица псевдонимов строится заново по делу на тот момент."""
        rec = self.record(case_id, no); return text_of(rec) if rec["status"] == "refused" else self._again(rec).aliases.show(text_of(rec))

    def _again(self, rec): return build_context(self.view, rec["case_id"], rec["request"]["type"], self._targets(rec), rec["context"]["limit"], rec["context"]["event_n"])

    def _targets(self, rec):
        if not rec["request"]["targets"]: return []
        whole = build_context(self.view, rec["case_id"], "versions", (), 10**9, rec["context"]["event_n"]).aliases; return [whole.back[i] for i in rec["request"]["targets"]]      # операции и счета дела во всех видах ответа нумеруются одинаково: они идут первыми

    def check(self, case_id: str, no: int | None = None) -> list[str]:
        """Журнал цел, контекст того момента воспроизводится, и каждое утверждение им подтверждено."""
        if bad := self.log.problems(): return bad
        rec = self.record(case_id, no)
        if rec["status"] == "refused": return []
        try: p = self._again(rec)
        except CaseError as e: return [f"контекст не воспроизводится: {e}"]
        out = [] if context_hash(p.context) == rec["context"]["hash"] else ["контекст изменился после ответа: " + ("ответ составлен другой версией программы" if rec["module"]["code_hash"] != CODE else "часть доказательств устарела или отклонена")]; got = verify(dict(format="assistant-draft-1.0", type=rec["request"]["type"], claims=[{k: x[k] for k in ("kind", "text", "refs")} for x in rec["claims"]]), p.context, p.aliases)
        return out + [f"утверждение {x['n']}: {REASON[x['code']]}" for x in got["rejected"]] + ([f"потеряно обязательных записей: {got['added']}"] if got["added"] else [])


def text_of(rec: dict) -> str:
    """Ответ для чтения: вид каждого утверждения и его источник видны сразу."""
    if rec["status"] == "refused": return f"ОТВЕТА НЕТ ({rec['refusal']})"
    out = [f"{TYPES[rec['request']['type']].upper()}{': ' + ', '.join(rec['request']['targets']) if rec['request']['targets'] else ''}", "Составлено " + ("моделью и проверено кодом. Это черновик, требует проверки аналитиком." if rec["provider"]["ai"] else "по шаблону из записей дела, без модели ИИ.")]; last = None
    for x in sorted(rec["claims"], key=lambda x: list(dict.fromkeys(y["kind"] for y in rec["claims"])).index(x["kind"])):
        if x["kind"] != last: out += ["", KINDS[x["kind"]].upper()]; last = x["kind"]
        proof = [i for r in x["refs"] for i in rec["sources"].get(r, ()) if i.startswith("evd_")] if x["kind"] == "calc" else []; out.append(f"  [{', '.join([*x['refs'], *proof])}] {x['text']}"); out += [f"       {name}: {', '.join(ids)}" for name, ids in (("за", x.get("links", {}).get("for")), ("против", x.get("links", {}).get("against"))) if ids]
    if n := len(rec["checks"]["rejected"]): out += ["", f"Не показано неподтверждённых утверждений черновика: {n}."]
    if rec["fallback"]: out += ["", f"Черновик поставщика не использован, ответ собран по шаблону. Причина: {rec['fallback']}."]
    if n := rec["checks"]["unused"]: out += ["", f"Есть ещё справочные записи по этому вопросу: {n}. Доводами они не считаются и здесь не показаны; все они есть в отчёте по делу."]
    if n := sum(x["count"] for x in rec["context"]["omitted"]): out += ["", f"Из-за предела размера в контекст не вошли справочные записи: {n}. Они есть в отчёте по делу."]
    return "\n".join(out)
