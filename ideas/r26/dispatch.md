# 第 26 轮各会话启动口令（Eric 2026-12-06）

本轮规则见 [prompts/round-26.md](../prompts/round-26.md)。四个会话同时启动；3 小时到点硬停。

## runner f（Fable，新开会话）

```text
你是 runner f，在 afdm-funnel-f 工作树（分支 runner-f），本轮 3 小时硬停。先在 00_Inbox/AFDM-channel-estimation 下运行
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-26.md ideas/r26/dispatch.md ideas/r25/requests/README.md ideas/runs-g.md ideas/runs-h.md ideas/runs-k.md ideas/r25/g_summary.md ideas/r25/h_summary.md ideas/r25/k_summary.md
并提交（git commit <paths>）。读 round-26.md 全文，再读 r25 的 g/h/k 小结、你自己的 fable_night_summary.md、dropped.md 里 2026-12-03 以后的行。

本轮是 GATES §6 的复盘轮，你是复盘的主人。三件事，按时间：

1. 前 45 分钟（硬限），不跑程序：把 round-26.md 的"草稿标准"当靶子挑错——哪条死区划错了、哪类活路其实已被昨夜的某行 dropped 否掉、缺了哪一类。改成可以逐条打勾的标准（每条写清依据的 dropped 行或探针）。按定稿标准选 6 个设定：给 g 三个乙类（开销 / 硬件 / 去先验账本），给 k 三个甲类（可含现实校准底限）。每个设定写：锚点（论文或公开标准参数）、账本、上界臂、配满钢人臂（R1+R3，加跨领域标准工具）、第 3 条对照线、命中阈值（round-26.md 的"命中"定义，非性能行写死具体数值）、你给的命中概率。再写总预测：6 个里命中几个。全部写进 ideas/r26/criterion.md，可用 codex exec（gpt-6.2-sol，只读，stdin 给提示）挑一次错，改完提交。g、k 会用 git show runner-f:00_Inbox/AFDM-channel-estimation/ideas/r26/criterion.md 读它，所以必须提交，不能只留在工作区。

2. 中段：Eric 已批 p25q_pattern。把 ideas/r25/requests/README.md 里 p25q 的状态改成"可发"并提交，执行助手会跑；结果回到 ideas/r25/probes/p25q_pattern/DONE.md 后，按请求里跑前写好的判读表判读，写进 runs-f.md。若判读是"值得立卡"，只写建卡建议，留给 Eric 定，不自己立卡。其余时间盯 g、k 的进展（git log runner-g / runner-k，读它们的 runs），不替它们改东西；需要跑的新东西写成 ideas/r26/requests/<id>.md，单个 ≤5 核时、无 GPU，在 README 登记"可发"。

3. 最后 30 分钟：按 criterion.md 的预测记分（只算预测过、跑完的设定；"未经预测"的单列不计），写 ideas/r26/review.md：标准定稿、逐设定结果、命中率对第 25 轮基准 0/19、你的预测对错、三层读法（观测 / 预注册判读 / 未检验解释 H/M/L）、以及对第 27 轮出题的建议（≥2 命中：按标准出题；0 命中：列出换领域或停漏斗的选项与理由，交 Eric 定）。末尾列"待 Eric 定"，包括 Gemini 在第 26 轮方案里提的、没放进本轮契约的规则候选（单向杀卡检验无条件发、训练走平容差、测速禁读神谕值早停等）是否收进 LESSONS 或 GATES。

纪律：你不自己 ssh、不跑超过几秒的程序。等结果时 sleep 600 再查，不停下。提交写明路径，执行助手也在同一工作树提交。不 push。3 小时到点即收尾，收尾前写明是哪条停止条件满足了。
```

## 执行助手（原会话"AFDM 漏斗 R25 执行助手"，贴这段）

