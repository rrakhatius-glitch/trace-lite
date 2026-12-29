"""M02: точные деньги, время без догадок, исходные значения, независимость от порядка строк и ID."""
import random
from collections import Counter

import pytest

from test_m01_validation import make
from trace_aml.m01_validation import validate
from trace_aml.m02_normalization import NotAccepted, normalize, relation


def ds(*rows):
    return normalize(validate(make(*rows)))


def at(t, **k):
    return dict(timestamp=f"2026-11-01 {t}", **k)


@pytest.mark.parametrize("text,minor", [("0.01", 1), ("0.1", 10), ("1000.50", 100050), ("2670", 267000), ("4035.29", 403529), ("999999999999.99", 99999999999999), ("1000000000000", 10 ** 14), ("007", 700)])
def test_money_is_exact(text, minor):
    assert ds(dict(amount=text)).transactions[0].amount_minor == minor


def test_time_has_one_form_and_no_guessed_zone():
    d = ds(dict(timestamp="2026-11-01T10:00:00"), dict(timestamp="2026-11-01 10:01"), dict(timestamp="2026-11-01 10:02:00.5"))
    assert [(t.ts_local, t.ts_precision, t.tz_status) for t in d.transactions] == [("2026-11-01 10:00:00", "second", "unknown"), ("2026-11-01 10:01:00", "minute", "unknown"), ("2026-11-01 10:02:00.500000", "subsecond", "unknown")]


def test_source_is_kept_and_changes_are_recorded():
    t = ds({}, dict(sender_account=" ACC1 ", sender_account_age_days="abc", city="")).by_line[3]
    assert t.sender_account_id == "ACC1" and t.raw["sender_account"] == " ACC1 " and t.sender_age_days is None and t.city is None
    assert [(c.field, c.rule, c.before, c.after) for c in t.transforms] == [("sender_account", "trim", " ACC1 ", "ACC1"), ("sender_account_age_days", "age_unknown", "abc", None), ("city", "empty_to_null", "", None)]
    assert set(t.quality_flags) >= {"IN-N01", "IN-Y01", "IN-O01"}


def test_accounts_that_look_alike_are_not_merged():
    assert len(ds({}, dict(receiver_account="acc1"), dict(receiver_account="АСС1")).accounts) == 4


def test_rejected_file_is_not_normalized():
    with pytest.raises(NotAccepted): ds(dict(amount="abc"))


ROWS = [at("10:00:05", receiver_account="B"), at("10:00:05", receiver_account="C", amount="5"), at("10:00:06"), at("09:00:00", receiver_account="D"), at("10:00:05", receiver_account="B")]


def test_row_order_changes_only_dataset_id():
    rows = [{**r, "transaction_id": f"T{k}"} for k, r in enumerate(ROWS)]; a = ds(*rows); g = random.Random(1)
    for _ in range(10):
        g.shuffle(rows); b = ds(*rows)
        assert b.content_hash == a.content_hash and [t.transaction_id for t in b.transactions] == [t.transaction_id for t in a.transactions]
    assert b.dataset_id != a.dataset_id


def test_id_does_not_order_simultaneous_operations():
    """MD-02 на уровне M02: какой бы ID ни достался операциям одной секунды, группа одна, порядок неизвестен."""
    for ids in (("p1", "p2"), ("p2", "p1")):
        d = ds(at("10:00:05", transaction_id=ids[0], receiver_account="B"), at("10:00:05", transaction_id=ids[1], receiver_account="C"), at("10:00:06", transaction_id="z"))
        x, y, z = (d.by_id[i] for i in (*ids, "z"))
        assert x.time_group == y.time_group < z.time_group and relation(x, y) == relation(y, x) == "unknown" and relation(x, z) == "before" and relation(z, y) == "after"
        assert [t.receiver_account_id for t in d.groups[0]] == ["B", "C"]          # порядок вывода задают данные, а не ID


def test_time_without_seconds_covers_the_whole_minute():
    d = ds(at("10:00", transaction_id="m"), at("10:00:59", transaction_id="s"), at("10:01:00", transaction_id="n"))
    m, s, n = (d.by_id[i] for i in "msn")
    assert relation(m, s) == "unknown" and relation(m, n) == "before" and relation(s, n) == "before" and [len(g) for g in d.groups] == [2, 1]


def test_groups_follow_pairwise_relation():
    """Свойство на случайных наборах: операции разных групп всегда упорядочены, группа связна."""
    g = random.Random(3)
    for _ in range(60):
        d = ds(*[at(g.choice(["10:00", "10:00:30", "10:00:30.5", "10:00:59", "10:01:00", "10:01", "10:02:00"])) for _ in range(6)])
        seq = d.transactions
        assert all(relation(a, b) == "before" for a in seq for b in seq if a.time_group < b.time_group)
        assert all(any(relation(t, o) == "unknown" for o in group if o is not t) for group in d.groups if len(group) > 1 for t in group)


def test_every_row_has_one_record():
    d = ds(*[at("10:00:00") for _ in range(20)])
    assert Counter(t.source_line for t in d.transactions) == Counter(range(2, 22)) and len(d.by_id) == 20
