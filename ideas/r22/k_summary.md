# 第 22 轮小结（runner `k` · Gemini 4 Carbon high）

- **工作树与分支**：`afdm-funnel-k`（`runner-k`），主账本为 **`跨层倒挂`、`去先验`、`省开销`**（兼顾未分配的 `紧界与分界`）。
- **时间与资源**：`2026-12-04 22:48 +0800` 至 `2026-12-05 05:25 +0800`（逾 `6.6` 小时连续深筛与实测），远程 `deinlab` 消耗 **`0.00` CPU 核时 / `0` GPU 分钟**（无草稿通过 `GATES §3` 四问，严守无卡不上大跑红线）。
- **核心产出与健康读数**：
  - **新建存活卡**：**`0` 张**（`A` 通过 `0` 张，`S` 通过 `0` 张；锚定论文进卡 `0` 张，自由切口进卡 `0` 张）。
  - **深度探针与解析排雷**：完成 **`4` 次跨层/跨轨强制转向**，落盘 **`10` 组多工况数值探针（`D1–D10`，共 `19` 份可复现脚本于 [`probes/`](probes/)，均记入 [`../dropped.md`](../dropped.md)）** + **`27` 项定量自由度/先例解析排雷**（全文审读 `70+` 篇 2024–2026 论文，完整记录于 [`../runs-k.md`](../runs-k.md)）。

---

## 一、十组实测探针（D1–D10）汇总

