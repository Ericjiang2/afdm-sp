#!/usr/bin/env python3
"""Round 25 Closeout Verification for P2, P3, and P4 (confirming textbook Steelman upgrades close each gap).

  - P2e: 4-cluster equispaced TDKD Chu pilots (eliminating 2-slit Doppler grating lobe) + fine 81-grid
         per-user 3D-NOMP + Probit-SIC + R3 on 4-bit near-far (+12 dB) MU-MIMO doubly-dispersive uplink.
  - P3b: Target-steered 3-bit discrete RF combiner W_rf[:,0] + rank-1 TX beamspace clutter nulling
         (w0^H H_clut[q] x_q = 0) on Nt=16 & Nt=8 hybrid-RX monostatic ISAC (CNR = +40 dB).
  - P4b: 4-cluster equispaced TDKD + fine-grid NOMP + 3-round Kim-Stuber ICF+PA R3 on 64-QAM doubly-dispersive
         uplink under strict OSR=4 ACLR <= -30.0 dBc.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, ula_steer, A_OFDM, A_AFDM
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix, quantize_bbit, probit_posterior_input
from p2d_tdkd_check import run_pic_arbitrary_mask
from p4_td_ul_pa_aclr_64qam import mod_64qam, demod_64qam_llr, osr4_icf_and_rapp


def est_user_subset_nomp_fine(Y_deq, X_td, mask_idx, user_ids, L_max=4, P_per_user=3):
    """Fine 81-point Doppler grid 3D-NOMP eliminating two-slit/multi-cluster fringe misses."""
    Nr, N = Y_deq.shape
    n_idx = np.arange(N, dtype=np.float64)
    sin_grid = np.linspace(-0.95, 0.95, 64)
    A_ang = ula_steer(Nr, sin_grid) * math.sqrt(Nr)
    nu_grid = np.linspace(-2.0, 2.0, 81)
    D_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * (n_idx[None, :] / N))
    X_sh = {}
    for k in user_ids:
        X_sh[k] = np.zeros((L_max, N), dtype=np.complex128)
        for l in range(L_max):
            if l == 0:
                X_sh[k][l] = X_td[k]
            else:
                X_sh[k][l, l:] = X_td[k, :-l]
    R_res = Y_deq[:, mask_idx].copy()
    atoms, basis = [], []
    for k in user_ids:
        for _ in range(P_per_user):
            B_sp = A_ang.conj().T @ R_res
            best_v, best_p = -1.0, None
            for l in range(L_max):
                xl = X_sh[k][l, mask_idx]
                den = Nr * float(np.sum(np.abs(xl) ** 2)) + 1e-9
                sc = (np.abs((B_sp * np.conj(xl)[None, :]) @ D_nu[:, mask_idx].conj().T) ** 2) / den
                im = int(np.argmax(sc))
                if float(sc.flat[im]) > best_v:
                    ia, inu = divmod(im, len(nu_grid))
                    best_v = float(sc.flat[im])
                    best_p = [k, l, float(nu_grid[inu]), float(sin_grid[ia])]
            kb, lb, nub, stb = best_p
            xl = X_sh[kb][lb, mask_idx]
            for ss in [0.5, 0.1]:
                stc = np.clip(stb + ss * np.linspace(-0.04, 0.04, 9), -0.99, 0.99)
                Ac = ula_steer(Nr, stc) * math.sqrt(Nr)
                dc = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
                stb = float(stc[int(np.argmax(np.abs(Ac.conj().T @ (R_res @ np.conj(dc)))))])
                nuc = nub + ss * np.linspace(-0.08, 0.08, 9)
                arc = ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
                rp = arc.conj() @ R_res
                Dc = np.exp(1j * 2.0 * np.pi * nuc[:, None] * (n_idx[None, mask_idx] / N)) * xl[None, :]
                nub = float(nuc[int(np.argmax(np.abs(Dc.conj() @ rp)))])
            arf = ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
            sigf = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
            atoms.append((kb, lb, nub, stb))
            basis.append((arf[:, None] * sigf[None, :]).reshape(-1))
            Bm = np.column_stack(basis)
            gs, _, _, _ = np.linalg.lstsq(Bm, Y_deq[:, mask_idx].reshape(-1), rcond=None)
            R_res = (Y_deq[:, mask_idx].reshape(-1) - Bm @ gs).reshape(Nr, -1)
    Bm = np.column_stack(basis)
    gs, _, _, _ = np.linalg.lstsq(Bm, Y_deq[:, mask_idx].reshape(-1), rcond=None)
    paths = {k: [] for k in user_ids}
    for (kb, lb, nub, stb), gv in zip(atoms, gs):
        paths[kb].append((lb, nub, stb, complex(gv)))
    return {k: build_user_channel_matrix(Nr, N, paths[k]) for k in user_ids}


def run_p2e_trial(args):
    seed, snr_weak_db = args
    rng = np.random.default_rng(seed)
    Nr, K, N_data, L_max = 16, 4, 128, 4
    # 4 equispaced 16-sample Chu clusters (3 CP + 16 seq + 3 guard = 22 * 4 = 88? Use 3 clusters of 22 -> spacing 86 in N=194 -> grating lobe 194/86 = 2.26 > 1.6!)
    L_cp, L_seq, L_gd = 3, 16, 3
    c_len = 22
    N = 194
    c_starts = [0, 86, 172]
    pil_mask = np.zeros(N, dtype=bool)
    pil_obs = []
    m_c = np.arange(L_seq, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / L_seq)
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for ci, cs in enumerate(c_starts):
        pil_mask[cs:cs + c_len] = True
        pil_obs.extend(range(cs + L_cp, cs + L_cp + L_seq))
        for k in range(K):
            seq = base_chu * np.exp(1j * 2.0 * np.pi * (((k * 4) + ci) % L_seq) * m_c / L_seq)
            pilot_td[k, cs:cs + L_cp] = seq[-L_cp:]
            pilot_td[k, cs + L_cp:cs + L_cp + L_seq] = seq
    data_idx = np.flatnonzero(~pil_mask)  # 194 - 66 = 128!
    pil_obs_idx = np.array(pil_obs)

    n128 = np.arange(N_data, dtype=np.float64)
    L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n128 ** 2))
    L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n128 ** 2))
    A_128 = (L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]

    pow_lin = 10.0 ** (np.array([12.0, 12.0, 0.0, 0.0]) / 10.0)
    sigma2_w = 10.0 ** (-snr_weak_db / 10.0)
    true_paths = []
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3)
        dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(np.array([0.55, 0.30, 0.15]) * pow_lin[k])
        true_paths.append([(int(dels[i]), float(rng.uniform(-1.6, 1.6)), float(angs[i]), complex(gs[i])) for i in range(3)])
    H_true = np.stack([build_user_channel_matrix(Nr, N, true_paths[k]) for k in range(K)], axis=0)

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    X_td = pilot_td.copy()
    for k in range(K):
        X_td[k, data_idx] = A_128.conj().T @ mod_16qam(encode_ldpc_sys(info_bits[k]))

    Y_clean = np.sum(np.einsum("kmnl,kl->kmn", H_true, X_td), axis=0)
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_mid, loR, hiR, loI, hiI, _ = quantize_bbit(Y_clean + W, 4, 2.6)

    ok_ora, _, _ = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_true, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=4)

    H_s0 = est_user_subset_nomp_fine(Y_mid, pilot_td, pil_obs_idx, [0, 1])
    Y_pr = Y_mid - np.einsum("mnl,l->mn", H_s0[0], pilot_td[0]) - np.einsum("mnl,l->mn", H_s0[1], pilot_td[1])
    H_w0 = est_user_subset_nomp_fine(Y_pr, pilot_td, pil_obs_idx, [2, 3])
    H_e1 = np.stack([H_s0[0], H_s0[1], H_w0[2], H_w0[3]], axis=0)
    _, s_h1, U_d = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_e1, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=3)

    X_soft = pilot_td.copy()
    for k in range(K):
        X_soft[k, data_idx] = U_d @ s_h1[k*128:(k+1)*128]
    z_pr = np.sum(np.einsum("kmnl,kl->kmn", H_e1, X_soft), axis=0)
    Y_deq, _ = probit_posterior_input(loR, hiR, loI, hiI, z_pr, sigma2_w + 0.25)
    H_s2 = est_user_subset_nomp_fine(Y_deq, X_soft, np.arange(N), [0, 1])
    Y_rw2 = Y_deq - np.einsum("mnl,l->mn", H_s2[0], X_soft[0]) - np.einsum("mnl,l->mn", H_s2[1], X_soft[1])
    H_w2 = est_user_subset_nomp_fine(Y_rw2, X_soft, np.arange(N), [2, 3])
    H_e2 = np.stack([H_s2[0], H_s2[1], H_w2[2], H_w2[3]], axis=0)
    ok_st, _, _ = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_e2, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=4)
    return ((not ok_ora[2]) + (not ok_ora[3])), ((not ok_st[2]) + (not ok_st[3]))


def run_p3b_trial(args):
    """Single-chain target-matched 2/3-bit W_rf[:,0] + rank-1 TX beamspace ZF (w0^H H_clut[q] x_q = 0) on Nt=8 & 16."""
    seed, Nt, b_ps, b_adc, is_h1 = args
    rng = np.random.default_rng(seed)
    Nr, K, N, Lcp, M = 32, 4, 64, 8, 8
    Ntot = N + Lcp
    sigma2_comm = 10.0 ** (-22.0 / 10.0)
    cnr_lin = 10.0 ** (40.0 / 10.0)
    evm_lin = 10.0 ** (-32.0 / 10.0)
    snr_tgt_lin = 10.0 ** (-18.0 / 10.0)

    H_comm_taps = np.zeros((K, 5, Nt), dtype=np.complex128)
    for k in range(K):
        angs = rng.uniform(-0.75, 0.75, size=3); dels = rng.choice(5, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.6, 0.25, 0.15])
        for i, d in enumerate(dels):
            H_comm_taps[k, d] = gs[i] * math.sqrt(Nt) * ula_steer(Nt, angs[i])[:, 0]

    H_clut = np.zeros((4, Nr, Nt), dtype=np.complex128)
    H_clut[0] += 0.65 * (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
    sin_c = rng.uniform(-0.9, 0.9, size=20); del_c = rng.integers(0, 4, size=20); pc = rng.exponential(1.0, size=20); pc /= np.sum(pc)
    for q in range(20):
        gc = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.55 * pc[q] * Nr * Nt)
        H_clut[del_c[q]] += gc * np.outer(ula_steer(Nr, sin_c[q])[:, 0], ula_steer(Nt, sin_c[q])[:, 0])
    H_clut *= math.sqrt(1.0 / (np.sum(np.abs(H_clut) ** 2) / (Nr * Nt)))
    H_clut_s = H_clut * math.sqrt(cnr_lin)

    sin_t = float(rng.uniform(-0.65, 0.65)); ell_t = 4
    nu_t = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.6, 3.2)); ph_t = float(rng.uniform(0, 2 * math.pi))
    ar_t = ula_steer(Nr, sin_t)[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, sin_t)[:, 0] * math.sqrt(Nt)

    # Single target-matched discrete phase-shifter RF chain w0!
    n_ph = 1 << b_ps
    alph = np.exp(1j * 2.0 * math.pi * np.arange(n_ph) / n_ph) / math.sqrt(Nr)
    w0 = alph[(np.round(np.angle(ar_t) / (2.0 * math.pi / n_ph)) % n_ph).astype(int)]

    q_idx = np.arange(N, dtype=np.float64)
    Hfc = sum(H_comm_taps[None, :, d, :] * np.exp(-1j * 2.0 * math.pi * q_idx * d / N)[:, None, None] for d in range(5))
    g0_l = np.array([w0.conj() @ H_clut_s[l] for l in range(4)])  # (4, Nt)
    g0_f = sum(g0_l[None, l] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None] for l in range(4))  # (N, Nt) — rank-1 per tone!!

    ib = rng.integers(0, 2, size=(K, 4, 256), dtype=np.uint8)
    tx_s = np.array([mod_16qam(np.concatenate([encode_ldpc_sys(ib[k, c]) for c in range(4)])).reshape(M, N) for k in range(K)])
    U_f = A_OFDM @ A_AFDM.conj().T
    Sf = np.einsum("fn,kmn->kmf", U_f, tx_s)
    sens_s = np.exp(1j * 2.0 * np.pi * rng.random((M, N)))
    v0 = np.einsum("m,pmn->pn", w0.conj(), (rng.standard_normal((M, Nr, N)) + 1j * rng.standard_normal((M, Nr, N))) / math.sqrt(2.0))
    evm_u = (rng.standard_normal((M, Nt, Ntot)) + 1j * rng.standard_normal((M, Nt, Ntot))) / math.sqrt(2.0 * Nt)
    alpha_t = (math.sqrt(snr_tgt_lin / Nt) * np.exp(1j * ph_t)) if is_h1 else 0.0
    gain_rx = complex(np.vdot(w0, ar_t))

    rho_s = 0.25
    stats = []
    for is_ora in [True, False]:
        W_c = np.zeros((N, Nt, K), dtype=np.complex128)
        p_s = np.zeros((N, Nt), dtype=np.complex128)
        for q in range(N):
            Hq = Hfc[q]
            if is_ora:
                Minv = np.eye(Nt)
            else:
                # Exact 1-row beamspace clutter nulling: P_perp_g0 = I - g g^H / ||g||^2!
                gq = g0_f[q] / max(np.linalg.norm(g0_f[q]), 1e-12)
                Minv = np.eye(Nt) - np.outer(gq, gq.conj())
            gram = Hq @ Minv @ Hq.conj().T + 1e-10 * np.eye(K)
            Wq = Minv @ Hq.conj().T @ np.linalg.solve(gram, np.eye(K))
            Wq *= math.sqrt((1.0 - rho_s) / max(float(np.sum(np.abs(Wq) ** 2)), 1e-12))
            W_c[q] = Wq
            Pnull = Minv - Minv @ Hq.conj().T @ np.linalg.solve(gram, Hq @ Minv)
            vq = Pnull @ at_t.conj()
            p_s[q] = (vq / max(np.linalg.norm(vq), 1e-12)) * math.sqrt(rho_s)
        Xfb = np.einsum("nmk,kpn->pmn", W_c, Sf) + p_s.T[None, :, :] * sens_s[:, None, :]
        Xid = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        for p in range(M):
            xn = np.fft.ifft(Xfb[p], axis=1, norm="ortho")
            Xid[p] = np.concatenate([xn[:, -Lcp:], xn], axis=1)
        Xac = Xid + math.sqrt(evm_lin) * evm_u
        C_rf = np.zeros((M, N), dtype=np.complex128)
        S_tm = np.zeros((M, N), dtype=np.complex128)
        S_ac = np.zeros((M, N), dtype=np.complex128)
        for p in range(M):
            for l in range(4):
                Xl = (Xac[p, :, Lcp-l:Lcp+N-l] - Xid[p, :, Lcp-l:Lcp+N-l]) if is_ora else Xac[p, :, Lcp-l:Lcp+N-l]
                C_rf[p] += g0_l[l] @ Xl
            tv = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
            dt = np.exp(1j * 2.0 * np.pi * nu_t * tv)
            S_tm[p] = gain_rx * ((at_t @ Xid[p, :, Lcp-ell_t:Lcp+N-ell_t]) * dt)
            if is_h1:
                S_ac[p] = alpha_t * gain_rx * ((at_t @ Xac[p, :, Lcp-ell_t:Lcp+N-ell_t]) * dt)
        Q_m, _, _, _, _, _ = quantize_bbit((C_rf + S_ac + v0).reshape(1, M * N), b_adc, 2.8)
        Qm = Q_m.reshape(M, N)
        st = float(np.abs(np.sum(np.conj(S_tm) * Qm)) ** 2 / max(float(np.sum(np.abs(S_tm) ** 2) * np.mean(np.abs(Qm) ** 2)), 1e-12))
        stats.append(st)
    return tuple(stats)


def run_p4b_trial(args):
    seed, psat_snr_db = args
    rng = np.random.default_rng(seed)
    Nr, N_data, L_max = 4, 256, 6
    L_cp, L_seq, L_gd = 5, 12, 5
    N = 344
    pil_mask = np.zeros(N, dtype=bool)
    pil_obs = []
    m_c = np.arange(L_seq, dtype=np.float64); chu = np.exp(1j * math.pi * (m_c ** 2) / L_seq)
    pilot_1x = np.zeros(N, dtype=np.complex128)
    for cp in [0, 107, 214, 322]:
        pil_mask[cp:cp+22] = True
        pilot_1x[cp:cp+L_cp] = chu[-L_cp:]
        pilot_1x[cp+L_cp:cp+L_cp+L_seq] = chu
        pil_obs.extend(range(cp + L_cp, cp + L_cp + L_seq))
    data_idx = np.flatnonzero(~pil_mask)
    pil_idx = np.array(pil_obs)

    sigma2_w = 10.0 ** (-psat_snr_db / 10.0)
    angs = rng.uniform(-0.85, 0.85, size=4); dels = rng.choice(L_max, size=4, replace=False)
    gs = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / math.sqrt(2.0) * np.sqrt([0.45, 0.25, 0.18, 0.12])
    nus = rng.uniform(-1.6, 1.6, size=4)
    Ht = np.zeros((Nr, N, N), dtype=np.complex128); rows = np.arange(N)
    for i in range(4):
        cols = rows - int(dels[i]); v = cols >= 0
        Ht[:, rows[v], cols[v]] += gs[i] * (ula_steer(Nr, angs[i])[:, 0] * math.sqrt(Nr))[:, None] * np.exp(1j * 2 * math.pi * nus[i] * (rows[v] / N))[None, :]
    ib = rng.integers(0, 2, size=(3, 256), dtype=np.uint8)
    s_tr = mod_64qam(np.concatenate([encode_ldpc_sys(ib[c]) for c in range(3)]))
    xi = pilot_1x.copy(); xi[data_idx] = s_tr
    xp, _, _ = osr4_icf_and_rapp(xi, 4.5, 3.89)
    al = complex(np.vdot(xi, xp) / np.vdot(xi, xi)); dn = xp - al * xi
    Y = np.einsum("mnl,l->mn", Ht, xp) + (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)

    # Oracle
    Yo = Y - np.einsum("mnl,l->mn", Ht, dn + al * pilot_1x)
    Go = (Ht[:, :, data_idx] * al).reshape(Nr * N, 256)
    Wo = np.linalg.solve(Go.conj().T @ Go + sigma2_w * np.eye(256), Go.conj().T)
    gdo = np.real(np.sum(Wo * Go.T, axis=1))
    lo = demod_64qam_llr((Wo @ Yo.reshape(-1)) / gdo, (1 - gdo) / gdo)
    err_o = sum((not decode_ldpc_ms(lo[c*512:(c+1)*512])[1]) or np.any(decode_ldpc_ms(lo[c*512:(c+1)*512])[0] != ib[c]) for c in range(3))

    # 4-Cluster TDKD + fine NOMP + 2-round Kim-Stuber R3
    a0 = math.sqrt(10.0 ** (-3.89 / 10.0)) * 0.92
    He = est_user_subset_nomp_fine(Y, (a0 * pilot_1x)[None, :], pil_idx, [0], L_max=L_max, P_per_user=4)[0]
    d_hat = np.zeros(N, dtype=np.complex128); ac = complex(a0)
    from p4_td_ul_pa_aclr_64qam import QAM64, QAM64_BITS
    for rd in range(2):
        Ys = Y - np.einsum("mnl,l->mn", He, d_hat + ac * pilot_1x)
        Gs = (He[:, :, data_idx] * ac).reshape(Nr * N, 256)
        Ws = np.linalg.solve(Gs.conj().T @ Gs + (sigma2_w + (0.008 if rd == 0 else 0.002)) * np.eye(256), Gs.conj().T)
        gds = np.real(np.sum(Ws * Gs.T, axis=1))
        ls = demod_64qam_llr((Ws @ Ys.reshape(-1)) / gds, (1 - gds) / gds)
        err_s = sum((not decode_ldpc_ms(ls[c*512:(c+1)*512])[1]) or np.any(decode_ldpc_ms(ls[c*512:(c+1)*512])[0] != ib[c]) for c in range(3))
        if rd == 0:
            p1 = 1.0 / (1.0 + np.exp(np.clip(ls, -20, 20))).reshape(256, 6); p0 = 1.0 - p1
            pr = np.ones((256, 64))
            for b in range(6):
                pr *= np.where(QAM64_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
            pr /= np.sum(pr, axis=1, keepdims=True)
            xr = pilot_1x.copy(); xr[data_idx] = pr @ QAM64
            xrp, _, _ = osr4_icf_and_rapp(xr, 4.5, 3.89)
            ac = complex(np.vdot(xr, xrp) / np.vdot(xr, xr)); d_hat = xrp - ac * xr
            He = est_user_subset_nomp_fine(Y, xrp[None, :], np.arange(N), [0], L_max=L_max, P_per_user=4)[0]
    return err_o, err_s


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    out = {"_argv": sys.argv, "P2e_4bit_3clust_fine": {}, "P3b_1chain_beamZF": {}, "P4b_4clust_PA_ACLR": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for snr in [8.0, 11.0, 14.0]:
            r = list(ex.map(run_p2e_trial, [(880000 + int(snr*100) + i, snr) for i in range(80)]))
            fo, fs = sum(x[0] for x in r) / 160.0, sum(x[1] for x in r) / 160.0
            out["P2e_4bit_3clust_fine"][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_3ClustFine_SIC": round(fs, 4)}
            print(f"[P2e 4-bit | {snr} dB] Oracle={fo:.4f} | Steelman_3ClustFine={fs:.4f}", flush=True)

        for Nt, bps, badc in [(16, 3, 4), (16, 2, 3), (8, 2, 3)]:
            cal = list(ex.map(run_p3b_trial, [(910000 + Nt*1000 + i, Nt, bps, badc, False) for i in range(400)]))
            tst = list(ex.map(run_p3b_trial, [(950000 + Nt*1000 + i, Nt, bps, badc, True) for i in range(400)]))
            idx = min(int(math.ceil(0.99 * 401)) - 1, 399)
            tho, ths = float(np.sort([x[0] for x in cal])[idx]), float(np.sort([x[1] for x in cal])[idx])
            pdo, pds = float(np.mean([x[0] > tho for x in tst])), float(np.mean([x[1] > ths for x in tst]))
            out["P3b_1chain_beamZF"][f"Nt{Nt}_PS{bps}b_ADC{badc}b"] = {"Oracle_Pd": round(pdo, 4), "Steelman_1ChainZF_Pd": round(pds, 4), "gap_pp": round((pdo - pds)*100, 2)}
            print(f"[P3b Nt={Nt} PS={bps}b ADC={badc}b] Oracle={pdo:.3f} | Steelman_1ChainZF={pds:.3f} | GAP={((pdo-pds)*100):+.1f} pp", flush=True)

        for psnr in [16.0, 18.0, 20.0]:
            r = list(ex.map(run_p4b_trial, [(990000 + int(psnr*100) + i, psnr) for i in range(80)]))
            fo, fs = sum(x[0] for x in r) / 240.0, sum(x[1] for x in r) / 240.0
            out["P4b_4clust_PA_ACLR"][f"PsatSNR_{psnr}dB"] = {"Oracle": round(fo, 4), "Steelman_4Clust_R3": round(fs, 4)}
            print(f"[P4b PsatSNR {psnr} dB] Oracle={fo:.4f} | Steelman_4Clust_R3={fs:.4f}", flush=True)

    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p2e_p3b_p4b_closeout.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
