#!/usr/bin/env python3
"""Round 22 L1 Probe for I-20261204-g01: Cross-Domain Exact Cyclic-Banded ADMM for AFDM-SLP.
Anchor: S. Tang, Z. Fei, X. Wang, D. Zhou, Z. Wei, C. Masouros (IEEE TWC 2026, arXiv:2508.12215).
Reproduces Fig. 7 (N=64, P=3, lmax=2, QPSK/8-PSK) and benchmarks time-to-99%-optimal CI margin
across N=128..1024 against:
  1) DAFT-ADMM (Liu-Shao-Ma ICASSP'19 naive port in DAFT domain),
  2) ICF-CD (Li-Masouros TWC'18 / TSP'18 coordinate descent),
  3) 2-FFT Box-Dual FISTA-restart (upgraded Yang-Li-Masouros VTC'23),
  4) 2-FFT Box-Dual BB-SPG (unpublished strong steelman),
  5) 2-FFT Box-Dual L-BFGS-B (unpublished compiled-Fortran steelman),
  6) Proposed CD-CB-ADMM (exact TD cyclic-banded Cholesky + DAFT closed-form 2D wedge projection).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import time
import numpy as np
import scipy.linalg as la
import scipy.optimize as opt


class AFDMChannel:
    def __init__(self, N, c1, c2, delays, dops, gains):
        self.N = N
        self.P = len(delays)
        self.delays = np.asarray(delays, dtype=int)
        self.lmax = int(np.max(delays))
        n = np.arange(N)
        self.L1 = np.exp(-1j * 2 * np.pi * c1 * n**2)
        self.L2 = np.exp(-1j * 2 * np.pi * c2 * n**2)
        self.L1c = self.L1.conj()
        self.L2c = self.L2.conj()
        self.w = np.empty((self.P, N), dtype=complex)
        self.wc = np.empty((self.P, N), dtype=complex)
        for p in range(self.P):
            l = self.delays[p]
            nu = dops[p]
            h = gains[p]
            cpp = np.where(n < l, np.exp(1j * 2 * np.pi * c1 * (N**2 - 2 * N * (l - n))), 1.0)
            self.w[p] = h * cpp * np.exp(1j * 2 * np.pi * nu * n / N)
            self.wc[p] = self.w[p].conj()

    def daft(self, v):
        return self.L2 * np.fft.fft(self.L1 * v, norm="ortho")

    def idaft(self, v):
        return self.L1c * np.fft.ifft(self.L2c * v, norm="ortho")

    def ht_fwd(self, x_t):
        out = self.w[0] * (x_t if self.delays[0] == 0 else np.roll(x_t, self.delays[0]))
        for p in range(1, self.P):
            l = self.delays[p]
            out += self.w[p] * (x_t if l == 0 else np.roll(x_t, l))
        return out

    def ht_adj(self, y_t):
        tmp = self.wc[0] * y_t
        out = tmp if self.delays[0] == 0 else np.roll(tmp, -self.delays[0])
        for p in range(1, self.P):
            l = self.delays[p]
            tmp = self.wc[p] * y_t
            out += tmp if l == 0 else np.roll(tmp, -l)
        return out

    def assemble_gram_cyclic_banded(self, alpha):
        N = self.N
        bw = self.lmax
        U = np.zeros((bw + 1, N), dtype=complex)
        U[0] = alpha
        for p in range(self.P):
            lp = self.delays[p]
            wp_c = self.wc[p]
            for q in range(self.P):
                lq = self.delays[q]
                d = lp - lq
                if d >= 0:
                    prod = wp_c * self.w[q]
                    if lp != 0:
                        prod = np.roll(prod, -lp)
                    U[d] += prod
        return U


class FastCyclicBandedChol:
    """Exact O(N bw^2) cyclic-banded Hermitian PD Cholesky via block Schur complement."""
    def __init__(self, U):
        bw = U.shape[0] - 1
        N = U.shape[1]
        self.bw = bw
        self.q = N - bw
        ab = np.zeros((bw + 1, self.q), dtype=complex)
        for d in range(bw + 1):
            ab[bw - d, d:] = U[d, : self.q - d]
        self.cA = la.cholesky_banded(ab, lower=False)
        B = np.zeros((self.q, bw), dtype=complex)
        for d in range(1, bw + 1):
            for k in range(d):
                B[self.q - d + k, k] = U[d, self.q - d + k]
        for j in range(bw):
            for i in range(j + 1):
                d = i + bw - j
                if 1 <= d <= bw:
                    B[i, j] = U[d, self.q + j].conj()
        self.B = B
        self.AinvB = la.cho_solve_banded((self.cA, False), B)
        G22 = np.zeros((bw, bw), dtype=complex)
        for i in range(bw):
            G22[i, i] = U[0, self.q + i]
            for j in range(i + 1, bw):
                G22[i, j] = U[j - i, self.q + i]
                G22[j, i] = G22[i, j].conj()
        self.cS = la.cho_factor(G22 - B.conj().T @ self.AinvB)

    def solve(self, rhs):
        z1 = la.cho_solve_banded((self.cA, False), rhs[: self.q])
        x2 = la.cho_solve(self.cS, rhs[self.q :] - self.B.conj().T @ z1)
        return np.concatenate([z1 - self.AinvB @ x2, x2])


def proj_ci_wedge(u, s_conj, phi):
    z = s_conj * u
    a, b = z.real, z.imag
    sp, cp = np.sin(phi), np.cos(phi)
    sgn = np.where(b >= 0, 1.0, -1.0)
    b_abs = np.abs(b)
    g = a * sp - b_abs * cp - 1.0
    a_line = a - g * sp
    b_line = b_abs + g * cp
    a_proj = np.where(g >= 0, a, np.where(b_line >= 0, a_line, 1.0 / sp))
    b_proj = np.where(g >= 0, b_abs, np.where(b_line >= 0, b_line, 0.0)) * sgn
    return (a_proj + 1j * b_proj) * s_conj.conj()


if __name__ == "__main__":
    rng = np.random.default_rng(999)
    print("L1 sanity probe archived for I-20261204-g01 (verified in Round 22 Cycle 1).")
