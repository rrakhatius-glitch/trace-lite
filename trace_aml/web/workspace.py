"""Данные для экрана: берёт готовые результаты M01–M17 и редакции 9 и раскладывает их по страницам.

Ничего не считает заново и не меняет: баллы — из редакции 9, маршруты — из M09, признаки — из M10, роли — из M08, поведение — из M07, дела — из M13, M14, M12, M17, отчёты — из M16.
"""
from __future__ import annotations

import dataclasses
import difflib
import math
import re
from collections import Counter, defaultdict
from functools import cached_property
from hashlib import sha256
from pathlib import Path

import networkx as nx

from .. import advice_text, typology
from ..case_log import Actor, CaseError
from ..case_text import CHECK, NOT_VERDICT, VERSION_STATUS
from ..flow_text import LEVEL, TRUST, conclusion
from ..m01_validation import summary
from ..m08_network import RULES
from ..m09_flow import NOT_SAME, TITLES, money
from ..m13_cases import OUTCOMES, REOPEN, STATUSES, Cases, queue, subject, told
from ..m14_orchestrator import WEIGHT, Orchestrator
from ..m16_report import ACTION, Reports
from ..pipeline import analyze_bytes
from ..scenario_catalog import CATALOG, NOT_PROOF, VERDICTS
from ..scoring import score_bytes
from ..v9_cards import card

OFFICIAL_DATA = "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"
OFFICIAL_RESULTS = "80a5870691b8b260e8f5998a6d43f7f9e561ef5d3079aa57fc16c1616a6962d0"
LOOKALIKE = str.maketrans("АВСЕНКМОРТХУавсенкмортху", "ABCEHKMOPTXYabcehkmoptxy")
MEASURES = dict(amount_z="сумма против обычной, z", amount_rank="место суммы среди прошлых", burst_count="операций в серии", activity_count_ratio="частота против обычной", activity_sum_ratio="оборот против обычного", payee_payments_before="платежей этому получателю раньше", gap_days="дней после прошлого расхода", gap_ratio="перерыв против обычного")
BEHAVIOUR = dict(typical_amount="обычная сумма", amount_to_typical="сумма к обычной", amount_shift="перемена сумм", forwarded_share="доля пересланных поступлений")


class NotFound(LookupError):
    """Такого объекта в файле нет."""


