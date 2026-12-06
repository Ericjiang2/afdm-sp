# 请求 · p25g_hist · 单频点 Sang 换长历史窗

- 发起：runner f（Fable），2026-12-05 21:54。卡 `I-20261205-f01`。状态：**可发**；依赖 p25b_mix 的 `data` 阶段（用它的缓存）。优先级：p25c_ad 之后，与 p25b_mix 并列，在 p25d_long 之前。
- 结果交回：`ideas/r25/probes/p25g_hist/DONE.md`。
- 性质：诊断，只用 p25a 的训练种子和调参种子（96 + 24 条），不碰任何测试种子。

## 目的

p25a 比的是"估谱用 200 ms 的经典预测器"对"只看 40 ms 的网络"。两条已有记录（没有新运行）：

1. p25a 的经典臂在调参块上按统计窗拆开（`p25a_classical_v90.json` 的 `tuning_all`，每个窗取最好的谱宽和 α），90 km/h：

   | 统计窗 | 20 ms | 40 ms | 80 ms | 120 ms | 160 ms | 200 ms |
   |---|---|---|---|---|---|---|
   | `ESTn@120` 调参速率（bit/s/Hz） | 1.67 | 2.55 | 3.01 | 3.12 | 3.15 | 3.16 |

   同一个调参块上，`sang1f`（历史窗 40 ms）是 3.05，`sangF`（40 ms）是 2.89。窗一样长（40 ms）时网络领先 0.33–0.49 bit/s/Hz；车速盲的经典臂要到 120 ms 才超过 `sang1f`。
2. 第 19 轮给 Sang 选历史窗时（`p15_sang_v90_track.json`），120 ms 和 80 ms 只配了"不归一 + MSE"的配方，分别在 420 步和 1050 步被淘汰（80 ms 那个在 1050 步是 3.005，入选配方是 3.023，差 0.018）。入选的 40 ms 用的是"宽带收缩 + 归一 + NMSE"。"长历史 × 这个配方"这一格从没训过。

本请求补这一格：`sang1f` 的入选配方换成 120 ms 和 200 ms 的历史窗，看它是不是变好。

## 臂（90 km/h，`trial=0`，恒定学习率 5e-4，各 4200 步，每 210 步评一次）

`sang1f_h120`、`sang1f_h200`、`sang1f_h40`（参照，即 p25a 的配置）。三者只差历史窗。

## 命令

脚本 `ideas/r25/probes/p25d_long/p25d_long.py`（与 p25d 共用；**Fable 写的，没有运行过**；冒烟规则同 p25b）。

```
# 冒烟
python -B $R/code/p25d_long.py train --smoke --arms sang1f_h120 sang1f_h200 sang1f_h40 --cache $R/smoke_cache --author $R/author/train_code --work $R/smoke_work_g --out $R/smoke_g.json
# 正式（tmux g_funnel_f_r25_p25g，bash -lc 'conda activate AFDM && ...'）
/usr/bin/time -f "TIME train wall=%e user=%U sys=%S" timeout 55m \
  python -B $R/code/p25d_long.py train --arms sang1f_h120 sang1f_h200 sang1f_h40 \
    --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small \
    --author $R/author/train_code --work $R/work_g --out $R/out/p25g_hist.json
python -B $R/code/p25d_long.py readout --out $R/out/p25g_hist.json | tee $R/out/p25g_hist_readout.txt
```

## 种子

训练 46100–46195，调参 45700–45723。冒烟 8171、8172。

## 资源上限

`timeout 55m`（1 个 GPU 进程，显存 23%）：≤ 0.92 GPU 小时、约 1.1 核时；不生成数据。估约 45 分钟（长历史每步慢一些，没有实测）。结果每训完一臂写一次，超时只读已完成的臂；`sang1f_h40` 排最后，它缺了可以用 p25d 的 `sang1f_const` 或 p25b 的 `sang1f`（同配置同种子）顶替。合计 **≤ 1 GPU 小时、≤ 1.5 核时**。

## 各种结局意味着什么

记 `d` = 长历史臂（两者较好的）减 `sang1f_h40` 的调参速率，取 4200 步处末 3 个检查点均值。

- `d ≥ +0.05 bit/s/Hz`（约 0.17 dB）：历史窗是第一位的轴。p24、p25a 里"经典减 `sang1f`"的读数（+0.77、+0.72 dB）有一部分是历史窗没给够；配满搜索里所有 Sang 候选（含 `sang1f*`）的历史窗扫到 200 ms。
- `|d| < 0.03`：对单频点网络，历史窗不是差距的来源（与第 19 轮一致）；时延域版本另看 p25c 的 `sangAD_h120 − sangAD_h40`。
- `d ≤ −0.05`：看训练损失。训练损失也更高 → 长历史学得慢，4200 步不够下结论，留给配满阶段；训练损失更低而调参更差 → 小数据过拟合，不给结论。

## 跑前预测（Fable，写于看到任何本轮诊断结果之前）

- `d ≥ +0.05`：0.5；`|d| < 0.03`：0.25；`d ≤ −0.05`：0.15。
- 两个长历史臂里 200 ms 比 120 ms 好（≥ 0.02）：0.35。

## DONE.md 要交回的内容

`readout` 原样输出；三臂曲线；步/秒；`TIME` 行与核时、GPU 墙钟；种子；md5；冒烟时对脚本的改动。

## 补充（21:57，运行前）

各臂的最佳检查点**保留**，sha256 和远程路径记进 DONE.md（`p25f_afortiori` 要从全部留存检查点里挑调参最好的一个）。
