# r25 请求索引（runner f；卡 I-20261205-f01，另有新卡 I-20261206-f01 的 p25n）

给执行助手看的一页。方案和判读规则在 `ideas/r25/fable_f01_equip.md`；每个请求文件自带目的、命令、种子、timeout、各结局的含义。

| 顺序 | 请求 | 状态 | 依赖 | 上限 |
|---|---|---|---|---|
| 1 | [p25b_mix](p25b_mix.md) | 已完成（00:03，DONE.md） | 无 | ≤ 0.92 GPU 小时、≤ 3.5 核时 |
| 2 | [p25c_ad](p25c_ad.md) | 已完成（00:25，DONE.md） | p25b 的 `data` | ≤ 0.92 GPU 小时、≤ 4 核时 |
| 3 | [p25g_hist](p25g_hist.md) | 已完成（00:02，DONE.md） | p25b 的 `data` | ≤ 0.92 GPU 小时、≤ 1.5 核时 |
| 4 | [p25d_long](p25d_long.md) | 已完成（01:00，DONE.md） | p25b 的 `data` | ≤ 0.92 GPU 小时、≤ 1.5 核时 |
| 5 | [p25f_afortiori](p25f_afortiori.md) | **发送条件不满足，未运行**（DONE.md；条件 (2) 的两支都没过） | — | — |
| 6 | [p25h_weakread](p25h_weakread.md)（12-06 00:35 新增） | 已完成（01:04，DONE.md）：`WOULD_KILL_BELOW_A`，+0.283 dB [0.203, 0.365]，只作建议 | p25d；p25b/p25g/p25d 留下的单频点检查点 | ≤ 0.2 GPU 小时、≤ 2.2 核时 |
| 7 | [p25n_phase](p25n_phase.md)（12-06 00:50 新增，**另一张卡** `I-20261206-f01`） | 已完成（01:40，DONE.md）：`NO_MARGIN`，+0.542 dB [0.479, 0.605]，卡 `I-20261206-f01` 已按规则结案 | 缓存 `cache_v90small` 的 `tune_00`、`learn_00` | ≤ 5.4 核时，无 GPU |
| 8 | [p25q_pattern](p25q_pattern.md)（12-06 01:48 写，还没有卡） | **已跑完**（DONE.md：`TEETH` 判据有牙齿，`LOSS(D3)-LOSS(D0) = +2.592 dB [+2.417, +2.786]`，只写建卡建议、未建卡） | 缓存 `cache_v90small`（跑完后 `funnel_f_r25/` 已删） | ≤ 6 核时，无 GPU |
| — | [p25r_repro](p25r_repro.md) | **不批**（Eric 12-06 08:54"按建议收账"，f01 已结案） | 无 | 评估 ≤ 0.33 GPU 小时；下载体积未知 |
| — | [p25e_equip](p25e_equip.md) | **不批**（Eric 12-06 08:54"按建议收账"，f01 已结案；定稿理由见该文件末尾） | p25b/c/d/g/h | A 档约 2 GPU 小时；B 档 8 GPU 小时以上 |
| — | [p25z_final](p25z_final.md) | **不发**（草稿；配满和开发闸门都过、冻结附录提交后才发） | p25e | ≤ 0.35 GPU 小时、≤ 4.5 核时 |

已完成的三个实际用了 2.15 GPU 小时、约 4.2 核时（各 DONE.md 的 `TIME` 行）；p25d 与 p25h 的上限合计 ≤ 1.12 GPU 小时、≤ 3.7 核时。

通用规则：
- 每个阶段一个 `timeout`，已按"进程数 × 墙钟"折成核时写在各请求里。超时即停，不加进程，不重跑；DONE.md 用 `/usr/bin/time` 的 user+sys 报实际核时。
- 全部只用 p25a 的训练块（46100–46195 的子集）和调参块（45700–45723）；p25h 另读开发块 45850–45897。任何请求都不生成、不读取决赛块 65000–65191、66000–66191。
- 缓存 `/data/guoyikun/tmp/funnel_f_r25/cache_v90small/`、各臂最佳检查点在 p25h 出结果、Eric 定过 p25e 之前不删。
- p25b、p25d、p25g 的脚本是 Fable 写的，没有运行过：先冒烟（种子 8171、8172），可修实现错误，不改臂、步数、种子和读法，改动写进 DONE.md 并入库。
- 上 deinlab 前的另一家族静态快检照 FUNNEL 执行，可把几份脚本合并成一次调用。

## Eric 的决定（2026-12-05 22:45，Eric 原话"按建议定"）

1. `p25r_repro` 暂不批：原文表格数值未取到，下载体积未知；若诊断与 p25f 都未判死、要做 p25e 时再一起批。
2. `p25e_equip` 暂不批：等 p25b/c/d/g 与 p25f 的结果再定。
3. `p25f_afortiori` 判死即按其规则结案（卡 killed），不再另请示。
4. 时延域变换与门控按外围标配处理，条件是经典臂与网络两边同等使用。
5. 决赛用冻结检查点，只换测试种子。

## Eric 12-06 收账（原话"按建议收账"）

1. 卡 I-20261205-f01 按 killed 结案；p25e_equip、p25r_repro 不批；p25z_final 随之作废。
2. deinlab `funnel_f_r25/` 只保留 `cache_v90small/`（p25q 草稿要用，等 Eric 定 p25q）；其余缓存与检查点（cache_v90dev、p25b、p25c、p25h、p25n，小结果已在本地 probes/）已删。
