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

远程计算用 deinlab，按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_f_r22/，tmux 会话名以 g_funnel_f_r22 开头。本轮另有四个 Gemini runner 同时跑（分工见 round-22.md），你主攻性能和贴近上界两行；共用这台机器，你同时最多用 20 核。

产出提交到 runner-f：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r22/fable_summary.md，末尾写一段规则别扭处。不 push。
```

## Gemini 四条线（Eric 12-04 加开，与 f 同时跑）

按账本分工：第 21 轮量到性能行在对手配满后只剩 0.1–1.0 dB，把人力摊到别的账本，也免得五个 runner 撞题。工作树和分支沿用 g/h/k/m，旧角色作废。主账本只是出发点，不是围栏；神经摊销和紧界两行没分配，谁碰到谁做。

| runner | 模型 | 主账本（GATES §4） | 为什么 |
|---|---|---|---|
| f | Fable | 性能、贴近上界 | 已发 |
| g | Neon xhigh | 传统算力 | 有快裁判（同机计时、同精度），适合多轮迭代 |
| h | Carbon high | 地板倍数、硬件损伤（功放、量化、相噪） | 先要建物理模型；低位量化第 15 轮测过，先看否定台账 |
| k | Carbon high | 跨层倒挂、去先验、省开销 | 开放式找题 |
| m | Carbon high | 检出率（感知与检测，等虚警） | ISAC 要通信和感知双指标，题面要先想清楚 |

四个 Gemini runner 用同一段提示，各自在自己的工作树里启动：

```text
你是 idea 漏斗第 22 轮的一个 Gemini runner，约 8 小时。你所在的工作树是 afdm-funnel-<x>，你就是 runner <x>（分支 runner-<x>）。同时在跑的还有 runner f（Fable）和另外三个 Gemini runner。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-22.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
然后提交。读 GATES.md、FUNNEL.md、LESSONS.md、dropped.md，再看 round-22.md 的分工表找到你的主账本。

目标：找出能过 A 档的 idea（中上 Trans 一类）。主要在你的主账本里找题，卡片记这一账本；顺手碰到别的账本的好题也可以做，在 runs 里写明。选什么题、怎么做、做多深由你判断。跨家族评审用 codex exec（gpt-6.2-sol，只读模式）。用满时间；只有协议的停轮条件满足时才提前结束。停放卡和旧判决线索本轮不动。

deinlab 按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_<x>_r22/，tmux 会话名以 g_funnel_<x>_r22 开头。五个 runner 共用这台机器，你同时最多用 20 核；用 GPU 前先看 nvidia-smi。

产出提交到 runner-<x>：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数），小结写进 ideas/r22/<x>_summary.md，末尾写一段规则别扭处。不 push。
```
