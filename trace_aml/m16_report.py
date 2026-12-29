"""M16. Отчёт по делу: снимок на один момент, где у каждого утверждения есть источник.

Ничего не пересчитывает: берёт доказательства M12 из evidence.db, дело и решения из журнала M17, предложения из M14.
Перед выдачей каждое число, дата и ID текста ищутся в названных источниках (V-07), проверяются запрещённые слова (V-08, V-09)
и полнота доводов «против» (V-10). Не нашлось — отчёта нет. Проверка находит выдуманное и чужое число, но смысла фразы не понимает.
Готовый отчёт не меняется: хэши JSON и PDF записаны событием журнала, новый отчёт — новая версия.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from . import advice_text, evidence_text, hypotheses, m13_cases, m14_orchestrator
from .advice_text import CHOICE, FAMILY
from .case_log import Actor, CaseError, state_hash
from .contracts import plain
from .identity import canonical_json
from .m09_flow import money
from .m13_cases import OUTCOMES, REOPEN, SHORTCUT, STATUSES, Cases, _case, _reduce, told
from .m14_orchestrator import WEIGHT, Orchestrator, _conflicts, _last
from .scenario_catalog import CATALOG, VERDICTS

MODULE, VERSION, FORMAT = "M16", "1.0.0", "report-1.0"
SECTIONS = (("A", "Паспорт дела"), ("B", "Резюме"), ("C", "Хронология операций"), ("D", "Денежные потоки"), ("E", "Доказательства"), ("F", "Версии происходящего"), ("G", "Ход расследования"), ("H", "Решение аналитика"), ("I", "Ограничения"))
KIND = {"fact": "факт из файла", "calc": "расчёт", "hypothesis": "версия", "assumption": "допущение", "answer": "ответ, не проверен", "decision": "решение человека", "gap": "неизвестно", "conflict": "противоречие", "quote": "слова человека", "record": "запись дела", "note": "пояснение"}
HUMAN = ("answer", "decision", "quote")
BANNED = re.compile(r"преступ|отмы(л|в)|мошен|виновен|виновн|доказано|вероятность преступления", re.I)
SAME = re.compile(r"[^.]*\bте же (?:самые )?(?:деньги|тенге)\b[^.]*", re.I)       # V-09: «те же деньги» требует подтверждённой связи, а её нет; отрицание допустимо
VERSION_STATUS = {"open": "доводов нет ни за, ни против", "plausible": "возможна", "supported": "подкреплена", "contested": "спорная", "rejected": "отклонена"}
MODELS = ("fifo", "lifo", "pro_rata")
STATE = {"ok": "", "insufficient_data": "мало данных", "not_applicable": "неприменимо", "not_computed": "не считается"}


class ReportError(CaseError):
    """Отчёт не выдан: в нём есть утверждение без подтверждения. args[1] — все такие утверждения."""

    def __str__(self): return self.args[0]


# --- источники
class Sources:
    """Всё, на что может сослаться отчёт, в том виде, в каком оно было на момент отчёта."""

    def __init__(self, cases: Cases, basis: dict):
        self.cases, self.case_id, b = cases, basis["case_id"], basis["basis"]; self.events, state = {}, None
        for n, e, payload in cases.log.rows():
            if n > b["event_n"]: break
            if e.object_id != self.case_id: continue
            data = json.loads(payload); self.events[e.event_id] = dict(plain(e), n=n, payload=data)
            if e.action != "denied": state = json.loads(canonical_json(_reduce(state, e, data)))
        self.items = {}
        for x in (state or {}).get("evidence", ()): self.items.setdefault(x["evidence_id"], []).append(x)
        self.state, self.modules, self.cache = state, {m["module_id"]: m for m in basis["modules"]}, {}; self.store = cases.evidence_store() if (cases.folder / "evidence.db").exists() else None

    def __enter__(self): return self
    def __exit__(self, *_): self.store and self.store.close()

    def get(self, kind: str, i: str):
        """Объект или None, если его нет."""
        s = self.state or {}; one = lambda rows, k: next((x for x in rows if x[k] == i), None)
        if kind == "event": return self.events.get(i)
        if kind == "case": return s.get(i)
        if kind == "item": return self.items.get(i)                                  # роль этой записи в деле, а не все доказательства сразу
        if kind == "question": return one(s.get("requests", ()), "request_id")
        if kind == "hypothesis": return one(s.get("hypotheses", ()), "hypothesis_id")
        if kind == "check": return one(s.get("checks", ()), "code")
        if kind == "module": return self.modules.get(i)
        if self.store is None: return None
        if kind == "evidence": return (e := self.store.get(i)) and plain(e)
        if kind == "transaction":
            r = self.store.one("select source_line, raw from source_row where dataset_id=? and transaction_id=?", s.get("dataset_id"), i); return r and dict(json.loads(r[1]), source_line=r[0])
        if kind == "dataset": return (r := self.store.one("select dataset_id, sha256, rows from dataset where dataset_id=?", i)) and dict(zip(("dataset_id", "sha256", "rows"), r))
        if kind == "run": return (r := self.store.one("select manifest from run where run_id=?", i)) and dict(json.loads(r[0]), run_id=i)
        return None

    def words(self, kind: str, i: str):
        """(весь текст источника, все его числа, суммы в тиынах)."""
        if (kind, i) not in self.cache:
            x = self.get(kind, i); text, numbers, minors = [], set(), set()

            def walk(v):
                if isinstance(v, dict): [walk(k) or walk(w) for k, w in v.items()]
                elif isinstance(v, (list, tuple)): [walk(w) for w in v]
                elif isinstance(v, bool) or v is None: pass
                elif isinstance(v, (int, float)): numbers.add(float(v)); minors.add(v)
                else: text.append(v)
            if x is None: self.cache[kind, i] = None; return None
            walk(x); body = "\n".join(text)
            if kind == "transaction": minors = {_minor(x["amount"])}
            minors |= {_minor(m) for m in MONEY.findall(body)}; numbers |= {_float(m) for m in NUMBER.findall(MONEY.sub(" ", body))}; self.cache[kind, i] = (body, numbers, minors)
        return self.cache[kind, i]


MONEY = re.compile(r"-?\d[\d \u00a0]*(?:,\d\d?)?(?= ₸)")
STAMP = re.compile(r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:\+00:00)?)?")
LONG = re.compile(r"\b[a-z]{2,4}_[0-9a-f]{8,16}\b|\b[0-9a-f]{64}\b")
CODE = re.compile(r"(?<!\w)[A-Za-zА-Я]+(?:-[A-Za-zА-Я]+)*-?\d[\w.]*(?<!\.)")
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?")


def _minor(s: str) -> int: a, _, b = s.replace(" ", "").replace("\u00a0", "").replace(",", ".").partition("."); return int(a) * 100 + int((b + "00")[:2]) * (-1 if a.startswith("-") else 1)
def _float(s: str) -> float: return float(s.replace(",", "."))


def clock(ts: str) -> str: return ts.replace("T", " ").replace("+00:00", "")
def says(x: dict) -> str: return " | ".join(x["cells"]) if "cells" in x else x["text"]


def statements(r: dict):
    for s in r["sections"]:
        for b in s["blocks"]:
            if b["type"] == "p": yield s["code"], b
            for x in b.get("rows", ()): yield s["code"], x


def unsupported(r: dict, src: Sources) -> list[str]:
    """V-07…V-10: утверждения, которых не подтверждают названные источники."""
    out, labels = [], r["labels"]; ids = set()
    if src.store and src.state: ids = {i for i, in src.store.all("select transaction_id from source_row where dataset_id=?", src.state["dataset_id"])} | {a["account_id"] for a in src.state["accounts"]}
    for code, x in statements(r):
        text = says(x); where = f"раздел {code}: «{text[:90]}»"; bad = lambda why: out.append(f"{where} — {why}")
        if x["kind"] not in KIND: bad(f"неизвестный вид {x['kind']}"); continue
        if x["kind"] not in HUMAN and (m := BANNED.search(text)): bad(f"запрещённое слово «{m.group()}»")
        if x["kind"] not in HUMAN and any("не означает" not in m for m in SAME.findall(text)): bad("связь названа сильнее, чем доказано: «те же деньги»")
        if not x["sources"] and x["kind"] != "note": bad("нет источника"); continue
        if x["kind"] in HUMAN and not any(k in ("event", "question") for k, _ in x["sources"]): bad("слова человека без записи журнала")
        found = {(k, i): src.words(k, i) for k, i in x["sources"]}
        if gone := [i for (_, i), w in found.items() if w is None]: bad(f"источника нет: {', '.join(gone[:3])}"); continue
        body = "\n".join(w[0] for w in found.values()) + "\n" + "\n".join(i for _, i in found); numbers = set().union(*(w[1] for w in found.values())) if found else set(); minors = set().union(*(w[2] for w in found.values())) if found else set()
        for d in x.get("derived", ()):                                               # посчитанное самим отчётом: только количество и сумма, и они пересчитываются
            real = len({tuple(v) for v in d["of"]}) if d["how"] == "count" else sum(_minor((src.get(*v) or {}).get("amount", "0")) for v in d["of"]) if d["how"] == "sum" else None
            if real != d["value"]: bad(f"производное число {d['value']} не сходится с источниками"); continue
            (minors if d["how"] == "sum" else numbers).add(d["value"])
        rest = text
        for _, i in x["sources"]: rest = re.sub(rf"(?<!\w){re.escape(labels[i])}(?!\w)", " ", rest) if i in labels else rest
        def take(pattern, ok, name):
            nonlocal rest
            for m in pattern.findall(rest):
                if not ok(m): bad(f"{name} «{m}» нет в источниках")
            rest = pattern.sub(" ", rest)
        words = [w for w in re.split(r"[\s,;:()«»|→]+", rest) if w in ids or re.fullmatch(r"(T|ACC)\d{3,}", w)]
        for w in words:
            if w not in body: bad(f"ID «{w}» нет в источниках")
        for w in sorted(set(words), key=len, reverse=True): rest = re.sub(rf"(?<![\w-]){re.escape(w)}(?![\w-])", " ", rest)
        for a in sorted((a for a in {v for _, v in x["sources"]} if len(a) > 1), key=len, reverse=True): rest = rest.replace(a, " ")
        flat = body.replace("T", " "); take(LONG, lambda m: m in body, "ID"); take(STAMP, lambda m: m in body or m.replace("T", " ") in flat, "дата"); take(MONEY, lambda m: _minor(m) in minors, "сумма"); take(CODE, lambda m: m in body, "обозначение"); take(NUMBER, lambda m: _float(m) in numbers or _float(m) / 100 in numbers and f"{m} %" in text, "число")
    shown = {i for c, x in statements(r) if c in "EF" for _, i in x["sources"]}
    if lost := sorted({i for h in (src.state or {}).get("hypotheses", ()) for i in h["contradicting"]} - shown): out.append(f"потеряны доводы «против»: {', '.join(lost)}")
    return out


# --- содержание
class _Builder:
    def __init__(self, src: Sources, base: dict):
        self.src, self.base, self.s, self.case = src, base, src.state, _case(src.state); self.sections, self.labels = [], {}; self.ev = {}
        for x in self.s["evidence"]: self.ev.setdefault(x["evidence_id"], []).append(x)
        for n, i in enumerate(sorted(self.ev, key=self._rank), 1): self.labels[i] = f"Д{n}"
        for n, q in enumerate(self.s["requests"], 1): self.labels[q["request_id"]] = f"В{n}"
        for i, e in src.events.items(): self.labels[i] = f"запись {e['n']}"
        for h in self.s["hypotheses"]: self.labels[h["hypothesis_id"]] = h["type"]
        self.full = {i: src.get("evidence", i) for i in self.ev}; self.ops = [["transaction", i] for i in self.s["transaction_ids"]] if src.store and all(src.get("transaction", i) for i in self.s["transaction_ids"]) else []

    def _rank(self, i): x = self.ev[i]; return min(("supports", "contradicts", "unknown", "context").index(v["role"]) for v in x), x[0]["episode"], x[0]["code"], x[0]["metric"], x[0]["model"] or "", i

    def section(self, code): self.blocks = []; self.sections.append(dict(code=code, title=dict(SECTIONS)[code], blocks=self.blocks))
    def head(self, text): self.blocks.append(dict(type="head", text=text))
    def p(self, kind, text, sources=(), derived=()): self.blocks.append(dict(type="p", kind=kind, text=text, sources=[list(v) for v in sources], **({"derived": list(derived)} if derived else {})))
    def note(self, text): self.p("note", text)
    def table(self, columns, shares, rows, limit=None): self.blocks.append(dict(type="table", columns=columns, shares=shares, rows=rows, limit=limit)) if rows else None
    @staticmethod
    def row(kind, cells, sources, derived=()): return dict(kind=kind, cells=list(cells), sources=[list(v) for v in dict.fromkeys(map(tuple, sources))], **({"derived": list(derived)} if derived else {}))
    @staticmethod
    def some(ids, limit=8):
        """Длинный перечень сокращается вместе с точным числом; полный список остаётся в источниках."""
        ids = list(ids); return (", ".join(ids), []) if len(ids) <= limit else (", ".join(ids[:limit]) + f" … всего {len(ids)}", [dict(how="count", value=len(ids), of=[["transaction", i] for i in ids])])
    def when(self, i): return self.src.get("transaction", i)["timestamp"]
    def events(self, action): return [e for e in self.src.events.values() if e["action"] == action]
    def ref(self, e): return ["event", e["event_id"]]

    def build(self) -> list[dict]:
        self.order = _order({i: self.when(i) for _, i in self.ops}); run = Orchestrator(self.src.cases)
        self.advice = run.advice(self.case.case_id, dataclasses.replace(self.case, status="ready_for_review") if self.case.status in ("closed", "reopened", "in_review") and self.case.hypotheses else self.case)
        for code, _ in SECTIONS: self.section(code); getattr(self, f"part_{code}")()
        return self.sections

    def part_A(self):
        s, b, r = self.s, self.base["basis"], self.base; case = lambda *f: [["case", k] for k in f]; rows = [self.row("record", ["Дело", f"{s['case_id']}\n\tверсия дела {s['version']}"], case("case_id", "version")), self.row("record", ["Отчёт", f"версия {r['no']}, сформирован {clock(r['created_at'])} (UTC)"], [["module", "report"]]),
            self.row("record", ["Состояние дела", f"после записи журнала {b['event_n']} от {clock(b['event_ts'])} (UTC)\n\tхэш состояния {b['state_hash']}"], [["module", "report"], ["event", b["event_id"]]])]
        if self.ops: rows.append(self.row("fact", ["Период операций", f"{self.when(self.order[0][0])} — {self.when(self.order[-1][0])}\n\tвремя записано в файле, часовой пояс не указан"], self.ops))
        if d := self.src.get("dataset", s["dataset_id"]): rows.append(self.row("fact", ["Источник данных", f"таблица операций, строк: {d['rows']}\n\t{d['dataset_id']}\n\tконтрольная сумма {d['sha256']}"], [["dataset", d["dataset_id"]]]))
        else: rows.append(self.row("record", ["Источник данных", s["dataset_id"]], case("dataset_id")))
        rows.append(self.row("record", ["Запуск анализа", s["run_id"]], case("run_id"))); self.table(["Поле", "Значение"], [1, 3.6], rows); self.head("Использованные модули")
        self.table(["Модуль", "Версия", "Хэш кода"], [1.6, 0.7, 3.4], [self.row("record", [f"{m['module_id']} {NAMES.get(m['module_id'], '')}".strip(), m["version"], m["code_hash"]], [["module", m["module_id"]]]) for m in r["modules"] if m["module_id"] != "report"]); self.note("Для модулей расчёта хэш сохранён при запуске анализа, для модулей дела (версии, вопросы, отчёт) взят при формировании этого отчёта.")

    def part_B(self):
        s = self.s; opened = self.events("open")[0]; self.p("quote", f"Причина открытия дела: «{opened['reason']}».", [self.ref(opened)]); codes = [c for ep in s["episodes"] for c in ep["codes"]]
        self.p("calc", f"Программа отметила форму операций: {'; '.join(f'«{CATALOG[c].title}»' for c in dict.fromkeys(codes))}. Исход проверки формы: {VERDICTS[s['priority']['verdict']][0]} ({VERDICTS[s['priority']['verdict']][1].split('. ')[0]}). Это повод посмотреть, а не вывод о нарушении.", [["case", "episodes"], ["case", "priority"]])
        self.p("record", f"Состояние дела: {STATUSES[s['status']]}.", [["case", "status"]]); closed = [e for e in self.events("move") if e["payload"]["to"] == "closed"]
        if closed and s["status"] == "closed": self.p("decision", f"Решение: {self._outcome(closed[-1]['payload'])}. Обоснование: «{closed[-1]['reason'].rstrip('.')}».", [self.ref(closed[-1])]); closed[-1]["payload"].get("outcome") == "needs_info" and self.p("record", "Дело закрыто без вывода о версиях: человек указал, что сведений не хватило.", [self.ref(closed[-1])])
        elif closed: self.p("record", "Прежнее решение есть, но дело после него открыто снова. Действующего решения нет.", [self.ref(closed[-1])])
        else: self.p("record", "Решения человека нет.", [["case", "decisions"], ["case", "status"]])
        self.head("Установлено по файлу")
        if not self.ops: self.p("record", "Строки операций ещё не сохранены в деле: доказательства не собраны.", [["case", "evidence"]])
        else:
            total = sum(_minor(self.src.get("transaction", i)["amount"]) for _, i in self.ops); self.p("fact", f"В деле операций: {len(self.ops)}, их общая сумма {money(total)}. Это не объём денег: сумма, прошедшая несколько счетов, учтена на каждом шаге.", self.ops, [dict(how="count", value=len(self.ops), of=self.ops), dict(how="sum", value=total, of=self.ops)])
            for a in s["accounts"]:
                if a["account_id"] in s["focus_accounts"]: self.p("fact", f"Ключевой счёт {a['account_id']}: {a['role']}; внутри этих операций получил {money(a['received_minor'])}, отправил {money(a['sent_minor'])}.", [*(t for t in self.ops if a["account_id"] in (self.src.get(*t)["sender_account"], self.src.get(*t)["receiver_account"])), ["case", "accounts"]])
            ways = self._bounds(whole=True)
            for x in ways[:4]: self.p("calc", x["statement"], [["evidence", x["evidence_id"]]])
            if len(ways) > 4: v = [["evidence", x["evidence_id"]] for x in ways]; self.p("calc", f"Всего таких связей: {len(v)}. Здесь первые по времени, остальные — в разделе о денежных потоках.", v, [dict(how="count", value=len(v), of=v)])
        self.head("Не установлено"); hs = s["hypotheses"]; gaps = {}
        for h in hs:
            if h["type"] != "H-INSUFF" and h["status"] != "rejected":
                for g in hypotheses.TEXT[h["type"]][2]: gaps.setdefault(g, []).append(["hypothesis", h["hypothesis_id"]])
        for g, src in gaps.items(): self.p("gap", f"Нет в файле: {g}.", src)
        for x in _conflicts(self.case, _last(self.case)): self.p("conflict", x["text"] + " Ответ противоречит данным.", [["case", "answers"], ["case", "requests"], *(["question", i] for i in x["about"])])
        left = [q for q in self.advice["ranking"] if q["request_id"] and q["outcomes"]]
        if left: self.p("gap", f"Вопросов, ответ на которые может что-то изменить: {len(left)}. Они перечислены в разделе «Ход расследования».", [["question", q["request_id"]] for q in left], [dict(how="count", value=len(left), of=[["question", q["request_id"]] for q in left])])
        if not hs: self.p("gap", "Версии ещё не сравнивались.", [["case", "hypotheses"]])

    def part_C(self):
        if not self.ops: self.p("record", "Строки операций появятся после сбора доказательств.", [["case", "evidence"]]); return
        rows, twins = [], []
        for i, unclear in self.order:
            t = self.src.get("transaction", i); names, more = self.some(unclear, 4); rows.append(self.row("fact", [t["timestamp"], i, f"{t['sender_account']} → {t['receiver_account']}", money(_minor(t["amount"])), str(t["source_line"]), f"порядок не установлен с {names}" if unclear else "—"], [["transaction", v] for v in (i, *unclear)], more)); twins += unclear
        self.note("Строки расположены по времени из файла. Номера операций и порядок строк файла последовательность не доказывают." + (" Где время совпадает или известно неточно, соседство в таблице порядком не является." if twins else ""))
        self.table(["Время", "Операция", "Отправитель → получатель", "Сумма", "Строка файла", "Замечание"], [1.45, 1.05, 2.3, 1.1, 0.7, 1.4], rows)

    def _bounds(self, whole=False) -> list[dict]:
        rows = [e for e in self.full.values() if e["metric"] == "linked_amount" and e["model"] == "bounds"]; rows.sort(key=lambda e: (-len(e["operations"].get("step", ())), e["time_from"], e["evidence_id"])); most = max((len(e["operations"].get("step", ())) for e in rows), default=0)
        seen, out = set(), []
        for e in rows:
            if e["route_id"] not in seen and (not whole or len(e["operations"].get("step", ())) == most): seen.add(e["route_id"]); out.append(e)
        return out

    def _least(self, about):
        """Показать операции, из которых следует наименьший остаток. Итог сверяется с вопросом M13; не сошёлся — отчёт так и говорит."""
        q = self.src.get("question", about[0]) if len(about) == 1 else None
        if not q or not q["least_minor"]: return
        a, me, base = q["account_id"], ["question", q["request_id"]], self.s["dataset_id"]; stored = {i: dict(json.loads(raw), source_line=n) for i, n, raw in self.src.store.all("select transaction_id, source_line, raw from source_row where dataset_id=?", base)}
        mine = {i: t for i, t in stored.items() if a in (t["sender_account"], t["receiver_account"])}; order = [i for i, _ in _order({i: t["timestamp"] for i, t in mine.items()})]; at = order.index(q["before_txn"]) if q["before_txn"] in order else 0; now = need = then = last = 0
        for k, i in enumerate(order):
            if k == at: then = now
            t = mine[i]; now += _minor(t["amount"]) * ((t["receiver_account"] == a) - (t["sender_account"] == a))
            if -now > need: need, last = -now, k + 1
        before = order[:max(at, last)]
        if need + then != q["least_minor"]: self.p("gap", f"Нижнюю границу {money(q['least_minor'])} нельзя повторить по строкам, сохранённым в деле: нужен исходный файл.", [me]); return
        self.p("calc", f"Откуда нижняя граница {money(q['least_minor'])}: это наименьший остаток счёта {a} перед операцией {q['before_txn']}, при котором операции из файла не увели бы счёт в минус. Верно, если в файле есть все операции счёта. Операции перечислены ниже.", [me, *(["transaction", i] for i in before)])
        self.table(["Время", "Операция", "Отправитель → получатель", "Сумма", "Строка файла"], [1.5, 1.1, 2.4, 1.2, 0.8], [self.row("fact", [mine[i]["timestamp"], i, f"{mine[i]['sender_account']} → {mine[i]['receiver_account']}", money(_minor(mine[i]["amount"])), str(mine[i]["source_line"])], [["transaction", i]]) for i in before], 40)

    def part_D(self):
        rows, notes = [], {}
        for e in self._bounds():
            near = {x["model"]: x for x in self.full.values() if x["route_id"] == e["route_id"] and x["metric"] == "linked_amount"}; steps, more = self.some(e["operations"]["step"], 4); src = [["evidence", x["evidence_id"]] for x in near.values()]; cells = []
            for m in MODELS: why = next((v["reason"] or STATE.get(v["status"], "") for v in e["siblings"] if v["name"] == f"linked_amount:{m}"), ""); cells.append(money(near[m]["value"]) if m in near and near[m]["value"] is not None else "не считается" if why else "—")
            rows.append(self.row("calc", [steps, money(e["lower"]), money(e["upper"]), *cells], src + ([["transaction", i] for i in e["operations"]["step"]] if more else []), more))
            for u in e["uncertainty"]: notes.setdefault(u["text"], []).append(["evidence", e["evidence_id"]])
            for a in e["alternatives"]: notes.setdefault("Другое объяснение: " + a + ".", []).append(["evidence", e["evidence_id"]])
        if rows:
            self.note("Границы показывают, сколько денег одной операции могло перейти в другую при любом допустимом остатке. «От нуля» значит, что связь необязательна. FIFO, LIFO и пропорция — учётные соглашения при наименьшем возможном остатке, а не сведения о том, что было. Для пути из нескольких переводов эти суммы не считаются; доля возврата при пропорциональном делении — отдельный расчёт в разделе «Доказательства».")
            self.table(["Операции пути", "Не меньше", "Не больше", "FIFO", "LIFO", "Пропорция"], [2.2, 1, 1, 1, 1, 1], rows, 60); self.head("Допущения и другие варианты"); self.note("Начальный остаток здесь — остаток на начало файла. В вопросах остаток указан перед конкретной операцией, поэтому числа разные. «Окно» отсчитывается назад от расхода и с длительностью круга не совпадает.")
            paths = lambda v: "\n".join(dict.fromkeys(self.some(self.full[i]["operations"]["step"], 4)[0] if len(self.full[i]["operations"]["step"]) <= 4 else self.labels[i] for _, i in v[:3])) + ("\nи другие" if len(v) > 3 else ""); self.table(["Что учтено", "К каким операциям относится"], [3.4, 1.4], [self.row("assumption", [t, paths(v)], v[:20]) for t, v in notes.items()], 30)
        else: self.p("record", "Связей между поступлениями и расходами в доказательствах дела нет.", [["case", "evidence"]])
        self.head("Известные остатки"); answers = [(e, a) for e, a in zip(self.events("answer"), self.s["answers"], strict=True) if a["minor"] is not None]
        if not answers: self.p("gap", "Остатков нет ни в файле, ни в ответах.", [["case", "answers"]])
        for e, a in answers:
            q = self.src.get("question", a["request_id"]); self.p("answer", f"Счёт {q['account_id']} перед операцией {q['before_txn']}: {money(a['minor'])}. Назвал {e['actor_id']}, источник: «{e['reason']}»." if q else f"Остаток {money(a['minor'])}, источник: «{e['reason']}».", [self.ref(e)] + ([["question", a["request_id"]]] if q else []))
            if a["effect"]: self.p("assumption" if a["effect"]["status"] == "ok" else "conflict", ("Если ответ верен. " if a["effect"]["status"] == "ok" else "") + a["effect"]["text"], [self.ref(e), ["case", "answers"]])
        if self.s.get("joint"): self.p("assumption", self.s["joint"]["text"], [["case", "joint"]])

    def _past(self, e, more) -> str:
        """Сколько прошлых операций легло в основу сравнения: рядом с доводом, а не в конце отчёта."""
        past = e["operations"].get("history", ())
        if not past or not all(self.src.get("transaction", i) for i in past): return ""
        more.append(dict(how="count", value=len(past), of=[["transaction", i] for i in past])); return f"; сравнение с прошлыми операциями: {len(past)}"

    def part_E(self):
        if not self.ev: self.p("record", "Доказательства ещё не собраны.", [["case", "evidence"]]); return
        self.note("Источник каждой записи — расчёт указанного модуля по строкам файла. Записи с пометкой «справка» и «неизвестно» в пользу версий не считаются. Доводы одного вида считаются одним доводом, сколько бы записей их ни описывало. Если рядом не сказано иное, запись проверена расчётом и относится к текущему анализу; подозрение это не подтверждает.")
        for role, title in (("supports", "За подозрительные версии"), ("contradicts", "Против подозрительных версий"), ("unknown", "Не удалось узнать"), ("context", "Справочные расчёты")):
            rows = []
            for i in sorted((i for i in self.ev if self.ev[i] and min(self.ev[i], key=lambda v: ("supports", "contradicts", "unknown", "context").index(v["role"]))["role"] == role), key=lambda i: int(self.labels[i][1:])):
                e, x = self.full[i], self.ev[i]; ops, more = self.some(e["operations"].get("step", ()), 6); lines_ = [self.src.get("transaction", t) for t in e["operations"].get("step", ())[:6]]; codes = ", ".join(dict.fromkeys(f"{v['code']} «{CATALOG[v['code']].title}»" for v in x if v["code"] in CATALOG))
                origin = f"{e['module_id']}, формула {e['formula_id']}" if e["module_id"] else "строка файла"; keys = "\t" + " ".join(e[k] for k in ("evidence_id", "calc_id", "route_id") if e[k]); state = "" if (e["verification"]["status"], e["currency"]["status"]) == ("verified", "current") else f"{evidence_text.STATUS[e['verification']['status']]}; {evidence_text.CURRENT[e['currency']['status']]}"
                rows.append(self.row("calc", [self.labels[i], told(dict(x[0])) + f"\n\tвид довода: {FAMILY.get(e['signal_family'], 'качество данных')}" + ("" if e["countable"] or role != "supports" else "; в счёт не идёт") + (f"; сценарий {codes}" if codes else "") + self._past(e, more) + (f"\n\t{state}" if state else ""), f"{origin}\n{keys}", (ops or "—") + ("\n\tстроки файла: " + ", ".join(str(t["source_line"]) for t in lines_) if lines_ and all(lines_) else "")], [["evidence", i], ["item", i], *([["transaction", t] for t in e["operations"].get("step", ())] if lines_ and all(lines_) else [])], more))
            if rows: self.head(title); role == "unknown" and self.note("Эти признаки программа пыталась проверить, но данных не хватило. Это не доводы ни за, ни против."); self.table(["№", "Что утверждает запись", "Откуда", "Операции"], [0.55, 3.1, 2.1, 1.5], rows, 40 if role == "context" else None)

    def part_F(self):
        hs = self.s["hypotheses"]
        if not hs: self.p("record", "Версии ещё не сравнивались.", [["case", "hypotheses"]]); return
        self.note("Статус версии считает программа по таблице правил, решения он не заменяет. Доводы одного вида считаются одним доводом. Ни одна версия не является установленным фактом.")
        def side(name, i):
            e = self.src.get("evidence", i); ops, more = self.some(e["operations"].get("step", ()), 6); return self.row("calc", [name, (told(dict(self.ev[i][0])) if i in self.ev else e["statement"]) + (f"\n\tоперации: {ops}" if ops else "")], [["evidence", i], ["item", i], *([["transaction", t] for t in e["operations"]["step"]] if more else [])] if i in self.ev else [["evidence", i]], more)
        for ep in self.s["episodes"]:
            mine = [h for h in hs if h["episode"] == ep["episode"]]
            if not mine: continue
            if len(self.s["episodes"]) > 1: names, more = self.some(ep["transaction_ids"]); self.head("Отдельная история"); self.p("record", f"Операции: {names}.", [["case", "episodes"], *([["transaction", i] for i in ep["transaction_ids"]] if more else [])], more)
            for h in mine:
                me = ["hypothesis", h["hypothesis_id"]]; self.head(f"{h['type']}. {h['statement']}"); fam = lambda k: ", ".join(FAMILY.get(f, f) for f in h[k]) or "нет"
                self.p("hypothesis", f"Статус: {VERSION_STATUS[h['status']]}." + (f" Виды доводов за: {fam('families_for')}; против: {fam('families_against') if h['families_against'] or not h['decisive'] else 'решающее опровержение, оно в таблице'}." if h["type"] != "H-INSUFF" else " Это сообщение о пробеле, а не вывод о счетах."), [me])
                rows = [side("За", i) for i in h["supporting"]] if h["type"] != "H-INSUFF" else []
                rows += [side("Против", i) for i in h["contradicting"]]
                if h["type"] != "H-INSUFF" and not h["contradicting"]: rows.append(self.row("record", ["Против", "Доводов против в файле не найдено. Это не подтверждает версию."], [me]))
                rows += [self.row("gap", ["Неизвестно", t], [me]) for t in h["missing"]]
                if h["type"] != "H-INSUFF" and h["status"] != "rejected": rows.append(self.row("record", ["Опровергло бы", h["refuted_by"]], [me]))
                self.table(["Сторона", "Содержание", "Источник"], [0.9, 4.6, 1], rows, 40)
        if self.advice["conditional"]:
            self.head("Если ответы верны"); self.note("Ответы человека программа не проверяла. Статусы в деле от них не меняются.")
            for v in self.advice["picture"]: self.p("assumption", f"{v['type']}. {v['statement']} Статус был бы: {advice_text.STATUS[v['status']]}" + (f"; против: {', '.join(FAMILY[f] for f in v['against'])}" if v["against"] else "") + ".", [["case", "answers"], ["case", "hypotheses"], ["case", "episodes"], *(["event", e["event_id"]] for e in self.events("answer"))])

    def part_G(self):
        s, a = self.s, self.advice
        if s["checks"]: self.head("Проверки по файлу"); self.table(["Проверка", "Результат", "Содержание"], [1.7, 1, 3.6], [self.row("calc" if k["status"] == "answered" else "gap", [f"{k['code']} {k['question']}", {"answered": "ответ есть", "unanswered": "в файле ответа нет", "unavailable": "не выполнена"}[k["status"]], k["text"]], [["check", k["code"]], *(["evidence", i] for i in k["evidence_ids"][:20])]) for k in s["checks"]])
        if s["requests"]:
            self.head("Вопросы вне файла"); self.note("Очерёдность предлагает программа. Она подставляет каждый возможный ответ и смотрит, изменятся ли версии; шансов и стоимости ответа она не знает."); rank = {q["request_id"]: q for q in a["ranking"] if q["outcomes"]}; aside = {q["request_id"]: q["reason"] for q in a["set_aside"]}; said = _last(self.case); first = {}
            for e in self.events("advise"):
                if e["payload"]["next"]: first.setdefault(e["payload"]["next"][0], e)
            lead_ = next(iter(a["ranking"]), None); top = lead_["request_id"] if lead_ and lead_["outcomes"] else None; rows = []
            for q in s["requests"]:
                i = q["request_id"]; r = rank.get(i); lead = first.get(i)
                why = ([f"{WEIGHT[r['consequence']]}; {'полезен при любом ответе' if r['any_answer_helps'] else 'полезен не при любом ответе'}"] if r else [aside[i]] if i in aside else []) + (["сейчас предложен первым"] if i == top else [f"предлагался первым, запись {lead['n']}"] if lead else [])
                rows.append(self.row("record", [f"{self.labels[i]}\n\t{i}", f"{q['question']}\n\t{q['why']}", "; ".join([*why, *(["ответ уже есть"] if i in said else [])]) or "очерёдность не считалась", "ответ записан, не проверен" if i in said else "не задан"], [["question", i], *([self.ref(lead)] if lead else [])]))
            self.table(["№", "Вопрос и зачем он нужен", "Почему такая очерёдность", "Состояние"], [0.95, 3, 1.7, 0.9], rows)
            if lead_ and not top: self.p("record", f"{'Незавершённый шаг' if s['status'] == 'closed' else 'Следующий шаг'}: {lead_['question']} Это нужно решить до остальных вопросов.", [["question", i] for i in lead_["about"]] or [["case", "requests"]])
            elif a["choice"] and top: self.p("record", f"О первом вопросе: {CHOICE[a['choice']]}", [["question", top]])
        if s["status"] == "closed" and a["ranking"]: self.p("record", "Дело закрыто, вопросы остались без ответа. Чтобы продолжить проверку, его нужно открыть снова.", [["case", "status"], ["case", "requests"]])
        got = list(zip(self.events("answer"), s["answers"], strict=True))
        if got:
            self.head("Ответы человека"); rows = []
            for e, x in got: q = self.src.get("question", x["request_id"]); rows.append(self.row("answer", [clock(e["ts"]), (q["question"] if q else x["request_id"]), f"{money(x['minor']) if x['minor'] is not None else x['text']}\n\tисточник: {e['reason']}\n\tзаписал {e['actor_id']}; не проверен"], [self.ref(e), *([["question", x["request_id"]]] if q else [])]))
            self.table(["Когда (UTC)", "Вопрос", "Ответ", "Источник"], [1.2, 2.7, 2, 0.8], rows)
        elif s["requests"]: self.p("record", "Ответов нет.", [["case", "answers"]])
        if odd := _conflicts(self.case, _last(self.case)): self.head("Противоречия"); [(self.p("conflict", f"{x['text']} Ответ противоречит данным и в расчётах версий не участвует.", [["case", "answers"], ["case", "requests"], *(["question", i] for i in x["about"])]), self._least(x["about"])) for x in odd]
        if s["stop_reason"]: self.p("record", f"Остановка проверки: {s['stop_reason']}. {'Данные противоречат друг другу, либо доказательства собрать не из чего.' if s['stop_reason'] == 'STOP-E' else 'Полезных действий для программы не осталось.'}", [["case", "stop_reason"]])
        self.head("Журнал дела"); who = {"human": "человек", "system": "программа", "ai": "ИИ"}
        self.table(["Запись", "Когда (UTC)", "Кто", "Действие и причина"], [0.8, 1.4, 1.2, 3.6], [self.row("quote" if e["actor_type"] == "human" else "record", [str(e["n"]), clock(e["ts"]), f"{who[e['actor_type']]} {e['actor_id']}", f"{ACTION.get(e['action'], e['action'])}{': ' + STATUSES[e['payload']['to']] if e['action'] == 'move' else ''}\n\t{e['reason']}\n\t{e['event_id']}"], [self.ref(e)]) for e in self.src.events.values()]); self.note("Запись об этом отчёте появится в журнале после его создания, поэтому здесь её нет. Версия дела растёт не при каждой записи: отказ и отчёт её не меняют.")

    @staticmethod
    def _outcome(p): return OUTCOMES[p["outcome"]] if p.get("outcome") else SHORTCUT[p["cause"]]

    def part_H(self):
        moves = [e for e in self.events("move") if e["payload"]["to"] in ("closed", "reopened")]
        if not any(e["payload"]["to"] == "closed" for e in moves): self.p("record", "Решения нет. Программа решений не принимает и не предлагает.", [["case", "decisions"], ["case", "status"]]); return
        rows = []
        for e in moves:
            p = e["payload"]
            if p["to"] == "closed": rows.append(self.row("decision", [clock(e["ts"]), e["actor_id"], f"{self._outcome(p)}\n«{e['reason']}»" + (f"\n\tчеловек видел версию дела {p['seen']}" if p.get("seen") else ""), ", ".join(f"{self.labels[i]} ({i})" if i in self.labels else i for i in p.get("evidence_ids", ())) or "—"], [self.ref(e), *(["evidence", i] for i in p.get("evidence_ids", ()))]))
            else: rows.append(self.row("decision", [clock(e["ts"]), e["actor_id"], f"дело открыто снова: {REOPEN[p['cause']]}\n«{e['reason']}»", "—"], [self.ref(e)]))
        self.table(["Когда (UTC)", "Автор", "Решение и обоснование", "Доказательства"], [1.3, 0.9, 3, 1.8], rows); self.note("Автор указан условным именем: личность программа не проверяла. Проверка вторым лицом не проводилась. Обоснование — слова аналитика, программа его не проверяла." + (" Ответы, полученные по делу, тоже не проверены документами." if self.s["answers"] else ""))
        if self.s["status"] != "closed": self.p("record", "Сейчас действующего решения нет: после последнего решения дело открыто снова.", [["case", "status"]])

    def part_I(self):
        self.note("По одним переводам нельзя установить ни намерение, ни личность владельца, ни назначение денег. Отчёт этого не утверждает."); self.note("Данные синтетические. Пороги признаков экспертные: на размеченных данных они не проверены."); self.note("Проверка отчёта подтверждает, что каждое число и каждый ID есть в названном источнике. Верность толкования должен оценить человек."); rows = {}
        for i, e in self.full.items():
            for t in e["limitations"]: t = t if t[:1].isupper() else f"Надёжность показателя: {t}."; rows.setdefault(t, []).append(["evidence", i])
            for q in e["data_quality"]: rows.setdefault(f"Качество данных: {q['text'] if 'text' in q else q['code']}", []).append(["evidence", i])
        if any(u for _, u in self.order): self.p("gap", "Порядок части операций по времени файла установить нельзя. Они отмечены в хронологии.", [["transaction", i] for i, u in self.order if u])
        if waits := [["question", q["request_id"]] for q in self.s["requests"] if q["request_id"] not in _last(self.case)]: self.p("gap", f"Вопросов без ответа: {len(waits)}. Нет ответа — не довод ни за, ни против.", waits, [dict(how="count", value=len(waits), of=waits)])
        if self.s["answers"]: self.p("gap", "Ответы человека документально не проверены. Выводы из них показаны как допущения.", [["case", "answers"]])
        if rows: self.head("Пределы расчётов"); self.table(["Ограничение", "Источник"], [5, 1.4], [self.row("assumption", [t], v[:20]) for t, v in rows.items()], 40)


NAMES = {"M01": "проверка файла", "M02": "нормализация", "M03": "качество данных", "M05": "операция на фоне истории", "M06": "облик счёта", "M07": "изменение поведения, справочно", "M08": "сеть и роли, справочно", "M09": "движение денег", "M10": "сценарии", "M12": "доказательства", "M13": "дела", "C-07": "правило версий", "M14": "выбор вопросов", "M16": "отчёт"}
ACTION = {"open": "дело открыто", "move": "новое состояние", "gather": "сбор доказательств", "evaluate": "сравнение версий", "advise": "предложен шаг", "answer": "записан ответ", "comment": "заметка", "report": "сформирован отчёт", "denied": "отказ"}


def _order(times: dict[str, str]) -> list[tuple[str, list[str]]]:
    """Операции по началу промежутка времени и те, порядок с которыми по файлу не установлен: промежутки пересекаются."""
    def edge(v):
        whole, _, part = v.replace("T", " ").partition("."); a = datetime.fromisoformat(whole); return a.timestamp() + float("0." + (part or "0")), 60 if len(whole) == 16 else 10 ** -len(part) if part else 1
    rows = sorted((*edge(v), i) for i, v in times.items()); near = defaultdict(list)
    for k, (a, w, i) in enumerate(rows):
        for b, _, j in rows[k + 1:]:
            if b >= a + w: break
            near[i].append(j); near[j].append(i)
    return [(i, near[i]) for _, _, i in rows]


def build(cases: Cases, case_id: str, no: int = 1, now: datetime | None = None) -> dict:
    """Содержание отчёта по текущему состоянию дела. Ничего не записывает. Неподтверждённое утверждение — ошибка, а не предупреждение."""
    cases.get(case_id); n, last = [(n, e) for n, e, _ in cases.log.rows() if e.object_id == case_id][-1]; state = cases.log.state(case_id)
    base = dict(format=FORMAT, case_id=case_id, no=no, created_at=(now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), basis=dict(event_n=n, event_id=last.event_id, event_ts=last.ts, state_hash=state_hash(state), case_version=state["version"]), modules=[])
    with Sources(cases, base) as src:
        run = src.get("run", state["run_id"]); used = [dict(module_id=m["module_id"], version=m["version"], code_hash=m["code_hash"]) for m in [*(run or {}).get("modules", ()), *([run["evidence"]] if run else [])]]
        base["modules"] = [*used, *(dict(module_id=k, version=m.VERSION, code_hash=sha256(Path(m.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()) for k, m in (("M13", m13_cases), ("C-07", hypotheses), ("M14", m14_orchestrator), ("M16", sys.modules[__name__]))), dict(module_id="report", version=FORMAT, no=no, created_at=base["created_at"], basis=base["basis"])]
        src.modules = {m["module_id"]: m for m in base["modules"]}; b = _Builder(src, base); sections = b.build(); r = json.loads(canonical_json(dict(base, title=state["title"][:1].upper() + state["title"][1:], status=STATUSES[state["status"]], labels=b.labels, sections=sections)))
        if bad := unsupported(r, src): raise ReportError(f"Отчёт не выдан, неподтверждённых утверждений {len(bad)}. Первое: {bad[0]}", bad)
    return r


def shown(b: dict) -> tuple[list[dict], str]:
    """Строки, которые попадают в PDF, и честная пометка об остальных. В JSON есть все."""
    rows, limit = b["rows"], b.get("limit"); return (rows, "") if not limit or len(rows) <= limit else (rows[:limit], f"Показано строк: {limit} из {len(rows)}. Все строки — в файле JSON этого отчёта.")


def names(r: dict, x: dict, limit: int = 6) -> str:
    out = list(dict.fromkeys(r["labels"].get(i, i if k in ("transaction", "check") else {"case": "дело", "dataset": "набор данных", "run": "запуск", "module": "паспорт"}.get(k, i)) for k, i in x["sources"])); out.sort(key=lambda v: (0, v[0], int(v[1:])) if re.fullmatch(r"[ДВ]\d+", v) else (1, "", 0)); return ", ".join(out[:limit]) + (f" и ещё {len(out) - limit}" if len(out) > limit else "")


def lines(r: dict, code: str | None = None) -> list[str]:
    """Текст отчёта в том порядке, в каком он стоит в PDF."""
    out = [] if code else [r["title"]]
    for s in r["sections"]:
        if code and s["code"] != code: continue
        out.append(f"{s['code']}. {s['title']}")
        for b in s["blocks"]:
            if b["type"] == "head": out.append(b["text"])
            elif b["type"] == "p": out += [b["text"]]
            else:
                rows, rest = shown(b)
                for x in rows: out += [t.lstrip("\t") for c in x["cells"] for t in c.split("\n")]
                out += [rest] if rest else []
    return out


# --- хранение версий
class Reports:
    def __init__(self, cases: Cases): self.cases = cases
    def folder(self, case_id): return self.cases.folder / "reports" / case_id
    def files(self, case_id, no): return {k: self.folder(case_id) / f"{case_id}_v{no}.{k}" for k in ("json", "pdf")}
    def notes(self, case_id) -> dict[int, dict]: self.cases.get(case_id); return {x["no"]: x for x in self.cases.log.state(case_id).get("reports", ())}

    def note(self, case_id, no):
        notes = self.notes(case_id); no = no or max(notes, default=0)
        if no not in notes: raise CaseError(f"Отчёта {no} по делу {case_id} нет." + (f" Есть: {', '.join(map(str, notes))}." if notes else " Создайте первый: case report."))
        return notes[no]

    def create(self, case_id: str, actor: Actor, reason: str, now: datetime | None = None) -> dict:
        if not (reason or "").strip(): raise CaseError("Не указана причина.")
        if bad := self.cases.problems(): raise CaseError(bad[0] + " Отчёт по повреждённому журналу не формируется.")
        kept = [int(m.group(1)) for p in (self.folder(case_id).glob("*") if self.folder(case_id).exists() else ()) if (m := re.search(r"_v(\d+)\.", p.name))]; no = max([*self.notes(case_id), *kept], default=0) + 1
        r = build(self.cases, case_id, no, now); data = canonical_json(r).encode("utf-8"); digest = sha256(data).hexdigest(); page = render(r, digest); files = self.files(case_id, no); made = []
        self.folder(case_id).mkdir(parents=True, exist_ok=True)
        try:
            for path, body in ((files["json"], data), (files["pdf"], page)):
                with open(path, "xb") as f: made.append(path); f.write(body); f.flush(); os.fsync(f.fileno())
            self.cases.record_report(case_id, actor, reason, dict(no=no, json_sha256=digest, pdf_sha256=sha256(page).hexdigest(), basis=r["basis"]))
        except BaseException:
            for path in made: path.unlink(missing_ok=True)                            # только что созданные здесь файлы: без записи в журнале отчёта нет
            raise
        return dict(files, no=no, json_sha256=digest, report=r)

    def load(self, case_id: str, no: int | None = None) -> dict:
        n = self.note(case_id, no); path = self.files(case_id, n["no"])["json"]
        if not path.exists(): raise CaseError(f"Файла отчёта нет: {path}")
        data = path.read_bytes()
        if sha256(data).hexdigest() != n["json_sha256"]: raise CaseError(f"Отчёт {n['no']} изменён после формирования. Проверка: case report-check {case_id} --no {n['no']}")
        return json.loads(data)

    def verify(self, case_id: str, no: int | None = None) -> list[str]:
        """Документ прежний, журнал цел, дело на тот момент было таким, и источники всё ещё подтверждают текст."""
        if bad := self.cases.problems(): return bad
        n = self.note(case_id, no); out = []
        for kind, path in self.files(case_id, n["no"]).items():
            if not path.exists(): out.append(f"файла {path.name} нет")
            elif sha256(path.read_bytes()).hexdigest() != n[f"{kind}_sha256"]: out.append(f"файл {path.name} изменён после формирования")
        if out: return out
        r = self.load(case_id, n["no"])
        with Sources(self.cases, r) as src:
            if state_hash(src.state) != r["basis"]["state_hash"] or n["basis"] != r["basis"]: out.append("состояние дела в отчёте не совпадает с журналом")
            return out + unsupported(r, src)


def render(r: dict, digest: str) -> bytes:
    from .report_pdf import page
    return page(r, digest)
