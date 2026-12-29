"""Известные дефекты редакции 9. Здесь дефекты только обнаруживаются, исправлений нет.

У каждого дефекта две проверки:
  test_defect_is_present  — сегодня программа ведёт себя именно так (дефект воспроизведён, а не предположен);
  test_required_behaviour — как должно быть. Помечена xfail(strict): сейчас не выполняется.
Когда дефект исправят, первая проверка упадёт, а вторая даст XPASS и тоже остановит прогон:
запись нужно будет осознанно перенести в обычные тесты.

basis: «методология» — противоречит METHODOLOGY_V9 или смыслу её правил;
       «проект» — требование ANALYTICAL_MODULE_SPEC, разделы 3.4–3.9, которое редакция 9 не обещала."""
from dataclasses import dataclass
from typing import Callable

import pytest

from rulekit import D, H, core, history, lg, rows, score, Scored, to_bytes
from trace_v9 import DataError, analyze_bytes

pair = lambda: rows([(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")])


@dataclass(frozen=True)
class Defect:
    code: str
    logic: str
    basis: str
    now: Callable        # True, пока дефект есть
    required: Callable   # True, когда поведение верное
    why: str


def changed(line=1, **values):
    t = pair(); t[line].update(values)
    return t


def outcome(table):
    """'отказ', 'предупреждение', 'молча' или имя необработанной ошибки."""
    try: ds = analyze_bytes(to_bytes(table))
    except DataError: return "отказ"
    except Exception as e: return type(e).__name__
    return "предупреждение" if ds.warnings else "молча"


def crash(code, value, error):
    t = changed(amount=value)
    return Defect(code, f"сумма {value[:14]} роняет расчёт", "методология", lambda: outcome(t) == error, lambda: outcome(t) == "отказ", "AU-08: нужен отказ с номером строки, а не необработанная ошибка")


def silent(code, logic, table, need, why):
    return Defect(code, logic, "проект", lambda: outcome(table) == "молча", lambda: outcome(table) == need, why)


def compact(table, line):
    """Та же дата в другом допустимом виде: 20261116T090000."""
    t = [dict(r) for r in table]; t[line]["timestamp"] = t[line]["timestamp"].replace("-", "").replace(":", "").replace(" ", "T")
    return t


late = lambda: score([(k * H, f"B{k}", "S", 60_000, f"b{k}") for k in range(5)] + [(6 * H, "S", "P", 285_000, "o"), (20 * H, "LATE", "S", 8_000, "late")], ages=dict(S=10))
large = lambda: score(history("A", 20_000, 5) + [(k * 3 * D, "A", f"Z{k}", 600_000, f"x{k}") for k in range(6)])
two = [(k * 65, "S", "Q", 49_000, f"s{k}") for k in range(2)]
copies = two + [(m, s, r, a, i + "-copy") for m, s, r, a, i in two]
case_id = lambda b: score([(0, "A", b, 200_000, "a"), (20, "ACC1", "C", 190_000, "c")])


def card(ops, tid, cut="retro", part="why"):
    return " ".join(analyze_bytes(to_bytes(rows(ops))).card(tid, cut)[part])


day_series = lambda each: history("N", 25_000, 5) + [(k, "N", f"R{k}", each, f"s{k}") for k in range(8)]
back = [(0, "A", "B", 200_000, "a"), (H, "B", "A", 200_000, "b")]

DEFECTS = [
    # расчёт К1–К6
    Defect("AU-02_late_payer", "плательщик после вывода получает балл сбора", "методология", lambda: abs(late().get("late") - 75) < .02, lambda: late().get("late:collect") == 0,
           "деньги, пришедшие после вывода, выведены быть не могли; 8 000 ₸ получают 75"),
    Defect("AU-04_repeated_large", "шесть крупных платежей обнуляют друг друга", "методология", lambda: all(large().get(f"x{k}") == 0 for k in range(6)) and abs(large().get("x0@m") - 50) < .02,
           lambda: large().get("x0") > 0, "первый платёж на момент получал 50; повтор той же странности не должен полностью её стирать"),
    Defect("G-11_duplicates_raise_score", "повтор строк поднимает балл К5", "методология", lambda: score(two).get("s0") == 0 and abs(score(copies).get("s0") - 68.75) < .02,
           lambda: score(copies).get("s0") == score(two).get("s0"), "два платежа по 49 000 дают 0; копии тех же строк превращают их в четыре"),
    Defect("AU-07_future_leaks", "смешанная запись времени ломает срез «на момент»", "методология", lambda: abs(Scored(compact(pair(), 0)).get("a@m") - 100 * (.25 + .5 / 3)) < .02,
           lambda: Scored(compact(pair(), 0)).get("a@m") == Scored(pair()).get("a@m"), "время сортируется как текст: первая операция видит будущий вывод и получает 41,67 вместо 0"),
    Defect("AU-10_account_case", "ACC1 и acc1 — разные счета, схема исчезает молча", "проект", lambda: case_id("acc1").get("c") == 0 and outcome(rows([(0, "A", "acc1", 200_000, "a"), (20, "ACC1", "C", 190_000, "c")])) == "молча",
           lambda: outcome(rows([(0, "A", "acc1", 200_000, "a"), (20, "ACC1", "C", 190_000, "c")])) == "предупреждение", "IN-I07: объединять нельзя, предупредить нужно"),
    # объяснения баллов К4 и К6
    Defect("AU-03_only_sign", "два сигнала, а карточка называет сумму единственным", "методология", lambda: "Единственный признак — сумма" in card(day_series(500_000), "s0"),
           lambda: "Единственный признак" not in card(day_series(500_000), "s0"), "балл 55,9 складывается из суммы 36,3 и серии 19,6"),
    Defect("AU-03_night_for_day_series", "дневная серия объясняется ночью", "методология", lambda: "Ночь, скорость" in card(day_series(200_000), "s0"),
           lambda: "Ночь" not in card(day_series(200_000), "s0"), "серия в 09:00, ночного вклада в балле нет"),
    Defect("AU-09_direct_return", "после прямого возврата сказано «Возврата не найдено»", "методология", lambda: "Возврата и сбора не найдено" in card(back, "a", part="checks"),
           lambda: "Возврата и сбора не найдено" not in card(back, "a", part="checks"), "К2 действительно не сработал, но деньги вернулись; фраза неверна"),
    Defect("AU-09_future_as_fact", "на момент операции сказано «переслал дальше 0%»", "методология", lambda: "переслал дальше 0%" in card([(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")], "a", "moment", "checks"),
           lambda: "переслал дальше 0%" not in card([(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c")], "a", "moment", "checks"), "будущее в этот момент неизвестно; через 20 минут ушло 95 %"),
    # вход
    crash("AU-08_1e400", "1e400", "OverflowError"), crash("AU-08_1e999999999", "1e999999999", "Overflow"), crash("AU-08_400_digits", "9" * 400, "OverflowError"),
    silent("IN-A03_huge_amount", "сумма 1e30 принята как настоящая", changed(amount="1e30"), "отказ", "сумма заведомо невозможна"),
    silent("IN-A04_exponent", "сумма 1e5", changed(amount="1e5"), "отказ", "Excel мог потерять цифры"),
    silent("IN-A05_underscore", "сумма 1_000", changed(amount="1_000"), "отказ", "запись двусмысленна"),
    silent("IN-A06_other_digits", "сумма арабскими цифрами", changed(amount="١٠٠٠"), "отказ", "человек и программа могут прочесть её по-разному"),
    silent("IN-T02_mixed_time", "запись времени через пробел и через T", changed(timestamp="2026-11-16T09:20:00"), "предупреждение", "признак склейки двух источников"),
    silent("IN-T03_compact_time", "время вида 20261116T092000", compact(pair(), 1), "отказ", "порядок строк может стать неверным, см. AU-07"),
    silent("IN-T05_date_only", "дата без времени становится полуночью", changed(timestamp="2026-11-17"), "отказ", "К1–К5 зависят от часов и минут"),
    silent("IN-T10_year_0001", "год 0001", changed(line=0, timestamp="0001-01-01 09:00:00"), "отказ", "заведомая ошибка"),
    silent("IN-I05_invisible_sign", "невидимый знак внутри счёта", changed(sender_account="M\u200b"), "отказ", "счёт выглядит тем же, но схема исчезает"),
    silent("IN-I08_cyrillic", "кириллическая М вместо латинской", changed(sender_account="М"), "предупреждение", "не объединять, но предупредить"),
    silent("IN-I09_null_account", "счёт NULL", changed(receiver_account="NULL"), "отказ", "это пропуск, а не счёт: разные люди сольются в один узел"),
    silent("IN-I10_formula_id", "ID начинается со знака =", changed(transaction_id="=1+1"), "предупреждение", "формула сработает в Excel"),
    silent("IN-Y03_age_90000", "возраст 90 000 дней", changed(sender_account_age_days="90000"), "предупреждение", "246 лет: значение нужно считать неизвестным"),
]
IDS = [d.code for d in DEFECTS]


@pytest.mark.parametrize("defect", DEFECTS, ids=IDS)
def test_defect_is_present(defect):
    assert defect.now(), f"{defect.logic}: поведение изменилось, запись о дефекте нужно пересмотреть"


@pytest.mark.parametrize("defect", [pytest.param(d, marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"известный дефект: {d.logic}")) for d in DEFECTS], ids=IDS)
def test_required_behaviour(defect):
    assert defect.required(), defect.why
