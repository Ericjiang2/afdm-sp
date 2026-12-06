# DONE · p25g_hist

status: ok

请求 `ideas/r25/requests/p25g_hist.md`（README commit 4bd49c0c6）。脚本 `ideas/r25/probes/p25d_long/p25d_long.py`（与 p25d 共用），启动器 `run_g.sh`（本目录）。

## 读数（`readout` 原样输出）

```
== sang1f_h120  best_rate=3.0832 at step 4200  5.89 step/s
  up to step  2100: tune_nmse 0.4657  tune_rate 2.9520  train_loss 0.4664  gap(tune-train) -0.0007
  up to step  4200: tune_nmse 0.4409  tune_rate 3.0592  train_loss 0.4455  gap(tune-train) -0.0046
== sang1f_h200  best_rate=3.0564 at step 3990  5.52 step/s
  up to step  2100: tune_nmse 0.4676  tune_rate 2.9471  train_loss 0.4661  gap(tune-train) +0.0015
  up to step  4200: tune_nmse 0.4442  tune_rate 3.0506  train_loss 0.4450  gap(tune-train) -0.0008
== sang1f_h40  best_rate=3.0461 at step 3570  5.94 step/s
  up to step  2100: tune_nmse 0.4695  tune_rate 2.9522  train_loss 0.4706  gap(tune-train) -0.0011
  up to step  4200: tune_nmse 0.4519  tune_rate 3.0175  train_loss 0.4564  gap(tune-train) -0.0046
sang1f_h120 - sang1f_h40 at 2100: nmse -0.0038  rate -0.0002
sang1f_h120 - sang1f_h40 at 4200: nmse -0.0109  rate +0.0417
sang1f_h200 - sang1f_h40 at 2100: nmse -0.0019  rate -0.0051
sang1f_h200 - sang1f_h40 at 4200: nmse -0.0076  rate +0.0331
```

- 请求定义的 `d`（较好的长历史臂减 `sang1f_h40`，4200 步末 3 个检查点调参速率均值）= `sang1f_h120` 的 **+0.0417 bit/s/Hz**。请求列出的三档是 `≥ +0.05`、`|d| < 0.03`、`≤ −0.05`；+0.0417 不落在其中任何一档。
- 对 p25f 发放条件的第二支（`d ≥ +0.05`）：不满足。
- 三臂都没有到 `TIMEOUT`，`sang1f_h40` 无需替补。

## 曲线（末 3 个检查点：步、调参速率、调参 NMSE、训练损失）

| 臂 | 训练秒 | 步/秒 | 最佳步 | 3780 | 3990 | 4200 |
|---|---|---|---|---|---|---|
| sang1f_h120 | 714 | 5.89 | 4200 | 3.0283 / 0.4477 / 0.4495 | 3.0661 / 0.4389 / 0.4494 | 3.0832 / 0.4361 / 0.4375 |
| sang1f_h200 | 760 | 5.52 | 3990 | 3.0464 / 0.4477 / 0.4493 | 3.0564 / 0.4408 / 0.4493 | 3.0491 / 0.4443 / 0.4365 |
| sang1f_h40 | 707 | 5.94 | 3570 | 3.0181 / 0.4550 / 0.4595 | 3.0236 / 0.4498 / 0.4582 | 3.0109 / 0.4508 / 0.4516 |

完整曲线在 `p25g_hist.json` 的 `arms.*.trace`。`sang1f_h120` 的最佳步是最后一步（4200）。

一致性：`sang1f_h40` 在 1680/1890/2100 步的调参速率与 p25b 的 `sang1f`（同配置同种子）逐位相同（2.96281214…、2.93382043…、2.95996973…）。

## 命令

```
tmux new -d -s g_funnel_f_r25_p25g "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25b/code/run_g.sh'"
# run_g.sh:
timeout 55m python -B $R/code/p25d_long.py train --arms sang1f_h120 sang1f_h200 sang1f_h40 \
  --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small --author $R/author/train_code --work $R/work_g --out $R/out/p25g_hist.json
python -B $R/code/p25d_long.py readout --out $R/out/p25g_hist.json
```

与 p25b 的训练阶段、p25c 同时在一块 GPU 上运行（三个进程各限 23% 显存）。

## 种子

训练 46100–46195（96 条），调参 45700–45723（24 条），取自 JSON `_config`。冒烟 8171、8172。

## 资源

- `TIME train wall=2192.94 user=2108.65 sys=84.61` → 0.61 核时（上限 1.5）；GPU 墙钟 0.61 h（上限 0.92）。不生成数据。
- 冒烟（含 p25d 冒烟）不足 0.02 核时。

## md5（远程 = 本地）

```
8e45af6f1a6d46af5e1b09df4d838e4f  p25g_hist.json
4368005cdac9df4a777e18d13f532b62  p25g_hist.log
bf7ff2af2bb756d079ba175f9bbafdcb  p25g_hist_readout.txt
```

## 留存检查点（p25f 要用，未删）

| 臂 | 远程路径 | sha256 |
|---|---|---|
| sang1f_h120 | `/data/guoyikun/tmp/funnel_f_r25/p25b/work_g/sang1f_h120/best_00.pt` | `5b793f173d4f200ba4368fae13dcd6d6845005e37fec1d6230f1bee17c869ec1` |
| sang1f_h200 | `/data/guoyikun/tmp/funnel_f_r25/p25b/work_g/sang1f_h200/best_00.pt` | `a3bc78e5c74772b42919f6b84258a6b3e9c4841b53ae6afc68f88eeb3ae3e29f` |
| sang1f_h40 | `/data/guoyikun/tmp/funnel_f_r25/p25b/work_g/sang1f_h40/best_00.pt` | `981a7919d1808a991c2d22ed78537a0aa1efa1edb4c0c2e214b8d1866518d2af` |

## 冒烟时对脚本的改动（`p25d_long.py`，提交 35d582a4e）

1. `--arms` 原为 argparse 必填，请求里的 `readout` 命令不带它，冒烟时报错；改为只在 `train` 模式必填。
2. （Sol 快检第 3 条，影响 p25d 不影响本请求）恒定学习率臂改为与衰减臂相同的三段调用。
3. 结果改为原子写入（`B.write_json`）。

## Sol 快检

与 p25b/p25d 合并一次（`ideas/r25/probes/p25b_mix/sol_check_out.md`）。涉及本请求的第 4 条：`sang1f_h40` 超时时读数脚本不会自动用替补。未改代码（本次没有超时，未用到）。
