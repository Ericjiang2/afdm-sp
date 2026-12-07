# DONE · p27g_girth

status: ok

请求：`ideas/r27/requests/p27g_girth.md`（判读表与预测跑前写定，执行助手未改）。
脚本：本目录 `p27g_girth.py`（sha256 `690e9b9ac83d94031e73ad14dc2fa05ee7559f28e8252591baa2a6edd678eda9`，与结果 JSON `_config.sha256` 一致）、`run.sh`；均为 runner f 提交 `137ae2d03` 中的版本，执行助手冒烟前通读，未发现明显错误，未改动。

## 读数（`p27g_readout.txt` 原样输出）

```text
== P = 6: 8000 realizations; SNR grid [8, 10, 12, 14, 16, 18, 20, 22, 24, 26]
  extra>=1  n= 5771 LMMSE_C5  BER 4.98e-02 2.70e-02 1.28e-02 5.33e-03 1.95e-03 6.80e-04 2.30e-04 8.26e-05 3.66e-05 2.10e-05
  extra>=1  n= 5771 LMMSE_C9  BER 4.99e-02 2.70e-02 1.26e-02 5.03e-03 1.77e-03 5.37e-04 1.57e-04 4.40e-05 1.29e-05 2.71e-06
  extra>=1  n= 5771 MP_C5     BER 3.21e-02 1.15e-02 3.14e-03 8.18e-04 3.38e-04 2.27e-04 2.08e-04 1.78e-04 1.45e-04 1.58e-04
  extra>=1  n= 5771 MP_C9     BER 3.13e-02 1.05e-02 2.77e-03 6.79e-04 2.73e-04 2.06e-04 1.64e-04 1.68e-04 1.07e-04 1.06e-04
  extra>=1  MP: SNR@0.001(C=5) - SNR@(C=9) = +0.25 dB CI [0.07, 0.44]; BER ratio at the two highest SNRs [1.35, 1.49] (2.5% bound [0.85, 1.0])
  extra>=1  LMMSE: SNR@0.001(C=5) - SNR@(C=9) = +0.31 dB CI [0.16, 0.45]; BER ratio at the two highest SNRs [2.84, 7.75] (2.5% bound [1.57, 3.0])
  extra=0   n= 2229 LMMSE_C5  BER 4.97e-02 2.66e-02 1.22e-02 4.83e-03 1.66e-03 4.94e-04 1.35e-04 5.08e-05 1.93e-05 7.01e-06
  extra=0   n= 2229 LMMSE_C9  BER 4.97e-02 2.71e-02 1.25e-02 4.86e-03 1.62e-03 4.52e-04 9.46e-05 2.63e-05 1.05e-05 3.50e-06
  extra=0   n= 2229 MP_C5     BER 3.22e-02 1.13e-02 3.09e-03 7.41e-04 2.77e-04 1.44e-04 1.51e-04 1.26e-04 1.24e-04 1.09e-04
  extra=0   n= 2229 MP_C9     BER 3.22e-02 1.11e-02 2.95e-03 7.87e-04 3.47e-04 2.59e-04 2.52e-04 2.02e-04 2.14e-04 2.17e-04
  extra=0   MP: SNR@0.001(C=5) - SNR@(C=9) = -0.06 dB CI [-0.38, 0.24]; BER ratio at the two highest SNRs [0.58, 0.5] (2.5% bound [0.21, 0.2])
  extra=0   LMMSE: SNR@0.001(C=5) - SNR@(C=9) = +0.08 dB CI [-0.11, 0.28]; BER ratio at the two highest SNRs [1.83, 2.0] (2.5% bound [0.6, 0.2])
  verdict P=6: gap on extra>=1 hit=False, controls (MP gap on extra=0 within 0.3 dB, LMMSE gap within 0.2 dB)=False -> NO_TEETH
== P = 4: 8000 realizations; SNR grid [8, 10, 12, 14, 16, 18, 20, 22, 24, 26]
  extra>=1  n= 1527 LMMSE_C5  BER 5.22e-02 2.94e-02 1.51e-02 6.89e-03 2.96e-03 1.18e-03 5.27e-04 2.35e-04 1.02e-04 5.88e-05
  extra>=1  n= 1527 LMMSE_C9  BER 5.16e-02 2.89e-02 1.44e-02 6.45e-03 2.54e-03 9.00e-04 2.79e-04 7.93e-05 2.05e-05 7.67e-06
  extra>=1  n= 1527 MP_C5     BER 4.01e-02 1.89e-02 8.25e-03 3.58e-03 1.79e-03 1.22e-03 9.80e-04 9.23e-04 8.88e-04 1.03e-03
  extra>=1  n= 1527 MP_C9     BER 3.84e-02 1.72e-02 6.54e-03 2.32e-03 9.31e-04 4.27e-04 2.89e-04 2.76e-04 2.30e-04 2.25e-04
  extra>=1  MP: SNR@0.001(C=5) - SNR@(C=9) = +3.97 dB CI None; BER ratio at the two highest SNRs [3.86, 4.58] (2.5% bound [2.34, 2.89])
  extra>=1  LMMSE: SNR@0.001(C=5) - SNR@(C=9) = +0.62 dB CI [0.28, 0.99]; BER ratio at the two highest SNRs [5.0, 7.67] (2.5% bound [2.27, 2.29])
  extra=0   n= 6473 LMMSE_C5  BER 5.15e-02 2.87e-02 1.41e-02 6.10e-03 2.33e-03 8.05e-04 2.45e-04 7.36e-05 2.59e-05 1.21e-05
  extra=0   n= 6473 LMMSE_C9  BER 5.12e-02 2.84e-02 1.38e-02 5.77e-03 2.14e-03 7.18e-04 2.08e-04 5.43e-05 1.33e-05 5.43e-06
  extra=0   n= 6473 MP_C5     BER 3.85e-02 1.71e-02 6.55e-03 2.30e-03 9.46e-04 5.53e-04 4.30e-04 3.92e-04 3.99e-04 3.74e-04
  extra=0   n= 6473 MP_C9     BER 3.81e-02 1.67e-02 6.07e-03 2.08e-03 8.24e-04 4.58e-04 3.19e-04 2.82e-04 2.47e-04 2.31e-04
  extra=0   MP: SNR@0.001(C=5) - SNR@(C=9) = +0.29 dB CI [0.03, 0.62]; BER ratio at the two highest SNRs [1.61, 1.62] (2.5% bound [1.21, 1.21])
  extra=0   LMMSE: SNR@0.001(C=5) - SNR@(C=9) = +0.20 dB CI [0.06, 0.35]; BER ratio at the two highest SNRs [1.95, 2.22] (2.5% bound [1.09, 0.89])
  verdict P=4: gap on extra>=1 hit=False, controls (MP gap on extra=0 within 0.3 dB, LMMSE gap within 0.2 dB)=False -> IN_BETWEEN
VERDICT (main case P = 6): NO_TEETH; other P are scope readouts: {'6': 'NO_TEETH', '4': 'IN_BETWEEN'}
```

