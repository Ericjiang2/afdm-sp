import numpy as np, math, time
t0=time.time(); rng=np.random.default_rng(2)
lmax,kmax=5,7
def paths(P):
    while True:
        l=rng.integers(0,lmax+1,P); k=rng.integers(-kmax,kmax+1,P)
        if len({(a,b) for a,b in zip(l,k)})==P: break
    pw=np.exp(-0.3*l)*rng.exponential(1.0,P); o=np.argsort(-pw); return l[o],k[o],pw[o]
def o2(M,N,dl,dk):
    a=M//math.gcd(M,dl%M) if dl%M else 1; b=N//math.gcd(N,dk%N) if dk%N else 1
    return a*b//math.gcd(a,b)
grids=[(32,16),(31,16),(32,15),(64,8),(16,32),(512,1)]
afdm=[(512,15),(509,15),(512,16),(496,15)]
def trial(K,P):
    U=[paths(P) for _ in range(K)]
    b=[rng.choice([i for i in range(K) if i!=j]) for j in range(K)]
    p=[1+int(np.argmax(U[j][2][1:]*rng.exponential(1,P-1))) for j in range(K)]
    d=[(int(U[j][0][0]-U[j][0][p[j]]), int(U[j][1][0]-U[j][1][p[j]])) for j in range(K)]
    seen=set(); out=np.zeros(len(grids)+len(afdm))
    for j0 in range(K):
        path=[]; j=j0
        while j not in path and j not in seen: path.append(j); j=b[j]
        if j in path:
            c=path[path.index(j):]; dl=sum(d[u][0] for u in c); dk=sum(d[u][1] for u in c)
            for n,(M,N) in enumerate(grids): out[n]+=1.0/o2(M,N,dl,dk)
            for n,(NA,C) in enumerate(afdm):
                S=(C*dl+dk)%NA; out[len(grids)+n]+= math.gcd(S,NA)/NA if S else 1.0
        seen.update(path)
    return out/K
for K,P in ((2,2),(3,2),(3,4)):
    r=np.mean([trial(K,P) for _ in range(6000)],axis=0)*100
    print(K,P,' '.join('%dx%d:%.2f'%(M,N,v) for (M,N),v in zip(grids,r)),'|',' '.join('A%d/C%d:%.2f'%(NA,C,v) for (NA,C),v in zip(afdm,r[len(grids):])))
print('sec %.1f'%(time.time()-t0))
