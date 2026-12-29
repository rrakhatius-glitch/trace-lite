"""Полный путь: байты CSV -> M01 -> M02 -> M03 -> M05 -> M06 -> M07 -> M09 -> M10 -> M08 -> паспорт и структурированный результат."""
from __future__ import annotations

import hashlib
import json
import platform
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from . import journal, m01_validation as m01, m02_normalization as m02, m03_quality as m03, m05_transaction as m05, m06_account as m06, m07_behavior as m07, m08_network as m08, m09_flow as m09, m10_scenarios as m10
from .contracts import CONTRACTS, Issue, check_all, plain
from .habit import Habit, habits
from .identity import code_hash, dataset_id, hash_json, run_id

VERSION = "1.6.0"
SCHEMA = "input-1.0"                                 # восемь колонок и коды IN-… из раздела 3
MODULES = {
    "M01": (m01, "проверка входных данных", ("m01_validation.py",)),
    "M02": (m02, "нормализация", ("m02_normalization.py",)),
    "M03": (m03, "оценка качества", ("m03_quality.py", "flow_ledger.py")),
    "M05": (m05, "операция на фоне истории счёта", ("m05_transaction.py", "habit.py")),
    "M06": (m06, "облик счёта", ("m06_account.py", "m05_transaction.py", "m07_behavior.py", "flow_ledger.py")),
    "M07": (m07, "перемена поведения", ("m07_behavior.py", "m05_transaction.py")),
    "M08": (m08, "сеть и роли", ("m08_network.py", "m09_flow.py", "stories.py", "flow_ledger.py", "m06_account.py")),
    "M09": (m09, "возможное движение денег", ("m09_flow.py", "flow_ledger.py")),
    "M10": (m10, "сценарный анализ", ("m10_scenarios.py", "scenario_catalog.py", "stories.py", "m09_flow.py", "flow_ledger.py")),
}
OPEN_QUESTIONS = {                                   # METHODOLOGY_DEFECTS.md; здесь только фиксируются, правила не меняются
    "MD-01": "граница платежей под порогом в К5",
    "MD-02": "одновременные поступления в К3: редакция 9 упорядочивает их по ID",
    "MQ-02": "какое из равных окон К4 исключать из истории К6", "MQ-03": "какое из равных окон К3 выбирать", "MQ-04": "какой из равных отрезков К1 идёт в контекст получателя",
    "MQ-05": "на какую дату брать факт «счёт новый»", "MQ-06": "достаточно ли связи в 1 тиын, чтобы продолжить маршрут", "MQ-07": "что считать возвратом своих денег, если К2 не сработал",
}
NEW_QUESTIONS = {                                    # вопросы нового ядра; показаны оба ответа, ни один не выбран
    "FR-2": "какая временная характеристика набора операций полезнее", "TI-1": "входят ли недавние необычные операции в базу обычной суммы",
}
ALWAYS = (
    "Часовой пояс в файле не указан: время считается местным и не пересчитывается.",
    "Валюта в файле не указана: принята KZT.",
    "Остатков и сведений о владельцах в файле нет.",
    "Пороги качества — экспертные, на размеченных данных не проверялись.",
    "Связь денег в M09 — совместимость суммы и времени, а не доказательство и не вероятность.",
    "M05 и M06 описывают, что обычно для счёта. Новый получатель, необычная сумма или перемена активности сами по себе ничего не доказывают и баллов не дают.",
    "M07 — справка о перемене поведения: на баллы и на находки M10 она не влияет.",
    "M08 называет место счёта в операциях. Роль — не обвинение, балла не даёт и в находки M10 не входит.",
    "M10 описывает форму группы операций и другие объяснения. «Усиленная отметка» — повод проверить раньше, а не подтверждённое нарушение; баллов M10 не ставит.",
    "Точность сценариев не доказана: независимой разметки и случаев другого автора нет.",
    "Качество данных не является признаком риска и на балл не влияет.",
)


