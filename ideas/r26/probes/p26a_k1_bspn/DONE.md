# DONE · p26a_k1_bspn

status: ok

请求：`ideas/r26/requests/p26a_k1_bspn.md`（含 11:56 补加的关杂波读数，均在运行前写死）。
基础代码钉死提交号：`runner-k` 提交 `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763`（与请求正文所记 `9bb0e7dab6d8a8496778edc69cd231a3c913ca46` 在 `k1_ibfd_shared_lo.py`、`k2_sbfd_pll_skirt.py`、`r26_common_lp.py`、`class_a_teardown_bench.py` 及 `k1_summary.json` 上逐字节一致）；本分支运行前脚本与 Sol 快检提交号：`71f81be0`。

## 读数（`p26a_readout.txt` 原样输出）

```text
=== p26a_k1_bspn READOUT ===
runner-k base commit: 74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763 | elapsed_sec: 382.75

[1] K1 under TR 38.803 §6.1.11.2 BS Model 2 (fc=28 GHz, CNR=+40 dB, OFDM, N=220)
  R1 selected steelman : S3_DomTap | tune scores: {'S1_MultiTapLS': 0.125, 'S2_CommonWiener_BEM': 0.08333333333333333, 'S3_DomTap': 0.020833333333333332, 'S4_IndepTapFusion': 0.020833333333333332, 'S5_RedCal_AngSync_X7': 0.052083333333333336}
  U clean check        : U_clean - C_clean_S = -0.1105 dB (<= 0.3 dB: True)
  readout_mode         : performance_snr_at_fer_0.1
  SNR@0.1              : {'U_imp': 6.634683322711724, 'S_imp': 7.37798579177108, 'C_clean_S': 6.656994059109435, 'U_clean': 6.5465060793179815, 'D_true_data': 7.1302591680238825}
  headroom (S - U)     : +0.7433 dB  95% CI [0.30049801289610123, 1.211320302606933]
  net headroom (S - C) : +0.7210 dB  95% CI [0.30728609740094387, 1.1689762926869096]
  diag (D - U)         : +0.4956 dB
  X7 diagnostic S5     : mode=performance_snr_at_fer_0.1 snr@0.1={'U_imp': 6.634683322711724, 'S_imp': 8.059058601849525, 'C_clean_S': 6.656994059109435, 'U_clean': 6.5465060793179815, 'D_true_data': 7.1302591680238825}
  -> PRE-REGISTERED VERDICT (Readout 1): 其间

[2] K1 Free-Running 15 kHz LO with Clutter OFF (OFDM, N=80)
  U clean check        : U_clean - C_clean_S = +0.0644 dB (<= 0.3 dB: True)
  readout_mode         : floor_ratio_top2
  SNR@0.1              : {'U_imp': 5.82383363628651, 'S_imp': None, 'C_clean_S': 5.662204926976578, 'U_clean': 5.72656378262134, 'D_true_data': 5.82383363628651}
  top2_points          : {'21.0dB': {'N': 80, 'FER_U_raw': 0.0, 'FER_S_raw': 0.55, 'FER_C_raw': 0.0, 'FER_D_raw': 0.0, 'headroom_ratio_S_over_U': 88.0, 'headroom_ratio_ci95': [70.99999999999999, 106.99999999999999], 'net_ratio_S_over_C': 88.0, 'net_ratio_ci95': [70.99999999999999, 106.99999999999999], 'point_pass': True}, '23.0dB': {'N': 80, 'FER_U_raw': 0.0, 'FER_S_raw': 0.525, 'FER_C_raw': 0.0, 'FER_D_raw': 0.0, 'headroom_ratio_S_over_U': 84.0, 'headroom_ratio_ci95': [66.99999999999999, 102.99999999999999], 'net_ratio_S_over_C': 84.0, 'net_ratio_ci95': [66.99999999999999, 102.99999999999999], 'point_pass': True}}
  -> PRE-REGISTERED VERDICT (Readout 2): S 到不了 0.1（仍 ≥ 1.0 dB 分支：K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现）
```

## 按判读表逐行读出与三层汇报

