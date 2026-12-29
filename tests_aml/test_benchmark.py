"""Стенд сценариев: правила подсчёта, замок ожиданий, повторяемость, слепой пакет. Качество аналитики здесь не проверяется: его показывает отчёт стенда."""
import json
import shutil
from pathlib import Path

import pytest

from benchmark import blind, engines, judge, lock
from benchmark.kit import sha

ROOT = Path(__file__).resolve().parent.parent


def label(kind="П", **kw):
    return {**dict(id="X", typology="TY-01", kind=kind, form="основной", title="t", pattern=["a", "b"], links=[["a", "b"]], never=[], codes=["СЦ-1"], reasons=["Транзит"], ordinary=[], signs=[], why="", limit="", twin="", same=False), **kw}


def answer(scores=None, findings=(), links=(), simple=(), reasons=None):
    s = {"a": 0.0, "b": 0.0, "c": 0.0, **(scores or {})}
    return dict(accepted=True, rows=3, v9=dict(retro=s, moment=s, reason=reasons or {}), m10=[dict(code=c, verdict=v, steps=list(o), ordinary=list(u), refusals=[], traced=True) for c, v, o, u in findings],
                links=[[*x, "PROBABLE_LINK", "medium"] for x in links], unknown_order=[], simple={"правило": list(simple)} if simple else {})


@pytest.mark.parametrize("kind,score,want", [("П", 70, "найдено"), ("П", 69.9, "замечено"), ("П", 40, "замечено"), ("П", 39.9, "пропущено"), ("О", 70, "ложная тревога"), ("О", 40, "лишнее внимание"), ("О", 39, "тихо"), ("Н", 70, "вывод без данных"), ("Н", 0, "тихо")])
def test_rev9_words(kind, score, want): assert judge.one(label(kind), answer({"a": score}))["v9"]["outcome"] == want


@pytest.mark.parametrize("kind,findings,want", [
    ("П", [("СЦ-1", "strong", "ab", ())], "найдено"), ("П", [("СЦ-1", "flag", "ab", ())], "замечено"), ("П", [("СЦ-3", "strong", "ab", ())], "под другим названием"), ("П", [("СЦ-1", "ordinary", "ab", ("x",))], "принято за обычное"),
    ("П", [("СЦ-1", "refused", "ab", ())], "отказ от вывода"), ("П", [("СЦ-1", "strong", "c", ())], "пропущено"), ("П", [], "пропущено"),
    ("О", [("СЦ-7", "strong", "c", ())], "ложная тревога"), ("О", [("СЦ-1", "flag", "ab", ())], "лишнее внимание"), ("О", [("СЦ-1", "ordinary", "ab", ("x",))], "объяснено"), ("О", [], "тихо"),
    ("Н", [("СЦ-1", "refused", "ab", ())], "верный отказ"), ("Н", [("СЦ-1", "flag", "ab", ())], "вывод без данных"), ("Н", [], "тихо")])
def test_m10_words(kind, findings, want): assert judge.one(label(kind), answer(findings=findings))["m10"]["outcome"] == want


def test_a_finding_outside_the_story_is_noise_and_not_a_success():
    x = judge.one(label(), answer({"c": 90}, [("СЦ-1", "strong", "c", ())])); assert x["v9"]["outcome"] == x["m10"]["outcome"] == "пропущено" and x["v9"]["noise"] == ["c"] and x["m10"]["noise"] == ["c"]


def test_chain_and_links_are_counted_with_their_totals():
    x = judge.one(label(never=[["b", "a"]]), answer({"a": 80}, [("СЦ-1", "strong", "ac", ())], links=[("a", "b"), ("b", "a")]))
    assert x["v9"]["chain"] == [1, 2] and x["m10"]["chain"] == [1, 2] and x["m10"]["foreign"] == ["c"] and x["links"] == dict(found=1, expected=1, impossible=1, extra=0)



def test_a_missing_link_is_not_counted_in_the_totals():
    assert judge.one(label(links=[["a", "b"], ["b", "c"]]), answer(links=[("a", "b")]))["links"]["found"] == 1


def test_explanation_is_judged_by_the_leading_reason_of_the_top_operation():
    assert judge.one(label(), answer({"a": 80}, reasons={"a": "Транзит: …"}))["v9"]["explained"] is True
    assert judge.one(label(), answer({"a": 80}, reasons={"a": "Нетипичная сумма: …"}))["v9"]["explained"] is False
    assert judge.one(label(), answer())["v9"]["explained"] is None


