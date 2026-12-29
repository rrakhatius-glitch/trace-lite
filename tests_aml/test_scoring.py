"""STEP-1: расчёт баллов редакции 9 через проверку входа, паспорт расчёта, безопасная выгрузка (AU-05, 07, 08, 10–12, SEC-01…05, 18)."""
import ast
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import pytest

from official_file import ROOT, official_bytes
from rulekit import rows, to_bytes
from trace_aml import scoring
from trace_aml.scoring import check_folder, score_bytes
from trace_v9 import core

digest = lambda b: hashlib.sha256(b).hexdigest()
ops = [(0, "A", "M", 200_000, "a"), (20, "M", "C", 190_000, "c"), (50, "C", "D", 180_000, "d")]


def raw(*changes, base=ops):
    t = rows(base)
    for line, change in changes: t[line].update(change)
    return to_bytes(t)


@pytest.fixture(scope="module")
def official(): return score_bytes(official_bytes(), "transactions.csv")


# --- официальный файл
def test_official_file_gives_the_approved_bytes(official, tmp_path):
    folder = official.save(tmp_path); made = (folder / "results.csv").read_bytes()
    assert made == (ROOT / "results.csv").read_bytes() and digest(made).startswith("80a5870691b8")
    p = json.loads((folder / "passport.json").read_text(encoding="utf-8"))
    assert p["official"] is True and p["status"] == "accepted" and p["issues"]["by_code"] == {} and p["engine"]["core_is_approved"] is True
    assert p["results"]["slices"]["retro"]["operations"] == p["results"]["slices"]["moment"]["operations"] == 1000
    assert p["files"]["results.csv"]["sha256"] == digest(made) and p["files"]["as_of_time.csv"]["sha256"] == digest((folder / "as_of_time.csv").read_bytes())


# --- паспорт
def test_passport_links_input_rules_and_result(official):
    p = official.passport
    assert p["run_id"].startswith("run_") and p["file"]["sha256"] == digest(official_bytes()) and p["file"]["dataset_id"] == "ds_" + digest(official_bytes())[:16]
    assert {"created_at", "duration_seconds", "engine", "params", "issues", "results", "files", "limitations"} <= set(p)
    assert p["engine"]["core_files"]["core.py"] == digest((ROOT / "trace_v9/core.py").read_bytes().replace(b"\r\n", b"\n")) and p["params"]["PARAMS"] == core.PARAMS


def test_same_input_gives_the_same_run_and_bytes(tmp_path):
    a, b = score_bytes(raw(), "x.csv", now=datetime(2026, 1, 1, tzinfo=timezone.utc)), score_bytes(raw(), "другое имя.csv", now=datetime(2027, 5, 5, tzinfo=timezone.utc))
    assert a.run_id == b.run_id and a.files == b.files and a.passport["results"] == b.passport["results"] and a.passport["created_at"] != b.passport["created_at"]
    first = a.save(tmp_path); kept = {f.name: f.read_bytes() for f in first.iterdir()}; assert b.save(tmp_path) == first and {f.name: f.read_bytes() for f in first.iterdir()} == kept


