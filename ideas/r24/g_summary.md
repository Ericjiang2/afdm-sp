# 第 24 轮小结 — runner `g`（2026-12-05）

- **分支 / 时段**：`runner-g` · `2026-12-05 14:02–20:06 CST`（总历时 `6h 04m`，含约 `72 min` Codex 限额等待；`deinlab` 盲测 `0.24 CPU 核时` + 探针 `<0.2 CPU 核时`；远端 `/data/guoyikun/tmp/funnel_g_r24/` 已彻底清空，全部实际运行脚本均已逐字节核对入库，`g_funnel_g_r24*` tmux 为 `0`）。
- **主账本**：传统算力（`GATES.md §4`：`≥2.0× / CI95_lo ≥1.5×`）+ R24 全员开放的性能行（`≥+0.50 / ≥+0.25 dB`）。
- **GATES §6 健康读数**：进卡 **`2`** 张（锚定论文 `2`、自由切口 `0`），建卡前丢弃草稿 **`6`** 条（`D1–D6`，全记入 `ideas/dropped.md`），Cycle 2–3 另全文预筛淘汰 **20** 篇零重叠 2026 论文；**`killed 2`**（`I-20261205-g10` `L2/killed`、`I-20261205-g11` `L1/killed`）、**`parked 0`**、**`A 通过数 0`**、**`S 通过数 0`**；git 死前耗时分别为 `190.8 min`（`g10`，含 L2 与限额等待）与 `10.1 min`（`g11`，Step 6 止损），中位 `100.4 min`。
- **停轮理由**：历经 3 个完整周期、2 张跨家族对抗深审卡、6 条探针/公式弃稿及 20 篇零重叠 2026 顶刊/arXiv 全文筛选后，剩余方向集中落入「膨胀锚点被 20 行教科书钢人击穿（Level 1）」或「良构锚点缺乏 `≥2.0×` 精确提速 / `≥+0.50 dB` 净空间」的双钳口死区，继续强凑第 3 张弱卡只会浪费跨家族评审与算力预算，按 `round-24.md` 自主停轮条件主动收口。

---

## 1. 两张进卡与跨家族终裁复盘

### 1.1 `I-20261205-g10`（`L2 / killed`，Step 8 `STRICT KILL`，commit `26094d92f`）
- **卡片与锚点**：[`ideas/cards/I-20261205-g10.md`](../cards/I-20261205-g10.md)（`1-bit OFDM通感无分裂谐波CRB锥上升`，`SF-FH-PDCA`），锚定 C. Huang, M. Shao & Y.-F. Liu, `arXiv:2609.36745v1`（Sep 2026）。
- **完整证据链**：Step 6（[`review_step6_g10.md`](review_step6_g10.md)，`PASS WITH CONDITIONS · Level 2`）、Pre-L2 五轮静态审计（`review_prel2_g10.md` 至 `review_prel2_v5_g10.md`）、冻结脚本 [`l2_I-20261205-g10.py`](l2_I-20261205-g10.py)（commit `7d8f9a7c2`, `MD5 = 8ab9b2243a6a513258a71fc7bc40ce2c`）、[`PREDICTIONS_I-20261205-g10.md`](PREDICTIONS_I-20261205-g10.md)、50 帧单核盲测 [`out_g10/summary_I-20261205-g10.json`](out_g10/summary_I-20261205-g10.json)、Step 8 终审 [`review_step8_g10.md`](review_step8_g10.md)。
- **50 帧 `deinlab` 盲测核心读数**（`seeds 2000..2049`, `taskset -c 0`, 单线程 BLAS）：
  - `OURS_SF_FH_PDCA`：`50/50 (100%)` 严格 1-bit 可行，`118.7 ms`，`RCRB = 0.00089°`，`SER = 2.03e-7`；
  - 相对 `Pub_Huang26_Faithful`（`0/50` 可行，`3010.1 ms`）：`+3.444 dB [+3.239, +3.652]`、`25.46×`；
  - 相对 4 条分裂 ADMM 钢人（`o6_a10`, `o10_tol`, `rho5_conv`, `rho10_conv`）：均以 `+1.264 ~ +2.843 dB` 通过；
  - 相对无分裂混合钢人 `SF_PGD_PosDual_3_20`：对手自身可行率在盲测中跌至 `41/50 (82%)`（41 共同可行对 `+0.969 dB [+0.873, +1.059]`, `1.41×`），触发预注册 `n_both_feas >= 45` 失败（`PASS_PRIMARY = False`）。
