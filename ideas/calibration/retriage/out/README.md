# 复审名单产出（2026-12-05）

- 规则：[../RULE.md](../RULE.md)（提交 484ef2ff0，先于名单）。
- 候选池：`retriage.py pool` 按元数据生成，16 张卡（全为第 22 轮）、50 行草稿（`pool.json`）。
- 摘取：gpt-6.2-sol，推理强度 high，`codex exec --sandbox read-only`，工作目录在 vault 外，只含 `BRIEF.md`、
  `ITEMS.md`（池内各项的筛选记录）和引用的 JSON；日志显示它执行的 12 条命令都只读这三类文件。原样输出 `extracted.json`。
- 判定：`retriage.py apply`，结果 [list.md](list.md)：**0 / 66 入围**。账本为性能行的 4 项中，记录的配对差为 −2.0、−3.5 dB
  或没有对对手的配对差；其余 62 项账本不是性能行或记录未写。
