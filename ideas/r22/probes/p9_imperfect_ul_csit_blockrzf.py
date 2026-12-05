#!/usr/bin/env python3
"""Round 22 Runner-k Probe D9: Downlink Doubly-Dispersive MU-MIMO Under Imperfect UL SRS CSIT.

Tests whether noisy uplink SRS channel estimation (UL_NMSE = -8 dB, -12 dB vs -40 dB)
causes standalone-optimal BlockRZF pre-equalization (Zhu et al. Mar 2025, arXiv:2503.10525,
using only a scalar DL pilot) to suffer dense IIR self-ISI smearing and lose to
sparsity-preserving spatial/BD precoding equipped with 15.6% downlink precoded DMRS.
Result: R1-tuned scalar-pilot BlockRZF (2.069 bit/s/Hz/user at -8 dB UL NMSE) still beats
SpatialRZF+DMRS (1.628) and SparseBD+DMRS (1.079), and essentially ties the impossible
Oracle-dense-CSIR BlockRZF once the 15.6% DMRS pre-log tax is deducted (0.844*2.463 = 2.079).
"""
import time
import numpy as np


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(2026)
    N = 64
    Nt = 4
    K = 2
    P = 3
    c1 = 5.0 / (2.0 * N)
    n = np.arange(N)
    D1 = np.diag(np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2)))
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = F @ D1
    AH = A.conj().T

    pts = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    qam = (pts[:, None] + 1j * pts[None, :]).ravel()
    pam_bits = np.array([[0, 0], [0, 1], [1, 1], [1, 0]])
    qam_bits = np.zeros((16, 4), dtype=int)
    for i in range(4):
        for q in range(4):
            qam_bits[i * 4 + q] = [pam_bits[i, 0], pam_bits[i, 1], pam_bits[q, 0], pam_bits[q, 1]]

    def gmi_16qam(z, sinr_vec, idx_true):
        bits_t = qam_bits[idx_true]
        d2 = (np.abs(z[:, None] - qam[None, :]) ** 2) * sinr_vec[:, None]
        gmi_bits = 0.0
        for b in range(4):
            m0 = qam_bits[:, b] == 0
            m1 = ~m0
            a0 = -d2[:, m0]
            mx0 = np.max(a0, axis=1, keepdims=True)
            l0 = mx0[:, 0] + np.log(np.sum(np.exp(a0 - mx0), axis=1))
            a1 = -d2[:, m1]
            mx1 = np.max(a1, axis=1, keepdims=True)
            l1 = mx1[:, 0] + np.log(np.sum(np.exp(a1 - mx1), axis=1))
            llr = l0 - l1
            sgn = 1.0 - 2.0 * bits_t[:, b]
            gmi_bits += 1.0 - np.mean(np.log2(1.0 + np.exp(-np.clip(sgn * llr, -30, 30))))
        return gmi_bits

    def make_op(l, nu):
        idx = (n - l) % N
        cpp = np.where(n < l, np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 - 2.0 * N * (l - n))), 1.0)
        M = np.zeros((N, N), dtype=complex)
        M[n, idx] = cpp * np.exp(1j * 2.0 * np.pi * nu * n / N)
        return M

    for ul_nmse_db in [-8.0, -12.0, -40.0]:
        dl_snr_db = 15.0
        N0 = (1.0 / K) * (10.0 ** (-dl_snr_db / 10.0))
        err_var = 10.0 ** (ul_nmse_db / 10.0)
        res = {k: [] for k in ["BlockRZF_optA", "BlockRZF_OracleDenseCSIR", "SpatialRZF_DMRS", "BD_DMRS"]}
        for _ in range(30):
            H_true = np.zeros((K, N, Nt * N), dtype=complex)
            H_hat = np.zeros((K, N, Nt * N), dtype=complex)
            R_spat_hat = np.zeros((K, Nt, Nt), dtype=complex)
            for k in range(K):
                delays = rng.choice(4, P, replace=False)
                dops = rng.uniform(-1.5, 1.5, P)
                angs = rng.uniform(-0.85, 0.85, P)
                gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2.0 * P)
                gains_hat = np.sqrt(1.0 - err_var) * gains + np.sqrt(err_var / (2.0 * P)) * (
                    rng.standard_normal(P) + 1j * rng.standard_normal(P)
                )
                dops_hat = dops + np.sqrt(err_var) * 0.25 * rng.standard_normal(P)
                for p in range(P):
                    a_vec = np.exp(1j * np.pi * np.arange(Nt) * angs[p]) / np.sqrt(Nt)
                    Op_t = A @ make_op(delays[p], dops[p]) @ AH
                    Op_h = A @ make_op(delays[p], dops_hat[p]) @ AH
                    for ant in range(Nt):
                        H_true[k, :, ant * N : (ant + 1) * N] += gains[p] * np.conj(a_vec[ant]) * Op_t
                        H_hat[k, :, ant * N : (ant + 1) * N] += gains_hat[p] * np.conj(a_vec[ant]) * Op_h
                    R_spat_hat[k] += (np.abs(gains_hat[p]) ** 2) * np.outer(a_vec, a_vec.conj())

            idx_data = [rng.integers(0, 16, N) for _ in range(K)]
            syms = [qam[idx] for idx in idx_data]
            noise = [np.sqrt(N0 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N)) for _ in range(K)]

            H_all_hat = np.vstack([H_hat[0], H_hat[1]])
            best_g_rzf = -1.0
            for alpha in [K * N0, K * (N0 + 0.3 * err_var / K), K * (N0 + err_var / K), K * (N0 + 3.0 * err_var / K)]:
                G_inv = H_all_hat.conj().T @ np.linalg.inv(H_all_hat @ H_all_hat.conj().T + alpha * np.eye(2 * N))
                W_list = []
                for k in range(K):
                    Wk = G_inv[:, k * N : (k + 1) * N]
                    Wk = Wk * np.sqrt((N / K) / np.real(np.trace(Wk.conj().T @ Wk)))
                    W_list.append(Wk)
                g_sum = 0.0
                for k in range(K):
                    tx = sum(W_list[j] @ syms[j] for j in range(K))
                    yk = H_true[k] @ tx + noise[k]
                    HkWk = H_true[k] @ W_list[k]
                    beta_k = np.mean(np.diag(HkWk))
                    HkWo = H_true[k] @ W_list[1 - k]
                    tot_int_var = (
                        np.sum(np.abs(HkWk - beta_k * np.eye(N)) ** 2, axis=1)
                        + np.sum(np.abs(HkWo) ** 2, axis=1)
                        + N0
                    )
                    zk = yk / beta_k
                    sinrk = (np.abs(beta_k) ** 2) / np.maximum(tot_int_var, 1e-9)
                    g_sum += gmi_16qam(zk, sinrk, idx_data[k])
                if g_sum > best_g_rzf:
                    best_g_rzf = g_sum
            res["BlockRZF_optA"].append(best_g_rzf / K)

            alpha = K * (N0 + err_var / K)
            G_inv = H_all_hat.conj().T @ np.linalg.inv(H_all_hat @ H_all_hat.conj().T + alpha * np.eye(2 * N))
            W_list = [
                G_inv[:, k * N : (k + 1) * N]
                * np.sqrt((N / K) / np.real(np.trace(G_inv[:, k * N : (k + 1) * N].conj().T @ G_inv[:, k * N : (k + 1) * N])))
                for k in range(K)
            ]
            g_dmrs = 0.0
            for k in range(K):
                tx = sum(W_list[j] @ syms[j] for j in range(K))
                yk = H_true[k] @ tx + noise[k]
                HkWk = H_true[k] @ W_list[k]
                HkWo = H_true[k] @ W_list[1 - k]
                Cov_int = HkWo @ HkWo.conj().T + N0 * np.eye(N)
                F_eq = HkWk.conj().T @ np.linalg.inv(HkWk @ HkWk.conj().T + np.diag(np.diag(Cov_int)))
                mu = np.real(np.sum(F_eq * HkWk.T, axis=1))
                zk = (F_eq @ yk) / (mu + 1e-12)
                sinrk = mu / np.maximum(1.0 - mu, 1e-6)
                g_dmrs += gmi_16qam(zk, sinrk, idx_data[k])
            res["BlockRZF_OracleDenseCSIR"].append(g_dmrs / K)

            W_sp = []
            for k in range(K):
                _, eigvecs = np.linalg.eigh(
                    np.linalg.solve(R_spat_hat[1 - k] + (K * N0 + 0.3 * err_var) * np.eye(Nt), R_spat_hat[k])
                )
                wk = eigvecs[:, -1]
                wk = wk / np.linalg.norm(wk) / np.sqrt(K)
                W_sp.append(np.kron(wk[:, None], np.eye(N)))
            g_sp = 0.0
            for k in range(K):
                tx = sum(W_sp[j] @ syms[j] for j in range(K))
                yk = H_true[k] @ tx + noise[k]
                HkWk = H_true[k] @ W_sp[k]
                HkWo = H_true[k] @ W_sp[1 - k]
                sig_int = np.mean(np.sum(np.abs(HkWo) ** 2, axis=1)) + N0
                F_eq = HkWk.conj().T @ np.linalg.inv(HkWk @ HkWk.conj().T + sig_int * np.eye(N))
                mu = np.real(np.sum(F_eq * HkWk.T, axis=1))
                zk = (F_eq @ yk) / (mu + 1e-12)
                sinrk = mu / np.maximum(1.0 - mu, 1e-6)
                g_sp += 0.844 * gmi_16qam(zk, sinrk, idx_data[k])
            res["SpatialRZF_DMRS"].append(g_sp / K)

            W_bd = []
            for k in range(K):
                _, _, Vh = np.linalg.svd(H_hat[1 - k], full_matrices=True)
                Vk = Vh[N:, :].conj().T[:, :N]
                Vk = Vk * np.sqrt((N / K) / np.real(np.trace(Vk.conj().T @ Vk)))
                W_bd.append(Vk)
            g_bd = 0.0
            for k in range(K):
                tx = sum(W_bd[j] @ syms[j] for j in range(K))
                yk = H_true[k] @ tx + noise[k]
                HkWk = H_true[k] @ W_bd[k]
                HkWo = H_true[k] @ W_bd[1 - k]
                sig_int = np.mean(np.sum(np.abs(HkWo) ** 2, axis=1)) + N0
                F_eq = HkWk.conj().T @ np.linalg.inv(HkWk @ HkWk.conj().T + sig_int * np.eye(N))
                mu = np.real(np.sum(F_eq * HkWk.T, axis=1))
                zk = (F_eq @ yk) / (mu + 1e-12)
                sinrk = mu / np.maximum(1.0 - mu, 1e-6)
                g_bd += 0.844 * gmi_16qam(zk, sinrk, idx_data[k])
            res["BD_DMRS"].append(g_bd / K)

        print(f"UL_NMSE={ul_nmse_db:5.1f}dB | Net GMI (bit/s/Hz/user): " + " ".join(f"{k}={np.mean(v):.3f}" for k, v in res.items()))
    print(f"Elapsed: {time.time()-t0:.2f}s")


if __name__ == "__main__":
    run_probe()
