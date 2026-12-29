"""Признаки F1–F5. Каждый детектор возвращает находки; баллы считает только scoring.py."""
import numpy as np

from . import return_to_origin
from .findings import ROLES, Finding


class Tx:
    """Операции в порядке времени, быстрый доступ по счетам."""

    def __init__(self, d):
        self.n = len(d)
        self.ids = d.transaction_id.tolist()
        self.sender, self.receiver = d.sender_account.tolist(), d.receiver_account.tolist()
        self.amount = d.amount.astype(float).tolist()
        self.time = (d.timestamp.astype("datetime64[us]").astype("int64") / 1e6).tolist()
        self.hour = d.timestamp.dt.hour.tolist()
        self.out, self.inn = {}, {}
        for i in range(self.n):
            self.out.setdefault(self.sender[i], []).append(i)
            self.inn.setdefault(self.receiver[i], []).append(i)
        self.age = d.groupby("sender_account").sender_account_age_days.min().dropna().to_dict()

    def quantile(self, q):
        return float(np.quantile(self.amount, q))


def _groups(windows):
    """Объединяет пересекающиеся окна в непрерывные серии."""
    out = []
    for w in windows:
        if out and w[0] in out[-1]:
            out[-1].update(w)
        else:
            out.append(set(w))
    return [sorted(g) for g in out]


def amounts(tx, cfg):
    floor = tx.quantile(cfg.amount_quantile)
    rare_floor = max(tx.quantile(.99) * cfg.rare_share_of_p99, tx.quantile(.5) * cfg.rare_over_median)
    out = []
    for a, own in tx.out.items():
        values = np.array([tx.amount[i] for i in own])
        for k, i in enumerate(own):
            role = {tx.receiver[i]: "recipient", a: "initiator"}
            if len(own) > cfg.min_history:
                median = float(np.median(np.delete(values, k)))
                ratio = tx.amount[i] / median
                if tx.amount[i] >= floor and ratio > cfg.amount_ratio:
                    s = min(1.0, float(np.log(ratio / cfg.amount_ratio) / np.log(10)))
                    out.append(Finding("amount", {i: cfg.weights["amount"] * s}, role,
                                       dict(ratio=ratio, median=median, history=len(own) - 1)))
            elif tx.amount[i] >= rare_floor:
                out.append(Finding("rare", {i: cfg.weights["rare"]}, role, dict(history=len(own) - 1)))
    return out


def bursts(tx, cfg):
    floor = tx.quantile(cfg.burst_quantile)
    out = []
    for a, own in tx.out.items():
        windows = {"night": [], "day": []}
        for k, i in enumerate(own):
            w = [j for j in own[k:] if tx.time[j] - tx.time[i] <= cfg.burst_minutes * 60]
            if len(w) >= cfg.burst_count and np.median([tx.amount[j] for j in w]) >= floor:
                night = np.mean([tx.hour[j] < cfg.night_end_hour for j in w]) >= .5
                windows["night" if night else "day"].append(w)
        for rule, ws in windows.items():
            for g in _groups(ws):
                out.append(Finding(rule, {i: cfg.weights[rule] for i in g},
                                   {**{tx.receiver[i]: "recipient" for i in g}, a: "initiator"},
                                   dict(count=len(g), receivers=len({tx.receiver[i] for i in g}),
                                        total=sum(tx.amount[i] for i in g), start=tx.time[g[0]], end=tx.time[g[-1]])))
    return out


def structuring(tx, cfg):
    out = []
    for a, own in tx.out.items():
        for limit in cfg.round_thresholds:
            by = {}
            for i in own:
                if cfg.near_share * limit <= tx.amount[i] < limit:
                    by.setdefault(tx.receiver[i], []).append(i)
            for b, same in by.items():
                ws = [w for k, i in enumerate(same) if len(w := [
                    j for j in same[k:] if tx.time[j] - tx.time[i] <= cfg.struct_hours * 3600]) >= cfg.struct_count]
                for g in _groups(ws):
                    out.append(Finding("struct", {i: cfg.weights["struct"] for i in g},
                                       {b: "struct_receiver", a: "initiator"},
                                       dict(count=len(g), limit=limit, total=sum(tx.amount[i] for i in g))))
    return out


