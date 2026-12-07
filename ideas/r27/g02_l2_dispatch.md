# g02 L2 首检口令（Eric 2026-12-07 批，≤ 2 核时）

卡：`ideas/cards/I-20261207-g02.md`（在 runner-g 上，批准记录见卡末筛选记录 `317889ba0`）。给 runner g 新开的 Gemini 会话（建议 Neon xhigh：台已锁死，属于闭环迭代）。

```text
你是 idea 漏斗的 Gemini runner g，在工作树 afdm-funnel-g（分支 runner-g），做卡 I-20261207-g02 的 L2 首检。Eric 12-07 已批，上限 ≤ 2 核时（deinlab CPU，不用 GPU）。3 小时硬停（TZ=Asia/Shanghai date）。

先在 00_Inbox/AFDM-channel-estimation 下运行 git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/r27/g02_l2_dispatch.md 并提交（git commit <paths>）。读卡全文、ideas/r27/g_summary.md 的 P2 一节、ideas/r27/ext/sol_c2_step7_g01_g02_out.md、ideas/r27/probes/p2_step7_reverify.json 和对应脚本，以及协议 ~/projects/personal-ai-workflow/skills/idea-funnel/SKILL.md 的第 6、7、8 步。

按顺序做：

1. Step 6 查新与内在价值初筛（跑任何新仿真之前）：一次 codex exec（gpt-6.2-sol high，--sandbox read-only，提示走 stdin），按数学形式查：带估计秩一干扰协方差的加权变量投影、斜投影 / 零空间投影后再估相位、MMSE-IRC 预白化、双基地 ISAC 里的相噪与杂波联合估计。要它给 (1a)/(1b)/(2)/(3) 判定和最接近的工作。判 (2) 就按协议杀或停放，写小结后停，不跑 L2。

2. 预注册（在正式运行之前提交）：把下面的臂、判读表原样抄进 ideas/r27/g02_l2/g02l2_predictions.md，写上你对三个结局的概率。脚本冒烟后、正式跑前，按协议第 7 步做一次钢人与静态审查（≤ 3 分钟，可与第 1 步的 Sol 调用合并成一次，不另开第二次 Sol）。

3. L2 仿真：台用 P2 的 Step 7 复验版本，一处不动，只加臂。所有臂同一初始化、同样 4 轮 R3、同样的每帧算力预算；R1 在调参种子上各自调。
   - U：白送两端本振相位（已有）。C：无相噪、同一接收机（已有）。
   - S4：各向同性 Golub–Pereyra VarPro（已有最强钢人）。
   - S6（naive_port，新增钢人）：用两个 pos1 DMRS 估上行空域方向，把观测硬投影到它的 N_r−1 维正交补，再做各向同性 VarPro 估相位；上行在完整 N_r 空间用估出的相位去译码。
   - M（卡的方法）：DMRS 估计的上行协方差加权 VarPro，权重同时施加到观测、杂波字典和导数，再消去复增益。
   - Dw（诊断）：M 换成真上行方向。
   - S = S4 与 S6 里按 R1 调参得分更好的那个（两者都报）。
   相噪两档：TR 38.803 Table 6.1.10.1-3 @ 60 GHz（主）；§6.1.11.2 BS Model 2 @ 60 GHz（范围）。种子：调参基 20710000，评估基 20720000，检测标定与验证用评估基 +500000 / +600000；不得复用 20310000、20340000 两个基及 g 第 27 轮用过的任何种子。
   预算：冒烟时实测每帧每臂核秒，据此定帧数，使总量 ≤ 2 核时；主档每点 ≥ 120 帧，BS 档可降到 80 帧。帧数在正式运行前写进预注册文件。tmux 以 g_funnel_g_l2 开头，≤ 16 核，timeout 按预算设，超时即停，不重跑。目录 /data/guoyikun/tmp/funnel_g_l2/，结束前清空。

判读（Claude 2026-12-07 写，照抄，不改）。通信读 SNR@FER 0.1，配对自助 95% 区间；检测在 14 dB、名义 Pfa 0.05、标定集定门限，报验证集实际虚警。
| 结局 | 条件 | 含义 |
|---|---|---|
| 候选 | 主档 S − M ≥ +0.50 dB 且区间下界 ≥ +0.25 dB；且主档 Pd(M) − Pd(S) ≥ +8 pp 且下界 ≥ +5 pp；且 BS 档 S − M ≥ +0.50 dB（点估计） | 进第 8 步 |
| 杀 | 主档 S − M < +0.25 dB（点估计）；或 Pd(M) 比 Pd(S) 低 ≥ 5 pp | 加权相对钢人（含 naive_port 投影）没有实质增益，或伤了感知 |
| 停放 | 其余 | 记数，不下结论，交 Eric |
有效性：U 与 C 的无相噪差 ≤ 0.3 dB；各臂验证集实际虚警在名义值的 0.5–2 倍内；否则判读作废，写明原因。
另报（不进判决）：M 收回了 S − U 差距的几成；Dw − M（方向估计的损失）；加权雅可比的最小 / 最大奇异值比和有效秩；杂波支撑改成盲估计（S 与 M 用同一个估计器）时在主档一个 SNR 点上 20 帧的 FER。

4. Step 8：只有判"候选"才做。一次 codex exec（gpt-6.2-astra high，只读），按协议第 8 步的两拍 kill-argument，送卡、L2 脚本与 JSON。结果按协议改卡（PASS 不等于晋升，卡停在协议规定的层与 next_cost）。

契约：结果 JSON 带 _argv 和 _config；检测存各臂原始统计量（T_H0_cal、T_H0_val、T_H1）；盲臂不偷读真 sigma2、真信道、真数据或真上行方向（Dw 除外，且只作诊断）；开关切换不错位随机数流。远程 conda 用 ssh deinlab "bash -lc 'conda activate AFDM && ...'"，用 GPU 前看 nvidia-smi，不写 /tmp、/home 等共享目录。

收尾：按协议更新卡（layer、status、next_cost、筛选记录），跑 funnel.py board ideas；记录写进 ideas/runs-g.md；小结写进 ideas/r27/g02_l2_summary.md：三层读法（观测 / 预注册判读 / 未检验解释 H/M/L）、你的预测对错、"待 Eric 定"。提交写明路径，不 push，不用 git add .。
```