def deep(x):
    """Любой результат модулей — в простые типы для JSON."""
    if dataclasses.is_dataclass(x) and not isinstance(x, type): return {f.name: deep(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, dict): return {str(k): deep(v) for k, v in x.items()}
    if isinstance(x, (set, frozenset)): return sorted(map(deep, x))
    if hasattr(x, "_asdict"): return deep(x._asdict())
    if isinstance(x, (list, tuple)): return [deep(v) for v in x]
    if hasattr(x, "item"): x = x.item()
    if isinstance(x, float) and not math.isfinite(x): return None
    return x if x is None or isinstance(x, (str, int, float, bool)) else str(x)


def num(v) -> float | None:
    """Нет балла — это «нет оснований для оценки», а не ноль."""
    return None if v != v else float(v)


def tenge(v) -> str: return money(round(float(v) * 100))


class Workspace:
    def __init__(self, raw: bytes, name: str, folder: str | Path):
        self.raw, self.name, self.folder = raw, name, Path(folder); self.run = analyze_bytes(raw, name)
        if not self.run.accepted: raise ValueError("Файл не принят: " + "; ".join(summary(self.run.validation.issues)))
        self.scoring = score_bytes(raw, name); self.v9 = self.scoring.result
        if self.v9 is None: raise ValueError("Баллы редакции 9 для этого файла не рассчитаны: " + str(self.scoring.passport.get("export", {}).get("reason", "")))
        self.tx = self.v9.transactions.set_index("transaction_id", drop=False).to_dict("index"); self.acc = {str(k): v for k, v in self.v9.accounts.to_dict("index").items()}
        self.me = Actor("human", "analyst")

    # --- общие справки
    @cached_property
    def ds(self): return self.run.dataset

    @cached_property
    def story_rows(self) -> list[dict]:
        items = self.run.scenarios.stories.items; by = self.run.scenarios.by_id
        return [dict(q, title=q["title"].capitalize(), verdict=q["verdict"], verdict_text=VERDICTS[q["verdict"]][0], entered=money(q["entered_minor"]), finding_ids=list(s.finding_ids), account_ids=list(s.account_ids), reason=by[s.lead_id].verdict_reason, code=by[s.lead_id].code) for q, s in zip(queue(self.run), items)]

    @cached_property
    def by_operation(self) -> dict[str, dict[str, list]]:
        out = defaultdict(lambda: dict(findings=[], paths=[], stories=[]))
        for f in self.run.scenarios.findings:
            for i in {s["txn_id"] for s in f.steps}: out[i]["findings"].append(f.finding_id)
        for p in self.run.flow.paths:
            for i in {s["txn_id"] for s in p.steps}: out[i]["paths"].append(p.path_id)
        for s in self.story_rows:
            for i in s["transaction_ids"]: out[i]["stories"].append(s["story_id"])
        return out

    def _tx(self, i: str) -> dict:
        if i not in self.tx: raise NotFound(f"Операции {i} в файле нет.")
        r = self.tx[i]; o = self.by_operation.get(i, {})
        return dict(id=i, time=str(r["timestamp"]), sender=str(r["sender_account"]), receiver=str(r["receiver_account"]), amount=float(r["amount"]), money=tenge(r["amount"]), channel=str(r["channel"]), city=str(r["city"]), score=float(r["retro"]), level=r["retro_level"],
                    moment=float(r["moment"]), moment_level=r["moment_level"], reason=r["retro_reason"], stories=o.get("stories", []))

    def _acc(self, a: str) -> dict:
        if a not in self.acc: raise NotFound(f"Счёта {a} в файле нет.")
        r = self.acc[a]
        return dict(id=a, score=num(r["risk"]), level=r["risk_level"], own=num(r["own"]), context=num(r["context"]), source=r["source"], roles=[str(x) for x in r["roles"]], out_count=int(r["out_count"]), out_sum=float(r["out_sum"]), in_count=int(r["in_count"]), in_sum=float(r["in_sum"]),
                    out_money=tenge(r["out_sum"]), in_money=tenge(r["in_sum"]), age=None if r["age"] != r["age"] else round(float(r["age"])), network=sorted({RULES[x.role][0] for x in self.run.network.of(a) if x.status == "observed"}))

    def _path(self, p) -> dict:
        ops = [s["txn_id"] for s in p.steps]
        return dict(id=p.path_id, kind=p.kind, title=TITLES[p.kind].capitalize(), transactions=ops, accounts=list(dict.fromkeys(a for s in p.steps for a in (s["from"], s["to"]))), time_from=p.time_from, time_to=p.time_to, hours=round(p.duration_s / 3600, 1), entered=money(p.in_minor), left=money(p.out_minor), left_minor=p.out_minor,
                    share=round(p.passed_share, 3), strength=round(p.strength, 2), level=p.link_level, level_text=LEVEL[p.link_level], confidence=TRUST[p.confidence], lower=money(p.flow_lower), upper=money(p.flow_upper))

    def _finding(self, f) -> dict:
        return dict(id=f.finding_id, code=f.code, title=f.title.capitalize(), verdict=f.verdict, verdict_text=VERDICTS[f.verdict][0], reason=f.verdict_reason, transactions=list(dict.fromkeys(s["txn_id"] for s in f.steps)), accounts=list(f.account_ids), time_from=f.time_from, time_to=f.time_to, steps=deep(f.steps))

    # --- страницы
    def state(self) -> dict:
        files = self.scoring.files; mine = next((sha256(b).hexdigest() for n, b in files.items() if Path(n).name == "results.csv"), None)
        return dict(file=self.name, sha256=self.ds.sha256, official=self.ds.sha256 == OFFICIAL_DATA and mine == OFFICIAL_RESULTS, run_id=self.run.run_id, period=[str(x) for x in (min(t.ts_local for t in self.ds.transactions), max(t.ts_local for t in self.ds.transactions))], transactions=len(self.ds.transactions), accounts=len(self.ds.accounts),
                    limits=[NOT_VERDICT, NOT_PROOF, NOT_SAME], outcomes=OUTCOMES, reopen=REOPEN, statuses=STATUSES)

    def overview(self) -> dict:
        lv = Counter(r["retro_level"] for r in self.tx.values()); la = Counter(r["risk_level"] for r in self.acc.values()); bins = Counter(min(9, int(r["retro"] // 10)) for r in self.tx.values())
        q = self.run.quality; n = self.run.network.summary(); f = self.run.flow.summary()
        return dict(state=self.state(), levels=dict(transactions=dict(lv), accounts=dict(la)), histogram=[bins[k] for k in range(10)], stories=self.story_rows, cases=self.cases()["rows"], network=dict(n, roles={RULES[k][0]: v for k, v in n["roles"].items() if k in RULES}),
                    flow=dict(links=f["links"], paths={TITLES[k]: v for k, v in f["paths"].items() if v}), quality=[dict(title=x.title, status=x.status, text=x.explanation) for x in q.dimensions], turnover=tenge(sum(r["amount"] for r in self.tx.values())))

    def transactions(self) -> dict: return dict(rows=[self._tx(i) for i in self.tx])
    def accounts(self) -> dict: return dict(rows=sorted((self._acc(a) for a in self.acc), key=lambda x: (x["score"] is None, -(x["score"] or 0), x["id"])))

    def transaction(self, i: str) -> dict:
        x = self._tx(i); o = self.by_operation.get(i, dict(findings=[], paths=[], stories=[])); r = self.run; facts = r.operations.facts.get(i)
        links = [dict(id=l.link_id, account=l.account_id, incoming=l.in_txn, outgoing=l.out_txn, level_text=LEVEL[l.link_level], lower=money(l.flow_lower), upper=money(l.flow_upper), reasons=list(l.reasons)) for l in r.flow.links if i in (l.in_txn, l.out_txn)]
        return dict(x, card=deep(card(self.v9, i, "retro")), moment_card=deep(card(self.v9, i, "moment")), findings=[self._finding(r.scenarios.by_id[k]) for k in o["findings"]], paths=[self._path(r.flow.path[k]) for k in o["paths"]], stories=[s for s in self.story_rows if s["story_id"] in o["stories"]], links=links,
                    background=dict(history=facts.history, status=facts.history_status, measures=[dict(title=t, value=deep(facts.measures[k].value), note=facts.measures[k].reason or facts.measures[k].note) for k, t in MEASURES.items() if k in facts.measures]) if facts else None,
                    behaviour=self._behaviour(r.behavior.of_operation(i)), schemes=self._schemes(self.tx[i]["scheme_ids"]), source_line=self.ds.by_id[i].source_line, raw=dict(self.ds.by_id[i].raw))

    def _behaviour(self, rows) -> list[dict]:
        say = lambda x: None if x.value is None else money(round(x.value)) if x.unit == "tiyn" else f"{x.value:.0%}" if x.unit == "share" else f"{x.value:.1f}".replace(".", ",")
        return [dict(id=x.result_id, title=BEHAVIOUR.get(x.metric, x.metric), value=say(x), status=x.status, missing=list(x.missing), note=x.limitations[0] if x.limitations else "", limits=list(x.limitations)) for x in rows]

    def _schemes(self, ids) -> list[dict]:
        ids = set(ids); return [dict(id=r.scheme_id, title=r.title, text=r.description, transactions=list(r.operations), roles={str(k): v for k, v in r.roles.items()}, score=float(r.retro)) for r in self.v9.schemes.itertuples() if r.scheme_id in ids]

    def account(self, a: str) -> dict:
        x = self._acc(a); r = self.run; ds = self.ds; p = r.accounts.profiles[a]; ch = r.behavior.changes.get(a); peers = r.behavior.peers(a) if a in r.behavior.changes else None
        ops = sorted({t.transaction_id for t in (*ds.incoming(a), *ds.outgoing(a))}, key=lambda i: (self.tx[i]["timestamp"], i)); mine = set(ops)
        keep = dict(median_in="обычное поступление", median_out="обычный расход", active_days="дней с операциями", n_payers="плательщиков", n_payees="получателей", pass_through="ушло от полученного", night_share="доля ночных", counterparty_overlap="общих контрагентов", max_gap_h="самый долгий перерыв, ч")
        fmt = lambda k, v: None if v is None else money(round(v)) if k.startswith("median") else f"{v:.0%}" if k in ("pass_through", "night_share", "counterparty_overlap") else f"{v:.0f}"
        return dict(x, operations=[dict(self._tx(i), side="out" if self.tx[i]["sender_account"] == a else "in") for i in ops], profile=[dict(title=t, value=fmt(k, getattr(p, k)), missing=p.missing.get(k)) for k, t in keep.items()], history=p.history_status, limits=list(p.limitations),
                    behaviour=self._behaviour(r.behavior.of(a)), change=deep(ch), line=[dict(id=v[0][0] if v[0] else None, time=v[1], amount=v[2] / 100, usual=v[3] / 100) for v in r.behavior.line(a)] if ch else [], peers=None if peers is None else dict(status=peers.status, reason=peers.reason),
                    network_roles=[self._role(v) for v in r.network.of(a)], cycles=[dict(accounts=list(c.accounts), operations=[list(e) for e in c.episodes]) for c in r.network.cycles if a in c.accounts],
                    findings=[self._finding(f) for f in r.scenarios.findings if a in f.account_ids], paths=[self._path(v) for v in r.flow.paths if mine & {s["txn_id"] for s in v.steps} and any(a in (s["from"], s["to"]) for s in v.steps)], stories=[s for s in self.story_rows if a in s["account_ids"]], schemes=self._schemes(self.acc[a]["scheme_ids"]))

    def _role(self, x) -> dict:
        n = x.numbers
        return dict(role=x.role, title=RULES[x.role][0].capitalize(), observed=x.status == "observed", account=x.account_id, transactions=[*x.in_ids, *x.out_ids], payers=list(x.payers), payees=list(x.payees), received=money(n["received_minor"]), sent=money(n["sent_minor"]), time_from=x.time_from, time_to=x.time_to, rule=x.rule, possible=x.possible,
                    alternatives=list(x.alternatives), limits=list(x.limitations), reason=x.reason, note=x.basis_note)

    def behaviour(self) -> dict:
        """M07 по всем счетам: обычная сумма, перемена, хватает ли истории."""
        rows = []
        for a, c in self.run.behavior.changes.items():
            line = self.run.behavior.line(a); last, usual = (line[-1][2], line[-1][3]) if line else (None, None); x = self._acc(a)
            rows.append(dict(id=a, score=x["score"], level=x["level"], status=c.status, points=c.points, reason=c.reason, side=c.side, start=c.start_ts, seen=c.found_ts, usual=money(round(usual / 100) * 100) if usual else "", last=money(round(last)) if last else "", ratio=f"{last / usual:.1f}".replace(".", ",") if usual else "",
                             line=[dict(id=v[0][0] if v[0] else None, time=v[1], amount=v[2] / 100, usual=v[3] / 100) for v in line] if c.status == "found" else []))
        return dict(rows=sorted(rows, key=lambda r: (-r["points"], r["id"])), note="Это справочный сигнал: на балл он не влияет.")
    # --- сеть
    @cached_property
    def edges(self) -> dict[tuple[str, str], list[str]]:
        out = defaultdict(list)
        for t in self.ds.transactions: out[t.sender_account_id, t.receiver_account_id].append(t.transaction_id)
        return dict(out)

    def _edges(self, inside) -> list[dict]:
        return [{"from": a, "to": b, "count": len(v), "sum": sum(self.tx[i]["amount"] for i in v), "money": tenge(sum(self.tx[i]["amount"] for i in v)), "score": max(self.tx[i]["retro"] for i in v), "time": min(str(self.tx[i]["timestamp"]) for i in v), "transactions": v} for (a, b), v in self.edges.items() if a in inside and b in inside]

    @cached_property
    def _layout(self) -> dict:
        g = nx.Graph(); g.add_nodes_from(sorted(self.acc))
        for (a, b), v in sorted(self.edges.items()): g.add_edge(a, b, weight=len(v) + (g[a][b]["weight"] if g.has_edge(a, b) else 0))
        at = nx.spring_layout(g, seed=9, k=2.2 / math.sqrt(max(1, len(g))), iterations=60); far = max(math.hypot(*v) for v in at.values()) or 1
        return {a: (x * m, y * m) for a, (x, y) in at.items() for m in [(max(math.hypot(x, y), 1e-9) / far) ** -.45 / far]}      # плотная середина раздвинута, направления прежние

    def network(self) -> dict:
        n = self.run.network
        return dict(nodes=[dict(self._acc(a), x=round(float(x), 4), y=round(float(y), 4)) for a, (x, y) in self._layout.items()], edges=self._edges(self.acc), roles=[self._role(x) for x in n.roles], cycles=[dict(accounts=list(c.accounts), operations=[list(e) for e in c.episodes]) for c in n.cycles],
                    mutual=[dict(accounts=list(m.accounts), there=list(m.there), back=list(m.back)) for m in n.mutual], groups=[dict(accounts=list(g.accounts), stories=list(g.schemes), shared=list(g.shared)) for g in n.groups], rules={k: dict(title=v[0].capitalize(), rule=next((x.rule for x in n.roles if x.role == k), "")) for k, v in RULES.items()})

    def neighbours(self, a: str, depth: int = 1) -> dict:
        """Соседи на один и два перехода. side: сколько шагов до счёта против денег (минус) или по ходу денег (плюс)."""
        self._acc(a); depth = 2 if depth >= 2 else 1; near = defaultdict(set)
        for x, y in self.edges: near[x].add((y, 1)); near[y].add((x, -1))
        seen = {a: (0, 0)}
        for b, side in sorted(near[a], key=lambda v: (-v[1], v[0])): seen.setdefault(b, (1, side))
        if depth == 2:
            for b in [b for b, v in seen.items() if v[0] == 1]:
                for c, side in sorted(near[b], key=lambda v: (-v[1], v[0])): seen.setdefault(c, (2, 2 * seen[b][1] if side == seen[b][1] else seen[b][1]))
        steps = self.run.network.reach(a, "out").steps + self.run.network.reach(a, "in").steps
        return dict(focus=a, depth=depth, nodes=[dict(self._acc(b), depth=d, side=s) for b, (d, s) in seen.items()], edges=self._edges(set(seen)), roles=[self._role(x) for x in self.run.network.of(a)],
                    chains=[dict(account=s.account_id, via=s.via, operations=[list(o) for o in s.operations[:3]], level=s.level) for s in steps if s.depth == 2 and s.level.startswith("суммы")])

    # --- маршруты
    def flows(self) -> dict: return dict(rows=sorted((self._path(p) for p in self.run.flow.paths), key=lambda x: (x["kind"] != "return", x["kind"] != "chain", -x["left_minor"])), note=NOT_SAME)

    def flow(self, i: str) -> dict:
        p = self.run.flow.path.get(i) or next((x for x in self.run.scenarios.versions().paths if x.path_id == i), None)
        if p is None: raise NotFound("Такого маршрута в этом запуске нет.")
        links = [self.run.flow.link[k] for k in p.link_ids if k in self.run.flow.link]; s = p.scenario; c = p.conventions
        rng = lambda v: money(v[0]) if v[0] == v[1] else f"{money(v[0])} — {money(v[1])}"
        return dict(self._path(p), steps=deep(p.steps), links=[dict(id=x.link_id, account=x.account_id, incoming=x.in_txn, outgoing=x.out_txn, level_text=LEVEL[x.link_level], lower=money(x.flow_lower), upper=money(x.flow_upper), strength=round(x.compatibility, 2), reasons=list(x.reasons)) for x in links], conclusion=conclusion(p), reasons=list(p.reasons), breaks=list(p.breaks),
                    explanations=[dict(text=e["text"], transactions=list(e["source_transaction_ids"])) for e in p.explanations], alternatives=[self._path(self.run.flow.path[k]) for k in p.alternatives if k in self.run.flow.path], least=dict(lower=money(s["lower"]), upper=money(s["upper"])) if s and s.get("lower") is not None else None,
                    conventions=None if c is None else [dict(title="Первые пришли — первые ушли (FIFO)", value=rng(c["fifo"])), dict(title="Последние пришли — первые ушли (LIFO)", value=rng(c["lifo"])), dict(title="Поровну от всех поступлений", value=money(c["pro_rata"]))], note=NOT_SAME)

    # --- признаки
    def typologies(self) -> dict:
        by = self.run.scenarios.summary()["by_code"]
        return dict(cards=[dict(deep(typology.card(c)), counts=dict(by.get(c, {}))) for c in CATALOG], findings=[self._finding(f) for f in self.run.scenarios.findings], verdicts={k: dict(title=v[0], text=v[1]) for k, v in VERDICTS.items()}, note=NOT_PROOF)

    def finding(self, i: str) -> dict:
        f = self.run.scenarios.by_id.get(i)
        if f is None: raise NotFound("Такой находки в этом запуске нет.")
        b = deep(typology.balance(f))
        return dict(self._finding(f), **b, card=deep(typology.card(f.code)), conditions=deep(f.conditions), alternatives=list(f.alternatives), refutes=list(f.refutes), limits=list(f.limitations), assumptions=deep(f.assumptions), paths=[k for k in f.path_ids if k in self.run.flow.path], stories=[s for s in self.story_rows if i in s["finding_ids"]])

    # --- дела: M13 ведёт, M14 советует, M12 хранит доказательства, M17 пишет журнал, M16 собирает отчёт
    def _cases(self) -> Cases: return Cases(self.folder)

    def cases(self) -> dict:
        if not (self.folder / "cases.db").exists(): return dict(rows=[])
        with self._cases() as c: return dict(rows=[self._case_row(x) for x in c.list()])

    def _case_row(self, x) -> dict:
        return dict(id=x.case_id, title=x.title[:1].upper() + x.title[1:], status=x.status, status_text=STATUSES[x.status], version=x.version, transactions=list(x.transaction_ids), accounts=list(x.account_ids), focus=list(x.focus_accounts), entered=money(x.priority["entered_minor"]), verdict=x.priority["verdict"], verdict_text=VERDICTS[x.priority["verdict"]][0], here=x.dataset_id == self.ds.dataset_id)

    def case(self, i: str) -> dict:
        with self._cases() as c: return self._case(c, i)

    def _case(self, c: Cases, i: str) -> dict:
        x = c.get(i); a = Orchestrator(c).advice(i); now = c._evidence_now(i); live = lambda k: now.get(k) == ("verified", "current")
        def ask(q): return dict(request_id=q["request_id"], kind=q["kind"], question=q["question"], why=q["why"], needs=q.get("needs", ""), source=q.get("source", ""), weight=WEIGHT.get(q.get("consequence"), ""), helps_always=bool(q.get("any_answer_helps")), outcomes=[dict(answer=o["answer"], effects=list(dict.fromkeys(map(advice_text.effect, o["effects"])))) for o in q.get("outcomes", ())], remains=list(q.get("remains", ())), alternatives=list(q.get("alternatives", ())), transactions=list(q.get("transaction_ids", ())))
        seen, evidence = set(), []
        for e in x.evidence:
            if (e["evidence_id"], e["role"], e["hypothesis"] if "hypothesis" in e else None) in seen: continue
            seen.add((e["evidence_id"], e["role"], e.get("hypothesis"))); evidence.append(dict(id=e["evidence_id"], role=e["role"], text=told(e), code=e["code"], live=live(e["evidence_id"]), transactions=list(e.get("transaction_ids", ()))))
        reports = [dict(no=r["no"], at=r["at"], sha=r["json_sha256"]) for r in x.reports]
        return dict(self._case_row(x), goal=x.goal, assignee=x.assignee, roles=deep(x.accounts), hypotheses=[dict(type=h["type"], statement=h["statement"], status=h["status"], status_text=VERSION_STATUS[h["status"]], supports=list(h.get("supports", ())), contradicts=list(h.get("contradicts", ())), gaps=deep(h.get("gaps", ()))) for h in x.hypotheses], evidence=evidence,
                    checks=[dict(code=k["code"], question=k["question"], status=k["status"], status_text=CHECK[k["status"]], text=k["text"]) for k in x.checks], advice=dict(next=ask(a["ranking"][0]) if a["ranking"] else None, others=[ask(q) for q in a["ranking"][1:]], choice=advice_text.CHOICE.get(a["choice"], ""), stop=a["stop"], aside=[dict(question=q["question"], reason=q["reason"]) for q in a["set_aside"]],
                    done=[dict(d, result_text=advice_text.DONE.get(d["result"], d["result"])) for d in a["done"]], picture=[dict(statement=p["statement"], status_text=advice_text.STATUS[p["status"]], episode=p["episode"]) for p in a["picture"]], conditional=a["conditional"]), decisions=[dict(d, outcome_text=OUTCOMES.get(d.get("outcome"), "")) for d in deep(x.decisions)], comments=deep(x.comments), reports=reports,
                    journal=[dict(id=e.event_id, at=e.ts, who={"human": "аналитик", "system": "программа", "ai": "помощник"}[e.actor_type], action=ACTION.get(e.action, e.action), reason=e.reason) for e in c.events(i)], intact=not c.problems(), limits=[NOT_VERDICT])

    def journal(self) -> dict:
        """Журнал M17 и отчёты M16 по всем делам, свежие сверху."""
        if not (self.folder / "cases.db").exists(): return dict(reports=[], events=[], intact=True)
        with self._cases() as c:
            files = [(x, self._case(c, x.case_id)) for x in c.list()]
            tag = lambda x: dict(case=x.case_id, title=x.title[:1].upper() + x.title[1:])
            return dict(intact=not c.problems(), reports=sorted((dict(r, **tag(x)) for x, v in files for r in v["reports"]), key=lambda r: r["at"], reverse=True), events=sorted((dict(e, **tag(x)) for x, v in files for e in v["journal"]), key=lambda e: e["at"])[::-1])
    def open_case(self, story_id: str) -> dict:
        """Дело открывает аналитик нажатием кнопки. Программа собирает доказательства и сравнивает версии."""
        with self._cases() as c:
            about = subject(self.run, story_id); same = next((x for x in c.list() if set(x.transaction_ids) == set(about["transaction_ids"])), None); i = same.case_id if same else c.open(about, self.me, "открыто на рабочем месте").case_id; x = c.get(i)
            if x.status == "new": x = c.move(i, "in_review", self.me, "взято в работу", assignee=self.me.name)
            if x.status == "in_review": Orchestrator(c).investigate(i, self.run, self.raw, self.me, "проверить, есть ли обычное объяснение")
            return self._case(c, i)

    def answer(self, i: str, request_id: str, source: str, found: bool | None = None, balance: str | None = None, text: str | None = None) -> dict:
        if not (source or "").strip(): raise CaseError("Укажите, откуда ответ: например, «выписка банка».")
        minor = None
        if balance not in (None, ""):
            s = re.sub(r"[\s₸]", "", str(balance)).replace(",", ".")
            if not re.fullmatch(r"\d{1,13}(\.\d{1,2})?", s): raise CaseError("Остаток записывается числом в тенге, например 250 000.")
            minor = round(float(s) * 100)
        with self._cases() as c:
            g = Orchestrator(c); g.answer(i, self.run, request_id, self.me, source.strip(), minor=minor, text=text or None, found=found); return self._case(c, i)

    def proceed(self, i: str) -> dict:
        with self._cases() as c: Orchestrator(c).proceed(i, self.run, self.raw, self.me); return self._case(c, i)

    def finish(self, i: str, reason: str) -> dict:
        """Данных больше не будет: дело готово к решению аналитика."""
        with self._cases() as c: c.move(i, "ready_for_review", self.me, reason); return self._case(c, i)

    def comment(self, i: str, text: str) -> dict:
        with self._cases() as c: c.comment(i, self.me, text); return self._case(c, i)

    def close_case(self, i: str, outcome: str, reason: str, seen: int, evidence_ids: list[str]) -> dict:
        with self._cases() as c: c.close(i, self.me, outcome, reason, evidence_ids, seen); return self._case(c, i)

    def reopen(self, i: str, cause: str, reason: str) -> dict:
        with self._cases() as c: c.move(i, "reopened", self.me, reason, cause=cause); return self._case(c, i)

    def report(self, i: str) -> dict:
        with self._cases() as c: p = Reports(c); made = p.create(i, self.me, "отчёт с рабочего места"); return dict(no=made["no"], sha=made["json_sha256"], problems=p.verify(i, made["no"]), case=self._case(c, i))

    def report_file(self, i: str, no: int, kind: str) -> bytes:
        if kind not in ("pdf", "json"): raise NotFound("Отчёт бывает только PDF и JSON.")
        with self._cases() as c:
            p = Reports(c); p.note(i, no); path = p.files(i, no)[kind]
            if bad := p.verify(i, no): raise CaseError("Отчёт не прошёл проверку: " + "; ".join(bad))
            return path.read_bytes()

    # --- поиск
    def search(self, text: str, limit: int = 8) -> list[dict]:
        """Счёт или операция по неточному номеру: «acc144», «T380», кириллица вместо латиницы."""
        q = re.sub(r"[\s_-]", "", (text or "").translate(LOOKALIKE)).upper()
        if len(q) < 2: return []
        ids = {**{a: "account" for a in self.acc}, **{i: "transaction" for i in self.tx}}; short = lambda i: re.sub(r"(?<=\D)0+(?=\d)", "", i.upper()); key = short(q)
        rank = {i: 0 if i.upper() == q else 1 if short(i) == key else 2 if q in i.upper() else 3 for i in ids if i.upper() == q or short(i) == key or q in i.upper()}
        if not rank and re.search(r"\d", q): rank = {i: 4 for i in difflib.get_close_matches(q, list(ids), limit, .8)}
        return [dict(id=i, kind=ids[i], score=num(self.acc[i]["risk"] if ids[i] == "account" else self.tx[i]["retro"])) for i in sorted(rank, key=lambda i: (rank[i], i))[:limit]]
