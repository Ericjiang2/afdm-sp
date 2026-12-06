#!/usr/bin/env python3
"""
Diagnostic & Stronger-Steelman Audit on d1 (runner g, Round 25):
Equips the d1 Steelman with FULL-CPI Multi-Symbol (M=8) Coherent MMV-OMP
(pooling pilot + soft-data energy across all M=8 symbols using exact inter-symbol Doppler phase progression,
preventing the +9 dB single-symbol estimation handicap!) and decomposes the Genie-vs-Steelman gap across:
  1. Genie_TrueC_TrueH
  2. Genie_TrueC_CohBlindH (tests pure UL channel estimation loss when C is known)
  3. Genie_BlindC_TrueH    (tests pure clutter estimation loss when H_ul is known)
  4. Steel_CohProbitR3     (3-pass Alternating Convex Probit Clutter + Full-CPI M=8 Coherent MMV-OMP + R3)
"""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import json
import math
import multiprocessing as mp
import sys
import time
from pathlib import Path
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import d1_r25_fd_lowbit_isac_teardown as d1
import e1_ldpc


def estimate_ul_channel_coherent_cpi_omp(Y_td_all, s_ref_all, delays_grid, nus_grid, N, L_cp, n_paths=3, ridge=1e-3):
    """
    Coherent Full-CPI (M=8 symbols, Nr=8 antennas) MMV-OMP!
    Exploits the exact physical law that path (d, nu) has inter-symbol phase exp(j 2pi nu m (N+L_cp)/N)
    and intra-symbol phase exp(j 2pi nu n / N) across all m=0..M-1!
    Pools M*N = 1024 samples x Nr = 8 antennas (9 dB more pilot energy than single-symbol OMP!).
    """
    M = len(Y_td_all)
    Nr = Y_td_all[0].shape[0]
    n_idx = np.arange(N, dtype=np.float64)
    m_idx = np.arange(M, dtype=np.float64)

    # Prebuild space-free temporal responses Psi_cpi: shape (M*N, n_atoms)
    atom_meta = []
    cols_list = []
    for d in delays_grid:
        c_idx = (np.arange(N) - int(d)) % N
        s_shifted = np.stack([s_ref_all[m][c_idx] for m in range(M)], axis=0)  # (M, N)
        for nu in nus_grid:
            ph_mn = np.exp(1j * 2.0 * np.pi * nu * (m_idx[:, None] * (N + L_cp) + n_idx[None, :]) / N)
            vec = (s_shifted * ph_mn).ravel()
            cols_list.append(vec)
            atom_meta.append((int(d), float(nu)))

    Phi = np.column_stack(cols_list)  # (M*N, n_atoms)
    cn = np.sqrt(np.sum(np.abs(Phi) ** 2, axis=0) + 1e-12)
    Phi_u = Phi / cn[None, :]

    Y_mat = np.hstack([Y_td_all[m] for m in range(M)]).T  # (M*N, Nr)
    R = Y_mat.copy()
    sel = []
    for _ in range(n_paths):
        scores = np.sum(np.abs(Phi_u.conj().T @ R) ** 2, axis=1)
        for s_old in sel:
            scores[s_old] = -1.0
        sel.append(int(np.argmax(scores)))
        As = Phi[:, sel]
        G_hat = np.linalg.solve(As.conj().T @ As + ridge * np.eye(len(sel)), As.conj().T @ Y_mat)  # (k, Nr)
        R = Y_mat - As @ G_hat

    # Assemble exact H_mats[m][nr] for all m=0..M-1, nr=0..Nr-1
    H_all = [[np.zeros((N, N), dtype=np.complex128) for _ in range(Nr)] for _ in range(M)]
    for k_i, a_idx in enumerate(sel):
        d, nu = atom_meta[a_idx]
        c_idx = (np.arange(N) - d) % N
        ph_n = np.exp(1j * 2.0 * np.pi * nu * n_idx / N)
        for m in range(M):
            rot_m = d1.cmath_exp(2.0 * math.pi * nu * m * (N + L_cp) / N)
            for nr in range(Nr):
                H_all[m][nr][np.arange(N), c_idx] += (G_hat[k_i, nr] * rot_m) * ph_n
    return H_all


