"""Связывает экраны с классом Desk: те же адреса и ответы, что у trace_aml.web.server, но без сети."""
import decimal, json, os, re, shutil, sys, types
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, "/app")
for name in ("plotly", "plotly.graph_objects"): sys.modules[name] = types.ModuleType(name)   # рисование старого экрана здесь не нужно
sys.modules["plotly"].graph_objects = sys.modules["plotly.graph_objects"]
def _link(a, b):                                             # в памяти браузера жёстких ссылок нет: копия с тем же отказом, если имя занято
    if os.path.exists(b): raise FileExistsError(b)
    shutil.copyfile(a, b)


if not hasattr(os, "link"): os.link = _link
_context = decimal.Context                                   # в 32-битном WebAssembly границы показателя степени уже; денег это не касается
decimal.Context = lambda *a, Emin=None, Emax=None, **k: _context(*a, **k, **({} if Emin is None else dict(Emin=max(Emin, decimal.MIN_EMIN))), **({} if Emax is None else dict(Emax=min(Emax, decimal.MAX_EMAX))))
from trace_aml.case_log import CaseError
from trace_aml.web.server import Desk, LIMIT
from trace_aml.web.workspace import NotFound
decimal.Context = _context

desk = Desk(Path("/app/data/transactions.csv").read_bytes(), "transactions.csv", Path("/cases"))


def _json(x, code=200): return code, "application/json; charset=utf-8", json.dumps(x, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _work(method, url, body, name):
    u = urlsplit(url); parts = [unquote(p) for p in u.path.split("/") if p][1:]
    if method == "GET":
        if len(parts) == 4 and parts[0] == "cases" and parts[2] == "report" and (m := re.fullmatch(r"(\d+)\.(pdf|json)", parts[3])): return 200, "application/pdf" if m[2] == "pdf" else "application/json", desk.ws.report_file(parts[1], int(m[1]), m[2])
        if parts == ["results.csv"]: return 200, "text/csv", next(b for n, b in desk.ws.scoring.files.items() if Path(n).name == "results.csv")
        return _json(desk.get(parts, {k: v[0] for k, v in parse_qs(u.query).items()}))
    if parts == ["file"]:
        if len(body) > LIMIT: return _json(dict(error=f"Файл больше {LIMIT // 1_000_000} МБ."), 413)
        desk.load(body, re.sub(r"[^\w. -]", "_", name or "файл.csv")[:80]); return _json(desk.get(["state"], {}))
    return _json(desk.post(parts, json.loads(body or b"{}")))


def call(method, url, body, name):
    try: return _work(method, url, bytes(body.to_py()) if hasattr(body, "to_py") else body or b"", name)
    except NotFound as e: return _json(dict(error=str(e)), 404)
    except (CaseError, ValueError) as e: return _json(dict(error=str(e)), 400)
    except KeyError as e: return _json(dict(error=f"В запросе нет поля {e}."), 400)
    except Exception as e: return _json(dict(error=f"Внутренняя ошибка: {e.__class__.__name__}. Данные не изменены."), 500)
