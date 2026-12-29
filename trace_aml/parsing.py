"""Разбор отдельных значений. Каждая функция возвращает значение или код ошибки и ничего не исправляет сама."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from functools import lru_cache

COLUMNS = ("transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "sender_account_age_days")
MAX_TENGE = 10 ** 12
MAX_AGE = 36525
CHANNELS = ("mobile", "web", "card", "atm")
PLACEHOLDERS = frozenset({"null", "none", "nan", "nil", "n/a", "#n/a", "-", "--", "—"})
FORMULA = tuple("=+-@＝＋－＠\t\r\n")

_AMOUNT = re.compile(r"[0-9]{1,13}(\.[0-9]{1,2})?")
_TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})[ T]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?")
_ZONE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9:.]+ ?(Z|z|UTC|GMT|[+-][0-9]{2}(?::?[0-9]{2})?)")
_AGE = re.compile(r"[0-9]{1,5}(\.[0-9]{1,6})?")
# кириллические и греческие буквы, неотличимые на вид от латинских
_PAIRS = ("аa вb еe кk мm нh оo рp сc тt уy хx іi јj ѕs ԁd һh "
          "αa βb εe ηh ιi κk μm νv οo ρp τt υy χx")
_TWINS = {ord(p[0]): p[1] for p in _PAIRS.split()}
_BLANKS = {0x115F, 0x1160, 0x2800, 0x3164, 0xFFA0}


def trim(v: str) -> str:
    """Единственное разрешённое изменение: обычные пробелы по краям."""
    return v.strip(" ")


def show(v: str, limit: int = 40) -> str:
    """Значение для сообщения: невидимые знаки видны кодами, длина ограничена."""
    s = "".join(f"<U+{ord(c):04X}>" if c != " " and hidden(c) else c for c in v[:limit + 1])
    return s if len(s) <= limit else s[:limit - 1] + "…"


def hidden(c: str) -> bool:
    """Управляющий или невидимый знак, а также пробел, который не выглядит обычным."""
    if " " <= c <= "~":
        return False
    return unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs") or 0xFE00 <= ord(c) <= 0xFE0F or ord(c) in _BLANKS


def hidden_codes(v: str) -> list[str]:
    return [f"U+{ord(c):04X}" for c in dict.fromkeys(v) if hidden(c)]


@lru_cache(65536)
def folded(v: str) -> str:
    return unicodedata.normalize("NFKC", v).casefold()


@lru_cache(65536)
def skeleton(v: str) -> str:
    """Внешний вид ID. Нужен только для предупреждения: счета по нему не объединяются."""
    return folded(v).translate(_TWINS)


def disguised(v: str) -> bool:
    """В одном слове с латиницей стоят буквы-двойники другого алфавита, и только они."""
    low = v.lower()
    other = [c for c in low if c.isalpha() and not c.isascii()]
    return bool(other) and any(c.isascii() and c.isalpha() for c in low) and all(ord(c) in _TWINS for c in other)


def amount(v: str) -> tuple[int | None, str | None]:
    """Сумма в целых тиынах без float. Запись проверяется до перевода в число."""
    if not v:
        return None, "IN-A10"
    if _AMOUNT.fullmatch(v):
        whole, _, part = v.partition(".")
        minor = int(whole) * 100 + int((part + "00")[:2])
        return (None, "IN-A11") if minor == 0 else (None, "IN-A03") if minor > MAX_TENGE * 100 else (minor, None)
    if any(c.isdigit() and not c.isascii() for c in v):
        return None, "IN-A06"
    if "_" in v:
        return None, "IN-A05"
    if m := re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]*)?[eE]([+-]?)([0-9]+)", v):
        sign, power = m[1], m[2].lstrip("0")
        if sign == "-":
            return None, "IN-A12"
        return None, "IN-A02" if len(power) > 4 else "IN-A01" if int(power or 0) >= 308 else "IN-A03" if int(power or 0) >= 13 else "IN-A04"
    if re.fullmatch(r"\+[0-9.]+", v):
        return None, "IN-A07"
    if re.fullmatch(r"-[0-9.]+", v):
        return None, "IN-A11"
    if re.fullmatch(r"[0-9]+(\.[0-9]*)?", v):
        whole, _, part = v.partition(".")
        if len(whole) > 13:
            return None, "IN-A01" if len(whole) > 308 else "IN-A03"
        return None, "IN-A08" if not part else "IN-A12" if part[2:].strip("0") else "IN-A13"
    if re.fullmatch(r"[0-9][0-9 ,.'\u00a0\u202f]*", v):
        return None, "IN-A09"
    return None, "IN-A08"


def timestamp(v: str) -> tuple[datetime | None, str, str | None]:
    """(местное время, точность записи, код ошибки). Пояс, день и месяц не угадываются."""
    if m := _TIME.fullmatch(v):
        try:
            t = datetime(*map(int, m.groups()[:5]), int(m[6] or 0), int((m[7] or "0").ljust(6, "0")))
        except ValueError:
            return None, "", "IN-T09"
        if not 2000 <= t.year <= 2100:
            return None, "", "IN-T10"
        return t, "subsecond" if m[7] else "second" if m[6] else "minute", None
    if not v:
        return None, "", "IN-T09"
    if _ZONE.fullmatch(v):
        return None, "", "IN-T08"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
        return None, "", "IN-T05"
    if re.fullmatch(r"[0-9]{8}(T[0-9]{4,6})?|[0-9]{4}-?W[0-9]{2}.*", v):
        return None, "", "IN-T03"
    return None, "", "IN-T07"


def zone(v: str) -> str | None:
    m = _ZONE.fullmatch(v)
    return m[1] if m else None


def age(v: str) -> tuple[float | None, str | None]:
    """Возраст счёта в днях. Непонятное значение не отказ: возраст становится неизвестным, причина сохраняется."""
    if _AGE.fullmatch(v):
        x = float(v)
        return (x, None) if x <= MAX_AGE else (None, "IN-Y03")
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", v):
        return None, "IN-Y03"
    return None, "IN-Y02" if re.fullmatch(r"[0-9.]+[eE][+-]?[0-9]+", v) else "IN-Y01"
