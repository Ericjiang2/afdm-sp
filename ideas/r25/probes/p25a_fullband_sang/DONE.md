# DONE · p25a_fullband_sang

status: ok（结果完整；**CPU 核时超出预注册上限**，见"资源"）

来源：没有 Fable 请求文件。Eric 2026-12-05 在执行助手会话里选了卡 I-20261205-f01 的读法 (b)，指示直接开始。预注册 `PRE_REG.md`，提交于 `a8c6b2e01`，运行前修订 `25ad5feef`（Sol 修正 + 车速盲经典臂），启动脚本修复 `113e75f7b`。

## 读数（原样，`readout` 输出；格式 = 均值 / 中位数 [95% 区间]，等效 SINR，48 条测试轨迹整轨迹配对重采样 4000 次，种子 779）

```
== v90_track  verdict=CLASSICAL_HOLDS  unsettled_at_cap={'sang1f': False, 'sangF': False}
MAIN_ESTnBlind_minus_sangF: +1.070 / +1.093 [+0.989, +1.152] dB
ESTn_minus_sangF: +1.275 / +1.258 [+1.194, +1.357] dB
ESTn_minus_ESTnBlind: +0.205 / +0.210 [+0.172, +0.237] dB
ESTn_minus_sang1f: +0.724 / +0.702 [+0.649, +0.799] dB
EST1n_minus_sang1f: -0.236 / -0.265 [-0.319, -0.154] dB
sangF_minus_sang1f: -0.551 / -0.560 [-0.596, -0.507] dB
ESTn_minus_EST1n: +0.960 / +0.945 [+0.903, +1.017] dB
sangF_minus_EST1n: -0.315 / -0.317 [-0.402, -0.225] dB
mean rate (bit/s/Hz): {'C10s:ESTn': 3.3434, 'C10s:EST1n': 3.0597, 'C10s:ESTn@120': 3.2826, 'sang1f': 3.129, 'sangF': 2.9679}
== v60_track  verdict=READOUT_ONLY  unsettled_at_cap={'sang1f': False, 'sangF': False}
MAIN_ESTnBlind_minus_sangF: +1.396 / +1.407 [+1.298, +1.489] dB
ESTn_minus_sangF: +1.743 / +1.699 [+1.640, +1.844] dB
ESTn_minus_ESTnBlind: +0.347 / +0.345 [+0.307, +0.388] dB
ESTn_minus_sang1f: +0.916 / +0.958 [+0.833, +0.994] dB
EST1n_minus_sang1f: -0.280 / -0.299 [-0.383, -0.176] dB
sangF_minus_sang1f: -0.827 / -0.829 [-0.890, -0.766] dB
ESTn_minus_EST1n: +1.196 / +1.226 [+1.125, +1.265] dB
sangF_minus_EST1n: -0.547 / -0.505 [-0.667, -0.430] dB
mean rate (bit/s/Hz): {'C10s:ESTn': 4.0721, 'C10s:EST1n': 3.7023, 'C10s:ESTn@120': 3.9639, 'sang1f': 3.7882, 'sangF': 3.5354}
```

## 训练与选择（来自 `p25a_learned_*.json`）

| 格子 | 网络 | 训练步数 | 最后 630 步增益 | 入选步 | 正则 α | 调参速率 | 测试速率 | 测试 NMSE |
|---|---|---|---|---|---|---|---|---|
| v90 | sang1f | 4200 | 0.0093 | 4200 | 0.03 | 3.0475 | 3.1290 | 0.4381 |
| v90 | sangF | 5250（4200 时增益 0.0323，加训 1050） | 0.0116 | 5040 | 0.03 | 2.8852 | 2.9679 | 0.4634 |
| v60 | sang1f | 4200 | 0.0204 | 3990 | 0.03 | 3.7501 | 3.7882 | 0.3124 |
| v60 | sangF | 4200 | 0.0204 | 4200 | 0.03 | 3.4928 | 3.5354 | 0.3614 |

全部 `unsettled_at_cap=False`。v90 sang1f 与 v60 sangF 的入选步都是最后一步（4200）。

经典臂调参入选（历史窗, 谱宽倍数, α）：v90 `ESTn` (40, 1.1, 0.03)、`EST1n` (40, 1.0, 0.03)、`ESTn@120` (40, 1.0, 0.03)；v60 `ESTn` (40, 1.1, 0.03)、`EST1n` (40, 1.1, 0.03)、`ESTn@120` (40, 1.0, 0.03)。`fd_blind_hz = 389.158`。

## 命令

运行（每格一个 tmux 会话，`run.sh` 依次跑经典阶段和网络阶段）：

```
tmux new -d -s g_funnel_f_r25_p25a_v90 "bash -lc 'conda activate AFDM && bash run.sh v90_track'"
tmux new -d -s g_funnel_f_r25_p25a_v60 "bash -lc 'conda activate AFDM && bash run.sh v60_track'"
# run.sh 内部：
timeout 30m  python -B p25a_fullband_sang.py classical --cell <cell> --procs 10 --out p25a_classical_<tag>.json
timeout 150m python -B p25a_fullband_sang.py learned --cell <cell> --workers 8 --author author/train_code --work work_<tag> --out p25a_learned_<tag>.json
```

读数（在 deinlab，`R19_PROBES`、`R24_PROBES` 指向远程副本）：

```
python -B p25a_fullband_sang.py readout --dir /data/guoyikun/tmp/funnel_f_r25/p25a/out
```

