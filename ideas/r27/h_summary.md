# 第 27 轮 runner h 小结：`I-20261205-h05` 在 3GPP TR 38.803 标准相噪下的通信侧余量（支线）

- **时间**：2026-12-07 03:33–04:38 CST（远早于 09:00 硬停，因 10 核时预算硬停按规停机不重跑，且支线不另找题）
- **运行状态**：**`STOPPED_BUDGET`（冒烟通过、双档 R1 调参完成并冻结；正式评估在 `eval-UE 375/384` 分片触达预注册 `10.0` 核时硬停上限，未产出 `h27_eval.json`，评估种子 `20319901` 全程未泄密/未读出任何帧误率）**
- **产物目录**：[`h05_pngrade/`](h05_pngrade/)（不改 `I-20261205-h05.md`、`l2/*`、`r24/PREDICTIONS_h05.md`、`r25/*`）
  - 脚本：[`h05_pngrade/h27_h05_pngrade.py`](h05_pngrade/h27_h05_pngrade.py)（MD5 `4d27fb696896903925a313d5591a0957`）
  - 跑前预测与预注册：[`h05_pngrade/h27_predictions.md`](h05_pngrade/h27_predictions.md)（跑前提交 `85d9a5669`）
  - 静态审查：[`h05_pngrade/h27_sol_audit.md`](h05_pngrade/h27_sol_audit.md)（`gpt-6.2-sol` 只读审查 1 次，6 项全数处理后才提交上机）
  - 冒烟结果：[`h05_pngrade/h27_smoke.json`](h05_pngrade/h27_smoke.json)（远端=本地 MD5 `79f6d1ebd122a285da72212939cee451`）
  - R1 调参结果：[`h05_pngrade/h27_tune.json`](h05_pngrade/h27_tune.json)（远端=本地 MD5 `6470ce48bbd64338079330ba91e1fa2f`）
  - 状态与日志：[`h05_pngrade/h27_run_status.json`](h05_pngrade/h27_run_status.json)（MD5 `411cf340279b4edc4736f3b7969b5ede`）、[`h05_pngrade/h27_run.log`](h05_pngrade/h27_run.log)（MD5 `fb673b9024821a323273ddcee5b1b9fe`）

---

## 1. 三层读法

### 1.1 观测（Observation）

1. **相噪先验（`h05` 1x 网格 `fs_1x = 15.36 MHz`, `L_fft = 16384`，28 GHz，Prop 与 6 钢人共享）**：
   - **UE 档**（TR 38.803 §6.1.10）：`sig2_step_1x = 1.1994e-3`，`R0 = 1.5775e-3 rad²`，`rho_yw = 0.619858`，`sig2_ar1_innov = 9.7139e-4`；9 径杂波加权差分相噪功率 `-26.54 dB`（CNR +40 dB 下未补偿 `INR ≈ +13.46 dB`）。
   - **BS 档**（TR 38.803 §6.1.11.2 Model 2）：`sig2_step_1x = 9.8605e-6`，`R0 = 5.9038e-4 rad²`，`rho_yw = 0.991649`，`sig2_ar1_innov = 9.8194e-6`；9 径杂波加权差分相噪功率 `-37.43 dB`（未补偿 `INR ≈ +2.57 dB`）。
2. **`FREE` 冒烟门（`dev = 20261220`, `n = 64`, `172.58 s` / `0.767` 核时）**：**`SMOKE_PASS = true`（32/32 逐位复现，`mismatches = []`）**：
   - 核对 `ideas/r25/ptrs_check_h05_summary.json`（`17 & 19 dB`，`Prop` 无 PT-RS + 6 钢人+PTRS + `HD+PTRS`）：`17 dB` 错帧 `Prop=11, Keskin_DomTap+PTRS=52, Keskin_IndepMulti+PTRS=63, 其余 4 钢人+PTRS=64, HD+PTRS=0`；`19 dB` 错帧 `Prop=8, Keskin_DomTap+PTRS=43, Keskin_IndepMulti+PTRS=63, 其余 4 钢人+PTRS=64, HD+PTRS=0`——16/16 逐位一致。
   - 核对 `ideas/l2/l2_h05_dev_summary.json`（`16 & 19 dB`，`Prop`、`U` 与 6 钢人无 PT-RS）：`16 dB` 错帧 `Prop=12, U=0, Keskin_DomTap=44, 其余 5 钢人=64`；`19 dB` 错帧 `Prop=8, U=0, Keskin_DomTap=36, Keskin_IndepMulti=62, 其余 4 钢人=64`——16/16 逐位一致。