运行日志里的结构量占比（`p27g_girth.log`）：P = 6 时 `extra ≥ 1` 占 0.721、`plane ≥ 1` 占 0.911；P = 4 时分别为 0.191、0.214。

## 按判读表逐行读出（主工况 P = 6；执行助手只做对照，不加解释）

MP 两臂都在格点内到达 BER = 1e-3，所以按性能读法（不用地板读法）。

| 结果行 | 跑前条件 | 实测 | 是否满足 |
|---|---|---|---|
| `TEETH` | `extra ≥ 1` 组 MP 差 ≥ 1.0 dB 且区间下界 ≥ 0.5 dB；且 `extra = 0` 组 MP 差在 ±0.3 dB 内、`extra ≥ 1` 组 LMMSE 差在 ±0.2 dB 内 | MP 差 +0.25 dB [0.07, 0.44]；对照：`extra = 0` 组 MP −0.06 dB（在 ±0.3 内），`extra ≥ 1` 组 LMMSE +0.31 dB（超出 ±0.2） | 否 |
| `NO_TEETH` | `extra ≥ 1` 组 MP 差 < 0.5 dB | +0.25 dB < 0.5 dB | **是** |
| `IN_BETWEEN` | 其余 | — | 否 |
| `VOID` | 某组不足 50 个信道 | 5771 / 2229 | 否 |

