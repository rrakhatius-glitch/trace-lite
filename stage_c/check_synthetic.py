"""Синтетика для редакции 7: ожидание посчитано вручную. python stage_c/check_synthetic.py -> synthetic_results.csv"""
import csv, random, sys
from datetime import datetime, timedelta
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
from core import run, blend, split, Data, View, problems, level
from helpers import K, rows, hist
log = []


def add(name, expected, actual, tol=.01):
    ok = all(abs(a - e) <= tol for a, e in zip(actual, expected)) and len(actual) == len(expected)
    log.append(dict(condition=name, expected=[round(x, 2) for x in expected], actual=[round(x, 2) for x in actual], status="PASS" if ok else "FAIL"))


def go(ops, ids, **k):
    d, r, m, a = run(rows(ops, **k)); ix = {t: i for i, t in enumerate(d.id)}
    return [r[ix[i]]["R"] for i in ids], [m[ix[i]]["R"] for i in ids], a, d, r, m


chain = hist("A", 200 * K) + [(0, "A", "M1", 500 * K, "a"), (20, "M1", "M2", 490 * K, "b"), (40, "M2", "C", 480 * K, "c")]
r, m, a, *_ = go(chain, "abc", ages=dict(M1=5, M2=5))
add("Транзит через двух новых посредников, ретроспектива", [75, 75, 75], r); add("То же на момент операций", [0, 58.33, 75], m)
add("Риск счетов A, M1, M2 по своим действиям", [0, 58.33, 75], [a[x]["own"] for x in ("A", "M1", "M2")])
add("C только получил один перевод: контекст 25, доля поступлений не оценивается", [25], [a["C"]["context"]])
shop = [(60 * i, f"B{i}", "SHOP", (20 + 3 * i) * K, f"b{i}") for i in range(8)] + [(540, "SHOP", "SUP", 225 * K, "s")]
r, *_ = go(shop, ["b0", "s"]); add("Магазин 500 дней, новый поставщик", [50, 50], r)
r, *_ = go(hist("SHOP", 200 * K) + [(-9000, "SHOP", "SUP", 200 * K, "old")] + shop, ["b0"]); add("Магазин, поставщик прежний", [25], r)
r, *_ = go([(i * 5, "N", "N", 60 * K, f"n{i}") for i in range(5)], ["n0"], start="2026-11-16 03:00"); add("Самопереводы ночью", [0], r)
r, *_ = go([(0, "A", "M", 300 * K, "a"), (6, "B", "M", 300 * K, "b"), (60, "M", "C", 290 * K, "c")], "abc"); add("Два входа 300, выход 290: связан только поздний", [9, 41.67, 41.67], r)
pay = [(i * 3, "EMP", f"W{i}", 270 * K, f"p{i:02d}") for i in range(16)]
r, *_ = go(pay, ["p00"]); add("Зарплата 16 × 270 000, истории нет: только К6 без истории", [3.6], r)
dayh = [(-20 * 1440 + 1440 * i + 600, "N", f"H{i}", 25 * K, f"h{i}") for i in range(5)]
n5 = dayh + [(i * 3, "N", f"R{i}", 25 * K, f"n{i}") for i in range(5)]
r, *_ = go(n5, ["n0"], start="2026-11-16 03:00"); add("5 ночных переводов новым получателям, раньше только днём", [56.25], r)
r, *_ = go(dayh + [(i * 3, "N", f"R{i}", 25 * K, f"n{i}") for i in range(8)], ["n0"], start="2026-11-16 03:00"); add("8 таких переводов", [75], r)
day = [(-20 * 1440 + 1440 * i + 0, "N", f"H{i}", 25 * K, f"h{i}") for i in range(5)] + n5[5:]
r, *_ = go(day, ["n0"], start="2026-11-16 03:00"); add("Счёт, который всегда платит ночью, но серия первая", [25], r)
r, *_ = go([(-1440 * 9 + 600, "S", f"H{i}", 10 * K, f"h{i}") for i in range(3)] + [(i * 65, "S", "Q", 49 * K, f"s{i}") for i in range(5)], ["s0"]); add("5 × 49 000 новой паре", [75], r)
r, *_ = go(hist("A", 200 * K) + [(-5, "C", "M", 1, "d"), (0, "A", "M", 500 * K, "a"), (30, "M", "C", 490 * K, "c")], "a", ages=dict(M=5)); add("Приманка 1 ₸ от получателя не стирает транзит", [58.33], r)
r, *_ = go(hist("A", 200 * K) + [(0, "A", "M", 500 * K, "a"), (20, "M", "A", 500 * K, "b"), (60, "M", "C", 500 * K, "c")], "a", ages=dict(M=5)); add("Возвращённые деньги не транзит", [0], r)
r, *_ = go([(i * 600, *p, 300 * K, x) for i, (p, x) in enumerate(((("A", "B"), "a"), (("B", "C"), "b"), (("C", "A"), "c")))], "abc"); add("Кольцо из трёх счетов за 20 ч", [85, 85, 85], r)
r, *_ = go([(i, f"V{i}", "H", 10, f"v{i}") for i in range(5)] + [(60, "H", "D", 50, "o")], ["v0"]); add("Сбор по 10 ₸", [0], r)
r, *_ = go([(i * 60, f"V{i}", "H", 20 * K, f"v{i}") for i in range(5)] + [(300, "H", "D1", 48 * K, "o1"), (330, "H", "D2", 48 * K, "o2")], ["v0", "o1"], ages=dict(H=7)); add("Сбор с выводом двумя переводами, сборщик новый; первый вывод через час — ещё и быстрый транзит", [50, 58.33], r)
add("Лишний слабый признак не снижает балл: 0.467/0.5 и 0.5", [73.33], [100 * max(blend(.46667, .5, 0), blend(.5, .5, .5))], .02)
one = rows([(0, "A", "B", 300 * K, "x"), (60, "B", "C", 300 * K, "y"), (60, "B", "D", 300 * K, "z"), (120, "D", "E", 300 * K, "w")]); two = [dict(q, transaction_id={"y": "z", "z": "y"}.get(q["transaction_id"], q["transaction_id"])) for q in one]
f = lambda q: {(d.s[i], d.r[i]): r[i]["R"] for d, r, *_ in [run(q)] for i in range(d.n)}
A, B = f(one), f(two); add("Обмен ID одновременных операций", [0], [max(abs(A[k] - B[k]) for k in A)], 1e-9)

