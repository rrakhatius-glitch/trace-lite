"""M10: находка «на момент» не зависит от будущих операций. Случаи и ожидания записаны до исправления отбора СЦ-2 и СЦ-9.

Примеры получены сжатием случайных файлов, на которых прежний отбор ошибался. Срез по всему файлу исправление менять не должно: колонка retro — исходы прежней версии."""
import random

import pytest

from m12_kit import noise, run
from test_m01_validation import make
from test_m10_scenarios import body, table
from trace_aml.m02_normalization import span

# имя: (сценарий, последний прошлый момент, прошлое, будущее, находки «на момент» по прошлому, те, что добавляет будущее, исходы по всему файлу)
# строка: (номер, время, отправитель, получатель, сумма); находка: (исход, момент, номера операций)
CASES = {
    "СЦ-2: поздний расход посредника не отменяет кольцо": ("СЦ-2", "2026-11-22 01:57:00",
        [(7, "2026-11-19 15:04:00", "a1", "a4", 250000), (11, "2026-11-21 08:10:00", "a4", "a2", 700000), (17, "2026-11-21 16:24:00", "a4", "a3", 490000), (18, "2026-11-21 16:25:00", "a3", "a5", 500000), (24, "2026-11-22 01:54:00", "a5", "a1", 500000)],
        [(28, "2026-11-22 01:58:00", "a2", "a5", 490000)], [("flag", "2026-11-22 01:54:00", {7, 17, 18, 24})], [], []),
    "СЦ-2: кольцо видно до того, как его подтвердил весь файл": ("СЦ-2", "2026-11-20 19:41:00",
        [(13, "2026-11-20 09:53:00", "a4", "a5", 250000), (17, "2026-11-20 11:01:00", "a5", "a3", 500000), (22, "2026-11-20 11:02:00", "a3", "a1", 250000), (27, "2026-11-20 19:05:00", "a3", "a0", 250000), (29, "2026-11-20 19:16:00", "a0", "a4", 500000), (30, "2026-11-20 19:26:00", "a5", "a0", 472000)],
        [(39, "2026-11-21 15:11:00", "a1", "a4", 406000)], [("flag", "2026-11-20 19:16:00", {13, 17, 27, 29})], [], ["flag"]),
    "СЦ-9: порядок был неизвестен, ясные маршруты появились позже": ("СЦ-9", "2026-11-25 07:25:00",
        [(41, "2026-11-23 20:31:00", "a0", "a4", 490000), (46, "2026-11-24 19:07:00", "a4", "a5", 490000), (61, "2026-11-25 07:25:00", "a2", "a4", 99000), (62, "2026-11-25 07:25:00", "a4", "a0", 99000)],
        [(74, "2026-11-25 17:57:00", "a1", "a4", 99000), (84, "2026-11-26 09:37:00", "a4", "a0", 98000)], [("refused", "2026-11-25 07:25:00", {41, 46, 61, 62})], [("flag", "2026-11-26 09:37:00", {41, 46, 74, 84})], ["flag"]),
    "СЦ-9: позже нашлось и обычное объяснение": ("СЦ-9", "2026-11-23 13:33:00",
        [(3, "2026-11-18 16:19:00", "a2", "a0", 99000), (7, "2026-11-18 16:32:00", "a0", "a1", 98000), (25, "2026-11-23 13:21:00", "a0", "a2", 500000), (26, "2026-11-23 13:21:00", "a1", "a0", 500000)],
        [(50, "2026-11-26 15:36:00", "a3", "a0", 99000), (54, "2026-11-26 15:44:00", "a0", "a2", 99000)], [("refused", "2026-11-23 13:21:00", {3, 7, 25, 26})], [("ordinary", "2026-11-26 15:44:00", {3, 7, 50, 54})], ["ordinary"])}
NAMES = list(CASES)


