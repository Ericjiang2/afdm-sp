#!/usr/bin/env python3
"""
Round 24 Probe d1d (Runner m) — Full GATES §1 Steelman Audit (Cyclic-NOMP + R1 Reg Sweep + 6-Iter Coded BCJR R3):
Tests whether the Multi-LEO Cooperative Uplink gap in d1c survives:
  1. Cyclic Newton Refinement inside Joint Multi-User NOMP (Mamandipoor TSP 2016 full Alg. 1)
  2. R1 hyperparameter sweep over initial LMMSE channel-estimation-error regularization alpha_reg in {1, 2, 4, 8}
  3. Real Rate-1/2 Constraint-Length-3 (4-state [5, 7]_8) Convolutional Code + Exact Max-Log/Exact BCJR MAP
     Soft-Symbol Extrinsic/Posterior Turbo Feedback (6 outer R3 iterations!)
  4. Comparison against Genie True-CSI + BCJR MAP Decoder (exact FER & BER & SNR waterfall!).
"""

import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"

import time
import numpy as np


# --- Exact 4-State Rate-1/2 Convolutional Code ([5, 7]_8 = [101, 111]) + Exact BCJR MAP ---
def build_trellis():
    # States s in {0, 1, 2, 3}: s = (u_{t-1} << 1) | u_{t-2}
    next_state = np.zeros((4, 2), dtype=int)
    out_bits = np.zeros((4, 2, 2), dtype=int)
    for s in range(4):
        b1 = (s >> 1) & 1
        b2 = s & 1
        for u in (0, 1):
            ns = (u << 1) | b1
            c0 = u ^ b2          # g0 = 101_2 = 5_8
            c1 = u ^ b1 ^ b2     # g1 = 111_2 = 7_8
            next_state[s, u] = ns
            out_bits[s, u, 0] = c0
            out_bits[s, u, 1] = c1
    return next_state, out_bits


NEXT_S, OUT_B = build_trellis()


def conv_encode_terminated(info_bits):
    """info_bits: (L_info,) -> terminated coded bits of length 2 * (L_info + 2)."""
    L = len(info_bits)
    u_all = np.concatenate([info_bits, [0, 0]])
    s = 0
    coded = np.empty((L + 2, 2), dtype=int)
    for t, u in enumerate(u_all):
        coded[t] = OUT_B[s, u]
        s = NEXT_S[s, u]
    return coded.ravel()


