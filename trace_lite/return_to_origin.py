"""F6 «Возврат к источнику» — собственный признак TRACE Lite.

Вопрос: вернулись ли деньги туда, откуда вышли? Ищем маршрут A → B → … → A, где
время строго растёт, участвуют минимум 3 счёта, на каждом шаге сохраняется почти вся сумма.
Возврат между двумя счетами не считается: он неотличим от обычного возврата платежа.
Модуль не зависит от остальных признаков и не использует их результаты.
"""
from .findings import Finding


def find_rings(tx, cfg):
    floor = tx.quantile(cfg.ring_quantile)
    limit = cfg.ring_hours * 3600
    rings = []

    def walk(path):
        last = path[-1]
        for j in tx.out.get(tx.receiver[last], ()):
            if not tx.time[last] < tx.time[j] <= tx.time[path[0]] + limit:
                continue
            if not cfg.ring_retention * tx.amount[last] <= tx.amount[j] <= tx.amount[last]:
                continue
            if tx.receiver[j] == tx.sender[path[0]]:
                if len(path) >= 2:
                    rings.append((*path, j))
            elif len(path) < cfg.ring_max_accounts - 1 and tx.receiver[j] not in {tx.sender[k] for k in path}:
                walk([*path, j])

    for i in range(tx.n):
        if tx.amount[i] >= floor and tx.sender[i] != tx.receiver[i]:
            walk([i])
    return rings


def detect(tx, cfg):
    out = []
    for ring in find_rings(tx, cfg):
        first, last = ring[0], ring[-1]
        out.append(Finding(
            "ret", {i: cfg.weights["ret"] for i in ring}, {tx.sender[i]: "ring" for i in ring},
            dict(origin=tx.sender[first], returned=tx.amount[last] / tx.amount[first],
                 seconds=int(tx.time[last] - tx.time[first]), accounts=len(ring), closing=tx.ids[last],
                 start_amount=tx.amount[first], end_amount=tx.amount[last]),
            (ring,)))
    return out
