"""M13 и M17: дело от очереди до решения и повторного открытия. Ожидания выведены из AI_INVESTIGATION_SPEC, разделы 5.3 и 8.2, и ручных расчётов; случаи вымышлены."""
import itertools
import sqlite3
from types import SimpleNamespace as NS

import pytest

from m10_cases import B, CASES, fan, hist, ring
from official_file import official_bytes
from test_m01_validation import make
from test_m10_scenarios import table
from trace_aml import analyze_bytes
from trace_aml.case_log import EMPTY, CaseError
from trace_aml.contracts import check
from trace_aml.hypotheses import assess, status_of
from trace_aml.m13_cases import OUTCOMES, STATUSES, TRANSITIONS, Actor, Cases, account_roles, balance_effect, queue, subject

ME, PC, BOT = Actor("human", "analyst-1"), Actor("system", "trace_aml"), Actor("ai", "helper")
TRANSIT = [*hist("M"), (B, "A", "M", 300), (B + 25 / 60, "M", "X", 294)]


def load(rows):
    raw = make(*table(rows)); r = analyze_bytes(raw, "f.csv"); assert r.accepted
    return r, raw


def start(c, rows, n=0):
    r, raw = load(rows); case = c.open(subject(r, r.scenarios.stories.items[n].story_id), ME, "первая в очереди")
    return r, raw, c.move(case.case_id, "in_review", ME, "беру в работу", assignee="analyst-1")


def study(c, rows, n=0):
    r, raw, case = start(c, rows, n); return r, raw, c.investigate(case.case_id, r, raw, ME, "проверить, мог ли счёт передать чужие деньги")


def hyp(case, kind): return next(h for h in case.hypotheses if h["type"] == kind)


@pytest.fixture
def c(tmp_path):
    with Cases(tmp_path) as x: yield x


# --- правило статуса гипотезы, 5.3: таблица целиком
def test_status_rule_is_the_table_from_the_specification():
    for s, x, d, g in itertools.product(range(4), range(4), (False, True), (False, True)):
        want = "rejected" if d or (s == 0 and x >= 1) else "supported" if s >= 2 and x == 0 and not g else "contested" if s >= 1 and x >= 2 else "plausible" if s >= 1 else "open"
        assert status_of(s, x, d, g)[0] == want
        assert status_of(s, x, d, g)[1] == (None if s == 0 else "low" if s == 1 else "medium")


def ev(role, family="FLOW", metric="СЦ-1:most_forwarded", code="СЦ-1", ops=("T1", "T2"), i=None, value=1, ok=True, countable=True):
    return dict(evidence_id=i or f"evd_{role}{family}{metric}{ops}", finding=f"{code}{ops}", code=code, role=role, family=family, metric=metric, countable=countable, value=value, value_status="ok" if role != "unknown" else "insufficient_data",
                valid=ok, statement="…", core=ops, notes=())


def kinds(items): return {h["type"]: h for h in assess("ep", items)}


def test_same_family_counts_once_and_context_never_supports_suspicion():
    h = kinds([ev("supports", metric="СЦ-1:most_forwarded"), ev("supports", metric="СЦ-1:quicker_than_usual"), ev("context", "CONTEXT", "СЦ-1:new_payee", countable=False)])
    assert h["H-TRANSIT"]["families_for"] == ("FLOW",) and h["H-TRANSIT"]["status"] == "plausible" and h["H-TRANSIT"]["confidence"] == "low"
    assert h["H-CONTRACT"]["status"] == "rejected"                 # этому получателю раньше не платили: повторов нет
    assert h["H-INSUFF"]["status"] == "plausible" and h["H-INSUFF"]["confidence"] is None


def test_two_families_still_not_supported_because_the_file_has_no_balance():
    h = kinds([ev("supports"), ev("supports", "AMOUNT", "СЦ-1:unusual_amount")])["H-TRANSIT"]
    assert (h["status"], h["confidence"], len(h["missing"]) > 0) == ("plausible", "medium", True)


def test_ordinary_explanation_goes_against_suspicion_and_for_the_ordinary_version():
    h = kinds([ev("supports"), dict(ev("contradicts", metric="СЦ-1:known_or_popular"), tie="regular")])
    assert len(h["H-TRANSIT"]["contradicting"]) == 1 and h["H-CONTRACT"]["status"] == "plausible"


