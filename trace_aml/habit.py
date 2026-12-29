"""Привычны ли операции пути M09 для счетов, через которые он идёт. Справка семейства CONTEXT: силу, уровень и уверенность пути не меняет."""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import AnalyticalResult, check
from .identity import hash_json
from .m02_normalization import span
from .m05_transaction import MODULE, Transactions
from .m09_flow import Flow

NOTE = "Справка о привычности: привычный путь не доказывает, что он обычный, а непривычный — что он подозрительный. На риск не влияет."


@dataclass(frozen=True)
class Habit:
    """Расходы счетов-посредников на пути: сколько всего, у скольких хватает истории, сколько ушло прежним получателям."""
    path_id: str
    payments: tuple[str, ...]
    with_history: int
    to_known: int
    results: tuple[AnalyticalResult, ...]


def habits(flow: Flow, tx: Transactions, run_id: str) -> dict[str, Habit]:
    out, by_id = {}, tx.dataset.by_id
    for p in flow.paths:
        ops = tuple(s["txn_id"] for s in p.steps if s["from"] in p.intermediate_account_ids); last = max((s["txn_id"] for s in p.steps), key=lambda i: span(by_id[i]))
        facts = [tx.facts[i] for i in ops]; old = sum(f.history_status != "none" for f in facts); known = sum(f["payee_payments_before"].value > 0 for f in facts)
        make = lambda name, v: check("C-02", AnalyticalResult("res_" + hash_json([run_id, name, p.path_id])[:16], run_id, MODULE, "F-TI-06", "path", p.path_id, name, v, "count", "ok", "CONTEXT", "metric", ops, tuple(p.intermediate_account_ids), p.time_from, p.time_to, (),
                                                              (f"наблюдений: {len(ops)}", NOTE), "as_of", by_id[last].ts_local))
        out[p.path_id] = Habit(p.path_id, ops, old, known, (make("path_payments_with_history", old), make("path_payments_to_known_payees", known)))
    return out
