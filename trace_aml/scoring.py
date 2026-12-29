"""Баллы редакции 9 с проверкой входа, паспортом расчёта и безопасной выгрузкой.

Порядок: M01 (проверка) -> M02 (нормализация) -> ядро редакции 9 -> паспорт -> выгрузка. Отклонённый файл до ядра не доходит.
run_id определяется файлом, кодом и порогами; время запуска и имя файла на него не влияют.
"""
from __future__ import annotations

import json
import platform
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from trace_v9 import core as v9_core
from trace_v9.engine import SLICES, VERSION as V9_VERSION
from trace_v9.export import candidate_csv

from . import journal, m01_validation as m01, m02_normalization as m02
from .compat_v9 import APPROVED_SHA256, _linked, to_v9
from .contracts import check_all
from .identity import code_hash, dataset_id, hash_json, run_id, sha256
from .pipeline import _dump, _write
from .v9_fast import analyze, work

VERSION = "1.0.0"
FILES = {"results.csv": "retro", "as_of_time.csv": "moment"}
MAX_WORK = 600                                       # секунд по грубой оценке v9_fast.work: дольше — отказ до расчёта, а не зависание
APPROVED_CORE = "48df27db52da16f3a473b4e378dc6164a0b277945197b6af1f010646862bef06"                             # хэш файлов trace_v9, на которых утверждён results.csv
APPROVED_PARAMS = "0065ef81e3cb554f17675261169a2bf36f42a92ad0dc85e972622c2985428ae7"                         # хэш PARAMS и LIMITS редакции 9
H, DAY = "часов", "дней"


def _t(group, name, value, unit, code): return dict(group=group, name=name, value=list(value), unit=unit, code=code)


# AU-12: пороги, записанные в trace_v9/core.py прямо в формулах. code — место, по которому тест сверяет запись с ядром.
THRESHOLDS = [
    _t("К1", "контрсигнал: похожая сумма той же пары", (.2,), "доля", "abs(d.a[k] / d.a[i] - 1) <= .2"),
    _t("К1", "контрсигнал: сколько дней назад и в скольких днях", (14, 2), DAY, "self.regular_pair(s[0], 14, 2)"),
    _t("К2", "весь маршрут не дольше", (72,), H, "self.t[j] - self.t[i] <= 72 * H"),
    _t("К2", "сумма на шаге: не принимается при 75 %, полностью при 85 %", (.75, .85), "доля", "ramp(x, .75, .85)"),
    _t("К2", "рост суммы на шаге: полностью до 102 %, не принимается со 110 %", (1.10, 1.02), "доля", "ramp(x, 1.10, 1.02)"),
    _t("К2", "переводов в маршруте не больше", (4, 5), "переводов", "elif len(path) < 4"),
    _t("К2", "вернулось: нет при 90 %, полностью при 95 %", (.90, .95), "доля", ".90, .95)"),
    _t("К2", "быстрый маршрут: нет при 48 ч, полностью при 24 ч", (48, 24), H, "48 * H, 24 * H"),
    _t("К3", "связь входа и вывода не дольше", (72,), H, "self.allocation(acc, 72)"),
    _t("К3", "окно сбора", (48,), H, "d.t[i] - d.t[first] <= 48 * H]"),
    _t("К3", "плательщиков не меньше 4; полная сила с 5", (4, 3, 5), "счетов", "ramp(payers, 3, 5)"),
    _t("К3", "вывод после последнего поступления не позже", (24,), H, "last + 24 * H"),
    _t("К3", "доля главного получателя: нет при 80 %, полностью при 90 %", (.80, .90), "доля", "ramp(to[top] / moved, .80, .90)"),
    _t("К3", "контрсигнал: прежний сбор от 5 плательщиков за 48 ч не позже чем за 14 дней", (14, 48, 5), "дней, часов, счетов", "d.t[first] - 14 * DAY"),
    _t("К4", "серия: больше 2 переводов за час, полностью с 4", (2, 4), "переводов", "ramp(len(w), 2, 4)"),
    _t("К4", "интенсивность: от 4 до 8 переводов", (4, 8), "переводов", "ramp(len(w), 4, 8)"),
    _t("К4", "тот же эпизод: ближе", (12,), H, "start - 12 * H"),
    _t("К4", "истории нужно дней", (3,), DAY, "len(days) >= 3"),
    _t("К4", "ночь: с 23 до 5 часов, к 7 часам сходит на нет", (23, 5, 7), "час суток", "h - 23 if h >= 23 else 1.0 if h <= 5 else max(0.0, (7 - h) / 2)"),
    _t("К5", "круглые границы сумм", v9_core.LIMITS, "₸", "LIMITS = (50_000, 100_000, 200_000, 500_000, 1_000_000)"),
    _t("К5", "полоса под границей начинается ниже band на", (.01,), "доля", 'p["band"] - .01'),
    _t("К5", "платежей за сутки: больше 2, полностью с 3; факт «пять и более» — от 3 до 5", (2, 3, 5), "переводов", "ramp(len(w), 3, 5)"),
    _t("К5", "контрсигнал: такие же платежи в 2 дня, первый не позже чем за 14 дней", (2, 14), DAY, "d.t[w[0]] - d.t[old[0]] >= 14 * DAY"),
    _t("К6", "полный вес истории", (3,), "операций", "min(1.0, len(rest) / 3)"),
    _t("К6", "контрсигнал: похожая сумма (±20 %) паре не позже чем за", (7, .2), "дней, доля", "d.t[x] - d.t[j] >= 7 * DAY"),
    _t("отметка", "связанное поступление: не старше 14 дней, сумма от 90 %, между ними потрачено до 10 %", (14, .9, .1), "дней, доля", ".9 <= d.a[x] / d.a[i] <= 1"),
    _t("счёт", "контекст: доля поступлений из схем от 50 до 90 %, если поступлений не меньше 3", (.50, .90, 3), "доля, операций", ".50, .90) if len(d.inn[a]) >= 3"),
    _t("счёт", "полный вес контекста при силе схемы", (.75,), "доля", "max(ends)[0] / .75"),
    _t("уровень", "High и Medium с балла", (70, 40), "баллов", '"High" if r >= 70 else "Medium" if r >= 40'),
]
LIMITATIONS = (
    "Балл — экспертный индекс для очереди проверки, а не вероятность преступления.",
    "Веса и пороги экспертные, на размеченных случаях не проверены.",
    "Срезы не смешиваются: retro видит весь файл, moment — только операции не позже этой.",
)


