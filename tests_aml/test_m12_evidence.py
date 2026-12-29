"""M12: контракт C-06, сборка записей, маршруты, модели и четыре исхода расчёта. Ожидания — в m12_cases.py, записаны до кода."""
import json
import os
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

import m12_cases as C
from m10_cases import B, CASES, collect, hist, ring
from m12_kit import Kit, from_rows, noise, official, run
from official_file import ROOT, official_bytes
from test_m01_validation import make
from test_m10_scenarios import body, table
from trace_aml import m12_evidence as m12
from trace_aml.evidence_rules import role_of
from trace_aml.contracts import C06, CONTRACTS, ContractError, Evidence, check, plain


@pytest.fixture(scope="module")
def kit(): return official()


@pytest.fixture(scope="module")
def fact(kit): return next(e for e in kit.find(metric="СЦ-1:unusual_amount", time_slice="as_of") if e.operations["step"] == (C.Z_OPERATION,))


# --- A. контракт
def test_contract_is_2_0_and_describes_every_field():
    c = CONTRACTS["C-06"]; assert (c.version, c.model, c.status) == ("2.0-draft", Evidence, "реализован") and set(c.fields) == set(Evidence.__dataclass_fields__)


@pytest.mark.parametrize("name", [n for n, s in C06.items() if s.required])
def test_every_required_field_is_enforced(fact, name):
    with pytest.raises(ContractError, match=name): check("C-06", replace(fact, **{name: None}))


@pytest.mark.parametrize("name", [n for n, s in C06.items() if not s.required and n not in ("value", "lower", "upper", "raw", "document_id", "confidence", "confidence_scope", "confidence_basis", "cut_ts", "route_id")])
def test_a_calculation_needs_its_whole_origin(fact, name):
    with pytest.raises(ContractError): check("C-06", replace(fact, **{name: None}))


@pytest.mark.parametrize("change", [
    dict(value=5, lower=0, upper=1), dict(lower=0), dict(time_slice="retro"), dict(cut_ts=None), dict(document_id="d1"), dict(raw={}), dict(route_id=None), dict(sources=()), dict(value=None), dict(value_status="not_computed"), dict(value_status="error"),
    dict(value_status="insufficient_data"), dict(value_status="insufficient_data", value=None), dict(model="bounds", uncertainty=()), dict(signal_family="CONTEXT"), dict(claim_type="hypothesis"), dict(claim_type="unknown"), dict(statement="x" * 501),
    dict(confidence="low"), dict(confidence="low", confidence_scope="probability", confidence_basis="x"), dict(verification=dict(status="stale", scope="calculation", checks=(), checked_at=None, reason="x")), dict(operations={"стадия": ("T1",)}),
    dict(unit="KZT_minor", value=.5), dict(siblings=(dict(name="fifo", status="not_computed", reason=""),)), dict(currency=dict(status="stale", changes=(), successor_id=None, reason="x"))], ids=str)
def test_contradictory_records_are_refused(fact, change):
    with pytest.raises(ContractError): check("C-06", replace(fact, **change))


def test_confidence_is_optional_for_every_kind_and_is_never_a_probability(kit, fact):
    row = kit.find(kind="source_row")[0]; strip = dict.fromkeys(("calc_id", "metric", "unit", "value_status", "model", "time_slice", "cut_ts", "run_id", "module_id", "formula_id", "formula_version", "algo_version", "code_hash", "params_hash", "environment_hash", "method_hash", "rows_hash", "input_hash", "value", "raw"))
    note = replace(row, kind="analyst_note", **strip); document = replace(row, kind="document", **{**strip, "document_id": "doc_1"})
    for e in (fact, row, note, document): assert check("C-06", e).confidence is None
    assert {e.confidence_scope for e in kit.records.values() if e.confidence} == {"link_compatibility"} and not any("вероятност" in e.statement and "не вероятност" not in e.statement for e in kit.records.values())


# --- I. ACC0144: четыре результата одного маршрута
@pytest.mark.parametrize("slice_", ["as_of", "retro"])
def test_one_link_keeps_bounds_fifo_lifo_and_pro_rata(kit, slice_):
    rows = {e.model: e for e in kit.find(metric="linked_amount", time_slice=slice_) if e.operations["step"] == C.LINK and e.sources[0]["type"] == "C-04.link"}
    assert (rows["bounds"].lower, rows["bounds"].upper, rows["bounds"].value) == (*C.LINK_VALUES["bounds"], None)
    assert {m: rows[m].value for m in ("fifo", "lifo", "pro_rata")} == {m: C.LINK_VALUES[m] for m in ("fifo", "lifo", "pro_rata")}
    assert len({e.route_id for e in rows.values()}) == 1 and len({e.calc_id for e in rows.values()}) == 4 == len({e.evidence_id for e in rows.values()})
    for m, e in rows.items(): assert {"opening_balance", "fungible_money"} <= {u["kind"] for u in e.uncertainty} and not e.countable and {x["name"] for x in e.siblings} == {"bounds", "fifo", "lifo", "pro_rata", "compatibility"} - {m}