r, *_ = go(hist("A", 200 * K) + [(0, "A", "M", 500 * K, "a"), (540, "M", "C", 490 * K, "c")], "a", ages=dict(M=500)); add("Задержка 9 ч: 0,25·0,5", [12.5], r)
r, *_ = go(hist("M", 400 * K) + [(0, "A", "M", 100 * K, "a"), (30, "M", "C", 1000 * K, "c")], "c"); add("Оплата в основном своими деньгами (10% чужих): потока нет", [0], r)

# --- К4: обычные выплаты, поставщики, регулярные переводы, необычные серии
DAYS = 1440
def series(times, n, who, v=25 * K, step=3, acc="N", tag="s"):
    """times — минуты начала серий; who(k, i) — получатель i в серии k. Последняя серия помечена z."""
    return [(t + i * step, acc, who(k, i), v, f"{'z' if k == len(times) - 1 else tag + str(k)}_{i:02d}") for k, t in enumerate(times) for i in range(n)]
single = lambda days, hour=0, acc="N": [(-d * DAYS + hour * 60, acc, f"S{d}", 25 * K, f"q{acc}{d}") for d in days]
def k4(name, ops, expected, up=None, i="z_00", **k):
    d, r, m, a = run(rows(ops, **k)); x = d.id.index(i); add(name, [expected] + ([up] if up is not None else []), [r[x]["R"]] + ([r[x]["up"]] if up is not None else []))
