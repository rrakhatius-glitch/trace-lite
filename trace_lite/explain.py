"""Причины строятся только из рассчитанных фактов находки."""
from .findings import ROLES


def money(v):
    return f"{v:,.0f}".replace(",", " ") + " ₸"


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def _count(n, *forms):
    return f"{n} {plural(n, *forms)}"


TRANSFERS = ("перевод", "перевода", "переводов")


def span(seconds):
    m = round(seconds / 60)
    return f"{m} мин" if m < 60 else f"{m // 60} ч {m % 60} мин" if m < 2880 else f"{m // 1440} дн"


def _x(v):
    return f"{v:.0f} {plural(round(v), 'раз', 'раза', 'раз')}" if v >= 10 else f"{v:.1f} раза".replace(".", ",")


def summary(f, tx):
    """Описание схемы целиком."""
    k = f.facts
    if f.rule == "ret":
        return (f"{k['returned']:.0%} суммы вернулось на {k['origin']} через {_count(k['accounts'] - 1, 'посредника', 'посредника', 'посредников')} за "
                f"{span(k['seconds'])}: {money(k['start_amount'])} → {money(k['end_amount'])}")
    if f.rule == "chain":
        split = f", {_count(k['branches'], 'ветвь', 'ветви', 'ветвей')}" if k["branches"] > 1 else ""
        new = f"; новых счетов-посредников: {k['new_accounts']}" if k["new_accounts"] else ""
        return (f"деньги прошли {_count(k['hops'], *TRANSFERS)} подряд за {span(k['seconds'])}{split}: "
                f"{money(k['start_amount'])} → {money(k['end_amount'])}{new}")
    if f.rule == "sweep":
        return (f"{k['collector']} собрал {money(k['collected'])} от {k['senders']} отправителей и вывел "
                f"{k['share']:.0%} одной операцией ({tx.ids[k['out']]}), всего за {span(k['seconds'])}")
    if f.rule == "struct":
        return f"{_count(k['count'], *TRANSFERS)} одному получателю за сутки чуть ниже {money(k['limit'])}, всего {money(k['total'])}"
    if f.rule in ("night", "day"):
        when = "ночью (00:00–06:00)" if f.rule == "night" else "днём"
        return (f"{_count(k['count'], *TRANSFERS)} {when} за {span(k['end'] - k['start'])}, получателей: {k['receivers']}, "
                f"всего {money(k['total'])}")
    i = next(iter(f.weights))
    if f.rule == "amount":
        return f"{money(tx.amount[i])}: в {_x(k['ratio'])} больше медианы остальных операций отправителя ({money(k['median'])})"
    return (f"{money(tx.amount[i])}, а для сравнения у отправителя "
            + (f"{_count(k['history'], 'другая операция', 'другие операции', 'других операций')}" if k["history"] else "нет других операций"))


def transaction_note(f, i, tx):
    """Уточнение, к кому относится риск именно этой операции."""
    if f.rule == "sweep" and i != f.facts["out"]:
        return ". Риск относится к получателю; отправитель может быть пострадавшим"
    if f.rule == "chain" and f.roles.get(tx.sender[i]) == "chain_origin":
        return ". Риск относится к дальнейшему движению денег; исходный отправитель может быть пострадавшим"
    if f.rule == "ret" and tx.ids[i] == f.facts["closing"]:
        return ". Эта операция замыкает кольцо"
    return ""


def account_reason(f, account, tx):
    role = f.roles[account]
    text = f"{ROLES[role][0]}, {summary(f, tx)}"
    if role in ("chain_origin", "contributor"):
        text += ". Возможный пострадавший; на риск счёта не влияет"
    elif ROLES[role][1] == 0:
        text += ". Получение перевода на риск счёта не влияет"
    return text