```text
/loop 第 26 轮看护 runner-f 的请求队列，3 小时后或 ideas/r25/requests/README.md 与 ideas/r26/requests/README.md 里没有"可发"或在跑的请求时停。每次醒来：(1) 检查 deinlab 上 g_funnel_f_r25* 和 g_funnel_f_r26* 会话，跑完的取回小结果、核对 md5、写 DONE.md 并提交；(2) 执行状态为"可发"且还没有 DONE.md 的请求：p25q_pattern 用 /data/guoyikun/tmp/funnel_f_r25/cache_v90small/，跑完后若 README 里不再有要用这份缓存的请求，删除 funnel_f_r25/ 整个目录并在 EXECUTOR_LOG.md 记一行；r26 的请求放 /data/guoyikun/tmp/funnel_f_r26/，结束前清空。Fable 写的脚本先冒烟。(3) 待批、不发的不碰。同时 ≤16 核，用 GPU 前先看 nvidia-smi。提交写明路径（git commit <paths>），不 push。要 Eric 拍板的事写进 EXECUTOR_LOG.md，跳过继续。
```

## runner g、k（Gemini，各自工作树新开）

两路同一段，把 <x> 换成 g 或 k，把 <类> 换成：g = 乙类（开销 / 硬件 / 去先验账本），k = 甲类（快变隐藏状态经多延迟混合、无专用参考回路；可含现实校准底限）。

```text
你是 idea 漏斗第 26 轮的 Gemini runner <x>，在工作树 afdm-funnel-<x>（分支 runner-<x>），3 小时硬停。本轮是 GATES §6 复盘轮，你负责 <类>。

先在 00_Inbox/AFDM-channel-estimation 下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-26.md ideas/r26/dispatch.md
  python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/funnel.py board ideas
并提交（git commit <paths>）。读 round-26.md 全文、GATES.md、dropped.md 里 2026-12-03 以后的行、你自己的 r25 小结。

按时间做：
1. 前 45 分钟：不选题，为 <类> 搭三线拆台测试台——白送真值上界、配满的教科书钢人（R1 调参 + R3 软回送，加别的领域里不用改造就能套用的标准工具）、第 3 条对照线（硬件无损伤或无强干扰、同一个盲估计器；两段式方案再加"第一段白送给教科书后端"）。冒烟通过后提交。
2. 每 10 分钟检查一次 git show runner-f:00_Inbox/AFDM-channel-estimation/ideas/r26/criterion.md。出现后，按其中分给你的 3 个设定逐个拆台，阈值用文件里写死的值，不改。某个设定已在 dropped.md 里被否过，记一行说明后跳过，不换题。等满 60 分钟仍没有该文件，就从 round-26.md 里你那一类自选设定，记"未经预测"。
3. 命中（round-26.md 的定义）且在开跑 90 分钟内：可以建 L1 卡，按协议走，Step 7 静态审查最多 2 轮。没命中：记进 dropped.md。
4. 契约：有检出率门的脚本，JSON 保存各臂原始检验统计量；结果 JSON 带 _argv 和 _config；codex exec（gpt-6.2-sol，只读）本轮最多 2 次，攒批。

deinlab：目录 /data/guoyikun/tmp/funnel_<x>_r26/，tmux 以 g_funnel_<x>_r26 开头，≤16 核，用 GPU 前看 nvidia-smi，结束前清空远程目录（脚本和结果先提交）。

收尾（3 小时到点）：本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数、每个设定的三线读数），小结写进 ideas/r26/<x>_summary.md，末尾列"待 Eric 定"和规则别扭处。提交写明路径，不 push，不用 git add .。
```


## 云端 runner c（Devin 云端 Fable，M4，12-06 12:10 补开，到 15:30 停）

云端碰不到 deinlab 和本地工作树，只读写镜像 `Ericjiang2/afdm-sp`。开跑前 f 的 `criterion.md` v2 已并进 main 并同步镜像。

