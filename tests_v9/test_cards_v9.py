"""Объяснения: каждый показанный факт пересчитывается из исходного CSV без ядра."""
import re
from datetime import datetime

import pytest

from conftest import OFFICIAL, read
from trace_v9.explain import money, ru, score

RAW = {r["transaction_id"]: r for r in read(OFFICIAL)}
T = {k: datetime.fromisoformat(v["timestamp"]) for k, v in RAW.items()}
AMT = {k: float(v["amount"]) for k, v in RAW.items()}
OUT, IN = {}, {}
for k in sorted(RAW, key=lambda k: (T[k], k)):
    OUT.setdefault(RAW[k]["sender_account"], []).append(k); IN.setdefault(RAW[k]["receiver_account"], []).append(k)
NIGHT = [f"T{n:06d}" for n in (212, 213, 214, 215, 216)]


def tiyn(x): return money(round(x * 100))


def all_cards(r, cut):
    for x in r.transactions.itertuples():
        yield x, r.card(x.transaction_id, cut)


@pytest.mark.parametrize("cut", ["retro", "moment"])
def test_points_facts_and_operations_for_all_1000(official, cut):
    for x, c in all_cards(official, cut):
        assert c["score"] == getattr(x, cut) and c["level"] == getattr(x, cut + "_level")
        assert abs(sum(e["points"] for e in c["counted"]) - c["score"]) < 1e-5
        for e in c["counted"] + c["other"]:
            ops = e["operations"]; assert all(o in RAW for o in ops)
            if cut == "moment": assert all(T[o] <= T[x.transaction_id] for o in ops)          # ничего из будущего
            if e["name"] == "size": size_fact(x, e, ops)
            else: assert x.transaction_id in ops; globals()[e["name"]](e, ops)
            value = re.search(r"([\d,]+)$", e["formula"]); assert float(value[1].replace(",", ".")) == pytest.approx(e["strength"], abs=6e-5)
        assert set(c["future"]) == {o for e in c["counted"] + c["other"] if e["name"] != "size" for o in e["operations"] if T[o] > T[x.transaction_id]}
        if cut == "moment": assert not c["future"]
        assert c["counted"] or c["why"] == ["Ни один критерий не дал баллов"] and c["score"] == 0
        assert all(e["zero"] for e in c["other"]) and (c["checks"] or len(c["counted"] + c["other"]) == 4)