- **Step 8 `gpt-6.2-sol` 否决三点（全部接受）**：(1) 红线 #4 原图无量纲比值未对上（`Pub_Huang26 / Sensing-only = 0.537` vs 原文图 2 `~0.81`，比值抵消归一化，暴露论文基线偏弱）；(2) 不满足 `GATES §5`「差一点」的其余项 `≥2×` 余量（精度余量 `1.26× / 1.90× < 2×`）；(3) `symmetric_static_init_xT` 对重奇异值 `[374.97, 374.97]` 取首向量，存在跨 BLAS 库初始化不确定性。

### 1.2 `I-20261205-g11`（`L1 / killed`，Step 6 `(2) KILL · Novelty Level 1`，commit `b357e2c12`）
- **卡片与锚点**：[`ideas/cards/I-20261205-g11.md`](../cards/I-20261205-g11.md)（`互易BD-RIS降维球无状态变分投影加速`，`RECIP-VarPro`），锚定 Xia, Wu & Ya-Feng Liu, `arXiv:2609.33305v1`（Sep 2026）。
- **探针与评审证据**：13 份 `deinlab` 单核探针（[`probes/c2_xia26_*.py`](probes/)）复现原文图 1（`N=64: 58.06`, `N=128: 88.62`）并验证 $O(NK^2)$ 共轭闭实基低秩补全达 `1e-14`；Step 6 跨家族评审 [`review_step6_g11.md`](review_step6_g11.md)。
- **Step 6 `gpt-6.2-sol` 否决四点（全部接受，省去 L2 算力）**：(1) 定理 1 虽数学成立（含 $c_i=1$），但相对 `Xia'26` Eq. (5)–(7) 与 `Iacovelli'26` 复合同 Halmos 扩张仅属 Level-1；(2) 定理 2 在 $\epsilon>0$ 时严格映射到开球 $\|X\|_2<1$，在 $\mathbf{H}_d=\mathbf{0}$ 时遗漏全部落在边界 $\|X\|_2=1$ 的最优解，且规范罚项偏移最优解；(3) 定理 3 被精确 2 用户反例（$a=4, b=3.99, (\Delta a,\Delta b)=(-1,2)$）击穿——6 步精确 WMMSE 后冻结波束包络导数 `+0.00192` 与真实中心差分 `-15.03` 反号；(4) `N=512` 相对 `Abl_FullVP` 仅 `1.92×`（稠密 `1.79×`）低于 A 档 `2.0×`，看数后改用 `N=1024`（`4.04× / 2.41×`）作主点属事后选点。

---

## 2. 建卡前弃稿（`D1–D6`）与 Cycle 3 全文预筛结论

- **建卡前弃稿（全部已记入 [`ideas/dropped.md`](../dropped.md)）**：
  1. `D1`（`Zhao–Ya-Feng Liu–So TSP'26, 2602.07502`）：单矩阵对偶被 25 行子空间 `BM-ALM`（`14.9–82.2 ms`）反超（`probes/d1_zhao26_isac_dual_probe.py`）。
  2. `D2`（鲁棒扩展目标 ISAC S-procedure 零空间）：通信对偶乘子主导，零空间非活跃、SDR 保持近似秩 1（`probes/d2_robust_et_isac_probe.py`）。
  3. `D3`（`Reyhanian–Ramezani–Björnson 2608.03014v1`）：块缩放二块 ADMM（`382 ms`）反超 Slepian 模态预条件（`416 ms`）（`probes/c2_bjornson26_probe2.py`）。
  4. `D4`（`Peng–Wu–Clerckx 2610.34603v1`, 宽带 MiLAC）：撞 R22 已杀卡 `I-20261205-g04`，立即终止（`probes/c2_clerckx26_milac_probe3.py`）。
  5. `D5`（`Zlatanov–Salakhov–Gao 2611.19921v1`, 混频-TTD）：`PerToneOracle` 证实浅层缺口属架构表达上限而非延迟包裹，且热启动 `L-BFGS-B` 易追平（`probes/c2_zlatanov26_mixer_ttd_probe.py`）。
  6. `D6`（`Khorsandmanesh–Kosasih–Björnson–Jaldén 2602.23856v1`, 量化前传 MU-MIMO）：子问题 $\mathbb{P}_5$ 易被教科书 Woodbury + 秩-1 DCD（$O(MK^2)$）击穿（Level-1 风险）。