def chains(tx, cfg):
    floor, nxt = tx.quantile(cfg.amount_quantile), {}
    for i in range(tx.n):
        if tx.amount[i] < floor:
            continue
        later = [j for j in tx.out.get(tx.receiver[i], ())
                 if tx.time[i] < tx.time[j] <= tx.time[i] + cfg.transit_hours * 3600]
        low = cfg.retention * tx.amount[i]
        single = next((j for j in later if low <= tx.amount[j] <= tx.amount[i]), None)
        if single is not None:
            nxt[i] = [single]
            continue
        total, parts = 0.0, []
        for j in later:  # дробление на несколько переводов
            if total + tx.amount[j] <= tx.amount[i]:
                total += tx.amount[j]
                parts.append(j)
        if total >= low:
            nxt[i] = parts
    targets = {j for v in nxt.values() for j in v}
    out = []
    for head in sorted(set(nxt) - targets):
        paths, stack = [], [(head,)]
        while stack:
            p = stack.pop()
            if p[-1] in nxt and len(p) < 12:
                stack.extend((*p, j) for j in reversed(nxt[p[-1]]))
            else:
                paths.append(p)
        weights, roles = {}, {}
        for p in paths:
            w = cfg.weights[f"chain{min(4, len(p))}"]
            for i in p:
                weights[i] = max(w, weights.get(i, 0))
        lasts = [p[-1] for p in paths]
        for i in lasts:
            end = tx.receiver[i]
            roles[end] = "merge" if len({j for j in lasts if tx.receiver[j] == end}) > 1 else "chain_end"
        roles.update({tx.receiver[i]: "transit" for p in paths for i in p[:-1]})
        if tx.sender[head] not in {tx.receiver[i] for i in weights}:
            roles[tx.sender[head]] = "chain_origin"
        out.append(Finding("chain", weights, roles, dict(
            hops=max(map(len, paths)), branches=len(paths), start_amount=tx.amount[head],
            end_amount=sum(tx.amount[i] for i in set(lasts)),
            seconds=int(max(tx.time[i] for i in weights) - tx.time[head]),
            new_accounts=sum(1 for a, r in roles.items() if r == "transit"
                             and tx.age.get(a, 1e9) <= cfg.new_account_days)), tuple(paths)))
    return out


def sweeps(tx, cfg):
    out = []
    for i in range(tx.n):
        a = tx.sender[i]
        g = [j for j in tx.inn.get(a, ()) if 0 < tx.time[i] - tx.time[j] <= cfg.sweep_hours * 3600 and tx.sender[j] != a]
        senders = {tx.sender[j] for j in g}
        total = sum(tx.amount[j] for j in g)
        if len(senders) >= cfg.sweep_senders and cfg.retention * total <= tx.amount[i] <= total:
            out.append(Finding("sweep", {j: cfg.weights["sweep"] for j in [*g, i]},
                               {**{s: "contributor" for s in senders}, tx.receiver[i]: "sweep_destination", a: "collector"},
                               dict(collector=a, senders=len(senders), collected=total, moved=tx.amount[i],
                                    share=tx.amount[i] / total, out=i, seconds=int(tx.time[i] - tx.time[g[0]]))))
    return out


def detect_all(tx, cfg):
    found = [*return_to_origin.detect(tx, cfg), *chains(tx, cfg), *sweeps(tx, cfg),
             *structuring(tx, cfg), *bursts(tx, cfg), *amounts(tx, cfg)]
    # Посреднику без истории крупная сумма ничего не добавляет: её уже объясняет поток.
    active = {(a, i) for f in found if f.group == "flow" for i in f.weights
              for a in (tx.sender[i],) if ROLES[f.roles[a]][1] > 0}
    return [f for f in found if f.rule != "rare" or not any((tx.sender[i], i) in active for i in f.weights)]
