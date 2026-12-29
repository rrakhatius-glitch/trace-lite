"""M14: какой вопрос задать следующим. Ожидания выведены вручную из таблицы статусов (AI, 5.3) и границ F-FR-02; случаи вымышлены."""
import dataclasses
import random
import shutil
from pathlib import Path

import pytest

from m10_cases import B, CASES, fan, hist
from official_file import official_bytes
from test_m01_validation import make
from test_m10_scenarios import table
from test_m13_cases import ME, TRANSIT, load
from trace_aml import analyze_bytes
from trace_aml.hypotheses import OF_SCENARIO
from trace_aml.m13_cases import Cases, subject
from trace_aml.m14_orchestrator import Orchestrator, _View

NO_PAST = [(B, "A", "M", 300), (B + 1, "M", "X", 294)]
CHAIN = [(B, "A", "M1", 300), (B + 1, "M1", "M2", 294), (B + 2, "M2", "M3", 288.1), (B + 3, "M3", "X", 282.4)]


@pytest.fixture
def c(tmp_path):
    with Cases(tmp_path) as x: yield x


def begin(c, rows, stories=1):
    r, raw = load(rows); i = c.open(subject(r, *(s.story_id for s in r.scenarios.stories.items[:stories])), ME, "первая").case_id
    c.move(i, "in_review", ME, "беру", assignee="analyst-1"); o = Orchestrator(c); return o, r, raw, o.investigate(i, r, raw, ME, "цель")


def useful(a): return [q["kind"] for q in a["ranking"]]
def by(a, kind): return next(q for q in a["ranking"] if q["kind"] == kind)
def after(q, answer, kind): return next(e["after"] for x in q["outcomes"] if x["answer"] == answer for e in x["effects"] if e["type"] == kind)
def say(o, r, case, q, **kw): return o.answer(case.case_id, r, q["request_id"], ME, "вымышленный ответ", **kw)


def test_without_history_the_earlier_relation_is_asked_first(c):
    """Обычную версию ещё никто не проверял: один вопрос либо отклоняет регулярный платёж, либо даёт довод против транзита."""
    o, r, raw, case = begin(c, NO_PAST); a = o.advice(case.case_id); q = a["ranking"][0]
    assert q["kind"] == "relation" and a["choice"] == "clear" and "M" in q["question"] and "X" in q["question"]
    assert after(q, "нет", "H-CONTRACT")["status"] == "rejected" and after(q, "да", "H-CONTRACT")["status"] == "plausible" and after(q, "да", "H-TRANSIT")["against"] == ["FLOW"]
    assert case.status == "needs_more_data"


def test_balance_and_document_are_not_forced_into_one_scale(c):
    """Остаток полезен при любом ответе, но версию сам не отклоняет; документ может отклонить, но его отсутствие ни о чём не говорит."""
    o, r, raw, case = begin(c, TRANSIT); a = o.advice(case.case_id); q = a["ranking"][0]
    assert useful(a) == ["balance", "document"] and a["choice"] == "by_convention" and a["rivals"] == [a["ranking"][1]["request_id"]]
    assert q["any_answer_helps"] and not a["ranking"][1]["any_answer_helps"] and after(a["ranking"][1], "да", "H-TRANSIT")["status"] == "rejected"
    assert not any(isinstance(v, float) for v in q.values()) and "score" not in q


def test_missing_document_supports_nothing(c):
    o, r, raw, case = begin(c, TRANSIT); before = [(h["type"], h["status"], h["families_for"]) for h in case.hypotheses]; q = by(o.advice(case.case_id), "document"); assert next(x for x in q["outcomes"] if x["answer"] == "нет")["effects"] == []
    base = o.advice(case.case_id)["picture"]; case = say(o, r, case, q, found=False); a = o.advice(case.case_id)
    assert a["picture"] == base and useful(a) == ["balance"] and [(h["type"], h["status"], h["families_for"]) for h in case.hypotheses] == before


def test_found_document_ends_the_line_but_only_conditionally(c):
    o, r, raw, case = begin(c, TRANSIT); case = say(o, r, case, by(o.advice(case.case_id), "document"), found=True); a = o.advice(case.case_id)
    assert a["ranking"] == [] and a["stop"]["code"] in ("STOP-A", "STOP-B")
    assert next(h for h in case.hypotheses if h["type"] == "H-TRANSIT")["status"] == "plausible"                          # запись дела не меняется: документ никто не проверял
    assert next(p for p in a["picture"] if p["type"] == "H-TRANSIT")["status"] == "rejected" and a["conditional"]
    done = o.proceed(case.case_id, r, raw, ME); assert done.status == "ready_for_review" and not done.decisions


