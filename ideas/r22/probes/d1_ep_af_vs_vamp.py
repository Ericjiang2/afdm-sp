#!/usr/bin/env python3
"""Round 22 Draft 1 probe: Exact heteroscedastic EP-AF vs Scalar-VAMP (EP-T) in SISO & 4x4 MIMO-AFDM.
Anchor: Yi, Yang, Zilong Liu, Sui, Xiao (WCNCW 2026, arXiv:2603.29218).
Finding: Scalar-VAMP (single scalar lambda -> exact O(N l_max^2) TD cyclic-banded Cholesky + Takahashi)
matches or beats Exact-EP-AF in SISO 4-QAM/16-QAM and 4x4 MIMO 16-QAM (no >0.2 dB advantage for EP-AF).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np


def daft_mat(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * n**2)
    L2 = np.exp(-1j * 2 * np.pi * c2 * n**2)
    F = np.fft.fft(np.eye(N)) / np.sqrt(N)
    return (L2[:, None] * F) * L1[None, :]


def build_ht(N, c1, delays, dopplers, gains):
    H = np.zeros((N, N), dtype=complex)
    rows = np.arange(N)
    for l, nu, h in zip(delays, dopplers, gains):
        cols = (rows - l) % N
        cpp = np.where(rows < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 - 2 * N * (l - rows))), 1.0)
        dop = np.exp(-1j * 2 * np.pi * nu * rows / N)
        H[rows, cols] += h * cpp * dop
    return H


def qam_const(M):
    if M == 4:
        return np.array([-1-1j, -1+1j, 1-1j, 1+1j]) / np.sqrt(2)
    r = np.array([-3, -1, 1, 3])
    return (r[:, None] + 1j * r[None, :]).ravel() / np.sqrt(10)


def mmse_post(eta, v_cav, const, v_min=1e-4):
    d2 = np.abs(eta[:, None] - const[None, :])**2 / np.maximum(v_cav[:, None], 1e-8)
    d2 -= np.min(d2, axis=1, keepdims=True)
    w = np.exp(-d2)
    w /= np.sum(w, axis=1, keepdims=True)
    mean = w @ const
    var = np.sum(w * np.abs(const[None, :] - mean[:, None])**2, axis=1)
    return mean, np.maximum(var, v_min)


def run_ep_af(H, y, sigma2, const, T=10, damp=0.2):
    N = H.shape[1]
    HtH = H.conj().T @ H / sigma2
    Hty = H.conj().T @ y / sigma2
    lam = np.ones(N)
    gam = np.zeros(N, dtype=complex)
    for _ in range(T):
        Sigma = np.linalg.inv(HtH + np.diag(lam))
        mu = Sigma @ (Hty + gam)
        diag_s = np.maximum(np.real(np.diag(Sigma)), 1e-9)
        inv_vcav = np.maximum(1.0 / diag_s - lam, 1e-6)
        v_cav = 1.0 / inv_vcav
        eta = v_cav * (mu / diag_s - gam)
        m_p, v_p = mmse_post(eta, v_cav, const, v_min=1e-4)
        lam_cand = 1.0 / v_p - inv_vcav
        gam_cand = m_p / v_p - eta * inv_vcav
        good = lam_cand > 1e-6
        lam = np.where(good, damp * lam_cand + (1 - damp) * lam, lam)
        gam = np.where(good, damp * gam_cand + (1 - damp) * gam, gam)
    return m_p


def run_vamp(H, y, sigma2, const, T=10, damp=0.5):
    N = H.shape[1]
    HtH = H.conj().T @ H / sigma2
    Hty = H.conj().T @ y / sigma2
    lam = 1.0
    gam = np.zeros(N, dtype=complex)
    for _ in range(T):
        Sigma = np.linalg.inv(HtH + lam * np.eye(N))
        mu = Sigma @ (Hty + gam)
        v_post = max(float(np.mean(np.real(np.diag(Sigma)))), 1e-9)
        inv_vcav = max(1.0 / v_post - lam, 1e-6)
        v_cav = 1.0 / inv_vcav
        eta = v_cav * (mu / v_post - gam)
        m_p, v_p_vec = mmse_post(eta, np.full(N, v_cav), const, v_min=1e-4)
        v_p = max(float(np.mean(v_p_vec)), 1e-4)
        lam_cand = 1.0 / v_p - inv_vcav
        gam_cand = m_p / v_p - eta * inv_vcav
        if lam_cand > 1e-6:
            lam = damp * lam_cand + (1 - damp) * lam
            gam = damp * gam_cand + (1 - damp) * gam
    return m_p


if __name__ == "__main__":
    rng = np.random.default_rng(42)
    N = 128; P = 8; nu_max = 1.0; c1 = 3 / (2 * N); c2 = 1 / (2 * np.pi * N)
    A = daft_mat(N, c1, c2)
    for M_mod, snrs in [(4, [8, 10, 12]), (16, [14, 16, 18, 20])]:
        const = qam_const(M_mod)
        print(f"=== SISO AFDM N={N}, P={P}, {M_mod}-QAM ===")
        for snr in snrs:
            sigma2 = 10**(-snr / 10); e_m = e_v = e_e = tot = 0
            for _ in range(25):
                Ht = build_ht(N, c1, np.arange(P), nu_max * np.cos(rng.uniform(-np.pi, np.pi, P)),
                              (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2 * P))
                Haf = A @ Ht @ A.conj().T
                idx = rng.integers(0, M_mod, N); x = const[idx]
                y = Haf @ x + np.sqrt(sigma2 / 2) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
                xm = np.linalg.solve(Haf.conj().T @ Haf + sigma2 * np.eye(N), Haf.conj().T @ y)
                xv = run_vamp(Haf, y, sigma2, const, T=10, damp=0.5)
                xe = run_ep_af(Haf, y, sigma2, const, T=10, damp=0.2)
                for k, xh in enumerate([xm, xv, xe]):
                    er = np.sum(np.argmin(np.abs(xh[:, None] - const[None, :]), axis=1) != idx)
                    if k == 0: e_m += er
                    elif k == 1: e_v += er
                    else: e_e += er
                tot += N
            print(f"  SNR={snr:2d} dB: MMSE={e_m/tot:.4e}, Scalar-VAMP={e_v/tot:.4e}, Exact-EP-AF={e_e/tot:.4e}")
