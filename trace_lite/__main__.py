"""python -m trace_lite data/transactions.csv -o results_stage5.csv (баллы этапа 5)"""
import argparse
import sys
from pathlib import Path

from .engine import analyze_file
from .export import OFFICIAL, write_results
from .io import DataError


def main(argv=None):
    p = argparse.ArgumentParser(prog="trace_lite", description="Рассчитать риск операций по правилам этапа 5")
    p.add_argument("csv")
    p.add_argument("-o", "--output", required=True, help="новый файл; существующие не перезаписываются")
    a = p.parse_args(argv)
    out = Path(a.output)
    if out.resolve() == OFFICIAL or out.exists():
        print(f"Ошибка: {a.output} — официальный или уже существующий файл, запись отменена. Укажите новое имя.", file=sys.stderr)
        return 1
    try:
        r = analyze_file(a.csv)
        write_results(r, out)
    except (DataError, OSError) as e:
        print("Ошибка:", *getattr(e, "problems", [e]), sep="\n  ", file=sys.stderr)
        return 1
    c = r.transactions.risk_level.value_counts()
    print(f"{a.output}: операций {len(r.transactions)}, высокий {c.get('высокий', 0)}, "
          f"средний {c.get('средний', 0)}, низкий {c.get('низкий', 0)}; SHA-256 входа {r.sha256[:12]}")
    for w in r.warnings:
        print("Предупреждение:", w)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
