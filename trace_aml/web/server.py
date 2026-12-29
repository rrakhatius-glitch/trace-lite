"""Локальный сервер рабочего места: python -m trace_aml.web. Слушает только этот компьютер, внешних пакетов не требует."""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..case_log import CaseError
from .investigator import Investigator
from .workspace import NotFound, Workspace

ROOT = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parent / "static"
LIMIT = 12_000_000                                   # байт в загружаемом файле
DENSE = 20                                           # операций на счёт: плотнее — поиск кругов может идти минуты
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".woff2": "font/woff2", ".svg": "image/svg+xml"}
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"


class Desk:
    """Один открытый файл и его помощник. Дела разных файлов лежат в одной папке, журнал общий."""

    def __init__(self, raw: bytes, name: str, folder: Path): self.folder, self.lock = folder, threading.RLock(); self.load(raw, name)
    def load(self, raw, name): ws = Workspace(raw, name, self.folder); self.ws, self.helper = ws, Investigator(ws)

    def get(self, path: list[str], q: dict):
        w = self.ws
        match path:
            case ["state"]: return dict(w.state(), assistant=self.helper.status())
            case ["overview"]: return w.overview()
            case ["transactions"]: return w.transactions()
            case ["transactions", i]: return w.transaction(i)
            case ["accounts"]: return w.accounts()
            case ["accounts", a]: return w.account(a)
            case ["network"]: return w.network()
            case ["network", a]: return w.neighbours(a, 2 if q.get("depth") == "2" else 1)
            case ["flows"]: return w.flows()
            case ["flows", i]: return w.flow(i)
            case ["typologies"]: return w.typologies()
            case ["findings", i]: return w.finding(i)
            case ["behaviour"]: return w.behaviour()
            case ["cases"]: return w.cases()
            case ["cases", "journal"]: return w.journal()
            case ["cases", i]: return w.case(i)
            case ["search"]: return w.search(q.get("q", ""))
        raise NotFound("Такой страницы нет.")

    def post(self, path: list[str], b: dict):
        w = self.ws
        match path:
            case ["cases"]: return w.open_case(b["story_id"])
            case ["cases", i, "answer"]: return w.answer(i, b["request_id"], b.get("source", ""), b.get("found"), b.get("balance"), b.get("text"))
            case ["cases", i, "proceed"]: return w.proceed(i)
            case ["cases", i, "finish"]: return w.finish(i, b.get("reason", ""))
            case ["cases", i, "comment"]: return w.comment(i, b.get("text", ""))
            case ["cases", i, "close"]: return w.close_case(i, b.get("outcome", ""), b.get("reason", ""), b.get("seen", -1), b.get("evidence_ids", []))
            case ["cases", i, "reopen"]: return w.reopen(i, b.get("cause", ""), b.get("reason", ""))
            case ["cases", i, "report"]: return w.report(i)
            case ["ask"]: return self.helper.ask(b.get("question", ""), b.get("context") or {}, b.get("conversation"))
        raise NotFound("Такого действия нет.")


