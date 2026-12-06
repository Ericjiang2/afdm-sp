#!/usr/bin/env python3
"""Round 25 Probe P7b: Global Discrete 1-Bit DAC Upper Bound Check (20 Multi-Starts + True Per-UE Complex Gain)
vs 3-Pass Spacetime Coordinate Hill-Climbing Steelman on Wideband Doubly-Dispersive 16-QAM MU-MIMO Downlink.

Tests whether ANY discrete 1-bit TX DAC waveform X in {+-1 +- j}^{Nt x N} can beat Steelman_SQUID_SpacetimeCD
by >= 1.0 dB (isolating algorithmic suboptimality from the fundamental 2/pi = -1.96 dB 1-bit arcsine loss!).
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr
import p7_td_lowbit_dac_dd_dl as p7


def cd_from_init(G_eff, s_all, sigma2_w, x_init, col_norms2, cand_c, cand_abs2, N, n_sweeps=6):
    KN, M = G_eff.shape
    c_reg = KN * sigma2_w
    x_cur = x_init.copy()
    gx = G_eff @ x_cur
    beta = max(float(np.real(np.vdot(gx, s_all))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-12), 1e-6)
    for _ in range(n_sweeps):
        r_vec = beta * gx - s_all
        b2 = beta ** 2
        g_sc = c_reg / N * b2
        changed = 0
        for m in range(M):
            old_xm = x_cur[m]
            gm = G_eff[:, m]
            hm_r = complex(np.vdot(r_vec, gm)) - beta * col_norms2[m] * np.conj(old_xm)
            scores = 2.0 * beta * np.real(hm_r * cand_c) + (b2 * col_norms2[m] + g_sc) * cand_abs2
            new_xm = cand_c[int(np.argmin(scores))]
            if new_xm != old_xm:
                dx = new_xm - old_xm
                x_cur[m] = new_xm
                gx += gm * dx
                r_vec += (beta * dx) * gm
                changed += 1
        beta = max(float(np.real(np.vdot(gx, s_all))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-12), 1e-6)
        if changed == 0:
            break
    J_val = float(np.sum(np.abs(beta * gx - s_all) ** 2)) + c_reg * (beta ** 2)
    return x_cur, J_val


def eval_dl_fer_true_alpha(G_eff, x_tx, s_users, info_bits, sigma2_w, rng, K=4, N=128):
    """White-box receiver upper bound for discrete 1-bit waveform: gifted exact per-UE complex gain alpha_k & MSE!"""
    y_clean = (G_eff @ x_tx).reshape(K, N)
    W = (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N))) * math.sqrt(sigma2_w / 2.0)
    y_rx = y_clean + W
    errs = 0
    for k in range(K):
        sk = s_users[k]
        yk_c = y_clean[k]
        alpha_k = np.vdot(sk, yk_c) / max(float(np.vdot(sk, sk)), 1e-9)
        dist_var = float(np.mean(np.abs(yk_c - alpha_k * sk) ** 2))
        z_hat = y_rx[k] / alpha_k
        nu_true = max((dist_var + sigma2_w) / (abs(alpha_k) ** 2), 1e-4)
        llr = demod_16qam_llr(z_hat, np.full(N, nu_true))
        bh, ok = decode_ldpc_ms(llr)
        if (not ok) or np.any(bh != info_bits[k]):
            errs += 1
    return errs / float(K)


def run_trial_p7b(args):
    seed, wf_name, snr_db = args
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
        Hk = p7.build_dl_dd_matrix(Nt, N, [(int(dels[j]), float(rng.uniform(-1.5, 1.5)), float(angs[j]), complex(gs[j])) for j in range(3)])
        G_rows.append(U_rx @ Hk)
    G_eff = np.vstack(G_rows)

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    s_users = np.array([mod_16qam(encode_ldpc_sys(info_bits[k])) for k in range(K)])
    s_all = s_users.reshape(-1)

    # Steelman (3 sweeps + blind gain)
    w_wf, x_st = p7.spacetime_squid_and_cd(G_eff, s_all, sigma2_w, 1, Nt, N, n_cd_sweeps=3)

    # Discrete Oracle: best of 16 perturbed WF restarts + 6 full CD sweeps + gifted exact per-UE complex alpha_k & nu_k!
    lv = p7.dac_levels_1d(1, Nt)
    col_norms2 = np.sum(np.abs(G_eff) ** 2, axis=0)
    cand_c = (lv[:, None] + 1j * lv[None, :]).reshape(-1)
    cand_abs2 = np.abs(cand_c) ** 2
    best_x, best_J = x_st.copy(), 1e30
    for r_i in range(16):
        z_pert = w_wf + (0.0 if r_i == 0 else 0.35 * (rng.standard_normal(Nt * N) + 1j * rng.standard_normal(Nt * N)) / math.sqrt(2.0 * Nt))
        x0 = p7.quantize_dac_nearest(z_pert, lv)
        xc, Jc = cd_from_init(G_eff, s_all, sigma2_w, x0, col_norms2, cand_c, cand_abs2, N, n_sweeps=6)
        if Jc < best_J:
            best_J, best_x = Jc, xc

    fer_disc_ora = eval_dl_fer_true_alpha(G_eff, best_x, s_users, info_bits, sigma2_w, np.random.default_rng(seed + 999999), K=K, N=N)
    fer_st = p7.eval_dl_fer(G_eff, x_st, info_bits, sigma2_w, np.random.default_rng(seed + 999999), K=K, N=N)
    return fer_disc_ora, fer_st


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    out = {"_argv": sys.argv, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for wf in ["AFDM", "OFDM"]:
            out["results"][wf] = {}
            for snr in [6.0, 9.0, 12.0, 15.0]:
                tasks = [(9200000 + 100000 + (0 if wf == "AFDM" else 50000) + int((snr+10)*100) + i, wf, snr) for i in range(n_trials)]
                res = list(ex.map(run_trial_p7b, tasks))
                fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                out["results"][wf][f"snr_{snr}dB"] = {"Discrete_Oracle_16Start_TrueAlpha": round(fo, 4), "Steelman_3SweepCD_Blind": round(fs, 4)}
                print(f"[P7b 1bit_DAC | {wf:5s} | SNR {snr:4.1f}dB] Disc_Oracle={fo:.4f} | Steelman_CD={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p7b_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
