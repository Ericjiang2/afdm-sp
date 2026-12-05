#!/usr/bin/env python3
"""
Round 24 Probe d1c (Runner m) — Nyquist-Sampled Periodic TDKD + Joint Multi-User MMV-NOMP Steelman (< 6 s):
Verifies exact GATES §3 Q3 headroom on Multi-LEO Cooperative Doubly-Dispersive Uplink (Sun & Shi Jin Jul 2026)
once pilot placement satisfies Bello/Kannu-Schniter time-Doppler Nyquist sampling (4 periodic mini-clusters)
AND multi-user NOMP searches jointly over (user k, tau, nu) in greedy strength order + cyclic refinement + R3!
"""

import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["VECLIB_MAXIMUM_THREADS"] = "1"

import time
import numpy as np


def run_nyquist_steelman_check():
    rng = np.random.default_rng(20261209)
    P_sat, Nr, N, L_cp = 3, 4, 80, 3
    # 4 periodic pilot clusters around N=80 (every 20 samples: covers nu in [-2, +2] at 2x Nyquist!):
    # In each period of 20: [0:3] guard (absorbs preceding data delay <=3), [3:6] pilot (3 chips), [6:20] data (14 chips)
    # Wait: pilot [3:6] delayed by <=3 lands in [3:9], so put data on [9:20] (11 chips/period * 4 = 44 data chips -> 55%,
    # or for N=128, L_cp=3: 4 periods of 32 -> [0:3] guard, [3:7] pilot (4 chips), [7:10] guard, [10:32] data (22*4=88 -> 68.75%!).
    N = 96
    # 4 periods of 24: guard1 [0:3], pilot [3:6], guard2 [6:9], data [9:24] (15*4 = 60 data symbols = 62.5%; pilot clean window [3:9]*4 = 24 samples!)
    pilot_pos, clean_win, data_pos = [], [], []
    for c in range(4):
        base = c * 24
        pilot_pos.extend(range(base + 3, base + 6))
        clean_win.extend(range(base + 3, base + 9))
        data_pos.extend(range(base + 9, base + 24))
    pilot_pos = np.array(pilot_pos)   # 12 pilot chips
    clean_win = np.array(clean_win)   # 24 clean observation samples spanning ENTIRE frame [0..96]!
    data_pos = np.array(data_pos)     # 60 data chips
    Nd = len(data_pos)

    # Unitary IDAFT spreading across the 60 data positions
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

    for K in [1, 4, 6]:
        X_pilots = np.zeros((K, N), dtype=np.complex128)
        for k in range(K):
            pk = (rng.choice([-1.0, 1.0], size=len(pilot_pos)) + 1j * rng.choice([-1.0, 1.0], size=len(pilot_pos))) / np.sqrt(2.0)
            X_pilots[k, pilot_pos] = pk * np.sqrt(36.0 / len(pilot_pos))

        def joint_mu_nomp(y_ant, X_ref, win_idx, paths_per_user=2):
            """Joint Multi-User Continuous 2D-NOMP over all K users simultaneously + LS refit!"""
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
            picked = []  # (k, tc, vc)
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

                for st in (0.18, 0.05, 0.015):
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
                picked.append((ku, tc, vc))
                atoms_list.append(make_atom(ku, tc, vc))
                Am = np.column_stack(atoms_list)
                Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-8 * np.eye(len(atoms_list)))
                res = yw - Hl @ Am.T

            Am = np.column_stack(atoms_list)
            Hl = (yw @ np.conj(Am)) @ np.linalg.inv(Am.T @ np.conj(Am) + 1e-8 * np.eye(len(atoms_list)))
            per_user = {k: [] for k in range(K_u)}
            for ii, (ku, tc, vc) in enumerate(picked):
                per_user[ku].append((tc, vc, Hl[:, ii]))
            return per_user

        def assemble(est_list):
            Ht = np.zeros((Nr, N, N), dtype=np.complex128)
            for tc, vc, hv in est_list:
                Ht += hv[:, None, None] * dd_op(tc, vc)[None, :, :]
            return Ht.reshape(Nr * N, N)

        snr_db = 6.0
        sigma2 = 10.0 ** (-snr_db / 10.0)
        ber_nm, ber_r3, ber_tr = [], [], []
        sinr_nm, sinr_r3, sinr_tr = [], [], []

        for _ in range(16):
            bits = rng.integers(0, 2, size=(K, Nd, 2))
            dq = ((2 * bits[:, :, 0] - 1) + 1j * (2 * bits[:, :, 1] - 1)) / np.sqrt(2.0)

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

            def solve_d(Hd):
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
                Ht = np.vstack(Hs)
                G = Ht.conj().T @ Ht + sigma2 * np.eye(K * Nd)
                return np.linalg.solve(G, Ht.conj().T @ yv).reshape(K, Nd)

            d_tr = solve_d(H_tr)

            H_nm = {}
            for p in range(P_sat):
                pu = joint_mu_nomp(Ys[p], X_pilots, clean_win, paths_per_user=2)
                for k in range(K):
                    H_nm[(p, k)] = assemble(pu[k])
            d_nm = solve_d(H_nm)

            # R3: 2 rounds centralized soft-QPSK data + pilot full-frame Joint MU-NOMP!
            d_cur = d_nm.copy()
            H_r3 = dict(H_nm)
            all_idx = np.arange(N)
            for _ in range(2):
                hard = (np.sign(np.real(d_cur)) + 1j * np.sign(np.imag(d_cur))) / np.sqrt(2.0)
                vp = max(float(np.mean(np.abs(d_cur - hard) ** 2)), sigma2 * 0.5, 0.03)
                ds = (np.tanh(np.real(d_cur) * np.sqrt(2.0) / vp) + 1j * np.tanh(np.imag(d_cur) * np.sqrt(2.0) / vp)) / np.sqrt(2.0)
                xs = X_pilots.copy()
                for k in range(K):
                    xs[k, data_pos] = AH_d @ ds[k]
                for p in range(P_sat):
                    pu = joint_mu_nomp(Ys[p], xs, all_idx, paths_per_user=2)
                    for k in range(K):
                        H_r3[(p, k)] = assemble(pu[k])
                d_cur = solve_d(H_r3)

            def bfn(de):
                return 0.5 * (float(np.mean((np.real(de) < 0) != (bits[:, :, 0] == 0))) +
                              float(np.mean((np.imag(de) < 0) != (bits[:, :, 1] == 0))))

            def psinr(de):
                c = np.vdot(dq, de) / (K * Nd)
                pt = float(np.mean(np.abs(de) ** 2))
                s2 = float(np.abs(c) ** 2)
                return 10.0 * np.log10(s2 / max(pt - s2, 1e-9))

            ber_nm.append(bfn(d_nm)); ber_r3.append(bfn(d_cur)); ber_tr.append(bfn(d_tr))
            sinr_nm.append(psinr(d_nm)); sinr_r3.append(psinr(d_cur)); sinr_tr.append(psinr(d_tr))

        print(
            f"[Nyquist TDKD + Joint-NOMP | K={K} | SNR={snr_db:.1f} dB] "
            f"BER: PilotNOMP={np.mean(ber_nm):.4f} | Steelman_JointNOMP+R3={np.mean(ber_r3):.4f} | TrueCSI={np.mean(ber_tr):.4f} || "
            f"Gap(True - PilotNOMP)={np.mean(np.array(sinr_tr)-np.array(sinr_nm)):+.2f} dB | "
            f"Gap(True - Steelman_R3)={np.mean(np.array(sinr_tr)-np.array(sinr_r3)):+.2f} dB",
            flush=True,
        )


if __name__ == "__main__":
    t0 = time.time()
    run_nyquist_steelman_check()
    print(f"Elapsed: {time.time() - t0:.2f} s", flush=True)
