"""M12: база, история версий, актуальность, карточка и команды. Ожидания — в m12_cases.py и STEP-6_PLAN, разделы 7.5, 13, 14."""
import hashlib
import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import pytest

import m12_cases as C
from m12_kit import Kit, forge, official
from official_file import ROOT, official_bytes
from trace_aml import evidence_store as es
from trace_aml.__main__ import main
from trace_aml.contracts import check, plain
from trace_aml.evidence_store import TABLES, Store, StoreError, body_of
from trace_aml.evidence_text import VERIFIED, card
from trace_aml.m12_evidence import content_hash

ONE = "T000380"
TITLES = ("ОПЕРАЦИИ", "ФОРМУЛА", "ВЕРСИЯ", "ПАРАМЕТРЫ", "ПОВТОР", "ЧТО БЫЛО ИЗВЕСТНО", "ЧЕГО НЕТ", "ОГРАНИЧЕНИЯ", "ДРУГИЕ ОБЪЯСНЕНИЯ", "ЧТО ПРОТИВ", "ПЕРЕСЕЧЕНИЯ", "ЧТО ИЗМЕНИЛОСЬ", "ПОЧЕМУ ТАКОЙ СТАТУС", "ПУТЬ ДО СТРОК ФАЙЛА")


@lru_cache(None)
def changed_params(): return Kit(official_bytes(), {"M09": {"half_life_hours": 5}})


@lru_cache(None)
def changed_file():
    """Тот же файл без последней строки: другой набор."""
    return Kit(b"\n".join(official_bytes().rstrip(b"\r\n").split(b"\n")[:-1]) + b"\n")


@lru_cache(None)
def verdicts(kit): return kit.verdicts()


def save(store, kit): return store.save(kit.set, verdicts(kit), {kit.records[i].content_hash for i, v in verdicts(kit).items() if v["status"] == "verified"})
def counts(store): return {t: store.one(f"select count(*) from {t}")[0] for t in TABLES}


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path) as s: yield s


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    """Два запуска одного набора и другой набор; тесты с этой базой только читают."""
    with Store(tmp_path_factory.mktemp("ev")) as s:
        for k in (official(), changed_params(), changed_file()): save(s, k)
        yield s


# --- B. целостность
def test_what_is_read_equals_what_was_written(filled):
    for i, e in official().records.items():
        x = filled.get(i); check("C-06", x); assert body_of(x) == body_of(e) and content_hash(x) == e.content_hash
        if e.calc_id is None or len(x.operations) > 1: assert plain(x)["operations"] == plain(e)["operations"]


def test_base_has_no_violations_and_no_broken_links(filled):
    assert filled.problems() == [] and filled.all("pragma foreign_key_check") == []
    assert filled.one("select count(*) from evidence_source where source_type='C-01' and parent_evidence_id is null and evidence_id in (select evidence_id from evidence where kind='source_row')")[0] == filled.one("select count(*) from evidence where kind='source_row'")[0]


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("how", ["update {0} set {1}={1}", "delete from {0}"])
def test_nothing_can_be_edited_or_deleted(filled, table, how):
    column = filled.one(f"select name from pragma_table_info('{table}')")[0]
    with pytest.raises(sqlite3.IntegrityError, match="только дополняется"): filled.db.execute(how.format(table, column))


def test_outside_edit_is_found(tmp_path):
    with Store(tmp_path) as s: save(s, official())
    db = sqlite3.connect(tmp_path / es.FILE); db.executescript("drop trigger evidence_update; drop trigger status_event_update; drop trigger source_row_update"); e = next(e for e in official().records.values() if e.value == C.LINK_VALUES["fifo"]).evidence_id
    db.execute("update evidence set body=replace(body,'23000000','23000001') where evidence_id=?", (e,)); db.execute("update status_event set reason='иначе' where n=5"); db.execute("update source_row set raw='{}' where transaction_id=?", (ONE,)); db.commit(); db.close()
    with Store(tmp_path) as s: bad = " ".join(s.problems()); assert e in bad and "цепочка истории" in bad and ONE in bad


def test_two_records_in_a_circle_are_not_written(store):
    a, b, *_ = official().records.values(); link = lambda e, to: replace(e, sources=(dict(a.sources[0], evidence_id=to),)); s = replace(official().set, records={a.evidence_id: link(a, b.evidence_id), b.evidence_id: link(b, a.evidence_id)}, roles=())
    with pytest.raises(StoreError, match="EC-09"): store.save(s)
    assert not any(counts(store).values())


