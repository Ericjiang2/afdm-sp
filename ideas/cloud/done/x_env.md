# Cloud Environment (`funnel/20261207-x`)

- 记录时间（CST）: `2026-12-07 10:41:09 CST`
- 主机平台: `macOS 26.6.2` (`Build 25G83`, `arm64`)
- CPU 型号 (`sysctl -n machdep.cpu.brand_string`): `Apple M4 Pro (Virtual)`
- CPU 核数 (`sysctl -n hw.ncpu`): `12`（并发进程上限 `NCPU - 1 = 11`）
- 内存 (`sysctl -n hw.memsize`): `17179869184` bytes（16 GiB）
- GPU: 无（`nvidia-smi` 不存在，`system_profiler SPDisplaysDataType` 无输出）
- Python（执行环境）: `3.12.15 (main, Sep 30 2026, 22:04:19) [Clang 21.0.0 (clang-2100.3.34.2)]`
  - 路径: `/Users/devin/.venv_afdm/bin/python`（基于 `/opt/homebrew/bin/python3.12` 的 venv；系统 `/usr/bin/python3` 为 `3.9.6`）
- numpy: `2.5.5`（`pip install numpy scipy` 安装）
- scipy: `1.18.1`（`pip install numpy scipy` 安装）
- 工具路径: `/usr/bin/time`, `/opt/homebrew/bin/timeout`, `/opt/homebrew/bin/gtimeout`, `/sbin/md5sum`
