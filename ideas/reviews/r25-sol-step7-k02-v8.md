上轮阻塞项尚未关闭。加锁前已校验 23 种方法的键集合和离散取值，Case G 也覆盖了把 288 帧截成 100 帧的情形。但样本数只用 `len()` 检查首维，`288 × 2` 的二值数组仍可通过，复算虚警率时会把 576 个值全算进去。应校验三个样本量对应的精确一维形状，并补上嵌套数组的回归用例。 [样本校验](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:2051) · [Case G](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/l2_k02.py:2176)

静态核对未发现其他回归。现有冒烟日志记录退出码为 0，本轮未运行仿真。 [冒烟日志](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-k/00_Inbox/AFDM-channel-estimation/ideas/l2/smoke_k02.log:55)

AUDIT_VERDICT: BLOCK_FOR_FIX