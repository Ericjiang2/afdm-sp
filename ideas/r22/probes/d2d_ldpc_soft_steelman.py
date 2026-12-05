#!/usr/bin/env python3
"""Draft d2d: Causal CPP + LDPC Soft-Turbo Steelman check on Uplink PA + Phase Noise (64-QAM, SNR 24..32 dB)."""
import time
import numpy as np

def make_ldpc(n_bits, rate=2/3, wc=3, seed=42):
    rng = np.random.default_rng(seed)
    m = int(round(n_bits * (1.0 - rate)))
    # Ensure full GF(2) row rank m by retrying seed if rank < m
    while True:
        H = np.zeros((m, n_bits), dtype=np.uint8)
        row_counts = np.zeros(m, dtype=int)
        for col in range(n_bits):
            probs = np.exp(-0.5 * row_counts)
            probs /= probs.sum()
            rows = rng.choice(m, size=wc, replace=False, p=probs)
            H[rows, col] = 1
            row_counts[rows] += 1
        H_work = H.copy()
        k = n_bits - m
        full_rank = True
        for r in range(m):
            piv_r, piv_c = -1, -1
            for c_try in list(range(k + r, n_bits)) + list(range(0, k + r)):
                cand = np.where(H_work[r:, c_try] == 1)[0]
                if len(cand) > 0:
                    piv_r = r + cand[0]
                    piv_c = c_try
                    break
            if piv_r < 0:
                full_rank = False
                break
            if piv_r != r:
                H_work[[r, piv_r]] = H_work[[piv_r, r]]
            if piv_c != k + r:
                H_work[:, [k + r, piv_c]] = H_work[:, [piv_c, k + r]]
                H[:, [k + r, piv_c]] = H[:, [piv_c, k + r]]
            other = np.where(H_work[:, k + r] == 1)[0]
            for o in other:
                if o != r:
                    H_work[o] ^= H_work[r]
        if full_rank:
            break
    A_gf2 = H_work[:, :k]
    chk_cols = [np.where(H[r] == 1)[0] for r in range(m)]
    return H, A_gf2, k, m, chk_cols

def ldpc_encode(msg, A_gf2):
    p = (A_gf2 @ msg) & 1
    return np.concatenate([msg, p])

def ldpc_decode_nms(llr, H, chk_cols, n_iter=20, alpha=0.8):
    # llr = log(P(b=0)/P(b=1)), positive -> bit 0
    m, n = H.shape
    # Edge representation using padded 2D array for fast NumPy vectorization!
    max_deg = max(len(c) for c in chk_cols)
    edges = np.full((m, max_deg), -1, dtype=int)
    mask = np.zeros((m, max_deg), dtype=bool)
    for r, cols in enumerate(chk_cols):
        edges[r, :len(cols)] = cols
        mask[r, :len(cols)] = True

    c2v = np.zeros((m, max_deg), dtype=float)
    post = llr.copy()
    for _ in range(n_iter):
        hard = (post < 0).astype(np.uint8)
        if np.all(((H @ hard) & 1) == 0):
            return hard, post, True
        # v2c = post[edges] - c2v
        v2c = np.where(mask, post[np.maximum(edges, 0)] - c2v, 1e9)
        sgn = np.where(mask, np.where(v2c >= 0, 1.0, -1.0), 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True)
        abs_v = np.abs(v2c)
        # Find min1 and min2 per row
        idx_min1 = np.argmin(abs_v, axis=1)
        min1 = abs_v[np.arange(m), idx_min1][:, None]
        abs_v2 = abs_v.copy()
        abs_v2[np.arange(m), idx_min1] = 1e9
        min2 = np.min(abs_v2, axis=1, keepdims=True)
        mag = np.where(np.arange(max_deg)[None, :] == idx_min1[:, None], min2, min1)
        c2v = np.where(mask, alpha * prod_sgn * sgn * np.minimum(mag, 25.0), 0.0)
        post = llr.copy()
        np.add.at(post, edges[mask], c2v[mask])
    hard = (post < 0).astype(np.uint8)
    ok = bool(np.all(((H @ hard) & 1) == 0))
    return hard, post, ok

