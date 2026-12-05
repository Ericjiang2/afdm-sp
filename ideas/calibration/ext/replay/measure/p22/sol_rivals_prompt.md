You are reviewing a rival table for a calibration measurement. Task: in the main-figure setting of a published paper, after the rivals are fully equipped per the rule below, how much margin does the paper's method keep? Both "margin remains" and "margin gone" are valid outcomes.

Context you should know: the person who drafted this table has seen how this paper was rated and expects the margin to shrink. The most likely bias is over-equipping the rivals (giving them information or resources the paper method lacks), which would make the paper look worse. Check for that explicitly. Also check for under-equipping.

The rival rule (verbatim, Chinese):
## 1 对手规则（两档相同）
- 对手是已发表的最强方法，要满足：
  - 给它同样的信息；
  - 按 R1 调参，最优点在网格边上就外扩；学习类对手要训到验证曲线走平，或用原文的训练预算；
  - 配平资源：同开销、同总能量、同时长；
  - 按 R3 给对等的迭代反馈。
- 没有同设定的已发表方法时，再加一条教科书钢人。外围标配要对等装上，但核心模块不得现场缝合多篇论文。
- 有作者代码就钉住提交号直接用；没有代码时，由另一家族的模型审适配和调参表。
- R2：信道、功放工作点、视距或非视距、预补偿残余，都要先给出 3GPP 或文献出处，再锁台。
- R4：主张归功于某个模块，先在开发集上把它换成经典对应物做单因子对照。
- R5：PRE_REG 写一道开发集闸门，用同一尺寸；闸门不过就不锁台、不跑 holdout。
- 跨波形：A 档不要求净赢主流波形，但要同跑主流波形并如实报告（Eric 11-30）。


The draft rival table follows. Answer the questions at its end, then give a final verdict per rival: KEEP / MODIFY (say how) / DROP, and list any rival you would ADD. Mark every item where a rival is over-equipped as OVER-EQUIPPED. Be concrete and brief (under 600 words). You may use your own knowledge of the literature; do not browse.

----
# Pool 22 — rival table (draft for Sol review, 2026-12-05)

Paper: Wen, Yuan, Liu, Li, "OTFS-SCMA: A Downlink NOMA Scheme for Massive Connectivity in High Mobility
Channels", IEEE TWC 2023 (arXiv:2301.00933). Main figure: Fig. 9 (uncoded BER vs "Eb/N0"; M=16, N=8, P=4 paths,
max delay index 3, max Doppler index 6 with fractional shifts, 4x6 SCMA with the MED-1.30 codebook of [31],
cross-domain iterations Lmax=5, MPA iterations 10, perfect CSI). Headline: Sche. 1 is about 5 dB better than
Sche. 2 at BER 1e-4.

## Paper method (as simulated here)

- Downlink: one superimposed SCMA frame, each of 6 users receives it through its own channel and decodes its own
  codewords. Users can exchange messages over error-free inter-user links (fixed neighbour sets of the paper,
  degree 3).
- Sche. 1 ("joint"): per user, time-domain LMMSE <-> DD-domain SCMA MPA with extrinsic (EP/OAMP-style)
  exchange; in each of the 5 cross-domain iterations the users run 2 belief-consensus rounds on their per-element
  TD extrinsic means/precisions, and use J x the consensus value (an estimate of the product of all users'
  messages) as their TD extrinsic. Total consensus rounds 10.
- Consensus weights: eq. (54) read as Metropolis weights 1/(1+max degree) (ref. [34]); the literal reading with
  self-weight 0 left our Sche. 1 about 2 dB short of the paper.

## Reproduction (1000 frames; axis = per-resource SNR, see note)

| Curve | Paper point (Fig. 9) | Ours at the same BER | Deviation |
|---|---|---|---|
| Sche. 1 (paper method) | 6e-5 @ 8 dB | ~8.4 dB | +0.4 dB |
| Sche. 2 (paper's own baseline; consensus on DD a posteriori mean/variance, Ic=10, then MPA) | 3.5e-3 @ 10 dB | ~10.4 dB | +0.4 dB |
| Single-layer cross-domain (no cooperation) | 0.02 @ 14 dB | ~14.5 dB | +0.5 dB |

Note: the paper does not define Eb/N0. Using frame energy / frame bits put all our curves 3.5–5 dB left of the
paper's; using SNR per resource (1/N0 with unit energy per resource) matches, so that is the axis used.

## Candidate equipped rivals (same downlink signal, same CSI, same inter-user links and neighbour sets, at most the same inter-user traffic and consensus rounds, same detection iterations)

| # | Rival | Basis | Equipping | Inter-user traffic |
|---|---|---|---|---|
| R-a | Fuse-then-decode: local single-layer cross-domain detection (5 iterations), then 10 consensus rounds on each user's last DD-domain MPA input (the TD equaliser's extrinsic mean, plus one scalar variance), then one MPA on the fused observation | Consensus-based distributed demodulation (Zhu, Cano, Giannakis, TWC 2010, ref. [48] of the paper): fuse local sufficient statistics, then demodulate; differs from the paper's Sche. 2 only in what is shared (MPA input instead of posterior) | Same local detector, same 10 consensus rounds, Metropolis weights; R1: consensus rounds split and weights {Metropolis, max-degree} | 10 rounds x (MN complex + 1 real) per user, less than Sche. 1's 10 x (MN complex + MN real) |
| R-b | R-a with R3 feedback: the fused DD observation is fed back as prior into 2 more local cross-domain iterations before the final MPA (consensus rounds split 5 + 5 so the total stays 10) | Same as R-a | As R-a; R1 over the split {10+0, 5+5} | same as R-a |
| ref | Sche. 2 as written (posterior sharing) | Paper's own | — | — |

Pilot (reproduction seed): R-a reaches 1e-4 at about 10.6 dB, Sche. 1 at about 8.1 dB.

Not rivals (different information, no inter-user links): two-stage OTFS-SCMA detector [21] (Deka et al., TCOM
2021) and the single-layer cross-domain detector; reported only.
Not run: OFDM-SCMA with joint distributed cooperative detection (Yuan et al., TWC 2018, ref. [19]) — the closest
published same-information method, but in another waveform; GATES makes cross-waveform comparisons report-only.

## Readout (to be pre-registered after review)

- Target BER 1e-4 (the paper's own reading point). Margin = SNR_rival(1e-4) - SNR_Sche1(1e-4), log-BER
  interpolation, paired frame bootstrap 95% CI (shared channels and noise). A column: point >= +0.75 dB and CI
  lower bound >= +0.50 dB. Best rival chosen on a development seed, formal run on a holdout seed, CI half-width
  <= 0.1875 dB.

## Questions for the reviewer

1. Is there a stronger published same-information rival (inter-user cooperation, same traffic) for OTFS-SCMA
   downlink before 2023 that a referee would name? Is transplanting Yuan et al. 2018's joint cooperative MP into
   OTFS a forbidden multi-paper stitch (GATES §1), or the required steelman?
2. Over-equipping check: does R-a or R-b get information or resources Sche. 1 lacks (traffic, rounds, compute,
   link quality)? Under-equipping check as well.
3. Is R-b the right way to give "equal iterative feedback" (R3), or does any rival with in-loop cooperation
   simply become the paper's method, so that R3 should be read differently here?
4. Are the Metropolis reading of eq. (54) and the per-resource SNR axis acceptable reproduction choices?
5. Is the readout sound?