def lines(rows): return [dict(transaction_id=f"T{n:05d}", timestamp=t, sender_account=a, receiver_account=b, amount=f"{x}.00") for n, t, a, b, x in rows]
def scan(rows): return run(make(*rows)).scenarios
def early(s, until): return sorted(body(x) for x in s.moment if x.cut_ts <= until)
def seen(rows, code): return [(x.verdict, x.cut_ts, {int(i["txn_id"][1:]) for i in x.steps}) for x in scan(rows).moment if x.code == code]


@pytest.mark.parametrize("name", NAMES)
def test_finding_exists_as_soon_as_the_past_shows_it(name):
    code, _, past, _, want, _, _ = CASES[name]; assert seen(lines(past), code) == want


@pytest.mark.parametrize("name", NAMES)
def test_added_future_operation_changes_nothing_in_the_past(name):
    code, until, past, future, want, more, _ = CASES[name]; base = scan(lines(past)); assert seen(lines(past + future), code) == want + more
    assert early(scan(lines(past + future)), until) == early(base, until)
    accounts = sorted({x for r in past for x in r[2:4]})
    for n, (a, b) in enumerate([(accounts[0], accounts[1]), (accounts[1], accounts[0]), (accounts[-1], accounts[0]), ("new", accounts[1]), (accounts[1], "new")]):
        assert early(scan(lines(past + [(900 + n, "2026-11-26 20:00:00", a, b, 450000)])), until) == early(base, until), (a, b)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("amount", [1, 60000, 99000, 250000, 9_000_000])
def test_amount_of_a_future_operation_changes_nothing_in_the_past(name, amount):
    _, until, past, future, _, _, _ = CASES[name]; assert early(scan(lines(past + [(*r[:4], amount) for r in future])), until) == early(scan(lines(past)), until)


@pytest.mark.parametrize("name", NAMES)
def test_removing_the_future_step_by_step_changes_nothing_in_the_past(name):
    _, until, past, future, _, _, _ = CASES[name]; whole = early(scan(lines(past + future)), until); assert whole
    for n in range(len(future)): assert early(scan(lines(past + future[:n])), until) == whole == early(scan(lines(past + future[:n] + future[n + 1:])), until)


@pytest.mark.parametrize("name", NAMES)
def test_row_order_does_not_matter(name):
    _, _, past, future, _, _, _ = CASES[name]; rows = lines(past + future); both = lambda s: (sorted(map(body, s.moment)), sorted(map(body, s.findings))); want = both(scan(rows))
    for seed in range(5): assert both(scan(random.Random(seed).sample(rows, len(rows)))) == want


@pytest.mark.parametrize("name", NAMES)
def test_whole_file_result_is_the_one_of_the_previous_version(name):
    code, _, past, future, _, _, retro = CASES[name]; assert [x.verdict for x in scan(lines(past + future)).findings if x.code == code] == retro


def test_whole_file_may_disagree_with_the_moment():
    """Кольцо было видно на момент, а по всему файлу его уже нет: оба ответа верны, каждый о своём."""
    code, _, past, future, want, _, _ = CASES[NAMES[0]]; s = scan(lines(past + future)); assert want and [x.verdict for x in s.moment if x.code == code] == ["flag"] and not [x for x in s.findings if x.code == code]


# --- одновременность
def test_operations_of_one_second_are_all_known_at_that_moment():
    """Операция той же секунды — не будущее: она входит в срез, но порядок с ней неизвестен."""
    code, until, past, *_ = CASES[NAMES[2]]; f = next(x for x in scan(lines(past)).moment if x.code == code); assert f.verdict == "refused" and set(f.completed_by) == {"T00061", "T00062"} and "одно время" in f.verdict_reason


def test_return_in_the_second_of_the_previous_step_is_not_a_circle():
    code, _, past, *_ = CASES[NAMES[0]]; same = [r if r[0] != 18 else (18, "2026-11-22 01:54:00", *r[2:]) for r in past]; assert not seen(lines(same), code)