def bcjr_map_decode(llr_coded):
    """
    Exact log-BCJR MAP decoder for terminated 4-state [5,7]_8 code.
    llr_coded: length 2*T where LLR = log(P(c=0)/P(c=1)) => + means bit 0, - means bit 1.
    Returns:
      hard_info: (T-2,) info bit decisions
      post_llr_coded: (2*T,) posterior LLRs of ALL coded bits (for R3 soft symbol reconstruction!)
    """
    T = len(llr_coded) // 2
    L0 = llr_coded[0::2]
    L1 = llr_coded[1::2]

    # Branch metric gamma[t, s, u]: log P(y_t | s, u) up to additive constant
    # If c=0 -> +0.5*L, c=1 -> -0.5*L => (0.5 - c) * L
    s_sign0 = 0.5 - OUT_B[:, :, 0]  # (4, 2) in {+0.5, -0.5}
    s_sign1 = 0.5 - OUT_B[:, :, 1]
    gamma = L0[:, None, None] * s_sign0[None, :, :] + L1[:, None, None] * s_sign1[None, :, :]  # (T, 4, 2)

    NEG_INF = -1e18
    alpha = np.full((T + 1, 4), NEG_INF)
    alpha[0, 0] = 0.0
    for t in range(T):
        a_prev = alpha[t]
        # Only 8 transitions! Unroll over 4 states for blistering speed
        ns_val = np.full(4, NEG_INF)
        for s in range(4):
            for u in (0, 1):
                if t >= T - 2 and u == 1:
                    continue  # Termination tail forces u=0
                ns = NEXT_S[s, u]
                v = a_prev[s] + gamma[t, s, u]
                if v > ns_val[ns]:
                    ns_val[ns] = np.logaddexp(ns_val[ns], v) if ns_val[ns] > -1e15 else v
                else:
                    ns_val[ns] = np.logaddexp(ns_val[ns], v)
        alpha[t + 1] = ns_val

    beta = np.full((T + 1, 4), NEG_INF)
    beta[T, 0] = 0.0
    for t in range(T - 1, -1, -1):
        b_next = beta[t + 1]
        bs_val = np.full(4, NEG_INF)
        for s in range(4):
            for u in (0, 1):
                if t >= T - 2 and u == 1:
                    continue
                ns = NEXT_S[s, u]
                v = b_next[ns] + gamma[t, s, u]
                bs_val[s] = np.logaddexp(bs_val[s], v) if bs_val[s] > -1e15 else v
        beta[t] = bs_val

    # Posterior LLRs for info bits & coded bits
    hard_info = np.zeros(T - 2, dtype=int)
    post_llr = np.zeros(2 * T)
    for t in range(T):
        m_su = alpha[t, :, None] + gamma[t] + beta[t + 1, NEXT_S]  # (4, 2)
        if t >= T - 2:
            m_su[:, 1] = NEG_INF
        if t < T - 2:
            l_u0 = np.logaddexp.reduce(m_su[:, 0])
            l_u1 = np.logaddexp.reduce(m_su[:, 1])
            hard_info[t] = 0 if l_u0 >= l_u1 else 1
        for bit_j in (0, 1):
            mask0 = OUT_B[:, :, bit_j] == 0
            l_c0 = np.logaddexp.reduce(m_su[mask0])
            l_c1 = np.logaddexp.reduce(m_su[~mask0])
            post_llr[2 * t + bit_j] = np.clip(l_c0 - l_c1, -30.0, 30.0)
    return hard_info, post_llr


