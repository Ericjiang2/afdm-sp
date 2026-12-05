#!/usr/bin/env python3
"""
Round 24 Probe d1 (Runner m) — Pure BLAS Matrix-Multiply (< 5 s):
Multi-LEO Satellite Cooperative Doubly-Dispersive Uplink & Grant-Free AUD
Anchored on:
  - Sun, Liu, Tian, Wang & Shi Jin (arXiv:2607.25562v1, Jul 2026): Multi-LEO Cell-Free OTFS JCEDD
  - Shen, Wu et al. (IEEE JSAC 2024 / IEEE TWC 2025): Multi-LEO Grant-Free Access
  - Ding, Xiao, Pei Xiao & Jiang (IEEE TVT 2026): LEO AFDM-GF-RA
  - 3GPP TR 38.811 Table 6.6.1-1: Elevation-dependent LOS/NLOS shadowing across multiple LEOs
"""

import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"

import time
import numpy as np


def make_afdm_matrices(N, c1, c2=0.0):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    A = (L2[:, None] * F) * L1[None, :]        # DAFT: y = A r
    A_H = A.conj().T                            # IDAFT: s = A_H x
    return A, A_H


def build_cpp_basis_fft(A_H, L_cpp, c1):
    """Precompute FFT of CPP-prepended IDAFT basis columns: (M_fft, N)."""
    N = A_H.shape[0]
    n_cpp = np.arange(-L_cpp, 0)
    cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * n_cpp))[:, None]
    S_cpp = np.vstack([A_H[N - L_cpp:, :] * cpp_phase, A_H])  # (N + L_cpp, N)
    M_fft = 1 << int(np.ceil(np.log2(N + L_cpp + 16)))
    Sf = np.fft.fft(S_cpp, n=M_fft, axis=0)
    freqs = np.fft.fftfreq(M_fft)[:, None]
    return Sf, freqs, M_fft


def dd_daft_op(Sf, freqs, L_cpp, N, tau, nu):
    """Exact (N, N) operator mapping x_daft -> r_time (after CPP removal) for path (tau, nu)."""
    s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * freqs * tau), axis=0)[L_cpp:L_cpp + N, :]
    dop = np.exp(1j * 2 * np.pi * nu * np.arange(N) / N)[:, None]
    return dop * s_del  # (N, N)


def nomp_2d_mmv(y_ant, x_daft, Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=2):
    """
    Fast continuous 2D-NOMP over (tau, nu) across Nr antennas for known symbol vector x_daft.
    y_ant: (Nr, N).
    """
    xf = Sf @ x_daft  # (M_fft,) — single matvec instead of FFT!
    n_idx = np.arange(N)

    # Coarse dictionary (Gt * Gv, N) via one batched IFFT over Gt!
    phase_t = np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :])  # (M_fft, Gt)
    D_t = np.fft.ifft(xf[:, None] * phase_t, axis=0)[L_cpp:L_cpp + N, :].T  # (Gt, N)
    F_v = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)    # (Gv, N)
    # All coarse atoms: (Gt, Gv, N) -> (G, N)
    Atoms_coarse = (D_t[:, None, :] * F_v[None, :, :]).reshape(-1, N)
    norms2 = np.real(np.sum(Atoms_coarse * np.conj(Atoms_coarse), axis=1)) + 1e-12

    def make_atom(tau, nu):
        sd = np.fft.ifft(xf * np.exp(-1j * 2 * np.pi * freqs[:, 0] * tau))[L_cpp:L_cpp + N]
        return sd * np.exp(1j * 2 * np.pi * nu * n_idx / N)

    res = y_ant.copy()
    est_tv = []
    atoms = []
    best_sc = 0.0
    Gv = len(nu_grid)

    for _ in range(n_paths):
        # Single BLAS GEMM: (Nr, N) @ (N, G) -> (Nr, G)
        proj = res @ Atoms_coarse.conj().T
        sc_all = np.sum(np.abs(proj) ** 2, axis=0) / norms2
        idx = int(np.argmax(sc_all))
        best_sc = float(sc_all[idx])
        ti, vi = divmod(idx, Gv)
        tc, vc = float(tau_grid[ti]), float(nu_grid[vi])

        for step in (0.20, 0.05):
            for dt in (-step, step):
                tt = float(np.clip(tc + dt, tau_grid[0], tau_grid[-1]))
                a = make_atom(tt, vc)
                sc = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                if sc > best_sc:
                    best_sc, tc = sc, tt
            for dv in (-step, step):
                vv = float(np.clip(vc + dv, nu_grid[0], nu_grid[-1]))
                a = make_atom(tc, vv)
                sc = float(np.sum(np.abs(res @ np.conj(a)) ** 2) / (np.real(np.vdot(a, a)) + 1e-12))
                if sc > best_sc:
                    best_sc, vc = sc, vv

        a_opt = make_atom(tc, vc)
        atoms.append(a_opt)
        est_tv.append((tc, vc))
        Am = np.column_stack(atoms)
        Hl = (y_ant @ np.conj(Am)) @ np.linalg.inv(Am.conj().T @ Am + 1e-9 * np.eye(len(atoms)))
        res = y_ant - Hl @ Am.T

    Am = np.column_stack(atoms)
    Hl = (y_ant @ np.conj(Am)) @ np.linalg.inv(Am.conj().T @ Am + 1e-9 * np.eye(len(atoms)))
    return [(est_tv[i][0], est_tv[i][1], Hl[:, i]) for i in range(len(atoms))], best_sc


