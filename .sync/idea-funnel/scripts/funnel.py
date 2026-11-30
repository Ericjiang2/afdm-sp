#!/usr/bin/env python3
"""Idea funnel helper (protocol: ../SKILL.md). Cards are the only source of truth; BOARD.md is generated.

  python3 funnel.py init  <funnel dir> --project NAME
  python3 funnel.py new   <funnel dir> --title T --anchor A|B|C|D [--parent ID] [--runner c] [--generator MODEL] [--track core|adjacent|explore|pit]   (prints the new card path)
  python3 funnel.py board <funnel dir>                                (validate cards, rewrite BOARD.md; exit 1 on errors)
  python3 funnel.py import <funnel dir> --src <cards dir from elsewhere>   (copy cards, keep local eric: marks)
"""
import argparse, datetime, json, re, sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
FIELDS = ('id', 'title', 'layer', 'status', 'anchor_type', 'value', 'next_cost', 'eric', 'updated')
ALLOWED = dict(layer={'L0', 'L1', 'L2', 'L3', 'L4'}, status={'active', 'killed', 'parked', 'promoted'},
               anchor_type={'A', 'B', 'C', 'D'}, value={'0', '1', '2', '3'})
TRACKS = {'core', 'adjacent', 'explore', 'pit'}   # optional field; see SKILL.md 'Tracks'
SECTIONS = ('## 问题（一句话）', '## 白话与类比', '## 锚点（出处）', '## 去壳三句', '## 最接近的已有工作',
            '## 价值与代价', '## 筛选记录')


def today():
    return datetime.date.today().isoformat()


def _check_title(title):
    t = title.strip()
    cjk = len(re.findall(r'[\u4e00-\u9fff]', t))
    if len(t) > 32 or cjk > 26:
        return f'title too long (len={len(t)}<=32, cjk={cjk}<=26): write plain Chinese ("场景+改什么+解决什么") without jargon piles'
    return ''


def parse(path):
    text = path.read_text(encoding='utf-8')
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not m:
        return None, text, ['no frontmatter']
    meta = {}
    for line in m.group(1).splitlines():
        key, _, val = line.partition(':')
        meta[key.strip()] = val.strip()
    errors = [f'missing field {f}' for f in FIELDS if f not in meta]
    errors += [f'{k}={meta[k]!r} not in {sorted(v)}' for k, v in ALLOWED.items() if k in meta and meta[k] not in v]
    if meta.get('track') and meta['track'] not in TRACKS:
        errors.append(f"track={meta['track']!r} not in {sorted(TRACKS)}")
    errors += [f'missing section {s}' for s in SECTIONS if s not in text]
    if meta.get('parent') and not (path.parent / f"{meta['parent']}.md").exists():
        errors.append(f'parent {meta["parent"]} not found')
    if meta.get('id') and meta['id'] != path.stem:
        errors.append(f'id {meta["id"]} does not match file name')
    if meta.get('status') == 'active' and meta.get('layer') in ('L0', 'L1', 'L2'):
        terr = _check_title(meta.get('title', ''))
        if terr:
            errors.append(terr)
    if meta.get('status') == 'active' and meta.get('layer') == 'L2' and 'cross-model review' in meta.get('next_cost', '') and meta.get('track') != 'pit':
        funnel_dir = path.parent.parent
        jpaths = re.findall(r'(?:ideas/)?l2/[A-Za-z0-9_./-]+\.json', text.split('## 筛选记录', 1)[-1])
        spaths = [p for p in jpaths if 'summary' in Path(p).name] or jpaths
        if not spaths:
            errors.append('cross-model review blocked: no ideas/l2/.../*.json result file cited in ## 筛选记录')
        else:
            rel = spaths[-1]
            cand = (funnel_dir.parent / rel) if rel.startswith('ideas/') else (funnel_dir / rel)
            if not cand.is_file():
                errors.append(f'cross-model review blocked: cited JSON {rel} not found')
            else:
                try:
                    v = (json.loads(cand.read_text(encoding='utf-8')).get('verdicts') or {})
                except Exception as exc:
                    errors.append(f'cross-model review blocked: invalid JSON in {cand.name} ({exc})')
                    v = None
                if v is not None and v.get('PASS_PRIMARY') is not True:
                    errors.append(f"cross-model review blocked: {cand.name} verdicts.PASS_PRIMARY={v.get('PASS_PRIMARY')!r} (must be true; set status to killed or parked)")
    return meta, text, errors


