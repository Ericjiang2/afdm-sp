"""Post-hoc (not pre-registered, written after unsealing): use Eric's confidence and reason tags, not just the binary label."""
import json, re
from collections import Counter

sealed = json.load(open('sealed.json'))['papers']
funnel = {k: v for k, v in json.load(open('funnel.json')).items() if k != '_note'}
rows = {}
for line in open('labels_eric.md'):
    m = re.match(r'^\| (\d+) \| (愿署名|不愿) \| ([^|]*)\| ([^|]*)\| ([^|]*)\|', line)
    if m:
        rows[m.group(1)] = dict(label=m.group(2), conf=m.group(3).strip(),
                                plus=[t for t in m.group(4).strip().split('；') if t],
                                minus=[t for t in m.group(5).strip().split('；') if t])
# ordinal: 很确定愿 3 > 一般愿 2 > 拿不准(either) 1 > 不愿(一般/很确定) 0
def ordinal(r):
    if r['conf'] == '拿不准':
        return 1
    return {'愿署名': 3 if r['conf'] == '很确定' else 2, '不愿': 0}[r['label']]
def auc(pos, neg):
    return sum((p > q) + 0.5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))
SC = {'像A': 2, '边缘': 1, '卡住': 0}
for tag, keys in (('all 30', list(rows)), ('minus recognized', [k for k in rows if not funnel[k]['recognized']])):
    hi = [k for k in keys if sealed[k]['group'] == 'high']; lo = [k for k in keys if sealed[k]['group'] == 'low']
    print(f'\n== {tag}')
    print('  Eric ordinal AUC (high>low):', round(auc([ordinal(rows[k]) for k in hi], [ordinal(rows[k]) for k in lo]), 2))
    net = lambda k: len(rows[k]['plus']) - len(rows[k]['minus'])
    print('  Eric net-reasons AUC:', round(auc([net(k) for k in hi], [net(k) for k in lo]), 2))
    for lvl in (3, 2, 1, 0):
        ks = [k for k in keys if ordinal(rows[k]) == lvl]
        print(f'  ordinal {lvl}: n={len(ks)} high={sum(sealed[k]["group"] == "high" for k in ks)} papers={ks}')
print('\n== reason tags: count in high / low (all 30)')
cnt = {'high': Counter(), 'low': Counter()}
for k, r in rows.items():
    cnt[sealed[k]['group']].update(r['plus'] + r['minus'])
for t in sorted(set(cnt['high']) | set(cnt['low']), key=lambda t: -(cnt['high'][t] + cnt['low'][t])):
    print(f'  {cnt["high"][t]:2} / {cnt["low"][t]:2}  {t}')
print('\n== Eric ordinal vs funnel shape (all 30): AUC 像A vs 卡住 =',
      round(auc([ordinal(rows[k]) for k in rows if funnel[k]['shape'] == '像A'],
                [ordinal(rows[k]) for k in rows if funnel[k]['shape'] == '卡住']), 2))