### 1. 观测（数字）
- **冒烟逐位复现门**：开关取 `FREE_15kHz`、有杂波（`+40 dB`），在 K1 调参种子 `20266101`（`16` 帧）与评估种子 `20267101`（`220` 帧）上运行：
  - R1 冻结配置逐项复现 `k1_summary.json`（入选 `S5_RedCal_AngSync_X7`，各臂调参得分一致）；
  - `primary_ofdm_cnr40` 前两个 SNR 点 `1.0 dB`（`U=196, S=220, C=193, U_clean=190, D=220`）与 `3.0 dB`（`U=134, S=220, C=128, U_clean=128, D=220`），以及 `13–23 dB` 切片前两点 `13.0 dB`（`0, 197, 0, 0, 183`）与 `15.0 dB`（`0, 163, 0, 0, 151`）错帧数全部逐位一致（`mismatches = []`）。
- **读数 1（TR 38.803 §6.1.11.2 基站相噪 Model 2 缩至 28 GHz，杂波 `+40 dB`，`N = 220` 配对帧）**：
  - 无相噪 `U` 检查：`SNR@0.1(U_clean) - SNR@0.1(C_clean_S) = 6.5465 - 6.6570 = -0.1105 dB`（`|差| <= 0.3 dB`，通过）。
  - R1 在独立调参集（`seed_tune = 20266201`，`16` 帧）入选 `S3_DomTap`（与 `S4_IndepTapFusion` 同为 `0.02083`）。
  - 评估集（`seed_eval = 20267201`）`SNR@0.1`：`U_imp = 6.6347 dB`，`S_imp = 7.3780 dB`，`C_clean_S = 6.6570 dB`，`D_true_data = 7.1303 dB`（单列 `S5_RedCal_AngSync_X7 = 8.0591 dB`）。
  - 余量 `S - U = +0.7433 dB`（配对 95% CI `[+0.3005, +1.2113] dB`）；净余量 `S - C = +0.7210 dB`（配对 95% CI `[+0.3073, +1.1690] dB`）；诊断 `D - U = +0.4956 dB`。在 `13–23 dB` 全部点上 `U / S / C / D` 均为 `0/220` 错帧。
- **读数 2（自由振荡 `f3dB = 15 kHz` 不变，关掉杂波，`N = 80` 配对帧）**：
  - 无相噪 `U` 检查：`SNR@0.1(U_clean) - SNR@0.1(C_clean_S) = 5.7266 - 5.6622 = +0.0644 dB`（`<= 0.3 dB`，通过）。
  - `U_imp` 在 `5.8238 dB` 过 `FER = 0.1`（`9 dB` 起 `0/80` 错帧）；`D_true_data` 同样在 `5.8238 dB` 过 `0.1`（`D - U = 0.0000 dB`，`9 dB` 起 `0/80` 错帧）；而 `S_imp` 在 `1–23 dB` 全程未降到 `0.1` 以下，`21 dB` 与 `23 dB` 分别卡在 `44/80 (0.550)` 与 `42/80 (0.525)`（地板比值 `88.0×`、`84.0×`）。

### 2. 预注册判决（冻结，一字不改）

| 判读项 | 预注册条件 | 实测对照 | 冻结结论 |
|---|---|---|---|
| U 的检查 | 无相噪时 `|U - C| <= 0.3 dB` | 读数 1：`-0.1105 dB`；读数 2：`+0.0644 dB` | **通过**（判读有效） |
| 读数 1：余量还在 | 余量和净余量都 `>= 1.0 dB`，且各自配对 95% CI 下界 `>= 0.5 dB` | `+0.7433 dB [+0.3005, +1.2113]`、`+0.7210 dB [+0.3073, +1.1690]`（均 `< 1.0 dB` 且 CI 下界 `< 0.5 dB`） | 不满足 |
| 读数 1：余量不在 | 余量或净余量 `< 0.5 dB` | 两者分别为 `+0.7433 dB`、`+0.7210 dB`（均 `>= 0.5 dB`） | 不满足 |
| 读数 1：**其间** | 其余 | 落在 `[0.5, 1.0) dB` | **命中「其间」**（记下两个数，不下结论；也不建卡） |
| 读数 2（关杂波） | `S` 对 `U` 仍 `>= 1.0 dB`（或 `S` 到不了 `0.1`） vs `< 0.5 dB` | `S` 全程 `>= 0.525`，到不了 `0.1` | **命中「S 到不了 0.1」分支**：K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现 |

- 跑前预测核分（Fable 11:40 / 11:56）：
  - 读数 1：Fable 给「余量还在 0.30 / 余量不在 0.40 / **其间 0.30**」，并估算「钢人不处理也只亏 1 dB 左右」——实测落在「其间」（`+0.74 / +0.72 dB`），赋予发生分支概率 `0.30`。
  - 读数 2：Fable 给「**仍 ≥ 1.0 dB（或到不了 0.1）0.55** / `< 0.5 dB` 0.30」——实测命中最高概率分支（`0.55`）。

