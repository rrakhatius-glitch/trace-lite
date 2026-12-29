"""126 испорченных и пограничных файлов аудита и ещё 13. Ожидание записано по ANALYTICAL_MODULE_SPEC 3.4–3.8 до запуска.

Первый запуск разошёлся в 7 файлах из 139, и во всех ошибалось ожидание, а не программа. В шести я забыл правило IN-T14:
связанные операции одной секунды получают отметку «порядок неизвестен». В седьмом («лишние три нуля») сумма больше обычной
в 2 раза, а не в 1000: в файле всего две операции, и их медиана — 500 500 ₸.

«-» — файл отклонён, «+» — принят. Дальше точный набор кодов замечаний; IN-F19 (одна операция), IN-N01 (пробелы по краям)
и IN-T11 (позже дня запуска, зависит от календаря) здесь не перечисляются: у них свои тесты. Сами файлы — в research/…/bad_cases.py."""
import importlib.util

import pytest

from official_file import ROOT
from trace_aml import analyze_bytes, pipeline
from trace_aml.scoring import score_bytes

_path = ROOT / "research/FINAL_SYSTEM_DESIGN/reproducibility/scripts/bad_cases.py"
_spec = importlib.util.spec_from_file_location("bad_cases", _path); _module = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_module)
FILES = _module.C
SIDE = {"IN-F19", "IN-N01", "IN-T11"}

EXPECTED = """
кодировка: + | - F04 | - F03 | - F06 | - F05 | - F06
строение: - F01 | - F01 | - F01 | - F08 | - F09 | - F10 | - F11 | + O02 | + F13 | - F10 | - F14 | - F14 | - F14 | + | - A08 O05 | + | + | - F16 | - F17 | - F17 | +
сумма: - A01 | - A03 | - A03 | + | - A01 | - A02 | - A12 | - A08 | - A08 | - A08 | - A08 | - A10 | - A11 | - A11 | - A11 | + | - A12 | + | - A13 | - A04 | - A07 | - A09 | - A09 | - A09 | - A09 | - A05 | - A06 | - A06 | - A08 | - A08
время: + | + T02 | - T05 | + T04 | - T03 | - T03 | - T03 | - T07 | - T07 | - T07 | - T08 | - T08 | - T09 | - T09 | - T09 | + | - T09 | - T10 | - T10 | - T10 | + T12 | - T09 | + D01 T14 | +
ID: - I01 | - I01 | + I06 | - I01 | - I02 | + I06 | + I10 | + I10 | + I10 | + I10 | - I04 | + I10 | - I03 | - I04 | + | + | + | - I05 | - I05
счёт: + I08 | + I07 | - I05 | + I12 | - I02 | - I09 | + I10
дубли: + D01 T14 | + D03 T14 | + D02 T14 | + D03 | + D02 T02 T14
возраст: + Y01 | + Y01 | + | + Y01 | + Y02 | + Y02 | + Y03 | + Y05 | + Y01
прочее: + O01 | + O02 | + O01 | - O03 | - F18
Unicode: + I07 | - I05 | + | - I05 | - I05 | +
сумма: + | - A03 | - A04
время: - T03 | - T07
прочее: + I10 | + D01 T14
"""


def expected():
    out = []
    for line in EXPECTED.strip().splitlines():
        group, cells = line.split(": ", 1)
        for cell in cells.split("|"): decision, *codes = cell.split(); out.append((group, decision == "+", {f"IN-{c}" for c in codes}))
    return out


ROWS = [(f"{n:03d} {name[:40]}", group, name, raw, want) for n, ((group, name, raw), want) in enumerate(zip(FILES, expected(), strict=True), 1)]


def test_the_set_is_whole():
    assert len(FILES) == 139 and sum(1 for _ in ROWS) == 139 and [r[1] for r in ROWS] == [r[4][0] for r in ROWS]


@pytest.mark.parametrize("group,name,raw,want", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_bad_file_gets_the_expected_answer(group, name, raw, want):
    run = analyze_bytes(raw); codes = {i.code for i in run.validation.issues + (run.quality.issues if run.quality else ())} - SIDE
    assert (run.accepted, codes) == want[1:]
    if not run.accepted: assert run.dataset is None and run.scenarios is None and all(i.message and i.recommendation for i in run.validation.issues)


@pytest.mark.parametrize("raw", [r[3] for r in ROWS if not r[4][1]], ids=[r[0] for r in ROWS if not r[4][1]])
def test_refused_file_never_reaches_any_core(raw, monkeypatch):
    def reached(*a, **k): raise AssertionError("отклонённые данные дошли до расчёта")
    monkeypatch.setattr(pipeline.m02, "normalize", reached); monkeypatch.setattr("trace_aml.scoring.analyze", reached)
    assert not analyze_bytes(raw).accepted
    s = score_bytes(raw); assert s.result is None and s.passport["status"] == "rejected"


@pytest.mark.parametrize("raw", [r[3] for r in ROWS if r[4][1]], ids=[r[0] for r in ROWS if r[4][1]])
def test_accepted_file_is_scored_without_failure(raw):
    s = score_bytes(raw); scores = s.result.transactions
    assert len(scores) == s.passport["file"]["rows"] and scores.retro.between(0, 100).all() and scores.moment.between(0, 100).all()
