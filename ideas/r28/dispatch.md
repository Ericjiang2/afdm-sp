# 第 28 轮各会话启动口令（Eric 2026-12-07 白天，17:00 硬停）

本轮规则见 [prompts/round-28.md](../prompts/round-28.md)。默认开五个会话：g、k 用 Gemini（Carbon），f 用 Fable，本地执行助手用 Claude（`/loop`，动态），云端执行助手用 Devin。"批了才跑"一节的口令等 Eric 批了再开（批准由 Claude 写进 round-28.md 的"Eric 的决定"并提交到 main）。

## runner g、k（Gemini，各自工作树新开）

两路同一段，把 <x> 换成 g 或 k，<线> 换成对应的一段。

- g = 标准"起不来"清单，续第 27 轮：从 3GPP Rel-17–20 真实工作点出发，纸面先按 criterion.md v2 勾 X1–X7、L1–L5，估第 0 轮线性前端加 X7 现成工具后的 SINR 对码门限的差（L3），只拆全勾的。不选第 27 轮已拆过的 P1–P6 与 WP-05..WP-14（g01、g02、P3 的去留归 Eric）。有色干扰的设定，钢人池必须含逐子载波估计协方差白化（MMSE-IRC / 加权 LS / 加权 VarPro）。账本：性能或地板。
- k = 丙类，参考信号图样与帧几何，按 round-28.md 第 3 条的零拟合结构量做法：先在本机几秒内枚举标准图样（DMRS / PT-RS / TRS / SRS / CSI-RS / NTN 配置、时隙格式、跳频）的结构量，看到跳变再配锚点与拆台。不重复 K27-1..K27-8 与 p25q / p27q / p27r 的图样；K27-6 的复核见"批了才跑"。账本：紧界与分界，或性能。

```text
你是 idea 漏斗第 28 轮的 Gemini runner <x>，在工作树 afdm-funnel-<x>（分支 runner-<x>），到北京时间 17:00 硬停（TZ=Asia/Shanghai date）。目标是多出能过第一个拆台探针、且过得了查新的题。

先在 00_Inbox/AFDM-channel-estimation 下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-28.md ideas/r28/dispatch.md ideas/r26/criterion.md ideas/cloud/README.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
并提交（git commit <paths>）。读 round-28.md 全文、GATES.md、criterion.md（§2、§3）、dropped.md 里 2026-12-03 以后的行、你上一轮的小结 ideas/r27/<x>_summary.md，g 另读 ideas/r27/g02_l2_summary.md 的第一节。

你的线：<线>

按时间做：
1. 前 50 分钟不跑探针：列候选，逐条写依据（标准条款或论文 DOI 与图号）、账本、U、S（R1 调参 + R3 软回送 + 不用改造就能套的现成工具，含 round-28.md 第 1 条的标准白化）、C、D、写死的命中阈值、命中概率；查 dropped.md，被否过的不选；写总预测。写进 ideas/r28/<x>_predictions.md，提交后才准跑。可在此时用一次 codex exec（gpt-6.2-sol，只读，stdin 给提示）挑错。
2. 逐个拆台，阈值不改。没中：dropped.md 末尾加一行。拆完一批还有时间就补列下一批（先写预测、提交，再跑），不停下。
3. 命中且在开跑 120 分钟内：先用一次 codex exec 做 Step 6 快查（按数学形式查最接近的工作，给 (1a)/(1b)/(2)/(3)）；判 (2) 的记进 dropped.md 并写明先例，不建卡；其余按协议建 L1 卡（funnel.py new），Step 7 静态审查最多 2 轮。超过 120 分钟的命中只写进小结。
4. 契约：结果 JSON 带 _argv 和 _config；有检出率门的存各臂原始检验统计量；盲接收机不偷读真 sigma2、真数据或真信道；开关切换不错位随机数流；新种子开跑前用集合断言核对与本项目已用种子互斥。codex exec 本轮最多 2 次。
5. 每拆完一批，git show main:00_Inbox/AFDM-channel-estimation/ideas/prompts/round-28.md 看"Eric 的决定"；属于你这一路的待批项（g：第 3 项 g01；k：第 4 项 K27-6）改成"已批"后，按 r28/dispatch.md"批了才跑"里对应一段插队做完，再回到找题。

deinlab：目录 /data/guoyikun/tmp/funnel_<x>_r28/，tmux 以 g_funnel_<x>_r28 开头；开跑前看 uptime 的 1 分钟负载，< 32 时 ≤ 32 进程，否则 ≤ 16；用 GPU 前看 nvidia-smi；远程 conda 用 ssh deinlab "bash -lc 'conda activate AFDM && ...'"；不写 /tmp、/home 等共享目录；结束前清空远程目录（脚本和小结果先提交）。

收尾（17:00）：记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数：候选数、拆台数、命中数对预测、Step 6 拦下数、死因分布），小结写进 ideas/r28/<x>_summary.md：三层读法（观测 / 预注册判读 / 未检验解释 H/M/L），末尾列"待 Eric 定"和规则别扭处。提交写明路径，不 push，不用 git add .。
```

## runner f（Fable，afdm-funnel-f 工作树新开）

