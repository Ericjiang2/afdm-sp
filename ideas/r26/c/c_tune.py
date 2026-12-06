#!/usr/bin/env python3
"""R1 调参：开发种子（901，与正式种子不同）上扫 S 的参数网格，按 S 臂在给定 SNR 点上的错帧总数选最优。"""
import sys, json, itertools, numpy as np
import c_bench as B
GRID = {'c1': (dict(Lw=[18, 32, 48, 64, 80], lam=[0.02, 0.2, 1.0, 3.0]), [6.0, 6.5, 7.0], ['S']),
        'c2': (dict(tau_a=[2.0, 4.0, 6.0, 10.0], kap=[0.3, 1.0, 3.0]), [5.0, 5.5, 6.0], ['S', 'C']),
        'c3': (dict(kap=[3.0, 6.0, 12.0], K=[4, 5, 6], nsm=[1, 4], kap2=[4.0, 8.0, 16.0], kapb=[3.0, 6.0, 12.0]), [7.0, 8.0, 9.0, 12.0], ['Sa', 'Sb', 'C'])}
s = sys.argv[1]; frames = int(sys.argv[2]); grid, snrs, arms = GRID[s]
if len(sys.argv) > 3: grid = {**grid, **json.loads(sys.argv[3])}
B._job((s, None, [])); rows = []
for vals in itertools.product(*grid.values()):
    p = {**B.DEF[s], **dict(zip(grid.keys(), vals))}
    cfg = dict(seed=901, frames=frames, rounds=4, snrs=snrs, params=p)
    if s == 'c2': cfg['calib'] = [float(x) for x in B.c2_calib(cfg)]
    ne = B.run(s, cfg, 10).sum(0)
    rows.append((dict(zip(grid.keys(), vals)), {a: int(ne[:, B.ARMS[s].index(a)].sum()) for a in arms}))
    print(rows[-1], flush=True)
json.dump({'_argv': sys.argv, '_config': dict(setting=s, seed=901, frames=frames, snrs=snrs, grid=grid), 'rows': rows}, open(f'c_tune_{s}.json', 'w'))
for a in arms: print('best', a, min(rows, key=lambda r: r[1][a]))
