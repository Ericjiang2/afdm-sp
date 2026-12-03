"""Unseal and compare the three signals (citation group, funnel shape, Eric's label). Run only after labels_eric.md is committed."""
import json, re
from math import comb

sealed = json.load(open('sealed.json'))['papers']
funnel = {k: v for k, v in json.load(open('funnel.json')).items() if k != '_note'}
eric = {m.group(1): m.group(2) for m in re.finditer(r'^\| (\d+) \| (愿署名|不愿) \|', open('labels_eric.md').read(), re.M)}
SCORE = {'像A': 2, '边缘': 1, '卡住': 0}


def auc(pos, neg):  # P(score_high > score_low) + 0.5 ties
    return sum((p > q) + 0.5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))


def fisher_one_sided(a, b, c, d):  # P(X >= a) for 2x2 [[a,b],[c,d]], hypergeometric
    r1, c1, n = a + b, a + c, a + b + c + d
    return sum(comb(c1, x) * comb(n - c1, r1 - x) for x in range(a, min(r1, c1) + 1)) / comb(n, r1)


def report(keys, tag):
    hi = [k for k in keys if sealed[k]['group'] == 'high']
    lo = [k for k in keys if sealed[k]['group'] == 'low']
    print(f'\n== {tag}: n={len(keys)} (high {len(hi)}, low {len(lo)})')
    for s in ('像A', '边缘', '卡住'):
        print(f'  funnel {s}: high {sum(funnel[k]["shape"] == s for k in hi)}, low {sum(funnel[k]["shape"] == s for k in lo)}')
    print(f'  funnel AUC (high>low) = {auc([SCORE[funnel[k]["shape"]] for k in hi], [SCORE[funnel[k]["shape"]] for k in lo]):.2f}')
    a = sum(eric[k] == '愿署名' for k in hi); c = sum(eric[k] == '愿署名' for k in lo)
    print(f'  Eric 愿署名: high {a}/{len(hi)}, low {c}/{len(lo)}; one-sided Fisher p = {fisher_one_sided(a, len(hi) - a, c, len(lo) - c):.3f}')
    fa = sum(funnel[k]['shape'] == '像A' for k in hi); fc = sum(funnel[k]['shape'] == '像A' for k in lo)
    print(f'  funnel 像A vs rest: one-sided Fisher p = {fisher_one_sided(fa, len(hi) - fa, fc, len(lo) - fc):.3f}')
    for s in ('像A', '边缘', '卡住'):
        ks = [k for k in keys if funnel[k]['shape'] == s]
        print(f'  Eric 愿署名 among funnel {s}: {sum(eric[k] == "愿署名" for k in ks)}/{len(ks)}')


keys = sorted(sealed, key=int)
print('per paper: #, group, rate, cites, holdout, funnel, eric, recognized')
for k in keys:
    s = sealed[k]
    print(f'  {k:>2} {s["group"]:4} {s["rate"]:6.2f} {s["cited_by_count"]:4} {"H" if s["holdout"] else " "} '
          f'{funnel[k]["shape"]} {eric[k]} {"R" if funnel[k]["recognized"] else ""}')
report([k for k in keys if not sealed[k]['holdout']], 'fit set (non-holdout)')
report([k for k in keys if sealed[k]['holdout']], 'holdout')
report(keys, 'all 30')
report([k for k in keys if not funnel[k]['recognized']], 'all minus recognized')
