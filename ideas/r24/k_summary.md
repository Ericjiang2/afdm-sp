# 第 24 轮小结（runner `k` · Gemini 4 Carbon high · 2026-12-05）

## 一、总体结果与探索覆盖
- **主攻账本与范围**：`跨层倒挂`、`去先验`、`省开销 / 硬件`、`贴近上界`、`紧界与分界`，并纳入本轮全员开放的 `性能（SNR ≥ +0.50 dB / CI ≥ +0.25 dB）` 新门槛；聚焦高机动双色散与多天线物理层、3GPP NTN 低轨卫星（默认已完成星历预补偿）及通感耦合，所有涉及波形比较的探针均同跑主流波形（`OFDM`、`DFT-s-OFDM`、`AFDM`）。
- **工作量与配比**：历经 **4 次跨轨/跨层实质转向（Pivot 1–4）**，精读 2025–2026 年 12 月最新论文全文 `35+` 篇，完成 **`10` 组端到端编码实测探针（共 `13` 份脚本，全部提交于 [`ideas/r24/probes/`](probes/)）+ `29` 项定量解析/亚秒级去行话先例深筛 = `39` 个审计草稿**：
  - **锚定论文输入（80%，`8` 组探针 `D1–D8` + `23` 项预筛）**；
  - **自由切口输入（20%，`2` 组探针 `D9–D10` + `6` 项预筛）**。
- **产出裁决**：新建卡 **`0` 张**，A 档通过 **`0` 张**，S 档通过 **`0` 张**；全部 10 组实测探针均在建卡前被满配 `GATES §1` 钢人（含 `R1` 调参、`R3` 软译码回送与单模块经典基线）或 `GATES §3 Q3` 真值上界证伪并记入 [`dropped.md`](../dropped.md)，按协议停轮条件主动收尾（详志见 [`runs-k.md`](../runs-k.md)）。

---

## 二、10 组端到端实测探针台账（`D1–D10`）