class Handler(BaseHTTPRequestHandler):
    desk: Desk; protocol_version = "HTTP/1.1"; server_version = "TRACE"; sys_version = ""

    def log_message(self, *_): pass

    def _send(self, code: int, body: bytes, kind: str, **more):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "X-Content-Type-Options": "nosniff", "Content-Security-Policy": CSP, "Referrer-Policy": "no-referrer", "Cache-Control": "no-store", **more}.items(): self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def _json(self, x, code=200): self._send(code, json.dumps(x, ensure_ascii=False, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8")

    def _local(self) -> bool:
        """Чужая страница в браузере не должна ни читать дела, ни менять их: сверяются имя узла и источник запроса."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]; origin = self.headers.get("Origin")
        return host in ("127.0.0.1", "localhost") and (origin is None or urlsplit(origin).netloc == self.headers.get("Host"))

    def _guard(self, work):
        if not self._local(): return self._json(dict(error="Запрос не с этого компьютера."), 403)
        try: work()
        except NotFound as e: self._json(dict(error=str(e)), 404)
        except (CaseError, ValueError) as e: self._json(dict(error=str(e)), 400)
        except KeyError as e: self._json(dict(error=f"В запросе нет поля {e}."), 400)
        except (BrokenPipeError, ConnectionResetError): pass
        except Exception as e: self._json(dict(error=f"Внутренняя ошибка: {e.__class__.__name__}. Данные не изменены."), 500)

    def do_HEAD(self): self.do_GET()
    def do_GET(self): self._guard(self._get)
    def do_POST(self): self._guard(self._post)

    def _get(self):
        u = urlsplit(self.path); parts = [unquote(p) for p in u.path.split("/") if p]
        if parts[:1] == ["api"]:
            if len(parts) == 5 and parts[1] == "cases" and parts[3] == "report" and (m := re.fullmatch(r"(\d+)\.(pdf|json)", parts[4])):
                with self.desk.lock: body = self.desk.ws.report_file(parts[2], int(m[1]), m[2])
                name = f"{re.sub(r'[^\w-]', '', parts[2])}_v{m[1]}.{m[2]}"; return self._send(200, body, "application/pdf" if m[2] == "pdf" else "application/json", **{"Content-Disposition": f'inline; filename="{name}"'})
            if parts[1:] == ["results.csv"]: return self._send(200, next(b for n, b in self.desk.ws.scoring.files.items() if Path(n).name == "results.csv"), "text/csv; charset=utf-8", **{"Content-Disposition": 'attachment; filename="results.csv"'})
            with self.desk.lock: return self._json(self.desk.get(parts[1:], {k: v[0] for k, v in parse_qs(u.query).items()}))
        path = (STATIC / "/".join(parts or ["index.html"])).resolve()
        if STATIC not in path.parents or not path.is_file(): raise NotFound("Такого файла нет.")
        self._send(200, path.read_bytes(), TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream")

    def _post(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > LIMIT: self.close_connection = True; return self._json(dict(error=f"Файл больше {LIMIT // 1_000_000} МБ."), 413)
        body = self.rfile.read(n); parts = [unquote(p) for p in urlsplit(self.path).path.split("/") if p][1:]
        if parts == ["file"]:
            name = re.sub(r"[^\w. -]", "_", unquote(self.headers.get("X-File-Name") or "файл.csv"))[:80]
            with self.desk.lock: self.desk.load(body, name); return self._json(self.desk.get(["state"], {}))
        if "application/json" not in (self.headers.get("Content-Type") or ""): return self._json(dict(error="Нужен JSON."), 415)
        b = json.loads(body or b"{}")
        if not isinstance(b, dict): raise ValueError("Нужен объект JSON.")
        with self.desk.lock: self._json(self.desk.post(parts, b))


def make(raw: bytes, name: str, folder: Path, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), type("Bound", (Handler,), dict(desk=Desk(raw, name, folder))))


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m trace_aml.web", description="Рабочее место аналитика TRACE Lite")
    p.add_argument("file", nargs="?", default=str(ROOT / "data" / "transactions.csv"), help="CSV с операциями"); p.add_argument("--port", type=int, default=8530); p.add_argument("--cases", default=str(ROOT / "workspace"), help="папка с делами"); p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(argv); path = Path(a.file); print("Считаю баллы, сеть, маршруты и признаки…", flush=True); s = make(path.read_bytes(), path.name, Path(a.cases), a.port); url = f"http://127.0.0.1:{s.server_port}/"
    print(f"TRACE Lite: {url}\nПомощник: {s.RequestHandlerClass.desk.helper.status()['text']}\nОстановить: Ctrl+C", flush=True)
    if not a.no_browser: webbrowser.open(url)
    try: s.serve_forever()
    except KeyboardInterrupt: pass
