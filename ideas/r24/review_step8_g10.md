**[STRICT KILL — DO NOT RE-RUN]**

50 帧留出结果的统计量可以从仓库里的逐帧记录复算。冻结判决仍是 `PASS_PRIMARY=False`。v6 没有复现 Huang 原图的正常工作点，而且其余通过项也未达到 §5 要求的两倍余量。这两点各自足以否决「差一点」交接。 [闸门 §4–§5](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:28)

### Part A · v6 复核

- **#4 只修了预算。** 预检和主赛已统一为 60 轮，预检符号错误率为 `3.25×10⁻⁵`。我独立穷举了 65,536 个单比特向量，确认 v6 的纯感知参考值及 `0.537` 比值。Huang 图 2 在相近误码率的对应比值约为 `0.81`。统一阵列归一化会在这个比值里抵消，解释不了差距。代码用 `[0.45, 1.00]` 放行，原图复现红线仍未满足。 [Huang 图 2](https://arxiv.org/pdf/2609.36745v1#page=4) · [预检判据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1358)
- **#5 修了终步返回，收敛结论仍需限定。** `rho0=10` 在 50 帧均达到预定残差和可行性条件。`rho0=5` 有 3 帧耗尽外层预算并失去可行性，最大终步残差为 `2.25×10⁻³`。这 3 帧已排除在 47 对共同可行样本之外。三处旧措辞均已实质修正，分别是单比特翻转证书、`> +0.50 dB` 边界和入口顺序。入口文档仍把开发摘要校验失败写成 `ValueError`，实际抛出 `RuntimeError`。 [终步返回](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:735) · [预注册](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/PREDICTIONS_I-20261205-g10.md:9)

### Beat 1 · 最强淘汰理由

Huang 已有同一离散约束和投影次梯度框架，Tang 已有多目标调和目标，Wu 已有量化约束的连续罚模型。剩余主张集中在多载波硬约束下，正违约修复与无分裂候选生成的组合收益。帧间累积单独只贡献 `+0.125 dB`，最弱目标的区间跨零。传统算力账本缺等精度对照，换性能账本是一次须由 Eric 确认的收窄。范围读数按冻结规则跳过，因此 §4 要求的参数范围尚无留出证据。 [Huang](https://arxiv.org/html/2609.36745v1#S3) · [Tang](https://arxiv.org/html/2501.07270) · [Wu](https://arxiv.org/html/2403.06185#S3) · [账本规则](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md:54)

### Beat 2 · 裁决

- **统计复算通过，跨环境复现有差异。** 冻结脚本校验值吻合。从逐帧记录按种子配对，重算的 168 个统计条目与归档一致。最强无分裂对照的 41 对共同可行帧给出 `+0.969 dB [0.873, 1.059]`、`1.41×`。但本机抽验的两帧上，该对照的可行标签均与服务器记录相反。共享初始化从两个等奇异值的方向中取一个做量化，方向选择可随数值库改变。服务器原环境的逐帧结果和计时未独立复现。 [逐帧归档](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/out_g10/summary_I-20261205-g10.json) · [共享初始化](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:363)
- **§5 只满足距离条件。** `41/45` 距门槛 `8.89%`，但该对照的置信区间半宽仅有 `1.26×` 余量，两条早停分裂对照也只有约 `1.90×`。此外，代码在少于 45 对时把无分裂对照排除出速度准入，预注册漏写了这一条件。它的速度下界仍有 `1.37×`，所以补算这项也不会改变冻结判决。改用全 50 帧四轴判据会改变主判据，换种子和补范围读数都无法让本轮取得 §5 资格。 [判决代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1661)