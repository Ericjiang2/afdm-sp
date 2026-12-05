#!/usr/bin/env python3
"""Diagnostic probe for Candidate 2A: Zlatanov-Salakhov-Gao'26 (arXiv:2611.19921v1).
Wideband Hybrid Beamforming via Programmable Unitary Mixer-TTD RF Networks.
Measures:
  1. Exact reproduction of Fig. 1(a) (FD, Proposed Alg. 1 at U=8/16, K=16, M=2,4,8).
  2. Expressivity ceiling (narrowband K=1 & unconstrained-per-tone phases at depth M).
  3. Optimization gap: Pub Alg.1 vs Random-Delay L-BFGS-B steelman vs Global-FFT Layer-MM
     (plus Bandwidth-Continuation Homotopy).
  4. Single-core wall-clock times for both Performance and Classical Compute assessment.
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.optimize import minimize

C_LIGHT = 2.99792458e8


def gen_channel(rng, N=512, U=16, K=16, fc=100e9, B=10e9):
    lam_c = C_LIGHT / fc
    d_ant = 0.5 * lam_c
    x_ant = (np.arange(N) - 0.5 * (N - 1)) * d_ant  # (N,)
    df = B / K
    xi = (np.arange(1, K + 1) - 0.5 * (K + 1)) * df  # (K,)
    fk = fc + xi  # (K,)
    lam_k = C_LIGHT / fk  # (K,)
    omega_k = 2.0 * np.pi * xi  # (K,)

    H = np.zeros((K, N, U), dtype=np.complex128)
    nlos_amp = 10.0 ** (-15.0 / 20.0)
    for u in range(U):
        # 1 LoS + 4 NLoS paths
        for p in range(5):
            r_p = rng.uniform(5.0, 50.0)
            th_p = rng.uniform(-np.pi / 3.0, np.pi / 3.0)
            # Distance from each antenna (x_ant, 0) to (r_p sin th, r_p cos th)
            dist = np.sqrt(r_p * r_p + x_ant * x_ant - 2.0 * r_p * x_ant * np.sin(th_p))  # (N,)
            rand_ph = 0.0 if p == 0 else rng.uniform(0.0, 2.0 * np.pi)
            gain = 1.0 if p == 0 else nlos_amp
            # Friis attenuation: lam_k / (4*pi*dist) * exp(-j 2*pi*f_k*dist/c + j rand_ph)
            amp = gain * (lam_k[:, None] / (4.0 * np.pi * dist[None, :]))
            phase = -2.0 * np.pi * fk[:, None] * (dist[None, :] / C_LIGHT) + rand_ph
            H[:, :, u] += amp * np.exp(1j * phase)
    return H, omega_k, fk


def sum_rate(H, F_eff, sigma2):
    # H: (K, N, U), F_eff: (K, N, U)
    # G[k] = H[k]^H F_eff[k]: (K, U, U)
    G = np.einsum("knu,knj->kuj", H.conj(), F_eff)
    abs2 = (G.real * G.real + G.imag * G.imag)
    sig = np.diagonal(abs2, axis1=1, axis2=2)  # (K, U)
    tot = abs2.sum(axis=2)  # (K, U)
    inter = tot - sig
    sinr = sig / (inter + sigma2)
    return float(np.mean(np.sum(np.log2(1.0 + sinr), axis=1)))


def wmmse_digital(H_eff, P_T, sigma2, F_init=None, n_iter=30):
    """Fixed-analog WMMSE on effective channels H_eff: (K, r, U)."""
    K, r, U = H_eff.shape
    # Initialize with best of MRT and RZF
    def _norm_power(F):
        p = float(np.mean(np.sum(F.real * F.real + F.imag * F.imag, axis=(1, 2))))
        if p > 1e-30:
            F = F * np.sqrt(P_T / p)
        return F

    def _rate(F):
        G = np.einsum("kru,krj->kuj", H_eff.conj(), F)
        abs2 = G.real * G.real + G.imag * G.imag
        sig = np.diagonal(abs2, axis1=1, axis2=2)
        sinr = sig / (abs2.sum(axis=2) - sig + sigma2)
        return float(np.mean(np.sum(np.log2(1.0 + sinr), axis=1)))

    if F_init is None:
        F_mrt = _norm_power(H_eff.copy())
        # RZF: H (H^H H + (U sigma2 / P_T) I)^{-1}
        reg = (U * sigma2 / P_T) * np.eye(U, dtype=np.complex128)
        F_rzf = np.empty_like(H_eff)
        for k in range(K):
            Hk = H_eff[k]
            Gram = Hk.conj().T @ Hk + reg
            F_rzf[k] = Hk @ np.linalg.solve(Gram, np.eye(U, dtype=np.complex128))
        F_rzf = _norm_power(F_rzf)
        F = F_rzf if _rate(F_rzf) >= _rate(F_mrt) else F_mrt
    else:
        F = F_init.copy()

    best_F = F.copy()
    best_R = _rate(F)

    eye_r = np.eye(r, dtype=np.complex128)
    for _ in range(n_iter):
        G = np.einsum("kru,krj->kuj", H_eff.conj(), F)
        abs2 = G.real * G.real + G.imag * G.imag
        eta = sigma2 + abs2.sum(axis=2)  # (K, U)
        gss = np.diagonal(G, axis1=1, axis2=2)  # (K, U)
        u_rx = gss / eta
        e_mse = np.maximum(1.0 - (gss.real**2 + gss.imag**2) / eta, 1e-15)
        alpha = 1.0 / e_mse
        w_a = alpha * (u_rx.real**2 + u_rx.imag**2)  # (K, U)

        # Solve via eigendecomposition of A[k] (or Woodbury when r > U!)
        if r <= 64:
            eigvals = np.empty((K, r), dtype=np.float64)
            UtB = np.empty((K, r, U), dtype=np.complex128)
            U_mats = np.empty((K, r, r), dtype=np.complex128)
            for k in range(K):
                Hk = H_eff[k]
                Ak = (Hk * w_a[k][None, :]) @ Hk.conj().T
                Bk = Hk * (alpha[k] * u_rx[k])[None, :]
                ev, Q = np.linalg.eigh(Ak)
                ev = np.maximum(ev, 0.0)
                eigvals[k] = ev
                U_mats[k] = Q
                UtB[k] = Q.conj().T @ Bk
            num = np.sum(UtB.real**2 + UtB.imag**2, axis=2)  # (K, r)

            def pow_of(lam):
                return float(np.mean(np.sum(num / ((eigvals + lam) ** 2), axis=1)))

            if pow_of(1e-30) <= P_T:
                lam = 0.0
            else:
                lo, hi = 0.0, 1.0
                while pow_of(hi) > P_T:
                    hi *= 10.0
                for _b in range(45):
                    mid = 0.5 * (lo + hi)
                    if pow_of(mid) > P_T:
                        lo = mid
                    else:
                        hi = mid
                lam = hi
            for k in range(K):
                denom = eigvals[k] + lam
                denom = np.where(denom > 1e-30, denom, np.inf)
                F[k] = U_mats[k] @ (UtB[k] / denom[:, None])
        else:
            # r = N = 512 >> U: use exact U x U Woodbury / thin SVD of H_eff[k]!
            # Let Hk = Qk Rk (N x U), then Ak = Qk (Rk diag(w_a) Rk^H) Qk^H, Bk = Qk (Rk diag(alpha u))
            eigvals = np.empty((K, U), dtype=np.float64)
            UtB = np.empty((K, U, U), dtype=np.complex128)
            Q_full = np.empty((K, r, U), dtype=np.complex128)
            for k in range(K):
                Hk = H_eff[k]
                Qk, Rk = np.linalg.qr(Hk, mode="reduced")
                Ak_s = (Rk * w_a[k][None, :]) @ Rk.conj().T
                Bk_s = Rk * (alpha[k] * u_rx[k])[None, :]
                ev, V = np.linalg.eigh(Ak_s)
                ev = np.maximum(ev, 0.0)
                eigvals[k] = ev
                Q_full[k] = Qk @ V
                UtB[k] = V.conj().T @ Bk_s
            num = np.sum(UtB.real**2 + UtB.imag**2, axis=2)  # (K, U)

            def pow_of(lam):
                return float(np.mean(np.sum(num / ((eigvals + lam) ** 2), axis=1)))

            if pow_of(1e-30) <= P_T:
                lam = 0.0
            else:
                lo, hi = 0.0, 1.0
                while pow_of(hi) > P_T:
                    hi *= 10.0
                for _b in range(45):
                    mid = 0.5 * (lo + hi)
                    if pow_of(mid) > P_T:
                        lo = mid
                    else:
                        hi = mid
                lam = hi
            for k in range(K):
                denom = eigvals[k] + lam
                denom = np.where(denom > 1e-30, denom, np.inf)
                F[k] = Q_full[k] @ (UtB[k] / denom[:, None])

        R_cur = _rate(F)
        if R_cur >= best_R:
            best_R = R_cur
            best_F = F.copy()
    return best_F, best_R


def dft_apply(X):
    """Apply unitary DFT W along axis=1 of (K, N, ...)."""
    return np.fft.fft(X, axis=1, norm="ortho")


def idft_apply(X):
    """Apply W^H along axis=1 of (K, N, ...)."""
    return np.fft.ifft(X, axis=1, norm="ortho")


def forward_network(Phi, Tau, omega_k, r, return_states=False):
    """Phi, Tau: (M, N). Returns F_RF: (K, N, r)."""
    M, N = Phi.shape
    K = omega_k.shape[0]
    # W E_r: first r columns of unitary DFT matrix (N, r)
    n_idx = np.arange(N)[:, None]
    j_idx = np.arange(r)[None, :]
    WEr = np.exp(-2j * np.pi * (n_idx * j_idx) / N) / np.sqrt(N)  # (N, r)
    cur = np.broadcast_to(WEr[None, :, :], (K, N, r)).copy()

    # D[m]: (K, N) = exp(j Phi[m] - j omega_k[:,None] * Tau[m][None,:])
    Ds = np.exp(1j * (Phi[:, None, :] - omega_k[None, :, None] * Tau[:, None, :]))  # (M, K, N)
    if return_states:
        R_states = [None] * M  # input to D_m
        for m in range(M):
            R_states[m] = cur
            cur = dft_apply(Ds[m][:, :, None] * cur)
        return cur, R_states, Ds
    else:
        for m in range(M):
            cur = dft_apply(Ds[m][:, :, None] * cur)
        return cur


def grad_from_Gamma(Gamma, R_states, Ds, omega_k):
    """Backprop Gamma: (K, N, r) through W D_M ... W D_1 W E_r.
    Returns d_phi, d_tau: (M, N) and C_diag: (M, K, N)."""
    M, K, N = Ds.shape
    d_phi = np.empty((M, N), dtype=np.float64)
    d_tau = np.empty((M, N), dtype=np.float64)
    C_diag = np.empty((M, K, N), dtype=np.complex128)
    # Backprop: L_m^H Gamma starts with W^H Gamma for m = M-1
    G = idft_apply(Gamma)
    for m in range(M - 1, -1, -1):
        # C_diag[m, k, n] = sum_j G[k, n, j] * conj(R_states[m][k, n, j])
        cd = np.einsum("knr,knr->kn", G, R_states[m].conj())
        C_diag[m] = cd
        q = (Ds[m].conj() * cd).imag  # (K, N)
        d_phi[m] = q.sum(axis=0)
        d_tau[m] = -(omega_k[:, None] * q).sum(axis=0)
        if m > 0:
            G = idft_apply(Ds[m].conj()[:, :, None] * G)
    return d_phi, d_tau, C_diag


def rate_and_gamma(H, F_RF, F_BB, sigma2):
    K = H.shape[0]
    F_eff = np.einsum("knr,kru->knu", F_RF, F_BB)
    G = np.einsum("knu,knj->kuj", H.conj(), F_eff)
    abs2 = G.real * G.real + G.imag * G.imag
    sig = np.diagonal(abs2, axis1=1, axis2=2)
    eta = sigma2 + abs2.sum(axis=2)
    iota = eta - sig
    R = float(np.mean(np.sum(np.log2(eta / iota), axis=1)))
    # Z[k, s, j] = G[k, s, j] * (1/eta[k,s] - 1_{j!=s}/iota[k,s])
    Z = G * (1.0 / eta[:, :, None] - 1.0 / iota[:, :, None])
    idx = np.arange(H.shape[2])
    Z[:, idx, idx] = G[:, idx, idx] / eta
    # Gamma = (2 / (K ln 2)) H[k] Z[k] F_BB[k]^H
    HZ = np.einsum("knu,kuj->knj", H, Z)
    Gamma = (2.0 / (K * np.log(2.0))) * np.einsum("knj,krj->knr", HZ, F_BB.conj())
    return R, Gamma


def run_zlatanov_alg1(H, F_FD, omega_k, P_T, sigma2, M, r, B, tau_max, rng,
                      n_init_ph=80, n_init_joint=120, n_outer=120, n_starts=2):
    """Exact implementation of Zlatanov'26 Algorithm 1."""
    t0 = time.perf_counter()
    K, N, U = H.shape
    E_FD = float(np.mean(np.sum(F_FD.real**2 + F_FD.imag**2, axis=(1, 2))))
    psi_max = np.pi * B * tau_max
    best_R = -1.0
    best_sol = None

    for st in range(n_starts):
        Phi = rng.uniform(0.0, 2.0 * np.pi, size=(M, N))
        Psi = np.full((M, N), 0.5 * psi_max, dtype=np.float64)

        # Stage 1: J_init phase-only, then joint (Adam alpha=1)
        b1, b2, eps = 0.9, 0.999, 1e-8
        mu_phi, mu_psi = 0.08, 0.08
        G_max = 10.0

        best_J = -1.0
        best_PP = (Phi.copy(), Psi.copy())
        for stage, n_it, do_tau in [(0, n_init_ph, False), (1, n_init_joint, True)]:
            m_p = np.zeros_like(Phi); v_p = np.zeros_like(Phi)
            m_t = np.zeros_like(Psi); v_t = np.zeros_like(Psi)
            for it in range(1, n_it + 1):
                Tau = Psi / (np.pi * B)
                F_RF, R_st, Ds = forward_network(Phi, Tau, omega_k, r, return_states=True)
                A = np.einsum("knr,knu->kru", F_RF.conj(), F_FD)
                J = float(np.mean(np.sum(A.real**2 + A.imag**2, axis=(1, 2)))) / E_FD
                if J > best_J:
                    best_J = J
                    best_PP = (Phi.copy(), Psi.copy())
                Gamma = (2.0 / (K * E_FD)) * np.einsum("knu,kru->knr", F_FD, A.conj())
                dp, dt, _ = grad_from_Gamma(Gamma, R_st, Ds, omega_k)
                dpsi = dt / (np.pi * B)
                gnorm = np.sqrt(np.sum(dp**2) + (np.sum(dpsi**2) if do_tau else 0.0))
                scale = 1.0 / max(1.0, gnorm / G_max)
                gp = dp * scale
                m_p = b1 * m_p + (1 - b1) * gp
                v_p = b2 * v_p + (1 - b2) * (gp * gp)
                pp = (m_p / (1 - b1**it)) / (np.sqrt(v_p / (1 - b2**it)) + eps)
                Phi = (Phi + mu_phi * pp) % (2.0 * np.pi)
                if do_tau:
                    gt = dpsi * scale
                    m_t = b1 * m_t + (1 - b1) * gt
                    v_t = b2 * v_t + (1 - b2) * (gt * gt)
                    pt = (m_t / (1 - b1**it)) / (np.sqrt(v_t / (1 - b2**it)) + eps)
                    Psi = np.clip(Psi + mu_psi * pt, 0.0, psi_max)
        Phi, Psi = best_PP
        F_RF = forward_network(Phi, Psi / (np.pi * B), omega_k, r)
        H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, n_iter=25)

        # Stage 2: Alternating Adam+Armijo & WMMSE
        L_chk = 20
        m_p = np.zeros_like(Phi); v_p = np.zeros_like(Phi)
        m_t = np.zeros_like(Psi); v_t = np.zeros_like(Psi)
        t_cnt = 0
        R_hist = [R_cur]
        for i in range(1, n_outer + 1):
            if (i - 1) % L_chk == 0:
                m_p.fill(0.0); v_p.fill(0.0); m_t.fill(0.0); v_t.fill(0.0); t_cnt = 0
            t_cnt += 1
            F_RF, R_st, Ds = forward_network(Phi, Psi / (np.pi * B), omega_k, r, return_states=True)
            R0, Gamma = rate_and_gamma(H, F_RF, F_BB, sigma2)
            dp, dt, _ = grad_from_Gamma(Gamma, R_st, Ds, omega_k)
            dpsi = dt / (np.pi * B)
            gnorm = np.sqrt(np.sum(dp**2) + np.sum(dpsi**2))
            scale = 1.0 / max(1.0, gnorm / G_max)
            gp, gt = dp * scale, dpsi * scale
            m_p = b1 * m_p + (1 - b1) * gp; v_p = b2 * v_p + (1 - b2) * (gp * gp)
            m_t = b1 * m_t + (1 - b1) * gt; v_t = b2 * v_t + (1 - b2) * (gt * gt)
            vh_p = v_p / (1 - b2**t_cnt); vh_t = v_t / (1 - b2**t_cnt)
            dirs = [
                ((m_p / (1 - b1**t_cnt)) / (np.sqrt(vh_p) + eps),
                 (m_t / (1 - b1**t_cnt)) / (np.sqrt(vh_t) + eps)),
                (gp / (np.sqrt(vh_p) + eps), gt / (np.sqrt(vh_t) + eps)),
            ]
            accepted = False
            for pp, pt in dirs:
                alpha = 1.0
                for _tr in range(8):
                    Phi_new = (Phi + alpha * mu_phi * pp) % (2.0 * np.pi)
                    Psi_new = np.clip(Psi + alpha * mu_psi * pt, 0.0, psi_max)
                    dP = alpha * mu_phi * pp
                    dS = Psi_new - Psi
                    rho = float(np.sum(gp * dP) + np.sum(gt * dS))
                    if rho > 0.0:
                        F_RF_n = forward_network(Phi_new, Psi_new / (np.pi * B), omega_k, r)
                        R_new = sum_rate(H, np.einsum("knr,kru->knu", F_RF_n, F_BB), sigma2)
                        if R_new >= R0 + 1e-4 * rho:
                            Phi, Psi = Phi_new, Psi_new
                            F_RF = F_RF_n
                            accepted = True
                            break
                    alpha *= 0.5
                if accepted:
                    break
            H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
            F_BB_n, R_n = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=3)
            if R_n >= R_cur:
                F_BB, R_cur = F_BB_n, R_n
            R_hist.append(R_cur)
            if i >= 40 and i % L_chk == 0:
                R_prev = R_hist[i - L_chk]
                if (R_cur - R_prev) / max(R_prev, 1e-6) <= 1e-4:
                    break
        H_eff = np.einsum("knr,knu->kru", forward_network(Phi, Psi / (np.pi * B), omega_k, r).conj(), H)
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=20)
        if R_cur > best_R:
            best_R = R_cur
            best_sol = (Phi.copy(), Psi / (np.pi * B), F_BB.copy())
    return best_R, time.perf_counter() - t0, best_sol


