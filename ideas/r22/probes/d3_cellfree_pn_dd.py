#!/usr/bin/env python3
"""Draft d3 probe: Distributed / Cell-Free High-Mobility Uplink under Separate AP & UE LOs
Anchored on Wu, Sanguinetti, Keskin, Gustavsson, Graell i Amat & Wymeersch (arXiv:2410.18722v2, Jun 2025)
and Nguyen & Nguyen (arXiv:2611.18947v1, Nov 2026).
Tests Clean, Wu25_CPE, PilotSubspace, R3_JointGN_Turbo (full coupled (L+K)N Wiener MAP + LDPC Turbo), and Genie_TruePN.
"""
import time
import numpy as np
from concurrent.futures import ProcessPoolExecutor

def make_ldpc(n_bits, rate=2/3, wc=3, seed=2026):
    rng = np.random.default_rng(seed)
    m = int(round(n_bits * (1.0 - rate)))
    k = n_bits - m
    while True:
        H = np.zeros((m, n_bits), dtype=np.uint8)
        row_counts = np.zeros(m, dtype=int)
        for col in range(n_bits):
            probs = np.exp(-0.5 * row_counts); probs /= probs.sum()
            rows = rng.choice(m, size=wc, replace=False, p=probs)
            H[rows, col] = 1; row_counts[rows] += 1
        H_work = H.copy()
        ok_rank = True
        for r in range(m):
            piv_r, piv_c = -1, -1
            for c_try in list(range(k + r, n_bits)) + list(range(0, k + r)):
                cand = np.where(H_work[r:, c_try] == 1)[0]
                if len(cand) > 0:
                    piv_r = r + cand[0]; piv_c = c_try; break
            if piv_r < 0:
                ok_rank = False; break
            if piv_r != r:
                H_work[[r, piv_r]] = H_work[[piv_r, r]]
            if piv_c != k + r:
                H_work[:, [k + r, piv_c]] = H_work[:, [piv_c, k + r]]
                H[:, [k + r, piv_c]] = H[:, [piv_c, k + r]]
            other = np.where(H_work[:, k + r] == 1)[0]
            for o in other:
                if o != r:
                    H_work[o] ^= H_work[r]
        if ok_rank:
            break
    A_gf2 = H_work[:, :k]
    chk_cols = [np.where(H[r] == 1)[0] for r in range(m)]
    max_deg = max(len(c) for c in chk_cols)
    edges = np.full((m, max_deg), -1, dtype=int)
    mask = np.zeros((m, max_deg), dtype=bool)
    for r, cols in enumerate(chk_cols):
        edges[r, :len(cols)] = cols
        mask[r, :len(cols)] = True
    return H, A_gf2, k, m, edges, mask

def ldpc_encode(msg, A_gf2):
    return np.concatenate([msg, (A_gf2 @ msg) & 1])

def ldpc_decode_nms(llr, H, edges, mask, n_iter=20, alpha=0.8):
    m, max_deg = edges.shape
    c2v = np.zeros((m, max_deg), dtype=float)
    post = llr.copy()
    for _ in range(n_iter):
        hard = (post < 0).astype(np.uint8)
        if np.all(((H @ hard) & 1) == 0):
            return hard, post, True
        v2c = np.where(mask, post[np.maximum(edges, 0)] - c2v, 1e9)
        sgn = np.where(mask, np.where(v2c >= 0, 1.0, -1.0), 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True)
        abs_v = np.abs(v2c)
        idx_min1 = np.argmin(abs_v, axis=1)
        min1 = abs_v[np.arange(m), idx_min1][:, None]
        abs_v2 = abs_v.copy(); abs_v2[np.arange(m), idx_min1] = 1e9
        min2 = np.min(abs_v2, axis=1, keepdims=True)
        mag = np.where(np.arange(max_deg)[None, :] == idx_min1[:, None], min2, min1)
        c2v = np.where(mask, alpha * prod_sgn * sgn * np.minimum(mag, 25.0), 0.0)
        post = llr.copy()
        np.add.at(post, edges[mask], c2v[mask])
    hard = (post < 0).astype(np.uint8)
    return hard, post, bool(np.all(((H @ hard) & 1) == 0))

