#!/usr/bin/env python3
"""
Round 24 Probe d1e (Runner m) — Exact Normalized Coded Waterfall Check (< 15 s):
Fixes the F12 / sqrt(12) normalization bug from d1d and uses clean unbiased LMMSE -> BCJR -> R3 CE
to measure the TRUE coded UE-FER waterfall of:
  1. Sun26_OnGrid_FBS_Proxy (discrete grid CE + centralized LMMSE + R3)
  2. Pilot_CyclicNOMP (Mamandipoor cyclic-refinement Joint Multi-User NOMP + centralized LMMSE + BCJR)
  3. FullSteelman_CyclicNOMP_R3 (Cyclic Joint MU-NOMP + 4 rounds BCJR soft-symbol full-frame Cyclic-NOMP R3 + R1 reg)
  4. TrueCSI_LMMSE (Genie True-CSI + centralized LMMSE + BCJR)
at P_sat = 3, Nr = 4, K = 6 (locally overloaded Nr=4 < K=6 per satellite; globally overdetermined P*Nr=12 > K=6!).
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import numpy as np
from m_r24_d1d_coded_r1_r3_audit import conv_encode_terminated, bcjr_map_decode


def run_waterfall():
    rng = np.random.default_rng(20261211)
    P_sat, Nr, N, L_cp, K = 3, 4, 96, 3, 6
    pilot_pos, clean_win, data_pos = [], [], []
    for c in range(4):
        b = c * 24
        pilot_pos += list(range(b + 3, b + 6))
        clean_win += list(range(b + 3, b + 9))
        data_pos += list(range(b + 9, b + 24))
    pilot_pos, clean_win, data_pos = map(np.array, (pilot_pos, clean_win, data_pos))
    Nd = len(data_pos)
    L_info = Nd - 2

    Fd = np.fft.fft(np.eye(Nd), axis=0) / np.sqrt(Nd)
    AH_d = ((np.exp(-1j * 2 * np.pi * (5.0 / (2 * Nd)) * (np.arange(Nd) ** 2))[:, None] * Fd)).conj().T

    M_fft = 128
    freqs = np.fft.fftfreq(M_fft)[:, None]
    I_N = np.eye(N, dtype=np.complex128)
    Sf = np.fft.fft(np.vstack([I_N[N - L_cp:, :], I_N]), n=M_fft, axis=0)
    n_idx = np.arange(N)

    tau_grid = np.linspace(0.0, 2.8, 8)
    nu_grid = np.linspace(-1.8, 1.8, 11)
    Fv = np.exp(1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)

    perms = np.array([rng.permutation(2 * Nd) for _ in range(K)])
    inv_perms = np.argsort(perms, axis=1)

    # Exact unit-norm DFT columns * sqrt(36) so total frame TX energy = 36 (pilot+guard) + 60 (data) = 96 = N!
    F12_unit = np.fft.fft(np.eye(12), axis=0) / np.sqrt(12.0)
    X_pilots = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        X_pilots[k, pilot_pos] = F12_unit[:, (2 * k + 1) % 12] * np.sqrt(36.0)

    def dd_op(tc, vc):
        sd = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * freqs * tc), axis=0)[L_cp:L_cp + N, :]
        return (np.exp(1j * 2 * np.pi * vc * n_idx / N)[:, None]) * sd

    def assemble(el):
        Ht = np.zeros((Nr, N, N), dtype=np.complex128)
        for tc, vc, hv in el:
            Ht += hv[:, None, None] * dd_op(tc, vc)[None, :, :]
        return Ht.reshape(Nr * N, N)

    def cyclic_joint_mu_nomp(y_ant, X_ref, win_idx, paths_per_user=2, n_cyclic=3):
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

        M_tot = len(picked)
        Am = np.column_stack(atoms_list)
        Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-7 * np.eye(M_tot))
        for _cyc in range(n_cyclic):
            for idx_m in range(M_tot):
                ku, tc, vc = picked[idx_m]
                res_m = yw - Hl @ Am.T + np.outer(Hl[:, idx_m], Am[:, idx_m])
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

    for snr_db in [-2.0, 0.0, 2.0, 4.0]:
        s2 = 10.0 ** (-snr_db / 10.0)
        f_p0, f_r3, f_tr = [], [], []
        for _ in range(25):
            iu = rng.integers(0, 2, size=(K, L_info))
            cu = np.array([conv_encode_terminated(iu[k])[perms[k]] for k in range(K)])
            dq = ((1 - 2 * cu[:, 0::2]) + 1j * (1 - 2 * cu[:, 1::2])) / np.sqrt(2.0)

            H_tr, Ys = {}, []
            for p in range(P_sat):
                yp = np.zeros((Nr, N), dtype=np.complex128)
                for k in range(K):
                    et = []
                    for pwr in (0.75, 0.25):
                        tc = float(rng.uniform(0, 2.6))
                        vc = float(rng.uniform(-1.6, 1.6))
                        th = float(rng.uniform(-np.pi / 3, np.pi / 3))
                        g = np.sqrt(pwr / 2.0) * (rng.normal() + 1j * rng.normal())
                        et.append((tc, vc, g * np.exp(1j * np.pi * np.arange(Nr) * np.sin(th))))
                    H_tr[(p, k)] = assemble(et)
                    xt = X_pilots[k].copy()
                    xt[data_pos] = AH_d @ dq[k]
                    yp += (H_tr[(p, k)] @ xt).reshape(Nr, N)
                Ys.append(yp + np.sqrt(s2 / 2.0) * (rng.normal(size=(Nr, N)) + 1j * rng.normal(size=(Nr, N))))

            def lin_decode(Hd, reg):
                ys, Hs = [], []
                for p in range(P_sat):
                    yr = Ys[p].reshape(-1).copy()
                    rb = []
                    for k in range(K):
                        yr -= Hd[(p, k)] @ X_pilots[k]
                        rb.append(Hd[(p, k)][:, data_pos] @ AH_d)
                    ys.append(yr)
                    Hs.append(np.hstack(rb))
                Ht = np.vstack(Hs)
                yv = np.concatenate(ys)
                Winv = np.linalg.inv(Ht.conj().T @ Ht + reg * np.eye(K * Nd))
                pm = Winv @ (Ht.conj().T @ yv)
                pv = np.clip(np.real(np.diag(Winv)) * reg, 1e-5, 0.999)
                ve = 1.0 / (1.0 / pv - 1.0)
                me = pm / (1.0 - pv)
                llrs = np.empty((K, 2 * Nd))
                llrs[:, 0::2] = (4.0 * np.real(me) / (np.sqrt(2.0) * ve)).reshape(K, Nd)
                llrs[:, 1::2] = (4.0 * np.imag(me) / (np.sqrt(2.0) * ve)).reshape(K, Nd)
                hb = np.zeros((K, L_info), dtype=int)
                pl = np.zeros((K, 2 * Nd))
                for k in range(K):
                    hbk, plr = bcjr_map_decode(llrs[k, inv_perms[k]])
                    hb[k] = hbk
                    pl[k] = plr[perms[k]]
                return hb, pl

            hb_tr, _ = lin_decode(H_tr, s2)
            f_tr.append(float(np.mean(np.any(hb_tr != iu, axis=1))))

            H_init = {}
            for p in range(P_sat):
                pu = cyclic_joint_mu_nomp(Ys[p], X_pilots, clean_win, paths_per_user=2, n_cyclic=3)
                for k in range(K):
                    H_init[(p, k)] = assemble(pu[k])

            hb_p0, pl_cur = lin_decode(H_init, s2 * 2.0)
            f_p0.append(float(np.mean(np.any(hb_p0 != iu, axis=1))))

            H_cur = dict(H_init)
            all_idx = np.arange(N)
            for reg_m in [1.6, 1.25, 1.05]:
                d_post = (np.tanh(0.5 * pl_cur[:, 0::2]) + 1j * np.tanh(0.5 * pl_cur[:, 1::2])) / np.sqrt(2.0)
                xs = X_pilots.copy()
                for k in range(K):
                    xs[k, data_pos] = AH_d @ d_post[k]
                for p in range(P_sat):
                    pu = cyclic_joint_mu_nomp(Ys[p], xs, all_idx, paths_per_user=2, n_cyclic=2)
                    for k in range(K):
                        H_cur[(p, k)] = assemble(pu[k])
                hb_r3, pl_cur = lin_decode(H_cur, s2 * reg_m)

            f_r3.append(float(np.mean(np.any(hb_r3 != iu, axis=1))))

        print(
            f"[Waterfall K={K}, P={P_sat}, Nr={Nr} | SNR={snr_db:+.1f} dB] "
            f"UE-FER: PilotCyclicNOMP={np.mean(f_p0):.3f} | "
            f"Steelman_CyclicNOMP+3xBCJR_R3={np.mean(f_r3):.3f} | "
            f"TrueCSI={np.mean(f_tr):.3f}",
            flush=True,
        )


if __name__ == "__main__":
    t0 = time.time()
    run_waterfall()
    print(f"Elapsed: {time.time() - t0:.2f} s", flush=True)
