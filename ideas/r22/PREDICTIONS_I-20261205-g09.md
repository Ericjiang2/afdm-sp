# Pre-Registered L2 Predictions: I-20261205-g09

- **Card**: `I-20261205-g09` (*抗漂移MiLAC紧化核范数消元加速*)
- **Anchor**: Yuchen Zhang, Bruno Clerckx, and Tareq Y. Al-Naffouri, *"Toward Drift-Tolerant Microwave Linear Analog Computer (MiLAC)-Aided Beamforming: Exploiting Admittance Redundancy,"* `arXiv:2612.03929v1` [eess.SP], Dec 2026 (Problem `(P)`, Eq. 16, Algorithm 1, Sec. V-A).
- **Related-Work Attribution (Synced with Card)**: `A. Magbool & M. Di Renzo (arXiv:2611.35905v1)` Lemma 2 (boundary symmetric unitary nullspace completion) & Appendix C (Takagi polar factor for linear trace minimization). Our incremental contribution is: (i) strict-contraction complete product-manifold classification & Laurent finite-realization density; (ii) Graph-Laplacian adjoint & lossless simplified trace reduction of `Zhang'26` Eq. (16) to that linear trace problem; (iii) 1-phase / irrational-winding Laurent additive pole avoidance. The solver script implements the generic full-column-rank distinct-singular-value parameterization (with repeated singular values and rank-deficient targets additionally validated in entry unit tests `T9`/`T10`).
- **Ledger**: `传统算力` (`GATES.md §4`)
- **Execution Environment**: `deinlab` (`Intel Xeon Platinum 8336C @ 2.30GHz`, Python 3.11 / NumPy 1.26.4 / SciPy 1.11.4), single physical core pinned via `taskset -c 0` and `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1`, all methods run **serially back-to-back per seed** in one process.
- **Script & Frozen Parameters**: `ideas/r22/l2_I-20261205-g09.py` (holdout parameters hardcoded in `FROZEN_HOLDOUT_CFG` so CLI overrides are impossible; committed in Git before holdout execution and exact MD5 verified on `deinlab`).

---

## 1. Dev-Set Calibration Summary (Seeds `1000..1009` ONLY; Zero Holdout Exposure)

Executed on `deinlab` (`taskset -c 0`, single-thread pinned) strictly on disjoint dev seeds `1000..1009` (`N=64, K=4, Y0=1.0`):

1. **10/10 Adversarial & Edge-Case Unit Tests** (Entry Gate, verified by strict real-symmetric independent Cayley + `Zhang'26` Eq. 14 verifier): `T1` Zero-target $\mathbf{F}^\star=\mathbf{0}$ at exact pole $\boldsymbol{\Theta}(0)=\operatorname{diag}(-1,1)$ ($\varepsilon_{\rm abs}=10^{-4}$), `T2` $N=K=2$ tied min-eigenvalue saddle forced at $(\pi/2,\pi/2)$, `T3`–`T8` prior adversarial counterexamples, plus `T9` exact repeated singular values $\sigma_1=\sigma_2=0.5$ and `T10` rank-deficient $\sigma=[0.6, 0.0]$.
2. **`Ours` (`solve_ours_end2end`)**: Fixed-$\mathbf{X}_{33}$ $\boldsymbol{\phi}$-updates cost $O(NK)$ (fixed $K$, zero $m\times m$ SVDs), while complete delivery includes dense SVD / Autonne–Takagi polar factor and Cayley solve, with final $\mathbf{X}_{33}=\mathbf{X}_{33}^\star(\boldsymbol{\phi}^\star)$ synchronization and adaptive Laurent pole avoidance. On dev seeds `1000..1009`: `10/10` hit, median `5.04 ms` (`+0.012..+0.023 dB`, `rel_err = 2.5e-15..4.0e-15`).
3. **Frozen Steelman & Public Anchor Configurations**:
   - **`Pub_Zhang26_orig` (`tol_r = 1e-11`, `max_iter = 1500`)** & **`Pub_Zhang26_1e12` (`tol_r = 1e-12`, `max_iter = 1500`)**: Faithful `Zhang'26 Alg. 1` (Eq. 14 scalar-only backtracking, Eq. 26 gradient on accepted steps only, QR + `solve_triangular` + rank-deficient `lstsq` fallback, counting all retraction time).
   - **`Steel_RiemLBFGS_j_eye` (`mem = 5, X_0 = j I`)** & **`Steel_RiemLBFGS_neg_rot` (`mem = 5, X_0 = -e^{j0.1} I`)**: Top two dev-grid winners (out of 12 configs: `j_eye` lowest dev median `13.0–14.5 ms`, gmean `2.56–2.75×`; `neg_rot` lowest dev gmean `2.31–2.48×`, median `15.6 ms`); exact projection transport & recomputed curvature on every accepted step, `30`-step line search, `max_it = 5000`.
   - **`Steel_VecChol` (`mu_init = 1e3, tol_r = 1e-12, max_iter = 1500`)**: Best dev `mu_init` (`mean_S@3s = 101.71`), scalar-only backtracking + $O(P^3)$ GL grad on accepted steps + `CC^T` Cholesky.
   - **`Steel_MFALM` (`rho_0 = 1e2, rho_mult = 5.0, max_outer = 200, maxiter = 200`)**: Best dev `(rho_0, rho_mult)` (`mean_S@3s = 23.76`), tracking last accepted iterate and last verified-feasible iterate separately.
