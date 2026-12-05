# Pre-Registered L2 Predictions & Evaluation Protocol — `I-20261205-g01` (Post-Audit Frozen v2)

- **Card**: `I-20261205-g01` (`双谱Loewner约简加速1-bit ISAC波形优化`)
- **Primary Ledger**: Classical Compute (`GATES.md` §4: A-tier point ≥ 2.0×, paired 95% CI lower bound ≥ 1.5×; S-tier ≥ 5.0× / ≥ 4.0×; same accuracy within ±0.2 dB vs fastest published algorithm on identical hardware & single-thread pinning).
- **Anchor Paper**: Q. Lin, H. Shen, W. Xu (Fellow), and C. Zhao, *"CRB-Based Waveform Optimization for MIMO ISAC Systems With 1-bit ADCs,"* `IEEE Internet of Things Journal`, 2026 (`doi:10.1109/jiot.2026.3734075`, `arXiv:2604.07150v2`). Published Table I MATLAB CPU times on i7-10700: ET `ADMM-MMCF` = `56.64 s` (`16×16, L=20`); PT `ADMM-MMPGD` = `52.67 s` (`16×16, L=20`, separate target model).
- **Pre-L2 Audit Status**: Audited by `gpt-6.2-sol` (`ideas/r22/reviews/sol_prel2_audit_g02.md`); all 7 `FIX_FIRST` items applied prior to formal `deinlab` execution.

---

## 1. Non-Overlapping Seeds & SNR / Feasibility Conventions
- **Dev Calibration Seeds**: `1000..1015` (used strictly for warmup/sanity; never in formal evaluation).
- **Formal Holdout Seeds**:
  - **Exp 1 (`16×16, K=4, L=20`)**: `N_frames = 20`, seeds `2000..2019` (all 20 blocks evaluated with `M_mc = 500` actual `sign()` quantization trials and `1000` 16-QAM AWGN trials).
  - **Exp 2 (`S1..S6`)**: `N_frames = 40` per scale, seeds `3000..3039`.
  - **Exp 3 (Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown)**: `20` random initializations (`seeds 4000..4019`) for `LinOpt`, `M_mc = 1000` `sign()` trials per waveform (MC seed `90000`).
  - **Exp 4 (Point-Target PT + Multi-Carrier `L=64` AFDM/OFDM TD Solve)**: `40` pairs for `PT_16x16_L20` (`seeds 5000..5039`), `20` pairs for `PT_16x32_L32` (`seeds 5100..5119`), `20` frames for `L=64` AFDM/OFDM 1-bit TD ISAC (`seeds 5200..5219`).