# --- F. T000755: один маршрут, два среза
def test_ring_share_is_kept_for_both_slices(kit):
    rows = {(e.time_slice, e.model): e for e in kit.find(metric="return_share") if e.operations["step"] == C.RING and e.sources[0]["id"] in {i for f in kit.set.run and kit.builder.r.scenarios.by_id.values() for i in f.path_ids}}
    assert set(rows) == {(s, m) for s in ("as_of", "retro") for m in ("bounds", "pro_rata")}
    for s, share in C.RING_SHARE.items(): assert rows[s, "pro_rata"].value == pytest.approx(share, abs=1e-6) and rows[s, "bounds"].upper == pytest.approx(C.RING_UPPER) and rows[s, "bounds"].lower == 0
    assert len({e.route_id for e in rows.values()}) == 1 and len({e.calc_id for e in rows.values()}) == 4 and rows["as_of", "pro_rata"].cut_ts == C.RING_CUT and rows["retro", "pro_rata"].cut_ts is None
    assert len({e.claim_key for e in rows.values()}) == 4                          # срез и модель — разные вопросы, друг друга они не заменяют


def test_models_m09_did_not_compute_are_listed_and_not_invented(kit):
    ring_ids = {e.sources[0]["id"] for e in kit.find(metric="return_share") if e.operations["step"] == C.RING}
    assert not [e for e in kit.records.values() if e.model in C.NOT_COMPUTED and e.sources[0]["id"] in ring_ids]
    gone = {(a.metric, a.model) for a in kit.set.absent if a.source_id in ring_ids and a.status == "not_computed"}
    assert gone == {(m, k) for m in ("linked_amount", "return_share") for k in C.NOT_COMPUTED} | {("linked_amount", "pro_rata")} and all(a.reason for a in kit.set.absent)
    e = next(e for e in kit.find(metric="return_share", model="pro_rata") if e.operations["step"] == C.RING); assert {x["name"] for x in e.siblings if x["status"] == "not_computed"} >= {"return_share:fifo", "return_share:lifo"}


# --- C. происхождение
def test_unusual_amount_leads_to_the_three_earlier_payments(kit, fact):
    assert fact.operations["history"] == C.Z_HISTORY and [s["id"][:4] for s in fact.sources] == ["scn_", "res_", "res_"]
    for s, name in zip(fact.sources[1:], ("amount_z", "amount_z_no_episode")):
        z = kit.records[s["evidence_id"]]; assert z.metric == name and z.value == pytest.approx(C.Z_VALUE, abs=.005) and z.operations == {"step": (C.Z_OPERATION,), "history": C.Z_HISTORY} and z.uncertainty[0]["kind"] == "base_choice" and [x["name"] for x in z.siblings] == [{"amount_z": "amount_z_no_episode", "amount_z_no_episode": "amount_z"}[name]]


def test_every_finding_reaches_the_rows_of_the_file(kit):
    s = kit.set; rows = {e.subject_id: e for e in kit.find(kind="source_row")}; seen = 0
    for f in kit.builder.r.scenarios.by_id.values():
        claim = next(e for e in s.records.values() if e.claim_type == "hypothesis" and e.sources[0]["id"] == f.finding_id); got = s.of_claim(claim.evidence_id); seen += 1
        assert set(claim.operations["step"]) <= set(rows) and len([e for r, e in got if (e.metric or "").startswith(f.code)]) == len(f.facts) + len(f.ordinary) + 3 * (f.code == "СЦ-3" and "fr2_seconds" in f.numbers)
        assert claim.alternatives == f.alternatives and claim.origin_key == f.origin_key and not claim.countable and claim.value == (None if f.verdict == "refused" else sum(x["counted"] for x in f.facts))
    assert seen == 52 and all(rows[i].raw == dict(kit.builder.t[i].raw) for i in rows) and not s.errors


