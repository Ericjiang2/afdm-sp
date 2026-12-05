# 第 23 轮：两篇论文的实测校准（Eric 2026-12-05）

本轮不出题，只做门槛校准测量。协议在 `ideas/calibration/ext/replay/MEASURE_PROTOCOL.md`（提交 7a38d3e19），runner 不读。
抽签结果：池号 10 交给 runner f（Fable），池号 22 交给 runner h（Gemini 4 Carbon high）；池号 29 是替补，由 Claude 安排。
GATES §6 计数：本轮不出题，计不计入由 Eric 定（待定）。第 22 轮的记录还没有并进 main；本轮同步清单不含 `cards/` 和 `dropped.md`，不会覆盖分支上的记录。

## runner f

```text
你是 runner f，在 afdm-funnel-f 工作树（分支 runner-f）做第 23 轮。这一轮不出题，只做一次门槛校准测量，测完、报告写完就可以结束。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/prompts/round-23.md
然后提交。读 GATES.md（尤其第 1、4、5 节）。不要读 ideas/calibration/ 目录。

要测的论文：Block-Wise Index Modulation and Receiver Design for High-Mobility OTFS Communications，IEEE TCOM 2023，https://doi.org/10.1109/tcomm.2023.3288568

要回答的问题：在这篇论文主图的设定下，按 GATES 第 1 节把对手配满之后，论文方法还剩多少余量。余量还在、余量没了，都是有效结果，没有预期方向。

1. 复现原图正常点：在主图上，论文方法和它自己的基线各取一个工作点复现，误差 ≤ 0.5 dB。复现不上、而且原因是原文没写清设定时，记为"锚点不可用"，写明原因后停下，不要换论文。
2. 定对手：投稿时已发表的、同信息下最强的方法，要求 R1 调参、配平资源（同频谱效率、同开销、同能量）、按 R3 给对等的迭代反馈；没有同设定的已发表方法时，再加一条教科书钢人。对手表交 codex exec（gpt-6.2-sol，只读模式）审过再定。
3. 正式运行前先预注册并提交：工况点、信噪比网格、帧数（CI 半宽 ≤ 0.25 × 0.75 dB）和判定规则。
4. 读数：在主图的目标误码率或误帧率处，取论文方法对配满对手的配对差（dB），给点估计和配对 95% CI。对照 GATES 第 4 节性能行的 A 列，写一行结论："余量在"、"余量没了"或"判不了"。

不建卡，不查被引数和评价类信息。远程计算用 deinlab，按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/calib_f_r23/，tmux 会话名以 g_calib_f_r23 开头；同时最多 20 核，合计 ≤ 10 核时，单次正式运行 ≤ 5 核时。结果 JSON 带 _argv 和 _config。小结果回传，大文件留在远程，记下路径和 md5；结束前清空远程目录。

产出提交到 runner-f 的 ideas/r23/f/：预注册、脚本、结果、Sol 的提示和回答，以及 REPORT.md（复现读数、对手表、正式读数、结论那一行、局限）。不 push。
```

## runner h

```text
你是 runner h，在 afdm-funnel-h 工作树（分支 runner-h）做第 23 轮。这一轮不出题，只做一次门槛校准测量，测完、报告写完就可以结束。

先在 00_Inbox/AFDM-channel-estimation 目录下运行：
  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/prompts/round-23.md
然后提交。读 GATES.md（尤其第 1、4、5 节）。不要读 ideas/calibration/ 目录。

要测的论文：OTFS-SCMA: A Downlink NOMA Scheme for Massive Connectivity in High Mobility Channels，IEEE TWC 2023，https://doi.org/10.1109/twc.2023.3236383

要回答的问题：在这篇论文主图的设定下，按 GATES 第 1 节把对手配满之后，论文方法还剩多少余量。余量还在、余量没了，都是有效结果，没有预期方向。

1. 复现原图正常点：在主图上，论文方法和它自己的基线各取一个工作点复现，误差 ≤ 0.5 dB。复现不上、而且原因是原文没写清设定时，记为"锚点不可用"，写明原因后停下，不要换论文。
2. 定对手：投稿时已发表的、同信息下最强的方法，要求 R1 调参、配平资源（同用户数、同过载率、同频谱效率、同能量）、按 R3 给对等的迭代反馈；没有同设定的已发表方法时，再加一条教科书钢人。对手表交 codex exec（gpt-6.2-sol，只读模式）审过再定。
3. 正式运行前先预注册并提交：工况点、信噪比网格、帧数（CI 半宽 ≤ 0.25 × 0.75 dB）和判定规则。
4. 读数：在主图的目标误码率或误帧率处，取论文方法对配满对手的配对差（dB），给点估计和配对 95% CI。对照 GATES 第 4 节性能行的 A 列，写一行结论："余量在"、"余量没了"或"判不了"。

不建卡，不查被引数和评价类信息。远程计算用 deinlab，按项目 CLAUDE.md 的规矩：目录 /data/guoyikun/tmp/calib_h_r23/，tmux 会话名以 g_calib_h_r23 开头；同时最多 20 核，合计 ≤ 10 核时，单次正式运行 ≤ 5 核时；用 GPU 前先看 nvidia-smi。结果 JSON 带 _argv 和 _config。小结果回传，大文件留在远程，记下路径和 md5；结束前清空远程目录。

产出提交到 runner-h 的 ideas/r23/h/：预注册、脚本、结果、Sol 的提示和回答，以及 REPORT.md（复现读数、对手表、正式读数、结论那一行、局限）。不 push。
```
