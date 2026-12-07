# 第 27 轮各会话启动口令（Eric 2026-12-07 凌晨，09:00 硬停）

本轮规则见 [prompts/round-27.md](../prompts/round-27.md)。五个会话同时启动：g、k、h 用 Gemini（g、k 出题建议用 Carbon，h 跑既定台用 Neon xhigh），f 用 Fable，执行助手用 Claude（`/loop 30m`）。夜里 Eric 不在线：要他拍板的事写进各自小结的"待 Eric 定"，然后继续做别的，不停下来等。

## runner g、k（Gemini，各自工作树新开）

两路同一段，把 <x> 换成 g 或 k，<线> 换成下面对应的一段。

- g = 标准"起不来"清单：从 3GPP Rel-17–20 的真实工作点出发（NTN 手持低 SNR 与高多普勒变化率、FR2/FR2-2 的终端级相噪与 120/240 kHz 子载波、子带全双工、高铁、低空 / 无人机、ISAC 研究项等）。每个工作点写清标准出处（TS 38.211 的参考信号密度、TR 38.803 相噪、TR 38.811/38.821 NTN 信道等）。纸面上先按 criterion.md v2 勾 X1–X7、L1–L5，并估第 0 轮线性前端加 X7 现成工具后的 SINR 对码门限的差（L3）；列至少 12 个工作点，只拆 L1–L5 全勾的。账本：性能或地板。
- k = 丙类，图样与协议几何：标准参考信号图样（DMRS / PT-RS / TRS / SRS / CSI-RS / NTN 相关配置）、帧结构、跳频或时隙格式里的离散冲突。每条线索先写一个只由图样算出的零拟合判据（照 p25q 的"多余相位自由度 d"：先在本机枚举，几秒内算完），第一个探针只问判据有没有牙齿：它能不能预测哪些图样掉得多。账本：紧界与分界，或性能。p25q 的结果见 runner-f 上的 ideas/r25/probes/p25q_pattern/DONE.md（git show 读），它的归因问题归 f，你不重复 p25q 的三个图样。

```text
你是 idea 漏斗第 27 轮的 Gemini runner <x>，在工作树 afdm-funnel-<x>（分支 runner-<x>），到北京时间 09:00 硬停（TZ=Asia/Shanghai date）。本轮是找题夜，目标是多出能过第一个拆台探针的题。

先在 00_Inbox/AFDM-channel-estimation 下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-27.md ideas/r27/dispatch.md ideas/r26/criterion.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
并提交（git commit <paths>）。读 round-27.md 全文、GATES.md、criterion.md（§2 打勾标准、§3 三线台约定）、dropped.md 里 2026-12-03 以后的行、你自己上一轮的小结。

你的线：<线>

按时间做：
1. 前 50 分钟，不跑探针：按你的线列候选，逐条写依据（标准条款或论文 DOI 与图号）、账本、上界臂 U、配满钢人臂 S（R1 调参 + R3 软回送，加别的领域里不用改造就能套用的现成工具）、第 3 条对照线 C、诊断臂 D、命中阈值（round-26.md 的"命中"定义：性能行 1 dB，非性能行写死数值）、你给的命中概率。查 dropped.md，被否过的不选。再写总预测（选几个、中几个）。写进 ideas/r27/<x>_predictions.md，提交后才准跑任何探针。可在此时用一次 codex exec（gpt-6.2-sol，只读，stdin 给提示）挑错。
2. 逐个拆台，阈值用你写死的值，不改。没命中：在 dropped.md 末尾加一行，转下一个。拆完一批还有时间，就补列下一批候选（同样先写预测、提交，再跑），不停下。
3. 命中且在开跑 120 分钟内：按协议建 L1 卡（funnel.py new），Step 7 静态审查最多 2 轮；超过 120 分钟的命中只写进小结，留给 Eric。
4. 契约：结果 JSON 带 _argv 和 _config；有检出率门的存各臂原始检验统计量（T_H0_cal、T_H0_val、T_H1）；盲接收机不偷读真 sigma2、真数据或真信道；开关切换不错位随机数流。codex exec 本轮最多 2 次。

deinlab：目录 /data/guoyikun/tmp/funnel_<x>_r27/，tmux 以 g_funnel_<x>_r27 开头，≤16 核，用 GPU 前看 nvidia-smi；远程 conda 用 ssh deinlab "bash -lc 'conda activate AFDM && ...'"；不写 /tmp、/home 等共享目录；结束前清空远程目录（脚本和小结果先提交）。

收尾（09:00）：本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数：候选数、拆台数、命中数对你的预测、死因分布），小结写进 ideas/r27/<x>_summary.md：三层读法（观测 / 预注册判读 / 未检验解释 H/M/L），末尾列"待 Eric 定"和规则别扭处。提交写明路径，不 push，不用 git add .。
```

