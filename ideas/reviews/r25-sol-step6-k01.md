**第 25 轮 Step 6 判定：`(3) PARK`。** `I-20261206-k01` 在理想模型里确实压低了量化前杂波，但现有结果没有证明，在**相同通信误帧率、独立校准的相同虚警率、实际可取得的杂波信道信息**下，还剩多少检出率收益。查新发现，低分辨率波束消零、抗自干扰码本、宽带一比特预编码和分组最近邻搜索都已有先例。本次检索未找到把两表碰撞搜索用于这一逐拍一比特发射场景的完整先例。当前最有价值的待查缺口，是**计入多径泄漏、前端校准和码本刷新后，离散搜索还能保住多少同误帧率的检出率优势**。现阶段先停放原卡。 [候选卡](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261206-k01.md) · [判定门槛](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:6)

## 1. 白话与去壳

每根发射天线每拍有四种输出，是同相和正交分量各取一个正负号。算法把天线一分为二，分别列出每半边能在雷达接收端产生的杂波向量，再找两个加起来接近零的组合。剩下的是一本低杂波发射码本。随后逐拍换码字，每次把该拍对后续多个通信样点的影响一起算进去，尽量让用户收到可译码的数据。

像两组人各拿一摞有正有负的账单，先找两张加起来接近零的，再从这些配对里挑能满足交付要求的组合。这里的“零陪集”是按残余大小截取得到的码本，代码没有定义陪集所需的群与等价关系。“隧穿”是一次更换整组天线符号的坐标下降。把误差写到时域用的是标准的能量守恒等式，两种波形都能用。24 天线版是四张列表上的分层最近邻剪枝，前两次合并各自偏好小残差，可能剪掉本来能在最后一级互相抵消的组合。它没有继承 Wagner 原算法的复杂度或成功率保证。 [码本与逐拍更新实现](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:153) · [Wagner 原文 §2–3](https://people.eecs.berkeley.edu/~daw/papers/genbday.html)

## 2. 跨域查新与同批卡查重

按算子检索了 `finite-alphabet least squares + LLL/Babai/sphere decoding`、`partial vector sums + meet-in-the-middle/Wagner/k-d tree`、`quantized phase + pre-ADC null`、`wideband SI codebook`、`partial transmit sequences/PAPR/sidelobes` 和 `1-bit DAC + out-of-band precoding`。最接近的先例如下。

| 先例 | 已覆盖的结构，以及本卡剩下的差异 |
|---|---|
| Hernangómez et al., **CISSIR**, IEEE TWC 2026 | §II-B 式 (7)、§IV、§V 已把**宽带自干扰码本、量化前动态范围、通信损失和多径**放在同一设计里。其码字是模拟波束，基带仍有独立自由度。本卡的差异是逐样点选择一比特数字发射向量。 [原文](https://arxiv.org/html/2502.10371v3) |
| López-Valcarce & Martínez-Cotelo, IEEE TWC 2022；Liu et al., IEEE SPL 2024 | 已用有限相位控制在量化前压自干扰。后者 §III、算法 1 直接约束每根接收天线的输入功率，使用半正定松弛和候选恢复。这是低分辨率消零的直接近邻，发射变量是模拟相移器。 [TWC 原文记录](https://gpsc.uvigo.es/publications/full-duplex-mmwave-mimo-with-finite-resolution-phase-shifters/) · [SPL 原文](https://arxiv.org/html/2401.13914) |
| Sun et al., IEEE TCOM 2026；Wang et al., IEEE TVT 2026；Deng et al., IEEE TSP 2022 | Sun 已把双端一比特、通信符号约束、发射波形与杂波抑制联合优化，是卡面漏掉的首要同硬件对手。我核到了作者记录与公开摘要，其完整高动态适用范围仍需正文核实。Wang 用逐符号整数优化且以脉冲分时避开直漏。Deng 在低输入干扰近似下联合设计雷达码字与接收滤波。 [Sun 作者记录](https://rangliu0706.github.io/publications/) · [Sun 论文](https://doi.org/10.1109/TCOMM.2026.3663304) · [Wang §II–IV](https://arxiv.org/html/2405.15553v3) · [Deng §II–IV](https://arxiv.org/pdf/2110.10960) |
| Jacobsson et al., **SQUID-OFDM**；Nedelcu et al., **MAGIQ**；Chen & Huang, TVT 2019 | 已覆盖宽带恒包络有限字母最小二乘、直接离散贪心，以及格基约简配 Babai 最近平面和候选列表。球形搜索可在小尺寸上校验有限字母最优值。这些工作给出了通信侧求解的直接钢人。 [SQUID-OFDM](https://arxiv.org/pdf/1710.06825) · [MAGIQ](https://arxiv.org/pdf/1712.08735) · [Chen & Huang](https://doi.org/10.1109/TVT.2019.2915202) |
| Horowitz–Sahni 1974；Wagner 2002；Babenko–Lempitsky 2014 | 折半匹配部分和、分层合并候选表、从多本码书选向量使其和接近目标，都已有通用先例。Randolph–Węgrzycki 的相关结果是整数精确平衡，正式发表在 **STOC 2026**，也没有给出本卡的复数残余标度保证。 [折半搜索](https://doi.org/10.1145/321812.321823) · [广义生日搜索](https://people.eecs.berkeley.edu/~daw/papers/genbday.html) · [加性向量量化 §3](https://openaccess.thecvf.com/content_cvpr_2014/papers/Babenko_Additive_Quantization_for_2014_CVPR_paper.pdf) · [STOC 2026](https://doi.org/10.1145/3798129.3800841) |
| Müller–Huber 1997；Jacobsson et al. 2017；Yu et al. 2022 | 前者联合选取部分发射序列的相位以压峰均比。带外辐射工作已研究一比特发射的频带约束与滤波。Yu 已在一比特雷达通信联合发射里运行离散粒子群加模拟退火。它们分别占据了波形分组、带外控制和越出局部邻域的基线位置。 [部分发射序列](https://doi.org/10.1049/el:19970266) · [一比特带外辐射](https://arxiv.org/abs/1712.01249) · [Yu et al.](https://doi.org/10.1109/JSAC.2022.3196089) |

**检索结论。** 未检出用折半搜索、广义生日树或分组最近邻碰撞筛，在逐样点低比特数模转换约束下消除杂波、自干扰或带外子空间的完整先例。最近的是 **CISSIR** 的通感码本与量化前动态范围、**Sun et al.** 的双端一比特杂波感知设计、以及 **Liu et al.** 的每接收天线有限相位消零。可争取的贡献暂按 **Level 2** 看待，落点是逐拍离散码字搜索能否交出更好的系统性能，而“先压自干扰，再让低位接收机工作”的设计思路已有明确先例。

**同批卡无重复。** `g01` 处理一比特接收下的感知信息矩阵求逆，`g10` 处理一比特宽带发射的多目标优化与计算量，和本卡共享时域能量等价及离散更新的背景。`h01` 是未知外部干扰的低比特接收，`h02` 是强干扰辅助本振追踪，`h03/h04` 是本振分组与接收自由度。`m01` 是被动双站从空口重建未知发射参考，其等误帧率和校准误差导致停题的经历直接适用于本卡的证据审查。 [同批卡目录](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/cards) · [m01 结案记录](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261205-m01.md:61)

## 3. 内在重要性与 R2 公开痛点

1. **谁卡住了。** 公开证据支持单站连续收发的动态范围问题。Baquero Barneto 等在单站正交频分复用（OFDM）雷达上实测约 **25 dB** 被动隔离，加入射频对消后约 **75 dB**。Keskin 等在独立的 **28 GHz** 单站 OFDM 实验里看到零距直漏峰和 **6.25 m** 的白板回波。Everett 等的同套被动隔离设计在低反射环境达 **72–74 dB**，在反射室约 **45–46 dB**。这些实验支持痛点的存在。卡面所需的联合工况仍待建立，即隔离后的**逐接收链路**残余为 `+35–40 dB`、跨带宽低秩而且稳定、前端没有压缩，同时仅用一至二比特接收。 [Baquero Barneto §V](https://arxiv.org/abs/1908.03418) · [Keskin Fig. 11](https://research.chalmers.se/publication/548391/file/548391_Fulltext.pdf#page=16) · [Everett Fig. 3](https://arxiv.org/pdf/1302.2185)
2. **最简单替代法的代价。** 被动隔离和一维波束微调有时已够用，实测毫米波波束选择在部分条件下能把自干扰压到噪底附近。短距回波与发射重叠时，接收消隐会丢掉这段回波。留出发射静默窗可解决部分场景，代价要按有效吞吐、最小可测距离和感知占空比实算。一个量级核对是，若总发射功率 `+20 dBm`、输入噪底 `−94 dBm`，则 **74–79 dB** 的总隔离正对应 `+40–35 dB` 残余。这个预算说明数值可实现，尚未说明卡面的低秩或持续时间。 [Roberts et al. 实测](https://arxiv.org/abs/2307.10523) · [Bomfin & Chafii 的静默窗方案](https://arxiv.org/abs/2402.00182)
3. **什么值得做成论文。** 若在有依据的残余区间内，同能量、同净吞吐、同误帧率和同虚警率下，逐拍离散发射能持续跨过检出率 A 档，并给出**何时应选一比特接收加数字发射消零，何时应改用射频对消或更高位数**的可验证边界，这个问题有强 IEEE TSP/TWC 价值。当前代码证明了便宜筛选在特定模型中能找到低杂波码字，尚缺能改变硬件选择的分界。

可用「白话」把这个选型问题压成一张链路图。

## 4. 探针审计

**观测。** 从两份结果文件重新汇总：

| 探针 | 已执行结果 |
|---|---|
| `p8`，平坦通信信道，每点 150 帧 | 按脚本自己的宽松误帧率筛法，一比特接收的六点赢 **22.7–32.0 个百分点**。二比特接收另有六点，只赢 **0–13.3 个百分点**。所谓 `Oracle` 是启发式码本方案，没有独立上界。 |
| `p8b`，16 发、真值信道、仿射频分复用（AFDM）、一比特接收、目标参数 `−8 dB` | 本法与 `2Opt_lam2` 的检出率分别为 **42.5% / 20.8%**，通信误帧率分别为 **7.1% / 2.5%**。同一档信道估计误差为 `−25 dB` 时，取各自较高的检测器读数，检出率是 **13.3% / 2.5%**，误帧率是 **11.3% / 3.7%**。 |
| `p8b`，24 发、一比特接收 | 本法误帧率 **13.3–15.4%**，`2Opt_lam2` 为 **0.8–2.1%**。本法的平均发射求解耗时是 **2.33 秒**。16 发是 **1.56–1.68 秒**。 |

[p8 结果](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8_td_summary.json) · [p8b 结果](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_summary.json)

- **对手比卡面描述弱。** `p8b` 的两天线联合翻转只走步长 `1,3,7`，实际每拍检查 **37/120** 对与 **61/276** 对，只有一个起点、两遍扫掠、三个杂波惩罚权重，增益更新也和本法不同。`p8` 才枚举全部 120 对，但它的通信信道是平坦的。两份探针均未执行格约简加 Babai、模拟退火或整数规划对手。`p8b` 只导入了整数规划求解器。卡面的 `64.2 秒/帧`、`>600×` 和“局部法全部卡死”没有对应的可审计结果。计时还把两次连续松弛求解混入三个 `2-Opt` 臂的平均值。 [p8 全对更新](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8_td_1bit_dac_2bit_adc_clutter_isac.py:74) · [p8b 更新](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:272) · [运行与计时](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:512)
- **接收机是共享的探针接收机，论文基线没有复现。** 所谓 `Probit-GLRT` 实际是在给定杂波均值处计算局部分数，再按实测分数能量归一。代码未拟合杂波系数，未运行量化感知版的静态回波拟合与消除（Probit-ECA）。另一臂是从受检帧估协方差的通用最小方差波束合并（SMI-MVDR），未实现 Deng 或 Wang 的联合发射与接收算法。多数场景把真杂波矩阵和真目标时延给了检测器。已知本站发射样本是合法信息，目标真时延只能用于标注为“已知距离门”的诊断。二比特阈值由当帧未量化观测的全帧均方根决定，实际部署要提供能取得该增益的前端模型。`pd_best` 又在同一批有目标帧上事后挑检测器，且每点的 480 个无目标观测只来自 120 个独立场景，文件没有独立虚警验证或配对置信区间。 [检测器](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:344) · [真值输入及统计](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:488)
- **正常点只核到了局部量级。** Wang 图 3 用四用户、8-PSK 和通信约束联合优化。脚本只把发射波束指向目标，`1.96 dB` 接近模型里的 \(10\log_{10}(\pi/2)\)，实际理论与蒙特卡洛相差 **0.87 dB**，原图报告约 **0.4 dB**。Salman 的 `24.06 / 25.43 dB` 是固定角度下的恒包络启发式算例，没有对应到图 1 的已标明通信信噪比点，也没有运行论文中联合更新缩放和感知方向增益的 SQUID。后面的 `Pub_SQUID` 是盒约束交替方向乘子法加符号截断。Huang 的论文也有增广拉格朗日初始化与割平面，两个探针的翻转搜索没有复现完整算法。 [复现脚本](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:36) · [Wang §VII-A/B](https://arxiv.org/html/2405.15553v3) · [Salman 式 (23)–(24) 与图 1](https://arxiv.org/html/2607.23216v1) · [Huang §IV-C](https://arxiv.org/html/2607.02878v1)
- **R4 只部分成立。** 更换随机码本的消融保留了同一后端，16 发时预量化残余从约 `+16` 升到 `+26 dB`，支持“两表筛出的码本比这一种随机生成法更干净”。两个列表与一次随机全向量抽样的候选数相同，实际搜索、内存、重复率和码本覆盖率均未配平。另一个消融同时去掉了通信多径项、全块维纳初始化、四遍更新和自适应增益。`81–90%` 的误帧率只表明整套降配严重伤害通信。有效的直接移植对照是**原样两表码本 + 标准全多径块坐标下降**。在当前的零时延杂波模型中，本法更新恰好就是这个二次目标的标准坐标更新。三条时延 `0,1,2` 属于通信链路，杂波始终只算 `Hc @ X`。 [两项消融与后端](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:216) · [信道实现](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:452)
- **隐藏成本已经大到足以阻塞。** `+40 dB` 入射下，`−25 dB` 的相对信道误差会在独立、各向同性误差的一阶估算中留下约 `+15 dB` 的误差功率，和理想码本的残余同量级。滤波与多径若增加有效秩，两表最近邻的搜索成本和码本稀缺性都会变。`p8b` 的投影数组单独就占 **192 MiB**，卡面拟加大的码本会升到 **288 MiB**。四表版现有 `argpartition` 在 `M_pool=24,576` 时还会把分割下标设到数组长度，直接越界。另一个现实尺度是，若 `N=128` 真对应 `20 MHz` 采样，脚本的每块 `1.2–3.2` 个多普勒周期等于 `188–500 kHz`，在 `28 GHz` 单站约为 **1.0–2.7 km/s**。卡面若要说近距慢目标，必须明确多块相干观测时长。 [投影数组与四表截取](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:153) · [目标配置](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p8b_repro_dd_and_ablations.py:488)

卡面的两条“定律”也应撤回。第一，局部翻转的残差变化取决于具体列向量，两个近似相同的列可让两次反向翻转互相抵消。脚本的路径增益总方差归一为 1，单实比特翻转对应的典型模长约 **0.354**，卡面的 **0.612** 使用了另一套归一。第二，连续盒含零只说明纯杂波目标的根松弛可取零，不能推出带通信项的目标或各分支节点的下界恒为零。随机搜索的最小值标度也不能直接套给截取固定比例的候选池，更不能当作相关部分和的复杂度保证。

**预注册判决。** 这两份文件是探索性读数，尚无冻结的 A/S 判决。**待检验解释（M，中等信心）。** 折半搜索确实增加了低泄漏可选码字，但匹配通信质量并计入量化阈值与杂波信道估计之后，检出率收益可能收缩。用同一个码本和全多径求解器，比较已知与实际估计的前端状态，即可检验收益究竟消失在哪一步。

## 5. 复活后进入 Step 7 的硬条件

**先做一刀夹逼。** 在一组有实测依据的宽带多径工况上，先跑配满的标准方案与一个明确标注的真值上界。两者共享通信负载、能量和时长。上界用真信道和无量化损失的同波形观测，或理想量化前对消，注明它界定的是接收信息还是整个可行系统。若上界距最强可实现方案不足 **8 个百分点**，按账本停题。只有余量仍清楚、且实际校准后的候选在同误帧率下保住明显收益，才值得为这个缺口开子卡。

若过这道夹逼，`PREDICTIONS` 与 L2 脚本必须同时锁住以下项目。

1. **已发表基线与标准对手。** 用作者代码并锁版本，或先复现原图正常点并通过独立适配审查。必跑 **Sun et al.** 的双端一比特联合设计、**Wang** 的完整整数优化、**Salman 的 SQUID** 和真正的宽带 **SQUID-OFDM**。**Deng 的 GREET** 放在原论文正常点及接收归因切片，保留其纯雷达前提。另跑全对、多起点、使用完整卷积残差的 `2-Opt` 或宽带 MAGIQ，**Chen–Huang 的格约简＋Babai 列表**，以及直接优化同一目标的**多起点模拟退火或无约束爬山**。小尺寸用有限字母球形搜索或带上下界证书的整数优化校验。系统对照必须含 **CISSIR 或按每根接收链限功率的有限相位消零**、有实测预算的射频对消、可实现的动态阈值、优化静默窗。分属不同硬件的方案按各自的硬件清单和净吞吐比较。
2. **R4 与直接移植。** 保留同一初始化、接收增益更新、完整多径前向模型和候选评估预算。跑两表码本与去重且按时延、内存配平的标准码本替换；跑**同一码本 + 标准全多径坐标下降**；若提出新的多径耦合方法，再用同一起点和更新预算只替换该模块。另测将三条实测或物理校准的杂波抽头直接堆叠后建码本的版本，并计入原始四表近邻法的剪枝损失。若标准级联追平，结构创新主张结案。
3. **通信、感知与统计。** 先在开发集冻结各臂同一净吞吐、编码率、导频、反馈、带宽、总辐射能量、时长和预算，并锁同一误帧率工作点。候选的误帧率点估计不得高于比较臂，并预注册配对非劣容差；无法配平就不报该点检出优势。所有臂共享同一可实现的自动增益、噪声校准、发射参考和搜索窗。量化感知杂波拟合、经核对的量化似然检测和线性空时处理对称装备，检测器及阈值规则只在开发和校准数据上定。最终用**独立无目标验证集**核对每帧虚警率 `1%`，用配对有目标帧计算差值，按独立场景聚类。至少先跑真信道臂和无强杂波臂，并扣除无损条件下的起跑线差异。主判据最多两条，冻结最强对手及跨工况合并规则。A 档 **点估计 ≥8、配对 95% 置信区间下界 ≥5 个百分点**。S 档尺寸另报 **≥15 / ≥10 个百分点**。开发闸门不过就不锁台，`PASS_PRIMARY=false` 就不送 Step 8。 [项目门槛](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:28)
4. **R2 与运行预算。** 固定参考平面，分别给出**直漏、近距静态回波、被动隔离、射频对消后的残余**，在低噪声放大器前和量化器前逐链报平均、峰值功率及压缩裕量。将 `+35` 与 `+40 dB` 锁为有链路依据的工作点，同时覆盖较低残余；加入至少三条延迟抽头、分数时延、非共角近场或实测耦合矩阵及其有效秩。固定载频、带宽、脉冲成形、块长和相干时长，用真实连续块线性卷积与实际循环前缀。按同资源扫描 OFDM 的前缀、接收消隐长度、阈值和波束微调，以及 AFDM 的啁啾斜率。把信道估计改成同样本预算下的因果校准，标明误差、过期和重建频率。计入预处理、码本刷新、在线求解、接收和峰值内存，报告同机同线程的中位数和 95 分位延时。若保留“亚百毫秒”主张，按实际帧到达率与刷新周期验证。L2 单次限 **5 CPU 核时**，样本精度达不到门槛就按规停放。 [项目实验纪律](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md:27)

本次完成的是只读源码、结果重汇总和文献复核，仿真结果来自原有两次探针。**最终分类 `(3) PARK`，原卡不进入 Step 7。仅当真实前端预算下的等误帧率夹逼仍显示明确余量时，才开针对校准与多径残余的缺口子卡。**