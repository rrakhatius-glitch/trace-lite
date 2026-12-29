"""Каталог типологий: условия, исключения, окна, нужные данные и пределы каждого сценария M10, а также «за, против, чего не хватает» для находки.

Модуль ничего не ищет и исходы M10 не меняет: числа берутся из тех же параметров, что у детектора, факты — из самой находки.
"""
from __future__ import annotations

from .m10_scenarios import PARAMS
from .scenario_catalog import CATALOG, NOT_PROOF

FIELDS = "время, счета отправителя и получателя, сумма"
OUTSIDE = ("остатки счетов", "назначение платежей", "операции в других банках", "договоры и чеки")
NEW, SHORT = "только контекст: сам по себе усиленной отметки не даёт", "без прошлых операций счёта новизна и необычность неизвестны"
MIX = "деньги на счёте смешиваются: видно, что могло пройти, а не что прошло"
CARDS = {
    "СЦ-1": dict(conditions=("поступление от {forward_min_tenge} ₸", "дальше ушла близкая сумма: совместимость по сумме и времени от {forward_q}", "получатель выхода — не плательщик входа"), windows=("до 72 ч между входом и выходом; до 6 ч задержка совместимость не снижает",),
        facts=dict(most_forwarded="за {forward_hours} ч ушло от {forward_share:.0%} поступивших денег", quicker_than_usual="деньги пробыли не больше четверти обычного срока", unusual_amount="сумма необычна для счёта в обеих базах TI-1", ti1_dependent="необычность зависит от открытого вопроса TI-1 и не засчитана", new_payee="получатель новый; " + NEW),
        exclusions=dict(known_or_popular="получатель известен счёту, популярен (от {popular_payers} плательщиков) или платёж регулярный"), limits=(MIX, SHORT)),
    "СЦ-2": dict(conditions=("отправлено от {return_min_tenge} ₸", "не меньше двух посредников", "могло вернуться от {return_u:.0%} суммы"), windows=("каждый шаг до 72 ч; круг не дольше {return_fast_hours} ч — подкрепляющий факт", "просмотр до {return_max_ops} операций, дальше поиск отмечается как неполный"),
        facts=dict(fast_circle="весь круг не дольше {return_fast_hours} ч", little_foreign="посредники получили со стороны не больше {foreign_share:.0%} суммы", new_intermediaries="посредники новые; " + NEW),
        exclusions=dict(mutual_payments="стороны платили друг другу в обе стороны"), limits=(MIX, "если при смешении поровну вернулось меньше {return_p:.0%}, усиленной отметки не будет")),
    "СЦ-3": dict(conditions=("не меньше {collect_payers} разных плательщиков за {collect_hours} ч", "собрано от {collect_min_tenge} ₸", "после последнего взноса ушло от {collect_share:.0%}"), windows=("сбор {collect_hours} ч, вывод {collect_out_hours} ч",),
        facts=dict(new_payers="впервые платят от {collect_new:.0%} плательщиков", many_payers="плательщиков от {collect_many}", never_so_many="раньше столько плательщиков за {collect_hours} ч не было", new_payee="вывод новому получателю; " + NEW),
        exclusions=dict(known_payers="не меньше {collect_payers} плательщиков платили и в другое время", shop="такие сборы без вывода бывали от {collect_usual} раз: похоже на торговлю"), limits=(MIX, SHORT)),
    "СЦ-4": dict(conditions=("не меньше {split_ops} платежей не меньше чем {split_payees} получателям", "каждый от {split_near:.0%} порога, но ниже него"), windows=("вся серия за {split_hours} ч",),
        facts=dict(single_funding="серию могло оплатить одно поступление за {fund_hours} ч до неё", payees_forwarded="не меньше двух получателей переслали деньги дальше", new_payees="получатели новые; " + NEW),
        exclusions=dict(same_people="тем же людям платили и раньше", payees_paid_before="получатели раньше сами платили счёту", above_threshold="в те же сутки есть перевод не ниже порога"), limits=("действует ли такой порог контроля, неизвестно; намерение по суммам не видно", "форма часто складывается случайно: без фактов это только отметка")),
    "СЦ-5": dict(conditions=("не меньше {pair_ops} платежей одному получателю", "каждый от {pair_near:.0%} порога, но ниже него"), windows=("вся серия за {pair_hours} ч",),
        facts=dict(no_such_before="раньше платежей чуть ниже порога не было", single_funding="серию могло оплатить одно поступление за {fund_hours} ч до неё", new_payee="получатель новый; " + NEW),
        exclusions=dict(same_series="такая же серия этому получателю уже была", popular_receiver="получателю платят от {popular_payers} счетов", equal_sums="все суммы равны: одинаковая цена или лимит", above_threshold="в те же сутки есть перевод не ниже порога"), limits=("действует ли такой порог контроля, неизвестно; намерение по суммам не видно", SHORT)),
    "СЦ-6": dict(conditions=("не меньше {burst_ops} платежей подряд",), windows=("вся серия за {burst_minutes} мин",),
        facts=dict(no_similar_days="похожих серий в прошлые дни не было, прошлых дней от {burst_days}", activity_grew="операций за сутки от {burst_growth} раз больше прошлого наибольшего", single_funding="серию могло оплатить одно поступление", new_payees="получатели новые; " + NEW),
        exclusions=dict(usual_bursts="похожие серии были от {burst_usual} прошлых дней", known_payees="всем получателям платили и раньше"), limits=(SHORT, "серия сама по себе не образует подозрительной версии")),
    "СЦ-7": dict(conditions=("расходов не было от {sleep_days} дней и от {sleep_ratio} обычных перерывов", "поступлений не было, кроме последних {sleep_quiet_hours} ч", "за сутки ушло от {sleep_min_tenge} ₸, наибольший платёж от {sleep_amount} обычных"), windows=("расход за {sleep_out_hours} ч после перерыва",),
        facts=dict(new_payer="деньги перед расходом пришли от нового плательщика", several_payees="получателей больше одного", new_payees="получатели новые; " + NEW),
        exclusions=dict(known_payee="главному получателю платили и раньше", such_sums="такие суммы бывали и до перерыва"), limits=("нужно не меньше {sleep_ops} прошлых расходов", "перерыв в файле не доказывает, что счётом не пользовались")),
    "СЦ-8": dict(conditions=("не меньше {fan_branches} посредников между одним отправителем и одним получателем", "по каждой ветке дальше ушло {fan_low:.0%}–{fan_high:.0%}", "всего от {fan_total_tenge} ₸, по ветке от {fan_branch_tenge} ₸"), windows=("весь эпизод до {fan_hours} ч",),
        facts=dict(equal_retention="удержание по веткам почти одинаковое", synchronous="вторые шаги сошлись за {fan_sync_hours} ч", new_intermediaries="посредники новые; " + NEW),
        exclusions=dict(popular_receiver="получателю платят от {popular_payers} посторонних счетов", same_people="тем же людям отправитель платил и раньше"), limits=(MIX,)),
    "СЦ-9": dict(conditions=("не меньше {hub_sources} плательщиков и {hub_payees} получателей на отдельных маршрутах", "дальше уходит от {hub_low:.0%}, поступление от {hub_min_tenge} ₸"), windows=("шаг до {hub_step_hours} ч, между маршрутами от {hub_between_hours} ч",),
        facts=dict(most_forwarded="переслано от {hub_forward:.0%} всех поступлений", different_days="маршруты не меньше чем в {hub_days} разных дня", equal_retention="почти одинаковое удержание от {hub_equal} маршрутов", many_sides="не меньше {hub_many} источников и {hub_many} получателей"),
        exclusions=dict(same_pairs="одни и те же пары повторяются по неделям", popular_receivers="получателям платят многие", small_part="пересылка меньше {hub_small:.0%} оборота счёта"), limits=(MIX, "признак счёта, а не одной операции: отдельные маршруты уже описаны СЦ-1")),
}