| 编号 | 输入类型与账本 | 切口与锚点 | 实测关键读数 | 死因归类 | 脚本路径 |
|---|---|---|---|---|---|
| **D1** | 自由切口 · `去先验` | 单帧双色散簇信道去除统计 PDP 与多普勒谱先验 | `StatPDP_LMMSE = -9.91 dB` vs 无先验 `OnGridSBL = -9.76 dB`、`KronSBL = -9.81 dB`（仅差 `0.10–0.15 dB`；初见 `1.4 dB` 系误喂当帧瞬时连续时延真值） | 钢人追平（`<1.0 dB`） | [`probes/p1b_kronecker_check.py`](probes/p1b_kronecker_check.py) |
| **D2** | 锚定论文 · `跨层倒挂` | 多低轨星下行异步到达下空时重发预编码倒挂（`Yun Nov'26 arXiv:2611.10482`） | 星历预补偿后星间时延差中位数 `21.8 µs` 令同步空时方案从 `9.28` 跌至 `2.59 bit/s/Hz`，但异步干扰退化为非负模平方和，纯空域 `L=1 (13.45)` 碾压异步空时 `SplitL3 (4.75)` | 物理机制反噬（速率税无零陷收益） | [`probes/p2_yun26_async_st_inversion.py`](probes/p2_yun26_async_st_inversion.py) |
| **D3** | 锚定论文 · `省开销` | 无保护带交织导频 AFDM 省开销（`Yuan Nov'26 arXiv:2611.14877`） | 18 dB 16-QAM 下全保护带 DAFT 导频（`50%` 开销）仅 `2.00 bit/s/Hz`，但经典周期时域双侧保护簇 `Kannu-Schniter TDKD`（`N=512` 仅 `10.5%` 开销）单遍即达 `-20.3 dB` NMSE 与 `2.62 bit/s/Hz` | 教科书钢人已解 | [`probes/p3b_yuan26_honest_steelman.py`](probes/p3b_yuan26_honest_steelman.py) |
| **D4** | 自由切口 · `去先验` | 4Rx 无协调同频双色散多径干扰盲 Weyl 子空间白化（$P_2=5>N_r$） | 第 0 轮即达 `GMI = 3.204 bit/sym`（逼近已知干扰信道上界 `3.225`，远胜空域/频域 PRB IRC `1.740`），但复核发现落入 `PROBLEMS.md §3` 已关线索 `P-m-15b-02` | 撞已封存旧线索（建卡前主动撤回） | [`probes/p4g_4rx_blind_weyl.py`](probes/p4g_4rx_blind_weyl.py) |
| **D5** | 锚定论文 · `跨层倒挂` | 临界负载下行 MU-MIMO 支撑受限非交换 Weyl 伴随零陷预编码（`Rang Liu Jul'26 arXiv:2607.05119`） | 高斯和速率虽胜整块 RZF（`8.36 vs 7.70 bit/s/Hz`），但等净吞吐 16-QAM QC-LDPC 实测中，仅需 2 个标量导频格的 `BlockRZF`（`arXiv:2503.10525`）在 `8–14 dB` 达 `FER 0.75/0.50/0.30/0.15`，比理想 CSIR 块对角化 `DenseBD_True`（`0.85/0.75/0.55/0.30`）还优约 `2.0 dB` | 编码闭环被已发表对手反超 | [`probes/p5_weyl_mumimo_closedloop_probe.py`](probes/p5_weyl_mumimo_closedloop_probe.py) |
| **D6** | 锚定论文 · `省开销` | 上行双色散 MU-MIMO 压缩共享导频（`Wang & Pan IEEE TSP 2026`） | 原文 CSEP 需 $K M_p$ 正交导频格；但在总开销仅 `17.2%`（`44/256`）的随机 QPSK 共享导频窗上，教科书多用户联合 `3D-NOMP`（`N_bs=16`）在 15 dB 已达 `-18.64 dB` NMSE | 教科书钢人已解（`Level 1`） | [`probes/p6_wang_pan26_shared_nomp.py`](probes/p6_wang_pan26_shared_nomp.py) |
| **D7** | 锚定论文 · `跨层倒挂` | 音调注入降峰均比 AFDM 在功放与多径下排序倒挂（`Zheng Apr'26 arXiv:2604.18060`） | 64-QAM `IBO=4.5 dB`：AWGN 下零功率膨胀的接收端 2 轮削波抵消 `RxIC_NoTI`（`SER 0.0002/0.0000`）反超白送格点真值 `CRTI_OracleB`（`0.0021/0.0001`）；4 径双色散下 `OracleB` 相对 `RxIC_NoTI` 余量 `<0.6 dB` | 不过 `GATES §3 Q3` 真值上限门 | [`probes/p7_zheng26_ti_multipath_steelman.py`](probes/p7_zheng26_ti_multipath_steelman.py) |
| **D8** | 锚定论文 · `跨层倒挂` | DAFT 展宽上行残余啁啾率在 Rapp 功放与 R3 迭代下的凹凸性翻转（`Senger Oct'26 arXiv:2610.09851`） | 补齐 `IBO=3.5 dB` Rapp 功放与 2 轮软反馈 `MMSE-PIC` 后，受有限星座互信息饱和制约，$\beta\in\{0,1/3,1/16,\pi\bmod 1\}$ 的 `GMI_R3` 全程相差仅 `0.02–0.042 bit/sym`（`~0.3 dB`），且属静态一维标量 | 摆幅不足且属离线一维扫参 | [`probes/p8_senger26_dafts_closedloop.py`](probes/p8_senger26_dafts_closedloop.py) |
| **D9** | 锚定论文 · `跨层倒挂` | 上行有限探测误差下 `BlockRZF` 非稀疏 IIR 涂抹与保稀疏下行 DMRS 倒挂（`Zhu Mar'25 arXiv:2503.10525`） | 在 `UL_NMSE = -8.0 dB` 恶劣探测误差下，R1 调优标量导频 `BlockRZF` 仍达 `2.069 bit/s/Hz/user`，胜过 `SpatialRZF+DMRS (1.628)` 与 `BD+DMRS (1.079)`，且扣除 `15.6%` DMRS 预对数税后与白送稠密级联真值的 `BlockRZF`（`0.844×2.463=2.079`）持平 | 钢人追平（预对数导频税抵消均衡收益） | [`probes/p9_imperfect_ul_csit_blockrzf.py`](probes/p9_imperfect_ul_csit_blockrzf.py) |
| **D10** | 自由切口 · `去先验` | 双色散 AFDM 部分频带同频干扰去除频谱掩码先验 | 未设门限的周期图白化虽亏 `~3.5 dB`，但补齐已知信道信号功率扣除、R1 调优卡方离群门限（`1.60·P_sig + 2.5·σ_w²`）与 QC-LDPC `R3` 软反馈后，`BlindPSD_R3` 在 `SIR=-6 dB` 悬崖区追至 `GivenPrior_R3` 的 `0.4–0.5 dB` 内（`FER 0.08 vs 0.04`） | 钢人追平（`<1.0 dB`） | [`probes/p10_pbi_priorfree_r3_check.py`](probes/p10_pbi_priorfree_r3_check.py) |

---

## 二、本轮提炼的三条实证物理边界（供主线与后续轮次直接复用）