def size_fact(x, e, ops):
    own = [o for o in OUT[x.sender_account] if o != x.transaction_id]; assert set(ops) <= set(own)
    assert tiyn(AMT[x.transaction_id]) in e["lead"]
    if ops:
        v = sorted(AMT[o] for o in ops); m = (v[len(v) // 2] + v[(len(v) - 1) // 2]) / 2
        assert f"медиана {tiyn(m)}" in e["facts"][0][1] and f"в {ru(AMT[x.transaction_id] / m)} раза" == e["facts"][1][1]


def transit(e, ops):
    for a, b in zip(ops, ops[1:]): assert RAW[a]["receiver_account"] == RAW[b]["sender_account"] and T[a] < T[b]
    assert " → ".join([RAW[ops[0]]["sender_account"], *(RAW[o]["receiver_account"] for o in ops)]) in e["lead"] and " → ".join(tiyn(AMT[o]) for o in ops) in e["lead"]
    mids = [RAW[o]["receiver_account"] for o in ops[:-1]]; assert e["facts"][0][1] == f"{len(mids)}: {', '.join(mids)}"
    if not e["facts"][2][1]: return                                            # вызов из ring: возраст там не факт
    for m, shown, o in zip(mids, e["facts"][2][1].split("; "), ops):
        ages = [float(RAW[k]["sender_account_age_days"]) - (T[k] - T[o]).total_seconds() / 86400 for k in OUT[m]]
        assert shown == f"{m}: неизвестен" or min(ages) - 1.01 <= int(re.search(r"(\d+) дн", shown)[1]) <= max(ages) + 1.01


def ring(e, ops):
    transit(dict(e, lead=e["lead"] + " → ".join(tiyn(AMT[o]) for o in ops), facts=[(0, f"{len(ops)-1}: " + ", ".join(RAW[o]["receiver_account"] for o in ops[:-1])), 0, (0, "")]), ops)
    assert RAW[ops[-1]]["receiver_account"] == RAW[ops[0]]["sender_account"] and e["facts"][0][1] == ru(100 * AMT[ops[-1]] / AMT[ops[0]]) + "%"


def collect(e, ops):
    acc = e["lead"].split()[0]; ins = [o for o in ops if RAW[o]["receiver_account"] == acc]; outs = [o for o in ops if RAW[o]["sender_account"] == acc]
    assert len(ins) + len(outs) == len(ops) and f"{tiyn(sum(AMT[o] for o in ins))} от {len({RAW[o]['sender_account'] for o in ins})} " in e["lead"]


def series(e, ops):
    acc = RAW[ops[0]]["sender_account"]; assert {RAW[o]["sender_account"] for o in ops} == {acc} and (T[ops[-1]] - T[ops[0]]).total_seconds() <= 3600
    assert f"отправил {len(ops)} " in e["lead"] and tiyn(sum(AMT[o] for o in ops)) in e["lead"] and e["lead"].endswith(f"получателей {len({RAW[o]['receiver_account'] for o in ops})}")
    assert f"с {T[ops[0]]:%H:%M} до {T[ops[-1]]:%H:%M}" in e["lead"]


def threshold(e, ops):
    assert len({(RAW[o]["sender_account"], RAW[o]["receiver_account"]) for o in ops}) == 1 and e["facts"][0][1] == str(len(ops))
    limit = float(e["lead"].split("чуть ниже ")[1].replace(" ₸", "").replace(" ", "").replace("\u00a0", "")); assert all(.94 * limit < AMT[o] < limit for o in ops)


def test_fifteen_night_operations_stay_medium_and_say_why(official):
    seen = 0
    for x, c in all_cards(official, "retro"):
        if not (c["counted"] and c["counted"][0]["name"] == "series"): continue
        seen += 1; ops = c["counted"][0]["operations"]; text = " ".join(c["why"])
        assert c["level"] == "средний" and 56 < c["score"] < 62.1 and all(T[o].hour < 6 for o in ops) and len(ops) == 5
        assert "Почему не High" in text and "Независимых признаков для High не хватает" in text and "само по себе ничего не доказывает" in text and "0 баллов" in text
        most = float(re.search(r"не больше ([\d,]+)%", text)[1].replace(",", "."))
        moved = []                                                              # сколько получатели отправили за 12 часов, из CSV
        for o in ops:
            r = RAW[o]["receiver_account"]; moved.append(min(1, sum(AMT[k] for k in OUT.get(r, []) if 0 < (T[k] - T[o]).total_seconds() <= 43200) / AMT[o]))
        assert most < 80 and most <= 100 * max(moved) + .1
        near = lambda k: (T[ops[0]] - T[k]).total_seconds() <= 43200 and (T[k] - T[ops[-1]]).total_seconds() <= 43200   # ±12 ч вокруг серии — не история
        past = [k for k in OUT[x.sender_account] if not near(k)]; assert f"ночных операций в истории: 0 из {len(past)}" in str(c["counted"][0]["facts"]) and all(T[k].hour >= 7 for k in past)
    assert seen == 15


def test_sixty_three_operations_with_75_show_confirmed_facts(official):
    seen = {}
    for x, c in all_cards(official, "retro"):
        if abs(c["score"] - 75) > 1e-6: continue
        e = c["counted"][0]; seen[e["name"]] = seen.get(e["name"], 0) + 1; text = " ".join(c["why"])
        assert len(c["counted"]) == 1 and all(s == "подтверждён" for *_, s in e["facts"]) and "= 0,75" in e["formula"]
        assert all(v in text for _, v, _ in e["facts"]) and "а не вероятность преступления" in text and "случаи разной силы" in text
    assert seen == dict(transit=23, collect=24, threshold=16)


def test_unstable_marks(official):
    c = official.card("T000569", "retro"); m = dict(c["marks"])
    assert score(c["score"]) == "36,9" and c["level"] == "низкий" and "от 36,9 до 40,7" in m["unstable"] and "ручная проверка" in m["unstable"]
    assert "284 000 ₸" in m["linked"] and "T000365" in m["linked"] and "баллов не добавляет" in m["linked"] and "18,9 раза" in c["why"][0]
    marked = {x.transaction_id for x, c in all_cards(official, "retro") if "unstable" in dict(c["marks"])}; assert marked == {"T000569", "T000507"}


def test_explanations_differ_and_are_not_generic(official):
    leads = {}
    for x, c in all_cards(official, "retro"):
        for e in c["counted"]: leads.setdefault(e["lead"], set()).add(e["operations"])
    assert all(len(v) == 1 for k, v in leads.items() if "при обычных" not in k and "сравнить" not in k)      # одинаковый текст только у одной и той же схемы
    assert not any(w in k.lower() for k in leads for w in ("преступ", "мошен", "отмыв"))
