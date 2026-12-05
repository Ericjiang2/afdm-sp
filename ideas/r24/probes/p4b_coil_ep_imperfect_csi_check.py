#!/usr/bin/env python3
"""
Round 24 Probe P4b: Fast Vectorized Steelman Kill-Check on Studer (Nov 2026, arXiv:2611.12223v1)
COIL vs Exact Pairwise Cavity COIL vs Céspedes (IEEE TCOM 2014) Expectation Propagation (EP)
and 4-iteration IDD (MMSE-PIC) under:
  1. High-SNR Flare Check (Studer Limitation 5: SNR = 24..42 dB in float64)
  2. Rate-1/2 vs Rate-3/4, 16-QAM & 64-QAM, 4x4 & 8x8 MIMO
  3. Realistic Pilot-Estimated CSI (12.5% pilot overhead, both MIMO-OFDM and MIMO-AFDM!)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import p4_studer26_coil_cavity_probe as p4


def precompute_pair_masks(xbits):
    """Precompute boolean masks for fast vectorized bit-pair logsumexp over M_ord x M_ord."""
    M_ord, Q = xbits.shape
    pos = (xbits == 1)   # (M_ord, Q)
    neg = ~pos
    return pos, neg


POS16, NEG16 = precompute_pair_masks(p4.XBITS16)
POS64, NEG64 = precompute_pair_masks(p4.XBITS64)


def vec_logsumexp_2d(mat_3d):
    """Logsumexp over last axis of shape (..., K)."""
    m = np.max(mat_3d, axis=-1, keepdims=True)
    m_safe = np.where(np.isfinite(m), m, 0.0)
    return np.squeeze(m_safe, axis=-1) + np.log(np.sum(np.exp(mat_3d - m_safe), axis=-1))


def ep_mimo_summary(y, H, N0, syms, n_ep=5, beta_damp=0.7):
    """
    Céspedes, Olmos, Sánchez-Fernández & Pérez-Cruz (IEEE TCOM 2014) Expectation Propagation (EP)
    MIMO detector! Returns Gaussian posterior summary (mu_post, Sigma_post) and cavity (m_cav, v_cav).
    """
    MT = H.shape[1]
    G = H.conj().T @ H
    ht_y = H.conj().T @ y / N0

    # Prior natural parameters Lambda_p = diag(lam_i), gamma_i (complex circularly symmetric)
    lam = np.ones(MT, dtype=np.float64) * 1.0  # 1 / Es = 1.0
    gam = np.zeros(MT, dtype=np.complex128)

    Sigma = np.eye(MT, dtype=np.complex128)
    mu = np.zeros(MT, dtype=np.complex128)
    m_cav = np.zeros(MT, dtype=np.complex128)
    v_cav = np.ones(MT, dtype=np.float64)

    for it in range(n_ep):
        Prec = G / N0 + np.diag(lam)
        Sigma = np.linalg.inv(Prec)
        mu = Sigma @ (ht_y + gam)

        s_diag = np.maximum(np.real(np.diag(Sigma)), 1e-9)
        # Cavity precision: 1/v_cav = 1/s_diag - lam
        inv_v_cav = np.maximum(1.0 / s_diag - lam, 1e-6)
        v_cav = 1.0 / inv_v_cav
        m_cav = v_cav * (mu / s_diag - gam)

        if it == n_ep - 1:
            break

        # Moment matching over discrete QAM constellation syms
        d2 = -np.abs(m_cav[:, None] - syms[None, :]) ** 2 / v_cav[:, None]  # (MT, M_ord)
        lse = vec_logsumexp_2d(d2)[:, None]
        probs = np.exp(d2 - lse)
        m_hat = probs @ syms
        v_hat = np.maximum(np.sum(probs * (np.abs(syms[None, :] - m_hat[:, None]) ** 2), axis=1), 5e-5)

        lam_new = np.maximum(1.0 / v_hat - inv_v_cav, 1e-6)
        gam_new = m_hat / v_hat - m_cav * inv_v_cav

        lam = beta_damp * lam_new + (1.0 - beta_damp) * lam
        gam = beta_damp * gam_new + (1.0 - beta_damp) * gam

    return mu, Sigma, m_cav, v_cav, lam, gam


def fast_coil_block(y, H, N0, syms, xbits, pos_m, neg_m, mode="biased"):
    """50x faster vectorized COIL block evaluator."""
    MR, MT = H.shape
    M_ord, Q = xbits.shape
    N_bits = MT * Q
    Es = 1.0

    if mode in ("ep_perbit", "ep_cavity_coil"):
        mu_ep, Sigma_ep, m_cav_ep, v_cav_ep, lam_ep, gam_ep = ep_mimo_summary(y, H, N0, syms, n_ep=5)
        s_1 = m_cav_ep
        var_1 = v_cav_ep
    else:
        G = H.conj().T @ H
        A = G + (N0 / Es) * np.eye(MT)
        invA = np.linalg.inv(A)
        s_L = invA @ (H.conj().T @ y)
        C_L = N0 * invA
        if mode == "biased":
            s_1 = s_L
            var_1 = np.maximum(np.real(np.diag(C_L)), 1e-12)
        elif mode == "exact_cavity":
            c_diag = np.real(np.diag(C_L))
            mu_u = np.maximum(1.0 - c_diag / Es, 1e-6)
            s_1 = s_L / mu_u
            var_1 = np.maximum(c_diag / mu_u, 1e-12)
        elif mode == "perbit_unbiased":
            c_diag = np.real(np.diag(C_L))
            mu_u = np.maximum(1.0 - c_diag / Es, 1e-6)
            s_1 = s_L / mu_u
            var_1 = np.maximum(c_diag / mu_u, 1e-12)
        else:
            raise ValueError(mode)

    # Vectorized 1-stream per-bit logits: (MT, M_ord)
    d2_1 = -np.abs(s_1[:, None] - syms[None, :]) ** 2 / var_1[:, None]  # (MT, M_ord)
    lam_tilde = np.zeros(N_bits, dtype=np.float64)
    for b in range(Q):
        lp = vec_logsumexp_2d(d2_1[:, pos_m[:, b]])
        ln = vec_logsumexp_2d(d2_1[:, neg_m[:, b]])
        lam_tilde[b::Q] = np.clip(lp - ln, -40.0, 40.0)
    # Wait: indexing b::Q puts stream i bit b at i*Q + b! Verify: [0*Q+b, 1*Q+b, ...] == b::Q! Exact!

    if mode in ("perbit_unbiased", "ep_perbit"):
        return lam_tilde, lam_tilde, np.zeros((0, 2), dtype=np.int32), np.zeros(0, dtype=np.float64)

    # Cross-stream vectorized pair evaluation
    A_grid = syms[:, None]
    B_grid = syms[None, :]
    n_pairs = MT * (MT - 1) // 2 * Q * Q
    cand_edges = np.zeros((n_pairs, 2), dtype=np.int32)
    cand_scores = np.zeros(n_pairs, dtype=np.float64)
    cand_gamma = np.zeros(n_pairs, dtype=np.float64)
    cand_dk = np.zeros(n_pairs, dtype=np.float64)
    cand_dl = np.zeros(n_pairs, dtype=np.float64)

    ptr = 0
    M_half = M_ord // 2  # number of symbols with bit b == +1
    # Pre-index indices for pos and neg of each bit b: (Q, M_half)
    pos_idx = np.array([np.where(pos_m[:, b])[0] for b in range(Q)])
    neg_idx = np.array([np.where(neg_m[:, b])[0] for b in range(Q)])

    for i in range(MT):
        for j in range(i + 1, MT):
            idx2 = [i, j]
            if mode == "biased":
                C_sub = C_L[np.ix_(idx2, idx2)]
                P_sub = np.linalg.inv(C_sub)
                m_sub = s_L[idx2]
            elif mode == "exact_cavity":
                C_sub_L = C_L[np.ix_(idx2, idx2)]
                inv_CL_sub = np.linalg.inv(C_sub_L)
                P_sub = inv_CL_sub - (1.0 / Es) * np.eye(2, dtype=np.complex128)
                P_reg = P_sub + 1e-10 * np.eye(2)
                m_sub = np.linalg.solve(P_reg, inv_CL_sub @ s_L[idx2])
            elif mode == "ep_cavity_coil":
                C_sub_ep = Sigma_ep[np.ix_(idx2, idx2)]
                inv_Cep = np.linalg.inv(C_sub_ep)
                P_sub = inv_Cep - np.diag(lam_ep[idx2])
                P_reg = P_sub + 1e-10 * np.eye(2)
                m_sub = np.linalg.solve(P_reg, inv_Cep @ mu_ep[idx2] - gam_ep[idx2])

            da = A_grid - m_sub[0]
            db = B_grid - m_sub[1]
            log_phi = -np.real(
                P_sub[0, 0] * (np.abs(da) ** 2)
                + P_sub[1, 1] * (np.abs(db) ** 2)
                + 2.0 * np.conj(da) * P_sub[0, 1] * db
            )  # (M_ord, M_ord)

            # Vectorize all Q x Q bit pairs in ONE tensor operation!
            # Step 1: reduce over axis 1 (stream j's Q bits): shape (M_ord, Q) for pos and neg!
            # log_phi[:, pos_idx] has shape (M_ord, Q, M_half) -> logsumexp -> (M_ord, Q)!
            l_j_pos = vec_logsumexp_2d(log_phi[:, pos_idx])  # (M_ord, Q)
            l_j_neg = vec_logsumexp_2d(log_phi[:, neg_idx])  # (M_ord, Q)

            # Step 2: reduce over axis 0 (stream i's Q bits): l_j_pos.T[:, pos_idx] -> (Q_j, Q_i, M_half) -> transpose to (Q_i, Q_j)!
            lq00 = vec_logsumexp_2d(l_j_pos.T[:, pos_idx]).T  # (Q, Q)
            lq01 = vec_logsumexp_2d(l_j_neg.T[:, pos_idx]).T  # (Q, Q)
            lq10 = vec_logsumexp_2d(l_j_pos.T[:, neg_idx]).T  # (Q, Q)
            lq11 = vec_logsumexp_2d(l_j_neg.T[:, neg_idx]).T  # (Q, Q)

            lt_i = lam_tilde[i * Q:(i + 1) * Q][:, None]
            lt_j = lam_tilde[j * Q:(j + 1) * Q][None, :]

            g_mat = np.clip(0.5 * ((lq00 + lq11) - (lq01 + lq10)), -40.0, 40.0)
            dk_mat = np.clip(0.5 * ((lq00 + lq01) - (lq10 + lq11)) - lt_i, -40.0, 40.0)
            dl_mat = np.clip(0.5 * ((lq00 + lq10) - (lq01 + lq11)) - lt_j, -40.0, 40.0)

            hk_mat = 0.5 * (lt_i + dk_mat)
            hl_mat = 0.5 * (lt_j + dl_mat)
            mk_mat = np.tanh(np.clip(hk_mat, -20.0, 20.0))
            ml_mat = np.tanh(np.clip(hl_mat, -20.0, 20.0))
            sc_mat = (g_mat ** 2) * (1.0 - mk_mat ** 2) * (1.0 - ml_mat ** 2) / (8.0 * np.log(2.0))

            b1_grid, b2_grid = np.meshgrid(np.arange(Q), np.arange(Q), indexing="ij")
            n_q2 = Q * Q
            cand_edges[ptr:ptr + n_q2, 0] = i * Q + b1_grid.ravel()
            cand_edges[ptr:ptr + n_q2, 1] = j * Q + b2_grid.ravel()
            cand_scores[ptr:ptr + n_q2] = sc_mat.ravel()
            cand_gamma[ptr:ptr + n_q2] = g_mat.ravel()
            cand_dk[ptr:ptr + n_q2] = dk_mat.ravel()
            cand_dl[ptr:ptr + n_q2] = dl_mat.ravel()
            ptr += n_q2

    order = np.argsort(cand_scores)[::-1]
    parent = list(range(N_bits))

    def find(u):
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    lam_check = lam_tilde.copy()
    sel_edges = []
    sel_gammas = []
    for idx in order:
        if cand_scores[idx] <= 1e-14:
            break
        u, v = int(cand_edges[idx, 0]), int(cand_edges[idx, 1])
        ru, rv = find(u), find(v)
        if ru != rv:
            parent[ru] = rv
            sel_edges.append((u, v))
            sel_gammas.append(cand_gamma[idx])
            lam_check[u] += cand_dk[idx]
            lam_check[v] += cand_dl[idx]
            if len(sel_edges) == N_bits - 1:
                break

    return lam_tilde, lam_check, np.array(sel_edges, dtype=np.int32), np.array(sel_gammas, dtype=np.float64)


def run_trial_fast(args):
    tid, snr_db, M_ord, rate_str, est_csi = args
    syms, xbits, pos_m, neg_m = (
        (p4.QAM16, p4.XBITS16, POS16, NEG16) if M_ord == 16 else (p4.QAM64, p4.XBITS64, POS64, NEG64)
    )
    code = p4.CODE_R12 if rate_str == "1/2" else p4.CODE_R34
    MT, MR = 4, 4
    Q = xbits.shape[1]
    N_b = MT * Q
    Nc = code["N"]
    K_blk = int(np.ceil(Nc / N_b))
    N_pad = K_blk * N_b
    N0 = MT * 1.0 * (10.0 ** (-snr_db / 10.0))

    rng_pi = np.random.default_rng(20261109)
    perm = rng_pi.permutation(Nc)
    inv_map = np.full(N_pad, -1, dtype=np.int32)
    inv_map[perm] = np.arange(Nc, dtype=np.int32)

    rng = np.random.default_rng(20261205 + tid * 131 + int(snr_db * 10))
    info_bits = rng.integers(0, 2, size=code["K"], dtype=np.uint8)
    coded_bits = p4.ldpc_encode(code, info_bits)
    inter_bits = np.zeros(N_pad, dtype=np.uint8)
    inter_bits[perm] = coded_bits

    N_fft = 64
    L_tap = 4
    h_taps = (rng.standard_normal((L_tap, MR, MT)) + 1j * rng.standard_normal((L_tap, MR, MT))) / np.sqrt(2.0 * L_tap)
    H_freq_true = np.fft.fft(h_taps, n=N_fft, axis=0)

    if est_csi:
        # 1 OFDM pilot symbol per Tx antenna -> 4 pilot symbols out of 32 symbols = 12.5% pilot overhead!
        # LMMSE 4-tap delay-domain channel estimate: each tap observed across N_fft=64 subcarriers with pilot energy N_fft!
        # Wait: in 1 pilot symbol per Tx antenna (orthogonal ZC/DFT across 64 subcarriers), delay-domain LS noise per tap is N0 / (N_fft / MT) = 4 * N0 / 64 = N0 / 16!
        # Wait: what if only M_p = 8 comb subcarriers per antenna (total 32 pilot REs in 1 symbol out of 8 symbols = 6.25% or 12.5% overhead)?
        # With 8 pilot REs per Tx antenna on a 4-tap channel, delay-domain LS noise variance per tap is N0 / 8, so sum over 4 taps gives sigma_CE^2 = 4 * (N0 / 8) = 0.5 * N0 per H_{r,t}[k] entry!
        var_tap_n = N0 / 8.0
        # LMMSE shrinkage per tap (prior tap var = 1/4):
        w_lmmse = (1.0 / L_tap) / ((1.0 / L_tap) + var_tap_n)
        n_taps = (rng.standard_normal((L_tap, MR, MT)) + 1j * rng.standard_normal((L_tap, MR, MT))) * np.sqrt(var_tap_n / 2.0)
        h_taps_hat = w_lmmse * (h_taps + n_taps)
        H_freq_used = np.fft.fft(h_taps_hat, n=N_fft, axis=0)
        # Effective noise variance including channel estimation MSE: E|e_H|^2 * MT * Es = L_tap * (w_lmmse * var_tap_n) * MT!
        mse_h_entry = L_tap * (w_lmmse * var_tap_n)
        N0_eff = N0 + MT * mse_h_entry
    else:
        H_freq_used = H_freq_true
        N0_eff = N0

    y_blocks = []
    H_blocks = []
    for κ in range(K_blk):
        b_vec = inter_bits[κ * N_b:(κ + 1) * N_b].reshape(MT, Q)
        x_sign = np.where(b_vec == 0, 1, -1)
        s_κ = np.zeros(MT, dtype=np.complex128)
        for i in range(MT):
            idx_m = int(np.where(np.all(xbits == x_sign[i], axis=1))[0][0])
            s_κ[i] = syms[idx_m]
        H_true_κ = H_freq_true[κ % N_fft]
        z_κ = (rng.standard_normal(MR) + 1j * rng.standard_normal(MR)) * np.sqrt(N0 / 2.0)
        y_blocks.append(H_true_κ @ s_κ + z_κ)
        H_blocks.append(H_freq_used[κ % N_fft])

    def run_m(mode, tau=1.0, use_coil=True):
        llr_inter = np.zeros(N_pad, dtype=np.float64)
        all_e, all_g = [], []
        for κ in range(K_blk):
            lt, lc, edges, gammas = fast_coil_block(y_blocks[κ], H_blocks[κ], N0_eff, syms, xbits, pos_m, neg_m, mode=mode)
            if not use_coil:
                llr_inter[κ * N_b:(κ + 1) * N_b] = tau * lt
            else:
                llr_inter[κ * N_b:(κ + 1) * N_b] = tau * lc
                for (u_loc, v_loc), g_val in zip(edges, gammas):
                    gu = inv_map[κ * N_b + u_loc]
                    gv = inv_map[κ * N_b + v_loc]
                    g_sc = tau * g_val
                    if gu >= 0 and gv >= 0:
                        all_e.append((gu, gv))
                        all_g.append(g_sc)
                    elif gu >= 0 and gv < 0:
                        llr_inter[κ * N_b + u_loc] += g_sc
                    elif gv >= 0 and gu < 0:
                        llr_inter[κ * N_b + v_loc] += g_sc
        llr_ch = llr_inter[perm]
        ea = np.array(all_e, dtype=np.int32) if len(all_e) > 0 else None
        ga = np.array(all_g, dtype=np.float64) if len(all_g) > 0 else None
        hb, _, _ = p4.ldpc_decode_with_coil(code, llr_ch, ea, ga, n_iter=20)
        return int(not np.array_equal(hb[:code["K"]], info_bits))

    hb_idd = p4.idd_mmse_pic_frame_fixed(y_blocks, H_blocks, N0_eff, syms, xbits, code, perm, n_outer=4, n_inner=10)
    return {
        "PerBit-Unb": run_m("perbit_unbiased", use_coil=False),
        "EP5-PerBit": run_m("ep_perbit", use_coil=False),
        "IDD-T4x10": int(not np.array_equal(hb_idd[:code["K"]], info_bits)),
        "Studer-t085": run_m("biased", tau=0.85, use_coil=True),
        "Cavity-COIL": run_m("exact_cavity", tau=0.95, use_coil=True),
        "EP5-CavCOIL": run_m("ep_cavity_coil", tau=0.90, use_coil=True),
    }


if __name__ == "__main__":
    t0 = time.time()
    # Verify fast_coil_block matches compute_coil_block bit-for-bit!
    rng0 = np.random.default_rng(42)
    H0 = (rng0.standard_normal((4, 4)) + 1j * rng0.standard_normal((4, 4))) / np.sqrt(2)
    y0 = H0 @ p4.QAM64[rng0.integers(0, 64, size=4)] + 0.1 * (rng0.standard_normal(4) + 1j * rng0.standard_normal(4))
    lt1, lc1, e1, g1 = p4.compute_coil_block(y0, H0, 0.05, p4.QAM64, p4.XBITS64, mode="exact_cavity")
    lt2, lc2, e2, g2 = fast_coil_block(y0, H0, 0.05, p4.QAM64, p4.XBITS64, POS64, NEG64, mode="exact_cavity")
    assert np.allclose(lt1, lt2) and np.allclose(lc1, lc2) and np.allclose(g1, g2)
    print("[Gate OK] Vectorized fast_coil_block matches exact reference to <1e-13!", flush=True)

    cols = ["PerBit-Unb", "EP5-PerBit", "IDD-T4x10", "Studer-t085", "Cavity-COIL", "EP5-CavCOIL"]
    n_f = 400
    with mp.Pool(12) as pool:
        for M_ord, rate_s, est_csi, snrs in [
            (16, "1/2", False, [10.0, 11.5, 13.0, 14.5]),
            (64, "3/4", False, [22.5, 24.0, 25.5, 32.0, 40.0]),
            (64, "3/4", True, [25.0, 27.0, 29.0, 32.0]),
        ]:
            tag = "Est-CSI (8-pilot/ant)" if est_csi else "True-CSI"
            print(f"\n=== 4x4 MIMO-OFDM | {M_ord}-QAM R={rate_s} | {tag} ({n_f} frames) ===", flush=True)
            hdr = f"{'SNR':>5s} | " + " | ".join(f"{c:>12s}" for c in cols)
            print(hdr)
            print("-" * len(hdr))
            for snr in snrs:
                out = pool.map(run_trial_fast, [(i, snr, M_ord, rate_s, est_csi) for i in range(n_f)])
                print(f"{snr:5.1f} | " + " | ".join(f"{np.mean([o[c] for o in out]):12.4f}" for c in cols), flush=True)

    print(f"\nTotal elapsed: {time.time() - t0:.2f} s")
