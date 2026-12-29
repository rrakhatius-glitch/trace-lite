"""Blind implementation written from METHODOLOGY_9_final.md only."""
import csv,math,sys
from datetime import datetime,timedelta
from collections import defaultdict
from statistics import median
H=3600;DAY=86400
def ramp(x,a,b):
    v=(x-a)/(b-a);return 0. if v<=0 else 1. if v>=1 else v
def oplus(x,y):return x+y-x*y
EPOCH=datetime(2026,1,1)
OPT0=dict(mat='window',   # K1 materiality: inflow of intermediary +-6h | 'op' that input only
 share='max', ret_window=False, series='union', k5count='sum', k1ctr='first', cyc=False, k3win='all',
 k3share='link+after', markr='R', facc='amount', k2mat='first', step='min', u='day', sharelinks='all',ctrscope='all',fwd='binary',k3outs='all',prev='own',base='always',retout='links',ctxh=12,linksum=False,k3sh='links',days='all',ecov='all',c0='max',c3ret=True,fcsch=True)
class Op:
    __slots__=('id','t','d','s','r','a','age','i','clock')
def mk(id,ts,s,r,amt,age=None):
    o=Op();o.id=id;o.t=int((ts-EPOCH).total_seconds());o.d=ts.date().toordinal();o.s=s;o.r=r
    o.a=int(round(float(amt)*100));o.age=age;o.clock=ts.hour*3600+ts.minute*60+ts.second;return o
def night(o):
    h=o.clock/3600
    return h-23 if h>=23 else 1. if h<=5 else ramp(h,7,5)
