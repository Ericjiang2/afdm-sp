#!/usr/bin/env python3
"""Draft d1 clean exact probe: Uplink blind PA nonlinearity vs R1-tuned Tasin'26 & Steelman Blind-DAR."""
import time
import numpy as np

def main():
    t0 = time.time()
    rng = np.random.default_rng(20261206)

    pam64 = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=float)
    grid64 = (pam64[:, None] + 1j * pam64[None, :]).ravel() / np.sqrt(42.0)

    N = 256
    n_idx = np.arange(N)
    c1 = 5.0 / (2 * N)
    c2 = 1.0 / (2 * np.pi * N)
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n_idx**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n_idx**2))
    AH = A.conj().T

    def build_Ht(delays, nu, h):
        Ht = np.zeros((N, N), dtype=complex)
        for l, v, g in zip(delays, nu, h):
            idx = (n_idx - l) % N
            cpp = np.where(n_idx < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l))), 1.0)
            Ht[n_idx, idx] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N)
        return Ht

    def pa_func(s, mode="memless", ibo_db=1.5):
        if mode == "linear":
            return s.copy()
        kappa = 10.0 ** (-ibo_db / 20.0)
        u = kappa * s
        r = np.abs(u)
        g = 1.0 / (1.0 + r**4)**0.25
        phi = 0.35 * (r**2) / (1.0 + r**2)
        y = g * np.exp(1j * phi) * u
        if mode == "mp":
            u1 = np.roll(u, 1)
            u2 = np.roll(u, 2)
            y = y + (0.14 - 0.08j) * u1 * (np.abs(u1)**2) / (1.0 + np.abs(u1)**4)**0.5 \
                  - (0.06 + 0.04j) * u2 * (np.abs(u2)**2) / (1.0 + np.abs(u2)**4)**0.5
        return y / kappa

    dl = np.array([0, 1, 2, 4, 6])
    P = len(dl)
    pdp = np.exp(-0.25 * np.arange(P))
    pdp /= pdp.sum()

    # Guard around pilot=0: shift is N - 5*l in [N-30 .. 0].
    # Set guard [N-50 .. +20] (71/256 = 27.7%), obs [N-34 .. +4] (16 bins buffer on both sides!), pilot boost 6 dB
    mask_guard = np.zeros(N, dtype=bool)
    mask_guard[:21] = True
    mask_guard[N - 50:] = True
    mask_obs = np.zeros(N, dtype=bool)
    mask_obs[:5] = True
    mask_obs[N - 34:] = True
    data_idx = np.where(~mask_guard)[0]
    Nd = len(data_idx)

    # Equal total frame energy = N: allocate Ep = 2*(N - Nd), scale data by sqrt((N - Ep)/Nd)
    Ep = 1.5 * (N - Nd)
    data_scale = np.sqrt((N - Ep) / Nd)
    x_only_p = np.zeros(N, dtype=complex)
    x_only_p[0] = np.sqrt(Ep)
    s_p = AH @ x_only_p

    Ht_chk = build_Ht(dl, np.array([0.8, -0.9, 0.45, -0.6, 0.7]), np.sqrt(pdp))
    xd_chk = np.zeros(N, dtype=complex)
    xd_chk[data_idx] = data_scale * grid64[rng.integers(0, 64, Nd)]
    leak = 10 * np.log10(
        np.linalg.norm((A @ Ht_chk @ AH @ xd_chk)[mask_obs])**2 /
        np.linalg.norm((A @ Ht_chk @ s_p)[mask_obs])**2
    )
    print(f"N={N}, Nd={Nd}, Noiseless guardband leakage = {leak:.2f} dB")

    def exact_lmmse(r_no_p, Ht_est, reg):
        # Exact masked DAFT LMMSE: solve (Hd^H Hd + reg I) u = Hd^H y_no_p where xd = data_scale * grid64
        Heff = A @ Ht_est @ AH
        Hd = data_scale * Heff[:, data_idx]
        yd = A @ r_no_p
        return np.linalg.solve(Hd.conj().T @ Hd + reg * np.eye(Nd), Hd.conj().T @ yd)

    for mode in ["linear", "memless", "mp"]:
        ibo = 99.0 if mode == "linear" else 1.5
        # R1: tune initial regularization for Bussgang/Tasin on 5 dev frames first!
        best_reg_factor = 1.0
        if mode != "linear":
            cand_regs = [0.002, 0.005, 0.01, 0.02, 0.04, 0.08]
            reg_scores = []
            rng_dev = np.random.default_rng(999)
            for cr in cand_regs:
                errs = []
                for _ in range(8):
                    h = (rng_dev.standard_normal(P)+1j*rng_dev.standard_normal(P))/np.sqrt(2)*np.sqrt(pdp); h/=np.linalg.norm(h)
                    nu = 1.2 * np.cos(rng_dev.uniform(0, 2*np.pi, P))
                    Ht = build_Ht(dl, nu, h)
                    si = rng_dev.integers(0, 64, Nd)
                    x = np.zeros(N, dtype=complex); x[data_idx]=data_scale*grid64[si]; x[0]=np.sqrt(Ep)
                    z = pa_func(AH @ x, mode=mode, ibo_db=ibo)
                    r = Ht @ z + (rng_dev.standard_normal(N)+1j*rng_dev.standard_normal(N))*np.sqrt(1e-3/2)
                    Phi = np.column_stack([A @ (build_Ht([l], [v], [1.0]) @ s_p) for l, v in zip(dl, nu)])
                    hh, _, _, _ = np.linalg.lstsq(Phi[mask_obs], (A @ r)[mask_obs], rcond=None)
                    Ht_h = build_Ht(dl, nu, hh)
                    xh = exact_lmmse(r - Ht_h @ s_p, Ht_h, cr)
                    dc = grid64[np.argmin(np.abs(xh[:, None] - grid64[None, :]), axis=1)]
                    xh /= (np.vdot(dc, xh) / np.vdot(dc, dc))
                    errs.append(np.mean(np.argmin(np.abs(xh[:, None] - grid64[None, :]), axis=1) != si))
                reg_scores.append(np.mean(errs))
            best_reg = cand_regs[int(np.argmin(reg_scores))]
        else:
            best_reg = 0.0

        for snr_db in [26.0, 32.0]:
            res = {"buss": [], "tasin": [], "blind_dar": [], "trueH_blindDAR": [], "oracle": []}
            for _ in range(25):
                h = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2) * np.sqrt(pdp)
                h /= np.linalg.norm(h)
                nu = 1.2 * np.cos(rng.uniform(0, 2 * np.pi, P))
                Ht = build_Ht(dl, nu, h)
                syms_idx = rng.integers(0, 64, Nd)
                x = np.zeros(N, dtype=complex)
                x[data_idx] = data_scale * grid64[syms_idx]
                x[0] = np.sqrt(Ep)
                s = AH @ x
                z = pa_func(s, mode=mode, ibo_db=ibo)
                rz = Ht @ z
                sigma2 = np.mean(np.abs(rz)**2) * 10**(-snr_db / 10.0)
                r = rz + (rng.standard_normal(N) + 1j * rng.standard_normal(N)) * np.sqrt(sigma2 / 2)
                y = A @ r

                Phi = np.column_stack([A @ (build_Ht([l], [v], [1.0]) @ s_p) for l, v in zip(dl, nu)])
                h_hat, _, _, _ = np.linalg.lstsq(Phi[mask_obs], y[mask_obs], rcond=None)
                Ht_hat = build_Ht(dl, nu, h_hat)
                reg0 = sigma2 if mode == "linear" else (sigma2 + best_reg)
                xh = exact_lmmse(r - Ht_hat @ s_p, Ht_hat, reg0)
                dec0 = np.argmin(np.abs(xh[:, None] - grid64[None, :]), axis=1)
                res["buss"].append(np.mean(dec0 != syms_idx))

                # Tasin 2026: M2M4 + 3-iter DD-CPE
                M2 = np.mean(np.abs(xh)**2)
                M4 = np.mean(np.abs(xh)**4)
                ka = np.mean(np.abs(grid64)**4)
                g_inv = ((max(2 * M2**2 - M4, 1e-6)) / (2 - ka))**0.25 if mode != "linear" else 1.0
                xh1 = xh / g_inv
                for _ in range(3):
                    dc = grid64[np.argmin(np.abs(xh1[:, None] - grid64[None, :]), axis=1)]
                    xh1 = xh1 * np.exp(-1j * np.angle(np.vdot(dc, xh1)))
                dec_tasin = np.argmin(np.abs(xh1[:, None] - grid64[None, :]), axis=1)
                res["tasin"].append(np.mean(dec_tasin != syms_idx))

                # Steelman: Blind Memory-Polynomial DAR (5 outer iterations, initialized from better of buss/tasin)
                cur_dec = dec_tasin.copy()
                Ht_cur = Ht_hat.copy()
                for _it in range(5):
                    x_rec = np.zeros(N, dtype=complex)
                    x_rec[0] = np.sqrt(Ep)
                    x_rec[data_idx] = data_scale * grid64[cur_dec]
                    s_rec = AH @ x_rec
                    cols = [Ht_cur @ s_rec]
                    for q in [0, 1, 2]:
                        sq = np.roll(s_rec, q)
                        abs2 = np.abs(sq)**2
                        for k in [1, 2, 3]:
                            cols.append(Ht_cur @ (sq * (abs2**k) / (1.0 + 0.5 * abs2)**k))
                    BM = np.column_stack(cols)
                    # Orthogonalize nonlinear basis cols[1:] against linear signal s_rec BEFORE H!
                    # Even cleaner: r_corr = r - BM[:, 1:] @ c_ls[1:] has effective linear channel c_ls[0] * Ht_cur!
                    c_ls, _, _, _ = np.linalg.lstsq(BM, r, rcond=1e-6)
                    r_corr = r - BM[:, 1:] @ c_ls[1:]
                    h_new, _, _, _ = np.linalg.lstsq(Phi[mask_obs], (A @ r_corr)[mask_obs], rcond=None)
                    Ht_cur = build_Ht(dl, nu, h_new)
                    res_v = max(float(np.mean(np.abs(r_corr - Ht_cur @ s_rec)**2)), sigma2)
                    xh_n = exact_lmmse(r_corr - Ht_cur @ s_p, Ht_cur, res_v)
                    cur_dec = np.argmin(np.abs(xh_n[:, None] - grid64[None, :]), axis=1)
                res["blind_dar"].append(np.mean(cur_dec != syms_idx))

                # True-H + Blind-PA DAR
                alpha0 = np.vdot(s, z) / np.vdot(s, s)
                Ht_eff = alpha0 * Ht
                xh_th = exact_lmmse(r - Ht_eff @ s_p, Ht_eff, reg0)
                cur_th = np.argmin(np.abs(xh_th[:, None] - grid64[None, :]), axis=1)
                for _it in range(5):
                    x_rec = np.zeros(N, dtype=complex)
                    x_rec[0] = np.sqrt(Ep)
                    x_rec[data_idx] = data_scale * grid64[cur_th]
                    s_rec = AH @ x_rec
                    cols = [Ht_eff @ s_rec]
                    for q in [0, 1, 2]:
                        sq = np.roll(s_rec, q)
                        abs2 = np.abs(sq)**2
                        for k in [1, 2, 3]:
                            cols.append(Ht_eff @ (sq * (abs2**k) / (1.0 + 0.5 * abs2)**k))
                    BM = np.column_stack(cols)
                    c_ls, _, _, _ = np.linalg.lstsq(BM, r, rcond=1e-6)
                    r_corr = r - BM[:, 1:] @ c_ls[1:]
                    Ht_lin = c_ls[0] * Ht_eff
                    res_v = max(float(np.mean(np.abs(r_corr - Ht_lin @ s_rec)**2)), sigma2)
                    xh_th = exact_lmmse(r_corr - Ht_lin @ s_p, Ht_lin, res_v)
                    cur_th = np.argmin(np.abs(xh_th[:, None] - grid64[None, :]), axis=1)
                res["trueH_blindDAR"].append(np.mean(cur_th != syms_idx))

                # Oracle Known PA + Known H DAR
                cur_o = np.argmin(np.abs(exact_lmmse(r - Ht_eff @ s_p, Ht_eff, reg0)[:, None] - grid64[None, :]), axis=1)
                for _it in range(5):
                    x_rec = np.zeros(N, dtype=complex)
                    x_rec[0] = np.sqrt(Ep)
                    x_rec[data_idx] = data_scale * grid64[cur_o]
                    s_rec = AH @ x_rec
                    d_rec = pa_func(s_rec, mode=mode, ibo_db=ibo) - alpha0 * s_rec
                    r_o = r - Ht @ d_rec
                    xh_o = exact_lmmse(r_o - Ht_eff @ s_p, Ht_eff, max(sigma2, 1e-5))
                    cur_o = np.argmin(np.abs(xh_o[:, None] - grid64[None, :]), axis=1)
                res["oracle"].append(np.mean(cur_o != syms_idx))

            print(
                f"{mode:7s} SNR={snr_db:4.1f} | Buss={np.mean(res['buss']):.4f} "
                f"Tasin={np.mean(res['tasin']):.4f} BlindDAR={np.mean(res['blind_dar']):.4f} "
                f"TrueH_BlindDAR={np.mean(res['trueH_blindDAR']):.4f} Orac={np.mean(res['oracle']):.4f}"
            )
    print(f"Elapsed: {time.time() - t0:.2f}s")

if __name__ == "__main__":
    main()
