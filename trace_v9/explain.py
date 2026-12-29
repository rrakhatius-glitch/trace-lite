"""Объяснения строятся из фактов, которые использовало ядро: суммы, сроки, возраст, ID операций. Баллы здесь не считаются."""
from collections import defaultdict
from datetime import datetime, timedelta

from .core import DAY, H, LIMITS

TITLES = dict(transit="Транзит", ring="Возврат к источнику", collect="Сбор и вывод", series="Необычная серия", threshold="Суммы под порогом", size="Нетипичная сумма")
BASE = datetime(2000, 1, 1)


def ru(x, digits=1):
    s = f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")
    return s.rstrip("0").rstrip(",") if digits else s


def money(tiyn):
    return ru(tiyn / 100, 2) + " ₸"


def score(x):
    """Один знак; больше, если округление перешло бы границу уровня."""
    for k in (1, 2, 3, 4, 5, 6):
        if all((round(x, k) >= b) == (x >= b) for b in (40, 70)):
            return ru(x, k)
    return ru(x, 6)


def percent(x):
    return ru(100 * x) + "%"


def span(sec):
    if sec < 60: return f"{int(sec)} с"
    if sec < 3600: return f"{int(sec // 60)} мин"
    if sec < 2 * DAY: return f"{int(sec // 3600)} ч" + (f" {int(sec % 3600 // 60)} мин" if sec % 3600 >= 60 else "")
    return f"{ru(sec / DAY)} дн."


def when(t):
    return f"{BASE + timedelta(seconds=t):%d.%m.%Y %H:%M}"


def clock(t):
    return f"{BASE + timedelta(seconds=t):%H:%M}"


def count(n, one, few, many):
    w = many if 11 <= n % 100 <= 14 else one if n % 10 == 1 else few if n % 10 in (2, 3, 4) else many
    return f"{n} {w}"


def age(x):
    return "неизвестен" if x is None else f"{int(x)} дн."


def status(f):
    return "нет данных" if f is None else "подтверждён" if f >= 1 - 1e-9 else "не подтверждён" if f <= 1e-9 else f"частично, {percent(f)}"


def route(d, ops):
    return [d.s[ops[0]], *(d.r[i] for i in ops)]


def _standard(p, c, extra=1.0):
    lo, hi = p[c["name"] + "_lo"], p[c["name"] + "_hi"]
    total = sum(f or 0 for _, f in c["facts"])
    k = c["fit"] * extra
    text = f"{ru(lo, 2)} + {ru(hi - lo, 2)} × {ru(total, 2)}/{len(c['facts'])}"
    text = f"({text})" if k < 1 - 1e-9 or c["counter"] else text
    return text + (f" × {ru(k, 3)} (условие)" if k < 1 - 1e-9 else "") + (" × 0,5 (контрсигнал)" if c["counter"] else "") + f" = {ru(c['s'], 4)}"