def test_one_broken_link_makes_the_rest_of_the_chain_needless(c):
    """Цепочка держится, только если держится каждое звено."""
    o, r, raw, case = begin(c, CHAIN); a = o.advice(case.case_id); balances = [q for q in a["ranking"] if q["kind"] == "balance"]; assert len(balances) == 3
    case = say(o, r, case, balances[0], minor=balances[0]["threshold_minor"]); a = o.advice(case.case_id)
    assert "balance" not in useful(a) and sum(x["kind"] == "balance" for x in a["set_aside"]) == 2


def test_unbroken_link_keeps_the_rest_of_the_chain(c):
    o, r, raw, case = begin(c, CHAIN); q = by(o.advice(case.case_id), "balance"); case = say(o, r, case, q, minor=0); assert useful(o.advice(case.case_id)).count("balance") == 2


def test_among_equal_balances_the_smallest_missing_sum_goes_first(c):
    """M3 должен иметь своих денег меньше всех (282,4 тыс.), чтобы цепочка перестала быть обязательной."""
    o, r, raw, case = begin(c, CHAIN); a = o.advice(case.case_id); assert [q["account_id"] for q in a["ranking"] if q["kind"] == "balance"] == ["M3", "M2", "M1"]


def test_same_argument_is_not_expected_twice(c):
    """«Платил и раньше» и «хватало своих денег» — доводы одного семейства: второй уже не ослабит версию, только уточнит сумму."""
    # с M10 1.3.0 пересылка сама себя не подтверждает, поэтому у счёта есть прошлое: раньше деньги лежали 200 часов. Пересылка в файле одна
    o, r, raw, case = begin(c, [(B - 300, "Z", "M", 200), (B - 100, "M", "Y", 190), *NO_PAST]); f, = r.scenarios.findings; assert [x["code"] for x in f.facts if x["counted"]] == ["quicker_than_usual"]
    a = o.advice(case.case_id); assert by(a, "balance")["consequence"] == "argument"
    case = say(o, r, case, a["ranking"][0], found=True); assert by(o.advice(case.case_id), "balance")["consequence"] == "amount"


def test_form_alone_is_not_an_argument_for_the_version(c):
    """Одна пересылка без прошлого доводов «за» не имеет: первый же довод «против» меняет статус версии, и дальше спрашивать не о чем."""
    o, r, raw, case = begin(c, NO_PAST); assert next(h for h in case.hypotheses if h["type"] == "H-TRANSIT")["families_for"] == []
    a = o.advice(case.case_id); assert by(a, "balance")["consequence"] == "status"; case = say(o, r, case, a["ranking"][0], found=True); a = o.advice(case.case_id)
    assert useful(a) == [] and next(p for p in a["picture"] if p["type"] == "H-TRANSIT")["status"] == "rejected"


def test_unclear_text_is_neither_yes_nor_no_and_is_not_asked_again(c):
    o, r, raw, case = begin(c, TRANSIT); q = by(o.advice(case.case_id), "document"); base = o.advice(case.case_id)["picture"]; case = say(o, r, case, q, text="нетипичная бумага"); a = o.advice(case.case_id)
    assert "document" not in useful(a) and a["picture"] == base and [x["result"] for x in a["done"]] == ["unclear"]


# --- противоречия и изменения
def test_answer_below_the_possible_minimum_goes_first_until_it_is_corrected(c):
    o, r, raw, case = begin(c, [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 30, "M", "Y", 100)]); q = by(o.advice(case.case_id), "balance")
    case = say(o, r, case, q, minor=50_000_00); a = o.advice(case.case_id); assert a["ranking"][0]["kind"] == "contradiction" and a["ranking"][0]["request_id"] == q["request_id"] and a["choice"] == "blocking"
    assert o.proceed(case.case_id, r, raw, ME).stop_reason == "STOP-E"
    case = say(o, r, case, q, minor=100_000_00); a = o.advice(case.case_id); assert "contradiction" not in useful(a) and q["request_id"] not in [x["request_id"] for x in a["ranking"]]


