# DONE · p25h_weakread

status: ok

请求 `ideas/r25/requests/p25h_weakread.md`。脚本 `p25h_weakread.py`、启动器 `run.sh` 由执行助手按请求写成（提交 8a660ea0a），检查点哈希表 `expected_sha256.json`（71b11aeb6，取自 p25b/p25g/p25d 的 DONE.md）。p25d 结束后启动。

## 读数（`readout` 原样输出，`p25h_readout.txt`）

```
S_weak = p25d:sang1f_decay  recorded best tuning rate 3.1148  train steps 8400  best step 8190  alpha 0.03
classical winners {'C10s:ESTn@120': [40, 1.0, 0.03], 'C10s:ESTn': [40, 1.1, 0.03]}  tuning rates {'C10s:ESTn@120': 3.162734948363973, 'C10s:ESTn': 3.2184159435595334}
== v90_track dev block  band=WOULD_KILL_BELOW_A
MAIN_weak_ESTnBlind_minus_S_weak: +0.283 / +0.295 [+0.203, +0.365] dB
ESTn_true_minus_S_weak: +0.487 / +0.470 [+0.412, +0.564] dB
ESTnBlind_minus_p25b:sang1f: +0.782 / +0.819 [+0.700, +0.865] dB
ESTnBlind_minus_p25g:sang1f_h120: +0.395 / +0.374 [+0.318, +0.473] dB
p25g:sang1f_h120_minus_p25b:sang1f: +0.388 / +0.374 [+0.339, +0.434] dB
ESTnBlind_minus_p25g:sang1f_h200: +0.455 / +0.442 [+0.373, +0.541] dB
p25g:sang1f_h200_minus_p25b:sang1f: +0.327 / +0.312 [+0.274, +0.382] dB
ESTnBlind_minus_p25g:sang1f_h40: +0.534 / +0.548 [+0.454, +0.618] dB
p25g:sang1f_h40_minus_p25b:sang1f: +0.249 / +0.258 [+0.211, +0.286] dB
ESTnBlind_minus_p25d:sang1f_decay: +0.283 / +0.295 [+0.203, +0.365] dB
p25d:sang1f_decay_minus_p25b:sang1f: +0.500 / +0.503 [+0.457, +0.541] dB
ESTnBlind_minus_p25d:sang1f_const: +0.419 / +0.419 [+0.334, +0.507] dB
p25d:sang1f_const_minus_p25b:sang1f: +0.363 / +0.340 [+0.316, +0.410] dB
reference_p25a_ESTnBlind_minus_p25a_sang1f: +0.519 / +0.505 [+0.441, +0.600] dB
mean dev rate (bit/s/Hz): {"p25b:sang1f": 3.052, "p25g:sang1f_h120": 3.1656, "p25g:sang1f_h200": 3.1476, "p25g:sang1f_h40": 3.1246, "p25d:sang1f_decay": 3.1987, "p25d:sang1f_const": 3.1586, "C10s:ESTn@120": 3.2826, "C10s:ESTn": 3.3434}
```

- 格式：均值 / 中位数 [95% 区间]，等效 SINR dB，48 条开发轨迹配对自助法（4000 次，种子 779，同 p25a）。
- 档位：`MAIN_weak` 区间上界 +0.365 dB，落在请求表 [+0.25, +0.45) 一档 → `WOULD_KILL_BELOW_A`。
- `S_weak` 按各检查点记录的最佳调参速率选出：`p25d:sang1f_decay`（调参速率 3.1148，训练 8400 步，最佳步 8190，α = 0.03）。

## 各候选检查点（推理阶段日志）

| 候选 | sha256 | 记录调参速率 | 重算调参速率 | 开发块均值速率 |
|---|---|---|---|---|
| p25b:sang1f | 符合 | 2.9628 | 2.9628 | 3.0520 |
| p25g:sang1f_h120 | 符合 | 3.0832 | 3.0832 | 3.1656 |
| p25g:sang1f_h200 | 符合 | 3.0564 | 3.0564 | 3.1476 |
| p25g:sang1f_h40 | 符合 | 3.0461 | 3.0461 | 3.1246 |
| p25d:sang1f_decay | 符合 | 3.1148 | 3.1148 | 3.1987 |
| p25d:sang1f_const | 符合 | 3.0758 | 3.0758 | 3.1586 |

