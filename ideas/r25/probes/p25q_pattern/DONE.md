# DONE · p25q_pattern

status: ok

请求：`ideas/r25/requests/p25q_pattern.md`（01:48 定规格与判读表，09:32 改为可发，11:24 由 Fable 提交经 Sol 静态审查的脚本 `p25q_pattern.py` 与 `run.sh`）。本轮未改动 `p25q_pattern.py` 或 `run.sh` 一字（脚本源提交号：`9bf19e30f` 之前 Fable 11:24 提交；`sha256` 见下）。

## 读数（`p25q_readout.txt` 原样输出）

```text
pattern   d arm               rate window  alpha resid_rms  >1rad
D0        0 GENIE           2.9208     40   0.03     0.000  0.000
D0        0 SYNC_LOO        2.8439     32   0.03     0.542  0.095
D0        0 LOO_TRUTHINIT   2.8965     32   0.03     0.143  0.001
D0        0 SYNC_LOO_P25NGAUGE  2.3300     32   0.03     0.551  0.097
D3        3 GENIE           3.0943     40   0.03     0.000  0.000
D3        3 SYNC_LOO        2.2961     40   0.03     0.808  0.212
D3        3 LOO_TRUTHINIT   3.0309     40   0.03     0.135  0.003
C10s      1 GENIE           3.2844     40   0.03     0.000  0.000
C10s      1 SYNC_LOO        3.1243     40   0.03     0.591  0.123
LOSS(D0) = GENIE - SYNC_LOO = +0.265 [+0.160, +0.370] dB
   readout: GENIE(D0) - LOO_TRUTHINIT = +0.083 [+0.014, +0.159] dB
   readout: GENIE(D0) - SYNC_LOO_P25NGAUGE = +2.129 [+1.895, +2.367] dB
LOSS(D3) = GENIE - SYNC_LOO = +2.858 [+2.671, +3.056] dB
   readout: GENIE(D3) - LOO_TRUTHINIT = +0.217 [+0.165, +0.274] dB
LOSS(C10s) = GENIE - SYNC_LOO = +0.542 [+0.479, +0.605] dB
C10s at p25n's point (window 40, alpha 0.03): GENIE tuning rate 3.162735 (p25c 3.162735); held-out LOSS +0.542 dB (p25n +0.542)
CHECKS {"genie_reproduces_p25c": true, "c10s_reproduces_p25n_loss": true}
LOSS(D3) - LOSS(D0) = +2.592 [+2.417, +2.786] dB; LOSS(D0) <= LOSS(C10s) <= LOSS(D3): True  -> TEETH
readout (not the verdict): with p25n's range centring, LOSS(D0) = +2.129 [+1.895, +2.367] dB and LOSS(D3) - LOSS(D0) = +0.728 [+0.426, +1.037] dB
readout: GENIE(C10s) - GENIE(D0) = +1.243 [+1.081, +1.392] dB
readout: GENIE(D3) - GENIE(D0) = +0.600 [+0.443, +0.755] dB
readout: GENIE(D3) - GENIE(C10s) = -0.643 [-0.775, -0.515] dB
readout: SYNC_LOO(C10s) - SYNC_LOO(D0) = +0.967 [+0.824, +1.112] dB
readout: SYNC_LOO(D3) - SYNC_LOO(D0) = -1.992 [-2.232, -1.729] dB
readout: SYNC_LOO(D3) - SYNC_LOO(C10s) = -2.959 [-3.179, -2.738] dB
ranking flip C10s vs D0 (coherent +1.243 dB, incoherent +0.967 dB): False
core seconds per track {'D0': 107.0, 'D3': 94.1, 'C10s': 54.2}
```

## 按判读表逐行读出与三层汇报

### 1. 观测（数字）
- **冒烟与前置检查**：
  - 冒烟（`tune`、`learn` 各 1 条轨迹）中 `field()`、`one()`、`spectral_shift` 全部一次跑通（`D0` 单轨损失 `+0.199 dB` 对原居中 `+2.619 dB`）。
  - 正式跑两条硬检查全部通过：`C10s` 在 `(40, 0.03)` 上 `GENIE` 调参速率 `3.162735`（复现 `p25c` 的 `3.162735`），留出损失 `+0.542 dB`（复现 `p25n` 的 `+0.542 dB`）；`D0`、`D3` 生成的载荷真值 `*_truth.npy` 与 `cache_v90small` 对应文件的 `md5` 逐字节相等（`5c96c7a4132f3532ed46e816cf5068a5`、`b7922c0fbd4b4431b4d748b2325ac4cc`），确证三图样面对同一批底层信道。
