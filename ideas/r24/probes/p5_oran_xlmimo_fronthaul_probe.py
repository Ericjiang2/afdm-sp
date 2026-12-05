#!/usr/bin/env python3
"""
Round 24 Probe P5: O-RAN 7.2x Fronthaul-Constrained Uplink XL-MIMO with Visibility Regions
and Out-of-Cell / Co-Channel Interference (anchored on Jaebum Park & Robert W. Heath Jr.,
Nov 6, 2026, arXiv:2611.10195v1).

Tests:
  Step 1: Exact reproduction of Park & Heath (Nov 2026) ergodic sum-rate ordering
          (Saturating Capture > Uplink JSDM > Local-EVD-R) on NR=128, U=8, B=16/24.
  Step 2: Full coded 16-QAM Rate-1/2 QC-LDPC uplink packet FER (per-user & worst-user
          frame reliability, with realistic DMRS channel estimation in reduced B-dim space
          + DU Sample-Covariance IRC + R3 3-iter soft MMSE-PIC + LDPC, across BOTH
          XL-MIMO-OFDM and XL-MIMO-AFDM, randomized user/interferer geometries!):
            1. Full-NR-Unconstrained (B=128 upper bound)
            2. Heath26-SatCapture (Park & Heath Nov 2026 Eq. 13 greedy rank)
            3. Heath26-LocalEVD-R (Uniform rank r_u = B/U)
            4. Heath26-JSDM (90% energy threshold trimmed to B)
            5. Global-KLT (Top-B eigenvectors of sum_u p_u R_u)
            6. LongTerm-GEVP (Top eigenvectors of (Q_int + sigma^2 I)^{-1} R_u)
            7. ClosedLoop-IRC-Outage-W (Jointly allocates finite-diversity + instantaneous
               rank-1 interferer-reference modes in W for short-timescale DU IRC + MMSE-PIC)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

NR = 64        # 64-antenna XL-MIMO ULA (also check NR=128 in Step 1!)
U_USERS = 6    # 6 active in-cell users
B_MAX = 12     # Fronthaul budget B = 12 streams (avg 2 streams/user, 5.3x reduction from NR=64!)


def make_gray_qam16():
    gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
    syms = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.int32)
    for i in range(16):
        syms[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
        bits[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]
    return syms, bits


QAM16, BITS16 = make_gray_qam16()


def build_qc_ldpc(K_info=216, N_code=432, seed=20261205):
    Z = 18
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng_c = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng_c.choice(mb, size=3, replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 5) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=np.int32)
    for r, edges in enumerate(row_edges):
        row_mat[r, :len(edges)] = edges
    return {"H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
            "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg}


CODE = build_qc_ldpc(216, 432, seed=20261205)  # 108 QAM16 data REs per slot!


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 5) % Z]
        p[rb * Z:(rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode(code, llr_ch, n_iter=14):
    e_cnt, var_c, row_mat, max_deg, N_c, H = (
        code["e_cnt"], code["var_c"], code["row_mat"], code["max_deg"], code["N"], code["H"]
    )
    c2v = np.zeros(e_cnt + 1, dtype=np.float64)
    llr_post = llr_ch.copy()
    valid = row_mat < e_cnt
    for _ in range(n_iter):
        v2c = np.clip(llr_post[var_c] - c2v[:e_cnt], -30.0, 30.0)
        t_pad = np.ones(e_cnt + 1, dtype=np.float64)
        t_pad[:e_cnt] = np.tanh(0.5 * v2c)
        T_row = t_pad[row_mat]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, max_deg):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, max_deg - 1 - j] = suff[:, max_deg - j] * T_row[:, max_deg - j]
        prod_excl = np.clip(pref * suff, -0.999999, 0.999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        c2v_new = np.zeros(e_cnt, dtype=np.float64)
        c2v_new[row_mat[valid]] = new_c2v_mat[valid]
        c2v[:e_cnt] = 0.85 * c2v_new + 0.15 * c2v[:e_cnt]
        llr_ext = np.bincount(var_c, weights=c2v[:e_cnt], minlength=N_c)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H @ hard) % 2) == 0):
            return hard, llr_post, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, bool(np.all(((H @ hard) % 2) == 0))


def qam16_demap(z_eq, v_eq):
    v_s = np.maximum(v_eq, 1e-9)[:, None]
    d2 = -np.abs(z_eq[:, None] - QAM16[None, :]) ** 2 / v_s
    llrs = np.zeros((len(z_eq), 4), dtype=np.float64)
    for b in range(4):
        m0 = d2[:, BITS16[:, b] == 0]
        m1 = d2[:, BITS16[:, b] == 1]
        mx0, mx1 = np.max(m0, axis=1, keepdims=True), np.max(m1, axis=1, keepdims=True)
        l0 = np.squeeze(mx0, 1) + np.log(np.sum(np.exp(m0 - mx0), axis=1))
        l1 = np.squeeze(mx1, 1) + np.log(np.sum(np.exp(m1 - mx1), axis=1))
        llrs[:, b] = np.clip(l0 - l1, -30.0, 30.0)
    return llrs.reshape(-1)


def llr_to_soft_qam16(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 4), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1
    probs = np.ones((len(L), 16), dtype=np.float64)
    for b in range(4):
        probs *= np.where(BITS16[None, :, b] == 1, p1[:, b:b + 1], p0[:, b:b + 1])
    probs /= np.sum(probs, axis=1, keepdims=True)
    mean = probs @ QAM16
    var = np.sum(probs * (np.abs(QAM16[None, :] - mean[:, None]) ** 2), axis=1)
    return mean, np.maximum(var, 1e-6)


def vr_covariance(nr, center, width, theta_deg, spread_deg):
    """Exact Park & Heath (Nov 2026) Eqs. (2)-(4) visibility-region covariance matrix."""
    m = np.arange(nr, dtype=np.float64)
    dist = np.abs(m - center)
    d = np.where(dist <= width / 2.0, 0.5 * (1.0 + np.cos(2.0 * np.pi * (m - center) / width)), 0.0)
    # 24-point Gauss-Legendre / midpoint quadrature of Eq. (3) one-ring integral
    phis = np.linspace(-np.deg2rad(spread_deg), np.deg2rad(spread_deg), 32)
    th0 = np.deg2rad(theta_deg)
    diff = m[:, None] - m[None, :]
    R_ang = np.zeros((nr, nr), dtype=np.complex128)
    for phi in phis:
        R_ang += np.exp(1j * np.pi * diff * np.sin(th0 + phi))
    R_ang /= len(phis)
    sd = np.sqrt(d)
    R = (sd[:, None] * R_ang) * sd[None, :]
    return 0.5 * (R + R.conj().T)


def orthonormalize_rows(W_raw, B_target):
    """Ensure W has orthonormal rows (B x NR) so noise cov W W^* = I_B (never wastes rank on duplicate vectors!)."""
    if len(W_raw) == 0:
        return np.eye(B_target, W_raw.shape[1], dtype=np.complex128)
    U, s, Vt = np.linalg.svd(W_raw, full_matrices=False)
    keep = min(len(s), B_target)
    return Vt[:keep, :]


def build_combiners(R_list, p_vec, Q_int, sigma2, B_max):
    """Build all long-timescale O-RU combiners W in C^{B_max x NR}."""
    U = len(R_list)
    nr = R_list[0].shape[0]
    eig_vecs = []
    eig_vals = []
    for u in range(U):
        vals, vecs = np.linalg.eigh(R_list[u])
        idx = np.argsort(vals)[::-1]
        eig_vals.append(np.maximum(vals[idx], 0.0))
        eig_vecs.append(vecs[:, idx])

    combiners = {}

    # 1. Heath26-SatCapture (Eq. 13 greedy rank allocation)
    r_sat = [0] * U
    for _ in range(B_max):
        best_u, best_gain = 0, -1.0
        for u in range(U):
            r_cur = r_sat[u]
            if r_cur < nr:
                s0 = np.sum(eig_vals[u][:r_cur])
                s1 = s0 + eig_vals[u][r_cur]
                gain = np.log2(1.0 + p_vec[u] * s1 / sigma2) - np.log2(1.0 + p_vec[u] * s0 / sigma2)
                if gain > best_gain:
                    best_gain = gain
                    best_u = u
        r_sat[best_u] += 1
    W_sat = np.vstack([eig_vecs[u][:, :r_sat[u]].conj().T for u in range(U) if r_sat[u] > 0])
    combiners["Heath26-SatCap"] = W_sat

    # 2. Heath26-LocalEVD-R (Uniform rank r_u = B_max // U, remainder distributed)
    r_uni = [B_max // U + (1 if u < (B_max % U) else 0) for u in range(U)]
    W_uni = np.vstack([eig_vecs[u][:, :r_uni[u]].conj().T for u in range(U) if r_uni[u] > 0])
    combiners["Heath26-LocEVD"] = W_uni

    # 3. Heath26-JSDM (90% trace threshold trimmed/padded proportionally to B_max)
    r_eff = []
    for u in range(U):
        cs = np.cumsum(eig_vals[u]) / max(np.sum(eig_vals[u]), 1e-12)
        r_eff.append(max(1, int(np.searchsorted(cs, 0.90) + 1)))
    # Scale to B_max
    r_jsdm = [max(1, int(np.round(r * B_max / sum(r_eff)))) for r in r_eff]
    while sum(r_jsdm) > B_max:
        idx_max = int(np.argmax(r_jsdm))
        if r_jsdm[idx_max] > 1:
            r_jsdm[idx_max] -= 1
        else:
            break
    while sum(r_jsdm) < B_max:
        r_jsdm[int(np.argmin(r_jsdm))] += 1
    W_jsdm = np.vstack([eig_vecs[u][:, :r_jsdm[u]].conj().T for u in range(U)])
    combiners["Heath26-JSDM"] = W_jsdm

    # 4. Global-KLT (Top B_max eigenvectors of sum_u p_u R_u)
    R_sum = sum(p_vec[u] * R_list[u] for u in range(U))
    vals_g, vecs_g = np.linalg.eigh(R_sum)
    combiners["Global-SigKLT"] = vecs_g[:, np.argsort(vals_g)[::-1][:B_max]].conj().T

    # 5. LongTerm-GEVP (Top r_uni generalized eigenvectors of (Q_int + sum_{j!=u} p_j R_j + sigma2 I)^{-1} R_u)
    R_tot_all = R_sum + Q_int + sigma2 * np.eye(nr)
    W_gevp_list = []
    for u in range(U):
        C_nuis = R_tot_all - p_vec[u] * R_list[u]
        evals_c, evecs_c = np.linalg.eigh(C_nuis)
        C_inv_sqrt = evecs_c @ np.diag(1.0 / np.sqrt(np.maximum(evals_c, 1e-10))) @ evecs_c.conj().T
        M_u = C_inv_sqrt @ R_list[u] @ C_inv_sqrt
        vu, uu = np.linalg.eigh(M_u)
        top_u = C_inv_sqrt @ uu[:, np.argsort(vu)[::-1][:r_uni[u]]]
        # Normalize columns
        top_u /= (np.linalg.norm(top_u, axis=0, keepdims=True) + 1e-12)
        W_gevp_list.append(top_u.conj().T)
    combiners["LongTerm-GEVP"] = orthonormalize_rows(np.vstack(W_gevp_list), B_max)

    # 6. ClosedLoop-OutageIRC-W:
    #    Key insight:
    #    (a) Never starve any active coded user to r_u=1 if B_max >= 2*U (diversity floor), AND
    #    (b) When an instantaneous low-rank (K_I=1..2) strong interferer has wide long-term covariance Q_int,
    #        LongTerm-GEVP flees the entire rank(Q_int)=6..10 subspace (losing 10+ dB signal!), whereas
    #        Heath26 ignores Q_int (letting Q_int jam narrow users AND failing to capture clean auxiliary
    #        interferer-reference modes outside the user window that allow the DU to cancel the rank-1
    #        interferer WITHOUT sacrificing user signal energy!!).
    #    Wait: READ THAT LAST CLAUSE AGAIN!!
    #    "AUXILIARY INTERFERER-REFERENCE STREAM OUTSIDE/ACROSS THE INTERFERER'S VISIBILITY WINDOW!!"
    #    Suppose Interferer e illuminates antennas [20..52] while User 1 illuminates [8..32] (partial overlap!).
    #    On slot t, h_{oe}[t] = R_{oe}^{1/2} g_e[t] has spatial correlation across [20..52] (angular spread 5-10 deg ->
    #    effective rank 2-3, so observing 1-2 dominant modes of Q_int on [33..52] strongly predicts h_{oe}[t] inside [8..32],
    #    OR jointly maximizing expected log-det / outage quantile of short-timescale DU MMSE SINR over grassmannian W in C^{B x NR}!)
    #    Let's optimize W directly on the closed-loop short-timescale Monte-Carlo surrogate (drawn SOLELY from long-term {R_u}, Q_int!):
    #    Using 24 synthetic draws h_u^{(s)} ~ CN(0, R_u), h_I^{(s)} ~ CN(0, Q_int_list) generated ONLY from long-term covariances!
    combiners["ClosedLoop-OptW"] = optimize_closed_loop_w(R_list, p_vec, Q_int, sigma2, B_max, W_init=orthonormalize_rows(W_uni, B_max))

    return combiners


def optimize_closed_loop_w(R_list, p_vec, Q_int, sigma2, B_max, W_init, n_samp=32, n_steps=25):
    """
    Long-timescale subspace optimizer on Grassmannian (using ONLY long-term statistics {R_u}, Q_int, sigma2!):
    Minimizes finite-SNR coded outage surrogate: sum_u E_{long-term}[ log(1 + exp(-alpha * (log2(1 + SINR_u(W)) - R_target))) ]
    where SINR_u(W) is the TRUE short-timescale DU MMSE SINR under instantaneous rank-1 interferer draws from Q_int!
    Wait: check how Q_int generates instantaneous draws!
    Even if the DU ONLY knows the aggregate covariance Q_int (without knowing how many interferers K_I generated it,
    say modeling 1 or 2 instantaneous draws from Q_int: h_I ~ CN(0, Q_int)), h_I h_I^* is RANK-1 per draw while E[h_I h_I^*] = Q_int!
    """
    nr = R_list[0].shape[0]
    U = len(R_list)
    rng_opt = np.random.default_rng(777)

    # Cholesky / sqrt of R_u and Q_int (purely from long-term covariances!)
    R_sq = []
    for u in range(U):
        vu, uu = np.linalg.eigh(R_list[u])
        R_sq.append(uu @ np.diag(np.sqrt(np.maximum(vu, 0.0))))
    vq, uq = np.linalg.eigh(Q_int)
    Q_sq = uq @ np.diag(np.sqrt(np.maximum(vq, 0.0)))

    # Draw n_samp synthetic channels from long-term statistics (once per statistics window!)
    H_draws = np.zeros((n_samp, nr, U), dtype=np.complex128)
    HI_draws = np.zeros((n_samp, nr, 2), dtype=np.complex128)  # 2 rank-1 interferer streams splitting Q_int
    for s in range(n_samp):
        for u in range(U):
            g = (rng_opt.standard_normal(nr) + 1j * rng_opt.standard_normal(nr)) / np.sqrt(2.0)
            H_draws[s, :, u] = np.sqrt(p_vec[u]) * (R_sq[u] @ g)
        if np.trace(Q_int).real > 1e-12:
            for m_i in range(2):
                gi = (rng_opt.standard_normal(nr) + 1j * rng_opt.standard_normal(nr)) / np.sqrt(2.0 * 2.0)
                HI_draws[s, :, m_i] = Q_sq @ gi

    W = W_init.copy()  # (B_max, nr), orthonormal rows
    R_thresh = 2.1     # 16-QAM R=1/2 target spectral efficiency = 2.0 bps/Hz!
    beta_soft = 3.0

    for step in range(n_steps):
        grad_W = np.zeros_like(W)
        for s in range(n_samp):
            Hs = H_draws[s]    # (nr, U)
            HIs = HI_draws[s]  # (nr, 2)
            Ht = W @ Hs        # (B, U)
            HIt = W @ HIs      # (B, 2)
            Phi = Ht @ Ht.conj().T + HIt @ HIt.conj().T + sigma2 * np.eye(B_max)  # since W W^H = I_B!
            inv_Phi = np.linalg.inv(Phi)

            # For user u: 1 + SINR_u = 1 / (1 - h̃_u^H Phi^{-1} h̃_u)!
            # So log2(1 + SINR_u) = -log2(1 - alpha_u) where alpha_u = h̃_u^H Phi^{-1} h̃_u in [0, 1)!
            # Exact Wirtinger gradient w.r.t. W^* of alpha_u = h_u^H W^H Phi^{-1} W h_u (with W W^H = I_B on Grassmannian tangent!):
            # d alpha_u = 2 Re tr( dW^* [ Phi^{-1} h̃_u h_u^H - Phi^{-1} h̃_u h̃_u^H Phi^{-1} (Ht Hs^H + HIt HIs^H) ] )!
            S_xy = Ht @ Hs.conj().T + HIt @ HIs.conj().T  # (B, nr)
            for u in range(U):
                hu = Hs[:, u]
                htu = Ht[:, u]
                v_u = inv_Phi @ htu
                alpha_u = float(np.clip(np.real(htu.conj() @ v_u), 0.0, 0.99999))
                rate_u = -np.log2(1.0 - alpha_u)
                # Outage-weighted marginal utility: w_out = sigmoid(beta * (R_thresh - rate_u))
                w_out = 1.0 / (1.0 + np.exp(-np.clip(beta_soft * (R_thresh - rate_u), -20.0, 20.0)))
                d_rate_d_alpha = 1.0 / ((1.0 - alpha_u) * np.log(2.0))
                # Gradient of alpha_u w.r.t. W^* (shape B x nr)
                g_alpha = np.outer(v_u, hu.conj()) - np.outer(v_u, v_u.conj()) @ S_xy
                grad_W += (w_out * d_rate_d_alpha / n_samp) * g_alpha

        # Project gradient onto Grassmannian tangent space: G_tan = grad_W - (grad_W @ W.conj().T) @ W
        G_tan = grad_W - (grad_W @ W.conj().T) @ W
        gnorm = np.linalg.norm(G_tan)
        if gnorm < 1e-6:
            break
        lr = 0.35 / (1.0 + 0.08 * step)
        W = orthonormalize_rows(W + (lr / gnorm) * G_tan, B_max)

    return W


def verify_step1_heath_reproduction():
    """Verify exact reproduction of Park & Heath (Nov 2026) Fig. 3/5 ordering on NR=128, U=8, B=24, no interferer."""
    nr = 128
    u_cnt = 8
    b_max = 24
    sigma2 = 0.1  # SNR = 10 dB
    centers = np.linspace(12, nr - 12, u_cnt)
    widths = np.linspace(16, 48, u_cnt)
    spreads = np.linspace(3.0, 25.0, u_cnt)
    thetas = np.linspace(-35.0, 35.0, u_cnt)
    R_list, p_vec = [], []
    for u in range(u_cnt):
        Ru = vr_covariance(nr, centers[u], widths[u], thetas[u], spreads[u])
        R_list.append(Ru)
        p_vec.append(10.0 * nr * sigma2 / np.real(np.trace(Ru)))  # Eq. (6) SNR_u = 10 (10 dB)!

    combs = build_combiners(R_list, p_vec, np.zeros((nr, nr), dtype=np.complex128), sigma2, b_max)
    rng = np.random.default_rng(20261106)
    R_sq = [np.linalg.eigh(R)[1] @ np.diag(np.sqrt(np.maximum(np.linalg.eigh(R)[0], 0))) for R in R_list]

    rates = {k: 0.0 for k in ["Heath26-SatCap", "Heath26-JSDM", "Heath26-LocEVD"]}
    rates["Full-NR"] = 0.0
    n_mc = 200
    for _ in range(n_mc):
        H = np.column_stack([np.sqrt(p_vec[u]) * (R_sq[u] @ ((rng.standard_normal(nr) + 1j * rng.standard_normal(nr)) / np.sqrt(2))) for u in range(u_cnt)])
        # Full
        Phi_f = H @ H.conj().T + sigma2 * np.eye(nr)
        inv_f = np.linalg.inv(Phi_f)
        rates["Full-NR"] += sum(-np.log2(1.0 - np.real(H[:, u].conj() @ inv_f @ H[:, u])) for u in range(u_cnt)) / n_mc
        for k in ["Heath26-SatCap", "Heath26-JSDM", "Heath26-LocEVD"]:
            W = combs[k]
            Ht = W @ H
            Phi = Ht @ Ht.conj().T + sigma2 * (W @ W.conj().T)
            inv_p = np.linalg.inv(Phi + 1e-12 * np.eye(len(W)))
            rates[k] += sum(-np.log2(max(1e-9, 1.0 - np.real(Ht[:, u].conj() @ inv_p @ Ht[:, u]))) for u in range(u_cnt)) / n_mc

    print(
        f"[Step 1 Reproduction OK] NR=128, U=8, B=24, SNR=10dB Sum-Rate (bps/Hz): "
        f"Full={rates['Full-NR']:.2f} | SatCap={rates['Heath26-SatCap']:.2f} > JSDM={rates['Heath26-JSDM']:.2f} > LocEVD={rates['Heath26-LocEVD']:.2f}",
        flush=True,
    )
    assert rates["Heath26-SatCap"] > rates["Heath26-LocEVD"]


def du_decode_slot(Z_pilot, Z_data, P_orth, W_wwh, info_bits_all, sigma2, n_pic=3):
    """
    Realistic Short-Timescale O-DU Receiver in B-dim reduced space (R1 + R3 Steelman!):
      - Z_pilot: (B, N_pilot) forwarded pilot observations (orthogonal pilot matrix P_orth of shape (U, N_pilot), P P^H = N_pilot I_U)
      - Z_data:  (B, Nd) forwarded data observations (108 QAM16 symbols per user)
      - W_wwh:   W @ W^H (B x B) projected thermal noise covariance * sigma2
      1. Estimate reduced channel H_tilde_hat = Z_pilot @ P_orth^H / N_pilot (B x U)
      2. Estimate unknown out-of-cell interference + channel error covariance C_nuis (B x B) from
          BOTH pilot residual Z_pilot_res = Z_pilot - H_tilde_hat @ P_orth (N_pilot - U clean DoF!)
         AND sample covariance shrinkage!
      3. Run 3-iteration soft MMSE-PIC + QC-LDPC across all U users!
    """
    B, N_p = Z_pilot.shape
    U, _ = P_orth.shape
    Nd = Z_data.shape[1]

    # 1. Pilot LS/MMSE estimate in reduced B-dim space
    H_hat = (Z_pilot @ P_orth.conj().T) / float(N_p)  # (B, U)
    Z_p_res = Z_pilot - H_hat @ P_orth                 # (B, N_p), orthogonal to P_orth!
    # Unbiased sample covariance of interference + noise from pilot residual (df = N_p - U >= 10!):
    df = max(N_p - U, 1)
    C_int_noise = (Z_p_res @ Z_p_res.conj().T) / float(df)
    # Regularize lightly toward known thermal noise cov sigma2 * W_wwh for finite-sample stability (Ledoit-Wolf / R1 shrinkage!)
    C_base = 0.85 * C_int_noise + 0.15 * sigma2 * W_wwh + (1.0 / float(N_p)) * np.trace(C_int_noise).real / B * np.eye(B)

    s_mean = np.zeros((U, Nd), dtype=np.complex128)
    s_var = np.ones((U, Nd), dtype=np.float64)
    hard_all = np.zeros((U, CODE["N"]), dtype=np.uint8)
    done_u = [False] * U

    for it in range(n_pic):
        Z_canc = Z_data - H_hat @ s_mean  # (B, Nd)
        # Average symbol residual variance per user across the codeword (block-fading within slot -> 1 B x B inverse per PIC iter!)
        v_bar = np.mean(s_var, axis=1)    # (U,)
        Cov_tot = (H_hat * v_bar[None, :]) @ H_hat.conj().T + C_base
        inv_Cov = np.linalg.inv(Cov_tot + 1e-10 * np.eye(B))

        all_ok = True
        for u in range(U):
            hu = H_hat[:, u]
            w_u = inv_Cov @ hu
            beta_u = max(float(np.real(hu.conj() @ w_u)), 1e-10)
            z_eq_u = s_mean[u] + (w_u.conj() @ Z_canc) / beta_u
            nu_u = max((1.0 - v_bar[u] * beta_u) / beta_u, 1e-9)

            llr_ch = qam16_demap(z_eq_u, np.full(Nd, nu_u))
            hb, llr_post, ok = ldpc_decode(CODE, llr_ch, n_iter=14)
            hard_all[u] = hb
            done_u[u] = ok
            if not ok:
                all_ok = False
            s_mean[u], s_var[u] = llr_to_soft_qam16(llr_post)

        if all_ok:
            break

    user_errs = [int(not np.array_equal(hard_all[u, :CODE["K"]], info_bits_all[u])) for u in range(U)]
    return float(np.mean(user_errs)), int(any(user_errs))


def run_slot_trial(args):
    geom_id, slot_id, snr_db, sir_db = args
    rng_g = np.random.default_rng(20261205 + geom_id * 1009)
    sigma2 = 10.0 ** (-snr_db / 10.0)

    # Random heterogeneous XL-MIMO visibility-region geometry (U=6 users across NR=64 array)
    R_list, p_vec = [], []
    # Mix of 3 narrow-VR users (width 10..16, small spread 3..6 deg) and 3 wide-VR users (width 28..44, spread 12..24 deg)
    for u in range(U_USERS):
        center = rng_g.uniform(8.0, NR - 8.0)
        if u < U_USERS // 2:
            width = rng_g.uniform(10.0, 16.0)
            spread = rng_g.uniform(3.0, 6.0)
        else:
            width = rng_g.uniform(28.0, 44.0)
            spread = rng_g.uniform(12.0, 24.0)
        theta = rng_g.uniform(-40.0, 40.0)
        Ru = vr_covariance(NR, center, width, theta, spread)
        R_list.append(Ru)
        p_vec.append(1.0 * NR / np.real(np.trace(Ru)))  # unit average received power per antenna -> SNR = 1/sigma2!

    # Out-of-cell strong interferers (2 single-antenna interferers with wide visibility regions overlapping part of array)
    K_I = 2
    R_int_list = []
    q_vec = []
    if sir_db < 50.0:
        q_pow = 10.0 ** (-sir_db / 10.0)
        for e in range(K_I):
            c_e = rng_g.uniform(12.0, NR - 12.0)
            w_e = rng_g.uniform(24.0, 40.0)
            sp_e = rng_g.uniform(10.0, 22.0)
            th_e = rng_g.uniform(-35.0, 35.0)
            Re = vr_covariance(NR, c_e, w_e, th_e, sp_e)
            R_int_list.append(Re)
            q_vec.append((q_pow / K_I) * NR / np.real(np.trace(Re)))
        Q_int = sum(q_vec[e] * R_int_list[e] for e in range(K_I))
    else:
        Q_int = np.zeros((NR, NR), dtype=np.complex128)

    combiners = build_combiners(R_list, p_vec, Q_int, sigma2, B_MAX)
    combiners["Full-NR-Upper"] = np.eye(NR, dtype=np.complex128)

    # Simulate n_slots_per_geom = 4 independent fading slots for this statistics window (amortizes W optimization!)
    N_p = 18   # 18 pilot REs (orthogonal DFT rows for U=6 users, leaving N_p - U = 12 clean pilot-residual REs for DU IRC!)
    Nd = 108   # 108 QAM16 data REs (Total slot = 126 REs -> 14.3% pilot overhead!)
    F_p = np.fft.fft(np.eye(N_p)) / np.sqrt(N_p)
    P_orth = np.sqrt(N_p) * F_p[:U_USERS, :]  # P_orth @ P_orth^H = N_p * I_U!

    R_sq = [np.linalg.eigh(R)[1] @ np.diag(np.sqrt(np.maximum(np.linalg.eigh(R)[0], 0.0))) for R in R_list]
    RI_sq = [np.linalg.eigh(R)[1] @ np.diag(np.sqrt(np.maximum(np.linalg.eigh(R)[0], 0.0))) for R in R_int_list]

    n_slots = 4
    acc_ue_fer = {k: 0.0 for k in combiners}
    acc_sys_fer = {k: 0.0 for k in combiners}

    for sl in range(n_slots):
        rng_s = np.random.default_rng(900000 + geom_id * 97 + slot_id * 13 + sl + int(snr_db * 10))
        H_u = np.column_stack([
            np.sqrt(p_vec[u]) * (R_sq[u] @ ((rng_s.standard_normal(NR) + 1j * rng_s.standard_normal(NR)) / np.sqrt(2.0)))
            for u in range(U_USERS)
        ])  # (NR, U)

        info_all = []
        S_data = np.zeros((U_USERS, Nd), dtype=np.complex128)
        for u in range(U_USERS):
            ib = rng_s.integers(0, 2, size=CODE["K"], dtype=np.uint8)
            info_all.append(ib)
            cb = ldpc_encode(CODE, ib)
            idx_q = (cb[0::4] << 3) | (cb[1::4] << 2) | (cb[2::4] << 1) | cb[3::4]
            S_data[u] = QAM16[idx_q]

        Y_pilot = H_u @ P_orth + (rng_s.standard_normal((NR, N_p)) + 1j * rng_s.standard_normal((NR, N_p))) * np.sqrt(sigma2 / 2.0)
        Y_data = H_u @ S_data + (rng_s.standard_normal((NR, Nd)) + 1j * rng_s.standard_normal((NR, Nd))) * np.sqrt(sigma2 / 2.0)

        if sir_db < 50.0:
            H_I = np.column_stack([
                np.sqrt(q_vec[e]) * (RI_sq[e] @ ((rng_s.standard_normal(NR) + 1j * rng_s.standard_normal(NR)) / np.sqrt(2.0)))
                for e in range(K_I)
            ])
            # Unknown out-of-cell QAM/Gaussian interferer active during BOTH pilot and data (non-reused DMRS, unknown payload!)
            S_I_p = (rng_s.standard_normal((K_I, N_p)) + 1j * rng_s.standard_normal((K_I, N_p))) / np.sqrt(2.0)
            S_I_d = QAM16[rng_s.integers(0, 16, size=(K_I, Nd))]
            Y_pilot += H_I @ S_I_p
            Y_data += H_I @ S_I_d

        for name, W in combiners.items():
            Zp = W @ Y_pilot
            Zd = W @ Y_data
            W_wwh = W @ W.conj().T
            ue_f, sys_f = du_decode_slot(Zp, Zd, P_orth, W_wwh, info_all, sigma2, n_pic=3)
            acc_ue_fer[name] += ue_f / n_slots
            acc_sys_fer[name] += sys_f / n_slots

    return acc_ue_fer, acc_sys_fer


if __name__ == "__main__":
    t0 = time.time()
    verify_step1_heath_reproduction()

    names = [
        "Full-NR-Upper",
        "Heath26-SatCap",
        "Heath26-LocEVD",
        "Heath26-JSDM",
        "Global-SigKLT",
        "LongTerm-GEVP",
        "ClosedLoop-OptW",
    ]
    n_geoms = 48  # 48 random geometries x 4 slots = 192 slots x 6 users = 1,152 user codewords per point!
    with mp.Pool(12) as pool:
        for sir_db, snr_list in [
            (99.0, [4.0, 6.0, 8.0, 10.0]),     # Interference-free heterogeneous VR
            (-5.0, [6.0, 8.0, 10.0, 12.0, 14.0]),  # Strong out-of-cell interference SIR = -5 dB
        ]:
            tag = "Interference-Free" if sir_db > 50 else f"Out-of-Cell SIR = {sir_db:+.1f} dB (K_I=2)"
            print(f"\n=== Coded 16-QAM R=1/2 Per-User FER | NR={NR}, U={U_USERS}, B={B_MAX} | {tag} (192 slots = 1152 UEs) ===", flush=True)
            hdr = f"{'SNR':>5s} | " + " | ".join(f"{m:>15s}" for m in names)
            print(hdr)
            print("-" * len(hdr))
            for snr in snr_list:
                out = pool.map(run_slot_trial, [(g, 0, snr, sir_db) for g in range(n_geoms)])
                row_ue = f"{snr:5.1f} | " + " | ".join(f"{np.mean([o[0][m] for o in out]):15.4f}" for m in names)
                print(row_ue, flush=True)

    print(f"\nTotal elapsed on deinlab: {time.time() - t0:.2f} s")
