"""Дополнительные сценарии к исправлению четырёх ошибок M10. Записаны и заперты ДО изменения кода M10.

Автор — тот же, кто писал и исправляет правила: это НЕ независимая и НЕ статистическая проверка. Прежний каталог стенда не меняется.
want — допустимые исходы по всему файлу; moment — допустимые исходы на момент; strength — наибольшая или нужная сила; explain — что должно быть названо."""
from benchmark import kit
from benchmark.kit import B, ORDINARY as O, SUSPICIOUS as P, UNKNOWN as N, many

MINE = []
SEEN, QUIET = ["strong", "flag"], ["silent", "ordinary"]
BOUND = "Связь означает «могло пройти»: остатки на счетах неизвестны."


def case(code, fix, kind, title, ops, scenario, *, want, strength=None, explain=None, moment=None, border=False, why, limit=BOUND, **kw):
    """strength: None — не оценивается, «flag» — не выше простой отметки, «strong» — нужна усиленная."""
    kit.case(code, "СЦ", kind, "пограничный" if border else {P: "положительный", O: "отрицательный", N: "пограничный"}[kind], title, ops, codes=[scenario], why=why, limit=limit, **kw)
    MINE.append({**kit.CASES.pop(), "fix": fix, "want": list(want), "strength": strength, "explain": explain, "moment": moment})


def jobs(acc, amount=200):
    """Счёт, на котором деньги обычно лежат: поступления и редкие небольшие расходы."""
    return [(t, f"JOB{acc}", acc, amount) for t in (9, 177, 345)]


shift = lambda rows, h: [(t + h, *r) for t, *r in rows]

# ------------------------------------------------ 1. пересылка частями
F1 = dict(fix=1, scenario="СЦ-1")
case("F1-P1", kind=P, title="поступление ушло двумя частями двум людям", ops=[(B, "A", "M", 500), (B + .5, "M", "X1", 245), (B + 1.5, "M", "X2", 245)], life=many("A", "M"), want=SEEN, explain="все операции", why="98 % ушло за полтора часа", **F1)
case("F1-P2", kind=P, title="три части одному и тому же получателю", ops=[(B, "A", "M", 600), (B + .5, "M", "X", 200), (B + 1, "M", "X", 198), (B + 2, "M", "X", 190)], life=many("A", "M"), want=SEEN, explain="все операции", why="98 % ушло за два часа", **F1)
case("F1-P3", kind=P, title="один плательщик прислал двумя платежами, ушло одним", ops=[(B, "A", "M", 200), (B + 1, "A", "M", 210), (B + 2, "M", "X", 402)], life=many("A", "M"), want=SEEN, explain="все операции", why="98 % двух поступлений ушло вместе", **F1)
case("F1-P4", kind=P, title="деньги обычно лежат неделями, а это поступление разошлось за час", ops=[(B, "A", "M", 900), (B + .3, "M", "X1", 300), (B + .6, "M", "X2", 295), (B + 1, "M", "X3", 290)], life=[*many("A", "M"), *jobs("M")], want=SEEN, strength="strong", explain="все операции",
     why="и суммы, и скорость необычны для самого счёта", **F1)
