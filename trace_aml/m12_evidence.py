"""M12. Доказательства: готовый запуск TRACE Lite -> C-06 версии 2.0-draft. STEP-6_PLAN.

Модуль ничего не ищет и не оценивает: он записывает, на чём стоит каждый готовый вывод. У записи есть вход, метод, пределы и источники.
route_id — логический маршрут; calc_id — один расчёт этого маршрута; evidence_id — одна запись. Ни один ID не зависит от базы и порядка записей.

Четыре исхода расчёта различаются всегда:
    посчитано                запись со status = ok
    посчитать невозможно     запись без числа, причина в missing
    не рассчитывалось        записи нет, есть строка absent со status = not_computed
    ошибка                   записи нет, есть строка absent со status = error
"""
from __future__ import annotations

import platform
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from functools import cached_property

import networkx
import numpy

from . import m01_validation
from .contracts import Evidence, check, plain
from .evidence_rules import FACTS, FAMILY, FORMULAS, HOLD, NEEDS, ORDINARY, ORDINARY_CODES, OUTSIDE, ROLE_WHY, Case, moves, role_of
from .identity import PACKAGE, canonical_json, code_hash, hash_json, sha256
from .m02_normalization import CanonicalDataset, span
from .m09_flow import NOT_SAME, TIMING, _hours, money
from .m10_scenarios import BASE, HOUR, pct, result as as_c02

MODULE, VERSION = "M12", "1.0.0"
CONTRACT = "2.0-draft"
SHOWN = 200                                           # сколько ID выборки показано; полный состав задают правило и ids_hash
FILES = ("m12_evidence.py", "evidence_rules.py", "evidence_checks.py", "evidence_links.py")
OUTSIDE_HASH = ("evidence_id", "content_hash", "created_at", "verification", "currency")
# поля источника, которые зависят от запуска или повторяют происхождение: сменился ли источник по существу, они не говорят
RUN_ONLY = frozenset("run_id dataset_id link_id path_id link_ids path_ids finding_id result_id profile_id assessment_id first_seen basis origin".split())
BOUNDS_ONLY = "Обязательный объём равен 0: по файлу нельзя исключить другой источник."
NOTHING_ELSE = ("назначение платежей", "владельцы счетов", "остатки счетов")
MODEL = {"fifo": "сначала уходят старые деньги (FIFO)", "lifo": "сначала уходят новые деньги (LIFO)", "pro_rata": "деньги смешиваются поровну (пропорция)"}
TI1 = ("base_choice", "variants", "Вопрос TI-1 открыт: показаны обе базы, ни одна не выбрана.")
EXPERT = ("expert_threshold", "limitation", "Порог экспертный и на размеченных данных не проверен.")
SHORT = ("short_history", "limitation", "Истории мало: вывод неустойчив.")


@dataclass(frozen=True)
class Absent:
    """Результата нет: его не рассчитывали или расчёт завершился ошибкой. Доказательством это не является."""
    run_id: str
    source_type: str
    source_id: str
    time_slice: str
    cut_ts: str | None
    metric: str
    model: str
    status: str                                       # not_computed, error
    reason: str


@dataclass(frozen=True)
class Role:
    """Чем запись является для утверждения claim_id."""
    claim_id: str
    evidence_id: str
    role: str
    reason: str
    rule: str


@dataclass(frozen=True)
class EvidenceSet:
    run: dict
    records: dict[str, Evidence]
    roles: tuple[Role, ...]
    absent: tuple[Absent, ...]

    @cached_property
    def errors(self) -> tuple[Absent, ...]: return tuple(x for x in self.absent if x.status == "error")

    def of_claim(self, claim_id: str) -> list[tuple[Role, Evidence]]: return [(r, self.records[r.evidence_id]) for r in self.roles if r.claim_id == claim_id]


# --- хэши
def row_hash(raw: dict) -> str: return hash_json(raw)


def flat(e: Evidence) -> dict:
    """Поля записи без глубокого копирования: внутри записи только словари, кортежи и простые значения."""
    return {k: getattr(e, k) for k in Evidence.__dataclass_fields__}


def content_hash(e: Evidence) -> str:
    return hash_json({k: v for k, v in flat(e).items() if k not in OUTSIDE_HASH})


def seal(values: dict) -> Evidence:
    """Проставить content_hash и evidence_id по остальным полям. Контракт здесь не проверяется."""
    e = Evidence(**{**values, "evidence_id": "", "content_hash": ""}); h = content_hash(e)
    return Evidence(**{**values, "evidence_id": "evd_" + h[:16], "content_hash": h})


def route(kind: str, ops) -> str: return "rte_" + hash_json([kind, list(ops)])[:16]
def data_key(ops) -> str: return hash_json(sorted(ops))[:16]
def origin_key(ops, family: str) -> str: return hash_json([sorted(ops), family])[:16]       # та же формула, что в M10


def keys(d: dict) -> dict:
    """ID, которые следуют из полей записи: ключ вопроса, расчёта, операций."""
    subject, step = d["route_id"] or [d["subject_type"], d["subject_id"]], d["operations"].get("step", ())
    out = dict(claim_key=hash_json([subject, d["kind"], d["metric"], d["model"], d["time_slice"]]), data_key=data_key(step), origin_key=origin_key(step, d["signal_family"]))
    if d["kind"] == "calculation":
        out["method_hash"] = hash_json([d[k] for k in ("code_hash", "formula_id", "formula_version", "algo_version", "params_hash", "environment_hash")])
        out["input_hash"] = hash_json([d["rows_hash"], [[s["type"], s["part"], s["hash"]] for s in d["sources"]], d["cut_ts"]])
        out["calc_id"] = "cal_" + hash_json([subject, d["metric"], d["model"], d["time_slice"], d["cut_ts"], out["method_hash"], out["input_hash"]])[:16]
    return out


def content_of(source) -> str:
    """Хэш содержания источника без ID, зависящих от запуска."""
    if isinstance(source, dict): return hash_json(source)
    d = plain(source); skip = set(RUN_ONLY)
    if hasattr(source, "allocation_model"): skip.add("alternatives")                          # у пути это ID соседних путей
    if d.get("subject_type") in ("path", "dataset"): skip.add("subject_id")
    return hash_json({k: v for k, v in d.items() if k not in skip})


def environment() -> dict: return dict(numpy=numpy.__version__, networkx=networkx.__version__)


def v9_code() -> str:
    """compat_v9.py и trace_v9 не входят в паспорт запуска, поэтому хэш их кода M12 считает сам."""
    files = sorted((PACKAGE.parent / "trace_v9").glob("*.py"))
    return hash_json([code_hash("compat_v9.py"), [[f.name, sha256(f.read_bytes().replace(b"\r\n", b"\n"))] for f in files]])