def _read_core() -> dict[str, str]:
    """Хэши файлов ядра; переносы строк приводятся к LF, как в identity.code_hash."""
    folder = Path(v9_core.__file__).parent
    return {f.name: sha256(f.read_bytes().replace(b"\r\n", b"\n")) for f in sorted(folder.glob("*.py"))}


core_files = _read_core


def _params() -> dict:
    return dict(PARAMS=dict(v9_core.PARAMS), LIMITS=list(v9_core.LIMITS))


@dataclass(frozen=True)
class Scoring:
    run_id: str
    result: object | None                            # Result редакции 9; нет, если расчёт не выполнялся
    files: dict[str, bytes]                          # пусто, если выгрузка остановлена
    passport: dict

    def save(self, folder: str | Path) -> Path:
        """Записать папку запуска. Готовый запуск не перезаписывается: повтор обязан дать те же файлы."""
        root = Path(folder); target = root / self.run_id; target.mkdir(parents=True, exist_ok=True); passport = target / "passport.json"
        if passport.exists():
            for name, body in self.files.items():
                if not (target / name).exists() or (target / name).read_bytes() != body: raise RuntimeError(f"Запуск {self.run_id} уже сохранён с другим результатом ({name}). Старые файлы не изменены.")
            action, reason = "scores_repeated", "повтор дал тот же результат"
        else:
            for name, body in self.files.items(): _write(target / name, body)
            _write(passport, _dump(self.passport))            # паспорт последним: без него запуск не считается сохранённым
            action, reason = ("scores_saved", "баллы сохранены") if self.files else ("scores_refused", self.passport["export"]["reason"])
        journal.append(root / "journal.jsonl", action, self.run_id, VERSION, hash_json(self.passport["files"]), reason)
        return target


