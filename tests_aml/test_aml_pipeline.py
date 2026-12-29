"""Полный путь, паспорт, журнал, контракты и командная строка."""
import dataclasses
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

import pytest

from official_file import ROOT, official_bytes
from test_m01_validation import make
from test_m02_normalization import at
from trace_aml import analyze_bytes, analyze_file, journal
from trace_aml.contracts import CONTRACTS, ContractError, check, describe
from trace_aml.identity import run_id

DAY1, DAY2 = datetime(2026, 12, 1, tzinfo=timezone.utc), datetime(2027, 5, 5, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def official():
    return analyze_bytes(official_bytes(), "transactions.csv", now=DAY1)


def test_whole_path_on_the_official_file(official):
    p = official.passport
    assert official.accepted and p["file"]["sha256"].startswith("f57d66c7") and p["file"]["dataset_id"] == "ds_f57d66c7ef8f2e77" and p["file"]["rows"] == p["results"]["transactions"] == 1000
    assert [m["executed"] for m in p["modules"]] == [True] * 9 and p["results"]["accounts"] == 205 and p["issues"]["by_code"] == {}
    assert set(p["limitations"]["open_questions"]) == {"MD-01", "MD-02", "MQ-02", "MQ-03", "MQ-04", "MQ-05", "MQ-06", "MQ-07"}
    assert {"created_at", "versions", "result_hash", "run_id"} <= set(p) and p["versions"]["contracts"]["C-02"] == "1.0-draft"
    assert {r.run_id for r in official.quality.results} == {official.run_id}


def test_second_run_gives_the_same_result(official):
    again = analyze_bytes(official_bytes(), "другое имя.csv", now=DAY2)
    assert again.run_id == official.run_id and again.data() == official.data() and again.passport["result_hash"] == official.passport["result_hash"]
    assert again.passport["created_at"] != official.passport["created_at"]


def test_run_is_the_same_in_a_new_process(official):
    """Другой процесс и другой порядок множеств Python дают тот же хэш."""
    code = "from trace_aml import analyze_file as f; r = f('data/transactions.csv'); print(r.run_id, r.passport['result_hash'])"
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": "12345", "PYTHONUTF8": "1"}, check=True)
    assert out.stdout.split() == [official.run_id, official.passport["result_hash"]]


def test_any_change_gives_another_run():
    a = analyze_bytes(make({}, {}), now=DAY1); b = analyze_bytes(make({}, {}), params={"M03": {"duplicate_seconds": 30}}, now=DAY1); c = analyze_bytes(make({}, {}) + b"\n", now=DAY1)
    assert len({a.run_id, b.run_id, c.run_id}) == 3 and b.passport["modules"][2]["params"]["duplicate_seconds"] == 30 and a.dataset.dataset_id == b.dataset.dataset_id != c.dataset.dataset_id
    base = dict(dataset="ds_1", module_id="M01", module_version="1", params={"a": 1, "b": 2}, code="x")
    ids = {run_id(**{**base, **c}) for c in ({}, {"module_version": "2"}, {"params": {"a": 2, "b": 2}}, {"code": "y"}, {"time_slice": "as_of"}, {"cut_ts": "t"}, {"module_id": "M02"})}
    assert len(ids) == 7 and run_id(**base) == run_id(**{**base, "params": {"b": 2, "a": 1}})


@pytest.mark.parametrize("params", [{"M03": {"нет": 1}}, {"M99": {}}])
def test_unknown_setting_is_refused(params):
    with pytest.raises(ValueError, match="Неизвестные"): analyze_bytes(make({}), params=params)


def test_rejected_file_still_has_a_passport(tmp_path):
    r = analyze_bytes(make({}, dict(amount="abc")), "bad.csv", now=DAY1)
    assert not r.accepted and r.dataset is None and r.passport["results"] is None and [m["executed"] for m in r.passport["modules"]] == [True] + [False] * 8 and r.passport["issues"]["by_code"] == {"IN-A08": 1}
    saved = json.loads((r.save(tmp_path) / "result.json").read_text(encoding="utf-8"))
    assert saved["issues"][0]["line"] == 3 and saved["transactions"] == [] and journal.read(tmp_path / "journal.jsonl")[0].action == "run_rejected"


def test_every_metric_can_be_traced_to_source_lines(official):
    known = official.dataset.by_id
    for r in official.quality.results: assert set(r.source_transaction_ids) <= set(known)
    lines = official_bytes().decode().splitlines()
    for t in official.dataset.transactions[::97]: assert lines[t.source_line - 1].split(",") == list(t.raw.values())


def test_future_date_is_noted_outside_the_run():
    a, b = (analyze_bytes(make({}, {}), now=d) for d in (datetime(2026, 10, 1, tzinfo=timezone.utc), DAY2))
    assert [i["code"] for i in a.passport["checks_outside_run"]] == ["IN-T11"] and b.passport["checks_outside_run"] == [] and a.passport["result_hash"] == b.passport["result_hash"]


def test_source_file_is_not_changed_and_big_file_is_refused(tmp_path):
    f = tmp_path / "a.csv"; f.write_bytes(make({}, {})); before = f.read_bytes()
    assert analyze_file(f).accepted and f.read_bytes() == before
    r = analyze_file(f, {"M01": {"max_bytes": 10}})
    assert not r.accepted and r.passport["issues"]["by_code"] == {"IN-F07": 1} and r.run_id == analyze_bytes(before, params={"M01": {"max_bytes": 10}}).run_id


def test_saving_twice_and_protecting_the_first_result(tmp_path):
    r = analyze_bytes(make({}, {}), now=DAY1); folder = r.save(tmp_path); first = (folder / "passport.json").read_bytes()
    analyze_bytes(make({}, {}), now=DAY2).save(tmp_path)
    assert (folder / "passport.json").read_bytes() == first and [e.action for e in journal.read(tmp_path / "journal.jsonl")] == ["run_saved", "run_repeated"]
    (folder / "result.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="другим результатом"): r.save(tmp_path)


def test_journal_shows_tampering(tmp_path):
    f = tmp_path / "j.jsonl"
    for n in range(3): journal.append(f, "run_saved", f"run_{n}", "1", None, "проверка")
    lines = f.read_text(encoding="utf-8").splitlines()
    for bad, where in (([lines[0], lines[2]], 2), ([lines[0].replace("проверка", "другое"), *lines[1:]], 1), ([*lines[:2], lines[2][:40]], 3)):
        f.write_text("\n".join(bad) + "\n", encoding="utf-8")
        with pytest.raises(journal.JournalError, match=f"строка {where}"): journal.read(f)
        with pytest.raises(journal.JournalError): journal.append(f, "run_saved", "x", "1", None, "проверка")


def test_contracts_are_described_and_enforced(official):
    assert [c for c in CONTRACTS if c.startswith("C-") and "." not in c] == [f"C-{n:02d}" for n in range(1, 13)]
    for code, c in CONTRACTS.items():
        d = describe(code); assert d["purpose"] and d["version"] and (c.model is None or all(f["rule"] and f["origin"] and f["type"] for f in d["fields"]))
    t, m = official.dataset.transactions[0], official.quality.results[0]
    for code, bad in (("C-01", dict(amount_minor=1.5)), ("C-01", dict(amount_minor=0)), ("C-01", dict(amount_minor=True)), ("C-01", dict(ts_local="2026-11-01")), ("C-01", dict(sender_account_id=None)), ("C-01", dict(tz_status="+05:00")),
                      ("C-02", dict(value=None)), ("C-02", dict(status="insufficient_data")), ("C-02", dict(contract_version="2.0")), ("C-02", dict(signal_family="RISK"))):
        with pytest.raises(ContractError): check(code, dataclasses.replace(t if code == "C-01" else m, **bad))


def test_new_core_uses_no_fields_outside_the_file():
    """Слова из запрещённого списка данных не встречаются в описаниях полей."""
    names = " ".join(f for c in CONTRACTS.values() if c.fields for f in c.fields).lower()
    assert not re.search(r"\b(ip|phone|device|iin|kyc|balance)\b", names.replace("_", " "))


def cli(*args):
    return subprocess.run([sys.executable, "-B", "-m", "trace_aml", *map(str, args)], cwd=ROOT, capture_output=True, encoding="utf-8")


def test_command_line(tmp_path):
    good, bad = tmp_path / "good.csv", tmp_path / "bad.csv"; good.write_bytes(make({}, at("11:00:00"))); bad.write_bytes(make(dict(amount="abc")))
    r = cli(good, "--out", tmp_path / "runs"); assert r.returncode == 0 and "принят" in r.stdout and len(list((tmp_path / "runs").glob("run_*/result.json"))) == 1
    r = cli(bad); assert r.returncode == 1 and "IN-A08" in r.stdout and "Что сделать" in r.stdout
    r = cli(tmp_path / "нет.csv"); assert r.returncode == 2 and "Traceback" not in r.stderr
    r = cli(good, "--set", "M03.нет=1"); assert r.returncode == 2 and "Traceback" not in r.stderr
    assert len(json.loads(cli("--contracts").stdout)) == 15