def global_delay_fft_maximize(C_k_n, omega_k, tau_max, n_fft=512):
    """Globally maximize_{phi in [0,2pi), tau in [0, tau_max]} Re(e^{-j phi} sum_k C[k,n] e^{j omega_k tau}).
    C_k_n: (K, N) complex. Assumes uniformly spaced omega_k = 2*pi*(k - (K+1)/2)*df!
    Uses 1D zero-padded FFT + 3 Newton polish steps on [0, tau_max]."""
    K, N = C_k_n.shape
    df = (omega_k[1] - omega_k[0]) / (2.0 * np.pi) if K > 1 else 1.0
    # sum_{m=0}^{K-1} C[m,n] exp(j 2*pi*m*df*tau) * exp(j omega_0 tau)
    # Magnitude is independent of exp(j omega_0 tau)!
    # Evaluate on grid tau_g = g / (n_fft * df) for g = 0..n_fft-1; covers period T_alias = 1/df.
    # Note: if tau_max > 1/df, the function |sum_m C[m] e^{j 2*pi*m*df*tau}| is PERIODIC with period 1/df!
    # Wait: let's handle both tau_max <= 1/df and tau_max > 1/df cleanly!
    # Actually |sum_k C[k] e^{j omega_k tau}| has exact period T_per = 1/df!
    T_per = 1.0 / df
    # FFT with +j sign is n_fft * ifft along axis=0
    spec = np.fft.ifft(C_k_n, n=n_fft, axis=0) * n_fft  # (n_fft, N), evaluated at tau_g = g * T_per / n_fft
    mag2 = spec.real * spec.real + spec.imag * spec.imag
    # Mask to [0, min(tau_max, T_per)]
    if tau_max < T_per:
        max_idx = min(n_fft, int(np.floor(tau_max / T_per * n_fft)) + 1)
        idx_best = np.argmax(mag2[:max_idx, :], axis=0)
    else:
        idx_best = np.argmax(mag2, axis=0)
    tau = idx_best * (T_per / n_fft)
    tau = np.clip(tau, 0.0, tau_max)

    # 3 Newton / guarded polish steps on f(tau) = |S(tau)|^2
    # S(tau) = sum_k C[k,n] exp(j omega_k tau)
    # S'(tau) = sum_k (j omega_k) C[k,n] exp(j omega_k tau)
    # S''(tau) = sum_k (-omega_k^2) C[k,n] exp(j omega_k tau)
    # f'(tau) = 2 Re(S^* S'), f''(tau) = 2(|S'|^2 + Re(S^* S''))
    w = omega_k[:, None]
    w2 = w * w
    for _ in range(3):
        E = np.exp(1j * (w * tau[None, :]))
        CE = C_k_n * E
        S = CE.sum(axis=0)
        Sp = 1j * (w * CE).sum(axis=0)
        Spp = -(w2 * CE).sum(axis=0)
        fp = 2.0 * (S.real * Sp.real + S.imag * Sp.imag)
        fpp = 2.0 * ((Sp.real**2 + Sp.imag**2) + (S.real * Spp.real + S.imag * Spp.imag))
        step = np.where(fpp < -1e-18, -fp / fpp, 0.0)
        step = np.clip(step, -0.5 * T_per / n_fft, 0.5 * T_per / n_fft)
        tau_try = np.clip(tau + step, 0.0, tau_max)
        S_try = (C_k_n * np.exp(1j * (w * tau_try[None, :]))).sum(axis=0)
        better = (S_try.real**2 + S_try.imag**2) > (S.real**2 + S.imag**2)
        tau = np.where(better, tau_try, tau)
    S_fin = (C_k_n * np.exp(1j * (w * tau[None, :]))).sum(axis=0)
    phi = np.angle(S_fin) % (2.0 * np.pi)
    return phi, tau


