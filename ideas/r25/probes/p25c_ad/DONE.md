# DONE · p25c_ad

status: ok

请求 `ideas/r25/requests/p25c_ad.md`（README commit 4bd49c0c6）。脚本 `p25c_ad.py`、启动器 `run.sh` 由执行助手按请求写成，提交 f97885dbe。

## 读数（`readout` 原样输出，`p25c_readout.txt`）

```
CHECK4 {"rate": 3.162734948363973, "winner": [40, 1.0, 0.03], "p25a": {"rate": 3.16273, "winner": [40, 1.0, 0.03], "tolerance": 0.002}, "pass": true} 
arm          tail_nmse tail_rate tail_train best_rate  step/s
sangAD_h40      0.9511    2.0505     0.4532    2.3481    1.03
sangAD_h120     0.7865    2.1645     0.4400    2.2621    2.02
sang1f(p25b)    0.4695    2.9522     0.4706    2.9628    6.50
sangAD_h40_minus_sang1f {"nmse": 0.4816189242821623, "rate": -0.901739004037176}
sangAD_h120_minus_sang1f {"nmse": 0.3170358878671838, "rate": -0.7876951014862539}
item1 {"better_by_tail_nmse": "sangAD_h120", "nmse": 0.3170358878671838, "rate": -0.7876951014862539, "outcome": "AD_WORSE"}
h120_minus_h40 {"nmse": -0.1645830364149785, "rate": 0.11404390255092212}
ESTad@120 - ESTn@120 (24 tuning tracks): -1.588 / -1.586 [-1.709, -1.463] dB  -> CLASSICAL_STAYS_ESTn
C10s:ESTn@120 - sang1f (tuning tracks, report only): +0.684 / +0.656 [+0.586, +0.791] dB
```

- 第 1 项：较好的 `sangAD`（按末段调参 NMSE）是 `sangAD_h120`，`d_NMSE = +0.317`、`d_rate = −0.788` → 请求表中 `d_NMSE ≥ +0.02` 一档（脚本标 `AD_WORSE`）。
- 第 2 项：`ESTad@120 − ESTn@120` 区间上界 < 0 → 请求表中"经典一侧维持 `ESTn@120`"一档。
- 第 3 项（只报数）：经典较好者 `C10s:ESTn@120` 减网络较好者 `sang1f`（按 `best_rate` 选），24 条调参轨迹。
- 口径说明（事实）：`tail_train` 是训练批次上逐元素、按"开"元素能量归一的损失；`tail_nmse` 是频点 0 天线域 NMSE（与 `sang1f` 同口径）。两者对 `sangAD` 不是同一个量，`sang1f` 则是同一个量。

## 曲线（步：训练损失 / 调参 NMSE / 调参速率）

| 步 | sangAD_h40 | sangAD_h120 |
|---|---|---|
| 210 | 0.7611 / 2.0155 / 1.0758 | 0.7696 / 1.6753 / 1.1775 |
| 420 | 0.7644 / 1.0975 / 1.3831 | 0.7707 / 1.0656 / 1.2918 |
| 630 | 0.6938 / 1.1212 / 1.7189 | 0.7201 / 1.3788 / 1.4616 |
| 840 | 0.6304 / 1.0738 / 1.4126 | 0.6677 / 0.9967 / 1.4413 |
| 1050 | 0.5169 / 0.7726 / 1.8669 | 0.5489 / 0.7801 / 1.8834 |
| 1260 | 0.5281 / 1.2585 / 1.6096 | 0.5537 / 1.1782 / 1.6496 |
| 1470 | 0.4895 / 0.6267 / 2.3386 | 0.5011 / 0.7844 / 1.9091 |
| 1680 | 0.4952 / 1.2439 / 1.7929 | 0.4879 / 0.9503 / 1.9850 |
| 1890 | 0.4426 / 0.9363 / 2.0104 | 0.4273 / 0.7427 / 2.2464 |
| 2100 | 0.4218 / 0.6730 / 2.3481 | 0.4048 / 0.6666 / 2.2621 |

两臂的最佳步都是 2100（最后一步），最佳 α 均为 0.1。参数量 176 130（与 `sang1f` 同）。训练秒：h40 2041、h120 1039（h40 与 p25b、p25g 同时占 GPU；h120 运行时 GPU 上只有它一个进程）。

## 门控与"开"元素

- 门限：1.5·S2 时地板 NMSE 0.02372 > 0.02，按请求降到 1.2·S2，地板 0.00706 → 采用 **1.2·S2**（经典与网络同一个门）。
- "开"元素占比：训练集 0.7244，调参集 0.7218。元素数：训练 3 418 120，调参 851 467。每个 (轨迹, 时段, 用户) 至少 1045 个"开"元素（无全关用户）。

## 实现检查

1. `truth_full` 频点 0 vs 缓存真值，全部 120 条最大差 5.70e-7（≤ 1e-6）。通过。
2. 时延域真值按抽头求和 /8 vs 频点 0 真值：7.2e-15（≤ 1e-5）。通过。
3. 门控地板：见上，1.2·S2 时 0.00706（≤ 0.02）。通过（降过一次门限）。
4. `ESTn@120` 调参速率 3.162735，p25a 存档 3.16273，入选点同为 (40, 1.0, 0.03)。通过。
5. 快速生成器 vs 缓存（46100、46101、45700）：最大差均为 0 → 可用。每条轨迹核秒：快速 15.3 / 15.5 / 15.6，原生成器 49.6 / 50.6 / 35.4（与本机其他任务同时运行）。`truth_full` 平均 1.08 核秒/条。
6. Sol 静态快检，见下。

