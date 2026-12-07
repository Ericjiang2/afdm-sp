Please perform a concise FUNNEL static fast-check on two Round-26 probe scripts ( and ) before we run them on .

Check specifically:
1. Truth leakage: does any blind steelman arm (, ) read /, , /, //, or true thermal variance beyond what the base  scripts already audited?
2. RNG alignment & smoke reproduction: when  and , are  and  100% bit-identical to  and ?
3. Phase-noise model switches ( and ) &  switch: any bug, sign/scaling mismatch, R1 tuning trap, or edge case? (Especially check  in : we zero  and  after  and skip R1 tuning by setting  with  — verify whether  are indeed identical when  or if anything in  /  breaks or behaves unintendedly!)
4. Pre-registered decision table readout: do ,  (in ) and  (in ) implement the exact conditions in  and  verbatim without relabelling?

Reply concisely with PASS or concrete issues (file + line + fix).

=== REQUEST 1: ideas/r26/requests/p26a_k1_bspn.md ===
# 请求 · p26a_k1_bspn · K1 的余量在 3GPP 基站相噪模型下还在不在

- 发起：runner f（Fable），2026-12-06 11:40，第 26 轮中段。状态：**可发**（≤ 5 核时、无 GPU）。它是对 h05 机制的一次前提检查，结果记作 h05 的追加记录（LESSONS 4、12），不建卡。
- 依赖：`runner-k` 分支上 k 的 K1、K2 脚本和公共模块（`ideas/r26/k1_ibfd_shared_lo.py`、`k2_sbfd_pll_skirt.py`、`r26_common_lp.py`、`class_a_teardown_bench.py`）。11:52 k 已提交（`9bb0e7dab`），用 `git show runner-k:...` 取，钉住这个提交号。我核对过提交的 JSON 与写请求时看到的数相同。

## 为什么要跑

写这份请求时我在 k 的工作区里看到了两个还没提交的结果（11:29、11:35 的 JSON）：

- K1（带内全双工，自由振荡本振 f3dB = 15 kHz，杂波 +40 dB）：钢人比白送相位的上界差 15.4 dB，净余量 15.8 dB。命中。
- K2（子带全双工）：按 TR 38.803 §6.1.11.2 的基站相噪模型（Model 2，缩到 28 GHz），漏进上行子带的功率比下行杂波低 54.8 dB，低于热噪声，按 criterion.md 写好的纸面门判不中。同一个台换成终端级的相噪（§6.1.10）或 h05 稳健性检验用的 200 kHz 环路带宽模型，钢人就比上界差 3.3 dB 和 14.9 dB。

两个结果放在一起：这个机制的余量有多大，取决于相噪取哪一档。K1 和 h05 用的是自由振荡 15 kHz 线宽；标准里给基站的模型干净得多。K1 只跑了自由振荡这一档。

## 内容

K1 的台一处不动，只把本振相位的生成从自由振荡 f3dB = 15 kHz 换成 k 在 K2 里已经实现的 TR 38.803 §6.1.11.2 基站模型（`k2_sbfd_pll_skirt.py` 里的 `synth_tr38803_phase` 及其参数；收发仍共用这一个本振）。主工况照 K1：OFDM，杂波 +40 dB，SNR 网格 1–23 dB 步长 2 dB，每点 220 配对帧，调参 16 帧，钢人池、U、C、D 与 K1 相同，调参在新相噪下重做。种子用 K1 没用过的（调参 20266201，评估 20267201）。

**11:56 加一条读数（看到 k 提交的 K3 结果之后加的，在任何运行之前）。** K3 的范围读数里，相位只是一个公共因子（第二跳单抽头）时钢人照样起不来。所以 K1 的 15 dB 里可能有一部分与杂波无关，只是这一档相噪下频域 PT-RS 加教科书接收机定不住上行信号自己的相位。criterion.md 给 K1 写的对照只有"无相噪、有杂波"，缺"有相噪、无杂波"。补跑：自由振荡 f3dB = 15 kHz 不变，把杂波关掉（其余同 K1 主工况），每点 80 配对帧，读 S 对 U。

实现上只需要给 K1 的脚本加一个相噪模型的开关和一个关杂波的开关。先冒烟（开关取自由振荡时必须逐位复现 k 提交的 K1 主工况 JSON 里前两个 SNR 点的错帧数；不复现就停下报 question）。

## 判读（跑前写下）

读 FER = 0.1 处的 SNR 差，余量 = S 对 U，净余量 = S 对 C，算法同 criterion.md §3。

| 结果 | 条件 | 含义 |
|---|---|---|
| 余量还在 | 余量和净余量都 ≥ 1.0 dB，且各自的配对 95% 区间下界 ≥ 0.5 dB | h05 的机制在标准的基站相噪下仍有可抢的余量 |
| 余量不在 | 余量或净余量 < 0.5 dB | 余量依赖自由振荡这一档的相噪。h05 的题面要么改成"自由振荡或低成本本振"的场景并给出处，要么放下，由 Eric 定 |
| 其间 | 其余 | 记下两个数，不下结论 |

第二条读数的判读：杂波关掉后 S 对 U 仍 ≥ 1.0 dB（或 S 到不了 0.1），说明 K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现；< 0.5 dB 则 K1 的余量确实来自杂波这一项。我的预测：仍 ≥ 1.0 dB 0.55；< 0.5 dB 0.30。

U 的检查：无相噪时 U 与 C 在 FER = 0.1 处相差 ≤ 0.3 dB，否则判读作废（K2 的主工况里 U 比钢人差了 0.56 dB，是上界臂自己的毛病）。

## 资源上限

K1 实测 555 秒墙钟、16 进程，约 2.5 核时。本请求是一次同规模的跑加一次 80 帧的跑，`timeout 20m`、16 进程（≤ 5.3 核时）；超时即停，不重跑。

## 跑前预测（Fable，11:40；看过上面两个未提交的结果）

- 余量还在：0.30；余量不在：0.40；其间：0.30。
- 理由：共用本振时各延迟只留下差分相位，对 1 µs 以内的延迟是高通；基站模型的噪声集中在环路带宽以内，被压掉的多。按 K2 的子带数字粗估，带内差分噪声相对杂波在 −45 dB 上下，杂波 +40 dB 时与热噪声同量级，钢人不处理也只亏 1 dB 左右。这个估计我没有算过积分，只是量级。


=== REQUEST 2: ideas/r26/requests/p26b_k3_pngrade.md ===
# 请求 · p26b_k3_pngrade · K3 的命中是不是只在自由振荡这一档相噪下成立

- 发起：runner f（Fable），2026-12-06 11:55，第 26 轮末。状态：**可发**（≤ 5 核时、无 GPU）。不建卡，结果写进第 26 轮的复盘。
- 依赖：`runner-k` 提交 `9bb0e7dab` 的 `ideas/r26/k3_twohop_relay_pn.py`、`k2_sbfd_pll_skirt.py`（取其中两个 TR 38.803 相噪生成器）、`r26_common_lp.py`、`class_a_teardown_bench.py`。

## 为什么要跑

K3（两跳转发，中继自由振荡本振 f3dB = 15 kHz，60 kHz 子载波间隔）按写死的规则命中：钢人在 4–26 dB 全程 FER ≥ 0.94，白送中继相位的上界 16.4 dB 到 0.1。但同一份结果里的范围读数说明这个命中可能和"两跳""多径"都没有关系：

- 第二跳换成单抽头（相位就是一个公共因子，60 帧）：钢人仍停在 0.60–0.67，上界 0.05。
- 把钢人的软回送换成真数据，多抽头时 20.1 dB 就到 0.1，单抽头时贴着上界。也就是钢人主要差在起步。
- h05 卡自己的诊断里，同一档相噪（16 kHz）下无杂波的半双工臂 FER 约 0.99，加 8 点时域 PT-RS 后零错。

所以更可能的解释是：自由振荡 15 kHz 这一档相噪，超出了频域 PT-RS 加教科书接收机能起步的范围。这一档相噪对中继或星上本振现实不现实，是 R2 的问题。

## 内容

