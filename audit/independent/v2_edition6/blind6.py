"""Blind implementation of METHODOLOGY_6.md. Times in seconds, money in tiyn."""
import csv, math, datetime as D
from collections import defaultdict, namedtuple
from statistics import median
Tx = namedtuple('Tx', 'id t s r a age')
H, DAY, K = 3600, 86400, 100000          # K = 1000 tenge in tiyn
OPT = dict(late=True, AND='prod', ctx_h=24*H, k2='ratio', series=H, cyc_k1=True)
INF = float('inf')
def ramp(x, a, b):
    return min(1., max(0., (x-a)/(b-a)))
def mat(x): return ramp(x, 50*K, 100*K)
def conj(*v): return min(v) if OPT['AND'] == 'min' else math.prod(v)
def por(x, y): return x+y-x*y
def night(t):
    h = (t % DAY)/H
    return h-23 if h >= 23 else 1. if h <= 5 else ramp(h, 7, 5)
BANDS = [50*K, 100*K, 200*K, 500*K, 1000*K]
def band(a):
    return max([ramp(a/T, .94, .95) for T in BANDS if a < T], default=0.)

class Engine:
    def __init__(s, txs):
        s.all = sorted(txs, key=lambda x: (x.t, x.id))
        s.tx = [x for x in s.all if x.s != x.r]
        s.In, s.Out = defaultdict(list), defaultdict(list)
        for x in s.tx: s.In[x.r].append(x); s.Out[x.s].append(x)
        s.ledger(); s.routes()
    # ---- money: LIFO, payer's return first, equal timestamps proportional
    def ledger(s):
        s.fw, s.bw = defaultdict(dict), defaultdict(dict)
        for acc in set(s.In) | set(s.Out):
            ev = defaultdict(lambda: ([], []))
            for x in s.In[acc]: ev[x.t][0].append(x)
            for x in s.Out[acc]: ev[x.t][1].append(x)
            lots = []                                   # [t, tx, left]
            for t in sorted(ev):
                ins, outs = ev[t]; need = {o: float(o.a) for o in outs}
                def eat(group, pool):
                    for lt in sorted({l[0] for l in pool}, reverse=True):
                        g = [l for l in pool if l[0] == lt and l[2] > 1e-6]
                        have, want = sum(l[2] for l in g), sum(need[o] for o in group)
                        q = min(have, want)
                        if q <= 1e-6: continue
                        n0 = {o: need[o] for o in group}
                        for l in g:
                            for o in group:
                                v = q*l[2]/have*n0[o]/want
                                if v > 0:
                                    s.fw[l[1]][o] = s.fw[l[1]].get(o, 0)+v
                                    s.bw[o][l[1]] = s.bw[o].get(l[1], 0)+v
                                    need[o] -= v
                        for l in g: l[2] -= q*l[2]/have
                for rec in {o.r for o in outs}:
                    eat([o for o in outs if o.r == rec], [l for l in lots if l[1].s == rec])
                if outs: eat(outs, lots)
                lots = [l for l in lots if l[2] > 1e-6]
                lots += [[t, i, float(i.a)] for i in ins]
    def routes(s):
        s.seg, s.cyc = defaultdict(list), defaultdict(list)
        ok = lambda i, o: i.s != o.r and 0 < o.t-i.t < 12*H
        for i in s.tx:
            for o in s.fw[i]:
                if not ok(i, o): continue
                for x in (i, o): s.seg[x].append((i, o))
                for p in s.fw[o]:
                    if ok(o, p) and p.s != i.s and p.r != o.s and (OPT['cyc_k1'] or p.r != i.s):
                        for x in (i, o, p): s.seg[x].append((i, o, p))
            def go(path):
                for o in s.fw[path[-1]]:
                    if o.t-i.t > 72*H: continue
                    if o.r == i.s:
                        if len(path) >= 2:
                            for x in path+[o]: s.cyc[x].append(tuple(path+[o]))
                    elif len(path) < 4 and o.r not in {q.s for q in path} | {o.s}:
                        go(path+[o])
            go([i])
    def age(s, acc, t, T):
        rows = [x for x in s.Out[acc] if x.t <= T and x.age is not None]
        if not rows: return INF
        x = min(rows, key=lambda x: abs(x.t-t))
        return max(0, x.age+(t//DAY-x.t//DAY))
    def new(s, acc, t, T): return ramp(s.age(acc, t, T), 60, 31)
    # ---- K1
    def hop(s, i, o, T):
        m = i.r
        L = [(q.t-i.t, v) for q, v in s.fw[i].items() if q.t <= T and q.r != i.s and (OPT['late'] or q.t-i.t <= 12*H)]
        vol = sum(v for _, v in L); lk = vol/i.a
        timely = sum(v*ramp(dt, 12*H, 6*H) for dt, v in L)/vol
        wi = sum(x.a for x in s.In[m] if abs(x.t-i.t) <= 6*H and x.t <= T)
        wo = sum(x.a for x in s.Out[m] if abs(x.t-o.t) <= 6*H and x.t <= T and x.r != i.s)
        return conj(ramp(max(lk, min(1, wo/wi)), .8, .9), timely, mat(wi))
    def usual_in(s, i, T):
        e = [x for x in s.In[i.r] if x.s == i.s and x.t < i.t and abs(x.a/i.a-1) <= .2]
        if not e or len({x.t//DAY for x in e}) < 2 or i.t-e[0].t < 14*DAY: return False
        return all(sum(v for q, v in s.fw[x].items() if q.t <= T and q.t-x.t <= 12*H) < .8*x.a for x in e)
    def k1(s, x, T):
        res = []
        for g in s.seg[x]:
            if g[-1].t > T: continue
            hs = [s.hop(a, b, T) for a, b in zip(g, g[1:])]
            e = conj(*hs)
            if e <= 0: continue
            f = [float(len(g) == 3), min(ramp(b.t-a.t, 2*H, H) for a, b in zip(g, g[1:])),
                 min(s.new(b.s, b.t, T) for b in g[1:])]
            cov = 0.
            if x is not g[0]:
                cov = sum(v for i, v in s.bw[x].items() if i.s != x.r and x.t-i.t < 12*H and s.hop(i, x, T) > 0)/x.a
                e *= ramp(cov, .5, .9)
                if e <= 0: continue
            st = (.25+.5*sum(f)/3)*e*(.5 if s.usual_in(g[0], T) else 1)
            res.append((st, min(1, cov), min(1, sum(f)/2), g))
        return res
    def k2(s, x, T):
        res = []
        for g in s.cyc[x]:
            if g[-1].t > T: continue
            e = [mat(g[0].a)]
            for a, b in zip(g, g[1:]):
                low = b.a/a.a if OPT['k2'] == 'ratio' else s.fw[a][b]/a.a
                e += [ramp(low, .75, .85), ramp(b.a/a.a, 1.10, 1.02)]
            e = conj(*e)
            if e <= 0: continue
            f = [ramp(g[-1].a/g[0].a, .9, .95), ramp(g[-1].t-g[0].t, 48*H, 24*H)]
            k = g.index(x)
            res.append(((.5+.35*sum(f)/2)*e, min(1, s.fw[g[k-1]][x]/x.a) if k else 0., 1., g))
        return res
    # ---- K3
    def busy(s, acc, before, T):
        I = [x for x in s.In[acc] if x.t <= before]
        for j, last in enumerate(I):
            W = [x for x in I[:j+1] if last.t-x.t <= 48*H]
            if len({x.s for x in W}) >= 5:
                gone = sum(v for i in W for q, v in s.fw[i].items() if q.t <= min(T, last.t+24*H))
                if gone < .8*sum(x.a for x in W): return True
        return False
    def k3(s, x, T):
        res = []
        for acc in (x.r, x.s):
            I = [i for i in s.In[acc] if i.t <= T]
            for j, last in enumerate(I):
                if j+1 < len(I) and I[j+1].t == last.t: continue
                O = [o for o in s.Out[acc] if last.t < o.t <= min(T, last.t+24*H)]
                if not O or (x.s == acc and x not in O) or (x.r == acc and x.t > last.t): continue
                for k in range(j+1):
                    if last.t-I[k].t > 48*H: continue
                    W = I[k:j+1]; pay = {i.s for i in W}
                    if len(pay) <= 3: break
                    if x.r == acc and x not in W: continue
                    tot = sum(i.a for i in W); Oz = [o for o in O if o.r not in pay]
                    if not Oz or (x.s == acc and x not in Oz): continue
                    lk = {o: sum(s.fw[i].get(o, 0) for i in W) for o in Oz}
                    share = max(sum(lk.values())/tot, min(1, sum(o.a for o in Oz if o.t <= last.t+6*H)/tot))
                    e = conj(ramp(len(pay), 3, 5), ramp(share, .8, .9), mat(tot))
                    if e <= 0: continue
                    by = defaultdict(int)
                    for o in Oz: by[o.r] += o.a
                    top = max(by, key=by.get)
                    fresh = not any(o.r == top and o.t < W[0].t for o in s.Out[acc])
                    f = [s.new(acc, last.t, T), ramp(by[top]/sum(by.values()), .8, .9)*fresh]
                    c = .5 if s.busy(acc, W[0].t-14*DAY, T) else 1
                    cov = min(1, lk[x]/x.a) if x.s == acc else 0.
                    if x.s == acc: e *= ramp(cov, .5, .9)
                    if e <= 0: continue
                    res.append(((.25+.5*sum(f)/2)*e*c, cov, min(1, sum(f)/2), (tuple(W), tuple(Oz))))
        return res
    # ---- behaviour
    def runs(s, L, x, span):
        i = L.index(x)
        for a in range(i, -1, -1):
            if x.t-L[a].t > span: break
            for b in range(i, len(L)):
                if L[b].t-L[a].t > span: break
                yield L[a:b+1]
    def k4(s, x, T):
        O = [o for o in s.Out[x.s] if o.t <= T]; best = (0., 0.); s.ser = set()
        for W in s.runs(O, x, H):
            n = len(W)
            if n < 3: continue
            e = conj(ramp(n, 2, 4), mat(sum(o.a for o in W)))
            if e <= 0: continue
            s.ser.update(W)
            rest = [o for o in O if o not in W]
            un = max(0, 1-2*sum(night(o.t) for o in rest)/len(rest)) if len(rest) >= 3 else .5
            old = {o.r for o in O if o.t < W[0].t}
            nf = sum(night(o.t) for o in W)/n*sum(o.r not in old for o in W)/n
            v = lambda u: (.25+.5*(ramp(n, 4, 8)+nf*u)/2)*e
            best = max(best, (v(un), v(1. if len(rest) < 3 else un)))
        return best
    def k5(s, x, T):
        if band(x.a) <= 0: return 0.
        P = [o for o in s.Out[x.s] if o.r == x.r and o.t <= T]
        L = [o for o in P if band(o.a) > 0]; best = 0.
        for W in s.runs(L, x, DAY):
            n = sum(band(o.a) for o in W)
            e = conj(ramp(n, 2, 3), band(x.a), mat(sum(o.a for o in W)))
            if e <= 0: continue
            s.ser.update(W)
            b4 = [o for o in L if o.t < W[0].t]
            c = .5 if len({o.t//DAY for o in b4}) >= 2 and W[0].t-b4[0].t >= 14*DAY else 1
            f = ramp(n, 3, 5)+(not any(o.t < W[0].t for o in P))
            best = max(best, (.5+.25*f/2)*e*c)
        return best
    def k6(s, x, T):
        O = [o for o in s.Out[x.s] if o.t <= T and o is not x and o not in s.ser]
        n = len(O); h = 0.
        if n:
            r = x.a/median(o.a for o in O)
            if r > 3: h = .5*min(1, math.log(r/3)/math.log(10))
        w = min(1, n/3)
        c = .5 if any(o.r == x.r and x.t-o.t >= 7*DAY and abs(o.a/x.a-1) <= .2 for o in O) else 1
        return w*h*c*mat(x.a), (w*h*mat(x.a)+(1-w)*.45*ramp(x.a, 250*K, 500*K))*c
    def score(s, x, T=INF):
        if x.s == x.r: return dict(R=0., F=0., B=0., rho=0., k={}, sch=())
        k4, k4hi = s.k4(x, T); k5 = s.k5(x, T); k6, u = s.k6(x, T)
        B = max(k5, por(k4, k6)); best = (B, 0., 0., None, ())
        ks = dict(K4=k4, K5=k5, K6=k6, U=u)
        for nm, fn in (('K1', s.k1), ('K2', s.k2), ('K3', s.k3)):
            q = fn(x, T); ks[nm] = max([z[0] for z in q], default=0.)
            for F, cov, sup, g in q:
                rho = 1-(1-cov)*sup
                best = max(best, (rho*max(F, B)+(1-rho)*por(F, B), F, rho, nm, ()), key=lambda z: z[0])
        R = 100*max(best[0], u)
        return dict(R=R, F=best[1], B=B, rho=best[2], k=ks, by=best[3])
    # ---- accounts
    def accounts(s, own=None):
        own = own if own is not None else {x: s.score(x, x.t)['R'] for x in s.tx}
        stop = defaultdict(dict); back = set()
        def put(o, st):
            stop[o.r][o] = max(st, stop[o.r].get(o, 0))
        for x in s.tx:
            for st, _, _, g in s.k1(x, INF):
                if g[-1] is x: put(x, st)
            for st, _, _, g in s.k2(x, INF):
                if g[-1] is x: put(x, st); back.add(x.r)
            for st, _, _, (W, O) in s.k3(x, INF):
                if x in O: put(x, st)
            v = s.k5(x, INF)
            if v: put(x, v)
        out = {}
        for acc in sorted(set(s.In) | set(s.Out)):
            o = max((own[x] for x in s.Out[acc]), default=None); ctx = 0.
            if stop[acc]:
                S = stop[acc]; tot = sum(x.a for x in S)
                gone = sum(v for x in S for q, v in s.fw[x].items() if q.t-x.t <= OPT['ctx_h'])/tot
                if gone < .8:
                    f = max(len({x.s for x in S}) >= 2, acc in back)
                    f += ramp(tot/sum(x.a for x in s.In[acc]), .5, .9) if len(s.In[acc]) >= 3 else 0
                    f += s.new(acc, max(x.t for x in S), INF)
                    ctx = 100*(.25+.5*f/3)*min(1, max(S.values())/.75)
            out[acc] = (o, ctx, max(o or 0, ctx) if (o is not None or ctx) else None)
        return out

def ts(v): return int((D.datetime.fromisoformat(v)-D.datetime(2026, 11, 1)).total_seconds())
def load(p='transactions.csv'):
    return [Tx(r['transaction_id'], ts(r['timestamp']), r['sender_account'], r['receiver_account'],
               round(float(r['amount'])*100), int(r['sender_account_age_days'])) for r in csv.DictReader(open(p, encoding='utf-8-sig'))]
def lvl(r): return 'n/a' if r is None else 'Low' if r < 40 else 'Medium' if r < 70 else 'High'
if __name__ == '__main__':
    from collections import Counter
    import sys
    E = Engine(load()); M = {x: E.score(x, x.t) for x in E.all}; Q = {x: E.score(x) for x in E.all}
    A = E.accounts({x: M[x]['R'] for x in E.tx})
    if len(sys.argv) < 2:
        with open('tx6.csv', 'w', newline='') as f:
            w = csv.writer(f); w.writerow('transaction_id,moment,retro,F,B,rho'.split(','))
            for x in E.all: w.writerow([x.id, repr(M[x]['R']), repr(Q[x]['R']), M[x]['F'], M[x]['B'], M[x]['rho']])
        with open('acc6.csv', 'w', newline='') as f:
            w = csv.writer(f); w.writerow('account,own,context,risk'.split(','))
            for a, v in A.items(): w.writerow([a]+['' if z is None else repr(z) for z in v])
    for n, S in (('moment', M), ('retro', Q)):
        print(n, Counter(lvl(v['R']) for v in S.values()), 'zero', sum(v['R'] == 0 for v in S.values()),
              {k: sum(v['k'].get(k, 0) > 0 for v in S.values()) for k in ('K1','K2','K3','K4','K5','K6','U')})
    print('acc', Counter(lvl(v[2]) for v in A.values()), 'own', Counter(lvl(v[0]) for v in A.values()), 'ctx', Counter(lvl(v[1]) for v in A.values() if v[1]))
