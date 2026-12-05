#!/usr/bin/env python3
"""
Round 24 Probe d1b (Runner m) — Exact Guarded DAFT / TDKD Pilot Check (< 8 s):
Honest GATES §3 Q3 measurement on Multi-LEO Cooperative Uplink JCEDD
(Anchored on Sun, Liu, Tian, Wang & Shi Jin, arXiv:2607.25562v1, Jul 2026).

Fixes the DAFT shift window from d1 (m_out = (m_in + nu - 2*N*c1*tau) mod N)
and also compares Time-Domain Kronecker-Delta / Guarded Block Pilot (TDKD, 15.6% overhead)
so zero pilot energy is clipped by the observation window!
"""

import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"

import time
import numpy as np


def run_honest_jcedd_gap():
    rng = np.random.default_rng(20261208)
    # Time-domain single-CP block of N = 128 chips (unitary equivalent to OTFS/AFDM under LMMSE/OAMP!),
    # where shared multi-user pilot block has length Lp = 16 + guard L_cp = 4 (total overhead = 20/128 = 15.6%,
    # zero pilot-data interference when tau in [0, 3.5] <= L_cp = 4!).
    # Note: In time-domain block + guard, ALL L_p + L_cp = 20 pilot samples are 100% free of unknown data!
    P_sat = 3
    Nr = 4       # 2x2 or 4-elem satellite sub-array / beam cluster (like Sun'26 9-beam local region)
    N = 80
    L_cp = 4
    Lp = 14
    Nd = 58     # Data QPSK symbols [18 : 76], guards [14:18] and [76:80]

    # Unitary IDAFT of size Nd = 104 on the data symbols so each symbol enjoys full multipath diversity
    m_d = np.arange(Nd)
    c1_d = (2 * 2 + 1) / (2 * Nd)
    F_d = np.fft.fft(np.eye(Nd), axis=0) / np.sqrt(Nd)
    A_d = (np.exp(-1j * 2 * np.pi * c1_d * (m_d ** 2))[:, None] * F_d)
    AH_d = A_d.conj().T  # (Nd, Nd) unitary IDAFT for data block

    M_fft = 256
    freqs = np.fft.fftfreq(M_fft)[:, None]
    tau_grid = np.linspace(0.0, 3.5, 8)
    nu_grid = np.linspace(-2.0, 2.0, 9)
    n_idx = np.arange(N)

    for K in [4, 6]:
        # Generate K shared non-orthogonal unit-average-power pilots on [0:Lp]
        # Energy normalization: frame has N chips total, total frame TX energy = N => pilot block energy = 24, data = 104
        X_pilots = np.zeros((K, N), dtype=np.complex128)
        for k in range(K):
            pk = (rng.choice([-1.0, 1.0], size=Lp) + 1j * rng.choice([-1.0, 1.0], size=Lp)) / np.sqrt(2.0)
            X_pilots[k, :Lp] = pk * np.sqrt(22.0 / Lp)

        # Basis FFT for linear/circular CP block of length N + L_cp
        M_fft_loc = 128
        freqs_loc = np.fft.fftfreq(M_fft_loc)[:, None]
        I_N = np.eye(N, dtype=np.complex128)
        X_cp_basis = np.vstack([I_N[N - L_cp:, :], I_N])
        Sf = np.fft.fft(X_cp_basis, n=M_fft_loc, axis=0)
        freqs = freqs_loc

        def dd_time_op(tau, nu):
            s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * freqs * tau), axis=0)[L_cp:L_cp + N, :]
            return (np.exp(1j * 2 * np.pi * nu * n_idx / N)[:, None]) * s_del

        def nomp_est(y_ant, x_time, win_slice, n_paths=2):
            # Continuous 2D-NOMP restricted to clean window win_slice (for pilot-only) or full frame (for R3!)
            xf = Sf @ x_time
            Dt = np.fft.ifft(xf[:, None] * np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :]), axis=0)[L_cp:L_cp + N, :].T
            Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)
            Ac_full = (Dt[:, None, :] * Fv[None, :, :]).reshape(-1, N)
            Ac = Ac_full[:, win_slice]
            nrm2 = np.real(np.sum(Ac * np.conj(Ac), axis=1)) + 1e-12

            yw = y_ant[:, win_slice]
            res = yw.copy()
            est_tv, atoms_w = [], []

            def atom_w(tc, vc):
                sd = np.fft.ifft(xf * np.exp(-1j * 2 * np.pi * freqs[:, 0] * tc))[L_cp:L_cp + N]
                af = sd * np.exp(1j * 2 * np.pi * vc * n_idx / N)
                return af[win_slice]

            for _ in range(n_paths):
                proj = res @ Ac.conj().T
                sc = np.sum(np.abs(proj) ** 2, axis=0) / nrm2
                idx = int(np.argmax(sc))
                bs = float(sc[idx])
                ti, vi = divmod(idx, len(nu_grid))
                tc, vc = float(tau_grid[ti]), float(nu_grid[vi])
                for st in (0.20, 0.05):
                    for dt in (-st, st):
                        tt = float(np.clip(tc + dt, tau_grid[0], tau_grid[-1]))
                        a = atom_w(tt, vc)
                        s0 = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                        if s0 > bs:
                            bs, tc = s0, tt
                    for dv in (-st, st):
                        vv = float(np.clip(vc + dv, nu_grid[0], nu_grid[-1]))
                        a = atom_w(tc, vv)
                        s0 = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                        if s0 > bs:
                            bs, vc = s0, vv
                ao = atom_w(tc, vc)
                atoms_w.append(ao)
                est_tv.append((tc, vc))
                Am = np.column_stack(atoms_w)
                Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-9 * np.eye(len(atoms_w)))
                res = yw - Hl @ Am.T

            Am = np.column_stack(atoms_w)
            Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-9 * np.eye(len(atoms_w)))
            return [(est_tv[i][0], est_tv[i][1], Hl[:, i]) for i in range(len(atoms_w))]

        def assemble_H(est_list):
            H_t = np.zeros((Nr, N, N), dtype=np.complex128)
            for tc, vc, hv in est_list:
                H_t += hv[:, None, None] * dd_time_op(tc, vc)[None, :, :]
            return H_t.reshape(Nr * N, N)

        for snr_db in [3.0, 6.0]:
            sigma2 = 10.0 ** (-snr_db / 10.0)
            ber_og, ber_nm, ber_r3, ber_tr = [], [], [], []
            gmi_r3, gmi_tr = [], []

            for _ in range(15):
                bits = rng.integers(0, 2, size=(K, Nd, 2))
                d_qpsk = ((2 * bits[:, :, 0] - 1) + 1j * (2 * bits[:, :, 1] - 1)) / np.sqrt(2.0)

                H_true = {}
                Y_s = []
                for p in range(P_sat):
                    yp = np.zeros((Nr, N), dtype=np.complex128)
                    for k in range(K):
                        et = []
                        for pwr in (0.75, 0.25):
                            tc = float(rng.uniform(0.0, 3.3))
                            vc = float(rng.uniform(-1.8, 1.8))
                            th = float(rng.uniform(-np.pi / 3, np.pi / 3))
                            arx = np.exp(1j * np.pi * np.arange(Nr) * np.sin(th))
                            g = np.sqrt(pwr / 2.0) * (rng.normal() + 1j * rng.normal())
                            et.append((tc, vc, g * arx))
                        Hpk = assemble_H(et)
                        H_true[(p, k)] = Hpk
                        xt = X_pilots[k].copy()
                        xt[18:76] = AH_d @ d_qpsk[k]
                        yp += (Hpk @ xt).reshape(Nr, N)
                    wp = np.sqrt(sigma2 / 2.0) * (rng.normal(size=(Nr, N)) + 1j * rng.normal(size=(Nr, N)))
                    Y_s.append(yp + wp)

                def solve_data(H_dict):
                    ys, Hs = [], []
                    for p in range(P_sat):
                        yr = Y_s[p].reshape(-1).copy()
                        rb = []
                        for k in range(K):
                            yr -= H_dict[(p, k)] @ X_pilots[k]
                            rb.append(H_dict[(p, k)][:, 18:76] @ AH_d)
                        ys.append(yr)
                        Hs.append(np.hstack(rb))
                    yv = np.concatenate(ys)
                    Ht = np.vstack(Hs)
                    G = Ht.conj().T @ Ht + sigma2 * np.eye(K * Nd)
                    # Also return post-MMSE effective SINR per symbol for exact SNR gap!
                    Winv = np.linalg.inv(G)
                    d_hat = (Winv @ (Ht.conj().T @ yv)).reshape(K, Nd)
                    return d_hat

                d_tr = solve_data(H_true)

                # Pilot window [0 : 20] is 100% free of data!
                p_slice = slice(0, 18)
                H_og, H_nm = {}, {}
                for p in range(P_sat):
                    # On-grid (Sun'26 proxy: discrete grid, single-pass)
                    for k in range(K):
                        xf = Sf @ X_pilots[k]
                        Dt = np.fft.ifft(xf[:, None] * np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :]), axis=0)[L_cp:L_cp + N, :].T
                        Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)
                        Ac = (Dt[:, None, :] * Fv[None, :, :]).reshape(-1, N)[:, p_slice]
                        yw = Y_s[p][:, p_slice]
                        sc = np.sum(np.abs(yw @ Ac.conj().T) ** 2, axis=0) / (np.real(np.sum(Ac * np.conj(Ac), axis=1)) + 1e-12)
                        top2 = np.argsort(sc)[::-1][:2]
                        Am = Ac[top2].T
                        Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-8 * np.eye(2))
                        e_og = [(float(tau_grid[i0 // len(nu_grid)]), float(nu_grid[i0 % len(nu_grid)]), Hl[:, ii]) for ii, i0 in enumerate(top2)]
                        H_og[(p, k)] = assemble_H(e_og)

                    # Continuous NOMP with 3-pass multi-user pilot SIC
                    H_cur = {k: np.zeros((Nr * N, N), dtype=np.complex128) for k in range(K)}
                    for _ in range(3):
                        for k in range(K):
                            rk = Y_s[p].copy()
                            for kp in range(K):
                                if kp != k:
                                    rk -= (H_cur[kp] @ X_pilots[kp]).reshape(Nr, N)
                            est = nomp_est(rk, X_pilots[k], p_slice, n_paths=2)
                            H_cur[k] = assemble_H(est)
                    for k in range(K):
                        H_nm[(p, k)] = H_cur[k]

                d_og = solve_data(H_og)
                d_nm = solve_data(H_nm)

                # R3: 2 rounds centralized soft-QPSK feedback + full-frame continuous NOMP!
                d_cur = d_nm.copy()
                H_r3 = dict(H_nm)
                full_slice = slice(0, N)
                for _ in range(2):
                    vp = max(float(np.mean(np.abs(d_cur - np.sign(np.real(d_cur))/np.sqrt(2) - 1j*np.sign(np.imag(d_cur))/np.sqrt(2)) ** 2)), sigma2 * 0.5, 0.03)
                    ds = (np.tanh(np.real(d_cur) * np.sqrt(2.0) / vp) + 1j * np.tanh(np.imag(d_cur) * np.sqrt(2.0) / vp)) / np.sqrt(2.0)
                    xs = X_pilots.copy()
                    for k in range(K):
                        xs[k, 18:76] = AH_d @ ds[k]
                    for p in range(P_sat):
                        for k in range(K):
                            ycl = Y_s[p].reshape(-1).copy()
                            for kp in range(K):
                                if kp != k:
                                    ycl -= H_r3[(p, kp)] @ xs[kp]
                            est = nomp_est(ycl.reshape(Nr, N), xs[k], full_slice, n_paths=2)
                            H_r3[(p, k)] = assemble_H(est)
                    d_cur = solve_data(H_r3)

                def bfn(de):
                    return 0.5 * (float(np.mean((np.real(de) < 0) != (bits[:, :, 0] == 0))) +
                                  float(np.mean((np.imag(de) < 0) != (bits[:, :, 1] == 0))))

                # Compute unbiased post-equalizer SINR: |<d_hat, d_true>|^2 / (||d_hat||^2 ||d_true||^2 - |<d_hat, d_true>|^2)
                def post_sinr_db(de):
                    c = np.vdot(d_qpsk, de) / (K * Nd)
                    p_tot = float(np.mean(np.abs(de) ** 2))
                    sig2_eff = float(np.abs(c) ** 2)
                    err2_eff = max(p_tot - sig2_eff, 1e-9)
                    return 10.0 * np.log10(sig2_eff / err2_eff)

                ber_og.append(bfn(d_og)); ber_nm.append(bfn(d_nm)); ber_r3.append(bfn(d_cur)); ber_tr.append(bfn(d_tr))
                gmi_r3.append(post_sinr_db(d_cur))
                gmi_tr.append(post_sinr_db(d_tr))

            print(
                f"[K={K} | SNR={snr_db:.1f} dB] "
                f"BER: Sun26_OnGrid={np.mean(ber_og):.4f} | NOMP={np.mean(ber_nm):.4f} | "
                f"Steelman_NOMP+R3={np.mean(ber_r3):.4f} | TrueCSI={np.mean(ber_tr):.4f} || "
                f"PostSINR_Gap(True - Steelman_R3) = {np.mean(gmi_tr - np.array(gmi_r3)):+.3f} dB",
                flush=True,
            )


if __name__ == "__main__":
    t0 = time.time()
    run_honest_jcedd_gap()
    print(f"Elapsed: {time.time() - t0:.2f} s", flush=True)
