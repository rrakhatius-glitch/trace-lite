"""M01: какой файл принимается, а какой нет, и что об этом сказано. Коды — ANALYTICAL_MODULE_SPEC, разделы 3.4–3.8."""
import pytest

from trace_aml import parsing as p
from trace_aml.contracts import ERROR, check_all
from trace_aml.m01_validation import CATALOG, summary, validate

HEAD = ",".join(p.COLUMNS)
GOOD = dict(transaction_id="T1", timestamp="2026-11-01 10:00:00", sender_account="ACC1", receiver_account="ACC2", amount="1000.50", channel="card", city="Актобе", sender_account_age_days="100")


def make(*changes, head=HEAD, end="\n"):
    rows = [{**GOOD, "transaction_id": f"T{k}", **c} for k, c in enumerate(changes, 1)]
    return (head + end + end.join(",".join('"' + v.replace('"', '""') + '"' for v in r.values()) for r in rows) + end).encode("utf-8")


def codes(raw):
    v = validate(raw); check_all("ISSUE", v.issues)
    return v.accepted, set(v.counts())


def test_clean_file_has_no_issues():
    v = validate(make({}, dict(receiver_account="ACC3")))
    assert v.status == "accepted" and v.issues == () and [r.line for r in v.records] == [2, 3] and v.records[0].raw == GOOD


FILES = [
    ("empty", b"", "IN-F01"), ("spaces", b"  \n \n", "IN-F01"), ("head_only", (HEAD + "\n").encode(), "IN-F01"), ("cp1251", make({}).decode().encode("cp1251"), "IN-F03"),
    ("utf16", make({}).decode().encode("utf-16"), "IN-F04"), ("utf16_no_bom", make({}).decode().encode("utf-16-le"), "IN-F04"), ("xlsx", b"PK\x03\x04" + b"0" * 50, "IN-F05"),
    ("html", b"<html><table></table>", "IN-F06"), ("nul", make({}) + b"\x00", "IN-F06"), ("semicolon", make({}).replace(b",", b";"), "IN-F08"), ("tab", make({}).replace(b",", b"\t"), "IN-F09"),
    ("no_column", make({}, head=HEAD.replace("amount", "price")), "IN-F10"), ("twice", make({}, head=HEAD.replace("city", "channel")), "IN-F10"), ("case", make({}, head=HEAD.replace("amount", "Amount")), "IN-F11"),
    ("cyrillic_name", make({}, head=HEAD.replace("city", "сity")), "IN-F11"), ("hidden_name", make({}, head=HEAD.replace("city", "ci\u200bty")), "IN-F11"),
    ("short_row", make({}) + b"T9,2026-11-01 10:00:00,A\n", "IN-F14"), ("open_quote", make({}) + b'"T9,2026\n', "IN-F14"), ("cr_only", make({}, end="\r"), "IN-F16"),
    ("head_again", make({}) + (HEAD + "\n").encode(), "IN-F17"), ("total", make({}) + "Итого,,,,1000,,,\n".encode(), "IN-F17"), ("huge_cell", make(dict(city="x" * 140_000)), "IN-F18"),
]


@pytest.mark.parametrize("name,raw,code", FILES, ids=[f[0] for f in FILES])
def test_bad_file_is_refused_with_reason(name, raw, code):
    ok, found = codes(raw)
    assert not ok and code in found


