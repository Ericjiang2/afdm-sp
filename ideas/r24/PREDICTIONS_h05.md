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