def test_popular_receiver_is_not_a_regular_payment(c):
    """Получателю платят другие люди: похоже на продавца, но прежних отношений с этим счётом нет."""
    fans = [(k * 10, f"z{k}", "X", 9) for k in range(6)]; _, _, case = study(c, [*hist("M"), *fans, (B, "A", "M", 300), (B + 25 / 60, "M", "X", 294)])
    assert hyp(case, "H-BUSINESS")["status"] == "plausible" and hyp(case, "H-CONTRACT")["status"] == "rejected" and hyp(case, "H-TRANSIT")["contradicting"]


def test_earlier_payment_is_a_regular_relation(c):
    _, _, case = study(c, [*hist("M"), (50, "M", "X", 15), (B, "A", "M", 300), (B + 25 / 60, "M", "X", 294)])
    assert hyp(case, "H-CONTRACT")["status"] == "plausible" and hyp(case, "H-BUSINESS")["status"] == "open"


def test_unverified_evidence_is_not_counted():
    h = kinds([ev("supports", ok=False)]); assert h["H-TRANSIT"]["status"] == "open" and h["H-INSUFF"]["status"] == "supported"


def test_series_strengthens_a_version_only_when_operations_are_the_same():
    burst = lambda ops: ev("supports", "TEMPO", "СЦ-6:no_similar_days", "СЦ-6", ops)
    base = [ev("supports", "STRUCT", "СЦ-4:single_funding", "СЦ-4", ("T1", "T2", "T3", "T4"))]
    assert kinds([*base, burst(("T1", "T2", "T3"))])["H-STRUCT"]["families_for"] == ("STRUCT", "TEMPO")
    assert kinds([*base, burst(("T4", "T5", "T6"))])["H-STRUCT"]["families_for"] == ("STRUCT",)
    assert not {"H-TRANSIT", "H-RETURN", "H-COLLECT", "H-STRUCT"} & set(kinds([burst(("T1",))]))        # сама по себе серия версии не создаёт


def test_every_official_story_gets_an_ordinary_version_and_nothing_suspicious_is_supported(tmp_path):
    raw = official_bytes(); r = analyze_bytes(raw, "transactions.csv")
    with Cases(tmp_path) as c:
        found = c.collect(r, raw)
        for story in r.scenarios.stories.items:
            hs = assess(story.story_id, c.items(r, found, subject(r, story.story_id)["episodes"][0]))
            t = {h["type"]: h["status"] for h in hs}; assert {"H-BUSINESS", "H-INSUFF"} <= set(t)
            assert all(t.get(k) != "supported" for k in ("H-TRANSIT", "H-RETURN", "H-COLLECT", "H-STRUCT", "H-BUSINESS"))
            for h in hs: check("C-07", NS_to(h))


def NS_to(h):
    from trace_aml.contracts import Hypothesis
    return Hypothesis(**h)


# --- переходы, 8.2
def test_the_table_has_fourteen_moves(): assert len(TRANSITIONS) == 14 and len(STATUSES) == 8 and {k for pair in TRANSITIONS for k in pair} == set(STATUSES)


def test_every_other_move_is_refused_and_logged(c):
    seen = set()

    def refused(case, actor):
        for to in STATUSES:
            if (case.status, to) in TRANSITIONS: continue
            n = len(c.events()); 
            with pytest.raises(CaseError, match="нельзя"): c.move(case.case_id, to, actor, "проба")
            e = c.events(); assert len(e) == n + 1 and e[-1].action == "denied" and e[-1].before_hash == e[-1].after_hash and c.get(case.case_id) == case
            seen.add((case.status, to))
    r, raw = load(TRANSIT); case = c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "первая"); refused(case, ME); i = case.case_id
    case = c.move(i, "in_review", ME, "беру", assignee="analyst-1"); refused(case, ME)
    case = c.move(i, "evidence_gathering", ME, "начинаю", goal="проверить транзит", plan=["CH-01", "CH-04"]); refused(case, PC)
    c.gather(i, r, raw); case = c.move(i, "hypothesis_testing", PC, "собрано"); refused(case, PC)
    c.evaluate(i, r); case = c.move(i, "needs_more_data", PC, "нужен остаток"); refused(case, ME)
    case = c.move(i, "ready_for_review", ME, "данных не будет"); refused(case, ME)
    case = c.close(i, ME, "monitor", "остаток неизвестен", [case.evidence[0]["evidence_id"]], case.version); refused(case, ME)
    case = c.move(i, "reopened", ME, "пришёл документ", cause="document"); refused(case, ME)
    assert len(seen) == 64 - 14


