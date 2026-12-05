# deinlab 上的最终版 t1 脚本（合并时取回，2026-12-05）

runner f 第 22 轮在 deinlab `/data/guoyikun/tmp/funnel_f_r22/` 上运行 t1 系列。清理该目录前按内容核对：
`t1_turbo_s.py`、`t1_turbo_b2.py` 与 `../` 里已提交的版本一致；下面四个没有提交过，存在这里。

- `t1_turbo.py`：比 `../t1_turbo.py`（提交 522b5cfc5）多了 `WHICH=C`、`BWIDE`、`BPSP`（和积译码）、`SPAT`（给估计器真空间相关）
  几个开关，对应 t1-C、t1-B2、t1-As2、t1-As3 的预注册。这几次运行的结果（`../t1_*.json`、`../t1_*.log`）出自这一版。
- `t1_turbo_c.py`、`t1_turbo_s2.py`、`t1_turbo_s3.py`：同期的变体，原样保存，未核对它们各自对应哪次运行。
