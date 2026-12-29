import hashlib
import json
import os
import random
import subprocess
import sys
import time
import uuid
from dataclasses import FrozenInstanceError

import pandas as pd
import pytest

from conftest import OFFICIAL, ROOT, background, to_bytes
from trace_lite import __main__ as cli
from trace_lite import analyze_bytes, analyze_file, export, network, scoring
from trace_lite.config import level
from trace_lite.export import results_csv, write_results
from trace_lite.findings import ROLES

STAGE5 = ROOT / "releases" / "results_stage5_backup.csv"              # в results.csv теперь редакция 9
SIX = ["T000315", "T000365", "T000507", "T000569", "T000904", "T000927"]


def test_dataset_unchanged_and_baseline_reproduced(official):
    m = json.loads((ROOT / "research/baseline_manifest.json").read_text(encoding="utf8"))
    assert hashlib.sha256(OFFICIAL.read_bytes()).hexdigest() == m["dataset_sha256"] == official.sha256
    assert {k: v for k, v in official.config.weights.items()} == m["weights"]
    b = pd.read_csv(ROOT / "research/baseline_scores.csv")
    assert b.transaction_id.tolist() == official.transactions.transaction_id.tolist()
    assert b.risk_score.tolist() == official.transactions.risk_score.tolist()


@pytest.mark.parametrize("s,l", [(0, "низкий"), (39.9, "низкий"), (40, "средний"), (69.9, "средний"), (70, "высокий"), (100, "высокий")])
def test_level_borders(s, l):
    assert level(s) == l


def test_combine_formula():
    assert scoring.combine({}) == 0
    assert scoring.combine(dict(flow=.8)) == 80
    assert scoring.combine(dict(flow=.85, amount=.55)) == round(100 * (1 - .15 * .45), 1)
    assert scoring.combine(dict(flow=1, behaviour=1)) == 100


def test_six_single_transfers_stay_medium(official):
    t = official.transactions.set_index("transaction_id").loc[SIX]
    assert (t.risk_level == "средний").all()
    assert all(set(p) == {"amount"} for p in t.score_parts)


def test_every_score_has_reasons_and_range(official):
    for f in (official.transactions, official.accounts):
        assert f.risk_score.between(0, 100).all()
        assert f.reasons.map(len).between(1, 3).all()
        assert (f.risk_level == f.risk_score.map(level)).all()
        assert ((f.risk_score == 0) == (f.score_parts.map(len) == 0)).all()
    assert (official.accounts.shape[0], official.graph.number_of_edges()) == (205, 1000)


def test_reasons_mention_only_real_ids(official):
    ids, accs = set(official.transactions.transaction_id), set(official.accounts.index)
    for text in [x for f in (official.transactions, official.accounts) for r in f.reasons for x in r]:
        words = text.replace("(", " ").replace(")", " ").replace(",", " ").split()
        assert all(w in ids for w in words if w.startswith("T0")) and all(w in accs for w in words if w.startswith("ACC"))


def test_sender_and_receiver_risk_are_separate(official):
    """Риск счёта не наследуется от чужих действий: пересчёт по собственным ролям."""
    t, a = official.transactions, official.accounts
    contributors = {x for r in official.schemes[official.schemes.rule == "sweep"].roles for x, k in r.items() if k == "contributor"}
    assert len(contributors) == 22 and (a.loc[list(contributors)].risk_score < 40).all()
    origins = {x for r in official.schemes[official.schemes.rule == "chain"].roles for x, k in r.items() if k == "chain_origin"}
    assert origins == {"ACC0214", "ACC0054", "ACC0076", "ACC0158", "ACC0217", "ACC0207"}
    assert all("flow" not in p for p in a.loc[list(origins | contributors)].score_parts)
    assert a.loc[list(origins | contributors)].possible_victim.all()
    assert (a.loc[["ACC0126", "ACC0089"]].risk_score >= 70).all()
    assert (t.sender_risk == t.sender_account.map(a.risk_score)).all() and (t.receiver_risk == t.receiver_account.map(a.risk_score)).all()


def test_passive_receiver_gets_nothing(scenario):
    r = scenario([(i / 10, "N0", f"R{i}", 60_000) for i in range(5)], "2026-11-10 03:00")
    assert r.accounts.risk_score["N0"] >= 70 and all(r.accounts.risk_score[f"R{i}"] == 0 for i in range(5))


