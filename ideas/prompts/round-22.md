# 第 22 轮（Eric 2026-12-04）

runner `f`，模型 Fable，工作树 `afdm-funnel-f`（分支 `runner-f`），约 8 小时。规则见 [GATES.md](../GATES.md)、[FUNNEL.md](../FUNNEL.md)，本文件不写门槛。第 21 轮只跑了 1.5 小时，Eric 定为不计入 GATES §6 的计数。

```text
你是 runner f，在 afdm-funnel-f 工作树跑 idea 漏斗第 22 轮，约 8 小时。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-22.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
然后提交。读 GATES.md、FUNNEL.md、LESSONS.md、dropped.md。

目标同上一轮：找出能过 A 档的 idea。你上一轮提的五条流程改动已经落地（账本建卡时写死、开轮同步 cards、dropped.md、锚点不可用、草稿可以上 deinlab 跑一次 ≤10 核分钟的探针），见 FUNNEL。选什么题、怎么做由你判断；跨家族评审用 codex exec（gpt-6.2-sol，只读模式）。

这一轮请用满时间。一个方向反复死在同一处时，换方向或换输入类型，不要停轮；只有协议的停轮条件满足时才提前结束。停放卡和旧判决线索（如 S1、S2）的复审入口还没写，本轮仍不动它们。

远程计算用 deinlab，按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_f_r22/，tmux 会话名以 g_funnel_f_r22 开头。

产出提交到 runner-f：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r22/fable_summary.md，末尾写一段规则别扭处。不 push。
```
