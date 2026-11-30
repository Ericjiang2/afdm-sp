"""Draw the blind labelling sample for calibrating the GATES.md A tier (funnel v3, task 11-30-funnel-v3-cleanup).

Random sample (fixed seed) of TWC / TCOM / TSP papers from the last 12 months whose title or abstract matches the
funnel's open directions. Output: a label sheet with title, venue, date, DOI and abstract only -- no gate numbers and no
funnel readouts, so the labeller (Eric) judges "would sign / would not" before any threshold is written.
Usage: python3 sample_v3.py --n 30 --seed 20261130 --out label_sheet.md
"""
import argparse, json, sys, urllib.parse, urllib.request
from datetime import date, timedelta

SOURCES = {'S63459445': 'IEEE TWC', 'S196647941': 'IEEE TCOM', 'S168680287': 'IEEE TSP'}
# v1 (generic satellite/ISAC words) drew mostly network-layer and security papers, which would turn the label into a
# scope verdict; narrowed to physical-layer transceiver work before any labelling.
TOPICS = ('("delay-Doppler" OR "doubly dispersive" OR "doubly selective" OR AFDM OR OTFS OR "channel prediction" OR '
          '"channel aging" OR "high mobility") AND (estimation OR detection OR equalization OR precoding OR waveform '
          'OR receiver)')


def fetch(n, seed, since):
    flt = (f'primary_location.source.id:{"|".join(SOURCES)},from_publication_date:{since},'
           f'title_and_abstract.search:{TOPICS},type:article')
    url = ('https://api.openalex.org/works?' + urllib.parse.urlencode(
        {'filter': flt, 'sample': n, 'seed': seed, 'per_page': n,
         'select': 'doi,title,publication_date,primary_location,abstract_inverted_index'}))
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)['results'], url


def abstract(inv):
    if not inv:
        return '(OpenAlex 无摘要，请点 DOI 看)'
    words = sorted((i, w) for w, idx in inv.items() for i in idx)
    return ' '.join(w for _, w in words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=30)
    ap.add_argument('--seed', type=int, default=20261130)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    since = (date.today() - timedelta(days=365)).isoformat()
    works, url = fetch(a.n, a.seed, since)
    if len(works) < a.n:
        sys.exit(f'only {len(works)} works returned for n={a.n}; widen TOPICS or the window')
    lines = ['# A 档校准盲标表（v3）', '',
             f'抽样：OpenAlex，seed={a.seed}，n={a.n}，{since} 起，TWC/TCOM/TSP，主题词见 `sample_v3.py`。',
             f'查询：`{url}`', '',
             '每篇只看标题、摘要，需要时点 DOI 看主图。在「标注」填 `愿署名` 或 `不愿`，可加一句理由；',
             '「标注时间」填当天日期。不要看漏斗卡片或门槛文件。', '']
    for k, w in enumerate(works, 1):
        src = SOURCES.get((w.get('primary_location') or {}).get('source', {}).get('id', '').rsplit('/', 1)[-1], '?')
        lines += [f'## {k}. {w["title"]}', f'- {src} · {w["publication_date"]} · {w["doi"]}',
                  f'- 摘要：{abstract(w.get("abstract_inverted_index"))}', '- 标注：', '- 理由：', '']
    lines += ['标注时间：', '']
    open(a.out, 'w', encoding='utf-8').write('\n'.join(lines))
    print(f'{a.out}: {len(works)} papers')


if __name__ == '__main__':
    main()
