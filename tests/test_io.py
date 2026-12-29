import pandas as pd
import pytest

from conftest import OFFICIAL, to_bytes
from trace_lite import DataError, load_bytes
from trace_lite.io import COLUMNS

OK = ["T1", "2026-11-01 10:00:00", "A", "B", 1000, "card", "X", 10]


def row(**kw):
    return [kw.get(c, v) for c, v in zip(COLUMNS, OK)]


def problems(raw):
    with pytest.raises(DataError) as e:
        load_bytes(raw)
    return " ".join(e.value.problems)


def test_official_file_loads_clean():
    d = load_bytes(OFFICIAL.read_bytes())
    assert d.frame.shape == (1000, 8) and d.warnings == ()
    assert d.frame.amount.sum() == 52_570_190


@pytest.mark.parametrize("raw,text", [
    (b"", "пуст"), (b"  \n\n", "пуст"), (b"\x89PNG\r\n\x1a\n\x00\xff", "UTF-8"), (b"a\x00b", "не текстовый"),
    ("Сумма".encode("cp1251"), "UTF-8"), (b"hello world", "Нет обязательных колонок"),
    ((",".join(COLUMNS)).encode(), "нет операций"), ((",".join(COLUMNS) + "\nT1,2\n").encode(), "Число значений"),
    (to_bytes([OK]).replace(b",", b";"), "точка с запятой")])
def test_unreadable_files(raw, text):
    assert text in problems(raw)


@pytest.mark.parametrize("col", COLUMNS)
def test_each_missing_column_is_named(col):
    assert col in problems(pd.DataFrame([OK], columns=COLUMNS).drop(columns=col).to_csv(index=False).encode())


@pytest.mark.parametrize("change,text", [
    (dict(amount=-5), "больше нуля"), (dict(amount=0), "больше нуля"), (dict(amount="abc"), "не является числом"),
    (dict(amount="inf"), "не является числом"), (dict(amount="nan"), "не является числом"), (dict(amount=""), "Пустое"),
    (dict(timestamp="2026-13-45"), "дата"), (dict(timestamp="вчера"), "дата"), (dict(timestamp=""), "Пустое"),
    (dict(timestamp="2026-11-01T10:00:00Z"), "поясом"), (dict(sender_account=""), "Пустое"), (dict(receiver_account=" "), "Пустое"),
    (dict(transaction_id=""), "Пустое")])
def test_bad_values_stop_analysis_with_row_number(change, text):
    msg = problems(to_bytes([row(transaction_id="T0"), row(**change)]))
    assert text in msg and ("3" in msg or "поясом" in msg)


def test_duplicate_ids_rejected():
    assert "Повторяется transaction_id, строки: 2, 3" in problems(to_bytes([OK, OK]))


def test_all_problems_reported_together():
    msg = problems(to_bytes([row(amount=-1), row(transaction_id="T2", timestamp="x")]))
    assert "больше нуля" in msg and "дата" in msg


@pytest.mark.parametrize("change,text", [
    (dict(sender_account_age_days=""), "Возраст"), (dict(sender_account_age_days=-3), "Возраст"),
    (dict(city=""), "city"), (dict(channel=""), "channel"), (dict(receiver_account="A"), "самому себе")])
def test_soft_problems_warn_and_keep_rows(change, text):
    d = load_bytes(to_bytes([row(transaction_id="T0"), row(**change)]))
    assert len(d.frame) == 2 and text in " ".join(d.warnings)


def test_bom_extra_column_and_order_are_accepted():
    f = pd.DataFrame([OK], columns=COLUMNS).assign(note="n")[["note", *reversed(COLUMNS)]]
    d = load_bytes(b"\xef\xbb\xbf" + f.to_csv(index=False).encode())
    assert list(d.frame.columns) == COLUMNS and "note" in d.warnings[0]


def test_na_like_account_name_is_not_lost():
    assert load_bytes(to_bytes([row(sender_account="NA")])).frame.sender_account[0] == "NA"
