#!/usr/bin/env python3
"""Draft d4 probe: Square Multi-Beam LEO / Low-RF Downlink (Nt = K = 4) with Saturated Per-Feed PAs
over Unknown Terrestrial Doubly-Dispersive Multipath (Satellite knows only beam matrix B_beam, not g_k(t, tau)!).
Anchored on You et al. (IEEE TCOM 2022), Poggioni & Banelli (ICC 2009), Al-Safadi & Al-Naffouri (IEEE TSP 2012).
"""
import time
import numpy as np
from d3_cellfree_pn_dd import make_ldpc, ldpc_encode, ldpc_decode_nms, G64, BITS64, demap_llr, soft_symbols_from_llr

def verify_you22_anchor():
    """Red Line 1: Verify You et al. (IEEE TCOM 2022) Eq. (10)-(11) multi-antenna cubic PA gain & distortion covariance."""
    rng = np.random.default_rng(42)
    Nt, K = 4, 4
    B = (rng.standard_normal((Nt, K)) + 1j * rng.standard_normal((Nt, K))) / np.sqrt(2 * Nt)
    U = B @ B.conj().T
    b1, b3 = 1.0, -0.12 + 0.04j
    G_bar_theo = b1 * np.eye(Nt) + 2.0 * b3 * np.diag(np.diag(U))
    D_theo = 2.0 * (np.abs(b3)**2) * (U * (np.abs(U)**2))
    # Monte Carlo
    M_mc = 40000
    S = (rng.standard_normal((K, M_mc)) + 1j * rng.standard_normal((K, M_mc))) / np.sqrt(2)
    U_samp = B @ S
    X_samp = (b1 + b3 * (np.abs(U_samp)**2)) * U_samp
    G_mc = (X_samp @ U_samp.conj().T / M_mc) @ np.linalg.inv(U)
    D_res = X_samp - G_bar_theo @ U_samp
    D_mc = (D_res @ D_res.conj().T) / M_mc
    err_G = np.linalg.norm(G_mc - G_bar_theo) / np.linalg.norm(G_bar_theo)
    err_D = np.linalg.norm(D_mc - D_theo) / np.linalg.norm(D_theo)
    print(f"[Anchor You22 Eq.10-11] rel_err(G_bar)={err_G:.3e}, rel_err(D)={err_D:.3e}")

def lll_complex(B_in, delta=0.99):
    """Complex LLL lattice reduction on K x K basis B_in: returns reduced B_red = B_in @ T_unimod, T_unimod in Z[j]^{K x K}."""
    K = B_in.shape[1]
    B = B_in.astype(complex).copy()
    T = np.eye(K, dtype=complex)
    def gs_orth(M):
        Q = np.zeros_like(M)
        mu = np.zeros((K, K), dtype=complex)
        norm2 = np.zeros(K, dtype=float)
        for i in range(K):
            v = M[:, i].copy()
            for j in range(i):
                mu[i, j] = np.vdot(Q[:, j], M[:, i]) / norm2[j]
                v -= mu[i, j] * Q[:, j]
            Q[:, i] = v
            norm2[i] = max(np.real(np.vdot(v, v)), 1e-15)
        return Q, mu, norm2
    Q, mu, norm2 = gs_orth(B)
    k = 1
    while k < K:
        for j in range(k - 1, -1, -1):
            q = np.round(mu[k, j].real) + 1j * np.round(mu[k, j].imag)
            if q != 0:
                B[:, k] -= q * B[:, j]
                T[:, k] -= q * T[:, j]
                Q, mu, norm2 = gs_orth(B)
        if norm2[k] >= (delta - np.abs(mu[k, k-1])**2) * norm2[k-1]:
            k += 1
        else:
            B[:, [k, k-1]] = B[:, [k-1, k]]
            T[:, [k, k-1]] = T[:, [k-1, k]]
            Q, mu, norm2 = gs_orth(B)
            k = max(k - 1, 1)
    return B, T

def pa_rapp(u, A_sat, p=2.5):
    r = np.abs(u)
    gain = 1.0 / ((1.0 + (r / A_sat)**(2*p))**(1.0 / (2*p)))
    ph = 0.20 * ((r / A_sat)**2) / (1.0 + (r / A_sat)**2)
    return gain * np.exp(1j * ph) * u

def dpd_soft_limiter(u_target, A_sat):
    """Exact pre-inversion composed with PA = ideal soft limiter capped at A_sat (since max |pa_rapp(u)| = A_sat!)."""
    r = np.abs(u_target)
    scale = np.where(r > A_sat, A_sat / np.maximum(r, 1e-12), 1.0)
    return u_target * scale

