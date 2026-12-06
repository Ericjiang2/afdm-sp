# Pre-Registration Protocol for Card `I-20261205-h05`

- **Card ID**: `I-20261205-h05` (`全双工通感共享本振多延迟盲反演与跨链消旋`)
- **Locked Ledgers**: `地板倍数` (Communication Coded FER Floor Multiplier) + `检出率` (Equal-False-Alarm Weak Target Detection Rate), under `模型化硬件损伤`
- **Script**: `ideas/l2/l2_h05_fd_isac_common_lo.py` (post-Step-7 `gpt-6.2-sol` audit fixed edition; audit record: `ideas/r24/step67_sol_h05.md`)
- **Three-Way Disjoint Seed Split**:
  1. **R1 Tuning Split (`--split tune`)**: `seed = 20261100` (`n_H1 = 24, n_H0_cal = 100` paired frames; selects optimal `dpss_rank` $\in \{0,1,2,3,4\}$, active `crap_rank` $\in \{4,8,16,32,48\}$ [with $r=0$ simultaneously present via `LinSIC`], UL phase-transfer switches $\in \{\text{False}, \text{True}\}$ for `Shehata17`, `LiMasmoudi18`, and `Keskin_IndepMulti`, $K_{\mathrm{ind}} \in \{2,3,5,8\}$, `keskin_ind_damp` $\in \{0.55,0.75,0.85,1.00,1.15\}$, and outward-expanded `keskin_dom_damp` $\in \{0.55,0.75,0.90,1.00,1.10,1.20\}$ with continuous SINR/BER tie-breaking; frozen into `ideas/l2/r1_h05_frozen_config.json`).
  2. **R5 Dev Gate Split (`--split dev`)**: `seed = 20261220` (`n_H1 = 64, n_H0_cal = 150, n_H0_val = 100` on primary grid; loads frozen `r1_h05_frozen_config.json`, writes `ideas/l2/l2_h05_dev_summary.json`).
  3. **Holdout Confirmation Split (`--split holdout`)**: `seed = 20269901` (`n_H1 = 160, n_H0_cal = 300, n_H0_val = 150` on primary grid; programmatic guard refuses execution unless `l2_h05_dev_summary.json` has `verdicts.PASS_PRIMARY == true`; executed AT MOST ONCE, writes `ideas/l2/l2_h05_holdout_summary.json`).

## 1. Physical Scenario, R2 Literature Grounding & Resource Fairness (`GATES.md` §1 & §5)

- **3GPP NR FR2 $\mu=2$ Numerology (`3GPP TS 38.211` Table 4.2-1)**: $f_c = 28\text{ GHz}$ ($\lambda = 10.71\text{ mm}$), $\Delta f = 60\text{ kHz}$, $N = 256$, $N_{\mathrm{cp}} = 32$, $B = 15.36\text{ MHz}$ ($T_s = 65.104\text{ ns}$), $M = 16$ symbols/frame ($T_{\mathrm{CPI}} = 300.0\,\mu\text{s}$), $M_R = 8$ RX ULA sharing 1 BS oscillator with TX.
- **Equal Payload & Equal Post-Filter Transmit Energy**: Both `AFDM` ($c_1 = 3/(2N)$, two-sided guard+pilot $= 51/256$) and `OFDM` ($51/256$ equispaced comb pilots) carry **identical net payload** ($205 \times 16 = 3280$ 16-QAM data symbols, rate-1/2 $K=7$ $(133,171)_8$ soft-LLR Viterbi FEC $= 6554$ info bits/frame) and are normalized to **exact unit mean filtered transmit sample power** over the active frame after CP insertion and $4\times$-oversampled ($61.44\text{ MHz}$) bandlimiting RRC ($\beta=0.22$) DAC reconstruction (`Ferrand & Duarte, IEEE SPAWC 2017` Appendix). Continuous back-to-back transmission includes 1 random preceding symbol ($L_{\mathrm{lead}} = 288$) and 1 random trailing symbol ($L_{\mathrm{tail}} = 288$).
- **R2 Grounded Hardware & Channel Parameters**:
  - **Oscillator Phase Noise (`Keskin, Wymeersch & Koivunen, IEEE TSP 2023` Eq. 18; `Syrjälä et al., IEEE TWC 2014` Eq. 14)**: $\sigma_\xi^2(\tau) = 4\pi f_{3\mathrm{dB}} |\tau|$, evolved at fine step $dt = T_s/4$ (including irreducible sub-sample Brownian bridge noise); nominal BS $f_{3\mathrm{dB,BS}} = 15\text{ kHz}$ (sweep $10, 15, 25\text{ kHz}$ and PLL $f_{\mathrm{loop}} = 200\text{ kHz}$), independent UE $f_{3\mathrm{dB,UE}} = 1.0\text{ kHz}$.
  - **Post-Isolation Multi-Bounce Clutter (`Barneto et al., IEEE TMTT 2019`; `Syrjälä et al., IEEE TWC 2014` Table I)**: $Q = 9$ full-spatial-rank ($M_R = 8$) static scatterers across continuous fractional delays $\tau_q \in [0.20, 20.7]\,T_s$ ($R \le 200\text{ m}$) at per-antenna $\mathrm{CNR} = 40\text{ dB}$.
  - **PA Residual & ADC (`Korpi et al., IEEE TWC 2014`; `3GPP TS 38.104` §6.5.2)**: Post-DPD cubic PA intermodulation residual at $\mathrm{EVM} = -38\text{ dBc}$ + $12$-bit RX I/Q ADC.
  - **Vehicular Target & UE Mobility (`Keskin, IEEE TSP 2023` Table I, $v = 20\text{ m/s}$)**: Weak moving target at per-antenna $\mathrm{SNR}_{\mathrm{tgt}} = -16.5\text{ dB}$, continuous delay $\tau_t \in [8.0, 19.8]\,T_s$, radial velocity $v_t \in [15.2, 34.8]\text{ m/s}$ ($|\nu_t| \in [0.85, 1.95]$ cycles/CPI; slow-target check $v_t \in [7.0, 13.9]\text{ m/s}$, $|\nu_t| \in [0.39, 0.78]$; blind GLRT searches $|\nu| \in [0.35, 2.60] \iff |v| \in [6.2, 46.4]\text{ m/s}$). Uplink 3-path NLOS UE (`3GPP TR 38.901` UMi) with vehicular Doppler $|f_d/\Delta f| \le 0.052$ ($v_{\mathrm{UE}} \le 33\text{ m/s}$).