## 经典两臂

| 臂 | 入选 (窗, 谱宽, α) | 调参速率 | 开发块均值速率 |
|---|---|---|---|
| C10s:ESTn@120（车速盲，fd 389.158 Hz） | (40, 1.0, 0.03) | 3.162735 | 3.28259 |
| C10s:ESTn（真车速，fd 291.869 Hz） | (40, 1.1, 0.03) | 3.218416 | 3.34341 |

## 实现检查（`p25h_readout.json` 的 `checks`，`all_checks_pass: true`）

1. 开发块 `ESTn@120` vs p25a 存档：均值 3.2825906（目标 3.28259，容差 0.002），入选点同为 (40, 1.0, 0.03)；逐轨迹均值最大差 3.64e-8（容差 1e-3），逐轨迹逐时段最大差 6.28e-8。通过。
2. 种子：推理时断言训练 46100–46195、调参 45700–45723，均不在开发块内。通过。
3. 6 个检查点 sha256 全部与 `expected_sha256.json` 一致。通过。
4. 开发块缓存 vs `A.full_band`（种子 45850）：观测、真值最大差均为 0。通过。
5. p25b `sang1f` 重算调参速率 2.9628121，存档 2.9628。通过。

## 命令

```
tmux new -d -s g_funnel_f_r25_p25h "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25h/run.sh'"
# run.sh: timeout 6m  p25h_weakread.py data --workers 8
#         timeout 8m  p25h_weakread.py classical --procs 8 --out $H/out/p25h_classical.json
#         timeout 12m p25h_weakread.py infer ... --expected-sha256 $H/expected_sha256.json --out $H/out/p25h_learned.json
#         p25h_weakread.py readout ... --p25a $H/p25a_classical_v90.json --p25a-learned $H/p25a_learned_v90.json
```

运行区间 2026-12-05T17:00:06 – 17:03:45 UTC。推理前 GPU：显存 1 MiB、利用率 0 %。

## 种子

开发块 45850–45897（48 条，本请求新生成）；调参 45700–45723（经典网格）；训练 46100–46195（只经检查点间接使用）。冒烟开发种子 8173。决赛块未生成、未读取。

## 资源

| 阶段 | TIME | 核时 | 上限 |
|---|---|---|---|
| data（8 进程） | wall=88.44 user=470.78 sys=9.40 | 0.13 | 0.8 |
| classical（8 进程） | wall=53.42 user=402.52 sys=4.57 | 0.11 | 1.1 |
| infer（1 GPU 进程） | wall=75.27 user=73.87 sys=1.50 | 0.02 | — |

合计 0.27 核时（上限 2.2）；GPU 墙钟 0.02 h（上限 0.2）。冒烟未单独记 TIME。

## md5（远程 = 本地）

```
11723c2cdd0b5bcf3192ea3f37ecedb0  p25h_classical.json
a1ca8028c254d38e30a6152d162ddf3e  p25h_learned.json
7cbcbd578dc2320c4563c9b09e6936c4  p25h_readout.json
8f14929636418e9d72596fce03d94cb0  p25h_readout.txt
cc7b21c90bd1d2f047e83057f294ca1c  p25h_weakread.log
```

## 远程留存（未删）

开发块缓存 `/data/guoyikun/tmp/funnel_f_r25/cache_v90dev/dev_{00,01}_{obs.npy,truth.npy,seeds.json}`；各检查点仍在 p25b/p25c 目录（README：Eric 定 p25e 之前不删）。

## Sol 快检（`sol_check_prompt.md` / `sol_check_out.md`）

- 1 选择规则、2 经典两臂、3 推理路径：OK。
- 4：检查 1 改为逐轨迹均值比较（另报逐轨迹逐时段）；检查 4 要求真值差为 0；检查 2 断言训练、调参种子列表本身而不只断言不相交；数据、经典阶段失败则启动器停止，检查点哈希不符则推理前报错。
- 5：p25g 三臂缺一即报错；p25d 结束后才启动；读数报出 `S_weak` 的最佳步（8190）与总步数（8400）。
