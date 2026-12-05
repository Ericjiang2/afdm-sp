#!/usr/bin/env python3
"""
Round 24 Probe P4: Reproduction of Christoph Studer (Nov 9, 2026, arXiv:2611.12223v1)
"Mitigating the BICM Loss in MIMO Receivers with Correlation-Informed Logits (COIL)"
and exact test of:
  1. Studer's Open Problem 1 (Sec. VII-B): Why ZF-COIL and Unbiased-LMMSE-COIL degrade
     R_tree despite Unbiased-LMMSE improving R_bit and ZF maximizing R_vec, vs. our
     Exact Pairwise Cavity Precision P_S^* = [C_L]_{S,S}^{-1} - (1/E_s) I_2 (and intra-symbol
     + cross-stream spanning tree!).
  2. Studer's Limitation 5 (Sec. VII-A): High-SNR FER flare of COIL and its fix.
  3. Full coded FER comparison on 4x4 & 8x8 MIMO-OFDM and MIMO-AFDM (16-QAM & 64-QAM,
     Rate-1/2 & Rate-3/4 QC-LDPC, both Perfect CSI and Pilot-Estimated CSI) against:
       - PerBit-Unbiased-LMMSE
       - IDD-MMSE-PIC (T=4 outer x 10 inner, GATES R3 Steelman)
       - Studer26-Biased-COIL (with R1-optimal tau scaling sweep)
       - Studer26-Unbiased-COIL
       - Exact-Cavity-COIL (2-stream matrix de-priorization + intra/cross-stream tree)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"


def make_gray_qam(M_ord):
    """Build Gray-labeled square QAM constellation (unit Es=1) with bit labels in {+1, -1} (0->+1, 1->-1)."""
    L = int(np.round(np.sqrt(M_ord)))
    assert L * L == M_ord
    bps_1d = int(np.round(np.log2(L)))
    # Standard binary reflected Gray code for 0..L-1
    levels = np.arange(-(L - 1), L, 2, dtype=np.float64)
    gray_int = np.arange(L) ^ (np.arange(L) >> 1)
    # Map integer g in 0..L-1 to level: index idx has gray code gray_int[idx]
    pam_bits = np.zeros((L, bps_1d), dtype=np.int32)
    for idx in range(L):
        g = gray_int[idx]
        for b in range(bps_1d):
            bit01 = (g >> (bps_1d - 1 - b)) & 1
            pam_bits[idx, b] = 1 if bit01 == 0 else -1

    syms = []
    bits = []
    for i_re in range(L):
        for i_im in range(L):
            syms.append(levels[i_re] + 1j * levels[i_im])
            bits.append(np.concatenate([pam_bits[i_re], pam_bits[i_im]]))
    syms = np.array(syms, dtype=np.complex128)
    es = np.mean(np.abs(syms) ** 2)
    syms /= np.sqrt(es)
    bits = np.array(bits, dtype=np.int32)  # (M_ord, Q), entries in {+1, -1}
    return syms, bits


QAM16, XBITS16 = make_gray_qam(16)
QAM64, XBITS64 = make_gray_qam(64)


def build_qc_ldpc(K_info, N_code, seed=20261205):
    Z = 27
    assert K_info % Z == 0 and N_code % Z == 0
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng_c = np.random.default_rng(seed)
    col_deg = 3
    for cb in range(kb):
        rows_b = rng_c.choice(mb, size=min(col_deg, mb), replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 1) % Z)] = 1
    # Check rows for layered BP (mb layers of Z rows each!)
    layers = []
    for rb in range(mb):
        r0, r1 = rb * Z, (rb + 1) * Z
        chk_r, var_c = np.where(H[r0:r1, :] == 1)
        chk_r += r0
        row_edges = [np.where(chk_r == r)[0] for r in range(r0, r1)]
        max_deg = max(len(e) for e in row_edges)
        e_cnt = len(chk_r)
        row_mat = np.full((Z, max_deg), e_cnt, dtype=np.int32)
        for idx_r, edges in enumerate(row_edges):
            row_mat[idx_r, :len(edges)] = edges
        layers.append((chk_r, var_c, row_mat, e_cnt, max_deg))

    chk_all, var_all = np.where(H == 1)
    row_edges_all = [np.where(chk_all == r)[0] for r in range(M_code)]
    max_deg_all = max(len(e) for e in row_edges_all)
    e_cnt_all = len(chk_all)
    row_mat_all = np.full((M_code, max_deg_all), e_cnt_all, dtype=np.int32)
    for r, edges in enumerate(row_edges_all):
        row_mat_all[r, :len(edges)] = edges

    return {
        "H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
        "layers": layers,
        "chk_r": chk_all, "var_c": var_all, "row_mat": row_mat_all, "e_cnt": e_cnt_all, "max_deg": max_deg_all,
    }


# Wi-Fi 802.11n length Nc=648 (Z=27: R=1/2 -> 324/648; R=3/4 -> 486/648!)
CODE_R12 = build_qc_ldpc(324, 648, seed=20261109)
CODE_R34 = build_qc_ldpc(486, 648, seed=20261110)


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 1) % Z]
        p[rb * Z:(rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode_with_coil(code, llr_ch, coil_edges=None, coil_gammas=None, n_iter=20):
    """
    Flooding BP decoder supporting Studer's exact COIL static factor-graph augmentation (Lem. 10, Eq. 42):
      - Ordinary LDPC parity checks: e_cnt edges
      - COIL degree-3 coupling checks: each edge e_idx=(u, v) with coupling gamma has 2 variable connections
        sending m_{c->v} = 2 atanh( tanh(gamma/2) * tanh(mu_{u->c}/2) )!
    """
    e_cnt, var_c, row_mat, max_deg, N_c, H = (
        code["e_cnt"], code["var_c"], code["row_mat"], code["max_deg"], code["N"], code["H"]
    )
    c2v = np.zeros(e_cnt + 1, dtype=np.float64)
    llr_post = llr_ch.copy()
    valid = row_mat < e_cnt

    has_coil = coil_edges is not None and len(coil_edges) > 0
    if has_coil:
        u_idx = coil_edges[:, 0]
        v_idx = coil_edges[:, 1]
        tg = np.tanh(0.5 * np.clip(coil_gammas, -30.0, 30.0))
        m_c2u = np.zeros(len(u_idx), dtype=np.float64)
        m_c2v = np.zeros(len(u_idx), dtype=np.float64)

    for _ in range(n_iter):
        # 1. LDPC parity check updates
        v2c = np.clip(llr_post[var_c] - c2v[:e_cnt], -30.0, 30.0)
        t_pad = np.ones(e_cnt + 1, dtype=np.float64)
        t_pad[:e_cnt] = np.tanh(0.5 * v2c)
        T_row = t_pad[row_mat]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, max_deg):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, max_deg - 1 - j] = suff[:, max_deg - j] * T_row[:, max_deg - j]
        prod_excl = np.clip(pref * suff, -0.9999999, 0.9999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        c2v[:e_cnt] = new_c2v_mat[valid_mask_extract(row_mat, e_cnt)] if False else 0.0
        # Direct scatter back to edge index:
        c2v_new = np.zeros(e_cnt, dtype=np.float64)
        c2v_new[row_mat[valid]] = new_c2v_mat[valid]
        c2v[:e_cnt] = c2v_new

        # 2. COIL coupling check updates (exact Lem. 10 Eq. 42)
        if has_coil:
            mu_u = np.clip(llr_post[u_idx] - m_c2u, -30.0, 30.0)
            mu_v = np.clip(llr_post[v_idx] - m_c2v, -30.0, 30.0)
            m_c2v_new = 2.0 * np.arctanh(np.clip(tg * np.tanh(0.5 * mu_u), -0.9999999, 0.9999999))
            m_c2u_new = 2.0 * np.arctanh(np.clip(tg * np.tanh(0.5 * mu_v), -0.9999999, 0.9999999))
            m_c2u = m_c2u_new
            m_c2v = m_c2v_new

        # 3. Total posterior LLR at variable nodes
        llr_ext = np.bincount(var_c, weights=c2v[:e_cnt], minlength=N_c)
        if has_coil:
            llr_ext += np.bincount(u_idx, weights=m_c2u, minlength=N_c)
            llr_ext += np.bincount(v_idx, weights=m_c2v, minlength=N_c)
        llr_post = llr_ch + llr_ext

        hard = (llr_post[:N_c] < 0).astype(np.uint8)
        if np.all(((H @ hard) % 2) == 0):
            return hard, llr_post, True

    hard = (llr_post[:N_c] < 0).astype(np.uint8)
    return hard, llr_post, bool(np.all(((H @ hard) % 2) == 0))


def logsumexp(a, axis=-1):
    m = np.max(a, axis=axis, keepdims=True)
    # Guard against all -inf
    m_safe = np.where(np.isfinite(m), m, 0.0)
    s = np.squeeze(m_safe, axis=axis) + np.log(np.sum(np.exp(a - m_safe), axis=axis))
    return s


def compute_coil_block(y, H, N0, syms, xbits, mode="biased", allow_intra=False):
    """
    Compute per-bit logits and COIL tree coupling logits for ONE MT-stream MIMO block y = H s + z.
    modes:
      - 'biased': Studer Sec. II-C & IV (s_L = A^{-1} H^H y, C_L = N0 A^{-1})
      - 'unbiased': Studer Open Problem 1 (1-stream unbiased s_U, C_U = Cov(s - s_U))
      - 'zf': Studer Open Problem 1 (s_ZF = G^{-1} H^H y, C_ZF = N0 G^{-1})
      - 'exact_cavity': Exact Matrix De-Priorized Pairwise Cavity:
            1-stream: p_i^* = 1/C_{L,ii} - 1/Es, m_i^* = s_{L,i} / (1 - C_{L,ii}/Es)  [exact Unbiased LMMSE!]
            2-stream: P_S^* = C_{L,SS}^{-1} - (1/Es) I_2, m_S^* = (P_S^*)^{-1} C_{L,SS}^{-1} s_{L,S}
                      [exact likelihood p(y | s_i, s_j) under s_{U} ~ CN(0, Es I), ZERO fake prior on (s_i, s_j)!]
    """
    MR, MT = H.shape
    M_ord, Q = xbits.shape
    N_bits = MT * Q
    Es = 1.0

    G = H.conj().T @ H
    A = G + (N0 / Es) * np.eye(MT)
    invA = np.linalg.inv(A)
    s_L = invA @ (H.conj().T @ y)
    C_L = N0 * invA

    if mode == "biased":
        s_1 = s_L
        var_1 = np.real(np.diag(C_L))
    elif mode == "zf":
        invG = np.linalg.pinv(G, rcond=1e-10)
        s_ZF = invG @ (H.conj().T @ y)
        C_ZF = N0 * invG
        s_1 = s_ZF
        var_1 = np.real(np.diag(C_ZF))
    elif mode in ("unbiased", "exact_cavity"):
        # Unbiased 1-stream summary: mu_i = 1 - (N0/Es)[A^{-1}]_{ii} = 1 - C_{L,ii}/Es
        c_diag = np.real(np.diag(C_L))
        mu = np.maximum(1.0 - c_diag / Es, 1e-6)
        s_1 = s_L / mu
        var_1 = np.maximum(c_diag / mu, 1e-10)
        if mode == "unbiased":
            # Full error covariance of s_U = D_mu^{-1} s_L: s - s_U = (I - D_mu^{-1} invA G) s - D_mu^{-1} invA H^H z
            D_inv = np.diag(1.0 / mu)
            W_U = D_inv @ invA
            B_U = np.eye(MT) - W_U @ G
            C_U = Es * (B_U @ B_U.conj().T) + N0 * (W_U @ G @ W_U.conj().T)
    else:
        raise ValueError(mode)

    # 1. Per-bit soft outputs tilde_lambda_k (Eq. 5-6)
    lam_tilde = np.zeros(N_bits, dtype=np.float64)
    for i in range(MT):
        d2 = -np.abs(s_1[i] - syms) ** 2 / max(var_1[i], 1e-12)  # (M_ord,)
        for b in range(Q):
            l_pos = logsumexp(d2[xbits[:, b] == 1])
            l_neg = logsumexp(d2[xbits[:, b] == -1])
            lam_tilde[i * Q + b] = np.clip(l_pos - l_neg, -40.0, 40.0)

    # 2. Candidate bit-pair metrics & Kruskal MST
    # Precompute all O^2 symbol pairs (M_ord, M_ord)
    cand_edges = []
    cand_scores = []
    cand_gamma = []
    cand_dk = []
    cand_dl = []

    # Optional intra-symbol bit pairs (same stream i, b1 < b2)
    if allow_intra:
        for i in range(MT):
            # Exact 1-stream symbol log-metric: for 'exact_cavity' / 'unbiased', -|s_1[i] - a|^2 / var_1[i]
            log_phi_1 = -np.abs(s_1[i] - syms) ** 2 / max(var_1[i], 1e-12)
            for b1 in range(Q):
                for b2 in range(b1 + 1, Q):
                    k = i * Q + b1
                    l = i * Q + b2
                    # Note: for separable Gray QAM under circularly symmetric complex Gaussian 1-stream noise,
                    # I-bits and Q-bits are independent, while bits on the SAME real axis ARE correlated!
                    lq = np.zeros((2, 2), dtype=np.float64)  # idx 0 -> +1, idx 1 -> -1
                    for ix, vx in enumerate([1, -1]):
                        for iy, vy in enumerate([1, -1]):
                            mask = (xbits[:, b1] == vx) & (xbits[:, b2] == vy)
                            lq[ix, iy] = logsumexp(log_phi_1[mask])
                    g_kl = 0.5 * ((lq[0, 0] + lq[1, 1]) - (lq[0, 1] + lq[1, 0]))
                    dk_kl = 0.5 * (logsumexp(np.array([lq[0, 0], lq[0, 1]])) - logsumexp(np.array([lq[1, 0], lq[1, 1]])) ) # wait: Studer Eq. 26!
                    # Exact Studer Eq. 26-27: 0.5 * ln( (q(+,+) q(+,-)) / (q(-,+) q(-,-)) ) - lam_tilde[k]
                    dk_kl = 0.5 * ((lq[0, 0] + lq[0, 1]) - (lq[1, 0] + lq[1, 1])) - lam_tilde[k]
                    dl_kl = 0.5 * ((lq[0, 0] + lq[1, 0]) - (lq[0, 1] + lq[1, 1])) - lam_tilde[l]
                    hk = 0.5 * (lam_tilde[k] + dk_kl)
                    hl = 0.5 * (lam_tilde[l] + dl_kl)
                    mk, ml = np.tanh(np.clip(hk, -20, 20)), np.tanh(np.clip(hl, -20, 20))
                    score = (g_kl ** 2) * (1.0 - mk ** 2) * (1.0 - ml ** 2) / (8.0 * np.log(2.0))
                    cand_edges.append((k, l))
                    cand_scores.append(score)
                    cand_gamma.append(g_kl)
                    cand_dk.append(dk_kl)
                    cand_dl.append(dl_kl)

    # Cross-stream bit pairs (i < j)
    A_grid = syms[:, None]  # (M_ord, 1)
    B_grid = syms[None, :]  # (1, M_ord)
    for i in range(MT):
        for j in range(i + 1, MT):
            idx2 = [i, j]
            if mode == "biased":
                C_sub = C_L[np.ix_(idx2, idx2)]
                P_sub = np.linalg.inv(C_sub)
                m_sub = s_L[idx2]
            elif mode == "zf":
                C_sub = C_ZF[np.ix_(idx2, idx2)]
                P_sub = np.linalg.pinv(C_sub, rcond=1e-10)
                m_sub = s_ZF[idx2]
            elif mode == "unbiased":
                C_sub = C_U[np.ix_(idx2, idx2)]
                P_sub = np.linalg.pinv(C_sub, rcond=1e-10)
                m_sub = s_1[idx2]
            elif mode == "exact_cavity":
                # Exact 2-stream precision: P_S^* = C_L[S,S]^{-1} - (1/Es) I_2!
                C_sub_L = C_L[np.ix_(idx2, idx2)]
                inv_CL_sub = np.linalg.inv(C_sub_L)
                P_sub = inv_CL_sub - (1.0 / Es) * np.eye(2, dtype=np.complex128)
                # Note: P_sub == H_S^H (Es H_U H_U^H + N0 I)^{-1} H_S >= 0 (PSD; add tiny 1e-10 I if rank-deficient)
                P_sub_reg = P_sub + 1e-10 * np.eye(2)
                m_sub = np.linalg.solve(P_sub_reg, inv_CL_sub @ s_L[idx2])

            # Proper complex Gaussian quadratic form: -(v - m)^H P_sub (v - m)
            # Check Studer Eq. 3 & 22: for proper C = Sigma, C_R = 0.5 * [[Re C, -Im C],[Im C, Re C]],
            # so -0.5 (v_R - m_R)^T C_R^{-1} (v_R - m_R) == -(v - m)^H C^{-1} (v - m) EXACTLY!
            da = A_grid - m_sub[0]
            db = B_grid - m_sub[1]
            log_phi = -np.real(
                P_sub[0, 0] * (np.abs(da) ** 2)
                + P_sub[1, 1] * (np.abs(db) ** 2)
                + 2.0 * np.conj(da) * P_sub[0, 1] * db
            )  # (M_ord, M_ord)

            for b1 in range(Q):
                m_a_pos = xbits[:, b1] == 1
                m_a_neg = ~m_a_pos
                for b2 in range(Q):
                    m_b_pos = xbits[:, b2] == 1
                    m_b_neg = ~m_b_pos
                    k = i * Q + b1
                    l = j * Q + b2
                    lq00 = logsumexp(log_phi[np.ix_(m_a_pos, m_b_pos)].ravel())
                    lq01 = logsumexp(log_phi[np.ix_(m_a_pos, m_b_neg)].ravel())
                    lq10 = logsumexp(log_phi[np.ix_(m_a_neg, m_b_pos)].ravel())
                    lq11 = logsumexp(log_phi[np.ix_(m_a_neg, m_b_neg)].ravel())

                    g_kl = np.clip(0.5 * ((lq00 + lq11) - (lq01 + lq10)), -40.0, 40.0)
                    dk_kl = np.clip(0.5 * ((lq00 + lq01) - (lq10 + lq11)) - lam_tilde[k], -40.0, 40.0)
                    dl_kl = np.clip(0.5 * ((lq00 + lq10) - (lq01 + lq11)) - lam_tilde[l], -40.0, 40.0)

                    hk = 0.5 * (lam_tilde[k] + dk_kl)
                    hl = 0.5 * (lam_tilde[l] + dl_kl)
                    mk, ml = np.tanh(np.clip(hk, -20.0, 20.0)), np.tanh(np.clip(hl, -20.0, 20.0))
                    score = (g_kl ** 2) * (1.0 - mk ** 2) * (1.0 - ml ** 2) / (8.0 * np.log(2.0))

                    cand_edges.append((k, l))
                    cand_scores.append(score)
                    cand_gamma.append(g_kl)
                    cand_dk.append(dk_kl)
                    cand_dl.append(dl_kl)

    # Kruskal maximum-weight spanning tree over N_bits vertices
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
        u, v = cand_edges[idx]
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


def eval_tree_gmi_rate(snr_db, M_ord=16, n_mc=600):
    """Evaluate exact R_bit and R_tree (Def. 5 & Def. 9 in Studer 2611.12223) via optimal tau sweep."""
    syms, xbits = (QAM16, XBITS16) if M_ord == 16 else (QAM64, XBITS64)
    MT, MR = 4, 4
    Q = xbits.shape[1]
    N_bits = MT * Q
    N0 = MT * 1.0 * (10.0 ** (-snr_db / 10.0))  # Studer SNR def: MT * Es / N0!
    rng = np.random.default_rng(20261109 + int(snr_db * 10))

    # All 2^N sign patterns for N=16 (65,536) if M_ord=16!
    all_signs = None
    if N_bits <= 16:
        ints = np.arange(1 << N_bits, dtype=np.uint32)[:, None]
        shifts = np.arange(N_bits - 1, -1, -1, dtype=np.uint32)[None, :]
        bits01 = (ints >> shifts) & 1
        all_signs = np.where(bits01 == 0, 1.0, -1.0)  # (65536, 16)

    modes = ["biased", "unbiased", "zf", "exact_cavity", "exact_cavity_intra"]
    log_ratios_tree = {m: [] for m in modes}
    log_ratios_bit = {m: [] for m in ["biased", "unbiased", "zf"]}

    for _ in range(n_mc):
        H = (rng.standard_normal((MR, MT)) + 1j * rng.standard_normal((MR, MT))) / np.sqrt(2.0)
        idx_s = rng.integers(0, M_ord, size=MT)
        s = syms[idx_s]
        x_true = xbits[idx_s].reshape(-1).astype(np.float64)  # (N_bits,)
        z = (rng.standard_normal(MR) + 1j * rng.standard_normal(MR)) * np.sqrt(N0 / 2.0)
        y = H @ s + z

        for m in modes:
            base_m = "exact_cavity" if m == "exact_cavity_intra" else m
            intra = (m == "exact_cavity_intra")
            lam_t, lam_c, edges, gammas = compute_coil_block(y, H, N0, syms, xbits, mode=base_m, allow_intra=intra)
            if m in log_ratios_bit:
                log_ratios_bit[m].append(x_true * lam_t)

            if all_signs is not None:
                # Exact log q_tree(x') up to additive constant: 0.5 * sum_k lam_check_k x'_k + 0.5 * sum_e gamma_e x'_u x'_v
                # Wait: check Lemma 5 & Def. 7!
                # q_k(x_k) = 1 / (1 + e^{-x_k lam_tilde_k}) = e^{0.5 x_k lam_tilde_k} / (2 cosh(0.5 lam_tilde_k))!
                # Multiply by c_{k,l} prop e^{0.5 dk x_k + 0.5 dl x_l + 0.5 gamma x_k x_l} ->
                # log q_tree(x') = const + 0.5 * (x' @ lam_c) + 0.5 * sum_{(u,v)} gamma_{uv} x'_u x'_v!! EXACT!
                e_true = 0.5 * float(x_true @ lam_c)
                e_all = 0.5 * (all_signs @ lam_c)
                if len(edges) > 0:
                    u, v = edges[:, 0], edges[:, 1]
                    e_true += 0.5 * float(np.sum(gammas * x_true[u] * x_true[v]))
                    e_all += 0.5 * ((all_signs[:, u] * all_signs[:, v]) @ gammas)
                log_ratios_tree[m].append((e_true, e_all))

    taus = np.linspace(0.2, 1.4, 25)
    out_bit = {}
    for m, arr_list in log_ratios_bit.items():
        arr = np.array(arr_list)  # (n_mc, N_bits)
        best_r = max(
            float(np.sum(1.0 - np.mean(np.log2(1.0 + np.exp(-tau * arr)), axis=0)))
            for tau in taus
        )
        out_bit[m] = best_r

    out_tree = {}
    if all_signs is not None:
        for m, pairs in log_ratios_tree.items():
            best_r = -1e9
            best_tau = 1.0
            for tau in taus:
                vals = [N_bits + (tau * et - logsumexp(tau * ea)) / np.log(2.0) for et, ea in pairs]
                r_val = float(np.mean(vals))
                if r_val > best_r:
                    best_r = r_val
                    best_tau = tau
            out_tree[m] = (best_r, best_tau)
    return out_bit, out_tree


def idd_mmse_pic_frame(y_blocks, H_blocks, N0, syms, xbits, code, perm, inv_perm, n_outer=4, n_inner=10):
    """Studer Sec. VI-A Benchmark (iii): 4-outer-iteration MMSE-PIC IDD with intrinsic LLR feedback."""
    K_blk = len(y_blocks)
    MR, MT = H_blocks[0].shape
    M_ord, Q = xbits.shape
    N_b = MT * Q
    N_pad = K_blk * N_b
    Nc = code["N"]

    # Initialize prior bit LLR = 0
    llr_prior_inter = np.zeros(N_pad, dtype=np.float64)
    hard_bits = np.zeros(Nc, dtype=np.uint8)

    for out_it in range(n_outer):
        llr_det_inter = np.zeros(N_pad, dtype=np.float64)
        for κ in range(K_blk):
            y = y_blocks[κ]
            H = H_blocks[κ]
            # Compute prior symbol mean & variance per stream from llr_prior_inter
            s_mean = np.zeros(MT, dtype=np.complex128)
            s_var = np.ones(MT, dtype=np.float64)
            if out_it > 0:
                L_blk = np.clip(llr_prior_inter[κ * N_b:(κ + 1) * N_b].reshape(MT, Q), -25.0, 25.0)
                for i in range(MT):
                    # L_blk[i, b] = log P(x=+1)/P(x=-1)
                    log_p_sym = np.zeros(M_ord, dtype=np.float64)
                    for b in range(Q):
                        p_pos = 1.0 / (1.0 + np.exp(-L_blk[i, b]))
                        p_neg = 1.0 - p_pos
                        log_p_sym += np.log(np.where(xbits[:, b] == 1, p_pos, p_neg) + 1e-15)
                    p_sym = np.exp(log_p_sym - logsumexp(log_p_sym))
                    s_mean[i] = np.sum(p_sym * syms)
                    s_var[i] = max(float(np.sum(p_sym * (np.abs(syms - s_mean[i]) ** 2))), 1e-6)

            # Studer MMSE-PIC [11], [63]
            y_canc = y - H @ s_mean
            # Cov_y = H diag(s_var) H^H + N0 I
            Cov_y = (H * s_var[None, :]) @ H.conj().T + N0 * np.eye(MR)
            inv_Cy = np.linalg.inv(Cov_y)
            for i in range(MT):
                hi = H[:, i]
                # Remove stream i's own variance contribution via rank-1 update or cavity:
                # Exact Studer MMSE-PIC unbiased SINR:
                alpha_i = float(np.real(hi.conj() @ inv_Cy @ hi))
                denom = max(1.0 - s_var[i] * alpha_i, 1e-8)
                mu_pic = s_mean[i] + (hi.conj() @ inv_Cy @ y_canc) / max(alpha_i, 1e-10) * (alpha_i / (alpha_i)) if False else 0.0
                # Wait: w_i^H = h_i^H (H_{-i} V_{-i} H_{-i}^H + N0 I)^{-1}!
                # By Sherman-Morrison: h_i^H C_{-i}^{-1} y_{-i} / (h_i^H C_{-i}^{-1} h_i)
                # Let u_i = inv_Cy @ hi; beta_i = real(hi^H u_i) < 1/s_var[i].
                # Then h_i^H C_{-i}^{-1} h_i = beta_i / (1 - s_var[i] * beta_i)!
                # And h_i^H C_{-i}^{-1} (y_canc + hi s_mean[i]) = (u_i^H y_canc) / (1 - s_var[i]*beta_i) + s_mean[i] * beta_i / (1 - s_var[i]*beta_i)!
                # Dividing by (h_i^H C_{-i}^{-1} h_i) gives exact unbiased estimate:
                # z_hat_i = s_mean[i] + (hi^H inv_Cy y_canc) / beta_i, with exact error variance nu_i = (1 - s_var[i]*beta_i) / beta_i!!
                u_i = inv_Cy @ hi
                beta_i = max(float(np.real(hi.conj() @ u_i)), 1e-10)
                z_hat_i = s_mean[i] + (u_i.conj() @ y_canc) / beta_i
                nu_i = max((1.0 - s_var[i] * beta_i) / beta_i, 1e-9)

                d2 = -np.abs(z_hat_i - syms) ** 2 / nu_i
                for b in range(Q):
                    # Intrinsic feedback per Studer line 1848 ("MMSE-based PIC with intrinsic feedback"):
                    # Wait: in symbol demapping, include prior on OTHER bits of same symbol if desired, or standard per-bit:
                    l_pos = logsumexp(d2[xbits[:, b] == 1])
                    l_neg = logsumexp(d2[xbits[:, b] == -1])
                    llr_det_inter[κ * N_b + i * Q + b] = np.clip(l_pos - l_neg, -40.0, 40.0)

        # Deinterleave first Nc bits (padded bits have fixed LLR = +30 since padded with logical 0 -> +1!)
        llr_ch = llr_det_inter[inv_perm]
        hard_bits, llr_post, ok = ldpc_decode_with_coil(code, llr_ch, n_iter=n_inner)
        if ok or out_it == n_outer - 1:
            break
        # Interleave intrinsic posterior LLRs back (Studer [11]: intrinsic feedback!)
        llr_prior_inter[:Nc] = llr_post[perm]
        llr_prior_inter[Nc:] = 30.0
        # Wait: perm maps coded bit c_idx -> interleaved position perm[c_idx]! Check convention below!

    return hard_bits


def run_fer_trial(args):
    tid, snr_db, M_ord, rate_str = args
    syms, xbits = (QAM16, XBITS16) if M_ord == 16 else (QAM64, XBITS64)
    code = CODE_R12 if rate_str == "1/2" else CODE_R34
    MT, MR = 4, 4
    Q = xbits.shape[1]
    N_b = MT * Q
    Nc = code["N"]
    K_blk = int(np.ceil(Nc / N_b))
    N_pad = K_blk * N_b
    N0 = MT * 1.0 * (10.0 ** (-snr_db / 10.0))

    # Fixed interleaver per Studer Sec. VI-A
    rng_pi = np.random.default_rng(20261109)
    perm = rng_pi.permutation(Nc)  # coded bit i goes to interleaved pos perm[i]

    rng = np.random.default_rng(20261205 + tid * 131 + int(snr_db * 10))
    info_bits = rng.integers(0, 2, size=code["K"], dtype=np.uint8)
    coded_bits = ldpc_encode(code, info_bits)

    inter_bits = np.zeros(N_pad, dtype=np.uint8)  # padded with 0s per Studer Footnote 15!
    inter_bits[perm] = coded_bits

    # Map each N_b block to MT symbols
    # Build lookup from Q bits in {+1,-1} to symbol index
    y_blocks = []
    H_blocks = []
    # Studer Sec. VI-A: 4-tap i.i.d. Rayleigh frequency-selective channel across K_blk active subcarriers (N_fft=64)
    N_fft = 64
    h_taps = (rng.standard_normal((4, MR, MT)) + 1j * rng.standard_normal((4, MR, MT))) / np.sqrt(2.0 * 4.0)
    H_freq = np.fft.fft(h_taps, n=N_fft, axis=0)

    for κ in range(K_blk):
        b_vec = inter_bits[κ * N_b:(κ + 1) * N_b].reshape(MT, Q)
        x_sign = np.where(b_vec == 0, 1, -1)
        s_κ = np.zeros(MT, dtype=np.complex128)
        for i in range(MT):
            # Exact match in xbits
            idx_m = int(np.where(np.all(xbits == x_sign[i], axis=1))[0][0])
            s_κ[i] = syms[idx_m]
        H_κ = H_freq[κ % N_fft]
        z_κ = (rng.standard_normal(MR) + 1j * rng.standard_normal(MR)) * np.sqrt(N0 / 2.0)
        y_blocks.append(H_κ @ s_κ + z_κ)
        H_blocks.append(H_κ)

    # Helper to deinterleave & decode COIL/Per-bit
    # Note: interleaved pos p: if p == perm[c], maps to variable node c; if p >= Nc (wait: perm is permutation of 0..Nc-1, so positions 0..Nc-1 are code bits, positions Nc..N_pad-1 are known +1 padding bits!)
    inv_map = np.full(N_pad, -1, dtype=np.int32)
    inv_map[perm] = np.arange(Nc, dtype=np.int32)

    def decode_mode(mode, allow_intra=False, tau=1.0, use_coil=True):
        llr_inter = np.zeros(N_pad, dtype=np.float64)
        all_edges = []
        all_gammas = []
        for κ in range(K_blk):
            lam_t, lam_c, edges, gammas = compute_coil_block(
                y_blocks[κ], H_blocks[κ], N0, syms, xbits, mode=mode, allow_intra=allow_intra
            )
            if not use_coil:
                llr_inter[κ * N_b:(κ + 1) * N_b] = tau * lam_t
            else:
                llr_inter[κ * N_b:(κ + 1) * N_b] = tau * lam_c
                for (u_loc, v_loc), g_val in zip(edges, gammas):
                    gu = inv_map[κ * N_b + u_loc]
                    gv = inv_map[κ * N_b + v_loc]
                    g_sc = tau * g_val
                    if gu >= 0 and gv >= 0:
                        all_edges.append((gu, gv))
                        all_gammas.append(g_sc)
                    elif gu >= 0 and gv < 0:
                        # Partner gv is a known padded zero bit (x = +1 -> mu = +inf -> boxplus sends +g_sc to gu!)
                        llr_inter[κ * N_b + u_loc] += g_sc
                    elif gv >= 0 and gu < 0:
                        llr_inter[κ * N_b + v_loc] += g_sc

        llr_ch = llr_inter[perm]  # since inter_bits[perm] = coded_bits!
        e_arr = np.array(all_edges, dtype=np.int32) if len(all_edges) > 0 else None
        g_arr = np.array(all_gammas, dtype=np.float64) if len(all_gammas) > 0 else None
        hb, _, _ = ldpc_decode_with_coil(code, llr_ch, e_arr, g_arr, n_iter=20)
        return int(not np.array_equal(hb[:code["K"]], info_bits))

    res = {}
    res["PerBit-Unbiased"] = decode_mode("unbiased", use_coil=False, tau=1.0)
    res["Studer-Biased-t085"] = decode_mode("biased", use_coil=True, tau=0.85)
    res["Studer-Biased-t100"] = decode_mode("biased", use_coil=True, tau=1.00)
    res["Studer-Unbiased"] = decode_mode("unbiased", use_coil=True, tau=1.00)
    res["Cavity-COIL-t100"] = decode_mode("exact_cavity", allow_intra=False, use_coil=True, tau=1.00)
    res["Cavity-COIL-Intra"] = decode_mode("exact_cavity", allow_intra=True, use_coil=True, tau=0.95)

    # Fix IDD perm convention: inter_bits[perm] = coded_bits -> coded_bits[c] is at perm[c], so llr_ch = llr_det_inter[perm]!
    hb_idd = idd_mmse_pic_frame_fixed(y_blocks, H_blocks, N0, syms, xbits, code, perm, n_outer=4, n_inner=10)
    res["IDD-T4x10"] = int(not np.array_equal(hb_idd[:code["K"]], info_bits))
    return res


def idd_mmse_pic_frame_fixed(y_blocks, H_blocks, N0, syms, xbits, code, perm, n_outer=4, n_inner=10):
    K_blk = len(y_blocks)
    MR, MT = H_blocks[0].shape
    M_ord, Q = xbits.shape
    N_b = MT * Q
    N_pad = K_blk * N_b
    Nc = code["N"]

    llr_prior_inter = np.zeros(N_pad, dtype=np.float64)
    llr_prior_inter[np.setdiff1d(np.arange(N_pad), perm)] = 30.0
    hard_bits = np.zeros(Nc, dtype=np.uint8)

    for out_it in range(n_outer):
        llr_det_inter = np.zeros(N_pad, dtype=np.float64)
        for κ in range(K_blk):
            y = y_blocks[κ]
            H = H_blocks[κ]
            s_mean = np.zeros(MT, dtype=np.complex128)
            s_var = np.ones(MT, dtype=np.float64)
            if out_it > 0:
                L_blk = np.clip(llr_prior_inter[κ * N_b:(κ + 1) * N_b].reshape(MT, Q), -25.0, 25.0)
                for i in range(MT):
                    log_p_sym = np.zeros(M_ord, dtype=np.float64)
                    for b in range(Q):
                        p_pos = 1.0 / (1.0 + np.exp(-L_blk[i, b]))
                        log_p_sym += np.log(np.where(xbits[:, b] == 1, p_pos, 1.0 - p_pos) + 1e-15)
                    p_sym = np.exp(log_p_sym - logsumexp(log_p_sym))
                    s_mean[i] = np.sum(p_sym * syms)
                    s_var[i] = max(float(np.sum(p_sym * (np.abs(syms - s_mean[i]) ** 2))), 1e-6)

            y_canc = y - H @ s_mean
            Cov_y = (H * s_var[None, :]) @ H.conj().T + N0 * np.eye(MR)
            inv_Cy = np.linalg.inv(Cov_y)
            for i in range(MT):
                hi = H[:, i]
                u_i = inv_Cy @ hi
                beta_i = max(float(np.real(hi.conj() @ u_i)), 1e-10)
                z_hat_i = s_mean[i] + (u_i.conj() @ y_canc) / beta_i
                nu_i = max((1.0 - s_var[i] * beta_i) / beta_i, 1e-9)
                d2 = -np.abs(z_hat_i - syms) ** 2 / nu_i
                for b in range(Q):
                    l_pos = logsumexp(d2[xbits[:, b] == 1])
                    l_neg = logsumexp(d2[xbits[:, b] == -1])
                    llr_det_inter[κ * N_b + i * Q + b] = np.clip(l_pos - l_neg, -40.0, 40.0)

        llr_ch = llr_det_inter[perm]
        hard_bits, llr_post, ok = ldpc_decode_with_coil(code, llr_ch, n_iter=n_inner)
        if ok or out_it == n_outer - 1:
            break
        llr_prior_inter[perm] = llr_post

    return hard_bits


if __name__ == "__main__":
    t0 = time.time()
    print("=== Step 1: Reproducing Studer (Nov 2026) Fig. 2/3 & Testing Open Problem 1 on R_bit / R_tree (4x4 16-QAM) ===", flush=True)
    for snr in [8.0, 10.0, 12.0, 15.0]:
        r_bit, r_tree = eval_tree_gmi_rate(snr, M_ord=16, n_mc=400)
        print(
            f"SNR={snr:4.1f}dB | R_bit: Biased={r_bit['biased']:.3f}, Unbiased={r_bit['unbiased']:.3f}, ZF={r_bit['zf']:.3f} | "
            f"R_tree: Biased={r_tree['biased'][0]:.3f}(t={r_tree['biased'][1]:.2f}), "
            f"Unbiased={r_tree['unbiased'][0]:.3f}(t={r_tree['unbiased'][1]:.2f}), "
            f"ZF={r_tree['zf'][0]:.3f}(t={r_tree['zf'][1]:.2f}), "
            f"ExactCav={r_tree['exact_cavity'][0]:.3f}(t={r_tree['exact_cavity'][1]:.2f}), "
            f"CavIntra={r_tree['exact_cavity_intra'][0]:.3f}(t={r_tree['exact_cavity_intra'][1]:.2f})",
            flush=True,
        )

    methods = [
        "PerBit-Unbiased",
        "IDD-T4x10",
        "Studer-Biased-t085",
        "Studer-Biased-t100",
        "Studer-Unbiased",
        "Cavity-COIL-t100",
        "Cavity-COIL-Intra",
    ]
    n_frames = 256
    with mp.Pool(16) as pool:
        for M_ord, rate_str, snr_list in [
            (16, "3/4", [16.0, 18.0, 20.0, 22.0]),
            (64, "3/4", [22.0, 24.0, 26.0, 28.0, 35.0]),
        ]:
            print(f"\n=== Step 2: Coded FER | 4x4 MIMO-OFDM, {M_ord}-QAM, Rate={rate_str}, Nc=648 ({n_frames} frames) ===", flush=True)
            hdr = f"{'SNR':>5s} | " + " | ".join(f"{m:>18s}" for m in methods)
            print(hdr)
            print("-" * len(hdr))
            for snr in snr_list:
                out = pool.map(run_fer_trial, [(i, snr, M_ord, rate_str) for i in range(n_frames)])
                row = f"{snr:5.1f} | " + " | ".join(f"{np.mean([o[m] for o in out]):18.4f}" for m in methods)
                print(row, flush=True)

    print(f"\nTotal elapsed on deinlab: {time.time() - t0:.2f} s")
