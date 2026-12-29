"""Единый результат редакции 9: таблицы, карточки, граф и экспорт читают только Result. Stage 5 (trace_lite) не импортируется."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import networkx as nx
import pandas as pd

from . import explain as ex
from .core import INF, Data, View, accounts, level
from .io import Dataset, load_bytes

VERSION = "редакция 9"
SLICES = dict(retro="Ретроспектива", moment="На момент операции")
LEVELS = dict(High="высокий", Medium="средний", Low="низкий")
FLOWS = ("transit", "ring", "collect")
ROLE_NOTE = "Роль в маршруте не доказывает нарушения и баллов не добавляет."


@dataclass(frozen=True)
class Result:
    version: str
    sha256: str
    warnings: tuple
    transactions: pd.DataFrame   # порядок исходного файла; retro и moment — разные колонки
    accounts: pd.DataFrame       # own — на момент, context — ретроспектива
    schemes: pd.DataFrame        # только ретроспектива
    graph: nx.MultiDiGraph       # одно ребро — одна строка CSV
    data: Data = field(repr=False)
    scored: dict = field(repr=False)
    ends: dict = field(repr=False)
    context_facts: dict = field(repr=False)

    def index(self, tid):
        return self.data.id.index(tid)

    def view(self, x, cut):
        return View(self.data, INF if cut == "retro" else self.data.t[x])

    def transaction(self, tid):
        return self.transactions.loc[self.transactions.transaction_id == tid].iloc[0]

    def card(self, tid, cut):
        """Фактические основания балла операции в одном срезе."""
        x = self.index(tid); s = self.scored[cut][x]; d = self.data; v = self.view(x, cut)
        value = float(self.transaction(tid)[cut])
        out = dict(transaction_id=tid, slice=cut, score=value, level=LEVELS[level(value)], counted=[], other=[], checks=[], why=[], marks=[], future=())
        if d.s[x] == d.r[x]:
            out["why"] = ["Перевод самому себе: не оценивается и в потоки не входит"]
            return out
        plan = self.plan(s); z = s["size"]
        for name, c in s["criteria"].items():
            if c:
                e = ex.criterion(v, x, c); e["points"] = s["parts"].get(name, 0.0)
                out["counted" if e["points"] > 1e-9 else "other"].append(e)
        if z["full"] > 1e-9 or s["parts"].get("size"):
            e = ex.amount(v, x, z, plan); e["points"] = s["parts"].get("size", 0.0)
            out["counted" if e["points"] > 1e-9 else "other"].append(e)
        for e in out["other"]: e["zero"] = self.zero(s, e)
        out["counted"].sort(key=lambda e: -e["points"])
        out["future"] = tuple(sorted({i for e in out["counted"] + out["other"] if e["name"] != "size" for i in e["operations"] if d.t[self.index(i)] > d.t[x]}))
        out["checks"] = self.checks(v, x, s)
        out["why"] = self.why(v, x, s, out)
        out["bounds"], out["upper"] = (s["lo"], s["hi"]), s["up"]
        out["combination"] = self.combination(s, out)
        out["marks"] = self.marks(v, x, s, cut)
        return out

    @staticmethod
    def plan(s):
        return {k for n in ("series", "threshold") if s["criteria"].get(n) for k in s["criteria"][n]["ops"]}

    @staticmethod
    def zero(s, e):
        """Почему найденный сигнал не добавил баллов."""
        if e["strength"] <= 1e-9:
            c = s["criteria"].get("series")
            if e["name"] == "series" and c["facts"][0][1] is None: return "привычность серии оценить нельзя, истории меньше трёх дней"
            if e["name"] == "series": return "отклонения от поведения этого счёта нет"
            return "условие выполнено слишком слабо"
        if e["name"] in FLOWS: return "то же движение денег уже оценено более сильным критерием"
        if s["flow"] and s["parts"].get(s["flow"]): return "операция оплачена пересланными деньгами: её размер и темп — следствие потока и второй раз не учитываются" if s["rho"] > 1 - 1e-9 else "слабее уже учтённого сигнала"
        return "описывает те же операции, учтён более сильный признак"

    @staticmethod
    def combination(s, out):
        if len(out["counted"]) < 2: return ""
        if any(e["name"] in FLOWS for e in out["counted"]):
            return f"Движение денег {ex.ru(s['F'], 4)} и действия отправителя {ex.ru(s['B'], 4)}, коэффициент смешивания ρ = {ex.ru(s['rho'], 2)} (0 — независимы, 1 — берётся больший)"
        return "Темп и сумма — разные наблюдения: каждый сигнал закрывает часть оставшегося пути до 100"

    def checks(self, v, x, s):
        """Что проверено и не подтвердилось — с измеренными значениями."""
        d, out, z = self.data, [], s["size"]
        if not any(s["criteria"].get(n) for n in FLOWS):
            out.append(f"Движение денег: {d.r[x]} переслал дальше {ex.percent(v.passed(x)[0])} за 12 ч, для транзита нужно больше 80%; операция оплачена недавними поступлениями на {ex.percent(v.funded(x))}. Возврата и сбора не найдено")
        if not s["criteria"].get("series"):
            n = max(sum(0 <= d.t[k] - d.t[j] <= 3600 for k in v.out(d.s[x])) for j in v.out(d.s[x]) if 0 <= d.t[x] - d.t[j] <= 3600)
            out.append(f"Серия: {ex.count(n, 'перевод', 'перевода', 'переводов')} за час, нужно больше двух на сумму от 50 000 ₸")
        if not s["criteria"].get("threshold"):
            out.append("Суммы под порогом: трёх переводов этому получателю за сутки чуть ниже круглой границы нет")
        if z["full"] <= 1e-9:
            small = f"сумма {ex.money(d.a[x])} не больше 50 000 ₸" if d.a[x] <= 5e6 else ""
            ratio = f"в {ex.ru(z['ratio'], 2)} раза к обычной, учитывается больше 3" if z["ratio"] else "других исходящих нет"
            out.append(f"Сумма: {ratio}" + (f"; {small}" if small else ""))
        return out

    def why(self, v, x, s, out):
        d, value, c4 = self.data, out["score"], s["criteria"].get("series")
        why = []
        if not out["counted"]: return ["Ни один критерий не дал баллов"]
        first = out["counted"][0]
        full = first["name"] != "size" and all(f == "подтверждён" for *_, f in first["facts"])
        if value >= 70:
            if full: why.append(f"Подтверждены все факты критерия «{first['title']}»: {'; '.join(f'{n} — {w}' for n, w, _ in first['facts'])}.")
            if abs(value - 75) < 1e-6: why.append("75 — верх шкалы этого критерия: схема подтверждена полностью. Одинаковый балл получают случаи разной силы. Это экспертная категория для очереди проверки, а не вероятность преступления.")
        elif value >= 40 and first["name"] == "series":
            ops = c4["ops"]; most = max(v.passed(j)[0] for j in ops); z = s["size"]
            size = f"сумма в {ex.ru(z['ratio'], 2)} раза к обычной" + (f" даёт только {ex.ru(100 * z['known'])} балла из 100 по своей шкале" if z["known"] > 1e-9 else ", учитывается больше 3") if z["ratio"] else "сравнить сумму не с чем"
            why += [f"Почему не High. Ночь, скорость и новые получатели описывают одну и ту же серию и уже учтены вместе: {ex.count(len(ops), 'перевод', 'перевода', 'переводов')} при полной силе с 8, это {ex.ru(100 * c4['s'], 2)} балла.",
                    f"Независимых признаков для High не хватает: получатели серии переслали дальше не больше {ex.percent(most)}; платежей под порогом {'нет' if not s['criteria'].get('threshold') else 'недостаточно'}; {size}.",
                    "Ночное время само по себе ничего не доказывает: без отклонения от поведения счёта оно даёт 0 баллов."]
        elif value >= 40 and first["name"] == "size":
            why.append("Почему не High. Единственный признак — сумма; один он не поднимается выше 50. Движение денег, серия и платежи под порогом не подтвердились.")
        elif value >= 40:
            weak = [f"{n}: {w} ({f})" for n, w, f in first["facts"] if f != "подтверждён"]
            why.append("Почему не High. Не подтверждено полностью: " + ("; ".join(weak) if weak else "условие критерия выполнено частично") + ".")
        elif first["name"] == "size" and s["size"]["n"] >= 3 and s["size"]["ratio"] > 10:
            r = d.p["ratio"] * d.p["ratio_span"] ** (.4 / d.p["amount_hi"])
            why.append(f"Почему не Medium. Для 40 баллов сумма должна быть в {ex.ru(r)} раза больше обычной, здесь — в {ex.ru(s['size']['ratio'])}. Граница следует из экспертной шкалы и данными не доказана.")
        return [w.replace("..", ".") for w in why]

    def marks(self, v, x, s, cut):
        """Нейтральные отметки: баллов не дают."""
        d, m, z = self.data, [], s["size"]
        only = s["F"] == 0 and set(s["parts"]) <= {"size"} and s["parts"] and not (s["criteria"].get("series") and s["criteria"]["series"]["s"])
        if only:
            lo, hi = v.size_range(x, self.plan(s))
            if level(100 * lo) != level(100 * hi):
                m.append(("unstable", f"Уровень неустойчив: без одной операции истории балл от {ex.score(100 * lo)} до {ex.score(100 * hi)}. Нужна ручная проверка."))
        for l in v.linked_inflow(x):
            i = l["inflow"]
            m.append(("linked", f"Связанное поступление: за {ex.ru(l['days'])} дн. до этого {d.s[x]} получил {ex.money(d.a[i])} от {d.s[i]} ({d.id[i]}). Эта операция — {ex.percent(l['share'])} той суммы, между ними потрачено {ex.percent(l['spent_between'])}. Возможный источник денег, а не доказательство схемы; баллов не добавляет."))
        c = s["criteria"].get("series")
        if c and c["facts"][0][1] is None:
            m.append(("no_history", f"Привычность серии оценить нельзя: меньше трёх дней истории. Верхняя граница балла {ex.score(s['up'])}."))
        elif s["up"] > s["R"] + .05:
            m.append(("upper", f"Часть данных неизвестна. Если бы они подтвердились, балл был бы не выше {ex.score(s['up'])}."))
        return m


def _components(items):
    """Объединяет наборы операций одной схемы, если у них есть общие операции."""
    groups = []
    for ops in items:
        hit = [g for g in groups if g & ops]
        groups = [g for g in groups if not g & ops] + [set(ops).union(*hit)]
    return groups


def _schemes(d, v, retro):
    raw = defaultdict(list)
    for x in range(d.n):
        for name, c in retro[x]["criteria"].items():
            if not c or c["s"] <= 0: continue
            if name in FLOWS and retro[x]["flow"] != name: continue
            key = d.s[min(c["outs"])] if name == "collect" else (d.s[x], d.r[x]) if name == "threshold" else d.s[x] if name == "series" else c["ops"] if name == "ring" else ""
            raw[name, key].append(set(c["ops"]))
    small = [set().union(*z) for (n, _), z in raw.items() if n == "threshold"]    # серия внутри платежей под порогом — та же схема
    rows, ringed = [], [set(k) for n, k in raw if n == "ring"]
    for (name, _), sets in raw.items():
        for g in _components(sets):
            if name == "transit" and any(g <= r for r in ringed) or name == "series" and any(g <= r for r in small): continue
            ops = tuple(sorted(g)); main = max(ops, key=lambda i: (retro[i]["criteria"].get(name) or dict(s=0))["s"])
            roles = {}
            outs = {d.s[i] for i in ops}; inn = {d.r[i] for i in ops}
            for a in dict.fromkeys(x for i in ops for x in (d.s[i], d.r[i])):       # порядок маршрута, а не алфавит
                if name == "ring": roles[a] = "начало и конец кольца" if a == d.s[ops[0]] else "промежуточный счёт кольца"
                elif name == "transit": roles[a] = "промежуточный счёт" if a in outs and a in inn else "первый отправитель" if a in outs else "последний получатель"
                elif name == "collect": roles[a] = "счёт сбора" if a in outs and a in inn else "плательщик" if a in outs else "получатель выведенного"
                else: roles[a] = "отправитель серии" if a in outs else "получатель серии"
            lead = ex.criterion(v, main, retro[main]["criteria"][name])["lead"]
            if name == "transit": lead = f"{ex.count(len(ops), 'перевод', 'перевода', 'переводов')} через {', '.join(a for a, r in roles.items() if r.startswith('пром'))}, первый {ex.money(d.a[ops[0]])}, последний {ex.money(d.a[ops[-1]])}, за {ex.span(d.t[ops[-1]] - d.t[ops[0]])}"
            rows.append(dict(rule=name, title=ex.TITLES[name], description=lead, operations=tuple(d.id[i] for i in ops), roles=roles, start=ex.BASE + timedelta(seconds=d.t[ops[0]]), retro=max(retro[i]["R"] for i in ops)))
    rows.sort(key=lambda r: (r["start"], r["rule"]))
    return pd.DataFrame([dict(scheme_id=f"V{k + 1:03d}", **r) for k, r in enumerate(rows)], columns=["scheme_id", "rule", "title", "description", "operations", "roles", "start", "retro"])


def _ends(d, v, retro):
    """Поступления, на которых остановились деньги схем: основания контекста получателя."""
    out = defaultdict(list)
    for a, ins in d.inn.items():
        for i in ins:
            for name, c in retro[i]["criteria"].items():
                if c and name != "series" and c["s"] > 0 and v.passed(i)[0] < d.p["pass0"] and (c["ops"][-1] == i if name in ("transit", "ring") else name == "threshold" or i in c["outs"]):
                    out[a].append((d.id[i], name, c["s"]))
    return dict(out)


def analyze(ds: Dataset) -> Result:
    d = Data(ds.rows); v = View(d)
    retro = [v.score(i) for i in range(d.n)]; moment = [View(d, d.t[i]).score(i) for i in range(d.n)]
    acc = accounts(d, retro, moment, v); schemes = _schemes(d, v, retro); ends = _ends(d, v, retro); ix = {t: i for i, t in enumerate(d.id)}
    one = lambda s: round(s["R"], 6)                                           # одно число для экрана, графа и экспорта
    of_tx, of_acc = defaultdict(list), defaultdict(dict)
    for s in schemes.itertuples():
        for i in s.operations: of_tx[i].append(s.scheme_id)
        for a, r in s.roles.items(): of_acc[a][s.scheme_id] = r

    def reason(i, scored, view):
        s = scored[i]
        if not s["parts"]: return "Ни один критерий не дал баллов"
        n = max(s["parts"], key=s["parts"].get)
        lead = ex.amount(view, i, s["size"], Result.plan(s))["lead"] if n == "size" else ex.criterion(view, i, s["criteria"][n])["lead"]
        return f"{ex.TITLES[n]}: {lead}"
    rows = []
    for r in ds.rows:
        i = ix[r["transaction_id"]]
        rows.append(dict(transaction_id=d.id[i], timestamp=ex.BASE + timedelta(seconds=d.t[i]), sender_account=d.s[i], receiver_account=d.r[i], amount=d.a[i] / 100, channel=r["channel"], city=r["city"],
                         retro=one(retro[i]), moment=one(moment[i]), retro_level=LEVELS[level(one(retro[i]))], moment_level=LEVELS[level(one(moment[i]))],
                         retro_reason=reason(i, retro, v), moment_reason=reason(i, moment, View(d, d.t[i])), scheme_ids=tuple(of_tx[d.id[i]])))
    t = pd.DataFrame(rows)
    recs = []
    for a, x in acc.items():
        known = x["own"] is not None or x["context"] > 0
        total = round(x["R"], 6) if known else None
        own = None if x["own"] is None else round(x["own"], 6)
        best = max(((moment[i]["R"], -i) for i in d.out.get(a, [])), default=(0, 0))
        recs.append(dict(account=a, risk=total, risk_level=LEVELS[level(total)] if known else "не оценён", own=own, own_level="не оценён" if own is None else LEVELS[level(own)], own_operation=d.id[-best[1]] if own else "",
                         context=round(x["context"], 6), source="нет оснований для оценки" if not known else "собственные действия" if (x["own"] or 0) >= x["context"] else "контекст получателя",
                         roles=tuple(dict.fromkeys(of_acc[a].values())), scheme_ids=tuple(of_acc[a]),
                         out_count=len(d.out.get(a, [])), out_sum=sum(d.a[i] for i in d.out.get(a, [])) / 100, in_count=len(d.inn.get(a, [])), in_sum=sum(d.a[i] for i in d.inn.get(a, [])) / 100,
                         age=v.age(a, d.t[-1])))
    accounts_frame = pd.DataFrame(recs).set_index("account")
    for c in ("risk", "own"): accounts_frame[c] = accounts_frame[c].astype(float)
    g = nx.MultiDiGraph()
    for r in accounts_frame.itertuples():
        g.add_node(r.Index, retro=r.risk, retro_level=r.risk_level, moment=r.own, moment_level=r.own_level)
    for r in t.itertuples():
        g.add_edge(r.sender_account, r.receiver_account, key=r.transaction_id, amount=r.amount, timestamp=r.timestamp, retro=r.retro, moment=r.moment, retro_level=r.retro_level, moment_level=r.moment_level)
    return Result(VERSION, ds.sha256, ds.warnings, t, accounts_frame, schemes, nx.freeze(g), d, dict(retro=retro, moment=moment), ends, {a: x["facts"] for a, x in acc.items()})


def analyze_bytes(raw: bytes) -> Result:
    return analyze(load_bytes(raw))


def analyze_file(path) -> Result:
    return analyze_bytes(Path(path).read_bytes())
