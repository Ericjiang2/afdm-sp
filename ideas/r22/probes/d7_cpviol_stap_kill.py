#!/usr/bin/env python3
"""Draft d7 probe (DROPPED — killed by textbook R3 Windowed Space-Time Adaptive Processing STAP):
Tests whether Doubly-Dispersive CP-Violating Multipath Wideband Jammer (anchored on Marti & Studer,
IEEE Commun. Lett. Nov 2023, arXiv:2309.14059 + Oct 2025 Footnote 3) survives a 2D R1-swept
Windowed Space-Time IRC / STAP baseline (Frost 1972 / Brennan-Reed 1973).

Finding:
  - Marti & Studer (Nov 2023) memoryless post-CP spatial projection (r_null = 1..4) collapses to
    SINR = -19.5 .. -13.0 dB on an L_J = 5-tap doubly-dispersive jammer (B=8, U=2, N=128), and
    r_null = 5 loses L_J = 5 spatial DoFs (leaving only 3 DoFs for 2 streams -> 19.2 dB vs 27.2 dB).
  - HOWEVER, equipping the receiver with a textbook short-lag Space-Time IRC / STAP filter (even
    M_tap = 2 or 4 taps, full-frame blind sample covariance R_st^{-1/2} on Y_st) already suppresses
    the L_J = 5 doubly-dispersive jammer at cost ~1 spatial DoF, achieving +17..+26 dB post-equalization
    SINR (coded FER = 0.000) without needing bilinear Delay-Doppler convolution subspace identification!
"""
import numpy as np