第一次启动失败：tmux 里 conda 未激活，`python` 找不到，两格 0 秒退出，没有计算。改为 `bash -lc 'conda activate AFDM && ...'` 后重启，就是本次结果。

## 种子

- v90：训练 46100–46675（576），调参 45700–45723（24），测试 45850–45897（48）
- v60：训练 47124–47699（576），调参 45764–45787（24），测试 45914–45961（48）
- 冒烟 8161–8163；重采样种子 779。均取自结果 JSON 的 `_config`。

## 资源

| 阶段 | v90 墙钟 | v60 墙钟 | user+sys（两格合计） |
|---|---|---|---|
| 经典 | 1029 s | 1325 s | 20 731 s |
| 网络（含数据生成） | 6605 s | 7127 s | 86 675 s |

- **CPU 合计 ≈ 107 406 s = 29.8 核时，超过预注册上限 20 核时约 9.8 核时。** 运行前估计约 8 核时，依据是冒烟时测的 18.6 s/条轨迹；运行中实测单核生成一条全带轨迹 59.4 s（机器负载约 35），数据生成阶段 v90 4768 s、v60 5789 s。超限在运行中没有被及时发现，运行没有中途停止。另外为测速单独跑了 1 条轨迹（约 60 s，1 核）。
- 同时占用核数：经典阶段 2×10，网络阶段 2×8 数据进程 + 2 个主进程，未超 20。
- GPU：RTX 4090，两格各 1 个进程，显存上限各 23%。网络阶段墙钟合计 13 732 s = 3.81 h（含数据生成期间的占用），未超 5 h。启动时 nvidia-smi：1 MiB / 396 MiB 已用、0%。
- 两格的网络阶段都在 150 min `timeout` 之内结束（110 min / 119 min）。

## md5（远程 = 本地，逐文件核对一致）

```
794efbe5ba6487ea9815731e441bc46a  p25a_classical_v60.json
43c7f0b48795530147452548c9f6f22c  p25a_classical_v90.json
e6289ccb0825f14e9aea9dd36c49ff8a  p25a_learned_v60.json
c356dca210f199ee14061ee0b126ef27  p25a_learned_v90.json
d94c4b1c10204381c237c6a1e3dddaf7  p25a_readout.json
5a0982f45704e99279122bb9c381c4d0  p25a_v60.log
6bedfb26dc8bdd38af8c43faae2e7bd4  p25a_v90.log
c4ea105d4779c7fd4648d96ea1f7f66a  p25a_readout_stdout.txt
dbfc2e6d46870f655281e43550492545  p25a_fullband_sang.py（远程运行副本 = 本地提交版本）
```

检查点（大文件，未取回，收尾时随远程目录删除）：sha256 记在 `p25a_learned_*.json` 的 `checkpoint_sha256`；远程原路径 `/data/guoyikun/tmp/funnel_f_r25/p25a/work_{v90,v60}/{sang1f,sangF}/`。

## 实现检查

1. 全带观测推出的 `sang1f` 输入与 `P15.neural_data` 对照：v90 种子 46100 / 45700 最大差 4.9e-7 / 9.6e-7，v60 种子 47124 / 45764 为 9.5e-7 / 6.7e-7（阈值 2e-6）；真值差均为 0。通过。
2. `sangF` 批次频点 0 与 `sang1f` 原始输入：`sangF_look0_equals_sang1f_raw = 0.0`（两格）。通过。
3. 测试种子：读数脚本断言经典与网络 JSON 的 `test_seeds` 一致，未报错。通过。
4. 代码版本：JSON 内 `sha256` 与本地文件一致——`p25a_fullband_sang.py` 7aaa6340…、`p15_sang_track.py` cfb5440f…、`p15_sang_model.py` 522d9fa1…、`p24_cheb_est.py` 9cd14001…。
5. 作者代码：JSON 内 22 个文件的 sha256 与本地固定提交 `80fe38f7036b152385bb4b77564773d8d3066d38` 的检出逐个比对，0 个不一致；两格相同。
6. 两个网络共用 `trial=0`，检查点分目录存放（JSON 中 `trial`、`folder` 字段）。
7. 环境：torch 2.5.1+cu121，numpy 1.26.4。

## Sol 静态检查（`sol_check_prompt.md` / `sol_check_out.md`，codex 会话 01a245ad-d010-7f82-9434-3bfcace2d394）

- 第 3 条（两网络 `trial` 不同 → 初始化与小批量序列不同）：已改，见 PRE_REG 修订 1。
- 第 5 条（60 km/h 也给判决）：已改为 `READOUT_ONLY`。
- 第 5 条（读数到 `_config` 找 `test_seeds` 会出错）：未改，两个写结果函数都把 `test_seeds` 写进 `_config`；本次读数正常运行即为佐证。
- 第 5 条（墙钟上限无强制）：已用 `timeout` 强制。
- 第 3 条附注（v90 `sang1f` 的宽带收缩用了 64 频点功率）：未改，已登记。
- **车速盲经典臂 `ESTn@120` 与主读数改动是在 Sol 检查之后加的，没有送 Sol 复查。** 冒烟中 `ESTn`、`EST1n` 数值与加臂前逐位相同（3.1917 / 2.9125）。

## 未做

- 卡片复活条件 (1b)：复现原图一个正常点（需另批下载作者数据集和权重）。
- 角度–时延域版本的全带 Sang。
- 为全带输入重新搜索超参。
