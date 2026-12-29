"""Ожидаемые отказы и допустимые входные данные. Правила К1–К6 не должны получать неоднозначные данные.
Обоснование: METHODOLOGY_V9, раздел 1. Здесь только то, что редакция 9 обязана и умеет делать;
непринятые меры защиты лежат в test_step1_known_defects.py."""
import pytest

from rulekit import COLUMNS, core, rows, to_bytes
from trace_v9.io import DataError, load_bytes

good = lambda: rows([(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c"), (40, "C", "E", 100_000, "e")])


def changed(column, value, line=1):
    t = good(); t[line][column] = value
    return t


FIELDS = [  # (имя, колонка, значение, слово в сообщении)
    ("amount_text", "amount", "abc", "Сумма"), ("amount_nan", "amount", "NaN", "Сумма"), ("amount_infinity", "amount", "Infinity", "Сумма"),
    ("amount_zero", "amount", "0", "Сумма"), ("amount_negative", "amount", "-5", "Сумма"), ("amount_below_tiyn", "amount", "100.555", "тиына"),
    ("amount_comma", "amount", "1000,50", "Сумма"), ("amount_space", "amount", "1 000", "Сумма"), ("amount_empty", "amount", "", "amount"),
    ("time_text", "timestamp", "вчера", "время"), ("time_dots", "timestamp", "16.11.2026 09:20", "время"), ("time_30_february", "timestamp", "2026-02-30 09:20", "время"),
    ("time_zone", "timestamp", "2026-11-16T09:20:00+05:00", "поясом"), ("time_utc", "timestamp", "2026-11-16T09:20:00Z", "поясом"), ("time_empty", "timestamp", "", "timestamp"),
    ("id_repeated", "transaction_id", "a", "transaction_id"), ("id_empty", "transaction_id", "", "transaction_id"),
    ("sender_empty", "sender_account", "", "sender_account"), ("receiver_empty", "receiver_account", " ", "receiver_account"),
]


@pytest.mark.parametrize("name,column,value,word", FIELDS, ids=[f[0] for f in FIELDS])
def test_bad_value_is_refused_with_line_number(name, column, value, word):
    """Логика: файл не принят, названы причина и строка 3 (вторая операция)."""
    with pytest.raises(DataError) as e:
        load_bytes(to_bytes(changed(column, value)))
    text = str(e.value)
    assert word in text and "3" in text.split("строки:")[-1]


@pytest.mark.parametrize("name,column,value,word", FIELDS, ids=[f[0] for f in FIELDS])
def test_core_refuses_too(name, column, value, word):
    """Логика: ядро проверяет вход само и не считает баллы по таким строкам."""
    with pytest.raises(ValueError, match="строка 2"):
        core.run(changed(column, value))


FILES = [
    ("empty", b"", "пуст"), ("spaces", b" \n \n", "пуст"), ("header_only", to_bytes([]), "нет операций"),
    ("cp1251", to_bytes(changed("city", "Актобе")).decode("utf-8").encode("cp1251"), "UTF-8"), ("nul_byte", to_bytes(good()) + b"\x00", "не текстовый"),
    ("semicolon", to_bytes(good()).replace(b",", b";"), "точка с запятой"), ("extra_value", to_bytes(good()) + b"x,y\n", "Число значений"),
    ("repeated_column", to_bytes(good()).replace(b"city", b"channel", 1), "city"),
]


@pytest.mark.parametrize("name,raw,word", FILES, ids=[f[0] for f in FILES])
def test_bad_file_is_refused(name, raw, word):
    """Логика: файл с неверным строением не принимается, причина названа. Вход: таблица FILES. Обоснование: догадка об устройстве файла меняет данные."""
    with pytest.raises(DataError) as e:
        load_bytes(raw)
    assert word in str(e.value)


@pytest.mark.parametrize("column", COLUMNS)
def test_missing_column_is_named(column):
    """Логика: без любой из восьми обязательных колонок файл не принимается, колонка названа. Обоснование: METHODOLOGY_V9, раздел 1."""
    with pytest.raises(DataError, match=column):
        load_bytes(to_bytes([{k: v for k, v in r.items() if k != column} for r in good()], [c for c in COLUMNS if c != column]))


def test_all_problems_are_reported_together():
    """Логика: сумма abc в строке 2 и время «вчера» в строке 3 дают два сообщения сразу. Обоснование: файл исправляют за один раз."""
    t = good(); t[0]["amount"] = "abc"; t[1]["timestamp"] = "вчера"
    with pytest.raises(DataError) as e:
        load_bytes(to_bytes(t))
    assert len(e.value.problems) == 2


def test_good_file_has_no_warnings():
    """Логика: три верные строки принимаются без предупреждений. Обоснование: лишняя тревога обесценивает настоящую."""
    ds = load_bytes(to_bytes(good()))
    assert len(ds.rows) == 3 and ds.warnings == ()


WARN = [  # принимается, но с предупреждением: оценка возможна, человек должен знать об ограничении
    ("age_empty", "sender_account_age_days", "", "Возраст"), ("age_negative", "sender_account_age_days", "-1", "Возраст"), ("age_text", "sender_account_age_days", "abc", "Возраст"),
    ("city_empty", "city", "", "city"), ("channel_empty", "channel", "", "channel"), ("self_transfer", "receiver_account", "M", "самому себе"),
]


@pytest.mark.parametrize("name,column,value,word", WARN, ids=[w[0] for w in WARN])
def test_accepted_with_warning(name, column, value, word):
    """Логика: необязательные сведения с пробелами принимаются, строка 3 названа. Вход: таблица WARN. Обоснование: оценка возможна, но ограничена."""
    ds = load_bytes(to_bytes(changed(column, value)))
    assert len(ds.rows) == 3 and any(word in w and "3" in w for w in ds.warnings)


def test_exact_duplicates_are_reported_and_kept():
    """Логика: одинаковые операции с разными ID не удаляются молча."""
    t = good(); t.append({**t[1], "transaction_id": "c-copy"})
    ds = load_bytes(to_bytes(t))
    assert len(ds.rows) == 4 and any("дубли" in w and "3" in w and "5" in w for w in ds.warnings)


def test_column_order_bom_and_extra_column_do_not_change_scores():
    """Логика: обратный порядок колонок, BOM, CRLF и лишняя колонка note не меняют баллы. Обоснование: это вид файла, а не содержание."""
    t = good(); base = [x["R"] for x in core.run(t)[1]]
    raw = b"\xef\xbb\xbf" + to_bytes([{**r, "note": "x"} for r in t], [*reversed(COLUMNS), "note"]).replace(b"\n", b"\r\n")
    ds = load_bytes(raw)
    assert [x["R"] for x in core.run(list(ds.rows))[1]] == base and any("note" in w for w in ds.warnings)