| 编号 | 输入类型与账本 | 锚点出处 / 切口设定 | 原方法或单测基线表现 | 满配 `GATES §1` 钢人 / `§3 Q3` 真值上限表现 | 裁决与物理死因 | 脚本 |
|---|---|---|---|---|---|---|
| **D1** | 锚定 · `跨层倒挂 / 性能` | `Senger Oct'26 (arXiv:2610.09851)` / `Tao TWC'26`：多用户上行双色散 + 远近效应 `DAFT-s-AFDMA` vs `DFT-s-OFDMA` | 单遍 LMMSE 局部 `DFT-s-OFDMA` 胜 `DAFT-s-AFDMA`（`3.43 vs 2.79–3.15 bit/sym`） | `Nr=2` 或远近差配 3 轮联合软 `MMSE-PIC` 后 7 种映射全部收敛至 `3.91–3.99 bit/sym`（`<0.3 dB`） | `R3` 联合均衡抹平酉映射差，且 `IDAFT` 折叠令 `OSR=4` 99.9% PAPR 反高 `1.8–3.8 dB` | [`p1_uplink_ma_dd_probe.py`](probes/p1_uplink_ma_dd_probe.py) |
| **D2** | 锚定 · `省开销` | `Wang & Pan Dec'25 (arXiv:2512.02353)`：临界负载 `4×4` 上行双色散 MU-MIMO 短簇共享导频 | `16.4%` 等距 3 簇发生多普勒混叠失锁 | `18.75%` Golomb 4 簇配 `3D-NOMP (-2.86 dB)` / `SBL (-4.74 dB)` 受 6 点簇长边界截断限制 | 转全帧数据辅助半盲即直撞 `PROBLEMS.md §3` 停放项 `r19-g-K3`，按规立停 | [`p2_ul_4x4_mumimo_overhead_headroom.py`](probes/p2_ul_4x4_mumimo_overhead_headroom.py) |
| **D3** | 锚定 · `去先验 / 贴近上界` | `Azimi & Eriksson Oct'26 (arXiv:2610.24243)`：并发嵌入导频 `4×4` 全双工非线性自干扰消除（`AFDM` & `OFDM`） | 逐帧盲估功放时保护窗自由度 `17/33 ≤ 32`，交替 LS 零残差过拟合（`leak/N0 = +4.6..+5.7 dB`） | 允许 `<0.01%` 开销准静态本地功放标定后，32 维线性零空间 `TruePANull` 达 `7 dB FER=0.031 vs Oracle 0.010`（差 `0.45 dB`） | 基站自身发射功放属秒级热漂移准静态特征，硬拔本地标定先验违背 `GATES §2` | [`p3_fd_mimo_simultaneous_ul_probe.py`](probes/p3_fd_mimo_simultaneous_ul_probe.py), [`p3b_bilinear_nullspace_diag.py`](probes/p3b_bilinear_nullspace_diag.py) |
| **D4** | 锚定 · `性能 / 跨层倒挂` | `Studer Nov 9, 2026 (arXiv:2611.12223)` Sec. VII-B Open Problem 1：MIMO-BICM `COIL` 二流外腔去先验 | 8 dB 处闭式外腔精度 $\mathbf{P}_S^\star=\hat{\mathbf{C}}_{L,SS}^{-1}-E_s^{-1}\mathbf{I}_2$ 将 $R_{\text{tree}}$ 从 `6.95/6.69` 提至 `7.63 bit` | `16-QAM R=1/2` 输 `R3 IDD` `0.8 dB`；`64-QAM R=3/4` 高 SNR 区因 $\mathbf{C}^{-1}\propto\mathrm{SNR}\gg E_s^{-1}$，较 `Studer-t085` 净赢仅 `0.25–0.35 dB` | 高阶调制实际工作区外腔修正按 $O(1/\mathrm{SNR})$ 衰减，未跨过 `+0.50 dB` 新性能线 | [`p4_studer26_coil_cavity_probe.py`](probes/p4_studer26_coil_cavity_probe.py), [`p4b_coil_ep_imperfect_csi_check.py`](probes/p4b_coil_ep_imperfect_csi_check.py) |
| **D5** | 锚定 · `跨层倒挂 / 省开销` | `Park & Heath Nov 6, 2026 (arXiv:2611.10195)` Sec. VI 开放问题：O-RAN 7.2x 前传 XL-MIMO 抗中断与干扰压缩 | 10 dB 编码 FER：`SatCap 0.0254`、`DampGEVP 0.0143–0.0996`；流形闭环优化压至 `0.0026` | 自拆台 5 行朴素钢人 `SplitInt-m2`（均匀用户特征向量 $\oplus$ 干扰前 2 主特征向量，同构于 `Griffiths-Jim 1982 GSC`）跑出 `0.0059 / 0.0026 / 0.0007` | 流形优化解与经典 `GSC` 辅助参考通道直和相差 `0.00 dB`，拒把平凡直和包装成卡 | [`p5_oran_xlmimo_fronthaul_probe.py`](probes/p5_oran_xlmimo_fronthaul_probe.py), [`p5b_oran_xlmimo_steelman_teardown.py`](probes/p5b_oran_xlmimo_steelman_teardown.py) |
| **D6** | 锚定 · `省开销 / 贴近上界` | `Zhang, Gong & Quek Oct 14, 2026 (arXiv:2610.19639)`：E 波段 `73.5 GHz` 低轨分布式网关 `4×4` 宽带 LoS-MIMO | 原文 `4/24 (16.7%)` 导频笛卡尔弦插值在等净吞吐 `16/18/22 dB` `FER = 0.730 / 0.613 / 0.507` | `1.56%` 梳状导频逐收发对解缠绕钟偏拟合 + `Telatar` 右奇异酉预编码 + `R3` 压至 `0.205 / 0.182 / 0.140`（零导频真值 `Oracle`: `0.197 / 0.163 / 0.128`） | `Level-1/2` 教科书组合已省 `90.6%` 导频并贴近零导频真值上界 `0.25–0.40 dB` | [`p6_zhang26_leo_los_mimo_probe.py`](probes/p6_zhang26_leo_los_mimo_probe.py) |
| **D7** | 锚定 · `跨层倒挂 / 硬件` | `Sheemar, Querol & Chatzinotas Oct 31, 2026 (arXiv:2611.01164)`：低轨全双工单站 `JCAS` 非白发射失真与低位 ADC | 物理逐链 EVM + 4/5-bit 逐支路量化下，原文白噪假设 `Alg.1` 雷达 SINR 跌至 `-14.74 / -16.36 dB` | 保持原发射波束与模拟对消器不动、仅接收端换 CPI 样本协方差 `SMI-MVDR` 即升至 `-6.74 / -8.52 dB`（追平/反超 `Day-Bliss-Schniter` 联合优化 `-6.56 / -10.03 dB`） | `0.5 m` 近场球面波耦合逾 99% 能量集中于前 4–5 奇异模，接收端 `MVDR` 零通信代价免费置零 | [`p7_sheemar26_fd_leo_isac_probe.py`](probes/p7_sheemar26_fd_leo_isac_probe.py) |
| **D8** | 锚定 · `跨层倒挂 / 性能` | `Jiang & Schotten Nov 19, 2026 (arXiv:2611.25968)` Remark 1：无反馈 `FDD` 无蜂窝多接入点下行编码中断 | 等全网功率遍历和速率 `D=1 (58.96) > D=2 (57.46) > D=3 (56.85 bps/Hz)`；编码 FER `D=1: 0.241 / 0.082 / 0.070` | 配齐等 $K=8$ 导频 `Dammann-Kaiser 2001 CDD` 钢人：`10/20/25 dBm` `FER = 0.264 / 0.074 / 0.063`（`AFDM` `0.115 / 0.108`） | 主次接入点 `8–12 dB` 大尺度路径损耗差与多束旁瓣干扰抵消宏分集，净赢 `<0.4 dB` | [`p8_fdd_multiap_coded_outage_probe.py`](probes/p8_fdd_multiap_coded_outage_probe.py) |
| **D9** | 自由切口 · `检出率 / 贴近上界` | 轨 B：8 天线基站多用户双色散上行双基地 `ISAC`（`12.5%` 导频，`-17 dB` 弱动目标，三波形共跑） | 单遍 `DTS` 硬重构：`4/6/8 dB` 等虚警 `Pd@1e-2 = 0.285 / 0.220 / 0.360`（OFDM） | `Steelman_R3 + ECA` 达 `0.270 / 0.215 / 0.360`（OFDM）、`0.330 / 0.250 / 0.300`（AFDM），紧贴已知载荷 `Genie`（8 dB: `0.385 / 0.320 / 0.305`） | 软译码后低误符率经多块相干 `ECA` 与尺度不变 CFAR 后距真值载荷仅差 `0.5–2.5 pp`（`<8 pp`） | [`p9_freecut_ul_bistatic_dd_isac_probe.py`](probes/p9_freecut_ul_bistatic_dd_isac_probe.py) |
| **D10** | 自由切口 · `性能 / 贴近上界` | 轨 A：双色散 `2×4` MIMO `64-QAM R=1/2` 强维纳相噪 + 分数多普勒（三波形共跑） | 单标量 `CPE` 在 `20–22 dB` 卡于 `20.0%–23.3%` 误帧地板（且 `0.05 s` 奇异值自检排除了移位 ZC 切片秩亏假象） | 酉正交含前缀双簇 `Chu` 导频（`cond=1.0000`）+ 7 阶 `DCT-MAP` 相噪跟踪 + 3 轮 `R3` 数据辅助重估：`16–22 dB FER = 0.0021 / 0.0000` vs `Oracle 0.0021 / 0.0000` | 满配 `DCT-MAP + R3` 钢人已贴近逐样点已知真信道+真相噪上界 `0.00–0.35 dB`（`<0.50 dB`） | [`p10_freecut_mmwave_dd_mimo_pn_probe.py`](probes/p10_freecut_mmwave_dd_mimo_pn_probe.py) |

