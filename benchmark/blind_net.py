"""Слепая проверка сети M08: python -m benchmark.blind_net seal ПАПКА_АВТОРА ПАКЕТ | answer ПАКЕТ | open ПАКЕТ labels.json. Задание автору — benchmark/blind/NETWORK.md."""
from __future__ import annotations

import csv
import io
import json
import secrets
import sys
from collections import Counter
from pathlib import Path

from .blind import _checked, _dump, _new
from .kit import sha

SAY = {"yes", "no", "unknown"}
ASK = {"passes": ("account",), "unrelated_clients": ("account",), "collects": ("account",), "spreads": ("account",), "could_reach": ("start", "end"), "circle": ("accounts",), "one_case": ("first", "second")}
TOPICS = range(1, 8)


def _labels(raw: bytes, files: dict[str, bytes] | None = None) -> dict:
    x = json.loads(raw)
    if not isinstance(x.get("author"), str) or not isinstance(x.get("wrote_the_rules"), bool): raise ValueError("нужны author и wrote_the_rules (true или false)")
    for c in x["cases"]:
        if c.get("topic") not in TOPICS or not c.get("title") or not c.get("why") or not c.get("claims"): raise ValueError(f"{c.get('id')}: нужны topic (1–7), title, why и хотя бы одно утверждение claims")
        rows = list(csv.DictReader(io.StringIO(files[c["id"]].decode("utf-8-sig")))) if files else []
        accounts, ops = {r[k] for r in rows for k in ("sender_account", "receiver_account")}, {r["transaction_id"] for r in rows}
        for q in c["claims"]:
            if q.get("ask") not in ASK or any(k not in q for k in ASK[q["ask"]]): raise ValueError(f"{c['id']}: вопрос {q.get('ask')} не из списка или заполнен не полностью")
            good = type(q.get("expected")) is int and q["expected"] >= 0 if q["ask"] == "circle" else q.get("expected") in SAY
            if not good: raise ValueError(f"{c['id']}: ожидание {q.get('expected')!r} недопустимо")
            names = [v for k in ASK[q["ask"]] for v in (q[k] if isinstance(q[k], list) else [q[k]])]
            if files and (lost := [v for v in names if v not in (ops if q["ask"] == "one_case" else accounts)]): raise ValueError(f"{c['id']}: в файле нет {lost[:5]}")
    return x


def seal(work: Path, box: Path) -> dict:
    files = {f.stem: f.read_bytes() for f in sorted(work.glob("*.csv"))}; raw = (work / "labels.json").read_bytes(); x = json.loads(raw); ids = [c["id"] for c in x["cases"]]
    if sorted(ids) != sorted(files): raise ValueError(f"разметка и файлы не совпадают: {sorted(set(ids) ^ set(files))}")
    _labels(raw, files)
    if "salt" not in x: x["salt"] = secrets.token_hex(16); raw = _dump(x); (work / "labels.json").write_bytes(raw)
    box.mkdir(parents=True); made = dict(labels_sha256=sha(raw), files={f"{n}.csv": sha(b) for n, b in files.items()})
    for n, b in files.items(): _new(box / f"{n}.csv", b)
    _new(box / "SEAL.json", _dump(made)); return made


def ask(raw: bytes) -> dict:
    """Полный ответ M08 до того, как стали известны вопросы автора."""
    from trace_aml.pipeline import analyze_bytes
    r = analyze_bytes(raw, "file.csv")
    if not r.accepted: return dict(accepted=False)
    return dict(accepted=True, network=r.network.data(), schemes={s.story_id: list(s.transaction_ids) for s in r.scenarios.stories.items}, reach={a: [[s.account_id, s.depth, s.level] for s in r.network.reach(a).steps] for a in r.dataset.accounts})


def answer(box: Path) -> Path:
    if any("label" in f.name.lower() for f in box.iterdir()): raise ValueError("в пакете лежит разметка: проверка уже не слепая, прогон остановлен")
    _checked(box); target = box / "network_answers.json"
    if target.exists(): raise FileExistsError(target)
    _new(target, _dump({f.stem: ask(f.read_bytes()) for f in sorted(box.glob("*.csv"))})); _new(box / "NETWORK_ANSWERS.sha256", (sha(target.read_bytes()) + "\n").encode()); return target