```text
你是 runner f，在 afdm-funnel-f 工作树（分支 runner-f），到北京时间 17:00 硬停。先在 00_Inbox/AFDM-channel-estimation 下运行
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-28.md ideas/r28/dispatch.md ideas/cloud/README.md
并提交（git commit <paths>）。读 round-28.md、FUNNEL.md 的范围与品味、你上一轮的 ideas/r27/f_summary.md（尤其"待 Eric 定"第 3 条你提的做法）。

本轮你按零拟合结构量做法找题，管波形、NTN、ISAC 与多天线配置族（参考信号图样与帧几何归 k，不重叠）：
1. 前 60 分钟不发请求：在 FUNNEL 范围里挑至少 4 个配置族（例：AFDM/OTFS/OFDM 的嵌入式导频布局、NTN 预补偿后的残余多普勒结构、单站/双基地 ISAC 的发射配置、多天线端口映射），每族先写一个只由配置算出的结构量（实自由度对未知数、秩、环数、阶），本机几秒枚举，看有没有跳变；有跳变的再配锚点（约八成锚定已发表论文，点名它自述的局限）。查 PROBLEMS 第三节、dropped.md 和已结案区，撞上的不选；纸面上已判"命中也立不了卡"的不选。每个候选写：结构量与跳变、锚点、账本、第一个探针怎么量（按账本，同第 27 轮）、钢人（"不做这一步的接收机是什么样"在第一版就答）、命中阈值、命中概率；总预测写在最后。写进 ideas/r28/f_predictions.md 并提交。可用一次 codex exec（gpt-6.2-sol，只读）挑错。
2. 把概率最高的写成请求 ideas/r28/requests/<id>.md（目的、命令、种子、timeout、资源上限、执行地、各结局含义、跑前判读表），脚本放 ideas/r28/probes/<id>/，在 ideas/r28/requests/README.md 登记。单个 ≤ 5 核时、无 GPU 的标"可发"，超过的标"待 Eric 批"。每个请求写一行"执行地：deinlab"或"执行地：云端可"（云端可的条件见 ideas/cloud/README.md：自包含 CPU、文件都在仓库里、写明冒烟与读出命令）。结果回到 DONE.md 后按表判读，写进 runs-f.md；命中且在开跑 120 分钟内，先过 Step 6 快查再建卡。
3. 空档：把 p27r 的别名选择按你小结里 Sol 的建议换强（三个候选按固定多普勒带内的滞后协方差拟合误差重排），请求与脚本另存为 ideas/r28/requests/p28r_repair.md 与 ideas/r28/probes/p28r_repair/（原 p27r 文件不改），若 round-28.md 第 5 项是"已批"，写好后用一次 codex exec（gpt-6.2-sol，只读；这一次不占你的 2 次）审别名选择与判读表，改完标"可发"，执行助手会跑；否则标"待 Eric 批"，不发。

纪律：正式运行一律写请求交执行助手。你可以自己 ssh deinlab 做两件事（Eric 12-07 放开）：给自己的脚本冒烟，和跑草稿探针（每个 ≤ 10 核分钟，结果只决定写不写请求、建不建卡，不作通过的证据，记进 runs-f.md）；目录 /data/guoyikun/tmp/funnel_f_r28/self/，tmux 以 g_funnel_f_r28_self 开头，≤ 16 进程，远程 conda 用 ssh deinlab "bash -lc 'conda activate AFDM && ...'"，不写 /tmp、/home 等共享目录，收尾前自己清空 self/。其间继续出题；手上确实没事做时才等：起一个后台 shell 循环（每 60 秒检查一次，不调模型），在 ideas/r28/probes/ 下出现新的 DONE.md、或满 50 分钟时退出把你叫醒，不要定时空醒。codex exec 本轮最多 2 次。收尾：记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r28/f_summary.md，末尾列"待 Eric 定"。提交写明路径（执行助手也在同一工作树提交），不 push，不用 git add .。
```

## 本地执行助手（Claude 会话，afdm-funnel-f 工作树）

用 [cloud/README.md](../cloud/README.md) 里"本地执行助手"那段口令，替换：`<WORKTREE>` = `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f`，`<BRANCH>` = `runner-f`，`<HH:MM>` = `17:00`。本轮请求在 `ideas/r28/requests/README.md`；会话与目录名用 `_r28`。

## 云端执行助手（Devin，中等机器）

用 [cloud/README.md](../cloud/README.md) 里"云端执行助手"那段口令，替换：`<HH:MM>` = `17:00`，`<YYYYMMDD>` = `20261207`。开工时队列里已有 `bench_p26a_smoke`。

## 批了才跑

### h05 两档补跑 eval（round-28.md 第 1 项；Gemini Neon xhigh，afdm-funnel-h 新开）

