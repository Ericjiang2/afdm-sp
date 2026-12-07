# DONE · p27t_toybatch

status: ok

请求：`ideas/r27/requests/p27t_toybatch.md`（读法表与预测跑前写定，执行助手未改）。**请求自述：只有合成用户，不出判决，数字不当证据。**
脚本：`ideas/r27/probes/p27r_repair/` 下的 `p27t_toybatch.py`、`toy_refgauge.py`、`run_toybatch.sh`（runner f 提交 `624f9f910`），执行助手冒烟前通读，未发现明显错误，未改动。依赖按 p25q 的布局上传（见下文"命令"）。结果 JSON `_config.sha256` 中六个脚本的 sha256 与本地工作树逐一一致（`p27t_toybatch.py` `03662628…`、`toy_refgauge.py` `9da03d7e…`、`p27r_repair.py` `cd072d4d…`、`p27q_finegrid.py` `00cea2c3…`、`p25q_pattern.py` `bce795a7…`、`p25n_phase.py` `409be28b…`）。

## 读数（`p27t_readout.txt` 原样输出）

```text
pattern  d draws   GENIE  SYNC_LOO  REFGAUGE     loss SYNC (dB) [95%]  loss REF  alias  resid
F1a      1   100   -4.37     -4.19     -2.70     +0.18 [+0.13, +0.24]     +1.68  0.005  0.191
F1b      1   100   -4.05     -3.93     -2.47     +0.12 [+0.08, +0.16]     +1.58  0.000  0.199
F2a      2   100   -4.36     -3.52     -2.67     +0.85 [+0.71, +1.00]     +1.69  0.235  0.273
F2b      2   100   -4.46     -3.77     -2.72     +0.69 [+0.57, +0.82]     +1.74  0.215  0.272
F3a      3   100   -4.24     -3.48     -2.64     +0.76 [+0.65, +0.87]     +1.60  0.020  0.332
F3b      3   100   -4.31     -3.27     -2.67     +1.04 [+0.90, +1.19]     +1.64  0.025  0.383
R22      1   100   -4.66     -4.39     -2.67     +0.27 [+0.21, +0.33]     +1.98  0.000  0.222
R21      4   100   -4.83     -3.53     -2.75     +1.30 [+1.14, +1.46]     +2.08  0.135  0.419
R23      4   100   -4.66     -3.27     -2.68     +1.38 [+1.20, +1.57]     +1.97  0.040  0.443
TOY ONLY: synthetic users, no track; these numbers are not evidence for or against the lead, they inform whether to run p27q / p27r as written.
```

列义（脚本）：GENIE / SYNC_LOO / REFGAUGE 为载荷时刻对公共相位不变的预测误差（dB，各次抽样两用户线性平均后再平均）；`loss SYNC` = SYNC_LOO − GENIE（区间为对抽样自助 95%）；`loss REF` = REFGAUGE − GENIE；`alias` = SYNC_LOO 拟合的频移规范偏移超过 600 Hz 的用户比例（每图样 200 个用户）；`resid` = SYNC_LOO 残余相位均值（rad）。

## 按请求读法表逐行读出（执行助手只做对照，不替 runner f 选建议）

| 读法行 | 跑前条件 | 实测 | 是否满足 |
|---|---|---|---|
| 1 | `d ≥ 3` 的图样定错别名比例 ≥ 10%，而 `d = 1` 的 < 3% | `d = 1`：F1a 0.005、F1b 0.000、R22 0.000（都 < 3%）。`d ≥ 3`：F3a 0.020、F3b 0.025、R21 0.135、R23 0.040；四个合并为 0.055 | **按合并读不满足；按单个图样读只有 R21 满足**（表里没写按哪种读，留给 runner f） |
| 2 | 各图样定错别名比例都 < 3% | F2a 0.235、F2b 0.215、R21 0.135、R23 0.040 均 ≥ 3% | 否 |
| 3 | SYNC_LOO 损失 `d = 3` 两图样平均 − `d = 1` 两图样平均 < 0.5 dB | `d = 3`（F3a、F3b）平均 +0.90 dB；`d = 1` 取 F1a、F1b 平均 +0.15 dB，差 +0.75 dB（若三个 `d = 1` 图样连 R22 一起平均为 +0.19 dB，差 +0.71 dB） | 否 |
| 4 | 其余 → 照实记数 | — | 行 1 有歧义，见上 |

