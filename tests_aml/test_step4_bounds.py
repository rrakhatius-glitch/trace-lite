"""STEP-4, раздел 5. 1000 разных случайных файлов проходят весь путь CSV → M09. Границы сверяет другая программа (NetworkX), модели — прямое ведение счёта."""
import random

from test_flow_ledger import by_networkx, entries, simulate
from test_m09_flow import network
from test_m01_validation import make
from trace_aml import analyze_bytes
from trace_aml.m02_normalization import span


def test_thousand_different_files_keep_the_bounds():
    g, seen, n = random.Random(20261229), set(), dict(files=0, links=0, exact=0, models=0, blurred=0, rivals=0, undetermined=0, unknown=0)
    while n["files"] < 1000:
        rows = network(g, g.choice([4, 7, 10, 14]), g.choice(["ABC", "ABCDE"])); key = tuple(sorted(repr(sorted(x.items())) for x in rows))
        if key in seen: continue                           # повтор того же файла новым случаем не считается
        seen.add(key); n["files"] += 1; raw = make(*rows); r = analyze_bytes(raw); assert r.accepted; f, tx = r.flow, r.dataset.by_id; used, paid = {}, {}
        n["undetermined"] += bool(f.undetermined); assert not f.truncated
        for x in f.links:
            low, high, c, cap = x.scenario["lower"], x.scenario["upper"], x.conventions, min(tx[x.in_txn].amount_minor, tx[x.out_txn].amount_minor); n["links"] += 1; n["rivals"] += bool(x.rivals)
            assert x.flow_lower == 0 <= low <= high <= x.flow_upper == cap and x.link_level != "CONFIRMED"
            if c is None: n["unknown"] += 1; continue
            assert low <= c["pro_rata"] <= high and all(low <= c[m][0] <= c[m][1] <= high for m in ("fifo", "lifo")); used[x.in_txn] = used.get(x.in_txn, 0) + c["pro_rata"]; paid[x.out_txn] = paid.get(x.out_txn, 0) + c["pro_rata"]
        assert all(0 <= v <= tx[i].amount_minor for part in (used, paid) for i, v in part.items())
        if n["files"] % 10 == 0: again = analyze_bytes(raw); assert (again.run_id, again.flow) == (r.run_id, f)
        if not f.links: continue
        # одна связь файла — чужим решением
        x = g.choice(f.links); ds = r.dataset; ins, outs = ds.incoming(x.account_id), ds.outgoing(x.account_id); at = lambda t: span(t)
        same = lambda ts: [(at(t)[0], at(t)[1], t.amount_minor) for t in ts]; I, O = entries(same(ins), "i"), entries(same(outs), "o"); i, o = I[[t.transaction_id for t in ins].index(x.in_txn)], O[[t.transaction_id for t in outs].index(x.out_txn)]
        blur = any(a.start < b.end and b.start < a.end or a.start == b.start for a in I for b in O); n["blurred"] += blur
        if x.scenario.get("opening_minor") is None: opening = max(0, max((sum(b.amount for b in O if b.start <= q.start) - sum(a.amount for a in I if a.end <= q.start) for q in O), default=0))
        else: opening = x.scenario["opening_minor"]
        want = by_networkx(I, O, opening, lambda a, b: a.start < b.end, {i.id}, {o.id}); assert want == (x.scenario["lower"], x.scenario["upper"]), (rows, x); n["exact"] += 1
        if not blur:
            for m in ("fifo", "lifo", "pro_rata"):
                v = simulate(I, O, opening, m).get((i.id, o.id), 0); got = x.conventions[m]; n["models"] += 1
                assert (got == int(v)) if m == "pro_rata" else got[0] <= v <= got[1]
    assert n["files"] == len(seen) == 1000 and min(n["exact"], n["models"], n["blurred"], n["rivals"], n["undetermined"]) > 100, n
    print(n)
