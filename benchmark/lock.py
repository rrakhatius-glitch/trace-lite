"""Замок: входные файлы, разметка и правила подсчёта получают SHA-256 до первого прогона. Перезаписать замок нельзя."""
from __future__ import annotations

import json
from pathlib import Path

from .kit import sha

NAME = "LOCK.json"
RULES = ("judge.py", "engines.py", "signs.py", "kit.py", "author.py", "study71.py")


def _text(f: Path) -> str: return sha(f.read_bytes().replace(b"\r\n", b"\n"))


def current(home: Path) -> dict:
    return {"labels.json": sha((home / "labels.json").read_bytes()), **{f"input/{f.name}": sha(f.read_bytes()) for f in sorted((home / "input").glob("*.csv"))}, **{n: _text(home / n) for n in RULES}}


def write(home: Path) -> dict:
    made = current(home)
    with open(home / NAME, "x", encoding="utf-8", newline="\n") as f: json.dump(made, f, ensure_ascii=False, indent=1)
    return made


def problems(home: Path) -> list[str]:
    was = json.loads((home / NAME).read_text(encoding="utf-8")); now = current(home)
    return [f"{k}: {'нет файла' if k not in now else 'лишний файл' if k not in was else 'изменён'}" for k in sorted(was.keys() | now.keys()) if was.get(k) != now.get(k)]