case("F1-O1", kind=O, title="зарплата сразу ушла на аренду и коммунальные, как и раньше", ops=[(B, "JOB", "M", 300), (B + 1, "M", "HOME", 200), (B + 2, "M", "UTIL", 90)], life=[*many("M"), (B - 336, "JOB", "M", 300), (B - 335, "M", "HOME", 200), (B - 334, "M", "UTIL", 90)], want=QUIET, explain="known_or_popular", why="те же получатели две недели назад", **F1)
case("F1-O2", kind=O, title="из поступления потрачено 40 % двумя платежами", ops=[(B, "A", "M", 300), (B + 1, "M", "X1", 60), (B + 2, "M", "X2", 60)], life=many("A", "M"), want=QUIET, why="большая часть осталась на счёте", limit="Обычная трата.", **F1)
case("F1-O3", kind=O, title="поступление потрачено частями за двое суток", ops=[(B, "A", "M", 400), (B + 20, "M", "X1", 200), (B + 47, "M", "X2", 190)], life=many("A", "M"), want=QUIET, why="для одного платежа такая задержка тоже не считается быстрой", limit="Медленный вывод так не поймать.", **F1)
case("F1-O4", kind=O, title="родители вдвоём прислали на учёбу, вуз получает от многих", ops=[(B, "MOM", "M", 200), (B + 1, "DAD", "M", 210), (B + 2, "M", "UNI", 400)], life=[*many("M"), *[(35 + 30 * k, f"st{k}", "UNI", 300 + 7 * k) for k in range(8)]], want=QUIET, explain="known_or_popular", why="получателю платят многие", **F1)
case("F1-N1", kind=N, title="одна из двух частей ушла в ту же секунду, что пришли деньги", ops=[(B, "A", "M", 300), (B, "M", "X1", 150), (B + 1, "M", "X2", 145)], life=many("A", "M"), never=[(0, 1)], want=["refused"], explain="одно время", why="без первой части условий пересылки нет", limit="Порядок по ID операции устанавливать нельзя.", **F1)
case("F1-N2", kind=N, title="второе поступление и выход прошли в одну секунду", ops=[(B, "A1", "M", 200), (B + 1, "A2", "M", 210), (B + 1, "M", "X", 402)], life=many("A1", "A2", "M"), never=[(1, 2)], want=["refused"], explain="одно время", why="без второго поступления выход вдвое больше входа", limit="Порядок по ID операции устанавливать нельзя.", **F1)
case("F1-B1", kind=P, border=True, title="семь частей за 17 часов: у самого края окна", ops=[(B, "A", "M", 700), *[(B + 5 + 2 * k, "M", f"X{k}", 98) for k in range(7)]], life=many("A", "M"), want=SEEN, explain="все операции", why="98 % ушло, но разрыв большой", **F1)
case("F1-B2", kind=P, border=True, title="два поступления вперемешку ушли двумя частями", ops=[(B, "A1", "M", 300), (B + .5, "A2", "M", 310), (B + 1, "M", "X1", 400), (B + 1.5, "M", "X2", 195)], life=many("A1", "A2", "M"), want=SEEN, explain="все операции", why="97,5 % двух поступлений ушло двумя платежами", limit="Какая часть какого поступления ушла, неизвестно.", **F1)

# ------------------------------------------------ 2. сила отметки
F2 = dict(fix=2, scenario="СЦ-1")
one = [(B, "A", "M", 300), (B + .4, "M", "X", 294)]
case("F2-P1", kind=P, title="деньги обычно лежат, а это поступление ушло через 24 минуты", ops=one, life=[*many("A", "M"), *jobs("M")], want=SEEN, strength="strong", explain="все операции", why="сумма и скорость необычны для истории самого счёта", **F2)
case("F2-P2", kind=P, title="два крупных поступления подряд, оба ушли разным людям", ops=[(B, "A1", "M", 300), (B + .4, "M", "X1", 294), (B + 1, "A2", "M", 210), (B + 1.4, "M", "X2", 206)], life=many("A1", "A2", "M"), want=SEEN, strength="strong", why="ушло почти всё пришедшее, а не одно поступление, и суммы необычны", **F2)
case("F2-P3", kind=P, title="цепочка через двух посредников, у обоих деньги обычно лежат", ops=[(B, "A", "M1", 400), (B + .5, "M1", "M2", 392), (B + 1, "M2", "X", 385)], life=[*many("A", "M1", "M2"), *jobs("M1"), *jobs("M2")], want=SEEN, strength="strong", explain="все операции", why="на обоих счетах суммы и скорость необычны", **F2)
case("F2-O1", kind=O, title="разовая помощь: первое поступление переслано новому человеку", ops=[(B, "A", "M", 250), (B + 2, "M", "X", 246)], life=many("A", "M"), want=[*SEEN, *QUIET], strength="flag", why="кроме самой пересылки, в файле ничего нет", limit="Подозрительная разовая пересылка выглядит так же.", **F2)
case("F2-O2", kind=O, title="посредник с десятью клиентами и одним тарифом", ops=[(B, "k0", "M", 200), (B + 1, "M", "z0", 196)], life=[r for k in range(1, 10) for r in ((12 + 36 * k, f"k{k}", "M", 150 + 9 * k), (13 + 36 * k, "M", f"z{k}", round((150 + 9 * k) * .98, 2)))], want=[*SEEN, *QUIET], strength="flag", why="для этого счёта пересылка — обычное дело", limit="Тип клиента файл не называет.", **F2)
case("F2-O3", kind=O, title="перевод между своими счетами без истории поступлений", ops=[(B, "A", "M1", 500), (B + 1, "M1", "M2", 495), (B + 2, "M2", "X", 490)], life=many("A", "M1", "M2"), want=[*SEEN, *QUIET], strength="flag", why="один факт пересылки нельзя считать дважды", limit="Владельцев счетов файл не называет.", **F2)
case("F2-B1", kind=N, title="у счёта почти нет истории: судить о силе не по чему", ops=one, life=many("A"), want=["flag"], strength="flag", explain="неизвестно", why="сравнить не с чем", limit="Новый счёт не равен подозрительному.", **F2)

