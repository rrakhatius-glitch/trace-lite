"""M17. Журнал дел: события C-12 в SQLite, каждая запись содержит хэш предыдущей.

Отдельного «текущего состояния» в базе нет: дело — это сумма его событий. Поэтому оно всегда восстанавливается из журнала,
а правка любой записи ломает и цепочку, и хэш состояния. Отказы тоже записываются.

Чего журнал не умеет: он не узнаёт, кто на самом деле сидит за компьютером, и не мешает владельцу файла переписать всё заново.
Удаление последних записей видно только при сравнении с отметкой head(), сохранённой отдельно.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .contracts import AuditEvent, check, plain
from .identity import canonical_json, hash_json

SCHEMA, FILE, EMPTY = 1, "cases.db", "0" * 64
FIELDS = tuple(AuditEvent.__dataclass_fields__)
DDL = ("create table event(n integer primary key, event_id text not null unique, ts text not null, actor_type text not null check(actor_type in('human','system','ai')), actor_id text not null, action text not null, object_type text not null,"
       " object_id text not null, object_version text not null, before_hash text, after_hash text, reason text not null check(length(trim(reason))>0), prev_hash text not null, payload text not null check(json_valid(payload))) strict",
       "create index event_object on event(object_id)",
       *(f"create trigger event_{w} before {w} on event begin select raise(abort,'журнал только дополняется'); end" for w in ("update", "delete")))


class CaseError(RuntimeError):
    """Действие не выполнено. Состояние дела прежнее."""


@dataclass(frozen=True)
class Actor:
    """Кто действует. Проверки личности в прототипе нет: вид и имя сообщает вызывающий."""
    kind: str                                         # human, system, ai
    name: str

    def valid(self) -> "Actor":
        if self.kind not in ("human", "system", "ai"): raise CaseError(f"Неизвестный вид участника: {self.kind}")
        if not re.fullmatch(r"[\w-]{2,32}", self.name): raise CaseError("Имя участника — условное, от 2 до 32 букв, цифр, «_» и «-»: без почты, телефона и пробелов.")
        return self


def state_hash(state: dict | None) -> str | None: return None if state is None else hash_json(state)


class CaseLog:
    """reduce(state, event, payload) -> новое состояние. Функция чистая: одни и те же события дают одно и то же дело."""

    def __init__(self, folder: str | Path, reduce: Callable, wait: float = 5):
        self.path, self.reduce = Path(folder) / FILE, reduce; self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=wait, isolation_level=None)
        try:
            version = self.db.execute("pragma user_version").fetchone()[0]
            if not self.db.execute("select count(*) from sqlite_master").fetchone()[0]:
                with self.write():
                    if not self.db.execute("select count(*) from sqlite_master").fetchone()[0]:
                        for part in DDL: self.db.execute(part)
                        self.db.execute(f"pragma user_version={SCHEMA}")
            elif version != SCHEMA: raise CaseError(f"Версия базы дел {version}, программа понимает только {SCHEMA}. База не изменена.")
        except sqlite3.DatabaseError as error: self.close(); raise CaseError(f"База дел не читается: {error}") from error
        except CaseError: self.close(); raise

    def close(self): self.db.close()

    @contextmanager
    def write(self):
        """Одно действие — одна транзакция."""
        try: self.db.execute("begin immediate")
        except sqlite3.OperationalError as error: raise CaseError(f"База дел занята другим процессом: {error}") from error
        try: yield; self.db.execute("commit")
        except BaseException as error:
            if self.db.in_transaction: self.db.execute("rollback")
            if isinstance(error, sqlite3.Error): raise CaseError(f"База дел отклонила запись: {error}") from error
            raise

    # --- чтение
    def rows(self) -> list[tuple[int, AuditEvent, str]]:
        return [(r[0], AuditEvent(*r[1:-1]), r[-1]) for r in self.db.execute(f"select n, {', '.join(FIELDS)}, payload from event order by n").fetchall()]

    def replay(self) -> tuple[dict[str, dict], str, list[str]]:
        """Все дела, хэш последней записи и найденные нарушения. После первого нарушения дальше не читается."""
        states, prev, count = {}, EMPTY, 0
        for n, e, payload in self.rows():
            count += 1; body = {k: v for k, v in plain(e).items() if k != "event_id"}
            if n != count or e.prev_hash != prev or e.event_id != _id(body, payload): return states, prev, [f"Журнал изменён, запись {n}: цепочка не сходится."]
            old = states.get(e.object_id)
            try: new = old if e.action == "denied" else self.reduce(old, e, json.loads(payload))
            except (KeyError, TypeError, ValueError) as error: return states, prev, [f"Журнал повреждён, запись {n}: действие не воспроизводится ({error})."]
            if (e.before_hash, e.after_hash) != (state_hash(old), state_hash(new)): return states, prev, [f"Журнал изменён, запись {n}: состояние дела не совпадает с записанным."]
            if new is not None: states[e.object_id] = new
            prev = _link(e, payload)
        return states, prev, []

    def head(self) -> tuple[int, str]:
        """Число записей и хэш последней. Сохранённая отдельно отметка позволяет заметить и удаление хвоста."""
        _, prev, bad = self.replay()
        if bad: raise CaseError(bad[0])
        return len(self.rows()), prev

    def problems(self, mark: tuple[int, str] | None = None) -> list[str]:
        out = [f"файл базы: {r[0]}" for r in self.db.execute("pragma integrity_check") if r[0] != "ok"]; out += self.replay()[2]
        if mark and not out:
            rows = self.rows()
            if len(rows) < mark[0]: out.append(f"В журнале {len(rows)} записей, а было {mark[0]}: последние удалены.")
            elif mark[0] and _link(rows[mark[0] - 1][1], rows[mark[0] - 1][2]) != mark[1]: out.append(f"Запись {mark[0]} не совпадает с сохранённой отметкой: журнал переписан.")
        return out

    def ids(self) -> list[str]: return [i for i, in self.db.execute("select object_id from event where action='open' order by n")]

    def state(self, object_id: str) -> dict | None:
        states, _, bad = self.replay()
        if bad: raise CaseError(bad[0])
        return states.get(object_id)

    # --- запись
    def commit(self, object_id: str, action: str, actor: Actor, reason: str, payload: dict, guard: Callable, now: datetime | None = None) -> dict:
        """guard(state, states) отклоняет действие исключением CaseError. Отказ записывается и передаётся дальше."""
        actor.valid(); refusal = None
        with self.write():
            states, prev, bad = self.replay()
            if bad: raise CaseError(bad[0] + " Новые записи не принимаются.")
            old = states.get(object_id); base = dict(ts=(now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), actor_type=actor.kind, actor_id=actor.name, object_type="case", object_id=object_id, prev_hash=prev)
            try: guard(old, states)
            except CaseError as error: refusal = error
            if refusal:
                body = dict(base, action="denied", object_version=str((old or {}).get("version", 0)), before_hash=state_hash(old), after_hash=state_hash(old), reason=f"{action}: {refusal}"[:500]); payload = {}; new = old
            else:
                draft = AuditEvent(**dict(base, event_id="evt_", action=action, object_version="1", before_hash=None, after_hash=None, reason=reason.strip()))
                new = json.loads(canonical_json(self.reduce(old, draft, json.loads(canonical_json(payload)))))
                body = dict(base, action=action, object_version=str(new["version"]), before_hash=state_hash(old), after_hash=state_hash(new), reason=reason.strip())
            text = canonical_json(payload); e = check("C-12", AuditEvent(event_id=_id(body, text), **body))
            self.db.execute(f"insert into event({', '.join(FIELDS)}, payload) values({','.join('?' * (len(FIELDS) + 1))})", (*(getattr(e, f) for f in FIELDS), text))
        if refusal: raise refusal
        return new

    def backup(self) -> Path:
        """Одна сменяемая копия рядом с базой. Испорченная база хорошую копию не затирает."""
        if bad := self.problems(): raise CaseError(bad[0] + " Прежняя копия оставлена.")
        path = self.path.with_name("cases.backup.db"); copy = sqlite3.connect(path)
        try: self.db.backup(copy)
        finally: copy.close()
        return path


def _id(body: dict, payload: str) -> str: return "evt_" + hash_json([{k: body[k] for k in FIELDS if k != "event_id"}, payload])[:16]
def _link(e: AuditEvent, payload: str) -> str: return hash_json([plain(e), payload])
