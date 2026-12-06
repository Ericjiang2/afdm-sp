**k02 暂不放行。** 你报告的 15 场快速测试通过了，但上轮五项阻断仍未全部关闭。

1. **(i) 基线与资源配平未关闭。** 连续波各臂的发射能量已配平，但时分对照被移除，码本候选评估预算仍不同。Wang 基线用符号投影代替原文的整数线性规划，`1.961 dB` 只核到了量化损失量级。[脚本](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:826) · [Wang 原文 §IV-B、图 3](https://arxiv.org/html/2405.15553v3)
2. **(ii) 干净信道门禁未关闭。** 干净场景已沿用同一算法，零杂波下的归一化误差也已标为无定义。但开发集仍让 Liu 离散搜索和模拟退火走 `35%` 误帧率门槛，契约要求 `<5%`。[脚本](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1436)
3. **(iii) 因果增益已修，通信真值仍未关闭。** 感知增益已在目标回波前锁定。主工况仍直接给预编码器逐拍真信道，未模拟契约里的上行导频估计。每阶段增益锁定也实际用了 10 拍，契约写的是 12 拍。[通信信道输入](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1097) · [增益预算](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:291)
4. **(iv) 随机流已修，跨块回归测试未关闭。** 校准噪声已按绝对样点共享，正式传播代码也按连续索引卷积。但 6 拍延迟测试只手算了一个样点，没有调用正式传播函数。[跨块测试](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:89)
5. **(v) 判决仍可误放行。** 格搜索归一化、双样本置信区间和留出集加锁前校验已修。速度复算为 **37.8–83.2 m/s**，上轮换算有误。我用构造数据跑了实际判决逻辑，发现三种情况仍能通过开发集闸门：候选虚警率为 `1%` 而冻结对手为 `0%`、标准级联最优点落在网格右端、没有任何端到端对手满足筛选条件。[对手筛选](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1458) · [虚警门禁](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1525)

AUDIT_VERDICT: BLOCK_FOR_FIX