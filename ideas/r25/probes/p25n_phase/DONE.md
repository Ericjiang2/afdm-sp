# DONE · p25n_phase

status: ok

请求 `ideas/r25/requests/p25n_phase.md`（以 01:05 修订为准）。脚本 `p25n_phase.py`（Fable 写；执行助手改动见下，提交 892ac0147），启动器 `run.sh`（本目录）。

## 读数（`readout` 原样输出，`p25n_readout.txt`）

```
== tuning tracks (selection)
arm               rate  alpha resid_rms    p90  >1rad |shift|p90   GENIE - arm (dB, mean [95% CI])
GENIE           3.1627   0.03     0.000  0.000  0.000          0   
RAW             1.5617    0.1     1.428  1.679  0.496       1762   
AGG             2.5697   0.03     1.144  1.690  0.363       1380   
CHAIN           2.7989   0.03     1.233  1.824  0.414       1232   
LOO             2.8469   0.03     1.205  1.828  0.395         56   
LOO8            2.7216   0.03     1.209  1.836  0.396         76   
LOOE            2.9049   0.03     1.123  1.820  0.363         47   
SYNC_LOO        3.0217   0.03     0.612  1.088  0.132         56   
LOO_TRUTHINIT   3.0957   0.03     0.156  0.248  0.002          0   
SYNC            3.0015   0.03     0.587  1.039  0.122         76   
== held-out tracks (scored)
arm               rate  alpha resid_rms    p90  >1rad |shift|p90   GENIE - arm (dB, mean [95% CI])
GENIE           3.2844   0.03     0.000  0.000  0.000          0   
RAW             1.6512    0.1     1.440  1.686  0.505       1820   +6.128 [+5.884, +6.360]
AGG             2.6617   0.03     1.169  1.747  0.383       1377   +2.153 [+1.998, +2.317]
CHAIN           2.9013   0.03     1.194  1.804  0.396       1247   +1.307 [+1.192, +1.416]
LOO             2.9696   0.03     1.172  1.820  0.385         60   +1.071 [+0.991, +1.155]
LOO8            2.8327   0.03     1.174  1.826  0.379         94   +1.551 [+1.430, +1.670]
LOOE            2.9880   0.03     1.114  1.854  0.350         48   +1.009 [+0.909, +1.098]
SYNC_LOO        3.1243   0.03     0.591  1.092  0.123         45   +0.542 [+0.479, +0.605]
LOO_TRUTHINIT   3.2194   0.03     0.165  0.279  0.004          0   +0.219 [+0.174, +0.266]
SYNC            3.1175   0.03     0.575  1.047  0.112         69   +0.564 [+0.495, +0.630]
CHECKS {"genie_reproduces_p25c": true, "constant_phase_invariance": true, "raw_collapses": true} | 20 Hz shift rate diff (readout) 0.07846334327004989
MARGIN = GENIE - SYNC_LOO (held-out tracks) = +0.542 dB [+0.479, +0.605]  -> NO_MARGIN
readout: GENIE - LOO_TRUTHINIT = +0.219 dB [+0.174, +0.266]  (refinement started at the true phases)
readout: GENIE - SYNC = +0.564 dB [+0.495, +0.630]  (global synchronization without refinement)
readout: GENIE - CHAIN = +1.307 dB [+1.192, +1.416]  (chain only)
readout: GENIE - AGG = +2.153 dB [+1.998, +2.317]  (correlation-phase tracking)
core seconds per track 263.1
```

- 判决：钢人池（`LOO`、`LOO8`、`LOOE`、`SYNC_LOO`）里调参速率最高的是 `SYNC_LOO`（3.0217）；`MARGIN` = +0.542 dB（均值 < 0.75）→ **`NO_MARGIN`**。
- 列含义：`rate` 为所选 α 下的均值速率（bit/s/Hz）；`resid_rms`、`p90`、`>1rad` 是去掉规范（常数和频移）后窗前最后 40 ms 的残余相位均方根（弧度）、其 90 分位、偏差超 1 弧度的比例；`|shift|p90` 为残余诊断找到的规范频移绝对值的 90 分位（Hz）。配对：等效 SINR dB，24 条留出轨迹，`P24.paired`（4000 次，种子 779）。调参轨迹上不算配对（见改动 2）。
- 各臂入选 α：`RAW` 0.1，其余全部 0.03（在调参轨迹上选）。

