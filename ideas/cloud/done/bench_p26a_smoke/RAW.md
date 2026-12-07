# `bench_p26a_smoke` RAW

- 开始时间（CST）: `2026-12-07 10:41:39 CST`
- 结束时间（CST）: `2026-12-07 10:44:05 CST`
- 工作目录: 仓库根（`/Users/devin/repos/afdm-sp`）
- 进程数: `10`
- timeout: `600s`（10 分钟）
- 环境变量:
  - `PYTHONPATH=ideas/r26`
  - `OMP_NUM_THREADS=1`
  - `MKL_NUM_THREADS=1`
  - `OPENBLAS_NUM_THREADS=1`
  - `VECLIB_MAXIMUM_THREADS=1`
  - `PATH=/Users/devin/.venv_afdm/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`
- 冒烟命令: 无（本条本身为冒烟）
- 正式命令原文:
  ```bash
  python -B ideas/r26/probes/p26a_k1_bspn/p26a_k1_bspn.py smoke --k1-json ideas/r26/k1_summary.json --workers 10 --out ideas/cloud/done/bench_p26a_smoke/p26a_smoke.json
  ```
- `/usr/bin/time -p`:
  - `real 146.00`
  - `user 1282.09`
  - `sys 29.76`
- 退出码: `0`

## stdout（末 200 行）

```text
{
  "smoke_ok": true,
  "elapsed_sec": 144.98,
  "got_err_counts": {
    "1.0dB": {
      "U_imp": 196,
      "S_imp": 220,
      "C_clean_S": 193,
      "U_clean": 190,
      "D_true_data": 220
    },
    "3.0dB": {
      "U_imp": 134,
      "S_imp": 220,
      "C_clean_S": 128,
      "U_clean": 128,
      "D_true_data": 220
    },
    "13.0dB": {
      "U_imp": 0,
      "S_imp": 197,
      "C_clean_S": 0,
      "U_clean": 0,
      "D_true_data": 183
    },
    "15.0dB": {
      "U_imp": 0,
      "S_imp": 163,
      "C_clean_S": 0,
      "U_clean": 0,
      "D_true_data": 151
    }
  },
  "mismatches": []
}
```

## stderr（末 200 行）

```text
(empty)
```

## 结果文件

| 路径 | 大小（bytes） | md5 | 是否提交 |
|---|---|---|---|
| `ideas/cloud/done/bench_p26a_smoke/p26a_smoke.json` | 3392 | `8f140ad31701baa083c6a33eb7c81bce` | 是 |

## 读出命令原样输出

命令：
```bash
python -c "import json;d=json.load(open('ideas/cloud/done/bench_p26a_smoke/p26a_smoke.json'));print({k:d[k] for k in ('smoke_ok','mismatches','elapsed_sec')})"
```

输出：
```text
{'smoke_ok': True, 'mismatches': [], 'elapsed_sec': 144.98}
```