# Build 64-QAM Gray table
PAM8 = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=float)
GRAY8 = np.array([[0,0,0],[0,0,1],[0,1,1],[0,1,0],[1,1,0],[1,1,1],[1,0,1],[1,0,0]], dtype=int)
G64 = np.zeros(64, dtype=complex)
BITS64 = np.zeros((64, 6), dtype=int)
for _i in range(8):
    for _q in range(8):
        _idx = 8*_i + _q
        G64[_idx] = (PAM8[_i] + 1j * PAM8[_q]) / np.sqrt(42.0)
        BITS64[_idx, :3] = GRAY8[_i]; BITS64[_idx, 3:] = GRAY8[_q]

def demap_llr(xh, eff_var):
    # xh: (Nd,), eff_var: scalar or (Nd,)
    ev = np.maximum(eff_var, 1e-5)
    if np.ndim(ev) == 0:
        d2 = np.abs(xh[:, None] - G64[None, :])**2 / ev
    else:
        d2 = np.abs(xh[:, None] - G64[None, :])**2 / ev[:, None]
    llrs = np.zeros((len(xh), 6), dtype=float)
    for b in range(6):
        m0 = (BITS64[:, b] == 0)
        llrs[:, b] = np.clip(-np.min(d2[:, m0], axis=1) + np.min(d2[:, ~m0], axis=1), -25.0, 25.0)
    return llrs.ravel()

def soft_symbols_from_llr(post_llr):
    L = post_llr.reshape(-1, 6)
    p1 = 1.0 / (1.0 + np.exp(np.clip(L, -25.0, 25.0))); p0 = 1.0 - p1
    log_ps = np.log(np.maximum(p0, 1e-12)) @ (1 - BITS64.T) + np.log(np.maximum(p1, 1e-12)) @ BITS64.T
    log_ps -= np.max(log_ps, axis=1, keepdims=True)
    ps = np.exp(log_ps); ps /= np.sum(ps, axis=1, keepdims=True)
    mu = ps @ G64
    var = np.maximum((ps @ (np.abs(G64)**2)) - np.abs(mu)**2, 0.0)
    return mu, var

def verify_wu25_anchor():
    """Red Line 1: Verify Wu, Sanguinetti & Wymeersch (2025) Prop. 1 Eq. (6) & (11) CPE power E[|J_0|^2]."""
    rng = np.random.default_rng(1234)
    N = 256; fs = 30e3 * N; df = 2000.0
    sig2 = 2 * np.pi * df / fs  # combined sigma_phi^2 + sigma_theta^2
    # Analytical E[|J_0|^2] = (1/N^2) sum_{n1,n2} exp(-sig2/2 * |n1 - n2|)
    idx = np.arange(N)
    theo = np.mean(np.exp(-0.5 * sig2 * np.abs(idx[:, None] - idx[None, :])))
    # MC over 5000 realizations
    ph = np.cumsum(rng.normal(0, np.sqrt(sig2), size=(5000, N)), axis=1)
    mc = np.mean(np.abs(np.mean(np.exp(1j * ph), axis=1))**2)
    print(f"[Anchor Wu25 Prop.1] E[|J_0|^2]: theo={theo:.5f}, MC={mc:.5f}, rel_err={abs(theo-mc)/theo:.3e}")

