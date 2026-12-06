**Level 2。** Shi 已用非均匀导频估计角度–时延域多普勒分量并预测下行信道，Cohere 已公开从非负谱权重构造协方差并做 Wiener 预测，但本轮未找到单一来源用**成对短时差的观测乘积拟合逐波束功率谱，再做 Wiener 预测和下行预编码**。[Shi，期刊全文](https://www.researchgate.net/publication/370822050_Channel_prediction_based_on_non-uniform_pilot_pattern_for_mobile_massive_MIMO_scenarios) · [Cohere，专利全文](https://patents.google.com/patent/WO2020142520A1/en)

### 1. Sang 原文

- **均匀和非均匀都跑了。** 图 6、7 的基线是门控循环网络（GRU）、标准 Transformer、神经常微分方程（Neural ODE）和潜变量常微分方程（Latent ODE）。四者都在均匀和 Chebyshev 非均匀图样上比较，图 9 也用非均匀图样在射线追踪信道上比较这四者。ODE-Former 只进入表 X 的参数量和算量比较。 [Sang，期刊全文，图 6–9、表 X](https://eprints.soton.ac.uk/510410/2/TWC2026-Feb.pdf#page=13)
- **图中没有经典统计预测基线，因此没有可报的经典基线差值。** Wiener、线性最小均方误差（LMMSE）、自回归、Kalman 和 Prony 角度–时延预测均未进入上述对比。作者在备注 3 说明，Chebyshev 图样的最优性依赖多普勒主导和速度相对稳定，散射快速变化或速度突变时可能失效。表 X 也指出连续时间注意力提高了算量。 [Sang，期刊全文，备注 3、§V](https://eprints.soton.ac.uk/510410/2/TWC2026-Feb.pdf#page=6)

### 2. 最接近的六项

- **Shi–Wang–Jiang** 用非均匀导频恢复每个角度–时延格的稀疏**复振幅**并外推，也测试了 Hankel 矩阵补全。两者在混叠场景中胜过使用均匀导频的神经基线，但预测机制没有用二阶功率谱加 Wiener，比较也跨了导频图样。 [10.23919/JCN.2023.000010，全文](https://www.researchgate.net/publication/370822050_Channel_prediction_based_on_non-uniform_pilot_pattern_for_mobile_massive_MIMO_scenarios)
- **Cohere** 用实测信道和最大似然拟合非负角度–时延–多普勒权重，再以协方差预测时分双工下行并预编码。其调度实例用连续子帧，未给出短时差乘积解混叠。 [WO2020142520A1，专利全文](https://patents.google.com/patent/WO2020142520A1/en)
- **Lexa–Davies–Thompson** 用周期性非均匀采样的交叉相关和非负最小二乘恢复功率谱，给出可辨识条件。研究止于估谱。 [arXiv:1110.2722，全文](https://arxiv.org/pdf/1110.2722)
- **Ibing** 用可能非均匀的反馈时刻和终端估计的相关性做 Wiener 预测，目标是量化后的下行链路质量，未从同一组上行短间隔导频逐波束估谱。 [博士论文 §7.3，全文](https://www.ce.cit.tum.de/fileadmin/w00cgn/lti/pdf/Dissertationen/1072003.pdf#page=144)
- **Torres–Warde** 用交错雷达脉冲估计两个时差的自相关，用于多普勒速度解混叠，未做未来信道预测。 [10.1175/JTECH-D-16-0071.1，全文](https://repository.library.noaa.gov/view/noaa/32317/noaa_32317_DS1.pdf)
- **Kim 等** 的向量 Kalman 在部分条件下追平或超过多层感知机，未测试多普勒混叠。结合 Shi 的跨图样对比，本轮未找到在**同一导频图样**下证明二阶预测器在混叠场景中追平或超过神经预测器的论文。 [arXiv:2009.09967，全文，图 8–11](https://arxiv.org/pdf/2009.09967) · [Shi，全文，图 5–6](https://www.researchgate.net/publication/370822050_Channel_prediction_based_on_non-uniform_pilot_pattern_for_mobile_massive_MIMO_scenarios)

**卡片里的“无混叠”需要收窄。** 按卡片参数，3.5 GHz、90 km/h 对应约 ±292 Hz，1 ms 足以消除这个频带内**单个频率**的相位回绕歧义。整个功率谱能否从有限个时差恢复，还取决于时差集合和谱模型的可辨识性。 [Sang，全文，式 3](https://eprints.soton.ac.uk/510410/2/TWC2026-Feb.pdf#page=3) · [Lexa 等，全文，§3](https://arxiv.org/pdf/1110.2722)

### 4. 最强反对意见与一个对照

**等导频数量仍可能把导频时刻的收益算给预测器。** Sang 的图 6–7 已显示，改变图样本身就能显著改变同一预测器在混叠区的表现。做一次交叉对照，在独立留出的实测轨迹上，让两种预测器都跑成对图样和 Sang 的 Chebyshev 图样，每个图样给两者完全相同的带噪导频、历史窗口和预测时刻，接同一个正则化零迫预编码器。Transformer 按图样重训，Wiener 只用预测时刻之前的数据估谱。报告**每种图样内**按轨迹配对的等效信号与干扰加噪声比（SINR）差值及区间。 headline 的 0.5–0.7 dB 应由这个图样内差值支撑。 [Sang，全文，图 6–7](https://eprints.soton.ac.uk/510410/2/TWC2026-Feb.pdf#page=13)