VALUES = [
    *[("amount", v, c) for v, c in (("1e400", "IN-A01"), ("9" * 400, "IN-A01"), ("1e999999999", "IN-A02"), ("1e30", "IN-A03"), ("1000000000000.01", "IN-A03"), ("9" * 20, "IN-A03"), ("1e3", "IN-A04"), ("1_000", "IN-A05"),
                                    ("١٠٠", "IN-A06"), ("１００", "IN-A06"), ("+100", "IN-A07"), ("NaN", "IN-A08"), ("Infinity", "IN-A08"), ("0x10", "IN-A08"), ("1000 ₸", "IN-A08"), ("5.", "IN-A08"), ("1 000", "IN-A09"),
                                    ("1,000.50", "IN-A09"), ("1000,50", "IN-A09"), ("1\u00a0000", "IN-A09"), ("", "IN-A10"), ("0", "IN-A11"), ("0.00", "IN-A11"), ("-0", "IN-A11"), ("-5", "IN-A11"), ("0.001", "IN-A12"), ("1e-400", "IN-A12"), ("100.100", "IN-A13"))],
    *[("timestamp", v, c) for v, c in (("20261101T100000", "IN-T03"), ("2026-W44-7", "IN-T03"), ("2026-11-01", "IN-T05"), ("01.11.2026 10:00", "IN-T07"), ("11/01/2026", "IN-T07"), ("1793500000", "IN-T07"), ("2026-11-01 10:00:00Z", "IN-T08"),
                                       ("2026-11-01T10:00:00+05:00", "IN-T08"), ("2026-02-30 10:00:00", "IN-T09"), ("2026-11-01 25:00:00", "IN-T09"), ("2026-11-01 24:00:00", "IN-T09"), ("2026-11-01 10:00:60", "IN-T09"), ("", "IN-T09"),
                                       ("0001-01-01 09:00:00", "IN-T10"), ("9999-01-01 09:00:00", "IN-T10"), ("２０26-11-01 10:00:00", "IN-T07"))],
    *[("sender_account", v, c) for v, c in (("", "IN-I02"), ("   ", "IN-I02"), ("A" * 65, "IN-I03"), ("A\nB", "IN-I04"), ("A\tB", "IN-I04"), ("ACC\u200b1", "IN-I05"), ("ACC\u202e1", "IN-I05"), ("ACC1\u00a0", "IN-I05"), ("NULL", "IN-I09"), ("n/a", "IN-I09"), ("-", "IN-I09"))],
    ("transaction_id", "None", "IN-I09"), ("city", "x" * 101, "IN-O03"),
]


@pytest.mark.parametrize("column,value,code", VALUES, ids=[f"{c}-{k}" for k, (_, _, c) in enumerate(VALUES)])
def test_bad_value_is_refused_with_place(column, value, code):
    v = validate(make({}, {column: value}))
    hit = [i for i in v.issues if i.code == code]
    assert not v.accepted and v.records == () and [(i.line, i.field, i.severity) for i in hit] == [(3, column, ERROR)] and hit[0].recommendation


WARN = [
    ("age_empty", [dict(sender_account_age_days="")], "IN-Y01"), ("age_text", [dict(sender_account_age_days="-1")], "IN-Y01"), ("age_power", [dict(sender_account_age_days="1e400")], "IN-Y02"), ("age_90000", [dict(sender_account_age_days="90000")], "IN-Y03"),
    ("no_seconds", [dict(timestamp="2026-11-01 10:00")], "IN-T04"), ("self", [dict(receiver_account="ACC1")], "IN-I12"), ("case", [{}, dict(receiver_account="acc1")], "IN-I07"), ("fullwidth", [{}, dict(receiver_account="ＡCC1")], "IN-I07"),
    ("cyrillic", [{}, dict(receiver_account="АСС1")], "IN-I08"), ("one_mixed_word", [dict(receiver_account="АCC9")], "IN-I08"), ("zero_id", [dict(transaction_id="1"), dict(transaction_id="001")], "IN-I06"), ("formula", [dict(sender_account="=1+1")], "IN-I10"),
    ("no_city", [dict(city="")], "IN-O01"), ("channel", [dict(channel="pigeon")], "IN-O02"), ("city_formula", [dict(city="=cmd()")], "IN-O04"), ("city_hidden", [dict(city="Ак\u200bтобе")], "IN-O05"), ("trim", [dict(city=" Актобе ")], "IN-N01"), ("single", [{}], "IN-F19"),
]


@pytest.mark.parametrize("name,rows,code", WARN, ids=[w[0] for w in WARN])
def test_strange_but_clear_value_is_accepted_with_warning(name, rows, code):
    ok, found = codes(make(*rows))
    assert ok and code in found


def test_names_are_not_suspicious_by_alphabet():
    """Счёт кириллицей и смешанный номер вроде СЧЁТ_A1 — не подделка."""
    assert "IN-I08" not in codes(make(dict(sender_account="СЧЁТ_A1", receiver_account="Склад")))[1]