K3 的台一处不动，只把中继相噪换两档，各跑主工况（多抽头）和单抽头两个：

1. TR 38.803 §6.1.11.2 的基站模型（k 在 K2 里用的 Model 2，缩到 28 GHz）；
2. TR 38.803 §6.1.10 的终端级模型（k 在 K2 的范围读数里用的）。

OFDM，SNR 网格 4–26 dB 步长 2 dB，每点 80 配对帧，调参 16 帧并在各档下重做，钢人池、U、C、D 与 K3 相同。种子用 K3 没用过的。冒烟：相噪开关取自由振荡 15 kHz 时，前两个 SNR 点的错帧数必须复现 k 提交的 `k3_summary.json`，否则停下报 question。

## 判读（跑前写下）

余量 = S 对 U，净余量 = S 对 C，读法同 criterion.md §3（S 到不了 0.1 时读地板倍数）。

| 结果 | 条件 | 含义 |
|---|---|---|
| 只在自由振荡档成立 | 两档相噪下，多抽头的余量或净余量都 < 0.5 dB（地板读法 < 2.5×） | K3 的命中出在相噪档次上，不是"发端相位经多径"这个结构。它不支持标准，也不算第二处余量 |
| 结构上有余量 | 终端级那一档下，多抽头命中（≥ 1.0 dB 或 ≥ 5×，余量和净余量都要），而单抽头不命中 | "发端一侧的快变相位经多径"是 h05 之外的第二处，X2 划得太宽；下一步按 GATES §2 做第二个探针 |
| 其间 | 其余 | 记下各档的数，不下结论 |

## 资源上限

K3 实测 983 秒墙钟、16 进程（约 4.4 核时，每点 220 帧加范围读数）。本请求两档 × 两个工况 × 80 帧，约为它的 0.7 倍；`timeout 18m`、16 进程（≤ 4.8 核时）。超时即停，不重跑。

## 跑前预测（Fable，11:55；看过 k 提交的 K3 结果）

- 只在自由振荡档成立：0.70；结构上有余量：0.10；其间：0.20。


=== SCRIPT 1: ideas/r26/probes/p26a_k1_bspn/p26a_k1_bspn.py ===
#!/usr/bin/env python3
"""Request p26a_k1_bspn: Does K1's headroom survive under 3GPP TR 38.803 BS phase noise,
and does free-running 15 kHz LO fail even with clutter turned off?

Origin & D18 provenance:
  - Derived from `runner-k` commit `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763` (`k1_ibfd_shared_lo.py`
    and `k2_sbfd_pll_skirt.py`).
  - Why not called directly via CLI: `k1_ibfd_shared_lo._eval_k1_trial` hardcodes free-running
    `generate_oscillator_phase(..., 15 kHz)` and `P_clut = 10**(cnr_db/10)` without switches for
    `BS_TR38803_61112_28GHz` or `clutter_off`.
  - Reuses `build_k1_numerology`, `ul_receiver_ptrs_r3` verbatim from `k1_ibfd_shared_lo` and
    `tr38803_bs_61112_ssb_psd_linear`, `synth_psd_phase`, `analytical_step_variance_1x` verbatim
    from `k2_sbfd_pll_skirt`.
  - Adds ONLY two switches (`pn_mode` and `clutter_off`), a bit-exact smoke check against `k1_summary.json`
    (`--smoke-repro`), and the pre-registered readout table from `ideas/r26/requests/p26a_k1_bspn.md`.
"""
import os
for _env_k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env_k, "1")

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from typing import Dict, List, Optional, Sequence

import numpy as np

from class_a_teardown_bench import (
    CONST_16QAM,
    add_cpp,
    generate_oscillator_phase,
    rx_adc_lpf_decim,
    save_r26_json,
    shift_4x_cubic,
    steelman_domtap_isaa,
    steelman_indep_multitap,
    steelman_joint_bem_pa,
    steelman_redundant_cal_angsync,
    tune_r1_grid_auto_expand,
    tx_dac_rrc,
    ula_steering,
)
from k1_ibfd_shared_lo import build_k1_numerology, ul_receiver_ptrs_r3
from k2_sbfd_pll_skirt import (
    analytical_step_variance_1x,
    synth_psd_phase,
    tr38803_bs_61112_ssb_psd_linear,
)
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer

RUNNER_K_COMMIT = "74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763"
_SIG2_CACHE: Dict[str, float] = {}


def _sha256_file(path_str: str) -> str:
    return hashlib.sha256(Path(path_str).read_bytes()).hexdigest()


def _get_pn_rx_params(fs_1x: float, pn_mode: str, f3db_hz: float = 15e3) -> tuple[float, float]:
    Ts = 1.0 / fs_1x
    if pn_mode == "FREE_15kHz":
        return 1.0, 4.0 * math.pi * f3db_hz * Ts
    if pn_mode == "BS_TR38803_61112_28GHz":
        if pn_mode not in _SIG2_CACHE:
            _SIG2_CACHE[pn_mode] = analytical_step_variance_1x(fs_1x, pn_mode, fc_ghz=28.0)
        return math.exp(-2.0 * math.pi * 112e3 * Ts), _SIG2_CACHE[pn_mode]
    raise ValueError(f"Unknown pn_mode={pn_mode}")


