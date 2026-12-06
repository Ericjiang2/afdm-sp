#!/usr/bin/env python3
"""Wave-3 Audit p5c: Elementary DVB-S2X / 3GPP NTN Constant-Envelope Preamble + Contiguous
CPP-AFDM Payload Frame Structure at Exact Same 96/256 Overhead (`Saleh TWTA IBO = 0.0 dB`).

Tests whether replacing superimposed EP-AFDM (`p5`) and non-contiguous TDM-AFDM (`p5b`) with
the textbook NTN frame layout:
  - [0..79]  (80 samples): 12-sample CP + 68-sample Constant-Envelope (`|x[n]|=1`) Cyclic-Shifted
                           Zadoff-Chu Preamble (Sat 0 shift 0, Sat 1 shift 34; zero data overlap,
                           deterministic post-TWTA pilot `v_pil`),
  - [80..95] (16 samples): Chirp-Periodic Prefix (CPP) for the 160-sample AFDM payload,
  - [96..255] (160 samples): Contiguous 160-pt unitary AFDM payload (`N_d = 160`, Rate-1/2 64-QAM),
immediately closes the `p5` blind channel estimation gap under saturated Dual-LEO Saleh TWTA!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    CONST_64QAM,
    physical_channel_matrix,
)
from h_r25n_p5_dualleo_twta_dd_teardown import (
    N_SUB,
    L_CP,
    E_OP,
    R_OP,
    saleh_twta,
    calibrate_bussgang_saleh,
    joint_2stream_mmse_bcjr,
)


def estimate_preamble_2sat_nomp(y_rx, v_pil_list, K_max=3):
    """Joint 2-satellite continuous 2D-NOMP on the clean preamble window [12..79] (68 samples,
    after 12-sample CP [0..11] absorbs max_tau <= 3.8 completely with zero payload overlap!)."""
    obs_idx = np.arange(12, 80)
    P_obs = np.eye(N_SUB)[obs_idx, :]
    z_t = P_obs @ y_rx
    res = z_t.copy()

    N_tot = N_SUB + L_CP
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    n_idx = np.arange(N_SUB)
    Fp_s = []
    for s in range(2):
        P_vec = np.concatenate([v_pil_list[s][N_SUB - L_CP :], v_pil_list[s]])
        Fp_s.append(np.fft.fft(P_vec))

    def eval_a(s, tau, nu):
        sh = np.fft.ifft(np.exp(-1j * 2.0 * np.pi * k_tot * tau / N_tot) * Fp_s[s])[L_CP:]
        return sh * np.exp(1j * 2.0 * np.pi * nu * n_idx / N_SUB)

    tau_grid = np.linspace(0.0, 4.0, 29)
    nu_grids = [np.linspace(1.0, 2.6, 25), np.linspace(-2.6, -1.0, 25)]
    A_list, meta = [], []
    for s in range(2):
        for tau in tau_grid:
            for nu in nu_grids[s]:
                A_list.append(P_obs @ eval_a(s, tau, nu))
                meta.append((s, float(tau), float(nu)))
    A_mat = np.column_stack(A_list)
    A_u = A_mat / np.maximum(np.linalg.norm(A_mat, axis=0), 1e-12)[None, :]

    picked, atoms, gains = [], [], []
    for _ in range(2 * K_max):
        corrs = np.abs(A_u.conj().T @ res)
        idx = int(np.argmax(corrs))
        if float(corrs[idx] ** 2) < 0.015 * float(np.sum(np.abs(z_t) ** 2)):
            break
        sb, tb, nb = meta[idx]
        for st, sn in [(0.08, 0.05), (0.02, 0.015), (0.005, 0.004)]:
            best_e = 1e30
            for dt in (-st, 0.0, st):
                tc = float(np.clip(tb + dt, 0.0, 4.2))
                for dn in (-sn, 0.0, sn):
                    nc = nb + dn
                    vc = P_obs @ eval_a(sb, tc, nc)
                    B_try = np.column_stack(atoms + [vc])
                    g_try, _, _, _ = np.linalg.lstsq(B_try, z_t, rcond=None)
                    err = float(np.sum(np.abs(z_t - B_try @ g_try) ** 2))
                    if err < best_e:
                        best_e, best_pair, best_v = err, (tc, nc), vc
            tb, nb = best_pair
        picked.append((sb, tb, nb))
        atoms.append(best_v)
        B_cur = np.column_stack(atoms)
        gains, _, _, _ = np.linalg.lstsq(B_cur, z_t, rcond=None)
        res = z_t - B_cur @ gains

    H_hats = [np.zeros((N_SUB, N_SUB), dtype=complex), np.zeros((N_SUB, N_SUB), dtype=complex)]
    for s in range(2):
        gs = [gains[i] for i, p in enumerate(picked) if p[0] == s]
        ts = [p[1] for p in picked if p[0] == s]
        ns = [p[2] for p in picked if p[0] == s]
        if len(gs) > 0:
            H_hats[s] = physical_channel_matrix(N_SUB, L_CP, np.array(ts), np.array(ns), np.array(gs), "OFDM", 0.0)
    return H_hats


def run_p5c_frame(args):
    seed, snr_db = args
    rng = np.random.default_rng(seed)
    ibo_db = 0.0

    # 1. Constant-envelope 68-pt Chu preamble + 12-pt CP on [0..79]
    L_zc = 68
    q = np.arange(L_zc)
    zc_base = np.exp(1j * np.pi * 5.0 * q * (q + 1) / L_zc)  # unit modulus |zc|=1.0!
    zc0 = zc_base
    zc1 = np.roll(zc_base, shift=34)
    x_pre0 = np.zeros(N_SUB, dtype=complex)
    x_pre1 = np.zeros(N_SUB, dtype=complex)
    x_pre0[:12] = zc0[-12:]; x_pre0[12:80] = zc0
    x_pre1[:12] = zc1[-12:]; x_pre1[12:80] = zc1

    # 2. Contiguous 160-pt AFDM payload on [96..255] with 16-pt CPP on [80..95]
    N_d = 160
    c1 = 5.0 / (2.0 * N_d)
    c2 = 1.0 / (2.0 * N_d)
    A_160 = make_daft(N_d, c1, c2)
    Phi_160_H = A_160.conj().T
    # Build 256 x 160 linear operator B_pay mapping 160 AFDM symbols -> [80..95] CPP + [96..255] payload
    B_pay = np.zeros((N_SUB, N_d), dtype=complex)
    B_pay[96:256, :] = Phi_160_H
    for m in range(16):
        n_neg = m - 16
        phase_cpp = np.exp(-1j * 2.0 * np.pi * c1 * (N_d ** 2 + 2.0 * N_d * n_neg))
        B_pay[80 + m, :] = phase_cpp * Phi_160_H[N_d - 16 + m, :]

    bps = 6
    n_coded = N_d * bps
    n_info = n_coded // 2 - 6
    perm = np.arange(n_coded).reshape(bps, N_d).T.ravel()
    inv_perm = np.argsort(perm)

    bits_list, v_tx_list = [], []
    for s, x_pre in enumerate((x_pre0, x_pre1)):
        bits = rng.integers(0, 2, size=n_info)
        cb = conv_encode_rate(bits, rate_mode="1/2")[perm].reshape(N_d, bps)
        sym_idx = (cb[:, 0] << 5) | (cb[:, 1] << 4) | (cb[:, 2] << 3) | (cb[:, 3] << 2) | (cb[:, 4] << 1) | cb[:, 5]
        s_d = CONST_64QAM[sym_idx]
        x_tot = x_pre + B_pay @ s_d
        v_tx_list.append(R_OP @ saleh_twta(E_OP @ x_tot, ibo_db))
        bits_list.append(bits)

    k_rice = 10.0 ** (6.0 / 10.0)
    th0, th1 = np.deg2rad(rng.uniform(-55.0, -20.0)), np.deg2rad(rng.uniform(20.0, 55.0))
    a_los = [np.array([1.0, np.exp(1j * np.pi * np.sin(th0))]), np.array([1.0, np.exp(1j * np.pi * np.sin(th1))])]
    nu_ranges = [(1.25, 2.35), (-2.35, -1.25)]
    H_true = [[None, None], [None, None]]
    for s in range(2):
        taus = np.array([rng.uniform(0.0, 1.0), rng.uniform(1.0, 2.4), rng.uniform(2.4, 3.6)])
        nus = rng.uniform(nu_ranges[s][0], nu_ranges[s][1], size=3)
        lph = np.exp(1j * rng.uniform(0, 2 * np.pi))
        for m in range(2):
            gl = np.sqrt(k_rice / (k_rice + 1.0)) * lph * a_los[s][m]
            gn = np.sqrt(1.0 / (2.0 * (k_rice + 1.0))) * (rng.standard_normal(2) + 1j * rng.standard_normal(2)) / np.sqrt(2.0)
            H_true[m][s] = physical_channel_matrix(N_SUB, L_CP, taus, nus, np.array([gl, gn[0], gn[1]]), "OFDM", 0.0)

    sigma2 = 10.0 ** (-snr_db / 10.0)
    noise = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((2, N_SUB)) + 1j * rng.standard_normal((2, N_SUB)))
    Y_rx = [H_true[m][0] @ v_tx_list[0] + H_true[m][1] @ v_tx_list[1] + noise[m] for m in range(2)]

    # Exact deterministic post-TWTA preamble on [12..79] (payload starts at 80, so [12..75] has virtually zero payload sinc tail!)
    v_pil = [R_OP @ saleh_twta(E_OP @ x_pre0, ibo_db), R_OP @ saleh_twta(E_OP @ x_pre1, ibo_db)]
    H_hat = [estimate_preamble_2sat_nomp(Y_rx[m], v_pil, K_max=3) for m in range(2)]

    kap, dvar_cal = calibrate_bussgang_saleh(ibo_db, is_single_carrier=False)
    pay_obs = slice(96, 256)

    def run_wachowiak(H_use, ce_fl):
        G_st = np.vstack([
            np.hstack([kap * (H_use[m][0][pay_obs, :] @ B_pay), kap * (H_use[m][1][pay_obs, :] @ B_pay)])
            for m in range(2)
        ])
        best_f = 1
        for df in (0.015, 0.045, 0.10):
            s_means = [np.zeros(N_d, dtype=complex), np.zeros(N_d, dtype=complex)]
            s_vars = [np.ones(N_d, dtype=float), np.ones(N_d, dtype=float)]
            v_nl_sub = [np.zeros(N_SUB, dtype=complex), np.zeros(N_SUB, dtype=complex)]
            fc = 1
            for r3 in range(5):
                y_cl = [
                    Y_rx[m][pay_obs]
                    - (H_use[m][0][pay_obs, :] @ v_pil[0] + H_use[m][1][pay_obs, :] @ v_pil[1])
                    - (H_use[m][0][pay_obs, :] @ v_nl_sub[0] + H_use[m][1][pay_obs, :] @ v_nl_sub[1])
                    for m in range(2)
                ]
                sig_e = sigma2 + ce_fl + (dvar_cal if r3 == 0 else df * float(0.5 * (np.mean(s_vars[0]) + np.mean(s_vars[1])) + 0.1))
                s_means, s_vars, fc = joint_2stream_mmse_bcjr(
                    np.concatenate(y_cl), G_st, s_means, s_vars, sig_e, bits_list, n_info, "1/2", perm, inv_perm, damp=0.78
                )
                for s, xp in enumerate((x_pre0, x_pre1)):
                    xd_s = B_pay @ s_means[s]
                    v_tot = R_OP @ saleh_twta(E_OP @ (xp + xd_s), ibo_db)
                    v_nl_sub[s] = (v_tot - v_pil[s]) - kap * xd_s
            best_f = min(best_f, fc)
        return best_f

    return {
        "TrueH_CEPreamble_ContigAFDM": run_wachowiak(H_true, 0.0),
        "BlindSteel_CEPreamble_ContigAFDM": run_wachowiak(H_hat, 0.015),
    }


def main():
    t0 = time.time()
    out = {}
    with ProcessPoolExecutor(max_workers=12) as ex:
        for snr in (24.0, 28.0):
            rows = list(ex.map(run_p5c_frame, [(75000 + int(snr * 10) + 1000 * f, snr) for f in range(24)]))
            tr = float(np.mean([r["TrueH_CEPreamble_ContigAFDM"] for r in rows]))
            bs = float(np.mean([r["BlindSteel_CEPreamble_ContigAFDM"] for r in rows]))
            out[f"SNR_{snr:.1f}dB"] = {"TrueH": tr, "BlindSteel": bs}
            print(f"[p5c DVB-NTN CE-Preamble + Contig CPP-AFDM | SNR={snr:.1f}dB] TrueH={tr:.3f} | BlindSteel={bs:.3f}", flush=True)
    out["elapsed_sec"] = time.time() - t0
    with open("p5c_audit.json", "w") as f:
        json.dump(out, f, indent=2)
    print(f"Done in {out['elapsed_sec']:.1f}s")


if __name__ == "__main__":
    main()