def test_all_problems_are_listed_at_once():
    v = validate(make(dict(amount="abc"), dict(timestamp="2026-11-01"), dict(sender_account="")) + b"T9,x\n")
    assert {(i.code, i.line) for i in v.issues} >= {("IN-A08", 2), ("IN-T05", 3), ("IN-I02", 4), ("IN-F14", 5)} and v.rows_with_errors == 4


def test_line_is_where_the_record_starts():
    raw = make(dict(city="А\nБ"), dict(amount="abc"))
    assert [(i.line, i.code) for i in validate(raw).issues if i.severity == ERROR] == [(4, "IN-A08")]


def test_mixed_zones_are_named():
    v = validate(make({}, dict(timestamp="2026-11-01T10:00:00Z"), dict(timestamp="2026-11-01T10:00:00+05:00")))
    assert [i for i in v.issues if i.code == "IN-T15"][0].message.endswith("+05:00, Z, без пояса")


def test_repeated_id_names_every_line():
    v = validate(make({}, dict(transaction_id="T1")))
    assert [i.line for i in v.issues if i.code == "IN-I01"] == [2, 3]


def test_limits():
    assert "IN-F07" in validate(make({}, {}), dict(max_rows=1)).counts() and "IN-F07" in validate(make({}), dict(max_bytes=10)).counts()


def test_accepted_forms():
    """BOM, CRLF, пустые строки, другой порядок и лишняя колонка не мешают."""
    raw = b"\xef\xbb\xbf" + make({}, {}, end="\r\n").replace(b"\r\n", b"\r\n\r\n")
    v = validate(raw); assert v.accepted and v.format["bom"] and [r.line for r in v.records] == [3, 5]
    cols = list(reversed(p.COLUMNS)) + ["note"]; rows = [",".join([{**GOOD, "transaction_id": i, "note": "n"}[c] for c in cols]) for i in "ab"]
    v = validate("\n".join([",".join(cols), *rows]).encode()); assert v.accepted and set(v.counts()) == {"IN-F13"} and v.records[1].raw["transaction_id"] == "b"


def test_message_hides_nothing_and_stays_short():
    text = summary(validate(make({}, dict(sender_account="ACC\u200b1"))).issues)[0]
    assert "строки: 3" in text and "ACC<U+200B>1" in text and "Что сделать" in text
    assert max(len(i.value or "") for i in validate(make(dict(sender_account="Я\u200b" * 5000))).issues) <= 40


def test_no_content_crashes_validation():
    """Случайные байты и испорченный файл дают отказ с причиной, а не сбой."""
    import random
    g, good = random.Random(7), make({}, {}, {})
    for _ in range(1500):
        b = bytearray(good)
        for _ in range(g.randrange(1, 6)): b[g.randrange(len(b))] = g.choice([0, 9, 10, 13, 34, 44, 45, 46, 48, 59, 255, g.randrange(256)])
        v = validate(bytes(b)); assert v.accepted or any(i.severity == ERROR for i in v.issues)


def test_catalog_is_complete():
    assert all(len(v) == 3 and all(v) for v in CATALOG.values())


def test_header_after_blank_lines_keeps_its_line():
    raw = b"\n\n" + make({}, head=HEAD.replace("amount", "Amount"))
    assert [(i.code, i.line) for i in validate(raw).issues] == [("IN-F11", 3)]


def test_year_limits():
    ok = lambda y: codes(make(dict(timestamp=f"{y}-06-01 10:00:00")))[0]
    assert [ok(y) for y in (1999, 2000, 2100, 2101)] == [False, True, True, False]


def test_examples_from_the_manual():
    from official_file import ROOT
    good, bad = (validate((ROOT / "trace_aml/examples" / f).read_bytes()) for f in ("ok.csv", "bad.csv"))
    assert good.status == "accepted_with_warnings" and set(good.counts()) == {"IN-N01", "IN-O01", "IN-Y01"}
    assert set(bad.counts()) == {"IN-A04", "IN-A09", "IN-A12", "IN-I01", "IN-I09", "IN-T07", "IN-T08", "IN-T15"}
