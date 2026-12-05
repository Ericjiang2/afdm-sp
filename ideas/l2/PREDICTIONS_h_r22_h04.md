# Two-Tier Pre-Registration: `I-20261205-h04` (Parent: `I-20261205-h03`)

- **Card**: `I-20261205-h04` — 模块化多天线本振双秩悬崖与混合信息选型律
- **Track & Ledger**: `[传统-纯通信] 账本：紧界与分界`（`GATES.md` §4 A 档 + S 档 `原理级` 单独读出）
- **Script**: `ideas/l2/h_l2_r22_h04.py`
- **Frozen Script MD5 (locked after `R5` dev pass before holdout)**: `PENDING_DEV_R5`
- **Disjoint Seed Banks**: `smoke` `[10000..19999]` · `dev` `[50000..99999]` · `holdout` `[200000..299999]` (enforced by runtime `assert len(dev_range.intersection(hold_range)) == 0`).

---

## 1. Starting-Line, Normal-Point Reproduction & Matched-Control Checks (Evaluated First)

1. **Rasekh & Madhow (IEEE TWC 2021) Normal-Point Reproduction**:
   - Exact Table I & Fig. 9 4-term oscillator PSD ($F_s = 5\text{ GHz}, f_n = 1\text{ MHz}, \zeta = 0.707, W_{\mathrm{tr}} = 10, a_0 = 2.25\times 10^{-11}, a_1 = 9\times 10^{-4}, a_2 = 9\times 10^2, a_3 = 9\times 10^8$) gives $q_0 \approx 5.0\times 10^9\text{ Hz}, q_1 \approx 15.6, q_2 \approx 2.22\times 10^{-6}\text{ Hz}^{-1}, q_3 \approx 1.56\times 10^{-12}\text{ Hz}^{-2}$, $\sigma_\varphi^2 = 0.130\text{ rad}^2$, and reproduces Fig. 10a (`N=256, K=64, SNR=14 dB` uncoded Gray QPSK BER monotonic drop from $N_T=4 \to 16 \to 64$).
2. **Broken-Baseline & Starting-Line Hygiene (`CLEAN_STARTING_LINE_OK` & `WIDEBAND_ZPN_CLEAN_OK`)**:
   - Narrowband `Clean (Zero-PN, Zero-Interferer)` blind arm achieves `BER < 0.005` (`~0.000`, `SINR ~ 20 dB`) across all primary regimes.
   - Wideband 4-waveform (`AFDM`, `OFDM`, `SC-FDE`, `Zak-OTFS`) `Zero-PN (+Interferer)` blind arm achieves `SINR >= +10.0 dB` at both $N_T = 8$ and $N_T = 32$ under true two-block linear convolution and causal raised-cosine fractional-delay taps; cross-waveform phase-noise architecture gains are evaluated strictly via **Difference-in-Differences (`DiD`)** subtracting the `Zero-PN` starting-line offset.
3. **Symmetric Resource & Steelman Parity (`GATES.md` §1)**:
   - Identical frame structure (`N_im = 128` interference-measurement samples + `N_pil = 64` pilot samples) charged symmetrically to **all** tile counts $N_T$ and **all** blind receivers (`Blind-VarPro-GN` and `Blind-Lin-IRC`).
   - Every $N_T$ (including `SLO` $N_T = B$) is equipped with the **same** blind alternating multi-snapshot phase-subspace calibration on `Y_im` (with unbiased residual-projected noise-floor estimation $\hat{\sigma}_\nu^2$ so full-rank phase-noise spread at $N_T=B$ never biases step sizes), coupled Golub–Pereyra Variable-Projection Gauss–Newton per snapshot, and strictly causal pilot-initialized nearest-neighbor decision-directed constellation tracking (**zero ground-truth symbol, phase, or $\sigma^2$ leaks**).

---

## 2. Primary Verdicts (`PASS_PRIMARY == P1 and P2`, ≤2 Clauses)

