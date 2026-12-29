"""M12: технические проверки, десять подделок, статусы, отношения. Ожидания — в m12_cases.py, записаны до кода."""
from dataclasses import asdict, fields, replace
from datetime import datetime

import pytest

import m12_cases as C
from m10_cases import B, hist
from m12_kit import Kit, forge, from_rows, noise, official, result
from official_file import official_bytes
from test_m01_validation import make
from test_m10_scenarios import table
from trace_aml import m12_evidence as m12
from trace_aml.contracts import Evidence
from trace_aml.evidence_checks import Checker, conflicts, set_problems
from trace_aml.evidence_links import Footprint, changes, compare, footprint, relate
from trace_aml.evidence_rules import decide, may_become


@pytest.fixture(scope="module")
def kit(): return official()


def pick(kit, what, slice_="as_of"):
    if what == "row": return next(e for e in kit.find(kind="source_row") if e.subject_id == C.LINK[0])
    metric, model, ops = ("linked_amount", "bounds", C.LINK) if what == "link" else ("return_share", "pro_rata", C.RING)
    used = {i for f in kit.builder.r.scenarios.by_id.values() for i in (*f.link_ids, *f.path_ids)}
    return next(e for e in kit.find(metric=metric, model=model, time_slice=slice_) if e.operations["step"] == ops and e.sources[0]["id"] in used)


# --- статусы
@pytest.mark.parametrize("results,status", C.STATUS, ids=str)
def test_status_table(results, status): assert decide(results) == status


@pytest.mark.parametrize("old", C.STATES)
@pytest.mark.parametrize("new", C.STATES)
def test_nine_transitions(old, new): assert may_become(old, new) == ((old, new) in C.ALLOWED)


def test_stale_is_not_a_technical_status():
    with pytest.raises(ValueError): may_become("verified", "stale")
    with pytest.raises(ValueError): decide(["pass", "ok"])


def test_everything_on_the_official_file_is_verified(kit):
    v = kit.verdicts(); assert {x["status"] for x in v.values()} == {"verified"} and all("не подтверждает" in x["reason"] for x in v.values())


# --- E. подделки
@pytest.mark.parametrize("name,what,change,code", C.FORGERIES, ids=[f[0] for f in C.FORGERIES])
def test_ten_forgeries(kit, name, what, change, code):
    e = pick(kit, what); more = (asdict(pick(kit, what, "retro")),) if change.__name__ == "_slice" else (); assert kit.checker.verify(e)["status"] == "verified"
    fake = forge(e, change, *more); v = kit.checker.verify(fake); assert result(v, "EC-01") == "pass" and result(v, code) == "fail" and v["status"] == "rejected", v["reason"]


@pytest.mark.parametrize("name,what,change,code", C.FORGERIES, ids=[f[0] for f in C.FORGERIES])
def test_careful_forgeries_with_recomputed_keys_are_rejected_too(kit, name, what, change, code):
    more = (asdict(pick(kit, what, "retro")),) if change.__name__ == "_slice" else (); e = pick(kit, what); fake = forge(e, change, *more, follow=True)
    if fake.content_hash != e.content_hash: assert kit.checker.verify(fake)["status"] == "rejected"             # подмена ключа повтора при пересчёте исчезает сама


def test_forged_number_is_caught_by_the_separate_formula(kit):
    e = next(e for e in kit.find(metric="linked_amount", model="fifo", time_slice="as_of") if e.operations["step"] == C.LINK); fake = forge(e, lambda d: d.update(value=e.value - 1, lower=e.value - 1, upper=e.value - 1))
    v = Checker(kit.builder, None, kit.raw).verify(fake); assert result(v, "V-03в") == "fail" and result(v, "V-03б") == "not_possible"


def _alien(kind):
    """Любое другое значение того же вида."""
    def change(d, name):
        v = d[name]
        d[name] = (not v if isinstance(v, bool) else v + 1 if isinstance(v, (int, float)) else ("f" * 64 if len(v) == 64 else v + "x") if isinstance(v, str) else (*v, v[0]) if isinstance(v, tuple) and v else ({"text": "x", "kind": "short_history", "effect": "x"},) if isinstance(v, tuple) else {**v, "x": ("T000001",)} if isinstance(v, dict) else "x")
    return change


@pytest.mark.parametrize("name", [f.name for f in fields(Evidence) if f.name not in ("evidence_id", "content_hash", "verification", "currency", "created_at", "reason_created")])
@pytest.mark.parametrize("what", ["link", "row"])
def test_any_single_change_is_rejected(kit, what, name):
    e = pick(kit, what); fake = forge(e, _alien(what), name); assert fake.content_hash != e.content_hash and kit.checker.verify(fake)["status"] == "rejected"