def test_each_side_makes_only_its_own_moves(c):
    r, raw = load(TRANSIT); case = c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "первая")
    for who in (PC, BOT):
        with pytest.raises(CaseError, match="только человек"): c.move(case.case_id, "in_review", who, "сам", assignee="analyst-1")
    case = c.move(case.case_id, "in_review", ME, "беру", assignee="analyst-1"); case = c.move(case.case_id, "evidence_gathering", ME, "да", goal="цель", plan=["CH-01", "CH-05"])
    with pytest.raises(CaseError, match="только программа"): c.move(case.case_id, "hypothesis_testing", ME, "сам")
    with pytest.raises(CaseError, match="доказательств"): c.move(case.case_id, "hypothesis_testing", PC, "пусто")
    with pytest.raises(CaseError): c.comment(case.case_id, Actor("human", "ivan@mail.kz"), "личный адрес")


def test_conditions_of_the_moves(c):
    r, raw = load(TRANSIT); i = c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "первая").case_id
    with pytest.raises(CaseError, match="исполнитель"): c.move(i, "in_review", ME, "беру")
    with pytest.raises(CaseError, match="причин"): c.move(i, "in_review", ME, "  ", assignee="analyst-1")
    c.move(i, "in_review", ME, "беру", assignee="analyst-1")
    for bad in (dict(goal="", plan=["CH-01", "CH-04"]), dict(goal="цель", plan=["CH-01"]), dict(goal="цель", plan=["CH-04"]), dict(goal="цель", plan=["CH-01", "CH-77"])):
        with pytest.raises(CaseError): c.move(i, "evidence_gathering", ME, "да", **bad)
    with pytest.raises(CaseError, match="дубль"): c.move(i, "closed", ME, "просто так")
    assert c.move(i, "closed", ME, "то же дело заведено раньше", cause="duplicate").status == "closed"


# --- расследование
def test_investigation_stops_at_the_missing_balance_and_says_what_to_ask(c):
    r, raw, case = study(c, TRANSIT)
    assert case.status == "needs_more_data" and hyp(case, "H-TRANSIT")["status"] == "plausible" and hyp(case, "H-CONTRACT")["status"] == "rejected"
    q = next(x for x in case.requests if x["kind"] == "balance"); assert q["account_id"] == "M" and case.focus_accounts == ("M",)
    # до поступления счёт M отдал магазинам 9+…+14 = 69 тыс.; 294 тыс. можно оплатить своими, если перед поступлением было не меньше 294 тыс.
    assert q["threshold_minor"] == 294_000_00 and q["least_minor"] == 0
    assert "294 000 ₸" in q["question"] + q["why"]


@pytest.mark.parametrize("tenge, low, high", [(0, 294, 294), (100, 194, 294), (293, 1, 294), (294, 0, 294), (5000, 0, 294)])
def test_known_balance_changes_the_bounds(c, tenge, low, high):
    r, raw, case = study(c, TRANSIT); q = next(x for x in case.requests if x["kind"] == "balance")
    e = balance_effect(r, q, tenge * 1000_00); x, = e["links"]
    assert (x["lower_minor"], x["upper_minor"], e["status"]) == (low * 1000_00, high * 1000_00, "ok")


def reply(c, r, case, tenge):
    """Остатки по порядку вопросов, на остальные вопросы — «нет»."""
    left = iter(tenge)
    for q in case.requests: case = c.answer(case.case_id, r, q["request_id"], ME, "выписка", **(dict(minor=next(left) * 1000_00) if q["kind"] == "balance" else dict(text="нет")))
    return c.move(case.case_id, "evidence_gathering", ME, "ответы получены")


@pytest.mark.parametrize("m1, m2, low", [(0, 0, 294), (100, 0, 194), (0, 200, 94), (297, 0, 0)])
def test_answers_together_bound_the_whole_circle(c, m1, m2, low):
    """S → M1 300, M1 → M2 297, M2 → S 294 (тыс. ₸). Обязательно прошло по кругу: (297 − m1) + (294 − m2) − 297, но не меньше нуля."""
    r, raw, case = study(c, [*hist("S"), *ring()]); case = reply(c, r, case, (m1, m2)); case = c.investigate(case.case_id, r, raw, ME)
    x = next(p for p in case.joint["paths"] if p["kind"] == "return"); assert (x["lower_minor"], x["upper_minor"]) == (low * 1000_00, 294_000_00) and case.status == "ready_for_review"