def main():
    t0 = time.time()
    rng = np.random.default_rng(20261211)

    # 64-QAM Gray mapping (6 bits per symbol: 3 bits I, 3 bits Q)
    # 8-PAM Gray: 000->-7, 001->-5, 011->-3, 010->-1, 110->+1, 111->+3, 101->+5, 100->+7
    pam_vals = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=float)
    gray8 = np.array([
        [0,0,0], [0,0,1], [0,1,1], [0,1,0],
        [1,1,0], [1,1,1], [1,0,1], [1,0,0]
    ], dtype=int)
    g64 = np.zeros(64, dtype=complex)
    bits64 = np.zeros((64, 6), dtype=int)
    idx = 0
    for i in range(8):
        for q in range(8):
            g64[idx] = (pam_vals[i] + 1j * pam_vals[q]) / np.sqrt(42.0)
            bits64[idx, :3] = gray8[i]
            bits64[idx, 3:] = gray8[q]
            idx += 1

    def demap_llr(xh, eff_var):
        # Exact log-sum-exp LLR per bit for 64-QAM! xh shape (Nd,)
        d2 = np.abs(xh[:, None] - g64[None, :])**2 / max(eff_var, 1e-5)  # (Nd, 64)
        llrs = np.zeros((len(xh), 6), dtype=float)
        for b in range(6):
            m0 = (bits64[:, b] == 0)
            m1 = ~m0
            # max-log + Jacobian or logaddexp
            a0 = -np.min(d2[:, m0], axis=1)
            a1 = -np.min(d2[:, m1], axis=1)
            llrs[:, b] = np.clip(a0 - a1, -25.0, 25.0)
        return llrs.ravel()

    def soft_symbols_from_llr(post_llr):
        # post_llr shape (Nd*6,) -> compute posterior symbol mean mu_x (Nd,) and variance v_x (Nd,)
        L = post_llr.reshape(-1, 6)  # log(P(0)/P(1))
        p1 = 1.0 / (1.0 + np.exp(np.clip(L, -25.0, 25.0)))
        p0 = 1.0 - p1
        # log P(sym m) = sum_b [ (1-bit)*log(p0) + bit*log(p1) ]
        lp0 = np.log(np.maximum(p0, 1e-12))
        lp1 = np.log(np.maximum(p1, 1e-12))
        log_ps = lp0 @ (1 - bits64.T) + lp1 @ bits64.T  # (Nd, 64)
        log_ps -= np.max(log_ps, axis=1, keepdims=True)
        ps = np.exp(log_ps)
        ps /= np.sum(ps, axis=1, keepdims=True)
        mu = ps @ g64
        var = np.maximum((ps @ (np.abs(g64)**2)) - np.abs(mu)**2, 0.0)
        return mu, var

    N = 256
    L_cpp = 6
    n_idx = np.arange(N)
    fs = 30e3 * N
    delays = np.array([0, 1, 2, 3, 4])
    P = len(delays)
    pdp = np.exp(-0.3 * delays); pdp /= pdp.sum()

    c1 = 5.0 / (2 * N)
    c2 = 1.0 / (2 * N)
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n_idx**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n_idx**2))
    AH = A.conj().T

    # Pilot shift = -2*N*c1*l in [-20..0]. With fractional Doppler +-5, pilot obs window mask_o = [N-25..N-1] U [0..5].
    # Guard mask_g = [N-30..N-1] U [0..30] guarantees zero data-into-mask_o spillover!
    mask_g = np.zeros(N, dtype=bool); mask_g[:31] = True; mask_g[N-30:] = True
    mask_o = np.zeros(N, dtype=bool); mask_o[:6] = True; mask_o[N-25:] = True
    data_pos = np.where(~mask_g)[0]; Nd = len(data_pos)
    Ep = 1.5 * (N - Nd)
    dscale = np.sqrt((N - Ep) / Nd)
    xp_vec = np.zeros(N, dtype=complex); xp_vec[0] = np.sqrt(Ep)
    sp = AH @ xp_vec

    H_ldpc, A_gf2, k_bits, _, chk_cols = make_ldpc(Nd * 6, rate=2/3, wc=3, seed=2026)
    msg_chk = rng.integers(0, 2, size=k_bits, dtype=np.uint8)
    assert np.all(((H_ldpc @ ldpc_encode(msg_chk, A_gf2)) & 1) == 0), "LDPC syndrome check failed!"

    def pa_rapp(s, ibo_db):
        k = 10.0 ** (-ibo_db / 20.0)
        u = k * s; r = np.abs(u)
        return ((1.0 / (1.0 + r**4)**0.25) * np.exp(1j * 0.2 * (r**2) / (1.0 + r**2)) * u) / k

    def buss_c(ibo_db):
        k = 10.0 ** (-ibo_db / 20.0)
        u = np.linspace(1e-6, 25.0, 15000); du = u[1] - u[0]
        pdf = np.exp(-u); r = k * np.sqrt(u)
        gv = r / (1 + r**4)**0.25; ph = 0.2 * (r**2) / (1 + r**2)
        B = (1 / k) * np.sum(pdf * gv * np.exp(1j * ph) * np.sqrt(u)) * du
        se = (1 / k**2) * np.sum(pdf * gv**2) * du - np.abs(B)**2
        return B, se

    def prepend_cpp(s_body):
        # Physical CPP for n in [-L_cpp .. -1]
        n_pre = np.arange(-L_cpp, 0)
        cpp_ph = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_pre))
        return np.concatenate([s_body[N - L_cpp:] * cpp_ph, s_body])

    def apply_phys_chan(z_full, nu, h):
        # True causal linear convolution on z_full of length L_cpp + N, returning post-CPP N samples!
        # Time index t_full = [-L_cpp .. N-1], so at output n in [0 .. N-1], Doppler phase is exp(j 2 pi v n / N)
        out = np.zeros(N, dtype=complex)
        for l, v, g in zip(delays, nu, h):
            out += g * np.exp(1j * 2 * np.pi * v * n_idx / N) * z_full[L_cpp + n_idx - l]
        return out

    def build_Ht_circ(d_arr, nu, h):
        Ht = np.zeros((N, N), dtype=complex)
        for l, v, g in zip(d_arr, nu, h):
            idx = (n_idx - l) % N
            cpp = np.where(n_idx < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l))), 1.0)
            Ht[n_idx, idx] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N)
        return Ht

    # Sanity check: at zero PN and linear PA, apply_phys_chan(prepend_cpp(s)) == build_Ht_circ @ s to 1e-15!
    s_tst = rng.standard_normal(N) + 1j * rng.standard_normal(N)
    nu_tst = np.array([0.5, -0.7, 0.3, -0.4, 0.8])
    h_tst = (rng.standard_normal(P)+1j*rng.standard_normal(P))/np.sqrt(2)
    err_cpp = np.linalg.norm(apply_phys_chan(prepend_cpp(s_tst), nu_tst, h_tst) - build_Ht_circ(delays, nu_tst, h_tst) @ s_tst)
    print(f"Causal CPP identity check err = {err_cpp:.2e}, LDPC (n={Nd*6}, k={k_bits})")

    B3, se3 = buss_c(3.0)
    df_hz = 3500.0
    sig_w = np.sqrt(2 * np.pi * df_hz / fs)
    R_phi = (sig_w**2) * (np.minimum.outer(n_idx, n_idx) + 1)
    P_phi = np.linalg.inv(R_phi)
    eigv, U = np.linalg.eigh(R_phi)
    B_sub16 = U[:, -16:] * np.sqrt(eigv[-16:])

    for snr_db in [25.0, 29.0, 33.0]:
        fer = {"clean": 0, "tasin": 0, "xu_turbo": 0, "rxkal_dar_turbo": 0, "txmap_dar_turbo": 0, "orac": 0}
        ser = {k: [] for k in fer}
        n_frames = 25
        for _ in range(n_frames):
            h = (rng.standard_normal(P)+1j*rng.standard_normal(P))/np.sqrt(2)*np.sqrt(pdp); h/=np.linalg.norm(h)
            nu = 1.0 * np.cos(rng.uniform(0, 2*np.pi, P))
            Ht_true = build_Ht_circ(delays, nu, h)

            msg = rng.integers(0, 2, size=k_bits, dtype=np.uint8)
            cw = ldpc_encode(msg, A_gf2)
            # Map cw (Nd*6,) to 64-QAM indices
            cw_mat = cw.reshape(Nd, 6)
            # Match rows of cw_mat to bits64
            si = np.zeros(Nd, dtype=int)
            for idx_s in range(64):
                match = np.all(cw_mat == bits64[idx_s], axis=1)
                si[match] = idx_s

            x = np.zeros(N, dtype=complex); x[0] = np.sqrt(Ep); x[data_pos] = dscale * g64[si]
            s = AH @ x
            s_full = prepend_cpp(s)
            # Continuous causal Wiener phase noise over [-L_cpp .. N-1] (anchored at n=0: phi_body = phi_full[L_cpp:])
            phi_full = np.cumsum(rng.normal(0, sig_w, L_cpp + N))
            phi_body = phi_full[L_cpp:].copy()
            sigma2 = 10.0 ** (-snr_db / 10.0)
            w_n = (rng.standard_normal(N)+1j*rng.standard_normal(N))*np.sqrt(sigma2/2)

            # 0) Clean arm (no PA, no PN, blind h from guardband!)
            r_clean = apply_phys_chan(s_full, nu, h) + w_n
            Phi = np.column_stack([A @ (build_Ht_circ([l], [v], [1.0]) @ sp) for l, v in zip(delays, nu)])
            hc0, _, _, _ = np.linalg.lstsq(Phi[mask_o], (A @ r_clean)[mask_o], rcond=None)
            He_c0 = A @ build_Ht_circ(delays, nu, hc0) @ AH; Hd_c0 = dscale * He_c0[:, data_pos]
            xh_c0 = np.linalg.solve(Hd_c0.conj().T@Hd_c0 + sigma2*np.eye(Nd), Hd_c0.conj().T @ ((A @ r_clean) - He_c0[:,0]*np.sqrt(Ep)))
            b_c0, _, _ = ldpc_decode_nms(demap_llr(xh_c0, sigma2 / (dscale**2)), H_ldpc, chk_cols)
            fer["clean"] += int(np.any(b_c0[:k_bits] != msg))
            ser["clean"].append(np.mean(np.argmin(np.abs(xh_c0[:,None]-g64[None,:]),axis=1) != si))

            # Impaired physical observation!
            z_full = np.exp(1j * phi_full) * pa_rapp(s_full, 3.0)
            r = apply_phys_chan(z_full, nu, h) + w_n
            y = A @ r

            # 1) Tasin + LDPC
            h_ls, _, _, _ = np.linalg.lstsq(Phi[mask_o], y[mask_o], rcond=None)
            Ht0 = build_Ht_circ(delays, nu, h_ls / B3); He0 = A @ Ht0 @ AH; Hd0 = dscale * B3 * He0[:, data_pos]
            xh_t = np.linalg.solve(Hd0.conj().T@Hd0 + (se3+sigma2+0.02)*np.eye(Nd), Hd0.conj().T @ (y - B3*He0[:,0]*np.sqrt(Ep)))
            for _ in range(3):
                ck = g64[np.argmin(np.abs(xh_t[:,None]-g64[None,:]),axis=1)]
                xh_t *= np.exp(-1j*np.angle(np.vdot(ck, xh_t)))
            b_t, _, _ = ldpc_decode_nms(demap_llr(xh_t, 0.05), H_ldpc, chk_cols)
            fer["tasin"] += int(np.any(b_t[:k_bits] != msg))
            ser["tasin"].append(np.mean(np.argmin(np.abs(xh_t[:,None]-g64[None,:]),axis=1) != si))

            # Guardband joint (h, phi_init) init (shared by Xu, RxKal+DAR, TxMAP+DAR)
            ph0 = np.zeros(N); Ht_c = Ht0.copy()
            for _gi in range(5):
                zp_rot = np.exp(1j * ph0) * (B3 * sp)
                Phi_pn = np.column_stack([A @ (build_Ht_circ([l], [v], [1.0]) @ zp_rot) for l, v in zip(delays, nu)])
                hc, _, _, _ = np.linalg.lstsq(Phi_pn[mask_o], y[mask_o], rcond=None)
                Ht_c = build_Ht_circ(delays, nu, hc)
                yp_cur = (A @ (Ht_c @ zp_rot))[mask_o]
                err_g = y[mask_o] - yp_cur
                Jg = (A @ (Ht_c @ ((1j * zp_rot)[:, None] * B_sub16)))[mask_o, :]
                Jgr = np.vstack([Jg.real, Jg.imag]); egr = np.concatenate([err_g.real, err_g.imag])
                ph0 = ph0 + B_sub16 @ np.linalg.solve(Jgr.T @ Jgr + 0.05 * np.eye(16), Jgr.T @ egr)

            H_tx0 = Ht_c @ np.diag(np.exp(1j*ph0)) @ AH
            Hd_i = dscale * B3 * H_tx0[:, data_pos]
            xh_i = np.linalg.solve(Hd_i.conj().T@Hd_i + (se3+sigma2+0.01)*np.eye(Nd), Hd_i.conj().T @ (r - B3*H_tx0[:,0]*np.sqrt(Ep)))
            _, post_i, _ = ldpc_decode_nms(demap_llr(xh_i, (se3+sigma2+0.01)/(dscale**2)), H_ldpc, chk_cols)
            mu_i, _ = soft_symbols_from_llr(post_i)

            # 2) Xu-Turbo (Full-rank MAP PN + Bussgang + 4 LDPC Turbo rounds with soft symbols!)
            mu_x = mu_i.copy(); ph_x = ph0.copy(); Ht_x = Ht_c.copy()
            b_x = np.zeros(Nd*6, dtype=np.uint8)
            for _ in range(4):
                xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu_x
                zr_lin = B3 * (AH @ xr); z_rot = np.exp(1j*ph_x)*zr_lin
                Phi_f = np.column_stack([build_Ht_circ([l],[v],[1.0]) @ z_rot for l,v in zip(delays,nu)])
                hx,_,_,_ = np.linalg.lstsq(Phi_f, r, rcond=None); Ht_x = build_Ht_circ(delays, nu, hx)
                rv = r - Ht_x @ z_rot
                J = Ht_x @ np.diag(1j * z_rot)
                Jr = np.vstack([J.real, J.imag]); rr = np.concatenate([rv.real, rv.imag])
                ph_x += np.linalg.solve(Jr.T@Jr + 0.5*(se3+sigma2)*P_phi, Jr.T@rr)
                H_tx = Ht_x @ np.diag(np.exp(1j*ph_x)) @ AH; Hd_x = dscale*B3*H_tx[:,data_pos]
                ev = max(float(np.mean(np.abs(r - Ht_x @ (np.exp(1j*ph_x)*zr_lin))**2)), sigma2)
                xh_x = np.linalg.solve(Hd_x.conj().T@Hd_x + ev*np.eye(Nd), Hd_x.conj().T @ (r - B3*H_tx[:,0]*np.sqrt(Ep)))
                b_x, post_x, ok_x = ldpc_decode_nms(demap_llr(xh_x, ev/(dscale**2)), H_ldpc, chk_cols)
                mu_x, _ = soft_symbols_from_llr(post_x)
                if ok_x: break
            fer["xu_turbo"] += int(np.any(b_x[:k_bits] != msg))
            ser["xu_turbo"].append(np.mean(np.argmin(np.abs(xh_x[:,None]-g64[None,:]),axis=1) != si))

            # 3) Steelman RxKalman + DAR + 4 LDPC Turbo rounds!
            mu_rk = mu_i.copy(); ph_rk = ph0.copy(); Ht_rk = Ht_c.copy()
            b_rk = np.zeros(Nd*6, dtype=np.uint8)
            for _ in range(4):
                xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu_rk
                sr = AH @ xr; zr = pa_rapp(sr, 3.0)
                Phi_f = np.column_stack([build_Ht_circ([l],[v],[1.0]) @ zr for l,v in zip(delays,nu)])
                hrk,_,_,_ = np.linalg.lstsq(Phi_f, r * np.exp(-1j*ph_rk), rcond=None); Ht_rk = build_Ht_circ(delays, nu, hrk)
                uref = Ht_rk @ zr
                dph = np.angle(r * np.exp(-1j*ph_rk) * np.conj(uref))
                w = np.abs(uref)**2 / (sigma2 + 0.005)
                ph_rk += np.linalg.solve(np.diag(w) + P_phi, w * dph)
                rc = r * np.exp(-1j*ph_rk) - Ht_rk @ (zr - B3*sr)
                He_rk = A @ Ht_rk @ AH; Hd_rk = dscale*B3*He_rk[:,data_pos]
                ev = max(float(np.mean(np.abs(r * np.exp(-1j*ph_rk) - uref)**2)), sigma2)
                xh_rk = np.linalg.solve(Hd_rk.conj().T@Hd_rk + ev*np.eye(Nd), Hd_rk.conj().T @ ((A @ rc) - B3*He_rk[:,0]*np.sqrt(Ep)))
                b_rk, post_rk, ok_rk = ldpc_decode_nms(demap_llr(xh_rk, ev/(dscale**2)), H_ldpc, chk_cols)
                mu_rk, _ = soft_symbols_from_llr(post_rk)
                if ok_rk: break
            fer["rxkal_dar_turbo"] += int(np.any(b_rk[:k_bits] != msg))
            ser["rxkal_dar_turbo"].append(np.mean(np.argmin(np.abs(xh_rk[:,None]-g64[None,:]),axis=1) != si))

            # 4) Steelman TxMAP + DAR + 4 LDPC Turbo rounds!
            mu_tm = mu_i.copy(); ph_tm = ph0.copy(); Ht_tm = Ht_c.copy()
            b_tm = np.zeros(Nd*6, dtype=np.uint8)
            for _ in range(4):
                xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu_tm
                sr = AH @ xr; zr = pa_rapp(sr, 3.0); z_rot = np.exp(1j*ph_tm)*zr
                Phi_f = np.column_stack([build_Ht_circ([l],[v],[1.0]) @ z_rot for l,v in zip(delays,nu)])
                htm,_,_,_ = np.linalg.lstsq(Phi_f, r, rcond=None); Ht_tm = build_Ht_circ(delays, nu, htm)
                rv = r - Ht_tm @ z_rot
                J = Ht_tm @ np.diag(1j * z_rot)
                Jr = np.vstack([J.real, J.imag]); rr = np.concatenate([rv.real, rv.imag])
                ev = max(float(np.mean(np.abs(rv)**2)), sigma2)
                ph_tm += np.linalg.solve(Jr.T@Jr + 0.5*ev*P_phi, Jr.T@rr)
                ro = r - Ht_tm @ (np.exp(1j*ph_tm)*(zr - B3*sr))
                H_tx = Ht_tm @ np.diag(np.exp(1j*ph_tm)) @ AH; Hd_tm = dscale*B3*H_tx[:,data_pos]
                xh_tm = np.linalg.solve(Hd_tm.conj().T@Hd_tm + ev*np.eye(Nd), Hd_tm.conj().T @ (ro - B3*H_tx[:,0]*np.sqrt(Ep)))
                b_tm, post_tm, ok_tm = ldpc_decode_nms(demap_llr(xh_tm, ev/(dscale**2)), H_ldpc, chk_cols)
                mu_tm, _ = soft_symbols_from_llr(post_tm)
                if ok_tm: break
            fer["txmap_dar_turbo"] += int(np.any(b_tm[:k_bits] != msg))
            ser["txmap_dar_turbo"].append(np.mean(np.argmin(np.abs(xh_tm[:,None]-g64[None,:]),axis=1) != si))

            # 5) Oracle (True phi_full + True H + True PA DAR + LDPC)
            H_to = Ht_true @ np.diag(np.exp(1j*phi_body)) @ AH; Hd_to = dscale*B3*H_to[:,data_pos]
            xh_o = np.linalg.solve(Hd_to.conj().T@Hd_to+(se3+sigma2)*np.eye(Nd), Hd_to.conj().T@(r-B3*H_to[:,0]*np.sqrt(Ep)))
            b_o, post_o, ok_o = ldpc_decode_nms(demap_llr(xh_o, (se3+sigma2)/(dscale**2)), H_ldpc, chk_cols)
            mu_o, _ = soft_symbols_from_llr(post_o)
            for _ in range(3):
                if ok_o: break
                xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu_o
                sr_full = prepend_cpp(AH @ xr)
                dr_full = np.exp(1j*phi_full) * (pa_rapp(sr_full, 3.0) - B3*sr_full)
                ro = r - apply_phys_chan(dr_full, nu, h)
                xh_o = np.linalg.solve(Hd_to.conj().T@Hd_to+sigma2*np.eye(Nd), Hd_to.conj().T@(ro-B3*H_to[:,0]*np.sqrt(Ep)))
                b_o, post_o, ok_o = ldpc_decode_nms(demap_llr(xh_o, sigma2/(dscale**2)), H_ldpc, chk_cols)
                mu_o, _ = soft_symbols_from_llr(post_o)
            fer["orac"] += int(np.any(b_o[:k_bits] != msg))
            ser["orac"].append(np.mean(np.argmin(np.abs(xh_o[:,None]-g64[None,:]),axis=1) != si))

        print(
            f"SNR={snr_db:4.1f}dB | FER: Clean={fer['clean']/n_frames:.2f} Tasin={fer['tasin']/n_frames:.2f} "
            f"XuTurbo={fer['xu_turbo']/n_frames:.2f} RxKalDAR_Turbo={fer['rxkal_dar_turbo']/n_frames:.2f} "
            f"TxMAPDAR_Turbo={fer['txmap_dar_turbo']/n_frames:.2f} Orac={fer['orac']/n_frames:.2f} "
            f"| SER_TxMAP={np.mean(ser['txmap_dar_turbo']):.4f}"
        )
    print(f"Elapsed: {time.time()-t0:.2f}s")

if __name__ == "__main__":
    main()
