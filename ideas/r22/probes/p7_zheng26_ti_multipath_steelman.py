#!/usr/bin/env python3
"""Round 22 Runner-k Probe D7: Tone-Injection AFDM under Soft-Limiter PA & Multipath.

Anchor: Yupeng Zheng, Ang Li, Jinfei Wang, Yi Ma & Rahim Tafazolli, Apr 2026
(arXiv:2604.18060, CR-TI evaluated only over 1-tap AWGN in Sec. IV-C).
Tests 64-QAM CR-TI at IBO = 4.5 dB over both AWGN and 4-path doubly-dispersive AFDM
against: (1) NoTI, (2) textbook 2-iteration Kim-Stuber receiver clipping cancellation
(RxIC_NoTI, zero Tx power tax), and (3) OracleB upper bound (gifting exact injected
lattice vector b to the receiver, GATES S3 Q3).
"""
import time
import numpy as np


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(123)
    N = 256
    pts = np.arange(-7, 8, 2)
    qam = (pts[:, None] + 1j * pts[None, :]).ravel()
    Es = 42.0
    delta = 16.0
    c1 = 3.0 / (2.0 * N)
    n = np.arange(N)
    D1 = np.diag(np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2)))
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = F @ D1
    AH = A.conj().T
    C0 = delta * AH
    C = np.hstack([C0, -C0, 1j * C0, -1j * C0])

    def cr_ti(s, T=20, Np=16):
        b = np.zeros(N, dtype=complex)
        x = AH @ s
        for _ in range(T):
            ab = np.abs(x)
            pk = np.where((ab >= np.roll(ab, 1)) & (ab >= np.roll(ab, -1)))[0]
            pk = pk[np.argsort(ab[pk])[::-1][:Np]]
            xp = x[pk]
            w = (np.abs(xp) ** 3) * xp.conj()
            scores = -np.real(w @ C[pk, :])
            kbest = int(np.argmax(scores))
            if scores[kbest] <= 0:
                break
            x_new = x + C[:, kbest]
            if np.max(np.abs(x_new)) >= np.max(ab):
                break
            x = x_new
            b[kbest % N] += [1, -1, 1j, -1j][kbest // N]
        return b

    def soft_limit(x, ibo_db=4.5):
        p_avg = np.mean(np.abs(x) ** 2)
        eta = np.sqrt((10.0 ** (ibo_db / 10.0)) * p_avg)
        ab = np.abs(x)
        return np.where(ab > eta, eta * x / (ab + 1e-15), x)

    def mod_demod(z):
        return (z.real - delta * np.floor(z.real / delta + 0.5)) + 1j * (
            z.imag - delta * np.floor(z.imag / delta + 0.5)
        )

    def ser_64(sh, st):
        ih = np.argmin(np.abs(sh[:, None] - qam[None, :]) ** 2, axis=1)
        it = np.argmin(np.abs(st[:, None] - qam[None, :]) ** 2, axis=1)
        return np.mean(ih != it)

    for chan in ["AWGN", "Multipath_P4"]:
        for snr_db in [22, 26, 30]:
            res = {k: [] for k in ["NoTI", "RxIC_NoTI", "CRTI_ULMMSE", "CRTI_SparseB", "CRTI_OracleB"]}
            for _ in range(35):
                s = qam[rng.integers(0, 64, N)]
                b = cr_ti(s, T=20, Np=16)
                s_ti = s + delta * b
                pg = np.mean(np.abs(s_ti) ** 2) / Es
                x0 = soft_limit(AH @ s, 4.5)
                x1 = soft_limit((AH @ s_ti) / np.sqrt(pg), 4.5)
                if chan == "AWGN":
                    H_td = np.eye(N, dtype=complex)
                else:
                    H_td = np.zeros((N, N), dtype=complex)
                    gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
                    for p in range(4):
                        l = p * 2
                        nu = rng.uniform(-1.2, 1.2)
                        idx = (n - l) % N
                        cpp = np.where(n < l, np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 - 2.0 * N * (l - n))), 1.0)
                        H_td[n, idx] += gains[p] * cpp * np.exp(1j * 2.0 * np.pi * nu * n / N)
                Heff = A @ H_td @ AH
                sig2 = Es * (10.0 ** (-snr_db / 10.0))
                w = np.sqrt(sig2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))

                y0 = A @ (H_td @ x0) + w
                G0 = Heff.conj().T @ np.linalg.inv(Heff @ Heff.conj().T + (sig2 / Es + 0.008) * np.eye(N))
                mu0 = np.real(np.sum(G0 * Heff.T, axis=1))
                sh0 = (G0 @ y0) / (mu0 + 1e-12)
                res["NoTI"].append(ser_64(sh0, s))

                sh_ic = sh0.copy()
                for _ in range(2):
                    s_hard = qam[np.argmin(np.abs(sh_ic[:, None] - qam[None, :]) ** 2, axis=1)]
                    x_rec = AH @ s_hard
                    d_hat = soft_limit(x_rec, 4.5) - x_rec
                    y_ic = y0 - A @ (H_td @ d_hat)
                    G0c = Heff.conj().T @ np.linalg.inv(Heff @ Heff.conj().T + (sig2 / Es) * np.eye(N))
                    mu0c = np.real(np.sum(G0c * Heff.T, axis=1))
                    sh_ic = (G0c @ y_ic) / (mu0c + 1e-12)
                res["RxIC_NoTI"].append(ser_64(sh_ic, s))

                y1 = A @ (H_td @ x1) + w
                He1 = Heff / np.sqrt(pg)
                sig_s = pg * Es
                G1 = He1.conj().T @ np.linalg.inv(He1 @ He1.conj().T + (sig2 / sig_s) * np.eye(N))
                mu1 = np.real(np.sum(G1 * He1.T, axis=1))
                z1 = (G1 @ y1) / (mu1 + 1e-12)
                res["CRTI_ULMMSE"].append(ser_64(mod_demod(z1), s))

                zh = z1.copy()
                b_acc = np.zeros(N, dtype=complex)
                for _ in range(2):
                    db = np.floor(zh.real / delta + 0.5) + 1j * np.floor(zh.imag / delta + 0.5)
                    b_acc += db
                    y1_rem = y1 - He1 @ (delta * b_acc)
                    G1o = He1.conj().T @ np.linalg.inv(He1 @ He1.conj().T + (sig2 / Es) * np.eye(N))
                    mu1o = np.real(np.sum(G1o * He1.T, axis=1))
                    zh = (G1o @ y1_rem) / (mu1o + 1e-12)
                res["CRTI_SparseB"].append(ser_64(mod_demod(zh), s))

                y1_or = y1 - He1 @ (delta * b)
                G1o = He1.conj().T @ np.linalg.inv(He1 @ He1.conj().T + (sig2 / Es) * np.eye(N))
                mu1o = np.real(np.sum(G1o * He1.T, axis=1))
                res["CRTI_OracleB"].append(ser_64((G1o @ y1_or) / (mu1o + 1e-12), s))
            print(f"{chan} SNR={snr_db}: " + " ".join(f"{k}={np.mean(v):.4f}" for k, v in res.items()))
    print(f"Elapsed: {time.time()-t0:.2f}s")


if __name__ == "__main__":
    run_probe()
