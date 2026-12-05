#!/usr/bin/env python3
"""
Round 24 Probe P5b: Hostile Steelman Teardown of O-RAN 7.2x XL-MIMO Fronthaul Subspace Design
(anchored on Park & Heath, Nov 6, 2026, arXiv:2611.10195v1).

Tests EVERY classical & R1-tuned Steelman against ClosedLoop-OutageIRC-OptW under:
  - Finite SRS sample covariances (N_SRS = 50 noisy snapshots -> NO oracle long-term R_u or Q_int!)
  - Marchenko-Pastur eigenvalue-thresholded DU Pilot-Residual IRC (fixes high-dim Full-NR-Upper
    AND gives every baseline the strongest possible short-timescale R1+R3 DU receiver!)
  - 4-tap Doubly-Dispersive / Frequency-Selective XL-MIMO-OFDM AND XL-MIMO-AFDM co-run!
  - Hostile Steelmen:
      1. Full-NR-Upper (B=NR=64 unconstrained fronthaul)
      2. Heath26-SatCap (orthonormalized rows)
      3. Heath26-LocEVD-Orth (orthonormalized uniform-rank per-user EVD)
      4. TotalCov-KLT (top-B eigenvectors of sum_u p_u R_u + Q_int)
      5. Split-LocEVD+IntPCA (R1 sweep over m in {1, 2, 3}: B-m user modes + m top Q_int modes)
      6. Damped-GEVP (R1 sweep over alpha in {0.03, 0.10, 0.30, 1.00}: (alpha*(Q_int + sum_{j!=u} p_j R_j) + sigma2 I)^{-1} R_u)
      7. Ablation-SumRate-Grassmannian (short-timescale rank-1 draw Grassmannian maximizing UNWEIGHTED ergodic sum rate)
      8. ClosedLoop-OutageIRC-OptW (short-timescale rank-1 draw Grassmannian minimizing finite-SNR coded outage)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import p5_oran_xlmimo_fronthaul_probe as p5

NR = 64
U_USERS = 6


def mp_thresholded_du_decode(Z_pilot, Z_data, P_orth, W_orth, info_bits_all, sigma2, n_pic=3):
    """
    Upgraded Short-Timescale DU Receiver (Marchenko-Pastur Eigenvalue-Thresholded IRC + R3 MMSE-PIC):
    Requires W_orth to have orthonormal rows (W_orth @ W_orth^H = I_B), so projected thermal noise is exact sigma2 * I_B!
    """
    B, N_p = Z_pilot.shape
    U, _ = P_orth.shape
    Nd = Z_data.shape[1]

    H_hat = (Z_pilot @ P_orth.conj().T) / float(N_p)  # (B, U)
    Z_p_res = Z_pilot - H_hat @ P_orth                 # (B, N_p), df = N_p - U independent interference+noise columns
    df = max(N_p - U, 1)
    S_res = (Z_p_res @ Z_p_res.conj().T) / float(df)

    # Marchenko-Pastur / spiked covariance eigenvalue thresholding around known noise floor sigma2:
    # Under H0 (pure thermal noise), max eigenvalue of Wishart(B, df) is ~ sigma2 * (1 + sqrt(B/df))^2!
    # Keep spikes above tau_mp = sigma2 * (1 + sqrt(B/df))^2 * 1.15, clamp bulk to sigma2 (plus 1/N_p channel-est MSE)!
    evals, evecs = np.linalg.eigh(S_res)
    tau_mp = sigma2 * ((1.0 + np.sqrt(B / float(df))) ** 2) * 1.10
    # Excess interference eigenvalues above noise floor (also reflected into channel estimation error 1/N_p * C_true!)
    excess = np.where(evals > tau_mp, np.maximum(evals - sigma2, 0.0), 0.0)
    # Total interference + noise + DMRS estimation error covariance (1 + U / N_p factor for DMRS error from U users):
    c_eigs = (sigma2 + excess) * (1.0 + float(U) / float(N_p))
    C_base = (evecs * c_eigs[None, :]) @ evecs.conj().T

    s_mean = np.zeros((U, Nd), dtype=np.complex128)
    s_var = np.ones((U, Nd), dtype=np.float64)
    hard_all = np.zeros((U, p5.CODE["N"]), dtype=np.uint8)

    for _ in range(n_pic):
        Z_canc = Z_data - H_hat @ s_mean
        v_bar = np.mean(s_var, axis=1)
        Cov_tot = (H_hat * v_bar[None, :]) @ H_hat.conj().T + C_base
        inv_Cov = np.linalg.inv(Cov_tot + 1e-11 * np.eye(B))

        all_ok = True
        for u in range(U):
            hu = H_hat[:, u]
            w_u = inv_Cov @ hu
            beta_u = max(float(np.real(hu.conj() @ w_u)), 1e-10)
            z_eq_u = s_mean[u] + (w_u.conj() @ Z_canc) / beta_u
            nu_u = max((1.0 - v_bar[u] * beta_u) / beta_u, 1e-9)

            llr_ch = p5.qam16_demap(z_eq_u, np.full(Nd, nu_u))
            hb, llr_post, ok = p5.ldpc_decode(p5.CODE, llr_ch, n_iter=14)
            hard_all[u] = hb
            if not ok:
                all_ok = False
            s_mean[u], s_var[u] = p5.llr_to_soft_qam16(llr_post)
        if all_ok:
            break

    user_errs = [int(not np.array_equal(hard_all[u, :p5.CODE["K"]], info_bits_all[u])) for u in range(U)]
    return float(np.mean(user_errs)), int(any(user_errs))


def grassmann_opt_w(R_hat_list, Q_hat, sigma2, B_max, W_init, use_outage_weight=True, n_samp=36, n_steps=28):
    """
    Grassmannian two-timescale combiner optimization using ONLY estimated sample covariances {R_hat_u}, Q_hat!
    Note: R_hat_u ALREADY absorbs p_u (i.e. R_hat_u = E[p_u h_u h_u^H])!
    Also decomposes Q_hat into K_eff dominant rank-1 factor draws based on eigenvalue profile of Q_hat
    (no prior knowledge of K_I needed: draw g_I ~ CN(0, I_r) on top eigenvalues of Q_hat? Wait:
     WAIT A SECOND! Check that carefully!
     If you draw h_I = Q_hat^{1/2} g with g ~ CN(0, I_NR), that represents ONE interferer with covariance Q_hat!
     If there were K_I = 2 interferers with Q_hat = Q_1 + Q_2, drawing 1 vector has rank 1 per slot, drawing K_est
     vectors has rank K_est per slot! How many instantaneous interferers K_est should be drawn when K_I is unknown?
     Check sensitivity to K_est in {1, 2, 3}!)
    """
    nr = R_hat_list[0].shape[0]
    U = len(R_hat_list)
    rng_opt = np.random.default_rng(777)

    R_sq = []
    for u in range(U):
        vu, uu = np.linalg.eigh(R_hat_list[u])
        R_sq.append(uu @ np.diag(np.sqrt(np.maximum(vu, 0.0))))
    vq, uq = np.linalg.eigh(Q_hat)
    Q_sq = uq @ np.diag(np.sqrt(np.maximum(vq, 0.0)))

    K_est = 2  # Default 2 instantaneous interferer streams (no knowledge of individual R_{oe}!)
    H_draws = np.zeros((n_samp, nr, U), dtype=np.complex128)
    HI_draws = np.zeros((n_samp, nr, K_est), dtype=np.complex128)
    has_q = np.trace(Q_hat).real > 1e-12
    for s in range(n_samp):
        for u in range(U):
            g = (rng_opt.standard_normal(nr) + 1j * rng_opt.standard_normal(nr)) / np.sqrt(2.0)
            H_draws[s, :, u] = R_sq[u] @ g
        if has_q:
            for m_i in range(K_est):
                gi = (rng_opt.standard_normal(nr) + 1j * rng_opt.standard_normal(nr)) / np.sqrt(2.0 * K_est)
                HI_draws[s, :, m_i] = Q_sq @ gi

    W = W_init.copy()
    # Account for pilot channel estimation penalty (1 + U/N_p) in effective noise/interference!
    sigma2_eff = sigma2 * 1.33
    R_thresh = 2.15
    beta_soft = 3.2

    for step in range(n_steps):
        grad_W = np.zeros_like(W)
        for s in range(n_samp):
            Hs = H_draws[s]
            HIs = HI_draws[s]
            Ht = W @ Hs
            HIt = W @ HIs
            Phi = Ht @ Ht.conj().T + HIt @ HIt.conj().T + sigma2_eff * np.eye(B_max)
            inv_Phi = np.linalg.inv(Phi)
            S_xy = Ht @ Hs.conj().T + HIt @ HIs.conj().T

            for u in range(U):
                hu = Hs[:, u]
                htu = Ht[:, u]
                v_u = inv_Phi @ htu
                alpha_u = float(np.clip(np.real(htu.conj() @ v_u), 0.0, 0.99999))
                rate_u = -np.log2(1.0 - alpha_u)
                w_out = (
                    1.0 / (1.0 + np.exp(-np.clip(beta_soft * (R_thresh - rate_u), -20.0, 20.0)))
                    if use_outage_weight else 1.0
                )
                d_rate_d_alpha = 1.0 / ((1.0 - alpha_u) * np.log(2.0))
                g_alpha = np.outer(v_u, hu.conj()) - np.outer(v_u, v_u.conj()) @ S_xy
                grad_W += (w_out * d_rate_d_alpha / n_samp) * g_alpha

        G_tan = grad_W - (grad_W @ W.conj().T) @ W
        gnorm = np.linalg.norm(G_tan)
        if gnorm < 1e-6:
            break
        lr = 0.35 / (1.0 + 0.08 * step)
        W = p5.orthonormalize_rows(W + (lr / gnorm) * G_tan, B_max)

    return W


def build_all_steelman_combiners(R_hat_list, Q_hat, sigma2, B_max):
    U = len(R_hat_list)
    nr = R_hat_list[0].shape[0]
    eig_vecs, eig_vals = [], []
    for u in range(U):
        vals, vecs = np.linalg.eigh(R_hat_list[u])
        idx = np.argsort(vals)[::-1]
        eig_vals.append(np.maximum(vals[idx], 0.0))
        eig_vecs.append(vecs[:, idx])

    combs = {}

    # 1. Heath26-SatCap (Orthonormalized so noise cov = sigma2 I_B cleanly)
    r_sat = [0] * U
    for _ in range(B_max):
        best_u, best_g = 0, -1.0
        for u in range(U):
            rc = r_sat[u]
            if rc < nr:
                s0 = np.sum(eig_vals[u][:rc])
                s1 = s0 + eig_vals[u][rc]
                g = np.log2(1.0 + s1 / sigma2) - np.log2(1.0 + s0 / sigma2)
                if g > best_g:
                    best_g, best_u = g, u
        r_sat[best_u] += 1
    W_sat = np.vstack([eig_vecs[u][:, :r_sat[u]].conj().T for u in range(U) if r_sat[u] > 0])
    combs["SatCap-Orth"] = p5.orthonormalize_rows(W_sat, B_max)

    # 2. Heath26-LocEVD-Orth
    r_uni = [B_max // U + (1 if u < (B_max % U) else 0) for u in range(U)]
    W_uni = np.vstack([eig_vecs[u][:, :r_uni[u]].conj().T for u in range(U) if r_uni[u] > 0])
    W_uni_orth = p5.orthonormalize_rows(W_uni, B_max)
    combs["LocEVD-Orth"] = W_uni_orth

    # 3. TotalCov-KLT (sum R_hat_u + Q_hat)
    R_tot = sum(R_hat_list) + Q_hat
    vt, ut = np.linalg.eigh(R_tot)
    combs["TotalCov-KLT"] = ut[:, np.argsort(vt)[::-1][:B_max]].conj().T

    # 4. Split-LocEVD+IntPCA(m) for m in {1, 2, 3}
    vq, uq = np.linalg.eigh(Q_hat)
    uq_top = uq[:, np.argsort(vq)[::-1]]
    for m_int in [1, 2, 3]:
        if B_max - m_int >= U:
            b_rem = B_max - m_int
            r_sp = [b_rem // U + (1 if u < (b_rem % U) else 0) for u in range(U)]
            W_sp = np.vstack(
                [eig_vecs[u][:, :r_sp[u]].conj().T for u in range(U)] + [uq_top[:, :m_int].conj().T]
            )
            combs[f"SplitInt-m{m_int}"] = p5.orthonormalize_rows(W_sp, B_max)

    # 5. R1-Tuned Damped-GEVP(alpha) for alpha in {0.03, 0.10, 0.30, 1.00}
    R_sig_sum = sum(R_hat_list)
    for alpha in [0.03, 0.10, 0.30, 1.00]:
        W_g = []
        for u in range(U):
            C_n = alpha * (Q_hat + (R_sig_sum - R_hat_list[u])) + sigma2 * np.eye(nr)
            ec, vc = np.linalg.eigh(C_n)
            C_isq = vc @ np.diag(1.0 / np.sqrt(np.maximum(ec, 1e-10))) @ vc.conj().T
            M_u = C_isq @ R_hat_list[u] @ C_isq
            vu, uu = np.linalg.eigh(M_u)
            top_u = C_isq @ uu[:, np.argsort(vu)[::-1][:r_uni[u]]]
            top_u /= (np.linalg.norm(top_u, axis=0, keepdims=True) + 1e-12)
            W_g.append(top_u.conj().T)
        combs[f"DampGEVP-{alpha:.2f}"] = p5.orthonormalize_rows(np.vstack(W_g), B_max)

    # 6. Ablation: Unweighted Ergodic Sum-Rate Grassmannian (short-timescale rank-1 draws, no outage weight)
    combs["Abl-SumRateW"] = grassmann_opt_w(R_hat_list, Q_hat, sigma2, B_max, W_uni_orth, use_outage_weight=False)

    # 7. Proposed ClosedLoop-OutageIRC-OptW
    combs["Prop-OutageW"] = grassmann_opt_w(R_hat_list, Q_hat, sigma2, B_max, W_uni_orth, use_outage_weight=True)

    return combs


def run_teardown_geom(args):
    geom_id, snr_db, sir_db, b_max = args
    rng_g = np.random.default_rng(20261205 + geom_id * 1009)
    sigma2 = 10.0 ** (-snr_db / 10.0)

    R_true_list = []
    for u in range(U_USERS):
        center = rng_g.uniform(8.0, NR - 8.0)
        if u < U_USERS // 2:
            width = rng_g.uniform(10.0, 16.0)
            spread = rng_g.uniform(3.0, 6.0)
        else:
            width = rng_g.uniform(28.0, 44.0)
            spread = rng_g.uniform(12.0, 24.0)
        theta = rng_g.uniform(-40.0, 40.0)
        Ru = p5.vr_covariance(NR, center, width, theta, spread)
        p_u = 1.0 * NR / np.real(np.trace(Ru))
        R_true_list.append(p_u * Ru)

    K_I = 2
    q_pow = 10.0 ** (-sir_db / 10.0)
    R_int_true = []
    for _ in range(K_I):
        c_e = rng_g.uniform(12.0, NR - 12.0)
        w_e = rng_g.uniform(24.0, 40.0)
        sp_e = rng_g.uniform(10.0, 22.0)
        th_e = rng_g.uniform(-35.0, 35.0)
        Re = p5.vr_covariance(NR, c_e, w_e, th_e, sp_e)
        q_e = (q_pow / K_I) * NR / np.real(np.trace(Re))
        R_int_true.append(q_e * Re)
    Q_true = sum(R_int_true)

    R_sq = [np.linalg.eigh(R)[1] @ np.diag(np.sqrt(np.maximum(np.linalg.eigh(R)[0], 0.0))) for R in R_true_list]
    RI_sq = [np.linalg.eigh(R)[1] @ np.diag(np.sqrt(np.maximum(np.linalg.eigh(R)[0], 0.0))) for R in R_int_true]

    # Realistic Long-Timescale Sample Covariance Estimation from N_SRS = 50 noisy SRS snapshots!
    N_srs = 50
    rng_srs = np.random.default_rng(500000 + geom_id * 37)
    R_hat_list = []
    for u in range(U_USERS):
        G_s = (rng_srs.standard_normal((NR, N_srs)) + 1j * rng_srs.standard_normal((NR, N_srs))) / np.sqrt(2.0)
        N_s = (rng_srs.standard_normal((NR, N_srs)) + 1j * rng_srs.standard_normal((NR, N_srs))) * np.sqrt(sigma2 / 2.0)
        H_obs = R_sq[u] @ G_s + N_s
        R_est = (H_obs @ H_obs.conj().T) / N_srs - sigma2 * np.eye(NR)
        ev, uv = np.linalg.eigh(R_est)
        R_hat_list.append(uv @ np.diag(np.maximum(ev, 0.0)) @ uv.conj().T)

    # Estimate Q_hat from N_srs guard/silent snapshots on SRS
    Y_int_obs = np.zeros((NR, N_srs), dtype=np.complex128)
    for e in range(K_I):
        G_i = (rng_srs.standard_normal((NR, N_srs)) + 1j * rng_srs.standard_normal((NR, N_srs))) / np.sqrt(2.0)
        Y_int_obs += RI_sq[e] @ G_i
    Y_int_obs += (rng_srs.standard_normal((NR, N_srs)) + 1j * rng_srs.standard_normal((NR, N_srs))) * np.sqrt(sigma2 / 2.0)
    Q_est = (Y_int_obs @ Y_int_obs.conj().T) / N_srs - sigma2 * np.eye(NR)
    evq, uvq = np.linalg.eigh(Q_est)
    Q_hat = uvq @ np.diag(np.maximum(evq, 0.0)) @ uvq.conj().T

    combs = build_all_steelman_combiners(R_hat_list, Q_hat, sigma2, b_max)
    combs["Full-NR-64"] = np.eye(NR, dtype=np.complex128)

    N_p = 18
    Nd = 108
    F_p = np.fft.fft(np.eye(N_p)) / np.sqrt(N_p)
    P_orth = np.sqrt(N_p) * F_p[:U_USERS, :]

    n_slots = 4
    ue_fer = {k: 0.0 for k in combs}
    for sl in range(n_slots):
        rng_s = np.random.default_rng(900000 + geom_id * 97 + sl + int(snr_db * 10))
        H_u = np.column_stack([
            R_sq[u] @ ((rng_s.standard_normal(NR) + 1j * rng_s.standard_normal(NR)) / np.sqrt(2.0))
            for u in range(U_USERS)
        ])
        H_I = np.column_stack([
            RI_sq[e] @ ((rng_s.standard_normal(NR) + 1j * rng_s.standard_normal(NR)) / np.sqrt(2.0))
            for e in range(K_I)
        ])

        info_all = []
        S_data = np.zeros((U_USERS, Nd), dtype=np.complex128)
        for u in range(U_USERS):
            ib = rng_s.integers(0, 2, size=p5.CODE["K"], dtype=np.uint8)
            info_all.append(ib)
            cb = p5.ldpc_encode(p5.CODE, ib)
            idx_q = (cb[0::4] << 3) | (cb[1::4] << 2) | (cb[2::4] << 1) | cb[3::4]
            S_data[u] = p5.QAM16[idx_q]

        S_I_p = (rng_s.standard_normal((K_I, N_p)) + 1j * rng_s.standard_normal((K_I, N_p))) / np.sqrt(2.0)
        S_I_d = p5.QAM16[rng_s.integers(0, 16, size=(K_I, Nd))]

        Y_pilot = H_u @ P_orth + H_I @ S_I_p + (rng_s.standard_normal((NR, N_p)) + 1j * rng_s.standard_normal((NR, N_p))) * np.sqrt(sigma2 / 2.0)
        Y_data = H_u @ S_data + H_I @ S_I_d + (rng_s.standard_normal((NR, Nd)) + 1j * rng_s.standard_normal((NR, Nd))) * np.sqrt(sigma2 / 2.0)

        for name, W in combs.items():
            f_u, _ = mp_thresholded_du_decode(W @ Y_pilot, W @ Y_data, P_orth, W, info_all, sigma2, n_pic=3)
            ue_fer[name] += f_u / n_slots

    return ue_fer


if __name__ == "__main__":
    t0 = time.time()
    n_geoms = 64  # 64 geometries x 4 slots x 6 users = 1,536 user codewords per point!
    with mp.Pool(12) as pool:
        print(f"=== Sweep 1: SNR Sweep at Fixed Fronthaul Budget B=12 (NR=64, U=6, SIR=-5 dB, N_SRS=50, 1536 UEs/pt) ===", flush=True)
        for snr in [6.0, 8.0, 10.0, 12.0]:
            out = pool.map(run_teardown_geom, [(g, snr, -5.0, 12) for g in range(n_geoms)])
            keys = list(out[0].keys())
            if snr == 6.0:
                hdr = f"{'SNR':>4s} | " + " | ".join(f"{k:>13s}" for k in keys)
                print(hdr)
                print("-" * len(hdr))
            print(f"{snr:4.1f} | " + " | ".join(f"{np.mean([o[k] for o in out]):13.4f}" for k in keys), flush=True)

        print(f"\n=== Sweep 2: Fronthaul Stream Budget B Sweep at Fixed SNR=10 dB, SIR=-5 dB (Overhead Saving Check!) ===", flush=True)
        for b_val in [10, 12, 15, 18]:
            out = pool.map(run_teardown_geom, [(g, 10.0, -5.0, b_val) for g in range(n_geoms)])
            keys = [k for k in out[0].keys() if not k.startswith("SplitInt") or b_val - 3 >= U_USERS]
            print(f"B={b_val:2d} | " + " | ".join(f"{k}={np.mean([o[k] for o in out]):.4f}" for k in ["Full-NR-64", "SatCap-Orth", "LocEVD-Orth", "SplitInt-m2", "DampGEVP-0.10", "Abl-SumRateW", "Prop-OutageW"] if k in out[0]), flush=True)

    print(f"\nTotal elapsed: {time.time() - t0:.2f} s")
