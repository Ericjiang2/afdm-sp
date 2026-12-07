# DONE · p26b_k3_pngrade

status: ok

请求：`ideas/r26/requests/p26b_k3_pngrade.md`（不建卡，结果写进第 26 轮复盘）。
基础代码钉死提交号：`runner-k` 提交 `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763`（与请求正文所记 `9bb0e7dab6d8a8496778edc69cd231a3c913ca46` 在 `k3_twohop_relay_pn.py`、`k2_sbfd_pll_skirt.py`、`k1_ibfd_shared_lo.py`、`r26_common_lp.py`、`class_a_teardown_bench.py` 及 `k3_summary.json` 上逐字节一致）；本分支运行前脚本与 Sol 快检提交号：`71f81be0`。

## 读数（`p26b_readout.txt` 原样输出）

```text
=== p26b_k3_pngrade READOUT ===
runner-k base commit: 74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763 | elapsed_sec: 966.22

[bs_multitap] pn_mode=BS_TR38803_61112_28GHz d2_lags=[0, 3, 5, 8]
  R1 selected steelman : S1_RxSide_DCTWiener | tune scores: {'S1_RxSide_DCTWiener': 0.15, 'S2_TxSide_DCTWiener': 0.15, 'S3_SampleTridiagMAP': 0.15}
  readout_mode         : performance_snr_at_fer_0.1 | HIT=False | clean_control_ok=True
  SNR@0.1              : {'U_imp': 16.87365841074735, 'S_imp': 16.87365841074735, 'C_clean_S': 16.87365841074735, 'U_clean': 16.87365841074735, 'D_true_data': 16.87365841074735}
  headroom (S - U)     : +0.0000 dB  95% CI [0.0, 0.16395951271162815]
  net headroom (S - C) : +0.0000 dB  95% CI [0.0, 0.16395951271162815]
  diag (D - U)         : +0.0000 dB

[bs_singletap] pn_mode=BS_TR38803_61112_28GHz d2_lags=[0]
  R1 selected steelman : S1_RxSide_DCTWiener | tune scores: {'S1_RxSide_DCTWiener': 0.475, 'S2_TxSide_DCTWiener': 0.475, 'S3_SampleTridiagMAP': 0.475}
  readout_mode         : performance_snr_at_fer_0.1 | HIT=False | clean_control_ok=True
  SNR@0.1              : {'U_imp': 22.0, 'S_imp': 21.255856609534685, 'C_clean_S': 21.255856609534685, 'U_clean': 21.56858502398156, 'D_true_data': 21.255856609534685}
  headroom (S - U)     : -0.7441 dB  95% CI [-1.4045870637261078, 0.0]
  net headroom (S - C) : +0.0000 dB  95% CI [0.0, 0.0]
  diag (D - U)         : -0.7441 dB

[ue_multitap] pn_mode=UE_TR38803_6110_28GHz d2_lags=[0, 3, 5, 8]
  R1 selected steelman : S1_RxSide_DCTWiener | tune scores: {'S1_RxSide_DCTWiener': 0.225, 'S2_TxSide_DCTWiener': 0.225, 'S3_SampleTridiagMAP': 0.225}
  readout_mode         : performance_snr_at_fer_0.1 | HIT=False | clean_control_ok=True
  SNR@0.1              : {'U_imp': 16.0, 'S_imp': 16.0, 'C_clean_S': 16.15661831752652, 'U_clean': 16.15661831752652, 'D_true_data': 16.0}
  headroom (S - U)     : +0.0000 dB  95% CI [-0.5356756050655608, 0.5410685615971274]
  net headroom (S - C) : -0.1566 dB  95% CI [-0.5694501403535008, 0.06970091770380542]
  diag (D - U)         : +0.0000 dB

[ue_singletap] pn_mode=UE_TR38803_6110_28GHz d2_lags=[0]
  R1 selected steelman : S1_RxSide_DCTWiener | tune scores: {'S1_RxSide_DCTWiener': 0.3, 'S2_TxSide_DCTWiener': 0.3, 'S3_SampleTridiagMAP': 0.3}
  readout_mode         : performance_snr_at_fer_0.1 | HIT=False | clean_control_ok=True
  SNR@0.1              : {'U_imp': 19.050766937847097, 'S_imp': 19.050766937847097, 'C_clean_S': 19.050766937847097, 'U_clean': 19.050766937847097, 'D_true_data': 19.050766937847097}
  headroom (S - U)     : +0.0000 dB  95% CI [-0.11288898915203499, 0.09538483414842247]
  net headroom (S - C) : +0.0000 dB  95% CI [-0.11288898915203499, 0.09538483414842247]
  diag (D - U)         : +0.0000 dB

-> PRE-REGISTERED VERDICT: 只在自由振荡档成立
```

