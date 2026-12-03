"""Build label_ext.html from sheet.md (English title/abstract), cards.json (plain cards) and funnel.json (locked readout).
Template adapted from ../label_template.html; never reads sealed.json."""
import json, re
from pathlib import Path

here = Path(__file__).parent
sheet = (here / 'sheet.md').read_text()
cards = json.loads((here / 'cards.json').read_text())
funnel = json.loads((here / 'funnel.json').read_text())
parts = re.split(r'\n## (\d+)\. ', sheet)[1:]
data = []
for num, body in zip(parts[0::2], parts[1::2]):
    venue, date, doi = re.search(r'- (IEEE \w+) · (\S+) · (\S+)', body).groups()
    data.append(dict(n=int(num), title=body.split('\n', 1)[0].strip(), venue=venue, date=date, doi=doi,
                     abstract=re.search(r'- 摘要：(.*)', body).group(1).strip(), f=funnel[num], **cards[num]))
assert len(data) == 30
html = (here / 'label_ext_template.html').read_text().replace(
    '/*DATA*/', json.dumps(data, ensure_ascii=False).replace('</', '<\\/'))
(here / 'label_ext.html').write_text(html)
print('wrote label_ext.html,', len(data), 'papers')