def run_global_fft_layer_mm(H, F_FD, omega_k, P_T, sigma2, M, r, tau_max, rng,
                            n_init_sweeps=25, n_outer=25, n_starts=2):
    """Global 1D-FFT Layer-MM exploiting exact subcarrier-wise unitarity of mixer-TTD network.
    Both J_init and WMMSE majorizer linearize exactly in D_m[k] because L_m^H L_m = I and R_m^H R_m = I_r!
    """
    t0 = time.perf_counter()
    K, N, U = H.shape
    E_FD = float(np.mean(np.sum(F_FD.real**2 + F_FD.imag**2, axis=(1, 2))))
    best_R = -1.0
    best_sol = None

    # Precompute W E_r
    n_idx = np.arange(N)[:, None]
    j_idx = np.arange(r)[None, :]
    WEr = np.exp(-2j * np.pi * (n_idx * j_idx) / N) / np.sqrt(N)
    WEr_K = np.broadcast_to(WEr[None, :, :], (K, N, r)).copy()

    # Precompute largest singular values / norms of H[k] for WMMSE MM
    for st in range(n_starts):
        Phi = rng.uniform(0.0, 2.0 * np.pi, size=(M, N))
        Tau = rng.uniform(0.0, tau_max, size=(M, N))

        # Stage 1: Exact Layer-MM on J_init (convex in F_RF => linear minorizer exact!)
        # For layer m: maximize Re tr(Gamma_init^H L_m D_m R_m) globally over (phi_m, tau_m)!
        for sw in range(n_init_sweeps):
            # Forward pass caching R_states
            Ds = np.exp(1j * (Phi[:, None, :] - omega_k[None, :, None] * Tau[:, None, :]))
            R_st = [None] * M
            cur = WEr_K.copy()
            for m in range(M):
                R_st[m] = cur
                cur = dft_apply(Ds[m][:, :, None] * cur)
            F_RF = cur
            # Compute target Z_init = F_FD (F_FD^H F_RF)  (K, N, r)
            A = np.einsum("knr,knu->kru", F_RF.conj(), F_FD)
            G = idft_apply(np.einsum("knu,kru->knr", F_FD, A.conj()))
            # Backward sweep updating layer m = M-1 .. 0 with IMMEDIATE D_m update (Gauss-Seidel!)
            for m in range(M - 1, -1, -1):
                cd = np.einsum("knr,knr->kn", G, R_st[m].conj())
                phi_m, tau_m = global_delay_fft_maximize(cd, omega_k, tau_max, n_fft=512)
                Phi[m] = phi_m
                Tau[m] = tau_m
                Ds[m] = np.exp(1j * (phi_m[None, :] - omega_k[:, None] * tau_m[None, :]))
                if m > 0:
                    G = idft_apply(Ds[m].conj()[:, :, None] * G)
            # Re-evaluate F_RF and do a forward sweep too? Optional; backward Gauss-Seidel already updates all M layers!

        F_RF = forward_network(Phi, Tau, omega_k, r)
        H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, n_iter=25)

        # Stage 2: Exact WMMSE + Global-FFT Layer-MM!
        # Given fixed (u, alpha, F_BB), minimize sum_k tr(F_RF^H Q_k F_RF C_k - 2 Re(V_k^H F_RF))
        # where Q_k = H_k diag(alpha |u|^2) H_k^H, C_k = F_BB[k] F_BB[k]^H, V_k = H_k diag(alpha u) F_BB[k]^H
        # Majorize Q_k <= lam_k I_N and C_k <= mu_k I_r (WAIT: Q_k is Hermitian PSD of rank U <= 16,
        # so lam_k = lam_max(Q_k) is trivial via U x U Gram!
        # Better: tr(F_RF^H Q_k F_RF C_k) <= tr(F_RF^H (lam_k I_N) F_RF C_k) + 2 Re tr((Q_k - lam_k I_N) F_RF_old C_k F_RF^H) + const
        # Since F_RF^H (lam_k I_N) F_RF = lam_k I_r = CONST (exact semi-unitarity!!), the quadratic term VANISHES COMPLETELY!
        # So the exact MM target matrix is:
        #   M_k = V_k - (Q_k - lam_k I_N) F_RF_old C_k = (V_k - Q_k F_RF_old C_k) + lam_k F_RF_old C_k!
        # Note: (V_k - Q_k F_RF_old C_k) is the exact negative Euclidean gradient of WMMSE w.r.t. F_RF!
        # Wait: even better, we can maximize sum_k Re tr(M_k^H F_RF[k]) over each layer m globally via FFT!
        for it in range(n_outer):
            # Compute WMMSE weights u, alpha at current (F_RF, F_BB)
            F_eff = np.einsum("knr,kru->knu", F_RF, F_BB)
            G_ch = np.einsum("knu,knj->kuj", H.conj(), F_eff)
            abs2 = G_ch.real**2 + G_ch.imag**2
            eta = sigma2 + abs2.sum(axis=2)
            gss = np.diagonal(G_ch, axis1=1, axis2=2)
            u_rx = gss / eta
            e_mse = np.maximum(1.0 - (gss.real**2 + gss.imag**2) / eta, 1e-15)
            alpha = 1.0 / e_mse
            w_a = alpha * (u_rx.real**2 + u_rx.imag**2)  # (K, U)

            # Compute lam_k = lam_max(H_k diag(w_a) H_k^H) via U x U matrix diag(sqrt(w_a)) H_k^H H_k diag(sqrt(w_a))
            # and M_k = V_k - Q_k F_RF C_k + lam_k F_RF C_k
            M_tgt = np.empty((K, N, r), dtype=np.complex128)
            for k in range(K):
                Hk = H[k]  # (N, U)
                sw = np.sqrt(w_a[k])
                Hs = Hk * sw[None, :]
                lam_k = float(np.linalg.eigvalsh(Hs.conj().T @ Hs)[-1])
                Ck = F_BB[k] @ F_BB[k].conj().T  # (r, r)
                Vk = (Hk * (alpha[k] * u_rx[k])[None, :]) @ F_BB[k].conj().T  # (N, r)
                # Q_k F_RF C_k = Hk diag(w_a) (Hk^H F_RF) C_k
                HF = Hk.conj().T @ F_RF[k]  # (U, r)
                QFC = (Hk * w_a[k][None, :]) @ (HF @ Ck)
                M_tgt[k] = Vk - QFC + lam_k * (F_RF[k] @ Ck)

            # One or two backward Gauss-Seidel Global-FFT Layer-MM sweeps on M_tgt
            Ds = np.exp(1j * (Phi[:, None, :] - omega_k[None, :, None] * Tau[:, None, :]))
            R_st = [None] * M
            cur = WEr_K.copy()
            for m in range(M):
                R_st[m] = cur
                cur = dft_apply(Ds[m][:, :, None] * cur)
            G_bp = idft_apply(M_tgt)
            for m in range(M - 1, -1, -1):
                cd = np.einsum("knr,knr->kn", G_bp, R_st[m].conj())
                phi_m, tau_m = global_delay_fft_maximize(cd, omega_k, tau_max, n_fft=512)
                Phi[m] = phi_m
                Tau[m] = tau_m
                Ds[m] = np.exp(1j * (phi_m[None, :] - omega_k[:, None] * tau_m[None, :]))
                if m > 0:
                    G_bp = idft_apply(Ds[m].conj()[:, :, None] * G_bp)

            F_RF = forward_network(Phi, Tau, omega_k, r)
            H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
            F_BB_n, R_n = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=5)
            if R_n >= R_cur:
                F_BB, R_cur = F_BB_n, R_n
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=20)
        if R_cur > best_R:
            best_R = R_cur
            best_sol = (Phi.copy(), Tau.copy(), F_BB.copy())
    return best_R, time.perf_counter() - t0, best_sol


