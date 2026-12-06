# 请求 · p25d_long · 单频点 Sang 训到头了没有

- 发起：runner f（Fable），2026-12-05 21:39。卡 `I-20261205-f01`。状态：**可发**，优先级排在 p25b_mix、p25c_ad 之后；依赖 p25b 的 `data` 阶段（用它的缓存）。GPU 忙就排队，不要挤掉前两个。
- 结果交回：`ideas/r25/probes/p25d_long/DONE.md`。
- 性质：诊断，只用 p25a 的训练种子和调参种子（与 p25b 相同的 96 + 24 条），不碰任何测试种子。

## 目的

GATES §1 要求学习类对手"训到验证曲线走平"。p25a 的走平规则是"最后 630 步里最佳调参速率上升 ≤ 0.03 bit/s/Hz"，这道门太松：0.03 bit/s/Hz 每 630 步约合 0.1 dB，照这个斜率再训 3000 步能多出约 0.5 dB，和主判据的尺寸一样大。p25a 的存档曲线也显示没到头：`sang1f` 的最佳调参速率在最后 2100 步里，90 km/h 涨了 0.056，60 km/h 涨了 0.13 bit/s/Hz（约 0.4 dB）；全程用恒定学习率 5e-4，没有衰减（原文同样是恒定 5e-4，但训 300 个 epoch）。

本请求量一个下界：同一个 `sang1f`、同一份小数据，从 2100 步训到 8400 步，能多出多少；学习率衰减有没有用。小数据（96 条轨迹，8400 步约合每个样本过 29 遍）只会低估收益，所以"涨了"可以信，"没涨"要看是不是过拟合。

## 臂（90 km/h，`sang1f` 的 p25a 配置，`trial=0`，各 8400 步，每 210 步评一次）

| 臂 | 学习率 |
|---|---|
| `sang1f_decay` | 0–4200 步 5e-4，4200–6300 步 1.5e-4，6300–8400 步 4.5e-5 |
| `sang1f_const` | 全程 5e-4 |

实现：`p15.fit` 分段调用；段与段之间只改优化器检查点里存的学习率。

## 命令

脚本 `ideas/r25/probes/p25d_long/p25d_long.py`（**Fable 写的，没有运行过**，只做过语法检查；冒烟规则同 p25b：可修实现错误，不改设计，改动写进 DONE.md）。布置同 p25b，另把本脚本放进 `$R/code/`，`P25B_DIR=$R/code`。

```
# 冒烟（用 p25b 冒烟留下的 $R/smoke_cache）
python -B $R/code/p25d_long.py train --smoke --arms sang1f_decay sang1f_const --cache $R/smoke_cache --author $R/author/train_code --work $R/smoke_work_d --out $R/smoke_d.json
# 正式（tmux g_funnel_f_r25_p25d，bash -lc 'conda activate AFDM && ...'）
/usr/bin/time -f "TIME train wall=%e user=%U sys=%S" timeout 55m \
  python -B $R/code/p25d_long.py train --arms sang1f_decay sang1f_const \
    --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small \
    --author $R/author/train_code --work $R/work_d --out $R/out/p25d_long.json
python -B $R/code/p25d_long.py readout --out $R/out/p25d_long.json | tee $R/out/p25d_long_readout.txt
```

## 种子

训练 46100–46195，调参 45700–45723。冒烟 8171、8172。

## 资源上限

`timeout 55m`（1 个 GPU 进程，显存 23%）：≤ 0.92 GPU 小时、约 1.1 核时；不生成数据。按 0.18 s/步估约 50 分钟，贴着上限：结果每训完一臂写一次，超时就只读已完成的臂（`sang1f_decay` 排在前面）。合计 **≤ 1 GPU 小时、≤ 1.5 核时**。

## 各种结局意味着什么

记 `g` = `sang1f_decay` 在 8400 步与 2100 步的调参速率之差（各取末 3 个检查点均值）。

- `g ≥ +0.10 bit/s/Hz`（约 0.35 dB）且调参 NMSE 不高于训练损失 0.05 以上：**没训到头成立**。p25a 和第 19 轮的 Sang 各臂都被低估了，配满标准里的走平规则按严的写（见 `fable_f01_equip.md` 的 G2），决赛选手至少训 8400 步并带学习率衰减。
- `g < +0.05` 且训练损失继续降、调参 NMSE 回升（差距 > 0.05）：小数据过拟合，**本请求对"训没训到头"不给结论**，留给配满阶段在 576 条轨迹上量（G2、G4）。
- `g < +0.05` 且训练损失也不降：2100–4200 步已经到头，走平规则可以按 4200 步的量级定预算。
- `sang1f_decay − sang1f_const`（8400 步）≥ +0.03：学习率衰减进入配满方案的固定训练日程；否则用恒定学习率。

## 跑前预测（Fable，写于看到任何 p25b / p25c / p25d 结果之前）

- `g ≥ +0.10`：0.5；`g` 落在 +0.05 到 +0.10：0.25。
- 出现过拟合特征（8400 步时调参 NMSE 比训练损失高 0.05 以上）：0.4。
- 衰减比恒定好 ≥ 0.03（8400 步）：0.6。

## DONE.md 要交回的内容

`readout` 原样输出；两臂曲线；步/秒；`TIME` 行与核时、GPU 墙钟；种子；md5；冒烟时对脚本的改动。

## 补充（21:57，运行前）

各臂的最佳检查点**保留**，sha256 和远程路径记进 DONE.md（`p25f_afortiori` 要从全部留存检查点里挑调参最好的一个）。
