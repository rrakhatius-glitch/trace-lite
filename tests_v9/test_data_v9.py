"""Загрузка, схемы, граф, экспорт, отсутствие смешивания версий и влияния прежнего файла."""
import ast
import csv
import hashlib
import io
import os
import random
import subprocess
import sys
import uuid

import pytest

from conftest import COLUMNS, OFFICIAL, ROOT, other_file, read, to_bytes
from trace_v9 import DataError, analyze_bytes, export, load_bytes, network
from trace_v9.export import candidate_csv, write

OK = dict(zip(COLUMNS, ["T1", "2026-11-01 10:00:00", "A", "B", "1000", "card", "X", "10"]))


def problems(raw):
    with pytest.raises(DataError) as e: load_bytes(raw)
    return " ".join(e.value.problems)


@pytest.mark.parametrize("raw,text", [(b"", "пуст"), (b" \n", "пуст"), (b"\x89PNG\xff", "UTF-8"), (b"a\x00b", "не текстовый"), (b"a,b\n1,2\n", "Нет обязательных колонок"), (",".join(COLUMNS).encode(), "нет операций"),
                                      ((",".join(COLUMNS) + "\nT1,2\n").encode(), "Число значений"), (to_bytes([OK]).replace(b",", b";"), "точка с запятой")])
def test_unreadable(raw, text): assert text in problems(raw)


@pytest.mark.parametrize("change,text", [(dict(amount="-5"), "больше нуля"), (dict(amount="0"), "больше нуля"), (dict(amount="abc"), "не является числом"), (dict(amount="nan"), "не является числом"), (dict(amount="inf"), "не является числом"),
                                         (dict(amount="1.005"), "тиына"), (dict(amount=""), "Пустое"), (dict(timestamp="вчера"), "дата"), (dict(timestamp="2026-11-01T10:00:00Z"), "поясом"), (dict(timestamp=""), "Пустое"),
                                         (dict(sender_account=""), "Пустое"), (dict(receiver_account=" "), "Пустое"), (dict(transaction_id=""), "Пустое"), (dict(transaction_id="T0"), "Повторяется")])
def test_bad_rows_name_the_line(change, text):
    m = problems(to_bytes([dict(OK, transaction_id="T0"), dict(OK, **change)])); assert text in m and "3" in m


def test_soft_problems_warn_and_keep_rows():
    for change, text in ((dict(sender_account_age_days=""), "Возраст"), (dict(sender_account_age_days="-3"), "Возраст"), (dict(city=""), "city"), (dict(receiver_account="A"), "самому себе")):
        d = load_bytes(to_bytes([dict(OK, transaction_id="T0"), dict(OK, **change)])); assert len(d.rows) == 2 and text in " ".join(d.warnings)
    assert analyze_bytes(to_bytes([dict(OK, receiver_account="A")])).transactions.retro[0] == 0


def test_row_order_and_repeat(official):
    rows = read(OFFICIAL); random.Random(4).shuffle(rows); r = analyze_bytes(to_bytes(rows))
    assert r.transactions.transaction_id.tolist() == [x["transaction_id"] for x in rows]
    for c in ("retro", "moment"): assert r.transactions.set_index("transaction_id")[c].to_dict() == official.transactions.set_index("transaction_id")[c].to_dict()


def test_previous_file_does_not_affect_next(official):
    """Наборы с теми же ID и счетами: считаем в чистом процессе и после другого файла."""
    second = analyze_bytes(other_file()); again = analyze_bytes(OFFICIAL.read_bytes())
    assert candidate_csv(again) == candidate_csv(official) and candidate_csv(again, "moment") == candidate_csv(official, "moment") and again.accounts.equals(official.accounts)
    code = "import sys; sys.path[:0]=[r'%s',r'%s']; from conftest import other_file; from trace_v9 import analyze_bytes; from trace_v9.export import candidate_csv; import hashlib; r=analyze_bytes(other_file()); print(hashlib.sha256(candidate_csv(r)+candidate_csv(r,'moment')).hexdigest())" % (ROOT, ROOT / "tests_v9")
    clean = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    assert clean == hashlib.sha256(candidate_csv(second) + candidate_csv(second, "moment")).hexdigest() and len(second.transactions) == 400