def run_steelman_lbfgsb(H, F_FD, omega_k, P_T, sigma2, M, r, B, tau_max, rng,
                        n_init_it=80, n_outer=15, n_inner_it=12, n_starts=2):
    """Strong unpublished steelman: Random-delay init + L-BFGS-B on J_init and alternating WMMSE + L-BFGS-B."""
    t0 = time.perf_counter()
    K, N, U = H.shape
    E_FD = float(np.mean(np.sum(F_FD.real**2 + F_FD.imag**2, axis=(1, 2))))
    psi_max = np.pi * B * tau_max
    bounds = [(None, None)] * (M * N) + [(0.0, psi_max)] * (M * N)
    best_R = -1.0

    for st in range(n_starts):
        Phi0 = rng.uniform(0.0, 2.0 * np.pi, size=(M, N))
        Psi0 = rng.uniform(0.0, psi_max, size=(M, N))
        x0 = np.concatenate([Phi0.ravel(), Psi0.ravel()])

        def obj_init(x):
            Phi = x[:M * N].reshape(M, N)
            Tau = x[M * N:].reshape(M, N) / (np.pi * B)
            F_RF, R_st, Ds = forward_network(Phi, Tau, omega_k, r, return_states=True)
            A = np.einsum("knr,knu->kru", F_RF.conj(), F_FD)
            J = float(np.mean(np.sum(A.real**2 + A.imag**2, axis=(1, 2)))) / E_FD
            Gamma = (2.0 / (K * E_FD)) * np.einsum("knu,kru->knr", F_FD, A.conj())
            dp, dt, _ = grad_from_Gamma(Gamma, R_st, Ds, omega_k)
            g = -np.concatenate([dp.ravel(), (dt / (np.pi * B)).ravel()])
            return -J, g

        res = minimize(obj_init, x0, method="L-BFGS-B", jac=True, bounds=bounds,
                       options={"maxiter": n_init_it, "ftol": 1e-9})
        x = res.x
        F_RF = forward_network(x[:M * N].reshape(M, N), x[M * N:].reshape(M, N) / (np.pi * B), omega_k, r)
        H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, n_iter=25)

        for _ in range(n_outer):
            def obj_rate(xv):
                Phi = xv[:M * N].reshape(M, N)
                Tau = xv[M * N:].reshape(M, N) / (np.pi * B)
                F_RF, R_st, Ds = forward_network(Phi, Tau, omega_k, r, return_states=True)
                R, Gamma = rate_and_gamma(H, F_RF, F_BB, sigma2)
                dp, dt, _ = grad_from_Gamma(Gamma, R_st, Ds, omega_k)
                g = -np.concatenate([dp.ravel(), (dt / (np.pi * B)).ravel()])
                return -R, g

            res = minimize(obj_rate, x, method="L-BFGS-B", jac=True, bounds=bounds,
                           options={"maxiter": n_inner_it, "ftol": 1e-8})
            x = res.x
            F_RF = forward_network(x[:M * N].reshape(M, N), x[M * N:].reshape(M, N) / (np.pi * B), omega_k, r)
            H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
            F_BB_n, R_n = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=5)
            if R_n >= R_cur:
                F_BB, R_cur = F_BB_n, R_n
        F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=20)
        best_R = max(best_R, R_cur)
    return best_R, time.perf_counter() - t0