def test_long_history_is_shown_in_part_and_named_in_full():
    rows = [*((B - 600 + k, "S", f"q{k % 7}", 10) for k in range(500)), (B, "x", "S", 500), (B + 1, "S", "y", 495)]
    kit = from_rows(tuple(rows)); e = next(e for e in kit.records.values() if e.metric == "amount_z" and e.subject_id == "T00501"); s = e.scopes[0]
    assert s["count"] == 500 and len(s["shown"]) == 200 == len(e.operations["history"]) and s["ids_hash"] == m12.hash_json(sorted(f"T{k:05d}" for k in range(500))) and kit.checker.verify(e)["status"] == "verified"


def test_one_finding_in_two_slices_is_two_records_of_one_origin(kit):
    """M10 1.3.0: 50 → 52 находки и 1067 → 1138 записей дала одна пересылка частями в двух срезах. Повторов нет, засчитываемых доводов она не добавила."""
    ops = ("T000803", "T000804", "T000805", "T000806"); two = [e for e in kit.find(claim_type="hypothesis", formula_id="СЦ-1") if e.operations["step"] == ops]
    assert {e.time_slice for e in two} == {"as_of", "retro"} and len(two) == 2 and len({e.origin_key for e in two}) == 1 and len({e.claim_key for e in two}) == 2
    assert not [e for x in two for r, e in kit.set.of_claim(x.evidence_id) if e.countable]
    main = m12.Builder(kit.builder.r).main(); n = len(main.records); every = main.records.values(); assert len({e.content_hash for e in every}) == len({(e.claim_key, e.cut_ts) for e in every}) == n
    assert len(main.main().records) == n                         # повторная сборка новых записей не создаёт


def test_history_shown_in_a_record_is_what_its_rule_selects(kit):
    rows = [e for e in kit.records.values() if e.module_id == "M05" and e.operations.get("history") and len(e.scopes) == 1 and e.scopes[0]["count"] < 200]; assert len(rows) > 50
    for e in rows: assert set(e.operations["history"]) <= set(e.scopes[0]["shown"]), e.metric


def test_recent_payments_left_out_of_the_base_are_counted():
    rows = [*hist("S"), (B - 2, "S", "z1", 7), (B - 1, "S", "z2", 8), (B, "x", "S", 500), (B + 1, "S", "y", 495)]
    e = next(e for e in from_rows(tuple(rows)).find(metric="amount_z_no_episode", time_slice="as_of") if e.subject_id == f"T{len(rows) - 1:05d}")
    assert e.scopes[0]["excluded"] == (dict(reason="recent_12h", count=2),) and len(e.operations["history"]) == len(hist("S"))


# --- H. за, против, неизвестно
def test_roles_follow_the_closed_table(kit):
    seen = set()
    for f in kit.builder.r.scenarios.by_id.values():
        claim = next(e for e in kit.records.values() if e.claim_type == "hypothesis" and e.sources[0]["id"] == f.finding_id); role = {(e.sources[0]["part"]): (r.role, e) for r, e in kit.set.of_claim(claim.evidence_id) if e.sources[0]["type"] == "C-02.scenario"}
        for n, x in enumerate(f.facts):
            want = C.ROLES[x["kind"], x["state"]]; got, e = role[f"facts:{n}"]; seen.add((x["kind"], x["state"])); assert got == want and e.countable == (want == "supports") and e.value == {"yes": 1, "no": 0, "unknown": None}[x["state"]] and (e.value_status == "ok") == (x["state"] != "unknown")
        for n, _ in enumerate(f.ordinary): assert role[f"ordinary:{n}"][0] == "contradicts"
    assert seen <= set(C.ROLES) and all(role_of(*k) == v for k, v in C.ROLES.items())       # («context», «no») в официальном файле не встречается
    allowed = {"supports": 0, "contradicts": 0}
    for r in kit.set.roles: allowed[r.role] = allowed.get(r.role, 0) + 1
    assert allowed["supports"] == sum(f["state"] == "yes" and f["kind"] == "fact" for x in kit.builder.r.scenarios.by_id.values() for f in x.facts)


def test_unknown_code_is_an_error_and_other_findings_survive(monkeypatch):
    from trace_aml import evidence_rules
    monkeypatch.delitem(evidence_rules.FACTS, ("СЦ-1", "new_payee")); b = m12.Builder(run(official_bytes())).main(); s = b.set()
    assert s.errors and all(x.status == "error" and "KeyError" in x.reason for x in s.errors) and any(e.formula_id == "СЦ-3" for e in s.records.values())
    lost = {x.source_id for x in s.errors}; assert not [e for e in s.records.values() if e.claim_type == "hypothesis" and e.sources[0]["id"] in lost]        # половины находки не остаётся
    assert all({r.claim_id, r.evidence_id} <= set(s.records) for r in s.roles)