3. **R1 调参（`tune = 20311220`，UE 偏移 `+0`、BS 偏移 `+50000`，5 点网格 `[7, 11, 15, 19, 23] dB` × 16 帧 = 80 帧-SNR/旋钮，合计 `810.92 s` / `3.60` 核时）**：

   | 档位 | 排名 | 全双工钢人 | R1 冻结超参 | 网格触边核验 | 调参 `mean_FER`（80 帧） | 调参 `mean_BER` |
   |---|---:|---|---|---|---:|---:|
   | **UE** | **1（入选）** | `Keskin_DomTap_TridiagUL` | `damp=0.55`（外扩 `0.40` 后回选） | 严格内部 | **0.2250**（18/80） | 0.03101 |
   | **UE** | **2（入选）** | `Keskin_IndepMulti_R3` | `ul_tr=True, k=16, damp=0.75` | 全部严格内部 | **0.2500**（20/80） | 0.04609 |
   | UE | 3 | `Shehata17_TDWiener_R3` | `ul_tr=True` | 完整二值域 | 0.3000（24/80） | 0.06835 |
   | UE | 4 | `CRAP_Subspace_TridiagUL` | `r=48` | 严格内部 | 0.3250（26/80） | 0.08868 |
   | UE | 5 | `LiMasmoudi18_JointBEM` | `ul_tr=True` | 完整二值域 | 0.3375（27/80） | 0.09116 |
   | UE | 6 | `LinSIC_DPSS_TridiagUL` | 无通信旋钮 | — | 0.3500（28/80） | 0.09485 |
   | **BS** | **1（入选）** | `CRAP_Subspace_TridiagUL` | `r=64` | 达结构上限 `K_acq=64` | **0.1125**（9/80） | 0.01554 |
   | **BS** | **2（入选）** | `Shehata17_TDWiener_R3` | `ul_tr=True` | 完整二值域 | **0.1250**（10/80） | 0.01551 |
   | BS | 3 | `Keskin_DomTap_TridiagUL` | `damp=0.75` | 严格内部 | 0.1250（10/80） | 0.01719 |
   | BS | 4 | `LiMasmoudi18_JointBEM` | `ul_tr=False` | 完整二值域 | 0.1250（10/80） | 0.01944 |
   | BS | 5 | `Keskin_IndepMulti_R3` | `ul_tr=True, k=20, damp=0.85` | 全部严格内部 | 0.1375（11/80） | 0.01381 |
   | BS | 6 | `LinSIC_DPSS_TridiagUL` | 无通信旋钮 | — | 0.1500（12/80） | 0.03076 |

4. **正式评估与算力停机**：
   - `deinlab` 16 进程，`/usr/bin/time -p` 实测 `real = 2252.13 s`（`37.54 min < 45m`），`user = 33260.41 s`，`sys = 1698.37 s`，实际 CPU `9.711` 核时，分配核时 `2251.51 × 16 / 3600 = 10.007` 核时。
   - 在 `eval-UE` 跑到 **`375/384` 分片（97.7%）** 时触发 `BudgetGuard` `10.0` 核时硬停退出（`EXIT_CODE=2`, `STOPPED_BUDGET`）；`eval-UE` 未完成最后 9 个分片、`eval-BS` 未启动，**无 `h27_eval.json` 写出，评估种子 `20319901` 未读出任何结果**。
   - 远端目录 `/data/guoyikun/tmp/funnel_h_r27/` 已清空复核（`CLEANED_FUNNEL_H_R27` / `NO_H_R27_TMUX` / `NO_H_R27_PROC`）。

### 1.2 预注册判读（Pre-registered Verdict）

- **UE 档**：**未完成（`STOPPED_BUDGET`）**，不下结论；严格按「总量 ≤ 10 核时、超时即停、不重跑」未补跑。
- **BS 档**：**未完成（`STOPPED_BUDGET`）**，不下结论。
- 有效性门（`U - best_SM`、`Prop - U`、`HD+PTRS`）因评估未完成暂无读数。

### 1.3 未检验的候选解释（Untested Explanations）

- **[H] 10 核时触顶的精确算力拆账**：单次全链需求约 **`13.2` 核时**（超 10 核时上限约 32%），分解为：① 双参考冒烟 `0.77` 核时（若只核 `ptrs_check` 一份参考可省 `0.38` 核时）；② 双档 5 点网格 R1 调参 `3.60` 核时（64 组扫点，其中 `CRAP` 重复 6 次 64 帧采集、`Keskin_IndepMulti` 扫至 `k=26`）；③ `eval-UE` 需 `~5.77` 核时（已跑 97.7% 耗 `5.64` 核时），主因 `UE` 前二选中了 `Keskin_IndepMulti_R3 (k=16)`，每帧 64 次带状求解且无/有 PT-RS 各跑一遍；④ `eval-BS` 前二为 `CRAP (r=64)` + `Shehata17`（不含 `Keskin_IndepMulti`），按同机实测速率预计仅需 **`~2.5–3.2` 核时**。
- **[M] 仅来自调参集的非正式诊断线索（绝不作结论）**：在 `[7, 11, 15, 19, 23] dB` 5 点均值上，BS 档最强钢人 `CRAP (r=64)` 仅 `9/80` 错帧（`0.1125`），`LinSIC` 也仅 `12/80`（`0.1500`）——提示 BS 档钢人在 `11 dB` 以上已基本无地板，与跑前预测 BS 档余量较小/可能落「其间」或「余量不在」方向一致；UE 档 `Keskin_DomTap` 降至 `18/80`（`0.2250`），也明显好于 FREE 15 kHz 下的 `0.56–0.95`，但是否仍落后 `Prop` `≥ 1.0 dB` 必须等 `20319901` 正式评估与 `Prop`/`U` 实测才能判断。