def test_victim_keeps_own_independent_risk(scenario):
    rows = [(0, "N0", "N1", 300_000), (1, "N1", "N2", 290_000), (2, "N2", "N3", 280_000)]
    night = [(15 + i / 10, "N0", f"R{i}", 60_000) for i in range(5)]
    alone = scenario(rows).accounts.loc["N0"]
    assert alone.risk_level != "высокий" and set(alone.score_parts) == {"amount"}  # только собственная крупная сумма
    r = scenario(rows + night)
    assert r.accounts.risk_score["N0"] >= 70 and "flow" not in r.accounts.score_parts["N0"]


def test_roles_known(official):
    assert all(k in ROLES for r in official.schemes.roles for k in r.values())


def test_return_feature_contribution(official):
    t = official.transactions
    x = t[t.return_contribution > 0]
    assert set(x.transaction_id) == {"T000367", "T000380", "T000381", "T000755", "T000758", "T000762", "T000768"}
    assert all("Возврат к источнику" in r[0] for r in x.reasons)
    assert "замыкает кольцо" in official.transaction("T000381").reasons[0]


def test_known_chain_route(official):
    s = official.schemes
    p = next(p for ps in s[s.rule == "chain"].paths for p in ps if p[0] == "T000552")
    assert p == ("T000552", "T000554", "T000555", "T000556", "T000558")
    assert network.route(official, p) == ["ACC0054", "ACC0141", "ACC0023", "ACC0150", "ACC0197", "ACC0177"]


def test_every_route_is_connected_in_time(official):
    t = official.transactions.set_index("transaction_id")
    paths = [p for ps in official.schemes.paths for p in ps]
    assert paths
    for p in paths:
        for u, v in zip(p, p[1:]):
            assert t.receiver_account[u] == t.sender_account[v] and t.timestamp[u] < t.timestamp[v] and t.amount[v] <= t.amount[u]


def test_graph_edges_equal_csv_rows(official):
    raw = pd.read_csv(OFFICIAL)
    g = {(u, v, k, d["amount"], d["risk_score"]) for u, v, k, d in official.graph.edges(keys=True, data=True)}
    s = official.transactions.risk_score
    assert g == set(zip(raw.sender_account, raw.receiver_account, raw.transaction_id, raw.amount, s))
    assert all(official.graph.nodes[x]["risk_score"] == official.accounts.risk_score[x] for x in official.graph)


@pytest.mark.parametrize("acc", ["ACC0188", "ACC0109", "ACC0126"])
def test_neighbours_match_naive_search(official, acc):
    raw = pd.read_csv(OFFICIAL)
    near = lambda s: s | set(raw.receiver_account[raw.sender_account.isin(s)]) | set(raw.sender_account[raw.receiver_account.isin(s)])
    one = near({acc})
    assert set(network.neighbours(official, acc, 1)) == one and set(network.neighbours(official, acc, 2)) == near(one)
    with pytest.raises(ValueError):
        network.neighbours(official, acc, 3)


def test_row_order_does_not_matter(official):
    lines = OFFICIAL.read_bytes().decode().splitlines()
    body = lines[1:]
    random.Random(3).shuffle(body)
    r = analyze_bytes("\n".join([lines[0], *body]).encode())
    assert r.transactions.set_index("transaction_id").risk_score.sort_index().equals(
        official.transactions.set_index("transaction_id").risk_score.sort_index())
    assert r.accounts.risk_score.equals(official.accounts.risk_score)


def test_result_is_frozen(official):
    with pytest.raises(FrozenInstanceError):
        official.sha256 = "x"
    with pytest.raises(Exception):
        official.graph.add_edge("a", "b")


def check_results(raw, source):
    text = raw.decode("utf-8")
    lines = text.splitlines()
    assert lines[0] == "transaction_id,risk_score" and all(x.count(",") == 1 for x in lines)
    f = pd.read_csv(source, dtype={"transaction_id": str})
    ids, scores = zip(*(x.split(",") for x in lines[1:]))
    assert list(ids) == f.transaction_id.tolist() and len(set(ids)) == len(ids)
    assert all(0 <= float(s) <= 100 for s in scores)
    return len(ids)


def test_stage5_backup_is_valid_and_current(official):
    raw = STAGE5.read_bytes()
    assert check_results(raw, OFFICIAL) == 1000
    assert raw == results_csv(official) == results_csv(analyze_file(OFFICIAL))


def test_export_follows_uploaded_dataset(tmp_path):
    p = tmp_path / "other.csv"
    p.write_bytes(to_bytes(background()))
    assert check_results(results_csv(analyze_file(p)), p) == 400