def test_clear_routes_first_mean_no_refusal():
    """Ясные маршруты сложились раньше неясных: отказа рядом с ними нет."""
    _, _, past, future, *_ = CASES[NAMES[2]]; rows = [*past[:2], (74, "2026-11-24 21:00:00", "a1", "a4", 99000), (84, "2026-11-24 22:00:00", "a4", "a0", 98000), *past[2:]]
    assert [v for v, *_ in seen(lines(rows), "СЦ-9")] == ["flag"]


def test_minute_record_is_known_only_when_the_minute_ends():
    """Расход записан без секунд: до конца минуты он ещё не завершён, и маршрут с ним раньше не появляется."""
    past = lines([(41, "2026-11-23 20:31:00", "a0", "a4", 490000), (46, "2026-11-24 19:07:00", "a4", "a5", 490000), (61, "2026-11-25 07:20:00", "a2", "a4", 99000), (62, "2026-11-25 07:25:00", "a4", "a0", 99000)]); past[-1]["timestamp"] = "2026-11-25 07:25"
    r = run(make(*past)); f = next(x for x in r.scenarios.moment if x.code == "СЦ-9"); assert f.completed_by == ("T00062",) and f.cut_ts == r.dataset.by_id["T00062"].ts_local
    at_that_moment = lambda *more: next(x for x in scan([*past, *lines(more)]).moment if x.code == "СЦ-9")
    assert body(at_that_moment((90, "2026-11-25 07:26:00", "a1", "a4", 99000), (91, "2026-11-25 07:26:30", "a4", "a5", 99000))) == body(f)
    inside = at_that_moment((90, "2026-11-25 07:25:30", "a1", "a4", 99000)); assert inside.steps == f.steps and inside.numbers["forwarded_share"] < f.numbers["forwarded_share"]      # эта операция закончилась в ту же минуту: она уже известна


def test_unfinished_minute_record_does_not_replace_a_known_income():
    """К 10:00:05 известно поступление 65. Запись 66 «10:00» закончится только через минуту: занять его место в прошлом она не может."""
    rows = lines([(61, "2026-11-20 10:00:00", "a", "M", 490000), (62, "2026-11-20 11:00:00", "M", "w", 490000), (63, "2026-11-22 09:00:00", "b", "M", 200000), (64, "2026-11-22 09:00:00", "M", "w", 200000),
                  (65, "2026-11-22 09:30:00", "a", "M", 99000), (67, "2026-11-22 10:00:05", "M", "x", 98000), (66, "2026-11-22 10:00:00", "a", "M", 99000)])
    want = [("refused", "2026-11-22 10:00:05", {61, 62, 63, 64, 65, 67})]; assert seen(rows[:-1], "СЦ-9") == want
    rows[-1]["timestamp"] = "2026-11-22 10:00"; assert seen(rows, "СЦ-9") == want


# --- свойство на плотных случайных файлах: все девять сценариев, несколько моментов
@pytest.mark.parametrize("seed", range(200, 240))
def test_random_moment_equals_the_file_that_ends_there(seed):
    """Каждая третья серия — с записями без секунд. Обрезка идёт по концу операции: незавершённое ещё не известно."""
    rows = table(list(noise(seed)))
    if seed % 3 == 0:
        for r in rows[::4]: r["timestamp"] = r["timestamp"][:16]
    r = run(make(*rows)); at = {i: span(t)[1] for i, t in r.dataset.by_id.items()}; end = lambda x: max(at[i] for i in x.completed_by); cuts = sorted({end(x) for x in r.scenarios.moment})
    for cut in cuts[len(cuts) // 4::max(1, len(cuts) // 3)]:
        part = scan([x for x in rows if at[x["transaction_id"]] <= cut]); assert sorted(map(body, part.moment)) == sorted(body(x) for x in r.scenarios.moment if end(x) <= cut)