def card(code: str, params: dict | None = None) -> dict:
    k, c, p = CATALOG[code], CARDS[code], {k: f"{v:,}".replace(",", " ") if isinstance(v, int) and v >= 10_000 else v for k, v in {**PARAMS, **(params or {})}.items()}; say = lambda v: v.format(**p)
    rows = {n: tuple(map(say, c[n])) for n in ("conditions", "windows", "limits")} | {n: {i: say(t) for i, t in c[n].items()} for n in ("facts", "exclusions")}
    return dict(code=code, title=k.title, typology=k.typology, **rows, needs=(FIELDS,), outside=OUTSIDE, alternatives=k.alternatives, refutes=k.refutes, blind=k.blind, not_confirmed=k.compatible)


def text(code: str, params: dict | None = None) -> str:
    c = card(code, params); out = [f"{code} «{c['title']}» ({c['typology']})"]
    for title, v in (("Нужны все условия", c["conditions"]), ("Окна", c["windows"]), ("Подкрепляют (нужно не меньше двух, и хотя бы один не о новизне)", [t for i, t in c["facts"].items() if i != "ti1_dependent"]), ("Обычное объяснение, снимает отметку", c["exclusions"].values()), ("Пределы", c["limits"])): out += [f"  {title}:"] + [f"    - {t}" for t in v]
    return "\n".join(out + [f"  Нужные поля: {', '.join(c['needs'])}. Нет в файле: {', '.join(c['outside'])}.", f"  Похожие обычные случаи: {', '.join(c['alternatives'])}.", f"  По файлу неотличимо: {c['blind']}.", f"  Файл не подтверждает: {c['not_confirmed']}."])