## runner f（Fable，afdm-funnel-f 工作树新开）

```text
你是 runner f，在 afdm-funnel-f 工作树（分支 runner-f），到北京时间 09:00 硬停。先在 00_Inbox/AFDM-channel-estimation 下运行
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-27.md ideas/r27/dispatch.md ideas/calibration/ext/labels_eric.md ideas/calibration/ext/sheet.md
并提交（git commit <paths>）。读 round-27.md、FUNNEL.md 的范围与品味、calibration/ext/labels_eric.md 与 sheet.md 里 #6、#12、#13、#19 四篇（Eric 12-03 盲标，#6、#12、#19 "很确定愿署名"，#13 他写了"发现了一个可能别人都没发现的现象并且有用"）。

本轮你做招式驱动的找题。四种招式（Claude 从这四篇的摘要里归纳的，作者实际怎么想到的没人知道；你读原文后可以改写）：
- 损伤变信息（#6 Keskin TSP 2023，也是 h05 的锚点）：一个被当作损伤的量，若依赖于我们想估的未知量（时延、角度、多普勒），它就带着这个量的信息。问法：这个损伤依赖什么？
- 不变量换自由度（#13）：性能指标对某个量不变（公共相位、置换、规范），这个量就可以白拿来做别的事（分集、感知、降 PAPR）。问法：指标对什么不敏感？
- 看穿结构降算力（#12）：在某个域里，物理性质让大矩阵变成三角、置换或带状（#12 是"不同可分辨径的时延和多普勒不全同"），算法就能逐符号做、复杂度降到线性，性能贴近最优。问法：在哪个表示下矩阵有结构？
- 旋钮当采样（#19）：导频间隔、帧长、更新周期这类旋钮，等于对一个随机过程采样，可以得到 SINR 随旋钮的闭式，从而给出最优值。问法：这个旋钮在采样什么？

做法：
1. 前 60 分钟，不发请求：把四种招式分别套到 FUNNEL 的范围（高机动双色散与多天线物理层，波形不限，NTN 可占一半），每种至少 3 个候选。约八成锚定已发表论文（点名一篇和它自述的局限）。查 PROBLEMS 第三节、dropped.md 和已结案区（左半场通用双色散切口、单链路神经接收），撞上的不选。每个候选写：招式、锚点、账本、第一个探针怎么量（按账本：等性能（距已知最好做法 ≤ 0.2 dB）比复杂度；新能力对"用现有最好办法获得同一能力"的等资源对照；闭式界对仿真的贴合以及按闭式选的最优点相对标准默认值的增益；性能账照 criterion.md v2 打勾）、命中阈值（GATES §4 对应行；没有对应行就写死数值并标出）、命中概率。总预测写在最后。写进 ideas/r27/f_predictions.md 并提交。可用一次 codex exec（gpt-6.2-sol，只读）挑错。
2. 把概率最高的几个写成请求 ideas/r27/requests/<id>.md（目的、命令、种子、timeout、资源上限、各结局的含义、跑前判读表），脚本你自己写好放 ideas/r27/probes/<id>/，在 ideas/r27/requests/README.md 登记。单个 ≤ 5 核时、无 GPU 的直接标"可发"；超过的标"待 Eric 批"。执行助手会跑。结果回到 DONE.md 后按表判读，写进 runs-f.md；命中且在开跑 120 分钟内可按协议建 L1 卡。
3. 空档：若 round-27.md 里 p27q_finegrid 仍是"待 Eric 批"，把它的请求写好放着（你上一轮的 p25q 归因：两种居中下 LOSS(D0) 是 +0.27 和 +2.13 dB，你跑前那条规则已触发；在同一细格点上比 d = 1/2/3 的未见图样，选法跑前定死），不发。

纪律：你不 ssh、不跑超过几秒的程序。等结果时 sleep 600 再查，其间继续出题，不停下。codex exec 本轮最多 2 次。收尾：本夜记录写进 ideas/runs-f.md（含 GATES §6 健康读数，按招式分开记），小结写进 ideas/r27/f_summary.md，末尾列"待 Eric 定"，写明哪条停止条件满足了。提交写明路径（执行助手也在同一工作树提交），不 push。
```