def test_changed_content_without_a_new_hash(kit):
    e = pick(kit, "ring"); v = kit.checker.verify(replace(e, value=.9)); assert result(v, "EC-01") == "fail" and v["status"] == "rejected"


def test_unknown_run_is_refused_and_known_other_run_waits(kit):
    e = forge(pick(kit, "link"), lambda d: d.update(run_id="run_" + "a" * 16)); assert kit.checker.verify(e)["status"] == "rejected"
    v = Checker(kit.builder, kit.replay, kit.raw, {e.run_id}).verify(e); assert v["status"] == "pending" and "другого запуска" in v["reason"]


# --- J. проверить нечем
def test_without_the_file_or_the_replay_the_record_waits(kit):
    e = pick(kit, "link"); v = Checker(kit.builder, None, None).verify(e); assert v["status"] == "pending" and result(v, "V-02") == result(v, "V-03б") == result(v, "V-03в") == "not_possible" and result(v, "V-03а") == "pass"


def test_a_crashed_check_is_not_a_success(kit, monkeypatch):
    monkeypatch.setitem(Checker.HOW, "V-05", lambda self, e: 1 / 0); v = kit.checker.verify(pick(kit, "link")); assert v["status"] == "pending" and result(v, "V-05") == "not_possible" and "ZeroDivisionError" in v["reason"]


def test_file_that_differs_from_the_run_is_noticed(kit):
    raw = kit.raw.replace(b"250000,", b"250001,") if b"250000," in kit.raw else kit.raw.replace(b"250000.0", b"250001.0"); assert raw != kit.raw
    assert result(Checker(kit.builder, kit.replay, raw).verify(pick(kit, "link")), "V-02") == "fail"


def test_any_difference_in_a_row_is_noticed_even_outside_amount_time_and_sides():
    rows = table([*hist("S"), (B, "x", "S", 500), (B + 1, "S", "y", 495)]); extra = [{**r, "sender_account": r["sender_account"]} for r in rows]; kit = Kit(make(*rows)); other = make(*[{**r, "amount": r["amount"] + "0" if "." in r["amount"] else r["amount"] + ".0"} for r in extra])
    e = next(e for e in kit.records.values() if e.kind == "calculation"); v = Checker(kit.builder, kit.replay, other).verify(e); assert result(v, "V-02") == "fail" and "хэш строки" in v["reason"]      # сумма та же, запись другая


def test_wrong_hash_with_a_right_id(kit):
    v = kit.checker.one("EC-01", replace(pick(kit, "ring"), content_hash="0" * 64)); assert v["result"] == "fail" and "content_hash" in v["text"]


def test_changed_scope_is_caught_by_selecting_again(kit):
    e = next(e for e in kit.find(metric="linked_amount", model="fifo") if e.scopes)
    for bad in (dict(count=1), dict(ids_hash="0" * 64), dict(rows_hash="0" * 64)): assert kit.checker.one("EC-06", forge(e, lambda d: d.update(scopes=(dict(d["scopes"][0], **bad),))))["result"] == "fail"


def test_minute_precision_uses_the_end_of_the_minute():
    lines = table([*hist("S"), (B, "x", "S", 500), (B + 1, "S", "y", 495)]); lines[-1]["timestamp"] = lines[-1]["timestamp"][:16]; kit = Kit(make(*lines)); v = kit.verdicts()
    assert not kit.set.errors and {x["status"] for x in v.values()} == {"verified"} and any(n["code"] == "TS-MINUTE" for e in kit.records.values() for n in e.data_quality)


def test_operation_after_the_cut_cannot_enter(kit):
    e = pick(kit, "link"); same = forge(e, lambda d: d.update(operations={**d["operations"], "history": ("T000367",)})); assert result(kit.checker.verify(same), "V-04") == "pass"
    late = forge(e, lambda d: d.update(operations={**d["operations"], "rival": ("T000381",)})); assert (result(kit.checker.verify(late), "V-04") == "fail") == (kit.builder.t["T000381"].ts_local > e.cut_ts)


# --- набор: EC-07, EC-09, EC-10
def test_set_problems(kit):
    a, b, *_ = kit.records.values(); assert set_problems(kit.records.values()) == []
    assert "EC-07" in set_problems([a, replace(b, evidence_id=a.evidence_id)])[0] and "EC-07" in set_problems([a, replace(a, evidence_id="evd_" + "0" * 16)])[0]
    link = lambda e, to: replace(e, sources=(dict(a.sources[0], evidence_id=to),)); assert "EC-09" in set_problems([link(a, b.evidence_id), link(b, a.evidence_id)])[0] and "EC-09" in set_problems([link(a, a.evidence_id)])[0]