def test_other_content_under_a_known_id_is_refused(store):
    save(store, official()); e = next(iter(official().records.values())); before = counts(store)
    with pytest.raises(StoreError, match="EC-07"): store.save(replace(official().set, records={e.evidence_id: replace(e, statement="другое")}, roles=()))
    assert counts(store) == before and store.get(e.evidence_id).statement == e.statement


# --- L. хранение
def test_repeat_adds_nothing(store):
    a = save(store, official()); before = counts(store); b = save(store, official()); assert a["added"] == len(official().records) and b["added"] == 0 == b["checked"] and counts(store) == before


@pytest.mark.parametrize("stop", ["evidence_role", "status_event", "analysis_current"])
def test_interrupted_write_leaves_nothing(tmp_path, stop):
    with Store(tmp_path) as s:
        s.db.execute(f"create temp trigger stop_{stop} before insert on main.{stop} begin select raise(abort,'обрыв'); end")
        with pytest.raises(StoreError, match="обрыв"): save(s, official())
        assert not any(counts(s).values()); s.db.execute(f"drop trigger stop_{stop}"); assert save(s, official())["added"]


def test_busy_base_gives_an_error_and_not_a_silent_skip(tmp_path):
    with Store(tmp_path) as a, Store(tmp_path, wait=.1) as b:
        with a.write():
            with pytest.raises(StoreError, match="занята"): save(b, official())


def test_foreign_or_newer_base_is_not_touched(tmp_path):
    with Store(tmp_path) as s: s.db.execute("pragma user_version=99")
    before = (tmp_path / es.FILE).read_bytes()
    with pytest.raises(StoreError, match="Версия"): Store(tmp_path)
    assert (tmp_path / es.FILE).read_bytes() == before; (tmp_path / es.FILE).write_bytes(b"not a base" * 200)
    with pytest.raises(StoreError, match="не читается"): Store(tmp_path)


def test_copy_restores_everything_and_never_overwrites(tmp_path):
    with Store(tmp_path / "a") as s:
        save(s, official()); (tmp_path / "b").mkdir(); s.backup(tmp_path / "b" / es.FILE); want = counts(s)
        with pytest.raises(StoreError, match="уже есть"): s.backup(tmp_path / "b" / es.FILE)
    with Store(tmp_path / "b") as s: assert counts(s) == want and s.problems() == [] and s.current_runs() == {official().set.run["dataset_id"]: official().set.run["run_id"]}


def test_schema_and_contract_agree(filled):
    columns = {r[0] for r in filled.all("select name from pragma_table_info('evidence')")}; e = next(iter(official().records.values())); assert columns - {"body"} <= set(plain(e))
    for i, *row in filled.all("select evidence_id, content_hash, claim_key, route_id, calc_id, dataset_id, run_id, kind, model, formula_id, signal_family, time_slice, cut_ts from evidence limit 300"):
        x = filled.get(i); assert row == [getattr(x, k) for k in ("content_hash", "claim_key", "route_id", "calc_id", "dataset_id", "run_id", "kind", "model", "formula_id", "signal_family", "time_slice", "cut_ts")]


# --- M. актуальность
def test_new_run_is_stored_beside_the_current_one(filled):
    a, b, d = (k.set.run for k in (official(), changed_params(), changed_file())); assert filled.current_runs() == {a["dataset_id"]: a["run_id"], d["dataset_id"]: d["run_id"]}
    assert {filled.get(i).currency["status"] for i, e in official().records.items()} == {"current"} and {filled.get(i).currency["status"] for i, e in changed_params().records.items() if e.run_id} == {"not_current"}


def test_second_run_reports_what_changed(store):
    save(store, official()); x = save(store, changed_params()); assert not x["current"] and x["compared_with"] == official().set.run["run_id"]
    new = {e.evidence_id: e for e in changed_params().records.values()}; old = official().records
    for s in x["steps"]:
        if s.old and s.new: assert ("params_changed" in s.changes) == (old[s.old].params_hash != new[s.new].params_hash) and "algorithm_changed" not in s.changes and "dataset_replaced" not in s.changes


