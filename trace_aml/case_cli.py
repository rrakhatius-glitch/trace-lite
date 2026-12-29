"""Команды дел: python -m trace_aml case <команда>. Список: python -m trace_aml case --help."""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import advice_text, analyze_bytes, case_text
from .case_log import Actor, CaseError
from .m13_cases import OUTCOMES, REOPEN, SHORTCUT, Cases, queue, subject
from .m14_orchestrator import Orchestrator
from .m15_assistant import TYPES, Assistant
from .m16_report import Reports, lines


def _tenge(text: str) -> int:
    try: v = Decimal(text.replace(" ", "").replace(",", ".")) * 100
    except InvalidOperation as e: raise CaseError(f"«{text}» — не сумма") from e
    if not v.is_finite() or v != v.to_integral_value() or abs(v) > 10**17: raise CaseError(f"«{text}» — не сумма в тенге с точностью до тиына")
    return int(v)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m trace_aml case", description="Дела: очередь, проверка, вопросы, решение, журнал.")
    p.add_argument("--folder", default="cases", help="папка с делами и доказательствами (по умолчанию cases)"); sub = p.add_subparsers(dest="do", required=True)

    def cmd(name, text, case=True, act=True, file=False):
        x = sub.add_parser(name, help=text)
        if case: x.add_argument("case_id")
        if file: x.add_argument("--file", required=file == "need", help="CSV с операциями")
        if act: x.add_argument("--actor", default="analyst", help="условное имя, без личных данных"); x.add_argument("--reason", required=name != "investigate", default="")
        return x
    cmd("queue", "истории файла и ключевые счета", case=False, act=False, file="need")
    x = cmd("open", "открыть дело по истории", case=False, file="need"); x.add_argument("--story", action="append", required=True, metavar="sty_…", help="можно указать несколько: объединяет человек")
    cmd("list", "все дела", case=False, act=False); cmd("show", "карточка дела", act=False); cmd("next", "какой вопрос задать следующим и почему", act=False); cmd("history", "журнал дела", act=False); cmd("take", "взять в работу"); cmd("comment", "добавить заметку")
    x = cmd("investigate", "собрать доказательства и сравнить версии", file="need"); x.add_argument("--goal", default="")
    x = cmd("answer", "записать ответ извне", file=True); x.add_argument("--request", required=True); x.add_argument("--balance", help="остаток в тенге"); x.add_argument("--text", help="ответ, который нельзя свести к да или нет"); x.add_argument("--yes", dest="found", action="store_true", default=None, help="да, есть"); x.add_argument("--no", dest="found", action="store_false", help="нет")
    cmd("no-data", "внешних данных не будет"); cmd("back", "вернуть на проверку")
    x = cmd("close", "решение"); x.add_argument("--outcome", choices=OUTCOMES); x.add_argument("--evidence", action="append", default=[]); x.add_argument("--seen", type=int, help="версия дела, которую вы видели"); x.add_argument("--cause", choices=SHORTCUT)
    x = cmd("reopen", "открыть снова"); x.add_argument("--cause", required=True, choices=REOPEN)
    cmd("report", "сформировать новую версию отчёта: PDF и JSON")
    for name, text in (("report-show", "показать отчёт"), ("report-check", "проверить, что отчёт не изменён и подтверждён источниками")): cmd(name, text, act=False).add_argument("--no", type=int, help="номер версии; без него — последняя")
    x = cmd("ask", "спросить помощника: ответ из записей дела, без модели ИИ", act=False); x.add_argument("question", nargs="?", default="", help="вопрос словами"); x.add_argument("--type", choices=TYPES, help="вид ответа, если слова не подходят"); x.add_argument("--id", action="append", default=[], help="номер операции или счёта"); x.add_argument("--actor", default="analyst", help="условное имя, без личных данных")
    cmd("ask-history", "журнал помощника", act=False)
    for name, text in (("ask-show", "показать прежний ответ помощника"), ("ask-check", "проверить, что прежний ответ не изменён и подтверждён делом")): cmd(name, text, act=False).add_argument("--no", type=int, help="номер ответа; без него — последний")
    cmd("attention", "дела, где основания изменились", case=False, act=False, file=True); x = cmd("verify", "проверить журнал", case=False, act=False); x.add_argument("--mark", metavar="число:хэш", help="отметка, сохранённая раньше")
    a = p.parse_args(argv)
    try:
        raw = Path(a.file).read_bytes() if getattr(a, "file", None) else None; run = analyze_bytes(raw, Path(a.file).name) if raw is not None else None
        if run and not run.accepted: raise CaseError("Файл отклонён проверкой: запустите python -m trace_aml с этим файлом, чтобы увидеть причины.")
        if a.do != "open" and not (Path(a.folder) / "cases.db").exists():
            if a.do == "queue": print(case_text.queue(queue(run), {})); return 0
            raise CaseError(f"Дел в папке «{a.folder}» нет.")
        me = Actor("human", getattr(a, "actor", "analyst"))
        with Cases(a.folder) as c:
            guide = Orchestrator(c)
            papers = Reports(c)
            if a.do == "report":
                x = papers.create(a.case_id, me, a.reason); print(f"Отчёт, версия {x['no']}:\n  {x['pdf']}\n  {x['json']}\nSHA-256 JSON: {x['json_sha256']}\nПроверить: case report-check {a.case_id} --no {x['no']}"); return 0
            if a.do == "report-show": print("\n".join(lines(papers.load(a.case_id, a.no)))); return 0
            if a.do == "report-check": bad = papers.verify(a.case_id, a.no); print("\n".join(f"нарушение: {x}" for x in bad) or "Отчёт не изменён, журнал цел, все числа и ID найдены в источниках."); return 1 if bad else 0
            if a.do.startswith("ask"):
                helper = Assistant(c)
                try:
                    if a.do == "ask": x = helper.ask(a.case_id, me, a.question, a.type, a.id); print(f"{x['shown']}\n\nЗапись {x['no']} в журнале помощника.")
                    elif a.do == "ask-history": c.get(a.case_id); print("\n".join(f"{x['no']}  {x['at']}  {x['actor']}  {TYPES.get(x['request']['type'], 'вид не определён')}{' ' + ', '.join(x['request']['targets']) if x['request']['targets'] else ''} — {'отказ: ' + x['refusal'] if x['refusal'] else 'ответ, утверждений ' + str(x['checks']['claims'])}" for x in helper.history(a.case_id)) or "Помощника об этом деле не спрашивали.")
                    elif a.do == "ask-show": print(helper.show(a.case_id, a.no))
                    else: bad = helper.check(a.case_id, a.no); print("\n".join(f"нарушение: {x}" for x in bad) or "Ответ не изменён, журнал помощника цел, все утверждения подтверждены делом."); return 1 if bad else 0
                finally: helper.close()
                return 0
            if a.do == "next": print(advice_text.advice(guide.advice(a.case_id))); return 0
            if a.do == "queue": print(case_text.queue(queue(run), {frozenset(x.transaction_ids): x for x in c.list()})); return 0
            if a.do == "list": print("\n".join(map(case_text.line, c.list())) or "Дел нет."); return 0
            if a.do == "history": c.get(a.case_id); print(case_text.history(c.events(a.case_id))); return 0
            if a.do == "attention": print("\n".join(f"{x['case_id']} ({case_text.STATUSES[x['status']]}): {'; '.join(x['reasons'])}" for x in c.attention(run)) or "Изменений нет."); return 0
            if a.do == "verify":
                try: mark = (int(a.mark.split(":")[0]), a.mark.split(":")[1]) if a.mark else None
                except (ValueError, IndexError) as e: raise CaseError("Отметка записывается как число:хэш.") from e
                bad = c.problems(mark); print("\n".join(f"нарушение: {x}" for x in bad) or "Журнал цел. Отметка: {}:{}\nСохраните её отдельно: без неё нельзя заметить удаление последних записей.".format(*c.log.head())); return 1 if bad else 0
            if a.do == "open": case = c.open(subject(run, *a.story), me, a.reason)
            elif a.do == "show": case = c.get(a.case_id)
            elif a.do == "take": case = c.move(a.case_id, "in_review", me, a.reason, assignee=a.actor)
            elif a.do == "comment": case = c.comment(a.case_id, me, a.reason)
            elif a.do == "answer": case = guide.answer(a.case_id, run, a.request, me, a.reason, minor=None if a.balance is None else _tenge(a.balance), text=a.text, found=a.found)
            elif a.do == "no-data": case = c.move(a.case_id, "ready_for_review", me, a.reason)
            elif a.do == "back": case = c.move(a.case_id, "evidence_gathering", me, a.reason)
            elif a.do == "reopen": case = c.move(a.case_id, "reopened", me, a.reason, cause=a.cause)
            elif a.do == "close": case = c.move(a.case_id, "closed", me, a.reason, cause=a.cause) if a.cause else c.close(a.case_id, me, a.outcome, a.reason, a.evidence, a.seen)
            else:
                case = guide.proceed(a.case_id, run, raw, me, a.reason or "ответы добавлены") if c.get(a.case_id).status == "needs_more_data" else guide.investigate(a.case_id, run, raw, me, a.goal)
            tip = guide.advice(case.case_id) if case.status in ("needs_more_data", "ready_for_review") else None; print(case_text.card(case, c.similar(case.case_id), tip))
        return 0
    except (CaseError, OSError, ValueError, RuntimeError) as e:
        print(f"Не удалось выполнить: {e}", file=sys.stderr); return 2