- **SNR & Power Convention (explicitly pinned)**:
  - Per-slot power is fixed at $P_{\text{slot}} = 1/20 = 0.05$, so total frame power is $P = L \cdot P_{\text{slot}} = L/20$ ($P=1.0$ at `L=20`, matching `Lin'26`).
  - Noise variances $\sigma_v^2 = \sigma_w^2 = 10^{-\text{SNR}_{\text{ref}}/10}$ with $\text{SNR}_{\text{ref}} = 30\text{ dB}$ ($\sigma_v^2 = \sigma_w^2 = 10^{-3}$), giving constant per-slot SNR $P_{\text{slot}}/\sigma_v^2 = 50$ (`17.0 dB/slot`, equivalent to `Lin'26`'s total SNR $P/\sigma_v^2 = 30\text{ dB}$ at `L=20` and scaling cleanly with frame length $L$ without starving longer frames).
- **Exact 16-QAM SEP Bounds (`Lin'26` eqs. 7–8)**:
  - Inner constellation points ($|s| = 1$): two-sided threshold $\gamma_{\text{in}} = \sqrt{\sigma_w^2/2}\,Q^{-1}\!\big((1-\sqrt{1-\varepsilon})/2\big)$.
  - Outer constellation points ($|s| = 3$): one-sided threshold $\gamma_{\text{out}} = \sqrt{\sigma_w^2/2}\,Q^{-1}\!\big(1-\sqrt{1-\varepsilon}\big)$ on the interior boundary and $-\infty$ on the exterior boundary; lower bound $d_k \ge \gamma_{\text{in}}$.
- **Strict Feasibility Criterion (identical across all solvers)**:
  - Primal residual $\|\mathbf{H}\mathbf{X} - \mathbf{U}\|_F^2 \le 10^{-4} P$ **AND** max SEP constraint violation $\le 5\times 10^{-3}$.

---

## 2. Algorithms & Separate Attribution (All Identical Unified ADMM Protocol)
All 4 solvers share: identical initialization (`X0`, `Lam=0`, `U0` via `d=gam*1` matching `Lin'26` §VI-C!), identical penalty schedule (`rho0=1.0, c_rho=1.25, rho_max=100.0`) with **exact scaled-dual rescaling** `Lam *= (rho_old / rho_new)` whenever `rho` updates, identical observable stopping (`res_sq <= 1e-4 * P` AND `sep_viol <= 4e-3` after outer iter ≥ 5, `max_outer=60`, inner relative step `||Xn - X||_F / ||X||_F < 1e-4`), identical `exact_ud_vec` with deterministic left-endpoint tie-breaking (verified bit-equivalent `<1e-11` against `Lin'26` Appendix B breakpoint scan!), symmetric pre-loop warmup, single-thread CPU pinning (`OMP/OPENBLAS/MKL/NUMEXPR = 1`, asserted at runtime), cyclic Latin-square execution order per frame, and BOTH cold-start (including offline `t_pre_ms`) and warm-start timings reported.

1. **`Pub_Lin26_MMCF`** (Published `Lin'26` exact dense reproduction, Exp 1; plus secondary paper-schedule check with `Lin'26` Remark 7 `rho=(1, 1.1, 10)` on first 5 blocks): Dense $(N_r L)\times(N_r L)$ Cholesky inversion + exact $\lambda_{\max}(\bar{\mathbf{M}}_t)$ (`eq. 56`), `max_inner=15`.
2. **`KW_Batch_ADMM_BB`** (Fair Unpublished Steelman S1 — single factorization!): Receive Kronecker diagonalization + **single** batched C/LAPACK `np.linalg.inv(A)` (1 LU factorization per $r$, reused for both value and gradient!) + identical BB-PGD inner solver (`max_inner=4`, relative step tolerance `1e-4`).
3. **`SS_Lin26_MMCF_MatFree`** (Strongest Ablation Steelman S2 requested by `gpt-6.2-sol` — provable valid MM upper bound!): Exact `Lin'26` `ADMM-MMCF` with shared-spectral `(K2, K3)` and **provable valid** $O(N_t^3 + N_t^2 L)$ upper bound $\lambda_{\max}(\mathbf{J}) \le \lambda_{\max}(\mathbf{M}_{nt}^{1/2} \mathbf{G}^H \mathbf{G} \mathbf{M}_{nt}^{1/2}) + \max_\ell d_{j,\ell}$ (zero $L\times L$ matrix, zero stochastic power-iter failure risk, guaranteed valid MM descent at every step!), `max_inner=15`.
4. **`DS_Loewner_ADMM_BB`** (**Proposed**): Double-Spectral Bussgang collapse + Daleckii–Krein PSD Loewner gradient (`B.T @ B`) + warm-started BB-PGD inner solver (`max_inner=4`, relative step tolerance `1e-4`, all Armijo backtracking calls timed and counted in MACs).

---

## 3. Experimental Grids
- **Exp 1 (`16×16, K=4, L=20`, `SEP=1e-2`, `rho_t=rho_r=0.5`, 20 blocks)**: All 4 solvers + `M_mc=500` `sign()` BLMMSE MSE + `1000`-trial 16-QAM SER. Also logs secondary check of `Pub_Lin26_MMCF` under `Lin'26` Remark 7 `(rho=1, c_rho=1.1, rho_max=10)` on blocks `0..4`.
- **Exp 2 (`S1..S6`, 40 blocks each)**:
  - `S1`: `(16, 16, 4, 20, P=1.0, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
  - `S2`: `(16, 16, 4, 20, P=1.0, SEP=1e-3, rho_t=0.85, rho_r=0.50)` (tighter SEP + strong Tx correlation, fixed `rho_r=0.50`)
  - `S3`: `(16, 32, 4, 32, P=1.6, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
  - `S4`: `(16, 64, 4, 64, P=3.2, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
  - `S5`: `(32, 64, 8, 64, P=3.2, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
  - `S6`: `(32, 64, 8, 128, P=6.4, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
- **Exp 3 (Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown)**:
  - `(8×8, L=16)` and `(16×16, L=20)`, `rho_t in {0.0, 0.50, 0.85, 0.95}`, `SNR in {20, 30, 40} dB`.
  - Complete 4-way comparison on EVERY grid cell: `EqSlot-WF` (min-coherence unit-modulus DFT subset, reporting online WF time `< 2 ms` and offline subset selection time separately), `TD-ES` (unequal-slot eigenmode separation), `LinOpt` (mean over 20 random inits `seeds 4000..4019`), and `QU-InfRes` (infinite-resolution quantization-unaware WF, `Lin'26` Baseline II).
  - Full-arcsin analytical MSE + `M_mc=1000` `sign()` MC MSE verified on ALL waveforms at `30 dB`.
- **Exp 4**:
  - Point-Target PT exactness (`max_rel_err < 1e-14`) & fair paired speedup (`PT_16x16_L20` n=40, `PT_16x32_L32` n=20; dense baseline uses vectorized `f[:, None]*Crr*f[None, :]` with NO dense diagonal matmul penalty).
  - Multi-carrier `L=64` (`Nt=16, Nr=32, K=4`) true time-domain 1-bit ISAC solve for BOTH AFDM (`s = Lambda_{c1}^H F^H Lambda_{c2}^H x`) and OFDM (`s = F^H x`), verifying `< 35 ms` end-to-end runtime and reporting exact TD 1-bit CRB & PAPR honestly.

---

## 4. Pre-Registered Quantitative Verdicts (`PASS_PRIMARY` — 2 Clauses, 1-to-1 with Code)

- **`PASS_CLAUSE_1` (Classical Compute Gate + Fair Attribution)**:
  1. **Exp 1 vs Published `Lin'26`**: `nCRB_DS <= nCRB_Pub + 0.2 dB`, `arcMSE_DS <= arcMSE_Pub + 0.2 dB`, `SER_DS <= 1.5e-2`, `feas_DS >= 0.95`, and paired speedup `DS vs Pub_Lin26` point ≥ `100.0×` (95% CI lo ≥ `80.0×`) — clearing `GATES.md` §4 S-tier (`≥ 5.0× / 4.0×`) by >20×.
  2. **Exp 2 vs Unpublished Strongest Ablation (`SS_Lin26_MMCF_MatFree`)**: Across **all 6 scales `S1..S6`**, `nCRB_DS <= nCRB_SS + 0.2 dB`, `feas_DS >= 0.95`, and paired speedup point ≥ `2.0×` (95% CI lo ≥ `1.5×`).
  3. **Exp 2 vs Unpublished Fair Single-Factorization `KW_Batch_ADMM_BB`**: Across **all 6 scales `S1..S6`**, `|nCRB_DS - nCRB_KW| <= 0.05 dB`, with paired speedup point ≥ `1.8×` (CI lo ≥ `1.5×`) on `S1..S2` (`Nr=16`), ≥ `2.5×` (CI lo ≥ `2.0×`) on `S3..S4`, and **S-tier** ≥ `5.0×` (CI lo ≥ `4.0×`) on `S5..S6` (`32×64`).

- **`PASS_CLAUSE_2` (Design-Changing Finite-Frame 1-Bit Arcsin Coherence Breakdown Theorem)**:
  1. At strong correlation (`rho_t = 0.95, SNR = 30 dB`), `EqSlot-WF` online solve time `< 2.0 ms`, strictly outperforms `LinOpt` on true exact-arcsin 1-bit BLMMSE MSE by ≥ `+0.75 dB` on BOTH `(16×16, L=20)` and `(8×8, L=16)`, and strictly outperforms unequal-slot `TD-ES` by ≥ `+1.50 dB` on BOTH scales.
  2. At isotropic & moderate correlation (`rho_t in {0.0, 0.50}, SNR = 30 dB`), `EqSlot-WF` stays non-inferior to `LinOpt` within `0.10 dB` (`eq_arc <= linopt_arc + 0.10 dB`) on BOTH `(16×16, L=20)` and `(8×8, L=16)`.
  3. Actual `sign()` Monte Carlo verification: `|mc_mse_db - arc_mse_db| <= 0.25 dB` on all `30 dB` `EqSlot-WF`, `LinOpt`, and `TD-ES` verification cells.

- **`PASS_PRIMARY`**: `PASS_CLAUSE_1 AND PASS_CLAUSE_2`.
