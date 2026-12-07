## PART 1 · Step 6 Novelty & Intrinsic-Value Pre-Screen

`STEP6_VERDICT: (2)`

建议停放 `I-20261207-g02`，本卡不跑 L2。Jeremić、Thomas 和 Nehorai 已发表逐子载波估计的秩一干扰协方差，O’Leary 和 Rust 的加权变量投影直接给出怎样把该协方差用于相位拟合。频率权重与逐样点相位确实不交换，但把权重同时施加到观测、杂波字典和导数，正是标准方法处理这个问题的方式。冻结的 `S6` 少了逐子载波投影，因此即使 `M` 赢过它，也无法证明需要本卡所称的结构改造。

### 查新证据

我按四类数学结构检索了 `weighted separable nonlinear least squares estimated rank-one covariance`、`null steering / oblique projection matched subspace Doppler`、`frequency-selective pilot covariance MMSE-IRC`，以及 `independent oscillator phase / static clutter nuisance estimation`。最接近的先例如下。

| 数学结构 | 先例及与本卡的确切差异 |
|---|---|
| 加权变量投影 | **Dianne P. O’Leary、Bert W. Rust，Computational Optimization and Applications，2013**。§2 在加权坐标中消去线性系数，§2.5 明写 \(W[\Phi,J]\)，即同一权重作用于字典和导数。权重来源由应用给出，本卡的来源是导频估计的上行协方差。 [DOI 10.1007/s10589-012-9492-9](https://doi.org/10.1007/s10589-012-9492-9) |
| 估计的逐子载波秩一协方差 | **Aleksandar Jeremić、Timothy A. Thomas、Arye Nehorai，IEEE Transactions on Signal Processing，2004**。式 (3.5)–(3.6)、(3.11)–(3.14) 已给出频率选择性单干扰流的 \(g_k g_k^H+\sigma^2 I\)，从训练观测估协方差，再用于加权信道估计。该文的待估对象是线性通信信道，本卡换成逐样点双本振相位和可消去的杂波系数。 [原文，DOI 10.1109/TSP.2004.837440](https://www.ese.wustl.edu/~nehorai/paper/ieeetsp04-1.pdf) |
| 零空间投影后做匹配估计或检测 | **Louis L. Scharf、Benjamin Friedlander，IEEE Transactions on Signal Processing，1994**。§§II–III 给出先消除干扰子空间，再用经过同一变换的信号子空间做匹配检测的结构。文中使用给定的子空间，本卡由导频逐频点估计干扰方向，之后还要求解非线性相位。 [原文，DOI 10.1109/78.301849](https://www.mssc.mu.edu/~daniel/mscs6960/spring2010/ScharfFriedlanderTSP94.pdf) |
| 估计协方差后做多普勒相关检测 | **Frank C. Robey、Daniel R. Fuhrmann、Edward J. Kelly、Ramon Nitzberg，IEEE Transactions on Aerospace and Electronic Systems，1992**。§§II–IV 讲清怎样代入从辅助样本估出的协方差，再按白化模板做恒虚警检测，并给出运动目标的多普勒解释。它加权的是目标检测，本卡加权的是检测前的杂波相位拟合。 [作者论文](https://ece.iisc.ac.in/~cmurthy/E1_244/Slides/RFKN.pdf) |
| 多天线 OFDM 的 MMSE-IRC，即最小均方误差干扰抑制合并 | **Yousuke Sano、Yusuke Ohwatari、Nobuhiko Miki、Yuta Sagae、Yukihiko Okumura、Yasutaka Ogawa、Takeo Ohgane、Toshihiko Nishimura，IEICE Transactions on Communications，2012**。§3 式 (6)–(12) 用参考信号估干扰协方差，并给出单流项退化为秩一项的模型。权重用于资源块内的线性数据检测，本卡用于跨样点的相位拟合。 [原文，DOI 10.1587/transcom.E95.B.3728](https://eprints.lib.hokudai.ac.jp/repo/huscap/all/52000/ToCe95b12_3728-3738.pdf) |
| 双基地相噪与静态杂波估计 | **Nazar Muhammad Idrees、Kawon Han、Claude Desset、Christos Masouros、André Bourdoux，IEEE JC&S，2026**。§III 式 (14)–(15) 从静态杂波距离单元提取每个 OFDM 符号的公共相位，图 5 展示弱目标恢复，符号内子载波间干扰仍在。本卡拟合两条逐样点相位及各路径复增益，并有独立同频上行。 [原文，DOI 10.1109/JCS69321.2026.11366022](https://discovery.ucl.ac.uk/id/eprint/10223522/1/m13810-idrees%20final.pdf) |
| 双基地独立本振的相噪统计 | **Lucía Pallarés Rodríguez、Musa Furkan Keskin、Alireza Pourafzal、José A. López-Salcedo、Gonzalo Seco-Granados、Henk Wymeersch，arXiv，2026**。§§III–V 推导共享与独立本振的残余相噪统计，并比较定位下界。它研究目标定位时怎样使用相噪协方差，本卡是在上行干扰下反演杂波相位。 [arXiv:2610.19987](https://arxiv.org/html/2610.19987) |
| 双基地杂波与并发通信 | **Steven Rivetti、Gábor Fodor、Emil Björnson、Mikael Skoglund，arXiv，2026**。§§II–IV 将未知通信符号当作干扰参数，推导有杂波时的感知下界和上行频谱效率，未估计独立本振的逐样点相位。**Zhen-Chang Chen、Jiun-Hung Yu、Ming-Chun Lee，IEEE VTC-Spring，2026** 则已有数据辅助的双基地杂波抑制与迭代接收。Chen 的公开机构条目只提供题录，不能据此确认代码对其方法的复现。 [Rivetti 等原文](https://arxiv.org/html/2604.11426) · [Chen 等，DOI 10.1109/VTC2026-Spring68026.2026.11757306](https://ir.lib.nycu.edu.tw/handle/11536/194455/full) |

### 内在价值、公开痛点与直接移植检验

**内在价值 4/5，先例占用 4/5。** 已发表的双基地公共相位补偿能压低杂波旁瓣，但会留下符号内的相噪泄漏。P2 的各向同性全采样率拟合在主档和宏站档分别留下 **3.75 dB** 和 **3.28 dB** 的通信差距，而给它真实上行符号后，两档都回到真相位参考的 **0.30 dB** 以内。若一种无需真值、成本可承受的接收机能在有公开依据的工况中同时收回通信和感知余量，并因此改变是否允许同频上行的决策，值得一篇强 IEEE Transactions 论文。当前方法的可核实差异是应用工况，我未找到单篇复现整个工况。 [P2 复验结果](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/p2_step7_reverify.json:166)

**白话。** 四支麦克风同时录到一位说话者和一台嗡响的机器。先用说话者的试音找出各频段里他的声音主要落在哪个录音方向，拟合机器声时就少听这些方向，拟合完再用四支麦克风的完整录音听人声。这里的「空频协变」就是按频段给残差加权，消去能直接求解的回声系数也是标准变量投影。可用「白话」进一步拆开「保住上行」和「保住弱目标」为什么是两件事。

**公开痛点有一半成立。** Idrees 等的图 5–7 显示杂波相噪旁瓣会遮住弱目标。Giroto de Oliveira 等的 §III-B.5–7 独立报告了检测底和公共相位补偿的边界，也发现其 27.4 GHz 标准化双基地算例的损伤较温和。`TR 38.901 §7.9.4.2` 提供双基地背景信道，`TS 38.211 §5.3.1` 支持普通循环前缀的时长。18 个采样约为 0.586 微秒，对应 **176 米额外传播路径**，88 米是单站往返的距离等效值。这些出处支持双基地相噪与超循环前缀回波的物理机制。它们尚未锚定卡片的六条固定路径、杂波强度、四天线满秩及第 0 轮上行吸收同时出现的工作区间。主档也是把报告表中的 **70 GHz** 模型按载频缩放到 60 GHz，代码在 14 dB 上行点的 `+38 dB` 杂波标称系数相对热噪声约为 **+52 dB**，按全带宽样本平均再扣约 0.74 dB。 [Idrees 等图 5–7](https://discovery.ucl.ac.uk/id/eprint/10223522/1/m13810-idrees%20final.pdf) · [Giroto de Oliveira 等 §III-B](https://arxiv.org/html/2410.13336) · [TR 38.901](https://www.etsi.org/deliver/etsi_tr/138900_138999/138901/19.03.00_60/tr_138901v190300p.pdf) · [TS 38.211](https://www.etsi.org/deliver/etsi_TS/138200_138299/138211/19.01.00_60/ts_138211v190100p.pdf) · [相噪模型实现](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/r27_g_common.py:52)

**`naive_port` 的决定性检验。** 四径上行会使导频估出的空间方向 \(u_k\) 随子载波旋转。令 \(F\) 为符号体的单位化傅里叶变换，\(W=F^H\operatorname{blkdiag}(W_k)F\)，\(A(\phi)\) 为由双本振相位决定的 24 列时域杂波字典。给定一轮中固定的 \(W\)，直接应用广义最小二乘就是 \(\min_{\phi,c}\|Wy-WA(\phi)c\|^2\)，导数自然是 \(W\,\partial_\phi A\)。这一步无需交换 \(W\) 与相位乘法，也无需改变消去增益的算法。最贴切的硬投影对照是在同一频率网格用 \(I-u_ku_k^H\)，同步变换观测和字典。软权重在干扰趋零时回到单位阵，在干扰远强于噪声时趋近该硬投影。当前宽带 `S6` 测的是只用一个平均方向会损失多少。逐子载波硬投影能收回多少双指标余量仍未知，**有效的软白化直接移植在代数上已经等于 `M`**。 [O’Leary–Rust 原文](https://www.cs.umd.edu/users/oleary/software/varpro.pdf) · [Jeremić 等原文](https://www.ese.wustl.edu/~nehorai/paper/ieeetsp04-1.pdf)

**双账本可达性不同。** 通信看编码误帧率 `FER = 0.1` 的信噪比门限，A 档要求点估计和配对区间下界分别达到 **0.50 / 0.25 dB**。P2 的真上行诊断表明相对 `S4` 有可回收的空间，尚未量出相对逐子载波投影的余量。感知在名义虚警率 `Pfa = 0.05` 下要求检出率 `Pd` 提升 **8 / 5 个百分点**。P2 的 `U` 为 **74.55%**、`S4` 和真上行诊断 `D` 都为 **41.82%**，同时 `U`、`S4` 的实际验证虚警分别是 **9.55%** 和 **5.91%**。这个探针显示感知有缺口，但没有支持「保护上行即可收回感知余量」的机制，32.73 个百分点也不能视作严格同一实际虚警率下的净差。复活条件是从公开工况量出标准逐频点白化仍留下的具体障碍，例如接收相噪造成的跨子载波协方差，并给出能区分两种机制的双指标对照。 [GATES §4](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:28) · [P2 检测复验](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/p2_step7_reverify.json:190)

## PART 2 · Step 7 Pre-L2 Steelman Baseline & Static Code Audit

`STEP7_VERDICT: FIX_BEFORE_RUN`

下面的修复项独立于 Step 6 的停放判决。行号默认指 [L2 评测脚本](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/g02_l2/g02_l2_eval.py)，另引 [冻结判读表](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/g02_l2/g02l2_predictions.md:35) 和 [P2 评测台](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/p2_r27_bistatic_isac_clutter.py)。

### (i) 钢人、初始化与算力

- **补齐 `S6` 和已发表对手。** L790–803 的宽带投影本身是正确的。它与逐样点标量相位交换，因此在该支路只投影观测、再用原时间字典拟合等价于在投影子空间中拟合。四径条件下它仍是较弱的对照。补一个逐子载波硬投影，统一导频估计、循环前缀处理和保护带处理，并按投影后字典的实际秩消去增益。L846–860 又让 `S6` 在第 1 轮始终丢一维，而 `M` 随残余上行方差减小恢复那一维。冻结一个只在第 0 轮硬投影、反馈后恢复全空间的对照，或预先定义以残余干噪比决定是否恢复的规则。14 dB 低误帧率本身不能证明残余方差足够小，应记录 \(v_{\rm rem}\|\hat h_k\|^2/\hat\sigma^2\)。前次审计指出的 Idrees 距离域公共相位对照仍未接入。补上原方法的正常点和匹配接收流程，或明确当前结论仅比较教科书对照。 [前次 Step 7 审计](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/ext/sol_c2_step7_g01_g02_out.md:17)
- **统一预算口径。** L390–395、L524–529、L768–822 从零相位开始。`S6/M/Dw` 先做一次各向同性更新，再用剩下三次更新，逐轮起点会随各自调出的 `prior_reg` 而变。L838–864 的反馈轮上限为两次。L457–458、L644–645 允许提前停止，L765–766 允许旁路，所以实际次数不固定。L914–916、L979–986 是**初译一次、再反馈四轮，总共五次译码**，与 P2 一致。另有一处行为变更：若首轮回退到静态字典、相位状态为 `None`，P2 下一次给 `S4` 四次更新，L841–845 给两次。应冻结统一上限和提前停止规则，记录实际求解次数与每臂耗时，并纠正「原样复用」「等算力」表述。L1047–1059 还把 `U_clean` 的耗时算进了 `C`，须拆开。正式预算要覆盖调参、通信、检测和诊断，并落实预注册的 **7,200 核秒**停机约束，L1665–1669 目前只事后估算。
- **补齐 R1 边界规则。** L1013–1024、L1498–1536、L1848–1850 确实在共同开发帧上按 `FER + 0.05 × BER` 对 `S4/S6/M` 各调 `prior_reg`，网格与 `[4, 8] dB` 符合预注册。实现缺少 `GATES §1` 要求的边界扩网。应在开发集执行预定扩网规则、保存未舍入评分并明确平局处理。`S` 是通信开发分数选出的单一接收机，其感知表现不保证优于另一基线。冻结表可保留这一定义，同时应读出 `M` 对两条基线的检测差。 [GATES §1](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:6)

### (ii) 干净对照、虚警与判决

- **保留正确分支，修复误杀。** L1047–1058、L1292–1297 比较同帧 `U_clean/C_clean` 的门限绝对差，要求不超过 **0.30 dB**。P2 L279–282 的干净反事实只关闭杂波相噪，上行和目标相噪均保留。L1334–1341 在独立验证集对所有检测臂检查 **[0.025, 0.100]**，L1412–1463 的有效性优先级和有有限读数时的候选、杀、停放阈值与冻结表一致。**L1442–1444 额外把所有 `M=None` 且 `S` 有交点的情况判杀。** 本次用实际判决函数复现了 `M` 在第一个点已低于 10% 时仍返回 `KILL`。应区分门限低于网格、超出网格上界及有效穿越；只按已冻结的点差规则判杀，无法判定的情形按预先写清的边界规则处理。执行上也应先确认干净起跑线，再花检测和诊断的算力，并在开发集检查各竞争臂的干净曲线。当前 `C` 只调用 R1 获选的 `S`。
- **统一配对区间的门限定义。** L1256–1279 在同一信噪比点给各臂共用重抽样下标，各信噪比点独立，配对正确。点估计要求严格穿越，区间却从宽松函数取值，低端越界被压到网格左端，高端越界经 L1280–1289 被丢掉，最低只需剩 50/4,000 次。点估计和自助法应共用同一套穿越规则，记录两侧越界次数，并预先定义何时区间不可判。L1343–1386 对虚警标定样本与目标存在样本分别作跨臂配对重抽样，重估门限的公式正确。应在预注册写清用包含标定不确定性的区间作主判据、保留原始全精度统计量，并在预算内依据开发集的配对离散度锁定样本量。当前容许的实际虚警区间较宽，**通过有效性闸门只代表名义虚警校准成立，不能据此声称各臂实际虚警完全相等**。

### (iii) 真值和接收机输入

- **载荷等真值没有进入估计，但主实验用了真实支撑。** L225、L737–739、L859、L878–888 的噪声或干扰尺度来自观测。L756–763 只给 `U` 真相位，L807–811、L855–858 只给 `Dw` 真上行信道。L940 把真比特传入译码包装层，该层先完成译码，再用真比特计 `frame_err`，软回送仅取 `app_llr`。目标存在标志只传给帧生成器。应把真比特移到评分层，使命题可以从函数接口直接验证。相比之下，**L733 默认读取生成器的六条真实杂波时延，L1005–1010 也用它来构造求解器排列**。`estimate_clutter_delays_blind` 在 L670–688 确实只用观测和已知发射波形，L1130–1146 的真时延只计召回率。主结果应明确标为「已知杂波支撑、固定距离–多普勒单元检测」，或把所有主对比臂改为共用盲估支撑。L990 的目标模板来自 P2 L258–260 的固定真单元，`H0/H1` 共用该单元。两档相噪先验也是按仿真档匹配的硬件配置，应明确披露。 [译码包装层](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/r27_g_common.py:285)
- **`Dw` 的随机数重放对齐，方向归因未隔离。** L174–191 与 P2 L183–226 依次消耗编码比特、四个外围上行符号、十个感知符号及两次信道高斯抽样，顺序、形状和类型一致。独立的随机数生成器不会推进其他臂的流。但 L809、L857 代入的是完整真信道，同时改变了方向和范数，而 L279 的权重取决于范数。若继续把 `Dw−M` 称为方向损失，就应保留各轮估计幅度、只换成真单位方向。否则应改名为「真上行信道替换诊断」。它也没有白送实际的相噪后干扰协方差。

### (iv) 随机数流与种子

同一评估帧在各臂间配对正确。P2 L195–270 的目标增益在两个假设下都抽样，`H0/H1` 开关不会错开后续热噪声流。超循环前缀的杂波和目标使用带前史的连续线性延迟，L164–174、L245–263 没有循环回绕。按默认帧数展开种子后有**两处真实冲突**。

| 冲突 | 代码与范围 |
|---|---|
| 正式宏站 7 dB 通信 vs 旧 P2 虚警验证 | L1582–1585、L1849、L1895–1896 生成 `20920000 + 2 × 10000 + i`。旧 P2 以 `20340000 + 600000 + i` 验证虚警，220 帧。默认重叠 **`20940000–20940079`，80 个种子**。 |
| 冒烟宏站 4 dB 调参 vs 冒烟主档 3 dB 评估 | L1505–1508、L1582–1585、L1852–1855、L1895–1896 把两者放到同一个起点。默认重叠 **`20795000–20795003`，4 个种子**。 |

其余列出的新任务默认种子区间互斥，包括 `+500k/+600k/+700k` 和 `+800k/+850k`，与以 `20310000` 为根的旧 P1 复验也未见交叠。应更换两组冲突的种子分配，按实际网格和帧数在启动前断言全部区间互斥，并确保冒烟与正式运行写不同结果文件，L1840 当前共用默认路径。 [旧 P2 的检测种子生成](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/probes/p2_r27_bistatic_isac_clutter.py:915)

### (v) 数学、归一化与求解器

- **加权 VarPro 主式通过。** L274–317 的 \(W_k\) 与 \(W_k^2\) 对声明的秩一加白噪声模型成立。L346–354 的傅里叶变换酉归一化及 \(u_k^HX_k\) 共轭正确。L532–555 的 `A_w/Q_w`、L559–569 的残差伴随 `R_adj`、L596–617 的 `Z_B/Z_A/W_Q` 都对上同一个预白化目标。L629–634 对投影后曲率取实部，并补上 \(-\lambda P\phi\) 的先验恢复梯度。这里是 **Kaufman 近似的 Gauss–Newton 曲率**，残差正交性保证固定权重下的约化目标梯度正确。用两天线小矩阵直接构造雅可比，生产代码的 Gram 矩阵最大差 **\(4.4\times10^{-16}\)**，相位更新最大差 **\(2.2\times10^{-10}\)**。未发现主式符号、共轭或因子二错误。
- **把权重模型和归因写准。** L227–240 的单位模导频共轭、第二个导频符号的相位对齐、延迟窗岭回归归一化均正确，但 `eta` 是投影后的平均保留量，保护带功率含残杂波与相噪泄漏，不能认证为热噪声真值。L274–305 的 \(W\) 精确对应代码选定的块对角代理协方差。真实 P2 上行的收发相噪会混合子载波，循环前缀还与符号尾部相关。L556、L619 每步用加权残差重算有效先验强度，L410、L438 的各向同性臂则用另一残差尺度。因此要写成「固定该步权重与先验尺度的更新」，并记录逐轮有效正则。如果要把收益归因于空间权重本身，应做共用有效先验尺度的单因子对照，同时量第 0 轮上行损失。最终回到完整空间再消杂波也会投掉一部分上行，卡片的「零自吸收」没有由加权目标保证。
- **修掉雅可比诊断的零方向和缺键。** L1202–1206 直接访问 `r0_jacobian`，但 L765–766 提前走静态支路时键不存在。固定支撑还至少产生 **12 个数据零方向**，包括 9 个未被索引的发端边界样点、2 个常相位自由度，以及 1 个相反斜率。后者在两端分别加线性相位斜坡，合成后每条路径只多一个常相位，可被该径复增益吸收。小矩阵核对的斜率方向投影残差为 **\(7.6\times10^{-15}\)**。应显式排除未观测列，在已知不变方向的正交补上报秩与最小奇异值，并区分静态旁路、接受和被回退的拟合。当前 `drop_gauge=2` 的最小奇异值诊断不能回答相位还剩多少可辨信息。
- **保留完整线性系统，修正验证覆盖。** L109–132 的实数秩更新和 Woodbury 公式正确。L625–628 的 `H_band_pre` 在截带前与真实矩阵相差半正定项，但 L112–116 截去稠密先验的远端元素后，正定性没有原注释所称的保证。L139–162 的曲率检查和稠密回退仍解完整 `H_full`。小矩阵求解的相对残差为 **\(9.1\times10^{-17}\)**。须修正文档，把预条件失败和稠密回退次数纳入计时，缩小 L157 的异常捕获范围，并用真实残差校验收敛。L1816–1824 宣称比较快速解与稠密解，实际只求了稠密解并检查正定性。补上直接比较，同时覆盖零权重退回各向同性及秩亏硬投影这两个边界。

本次只读审查只执行了种子集合枚举、冻结判决的边界反例和独立的小矩阵核对，没有生成 P2 帧、运行 smoke 或启动 L2。本地 Git 状态也显示两份 L2 文件尚未跟踪，因此这里核对的是**磁盘上的预注册文本**，无法确认它已按要求冻结提交。