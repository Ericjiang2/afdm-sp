import time
import numpy as np
from scipy.optimize import minimize


def solve_omega_1d(eb, Nt, K, PT):
    lo = max(0.0, -float(eb[0]))
    hi = max(lo + 1e-6, (Nt / PT) ** 2 + max(0.0, -float(eb[0])) + 1.0)
    while np.sum(1.0 / np.sqrt(hi + eb)) + (Nt - K) / np.sqrt(hi) > PT:
        hi *= 4.0
    a = lo + 1e-12 * max(1.0, hi)
    while np.sum(1.0 / np.sqrt(a + eb)) + (Nt - K) / np.sqrt(a) < PT:
        a = 0.5 * (lo + a)
    w = 0.5 * (a + hi)
    for _ in range(35):
        s = np.sqrt(w + eb)
        inv_s = 1.0 / s
        sw = np.sqrt(w)
        f = np.sum(inv_s) + (Nt - K) / sw - PT
        if abs(f) < 1e-13 * PT:
            return w
        if f > 0.0:
            a = w
        else:
            hi = w
        df = -0.5 * (np.sum(inv_s ** 3) + (Nt - K) / (w * sw))
        w_new = w - f / df
        w = w_new if (a < w_new < hi) else 0.5 * (a + hi)
    return w


def solve_bm_alm(H, PT, Gamma_db, sigma2=1.0, tol=1e-7):
    t0 = time.perf_counter()
    Nt, K = H.shape
    Gamma = 10.0 ** (Gamma_db / 10.0)
    rho = np.full(K, 1.0 + 1.0 / Gamma)
    _, H_tilde = np.linalg.qr(H, mode='reduced')
    H_inv_H = np.linalg.solve(H_tilde.conj().T, np.eye(K))
    G_inv = H_inv_H.conj().T @ H_inv_H

    B0 = np.sqrt(Gamma * sigma2) * np.eye(K, dtype=np.complex128)
    p0 = np.real(np.trace(G_inv @ (B0 @ B0.conj().T)))
    if p0 < 0.5 * PT * K / Nt:
        B0 *= np.sqrt((0.5 * PT * K / Nt) / p0)

    lam = np.zeros(K)
    pen = 10.0
    x = np.concatenate([B0.real.ravel(), B0.imag.ravel()])
    nfev_tot = 0
    for outer in range(10):
        def obj_grad(v):
            B = (v[:K * K] + 1j * v[K * K:]).reshape(K, K)
            X = H_inv_H @ B
            p_used = np.real(np.vdot(X, X))
            if p_used >= PT * (1.0 - 1e-9):
                return 1e12, np.zeros_like(v)
            try:
                B_inv = np.linalg.inv(B)
            except np.linalg.LinAlgError:
                return 1e12, np.zeros_like(v)
            M = B_inv @ H_tilde.conj().T
            crb_sub = np.real(np.vdot(M, M))
            crb_null = ((Nt - K) ** 2) / (PT - p_used)
            row_sq = np.sum(np.abs(B) ** 2, axis=1)
            diag_sq = np.abs(np.diag(B)) ** 2
            g = sigma2 + row_sq - rho * diag_sq
            y = np.maximum(lam + pen * g, 0.0)
            al = np.sum((y ** 2 - lam ** 2) / (2.0 * pen))
            val = crb_sub + crb_null + al

            grad_crb = -2.0 * (B_inv.conj().T @ (M @ M.conj().T))
            mult_p = ((Nt - K) / (PT - p_used)) ** 2
            grad_null = 2.0 * mult_p * (G_inv @ B)
            grad_al = 2.0 * (y[:, None] * B)
            grad_al[np.arange(K), np.arange(K)] -= 2.0 * (y * rho * np.diag(B))
            G_B = grad_crb + grad_null + grad_al
            return val, np.concatenate([G_B.real.ravel(), G_B.imag.ravel()])

        res = minimize(obj_grad, x, method='L-BFGS-B', jac=True,
                       options={'gtol': 1e-8, 'ftol': 1e-13, 'maxiter': 150})
        x = res.x
        nfev_tot += res.nfev
        B = (x[:K * K] + 1j * x[K * K:]).reshape(K, K)
        g = sigma2 + np.sum(np.abs(B) ** 2, axis=1) - rho * (np.abs(np.diag(B)) ** 2)
        lam = np.maximum(lam + pen * g, 0.0)
        viol = np.max(np.maximum(g, 0.0))
        if viol < tol and outer >= 1:
            break
        pen *= 5.0

    X = H_inv_H @ B
    p_used = np.real(np.vdot(X, X))
    M = np.linalg.inv(B) @ H_tilde.conj().T
    obj = np.real(np.vdot(M, M)) + ((Nt - K) ** 2) / (PT - p_used)
    t_ms = (time.perf_counter() - t0) * 1000
    return obj, viol, nfev_tot, t_ms


