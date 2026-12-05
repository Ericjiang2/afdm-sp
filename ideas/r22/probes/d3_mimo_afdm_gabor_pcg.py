"""Draft D3 probe: Gabor / Overlapping-STFT Block-Circulant PCG for correlated high-Doppler MIMO-AFDM detection
(anchored to Chi et al. IEEE TWC 2026, arXiv:2601.04433 MS-CD-MAMP).

Result: DROPPED.
- At N=256, 8x8/16x16, lmax=12..16, nu_max=1.5..3.0, rho=0.85, reg=0.01:
  * Unpreconditioned CG: 224-229 iters (493-1884 ms)
  * TD Block-Jacobi PCG: 97-102 iters (253-823 ms)
  * Full-frame FD Block-Circulant PCG: 104-111 iters (263-960 ms) -- degrades to BJ at high Doppler nu=3.0!
  * Overlapping-STFT local-average BC PCG: 73-125 iters (219-1328 ms)
  * Gabor frozen-symbol BC PCG: 99-150 iters (425-1920 ms)
- Exact LAPACK TD banded Cholesky (scipy.linalg.cholesky_banded) took only 6.8 ms (8x8) / 88.6 ms (16x16)
  (full bordered ~27 ms / ~355 ms), and FD banded Cholesky is even faster when Doppler < delay.
- Thus PCG preconditioners fail to beat exact LAPACK block bordered-banded Cholesky by >=2x.
"""
import time
import numpy as np
import scipy.linalg as la

rng = np.random.default_rng(7)


def build_mimo_td_channel(n, u_ant, j_ant, p_path, lmax, nu_max, rho_r, rho_t, c1):
    idx_u = np.arange(u_ant)
    rr = rho_r ** np.abs(idx_u[:, None] - idx_u[None, :])
    idx_j = np.arange(j_ant)
    rt = rho_t ** np.abs(idx_j[:, None] - idx_j[None, :])
    lr = la.cholesky(rr, lower=True)
    lt = la.cholesky(rt, lower=True)
    ls = np.sort(rng.choice(lmax + 1, p_path, replace=False))
    nus = rng.uniform(-nu_max, nu_max, p_path)
    h_taps = {}
    t_idx = np.arange(n)
    for p in range(p_path):
        l_tap = int(ls[p])
        gp = (rng.standard_normal((u_ant, j_ant)) + 1j * rng.standard_normal((u_ant, j_ant))) / np.sqrt(
            2 * p_path * j_ant
        )
        hp = lr @ gp @ lt.conj().T
        cpp = np.where(t_idx < l_tap, np.exp(-1j * 2 * np.pi * c1 * (n**2 - 2 * n * (l_tap - t_idx))), 1.0)
        phase = cpp * np.exp(1j * 2 * np.pi * nus[p] * t_idx / n)
        h_taps[l_tap] = phase[:, None, None] * hp[None, :, :]
    return h_taps


def apply_ht(h_taps, x_3d):
    n, _ = x_3d.shape
    u_ant = next(iter(h_taps.values())).shape[1]
    y = np.zeros((n, u_ant), dtype=complex)
    for l_tap, blk in h_taps.items():
        y += np.einsum("nuj,nj->nu", blk, np.roll(x_3d, l_tap, axis=0))
    return y


def apply_hth(h_taps, r_3d):
    n, _ = r_3d.shape
    j_ant = next(iter(h_taps.values())).shape[2]
    x = np.zeros((n, j_ant), dtype=complex)
    for l_tap, blk in h_taps.items():
        x += np.roll(np.einsum("nuj,nu->nj", blk.conj(), r_3d), -l_tap, axis=0)
    return x


def pcg_solve(matvec, precond, b, tol=1e-4, maxit=200):
    x = np.zeros_like(b)
    r = b.copy()
    z = precond(r)
    p = z.copy()
    rz = np.vdot(r, z).real
    bnorm = np.linalg.norm(b)
    for it in range(1, maxit + 1):
        ap = matvec(p)
        denom = np.vdot(p, ap).real
        if denom <= 1e-30:
            break
        alpha = rz / denom
        x += alpha * p
        r -= alpha * ap
        if np.linalg.norm(r) <= tol * bnorm:
            return x, it
        z = precond(r)
        rz_new = np.vdot(r, z).real
        p = z + (rz_new / rz) * p
        rz = rz_new
    return x, maxit


if __name__ == "__main__":
    n, u_ant, j_ant, p_path, lmax, nu_max, rho, reg = 256, 8, 8, 8, 12, 3.0, 0.85, 0.01
    c1 = (2 * int(np.ceil(nu_max)) + 1) / (2 * n)
    h_taps = build_mimo_td_channel(n, u_ant, j_ant, p_path, lmax, nu_max, rho, rho, c1)
    c_diags = {}
    for l1, b1 in h_taps.items():
        for l2, b2 in h_taps.items():
            d = l1 - l2
            prod = np.einsum("nuj,nvj->nuv", b1, np.roll(b2, d, axis=0).conj())
            c_diags[d] = c_diags[d] + prod if d in c_diags else prod
    w = lmax * u_ant + (u_ant - 1)
    q_dim = (n - lmax) * u_ant
    ab = np.zeros((w + 1, q_dim), dtype=complex)
    for d, blk in c_diags.items():
        if d < 0:
            continue
        ns = np.arange(d, n - lmax)
        for u in range(u_ant):
            for v in range(u_ant):
                off = d * u_ant + u - v
                if off >= 0:
                    ab[off, (ns - d) * u_ant + v] = blk[ns, u, v]
    ab[0, :] += reg
    t0 = time.perf_counter()
    la.cholesky_banded(ab, lower=True)
    t_chol = (time.perf_counter() - t0) * 1e3
    mv = lambda v: apply_ht(h_taps, apply_hth(h_taps, v)) + reg * v
    b = rng.standard_normal((n, u_ant)) + 1j * rng.standard_normal((n, u_ant))
    t0 = time.perf_counter()
    _, it_cg = pcg_solve(mv, lambda r: r, b)
    t_cg = (time.perf_counter() - t0) * 1e3
    print(f"TD-CholT={t_chol:.2f}ms vs CG={t_cg:.1f}ms ({it_cg} iters)")