def _eval_p26a_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (
        trial_idx, base_seed, snr_grid, cnr_db, pn_mode, clutter_off, M_R, waveform, r1_cfg, run_all_sm
    ) = args_tup
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    ul_lags = num["ul_lags"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    osr = 4
    Ntot = M * Nsym
    L_lead, L_tail = Nsym, Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-8, 0)
    pos_lags = np.arange(0, 23)

    df_hz = 60e3
    fs_1x = N * df_hz
    fs_4x = fs_1x * osr
    Ts = 1.0 / fs_1x
    dt = Ts / osr
    rho_rx, sig2_1x = _get_pn_rx_params(fs_1x, pn_mode, f3db_hz=15e3)
    P_clut = 0.0 if clutter_off else (10.0 ** (cnr_db / 10.0))

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    # Continuous DL waveform (keep RNG draw identical even when clutter_off=True)
    X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
    x_dl_1x = add_cpp(AH_mod @ X_dl, Ncp, c1).T.ravel()
    x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
    act_4x = slice(L_lead * osr, (L_lead + Ntot) * osr)
    dl_sc = 1.0 / math.sqrt(float(np.mean(np.abs(x_dl_4x[act_4x]) ** 2)))
    x_dl_1x *= dl_sc
    x_dl_4x *= dl_sc
    if clutter_off:
        x_dl_1x = np.zeros_like(x_dl_1x)
        x_dl_4x = np.zeros_like(x_dl_4x)

    if pn_mode == "FREE_15kHz":
        phi_bs_4x = generate_oscillator_phase(rng, M_len * osr, 4.0 * math.pi * 15e3 * dt)
    elif pn_mode == "BS_TR38803_61112_28GHz":
        phi_bs_4x = synth_psd_phase(rng, M_len * osr, fs_4x, lambda f: tr38803_bs_61112_ssb_psd_linear(f, 28.0))
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    phi_bs_1x = phi_bs_4x[::osr]

    Q_c = 5
    taus = np.sort(np.array([2.2, 5.1, 8.4, 11.7, 14.6]) + rng.uniform(-0.4, 0.4, size=Q_c))
    pw = np.exp(-0.10 * np.arange(Q_c))
    pw /= np.sum(pw)
    th_c = np.linspace(-1.0, 1.0, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
    Y_clut_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    Y_clut_nopn_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    for q in range(Q_c):
        tau_4x = taus[q] * osr
        cq = math.sqrt(P_clut * pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal()) * ula_steering(M_R, th_c[q])
        if not clutter_off:
            idx_f = np.arange(M_len * osr) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_len * osr - 1)
            i1 = np.clip(i0 + 1, 0, M_len * osr - 1)
            fr = idx_f - np.floor(idx_f)
            ph_del = (1.0 - fr) * phi_bs_4x[i0] + fr * phi_bs_4x[i1]
            sh_x = shift_4x_cubic(x_dl_4x, tau_4x)
            Y_clut_4x += cq[:, None] * (sh_x * np.exp(1j * (ph_del - phi_bs_4x)))[None, :]
            Y_clut_nopn_4x += cq[:, None] * sh_x[None, :]
    if clutter_off:
        Y_clut = np.zeros((M_R, Ntot), dtype=np.complex128)
        Y_clut_nopn = np.zeros((M_R, Ntot), dtype=np.complex128)
    else:
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
        Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

    info_bits, pay_syms = codec.encode_slot(rng)
    X_ul_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_ul_true[payload_bins, m] = pay_mat[:, idx_m]
    s_ul_unit = np.hstack([add_cpp(AH_mod @ X_ul_true[:, m], Ncp, c1) for m in range(M)])
    s_ul_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_ul_unit])

    H_ul_true = np.zeros((M_R, len(ul_lags)), dtype=np.complex128)
    for lp in range(len(ul_lags)):
        th_u = float(rng.uniform(-0.85, 0.85))
        g_u = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0 * len(ul_lags))
        H_ul_true[:, lp] = g_u * ula_steering(M_R, th_u)
    Y_ul_unit = np.zeros((M_R, Ntot), dtype=np.complex128)
    for lp_i, lp in enumerate(ul_lags):
        Y_ul_unit += H_ul_true[:, lp_i : lp_i + 1] * s_ul_pad[8 + np.arange(Ntot) - int(lp)][None, :]
    Y_ul_imp_unit = Y_ul_unit * np.exp(-1j * phi_bs_1x[n_idx])[None, :]

    W_th = (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot))) / math.sqrt(2.0)

    if clutter_off:
        S_u_imp = np.zeros((1, Ntot), dtype=np.complex128)
        S_u_cln = np.zeros((1, Ntot), dtype=np.complex128)
        S_u_imp_pinv = np.zeros((Ntot, 1), dtype=np.complex128)
        S_u_cln_pinv = np.zeros((Ntot, 1), dtype=np.complex128)
    else:
        S_u_imp_list, S_u_cln_list = [], []
        idx_4x_all = np.arange(M_len * osr)
        for l4 in range(0, 68):
            il = np.clip(idx_4x_all - l4, 0, M_len * osr - 1)
            S_u_imp_list.append(rx_adc_lpf_decim(x_dl_4x[il] * np.exp(1j * (phi_bs_4x[il] - phi_bs_4x)), osr=osr)[n_idx])
            S_u_cln_list.append(rx_adc_lpf_decim(x_dl_4x[il], osr=osr)[n_idx])
        for l1 in pre_lags:
            S_u_imp_list.append(x_dl_1x[n_idx - int(l1)] * np.exp(1j * (phi_bs_1x[n_idx - int(l1)] - phi_bs_1x[n_idx])))
            S_u_cln_list.append(x_dl_1x[n_idx - int(l1)])
        S_u_imp = np.array(S_u_imp_list)
        S_u_cln = np.array(S_u_cln_list)
        S_u_imp_pinv = S_u_imp.conj().T @ np.linalg.pinv(S_u_imp @ S_u_imp.conj().T + 1e-4 * np.eye(len(S_u_imp)))
        S_u_cln_pinv = S_u_cln.conj().T @ np.linalg.pinv(S_u_cln @ S_u_cln.conj().T + 1e-4 * np.eye(len(S_u_cln)))

    def run_steelman_variant(sm_name: str, Y_obs: np.ndarray, P_ul: float, true_data: Optional[np.ndarray] = None) -> int:
        Y_ul_sub = np.zeros_like(Y_obs)
        dec_fin = None
        for out_it in range(2):
            Y_cl_in = Y_obs - Y_ul_sub
            if sm_name == "S1_MultiTapLS":
                Y_cl_res = Y_cl_in - (Y_cl_in @ S_u_cln_pinv) @ S_u_cln
                ph_ul = np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S2_CommonWiener_BEM":
                Y_cl_res, ph_f = steelman_joint_bem_pa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, sig2_1x, pre_lags=pre_lags, bem_order=int(r1_cfg["bem_order"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s2_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S3_DomTap":
                Y_cl_res, ph_f = steelman_domtap_isaa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, damp=float(r1_cfg["dom_damp"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s3_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S4_IndepTapFusion":
                Y_cl_res, ph_f = steelman_indep_multitap(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg["k_taps"]), damp=0.85
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s4_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S5_RedCal_AngSync_X7":
                Y_cl_res, ph_f, _ = steelman_redundant_cal_angsync(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg.get("k_taps_x7", 5)), win_half=int(r1_cfg.get("win_half", 3))
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s5_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            else:
                raise ValueError(f"Unknown sm_name={sm_name}")

            Y_for_ul = Y_cl_res + Y_ul_sub
            dec_fin, Y_ul_sub = ul_receiver_ptrs_r3(
                Y_for_ul, ph_ul, num, P_ul, sig2_1x, n_r3_rounds=2 if out_it == 0 else 3, true_X_ul=true_data
            )
        return score_slot_fer(dec_fin, info_bits)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        P_ul = 10.0 ** (float(snr_db) / 10.0)
        sqP = math.sqrt(P_ul)
        Y_imp = Y_clut + sqP * Y_ul_imp_unit + W_th
        Y_ctl = Y_clut_nopn + sqP * Y_ul_unit + W_th

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else (
                "S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7"
            )
            for sm in sm_list:
                out_res.setdefault(sm, {})[float(snr_db)] = run_steelman_variant(sm, Y_imp, P_ul)
            continue

        Y_u_sub = np.zeros_like(Y_imp)
        dec_u = None
        for out_it in range(2):
            Y_u_cl = Y_imp - Y_u_sub
            Y_u_for_ul = (Y_u_cl - (Y_u_cl @ S_u_imp_pinv) @ S_u_imp) + Y_u_sub
            dec_u, Y_u_sub = ul_receiver_ptrs_r3(Y_u_for_ul, phi_bs_1x[n_idx], num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_u = score_slot_fer(dec_u, info_bits)

        fe_c = run_steelman_variant(chosen_sm, Y_ctl, P_ul)
        Y_uc_sub = np.zeros_like(Y_ctl)
        dec_uc = None
        for out_it in range(2):
            Y_uc_cl = Y_ctl - Y_uc_sub
            Y_uc_for_ul = (Y_uc_cl - (Y_uc_cl @ S_u_cln_pinv) @ S_u_cln) + Y_uc_sub
            dec_uc, Y_uc_sub = ul_receiver_ptrs_r3(Y_uc_for_ul, np.zeros(Ntot), num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_uc = score_slot_fer(dec_uc, info_bits)

        fe_s = run_steelman_variant(chosen_sm, Y_imp, P_ul)
        fe_d = run_steelman_variant(chosen_sm, Y_imp, P_ul, true_data=X_ul_true)
        fe_x7 = fe_s if chosen_sm == "S5_RedCal_AngSync_X7" else run_steelman_variant("S5_RedCal_AngSync_X7", Y_imp, P_ul)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc),
            ("D_true_data", fe_d), ("S5_RedCal_AngSync_X7", fe_x7),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def _tune_r1_k1(
    pn_mode: str,
    clutter_off: bool,
    n_tune: int,
    seed_tune: int,
    tune_snrs: Sequence[float],
    M_R: int,
    map_trials,
) -> Dict[str, object]:
    r1_base = {
        "bem_order": 24, "dom_damp": 0.85, "k_taps": 5, "k_taps_x7": 5, "win_half": 3,
        "s2_ul_transfer": True, "s3_ul_transfer": True, "s4_ul_transfer": True, "s5_ul_transfer": True,
        "best_sm": "S4_IndepTapFusion",
    }
    if clutter_off:
        r1_base["best_sm"] = "S1_MultiTapLS"
        for k in ("s2_ul_transfer", "s3_ul_transfer", "s4_ul_transfer", "s5_ul_transfer"):
            r1_base[k] = False
        return {"skipped_reason": "clutter_off_x_dl_zero_all_sm_identical_to_S1", "frozen_r1_cfg": r1_base}

    def eval_r1_cfg(cfg_override: Dict[str, object], target_arm: str) -> float:
        cfg_try = {**r1_base, **cfg_override}
        tasks = [(i, seed_tune, tune_snrs, 40.0, pn_mode, False, M_R, "OFDM", cfg_try, target_arm) for i in range(n_tune)]
        rows = map_trials(tasks)
        return float(np.mean([r[target_arm][s] for r in rows for s in tune_snrs]))

    r1_bem = tune_r1_grid_auto_expand(
        lambda d: eval_r1_cfg({"bem_order": int(d)}, "S2_CommonWiener_BEM"),
        init_grid=[12, 24, 48],
        expand_low=lambda lo: int(lo // 2) if lo >= 8 else None,
        expand_high=lambda hi: int(hi + 24) if hi < 120 else None,
    )
    r1_base["bem_order"] = int(r1_bem["best_param"])

    r1_damp = tune_r1_grid_auto_expand(
        lambda dm: eval_r1_cfg({"dom_damp": float(dm)}, "S3_DomTap"),
        init_grid=[0.55, 0.75, 0.90],
        expand_low=lambda lo: round(lo - 0.15, 2) if lo >= 0.35 else None,
        expand_high=lambda hi: round(hi + 0.05, 2) if hi <= 0.93 else None,
    )
    r1_base["dom_damp"] = float(r1_damp["best_param"])

    r1_ktaps = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps": int(k)}, "S4_IndepTapFusion"),
        init_grid=[2, 5, 8],
        expand_low=lambda lo: 1 if lo == 2 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps"] = int(r1_ktaps["best_param"])

    r1_kx7 = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps_x7": int(k)}, "S5_RedCal_AngSync_X7"),
        init_grid=[3, 5, 8],
        expand_low=lambda lo: 2 if lo == 3 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps_x7"] = int(r1_kx7["best_param"])

    r1_win = tune_r1_grid_auto_expand(
        lambda w: eval_r1_cfg({"win_half": int(w)}, "S5_RedCal_AngSync_X7"),
        init_grid=[1, 3, 6],
        expand_high=lambda hi: int(hi + 3) if hi < 15 else None,
    )
    r1_base["win_half"] = int(r1_win["best_param"])

    for ul_sw_key, sm_key in (
        ("s2_ul_transfer", "S2_CommonWiener_BEM"),
        ("s3_ul_transfer", "S3_DomTap"),
        ("s4_ul_transfer", "S4_IndepTapFusion"),
        ("s5_ul_transfer", "S5_RedCal_AngSync_X7"),
    ):
        sc_t = eval_r1_cfg({ul_sw_key: True}, sm_key)
        sc_f = eval_r1_cfg({ul_sw_key: False}, sm_key)
        r1_base[ul_sw_key] = bool(sc_t <= sc_f)

    tasks_all = [(i, seed_tune, tune_snrs, 40.0, pn_mode, False, M_R, "OFDM", r1_base, True) for i in range(n_tune)]
    rows_all = map_trials(tasks_all)
    all_sm_pool = ("S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7")
    sm_tune_scores = {
        sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs]))
        for sm in all_sm_pool
    }
    r1_base["best_sm"] = min(sm_tune_scores, key=sm_tune_scores.get)
    return {
        "tune_snrs": list(tune_snrs),
        "bem_order": r1_bem,
        "dom_damp": r1_damp,
        "k_taps": r1_ktaps,
        "k_taps_x7": r1_kx7,
        "win_half_x7": r1_win,
        "sm_tune_scores": sm_tune_scores,
        "frozen_r1_cfg": r1_base,
    }


def _collect_arms(rows, snrs: Sequence[float]):
    arms = list(rows[0].keys())
    return {a: {float(s): [int(r[a][float(s)]) for r in rows] for s in snrs} for a in arms}


def run_smoke_repro(k1_json_path: str, workers: int, out_json: str) -> Dict[str, object]:
    """Bit-exact reproduction gate against `runner-k`'s `k1_summary.json` under `FREE_15kHz` + `+40 dB` clutter."""
    t0 = time.time()
    ref = json.loads(Path(k1_json_path).read_text())

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26a_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26a_trial, tasks))

    r1_res = _tune_r1_k1("FREE_15kHz", False, 16, 20266101, [17.0, 21.0], 4, map_trials)
    r1_cfg = r1_res["frozen_r1_cfg"]
    ref_cfg = ref["r1_tuning"]["frozen_r1_cfg"]

    check_snrs = [1.0, 3.0, 13.0, 15.0]
    eval_rows = map_trials([(i, 20267101, check_snrs, 40.0, "FREE_15kHz", False, 4, "OFDM", r1_cfg, False) for i in range(220)])
    acc = _collect_arms(eval_rows, check_snrs)

    mismatches = []
    if r1_cfg != ref_cfg:
        mismatches.append({"stage": "r1_frozen_cfg", "got": r1_cfg, "expected": ref_cfg})

    got_counts = {}
    exp_counts = {}
    for s in check_snrs:
        sk = f"{s:.1f}dB"
        ref_row = ref["primary_ofdm_cnr40"]["curves"][sk]["err_counts"]
        exp_counts[sk] = ref_row
        got_counts[sk] = {}
        for arm_k, exp_v in ref_row.items():
            got_v = int(np.sum(acc[arm_k][s]))
            got_counts[sk][arm_k] = got_v
            if got_v != int(exp_v):
                mismatches.append({"snr": sk, "arm": arm_k, "got": got_v, "expected": int(exp_v)})

    smoke_ok = len(mismatches) == 0
    payload = {
        "mode": "smoke_repro_k1",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "smoke_ok": smoke_ok,
        "r1_tuning": r1_res,
        "got_err_counts": got_counts,
        "expected_err_counts": exp_counts,
        "mismatches": mismatches,
    }
    save_r26_json(out_json, payload, config={"mode": "smoke_repro_k1", "workers": workers, "runner_k_commit": RUNNER_K_COMMIT}, has_pd_gate=False)
    print(json.dumps({"smoke_ok": smoke_ok, "elapsed_sec": payload["elapsed_sec"], "got_err_counts": got_counts, "mismatches": mismatches}, indent=2))
    if not smoke_ok:
        print("SMOKE_MISMATCH: status question", file=sys.stderr)
        sys.exit(2)
    return payload


def run_p26a_full(workers: int, n_tune: int, n_eval_bs: int, n_eval_clut_off: int, out_json: str) -> Dict[str, object]:
    t0 = time.time()
    snr_grid = [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0]
    seed_tune_bs = 20266201
    seed_eval_bs = 20267201
    seed_eval_clut_off = 20268201

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26a_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26a_trial, tasks))

    # 1. Primary p26a run: K1 testbed with TR 38.803 §6.1.11.2 BS Model 2 (28 GHz)
    # Include both transition SNRs [5, 7, 9, 11] and floor SNRs [17, 21] so R1 never ties on 0/16 errors at high SNR.
    tune_snrs_bs = [5.0, 7.0, 9.0, 11.0, 17.0, 21.0]
    r1_bs = _tune_r1_k1("BS_TR38803_61112_28GHz", False, n_tune, seed_tune_bs, tune_snrs_bs, 4, map_trials)
    cfg_bs = r1_bs["frozen_r1_cfg"]
    rows_bs = map_trials([(i, seed_eval_bs, snr_grid, 40.0, "BS_TR38803_61112_28GHz", False, 4, "OFDM", cfg_bs, False) for i in range(n_eval_bs)])
    acc_bs = _collect_arms(rows_bs, snr_grid)
    verdict_bs = evaluate_criterion_v2(
        snr_grid, acc_bs["U_imp"], acc_bs["S_imp"], acc_bs["C_clean_S"],
        fer_u_ctl=acc_bs["U_clean"], fer_d_imp=acc_bs["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=min(200, n_eval_bs),
    )
    verdict_bs_x7 = evaluate_criterion_v2(
        snr_grid, acc_bs["U_imp"], acc_bs["S5_RedCal_AngSync_X7"], acc_bs["C_clean_S"],
        fer_u_ctl=acc_bs["U_clean"], fer_d_imp=acc_bs["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=min(200, n_eval_bs),
    )

    # 2. Clutter-off readout (11:56 addition): FREE_15kHz, clutter_off=True, N=80 paired frames
    r1_co = _tune_r1_k1("FREE_15kHz", True, n_tune, seed_tune_bs + 50, [17.0, 21.0], 4, map_trials)
    cfg_co = r1_co["frozen_r1_cfg"]
    rows_co = map_trials([(i, seed_eval_clut_off, snr_grid, 0.0, "FREE_15kHz", True, 4, "OFDM", cfg_co, False) for i in range(n_eval_clut_off)])
    acc_co = _collect_arms(rows_co, snr_grid)
    verdict_co = evaluate_criterion_v2(
        snr_grid, acc_co["U_imp"], acc_co["S_imp"], acc_co["C_clean_S"],
        fer_u_ctl=acc_co["U_clean"], fer_d_imp=acc_co["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=n_eval_clut_off,
    )

    # Pre-registered decision table evaluation (`ideas/r26/requests/p26a_k1_bspn.md` lines 25-35)
    u_ctl_bs = verdict_bs.get("snr_at_0.1", {}).get("U_clean")
    c_ctl_bs = verdict_bs.get("snr_at_0.1", {}).get("C_clean_S")
    u_check_bs_diff = (float(u_ctl_bs - c_ctl_bs) if (u_ctl_bs is not None and c_ctl_bs is not None) else None)
    u_check_bs_ok = bool(u_check_bs_diff is not None and abs(u_check_bs_diff) <= 0.30)

    if not u_check_bs_ok:
        bs_table_verdict = "判读作废（无相噪时 U 与 C 在 FER=0.1 处相差 > 0.3 dB）"
    elif verdict_bs["readout_mode"] == "performance_snr_at_fer_0.1":
        hr = float(verdict_bs["headroom_s_vs_u_db"])
        nhr = float(verdict_bs["net_headroom_s_vs_c_db"])
        hr_lo = verdict_bs["headroom_s_vs_u_ci95"][0]
        nhr_lo = verdict_bs["net_headroom_s_vs_c_ci95"][0]
        if hr >= 1.0 and nhr >= 1.0 and hr_lo is not None and nhr_lo is not None and hr_lo >= 0.5 and nhr_lo >= 0.5:
            bs_table_verdict = "余量还在"
        elif hr < 0.5 or nhr < 0.5:
            bs_table_verdict = "余量不在"
        else:
            bs_table_verdict = "其间"
    elif verdict_bs["readout_mode"] == "floor_ratio_top2":
        bs_table_verdict = "余量还在（地板读法命中）" if verdict_bs["HIT"] else "其间"
    else:
        bs_table_verdict = f"异常读数模式: {verdict_bs['readout_mode']}"

    u_ctl_co = verdict_co.get("snr_at_0.1", {}).get("U_clean")
    c_ctl_co = verdict_co.get("snr_at_0.1", {}).get("C_clean_S")
    u_check_co_diff = (float(u_ctl_co - c_ctl_co) if (u_ctl_co is not None and c_ctl_co is not None) else None)
    u_check_co_ok = bool(u_check_co_diff is not None and abs(u_check_co_diff) <= 0.30)

    snr_s_co = verdict_co.get("snr_at_0.1", {}).get("S_imp")
    snr_u_co = verdict_co.get("snr_at_0.1", {}).get("U_imp")
    if not u_check_co_ok:
        co_table_verdict = "判读作废（无相噪时 U 与 C 在 FER=0.1 处相差 > 0.3 dB）"
    elif verdict_co["readout_mode"] == "floor_ratio_top2" or snr_s_co is None:
        co_table_verdict = "S 到不了 0.1（仍 ≥ 1.0 dB 分支：K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现）"
    else:
        gap_co = float(snr_s_co - snr_u_co)
        if gap_co >= 1.0:
            co_table_verdict = "S 对 U 仍 ≥ 1.0 dB（K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现）"
        elif gap_co < 0.5:
            co_table_verdict = "S 对 U < 0.5 dB（K1 的余量确实来自杂波这一项）"
        else:
            co_table_verdict = "其间（0.5 dB ≤ S 对 U < 1.0 dB）"

    here = Path(__file__).resolve().parent
    mod_hashes = {
        Path(__file__).name: _sha256_file(__file__),
    }
    for dep_mod in ("k1_ibfd_shared_lo.py", "k2_sbfd_pll_skirt.py", "r26_common_lp.py", "class_a_teardown_bench.py"):
        for cand_dir in [here] + [Path(p) for p in sys.path if p]:
            cp = cand_dir / dep_mod
            if cp.is_file():
                mod_hashes[dep_mod] = _sha256_file(str(cp))
                break

    payload = {
        "request": "p26a_k1_bspn",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "bs_tr38803_61112_cnr40": {
            "r1_tuning": r1_bs,
            "verdict": verdict_bs,
            "diagnostic_x7_angsync": verdict_bs_x7,
            "u_clean_minus_c_db": u_check_bs_diff,
            "u_check_le_0p3db": u_check_bs_ok,
            "pre_registered_verdict": bs_table_verdict,
        },
        "free15khz_clutter_off": {
            "r1_tuning": r1_co,
            "verdict": verdict_co,
            "u_clean_minus_c_db": u_check_co_diff,
            "u_check_le_0p3db": u_check_co_ok,
            "pre_registered_verdict": co_table_verdict,
        },
    }
    cfg = {
        "runner_k_commit": RUNNER_K_COMMIT,
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "fc_ghz": 28.0, "M_R": 4,
        "snr_grid": snr_grid,
        "n_tune": n_tune, "n_eval_bs": n_eval_bs, "n_eval_clut_off": n_eval_clut_off, "workers": workers,
        "seed_tune_bs": seed_tune_bs, "seed_eval_bs": seed_eval_bs, "seed_eval_clut_off": seed_eval_clut_off,
        "tune_snrs_bs": tune_snrs_bs,
        "sha256": mod_hashes,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def _fmt_opt_db(val: Optional[float]) -> str:
    return f"{val:+.4f} dB" if val is not None else "None"


def print_readout(out_json: str) -> None:
    d = json.loads(Path(out_json).read_text())
    bs = d["bs_tr38803_61112_cnr40"]
    vb = bs["verdict"]
    co = d["free15khz_clutter_off"]
    vc = co["verdict"]

    print("=== p26a_k1_bspn READOUT ===")
    print(f"runner-k base commit: {d['runner_k_commit']} | elapsed_sec: {d['elapsed_sec']}")
    print("\n[1] K1 under TR 38.803 §6.1.11.2 BS Model 2 (fc=28 GHz, CNR=+40 dB, OFDM, N=220)")
    print(f"  R1 selected steelman : {bs['r1_tuning']['frozen_r1_cfg']['best_sm']} | tune scores: {bs['r1_tuning'].get('sm_tune_scores')}")
    print(f"  U clean check        : U_clean - C_clean_S = {_fmt_opt_db(bs['u_clean_minus_c_db'])} (<= 0.3 dB: {bs['u_check_le_0p3db']})")
    print(f"  readout_mode         : {vb['readout_mode']}")
    print(f"  SNR@0.1              : {vb.get('snr_at_0.1')}")
    if "headroom_s_vs_u_db" in vb:
        print(f"  headroom (S - U)     : {_fmt_opt_db(vb['headroom_s_vs_u_db'])}  95% CI {vb['headroom_s_vs_u_ci95']}")
        print(f"  net headroom (S - C) : {_fmt_opt_db(vb['net_headroom_s_vs_c_db'])}  95% CI {vb['net_headroom_s_vs_c_ci95']}")
        print(f"  diag (D - U)         : {_fmt_opt_db(vb.get('diag_d_minus_u_db'))}")
    if "top2_points" in vb:
        print(f"  top2_points          : {vb['top2_points']}")
    print(f"  X7 diagnostic S5     : mode={bs['diagnostic_x7_angsync']['readout_mode']} snr@0.1={bs['diagnostic_x7_angsync'].get('snr_at_0.1')}")
    print(f"  -> PRE-REGISTERED VERDICT (Readout 1): {bs['pre_registered_verdict']}")

    print("\n[2] K1 Free-Running 15 kHz LO with Clutter OFF (OFDM, N=80)")
    print(f"  U clean check        : U_clean - C_clean_S = {_fmt_opt_db(co['u_clean_minus_c_db'])} (<= 0.3 dB: {co['u_check_le_0p3db']})")
    print(f"  readout_mode         : {vc['readout_mode']}")
    print(f"  SNR@0.1              : {vc.get('snr_at_0.1')}")
    if "headroom_s_vs_u_db" in vc:
        print(f"  headroom (S - U)     : {_fmt_opt_db(vc['headroom_s_vs_u_db'])}  95% CI {vc['headroom_s_vs_u_ci95']}")
        print(f"  net headroom (S - C) : {_fmt_opt_db(vc['net_headroom_s_vs_c_db'])}  95% CI {vc['net_headroom_s_vs_c_ci95']}")
        print(f"  diag (D - U)         : {_fmt_opt_db(vc.get('diag_d_minus_u_db'))}")
    if "top2_points" in vc:
        print(f"  top2_points          : {vc['top2_points']}")
    print(f"  -> PRE-REGISTERED VERDICT (Readout 2): {co['pre_registered_verdict']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("smoke", "run", "readout"))
    ap.add_argument("--k1-json", type=str, default="k1_summary.json")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--n-tune", type=int, default=16)
    ap.add_argument("--n-eval", type=int, default=220)
    ap.add_argument("--n-clutter-off", type=int, default=80)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    if args.mode == "smoke":
        run_smoke_repro(args.k1_json, args.workers, args.out)
    elif args.mode == "run":
        run_p26a_full(args.workers, args.n_tune, args.n_eval, args.n_clutter_off, args.out)
        print_readout(args.out)
    elif args.mode == "readout":
        print_readout(args.out)


if __name__ == "__main__":
    main()


=== SCRIPT 2: ideas/r26/probes/p26b_k3_pngrade/p26b_k3_pngrade.py ===
#!/usr/bin/env python3
"""Request p26b_k3_pngrade: Does K3's hit survive under TR 38.803 BS or UE phase-noise models?

Origin & D18 provenance:
  - Derived from `runner-k` commit `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763` (`k3_twohop_relay_pn.py`
    and `k2_sbfd_pll_skirt.py`).
  - Why not called directly via CLI: `k3_twohop_relay_pn._eval_k3_trial` hardcodes free-running
    `generate_oscillator_phase(rng, Ntot, sig2_1x)` without a phase-noise model switch.
  - Reuses `D1_LAGS`, `D2_LAGS`, `_run_u_oracle_k3`, `_run_s_steelman_k3` verbatim from `k3_twohop_relay_pn`,
    and `tr38803_bs_61112_ssb_psd_linear`, `tr38803_ue_6110_ssb_psd_linear`, `synth_psd_phase`,
    `analytical_step_variance_1x` verbatim from `k2_sbfd_pll_skirt`.
  - Adds ONLY the `pn_mode` switch (`FREE_15kHz` / `BS_TR38803_61112_28GHz` / `UE_TR38803_6110_28GHz`),
    a bit-exact smoke check against `k3_summary.json`, and the pre-registered readout table from
    `ideas/r26/requests/p26b_k3_pngrade.md`.
"""
import os
for _env_k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env_k, "1")

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from typing import Dict, Optional, Sequence

import numpy as np

from class_a_teardown_bench import (
    add_cpp,
    generate_oscillator_phase,
    save_r26_json,
    tune_r1_grid_auto_expand,
)
from k1_ibfd_shared_lo import build_k1_numerology
from k2_sbfd_pll_skirt import (
    analytical_step_variance_1x,
    synth_psd_phase,
    tr38803_bs_61112_ssb_psd_linear,
    tr38803_ue_6110_ssb_psd_linear,
)
from k3_twohop_relay_pn import D1_LAGS, D2_LAGS, _run_s_steelman_k3, _run_u_oracle_k3
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer

RUNNER_K_COMMIT = "74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763"
_SIG2_CACHE: Dict[str, float] = {}


def _sha256_file(path_str: str) -> str:
    return hashlib.sha256(Path(path_str).read_bytes()).hexdigest()


def _get_sig2_1x(fs_1x: float, pn_mode: str) -> float:
    Ts = 1.0 / fs_1x
    if pn_mode == "FREE_15kHz":
        return 4.0 * math.pi * 15e3 * Ts
    if pn_mode not in _SIG2_CACHE:
        _SIG2_CACHE[pn_mode] = analytical_step_variance_1x(fs_1x, pn_mode, fc_ghz=28.0)
    return _SIG2_CACHE[pn_mode]


def _eval_p26b_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (trial_idx, base_seed, snr_grid, snr_sr_db, pn_mode, waveform, r1_cfg, run_all_sm, d2_override) = args_tup
    d2_lags_cur = D2_LAGS if d2_override is None else np.asarray(d2_override, dtype=int)
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    Ntot = M * Nsym
    df_hz = 60e3
    fs_1x = N * df_hz
    sig2_1x = _get_sig2_1x(fs_1x, pn_mode)
    active_frac = len(num["active_bins"]) / float(N)
    sigma2_r = active_frac * (10.0 ** (-snr_sr_db / 10.0))

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    info_bits, pay_syms = codec.encode_slot(rng)
    X_s_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_s_true[payload_bins, m] = pay_mat[:, idx_m]
    x_s_td = np.hstack([add_cpp(AH_mod @ X_s_true[:, m], Ncp, c1) for m in range(M)])

    h1 = (rng.standard_normal(len(D1_LAGS)) + 1j * rng.standard_normal(len(D1_LAGS))) / math.sqrt(2.0 * len(D1_LAGS))
    h2 = (rng.standard_normal(len(d2_lags_cur)) + 1j * rng.standard_normal(len(d2_lags_cur))) / math.sqrt(2.0 * len(d2_lags_cur))

    L_pad = 24
    x_s_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_s_td])
    idx_r = L_pad + np.arange(Ntot)
    r_relay_sig = np.zeros(Ntot, dtype=np.complex128)
    for p_i, d1 in enumerate(D1_LAGS):
        r_relay_sig += h1[p_i] * x_s_pad[idx_r - int(d1)]
    w_r = math.sqrt(sigma2_r / 2.0) * (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot))
    G_af = 1.0 / math.sqrt(active_frac * float(np.sum(np.abs(h1) ** 2)) + sigma2_r)

    if pn_mode == "FREE_15kHz":
        phi_r = generate_oscillator_phase(rng, Ntot, sig2_1x)
    elif pn_mode == "BS_TR38803_61112_28GHz":
        phi_r = synth_psd_phase(rng, Ntot, fs_1x, lambda f: tr38803_bs_61112_ssb_psd_linear(f, 28.0))
    elif pn_mode == "UE_TR38803_6110_28GHz":
        phi_r = synth_psd_phase(rng, Ntot, fs_1x, lambda f: tr38803_ue_6110_ssb_psd_linear(f, 28.0))
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")

    x_r_imp = G_af * np.exp(1j * phi_r) * (r_relay_sig + w_r)
    x_r_cln = G_af * (r_relay_sig + w_r)

    x_ri_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_imp])
    x_rc_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_cln])
    y_d_sig_imp = np.zeros(Ntot, dtype=np.complex128)
    y_d_sig_cln = np.zeros(Ntot, dtype=np.complex128)
    for q_i, d2 in enumerate(d2_lags_cur):
        y_d_sig_imp += h2[q_i] * x_ri_pad[idx_r - int(d2)]
        y_d_sig_cln += h2[q_i] * x_rc_pad[idx_r - int(d2)]

    w_d_unit = (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot)) / math.sqrt(2.0)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        sigma2_d = active_frac * (10.0 ** (-float(snr_db) / 10.0))
        sq_d = math.sqrt(sigma2_d)
        y_imp = y_d_sig_imp + sq_d * w_d_unit
        y_ctl = y_d_sig_cln + sq_d * w_d_unit

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
            for sm in sm_list:
                dec_sm = _run_s_steelman_k3(sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True)
                out_res.setdefault(sm, {})[float(snr_db)] = score_slot_fer(dec_sm, info_bits)
            continue

        fe_u = score_slot_fer(_run_u_oracle_k3(y_imp, phi_r, h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_uc_phi = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, 0.0, num, r1_cfg, has_pn=False), info_bits)
        fe_uc_h1 = score_slot_fer(_run_u_oracle_k3(y_ctl, np.zeros(Ntot), h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_c = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_s = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_d = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True, true_X_s=X_s_true), info_bits)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc_phi),
            ("U_clean_phi_and_h1", fe_uc_h1), ("D_true_data", fe_d),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def _tune_r1_k3(pn_mode: str, d2_override: Optional[Sequence[int]], n_tune: int, seed_tune: int, map_trials) -> Dict[str, object]:
    r1_base = {
        "dct_order": 64, "dct_order_s2": 64,
        "prior_scale": 1.0, "prior_scale_s1": 1.0, "prior_scale_s2": 1.0,
        "best_sm": "S3_SampleTridiagMAP",
    }
    tune_snrs = [16.0, 20.0]

    def eval_k3_r1(ovr, target_sm):
        rows = map_trials([(i, seed_tune, tune_snrs, 30.0, pn_mode, "OFDM", {**r1_base, **ovr}, target_sm, d2_override) for i in range(n_tune)])
        return float(np.mean([r[target_sm][s] for r in rows for s in tune_snrs]))

    r1_dct_s1 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order": int(d)}, "S1_RxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order"] = int(r1_dct_s1["best_param"])

    r1_ps_s1 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s1": float(ps)}, "S1_RxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s1"] = float(r1_ps_s1["best_param"])

    r1_dct_s2 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order_s2": int(d)}, "S2_TxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order_s2"] = int(r1_dct_s2["best_param"])

    r1_ps_s2 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s2": float(ps)}, "S2_TxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s2"] = float(r1_ps_s2["best_param"])

    r1_ps_s3 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale": float(ps)}, "S3_SampleTridiagMAP"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale"] = float(r1_ps_s3["best_param"])

    rows_all = map_trials([(i, seed_tune, tune_snrs, 30.0, pn_mode, "OFDM", r1_base, True, d2_override) for i in range(n_tune)])
    sm_names = ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
    sm_scores = {sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs])) for sm in sm_names}
    r1_base["best_sm"] = min(sm_scores, key=sm_scores.get)
    return {
        "dct_order_s1": r1_dct_s1, "prior_scale_s1": r1_ps_s1,
        "dct_order_s2": r1_dct_s2, "prior_scale_s2": r1_ps_s2,
        "prior_scale_s3": r1_ps_s3,
        "sm_tune_scores": sm_scores, "frozen_r1_cfg": r1_base,
    }