4. **Frozen Timeout Budget & Power Justification (`N = 50`, `GATES.md §4`)**:
   - **`T_max = 1.5 s`**: Timed race statistic uses `t_censored = min(T_hit, T_max)` (specifically: `raw_elapsed_s` if delivered BEFORE `T_max` and externally verified; otherwise `T_max = 1.5 s`). For any baseline with `hit_count < 50`, its reported speedup is explicitly labeled a **censored lower bound** (`is_censored_lower_bound = true`), NOT an uncensored runtime ratio.
   - **Sample-size adequacy (`N = 50`)**: On dev `n = 10`, $\mathrm{std}(\ln(t_{\rm base}/t_{\rm ours})) \approx 0.14$ (`j_eye`) and $\approx 0.42$ (`neg_rot`). At `N = 50` with Bonferroni `M = 6` ($z_{0.9958} \approx 2.64$), the expected 99.17% CI multiplicative half-width is $\approx 5.2\%$ (`j_eye`) and $\approx 15.7\%$ (`neg_rot`), comfortably separating expected `~2.3×–2.8×` speedups from the `1.5×` A-tier lower bound.

---

## 2. Holdout Protocol & Timing / Verification Contract (Frozen)

- **Holdout Instances**: 50 paired unseen instances `seeds 2000..2049` (`N=64, K=4, Y0=1.0`, `Zhang'26` Sec. V-A Rician $K=10\text{ dB}$, RZF $\|\mathbf{F}^\star\|_F=1$).
- **Common Feasible Reference $S_{\rm ref} > 0$**: Per seed BEFORE timed race, strictly positive finite minimum of verified (`rel_err <= 1e-12`) high-budget `Ours` (`strict_exact_opt=True, 2-start, gtol=1e-7`) and high-budget `Steel_RiemLBFGS` (`max_it=300, j_eye`).
- **Common Stopping Event (Equal-Accuracy Target)**: First candidate finite real symmetric $\mathbf{B}\in\mathbb{R}^{P\times P}$ delivered **strictly before `T_max`** and verified strictly OUTSIDE every solver's timer by `verify_delivery_eq14` (rejecting non-real/non-finite/asymmetric matrices, actual Cayley back-substitution, independent `Zhang'26` Eq. 14 per-component sum) satisfying:
  1. $10\log_{10}(S_{\text{Eq14}}(\mathbf{B}) / S_{\rm ref}) \le 0.20\text{ dB}$, AND
  2. $\|\mathbf{R}(\mathbf{B}) - \mathbf{F}^\star\|_F / \|\mathbf{F}^\star\|_F \le 10^{-12}$.
- **Simultaneous Confidence Bounds**: Paired bootstrap (`B = 5000`) on geometric-mean speedup $\exp(\frac{1}{50}\sum_{i=1}^{50}\ln(\min(T_{\text{hit},i},T_{\max})/T_{\text{ours},i}))$ with Bonferroni `M = 6` across all 6 baselines (`99.17%` two-sided per-baseline CI).

---

## 3. Primary Pass Criteria (`verdicts.PASS_PRIMARY` — Strictly 2 Rules Aligning with `GATES.md §4`)

`verdicts.PASS_PRIMARY` (`PASS_PRIMARY_A`) is `True` if and only if BOTH rules pass on the 50 holdout seeds (`2000..2049`):
1. **Rule 1 (vs Public Anchor `Zhang'26 Alg. 1`)**: `Ours` hits `50/50` (`100%`), AND $\min(\text{gmean}(\text{orig}), \text{gmean}(\text{1e12})) \ge 2.0\times$ AND $\min(\text{CI}_{\rm lo}(\text{orig}), \text{CI}_{\rm lo}(\text{1e12})) \ge 1.5\times$.
2. **Rule 2 (vs Population-Fastest Independent Unpublished Steelman)**: `Ours` hits `50/50` (`100%`), AND across ALL 4 steelmen (`Steel_VecChol`, `Steel_RiemLBFGS_j_eye`, `Steel_RiemLBFGS_neg_rot`, `Steel_MFALM`), $\min_{k=1..4}\text{gmean}_k \ge 2.0\times$ AND $\min_{k=1..4}\text{CI}_{\rm lo,k} \ge 1.5\times$.

