"""Версии происходящего, C-07. AI_INVESTIGATION_SPEC, раздел 5: статус считает код по таблице, а не человек и не модель.

S — число разных семейств проверенных доводов «за», X — «против», D — решающее опровержение, G — открыт ли существенный пробел.
Версия строится по одному эпизоду: доводы о разных событиях не складываются.
"""
from __future__ import annotations

from .identity import hash_json

VERSION = "1.0.0"
SUSPICIOUS = ("H-TRANSIT", "H-RETURN", "H-COLLECT", "H-STRUCT")
OF_SCENARIO = {"СЦ-1": "H-TRANSIT", "СЦ-8": "H-TRANSIT", "СЦ-9": "H-TRANSIT", "СЦ-2": "H-RETURN", "СЦ-3": "H-COLLECT", "СЦ-4": "H-STRUCT", "СЦ-5": "H-STRUCT"}
EXTRA = ("СЦ-6", "СЦ-7")                              # только усиливают версию о тех же операциях
STRONG_FAMILIES = ("FLOW", "TEMPO", "STRUCT", "AMOUNT", "DORMANCY")
PURPOSE = "назначение платежей"
TEXT = {                                              # версия, что её опровергло бы, пробел, который CSV закрыть не может
    "H-TRANSIT": ("Через счёт быстро передали чужие деньги.", "остаток, которого хватало на расход, или договор на второй платёж", ("остатки счетов", PURPOSE)),
    "H-RETURN": ("Деньги могли вернуться отправителю через другие счета.", "договор займа, отмена покупки или преобладание чужих денег на пути", ("остатки счетов", PURPOSE)),
    "H-COLLECT": ("Деньги собрали с многих счетов и вывели.", "торговля или складчина: чеки, список участников", ("остатки счетов", PURPOSE)),
    "H-STRUCT": ("Суммы намеренно держали ниже порога.", "одинаковая цена, график платежей или лимит банка", (PURPOSE, "намерение владельца")),
    "H-BUSINESS": ("Обычная торговля, услуги или помощь знакомым.", "отсутствие товара, услуги или знакомства", ("вид деятельности владельца", PURPOSE)),
    "H-CONTRACT": ("Регулярный платёж: такие отношения были и раньше.", "повторов нет", ()),
    "H-DATAERR": ("Часть операций — дубли или ошибка файла.", "подтверждение каждой операции источником", ("подтверждение источника данных",)),
    "H-INSUFF": ("Данных не хватает для вывода.", "закрыты все пробелы", ())}
REGULAR = frozenset("known_or_popular mutual_payments known_payers same_people payees_paid_before same_series equal_sums usual_bursts known_payees known_payee such_sums same_pairs".split())
TRADE = frozenset("known_or_popular shop equal_sums popular_receiver popular_receivers".split())
NO_REPEATS = frozenset("new_payee new_payees new_payers new_intermediaries no_such_before".split())      # ответ «да» значит, что раньше такого не было


def status_of(s: int, x: int, decisive: bool, gap: bool) -> tuple[str, str | None]:
    """Первая подходящая строка таблицы 5.3. Уровень high возможен только при внешнем документе, здесь его нет."""
    sure = None if s == 0 else "low" if s == 1 else "medium"
    if decisive or (s == 0 and x >= 1): return "rejected", sure
    if s >= 2 and x == 0 and not gap: return "supported", sure
    if s >= 1 and x >= 2: return "contested", sure
    return ("plausible" if s >= 1 else "open"), sure


def _name(i: dict) -> str: return i["metric"].partition(":")[2].partition("#")[0]


def assess(episode: str, items: list[dict], investigation: str = "inv_draft", version: int = 1) -> list[dict]:
    """items — доказательства эпизода из дела. Непроверенные и неактуальные (valid = нет) не считаются, но их число видно."""
    codes = {i["code"] for i in items}; core = {}
    for i in items: core.setdefault(i["code"], set()).add(tuple(i["core"]))
    good = [i for i in items if i["valid"]]; out = []

    def together(extra: dict, kind: str) -> bool:
        """Серия относится к версии, если общими стали больше половины операций меньшей находки: то же правило, что у историй M10."""
        mine = set(extra["core"]); return any(2 * len(mine & set(c)) > min(len(mine), len(c)) for code, k in OF_SCENARIO.items() if k == kind for c in core.get(code, ()))

    def add(kind, plus, minus, decisive=(), gap=None):
        gaps = TEXT[kind][2]; s, x = tuple(sorted({i["family"] for i in plus})), tuple(sorted({i["family"] for i in minus if i["family"] != "QUALITY"}))
        status, sure = status_of(len(s), len(x), bool(decisive), bool(gaps) if gap is None else gap); row(kind, plus, [*minus, *decisive], s, x, status, sure, gaps, bool(decisive))

    def row(kind, plus, minus, s, x, status, sure, gaps, decisive):
        ids = lambda v: tuple(sorted({i["evidence_id"] for i in v})); asked = tuple(dict.fromkeys(i["statement"] for i in items if i["role"] == "unknown" and OF_SCENARIO.get(i["code"]) == kind))
        text = f"За: {', '.join(s) or 'доводов нет'}; против: {', '.join(x) or 'доводов нет'}." + (" Есть решающее опровержение." if decisive else "") + (f" По файлу нельзя узнать: {', '.join(gaps)}." if gaps else "")
        out.append(dict(hypothesis_id="hyp_" + hash_json([episode, kind])[:16], investigation_id=investigation, version=version, episode=episode, type=kind, statement=TEXT[kind][0], supporting=ids(plus), contradicting=ids(minus), missing=(*gaps, *asked),
                        families_for=s, families_against=x, decisive=decisive, confidence=sure, uncertainty=text, status=status, refuted_by=TEXT[kind][1], next_checks=asked))

    wanted = [k for k in SUSPICIOUS if any(OF_SCENARIO.get(c) == k for c in codes)]
    for kind in wanted:
        own = [i for i in good if OF_SCENARIO.get(i["code"]) == kind or (i["code"] in EXTRA and together(i, kind))]
        add(kind, [i for i in own if i["role"] == "supports" and i["countable"] and i["family"] in STRONG_FAMILIES], [i for i in own if i["role"] == "contradicts" and not i.get("decisive")], [i for i in own if i.get("decisive")])     # decisive бывает только у ответа извне, в M14
    ordinary = [i for i in good if i["role"] == "contradicts"]
    add("H-BUSINESS", [i for i in ordinary if _name(i) in TRADE and i.get("tie") != "regular"], [])
    regular = [i for i in ordinary if _name(i) in REGULAR and i.get("tie") != "popular"]                # получателю платят другие — это не прежние отношения
    add("H-CONTRACT", regular, [], [] if regular else [i for i in good if _name(i) in NO_REPEATS and i["value"] == 1])
    if twins := [i for i in good if i["metric"] == "F-DQ-03"]: add("H-DATAERR", twins, [])
    # H-INSUFF: пробел для неё — подтверждение, поэтому правило отдельное; уровня уверенности у неё нет
    gap = any(TEXT[h["type"]][2] for h in out if h["status"] != "rejected"); empty = all(not h["families_for"] for h in out if h["type"] in SUSPICIOUS)
    row("H-INSUFF", [i for i in good if i["role"] == "unknown"], [], (), (), "rejected" if not gap else "supported" if empty else "plausible", None, (), False)
    out[-1]["uncertainty"] = "Это сообщение о пробеле, а не вывод о счетах."
    return out