def catalog(params: dict | None = None) -> str: return "\n\n".join(["Каталог типологий. " + NOT_PROOF] + [text(k, params) for k in CATALOG])


def balance(f) -> dict:
    """За, против и чего не хватает. Каждый факт стоит ровно в одном списке; контекст и повтор самой формы доводом не считаются."""
    k = CATALOG[f.code]; take = lambda test: tuple(dict(code=x["code"], text=x["text"]) for x in f.facts if test(x))
    against = tuple(dict(code=x["code"], text=x["text"]) for x in f.ordinary) + tuple(dict(code="assumption", text=f"вывод не держится, если принять «{a['name']}»") for a in f.assumptions if a["holds"] is False and a["name"] != "начальный остаток")
    missing = tuple(x["text"] for x in f.facts if x["state"] == "unknown") + tuple(f.refusals) + tuple(f"документ: {t}" for t in k.refutes) + ("остатки счетов и назначение платежей",)
    end = {"refused": "Вывод сделать нельзя: форму нечем проверить. Это не означает, что случай обычный.", "ordinary": "В файле есть обычное объяснение. Оно тоже не доказано: отметка снята, случай сохранён."}.get(f.verdict, f"Данных недостаточно, чтобы отличить этот случай от обычного: {k.blind}. Решает аналитик по внешним документам.")
    return dict(supports=take(lambda x: x["counted"] and x["kind"] == "fact"), context=take(lambda x: x["kind"] == "context" and x["state"] == "yes"), absent=take(lambda x: x["state"] == "no"), against=against, missing=missing, conclusion=end)


def balance_text(f) -> str:
    b = balance(f); part = lambda title, v, none: [f"  {title}: " + ("; ".join(x["text"] if isinstance(x, dict) else x for x in v) or none)]
    return "\n".join(["Итог по находке:", *part("За", b["supports"], "самостоятельных фактов нет"), *part("Только контекст", b["context"], "нет"), *part("Проверено и не подтвердилось", b["absent"], "нет"), *part("Против", b["against"], "в файле не найдено; это не значит, что возражений нет"), *part("Не хватает", b["missing"], "—"), "  " + b["conclusion"]])
