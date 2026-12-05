Second review, same calibration measurement (OTFS-SCMA downlink, pool 22). You reviewed the rival table before; your answer is appended at the end. Following it, I implemented three rivals. Review the ADAPTATION, mainly for over-equipping (the drafter expects the margin to shrink, so over-equipping is the likely bias), and also under-equipping. Answer in under 450 words: per rival KEEP / MODIFY (how) / DROP, and mark OVER-EQUIPPED items.

Paper method (Sche. 1, "joint"): per user, 5 cross-domain iterations of TD LMMSE <-> DD SCMA MPA (10 MPA iterations each); in every iteration 2 belief-consensus rounds (Metropolis weights) on per-element TD extrinsic (precision-weighted mean, precision), J x consensus value used as the global message.

Rival "yuan" (adapted from Yuan et al. TWC 2018, ref. [19]; no author code): per user, Gaussian BP-EP on the DD-domain channel graph y_DD = H_DD x + n (H_DD from the paper's own channel model; per row the largest entries holding 99.9% of row energy, the dropped energy added to the noise variance). Factor->variable: Gaussian interference cancellation per edge. Each user's measurement message per variable (sum of edge precisions, precision-weighted mean) is shared by 2 belief-consensus rounds per iteration (Metropolis), J x consensus value = global measurement message, which is the MPA input (per-element variance). Variable->factor: EP, MPA posterior moments divided by the edge's own message; fallback to the prior if the precision is not positive. 5 iterations, 10 MPA iterations, damping on variable->factor messages (R1 grid). No TD equaliser, no unitary cross-domain transform. Traffic per round: MN complex + MN real per user, same as Sche. 1. Compute per iteration: sparse message passing instead of an MN x MN LMMSE solve.

Rival "fuse3": local cross-domain detection (the paper's single-layer detector) in iterations 1-3; in iterations 4 and 5 users fuse their DD-domain MPA inputs (mean, one scalar variance) with 5 consensus rounds each, MPA on the fused input, feedback to the local TD equaliser = MPA posterior divided by the user's own DD message. "fuse4": same with fusion only in iteration 5 (10 rounds). Same 5 iterations, no extra MPA.

Smoke test (200 frames; BER at per-resource SNR 6 / 8 dB): Sche. 1 2.0e-3 / 6.5e-5; yuan 1.6e-3 / 6.5e-5; fuse3 3.8e-3 / 3.0e-4; fuse4 1.7e-2 / 3.5e-3; yuan without cooperation 0.18 / 0.15 (close to the paper's single-layer curve).

Questions: (1) Is "yuan" a faithful adaptation that keeps [19]'s core, or does it take anything from the paper under test? (2) Any over- or under-equipping (information, traffic, consensus rounds, iterations, compute, link quality, the 99.9% truncation)? (3) Plan: development seed picks the best rival among {yuan with damping 1.0 / 0.7, fuse3, fuse4} at 8 dB; formal holdout run reads the margin at BER 1e-4. Sound?

---- your previous answer ----
**试跑余量约为 +2.5 dB。** 在误比特率 \(10^{-4}\) 处，R-a 需要约 10.6 dB，Sche. 1 需要约 8.1 dB。配平后的余量尚未测出，现有数据无法判定余量保留还是消失。

1. **已发表对手。** 据我所知，没有能确认在 2023 年前同时匹配下行 OTFS-SCMA、用户间协作和通信预算的已发表方法。Yuan 等（2018，[19]）是最接近的候选。保留它的联合协作消息传递核心，只把本地观测模型换成含分数多普勒的 OTFS 模型，符合钢人规则。若再把 Sche. 1 的跨域均衡与译码循环接进去，就成了规则禁止的核心拼接。原版 OFDM-SCMA 也须同跑并报告，按相同净载荷、总能量和时长计入循环前缀开销。

2. **资源核对。** **OVER-EQUIPPED — R-a** 在五轮完整检测后又做一次 MPA（消息传递译码）。**OVER-EQUIPPED — R-b** 在原五轮上再加两轮本地检测，另列的末次 MPA 也须计入预算。两者使用相同的本地信道信息、无误码链路和邻居图，十轮通信本身没有超配。反向偏差在于两者只传一个方差，可能丢掉逐元素可靠度。开放同一逐边比特预算，在开发集比较标量与对角表示，并核对实际计算量、通信量、总能量和时长。

3. **R3 反馈。** 在五轮内重排，例如本地三轮后融合，余下两轮使用协作反馈，末次译码计入第五轮。继续共享时延–多普勒域消息即可保留区别，Sche. 1 共享的是时域外信息。融合时对精度及精度加权均值求和。反馈只引入来自其他用户的新证据，剔除自身贡献和已回流的公共信息，避免把重复证据当成独立观测。若要把增益归因于反馈，按 R4 固定消息类型和预算，只切换反馈。

4. **复现口径。** Metropolis 权重可作为明确记录的复现选择。三邻居时每条边和自权重均为 \(1/4\)。鉴于两种读法造成约 2 dB 差异，应对各协作曲线统一跑两种权重的敏感性检查。横轴标为每资源信噪比，用叠加帧的实际平均发射能量归一化。论文的 \(E_b/N_0\) 定义仍未确认。

5. **读数。** 保留对数误码率插值和配对帧自助法。每次重采样整帧，保留共享随机性的用户、曲线和信噪比点。锁台前补齐 R2 出处，并让同尺寸开发集通过 R5，确认目标两侧都有采样、尾部误码数和精度足够。保留 A 档门槛，另预注册“余量消失”的判据，例如置信上界低于 +0.50 dB。其余结果可判为未定。开发集选出的赢家只支持对该对手的结论。若要报告全表最佳，冻结所有合格对手并使用同时置信区间。

- **R-a — MODIFY。** 在第五次译码前融合，把融合后的译码计作第五次。
- **R-b — MODIFY。** 五轮内安排反馈，扣除重复证据，按共同预算调通信轮次分配。
- **Sche. 2 — KEEP。** 保留论文参考线。
- **Deka [21]、单层跨域 — DROP。** 保留为无协作对照。
- **ADD。** Yuan 等（2018）的原版 OFDM-SCMA 和保留其检测核心的 OTFS 适配版。有作者代码就固定提交号。无代码时，请另一模型家族审适配和调参表。