def run_cpi_coherent_probit_r3(
    lo_re, hi_re, lo_im, hi_im, C_shift, U_mat, data_idx, x_pil,
    code, delays_grid, nus_grid, L_cp, sigma_bg2, snr_ul_lin, H_true_all=None, n_r3=3
):
    """Full-CPI (all M=8 symbols, 4 codewords) coherent Probit channel est + Gauss-Newton Probit R3."""
    Nr, M, N = lo_re.shape
    n_cw = M // 2
    n_data = len(data_idx)
    x_soft_m = [np.zeros(n_data, dtype=np.complex128) for _ in range(M)]
    v_soft_m = [np.ones(n_data, dtype=np.float64) for _ in range(M)]
    s_pil_td = U_mat.conj().T @ x_pil
    U_H_d = U_mat.conj().T[:, data_idx]

    H_all = H_true_all
    dec_cw = [None] * n_cw
    ok_cw = [False] * n_cw
    raw_app_cw = [None] * n_cw

    for r_it in range(n_r3):
        if H_true_all is not None:
            H_all = H_true_all
        else:
            Y_ps_all = []
            s_ref_all = []
            for m in range(M):
                xf = x_pil.copy(); xf[data_idx] = x_soft_m[m]
                s_ref = U_mat.conj().T @ xf
                s_ref_all.append(s_ref)
                if r_it == 0 or H_all is None:
                    sig_m = sigma_bg2 + snr_ul_lin
                    zp, _, _, _, _ = d1.probit_pseudo_obs_complex(
                        C_shift[:, m, :], lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sig_m
                    )
                    Y_ps_all.append(zp - C_shift[:, m, :])
                else:
                    u_prev = np.stack([H_all[m][nr] @ s_ref for nr in range(Nr)], axis=0)
                    sig_m = sigma_bg2 + snr_ul_lin * float(np.mean(v_soft_m[m])) * (n_data / N) + 0.02 * snr_ul_lin
                    zp, _, _, _, _ = d1.probit_pseudo_obs_complex(
                        C_shift[:, m, :] + u_prev, lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sig_m
                    )
                    Y_ps_all.append(zp - C_shift[:, m, :])
            H_all = estimate_ul_channel_coherent_cpi_omp(Y_ps_all, s_ref_all, delays_grid, nus_grid, N, L_cp, n_paths=3)

        sig_gn2 = sigma_bg2 if H_true_all is not None else (sigma_bg2 + (0.03 if r_it == 0 else 0.008) * (sigma_bg2 + 0.1 * snr_ul_lin))

        for cw in range(n_cw):
            if ok_cw[cw]:
                continue
            mu_pair, var_pair = [], []
            for sub in range(2):
                m = 2 * cw + sub
                x_d = x_soft_m[m].copy()
                vp = max(float(np.mean(v_soft_m[m])), 0.05) if r_it > 0 else 1.0
                A_st = np.vstack([H_all[m][nr] @ U_H_d for nr in range(Nr)])
                pil_st = np.concatenate([H_all[m][nr] @ s_pil_td for nr in range(Nr)])
                for _gn in range(3):
                    mu_tot = C_shift[:, m, :] + (pil_st + A_st @ x_d).reshape(Nr, N)
                    _, grad_c, cr, ci, _ = d1.probit_pseudo_obs_complex(
                        mu_tot, lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sig_gn2
                    )
                    w_cplx = 0.25 * (cr + ci).ravel()
                    H_gn = A_st.conj().T @ (w_cplx[:, None] * A_st) + (1.0 / vp) * np.eye(n_data)
                    rhs = A_st.conj().T @ (0.5 * grad_c.ravel()) - (x_d - x_soft_m[m]) / vp
                    x_d = x_d + 0.85 * np.linalg.solve(H_gn, rhs)
                mu_tot = C_shift[:, m, :] + (pil_st + A_st @ x_d).reshape(Nr, N)
                _, _, cr, ci, _ = d1.probit_pseudo_obs_complex(
                    mu_tot, lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sig_gn2
                )
                w_cplx = 0.25 * (cr + ci).ravel()
                Cov = np.linalg.inv(A_st.conj().T @ (w_cplx[:, None] * A_st) + (1.0 / vp) * np.eye(n_data))
                v_p = np.real(np.diag(Cov))
                ve = 1.0 / np.maximum(1.0 / np.maximum(v_p, 1e-8) - 1.0 / vp, 1e-4)
                me = ve * (x_d / np.maximum(v_p, 1e-8) - x_soft_m[m] / vp)
                mu_pair.append(me); var_pair.append(ve)

            llr = d1.qam16_demap_llr(np.concatenate(mu_pair), np.concatenate(var_pair))
            dec = e1_ldpc.decode_soft_messages(code, llr, maxiter=35)
            dec_cw[cw] = dec["decoded"]
            ok_cw[cw] = dec["decode_ok"]
            raw_app_cw[cw] = dec["raw_app"]
            if dec["decode_ok"]:
                syms_hard = d1.qam16_map(dec["decoded"])
                x_soft_m[2 * cw] = syms_hard[:n_data]; x_soft_m[2 * cw + 1] = syms_hard[n_data:]
                v_soft_m[2 * cw] = np.full(n_data, 1e-4); v_soft_m[2 * cw + 1] = np.full(n_data, 1e-4)
            else:
                xa, va = d1.qam16_soft_moments_from_llr(dec["raw_app"])
                x_soft_m[2 * cw] = xa[:n_data]; x_soft_m[2 * cw + 1] = xa[n_data:]
                v_soft_m[2 * cw] = va[:n_data]; v_soft_m[2 * cw + 1] = va[n_data:]
        if all(ok_cw):
            break

    U_hat = np.zeros((Nr, M, N), dtype=np.complex128)
    for m in range(M):
        xf = x_pil.copy(); xf[data_idx] = x_soft_m[m]
        sf = U_mat.conj().T @ xf
        for nr in range(Nr):
            U_hat[nr, m] = H_all[m][nr] @ sf
    return dec_cw[0], U_hat


