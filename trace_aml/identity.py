"""Хэши и идентификаторы. Одинаковый вход, код и параметры дают одинаковые dataset_id и run_id."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

PACKAGE = Path(__file__).parent
SHARED = ("contracts.py", "identity.py", "parsing.py")


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_json(value: Any) -> str:
    """JSON для хэширования: ключи отсортированы, пробелов нет, NaN запрещён."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def hash_json(value: Any) -> str:
    return sha256(canonical_json(value).encode("utf-8"))


def dataset_id(raw_sha256: str) -> str:
    return "ds_" + raw_sha256[:16]


@lru_cache(None)
def code_hash(*files: str) -> str:
    """Хэш текста модулей. Переносы строк приводятся к LF: копия на другой системе даёт тот же хэш."""
    parts = [(f, sha256((PACKAGE / f).read_bytes().replace(b"\r\n", b"\n"))) for f in sorted({*files, *SHARED})]
    return hash_json(parts)


def run_id(dataset: str, module_id: str, module_version: str, params: dict, code: str,
           time_slice: str = "retro", cut_ts: str | None = None) -> str:
    """MASTER, раздел 6.5. Время запуска в хэш не входит."""
    parts = [dataset, module_id, module_version, hash_json(params), time_slice, cut_ts or "null", code]
    return "run_" + sha256("|".join(parts).encode("utf-8"))[:16]
