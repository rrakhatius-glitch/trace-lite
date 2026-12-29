"""Сеть M08 простыми словами: что видно в файле, какая роль по правилу, чем ещё объясняется, чего не хватает."""
from __future__ import annotations

from .m08_network import RULES, Network, Role
from .m09_flow import money


def _n(v: float, k: int = 1) -> str: return f"{v:.{k}f}".rstrip("0").rstrip(".").replace(".", ",") if k else str(v)


def role(x: Role) -> list[str]:
    n = x.numbers; out = [f"  {RULES[x.role][0].upper()}" + ("" if x.status == "observed" else " — роль не присвоена: " + x.reason) + f"  ({x.time_from} — {x.time_to})"]
    if x.role == "hub": out.append(f"    Видно в файле: контрагентов {n['counterparties']}, плательщиков {n['payers']}, получателей {n['payees']}; операций {len(x.in_ids) + len(x.out_ids)}")
    else:
        out.append(f"    Видно в файле: получено {money(n['received_minor'])} ({', '.join(x.in_ids)}) от {', '.join(x.payers)}; отправлено {money(n['sent_minor'])} ({', '.join(x.out_ids)}) — {', '.join(x.payees)}")
        out.append(f"    Числа: отдельных транзитов {n['passages']}, дней {n['days']}" if x.role == "intermediary" else f"    Числа: ушло {_n(100 * n['share'])} % полученного, весь эпизод {_n(n['hours'])} ч" + (f"; за это время были и другие поступления: {n['other_receipts']}" if n["other_receipts"] > 0 else ""))
    out += [f"    Правило роли: {x.rule}", f"    Предположение, не вывод: {x.possible}", f"    Обычное объяснение: {', '.join(x.alternatives)}"]
    return out + ([f"    {x.basis_note}"] if x.basis_note else [])


def _steps(net: Network, a: str, direction: str) -> list[str]:
    r = net.reach(a, direction); one, two = [s for s in r.steps if s.depth == 1], [s for s in r.steps if s.depth == 2]; word = "куда платил" if direction == "out" else "кто платил"; out = [f"  Прямые связи, {word}: {len(one)}" + (f" — {', '.join(s.account_id for s in one[:10])}" + (" и другие" if len(one) > 10 else "") if one else "")]
    strong = [s for s in two if s.level.startswith("суммы")]; out.append(f"  Через один счёт: {r.found}; совместимы и по сумме: {len(strong)}" + (f". Показаны не все: предел {len(two)}" if r.truncated else ""))
    return out + [f"    {s.account_id} через {s.via}: {'; '.join(' → '.join(p) for p in s.operations[:3])}" for s in strong[:10]]


def account(net: Network, a: str) -> str:
    out = [f"Сеть счёта {a}, " + ("за весь файл" if net.time_slice == "retro" else f"перед {net.cut_ts}, более поздние операции не учтены"), "", "Связи (операции из файла):", *_steps(net, a, "in"), *_steps(net, a, "out")]
    for m in net.mutual:
        if a in m.accounts: out.append(f"  Переводы в обе стороны с {m.accounts[m.accounts[0] == a]}: {len(m.there) + len(m.back)} ({', '.join((m.there + m.back)[:6])}). Это не круг: третьего счёта нет")
    rows = net.of(a); out += ["", "Роли (правило над операциями):"] + ([t for x in rows for t in role(x)] or ["  ни одно правило роли не выполнено; это не значит, что счёт проверен"])
    if ring := [c for c in net.cycles if a in c.accounts]: out += ["", "Круги (возможный возврат, построен M09):"] + [f"  {' → '.join((*c.accounts, c.accounts[0]))}: {'; '.join(', '.join(e) for e in c.episodes)}" + (f"; {c.note}" if c.note else "") for c in ring]
    if near := [g for g in net.groups if a in g.accounts]: out += ["", "Группы схем M10:"] + [f"  историй в группе {len(g.schemes)}: {', '.join(g.schemes)}" + (f"; общий ключевой счёт {', '.join(g.shared)}" if g.shared else "") + (f"; возможно связано через {', '.join(sorted({x for _, v in g.maybe for x in v}))}, этого мало для объединения" if g.maybe else "") for g in near]
    return "\n".join(out + ["", "Доказанных обстоятельств нет: файл содержит только операции.", *(f"  - {t}" for t in dict.fromkeys(t for x in rows for t in x.limitations))])


def listing(net: Network) -> str:
    s = net.summary(); out = ["Сеть (описание, баллов не даёт): " + ", ".join(f"{RULES[k][0]} — {n}" for k, n in s["roles"].items() if k in RULES) + f"; порядок неизвестен — {s['roles']['refused']}", f"  пар с переводами в обе стороны {s['mutual']}, кругов {s['cycles']}, групп схем {s['groups']}, из них с общим ключевым счётом {s['joined_groups']}"]
    return "\n".join(out + ([f"  предел поиска достигнут у счетов: {s['truncated']}"] if s["truncated"] else []))