- **24 条留出轨迹配对读数**：
  - `LOSS(D0)`（`d = 0`）：`+0.265 dB` `[+0.160, +0.370]`（真值起步 `LOO_TRUTHINIT` 损失 `+0.083 [+0.014, +0.159] dB`；若改用 `p25n` 最短间隔逐元素居中 `SYNC_LOO_P25NGAUGE`，`LOSS(D0) = +2.129 [+1.895, +2.367] dB`）。
  - `LOSS(C10s)`（`d = 1`）：`+0.542 dB` `[+0.479, +0.605]`。
  - `LOSS(D3)`（`d = 3`）：`+2.858 dB` `[+2.671, +3.056]`（真值起步 `LOO_TRUTHINIT` 损失 `+0.217 [+0.165, +0.274] dB`）。
  - 主对比：`LOSS(D3) - LOSS(D0) = +2.592 dB` `[+2.417, +2.786]`；即使不碰谱拟合居中、直接比较同用 `p25n` 原居中的 `D3` 与 `C10s`，`LOSS(D3) - LOSS(C10s) = +2.316 dB`。
  - 图样绝对速率排序：相干 `GENIE` 为 `C10s (3.2844) > D3 (3.0943) > D0 (2.9208)`；非相干 `SYNC_LOO` 为 `C10s (3.1243) > D0 (2.8439) > D3 (2.2961)`。`C10s` 对 `D0` 未翻转（相干 `+1.243 dB`、非相干 `+0.967 dB`），但 `D3` 对 `D0` 发生显著翻转（相干 `+0.600 [+0.443, +0.755] dB`，非相干 `-1.992 [-2.232, -1.729] dB`）。

### 2. 预注册判决（冻结，一字不改）

| 结果行 | 预注册条件 | 实测对照 | 冻结结论 |
|---|---|---|---|
| **判据有牙齿**（`TEETH`） | `LOSS(D3) - LOSS(D0)` 均值 `>= 1.0 dB` 且 95% CI 下界 `>= 0.5 dB`，且 `LOSS(D0) <= LOSS(C10s) <= LOSS(D3)` | `+2.592 dB [+2.417, +2.786]`，且 `0.265 <= 0.542 <= 2.858`（`True`） | **命中 `TEETH`（判据有牙齿）** |
| 没有牙齿（`NO_TEETH`） | `LOSS(D3) - LOSS(D0)` 均值 `< 0.5 dB` | — | 不满足 |
| 其间（`IN_BETWEEN`） | 其余 | — | 不满足 |
| 附加观察：排序翻转（`C10s` vs `D0`） | 相干与非相干排序相反且两头均 `>= 0.5 dB` | 相干 `+1.243 dB`、非相干 `+0.967 dB`（未反号） | `False` |

- 跑前预测核分（Fable 01:48）：
  - 判据有牙齿 `0.45`（**命中**）；`LOSS(D0) <= 0.4 dB` 给 `0.60`（实测 `+0.265 dB`，**命中**）；`LOSS(D3) >= 1.5 dB` 给 `0.50`（实测 `+2.858 dB`，**命中**）；`C10s` vs `D0` 排序翻转给 `0.20`（实测 `False`，**命中多数侧 `0.80`**）。四项预测全部落在高概率侧。

### 3. 候选解释（未检验）与建卡建议（按指令只写建议，不建卡）
- **[H]（未检验）** `D3` 在真值相位起步（`LOO_TRUTHINIT`）仅亏 `+0.217 dB`，盲同步后却亏 `+2.858 dB`（残余相位 RMS `0.808 rad`），说明 `2.64 dB` 缺口确实来自全局同滞后同步定不住的 `d = 3` 个多余相位自由度，而非图样本身的插值能力不足。
- **[H]（未检验）** `D0` 虽把非相干额外损失压到 `+0.265 dB`（前提是用谱拟合居中 `spectral_shift`；原最短间隔逐元素居中会亏 `+2.129 dB`），但受 Fable 枚举出的算术约束限制（每 `10 ms` 4 探、`0.25 ms` 格下 `d = 0` 必落在 `>= 1.25 ms` 粗格点，无歧义多普勒仅 `800 Hz`），其相干基准 `GENIE(D0)` 先比细格点 `C10s` 掉 `1.243 dB`，导致绝对非相干速率反而是 **`d = 1` 且互素细格点的 `C10s` 最优**（胜 `D0` `+0.967 dB`、胜 `D3` `+2.959 dB`）。
- **建卡建议（待 Eric 定，未建卡）**：
  1. 按预注册表本探针判为「值得立卡」（账本：紧界与分界），但按 Fable 在 `p25q_pattern.md` 与 `review.md` §4 的预先约束，**不按单一参数 `d` 立卡**，而应按**双参数结构冲突**立题：周期稀疏探测中「同滞后相位可校准自由度 `d`」与「格点无歧义多普勒跨度 `1 / g_min`」不可兼得，因此非相干信道预测的最优图样既不是 `d = 0` 粗格点也不是随机不等间隔（高 `d`），而是最小正自由度（`d = 1`）的互素细格点。
  2. 立卡前必做两步：(a) Level-2 查新射电干涉冗余基线校准与互素采样图样文献（核实「冗余度 `d` × 无混叠基线跨度」双判据是否已有现成定理）；(b) 在未见过的图样族（例如 Sang 的 `C20` `d = 3` 与同密度 `d = 1` 图样，固定同一规范居中规则）上做零拟合排序与翻转前瞻检验，剥离窗内探测位置与 `D0` 规范居中规则的混杂。