# ------------------------------------------------ 3. первый эпизод повторяющейся истории
F3 = dict(fix=3)
E = 130                                              # 7 ноября, 10:00: до него уже есть небольшая история
rent = [(E, "JOB", "M", 300), (E + .5, "M", "HOME", 294)]
case("F3-O1", kind=O, scenario="СЦ-1", title="первая аренда из зарплаты; через две недели всё повторилось", ops=rent, life=[*many("M"), *shift(rent, 336)], want=QUIET, explain="known_or_popular", moment=SEEN, why="те же стороны и суммы позже", **F3)
ring = [(E, "F1", "F2", 300), (E + 5, "F2", "F3", 290), (E + 20, "F3", "F1", 280)]
case("F3-O2", kind=O, scenario="СЦ-2", title="первый круг расчётов трёх фирм; через две недели повторился", ops=ring, life=[*many("F1", "F2", "F3"), *shift(ring, 336)], want=QUIET, explain="mutual_payments", moment=SEEN, why="круг регулярный", **F3)
pay = [(E + .1 * k, "A", f"w{k}", a) for k, a in enumerate((47, 48, 46.5, 49, 48.5))]
case("F3-O3", kind=O, scenario="СЦ-4", title="первая зарплата пяти сотрудникам; через две недели вторая", ops=pay, life=[*many("A"), *shift(pay, 336)], want=QUIET, explain="same_people", moment=SEEN, why="те же люди позже", **F3)
part = [(E + k, "A", "Q", a) for k, a in enumerate((96, 97.5, 98, 99))]
case("F3-O4", kind=O, scenario="СЦ-5", title="первая оплата частями; через две недели такая же", ops=part, life=[*many("A"), *shift(part, 336)], want=QUIET, explain="same_series", moment=SEEN, why="та же серия тому же получателю позже", **F3)
fan = [*[(E + k, "S", f"m{k}", 60 + k) for k in range(4)], *[(E + 20 + k, f"m{k}", "T", (60 + k) * .985) for k in range(4)]]
case("F3-O5", kind=O, scenario="СЦ-8", title="первая зарплата и общая аренда; через две недели повторились", ops=fan, life=[*many("S", "m0", "m1", "m2", "m3"), (60, "T", "shop1", 12), *shift(fan, 336)], want=QUIET, explain="same_people", moment=SEEN, why="те же люди позже", **F3)
fee = [*[(E + k, f"p{k}", "K", 40) for k in range(5)], (E + 6, "K", "HALL", 195)]
case("F3-O6", kind=O, scenario="СЦ-3", title="первая складчина за зал; через две недели те же люди", ops=fee, life=[*many("K"), *shift(fee, 336)], want=QUIET, explain="known_payers", moment=SEEN, why="те же плательщики позже", **F3)
case("F3-P1", kind=P, scenario="СЦ-1", title="через две недели тот же отправитель, но деньги ушли другому", ops=[(E, "A", "M", 300), (E + .5, "M", "X", 294)], life=[*many("A", "M"), (E + 336, "A", "M", 300), (E + 336.5, "M", "Y", 294)], want=SEEN, moment=SEEN, why="получатель не повторился", **F3)
case("F3-P2", kind=P, scenario="СЦ-1", title="те же стороны повторились через три дня", ops=[(E, "A", "M", 300), (E + .5, "M", "X", 294)], life=[*many("A", "M"), (E + 72, "A", "M", 300), (E + 72.5, "M", "X", 294)], want=SEEN, moment=SEEN, why="повтор внутри недели может быть той же схемой", **F3)
case("F3-P3", kind=P, scenario="СЦ-8", title="позже отправитель платил только одному из четырёх посредников", ops=fan, life=[*many("S", "m0", "m1", "m2", "m3"), (60, "T", "shop1", 12), (E + 336, "S", "m0", 61)], want=SEEN, moment=SEEN, why="привычки у остальных не видно", **F3)
case("F3-B1", kind=N, scenario="СЦ-1", title="пересылка повторилась один раз через десять дней: привычка или вторая схема", ops=[(E, "A", "M", 700), (E + .3, "M", "X", 686)], life=[*many("A", "M"), (E + 240, "A", "M", 650), (E + 240.3, "M", "X", 637)], want=["ordinary"], explain="позже", moment=SEEN,
     why="файл показывает повтор, но не причину", limit="Повтор — не доказательство законности; на момент первой операции его не было видно.", **F3)

