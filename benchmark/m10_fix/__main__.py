"""python -m benchmark.m10_fix write | run ИМЯ — запереть сценарии; прогнать их и записать results/ИМЯ.json (прежний файл не перезаписывается).

Три оценки считаются отдельно: обнаружение, сила, объяснение. Точность и полнота не считаются: независимой разметки нет."""
import json
import sys
from pathlib import Path

from benchmark import kit

HOME, NAME = Path(__file__).resolve().parent, "LOCK.json"
RANK = {"strong": 0, "flag": 1, "ordinary": 2, "refused": 3}
dump = lambda x: (json.dumps(x, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def hashes() -> dict:
    text = lambda f: kit.sha(f.read_bytes().replace(b"\r\n", b"\n"))
    return {"labels.json": kit.sha((HOME / "labels.json").read_bytes()), "author.py": text(HOME / "author.py"), "__main__.py": text(HOME / "__main__.py"), **{f"input/{f.name}": kit.sha(f.read_bytes()) for f in sorted((HOME / "input").glob("*.csv"))}}


def problems() -> list[str]:
    was, now = json.loads((HOME / NAME).read_text(encoding="utf-8")), hashes()
    return sorted(k for k in was.keys() | now.keys() if was.get(k) != now.get(k))


def write():
    from .author import MINE
    if (HOME / NAME).exists(): raise SystemExit("замок уже стоит: сценарии не перезаписываются")
    (HOME / "input").mkdir(exist_ok=True); labels = []
    for c in MINE:
        raw, x = kit.render(c); (HOME / "input" / f"{c['id']}.csv").write_bytes(raw); labels.append(x)
    (HOME / "labels.json").write_bytes(dump(labels)); (HOME / NAME).write_bytes(dump(hashes()))
    print(f"Сценариев: {len(labels)}. Хэш замка: {kit.sha((HOME / NAME).read_bytes())}")


def answer(raw: bytes) -> dict:
    from trace_aml import analyze_bytes
    s = analyze_bytes(raw, "input.csv").scenarios
    row = lambda f: dict(code=f.code, verdict=f.verdict, steps=sorted(x["txn_id"] for x in f.steps if x["role"] != "начало истории"), ordinary=sorted(o["code"] for o in f.ordinary), facts=sorted(x["code"] for x in f.facts if x["counted"]),
                         text=[f.verdict_reason, *f.refusals, *(x["text"] for x in f.facts), *(o["text"] for o in f.ordinary), *f.limitations])
    order = lambda x: (x["code"], x["steps"], x["verdict"])
    return dict(retro=sorted(map(row, s.findings), key=order), moment=sorted(map(row, s.moment), key=order))


def judge(x: dict, a: dict) -> dict:
    """Обнаружение — исход лучшей находки нужного сценария на операциях истории. Сила и объяснение судятся отдельно и на обнаружение не влияют."""
    mine = set(x["pattern"]); near = lambda rows: [f for f in rows if f["code"] in x["codes"] and mine & set(f["steps"])]
    best = lambda rows: min(near(rows), key=lambda f: (RANK[f["verdict"]], -len(mine & set(f["steps"]))), default=None)
    f, m = best(a["retro"]), best(a["moment"]); got, then = (g["verdict"] if g else "silent" for g in (f, m)); need = x["explain"]
    if need is None or f is None: said = None if need is None else False
    elif need == "все операции": said = mine == set(f["steps"])
    else: said = need in f["ordinary"] or any(need in t for t in f["text"])
    power = None if x["strength"] is None else got == "strong" if x["strength"] == "strong" else got != "strong"
    return dict(id=x["id"], fix=x["fix"], kind=x["kind"], got=got, moment=then, detect=got in x["want"], detect_moment=None if x["moment"] is None else then in x["moment"], strength=power, explained=said, facts=f["facts"] if f else [],
                other=sorted({f"{g['code']} {g['verdict']}" for g in a["retro"] if g["code"] not in x["codes"] and g["verdict"] in ("strong", "flag") and mine & set(g["steps"])}))


def run(name: str):
    if bad := problems(): raise SystemExit("замок нарушен: " + ", ".join(bad))
    out = HOME / "results" / f"{name}.json"; out.parent.mkdir(exist_ok=True); labels = json.loads((HOME / "labels.json").read_text(encoding="utf-8"))
    rows = [judge(x, answer((HOME / "input" / f"{x['id']}.csv").read_bytes())) for x in labels]
    with open(out, "xb") as f: f.write(dump(rows))
    for r in rows: print(r["id"], r["kind"], f"{r['got']}/{r['moment']}", "обнаружение", r["detect"], r["detect_moment"], "| сила", r["strength"], "| объяснение", r["explained"], r["facts"], r["other"])
    for k, name in (("detect", "обнаружение"), ("detect_moment", "обнаружение на момент"), ("strength", "сила"), ("explained", "объяснение")): v = [r[k] for r in rows if r[k] is not None]; print(f"{name}: {sum(v)} из {len(v)}")


if __name__ == "__main__":
    if sys.argv[1:] == ["write"]: write()
    elif len(sys.argv) == 3 and sys.argv[1] == "run": run(sys.argv[2])
    else: raise SystemExit(__doc__)