def test_two_answers_that_disagree_are_both_named(c):
    rows = [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 200, "D", "M", 250), (B + 200.5, "M", "Y", 246)]; r, raw = load(rows)
    i = c.open(subject(r, *(s.story_id for s in r.scenarios.stories.items if s.parts[0]["code"] == "СЦ-1")), ME, "вместе").case_id; c.move(i, "in_review", ME, "беру", assignee="analyst-1"); o = Orchestrator(c); case = o.investigate(i, r, raw, ME, "цель")
    qs = [q for q in case.requests if q["kind"] == "balance"]; case = say(o, r, case, qs[0], minor=0); case = say(o, r, case, qs[1], minor=50_000_00); a = o.advice(i)
    assert a["ranking"][0]["kind"] == "contradiction" and all(q["request_id"] in a["ranking"][0]["about"] for q in qs)
    case = say(o, r, case, qs[1], minor=qs[1]["threshold_minor"] + 100_000_00); assert next(p for p in o.advice(i)["picture"] if p["type"] == "H-TRANSIT")["against"] == []         # спорный ответ не становится доводом
    case = say(o, r, case, qs[1], minor=6_000_00); assert "contradiction" not in useful(o.advice(i))


def test_outdated_evidence_goes_before_any_question(c):
    o, r, raw, case = begin(c, TRANSIT); r2 = analyze_bytes(raw, "f.csv", {"M10": {"forward_share": .7}}); c.collect(r2, raw)
    with c.evidence_store() as s: s.make_current(r2.run_id, "другой порог")
    a = o.advice(case.case_id); assert a["ranking"][0]["kind"] == "recollect" and a["choice"] == "blocking"


def test_lost_story_is_a_lack_of_data_not_a_result(c):
    """Файл заменили, истории в нём нет: доказательств нет, дело ждёт данных, а версии не считаются опровергнутыми."""
    o, r, raw, case = begin(c, TRANSIT); r2, raw2 = load([*hist("M"), (B, "A", "M", 30), (B + 1, "M", "X", 5)]); q = by(o.advice(case.case_id), "balance"); say(o, r, case, q, minor=0)
    case = o.proceed(case.case_id, r2, raw2, ME); a = o.advice(case.case_id); assert (case.status, case.stop_reason, case.evidence) == ("needs_more_data", "STOP-E", ()) and a["ranking"] == [] and a["stop"]["code"] == "STOP-E" and a["picture"] == []


# --- форма пути денег
COLLECT = next(rows for (code, _, _), (rows, v) in CASES.items() if code == "СЦ-3" and v in ("flag", "strong"))