def test_change_of_current_run_needs_a_reason_and_can_be_undone(store):
    a, b = official(), changed_params(); save(store, a); save(store, b); ra, rb = a.set.run["run_id"], b.set.run["run_id"]; bodies = store.all("select evidence_id, body from evidence order by 1")
    for bad in ("", "  ", None):
        with pytest.raises(StoreError, match="причин"): store.make_current(rb, bad)
    with pytest.raises(StoreError, match="нет"): store.make_current("run_unknown", "x")
    assert store.current_runs()[a.set.run["dataset_id"]] == ra; store.make_current(rb, "проба периода")
    e = next(e for e in a.records.values() if e.metric == "compatibility" and e.time_slice == "retro" and e.operations["step"] == C.LINK); x = store.get(e.evidence_id); assert x.currency["status"] == "not_current" and "params_changed" in x.currency["changes"] and x.currency["reason"].startswith("проба периода") and x.verification["status"] == "verified"
    n = store.get(x.currency["successor_id"]); assert n.claim_key == e.claim_key and n.run_id == rb and n.currency["status"] == "current"
    rows = next(e for e in a.records.values() if e.kind == "source_row"); assert store.get(rows.evidence_id).currency["status"] == "current"          # строка файла от настроек не зависит
    store.make_current(ra, "возврат"); assert store.get(e.evidence_id).currency["status"] == "current" and store.get(n.evidence_id).currency["status"] == "not_current"
    assert [h["reason"] for h in store.history()] == ["первый запуск набора", "проба периода", "возврат"] and store.all("select evidence_id, body from evidence order by 1") == bodies and store.problems() == []
    assert [v["state"] for v in store.events(e.evidence_id) if v["axis"] == "currency"] == ["current", "not_current", "current"] and not store.make_current(ra, "ещё раз")["changed"]


def test_other_dataset_replaces_only_when_named(store):
    a, d = official(), changed_file(); save(store, a); save(store, d); ds, new = a.set.run["dataset_id"], d.set.run["dataset_id"]; e = next(e for e in a.records.values() if e.kind == "source_row"); assert store.get(e.evidence_id).currency["status"] == "current"
    with pytest.raises(StoreError): store.make_current(d.set.run["run_id"], "x", "ds_unknown")
    store.make_current(d.set.run["run_id"], "исправленный файл", ds); x = store.get(e.evidence_id); assert store.current_runs() == {ds: d.set.run["run_id"], new: d.set.run["run_id"]} and x.currency["status"] == "not_current" and "dataset_replaced" in x.currency["changes"]
    store.make_current(a.set.run["run_id"], "вернуть", new); assert store.get(e.evidence_id).currency["status"] == "current"


def test_all_versions_of_a_question_are_kept(filled):
    e = next(e for e in official().records.values() if e.metric == "compatibility" and e.time_slice == "retro" and e.operations["step"] == C.LINK); v = filled.versions(e.claim_key); assert len(v) >= 2 and {official().set.run["run_id"], changed_params().set.run["run_id"]} <= {x.run_id for x in v}
    assert {x.evidence_id for x in v} <= {x.evidence_id for x in filled.of_route(e.route_id)}


# --- технические события
def test_checked_record_is_not_returned_to_pending_and_rejected_is_final(store):
    save(store, official()); i = next(iter(official().records)); v = dict(verdicts(official())[i]); assert store.verify({i: dict(v, status="pending", reason="нечем")}) == 0 and store.get(i).verification["status"] == "verified"
    assert store.verify({i: dict(v, status="rejected", reason="хэш другой")}) == 1 and store.verify({i: v}) == 0 and store.get(i).verification["status"] == "rejected" and [e["state"] for e in store.events(i) if e["axis"] == "technical"] == ["pending", "verified", "rejected"]


def test_unverified_record_waits_and_is_confirmed_later(store):
    kit = official(); store.save(kit.set); i = next(iter(kit.records)); assert store.get(i).verification["status"] == "pending" and store.verify(verdicts(kit)) == len(kit.records) and store.get(i).verification["status"] == "verified"


def test_two_numbers_for_one_calculation_are_both_kept(store):
    kit = official(); save(store, kit); e = next(e for e in kit.records.values() if e.metric == "return_share" and e.model == "pro_rata"); fake = forge(e, lambda d: d.update(value=.4)); good = {e.content_hash}
    x = store.save(replace(kit.set, records={fake.evidence_id: fake}, roles=()), {fake.evidence_id: kit.checker.verify(fake)}, good); assert store.get(fake.evidence_id).verification["status"] == "rejected" and store.get(e.evidence_id).verification["status"] == "verified" and list(x["conflicts"]) == [fake.evidence_id]


def test_calculations_do_not_depend_on_the_base():
    for f in (ROOT / "trace_aml").glob("*.py"): assert ("import sqlite3" in f.read_text("utf-8")) == (f.name in ("evidence_store.py", "case_log.py"))       # вторая база — журнал дел M17
    for name in ("pipeline", *(f.stem for f in (ROOT / "trace_aml").glob("m[01][0-9]_*.py") if f.stem not in ("m13_cases", "m14_orchestrator", "m15_assistant", "m16_report")), "hypotheses", "stories", "flow_ledger"):
        text = (ROOT / f"trace_aml/{name}.py").read_text("utf-8"); assert not any(f"{x} import" in text for x in ("evidence_store", "case_log", "m13_cases")), name