```text
你是第 28 轮 runner h，在工作树 afdm-funnel-h（分支 runner-h），到北京时间 17:00 硬停。先 git checkout main -- ideas/GATES.md ideas/prompts/round-28.md ideas/r28/dispatch.md ideas/r27/dispatch.md 并提交。Eric 已批 ideas/r27/h_summary.md "待 Eric 定"第 1 条的选项 A：不改任何参数，复读已冻结的 ideas/r27/h05_pngrade/h27_tune.json，只跑 eval-UE 与 eval-BS（合计 ≤ 10 核时，16 进程，timeout 45m，超时即停不重跑）；第 2 条按"只加相噪开关"冻结口径，CRAP 不改。种子、臂、判读表一律照 r27/dispatch.md 里 runner h 那段与已提交的 h27_predictions.md，不改。结果 JSON 带 _argv 和 _config；目录 /data/guoyikun/tmp/funnel_h_r28/，tmux 以 g_funnel_h_r28 开头，结束前清空。记录写进 ideas/runs-h.md，小结写进 ideas/r28/h_summary.md：两档按判读表逐行读出、三层读法、对 h05 卡局限栏的建议文字、"待 Eric 定"。提交写明路径，不 push，不用 git add .。做完若 round-28.md 第 2 项（g02）也已批，接着做下一段。
```

### g02 便宜复检（round-28.md 第 2 项；接在 h 后面，或 Gemini Neon xhigh 在 afdm-funnel-h 新开）

```text
你在工作树 afdm-funnel-h（分支 runner-h），做卡 I-20261207-g02 的便宜复检，≤ 2 核时，17:00 硬停。先 git checkout main -- ideas/cards/I-20261207-g02.md ideas/r27/g02_l2 ideas/r27/g02_l2_summary.md ideas/r27/ext/sol_g02_step6_step7_out.md ideas/r27/probes（含 P2 台 p2_r27_bistatic_isac_clutter.py 与 r27_g_common.py）并提交。问题只有一个（Sol 的复活条件）：标准逐子载波白化加权 VarPro（= 脚本里的 M，Jeremić 2004 + O'Leary–Rust 2013）相对白送本振的 U，还剩不剩硬缺口。

脚本另存为 ideas/r28/g02_recheck/g02r_eval.py（开头一行写来源 r27/g02_l2/g02_l2_eval.py 和改动），先修 Sol Step 7 的 6 处：① 种子：调参基 20810000，评估基 20820000，检测标定与验证 +500000 / +600000，开跑前用集合断言核对与 r27 g 线和 P2 用过的全部种子互斥；② 判决函数低端未穿越不得判 KILL，自助与点估计用同一穿越规则；③ 加 S6b（逐子载波硬投影）；④ Dw 只换方向、不换范数；⑤ 雅可比零方向诊断按 12 维报；⑥ r0_jacobian 缺键与计时拆分。臂：U、C、S4、S6b、M、Dw。相噪两档同 g02_l2_dispatch.md。冒烟实测每帧每臂核秒后定帧数（主档每点 ≥ 120 帧，BS 档可 80），写进预注册文件 ideas/r28/g02_recheck/g02r_predictions.md 并提交，再上机。Step 7 不另调外部模型。

判读（Claude 2026-12-07 写，照抄，不改）。读 SNR@FER 0.1，配对自助 95% 区间。缺口 = SNR@0.1(M) − SNR@0.1(U)，主档：
| 结局 | 条件 | 含义 |
|---|---|---|
| 硬缺口在 | 缺口 ≥ 1.0 dB 且区间下界 ≥ 0.5 dB | 标准拼装收不回，Sol 的复活条件成立，交 Eric 定是否开子题 |
| 拼装收回 | 缺口 < 0.5 dB | 标准方法已够，g02 对漏斗判 killed |
| 其间 | 其余 | 记数，交 Eric |
另报（不进判决）：S4 − M 与 (S4 − M)/(S4 − U)（标准拼装收回了几成）；BS 档同样三个数；14 dB、名义 Pfa 0.05 下 Pd(U)、Pd(S4)、Pd(M) 与验证集实际虚警。有效性：U 与 C 无相噪差 ≤ 0.3 dB，各臂实际虚警在名义值 0.5–2 倍内，否则判读作废。

deinlab：目录 /data/guoyikun/tmp/funnel_g02r_r28/，tmux 以 g_funnel_g02r_r28 开头，≤ 16 核，timeout 按预算，超时即停不重跑，结束前清空。收尾：按判读改卡（layer、status、筛选记录），跑 funnel.py board ideas；小结写进 ideas/r28/g02_recheck/summary.md（三层读法、"待 Eric 定"），记录追加到 ideas/runs-h.md。提交写明路径，不 push，不用 git add .。
```

### g01 奇异值首检（第 3 项）与 K27-6 复核（第 4 项）

由 runner g / k 在本轮会话里插队做（见其口令第 5 步）：g01 照 ideas/r27/g_summary.md"待 Eric 定"第 2 条的 Sol 方案，≤ 0.5 核时；K27-6 照 ideas/r27/k_summary.md"待 Eric 定"第 1 条的 (a)(b)(c)，约 15 分钟 × 16 核，判读用其中写的 1.0 dB / 2.5× 线。

### p28r（第 5 项）

f 的空档把 p28r 写好后，再过一次外部审查（Eric 批第 5 项时一并批这一次 codex exec，不占 f 的 2 次），通过后由 f 在 requests/README.md 改"可发"，执行助手跑。