### 3. 候选解释（未检验，标把握度）
- **[H]（未检验）** 带内全双工下，基站 `112 kHz` 锁相环的环内低频相噪未经过子带保护带高通滤除，5 条延迟（`2.2–14.6 Ts`）的带内差分相噪功率解析积分相对杂波约 `-38.05 dB`，在 `+40 dB` 杂波下折合热噪声上方约 `+1.95 dB` INR；经 4 天线空域白化与主抽头差分相位跟踪（`S3_DomTap`）后残余损耗压至约 `0.72–0.74 dB`（其中 `D - U = +0.50 dB` 为单抽头模型对五径混叠的模型残差）。
- **[H]（未检验）** 关杂波对照中 `D` 紧贴 `U`（`5.82 dB`）而 `S` 卡在 `0.525`，说明无强杂波可借力估计本振相位时，上行信号自身在 `15 kHz` 自由振荡本振下死于第 0 轮频域 PT-RS 起振失锁（与 `K3` 单抽头对照及 `h05` 半双工无时域簇导频诊断同一根因）；而在有 `+40 dB` 已知下行杂波的原 `K1` 中，`S5` 从强杂波估出本振相位并传给上行（`s5_ul_transfer = True`），反而帮上行跨过了第 0 轮起振门，使原 `K1` 在高 SNR 留下的 `D - U = +14.8 dB` 来自多延迟杂波混叠，但低中 SNR 与不传相位的钢人混入了上行起振失锁。

## 命令

```bash
tmux new -d -s g_funnel_f_r26_p26a "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r26/p26a/run.sh all'"
# run.sh 顺序执行：
# 1) timeout 6m  python -B p26a_k1_bspn.py smoke --k1-json k1_summary.json --workers 16 --out p26a_smoke.json
# 2) timeout 20m python -B p26a_k1_bspn.py run --workers 16 --n-tune 16 --n-eval 220 --n-clutter-off 80 --out p26a_out.json
# 3) python -B p26a_k1_bspn.py readout --out p26a_out.json > p26a_readout.txt
```

## 种子与脚本改动说明

- 冒烟：`seed_tune = 20266101`（`16` 帧）、`seed_eval = 20267101`（`220` 帧，核对 `[1, 3, 13, 15] dB`）。
- 正式读数 1（BS 相噪）：`seed_tune = 20266201`（`16` 帧，按请求指定）、`seed_eval = 20267201`（`220` 帧，按请求指定）。
- 正式读数 2（关杂波）：`seed_eval = 20268201`（`80` 帧，K1 未使用的新种子）。
- 相对 `k1_ibfd_shared_lo.py` 的实现注记（经 `gpt-6.2-sol` 跑前快检 `ideas/r26/ext/sol_p26ab_check_out.md` 核对）：
  1. 复用原模块函数，仅加 `pn_mode`（切换 `synth_psd_phase` + `tr38803_bs_61112_ssb_psd_linear` 及其 `rho_rx, sig2_1x`）与 `clutter_off`（保持原随机数抽取顺序后将下行参考波形清零，此时 `S1–S5` 杂波扣除恒为零且等价）两个开关；
  2. BS 相噪档下高 SNR（`17, 21 dB`）误帧率全为 `0`，R1 调参网格点取 `[5, 7, 9, 11, 17, 21] dB` 以覆盖 `FER = 0.1` 过渡区避免全零盲平局；
  3. 修正了 Sol 指出的两处判读边界（非性能交点归入「其间」而不套地板命中；关杂波用原始 `FER_S > 0.10` 判定「到不了 0.1」）。

## 用时与资源

| 阶段 | `/usr/bin/time` | 核时 | 请求上限 |
|---|---|---:|---:|
| 冒烟（16 进程） | `wall=145.57 user=2127.54 sys=32.86` | 0.60 | — |
| 正式（16 进程，BS 220 帧 + 关杂波 80 帧） | `wall=383.30 user=5487.86 sys=95.37` | 1.55 | ≤ 5.3（`timeout 20m`） |

无 GPU，无大文件留存。

## md5（远程 = 本地）

```text
1e442398fb1b6d8e336322c3be8f6b10  p26a_out.json
49f531e045c20f8e83d065288753cdf7  p26a_readout.txt
3a70b09de049d31a9d4e0d528fd64c76  p26a_run.log
0736bca6e40fc968114fb5a68af37130  p26a_smoke.json
```
