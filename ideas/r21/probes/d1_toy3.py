import time, d1_toy2 as T
t0=time.time()
for M,kmh,rel,ds in ((4,350,0,300e-9),(4,120,0,300e-9)):
    grid=[(False,J,q) for J in (7,9) for q in (8,10,12)]+[(True,Q,q) for Q in ((4,5) if kmh==350 else (3,4)) for q in (8,10,12)]
    o=T.run(M,kmh,rel,ds,[25,22],2,2112032,grid)
    print(f"M={M} {kmh} km/h aligned ds {ds*1e9:.0f} ns INR 25/22: RIDGE {o['RIDGE'][0]:.2f} {o['RIDGE'][1]}  SEP {o['SEP'][0]:.2f} {o['SEP'][1]}  LOC {o['LOC'][0]:.2f}  [{time.time()-t0:.0f}s]",flush=True)
