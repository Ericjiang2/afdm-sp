"""Citation-stratified calibration sample for the GATES.md A tier (funnel v3, Eric 12-03: external signal + plain cards).

Pool: every TWC / TCOM / TSP article published 2022-01-01..2023-12-31 whose title/abstract matches the funnel topics
(same query words as ../sample_v3.py) and has an abstract. Citation rate = cited_by_count / months since publication.
Per publication year: draw at random (seed) from the top third and the bottom third of citation rate (the pool is only 74 papers, too small for quartiles), 15 high and
15 low in total (8+7 / 7+8 over the two years). Order is shuffled and 10 papers are marked holdout, both by seed.

Outputs:
  sheet.md     public: title, venue, date, DOI, abstract only -- no citations, no group, no holdout flag.
  sealed.json  doi -> group, citations, rate, holdout. Not to be read by Claude until Eric's labels are exported.
Usage: python3 sample_ext.py --seed 20261203
"""
import argparse, hashlib, json, random, urllib.parse, urllib.request
from datetime import date

SOURCES = {'S63459445': 'IEEE TWC', 'S196647941': 'IEEE TCOM', 'S168680287': 'IEEE TSP'}
TOPICS = ('("delay-Doppler" OR "doubly dispersive" OR "doubly selective" OR AFDM OR OTFS OR "channel prediction" OR '
          '"channel aging" OR "high mobility") AND (estimation OR detection OR equalization OR precoding OR waveform '
          'OR receiver)')
AS_OF = date(2026, 12, 3)


def pool():
    flt = (f'primary_location.source.id:{"|".join(SOURCES)},from_publication_date:2022-01-01,'
           f'to_publication_date:2023-12-31,title_and_abstract.search:{TOPICS},type:article,has_abstract:true')
    out, cursor = [], '*'
    while cursor:
        url = 'https://api.openalex.org/works?' + urllib.parse.urlencode(
            {'filter': flt, 'per_page': 200, 'cursor': cursor,
             'select': 'doi,title,publication_date,primary_location,abstract_inverted_index,cited_by_count'})
        req = urllib.request.Request(url, headers={'User-Agent': 'calibration-sampler'})
        with urllib.request.urlopen(req, timeout=60) as r:
            j = json.load(r)
        out += j['results']
        cursor = j['meta'].get('next_cursor') if j['results'] else None
    return out, flt


def abstract(inv):
    return ' '.join(w for _, w in sorted((i, w) for w, idx in inv.items() for i in idx))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=20261203)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    works, flt = pool()
    works = [w for w in works if w.get('doi') and w.get('abstract_inverted_index')]
    for w in works:
        y, m, _ = map(int, w['publication_date'].split('-'))
        w['rate'] = w['cited_by_count'] / ((AS_OF.year - y) * 12 + AS_OF.month - m)
    picked = []
    for year, n_hi, n_lo in (('2022', 8, 7), ('2023', 7, 8)):
        ws = sorted((w for w in works if w['publication_date'].startswith(year)), key=lambda w: w['rate'])
        q = len(ws) // 3
        picked += [(w, 'low') for w in rng.sample(ws[:q], n_lo)] + [(w, 'high') for w in rng.sample(ws[-q:], n_hi)]
        print(f'{year}: pool {len(ws)}, tercile size {q}')
    rng.shuffle(picked)
    holdout = set(rng.sample(range(len(picked)), 10))
    lines = ['# 外部校准样本（2022–2023，被引分层，组别已封存）', '',
             f'抽样：`sample_ext.py --seed {a.seed}`；OpenAlex filter `{flt}`。', '']
    sealed = {}
    for k, (w, g) in enumerate(picked, 1):
        src = SOURCES.get(w['primary_location']['source']['id'].rsplit('/', 1)[-1], '?')
        lines += [f'## {k}. {w["title"]}', f'- {src} · {w["publication_date"]} · {w["doi"]}',
                  f'- 摘要：{abstract(w["abstract_inverted_index"])}', '']
        sealed[k] = dict(doi=w['doi'], group=g, cited_by_count=w['cited_by_count'], rate=round(w['rate'], 3),
                         holdout=(k - 1) in holdout)
    open('sheet.md', 'w', encoding='utf-8').write('\n'.join(lines))
    blob = json.dumps(dict(seed=a.seed, as_of=AS_OF.isoformat(), papers=sealed), indent=1)
    open('sealed.json', 'w').write(blob)
    print(f'sheet.md: {len(picked)} papers; sealed.json md5 {hashlib.md5(blob.encode()).hexdigest()}')


if __name__ == '__main__':
    main()
