#!/usr/bin/env python3
"""
Round 24 Probe d3c (Runner m — executed on deinlab, 16 workers, ~18s):
LESSONS Rule 15 Verification on d3b:
  1. Fixes the DAFT delay-shift sign m = (k + nu - 2*N*c1*d) mod N discovered in d3b (placing Sat 0 pilot at k = 13 inside
     guard [0..15] and Sat 1 pilot at k = 141 inside guard [128..143] for N=256, L_max=2, 2Nc1=5, |nu| <= 1.8, first asserting
     noiseless pilot-guard leakage < 1e-12!).
  2. Fixes Kannu-Schniter TDKD half-frame Doppler aliasing by using 3 non-uniformly spaced guarded TD pilot mini-clusters
     at offsets [0, 76, 180] (GCD(76, 180, 256) = 4 -> unambiguous up to +/-32 cycles/frame!), still at exact 12.5% overhead
     (32 non-data samples out of 256 -> 224 data symbols/sat).
  3. Compares:
     - NR_2DMRS_Lin       (8x32 NR-OFDM with 2 DMRS symbols m=1, 5 linear interpolation)
     - NR_2DMRS_NOMP_R3   (8x32 NR-OFDM with non-uniform DMRS m=1, 4 -> spacing 3/8 coprime to 8! + 2D-NOMP + 3-loop R3)
     - OFDM_TDKD3_NOMP_R3 (3-cluster non-uniform TDKD CP-OFDM + 2D-NOMP + 3-loop R3)
     - AFDM_EP_NOMP_R3    (Exact sign-aligned EP-AFDM + 2D-NOMP + 3-loop R3)
     - NR_OFDM_TrueCSI    (Genie True-CSI)
     - AFDM_TrueCSI       (Genie True-CSI)
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np

from m_r24_d3b_fair_pilot_duel import (
    make_daft,
    build_single_blk_td,
    mimo_pic_fast,
)
from m_r24_d2g_sol_gap_audit import (
    conv_encode_r12,
    bcjr_decode_r12,
    gray_16qam_mod,
    gray_16qam_llr,
)


def build_multiblk_nr256_td(delays, nu_frame_list, gains):
    M_sym, N_sc, L_cp = 8, 32, 3
    N_tot = M_sym * N_sc
    H = np.zeros((N_tot, N_tot), dtype=np.complex128)
    n_sc = np.arange(N_sc)
    for m in range(M_sym):
        Hm = np.zeros((N_sc, N_sc), dtype=np.complex128)
        t_mn = m * (N_sc + L_cp) + L_cp + n_sc
        for d, nu_fr, g in zip(delays, nu_frame_list, gains):
            Pd = np.roll(np.eye(N_sc), int(d), axis=0)
            Hm += g * (np.exp(1j * 2.0 * np.pi * nu_fr * t_mn / N_tot)[:, None] * Pd)
        H[m * N_sc : (m + 1) * N_sc, m * N_sc : (m + 1) * N_sc] = Hm
    return H


def nomp_est_256(y_td, s_td, mode, N_tot=256, L_max=2, K_paths=3, c1_afdm=0.0):
    nu_coarse = np.linspace(-2.2, 2.2, 89)
    if mode == "nr":
        M_sym, N_sc, L_cp = 8, 32, 3
        t_vec = np.concatenate([m * (N_sc + L_cp) + L_cp + np.arange(N_sc) for m in range(M_sym)])
        s_blk = s_td.reshape(M_sym, N_sc)
        S_shifts = [np.roll(s_blk, d, axis=1).ravel() for d in range(L_max + 1)]
    else:
        t_vec = np.arange(N_tot)
        S_shifts = []
        for d in range(L_max + 1):
            sd = np.roll(s_td, d)
            if c1_afdm != 0.0 and d > 0:
                nn = np.arange(d)
                sd = sd.copy()
                sd[:d] *= np.exp(-1j * 2.0 * np.pi * c1_afdm * (N_tot * N_tot + 2 * N_tot * (nn - d)))
            S_shifts.append(sd)

    E_coarse = np.exp(-1j * 2.0 * np.pi * np.outer(nu_coarse, t_vec) / N_tot)
    res = y_td.copy()
    chosen, atoms = [], []
    nrm_s = float(np.real(np.vdot(s_td, s_td))) + 1e-12
    for _p in range(K_paths):
        best_v, best_d, best_nu = -1.0, 0, 0.0
        for d in range(L_max + 1):
            z = res * S_shifts[d].conj()
            c2 = np.abs(E_coarse @ z) ** 2 / nrm_s
            ix = int(np.argmax(c2))
            if c2[ix] > best_v:
                best_v, best_d, best_nu = float(c2[ix]), d, float(nu_coarse[ix])
        fine_nus = best_nu + np.linspace(-0.05, 0.05, 21)
        Ef = np.exp(-1j * 2.0 * np.pi * np.outer(fine_nus, t_vec) / N_tot)
        zb = res * S_shifts[best_d].conj()
        nu_b = float(fine_nus[int(np.argmax(np.abs(Ef @ zb) ** 2))])
        atom = np.exp(1j * 2.0 * np.pi * nu_b * t_vec / N_tot) * S_shifts[best_d]
        chosen.append((best_d, nu_b))
        atoms.append(atom)
        Am = np.column_stack(atoms)
        gls, _, _, _ = np.linalg.lstsq(Am, y_td, rcond=None)
        res = y_td - Am @ gls
    Am = np.column_stack(atoms)
    gls, _, _, _ = np.linalg.lstsq(Am, y_td, rcond=None)
    return [c[0] for c in chosen], [c[1] for c in chosen], list(gls)


def _worker_d3c(args):
    seed, snr_grid, perms, inv_p, V_nr, xp_nr, V_tdkd, xp_tdkd, tdkd_mask, V_af, xp_af, pvals_nr = args
    rng = np.random.default_rng(seed)
    N_tot, N_data = 256, 224
    L_info = 2 * N_data - 2
    c1_afdm = 5.0 / (2.0 * N_tot)
    A256 = make_daft(N_tot, c1_afdm, 1.0 / (2.0 * np.pi * N_tot))
    F32 = np.fft.fft(np.eye(32), axis=0) / np.sqrt(32)

    af_mask0 = np.zeros(N_tot, dtype=bool); af_mask0[:16] = True
    af_mask1 = np.zeros(N_tot, dtype=bool); af_mask1[128:144] = True
    nr_p_mask = np.zeros((8, 32), dtype=bool)
    # Non-uniform DMRS symbols m=1 and m=4 (spacing 3 symbols, coprime to 8 -> breaks half-frame Doppler aliasing!)
    nr_p_mask[1, 0::4] = True; nr_p_mask[1, 2::4] = True
    nr_p_mask[4, 0::4] = True; nr_p_mask[4, 2::4] = True
    data_tones_m14 = np.sort(np.concatenate([np.arange(1, 32, 4), np.arange(3, 32, 4)]))

    nu_base = [float(rng.uniform(1.35, 1.75)), float(rng.uniform(-1.75, -1.35))]
    k_ric = 10.0 ** (7.0 / 10.0)
    ch = [[None, None], [None, None]]
    for r in range(2):
        for s in range(2):
            dl = [0, 1, 2]
            fl = [nu_base[s], nu_base[s] + float(rng.uniform(-0.15, 0.15)), nu_base[s] + float(rng.uniform(-0.20, 0.20))]
            gl = [np.sqrt(k_ric / (k_ric + 1.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))] + [
                np.sqrt(0.5 / ((k_ric + 1.0) * 2.0)) * (rng.normal() + 1j * rng.normal()) for _ in range(2)
            ]
            ch[r][s] = (dl, fl, gl)

    info_b = [rng.integers(0, 2, size=L_info) for _ in range(2)]
    d_syms = [gray_16qam_mod(conv_encode_r12(info_b[s], n_total_steps=2 * N_data)[perms[s]]) for s in range(2)]

    x_nr = [xp_nr[s] + V_nr[s] @ d_syms[s] for s in range(2)]
    x_tk = [xp_tdkd[s] + V_tdkd[s] @ d_syms[s] for s in range(2)]
    x_af = [xp_af[s] + V_af[s] @ d_syms[s] for s in range(2)]

    H_nr_true = [[build_multiblk_nr256_td(*ch[r][s]) for s in range(2)] for r in range(2)]
    H_of_true = [[build_single_blk_td(N_tot, *ch[r][s], c1_afdm=0.0) for s in range(2)] for r in range(2)]
    H_af_true = [[build_single_blk_td(N_tot, *ch[r][s], c1_afdm=c1_afdm) for s in range(2)] for r in range(2)]

    y0_nr = np.array([H_nr_true[r][0] @ x_nr[0] + H_nr_true[r][1] @ x_nr[1] for r in range(2)])
    y0_tk = np.array([H_of_true[r][0] @ x_tk[0] + H_of_true[r][1] @ x_tk[1] for r in range(2)])
    y0_af = np.array([H_af_true[r][0] @ x_af[0] + H_af_true[r][1] @ x_af[1] for r in range(2)])
    w_u = (rng.normal(size=(2, N_tot)) + 1j * rng.normal(size=(2, N_tot))) / np.sqrt(2.0)

    out = {}
    for sdb in snr_grid:
        sigma2 = 2.0 * (10.0 ** (-sdb / 10.0))
        y_nr = y0_nr + np.sqrt(sigma2) * w_u
        y_tk = y0_tk + np.sqrt(sigma2) * w_u
        y_af = y0_af + np.sqrt(sigma2) * w_u

        # 1. NR_2DMRS_Lin
        Y_nr_tf = np.array([[F32 @ y_nr[r, m * 32 : (m + 1) * 32] for m in range(8)] for r in range(2)])
        H_lin_tf = np.zeros((8, 32, 2, 2), dtype=np.complex128)
        for r in range(2):
            for s in range(2):
                f0 = 2 * s
                h_dmrs = []
                for m_p, pv in [(1, pvals_nr[s, 0]), (4, pvals_nr[s, 1])]:
                    hp = Y_nr_tf[r, m_p, f0::4] / (np.sqrt(2.0) * pv)  # length 8
                    h_imp = np.fft.ifft(hp)
                    h_pad = np.zeros(32, dtype=np.complex128)
                    h_pad[:3] = h_imp[:3] * np.exp(1j * 2.0 * np.pi * f0 * np.arange(3) / 32.0)
                    h_dmrs.append(np.fft.fft(h_pad))
                for m in range(8):
                    w4 = (m - 1.0) / 3.0
                    H_lin_tf[m, :, r, s] = (1.0 - w4) * h_dmrs[0] + w4 * h_dmrs[1]
        d_eq_lin, v_eq_lin = [[], []], [[], []]
        for m in range(8):
            kl = data_tones_m14 if m in (1, 4) else range(32)
            for k in kl:
                Hk = H_lin_tf[m, k]; yk = Y_nr_tf[:, m, k]
                Wk = np.linalg.solve(Hk @ Hk.conj().T + sigma2 * np.eye(2), Hk)
                for s in range(2):
                    gs = float(np.real(np.vdot(Wk[:, s], Hk[:, s])))
                    d_eq_lin[s].append(np.vdot(Wk[:, s], yk) / max(gs, 1e-6))
                    v_eq_lin[s].append(max((1.0 - gs) / max(gs, 1e-6), 1e-4))
        err_lin = [bool(np.any(bcjr_decode_r12(gray_16qam_llr(np.array(d_eq_lin[s]), np.array(v_eq_lin[s]))[inv_p[s]], n_info=L_info)[0] != info_b[s])) for s in range(2)]

        # 2. NR_2DMRS_NOMP_R3
        Y_p_only = Y_nr_tf * nr_p_mask[None, :, :]
        y_nr_p_td = np.array([np.concatenate([F32.conj().T @ Y_p_only[r, m] for m in range(8)]) for r in range(2)])
        xh_nr = [xp_nr[0].copy(), xp_nr[1].copy()]
        H_nr_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for oit in range(3):
            for r in range(2):
                for s in range(2):
                    ysub = y_nr_p_td[r] if oit == 0 else (y_nr[r] - H_nr_e[r][1 - s] @ xh_nr[1 - s])
                    de, nue, ge = nomp_est_256(ysub, xh_nr[s], "nr", N_tot, L_max=2, K_paths=3)
                    H_nr_e[r][s] = build_multiblk_nr256_td(de, nue, ge)
            err_nr_r3, xh_nr = mimo_pic_fast(y_nr, H_nr_e, (V_nr, xp_nr), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 3. OFDM_TDKD3_NOMP_R3
        xh_tk = [xp_tdkd[0].copy(), xp_tdkd[1].copy()]
        H_tk_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for oit in range(3):
            for r in range(2):
                for s in range(2):
                    ysub = (y_tk[r] * tdkd_mask) if oit == 0 else (y_tk[r] - H_tk_e[r][1 - s] @ xh_tk[1 - s])
                    de, nue, ge = nomp_est_256(ysub, xh_tk[s], "blk", N_tot, L_max=2, K_paths=3, c1_afdm=0.0)
                    H_tk_e[r][s] = build_single_blk_td(N_tot, de, nue, ge, c1_afdm=0.0)
            err_tk_r3, xh_tk = mimo_pic_fast(y_tk, H_tk_e, (V_tdkd, xp_tdkd), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 4. AFDM_EP_NOMP_R3 (sign-corrected!)
        xh_af = [xp_af[0].copy(), xp_af[1].copy()]
        H_af_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        af_masks = [af_mask0, af_mask1]
        for oit in range(3):
            for r in range(2):
                z_af_r = A256 @ y_af[r]
                for s in range(2):
                    ysub = (A256.conj().T @ (z_af_r * af_masks[s])) if oit == 0 else (y_af[r] - H_af_e[r][1 - s] @ xh_af[1 - s])
                    de, nue, ge = nomp_est_256(ysub, xh_af[s], "blk", N_tot, L_max=2, K_paths=3, c1_afdm=c1_afdm)
                    H_af_e[r][s] = build_single_blk_td(N_tot, de, nue, ge, c1_afdm=c1_afdm)
            err_af_r3, xh_af = mimo_pic_fast(y_af, H_af_e, (V_af, xp_af), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 5 & 6. Genie True-CSI
        err_nr_tr, _ = mimo_pic_fast(y_nr, H_nr_true, (V_nr, xp_nr), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)
        err_af_tr, _ = mimo_pic_fast(y_af, H_af_true, (V_af, xp_af), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        out[sdb] = {
            "NR_2DMRS_Lin": float(np.mean(err_lin)),
            "NR_2DMRS_NOMP_R3": float(np.mean(err_nr_r3)),
            "OFDM_TDKD3_NOMP_R3": float(np.mean(err_tk_r3)),
            "AFDM_EP_NOMP_R3": float(np.mean(err_af_r3)),
            "NR_OFDM_TrueCSI": float(np.mean(err_nr_tr)),
            "AFDM_TrueCSI": float(np.mean(err_af_tr)),
        }
    return out


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(20261210)
    N_tot, N_data = 256, 224
    perms = np.array([rng.permutation(4 * N_data) for _ in range(2)])
    inv_p = np.argsort(perms, axis=1)

    # 0) Rule 15 Zero-Noise Guard-Band Leakage Sanity Check on AFDM (c1 = 5 / 512, L_max = 2, pilot at k = 12 in [0..15] & k = 141 in [128..143])!
    c1_af = 5.0 / (2.0 * N_tot)
    A256 = make_daft(N_tot, c1_af, 1.0 / (2.0 * np.pi * N_tot))
    U_af = A256.conj().T
    H_test_int = build_single_blk_td(N_tot, [0, 1, 2], [1.0, 1.0, 1.0], [1.0, 0.5, 0.3], c1_afdm=c1_af)
    z_test = A256 @ (H_test_int @ U_af[:, 12])  # integer Doppler=1, d=0,1,2 -> m = 12 + 1 - 5*d = 13, 8, 3 (ALL inside [0..15]!)
    leak_out = float(np.linalg.norm(z_test[16:])) / float(np.linalg.norm(z_test))
    print(f"[Rule 15 Gate] AFDM integer-Doppler guard leakage outside [0..15]: {leak_out:.3e}", flush=True)
    assert leak_out < 1e-12, f"Guard sign mismatch! leak={leak_out}"

    # 1) NR 8x32 basis (224 data REs, DMRS at m=1, 4 on 8 tones/sat = 32 pilot REs = 12.5%)
    F32 = np.fft.fft(np.eye(32), axis=0) / np.sqrt(32)
    U_nr = np.kron(np.eye(8), F32.conj().T)
    dt_m14 = np.sort(np.concatenate([np.arange(1, 32, 4), np.arange(3, 32, 4)]))
    nr_dcols = []
    for m in range(8):
        nr_dcols.extend([m * 32 + k for k in (dt_m14 if m in (1, 4) else range(32))])
    assert len(nr_dcols) == 224
    V_nr = [U_nr[:, nr_dcols], U_nr[:, nr_dcols]]
    pvals_nr = np.exp(1j * 2 * np.pi * rng.uniform(size=(2, 2, 8)))
    xp_nr = []
    for s, f0 in [(0, 0), (1, 2)]:
        dp = np.zeros((8, 32), dtype=np.complex128)
        dp[1, f0::4] = np.sqrt(2.0) * pvals_nr[s, 0]
        dp[4, f0::4] = np.sqrt(2.0) * pvals_nr[s, 1]
        xp_nr.append(U_nr @ dp.ravel())

    # 2) Non-uniform 3-cluster TDKD basis: reserve [0..10], [80..90], [180..189] -> 11 + 11 + 10 = 32 TD pilot+guard samples!
    #    Remaining 224 TD samples carry 224-pt DFT-spread/orthogonal symbols!
    tdkd_mask = np.zeros(N_tot, dtype=bool)
    tdkd_mask[0:11] = True    # Sat 0 @ n=2 (2..4), Sat 1 @ n=6 (6..8)
    tdkd_mask[80:91] = True   # Sat 0 @ n=82 (82..84), Sat 1 @ n=86 (86..88)
    tdkd_mask[180:190] = True # Sat 0 @ n=181 (181..183), Sat 1 @ n=185 (185..187)
    assert int(np.sum(tdkd_mask)) == 32
    d_td_idx = np.where(~tdkd_mask)[0]
    F224 = np.fft.fft(np.eye(224), axis=0) / np.sqrt(224)
    V_tk = np.zeros((N_tot, 224), dtype=np.complex128)
    V_tk[d_td_idx, :] = F224.conj().T
    V_tdkd = [V_tk, V_tk]
    xp_tdkd = [np.zeros(N_tot, dtype=np.complex128), np.zeros(N_tot, dtype=np.complex128)]
    for pos, ph in [(2, 0.0), (82, 0.7), (181, -1.2)]:
        xp_tdkd[0][pos] = np.sqrt(32.0 / 3.0) * np.exp(1j * ph)
    for pos, ph in [(6, 0.3), (86, -0.9), (185, 1.4)]:
        xp_tdkd[1][pos] = np.sqrt(32.0 / 3.0) * np.exp(1j * ph)

    # 3) Sign-aligned EP-AFDM basis: guard [0..15] (Sat 0 pilot at k=12 -> 12+1.7-5*2 = 3.7..13.7 inside [0..15]!)
    #    and guard [128..143] (Sat 1 pilot at k=141 -> 141-1.7-5*2 = 129.3..139.3 inside [128..143]!)
    af_dcols = list(range(16, 128)) + list(range(144, 256))
    assert len(af_dcols) == 224
    V_af = [U_af[:, af_dcols], U_af[:, af_dcols]]
    xp_af = [np.sqrt(32.0) * U_af[:, 12], np.sqrt(32.0) * U_af[:, 141]]

    snr_grid = [9.0, 11.0, 13.0, 15.0]
    n_fr = 128
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        rows = list(ex.map(_worker_d3c, [(530000 + i, snr_grid, perms, inv_p, V_nr, xp_nr, V_tdkd, xp_tdkd, tdkd_mask, V_af, xp_af, pvals_nr) for i in range(n_fr)]))

    print("=== Probe d3c: Sign-Aligned & Non-Uniform Pilot Duel on Dual-LEO Opposing-Doppler 2x2 MIMO (N=256, N_fr=128) ===", flush=True)
    arms = ["NR_2DMRS_Lin", "NR_2DMRS_NOMP_R3", "OFDM_TDKD3_NOMP_R3", "AFDM_EP_NOMP_R3", "NR_OFDM_TrueCSI", "AFDM_TrueCSI"]
    print("  SNR(dB) | " + " | ".join(f"{a:18s}" for a in arms), flush=True)
    for sdb in snr_grid:
        vals = [np.mean([r[sdb][a] for r in rows]) for a in arms]
        print(f"  {sdb:7.1f} | " + " | ".join(f"{v:18.4f}" for v in vals), flush=True)
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
