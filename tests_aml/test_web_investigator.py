"""Помощник: отвечает только записями из модулей, модель не видит настоящих номеров, а выдуманное до экрана не доходит."""
import json
import re
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from trace_aml.web.investigator import Investigator
from trace_aml.web.llm import Claude, ModelError
from trace_aml.web.server import make
from trace_aml.web.workspace import Workspace

RAW = (Path(__file__).resolve().parent.parent / "data" / "transactions.csv").read_bytes()


@pytest.fixture(scope="module")
def ws(tmp_path_factory): return Workspace(RAW, "transactions.csv", tmp_path_factory.mktemp("дела"))


class Stub:
    """Поддельный сервер модели: проверяет запрос и отвечает по сценарию. Это не проверка настоящей модели."""
    def __init__(self, *turns):
        self.turns, self.seen, me = list(turns), [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); me.seen.append((dict(self.headers), b)); t = me.turns.pop(0); code, out = t(b) if callable(t) else t
                data = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        self.server = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def client(self): return Claude(dict(ANTHROPIC_API_KEY="test-key", ANTHROPIC_BASE_URL=f"http://127.0.0.1:{self.server.server_port}"), wait=lambda _: None)


def use(name, **args): return 200, dict(stop_reason="tool_use", content=[dict(type="tool_use", id="tu_1", name=name, input=args)], usage=dict(input_tokens=10, output_tokens=5))
def final(claims): return 200, dict(stop_reason="end_turn", content=[dict(type="text", text=json.dumps(dict(claims=claims, enough=True, missing="")))], usage=dict(input_tokens=10, output_tokens=5))


def test_without_key_says_so_and_still_uses_tools(ws):
    a = Investigator(ws, Claude({})); x = a.ask("что известно про acc144?", {})
    assert x["ai"] is False and "без модели" in x["mode"].lower() and x["tools"] and any("ACC0144" in c["text"] for c in x["claims"]) and all(c["kind"] for c in x["claims"])
    y = a.ask("а кому он платил?", {}, x["conversation"]); assert "get_network" in [t["name"] for t in y["tools"]] and any("ACC0144" in c["text"] for c in y["claims"])


def test_typos_and_context(ws):
    a = Investigator(ws, Claude({}))
    assert "get_flows" in [t["name"] for t in a.ask("покажи марщруты", dict(kind="account", id="ACC0144"))["tools"]]
    assert a.ask("закрой дело", {})["refused"] and a.ask("ACC9999 что за счёт", {})["claims"][0]["kind"] == "unknown"


def test_model_gets_aliases_and_answer_is_checked(ws):
    def second(b):
        text = json.dumps(b, ensure_ascii=False); assert "ACC0144" not in text and "T000380" not in text
        rows = json.loads(b["messages"][-1]["content"][0]["content"])["records"]; r = rows[0]
        return final([dict(kind=r["kind"], text=r["text"], refs=[r["id"]]), dict(kind="fact", text="Сумма была 999 111 ₸.", refs=[r["id"]]), dict(kind="fact", text="Владелец счёта — мошенник.", refs=[r["id"]]), dict(kind="fact", text="Без источника.", refs=[])])
    s = Stub(lambda b: use("get_account", account=re.search(r"A\d+", b["messages"][0]["content"])[0]), second)
    x = Investigator(ws, s.client()).ask("Что с ACC0144?", {})
    assert x["ai"] and len(x["claims"]) == 1 and "ACC0144" in x["claims"][0]["text"] and x["rejected"] == 3
    h, b = s.seen[0]; assert h["X-Api-Key"] == "test-key" and b["model"] == "claude-opus-5-6" and "temperature" not in b and "test-key" not in json.dumps(b)
    assert s.seen[1][1]["messages"][:len(b["messages"])] == b["messages"]                                       # история только дополняется


def test_model_failure_is_named(ws):
    bad = 401, dict(error=dict(message="x"))
    x = Investigator(ws, Stub(bad).client()).ask("что с ACC0144", {}); assert x["ai"] is False and "Ключ модели не принят" in x["note"] and x["claims"]
    s = Stub((529, {}), (529, {}), (529, {}))
    with pytest.raises(ModelError): s.client().send("", [], [], {})
    assert len(s.seen) == 3


def test_server_refuses_foreign_pages(tmp_path):
    s = make(RAW, "transactions.csv", tmp_path, 0); threading.Thread(target=s.serve_forever, daemon=True).start(); base = f"http://127.0.0.1:{s.server_port}"
    assert json.load(urllib.request.urlopen(base + "/api/state"))["transactions"] == 1000
    for h, path in ((dict(Origin="http://evil.example"), "/api/state"), (dict(Host="evil.example"), "/api/state"), ({}, "/../server.py"), ({}, "/%2e%2e/server.py")):
        with pytest.raises(urllib.error.HTTPError) as e: urllib.request.urlopen(urllib.request.Request(base + path, headers=h))
        assert e.value.code in (403, 404)
    s.shutdown()
