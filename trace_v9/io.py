"""Чтение и проверка CSV. Строки никогда не удаляются молча: критические ошибки останавливают расчёт."""
import csv
import hashlib
import io as _io
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .core import problems as core_problems

COLUMNS = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "sender_account_age_days"]


class DataError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Dataset:
    rows: tuple      # словари со строками, порядок файла
    sha256: str
    warnings: tuple


def _where(n, limit=5):
    return ", ".join(map(str, n[:limit])) + (f" и ещё {len(n) - limit}" if len(n) > limit else "")


def load_bytes(raw: bytes) -> Dataset:
    if not raw.strip():
        raise DataError("Файл пуст.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DataError("Файл не в кодировке UTF-8. Сохраните его как «CSV UTF-8».") from None
    if "\x00" in text:
        raise DataError("Это не текстовый CSV-файл.")
    try:
        reader = csv.reader(_io.StringIO(text), strict=True)
        table = [(reader.line_num, r) for r in reader if r]
    except csv.Error as e:
        raise DataError(f"Файл не читается как CSV: {e}.") from None
    head = [h.strip() for h in table[0][1]]
    missing = [c for c in COLUMNS if c not in head]
    if missing:
        hint = " Похоже, разделитель — точка с запятой, нужна запятая." if len(head) == 1 and ";" in head[0] else ""
        raise DataError(f"Нет обязательных колонок: {', '.join(missing)}.{hint}")
    if len(set(head)) != len(head):
        raise DataError("Названия колонок повторяются.")
    if len(table) == 1:
        raise DataError("В файле есть заголовок, но нет операций.")
    if bad := [n for n, r in table[1:] if len(r) != len(head)]:
        raise DataError(f"Число значений не совпадает с заголовком, строки: {_where(bad)}.")
    lines = [n for n, _ in table[1:]]
    rows = [{c: dict(zip(head, r))[c].strip() for c in COLUMNS} for _, r in table[1:]]
    find = lambda test: [n for n, r in zip(lines, rows) if test(r)]
    problems, warnings = [], []
    if extra := [c for c in head if c not in COLUMNS]:
        warnings.append(f"Лишние колонки не используются: {', '.join(extra)}.")
    for c in COLUMNS[:5]:
        if n := find(lambda r: not r[c]):
            problems.append(f"Пустое значение в «{c}», строки: {_where(n)}.")
    count = {}
    for r in rows:
        count[r["transaction_id"]] = count.get(r["transaction_id"], 0) + 1
    if n := find(lambda r: r["transaction_id"] and count[r["transaction_id"]] > 1):
        problems.append(f"Повторяется transaction_id, строки: {_where(n)}.")

    def when(v):
        try: return datetime.fromisoformat(v)
        except ValueError: return None

    def number(v):
        try:
            x = Decimal(v)
            return x if x.is_finite() else None
        except InvalidOperation: return None

    if n := find(lambda r: r["timestamp"] and when(r["timestamp"]) is None):
        problems.append(f"Некорректные дата и время, строки: {_where(n)}.")
    if n := find(lambda r: when(r["timestamp"]) and when(r["timestamp"]).tzinfo):
        problems.append(f"Время указано с часовым поясом, нужно местное без пояса: от него зависит ночной признак, строки: {_where(n)}.")
    if n := find(lambda r: r["amount"] and number(r["amount"]) is None):
        problems.append(f"Сумма не является числом, строки: {_where(n)}.")
    if n := find(lambda r: (x := number(r["amount"])) is not None and x <= 0):
        problems.append(f"Сумма должна быть больше нуля, строки: {_where(n)}.")
    if n := find(lambda r: (x := number(r["amount"])) is not None and x > 0 and x * 100 != (x * 100).to_integral_value()):
        problems.append(f"Сумма точнее одного тиына, строки: {_where(n)}.")
    if problems:
        raise DataError(problems)

    def age(v):
        x = number(v)
        return x if x is not None and x >= 0 else None

    if n := find(lambda r: age(r["sender_account_age_days"]) is None):
        warnings.append(f"Возраст счёта неизвестен или некорректен, считается неизвестным, строки: {_where(n)}.")
        for r in rows:
            if age(r["sender_account_age_days"]) is None:
                r["sender_account_age_days"] = ""
    for c in ("channel", "city"):
        if n := find(lambda r: not r[c]):
            warnings.append(f"Пустое значение в «{c}» (на оценку не влияет), строки: {_where(n)}.")
    if n := find(lambda r: r["sender_account"] == r["receiver_account"]):
        warnings.append(f"Переводы самому себе не оцениваются (балл 0), строки: {_where(n)}.")
    same = {}
    for n, r in zip(lines, rows):
        same.setdefault(tuple(r[c] for c in COLUMNS[1:]), []).append(n)
    if n := sorted(x for v in same.values() if len(v) > 1 for x in v):
        warnings.append(f"Одинаковые операции с разными ID, проверьте дубли, строки: {_where(n)}.")
    if left := core_problems(rows):                                            # ядро проверяет вход ещё раз
        raise DataError([f"Строка {lines[k - 1]}: {t}." for k, t in left[:10]])
    return Dataset(tuple(rows), hashlib.sha256(raw).hexdigest(), tuple(warnings))
