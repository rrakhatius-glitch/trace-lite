"""Все пороги и веса в одном месте. Значения утверждены на Stage 4 (research/baseline_manifest.json)."""
from dataclasses import dataclass, field
from types import MappingProxyType

MEDIUM, HIGH = 40, 70  # официальные границы уровней


def level(score: float) -> str:
    return "высокий" if score >= HIGH else "средний" if score >= MEDIUM else "низкий"


def _weights():
    return MappingProxyType(dict(
        amount=.55, rare=.45, night=.80, day=.35, struct=.80,
        chain2=.55, chain3=.80, chain4=.85, sweep=.80, ret=.88, new=.10))


@dataclass(frozen=True)
class Config:
    weights: MappingProxyType = field(default_factory=_weights)
    # F1 нетипичная сумма
    amount_ratio: float = 3.0          # во сколько раз выше медианы, чтобы сигнал начался
    amount_quantile: float = .90       # и сумма не ниже этого квантиля файла
    min_history: int = 3               # других операций отправителя
    rare_share_of_p99: float = .8      # крупная сумма для счёта без истории
    rare_over_median: float = 10.0     # и во столько раз выше медианы файла
    # F2 серия
    burst_count: int = 4
    burst_minutes: int = 60
    burst_quantile: float = .75
    night_end_hour: int = 6
    # F3 транзит
    retention: float = .90
    transit_hours: float = 6
    # F4 сбор и вывод
    sweep_senders: int = 5
    sweep_hours: float = 48
    # F5 дробление под порог
    round_thresholds: tuple = (50_000, 100_000, 200_000, 500_000, 1_000_000)
    near_share: float = .95
    struct_count: int = 3
    struct_hours: float = 24
    # F6 возврат к источнику
    ring_retention: float = .85
    ring_hours: float = 72
    ring_max_accounts: int = 5
    ring_quantile: float = .75
    new_account_days: int = 31


DEFAULT = Config()