# --- версии не смешиваются
def test_no_stage5_imports():
    for p in [ROOT / "app_v9.py", *(ROOT / "trace_v9").glob("*.py")]:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            assert not any(x.split(".")[0] in ("trace_lite", "app") for x in names), p
    out = subprocess.run([sys.executable, "-B", "-c", "import sys, trace_v9; print(any(m.startswith('trace_lite') for m in sys.modules))"], capture_output=True, text=True, cwd=ROOT); assert out.stdout.strip() == "False"
    assert not any("trace_v9" in p.read_text(encoding="utf-8") for p in [ROOT / "app.py", *(ROOT / "trace_lite").glob("*.py")])


def test_official_file_and_stage5_untouched():
    """Официальный файл — утверждённая редакция 9; копия этапа 5 и исходные данные прежние."""
    h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    v9 = "80a5870691b8b260e8f5998a6d43f7f9e561ef5d3079aa57fc16c1616a6962d0"
    assert h(ROOT / "results.csv") == v9
    assert h(ROOT / "releases" / "results_v9_approved.csv") == v9
    assert h(ROOT / "releases" / "results_stage5_backup.csv") == "ff26b4479794e153272ab45f511813816496a78e4a6019fe1d3a9323010f12be"
    assert h(OFFICIAL) == "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"


# --- схемы и граф
def test_schemes(official):
    s = official.schemes; n = s[s.retro >= 40].groupby("rule").operations.agg(lambda x: sorted(map(len, x))).to_dict()
    assert n == dict(transit=[4, 4, 4, 5, 5, 7], ring=[3, 4], collect=[12, 12], series=[5, 5, 5], threshold=[5, 5, 6])
    raw = {x["transaction_id"]: x for x in read(OFFICIAL)}; high = set(official.transactions[official.transactions.retro >= 70].transaction_id)
    assert high <= {i for o in s.operations for i in o}
    for x in s.itertuples():
        send, get = {raw[i]["sender_account"] for i in x.operations}, {raw[i]["receiver_account"] for i in x.operations}; assert set(x.roles) == send | get
        assert list(x.roles) == list(dict.fromkeys(a for i in sorted(x.operations, key=lambda i: (raw[i]["timestamp"], i)) for a in (raw[i]["sender_account"], raw[i]["receiver_account"])))
        mids = {a for a, r in x.roles.items() if "промежуточный" in r or r == "счёт сбора"}
        if x.rule in ("transit", "collect"): assert mids == send & get and mids
        if x.rule == "ring": assert mids == (send & get) - {raw[x.operations[0]]["sender_account"]}


def test_graph_is_the_file(official):
    g = official.graph; raw = read(OFFICIAL); assert g.number_of_edges() == 1000 and g.number_of_nodes() == 205
    t = official.transactions.set_index("transaction_id")
    for r in raw:
        e = g.edges[r["sender_account"], r["receiver_account"], r["transaction_id"]]
        assert e["amount"] == float(r["amount"]) and e["retro"] == t.retro[r["transaction_id"]] and e["moment"] == t.moment[r["transaction_id"]]
    for a, d in g.nodes(data=True):
        x = official.accounts.loc[a]; assert (d["retro"] == x.risk or d["retro"] != d["retro"] and x.risk != x.risk) and d["retro_level"] == x.risk_level and d["moment_level"] == x.own_level


def test_neighbours_against_plain_search(official):
    link = {}
    for r in read(OFFICIAL): link.setdefault(r["sender_account"], set()).add(r["receiver_account"]); link.setdefault(r["receiver_account"], set()).add(r["sender_account"])
    for a in official.graph:
        one = link[a] - {a}; two = set().union(*(link[b] for b in one)) - one - {a} if one else set()
        d = network.neighbours(official, a, 2); assert {k for k, v in d.items() if v == 1} == one and {k for k, v in d.items() if v == 2} == two


def test_figures_draw_for_every_scheme_and_slice(official):
    for s in official.schemes.itertuples():
        g = network.scheme_graph(official, s.scheme_id); assert {k for *_, k in g.edges(keys=True)} == set(s.operations)
        for cut in ("retro", "moment"): f = network.figure(g, network.flow_layout(g), cut); assert len(f.layout.annotations) == len(set(g.edges()))
    small = analyze_bytes(to_bytes([dict(OK), dict(OK, transaction_id="T2", receiver_account="A")])); g, d = network.ego(small, "A"); network.figure(g, network.rings_layout(d), selected="A")


