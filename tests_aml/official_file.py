"""Официальный файл для тестов trace_aml, только чтение."""
import csv
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def official_bytes() -> bytes:
    return (ROOT / "data/transactions.csv").read_bytes()


def official_rows() -> list[dict]:
    return list(csv.DictReader(io.StringIO(official_bytes().decode("utf-8-sig"))))