# --- карточка
def test_card_answers_all_questions_from_the_base(filled):
    kit = official(); f = next(e for e in kit.records.values() if e.claim_type == "hypothesis" and ONE in e.operations["step"]); text = card(f.evidence_id, filled.near(f.evidence_id), None, filled.versions(f.claim_key), filled.events(f.evidence_id)); at = -1
    for title in TITLES:
        n = text.index("\n" + title + "\n"); assert n > at and text[n + len(title) + 2:].split("\n")[0].strip(); at = n
    assert len(C.QUESTIONS) == 14 and VERIFIED in text and ONE + ": строка" in text and not [w for w in ("преступ", "мошен", "виновн") if w in text.lower()]


def test_every_finding_of_both_slices_answers_all_questions():
    kit = official(); claims = [e for e in kit.records.values() if e.claim_type == "hypothesis"]; assert len(claims) == len(kit.builder.r.scenarios.by_id) and {e.time_slice for e in claims} == {"as_of", "retro"}
    for e in claims:
        text = card(e.evidence_id, kit.set); assert all(f"\n{t}\n  " in text for t in TITLES)


def test_every_record_has_a_card():
    kit = official(); select = lambda s: kit.builder.rows.select(es_rule(s))
    from trace_aml.m12_evidence import rule_of as es_rule
    for i in list(kit.records)[::25]: assert i in card(i, kit.set, select)


def test_ring_card_names_what_was_not_computed():
    kit = official(); e = next(e for e in kit.records.values() if e.metric == "return_share" and e.model == "pro_rata" and e.operations["step"] == C.RING); text = card(e.evidence_id, kit.set); assert text.count("не рассчитывалось") >= 2 and "return_share:fifo" in text and "return_share:lifo" in text


# --- команды
def call(capsys, *args):
    code = main([str(a) for a in args]); out = capsys.readouterr(); return code, out.out, out.err


def test_commands_from_start_to_finish(tmp_path, capsys):
    csv, folder = ROOT / "data/transactions.csv", tmp_path / "ev"; code, out, _ = call(capsys, csv, "--evidence", folder, "--verify"); assert code == 0 and "стал текущим" in out and "база цела" in out
    code, out, _ = call(capsys, csv, "--evidence", folder, "--set", "M09.half_life_hours=5"); assert code == 0 and "сохранён рядом" in out and "изменились настройки" in out
    with Store(folder) as s: runs = [r for r, in s.all("select run_id from run")]; now = s.current_runs(); other = next(r for r in runs if r not in now.values()); i = next(i for i, in s.all("select evidence_id from evidence where kind='calculation'"))
    code, _, err = call(capsys, "--evidence", folder, "--make-current", other); assert code == 2 and "причин" in err
    code, out, _ = call(capsys, "--evidence", folder, "--make-current", other, "--reason", "проба"); assert code == 0 and other in out
    code, out, _ = call(capsys, "--evidence", folder, "--evidence-id", i); assert code == 0 and "ПУТЬ ДО СТРОК" in out
    code, out, _ = call(capsys, "--evidence", folder, "--verify"); assert code == 0 and "не повторялись" in out
    assert (folder / "journal.jsonl").exists()


def test_no_folder_means_no_base(tmp_path, capsys, monkeypatch):
    csv = ROOT / "data/transactions.csv"; monkeypatch.chdir(tmp_path); code, out, _ = call(capsys, csv, "--evidence-id", ONE); assert code == 0 and "evd_" in out and not list(tmp_path.iterdir())


def test_wrong_commands_are_explained(tmp_path, capsys):
    assert call(capsys, "--evidence", tmp_path / "none")[0] == 2 and not (tmp_path / "none").exists()
    code, _, err = call(capsys, ROOT / "data/transactions.csv", "--evidence-id", "evd_0000000000000000"); assert code == 2 and "нет" in err


def test_large_file_waits_for_verify(tmp_path, capsys, monkeypatch):
    from trace_aml import evidence_checks
    monkeypatch.setattr(evidence_checks, "REPLAY_LIMIT", 10); csv = ROOT / "data/transactions.csv"; code, out, _ = call(capsys, csv, "--evidence", tmp_path); assert code == 0 and "проверена не полностью — " in out and "проверена — " not in out and "укажите --verify" in out
    with Store(tmp_path) as s: i = s.one("select evidence_id from evidence")[0]; assert s.get(i).verification["status"] == "pending"
    code, out, _ = call(capsys, csv, "--evidence", tmp_path, "--verify"); assert code == 0 and "добавлено записей 0" in out
    with Store(tmp_path) as s: assert s.get(i).verification["status"] == "verified" and [e["state"] for e in s.events(i) if e["axis"] == "technical"] == ["pending", "verified"]