def _collect_arms(rows, snrs: Sequence[float]):
    arms = list(rows[0].keys())
    return {a: {float(s): [int(r[a][float(s)]) for r in rows] for s in snrs} for a in arms}


def run_smoke_repro(k3_json_path: str, workers: int, out_json: str) -> Dict[str, object]:
    """Bit-exact reproduction gate against `runner-k`'s `k3_summary.json` under `FREE_15kHz`."""
    t0 = time.time()
    ref = json.loads(Path(k3_json_path).read_text())

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26b_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26b_trial, tasks))

    r1_res = _tune_r1_k3("FREE_15kHz", None, 16, 20266301, map_trials)
    r1_cfg = r1_res["frozen_r1_cfg"]
    ref_cfg = ref["r1_tuning"]["frozen_r1_cfg"]

    check_snrs = [4.0, 6.0, 8.0]
    eval_rows = map_trials([(i, 20267301, check_snrs, 30.0, "FREE_15kHz", "OFDM", r1_cfg, False, None) for i in range(220)])
    acc = _collect_arms(eval_rows, check_snrs)

    mismatches = []
    if r1_cfg != ref_cfg:
        mismatches.append({"stage": "r1_frozen_cfg", "got": r1_cfg, "expected": ref_cfg})

    got_counts = {}
    exp_counts = {}
    for s in check_snrs:
        sk = f"{s:.1f}dB"
        ref_row = ref["primary_ofdm"]["curves"][sk]["err_counts"]
        exp_counts[sk] = ref_row
        got_counts[sk] = {}
        for arm_k, exp_v in ref_row.items():
            got_v = int(np.sum(acc[arm_k][s]))
            got_counts[sk][arm_k] = got_v
            if got_v != int(exp_v):
                mismatches.append({"snr": sk, "arm": arm_k, "got": got_v, "expected": int(exp_v)})

    smoke_ok = len(mismatches) == 0
    payload = {
        "mode": "smoke_repro_k3",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "smoke_ok": smoke_ok,
        "r1_tuning": r1_res,
        "got_err_counts": got_counts,
        "expected_err_counts": exp_counts,
        "mismatches": mismatches,
    }
    save_r26_json(out_json, payload, config={"mode": "smoke_repro_k3", "workers": workers, "runner_k_commit": RUNNER_K_COMMIT}, has_pd_gate=False)
    print(json.dumps({"smoke_ok": smoke_ok, "elapsed_sec": payload["elapsed_sec"], "got_err_counts": got_counts, "mismatches": mismatches}, indent=2))
    if not smoke_ok:
        print("SMOKE_MISMATCH: status question", file=sys.stderr)
        sys.exit(2)
    return payload