def run_trial(args):
    seed, snr_db, df_hz, L_ap, K_ue = args
    rng = np.random.default_rng(seed)
    N = 256; L_cpp = 5; n_idx = np.arange(N); fs = 30e3 * N
    delays = np.array([0, 1, 2]); P = len(delays)
    pdp = np.exp(-0.4 * delays); pdp /= pdp.sum()
    c1 = 5.0 / (2 * N); c2 = 1.0 / (2 * N)
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n_idx**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n_idx**2))
    AH = A.conj().T

    # 4 UEs share 1 pilot+guard zone of width 96 bins (Nd = 160 data symbols = 960 coded bits per UE)
    # Pilot positions: 0, 22, 44, 66 -> each shift -2*N*c1*l in [-10..0] +-4 -> disjoint windows!
    pilot_pos = np.array([14 + 20 * k for k in range(K_ue)])  # 14, 34, 54, 74
    # Pilot k spreads into [pilot_pos[k] - 14 .. pilot_pos[k] + 4] -> inside [0 .. 78]!
    # Data starts at 85 up to 244 (160 symbols): shift [-14, +4] maps [85..244] into [71..248]? Wait:
    # Let's check exact non-overlap: if pilot_pos = [16, 36, 56, 76], pilot obs window k is [p_k - 14 .. p_k + 4] -> union in [2 .. 80].
    # For data m not to spill into [2 .. 80] under shift [-14 .. +4]: m - 14 >= 81 -> m >= 95, and m + 4 <= 256 + 1 = 257 -> m <= 254!
    pilot_pos = np.array([16 + 20 * k for k in range(K_ue)])
    mask_g = np.zeros(N, dtype=bool); mask_g[:96] = True  # data_pos = 96..255 (Nd = 160!)
    data_pos = np.where(~mask_g)[0]; Nd = len(data_pos)
    Ep = 1.5 * (96.0 / K_ue)
    dscale = np.sqrt((N - Ep) / Nd)

    H_ldpc, A_gf2, k_bits, _, edges, mask = make_ldpc(Nd * 6, rate=2/3, wc=3, seed=2026)

    n_pre = np.arange(-L_cpp, 0)
    cpp_ph = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_pre))
    def prepend_cpp(s_body):
        return np.concatenate([s_body[N - L_cpp:] * cpp_ph, s_body])

    # Generate K_ue messages and waveforms
    msgs = []; s_bodies = np.zeros((K_ue, N), dtype=complex); s_fulls = np.zeros((K_ue, L_cpp + N), dtype=complex)
    sp_bodies = np.zeros((K_ue, N), dtype=complex)
    for k in range(K_ue):
        msg = rng.integers(0, 2, size=k_bits, dtype=np.uint8)
        msgs.append(msg)
        cw = ldpc_encode(msg, A_gf2).reshape(Nd, 6)
        si = np.zeros(Nd, dtype=int)
        for idx_s in range(64):
            si[np.all(cw == BITS64[idx_s], axis=1)] = idx_s
        xk = np.zeros(N, dtype=complex); xk[pilot_pos[k]] = np.sqrt(Ep); xk[data_pos] = dscale * G64[si]
        s_bodies[k] = AH @ xk
        s_fulls[k] = prepend_cpp(s_bodies[k])
        xpk = np.zeros(N, dtype=complex); xpk[pilot_pos[k]] = np.sqrt(Ep)
        sp_bodies[k] = AH @ xpk

    # Generate doubly-dispersive channels (L_ap x K_ue x P) with cell-free large-scale lognormal/shadowing spread (0..6 dB)
    lsf = 10.0 ** (rng.uniform(-3.0, 3.0, size=(L_ap, K_ue)) / 10.0)
    lsf /= np.mean(lsf, axis=0, keepdims=True)  # normalize average rx power per UE across APs
    h_true = np.zeros((L_ap, K_ue, P), dtype=complex)
    nu_true = np.zeros((L_ap, K_ue, P), dtype=float)
    for l in range(L_ap):
        for k in range(K_ue):
            g = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2) * np.sqrt(pdp)
            g = g / np.linalg.norm(g) * np.sqrt(lsf[l, k])
            h_true[l, k] = g
            nu_true[l, k] = 0.85 * np.cos(rng.uniform(0, 2*np.pi, P))  # known or pilot-tracked fractional Doppler

    # Separate Wiener LOs at K_ue UEs and L_ap APs
    sig_w = np.sqrt(2 * np.pi * df_hz / fs)
    theta_full = np.cumsum(rng.normal(0, sig_w, size=(K_ue, L_cpp + N)), axis=1)
    phi_body = np.cumsum(rng.normal(0, sig_w, size=(L_ap, N)), axis=1)
    # Anchor gauge: subtract initial phase at n=0 into effective channel, with phi_body[0,0]=0
    theta_full -= theta_full[:, [L_cpp]]
    phi_body -= phi_body[:, [0]]
    theta_body = theta_full[:, L_cpp:]

    sigma2 = 10.0 ** (-snr_db / 10.0)
    w_noise = (rng.standard_normal((L_ap, N)) + 1j * rng.standard_normal((L_ap, N))) * np.sqrt(sigma2 / 2.0)

    def build_H_link(nu_lk, h_lk, th_body=None, ph_b=None):
        Ht = np.zeros((N, N), dtype=complex)
        for d, v, g in zip(delays, nu_lk, h_lk):
            idx = (n_idx - d) % N
            cpp = np.where(n_idx < d, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - d))), 1.0)
            Ht[n_idx, idx] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N)
        if th_body is not None:
            Ht = Ht @ np.diag(np.exp(1j * th_body))
        if ph_b is not None:
            Ht = np.diag(np.exp(1j * ph_b)) @ Ht
        return Ht

    # Observations: Clean vs PN-impaired
    r_clean = np.zeros((L_ap, N), dtype=complex)
    r_imp = np.zeros((L_ap, N), dtype=complex)
    for l in range(L_ap):
        acc_c = np.zeros(N, dtype=complex)
        acc_i = np.zeros(N, dtype=complex)
        for k in range(K_ue):
            z_k = np.exp(1j * theta_full[k]) * s_fulls[k]
            for d, v, g in zip(delays, nu_true[l, k], h_true[l, k]):
                dop = np.exp(1j * 2 * np.pi * v * n_idx / N)
                acc_c += g * dop * s_fulls[k, L_cpp + n_idx - d]
                acc_i += g * dop * z_k[L_cpp + n_idx - d]
        r_clean[l] = acc_c + w_noise[l]
        r_imp[l] = np.exp(1j * phi_body[l]) * acc_i + w_noise[l]

    # Helper: given per-AP/UE phase estimates (th_est, ph_est), estimate channels from disjoint pilot windows & run LMMSE + LDPC
    win_masks = []
    for k in range(K_ue):
        wm = np.zeros(N, dtype=bool)
        wm[pilot_pos[k] - 14 : pilot_pos[k] + 5] = True
        win_masks.append(wm)

    def est_h_and_detect(r_obs, th_est, ph_est, noise_reg):
        # Estimate h_hat[l, k] on pilot window k
        h_hat = np.zeros((L_ap, K_ue, P), dtype=complex)
        H_big = np.zeros((L_ap * N, K_ue * Nd), dtype=complex)
        r_sub_pil = np.zeros((L_ap, N), dtype=complex)
        for l in range(L_ap):
            r_unrot = r_obs[l] * np.exp(-1j * ph_est[l])
            y_unrot = A @ r_unrot
            r_rem = r_obs[l].copy()
            for k in range(K_ue):
                wm = win_masks[k]
                sp_rot = np.exp(1j * th_est[k]) * sp_bodies[k]
                Phi = np.column_stack([A @ (build_H_link([v], [1.0]) @ sp_rot) for d, v in zip([0], [0])])  # placeholder overwritten below
                cols = []
                for d, v in zip(delays, nu_true[l, k]):
                    idx = (n_idx - d) % N
                    cpp = np.where(n_idx < d, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - d))), 1.0)
                    cols.append((A @ (cpp * np.exp(1j * 2 * np.pi * v * n_idx / N) * sp_rot[idx]))[wm])
                Phi = np.column_stack(cols)
                hk, _, _, _ = np.linalg.lstsq(Phi, y_unrot[wm], rcond=None)
                h_hat[l, k] = hk
                Hlk = build_H_link(nu_true[l, k], hk, th_est[k], ph_est[l]) @ AH
                r_rem -= Hlk[:, pilot_pos[k]] * np.sqrt(Ep)
                H_big[l*N:(l+1)*N, k*Nd:(k+1)*Nd] = dscale * Hlk[:, data_pos]
            r_sub_pil[l] = r_rem
        r_vec = r_sub_pil.ravel()
        G = H_big.conj().T @ H_big + noise_reg * np.eye(K_ue * Nd)
        xh_all = np.linalg.solve(G, H_big.conj().T @ r_vec)
        # Post-MMSE effective variance per symbol
        G_inv_diag = np.real(np.diag(np.linalg.inv(G)))
        # Wait: for unit-variance symbols x, MMSE error var is G_inv_diag * noise_reg / (1 - G_inv_diag * noise_reg)
        rho = np.clip(1.0 - noise_reg * G_inv_diag, 0.05, 0.9999)
        xh_unb = xh_all / rho
        ev_sym = np.maximum((1.0 - rho) / rho, 1e-4)

        errs = 0
        mus = np.zeros((K_ue, Nd), dtype=complex)
        oks = []
        for k in range(K_ue):
            xk_h = xh_unb[k*Nd:(k+1)*Nd]
            ev_k = ev_sym[k*Nd:(k+1)*Nd]
            bk, post_k, ok_k = ldpc_decode_nms(demap_llr(xk_h, ev_k), H_ldpc, edges, mask)
            errs += int(np.any(bk[:k_bits] != msgs[k]))
            mus[k], _ = soft_symbols_from_llr(post_k)
            oks.append(ok_k)
        return errs, h_hat, mus, all(oks)

    res = {}
    # 0) Clean
    e_c, _, _, _ = est_h_and_detect(r_clean, np.zeros((K_ue, N)), np.zeros((L_ap, N)), sigma2)
    res["clean"] = e_c

    # 1) Wu25_CPE: pilot-based channel + CPE absorbed into h_hat[l,k] + inflated PN ICI covariance
    sig_ici = (2 * np.pi * df_hz / fs) * N / 3.0  # variance of intra-block Wiener residual around CPE
    e_wu, h_wu, mu_wu, _ = est_h_and_detect(r_imp, np.zeros((K_ue, N)), np.zeros((L_ap, N)), sigma2 + sig_ici)
    res["wu25_cpe"] = e_wu

    # 2) PilotSubspace_PN: estimate low-dim KL basis of (phi_l + theta_k) on pilot windows and factorize into phi_l, theta_k!
    R_w = (sig_w**2) * (np.minimum.outer(n_idx, n_idx) + 1.0)
    P_w = np.linalg.inv(R_w)
    eigv, U_kl = np.linalg.eigh(R_w)
    B_kl = U_kl[:, -8:] * np.sqrt(eigv[-8:])  # 8 dominant Wiener modes

    ph_ps = np.zeros((L_ap, N)); th_ps = np.zeros((K_ue, N))
    h_cur = h_wu.copy()
    for _it in range(4):
        # Update ph_ps[l] from all K_ue pilots at AP l
        for l in range(L_ap):
            u_pil = np.zeros(N, dtype=complex)
            for k in range(K_ue):
                u_pil += build_H_link(nu_true[l, k], h_cur[l, k], th_ps[k], None) @ sp_bodies[k]
            # Project onto pilot union mask [2..80]
            pm = np.zeros(N, dtype=bool); pm[2:81] = True
            y_obs = (A @ r_imp[l])[pm]
            y_hat = (A @ (np.exp(1j * ph_ps[l]) * u_pil))[pm]
            J = (A @ ((1j * np.exp(1j * ph_ps[l]) * u_pil)[:, None] * B_kl))[pm, :]
            Jr = np.vstack([J.real, J.imag]); er = np.concatenate([(y_obs - y_hat).real, (y_obs - y_hat).imag])
            ph_ps[l] += B_kl @ np.linalg.solve(Jr.T @ Jr + 0.1 * np.eye(8), Jr.T @ er)
        ph_ps -= ph_ps[0:1, :]  # gauge fix AP 0
        # Update th_ps[k] combining all L_ap APs on pilot window k!
        for k in range(K_ue):
            wm = win_masks[k]
            J_list = []; e_list = []
            for l in range(L_ap):
                H0 = np.diag(np.exp(1j * ph_ps[l])) @ build_H_link(nu_true[l, k], h_cur[l, k])
                z_pk = np.exp(1j * th_ps[k]) * sp_bodies[k]
                y_obs = (A @ r_imp[l])[wm]
                y_hat = (A @ (H0 @ z_pk))[wm]
                Jk = (A @ (H0 @ ((1j * z_pk)[:, None] * B_kl)))[wm, :]
                J_list.append(np.vstack([Jk.real, Jk.imag]))
                e_list.append(np.concatenate([(y_obs - y_hat).real, (y_obs - y_hat).imag]))
            Jr = np.vstack(J_list); er = np.concatenate(e_list)
            th_ps[k] += B_kl @ np.linalg.solve(Jr.T @ Jr + 0.1 * np.eye(8), Jr.T @ er)
        _, h_cur, _, _ = est_h_and_detect(r_imp, th_ps, ph_ps, sigma2 + 0.3 * sig_ici)

    e_ps, h_ps, mu_ps, ok_ps = est_h_and_detect(r_imp, th_ps, ph_ps, sigma2 + 0.15 * sig_ici)
    res["pilot_subspace"] = e_ps

    # 3) Steelman R3_JointGN_Turbo: Full-rank N-sample alternating/coupled Gauss-Newton MAP on all L_ap phi_l & K_ue theta_k + 4 LDPC Turbo rounds!
    ph_tb = ph_ps.copy(); th_tb = th_ps.copy(); mu_tb = mu_ps.copy(); h_tb = h_ps.copy()
    e_tb = e_ps
    for _tr in range(4):
        if ok_ps and _tr == 0:
            break
        # Reconstruct soft time-domain waveforms s_hat[k]
        s_hat = np.zeros((K_ue, N), dtype=complex)
        for k in range(K_ue):
            xk = np.zeros(N, dtype=complex); xk[pilot_pos[k]] = np.sqrt(Ep); xk[data_pos] = dscale * mu_tb[k]
            s_hat[k] = AH @ xk
        # Update each AP's full-rank N-sample phase trajectory phi_tb[l] (exact Wiener MAP!)
        for l in range(L_ap):
            u_l = np.zeros(N, dtype=complex)
            for k in range(K_ue):
                u_l += build_H_link(nu_true[l, k], h_tb[l, k], th_tb[k], None) @ s_hat[k]
            dph = np.angle(r_imp[l] * np.exp(-1j * ph_tb[l]) * np.conj(u_l))
            ev_l = max(float(np.mean(np.abs(r_imp[l] * np.exp(-1j * ph_tb[l]) - u_l)**2)), sigma2)
            w_l = 2.0 * (np.abs(u_l)**2) / ev_l
            ph_tb[l] += np.linalg.solve(np.diag(w_l) + P_w, w_l * dph)
        # Update each UE's full-rank N-sample phase trajectory theta_tb[k] across all L_ap APs!
        for k in range(K_ue):
            zk_hat = np.exp(1j * th_tb[k]) * s_hat[k]
            H_stack = []; r_res_stack = []
            for l in range(L_ap):
                rem_l = r_imp[l] * np.exp(-1j * ph_tb[l])
                for j in range(K_ue):
                    if j != k:
                        rem_l = rem_l - build_H_link(nu_true[l, j], h_tb[l, j], th_tb[j], None) @ s_hat[j]
                Hlk0 = build_H_link(nu_true[l, k], h_tb[l, k])
                rv_lk = rem_l - Hlk0 @ zk_hat
                J_lk = Hlk0 @ np.diag(1j * zk_hat)
                H_stack.append(np.vstack([J_lk.real, J_lk.imag]))
                r_res_stack.append(np.concatenate([rv_lk.real, rv_lk.imag]))
            Jr = np.vstack(H_stack); rr = np.concatenate(r_res_stack)
            ev_k = max(float(np.mean(rr**2) * 2.0), sigma2)
            th_tb[k] += np.linalg.solve(Jr.T @ Jr + 0.5 * ev_k * P_w, Jr.T @ rr)
        # Re-estimate channel & decode with LDPC!
        # Estimate residual effective noise variance
        res_pow = 0.0
        for l in range(L_ap):
            u_l = np.zeros(N, dtype=complex)
            for k in range(K_ue):
                u_l += build_H_link(nu_true[l, k], h_tb[l, k], th_tb[k], ph_tb[l]) @ s_hat[k]
            res_pow += float(np.mean(np.abs(r_imp[l] - u_l)**2))
        res_pow = max(res_pow / L_ap, sigma2)
        e_tb, h_tb, mu_tb, ok_tb = est_h_and_detect(r_imp, th_tb, ph_tb, res_pow)
        if ok_tb:
            break
    res["r3_jointgn_turbo"] = e_tb

    # 4) Genie_TruePN (True theta_body, phi_body + blind pilot channel estimation)
    e_g, _, _, _ = est_h_and_detect(r_imp, theta_body, phi_body, sigma2 + 0.002)
    res["genie_truepn"] = e_g
    return res

