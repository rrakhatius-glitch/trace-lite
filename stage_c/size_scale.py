"""Шкала суммы К6 и T000569. python stage_c/size_scale.py"""
import math, random, sys
from collections import Counter
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.stdout.reconfigure(encoding="utf-8")
from core import Data, View, read, level, run, DAY, H, PARAMS
ROWS = read(HERE.parent / "data/transactions.csv"); D = Data(ROWS); V = View(D); R = [V.score(i) for i in range(D.n)]; ix = {t: i for i, t in enumerate(D.id)}
med = lambda x: (sorted(x)[len(x) // 2] + sorted(x)[(len(x) - 1) // 2]) / 2
def rest(i):
    c = R[i]["criteria"]; plan = {k for n in ("series", "threshold") if c.get(n) for k in c[n]["ops"]}
    return [D.a[j] for j in D.out[D.s[i]] if j != i and j not in plan]
flow = {i for i in range(D.n) if R[i]["F"] > 0 or R[i]["criteria"].get("threshold") or R[i]["criteria"].get("series")}
print("--- 1. разброс обычных сумм: r = сумма / медиана прочих, история >= 3")
z = {i: D.a[i] / med(rest(i)) for i in range(D.n) if len(rest(i)) >= 3}; q = sorted(z[i] for i in z if i not in flow)
print("  операций", len(z), "вне схем и серий", len(q), "квантили", {p: round(q[min(len(q) - 1, int(p * len(q)))], 2) for p in (.5, .75, .9, .95, .975, .99)})
for x in (2, 3, 5, 10, 15, 16, 16.41, 18.93, 20, 30): print(f"  r >= {x}: {sum(v >= x for v in q)} операций, {100 * sum(v >= x for v in q) / len(q):.2f}%")
print("  в промежутке 6–40:", sorted((round(z[i], 2), D.id[i], round(R[i]["R"], 1)) for i in z if i not in flow and 6 <= z[i] <= 40))
print("--- 2. другая мера: робастное отклонение ln(сумма), делённое на MAD счёта (не меньше общего типичного)")
pool = [abs(math.log(a) - math.log(med(rest(i)))) for i in z if i not in flow for a in rest(i)]; common = 1.4826 * med(pool)
def zz(i):
    x = [math.log(a) for a in rest(i)]; m = med(x); own = 1.4826 * med([abs(v - m) for v in x]); return (math.log(D.a[i]) - m) / max(own, common), own
print("  общий типичный разброс ln:", round(common, 3)); six = "T000315 T000365 T000507 T000569 T000904 T000927 T000868 T000277 T000357 T000753".split()
for t in six:
    i = ix[t]; h = rest(i)
    print("  ", t, "R", round(R[i]["R"], 1), "n", len(h), "r", round(D.a[i] / med(h), 1), "к максимуму", round(D.a[i] / max(h), 1), "робастное z", round(zz(i)[0], 1) if len(h) >= 3 else None, "предел доказуемости 1/(n+1)", round(1 / (len(h) + 1), 3), "К6 без одной строки", [round(100 * v, 1) for v in V.size_range(i, set())])
print("--- 3. T000569"); i = ix["T000569"]; h = rest(i); print("  история", [v // 100 for v in sorted(h)], "медиана", med(h) / 100, "среднее", round(sum(h) / len(h) / 100), "геом. среднее", round(math.exp(sum(map(math.log, h)) / len(h)) / 100))
f = lambda r, lo=3., span=10., hi=.5: 100 * hi * min(1, max(0, math.log(r / lo) / math.log(span)))
print("  балл от r:", {r: round(f(r), 1) for r in (3, 5, 10, 12, 14, 15, 16, 16.41, 17, 18, 18.93, 20, 25, 30)}); print("  наклон: +10% к сумме =", round(50 * math.log10(1.1), 2), "балла")
print("  сумма для 40 баллов:", round(3 * 10 ** .8 * med(h) / 100), "₸; медиана для 40:", round(D.a[i] / 100 / (3 * 10 ** .8)), "₸")
rng = random.Random(1); b = [f(D.a[i] / med([rng.choice(h) for _ in h])) for _ in range(20000)]; b.sort(); print("  бутстрэп медианы: 5–95%", round(b[1000], 1), "–", round(b[19000], 1), "доля >= 40:", round(sum(x >= 40 for x in b) / 20000, 3))
print("  центр = среднее:", round(f(D.a[i] / (sum(h) / len(h))), 1), "| геом. среднее:", round(f(D.a[i] / math.exp(sum(map(math.log, h)) / len(h))), 1), "| медиана:", round(f(D.a[i] / med(h)), 1))
print("--- 4. параметры шкалы: T000569 и весь файл")
for lo in (2, 2.5, 3, 4):
    for span in (5, 7, 10, 15):
        r = [x["R"] for x in run(ROWS, dict(ratio=lo, ratio_span=span), with_moment=False)[1]]; c = Counter(map(level, r)); print(f"  начало {lo}, полная сила при r = {lo * span:g}: T000569 {r[i]:.1f}, граница 40 при r = {lo * span ** .8:.1f}, L/M/H {c['Low']}/{c['Medium']}/{c['High']}")
print("--- 5. связь с поступлением")
for x in range(D.n):
    for m in V.linked_inflow(x): j = m["inflow"]; print("  отметка", D.id[j], D.a[j] // 100, "->", D.id[x], D.a[x] // 100, {k: round(v, 3) for k, v in m.items() if k != "inflow"}, "R", round(R[x]["R"], 1))
a = D.s[i]; ev = sorted([(D.t[k], "+", D.a[k] // 100, D.id[k]) for k in D.inn[a]] + [(D.t[k], "-", D.a[k] // 100, D.id[k]) for k in D.out[a]]); bal = 0
for t, s, v, n in ev: bal += v if s == "+" else -v; print("   ", n, s, v, "видимый остаток от нуля", bal)
big = [k for k in range(D.n) if D.a[k] >= 1e7 and V.passed(k)[0] < .8]; print("  крупных поступлений, не ушедших за 12 ч:", len(big), "у получателя есть исходящие за следующие 14 дней:", sum(any(12 * H < D.t[j] - D.t[k] <= 14 * DAY for j in D.out.get(D.r[k], [])) for k in big))
print("  если расширить окно «своевременности» транзита:")
B = [x["R"] for x in R]
for d1, d0 in ((12, 24), (24, 48), (72, 168), (168, 336)):
    r = run(ROWS, dict(delay1=float(d1), delay0=float(d0)), with_moment=False)[1]; c = Counter(level(x["R"]) for x in r)
    print(f"   {d1}–{d0} ч: T000365 {r[ix['T000365']]['R']:.1f} T000569 {r[i]['R']:.1f}, L/M/H {c['Low']}/{c['Medium']}/{c['High']}, баллы изменились у {sum(abs(p - q['R']) > .01 for p, q in zip(B, r))}, поднялись на 5+ {sum(q['R'] - p >= 5 for p, q in zip(B, r))}, новых операций с F>0: {sum(q['F'] > 0 and x['F'] == 0 for x, q in zip(R, r))}")