1. **欠扩展单帧导频省开销与参数化去先验的双重经典封顶（`D1, D3, D6`）**：当 $2\nu_{\max}\tau_{\max} \ll 1$ 时，满足多普勒奈奎斯特采样数 $2\alpha_{\max}+1$ 的时域周期双侧保护簇（`Kannu-Schniter TDKD`）在 $N=512$ 仅占 `~10.5%` 开销即可线性解耦双分数多径；多用户上行 MIMO（$N_{\mathrm{BS}}=16$）在 `~17%` 共享随机导频窗上靠联合 `3D-NOMP` 直接恢复到 `-18.6 dB` NMSE。凡未正面击败 `TDKD` 与连续 `NOMP/SBL` 的“减 DAFT 保护带 / 正交多用户导频”论文，在 `GATES §1` 下均无净余量。
2. **下行双色散编码传输中 `BlockRZF` 预均衡的强统治力（`D5, D9`）**：固定 QAM 均匀比特加载的互信息是子信道 SINR 的严格凹函数，使发射端把各子信道拉平为等信噪比 AWGN 的 `BlockRZF`（`arXiv:2503.10525`）在编码 FER 上反超不预均衡的理想 CSIR 空时块对角化约 `2.0 dB`；即便上行信道估计劣化至 `NMSE = -8 dB`，残余非稀疏 IIR 自干扰带来的损失仍恰好等于加装 `~15%` 下行 DMRS 的预对数速率惩罚（`2.069 vs 2.079 bit/s/Hz/user`）。`BlockRZF` 的真正短板只在 $O(K^3 N^3)$ 求逆算力（归 `传统算力` 账本），不在 `跨层倒挂` 或 `省开销` 账本。
3. **`R1` 离群门限 + `R3` 编码软反馈对非对称失配的快速吸收（`D1, D7, D8, D10`）**：只要第 0 轮没有陷入全流对称锁死（如等功率对称 MAC 在和谱效 $> K\log_2(K/(K-1)) \approx 1.44\text{ bit/s/Hz}$ 时的硬门限），`R1` 基础假设检验门限配 `R3` 软译码回送几乎总能把未知二阶噪声谱、轻度功放削波和脉冲成形远端拖尾吸收到 `0.15–0.50 dB` 以内。

---

## 三、20 篇 2025–2026 目标领域论文过 `GATES v3` 重放校准（按 `SKILL.md` 停轮前校准要求）

为区分“搜索不足”与“局部战场被现有钢人封顶”，对本轮全文核查过的 20 篇 2025–2026 顶刊与高相关预印本按 `GATES v3 / FUNNEL v3` 逐篇重放：

