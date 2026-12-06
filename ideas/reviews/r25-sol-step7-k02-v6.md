**暂不放行。四项中三项通过，留出集入口仍未独立复算完整的开发集闸门。**

- **折半搜索与求解统计通过。** 零矩阵捷径只用于真值参考方法。候选方法和两条消融的数据码本各评估 1,048,576 个候选。整数规划的最优性差距先汇集各场景的有效求解，再取第 95 百分位。[码本预算](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1596) · [求解汇总](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1787)
- **干净工况通过。** 脚本逐工况打印并断言误帧率。已有日志显示，四个工况各测 16 个码字，21 条非 SQUID 方法均为零误帧，两条 SQUID 基线的最高误帧率为 31.25%，低于 50% 门槛。[实跑日志](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/smoke_k02.log:2)
- **开发集闸门未关闭。** 加锁前会按开发集表重算两组对手 ID，但摘要丢弃了逐场景数据。入口仍信任已填写的置信区间和通过标记，也未核验 C2 三条比较臂的合并虚警率。只因某条消融虚警率为零而失败的开发集，改写摘要中的通过标记后仍可获准进入留出集。应保留逐场景数据，并在加锁前用同一判决函数重算完整闸门。[正式判决](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1919) · [预锁校验](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:2022)
- **一比特噪声与带宽通过。** 接收端固定以单位噪声方差归一化，不从量化前样本估噪。代码、契约和卡片的 `64 × 30 kHz = 1.92 MHz` 一致。另有一处文档差异，弱导频切片在契约写作 `−18 dB`，代码和卡片均为 `14 dB`。[噪声分支](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:1558) · [契约](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/PREDICTIONS_k02.md:16) · [卡片](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261206-k02.md:46)

本次只读核对了代码与已有日志，未运行仿真。所查改动中未发现新增的真值泄漏、基线限损或预算不对称。

AUDIT_VERDICT: BLOCK_FOR_FIX