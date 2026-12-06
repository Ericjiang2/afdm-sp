#!/usr/bin/env python3
"""读数脚本：照 criterion.md §3 的读法和 c_predictions.md 写死的阈值（1.0 dB / 5.0×）判命中。"""
import sys, json, numpy as np
THR_DB, THR_X = 1.0, 5.0
def cross(fer, snrs, n):
    f = np.log10(np.maximum(fer, 0.5 / n))
    for i in range(len(snrs) - 1):
        if f[i] >= -1 > f[i + 1]: return snrs[i] + (snrs[i + 1] - snrs[i]) * (f[i] + 1) / (f[i] - f[i + 1])
    return None
def read(path, sarms=('S',), verbose=True):
    J = json.load(open(path)); snrs = np.array(J['snrs']); n = J['nframes']; arms = J['arms']
    E = {a: np.array([[c == '1' for c in s] for s in J['err_bits'][a]]) for a in arms}      # [snr, frame]
    def stats(idx):
        x = {a: cross(E[a][:, idx].mean(1), snrs, len(idx)) for a in arms}
        cand = [a for a in sarms if x[a] is not None]
        s = min(cand, key=lambda a: x[a]) if cand else sarms[0]
        return x, s
    allidx = np.arange(n); x, s = stats(allidx); out = {'snr_at_0.1': x, 'S_arm': s}
    fer = {a: E[a].mean(1) for a in arms}; top = snrs >= snrs[-1] - 6
    if x['U'] is None: out['verdict'] = '上界塌了，不命中'
    elif x[s] is None or not np.any(fer[s][top] < 0.1):
        fl = lambda a: np.maximum(fer[a][-2:], 0.5 / n)
        r1, r2 = fl(s) / fl('U'), fl(s) / fl('C')
        out.update(mode='地板', ratio_S_U=r1.tolist(), ratio_S_C=r2.tolist())
        out['hit'] = bool(np.all(r1 >= THR_X) and np.all(r2 >= THR_X) and np.all(fer['U'][-2:] <= 0.1))
    else:
        rng = np.random.default_rng(5); bs = []
        for _ in range(300):
            xb, sb = stats(rng.integers(0, n, n))
            if None not in (xb[sb], xb['U'], xb['C']): bs.append((xb[sb] - xb['U'], xb[sb] - xb['C']))
        bs = np.array(bs); ci = np.percentile(bs, [2.5, 97.5], axis=0).T.tolist()
        m, net = x[s] - x['U'], x[s] - x['C']
        out.update(mode='性能', margin_S_U_dB=m, net_S_C_dB=net, ci95_margin=ci[0], ci95_net=ci[1], hit=bool(m >= THR_DB and net >= THR_DB))
        if x.get('D') is not None: out['D_minus_U_dB'] = x['D'] - x['U']
    if verbose:
        print(path); print('snr ', ' '.join(f'{a[:9]:>9}' for a in arms))
        for i, sn in enumerate(snrs): print(f'{sn:4.1f} ', ' '.join(f'{fer[a][i]:9.4f}' for a in arms))
        print(json.dumps(out, ensure_ascii=False, default=lambda v: None if v is None else float(v)))
    return out
if __name__ == '__main__':
    read(sys.argv[1], tuple(sys.argv[2].split(',')) if len(sys.argv) > 2 else ('S',))