def test_one_known_balance_does_not_bound_the_circle(c):
    r, raw, case = study(c, [*hist("S"), *ring()]); q = next(x for x in case.requests if x["kind"] == "balance"); case = c.answer(case.case_id, r, q["request_id"], ME, "выписка", minor=0)
    case = c.move(case.case_id, "evidence_gathering", ME, "ответ получен"); case = c.investigate(case.case_id, r, raw, ME)
    assert case.status == "needs_more_data" and case.joint["paths"] == [] and case.joint["unknown_accounts"] == ["M2"]


@pytest.mark.parametrize("second, status", [(6, "ready_for_review"), (50, "needs_more_data")])
def test_two_balances_of_one_account_must_agree(c, second, status):
    """Перед первым поступлением 0; дальше файл добавил 300 − 294 = 6 тыс. Другой остаток значит, что в файле не все операции."""
    r, raw = load([*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 200, "D", "M", 250), (B + 200.5, "M", "Y", 246)])
    i = c.open(subject(r, *(s.story_id for s in r.scenarios.stories.items if s.parts[0]["code"] == "СЦ-1")), ME, "один счёт дважды").case_id; c.move(i, "in_review", ME, "беру", assignee="analyst-1")
    case = reply(c, r, c.investigate(i, r, raw, ME, "цель"), (0, second)); case = c.investigate(i, r, raw, ME)
    assert case.status == status and (case.stop_reason == "STOP-E") == (status == "needs_more_data")


def test_checks_speak_about_the_accounts_of_the_case(c):
    _, _, case = study(c, TRANSIT); say = {k["code"]: k for k in case.checks}
    assert "M — 6" in say["CH-01"]["text"] and "M: посредник" in say["CH-07"]["text"] and say["CH-07"]["status"] == "answered" and "от 0 ₸ до 294 000 ₸" in say["CH-05"]["text"]


def test_answer_no_is_not_shown_as_a_statement(c):
    from trace_aml.case_text import card
    _, _, case = study(c, next(rows for (code, _, _), (rows, v) in CASES.items() if code == "СЦ-5" and v == "flag")); no = [x for x in case.evidence if x["unit"] == "flag" and x["value"] == 0]; assert no
    text = card(case); assert all(x["statement"] not in text.replace("нет: " + x["statement"], "") for x in no)


def test_balance_that_contradicts_the_file_stops_the_case(c):
    rows = [*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 30, "M", "Y", 100)]               # после 6 тыс. остатка счёт отдал ещё 100
    r, raw, case = study(c, rows); q = next(x for x in case.requests if x["kind"] == "balance"); assert q["least_minor"] == 94_000_00
    case = c.answer(case.case_id, r, q["request_id"], ME, "выписка", minor=50_000_00); assert case.answers[-1]["effect"]["status"] == "contradiction"
    case = c.move(case.case_id, "evidence_gathering", ME, "данные добавлены"); case = c.investigate(case.case_id, r, raw, ME)
    assert case.status == "needs_more_data" and case.stop_reason == "STOP-E"