def test_collector_is_asked_once_about_the_whole_withdrawal(c):
    """Вывод мог обойтись без собранных денег, только если своих хватало на весь вывод, а не на долю одного плательщика."""
    o, r, raw, case = begin(c, COLLECT); q, = [q for q in case.requests if q["kind"] == "balance"]; f = next(f for f in r.scenarios.findings if f.code == "СЦ-3"); out = {s["txn_id"]: s["amount_minor"] for s in f.steps if s["from"] == q["account_id"]}
    assert q["threshold_minor"] == sum(out.values()) and len(q["groups"][0]["in_txns"]) > 2
    half = say(o, r, case, q, minor=q["threshold_minor"] // 2); effect, = half.answers[-1]["effect"]["links"]; assert effect["lower_minor"] == q["threshold_minor"] - q["threshold_minor"] // 2
    assert "H-COLLECT" in [p["type"] for p in o.advice(case.case_id)["picture"] if not p["against"]]


def test_one_rich_intermediary_does_not_refute_parallel_routes(c):
    """Веер через нескольких посредников: свои деньги у одного не объясняют остальных."""
    o, r, raw, case = begin(c, fan(5)); qs = [q for q in case.requests if q["kind"] == "balance"]; assert len(qs) == 5
    view = lambda k: _View(case, {q["request_id"]: q["threshold_minor"] for q in qs[:k]}); core = max((v for v in view(0).amounts.values()), key=lambda v: len(v[2]))[2]
    assert view(1)._finding(set(core))[0] and view(4)._finding(set(core))[0] and not view(5)._finding(set(core))[0]


WIDE = [*((B + .1 * k, "S", f"m{k}", 260 + 20 * k) for k in range(3)), *((B + .7 + .05 * k, f"m{k}", "T", (260 + 20 * k) * .97) for k in range(3))]


def test_version_with_several_routes_is_weakened_only_when_all_of_them_fall(c):
    o, r, raw, case = begin(c, WIDE); qs = [q for q in case.requests if q["kind"] == "balance"]; assert len(qs) == 3; against = lambda: next(p for p in o.advice(case.case_id)["picture"] if p["type"] == "H-TRANSIT")["against"]
    for n, q in enumerate(qs, 1): case = say(o, r, case, q, minor=q["threshold_minor"]); assert against() == (["FLOW"] if n == 3 else []), n


def test_one_new_acquaintance_does_not_refute_regular_payments_of_the_others(c):
    """Регулярный платёж отклоняется, только когда «раньше не платили» сказано обо всех парах; «неясно» — не «нет»."""
    o, r, raw, case = begin(c, WIDE); qs = [q for q in case.requests if q["kind"] == "relation"]; assert len(qs) > 1; status = lambda: next(p for p in o.advice(case.case_id)["picture"] if p["type"] == "H-CONTRACT")["status"]
    for q in qs[:-1]: case = say(o, r, case, q, found=False); assert status() == "open"
    last = next(q for q in o.advice(case.case_id)["ranking"] if q["request_id"] == qs[-1]["request_id"]); assert after(last, "нет", "H-CONTRACT")["status"] == "rejected"
    say(o, r, case, qs[-1], text="не всем"); assert status() == "open"


def test_document_about_one_scenario_does_not_close_a_version_that_stands_on_two(c):
    o, r, raw, case = begin(c, WIDE); docs = [q for q in case.requests if q["kind"] == "document"]; codes = {x for q in docs for x in q["codes"] if OF_SCENARIO.get(x) == "H-TRANSIT"}; assert len(codes) == 2
    status = lambda: next(p for p in o.advice(case.case_id)["picture"] if p["type"] == "H-TRANSIT"); first, second = [q for q in docs if set(q["codes"]) & codes]
    case = say(o, r, case, first, found=True); assert status()["status"] == "plausible" and "DOC" in status()["against"]; say(o, r, case, second, found=True); assert status()["status"] == "rejected"


def test_unusual_series_is_explained_by_a_document_without_a_suspicious_version(c):
    o, r, raw, case = begin(c, next(rows for (code, _, _), (rows, v) in CASES.items() if code == "СЦ-6" and v in ("flag", "strong"))); q = by(o.advice(case.case_id), "document"); assert after(q, "да", "СЦ-6")["status"] == "explained" and next(x for x in q["outcomes"] if x["answer"] == "нет")["effects"] == []


def test_order_of_questions_does_not_depend_on_their_place_in_the_case(c):
    o, r, raw, case = begin(c, CHAIN); a = o.advice(case.case_id); turned = dataclasses.replace(case, requests=case.requests[::-1], evidence=case.evidence[::-1]); assert [q["request_id"] for q in o.advice(case.case_id, turned)["ranking"]] == [q["request_id"] for q in a["ranking"]]


# --- журнал и дело
def test_advice_is_an_event_and_is_not_repeated_without_a_reason(c):
    o, r, raw, case = begin(c, TRANSIT); n = len(c.events()); a = o.advice(case.case_id); assert len(c.events()) == n and o.advice(case.case_id) == a
    assert [e.action for e in c.events()].count("advise") == 1; say(o, r, case, by(a, "document"), found=False); assert [e.action for e in c.events()][-2:] == ["answer", "advise"] and c.problems() == []
    with Cases(c.folder) as again: assert Orchestrator(again).advice(case.case_id) == o.advice(case.case_id)


def test_orchestrator_never_decides(c):
    o, r, raw, case = begin(c, TRANSIT); case = c.move(case.case_id, "ready_for_review", ME, "данных не будет"); a = o.advice(case.case_id); assert a["ranking"] and c.get(case.case_id).status == "ready_for_review"
    case = c.get(case.case_id); c.close(case.case_id, ME, "monitor", "решил человек", [case.evidence[0]["evidence_id"]], case.version); a = o.advice(case.case_id); assert a["ranking"] == [] and a["stop"]["code"] == "closed"
    assert {e.actor_type for e in c.events() if e.action == "advise"} == {"system"}


def test_journal_of_the_previous_version_is_still_valid(tmp_path):
    shutil.copy(Path(__file__).parent / "fixtures/cases_m13_1.0.db", tmp_path / "cases.db")
    with Cases(tmp_path) as c:
        case, = c.list(); assert c.problems() == [] and case.status == "closed"; assert c.move(case.case_id, "reopened", ME, "проверка", cause="complaint").status == "reopened"
        assert Orchestrator(c).advice(case.case_id)["stop"]["code"] == "step"


# --- свойство: следуя советам с любыми ответами, расследование всегда заканчивается и не повторяется
@pytest.mark.parametrize("part", range(4))
def test_every_official_story_reaches_an_end(tmp_path, part):
    raw = official_bytes(); r = analyze_bytes(raw, "transactions.csv"); g = random.Random(part)
    with Cases(tmp_path) as c:
        found = c.collect(r, raw); c.collect = lambda *a: found
        for s in r.scenarios.stories.items[part::4]:
            i = c.open(subject(r, s.story_id), ME, "первая").case_id; c.move(i, "in_review", ME, "беру", assignee="analyst-1"); o = Orchestrator(c); case = o.investigate(i, r, raw, ME, "цель"); asked = []
            status = {h["hypothesis_id"]: h["status"] for h in case.hypotheses}
            while (a := o.advice(i))["ranking"]:
                q = a["ranking"][0]; assert q["request_id"] not in asked and q["outcomes"] and q["remains"]; asked.append(q["request_id"])
                case = say(o, r, case, q, **(dict(minor=g.choice([q["least_minor"], q["threshold_minor"], (q["least_minor"] + q["threshold_minor"]) // 2])) if q["kind"] == "balance" else dict(found=g.random() < .5)))
            assert asked and a["stop"]["code"] in ("STOP-A", "STOP-B"); case = o.proceed(i, r, raw, ME); assert case.status == "ready_for_review" and {h["hypothesis_id"]: h["status"] for h in case.hypotheses} == status
        assert c.problems() == []


def test_card_answers_the_seven_questions(c):
    from trace_aml.advice_text import advice
    o, r, raw, case = begin(c, TRANSIT); text = advice(o.advice(case.case_id)); at = -1
    for title in ("СЛЕДУЮЩИЙ ШАГ", "Почему сейчас", "Какие версии затрагивает", "Что уже известно", "Что нужно", "Останется неизвестным", "Обычные объяснения", "ДРУГИЕ ПОЛЕЗНЫЕ ВОПРОСЫ"): n = text.index(title); assert n > at; at = n
    assert "%" not in text.split("Что уже известно")[0] and "договорённост" in text and not any(w in text.lower() for w in ("преступ", "мошен", "виновн", "доказано"))


def test_commands_show_the_step_and_update_it_after_the_answer(tmp_path, capsys):
    from trace_aml.__main__ import main
    f = tmp_path / "f.csv"; f.write_bytes(make(*table(NO_PAST))); go = lambda *a: (main(["case", "--folder", str(tmp_path / "дела"), *a]), capsys.readouterr().out)
    story = next(w for w in go("queue", "--file", str(f))[1].split() if w.startswith("sty_")); case = next(w for w in go("open", "--file", str(f), "--story", story, "--reason", "первая")[1].split() if w.startswith("case_"))
    go("take", case, "--reason", "беру"); assert "предложение программы: Платил ли счёт M" in go("investigate", case, "--file", str(f), "--goal", "цель")[1]
    first = go("next", case)[1].split("req_")[1].split()[0]; code, text = go("answer", case, "--request", "req_" + first, "--no", "--reason", "вымышленная справка"); assert code == 0 and "req_" + first not in text.split("ДАЛЬШЕ")[1]
    code, text = go("next", case); assert code == 0 and "H-CONTRACT" in text.split("ЕСЛИ ОТВЕТЫ ВЕРНЫ")[1] and "отклонена" in text and "УЖЕ СПРОШЕНО" in text


def test_question_about_the_amount_alone_waits_for_questions_that_can_change_a_version(c):
    o, r, raw, case = begin(c, WIDE); level = [q["consequence"] for q in o.advice(case.case_id)["ranking"]]; assert level[0] == "status" and "amount" in level and "status" not in level[level.index("amount"):]
