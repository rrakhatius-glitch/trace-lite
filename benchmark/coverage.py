"""Каталог TS из ANALYTICAL_MODULE_SPEC (раздел 14), RISK_ENGINE_SPEC (5.5) и 8.10: чем закрыт каждый код.

t — тесты «файл::функция», s — сценарии стенда, wait — чего ещё нет. Есть wait и нет t, s — записано только ожидание."""
from __future__ import annotations

import json
from pathlib import Path

_T = lambda *t, **k: dict(t=t, **k)
_S = lambda *s, **k: dict(s=s, **k)
_CASES = "m10_scenarios::test_case_matches_expectation_written_before_code"
PLAN = {
    "TS-01": _T("m01_validation::test_bad_file_is_refused_with_reason"), "TS-02": _T("m01_validation::test_bad_value_is_refused_with_place", "m01_validation::test_repeated_id_names_every_line"),
    "TS-03": _T("bad_files::test_refused_file_never_reaches_any_core", "app_screen::test_every_bad_file_on_the_screen"), "TS-04": _T("bad_files::test_accepted_file_is_scored_without_failure"),
    "TS-05": _T("scoring::test_formula_id_stops_the_export", "app_screen::test_formula_id_stops_the_download_but_not_the_screen"), "TS-06": _T("m03_quality::test_opening_balance"),
    "TS-07": _T("m05_transaction::test_unusual_and_usual_large_amount"), "TS-08": _T("m05_transaction::test_unusual_and_usual_large_amount"), "TS-09": _T("m05_transaction::test_first_operation_has_nothing_to_compare_with"),
    "TS-10": dict(wait="M07 не построен: ожидание — перемена с шестого дня даёт CUSUM больше 5"), "TS-11": _T("m05_transaction::test_awakening_on_synthetic_data", s=("TY06-P1",)),
    "TS-12": _T("m05_transaction::test_account_seen_first_in_the_middle_is_not_awake", s=("TY06-N1",)), "TS-13": _T("flow_ledger::test_examples_ts_f", wait="M08 не построен: порядок времени проверен только на связях M09"),
    "TS-14": _T("m09_flow::test_limits_are_said_aloud", wait="M08 не построен: оговорка о неполном поиске проверена только в M09"), "TS-15": _S("TS-15"),
    "TS-16": _S("TS-16"), "TS-17": _T("step1_lookalikes::test_known_false_alarm_is_recorded", s=("TY04-H2", "TY08-H2", "TY02-H1")), "TS-18": _S("TY01-H3", wait="M11 не построен; проверена редакция 9"),
    "TS-19": _T("step1_known_defects::test_defect_is_present", wait="M11 не построен; у редакции 9 резкие края записаны как дефект"), "TS-20": _T("m05_transaction::test_no_future_is_used", "step1_interaction::test_moment_equals_file_cut_at_that_moment", "m10_moment::test_random_moment_equals_the_file_that_ends_there"),
    "TS-21": _T("step1_interaction::test_order_and_names_do_not_matter", "m10_scenarios::test_row_order_ids_and_account_names_do_not_matter"), "TS-22": _T("m12_checks::test_ten_forgeries"),
    "TS-23": _T("m13_cases::test_every_other_move_is_refused_and_logged"), "TS-24": _T("m13_cases::test_same_family_counts_once_and_context_never_supports_suspicion"), "TS-25": _T("m13_cases::test_investigation_stops_at_the_missing_balance_and_says_what_to_ask"),
    "TS-26": _T("m15_assistant::test_command_inside_an_account_id_is_only_an_alias"), "TS-27": _T("m15_assistant::test_invented_details_do_not_pass"), "TS-28": _T("scoring::test_official_file_gives_the_approved_bytes"),
    "TS-29": _T("app_screen::test_official_numbers_and_downloads", "app_screen::test_cards_of_the_official_file"), "TS-30": _T("bad_files::test_bad_file_gets_the_expected_answer", "m01_validation::test_bad_file_is_refused_with_reason"),
    "TS-31": _T("bad_files::test_bad_file_gets_the_expected_answer", "m01_validation::test_bad_value_is_refused_with_place"), "TS-32": _T("bad_files::test_bad_file_gets_the_expected_answer", "m02_normalization::test_time_has_one_form_and_no_guessed_zone"),
    "TS-33": _T("bad_files::test_bad_file_gets_the_expected_answer", "m02_normalization::test_accounts_that_look_alike_are_not_merged"), "TS-34": _T("bad_files::test_bad_file_gets_the_expected_answer", "m03_quality::test_inserted_defect_is_found"),
    "TS-35": _T("safe_text::test_markdown_marks_are_escaped_and_text_is_kept", "app_screen::test_foreign_text_is_literal_everywhere"), "TS-36": _T("m03_quality::test_official_file", "aml_compat_v9::test_official_scores_match_the_approved_file"),
    "TS-37": _T("flow_ledger::test_bounds_equal_the_union_of_all_possible_orders"), "TS-38": dict(s=tuple(f"S71-{k:02d}" for k in range(1, 72))), "TS-39": dict(run="shuffle.json"),
    "TS-R1": _S("TY02-E1"), "TS-R2": _S("TY02-P1"), "TS-R3": _S("TY02-P2"), "TS-R4": _S("TS-R4"), "TS-R5": _S("TS-R5"), "TS-R6": _S("TY02-P3"), "TS-R7": _S("TS-R7"), "TS-R8": _S("TS-R8"), "TS-R9": _S("TS-R9"), "TS-R10": _S("TS-R10"),
    "TS-F1": _T("flow_ledger::test_money_is_kept"), **{f"TS-F{k}": _T("flow_ledger::test_examples_ts_f") for k in range(2, 9)}, "TS-F9": _T("m09_flow::test_limits_are_said_aloud"),
    "TS-O1": _S("TY02-P3"), "TS-O2": _S("TY04-B1"), "TS-O3": _S("TY06-P1"), "TS-O4": _S("S71-34", wait="ОП-4 — только пояснение к цепочке"), "TS-O5": _S("TY01-B1", wait="ОП-5 — мягкий край К1, будет в M11"), "TS-O6": _S("S71-45", wait="ОП-6 отклонён спецификацией"), "TS-O7": _S("TY07-P1"), "TS-O8": _S("S71-62"),
    "TS-T1": _S("TY02-E1", "TS-R5"), "TS-T2": _S("TY04-E1"), "TS-T3": _S("TY06-E1"), "TS-T4": _S("S71-38"), "TS-T5": _S("TY01-E1"), "TS-T6": _S("TY03-E1"), "TS-T7": _S("TY07-E1"), "TS-T8": _T(_CASES),
    "TS-D1": _S("TY02-H1"), "TS-D2": _S("TY04-H1"), "TS-D3": _S("TY06-H1"), "TS-D4": _S("S71-37"), "TS-D5": _S("S71-44"), "TS-D6": _S("S71-47"), "TS-D7": _S("TY07-H1"), "TS-D8": _S("S71-68"),
}


def missing(root: Path) -> list[str]:
    """Ссылки, за которыми ничего нет: теста нет в файле, сценария нет в каталоге, замера нет в результатах."""
    ids, out = {x["id"] for x in json.loads((root / "benchmark/labels.json").read_text(encoding="utf-8"))}, []
    for code, x in PLAN.items():
        for ref in x.get("t", ()):
            f, name = ref.split("::"); path = root / f"tests_aml/test_{f}.py"
            if not path.exists() or f"def {name}(" not in path.read_text(encoding="utf-8"): out.append(f"{code}: нет теста {ref}")
        out += [f"{code}: нет сценария {s}" for s in x.get("s", ()) if s not in ids]
        if "run" in x and not (root / "benchmark/results" / x["run"]).exists(): out.append(f"{code}: нет замера {x['run']}")
    return out