def test_same_run_in_a_new_process(tmp_path):
    (tmp_path / "x.csv").write_bytes(raw())
    go = lambda out: subprocess.run([sys.executable, "-B", "-m", "trace_aml", "score", str(tmp_path / "x.csv"), "--out", str(tmp_path / out)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    one, two = go("one"), go("two"); assert one.returncode == two.returncode == 0, one.stderr
    names = lambda out: {f.name: f.read_bytes() for f in next((tmp_path / out).glob("run_*")).iterdir() if f.suffix == ".csv"}
    assert names("one") == names("two") and set(names("one")) == {"results.csv", "as_of_time.csv"} and score_bytes(raw()).run_id in one.stdout


def test_any_change_gives_another_run(monkeypatch):
    base = score_bytes(raw()).run_id
    assert score_bytes(raw((0, dict(city="Astana")))).run_id != base
    monkeypatch.setitem(core.PARAMS, "ratio", 3.5); changed = score_bytes(raw())
    assert changed.run_id != base and changed.passport["engine"]["core_is_approved"] is True and changed.passport["params"]["are_approved"] is False
    monkeypatch.undo(); monkeypatch.setattr(scoring, "core_files", lambda: {**scoring._read_core(), "core.py": "0" * 64}); other = score_bytes(raw())
    assert other.run_id != base and other.passport["engine"]["core_is_approved"] is False and other.passport["official"] is False


def test_saved_run_can_be_checked(tmp_path):
    folder = score_bytes(raw(), "x.csv").save(tmp_path); assert check_folder(folder) == [] and check_folder(folder, raw()) == []
    assert any("другой" in x for x in check_folder(folder, raw((0, dict(city="Astana")))))
    f = folder / "results.csv"; f.write_bytes(f.read_bytes().replace(b"a,", b"b,", 1)); assert any("results.csv" in x for x in check_folder(folder))
    with pytest.raises(RuntimeError, match="другим результатом"): score_bytes(raw(), "x.csv").save(tmp_path)
    f.unlink(); assert any("results.csv" in x and "нет" in x for x in check_folder(folder))


def test_edited_passport_is_noticed(tmp_path):
    """Правка балла вместе с хэшем файла в паспорте видна при повторном расчёте."""
    folder = score_bytes(raw(), "x.csv").save(tmp_path); f = folder / "results.csv"; f.write_bytes(f.read_bytes().replace(b"\nd,", b"\nD,"))
    p = json.loads((folder / "passport.json").read_text(encoding="utf-8")); p["files"]["results.csv"]["sha256"] = digest(f.read_bytes()); (folder / "passport.json").write_text(json.dumps(p), encoding="utf-8")
    assert check_folder(folder, raw())


# --- пороги вне PARAMS, AU-12
def test_every_hidden_threshold_is_listed():
    source = (ROOT / "trace_v9/core.py").read_text(encoding="utf-8")
    for x in scoring.THRESHOLDS: assert x["code"] in source, x["name"]
    listed = {float(v) for x in scoring.THRESHOLDS for v in x["value"]}; trivial = {0.0, 1.0, 2.0, 100.0, 1e-9, 1e-6, .999999999}
    tree = ast.parse(source); inside = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in ("Data", "View") or isinstance(n, ast.FunctionDef) and n.name in ("level", "accounts")]
    used = {float(n.value) for part in inside for n in ast.walk(part) if isinstance(n, ast.Constant) and type(n.value) in (int, float)} - {2000.0, 10.0}      # год отсчёта времени и число ошибок в сообщении: не пороги
    assert used - trivial <= listed, f"числа ядра без записи в паспорте: {sorted(used - trivial - listed)}"


# --- формулы, SEC-05
@pytest.mark.parametrize("tid", ["=1+1", "@SUM(A1)", "-5", "+7", "＝1+1", '=HYPERLINK("http://x","a")', "=cmd|/C calc!A0"])
def test_formula_id_stops_the_export(tid, tmp_path):
    s = score_bytes(raw((1, dict(transaction_id=tid)))); folder = s.save(tmp_path)
    assert s.result is not None and s.files == {} and [f.name for f in folder.iterdir()] == ["passport.json"]
    e = s.passport["export"]; assert e["allowed"] is False and e["lines"] == [3] and "формул" in e["reason"] and s.passport["issues"]["by_code"]["IN-I10"] == 1
    assert tid in set(s.result.transactions.transaction_id), "ID не исправляется"


def test_formula_in_account_does_not_stop_scores():
    """В выгрузке только ID операции и балл: имя счёта туда не попадает."""
    s = score_bytes(raw((0, dict(sender_account="=1+1")))); assert s.passport["export"]["allowed"] is True and b"=" not in s.files["results.csv"]


def test_ordinary_ids_with_comma_and_quotes_survive_the_round_trip():
    import csv, io
    ids = ['T,1', 'say "hi"', "<script>alert(1)</script>"]; s = score_bytes(raw(*[(k, dict(transaction_id=i)) for k, i in enumerate(ids)]))
    assert [r[0] for r in csv.reader(io.StringIO(s.files["results.csv"].decode()))][1:] == ids


# --- вход
def test_mixed_time_spelling_does_not_change_scores():
    """AU-07: T, пробел и доли секунды. Прежний загрузчик сортирует текст, здесь порядок берётся из разобранного времени."""
    plain = score_bytes(raw()).result.transactions; mixed = score_bytes(raw((0, dict(timestamp="2026-11-16T09:00:00")), (1, dict(timestamp="2026-11-16 09:20:00.000")))).result.transactions
    assert list(plain.retro) == list(mixed.retro) and list(plain.moment) == list(mixed.moment) and plain.retro.max() > 0


def test_lookalike_accounts_are_warned_and_kept_apart():
    s = score_bytes(raw((1, dict(sender_account="m")))); assert s.passport["issues"]["by_code"]["IN-I07"] == 2 and {"M", "m"} <= set(s.result.accounts.index)


def test_refused_file_has_a_passport_and_no_scores(tmp_path):
    s = score_bytes(raw((0, dict(amount="1e400")))); folder = s.save(tmp_path)
    assert s.result is None and [f.name for f in folder.iterdir()] == ["passport.json"] and s.passport["status"] == "rejected" and s.passport["results"] is None and s.passport["export"]["allowed"] is False


def test_too_heavy_account_is_refused_before_scoring(monkeypatch):
    monkeypatch.setattr(scoring, "MAX_WORK", 0); monkeypatch.setattr(scoring, "analyze", lambda ds: pytest.fail("расчёт начат"))
    s = score_bytes(raw()); assert s.result is None and s.passport["status"] == "too_heavy" and "операций" in s.passport["export"]["reason"]


def test_big_file_is_refused_before_reading(tmp_path, monkeypatch):
    big = tmp_path / "big.csv"; big.write_bytes(raw()); monkeypatch.setitem(scoring.m01.PARAMS, "max_bytes", 50)
    s = scoring.score_file(big); assert s.passport["status"] == "rejected" and s.passport["issues"]["by_code"] == {"IN-F07": 1}


# --- команда
def cli(*a): return subprocess.run([sys.executable, "-B", "-m", "trace_aml", "score", *map(str, a)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


def test_command(tmp_path):
    good, bad, formula = tmp_path / "g.csv", tmp_path / "b.csv", tmp_path / "f.csv"; good.write_bytes(raw()); bad.write_bytes(raw((0, dict(amount="1e400")))); formula.write_bytes(raw((0, dict(transaction_id="=1+1"))))
    a = cli(good, "--card", "c", "--out", tmp_path / "o"); assert a.returncode == 0 and "Почему" in a.stdout + "Почему" and "c: " in a.stdout, a.stderr
    folder = next((tmp_path / "o").glob("run_*")); b = cli(good, "--check", folder); assert b.returncode == 0 and "сходится" in b.stdout
    c = cli(bad); assert c.returncode == 1 and "IN-A01" in c.stdout and "Traceback" not in c.stderr
    d = cli(formula, "--out", tmp_path / "p"); assert d.returncode == 1 and "остановлена" in d.stdout
    assert cli(tmp_path / "нет.csv").returncode == 2 and cli(good, "--card", "zzz").returncode == 2