_CTX = {}


def _init(c):
    global _CTX
    _CTX = c


def _worker(args):
    seed, b_bits, snr_ul_db = args
    c = _CTX
    N, L_cp, M, Nr = c["N"], c["L_cp"], c["M"], c["Nr"]
    code = c["code"]
    U_mat = c["A_afdm"]
    pil_win, data_idx, x_pil = c["pil_AFDM"]
    n_data = len(data_idx)
    delays_grid = np.arange(0, 4, dtype=np.int64)
    nus_grid = np.linspace(-1.2, 1.2, 49)

    rng = np.random.default_rng(seed)
    dl_bits = rng.integers(0, 2, size=M * N * 4)
    S_tx_td = (U_mat.conj().T @ d1.qam16_map(dl_bits).reshape(M, N).T).T
    S_tx_cp = np.hstack([S_tx_td[:, -L_cp:], S_tx_td])

    cnr_lin = 10.0 ** (28.0 / 10.0)
    P_c = 5
    c_delays = rng.choice(np.arange(0, 7), size=P_c, replace=False)
    c_dopps = rng.uniform(-0.12, 0.12, size=P_c)
    c_sins = rng.uniform(-0.75, 0.75, size=P_c)
    c_amps = (rng.standard_normal(P_c) + 1j * rng.standard_normal(P_c)) / math.sqrt(2.0 * P_c) * math.sqrt(cnr_lin * Nr)
    C_true = np.zeros((Nr, M, N), dtype=np.complex128)
    for m in range(M):
        gm = np.array([c_amps[p] * d1.cmath_exp(2.0 * math.pi * c_dopps[p] * m / M) * d1.ula_steering(Nr, c_sins[p]) for p in range(P_c)])
        C_true[:, m, :] = d1.apply_dd_channel_block(S_tx_cp[m], c_delays, np.zeros(P_c), gm, N, L_cp)

    snr_ul_lin = 10.0 ** (snr_ul_db / 10.0)
    P_u = 3
    u_delays = np.array([0, 1, 3], dtype=np.int64)
    u_dopps = rng.uniform(-1.1, 1.1, size=P_u)
    u_sins = rng.uniform(-0.7, 0.7, size=P_u)
    u_amps = (rng.standard_normal(P_u) + 1j * rng.standard_normal(P_u)) / math.sqrt(2.0 * P_u) * math.sqrt(snr_ul_lin * Nr)

    U_true = np.zeros((Nr, M, N), dtype=np.complex128)
    H_true_all = [[None for _ in range(Nr)] for _ in range(M)]
    info_cw0 = None
    for cw in range(M // 2):
        ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
        cb = e1_ldpc.encode(code, ib)
        if cw == 0:
            info_cw0 = ib
        syms = d1.qam16_map(cb)
        for sub in range(2):
            m = 2 * cw + sub
            xf = x_pil.copy(); xf[data_idx] = syms[sub * n_data:(sub + 1) * n_data]
            s_ul = U_mat.conj().T @ xf
            s_ul_cp = np.concatenate([s_ul[-L_cp:], s_ul])
            gu = np.array([u_amps[p] * d1.cmath_exp(2.0 * math.pi * u_dopps[p] * m * (N + L_cp) / N) * d1.ula_steering(Nr, u_sins[p]) for p in range(P_u)])
            U_true[:, m, :] = d1.apply_dd_channel_block(s_ul_cp, u_delays, u_dopps, gu, N, L_cp)
            for nr in range(Nr):
                H_true_all[m][nr] = d1.build_single_symbol_channel_matrix(u_delays, u_dopps, gu[:, nr], N)

    W = (rng.standard_normal((Nr, M, N)) + 1j * rng.standard_normal((Nr, M, N))) / math.sqrt(2.0)
    _, lo_r, hi_r, lo_i, hi_i, _ = d1.quantize_complex_midriser(C_true + U_true + W, b_bits, 1.8)
    Psi_si = d1.build_si_design_matrix(S_tx_td, L_si=8, N=N)

    # 1. Genie(TrueC, TrueH)
    d_gt, _ = run_cpi_coherent_probit_r3(lo_r, hi_r, lo_i, hi_i, C_true, U_mat, data_idx, x_pil, code, delays_grid, nus_grid, L_cp, 1.0, snr_ul_lin, H_true_all=H_true_all)
    # 2. Genie(TrueC, CohBlindH)
    d_tc_bh, _ = run_cpi_coherent_probit_r3(lo_r, hi_r, lo_i, hi_i, C_true, U_mat, data_idx, x_pil, code, delays_grid, nus_grid, L_cp, 1.0, snr_ul_lin, H_true_all=None)

    # Blind C pass 1 -> 3 passes alternating with Full-CPI Coherent Probit R3!
    C_p1, cv1 = d1.fit_clutter_textbook_probit(lo_r, hi_r, lo_i, hi_i, Psi_si, 1.0 + snr_ul_lin, n_irls=6)
    # 3. Genie(BlindC, TrueH)
    d_bc1_th, u_th1 = run_cpi_coherent_probit_r3(lo_r, hi_r, lo_i, hi_i, C_p1, U_mat, data_idx, x_pil, code, delays_grid, nus_grid, L_cp, 1.0 + cv1, snr_ul_lin, H_true_all=H_true_all)
    C_p2_th, cv2_th = d1.fit_clutter_textbook_probit(lo_r, hi_r, lo_i, hi_i, Psi_si, 1.0 + 0.08 * snr_ul_lin, u_offset=u_th1, n_irls=5)
    d_bc_th, _ = run_cpi_coherent_probit_r3(lo_r, hi_r, lo_i, hi_i, C_p2_th, U_mat, data_idx, x_pil, code, delays_grid, nus_grid, L_cp, 1.0 + cv2_th, snr_ul_lin, H_true_all=H_true_all)

    # 4. Fully-Equipped Coherent CPI Probit Steelman (3 alternating outer passes!)
    C_cur, cv_cur = C_p1, cv1
    for p_out in range(3):
        d_st, u_st = run_cpi_coherent_probit_r3(lo_r, hi_r, lo_i, hi_i, C_cur, U_mat, data_idx, x_pil, code, delays_grid, nus_grid, L_cp, 1.0 + cv_cur, snr_ul_lin, H_true_all=None)
        if p_out < 2:
            C_cur, cv_cur = d1.fit_clutter_textbook_probit(lo_r, hi_r, lo_i, hi_i, Psi_si, 1.0 + (0.12 if p_out == 0 else 0.04) * snr_ul_lin, u_offset=u_st, n_irls=5)

    return dict(
        fer_genie_both=int(not np.array_equal(e1_ldpc.extract_info(code, d_gt), info_cw0)),
        fer_trueC_blindH=int(not np.array_equal(e1_ldpc.extract_info(code, d_tc_bh), info_cw0)),
        fer_blindC_trueH=int(not np.array_equal(e1_ldpc.extract_info(code, d_bc_th), info_cw0)),
        fer_coh_steelman=int(not np.array_equal(e1_ldpc.extract_info(code, d_st), info_cw0)),
    )


def main():
    t0 = time.perf_counter()
    N, L_cp, M, Nr = 128, 12, 8, 8
    A_afdm = d1.build_afdm_matrix(N, 3.0 / (2.0 * N), 1.0 / (2.0 * N * math.pi))
    cache_dir = Path("/data/guoyikun/tmp/funnel_g_r25/ldpc_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=112 * 2 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)
    pil_af = d1.get_pilot_data_indices(N, 16, "AFDM")
    ctx = dict(N=N, L_cp=L_cp, M=M, Nr=Nr, A_afdm=A_afdm, code=code, pil_AFDM=pil_af)

    out = {}
    with mp.get_context("fork").Pool(8, initializer=_init, initargs=(ctx,)) as pool:
        for b_bits in (2, 3):
            out[f"b{b_bits}"] = {}
            for snr in (11.0, 14.0, 17.0, 20.0):
                rows = pool.map(_worker, [(5500 + i, b_bits, snr) for i in range(60)])
                r = {k: float(np.mean([x[k] for x in rows])) for k in rows[0]}
                out[f"b{b_bits}"][f"snr_{int(snr)}dB"] = r
                print(
                    f"[d1_diag b={b_bits} SNR={snr:4.1f}dB] GenieBoth={r['fer_genie_both']:.3f} | "
                    f"TrueC_CohH={r['fer_trueC_blindH']:.3f} | BlindC_TrueH={r['fer_blindC_trueH']:.3f} | "
                    f"CohSteel3Pass={r['fer_coh_steelman']:.3f}",
                    flush=True,
                )
    with open("/data/guoyikun/tmp/funnel_g_r25/d1_diag.json", "w") as f:
        json.dump(dict(elapsed_s=time.perf_counter() - t0, results=out), f, indent=2)
    print(f"[DONE] d1_diag in {time.perf_counter() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