def last_log(text):
    lines = [l for l in text.split('## 筛选记录', 1)[-1].splitlines() if l.startswith('- ')]
    return lines[-1][2:] if lines else ''


def section(text, heading):
    """Body of one '## ' section, stripped."""
    parts = text.split(heading, 1)
    return parts[1].split('\n## ', 1)[0].strip() if len(parts) == 2 else ''


def init(d, project):
    (d / 'cards').mkdir(parents=True, exist_ok=True)
    if not (d / 'FUNNEL.md').exists():
        (d / 'FUNNEL.md').write_text((SKILL / 'templates/FUNNEL.md').read_text(encoding='utf-8').replace('{project}', project),
                                     encoding='utf-8')
    if not (d / 'runs.md').exists():
        (d / 'runs.md').write_text('# Runs（每次运行一行：日期、工具/模型、各层数量、淘汰数、丢弃的草稿）\n', encoding='utf-8')
    board(d)


def new(d, title, anchor, parent='', runner='', generator='', track=''):
    terr = _check_title(title)
    if terr:
        sys.exit(terr)
    stamp = datetime.date.today().strftime('%Y%m%d')
    tpl = (SKILL / 'templates/card.md').read_text(encoding='utf-8')
    for n in range(1, 1000):
        path = d / 'cards' / f'I-{stamp}-{runner}{n:02d}.md'   # runner letter keeps parallel runs from colliding
        try:
            with open(path, 'x', encoding='utf-8') as fh:    # exclusive create: parallel agents never share an id
                fh.write(tpl.format(id=path.stem, title=title, anchor_type=anchor, parent=parent, generator=generator, track=track, date=today()))
            print(path)
            return
        except FileExistsError:
            continue
    sys.exit('no free id today')


def log_lines(text):
    return [l for l in text.split('## 筛选记录', 1)[-1].splitlines() if l.startswith('- ')]


def import_cards(d, src):
    """Take cards from src (a cloud run). The incoming card wins only if its screening log contains every local line
    (it is newer); a local card with lines the incoming lacks (e.g. gated locally) is kept. A local non-empty eric:
    mark always survives."""
    added = updated = kept = 0
    for p in sorted(Path(src).glob('*.md')):
        text = p.read_text(encoding='utf-8'); dest = d / 'cards' / p.name
        if dest.exists():
            local = dest.read_text(encoding='utf-8')
            mine, theirs = log_lines(local), log_lines(text)
            if not set(mine) <= set(theirs):
                kept += 1
                if not set(theirs) <= set(mine):
                    print(f'conflict, kept local: {p.name} (both sides have new screening lines; check by hand)')
                continue
            mark = re.search(r'^eric:(.*)$', local, re.M)
            if mark and mark.group(1).strip():
                text = re.sub(r'^eric:.*$', f'eric:{mark.group(1)}', text, count=1, flags=re.M)
            if local == text:
                continue
            updated += 1
        else:
            added += 1
        dest.write_text(text, encoding='utf-8')
    print(f'import: {added} new, {updated} updated, {kept} kept local')
    board(d)


def size_problems(d):
    """Rule files over the caps registered in GATES.md §7 (1 KB = 1024 bytes); the caps live only there."""
    gates = d / 'GATES.md'
    if not gates.exists():
        return []
    text = gates.read_text(encoding='utf-8')
    caps = {name: int(kb) for name, kb in re.findall(r'(\w+\.md)\s*≤\s*(\d+)\s*KB', text)}
    out = []
    for name, kb in caps.items():
        size = (d / name).stat().st_size
        if size > kb * 1024:
            out.append(f'{name}: {size} bytes > {kb} KB cap (GATES.md §7) — delete or merge a rule')
    m = re.search(r'当轮提示（第\s*(\d+)\s*轮起）\s*≤\s*(\d+)\s*KB', text)
    if m:   # all prompt files of the latest round count together, so splitting a prompt does not dodge the cap
        first, kb = int(m.group(1)), int(m.group(2))
        rounds = {}
        for p in (d / 'prompts').glob('round-*.md'):
            r = re.match(r'round-(\d+)', p.name)
            if r and int(r.group(1)) >= first:
                rounds.setdefault(int(r.group(1)), []).append(p)
        if rounds:
            n = max(rounds)
            size = sum(p.stat().st_size for p in rounds[n])
            if size > kb * 1024:
                names = ', '.join(sorted(p.name for p in rounds[n]))
                out.append(f'round {n} prompts ({names}): {size} bytes > {kb} KB cap (GATES.md §7)')
    return out