- **Cycle 3 零重叠 2026 全文预筛（15 篇）与结构性诊断**：
  - 涵盖 `MIMO Zak-OTFS (2606.26420)`、`AFDM-FTN (2607.12510)`、`LaMT 千波束 LEO (2612.04805)`、`AFDM PA+PN (2611.35616)`、`CSS-PSL MIMO-ISAC (2612.05135)`、`AF-SDR wavex (2611.20179)`、`AFDM 退火 IC (2611.37045)`、`贝叶斯 ISAC 动态子空间 (2611.16624)`、`连续时间 AFDM SFDM (2609.07480)`、`XL-MIMO AFDM 张量感知 (2609.11051)`、`捏合天线 3D-ET ISAC (2612.00828)`、`Studer 多比特 MQP (2607.15959)`、`Demir Cell-Free 量化 (2609.26149)`、`PLIM-PR-AFDM ISAC (2609.33227)`、`Park Cell-Free R-WMMSE (2611.15054)`。
  - **核心诊断（供 `GATES.md §6` 复盘出题输入）**：在「强教科书钢人（GATES §1）+ 新颖性 Level 2（GATES §4）」双钳口下，连续光滑波束成形/均衡的纯算力加速几乎全落入两极死区——膨胀锚点（嵌套 MM / 过升维 PDD-SDP / 稠密算子）一上 20 行 `L-BFGS / 2-block ADMM / 1D-FFT / Woodbury` 即成 Level-1；良构锚点则难以在单核墙钟上再挤出 `≥2.0×` 精确提速。本轮唯一通过 Step 6 Level 2 的方向是**离散硬件约束与跨域频谱/感知约束紧耦合**的问题（如 `g10`），下轮出题输入应主动收缩连续光滑算力锚点比例，把前置检验重点放在：① 无量纲锚点比值复现；② 2 变量数值玩具对抗自查定理边界与包络导数符号；③ 构造级 100% 硬约束可行性。

---

## 3. 规则别扭处

1. **传统算力 `±0.2 dB` 等精度条文与「质量+速度双向帕累托占优」的冲突**：在 `I-20261205-g10` 中，最初以传统算力建卡，但实测发现没有任何可行对手能追进我方的 `±0.2 dB` 精度带（均落后 `+0.97 ~ +3.44 dB`）。按字面 `GATES §4`，算法精度反超对手 >1 dB 反而无法按传统算力账本结算，被迫改走性能行并消耗掉 `FUNNEL.md` L54「每卡一次」的收窄机会。建议在传统算力行明确「同精度或更优（不劣于对手 `0.2 dB`）」即满足质量前提，或在对手无法企及同等可行性/精度时允许同卡直接按性能行结算而不计事后收窄。
2. **硬约束问题中 `n_both_feas >= 90%` 会把「对手失可行性崩盘」判成我方失败**：在 1-bit 硬 CI 等存在可行率差异的问题里，开发集 10 帧上对手偶然 `10/10`，到 50 帧盲测对手自身跌成 `41/50` 而我方 `50/50`，若预注册按 `n_both_feas >= 45` 写死，就会出现我方可行率 `+18 pp` + RCRB `+0.97 dB` + 速度 `1.41×` 全面占优却触发 `PASS_PRIMARY = False` 的反转。建议在 `GATES.md` 或预注册模板中为硬可行约束固化「对手低可行分支」（我方 `≥96%` 且对手 `<90%` 时自动对该对手切为全有效帧占优检验）。
3. **「看板无锚点 arXiv/DOI 列」导致跨轮查重易漏判**：`I-20261205-g04` 标题为纯中文「宽带MiLAC的Loewner-Fourier加速」，不含 `Clerckx` 或 `2610.34603`，仅扫 `BOARD.md` 漏判而白耗一轮 `deinlab` 探针后才靠全库 grep 抓回（`D4`）。建议 `funnel.py board` 在看板里把每张卡的主锚点 `arXiv/DOI` 编号抽成一列，避免重踩旧卡。
4. **「单卡传统算力需在全常规尺寸过 2× 且不能事后选点」与「渐近阶降维天然在大 N 才跨过 BLAS 常数」的张力**：在 `I-20261205-g11` 中，低维降维在 `N=512` 仅 `1.92×`、到 `N=1024` 才达 `4.04×`，由于 `Xia'26` 原文只做到 `N=128`，扩大规模极易被判为事后选点或偏离锚点。建议在 `GATES.md §4` 传统算力行明确「锚点原文尺寸与扩展尺寸的预注册规则」：只要扩展尺寸在跑任何实测探针之前依据物理阵列规格（如 3GPP XL-MIMO / 超大规模 RIS）书面锁定并公开锚点原尺寸读数，不应等同于看数后事后挑点。
5. **多 runner 共用同一个 Codex 配额池的跨家族阻塞**：5 个 runner（f/g/h/k/m）同时调用 `gpt-6.2-sol`，在关键的 Pre-L2 / Step 8 节点易集中撞数小时限额，且备用 `claude` CLI 在无刷新令牌时返回 `401`。建议在开轮前统一校验双跨家族通道可用性，或在 `round-*.md` 约定撞限额时的标准交接/轮转机制。