## 按判读表逐行读出与三层汇报

### 1. 观测（数字）
- **冒烟逐位复现门**：中继相噪开关取 `FREE_15kHz`，在 K3 调参种子 `20266301`（`16` 帧）与评估种子 `20267301`（`220` 帧）上运行：
  - R1 冻结配置逐项复现 `k3_summary.json`（`dct_order = 192`, `best_sm = S1_RxSide_DCTWiener`）；
  - 前三个 SNR 点 `4.0 dB`（`220, 220, 220, 220, 220`）、`6.0 dB`（`219, 220, 219, 219, 220`）、`8.0 dB`（`207, 220, 209, 210, 217`）错帧数与 `k3_summary.json` 全部逐位一致（`mismatches = []`）。
- **两档相噪 × 两工况（`4–26 dB` 步长 `2 dB`，每点 `80` 配对帧，调参各 `16` 帧）**：
  1. `BS_TR38803_61112_28GHz` 多抽头（`d2 = [0, 3, 5, 8]`）：`SNR@0.1` 五臂同为 `16.8737 dB`；余量 `+0.0000 dB` `[0.0000, +0.1640]`，净余量 `+0.0000 dB` `[0.0000, +0.1640]`，`D - U = +0.0000 dB`，`22–26 dB` 全臂 `0/80` 错帧。
  2. `BS_TR38803_61112_28GHz` 单抽头（`d2 = [0]`）：`SNR@0.1` 为 `U = 22.0000 dB`, `S = C = D = 21.2559 dB`（单抽头平坦瑞利衰落曲线较缓，白送 `h1` 的 `U` 在 `22 dB` 比级联盲估多 `2/80` 错帧属有限样本插值与两段式方差权重差异）；余量 `-0.7441 dB` `[-1.4046, 0.0000]`，净余量 `+0.0000 dB` `[0.0000, 0.0000]`。
  3. `UE_TR38803_6110_28GHz` 多抽头（`d2 = [0, 3, 5, 8]`）：`SNR@0.1` 为 `U = 16.0000 dB`, `S = 16.0000 dB`, `C = 16.1566 dB`, `D = 16.0000 dB`；余量 `+0.0000 dB` `[-0.5357, +0.5411]`，净余量 `-0.1566 dB` `[-0.5695, +0.0697]`，`22–26 dB` 全臂 `0/80` 错帧。
  4. `UE_TR38803_6110_28GHz` 单抽头（`d2 = [0]`）：`SNR@0.1` 五臂同为 `19.0508 dB`；余量 `+0.0000 dB` `[-0.1129, +0.0954]`，净余量 `+0.0000 dB` `[-0.1129, +0.0954]`。

### 2. 预注册判决（冻结，一字不改）

| 结果行 | 预注册条件 | 实测对照 | 冻结结论 |
|---|---|---|---|
| **只在自由振荡档成立** | 两档相噪下，多抽头的余量或净余量都 `< 0.5 dB`（地板读法 `< 2.5×`） | BS 多抽头：`+0.0000 / +0.0000 dB < 0.5 dB`；UE 多抽头：`+0.0000 / -0.1566 dB < 0.5 dB`（全部有效性能读数，均通过无相噪检查） | **命中「只在自由振荡档成立」**（K3 的命中出在相噪档次上，不是"发端相位经多径"这个结构；不支持标准，也不算第二处余量） |
| 结构上有余量 | 终端级那一档下，多抽头命中（`>= 1.0 dB` 或 `>= 5×`），而单抽头不命中 | UE 多抽头未命中（`0.00 dB`） | 不满足 |
| 其间 | 其余 | — | 不满足 |

