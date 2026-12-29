"""Механизм слепой проверки M08. Сценарии здесь свои: проверяется печать и сверка, а не точность M08."""
import json

import pytest

from benchmark import blind_net as b
from rulekit import H, rows, to_bytes

OPS = [(0, "P1", "M", 200_000, "a"), (60, "M", "C1", 198_000, "b"), (72 * H, "P2", "M", 300_000, "c"), (72 * H + 3600, "M", "C2", 297_000, "d")]


def work(tmp_path, claims, **more):
    d = tmp_path / "author"; d.mkdir(); (d / "S01.csv").write_bytes(to_bytes(rows(OPS)))
    (d / "labels.json").write_text(json.dumps(dict(author="проверка механизма", wrote_the_rules=True, cases=[dict(id="S01", topic=1, title="два клиента", why="разные стороны", claims=claims)], **more), ensure_ascii=False), encoding="utf-8"); return d


CLAIMS = [dict(ask="passes", account="M", expected="yes"), dict(ask="passes", account="C1", expected="yes"), dict(ask="could_reach", start="P1", end="C1", expected="yes"),
          dict(ask="could_reach", start="P2", end="C1", expected="unknown"), dict(ask="circle", accounts=["P1", "M", "C1"], expected=0), dict(ask="one_case", first=["a", "b"], second=["c", "d"], expected="no")]


def test_answers_come_first_and_each_claim_is_compared_openly(tmp_path):
    d, box = work(tmp_path, CLAIMS), tmp_path / "box"; b.seal(d, box); assert not list(box.glob("*label*"))
    with pytest.raises(ValueError, match="ещё не записаны"): b.open_(box, d / "labels.json")
    b.answer(box); x = b.open_(box, d / "labels.json"); got = [(c["said"], c["outcome"]) for c in x["cases"][0]["claims"]]
    assert x["independent"] is False and got[0] == ("yes", "совпало") and got[1] == ("no", "разошлось") and got[2] == ("yes", "совпало") and got[3][1] == "вывод без данных" and got[4] == (0, "совпало") and "accuracy" not in json.dumps(x)
    assert "НЕ НЕЗАВИСИМАЯ" in b.text(x) and "независимая проверка" not in b.text(x).lower().replace("не независимая проверка", "")


def test_changed_labels_or_files_and_second_run_are_refused(tmp_path):
    d, box = work(tmp_path, CLAIMS), tmp_path / "box"; b.seal(d, box); b.answer(box)
    with pytest.raises(FileExistsError): b.answer(box)
    p = d / "labels.json"; p.write_text(p.read_text(encoding="utf-8").replace('"expected": "yes"', '"expected": "no"', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="не та разметка"): b.open_(box, p)


@pytest.mark.parametrize("claim", [dict(ask="passes", account="НЕТ", expected="yes"), dict(ask="passes", account="M", expected="maybe"), dict(ask="угадай", account="M", expected="yes"), dict(ask="one_case", first=["a"], second=["zzz"], expected="no")])
def test_unusable_labels_are_refused_before_sealing(tmp_path, claim):
    with pytest.raises(ValueError): b.seal(work(tmp_path, [claim]), tmp_path / "box")