def _below_half_criterion(v: Dict[str, object]) -> bool:
    """`p26b_k3_pngrade.md`: 余量或净余量 < 0.5 dB（地板读法 < 2.5x）."""
    mode = v.get("readout_mode")
    if mode == "performance_snr_at_fer_0.1":
        return bool(float(v["headroom_s_vs_u_db"]) < 0.5 or float(v["net_headroom_s_vs_c_db"]) < 0.5)
    if mode == "floor_ratio_top2":
        pts = list(v["top2_points"].values())
        return any(float(p["headroom_ratio_S_over_U"]) < 2.5 or float(p["net_ratio_S_over_C"]) < 2.5 for p in pts)
    return False


def run_p26b_full(workers: int, n_tune: int, n_eval: int, out_json: str) -> Dict[str, object]:
    t0 = time.time()
    snr_grid = [4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 26.0]

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26b_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26b_trial, tasks))

    specs = [
        ("bs_multitap", "BS_TR38803_61112_28GHz", None, 20266401, 20267401),
        ("bs_singletap", "BS_TR38803_61112_28GHz", [0], 20266451, 20267451),
        ("ue_multitap", "UE_TR38803_6110_28GHz", None, 20266501, 20267501),
        ("ue_singletap", "UE_TR38803_6110_28GHz", [0], 20266551, 20267551),
    ]
    results = {}
    seed_log = {}
    for key, pn_mode, d2_ovr, s_tune, s_eval in specs:
        r1_info = _tune_r1_k3(pn_mode, d2_ovr, n_tune, s_tune, map_trials)
        r1_cfg = r1_info["frozen_r1_cfg"]
        rows = map_trials([(i, s_eval, snr_grid, 30.0, pn_mode, "OFDM", r1_cfg, False, d2_ovr) for i in range(n_eval)])
        acc = _collect_arms(rows, snr_grid)
        verdict = evaluate_criterion_v2(
            snr_grid, acc["U_imp"], acc["S_imp"], acc["C_clean_S"],
            fer_u_ctl=acc["U_clean"], fer_d_imp=acc["D_true_data"],
            thr_db=1.0, thr_ratio=5.0, min_n_frames=n_eval,
        )
        clean_h1_curve = {f"{s:.1f}dB": round(float(np.mean(acc["U_clean_phi_and_h1"][s])), 5) for s in snr_grid}
        results[key] = {
            "pn_mode": pn_mode,
            "d2_lags": D2_LAGS.tolist() if d2_ovr is None else list(d2_ovr),
            "r1_tuning": r1_info,
            "verdict": verdict,
            "clean_u_with_h1_curve": clean_h1_curve,
        }
        seed_log[key] = {"seed_tune": s_tune, "seed_eval": s_eval}

    v_bs_m = results["bs_multitap"]["verdict"]
    v_ue_m = results["ue_multitap"]["verdict"]
    v_ue_s = results["ue_singletap"]["verdict"]

    if _below_half_criterion(v_bs_m) and _below_half_criterion(v_ue_m):
        table_verdict = "只在自由振荡档成立"
    elif bool(v_ue_m["HIT"]) and (not bool(v_ue_s["HIT"])):
        table_verdict = "结构上有余量"
    else:
        table_verdict = "其间"

    here = Path(__file__).resolve().parent
    mod_hashes = {Path(__file__).name: _sha256_file(__file__)}
    for dep_mod in ("k3_twohop_relay_pn.py", "k2_sbfd_pll_skirt.py", "k1_ibfd_shared_lo.py", "r26_common_lp.py", "class_a_teardown_bench.py"):
        for cand_dir in [here] + [Path(p) for p in sys.path if p]:
            cp = cand_dir / dep_mod
            if cp.is_file():
                mod_hashes[dep_mod] = _sha256_file(str(cp))
                break

    payload = {
        "request": "p26b_k3_pngrade",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "conditions": results,
        "pre_registered_verdict": table_verdict,
    }
    cfg = {
        "runner_k_commit": RUNNER_K_COMMIT,
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "fc_ghz": 28.0, "snr_sr_db": 30.0,
        "d1_lags": D1_LAGS.tolist(),
        "snr_grid": snr_grid,
        "n_tune": n_tune, "n_eval": n_eval, "workers": workers,
        "seeds": seed_log,
        "sha256": mod_hashes,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def _fmt_opt_db(val: Optional[float]) -> str:
    return f"{val:+.4f} dB" if val is not None else "None"


def print_readout(out_json: str) -> None:
    d = json.loads(Path(out_json).read_text())
    print("=== p26b_k3_pngrade READOUT ===")
    print(f"runner-k base commit: {d['runner_k_commit']} | elapsed_sec: {d['elapsed_sec']}")
    for key, blk in d["conditions"].items():
        v = blk["verdict"]
        print(f"\n[{key}] pn_mode={blk['pn_mode']} d2_lags={blk['d2_lags']}")
        print(f"  R1 selected steelman : {blk['r1_tuning']['frozen_r1_cfg']['best_sm']} | tune scores: {blk['r1_tuning']['sm_tune_scores']}")
        print(f"  readout_mode         : {v['readout_mode']} | HIT={v['HIT']} | clean_control_ok={v['clean_control_ok']}")
        print(f"  SNR@0.1              : {v.get('snr_at_0.1')}")
        if "headroom_s_vs_u_db" in v:
            print(f"  headroom (S - U)     : {_fmt_opt_db(v['headroom_s_vs_u_db'])}  95% CI {v['headroom_s_vs_u_ci95']}")
            print(f"  net headroom (S - C) : {_fmt_opt_db(v['net_headroom_s_vs_c_db'])}  95% CI {v['net_headroom_s_vs_c_ci95']}")
            print(f"  diag (D - U)         : {_fmt_opt_db(v.get('diag_d_minus_u_db'))}")
        if "top2_points" in v:
            print(f"  top2_points          : {v['top2_points']}")
    print(f"\n-> PRE-REGISTERED VERDICT: {d['pre_registered_verdict']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("smoke", "run", "readout"))
    ap.add_argument("--k3-json", type=str, default="k3_summary.json")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--n-tune", type=int, default=16)
    ap.add_argument("--n-eval", type=int, default=80)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    if args.mode == "smoke":
        run_smoke_repro(args.k3_json, args.workers, args.out)
    elif args.mode == "run":
        run_p26b_full(args.workers, args.n_tune, args.n_eval, args.out)
        print_readout(args.out)
    elif args.mode == "readout":
        print_readout(args.out)


if __name__ == "__main__":
    main()


=== IMPORTED BASE FUNCTIONS FROM runner-k 74fd2016e (k2_sbfd_pll_skirt.py lines 58-120) ===
def tr38803_bs_61112_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.11.2 Eqs. (6.1.11.2-1..3) & Table 6.1.11.2-1 Model 2 (BS, GaAs-based, Loop BW = 112 kHz)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    fc_hz = fc_ghz * 1e9

    def comp(fom: float, fz: float, p_mw: float, k: int) -> np.ndarray:
        psd0 = fom + 20.0 * math.log10(fc_hz) - 10.0 * math.log10(p_mw)
        num = 1.0 if math.isinf(fz) else (1.0 + (f / fz) ** k)
        return (10.0 ** (psd0 / 10.0)) * num / (1.0 + (f ** k))

    s_in = comp(-240.0, float("inf"), 10.0, 2) + comp(-245.0, 1.0e4, 20.0, 1)
    s_out = comp(-187.0, 8.0e6, 50.0, 2) + comp(-130.0, float("inf"), 50.0, 3)
    return np.where(f <= 112e3, s_in, s_out)


def tr38803_ue_6110_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.10 Table 6.1.10-1 (29.55 GHz RX/UE fit scaled to fc_ghz)."""
    f_s = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    psd0_db = 32.0 + 20.0 * math.log10(fc_ghz / 29.55)
    fz = (3e3, 550e3, 280e6)
    az = (2.37, 2.7, 2.53)
    fp = (1.0, 1.6e6, 30e6)
    ap = (3.3, 3.3, 1.0)
    S_db = np.full_like(f_s, psd0_db)
    for z, a in zip(fz, az):
        S_db += 10.0 * np.log10(1.0 + (f_s / z) ** a)
    for p, a in zip(fp, ap):
        S_db -= 10.0 * np.log10(1.0 + (f_s / p) ** a)
    return 10.0 ** (S_db / 10.0)


def synth_psd_phase(rng: np.random.Generator, length: int, fs_hz: float, psd_fn) -> np.ndarray:
    """Exact Gaussian real-phase time-series synthesis matching a public SSB PSD `psd_fn(f)`."""
    L_fft = 1 << int(math.ceil(math.log2(max(length * 2, 4096))))
    freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_hz)
    S_lin = psd_fn(freqs)
    S_lin[0] = 0.0
    std_k = np.sqrt(0.5 * L_fft * fs_hz * S_lin)
    Z = std_k * (rng.standard_normal(len(freqs)) + 1j * rng.standard_normal(len(freqs)))
    Z[0] = 0.0
    if L_fft % 2 == 0:
        Z[-1] = Z[-1].real * math.sqrt(2.0)
    phi_full = np.fft.irfft(Z, n=L_fft)
    return phi_full[:length] - phi_full[0]


def analytical_step_variance_1x(fs_1x: float, pn_mode: str, fc_ghz: float = 28.0) -> float:
    """Deterministic 1x step variance `E[(phi[n+1] - phi[n])^2]` from public PSD (zero access to frame `phi_bs`!)."""
    Ts = 1.0 / fs_1x
    if pn_mode == "PLL_200kHz_15kHz":
        return 4.0 * math.pi * 15e3 * Ts
    f_grid = np.linspace(1e3, 0.5 * fs_1x * 4.0, 8000)
    df_g = float(f_grid[1] - f_grid[0])
    if pn_mode == "BS_TR38803_61112_28GHz":
        S_ssb = tr38803_bs_61112_ssb_psd_linear(f_grid, fc_ghz=fc_ghz)
    elif pn_mode == "UE_TR38803_6110_28GHz":
        S_ssb = tr38803_ue_6110_ssb_psd_linear(f_grid, fc_ghz=fc_ghz)
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    # Two-sided PSD S_phi(f) = S_ssb(|f|) => E[(phi(t+Ts)-phi(t))^2] = 2 * int_0^inf 4 sin^2(pi f Ts) S_ssb(f) df
    return float(2.0 * np.sum(4.0 * (np.sin(math.pi * f_grid * Ts) ** 2) * S_ssb) * df_g) + 1e-7