same, new = (lambda k, i: f"W{i}"), (lambda k, i: f"W{k}_{i}")
k4("Зарплата: вторая месячная выплата тем же 16 людям", single([5, 8, 12, 20]) + series([-30 * DAYS, 0], 16, same), 0, 0)
k4("Зарплата: первая в файле, у счёта есть история", single([5, 8, 12, 20]) + series([0], 16, same), 25)
k4("Зарплата 16 × 25 000: истории нет, оценить нельзя", series([0], 16, same), 0, 25)
k4("Расчёты с 6 прежними поставщиками раз в неделю", series([-21 * DAYS, -14 * DAYS, -7 * DAYS, 0], 6, same), 0, 0)
k4("Поставщики каждый раз новые, но такие серии для счёта обычны", series([-21 * DAYS, -14 * DAYS, -7 * DAYS, 0], 6, new), 0, 0)
k4("Регулярные ночные переводы тем же 5 получателям", series([-21 * DAYS, -14 * DAYS, -7 * DAYS, 0], 5, same), 0, 0, start="2026-11-16 02:00")
k4("Регулярные ночные серии новым получателям: ночь и частота привычны", series([-21 * DAYS, -14 * DAYS, -7 * DAYS, 0], 5, new), 0, 0, start="2026-11-16 02:00")
for n in (4, 8, 16, 30): k4(f"Счёт с привычными сериями: {n} переводов, частота не добавляет", series([-21 * DAYS, -14 * DAYS, -7 * DAYS, 0], n, new, step=1), 0, 0)
day5 = single([4, 6, 9, 13, 17], 10)
k4("Необычная серия: 5 ночью новым", day5 + series([0], 5, new), 56.25, start="2026-11-16 02:00")
k4("Необычная серия: 8 ночью новым", day5 + series([0], 8, new), 75, start="2026-11-16 02:00")
k4("Ночью, половина суммы прежним получателям", day5 + [(-(20 + i) * DAYS + 600, "N", f"W0_{i}", 25 * K, f"o{i}") for i in range(4)] + series([0], 8, new), 37.5, start="2026-11-16 02:00")
k4("Ночью, истории нет: 0 и верхняя граница 75", series([0], 8, new), 0, 75, start="2026-11-16 02:00")
twice, t2 = day5 + series([-10 * DAYS, 0], 5, new), 100 * (.25 * 2 / 3 + .25 * 2 / 3 * (1 + .5 * .25))
for i, n in (("s0_00", "первая"), ("z_00", "вторая")): k4(f"Две ночные серии за месяц, {n}: T = 2/3, h = 1/2", twice, t2, i=i, start="2026-11-16 02:00")
nightly = [(-d * DAYS + 600, "N", f"L{d}", 25 * K, f"l{d}") for d in range(14)] + [(-d * DAYS + i * 3, "N", f"R{d}_{i}", 25 * K, f"n{d}_{i}") for d in range(14) for i in range(6)]
for d in (13, 7, 0): k4(f"Каждую ночь серия новым и днём один платёж: день {13 - d}, привычно", nightly, 0, i=f"n{d}_0", start="2026-11-16 02:00")
decoy = lambda v: [(-(18 + i % 3) * DAYS + 600 + i, "N", f"W0_{i}", v, f"o{i}") for i in range(8)]
k4("Заранее по 1 ₸ каждому: серия не становится привычной", day5 + decoy(1) + series([0], 8, new), 75, start="2026-11-16 02:00")
k4("Прежние платежи 10% суммы: получатели прежние", day5 + decoy(2500) + series([0], 8, new), 0, start="2026-11-16 02:00")
k4("Прежние платежи 9,9% суммы: получатели новые", day5 + decoy(2475) + series([0], 8, new), 75, start="2026-11-16 02:00")
k4("Две серии-приманки по 1 ₸ не делают частоту привычной", day5 + series([-21 * DAYS + 600, -19 * DAYS + 600], 4, lambda k, i: f"D{k}{i}", v=1, tag="d")[:4] + [(t + 2, a, b + "x", v, "e" + i) for t, a, b, v, i in series([-19 * DAYS + 600], 4, lambda k, i: f"D9{i}", v=1)] + series([0], 8, new), 75, start="2026-11-16 02:00")
k4("Днём серии привычны, эта ночью: интенсивность не усиливает", series([-20 * DAYS + 600, -13 * DAYS + 600, -6 * DAYS + 600, 0], 8, new), 50, start="2026-11-16 02:00")
k4("Дневной вывод 8 × 500 000 при обычных 25 000: серия 25 и сумма 41,19", day5 + series([0], 8, new, v=500 * K), 100 * blend(.25, .5 * __import__("math").log10(20 / 3), 0))
k4("16 переводов за 100 минут днём: один эпизод", day5 + series([0], 16, new, step=6.6), 25)
# --- границы
k4("2 перевода за час: серии нет", day5 + series([0], 2, new, v=60 * K), 0); k4("3 перевода: e = 0,5", day5 + series([0], 3, new, v=60 * K), 12.5); k4("4 перевода: e = 1", day5 + series([0], 4, new, v=60 * K), 25)
k4("Четвёртый ровно через 60 мин входит", day5 + series([0], 4, new, v=60 * K, step=20), 25); k4("Через 60 мин и 1 с не входит: e = 0,5", day5 + series([0], 4, new, v=60 * K, step=20 + 1 / 180), 12.5)
k4("Сумма серии 50 000 / 75 000: существенность 0", day5 + series([0], 5, new, v=10 * K), 0); k4("Сумма серии 75 000: существенность 0,5", day5 + series([0], 5, new, v=15 * K), 12.5)
k4("История 2 дня: оценить нельзя", single([5, 8]) + series([0], 5, new), 0, 25); k4("История 3 дня: оценивается", single([5, 8, 12]) + series([0], 5, new), 25, 25)
size = lambda v: go(hist("A", 20 * K, 5) + [(0, "A", "B", v, "a")], "a")[0]
add("К6: r = 3 → 0; r = 3·10^0,8 → 40; r = 30 и 300 → 50", [0, 40, 50, 50], [size(v)[0] for v in (60 * K, round(20 * K * 3 * 10 ** .8, 2), 600 * K, 6000 * K)])
add("Уровни на границах", [1, 1, 1, 1], [level(39.9999) == "Low", level(40) == "Medium", level(69.9999) == "Medium", level(70) == "High"])
thr = lambda v, n=5: go(hist("S", 10 * K) + [(i * 65, "S", "Q", v, f"s{i}") for i in range(n)], ["s0"])[0][0]
add("К5: 47 000 → 0; 47 500 → 75; 49 999 → 75; 50 000 → 0", [0, 75, 75, 0], [thr(v) for v in (47_000, 47_500, 49_999, 50_000)])
add("К5: 2, 3, 5 переводов", [0, 62.5, 75], [thr(49 * K, n) for n in (2, 3, 5)])
# --- пропуски и ошибки
blank = rows(chain, ages=dict(M1="", M2="")); d, r, *_ = run(blank); add("Возраст посредников неизвестен: 58,33 и верхняя граница 75", [58.33, 75], [r[d.id.index("a")]["R"], r[d.id.index("a")]["up"]])
part = rows(chain, ages=dict(M1=5, M2=5))
for x in part: x["city"] = x["channel"] = ""
add("Пустые город и канал не влияют", [75, 75, 75], [run(part)[1][k]["R"] for k in (3, 4, 5)])
add("Пустой набор", [0], [len(run([])[1])])
base = rows(chain); fails = 0
for change in (dict(amount=""), dict(amount="nan"), dict(amount="0"), dict(amount="-5"), dict(amount="1.005"), dict(amount="abc"), dict(timestamp=""), dict(timestamp="вчера"), dict(sender_account=""), dict(receiver_account=None), dict(transaction_id=""), dict(transaction_id="b"), dict(sender_account_age_days="-1"), dict(sender_account_age_days="x")):
    try: run([dict(q, **change) if q["transaction_id"] == "a" else q for q in base]); fails += 1
    except ValueError: pass
