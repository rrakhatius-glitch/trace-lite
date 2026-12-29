"""Хранение доказательств в SQLite. STEP-6_PLAN, разделы 5, 7.5 и 13. Только этот файл знает о базе; расчёты от неё не зависят.

Все таблицы только дополняются: правку и удаление отклоняет сама база. Содержание записи не меняется, меняются события двух осей:
technical — верны ли ссылки и расчёт; currency — относится ли запись к текущему анализу.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .contracts import Evidence
from .evidence_checks import conflicts, set_problems
from .evidence_links import Step, compare
from .evidence_rules import may_become
from .identity import canonical_json, hash_json
from .m12_evidence import Absent, EvidenceSet, Role, content_hash, flat

SCHEMA, FILE = 1, "evidence.db"
EMPTY = "0" * 64
TABLES = "dataset source_row run analysis_current evidence evidence_operation evidence_account evidence_source evidence_role status_event absent_result".split()
DDL = """
create table dataset(dataset_id text primary key, sha256 text not null unique check(length(sha256)=64), rows integer not null) strict;
create table source_row(dataset_id text not null references dataset, transaction_id text not null, source_line integer not null check(source_line>=2), raw text not null check(json_valid(raw)), row_hash text not null, primary key(dataset_id,transaction_id)) strict;
create table run(run_id text primary key, dataset_id text not null references dataset, manifest text not null check(json_valid(manifest)), environment text not null check(json_valid(environment)), result_hash text not null) strict;
create index run_dataset on run(dataset_id);
create table analysis_current(seq integer primary key, line_id text not null references dataset, dataset_id text not null references dataset, run_id text not null references run, previous_run_id text references run, reason text not null check(length(trim(reason))>0), set_at text not null) strict;
create table evidence(evidence_id text primary key, content_hash text not null unique check(length(content_hash)=64), claim_key text not null, route_id text, calc_id text, dataset_id text not null references dataset, run_id text references run, kind text not null check(kind in('calculation','source_row','document','analyst_note')),
  model text, formula_id text, signal_family text not null, time_slice text check(time_slice in('as_of','retro')), cut_ts text, body text not null check(json_valid(body)), created_at text not null,
  check((kind='calculation')=(run_id is not null)), check((kind='calculation')=(calc_id is not null)), check((time_slice is 'as_of')=(cut_ts is not null))) strict;
create index evidence_claim on evidence(claim_key); create index evidence_route on evidence(route_id); create index evidence_calc on evidence(calc_id); create index evidence_run on evidence(run_id);
create table evidence_operation(evidence_id text not null references evidence, dataset_id text not null, transaction_id text not null, role text not null check(role in('step','history','funding','rival')), primary key(evidence_id,dataset_id,transaction_id,role), foreign key(dataset_id,transaction_id) references source_row) strict, without rowid;
create index operation_evidence on evidence_operation(dataset_id,transaction_id);
create table evidence_account(evidence_id text not null references evidence, account_id text not null, role text not null check(role in('subject','sender','receiver')), primary key(evidence_id,account_id,role)) strict, without rowid;
create index account_evidence on evidence_account(account_id);
create table evidence_source(evidence_id text not null references evidence, position integer not null, source_type text not null, source_id text not null, part text not null, time_slice text, cut_ts text, source_hash text not null, parent_evidence_id text references evidence deferrable initially deferred, primary key(evidence_id,position)) strict, without rowid;
create index source_parent on evidence_source(parent_evidence_id);
create table evidence_role(claim_id text not null references evidence, evidence_id text not null references evidence, role text not null check(role in('supports','contradicts','context','unknown')), reason text not null, assigned_by text not null, primary key(claim_id,evidence_id), check(claim_id<>evidence_id)) strict, without rowid;
create index role_evidence on evidence_role(evidence_id);
create table status_event(n integer primary key, event_id text not null unique, axis text not null check(axis in('technical','currency')), evidence_id text not null references evidence, seq integer not null, state text not null, details text not null check(json_valid(details)), reason text not null check(length(trim(reason))>0), at text not null, prev_hash text not null,
  unique(evidence_id,axis,seq), check((axis='technical' and state in('pending','verified','rejected')) or (axis='currency' and state in('current','not_current')))) strict;