def run_unconstrained_pertone_ceiling(H, F_FD, P_T, sigma2, M, r, rng, n_sweeps=25, n_outer=15):
    """Oracle ceiling: independent per-subcarrier phase shifts phi_{n,m}[k] (removes TTD parameterization constraint,
    keeping ONLY the depth-M unitary mixer architecture!)."""
    K, N, U = H.shape
    n_idx = np.arange(N)[:, None]
    j_idx = np.arange(r)[None, :]
    WEr = np.exp(-2j * np.pi * (n_idx * j_idx) / N) / np.sqrt(N)
    WEr_K = np.broadcast_to(WEr[None, :, :], (K, N, r)).copy()

    Ds = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi, size=(M, K, N)))
    for _ in range(n_sweeps):
        R_st = [None] * M
        cur = WEr_K.copy()
        for m in range(M):
            R_st[m] = cur
            cur = dft_apply(Ds[m][:, :, None] * cur)
        A = np.einsum("knr,knu->kru", cur.conj(), F_FD)
        G = idft_apply(np.einsum("knu,kru->knr", F_FD, A.conj()))
        for m in range(M - 1, -1, -1):
            cd = np.einsum("knr,knr->kn", G, R_st[m].conj())
            Ds[m] = np.exp(1j * np.angle(cd))
            if m > 0:
                G = idft_apply(Ds[m].conj()[:, :, None] * G)
    cur = WEr_K.copy()
    for m in range(M):
        cur = dft_apply(Ds[m][:, :, None] * cur)
    F_RF = cur
    H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
    F_BB, R_cur = wmmse_digital(H_eff, P_T, sigma2, n_iter=25)
    for _ in range(n_outer):
        F_eff = np.einsum("knr,kru->knu", F_RF, F_BB)
        G_ch = np.einsum("knu,knj->kuj", H.conj(), F_eff)
        abs2 = G_ch.real**2 + G_ch.imag**2
        eta = sigma2 + abs2.sum(axis=2)
        gss = np.diagonal(G_ch, axis1=1, axis2=2)
        u_rx = gss / eta
        e_mse = np.maximum(1.0 - (gss.real**2 + gss.imag**2) / eta, 1e-15)
        alpha = 1.0 / e_mse
        w_a = alpha * (u_rx.real**2 + u_rx.imag**2)
        M_tgt = np.empty((K, N, r), dtype=np.complex128)
        for k in range(K):
            Hk = H[k]
            Hs = Hk * np.sqrt(w_a[k])[None, :]
            lam_k = float(np.linalg.eigvalsh(Hs.conj().T @ Hs)[-1])
            Ck = F_BB[k] @ F_BB[k].conj().T
            Vk = (Hk * (alpha[k] * u_rx[k])[None, :]) @ F_BB[k].conj().T
            QFC = (Hk * w_a[k][None, :]) @ ((Hk.conj().T @ F_RF[k]) @ Ck)
            M_tgt[k] = Vk - QFC + lam_k * (F_RF[k] @ Ck)
        R_st = [None] * M
        cur = WEr_K.copy()
        for m in range(M):
            R_st[m] = cur
            cur = dft_apply(Ds[m][:, :, None] * cur)
        G_bp = idft_apply(M_tgt)
        for m in range(M - 1, -1, -1):
            cd = np.einsum("knr,knr->kn", G_bp, R_st[m].conj())
            Ds[m] = np.exp(1j * np.angle(cd))
            if m > 0:
                G_bp = idft_apply(Ds[m].conj()[:, :, None] * G_bp)
        cur = WEr_K.copy()
        for m in range(M):
            cur = dft_apply(Ds[m][:, :, None] * cur)
        F_RF = cur
        H_eff = np.einsum("knr,knu->kru", F_RF.conj(), H)
        F_BB_n, R_n = wmmse_digital(H_eff, P_T, sigma2, F_init=F_BB, n_iter=5)
        if R_n >= R_cur:
            F_BB, R_cur = F_BB_n, R_n
    return R_cur


