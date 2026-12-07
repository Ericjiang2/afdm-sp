# 云端执行队列

规则见 [README.md](README.md)。本表只由本地执行助手（Claude）在 vault main 上改，改完运行 `sync.sh`。云端只读本表，结果写在自己的 `funnel/<YYYYMMDD>-x` 分支的 `ideas/cloud/done/<id>/` 下。

| id | 状态 | 发起方 / 原请求 | 工作目录 | 环境变量 | 冒烟命令 | 正式命令 | 读出命令 | 进程数 | timeout | 上限（核时） |
|---|---|---|---|---|---|---|---|---|---|---|
| bench_p26a_smoke | 可发·云端 | Claude 2026-12-07 / 测 M4 对 deinlab 的单核速度；deinlab 同一命令 16 进程实测 wall 145.57 s、user 2127.54 s、sys 32.86 s（`ideas/r26/probes/p26a_k1_bspn/p26a_run.log`） | 仓库根 | `PYTHONPATH=ideas/r26` | 无（这一条本身就是冒烟） | `python -B ideas/r26/probes/p26a_k1_bspn/p26a_k1_bspn.py smoke --k1-json ideas/r26/k1_summary.json --workers 10 --out ideas/cloud/done/bench_p26a_smoke/p26a_smoke.json` | `python -c "import json;d=json.load(open('ideas/cloud/done/bench_p26a_smoke/p26a_smoke.json'));print({k:d[k] for k in ('smoke_ok','mismatches','elapsed_sec')})"` | 10 | 10 分钟 | 1 |