create table absent_result(run_id text not null references run, source_type text not null, source_id text not null, time_slice text not null, cut_ts text not null, metric text not null, model text not null, status text not null check(status in('not_computed','error')), reason text not null check(length(trim(reason))>0), primary key(run_id,source_type,source_id,time_slice,cut_ts,metric,model)) strict, without rowid;
"""
LOCKED = "".join(f"create trigger {t}_{w} before {w} on {t} begin select raise(abort,'таблица {t} только дополняется'); end;" for t in TABLES for w in ("update", "delete"))
OUTSIDE = ("verification", "currency", "created_at")


class StoreError(RuntimeError):
    """Записать или прочитать нельзя. База остаётся прежней."""


def _now(now=None) -> str: return (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def body_of(e: Evidence) -> str: return canonical_json({k: v for k, v in flat(e).items() if k not in OUTSIDE})


class Store:
    def __init__(self, folder: str | Path, create: bool = True, wait: float = 5):
        self.path = Path(folder) / FILE
        if not self.path.exists():
            if not create: raise StoreError(f"Базы доказательств нет: {self.path}")
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=wait, isolation_level=None)
        try:
            self.db.execute("pragma foreign_keys=on"); version = self.db.execute("pragma user_version").fetchone()[0]; tables = self.db.execute("select count(*) from sqlite_master").fetchone()[0]
            if not tables:
                with self.write():
                    if not self.db.execute("select count(*) from sqlite_master").fetchone()[0]:
                        for part in _statements(DDL + LOCKED): self.db.execute(part)
                        self.db.execute(f"pragma user_version={SCHEMA}")
            elif version != SCHEMA: raise StoreError(f"Версия базы {version}, программа понимает только {SCHEMA}. База не изменена.")
        except sqlite3.DatabaseError as error: self.close(); raise StoreError(f"База доказательств не читается: {error}") from error
        except StoreError: self.close(); raise

    def close(self): self.db.close()
    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    @contextmanager
    def write(self):
        """Одна запись — одна транзакция: прерванная не оставляет ничего."""
        try: self.db.execute("begin immediate")
        except sqlite3.OperationalError as error: raise StoreError(f"База занята другим процессом: {error}") from error
        try: yield; self.db.execute("commit")
        except BaseException as error:
            if self.db.in_transaction: self.db.execute("rollback")
            if isinstance(error, sqlite3.Error): raise StoreError(f"База отклонила запись: {error}") from error
            raise

    def all(self, sql: str, *args) -> list[tuple]: return self.db.execute(sql, args).fetchall()
    def one(self, sql: str, *args): return self.db.execute(sql, args).fetchone()

    # --- чтение
    def _state(self, i: str, axis: str) -> tuple | None: return self.one("select state, details, reason, at, seq from status_event where evidence_id=? and axis=? order by seq desc limit 1", i, axis)

    def get(self, i: str) -> Evidence | None:
        """Запись с последними событиями обеих осей."""
        row = self.one("select body, created_at from evidence where evidence_id=?", i)
        if row is None: return None
        d = json.loads(row[0]); t, c = self._state(i, "technical"), self._state(i, "currency"); details = json.loads(t[1]); now = json.loads(c[1])
        return _evidence(dict(d, created_at=row[1], verification=dict(status=t[0], scope=details["scope"], checks=tuple(details["checks"]), checked_at=details["checked_at"], reason=t[2]), currency=dict(status=c[0], changes=tuple(now["changes"]), successor_id=now["successor_id"], reason=c[2])))

    def events(self, i: str) -> list[dict]: return [dict(axis=a, seq=q, state=s, details=json.loads(d), reason=r, at=t) for a, q, s, d, r, t in self.all("select axis, seq, state, details, reason, at from status_event where evidence_id=? order by n", i)]
    def versions(self, claim_key: str) -> list[Evidence]: return [self.get(i) for i, in self.all("select evidence_id from evidence where claim_key=? order by created_at, evidence_id", claim_key)]
    def of_route(self, route_id: str) -> list[Evidence]: return [self.get(i) for i, in self.all("select evidence_id from evidence where route_id=? order by evidence_id", route_id)]
    def of_operation(self, transaction_id: str) -> list[str]: return [i for i, in self.all("select distinct evidence_id from evidence_operation where transaction_id=? order by evidence_id", transaction_id)]
    def current_runs(self) -> dict[str, str]: return dict(self.all("select line_id, run_id from analysis_current a where seq=(select max(seq) from analysis_current b where b.line_id=a.line_id)"))
    def history(self) -> list[dict]: return [dict(zip(("line_id", "dataset_id", "run_id", "previous_run_id", "reason", "set_at"), r)) for r in self.all("select line_id, dataset_id, run_id, previous_run_id, reason, set_at from analysis_current order by seq")]

    def _bodies(self, where: str, *args) -> list[Evidence]:
        """Содержание без событий: для сравнения запусков этого достаточно."""
        blank = dict(verification=dict(status="pending"), currency=dict(status="not_current"))
        return [_evidence(dict(json.loads(b), created_at=t, **blank)) for b, t in self.all(f"select body, created_at from evidence where {where}", *args)]

    def records_of(self, run_id: str) -> list[Evidence]:
        """Расчёты запуска и строки его набора."""
        row = self.one("select dataset_id from run where run_id=?", run_id)
        if row is None: raise StoreError(f"Запуска {run_id} в базе нет.")
        return self._bodies("run_id=? or (run_id is null and dataset_id=?)", run_id, row[0])

    def near(self, i: str) -> EvidenceSet:
        """Запись, утверждение, которому она служит, его остальные доказательства и все источники до строк."""
        ids, queue = set(), [i, *(c for c, in self.all("select claim_id from evidence_role where evidence_id=?", i))]
        for claim in list(queue): queue += [e for e, in self.all("select evidence_id from evidence_role where claim_id=?", claim)]
        while queue:
            k = queue.pop()
            if k in ids: continue
            ids.add(k); queue += [p for p, in self.all("select parent_evidence_id from evidence_source where evidence_id=? and parent_evidence_id is not null", k)]
        records = {k: self.get(k) for k in sorted(ids)}
        if records[i] is None: raise StoreError(f"Записи {i} в базе нет.")
        e = records[i]; run = self.one("select run_id, dataset_id, manifest, environment, result_hash from run where run_id=?", e.run_id) if e.run_id else None
        rows = {t: dict(line=n, raw=json.loads(r), hash=h) for t, n, r, h in self.all("select transaction_id, source_line, raw, row_hash from source_row where dataset_id=? and transaction_id in (select transaction_id from evidence_operation where evidence_id=?)", e.dataset_id, i)}
        sha = self.one("select sha256, rows from dataset where dataset_id=?", e.dataset_id)
        roles = tuple(Role(*r) for r in self.all("select claim_id, evidence_id, role, reason, assigned_by from evidence_role order by claim_id, role, evidence_id") if r[0] in ids and r[1] in ids)
        absent = tuple(Absent(*r[:4], r[4] or None, *r[5:]) for r in self.all("select run_id, source_type, source_id, time_slice, cut_ts, metric, model, status, reason from absent_result where run_id=?", e.run_id)) if run else ()
        return EvidenceSet(dict(run_id=e.run_id, dataset_id=e.dataset_id, sha256=sha[0], rows=sha[1], manifest=json.loads(run[2]) if run else None, environment=json.loads(run[3]) if run else None, result_hash=run[4] if run else None, source_rows=rows), records, roles, absent)

    # --- запись
    def _event(self, axis: str, i: str, state: str, details: dict, reason: str, at: str):
        if not hasattr(self, "_last") or self._last is None:
            row = self.one("select axis, evidence_id, seq, state, details, reason, at, prev_hash from status_event order by n desc limit 1"); self._last = _chain(row) if row else EMPTY
        old = self._state(i, axis); body = (axis, i, old[4] + 1 if old else 1, state, canonical_json(details), reason, at, self._last); h = _chain(body)
        self.db.execute("insert into status_event(event_id, axis, evidence_id, seq, state, details, reason, at, prev_hash) values(?,?,?,?,?,?,?,?,?)", ("evt_" + h[:16], *body)); self._last = h

    def _technical(self, i: str, v: dict, at: str) -> bool:
        """Добавить итог проверки, если статус изменился. Проверенная запись не возвращается в pending: невозможность проверить её снова ничего не опровергает."""
        old = self._state(i, "technical")
        if old and (old[0] == v["status"] or not may_become(old[0], v["status"])): return False
        self._event("technical", i, v["status"], dict(scope=v["scope"], checks=[dict(c) for c in v["checks"]], checked_at=v["checked_at"]), v["reason"], at); return True

    def save(self, s: EvidenceSet, verdicts: dict[str, dict] | None = None, reproduced: set[str] = frozenset(), now: datetime | None = None) -> dict:
        """Записать набор одного запуска. Повтор того же ничего не добавляет. Текущим новый запуск сам не становится, если у набора он уже есть."""
        if bad := set_problems(s.records.values()): raise StoreError("Набор не записан: " + "; ".join(bad[:3]))
        at, r, verdicts, added = _now(now), s.run, verdicts or {}, 0
        self._last = None
        with self.write():
            put = self.db.execute
            old = self.one("select sha256, rows from dataset where dataset_id=?", r["dataset_id"])
            if old is None: put("insert into dataset values(?,?,?)", (r["dataset_id"], r["sha256"], r["rows"]))
            elif old != (r["sha256"], r["rows"]): raise StoreError(f"Набор {r['dataset_id']} уже записан с другим содержанием.")
            old = self.one("select result_hash from run where run_id=?", r["run_id"])
            if old is None: put("insert into run values(?,?,?,?,?)", (r["run_id"], r["dataset_id"], canonical_json(r["manifest"]), canonical_json(r["environment"]), r["result_hash"]))
            elif old[0] != r["result_hash"]: raise StoreError(f"Запуск {r['run_id']} уже записан с другим результатом.")
            for i, row in r["source_rows"].items():
                old = self.one("select source_line, row_hash from source_row where dataset_id=? and transaction_id=?", r["dataset_id"], i)
                if old is None: put("insert into source_row values(?,?,?,?,?)", (r["dataset_id"], i, row["line"], canonical_json(row["raw"]), row["hash"]))
                elif old != (row["line"], row["hash"]): raise StoreError(f"Строка {i} уже записана с другим содержанием.")
            fresh = [e for e in s.records.values() if not self._known(e)]
            for e in fresh:
                put("insert into evidence values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (e.evidence_id, e.content_hash, e.claim_key, e.route_id, e.calc_id, e.dataset_id, e.run_id, e.kind, e.model, e.formula_id, e.signal_family, e.time_slice, e.cut_ts, body_of(e), e.created_at)); added += 1
                self.db.executemany("insert into evidence_operation values(?,?,?,?)", [(e.evidence_id, e.dataset_id, t, role) for role, v in e.operations.items() for t in v])
                self.db.executemany("insert into evidence_account values(?,?,?)", [(e.evidence_id, a, role) for role, v in e.accounts.items() for a in v])
                self.db.executemany("insert into evidence_source values(?,?,?,?,?,?,?,?,?)", [(e.evidence_id, n, x["type"], x["id"], x["part"], x["time_slice"], x["cut_ts"], x["hash"], x["evidence_id"]) for n, x in enumerate(e.sources)])
                self._technical(e.evidence_id, dict(status="pending", scope=e.verification["scope"], checks=(), checked_at=None, reason="запись создана, проверка ещё не выполнялась"), at)
            for x in s.roles:
                old = self.one("select role from evidence_role where claim_id=? and evidence_id=?", x.claim_id, x.evidence_id)
                if old is None: put("insert into evidence_role values(?,?,?,?,?)", (x.claim_id, x.evidence_id, x.role, x.reason, x.rule))
                elif old[0] != x.role: raise StoreError(f"Роль записи {x.evidence_id} уже другая: {old[0]}.")
            for x in s.absent:
                if self.one("select 1 from absent_result where run_id=? and source_type=? and source_id=? and time_slice=? and cut_ts=? and metric=? and model=?", x.run_id, x.source_type, x.source_id, x.time_slice, x.cut_ts or "", x.metric, x.model) is None:
                    put("insert into absent_result values(?,?,?,?,?,?,?,?,?)", (x.run_id, x.source_type, x.source_id, x.time_slice, x.cut_ts or "", x.metric, x.model, x.status, x.reason))
            changed = sum(self._technical(i, v, at) for i, v in verdicts.items())
            clash = {}
            for k in {e.calc_id for e in fresh if e.calc_id}:                    # EC-10: то же вычисление раньше дало другое число
                rows = self._bodies("calc_id=?", k)
                if len(rows) > 1: clash.update(conflicts(rows, set(reproduced)))
            for i, why in clash.items():
                if self._state(i, "technical")[0] != "rejected": self._technical(i, dict(status="rejected", scope="calculation", checks=[dict(code="EC-10", result="fail", text=why)], checked_at=at, reason=why), at)
            lines = self.current_runs(); opened = r["dataset_id"] not in lines
            if opened: put("insert into analysis_current(line_id, dataset_id, run_id, previous_run_id, reason, set_at) values(?,?,?,?,?,?)", (r["dataset_id"], r["dataset_id"], r["run_id"], None, "первый запуск набора", at))
            current = opened or r["run_id"] in lines.values(); sets = {d for d, in self.all("select dataset_id from run where run_id in (select value from json_each(?))", json.dumps([*lines.values(), *([r["run_id"]] if opened else [])]))}
            for e in fresh:
                on = current if e.run_id else e.dataset_id in sets
                self._event("currency", e.evidence_id, "current" if on else "not_current", dict(changes=[], successor_id=None), "запуск текущий" if on else "запуск сохранён рядом с текущим", at)
        base = None if current else lines[r["dataset_id"]]
        return dict(run_id=r["run_id"], added=added, repeated=len(s.records) - added, checked=changed, conflicts=clash, current=current, opened=opened, compared_with=base, steps=[] if current else compare(self.records_of(base), self.records_of(r["run_id"])))

    def _known(self, e: Evidence) -> bool:
        row = self.one("select content_hash, body from evidence where evidence_id=?", e.evidence_id)
        if row is None:
            if self.one("select 1 from evidence where content_hash=?", e.content_hash): raise StoreError(f"EC-07: содержание записи {e.evidence_id} уже есть под другим ID.")
            return False
        if row != (e.content_hash, body_of(e)): raise StoreError(f"EC-07: под ID {e.evidence_id} уже записано другое содержание. Старая запись не изменена.")
        return True

    def verify(self, verdicts: dict[str, dict], now: datetime | None = None) -> int:
        """Записать итоги повторной проверки уже сохранённых записей."""
        self._last = None
        with self.write(): return sum(self._technical(i, v, _now(now)) for i, v in verdicts.items())

    # --- текущий анализ
    def make_current(self, run_id: str, reason: str, replaces: str | None = None, now: datetime | None = None) -> dict:
        """Сделать запуск текущим. Обратимо: прежний запуск можно вернуть той же командой. Содержание записей не меняется."""
        if not (reason or "").strip(): raise StoreError("Укажите причину: без неё текущий запуск не меняется.")
        row = self.one("select dataset_id from run where run_id=?", run_id)
        if row is None: raise StoreError(f"Запуска {run_id} в базе нет.")
        ds, at = row[0], _now(now); self._last = None
        with self.write():
            lines = self.current_runs(); own = dict(self.all("select run_id, dataset_id from run"))
            if replaces:
                if replaces == ds: raise StoreError("Набор не может заменить сам себя.")
                targets = [line for line, run in lines.items() if own[run] == replaces]
                if not targets: raise StoreError(f"Набор {replaces} сейчас не текущий ни в одной линии анализа.")
            else: targets = [ds]
            targets = [t for t in targets if lines[t] != run_id]
            if not targets: return dict(run_id=run_id, changed=False, steps=[])
            before = set(lines.values()); replaced = {lines[t] for t in targets}
            for t in targets: self.db.execute("insert into analysis_current(line_id, dataset_id, run_id, previous_run_id, reason, set_at) values(?,?,?,?,?,?)", (t, ds, run_id, lines[t], reason.strip(), at))
            after = set(self.current_runs().values()); live = {own[r] for r in after}; new = self.records_of(run_id); steps: list[Step] = []
            for old in sorted(replaced):
                found = compare(self.records_of(old), new); steps += found
                if old in after: continue                                          # в другой линии он остаётся текущим
                for x in found:
                    if x.old is None or x.old == x.new: continue
                    if self.one("select run_id is null and dataset_id in (select value from json_each(?)) from evidence where evidence_id=?", json.dumps(sorted(live)), x.old)[0]: continue
                    if self._state(x.old, "currency")[0] == "current":
                        self._event("currency", x.old, "not_current", dict(changes=list(x.changes), successor_id=x.new), f"{reason.strip()}" + ("" if x.changes else " (не изменилось)"), at)
            for e in new:
                if self._state(e.evidence_id, "currency")[0] != "current": self._event("currency", e.evidence_id, "current", dict(changes=[], successor_id=None), reason.strip(), at)
        return dict(run_id=run_id, changed=True, before=sorted(before), steps=steps)

    # --- целостность
    def problems(self) -> list[str]:
        """Проверка самой базы: файл, ссылки, хэши записей и цепочка событий. Пусто — нарушений нет."""
        out = [f"файл базы: {r[0]}" for r in self.all("pragma integrity_check") if r[0] != "ok"] + [f"ссылка без записи: {r[0]}" for r in self.all("pragma foreign_key_check")]
        for i, h, body, run, calc, claim in self.all("select evidence_id, content_hash, body, run_id, calc_id, claim_key from evidence"):
            e = _evidence(dict(json.loads(body), created_at="", verification={}, currency={}))
            if content_hash(e) != h or i != "evd_" + h[:16] or (e.evidence_id, e.run_id, e.calc_id, e.claim_key) != (i, run, calc, claim): out.append(f"запись {i}: содержание не соответствует хэшу")
        for d, t, raw, h in self.all("select dataset_id, transaction_id, raw, row_hash from source_row"):
            if hash_json(json.loads(raw)) != h: out.append(f"строка {t}: содержание не соответствует хэшу")
        prev = EMPTY
        for event, *body in self.all("select event_id, axis, evidence_id, seq, state, details, reason, at, prev_hash from status_event order by n"):
            h = _chain(body)
            if body[-1] != prev or event != "evt_" + h[:16]: out.append(f"событие {event}: цепочка истории не сходится"); break
            prev = h
        return out

    def backup(self, path: str | Path) -> Path:
        """Копия базы в новый файл. Существующий не перезаписывается."""
        path = Path(path)
        if path.exists(): raise StoreError(f"Файл уже есть: {path}")
        copy = sqlite3.connect(path)
        try: self.db.backup(copy)
        finally: copy.close()
        return path


def _statements(script: str):
    """Разбить описание схемы: executescript завершил бы транзакцию."""
    part = ""
    for piece in script.split(";"):
        part += piece + ";"
        if sqlite3.complete_statement(part): yield part; part = ""


def _chain(body) -> str: return hash_json(list(body))


def _evidence(d: dict) -> Evidence:
    """Запись из JSON: списки снова становятся кортежами, как в памяти."""
    fixed = {k: tuple(v) if isinstance(v, list) else v for k, v in d.items()}
    fixed["operations"] = {k: tuple(v) for k, v in d["operations"].items()}; fixed["accounts"] = {k: tuple(v) for k, v in d["accounts"].items()}
    fixed["scopes"] = tuple(dict(s, without=tuple(s["without"]), shown=tuple(s["shown"]), excluded=tuple(s["excluded"])) for s in d["scopes"])
    return Evidence(**fixed)
