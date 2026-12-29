"""Как из описания сценария получаются файл операций и метки. Ни один модуль анализа здесь не импортируется."""
from __future__ import annotations

import csv
import hashlib
import io
import random
from datetime import datetime, timedelta

START, END = datetime(2026, 11, 2), 840              # начало файла; длина фоновой жизни в часах
B = 400                                              # час, с которого обычно начинается проверяемая история: 18 ноября, 16:00
COLUMNS = ("transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "sender_account_age_days")
SUSPICIOUS, ORDINARY, UNKNOWN = "П", "О", "Н"
CASES = []


def life(acc, n=8, first=10, step=48, a=9):
    """Обычная жизнь счёта: небольшие дневные покупки. Суммы в тысячах тенге."""
    made = [(first + k * step + (k * 7) % 5, acc, f"shop{k % 4}", a + (k * 3) % 7) for k in range(n)]
    assert all(8 <= t % 24 < 23 for t, *_ in made), "покупки должны быть дневными"
    return made


def many(*accounts, **kw): return [r for k, a in enumerate(accounts) for r in life(a, first=10 + k, **kw)]


def case(code, ty, kind, form, title, ops, *, life=(), ages=None, links=(), never=(), signs=(), reasons=(), codes=(), ordinary=(), why, limit, twin="", same=False):
    """ops — операции проверяемой истории по порядку; links и never — пары номеров в ops: ожидаемая и невозможная связь «вход → выход».

    kind: П — построено как подозрительное, О — обычная жизнь, Н — по данным вывода сделать нельзя.
    form: основной | слепая зона | жёсткий двойник | лёгкий двойник | без данных. same — в файле двойник неотличим от своей пары."""
    assert code not in {c["id"] for c in CASES}, code
    CASES.append(dict(id=code, typology=ty, kind=kind, form=form, title=title, ops=list(ops), life=list(life), ages=dict(ages or {}), links=list(links), never=list(never), signs=list(signs),
                      reasons=list(reasons), codes=list(codes), ordinary=list(ordinary), why=why, limit=limit, twin=twin, same=same))


def background(g):
    """Посторонние люди с мелкими покупками: они не относятся к истории, и отмечать их не за что."""
    return [(h + g.random(), f"by{k}", f"shop{g.randrange(4)}", round(g.uniform(4, 16), 2)) for k in range(7) for h in range(9 + k, END, 24 * (2 + k % 4)) if h % 24 >= 8]


def render(c):
    """(байты CSV, метка). Имена счетов и ID нейтральны и не подсказывают роль."""
    g = random.Random("trace-lite-bench:" + (c["id"] if not c["same"] else c["twin"]))         # одинаковый фон у неотличимой пары
    rows = [(t, s, r, a, None) for t, s, r, a in [*c["life"], *([] if c["form"] == "исследование" else background(g))]] + [(*o, k) for k, o in enumerate(c["ops"])]
    names = sorted({x for r in rows for x in r[1:3]}); codes = g.sample(range(100, 1000), len(names)); acc = {n: f"ACC{k:04d}" for n, k in zip(names, codes)}
    ages = {n: c["ages"].get(n, 200 + g.randrange(900)) for n in names}
    order = sorted(range(len(rows)), key=lambda k: (rows[k][0], k)); ids, out = {}, io.StringIO(newline=""); w = csv.writer(out, lineterminator="\n"); w.writerow(COLUMNS)
    for n, k in enumerate(order, 1):
        t, s, r, a, mark = rows[k]; when = START + timedelta(seconds=round(t * 3600)); tid = f"T{n:06d}"
        if mark is not None: ids[mark] = tid
        w.writerow((tid, when, acc[s], acc[r], f"{a * 1000:.2f}", g.choice(("mobile", "card", "web")), "Астана", ages[s] + max(0, int(t // 24))))
    label = {k: v for k, v in c.items() if k not in ("ops", "life", "ages")}
    label |= dict(pattern=[ids[k] for k in range(len(ids))], links=[[ids[a], ids[b]] for a, b in c["links"]], never=[[ids[a], ids[b]] for a, b in c["never"]],
                  accounts={n: acc[n] for n in sorted({x for o in c["ops"] for x in o[1:3]})})
    return out.getvalue().encode("utf-8"), label


def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest()