- **S-Tier Readout (`PASS_PRIMARY_S`)**: Same 2 rules at $\ge 5.0\times$ and $\min \text{CI}_{\rm lo} \ge 4.0\times$ (dev calibration predicts **A-tier** at `N=64, K=4` and **S-tier `~8×–12×`** at `N=128, 256`).
- **Immediate Kill & Halt Rule (`GATES.md §5`)**: Primary JSON (`summary_primary_I-20261205-g09.json`) is written BEFORE secondary diagnostics; if `PASS_PRIMARY == False`, secondary diagnostics are skipped and `I-20261205-g09` is killed immediately with zero post-hoc threshold edits.

---

## 4. Secondary Diagnostics (`SCOPE_READOUTS` — Non-Gating Verification & Physical Relevance)

1. **10/10 Entry Unit Tests**: All 10/10 must pass independent Eq. (14) verification.
2. **Anchor Normal-Point Sanity Check (`GATES.md §5`)**: Confirm nominal realization $S_{\rm nom}$ matches `Zhang'26` Fig. 6 order of magnitude (`~500–800`) and `Ours` achieves `~15×–30×` sensitivity reduction (`~18–40`).
3. **Drifted MU-MISO Sum-Rate (50 Holdout Channels × 100 Paired Drift Draws $\sigma\in\{0.01, 0.03, 0.05\}$)**:
   - Physical $\mathbf{F}_{\rm MiLAC}(\mathbf{b}+\mathbf{g})=[\boldsymbol{\Theta}(\mathbf{B}(\mathbf{b}+\mathbf{g}))]_{O,I}/2$ (`Zhang'26` Eq. 5); primary convention: fixed input power giving 10 dB radiated SNR at zero drift (`scale=4`), plus uncompensated `scale=1` readout.
   - All 4 steelmen cache their last externally-verified feasible (`rel_err <= 1e-12`) $\mathbf{B}$ (missing count logged explicitly).
   - At $\sigma = 0.03$: (i) vs Nominal: per-channel paired mean gain $\ge +0.30\text{ bps/Hz}$ and 95% CI lower bound $> +0.30\text{ bps/Hz}$; (ii) vs ALL 4 steelmen: simultaneous Bonferroni `M = 4` (98.75% per-arm) non-inferiority CI lower bound $\ge -0.20\text{ bps/Hz}$ (plus both-hit subset checking BOTH `ours_hit` and `steel_hit`).
4. **Scaling Across Antenna Counts** (holdout seeds `3000+`, `Ours` vs BOTH `j_eye` and `neg_rot`, Bonferroni `M = 2`): `(N=32, K=4)` (10 seeds), `(N=128, K=8)` (10 seeds), `(N=256, K=8)` (5 seeds).
5. **Susceptance Conditioning**: Median, p90, max of $\|\mathbf{B}\|_2$ and $\|\mathbf{b}\|_\infty$ across all 50 holdout seeds.
6. **Sparse Topology $O(P^3)$ Graph-Laplacian Gradient + Eq. (14) Loop Cross-Check** (run strictly AFTER main race on dev seed `1000`, equal `n_rep = 5` and equal `(S, grad_B, grad_b)` workload, including closed output ring edge `(P-1, K)`).
