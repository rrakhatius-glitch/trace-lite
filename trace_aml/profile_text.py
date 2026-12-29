"""Показатели M05 и облик M06 простыми словами. Рядом с каждым выводом — сколько было наблюдений."""
from __future__ import annotations

from .contracts import AccountProfile
from .habit import NOTE, Habit
from .m05_transaction import METRICS, NOT_PROOF, Transactions
from .m07_behavior import NOT_RISK, PEER_METRICS, Behavior
from .m09_flow import money

STATUS = {"none": "истории нет (0–2 операции)", "short": "истории мало (3–9 операций)", "usable": "истории достаточно (от 10 операций)"}


def number(v: float, digits: int = 2) -> str:
    text = f"{v:.{digits}f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text).replace(".", ",").replace("-", "−")


def _value(v, unit: str) -> str:
    if unit == "tiyn": return money(int(v)) if v == int(v) else money(round(v))
    if unit == "share": return f"{number(100 * v, 1)} %"
    if unit == "days": return f"{number(v, 1)} дн."
    return number(v)


def operation(tx: Transactions, i: str, behavior: Behavior | None = None) -> str:
    """Карточка операции: что известно на момент её совершения."""
    t, f = tx.dataset.by_id[i], tx.facts[i]
    out = [f"Операция {i}: {t.ts_local}  {t.sender_account_id} → {t.receiver_account_id}  {money(t.amount_minor)}", f"Сравнение с прошлыми операциями счёта {t.sender_account_id}, более поздние не учтены. Прошлых исходящих: {f.history}, {STATUS[f.history_status]}."]
    if f.unclear: out.append(f"В одно время с ней прошло операций счёта: {f.unclear}. Их порядок неизвестен, в историю они не вошли.")
    known, absent = [], []
    for name, m in f.measures.items():
        d = METRICS[name]
        if m.value is None: absent.append(f"  - {d.title}: {m.reason}"); continue
        text = _value(m.value, d.unit) + (f"; вместе с одновременными до {_value(m.upper, d.unit)}" if m.upper is not None and m.upper != m.value else "")
        known.append(f"  - {d.title}: {text} (наблюдений {m.n})" + (f"; {m.note}" if m.note else ""))
    a, b = f["amount_z"].value, f["amount_z_no_episode"].value
    if a is not None and b is not None and abs(a - b) >= 1: known.append(f"  Две базы суммы расходятся: {number(a)} и {number(b)}. Недавние операции меняют представление об обычной сумме; какая база вернее, не решено (TI-1).")
    if behavior and (v := behavior.typical[i]).minor: known.append(f"  - обычная сумма с учётом всего файла: {money(round(v.minor))}, эта в {number(t.amount_minor / v.minor)} раза от неё; своих прошлых операций {v.own}, их вес {_value(v.weight, 'share')}" + (f"; {v.note}" if v.note else ""))
    return "\n".join(out + ["", "Рассчитано:"] + known + (["", "Нельзя рассчитать:"] + absent if absent else []) + ["", NOT_PROOF])


def changes(b: Behavior, a: str) -> list[str]:
    """M07 за весь файл: перемена сумм, доля пересланных поступлений, похожие счета."""
    out = []
    if c := b.changes.get(a):
        out.append(f"  - Суммы расходов {'выросли' if c.side == 'up' else 'снизились'} с {c.start_ts}, заметно это стало {c.found_ts}. Среди перестановок тех же сумм такое встречается в {number(100 * c.chance, 1)} % случаев" + (f". После неё операции шли только {c.days_after} дн.: это может быть разовая серия" if c.days_after < b.conf["min_days"] else "") if c.status == "found" else f"  - Перемена обычной суммы: {c.reason}")
    if f := b.forwarded.get(a): out.append(f"  - Поступления с вероятной связью с расходом: {f.passed} из {f.receipts}; сглаженная доля {_value(f.share, 'share')}")
    p = b.peers(a)
    if p.status != "ok": out.append(f"  - Похожие счета: {p.reason}")
    for k, (mine, group, width, _) in p.compared.items(): out.append(f"  - Похожих счетов {len(p.members)}: {PEER_METRICS[k][0]} у них {_value(group, PEER_METRICS[k][1])}, у этого счёта {_value(mine, PEER_METRICS[k][1])}")
    return ["", "Поведение (справка):", *out, f"  {NOT_RISK}"]