---

## 三、亚秒级与代数去行话先例排雷要点（`29` 项精选）
除上述 10 组重型编码探针外，本轮在精读 2025–2026 年末预印本时先做亚秒级复算与跨领域去行话查新，拦截多起极易误判为“A 档新卡”的假突破：
- **分布式无蜂窝 `LP-MMSE / Team-MMSE` 相对 `Local-MVDR` 的 `+2.01 dB` 倒挂**（锚定 `Wang, Zhang & Björnson, IEEE TSP 2025`）：亚秒级样本外复算证实去掉本地求逆中的自身项 $l=k$ 可消除 Sherman-Morrison 强接入点自压制并净赢 `LP-MMSE` `+2.01 dB`、赢 `DG-OBE` `+3.41 dB`；但剥掉无蜂窝术语后该算子即经典分布式干扰抑制合并（`Winters 1984`、`Li, Studer & Cavallaro J-STSP 2017`），属 `Level 1/2` 1 下标改动，主动放弃建卡。
- **宽带低轨 3D 彩虹波束 `JPTA` 折返增益崩塌**（锚定 `Park, Shin & Poor, IEEE TWC 2026`）：复现 `Mapping II` 平均损失 `6.79 dB`，但双 TTD 环面扫描已被 `Luo, Gao & Poor TWC 2024 (YOLO)` 覆盖、直接一阶优化已被 `Yildiz & Erkip 2024` 覆盖，且触 `FUNNEL.md:11/29` 静态阵列排程禁区。
- **其余 12 月初与 11 月底新预印本**：`Li & Yuan (Dec 2, 2026, arXiv:2612.03412)` 证明混合星座下 OFDM 测距旁瓣最大相对损失 `<3.48% (<0.15 dB)`；`Tasin & Arafat (Nov 26, 2026, arXiv:2611.35616)` 自证每帧嵌入导频下功放 Bussgang 增益失配消失；`Tancovici & Rangan (Nov 4, 2026)` 撞已封存项 `P-m-15b-02`；`Rajamäki & Pal (Nov 24, 2026)` 撞纯稀疏阵几何边界。