# ------------------------------------------------ 4. популярный получатель серии
F4 = dict(fix=4, scenario="СЦ-5")
NEAR = [(B + k, "A", "Q", a) for k, a in enumerate((96, 97.5, 98, 99))]
IN = [(B - 4, "Z", "A", 400)]
buyers = lambda n, first=30, a=35: [(first + 26 * k, f"c{k}", "Q", a + 4 * k) for k in range(n)]
case("F4-O1", kind=O, title="оплата частями магазину с девятью покупателями", ops=NEAR, life=[*many("A"), *IN, *buyers(9)], want=QUIET, explain="popular_receiver", why="получателю платят многие", **F4)
case("F4-O2", kind=O, title="у получателя ровно пять других плательщиков", ops=NEAR, life=[*many("A"), *IN, *buyers(5)], want=QUIET, explain="popular_receiver", why="прежний порог популярности — пять", **F4)
case("F4-P1", kind=P, title="у получателя четыре других плательщика", ops=NEAR, life=[*many("A"), *IN, *buyers(4)], want=SEEN, explain="все операции", why="до порога популярности не хватает", **F4)
case("F4-P2", kind=P, title="получателю больше никто не платит", ops=NEAR, life=[*many("A"), *IN], want=SEEN, strength="strong", explain="все операции", why="серия после одного поступления, раньше таких не было", **F4)
case("F4-P3", kind=P, title="получателю платят шестеро, и все суммами чуть ниже того же порога", ops=NEAR, life=[*many("A"), *IN, *[(60 + 40 * k + j, f"c{k}", "Q", 96 + .5 * k + j) for k in range(6) for j in range(2)]], want=SEEN, explain="все операции", why="такие плательщики не показывают обычную торговлю", limit="Одинаковая цена товара выглядит похоже.", **F4)
case("F4-B1", kind=N, title="другие покупатели появились только после серии", ops=NEAR, life=[*many("A"), *IN, *buyers(7, 450)], want=["ordinary"], explain="popular_receiver", moment=SEEN, why="на момент серии популярность не была видна", **F4)