**判读：`NO_TEETH`**（与 `readout` 输出一致）。

范围读数 P = 4（不进判决）：`readout` 给 `IN_BETWEEN`。`extra ≥ 1` 组 MP 差点估计 +3.97 dB，但自助抽样里不到 90% 的抽样到达 1e-3，所以区间为 None；最高两个 SNR 点的 BER 比值是 3.86、4.58（2.5% 下界 2.34、2.89）。两条对照中，`extra = 0` 组 MP +0.29 dB 在 ±0.3 内，`extra ≥ 1` 组 LMMSE +0.62 dB 超出 ±0.2。

跑前预测对照（Fable）：`TEETH` 0.20 / `NO_TEETH` 0.45 / `IN_BETWEEN` 0.35，结果落在 `NO_TEETH`（0.45）。另一条预测"`extra = 0` 组 MP 差超出 ±0.3 dB"给的是 0.30，实测为 −0.06 dB，没有超出。

## 命令

```bash
# 冒烟（不出判读；读数不记）
ssh deinlab "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27g/run.sh smoke'"
# 正式
tmux new -d -s g_funnel_f_r27_p27g "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27g/run.sh full'"
# run.sh full 内部（_argv 原样）：
# timeout 25m python -B /data/guoyikun/tmp/funnel_f_r27/p27g/p27g_girth.py run --out /data/guoyikun/tmp/funnel_f_r27/p27g/out/p27g_girth.json --procs 8 --paths 6 4 --realizations 8000 --seed 27100000
# python -B p27g_girth.py readout --out .../p27g_girth.json | tee p27g_readout.txt
```

## 种子

- 冒烟：27990000 起，P = 6，200 个信道（`--min-group 5`）。
- 正式：27100000 起，每个 P 8000 个信道，`default_rng([27100000 + i, P])`；自助抽样种子 20261207（脚本常量）。

## 用时与资源

| 阶段 | `/usr/bin/time` | 核时 | 请求上限 |
|---|---|---:|---:|
| 冒烟（8 进程） | `wall=4.66 user=29.15 sys=0.88` | 0.008 | — |
| 正式（8 进程，P = 6 和 4） | `wall=238.60 user=1870.05 sys=31.72` | 0.53 | ≤ 1（硬上限 3.3，`timeout 25m`） |

开始 2026-12-06T20:51:04Z，结束 20:55:08Z（北京时间 04:51–04:55）。无 GPU。

## md5（远程 = 本地）

```text
cd5394ff4a4d2b12c978ef177fa5345e  p27g_girth.json      （逐信道原始行 3.6 MB；本地只存 p27g_girth.json.gz，md5 fbee59747a0baf16e5cbd63e4b0b60a2，解压后 md5 已核与左列一致；*.gz 被 .gitignore 忽略，未提交）
ea39ecefad050cf1a7701b0760f53515  p27g_girth.log
68ebf36f5e58bcc57c6b01d41733ebe8  p27g_readout.txt
e505127bcd63274de11fdac36a75113c  p27g_girth.py（上传前后一致）
78b7b4c69463272e940af9a1a8a903e6  run.sh（上传前后一致）
```

远程 `/data/guoyikun/tmp/funnel_f_r27/p27g/` 已在取回核对后删除。
