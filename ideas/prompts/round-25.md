# 第 25 轮（Eric 2026-12-05 晚）

规则见 [GATES.md](../GATES.md)、[FUNNEL.md](../FUNNEL.md)，本文件不写门槛。和第 24 轮比，变化有四处：
- 第 24 轮五路 A 通过 0，记 §6 第 2 轮；本轮若仍无 A，漏斗暂停，交 Eric 复盘出题输入。h05 新种子收窄跑若通过，算第 24 轮还是第 25 轮的 A，待 Eric 定。
- 只开四路：f（Fable）做 f01 配满对手；h 只做 h05 收窄跑；g、k 找题；m 本轮不开。
- 找题顺序改为先拆台：选定设定后，第一个探针只跑两条线——白送真值的上界，和配满的教科书钢人（R1 调参 + R3 软回送；按设定选 MVDR/IRC、SVD 预编码、NOMP、TDKD、ECA 等）。性能行两者差距不到 1 dB（A 门槛的 2 倍）当场丢弃；其他账本按同一思路，上界对钢人的余量要明显大于 A 门槛，所用标准写进 runs；够了，才去复现锚点论文的正常点。原论文没比过本领域标准基线，不影响按此顺序做。
- 题目集中在离散或不理想硬件约束与另一个域耦合的问题（低比特收发、相噪、功放、全双工、1-bit 发射等），账本不限；光滑连续优化的纯提速题本轮不做。`PASS_PRIMARY` 只放 GATES §4 的门槛项；随机器变化的辅助项（单机耗时估计、入场单测）只作读出或跑前检查，不进判决。

时间：f 约 2 小时；g、k 不限时，做到停轮条件满足为止；h 做完 h05 即停。

## 合流

g、k、m 的第 24 轮记录已并进 main（c7b3399d3）。f 的 p25a 与本轮 f01、h 的 h05 收窄跑，结束后再并。

## runner f（Fable，已发出）

只做卡 I-20261205-f01 的对手配满：诊断全带 Sang 为何比单频点 Sang 差 0.55 dB，给出可检查的配满标准，写最终预注册草稿。Fable 不自己跑程序；要跑的写成 `ideas/r25/requests/<id>.md` 交执行助手，单个请求超过 5 GPU 小时或 20 核时标"待 Eric 批"。交付写进 `ideas/r25/fable_f01_equip.md`。

## runner h（已发出 h05 收窄跑提示）

h05 收窄跑：区间 {17, 19, 22} dB，新种子基数 20279901，方法、冻结配置、钢人、样本量与门槛不变；先在 dev 种子上诊断半双工臂 FER≈0.99，再预注册、Sol 静态检查、只跑一次；`PASS_PRIMARY` 为真才送 Step 8，为假即 killed。上限 20 核、墙钟 3 小时、≤40 核时。

## Gemini 两路（g / k）

两路用同一段提示，各自在自己的工作树里启动：

```text
你是 idea 漏斗第 25 轮的一个 Gemini runner，不限时：做到协议的停轮条件满足、或你判断剩下的方向不值得再做为止，停时在 runs 里写明理由。你所在的工作树是 afdm-funnel-<x>，你就是 runner <x>（分支 runner-<x>）。同时在跑的还有 runner f（Fable）、runner h（只做一张卡的确证跑）和另一个 Gemini runner。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-25.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
然后提交。读 round-25.md 开头的四处变化、GATES.md、FUNNEL.md、LESSONS.md、dropped.md，以及你自己第 24 轮的小结。

目标：找出能过 A 档的 idea（中上 Trans 一类）。本轮两条硬要求：
1. 先拆台再复现。选定设定后的第一个探针只跑"白送真值上界"和"配满的教科书钢人"两条线；性能行差距不到 1 dB 就当场丢弃，其他账本按 round-25.md 的说法，记进 dropped.md。差距够了才复现锚点论文的正常点、再往下走。
2. 题目集中在离散或不理想硬件约束与另一个域耦合的问题，账本不限；光滑连续优化的纯提速题不做。PASS_PRIMARY 只放 GATES §4 门槛项，随机器变化的辅助项只作读出或跑前检查。

跨家族评审用 codex exec（gpt-6.2-sol，只读模式）；额度与其他 runner 共用，攒批调用，不要逐项单发。

deinlab 按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/funnel_<x>_r25/，tmux 会话名以 g_funnel_<x>_r25 开头。同时最多 20 核；用 GPU 前先看 nvidia-smi。结束前清空远程目录（脚本和结果先提交）。

产出提交到 runner-<x>：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数），小结写进 ideas/r25/<x>_summary.md，末尾写一段规则别扭处。实际运行的脚本都要提交，不留只在远程的版本。不 push。
```

runner g 在上面这段之前先做一件事（贴给 g 时附在提示后面）：

```text
开始找题前，先做一项 ≤15 分钟的检查：已杀的卡 I-20261205-g09（脚本 ideas/r22/l2_I-20261205-g09.py）失败于 seed 2024 单起点落入局部盆。只在开发集种子 1000..1009 上，按原计时方式（taskset 单核、各 BLAS 线程数 1）测本法改成 2 个起点后的耗时，最快钢人 Steel_RiemLBFGS_neg_rot 也同样给 2 个起点。改后对最快钢人的提速比点估计仍 ≥2.0×，就另开新卡、用从未用过的新种子写预注册（不改 g09 的判决），按正常流程走；否则在 runs-g.md 记一行结论后放下。不要动留出种子，不要改 g09 卡片。
```
