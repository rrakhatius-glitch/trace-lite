"""Чтение и проверка CSV. Строки никогда не удаляются молча: критические ошибки останавливают расчёт."""
import csv
import hashlib
import io as _io
from dataclasses import dataclass

import numpy as np
import pandas as pd

COLUMNS = ["transaction_id", "timestamp", "sender_account", "receiver_account",
           "amount", "channel", "city", "sender_account_age_days"]


class DataError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Dataset:
    frame: pd.DataFrame
    sha256: str
    warnings: tuple


def _rows(mask, limit=5):
    """Номера строк файла (заголовок — строка 1)."""
    n = [int(i) + 2 for i in np.flatnonzero(np.asarray(mask))]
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
        rows = [r for r in csv.reader(_io.StringIO(text), strict=True) if r]
    except csv.Error as e:
        raise DataError(f"Файл не читается как CSV: {e}.") from None
    head = [h.strip() for h in rows[0]]
    missing = [c for c in COLUMNS if c not in head]
    if missing:
        hint = " Похоже, разделитель — точка с запятой, нужна запятая." if len(head) == 1 and ";" in head[0] else ""
        raise DataError(f"Нет обязательных колонок: {', '.join(missing)}.{hint}")
    if len(set(head)) != len(head):
        raise DataError("Названия колонок повторяются.")
    if len(rows) == 1:
        raise DataError("В файле есть заголовок, но нет операций.")
    bad = [i + 2 for i, r in enumerate(rows[1:]) if len(r) != len(head)]
    if bad:
        raise DataError(f"Число значений не совпадает с заголовком, строки: {', '.join(map(str, bad[:5]))}.")

    d = pd.DataFrame(rows[1:], columns=head, dtype=object)
    extra = [c for c in head if c not in COLUMNS]
    d = d[COLUMNS].apply(lambda s: s.str.strip())
    problems, warnings = [], []
    if extra:
        warnings.append(f"Лишние колонки не используются: {', '.join(extra)}.")
    for c in ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount"]:
        if (m := d[c] == "").any():
            problems.append(f"Пустое значение в «{c}», строки: {_rows(m)}.")
    m = (d.transaction_id != "") & d.transaction_id.duplicated(keep=False)
    if m.any():
        problems.append(f"Повторяется transaction_id, строки: {_rows(m)}.")
    ts = pd.to_datetime(d.timestamp, format="ISO8601", errors="coerce", utc=True)
    if (m := ts.isna() & (d.timestamp != "")).any():
        problems.append(f"Некорректные дата и время, строки: {_rows(m)}.")
    has_zone = d.timestamp.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True)
    if has_zone.any():
        problems.append("Время указано с часовым поясом. Укажите местное время без пояса: от него зависит ночной признак.")
    amount = pd.to_numeric(d.amount, errors="coerce").astype(float)
    if (m := ~np.isfinite(amount) & (d.amount != "")).any():
        problems.append(f"Сумма не является числом, строки: {_rows(m)}.")
    if (m := np.isfinite(amount) & (amount <= 0)).any():
        problems.append(f"Сумма должна быть больше нуля, строки: {_rows(m)}.")
    if problems:
        raise DataError(problems)

    age = pd.to_numeric(d.sender_account_age_days, errors="coerce").astype(float)
    if (m := ~np.isfinite(age) | (age < 0)).any():
        warnings.append(f"Возраст счёта неизвестен или некорректен, новизна не учитывается, строки: {_rows(m)}.")
        age = age.where(~m)
    for c in ["channel", "city"]:
        if (m := d[c] == "").any():
            warnings.append(f"Пустое значение в «{c}» (на оценку не влияет), строки: {_rows(m)}.")
    if (m := d.sender_account == d.receiver_account).any():
        warnings.append(f"Переводы самому себе, строки: {_rows(m)}.")
    if (m := d.duplicated(COLUMNS[1:], keep=False)).any():
        warnings.append(f"Одинаковые операции с разными ID, проверьте дубли, строки: {_rows(m)}.")
    if len(d) < 100:
        warnings.append("Меньше 100 операций: пороги, рассчитанные по распределению сумм, неустойчивы.")
    d = d.assign(timestamp=ts.dt.tz_localize(None).astype("datetime64[us]"), amount=amount, sender_account_age_days=age)
    return Dataset(d, hashlib.sha256(raw).hexdigest(), tuple(warnings))
