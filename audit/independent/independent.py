"""Independent implementation of RULES_SPEC_STAGE5.md, written from the spec only."""
import csv, math, sys
from collections import defaultdict, Counter
from datetime import datetime, timedelta
from decimal import Decimal
import numpy as np

H = lambda h: timedelta(hours=h)
GROUP = dict(chain='flow', sweep='flow', ret='flow', night='beh', day='beh', struct='beh',
             amount='sum', rare='sum', new='new')
FLOW = ('chain', 'sweep', 'ret')
OPT = dict(a.split('=') for a in sys.argv[1:] if '=' in a)   # sensitivity switches

class Op: pass
ops = []
with open('transactions.csv', encoding='utf-8-sig', newline='') as f:
    for r in csv.DictReader(f):
        o = Op(); o.id = r['transaction_id']; o.t = datetime.fromisoformat(r['timestamp'])
        o.s = r['sender_account']; o.r = r['receiver_account']; o.dec = Decimal(r['amount'])
        o.a = int(o.dec * 100); assert Decimal(o.a) / 100 == o.dec      # exact minor units
        o.age = int(r['sender_account_age_days']) if r['sender_account_age_days'].strip() else None
        o.sig = {}; ops.append(o)
ops.sort(key=lambda o: (o.t, o.id))
out, inc = defaultdict(list), defaultdict(list)
for o in ops: out[o.s].append(o); inc[o.r].append(o)
accounts = sorted(set(out) | set(inc))
P = {q: float(np.quantile([o.a for o in ops], q / 100)) for q in (50, 75, 90, 99)}
age = {a: min((o.age for o in out[a] if o.age is not None), default=None) for a in accounts}
is_new = lambda a: age[a] is not None and age[a] <= 31

def mark(o, name, g): o.sig[name] = max(o.sig.get(name, 0), g)
findings = []        # (rule, [ops], {account: role share})
def add(rule, members, roles, g=None):
    if g is not None:
        for o in members: mark(o, rule, g)
    findings.append((rule, members, roles))

# 1, 2
for a in accounts:
    for o in out[a]:
        rest = [x.a for x in out[a] if x is not o]
        if len(rest) >= 3:
            ratio = o.a / float(np.median(rest))
            if o.a >= P[90] and ratio > 3:
                add('amount', [o], {a: 1}, .55 * min(1, math.log(ratio / 3) / math.log(10)))
        elif o.a >= max(.8 * P[99], 10 * P[50]):
            add('rare', [o], {a: 1}, .45)
# 3
for a in accounts:
    series = {'night': [], 'day': []}
    for i, first in enumerate(out[a]):
        w = [x for x in out[a][i:] if x.t - first.t <= H(1)]
        if len(w) >= 4 and float(np.median([x.a for x in w])) >= P[75]:
            kind = 'night' if 2 * sum(x.t.hour < 6 for x in w) >= len(w) else 'day'
            if series[kind] and any(x in series[kind][-1] for x in w):
                series[kind][-1] += [x for x in w if x not in series[kind][-1]]
            else: series[kind].append(list(w))
    for k, g in (('night', .8), ('day', .35)):
        for w in series[k]: add(k, w, {a: 1}, g)
# 4
for a in accounts:
    for b in {o.r for o in out[a]}:
        for L in (50_000, 100_000, 200_000, 500_000, 1_000_000):
            band = [o for o in out[a] if o.r == b and 95 * L <= o.a < 100 * L]
            merged = []
            for i, first in enumerate(band):
                w = [x for x in band[i:] if x.t - first.t <= H(24)]
                if len(w) >= 3:
                    if merged and any(x in merged[-1] for x in w):
                        merged[-1] += [x for x in w if x not in merged[-1]]
                    else: merged.append(list(w))
            for w in merged: add('struct', w, {a: 1, b: .85} if a != b else {a: 1}, .8)
# 5
nxt, prv = defaultdict(list), defaultdict(list)
splits = 0
for o in ops:
    if o.a < P[90]: continue
    later = [x for x in out[o.r] if o.t < x.t <= o.t + H(6)]
    hit = next((x for x in later if 90 * o.a <= 100 * x.a <= 100 * o.a), None)
    if hit: link = [hit]
    else:
        link, tot = [], 0
        for x in later:
            if tot + x.a > o.a:
                if OPT.get('split') == 'skip': continue
                break
            link.append(x); tot += x.a
        if 100 * tot < 90 * o.a: link = []
        splits += bool(link)
    for x in link: nxt[o.id].append(x); prv[x.id].append(o)
up, down = {}, {}
for o in ops: up[o.id] = 1 + max((up[p.id] for p in prv[o.id]), default=0)
for o in reversed(ops): down[o.id] = 1 + max((down[n.id] for n in nxt[o.id]), default=0)
CH = {2: .55, 3: .8}
for o in ops:
    n = up[o.id] + down[o.id] - 1
    if n >= 2: mark(o, 'chain', CH.get(n, .85))