## 命令

```bash
# 1) 冒烟
tmux new -d -s g_funnel_f_r25_p25q_smoke "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25q/run.sh smoke'"
# 2) 正式
tmux new -d -s g_funnel_f_r25_p25q "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25q/run.sh full'"
# run.sh full 内部：
#   timeout 8m  python -B p25q_pattern.py data --procs 8 --cache $C --new $O/tracks
#   timeout 35m python -B p25q_pattern.py run  --procs 8 --cache $C --new $O/tracks --out $O/p25q_pattern.json
#   python -B p25q_pattern.py readout --out $O/p25q_pattern.json | tee $O/p25q_readout.txt
```

代码 `sha256`（取自 `p25q_pattern.json` `_config.sha256`）：
- `p25q_pattern.py`：`bce795a75fc84e18528cd6ef94186878a4e9b2afd26e5076e1e88c8af61d364e`
- `p25n_phase.py`：`409be28bbf88900a9d4c86257ffc885307298395a8b1d088b039bfbadd5bce31`
- `p24_cheb_est.py`：`9cd14001368bf9cc536b0f20844caa455c3e10abfe3b2edec699b5949c32c064`
- `p11_s1_killtest1.py`：`5903ce5fa8811d2fe21d2e4be7e986a1d75bfc6e211dd1cb71ec8babf5e48f97`

## 种子

- 调参轨迹：`45700–45723`（`24` 条，`tune_00`）；留出计分轨迹：`46100–46123`（`24` 条，`learn_00`）。
- 相位流：`SeedSequence(seed, spawn_key=(9251206,))`（与 `p25n` 相同）；新图样探测噪声流：`SeedSequence(seed, spawn_key=(9261206, NEW.index(name), k))`。
- 冒烟：`45700`、`46100` 各 1 条。

## 用时与资源

| 阶段 | `/usr/bin/time` | 核时 | 请求上限 |
|---|---|---:|---:|
| 冒烟 `data`（8 进程） | `wall=16.38 user=15.57 sys=1.12` | 0.005 | — |
| 冒烟 `run`（8 进程） | `wall=321.92 user=491.85 sys=0.73` | 0.137 | — |
| 正式 `data`（8 进程，96 条轨迹） | `wall=62.99 user=413.29 sys=20.57` | 0.121 | ≤ 1.1（`timeout 8m`） |
| 正式 `run`（8 进程，144 条轨迹） | `wall=1565.43 user=12245.25 sys=7.99` | 3.404 | ≤ 4.7（`timeout 35m`） |
| **正式合计** | `wall=1628.42` | **3.525** | **≤ 6.0** |

无 GPU。运行区间：`2026-12-06T09:32:17Z – 09:59:26Z`。

## md5 与远程目录清理记录

小文件（已取回本目录，远程 = 本地）：

```text
232cc7f87e33bdcb00576ff2a2e71b0f  p25q_pattern.json
c81f5fa8c2c7e9c8b2ba8fddba82eae0  p25q_pattern.log
3018b5504391bc3ab37d10a39df2c29b  p25q_readout.txt
f5a5f6ba2348738597706ae0b0959819  p25q_smoke.json
7a97db9e9da15995c55ea5ff709c9dd8  p25q_smoke.log
e7afe7e2fcad61395616d947c0d7bc86  p25q_smoke_readout.txt
```

运行期间大文件原远程路径与 `md5`（按 `ideas/r25/requests/README.md` 与接手指令核实再无请求使用 `cache_v90small/` 后，整个 `/data/guoyikun/tmp/funnel_f_r25/` 共 `6.7G` 已删除，可由上述确定性种子完整复现）：

```text
451d0712371845433d0da629438b57b2  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D0_learn_00_obs.npy (739M)
5c96c7a4132f3532ed46e816cf5068a5  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D0_learn_00_truth.npy (1.5M)
9e758180e91948d6adeb73e2d773d0a1  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D0_tune_00_obs.npy (739M)
b7922c0fbd4b4431b4d748b2325ac4cc  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D0_tune_00_truth.npy (1.5M)
90068fb20f56fb4fe1f7eecb714a0e85  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D3_learn_00_obs.npy (739M)
5c96c7a4132f3532ed46e816cf5068a5  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D3_learn_00_truth.npy (1.5M)
c900213768e27276961eb324fc8f8d3b  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D3_tune_00_obs.npy (739M)
b7922c0fbd4b4431b4d748b2325ac4cc  /data/guoyikun/tmp/funnel_f_r25/p25q/out/tracks/D3_tune_00_truth.npy (1.5M)
5c229d34dd125dc97d3c98d201250e85  /data/guoyikun/tmp/funnel_f_r25/cache_v90small/learn_00_obs.npy
3c3256deb0817de26c138793221dbfcf  /data/guoyikun/tmp/funnel_f_r25/cache_v90small/tune_00_obs.npy
```