@dataclass(frozen=True)
class RunResult:
    run_id: str
    validation: m01.Validation
    dataset: m02.CanonicalDataset | None          # нет, если файл отклонён
    quality: m03.Quality | None
    operations: m05.Transactions | None
    accounts: m06.Accounts | None
    flow: m09.Flow | None
    habits: dict[str, Habit] | None               # путь M09 -> справка о привычности
    scenarios: m10.Scenarios | None
    passport: dict
    behavior: m07.Behavior | None = None
    network: m08.Network | None = None

    @property
    def accepted(self) -> bool:
        return self.validation.accepted

    def data(self) -> dict:
        """Результат без времени запуска: одинаков при каждом повторе."""
        q, d, f = self.quality, self.dataset, self.flow
        return dict(
            run_id=self.run_id, status=self.validation.status,
            issues=[plain(i) for i in self.validation.issues + (q.issues if q else ())],
            dataset=None if d is None else dict(dataset_id=d.dataset_id, sha256=d.sha256, content_hash=d.content_hash, normalization_version=d.normalization_version, period=d.period),
            transactions=[plain(t) for t in d.transactions] if d else [],
            quality=None if q is None else dict(dimensions=[plain(x) for x in q.dimensions], fitness=[plain(x) for x in q.fitness], results=[plain(r) for r in q.results]),
            operations=None if self.operations is None else dict(time_slice="as_of", summary=self.operations.summary(), metrics={k: dict(formula=m.formula, family=m.family, unit=m.unit, title=m.title) for k, m in m05.METRICS.items()}, measure=["value", "n", "reason", "upper", "note", "lower"],
                                                                 facts={i: dict(cut_ts=x.cut_ts, history=x.history, history_status=x.history_status, unclear=x.unclear, measures={k: list(m) for k, m in x.measures.items()}) for i, x in self.operations.facts.items()}, dataset=[plain(x) for x in self.operations.totals]),
            accounts=None if self.accounts is None else dict(summary=self.accounts.summary(), profiles=[plain(x) for x in self.accounts.profiles.values()]),
            habits=None if self.habits is None else [plain(x) for h in self.habits.values() for x in h.results],
            behavior=None if self.behavior is None else self.behavior.data(),
            network=None if self.network is None else self.network.data(),
            flow=None if f is None else dict(summary=f.summary(), paths=[plain(x) for x in f.paths], links=[plain(x) for x in f.links], results=[plain(x) for x in f.results], undetermined=[plain(x) for x in f.undetermined], truncated=list(f.truncated)),
            scenarios=None if self.scenarios is None else dict(summary=self.scenarios.summary(), as_of=[plain(x) for x in self.scenarios.moment], retro=[plain(x) for x in self.scenarios.findings], stories=[plain(x) for x in self.scenarios.stories.items], results=[plain(m10.result(x)) for x in (*self.scenarios.moment, *self.scenarios.findings)],
                                                               versions={k: [plain(x) for x in getattr(self.scenarios.versions(), k)] for k in ("links", "paths")}))

    def save(self, folder: str | Path) -> Path:
        """Записать result.json и passport.json в папку запуска. Готовый запуск не перезаписывается."""
        root = Path(folder); target = root / self.run_id; target.mkdir(parents=True, exist_ok=True)
        body = _dump(self.data()); file, passport = target / "result.json", target / "passport.json"
        if file.exists() and passport.exists():
            if file.read_bytes() != body: raise RuntimeError(f"Запуск {self.run_id} уже сохранён с другим результатом. Старый файл не изменён.")
            action, reason = "run_repeated", "повтор дал тот же результат"
        else:
            _write(file, body); _write(passport, _dump(self.passport))
            action, reason = ("run_saved", "расчёт сохранён") if self.accepted else ("run_rejected", "файл отклонён проверкой M01")
        journal.append(root / "journal.jsonl", action, self.run_id, VERSION, self.passport["result_hash"], reason)
        return target


def _dump(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False) + "\n").encode("utf-8")


def _write(path: Path, body: bytes):
    """Сначала во временный файл рядом: прерванная запись не оставит половину результата."""
    part = path.with_name(path.name + ".part"); part.write_bytes(body); part.replace(path)


def _future(ds, today: date) -> Issue | None:
    late = [t for t in ds.transactions if t.ts_local[:10] > today.isoformat()]
    if not late: return None
    return Issue("IN-T11", "warning", f"Операции позже дня запуска: {len(late)}", "проверьте дату; на расчёт это не влияет", late[0].source_line, "timestamp", late[0].ts_raw[:40])


