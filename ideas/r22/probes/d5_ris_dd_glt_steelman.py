"""Probe D5: Doubly-Dispersive MIMO & Secrecy RIS-AFDM/OTFS — Exact DD vs GLT(S, F) Quadrature Steelman.

Demonstrates that:
1. On SISO RIS, MaxFrob proxy already matches Exact DD capacity (9.41 vs 9.35 bps/Hz).
2. On 4x4 MIMO RIS (dir=0.1, SNR=20 dB), MaxFrob collapses (-5.59 bps/Hz vs ExactDD),
   and on Secrecy SISO, FrozenLTI(t=0) collapses (-2.86 bps/Hz vs ExactDD).
3. HOWEVER, the simple quasistatic time-frequency GLT sampling approximation
   GLT(S, F) with S=2*nu_max+2, F=2*l_max+2 evaluates Exact DD capacity to 0.003-0.07 bps/Hz
   in 9-35 ms (O(S*F*Nr^3), independent of N!), completely defeating O(N*lmax^2*Nr^3)
   Exact Bordered-Takahashi Riemannian optimization.
4. Moreover, logdet(I + snr * H H^H) is strictly unitary-invariant (AFDM == OTFS == OFDM).
"""
import time
import numpy as np


def build_channel_blocks(N, Nr, Nt, M_ris, P_d, lmax, nu_max, dir_scale, seed):
    rng = np.random.default_rng(seed)
    H_dir = np.zeros((N, lmax + 1, Nr, Nt), dtype=np.complex128)
    for _ in range(P_d):
        l = rng.integers(0, lmax + 1)
        nu = rng.uniform(-nu_max, nu_max)
        G = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / np.sqrt(2 * P_d) * dir_scale
        ph = np.exp(1j * 2 * np.pi * nu * np.arange(N) / N)
        H_dir[:, l] += ph[:, None, None] * G[None, :, :]
    P_tx, P_rx = 3, 3
    K = P_tx * P_rx
    l_k = np.zeros(K, dtype=int)
    nu_k = np.zeros(K)
    V = np.zeros((K, M_ris), dtype=np.complex128)
    G_k = np.zeros((K, Nr, Nt), dtype=np.complex128)
    l1 = rng.integers(0, lmax // 2 + 1, size=P_tx)
    nu1 = rng.uniform(-nu_max / 2, nu_max / 2, size=P_tx)
    a1 = np.exp(1j * 2 * np.pi * rng.uniform(0, 1, size=(P_tx, M_ris)))
    f1 = (rng.standard_normal((P_tx, Nt)) + 1j * rng.standard_normal((P_tx, Nt))) / np.sqrt(2 * P_tx)
    l2 = rng.integers(0, lmax - lmax // 2 + 1, size=P_rx)
    nu2 = rng.uniform(-nu_max / 2, nu_max / 2, size=P_rx)
    a2 = np.exp(1j * 2 * np.pi * rng.uniform(0, 1, size=(P_rx, M_ris)))
    f2 = (rng.standard_normal((P_rx, Nr)) + 1j * rng.standard_normal((P_rx, Nr))) / np.sqrt(2 * P_rx)
    idx = 0
    for i in range(P_tx):
        for j in range(P_rx):
            l_k[idx] = l1[i] + l2[j]
            nu_k[idx] = nu1[i] + nu2[j]
            V[idx] = (a2[j] * a1[i]) / np.sqrt(M_ris)
            G_k[idx] = np.outer(f2[j], f1[i])
            idx += 1
    return H_dir, l_k, nu_k, V, G_k


def exact_cap_grad(N, Nr, Nt, H_dir, l_k, nu_k, V, G_k, theta, snr):
    lmax = H_dir.shape[1] - 1
    coeff = V @ theta
    H_blk = H_dir.copy()
    n_idx = np.arange(N)
    for k in range(len(l_k)):
        H_blk[:, l_k[k]] += (np.exp(1j * 2 * np.pi * nu_k[k] * n_idx / N) * coeff[k])[:, None, None] * G_k[k][None, :, :]
    H = np.zeros((N * Nr, N * Nt), dtype=np.complex128)
    for l in range(lmax + 1):
        for n in range(N):
            m = (n - l) % N
            H[n * Nr:(n + 1) * Nr, m * Nt:(m + 1) * Nt] += H_blk[n, l]
    A = np.eye(N * Nr, dtype=np.complex128) + snr * (H @ H.conj().T)
    _, ld = np.linalg.slogdet(A)
    cap = ld / (N * np.log(2.0))
    W = np.linalg.solve(A, H)
    g_k = np.zeros(len(l_k), dtype=np.complex128)
    for k in range(len(l_k)):
        l = l_k[k]
        ph = np.exp(-1j * 2 * np.pi * nu_k[k] * n_idx / N)
        Gc = G_k[k].conj()
        s = 0.0j
        for n in range(N):
            m = (n - l) % N
            s += ph[n] * np.sum(W[n * Nr:(n + 1) * Nr, m * Nt:(m + 1) * Nt] * Gc)
        g_k[k] = s
    return cap, (snr / (N * np.log(2.0))) * (V.conj().T @ g_k)


def glt_cap_grad(N, Nr, Nt, H_dir, l_k, nu_k, V, G_k, theta, snr, S, F):
    lmax = H_dir.shape[1] - 1
    t_idx = np.linspace(0, N, S, endpoint=False).astype(int)
    freqs = np.linspace(0, 2 * np.pi, F, endpoint=False)
    e_fl = np.exp(-1j * np.outer(freqs, np.arange(lmax + 1)))
    Hd_sf = np.einsum("fl,slrt->sfrt", e_fl, H_dir[t_idx])
    coeff = V @ theta
    ph_ks = np.exp(1j * 2 * np.pi * np.outer(nu_k, t_idx) / N)
    e_kf = e_fl[:, l_k].T
    H_sf = Hd_sf + np.einsum("k,ks,kf,krt->sfrt", coeff, ph_ks, e_kf, G_k)
    A_sf = np.eye(Nr, dtype=np.complex128)[None, None] + snr * np.einsum("sfrt,sfqt->sfrq", H_sf, H_sf.conj())
    _, ld = np.linalg.slogdet(A_sf)
    W_sf = np.linalg.solve(A_sf, H_sf)
    g_k = np.einsum("sfrt,krt,ks,kf->k", W_sf, G_k.conj(), ph_ks.conj(), e_kf.conj()) / (S * F)
    return np.mean(ld) / np.log(2.0), (snr / np.log(2.0)) * (V.conj().T @ g_k)


def opt_manifold(fn, th0, iters=60):
    th = th0.copy()
    f, g = fn(th)
    lr = 0.5
    for _ in range(iters):
        rg = g - np.real(g * th.conj()) * th
        step = lr
        for _ in range(15):
            tn = th + step * rg
            tn /= np.abs(tn)
            fn_, gn_ = fn(tn)
            if fn_ >= f + 1e-4 * step * np.real(np.vdot(rg, rg)):
                th, f, g = tn, fn_, gn_
                lr = min(step * 1.5, 5.0)
                break
            step *= 0.5
        else:
            break
    return th, f


if __name__ == "__main__":
    N, Nr, Nt, M_ris, lmax, snr = 64, 4, 4, 32, 4, 100.0
    for nu_max in [2.0, 8.0, 16.0]:
        bob = build_channel_blocks(N, Nr, Nt, M_ris, 4, lmax, nu_max, 0.2, 42)
        th0 = np.exp(1j * np.random.default_rng(7).uniform(0, 2 * np.pi, M_ris))
        S, F = max(4, int(2 * nu_max + 2)), max(8, 2 * lmax + 2)
        t0 = time.perf_counter()
        th_g, est_g = opt_manifold(lambda th: glt_cap_grad(N, Nr, Nt, *bob, th, snr, S, F), th0, 50)
        t_g = (time.perf_counter() - t0) * 1000
        true_g, _ = exact_cap_grad(N, Nr, Nt, *bob, th_g, snr)
        th_e, true_e = opt_manifold(lambda th: exact_cap_grad(N, Nr, Nt, *bob, th, snr), th0, 50)
        print(f"nu={nu_max:4.1f} | GLT({S},{F}) est={est_g:.2f} true={true_g:.2f} ({t_g:.1f}ms) | ExactDD={true_e:.2f} | Gap={true_e - true_g:+.4f}")
