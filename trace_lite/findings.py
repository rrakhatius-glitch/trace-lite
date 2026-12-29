"""Находка: один сработавший признак, его операции и роль каждого счёта."""
from dataclasses import dataclass, field

# Роль -> (подпись, доля веса признака, которая переходит на риск СЧЁТА).
# 0 означает: операция требует проверки, но сам счёт из-за чужих действий риска не получает.
ROLES = {
    "ring": ("участник кольца", 1.0),
    "transit": ("посредник", 1.0),
    "collector": ("счёт-сборщик", 1.0),
    "merge": ("точка слияния потоков", 1.0),
    "initiator": ("инициатор операций", 1.0),
    "chain_end": ("конец цепочки", .85),
    "struct_receiver": ("получатель серии под порогом", .85),
    "sweep_destination": ("получатель собранных средств", .80),
    "recipient": ("получатель", 0.0),
    "chain_origin": ("исходный отправитель", 0.0),
    "contributor": ("отправитель на счёт-сборщик", 0.0),
}
POSSIBLE_VICTIM = {"chain_origin", "contributor"}

GROUP = {"chain": "flow", "sweep": "flow", "ret": "flow", "night": "behaviour", "day": "behaviour",
         "struct": "behaviour", "amount": "amount", "rare": "amount"}
TITLES = {"chain": "Транзитная цепочка", "sweep": "Сбор и вывод", "ret": "Возврат к источнику",
          "night": "Ночная серия", "day": "Дневная серия", "struct": "Дробление под порог",
          "amount": "Нетипичная сумма", "rare": "Крупная сумма без истории"}


@dataclass(frozen=True)
class Finding:
    rule: str
    weights: dict          # индекс операции -> сила сигнала 0..1 (вес × выраженность)
    roles: dict            # счёт -> роль
    facts: dict = field(default_factory=dict)
    paths: tuple = ()      # маршруты: кортежи индексов операций

    @property
    def group(self):
        return GROUP[self.rule]
