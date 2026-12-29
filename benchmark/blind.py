"""Слепая проверка: автор сценариев отдаёт только файлы и печать, разметку открывает после того, как ответы записаны. Формат — benchmark/blind/README.md."""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from . import judge
from .kit import sha

KINDS = {"П", "О", "Н"}


def _dump(x) -> bytes: return (json.dumps(x, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _new(path: Path, body: bytes):
    with open(path, "xb") as f: f.write(body)


def _labels(raw: bytes) -> dict:
    x = json.loads(raw); assert isinstance(x.get("author"), str) and isinstance(x.get("wrote_the_rules"), bool), "нужны author и wrote_the_rules (true или false)"
    for c in x["cases"]:
        if c["kind"] not in KINDS or not c.get("title") or not c.get("why"): raise ValueError(f"{c.get('id')}: нужны kind (П, О или Н), title и why")
        c.setdefault("pattern", []); c.setdefault("codes", []); c.setdefault("reasons", [])
    return x


def seal(work: Path, box: Path) -> dict:
    """Делает автор у себя: пакет без разметки и печать. Случайная соль не даёт подобрать короткую разметку по хэшу."""
    raw = (work / "labels.json").read_bytes(); x = json.loads(raw)
    if "salt" not in x: x["salt"] = secrets.token_hex(16); raw = _dump(x); (work / "labels.json").write_bytes(raw)
    ids = sorted(c["id"] for c in _labels(raw)["cases"]); files = sorted(f.stem for f in work.glob("*.csv"))
    if ids != files or len(ids) != len(set(ids)): raise ValueError(f"разметка и файлы не совпадают: {sorted(set(ids) ^ set(files))}")
    for c in _labels(raw)["cases"]:
        lines = (work / f"{c['id']}.csv").read_text(encoding="utf-8")
        if lost := [i for i in c["pattern"] if i not in lines]: raise ValueError(f"{c['id']}: в файле нет операций {lost[:5]}")
    box.mkdir(parents=True); made = dict(labels_sha256=sha(raw), files={f"{n}.csv": sha((work / f"{n}.csv").read_bytes()) for n in ids})
    for n in ids: _new(box / f"{n}.csv", (work / f"{n}.csv").read_bytes())
    _new(box / "SEAL.json", _dump(made)); return made


def _checked(box: Path) -> dict:
    s = json.loads((box / "SEAL.json").read_text(encoding="utf-8")); now = {f.name: sha(f.read_bytes()) for f in sorted(box.glob("*.csv"))}
    if now != s["files"]: raise ValueError(f"файл пакета изменён, добавлен или потерян: {sorted(k for k in now.keys() | s['files'].keys() if now.get(k) != s['files'].get(k))}")
    return s


def answer(box: Path) -> Path:
    from .engines import answer as ask
    if any("label" in f.name.lower() for f in box.iterdir()): raise ValueError("в пакете лежит разметка: проверка уже не слепая, прогон остановлен")
    _checked(box); target = box / "answers.json"
    if target.exists(): raise FileExistsError(target)
    made = {f.stem: ask(f.read_bytes()) for f in sorted(box.glob("*.csv"))}; _new(target, _dump(made)); _new(box / "ANSWERS.sha256", (sha(target.read_bytes()) + "\n").encode()); return target


def open_(box: Path, labels: Path) -> dict:
    target = box / "answers.json"
    if not target.exists(): raise ValueError("ответы ещё не записаны: разметку открывать рано")
    s = _checked(box); raw = labels.read_bytes()
    if sha(target.read_bytes()) != (box / "ANSWERS.sha256").read_text().strip(): raise ValueError("ответы изменены после записи")
    if sha(raw) != s["labels_sha256"]: raise ValueError("это не та разметка, что была запечатана")
    x, a = _labels(raw), json.loads(target.read_text(encoding="utf-8"))
    return dict(author=x["author"], independent=not x["wrote_the_rules"], cases=[judge.one(c, a[c["id"]]) for c in x["cases"]])
