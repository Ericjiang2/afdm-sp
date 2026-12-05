#!/usr/bin/env python3
"""Round 22 Runner-k Probe D6: Shared Short Pilot Region for Uplink MU-MIMO-AFDM.

Anchor: Ruizhe Wang, Cunhua Pan & Jiangzhou Wang, IEEE TSP 2026 (CSEP requires K*Mp
disjoint pilot+guard bins). Tests whether shrinking K=8 users' orthogonal pilots down
to one shared 17% random-QPSK pilot region leaves headroom over textbook Joint Multi-User
3D-NOMP (Mamandipoor et al., IEEE TSP 2016).
"""
import time
import numpy as np


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(20261205)
    N = 256
    N_bs = 16
    K = 8
    P = 3
    L_max = 6
    nu_max = 1.5
    M_shared = 44  # 44 / 256 = 17.2% total pilot+guard overhead across all K=8 users
    pilot_len = M_shared - L_max  # 38 clean pilot samples after L_max guard

    n_obs = np.arange(L_max, M_shared)
    snr_db = 15.0
    sig2 = (K * 1.0) * (10.0 ** (-snr_db / 10.0))

    nmses = []
    for _ in range(12):
        # Random QPSK shared time-domain pilot per user preceded by L_max zeros
        X_pil = np.zeros((K, M_shared), dtype=complex)
        for k in range(K):
            qpsk = ((rng.integers(0, 2, pilot_len) * 2 - 1) +
                    1j * (rng.integers(0, 2, pilot_len) * 2 - 1)) / np.sqrt(2.0)
            X_pil[k, L_max:] = qpsk

        # True 3D doubly-dispersive MIMO channel per user
        H_true = np.zeros((K, N_bs, len(n_obs)), dtype=complex)
        Y = np.sqrt(sig2 / 2.0) * (
            rng.standard_normal((N_bs, len(n_obs))) + 1j * rng.standard_normal((N_bs, len(n_obs)))
        )
        # Prebuild fine grid for fast 3D-NOMP initialization + Newton refinement
        delays_true = []
        for k in range(K):
            for _p in range(P):
                l_tau = int(rng.integers(0, L_max + 1))
                nu = rng.uniform(-nu_max, nu_max)
                u_ang = rng.uniform(-0.85, 0.85)
                g = (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0 * P)
                a_bs = np.exp(1j * np.pi * np.arange(N_bs) * u_ang) / np.sqrt(N_bs)
                s_shift = X_pil[k, n_obs - l_tau] * np.exp(1j * 2.0 * np.pi * nu * n_obs / N)
                comp = g * np.outer(a_bs, s_shift)
                H_true[k] += comp * np.sqrt(N_bs)
                Y += comp * np.sqrt(N_bs)
                delays_true.append((k, l_tau, nu, u_ang, g))

        # Textbook Joint Multi-User 3D-NOMP (user, integer tap, continuous nu, continuous u_ang)
        nu_grid = np.linspace(-nu_max, nu_max, 19)
        u_grid = np.linspace(-0.9, 0.9, 33)
        A_u = np.exp(1j * np.pi * np.arange(N_bs)[:, None] * u_grid[None, :])  # N_bs x G_u

        R = Y.copy()
        atoms = []
        meta = []
        max_paths = K * P + 4
        for _step in range(max_paths):
            best_val = -1.0
            best_tup = None
            # Coarse 3D correlation across (k, l, nu_grid, u_grid)
            proj_u = A_u.conj().T @ R  # G_u x T_obs
            for k in range(K):
                for l_tau in range(L_max + 1):
                    s_base = X_pil[k, n_obs - l_tau]
                    # T_obs x G_nu
                    E_nu = s_base[:, None] * np.exp(1j * 2.0 * np.pi * n_obs[:, None] * nu_grid[None, :] / N)
                    corr = np.abs(proj_u @ E_nu.conj()) ** 2
                    idx = np.unravel_index(np.argmax(corr), corr.shape)
                    if corr[idx] > best_val:
                        best_val = float(corr[idx])
                        best_tup = (k, l_tau, float(nu_grid[idx[1]]), float(u_grid[idx[0]]))

            k_b, l_b, nu_b, u_b = best_tup
            # 3-step coordinate Newton refinement on (nu, u)
            s_base = X_pil[k_b, n_obs - l_b]
            for _ref in range(4):
                a_vec = np.exp(1j * np.pi * np.arange(N_bs) * u_b)
                da_vec = 1j * np.pi * np.arange(N_bs) * a_vec
                d2a_vec = -(np.pi * np.arange(N_bs)) ** 2 * a_vec
                e_vec = s_base * np.exp(1j * 2.0 * np.pi * nu_b * n_obs / N)
                de_vec = (1j * 2.0 * np.pi * n_obs / N) * e_vec
                d2e_vec = -((2.0 * np.pi * n_obs / N) ** 2) * e_vec

                # Refine u_b
                z_u = R @ e_vec.conj()
                f0 = np.vdot(a_vec, z_u)
                f1 = np.vdot(da_vec, z_u)
                f2 = np.vdot(d2a_vec, z_u)
                g1 = 2.0 * np.real(np.conj(f0) * f1)
                g2 = 2.0 * (np.abs(f1) ** 2 + np.real(np.conj(f0) * f2))
                if g2 < -1e-12:
                    u_b = float(np.clip(u_b - g1 / g2, -0.98, 0.98))

                # Refine nu_b
                a_vec = np.exp(1j * np.pi * np.arange(N_bs) * u_b)
                z_nu = a_vec.conj() @ R
                h0 = np.vdot(e_vec, z_nu)
                h1 = np.vdot(de_vec, z_nu)
                h2 = np.vdot(d2e_vec, z_nu)
                q1 = 2.0 * np.real(np.conj(h0) * h1)
                q2 = 2.0 * (np.abs(h1) ** 2 + np.real(np.conj(h0) * h2))
                if q2 < -1e-12:
                    nu_b = float(np.clip(nu_b - q1 / q2, -nu_max * 1.1, nu_max * 1.1))

            atom = np.outer(
                np.exp(1j * np.pi * np.arange(N_bs) * u_b),
                s_base * np.exp(1j * 2.0 * np.pi * nu_b * n_obs / N),
            )
            atom /= np.linalg.norm(atom)
            atoms.append(atom.ravel())
            meta.append((k_b, atom))
            Phi = np.column_stack(atoms)
            coeffs, _, _, _ = np.linalg.lstsq(Phi, Y.ravel(), rcond=None)
            R = (Y.ravel() - Phi @ coeffs).reshape(N_bs, len(n_obs))
            if np.mean(np.abs(R) ** 2) < 1.15 * sig2:
                break

        H_hat = np.zeros_like(H_true)
        for c, (k_m, at_mat) in zip(coeffs, meta):
            H_hat[k_m] += c * at_mat
        err = np.sum(np.abs(H_hat - H_true) ** 2) / np.sum(np.abs(H_true) ** 2)
        nmses.append(err)

    nmse_db = 10.0 * np.log10(np.mean(nmses))
    print(f"Shared-Pilot (17.2% total for K=8, N_bs=16) Joint 3D-NOMP NMSE = {nmse_db:.2f} dB | elapsed={time.time()-t0:.2f}s")


if __name__ == "__main__":
    run_probe()
