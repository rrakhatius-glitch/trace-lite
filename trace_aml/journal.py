"""Журнал запусков, C-12: дописываемый файл, каждая запись содержит хэш предыдущей.

Цепочка показывает случайную порчу и правку задним числом. От того, кто перепишет весь файл заново, она не защищает.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .contracts import AuditEvent, check, plain
from .identity import canonical_json, hash_json

EMPTY = "0" * 64


class JournalError(ValueError):
    pass


def read(path: Path) -> list[AuditEvent]:
    """Прочитать и проверить цепочку. Нарушение — ошибка с номером строки."""
    events, prev = [], EMPTY
    if not Path(path).exists(): return events
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        try:
            e = check("C-12", AuditEvent(**json.loads(line)))
        except (ValueError, TypeError) as error:
            raise JournalError(f"Журнал повреждён, строка {n}: запись не читается.") from error
        body = {k: v for k, v in plain(e).items() if k != "event_id"}
        if e.prev_hash != prev or e.event_id != "evt_" + hash_json(body)[:16]:
            raise JournalError(f"Журнал изменён, строка {n}: цепочка не сходится.")
        events.append(e); prev = hash_json(plain(e))
    return events


def append(path: Path, action: str, object_id: str, version: str, after: str | None, reason: str, before: str | None = None, now: datetime | None = None) -> AuditEvent:
    """Дописать событие. Рассчитано на один процесс: общего замка для нескольких запусков нет."""
    events = read(path)
    body = dict(ts=(now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), actor_type="system", actor_id="trace_aml", action=action, object_type="run", object_id=object_id,
                object_version=version, before_hash=before, after_hash=after, reason=reason, prev_hash=hash_json(plain(events[-1])) if events else EMPTY)
    event = check("C-12", AuditEvent(event_id="evt_" + hash_json(body)[:16], **body))
    with open(path, "a", encoding="utf-8", newline="\n") as f: f.write(canonical_json(plain(event)) + "\n")
    return event
