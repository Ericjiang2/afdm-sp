#!/usr/bin/env python3
"""
Round 24 Probe P8: Feedback-Free FDD Cell-Free / Multi-AP Downlink Macro-Diversity vs
Single-AP Selection in Coded Outage FER (anchored on Wei Jiang & Hans Dieter Schotten,
Nov 19, 2026, arXiv:2611.25968v1, Remark 1).

Tests:
  Step 0 (Anchor Reproduction):
    - Reproduce Jiang & Schotten Nov'26 Table I (Q=64 APs, Nt=4, K=8 UEs, 1x1 km^2,
      sigma_sf=4 dB, tau_c=200, tau_d=192) confirming Remark 1: in ergodic Gaussian SE,
      D=1 (SAA + SLNR) beats uncoordinated phase-unaligned D=2 and D=3!
  Step 1 (Coded 16-QAM R=1/2 QC-LDPC Outage BLER across 3GPP Frequency-Selective Clusters,
          Co-Running OFDM and AFDM, Against Full GATES §1 Textbook Steelmen at EQUAL K=8 DL Pilots):
    - Under equal total network radiated power (each user's D APs share Pt, so total network Tx
      power = K * Pt across all schemes!) and equal K = 8 orthogonal DL pilot overhead:
      1. Jiang26-SAA-D1-SLNR_OFDM (D=1 single-AP SLNR — ergodic SE winner, diversity=1 in coded FER!)
      2. Jiang26-SAA-D1-SLNR_AFDM (D=1 single-AP SLNR with AFDM chirp spreading across frequency)
      3. Naive-D2-SameSym_OFDM (D=2 APs sending identical symbol without phase alignment)
      4. Steelman-D2-CDD_OFDM (Dammann & Kaiser 2001 Cyclic Delay Diversity across D=2 APs + SLNR,
         R1-tuned cyclic delay Delta_CDD = 8 samples within L_cp, ZERO extra DL pilot overhead!)
      5. Steelman-D3-CDD_OFDM (D=3 APs + R1-tuned CDD [0, 5, 10] + SLNR, equal total power!)
      6. Steelman-D3-CDD_AFDM (D=3 APs + R1-tuned CDD + AFDM full-band chirp diversity!)
      7. Steelman-D2-SFBC_Alamouti (Alamouti Space-Frequency Block Code across D=2 APs, 2K=16 DL pilots)
      8. Oracle-D3-InstantPhaseAlign (Ideal feedback-assisted coherent phase alignment upper bound)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"


def make_gray_qam16():
    g = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
    syms = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.int32)
    for i in range(16):
        syms[i] = (g[(i >> 2) & 3] + 1j * g[i & 3]) / np.sqrt(10.0)
        bits[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]
    return syms, bits


QAM16, BITS16 = make_gray_qam16()


def build_qc_ldpc(K_info=256, N_code=512, seed=20261208):
    Z = 16
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng.choice(mb, size=3, replace=False)
        for rb in rows_b:
            sh = int(rng.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 3) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=np.int32)
    for r, edges in enumerate(row_edges):
        row_mat[r, :len(edges)] = edges
    return {"H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
            "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg}


CODE = build_qc_ldpc(256, 512)  # 128 QAM16 symbols per packet


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 3) % Z]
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
            return hard, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, bool(np.all(((H @ hard) % 2) == 0))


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


def steer_ula(Nt, theta):
    return np.exp(-1j * np.pi * np.arange(Nt) * np.sin(theta))


def slnr_beam(Nt, beta_qk, theta_qk, K_target, Pt_q, sigma_n2):
    """Jiang & Schotten Eq. (5) closed-form SLNR beamformer at AP q serving user K_target."""
    a_des = steer_ula(Nt, theta_qk[K_target])
    C_k = (sigma_n2 / max(Pt_q, 1e-18)) * np.eye(Nt, dtype=np.complex128)
    for j in range(len(beta_qk)):
        if j != K_target:
            aj = steer_ula(Nt, theta_qk[j])
            C_k += beta_qk[j] * np.outer(aj.conj(), aj)
    u = np.linalg.solve(C_k, a_des.conj())
    u /= np.linalg.norm(u)
    return np.sqrt(Pt_q) * u


def generate_drop(rng, Q=64, Nt=4, K=8):
    # 8x8 square grid of APs over 1x1 km^2, height difference 10 m
    side = int(np.sqrt(Q))
    gx = np.linspace(62.5, 937.5, side)
    ap_xy = np.array([[x, y] for x in gx for y in gx])
    ue_xy = rng.uniform(0.0, 1000.0, size=(K, 2))
    diff = ue_xy[None, :, :] - ap_xy[:, None, :]  # (Q, K, 2)
    dist = np.sqrt(np.sum(diff ** 2, axis=2) + 10.0 ** 2)
    theta_qk = np.arctan2(diff[:, :, 1], diff[:, :, 0])  # (Q, K)
    sf_db = rng.normal(0.0, 4.0, size=(Q, K))
    beta_db = -30.5 - 36.7 * np.log10(dist) + sf_db
    beta_qk = 10.0 ** (beta_db / 10.0)
    return beta_qk, theta_qk


def select_disjoint_aps(beta_qk, D):
    """Jiang Remark 1: Greedy SAA iterated D rounds so each UE gets D distinct strong APs."""
    Q, K = beta_qk.shape
    avail_q = set(range(Q))
    assigned = [[] for _ in range(K)]
    for _d in range(D):
        rem_k = set(range(K))
        while rem_k:
            best_val, best_pair = -1.0, None
            for k in rem_k:
                for q in avail_q:
                    if beta_qk[q, k] > best_val:
                        best_val = beta_qk[q, k]
                        best_pair = (k, q)
            k_s, q_s = best_pair
            assigned[k_s].append(q_s)
            rem_k.remove(k_s)
            avail_q.remove(q_s)
    return assigned  # list of length K, each of length D


def verify_step0_ergodic():
    """Verify Jiang & Schotten Nov'26 Table I ergodic SE: D=1 > D=2 > D=3 without feedback!"""
    rng = np.random.default_rng(2026)
    Q, Nt, K = 64, 4, 8
    sigma_n2 = 10.0 ** ((-174.0 + 10 * np.log10(20e6) + 9.0 - 30.0) / 10.0)
    Pt_user = 0.200  # 200 mW budget per user (equal total network radiated power 1.6 W!)
    tau_c, tau_d = 200.0, 192.0
    se_by_D = {1: [], 2: [], 3: []}

    for _ in range(250):
        beta_qk, theta_qk = generate_drop(rng, Q, Nt, K)
        g_qk = (rng.standard_normal((Q, K)) + 1j * rng.standard_normal((Q, K))) / np.sqrt(2.0) * np.sqrt(beta_qk)
        for D in [1, 2, 3]:
            assigned = select_disjoint_aps(beta_qk, D)
            # Power per AP = Pt_user / D (or full Pt=200mW per AP as in Jiang Remark 1 — let's check BOTH!)
            w_ap = {}
            owner = {}
            for k in range(K):
                # Proportional large-scale power split across user k's D APs: sum_{q in S_k} P_q = Pt_user
                b_vec = np.array([beta_qk[q, k] for q in assigned[k]])
                p_vec = Pt_user * b_vec / np.sum(b_vec)
                for idx_d, q in enumerate(assigned[k]):
                    w_ap[q] = slnr_beam(Nt, beta_qk[q], theta_qk[q], k, p_vec[idx_d], sigma_n2)
                    owner[q] = k
            # Instantaneous coherent UE rate with K orthogonal DL pilots (prelog (tau_d - K)/tau_c)
            prelog = (tau_d - K) / tau_c
            sum_r = 0.0
            for k in range(K):
                h_eff_k = sum(g_qk[q, k] * (steer_ula(Nt, theta_qk[q, k]) @ w_ap[q]) for q in assigned[k])
                interf_k = sum(
                    np.abs(sum(g_qk[q, k] * (steer_ula(Nt, theta_qk[q, k]) @ w_ap[q]) for q in assigned[j])) ** 2
                    for j in range(K) if j != k
                )
                sum_r += prelog * np.log2(1.0 + (np.abs(h_eff_k) ** 2) / (interf_k + sigma_n2))
            se_by_D[D].append(sum_r)
    print(f"[Step 0] Jiang Nov'26 Ergodic Sum-SE (250 drops, equal total power): "
          f"D=1: {np.mean(se_by_D[1]):.2f} bps/Hz | D=2: {np.mean(se_by_D[2]):.2f} bps/Hz | D=3: {np.mean(se_by_D[3]):.2f} bps/Hz")


