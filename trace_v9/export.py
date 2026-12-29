"""Экспорт редакции 9. Записать официальный results.csv этот модуль отказывается."""
import csv
import io
import os
import uuid
from pathlib import Path

OFFICIAL = Path(__file__).resolve().parents[1] / "results.csv"
_place = os.rename if os.name == "nt" else os.link                      # обе операции атомарны и отказывают, если имя занято


def candidate_csv(result, column="retro") -> bytes:
    """Ровно transaction_id,risk_score; число то же, что на экране до округления показа."""
    t = result.transactions
    if t.transaction_id.duplicated().any() or t[column].isna().any() or not t[column].between(0, 100).all() or len(t) != result.data.n:
        raise ValueError("Результат не прошёл проверку перед экспортом")
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\n"); w.writerow(["transaction_id", "risk_score"])
    w.writerows((a, repr(float(b))) for a, b in zip(t.transaction_id, t[column]))
    return out.getvalue().encode("utf-8")


def write(result, path, column="retro"):
    path = Path(path).resolve()
    if path == OFFICIAL.resolve():
        raise PermissionError("Официальный results.csv не заменяется без отдельного подтверждения")
    if path.exists():
        raise FileExistsError(f"{path} уже существует, запись отменена. Укажите новое имя.")
    data = candidate_csv(result, column)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{uuid.uuid4().hex}.tmp")
    f = open(tmp, "xb")                                                   # вне try: чужой файл с таким именем не удалить
    try:
        with f:
            f.write(data)
        _place(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path