## 实现检查

1. `GENIE` 调参速率 3.162734948（p25c 存档 3.162735，容差 0.002），α = 0.03。通过。
2. 常数相位不变性：9 档速率最大变化，调参 4.4e-15、留出 3.6e-15（≤ 1e-6）。通过。读出：20 Hz 公共频移的最大速率变化，调参 0.0675、留出 0.0785。
3. `GENIE − RAW` = +6.128 dB（≥ 3）。通过。
4. 图样断言（无两次探测共用 0.5 ms 时隙；`setup_pattern` 时刻 = tick × 0.25 ms；窗前 80 次在前）在 `run` 开头执行，未触发。C10s 窗内两次探测在 tick 2、5，没有 tick 0（所以 `stats_setup` 的 `times <= 0` 只取到窗前探测）。
5. 真实相位只用于 `GENIE`、`LOO_TRUTHINIT` 起点、残余诊断：Sol 静态核对 OK（见下）。

## 命令

```
tmux new -d -s g_funnel_f_r25_p25n "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25n/run.sh'"
# run.sh: timeout 40m p25n_phase.py run --procs 8 --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small --out $R/out/p25n_phase.json
#         p25n_phase.py readout --out $R/out/p25n_phase.json | tee $R/out/p25n_readout.txt
```

`P24_DIR`、`R19_PROBES` 指向 p25b 布置里的副本（md5 与本地 `r24/probes/p24_cheb_est.py`、`r19/fable/probes/p11_s1_killtest1.py` 相同）。运行区间 2026-12-05T17:12:49 – 17:39:44 UTC。JSON `_config.sha256`：`p25n_phase.py` 409be28b…5bce31。

## 种子

调参 45700–45723（24，`tune_00`），留出 46100–46123（24，`learn_00`），取自 JSON `_config`；相位 `SeedSequence(轨迹种子, spawn_key=(9251206,))`。未生成新轨迹。冒烟：调参、留出各取第 1 条（45700、46100）。

## 资源

| 运行 | TIME | 核时 | 上限 |
|---|---|---|---|
| 正式（8 进程） | wall=1614.28 user=12623.09 sys=4.24 | 3.51 | 5.4 |
| 冒烟（2 进程，2 条轨迹） | wall=242.45 user=483.68 sys=0.37 | 0.13 | — |

无 GPU。每条轨迹 263 核秒。`selftest` 1.85 秒。

## md5（远程 = 本地）

```
d01ea3244a8f9603523571975a18a6d9  p25n_phase.json
283dc68ab25d243003885e4a20eb762b  p25n_phase.log
a083fbb84c222e6ba59504542ea7c4d2  p25n_readout.txt
```

## 执行助手对脚本的改动（892ac0147；臂的定义、常数、种子、判决规则未改）

1. `ARMS` 里 `SYNC_LOO` 出现两次（`RIVALS` 已含它），默认 `--arms` 下每个时段的速率被记两次（数组 (24, 6, 9) 而非 (24, 3, 9)）。去重。Sol：`paired` 先对时段求平均，原写法不改变任何轨迹的权重。冒烟用的是去重后的脚本。
2. Sol 第 5 条：修订第 3 条要求全部配对读数在留出轨迹上算，原脚本对调参轨迹也算配对并打印。改为只在 `learn` 上算；调参轨迹只用于选 α 和选钢人。（冒烟用的是改前的脚本，冒烟输出里有调参配对。）

## Sol 快检（`sol_check_prompt.md` / `sol_check_out.md`）

- 1 真实相位的使用范围、2 `refine` 内插排除被对齐的那次、3 因果（无 tick 0）、4 `ARMS` 去重：OK。
- 5：已改（上文改动 2）。
- 6：未改。(a) `elements` 在超过 2·S2 的元素不足 20 个时退回取功率最大的 20 个，会收进低于门限的元素，这与请求"至多 150 个、且功率超过 2 倍噪声"的字面不同；这是 Fable 写的规则，属臂的定义，未改，本次运行中触发了几次没有统计。(b) 输出目录不存在时最后写文件会失败：`run.sh` 先 `mkdir -p`，未改脚本。
