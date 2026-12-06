# DONE · p25b_mix

status: ok

请求 `ideas/r25/requests/p25b_mix.md`（README commit 4bd49c0c6）。脚本 `p25b_mix.py`、启动器 `run.sh`（Fable 写；执行助手的改动见下）。

## 读数（`readout` 原样输出；读法 = 末 3 个检查点调参 NMSE / 调参速率均值之差）

```
arm            tail_nmse tail_rate tail_train best_rate  step/s   params  gnorm0  gnorm1 clipped
sang1f            0.4695    2.9522     0.4706    2.9628    6.50   176130   2.264   1.426   0.811
sangF             0.5617    2.4987     0.5601    2.5796    5.26   224514   2.476   1.625   0.854
sangF_zero        0.4873    2.8012     0.4893    2.8236    5.19   224514   3.176   1.566   0.845
sangF_shuffle     0.5486    2.5527     0.5736    2.6351    5.60   224514   2.459   1.596   0.821
sang1f_raw        0.4848    2.8221     0.4823    2.8385    5.97   176130   2.288   1.464   0.815
sangF_w192        0.5328    2.5960     0.4865    2.6105    5.52  1680130   5.874   2.771   0.966
container    sangF_zero - sang1f_raw: nmse +0.0026  rate -0.0210   (128-channel embedding and band scale, no other-look content)
nuisance     sangF_shuffle - sangF_zero: nmse +0.0613  rate -0.2485   (cost of uninformative other looks)
information  sangF - sangF_shuffle: nmse +0.0131  rate -0.0540   (what the same-beam looks add (negative = they help))
capacity     sangF_w192 - sangF: nmse -0.0289  rate +0.0973   (width 64 -> 192)
wide_gain    sang1f_raw - sang1f: nmse +0.0153  rate -0.1301   (removing the wideband gain from the single-look input)
deficit      sangF - sang1f: nmse +0.0922  rate -0.4535   (the p25a deficit on this small set)
w192_vs_1f   sangF_w192 - sang1f: nmse +0.0634  rate -0.3562   (does width alone make full band no worse than one look)
```

`gnorm0` / `gnorm1` = 前 420 步 / 末 420 步裁剪前梯度范数均值；`clipped` = 超过 1.0 的步数占比。`sangF − sang1f` 的裁剪占比差 = 0.854 − 0.811 = +0.043。

## 每臂（取自 `p25b_mix.json`）

| 臂 | 训练秒 | 步/秒 | 参数量 | 最佳步 | 最佳 α |
|---|---|---|---|---|---|
| sang1f | 323 | 6.50 | 176 130 | 1680 | 0.03 |
| sangF | 399 | 5.26 | 224 514 | 2100 | 0.03 |
| sangF_zero | 405 | 5.19 | 224 514 | 1890 | 0.03 |
| sangF_shuffle | 375 | 5.60 | 224 514 | 2100 | 0.03 |
| sang1f_raw | 352 | 5.97 | 176 130 | 1680 | 0.03 |
| sangF_w192 | 381 | 5.52 | 1 680 130 | 2100 | 0.03 |

训练阶段与 p25g、p25c 同时在一块 GPU 上（三个进程各限 23% 显存），步/秒受此影响。完整曲线在 JSON 的 `arms.*.trace`。

实现检查：`override_equals_p25a_predict = 0.0`（阈值 1e-5）。

## 命令

```
tmux new -d -s g_funnel_f_r25_p25b "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25b/code/run.sh'"
# run.sh: timeout 18m p25b_mix.py data --cache $CACHE --workers 8
#         timeout 55m p25b_mix.py train --cache $CACHE --author $R/author/train_code --work $R/work --out $R/out/p25b_mix.json
#         p25b_mix.py readout --out $R/out/p25b_mix.json
```

冒烟（种子 8171/8172）：`data --smoke --workers 2`、`train --smoke`、`readout`，按请求第 2 步。

## 种子

训练 46100–46195（96 条，全部落盘，未触发超时降级），调参 45700–45723（24 条），取自 JSON `_config`。冒烟 8171、8172。

## 资源

- `TIME data wall=742.10 user=5588.26 sys=89.43` → 1.58 核时（上限 2.4，timeout 18 分钟未触发）。每条轨迹约 41.5–54.7 核秒（各块：41.5、54.7、45.3、50.7、54.4）。
- `TIME train wall=2290.53 user=2206.34 sys=84.87` → 0.64 核时；GPU 墙钟 0.64 h（上限 0.92）。
- 冒烟约 0.05 核时。合计约 2.27 核时（上限 4）。

## md5（远程 = 本地）

```
30ccdcc1c7e95807f3b3ef25949578b0  p25b_mix.json
ff4f99e0cdb45c78784c225e0cc0feaf  p25b_mix.log
b4a3fb5e7513210d04a2523a6855505f  p25b_mix_readout.txt
```

## 缓存与检查点（保留）

- 缓存 `/data/guoyikun/tmp/funnel_f_r25/cache_v90small/`，3.7 GB：`tune_00`、`learn_00`–`learn_03`，每块 `*_obs.npy` 773 849 216 B、`*_truth.npy` 1 474 688 B、`*_seeds.json` 168 B。
- `sang1f` 最佳检查点（p25f 要用）：`/data/guoyikun/tmp/funnel_f_r25/p25b/work/sang1f/best_00.pt`，sha256 `643b24c16b82761e3679ba7239f9c9fb9e3ec416959c74f857ff8af191e0fde3`。
- 其余五臂检查点请求说"可删"，暂未删（82 MB 合计），sha256：sang1f_raw `7c9e7eb7…`、sangF `8abd9344…`、sangF_shuffle `14b10605…`、sangF_w192 `f20c39a1…`、sangF_zero `b4139c9e…`。

## 执行助手对脚本的改动（提交 35d582a4e，冒烟与 Sol 快检之后，均为实现修正，不改臂、步数、种子、读法）

1. `predict` 的 shuffle：供体从"平移半个批次"改为"平移 M=32 行"。原因：推理批次按 (轨迹, 时段, 用户, 波束) 顺序排列，批量 512 时平移 256 行恰好得到同一用户同一波束的相邻时段，不是请求所说的"另一条波束、不带本波束信息"。平移 32 行在推理时总是另一个用户；训练批次是随机抽的，不受影响。改后冒烟中只有 `sangF_shuffle` 的数值变了，其余五臂逐位不变。
2. `load`：加断言，每块数组长度等于其种子文件条数。
3. 结果文件改为原子写入（`write_json`：先写 `.tmp` 再 `os.replace`）。

## Sol 快检（`sol_check_prompt.md` / `sol_check_out.md`，与 p25d、p25g 合并一次）

- 第 1 条（缓存只数种子不查数组长度）：已加断言。"p25d/p25g 必须用满 96 条"：本次数据完整，未涉及。
- 第 2 条（shuffle 供体在推理时是同一波束）：已改，见上。"ABLATE 跨臂泄漏"：每臂开头重设，未改。
- 第 3 条（p25d 两臂分段不同）：已改 p25d 脚本。
- 第 4 条（p25g 缺 h40 时无替补）：未改，本次未发生。
- 第 5 条（结果原地重写、超时可能留下半个文件；`run.sh` 训练失败后仍跑读数）：前者已改为原子写入；后者未改（读数只读已写完的臂）。

## 操作记录

上传 p25c 启动脚本时一度覆盖了正在运行的 `p25b/code/run.sh`，随即恢复（md5 `771250cabd5868920db8726654003332`，与本地一致）。bash 已把整个 `{ … } | tee` 命令块读入，运行未受影响（日志各阶段完整）。
