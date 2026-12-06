**修正后再启动 `holdout2`。** 静态核验确认试验种子零重叠，主判决门槛与预注册一致。输出路径仍可能覆盖原留出结果，预注册的种子证明也需要更正。

| 检查项 | 结论 |
|---|---|
| 新种子与区间 | `20279901 = 20269901 + 10000`。主评估点为 `{17, 19, 22}` dB，跨度正好 5 dB。按代码枚举三类样本偏移和两类随机数流，主流与杂波采集流交叉比较后，与 `tune`、`dev`、原 `holdout` 的交集都为 0。开发集枚举包含第 1 步诊断。 |
| 原留出集 | 原种子 `20269901`、`{16, 19, 22}` dB、样本量和数值判决路径保留。原汇总与归档提交一致，`PASS_PRIMARY = false`，卡片保留了 `16 dB` 的 `2.44× [2.00×, 3.08×]`。重跑的 JSON 会多出两个字段，见下方修复。 |
| 冻结方法与门槛 | 空域白化、仿射斜率规范投影、冻结配置、六个全双工对手及每点 `160/300/150` 样本量均保留。误帧率地板为 `≥ 0.01`，比值 A/S 门槛分别为 `2.5×/2.0×`、`5.0×/3.5×`。检出率在 `17 dB` 评估，A/S 门槛分别为 `+8/+5`、`+15/+10` 个百分点。 |
| 准入、输出与判决 | 默认检查原汇总存在，并另写含 `_argv` 和 `_config` 的汇总。`PASS_PRIMARY` 只合取两项 A 档判据。启动检查可抛错中止，真值上界余量在新分支仅作读数。路径参数仍可绕过指定文件。 |
| 辅助块与执行顺序 | 原预注册 §2 的主判决只用 AFDM 主网格，因此可沿用原汇总的 OFDM 同跑和五项稳健性读数。启动用的无相噪 OFDM 检查仍保留。第 1 步报告记载仅用开发集、耗费 `0.93` 核时，未发现共用代码错误。第 2 步仍待单独提交，第 3–4 步尚未执行。 |

**跑前修复**

1. **锁定准入与输出文件。** 当前可用任意现存文件满足 `--holdout-summary-path`，也可用 `--out-json l2_h05_holdout_summary.json` 覆盖原汇总。仅在 `holdout2` 分支检查指定的原汇总，并将输出限定为 `l2_h05_holdout2_summary.json`。 [参数定义](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_h05_fd_isac_common_lo.py:1570) · [准入与输出分支](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_h05_fd_isac_common_lo.py:1816)
2. **恢复原留出汇总的字段结构。** `holdout_summary_path` 和 `p2_detail.eval_block` 只应出现在 `holdout2` 输出中。 [配置写入](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_h05_fd_isac_common_lo.py:1841) · [检出率明细](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_h05_fd_isac_common_lo.py:1986)
3. **更正 §5 的种子证明。** 新分支四个块基址的正确模余数为 `{5720, 7419, 7619, 7919}`。原留出块基址的余数也整体写高了 1。建议直接记录完整枚举公式 `B + 块偏移 + 样本类别偏移 + 10007*i + 流偏移`，以及三组交集均为 0 的结果。 [预注册第 59 行](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r24/PREDICTIONS_h05.md:59)
4. **同步卡片的当前待办。** 第 11 行仍写着待裁定，并建议移除白化与斜率投影。改为已批准的单次新种子收窄试验，保持完整冻结方法。原观测与判决照录。同处可追加一条勘误：原记录称其余子判据均有至少 `2.08×` 余量，但 `19 dB` 的置信下界相对 A 档门槛只有 `3.59/2.00 ≈ 1.80×`。 [卡片待办](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261205-h05.md:11) · [原汇总 19 dB 判据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_h05_holdout_summary.json:2052)

本次只读文件、Git 差异和整数枚举，未运行仿真。

STATIC_AUDIT_VERDICT: FIX_REQUIRED