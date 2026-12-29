"""Сквозной вымышленный файл STEP-4. Намеренно неидеальный: чужие деньги на пути, прошлые платежи, магазин, дубль, запись без секунд, обрыв цепочки.
Автор файла и автор программы один: это проверка связности, а не независимая проверка."""
import random

from m10_cases import B, hist

COLLECT = [(B + 2, "p1", "K", 61), (B + 5, "p2", "K", 48), (B + 9, "p3", "K", 75), (B + 14, "p4", "K", 52), (B + 22, "p5", "K", 39), (B + 25, "K", "Z1", 140), (B + 27, "K", "Z2", 95)]      # ушло 85 %, двумя платежами
RING = [(B + 60, "S", "M1", 420), (B + 62, "side", "M1", 90), (B + 63, "M1", "M2", 411), (B + 70, "M2", "S", 398)]                                                                        # к посреднику пришли и чужие деньги
RENT = [(B + 100 - 24 * 7 * k, "W", "HOME", 180) for k in range(4)] + [(B + 98, "JOB", "W", 185)]                                                                                         # похоже на пересылку, но аренда регулярна
BROKEN = [(B + 120, "Q1", "Q2", 260)]                                                                                                                                                     # цепочка обрывается


def rows():
    g = random.Random(41); people = [f"u{k}" for k in range(9)]
    noise = [(round(g.uniform(9, 640), 2), a, g.choice(["SHOP", "TAXI", "CAFE", g.choice(people)]), g.randrange(3, 32)) for a in people for _ in range(11)]; noise = [r for r in noise if r[1] != r[2]]
    return [*noise, *hist("K", 5), *hist("S"), *hist("M1", 4), *hist("W"), (50, "p1", "K", 20), (90, "p1", "K", 25), *COLLECT, *RING, *RENT, *BROKEN, (B + 130, "u1", "SHOP", 12), (B + 130, "u1", "SHOP", 12)]
