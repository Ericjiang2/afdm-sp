# 第 24 轮（Eric 2026-12-05）

规则见 [GATES.md](../GATES.md)、[FUNNEL.md](../FUNNEL.md)，本文件不写门槛。和第 22 轮比，变化有三处：
- GATES §4 性能行 A 降到 +0.50 / +0.25 dB（12-05，依据两篇被认可论文的实测）。新的性能读数按新线定样本量：CI 半宽 ≤ 0.125 dB。
- 停放卡复审按 GATES §8 的规则跑过：第 22 轮 16 张卡和 12-03 以来 50 行草稿，0 项入围，本轮没有确证跑，旧判决不动。
- 第 21–22 轮记录已并进 main；第 23 轮是校准轮，不计入 §6，本轮若仍无 A 通过，记 §6 第 2 轮。

时间：runner f（Fable）约 1 小时；四个 Gemini runner 不限时，做到你判断该停为止。

## runner f

```text
你是 runner f，在 afdm-funnel-f 工作树跑 idea 漏斗第 24 轮，约 1 小时，到点收尾。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-24.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
然后提交。读 round-24.md 开头的三处变化、GATES.md、FUNNEL.md、你自己第 21–22 轮的 runs-f.md 记录。

本轮主攻性能行。建议的起点：第 21–22 轮里你量过的战场，凡是"白送真值上界减配满对手"（GATES §3 第 3 问）落在 0.50–0.75 dB、当时按旧线放弃的，现在过得了第 3 问；挑一个最有机制可讲的，一小时内走到探针或建卡。起点只是建议，你判断别的题更值得做也可以。一小时到点就收尾，没做完的写清停在哪一步。

远程计算用 deinlab，按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_f_r24/，tmux 会话名以 g_funnel_f_r24 开头，同时最多 20 核，结束前清空远程目录（脚本和结果先提交）。跨家族评审用 codex exec（gpt-6.2-sol，只读模式）。

产出提交到 runner-f：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r24/fable_summary.md。实际运行的脚本都要提交，不留只在远程的版本。不 push。
```

## Gemini 四条线（g / h / k / m）

主账本沿用第 22 轮的分工（g 传统算力；h 地板倍数与硬件损伤；k 跨层倒挂、去先验、省开销；m 检出率）。性能行降线后，碰到性能题谁都可以做，卡片记性能账本。

四个 Gemini runner 用同一段提示，各自在自己的工作树里启动：

```text
你是 idea 漏斗第 24 轮的一个 Gemini runner，不限时：做到你判断该停为止（协议的停轮条件满足，或你判断剩下的方向不值得再做），停时在 runs 里写明理由。你所在的工作树是 afdm-funnel-<x>，你就是 runner <x>（分支 runner-<x>）。同时在跑的还有 runner f（Fable）和另外三个 Gemini runner。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-24.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
然后提交。读 round-24.md（开头的三处变化、分工）、GATES.md、FUNNEL.md、LESSONS.md、dropped.md。

目标：找出能过 A 档的 idea（中上 Trans 一类）。主要在你的主账本里找题；性能题谁都可以做。选什么题、怎么做、做多深由你判断。跨家族评审用 codex exec（gpt-6.2-sol，只读模式）。

deinlab 按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_<x>_r24/，tmux 会话名以 g_funnel_<x>_r24 开头。五个 runner 共用这台机器，你同时最多用 20 核；用 GPU 前先看 nvidia-smi。结束前清空远程目录（脚本和结果先提交）。

产出提交到 runner-<x>：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数），小结写进 ideas/r24/<x>_summary.md，末尾写一段规则别扭处。实际运行的脚本都要提交，不留只在远程的版本。不 push。
```