def test_no_percentages_and_no_precision_words():
    text = (ROOT / "benchmark/results/report.md").read_text(encoding="utf-8").lower()
    assert "независимая проверка ещё не состоялась" in text and "precision и recall не посчитаны" in text


def test_expectations_are_locked_and_any_change_is_seen(tmp_path):
    home = tmp_path / "b"; shutil.copytree(ROOT / "benchmark", home, ignore=shutil.ignore_patterns("__pycache__", "results", "blind")); assert lock.problems(home) == []
    f = home / "labels.json"; f.write_bytes(f.read_bytes().replace("П".encode(), "О".encode(), 1)); assert lock.problems(home) == ["labels.json: изменён"]
    next((home / "input").glob("*.csv")).unlink(); assert len(lock.problems(home)) == 2
    with pytest.raises(FileExistsError): lock.write(home)


def test_the_engine_never_sees_labels_and_repeats_itself():
    raw = (ROOT / "benchmark/input/TY01-P1.csv").read_bytes(); a, b = engines.answer(raw), engines.answer(raw); assert a == b
    assert "labels" not in (ROOT / "benchmark/engines.py").read_text(encoding="utf-8").replace("# labels", "")


def test_indistinguishable_twins_are_really_the_same_file():
    labels = json.loads((ROOT / "benchmark/labels.json").read_text(encoding="utf-8")); same = [x for x in labels if x["same"]]; assert len(same) >= 8
    for x in same: assert (ROOT / f"benchmark/input/{x['id']}.csv").read_bytes() == (ROOT / f"benchmark/input/{x['twin']}.csv").read_bytes()


@pytest.fixture
def package(tmp_path):
    work = tmp_path / "author"; work.mkdir(); shutil.copy(ROOT / "benchmark/input/TY01-P1.csv", work / "S01.csv")
    ids = [x for x in json.loads((ROOT / "benchmark/labels.json").read_text(encoding="utf-8")) if x["id"] == "TY01-P1"][0]["pattern"]
    (work / "labels.json").write_text(json.dumps(dict(author="проверка формата", wrote_the_rules=False, cases=[dict(id="S01", kind="П", title="пример", why="пример", pattern=ids)]), ensure_ascii=False), encoding="utf-8")
    return work, tmp_path / "package"


def test_blind_package_keeps_labels_apart_until_answers_are_fixed(package, tmp_path):
    work, box = package; blind.seal(work, box); assert not list(box.glob("*label*")) and "П" not in (box / "SEAL.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="ответы ещё не записаны"): blind.open_(box, work / "labels.json")
    blind.answer(box); first = (box / "answers.json").read_bytes()
    with pytest.raises(FileExistsError): blind.answer(box)
    assert blind.open_(box, work / "labels.json")["cases"][0]["m10"]["outcome"] in ("найдено", "замечено") and (box / "answers.json").read_bytes() == first


def test_blind_package_refuses_changes(package):
    work, box = package; blind.seal(work, box); shutil.copy(work / "labels.json", box / "labels.json")
    with pytest.raises(ValueError, match="разметк"): blind.answer(box)
    (box / "labels.json").unlink(); blind.answer(box); good = (work / "labels.json").read_bytes(); (work / "labels.json").write_bytes(good.replace("П".encode(), "О".encode()))
    with pytest.raises(ValueError, match="не та разметка"): blind.open_(box, work / "labels.json")
    (work / "labels.json").write_bytes(good); (box / "S01.csv").write_bytes((box / "S01.csv").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="изменён"): blind.open_(box, work / "labels.json")


def test_official_files_are_not_touched():
    assert sha((ROOT / "results.csv").read_bytes()).startswith("80a5870691b8")


def test_every_code_of_the_specification_is_accounted_for():
    from benchmark.coverage import PLAN, missing
    want = {f"TS-{k:02d}" for k in range(1, 40)} | {f"TS-R{k}" for k in range(1, 11)} | {f"TS-F{k}" for k in range(1, 10)} | {f"TS-{a}{k}" for a in "OTD" for k in range(1, 9)}
    assert set(PLAN) == want and missing(ROOT) == []