add("14 видов испорченных строк отклоняются с сообщением", [0], [fails])
# --- независимость признаков
r, *_ = go(day5[:0] + [(-d * DAYS, "S", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)] + [(i * 5, "S", "Q", 49 * K, f"s{i}") for i in range(5)], ["s0"], start="2026-11-16 02:00"); add("К4 и К5 на одних операциях: максимум, не сумма", [75], r)
r, *_ = go([(-d * DAYS + 600, "M", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)] + [(-30, "A", "M", 500 * K, "a")] + [(i * 3, "M", f"R{i}", 98 * K, f"m{i}") for i in range(5)], ["m2"], ages=dict(M=5)); add("Раздача чужих денег: поток и темп зависимы, берётся максимум 58,33", [58.33], r)
u, *_ = go(hist("A", 200 * K) + [(0, "A", "M1", 500 * K, "a"), (20, "M1", "M2", 490 * K, "b"), (40, "M2", "C", 480 * K, "c")] + [(-DAYS * d, m, "Z", 10 * K, f"{m}{d}") for m in ("M1", "M2") for d in (3, 5, 7)], "bc", ages=dict(M1=5, M2=5)); add("Посредник пересылает чужое: крупная сумма не добавляется", [75, 75], u)
r, *_ = go([(-d * DAYS + 600, "M", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)] + [(-60, "A", "M", 4800 * K, "a")] + [(i * 3, "M", f"R{i}", 600 * K, f"m{i}") for i in range(8)], ["m3"], start="2026-11-16 02:00"); add("Раздача 4,8 млн чужих ночью 8 × 600 000: темп 75, сумма не прибавляется", [75], r)
r, *_ = go([(-d * DAYS + 600, "M", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)] + [(i * 3, "M", f"R{i}", 600 * K, f"m{i}") for i in range(8)], ["m3"], start="2026-11-16 02:00"); add("То же своими деньгами: независимы, 0,75 ⊕ К6", [100 * blend(.75, .5 * __import__("math").log10(8), 0)], r)
r, *_ = go([(-60, "S", "A", 250 * K, "s")] + hist("A", 200 * K) + [(0, "A", "M1", 500 * K, "a"), (20, "M1", "M2", 490 * K, "b"), (40, "M2", "C", 480 * K, "c")], "a", ages=dict(M1=5, M2=5)); add("Первая операция маршрута наполовину своими, сумма обычна", [75], r)
r, *_ = go([(-DAYS * 3, "S", "Q", 1, "o")] + hist("S", 10 * K) + [(i * 65, "S", "Q", 49 * K, f"s{i}") for i in range(5)], ["s0"]); add("К5: 1 ₸ заранее не делает пару прежней", [75], r)
mule = [(-d * DAYS + 600, "M", f"H{d}", 25 * K, f"h{d}") for d in (4, 6, 9)]
part = lambda n, wait=60: go(mule + [(-wait, "A", "M", 4800 * K, "a")] + [(i * 3, "M", f"R{i}", 600 * K, f"m{i}") for i in range(n)], [f"m{n - 1}"], start="2026-11-16 02:00")
q = lambda n: 100 * (.25 + .25 * (1 + max(0, min(1, (n - 4) / 4))))
add("Раздача чужих денег, ушло 50% / 62,5% / 75%: сумма не прибавляется", [q(4), q(5), q(6)], [part(n)[0][0] for n in (4, 5, 6)])
add("То же на момент каждой операции", [q(4), q(5), q(6), q(7), q(8)], [part(n)[1][0] for n in (4, 5, 6, 7, 8)])
z = [part(4, w)[0][0] for w in range(300, 760, 5)]; add("Задержка 5–12,6 ч: переход плавный, скачок за 5 мин не более 0,5", [1], [max(abs(a - b) for a, b in zip(z, z[1:])) <= .5])
r, *_ = go(hist("M", 400 * K) + [(-60, "Z", "M", 5000 * K, "z"), (0, "A", "M", 100 * K, "a"), (30, "M", "C", 1000 * K, "c")], "c"); add("Постороннее поступление 5 млн не создаёт потока: 10% пересланных чужих", [0], r)
r, *_ = go(mule + [(-1500 + i * 60, f"V{i}", "M", 800 * K, f"v{i}") for i in range(6)] + [(i * 3, "M", f"R{i}", 600 * K, f"m{i}") for i in range(8)], ["m3"], start="2026-11-16 02:00"); add("Раздача ночью позже 12 ч после сбора: вариант «потока нет»", [100 * blend(.75, .5 * __import__("math").log10(8), 0)], r)
r, *_ = go(mule + [(i * 3, "M", f"R{i}", 300 * K, f"m{i}") for i in range(5)], ["m2"], start="2026-11-16 02:00"); r2, *_ = go(mule + [(-60, "A", "M", 1500 * K, "a")] + [(i * 3, "M", f"R{i}", 300 * K, f"m{i}") for i in range(5)], ["m2"], start="2026-11-16 02:00"); add("Ночью 5 × 300 000 своими и после транзитного поступления", [100 * blend(.5625, .5 * __import__("math").log10(4) , 0), 56.25], r + r2)
# --- отметка о связи
line = lambda extra=(), inflow=True: rows([(-d * DAYS, "A", f"H{d}", 17 * K, f"h{d}") for d in (8, 10, 12, 14)] + ([(-5.8 * DAYS, "P", "A", 284 * K, "in")] if inflow else []) + list(extra) + [(0, "A", "B", 279 * K, "a")])
def mark(q): d, r, *_ = run(q); x = d.id.index("a"); return len(View(d).linked_inflow(x)), r[x]["R"], r[d.id.index("in")]["F"] if "in" in d.id else 0
add("Связь с поступлением: отметка есть, балл тот же, потока нет", [1, mark(line(inflow=False))[1], 0], list(mark(line())), 1e-9)
add("Между ними пришла ещё более крупная сумма: отметки нет", [0], [mark(line([(-3 * DAYS, "P2", "A", 5000 * K, "e")]))[0]])
add("Счёт между делом потратил больше 10%: отметки нет", [0], [mark(line([(-3 * DAYS, "A", "H9", 40 * K, "e")]))[0]])
rng, bad = random.Random(5), dict(range=0, parts=0, future=0, rename=0, up=0, shuffle=0, unrelated=0, own=0, bounds=0)
SEEDS = dict(a=(5, 60), b=(6, 60))
PART = sys.argv[1] if len(sys.argv) > 1 else 'a'
rng = random.Random(SEEDS[PART][0])
for _ in range(SEEDS[PART][1]):
    acc = "ABCDEF"; ops = sorted([(rng.randrange(0, 4000, 10), *rng.sample(acc, 2), rng.choice([49 * K, 60 * K, 120 * K, 250 * K, 300 * K, 480 * K, 600 * K]) + rng.choice([0, 0, .37]), f"R{i:02d}") for i in range(26)])
    age = {c: rng.choice([5, 40, 500]) for c in acc}; q = rows(ops, ages=age); d, r, m, a = run(q)
    for v in (*r, *m):
        bad["up"] += v["up"] < v["R"] - 1e-6; bad["range"] += not 0 <= v["R"] <= 100 + 1e-9; bad["parts"] += abs(sum(v["parts"].values()) - v["R"]) > 1e-6; bad["bounds"] += not v["lo"] - 1e-6 <= v["R"] <= v["hi"] + 1e-6
    k = rng.randrange(5, 25); cut = [x for x in q if x["timestamp"] <= q[k]["timestamp"]]; d2, _, m2, a2 = run(cut)
    late = {d.id[i]: m[i]["R"] for i in range(d.n)}; bad["future"] += any(abs(late[d2.id[i]] - m2[i]["R"]) > 1e-9 for i in range(d2.n))
    mp = dict(zip(acc, rng.sample(["Q1", "Z", "K9", "M", "B", "A"], 6))); d3, r3, *_ = run([dict(x, sender_account=mp[x["sender_account"]], receiver_account=mp[x["receiver_account"]]) for x in q]); bad["rename"] += any(abs(x["R"] - y["R"]) > 1e-6 for x, y in zip(r, r3))
    sh = q[:]; rng.shuffle(sh); bad["shuffle"] += any(abs(x["R"] - y["R"]) > 1e-9 for x, y in zip(r, run(sh, with_moment=False)[1]))
    ex = rows([(t, "U" + s, "U" + z, round(v * 7, 2), "U" + i) for t, s, z, v, i in ops]); d4, r4, *_ = run(q + ex, with_moment=False); u = {d4.id[i]: r4[i]["R"] for i in range(d4.n)}; bad["unrelated"] += any(abs(u[d.id[i]] - r[i]["R"]) > 1e-9 for i in range(d.n))
add(f"60 случайных наборов: диапазон, сумма вкладов, границы, будущее, переименование, порядок строк, посторонние строки, верхняя граница", [0] * 8, [bad[k] for k in ("range", "parts", "bounds", "future", "rename", "shuffle", "unrelated", "up")])

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with open(HERE / f"synthetic_results_{PART}.csv", "w", newline="", encoding="utf-8-sig") as h:
        w = csv.DictWriter(h, log[0].keys()); w.writeheader(); w.writerows(log)
    for x in log: print(x["status"], "|", x["condition"], "| ожидалось", x["expected"], "| факт", x["actual"])
    print(sum(x["status"] == "PASS" for x in log), "из", len(log))
