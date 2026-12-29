"""python -m benchmark write | run | shuffle | seal ПАПКА_АВТОРА ПАКЕТ | answer ПАКЕТ | open ПАКЕТ labels.json"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HOME = Path(__file__).resolve().parent


def dump(x) -> bytes: return (json.dumps(x, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def write():
    """Записать каталог и замок. Второй раз не сработает: ожидания после прогона не меняются."""
    from . import author, kit, lock, signs, study71
    if (HOME / lock.NAME).exists(): raise SystemExit("замок уже стоит: каталог не перезаписывается")
    labels, wrong = [], []; (HOME / "input").mkdir(exist_ok=True)
    for c in [*kit.CASES, *study71.cases()]:
        raw, x = kit.render(c); x["signs_measured"] = signs.measure(raw, x["pattern"]) if x["pattern"] else []
        if lost := set(x["signs"]) - set(x["signs_measured"]): wrong.append(f"{c['id']}: в данных нет признаков {sorted(lost)}")
        (HOME / "input" / f"{c['id']}.csv").write_bytes(raw); labels.append(x)
    if wrong: raise SystemExit("\n".join(wrong))
    (HOME / "labels.json").write_bytes(dump(labels)); made = lock.write(HOME); print(f"Сценариев: {len(labels)}. Хэшей в замке: {len(made)}. Хэш замка: {kit.sha((HOME / lock.NAME).read_bytes())}")


def run():
    from . import engines, judge, lock, report
    changed = lock.problems(HOME)
    if any(x.startswith(("input/", "labels.json")) for x in changed): raise SystemExit("замок нарушен: " + "; ".join(changed))
    files = sorted((HOME / "input").glob("*.csv"))
    with ProcessPoolExecutor(3) as pool: answers = dict(zip((f.stem for f in files), pool.map(engines.answer, [f.read_bytes() for f in files], chunksize=8)))               # labels читаются только после того, как получены все ответы
    labels = json.loads((HOME / "labels.json").read_text(encoding="utf-8")); verdicts = [judge.one(x, answers[x["id"]]) for x in labels]
    out = HOME / "results"; out.mkdir(exist_ok=True); (out / "answers.json").write_bytes(dump(answers)); (out / "verdicts.json").write_bytes(dump(verdicts)); (out / "report.md").write_bytes(report.build(labels, verdicts, answers, changed, HOME).encode("utf-8"))
    print(f"Сценариев: {len(verdicts)}. Отчёт: benchmark/results/report.md")


def main(a):
    from . import blind
    if a[:1] == ["write"]: write()
    elif a[:1] == ["run"]: run()
    elif a[:1] == ["shuffle"]:
        from . import shuffle
        (HOME / "results").mkdir(exist_ok=True); (HOME / "results" / "shuffle.json").write_bytes(dump(shuffle.measure((HOME.parent / "data" / "transactions.csv").read_bytes()))); print("Замер записан: benchmark/results/shuffle.json")
    elif a[:1] == ["seal"] and len(a) == 3: blind.seal(Path(a[1]), Path(a[2])); print("Пакет готов. Разметку labels.json оставьте у себя.")
    elif a[:1] == ["answer"] and len(a) == 2: print("Ответы записаны:", blind.answer(Path(a[1])), "Теперь автор может открыть разметку.")
    elif a[:1] == ["open"] and len(a) == 3:
        x = blind.open_(Path(a[1]), Path(a[2])); print(f"Автор: {x['author']}. {'Автор сценариев не писал правила TRACE.' if x['independent'] else 'ВНИМАНИЕ: сценарии писал автор правил, это не независимая проверка.'}")
        for c in x["cases"]: print(f"{c['id']}  {c['kind']}  редакция 9: {c['v9']['outcome']} ({c['v9']['score']})  M10: {c['m10']['outcome']}")
    else: raise SystemExit(__doc__)


if __name__ == "__main__": main(sys.argv[1:])