- **Six Full-Duplex Steelmen (4 symmetric outer R3 soft-symbol iterations + sample-level tridiagonal Wiener MAP UL PN tracking on ALL arms)**:
  1. `LinSIC_DPSS_TridiagUL` (33-tap FIR + Spatial IRC + R1 DPSS projection applied consistently to both data & candidate target templates).
  2. `Shehata17_TDWiener_R3` (`Shehata & Khattab 2017` composite SI time-domain Wiener MAP phase tracker + R1 UL transfer switch).
  3. `LiMasmoudi18_JointBEM` (`Li, Masmoudi & Le-Ngoc, IEEE TVT 67(3):2118–2129, 2018` linear + cubic PA $x|x|^2$ Hammerstein SI basis + per-symbol DCT phase BEM + R1 UL transfer switch).
  4. `Keskin_DomTap_TridiagUL` (`Keskin et al., IEEE TSP 2023` adapted single-dominant-echo deconvolution + R1 damping + cross-link UL transfer).
  5. `Keskin_IndepMulti_R3` ($K_{\mathrm{ind}}$ independent per-tap trajectories + origin/slope-aligned power-weighted trajectory fusion transferred to UL & Radar).
  6. `CRAP_Subspace_TridiagUL` (`Henninger et al. 2023`: $K_{\mathrm{acq}} = 64$ same-domain 4x-OSR PA+ADC empty-room acquisitions, column-SVD left singular subspace projection with $r=0$ exact identity; offline overhead reported explicitly).
  - Plus 3 `R4` Single-Component Ablations: `Abl1_ClutOnly_NoULDerot`, `Abl2_IsoNoSpatialWhiten`, `Abl3_NoGaugeProjection`.

## 2. Pre-Registered Primary Verdicts (`<= 2` `PASS_PRIMARY` Clauses)

1. **`PASS_PRIMARY_1` (Ledger: `地板倍数`, Communication Coded FER)**:
   Across the $6\text{ dB}$ Uplink SNR span $\mathrm{SNR}_{\mathrm{UL}} \in \{13, 16, 19\}\text{ dB}$ on `AFDM` ($f_{3\mathrm{dB,BS}} = 15\text{ kHz}$ under $4\pi f_{3\mathrm{dB}}|\tau|$), at **every** SNR point:
   - Best (lowest-FER) FD steelman among all 6 steelmen remains on an error floor $\mathrm{FER}_{\mathrm{best\text{-}FD}} \ge 10^{-2}$;
   - `Prop_MultiLag_CrossLink` achieves $\mathrm{FER}_{\mathrm{best\text{-}FD}} / \mathrm{FER}_{\mathrm{Prop}} \ge \mathbf{2.5\times}$ (point) AND paired bootstrap 95% CI lower bound (minimum over all 6 FD steelmen) $\ge \mathbf{2.0\times}$.
   *(Separate S-tier readout: $\ge 5.0\times$ point / $\ge 3.5\times$ CI lower bound.)*