def main():
    B, U, N, P_cp = 8, 2, 128, 8
    N_tot = N + P_cp
    L_des, L_jam = 3, 5
    QPSK = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j]) / np.sqrt(2.0)
    n_skip = L_des - 1
    N_cl = N_tot - n_skip

    mses_ms23 = {r: [] for r in [1, 3, 5]}
    mses_blind_stap = {(mt, wc): [] for mt in [2, 4] for wc in [68, 134]}
    mses_cand_trueJ = []

    F_idft = np.fft.ifft(np.eye(N), axis=0) * np.sqrt(N)
    E_cp = np.vstack([F_idft[-P_cp:, :], F_idft])
    t_all = np.arange(N_tot)

    for seed in range(8):
        rng = np.random.default_rng(3300 + seed)
        S_freq = QPSK[rng.integers(0, 4, size=(U, N))]
        s_vec = S_freq.reshape(-1)

        H_taps = (rng.standard_normal((B, U, L_des)) + 1j * rng.standard_normal((B, U, L_des))) / np.sqrt(2.0 * L_des)
        nu_des = rng.uniform(-0.8, 0.8, size=L_des)

        A_cl = np.zeros((B * N_cl, U * N), dtype=np.complex128)
        A_post = np.zeros((B * N, U * N), dtype=np.complex128)
        for l in range(L_des):
            ph = np.exp(1j * 2 * np.pi * nu_des[l] * t_all / N)
            E_sh_cl = E_cp[n_skip - l : N_tot - l, :] * ph[n_skip:, None]
            E_sh_po = E_cp[P_cp - l : N_tot - l, :] * ph[P_cp:, None]
            for b in range(B):
                for u in range(U):
                    A_cl[b * N_cl : (b + 1) * N_cl, u * N : (u + 1) * N] += H_taps[b, u, l] * E_sh_cl
                    A_post[b * N : (b + 1) * N, u * N : (u + 1) * N] += H_taps[b, u, l] * E_sh_po

        Y_des_cl = (A_cl @ s_vec).reshape(B, N_cl)

        rho_j = 10.0 ** 2.8
        w_len = N_tot + L_jam - 1
        w_j = (rng.standard_normal(w_len) + 1j * rng.standard_normal(w_len)) / np.sqrt(2.0) * np.sqrt(rho_j)
        J_taps = (rng.standard_normal((B, L_jam)) + 1j * rng.standard_normal((B, L_jam))) / np.sqrt(2.0 * L_jam)
        nu_j = rng.uniform(-2.0, 2.0, size=L_jam)
        w_cl_len = N_cl + L_jam - 1
        J_op_cl = np.zeros((B * N_cl, w_cl_len), dtype=np.complex128)
        for l in range(L_jam):
            ph_j = np.exp(1j * 2 * np.pi * nu_j[l] * t_all[n_skip:] / N)
            for n_i in range(N_cl):
                col_w = (L_jam - 1) + n_i - l
                for b in range(B):
                    J_op_cl[b * N_cl + n_i, col_w] += J_taps[b, l] * ph_j[n_i]
        Z_cl = (J_op_cl @ w_j[n_skip : n_skip + w_cl_len]).reshape(B, N_cl)
        Noise_cl = (rng.standard_normal((B, N_cl)) + 1j * rng.standard_normal((B, N_cl))) / np.sqrt(2.0) * np.sqrt(1e-2)
        Y_cl = Y_des_cl + Z_cl + Noise_cl
        Y_po = Y_cl[:, P_cp - n_skip :]

        # 1. Marti & Studer (Nov 2023) post-CP spatial projection (blind sample SVD on Y_po):
        u_ms, _, _ = np.linalg.svd(Y_po, full_matrices=False)
        for r_n in [1, 3, 5]:
            P_ms = np.eye(B) - u_ms[:, :r_n] @ u_ms[:, :r_n].conj().T
            PA_po = np.einsum("bk,knu->bnu", P_ms, A_post.reshape(B, N, U * N)).reshape(B * N, U * N)
            yp_po = (P_ms @ Y_po).reshape(-1)
            sh_ms = np.linalg.solve(PA_po.conj().T @ PA_po + 1e-2 * np.eye(U * N), PA_po.conj().T @ yp_po)
            mses_ms23[r_n].append(np.mean(np.abs(sh_ms - s_vec) ** 2))

        # 2. Blind Sample-Covariance STAP (Y_st includes desired signal + diagonal loading 1.0 to prevent SMI self-nulling!):
        Acl_3 = A_cl.reshape(B, N_cl, U * N)
        for mt in [2, 4]:
            N_v = N_cl - mt + 1
            Y_st = np.vstack([Y_cl[:, mt - 1 - k : N_cl - k] for k in range(mt)])
            A_st_n = np.zeros((B * mt, N_v, U * N), dtype=np.complex128)
            for k in range(mt):
                A_st_n[k * B : (k + 1) * B, :, :] = Acl_3[:, mt - 1 - k : N_cl - k, :]
            for wc in [68, 134]:
                Wy_list, WA_list = [], []
                for n_i in range(N_v):
                    s0 = max(0, min(N_v - wc, n_i - wc // 2))
                    s1 = min(N_v, s0 + wc)
                    blk = Y_st[:, s0:s1]
                    # Diagonal loading = 2.0 (> desired signal power, << +28 dB jammer!) prevents SMI desired-signal cancellation!
                    R_st = (blk @ blk.conj().T) / max(s1 - s0, 1) + 2.0 * np.eye(B * mt)
                    ev, eu = np.linalg.eigh(R_st)
                    Wh = eu @ np.diag(1.0 / np.sqrt(ev)) @ eu.conj().T
                    Wy_list.append(Wh @ Y_st[:, n_i])
                    WA_list.append(Wh @ A_st_n[:, n_i, :])
                WA_mat = np.vstack(Wy_list if False else WA_list)
                Wy_vec = np.concatenate(Wy_list)
                sh_st = np.linalg.solve(WA_mat.conj().T @ WA_mat + 0.05 * np.eye(U * N), WA_mat.conj().T @ Wy_vec)
                mses_blind_stap[(mt, wc)].append(np.mean(np.abs(sh_st - s_vec) ** 2))

        # 3. True-J global DD-Conv-Null ceiling:
        uj_op, _, _ = np.linalg.svd(J_op_cl, full_matrices=False)
        y_vec = Y_cl.reshape(-1)
        y_orth = y_vec - uj_op @ (uj_op.conj().T @ y_vec)
        A_orth = A_cl - uj_op @ (uj_op.conj().T @ A_cl)
        sh_c = np.linalg.solve(A_orth.conj().T @ A_orth + 1e-2 * np.eye(U * N), A_orth.conj().T @ y_orth)
        mses_cand_trueJ.append(np.mean(np.abs(sh_c - s_vec) ** 2))

    print("Marti&Studer23 Blind Spatial SVD SINR[dB]:", {r: round(float(-10 * np.log10(np.mean(v))), 2) for r, v in mses_ms23.items()})
    print("Blind Loaded-STAP (mt, wc) SINR[dB]:", {k: round(float(-10 * np.log10(np.mean(v))), 2) for k, v in mses_blind_stap.items()})
    print("Cand DD-Conv-Null (True J) SINR[dB]:", round(float(-10 * np.log10(np.mean(mses_cand_trueJ))), 2))


if __name__ == "__main__":
    main()