def main():
    t0 = time.time()
    verify_wu25_anchor()
    n_trials = 24
    for L_ap, K_ue, df_hz in [(6, 4, 2500.0), (4, 4, 2500.0)]:
        print(f"\n=== Config: L_ap={L_ap}, K_ue={K_ue}, df_PN={df_hz:.0f} Hz (64-QAM rate-2/3 LDPC, {n_trials} frames x {K_ue} UEs = {n_trials*K_ue} user-blocks) ===")
        for snr_db in [24.0, 28.0, 32.0]:
            tasks = [(10000 + int(snr_db*100) + i, snr_db, df_hz, L_ap, K_ue) for i in range(n_trials)]
            with ProcessPoolExecutor(max_workers=12) as ex:
                outs = list(ex.map(run_trial, tasks))
            tot = n_trials * K_ue
            sums = {k: sum(o[k] for o in outs) / tot for k in outs[0]}
            print(
                f"SNR={snr_db:4.1f}dB | UE-FER: Clean={sums['clean']:.3f} Wu25_CPE={sums['wu25_cpe']:.3f} "
                f"PilotSub={sums['pilot_subspace']:.3f} R3_JointGN_Turbo={sums['r3_jointgn_turbo']:.3f} "
                f"GeniePN={sums['genie_truepn']:.3f}"
            )
    print(f"Total elapsed: {time.time() - t0:.2f}s")

if __name__ == "__main__":
    main()