2. **`PASS_PRIMARY_2` (Ledger: `检出率`, Sensing at Exact Empirical $P_{\mathrm{fa}} = 0.0200$)**:
   At nominal $\mathrm{SNR}_{\mathrm{UL}} = 16\text{ dB}$ on `AFDM` ($f_{3\mathrm{dB,BS}} = 15\text{ kHz}$), locking each arm's threshold at exact empirical $P_{\mathrm{fa}} = 2.00\%$ ($3/150$ on `dev`, $6/300$ on `holdout`, strict `>` exceedance, with realized out-of-sample $P_{\mathrm{fa}}$ + 95% CI reported on independent `H0_val` frames):
   - `Prop_MultiLag_CrossLink` achieves $\Delta P_d = P_{d,\mathrm{Prop}} - \max_{b \in \text{6 FD steelmen}} P_{d,b} \ge \mathbf{+8.0\text{ pp}}$ (point) AND joint $(H_{0,\mathrm{cal}}, H_1)$ paired-bootstrap 95% CI lower bound (minimum over all 6 FD steelmen) $\ge \mathbf{+5.0\text{ pp}}$.
   *(Separate S-tier readout: $\ge +15.0\text{ pp}$ point / $\ge +10.0\text{ pp}$ CI lower bound.)*

## 3. Startup Gates, R5 Dev Gate & Failure Consequences

- Startup checks verify clean $f_{3\mathrm{dB}}=0$ lock on both AFDM & OFDM (plus Known-CSI double-difference baseline), `Keskin (2023)` single-target normal point, `CRAP` subspace identity, and Genie headroom (`Oracle_GenieBSLO` vs best steelman $\ge$ A-tier size).
- If `verdicts.PASS_PRIMARY == false` on `dev`, **STOP** — holdout is blocked programmatically and `I-20261205-h05` closes immediately as `killed` or `parked`. If `false` on `holdout`, close immediately as `killed` or `parked`.

## 4. Ratified Pre-Holdout Window Shift (Approved by Eric, 2026-12-05 18:16)

- After `dev` (`seed = 20261220`, untouched in `ideas/l2/l2_h05_dev_summary.json`) passed `PASS_PRIMARY_2` (`+75.0 pp`, 95% CI `[+57.8, +85.9] pp`) and `PASS_PRIMARY_1` at `16 dB` (`3.67x [2.43x, 7.00x]`) and `19 dB` (`4.50x [2.73x, 11.01x]`) while showing that `13 dB` (`1.79x`) still lay inside the 16-QAM thermal waterfall under the $4\pi f_{3\mathrm{dB}}|\tau|$ convention, holdout `seed = 20269901` was kept strictly unsealed and reported to Eric per `GATES.md` §5.
- On 2026-12-05 18:16, Eric explicitly approved shifting the 6 dB floor evaluation window by $+3\text{ dB}$ to **`{16, 19, 22} dB`** for the single holdout confirmation run on unsealed **`seed = 20269901`**, keeping **all receiver/baseline code, frozen `r1_h05_frozen_config.json`, sample sizes (`n_H1=160, n_H0_cal=300, n_H0_val=150`), and all A/S thresholds (`>= 2.5x / >= 2.0x` and `>= +8.0 pp / >= +5.0 pp`) 100% unchanged**.

## 5. 收窄（Eric 2026-12-05）

依据 `GATES.md` §5「差一点」条款与 `idea-funnel/SKILL.md` 第 259 行铁律 4，原留出集（`seed = 20269901`，`ideas/l2/l2_h05_holdout_summary.json`）判决 `verdicts.PASS_PRIMARY = false` 原样保留不改标，原留出集 `16 dB` 实测结果（`2.44× [2.00×, 3.08×]`，等虚警检出率 `+68.8 pp [+58.8, +78.1] pp`）原样保留在卡片上不删不改。本次使用本卡**唯一一次收窄配额**，在从未启用过的新种子上重新预注册并只运行一次（`--split holdout2`，之后不再有任何收窄或确证跑）：

1. **收窄后判决区间与全新无重叠种子**：
   - 主判决区间收窄为 **`{17, 19, 22} dB`**（跨度 $5\text{ dB} \ge 5\text{ dB}$ 地板倍数账本要求）。
   - 新种子基数 **`base_seed = 20279901`**（$= 20269901 + 10000$）。
   - **严格零重叠核验**：完整随机数种子枚举式为 `base_seed + block_off + seed_off + 10007 * tr_idx + stream_off`（其中 `seed_off ∈ {0, 5000000, 9000000}`，`stream_off ∈ {0, 777777}`）。`holdout2` 四个块基址 `20279901 + {1, 1700, 1900, 2200}` 模素数 $10007$ 的余数集为 `{5720, 7419, 7619, 7919}`（原 `holdout` `20269901 + {1, 1600, 1900, 2200, 3000..3400}` 模 $10007$ 余数集为 `{5727, 7326, 7626, 7926, 8726..9126}`）；将主流与 `CRAP` 采集流交叉枚举全部试验后，与 `tune`（`20261100`）、`dev`（`20261220` 含第 1 步 `22 dB` 诊断块 `20263420`）及原 `holdout`（`20269901`）的全集交集元素数均为 **`0`**（`holdout2 ∩ tune = 0`，`holdout2 ∩ dev = 0`，`holdout2 ∩ holdout = 0`）。
