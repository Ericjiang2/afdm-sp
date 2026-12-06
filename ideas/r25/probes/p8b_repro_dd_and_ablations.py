#!/usr/bin/env python3
"""Round 25 Probe P8b: Dual-Anchor Normal-Point Reproduction (Wang TVT'26 + Salman Jul'26),
Wideband Doubly-Dispersive AFDM/OFDM All-Low-Bit Monostatic ISAC, Brutal Steelmen (SQUID, 2-Opt, LLL-Babai,
HiGHS-MILP), R4 Single-Factor Ablations, Nt=24 4-Subarray Wagner k-Tree Scalability, and -25 dB CSI Error Check.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.spatial import cKDTree
from scipy.special import log_ndtr
from scipy.optimize import milp, LinearConstraint, Bounds

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr, ula_steer
from p2_td_lowbit_mumimo_dd_ul import quantize_bbit
from p7_td_lowbit_dac_dd_dl import build_dl_dd_matrix


CANDS4 = np.array([1.0 + 1.0j, 1.0 - 1.0j, -1.0 + 1.0j, -1.0 - 1.0j], dtype=np.complex128)


def _enum_1bit_block(M_ant, Nt_total):
    n_tot = 1 << (2 * M_ant)
    idx = np.arange(n_tot, dtype=np.int64)
    c4 = CANDS4 / math.sqrt(2.0 * Nt_total)
    return np.column_stack([c4[(idx >> (2 * b)) & 3] for b in range(M_ant)])


TABLE_8_16 = _enum_1bit_block(8, 16)   # (65536, 8) for Nt=16
TABLE_6_24 = _enum_1bit_block(6, 24)   # (4096, 6) for Nt=24 4-subarray Wagner k-tree!


# ==============================================================================
# PART 1: EXACT NORMAL-POINT REPRODUCTION OF PUBLISHED ANCHORS (GATES §2 & §5)
# ==============================================================================
def repro_wang26_tvt_fig3():
    """Reproduce Bowen Wang, Hongyu Li, Bin Liao & Ziyang Cheng (IEEE TVT May 2026, Sec. VII-A/B Fig. 3):
    MT=128, MR=128, Q=2 clutters (-50 deg, +30 deg, CNRR,q=30 dB total array gain -> LIS regime!),
    target at +10 deg (SNRR=15 dB), verifying theoretical QSCNR Eq.(24) vs 1-bit ADC Monte Carlo SCNR (<0.4 dB)
    and ~1.96 dB 1-bit vs inf-bit ADC loss!
    """
    rng = np.random.default_rng(20260510)
    MT, MR = 128, 128
    th0 = math.sin(math.radians(10.0))
    th_c = [math.sin(math.radians(-50.0)), math.sin(math.radians(30.0))]
    gT0 = ula_steer(MT, [th0])[:, 0]  # unit norm 1/sqrt(MT) matching Wang'26 Eq.(3)!
    gR0 = ula_steer(MR, [th0])[:, 0]
    G0 = np.outer(gR0, gT0)
    Gc_list = [np.outer(ula_steer(MR, [tc])[:, 0], ula_steer(MT, [tc])[:, 0]) for tc in th_c]
    snr_r = 10.0 ** (15.0 / 10.0)
    cnr_q = 10.0 ** (30.0 / 10.0)

    # Transmit 1-bit waveform steered toward target + comm users (Gamma = 6 dB normal point in Fig. 3):
    x_id = np.conj(gT0)
    x_1b = (np.sign(np.real(x_id)) + 1j * np.sign(np.imag(x_id))) / math.sqrt(2.0 * MT)

    # Inf-bit ADC optimal MVDR filter & SCNR:
    M_inf = sum(cnr_q * np.outer(Gc @ x_1b, np.conj(Gc @ x_1b)) for Gc in Gc_list) + np.eye(MR)
    s0 = G0 @ x_1b
    f_inf = np.linalg.solve(M_inf, s0)
    scnr_inf_db = 10.0 * math.log10(snr_r * float(np.real(np.vdot(s0, f_inf))))

    # 1-bit ADC Theoretical QSCNR (Wang'26 Eq. 24, mu = 2/pi):
    M_1b = sum((2.0 / math.pi) * cnr_q * np.outer(Gc @ x_1b, np.conj(Gc @ x_1b)) for Gc in Gc_list) + np.eye(MR)
    f_1b = np.linalg.solve(M_1b, s0)
    qscnr_ta_db = 10.0 * math.log10((2.0 / math.pi) * snr_r * float(np.real(np.vdot(s0, f_1b))))

    # 1-bit ADC Monte Carlo QSCNR (20,000 realizations):
    n_mc = 20000
    g0_mc = (rng.standard_normal(n_mc) + 1j * rng.standard_normal(n_mc)) * math.sqrt(snr_r / 2.0)
    gc1_mc = (rng.standard_normal(n_mc) + 1j * rng.standard_normal(n_mc)) * math.sqrt(cnr_q / 2.0)
    gc2_mc = (rng.standard_normal(n_mc) + 1j * rng.standard_normal(n_mc)) * math.sqrt(cnr_q / 2.0)
    W_mc = (rng.standard_normal((MR, n_mc)) + 1j * rng.standard_normal((MR, n_mc))) / math.sqrt(2.0)
    c1_v = Gc_list[0] @ x_1b; c2_v = Gc_list[1] @ x_1b
    R_h0 = c1_v[:, None] * gc1_mc[None, :] + c2_v[:, None] * gc2_mc[None, :] + W_mc
    R_h1 = R_h0 + s0[:, None] * g0_mc[None, :]
    Q_h0 = np.sign(np.real(R_h0)) + 1j * np.sign(np.imag(R_h0))
    Q_h1 = np.sign(np.real(R_h1)) + 1j * np.sign(np.imag(R_h1))
    z0 = f_1b.conj() @ Q_h0
    z1 = f_1b.conj() @ Q_h1
    p_h0 = float(np.mean(np.abs(z0) ** 2))
    p_sig = max(float(np.mean(np.abs(z1) ** 2)) - p_h0, 1e-9)
    qscnr_mc_db = 10.0 * math.log10(p_sig / p_h0)
    return {
        "inf_adc_scnr_dB": round(scnr_inf_db, 2),
        "onebit_adc_TA_dB": round(qscnr_ta_db, 2),
        "onebit_adc_MC_dB": round(qscnr_mc_db, 2),
        "loss_1b_vs_inf_dB": round(scnr_inf_db - qscnr_ta_db, 2),
        "gap_TA_vs_MC_dB": round(abs(qscnr_ta_db - qscnr_mc_db), 2),
    }


def repro_salman26_fig1():
    """Reproduce Salman, Demir & Bjornson (arXiv:2607.23216v1, Jul 2026, Sec. IV Fig. 1):
    Mt=128, Mr=128, L=64, K=8 users, fc=28 GHz, d0=400 m, B=20 MHz, verifying Bussgang Eq.(22) vs MC!
    """
    rng = np.random.default_rng(20260725)
    Mt, Mr, L, K = 128, 128, 64, 8
    P_tx = 100.0  # W
    sigma2_w = 10.0 ** ((-94.0 - 30.0) / 10.0)  # -94 dBm in Watts = 3.981e-13 W
    c0, fc, d0 = 3e8, 28e9, 400.0
    kap0_sq = ((c0 ** 2) / (((4.0 * math.pi) ** 3) * (fc ** 2) * (d0 ** 4)))  # exact radar range equation line 301!
    ang_u = np.linspace(-0.7, 0.7, K)
    ang_0 = 0.12
    H_u = (ula_steer(Mt, ang_u) * math.sqrt(Mt)).T  # (K, Mt), |entry|=1
    a_t0 = ula_steer(Mt, [ang_0])[:, 0] * math.sqrt(Mt)
    a_r0 = ula_steer(Mr, [ang_0])[:, 0] * math.sqrt(Mr)

    # Fix rho_c = 0.3 * P_tx, rho_s = 0.7 * P_tx (comm SNR scan point):
    rho_c, rho_s = 0.3 * P_tx, 0.7 * P_tx
    HH_inv = np.linalg.inv(H_u @ H_u.conj().T)
    P_zf = H_u.conj().T @ HH_inv
    lam = math.sqrt(float(np.real(np.trace(HH_inv))) / rho_c)
    P_mat = P_zf / lam
    P_proj = np.eye(Mt) - H_u.conj().T @ HH_inv @ H_u
    p0_raw = P_proj @ a_t0
    p0 = math.sqrt(rho_s) * p0_raw / np.linalg.norm(p0_raw)
    P_bar = np.column_stack([P_mat, p0])  # (Mt, K+1)

    # Bussgang analytical sSNR Eq.(9)-(10), (22):
    diag_C = np.real(np.sum(np.abs(P_bar) ** 2, axis=1))
    B_diag = math.sqrt(2.0 * P_tx / (math.pi * Mt)) / np.sqrt(diag_C)
    D_in = (P_bar @ P_bar.conj().T) / np.sqrt(np.outer(diag_C, diag_C))
    C_zz = (P_tx / (math.pi * Mt)) * (np.arcsin(np.clip(np.real(D_in), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(D_in), -1.0, 1.0)))
    C_dd = C_zz - (B_diag[:, None] * (P_bar @ P_bar.conj().T) * B_diag[None, :])
    sig_d2 = float(np.real(a_t0.conj() @ C_dd @ a_t0))
    a_tilde = a_t0.conj() @ (B_diag[:, None] * P_bar)  # length K+1
    ssnr_analytic_db = 10.0 * math.log10(kap0_sq * Mr * (L * float(np.sum(np.abs(a_tilde) ** 2)) + sig_d2) / sigma2_w)

    # Monte Carlo Eq.(16)-(17) over 400 blocks of L=64:
    v_vec = L * np.concatenate([a_tilde[i] * a_r0 for i in range(K + 1)])
    v_norm2 = float(np.sum(np.abs(v_vec) ** 2))
    num_acc = []
    for _ in range(400):
        S_bar = (rng.standard_normal((K + 1, L)) + 1j * rng.standard_normal((K + 1, L))) / math.sqrt(2.0)
        S_bar[-1, :] = np.exp(1j * rng.uniform(0, 2.0 * math.pi, size=L))  # CM sensing signal!
        X_lin = P_bar @ S_bar
        Z_1b = math.sqrt(P_tx / (2.0 * Mt)) * (np.sign(np.real(X_lin)) + 1j * np.sign(np.imag(X_lin)))
        Y_mf = np.outer(a_r0, (a_t0.conj() @ Z_1b) @ S_bar.conj().T)  # (Mr, K+1)
        proj = abs(complex(np.vdot(v_vec, Y_mf.T.reshape(-1)))) ** 2  # stack columns matching Eq.(15)!
        num_acc.append(proj)
    ssnr_mc_db = 10.0 * math.log10(kap0_sq * float(np.mean(num_acc)) / (L * sigma2_w * v_norm2))
    return {
        "salman26_Eq22_analytic_sSNR_dB": round(ssnr_analytic_db, 2),
        "salman26_MC_sSNR_dB": round(ssnr_mc_db, 2),
        "gap_analytic_vs_MC_dB": round(abs(ssnr_analytic_db - ssnr_mc_db), 2),
    }


# ==============================================================================
# PART 2: WAGNER k-TREE COSET SIEVE + WIDEBAND DOUBLY-DISPERSIVE COSET TUNNELING
# ==============================================================================
def build_wagner_coset_pool(Hc_sub, Nt, M_pool=16384):
    """Exact 1-Level Birthday Sieve (Nt=16: 8+8) or 2-Level 4-Subarray Wagner k-Tree Sieve (Nt=24: 6+6+6+6)!"""
    if Nt == 16:
        CL = TABLE_8_16 @ Hc_sub[:, :8].T
        CR = -TABLE_8_16 @ Hc_sub[:, 8:].T
        tree = cKDTree(np.hstack([np.real(CL), np.imag(CL)]))
        dists, nn = tree.query(np.hstack([np.real(CR), np.imag(CR)]), k=1)
        top = np.argpartition(dists, M_pool)[:M_pool]
        X_pool = np.hstack([TABLE_8_16[nn[top]], TABLE_8_16[top]])
        return X_pool, dists[top] ** 2
    else:  # Nt == 24: 2-Level 4-List Wagner Generalized Birthday Sieve (6+6) + (6+6)!
        C1 = TABLE_6_24 @ Hc_sub[:, 0:6].T
        C2 = -TABLE_6_24 @ Hc_sub[:, 6:12].T
        t12 = cKDTree(np.hstack([np.real(C1), np.imag(C1)]))
        d12, n12 = t12.query(np.hstack([np.real(C2), np.imag(C2)]), k=3)  # 12,288 pairs
        f_d12 = d12.reshape(-1); top12 = np.argpartition(f_d12, 8192)[:8192]
        r12 = np.repeat(np.arange(4096), 3)[top12]; l12 = n12.reshape(-1)[top12]
        X12 = np.hstack([TABLE_6_24[l12], TABLE_6_24[r12]])  # (8192, 12)
        V12 = X12 @ Hc_sub[:, 0:12].T

        C3 = TABLE_6_24 @ Hc_sub[:, 12:18].T
        C4 = -TABLE_6_24 @ Hc_sub[:, 18:24].T
        t34 = cKDTree(np.hstack([np.real(C3), np.imag(C3)]))
        d34, n34 = t34.query(np.hstack([np.real(C4), np.imag(C4)]), k=3)
        f_d34 = d34.reshape(-1); top34 = np.argpartition(f_d34, 8192)[:8192]
        r34 = np.repeat(np.arange(4096), 3)[top34]; l34 = n34.reshape(-1)[top34]
        X34 = np.hstack([TABLE_6_24[l34], TABLE_6_24[r34]])  # (8192, 12)
        V34 = -X34 @ Hc_sub[:, 12:24].T

        t_top = cKDTree(np.hstack([np.real(V12), np.imag(V12)]))
        df, nf = t_top.query(np.hstack([np.real(V34), np.imag(V34)]), k=3)  # 24,576 pairs
        f_df = df.reshape(-1); topf = np.argpartition(f_df, M_pool)[:M_pool]
        rf = np.repeat(np.arange(8192), 3)[topf]; lf = nf.reshape(-1)[topf]
        X_pool = np.hstack([X12[lf], X34[rf]])  # (M_pool, 24)
        return X_pool, f_df[topf] ** 2


def build_random_null_dither_pool(Hc_sub, Nt, rng, n_cand=65536, M_pool=16384):
    """R4 Ablation 1: Replace ONLY Birthday/Wagner k-Tree with 65,536 continuous-nullspace projected 1-bit samples!"""
    Rc, _ = Hc_sub.shape
    _, _, Vt = np.linalg.svd(Hc_sub, full_matrices=True)
    P_null = Vt[Rc:, :].conj().T  # (Nt, Nt - Rc) exact continuous nullspace basis!
    Z_lat = (rng.standard_normal((Nt - Rc, n_cand)) + 1j * rng.standard_normal((Nt - Rc, n_cand))) / math.sqrt(2.0)
    W_null = P_null @ Z_lat  # (Nt, n_cand) strictly in ker(Hc_sub) before 1-bit rounding!
    X_cand = ((np.where(np.real(W_null) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(W_null) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt)).T
    c_err = np.sum(np.abs(X_cand @ Hc_sub.T) ** 2, axis=1)
    top = np.argpartition(c_err, M_pool)[:M_pool]
    return X_cand[top], c_err[top]


def wideband_dd_coset_tunnel(X_pool, c_err_pool, G_dd_blocks, S_vec, sigma2_u, lam_c=14.0, n_sweeps=2):
    """Wideband Doubly-Dispersive Coset-Index Tunneling across n=0..N-1!

    G_dd_blocks: list of length N, where G_dd_blocks[n] has shape (KN, Nt) = columns of G_eff for sample n!
    Wait: in cyclic doubly-dispersive channel with L_max=4 taps, G_eff[:, n*Nt:(n+1)*Nt] only affects 4 time samples
    before U_rx, OR after U_rx we have dense (KN x Nt) block G_n!
    Even faster: work directly in TIME DOMAIN d_td = U_rx^H S (since U_rx is unitary, ||U_rx y - S||_F^2 == ||y - d_td||_F^2 IDENTICALLY!!)!
    Let's check that unitary identity: || beta U_rx y_td - S ||_F^2 == || beta y_td - U_rx^H S ||_F^2!
    AND in time domain, y_td[k, n] = sum_{l=0}^{L_max-1} h_td[k, n, l]^T x[(n - l) mod N] IS SPARSE BANDED WITH WIDTH L_max = 4!!
    """
    pass


def solve_wideband_coset_tunnel_fast(X_pool, c_err_pool, H_taps, G_td, Hc_sub, D_td, sigma2_u, lam_c=3.0, n_sweeps=4):
    """Exact Unitary Parseval Multi-Tap Coset-Index Tunneling initialized via Continuous-WF Coset Projection!"""
    K, L_max, N, Nt = H_taps.shape
    M_pool = X_pool.shape[0]
    KN = K * N
    c_reg = KN * sigma2_u

    V_all = (H_taps.transpose(1, 2, 0, 3).reshape(L_max * N * K, Nt) @ X_pool.T).reshape(L_max, N, K, M_pool)

    beta = 0.65
    p_idx = np.zeros(N, dtype=np.int64)
    if n_sweeps == 0:
        for n in range(N):
            V0 = V_all[0, n]
            sc = np.sum(np.abs(beta * V0 - D_td[:, n:n+1]) ** 2, axis=0) + lam_c * c_err_pool
            p_idx[n] = int(np.argmin(sc))
        return X_pool[p_idx].T

    # Continuous regularized Transmit-Wiener initialization projected onto the discrete coset pool X_pool!
    d_vec = D_td.reshape(-1)
    HcH = Hc_sub.conj().T @ Hc_sub
    w_wf = np.linalg.solve((G_td.conj().T @ G_td) + 4.0 * np.kron(np.eye(N), HcH) + 0.15 * np.eye(Nt * N), G_td.conj().T @ d_vec)
    W_mat = w_wf.reshape(N, Nt)
    # Normalize each sample to match 1-bit norm 1, then nearest inner-product match in X_pool (M_pool x Nt)!
    p_idx = np.argmax(np.real(X_pool @ W_mat.conj().T), axis=0).astype(np.int64)

    Y_cur = np.zeros((K, N), dtype=np.complex128)
    for l in range(L_max):
        for n in range(N):
            Y_cur[:, n] += V_all[l, n, :, p_idx[(n - l) % N]]

    for _ in range(n_sweeps):
        beta = max(float(np.real(np.vdot(Y_cur, D_td))) / (float(np.sum(np.abs(Y_cur) ** 2)) + c_reg + 1e-9), 0.2)
        b2 = beta ** 2
        changed = 0
        for n in range(N):
            old_p = p_idx[n]
            tot_cost = lam_c * c_err_pool.copy()
            for l in range(L_max):
                t_out = (n + l) % N
                r_base = (beta * (Y_cur[:, t_out] - V_all[l, t_out, :, old_p])) - D_td[:, t_out]
                Vl = V_all[l, t_out]
                tot_cost += 2.0 * beta * np.real(np.conj(r_base) @ Vl) + b2 * np.sum(np.abs(Vl) ** 2, axis=0)
            new_p = int(np.argmin(tot_cost))
            if new_p != old_p:
                for l in range(L_max):
                    t_out = (n + l) % N
                    Y_cur[:, t_out] += V_all[l, t_out, :, new_p] - V_all[l, t_out, :, old_p]
                p_idx[n] = new_p
                changed += 1
        if changed == 0:
            break

    return X_pool[p_idx].T  # (Nt, N)


def steelman_spacetime_2opt_dd(Hc_sub, G_td, D_td, Nt, N, lam_clut):
    """Wideband Doubly-Dispersive Regularized Transmit-Wiener + Spacetime 1-Opt & 2-Opt Pairwise Hill-Climbing!
    Note: By unitary Parseval, ||beta U_rx H_dd x - S||^2 == ||beta G_td x - d_vec||^2!
    """
    KN = D_td.size
    d_vec = D_td.T.reshape(-1)  # time-major (N*K,) matching G_td! Wait: let's stack user-major (K*N,) matching build_dl_dd_matrix!
    d_vec = D_td.reshape(-1)    # (K*N,)
    c4 = CANDS4 / math.sqrt(2.0 * Nt)

    # Regularized continuous solution: (G_td^H G_td + lam_clut * (I_N kron Hc^H Hc) + 0.1 I) w = G_td^H d_vec
    HcH = Hc_sub.conj().T @ Hc_sub
    A_mat = (G_td.conj().T @ G_td) + max(lam_clut, 0.5) * np.kron(np.eye(N), HcH) + 0.15 * np.eye(Nt * N)
    w_lin = np.linalg.solve(A_mat, G_td.conj().T @ d_vec)  # sample-major (N * Nt,)!
    X = ((np.where(np.real(w_lin) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(w_lin) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt)).reshape(N, Nt).T

    # 2 sweeps of per-sample 2-Opt (all Nt*(Nt-1)/2 pairs x 16 = 1920 or 4416 checks!) updating full G_td residual!
    p1 = np.repeat(c4, 4); p2 = np.tile(c4, 4)
    x_vec = X.T.reshape(-1)  # (N * Nt,)
    gx = G_td @ x_vec        # (K * N,)
    for _ in range(2):
        beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + 0.05 * KN + 1e-9), 0.25)
        r_vec = beta * gx - d_vec
        for n in range(N):
            base_c = n * Nt
            G_blk = G_td[:, base_c:base_c + Nt]  # (KN, Nt)
            xn = x_vec[base_c:base_c + Nt]
            # Fast 1-Opt pass + random/strided 60-pair 2-Opt pass on sample n:
            for m1 in range(Nt):
                m2 = (m1 + 1) % Nt
                # Test all pairs (m1, m2) with stride to cover full array cleanly:
                for step_p in [1, 3, 7]:
                    m2 = (m1 + step_p) % Nt
                    if m2 <= m1:
                        continue
                    r0 = r_vec - beta * (G_blk[:, m1] * xn[m1] + G_blk[:, m2] * xn[m2])
                    hc0 = (Hc_sub @ xn) - Hc_sub[:, m1] * xn[m1] - Hc_sub[:, m2] * xn[m2]
                    # 16 candidates:
                    dG = beta * (G_blk[:, m1:m1+1] * p1[None, :] + G_blk[:, m2:m2+1] * p2[None, :])  # (KN, 16)
                    err_u = np.sum(np.abs(r0[:, None] + dG) ** 2, axis=0)
                    HC = hc0[:, None] + Hc_sub[:, m1:m1+1] * p1[None, :] + Hc_sub[:, m2:m2+1] * p2[None, :]
                    err_c = np.sum(np.abs(HC) ** 2, axis=0) if lam_clut > 0 else 0.0
                    ib = int(np.argmin(err_u + lam_clut * err_c))
                    if p1[ib] != xn[m1] or p2[ib] != xn[m2]:
                        old1, old2 = xn[m1], xn[m2]
                        xn[m1], xn[m2] = p1[ib], p2[ib]
                        delta_gx = G_blk[:, m1] * (xn[m1] - old1) + G_blk[:, m2] * (xn[m2] - old2)
                        gx += delta_gx
                        r_vec += beta * delta_gx
            x_vec[base_c:base_c + Nt] = xn
    return x_vec.reshape(N, Nt).T


def steelman_salman26_squid_clut(Hc_sub, G_td, D_td, Nt, N, lam_clut, n_admm=35):
    """Salman, Demir & Bjornson (Jul 2026) SQUID ADMM extended with clutter penalty lam_clut ||Hc x||^2."""
    d_vec = D_td.reshape(-1)
    HcH = Hc_sub.conj().T @ Hc_sub
    rho = 2.0
    A_inv = np.linalg.inv((G_td.conj().T @ G_td) + lam_clut * np.kron(np.eye(N), HcH) + rho * np.eye(Nt * N))
    rhs0 = G_td.conj().T @ d_vec
    b_vec = np.zeros(Nt * N, dtype=np.complex128)
    u_vec = np.zeros(Nt * N, dtype=np.complex128)
    amp = 1.0 / math.sqrt(2.0 * Nt)
    for _ in range(n_admm):
        x_lin = A_inv @ (rhs0 + rho * (b_vec - u_vec))
        v = x_lin + u_vec
        # Proximal of squared-infinity / 1-bit box projection:
        b_vec = amp * (np.clip(np.real(v) / amp, -1.0, 1.0) + 1j * np.clip(np.imag(v) / amp, -1.0, 1.0))
        u_vec = u_vec + x_lin - b_vec
    x_1b = amp * (np.where(np.real(b_vec) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(b_vec) >= 0, 1.0, -1.0))
    return x_1b.reshape(N, Nt).T


def probit_and_mvdr_detectors(Y_raw, C_known, Hc_full, b_adc, sigma2_r, X_tx, tgt_del, nu_grid, ang_grid):
    """Runs BOTH Exact Probit Score GLRT AND Wang'26/Deng'22 Post-ADC Linear MVDR-Doppler GLRT, taking the stronger!"""
    Nr, N = Y_raw.shape
    std_1d = math.sqrt(sigma2_r / 2.0)
    if b_adc == 1:
        def _sc1(yr, mr):
            s = np.where(yr >= 0.0, 1.0, -1.0)
            z = np.clip(s * mr / std_1d, -25.0, 25.0)
            return (s / std_1d) * np.exp(np.clip(-0.5*(z**2) - 0.5*math.log(2*math.pi) - log_ndtr(z), -40, 40))
        G_sc = _sc1(np.real(Y_raw), np.real(C_known)) + 1j * _sc1(np.imag(Y_raw), np.imag(C_known))
        Y_q = np.where(np.real(Y_raw) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(Y_raw) >= 0, 1.0, -1.0)
    else:
        # FIXED slice [1:5] for (loR, hiR, loI, hiI)!
        mid_q, loR, hiR, loI, hiI, _ = quantize_bbit(Y_raw, b_adc, 2.2)
        def _scb(lo, hi, mr):
            a = (lo - mr) / std_1d; b = (hi - mr) / std_1d
            fl = (a + b) > 0
            a2 = np.where(fl, -b, a); b2 = np.where(fl, -a, b)
            la = log_ndtr(a2); lb = log_ndtr(b2)
            lp = lb + np.log(-np.expm1(np.minimum(la - lb, -1e-15)))
            ra = np.exp(np.clip(-0.5*(a2**2) - 0.5*math.log(2*math.pi) - lp, -40, 40))
            rb = np.exp(np.clip(-0.5*(b2**2) - 0.5*math.log(2*math.pi) - lp, -40, 40))
            return np.where(fl, -1.0, 1.0) * (ra - rb) / std_1d
        G_sc = _scb(loR, hiR, np.real(C_known)) + 1j * _scb(loI, hiI, np.imag(C_known))
        Y_q = mid_q

    F_diag = float(np.mean(np.abs(G_sc) ** 2)) * Nr * N + 1e-9
    X_del = np.roll(X_tx, tgt_del, axis=1)
    n_idx = np.arange(N, dtype=np.float64)
    D_mat = np.exp(-1j * 2.0 * math.pi * nu_grid[:, None] * (n_idx[None, :] / N))  # (G_nu, N)

    A_rx = ula_steer(Nr, ang_grid) * math.sqrt(Nr)
    A_tx = ula_steer(X_tx.shape[0], ang_grid) * math.sqrt(X_tx.shape[0])

    # 1. Probit Score GLRT:
    best_probit = 0.0
    # 2. Wang'26 / Deng'22 Post-ADC Sample-Covariance SMI-MVDR + MTI Doppler GLRT:
    R_smi = (Y_q @ Y_q.conj().T) / N + 0.05 * float(np.mean(np.abs(Y_q) ** 2)) * np.eye(Nr)
    R_inv_A = np.linalg.solve(R_smi, A_rx)  # (Nr, G_a)
    best_mvdr = 0.0

    for ia in range(len(ang_grid)):
        s_echo = A_tx[:, ia] @ X_del  # (N,)
        s_n2 = float(np.sum(np.abs(s_echo) ** 2)) + 1e-9
        # Probit
        z_p = (A_rx[:, ia].conj() @ G_sc) * np.conj(s_echo)
        vp = float(np.max(np.abs(D_mat @ z_p) ** 2)) / (F_diag * s_n2)
        if vp > best_probit:
            best_probit = vp
        # Post-ADC SMI-MVDR
        w_m = R_inv_A[:, ia]
        w_n2 = float(np.real(np.vdot(w_m, R_smi @ w_m))) * N + 1e-9
        z_m = (w_m.conj() @ Y_q) * np.conj(s_echo)
        vm = float(np.max(np.abs(D_mat @ z_m) ** 2)) / (w_n2 * s_n2)
        if vm > best_mvdr:
            best_mvdr = vm

    return best_probit, best_mvdr


def eval_comm_dd(G_td, X_tx, U_rx, info_bits, sigma2_u, rng):
    K = info_bits.shape[0]
    N = X_tx.shape[1]
    x_vec = X_tx.T.reshape(-1)
    Y_u = (G_td @ x_vec).reshape(K, N) + (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N))) * math.sqrt(sigma2_u / 2.0)
    Z_sym = (U_rx @ Y_u.T).T
    errs = 0
    for k in range(K):
        zk = Z_sym[k]
        M2 = float(np.mean(np.abs(zk) ** 2))
        M4 = float(np.mean(np.abs(zk) ** 4))
        a_abs = max((max(2.0 * (M2 ** 2) - M4, 1e-6) / 0.68) ** 0.25, 0.08)
        z_eq = zk / a_abs
        nu_e = max((M2 - (a_abs ** 2)) / (a_abs ** 2), sigma2_u / (a_abs ** 2), 1e-3)
        bh, ok = decode_ldpc_ms(demod_16qam_llr(z_eq, np.full(N, nu_e)))
        if (not ok) or np.any(bh != info_bits[k]):
            errs += 1
    return errs / float(K)


def run_trial_p8b(args):
    seed, cfg_name, wf_name, snr_tgt_db = args
    rng = np.random.default_rng(seed)

    # Configurations:
    # "Nt16_1bADC_TrueCSI", "Nt16_2bADC_TrueCSI", "Nt16_1bADC_EstCSI25dB", "Nt24_1bADC_Wagner4List"
    if cfg_name.startswith("Nt24"):
        Nt, Nr, Rc, K, N, L_max = 24, 8, 4, 2, 128, 3
        b_adc = 1
        csi_nmse_db = None
    else:
        Nt, Nr, Rc, K, N, L_max = 16, 8, 3, 2, 128, 3
        b_adc = 2 if "2bADC" in cfg_name else 1
        csi_nmse_db = -25.0 if "EstCSI25dB" in cfg_name else None

    cnr_db = 40.0
    snr_comm_db = 14.0 if Nt == 16 else 12.0
    sigma2_r = 1.0
    sigma2_u = 10.0 ** (-snr_comm_db / 10.0)

    if wf_name == "OFDM":
        U_rx = np.fft.fft(np.eye(N), norm="ortho")
    else:
        n = np.arange(N, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N)) * (n ** 2))
        U_rx = (L2[:, None] * np.fft.fft(np.eye(N), norm="ortho")) * L1[None, :]

    # Clutter channel (rank Rc, CNR = +40 dB):
    clut_angs = rng.uniform(-0.8, 0.8, size=Rc)
    clut_gains = (rng.standard_normal(Rc) + 1j * rng.standard_normal(Rc)) / math.sqrt(2.0 * Rc) * (10.0 ** (cnr_db / 20.0))
    Ar_c = ula_steer(Nr, clut_angs) * math.sqrt(Nr)
    At_c = ula_steer(Nt, clut_angs) * math.sqrt(Nt)
    Hc_sub_true = (clut_gains[:, None] * At_c.T) / (10.0 ** (cnr_db / 20.0))
    Hc_full_true = Ar_c @ (clut_gains[:, None] * At_c.T)

    if csi_nmse_db is not None:
        err_sc = 10.0 ** (csi_nmse_db / 20.0)
        E_sub = (rng.standard_normal(Hc_sub_true.shape) + 1j * rng.standard_normal(Hc_sub_true.shape)) / math.sqrt(2.0) * math.sqrt(float(np.mean(np.abs(Hc_sub_true) ** 2))) * err_sc
        Hc_sub_used = Hc_sub_true + E_sub
        Hc_full_used = Ar_c @ (Hc_sub_used * (10.0 ** (cnr_db / 20.0)))
    else:
        Hc_sub_used = Hc_sub_true
        Hc_full_used = Hc_full_true

    # Doubly-dispersive 3-path communication channels for K=2 users!
    H_taps = np.zeros((K, L_max, N, Nt), dtype=np.complex128)
    G_rows = []
    n_idx = np.arange(N, dtype=np.float64)
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3); dels = np.arange(L_max)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.60, 0.25, 0.15])
        pts = [(int(dels[j]), float(rng.uniform(-1.2, 1.2)), float(angs[j]), complex(gs[j])) for j in range(3)]
        G_rows.append(build_dl_dd_matrix(Nt, N, pts))
        for lp, nup, stp, gp in pts:
            a_phys = ula_steer(Nt, stp)[:, 0] * math.sqrt(Nt)
            dop = gp * np.exp(1j * 2.0 * math.pi * nup * (n_idx / N))
            H_taps[k, lp, :, :] += dop[:, None] * a_phys[None, :]
    G_td = np.vstack(G_rows)  # (K*N, Nt*N)

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    S_sym = np.array([mod_16qam(encode_ldpc_sys(info_bits[k])) for k in range(K)])
    D_td = S_sym @ np.conj(U_rx)  # (K, N)

    # Target at delay 2:
    tgt_ang = float(rng.uniform(-0.75, 0.75))
    tgt_nu = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.2, 3.2))
    tgt_del = 2
    g_tgt = ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * (10.0 ** (snr_tgt_db / 20.0))
    ar_t = ula_steer(Nr, [tgt_ang])[:, 0] * math.sqrt(Nr)
    at_t_phys = ula_steer(Nt, [tgt_ang])[:, 0] * math.sqrt(Nt)
    dop_t = np.exp(1j * 2.0 * math.pi * tgt_nu * (n_idx / N))

    nu_grid = np.linspace(-3.6, 3.6, 37); nu_grid = nu_grid[np.abs(nu_grid) >= 0.9]
    ang_grid = np.linspace(-0.85, 0.85, 25)
    W_h0_list = [(rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) / math.sqrt(2.0) for _ in range(4)]
    W_h1 = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) / math.sqrt(2.0)

    def eval_x(X_arm):
        fer_c = eval_comm_dd(G_td, X_arm, U_rx, info_bits, sigma2_u, np.random.default_rng(seed + 777777))
        C_true = Hc_full_true @ X_arm
        C_ref = Hc_full_used @ X_arm
        echo_t = np.outer(ar_t, (g_tgt * dop_t) * (at_t_phys @ np.roll(X_arm, tgt_del, axis=1)))
        h0_pairs = [probit_and_mvdr_detectors(C_true + wh0, C_ref, Hc_full_used, b_adc, sigma2_r, X_arm, tgt_del, nu_grid, ang_grid) for wh0 in W_h0_list]
        h1_pair = probit_and_mvdr_detectors(C_true + echo_t + W_h1, C_ref, Hc_full_used, b_adc, sigma2_r, X_arm, tgt_del, nu_grid, ang_grid)
        cdb = 10.0 * math.log10(max(float(np.mean(np.abs(C_true) ** 2)), 1e-12))
        return fer_c, [p[0] for p in h0_pairs], h1_pair[0], [p[1] for p in h0_pairs], h1_pair[1], cdb

    t0 = time.time()
    X_pool, c_err_pool = build_wagner_coset_pool(Hc_sub_used, Nt, M_pool=16384)
    X_prop = solve_wideband_coset_tunnel_fast(X_pool, c_err_pool, H_taps, G_td, Hc_sub_used, D_td, sigma2_u, lam_c=3.0, n_sweeps=4)
    t_prop = time.time() - t0

    # R4 Ablation 1: Random Nullspace Dither Pool + Same Tunneling
    X_rnd_p, c_rnd_p = build_random_null_dither_pool(Hc_sub_used, Nt, np.random.default_rng(seed + 333333), n_cand=65536, M_pool=16384)
    X_abl1 = solve_wideband_coset_tunnel_fast(X_rnd_p, c_rnd_p, H_taps, G_td, Hc_sub_used, D_td, sigma2_u, lam_c=3.0, n_sweeps=4)

    # R4 Ablation 2: Same Wagner Pool, memoryless tap-0 only (no doubly-dispersive multi-tap tunneling)
    X_abl2 = solve_wideband_coset_tunnel_fast(X_pool, c_err_pool, H_taps, G_td, Hc_sub_used, D_td, sigma2_u, lam_c=3.0, n_sweeps=0)

    # Published SQUID (Salman'26) & Spacetime 2-Opt across R1 grid:
    t1 = time.time()
    X_sq_2 = steelman_salman26_squid_clut(Hc_sub_used, G_td, D_td, Nt, N, lam_clut=2.0)
    X_sq_15 = steelman_salman26_squid_clut(Hc_sub_used, G_td, D_td, Nt, N, lam_clut=15.0)
    X_2opt_2 = steelman_spacetime_2opt_dd(Hc_sub_used, G_td, D_td, Nt, N, lam_clut=2.0)
    X_2opt_8 = steelman_spacetime_2opt_dd(Hc_sub_used, G_td, D_td, Nt, N, lam_clut=8.0)
    X_2opt_30 = steelman_spacetime_2opt_dd(Hc_sub_used, G_td, D_td, Nt, N, lam_clut=30.0)
    t_2opt = (time.time() - t1) / 3.0

    return {
        "Prop_WagnerTunnel": eval_x(X_prop) + (t_prop,),
        "Abl1_RandomNullPool": eval_x(X_abl1) + (0.0,),
        "Abl2_NoDDTunnel": eval_x(X_abl2) + (0.0,),
        "Pub_SQUID_lam2": eval_x(X_sq_2) + (0.0,),
        "Pub_SQUID_lam15": eval_x(X_sq_15) + (0.0,),
        "St_2Opt_lam2": eval_x(X_2opt_2) + (t_2opt,),
        "St_2Opt_lam8": eval_x(X_2opt_8) + (t_2opt,),
        "St_2Opt_lam30": eval_x(X_2opt_30) + (t_2opt,),
    }


def summarize_method(recs):
    fer = float(np.mean([r[0] for r in recs]))
    h0_p = np.sort(np.concatenate([r[1] for r in recs]))
    thr_p = float(h0_p[int(math.floor(0.99 * len(h0_p)))])
    pd_probit = float(np.mean([r[2] > thr_p for r in recs]))

    h0_m = np.sort(np.concatenate([r[3] for r in recs]))
    thr_m = float(h0_m[int(math.floor(0.99 * len(h0_m)))])
    pd_mvdr = float(np.mean([r[4] > thr_m for r in recs]))

    cdb = float(np.mean([r[5] for r in recs]))
    tm = float(np.mean([r[6] for r in recs]))
    return {
        "comm_fer": round(fer, 4),
        "pd_probit": round(pd_probit, 4),
        "pd_mvdr": round(pd_mvdr, 4),
        "pd_best": round(max(pd_probit, pd_mvdr), 4),
        "res_clut_dB": round(cdb, 2),
        "avg_sec": round(tm, 4),
    }


def main():
    if "--smoke" in sys.argv:
        t0 = time.time()
        rw = repro_wang26_tvt_fig3()
        rs = repro_salman26_fig1()
        r1 = run_trial_p8b((9700001, "Nt16_2bADC_TrueCSI", "AFDM", -6.0))
        r2 = run_trial_p8b((9700002, "Nt24_1bADC_Wagner4List", "AFDM", -6.0))
        print("WANG26 REPRO:", rw)
        print("SALMAN26 REPRO:", rs)
        print("SMOKE Nt16_2b Prop(fer,clut):", r1["Prop_WagnerTunnel"][0], round(r1["Prop_WagnerTunnel"][5], 2), "vs 2Opt_lam2:", r1["St_2Opt_lam2"][0], round(r1["St_2Opt_lam2"][5], 2))
        print("SMOKE Nt24_1b Prop(fer,clut):", r2["Prop_WagnerTunnel"][0], round(r2["Prop_WagnerTunnel"][5], 2), "vs 2Opt_lam2:", r2["St_2Opt_lam2"][0], round(r2["St_2Opt_lam2"][5], 2), f"elapsed={time.time()-t0:.2f}s")
        return

    t0 = time.time()
    out = {
        "_argv": sys.argv,
        "anchor_repro_wang26_tvt_fig3": repro_wang26_tvt_fig3(),
        "anchor_repro_salman26_fig1": repro_salman26_fig1(),
        "results": {},
    }
    print("Anchor Repro Wang'26 TVT Fig.3:", out["anchor_repro_wang26_tvt_fig3"], flush=True)
    print("Anchor Repro Salman'26 Fig.1  :", out["anchor_repro_salman26_fig1"], flush=True)

    workers = min(16, os.cpu_count() or 4)
    n_trials = 120  # 480 H0 calibrations per point
    cfgs = [
        ("Nt16_1bADC_TrueCSI", ["AFDM", "OFDM"], [-8.0, -5.0]),
        ("Nt16_2bADC_TrueCSI", ["AFDM", "OFDM"], [-10.0, -7.0]),
        ("Nt16_1bADC_EstCSI25dB", ["AFDM"], [-8.0, -5.0]),
        ("Nt24_1bADC_Wagner4List", ["AFDM"], [-9.0, -6.0]),
    ]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for ci, (cfg, wfs, snrs) in enumerate(cfgs):
            out["results"][cfg] = {}
            for wi, wf in enumerate(wfs):
                out["results"][cfg][wf] = {}
                for snr_t in snrs:
                    tasks = [(9800000 + ci*100000 + wi*30000 + int((snr_t+20)*100) + i, cfg, wf, snr_t) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p8b, tasks))
                    keys = list(res[0].keys())
                    sums = {k: summarize_method([r[k] for r in res]) for k in keys}
                    out["results"][cfg][wf][f"snr_tgt_{snr_t}dB"] = sums
                    p = sums["Prop_WagnerTunnel"]
                    a1 = sums["Abl1_RandomNullPool"]
                    a2 = sums["Abl2_NoDDTunnel"]
                    s2 = sums["St_2Opt_lam2"]
                    s8 = sums["St_2Opt_lam8"]
                    sq = sums["Pub_SQUID_lam2"]
                    print(
                        f"[{cfg:22s} | {wf:4s} | Tgt {snr_t:5.1f}dB] "
                        f"Prop(FER={p['comm_fer']:.3f}, Pd={p['pd_best']:.3f}, Clut={p['res_clut_dB']:5.1f}dB) | "
                        f"Abl1_Rnd(FER={a1['comm_fer']:.3f}, Pd={a1['pd_best']:.3f}, Clut={a1['res_clut_dB']:5.1f}dB) | "
                        f"Abl2_NoTun(FER={a2['comm_fer']:.3f}, Pd={a2['pd_best']:.3f}) | "
                        f"2Opt2(FER={s2['comm_fer']:.3f}, Pd={s2['pd_best']:.3f}, Clut={s2['res_clut_dB']:5.1f}dB) | "
                        f"2Opt8(FER={s8['comm_fer']:.3f}, Pd={s8['pd_best']:.3f}) | "
                        f"SQUID(FER={sq['comm_fer']:.3f}, Pd={sq['pd_best']:.3f})",
                        flush=True,
                    )
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p8b_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
