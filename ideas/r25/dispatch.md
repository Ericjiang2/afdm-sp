# 第 25 轮各会话启动口令（2026-12-06 从 prompts/round-25.md 挪出）

本轮规则见 [prompts/round-25.md](../prompts/round-25.md)。下面是 2026-12-05 晚到 12-06 凌晨发给各会话的原文，未改字。挪出原因：四路加夜间口令合计 13.9 KB，超过 GATES §7 当轮提示 8 KB 上限，`funnel.py board` 拒绝运行（Eric 12-06 批准拆分）。

## runner f（Fable，已发出）

只做卡 I-20261205-f01 的对手配满：诊断全带 Sang 为何比单频点 Sang 差 0.55 dB，给出可检查的配满标准，写最终预注册草稿。Fable 不自己跑程序；要跑的写成 `ideas/r25/requests/<id>.md` 交执行助手，单个请求超过 5 GPU 小时或 20 核时标"待 Eric 批"。交付写进 `ideas/r25/fable_f01_equip.md`。

## runner h（只做 h05 收窄跑）

```text
runner h：先在 00_Inbox/AFDM-channel-estimation 目录下运行 git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/prompts/round-25.md 并提交。本轮你只做下面这件事，不找新题。

Eric 2026-12-05 对 I-20261205-h05 选择 GATES §5 的"收窄"。按 idea-funnel SKILL.md 第 259 行铁律 4 执行：原留出集（20269901）判决 PASS_PRIMARY=false 不改标，不在同一批种子上收窄；收窄 = 在从未用过的新种子上重新预注册并只跑一次。这用掉本卡唯一一次收窄，之后不再有收窄或确证跑。

按顺序做，每步提交到 runner-h，不 push：

1. 半双工臂诊断（先做，只用 dev 种子 20261220，≤1 核时）：查清为什么无自干扰的 HalfDuplex 在 16/19/22 dB 误帧率仍有 0.99 左右，而全双工加本法只有 0.31/0.10/0.02。写明是该臂设计本身导致（例如缺少相噪参考、资源或码率设置），还是代码错误。若发现 Prop 或 6 个钢人共用的代码有错，停下，不进第 3 步，把情况写进 runs-h.md 报 Eric。

2. 预注册（跑之前单独提交）：在 r24/PREDICTIONS_h05.md 末尾新增"§5 收窄（Eric 2026-12-05）"一节，写明：
   - 判决区间 {17, 19, 22} dB；新种子基数 20279901（= 20269901 + 10000），注明与 tune 20261100、dev 20261220、原留出 20269901 派生的种子都不重叠。
   - 方法、r1_h05_frozen_config.json、6 个钢人、样本量 160/300/150、全部 A/S 门槛一字不改。Prop 保持冻结版本，不去掉空域白化或斜率投影；Abl2/Abl3 只作读数。
   - PASS_PRIMARY：17、19、22 dB 每一点，误帧率比值点估计 ≥2.5×，且对最差钢人的 95% CI 下界 ≥2.0×；最强钢人在三点的 FER 都 ≥1e-2；检出率条款沿用原文，评估点由 16 dB 改为 17 dB，门槛不变。
   - OFDM 和稳健性块：原预注册若不在 PASS_PRIMARY 里，就不重跑，沿用原留出集读数；若在，照原文一起跑。
   - 原留出集的 16 dB 结果（2.44× [2.00×, 3.08×]）原样保留在卡上，不删不改。
   脚本改动：新增 --split holdout2 分支（种子基数 20279901，区间 {17, 19, 22}），不要改动原 holdout 分支，保证原结果仍可复现。进入条件：l2_h05_holdout_summary.json 存在。结果另写 l2_h05_holdout2_summary.json，必须带 _argv 和 _config。
   改完用 codex exec（gpt-6.2-sol，只读）对改动和预注册做一次静态检查（≤3 分钟），按意见修正后提交，再开跑。

3. 运行（只一次）：deinlab /data/guoyikun/tmp/funnel_h_r25/，tmux 会话名以 g_funnel_h_r25 开头，≤20 核，用 timeout 限墙钟 3 小时，总量 ≤40 核时（Eric 已批准超出 L2 的 5 核时上限，以此为界）。跑完把小结果文件取回并核对 md5，然后清空远程目录。

4. 判读：
   - PASS_PRIMARY=true：按 SKILL.md 第 332 行派 Step 8 跨家族终审（codex exec 只读），终审材料写明区间是看了原留出集后收窄的，并附第 1 步的诊断结论。
   - PASS_PRIMARY=false：卡片改 status: killed，不再有任何补救。
   - 两种情况都按三层（观测 / 预注册判决 / 未检验解释 H/M/L）记入卡片筛选记录、runs-h.md、r25/h_summary.md，然后运行 funnel.py board。
```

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

## 夜间加跑（Eric 2026-12-05 23:30："就想再跑一夜，gemini 和 fable"）

正在跑的不动：f01 诊断（执行助手）、h05 新种子判决与 PT-RS 补测（runner h）。夜里 Eric 不在线，凡要他拍板的事都写进各自小结的"待定"段，然后转去做别的，不停下来等。

- runner f：开一个新的 Fable 会话，提示见下。
- 执行助手：在它的会话里用 `/loop` 自定节奏，盯请求目录和远程会话，文本见下。
- g、k：照上面 Gemini 两路的提示启动，末尾加下面"夜间附加"一段。
- h：做完 h05（含 PT-RS 补测与判读）后，按 Gemini 两路的提示继续找题（主账本：地板倍数与硬件损伤），同样附"夜间附加"。
- m 不开。