2. **方法、配置、对手、样本量与门槛零改动**：
   - 本法 `Prop_MultiLag_CrossLink` **保持完全冻结版本**（保留空域协方差白化与内步显式仿射斜率规范投影，不剥离任何部件；`Abl1 / Abl2 / Abl3` 仅作诊断读数）。
   - 冻结调参文件 `ideas/l2/r1_h05_frozen_config.json`、全部 6 条全双工钢人对手、每点样本量（`n_H1 = 160, n_H0_cal = 300, n_H0_val = 150`）、以及全部 A/S 档数值门槛**一字不改**。
3. **预注册主判决（`verdicts.PASS_PRIMARY`，仅含 `GATES.md` §4 门槛项）**：
   - **`PASS_PRIMARY_1`（`地板倍数`，通信编码 `FER`）**：在 `AFDM`（$f_{3\mathrm{dB,BS}} = 15\text{ kHz}$，$4\pi f_{3\mathrm{dB}}|\tau|$ 口径）上，于 **`17.0 dB`、`19.0 dB`、`22.0 dB` 每一点**同时满足：
     1) 6 条全双工钢人中最低 `FER` 对手仍处误码平层 $\mathrm{FER}_{\mathrm{best\text{-}FD}} \ge 10^{-2}$；
     2) `Prop_MultiLag_CrossLink` 相对最强全双工钢人的点估计比值 $\mathrm{FER}_{\mathrm{best\text{-}FD}} / \mathrm{FER}_{\mathrm{Prop}} \ge \mathbf{2.5\times}$，且对全部 6 条全双工钢人取最差的配对自助法 95% CI 下界 $\ge \mathbf{2.0\times}$（S 档单独读出：$\ge 5.0\times$ / $\ge 3.5\times$）。
   - **`PASS_PRIMARY_2`（`检出率`，精确经验虚警率 $P_{\mathrm{fa}} = 2.00\% = 6/300$）**：沿用原文全部定义与门槛，评估点由 `16.0 dB` 相应移至区间起点 **`17.0 dB`**——`Prop_MultiLag_CrossLink` 相对全部 6 条全双工钢人最高检出率对手净增 $\Delta P_d \ge \mathbf{+8.0\text{ pp}}$，且联合 $(H_{0,\mathrm{cal}}, H_1)$ 配对自助法最差 95% CI 下界 $\ge \mathbf{+5.0\text{ pp}}$（S 档单独读出：$\ge +15.0\text{ pp}$ / $\ge +10.0\text{ pp}$）。
   - `verdicts.PASS_PRIMARY = bool(PASS_PRIMARY_1 and PASS_PRIMARY_2)`；入场无损检查与真值余量检查仅作跑前检查与 `startup_checks` 读出，不进 `PASS_PRIMARY`。
4. **主流波形 `OFDM` 与五项稳健性分块**：
   - 原预注册 §2 中 `OFDM` 同跑块与 5 项 `rob_*` 稳健性块均不在 `PASS_PRIMARY` 内，故按 `prompts/round-25.md` 规定在 `holdout2` 中不重复运行，直接沿用原留出集（`20269901`，`l2_h05_holdout_summary.json`）实测读数。
5. **脚本分支与失败后果**：
   - 脚本 `ideas/l2/l2_h05_fd_isac_common_lo.py` 新增独立 `--split holdout2` 分支（原 `tune / dev / holdout` 分支逻辑与输出 JSON 字段结构零改动以保证历史结果完全可复现）；程序化准入条件锁定为核验 `l2_h05_holdout_summary.json` 存在且头部 `split == "holdout", base_seed == 20269901`；输出文件名锁定为 `l2_h05_holdout2_summary.json`（禁止覆盖原留出文件，且含 `_argv` 与 `_config`）。
   - 只运行一次：若 `verdicts.PASS_PRIMARY == true`，连同第 1 步半双工诊断结论与收窄说明送 Step 8 跨家族终审；若 `verdicts.PASS_PRIMARY == false`，卡片当场置 `status: killed`，不再有任何补救。

## 6. 感知侧补跑：配齐两条对手（Eric 2026-12-06 批准「批补跑」）

