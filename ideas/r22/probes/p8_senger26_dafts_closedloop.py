#!/usr/bin/env python3
"""Round 22 Runner-k Probe D8: DAFT-s-AFDM Residual Chirp Rate in Closed Loop (PA + R3).

Anchors: Senger, Rou & de Abreu, Oct 2026 (arXiv:2610.09851) and Tao et al., IEEE TWC 2026.
Tests whether the uncoded LMMSE BER Schur-convexity ranking across residual chirp rate
beta = c2 - delta2 flips by >= 0.8 dB when placed under a realistic UE Rapp PA (IBO=3.5 dB)
plus soft-feedback R3 MMSE-PIC equalization (measured via soft-output GMI and BER).
"""
import time
import numpy as np


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(7)
    N = 128
    M = 64
    c1 = 15.0 / 128.0
    d1 = 15.0 / 64.0
    nN = np.arange(N)
    nM = np.arange(M)
    FN = np.fft.fft(np.eye(N), norm="ortho")
    FM = np.fft.fft(np.eye(M), norm="ortho")
    LN_c1 = np.diag(np.exp(-1j * 2.0 * np.pi * c1 * (nN ** 2)))
    LM_d1 = np.diag(np.exp(-1j * 2.0 * np.pi * d1 * (nM ** 2)))
    Q_mat = LN_c1.conj().T @ FN.conj().T
    Gam0 = np.zeros((N, M))
    Gam0[:M, :M] = np.eye(M)

    def make_U(beta):
        LM_b = np.diag(np.exp(1j * 2.0 * np.pi * beta * (nM ** 2)))
        return LM_b @ FM @ LM_d1

    def rapp_pa(x, psat, p=2.0):
        asat = np.sqrt(psat)
        ab = np.abs(x)
        scale = 1.0 / ((1.0 + (ab / (asat + 1e-15)) ** (2.0 * p)) ** (1.0 / (2.0 * p)))
        return x * scale

    def qpsk_gmi(z, sinr_vec, bits_true):
        llr_re = 2.0 * np.sqrt(2.0) * z.real * sinr_vec
        llr_im = 2.0 * np.sqrt(2.0) * z.imag * sinr_vec
        llrs = np.empty(2 * len(z))
        llrs[0::2] = llr_re
        llrs[1::2] = llr_im
        signs = 1.0 - 2.0 * bits_true
        gmi = 1.0 - np.mean(np.log2(1.0 + np.exp(-np.clip(signs * llrs, -30, 30))))
        ber = np.mean((llrs < 0) != (bits_true == 1))
        return 2.0 * gmi, ber

    betas = {
        "beta_0": 0.0,
        "beta_1/3": 1.0 / 3.0,
        "beta_1/16": 1.0 / 16.0,
        "beta_pi": (np.pi % 1.0),
    }
    Us = {k: make_U(b) for k, b in betas.items()}

    for pa_mode in ["LinearPA", "RappPA_IBO3.5dB"]:
        print(f"=== {pa_mode} ===")
        for snr_db in [8, 12, 16]:
            out_ber = {k: [] for k in betas}
            out_gmi0 = {k: [] for k in betas}
            out_gmi_r3 = {k: [] for k in betas}
            for _ in range(120):
                bits = rng.integers(0, 2, 2 * M)
                sym = ((1 - 2 * bits[0::2]) + 1j * (1 - 2 * bits[1::2])) / np.sqrt(2.0)
                H = np.zeros((N, N), dtype=complex)
                gains = rng.standard_normal(3) + 1j * rng.standard_normal(3)
                gains /= np.linalg.norm(gains)
                delays = rng.integers(0, 4, 3)
                dops = 3.0 * np.cos(rng.uniform(0, 2 * np.pi, 3))
                for p in range(3):
                    idx = (nN - delays[p]) % N
                    H[nN, idx] += gains[p] * np.exp(1j * 2.0 * np.pi * dops[p] * nN / N)
                N0 = 10.0 ** (-snr_db / 10.0)
                w = np.sqrt(N0 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
                HQG = H @ Q_mat @ Gam0
                for k, U in Us.items():
                    s_tx = Q_mat @ Gam0 @ (U @ sym)
                    if pa_mode != "LinearPA":
                        psat = (M / N) * (10.0 ** (3.5 / 10.0))
                        s_tx = rapp_pa(s_tx, psat, p=2.0)
                    r = H @ s_tx + w
                    He = HQG @ U
                    G = He.conj().T @ np.linalg.inv(He @ He.conj().T + N0 * np.eye(N))
                    mu = np.real(np.sum(G * He.T, axis=1))
                    z0 = (G @ r) / (mu + 1e-12)
                    sinr0 = mu / np.maximum(1.0 - mu, 1e-6)
                    g0, ber0 = qpsk_gmi(z0, sinr0, bits)
                    out_ber[k].append(ber0)
                    out_gmi0[k].append(g0)

                    z_cur, sinr_cur = z0, sinr0
                    for _it in range(2):
                        lr = np.clip(2.0 * np.sqrt(2.0) * z_cur.real * sinr_cur, -20, 20)
                        li = np.clip(2.0 * np.sqrt(2.0) * z_cur.imag * sinr_cur, -20, 20)
                        d_hat = (np.tanh(lr / 2.0) + 1j * np.tanh(li / 2.0)) / np.sqrt(2.0)
                        v_hat = np.maximum(1.0 - np.abs(d_hat) ** 2, 1e-4)
                        r_res = r - He @ d_hat
                        Sigma = (He * v_hat[None, :]) @ He.conj().T + N0 * np.eye(N)
                        SinvH = np.linalg.solve(Sigma, He)
                        denom = np.real(np.sum(He.conj() * SinvH, axis=0))
                        z_cur = d_hat + (SinvH.conj().T @ r_res) / (denom + 1e-12)
                        sinr_cur = denom / np.maximum(1.0 - v_hat * denom, 1e-6)
                    g_r3, _ = qpsk_gmi(z_cur, sinr_cur, bits)
                    out_gmi_r3[k].append(g_r3)
            print(f"SNR={snr_db:2d}dB | BER0: " + " ".join(f"{k}={np.mean(out_ber[k]):.4f}" for k in betas))
            print(
                f"         | GMI0: "
                + " ".join(f"{k}={np.mean(out_gmi0[k]):.3f}" for k in betas)
                + " | GMI_R3: "
                + " ".join(f"{k}={np.mean(out_gmi_r3[k]):.3f}" for k in betas)
            )
    print(f"Elapsed: {time.time()-t0:.2f}s")


if __name__ == "__main__":
    run_probe()