def account(p: AccountProfile, behavior: Behavior | None = None) -> str:
    """Карточка счёта C-03."""
    when = f"на момент {p.cut_ts}, более поздние операции не учтены" if p.cut_ts else f"за весь файл, {p.period_from} — {p.period_to}"
    h = lambda v: f"{number(v, 1)} ч"; share = lambda v: _value(v, "share")
    rows = [("Поступления", p.n_in, lambda v: f"{v} на {money(p.sum_in)}, плательщиков {p.n_payers}"), ("Расходы", p.n_out, lambda v: f"{v} на {money(p.sum_out)}, получателей {p.n_payees}, дней с расходами {p.active_days}"),
            ("Обычное поступление", p.median_in, lambda v: _value(v, "tiyn")), ("Обычный расход", p.median_out, lambda v: _value(v, "tiyn")), ("Обычный перерыв между расходами", p.median_gap_h, h), ("Наибольший перерыв", p.max_gap_h, h),
            ("Доля ночных расходов", p.night_share, share), ("Операций новым получателям", p.new_payees_share, share), ("Концентрация плательщиков", p.hhi_in, number), ("Концентрация получателей", p.hhi_out, number),
            ("Проходимость", p.pass_through, number), ("Деньги лежат на счёте", p.median_hold_h, lambda v: f"по FIFO {h(v['fifo'])}, по LIFO {h(v['lifo'])}; источник виден у {share(v['fifo_seen_share'])} расходов"),
            ("Наибольший перерыв к обычному", p.dormancy_ratio, lambda v: f"в {number(v, 1)} раза" + (f", перед операцией {p.dormancy_txn}" if p.dormancy_txn else "") + f"; за сутки после него ушло {money(p.sum_after_gap)}"),
            ("Общих контрагентов в двух половинах периода", p.counterparty_overlap, share), ("Расходы второй половины к первой", p.activity_change, lambda v: f"в {number(10 ** v)} раза"), ("Возраст счёта", p.age_days, lambda v: f"{number(v, 0)} дн."), ("Обычная сумма расхода сменилась", p.change_point_ts, lambda v: f"с {v}")]
    names = {"Обычное поступление": "median_in", "Обычный расход": "median_out", "Обычный перерыв между расходами": "median_gap_h", "Наибольший перерыв": "max_gap_h", "Обычная сумма расхода сменилась": "change_point_ts", "Доля ночных расходов": "night_share", "Операций новым получателям": "new_payees_share", "Концентрация плательщиков": "hhi_in",
             "Концентрация получателей": "hhi_out", "Проходимость": "pass_through", "Деньги лежат на счёте": "median_hold_h", "Наибольший перерыв к обычному": "dormancy_ratio", "Общих контрагентов в двух половинах периода": "counterparty_overlap", "Расходы второй половины к первой": "activity_change", "Возраст счёта": "age_days"}
    out = [f"Счёт {p.account_id}, {when}", f"По расходам {STATUS[p.history_status]}; по поступлениям {STATUS[p.history_status_in]}.", ""]
    out += [f"  - {title}: {say(v)}" if v is not None else f"  - {title}: нет данных — {p.missing[names[title]]}" for title, v, say in rows]
    if behavior: out += changes(behavior, p.account_id)
    return "\n".join(out + ["", "Ограничения:"] + [f"  - {x}" for x in p.limitations])


def habit(h: Habit, tx: Transactions) -> str:
    """Дополнение к пояснению пути M09."""
    out = [f"Привычность пути: расходов посредников {len(h.payments)}, истории хватает у {h.with_history}, прежним получателям {h.to_known}."]
    for i in h.payments:
        f = tx.facts[i]; z = f["amount_z"]
        out.append(f"  {i}, счёт {f.account_id}: прошлых расходов {f.history}; " + (f"отклонение суммы {number(z.value, 1)}" if z.value is not None else "сумму сравнить не с чем") + f"; прежних платежей этому получателю: {f['payee_payments_before'].value}")
    return "\n".join(out + [f"  {NOTE}"])
