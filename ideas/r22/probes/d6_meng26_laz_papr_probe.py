"""Probe D6: Meng'26 (arXiv:2604.22198v2) 2D-LAZ ISL + Hard Oversampled PAPR Steelman.

Shows that textbook Augmented Lagrangian + L-BFGS-B + FFT solves Meng'26 Table I
(RCS-only, LP=4, Gamma=5 dB, |A|=152) in 22.9 ms (N=128) and 34.8 ms (N=512),
achieving PAPR=5.02-5.10 dB and ISL_rel=-3.61/-5.19 dB. Combined with the fact
that |A_s(tau, mu)| = |A_y(tau, mu + 2*N*c1*tau)| is a sheared OFDM ambiguity
function, there is no non-textbook AFDM-specific algorithmic gap left.
"""
import time
import numpy as np
from scipy.optimize import minimize


def make_problem(N=128, R_frac=0.2, LP=4, tau_max=8, mu_max=4, seed=42):
    rng = np.random.default_rng(seed)
    c1 = 21.0 / (2.0 * N)
    n = np.arange(N)
    lam_c1 = np.exp(1j * 2 * np.pi * c1 * n**2)
    R_sz = int(round(R_frac * N))
    D_idx = np.arange(0, N - R_sz)
    R_idx = np.arange(N - R_sz, N)
    x_D = rng.choice([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], size=len(D_idx)) / np.sqrt(2.0)
    u_R0 = rng.choice([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], size=len(R_idx)) / np.sqrt(2.0)
    u0 = np.zeros(N, dtype=np.complex128)
    u0[D_idx] = x_D
    u0[R_idx] = u_R0
    mus = np.arange(-mu_max, mu_max + 1)
    E_mu = np.exp(-1j * 2 * np.pi * np.outer(mus, n) / N)
    return dict(N=N, lam_c1=lam_c1, D_idx=D_idx, R_idx=R_idx, u0=u0,
                E_R=float(N) - float(np.sum(np.abs(x_D) ** 2)),
                LP=LP, tau_max=tau_max, mus=mus, E_mu=E_mu)


def phi_fwd(u, p):
    return p["lam_c1"] * (np.fft.ifft(u) * np.sqrt(p["N"]))


def phi_adj(s, p):
    return np.fft.fft(p["lam_c1"].conj() * s) / np.sqrt(p["N"])


def os_fwd(s, LP):
    N = len(s)
    S = np.fft.fft(s)
    Sp = np.zeros(LP * N, dtype=np.complex128)
    Sp[:N // 2] = S[:N // 2]
    Sp[-N // 2:] = S[N // 2:]
    return np.fft.ifft(Sp) * LP


def os_adj(v, LP):
    N = len(v) // LP
    V = np.fft.fft(v)
    S = np.zeros(N, dtype=np.complex128)
    S[:N // 2] = V[:N // 2]
    S[N // 2:] = V[-N // 2:]
    return np.fft.ifft(S)


def isl_val_grad_s(s, p):
    N, tm, E_mu, mus = p["N"], p["tau_max"], p["E_mu"], p["mus"]
    val = 0.0
    gs = np.zeros(N, dtype=np.complex128)
    A0 = E_mu @ (np.abs(s) ** 2)
    A0[len(mus) // 2] = 0.0
    val += float(np.sum(np.abs(A0) ** 2))
    gs += 2.0 * np.real(E_mu.conj().T @ A0) * s
    for tau in range(1, tm + 1):
        s1, s2 = s[tau:], s[:N - tau]
        At = E_mu[:, tau:] @ (s1 * s2.conj())
        val += 2.0 * float(np.sum(np.abs(At) ** 2))
        h = E_mu[:, tau:].conj().T @ At
        gs[tau:] += 2.0 * h * s2
        gs[:N - tau] += 2.0 * h.conj() * s1
    return val, gs


def solve_al_lbfgs(p, Gamma_p, n_outer=6, maxiter=25):
    t0 = time.perf_counter()
    u = p["u0"].copy()
    R, E_R, LP = p["R_idx"], p["E_R"], p["LP"]
    lam = np.zeros(LP * p["N"])
    rho = 50.0
    evals = 0
    for _ in range(n_outer):
        def fg(xr):
            nonlocal evals
            evals += 1
            z = xr[:len(R)] + 1j * xr[len(R):]
            nz = np.linalg.norm(z)
            uR = z * (np.sqrt(E_R) / nz)
            uc = u.copy()
            uc[R] = uR
            s = phi_fwd(uc, p)
            vi, gi = isl_val_grad_s(s, p)
            sP = os_fwd(s, LP)
            viol = np.maximum(0.0, lam + rho * (np.abs(sP) ** 2 - Gamma_p))
            al = float(np.sum(viol**2 - lam**2)) / (2.0 * rho)
            gu = phi_adj(gi + os_adj(viol * sP, LP), p)
            gR = gu[R]
            gp = (np.sqrt(E_R) / nz) * (gR - (np.real(np.vdot(gR, uR)) / E_R) * uR)
            return vi + al, np.concatenate([2.0 * np.real(gp), 2.0 * np.imag(gp)])
        x0 = np.concatenate([np.real(u[R]), np.imag(u[R])])
        res = minimize(fg, x0, jac=True, method="L-BFGS-B", options={"maxiter": maxiter, "ftol": 1e-10})
        z = res.x[:len(R)] + 1j * res.x[len(R):]
        u[R] = z * (np.sqrt(E_R) / np.linalg.norm(z))
        sP = os_fwd(phi_fwd(u, p), LP)
        pw = np.abs(sP) ** 2
        lam = np.maximum(0.0, lam + rho * (pw - Gamma_p))
        if np.max(pw) > Gamma_p * 1.005:
            rho *= 3.0
    dt = (time.perf_counter() - t0) * 1000.0
    s = phi_fwd(u, p)
    vi, _ = isl_val_grad_s(s, p)
    papr = 10.0 * np.log10(np.max(np.abs(os_fwd(s, LP)) ** 2))
    return vi, papr, dt, evals


if __name__ == "__main__":
    Gamma_p = 10.0 ** (5.0 / 10.0)
    for N in [128, 512]:
        p = make_problem(N)
        v0, _ = isl_val_grad_s(phi_fwd(p["u0"], p), p)
        va, pa, ta, na = solve_al_lbfgs(p, Gamma_p)
        print(f"N={N}: ISL_rel={10*np.log10(va/v0):+.2f} dB, PAPR={pa:.3f} dB, time={ta:.2f} ms, evals={na}")
