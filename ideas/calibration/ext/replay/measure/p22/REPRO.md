# Pool 22 — reproduction record (2026-12-05)

Paper Fig. 9 points (read from the figure, BER vs "Eb/N0"): Sche. 1 0.08 / 0.035 / 9e-3 / 1e-3 / 6e-5 at
0 / 2 / 4 / 6 / 8 dB; Sche. 2 0.15 / 0.11 / 0.08 / 0.05 / 0.02 / 3.5e-3 / 2e-4 at 0–12 dB (step 2); single-layer
cross-domain about 0.15 @ 6, 0.08 @ 10, 0.04 @ 12, 0.02 @ 14 dB.
Not given or ambiguous in the paper: the Eb/N0 definition; path gain and delay/Doppler distributions (we use
CN(0, 1/P) gains, integer delays uniform on {0..3}, Doppler index uniform on [-6, 6]); eq. (54) consensus weights.

## Choices, each settled by the data below

1. Codebook [31] transcribed from arXiv:2101.03355v4 App. C; checked: unit power per user, MED 1.297 (paper 1.30).
2. Superimposed-codeword moments for the DD -> TD extrinsic come from each resource node's belief over its 64
   codeword triples. (A first version summed per-user marginal variances; it overstated the posterior variance,
   made the extrinsic precision negative and the iterations diverge.)
3. Axis: frame energy / frame bits put all curves 3.5–5 dB left of the paper; SNR per resource (1/N0, unit energy
   per resource) matches. Used throughout.
4. Consensus weights: the literal 1/max(|S_j|,|S_g|) with |S| = 3 neighbours gives self-weight 0 and left Sche. 1
   about 2 dB short; 1/(1+max degree) (Metropolis) matches. Yuan et al. 2018 (same group, ref. [19]) writes the
   same formula and calls it "the metropolis weight [49]", which supports this reading.
5. Sche. 2 shares the DD-domain a posteriori mean/variance (as the paper writes), Ic = 10. Sharing the MPA input
   instead (`separate_prior`) is about 2 dB better than the paper's Sche. 2; kept only as a rival idea.
6. An early run left Ic = 2 for Sche. 2 by mistake; superseded by the Ic = 10 runs below.

## Runs (deinlab unless noted; 1000 frames, seed 12)

| Run | Result (BER) |
|---|---|
| local, first version, Eb axis | single 0.089 @ 6, 0.010 @ 12 (3.5–5 dB better than paper) |
| repro_re (local), maxdeg, Ic = 2 for all | joint 8.8e-3 @ 6, 1.0e-3 @ 8 (about 2 dB short) |
| repro_re_metro | single 0.191 @ 6, 0.104 @ 10, 0.060 @ 12, 0.028 @ 14; joint 0.0159 @ 4, 2.1e-3 @ 6, 1.17e-4 @ 8; central 1.4e-3 @ 6, 6.3e-5 @ 8 |
| repro_sep_ic10_both (Metropolis) | separate_post 0.066 @ 6, 0.016 @ 8, 4.9e-3 @ 10, 1.0e-3 @ 12; separate_prior 0.016 @ 6, 3.1e-3 @ 8, 2.3e-4 @ 10, 1e-5 @ 12 |

## Anchors

- Sche. 1 (paper method): 6e-5 @ 8 dB in the paper, ours about 8.4 dB (+0.4 dB).
- Sche. 2 (paper's own baseline): 3.5e-3 @ 10 dB in the paper, ours about 10.4 dB (+0.4 dB); 0.02 @ 8 dB, ours
  about 7.8 dB (-0.2 dB).
- Both within 0.5 dB. Single-layer is about 0.5–1 dB worse than the paper's. The paper's roughly 5 dB gap between
  Sche. 1 and Sche. 2 at 1e-4 also appears in ours.