chains = []
for root in ops:
    if prv[root.id] or not nxt[root.id]: continue
    tree, todo = [], [root]
    while todo:
        x = todo.pop()
        if x not in tree: tree.append(x); todo += nxt[x.id]
    ends = Counter(x.r for x in tree if not nxt[x.id])
    roles = {root.s: 0}
    for acc, c in ends.items(): roles[acc] = max(roles.get(acc, 0), 1 if c > 1 else .85)
    for x in tree:
        if x is not root: roles[x.s] = 1
    tree.sort(key=lambda o: (o.t, o.id)); chains.append(tree)
    add('chain', tree, roles)
# 6
for o in ops:
    w = [x for x in inc[o.s] if x.s != o.s and o.t - H(48) <= x.t < o.t]
    tot = sum(x.a for x in w)
    if len({x.s for x in w}) >= 5 and 90 * tot <= 100 * o.a <= 100 * tot:
        roles = {x.s: 0 for x in w}; roles[o.r] = .8; roles[o.s] = 1
        add('sweep', w + [o], roles, .8)
# 7
def rings(path):
    last = path[-1]
    for x in out[last.r]:
        if x.t <= last.t or x.t - path[0].t > H(72): continue
        if not (85 * last.a <= 100 * x.a <= 100 * last.a): continue
        if x.r == path[0].s:
            if len(path) + 1 >= 3: yield path + [x]
        elif len(path) + 1 < 5 and x.r not in {p.s for p in path} | {x.s}:
            yield from rings(path + [x])
for o in ops:
    if o.a >= P[75] and o.s != o.r:
        for ring in rings([o]): add('ret', ring, {x.s: 1 for x in ring}, .88)
# transaction level: rare suppression, then new
raw_rare = {o.id for o in ops if 'rare' in o.sig}
for o in ops:
    if any(k in o.sig for k in FLOW):
        o.sig.pop('rare', None)
        if is_new(o.s) or is_new(o.r): o.sig['new'] = .1
def combine(sig):
    g = defaultdict(float)
    for k, v in sig.items(): g[GROUP[k]] = max(g[GROUP[k]], v)
    return float(round(Decimal(100 * (1 - math.prod(1 - v for v in g.values()))).quantize(Decimal('1e-9')), 1)) + 0.0
for o in ops: o.score = combine(o.sig)
# account level
acc = {a: {} for a in accounts}
for rule, m, roles in findings:
    for a, share in roles.items():
        s = (.45 if rule == 'rare' else max(x.sig[rule] for x in m)) * share
        if s > 0: acc[a][rule] = max(acc[a].get(rule, 0), s)
for a, sig in acc.items():
    if any(k in sig for k in FLOW):
        sig.pop('rare', None)
        if is_new(a): sig['new'] = .1
ascore = {a: combine(s) for a, s in acc.items()}

if __name__ == '__main__':
    if not OPT:
        with open('tx.csv', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f); w.writerow(['transaction_id', 'score', 'signals'])
            for o in ops: w.writerow([o.id, o.score, ';'.join(k for k in GROUP if k in o.sig)])
        with open('acc.csv', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f); w.writerow(['account', 'score'])
            for a in accounts: w.writerow([a, ascore[a]])
    lev = lambda v: '0-39.9' if v < 40 else '40-69.9' if v < 70 else '70-100'
    print('FACTS rows', len(ops), 'accounts', len(accounts), 'senders', len(out), 'receivers', len(inc),
          'sum', sum(o.dec for o in ops), 'time', ops[0].t, ops[-1].t)
    ts = Counter(o.t for o in ops)
    print('dup ids', len(ops) - len({o.id for o in ops}), 'self', sum(o.s == o.r for o in ops),
          'shared ts', sum(c > 1 for c in ts.values()), 'rows', sum(c for c in ts.values() if c > 1),
          'fractional', sum(o.a % 100 != 0 for o in ops), 'missing age', sum(o.age is None for o in ops))
    print('file sorted', [o.id for o in ops] == sorted(o.id for o in ops), 'P', {k: v / 100 for k, v in P.items()},
          'rare thr', max(.8 * P[99], 10 * P[50]) / 100)
    print('TX', Counter(lev(o.score) for o in ops), 'zero', sum(o.score == 0 for o in ops))
    print('ACC', Counter(lev(v) for v in ascore.values()), 'zero', sum(v == 0 for v in ascore.values()))
    print('tx per signal', Counter(k for o in ops for k in o.sig)); print('findings', Counter(f[0] for f in findings), 'split links', splits)
    print('rare suppressed tx', raw_rare - {o.id for o in ops if 'rare' in o.sig}, 'merge nodes', [k for k, v in prv.items() if len(v) > 1])
    print('new accounts', [a for a in accounts if is_new(a)], 'age unknown', sum(age[a] is None for a in accounts))
    for rule, m, roles in findings: print(rule, roles, [(o.id, o.s[3:], o.r[3:], str(o.dec), o.score) for o in m] if len(m) < 30 else len(m))
    print({a: (ascore[a], {k: round(v, 4) for k, v in acc[a].items()}) for a in accounts if ascore[a]})