class Rows:
    """Строки набора: хэши и выборки по правилу. Каждая выборка считается один раз."""
    def __init__(self, ds: CanonicalDataset):
        self.ds, self.t = ds, ds.by_id; self.at = {i: span(t) for i, t in self.t.items()}
        self.hash = {i: row_hash(t.raw) for i, t in self.t.items()}
        self.done, self.sides = {}, {}

    def key(self, i: str):
        t = self.t[i]
        return (*self.at[i], t.sender_account_id, t.receiver_account_id, t.amount_minor, i)

    def side(self, side: str, account: str | None) -> tuple[list[str], list[int]]:
        if (side, account) not in self.sides:
            ops = self.ds.transactions if account is None else (*(self.ds.outgoing(account) if side != "in" else ()), *(self.ds.incoming(account) if side != "out" else ()))
            ids = sorted((t.transaction_id for t in ops), key=self.key); self.sides[side, account] = ids, [self.at[i][0] for i in ids]
        return self.sides[side, account]

    def select(self, r: dict) -> list[str]:
        """Полный состав выборки. Пустой список счетов значит «весь файл»."""
        found = set()
        for a in r["accounts"] or [None]:
            ids, starts = self.side(r["side"], a)
            low = 0 if r["since"] is None else bisect_left(starts, r["since"]); high = len(ids) if r["start_by"] is None else bisect_right(starts, r["start_by"])
            if r["end_by"] is not None: high = min(high, bisect_right(starts, r["end_by"]))
            found.update(i for i in ids[low:high] if (r["end_by"] is None or self.at[i][1] <= r["end_by"]) and (r["party"] is None or r["party"] in (self.t[i].sender_account_id, self.t[i].receiver_account_id)))
        return sorted(found, key=self.key)

    def measured(self, r: dict, without=()) -> tuple[int, str, str, tuple[str, ...]]:
        """(число, ids_hash, rows_hash, показанные ID)."""
        k = canonical_json([r, sorted(without)])
        if k not in self.done:
            ids = [i for i in self.select(r) if i not in set(without)]
            self.done[k] = len(ids), hash_json(sorted(ids)), self.rows_hash(ids), tuple(ids[-SHOWN:])
        return self.done[k]

    def rows_hash(self, ids) -> str: return hash_json([[i, self.hash[i]] for i in sorted(set(ids))])

    def scope(self, r: dict, text: str, without=(), excluded=()) -> dict:
        count, ids, rows, shown = self.measured(r, without)
        return dict(r, text=text, without=tuple(sorted(without)), count=count, ids_hash=ids, rows_hash=rows, shown=shown, excluded=tuple(x for x in excluded if x["count"]))


RULE = ("rule", "side", "accounts", "since", "start_by", "end_by", "party")
rule_of = lambda scope: {k: list(scope[k]) if k == "accounts" else scope[k] for k in RULE}