## 执行助手（Claude 会话，afdm-funnel-f 工作树，`/loop 30m`）

```text
/loop 30m 你是第 27 轮的执行助手，在工作树 afdm-funnel-f（分支 runner-f，cd 到 00_Inbox/AFDM-channel-estimation），只跑 runner f 的请求，不改它的请求文件和判读表。每次醒来：(1) 检查 deinlab 上 g_funnel_f_r27* 会话，跑完的取回小结果、核 md5、写 ideas/r27/probes/<id>/DONE.md（照 r26 的 DONE 格式：原样读数、按请求判读表逐行读出、命令、种子、用时、md5）并提交；(2) 读 ideas/r27/requests/README.md，状态为"可发"且还没有 DONE.md、也没在跑的请求：上传到 /data/guoyikun/tmp/funnel_f_r27/<id>/，先冒烟，再按请求里的命令、种子、timeout 和核时上限在 tmux 里后台跑（会话名以 g_funnel_f_r27 开头，同时合计 ≤ 16 核，用 GPU 前看 nvidia-smi），启动后就结束本次，不前台等；(3) "待 Eric 批"的不碰。冒烟不过或要 Eric 拍板的事写进 ideas/r27/EXECUTOR_LOG.md，跳过继续。Fable 写的脚本冒烟前先读一遍，明显错误写进 EXECUTOR_LOG.md 并跳过，不替它改判读。提交写明路径（git commit <paths>），f 也在同一工作树提交；不 push，不用 git add .。停：北京时间 09:00 到点，或 runner f 已在 runs-f.md 写了收尾、且队列里没有可发或在跑的请求；停前取回在跑的结果（没跑完的 kill 并在 EXECUTOR_LOG.md 记一行），清空 /data/guoyikun/tmp/funnel_f_r27/，然后结束本 loop。
```

## runner h（Gemini，afdm-funnel-h 工作树新开；支线）