def criterion(v, x, c):
    """Критерий c для операции x в срезе v: вывод, факты со значениями, формула силы, операции-основания."""
    d, p, name, ops = v.d, v.p, c["name"], c["ops"]
    val, notes, extra = [], [], 1.0
    if name == "transit":
        mids = [d.r[i] for i in ops[:-1]]
        lead = f"деньги прошли {' → '.join(route(d, ops))}: {' → '.join(money(d.a[i]) for i in ops)} за {span(d.t[ops[-1]] - d.t[ops[0]])}"
        val = [f"{len(mids)}: {', '.join(mids)}", "; ".join(span(d.t[b] - d.t[a]) for a, b in zip(ops, ops[1:])), "; ".join(f"{m}: {age(v.age(m, d.t[i]))}" for m, i in zip(mids, ops))]
        notes.append("Отправлено дальше: " + "; ".join(f"{m} — {percent(v.passed(i)[0])}" for m, i in zip(mids, ops)))
        if x != ops[0]: notes.append(f"Сама операция оплачена пересланными деньгами на {percent(v.covered(x))}")
    elif name == "ring":
        lead = f"деньги вернулись к {d.s[ops[0]]}: {' → '.join(route(d, ops))}, ушло {money(d.a[ops[0]])}, вернулось {money(d.a[ops[-1]])}"
        val = [percent(d.a[ops[-1]] / d.a[ops[0]]), span(d.t[ops[-1]] - d.t[ops[0]])]
    elif name == "collect":
        outs = c["outs"]; acc = d.s[min(outs)]; G = [i for i in ops if i not in outs]
        links, _ = v.allocation(acc, 72)
        to = defaultdict(float)
        for (i, j), w in links.items():
            if i in G and j in outs: to[d.r[j]] += w
        top, total, moved = max(sorted(to), key=lambda a: to[a]), sum(d.a[i] for i in G), sum(to.values())
        lead = f"{acc} получил {money(total)} от {count(len({d.s[i] for i in G}), 'плательщика', 'плательщиков', 'плательщиков')} за {span(d.t[G[-1]] - d.t[G[0]])} и отправил дальше {percent(moved / total)}"
        val = [f"{acc}: {age(v.age(acc, d.t[ops[-1]]))}" if c["facts"][0][1] is None else f"{acc}: {age(v.age(acc, d.t[G[-1]]))} на последнее поступление",
               f"{top} получил {percent(to[top] / moved)} выведенного; " + ("раньше ему уже платили" if v.paid_before(acc, top, d.t[G[0]], to[top]) else "раньше ему сопоставимо не платили")]
        if x in outs:
            q = min(1.0, max(0.0, (min(1.0, outs[x]) - p["cover0"]) / (p["cover1"] - p["cover0"]))); extra = q
            notes.append(f"Сама операция оплачена собранными деньгами на {percent(min(1.0, outs[x]))}")
    elif name == "series":
        own = v.out(d.s[x]); first, last = d.t[ops[0]], d.t[ops[-1]]
        rest = [j for j in own if d.t[j] < first - 12 * H or d.t[j] > last + 12 * H]; days = {d.t[j] // DAY for j in rest}
        h, t, q, new = (f for _, f in c["facts"])
        lead = f"{d.s[x]} отправил {count(len(ops), 'перевод', 'перевода', 'переводов')} на {money(sum(d.a[j] for j in ops))} за {span(last - first)}, с {clock(first)} до {clock(last)}, получателей {len({d.r[j] for j in ops})}"
        base = f"история: {count(len(rest), 'операция', 'операции', 'операций')} в {count(len(days), 'день', 'дня', 'дней')}"
        unknown = f"оценить нельзя, {base}, нужно 3 дня"
        val = [unknown if h is None else f"похожих серий в другие дни: {'2 или больше' if h == 0 else round(2 * (1 - h))}; {base}",
               "дневное время" if t == 0 and not any(v.night(d.t[j]) for j in ops) else unknown if t is None else f"ночных операций в истории: {sum(v.night(d.t[j]) > 0 for j in rest)} из {len(rest)}",
               f"{count(len(ops), 'перевод', 'перевода', 'переводов')} за час; полная сила с 8", f"{percent(new)} суммы ушло получателям, которым раньше сопоставимо не платили"]
        H0, T0 = h or 0, t or 0
        formula = f"{ru(new, 2)} × [0,25 × {ru(max(H0, T0), 2)} + 0,25 × {ru(T0, 2)} × (1 + {ru(H0, 2)} × {ru(q, 2)})]" + (f" × {ru(c['fit'], 3)} (условие)" if c["fit"] < 1 - 1e-9 else "") + f" = {ru(c['s'], 4)}"
        notes.append("Частота сама по себе баллов не даёт: оценивается отклонение от поведения этого счёта")
    else:
        top = max(d.a[j] for j in ops); limit = min(l for l in LIMITS if l * 100 > top)
        lead = f"{count(len(ops), 'перевод', 'перевода', 'переводов')} {d.s[x]} → {d.r[x]} за {span(d.t[ops[-1]] - d.t[ops[0]])} по {money(min(d.a[j] for j in ops))}–{money(top)}, чуть ниже {ru(limit, 0)} ₸"
        val = [str(len(ops)), "раньше уже платили сопоставимо" if c["facts"][1][1] == 0 else "раньше сопоставимо не платили"]
    if name != "series": formula = _standard(p, c, extra)
    if c["counter"]: notes.append("Контрсигнал: похожие операции раньше проходили без пересылки, сила уменьшена вдвое")
    return dict(name=name, title=TITLES[name], lead=lead, facts=[(n, w, status(f)) for (n, f), w in zip(c["facts"], val)], formula=formula, notes=notes, strength=c["s"], operations=tuple(d.id[i] for i in ops))


def amount(v, x, z, plan):
    """К6 с его исходными числами."""
    d, rest = v.d, [j for j in v.out(v.d.s[x]) if j != x and j not in plan]
    med = d.a[x] / z["ratio"] if z["ratio"] else None
    facts, notes = [], []
    if med:
        facts.append((f"Обычная сумма {d.s[x]}", f"медиана {money(med)}, {count(len(rest), 'другая исходящая', 'другие исходящие', 'других исходящих')}", ""))
        facts.append(("Превышение", f"в {ru(z['ratio'])} раза", "ниже 3 раз не учитывается" if z["ratio"] <= 3 else "полная сила с 30 раз" if z["ratio"] < 30 else "полная сила"))
    if z["n"] < 3: facts.append(("История", f"{count(z['n'], 'операция', 'операции', 'операций')}, полный вес с трёх", "нет данных" if z["n"] == 0 else f"вес {percent(z['n'] / 3)}"))
    if z["counter"]: notes.append("Контрсигнал: этому получателю раньше платили похожую сумму, сила уменьшена вдвое")
    lead = f"{money(d.a[x])}" + (f" при обычных {money(med)}, в {ru(z['ratio'])} раза больше" if med and z["ratio"] > 1 else ", сравнить почти не с чем" if z["n"] < 3 else "")
    formula = (f"0,50 × lg({ru(z['ratio'], 2)} / 3), не больше 0,50 = " if med and z["n"] >= 3 and z["ratio"] > 3 and d.a[x] >= 1e7 and not z["counter"] else "сила = ") + ru(z["full"], 4)
    return dict(name="size", title=TITLES["size"], lead=lead, facts=facts, formula=formula, notes=notes, strength=z["full"], operations=tuple(d.id[j] for j in rest))