- 跑前预测核分（Fable 11:55）：
  - Fable 给「**只在自由振荡档成立 0.70** / 结构上有余量 0.10 / 其间 0.20」——实测命中最高概率分支（`0.70`）。

### 3. 候选解释（未检验，标把握度）
- **[H]（未检验）** TR 38.803 §6.1.11.2 基站模型与 §6.1.10 终端模型在 `60 kHz` 子载波间隔下的单符号相位漂移均方根分别仅约 `1.87°` 与 `4.19°`，第二跳 `8` 样点首尾相位差均方根仅约 `0.68°` 与 `2.77°`：既远低于触发第 0 轮频域 PT-RS 失锁的门限（自由振荡 `15 kHz` 约 `101.6°`/符号），其多径非对易残差也比热噪声低超过 `25 dB`，因此单一公共相位跟踪（`S1_RxSide_DCTWiener`）直接贴平上界与无相噪基线。

## 命令

```bash
tmux new -d -s g_funnel_f_r26_p26b "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r26/p26b/run.sh all'"
# run.sh 顺序执行：
# 1) timeout 6m  python -B p26b_k3_pngrade.py smoke --k3-json k3_summary.json --workers 16 --out p26b_smoke.json
# 2) timeout 18m python -B p26b_k3_pngrade.py run --workers 16 --n-tune 16 --n-eval 80 --out p26b_out.json
# 3) python -B p26b_k3_pngrade.py readout --out p26b_out.json > p26b_readout.txt
```

## 种子与脚本改动说明

- 冒烟：`seed_tune = 20266301`（`16` 帧）、`seed_eval = 20267301`（`220` 帧，核对 `[4, 6, 8] dB`）。
- 正式运行（全部使用 K3 未使用的新种子，每工况调参 `16` 帧、评估 `80` 帧）：
  - `bs_multitap`：`seed_tune = 20266401`, `seed_eval = 20267401`
  - `bs_singletap`：`seed_tune = 20266451`, `seed_eval = 20267451`
  - `ue_multitap`：`seed_tune = 20266501`, `seed_eval = 20267501`
  - `ue_singletap`：`seed_tune = 20266551`, `seed_eval = 20267551`
- 相对 `k3_twohop_relay_pn.py` 的实现注记（经 `gpt-6.2-sol` 跑前快检 `ideas/r26/ext/sol_p26ab_check_out.md` 核对）：
  1. 复用原模块 `_run_u_oracle_k3` 与 `_run_s_steelman_k3`，仅增加中继 `pn_mode` 切换；
  2. 按 Sol 快检意见，将 BS/UE 档的接收端先验 `sig2_1x` 改为按中继实际 `1x` 采样率 FFT 频点精确计算（修正直接套用 K2 `4x` 积分导致的 `62%` / `43%` 高估），调参 SNR 点取 `[12, 14, 16, 18, 20] dB`，并在判读前显式校验四工况有效交点与无相噪对照。

## 用时与资源

| 阶段 | `/usr/bin/time` | 核时 | 请求上限 |
|---|---|---:|---:|
| 冒烟（16 进程） | `wall=222.43 user=3339.27 sys=49.13` | 0.94 | — |
| 正式（16 进程，2 档 × 2 工况 × 80 帧） | `wall=966.75 user=13243.95 sys=258.92` | 3.75 | ≤ 4.8（`timeout 18m`） |

无 GPU，无大文件留存；远程 `/data/guoyikun/tmp/funnel_f_r26/` 在 `p26b` 取回核对后已清空。

## md5（远程 = 本地）

```text
2aab775fc300fa4579df1c7c12396371  p26b_out.json
c099e4eac5cf7061976ef27fb25d87cf  p26b_readout.txt
dcefdea50dbbecfe7c9aba080d723c67  p26b_run.log
562832a7e5ac50e264f5e76142abbf28  p26b_smoke.json
```
