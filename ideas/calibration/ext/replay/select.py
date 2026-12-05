"""Select positives and controls from the calibration pool per PROTOCOL.md, shuffle, split into two blind batches."""
import json
import random
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
SEED = 20261205
SURE = {"很确定", "一般"}

sealed = json.loads((EXT / "sealed.json").read_text(encoding="utf-8"))["papers"]
labels = {}
for line in (EXT / "labels_eric.md").read_text(encoding="utf-8").splitlines():
    m = re.match(r"\|\s*(\d+)\s*\|\s*(\S+)\s*\|\s*(\S+)\s*\|", line)
    if m:
        labels[m.group(1)] = (m.group(2), m.group(3))

sheet = (EXT / "sheet.md").read_text(encoding="utf-8")
meta = {}
for m in re.finditer(r"^## (\d+)\. (.+)\n- (.+?) · (\d{4})-\d\d-\d\d · (\S+)", sheet, re.M):
    meta[m.group(1)] = {"title": m.group(2).strip(), "venue": m.group(3).strip(),
                        "year": m.group(4), "doi": m.group(5)}

assert len(sealed) == len(labels) == len(meta) == 30, (len(sealed), len(labels), len(meta))

picked = []
for pid, s in sealed.items():
    label, sure = labels[pid]
    if sure not in SURE:
        continue
    if s["group"] == "high" and label == "愿署名":
        picked.append((pid, "positive"))
    elif s["group"] == "low" and label == "不愿":
        picked.append((pid, "control"))

rng = random.Random(SEED)
rng.shuffle(picked)
half = (len(picked) + 1) // 2
selection = []
for i, (pid, role) in enumerate(picked):
    selection.append({"pool_id": pid, "role": role, "batch": 1 if i < half else 2,
                      "blind_id": f"P{i + 1:02d}", **meta[pid]})

(HERE / "selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=1), encoding="utf-8")
for b in (1, 2):
    rows = [s for s in selection if s["batch"] == b]
    lines = ["## 本批论文", ""]
    lines += [f"- {s['blind_id']}: {s['title']} ({s['venue']}, {s['year']}) {s['doi']}" for s in rows]
    (HERE / f"batch_{b}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

print({r: sum(s["role"] == r for s in selection) for r in ("positive", "control")},
      {b: sum(s["batch"] == b for s in selection) for b in (1, 2)})