def run_part_a():
    rng = np.random.default_rng(20261206)
    P_sat, Nr, K, N, L_cpp = 3, 6, 4, 64, 4
    c1 = (2 * 3 + 1) / (2 * N)
    A, A_H = make_afdm_matrices(N, c1, 0.0)
    Sf, freqs, _ = build_cpp_basis_fft(A_H, L_cpp, c1)

    pilot_idx = np.arange(4, 12)   # 8 shared pilot bins across K=4 users
    data_idx = np.arange(16, N)    # 48 data bins (75% payload efficiency)
    Nd = len(data_idx)
    mask_daft = np.zeros(N)
    mask_daft[2:14] = 1.0
    P_mask_time = A_H @ np.diag(mask_daft) @ A  # Time-domain projection onto DAFT pilot window!

    tau_grid = np.linspace(0.0, 3.0, 7)
    nu_grid = np.linspace(-1.5, 1.5, 7)

    pilots_daft = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        pk = (rng.choice([-1.0, 1.0], size=len(pilot_idx)) + 1j * rng.choice([-1.0, 1.0], size=len(pilot_idx))) / np.sqrt(2.0)
        pilots_daft[k, pilot_idx] = pk * np.sqrt(16.0 / len(pilot_idx))

    def assemble_Hpk(est_list):
        # Returns (Nr * N, N) without kron loop overhead via broadcasting
        H_out = np.zeros((Nr, N, N), dtype=np.complex128)
        for tc, vc, hv in est_list:
            Top = dd_daft_op(Sf, freqs, L_cpp, N, tc, vc)  # (N, N)
            H_out += hv[:, None, None] * Top[None, :, :]
        return H_out.reshape(Nr * N, N)

    for snr_db in [4.0, 8.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        ber_og, ber_nm, ber_r3, ber_tr = [], [], [], []
        mse_r3, mse_tr = [], []

        for _ in range(25):
            bits = rng.integers(0, 2, size=(K, Nd, 2))
            d_qpsk = ((2 * bits[:, :, 0] - 1) + 1j * (2 * bits[:, :, 1] - 1)) / np.sqrt(2.0)

            H_true = {}
            Y_stack = []
            for p in range(P_sat):
                yp = np.zeros((Nr, N), dtype=np.complex128)
                for k in range(K):
                    est_true = []
                    for pwr in (0.75, 0.25):
                        tc = float(rng.uniform(0.0, 2.8))
                        vc = float(rng.uniform(-1.3, 1.3))
                        th = float(rng.uniform(-np.pi / 3, np.pi / 3))
                        arx = np.exp(1j * np.pi * np.arange(Nr) * np.sin(th))
                        g = np.sqrt(pwr / 2.0) * (rng.normal() + 1j * rng.normal())
                        est_true.append((tc, vc, g * arx))
                    Hpk = assemble_Hpk(est_true)
                    H_true[(p, k)] = Hpk
                    xf = pilots_daft[k].copy()
                    xf[data_idx] = d_qpsk[k]
                    yp += (Hpk @ xf).reshape(Nr, N)
                wp = np.sqrt(sigma2 / 2.0) * (rng.normal(size=(Nr, N)) + 1j * rng.normal(size=(Nr, N)))
                Y_stack.append(yp + wp)

            def lmmse_solve(H_dict):
                ys, Hs = [], []
                for p in range(P_sat):
                    yr = Y_stack[p].reshape(-1).copy()
                    rb = []
                    for k in range(K):
                        yr -= H_dict[(p, k)] @ pilots_daft[k]
                        rb.append(H_dict[(p, k)][:, data_idx])
                    ys.append(yr)
                    Hs.append(np.hstack(rb))
                yv = np.concatenate(ys)
                Ht = np.vstack(Hs)
                G = Ht.conj().T @ Ht + sigma2 * np.eye(K * Nd)
                return np.linalg.solve(G, Ht.conj().T @ yv).reshape(K, Nd)

            d_tr = lmmse_solve(H_true)

            H_og, H_nm = {}, {}
            for p in range(P_sat):
                Yt = Y_stack[p] @ P_mask_time.T  # Masked pilot time signal

                # On-grid (Sun'26 proxy)
                for k in range(K):
                    xf = Sf @ pilots_daft[k]
                    Dt = np.fft.ifft(xf[:, None] * np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :]), axis=0)[L_cpp:L_cpp + N, :].T
                    Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * np.arange(N)[None, :] / N)
                    Ac = (Dt[:, None, :] * Fv[None, :, :]).reshape(-1, N)
                    proj = Yt @ Ac.conj().T
                    sc = np.sum(np.abs(proj) ** 2, axis=0) / (np.real(np.sum(Ac * np.conj(Ac), axis=1)) + 1e-12)
                    top2 = np.argsort(sc)[::-1][:2]
                    Am = Ac[top2].T
                    Hl = (Yt @ np.conj(Am)) @ np.linalg.inv(Am.conj().T @ Am + 1e-8 * np.eye(2))
                    e_og = []
                    for ii, idx0 in enumerate(top2):
                        ti, vi = divmod(int(idx0), len(nu_grid))
                        e_og.append((float(tau_grid[ti]), float(nu_grid[vi]), Hl[:, ii]))
                    H_og[(p, k)] = assemble_Hpk(e_og)

                # Continuous NOMP with 2-pass multi-user pilot peeling
                H_cur = {k: np.zeros((Nr * N, N), dtype=np.complex128) for k in range(K)}
                for _ in range(2):
                    for k in range(K):
                        rk = Yt.copy()
                        for kp in range(K):
                            if kp != k:
                                rk -= ((H_cur[kp] @ pilots_daft[kp]).reshape(Nr, N)) @ P_mask_time.T
                        est, _ = nomp_2d_mmv(rk, pilots_daft[k], Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=2)
                        H_cur[k] = assemble_Hpk(est)
                for k in range(K):
                    H_nm[(p, k)] = H_cur[k]

            d_og = lmmse_solve(H_og)
            d_nm = lmmse_solve(H_nm)

            # R3: 2 rounds centralized soft-QPSK data-aided continuous NOMP
            d_cur = d_nm.copy()
            H_r3 = dict(H_nm)
            for _ in range(2):
                vp = max(float(np.mean(np.abs(d_cur) ** 2) - 1.0), sigma2 * 0.4, 0.04)
                ds = (np.tanh(np.real(d_cur) * np.sqrt(2.0) / vp) + 1j * np.tanh(np.imag(d_cur) * np.sqrt(2.0) / vp)) / np.sqrt(2.0)
                xs = pilots_daft.copy()
                xs[:, data_idx] = ds
                for p in range(P_sat):
                    for k in range(K):
                        ycl = Y_stack[p].reshape(-1).copy()
                        for kp in range(K):
                            if kp != k:
                                ycl -= H_r3[(p, kp)] @ xs[kp]
                        est, _ = nomp_2d_mmv(ycl.reshape(Nr, N), xs[k], Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=2)
                        H_r3[(p, k)] = assemble_Hpk(est)
                d_cur = lmmse_solve(H_r3)

            def bfn(de):
                return 0.5 * (float(np.mean((np.real(de) < 0) != (bits[:, :, 0] == 0))) +
                              float(np.mean((np.imag(de) < 0) != (bits[:, :, 1] == 0))))

            ber_og.append(bfn(d_og)); ber_nm.append(bfn(d_nm)); ber_r3.append(bfn(d_cur)); ber_tr.append(bfn(d_tr))
            mse_r3.append(float(np.mean(np.abs(d_cur - d_qpsk) ** 2)))
            mse_tr.append(float(np.mean(np.abs(d_tr - d_qpsk) ** 2)))

        gap = -10.0 * np.log10(np.mean(mse_tr)) - (-10.0 * np.log10(np.mean(mse_r3)))
        print(
            f"[Part A Multi-LEO JCEDD | SNR={snr_db:.1f} dB] "
            f"BER: OnGrid={np.mean(ber_og):.4f} | NOMP={np.mean(ber_nm):.4f} | "
            f"Steelman_NOMP+R3={np.mean(ber_r3):.4f} | TrueCSI={np.mean(ber_tr):.4f} || "
            f"Gap(True - Steelman_R3) = {gap:+.3f} dB",
            flush=True,
        )