def test_accounts_consistent(official):
    a = official.accounts; t = official.transactions
    for x in a.itertuples():
        own = t[(t.sender_account == x.Index) & (t.receiver_account != x.Index)].moment
        assert (own.empty and x.own != x.own) or own.max() == x.own
        assert (x.Index in official.ends) == (x.context > 0) and x.context == 0 or x.context > 0 and x.Index in official.ends
        if x.risk == x.risk: assert x.risk == max(x.own if x.own == x.own else 0, x.context)
        else: assert x.risk_level == "не оценён" and own.empty and x.context == 0


# --- экспорт
def test_candidate(official, tmp_path):
    p = write(official, tmp_path / "c.csv"); rows = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8")))); ids = [x[0] for x in rows[1:]]
    assert rows[0] == ["transaction_id", "risk_score"] and all(len(x) == 2 and x[1] for x in rows) and len(ids) == len(set(ids)) == 1000 and ids == [r["transaction_id"] for r in read(OFFICIAL)]
    assert all(0 <= float(v) <= 100 for _, v in rows[1:]) and [float(v) for _, v in rows[1:]] == official.transactions.retro.tolist()
    with pytest.raises(PermissionError): write(official, ROOT / "results.csv")
    with pytest.raises(PermissionError): write(official, ROOT / "trace_v9" / ".." / "results.csv")


@pytest.mark.parametrize("place", [export._place, os.link])           # рабочая операция этой системы и вариант для POSIX
def test_write_never_replaces(official, tmp_path, monkeypatch, place):
    names = lambda: sorted(f.name for f in tmp_path.iterdir())
    kept, new = tmp_path / "kept.csv", tmp_path / "new.csv"
    kept.write_text("чужой", encoding="utf-8")
    with pytest.raises(FileExistsError):                                  # файл был до начала
        write(official, kept)

    def late(tmp, path):                                                  # файл появился после проверки exists()
        path.write_text("чужой", encoding="utf-8")
        place(tmp, path)
    monkeypatch.setattr(export, "_place", late)
    with pytest.raises(FileExistsError):
        write(official, new)
    assert kept.read_text(encoding="utf-8") == new.read_text(encoding="utf-8") == "чужой" and names() == ["kept.csv", "new.csv"]

    def refuse(tmp, path):                                                # система отказала в последний момент
        raise PermissionError("отказ")
    monkeypatch.setattr(export, "_place", refuse)
    with pytest.raises(PermissionError):
        write(official, tmp_path / "third.csv")
    assert names() == ["kept.csv", "new.csv"]

    monkeypatch.setattr(export, "_place", place)                          # обычная запись
    assert write(official, tmp_path / "ok.csv").read_bytes() == candidate_csv(official)
    assert names() == ["kept.csv", "new.csv", "ok.csv"]


@pytest.mark.parametrize("exists", [True, False])
def test_official_path_is_always_refused(official, tmp_path, monkeypatch, exists):
    """Официальный файл заменён временным: настоящий results.csv не участвует."""
    target = tmp_path / "project" / "results.csv"
    (target.parent / "data").mkdir(parents=True)
    monkeypatch.setattr(export, "OFFICIAL", target)
    if exists:
        target.write_text("утверждено", encoding="utf-8")
    before = sorted(tmp_path.rglob("*"))
    monkeypatch.chdir(target.parent)
    for path in ("results.csv", "./results.csv", "data/../results.csv", str(target), target):
        with pytest.raises(PermissionError):
            write(official, path)
    monkeypatch.chdir(target.parent / "data")
    with pytest.raises(PermissionError):
        write(official, "../results.csv")
    assert sorted(tmp_path.rglob("*")) == before and target.exists() == exists
    assert not exists or target.read_text(encoding="utf-8") == "утверждено"
    assert write(official, "new.csv").read_bytes() == candidate_csv(official)          # обычный новый путь, относительный
    assert write(official, tmp_path / "abs.csv").read_bytes() == candidate_csv(official)  # и абсолютный


def test_foreign_tmp_is_kept(official, tmp_path, monkeypatch):
    fixed = uuid.uuid4()
    monkeypatch.setattr(export.uuid, "uuid4", lambda: fixed)
    foreign = tmp_path / f"{fixed.hex}.tmp"
    foreign.write_text("чужой", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write(official, tmp_path / "new.csv")
    assert foreign.read_text(encoding="utf-8") == "чужой" and list(tmp_path.iterdir()) == [foreign]