def main():
    t0 = time.time()
    verify_you22_anchor()
    rng = np.random.default_rng(20261205)

    K = 4  # 4 beams = 4 feeds (Nt = K = 4, zero spatial nullspace!)
    N = 256; L_cp = 6; n_idx = np.arange(N)
    # Pilot block in time domain: 40 samples (with 6-sample zero/CP guard on both sides -> Nd = 204 SC symbols = 1224 bits!)
    # Wait: use exact same overhead across SC-FDE and OFDM/AFDM: Nd = 192 data symbols = 1152 coded bits (64 pilot+guard)!
    Nd = 192
    Np_blk = N - Nd  # 64 samples reserved for pilot + guard
    H_ldpc, A_gf2, k_bits, _, edges, mask = make_ldpc(Nd * 6, rate=2/3, wc=3, seed=2026)

    # 64-QAM modulo spacing: PAM8 is {-7,-5,-3,-1,1,3,5,7}/sqrt(42) -> half-period Delta = 8 / sqrt(42), period 2*Delta = 16 / sqrt(42)!
    Delta_mod = 8.0 / np.sqrt(42.0)
    period = 2.0 * Delta_mod  # 2.46885

    def mod_centered(v):
        re = (v.real + Delta_mod) % period - Delta_mod
        im = (v.imag + Delta_mod) % period - Delta_mod
        return re + 1j * im

    # Realistic 4-beam adjacent overlap matrix B_beam (diagonal 1.0, neighbor coupling ~0.38..0.45 with orbital phase)
    angles = np.array([[0.0, 0.4, 0.9, 1.5], [-0.4, 0.0, 0.5, 1.1], [-0.9, -0.5, 0.0, 0.6], [-1.5, -1.1, -0.6, 0.0]])
    mags = np.array([
        [1.00, 0.42, 0.18, 0.40],
        [0.42, 1.00, 0.44, 0.19],
        [0.18, 0.44, 1.00, 0.41],
        [0.40, 0.19, 0.41, 1.00],
    ])
    B_beam = mags * np.exp(1j * angles)
    B_inv = np.linalg.inv(B_beam)
    # Normalize linear precoder W_zf = gamma_zf * B_inv so per-feed average power max_m E[|u_m|^2] = 1.0!
    row_norms2 = np.sum(np.abs(B_inv)**2, axis=1)
    gamma_zf = 1.0 / np.sqrt(np.max(row_norms2))
    W_zf = gamma_zf * B_inv
    print(f"Beam cond(B_beam) = {np.linalg.cond(B_beam):.2f}, gamma_zf = {gamma_zf:.4f} ({20*np.log10(gamma_zf):.2f} dB)")

    # Saturation ceiling A_sat: IBO = 1.0 dB relative to nominal unit feed power -> A_sat^2 = 10^(1.0/10) = 1.2589 -> A_sat = 1.122!
    A_sat = 10.0 ** (1.0 / 20.0)

    # Precompute LLL-reduced lattice basis for L_inf-VPP: x = gamma_vp * B_inv @ (s + period * z)
    L_lat, T_uni = lll_complex(period * B_inv)
    L_lat_inv = np.linalg.inv(L_lat)
    # Estimate gamma_vp on calibration samples so max_m |x_m[n]| <= A_sat (or 99.9% within A_sat, ZERO clipping!)
    s_cal = G64[rng.integers(0, 64, size=(K, 2000))]
    t_cal = B_inv @ s_cal
    # Babai + 1-step coordinate L_inf polish
    c_bab = -(np.round((L_lat_inv @ t_cal).real) + 1j * np.round((L_lat_inv @ t_cal).imag))
    z_cal = np.round((T_uni @ c_bab).real) + 1j * np.round((T_uni @ c_bab).imag)
    v_cal = t_cal + period * (B_inv @ z_cal)
    # 2 sweeps of coordinate-wise L_inf descent on z_k in {+-1, +-1j}
    steps8 = np.array([1, -1, 1j, -1j, 1+1j, 1-1j, -1+1j, -1-1j])
    for _sw in range(2):
        for kk in range(K):
            col = period * B_inv[:, kk:kk+1]  # (K, 1)
            cur_max = np.max(np.abs(v_cal), axis=0)
            for st in steps8:
                cand = v_cal + col * st
                c_max = np.max(np.abs(cand), axis=0)
                imp = c_max < cur_max - 1e-9
                if np.any(imp):
                    v_cal[:, imp] = cand[:, imp]
                    cur_max[imp] = c_max[imp]
    p995_peak = np.percentile(np.max(np.abs(v_cal), axis=0), 99.5)
    mean_pow_vp = np.max(np.mean(np.abs(v_cal)**2, axis=1))
    # Set gamma_vp so BOTH peak <= A_sat AND average per-feed power <= 1.0 (never exceeding linear budget!)
    gamma_vp = min(A_sat / p995_peak, 1.0 / np.sqrt(mean_pow_vp))
    print(f"VPP gamma_vp = {gamma_vp:.4f} ({20*np.log10(gamma_vp):.2f} dB vs ZF {20*np.log10(gamma_zf):.2f} dB -> +{20*np.log10(gamma_vp/gamma_zf):.2f} dB gain!)")

    # Also check Banelli09 LQ-THP scaling: B_beam = L_thp @ Q_thp^H
    Q_qr, R_qr = np.linalg.qr(B_beam.conj().T)
    L_thp = R_qr.conj().T
    Q_thp = Q_qr
    # Standard THP ensures diag(L_thp) > 0: absorb phase of diag(L_thp) into Q_thp
    ph_d = np.exp(1j * np.angle(np.diag(L_thp)))
    L_thp = L_thp @ np.diag(np.conj(ph_d))
    Q_thp = Q_thp @ np.diag(np.conj(ph_d))
    # Calibrate THP per-feed average power = 1.0
    v_thp_cal = np.zeros((K, 2000), dtype=complex)
    d_diag = np.real(np.diag(L_thp))
    for kk in range(K):
        interf = L_thp[kk, :kk] @ v_thp_cal[:kk, :] / d_diag[kk]
        v_thp_cal[kk, :] = mod_centered(s_cal[kk, :] - interf)
    x_thp_cal = Q_thp @ v_thp_cal
    pow_thp = np.max(np.mean(np.abs(x_thp_cal)**2, axis=1))
    scale_thp = 1.0 / np.sqrt(pow_thp)
    # Effective gain received by user k in Banelli THP: y_k = g_k * (scale_thp * d_diag[k] * (s_k + period*z_k))!
    print(f"Banelli09 THP min user gain = {scale_thp * np.min(d_diag):.4f} ({20*np.log10(scale_thp*np.min(d_diag)):.2f} dB), feed peak p99.5 = {np.percentile(np.max(np.abs(scale_thp*x_thp_cal),axis=0), 99.5):.3f} vs A_sat={A_sat:.3f}")

    # Terrestrial Rician + doubly-dispersive multipath per user (K_rice = 3 dB, P = 3 paths, delays [0, 2, 5])
    delays = np.array([0, 2, 5]); P = len(delays)
    F_N = np.fft.fft(np.eye(N), norm="ortho"); FH_N = F_N.conj().T

    # Known Chu constant-modulus pilot sequence of length 48 inside Np_blk = 64 ([8..55], guards [0..7] and [56..63])
    Lp = 48
    chu_p = np.exp(1j * np.pi * np.arange(Lp)**2 / Lp)
    pil_idx = np.arange(8, 8 + Lp)
    dat_idx = np.arange(Np_blk, N)  # 64..255 (Nd = 192!)

    def build_Gk(nu_k, h_k):
        Gk = np.zeros((N, N), dtype=complex)
        for d, v, g in zip(delays, nu_k, h_k):
            idx = (n_idx - d) % N
            Gk[n_idx, idx] += g * np.exp(1j * 2 * np.pi * v * n_idx / N)
        return Gk

    # Infinite-lattice 8-PAM levels: (... -15, -13, -11, -9, -7, ..., +7, +9, +11, +13, +15 ...) / sqrt(42)
    EXT_PAM = np.arange(-31, 32, 2, dtype=float) / np.sqrt(42.0)

    def vpp_encode_block(S_mat):
        # S_mat: (K, Nd) in G64 -> returns X_feeds: (K, Nd) bounded <= A_sat, and Z_int: (K, Nd)
        t_m = B_inv @ S_mat
        c_b = -(np.round((L_lat_inv @ t_m).real) + 1j * np.round((L_lat_inv @ t_m).imag))
        z_m = np.round((T_uni @ c_b).real) + 1j * np.round((T_uni @ c_b).imag)
        v_m = t_m + period * (B_inv @ z_m)
        for _sw in range(2):
            for kk in range(K):
                col = period * B_inv[:, kk:kk+1]
                cur_max = np.max(np.abs(v_m), axis=0)
                for st in steps8:
                    cand = v_m + col * st
                    c_max = np.max(np.abs(cand), axis=0)
                    imp = c_max < cur_max - 1e-9
                    if np.any(imp):
                        v_m[:, imp] = cand[:, imp]
                        z_m[kk, imp] += st
                        cur_max[imp] = c_max[imp]
        return dpd_soft_limiter(gamma_vp * v_m, A_sat), z_m

    for snr_db in [23.0, 27.0, 31.0, 35.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        n_frames = 25
        tot = n_frames * K
        bo_grid = [0.0, 1.5, 3.0, 4.5, 6.0, 7.5]
        fer = {
            "clean_lin": 0,
            "you22_ofdm": 0,
            "dpd_bo_ofdm": {b: 0 for b in bo_grid},
            "dpd_bo_sc": {b: 0 for b in bo_grid},
            "alsafadi_cs_turbo": 0,
            "banelli09_thp": 0,
            "cand_ant_linf_vpp": 0,
        }

        for _ in range(n_frames):
            msgs = []; s_syms = np.zeros((K, Nd), dtype=complex)
            for k in range(K):
                msg = rng.integers(0, 2, size=k_bits, dtype=np.uint8)
                msgs.append(msg)
                cw = ldpc_encode(msg, A_gf2).reshape(Nd, 6)
                si = np.zeros(Nd, dtype=int)
                for idx_s in range(64):
                    si[np.all(cw == BITS64[idx_s], axis=1)] = idx_s
                s_syms[k] = G64[si]

            # Generate K terrestrial doubly-dispersive Rician channels (K_rice = 3 dB -> LOS 2/3, NLOS 1/3)
            G_true = []
            nu_list = []
            for k in range(K):
                los = np.exp(1j * rng.uniform(0, 2*np.pi)) * np.sqrt(2.0 / 3.0)
                nlos = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2) * np.array([0.5, 0.7, 0.5])
                nlos = nlos / np.linalg.norm(nlos) * np.sqrt(1.0 / 3.0)
                hk = nlos.copy(); hk[0] += los
                hk /= np.linalg.norm(hk)
                nuk = 0.6 * np.cos(rng.uniform(0, 2*np.pi, P)); nuk[0] = 0.15 * rng.standard_normal()
                G_true.append(build_Gk(nuk, hk))
                nu_list.append(nuk)
            w_n = (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N))) * np.sqrt(sigma2 / 2.0)

            # Helper to estimate terrestrial hk from pilot [8..55] when satellite sends linearZF pilot block!
            # Note: On the 48-sample Chu pilot block, we can even use VPP/orthogonal or identical pilot across arms!
            # Actually, give ALL arms orthogonal time-staggered or clean pilot estimation on [8..55] at equal pilot power!
            # With W_zf @ s_pil where s_pil[k] = chu_p * exp(j 2pi k m / 4) or identical Chu, B_beam @ (W_zf @ s_pil) = gamma_zf * s_pil!
            # Wait: for W_zf @ (chu_p), feed peak can exceed A_sat unless scaled by backoff; let's check true vs pilot-estimated terrestrial channel!
            def est_gk_from_rx_pilot(yk_rx, eff_pil_seq):
                obs = yk_rx[14:55]  # free of boundary!
                cols = []
                for d, v in zip(delays, nu_k_cur):
                    cols.append(np.exp(1j * 2 * np.pi * v * np.arange(14, 55) / N) * eff_pil_seq[14 - 8 - d : 55 - 8 - d])
                hk_hat, _, _, _ = np.linalg.lstsq(np.column_stack(cols), obs, rcond=None)
                return build_Gk(nu_k_cur, hk_hat)

            # Build per-user OFDM waveform vs SC-FDE waveform
            X_ofdm = np.zeros((K, N), dtype=complex)
            X_sc = np.zeros((K, N), dtype=complex)
            for k in range(K):
                # OFDM: place Nd=192 symbols in frequency domain, pilot in time [8..55]? Standard: comb or time pilot!
                # Use identical time-multiplexed pilot [8..55] + 192-point IFFT on dat_idx [64..255] so pilot CE is 100% identical!
                X_ofdm[k, pil_idx] = chu_p
                X_ofdm[k, dat_idx] = np.fft.ifft(s_syms[k], norm="ortho")
                X_sc[k, pil_idx] = chu_p
                X_sc[k, dat_idx] = s_syms[k]

            # 0) Clean_LinearPA (OFDM)
            U_lin = W_zf @ X_ofdm  # (K, N)
            Rx_eff_lin = B_beam @ U_lin
            for k in range(K):
                nu_k_cur = nu_list[k]
                yk = G_true[k] @ Rx_eff_lin[k] + w_n[k]
                Gh = est_gk_from_rx_pilot(yk, gamma_zf * chu_p)
                # Equalize dat_idx
                H_dat = gamma_zf * (Gh[:, dat_idx] @ np.fft.ifft(np.eye(Nd), norm="ortho"))
                yp_sub = yk - gamma_zf * (Gh[:, pil_idx] @ chu_p)
                M_mat = H_dat.conj().T @ H_dat + sigma2 * np.eye(Nd)
                xh = np.linalg.solve(M_mat, H_dat.conj().T @ yp_sub)
                bk, _, _ = ldpc_decode_nms(demap_llr(xh, sigma2 / (gamma_zf**2)), H_ldpc, edges, mask)
                fer["clean_lin"] += int(np.any(bk[:k_bits] != msgs[k]))

            # 1) You22 Raw Rapp PA (OFDM, 0 dB extra backoff -> IBO = 1.0 dB)
            Tx_raw = pa_rapp(U_lin, A_sat)
            Rx_raw = B_beam @ Tx_raw
            for k in range(K):
                nu_k_cur = nu_list[k]
                yk = G_true[k] @ Rx_raw[k] + w_n[k]
                Gh = est_gk_from_rx_pilot(yk, chu_p)  # absorbs scalar Bussgang gain into Gh!
                H_dat = Gh[:, dat_idx] @ np.fft.ifft(np.eye(Nd), norm="ortho")
                yp_sub = yk - (Gh[:, pil_idx] @ chu_p)
                ev = max(float(np.mean(np.abs(yk[14:55] - (Gh[:, pil_idx] @ chu_p)[14:55])**2)), sigma2 + 0.01)
                xh = np.linalg.solve(H_dat.conj().T @ H_dat + ev * np.eye(Nd), H_dat.conj().T @ yp_sub)
                bk, _, _ = ldpc_decode_nms(demap_llr(xh, ev), H_ldpc, edges, mask)
                fer["you22_ofdm"] += int(np.any(bk[:k_bits] != msgs[k]))

            # 2) R1 Optimal Backoff Sweep + Ideal Per-Feed DPD Soft-Limiter (both OFDM and SC-FDE!)
            for bo in bo_grid:
                sc_bo = 10.0 ** (-bo / 20.0)
                # OFDM + DPD + BO
                Tx_bo_o = dpd_soft_limiter(sc_bo * U_lin, A_sat)
                Rx_bo_o = B_beam @ Tx_bo_o
                for k in range(K):
                    nu_k_cur = nu_list[k]
                    yk = G_true[k] @ Rx_bo_o[k] + w_n[k]
                    Gh = est_gk_from_rx_pilot(yk, chu_p)
                    H_dat = Gh[:, dat_idx] @ np.fft.ifft(np.eye(Nd), norm="ortho")
                    yp_sub = yk - (Gh[:, pil_idx] @ chu_p)
                    ev = max(float(np.mean(np.abs(yk[14:55] - (Gh[:, pil_idx] @ chu_p)[14:55])**2)), sigma2)
                    xh = np.linalg.solve(H_dat.conj().T @ H_dat + ev * np.eye(Nd), H_dat.conj().T @ yp_sub)
                    bk, _, _ = ldpc_decode_nms(demap_llr(xh, ev / max(np.mean(np.abs(np.diag(Gh))**2), 1e-3)), H_ldpc, edges, mask)
                    fer["dpd_bo_ofdm"][bo] += int(np.any(bk[:k_bits] != msgs[k]))

                # SC-FDE + DPD + BO
                Tx_bo_s = dpd_soft_limiter(sc_bo * (W_zf @ X_sc), A_sat)
                Rx_bo_s = B_beam @ Tx_bo_s
                for k in range(K):
                    nu_k_cur = nu_list[k]
                    yk = G_true[k] @ Rx_bo_s[k] + w_n[k]
                    Gh = est_gk_from_rx_pilot(yk, chu_p)
                    H_dat = Gh[:, dat_idx]
                    yp_sub = yk - (Gh[:, pil_idx] @ chu_p)
                    ev = max(float(np.mean(np.abs(yk[14:55] - (Gh[:, pil_idx] @ chu_p)[14:55])**2)), sigma2)
                    xh = np.linalg.solve(H_dat.conj().T @ H_dat + ev * np.eye(Nd), H_dat.conj().T @ yp_sub)
                    bk, _, _ = ldpc_decode_nms(demap_llr(xh, ev / max(np.mean(np.abs(np.diag(Gh))**2), 1e-3)), H_ldpc, edges, mask)
                    fer["dpd_bo_sc"][bo] += int(np.any(bk[:k_bits] != msgs[k]))

            # 3) R3 Al-Safadi TSP'12 Sparse Clipping Recovery + 4 LDPC Turbo rounds (on OFDM + DPD at best low BO = 1.5 dB!)
            sc_cs = 10.0 ** (-1.5 / 20.0)
            Tx_cs = dpd_soft_limiter(sc_cs * U_lin, A_sat)
            Rx_cs = B_beam @ Tx_cs
            for k in range(K):
                nu_k_cur = nu_list[k]
                yk = G_true[k] @ Rx_cs[k] + w_n[k]
                Gh = est_gk_from_rx_pilot(yk, chu_p)
                H_dat = Gh[:, dat_idx] @ np.fft.ifft(np.eye(Nd), norm="ortho")
                yp_sub = yk - (Gh[:, pil_idx] @ chu_p)
                ev = max(float(np.mean(np.abs(yk[14:55] - (Gh[:, pil_idx] @ chu_p)[14:55])**2)), sigma2)
                e_imp = np.zeros(Nd, dtype=complex)
                for _tr in range(4):
                    y_clean_tr = yp_sub - Gh[:, dat_idx] @ e_imp
                    xh = np.linalg.solve(H_dat.conj().T @ H_dat + ev * np.eye(Nd), H_dat.conj().T @ y_clean_tr)
                    gn2 = max(np.mean(np.abs(np.diag(Gh))**2), 1e-3)
                    bk, post_k, ok_k = ldpc_decode_nms(demap_llr(xh, ev / gn2), H_ldpc, edges, mask)
                    if ok_k:
                        break
                    mu_k, _ = soft_symbols_from_llr(post_k)
                    # Estimate sparse time-domain clipping impulses e_imp on dat_idx via soft-thresholding / IST!
                    r_res = yp_sub - H_dat @ mu_k
                    # Matched filter in Gh[:, dat_idx]
                    g_diag2 = np.sum(np.abs(Gh[:, dat_idx])**2, axis=0)
                    c_raw = (Gh[:, dat_idx].conj().T @ r_res) / np.maximum(g_diag2, 1e-4)
                    thr = 1.8 * np.sqrt(ev / np.maximum(g_diag2, 1e-4))
                    mag_c = np.abs(c_raw)
                    e_imp = np.where(mag_c > thr, c_raw * (1.0 - thr / np.maximum(mag_c, 1e-12)), 0.0)
                    ev = max(float(np.mean(np.abs(yp_sub - H_dat @ mu_k - Gh[:, dat_idx] @ e_imp)**2)), sigma2)
                fer["alsafadi_cs_turbo"] += int(np.any(bk[:k_bits] != msgs[k]))

            # 4) Banelli09 LQ-THP + DPD + Fischer Infinite-Lattice Turbo Equalization!
            v_thp = np.zeros((K, Nd), dtype=complex)
            for kk in range(K):
                interf = L_thp[kk, :kk] @ v_thp[:kk, :] / d_diag[kk]
                v_thp[kk, :] = mod_centered(s_syms[kk, :] - interf)
            X_feeds_thp = np.zeros((K, N), dtype=complex)
            X_feeds_thp[:, pil_idx] = dpd_soft_limiter(W_zf @ X_sc[:, pil_idx], A_sat)
            X_feeds_thp[:, dat_idx] = dpd_soft_limiter(scale_thp * (Q_thp @ v_thp), A_sat)
            Rx_thp = B_beam @ X_feeds_thp
            for k in range(K):
                nu_k_cur = nu_list[k]
                yk = G_true[k] @ Rx_thp[k] + w_n[k]
                Gh_zf = est_gk_from_rx_pilot(yk, gamma_zf * chu_p)
                g_thp_k = scale_thp * d_diag[k]
                H_dat = g_thp_k * Gh_zf[:, dat_idx]
                yp_sub = yk - gamma_zf * (Gh_zf[:, pil_idx] @ chu_p)
                # Infinite-lattice iterative SIC / VAMP + LDPC Turbo!
                # Variance of extended symbol s_k + period*z_k on THP is ~ Delta_mod^2 * 2 / 3 = 1.016
                sig_ext2 = 1.15
                M_thp = H_dat.conj().T @ H_dat + (sigma2 + 0.02) / sig_ext2 * np.eye(Nd)
                s_ext_hat = np.linalg.solve(M_thp, H_dat.conj().T @ yp_sub)
                # Unbias diagonal
                W_m = np.linalg.solve(M_thp, H_dat.conj().T)
                diag_WH = np.real(np.sum(W_m * H_dat.T, axis=1))
                s_ext_unb = s_ext_hat / np.maximum(diag_WH, 0.1)
                ev_ext = np.maximum((sigma2 + 0.02) * np.sum(np.abs(W_m)**2, axis=1) / (np.maximum(diag_WH, 0.1)**2), 1e-4)
                for _tr in range(4):
                    xh_mod = mod_centered(s_ext_unb)
                    bk, post_k, ok_k = ldpc_decode_nms(demap_llr(xh_mod, ev_ext), H_ldpc, edges, mask)
                    if ok_k:
                        break
                    mu_k, var_k = soft_symbols_from_llr(post_k)
                    # Snap integer fold z_hat = round((s_ext_unb - mu_k) / period) to reconstruct infinite-lattice soft symbol!
                    z_hat = np.round((s_ext_unb - mu_k).real / period) + 1j * np.round((s_ext_unb - mu_k).imag / period)
                    s_tilde_soft = mu_k + period * z_hat
                    # Parallel/SIC MMSE update around s_tilde_soft!
                    r_res = yp_sub - H_dat @ s_tilde_soft
                    col_n2 = np.sum(np.abs(H_dat)**2, axis=0)
                    s_ext_unb = s_tilde_soft + (H_dat.conj().T @ r_res) / (col_n2 + sigma2)
                    ev_ext = np.maximum((sigma2 + 0.01) / np.maximum(col_n2, 1e-3), 1e-4)
                fer["banelli09_thp"] += int(np.any(bk[:k_bits] != msgs[k]))

            # 5) Candidate: Antenna-Domain L_inf-VPP + Doubly-Dispersive Infinite-Lattice VAMP-SIC + LDPC Turbo!
            X_feeds_vp = np.zeros((K, N), dtype=complex)
            # Even on the Chu pilot, VPP can bound peak <= A_sat with z=0 or tiny z! Let's check: use VPP on BOTH pilot and data!
            X_pil_vp, Z_pil = vpp_encode_block(np.tile(chu_p, (K, 1)))
            X_dat_vp, _ = vpp_encode_block(s_syms)
            X_feeds_vp[:, pil_idx] = X_pil_vp
            X_feeds_vp[:, dat_idx] = X_dat_vp
            Rx_vp = B_beam @ X_feeds_vp
            for k in range(K):
                nu_k_cur = nu_list[k]
                yk = G_true[k] @ Rx_vp[k] + w_n[k]
                # Wait: does User k know Z_pil[k]? On deterministic fixed pilot chu_p and fixed B_beam, Z_pil[k] IS DETERMINISTICALLY KNOWN TO USER k!
                eff_pil_k = gamma_vp * (chu_p + period * Z_pil[k])
                Gh_vp = est_gk_from_rx_pilot(yk, eff_pil_k)
                H_dat = gamma_vp * Gh_vp[:, dat_idx]
                yp_sub = yk - (Gh_vp[:, pil_idx] @ eff_pil_k)

                sig_ext2 = 2.2  # variance of s_k + period * z_k
                M_vp = H_dat.conj().T @ H_dat + (sigma2 / sig_ext2) * np.eye(Nd)
                W_m = np.linalg.solve(M_vp, H_dat.conj().T)
                s_ext_hat = W_m @ yp_sub
                diag_WH = np.real(np.sum(W_m * H_dat.T, axis=1))
                s_ext_unb = s_ext_hat / np.maximum(diag_WH, 0.1)
                # Variance includes residual ISI (1 - diag_WH)*sig_ext2 + noise!
                isi_var = np.maximum(1.0 - diag_WH, 0.0) * sig_ext2 / np.maximum(diag_WH, 0.1)
                ev_ext = isi_var + sigma2 * np.sum(np.abs(W_m)**2, axis=1) / (np.maximum(diag_WH, 0.1)**2)
                for _tr in range(5):
                    # First pass soft infinite-lattice denoising on EXT_PAM before modulo!
                    xh_mod = mod_centered(s_ext_unb)
                    bk, post_k, ok_k = ldpc_decode_nms(demap_llr(xh_mod, ev_ext), H_ldpc, edges, mask)
                    if ok_k:
                        break
                    mu_k, var_k = soft_symbols_from_llr(post_k)
                    # Posterior over integer shifts z in {-2, -1, 0, 1, 2} + j{-2, -1, 0, 1, 2} given s_ext_unb ~ CN(mu_k + period*z, ev_ext)!
                    zs_1d = np.array([-3, -2, -1, 0, 1, 2, 3], dtype=float)
                    # Separable on Re and Im!
                    d_re = -((s_ext_unb.real[:, None] - mu_k.real[:, None] - period * zs_1d[None, :])**2) / np.maximum(ev_ext[:, None], 1e-4)
                    d_re -= np.max(d_re, axis=1, keepdims=True); p_re = np.exp(d_re); p_re /= np.sum(p_re, axis=1, keepdims=True)
                    z_re_soft = p_re @ zs_1d
                    v_z_re = np.maximum((p_re @ (zs_1d**2)) - z_re_soft**2, 0.0)

                    d_im = -((s_ext_unb.imag[:, None] - mu_k.imag[:, None] - period * zs_1d[None, :])**2) / np.maximum(ev_ext[:, None], 1e-4)
                    d_im -= np.max(d_im, axis=1, keepdims=True); p_im = np.exp(d_im); p_im /= np.sum(p_im, axis=1, keepdims=True)
                    z_im_soft = p_im @ zs_1d
                    v_z_im = np.maximum((p_im @ (zs_1d**2)) - z_im_soft**2, 0.0)

                    s_tilde_soft = mu_k + period * (z_re_soft + 1j * z_im_soft)
                    v_tilde = var_k + (period**2) * (v_z_re + v_z_im)
                    # Linear MMSE / VAMP step with heterogeneous prior variance v_tilde!
                    r_res = yp_sub - H_dat @ s_tilde_soft
                    # Exact heterogeneous MMSE: H_dat @ diag(v_tilde) @ H_dat^H + sigma2 I
                    C_y = (H_dat * v_tilde[None, :]) @ H_dat.conj().T + sigma2 * np.eye(N)
                    C_inv_H = np.linalg.solve(C_y, H_dat)
                    gain_j = np.real(np.sum(H_dat.conj() * C_inv_H, axis=0))  # h_j^H C_y^{-1} h_j
                    denom = np.maximum(1.0 - v_tilde * gain_j, 1e-4)
                    s_ext_unb = s_tilde_soft + (C_inv_H.conj().T @ r_res) / np.maximum(gain_j, 1e-4) * (v_tilde * gain_j / denom * 0 + 1.0)
                    # Wait: exact extrinsic LMMSE mean and variance for symbol j:
                    # ext_var_j = 1 / gain_j - v_tilde_j, ext_mean_j = s_tilde_soft_j + (1 / gain_j) * h_j^H C_y^{-1} r_res!
                    ext_var = np.maximum(1.0 / np.maximum(gain_j, 1e-4) - v_tilde, 1e-4)
                    s_ext_unb = s_tilde_soft + (1.0 / np.maximum(gain_j, 1e-4)) * (C_inv_H.conj().T @ r_res)
                    ev_ext = ext_var
                fer["cand_ant_linf_vpp"] += int(np.any(bk[:k_bits] != msgs[k]))

        best_bo_o = min(fer["dpd_bo_ofdm"].values()) / tot
        best_bo_s = min(fer["dpd_bo_sc"].values()) / tot
        best_bo_o_arg = min(fer["dpd_bo_ofdm"], key=fer["dpd_bo_ofdm"].get)
        best_bo_s_arg = min(fer["dpd_bo_sc"], key=fer["dpd_bo_sc"].get)
        print(
            f"SNR={snr_db:4.1f}dB | Clean={fer['clean_lin']/tot:.3f} You22={fer['you22_ofdm']/tot:.3f} "
            f"BestBO_OFDM={best_bo_o:.3f}({best_bo_o_arg}dB) BestBO_SC={best_bo_s:.3f}({best_bo_s_arg}dB) "
            f"AlSafadiCS={fer['alsafadi_cs_turbo']/tot:.3f} BanelliTHP={fer['banelli09_thp']/tot:.3f} "
            f"Cand_AntLinfVPP={fer['cand_ant_linf_vpp']/tot:.3f}"
        )
    print(f"Elapsed: {time.time() - t0:.2f}s")

if __name__ == "__main__":
    main()