**这不是第二次收窄。** 主张、判决区间 `{17, 19, 22} dB`、两条主判决的指标定义和 §4/§5 的全部 A/S 档数值门槛一字不改。唯一的改动是按 Step 8（Astra，`ideas/r25/step8_astra_h05.md`，判 REVISE）的要求把两条感知侧对手配齐，并把 P2 的虚警率口径从“标定集上相等”改成“独立验证集上实际相等”。这一点在送 Step 8 的材料中原样声明，由 Step 8 判断是否接受。§5 的 `holdout2` 判决（`PASS_PRIMARY = true`）原样保留、不改标。

**主张措辞加限定语**：接收机“除逐帧上行功率归一化使用发送载荷外均为盲处理”（blind except per-frame uplink power normalisation using the transmitted payload；Astra 指出该归一化标量对全部主臂相同，见冻结脚本第 729 行附近）。

### 6.1 对手修正（只用 tune 种子 `20261100`，已完成，结果见 `ideas/l2/l2_h05_r25_tuned_config.json`）

脚本：`ideas/l2/l2_h05_r25_rerun.py`（冻结脚本的副本，冻结文件不动；提交 `b288899e0`）。

- **a. `CRAP_Subspace_TridiagUL` 模板投影**：学到的 CRAP 算子 T（每符号 FFT 域内 `Yfd − reshape(U Uᴴ vec(Yfd ⊙ X_inv)) ⊙ X_fd`）原先只作用于雷达数据，现在也作用于每个阵列候选模板 `t = a_b ⊗ s_c` 及其能量归一，统计量为 `|⟨T t, T y⟩|² / (‖T t‖² · 噪声功率)`。T 不是正交投影（`X_fd ⊙ X_inv ≠ 1`），所以分子和能量都按秩 r 系数精确计算（`crap_template_correction()`）。核验：随机小维度下与暴力展开逐模板计算的相对误差 `1.1e-15`；开关关闭时，2 帧 dev H1 + 2 帧 dev H0 上全部臂输出与冻结脚本逐位相同；开关打开时只有 CRAP 的 GLRT 值改变。
- **b. `Keskin_IndepMulti_R3` 的 K_ind 外扩**：网格 `{2, 3, 5, 8, 12, 16, 20, 26}`；26 = 全部延迟抽头 1..26，是结构上限。
- **c. CRAP 秩重扫**（检测器已改，原选秩作废）：`{4, 8, 16, 32, 48, 64}`；64 = 采集数 K_acq，是结构上限。
- **调参点与样本**：`17 dB`（P2 评估点），`n_H1 = 64, n_H0_cal = 150`（Pfa = 3/150），选择键沿用冻结 R1 键 `max(pd − 0.5·fer, 0.01·sinr_db − ber)`。与原 R1（`16 dB, n_H1 = 24, n_H0 = 100`）不同的理由：原调参各点 Pd 全为 0、只能靠平局决胜，信息量不足；在主张的 P2 点用更多帧调参只会对对手更有利。
- **冻结选择**：`crap_rank = 32`（扫描 Pd：4/8 → 0，16/32/48/64 → 1/64；按决胜键选 32），`keskin_ind_k = 16`（Pd：2/3/12 → 0，5/16/20 → 2/64，8/26 → 1/64；FER：12/16 → 0.969，20 → 0.984，其余 1.0；按选择键选 16）。两者都在网格内部。调参运行 `580.5 s`（20 核，tune 日志 `ideas/l2/l2_h05_r25_tune.log`，配置 MD5 `fcdb2f5597fe9b86af291bdc9221caa9`）。
  - **如实披露**：Keskin_IndepMulti 的诊断 SINR 随 k 单调上升（2 → 26：1.75 → 10.59 dB），但 17 dB 下各点 Pd 只有 0–2/64，k = 16 胜出主要来自 2/64 帧的 FER 差别，选择噪声大。照冻结选择键机械执行，不另行改选；若 Step 8 认为应取 k = 26，将记作该审的意见，不在本次运行内改。
- 其余调参项（DPSS 秩、转移开关、两条 Keskin 阻尼）保持 `r1_h05_frozen_config.json` 原值。

### 6.2 全新种子与样本量

- `base_seed = 20299901`。按 §5 同一枚举式（`base_seed + block_off + seed_off + 10007·tr_idx + stream_off`，`seed_off ∈ {0, 5000000, 9000000}`，`stream_off ∈ {0, 777777, 555555}`，每种 `tr_idx < 1000`），与 tune（`20261100`）、dev（`20261220`，含 `{1, 1300, 1600, 1700, 1900, 2200}` 与稳健性块）、holdout（`20269901`）、holdout2（`20279901`）的交集元素数均为 **0**；主判决数据（三点的 H1、H0_cal、H0_val 帧及 CRAP 采集流）内部无重复种子。启动诊断沿用冻结设计，两种波形与已知信道对照共用 `base_seed + 1`（有意配对，不进判决）。注：同枚举下原先建议的 `20289901` 与 dev 交集为 520，因此弃用。
- 每点 `n_H1 = 160, n_H0_cal = 300`（与 holdout2 相同）；`n_H0_val`：`17 dB` 为 **1000**（P2 需要），`19/22 dB` 为 150（与 holdout2 相同，不进判决）。
- 通信块全量重跑（Keskin 同时也是通信对手），OFDM 与稳健性块不跑（同 §5 第 4 条）。

