# 请求 · p25r_repro · 复现 Sang 原图一个正常点

- 发起：runner f（Fable），2026-12-05 21:40。卡 `I-20261205-f01`。状态：**待 Eric 批，不发**。原因：要从清华云盘下载作者的数据集和权重，体积未知。
- 结果交回：`ideas/r25/probes/p25r_repro/DONE.md`。

## 目的

GATES §5 红线："原图正常点要先复现对上"。卡片复活条件 (1) 的后半句。第 19 轮起所有 Sang 读数都是把作者模型迁到本台轨迹上重训的，并且用本台的 RK4 适配器替掉了 `torchdiffeq`；原图一个点都没复现过。

它管两件事：
- 卡若在最终比较里判"经典仍胜"，没有这一项就不能进 A 候选（红线）。
- 适配器若有错，第 19–25 轮的 Sang 各臂都偏弱，配满阶段约 5 个 GPU 小时会白花。所以我建议**先批它、先跑它**，它本身只要评估、不要训练。判"网络追平"时不需要它：适配器若偏弱，修好只会让网络更强，杀卡的结论不变。

## 内容

1. 先只列目录、报体积，不下载：`https://cloud.tsinghua.edu.cn/d/b369c2aab6b445e7a067/` 下的 `checkpoint.zip`、`3GPP_dataset.zip`。合计 > 20 GB 就停下再问 Eric。
2. 下载到 `/data/guoyikun/tmp/funnel_f_r25/p25r/`，记 md5。作者代码仍钉在 `80fe38f7036b152385bb4b77564773d8d3066d38`。
3. 正常点取原文图 6/7 的一格：CT-Transformer、切比雪夫图样、60 km/h（作者命令 `eval_code/Fig67_pilot_pattern_deep_learning_model/`：`python eval_ODE.py --model_name CT_Transformer --UE_velocity 60kmh --intepolate_pilot_method chebyshev --result_idx r39`）。
4. 跑两遍评估：(a) 用本台的 RK4 适配器（`p15_sang_model.py` 里替换 `torchdiffeq` 的那一段，和所有既往运行一致）；(b) 只有 (a) 对不上时，再在 AFDM 环境里 `pip install torchdiffeq` 用作者原路径跑（项目规则允许在该环境装包；装之前在 DONE.md 记一笔）。
5. 目标值从原文图 6/7 读（仓库 `pictures/Fig6.png`、`Fig7.png` 或论文正文），由执行助手和 Fable 各读一次，差 > 0.3 dB 就再读。按作者的画图脚本 `print_results_Fig67.m`，这一格是一条曲线：NMSE（dB）对预测时刻 5–40 ms 共 8 个点，60 km/h 那张图的纵轴范围是 −8 到 1 dB。我这次没能打开原文（链接 403）也没能取到图片，8 个目标值此刻是空的，由执行助手填。

## 通过和失败各意味着什么

- (a) 的 8 个 NMSE 与图上读数逐点相差 ≤ 0.5 dB：**红线满足**，适配器在作者权重上成立。
- (a) 对不上、(b) 对得上：适配器有错。第 19–25 轮所有 Sang 读数作废重跑，配满阶段暂停，先修适配器。
- (a)、(b) 都对不上：按 FUNNEL 记"锚点不可用"（原文设定没写清或权重与图不符），卡不能凭这个锚点进 A；交 Eric 定换锚点还是放弃。

## 种子

不涉及本台轨迹种子；用作者测试集原样。

## 资源上限

下载：体积待报。评估：`timeout 20m`，≤ 0.33 GPU 小时、≤ 1 核时。不训练。

## 我没核实的

- 云盘里两个压缩包的体积、测试集的文件格式。
- 作者评估脚本的求解器：我看了 `eval_code/Fig67_pilot_pattern_deep_learning_model/configs/ct_transformer_parameters_setup.py`，默认 `dec_method = rk4`，与本台适配器的定步长 RK4 是同一种；评估命令行有没有另外覆盖它，由执行助手核对。同一文件里 `dec_ctsa` 默认是 `True`、`instance_norm` 默认 `without`，适配器要照这组默认值建模型。
