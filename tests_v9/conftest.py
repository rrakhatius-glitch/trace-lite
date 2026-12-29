"""Синтетика для редакции 9. Официальный файл только читается."""
import csv
import io
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data" / "transactions.csv"
COLUMNS = ["transaction_id", "timestamp", "sender_account", "receiver_account", "amount", "channel", "city", "sender_account_age_days"]


def read(path):
    return list(csv.DictReader(open(path, encoding="utf-8-sig")))


def to_bytes(rows, columns=COLUMNS):
    out = io.StringIO(newline=""); w = csv.DictWriter(out, columns, lineterminator="\n"); w.writeheader(); w.writerows(rows)
    return out.getvalue().encode("utf-8")


def other_file():
    """Другой набор с теми же номерами счетов и операций, но с другими суммами, порядком и получателями."""
    rows = read(OFFICIAL)[:400]; acc = [r["receiver_account"] for r in rows]
    out = [dict(r, receiver_account=acc[(k + 7) % 400] if acc[(k + 7) % 400] != r["sender_account"] else acc[(k + 8) % 400], amount=str(1000 + (k * 137) % 90000)) for k, r in enumerate(rows)]
    for k, (s, r) in enumerate((("ACC0208", "ACC0047"), ("ACC0047", "ACC0188"), ("ACC0188", "ACC0208"))):        # своё кольцо на тех же счетах, что в официальном файле
        out[-3 + k] |= dict(sender_account=s, receiver_account=r, amount=str(500000 - 5000 * k), timestamp=f"2026-11-20 1{k}:00:00", sender_account_age_days="400")
    return to_bytes(out)


@pytest.fixture(scope="session")
def official():
    from trace_v9 import analyze_file
    return analyze_file(OFFICIAL)