def said(q: dict, a: dict):
    """Ответ M08 на вопрос автора. Правила перевода записаны до появления чужих сценариев."""
    if not a["accepted"]: return "unknown"
    net = a["network"]; role = lambda *names: (lambda got: "yes" if "observed" in got else "unknown" if "refused" in got else "no")({x["status"] for x in net["roles"] if x["account_id"] == q["account"] and x["role"] in names})
    kind = q["ask"]
    if kind == "passes": return role("transit", "intermediary")
    if kind in ("unrelated_clients", "collects", "spreads"): return role({"unrelated_clients": "intermediary", "collects": "collector", "spreads": "distributor"}[kind])
    if kind == "could_reach":
        near = [s for s in a["reach"][q["start"]] if s[0] == q["end"]]; return "no" if not near else "yes" if any(s[1] == 1 or s[2].startswith("суммы") for s in near) else "unknown"      # совпало только время
    if kind == "circle": return sum(len(c["episodes"]) for c in net["cycles"] if set(c["accounts"]) == set(q["accounts"]))
    where = {s: n for n, g in enumerate(net["groups"]) for s in g["schemes"]}; find = lambda ops: {where[s] for s, t in a["schemes"].items() if s in where and 2 * len(set(ops) & set(t)) > len(ops)}
    one, two = find(q["first"]), find(q["second"]); return "unknown" if not one or not two else "yes" if one & two else "no"


def open_(box: Path, labels: Path) -> dict:
    target = box / "network_answers.json"
    if not target.exists(): raise ValueError("ответы ещё не записаны: разметку открывать рано")
    s = _checked(box); raw = labels.read_bytes()
    if sha(target.read_bytes()) != (box / "NETWORK_ANSWERS.sha256").read_text().strip(): raise ValueError("ответы изменены после записи")
    if sha(raw) != s["labels_sha256"]: raise ValueError("это не та разметка, что была запечатана")
    x, a = _labels(raw), json.loads(target.read_text(encoding="utf-8")); out = []
    for c in x["cases"]:
        rows = []
        for q in c["claims"]:
            got = said(q, a[c["id"]]); want = q["expected"]
            rows.append(dict(q, said=got, outcome="совпало" if got == want else "отказ от ответа" if got == "unknown" else "вывод без данных" if want == "unknown" else "разошлось"))
        out.append(dict(id=c["id"], topic=c["topic"], title=c["title"], why=c["why"], claims=rows))
    return dict(author=x["author"], independent=not x["wrote_the_rules"], cases=out)


def text(x: dict) -> str:
    out = [f"Автор: {x['author']}. " + ("По словам автора, правил TRACE он не писал." if x["independent"] else "ЭТО НЕ НЕЗАВИСИМАЯ ПРОВЕРКА: сценарии писал автор правил.")]
    for c in x["cases"]: out += [f"{c['id']}  тема {c['topic']}  «{c['title']}»"] + [f"    {q['outcome']}: {q['ask']} {', '.join(str(q[k]) for k in ASK[q['ask']])} — ожидалось {q['expected']}, M08 ответил {q['said']}" for q in c["claims"]]
    n = Counter(q["outcome"] for c in x["cases"] for q in c["claims"]); lost = [t for t in TOPICS if t not in {c["topic"] for c in x["cases"]}]
    return "\n".join(out + ["Всего утверждений: " + ", ".join(f"{k} — {v}" for k, v in sorted(n.items())) + ". Это счёт по этим сценариям, а не точность системы."] + ([f"Темы без сценариев: {', '.join(map(str, lost))}. Пункт нельзя закрыть."] if lost else []))


def main(a):
    if a[:1] == ["seal"] and len(a) == 3: seal(Path(a[1]), Path(a[2])); print("Пакет готов. Разметку labels.json оставьте у себя.")
    elif a[:1] == ["answer"] and len(a) == 2: print("Ответы записаны:", answer(Path(a[1])), "Теперь автор может открыть разметку.")
    elif a[:1] == ["open"] and len(a) == 3: print(text(open_(Path(a[1]), Path(a[2]))))
    else: raise SystemExit(__doc__)


if __name__ == "__main__": main(sys.argv[1:])