| # | 论文（年份 / 出处） | 对应账本 | 重放 `GATES v3` 死点 |
|---|---|---|---|
| 1 | `Wang, Pan & Wang, IEEE TSP 2026`（上行 MU-MIMO CSEP 导频） | `省开销` | 死于 `§1` 教科书钢人：共享 `17%` 随机导频 + 联合 `3D-NOMP` 已达 `-18.6 dB`（`D6`） |
| 2 | `Wang, Pan & Wang, IEEE JSAC Nov 2026`（双分数 TT-SVD 13 导频符号） | `省开销` | 死于 `§1` 教科书钢人：$|\nu T_{\mathrm{sym}}|=0.28<0.5$ 下双前导/3 簇 `TDKD` 直接解耦 |
| 3 | `Yuan, Guo, Z. Liu & P. Xiao, Nov 2026 arXiv:2611.14877`（无保护带交织导频） | `省开销` | 死于 `§1` 教科书钢人：`N=512` 下 3 簇 `TDKD` 仅 `10.5%` 开销达 `-20.3 dB`（`D3`） |
| 4 | `Q. Luo et al., Oct 2026 arXiv:2610.41997`（双分数双导频 2D-GA-SBL） | `省开销/性能` | 死于 `§1/§3`：FIM 实测单导频 $2Nc_1=5$ 与双导频 CRLB 完全一致（`0.394 vs 0.392`） |
| 5 | `Hanning Wang, Chen & Farhang, May 2026 arXiv:2605.04716`（多用户 OTFS MU-PCP） | `省开销` | 死于 `§1`：`50%` 导频开销下稀疏多径已被共享导频 `NOMP` 覆盖 |
| 6 | `Rang Liu, Swindlehurst & Schober, Jul 2026 arXiv:2607.05119`（逐格 WMMSE 预编码） | `跨层倒挂/性能` | 死于 `§1` 已发表对手：编码 QAM 下输给 `Zhu Mar'25 BlockRZF` 逾 `3 dB`（`D5`） |
| 7 | `Tang, Fei, Wei & Masouros, IEEE TWC 2026` & `Sep 2026 arXiv:2609.09644`（AFDM SLP） | `跨层倒挂/性能` | 死于 `FUNNEL` 搬运/先例：编码软解调 SLP 已被 `Law & Masouros TCOM'18` 占据 |
| 8 | `Yun, Cho & Choi, Nov 2026 arXiv:2611.10482`（多低轨星下行空时码） | `跨层倒挂` | 死于物理异步：星间 `21.8 µs` 时延差下重发白付 `1/3` 速率税输给单星/纯空域（`D2`） |
| 9 | `Zheng, Ang Li, Yi Ma & Tafazolli, Apr 2026 arXiv:2604.18060`（AFDM 音调注入） | `硬件/跨层倒挂` | 死于 `§1/§3 Q3`：单径输 `Kim-Stüber 1998` 接收端削波抵消，4 径 `OracleB` 余量 `<0.6 dB`（`D7`） |
| 10 | `Senger, Rou & de Abreu, Oct 2026 arXiv:2610.09851` & `Tao IEEE TWC 2026`（DAFT-s 残余啁啾） | `跨层倒挂` | 死于 `§4` 尺寸与 `FUNNEL` 静态一维旋钮：`R3` 软反馈下 GMI 差距仅 `0.3 dB`（`D8`） |
| 11 | `Abela & Arslan, IEEE TCOM 2026`（无 SIC 双域 AFDM-OFDM RSMA） | `跨层倒挂` | 死于 `§1 R3`：两酉基全带互扰，装上标准 `SIC` 即大幅反超“无 SIC”设计 |
| 12 | `Kong, Z. Liu, Tang & Zeng, Nov 2026 arXiv:2611.06063`（异构 $c_1$ 下行 AFDMA） | `省开销` | 死于同开销对照：与统一最大 $c_1$ 导频开销和 BER 完全一致，仅差均衡带宽（算力账） |
| 13 | `Dai, Q. Luo, S. Li & P. Xiao, IEEE TWC 2026`（`AFDM-FTN`） | `省开销` | 死于 `§5` 等净吞吐红线：原图未将正交 AFDM 升码率对齐净谱效，且双侧保护带反增 |
| 14 | `Cui, Sui, T. Mao & Z. Wang, Sep 2026 arXiv:2606.04698v2`（$c_2$ 微扰 PAPR-WISL） | `硬件/通感` | 死于 `FUNNEL` 搬运红线：$|\Lambda_{c_1}|=1$ 使包络与 OFDM 完全同构，且 64-QAM 安全角塌缩至 $7.7^\circ$ |
| 15 | `Cui, T. Mao & Masouros, IEEE JSAC Nov 2026`（DAFT-s-AFDM ISAC PCS） | `通感/跨层` | 死于 `§1` 感知钢人：单站已知波形下强杂波随机旁瓣被 `Colone 2009 ECA` 正交投影直接消零 |
| 16 | `Novero, Mohammed & Calderbank, Oct 2026 arXiv:2610.39110`（过扩展双基 Zak 感知） | `检出率/省开销` | 死于 `FUNNEL` 硬边界：纯雷达无通信指标；单链路通信侧直撞 `STATE.md` SP-AFDM 主线 |
| 17 | `Mirri, Paolini, Narayanan & Calderbank, Jul 2025 arXiv:2507.22013`（Zak-OTFS CRA） | `省开销/跨层` | 死于 `BOARD:122` 品味边界：单天线免授权随机接入已被明确判离主场远 |
| 18 | `Barati, Mohammed, Hadani & Andrews, Jun 2026 arXiv:2606.26420`（MIMO Zak-OTFS） | `跨层/省开销` | 死于 `§1` 零阶校准：高 PDR 退化仅因检测前未减已估导频响应 $\hat{\mathbf{H}}\mathbf{x}_p$ |
| 19 | `Cheng, Lv & Peng, Aug 2026 arXiv:2608.03293`（低轨星多普勒伸缩补偿） | `去先验/硬件` | 死于 `FUNNEL` 第 7 行：星历预补偿后残余 $\Delta\alpha BT = 0.033 \ll 1$ |
| 20 | `Lyu & Shi, Jun 2026 arXiv:2606.05084`（AFDM 雷达闭式 FIM 时延界随 $c_1^2$ 改善） | `紧界与分界` | 死于 `SKILL.md` 带限锁：固定采样率 $f_s=B$ 下 $\mathbf{A}$ 酉等价，平均时延 FIM 与 $c_1$ 无关 |

