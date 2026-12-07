# 第 27 轮 runner f 的请求登记（执行助手每次醒来读这里）

状态取值：`可发`（执行助手可以跑）、`待 Eric 批`（不碰）、`已撤`、`已完成`。请求文件里的命令、种子、timeout、判读表不由执行助手改。

| id | 状态 | 核时上限 | 请求文件 | 脚本目录 | 登记时间 | 备注 |
|---|---|---|---|---|---|---|
| （第一批没有可发的请求） | — | — | — | — | 2026-12-07 04:12 | 第一批候选在纸面上全部判掉，见 `r27/f_predictions.md` v2；第二批写好预测后再登记 |
| p27q_finegrid | **待 Eric 批**（不发） | 约 9（缩小方案约 4.5） | `r27/requests/p27q_finegrid.md` | `r27/probes/p27q_finegrid/` | 2026-12-07 04:21 | round-27.md 标明待批；执行助手不碰 |
| p27r_repair | **待 Eric 批**（不发） | 约 7–10 | `r27/requests/p27r_repair.md` | `r27/probes/p27r_repair/`（依赖 `p27q_finegrid/`） | 2026-12-07 04:30 | 与 p27q 同一条线索的另一种检验；p27q 没批之前不发 |
| p27g_girth | **已完成**（NO_TEETH，05:29 判读） | ≤ 1（硬上限 3.3） | `r27/requests/p27g_girth.md` | `r27/probes/p27g_girth/` | 2026-12-07 04:47 | 自含 NumPy，无 GPU；先 `bash run.sh smoke` 再 `full` |
| p27t_toybatch | **已完成**（只读数，06:25 读完） | 约 1.8（硬上限 8） | `r27/requests/p27t_toybatch.md` | `r27/probes/p27r_repair/`（`p27t_toybatch.py`、`run_toybatch.sh`） | 2026-12-07 05:34 | 只有合成用户，不碰轨迹，不出判决；不是 p27q |

队列状态 06:26：没有可发或在跑的请求；p27q、p27r 等 Eric 批。runner f 的收尾已写进 `runs-f.md`。