def _run(validation: m01.Validation, source: str, params: dict | None, now: datetime | None) -> RunResult:
    params = params or {}
    if unknown := set(params) - set(MODULES): raise ValueError(f"Неизвестные модули в настройках: {', '.join(sorted(unknown))}")
    conf = {}
    for code, (module, _, _) in MODULES.items():
        if bad := set(params.get(code, {})) - set(module.PARAMS): raise ValueError(f"Неизвестные настройки {code}: {', '.join(sorted(bad))}")
        conf[code] = {**module.PARAMS, **params.get(code, {})}
    now = now or datetime.now(timezone.utc)
    modules = [dict(module_id=c, title=title, version=m.VERSION, code_hash=code_hash(*files), params=conf[c], params_hash=hash_json(conf[c])) for c, (m, title, files) in MODULES.items()]
    ds_id = dataset_id(validation.sha256)
    # один запуск на всю цепочку: результат M03 зависит от кода и настроек M01 и M02
    run = run_id(ds_id, "+".join(MODULES), "+".join(m["version"] for m in modules), conf, hash_json([m["code_hash"] for m in modules] + [code_hash("pipeline.py")]))
    check_all("ISSUE", validation.issues)
    ds = quality = flow = tx = accounts = usual = found_scenarios = behavior = net = None
    if validation.accepted:
        ds = m02.normalize(validation, conf["M02"]); quality = m03.assess(ds, run, conf["M03"])
        tx = m05.assess(ds, run, conf["M05"]); accounts = m06.profile(ds, run, tx, conf["M06"], conf["M07"])
        flow = m09.reconstruct(ds, run, conf["M09"], quality); usual = habits(flow, tx, run); behavior = m07.assess(ds, run, accounts, flow, conf["M07"])
        found_scenarios = m10.assess(ds, run, tx, accounts, flow, conf["M10"], conf["M09"]); net = m08.assess(ds, run, flow, found_scenarios, conf["M08"], conf["M09"])
        check_all("ISSUE", quality.issues)
    issues = validation.issues + (quality.issues if quality else ())
    late = _future(ds, now.date()) if ds else None
    found = [f"{f.title}: {'; '.join(f.reasons)}" for f in quality.fitness if f.status != "allowed"] if quality else []
    result = RunResult(run, validation, ds, quality, tx, accounts, flow, usual, found_scenarios, {}, behavior, net)
    passport = dict(
        passport_version="1.0", run_id=run, created_at=now.isoformat(timespec="seconds"), status=validation.status,
        file=dict(name=source, size_bytes=validation.size, sha256=validation.sha256, dataset_id=ds_id, columns=validation.columns, rows=validation.rows_read, **validation.format),
        versions=dict(pipeline=VERSION, input_schema=SCHEMA, python=platform.python_version(), contracts={c.code: c.version for c in CONTRACTS.values() if c.model}),
        modules=[{**m, "executed": m["module_id"] == "M01" or validation.accepted} for m in modules],
        issues=dict(by_severity=dict(sorted(Counter(i.severity for i in issues).items())), by_code=dict(sorted(Counter(i.code for i in issues).items())), rows_with_errors=validation.rows_with_errors),
        checks_outside_run=[plain(late)] if late else [],
        limitations=dict(always=list(ALWAYS), found=found, open_questions=OPEN_QUESTIONS, new_core_questions=NEW_QUESTIONS),
        results=dict(transactions=len(ds.transactions), accounts=len(ds.accounts), period=ds.period, content_hash=ds.content_hash, groups_with_unknown_order=sum(len(g) > 1 for g in ds.groups), changed_values=sum(len(t.transforms) for t in ds.transactions),
                     metrics=len(quality.results), quality={d.name: d.status for d in quality.dimensions}, fitness={f.analysis: f.status for f in quality.fitness}, operations=tx.summary(), account_profiles=accounts.summary(), behavior=behavior.summary(), network=net.summary(), flow=flow.summary(), scenarios=found_scenarios.summary()) if ds else None,
        result_hash=hash_json(result.data()))
    return RunResult(run, validation, ds, quality, tx, accounts, flow, usual, found_scenarios, passport, behavior, net)


def analyze_bytes(raw: bytes, source: str = "", params: dict | None = None, now: datetime | None = None) -> RunResult:
    """Рассчитать набор. params — изменённые настройки по модулям, например {"M03": {"duplicate_seconds": 30}}."""
    return _run(m01.validate(raw, (params or {}).get("M01")), Path(source).name, params, now)


def analyze_file(path: str | Path, params: dict | None = None, now: datetime | None = None) -> RunResult:
    """То же для файла. Слишком большой файл отклоняется до загрузки в память."""
    path = Path(path); limit = {**m01.PARAMS, **(params or {}).get("M01", {})}["max_bytes"]
    if (size := path.stat().st_size) > limit:
        with open(path, "rb") as f: digest = hashlib.file_digest(f, "sha256").hexdigest()
        severity, title, advice = m01.CATALOG["IN-F07"]
        issue = Issue("IN-F07", severity, f"{title[0].upper()}{title[1:]}: {size} байт, предел {limit}", advice)
        return _run(m01.Validation(digest, size, False, (), (issue,)), path.name, params, now)
    return analyze_bytes(path.read_bytes(), path.name, params, now)
