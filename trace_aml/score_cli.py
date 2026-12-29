"""python -m trace_aml score файл.csv [--out папка] [--card ID [--slice moment]] [--check папка/run_…]

Код выхода: 0 — баллы рассчитаны и выгрузка разрешена, 1 — файл отклонён, выгрузка остановлена или проверка не сошлась, 2 — ошибка запуска.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .m01_validation import summary, validate
from .scoring import check_folder, score_file
from .v9_cards import card, text

STATUS = {"accepted": "принят", "accepted_with_warnings": "принят с предупреждениями", "rejected": "отклонён", "too_heavy": "принят, но расчёт не начат"}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m trace_aml score", description="Баллы редакции 9 с проверкой входа и паспортом расчёта.")
    parser.add_argument("file", help="CSV с операциями"); parser.add_argument("--out", metavar="папка", help="сохранить results.csv, as_of_time.csv и passport.json")
    parser.add_argument("--card", metavar="ID", help="объяснить балл операции"); parser.add_argument("--slice", choices=("retro", "moment"), default="retro", help="срез карточки: весь файл или на момент операции")
    parser.add_argument("--check", metavar="папка", help="проверить сохранённый запуск и повторить расчёт")
    a = parser.parse_args(argv)
    try:
        if a.check:
            bad = check_folder(a.check, Path(a.file).read_bytes()); print("\n".join(["Проверка не сошлась:"] + [f"  {x}" for x in bad]) if bad else "Всё сходится: файлы, паспорт и повторный расчёт.")
            return 1 if bad else 0
        s = score_file(a.file); p = s.passport
        print(f"Файл: {p['file']['name']}, строк {p['file']['rows']} — {STATUS[p['status']]}\nSHA-256: {p['file']['sha256']}\nrun_id: {s.run_id}   ядро: {p['engine']['name']}, {'утверждённое' if p['engine']['core_is_approved'] else 'ИЗМЕНЕНО'}")
        if p["issues"]["by_code"]: print("\nЗамечания:\n" + "\n".join(f"  {x}" for x in summary(validate(Path(a.file).read_bytes()).issues)) if p["file"]["rows"] else f"\nЗамечания: {', '.join(p['issues']['by_code'])}")
        for cut in (p["results"] or {}).get("slices", {}).values(): print(f"{cut['title']}: " + ", ".join(f"{k} — {n}" for k, n in cut["levels"].items()))
        if s.result is not None and a.card:
            if a.card not in set(s.result.transactions.transaction_id): raise ValueError(f"операции «{a.card}» нет в файле")
            print("\n" + text(card(s.result, a.card, a.slice)))
        if not p["export"]["allowed"]: print(f"\n{p['export']['reason'][0].upper()}{p['export']['reason'][1:]}.")
        if a.out: print(f"\nСохранено: {s.save(a.out)}")
    except (OSError, ValueError, RuntimeError) as e:
        print(f"Не удалось выполнить: {f'файл не читается: {e.strerror}' if isinstance(e, OSError) else e}", file=sys.stderr); return 2
    return 0 if p["export"]["allowed"] else 1