def solve_dual_lbfgs(H, PT, Gamma_db, sigma2=1.0):
    t0 = time.perf_counter()
    Nt, K = H.shape
    Gamma = 10.0 ** (Gamma_db / 10.0)
    rho = np.full(K, 1.0 + 1.0 / Gamma)
    _, H_tilde = np.linalg.qr(H, mode='reduced')

    lam = np.ones(K)
    for _ in range(60):
        A_ud = np.eye(K) + H_tilde @ np.diag(lam / sigma2) @ H_tilde.conj().T
        quad = np.real(np.sum(H_tilde.conj() * np.linalg.solve(A_ud, H_tilde), axis=0))
        lam_new = sigma2 / (rho * quad)
        if np.max(np.abs(lam_new - lam)) < 1e-10:
            lam = lam_new
            break
        lam = lam_new

    tril_i, tril_j = np.tril_indices(K, k=-1)
    n_off = len(tril_i)

    def unpack_L(theta):
        L = np.zeros((K, K), dtype=np.complex128)
        L[np.arange(K), np.arange(K)] = np.exp(theta[:K])
        L[tril_i, tril_j] = theta[K:K + n_off] + 1j * theta[K + n_off:]
        return L

    scale_mu = ((Nt / PT) ** 2) * (PT / max(lam.sum(), 1e-6)) * 0.2
    L0 = np.diag(1.0 / np.sqrt(rho * np.maximum(lam * scale_mu, 1e-6)))
    theta0 = np.concatenate([np.log(np.real(np.diag(L0))), np.zeros(2 * n_off)])

    def f_and_g(theta):
        L = unpack_L(theta)
        W = L @ L.conj().T
        W_diag = np.real(np.diag(W))
        mu = 1.0 / (rho * W_diag)
        L_inv = np.linalg.solve(L, np.eye(K))
        W_inv = L_inv.conj().T @ L_inv
        B_mat = H_tilde @ (np.diag(mu) - W_inv) @ H_tilde.conj().T
        B_mat = 0.5 * (B_mat + B_mat.conj().T)
        eb, vb = np.linalg.eigh(B_mat)
        omega = solve_omega_1d(eb, Nt, K, PT)
        sqrt_eM = np.sqrt(omega + eb)
        R_X = (vb * (1.0 / sqrt_eM)) @ vb.conj().T
        dual_val = 2.0 * np.sum(sqrt_eM) + 2.0 * (Nt - K) * np.sqrt(omega) - omega * PT + sigma2 * np.sum(mu)
        A = H_tilde.conj().T @ R_X @ H_tilde
        c_diag = -(np.real(np.diag(A)) + sigma2) / (rho * (W_diag ** 2))
        G_W = 0.5 * ((W_inv @ A @ W_inv + np.diag(c_diag)) + (W_inv @ A @ W_inv + np.diag(c_diag)).conj().T)
        G_L = -2.0 * (G_W @ L)
        grad = np.empty_like(theta)
        grad[:K] = np.real(np.diag(G_L)) * np.real(np.diag(L))
        grad[K:K + n_off] = np.real(G_L[tril_i, tril_j])
        grad[K + n_off:] = np.imag(G_L[tril_i, tril_j])
        return -dual_val, grad

    res = minimize(f_and_g, theta0, method='L-BFGS-B', jac=True,
                   options={'gtol': 1e-8, 'ftol': 1e-13, 'maxiter': 300})
    t_ms = (time.perf_counter() - t0) * 1000
    return -res.fun, res.nit, res.nfev, t_ms


if __name__ == '__main__':
    for Nt, K, PT in [(64, 8, 10.0), (64, 16, 10.0), (64, 24, 10.0), (64, 32, 10.0), (128, 32, 20.0)]:
        rng = np.random.default_rng(100 + K)
        H = (rng.standard_normal((Nt, K)) + 1j * rng.standard_normal((Nt, K))) / np.sqrt(2.0)
        o_b, v_b, nf_b, t_b = solve_bm_alm(H, PT, 10.0)
        d_val, it_d, nf_d, t_d = solve_dual_lbfgs(H, PT, 10.0)
        print(f"Nt={Nt:3d}, K={K:2d}, PT={PT:4.1f} | BM-ALM: obj={o_b:.5f}, viol={v_b:.1e}, nf={nf_b:3d}, t={t_b:6.2f}ms | Dual-LBFGS: dual={d_val:.5f}, nf={nf_d:3d}, t={t_d:6.2f}ms")