class M:
    def __init__(z,ops,**opt):
        z.o={**OPT0,**opt};z.ops=sorted((o for o in ops if o.s!=o.r),key=lambda o:(o.t,o.id));z.all=ops
        z.out=defaultdict(list);z.inn=defaultdict(list);z.pair=defaultdict(list)
        for o in z.ops:z.out[o.s].append(o);z.inn[o.r].append(o);z.pair[o.s,o.r].append(o)
        z.link();z.T=None
    # ---- money
    def link(z):
        z.lo=defaultdict(list);z.li=defaultdict(list)  # input id->[(out,amt,ret)], out id->[(in,amt,ret)]
        for acc in list(z.out):
            rem={x.id:float(x.a) for x in z.inn[acc]};ins=z.inn[acc];outs=z.out[acc];i=0
            while i<len(outs):
                t=outs[i].t;g=[]
                while i<len(outs) and outs[i].t==t:g.append(outs[i]);i+=1
                need={o.id:float(o.a) for o in g};pool=[x for x in ins if t-72*H<=x.t<t]
                def draw(gs,pl,ret):
                    for tt in sorted({x.t for x in pl},reverse=True):
                        xs=[x for x in pl if x.t==tt];R=sum(rem[x.id] for x in xs);N=sum(need[o.id] for o in gs)
                        q=min(R,N)
                        if q<=1e-6:continue
                        r0={x.id:rem[x.id] for x in xs};n0={o.id:need[o.id] for o in gs}
                        for o in gs:
                            for x in xs:
                                v=q*(n0[o.id]/N)*(r0[x.id]/R)
                                if v>0:z.lo[x.id].append((o,v,ret));z.li[o.id].append((x,v,ret))
                        for o in gs:need[o.id]-=q*n0[o.id]/N
                        for x in xs:rem[x.id]-=q*r0[x.id]/R
                for c in {o.r for o in g}:draw([o for o in g if o.r==c],[x for x in pool if x.s==c],True)
                draw(g,pool,False)
    def setT(z,T):
        z.T=T;z.birth={}
        for o in z.all:
            if o.age is not None and (T is None or o.t<=T):z.birth[o.s]=o.d-o.age
        z.cN={};z.cF={};z.cS={}
    def vis(z,L):return L if z.T is None else [o for o in L if o.t<=z.T]
    def new(z,acc,d):
        return ramp(d-z.birth[acc],60,31) if acc in z.birth else 0.
    def fshare(z,x,hz):  # share of input forwarded, mean timeliness, within horizon
        L=[(o,v) for o,v,r in z.lo[x.id] if not r and o.t-x.t<=hz and (z.T is None or o.t<=z.T)]
        tot=sum(v for _,v in L);tm=sum(v*ramp((o.t-x.t)/H,12,6) for o,v in L)/tot if tot else 0.
        sh=tot/x.a
        if z.o['share']=='max':sh=max(sh,z.wshare(x))
        return sh,tm
    def ret(z,o_or_x,L):return sum(v for q,v,r in L[o_or_x.id] if r and (z.T is None or q.t<=z.T))
    def wshare(z,x):
        fi=sum(y.a for y in z.vis(z.inn[x.r]) if abs(y.t-x.t)<=6*H)-(sum(z.ret(y,z.lo) for y in z.vis(z.inn[x.r]) if abs(y.t-x.t)<=6*H) if z.o['retout']=='both' else 0)
        O=[y for y in z.vis(z.out[x.r]) if 0<y.t-x.t<=6*H]
        fo=sum(y.a for y in O if y.r!=x.s) if z.o['retout']=='payer' else sum(y.a-z.ret(y,z.li) for y in O)
        return min(1,fo/fi if fi>0 else 0)*(1-z.ret(x,z.lo)/x.a)
    def prev(z,s,r,t0,now,total):
        return sum(q.a for q in z.pair[s,r] if q.t<t0)>=.1*(now if z.o['prev']=='own' else total)-1e-9
    def node(z,x):   # K1 e-part of an input x at intermediary x.r (memo)
        if x.id not in z.cN:
            sh,tm=z.fshare(x,12*H)
            mat=x.a if z.o['mat']=='op' else sum(y.a for y in z.vis(z.inn[x.r]) if abs(y.t-x.t)<=6*H)
            z.cN[x.id]=ramp(sh,.8,.9)*tm*ramp(mat/100,50000,100000)
        return z.cN[x.id]
    def fcover(z,o):  # share of op paid with inputs that were forwarded on (K1)
        return min(1,sum(v*((z.node(x)>0) if z.o['fwd']=='binary' else z.node(x)) for x,v,r in z.li[o.id] if not r and o.t-x.t<=12*H)/o.a)
    def cov3(z,o):  # linked to any inflow of last 12 h, declining weight
        return min(1,sum(v*ramp((o.t-x.t)/H,12,6) for x,v,r in z.li[o.id] if z.o['c3ret'] or not r)/o.a)
    def simdays(z,p,a,before):
        L=[q for q in z.pair[p] if q.t<before.t and abs(q.a-a)<=.2*a];return L,len({q.d for q in L})
    def ctrK1(z,x):
        L,n=z.simdays((x.s,x.r),x.a,x)
        L=[q for q in L if z.fshare(q,12*H)[0]<.8]
        return .5 if len({q.d for q in L})>=2 and x.t-min(q.t for q in L)>=14*DAY else 1.
    def path(z,p):  # p: ops list 2..3 -> (e without cover, sumf, c)
        e=1.;
        for x in p[:-1]:e*=z.node(x)
        if e==0:return 0,0,1
        f=float(len(p)==3)
        st=[ramp((b.t-a.t)/H,2,1) for a,b in zip(p,p[1:])];f+=min(st) if z.o['step']=='min' else sum(st)/len(st)
        f+=min(z.new(x.r,x.d) for x in p[:-1])
        L=p if z.o['k1ctr']=='any' else p[:1]
        c=min(z.ctrK1(x) for x in L)
        return e,f,c
    def k1(z,o):
        nx=lambda x:[q for q,v,r in z.lo[x.id] if not r and v>0 and q.t-x.t<=12*H and (z.T is None or q.t<=z.T)]
        pv=lambda x:[q for q,v,r in z.li[x.id] if not r and v>0 and x.t-q.t<=12*H]
        P=set()
        for b in nx(o):
            P.add((o,b))
            for c in nx(b):P.add((o,b,c))
            for a in pv(o):P.add((a,o,b))
        for a in pv(o):
            P.add((a,o))
            for q in pv(a):P.add((q,a,o))
        for p in P:
            acc=[x.s for x in p]+[p[-1].r]
            if len(set(acc))<len(acc) and not(z.o['cyc'] and len(set(acc))==len(acc)-1 and acc[0]==acc[-1]):continue
            e,f,c=z.path(p)
            if e<=0:continue
            k=p.index(o);cov=z.fcover(o)
            if k:
                e*=ramp(cov,.5,.9)  # cov here = inputs meeting the K1 forwarding condition
            cov=max(cov,z.cov3(o))
            if e>0:yield ('K1',(.25+.5*f/3)*e*c,min(1,f/2),cov,p,f)
    def cycles(z):
        if 'cyc' in z.cS:return z.cS['cyc']
        res=[]
        def ext(p,e):
            last=p[-1]
            for q in z.vis(z.out[last.r]):
                if q.t<=last.t or q.t-p[0].t>72*H:continue
                ra=q.a/last.a;m=ramp(ra,.75,.85)*ramp(ra,1.10,1.02)
                if m<=0:continue
                if q.r==p[0].s:
                    if len(p)>=2:res.append((p+[q],e*m))
                elif len(p)<4 and q.r not in {x.s for x in p}:ext(p+[q],e*m)
        for o in z.vis(z.ops):ext([o],1.)
        z.cS['cyc']=res;return res
    def k2(z,o):
        for p,e in z.cycles():
            if o in p:
                f=ramp(p[-1].a/p[0].a,.9,.95)+ramp((p[-1].t-p[0].t)/H,48,24)
                m=p[0].a if z.o['k2mat']=='first' else sum(x.a for x in p)
                s=(.5+.35*f/2)*e*ramp(m/100,50000,100000)
                if s>0:yield ('K2',s,1.,0. if o is p[0] else 1.,tuple(p),f)
    def collects(z,acc):
        if ('c',acc) in z.cS:return z.cS['c',acc]
        ins=z.vis(z.inn[acc]);res=[]
        outs=z.vis(z.out[acc])
        for i in range(len(ins)):
            js=[j for j in range(i,len(ins)) if ins[j].t-ins[i].t<=48*H]
            if z.o['k3win']=='max':js=js[-1:]
            for j in js:
                if j+1<len(ins) and ins[j+1].t==ins[j].t:continue
                if i and ins[i-1].t==ins[i].t:continue
                W=ins[i:j+1];n=len({x.s for x in W})
                if n<=3:continue
                tot=sum(x.a for x in W);ids={x.id for x in W};tl=W[-1].t
                if z.o['k3outs']=='all':ok=lambda q:W[0].t<q.t<=tl+24*H
                else:ok=lambda q:tl<q.t<=tl+24*H
                L=[(q,v) for x in W for q,v,r in z.lo[x.id] if not r and ok(q) and (z.T is None or q.t<=z.T)]
                lk=sum(v for _,v in L);sh=lk/tot
                if z.o['k3sh']=='avg' and L:sh=max(sh,sum(x.a*z.wshare(x) for x in W)/tot)
                e=ramp(n,3,5)*ramp(sh,.8,.9)*ramp(tot/100,50000,100000)
                if e<=0:continue
                by=defaultdict(float)
                for q,v in L:by[q.r]+=v
                f2=0
                for r,v in by.items():
                    if not z.prev(acc,r,W[0].t,v,lk):f2=max(f2,ramp(v/lk,.8,.9))
                f=z.new(acc,W[-1].d)+f2
                # counter: turnover of >=5 payers within 48h, >=14 days ago, not forwarded
                c=1.;old=[y for y in ins if W[0].t-y.t>=14*DAY]
                for a in range(len(old)):
                    G=[y for y in old[a:] if y.t-old[a].t<=48*H]
                    if len({y.s for y in G})>=5:
                        lk2=sum(v for x in G for q,v,r in z.lo[x.id] if not r and q.t<=G[-1].t+24*H)
                        if lk2/sum(y.a for y in G)<.8:c=.5
                res.append((W,ids,{q.id for q,_ in L},(.25+.5*f/2)*e*c,f))
        z.cS['c',acc]=res;return res
    def k3(z,o):
        for W,ids,oi,s,f in z.collects(o.r):
            if o.id in ids:yield ('K3',s,min(1,f/2),max(z.fcover(o),z.cov3(o)),tuple(W),f)
        for W,ids,oi,s,f in z.collects(o.s):
            if o.id in oi:
                own=min(1,sum(v for x,v,r in z.li[o.id] if x.id in ids and not r)/o.a);cov=max(own,z.fcover(o))
                s2=s*ramp(cov if z.o['ecov']=='k3max' else own,.5,.9);cov=max(cov,z.cov3(o))
                if s2>0:yield ('K3',s2,min(1,f/2),cov,tuple(W),f)
    # ---- behaviour
    def windows(z,o,L,w):
        for a in L:
            if a.t<=o.t<=a.t+w:
                yield [x for x in L if a.t<=x.t<=a.t+w]
    def k4(z,o,detail=False):
        L=z.vis(z.out[o.s]);best=(0.,None);U=set()
        for W in z.windows(o,L,H):
            n=len(W);tot=sum(x.a for x in W);e=ramp(n,2,4)*ramp(tot/100,50000,100000)
            if e<=0:continue
            U|={x.id for x in W}
            hist=[x for x in L if x.t<W[0].t-12*H or x.t>W[-1].t+12*H]
            if z.o.get('histincl'):hist=[x for x in L if x.t<=W[0].t-12*H or x.t>=W[-1].t+12*H]
            days=defaultdict(list)
            for x in hist:days[x.d].append(x)
            to=defaultdict(int)
            for x in W:to[x.r]+=x.a
            Nn=sum(v for r,v in to.items() if not z.prev(o.s,r,W[0].t,v,tot))/tot
            if len(days)<3:s=0.;d=dict(h=None,T=None)
            else:
                cmpd=0
                for D in days.values():
                    ok=False
                    for a in D:
                        if z.o['days']=='other' and W[0].d<=a.d<=W[-1].d:continue
                        G=[x for x in hist if a.t<=x.t<=a.t+H];ok|=len(G)>=n/2 and sum(x.a for x in G)>=.1*tot
                    cmpd+=ok
                h=max(0,1-cmpd/2);nt=sum(map(night,W))/n
                u=sum(max(map(night,D)) for D in days.values())/len(days)
                T=nt*max(0,1-2*u);q=ramp(n,4,8)
                s=e*Nn*(.25*max(h,T)+.25*T*(1+h*q));d=dict(h=h,T=T,q=q,u=u)
            if best[1] is None or s>best[0] or (s==best[0] and n>len(best[1])):best=(s,W,dict(d,e=e,N=Nn))
        if z.o['series']=='best':U={x.id for x in best[1]} if best[1] else set()
        return best,U
    def k5(z,o):
        L=z.vis(z.pair[o.s,o.r]);best=0.;U=set();bf=0
        for th in (50000,100000,200000,500000,1000000):
            m=lambda x:ramp(x.a/100/th,.94,.95) if x.a<th*100 else 0.
            if m(o)<=0:continue
            Q=[x for x in L if m(x)>0]
            for W in z.windows(o,Q,24*H):
                tot=sum(x.a for x in W)/100
                if z.o['k5count']=='sum':n=sum(map(m,W));e=ramp(n,2,3)*ramp(tot,50000,100000)
                else:n=len(W);e=ramp(n,2,3)*min(map(m,W))*ramp(tot,50000,100000)
                if e<=0:continue
                U|={x.id for x in W}
                pre=[q for q in L if q.t<W[0].t];f=ramp(n,3,5)+(not z.prev(o.s,o.r,W[0].t,tot*100,tot*100))
                sim=[q for q in pre if abs(q.a-o.a)<=.2*o.a]
                if z.o.get('k5ctr')=='band':sim=[q for q in pre if m(q)>0]
                c=.5 if len({q.d for q in sim})>=2 and W[0].t-min(q.t for q in sim)>=14*DAY else 1.
                s=(.5+.25*f/2)*e*c
                if s>best:best=s
        return best,U
    def k6(z,o,U,drop=None):
        hist=[x.a for x in z.vis(z.out[o.s]) if x.id!=o.id and x.id not in U and x is not drop]
        n=len(hist);w=min(1,n/3);h=0.
        if n:
            r=o.a/median(hist)
            if r>3:h=.5*ramp(o.a/100,50000,100000)*min(1,math.log(r/3)/math.log(10))
        c=.5 if any(o.t-q.t>=7*DAY and abs(q.a-o.a)<=.2*o.a for q in z.pair[o.s,o.r]) else 1.
        wh=w*h*c;return wh,wh+(1-w)*.45*ramp(o.a/100,250000,500000)*c
    def R(z,o,T='own',full=False):
        if o.s==o.r:return dict(R=0.,k4=0.,k6=0.,F=0,B=0,best=None,sch=[],U=set()) if full else 0.
        (s4,W,*_),U4=z.k4(o);s5,U5=z.k5(o);U=U4|U5
        kh,k6=z.k6(o,U);sch=list(z.k1(o))+list(z.k2(o))+list(z.k3(o))
        def comb(kh,k6):
            BB=lambda c:max(s5,c*max(s4,kh)+(1-c)*oplus(s4,kh))
            c0=max(z.fcover(o) if z.o['c0']=='max' else 0,z.cov3(o));B=BB(c0);best=None
            for g in sch:
                F,sup,cov=g[1:4];rho=1-(1-cov)*sup;b=BB(cov)
                v=100*max(rho*max(F,b)+(1-rho)*oplus(F,b),k6)
                if best is None or v>best[0]:best=(v,g);B=b
            v0=100*max(BB(c0),k6)
            if best is None or z.o['base']=='always' and v0>best[0]:best=(v0,None)
            return best,B
        (r,g),B=comb(kh,k6)
        if not full:return r
        return dict(R=r,k4=s4,k6=k6,kh=kh,k5=s5,B=B,F=g[1] if g else 0,best=g,sch=sch,U=U,comb=comb)
    def unstable(z,o,x):
        hist=[q for q in z.vis(z.out[o.s]) if q.id!=o.id and q.id not in x['U']]
        if len(hist)<=3 or x['sch'] or x['k4']>0 or x['k5']>0:return False
        lv=lambda r:(r>=40)+(r>=70)
        base=x['R'] if z.o['markr']=='R' else 100*x['k6']
        for d in hist:
            kh,k6=z.k6(o,x['U'],d);v=x['comb'](kh,k6)[0][0] if z.o['markr']=='R' else 100*k6
            if lv(v)!=lv(base):return True
        return False
    def linked(z,o):
        if o.s==o.r:return False
        for x in z.inn[o.s]:
            g=o.t-x.t
            if 12*H<=g<=14*DAY and x.a>=100000*100 and .9*x.a<=o.a<=x.a:
                so=sum(q.a for q in z.out[o.s] if x.t<q.t<o.t);si=sum(q.a for q in z.inn[o.s] if x.t<q.t<o.t)
                if (so+si if z.o['linksum'] else max(so,si))<=.1*x.a:return True
        return False
    def context(z,X):
        inc=defaultdict(list);sch=defaultdict(set)
        for o in z.ops:
            x=X[o.id];s=0;K=set()
            for g in x['sch']:
                sch[o.r].add(o.id)
                if g[0]=='K1' and o is g[4][-1] or g[0]=='K2' and o is g[4][-1] or g[0]=='K3' and all(o.id!=y.id for y in g[4]):
                    if g[1]>s:s=g[1]
                    K.add(g[0])
            if x['k5']>0:sch[o.r].add(o.id);s=max(s,x['k5']);K.add('K5')
            if s>0 and z.fshare(o,z.o['ctxh']*H)[0]<.8:inc[o.r].append((o,s,K))
        res={}
        for a,L in inc.items():
            f=float(len({o.s for o,_,_ in L})>=2 or any('K2' in K for *_,K in L))
            I=z.inn[a]
            if len(I)>=3:
                f+=ramp(sum(y.a for y in I if y.id in sch[a])/sum(y.a for y in I),.5,.9)
            f+=z.new(a,max(o.d for o,_,_ in L))
            res[a]=100*(.25+.5*f/3)*min(1,max(s for _,s,_ in L)/.75)
        return res
    def run(z,moment=True):
        z.setT(None);X={o.id:z.R(o,full=True) for o in z.ops};z.X=X
        marks=[(o.id,k) for o in z.ops for k,v in(('linked_inflow',z.linked(o)),('unstable_level',z.unstable(o,X[o.id]))) if v]
        ctx=z.context(X);mo={};z.XM={}
        if moment:
            for o in z.ops:
                z.setT(o.t);z.XM[o.id]=x=z.R(o,full=True);mo[o.id]=x['R']
            z.setT(None)
        for o in z.all:
            if o.s==o.r:X[o.id]=z.R(o,full=True);mo[o.id]=0.
        own={}
        for o in z.ops:own[o.s]=max(own.get(o.s,0),mo.get(o.id,0))
        return X,mo,own,ctx,marks