def test_v9_score_is_only_context(kit):
    rows = kit.find(metric="score_v9"); assert len(rows) == 4 and all(not e.countable and e.signal_family == "CONTEXT" and "не вероятность" in e.limitations[0] for e in rows) and not {r.evidence_id for r in kit.set.roles} & {e.evidence_id for e in rows}


def test_quality_notes_change_neither_role_nor_countable():
    rows = [*hist("S"), (B, "x", "S", 500), (B + 1, "S", "y", 495)]; twin = (*rows, (B + 1 + 5 / 3600, "S", "y", 495)); a, b = from_rows(tuple(rows)), from_rows(twin)
    noted = [e for e in b.records.values() if e.data_quality]; assert noted and {n["code"] for e in noted for n in e.data_quality} == {"F-DQ-03"}
    roles = lambda k: {(r.role, k.records[r.evidence_id].metric) for r in k.set.roles if (k.records[r.evidence_id].metric or "").startswith("СЦ-1")}
    assert ("supports", "СЦ-1:unusual_amount") in roles(a) & roles(b)
    for r in b.builder.r.quality.results: assert all(not e.countable for e in b.builder.request(r.result_id))


# --- четыре исхода
def test_four_outcomes_are_different():
    rows = (*hist("S"), (B, "x", "S", 500), (B, "S", "y", 495)); kit = from_rows(rows); i = f"T{len(rows) - 1:05d}"; got = kit.builder.request(i)
    e = next(e for e in got if e.sources[0]["type"] == "C-04.undetermined"); assert e.value_status == "insufficient_data" and e.value is e.lower is e.upper is None and "порядок" in e.missing[0] and e.claim_type == "unknown" and not e.countable
    assert next(e for e in got if e.metric == "amount_z").value_status == "ok"
    assert {a.status for a in official().set.absent} == {"not_computed"} and not [e for e in official().records.values() if e.value_status not in (None, "ok", "insufficient_data", "not_applicable")]


def test_refused_finding_keeps_the_refusal():
    kit = from_rows((*hist("S"), (B, "x", "S", 500), (B, "S", "y", 495))); e = next(e for e in kit.find(claim_type="hypothesis")); assert e.value_status == "insufficient_data" and e.value is None and "в одно время" in e.missing[0]


def test_fr2_characteristics_stay_three_and_context(kit):
    for f in kit.find(claim_type="hypothesis", formula_id="СЦ-3"):
        rows = [e for r, e in kit.set.of_claim(f.evidence_id) if "_seconds" in (e.metric or "")]; assert {e.metric for e in rows} == {f"СЦ-3:set_{k}_seconds" for k in ("full", "sync", "weighted")} and all(e.signal_family == "CONTEXT" and e.uncertainty[0]["kind"] == "timing_choice" and len(e.siblings) == 2 for e in rows)


# --- D. ID не зависят от случая
def test_evidence_does_not_change_the_run():
    r = run(official_bytes()); before = m12.hash_json(r.data()); m12.collect(r, ("T000380", "ACC0144")); assert m12.hash_json(r.data()) == before == r.passport["result_hash"]


