"""Технические проверки записей C-06. STEP-6_PLAN, раздел 11.

verified значит «ссылки и расчёт верны» и ничего не говорит о подозрении. Проверка не меняет запись: она возвращает исходы и статус.
Сбой самой проверки — это not_possible с текстом ошибки, а не успех.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import cached_property
from math import log10
from statistics import median

from .contracts import CONFIDENCE_SCOPES, Evidence, check
from .evidence_rules import FORMULAS, decide
from .identity import hash_json
from .m12_evidence import Builder, content_hash, flat, keys, row_hash, rule_of

REPLAY_LIMIT = 10_000                                 # до стольких операций повтор запуска выполняется сам
FORBIDDEN = ("преступ", "мошен", "виновн", "виноват", "отмыв", "доказано")
COMMON = ("V-01", "V-02", "EC-01", "EC-02", "EC-03", "EC-04", "EC-05", "EC-08")
REQUIRED = {"calculation": (*COMMON, "V-03а", "V-03б", "V-03в", "V-04", "V-05", "EC-06"), "source_row": (*COMMON, "V-03б"), "document": ("EC-01", "EC-03", "EC-08", "REF"), "analyst_note": ("EC-01", "EC-03", "EC-08", "REF")}
SCOPE = {"calculation": "calculation", "source_row": "source", "document": "reference", "analyst_note": "reference"}
KEPT = ("uncertainty", "alternatives", "limitations", "missing", "assumptions", "data_quality", "siblings", "lower", "upper", "confidence", "confidence_scope", "confidence_basis", "countable", "countable_reason", "route_id", "scopes", "accounts", "operations")


class Fail(Exception): """Найдено несоответствие."""
class Impossible(Exception): """Проверить нечем."""
class NotApplicable(Exception): """К этой записи проверка не относится."""


def need(ok: bool, text: str):
    if not ok: raise Fail(text)


class PlainFile:
    """Строки CSV, прочитанные отдельно от M01 и M02: короткие формулы V-02 и V-03в идут прямо от них."""
    def __init__(self, raw: bytes):
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
        self.raw = {r["transaction_id"].strip(" "): r for r in rows}

    @cached_property
    def moves(self):
        out = {"in": defaultdict(list), "out": defaultdict(list)}
        for i, r in self.raw.items():
            a, b = r["sender_account"].strip(" "), r["receiver_account"].strip(" ")
            if a != b: out["out"][a].append(i); out["in"][b].append(i)
        for side in out.values():
            for v in side.values(): v.sort(key=self.time)
        return out

    def time(self, i) -> datetime:
        text = self.raw[i]["timestamp"].strip(" ")
        try: t = datetime.fromisoformat(text)
        except ValueError: raise NotApplicable("запись времени не разбирается простой функцией")
        if t.tzinfo is not None or text.count(":") < 2: raise NotApplicable("у времени нет секунд или указан пояс: порядок простой функцией не проверяется")
        return t

    def amount(self, i) -> int:
        try: v = Decimal(self.raw[i]["amount"].strip(" ")) * 100
        except InvalidOperation: raise NotApplicable("запись суммы не разбирается простой функцией")
        return int(v)

    def by(self, i): return self.raw[i]["sender_account"].strip(" ")
    def to(self, i): return self.raw[i]["receiver_account"].strip(" ")
    def before(self, side, account, moment, since=None): return [i for i in self.moves[side].get(account, ()) if self.time(i) < moment and (since is None or self.time(i) >= since)]


# --- V-03в: короткие формулы от строк CSV. conf — настройки модулей из паспорта
def _pool(e: Evidence, f: PlainFile):
    """Счёт связи от начала файла: (события по времени, наименьший возможный остаток на начало)."""
    i, o = e.operations["step"]; a = f.to(i); skip = set(e.scopes[0]["without"]); until = datetime.fromisoformat(e.cut_ts) if e.cut_ts else None
    rows = sorted((f.time(k), k in f.moves["out"][a], k) for k in {*f.moves["in"][a], *f.moves["out"][a]} - skip if until is None or f.time(k) <= until)
    if len({t for t, _, _ in rows}) != len(rows): raise NotApplicable("на счёте есть одновременные операции: простая формула порядка не выбирает")
    total = low = 0
    for _, out, k in rows: total += -f.amount(k) if out else f.amount(k); low = min(low, total)
    return rows, -low


def _amount(e, f, conf):
    if len(e.operations["step"]) != 2 or e.sources[0]["type"] != "C-04.link": raise NotApplicable("отдельная формула есть только для одной связи; путь подтверждает повтор")
    i, o = e.operations["step"]
    if e.model == "bounds": return dict(lower=0, upper=min(f.amount(i), f.amount(o)))
    rows, opening = _pool(e, f)
    if e.model == "pro_rata":
        pool, part = Fraction(opening), Fraction(0)
        for _, out, k in rows:
            if not out: pool += f.amount(k); part += f.amount(k) if k == i else 0; continue
            share = part * f.amount(k) / pool
            if k == o: return dict(value=int(share))
            pool -= f.amount(k); part -= share
    lots = [["начало", opening]]
    for _, out, k in rows:
        if not out: lots.append([k, f.amount(k)]); continue
        left, got = f.amount(k), 0
        while left:
            lot = lots[0 if e.model == "fifo" else -1]; take = min(left, lot[1]); left -= take; lot[1] -= take; got += take if lot[0] == i else 0
            if not lot[1]: lots.remove(lot)
        if k == o: return dict(value=got)
    raise Fail("расхода нет среди операций счёта")


def _ramp(x, zero, one): return min(1.0, max(0.0, (x - zero) / (one - zero)))


def _compatibility(e, f, conf):
    if len(e.operations["step"]) != 2 or e.sources[0]["type"] != "C-04.link": raise NotApplicable("отдельная формула есть только для одной связи; путь подтверждает повтор")
    i, o = e.operations["step"]; c = conf["M09"]; r = f.amount(o) / f.amount(i); h = (f.time(o) - f.time(i)).total_seconds() / 3600
    return dict(value=_ramp(r, .75, .85) * _ramp(r, 1.10, 1.02) * .5 ** (max(0, h - c["delay_free_hours"]) / c["half_life_hours"]))


def _z(f, conf, o, hours=0):
    c = conf["M05"]; t = f.time(o); limit = t - timedelta(hours=hours); past = [log10(f.amount(k)) for k in f.moves["out"].get(f.by(o), ()) if f.time(k) < limit and k != o]                                     # ровно на границе операция ещё не закончилась
    if len(past) < c["min_history"]: return None
    m = median(past)
    return (log10(f.amount(o)) - m) / max(1.4826 * median([abs(x - m) for x in past]), c["scale_floor"])


def _return(e, f, conf):
    ops = e.operations["step"]
    if e.model != "bounds": raise NotApplicable("долю при смешивании подтверждает повтор")
    first = f.amount(ops[0]); home = sum(f.amount(k) for k in ops if f.to(k) == f.by(ops[0])); need(e.lower == 0 and 0 < e.upper <= min(1, home / first) + 1e-9, f"возврат {e.upper} больше того, что пришло отправителю")
    return {}


def _share_out(e, f, conf):
    c = conf["M10"]; ops = e.operations["step"]; shares = []
    for o in ops[1:]:
        a, t = f.by(o), f.time(o); since = t - timedelta(hours=c["forward_hours"]); came = sum(f.amount(k) for k in f.moves["in"][a] if since <= f.time(k) < t); went = sum(f.amount(k) for k in f.moves["out"][a] if since <= f.time(k) <= t); shares.append(went / came)
    return min(shares) >= c["forward_share"]


def _fresh(e, f, conf):
    ops = e.operations["step"]; a = f.by(ops[0]); begin = min(map(f.time, ops)); past = f.before("out", a, begin)
    return None if len(past) < conf["M10"]["min_history"] else not {f.to(k) for k in past} & {f.to(k) for k in ops}


def _funded(e, f, conf):
    c = conf["M10"]; ops = e.operations["step"]; begin = min(map(f.time, ops)); total = sum(map(f.amount, ops)); a = f.by(ops[0]); near = begin - timedelta(hours=c["fund_hours"])
    return any(f.amount(k) >= c["fund_share"] * total for k in f.before("in", a, begin, near))


def _unusual(e, f, conf):
    z = [(_z(f, conf, o), _z(f, conf, o, conf["M05"]["episode_hours"])) for o in e.operations["step"]]
    if e.value is None: return None if all(None in v for v in z) else "есть с чем сравнить"
    return min(z[0]) >= conf["M10"]["z_unusual"]


FACT_FORMULAS = {
    "СЦ-1:most_forwarded": _share_out, "СЦ-1:new_payee": _fresh, "СЦ-1:unusual_amount": _unusual, "СЦ-4:new_payees": _fresh, "СЦ-7:new_payees": _fresh, "СЦ-8:new_intermediaries": _fresh, "СЦ-4:single_funding": _funded, "СЦ-5:single_funding": _funded, "СЦ-6:single_funding": _funded,
    "СЦ-2:fast_circle": lambda e, f, c: max(map(f.time, e.operations["step"])) - min(map(f.time, e.operations["step"])) <= timedelta(hours=c["M10"]["return_fast_hours"]),
    "СЦ-3:many_payers": lambda e, f, c: len({f.by(i) for i in e.operations["step"]}) >= c["M10"]["collect_many"], "СЦ-7:several_payees": lambda e, f, c: len({f.to(i) for i in e.operations["step"]}) > 1,
    "СЦ-9:different_days": lambda e, f, c: len({f.time(i).date() for i in e.operations["step"]}) >= c["M10"]["hub_days"],
    "СЦ-8:synchronous": lambda e, f, c: max(map(f.time, e.operations["step"])) - min(map(f.time, e.operations["step"])) <= timedelta(hours=c["M10"]["fan_sync_hours"])}
FORMULA = {"linked_amount": _amount, "compatibility": _compatibility, "return_share": _return, "amount_z": lambda e, f, c: dict(value=_z(f, c, e.subject_id)), "amount_z_no_episode": lambda e, f, c: dict(value=_z(f, c, e.subject_id, c["M05"]["episode_hours"]))}


class Checker:
    """builder — запуск, из которого взяты записи; replay — сборка из отдельного повторного запуска; raw — байты исходного CSV."""
    def __init__(self, builder: Builder, replay: Builder | None = None, raw: bytes | None = None, known_runs=(), now: datetime | None = None):
        self.b, self.replay, self.known = builder, replay, set(known_runs); self.file = PlainFile(raw) if raw is not None else None
        self.conf = {m: v["params"] for m, v in builder.modules.items()}; self.rows_seen = {}
        self.now = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")

    @staticmethod
    def ids(e: Evidence) -> list[str]: return [i for v in e.operations.values() for i in v]

    def own_run(self, e: Evidence):
        if e.run_id is None or e.run_id == self.b.run_id: return
        if e.run_id in self.known: raise Impossible("запись другого запуска: код или настройки той версии сейчас не загружены")
        raise Fail(f"запуск {e.run_id} неизвестен")

    # --- ссылки и строки
    def v01(self, e):
        need(e.dataset_id == self.b.ds.dataset_id, "набор другой")
        for i in self.ids(e): need(i in self.b.t, f"операции {i} нет в наборе")
        for v in e.accounts.values():
            for a in v: need(a in self.b.r.accounts.profiles, f"счёта {a} нет в наборе")
        for i in e.operations.get("step", ()):
            t = self.b.t[i]; need(t.sender_account_id in e.accounts.get("sender", ()) and t.receiver_account_id in e.accounts.get("receiver", ()), f"стороны операции {i} записаны неверно")

    def row(self, i: str):
        if i not in self.rows_seen:
            raw, t = self.file.raw.get(i), self.b.t[i]; bad = ""
            if raw is None: bad = f"строки {i} нет в исходном файле"
            elif row_hash(raw) != self.b.rows.hash[i]: bad = f"хэш строки {i} не совпал с файлом"
            else:
                try:
                    if self.file.amount(i) != t.amount_minor: bad = f"сумма {i} не совпала с файлом"
                    if self.file.time(i).isoformat(sep=" ") != t.ts_local: bad = f"время {i} не совпало с файлом"
                except NotApplicable: pass                                   # строка совпала по хэшу, а её разбор проверяет повтор
                if (self.file.by(i), self.file.to(i)) != (t.sender_account_id, t.receiver_account_id): bad = f"стороны {i} не совпали с файлом"
            self.rows_seen[i] = bad
        need(not self.rows_seen[i], self.rows_seen[i])

    def v02(self, e):
        if e.kind == "source_row":
            i = e.subject_id; have = self.file.raw.get(i) if self.file else self.b.t[i].raw
            need(e.raw == have, f"значения строки {i} не совпали с файлом")
        if self.file is None: raise Impossible("исходного файла нет: сверка возможна только с сохранённой строкой")
        for i in self.ids(e): self.row(i)

    # --- расчёт
    def v03a(self, e):
        self.own_run(e); m = self.b.method(e.module_id, e.formula_id); d = flat(e)
        for k, v in m.items(): need(d[k] == v, f"{k} не совпал с паспортом запуска")
        for k, v in keys(d).items():
            if k not in ("origin_key", "data_key"): need(d[k] == v, f"{k} не совпал после пересчёта")
        need(e.rows_hash == _rows(self.b, e), "rows_hash не совпал после пересчёта")

    def v03b(self, e):
        if e.run_id is not None: self.own_run(e)
        if self.replay is None: raise Impossible("повтор запуска не выполнялся")
        again = self.replay.again(e)
        if again is None: raise Fail("повтор запуска не дал такой записи")
        if again.content_hash != e.content_hash:
            a, b = flat(again), flat(e); raise Fail("повтор дал другое содержание: " + ", ".join(k for k in a if a[k] != b[k] and k not in ("content_hash", "evidence_id", "created_at", "verification", "currency", "reason_created")))

    def v03c(self, e):
        if self.file is None: raise Impossible("исходного файла нет")
        self.own_run(e); how = FORMULA.get(e.metric) or FACT_FORMULAS.get(e.metric)
        if how is None: raise NotApplicable("отдельной формулы для этого показателя нет; число подтверждает повтор")
        if e.module_id not in ("M05", "M09", "M10"): raise NotApplicable("отдельной формулы для этого модуля нет")
        if e.value_status != "ok" and e.metric == "linked_amount": raise NotApplicable("результата нет: пересчитывать нечего")
        got = how(e, self.file, self.conf)
        if not isinstance(got, dict): got = dict(value=None if got is None else int(got) if isinstance(got, bool) else got)
        for k, v in got.items():
            have = getattr(e, k)
            if k == "value" and have is None and e.lower is not None and v is not None: need(e.lower <= v <= e.upper, f"отдельная формула дала {v}, это вне пределов записи"); continue
            need(have == v if v is None or have is None or isinstance(v, (int, str)) else abs(have - v) <= 1e-9 * max(1, abs(v)), f"отдельная формула дала {v}, в записи {have}")

    def v04(self, e):
        if e.time_slice != "as_of": raise NotApplicable("срез по всему файлу")
        at = self.b.at; now = [at[i][1] for i, t in self.b.t.items() if t.ts_local == e.cut_ts] if e.cut_ts not in self.moments else self.moments[e.cut_ts]
        self.moments[e.cut_ts] = now; need(bool(now), "в момент среза операций нет"); last = max(now)
        for i in {*self.ids(e), *(i for s in e.scopes for i in s["shown"])}: need(at[i][1] <= last, f"операция {i} позже момента {e.cut_ts}")
        for s in e.sources: need(s["time_slice"] != "retro" and (s["cut_ts"] is None or s["cut_ts"] <= e.cut_ts), f"источник {s['id']} видел более поздние операции")

    @cached_property
    def moments(self): return {}

    def v05(self, e): need(FORMULAS.get(e.module_id, {}).get(e.formula_id) == e.formula_version, f"формулы {e.formula_id} версии {e.formula_version} нет в модуле {e.module_id}")

    # --- запись
    def ec01(self, e):
        h = content_hash(e); need(e.content_hash == h, "содержание не совпало с content_hash"); need(e.evidence_id == "evd_" + h[:16], "evidence_id не соответствует содержанию")

    def ec02(self, e):
        if e.run_id is not None: self.own_run(e)
        need(bool(e.sources), "источника нет")
        for n, s in enumerate(e.sources):
            x = self.b.object(s["type"], s["id"], s["part"], s["subject"]); need(x is not None, f"источник {s['id']} не найден")
            need(self.b.hash_of(s["type"], s["id"], s["part"], s["subject"]) == s["hash"], f"содержание источника {s['id']} другое")
            whole = self.b.object(s["type"], s["id"], "" if s["type"] != "C-03" else s["part"], s["subject"]); need((getattr(whole, "time_slice", None), getattr(whole, "cut_ts", None)) == (s["time_slice"], s["cut_ts"]) or s["type"] == "C-01", f"срез источника {s['id']} записан неверно")
            if n == 0 and s["time_slice"] and e.kind == "calculation": need(s["time_slice"] == e.time_slice and (s["cut_ts"] == e.cut_ts or s["type"] == "C-05"), f"источник {s['id']} относится к другому срезу")
            if s["evidence_id"]: need(s["evidence_id"] in self.b.records, f"доказательство-источник {s['evidence_id']} не найдено")

    def ec03(self, e):
        try: check("C-06", e)
        except ValueError as error: raise Fail(str(error))

    def rebuilt(self, e) -> Evidence:
        if e.run_id is not None: self.own_run(e)
        x = self.b.again(e); need(x is not None, "источник такой записи не даёт"); return x

    def ec04(self, e):
        a, b = flat(self.rebuilt(e)), flat(e); lost = [k for k in KEPT if a[k] != b[k]]; need(not lost, "отличается от источника: " + ", ".join(lost))

    def ec05(self, e): k = keys(flat(e)); need((e.origin_key, e.data_key) == (k["origin_key"], k["data_key"]), "ключи повтора не соответствуют операциям и семейству")

    def ec06(self, e):
        for s in e.scopes:
            for a in s["accounts"]: need(a in self.b.r.accounts.profiles, f"счёта {a} нет в наборе")
            count, ids, rows, shown = self.b.rows.measured(rule_of(s), s["without"]); need((count, ids, rows, shown) == (s["count"], s["ids_hash"], s["rows_hash"], tuple(s["shown"])), f"выборка «{s['text']}» по своему правилу даёт другой состав")

    def ec08(self, e):
        text = e.statement.lower(); need(not (bad := [w for w in FORBIDDEN if w in text]), f"запрещённые слова: {bad}"); need(e.confidence_scope is None or e.confidence_scope in CONFIDENCE_SCOPES, "область уверенности не разрешена")
        if e.kind in ("calculation", "source_row"): need(self.rebuilt(e).statement == e.statement, "текст не соответствует полям источника")

    def ref(self, e): raise Impossible("ссылка на документ проверяется человеком; содержание программа не проверяет")

    HOW = {"V-01": v01, "V-02": v02, "V-03а": v03a, "V-03б": v03b, "V-03в": v03c, "V-04": v04, "V-05": v05, "EC-01": ec01, "EC-02": ec02, "EC-03": ec03, "EC-04": ec04, "EC-05": ec05, "EC-06": ec06, "EC-08": ec08, "REF": ref}

    def one(self, code: str, e: Evidence) -> dict:
        try: self.HOW[code](self, e); return dict(code=code, result="pass", text="")
        except Fail as x: return dict(code=code, result="fail", text=str(x))
        except Impossible as x: return dict(code=code, result="not_possible", text=str(x))
        except NotApplicable as x: return dict(code=code, result="not_applicable", text=str(x))
        except Exception as x: return dict(code=code, result="not_possible", text=f"проверка не выполнена: {type(x).__name__}: {x}")

    def verify(self, e: Evidence) -> dict:
        checks = tuple(self.one(c, e) for c in REQUIRED.get(e.kind, COMMON)); status = decide(c["result"] for c in checks)
        why = "; ".join(f"{c['code']}: {c['text']}" for c in checks if c["result"] == ("fail" if status == "rejected" else "not_possible"))
        return dict(status=status, scope=SCOPE.get(e.kind, "reference"), checks=checks, checked_at=self.now, reason=why or "все обязательные проверки пройдены: ссылки и расчёт верны. Подозрение это не подтверждает")


def _rows(b: Builder, e: Evidence) -> str:
    return hash_json([b.rows.rows_hash(Checker.ids(e)), [b.rows.measured(rule_of(s), s["without"])[2] for s in e.scopes]])


# --- проверки набора: EC-07, EC-09, EC-10
def set_problems(records) -> list[str]:
    """Причины, по которым набор нельзя записать: повтор ID или содержания, цикл в источниках."""
    out, ids, contents = [], {}, {}
    for e in records:
        if ids.setdefault(e.evidence_id, e.content_hash) != e.content_hash: out.append(f"EC-07: под ID {e.evidence_id} две разные записи")
        if contents.setdefault(e.content_hash, e.evidence_id) != e.evidence_id: out.append(f"EC-07: одна запись под разными ID: {e.evidence_id}")
    up = {e.evidence_id: [s["evidence_id"] for s in e.sources if s["evidence_id"]] for e in records}; state = {}
    for start in up:
        stack = [(start, iter(up[start]))] if start not in state else []
        if stack: state[start] = 1
        while stack:
            node, rest = stack[-1]; step = next(rest, None)
            if step is None: state[node] = 2; stack.pop()
            elif state.get(step) == 1: out.append(f"EC-09: цикл источников через {step}"); return out
            elif step not in state: state[step] = 1; stack.append((step, iter(up.get(step, ()))))
    return out


def conflicts(records, reproduced: set[str]) -> dict[str, str]:
    """EC-10. Разные числа при одном calc_id: {evidence_id: причина отказа}. Остаётся только значение, которое воспроизвёл повтор."""
    groups, out = defaultdict(list), {}
    for e in records:
        if e.calc_id: groups[e.calc_id].append(e)
    for rows in groups.values():
        if len({(e.value, e.lower, e.upper) for e in rows}) < 2: continue
        good = {(e.value, e.lower, e.upper) for e in rows if e.content_hash in reproduced}
        for e in rows:
            if len(good) != 1 or (e.value, e.lower, e.upper) not in good: out[e.evidence_id] = "EC-10: при том же расчёте получено другое число" + ("" if good else ", и повтор не подтвердил ни одного")
    return out
