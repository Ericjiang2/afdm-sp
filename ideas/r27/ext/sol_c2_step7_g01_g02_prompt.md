You are an independent, hostile cross-family reviewer (`gpt-6.2-sol`, read-only) performing a batched **Step 6 Prior-Art Pre-Screen + Step 7 Static Script & Steelman Baseline Audit** for Round 27 (`runner-g`) in `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation`.

Read these files directly from disk:
1. `ideas/r26/criterion.md` and `ideas/GATES.md`
2. `ideas/r27/g_predictions.md`
3. `ideas/r27/probes/r27_g_common.py`
4. Card 1 (`P1`): `ideas/cards/I-20261207-g01.md`, `ideas/r27/probes/p1_r27_sbfd_ue_cli.py`, `ideas/r27/probes/p1_out.json`
5. Card 2 (`P2`): `ideas/cards/I-20261207-g02.md`, `ideas/r27/probes/p2_r27_bistatic_isac_clutter.py`, and the summary fields (top ~90 lines / bottom ~40 lines, skip huge raw T arrays) of `ideas/r27/probes/p2_out.json`

For EACH of `I-20261207-g01` (`P1`) and `I-20261207-g02` (`P2`), audit the following 6 items concisely and concretely (cite exact line numbers in `.py` files):

1. **(i) Steelman Baselines & Tuning Grid Hygiene**:
   - Are the strongest published & textbook baselines in the target setting present with matched `R3` outer loop and textbook calibrations?
   - Check hyperparameter grids (`k_dct` in `P1`'s `S3/S4`; `prior_reg = 0.3` boundary tie in `P2`'s `primary_table3` vs interior `10.0` in `BS_MODEL2`). Could expanding `k_dct` in `P1`'s `S3/S4` or `prior_reg < 0.3` in `P2`'s `S4` materially shrink the gap?
2. **(ii) Clean Baseline & Upper-Bound Parity**:
   - Verify `u_clean_diff_db == 0.0` and whether any baseline is broken on clean data (`C_clean_S`).
3. **(iii) Zero Side-Information Leaks & Single-Factor `U` Symmetry**:
   - Verify blind arms (`S`, `C`) never read `sigma_w2_true`, true channels, true phases, or true data bits/symbols.
   - Verify `U` only receives the stated interference/clutter phases inside the cancellation branch and NEVER de-spins the desired DL/UL signal's own phase noise.
4. **(iv) RNG Stream Alignment & True Cross-Block Linear Convolution**:
   - Verify RNG draws do not shift across `enabled=True/False` or `target_present=True/False`, and beyond-CP paths use true continuous multi-symbol linear convolution (no single-block circular wrap).
5. **(v) Sign, Conjugate & Normalization Invariants**:
   - Check `_proj_rows_perp`, Golub–Pereyra `VarPro` Jacobians (`H_bb, H_ba, H_aa`), GLRT template projection `u_proj`, and `P1` frequency-domain CIR fitting `keep_f`. Flag any real formula/sign bug.
6. **(vi) Prior-Art Occupancy & Intrinsic Feasibility Verdict**:
   - Search your knowledge for any single paper (give authors, venue, year, DOI if known) that already solved:
     * `g01`: Digital blind cancellation of multi-aggressor SBFD/adjacent-band reciprocal mixing + pre-multipath TX phase noise at `Nr = 2` without auxiliary RF reference mixers (`also assess mathematically whether Nr = 2 can actually identify 3 wideband LOs in L2, or if Nr = 2 is fundamentally underdetermined for white-floor PN!`);
     * `g02`: Using the rank-1 uplink spatial orthogonal complement `(I - P_{h_UL})` (or inverse UL spatial covariance) inside dual-LO bistatic ISAC Golub–Pereyra Variable Projection so sample-rate clutter phase recovery stops absorbing co-channel uplink PUSCH on Round 0.
   - Give an explicit `STEP7_VERDICT` (`PASS_STATIC_AUDIT` / `FIX_AND_REVERIFY` / `KILL`) for `g01` and for `g02`, listing the exact surgical fixes needed if `FIX_AND_REVERIFY`.