def test_full_path_from_queue_to_reopening(c):
    r, raw, case = study(c, TRANSIT); i = case.case_id
    with pytest.raises(CaseError, match="данные"): c.move(i, "evidence_gathering", ME, "продолжаю")
    for q in case.requests: case = c.answer(i, r, q["request_id"], ME, "выписка банка, вымышленная", **(dict(minor=100_000_00) if q["kind"] == "balance" else dict(text="документа нет")))
    before = hyp(case, "H-TRANSIT")
    case = c.move(i, "evidence_gathering", ME, "ответы получены"); case = c.investigate(i, r, raw, ME)
    assert case.status == "ready_for_review" and case.stop_reason == "STOP-B"
    after = hyp(case, "H-TRANSIT"); assert after["status"] == before["status"] and after["version"] == before["version"] + 1      # слова аналитика не становятся доказательством
    good = [x["evidence_id"] for x in case.evidence if x["role"] == "supports"]
    for bad in (dict(outcome="преступление"), dict(reason=" "), dict(evidence_ids=[]), dict(evidence_ids=["evd_" + "0" * 16]), dict(seen=case.version - 1), dict(actor=PC), dict(actor=BOT)):
        with pytest.raises(CaseError): c.close(**{**dict(case_id=i, actor=ME, outcome="monitor", reason="один эпизод", evidence_ids=good, seen=case.version), **bad})
    done = c.close(i, ME, "monitor", "один эпизод, получатель новый", good, case.version); assert done.status == "closed" and done.decisions[-1]["seen_version"] == case.version
    with pytest.raises(CaseError): c.comment(i, ME, "поздняя правка")
    with pytest.raises(CaseError, match="причин"): c.move(i, "reopened", ME, "просто так")
    again = c.move(i, "reopened", ME, "новая цепочка", cause="new_operations"); assert again.decisions == done.decisions
    assert c.move(i, "in_review", ME, "беру снова", assignee="analyst-2").status == "in_review"


def test_same_operations_are_not_opened_twice(c):
    r, raw, case = start(c, TRANSIT)
    with pytest.raises(CaseError, match=case.case_id): c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "ещё раз")


def test_unusual_series_alone_gives_no_suspicious_version(c):
    rows = next(rows for (code, _, _), (rows, v) in CASES.items() if code == "СЦ-6" and v == "strong"); r, _ = load(rows)
    n = next(k for k, s in enumerate(r.scenarios.stories.items) if s.parts[0]["code"] == "СЦ-6"); _, _, case = study(c, rows, n)
    assert {h["type"] for h in case.hypotheses} == {"H-BUSINESS", "H-CONTRACT", "H-INSUFF"} and hyp(case, "H-INSUFF")["status"] == "supported"


# --- счета и связи дел
def test_roles_of_accounts_in_a_story():
    r, _ = load([*hist("S"), *ring()]); s = r.scenarios.stories.items[0]; x = {a["account_id"]: a for a in account_roles(r.dataset, s.transaction_ids)}
    assert (x["S"]["role"], x["M1"]["role"], x["M2"]["role"]) == ("отправитель, который позже сам получил перевод", "посредник", "посредник")
    assert (x["M1"]["received_minor"], x["M1"]["sent_minor"]) == (300_000_00, 297_000_00)
    assert subject(r, s.story_id)["focus_accounts"] == ["S"]
    r, _ = load([(B, "A", "M", 300), (B, "M", "X", 294)]); assert {a["account_id"]: a["role"] for a in account_roles(r.dataset, ("T00000", "T00001"))}["M"] == "получал и отправлял, порядок неизвестен"


def test_queue_shows_repeated_role_of_the_same_account():
    r, _ = load([*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294), (B + 200, "D", "M", 250), (B + 200.5, "M", "Y", 246)])
    mine = [x for x in queue(r) if x["focus_accounts"] == ["M"]]; assert sorted(x["title"] for x in mine) == ["быстрая пересылка", "быстрая пересылка", "общий посредник"]
    assert all(set(x["same_focus"]) == {y["story_id"] for y in mine} - {x["story_id"]} for x in mine)


# --- журнал M17
def test_case_is_restored_from_the_journal_alone(c, tmp_path):
    _, _, case = study(c, TRANSIT); c.log.db.execute("vacuum")
    with Cases(tmp_path) as other: assert other.get(case.case_id) == case and other.problems() == []
    assert c.log.head()[0] == len(c.events()) and c.events()[0].prev_hash == EMPTY


@pytest.mark.parametrize("change", ["update event set reason='другая' where n=2", "update event set payload=replace(payload,'analyst-1','analyst-2') where n=2", "delete from event where n=3",
                                    "update event set actor_id='кто-то' where n=1", "update event set after_hash=before_hash where n=4"])
def test_any_change_of_the_journal_is_found(c, tmp_path, change):
    study(c, TRANSIT); db = sqlite3.connect(c.log.path)
    with pytest.raises(sqlite3.DatabaseError, match="только дополняется"): db.execute(change)
    for name, in db.execute("select name from sqlite_master where type='trigger'").fetchall(): db.execute(f"drop trigger {name}")
    db.execute(change); db.commit(); db.close()
    with Cases(tmp_path) as other:
        assert other.problems()
        with pytest.raises(CaseError, match="[Жж]урнал"): other.comment(other.log.ids()[0], ME, "после порчи")