class Builder:
    """Сборка записей. Каждая функция from_… зависит только от результата запуска, поэтому запись можно построить снова и сравнить."""
    def __init__(self, result, now: datetime | None = None, reason: str = "собрано из результата запуска"):
        if not result.accepted: raise ValueError("Файл отклонён проверкой M01: доказательств нет.")
        self.r, self.ds, self.run_id, self.reason = result, result.dataset, result.run_id, reason
        self.rows, self.t = Rows(self.ds), self.ds.by_id; self.at = self.rows.at
        self.modules = {m["module_id"]: m for m in result.passport["modules"]}; self.env = environment()
        self.now = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        self.records, self.roles, self.absent, self.methods, self.hashes, self.built = {}, {}, {}, {}, {}, {}

    # --- источники
    @cached_property
    def links(self): return {**self.r.flow.link, **{x.link_id: x for x in self.r.scenarios.versions().links}}
    @cached_property
    def paths(self): return {**self.r.flow.path, **{x.path_id: x for x in self.r.scenarios.versions().paths}}
    @cached_property
    def scores(self):
        from .compat_v9 import assess_v9
        return {x.assessment_id: x for x in assess_v9(self.r).assessments}
    @cached_property
    def general(self):
        """C-02 всех модулей, кроме показателей отдельных операций M05: те строятся по запросу."""
        s = self.r.scenarios
        rows = (*self.r.quality.results, *self.r.operations.totals, *self.r.flow.results, *(x for h in self.r.habits.values() for x in h.results), *(as_c02(x) for x in (*s.moment, *s.findings)))
        return {x.result_id: x for x in rows}
    @cached_property
    def unordered(self): return {f"{u.in_txn}>{u.out_txn}": u for u in self.r.flow.undetermined}

    def object(self, kind: str, id: str, part: str = "", subject: str = ""):
        """Объект источника или None, если такого в этом запуске нет."""
        if kind == "C-02.scenario":
            f = self.r.scenarios.by_id.get(id)
            if f is None or not part: return f
            name, _, n = part.partition(":")
            return f.numbers.get("fr2_seconds") if name == "timing" else dict(getattr(f, name)[int(n)]) if int(n) < len(getattr(f, name)) else None
        if kind == "C-04.link": return self.links.get(id)
        if kind == "C-04": return self.paths.get(id)
        if kind == "C-05": return self.scores.get(id)
        if kind == "C-01": return self.t.get(id)
        if kind == "C-04.undetermined": return self.unordered.get(id)
        if kind == "C-02": return self.general.get(id) or next((x for x in (self.once(self.r.operations.of, subject) if subject in self.t else ()) if x.result_id == id), None)
        if kind == "C-03":
            p = self.profile(subject, part) if subject in self.r.accounts.profiles and (not part or part in self.t) else None
            return p if p and p.profile_id == id else None
        raise ValueError(f"неизвестный вид источника {kind}")

    def profile(self, account: str, before: str = ""):
        k = ("profile", account, before)
        if k not in self.built: self.built[k] = self.r.accounts.before(before, account) if before else self.r.accounts.profiles[account]
        return self.built[k]

    def hash_of(self, kind, id, part="", subject="") -> str | None:
        k = kind, id, part
        if k not in self.hashes:
            x = self.object(kind, id, part, subject)
            self.hashes[k] = None if x is None else self.rows.hash[id] if kind == "C-01" else content_of(plain(x) if kind == "C-04.undetermined" else x)
        return self.hashes[k]

    def source(self, kind, x, id, part="", subject="", parent=None) -> dict:
        return dict(type=kind, id=id, part=part, subject=subject, time_slice=getattr(x, "time_slice", None), cut_ts=getattr(x, "cut_ts", None), hash=self.hash_of(kind, id, part, subject), evidence_id=parent)

    # --- метод
    def method(self, module: str, formula: str) -> dict:
        if (module, formula) not in self.methods:
            need = NEEDS[module]; codes = [[m, self.modules[m]["code_hash"]] for m in need] + ([["V9", v9_code()]] if module == "V9" else [])
            self.methods[module, formula] = dict(module_id=module, formula_id=formula, formula_version=FORMULAS[module][formula], algo_version="9" if module == "V9" else self.modules[module]["version"],
                                                 code_hash=hash_json(codes), params_hash=hash_json([[m, self.modules[m]["params_hash"]] for m in need]), environment_hash=hash_json(self.env))
        return self.methods[module, formula]

    # --- запись
    @cached_property
    def notes(self) -> dict[str, list[dict]]:
        """Замечания M01 и M03 к отдельным строкам. На роль и вывод они не влияют."""
        out = defaultdict(list)
        for i, t in self.t.items():
            out[i] += [dict(code=c, transaction_id=i, text=m01_validation.CATALOG[c][1] if c in m01_validation.CATALOG else c) for c in t.quality_flags]
            if t.ts_precision == "minute": out[i].append(dict(code="TS-MINUTE", transaction_id=i, text="время записано без секунд"))
        for r in self.r.quality.results:
            if r.metric in ("possible_duplicates", "amount_outliers", "unordered_linked_operations"):
                for i in r.source_transaction_ids: out[i].append(dict(code=r.formula_id, transaction_id=i, text=dict(possible_duplicates="возможный дубль", amount_outliers="сумма резко выделяется в файле", unordered_linked_operations="порядок со связанной операцией неизвестен")[r.metric]))
        return out

    def record(self, *, statement, claim, subject, sources, family, why, step=(), others=None, accounts=None, scopes=(), kind="calculation", route_id=None, module=None, formula=None, metric=None, unit=None, status=None, model="single", siblings=(),
               value=None, lower=None, upper=None, raw=None, slice_=None, cut_ts=None, countable=False, limitations=(), uncertainty=(), missing=(), alternatives=(), assumptions=(), confidence=(None, None, None)) -> Evidence:
        ops = {k: tuple(dict.fromkeys(v)) for k, v in dict(step=step, **(others or {})).items() if v}; used = [i for v in ops.values() for i in v]
        if missing_ids := [i for i in used if i not in self.t]: raise ValueError(f"операции нет в наборе: {missing_ids[0]}")
        calc = kind == "calculation"; times = sorted(self.t[i].ts_local for i in used) or list(self.ds.period); accounts = accounts or {}
        sides = {k: tuple(sorted({getattr(self.t[i], f"{k}_account_id") for i in ops.get("step", ())})) for k in ("sender", "receiver")}
        d = dict(claim_key="", route_id=route_id, calc_id=None, kind=kind, contract_version=CONTRACT, statement=statement, claim_type=claim, subject_type=subject[0], subject_id=subject[1], metric=metric, unit="KZT_minor" if unit == "tiyn" else unit,
                 value_status=status or ("ok" if calc else None), model=model if calc else None, siblings=tuple(siblings), value=value, lower=lower, upper=upper, raw=raw, dataset_id=self.ds.dataset_id, time_from=times[0], time_to=times[-1], operations=ops,
                 accounts={k: v for k, v in dict(subject=tuple(accounts.get("subject", ())), **sides).items() if v}, scopes=tuple(scopes), time_slice=slice_, cut_ts=cut_ts, run_id=self.run_id if calc else None,
                 **(self.method(module, formula) if calc else dict.fromkeys(("module_id", "formula_id", "formula_version", "algo_version", "code_hash", "params_hash", "environment_hash"))), method_hash=None,
                 rows_hash=hash_json([self.rows.rows_hash(used), [s["rows_hash"] for s in scopes]]) if calc else None, input_hash=None, sources=tuple(sources), document_id=None, signal_family=family, origin_key="", data_key="", countable=countable, countable_reason=why,
                 limitations=tuple(dict.fromkeys(limitations)), uncertainty=tuple(dict(kind=k, effect=e, text=x) for k, e, x in uncertainty), missing=tuple(missing), alternatives=tuple(alternatives), assumptions=tuple(assumptions),
                 data_quality=tuple(n for i in dict.fromkeys(used) for n in self.notes.get(i, ())), confidence=confidence[0], confidence_scope=confidence[1], confidence_basis=confidence[2],
                 verification=dict(status="pending", scope="calculation" if calc else "source", checks=(), checked_at=None, reason="проверка ещё не выполнялась"), currency=dict(status="current", changes=(), successor_id=None, reason="получено в этом запуске"),
                 created_at=self.now, reason_created=self.reason)
        d.update(keys(d)); e = check("C-06", seal(d)); self.records.setdefault(e.evidence_id, e)
        return e

    def absence(self, kind, id, slice_, cut_ts, metric, model, status, reason):
        x = Absent(self.run_id, kind, id, slice_ or "", cut_ts, metric, model, status, reason); self.absent[x] = None

    def once(self, how, *args):
        """Одинаковые записи одного источника строятся один раз."""
        k = (how.__name__, *args)
        if k not in self.built: self.built[k] = how(*args)
        return self.built[k]

    # --- C-01
    def from_row(self, i: str) -> list[Evidence]:
        t = self.t[i]
        return [self.record(kind="source_row", statement=f"Строка {t.source_line}: {i}, {t.ts_local}, {t.sender_account_id} → {t.receiver_account_id}, {money(t.amount_minor)}.", claim="fact", subject=("transaction", i), sources=[self.source("C-01", None, i)], family="CONTEXT",
                            why="строка файла — основа расчётов, а не довод", step=(i,), raw=dict(t.raw), limitations=("Файл показывает операцию, но не её назначение.",), missing=NOTHING_ELSE)]

    # --- C-04.link: границы, три модели учёта, совместимость
    def from_link(self, id: str) -> list[Evidence]:
        x = self.links[id]; a, i, o = x.account_id, x.in_txn, x.out_txn; b = x.basis or dict(until=None, excluded=()); s = x.scenario
        without = [k for k in b["excluded"] if a in (self.t[k].sender_account_id, self.t[k].receiver_account_id)]
        scope = self.rows.scope(moves("both", a, end_by=b["until"]), f"все операции счёта {a}" + (f", закончившиеся к {x.cut_ts}" if x.cut_ts else " в файле"), without, [dict(reason="direct_return", count=len(without))])
        note = f"При наименьшем возможном остатке {money(s['opening'])} границы от {money(s['lower'])} до {money(s['upper'])}" + (f"; если на счёте было не меньше {money(s['opening_to_break'])}, связь необязательна." if s["opening_to_break"] else ".")
        doubt = [("opening_balance", "range", "Начальный остаток счёта неизвестен. " + note), ("fungible_money", "variants", NOT_SAME)]
        if x.rivals: doubt.append(("rival_paths", "variants", f"Тот же расход мог быть оплачен другими поступлениями: {len(x.rivals)}."))
        if x.same_time_in: doubt.append(("same_time_order", "range", f"Одновременно пришло поступлений: {len(x.same_time_in)}; вместе они могли оплатить от {money(x.group_bounds[0])} до {money(x.group_bounds[1])}, при наименьшем остатке — от {money(s['group'][0])} до {money(s['group'][1])}."))
        if any(l["account_id"] == a for l in self.r.flow.truncated): doubt.append(("search_limit", "limitation", "Поиск M09 на этом счёте достиг предела: связей может быть больше."))
        no_model = "при таком остатке порядок операций, нужный модели, невозможен"; have = lambda m: x.conventions is not None
        family = [dict(name="bounds", status="ok", reason="")] + [dict(name=m, status="ok" if have(m) else "not_computed", reason="" if have(m) else no_model) for m in MODEL] + [dict(name="compatibility", status="ok", reason="")]
        base = dict(subject=("route", rid := route("link", (i, o))), route_id=rid, sources=[self.source("C-04.link", x, id)], family="FLOW", step=(i, o), others=dict(rival=x.rivals), accounts=dict(subject=(a,)), scopes=[scope], slice_=x.time_slice, cut_ts=x.cut_ts, module="M09",
                    why="связь показывает возможность, а не довод", missing=NOTHING_ELSE, alternatives=("расход мог быть оплачен деньгами, которые уже были на счёте", "суммы и время могли совпасть случайно"))
        near = lambda name: [k for k in family if k["name"] != name]; from_to = f"поступления {i} ({money(x.in_minor)}) в расход {o}"
        out = [self.record(**base, formula="F-FR-02", metric="linked_amount", unit="KZT_minor", model="bounds", siblings=near("bounds"), lower=x.flow_lower, upper=x.flow_upper, claim="metric", uncertainty=doubt, limitations=(BOUNDS_ONLY,) if not x.flow_lower else (),
                           statement=f"Из {from_to} могло уйти от {money(x.flow_lower)} до {money(x.flow_upper)}.")]
        for m, title in MODEL.items():
            if not have(m): self.absence("C-04.link", id, x.time_slice, x.cut_ts, "linked_amount", m, "not_computed", no_model); continue
            v = x.conventions[m]; low, high = (v, v) if m == "pro_rata" else v
            out.append(self.record(**base, formula="F-FR-02", metric="linked_amount", unit="KZT_minor", model=m, siblings=near(m), value=low if low == high else None, lower=low, upper=high, claim="metric", uncertainty=doubt, limitations=("Это договорённость учёта, а не факт.",),
                                   statement=f"Если {title}, а остаток наименьший возможный, из {from_to} ушло " + (money(low) if low == high else f"от {money(low)} до {money(high)}") + "."))
        out.append(self.record(**base, formula="F-FR-01", metric="compatibility", unit="share", siblings=near("compatibility"), value=x.compatibility, claim="metric", uncertainty=[EXPERT] + doubt[2:], limitations=("Совместимость — мера близости суммы и времени, а не вероятность.",),
                               confidence=(x.confidence, "link_compatibility", "; ".join(x.reasons)), statement=f"Сумма и время операций {i} и {o} совместимы на {x.compatibility:.2f} из 1: " + "; ".join(x.reasons) + "."))
        return out

    # --- C-04: путь
    def from_path(self, id: str) -> list[Evidence]:
        p = self.paths[id]; ops = tuple(s["txn_id"] for s in p.steps); b = p.basis; between = p.intermediate_account_ids
        if b: scope = self.rows.scope(moves("both", *b["accounts"], end_by=b["until"]), "все операции счетов, до которых могли дойти деньги" + (f", закончившиеся к {p.cut_ts}" if p.cut_ts else ""), b["excluded"], [dict(reason="direct_return", count=len(b["excluded"]))])
        elif p.kind == "return": scope = self.rows.scope(moves("both"), "весь файл: возврат ищется по всем счетам")
        else: scope = self.rows.scope(moves("both", *between), "все операции счетов-посредников")
        s = p.scenario; opening = sum(s["opening"].values()) if isinstance(s["opening"], dict) else s["opening"]
        doubt = [("opening_balance", "range", f"Начальные остатки неизвестны. При наименьших возможных, вместе {money(opening)}, границы от {money(s['lower'])} до {money(s['upper'])}."), ("fungible_money", "variants", NOT_SAME)]
        if any(e["type"] == "other_source" for e in p.explanations): doubt.append(("rival_paths", "variants", next(e["text"] for e in p.explanations if e["type"] == "other_source").capitalize() + "."))
        if p.truncated: doubt.append(("search_limit", "limitation", "Поиск M09 достиг предела: могут быть и другие пути."))
        missing_model = "M09 не считает эту модель для цепочек и возвратов" if p.kind in ("chain", "return") else "модель определена не для всех связей набора"
        family = [dict(name="linked_amount:bounds", status="ok", reason="")] + [dict(name=f"linked_amount:{m}", status="ok" if p.conventions else "not_computed", reason="" if p.conventions else missing_model) for m in MODEL] + [dict(name="compatibility:single", status="ok", reason="")]
        if p.return_upper is not None: family += [dict(name="return_share:bounds", status="ok", reason=""), dict(name="return_share:pro_rata", status="ok", reason="")] + [dict(name=f"return_share:{m}", status="not_computed", reason="M09 считает для возврата только предел и пропорцию") for m in ("fifo", "lifo")]
        if p.timing: family += [dict(name=f"set_{k}_compatibility:single", status="ok", reason="") for k in ("full", "sync", "weighted")]
        for n in family:
            if n["status"] == "not_computed": self.absence("C-04", id, p.time_slice, p.cut_ts, *n["name"].split(":"), "not_computed", n["reason"])
        near = lambda metric, model="single": [k for k in family if k["name"] != f"{metric}:{model}"]
        base = dict(subject=("route", rid := route(p.kind, ops)), route_id=rid, sources=[self.source("C-04", p, id)] + [self.source("C-04.link", self.links[k], k) for k in p.link_ids], step=ops, accounts=dict(subject=between), scopes=[scope], slice_=p.time_slice, cut_ts=p.cut_ts, module="M09",
                    why="путь показывает возможность, а не довод", missing=NOTHING_ELSE, alternatives=[e["text"] for e in p.explanations], limitations=p.limitations, claim="metric")
        whole = f"{len(ops)} операций от {ops[0]} до {ops[-1]}"
        amount = dict(base, family="FLOW", formula="F-FR-02", metric="linked_amount", unit="KZT_minor", uncertainty=doubt)
        out = [self.record(**amount, model="bounds", siblings=near("linked_amount", "bounds"), lower=p.flow_lower, upper=p.flow_upper, statement=f"Через путь ({whole}) могло пройти от {money(p.flow_lower)} до {money(p.flow_upper)}.")]
        for m, title in MODEL.items() if p.conventions else ():
            v = p.conventions[m]; low, high = (v, v) if m == "pro_rata" else v
            out.append(self.record(**amount, model=m, siblings=near("linked_amount", m), value=low if low == high else None, lower=low, upper=high, statement=f"Если {title}, через путь ({whole}) прошло " + (money(low) if low == high else f"от {money(low)} до {money(high)}") + "."))
        out.append(self.record(**base, family="FLOW", formula="F-FR-01", metric="compatibility", unit="share", siblings=near("compatibility"), value=p.strength, uncertainty=[EXPERT] + doubt[2:], confidence=(p.confidence, "link_compatibility", "; ".join(p.reasons)),
                               statement=f"Суммы и время пути ({whole}) совместимы на {p.strength:.2f} из 1. Это не вероятность."))
        if p.return_upper is not None:
            sent = f"к отправителю от {money(p.in_minor)}, отправленных операцией {p.source_txn_ids[0]},"
            back = dict(base, family="FLOW", formula="F-FR-03", metric="return_share", unit="share", uncertainty=doubt)
            out.append(self.record(**back, model="bounds", siblings=near("return_share", "bounds"), lower=0, upper=p.return_upper, statement=f"{sent[0].upper() + sent[1:]} могло вернуться от 0 % до {pct(p.return_upper)}."))
            out.append(self.record(**back, model="pro_rata", siblings=near("return_share", "pro_rata"), value=p.return_prorata, statement=f"При пропорциональном делении {sent} вернулось {pct(p.return_prorata)}."))
        for k, title in dict(full="от первого входа до последнего выхода", sync="от последнего входа до первого выхода", weighted="между средними моментами входов и выходов").items() if p.timing else ():
            out.append(self.record(**base, family="CONTEXT", formula="F-FR-04", metric=f"set_{k}_compatibility", unit="share", siblings=near(f"set_{k}_compatibility"), value=p.timing["compatibility"][k], uncertainty=[("timing_choice", "variants", TIMING)],
                                   statement=f"Время набора {title}: {_hours(p.timing[f'{k}_s'])}, совместимость {p.timing['compatibility'][k]:.2f}. На риск это не влияет."))
        return out

    def from_undetermined(self, id: str) -> list[Evidence]:
        u = self.unordered[id]; ops = (u.in_txn, u.out_txn); rid = route("link", ops); scope = self.rows.scope(moves("both", u.account_id), f"все операции счёта {u.account_id} в файле")
        return [self.record(subject=("route", rid), route_id=rid, sources=[self.source("C-04.undetermined", None, id)], family="FLOW", step=ops, accounts=dict(subject=(u.account_id,)), scopes=[scope], slice_="retro", module="M09", formula="F-FR-02", metric="linked_amount", unit="KZT_minor", model="bounds",
                            status="insufficient_data", claim="unknown", why="порядок операций неизвестен: это ни за, ни против", missing=(f"порядок операций {ops[0]} и {ops[1]}", *NOTHING_ELSE), uncertainty=[("same_time_order", "refusal", f"Обе операции прошли в одно время. Если поступление было раньше, связано не больше {money(u.possible_upper)}.")],
                            siblings=[dict(name=m, status="insufficient_data", reason="порядок операций неизвестен") for m in MODEL], statement=f"Связь поступления {ops[0]} и расхода {ops[1]} установить нельзя: они прошли в одно время.")]

    # --- C-02 модулей M03, M05, M09
    def from_metric(self, id: str, subject: str = "") -> list[Evidence]:
        from .m05_transaction import METRICS
        r = self.object("C-02", id, subject=subject); m = METRICS.get(r.metric) if r.subject_type == "transaction" else None
        if r.claim_type == "hypothesis": raise ValueError("это находка M10: запись строится из неё самой")
        doubt, scopes, others, kind, sid = [], [], {}, r.subject_type, r.subject_id; notes = list(r.limitations); past = [i for i in r.source_transaction_ids if i != r.subject_id]
        step = (r.subject_id,) if kind == "transaction" else ()
        if kind == "path": p = self.paths[sid]; step = tuple(s["txn_id"] for s in p.steps); sid = route(p.kind, step); past = []
        siblings = []
        if r.module_id == "M05" and m:
            t = self.t[r.subject_id]; a, now = t.sender_account_id, self.at[r.subject_id][0]; back = dict(burst=self.r.operations.conf["burst_minutes"] * HOUR // 60, day=self.r.operations.conf["split_hours"] * HOUR).get(m.base)
            f = self.r.operations.facts[r.subject_id]; late = 0; until = now
            if r.metric == "amount_z_no_episode": until = now - self.r.operations.conf["episode_hours"] * HOUR; keep = set(self.rows.select(moves("out", a, end_by=until))); late = len(self.rows.select(moves("out", a, end_by=now))) - len(keep); past = [i for i in past if i in keep]
            scopes = [self.rows.scope(moves("out", a, since=None if back is None else now - back, end_by=until, party=t.receiver_account_id if m.base == "payee" else None), f"расходы {a}" + (f" счёту {t.receiver_account_id}" if m.base == "payee" else "") + f", закончившиеся до {r.subject_id}", (r.subject_id,),
                                      [dict(reason="recent_12h", count=late), dict(reason="order_unknown", count=f.unclear)])]
            if r.metric.startswith("amount_z"): doubt.append(TI1); siblings = [dict(name=n, status="ok" if f[n].value is not None else "insufficient_data", reason="" if f[n].value is not None else f[n].reason) for n in ("amount_z", "amount_z_no_episode") if n != r.metric]
            if f.unclear: doubt.append(("same_time_order", "range", f"Порядок относительно операций той же отметки времени неизвестен: {f.unclear}."))
            if f.history_status != "usable": doubt.append(SHORT)
            if len(r.source_transaction_ids) >= SHOWN: past = list(scopes[0]["shown"])       # M05 отдаёт 200 вместе с самой операцией: показываем 200 прошлых
            title = f"{m.title[0].upper()}{m.title[1:]}, операция {r.subject_id}"
        else:
            if r.time_slice == "as_of" and kind == "path": scopes = [self.rows.scope(moves("out", *p.intermediate_account_ids, end_by=max(self.at[i][1] for i in step)), "расходы счетов-посредников до конца пути")]
            elif kind == "account": scopes = [self.rows.scope(moves("both", sid), f"все операции счёта {sid} в файле")]
            else: scopes = [self.rows.scope(moves("both"), "весь файл")]
            title = f"Показатель {r.metric}" + (f", {'счёт' if kind == 'account' else 'операция' if kind == 'transaction' else 'путь' if kind == 'path' else 'набор'} {sid}" if kind != "dataset" else " всего файла")
            if r.metric.startswith("set_"): doubt.append(("timing_choice", "variants", TIMING))
        others = dict(history=past[-SHOWN:]); shown = "нет значения: " + "; ".join(r.missing) if r.value is None else money(r.value) if r.unit in ("tiyn", "KZT_minor") and isinstance(r.value, int) else f"{r.value:.4g}"
        span_ = f" (от {r.lower:.4g} до {r.upper:.4g} из-за неизвестного порядка)" if r.upper is not None and r.value is not None else ""
        why = "качество данных не признак риска" if r.signal_family == "QUALITY" else "показатель сам доводом не служит: его оценивает факт сценария"
        whole = isinstance(r.value, int) or r.value is None
        return [self.record(statement=f"{title}: {shown}{span_}.", claim="unknown" if r.value is None else r.claim_type, subject=("route" if kind == "path" else kind, sid), route_id=sid if kind == "path" else None, sources=[self.source("C-02", r, id, subject=subject)], family=r.signal_family, why=why, step=step, others=others,
                            accounts=dict(subject=(sid,) if kind == "account" else r.source_account_ids[:1]), scopes=scopes, module=r.module_id, formula=r.formula_id, metric=r.metric, unit=r.unit if whole or r.unit not in ("tiyn", "KZT_minor") else "KZT_minor_mean", status=r.status, siblings=siblings, value=r.value,
                            lower=r.lower if r.value is not None else None, upper=r.upper if r.value is not None else None, slice_=r.time_slice, cut_ts=r.cut_ts, limitations=notes, uncertainty=doubt, missing=r.missing or (() if r.value is not None else ("данных недостаточно",)))]

    def operation_metric(self, i: str, name: str) -> Evidence:
        r = next(x for x in self.once(self.r.operations.of, i) if x.metric == name)
        return self.once(self.from_metric, r.result_id, i)[0]

    # --- C-03
    def from_profile(self, account: str, before: str = "") -> list[Evidence]:
        p = self.profile(account, before); until = self.at[before][0] if before else None; scope = self.rows.scope(moves("both", account, end_by=until), f"все операции счёта {account}" + (f", закончившиеся до {before}" if before else " в файле"))
        doubt = [] if p.history_status == "usable" else [SHORT]; doubt.append(("file_edge", "limitation", "Файл видит только часть жизни счёта: что было до и после него, неизвестно."))
        base = dict(subject=("account", account), sources=[self.source("C-03", p, p.profile_id, before, account)], family="CONTEXT", why="облик счёта — описание, а не довод", accounts=dict(subject=(account,)), scopes=[scope], slice_=p.time_slice, cut_ts=p.cut_ts, module="M06", limitations=p.limitations, others=dict(history=scope["shown"]))
        out = []; when = f" перед операцией {before}" if before else " за весь файл"
        for name, formula, unit, title in (("pass_through", "F-AI-01", "share", "Меньшая сторона оборота к большей"), ("hhi_in", "F-AI-02", "share", "Концентрация плательщиков"), ("hhi_out", "F-AI-02", "share", "Концентрация получателей"), ("dormancy_ratio", "F-AI-04", "ratio", "Наибольший перерыв к обычному"),
                                           ("counterparty_overlap", "F-AI-05", "share", "Доля общих контрагентов двух половин периода"), ("activity_change", "F-BI-04", "log10", "Перемена суммы расходов, log10")):
            v = getattr(p, name); why = p.missing.get(name, "")
            out.append(self.record(**base, claim="metric" if v is not None else "unknown", formula=formula, metric=name, unit=unit, status="ok" if v is not None else "not_applicable" if why.startswith("неприменимо") else "insufficient_data", value=v, missing=(why,) if v is None else (), uncertainty=doubt,
                                   statement=f"{title} у счёта {account}{when}: " + (f"{v:.4g}." if v is not None else f"нет значения, {why}.")))
        h, why = p.median_hold_h, p.missing.get("median_hold_h", "")
        for m in ("fifo", "lifo"):
            text = f"Если {MODEL[m]}, деньги обычно лежат на счёте {account}{when} " + (f"{h[m]:.2f} ч; источник виден у {pct(h[f'{m}_seen_share'])} расхода." if h else f"неизвестно сколько: {why}.")
            out.append(self.record(**base, claim="metric" if h else "unknown", formula=HOLD, metric="median_hold_h", unit="hours", model=m, status="ok" if h else "insufficient_data", value=h[m] if h else None, missing=() if h else (why,), statement=text,
                                   siblings=[dict(name="lifo" if m == "fifo" else "fifo", status="ok" if h else "insufficient_data", reason="" if h else why)] + [dict(name="pro_rata", status="not_computed", reason="M06 считает срок удержания только по FIFO и LIFO")],
                                   uncertainty=doubt + [("fungible_money", "variants", "Срок зависит от учётной модели: показаны FIFO и LIFO, ни одна не выбрана.")]))
        self.absence("C-03", p.profile_id, p.time_slice, p.cut_ts, "median_hold_h", "pro_rata", "not_computed", "M06 считает срок удержания только по FIFO и LIFO")
        return out

    def hold(self, before: str, account: str) -> list[Evidence]:
        return [e for e in self.once(self.from_profile, account, before) if e.metric == "median_hold_h"]

    # --- C-05: прежний балл, только справка
    def from_score(self, id: str) -> list[Evidence]:
        a = self.scores[id]; i = a.subject_id; cut = self.t[i].ts_local if a.time_slice == "as_of" else None; scope = self.rows.scope(moves("both", end_by=self.at[i][1] if cut else None), "весь файл" + (f" до операции {i} включительно" if cut else ""))
        doubt = [EXPERT] + ([("order_dependent_score", "range", "Балл зависит от порядка одновременных операций, а порядок неизвестен.")] if a.score is None else [])
        return [self.record(statement=f"Прежний балл редакции 9 для {i}: " + (f"{a.score:.1f} из 100." if a.score is not None else f"не назначен, от {a.lower:.1f} до {a.upper:.1f}."), claim="metric", subject=("transaction", i), sources=[self.source("C-05", a, id)], family="CONTEXT",
                            why="балл редакции 9 — справка: он получен из правил К1–К6, второй раз их считать нельзя", step=(i,), scopes=[scope], module="V9", formula="V9" if a.score is not None else "MD-02", metric="score_v9", unit="points", model="single" if a.score is not None else "bounds", value=a.score, lower=a.lower, upper=a.upper,
                            slice_=a.time_slice, cut_ts=cut, limitations=("Балл задаёт очередь проверки. Это не вероятность нарушения.", *a.analyst_flags), uncertainty=doubt, alternatives=a.counter_signals)]

    # --- находка M10 и её факты
    def from_finding(self, id: str) -> list[Evidence]:
        f = self.r.scenarios.by_id[id]; ops = tuple(s["txn_id"] for s in f.steps if s["role"] != "начало истории"); origin = tuple(s["txn_id"] for s in f.steps if s["role"] == "начало истории")
        if f.time_slice == "as_of": cut = self.at[f.completed_by[0]][1]; when = f"к {f.cut_ts}"
        else: cut, when = None, "по всему файлу"
        kind = f.code + (f":{f.numbers['threshold_tenge']}" if f.code in ("СЦ-4", "СЦ-5") else ""); rid = route(kind, ops); subject = ("route", rid)
        x = Case(ops, self.at, {i: self.t[i].sender_account_id for i in ops}, {i: self.t[i].receiver_account_id for i in ops}, cut, self.modules["M10"]["params"], int(self.modules["M09"]["params"]["window_hours"] * HOUR), {s["txn_id"]: s["role"] for s in f.steps})
        everything = self.rows.scope(moves("both", *f.account_ids, end_by=cut), "все операции счетов находки" + (f", закончившиеся к {f.cut_ts}" if f.cut_ts else ""))
        parents, sources = [], []
        for k in f.link_ids: got = self.once(self.from_link, k); parents += got; sources.append(self.source("C-04.link", self.links[k], k, parent=got[0].evidence_id))
        for k in f.path_ids: got = self.once(self.from_path, k); parents += got; sources.append(self.source("C-04", self.paths[k], k, parent=got[0].evidence_id))
        found = "найдены: " + str(len(f.ordinary)) if f.ordinary else "искать было не по чему" if f.refusals else "не найдены"
        accounts = dict(subject=(f.subject_id,) if f.subject_type == "account" else ())
        base = dict(subject=subject, route_id=rid, accounts=accounts, slice_=f.time_slice, cut_ts=f.cut_ts, module="M10", formula=f.code, assumptions=())
        refused, n = f.verdict == "refused", sum(k["counted"] for k in f.facts)
        doubt = [EXPERT, ("missing_attribute", "limitation", "Назначение платежей и связь владельцев файл не показывает.")]
        if f.truncated: doubt.append(("search_limit", "limitation", "Поиск M09 достиг предела: найдены не все пути."))
        if any("полностью такие же операции" in t for t in f.limitations): doubt.append(("identical_rows", "limitation", "В файле есть неотличимые операции: какая из них входит в находку, определить нельзя."))
        claim = self.record(**{**base, "assumptions": f.assumptions}, statement=f"Операции похожи на сценарий «{f.title}» {when}. Исход M10: {f.verdict_reason}."[:500] if len(f.verdict_reason) < 380 else f"Операции похожи на сценарий «{f.title}» {when}. Основание исхода длиннее записи: см. источник.",
                            claim="hypothesis", metric=f"{f.code}:supporting_facts", unit="count", status="insufficient_data" if refused else "ok", value=None if refused else n, missing=(*f.refusals, *NOTHING_ELSE), step=ops, others=dict(funding=origin), scopes=[everything], sources=[self.source("C-02.scenario", f, id)] + sources, family=f.signal_family,
                            why="это гипотеза: считаются её факты, а не она сама", limitations=(*f.limitations, f"Возражения в файле: {found}."), uncertainty=doubt, alternatives=f.alternatives)
        out, link = [claim], lambda e, role, why, rule: self.roles.__setitem__((claim.evidence_id, e.evidence_id), Role(claim.evidence_id, e.evidence_id, role, why, rule))
        for e in parents: link(e, "context", "основа расчёта: показывает возможность, а не довод", "M09")

        def split(ids):
            """Операции записи: шаги самой находки и остальные."""
            own = tuple(i for i in ids if i in ops)
            return own or ops, tuple(i for i in ids if i not in ops)
        seen = defaultdict(int)

        def name(code): seen[code] += 1; return f"{f.code}:{code}" + (f"#{seen[code]}" if seen[code] > 1 else "")
        for k, fact in enumerate(f.facts):
            scopes, needs = FACTS[f.code, fact["code"]](x); roots = []
            for module, a, b in needs: roots += [self.operation_metric(a, b)] if module == "M05" else self.hold(a, b)
            step, rest = split(fact["source_transaction_ids"]); role = role_of(fact["kind"], fact["state"]); unknown = fact["state"] == "unknown"
            side = OUTSIDE.get(fact["code"], "history")
            if fact["code"] == "payees_forwarded": step, rest = (*step, *rest), ()
            others = {side: rest} if rest else {}; past = [i for e in roots for i in e.operations.get("history", ())]
            if past: others["history"] = (*others.get("history", ()), *sorted(set(past) - set(step), key=self.rows.key)[-SHOWN:])
            vague = [EXPERT] + ([TI1] if fact["code"] in ("unusual_amount", "ti1_dependent") else []) + ([SHORT] if unknown else [])
            family = "CONTEXT" if fact["kind"] == "context" else FAMILY.get(fact["code"], f.signal_family)
            e = self.record(**base, statement=fact["text"][0].upper() + fact["text"][1:] + ".", claim="unknown" if unknown else "interpretation", metric=name(fact["code"]), unit="flag", status="insufficient_data" if unknown else "ok", value=None if unknown else int(fact["state"] == "yes"), missing=(fact["text"],) if unknown else (),
                            step=step, others=others, scopes=[self.rows.scope(r, "операции для сравнения") for r in scopes], family=family, countable=role == "supports" and not unknown, why=ROLE_WHY[role], limitations=BASE, uncertainty=vague, alternatives=f.alternatives,
                            sources=[self.source("C-02.scenario", f, id, f"facts:{k}")] + [dict(e.sources[0], evidence_id=e.evidence_id) for e in roots[::1] if e.evidence_id == next(y for y in roots if y.sources[0]["id"] == e.sources[0]["id"]).evidence_id])
            out.append(e); link(e, role, ROLE_WHY[role], f"{fact['kind']}:{fact['state']}")
            for y in roots: link(y, "context", "число, на котором стоит факт", y.module_id)
        for k, o in enumerate(f.ordinary):
            if o["code"] not in ORDINARY_CODES: raise KeyError(f"незнакомое объяснение {o['code']}")
            step, rest = split(o["source_transaction_ids"]); roots = [self.operation_metric(i, m) for m in ORDINARY.get(o["code"], ()) for i in (ops[1:] if f.code == "СЦ-1" else ops[-1:])]
            e = self.record(**base, statement=o["text"][0].upper() + o["text"][1:] + ".", claim="interpretation", metric=name(o["code"]), unit="flag", value=1, step=step, others=dict(history=rest), scopes=[everything], family=f.signal_family, countable=True, why=ROLE_WHY["contradicts"], uncertainty=[EXPERT],
                            limitations=("Обычное объяснение ослабляет гипотезу, но законность не доказывает.",) + (("Показаны не больше 20 операций.",) if len(o["source_transaction_ids"]) >= 20 else ()), sources=[self.source("C-02.scenario", f, id, f"ordinary:{k}")] + [dict(y.sources[0], evidence_id=y.evidence_id) for y in roots])
            out.append(e); link(e, "contradicts", ROLE_WHY["contradicts"], "ordinary")
            for y in roots: link(y, "context", "число, на котором стоит объяснение", y.module_id)
        for k, v in f.numbers.get("fr2_seconds", {}).items():
            e = self.record(**base, statement={"full": "Весь набор длился ", "sync": "От последнего взноса до вывода прошло ", "weighted": "Между средними моментами взносов и вывода прошло "}[k] + _hours(v) + ". На исход это не влияет.", claim="metric", metric=f"{f.code}:set_{k}_seconds", unit="seconds", value=v, step=ops, scopes=[everything], family="CONTEXT",
                            why="вопрос FR-2 открыт: только справка", siblings=[dict(name=f"set_{n}_seconds", status="ok", reason="") for n in ("full", "sync", "weighted") if n != k], uncertainty=[("timing_choice", "variants", TIMING)], limitations=BASE, sources=[self.source("C-02.scenario", f, id, "timing:0")])
            out.append(e); link(e, "context", "вопрос FR-2 открыт: только справка", "FR-2")
        return out

    # --- наборы
    def attempt(self, kind: str, how, *args) -> list[Evidence]:
        """Сбой одной записи не теряется и не останавливает остальные: он попадает в absent со status = error."""
        had = len(self.records), len(self.roles)
        try: return self.once(how, *args)
        except Exception as error:
            for box, n in zip((self.records, self.roles), had):                 # частично собранное не сохраняется
                for k in list(box)[n:]: del box[k]
            self.built = {k: v for k, v in self.built.items() if not isinstance(v, list) or all(not isinstance(e, Evidence) or e.evidence_id in self.records for e in v)}
            self.absence(kind, args[0], None, None, "", "", "error", f"{type(error).__name__}: {error}"); return []

    def main(self) -> "Builder":
        """Основной режим: всё, на чём стоят находки обоих срезов, и строки их операций."""
        s = self.r.scenarios
        for f in (*s.moment, *s.findings): self.attempt("C-02.scenario", self.from_finding, f.finding_id)
        for i in sorted({i for e in self.records.values() for i in e.operations.get("step", ())}, key=self.rows.key): self.attempt("C-01", self.from_row, i)
        return self

    def request(self, what: str) -> list[Evidence]:
        """По запросу: всё об операции, счёте или одном результате по его ID."""
        out = []
        if what in self.t:
            out += self.attempt("C-01", self.from_row, what)
            for r in self.r.operations.of(what): out += self.attempt("C-02", self.from_metric, r.result_id, what)
            for r in self.r.flow.results:
                if r.subject_id == what: out += self.attempt("C-02", self.from_metric, r.result_id)
            for x in self.links.values():
                if what in (x.in_txn, x.out_txn): out += self.attempt("C-04.link", self.from_link, x.link_id)
            for k, u in self.unordered.items():
                if what in (u.in_txn, u.out_txn): out += self.attempt("C-04.undetermined", self.from_undetermined, k)
            for a in self.scores.values():
                if a.subject_id == what: out += self.attempt("C-05", self.from_score, a.assessment_id)
        elif what in self.r.accounts.profiles:
            out += self.attempt("C-03", self.from_profile, what)
            for r in self.r.quality.results:
                if r.subject_id == what: out += self.attempt("C-02", self.from_metric, r.result_id)
        elif what in self.r.scenarios.by_id: out += self.attempt("C-02.scenario", self.from_finding, what)
        elif what in self.links: out += self.attempt("C-04.link", self.from_link, what)
        elif what in self.paths: out += self.attempt("C-04", self.from_path, what)
        elif what in self.general and self.general[what].claim_type != "hypothesis": out += self.attempt("C-02", self.from_metric, what)
        elif what.startswith("asm_") and what in self.scores: out += self.attempt("C-05", self.from_score, what)
        elif (story := next((x for x in self.r.scenarios.stories.items if x.story_id == what), None)):
            for k in story.finding_ids: out += self.attempt("C-02.scenario", self.from_finding, k)
        else: raise ValueError(f"«{what}» — не операция, не счёт и не результат этого запуска")
        return out

    def again(self, e: Evidence) -> Evidence | None:
        """Построить ту же запись заново по её первому источнику. None — такого вывода в этом запуске нет."""
        if not e.sources: return None
        s = e.sources[0]; how = {"C-01": (self.from_row, s["id"]), "C-04.link": (self.from_link, s["id"]), "C-04": (self.from_path, s["id"]), "C-05": (self.from_score, s["id"]), "C-02": (self.from_metric, s["id"], s["subject"]), "C-03": (self.from_profile, s["subject"], s["part"]),
                                 "C-02.scenario": (self.from_finding, s["id"]), "C-04.undetermined": (self.from_undetermined, s["id"])}[s["type"]]
        if s["type"] != "C-03" and self.object(s["type"], s["id"], "", s["subject"]) is None: return None
        rows = self.once(*how)
        return next((x for x in rows if (x.kind, x.metric, x.model) == (e.kind, e.metric, e.model)), None)

    def set(self) -> EvidenceSet:
        manifest = dict(modules=[{k: m[k] for k in ("module_id", "version", "code_hash", "params", "params_hash")} for m in self.r.passport["modules"]], versions=self.r.passport["versions"], evidence=dict(module_id=MODULE, version=VERSION, contract=CONTRACT, code_hash=code_hash(*FILES)))
        run = dict(run_id=self.run_id, dataset_id=self.ds.dataset_id, sha256=self.ds.sha256, rows=len(self.t), manifest=manifest, environment=dict(self.env, python=platform.python_version()), result_hash=self.r.passport["result_hash"],
                   source_rows={i: dict(line=self.t[i].source_line, raw=self.t[i].raw, hash=self.rows.hash[i]) for i in sorted({i for e in self.records.values() for v in e.operations.values() for i in v})})
        rank = lambda e: (e.time_slice or "", e.cut_ts or "", e.time_from, e.kind, e.metric or "", e.model or "", e.evidence_id)
        return EvidenceSet(run, {e.evidence_id: e for e in sorted(self.records.values(), key=rank)}, tuple(sorted(self.roles.values(), key=lambda r: (r.claim_id, r.role, r.evidence_id))), tuple(sorted(self.absent, key=lambda a: canonical_json([getattr(a, f.name) for f in fields(a)]))))


def collect(result, request: tuple[str, ...] = (), now: datetime | None = None) -> EvidenceSet:
    """Доказательства основного режима и всё, что запрошено по ID."""
    b = Builder(result, now).main()
    for what in request: b.request(what)
    return b.set()
