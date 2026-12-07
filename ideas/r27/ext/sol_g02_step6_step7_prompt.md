You are an independent, rigorous, hostile cross-family reviewer (`gpt-6.2-sol`, `--sandbox read-only`) executing a **combined Step 6 Novelty & Intrinsic-Value Pre-Screen + Step 7 Pre-L2 Steelman & Static Code Audit** for card `I-20261207-g02` (`runner-g`) BEFORE any L2 simulation is executed.

Read these files directly from disk in `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation`:
1. `ideas/cards/I-20261207-g02.md`
2. `ideas/GATES.md` and `ideas/FUNNEL.md`
3. `ideas/r27/ext/sol_c2_step7_g01_g02_out.md` (your prior Step 7 audit on P2 probe)
4. `ideas/r27/probes/p2_r27_bistatic_isac_clutter.py` (Step-7 reverified P2 testbench)
5. `ideas/r27/g02_l2/g02l2_predictions.md` (pre-registration with arms, decision table, and probabilities)
6. `ideas/r27/g02_l2/g02_l2_eval.py` (the newly written L2 script — NO L2 simulation has been run yet)

Produce a structured, candid two-part review in Simplified Chinese (keep technical terms, identifiers, citations, and verdict tags in English):

---
## PART 1: Step 6 Novelty & Intrinsic-Value Pre-Screen (Judge FIRST and independently)

Follow `idea-funnel` Step 6 protocol strictly:
1. **Cross-field prior-art search by abstract mathematical form** (NOT scenario keywords alone). Explicitly search and cite **≥ 5 closest works** (with authors, venue/year, DOI or URL, and exact difference from `I-20261207-g02`) across ALL FOUR mathematical structures:
   - Weighted Variable Projection (`O'Leary & Rust 2013` / generalized weighted VarPro) with an **estimated rank-1 interference covariance**;
   - **Oblique projection / null-space projection** (`I - u u^H` or interference subspace projection) followed by phase / clutter / Doppler estimation;
   - **MMSE-IRC pre-whitening** in multi-antenna OFDM / ISAC receivers;
   - **Joint phase-noise and clutter estimation in bistatic ISAC**.
2. **Intrinsic importance vs prior-art occupancy** (score separately):
   - If nobody had done this before, would it merit a strong IEEE Transactions paper?
   - Restate the core mechanism in plain words with one everyday analogy; call out any common textbook practice disguised in jargon.
   - Check the **public-pain** condition (`FUNNEL.md` / `SKILL.md`) and whether the open ledgers (`SNR@FER 0.1` + `Pd@Pfa 0.05`) are reachable.
3. **Target-Structure Coupling & `naive_port` Test**:
   - Evaluate whether per-subcarrier space-frequency UL covariance weighting in `M` (where the weighting operator `W` varies across subcarriers due to the 4-tap frequency-selective UL channel and therefore does NOT commute with time-domain clutter `Phi_A(phi_A)`, forcing `W` to be applied simultaneously to observation, all `Nr * Q_c = 24` dictionary atoms, and phase derivatives before analytically eliminating complex gains) represents genuine structural adaptation `(1b)` / unoccupied `(1a)`, OR whether it is a trivial port / textbook application `(2)` ("硬套 / 纯改符号"), OR blocked / hidden cost `(3)`.
   - Also check whether `S6` (`naive_port` hard null-projection) or another simple published baseline already closes the obstacle.
4. **Explicit Verdict** (put on its own top line of Part 1):
   `STEP6_VERDICT: (1a)` or `(1b)` or `(2)` or `(3)` — with a clear 2–3 sentence justification. (Remember: if `(2)`, L2 will NOT be run and the card will be killed/parked.)

---
## PART 2: Step 7 Pre-L2 Steelman Baseline & Static Code Audit (`g02_l2_eval.py` & `g02l2_predictions.md`)

Audit all 5 Step-7 items with exact line numbers in `ideas/r27/g02_l2/g02_l2_eval.py`:
1. **(i) Steelman Baselines & Compute/Init Parity**:
   - Check `S4` (isotropic VarPro) and `S6` (`naive_port` hard null-projection): Is `S6` fair and strong (not a broken strawman)? Specifically check whether `S6`'s wideband top-singular-vector projection `(I - u_bar u_bar^H)` is the right faithful `naive_port`, OR if there is a stronger/cleaner `naive_port` (e.g., per-subcarrier hard projection with dictionary transform, or whether `S6` should project at Round 1 too when `v_rem ≈ 0` at 14 dB).
   - Verify identical initialization (`phi_b=0, phi_a=0`), identical GN budget (`4 + 2 = 6`), identical 4-round `R3`, and fair per-arm R1 tuning (`prior_reg`, `tune_snrs = [4.0, 8.0]`).
2. **(ii) Clean Baseline Parity & Validity Gates**:
   - Verify `U_clean` vs `C_clean` parity (`u_clean_diff <= 0.30 dB`) and constant-Pfa validity gate (`[0.5x, 2x]` nominal) and `evaluate_preregistered_verdict` against Claude's frozen table.
3. **(iii) Zero Side-Information Leaks**:
   - Verify blind arms (`S4`, `S6`, `M`, `C`) NEVER read true `sigma_w2`, true UL/clutter channels, true phases, true data bits/symbols, true target presence, or true clutter delays (in `estimate_clutter_delays_blind`).
   - Verify `extract_true_ul_channel_for_dw` replays the exact RNG prefix of `p2.generate_p2_frame` without altering any blind arm.
4. **(iv) RNG Stream Alignment & Disjoint Seeds**:
   - Verify zero overlap among tuning (`20710000`, `20715000`), eval (`20720000`, `20920000`), detection (`+500k/+600k/+700k`), diagnostics (`+800k/+850k`), smoke (`20790000/20795000`), and prior r27 seeds (`20310000`, `20340000`).
5. **(v) Mathematical, Sign, Conjugate, Normalization & Solver Invariants**:
   - Check `build_ul_cov_weight_op`, `apply_ul_cov_weight`, `estimate_clutter_weighted_varpro` (`A_w`, `Q_w`, `R_adj`, `Z_B`, `Z_A`, `W_Q`, `H_band_pre`), `solve_varpro_spd`, `estimate_ul_channel_from_dmrs_blind`, and paired bootstrap CIs (`compute_comm_summary`, `compute_det_summary`).
   - Flag any real formula, sign, normalization, or fairness bug that must be fixed BEFORE running smoke/formal L2.
6. **Explicit Verdict** (put on its own top line of Part 2):
   `STEP7_VERDICT: PASS` or `FIX_BEFORE_RUN` — listing every concrete fix if `FIX_BEFORE_RUN`.
