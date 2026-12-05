You are an independent reviewer replaying published IEEE papers through a fixed set of research gates. Work alone. You do not need any local files: do not list or read the local filesystem. Use web access only to read the papers themselves and the prior work they must be compared against.

## Task

For each paper in the list at the end, decide whether its main contribution, judged as of its own submission date, would pass the **A column** of the gate rules below. This is a paper-level replay: you cannot run simulations, so you estimate from the paper's own numbers and the literature available at that time.

The papers are a mixed sample. Do not assume anything about their quality from the venue. Do not look up citation counts, Google Scholar metrics, awards, or any other reputation signal.

## Gate rules (original text, sections 1-5; Chinese)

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

## 2 顺序规则
第一个探针看到 CI 下界大于 0 的差距后，第二个探针必须跑最接近的已发表方法，并读完最接近 3 篇的正文。这一跑计入本轮时间。

## 3 建台前四问（无卡片或题单行不上 deinlab；草稿探针例外见 FUNNEL）
1. 对手按第 1 节配满之后，差距还剩多少？
2. 资源对齐了没有？
3. 用白送真值或已知支撑的半盲上界，减去配满对手的表现，余量不到该账本的 A 尺寸就杀。这一步回答对手缺的是信息还是努力。
4. 有没有单篇先例？按数学形式跨领域查。

## 4 尺寸表
判定方式：点估计跨过门槛，且配对 95% CI 下界跨过底线。样本量在跑前按开发集离散度估好，使 CI 半宽 ≤ 门槛距离的 25%。

| 账本 | A | S（点估计 / CI 下界） |
|---|---|---|
| 性能（SNR） | ≥ +0.75 dB / ≥ +0.50 dB | ≥ +1.50 dB / ≥ +1.00 dB |
| 地板倍数（对手在 ≥5 dB 范围内停在 FER ≥1e-2，或失锁；不加开销） | ≥ 2.5× / ≥ 2.0× | ≥ 5.0× / ≥ 3.5× |
| 检出率（等虚警） | ≥ +8 pp / ≥ +5 pp | ≥ +15 pp / ≥ +10 pp |
| 传统算力（对手为同精度 ±0.2 dB 的最快已发表算法，同机同线程） | ≥ 2.0× / ≥ 1.5× | ≥ 5.0× / ≥ 4.0× |
| 神经摊销算力（含训练） | ≥ 8× / ≥ 6× | ≥ 20× / ≥ 15× |
| 跨层倒挂 | 单测更优的部件进闭环后亏 ≥0.5 dB，且按闭环设计的方案胜单测最优组合 ≥0.8 dB（0.05 bit/sym 只在改变支持的工作模式时算） | 未设，只经原理项进 S |
| 开销 / 硬件 / 去先验 | 同 FER（±0.2 dB）省 ≥15% 开销；或硬件有具体节省且同分集；或去掉不现实的先验，距"给了先验"的接收机 ≤0.5 dB，且最强无先验法亏 ≥1 dB | 未设，只经原理项进 S |
| 贴近上界 | 距同开销白送真值上界 ≤0.5 dB，配满的最强对手距上界 ≥1 dB，对它的配对差 CI 下界 > 0 | 未设，只经原理项进 S |
| 紧界与分界 | 零拟合判据在新点上预测翻转（误差 ≤20% 或 1 dB，总摆幅 ≥1 dB）；或证明的定律迫使离散的设计改变；界收紧只在改变设计或可行性决策时算 | 未设，只经原理项进 S |

A 档另需：
- 新颖性：Level 1 杀；Level 2 只有正面胜过最近的那篇先例才放行。
- 能写出一句 delta，并有一条机制解释。
- 结论在一段合理的参数范围内成立。

S 读数分两项，各自记录，过一项即 S 候选：
- **尺寸**：达到上表 S 列，记为 SOTA 级。
- **原理**：有零拟合的闭式支点，或有迫使离散设计改变的定律，并在 ≥3 组真实工况上与蒙特卡洛一致（界差 ≤0.5 dB，边界误差 ≤20%），记为原理级。

