## Step 6 判决：**(2) PARK**

强干扰把低位模数转换器里的有用信号淹掉，是已发表的真实问题。保留每个量化区间、联合拟合有用信号和干扰，可能改善接收，但固定信道和干扰方向后的核心算子是经典的一致重构。两份探针还没有证明，直接移植该算子或使用标准量化似然的接收机，会在同等资源下输给这张卡。

**内在重要性：3/3，针对尚未解决的系统问题。** 现有全数字低位接收机在强干扰下确实会失效。最简单的补救是提高转换精度或在量化前压制干扰，代价分别是更高的转换成本和额外模拟电路。若同一前端、同一导频开销下，标准量化接收机仍有误帧地板，而新方法能稳定消除足够大的差距，并给出何时可以省掉模拟电路的判据，就够得上强 IEEE Transactions 论文。卡片当前报告的最低一组误帧率仍有 **18.8%–22.9%**，单凭这个读数还不足以改变硬件选择。 [Beam-Slicing，§IV，图 4–7](https://doi.org/10.1109/OJCAS.2021.3105228)

**先例占据度：部分重叠，核心算子已占据。** 在这次检索覆盖的一手文献中，我未找到单篇论文完整求解这张卡的端到端组合，即逐天线低位量化、未知强干扰、未知双色散信道、编码数据恢复和固定总能量下的导频配比。最接近的三篇是 Goyal 等人的一致重构、Marti 与 Studer 的联合消干扰与检测、Zhang 等人的单比特雷达联合去干扰与回波恢复。这个文献缺口仍不足以放行，因为卡片没有展示目标场景需要改变已有算子的结构。 [Goyal 等](https://doi.org/10.1109/18.650985) · [Marti 与 Studer](https://arxiv.org/html/2510.02021v1) · [Zhang 等](https://arxiv.org/pdf/2103.10827)

## 算子与白话

想象用一排刻度很粗的秤称同一个小包裹，每台秤上还挂着一个随时间晃动、但彼此联动的重物。每台秤只报一个重量区间。卡片的做法是同时找包裹重量和重物的晃动轨迹，让它们解释尽可能多的区间。发出数据前，先把同一份发射能量多拨一些给已知的校准信号，以便认准每台秤的响应。保留区间、拟合一个共享干扰分量、提高导频功率，都是已有做法。真正待证的是，在相同硬件和能量下，这个组合能否赢过同样使用区间的接收机，以及为什么。

把每路复数采样拆成实部和虚部。量化码字和已知阈值给出观测集合 \(C=\prod_i[L_i,U_i]\)，饱和码字对应单侧无界区间。固定当前估计的信道 \(\hat H\) 和单位干扰方向 \(\hat u\) 后，令 \(p=\hat Hs_{\rm pil}\) 为已知导频的接收分量，\(A=\hat HU_d\) 为数据到接收样本的映射，\(Jw=\hat u w^\top\) 为待估的干扰波形。无噪声内层就是

\[
C\cap\bigl(p+\operatorname{range}[A,J]\bigr).
\]

Douglas–Rachford（DR，即通过两次反射来求可行点）的一步是 \(z^+=z+\lambda\{\Pi_S(2\Pi_Cz-z)-\Pi_Cz\}\)。把旧的一致重构框架的测量矩阵直接设为 \([A,J]\)，就得到同一个内层问题。令 \(P=I-JJ^\dagger\)，消去 \(w\) 后，数据可行性也可精确写成 \(P(p+Ax)\in PC\)。所以，先做空间投影再只处理量化中点会舍弃约束；**保留整个投影后的可行集，与在原坐标联合拟合干扰等价**。这个等价关系适用于不同波形。若 \(PA=0\)，任意数据变化都能由 \(w\) 吸收，再多同类观测也无法分离两者。 [经典一致重构](https://doi.org/10.1109/18.650985) · [仿射集合的 DR 分析](https://arxiv.org/abs/1505.06408)

有独立高斯热噪声、且阈值预先给定时，区间约束适用于**含噪**样本。设 \(\mu_i=(p+Ax+Jw)_i\)，每实路的热噪声标准差为 \(\sigma\)，则量化码字的确切概率为
\[
\Phi((U_i-\mu_i)/\sigma)-\Phi((L_i-\mu_i)/\sigma).
\]
直接最大化这些概率的乘积，就是使用完整区间的最大似然接收。硬盒可行性对应其无噪声极限。两份脚本在外层重估 \(\hat H,\hat u\)，因此固定集合的收敛结论不能用于整个盲接收循环。 [Studer 与 Durisi，量化观测模型及检测](https://arxiv.org/pdf/1509.07928) · [Zhang 等，式 17–18](https://arxiv.org/pdf/2103.10827)

## 按数学形式查到的先例

| 一手工作 | 已覆盖的结构与适用边界 |
|---|---|
| Thao & Vetterli，1994 | 对已知带限子空间与量化区间做一致重构。§II 给出区间原像及信号空间，是卡片两个约束集合的直接先例。 [论文](https://sps.ewi.tudelft.nl/Education/courses/ee4c03/assignments/me_adc/vetterli94adc.pdf) |
| Goyal、Vetterli & Thao，1998 | §II 用已知冗余测量矩阵重构同一组量化码字。论文对特定框架给出界和实验，不能把冗余度直接换成天线数，继承平方误差律。 [论文](https://doi.org/10.1109/18.650985) |
| Jacques、Hammond & Fadili；Boufounos & Baraniuk | 前者已经用 DR 求解带量化一致性约束的稀疏恢复，后者用符号半空间约束做单比特稀疏恢复。两者的测量模型均给定。 [BPDQ，式 11](https://fadili.users.greyc.fr/Pub/bibtex/manuscript/manuscrit552.pdf) · [单比特压缩感知](https://arxiv.org/abs/1104.3160) |
| Marti & Studer，2025 | §III–V 同时估数据与干扰子空间。消去干扰波形后得到卫星变量之外的普通平方残差问题，观测为未量化样本。SANDMAN 的星座盒约束的是数据符号。 [论文及算法 2–3](https://arxiv.org/html/2510.02021v1) |
| Studer & Durisi；Demir & Björnson | 前者对多位量化宽带多天线正交频分复用做量化后验估计。后者把未量化接收信号作为隐变量，以交替方向乘子法求解带单比特约束的检测问题。两篇均提供可直接适配的检测结构，未联合估计未知强干扰。 [量化 OFDM](https://arxiv.org/pdf/1509.07928) · [单比特 ADMM](https://arxiv.org/abs/2002.01698) |
| Mo、Schniter & Heath；Wen 等；Parker & Schniter | Mo 等用量化输出概率做宽带信道估计。Wen 等用双线性广义近似消息传递联合估信道和数据。Parker 与 Schniter 的参数化版本已经允许固定项、未知双线性项和量化似然共存。它们提供了明确的模型移植路线。 [Mo 等](https://arxiv.org/abs/1610.02735) · [Wen 等](https://arxiv.org/abs/1507.07766) · [Parker 与 Schniter，§I–II](https://phil-schniter.web.app/pdf/jstsp16_pbigamp.pdf) |
| Do 等；Jacobsson 等；Mezghani 等 | Do 等已在抗干扰接收中研究导频与数据功率分配，使用未占用导频估干扰，并采用线性滤波。Jacobsson 等提供真正的低位 Bussgang 信道估计，即保留量化后的等效增益统计。Mezghani 等研究单比特接收的低信噪比信息率。三者都没有给出卡片声称的强干扰误差地板律。 [Do 等](https://arxiv.org/abs/1702.08800) · [Jacobsson 等](https://arxiv.org/abs/1602.01139) · [Mezghani 等](https://arxiv.org/abs/1712.05728) |
| Adler & Emiya 等；Záviška 等 | 音频去削波用饱和位置的单侧不等式约束波形。后者 §4 把这些约束与线性合成模型接入 DR。ADC 饱和边界的处理已有直接先例。 [Audio Inpainting](https://doi.org/10.1109/TASL.2011.2168211) · [DR 去削波](https://www.mdpi.com/2075-1680/8/3/105) |
| Zhang、Ren、Li 等，2022 | **最接近的跨领域系统先例。** 式 17–18 对期望回波与未知干扰之和使用单比特高斯阈值似然，并联合恢复两者。回波与干扰由各自字典和共享结构约束，目标是雷达回波，没有通信数据、盲信道捕获或导频能量律。 [论文](https://arxiv.org/pdf/2103.10827) |
| Studer & Baraniuk；Davenport 等 | 量化稳健主成分分析使用低秩加稀疏分解和区间似然。单比特矩阵补全用似然恢复未知低秩矩阵。卡片把稀疏分量换成已知通信映射下的符号，并把低秩分量限为秩一。 [量化稳健主成分分析，§2](https://www.csl.cornell.edu/~studer/papers/14ICASSP-qmbit.pdf) · [单比特矩阵补全](https://doi.org/10.1093/imaiai/iau006) |

检索覆盖了 *quantized joint jammer/data detection*、*quantization-consistent frame reconstruction*、*one-bit joint interference recovery* 和 *quantized low-rank plus structured signal*。足以触发停放的具体缺项，是探针既没有给直接移植臂保留原始区间似然，也没有给线性臂加入量化增益和完整失真协方差校准。

## 公开痛点与 A 档门槛

**公开痛点通过。** Marti 等的 Beam-Slicing 图 4–7 比较了逐天线全数字接收和模拟预处理，包含约 +25 dB 强干扰和 3–4 bit 量化。独立的 Pirzadeh、Seco-Granados 与 Swindlehurst 在图 4 报告，约 +20 dB 干扰下，常规单比特阵列即使给定信道真值，量化后空间消零仍显著落后。两个团队共同支持的是低位量化后的强干扰瓶颈。卡片所称的 **+21 至 +27 dB、固定 12.5% 开销下的编码误帧地板与导频捕获机制**，仍是该卡的待验主张。 [Beam-Slicing 图 4–7](https://doi.org/10.1109/OJCAS.2021.3105228) · [Pirzadeh 等图 4](https://spcomnav.uab.cat/docs/conferences/Pirzadeh_Asilomar2019.pdf)

**A 档在有限干扰功率下有可能达到，现有证据无法确认余量。** [门槛 §4](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:27)要求最强同资源对手在至少 5 dB 信噪比区间内停在帧错误率（FER）≥1% 或失锁，候选改善点估计 ≥2.5 倍、配对 95% 置信区间下界 ≥2.0 倍。卡片报告的 3 bit 读数为 4.27–5.00 倍，2 bit 为 2.53–3.00 倍。每点 48 帧，代码只打印比例，未输出逐帧配对区间。对手在报告用帧上逐点择优，对手的读数因此偏乐观，但仍不能作为独立留出检验。预设 160 帧也无法保证所需区间半宽，样本量应由开发集的配对离散度决定。 **预注册判决：无。** [L1 卡片读数](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261205-h01.md:33)

我用脚本复现了 Marti 等图 1 的七个公式交点，最大偏差约 **0.09 dB**。图 1 是**单个实数转换通道**的条件互信息上界，横轴为该通道干扰加噪声相对信号功率。它不能校准本卡整帧译码的工作点。论文定理 3 的强干扰极限对非线性后处理也成立。固定有限干扰下优于一个线性接收机，与该极限相容。 [Marti、Stutz-Tirri & Studer，定理 2–3、图 1](https://arxiv.org/html/2405.05100v2)

**平方律和 35% 配比都未立住。** 观测维数除以未知维数得到约 17 倍，只是计数。要推出 \(1/B^2\)，还得证明带干扰的区间交集在**数据方向**按相应速度收缩，并处理热噪声、估计失配、跨天线相关和饱和。固定非零热噪声下，即使能直接看见未量化电压，在常规独立阵列、每根天线功率有界时，连续数据幅度的估计信息量也只随 \(B\) 线性增长。平方律至多先作为**无噪声量化分量或有限阵列区间**的假设。逐根天线的路径增益没有直接阵列平均，共享时延和多普勒的捕获却能从多天线受益。把 \(\eta_p\) 从 0.125 调到 0.35 确实给导频 **+4.47 dB**、给数据 **−1.29 dB**，卡片没有独立估出捕获门限来推出 0.35。Do 等已经在抗干扰接收中优化过固定能量下的导频与数据分配。 [Goyal 等的适用条件](https://doi.org/10.1109/18.650985) · [Do 等的功率分配](https://arxiv.org/abs/1702.08800)

## 两份探针中的问题

| 位置 | 审计发现 |
|---|---|
| [d6b 信道估计及精修](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:313) · [d6c 缩放估计](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:44) | **复数最小二乘写错。** 当观测按行存、模型为 \(Y=CD^\top\) 时，右乘应使用 \((D^HD+\lambda I)^{-T}\)。代码用了逆矩阵本身。无噪声两列小算例中，现式系数误差为 **1.732**，修正式为 **\(5\times10^{-16}\)**。候选和对手都经过这段代码，且随后用不同观测和正则更新，无法假定偏差会抵消。 |
| [d6b 两个对手](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:361) · [d6c 两个对手](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:72) | 所谓 Bussgang 对手实际是量化中点的主特征向量消零，再做带标量正则的检测。缺少 Bussgang 增益、完整失真协方差和白化。所谓 SANDMAN 每轮固定干扰方向做 15 步普通星座盒投影，缺少原算法逐内迭代更新干扰方向、把软解推向星座点的惩罚项和自适应步长。两者都未运行原文的正常点。 [Bussgang 模型](https://arxiv.org/abs/2005.01597) · [SANDMAN 算法 2](https://arxiv.org/html/2510.02021v1#algorithm2) |
| [d6b 候选与消融](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:430) · [d6c 候选与外层更新](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:139) | **实现用了岭正则，因而不是文中宣称的欧氏正交投影。** 小算例中，正则系数 0.4 使单位方向经反射后的长度降至 **0.429**。代码也未检查输出到另一集合的距离。去干扰项消融继续用 \(P_\perp A\) 求系数，再让去掉干扰的信号满足仍含强干扰的原始盒。它会破坏模型相容性，不能量出联合合成相对合理替代方案的净贡献。 |
| [量化及导频布局](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:205) · [噪声估计](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:18) | 自动增益控制从同一整帧的**未量化样本**取逐天线均方根。所有臂共享这个模拟观测，但实际前端必须能取得并读出相同增益，且在量化当前帧前确定阈值。正交频分复用臂用裸梳状导频，既受分数多普勒的子载波间干扰，又对相位编码的导频直接做二阶差分。无噪声平坦信道下，这个估噪量仍为 **1.066**。仿射频分复用臂的静默窗也有泄漏，小算例中单个分数多普勒路径漏入 **0.45%** 导频能量。单载波臂的完整字典在 24 个观测位置上满行秩，故 d6b 的正交残差贴近数值零，d6c 改用前 12 个方向后，剩余分量也不能当作纯噪声。 |
| [软译码与反馈](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:349) · [d6c 精修](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:82) | 译码前用符号输出均方功率归一化，再用到最近星座点的距离估可靠性。它会把错误但高置信的点当作低噪声。反馈使用含当前检测输入的后验对数似然，未扣除已有信息。候选混合归一化检测值与译码反馈、用盒内重构量更新信道和干扰；两条对手使用各自的混合方式、量化中点和不同正则。轮数相同无法消除这些差异，候选每轮也做了更多内迭代。 |
| [d6b 信号生成与对照](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6b_blind_dr_box_jammer.py:501) · [d6c 信号生成、调参与汇总](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/d6c_2d_r1_verify.py:196) | 普通臂的调用路径中未见直接读取真信道、真干扰方向、热噪声方差或发射比特。共享交织表是合法协议参数。但固定三条路径、真时延总在 \(\{0,1,2\}\)、窄多普勒字典，以及帧内固定秩一，均是共享的强先验。给独立圆对称高斯干扰乘相位斜坡不改变其分布，也不改变空间方向，探针因此未测到干扰方向移动。d6c 只在 \(B=32\) 跑，d6b 改 \(B\) 时同时改了干扰比，无法估标度。对手网格漏掉候选用的 \(\alpha=2.6\)，没有边界扩搜，且两条对手只跑仿射频分复用。无限精度对照只跑一轮，给真信道和真干扰方向的臂也只是同一启发式检测器的真值辅助版本。 |

## 若复审，Step 7 必须具备的对照

1. **先测同观测的性能余量。** 用相同低位码字和因果增益，分别给真信道、真干扰方向、两者同时给定。再用给定真实干扰波形的对照判断未知轨迹的代价。小尺寸上用可核验的最大似然或最大后验枚举校准。另跑无干扰、同噪声下真信道、以及无限精度量化前观测三条对照。若给足真值的强检测器仍缺 A 档余量，停止。
2. **补齐已发表的对手。** 先复现一个原文正常点，再适配原版 SANDMAN、联合估信道的 MAED 和 Beam-Slicing 的逐天线数字软消零 SNIPS／正交消零 CHOPS。线性臂须包括完整 Bussgang 增益与失真协方差、协方差白化、方差标量化、秩一消零，以及白化后消零。Do 等的未占用导频方法只使用同一帧原有的空维度，额外占用时不能计入零开销比较。
3. **补齐使用区间的对手。** 同一初始化下，跑固定 \(\hat H,\hat u\) 的联合 \([x,w]\) 高斯区间似然，以及外层重估 \(H,u\) 的量化联合检测。给高斯干扰先验时，再加共享该先验的后验版本。跑标准交替投影、精确伪逆 DR、当前岭正则 DR，以及带区间隐变量的交替方向乘子法。消息传递至少要有一个显式把 \(w\) 放进增广测量矩阵的版本，并用小尺寸精确解检查收敛。把强干扰当独立噪声的标量版本只用于说明建模差异。
4. **拆开区间信息、导频能量和后续精修。** 用量化中点／完整区间与 \(\eta_p=0.125／0.35\) 做完整二乘二对照，各算法另在独立开发集优化 \(\eta_p\) 与增益并扩搜边界。去干扰合成的有效对照应使用 \(PC\)，或比较同一个明确的软区间目标。再固定初值只替换内层检测器，分别开关信道精修、干扰精修和译码反馈。统一可靠性校准和反馈信息记账，报告实际迭代数、耗时及计算量。
5. **对齐波形、前端和留出检验。** 同跑仿射频分复用、带双侧保护的簇状导频正交频分复用、单载波频域均衡和 Zak-OTFS（时延–多普勒域波形），每种波形都跑强对手。配平导频与保护、循环前缀、净吞吐、时间、总能量和发射峰值约束。用可实现的前帧或因果增益为主，整帧精确均方根只作敏感性对照。固定干扰比单独扫天线数 \(B\)，区分无热噪声的量化误差和有限热噪声下的误差。加入独立发布场景、帧内方向变化或秩失配，以及时延、多普勒超出先验的工况。冻结连续区间和配对门槛后，再用新帧检验。 [倍频选择性信道的簇状导频设计](https://link.springer.com/article/10.1186/1687-6180-2011-74) · [漏斗规则](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-h/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md:29)

**复审条件**是先修复复数估计，确认同码字真值辅助接收还有足够余量，再证明直接移植的联合区间似然或一致重构在对齐条件下损失了什么。当前唯一值得保留的机制假设是，低位强干扰下，**保留区间约束**比处理中点能多救回一部分帧。这个假设尚未对完整协方差接收机检验，我给中等信心。本次核验了源文、两份脚本、原论文图 1 的公式交点和上述小算例，整帧误帧率沿用卡片报告值。
hook: Stop
