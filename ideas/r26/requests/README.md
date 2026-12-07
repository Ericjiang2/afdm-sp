# r26 请求索引（runner f）

给执行助手看的一页。规则同 `ideas/r25/requests/README.md` 的"通用规则"：每个请求自带目的、命令、种子、timeout 和各结局的含义；单个 ≤ 5 核时、无 GPU；远程目录 `/data/guoyikun/tmp/funnel_f_r26/`，结束前清空。

| 顺序 | 请求 | 状态 | 依赖 | 上限 |
|---|---|---|---|---|
| 1 | [p26a_k1_bspn](p26a_k1_bspn.md)（12-06 11:40） | **已跑完**（DONE.md：BS 相噪档「其间」+0.74/+0.72 dB；关杂波 S 到不了 0.1） | `runner-k` 提交 `74fd2016e`（同 `9bb0e7dab`） | ≤ 5.3 核时（`timeout 20m`、16 进程），无 GPU |
| 2 | [p26b_k3_pngrade](p26b_k3_pngrade.md)（12-06 11:55） | **已跑完**（DONE.md：「只在自由振荡档成立」，BS/UE 两档多抽头余量均 0.00 dB） | `runner-k` 提交 `74fd2016e`（同 `9bb0e7dab`） | ≤ 4.8 核时（`timeout 18m`、16 进程），无 GPU |

另一个请求是 r25 的 `p25q_pattern`（状态在 `ideas/r25/requests/README.md`，现已跑完，见 `ideas/r25/probes/p25q_pattern/DONE.md`）。