---

## 四、GATES §6 健康读数汇总
- **进卡数**：锚定论文 **`0` 张**，自由切口 **`0` 张**（合计 `0` 张）。
- **死因分布**：`10` 组实测探针中，`80%`（`8/10`）死于配齐 `GATES §1` 单模块经典钢人 + `R1/R3` 后净余量 `< A` 档门（`0.00–0.40 dB` 或 `0.5–2.5 pp`），`10%`（`D3`）死于准静态硬件标定真实性自审，`10%`（`D2`）避让 `PROBLEMS.md §3` 停放边界；`29` 项预筛中 `55%` 死于去行话跨领域先例（`Level 1/2`）。
- **死前耗时**：预筛平均 `5 分钟/项`（本机亚秒级 `<0.7 s`）；`deinlab` 实测探针平均 `24 分钟/组`（远端合计 `~1.1 CPU 核时`，临时目录与会话已清空归零）。
- **A / S 通过数**：**`0` / `0`**。

---

## 五、规则别扭处

1. **最新预印本“漏经典钢人造成的假痛点”与 `GATES §1 + §2` 形成两头夹击，消耗大量拆台时间**：
   `FUNNEL.md` 要求约八成从最新论文自述局限或原图痛点出发并先复现正常点；但本轮实测多篇 2026 年 10–11 月名校/顶刊预印本（如 `Park & Heath Nov'26` O-RAN 前传开放问题、`Zhang, Gong & Quek Oct'26` 低轨宽带 LoS-MIMO、`Sheemar Oct'26` 低轨全双工 JCAS）发现，原文高达 `3–14 dB` 的性能缺口全部源于作者自身漏掉了 1982–2012 年的教科书单模块基线（`Griffiths-Jim GSC` 辅助参考通道、接收端 `SMI-MVDR`、`Telatar` 右奇异预编码 + 极坐标解缠绕钟偏拟合）。按 `GATES §1` 把该经典模块补进评测台后，经典钢人直接大赢原论文 `2–8 dB` 并贴到真值上界 `0.0–0.4 dB` 内——既不能拿经典钢人本身立卡（触 `GATES §2` `Level 1/2` 红线），又把新方法的剩余空间挤成零。建议后续选锚点时增加一条前置快筛：**若原论文连同领域的标准教科书基线（`MVDR/IRC`、`SVD`、`NOMP`、`R3 PIC`）都没跑过，直接先用 10 行钢人验真值上界余量，不必先花精力精对原论文残缺基线的正常点**。

2. **`性能（SNR）` 降至 `+0.50 dB` 后，与 `跨层倒挂（≥0.8 dB）`、`去先验 / 贴近上界（对手亏 ≥1.0 dB）` 出现同机制不同标签的门槛倒挂**：
   本轮把 `性能` A 档下调到 `+0.50 / +0.25 dB` 后，若某个闭环设计或先验消除方法在编码 `FER` 上净赢配满钢人 `+0.55–0.70 dB`，挂在它物理本质对应的 `跨层倒挂`（要求 `≥0.8 dB`）或 `贴近上界 / 去先验`（要求对手距上界 `≥1.0 dB`）账本上会直接判死，而改挂通用 `性能` 账本却能过 A 档；同时 `FUNNEL.md` 第 54 行规定账本在建卡时写死、事后换账本计入唯一一次收窄。物理机制更讲究的专项账本反而比通用 `性能` 账本严出 `60%–100%`，建卡定账本时容易产生“避开机制账本、全往性能账本塞”的扭曲激励。

3. **多 runner 并行按账本切分领地时，跨账本副产物缺少轻量转交出口**：
   本轮多次在排查 `跨层倒挂 / 性能` 锚点（如 `Björnson Nov'26 DISC`、`Zhu Mar'25 BlockRZF`）时确认：全维矩阵求逆在通信误码率上已触及信息上界（`性能` 账本无戏），其真正的痛点完全落在 $O(M^3)$ 或 $O(K^3 N^3)$ 的在线算力瓶颈（属 runner `g` 的 `传统算力` 主账本）。由于各 worktree 轮中严格隔离且结束前才各自提交，runner `k` 排雷得出的算力切口本轮无法即时递交给 `g`，只能留在日志里等下一轮人工合流。
