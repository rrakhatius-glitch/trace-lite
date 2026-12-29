"""Синтетика живёт только здесь и никогда не попадает в data/."""
from pathlib import Path

import pandas as pd
import pytest

from trace_lite import analyze_bytes, analyze_file
from trace_lite.io import COLUMNS

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data" / "transactions.csv"


@pytest.fixture(scope="session")
def official():
    return analyze_file(OFFICIAL)


def to_bytes(rows, columns=COLUMNS):
    return pd.DataFrame(rows, columns=columns).to_csv(index=False).encode()


def background():
    """400 спокойных дневных операций: 80 счетов по 5 мелких переводов в случайно не похожие друг на друга дни."""
    rows = []
    for i in range(400):
        ts = pd.Timestamp("2026-10-01 09:00") + pd.Timedelta(hours=(i * 37) % 700 // 24 * 24 + i % 9, minutes=i % 60)
        rows.append([f"B{i:04d}", str(ts), f"U{i % 80:03d}", f"M{(i * 7) % 23:03d}", 2000 + (i * 137) % 9000, "card", "X", 900])
    return rows


@pytest.fixture
def scenario():
    """scenario([(час от начала, отправитель, получатель, сумма[, возраст])]) -> результат вместе с фоном."""
    def build(rows, start="2026-11-10 12:00"):
        extra = [[f"X{i}", str(pd.Timestamp(start) + pd.Timedelta(hours=r[0])), r[1], r[2], r[3], "mobile", "X",
                  r[4] if len(r) > 4 else 500] for i, r in enumerate(rows)]
        return analyze_bytes(to_bytes(background() + extra))
    return build