def test_two_numbers_for_one_calculation(kit):
    e = pick(kit, "ring"); other = forge(e, lambda d: d.update(value=.4)); assert other.calc_id == e.calc_id
    assert list(conflicts([e, other], {e.content_hash})) == [other.evidence_id] and set(conflicts([e, other], set())) == {e.evidence_id, other.evidence_id} and conflicts([e, e], set()) == {}


# --- G. отношения
def two(a, b, same_family=False, history_a="", history_b="", source=False, account=False, broken=False, route=False, derived=False):
    s = frozenset({("C-02", "res_1", "")}) if source else frozenset(); r = "rte_1" if route else None; acc = frozenset({"X"}) if account else frozenset()
    return Footprint("e1", "c1", r, frozenset(a), frozenset(history_a), s, frozenset(), acc), Footprint("e2", "c2", r, frozenset(b), frozenset(history_b), s, frozenset({"e1"}) if derived else frozenset(), acc, not broken)


@pytest.mark.parametrize("name,case,want", C.RELATIONS, ids=[r[0] for r in C.RELATIONS])
def test_relations(name, case, want):
    a, b = two(**case); x, y = relate(a, b), relate(b, a); assert x.kind == y.kind == want and x.common == y.common == len(set(case["a"]) & set(case["b"])) and (x.first, x.second) == (y.second, y.first) and x.inner == y.inner
    if want == "nested": assert x.inner == "e1"
    if case.get("account"): assert x.shared_accounts == ("X",)


def test_family_is_not_part_of_a_relation(): assert not {"signal_family", "family"} & {f.name for f in fields(Footprint)}


def test_no_weights_or_independence_numbers():
    a, b = two("12", "23"); r = relate(a, b); assert not [f.name for f in fields(r) if isinstance(getattr(r, f.name), float)] and "независимость не проверялась" in relate(*two("12", "34")).text


def test_pairs_with_anything_in_common_are_never_called_unrelated(kit):
    select = lambda s: kit.builder.rows.select(m12.rule_of(s)); prints = {i: footprint(e, kit.records, select) for i, e in list(kit.records.items())[::9]}; seen = set()
    for i, a in prints.items():
        for j, b in prints.items():
            if i >= j: continue
            r = relate(a, b); seen.add(r.kind); assert relate(b, a).kind == r.kind
            if r.kind == "no_shared_source": assert not (a.steps & b.steps or a.sources & b.sources or a.ancestors & b.ancestors or a.history & b.history or (a.route_id and a.route_id == b.route_id))
    assert {"same_route", "partial", "shared_basis", "no_shared_source"} <= seen


def test_slices_models_and_both_bases_are_one_route_or_episode(kit):
    p = lambda e: footprint(e, kit.records); a, b = pick(kit, "ring"), pick(kit, "ring", "retro"); assert relate(p(a), p(b)).kind == "same_route"
    z = [next(e for e in kit.find(metric=m) if e.subject_id == C.Z_OPERATION) for m in ("amount_z", "amount_z_no_episode")]; assert relate(*map(p, z)).kind == "same_operations"
    fact = next(e for e in kit.find(metric="СЦ-1:unusual_amount") if e.operations["step"] == (C.Z_OPERATION,)); assert relate(p(fact), p(z[0])).kind == "derived"


# --- M. причины неактуальности
def test_each_change_has_its_own_code(kit):
    e = pick(kit, "link"); base = lambda **d: replace(e, **d)
    made = dict(dataset=base(dataset_id="ds_" + "1" * 16), row=base(dataset_id="ds_" + "1" * 16, rows_hash="1" * 64), code=base(code_hash="1" * 64), formula=base(formula_version="2.0"), params=base(params_hash="1" * 64), source=base(sources=(dict(e.sources[0], hash="1" * 64),)), cut=base(cut_ts="2026-11-30 00:00:00"), environment=base(environment_hash="1" * 64), value=base(upper=1))
    assert set(made) == set(C.CHANGES) and {k: set(changes(e, x)) for k, x in made.items()} == C.CHANGES and changes(e, e) == ()


def test_compare_names_gone_and_new(kit):
    a, b = pick(kit, "link"), pick(kit, "ring"); x = {(s.old, s.new): s.changes for s in compare([a], [b])}; assert x == {(a.evidence_id, None): ("gone",), (None, b.evidence_id): ()}


def test_slices_and_models_never_replace_each_other(kit):
    rows = list(kit.records.values()); pairs = compare(rows, rows); assert len(pairs) == len(rows) and all(s.old == s.new and not s.changes for s in pairs)
