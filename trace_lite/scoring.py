"""Единственное место, где находки превращаются в баллы.

score = 100 × (1 − (1−поток)(1−поведение)(1−сумма)(1−новизна))
Внутри группы берётся максимум: одно поведение не засчитывается дважды.
"""
from .findings import ROLES

GROUPS = ("flow", "behaviour", "amount", "new")


def combine(parts: dict) -> float:
    left = 1.0
    for g in GROUPS:
        left *= 1 - parts.get(g, 0.0)
    return round(min(100.0, max(0.0, 100 * (1 - left))), 1)


def _strongest(items):
    """items: (группа, правило, сила). Крупная сумма без истории не усиливает уже найденный поток."""
    best = {}
    for group, rule, value in items:
        if value > best.get(group, ("", 0))[1]:
            best[group] = (rule, value)
    if "flow" in best and best.get("amount", ("",))[0] == "rare":
        del best["amount"]
    return best


def transaction_parts(findings, tx, cfg):
    items = [[] for _ in range(tx.n)]
    for f in findings:
        for i, w in f.weights.items():
            items[i].append((f.group, f.rule, w))
    out = []
    for i, it in enumerate(items):
        parts = {g: v for g, (_, v) in _strongest(it).items()}
        if "flow" in parts and any(tx.age.get(a, 1e9) <= cfg.new_account_days for a in (tx.sender[i], tx.receiver[i])):
            parts["new"] = cfg.weights["new"]
        out.append(parts)
    return out


def account_parts(findings, tx, cfg):
    """Риск счёта зависит от его собственной роли, а не от балла чужой операции."""
    items = {a: [] for a in sorted({*tx.sender, *tx.receiver})}
    for f in findings:
        w = max(f.weights.values())
        for a, role in f.roles.items():
            if (v := w * ROLES[role][1]) > 0:
                items[a].append((f.group, f.rule, v))
    out = {}
    for a, it in items.items():
        parts = {g: v for g, (_, v) in _strongest(it).items()}
        if "flow" in parts and tx.age.get(a, 1e9) <= cfg.new_account_days:
            parts["new"] = cfg.weights["new"]
        out[a] = parts
    return out