---

## 2. 跑前预测核分

| 档位 | 跑前预测（`h27_predictions.md`，提交 `85d9a5669`） | 本轮结局 | 核分状态 |
|---|---|---|---|
| **UE** | 余量在 `0.65` / 其间 `0.25` / 余量不在 `0.10` | `STOPPED_BUDGET`（375/384 分片停机） | **待补跑后核分（本轮不计对错）** |
| **BS** | 余量在 `0.30` / 其间 `0.40` / 余量不在 `0.30` | `STOPPED_BUDGET`（未启动） | **待补跑后核分（本轮不计对错）** |

---

## 3. 对 `I-20261205-h05` 卡片局限栏的建议文字

- **当前建议：暂不以本轮结果改写 `I-20261205-h05` 卡片局限栏**，因为 UE 与 BS 两档的正式评估均未产出。
- **若需先登记已有已验证事实（仅引用已提交的 `p26a` 与本轮已验证的先验/冒烟）**，局限栏可暂加一句中性过渡句：
  > 「注：本卡主实验与 L3 复审依据 28 GHz 自由振荡本振（$f_{3\mathrm{dB}}=15\text{ kHz}$，$4\pi$ 口径）与 200 kHz PLL 稳健点；`p26a` 已在简化 OFDM 全双工台（K1）上显示换用 3GPP TR 38.803 §6.1.11.2 基站 Model 2 时余量降至 `+0.74 dB`（落「其间」）。在 `h05` 冻结通信台上的 TR 38.803 终端（§6.1.10）与基站（§6.1.11.2 Model 2）双档复测已完成 FREE 逐位冒烟与两档 R1 调参（`ideas/r27/h05_pngrade/h27_tune.json`），正式评估因 10 核时上限停机，待 Eric 批复补跑后补齐局限定论。」

---

## 4. 待 Eric 定

1. **是否批准补跑 `eval` 阶段完成两档判读（推荐选项 A）**：
   - `h27_smoke.json`（32/32 逐位通过）与 `h27_tune.json`（UE/BS 双档 R1 冻结超参）均已提交存档；评估种子 `20319901` 未读出任何数据（零泄密）。
   - **选项 A（不改参数、只补跑 `eval`）**：直接复读已冻结的 `h27_tune.json` 跑 `eval-UE`（`~5.8` 核时）与 `eval-BS`（`~3.0` 核时），合计约 **`8.8` 核时**（`≤ 9.5` 核时，16 进程约 `33 min < 45m`），可在一次 `≤ 10` 核时作业内完整出齐两档 120 帧读数（需 Eric 明确批准复用已通过的冒烟与调参文件、单跑 `eval`）。
   - **选项 B（拆成两次各 ≤ 6 核时作业）**：先单独跑 `eval-UE`（`~5.8` 核时），再单独跑 `eval-BS`（`~3.0` 核时），单次压力更小、每档独立产出 JSON。
   - **选项 C（不再追加算力）**：保留本轮已存档的 `h27_smoke.json` 与 `h27_tune.json`，直接据 `p26a`（`+0.74 dB`）把 `h05` 明确限定为自由振荡 / 高相噪毫米波本振场景。
2. **若批准补跑，对 `gpt-6.2-sol` 审查（[`h05_pngrade/h27_sol_audit.md`](h05_pngrade/h27_sol_audit.md)）第 1、2 条沿袭近似的口径确认**：
   - 本轮按任务书「照 `ptrs_check_h05.py`、只加相噪开关、其余一处不动」保留了：① `+PTRS` 沿用 `ptrs_check_h05.py` 的真值上行参考 `Y_ul_ref` MRC 锚点（偏钢人保守上界）；② `CRAP` 离线空场沿用冻结 `l2` 的 1x 抽取后乘相位近似（未改为 `r25_rerun` 的 4x 同序采集）。若补跑，请确认继续保持「只加相噪开关」冻结口径，还是顺手改 `CRAP` 为 4x 同序采集（注：BS 档 `CRAP` 是入选第 1 名）。
