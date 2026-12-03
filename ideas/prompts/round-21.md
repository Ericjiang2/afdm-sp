# 第 21 轮：v3 首个正式轮（Eric 2026-12-03）

A 档尺寸已在 12-03 定下（[GATES.md](../GATES.md) §4），从本轮起，卡片按 A/S 两档判。本文件不写门槛；规则以 GATES 和 [FUNNEL.md](../FUNNEL.md) 为准。

| runner | 模型 | 工作树 / 分支 | 时间 |
|---|---|---|---|
| `f` | Fable | `afdm-funnel-f` / `runner-f` | 约 8 小时 |

第 20 轮还有未合流的项（m15b02 已知信道分支、合流登记），不影响本轮，由 Claude 另行处理。

## 给 runner f 的提示

```text
你是 runner f（Fable），在 afdm-funnel-f 工作树、runner-f 分支，跑 idea 漏斗第 21 轮，约 8 小时。

第 0 步：在 00_Inbox/AFDM-channel-estimation 目录下运行
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/BOARD.md ideas/prompts/round-21.md
然后提交（只提交这几份文件，不合并 main，不 amend，不用 git add .）。读完 GATES.md、FUNNEL.md、LESSONS.md，再动手。

目标：找到能过 A 档的 idea（中上 Trans 一类）。S 档是惊喜，能读出就照常读出，但不必为它刻意追。

你自己决定的事：
- 选什么题、从哪篇论文切入、用什么方法和工具、每张卡走多深，都由你定。
- 出题输入大致按 FUNNEL「出题输入」：约八成锚定一篇已发表的 SOTA（点名它自述的局限，说明最强对手缺哪个信息），约两成自由切口。比例可以按手感调，写进本轮小结。
- 范围和已结案、不重开的方向见 FUNNEL「目标与范围」。这之外不设题目清单。

必须守的（这几条是硬规矩，其余按你的判断）：
1. 对手按 GATES §1 配满：给同样的信息，按 R1 调参，资源配平，按 R3 给对等反馈；R2 信道要有 3GPP 或文献出处。
2. 上 deinlab 之前先答完 GATES §3 的四问。第 3 问余量不到该账本的 A 尺寸，就杀。
3. 跑 holdout 之前先提交 PRE_REG，写好开发集闸门（R5）；闸门不过，就不锁台、不跑 holdout。
4. 出口按 GATES §5。过 A 档的卡，最多再做一次预注册确证跑，然后冻结；想到的其他对照只写进局限栏。
5. 跨家族评审（第 6 步查新、第 8 步终审）用 `codex exec --sandbox read-only -m gpt-6.2-sol`，提示词从 stdin 传入。不要用 Codex MCP。
6. 不复活停放卡（停放卡复审的入围规则还没写）；按 v2 预注册判过的卡不改标。

远程计算：
- deinlab 规则照项目 CLAUDE.md：目录 /data/guoyikun/tmp/funnel_f_r21/，tmux 会话名 g_funnel_f_r21，单线程 BLAS，整机留约 16 核，跑 GPU 前先看 nvidia-smi。本机只做 ≤30 秒的估算。
- deinlab 现在要 EasyConnect VPN 才能连。如果 `ssh deinlab` 连不上，不要绕路，也不要把东西写到别的机器或目录：先做文献、卡片、本机估算和 PRE_REG；需要远程算的卡标"待 deinlab"，接着做下一张，过一阵再试。
- 跑完后删掉 scratch，大文件记下远程路径和 md5。

交付（全部提交到 runner-f；不 push）：
- 卡片写在 ideas/cards/。每张卡的第一行写明赛道和账本（GATES §4 的哪一行）。
- ideas/runs-f.md（没有就新建）：本轮一段，包括每张卡一行教训，以及 GATES §6 的健康读数（进卡数按"锚定论文 / 自由切口"分开、死因分布、死前耗时、A 通过数、S 通过数）。
- ideas/r21/fable_summary.md：每张卡一行（卡号、出口、账本、关键读数和 CI），A/S 通过项单列，没做完的写明卡在哪一步；最后写一段你觉得这一轮规则哪里别扭、哪里该改（写成规则候选，留给 Eric 定）。

结束条件：到了时间上限，或者你判断剩下的题都不值得再挖。结束前确认工作树干净、所有产出都已提交。
```

## Claude 合流（runner f 交卷后）
1. 审计 r21 的报告：原始 JSON 和报告是否一致，PRE_REG 是否早于运行，对手是否配满。
2. 过 A 的卡按 GATES §8 走前瞻检验。
3. 登记进卡片、PROBLEMS 和 STATE；健康读数写进 runs；重新生成 BOARD；运行 `sync.sh`。
