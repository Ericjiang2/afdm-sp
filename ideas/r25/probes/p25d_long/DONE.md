# DONE · p25d_long

status: ok

请求 `ideas/r25/requests/p25d_long.md`（README commit 4bd49c0c6）。脚本 `p25d_long.py`（Fable 写，与 p25g 共用；执行助手改动见下），启动器 `run_d.sh`（本目录）。

## 读数（`readout` 原样输出）

```
== sang1f_decay  best_rate=3.1148 at step 8190  8.05 step/s
  up to step  2100: tune_nmse 0.4695  tune_rate 2.9522  train_loss 0.4706  gap(tune-train) -0.0011
  up to step  4200: tune_nmse 0.4519  tune_rate 3.0175  train_loss 0.4564  gap(tune-train) -0.0046
  up to step  6300: tune_nmse 0.4393  tune_rate 3.0892  train_loss 0.4220  gap(tune-train) +0.0173
  up to step  8400: tune_nmse 0.4347  tune_rate 3.1106  train_loss 0.4234  gap(tune-train) +0.0113
== sang1f_const  best_rate=3.0758 at step 7140  8.00 step/s
  up to step  2100: tune_nmse 0.4695  tune_rate 2.9522  train_loss 0.4706  gap(tune-train) -0.0011
  up to step  4200: tune_nmse 0.4519  tune_rate 3.0175  train_loss 0.4564  gap(tune-train) -0.0046
  up to step  6300: tune_nmse 0.4444  tune_rate 3.0571  train_loss 0.4266  gap(tune-train) +0.0178
  up to step  8400: tune_nmse 0.4464  tune_rate 3.0528  train_loss 0.4223  gap(tune-train) +0.0241
sang1f_decay: rate gain 2100->8400 +0.1584, 4200->8400 +0.0930 bit/s/Hz
sang1f_const: rate gain 2100->8400 +0.1006, 4200->8400 +0.0353 bit/s/Hz
decay - const at 8400: rate +0.0578
```

- 请求定义的 `g`（`sang1f_decay` 8400 步与 2100 步调参速率之差，各取末 3 个检查点）= **+0.1584 bit/s/Hz**。8400 步处 `调参 NMSE − 训练损失` = +0.0113（`sang1f_decay`）、+0.0241（`sang1f_const`）。
- `sang1f_decay − sang1f_const`（8400 步）= +0.0578。
- 两臂前 4200 步逐位相同（同一段调用、同种子），与 p25b `sang1f` 前 2100 步、p25g `sang1f_h40` 前 4200 步一致。

## 曲线（步：训练损失 / 调参 NMSE / 调参速率；完整见 JSON `arms.*.trace`）

| 步 | sang1f_decay | sang1f_const |
|---|---|---|
| 2100 | 0.4661 / 0.4669 / 2.9600 | 同左 |
| 4200 | 0.4516 / 0.4508 / 3.0109 | 同左 |
| 6300 | 0.4028 / 0.4379 / 3.0954 | 0.4075 / 0.4432 / 3.0578 |
| 7980 | 0.4159 / 0.4342 / 3.1120 | 0.4165 / 0.4491 / 3.0447 |
| 8190 | 0.4355 / 0.4339 / 3.1148 | 0.4322 / 0.4451 / 3.0709 |
| 8400 | 0.4188 / 0.4359 / 3.1050 | 0.4180 / 0.4448 / 3.0429 |

| 臂 | 训练秒 | 步/秒 | 最佳步 | 最佳调参速率 | 学习率日程 |
|---|---|---|---|---|---|
| sang1f_decay | 1044 | 8.05 | 8190 | 3.1148 | 0–4200 5e-4；4200–6300 1.5e-4；6300–8400 4.5e-5 |
| sang1f_const | 1049 | 8.00 | 7140 | 3.0758 | 三段均 5e-4 |

## 命令

```
tmux new -d -s g_funnel_f_r25_p25d "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25b/code/run_d.sh'"
# run_d.sh: timeout 55m p25d_long.py train --arms sang1f_decay sang1f_const --cache .../cache_v90small \
#             --author $R/author/train_code --work $R/work_d --out $R/out/p25d_long.json
#           p25d_long.py readout --out $R/out/p25d_long.json
```

按请求排在 p25b、p25c 之后：p25c 结束（16:22:44 UTC）后启动，运行期间 GPU 上只有它。

## 种子

训练 46100–46195（96），调参 45700–45723（24），取自 JSON `_config`。冒烟 8171、8172。

## 资源

`TIME train wall=2102.02 user=2095.03 sys=6.56` → 0.58 核时（上限 1.5）；GPU 墙钟 0.58 h（上限 0.92）。不生成数据。冒烟约 0.01 核时。

## md5（远程 = 本地）

```
3381ebc2b5ed6712810f7d9f70d8c9ea  p25d_long.json
065eeb4e0af55379925081017c430850  p25d_long.log
fe94da666d81afd3b346359047b722d2  p25d_long_readout.txt
```

## 留存检查点（p25h 要用，未删）

| 臂 | 远程路径 | sha256 |
|---|---|---|
| sang1f_decay | `/data/guoyikun/tmp/funnel_f_r25/p25b/work_d/sang1f_decay/best_00.pt` | `39c54ccfbab75489b7af58a8327e1da05d9d23000935fc07d7870534740f0b4e` |
| sang1f_const | `/data/guoyikun/tmp/funnel_f_r25/p25b/work_d/sang1f_const/best_00.pt` | `6d52f6acec2b25030cf191539d10ec7e4233b3eb466bc7bd881026d406de4695` |

## 冒烟与 Sol 后对脚本的改动（提交 35d582a4e）

1. `--arms` 只在 `train` 模式必填（请求里的 `readout` 命令不带它，冒烟报错）。
2. Sol 第 3 条：`p15.fit` 每段开头按 `39711 + trial + start` 重设小批量随机数，原来只有衰减臂分段，两臂 4200 步后的小批量序列不同。恒定臂改为同样三段调用（学习率全为 5e-4），臂的定义不变。冒烟确认衰减臂最后学习率 4.5e-5、恒定臂 5e-4。
3. 结果原子写入。

Sol 快检见 `ideas/r25/probes/p25b_mix/sol_check_out.md`（与 p25b、p25g 合并一次）。