### 6.3 预注册主判决（`verdicts.PASS_PRIMARY`）

- **`PASS_PRIMARY_1`（通信 FER 地板倍数）**：定义与门槛同 §5 第 3 条，一字不改（三点各自：最强 FD 钢人 FER ≥ 1e-2、点比值 ≥ 2.5×、对 6 钢人最差 95% CI 下界 ≥ 2.0×；S 档 5.0× / 3.5× 单独读出）。
- **`PASS_PRIMARY_2`（检出率，独立验证集上的共同实际虚警率）**：在 `17 dB`，每个方法在独立验证集 `H0_val`（n = 1000，种子流与 H1、H0_cal 都不相交）上各自定阈值，使验证集虚警数**恰为 20/1000 = 2.0%**（严格 `>`，第 980 个顺序统计量），在 H1 帧上计 Pd。门槛同 §5：`ΔPd = Pd_Prop − max_6 Pd_钢人 ≥ +8.0 pp`，且联合 `(H0_val, H1)` 配对自助法（4000 次，含阈值重估）对 6 钢人最差 95% CI 下界 ≥ `+5.0 pp`（S 档 +15 / +10 pp 单独读出）。实现方式：把 H0_val 与 H0_cal 的角色互换后调用未改动的冻结 `compute_stats`。选这个口径而不是“固定 Pfa 网格点”，是因为它直接给出各方法验证集虚警数完全相等的读数，且只有一个判决点，不需要多重比较。
- **辅助读数（不进判决）**：§5 原口径（H0_cal n = 300 定阈值）的 ΔPd；用验证集阈值在 H0_cal（n = 300）上测得的各方法实际虚警率；17 dB 全部臂的逐帧 GLRT 分数与 FER 写入 `raw_scores_p2_block` 供审计。
- **有效性条件**（Sol 静态审查第 2 条）：判决前核验 17 dB 全部雷达臂的分数均为有限值，且每个方法在 H0_val 上的严格超阈数恰为 20。若不满足（例如顺序统计量处有并列），则不出判决，`verdicts.PASS_PRIMARY = null`，交 Eric 定。
- **门槛比较按精确算术**（Sol 静态审查第 1 条）：`k/160` 一类比例相减有浮点舍入，所有 `≥` 门槛比较在 holdout3 中统一减去 `1e-9` 的容差，P1 和 P2 都适用，A/S 档数值本身不变。
- `verdicts.PASS_PRIMARY = PASS_PRIMARY_1 and PASS_PRIMARY_2`。

### 6.4 判决后果（单次运行）

- 本次判决**取代 holdout2 作为 Step 8 的依据**：若 `PASS_PRIMARY == false`，卡片置 `status: killed`；不得在 holdout2 与 holdout3 之间挑较好的一个。
- 若 `PASS_PRIMARY == true`，用 `gpt-6.2-astra` high（回退 `gpt-6.2-sol`）经 `codex exec --sandbox read-only` 再做 Step 8，材料包含上次 REVISE 的逐条处理、本节全文和窗口收窄说明；记录其判决，不覆盖。
- 输出锁定为 `ideas/l2/l2_h05_holdout3_summary.json`（含 `_argv`、`_config`），文件已存在时拒绝运行，不覆盖；程序化准入：须读取 `l2_h05_r25_tuned_config.json`，其 MD5 须为 `fcdb2f5597fe9b86af291bdc9221caa9`，且 `crap_template_proj = true`；须核验 `l2_h05_holdout2_summary.json` 头部 `split == "holdout2", base_seed == 20279901`。
- 成本：估计约 20 核时（deinlab 20 核，`timeout 3h`）；若中途预计超过 25 核时，停下报告。

### 6.5 冻结前检查（research-checkpoint 第 1 节）

- **竞争假说及各自预测**：
  - H-a，优势真实：Prop 从多抽头联合估计得到的相位更准。预测：修正后的两条对手 Pd 仍远低于 Prop，P1、P2 都过。
  - H-b，优势来自对手被削弱：模板未投影、k 被网格截断。预测：修正后的 CRAP 或 Keskin_IndepMulti 的 Pd 接近 Prop，ΔPd < 8 pp。
  - H-c，部分来自标定运气：holdout2 中 Prop 的实际验证虚警为 10/150，高于名义值。预测：在共同实际虚警率下 Prop 的 Pd 明显下降，但若 H-a 成立仍过门槛。
  - 三者对 P2 的预测不同，实验能区分。