def run_part_b():
    rng = np.random.default_rng(20261207)
    U, Ka, P_sat, Nr, N, L_cpp = 36, 8, 4, 4, 64, 4
    c1 = (2 * 3 + 1) / (2 * N)
    _, A_H = make_afdm_matrices(N, c1, 0.0)
    Sf, freqs, _ = build_cpp_basis_fft(A_H, L_cpp, c1)

    tau_grid = np.linspace(0.0, 3.5, 8)
    nu_grid = np.linspace(-2.0, 2.0, 9)
    n_idx = np.arange(N)
    Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)
    G_tv = len(tau_grid) * len(nu_grid)

    # Prebuild ALL U * G_tv coarse atoms into ONE matrix (U * G_tv, N) for single-GEMM evaluation!
    X_pre = (rng.choice([-1.0, 1.0], size=(U, N)) + 1j * rng.choice([-1.0, 1.0], size=(U, N))) / np.sqrt(2.0 * N)
    Atoms_U = np.zeros((U, G_tv, N), dtype=np.complex128)
    for u in range(U):
        xf = Sf @ X_pre[u]
        Dt = np.fft.ifft(xf[:, None] * np.exp(-1j * 2 * np.pi * freqs * tau_grid[None, :]), axis=0)[L_cpp:L_cpp + N, :].T
        Atoms_U[u] = (Dt[:, None, :] * Fv[None, :, :]).reshape(-1, N)
    Atoms_flat = Atoms_U.reshape(U * G_tv, N)
    norms_flat = np.real(np.sum(Atoms_flat * np.conj(Atoms_flat), axis=1)) + 1e-12

    def batch_scores(res_p):
        proj = res_p @ Atoms_flat.conj().T  # (Nr, U * G_tv) — 1 single BLAS GEMM!
        sc = (np.sum(np.abs(proj) ** 2, axis=0) / norms_flat).reshape(U, G_tv)
        return np.max(sc, axis=1)

    for snr_los_db in [-5.0, -3.0, -1.0]:
        snr_los = (10.0 ** (snr_los_db / 10.0)) * N
        blk = 10.0 ** (-14.0 / 10.0)
        h1_ind, h0_ind, h1_sum, h0_sum, h1_llr, h0_llr, h1_ora, h0_ora = ([] for _ in range(8))

        for _ in range(120):
            act = set(rng.choice(U, size=Ka, replace=False))
            Ys = np.zeros((P_sat, Nr, N), dtype=np.complex128)
            usigs = {}
            for u in act:
                los_set = set(rng.choice(P_sat, size=int(rng.choice([1, 2], p=[0.65, 0.35])), replace=False))
                nf = 10.0 ** (rng.normal(0.0, 3.5) / 10.0)
                xf = Sf @ X_pre[u]
                for p in range(P_sat):
                    tc = float(rng.uniform(0.0, 3.5))
                    vc = float(rng.uniform(-2.0, 2.0))
                    th = float(rng.uniform(-np.pi / 3, np.pi / 3))
                    arx = np.exp(1j * np.pi * np.arange(Nr) * np.sin(th))
                    gvar = snr_los * nf * (1.0 if p in los_set else blk)
                    alpha = np.sqrt(gvar / 2.0) * (rng.normal() + 1j * rng.normal())
                    sd = np.fft.ifft(xf * np.exp(-1j * 2 * np.pi * freqs[:, 0] * tc))[L_cpp:L_cpp + N]
                    sant = arx[:, None] * (alpha * sd * np.exp(1j * 2 * np.pi * vc * n_idx / N))[None, :]
                    usigs[(p, u)] = sant
                    Ys[p] += sant

            W = (rng.normal(size=(P_sat, Nr, N)) + 1j * rng.normal(size=(P_sat, Nr, N))) / np.sqrt(2.0)
            Yo = Ys + W

            raw_pu = np.array([batch_scores(Yo[p]) for p in range(P_sat)])
            sc_ind = np.sum(raw_pu, axis=0)

            sic_pu = np.zeros((P_sat, U))
            for p in range(P_sat):
                rp = Yo[p].copy()
                det = set()
                peeled = {}
                for _ in range(Ka + 2):
                    sc_now = batch_scores(rp)
                    for ud in det:
                        sc_now[ud] = -1.0
                    bu = int(np.argmax(sc_now))
                    if sc_now[bu] < 18.5:
                        break
                    det.add(bu)
                    est, _ = nomp_2d_mmv(rp, X_pre[bu], Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=1)
                    te, ve, he = est[0]
                    xf = Sf @ X_pre[bu]
                    sd = np.fft.ifft(xf * np.exp(-1j * 2 * np.pi * freqs[:, 0] * te))[L_cpp:L_cpp + N]
                    srec = he[:, None] * (sd * np.exp(1j * 2 * np.pi * ve * n_idx / N))[None, :]
                    peeled[bu] = srec
                    rp -= srec
                bsc = batch_scores(rp)
                for u in range(U):
                    if u in peeled:
                        _, scu = nomp_2d_mmv(rp + peeled[u], X_pre[u], Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=1)
                        sic_pu[p, u] = scu
                    else:
                        sic_pu[p, u] = bsc[u]

            sc_sum = np.sum(sic_pu, axis=0)
            sc_llr = np.sum(np.maximum(sic_pu - 14.0, 0.0), axis=0)

            ora_pu = np.zeros((P_sat, U))
            for p in range(P_sat):
                w_sc = batch_scores(W[p])
                for u in range(U):
                    if u in act:
                        _, scu = nomp_2d_mmv(W[p] + usigs[(p, u)], X_pre[u], Sf, freqs, L_cpp, N, tau_grid, nu_grid, n_paths=1)
                        ora_pu[p, u] = scu
                    else:
                        ora_pu[p, u] = w_sc[u]
            sc_ora = np.sum(np.maximum(ora_pu - 14.0, 0.0), axis=0)

            for u in range(U):
                if u in act:
                    h1_ind.append(sc_ind[u]); h1_sum.append(sc_sum[u]); h1_llr.append(sc_llr[u]); h1_ora.append(sc_ora[u])
                else:
                    h0_ind.append(sc_ind[u]); h0_sum.append(sc_sum[u]); h0_llr.append(sc_llr[u]); h0_ora.append(sc_ora[u])

        def pd(h1, h0, pfa=0.02):
            return 100.0 * float(np.mean(np.array(h1) > np.quantile(h0, 1.0 - pfa)))

        print(
            f"[Part B Multi-LEO AUD | SNR_LOS={snr_los_db:+.1f} dB | Pfa=0.02] "
            f"RawSum={pd(h1_ind, h0_ind):5.1f}% | SIC_Sum={pd(h1_sum, h0_sum):5.1f}% | "
            f"Steelman_SIC_MixLLR={pd(h1_llr, h0_llr):5.1f}% | Genie_Oracle={pd(h1_ora, h0_ora):5.1f}%",
            flush=True,
        )


if __name__ == "__main__":
    t0 = time.time()
    print("=== Probe d1 (Single-Thread BLAS) ===", flush=True)
    run_part_a()
    run_part_b()
    print(f"Total time: {time.time() - t0:.2f} s", flush=True)