**校准结论**：`0 / 20` 存活（`12` 篇死于补单篇经典教科书钢人，`5` 篇死于范围/品味边界，`3` 篇死于 `R1+R3` 与等净吞吐对齐后余量不足）。这证实 `去先验 / 省开销 / 跨层倒挂` 在**欠扩展高斯线性估计与单向预编码**子区域已被 `NOMP + TDKD + BlockRZF + R3` 封顶；后续若继续在这三行找 A 档题，应聚焦**非高斯/离散协议接口死锁（如多跳/分布式相位失步、严苛带外谱掩模与非线性功放耦合下的多天线通感）**，避开常规单帧导频与线性预编码锚点。

---

## 四、规则别扭处

1. **“八成锚定最新论文复现痛点”与“补齐单篇经典教科书钢人”之间存在高频空转摩擦**：`FUNNEL.md` 要求约八成从近期论文自述局限切入并先复现原图正常点与痛点，同时 `GATES.md §1` 要求补上教科书钢人。本轮实测发现，2025–2026 年大量双色散顶刊与预印本（如 `Wang & Pan TSP'26`、`Yuan Nov'26`、`Zheng Apr'26`、`Barati & Andrews Jun'26`）的发表增益本身就建立在**漏比 1998–2016 年经典教科书方法**（`Kannu-Schniter TDKD`、`3D-NOMP`、`Kim-Stüber` 接收端削波抵消、减导频零阶校准）之上。结果每拿到一篇这类锚点，原图正常点和痛点都能复现对上（按规则不能算“锚点不可用”），但只要装上那条被原作者漏掉的经典基线，余量立刻归零——runner 实际上花了大量时间替已发表论文补做审稿人漏掉的基线核查。建议允许在读锚点正文时先做“原作者是否已比过 `NOMP / TDKD / RZF / SIC`”的零代码资格预筛：若原文连对应教科书标配都没比，直接记为低质量锚点跳过，不必先复现原图。
2. **文献目标函数（高斯容量 $\log\det$ / 未编码 BER）与闭环裁决口径（固定星座编码 FER）的天然错位**：下行预编码与多址文献几乎全按高斯和速率 $\log\det$ 或未编码高 SNR 误码率设计，而 `FUNNEL.md` 第 32 行要求闭环类用编码 FER 裁决。在固定 QAM 均匀比特加载下，凹互信息的 Jensen 效应使整块 MMSE 预均衡（`BlockRZF`）在编码 FER 上天然反超高斯容量更优的子空间块对角化约 `2.0 dB`（`D5`），而在高信噪比饱和区又把未编码 BER 的 `4.4 dB` 差距压平到 `0.3 dB`（`D8`）。建议在 `FUNNEL.md` 第 32 行明确规定：凡最终按编码 FER 裁决的账本，第 1 个 30 秒探针就必须测固定星座 GMI 或短码 FER，严禁先按文献的 $\log\det$ 或未编码 BER 筛候选。
3. **`跨层倒挂` 行的双门槛叠加偏严且缺少通往 S 档的可操作路径**：`GATES.md §4` 对 `跨层倒挂` 要求同时跨过两道配对 CI 下界门（单测最优部件进闭环亏 `≥0.5 dB` **且** 闭环方案胜单测最优组合 `≥0.8 dB`），统计功效和幅度要求实质高于 `性能` 行的单门槛（`+0.75 / +0.50 dB`）；与此同时其 S 列标为“未设，只经原理项进 S”，而编码 LDPC 悬崖区的端到端 FER 极难写出误差 `≤0.5 dB` 的零拟合闭式公式，导致这行“A 档比性能行更难进、S 档又几乎无路可进”，与 `FUNNEL.md` 第 15 行将 `跨层倒挂` 排在高优先级正向锚点的定位略显别扭。
4. **已封存旧线索的禁区范围宜在表格首列写明物理不变量边界**：`PROBLEMS.md §3` 中 `P-m-15b-02` 首列与战区栏写“双天线盲双色散强干扰消除”，直觉上容易认为超定多天线（如 `4Rx, P_2=5>N_r`）去干扰先验属于不同自由度体制；直到探针 `D4` 跑出强结果后回查行末细字，才确认整个“期望单导频、干扰零导频”盲同频双色散消除分支已被整体关闭。建议封存表首列直接写明不可重开的物理边界（例如标明“任意天线数下干扰零导频同频盲消除”），减少后续 runner 在相邻参数区重复深探。
