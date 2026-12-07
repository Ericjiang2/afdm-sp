import numpy as np, math, time
t0=time.time()
rng=np.random.default_rng(1)
M,N,lmax,kmax=32,16,5,7
def draw_paths(P):
    # distinct (l,k), integer; exponential PDP -> BF path = strongest
    while True:
        l=rng.integers(0,lmax+1,P); k=rng.integers(-kmax,kmax+1,P)
        if len({(a,b) for a,b in zip(l,k)})==P: break
    pw=np.exp(-0.3*l)*rng.exponential(1.0,P)
    o=np.argsort(-pw); return l[o],k[o],pw[o]
def ord2(dl,dk):
    a=M//math.gcd(M,dl%M) if dl%M else 1
    b=N//math.gcd(N,dk%N) if dk%N else 1
    return a*b//math.gcd(a,b)
def trial(K,P,C,NA):
    U=[draw_paths(P) for _ in range(K)]
    # L=1: victim j cancels its strongest CTI: source beam b(j) random among others (spatial gains iid), via its strongest non-BF path p
    b=[rng.choice([i for i in range(K) if i!=j]) for j in range(K)]
    p=[1+rng.integers(0,1) if P==2 else 1+int(np.argmax(U[j][2][1:]*rng.exponential(1,P-1))) for j in range(K)]
    d=[(U[j][0][0]-U[j][0][p[j]], U[j][1][0]-U[j][1][p[j]]) for j in range(K)]
    # user cycles of j->b(j)
    seen=set(); ot=0.0; af=0.0
    for j0 in range(K):
        path=[]; j=j0
        while j not in path and j not in seen:
            path.append(j); j=b[j]
        if j in path:
            cyc=path[path.index(j):]
            dl=sum(d[u][0] for u in cyc); dk=sum(d[u][1] for u in cyc)
            ot+=1.0/ord2(dl,dk)          # cycles/(MN)
            S=(C*dl+dk)%NA
            af+=math.gcd(S,NA)/NA if S else 1.0
        seen.update(path)
    return ot/K, af/K
for K in (2,3):
    for P in (2,3,4):
        r=np.array([trial(K,P,15,512) for _ in range(20000)]); r2=np.array([trial(K,P,15,509) for _ in range(20000)])
        print(K,P,'OTFS min %.2f%%  AFDM512 %.2f%%  AFDM509 %.2f%%  (P[Delta=0] ~ %.3f)'%(100*r[:,0].mean(),100*r[:,1].mean(),100*r2[:,1].mean(),(r[:,0]>=1.0/K-1e-9).mean()))
print('sec',time.time()-t0)
