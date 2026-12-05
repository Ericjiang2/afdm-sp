**NOT READY。v5 还有两个阻断项：#4 论文正常点未对齐，#5 `rho0=1.50` 的分裂对照未达到收敛条件。** 暂停启动 50 帧留出实验。

### 阻断项

1. **#4 论文正常点。** 预检中的论文对照达到平均符号错误率 `3.25×10⁻⁵ ≤ 10⁻⁴`，但角度 Fisher 信息矩阵的迹为 `3.92×10⁸`。论文图 2 的纵轴范围约为 `3.0×10⁷–6.5×10⁷`，该读数约是图上限的 **6 倍**。代码用 `[10⁶, 10⁹]` 放行，因此 `fig2_scale_and_sep_ok=True` 无法支持文档写的 `∼10⁷`。更直接的是，预检给论文对照 **60 轮**，主实验只给 **50 轮**。我在本地用同一个预检种子 `600` 复跑，50 轮的符号错误率为 `3.56×10⁻⁴`，60 轮为 `4.63×10⁻⁵`，两者分处门槛两侧。放行需要用主实验实际采用的预算通过误差率检查，并按与图 2 一致的指标口径验证量级。 [论文图 2](https://arxiv.org/pdf/2609.36745v1#page=4) · [预检判据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1286) · [主实验预算](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1687)
2. **#5 分裂对照收敛。** 频域子问题已经加入加速投影梯度法的 `10⁻⁴` 驻点检查和步数上限统计。外层仍未达标。`rho0=1.50` 对照在开发摘要中，每帧最差符号残差的中位数为 `3.97×10⁻³`，高于 `10⁻³` 停止阈值。本地跟踪开发种子 `1000`，有一个符号跑满 **30 轮**，残差仍为 `3.76×10⁻³`，最终时域约束违约为 `2.86×10⁻²`。此外，代码记录的是最后一轮的残差，实际返回的是历轮最佳可行波形。该残差只能说明最后一轮迭代的状态。`converged` 标签和预注册中的 `r_med < 0.01` 都无法关闭这一项。 [外层退出与返回逻辑](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:713) · [开发摘要](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/out_g10/dev_summary_g10.json:342)

### 已关闭的两项与文档差异

- **#6 单比特翻转的零容差比较已通过。** 我用 v4 和 v5 的原始翻转分支重放同一个合成边界例。v4 在违约略高于 `10⁻⁹` 时停止，v5 接受损失严格下降的一次翻转并达到可行。文档仍需把“严格局部极小”改为“没有单比特翻转能严格降低损失”。我用等损失邻点复现了同一个证书标签。代码注释也仍写着旧的相对容差。 [翻转分支](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:917)
- **§4 置信区间半宽公式已通过。** 冻结代码用 `0.25 × (点估计 − 0.50)`，十帧开发主判决完整复算为 `True`。五个对照中最接近上限的半宽比例是 `0.242968 ≤ 0.25`。上一轮 `+0.510 dB`、半宽 `0.112 dB` 的反例现已被拒绝，半宽恰等于上限的合成例通过。另有一处边界措辞差异，代码和预注册正文使用 `> +0.50 dB`，文档首页和代码说明仍使用 `≥`。两种写法只在点估计恰为 `+0.50 dB` 且半宽为零时产生不同结果。 [正式闸门](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:28) · [主判决实现](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1610)

另有一处预注册顺序描述需要改正。文档称预检在任何提前退出前运行，实际入口会先拒绝无效的开发摘要，然后才运行预检。留出帧的生成仍在两道检查之后。 [预注册](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/PREDICTIONS_I-20261205-g10.md:12) · [留出入口](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r24/l2_I-20261205-g10.py:1785)

已核对提交 `ac14dddb3` 的脚本校验值和仓库中的完整开发摘要。本地复跑使用预检种子、开发种子及合成输入，未生成留出帧。