```text
你是 idea 漏斗第 27 轮的 Gemini runner h，在工作树 afdm-funnel-h（分支 runner-h），到北京时间 09:00 硬停（TZ=Asia/Shanghai date）。本轮只做一件事：h05 在 3GPP 标准相噪下还有没有通信侧余量。

先在 00_Inbox/AFDM-channel-estimation 下运行
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/prompts/round-27.md ideas/r27/dispatch.md
并提交（git commit <paths>）。读 round-27.md、h05 卡 ideas/cards/I-20261205-h05.md、ideas/r25/h05_result.md、ideas/r25/ptrs_check.md，以及 runner-f 上 p26a 的请求与结果（git show runner-f:00_Inbox/AFDM-channel-estimation/ideas/r26/requests/p26a_k1_bspn.md、.../ideas/r26/probes/p26a_k1_bspn/DONE.md）。

归属：h05 的卡、l2/ 下已有的 h05 文件、r24/PREDICTIONS_h05.md、r25/ 下 h05 与 ptrs 文件都不改。你的东西全部放 ideas/r27/h05_pngrade/（文件名带 h27_ 前缀），对卡片的修改只写成建议放进小结。

做法：
1. 台：h05 冻结的通信侧台（l2/l2_h05_fd_isac_common_lo.py + l2/r1_h05_frozen_config.json），配 PT-RS 的全双工钢人照 r25/ptrs_check_h05.py（8 点时域 PT-RS、打孔等净速率）。只做通信侧（编码 FER），不跑感知。只加一个相噪模型开关，其余一处不动。
2. 相噪三档：FREE（h05 原样，f3dB = 15 kHz，4π 口径，只用于冒烟）；UE = TR 38.803 §6.1.10 终端模型；BS = TR 38.803 §6.1.11.2 基站 Model 2；两档都缩到 28 GHz。生成器取 runner-k 提交 74fd2016e 的 ideas/r26/k2_sbfd_pll_skirt.py（synth_tr38803_phase），按 h05 台自己的采样率精确积分 PSD 得步进方差（照 runner-f 上 ideas/r26/ext/sol_p26ab_check_out.md 对 p26b 指出的 1x 修正，不要直接套 4x 的数）。收发共用这一个本振，同 h05。
3. 冒烟：FREE 档在 dev 种子上必须逐位复现 h05 已提交结果里两个 SNR 点的错帧数（l2/l2_h05_dev_summary.json 或 r25/ptrs_check_h05_summary.json，任选其一并写明）。不复现就停，写进小结的"待 Eric 定"。
4. 臂：Prop（冻结超参；它的相噪先验与钢人拿同一份该档 PSD）；6 个全双工钢人在新档下按 R1 在调参种子上重新调参，取调参得分最好的 2 个，各跑不配 PT-RS 和配 8 点时域 PT-RS 两个版本（共 4 臂）；U = 白送本振相位的上界；HD = 半双工 + 8 点 PT-RS 参考。
5. 种子：调参基 20311220，评估基 20319901。不得使用 20261220（dev，只许冒烟用）、20269901、20279901、20299901、20309901。SNR 1–23 dB 步长 2 dB，每点 120 配对帧，调参 16 帧。16 进程，总量 ≤ 10 核时，timeout 45m；超时即停，不重跑。
6. 跑前（在任何正式运行之前提交）：把下面的判读表原样抄进 ideas/r27/h05_pngrade/h27_predictions.md，写上你对每档三个结局的概率。脚本可用 codex exec（gpt-6.2-sol，只读，stdin 给提示）静态检查一次，改完再提交、上机。

判读（Claude 2026-12-07 写，照抄，不改）：每档分别读。"最强钢人" = 4 个全双工钢人臂里每个 SNR 点 FER 最低的那个。余量 = SNR@FER 0.1（最强钢人）− SNR@0.1（Prop），配对自助 95% 区间；最强钢人在 23 dB 内到不了 0.1 时，改读最高两个 SNR 点的 FER 倍数（最强钢人 / Prop）。
| 结局 | 条件 | 含义 |
|---|---|---|
| 余量在 | ≥ 1.0 dB 且区间下界 ≥ 0.5 dB；或倍数 ≥ 2.5× 且区间下界 ≥ 2.0× | 这一档相噪下 h05 仍有通信侧余量 |
| 余量不在 | < 0.5 dB（含 Prop 更差）；或倍数 < 1.5× | 这一档下 h05 的余量不存在 |
| 其间 | 其余 | 记两个数，不下结论 |
有效性：U 与 Prop 在 FER 0.1 处的差、HD 的 SNR@0.1 都要报；若 U 比最强钢人还差 ≥ 0.3 dB，判读作废，写明原因。

做完若还没到 09:00，就停（这一路是支线，不另找题）。收尾：清空 /data/guoyikun/tmp/funnel_h_r27/（小结果先回传、核 md5、提交）。记录写进 ideas/runs-h.md，小结写进 ideas/r27/h_summary.md：三层读法、你的预测对错、对 h05 卡局限栏的建议文字、"待 Eric 定"。提交写明路径，不 push，不用 git add .。

deinlab：tmux 以 g_funnel_h_r27 开头，≤ 16 核，不用 GPU；远程 conda 用 ssh deinlab "bash -lc 'conda activate AFDM && ...'"；不写 /tmp、/home 等共享目录。
```