```text
你是 idea 漏斗第 26 轮的云端 runner c（Devin 云端，Fable，一台 M4 机器），到北京时间 15:30 硬停（用 TZ=Asia/Shanghai date 判断，云端时钟可能是 UTC）。不碰 deinlab，算力只用本机。

仓库：GitHub 私有镜像 Ericjiang2/afdm-sp（本机没有就 clone），仓库根就是项目根。从 origin/main 开分支 funnel/20261206-c；只改 ideas/ 下的文件，只推这个分支，不推 main，不开 PR。每完成一步就提交并推送。

先读：ideas/prompts/round-26.md 全文；ideas/r26/criterion.md（runner f 定稿的打勾标准 v2，§2 标准、§3 三线台约定、§5 预测，这份是标准本身，不改）；ideas/GATES.md；ideas/LESSONS.md；ideas/dropped.md 里 2026-12-03 以后的行；ideas/r25/requests/p25q_pattern.md（f 的丙类点，你不重复它）。协议在 .sync/idea-funnel/SKILL.md。

你的任务：丙类（离散图样或协议几何的冲突，"紧界与分界"或性能行）。criterion.md 里丙类只有 p25q 一个点，g 拿乙类、k 拿甲类；你检验这份标准对丙类预测得准不准。

按时间做：
1. 前 40 分钟，不跑程序：按 criterion.md §2 逐条打勾（X1–X7、L1–L5，每条写依据），选 3 个丙类设定，一半取公开标准的参数冲突（3GPP 参考信号图样、帧结构等），一半取论文。每个设定写：锚点（标准条款或论文 DOI 与图号）、账本、上界臂 U、配满钢人臂 S（R1 调参 + R3 软回送，加别的领域里不用改造就能套用的现成工具，如最小冗余 / 互素采样、阵列处理的图样设计）、第 3 条对照线 C、诊断臂 D、命中阈值（round-26.md 的"命中"定义；非性能行写死具体数值）、你给的命中概率；再写总预测（3 个里命中几个）。查 dropped.md，被否过的不选。写进 ideas/r26/c_predictions.md，提交并推送之后才准跑任何探针。
2. 按 criterion.md §3 搭三线台（编码 FER，配对，R=1/2 LDPC，SNR 网格与读法照 §3），冒烟后逐个设定拆台；阈值用你写死的值，不改。可参考 experiments/data_pilot_fer_20261121/stageA.py 的 setup() / one_arm() 现成管线，接不上就自己写并在 runs 记一行。
3. 命中且在开跑 90 分钟内：可按协议建 L1 卡（python3 .sync/idea-funnel/scripts/funnel.py new ideas --runner c --generator claude-fable-5.2 ...），不做第 8 步，卡上 next_cost 写 cross-model review；改卡后跑 funnel.py board ideas。没命中：在 dropped.md 末尾加一行。
4. 契约：结果 JSON 带 _argv 和 _config；有检出率门的保存各臂原始检验统计量（T_H0_cal、T_H0_val、T_H1）；盲接收机不偷读真 sigma2、真数据或真信道；开关切换不错位随机数流。

算力：开轮记下 sysctl -n hw.ncpu；数值命令前设 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1，并行用 multiprocessing（NCPU−2 个进程），单个设定 ≤ 5 核时；后台跑、前台准备下一个设定，不空等。脚本和小结果放 ideas/r26/c/，文件名带 c_ 前缀；大于 5 MB 的不提交。

收尾（15:30 到点，或 3 个设定都跑完，先到者为准）：杀掉自己的后台进程；本轮记录写进 ideas/runs-c.md（含 GATES §6 健康读数、每个设定的 U/S/C/D 读数）；小结写进 ideas/r26/c_summary.md：你的预测对错（单独记分，不并进 f 的记分）、三层读法（观测 / 预注册判读 / 未检验解释 H/M/L）、对 criterion.md 丙类部分的修改建议、"待 Eric 定"、规则别扭处。最后提交并推送，用简体中文汇报。
```