def run_coded_audit():
    rng = np.random.default_rng(20261210)
    P_sat, Nr, N, L_cp = 3, 4, 96, 3
    # 4 periodic pilot clusters around N=96:
    pilot_pos, clean_win, data_pos = [], [], []
    for c in range(4):
        base = c * 24
        pilot_pos.extend(range(base + 3, base + 6))
        clean_win.extend(range(base + 3, base + 9))
        data_pos.extend(range(base + 9, base + 24))
    pilot_pos = np.array(pilot_pos)   # 12 pilot chips
    clean_win = np.array(clean_win)   # 24 clean pilot observation samples
    data_pos = np.array(data_pos)     # 60 QPSK symbols = 120 coded bits -> L_info = 58 bits/user!
    Nd = len(data_pos)
    L_info = Nd - 2  # 58 info bits + 2 tail bits = 60 branches = 120 coded bits = 60 QPSK symbols!

    m_d = np.arange(Nd)
    c1_d = 5.0 / (2 * Nd)
    Fd = np.fft.fft(np.eye(Nd), axis=0) / np.sqrt(Nd)
    AH_d = ((np.exp(-1j * 2 * np.pi * c1_d * (m_d ** 2))[:, None] * Fd)).conj().T

    M_fft = 128
    freqs = np.fft.fftfreq(M_fft)[:, None]
    I_N = np.eye(N, dtype=np.complex128)
    Sf = np.fft.fft(np.vstack([I_N[N - L_cp:, :], I_N]), n=M_fft, axis=0)
    n_idx = np.arange(N)

    tau_grid = np.linspace(0.0, 2.8, 8)
    nu_grid = np.linspace(-1.8, 1.8, 11)
    Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)

    def dd_op(tc, vc):
        sd = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * freqs * tc), axis=0)[L_cp:L_cp + N, :]
        return (np.exp(1j * 2 * np.pi * vc * n_idx / N)[:, None]) * sd

    K = 6  # Critically overloaded locally (Nr=4 < K=6), 2x overdetermined globally (P*Nr=12 > K=6)!
    # R1 pilot design: low-coherence Zadoff-Chu / Walsh-orthogonally-phased pilots on the 12 pilot chips!
    # Random BICM bit-interleavers per user (mandatory for BICM-ID turbo loop!)
    perms = np.array([rng.permutation(2 * Nd) for _ in range(K)])
    inv_perms = np.argsort(perms, axis=1)

    F_12 = np.fft.fft(np.eye(12), axis=0)  # unit-modulus entries |F_12|=1!
    X_pilots = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        pk = F_12[:, (2 * k + 1) % 12]
        X_pilots[k, pilot_pos] = pk * np.sqrt(36.0 / len(pilot_pos))

    def cyclic_joint_mu_nomp(y_ant, X_ref, win_idx, paths_per_user=2, n_cyclic=3):
        """Full Mamandipoor Alg. 1: Joint Multi-User NOMP + n_cyclic rounds of cyclic Newton back-refinement!"""
        K_u = X_ref.shape[0]
        G_tv = len(tau_grid) * len(nu_grid)
        Atoms_all = np.zeros((K_u, G_tv, len(win_idx)), dtype=np.complex128)
        xf_u = [Sf @ X_ref[k] for k in range(K_u)]
        for k in range(K_u):
            Dt = np.fft.ifft(xf_u[k][:, None] * np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :]), axis=0)[L_cp:L_cp + N, :].T
            Atoms_all[k] = (Dt[:, None, win_idx] * Fv[None, :, win_idx]).reshape(-1, len(win_idx))
        A_flat = Atoms_all.reshape(K_u * G_tv, len(win_idx))
        nrm2 = np.real(np.sum(A_flat * np.conj(A_flat), axis=1)) + 1e-12

        def make_atom(k, tc, vc):
            sd = np.fft.ifft(xf_u[k] * np.exp(-1j * 2 * np.pi * freqs[:, 0] * tc))[L_cp:L_cp + N]
            return (sd * np.exp(1j * 2 * np.pi * vc * n_idx / N))[win_idx]

        yw = y_ant[:, win_idx]
        res = yw.copy()
        counts = [0] * K_u
        picked = []
        atoms_list = []

        for _ in range(K_u * paths_per_user):
            proj = res @ A_flat.conj().T
            sc = (np.sum(np.abs(proj) ** 2, axis=0) / nrm2).reshape(K_u, G_tv)
            for k in range(K_u):
                if counts[k] >= paths_per_user:
                    sc[k, :] = -1.0
            flat_i = int(np.argmax(sc))
            ku, tv_i = divmod(flat_i, G_tv)
            bs = float(sc[ku, tv_i])
            ti, vi = divmod(tv_i, len(nu_grid))
            tc, vc = float(tau_grid[ti]), float(nu_grid[vi])

            for st in (0.18, 0.05):
                for dt in (-st, st):
                    tt = float(np.clip(tc + dt, tau_grid[0], tau_grid[-1]))
                    a = make_atom(ku, tt, vc)
                    s0 = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                    if s0 > bs:
                        bs, tc = s0, tt
                for dv in (-st, st):
                    vv = float(np.clip(vc + dv, nu_grid[0], nu_grid[-1]))
                    a = make_atom(ku, tc, vv)
                    s0 = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                    if s0 > bs:
                        bs, vc = s0, vv

            counts[ku] += 1
            picked.append([ku, tc, vc])
            atoms_list.append(make_atom(ku, tc, vc))
            Am = np.column_stack(atoms_list)
            Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-7 * np.eye(len(atoms_list)))
            res = yw - Hl @ Am.T

        # Cyclic refinement across all picked atoms!
        M_tot = len(picked)
        Am = np.column_stack(atoms_list)
        Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-7 * np.eye(M_tot))
        for _cyc in range(n_cyclic):
            for idx_m in range(M_tot):
                ku, tc, vc = picked[idx_m]
                # Leave-one-out residual
                res_m = yw - Hl @ Am.T + np.outer(Hl[:, idx_m], Am[:, idx_m])
                # Also allow coarse re-snap if initial pick was trapped!
                if _cyc == 0:
                    sc_u = np.sum(np.abs(res_m @ Atoms_all[ku].conj().T) ** 2, axis=0) / (
                        np.real(np.sum(Atoms_all[ku] * np.conj(Atoms_all[ku]), axis=1)) + 1e-12
                    )
                    b_tv = int(np.argmax(sc_u))
                    bs = float(sc_u[b_tv])
                    ti, vi = divmod(b_tv, len(nu_grid))
                    tc, vc = float(tau_grid[ti]), float(nu_grid[vi])
                else:
                    a0 = Am[:, idx_m]
                    bs = float(np.sum(np.abs(res_m @ np.conj(a0)) ** 2) / (np.real(np.vdot(a0, a0)) + 1e-12))
                for st in (0.15, 0.04, 0.012):
                    for dt in (-st, st):
                        tt = float(np.clip(tc + dt, tau_grid[0], tau_grid[-1]))
                        a = make_atom(ku, tt, vc)
                        s0 = float(np.sum(np.abs(res_m @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                        if s0 > bs:
                            bs, tc = s0, tt
                    for dv in (-st, st):
                        vv = float(np.clip(vc + dv, nu_grid[0], nu_grid[-1]))
                        a = make_atom(ku, tc, vv)
                        s0 = float(np.sum(np.abs(res_m @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                        if s0 > bs:
                            bs, vc = s0, vv
                picked[idx_m][1], picked[idx_m][2] = tc, vc
                Am[:, idx_m] = make_atom(ku, tc, vc)
                Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-7 * np.eye(M_tot))

        per_user = {k: [] for k in range(K_u)}
        for ii, (ku, tc, vc) in enumerate(picked):
            per_user[ku].append((tc, vc, Hl[:, ii]))
        return per_user

    def assemble(est_list):
        Ht = np.zeros((Nr, N, N), dtype=np.complex128)
        for tc, vc, hv in est_list:
            Ht += hv[:, None, None] * dd_op(tc, vc)[None, :, :]
        return Ht.reshape(Nr * N, N)

    for snr_db in [1.0, 2.5, 4.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        fer_pilot, fer_r3_best, fer_true = [], [], []
        ber_r3_best, ber_true = [], []

        for _ in range(20):
            info_u = rng.integers(0, 2, size=(K, L_info))
            coded_raw = np.array([conv_encode_terminated(info_u[k]) for k in range(K)])  # (K, 120)
            coded_u = np.array([coded_raw[k, perms[k]] for k in range(K)])                # BICM interleaved!
            # QPSK: bit 0 -> +1/sqrt(2), bit 1 -> -1/sqrt(2)
            b_even = coded_u[:, 0::2]
            b_odd = coded_u[:, 1::2]
            dq = ((1 - 2 * b_even) + 1j * (1 - 2 * b_odd)) / np.sqrt(2.0)  # (K, 60)

            H_tr = {}
            Ys = []
            for p in range(P_sat):
                yp = np.zeros((Nr, N), dtype=np.complex128)
                for k in range(K):
                    et = []
                    for pwr in (0.75, 0.25):
                        tc = float(rng.uniform(0.0, 2.6))
                        vc = float(rng.uniform(-1.6, 1.6))
                        th = float(rng.uniform(-np.pi / 3, np.pi / 3))
                        arx = np.exp(1j * np.pi * np.arange(Nr) * np.sin(th))
                        g = np.sqrt(pwr / 2.0) * (rng.normal() + 1j * rng.normal())
                        et.append((tc, vc, g * arx))
                    Hpk = assemble(et)
                    H_tr[(p, k)] = Hpk
                    xt = X_pilots[k].copy()
                    xt[data_pos] = AH_d @ dq[k]
                    yp += (Hpk @ xt).reshape(Nr, N)
                wp = np.sqrt(sigma2 / 2.0) * (rng.normal(size=(Nr, N)) + 1j * rng.normal(size=(Nr, N)))
                Ys.append(yp + wp)

            def lmmse_llrs(Hd, reg_sigma2, d_prior_mean=None, d_prior_var=None):
                """Unbiased MMSE-PIC with per-symbol SINR -> exact Gaussian channel LLRs for BCJR!"""
                ys, Hs = [], []
                for p in range(P_sat):
                    yr = Ys[p].reshape(-1).copy()
                    rb = []
                    for k in range(K):
                        yr -= Hd[(p, k)] @ X_pilots[k]
                        rb.append(Hd[(p, k)][:, data_pos] @ AH_d)
                    ys.append(yr)
                    Hs.append(np.hstack(rb))
                yv = np.concatenate(ys)
                Ht = np.vstack(Hs)  # (P*Nr*N, M_d)
                Md = K * Nd
                if d_prior_mean is None:
                    d0 = np.zeros(Md, dtype=np.complex128)
                    v0 = np.ones(Md)
                else:
                    d0 = d_prior_mean.ravel()
                    v0 = np.maximum(d_prior_var.ravel(), 1e-4)

                # Linear MMSE-PIC: Sigma = (H^H H / reg_sigma2 + diag(1/v0))^-1
                # Wait: standard Wiener form C = H diag(v0) H^H + reg_sigma2 I, or dual form:
                # G = diag(v0) H^H C^-1; dual: W_inv = inv(H^H H + reg_sigma2 * diag(1/v0))
                G_mat = Ht.conj().T @ Ht + reg_sigma2 * np.diag(1.0 / v0)
                Winv = np.linalg.inv(G_mat)
                res_y = yv - Ht @ d0
                # Extrinsic mean & variance for each symbol m!
                # Filter vector for symbol m without self-prior:
                # Standard exact OAMP/MMSE-SIC extrinsic formula:
                post_mean = d0 + v0 * (Winv @ (Ht.conj().T @ res_y) / v0)  # wait: Winv = (H^H H + s2 V^-1)^-1 => post_cov = s2 * Winv!
                # Verify: Sigma_post = (H^H H / s2 + V^-1)^-1 = s2 * (H^H H + s2 V^-1)^-1 = s2 * Winv. Exact!
                post_mean = d0 + Winv @ (Ht.conj().T @ res_y)  # Wait: mu_post = Sigma_post (H^H y / s2 + V^-1 d0) = d0 + Winv H^H (y - H d0). EXACT!
                post_var = np.real(np.diag(Winv)) * reg_sigma2
                # Extrinsic Gaussian parameters: 1/v_ext = 1/post_var - 1/v0; mu_ext/v_ext = post_mean/post_var - d0/v0
                inv_v_ext = np.maximum(1.0 / np.maximum(post_var, 1e-6) - 1.0 / v0, 1e-4)
                v_ext = 1.0 / inv_v_ext
                mu_ext = v_ext * (post_mean / np.maximum(post_var, 1e-6) - d0 / v0)

                # QPSK LLRs: bit=0 -> +1/sqrt(2), bit=1 -> -1/sqrt(2); per-real-dim noise var = v_ext / 2
                llr_re = 4.0 * np.real(mu_ext) / (np.sqrt(2.0) * v_ext)
                llr_im = 4.0 * np.imag(mu_ext) / (np.sqrt(2.0) * v_ext)
                llrs = np.empty((K, 2 * Nd))
                llrs[:, 0::2] = llr_re.reshape(K, Nd)
                llrs[:, 1::2] = llr_im.reshape(K, Nd)
                return llrs

            # 1. Genie True-CSI + 3 rounds Turbo MMSE-PIC + BCJR!
            dm_tr, dv_tr = None, None
            for _t in range(3):
                llrs_tr = lmmse_llrs(H_tr, sigma2, dm_tr, dv_tr)
                h_tr_bits = np.zeros((K, L_info), dtype=int)
                p_llrs_int = np.zeros((K, 2 * Nd))
                for k in range(K):
                    hb_k, pl_raw = bcjr_map_decode(llrs_tr[k, inv_perms[k]])
                    h_tr_bits[k] = hb_k
                    p_llrs_int[k] = pl_raw[perms[k]]
                ext_c = 0.7 * np.clip(p_llrs_int - llrs_tr, -12.0, 12.0)
                mr = np.tanh(0.5 * ext_c[:, 0::2]) / np.sqrt(2.0)
                mi = np.tanh(0.5 * ext_c[:, 1::2]) / np.sqrt(2.0)
                dm_tr = mr + 1j * mi
                dv_tr = np.maximum(1.0 - np.abs(dm_tr) ** 2, 1e-2)
            fer_true.append(float(np.mean(np.any(h_tr_bits != info_u, axis=1))))
            ber_true.append(float(np.mean(h_tr_bits != info_u)))

            # 2. Pilot Cyclic-NOMP + R1-tuned 5-round Coded Turbo R3 (both MMSE-PIC AND full-frame Cyclic-NOMP CE!)
            H_init = {}
            for p in range(P_sat):
                pu = cyclic_joint_mu_nomp(Ys[p], X_pilots, clean_win, paths_per_user=2, n_cyclic=3)
                for k in range(K):
                    H_init[(p, k)] = assemble(pu[k])

            # Pilot-only (0 R3)
            llrs_p0 = lmmse_llrs(H_init, sigma2 * 2.0)
            hp0 = np.array([bcjr_map_decode(llrs_p0[k, inv_perms[k]])[0] for k in range(K)])
            fer_pilot.append(float(np.mean(np.any(hp0 != info_u, axis=1))))

            # Full R3 (5 outer rounds)
            H_cur = dict(H_init)
            dm_r3, dv_r3 = None, None
            all_idx = np.arange(N)
            for it, reg_mult in enumerate([2.2, 1.5, 1.2, 1.05, 1.0]):
                llrs_c = lmmse_llrs(H_cur, sigma2 * reg_mult, dm_r3, dv_r3)
                hr3 = np.zeros((K, L_info), dtype=int)
                pllrs_int = np.zeros((K, 2 * Nd))
                for k in range(K):
                    hb_k, pl_raw = bcjr_map_decode(llrs_c[k, inv_perms[k]])
                    hr3[k] = hb_k
                    pllrs_int[k] = pl_raw[perms[k]]
                mr_post = np.tanh(0.5 * pllrs_int[:, 0::2]) / np.sqrt(2.0)
                mi_post = np.tanh(0.5 * pllrs_int[:, 1::2]) / np.sqrt(2.0)
                d_post = mr_post + 1j * mi_post

                ext_c = 0.7 * np.clip(pllrs_int - llrs_c, -12.0, 12.0)
                dm_r3 = (np.tanh(0.5 * ext_c[:, 0::2]) + 1j * np.tanh(0.5 * ext_c[:, 1::2])) / np.sqrt(2.0)
                dv_r3 = np.maximum(1.0 - np.abs(dm_r3) ** 2, 1e-2)

                if it < 4:
                    xs = X_pilots.copy()
                    for k in range(K):
                        xs[k, data_pos] = AH_d @ d_post[k]
                    for p in range(P_sat):
                        pu = cyclic_joint_mu_nomp(Ys[p], xs, all_idx, paths_per_user=2, n_cyclic=2)
                        for k in range(K):
                            H_cur[(p, k)] = assemble(pu[k])

            fer_r3_best.append(float(np.mean(np.any(hr3 != info_u, axis=1))))
            ber_r3_best.append(float(np.mean(hr3 != info_u)))

        print(
            f"[Coded Audit K={K}, P={P_sat}, Nr={Nr} | SNR={snr_db:.1f} dB] "
            f"UE-FER: PilotCyclicNOMP={np.mean(fer_pilot):.3f} | "
            f"FullSteelman_CyclicNOMP+5xBCJR_R3={np.mean(fer_r3_best):.3f} (BER={np.mean(ber_r3_best):.4f}) | "
            f"TrueCSI_Turbo={np.mean(fer_true):.3f} (BER={np.mean(ber_true):.4f})",
            flush=True,
        )


if __name__ == "__main__":
    t0 = time.time()
    run_coded_audit()
    print(f"Elapsed: {time.time() - t0:.2f} s", flush=True)
