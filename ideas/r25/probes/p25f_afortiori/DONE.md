# DONE · p25f_afortiori

status: 条件不满足（未运行）

请求 `ideas/r25/requests/p25f_afortiori.md`（README commit 4bd49c0c6）的发放条件，执行助手照各 DONE.md 机械判断，两条都要满足：

| 条件 | 依据 | 结果 |
|---|---|---|
| (1) p25c 状态 ok，检查 1–4 通过 | `ideas/r25/probes/p25c_ad/DONE.md`：status ok；检查 1 5.70e-7、检查 2 7.2e-15、检查 3 0.00706（门限 1.2·S2）、检查 4 3.162735 / (40, 1.0, 0.03) | 满足 |
| (2a) p25c 第 1 项 `d_NMSE ≤ −0.02` 且 `d_rate ≥ 0` | `p25c_readout.txt`：较好者 `sangAD_h120`，`d_NMSE = +0.3170`，`d_rate = −0.7877` | 不满足 |
| (2b) p25g `d ≥ +0.05 bit/s/Hz` | `ideas/r25/probes/p25g_hist/DONE.md`：`sang1f_h120 − sang1f_h40` 在 4200 步 = +0.0417 | 不满足 |

(2a)、(2b) 都不满足 → 条件 (2) 不满足 → 本请求不跑。没有生成开发块数据，没有占用资源。

各诊断请求留存的检查点仍在 deinlab（路径与 sha256 见 p25b、p25c、p25g 的 DONE.md；p25d 运行中），缓存 `cache_v90small` 未删。