def test_cut_tail_is_found_only_with_a_saved_mark(c, tmp_path):
    study(c, TRANSIT); mark = c.log.head(); db = sqlite3.connect(c.log.path)
    for name, in db.execute("select name from sqlite_master where type='trigger'").fetchall(): db.execute(f"drop trigger {name}")
    db.execute("delete from event where n=(select max(n) from event)"); db.commit(); db.close()
    with Cases(tmp_path) as other: assert other.problems() == [] and other.problems(mark)


# --- что изменилось после решения
def test_case_asks_for_attention_when_new_operations_repeat_the_scheme(c):
    r, raw, case = study(c, TRANSIT); i = case.case_id; case = c.move(i, "ready_for_review", ME, "данных не будет"); c.close(i, ME, "monitor", "один эпизод", [case.evidence[0]["evidence_id"]], case.version)
    assert c.attention(r) == []
    later, raw2 = load([*TRANSIT, (B + 200, "D", "M", 250), (B + 200.5, "M", "Y", 246)]); found = c.attention(later)
    assert [x["case_id"] for x in found] == [i] and any("нов" in t for t in found[0]["reasons"]) and c.get(i).status == "closed"       # программа предлагает, открывает человек


def test_case_notices_that_its_evidence_is_no_longer_current(c):
    r, raw, case = study(c, TRANSIT); raw2 = make(*table(TRANSIT)); r2 = analyze_bytes(raw2, "f.csv", {"M10": {"forward_share": .7}}); c.collect(r2, raw2)
    with c.evidence_store() as s: s.make_current(r2.run_id, "другой порог")
    x, = c.attention(); assert x["case_id"] == case.case_id and any("не относ" in t for t in x["reasons"])
    with pytest.raises(CaseError, match="текущ"): c.require_current(r)


def test_row_order_does_not_change_the_answer(tmp_path):
    out = []
    for k, rows in enumerate((TRANSIT, TRANSIT[::-1])):
        ids = {(*map(str, t),): n for n, t in enumerate(TRANSIT)}; src = [{**x} for x in table(TRANSIT)]; src = src if not k else src[::-1]; raw = make(*src); r = analyze_bytes(raw, "f.csv")
        with Cases(tmp_path / str(k)) as c:
            case = c.open(subject(r, r.scenarios.stories.items[0].story_id), ME, "первая"); c.move(case.case_id, "in_review", ME, "беру", assignee="analyst-1"); case = c.investigate(case.case_id, r, raw, ME, "цель")
        out.append(([(h["type"], h["status"], h["families_for"]) for h in case.hypotheses], [(q["kind"], q.get("threshold_minor")) for q in case.requests], case.transaction_ids))
    assert out[0] == out[1]


def test_commands_lead_from_queue_to_decision(tmp_path, capsys):
    from trace_aml.__main__ import main
    f = tmp_path / "f.csv"; f.write_bytes(make(*table(TRANSIT))); go = lambda *a: (main(["case", "--folder", str(tmp_path / "дела"), *a]), capsys.readouterr())
    code, x = go("list"); assert code == 2 and "нет" in x.err and not (tmp_path / "дела").exists()
    story = next(w for w in go("queue", "--file", str(f))[1].out.split() if w.startswith("sty_")); case = next(w for w in go("open", "--file", str(f), "--story", story, "--reason", "первая")[1].out.split() if w.startswith("case_"))
    assert go("take", case, "--reason", "беру")[0] == 0 and "ЧТО ЗАПРОСИТЬ" in go("investigate", case, "--file", str(f), "--goal", "цель")[1].out
    text = go("no-data", case, "--reason", "выписки не будет")[1].out; seen = text.split("Версия дела ")[1].split(".")[0]; proof = text.split("за: ")[1].split("[")[1].split("]")[0]
    assert go("close", case, "--outcome", "monitor", "--reason", "рано", "--evidence", proof, "--seen", "1")[0] == 2
    code, x = go("close", case, "--outcome", "monitor", "--reason", "один эпизод", "--evidence", proof, "--seen", seen); assert code == 0 and "наблюдать" in x.out
    assert "ОТКАЗ" in go("history", case)[1].out and go("verify")[0] == 0