### runner f 夜间提示

```text
你是 runner f，在 afdm-funnel-f 工作树（分支 runner-f），跑一夜，到明早 8 点或下面的停止条件满足为止。先运行 git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/prompts/round-25.md 并提交，读 round-25.md 开头的变化、ideas/r25/fable_f01_equip.md、ideas/r25/requests/README.md（末尾有 Eric 12-05 的五条决定）。

两件事，按这个优先级：

1. 看护 f01。执行助手正在 deinlab 上跑 p25b、p25c、p25g，p25d、p25f 在后面。每当 ideas/r25/probes/<id>/DONE.md 出现，就按该请求文件里跑前写好的读法判读，把结论写进 fable_f01_equip.md 和卡片筛选记录。p25f 的发送条件满足时，把它在 README 里的状态改成"可发"。p25f 判死，卡片按其规则改 killed（Eric 已定，不再请示）。p25r_repro、p25e_equip 未经 Eric 批准，一律不发；诊断结果出来后，把 p25e 定稿，写好"建议批 / 不批"及理由，留给 Eric 早上定。

2. 等结果的空档找新题。按 round-25.md 的规则：设定选定后，第一个探针只比白送真值的上界和配满的教科书钢人，性能行余量不到 1 dB 就丢掉；题目偏向不理想硬件约束与另一个域耦合。可以从你自己记录里余量已认证 ≥1 dB 的战场出发（如第 22 轮的 t1：导频欠定 4×4 MIMO，配满对手离真信道 1.0–1.2 dB），也可以另找。走到探针、建卡或丢弃都可以。

执行分工不变：你不自己跑程序、不 ssh。要跑的写成 ideas/r25/requests/<id>.md（目的、命令、种子、timeout、资源上限、各结局的含义），在 README 的表里登记为"可发"，由执行助手跑，结果回到 ideas/r25/probes/<id>/DONE.md。单个请求超过 5 GPU 小时或 20 核时，标"待 Eric 批"，不发。跨家族评审用 codex exec（gpt-6.2-sol，只读），攒批调用。

工作纪律：等结果不是停下的理由。等待时用 shell 的 sleep 600 后再查 DONE.md，其间继续写方案、预注册或做文献核查。不写中途小结。只有以下情况才收尾：到明早 8 点；或 f01 已结案、新题也已走到建卡或丢弃，且没有在跑的请求。收尾前要写明是哪条停止条件满足了。

收尾时：本夜记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r25/fable_night_summary.md，末尾列"待 Eric 定"。全部提交到 runner-f，提交时写明路径（git commit <paths>），因为执行助手也在同一工作树提交。不 push。
```

### 执行助手 `/loop` 文本

```text
/loop 夜间看护 runner-f 的请求队列，直到明早 8 点或 README 里没有可发或在跑的请求为止。每次醒来：(1) 检查 deinlab 上的 g_funnel_f_r25* 会话，跑完的取回小结果文件、核对 md5、写 DONE.md 并提交；(2) 读 ideas/r25/requests/README.md，执行状态为"可发"且还没有 DONE.md 的请求，按各自的 timeout 和核时上限跑，Fable 写的脚本先冒烟；(3) 待批、不发的请求不碰。同时 ≤20 核，用 GPU 前先看 nvidia-smi。提交时写明路径（git commit <paths>），Fable 也在同一工作树提交。不 push。遇到要 Eric 拍板的事，写进 EXECUTOR_LOG.md，跳过该项继续。
```

### 夜间附加（g、k、h 共用，附在提示末尾）

```text
这是夜间跑，Eric 不在线，明早才看结果。需要他拍板的事（"差一点"的处理、超过上限的算力等），写进小结的"待定"段，该卡按规停放，然后转去做别的题，不要停下来等。只有协议的停轮条件满足、或你判断剩下的方向都不值得做时才停；停时在 runs 里写明理由。
```

### runner h 夜间新一轮（Eric 23:5x：旧 h 会话已停，h05 与其收尾交给 Claude 会话 h05-handoff）

新开的 Gemini h 按「Gemini 两路」提示找新题（你是 runner h，主账本：地板倍数与硬件损伤），并按「夜间附加」执行，另守以下分工，因为 Claude 会话 h05-handoff 也在同一工作树提交：
- h05 归 Claude 会话：不碰 `cards/I-20261205-h05.md`、`l2/l2_h05_*`、`l2/r1_h05_*`、`r24/PREDICTIONS_h05.md`、`r25/` 下 h05 与 ptrs 相关文件，以及 deinlab 的 `funnel_h_r25/` 目录和 `g_funnel_h_r25_holdout2`、`g_funnel_h_r25_ptrs` 会话。
- 你的远程目录是 `/data/guoyikun/tmp/funnel_h_r25n/`，tmux 会话名以 `g_funnel_h_r25n` 开头。
- `runs-h.md`、`dropped.md`、`BOARD.md`、`r25/h_summary.md` 归你。h05 的结果由 Claude 会话写在 `r25/h05_result.md`；你的 §6 健康读数把它算进去（读那个文件，别改它）。
- 提交时写明路径（`git commit <paths>`），不用 `git add .`。
