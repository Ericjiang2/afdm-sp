#!/usr/bin/env python3
"""Round 25 Teardown Probe P7 (Two-Arm + Discrete Upper Check): 1-Bit & 2-Bit TX DAC Wideband
Doubly-Dispersive 16-QAM MU-MIMO Downlink (Nt=16 -> K=4, N=128, LDPC rate-1/2).

Anchored on: M. Salman, O. T. Demir & E. Bjornson, "1-Bit DAC MIMO-ISAC / Precoding," arXiv:2607.23216v1,
Jul 2026 + S. Jacobsson et al., "Quantized Precoding for Massive MU-MIMO," IEEE TCOM 2018 (extended from
narrowband flat-fading to wideband doubly-dispersive AFDM & CP-OFDM at moderate Nt/K = 16/4 = 4).

Compares strictly at identical total radiated frame energy ||X||_F^2 = N:
  1. Oracle_InfBit_WF: Unquantized infinite-bit wideband Transmit-Wiener (MMSE) precoder (absolute ceiling).
  2. Steelman_SQUID_SpacetimeCD: Wideband doubly-dispersive SQUID/ADMM + FUNNEL.md:34 3-pass Spacetime
     Coordinate-Level Hill Climbing minimizing exact Wiener-factor MSE min_{X in A_b, beta>0} ||beta U H X - S||^2 + K N sigma_w^2 beta^2!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr, ula_steer


def build_dl_dd_matrix(Nt, N, paths):
    """Build single-UE receive x (Nt*N) cyclic doubly-dispersive channel H_k of shape (N, Nt * N)."""
    # y_k[n] = sum_p g_p * exp(j 2pi nu_p n / N) * (a_tx(theta_p)^T x_tx[:, (n - l_p) mod N])
    H = np.zeros((N, Nt * N), dtype=np.complex128)
    n_idx = np.arange(N, dtype=np.float64)
    for l_p, nu_p, st_p, g_p in paths:
        a_tx = ula_steer(Nt, st_p)[:, 0]  # unit-norm (Nt,), sum |a_tx|^2 = 1 -> antenna gain Nt when matched!
        # Scale by sqrt(Nt) so each unit-norm spatial steering vector matches standard MISO channel E[||h||^2] = Nt?
        # Standard normalization: each antenna link has E|h_{k,m}|^2 = 1, so a_tx_phys has |a_tx_phys[m]| = 1 (norm sqrt(Nt)),
        # and with total TX power sum_m |x_m[n]|^2 = 1, matched-filter array gain is Nt (12 dB)! Keep E[sum_p |g_p|^2] = 1, |a[m]| = 1!
        a_phys = a_tx * math.sqrt(Nt)
        dop = g_p * np.exp(1j * 2.0 * math.pi * nu_p * (n_idx / N))
        src_n = (n_idx.astype(int) - l_p) % N
        for n in range(N):
            col0 = src_n[n] * Nt
            H[n, col0:col0 + Nt] += dop[n] * a_phys
    return H


def dac_levels_1d(b_bits, Nt):
    """1D I/Q alphabet scaled so E[x_I^2 + x_Q^2] = 1/Nt (total power across Nt antennas = 1 per time sample)."""
    if b_bits == 1:
        lv = np.array([-1.0, 1.0], dtype=np.float64)
    else:  # 2-bit = 4-PAM {-3, -1, +1, +3} with uniform or Gaussian-optimal power normalization
        lv = np.array([-3.0, -1.0, 1.0, 3.0], dtype=np.float64)
    # For 2-bit, normalize later so exact frame energy ||X||_F^2 == N! Here scale by unit RMS per component 1/sqrt(2*Nt*mean(lv^2))
    lv = lv / math.sqrt(2.0 * Nt * float(np.mean(lv ** 2)))
    return lv


def quantize_dac_nearest(Z, lv):
    xr = lv[np.argmin(np.abs( np.real(Z)[..., None] - lv ), axis=-1)]
    xi = lv[np.argmin(np.abs( np.imag(Z)[..., None] - lv ), axis=-1)]
    return xr + 1j * xi


def spacetime_squid_and_cd(G_eff, s_all, sigma2_w, b_bits, Nt, N, n_cd_sweeps=3):
    """Wideband SQUID initialization + Exact Wiener-Factor Spacetime Coordinate Hill-Climbing!

    G_eff: (K*N, Nt*N) mapping stacked time-domain x_vec (length Nt*N) to stacked symbol-domain y_sym (length K*N).
    Minimizes exact J(x, beta) = || beta * G_eff @ x - s_all ||_2^2 + (K * N * sigma2_w) * (beta ** 2)
    subject to x in (lv + j lv)^{Nt*N}, followed by exact energy normalization ||x||_2^2 = N!
    """
    KN, M = G_eff.shape
    lv = dac_levels_1d(b_bits, Nt)
    c_reg = KN * sigma2_w

    # 1. Continuous Transmit-Wiener (WF) solution:
    GGH = G_eff @ G_eff.conj().T
    w_wf = G_eff.conj().T @ np.linalg.solve(GGH + (c_reg / N) * np.eye(KN), s_all)
    w_wf *= math.sqrt(N / max(float(np.sum(np.abs(w_wf) ** 2)), 1e-12))

    # 2. R1 initial scale sweep before nearest-level rounding + 8-iter SQUID ADMM:
    best_x = None
    best_J = 1e30
    for sc in [0.7, 1.0, 1.35, 1.8]:
        x0 = quantize_dac_nearest(sc * w_wf, lv)
        gx = G_eff @ x0
        # Optimal beta* = Re(gx^H s_all) / (||gx||^2 + c_reg * (||x0||^2 / N))
        p_x = float(np.sum(np.abs(x0) ** 2)) / N
        beta = max(float(np.real(np.vdot(gx, s_all))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg * p_x + 1e-12), 1e-6)
        J_val = float(np.sum(np.abs(beta * gx - s_all) ** 2)) + c_reg * p_x * (beta ** 2)
        if J_val < best_J:
            best_J = J_val
            best_x = x0.copy()
            best_beta = beta

    x_cur = best_x
    gx = G_eff @ x_cur  # (KN,)
    p_x = float(np.sum(np.abs(x_cur) ** 2)) / N
    beta = best_beta

    # Precompute column norms of G_eff for O(KN) rank-1 coordinate evaluations!
    col_norms2 = np.sum(np.abs(G_eff) ** 2, axis=0)  # (M,)
    # Complex candidates per coordinate: (len(lv)^2,) = 4 for 1-bit, 16 for 2-bit!
    cand_c = (lv[:, None] + 1j * lv[None, :]).reshape(-1)  # (L2,)
    cand_abs2 = np.abs(cand_c) ** 2

    # 3. FUNNEL.md:34 Spacetime Discrete Hill-Climbing across all M = Nt * N = 2048 coordinates!
    for _ in range(n_cd_sweeps):
        r_vec = beta * gx - s_all  # current residual (KN,)
        b2 = beta ** 2
        g_sc = c_reg / N * b2
        changed = 0
        for m in range(M):
            old_xm = x_cur[m]
            gm = G_eff[:, m]
            # Remove coordinate m from r_vec: r_no_m = r_vec - beta * gm * old_xm
            # For candidate c: || r_no_m + beta * gm * c ||^2 + g_sc * |c|^2
            # = const + 2 * beta * Re( (r_no_m^H gm) * c ) + b2 * ||gm||^2 * |c|^2 + g_sc * |c|^2
            hm_r = complex(np.vdot(r_vec, gm)) - beta * col_norms2[m] * np.conj(old_xm)
            # Wait: vdot(a, b) = a^H b! Let's check: vdot(r_no_m, gm) = (r_vec - beta * gm * old_xm)^H gm = vdot(r_vec, gm) - beta * conj(old_xm) * ||gm||^2! EXACT!
            scores = 2.0 * beta * np.real(hm_r * cand_c) + (b2 * col_norms2[m] + g_sc) * cand_abs2
            idx_best = int(np.argmin(scores))
            new_xm = cand_c[idx_best]
            if new_xm != old_xm:
                dx = new_xm - old_xm
                x_cur[m] = new_xm
                gx += gm * dx
                r_vec += (beta * dx) * gm
                changed += 1
        p_x = float(np.sum(np.abs(x_cur) ** 2)) / N
        beta = max(float(np.real(np.vdot(gx, s_all))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg * p_x + 1e-12), 1e-6)
        if changed == 0:
            break

    # Normalize exact radiated frame power ||x_tx||_2^2 == N!
    scale_pwr = math.sqrt(N / max(float(np.sum(np.abs(x_cur) ** 2)), 1e-12))
    x_tx = x_cur * scale_pwr
    return w_wf, x_tx


def eval_dl_fer(G_eff, x_tx, info_bits, sigma2_w, rng, K=4, N=128):
    """Receive noisy downlink frame at K independent UEs, apply blind/pilot 1-scalar Bussgang gain per UE + LDPC."""
    y_clean = (G_eff @ x_tx).reshape(K, N)
    W = (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N))) * math.sqrt(sigma2_w / 2.0)
    y_rx = y_clean + W
    errs = 0
    for k in range(K):
        # Tasin26 Sec. III / Appendix D blind M2-M4 16-QAM scale estimator (zero truth leak!):
        yk = y_rx[k]
        M2 = float(np.mean(np.abs(yk) ** 2))
        M4 = float(np.mean(np.abs(yk) ** 4))
        # ka = 1.32 for unit-power 16-QAM: (2*M2^2 - M4) = (2 - 1.32) * |alpha|^4 = 0.68 * |alpha|^4
        alpha_abs = max((max(2.0 * (M2 ** 2) - M4, 1e-6) / 0.68) ** 0.25, 0.1)
        # Also 4 known pilot symbols? Wait: WF and CD are phase-aligned so arg(alpha) == 0! Let's check residual variance:
        z_hat = yk / alpha_abs
        nu_eff = max((M2 - (alpha_abs ** 2)) / (alpha_abs ** 2), sigma2_w / (alpha_abs ** 2), 1e-3)
        llr = demod_16qam_llr(z_hat, np.full(N, nu_eff))
        bh, ok = decode_ldpc_ms(llr)
        if (not ok) or np.any(bh != info_bits[k]):
            errs += 1
    return errs / float(K)


def run_trial_p7(args):
    seed, b_bits, wf_name, snr_db = args
    rng = np.random.default_rng(seed)
    Nt, K, N, L_max = 16, 4, 128, 5
    sigma2_w = 10.0 ** (-snr_db / 10.0)

    if wf_name == "OFDM":
        U_rx = np.fft.fft(np.eye(N), norm="ortho")
    else:
        n = np.arange(N, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N)) * (n ** 2))
        U_rx = (L2[:, None] * np.fft.fft(np.eye(N), norm="ortho")) * L1[None, :]

    G_rows = []
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3); dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.55, 0.30, 0.15])
        Hk = build_dl_dd_matrix(Nt, N, [(int(dels[j]), float(rng.uniform(-1.5, 1.5)), float(angs[j]), complex(gs[j])) for j in range(3)])
        G_rows.append(U_rx @ Hk)
    G_eff = np.vstack(G_rows)  # (K*N, Nt*N)

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    s_users = np.array([mod_16qam(encode_ldpc_sys(info_bits[k])) for k in range(K)])
    s_all = s_users.reshape(-1)

    w_wf, x_dac = spacetime_squid_and_cd(G_eff, s_all, sigma2_w, b_bits, Nt, N, n_cd_sweeps=3)
    rng_o = np.random.default_rng(seed + 999999)
    rng_s = np.random.default_rng(seed + 999999)  # exact paired thermal noise!
    fer_inf = eval_dl_fer(G_eff, w_wf, info_bits, sigma2_w, rng_o, K=K, N=N)
    fer_st = eval_dl_fer(G_eff, x_dac, info_bits, sigma2_w, rng_s, K=K, N=N)
    return fer_inf, fer_st


def main():
    if "--smoke" in sys.argv:
        t0 = time.time()
        print("SMOKE 1b:", run_trial_p7((9100001, 1, "AFDM", 6.0)), "2b:", run_trial_p7((9100002, 2, "AFDM", 6.0)), f"in {time.time()-t0:.2f}s")
        return

    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    out = {"_argv": sys.argv, "_config": {"n_trials": n_trials, "Nt": 16, "K": 4, "N": 128}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for b_bits in [1, 2]:
            out["results"][f"{b_bits}bit_DAC"] = {}
            for wf in ["AFDM", "OFDM"]:
                out["results"][f"{b_bits}bit_DAC"][wf] = {}
                for snr in [0.0, 3.0, 6.0, 9.0, 12.0]:
                    tasks = [(9200000 + b_bits*100000 + (0 if wf == "AFDM" else 50000) + int((snr+10)*100) + i, b_bits, wf, snr) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p7, tasks))
                    fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                    out["results"][f"{b_bits}bit_DAC"][wf][f"snr_{snr}dB"] = {"Oracle_InfBit_WF": round(fo, 4), "Steelman_SQUID_SpacetimeCD": round(fs, 4)}
                    print(f"[P7 {b_bits}bit_DAC | {wf:5s} | SNR {snr:4.1f}dB] InfBit_Oracle={fo:.4f} | Steelman_CD={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p7_td_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