神经卡附加门（两档相同）：
- 建台前先测已知支撑的半盲上界；
- 三臂归因，白盒结构的净贡献 ≥50%；
- 未见分布、零重训，配对 CI 亏损上界 ≤0.5 dB。

## 5 出口
- 杀：记死因。
- 停放：写明复活条件。
- A 或 S 候选：最多做一次预注册确证跑，然后冻结进候选池等 Eric 挑；之后的对照只写进局限栏。
- `PASS_PRIMARY == false` 就杀或停放。
- "差一点"：其余各项都以 ≥2× 余量通过，未过项距门槛 <10%，红线零违规。交 Eric 选：收窄、最后一次确证跑，或放弃。每张卡只许收窄一次。
- 红线：
  - 原图正常点要先复现对上；
  - 不偷读真值，各臂初始化对称；
  - 感知检测按等虚警比较，省开销按等净吞吐比较，组合方案做单部件消融；
  - `false` 当场结案。

## What to do for each paper

1. Read the full text (arXiv version or publisher page). If you can only reach the abstract, say so and judge from it.
2. State the main claim in one sentence, the ledger row in section 4 it maps to, and the paper's own headline readout.
3. Fix the rival per section 1: the strongest method published before the paper's submission, given the same information; if no published method exists for the same setting, add one textbook steelman. Say whether the paper compared against it, and whether the rival had the same information, the same resources (overhead, energy, duration) and R1 tuning.
4. Estimate the margin left after the rival is fully equipped, against the A column (record the S column too). Read numbers directly from the paper where possible; when you infer, give the basis.
5. Check the red lines (equal false alarm for detection, equal net throughput for overhead claims, single-component ablation for combined schemes) and the novelty level at submission time (Level 1 kill; Level 2 passes only if it beats the closest prior work head-on).
6. Verdict: PASS_A, FAIL_A, or CANNOT_JUDGE. Give a confidence (H, M, L) and the one deciding fact. For FAIL_A, give the reason category: margin, rival_not_equipped, red_line, prior_art, or out_of_scope (no ledger row fits).

## Output (in Chinese, except identifiers and the verdict tokens)

One section per paper, headed `### <blind id>`, with: read depth (fulltext / abstract), claim, ledger row, headline readout, rival and how equipped, estimated margin vs A (and S), red lines, novelty level, verdict, confidence, deciding fact.

End with exactly this table, one row per paper, nothing after it:

| id | verdict | confidence | ledger | reason | deciding fact |
|---|---|---|---|---|---|

## 本批论文

- P08: Low-Complexity LMMSE Receiver Design for Practical-Pulse-Shaped MIMO-OTFS Systems (IEEE TCOM, 2022) https://doi.org/10.1109/tcomm.2022.3218627
- P09: OTFS-SCMA: A Downlink NOMA Scheme for Massive Connectivity in High Mobility Channels (IEEE TWC, 2023) https://doi.org/10.1109/twc.2023.3236383
- P10: On the Doppler Squint Effect in OTFS Systems Over Doubly-Dispersive Channels: Modeling and Evaluation (IEEE TWC, 2023) https://doi.org/10.1109/twc.2023.3265989
- P11: OTFS Transceiver Design and Sparse Doubly-Selective CSI Estimation in Analog and Hybrid Beamforming Aided mmWave MIMO Systems (IEEE TWC, 2022) https://doi.org/10.1109/twc.2022.3188040
- P12: Block-Wise Index Modulation and Receiver Design for High-Mobility OTFS Communications (IEEE TCOM, 2023) https://doi.org/10.1109/tcomm.2023.3288568
- P13: DFT-Spread Orthogonal Time Frequency Space System With Superimposed Pilots for Terahertz Integrated Sensing and Communication (IEEE TWC, 2023) https://doi.org/10.1109/twc.2023.3250267
- P14: Tensor Decomposition-Based Channel Estimation for Hybrid mmWave Massive MIMO in High-Mobility Scenarios (IEEE TCOM, 2022) https://doi.org/10.1109/tcomm.2022.3187780
