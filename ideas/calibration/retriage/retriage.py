#!/usr/bin/env python3
"""Re-triage after the 12-05 A-row change (rule: RULE.md in this directory).

  python3 retriage.py pool  <ideas dir> <workdir>   # pool by metadata only; writes <workdir>/ITEMS.md, json/, pool.json, BRIEF.md
  python3 retriage.py apply <pool.json> <extracted.json> <list.md>   # mechanical entry decision from the isolated extraction
"""
import json, re, shutil, sys
from pathlib import Path

SINCE = '2026-12-03'          # A column fixed (GATES v3); earlier verdicts had no A column
ENTRY_POINT_DB = 0.50         # new A point threshold (GATES §4, 12-05)
CODES = ('size_only', 'rival_not_equipped', 'red_line', 'novelty', 'ledger_change', 'budget', 'other')

BRIEF = """# Brief: extract recorded readings (no judgement)

ITEMS.md holds {n} screened research ideas: cards (their full screening log) and dropped drafts (one table row each).
Some cards cite result files; copies are under json/ with the same relative path. Read only ITEMS.md, this file and json/.

For every item, report what its record says. Do not compute, re-derive or guess; use null when the record does not say.
Output one JSON array, nothing else, one object per item, in ITEMS.md order:

{{"id": str,
  "ledger": "performance_snr" | "other" | null,      # the ledger the record declares (SNR gap at a target error rate = performance_snr)
  "rival_equipped": true | false | null,             # does the record state the rival was fully equipped (same info, tuned, matched resources, equal feedback)?
  "readings": [{{"condition": str, "point_db": float|null, "ci_low_db": float|null, "ci_high_db": float|null,
                "vs": str}}],                         # every paired gap (dB) of the idea over its rival the record reports; vs = which rival
  "fail_codes": [one or more of {codes}],            # why the record says it was killed / parked / dropped
  "fail_text": str,                                  # the record's own words for that reason, at most 40 words
  "red_line": true | false | null}}

fail_codes: size_only = the gap was measured against the rival and judged too small; rival_not_equipped = the record says
its rival was not fully equipped; red_line = a stated red-line breach; novelty = prior work covers it; ledger_change = the
claim moved to another ledger; budget = stopped for compute or time; other = anything else (say what in fail_text).
"""


def frontmatter(text):
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    return dict((k.strip(), v.strip()) for k, _, v in (l.partition(':') for l in m.group(1).splitlines())) if m else {}


def pool(ideas, work):
    ideas, work = Path(ideas), Path(work)
    work.mkdir(parents=True, exist_ok=False)
    items, parts = [], []
    for p in sorted((ideas / 'cards').glob('*.md')):
        text = p.read_text(encoding='utf-8'); meta = frontmatter(text)
        if meta.get('status') not in ('killed', 'parked') or meta.get('updated', '') < SINCE:
            continue
        log = text.split('## 筛选记录', 1)[-1].strip()
        jsons = sorted(set(re.findall(r'(?:ideas/)?(l2/[A-Za-z0-9_./-]+\.json|r2\d/[A-Za-z0-9_./-]+\.json)', log)))
        for j in jsons:
            src = ideas / j
            if src.exists():
                (work / 'json' / j).parent.mkdir(parents=True, exist_ok=True); shutil.copy(src, work / 'json' / j)
        items.append({'id': meta['id'], 'kind': 'card', 'status': meta['status'], 'json': jsons})
        parts.append(f"## {meta['id']} (card, {meta['status']})\n\n{log}\n")
    for line in (ideas / 'dropped.md').read_text(encoding='utf-8').splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) >= 5 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', cells[0]) and cells[0] >= SINCE:
            did = f"D-{cells[0]}-{cells[1]}-{sum(i['kind'] == 'draft' for i in items) + 1:02d}"
            items.append({'id': did, 'kind': 'draft', 'row': line})
            parts.append(f"## {did} (dropped draft)\n\n{line}\n")
    (work / 'ITEMS.md').write_text('\n'.join(parts), encoding='utf-8')
    (work / 'BRIEF.md').write_text(BRIEF.format(n=len(items), codes=list(CODES)), encoding='utf-8')
    (work / 'pool.json').write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"pool: {sum(i['kind'] == 'card' for i in items)} cards, {sum(i['kind'] == 'draft' for i in items)} drafts -> {work}")


def enters(e):
    """RULE.md entry criteria 1-4."""
    points = [r['point_db'] for r in e.get('readings') or [] if r.get('point_db') is not None]
    return (e.get('ledger') == 'performance_snr' and e.get('rival_equipped') is True
            and any(x >= ENTRY_POINT_DB for x in points)
            and set(e.get('fail_codes') or []) == {'size_only'} and e.get('red_line') is not True)


def apply(pool_path, extracted_path, out):
    ids = [i['id'] for i in json.loads(Path(pool_path).read_text(encoding='utf-8'))]
    ext = json.loads(Path(extracted_path).read_text(encoding='utf-8'))
    got = [e['id'] for e in ext]
    if got != ids:
        sys.exit(f'extraction does not cover the pool in order: missing {sorted(set(ids) - set(got))}, extra {sorted(set(got) - set(ids))}')
    bad = [e['id'] for e in ext if not set(e.get('fail_codes') or []) <= set(CODES)]
    if bad:
        sys.exit(f'unknown fail_codes in {bad}')
    rows = [f"| {e['id']} | {'入围' if enters(e) else '—'} | {e.get('ledger')} | {e.get('rival_equipped')} | "
            + '; '.join(f"{r.get('point_db')} [{r.get('ci_low_db')}, {r.get('ci_high_db')}] {r.get('condition', '')}"
                        for r in e.get('readings') or []) + f" | {','.join(e.get('fail_codes') or [])} |" for e in ext]
    n_in = sum(enters(e) for e in ext)
    Path(out).write_text(f"# 复审名单（规则 RULE.md；{n_in} / {len(ext)} 入围）\n\n| 项 | 判定 | 账本 | 对手配满 | 记录的配对差 dB | 不过原因 |\n|---|---|---|---|---|---|\n"
                         + '\n'.join(rows) + '\n', encoding='utf-8')
    print(f'{n_in} of {len(ext)} enter -> {out}')


if __name__ == '__main__':
    cmd, *args = sys.argv[1:]
    {'pool': pool, 'apply': apply}[cmd](*args)