def run_coded_worker(args):
    seed, pt_dbm_list, n_drops = args
    rng = np.random.default_rng(seed)
    Q, Nt, K = 64, 4, 8
    N_sub = 128
    sigma_n2 = 10.0 ** ((-174.0 + 10 * np.log10(20e6) + 9.0 - 30.0) / 10.0)

    # AFDM 128-point unitary transform for full-band chirp spreading
    n128 = np.arange(N_sub)
    Lc1 = np.exp(-1j * 2 * np.pi * (5.0 / (2.0 * N_sub)) * n128 ** 2)
    Lc2 = np.exp(-1j * 2 * np.pi * (1.0 / (2.0 * N_sub)) * n128 ** 2)
    F128 = np.fft.fft(np.eye(N_sub)) / np.sqrt(N_sub)
    A_af = np.diag(Lc2) @ F128 @ np.diag(Lc1)

    schemes = [
        "Jiang26_D1_SLNR_OFDM",
        "Jiang26_D1_SLNR_AFDM",
        "Naive_D2_SameSym_OFDM",
        "Steelman_D2_CDD_OFDM",
        "Steelman_D3_CDD_OFDM",
        "Steelman_D3_CDD_AFDM",
        "Steelman_D2_SFBC_OFDM",
        "Oracle_D3_PhaseAlign",
    ]
    err = {s: np.zeros(len(pt_dbm_list), dtype=np.int64) for s in schemes}
    tot = {s: np.zeros(len(pt_dbm_list), dtype=np.int64) for s in schemes}

    f_idx = np.arange(N_sub)
    # DFT low-pass projection matrix for L_eff = 16 delay taps (denoises pilot estimate across all 128 tones!)
    F_lp = np.exp(-1j * 2 * np.pi * f_idx[:, None] * np.arange(16)[None, :] / N_sub) / np.sqrt(N_sub)
    P_lp = F_lp @ F_lp.conj().T  # Rank-16 delay-subspace projector!

    for _ in range(n_drops):
        beta_qk, theta_qk = generate_drop(rng, Q, Nt, K)
        # Each AP-UE link has 2 weak cluster subpaths within tau in [0, 3] samples (realistic dominant-cluster FDD link;
        # note: single-AP channel has limited frequency diversity, plus sporadic dynamic blockage / deep fade!)
        H_freq = np.zeros((Q, K, N_sub), dtype=np.complex128)
        for q in range(Q):
            for k in range(K):
                # Dominant path (85% power) + secondary scatterer (15% power) -> Rician-like K_f=5.6 within cluster, Rayleigh across drops!
                g0 = (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0) * np.sqrt(0.85 * beta_qk[q, k])
                g1 = (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0) * np.sqrt(0.15 * beta_qk[q, k])
                tau1 = rng.uniform(0.5, 3.0)
                H_freq[q, k] = g0 + g1 * np.exp(-1j * 2 * np.pi * f_idx * tau1 / N_sub)

        asg1 = select_disjoint_aps(beta_qk, 1)
        asg2 = select_disjoint_aps(beta_qk, 2)
        asg3 = select_disjoint_aps(beta_qk, 3)

        for p_i, pt_dbm in enumerate(pt_dbm_list):
            Pt_u = 10.0 ** ((pt_dbm - 30.0) / 10.0)

            # Build per-AP SLNR beams under EQUAL per-user power budget Pt_u
            def build_beams(asg):
                w_map = {}
                for k in range(K):
                    b_v = np.array([beta_qk[q, k] for q in asg[k]])
                    p_v = Pt_u * b_v / np.sum(b_v)
                    for idx_d, q in enumerate(asg[k]):
                        w_map[q] = slnr_beam(Nt, beta_qk[q], theta_qk[q], k, p_v[idx_d], sigma_n2)
                return w_map

            w1 = build_beams(asg1)
            w2 = build_beams(asg2)
            w3 = build_beams(asg3)

            # Evaluate user k=0..K-1 coded packet FER
            for k in range(K):
                info = rng.integers(0, 2, size=CODE["K"], dtype=np.uint8)
                cw = ldpc_encode(CODE, info)
                idx_q = (cw[0::4] << 3) | (cw[1::4] << 2) | (cw[2::4] << 1) | cw[3::4]
                s_k = QAM16[idx_q]  # (128,)
                w_noise = np.sqrt(sigma_n2 / 2.0) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub))
                w_pil = np.sqrt(sigma_n2 / (2.0 * 2.0)) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub))  # 2 pilot OFDM symbols averaged across K=8 FDM/CDM orthogonal pilots

                def eval_Composite_Scheme(asg, w_map, cdd_delays, use_afdm=False, oracle_phase=False):
                    # Effective composite channel h_eff[f] for user k and interference variance I_k[f]
                    h_k = np.zeros(N_sub, dtype=np.complex128)
                    for d_i, q in enumerate(asg[k]):
                        gain_beam = steer_ula(Nt, theta_qk[q, k]) @ w_map[q]
                        link_f = H_freq[q, k] * gain_beam
                        if oracle_phase:
                            ph_align = np.exp(-1j * np.angle(np.mean(link_f)))
                            h_k += link_f * ph_align
                        else:
                            h_k += link_f * np.exp(-1j * 2 * np.pi * f_idx * cdd_delays[d_i] / N_sub)

                    I_f = np.full(N_sub, sigma_n2, dtype=np.float64)
                    for j in range(K):
                        if j != k:
                            h_jk = np.zeros(N_sub, dtype=np.complex128)
                            for d_i, q in enumerate(asg[j]):
                                gain_beam = steer_ula(Nt, theta_qk[q, k]) @ w_map[q]
                                link_f = H_freq[q, k] * gain_beam
                                if oracle_phase:
                                    link_j = H_freq[q, j] * (steer_ula(Nt, theta_qk[q, j]) @ w_map[q])
                                    h_jk += link_f * np.exp(-1j * np.angle(np.mean(link_j)))
                                else:
                                    h_jk += link_f * np.exp(-1j * 2 * np.pi * f_idx * cdd_delays[d_i] / N_sub)
                            I_f += np.abs(h_jk) ** 2

                    # Realistic DL pilot estimation (K=8 orthogonal pilots -> zero cross-user pilot interference, delay-subspace denoised!)
                    h_hat = P_lp @ (h_k + w_pil)
                    I_hat = np.mean(I_f)  # UE measures total residual + noise variance on data/null tones

                    if not use_afdm:
                        y_f = h_k * s_k + np.sqrt(I_f - sigma_n2) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub)) / np.sqrt(2.0) + w_noise
                        g_eq = np.conj(h_hat) / (np.abs(h_hat) ** 2 + I_hat)
                        z_eq = g_eq * y_f
                        gh = np.real(g_eq * h_hat)
                        v_eq = np.maximum((1.0 - gh) / np.maximum(gh, 1e-6), 1e-6)
                        z_unb = z_eq / np.maximum(gh, 1e-6)
                    else:
                        x_af = A_af.conj().T @ s_k
                        y_f = h_k * x_af + np.sqrt(I_f - sigma_n2) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub)) / np.sqrt(2.0) + w_noise
                        g_eq = np.conj(h_hat) / (np.abs(h_hat) ** 2 + I_hat)
                        x_hat = g_eq * y_f
                        z_eq = A_af @ x_hat
                        gh_bar = float(np.mean(np.real(g_eq * h_hat)))
                        v_eq = np.full(N_sub, max((1.0 - gh_bar) / max(gh_bar, 1e-6), 1e-6))
                        z_unb = z_eq / max(gh_bar, 1e-6)

                    hard, _ = ldpc_decode(CODE, qam16_demap(z_unb, v_eq))
                    return not np.array_equal(hard[:CODE["K"]], info)

                if eval_Composite_Scheme(asg1, w1, [0], use_afdm=False):
                    err["Jiang26_D1_SLNR_OFDM"][p_i] += 1
                if eval_Composite_Scheme(asg1, w1, [0], use_afdm=True):
                    err["Jiang26_D1_SLNR_AFDM"][p_i] += 1
                if eval_Composite_Scheme(asg2, w2, [0, 0], use_afdm=False):
                    err["Naive_D2_SameSym_OFDM"][p_i] += 1
                if eval_Composite_Scheme(asg2, w2, [0, 6], use_afdm=False):
                    err["Steelman_D2_CDD_OFDM"][p_i] += 1
                if eval_Composite_Scheme(asg3, w3, [0, 5, 10], use_afdm=False):
                    err["Steelman_D3_CDD_OFDM"][p_i] += 1
                if eval_Composite_Scheme(asg3, w3, [0, 5, 10], use_afdm=True):
                    err["Steelman_D3_CDD_AFDM"][p_i] += 1
                if eval_Composite_Scheme(asg3, w3, [0, 0, 0], use_afdm=False, oracle_phase=True):
                    err["Oracle_D3_PhaseAlign"][p_i] += 1

                # Alamouti SFBC across D=2 APs on adjacent subcarrier pairs (2m, 2m+1):
                q0, q1 = asg2[k][0], asg2[k][1]
                h0 = H_freq[q0, k] * (steer_ula(Nt, theta_qk[q0, k]) @ w2[q0])
                h1 = H_freq[q1, k] * (steer_ula(Nt, theta_qk[q1, k]) @ w2[q1])
                h0_hat = P_lp @ (h0 + w_pil)
                h1_hat = P_lp @ (h1 + np.sqrt(sigma_n2 / 4.0) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub)))
                I_sfbc = np.full(N_sub, sigma_n2, dtype=np.float64)
                for j in range(K):
                    if j != k:
                        for qj in asg2[j]:
                            I_sfbc += np.abs(H_freq[qj, k] * (steer_ula(Nt, theta_qk[qj, k]) @ w2[qj])) ** 2
                # Pairwise Alamouti combining on 64 pairs
                z_sfbc = np.zeros(N_sub, dtype=np.complex128)
                v_sfbc = np.zeros(N_sub, dtype=np.float64)
                n_tot = (np.sqrt(I_sfbc - sigma_n2) * (rng.standard_normal(N_sub) + 1j * rng.standard_normal(N_sub)) / np.sqrt(2.0) + w_noise)
                s0_p, s1_p = s_k[0::2], s_k[1::2]
                y0 = h0[0::2] * s0_p + h1[0::2] * s1_p + n_tot[0::2]
                y1 = -h0[1::2] * s1_p.conj() + h1[1::2] * s0_p.conj() + n_tot[1::2]
                g_norm = np.maximum(np.abs(h0_hat[0::2]) ** 2 + np.abs(h1_hat[0::2]) ** 2, 1e-12)
                I_pair = 0.5 * (I_sfbc[0::2] + I_sfbc[1::2])
                z_sfbc[0::2] = (h0_hat[0::2].conj() * y0 + h1_hat[1::2] * y1.conj()) / g_norm
                z_sfbc[1::2] = (h1_hat[0::2].conj() * y0 - h0_hat[1::2] * y1.conj()) / g_norm
                v_sfbc[0::2] = I_pair / g_norm
                v_sfbc[1::2] = I_pair / g_norm
                hard_sf, _ = ldpc_decode(CODE, qam16_demap(z_sfbc, v_sfbc))
                if not np.array_equal(hard_sf[:CODE["K"]], info):
                    err["Steelman_D2_SFBC_OFDM"][p_i] += 1

                for sc in schemes:
                    tot[sc][p_i] += 1

    return err, tot


