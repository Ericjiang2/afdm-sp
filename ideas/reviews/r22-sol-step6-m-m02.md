**Round 22 独立审查结论：`I-20261204-m02` 判为 (2)，当前卡停在 Step 6。** 最接近的先例已经给出了「线性色散观测、均衡、逐轴取模分箱」这条链。把它直接接到现有 AFDM 接收机，就得到本卡的固定陪集方案。更关键的是，我在原探针的同一批帧上补上等价预算的最低位对手后，离散移动工况的检出率优势只剩 **2.8 个百分点**，三块脉冲成形工况只剩 **4.2 个百分点**，均低于 A 档的 8 个百分点。

## 1. 内在重要性与白话主张

感知站拿不到完整的通信载荷时，强回波的旁瓣和抵消残差会淹没弱目标。最简单的两位摘要只报星座象限，接收端已经能从回波里判断象限时，这两位就浪费了部分前传预算。把预算用来区分最容易混淆的相邻星座点，是一个真实的系统设计决定，其可用范围取决于回波有多可靠，以及用回波估信道要付出多少代价。**内在重要性评为 Medium，按 IEEE TWC、TSP、JSAC 的尺度分别看也是 Medium。** 通信系统有一个值得量化的前传开销问题，信号处理上也有一个可测的弱目标检出问题。要升到 High，需要证明配平资源后仍有可复用的设计规律，或者在公开工况中改变系统选择。可用「白话」继续拆解这个判断。 [Keskin et al., §2、Fig. 4](https://arxiv.org/pdf/2610.05527) · [Zhao et al., Figs. 3–5](https://arxiv.org/html/2607.10115v1)

打个比方，你听见一串带回声的门牌号，已经听出大致是四十几。这时发短信说「奇数」比再说一次「四十几」更有用。回声再差一些，连是四十几还是六十几都听不清，奇偶提示就可能帮不上忙。卡里的「杂波边信息」就是这段带回声的录音，「陪集」就是奇数、偶数两组。按组排除候选点、用导频估信道、重新生成波形再抵消强回波，分别是标准分箱、信道估计和参考信号重构。

## 2. 查新与占位

我按 `linear side information Y=HX+N`、`modulo coset / syndrome`、`decoder equalization / colored residual`、`payload uncertainty / reference regeneration` 检索，并核对了以下原文。

| 最接近的工作 | 已覆盖的结构 |
|---|---|
| **Vosoughi & Scaglione，Allerton 2005** | Fig. 2、§§4–5 已把 \(Y=HX+N\) 经线性最小均方误差均衡拆成逐轴观测，并用 \(q\bmod P\) 分箱。取八个电平和 \(P=2\)，就是本卡每轴的奇偶分箱。§5.4 进一步考虑均衡后的有色误差。 [论文全文](https://www.academia.edu/57627102/A_Wyner_Ziv_Codec_Based_on_Equalization_at_the_Decoder) |
| **Pradhan & Ramchandran，IEEE TIT 2003** | DISCUS，即用校验子做分布式信源编码。§§III–IV 已研究八电平双陪集、逐符号与网格码分箱，以及边信息变差时误分箱主导失真的现象。 [论文](https://doi.org/10.1109/TIT.2002.808103) |
| **Zamir、Shamai & Erez，IEEE TIT 2002** | §II-A 与后续嵌套格构造覆盖用余类索引消除边信息歧义的数学机制。Gray 标签异或只是把电平索引的奇偶写回已有标签。 [论文](https://web.mit.edu/6.454/www/www_fall_2004/latticedecoding/zamirErezShamai02.pdf) |
| **Şener et al.，2025** | §§III–IV 覆盖标量取模和向量边信息。后者按误差协方差的特征值配比特，说明同总预算下还可利用可靠性差异。 [论文](https://arxiv.org/html/2506.13162v1) |
| **Mahfoudia，2017，及 Mahfoudia et al.，2019** | 单接收机被动雷达已从含直达信号、杂波和目标的混合回波中估传播信道、均衡调制符号并重构参考波形。2019 年论文进一步研究了重构误差对检测的影响。 [论文 §6.3](https://www.sic.rma.ac.be/~omahfoud/PDF/Thesis_mahfoudia.pdf#page=118) · [Signal Processing 论文](https://www.sciencedirect.com/science/article/pii/S0165168418304079) |
| **Keskin et al.，2026；Zhang et al.，2025** | 前者 §2 脚注 2、式 (7)–(8) 用加性误差描述前传，然后对未知离散载荷做后验平均。后者 §II-B 式 (2)、(9) 研究网络化通感的高斯前传压缩与波束设计。两篇的前传模型都没有指定传 Gray 星座的象限位。 [Keskin](https://arxiv.org/pdf/2610.05527) · [Zhang](https://arxiv.org/abs/2408.08057) |
| **Keskin et al.，RadarConf 2025；Zhao et al.，2026；Xie et al.，2026** | 分别已有迭代估计与数据重构、未知载荷边缘化或联合定位与译码，以及利用未知数据协方差做检测。零前传的严肃对手包括这些可以利用未完全译出的数据的接收机。 [Keskin](https://arxiv.org/abs/2505.01280) · [Zhao §V](https://arxiv.org/html/2607.10115v1) · [Xie](https://arxiv.org/abs/2508.18728) |
| **Bemani et al.，2023–2025；Kuchi，2014** | AFDM 的嵌入导频自举、保护窗和导频感知已有先例。离散傅里叶变换扩频也已有均衡后可靠性趋同的结果，给出了检验「只有 AFDM 能拉平」的具体对手。 [AFDM 导频估计](https://arxiv.org/abs/2204.12798) · [AFDM 导频感知](https://arxiv.org/abs/2402.16468) · [Kuchi](https://link.springer.com/article/10.1186/1687-1499-2014-159) |

**仍开放的具体问题**是，在公开可复现的双基地链路里，什么样的杂波信道、导频设计和前传预算，能让**利用信道结构重新设计的**分箱或检测器稳定超过上述直接移植。我未找到一篇在有限长、脉冲成形 AFDM 上完成这项同预算检验的论文。这个应用空位和分箱算子是否已有先例，是两个独立判断。

## 3. `naive_port` 与探针审计

**直接移植已经跑通。** 将 Vosoughi 的分箱器接到标配 AFDM 导频估计和均衡器，逐轴发送电平序号模 2，再用条件均值或现成译码器重构，便得到探针的陪集臂。代码里，高位与陪集共用同一个信道估计、均衡、译码、重编码和杂波抵消流程，分箱的区别落在候选点掩码上。梳状导频 OFDM 那一臂回答的是换波形后性能如何。它在移动通信端的帧错误率为 **100%**，因此不能单独归因于陪集跨周期错判。离散实验若按「陪集相对高位的增益」做真正的二乘二交互，点估计是 **27.8 个百分点**。卡里的 **41.7 个百分点**是扣除已知波形对手的起跑线后得到的另一项量。 [解映射与译码代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8c_rate34_steelman_duel.py:81) · [波形对照代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8d_comb_ofdm_and_bemani.py:270)

**最强的现成反例是直接传每轴的最低有效位。** 我只读复跑了六个探针，并在后两项的原种子上补入这一臂。保留同一波形和接收流程，两种方案都用每数据符号 2 位前传。

| 工况 | 陪集＋译码 | 直接传最低位＋译码 | 差值 |
|---|---:|---:|---:|
| `d8c` 移动 | 37/40 | 36/40 | +2.5 个百分点 |
| `d8c` 静态 | 36/40 | 36/40 | 0 |
| `d8d` 梳状导频对照中的 AFDM 移动臂，同种子补算 | 33/36 | 32/36 | +2.8 个百分点 |
| `d8f` 三块根升余弦脉冲成形，同种子补算 | 11/24 | 10/24 | +4.2 个百分点 |

`d8d` 中两臂判决不同的帧只有 3 个，陪集多检出 2 帧、少检出 1 帧。`d8f` 对应为 3 帧和 2 帧。相比之下，卡片强调的 **91.7% 对 33.3%** 确实复现了，后者是传象限位的对手。这个差距能说明选哪两位很重要，无法支持奇偶校验本身跨过门槛。 [最低位原始对照](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8c_rate34_steelman_duel.py:173) · [三块探针](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8f_exact_3blk_rrc.py:239)

另外四点影响公平性和系统代价。

- **发表基线缺席。** `d8d` 复现了缩小设定中的匹配滤波数值，解析与模拟都四舍五入到 36.19 dB。它用 2,048 个时频单元，原文 Table 2 是 \(1668\times60\)，且倒数滤波解析与模拟分别为 22.11 和 35.66 dB。进入检出率对决的 `Keskin26` 是象限质心加本地检测器，未使用原文式 (7)–(8)。`Zhao26` 是单轮译码重构，省掉了原文的边缘化与联合更新。`Bemani` 臂是本地导频窗检测器。`Steel_SWInfo` 只传开头一串原始信息位，没有做 Slepian–Wolf 校验子编码。 [正常点与对决代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8d_comb_ofdm_and_bemani.py:26) · [Keskin 原文](https://arxiv.org/pdf/2610.05527) · [Zhao Algorithm 3](https://arxiv.org/html/2607.10115v1) · [Bemani 原文](https://arxiv.org/abs/2511.04471)
- **几何结论成立，外推过头。** 棋盘分箱的箱内最小平方距离达到 \(8/21\)。取格点十字上的五点，四箱必有两点同箱，且这五点的最大间距是两个格距，所以上界成立。它给的是距离上界。退火优化的也是距离代理，跳过同箱交换，实际评分次数少于 12,000，搜出的分箱没有进入连续检测对决。 [退火代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8e_osr8_rrc_and_hillclimb.py:24)
- **三块实验有真实的吞吐与建模差异。** 帧从 693 信息位／272 样点变为 495 信息位／276 样点，按同采样率计，毛信息速率约降 30%。同一三块帧内比较两种分箱仍公平。该工况复跑的通信帧错误率是 **25%**。接收字典用截断升余弦卷积近似生成端的双根升余弦滤波和分数时延。我用原代码的单路径核对，在时延 4.55 样点、多普勒 −0.22 格时，字典与生成信号的相对误差为 **−19.5 dB**。因此三块生成模型有价值，但其接收字典存在可测失配。 [三块帧与字典](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8f_exact_3blk_rrc.py:33)
- **自适应接口的代价没有进入探针。** `d8c` 在接收端生成两种摘要对应的结果再选择，主循环也没有输出自适应臂的检出率。实际部署要让发射端在发摘要前知道该帧的模式，或按较慢的反馈选模式并承受延迟；译码臂还假设感知站掌握空口码与交织配置。另一个前提写错了。偶数组电平 \((-7,-3,1,5)\) 的均值是 \(-1\)，归一化后为 \(-1/\sqrt{42}\)，奇数组相反。陪集质心功率为 \(1/21\)，所以用摘要自举是弱，仍可测。 [切换代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8c_rate34_steelman_duel.py:173) · [星座映射](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8_keskin_coset_bistatic_isac.py:30)

## 4. 翻转界、公开痛点与账本

**10.75 dB 有一个有效的标量原型，但预测错了实际探针中的一个点。** 原程序用 40,000 个合成样本扫 0.25 dB 网格。我用确定性 Gauss–Hermite 积分独立算出 **10.72459 dB**。它只比较均匀 64-QAM 在独立高斯噪声下，两种固定分箱的软符号均方误差。`d8b` 在报告的 **11.62 dB** 点给出高位 **0.0605**、陪集 **0.0643**，方向与判据相反。另一个 **9.07 dB** 点上，软误差由高位胜出，译码重构后的符号错误率却由陪集胜出。两项证据都说明不能把标量软误差交点直接当成译码或检测的切换点。 [标量计算](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8_keskin_coset_bistatic_isac.py:210) · [翻转扫描](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8b_clean_verify.py:258)

这里有一个具体的标准校准遗漏。令 \(g\) 为单位功率符号经线性最小均方误差均衡后的有效增益；在信道和白噪声模型匹配时，除以 \(g\) 后的等效方差应为 \((1-g)/g\)，探针用了 \((1-g)/g^2\)。单抽头 \(g=0.5\) 时，正确方差为 1，程序报 2。即使校准正确，逐符号误差也可能相关且方差不等，酉变换本身不保证对角线恒定。我用同一个平均方差构造了两组标量观测，等方差时陪集胜、异方差时高位胜。甚至在 **10.75 dB** 的等方差模型里，枚举 35 种逐轴等大小二分后，第三种分箱的均方误差约 **0.0340**，低于高位和陪集各约 **0.056**。所以这个交点只划开指定两臂，无法直接给出最优接口。 [均衡方差代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8b_clean_verify.py:116)

- **公开痛点。** 广义痛点成立。Keskin 2026 Fig. 4 展示了载荷不确定造成的弱目标检测损失，独立的 Zhao 团队在 Figs. 3–5 展示了载荷恢复、导频占用与通信速率的耦合。现有公开证据还没有把「每符号 2 位、强且可估的移动杂波、64-QAM 四分之三码率、仅靠现有保护窗自举」同时落到一个参数可信的公开工况。Keskin 论文的原图也没有给出卡片使用的接收端杂噪比区间。 [Keskin Fig. 4、Table 2](https://arxiv.org/pdf/2610.05527) · [Zhao Figs. 3–5](https://arxiv.org/html/2607.10115v1)
- **检出率账本。** A 档要求点估计 **≥8 个百分点**、配对 95% 置信下界 **≥5 个百分点**。对最低位的实测点估计已低于门槛。离散实验用 36 个无目标帧取次大值，三块实验用 24 个取最大值。在连续统计量下，它们的期望虚警率分别是 **5.4%** 和 **4.0%**，各臂实际虚警率没有独立验证。代码计分是搜索区最大值过门限，也没有核对峰值是否命中目标所在格附近。以上是探索性读数，没有冻结的 L2 判决。 [GATES §4–5](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:29) · [三块实验门限](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d8f_exact_3blk_rrc.py:309)
- **紧界与分界、通感耦合。** 分界账本要求新点上预测翻转，误差不超过 20% 或 1 dB，总摆幅至少 1 dB，或由定律迫使离散设计改变。现有读数未达到这一证据要求。通感层面，固定帧的前传改法只改变感知处理，通信用的是同一波形。通信帧错误率和感知检出率都报出来了，真正的耦合还需要在相同净速率、能量和时长下，量出导频、保护窗或码率怎样同时改变两端的可用工况。 [GATES §4](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:29) · [FUNNEL 范围硬边界](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md:13)

## 5. 最强异议与复活条件

**最强异议是，已发表的均衡加取模分箱解释了方案本身，直接传最低位又拿走了绝大部分可见增益。** 继续增加当前探针的样本，只会更精确地估计这几种已见接口的差距。若新版本提出了一个明确利用 AFDM 色散结构的不同操作，最便宜的致命检查只需要一个有公开参数出处的移动工况。

1. **先查上限。** 在同样的 2 位预算、导频、净载荷、时长和总能量下，跑校准后的直接陪集、最低位和最近的可适配发表基线。另给一臂真实杂波信道，诊断估计误差，再给一臂真实发射波形，测感知端的可用余量。若充分利用真值的参考接收机比最强对手也多不到 8 个百分点，停止。
2. **只改候选声称的新部件。** 保留同一个估计器和检测器，把新操作与直接移植逐帧配对；通信端同时报净速率与帧错误率。先复现最近论文的原图正常点。用独立无目标样本定门限并核验实现后的虚警率，在有目标帧上要求命中预先固定的距离–多普勒窗。按开发集的配对分歧率定样本量，冻结 **+8／+5 个百分点**两道门槛再测。
3. **若保留翻转主张，先固定它预测的指标。** 按实际收发接口只生成一种摘要，计入反馈时延与模式成本。在交点两侧的未见工况检验方向和误差，同时加入同预算的第三种分箱。若只预测软符号误差，就用软误差验证；若要据此切换目标检测模式，就用等虚警检出率验证这个决策。

STEP6_VERDICT: (2)