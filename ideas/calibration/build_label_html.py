"""Build label_v3.html: English title/abstract from label_sheet.md + Claude's neutral plain-language notes (plain_v3.json)
+ field context and the post-labeling funnel readout (context_v3.json)."""
import json, re
from pathlib import Path

here = Path(__file__).parent
sheet = (here / 'label_sheet.md').read_text()
plain = json.loads((here / 'plain_v3.json').read_text())
ctx = json.loads((here / 'context_v3.json').read_text())
parts = re.split(r'\n## (\d+)\. ', sheet)[1:]
data = []
for num, body in zip(parts[0::2], parts[1::2]):
    venue, date, doi = re.search(r'- (IEEE \w+) · (\S+) · (\S+)', body).groups()
    data.append(dict(n=int(num), title=body.split('\n', 1)[0].strip(), venue=venue, date=date, doi=doi,
                     abstract=re.search(r'- 摘要：(.*)', body).group(1).strip(), **plain[num], **ctx[num]))
assert len(data) == 30 and len(plain) == 30 and len(ctx) == 31
html = (here / 'label_template.html').read_text().replace('/*DATA*/', json.dumps(data, ensure_ascii=False).replace('</', '<\\/'))
(here / 'label_v3.html').write_text(html)
print('wrote label_v3.html,', len(data), 'papers')