def _score(v: m01.Validation, source: str, now: datetime | None) -> Scoring:
    started, now = time.perf_counter(), now or datetime.now(timezone.utc)
    files, params, m01_params = core_files(), _params(), dict(m01.PARAMS)
    core_hash, params_hash = hash_json(files), hash_json(params); known_core, known_params = core_hash == APPROVED_CORE, params_hash == APPROVED_PARAMS
    code = hash_json([core_hash, code_hash("m01_validation.py", "m02_normalization.py", "compat_v9.py", "v9_fast.py", "scoring.py")])
    ds_id = dataset_id(v.sha256); run = run_id(ds_id, "M01+M02+V9", "+".join((m01.VERSION, m02.VERSION, VERSION)), dict(M01=m01_params, M02=m02.PARAMS, V9=params), code, "retro+as_of")
    check_all("ISSUE", v.issues); status, result, made, summary, notes = v.status, None, {}, None, list(LIMITATIONS)
    export = dict(allowed=False, reason="файл отклонён проверкой M01, баллы не считались", lines=[])
    if v.accepted:
        ds = m02.normalize(v); table = to_v9(ds); cost, account, n = work(table)
        if cost > MAX_WORK:
            status, export["reason"] = "too_heavy", f"расчёт не начат: у одного счёта слишком много операций подряд ({n}), оценка времени {cost / 60:.0f} мин при пределе {MAX_WORK / 60:.0f}. Разделите файл по периодам"
        else:
            result = analyze(table); t = result.transactions
            summary = dict(transactions=len(t), accounts=len(result.accounts), slices={cut: dict(title=SLICES[cut], operations=len(t), levels=dict(sorted(Counter(t[f"{cut}_level"]).items())), scores_hash=hash_json([[i, repr(float(x))] for i, x in zip(t.transaction_id, t[cut])])) for cut in SLICES})
            if same := len(_linked(ds)[0]):
                notes.append(f"Групп связанных операций с одинаковым временем: {same}. Ядро упорядочивает их по ID, балл может от этого зависеть (MD-02). Проверка всех порядков: python -m trace_aml файл.csv --compare")
            bad = sorted({i.line for i in v.issues if i.code == "IN-I10" and i.field == "transaction_id"})
            if bad: export = dict(allowed=False, reason=f"выгрузка остановлена: ID операции начинается со знака формулы и выполнится в Excel, строки {', '.join(map(str, bad[:10]))}{' и другие' if len(bad) > 10 else ''}. ID не изменён: иначе он не совпадёт с исходным файлом", lines=bad)
            else: export, made = dict(allowed=True, reason="", lines=[]), {name: candidate_csv(result, cut) for name, cut in FILES.items()}
    passport = dict(
        passport_version="scores-1.0", run_id=run, created_at=now.isoformat(timespec="seconds"), duration_seconds=round(time.perf_counter() - started, 2), status=status,
        official=bool(made) and known_core and known_params and v.sha256 == APPROVED_SHA256,
        file=dict(name=source, size_bytes=v.size, sha256=v.sha256, dataset_id=ds_id, columns=v.columns, rows=v.rows_read, **v.format),
        engine=dict(name=V9_VERSION, core="trace_v9", core_hash=core_hash, core_is_approved=known_core, core_files=files, code_hash=code, python=platform.python_version(), modules={"M01": m01.VERSION, "M02": m02.VERSION, "scoring": VERSION}),
        params=dict(**params, params_hash=params_hash, are_approved=known_params, input_limits=m01_params, inside_code=THRESHOLDS),
        issues=dict(by_severity=dict(sorted(Counter(i.severity for i in v.issues).items())), by_code=v.counts(), rows_with_errors=v.rows_with_errors),
        results=summary, export=export, files={name: dict(slice=FILES[name], size_bytes=len(b), sha256=sha256(b)) for name, b in made.items()}, limitations=notes)
    return Scoring(run, result, made, passport)


def score_bytes(raw: bytes, source: str = "", now: datetime | None = None) -> Scoring:
    return _score(m01.validate(raw), Path(source).name, now)


def score_file(path: str | Path, now: datetime | None = None) -> Scoring:
    """То же для файла. Слишком большой файл отклоняется до загрузки в память."""
    from .pipeline import analyze_file
    path = Path(path)
    if path.stat().st_size > m01.PARAMS["max_bytes"]: return _score(analyze_file(path).validation, path.name, now)
    return score_bytes(path.read_bytes(), path.name, now)


def check_folder(folder: str | Path, raw: bytes | None = None) -> list[str]:
    """Проверить сохранённый запуск. С исходным файлом — ещё и повторить расчёт. Пустой список: всё сходится."""
    folder = Path(folder); p = json.loads((folder / "passport.json").read_text(encoding="utf-8")); out = []
    for name, about in p["files"].items():
        f = folder / name
        if not f.exists(): out.append(f"файла {name} нет")
        elif sha256(f.read_bytes()) != about["sha256"]: out.append(f"файл {name} изменён после расчёта")
    out += [f"файл {n} есть, а в паспорте его нет" for n in FILES if n not in p["files"] and (folder / n).exists()]
    if raw is None: return out
    if sha256(raw) != p["file"]["sha256"]: return out + ["это другой исходный файл: его SHA-256 не совпадает с паспортом"]
    again = _score(m01.validate(raw), p["file"]["name"], None)
    if again.run_id != p["run_id"]: return out + [f"код или пороги с тех пор изменились: сейчас это был бы запуск {again.run_id}"]
    same = lambda q: {k: q[k] for k in q if k not in ("created_at", "duration_seconds")}
    now = json.loads(_dump(again.passport)); out += [f"паспорт отличается от повторного расчёта: {k}" for k, x in same(now).items() if x != p.get(k)]
    return out
