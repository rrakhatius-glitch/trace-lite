"""Собирает сайт: страница презентации и демо, которое целиком работает в браузере. python site/build.py [папка]"""
import json, re, shutil, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
import networkx                                              # чистый Python: в браузер едет та же версия, что и здесь
from trace_aml.web.server import Desk

out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "_site"); demo = out / "demo"; api = demo / "api"
if out.exists(): shutil.rmtree(out)
shutil.copytree(ROOT / "trace_aml/web/static", demo); [shutil.copy(p, demo) for p in (ROOT / "site/demo").iterdir()]
page = (demo / "index.html").read_text(encoding="utf-8"); mark = '<script type="module" src="app.js"></script>'; assert mark in page
(demo / "index.html").write_text(page.replace(mark, '<script src="engine.js"></script>\n' + mark), encoding="utf-8", newline="\n")

skip = {"app.py", "page_stories.py", "screen_stories.py"}
with zipfile.ZipFile(demo / "app.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for name in ("trace_aml", "trace_v9"):
        for p in sorted((ROOT / name).rglob("*.py")):
            if p.name not in skip: z.write(p, p.relative_to(ROOT))
    z.write(ROOT / "data/transactions.csv", "data/transactions.csv"); nx = Path(networkx.__file__).parent
    for p in sorted(nx.rglob("*.py")):
        if "tests" not in p.parts: z.write(p, Path("networkx") / p.relative_to(nx))

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    raw = (ROOT / "data/transactions.csv").read_bytes(); desk = Desk(raw, "transactions.csv", Path(tmp)); w = desk.ws
    def keep(path, q=None): f = api / (path + ("~2" if q else "") + ".json"); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(desk.get(path.split("/"), q or {}), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for p in ("state", "overview", "transactions", "accounts", "network", "flows", "typologies", "behaviour", "cases", "cases/journal"): keep(p)
    for i in w.tx: keep("transactions/" + i)
    for a in w.acc: keep("accounts/" + a); keep("network/" + a); keep("network/" + a, {"depth": "2"})
    for f in desk.get(["flows"], {})["rows"]: keep("flows/" + f["id"])
    for f in desk.get(["typologies"], {})["findings"]: keep("findings/" + f["id"])
    from trace_aml.web.workspace import num
    (api / "ids.json").write_text(json.dumps([[a, "account", num(w.acc[a]["risk"])] for a in w.acc] + [[i, "transaction", num(w.tx[i]["retro"])] for i in w.tx]), encoding="utf-8")
    (api / "results.csv").write_bytes(next(b for n, b in w.scoring.files.items() if Path(n).name == "results.csv")); w.close() if hasattr(w, "close") else None
VIDEO = "TotMor3bQVE"; shots = ROOT / "presentation/shots"; static = ROOT / "trace_aml/web/static"
train = re.sub(r'href="[^"]*"', "", (shots / "story.svg.html").read_text(encoding="utf-8"))
(out / "index.html").write_text((ROOT / "site/index.html").read_text(encoding="utf-8").replace("@@TRAIN@@", train).replace("@@VIDEO@@", VIDEO), encoding="utf-8", newline="\n")
(out / "img").mkdir(); [shutil.copy(p, out) for p in (ROOT / "presentation/TRACE_Lite.pdf", static / "icon.svg", static / "type.css")]; shutil.copytree(static / "fonts", out / "fonts")
from PIL import Image
for n in ("overview", "case", "flow", "near-graph"): im = Image.open(shots / f"{n}.jpg"); im.thumbnail((1680, 1680)); im.save(out / f"img/{n}.jpg", quality=84, progressive=True)
(out / ".nojekyll").touch(); files = [p for p in out.rglob("*") if p.is_file()]; print(len(files), "файлов,", round(sum(p.stat().st_size for p in files) / 1e6, 1), "МБ; app.zip", round((demo / "app.zip").stat().st_size / 1e6, 1), "МБ")
