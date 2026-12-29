"""Единый движок: интерфейс, граф и results.csv читают только AnalysisResult."""
from dataclasses import dataclass
from pathlib import Path

import networkx as nx
import pandas as pd

from . import explain, features, scoring
from .config import DEFAULT, Config, level
from .findings import POSSIBLE_VICTIM, ROLES, TITLES
from .io import Dataset, load_bytes


@dataclass(frozen=True)
class AnalysisResult:
    sha256: str
    warnings: tuple
    transactions: pd.DataFrame   # в порядке исходного файла
    accounts: pd.DataFrame       # индекс — счёт
    schemes: pd.DataFrame        # одна строка — одна находка
    graph: nx.MultiDiGraph       # одно ребро — одна строка CSV
    config: Config

    def transaction(self, tid):
        return self.transactions.loc[self.transactions.transaction_id == tid].iloc[0]


def f_victim(f, account):
    return f.roles.get(account) in POSSIBLE_VICTIM


def _transaction_reasons(items, i, tx, parts):
    """1–3 причины. Сначала сигналы, давшие баллы; совпадающие с ними помечаются явно."""
    counted, other, used = [], [], set()
    for _, _, f in items:
        text = f"{TITLES[f.rule]}: {explain.summary(f, tx)}{explain.transaction_note(f, i, tx)}"
        if f.group in used or f.group not in parts:
            other.append(text + ". Баллов не добавляет: совпадает с более сильным сигналом")
            continue
        used.add(f.group)
        if f.group == "flow" and "new" in parts:
            text += ". Сигнал усилен: среди участников операции есть новый счёт"
        counted.append(text)
    return tuple((counted + other)[:3]) or ("Ни один признак риска не сработал",)


def analyze(data: Dataset, cfg: Config = DEFAULT) -> AnalysisResult:
    # Порядок строк файла не влияет на результат.
    d = data.frame.assign(_row=range(len(data.frame))).sort_values(["timestamp", "transaction_id"], ignore_index=True)
    tx = features.Tx(d)
    found = features.detect_all(tx, cfg)
    parts = scoring.transaction_parts(found, tx, cfg)
    without = scoring.transaction_parts([f for f in found if f.rule != "ret"], tx, cfg)
    acc_parts = scoring.account_parts(found, tx, cfg)
    acc_without = scoring.account_parts([f for f in found if f.rule != "ret"], tx, cfg)

    by_tx = [[] for _ in range(tx.n)]
    by_acc = {a: [] for a in acc_parts}
    rows = []
    for k, f in enumerate(found):
        sid = f"S{k + 1:03d}"
        for i, w in f.weights.items():
            by_tx[i].append((w, sid, f))
        for a, role in f.roles.items():
            by_acc[a].append((max(f.weights.values()) * ROLES[role][1], sid, f))
        idx = sorted(f.weights)
        rows.append(dict(scheme_id=sid, rule=f.rule, title=TITLES[f.rule], description=explain.summary(f, tx),
                         transaction_ids=tuple(tx.ids[i] for i in idx), roles=dict(f.roles),
                         paths=tuple(tuple(tx.ids[i] for i in p) for p in f.paths), start=d.timestamp[idx[0]],
                         risk_score=max(scoring.combine(parts[i]) for i in idx)))
    schemes = pd.DataFrame(rows, columns=["scheme_id", "rule", "title", "description", "transaction_ids", "roles",
                                          "paths", "start", "risk_score"])

    score = [scoring.combine(p) for p in parts]
    base = [scoring.combine(p) for p in without]
    acc_score = {a: scoring.combine(p) for a, p in acc_parts.items()}
    acc_base = {a: scoring.combine(p) for a, p in acc_without.items()}

    reasons, sids, victim = [], [], []
    for i, items in enumerate(by_tx):
        items.sort(key=lambda t: (-t[0], t[1]))
        reasons.append(_transaction_reasons(items, i, tx, parts[i]))
        sids.append(tuple(s for _, s, _ in items))
        victim.append(any(f_victim(f, tx.sender[i]) for _, _, f in items))
    t = d.assign(risk_score=score, risk_level=[level(s) for s in score], reasons=reasons, scheme_ids=sids,
                 score_parts=parts, return_contribution=[round(s - b, 1) for s, b in zip(score, base)],
                 sender_possible_victim=victim, sender_risk=d.sender_account.map(acc_score),
                 receiver_risk=d.receiver_account.map(acc_score))
    t = t.sort_values("_row", ignore_index=True).drop(columns="_row")

    out = d.groupby("sender_account").amount.agg(["size", "sum"])
    inn = d.groupby("receiver_account").amount.agg(["size", "sum"])
    recs = []
    for a, items in by_acc.items():
        items.sort(key=lambda x: (-x[0], x[1]))
        shown = [x for x in items if x[0] > 0 or f_victim(x[2], a)] or items
        roles = tuple(dict.fromkeys(ROLES[f.roles[a]][0] for _, _, f in items))
        recs.append(dict(
            account=a, risk_score=acc_score[a], risk_level=level(acc_score[a]), roles=roles,
            reasons=tuple(f"{TITLES[f.rule]}. {explain.account_reason(f, a, tx)}" for _, _, f in shown[:3])
            or ("Ни один признак риска не сработал",),
            possible_victim=any(f_victim(f, a) for _, _, f in items),
            scheme_ids=tuple(s for _, s, _ in items), score_parts=acc_parts[a],
            return_contribution=round(acc_score[a] - acc_base[a], 1),
            out_count=int(out["size"].get(a, 0)), out_sum=float(out["sum"].get(a, 0)),
            in_count=int(inn["size"].get(a, 0)), in_sum=float(inn["sum"].get(a, 0)),
            min_age_days=tx.age.get(a)))
    accounts = pd.DataFrame(recs).set_index("account")

    g = nx.MultiDiGraph()
    for r in accounts.itertuples():
        g.add_node(r.Index, risk_score=r.risk_score, risk_level=r.risk_level)
    for r in t.itertuples():
        g.add_edge(r.sender_account, r.receiver_account, key=r.transaction_id, amount=r.amount,
                   timestamp=r.timestamp, risk_score=r.risk_score, risk_level=r.risk_level)
    return AnalysisResult(data.sha256, data.warnings, t, accounts, schemes, nx.freeze(g), cfg)


def analyze_bytes(raw: bytes, cfg: Config = DEFAULT) -> AnalysisResult:
    return analyze(load_bytes(raw), cfg)


def analyze_file(path, cfg: Config = DEFAULT) -> AnalysisResult:
    return analyze_bytes(Path(path).read_bytes(), cfg)