另记（照实，不解释）：别名比例最高的是 `d = 2` 的 F2a（0.235）和 F2b（0.215），高于所有 `d ≥ 3` 图样。

跑前预测对照（Fable）：

| 预测 | 给的概率 | 实测 |
|---|---:|---|
| `d ≥ 3` 的图样定错别名 ≥ 10% | 0.55 | 合并 0.055；单个只有 R21 0.135 |
| SYNC_LOO 损失 `d = 3` 比 `d = 1` 大 ≥ 0.5 dB | 0.65 | +0.75 dB（F 系列）——成立 |
| REFGAUGE 损失在九个图样上都落在 2.0–3.2 dB | 0.60 | 1.58–2.08 dB，只有 R21（2.08）在区间内——不成立 |
| R22（d = 1）损失比 R21、R23（d = 4）都小 ≥ 0.5 dB | 0.55 | SYNC_LOO：0.27 对 1.30 / 1.38，成立；REFGAUGE：1.98 对 2.08 / 1.97，不成立（预测没写哪种损失） |

## 命令

```bash
# 上传布局（R=/data/guoyikun/tmp/funnel_f_r27/p27t）
#   $R/code/: p27t_toybatch.py toy_refgauge.py p27r_repair.py run_toybatch.sh   (r27/probes/p27r_repair/)
#             p27q_finegrid.py p27q_select.py                                    (r27/probes/p27q_finegrid/)
#             p25q_pattern.py p25q_pattern.json                                  (r25/probes/p25q_pattern/)
#             p25n_phase.py                                                      (r25/probes/p25n_phase/)
#   $R/r24/p24_cheb_est.py                                                       (r24/probes/)
#   $R/r19/*.py  (22 个，r19/fable/probes/*.py)
# 冒烟（读数不记）
ssh deinlab "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27t/code/run_toybatch.sh smoke'"
# 正式
tmux new -d -s g_funnel_f_r27_p27t "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27t/code/run_toybatch.sh full'"
# 内部（_argv 原样）：timeout 30m python -B /data/guoyikun/tmp/funnel_f_r27/p27t/code/p27t_toybatch.py run --out /data/guoyikun/tmp/funnel_f_r27/p27t/out/p27t_toybatch.json --procs 16 --draws 100 --seed 27500000
# 然后 p27t_toybatch.py readout --out .../p27t_toybatch.json | tee p27t_readout.txt
```

## 种子

- 冒烟：27590000 起，每图样 2 次抽样。
- 正式：27500000 起，每图样 100 次抽样（`default_rng([seed + i, 27])`，九个图样共用同一组种子），每次两个合成用户；读数自助种子 27。

## 用时与资源

| 阶段 | `/usr/bin/time` | 核时 | 请求上限 |
|---|---|---:|---:|
| 冒烟（16 进程，18 次抽样） | `wall=19.35 user=167.04 sys=1.06` | 0.05 | — |
| 正式（16 进程，900 次抽样） | `wall=555.09 user=8773.99 sys=10.07` | 2.44 | 约 1.8（硬上限 8，`timeout 30m`） |

正式运行实际核时 2.44，超过请求的估计 1.8，但在硬上限 8 以内。开始 2026-12-06T21:51:42Z，结束 22:00:58Z（北京时间 05:51–06:01）。无 GPU。

## md5（远程 = 本地）

```text
09910c77a468f55d4124b7c9697b840c  p27t_toybatch.json
c2c4cfcc5de5996c111de0ab3724539e  p27t_toybatch.log
05eb3d40ff716412229c5060cd80e88d  p27t_readout.txt
03284c7d76a52987318fd8fef38b5030  p27t_toybatch.py（上传前后一致）
5af195203d94986e469afa820cee5626  toy_refgauge.py（上传前后一致）
1b41221257f97ae50991b4668899ba9e  p27r_repair.py（上传前后一致）
28cb3b625f9d97a4aa962d43432a15f6  run_toybatch.sh（上传前后一致）
```

远程 `/data/guoyikun/tmp/funnel_f_r27/p27t/` 已在取回核对后删除。
