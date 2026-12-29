"""Ожидания для M12. ЗАПИСАНО ДО КОДА M12 по STEP-6_PLAN.md; хэш файла приведён в STEP-6_REPORT.md.

Числа посчитаны вручную по строкам transactions.csv, без вызова ядра. Файл и код писал один автор: это проверка поведения,
а не подтверждение методики. Суммы — в тиынах."""

# --- один маршрут, несколько результатов: T000367 -> T000380, счёт ACC0144
# До входа 250 000 ₸ на счёт пришло 14 500 + 3 000 = 17 500 ₸, ушло 7 310 + 10 000 + 4 000 = 21 310 ₸ — это наименьший остаток на начало.
# Перед выходом на счёте 21 310 + 17 500 − 21 310 + 250 000 = 267 500 ₸.
LINK = ("T000367", "T000380")
LINK_VALUES = dict(
    bounds=(0, 24_750_000),                          # остаток неизвестен: обязательного объёма нет
    fifo=24_750_000 - 1_750_000,                     # сначала уходят прежние 17 500 ₸
    lifo=24_750_000,                                 # сначала уходит последнее поступление
    pro_rata=24_750_000 * 25_000_000 // 26_750_000)  # 231 308,41 ₸

# --- второе кольцо: одна четвёрка операций, доля возврата при полном смешивании зависит от среза
RING = ("T000755", "T000758", "T000762", "T000768")
RING_SHARE = {"as_of": .325039, "retro": .301595}
RING_UPPER = 20_770_000 / 21_400_000                 # вернулось не больше последнего звена
RING_CUT = "2026-11-24 19:37:14"
NOT_COMPUTED = ("fifo", "lifo")                      # для возврата M09 их не считает: записей быть не должно

# --- отклонение суммы T000380 от трёх прежних расходов 7 310, 10 000 и 4 000 ₸: (5,3936 − 3,8639) / (0,1361 · 1,4826)
Z_OPERATION, Z_HISTORY, Z_VALUE = "T000380", ("T000095", "T000174", "T000206"), 7.58

# --- техническая проверка: результаты обязательных проверок -> статус
STATUS = [
    (("pass", "pass", "pass"), "verified"), (("pass", "not_applicable", "pass"), "verified"), (("pass", "fail", "pass"), "rejected"), (("fail", "not_possible", "pass"), "rejected"),
    (("pass", "not_possible", "pass"), "pending"), (("not_possible",) * 3, "pending"), ((), "pending"), (("not_applicable",) * 3, "pending"), (("pass", None, "pass"), "pending")]       # None — обязательной проверки нет
ALLOWED = {("pending", "pending"), ("pending", "verified"), ("pending", "rejected"), ("verified", "verified"), ("verified", "rejected")}
STATES = ("pending", "verified", "rejected")

# --- роль факта: (вид, состояние) -> роль
ROLES = {("fact", "yes"): "supports", ("fact", "no"): "context", ("fact", "unknown"): "unknown",
         ("context", "yes"): "context", ("context", "no"): "context", ("context", "unknown"): "unknown"}

# --- пересечения: (что известно о двух доказательствах) -> отношение. Семейства разные везде, где не сказано иное
RELATIONS = [
    ("одни операции в STRUCT и FLOW", dict(a="12", b="12"), "same_operations"),
    ("одни операции, одно семейство", dict(a="12", b="12", same_family=True), "same_operations"),
    ("первый набор внутри второго", dict(a="12", b="12345"), "nested"),
    ("одна общая операция", dict(a="12", b="23"), "partial"),
    ("разные операции, общая история", dict(a="12", b="34", history_a="789", history_b="89"), "shared_basis"),
    ("разные операции, общий расчёт", dict(a="12", b="34", source=True), "shared_basis"),
    ("шаг одного — история другого", dict(a="12", b="34", history_b="1"), "shared_basis"),
    ("разные операции, одно семейство", dict(a="12", b="34", same_family=True), "no_shared_source"),
    ("ничего общего", dict(a="12", b="34"), "no_shared_source"),
    ("общий только счёт", dict(a="12", b="34", account=True), "no_shared_source"),
    ("состав одного не восстановлен", dict(a="12", b="34", broken=True), "unknown"),
    ("FIFO и LIFO одного маршрута", dict(a="12", b="12", route=True), "same_route"),
    ("один получен из другого", dict(a="12", b="12", derived=True), "derived")]

# --- причины неактуальности: что изменили -> какие коды обязаны появиться
CHANGES = {"dataset": {"dataset_replaced"}, "row": {"dataset_replaced", "input_changed"}, "code": {"algorithm_changed"}, "formula": {"formula_changed"},
           "params": {"params_changed"}, "source": {"source_result_changed"}, "cut": {"slice_changed"}, "environment": {"environment_changed"}, "value": {"value_changed"}}


# --- десять подделок. Запись берётся настоящая, поле подменяется, хэш содержания и ID пересчитываются заново:
# иначе всё ловила бы одна EC-01. link — граница связи as_of, ring — доля возврата as_of
def _operation(d): d["operations"] = {**d["operations"], "step": (*d["operations"]["step"][:-1], "T999999")}
def _amount(d): d["raw"]["amount"] = "250000.01"
def _time(d): d["raw"]["timestamp"] = "2026-11-13 15:25:51"
def _future(d): d["operations"] = {**d["operations"], "history": (*d["operations"].get("history", ()), "T000987")}
def _value(d): d["value"] = .5
def _params(d): d["params_hash"] = "0" * 64
def _formula(d): d["formula_id"] = "F-FR-99"
def _lower(d): d["lower"], d["uncertainty"] = d["upper"], ()
def _origin(d): d["origin_key"] = "f" * 16
def _slice(d, other): d["sources"] = other["sources"]


FORGERIES = [
    ("несуществующая операция", "link", _operation, "V-01"),
    ("сумма изменена на 1 тиын", "row", _amount, "V-02"),
    ("время сдвинуто на секунду", "row", _time, "V-02"),
    ("в срез «на момент» добавлена будущая операция", "link", _future, "V-04"),
    ("изменено само число", "ring", _value, "V-03б"),
    ("настройки изменены, хэш метода прежний", "link", _params, "V-03а"),
    ("несуществующая формула", "link", _formula, "V-05"),
    ("нижняя граница 0 удалена", "link", _lower, "EC-04"),
    ("подменён origin_key", "link", _origin, "EC-05"),
    ("подставлен источник всего файла вместо «на момент»", "ring", _slice, "EC-02")]

QUESTIONS = ("операции", "формула", "версия", "параметры", "повтор", "что было известно", "чего нет", "ограничения", "другие объяснения", "что против", "пересечения", "что изменилось", "почему такой статус", "путь до строк")
