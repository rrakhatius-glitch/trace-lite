"""Исправления M10 1.3.0: пересылка частями, сила СЦ-1, первый эпизод повторяющейся истории, популярный получатель серии.

Сценарии написал автор правил: это проверка поведения, а не независимая проверка качества. Большой набор — benchmark/m10_fix."""
import json
import random

import pytest

from m10_cases import B, hist, one
from test_m10_scenarios import body, found, go, table, verdict
from trace_aml.evidence_rules import FACTS

IN = (B, "A", "M", 700)


def parts(n, amount, gap=2.0, start=5): return [IN, *[(B + start + gap * k, "M", f"X{k}", amount) for k in range(n)]]


def test_scenarios_were_locked_before_the_fix_and_are_unchanged():
    from benchmark.m10_fix.__main__ import problems
    assert problems() == []


def test_saved_results_repeat():
    """Записанный прогон новых сценариев совпадает с тем, что M10 отвечает сейчас."""
    from benchmark.m10_fix.__main__ import HOME, answer, judge
    labels = json.loads((HOME / "labels.json").read_text(encoding="utf-8")); now = [judge(x, answer((HOME / "input" / f"{x['id']}.csv").read_bytes())) for x in labels]
    assert now == json.loads((HOME / "results" / "after_1.3.0.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("rows, want", [
    (parts(5, 120, 3), "flag"),                                   # 86 % за 17 часов: край окна
    (parts(5, 120, 3, 7), "silent"),                           # те же части за 19 часов
    (parts(4, 125, 1), "silent"),                                 # ушёл 71 %: для одного платежа это тоже не пересылка
    ([(B, "A", "M", 49), (B + 1, "M", "X", 24), (B + 2, "M", "Y", 24)], "silent"),                                  # ниже наименьшей суммы
    ([(B, "A", "M", 300), (B + 1, "M", "A", 140), (B + 2, "M", "X", 145)], "silent"),                               # половина вернулась отправителю
    ([*[(B + k, f"p{k}", "M", 100) for k in range(3)], (B + 4, "M", "X", 294)], "silent"),                          # три плательщика — это СЦ-3
])
def test_parcels_borders(rows, want): assert verdict([*hist("M"), *rows], "СЦ-1") == want


@pytest.mark.parametrize("series", [one([98, 97, 96, 99], to="Q"), [(B + k, "A", f"r{k}", 98 - k) for k in range(4)]])
def test_series_under_a_threshold_is_not_told_twice(series):
    """Поступление и серию под порогом уже описывает СЦ-4 или СЦ-5: СЦ-1 ту же историю второй раз не заводит."""
    r = go([*hist("A"), (B - 2, "Z", "A", 400), *series]); codes = {f.code for f in r.scenarios.findings if f.verdict in ("strong", "flag")}
    assert codes & {"СЦ-4", "СЦ-5"} and "СЦ-1" not in codes


def test_parcels_do_not_depend_on_row_order_or_on_the_future():
    rows = table([*hist("M"), *parts(3, 220, 1, 1), *[(B + 100 + k, "M", f"later{k}", 11) for k in range(5)]]); view = lambda r: (sorted(map(body, r.scenarios.moment)), sorted(map(body, r.scenarios.findings)))
    whole = go(rows); assert view(whole) == view(go(random.Random(3).sample(rows, len(rows))))
    early = lambda r: sorted(body(f) for f in r.scenarios.moment if f.code == "СЦ-1")
    assert early(whole) and early(whole) == early(go(rows[:-5]))


def test_form_itself_is_not_counted_as_supporting_fact():
    """Единственное поступление переслано: «ушло почти всё» верно, но это та же форма другими словами."""
    f = found(go([*hist("M"), (B, "A", "M", 300), (B + .4, "M", "X", 294)]), "СЦ-1")[0]; x = {k["code"]: k for k in f.facts}
    assert f.verdict == "flag" and x["most_forwarded"]["state"] == "yes" and not x["most_forwarded"]["counted"] and x["most_forwarded"]["kind"] == "context" and not x["new_payee"]["counted"]
    assert "повторяет саму пересылку" in x["most_forwarded"]["text"] and ("СЦ-1", "most_forwarded") in FACTS


def test_merge_says_why_it_cannot_be_strong():
    f = found(go([*hist("M"), (B, "A1", "M", 150), (B + 1, "A2", "M", 160), (B + 2, "M", "X", 304)]), "СЦ-1")[0]
    assert f.verdict == "flag" and any("усиленной отметки у такой формы не бывает" in t for t in f.limitations)


def test_later_repeat_explains_only_the_whole_file():
    """На момент первой операции будущего не видно: там исход прежний."""
    first = [(130, "A", "M", 300), (130.5, "M", "X", 294)]; r = go([*hist("M"), *first, *[(t + 336, *x) for t, *x in first]])
    a, b = found(r, "СЦ-1"); early = min(found(r, "СЦ-1", "moment"), key=lambda f: f.time_from)
    assert (a.verdict, b.verdict, early.verdict) == ("ordinary", "ordinary", "flag") and not early.ordinary
    assert any("на момент самих операций этого видно не было" in o["text"] for x in (a, b) for o in x.ordinary)


def test_popular_receiver_needs_payers_outside_the_threshold():
    shop = [(20 + 30 * k, f"c{k}", "Q", 20 + k) for k in range(5)]; near = [(20 + 30 * k, f"c{k}", "Q", 48.5) for k in range(5)]; series = [(B - 4, "Z", "A", 260), *one([48, 48.5, 49, 49.5, 49.9])]
    assert verdict([*hist("A"), *series, *shop], "СЦ-5") == "ordinary" and verdict([*hist("A"), *series, *near], "СЦ-5") == "strong" and verdict([*hist("A"), *series, *shop[:4]], "СЦ-5") == "strong"


def test_evidence_of_new_forms_passes_m12():
    """M12 не менялся: доказательства новых форм собираются без сбоев и ни одно не отклонено проверкой."""
    from m12_kit import from_rows
    for rows in (parts(3, 220, 1, 1), [(B, "A1", "M", 150), (B + 1, "A2", "M", 160), (B + 2, "M", "X", 304)]):
        k = from_rows(tuple([*hist("M"), *rows])); assert [e for e in k.records.values() if e.claim_type == "hypothesis" and e.formula_id == "СЦ-1"]
        assert not [a for a in k.set.absent if a.status == "error"] and not [(k.records[i].metric, c) for i, v in k.verdicts().items() for c in v["checks"] if c["result"] == "fail"]