def test_cli(tmp_path):
    out = tmp_path / "r.csv"
    p = subprocess.run([sys.executable, "-m", "trace_lite", str(OFFICIAL), "-o", str(out)], cwd=ROOT, capture_output=True)
    assert p.returncode == 0 and out.read_bytes() == STAGE5.read_bytes()
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    p = subprocess.run([sys.executable, "-m", "trace_lite", str(bad), "-o", str(tmp_path / "no.csv")], cwd=ROOT, capture_output=True)
    assert p.returncode == 1 and not (tmp_path / "no.csv").exists()


def test_cli_never_overwrites(tmp_path, monkeypatch):
    """Проверяется только во временной папке: настоящий results.csv не участвует."""
    kept = tmp_path / "kept.csv"
    kept.write_text("важное")
    assert cli.main([str(OFFICIAL), "-o", str(kept)]) == 1 and kept.read_text() == "важное"
    monkeypatch.setattr(cli, "OFFICIAL", (tmp_path / "results.csv").resolve())
    assert cli.main([str(OFFICIAL), "-o", str(tmp_path / "x" / ".." / "results.csv")]) == 1
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cli.main([str(OFFICIAL)])
    assert [f.name for f in tmp_path.iterdir()] == ["kept.csv"]


@pytest.mark.parametrize("place", [export._place, os.link])           # рабочая операция этой системы и вариант для POSIX
def test_write_never_replaces(official, tmp_path, monkeypatch, place):
    names = lambda: sorted(f.name for f in tmp_path.iterdir())
    kept, new = tmp_path / "kept.csv", tmp_path / "new.csv"
    kept.write_text("чужой", encoding="utf-8")
    with pytest.raises(FileExistsError):                                  # файл был до начала
        write_results(official, kept)

    def late(tmp, path):                                                  # файл появился после проверки exists()
        path.write_text("чужой", encoding="utf-8")
        place(tmp, path)
    monkeypatch.setattr(export, "_place", late)
    with pytest.raises(FileExistsError):
        write_results(official, new)
    assert kept.read_text(encoding="utf-8") == new.read_text(encoding="utf-8") == "чужой" and names() == ["kept.csv", "new.csv"]

    def refuse(tmp, path):                                                # система отказала в последний момент
        raise PermissionError("отказ")
    monkeypatch.setattr(export, "_place", refuse)
    with pytest.raises(PermissionError):
        write_results(official, tmp_path / "third.csv")
    assert names() == ["kept.csv", "new.csv"]

    monkeypatch.setattr(export, "_place", place)                          # обычная запись
    assert write_results(official, tmp_path / "ok.csv").read_bytes() == results_csv(official)
    assert names() == ["kept.csv", "new.csv", "ok.csv"]


def test_foreign_tmp_is_kept(official, tmp_path, monkeypatch):
    fixed = uuid.uuid4()
    monkeypatch.setattr(export.uuid, "uuid4", lambda: fixed)
    foreign = tmp_path / f"{fixed.hex}.tmp"
    foreign.write_text("чужой", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_results(official, tmp_path / "new.csv")
    assert foreign.read_text(encoding="utf-8") == "чужой" and list(tmp_path.iterdir()) == [foreign]


def test_write_results_default_path_still_works(official, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert write_results(official).read_bytes() == results_csv(official)  # прежний вызов без path
    with pytest.raises(FileExistsError):
        write_results(official)
    other = tmp_path / "project" / "results.csv"
    other.parent.mkdir()
    monkeypatch.setattr(export, "OFFICIAL", other.resolve())
    with pytest.raises(PermissionError):                                  # официальный путь закрыт, даже если файла нет
        write_results(official, other)
    assert not other.exists()


def test_cli_reports_late_file(tmp_path, monkeypatch, capsys):
    out = tmp_path / "r.csv"

    def late(tmp, path):
        path.write_text("чужой", encoding="utf-8")
        raise FileExistsError(path)
    monkeypatch.setattr(export, "_place", late)
    assert cli.main([str(OFFICIAL), "-o", str(out)]) == 1 and "Ошибка" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "чужой" and list(tmp_path.iterdir()) == [out]


def test_one_row_file():
    r = analyze_bytes(to_bytes(background()[:1]))
    assert len(r.transactions) == 1 and r.warnings


def test_speed():
    raw = OFFICIAL.read_bytes()
    t = time.perf_counter()
    analyze_bytes(raw)
    assert time.perf_counter() - t < 5