- **设计效度**：
  - 每条对比只改一个因素：对手修正与虚警口径同时变化，但都只作用于对手或判决口径，本法完全冻结。
  - 统计单元：帧。各臂共用同一帧（配对）；自助法按帧重采样。
  - 真值臂 `Oracle_GenieBSLO` 只作余量读出。
- **事前验尸**：若 P2 失败，最可能的原因是投影后的 CRAP 借助 64 次离线空场采集，抑制杂波的能力超过 Prop 的相位估计（这些采集是对手额外拿到的信息，需要在报告中写明）。设计无法预先排除这一点，这正是本次要测的。
- **预测账本**（跑前写下）：
  - P1_A 三点全过：0.80。
  - P2_A（共同验证虚警率）过：0.80。
  - PASS_PRIMARY：0.68。
  - 最强 Pd 钢人是修正后的 CRAP：0.40；是 Keskin_IndepMulti：0.45。

### 6.6 跑前跨家族静态审查

`gpt-6.2-sol`（`codex exec --sandbox read-only`，约 2.8 min），全文 `ideas/r25/h05_rerun_sol_audit.txt`，判 `FIX-FIRST`，共 5 条，处理如下：

1. 门槛比较的浮点误差：已改，见 6.3。
2. 验证集虚警数须恰为 20：已改，见 6.3 的有效性条件。
3. 准入未锁配置、可覆盖结果：已改，见 6.4。
4. 分母多出一项 `1e-12·ρ`，相对量级约 1e-15：不改代码，调参与本次运行用的是同一份检测器代码。
5. 种子不重复的措辞：已改，见 6.2。

改后在本地用合成分数替换仿真，把 holdout3 判决路径完整走了一遍：判决、虚警计数（各方法 20/1000）、种子 `20299901` 和原始分数写出都正常，第二次运行被正确拒绝。

（记录说明：本节和 6.2/6.3/6.4 的上述补充写在提交 `bba5457e5` 之后、holdout3 开跑之前的补提交里；`bba5457e5` 中的脚本已包含全部修正。）

## 7. CRAP 采集域修正后再跑一次（Eric 2026-12-06 批准「修采集再跑一次」）

**依据**：§6 的 holdout3（`20299901`）判 `PASS_PRIMARY = true`，原样保留、不改标。Step 8 复审（`ideas/r25/step8_astra_h05_rerun.md`）仍判 `REVISE`，唯一未解决的 major 是：`CRAP_Subspace_TridiagUL` 的 64 次离线空场采集先过接收滤波、抽取到 1x，再乘 1x 相位；实况回波则在 4x 域、接收滤波之前乘相位。这与本文第 1 节注册的「same-domain 4x-OSR acquisitions」不符，缺陷来自冻结脚本。

**这不是收窄**。主张（含 §6 的限定语）、窗口 `{17, 19, 22} dB`、指标、§4/§5 的 A/S 门槛，以及 §6.3 的 P2 共同验证虚警率口径、有效性条件和精确算术容差，全部不变。相对 §6 只改一处：CRAP 的采集域，以及因此必须重扫的 CRAP 秩。其他所有调参值都沿用 §6 的冻结配置。

### 7.1 修正与调参（只用 tune 种子 `20261100`，已完成）

- **修正**：脚本 `ideas/l2/l2_h05_r25_rerun.py`，提交 `bbf1efe3d`，开关 `crap_acq_4x`。每次采集用该次采集自己的振荡器轨迹，在 4x 域对每条杂波路径施加 `exp(j(φ(t−τ_q) − φ(t)))`，乘到同一条 4x 延迟波形上，再过接收滤波、抽取，然后加噪声、量化、做线性消除。顺序与实况完全一致（`crap_acq_clutter_1x()`）。
- **核验**：
  - 用同一相位轨迹时，新采集与实况杂波合成逐字拷贝的结果相对误差 `2.7e-16`；旧的 1x 采集与实况相差 `2.8%`，与 Step 8 复审的单帧诊断（2.67%）同一量级。
  - 开关关闭时，2+2 帧 dev 上全部臂输出与跑 holdout3 的版本（MD5 `2daf93f5…`）逐位相同；开关打开时只有 CRAP 改变，每帧耗时基本不变。
- **调参**：只重扫 CRAP 秩 `{4, 8, 16, 32, 48, 64}`（64 = K_acq，结构上限）。17 dB，`n_H1 = 64, n_H0_cal = 150`，冻结选择键，与 §6.1 相同。结果：扫描 Pd：4/8 → 0，16/32/48/64 → 1/64；FER 全为 1.0；按冻结决胜键选 **`crap_rank = 32`**，在网格内部，与修正前相同。调参运行 `242.8 s`（20 核），日志 `ideas/l2/l2_h05_r25_tune_acq.log`，配置 `ideas/l2/l2_h05_r25_acq_tuned_config.json`，MD5 `92a45086b2ea0318e1df74159c4f6fdf`。

