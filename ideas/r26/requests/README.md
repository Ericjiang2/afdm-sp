# r26 请求索引（runner f）

给执行助手看的一页。规则同 `ideas/r25/requests/README.md` 的"通用规则"：每个请求自带目的、命令、种子、timeout 和各结局的含义；单个 ≤ 5 核时、无 GPU；远程目录 `/data/guoyikun/tmp/funnel_f_r26/`，结束前清空。

| 顺序 | 请求 | 状态 | 依赖 | 上限 |
|---|---|---|---|---|
| 1 | [p26a_k1_bspn](p26a_k1_bspn.md)（12-06 11:40） | **可发**：K1 的台换成 TR 38.803 基站相噪模型读一次，另读一次"有相噪、无杂波"（h05 机制的前提检查） | `runner-k` 提交 `9bb0e7dab` | ≤ 5.3 核时（`timeout 20m`、16 进程），无 GPU |
| 2 | [p26b_k3_pngrade](p26b_k3_pngrade.md)（12-06 11:55） | **可发**：K3 的台把中继相噪换成 TR 38.803 的两档再读一次（K3 的命中是不是只出在相噪档次上） | `runner-k` 提交 `9bb0e7dab` | ≤ 4.8 核时（`timeout 18m`、16 进程），无 GPU |

另一个可发的请求是 r25 的 `p25q_pattern`（状态在 `ideas/r25/requests/README.md`，09:32 改为可发；到第 26 轮结束没有人跑）。