## 经典两臂

| 臂 | 入选 (窗, 谱宽, α) | 调参速率 |
|---|---|---|
| C10s:ESTn@120 | (40, 1.0, 0.03) | 3.16273 |
| C10s:ESTad@120 | (40, 1.0, 0.03) | 2.70472 |

每条轨迹每个 (窗, 谱宽) 点的核秒（含该点 9 档 α 的打分，3 个时段合计；24 条调参轨迹均值）：

- ESTn@120：(4,1.0) 0.252、(4,1.1) 0.247、(8,1.0) 0.408、(8,1.1) 0.406、(16,1.0) 0.602、(16,1.1) 0.596、(24,1.0) 0.729、(24,1.1) 0.720、(32,1.0) 0.860、(32,1.1) 0.842、(40,1.0) 0.992、(40,1.1) 0.978
- ESTad@120（门限 1.2·S2）：(16,1.0) 19.37、(40,1.0) 20.64

## 命令

```
tmux new -d -s g_funnel_f_r25_p25c "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25c/run.sh'"
# run.sh: timeout 10m p25c_ad.py prep --cache $CACHE --work $W --workers 8
#         timeout 12m p25c_ad.py classical --cache $CACHE --work $W --procs 8 --out $W/out/p25c_classical.json
#         timeout 55m p25c_ad.py train --cache $CACHE --work $W --author $R/author/train_code --out $W/out/p25c_learned.json
python -B p25c_ad.py readout --work $W --out p25c_learned.json --classical p25c_classical.json --p25b $R/out/p25b_mix.json
```

`$CACHE=/data/guoyikun/tmp/funnel_f_r25/cache_v90small`（p25b 的缓存，完整 96 + 24 条），`$W=/data/guoyikun/tmp/funnel_f_r25/p25c`，`$R=/data/guoyikun/tmp/funnel_f_r25/p25b`。

## 种子

训练 46100–46195（96），调参 45700–45723（24），取自 JSON `_config`；读数脚本断言与 p25b 一致。冒烟 8171、8172。

## 资源

| 阶段 | TIME | 核时 | 上限 |
|---|---|---|---|
| prep（8 进程） | wall=83.75 user=317.85 sys=16.58 | 0.09 | 1.3 |
| classical（8 进程） | wall=161.95 user=1137.41 sys=9.52 | 0.32 | 1.6 |
| train（1 GPU 进程） | wall=3250.19 user=3079.41 sys=173.67 | 0.90 | 1.1 |

合计 1.31 核时（上限 4）+ 冒烟约 0.07。GPU 墙钟 0.90 h（上限 0.92；timeout 55 分钟，实际 54.2 分钟）。

## md5（远程 = 本地）

```
d76f3a66620aa68ecbf28399ba621e42  p25c_classical.json
cd261ec94a6ff58f7daef337573b0af8  p25c_learned.json
20a0e9f16ce1bfa039e2af25d01d41b3  p25c_ad.log
3b0dcd444f6c6b27d98cd5cf61473c9a  p25c_readout.txt
cb8bcfcf5a4bfbe61cfed811a4ce849d  p25c_prep.json   (远程 p25c/prep.json 的副本)
```

## 留存检查点（p25f 要用，未删）

| 臂 | 远程路径 | sha256 |
|---|---|---|
| sangAD_h40 | `/data/guoyikun/tmp/funnel_f_r25/p25c/train/sangAD_h40/best_00.pt` | `db7b7577b61106508f71ffeb078d32d112ae09d47a16aabf0123150eb7a000e9` |
| sangAD_h120 | `/data/guoyikun/tmp/funnel_f_r25/p25c/train/sangAD_h120/best_00.pt` | `fc414d791db09ace56a37d5c5c5836981ddb519ca243b7feedc145484b97379a` |

远程另存 `truth_full_{tune,learn}.npy`、`gate_on_{tune,learn}.npy`（`p25c/`，合计 472 MB），未删。

## Sol 快检（`sol_check_prompt.md` / `sol_check_out.md`）

- 1 因果与种子：OK。2 变换与归一：OK。3 生成器一致：OK。5 网络数据与推理：OK。
- 4（某用户全关时打分出 NaN）：未改打分器；prep 加检查，出现全关用户即停。本次最少 1045 个"开"元素，未触发。
- 6（检查 1、2、4 只记录不拦截；缺 timeout；sang1f 参照步数未核）：检查 1、2 不过即停；检查 4 不过则读数打印 VOID；读数断言 `sang1f` 与本请求步数相同；timeout 写在 `run.sh`。未改：经典阶段两臂一起写结果（本次 162 秒，远低于 12 分钟）；每点核秒按 (窗, 谱宽) 计，含 9 档 α 打分（已在上文注明）；缓存前缀规则沿用 p25b（本次缓存完整）。