### 7.2 种子、样本与判决

- **种子**：`base_seed = 20309901`。按 §6.2 的同一枚举（`tr_idx < 1000`，三种 `seed_off`，三种 `stream_off`），与 tune、dev、holdout、holdout2、holdout3（`20299901`）的交集都是 0；主判决数据内部无重复种子。
- **样本量与判决规则**：与 §6.2–§6.3 逐字相同。
  - 每点 `n_H1 = 160, n_H0_cal = 300`。
  - 17 dB `n_H0_val = 1000`，19/22 dB 为 150。
  - P1 三点 FER 地板倍数，A 档 2.5× / 2.0×。
  - P2：17 dB 下每个方法的验证集虚警数恰为 20/1000 时比较 Pd，A 档 +8 / +5 pp。
  - 有效性条件不满足时 `PASS_PRIMARY = null`，交 Eric 定。
  - `≥` 比较带 `1e-9` 容差。
  - `PASS_PRIMARY = P1 and P2`。
- **通信块全量重跑**，OFDM 与稳健性块不跑。

### 7.3 判决后果（单次运行）

- 本次判决**取代 holdout3**，作为 Step 8 的依据。若 `PASS_PRIMARY == false`，卡片置 `status: killed`；不得在 holdout2、holdout3、holdout4 之间挑较好的一个。
- 若为 true，用 `gpt-6.2-astra` high 经 `codex exec --sandbox read-only` 再做一次 Step 8，材料包含前两次 Step 8 报告和本节；记录其判决，不覆盖。
- 输出锁定为 `ideas/l2/l2_h05_holdout4_summary.json`（含 `_argv`、`_config`），文件已存在时拒绝运行。
- 程序化准入：须读取 `l2_h05_r25_acq_tuned_config.json`，MD5 须为 `92a45086b2ea0318e1df74159c4f6fdf`，`crap_template_proj` 与 `crap_acq_4x` 均为 true；须核验 `l2_h05_holdout3_summary.json` 头部 `split == "holdout3", base_seed == 20299901`。
- 成本：约 20 核时（20 核、约 1 h）；超过 25 核时自动停下并报告。

### 7.4 冻结前检查（research-checkpoint 第 1 节）

- **竞争假说**：
  - H-a，CRAP 原先被采集失配拖累：修正后的子空间与实况杂波对齐，CRAP 的检出率明显上升，可能逼近 Prop。
  - H-b，CRAP 的瓶颈在相位噪声裙边本身：裙边帧内快变、在慢时间上近乎白化，64 次采集张成的低秩子空间抓不住。CRAP 仍停在只做线性消除的 LinSIC 水平附近（holdout3 上为 3/160 对 2/160）。
  - 两者对 CRAP 的 Pd 预测不同，可区分。
- **设计效度**：只改一个因素（CRAP 采集域及秩），本法与其他 5 条对手代码不变。统计单元是帧，各臂配对。
- **事前验尸**：若 P2 失败，最可能的原因是修正后的 CRAP 借助 64 次同场景空场采集（对手额外拿到的离线信息），对杂波相噪子空间的估计足够准。这一点要在报告中写明，设计本身不预先排除。
- **预测账本**（跑前写下）：
  - P1_A 三点全过：0.85。
  - P2_A 过：0.85。
  - PASS_PRIMARY：0.75。
  - 修正后 CRAP 在共同验证虚警率下 Pd < 0.10：0.80。

### 7.5 跑前跨家族静态审查

`gpt-6.2-sol`（`codex exec --sandbox read-only`），全文 `ideas/r25/h05_holdout4_sol_audit.txt`，判 `FIX-FIRST`。

审查确认：采集修正与实况合成逐步一致；种子 `20309901` 零重叠；准入检查、样本量和共同判决路径都符合本节；调参只改了 CRAP 秩，按冻结选择键复算得到 32。

共 5 条，处理如下：

1. 单次运行可能失效：已改，开算前独占创建 `l2_h05_holdout4_summary.json.lock`，第二个进程直接被拒绝，锁文件不删除。
2. 并行任务的分片可能串入：已改，分片文件名加进程号；本次运行另外使用独立的临时目录 `shards_h4`。
3. 25 核时上限：由启动时的守护等待命令执行，运行超过 75 分钟（20 核）即杀掉 tmux 会话和进程，并报告 `STOPPED`，同 holdout3。不改代码。
4. 配置文件分两次读取：本次运行中配置文件不会被替换，记录在案，不改代码。
5. 有效性不满足时 P2 单项仍可能显示 true：已改，holdout4 中无效时 P2 单项字段置为 `null`。

改后用合成分数把 holdout4 判决路径完整走了一遍：判决、虚警计数（各方法 20/1000）、种子正常，第二次运行被锁文件拒绝。