- **Clause `P1` (`P1_ZERO_FITTING_LAW_AND_FLIP` — Zero-Fitting Hybrid-Information Law & Crossover Prediction)**:
  - *Hypothesis tested*: The zero-fitting closed-form Hybrid-Fisher / Real-Inverse-Wishart law (`closed_form_nl_sinr_db`, using only deterministic spectral integrals of the oscillator mask with zero empirical parameters) accurately predicts post-combiner SINR across modular granularities $N_T$, selects a near-optimal discrete hardware partitioning $N_T^\star$, and predicts the interference-rank flip $R_{J,\mathrm{crit}}$ where modular sub-tiling ($N_T = 8$) overtakes separate LOs ($N_T = 32$).
  - *Threshold (`GATES.md` §4 `紧界与分界` A-tier)*: Across all 4 primary regimes (`R1_B32_RJ8_Nom`, `R2_B32_RJ12_Dense`, `R3_B24_RJ6_HalfPN`, `R4_B32_RJ4_ModInt`):
    1. `max_primary_bound_gap_db <= 0.75 dB` across all non-singular operating points ($D_{\mathbb{R}}(N_T) \ge 12$);
    2. `max_primary_opt_loss_db <= 0.50 dB` (MC SINR loss of the closed-form-selected $N_T^\star$ relative to the empirical MC optimum) with total blind architecture swing `min_primary_swing_db >= 3.50 dB` ($\gg 1.0\text{ dB}$);
    3. Zero-fitting crossover rank $R_{J,\mathrm{crit}}$ (`where N_T=8 overtakes N_T=32 at B=32`) matches MC within `rel_crossover_err <= 0.20` ($\le 20\%$).
  - *Consequence of failure*: Refutes the zero-fitting closed-form law as a predictive hardware sizing rule; `PASS_PRIMARY = false` -> kill or park immediately.

- **Clause `P2` (`P2_BLIND_STEELMAN_AND_WIDEBAND_DID` — Forced Discrete Hardware Flip Under Symmetric Blind Nonlinear Steelman & 4-Waveform Wideband Channels)**:
  - *Hypothesis tested*: Even when all architectures are given symmetric multi-snapshot blind subspace-phase calibration and per-snapshot coupled Variable-Projection Gauss–Newton, real-DOF exhaustion at $N_T = B$ and self-noise concentration at $N_T = 1$ force a discrete hardware switch to interior modular sub-tiling $1 < N_T^\star < B$, both in narrowband and across wideband doubly-dispersive waveforms (`AFDM`, `OFDM`, `SC-FDE`, `Zak-OTFS`).
  - *Threshold*: Using paired per-frame 95% confidence intervals (`n_nb = 96, n_wb = 64` independent frames so CI half-width $\le 25\%$ of threshold margin):
    1. Closed-form $N_T^\star$ beats Separate-LO (`SLO`, $N_T = B$) in `Blind-VarPro-GN` with paired 95% CI lower bound `>= +2.00 dB` (`point >= +2.50 dB`) on `R1` ($B=32, R_J=8$), `>= +6.50 dB` (`point >= +8.00 dB`) on `R2` ($B=32, R_J=12$), and `>= +0.80 dB` (`point >= +1.20 dB`) on `R3` ($B=24, R_J=6$), while simultaneously beating Common-LO (`CLO`, $N_T = 1$) with paired 95% CI lower bound `>= +4.00 dB`, `>= +3.50 dB`, and `>= +2.00 dB` respectively;
    2. Across all 4 wideband doubly-dispersive waveforms (`AFDM`, `OFDM`, `SC-FDE`, `Zak-OTFS`, $B=32, R_J=12$, two-block linear convolution), modular $N_T = 8$ beats `SLO` ($N_T = 32$) by paired `DiD` 95% CI lower bound `min_wideband_did_ci95_low_db >= +3.00 dB`.
  - *Consequence of failure*: Blind nonlinear calibration suffices without changing hardware granularity $N_T$, or wideband multipath destroys the modular advantage; `PASS_PRIMARY = false` -> kill or park immediately.

---

## 3. Dev Gate (`R5`) & Secondary Scope / S-Tier Readouts (`SCOPE_READOUTS`)

- **`R5` Development Gate (`GATES.md` §1)**: `--mode dev` (`seeds 50000+`, same sample sizes `96 / 64` as holdout) MUST yield `PASS_PRIMARY == true` and verify CI half-widths before freezing `script_md5` and running `--mode holdout` (`seeds 200000+`). If `dev` fails, do NOT run `holdout`.
- **`S_TIER_PRINCIPLE_CANDIDATE` (`GATES.md` §4 S-tier `原理级` readout)**: Evaluated separately in `verdicts.S_TIER_PRINCIPLE_CANDIDATE`: `PASS_PRIMARY == true`, `s_principle_regimes_under_05db >= 3` (`max_abs_bound_gap_db <= 0.50 dB` on at least 3 realistic primary regimes), and `rel_crossover_err <= 0.20` ($\le 20\%$).
- **`S5_B32_RJ8_Corr035` & Linear Cliff Readouts**: Records spatially correlated antenna array ($\rho_{\mathrm{corr}} = 0.35$) and linear sample-covariance `IRC` cliff (`+14 to +21 dB` gain of sub-cliff $N_T^{\star,\mathrm{lin}}$ over `SLO` and `Rasekh` Eq. 8).
