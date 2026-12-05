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


The draft rival table follows. Answer the four questions at its end, then give a final verdict per rival: KEEP / MODIFY (say how) / DROP, and list any rival you would ADD (published before mid-2023, same information, equal SE). Mark every item where a rival is over-equipped as OVER-EQUIPPED. Be concrete and brief (under 600 words). You may use your own knowledge of the literature; do not browse.

----
# Pool 10 — rival table (draft for Sol review, 2026-12-05)

Paper: Qian et al., "Block-Wise Index Modulation and Receiver Design for High-Mobility OTFS Communications",
IEEE TCOM 2023 (arXiv:2306.12042). Main figure: Fig. 8 (uncoded BER vs SNR, M=64, N=16, 4 GHz, 15 kHz,
300 km/h, L=4, RRC rolloff 0.4, fractional delay and Doppler, perfect CSI, MP damping 0.4, rho=0.1, 10 iterations).

## Paper method (as simulated here)

- DeIM-OTFS: each 4x4 delay-Doppler subframe activates 1 of 4 delay rows (4 bins), 2 index bits + 4 QPSK
  symbols = 10 bits / 16 bins, SE 0.625 bps/Hz.
- Detector: Gaussian-approximation MP over the DD channel (alphabet QPSK plus zero). The block-activity
  constraint enters each iteration as an exact sum-product over the 4 allowed patterns of each subframe;
  this is the quantity the paper's MLJSAPD layers 2-3 approximate, so our version is at least as strong as
  the paper's detector.
- Energy: equal total frame energy across schemes (active symbols scaled by sqrt(16/4)). Reproduction showed
  this is the paper's normalisation (with unit-energy symbols the DeIM curve is ~6 dB off the paper's).

## Reproduction (anchors, 3000 frames, default channel set before any result)

| Curve | Paper point (Fig. 8) | Ours at the same BER | Deviation |
|---|---|---|---|
| Conventional OTFS BPSK, MP (paper's own baseline) | 0.02 @ 6 dB | 6.4 dB | +0.4 dB |
| DeIM-OTFS QPSK, MLJSAPD (paper method) | 6e-4 @ 9 dB | 9.2 dB | +0.2 dB |

Limitation: above 1e-4 the paper's curves fall faster than ours (conventional OTFS +1.5 to 2 dB at
12 dB). The delay profile is not given in the paper; four alternative delay settings were scanned and none
matched all four readable points within 0.5 dB, and the 12 dB points rest on few errors. We keep the default
(4 paths, delays i.i.d. uniform on [0, 4] Ts, equal mean power).

## Candidate equipped rivals (same SE 0.625, same total frame energy, same CSI, same detector family and iterations)

| # | Rival | Published / steelman | Equipping (GATES §1) | R1 tuning grid |
|---|---|---|---|---|
| R-a | Random IM-OTFS: 2 of 16 bins active per 4x4 subframe, QPSK, 64 allowed patterns (6 index bits + 4 bits) | Published before submission (IM-OTFS, refs [32],[33] of the paper); the paper's own Fig. 3 uses exactly this configuration at equal SE | Equal frame energy (active symbols x sqrt(8)); its pattern constraint is fed into MP with the same exact sum-product the paper method gets (R3: equal iterative feedback); same 10 iterations | damping {0.4, 0.6}; pattern subset {first 64 lexicographic, 64 with largest pairwise distance} |
| R-b | Partially loaded OTFS: BPSK on a fixed, known set of 10 of 16 bins per subframe (no index bits) | Textbook steelman (rate matching by zeroing bins at equal SE) | Equal frame energy (active symbols x sqrt(1.6)); plain MP over the active bins; same 10 iterations | damping {0.4, 0.6}; two layouts (rows 0-1 plus half of row 2; spread) |
| R-c | Partially loaded OTFS: QPSK on a fixed set of 5 of 16 bins per subframe | Textbook steelman | Equal frame energy (x sqrt(3.2)); plain MP; same iterations | damping {0.4, 0.6} |

Not a rival: conventional OTFS BPSK on all bins (SE 1.0, unequal SE) — kept only as the reproduction anchor.

## Readout (to be pre-registered after review)

- Target BER 1e-4 (inside Fig. 8's range; the paper's claim is "nearly 2 dB over traditional OTFS in the
  high SNR region").
- Best equipped rival = the rival configuration with the lowest SNR at 1e-4 in a tuning run (separate seed).
- Margin = SNR_rival(1e-4) - SNR_DeIM(1e-4), log-BER interpolated on the SNR grid; paired frame bootstrap
  95% CI (shared channel draws and noise). A column: point >= +0.75 dB and CI lower bound >= +0.50 dB.
- Frames sized so CI half-width <= 0.1875 dB (pilot: 0.39 dB at 3000 frames -> about 13000 frames).

## Questions for the reviewer

1. Is this the strongest published same-information rival set at equal SE? Missing anything published
   before mid-2023 that a referee would name?
2. Over-equipping check: does any rival get information or resources the paper method lacks?
   (In particular: R-a's pattern-aware sum-product detection; the fixed known layouts of R-b/R-c.)
3. Does giving R-a the pattern-aware sum-product count as "stitching core modules from several papers"
   (GATES §1 forbids that), or as the equal iterative feedback R3 requires?
4. Is the target BER, the margin definition and the CI method sound?