def load(p='transactions.csv'):
    return [mk(r['transaction_id'],datetime.fromisoformat(r['timestamp']),r['sender_account'],r['receiver_account'],r['amount'],int(r['sender_account_age_days']) if r['sender_account_age_days'] else None) for r in csv.DictReader(open(p,encoding='utf-8-sig'))]
if __name__=='__main__':
    ops=load();z=M(ops);X,mo,own,ctx,marks=z.run()
    with open('tx9f.csv','w',newline='') as f:
        w=csv.writer(f);w.writerow('transaction_id retro moment k4 k6'.split())
        for o in ops:w.writerow([o.id,repr(X[o.id]['R']),repr(mo[o.id]),repr(X[o.id]['k4']),repr(X[o.id]['k6'])])
    accs=sorted({o.s for o in ops}|{o.r for o in ops})
    with open('acc9f.csv','w',newline='') as f:
        w=csv.writer(f);w.writerow(['account','own','context'])
        for a in accs:w.writerow([a,repr(own[a]) if a in own else '',repr(ctx.get(a,0.))])
    with open('marks9f.csv','w',newline='') as f:
        w=csv.writer(f);w.writerow(['transaction_id','mark']);w.writerows(marks)
    from collections import Counter
    L=lambda v:'Low' if v<40 else 'Med' if v<70 else 'High'
    print('retro',Counter(L(x['R']) for x in X.values()));print('moment',Counter(L(v) for v in mo.values()))
    print('own',Counter(L(v) for v in own.values()),'none',len(accs)-len(own))
    print('ctx',Counter(L(v) for v in ctx.values()),len(ctx),sorted(Counter(round(v,2) for v in ctx.values()).items()))
    print('total',Counter(L(max(own.get(a,0),ctx.get(a,0))) for a in accs if a in own or a in ctx),'none',sum(a not in own and a not in ctx for a in accs))
    print('retro nonzero',sum(x['R']>0 for x in X.values()),Counter(round(x['R'],2) for x in X.values()).most_common(12))
    print('marks',Counter(m for _,m in marks))
    for k in('K1','K2','K3'):print(k,sum(any(g[0]==k for g in x['sch']) for x in X.values()),end=' ')
    print('K4 ops',sum(x['k4']>0 for x in X.values()),'K5',sum(x['k5']>0 for x in X.values()),'K6',sum(x['k6']>0 for x in X.values()))
