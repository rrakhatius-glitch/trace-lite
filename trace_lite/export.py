"""results.csv строится из того же AnalysisResult, что и интерфейс."""
import os
import uuid
from pathlib import Path

OFFICIAL = Path(__file__).resolve().parents[1] / "results.csv"            # утверждённая редакция 9
_place = os.rename if os.name == "nt" else os.link                      # обе операции атомарны и отказывают, если имя занято


def results_csv(result) -> bytes:
    t = result.transactions[["transaction_id", "risk_score"]]
    if t.transaction_id.duplicated().any() or t.isna().any().any() or not t.risk_score.between(0, 100).all():
        raise ValueError("Результат не прошёл проверку перед экспортом")
    return t.to_csv(index=False, lineterminator="\n", float_format="%.1f").encode("utf-8")


def write_results(result, path="results.csv"):
    path = Path(path)
    if path.resolve() == OFFICIAL:
        raise PermissionError("Официальный results.csv — редакция 9, баллы этапа 5 в него не записываются")
    if path.exists():
        raise FileExistsError(f"{path} уже существует, запись отменена. Укажите новое имя.")
    data = results_csv(result)
    tmp = path.with_name(f"{uuid.uuid4().hex}.tmp")
    f = open(tmp, "xb")                                                   # вне try: чужой файл с таким именем не удалить
    try:
        with f:
            f.write(data)
        _place(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path