def main():
    N = 512; r = 16; fc = 100e9; B = 10e9; K = 16; tau_max = 2.56e-9
    P_tot = 1.0  # 30 dBm
    P_T = P_tot / K
    N0 = 10.0 ** (-20.4)
    sigma2 = N0 * B / K

    print(f"=== Zlatanov'26 Probe (N={N}, r={r}, K={K}, B=10GHz, tau_max=2.56ns, P_tot=30dBm) ===")
    print(f"Note: B*tau_max = {B*tau_max:.2f} cycles, df*tau_max = {(B/K)*tau_max:.2f} cycles!")
    for U in [8, 16]:
        print(f"\n--- User Load U = {U} ---", flush=True)
        for M in [2, 8]:
            r_fd, r_pub, t_pub, r_lb, t_lb, r_fft, t_fft, r_orc = [], [], [], [], [], [], [], []
            for seed in [101, 102]:
                rng = np.random.default_rng(seed)
                H, omega_k, fk = gen_channel(rng, N=N, U=U, K=K, fc=fc, B=B)
                t_f0 = time.perf_counter()
                F_FD, R_fd = wmmse_digital(H, P_T, sigma2, n_iter=35)
                t_fd = time.perf_counter() - t_f0
                R_p, tp, _ = run_zlatanov_alg1(H, F_FD, omega_k, P_T, sigma2, M, r, B, tau_max,
                                               np.random.default_rng(seed + 1000), n_starts=1)
                R_l, tl = run_steelman_lbfgsb(H, F_FD, omega_k, P_T, sigma2, M, r, B, tau_max,
                                              np.random.default_rng(seed + 2000), n_starts=1)
                R_f, tf, _ = run_global_fft_layer_mm(H, F_FD, omega_k, P_T, sigma2, M, r, tau_max,
                                                     np.random.default_rng(seed + 3000), n_starts=1)
                R_o = run_unconstrained_pertone_ceiling(H, F_FD, P_T, sigma2, M, r,
                                                        np.random.default_rng(seed + 4000))
                print(f"  [seed={seed}] U={U:2d} M={M:2d} | FD={R_fd:6.2f} ({t_fd:.2f}s) | PerToneOracle={R_o:6.2f} "
                      f"| Pub_Alg1={R_p:6.2f} ({tp:.2f}s) | LBFGSB_Rand={R_l:6.2f} ({tl:.2f}s) "
                      f"| GlobalFFT_MM={R_f:6.2f} ({tf:.2f}s)", flush=True)
                r_fd.append(R_fd); r_pub.append(R_p); t_pub.append(tp)
                r_lb.append(R_l); t_lb.append(tl); r_fft.append(R_f); t_fft.append(tf); r_orc.append(R_o)
            print(f"MEAN U={U:2d} M={M:2d} | FD={np.mean(r_fd):6.2f} | PerToneOracle={np.mean(r_orc):6.2f} "
                  f"| Pub_Alg1={np.mean(r_pub):6.2f} ({np.mean(t_pub):.2f}s) "
                  f"| LBFGSB_Rand={np.mean(r_lb):6.2f} ({np.mean(t_lb):.2f}s) "
                  f"| GlobalFFT_MM={np.mean(r_fft):6.2f} ({np.mean(t_fft):.2f}s)", flush=True)


if __name__ == "__main__":
    main()
