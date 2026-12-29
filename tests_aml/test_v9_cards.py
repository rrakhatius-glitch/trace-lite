"""AU-03 и AU-09: фразы карточки не противоречат баллу. Баллы и расчёт не меняются, trace_v9 тоже."""
import pytest

from official_file import official_bytes
from rulekit import D, H, history, rows, to_bytes
from trace_aml.scoring import score_bytes
from trace_aml.v9_cards import card, text
from trace_v9.io import load_bytes
from trace_aml.v9_fast import analyze

made = lambda ops, **k: analyze(load_bytes(to_bytes(rows(ops, **k))))
why = lambda r, i, cut="retro": " ".join(card(r, i, cut)["why"]); checks = lambda r, i, cut="retro": " ".join(card(r, i, cut)["checks"])
day_series = lambda each: history("N", 25_000, 5) + [(k, "N", f"R{k}", each, f"s{k}") for k in range(8)]


def test_two_signals_are_not_called_one():
    r = made(day_series(500_000)); t = why(r, "s0"); c = card(r, "s0", "retro")
    assert "Единственный признак" not in t and "не подтвердились" not in t and len(c["counted"]) == 2
    for e in c["counted"]: assert e["title"].lower() in t.lower()


def test_the_only_signal_is_still_called_the_only_one():
    r = made(history("A", 20_000, 5) + [(0, "A", "Z", 900_000, "x")]); assert "Единственный признак — сумма" in why(r, "x")


def test_day_series_is_not_explained_by_night():
    t = why(made(day_series(200_000)), "s0"); assert "Почему не High" in t and "ноч" not in t.lower()


def test_night_series_still_names_the_night():
    ops = [(-20 * D + k * D, "N", f"H{k}", 25_000, f"h{k}") for k in range(5)] + [(-7 * H + k * 10, "N", f"R{k}", 30_000, f"s{k}") for k in range(5)]
    r = made(ops); c = card(r, "s0", "retro"); assert 40 <= c["score"] < 70 and "Ночь" in " ".join(c["why"])


def test_direct_return_is_named():
    r = made([(0, "A", "B", 200_000, "a"), (H, "B", "A", 200_000, "b")])
    for i in "ab":
        t = checks(r, i); assert "Возврата и сбора не найдено" not in t and "прямой возврат" in t.lower() and "200 000 ₸" in t
    assert "прямой возврат" not in checks(r, "a", "moment").lower(), "на момент первой операции возврата ещё не было"


def test_far_or_missing_return_is_not_named():
    for later in ([], [(5 * D, "B", "A", 200_000, "b")]): assert "Возврата и сбора не найдено" in checks(made([(0, "A", "B", 200_000, "a"), *later]), "a")


def test_future_is_unknown_at_the_moment():
    r = made([(0, "A", "M", 200_000, "a"), (20, "M", "C", 150_000, "c")]); now = checks(r, "a", "moment")
    assert "переслал дальше" not in now and "ещё неизвестно" in now and "переслал дальше" in checks(r, "a")


def test_series_at_the_moment_does_not_speak_about_the_future():
    r = made(day_series(200_000)); late = [i for i in r.transactions.transaction_id if 40 <= r.transactions.set_index("transaction_id").moment[i] < 70 and card(r, i, "moment")["counted"][0]["name"] == "series"]
    assert late and all("к этому моменту" in why(r, i, "moment") for i in late)


def test_numbers_of_every_official_card_stay_the_same():
    r = score_bytes(official_bytes()).result; changed = 0
    for i in r.transactions.transaction_id:
        for cut in ("retro", "moment"):
            a, b = r.card(i, cut), card(r, i, cut); changed += a != b
            assert {k: v for k, v in a.items() if k not in ("why", "checks")} == {k: v for k, v in b.items() if k not in ("why", "checks")} and len(a["checks"]) == len(b["checks"])
            joined = " ".join(b["why"] + b["checks"])
            assert not (cut == "moment" and "переслал дальше" in joined) and not ("Единственный признак" in joined and len(b["counted"]) > 1)
    assert changed > 0


def test_text_is_plain():
    r = made([(0, "**A**", "[x](http://y)", 200_000, "<b>a</b>")]); t = text(card(r, "<b>a</b>", "retro")); assert "<b>a</b>" in t and "[x](http://y)" in t