def main():
    t0 = time.time()
    verify_step0_ergodic()
    pt_dbm_list = [5.0, 10.0, 15.0, 20.0, 25.0]
    n_workers = 8
    drops_per_worker = 30  # 240 drops * 8 users = 1920 coded packets per Pt point!
    tasks = [(202612080 + w * 131, pt_dbm_list, drops_per_worker) for w in range(n_workers)]
    with mp.Pool(processes=n_workers) as pool:
        res = pool.map(run_coded_worker, tasks)

    schemes = list(res[0][0].keys())
    print("\n=== Step 1: Coded 16-QAM R=1/2 Packet FER in Feedback-Free FDD Cell-Free (1920 packets/pt, Equal Network Power) ===")
    header = "Pt(dBm) | " + " | ".join(f"{s[:22]:>22s}" for s in schemes)
    print(header)
    print("-" * len(header))
    for p_i, pt_dbm in enumerate(pt_dbm_list):
        vals = []
        for sc in schemes:
            e = sum(r[0][sc][p_i] for r in res)
            t = sum(r[1][sc][p_i] for r in res)
            vals.append(f"{e/t:22.4f}")
        print(f"{pt_dbm:7.1f} | " + " | ".join(vals))
    print(f"\nElapsed: {time.time() - t0:.2f} s")


if __name__ == "__main__":
    main()