def board(d):
    over = size_problems(d)
    if over:
        print('\n'.join(over), file=sys.stderr)
        sys.exit(1)
    cards, bad = [], []
    for p in sorted((d / 'cards').glob('*.md')):
        meta, text, errors = parse(p)
        if errors:
            bad.append(f'{p.name}: ' + '; '.join(errors))
        else:
            cards.append(dict(meta, log=last_log(text), file=f'cards/{p.name}', problem=section(text, '## 问题（一句话）'),
                              plain=section(text, '## 白话与类比'), shell=section(text, '## 去壳三句')))
    if bad:
        print('\n'.join(bad), file=sys.stderr)
        sys.exit(1)

    def row(c, full=False):
        mark = f' · Eric：{c["eric"]}' if c['eric'] else ''
        mark += f' · 来自 {c["parent"]}' if c.get('parent') else ''
        mark += f' · 出题 {c["generator"]}' if c.get('generator') else ''
        mark += f' · {c["track"]}' if c.get('track') else ''
        head = f'- [{c["id"]}]({c["file"]}) {c["title"]} — {c["layer"]}，价值 {c["value"]}{mark}'
        if full:   # cards waiting for Eric: everything he needs to judge, on the board itself
            body = [f'  - 问题：{c["problem"]}', '  - 白话与类比：', *('    ' + l for l in c['plain'].splitlines()),
                    '  - 去壳三句：', *('    ' + l for l in c['shell'].splitlines()), f'  - 最近记录：{c["log"]}']
            return '\n'.join([head, *body])
        return f'{head}\n  - {c["problem"] or c["log"]}\n  - 最近：{c["log"]}'

    groups = [('前提检查：需要你定（pit，L3）', lambda c: c['status'] == 'active' and c['layer'] == 'L3' and c.get('track') == 'pit'),
              ('等你看（L3）', lambda c: c['status'] == 'active' and c['layer'] == 'L3' and c.get('track') != 'pit'),
              ('筛选中（L0–L2）', lambda c: c['status'] == 'active' and c['layer'] in ('L0', 'L1', 'L2')),
              ('停放（下一步检验超出预算）', lambda c: c['status'] == 'parked'),
              ('已晋级（转 Trellis 任务）', lambda c: c['status'] == 'promoted'),
              ('已淘汰', lambda c: c['status'] == 'killed')]
    counts = {s: sum(c['status'] == s for c in cards) for s in ('active', 'parked', 'promoted', 'killed')}
    out = [f'# 看板（自动生成，{today()}；不要手改，改卡片后运行 funnel.py board）', '',
           f'共 {len(cards)} 张：进行中 {counts["active"]}，停放 {counts["parked"]}，晋级 {counts["promoted"]}，淘汰 {counts["killed"]}。',
           '在卡片的 `eric:` 一栏写 `继续` / `停` / `改：…`，下次运行时生效。']
    for name, keep in groups:
        rows = [row(c, full=name.startswith(('等你看', '前提检查'))) for c in cards if keep(c)]
        out += ['', f'## {name}（{len(rows)}）', *(rows or ['- 无'])]
    (d / 'BOARD.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
    print(f'BOARD.md: {len(cards)} cards')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('init', 'new', 'board', 'import'))
    ap.add_argument('dir', type=Path)
    ap.add_argument('--project', default='')
    ap.add_argument('--title', default='')
    ap.add_argument('--anchor', choices=sorted(ALLOWED['anchor_type']))
    ap.add_argument('--parent', default='')
    ap.add_argument('--track', default='', choices=['', *sorted(TRACKS)])
    ap.add_argument('--generator', default='', help='model that generated the idea, e.g. claude-opus-5-5, gpt-6.2-sol')
    ap.add_argument('--runner', default='', help='one lowercase letter per parallel runner, e.g. l (local) or c (cloud)')
    ap.add_argument('--src', type=Path)
    a = ap.parse_args()
    if a.cmd == 'init':
        init(a.dir, a.project or a.dir.resolve().parent.name)
    elif a.cmd == 'new':
        if not a.title or not a.anchor:
            sys.exit('new needs --title and --anchor')
        new(a.dir, a.title, a.anchor, a.parent, a.runner, a.generator, a.track)
    elif a.cmd == 'import':
        if not a.src:
            sys.exit('import needs --src')
        import_cards(a.dir, a.src)
    else:
        board(a.dir)
