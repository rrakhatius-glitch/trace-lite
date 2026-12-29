"""Контракты передачи данных. Основа — C-01…C-12 из MASTER_AML_ARCHITECTURE, раздел 7.

Каждый контракт — неизменяемый класс и описание полей в CONTRACTS: тип, обязательность, ограничение, происхождение.
check() проверяет запись по этому описанию. Новые необязательные поля повышают младшую версию.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Iterable

ERROR, WARNING, INFO = "error", "warning", "info"
ID_RE = re.compile(r"^(ds|run)_[0-9a-f]{16}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d{6})?$")
MAX_MINOR = 10 ** 14                                 # 10^12 ₸ в тиынах


@dataclass(frozen=True, slots=True)
class Issue:
    """Одно замечание к входным данным. Для файла в целом line и field пусты."""
    code: str
    severity: str
    message: str
    recommendation: str
    line: int | None = None
    field: str | None = None
    value: str | None = None


@dataclass(frozen=True, slots=True)
class Transform:
    """Преобразование одного значения: что было, что стало, по какому правилу."""
    field: str
    rule: str
    before: str
    after: str | None


@dataclass(frozen=True, slots=True)
class Transaction:
    """C-01. Каноническая операция. raw хранит значения файла без изменений."""
    dataset_id: str
    transaction_id: str
    ts_raw: str
    ts_local: str
    ts_precision: str
    tz_status: str
    sender_account_id: str
    receiver_account_id: str
    amount_minor: int
    currency: str
    currency_source: str
    sender_age_days: float | None
    channel: str | None
    city: str | None
    quality_flags: tuple[str, ...]
    source_line: int
    time_group: int
    raw: dict[str, str]
    transforms: tuple[Transform, ...] = ()


@dataclass(frozen=True, slots=True)
class AnalyticalResult:
    """C-02. Один показатель с происхождением. value пусто тогда и только тогда, когда status не ok."""
    result_id: str
    run_id: str
    module_id: str
    formula_id: str
    subject_type: str
    subject_id: str
    metric: str
    value: float | int | None
    unit: str
    status: str
    signal_family: str
    claim_type: str
    source_transaction_ids: tuple[str, ...]
    source_account_ids: tuple[str, ...]
    time_from: str
    time_to: str
    missing: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    time_slice: str = "retro"
    cut_ts: str | None = None
    contract_version: str = "1.0-draft"
    lower: float | int | None = None
    upper: float | int | None = None
    uncertainty_kind: str | None = None


@dataclass(frozen=True, slots=True)
class ScenarioFinding:
    """C-02.scenario. Гипотеза M10 о форме группы операций. Полей «балл» и «риск» нет намеренно."""
    finding_id: str
    result_id: str
    dataset_id: str
    run_id: str
    code: str
    title: str
    typology: str
    signal_family: str
    claim_type: str
    time_slice: str
    cut_ts: str | None
    completed_by: tuple[str, ...]
    first_seen: tuple[str, ...]
    subject_type: str
    subject_id: str
    verdict: str
    verdict_reason: str
    steps: tuple[dict, ...]
    account_ids: tuple[str, ...]
    time_from: str
    time_to: str
    conditions: tuple[dict, ...]
    facts: tuple[dict, ...]
    ordinary: tuple[dict, ...]
    refusals: tuple[str, ...]
    alternatives: tuple[str, ...]
    refutes: tuple[str, ...]
    assumptions: tuple[dict, ...]
    history: dict
    numbers: dict
    path_ids: tuple[str, ...]
    link_ids: tuple[str, ...]
    link_level: str | None
    truncated: bool
    origin_key: str
    limitations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AccountProfile:
    """C-03. Облик счёта: что для него обычно. Показатель без данных пуст, причина — в missing."""
    profile_id: str
    dataset_id: str
    run_id: str
    account_id: str
    time_slice: str
    cut_ts: str | None
    period_from: str
    period_to: str
    age_days: float | None
    age_source: str | None
    newness: float | None
    n_in: int
    n_out: int
    sum_in: int
    sum_out: int
    median_in: float | None
    median_out: float | None
    mad_log_out: float | None
    active_days: int
    median_gap_h: float | None
    max_gap_h: float | None
    night_share: float | None
    last_seen: str | None
    n_payers: int
    n_payees: int
    new_payees_share: float | None
    repeat_pairs: int
    hhi_in: float | None
    hhi_out: float | None
    pass_through: float | None
    median_hold_h: dict | None
    b0_min: int
    dormancy_ratio: float | None
    dormancy_txn: str | None
    sum_after_gap: int | None
    counterparty_overlap: float | None
    activity_change: float | None
    change_point_ts: str | None
    roles: tuple | None
    neighbors_1: tuple | None
    scheme_ids: tuple | None
    risk_v9_as_of: float | None
    risk_v9_retro: float | None
    case_ids: tuple | None
    decisions: tuple | None
    history_status: str
    history_status_in: str
    missing: dict
    limitations: tuple[str, ...]
    source_transaction_ids: tuple[str, ...]
    origin: dict


@dataclass(frozen=True, slots=True)
class FlowLink:
    """C-04.link. Возможная связь входа и выхода одного счёта. Границы — в тиынах."""
    link_id: str
    account_id: str
    in_txn: str
    out_txn: str
    in_time: str
    out_time: str
    in_minor: int
    out_minor: int
    delay_s: float
    ratio: float
    compatibility: float
    flow_lower: int                 # объём, связанный при всех допустимых вариантах
    flow_upper: int                 # наибольший возможный объём
    flow_uncertain: int             # объём, который зависит от варианта: upper − lower
    scenario: dict                  # те же границы при наименьшем возможном начальном остатке
    conventions: dict | None        # FIFO, LIFO, пропорция при том же остатке
    link_level: str
    confidence: str
    rivals: tuple[str, ...]         # другие совместимые входы для этого выхода
    same_time_in: tuple[str, ...]   # входы, одновременные с этим
    group_bounds: tuple[int, int] | None
    reasons: tuple[str, ...]
    time_slice: str = "retro"
    cut_ts: str | None = None
    basis: dict | None = None       # по каким операциям собрана версия; пусто — по всему файлу


@dataclass(frozen=True, slots=True)
class FlowPath:
    """C-04. Возможный путь денег: операции, связи, границы, другие объяснения. Не доказывает передачу тех же денег."""
    path_id: str
    dataset_id: str
    run_id: str
    time_slice: str
    kind: str
    source_txn_ids: tuple[str, ...]
    target_txn_ids: tuple[str, ...]
    intermediate_account_ids: tuple[str, ...]
    steps: tuple[dict, ...]
    link_ids: tuple[str, ...]
    time_from: str
    time_to: str
    duration_s: float
    in_minor: int
    out_minor: int
    passed_share: float
    retained_shares: tuple[float, ...]
    flow_lower: int
    flow_upper: int
    flow_uncertain: int
    scenario: dict
    allocation_model: str
    conventions: dict | None
    strength: float
    link_level: str
    confidence: str
    assumptions: dict
    alternatives: tuple[str, ...]
    explanations: tuple[dict, ...]
    breaks: tuple[str, ...]
    reasons: tuple[str, ...]
    limitations: tuple[str, ...]
    origin: dict
    return_upper: float | None = None
    return_prorata: float | None = None
    truncated: bool = False
    timing: dict | None = None
    cut_ts: str | None = None
    basis: dict | None = None       # по каким операциям собрана версия; пусто — по всему файлу


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    """C-05. Экспертный балл очерёдности проверки, а не вероятность преступления."""
    assessment_id: str
    run_id: str
    engine: str
    time_slice: str
    subject_type: str
    subject_id: str
    score: float | None
    level: str
    family_strengths: dict[str, float]
    lower: float | None
    upper: float | None
    reasons: tuple[dict, ...]
    counter_signals: tuple[str, ...]
    analyst_flags: tuple[str, ...]
    data_sufficiency: str
    official: bool


@dataclass(frozen=True, slots=True)
class Evidence:
    """C-06. Доказательство: одно утверждение с входом, методом, пределами и источниками. Содержание не меняется никогда.

    verification — верны ли ссылки и расчёт; currency — относится ли запись к текущему анализу; data_quality — замечания к строкам;
    uncertainty — чего модель определить не может. Это четыре разных сведения, общего показателя уверенности нет."""
    evidence_id: str
    content_hash: str
    claim_key: str
    route_id: str | None
    calc_id: str | None
    kind: str
    contract_version: str
    statement: str
    claim_type: str
    subject_type: str
    subject_id: str
    metric: str | None
    unit: str | None
    value_status: str | None
    model: str | None
    siblings: tuple[dict, ...]
    value: float | int | None
    lower: float | int | None
    upper: float | int | None
    raw: dict[str, str] | None
    dataset_id: str
    time_from: str
    time_to: str
    operations: dict[str, tuple[str, ...]]
    accounts: dict[str, tuple[str, ...]]
    scopes: tuple[dict, ...]
    time_slice: str | None
    cut_ts: str | None
    run_id: str | None
    module_id: str | None
    formula_id: str | None
    formula_version: str | None
    algo_version: str | None
    code_hash: str | None
    params_hash: str | None
    environment_hash: str | None
    method_hash: str | None
    rows_hash: str | None
    input_hash: str | None
    sources: tuple[dict, ...]
    document_id: str | None
    signal_family: str
    origin_key: str
    data_key: str
    countable: bool
    countable_reason: str
    limitations: tuple[str, ...]
    uncertainty: tuple[dict, ...]
    missing: tuple[str, ...]
    alternatives: tuple[str, ...]
    assumptions: tuple[dict, ...]
    data_quality: tuple[dict, ...]
    confidence: str | None
    confidence_scope: str | None
    confidence_basis: str | None
    verification: dict
    currency: dict
    created_at: str
    reason_created: str


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """C-12. Запись журнала. prev_hash связывает её с предыдущей."""
    event_id: str
    ts: str
    actor_type: str
    actor_id: str
    action: str
    object_type: str
    object_id: str
    object_version: str
    before_hash: str | None
    after_hash: str | None
    reason: str
    prev_hash: str


@dataclass(frozen=True)
class Hypothesis:
    """C-07. Версия происходящего. Статус считает код по таблице AI_INVESTIGATION_SPEC, 5.3."""
    hypothesis_id: str
    investigation_id: str
    version: int
    episode: str
    type: str
    statement: str
    supporting: tuple[str, ...]
    contradicting: tuple[str, ...]
    missing: tuple[str, ...]
    families_for: tuple[str, ...]
    families_against: tuple[str, ...]
    decisive: bool
    confidence: str | None
    uncertainty: str
    status: str
    refuted_by: str
    next_checks: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    """C-08. Дело. Собирается из событий журнала; отдельно не хранится."""
    case_id: str
    version: int
    status: str
    title: str
    priority: dict
    focus_accounts: tuple[str, ...]
    account_ids: tuple[str, ...]
    accounts: tuple[dict, ...]
    transaction_ids: tuple[str, ...]
    episodes: tuple[dict, ...]
    related: tuple[dict, ...]
    dataset_id: str
    run_id: str
    created_by: str
    created_at: str
    assignee: str | None
    goal: str | None
    plan: tuple[str, ...]
    checks: tuple[dict, ...]
    evidence: tuple[dict, ...]
    hypotheses: tuple[dict, ...]
    requests: tuple[dict, ...]
    answers: tuple[dict, ...]
    joint: dict | None
    comments: tuple[dict, ...]
    decisions: tuple[dict, ...]
    rounds: int
    stop_reason: str | None
    last_reason: str
    advice: dict | None = None
    reports: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Spec:
    type: tuple[type, ...]
    required: bool
    rule: str
    origin: str
    ok: Callable[[Any], bool] = lambda v: True


@dataclass(frozen=True)
class Contract:
    code: str
    name: str
    version: str
    purpose: str
    producers: str
    consumers: str
    status: str
    model: type | None = None
    fields: dict[str, Spec] | None = None


def _s(rule, origin, ok=lambda v: bool(v), required=True):
    return Spec((str,), required, rule, origin, ok)


def _in(*names):
    return lambda v: v in names


_LIST = (tuple, list)
_number = lambda v: not isinstance(v, bool)
_account = lambda v: 1 <= len(v) <= 64
_ts = lambda v: bool(TS_RE.match(v))
_id = lambda v: bool(ID_RE.match(v))
SLICES, SUBJECTS = ("as_of", "retro"), ("transaction", "account", "path", "network", "dataset")
FAMILIES = ("FLOW", "TEMPO", "STRUCT", "AMOUNT", "DORMANCY", "CONTEXT", "QUALITY")

C01 = {
    "dataset_id": _s("ds_ и 16 шестнадцатеричных знаков", "SHA-256 исходного файла", _id),
    "transaction_id": _s("1–64 знака, уникален в наборе", "колонка transaction_id", _account),
    "ts_raw": _s("как в файле", "колонка timestamp"),
    "ts_local": _s("ГГГГ-ММ-ДД ЧЧ:ММ:СС[.дробь]", "M02 из ts_raw", _ts),
    "ts_precision": _s("minute, second, subsecond", "M02 из записи времени", _in("minute", "second", "subsecond")),
    "tz_status": _s("unknown: пояс в файле не указан и не угадывается", "M02", _in("unknown")),
    "sender_account_id": _s("1–64 знака", "колонка sender_account", _account),
    "receiver_account_id": _s("1–64 знака", "колонка receiver_account", _account),
    "amount_minor": Spec((int,), True, "целые тиыны, 1…10^14", "M02 из amount", lambda v: _number(v) and 0 < v <= MAX_MINOR),
    "currency": _s("KZT", "допущение: в файле колонки нет", _in("KZT")),
    "currency_source": _s("assumed", "M02", _in("assumed")),
    "sender_age_days": Spec((int, float), False, "0…36525; пусто — неизвестен", "колонка sender_account_age_days", lambda v: 0 <= v <= 36525),
    "channel": _s("до 100 знаков", "колонка channel", lambda v: 0 < len(v) <= 100, False),
    "city": _s("до 100 знаков", "колонка city", lambda v: 0 < len(v) <= 100, False),
    "quality_flags": Spec(_LIST, True, "коды IN-…, может быть пустым", "M01", lambda v: all(x.startswith("IN-") for x in v)),
    "source_line": Spec((int,), True, "строка файла, где началась запись", "M01", lambda v: v >= 2),
    "time_group": Spec((int,), True, "внутри группы порядок операций неизвестен", "M02", lambda v: v >= 0),
    "raw": Spec((dict,), True, "восемь исходных значений без изменений", "M01", lambda v: len(v) == 8),
    "transforms": Spec(_LIST, False, "изменённые значения", "M02"),
}
C02 = {
    "contract_version": _s("старшая версия 1", "код", lambda v: v.startswith("1.")),
    "result_id": _s("res_…", "хэш run_id, формулы, объекта и показателя", lambda v: v.startswith("res_")),
    "run_id": _s("run_…", "MASTER, 6.5", _id),
    "module_id": _s("M03, M05…", "код", lambda v: bool(re.match(r"^M\d\d$", v))),
    "formula_id": _s("F-…", "код"),
    "time_slice": _s("as_of, retro", "запуск", _in(*SLICES)),
    "cut_ts": _s("граница среза", "запуск", _ts, False),
    "subject_type": _s(", ".join(SUBJECTS), "код", _in(*SUBJECTS)),
    "subject_id": _s("ID объекта", "C-01"),
    "metric": _s("имя показателя", "код"),
    "value": Spec((int, float), False, "пусто ⇔ status ≠ ok", "расчёт", _number),
    "unit": _s("единица", "код"),
    "status": _s("ok, insufficient_data, not_applicable", "расчёт", _in("ok", "insufficient_data", "not_applicable")),
    "signal_family": _s(", ".join(FAMILIES), "код", _in(*FAMILIES)),
    "source_transaction_ids": Spec(_LIST, True, "операции, из которых получено значение", "расчёт"),
    "source_account_ids": Spec(_LIST, True, "счета", "расчёт"),
    "time_from": _s("начало", "C-01", _ts), "time_to": _s("конец", "C-01", _ts),
    "claim_type": _s("вид утверждения", "код", _in("fact", "metric", "hypothesis", "interpretation", "verified_result", "unknown")),
    "missing": Spec(_LIST, True, "чего не хватило", "расчёт"), "limitations": Spec(_LIST, True, "оговорки", "расчёт"),
    "lower": Spec((int, float), False, "нижний предел", "расчёт", _number), "upper": Spec((int, float), False, "верхний предел", "расчёт", _number),
    "uncertainty_kind": _s("order_unknown: порядок одновременных операций неизвестен", "расчёт", _in("order_unknown"), False),
}
LEVELS = ("OBSERVED", "PROBABLE_LINK", "COMPATIBLE_SEQUENCE", "CONFIRMED")
KINDS = ("transit", "split", "merge", "many_to_many", "chain", "return")
_minor = Spec((int,), True, "целые тиыны, не меньше 0", "расчёт", lambda v: _number(v) and v >= 0)
_share = Spec((int, float), True, "доля, не меньше 0", "расчёт", lambda v: _number(v) and v >= 0)
_unit = Spec((int, float), True, "0…1, мера совместимости, не вероятность", "F-FR-01", lambda v: _number(v) and 0 <= v <= 1)
_ids = Spec(_LIST, True, "ID операций", "C-01")
_texts = Spec(_LIST, True, "тексты", "M09")
_scenario = Spec((dict,), True, "opening, lower, upper при наименьшем начальном остатке", "F-FR-02")
_model = Spec((dict,), False, "fifo и lifo — диапазон, pro_rata — число; пусто, если не определено", "F-FR-02")
_level = _s(", ".join(LEVELS) + "; CONFIRMED требует документа", "раздел 8.1", _in(*LEVELS))
_trust = _s("high, medium, low", "F-FR-05", _in("high", "medium", "low"))
_count = Spec((int,), True, "целое, не меньше 0", "C-01", lambda v: _number(v) and v >= 0)
_part = lambda rule, origin: Spec((int, float), False, rule + "; пусто — причина в missing", origin, lambda v: _number(v) and 0 <= v <= 1)
_size = lambda rule, origin: Spec((int, float), False, rule + "; пусто — причина в missing", origin, lambda v: _number(v) and v >= 0)
_after = lambda who: Spec((int, float, str, tuple, list), False, f"пусто: заполняет {who}", who)
HISTORY = ("none", "short", "usable")
C03 = {
    "profile_id": _s("acc_…", "хэш run_id, счёта и среза", lambda v: v.startswith("acc_")), "dataset_id": _s("ds_…", "C-01", _id), "run_id": _s("run_…", "MASTER, 6.5", _id), "account_id": _s("1–64 знака", "C-01", _account),
    "time_slice": _s("as_of, retro", "запуск", _in(*SLICES)), "cut_ts": _s("момент среза, только у as_of", "запуск", _ts, False), "period_from": _s("начало файла", "C-01", _ts), "period_to": _s("конец файла или момент среза", "C-01", _ts),
    "age_days": Spec((int, float), False, "дни на конец периода; пусто — причина в missing", "sender_account_age_days", _number), "age_source": _s("колонка", "M06", required=False), "newness": _part("0…1, правило редакции 9; не риск", "M06"),
    "n_in": _count, "n_out": _count, "sum_in": _minor, "sum_out": _minor, "median_in": _size("тиыны", "M06"), "median_out": _size("тиыны", "M06"), "mad_log_out": _size("разброс log10 сумм", "F-TI-01"),
    "active_days": _count, "median_gap_h": _size("часы между исходящими", "M06"), "max_gap_h": _size("часы", "M06"), "night_share": _part("доля исходящих ночью, пояс неизвестен", "M06"), "last_seen": _s("последняя операция", "C-01", _ts, False),
    "n_payers": _count, "n_payees": _count, "new_payees_share": _part("доля операций новым получателям", "M06"), "repeat_pairs": _count, "hhi_in": _part("концентрация плательщиков", "F-AI-02"), "hhi_out": _part("концентрация получателей", "F-AI-02"),
    "pass_through": _part("меньшая сторона к большей", "F-AI-01"), "median_hold_h": Spec((dict,), False, "fifo, lifo — часы; fifo_seen_share, lifo_seen_share — доля расхода с видимым источником", "M06"), "b0_min": _minor,
    "dormancy_ratio": _size("наибольший перерыв к обычному", "F-AI-04"), "dormancy_txn": _s("операция после этого перерыва", "F-AI-04", required=False), "sum_after_gap": _size("тиыны за сутки после перерыва", "F-AI-04"),
    "counterparty_overlap": _part("доля общих контрагентов двух половин периода", "F-AI-05"), "activity_change": Spec((int, float), False, "log10 отношения расходов второй половины к первой", "F-BI-04", _number),
    "change_point_ts": _s("с какой операции сменилась обычная сумма расхода; пусто — причина в missing", "F-BI-03", _ts, False), "roles": _after("M08"), "neighbors_1": _after("M08"), "scheme_ids": _after("M10"), "risk_v9_as_of": _after("адаптер редакции 9"), "risk_v9_retro": _after("адаптер редакции 9"), "case_ids": _after("M13"), "decisions": _after("M13"),
    "history_status": _s("none 0–2, short 3–9, usable от 10 исходящих", "раздел 5.1", _in(*HISTORY)), "history_status_in": _s("то же для поступлений", "раздел 5.1", _in(*HISTORY)),
    "missing": Spec((dict,), True, "поле — причина пропуска", "M06"), "limitations": _texts, "source_transaction_ids": _ids, "origin": Spec((dict,), True, "module_id, version, formula_ids", "код"),
}
_basis = Spec((dict,), False, "accounts, until, excluded: операции этих счетов до момента until, кроме excluded; пусто — весь файл", "M10", lambda v: set(v) == {"rule", "accounts", "until", "excluded"} and v["rule"] == "accounts_until")
_version = {"cut_ts": _s("момент среза, только у as_of", "M10", _ts, False), "basis": _basis}
C04L = {
    "link_id": _s("lnk_…", "хэш run_id и операций", lambda v: v.startswith("lnk_")), "account_id": _s("счёт", "C-01"), "in_txn": _s("вход", "C-01"), "out_txn": _s("выход", "C-01"),
    "in_time": _s("время входа", "C-01", _ts), "out_time": _s("время выхода", "C-01", _ts), "in_minor": _minor, "out_minor": _minor,
    "delay_s": Spec((int, float), True, "больше 0", "F-FR-01", lambda v: v > 0), "ratio": _share, "compatibility": _unit,
    "flow_lower": _minor, "flow_upper": _minor, "flow_uncertain": _minor, "scenario": _scenario, "conventions": _model, "link_level": _level, "confidence": _trust,
    "rivals": _ids, "same_time_in": _ids, "group_bounds": Spec(_LIST, False, "границы общего потока из одновременных входов", "F-FR-02"), "reasons": _texts,
    "time_slice": _s("as_of, retro", "M10", _in(*SLICES)), **_version,
}
C04 = {
    "path_id": _s("flw_…", "хэш run_id, вида и операций", lambda v: v.startswith("flw_")), "dataset_id": _s("ds_…", "C-01", _id), "run_id": _s("run_…", "MASTER, 6.5", _id), "time_slice": _s("as_of, retro", "запуск", _in(*SLICES)),
    "kind": _s(", ".join(KINDS), "M09", _in(*KINDS)), "source_txn_ids": _ids, "target_txn_ids": _ids, "intermediate_account_ids": Spec(_LIST, True, "счета между началом и концом", "C-01"),
    "steps": Spec(_LIST, True, "txn_id, from, to, ts, amount_minor", "C-01", lambda v: len(v) >= 2), "link_ids": Spec(_LIST, True, "связи C-04.link", "M09"),
    "time_from": _s("начало", "C-01", _ts), "time_to": _s("конец", "C-01", _ts), "duration_s": Spec((int, float), True, "больше 0", "C-01", lambda v: v > 0), "in_minor": _minor, "out_minor": _minor,
    "passed_share": _share, "retained_shares": Spec(_LIST, True, "удержание по шагам, 1 − выход/вход", "F-FR-04"), "flow_lower": _minor, "flow_upper": _minor, "flow_uncertain": _minor, "scenario": _scenario,
    "allocation_model": _s("bounds: основной вывод — границы", "F-FR-02", _in("bounds")), "conventions": _model, "strength": _unit, "link_level": _level, "confidence": _trust,
    "assumptions": Spec((dict,), True, "opening_balance, balance_min, balance_strict, complete", "F-DQ-01"), "alternatives": Spec(_LIST, True, "path_id с общими операциями", "M09"),
    "explanations": Spec(_LIST, True, "другие объяснения: type, text, source_transaction_ids", "раздел 8.7"), "breaks": _texts, "reasons": _texts, "limitations": _texts,
    "origin": Spec((dict,), True, "module_id, version, formula_ids", "код"), "return_upper": Spec((int, float), False, "U, 0…1, только для возврата", "RISK_ENGINE, 5", lambda v: 0 <= v <= 1),
    "return_prorata": Spec((int, float), False, "P, 0…1, только для возврата", "RISK_ENGINE, 5", lambda v: 0 <= v <= 1), "truncated": Spec((bool,), True, "да — найдены не все маршруты", "F-FR-03"),
    "timing": Spec((dict,), False, "только у наборов: full_s, sync_s, weighted_s, collect_s, payout_s, compatibility; описание, не основание для балла", "FR-2, решение владельца 28.12.2026"),
    **_version,
}
C05 = {
    "assessment_id": _s("asm_…", "хэш"), "run_id": _s("run_…", "MASTER, 6.5", _id), "engine": _s("v9, v10c", "движок", _in("v9", "v10c")),
    "time_slice": _s("as_of, retro", "движок", _in(*SLICES)), "subject_type": _s("transaction, account", "движок", _in("transaction", "account")),
    "subject_id": _s("ID", "C-01"), "score": Spec((int, float), False, "0…100; пусто — недостаточно данных", "движок", lambda v: 0 <= v <= 100),
    "level": _s("Low, Medium, High, not_assessed", "движок", _in("Low", "Medium", "High", "not_assessed")),
    "family_strengths": Spec((dict,), True, "сила 0…1 по семействам", "движок"),
    "lower": Spec((int, float), False, "нижняя граница", "движок"), "upper": Spec((int, float), False, "верхняя граница", "движок"),
    "reasons": Spec(_LIST, True, "formula_id, strength, source_transaction_ids", "движок"),
    "counter_signals": Spec(_LIST, True, "что снизило оценку", "движок"), "analyst_flags": Spec(_LIST, True, "отметки без баллов", "движок"),
    "data_sufficiency": _s("sufficient, insufficient", "движок", _in("sufficient", "insufficient")),
    "official": Spec((bool,), True, "да только у v9 и retro утверждённого файла", "SHA-256 файла"),
}
C12 = {
    "event_id": _s("evt_…", "хэш"), "ts": _s("UTC, ISO 8601", "часы компьютера"), "actor_type": _s("human, system, ai", "запуск", _in("human", "system", "ai")),
    "actor_id": _s("без личных данных", "запуск"), "action": _s("действие", "код"), "object_type": _s("вид объекта", "код"), "object_id": _s("ID", "код"),
    "object_version": _s("версия", "код"), "before_hash": _s("SHA-256", "код", required=False), "after_hash": _s("SHA-256", "код", required=False),
    "reason": _s("причина", "код"), "prev_hash": _s("SHA-256 прошлой записи или 64 нуля", "журнал", lambda v: len(v) == 64),
}
EVIDENCE_KINDS = ("calculation", "source_row", "document", "analyst_note")
MODELS = ("single", "bounds", "fifo", "lifo", "pro_rata")
VALUE_STATUS = ("ok", "insufficient_data", "not_applicable")          # записи «не считалось» и «ошибка» не бывает: они хранятся отдельно, в absent_result
PRESENCE = (*VALUE_STATUS, "not_computed", "error")
OPERATION_ROLES = ("step", "history", "funding", "rival")
TECHNICAL, CURRENCY = ("pending", "verified", "rejected"), ("current", "not_current")
CONFIDENCE_SCOPES = ("link_compatibility",)                           # вероятности здесь нет: калибровать её не на чем
CHANGES = ("dataset_replaced", "input_changed", "algorithm_changed", "formula_changed", "params_changed", "source_result_changed", "slice_changed", "environment_changed", "value_changed", "gone")
_only = "только у calculation"
_hash = lambda who, need=False: _s("SHA-256" + ("" if need else "; " + _only), who, lambda v: len(v) == 64, need)
_opt = lambda rule, origin, ok=lambda v: bool(v): _s(rule, origin, ok, False)
_value = Spec((int, float), False, "деньги — целые тиыны; пусто, если status не ok или известны только пределы", "источник", _number)
_dicts = lambda rule, origin: Spec(_LIST, True, rule, origin, lambda v: all(isinstance(x, dict) for x in v))
C06 = {
    "evidence_id": _s("evd_…", "content_hash", lambda v: bool(re.match(r"^evd_[0-9a-f]{16}$", v))), "content_hash": _hash("вся запись без ID, даты, verification и currency", True),
    "claim_key": _hash("объект, показатель, модель, срез: один вопрос в разных версиях", True), "route_id": _opt("rte_…: логический маршрут, без среза, модели и чисел", "вид и операции", lambda v: v.startswith("rte_")),
    "calc_id": _opt("cal_…: один расчёт; " + _only, "маршрут, показатель, модель, срез, метод, вход", lambda v: v.startswith("cal_")),
    "kind": _s(", ".join(EVIDENCE_KINDS), "M12", _in(*EVIDENCE_KINDS)), "contract_version": _s("2.0-draft", "код", _in("2.0-draft")),
    "statement": _s("до 500 знаков, строится из полей записи", "шаблон M12 или текст источника", lambda v: 0 < len(v) <= 500), "claim_type": _s("вид утверждения", "источник", _in("fact", "metric", "hypothesis", "interpretation", "unknown")),
    "subject_type": _s("transaction, account, route, dataset", "источник", _in("transaction", "account", "route", "dataset")), "subject_id": _s("ID объекта", "источник"),
    "metric": _opt("имя показателя; " + _only, "источник"), "unit": _opt("единица; " + _only, "источник"), "value_status": _opt(", ".join(VALUE_STATUS) + "; " + _only, "источник", _in(*VALUE_STATUS)),
    "model": _opt(", ".join(MODELS) + "; " + _only, "источник", _in(*MODELS)), "siblings": Spec(_LIST, True, "соседние модели и показатели: name, status, reason", "источник", lambda v: all(x["status"] in PRESENCE and (x["status"] == "ok" or x["reason"]) for x in v)),
    "value": _value, "lower": _value, "upper": _value, "raw": Spec((dict,), False, "восемь исходных значений; только у source_row", "M01", lambda v: len(v) == 8),
    "dataset_id": _s("ds_…", "C-01", _id), "time_from": _s("начало", "C-01", _ts), "time_to": _s("конец", "C-01", _ts),
    "operations": Spec((dict,), True, "ID по ролям: " + ", ".join(OPERATION_ROLES), "источник", lambda v: set(v) <= set(OPERATION_ROLES) and all(v.values())), "accounts": Spec((dict,), True, "subject, sender, receiver", "C-01", lambda v: set(v) <= {"subject", "sender", "receiver"}),
    "scopes": _dicts("выборки: правило, число, ids_hash, rows_hash, показанная часть, исключённое", "M12"), "time_slice": _opt("as_of, retro; " + _only, "источник", _in(*SLICES)), "cut_ts": _opt("ровно у as_of", "источник", _ts),
    "run_id": _opt("run_…; " + _only, "MASTER, 6.5", _id), "module_id": _opt("M03…M10, V9", "источник"), "formula_id": _opt("F-…, СЦ-…, V9", "источник"), "formula_version": _opt("реестр формул M12", "M12"), "algo_version": _opt("версия модуля", "паспорт"),
    "code_hash": _hash("код нужных модулей"), "params_hash": _hash("настройки нужных модулей"), "environment_hash": _hash("numpy и networkx"), "method_hash": _hash("код, формула, версия, настройки, библиотеки"),
    "rows_hash": _hash("использованные строки"), "input_hash": _hash("строки, источники, момент среза"), "sources": _dicts("type, id, part, subject, time_slice, cut_ts, hash, evidence_id", "источник"), "document_id": _opt("только у document", "человек"),
    "signal_family": _s(", ".join(FAMILIES) + "; название темы, не признак независимости", "источник", _in(*FAMILIES)), "origin_key": _s("хэш операций и семейства", "M12", lambda v: len(v) == 16), "data_key": _s("хэш операций без семейства", "M12", lambda v: len(v) == 16),
    "countable": Spec((bool,), True, "можно ли считать доводом; баллов M12 не ставит", "M12"), "countable_reason": _s("почему", "M12"),
    "limitations": _texts, "uncertainty": Spec(_LIST, True, "kind, effect, text: чего модель не определяет", "источник", lambda v: all(x["kind"] in UNCERTAINTY and x["effect"] and x["text"] for x in v)), "missing": _texts, "alternatives": _texts, "assumptions": _dicts("name, holds, text", "M10"),
    "data_quality": _dicts("code, transaction_id, text: замечания M01–M03, на риск не влияют", "M01–M03"),
    "confidence": _opt("low, medium, high; у любого вида, только если уровень дал источник; не вероятность", "источник", _in("low", "medium", "high")), "confidence_scope": _opt(", ".join(CONFIDENCE_SCOPES), "источник", _in(*CONFIDENCE_SCOPES)), "confidence_basis": _opt("на чём основан уровень", "источник"),
    "verification": Spec((dict,), True, "status, scope, checks, checked_at, reason; verified — верны ссылки и расчёт, а не подозрение", "M12", lambda v: v["status"] in TECHNICAL and v["scope"] in ("calculation", "source", "reference") and bool(v["reason"])),
    "currency": Spec((dict,), True, "status, changes, successor_id, reason", "M12", lambda v: v["status"] in CURRENCY and set(v["changes"]) <= set(CHANGES) and bool(v["reason"])),
    "created_at": _s("UTC, ISO 8601; в хэш не входит", "часы компьютера"), "reason_created": _s("почему создана", "M12"),
}
UNCERTAINTY = ("opening_balance", "fungible_money", "same_time_order", "file_edge", "base_choice", "timing_choice", "expert_threshold", "short_history", "missing_attribute", "identical_rows", "search_limit", "rival_paths", "order_dependent_score")


def _evidence(e: Evidence):
    """Правила C-06, которые связывают несколько полей."""
    bad = lambda text: ContractError(f"C-06: {text}")
    calc = e.kind == "calculation"
    for n in ("calc_id", "metric", "unit", "value_status", "model", "time_slice", "run_id", "module_id", "formula_id", "formula_version", "algo_version", "code_hash", "params_hash", "environment_hash", "method_hash", "rows_hash", "input_hash"):
        if (getattr(e, n) is not None) != calc: raise bad(f"{n} есть у calculation и только у него")
    if (e.raw is not None) != (e.kind == "source_row"): raise bad("raw есть у source_row и только у него")
    if (e.document_id is not None) != (e.kind == "document"): raise bad("document_id есть у document и только у него")
    if (e.time_slice == "as_of") != (e.cut_ts is not None): raise bad("cut_ts есть у среза as_of и только у него")
    if (e.subject_type == "route") != (e.route_id is not None): raise bad("route_id есть у маршрута и только у него")
    if not (any(e.operations.values()) or any(e.accounts.values()) or any(s["count"] for s in e.scopes) or e.document_id): raise bad("нет ни операции, ни счёта, ни документа")
    if calc and not e.sources: raise bad("расчёт без источника")
    known = [v for v in (e.lower, e.value, e.upper) if v is not None]
    if known != sorted(known): raise bad("значение вне своих пределов")
    if (e.lower is None) != (e.upper is None): raise bad("показан только один предел")
    if calc and e.value_status == "ok" and e.value is None and e.lower is None: raise bad("нет ни значения, ни пределов")
    if calc and e.value_status != "ok" and (known or not e.missing): raise bad("без результата должна быть причина в missing, а значения быть не может")
    if e.unit == "KZT_minor" and any(not isinstance(v, int) for v in known): raise bad("деньги — только целые тиыны")
    if len({x is None for x in (e.confidence, e.confidence_scope, e.confidence_basis)}) != 1: raise bad("уровень уверенности, область и основание указываются вместе")
    if e.model in ("bounds", "fifo", "lifo", "pro_rata") and not e.uncertainty: raise bad("у модели учёта не названа неопределённость")
    if e.countable and (e.claim_type in ("hypothesis", "unknown") or e.signal_family in ("CONTEXT", "QUALITY") or not calc or e.value_status != "ok"): raise bad("такая запись не может считаться доводом")


ISSUE = {
    "code": _s("IN-…", "спецификация M01", lambda v: v.startswith("IN-")), "severity": _s("error, warning, info", "каталог кодов", _in(ERROR, WARNING, INFO)),
    "message": _s("понятный текст", "код"), "recommendation": _s("что сделать", "каталог кодов"),
    "line": Spec((int,), False, "строка файла, если применимо", "M01", lambda v: v >= 1), "field": _s("колонка", "M01", required=False),
    "value": Spec((str,), False, "до 40 знаков, невидимые знаки показаны кодами", "файл", lambda v: len(v) <= 40),
}

_HYPOTHESIS_STATUS = ("open", "plausible", "supported", "contested", "rejected")
_CASE_STATUS = ("new", "in_review", "evidence_gathering", "hypothesis_testing", "needs_more_data", "ready_for_review", "closed", "reopened")
_ids = lambda rule: Spec(_LIST, True, rule, "M12", lambda v: all(x.startswith("evd_") for x in v))
_rows = lambda rule, origin="M13": Spec(_LIST, True, rule, origin, lambda v: all(isinstance(x, dict) for x in v))
C07 = {
    "hypothesis_id": _s("hyp_…", "эпизод и вид версии", lambda v: v.startswith("hyp_")), "investigation_id": _s("inv_…", "M13", lambda v: v.startswith("inv_")), "version": Spec((int,), True, "растёт при каждом пересчёте", "M13", lambda v: v >= 1),
    "episode": _s("операции, о которых версия", "M13"), "type": _s("H-…", "AI, 5.2", lambda v: v.startswith("H-")), "statement": _s("текст версии", "каталог"),
    "supporting": _ids("evidence_id за"), "contradicting": _ids("evidence_id против"), "missing": Spec(_LIST, True, "чего не хватает", "каталог, M10"),
    "families_for": Spec(_LIST, True, "S: разные семейства за", "код"), "families_against": Spec(_LIST, True, "X: разные семейства против", "код"), "decisive": Spec((bool,), True, "D: есть решающее опровержение", "код"),
    "confidence": _s("low, medium, high; пусто при S = 0; не вероятность", "код", _in("low", "medium", "high"), False), "uncertainty": _s("текст", "код"), "status": _s(", ".join(_HYPOTHESIS_STATUS), "AI, 5.3", _in(*_HYPOTHESIS_STATUS)),
    "refuted_by": _s("что опровергло бы", "каталог"), "next_checks": Spec(_LIST, True, "что осталось неизвестным", "M10"),
}
C08 = {
    "case_id": _s("case_…", "набор и операции", lambda v: v.startswith("case_")), "version": Spec((int,), True, "растёт с каждым действием", "журнал", lambda v: v >= 1), "status": _s(", ".join(_CASE_STATUS), "AI, 8.2", _in(*_CASE_STATUS)), "title": _s("название", "M13"),
    "priority": Spec((dict,), True, "исход M10 и вошедшая сумма: порядок в списке, не оценка риска", "M10"), "focus_accounts": Spec(_LIST, True, "ключевые счета", "M13", lambda v: len(v) > 0), "account_ids": Spec(_LIST, True, "все счета", "C-01", lambda v: len(v) > 0),
    "accounts": _rows("роль и суммы внутри операций дела"), "transaction_ids": Spec(_LIST, True, "операции", "C-01", lambda v: len(v) > 0), "episodes": _rows("истории M10, из которых состоит дело"), "related": _rows("истории с тем же ключевым счётом на момент открытия"),
    "dataset_id": _s("ds_…", "C-01", _id), "run_id": _s("run_…", "MASTER, 6.5", _id), "created_by": _s("вид и условное имя", "журнал"), "created_at": _s("UTC, ISO 8601", "журнал"), "assignee": _s("исполнитель", "человек", required=False), "goal": _s("цель проверки", "человек", required=False),
    "plan": Spec(_LIST, True, "CH-01…CH-09", "M13"), "checks": _rows("ответы на проверки"), "evidence": _rows("evidence_id, роль, значение на момент сбора", "M12"), "hypotheses": _rows("C-07"), "requests": _rows("вопросы к внешним источникам"), "answers": _rows("ответы человека и расчётные следствия"), "joint": Spec((dict,), False, "что следует из всех названных остатков вместе", "M09"),
    "comments": _rows("заметки"), "decisions": _rows("решения: ни одно не удаляется"), "rounds": Spec((int,), True, "сколько раз программа возвращалась к сбору", "M13", lambda v: v >= 0), "stop_reason": _s("STOP-A…STOP-G", "AI, 4.3", required=False), "last_reason": _s("причина последнего действия", "журнал"), "advice": Spec((dict,), False, "последнее записанное предложение следующего шага", "M14"), "reports": _rows("номер, хэши и основание каждого отчёта", "M16"),
}

_later = "не реализован, форма описана в MASTER, раздел 7"
VERDICTS = ("strong", "flag", "refused", "ordinary")         # «молчит» записи не создаёт
SCENARIO = {
    "finding_id": _s("scn_…", "хэш run_id, кода, среза и операций", lambda v: v.startswith("scn_")), "result_id": _s("res_…", "C-02", lambda v: v.startswith("res_")),
    "dataset_id": _s("ds_…", "C-01", _id), "run_id": _s("run_…", "MASTER, 6.5", _id), "code": _s("СЦ-1…СЦ-9", "каталог M10", lambda v: bool(re.match(r"^СЦ-[1-9]$", v))),
    "title": _s("название", "каталог"), "typology": _s("TY-…, ОП-…", "каталог"), "signal_family": _s(", ".join(FAMILIES), "каталог", _in(*FAMILIES)),
    "claim_type": _s("hypothesis: по CSV сценарий не подтверждается", "M10", _in("hypothesis")), "time_slice": _s("as_of, retro", "M10", _in(*SLICES)), "cut_ts": _s("момент анализа у as_of", "C-01", _ts, False),
    "completed_by": Spec(_LIST, True, "операции, завершившие форму", "M10", lambda v: len(v) > 0), "first_seen": Spec(_LIST, True, "находки as_of того же эпизода", "M10"),
    "subject_type": _s("network, account", "каталог", _in("network", "account")), "subject_id": _s("ID операции или счёта", "C-01"),
    "verdict": _s(", ".join(VERDICTS), "M10", _in(*VERDICTS)), "verdict_reason": _s("почему такой исход", "M10"),
    "steps": Spec(_LIST, True, "txn_id, from, to, ts, amount_minor, role", "C-01", lambda v: len(v) > 0), "account_ids": Spec(_LIST, True, "счета", "C-01"), "time_from": _s("начало", "C-01", _ts), "time_to": _s("конец", "C-01", _ts),
    "conditions": Spec(_LIST, True, "text, met", "M10", lambda v: len(v) > 0), "facts": Spec(_LIST, True, "code, text, state, kind, counted, source_transaction_ids", "M05, M06, M09, C-01"),
    "ordinary": Spec(_LIST, True, "code, text, source_transaction_ids", "C-01"), "refusals": Spec(_LIST, True, "почему вывода нет", "M10"),
    "alternatives": Spec(_LIST, True, "обычные случаи, похожие на сценарий", "каталог", lambda v: len(v) > 0), "refutes": Spec(_LIST, True, "что опровергло бы", "каталог", lambda v: len(v) > 0),
    "assumptions": Spec(_LIST, True, "name, holds, text", "M10"), "history": Spec((dict,), True, "счёт: сколько расходов было до сценария", "C-01"), "numbers": Spec((dict,), True, "величины сценария", "M10"),
    "path_ids": Spec(_LIST, True, "C-04", "M09"), "link_ids": Spec(_LIST, True, "C-04.link", "M09"), "link_level": _s("уровень связи", "M09", _in("PROBABLE_LINK", "COMPATIBLE_SEQUENCE"), False),
    "truncated": Spec((bool,), True, "поиск достиг предела", "M09, M10"), "origin_key": _s("хэш операций и семейства", "C-06"), "limitations": Spec(_LIST, True, "оговорки", "M10", lambda v: len(v) > 0),
}


CONTRACTS: dict[str, Contract] = {c.code: c for c in (
    Contract("C-01", "Transaction", "1.1-draft", "каноническая операция", "M01, M02", "вся аналитика", "реализован", Transaction, C01),
    Contract("C-02", "AnalyticalResult", "1.0-draft", "показатель с происхождением", "M03, M05, M07–M10", "M09–M14", "реализован", AnalyticalResult, C02),
    Contract("C-02.scenario", "ScenarioFinding", "1.0-draft", "гипотеза о форме группы операций", "M10", "M12–M14, M16", "реализован", ScenarioFinding, SCENARIO),
    Contract("C-03", "AccountProfile", "1.1-draft", "облик счёта", "M06", "M07, M10, M11, M14", "реализован", AccountProfile, C03),
    Contract("C-04", "FlowPath", "1.3-draft", "возможный путь денег", "M09", "M10–M14", "реализован", FlowPath, C04),
    Contract("C-04.link", "FlowLink", "1.2-draft", "возможная связь входа и выхода", "M09", "M10–M14", "реализован", FlowLink, C04L),
    Contract("C-05", "RiskAssessment", "1.0-draft", "балл очерёдности проверки", "M11, адаптер редакции 9", "M12, M14, M16", "реализован для редакции 9", RiskAssessment, C05),
    Contract("C-06", "Evidence", "2.0-draft", "доказательство", "M12", "M13–M16", "реализован", Evidence, C06),
    Contract("C-07", "Hypothesis", "1.0-draft", "версия происходящего", "M13", "M14, M16", "реализован", Hypothesis, C07),
    Contract("C-08", "Case", "1.0-draft", "дело и решение", "M13", "M14, M16", "реализован", Case, C08),
    Contract("C-09", "ToolCall", "1.0-draft", "вызов инструмента", "M14", "M05–M12", _later),
    Contract("C-10", "ProviderRequest", "1.0-draft", "обращение к модели", "M15", "M15", _later),
    Contract("C-11", "ConkursCSV", "1.0-draft", "конкурсная выгрузка", "M16", "жюри", _later),
    Contract("C-12", "AuditEvent", "1.0-draft", "запись журнала", "журнал запусков, M17", "аудит", "реализован", AuditEvent, C12),
    Contract("ISSUE", "Issue", "1.0-draft", "подробность ошибки E_SCHEMA и флага IN-…", "M01, M03", "экран, паспорт", "реализован", Issue, ISSUE),
)}


_RULES = {c.code: tuple((n, s.type, s.ok, s.required) for n, s in c.fields.items()) for c in CONTRACTS.values() if c.fields}


class ContractError(ValueError):
    """Внутренняя ошибка: модуль создал запись не по контракту."""


def check(code: str, record: Any) -> Any:
    """Проверить запись по контракту и вернуть её же."""
    contract = CONTRACTS[code]
    if contract.fields is None or not isinstance(record, contract.model):
        raise ContractError(f"{code}: ожидалась запись {contract.name}")
    for name, kind, ok, required in _RULES[code]:
        v = getattr(record, name)
        if v is None:
            if required:
                raise ContractError(f"{code}.{name}: обязательное поле пусто")
        elif not isinstance(v, kind) or not ok(v):
            raise ContractError(f"{code}.{name}: {v!r} не соответствует правилу «{contract.fields[name].rule}»")
    if code == "C-02" and (record.value is None) != (record.status != "ok"):
        raise ContractError("C-02: value пусто тогда и только тогда, когда status не ok")
    if code == "C-02" and record.uncertainty_kind is not None and not record.lower <= record.value <= record.upper:
        raise ContractError("C-02: значение вне своих пределов")
    if code in ("C-04", "C-04.link"):
        if not record.flow_lower <= record.flow_upper or record.flow_uncertain != record.flow_upper - record.flow_lower:
            raise ContractError(f"{code}: границы противоречивы")
        if record.link_level == "CONFIRMED" and not (code == "C-04" and record.assumptions.get("document_id")):
            raise ContractError(f"{code}: CONFIRMED требует внешнего документа")
        if (record.time_slice == "as_of") != (record.cut_ts is not None) or (record.time_slice == "as_of" and not record.basis): raise ContractError(f"{code}: у среза as_of обязательны cut_ts и basis")
    if code == "C-03":
        if (record.time_slice == "as_of") != (record.cut_ts is not None): raise ContractError("C-03: cut_ts есть у среза as_of и только у него")
        if len(record.source_transaction_ids) != record.n_in + record.n_out: raise ContractError("C-03: число операций-источников не совпадает со счётчиками")
        if silent := [n for n, s in C03.items() if not s.required and n not in ("cut_ts", "dormancy_txn", "sum_after_gap") and (getattr(record, n) is None) != (n in record.missing)]: raise ContractError(f"C-03: пропуск без причины или причина без пропуска: {', '.join(silent)}")
    if code == "C-04":
        if (record.timing is None) != (record.kind not in ("split", "merge", "many_to_many")): raise ContractError("C-04: timing есть у наборов и только у них")
        if record.timing:
            m = record.timing
            if not 0 < m["sync_s"] <= m["weighted_s"] <= m["full_s"]: raise ContractError("C-04: временные характеристики противоречивы")
            if record.strength != m["compatibility"]["full"]: raise ContractError("C-04: сила набора берётся только из полной длительности, пока вопрос FR-2 открыт")
    if code == "C-02.scenario":
        counted = [f for f in record.facts if f["counted"]]
        if (record.time_slice == "as_of") != (record.cut_ts is not None): raise ContractError("C-02.scenario: cut_ts есть у среза as_of и только у него")
        if record.verdict == "strong" and (len(counted) < 2 or all(f["kind"] == "context" for f in counted) or record.ordinary or record.refusals): raise ContractError("C-02.scenario: для усиленной отметки не хватает оснований")
        if (record.verdict == "refused") != bool(record.refusals): raise ContractError("C-02.scenario: отказ без причины или причина без отказа")
        if record.verdict == "ordinary" and not record.ordinary: raise ContractError("C-02.scenario: «обычное» без найденного объяснения")
    if code == "C-06": _evidence(record)
    if code == "C-05" and (record.score is None) != (record.data_sufficiency == "insufficient"):
        raise ContractError("C-05: балл пуст только при недостатке данных")
    return record


def check_all(code: str, records: Iterable[Any]) -> tuple:
    return tuple(check(code, r) for r in records)


def describe(code: str) -> dict:
    """Описание контракта для документации и паспорта."""
    c = CONTRACTS[code]
    rows = [dict(field=n, type="/".join(t.__name__ for t in s.type), required=s.required, rule=s.rule, origin=s.origin) for n, s in (c.fields or {}).items()]
    return dict(code=c.code, name=c.name, version=c.version, purpose=c.purpose, producers=c.producers, consumers=c.consumers, status=c.status, fields=rows)


def plain(record: Any) -> dict:
    return asdict(record)


for _c in CONTRACTS.values():                        # описание и класс не могут разойтись
    if _c.model and set(_c.fields) != {f.name for f in fields(_c.model)}:
        raise ContractError(f"{_c.code}: описание не совпадает с классом: {set(_c.fields) ^ {f.name for f in fields(_c.model)}}")