def test_two_processes_give_the_same_ids(kit):
    code = "from trace_aml import analyze_file; from trace_aml.m12_evidence import collect; import hashlib; s=collect(analyze_file('data/transactions.csv')); print(hashlib.sha256(''.join(sorted(s.records)).encode()).hexdigest(), len(s.records))"
    jobs = [subprocess.Popen([sys.executable, "-B", "-c", code], cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONUTF8": "1"}, stdout=subprocess.PIPE, text=True) for seed in ("1", "2")]
    a, b = (j.communicate()[0] for j in jobs); assert a == b and a.split()[1] == "1138"


def test_order_of_collection_does_not_matter():
    r = run(official_bytes()); a, b = m12.Builder(r), m12.Builder(r); names = [*r.scenarios.by_id]
    for n in names: a.request(n)
    for n in reversed(names): b.request(n)
    assert list(a.set().records) == list(b.set().records) and a.set().roles == b.set().roles


def test_route_calculation_and_record_are_three_levels(kit):
    other = Kit(official_bytes(), {"M10": {"quick_hold": .3}}); pick = lambda k: next(e for e in k.find(metric="linked_amount", model="fifo", time_slice="retro") if e.operations["step"] == C.LINK); a, b = pick(kit), pick(other)
    assert a.route_id == b.route_id and a.calc_id == b.calc_id and a.evidence_id != b.evidence_id                          # настройка M10 на расчёт M09 не влияет
    c = pick(Kit(official_bytes(), {"M09": {"half_life_hours": 5}})); assert c.route_id == a.route_id and c.calc_id != a.calc_id and c.claim_key == a.claim_key


def test_as_of_versions_do_not_share_ids_with_the_whole_file(kit):
    r = kit.builder.r; v = r.scenarios.versions(); assert v.links and v.paths and not {x.link_id for x in v.links} & set(r.flow.link) and not {x.path_id for x in v.paths} & set(r.flow.path)
    for f in r.scenarios.by_id.values():
        for i in f.link_ids: assert kit.builder.links[i].time_slice == f.time_slice and kit.builder.links[i].cut_ts == f.cut_ts
        for i in f.path_ids: assert kit.builder.paths[i].time_slice == f.time_slice and kit.builder.paths[i].cut_ts == f.cut_ts and set(kit.builder.paths[i].link_ids) <= set(kit.builder.links)


# --- случаи M10: каждая запись собирается и проверяется
@pytest.mark.parametrize("name", CASES, ids=lambda n: f"{n[0]}-{n[1]}-{n[2]}")
def test_every_m10_case_gives_verified_evidence(name):
    kit = Kit(make(*table(CASES[name][0]))); v = kit.verdicts(); assert not kit.set.errors and {x["status"] for x in v.values()} <= {"verified"}, [x["reason"] for x in v.values() if x["status"] != "verified"][:2]


# --- K. случайные файлы
CONTENT = ("claim_key", "statement", "value", "lower", "upper", "value_status", "operations", "scopes", "siblings", "missing", "limitations", "uncertainty", "rows_hash", "countable", "data_quality")
def content(e, *skip): return m12.canonical_json({k: v for k, v in plain(e).items() if k in CONTENT and k not in skip})


@pytest.mark.parametrize("seed", range(100, 200), ids=lambda s: f"r{s % 4}-{s}")
def test_random_files_keep_the_properties(seed):
    rows = noise(seed); lines = table(list(rows)); kit = Kit(make(*lines)); v = kit.verdicts()
    assert not kit.set.errors and {x["status"] for x in v.values()} <= {"verified"}, [x["reason"] for x in v.values() if x["status"] != "verified"][:2]                # 1
    turned = build(lines[::-1]); assert sorted(content(e) for e in turned.records.values() if e.kind == "calculation") == sorted(content(e) for e in kit.records.values() if e.kind == "calculation")          # 2
    if cuts := sorted({e.cut_ts for e in kit.records.values() if e.claim_type == "hypothesis" and e.cut_ts}):                                                          # 4
        t = cuts[len(cuts) // 2]; a, b = by_finding(kit.builder, t), by_finding(build([r for r in lines if r["timestamp"] <= t]), t); assert a == b                 # и состав находок, и содержание их доказательств


def build(lines): return m12.Builder(run(make(*lines))).main()


def by_finding(b, until):
    """Находки «на момент» и содержание всех их доказательств."""
    s = b.set(); claims = {e.sources[0]["id"]: e for e in s.records.values() if e.claim_type == "hypothesis"}
    return {body(x): sorted(content(e) for e in (claims[x.finding_id], *(e for _, e in s.of_claim(claims[x.finding_id].evidence_id)))) for x in b.r.scenarios.moment if x.cut_ts <= until}


@pytest.mark.parametrize("seed,until", [(192, "2026-11-22 01:57:00"), (115, "2026-11-20 19:41:00"), (119, "2026-11-25 07:25:00"), (153, "2026-11-23 13:33:00")])
def test_list_of_early_findings_does_not_depend_on_the_future(seed, until):
    """Файлы, на которых прежний отбор M10 ошибался."""
    lines = table(list(noise(seed))); full, part = run(make(*lines)), run(make(*[r for r in lines if r["timestamp"] <= until]))
    assert {body(x) for x in full.scenarios.moment if x.cut_ts <= until} == {body(x) for x in part.scenarios.moment}


@pytest.mark.parametrize("seed", range(100, 110))
def test_names_of_accounts_and_operations_change_nothing_else(seed):
    lines = table(list(noise(seed))); names = {a: f"имя{k:03d}" for k, a in enumerate(sorted({r[c] for r in lines for c in ("sender_account", "receiver_account")}))}; renamed = [{**r, "transaction_id": "Я" + r["transaction_id"], "sender_account": names[r["sender_account"]], "receiver_account": names[r["receiver_account"]]} for r in lines]
    shape = lambda k: sorted(str((e.metric, e.model, e.value, e.lower, e.upper, e.value_status, e.time_slice, e.cut_ts, e.countable, [s["count"] for s in e.scopes], len(e.operations.get("step", ())))) for e in k.records.values()); assert shape(Kit(make(*lines))) == shape(Kit(make(*renamed)))
