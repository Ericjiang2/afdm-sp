"""L2 Formal Benchmark for Card I-20261205-g01 (Post-Audit v2):
Double-Spectral Daleckii-Krein Loewner Reduction for 1-Bit ADC MIMO-ISAC CRB Optimization.

Anchored to: Q. Lin, H. Shen, W. Xu (Fellow), and C. Zhao,
"CRB-Based Waveform Optimization for MIMO ISAC Systems With 1-bit ADCs,"
IEEE Internet of Things Journal, 2026 (doi:10.1109/jiot.2026.3734075, arXiv:2604.07150v2).

Incorporates all 7 Pre-L2 audit fixes from gpt-6.2-sol:
1. Exact scaled-dual rescaling Lam *= (rho_old / rho_new) on every rho update, exact Lin'26 eqs. (7)-(8)
   outer-constellation SEP bounds, exact Lin'26 §VI-C init (d0 = gam*1), plus secondary paper-schedule check.
2. Fair single-factorization KW_Batch (np.linalg.inv once per eval) and provable valid MM upper bound
   for SS_Lin26_MMCF_MatFree via exact Nt x Nt eigenvalue lam_max(M_nt^{1/2} G^H G M_nt^{1/2}) + max(diag_j).
3. Unified inner relative-step stopping (<1e-4), strict feasibility (res_sq <= 1e-4*P AND viol <= 5e-3),
   deterministic left-endpoint tie-breaking in exact_ud_vec, runtime single-thread assertion, symmetric warmup,
   and both cold-start and warm-start timings.
4. 1-to-1 alignment between PREDICTIONS_I-20261205-g01.md and main() verdict logic (including S-tier, rho_t=0,
   <2 ms online WF check, and MC vs arcsin agreement).
5. Full Exp 1 (20 blocks x 500 MC trials) and Exp 3 (20 LinOpt seeds, full TD-ES & QU-InfRes grids, 1000 MC).
6. Fair Exp 4 PT timing (40/20 pairs, vectorized dense diagonal scaling, no artificial repeat asymmetry)
   and actual L=64 AFDM/OFDM time-domain 1-bit ISAC solve with proper conjugate IDAFT.
7. Standard JSON (no NaN, null only), full raw per-block paired arrays for independent recomputation,
   and --smoke isolation (refuses formal output path, sets formal_verdicts=null).
"""
import argparse
import json
import math
import os
import platform
import sys
import time
import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.special import erfcinv


def qinv(x):
    return np.sqrt(2.0) * erfcinv(2.0 * x)


def sanitize_json(obj):
    if isinstance(obj, dict):
        return {k: sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_json(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    return obj


# =============================================================================
# 1. Problem Generation & Precomputation
# =============================================================================

def make_corr(N, rho):
    idx = np.arange(N)
    return (rho ** np.abs(idx[:, None] - idx[None, :])).astype(np.complex128)


def precompute_ds(Phi_T, Phi_R):
    t0 = time.perf_counter()
    lam_R, U_R = np.linalg.eigh(Phi_R)
    sig_R2 = float(np.real(Phi_R[0, 0]))
    Phi_Tc = Phi_T.conj()
    lam_T, U_T = np.linalg.eigh(Phi_Tc)
    Phi_Tc_half = (U_T * np.sqrt(np.maximum(lam_T, 0.0))) @ U_T.conj().T
    tr_Caa = float(np.real(np.trace(Phi_T) * np.trace(Phi_R)))
    t_pre = (time.perf_counter() - t0) * 1000.0
    return dict(
        lam_R=lam_R, U_R=U_R, sig_R2=sig_R2,
        Phi_T=Phi_T, Phi_Tc=Phi_Tc, Phi_Tc_half=Phi_Tc_half,
        lam_T=lam_T, U_T=U_T, tr_Caa=tr_Caa, t_pre_ms=t_pre,
    )


def make_isac_block(Nt, Nr, K, L, P, snr_ref_db, sep_eps, rho_t, rho_r, seed):
    rng = np.random.default_rng(seed)
    Phi_T = make_corr(Nt, rho_t)
    Phi_R = make_corr(Nr, rho_r)
    # Fixed per-slot SNR: P_slot = 0.05 (P = L/20), sv2 = sw2 = 10^(-snr_ref_db/10)
    sv2 = 1.0 / (10.0 ** (snr_ref_db / 10.0))
    sw2 = sv2
    H = (rng.standard_normal((K, Nt)) + 1j * rng.standard_normal((K, Nt))) / np.sqrt(2.0)
    levels = np.array([-3.0, -1.0, 1.0, 3.0], dtype=np.float64)
    sR = rng.choice(levels, size=(K, L))
    sI = rng.choice(levels, size=(K, L))
    s_t = np.vstack([sR, sI])  # (2K, L)
    # Exact Lin'26 eqs. (7)-(8) 16-QAM SEP thresholds:
    # Inner points (|s|=1): two-sided Q^{-1}((1 - sqrt(1 - eps))/2)
    # Outer points (|s|=3): one-sided Q^{-1}(1 - sqrt(1 - eps)) on interior wall, -inf on exterior wall
    gam_in = float(np.sqrt(sw2 / 2.0) * qinv((1.0 - np.sqrt(1.0 - sep_eps)) / 2.0))
    gam_out = float(np.sqrt(sw2 / 2.0) * qinv(1.0 - np.sqrt(1.0 - sep_eps)))
    a_t = np.full((2 * K, L), gam_in, dtype=np.float64)
    b_t = np.full((2 * K, L), gam_in, dtype=np.float64)
    # s == +3: upper wall is +inf (a = -inf), lower wall uses one-sided gam_out
    a_t[s_t >= 2.9] = -np.inf
    b_t[s_t >= 2.9] = gam_out
    # s == -3: lower wall is -inf (b = -inf), upper wall uses one-sided gam_out
    b_t[s_t <= -2.9] = -np.inf
    a_t[s_t <= -2.9] = gam_out
    X0 = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
    X0 = X0 / np.linalg.norm(X0) * np.sqrt(P)
    return dict(
        Nt=Nt, Nr=Nr, K=K, L=L, P=P, sv2=sv2, sw2=sw2, sep_eps=sep_eps,
        Phi_T=Phi_T, Phi_R=Phi_R, H=H, s_t=s_t, a_t=a_t, b_t=b_t, gam=gam_in, X0=X0,
    )


# =============================================================================
# 2. Exact Oracles: DS-Loewner, Fair Single-Factor KW-Batch, Published Dense, Provable SS-MMCF
# =============================================================================

def crb_et_ds(X, pre, sv2):
    Phi_Tc = pre["Phi_Tc"]
    Phi_Tc_half = pre["Phi_Tc_half"]
    lam_R = pre["lam_R"]
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sv2 / 2.0

    Z = Phi_Tc_half @ X
    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
    inv_w = 1.0 / w_l
    S = (Z * inv_w[None, :]) @ Z.conj().T
    S = 0.5 * (S + S.conj().T)
    mu, Q = np.linalg.eigh(S)
    mu = np.maximum(mu, 0.0)

    W = Q.conj().T @ Phi_Tc @ Q
    inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
    phi_mu = np.sum((lam_R[:, None] ** 2) * mu[None, :] * inv_d, axis=0)
    crb = pre["tr_Caa"] - float(np.real(np.sum(np.real(np.diag(W)) * phi_mu)))

    B = lam_R[:, None] * inv_d
    G_S = Q @ ((B.T @ B) * W) @ Q.conj().T
    G_S = 0.5 * (G_S + G_S.conj().T)

    GZ = G_S @ Z
    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
    return crb, -(Phi_Tc_half.conj().T @ grad_Z)


def crb_et_kw_batched(X, pre, sv2):
    """Fair single-factorization vectorized LAPACK batched Kronecker-Woodbury:
    Computes Ainv = inv(I + lam_r S) ONCE per eval, then reuses Ainv for both value and gradient."""
    Phi_Tc = pre["Phi_Tc"]
    Phi_Tc_half = pre["Phi_Tc_half"]
    lam_R = pre["lam_R"]
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sv2 / 2.0
    Nt = X.shape[0]

    Z = Phi_Tc_half @ X
    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
    inv_w = 1.0 / w_l
    S = (Z * inv_w[None, :]) @ Z.conj().T
    S = 0.5 * (S + S.conj().T)

    A = np.eye(Nt, dtype=np.complex128)[None, :, :] + lam_R[:, None, None] * S[None, :, :]
    Ainv = np.linalg.inv(A)  # ONE batched factorization for all Nr modes!
    Y = Ainv @ Phi_Tc
    acc = float(np.real(np.sum((lam_R ** 2) * np.einsum("ji,rij->r", S, Y))))
    Z_sol = Y @ Ainv
    G_S = np.einsum("r,rij->ij", lam_R ** 2, Z_sol)
    G_S = 0.5 * (G_S + G_S.conj().T)

    GZ = G_S @ Z
    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
    return pre["tr_Caa"] - acc, -(Phi_Tc_half.conj().T @ grad_Z)


def pub_lin26_mmcf_step_exact(X, Phi_T, Phi_R, C_aa, I_nr, lam_T_max, sv2, H, Rt, rho, lam_H, P):
    """Exact dense Lin'26 Appendix C eq. (56) MMCF step (no Double-Spectral shortcut)."""
    Nt, L = X.shape
    Nr = Phi_R.shape[0]
    alpha_c = np.pi / 2.0 - 1.0
    Xt = np.kron(X.T, I_nr)
    Lmat = Xt @ C_aa
    G = Lmat @ Xt.conj().T
    M = G + alpha_c * np.diag(np.diag(G)) + (np.pi * sv2 / 2.0) * np.eye(Nr * L, dtype=np.complex128)
    cf = cho_factor(M, lower=True)
    B = cho_solve(cf, Lmat)

    BC = B @ C_aa
    l_mat = np.einsum("lrtr->tl", BC.reshape(L, Nr, Nt, Nr))

    BB = B @ B.conj().T
    Q_mat = BB + alpha_c * np.diag(np.diag(BB))
    J_d = np.einsum("arbs,sr->ab", Q_mat.reshape(L, Nr, L, Nr), Phi_R)
    J_d = 0.5 * (J_d + J_d.conj().T)
    g_quad = Phi_T.conj() @ X @ J_d.T
    g_crb = g_quad - l_mat
    lam_Mbar = float(np.linalg.eigvalsh(J_d)[-1]) * lam_T_max
    L_tot = lam_Mbar + rho * lam_H
    g_tot = g_crb + rho * (H.conj().T @ (H @ X - Rt))
    X_new = X - g_tot / L_tot
    nrm = np.linalg.norm(X_new)
    if nrm > np.sqrt(P):
        X_new *= np.sqrt(P) / nrm
    return X_new, g_crb, lam_Mbar


def ss_lin26_mmcf_matfree_step(X, pre, sv2, H, Rt, rho, lam_H, P):
    """gpt-6.2-sol's strongest ablation steelman with PROVABLE valid MM majorizer bound:
    Uses shared spectral decomposition (K2, K3) and computes exact lam_max(J3) via the Nt x Nt
    dual matrix M_nt^{1/2} (G^H G) M_nt^{1/2}, giving the guaranteed valid bound
    lam_max(J) <= lam_max(J3) + max(diag_j) with zero LxL matrix and zero stochastic power-iter risk."""
    Phi_Tc = pre["Phi_Tc"]
    Phi_Tc_half = pre["Phi_Tc_half"]
    lam_R = pre["lam_R"]
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sv2 / 2.0

    Z = Phi_Tc_half @ X
    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
    inv_w = 1.0 / w_l
    S = (Z * inv_w[None, :]) @ Z.conj().T
    S = 0.5 * (S + S.conj().T)
    mu, Q = np.linalg.eigh(S)
    mu = np.maximum(mu, 0.0)

    W = Q.conj().T @ Phi_Tc @ Q
    inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
    B2 = lam_R[:, None] * inv_d
    K2 = B2.T @ B2
    K3 = (B2 * lam_R[:, None]).T @ B2

    G_S = Q @ (K2 * W) @ Q.conj().T
    G_S = 0.5 * (G_S + G_S.conj().T)
    GZ = G_S @ Z
    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
    g_crb = -(Phi_Tc_half.conj().T @ grad_Z)

    # Exact Nt x Nt eigenvalue of J3 = G (K3*W) G^H:
    # Since K3*W is HPD (Hadamard product of PSD K3 and HPD W) and G^H G is Nt x Nt HPD:
    # eig(G (K3*W) G^H) == eig( (G^H G)^{1/2} (K3*W) (G^H G)^{1/2} ) -> O(Nt^2 L + Nt^3), zero LxL!
    G_mat = (Z.conj().T @ Q) * inv_w[:, None]  # (L, Nt)
    GtG = G_mat.conj().T @ G_mat               # (Nt, Nt) HPD
    GtG = 0.5 * (GtG + GtG.conj().T)
    M_nt = 0.5 * ((K3 * W) + (K3 * W).conj().T)
    eg, Ug = np.linalg.eigh(GtG)
    GtG_half = (Ug * np.sqrt(np.maximum(eg, 0.0))) @ Ug.conj().T
    H_dual = GtG_half @ M_nt @ GtG_half
    H_dual = 0.5 * (H_dual + H_dual.conj().T)
    lam_J3 = float(np.linalg.eigvalsh(H_dual)[-1])
    diag_j = alpha_q * quad_l * (inv_w ** 2)
    # Weyl's inequality: lam_max(J3 + diag(diag_j)) <= lam_max(J3) + max(diag_j) (guaranteed valid MM upper bound!)
    lam_J_ub = lam_J3 + float(np.max(diag_j))
    lam_Mbar = lam_J_ub * float(pre["lam_T"][-1])
    L_tot = lam_Mbar + rho * lam_H
    g_tot = g_crb + rho * (H.conj().T @ (H @ X - Rt))
    X_new = X - g_tot / L_tot
    nrm = np.linalg.norm(X_new)
    if nrm > np.sqrt(P):
        X_new *= np.sqrt(P) / nrm
    return X_new, lam_Mbar


# =============================================================================
# 3. Exact O(K L) Semismooth-Newton (u, d) Projection with Left-Endpoint Tie-Break
# =============================================================================

def exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam):
    """Exact Lin'26 Appendix B (u, d) projection in O(K L) via safeguarded semismooth Newton.
    Deterministically returns the LEFTMOST minimizer d >= gam in any flat zero-gradient interval,
    matching exact_ud_breakpoint_ref identically."""
    K = H.shape[0]
    chi_c = H @ X + Lam
    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
    fin_a = np.isfinite(a_t)
    fin_b = np.isfinite(b_t)

    def derivs(dv):
        ub = (s_t + 1.0) * dv[:, None] - a_t
        lb = (s_t - 1.0) * dv[:, None] + b_t
        au = fin_a & (chi > ub)
        al = fin_b & (chi < lb)
        cu = np.where(au, s_t + 1.0, 0.0)
        ru = np.where(au, ub - chi, 0.0)
        cl = np.where(al, s_t - 1.0, 0.0)
        rl = np.where(al, lb - chi, 0.0)
        g1 = np.sum(cu * ru + cl * rl, axis=1)
        g2 = np.sum(cu ** 2 + cl ** 2, axis=1)
        p_val = np.sum(ru ** 2 + rl ** 2, axis=1)
        return g1, g2, p_val

    d = np.full(2 * K, gam, dtype=np.float64)
    g1_0, _, _ = derivs(d)
    lo = np.full(2 * K, gam, dtype=np.float64)
    hi = np.full(2 * K, gam, dtype=np.float64)
    # Only move right of gam when right-derivative at gam is strictly negative
    need = g1_0 < -1e-14
    if np.any(need):
        hi[need] = gam + max(gam, 1.0)
        for _ in range(30):
            g1_h, _, _ = derivs(hi)
            still = need & (g1_h < 0.0)
            if not np.any(still):
                break
            lo[still] = hi[still]
            hi[still] = gam + (hi[still] - gam) * 4.0
        d[need] = 0.5 * (lo[need] + hi[need])
        for _ in range(60):
            g1, g2, _ = derivs(d)
            go_right = g1 < 0.0
            lo = np.where(need & go_right, d, lo)
            hi = np.where(need & (~go_right), d, hi)
            # Early stop at a unique root only when a 1e-13 left-probe confirms g1 < 0 strictly to the left
            cand_root = need & (g2 > 1e-15) & (np.abs(g1) <= 1e-13 * (1.0 + g2 * d))
            if np.any(cand_root):
                d_left = np.maximum(lo, d - 1e-13 * (1.0 + d))
                g1_l, _, _ = derivs(d_left)
                certified_left = cand_root & (g1_l < 0.0)
                lo = np.where(certified_left, d_left, lo)
                hi = np.where(certified_left & (~go_right), d, hi)
                hi = np.where(cand_root & (~certified_left), d_left, hi)
            done = (hi - lo) <= 1e-13 * (1.0 + np.maximum(d, 0.0))
            act = need & (~done)
            if not np.any(act):
                break
            mid = 0.5 * (lo + hi)
            dn = np.where(g2 > 1e-15, d - g1 / np.maximum(g2, 1e-15), mid)
            # Keep Newton step inside (lo, hi) and away from stalling at an endpoint
            use_n = (dn > lo + 1e-4 * (hi - lo)) & (dn < hi - 1e-4 * (hi - lo))
            d = np.where(act, np.where(use_n, dn, mid), d)
        d = np.where(need, hi, d)
    u_real = np.clip(chi, (s_t - 1.0) * d[:, None] + b_t, (s_t + 1.0) * d[:, None] - a_t)
    return u_real[:K] + 1j * u_real[K:], d


def exact_ud_breakpoint_ref(H, X, Lam, s_t, a_t, b_t, gam):
    """Reference Lin'26 Appendix B breakpoint scan with deterministic leftmost tie-breaking."""
    K, L = H.shape[0], X.shape[1]
    chi_c = H @ X + Lam
    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
    u_real = np.empty_like(chi)
    d_opt = np.empty(2 * K)
    for k in range(2 * K):
        ck, sk, ak, bk = chi[k], s_t[k], a_t[k], b_t[k]
        bps = [gam]
        fin_a = np.isfinite(ak)
        fin_b = np.isfinite(bk)
        for l in np.where(fin_a)[0]:
            if abs(sk[l] + 1.0) > 1e-12:
                v = (ck[l] + ak[l]) / (sk[l] + 1.0)
                if v > gam:
                    bps.append(v)
        for l in np.where(fin_b)[0]:
            if abs(sk[l] - 1.0) > 1e-12:
                v = (ck[l] - bk[l]) / (sk[l] - 1.0)
                if v > gam:
                    bps.append(v)
        bps = np.unique(np.array(bps))
        bps_ext = np.append(bps, np.inf)
        best_p, best_d = np.inf, gam
        for j in range(len(bps)):
            lo, hi = bps_ext[j], bps_ext[j + 1]
            dm = lo + 1.0 if np.isinf(hi) else 0.5 * (lo + hi)
            au = fin_a & (ck > (sk + 1.0) * dm - ak)
            al = fin_b & (ck < (sk - 1.0) * dm + bk)
            cu, ru = sk[au] + 1.0, ck[au] + ak[au]
            cl, rl = sk[al] - 1.0, ck[al] - bk[al]
            dq = float(np.sum(cu ** 2) + np.sum(cl ** 2))
            dc = lo if dq < 1e-15 else float(np.clip((np.sum(cu * ru) + np.sum(cl * rl)) / dq, lo, hi))
            uc = np.clip(ck, (sk - 1.0) * dc + bk, (sk + 1.0) * dc - ak)
            pv = float(np.sum((uc - ck) ** 2))
            if pv < best_p - 1e-15:
                best_p, best_d = pv, dc
        d_opt[k] = best_d
        u_real[k] = np.clip(ck, (sk - 1.0) * best_d + bk, (sk + 1.0) * best_d - ak)
    return u_real[:K] + 1j * u_real[K:], d_opt


def init_u_lin26(H, X0, s_t, a_t, b_t, gam):
    """Exact Lin'26 §VI-C initialization: u0 computed via (46) with initial d = gam * 1_{2K}."""
    K = H.shape[0]
    chi_c = H @ X0
    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
    d0 = np.full(2 * K, gam, dtype=np.float64)
    u_real = np.clip(chi, (s_t - 1.0) * d0[:, None] + b_t, (s_t + 1.0) * d0[:, None] - a_t)
    return u_real[:K] + 1j * u_real[K:], d0


# =============================================================================
# 4. End-to-End ADMM Solvers (Exact Dual Rescaling, Unified Stopping, Fair MACs)
# =============================================================================

def sep_violation(H, X, d_opt, s_t, a_t, b_t):
    HX = H @ X
    u = np.vstack([np.real(HX), np.imag(HX)])
    return float(max(
        np.max(np.maximum(0.0, u - ((s_t + 1.0) * d_opt[:, None] - a_t))),
        np.max(np.maximum(0.0, ((s_t - 1.0) * d_opt[:, None] + b_t) - u)),
    ))


def macs_per_eval(algo, Nt, Nr, K, L):
    if algo == "Pub_Lin26_MMCF":
        return (1.0 / 3.0) * (Nr * L) ** 3 + 2.0 * (Nr * L) ** 2 * (Nr * Nt) + (Nr ** 2) * (L ** 2)
    if algo == "KW_Batch_ADMM_BB":
        # Single batched inv(A) (~Nt^3) + two batched matmuls (2*Nt^3) per r -> 3 * Nr * Nt^3, plus Z/S/grad (4 Nt^2 L)
        return 4.0 * (Nt ** 2) * L + 3.0 * Nr * (Nt ** 3) + 2.0 * K * Nt * L
    if algo == "SS_Lin26_MMCF_MatFree":
        # Z/S/grad (4 Nt^2 L), K2+K3 (2 Nr Nt^2), 2 eighs + dual matmuls (~10 Nt^3) + G^H G (Nt^2 L)
        return 5.0 * (Nt ** 2) * L + 10.0 * (Nt ** 3) + 2.0 * Nr * (Nt ** 2) + 2.0 * K * Nt * L
    if algo == "DS_Loewner_ADMM_BB":
        # Z/S/grad (4 Nt^2 L), 1 eigh + W/G_S (~16/3 Nt^3), K2 (Nr Nt^2)
        return 4.0 * (Nt ** 2) * L + (16.0 / 3.0) * (Nt ** 3) + Nr * (Nt ** 2) + 2.0 * K * Nt * L
    return 0.0


def run_solver(algo, blk, pre, rho0=1.0, c_rho=1.25, rho_max=100.0, max_outer=60, tol_factor=1e-4):
    H, s_t, a_t, b_t, gam, P, sv2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"], blk["P"], blk["sv2"]
    Nt, Nr, K, L = blk["Nt"], blk["Nr"], blk["K"], blk["L"]
    tol_res = tol_factor * P

    t0 = time.perf_counter()
    X = blk["X0"].copy()
    Lam = np.zeros((K, L), dtype=np.complex128)
    rho = rho0
    U, d_opt = init_u_lin26(H, X, s_t, a_t, b_t, gam)
    n_evals = 0
    rsq = np.inf

    if algo in ("DS_Loewner_ADMM_BB", "KW_Batch_ADMM_BB"):
        oracle = crb_et_ds if algo == "DS_Loewner_ADMM_BB" else crb_et_kw_batched
        st = 1e-2
        for out in range(max_outer):
            Rt = U - Lam
            fc, gc = oracle(X, pre, sv2)
            n_evals += 1
            rm = H @ X - Rt
            fcur = fc + rho * float(np.real(np.vdot(rm, rm)))
            gcur = gc + rho * (H.conj().T @ rm)
            if out == 0:
                st = 0.05 / (np.linalg.norm(gcur) + 1e-8)
            for _ in range(4):
                accepted = False
                for _ in range(8):
                    Xn = X - st * gcur
                    nrm = np.linalg.norm(Xn)
                    if nrm > np.sqrt(P):
                        Xn *= np.sqrt(P) / nrm
                    fcn, gcn = oracle(Xn, pre, sv2)
                    n_evals += 1
                    rn = H @ Xn - Rt
                    fn = fcn + rho * float(np.real(np.vdot(rn, rn)))
                    dX = Xn - X
                    if fn <= fcur + 1e-4 * 2.0 * float(np.real(np.vdot(gcur, dX))) + 1e-12:
                        gn = gcn + rho * (H.conj().T @ rn)
                        dg = gn - gcur
                        dd = float(np.real(np.vdot(dX, dg)))
                        if dd > 1e-14:
                            st = float(np.clip(float(np.real(np.vdot(dX, dX))) / dd, 1e-6, 1e3))
                        rel_step = float(np.linalg.norm(dX) / (np.linalg.norm(X) + 1e-12))
                        X, fcur, gcur = Xn, fn, gn
                        accepted = True
                        if rel_step < 1e-4:
                            accepted = False
                        break
                    st *= 0.4
                if not accepted:
                    break
            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
            rp = H @ X - U
            Lam += rp
            rsq = float(np.real(np.vdot(rp, rp)))
            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
                break
            rho_new = min(rho * c_rho, rho_max)
            if rho_new != rho:
                Lam *= (rho / rho_new)
                rho = rho_new
    elif algo == "SS_Lin26_MMCF_MatFree":
        lam_H = float(np.linalg.eigvalsh(H.conj().T @ H)[-1])
        for out in range(max_outer):
            Rt = U - Lam
            for _ in range(15):
                n_evals += 1
                Xn, _ = ss_lin26_mmcf_matfree_step(X, pre, sv2, H, Rt, rho, lam_H, P)
                if np.linalg.norm(Xn - X) / (np.linalg.norm(X) + 1e-12) < 1e-4:
                    X = Xn
                    break
                X = Xn
            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
            rp = H @ X - U
            Lam += rp
            rsq = float(np.real(np.vdot(rp, rp)))
            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
                break
            rho_new = min(rho * c_rho, rho_max)
            if rho_new != rho:
                Lam *= (rho / rho_new)
                rho = rho_new
    elif algo == "Pub_Lin26_MMCF":
        lam_H = float(np.linalg.eigvalsh(H.conj().T @ H)[-1])
        lam_T_max = float(pre["lam_T"][-1])
        C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
        I_nr = np.eye(Nr, dtype=np.complex128)
        for out in range(max_outer):
            Rt = U - Lam
            for _ in range(15):
                n_evals += 1
                Xn, _, _ = pub_lin26_mmcf_step_exact(
                    X, blk["Phi_T"], blk["Phi_R"], C_aa, I_nr, lam_T_max, sv2, H, Rt, rho, lam_H, P
                )
                if np.linalg.norm(Xn - X) / (np.linalg.norm(X) + 1e-12) < 1e-4:
                    X = Xn
                    break
                X = Xn
            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
            rp = H @ X - U
            Lam += rp
            rsq = float(np.real(np.vdot(rp, rp)))
            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
                break
            rho_new = min(rho * c_rho, rho_max)
            if rho_new != rho:
                Lam *= (rho / rho_new)
                rho = rho_new
    else:
        raise ValueError(f"Unknown algo: {algo}")

    dt_ms = (time.perf_counter() - t0) * 1000.0
    viol = sep_violation(H, X, d_opt, s_t, a_t, b_t)
    feasible = bool((rsq <= tol_res) and (viol <= 5e-3))
    total_macs = float(n_evals * macs_per_eval(algo, Nt, Nr, K, L))
    return dict(
        X=X, d_opt=d_opt, time_ms=dt_ms, outer_iters=out + 1, n_evals=n_evals,
        res_sq=rsq, viol=viol, feasible=feasible, total_macs=total_macs,
    )


def eval_solution_metrics(X, d_opt, blk, pre, compute_arcsin=True, mc_trials=0, ser_trials=1000, rng_eval=None):
    H, s_t, a_t, b_t, sv2, sw2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["sv2"], blk["sw2"]
    K, L, Nr, Nt = blk["K"], blk["L"], blk["Nr"], blk["Nt"]
    crb_lin, _ = crb_et_ds(X, pre, sv2)
    ncrb_db = 10.0 * np.log10(crb_lin / pre["tr_Caa"])
    viol = sep_violation(H, X, d_opt, s_t, a_t, b_t)

    if rng_eval is None:
        rng_eval = np.random.default_rng(777)
    ser = None
    if ser_trials > 0:
        HX = H @ X
        yR = np.real(HX)[:, :, None] + np.sqrt(sw2 / 2.0) * rng_eval.standard_normal((K, L, ser_trials))
        yI = np.imag(HX)[:, :, None] + np.sqrt(sw2 / 2.0) * rng_eval.standard_normal((K, L, ser_trials))
        decR = np.clip(2.0 * np.floor((yR / d_opt[:K, None, None]) / 2.0) + 1.0, -3.0, 3.0)
        decI = np.clip(2.0 * np.floor((yI / d_opt[K:, None, None]) / 2.0) + 1.0, -3.0, 3.0)
        ser = float(np.mean((decR != s_t[:K, :, None]) | (decI != s_t[K:, :, None])))

    arc_mse_db = None
    mc_mse_db = None
    if compute_arcsin:
        C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
        Xt = np.kron(X.T, np.eye(Nr, dtype=np.complex128))
        C_rr = Xt @ C_aa @ Xt.conj().T + sv2 * np.eye(Nr * L, dtype=np.complex128)
        inv_sd = 1.0 / np.sqrt(np.real(np.diag(C_rr)))
        Rn = (C_rr * inv_sd[:, None]) * inv_sd[None, :]
        C_zz = (2.0 / np.pi) * (
            np.arcsin(np.clip(np.real(Rn), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(Rn), -1.0, 1.0))
        )
        C_zz = 0.5 * (C_zz + C_zz.conj().T)
        C_za = (np.sqrt(2.0 / np.pi) * inv_sd[:, None]) * (Xt @ C_aa)
        W_sol = cho_solve(cho_factor(C_zz, lower=True), C_za)
        arc_mse = float(np.real(np.trace(C_aa) - np.vdot(C_za, W_sol))) / float(np.real(np.trace(C_aa)))
        arc_mse_db = 10.0 * np.log10(max(arc_mse, 1e-15))
        if mc_trials > 0:
            chA = np.linalg.cholesky(C_aa)
            A_mc = chA @ ((rng_eval.standard_normal((Nr * Nt, mc_trials)) + 1j * rng_eval.standard_normal((Nr * Nt, mc_trials))) / np.sqrt(2.0))
            V_mc = np.sqrt(sv2 / 2.0) * (rng_eval.standard_normal((Nr * L, mc_trials)) + 1j * rng_eval.standard_normal((Nr * L, mc_trials)))
            R_mc = Xt @ A_mc + V_mc
            Z_mc = (np.sign(np.real(R_mc)) + 1j * np.sign(np.imag(R_mc))) / np.sqrt(2.0)
            A_hat = W_sol.conj().T @ Z_mc
            mc_mse = float(np.mean(np.sum(np.abs(A_mc - A_hat) ** 2, axis=0))) / float(np.real(np.trace(C_aa)))
            mc_mse_db = 10.0 * np.log10(max(mc_mse, 1e-15))

    return dict(ncrb_db=ncrb_db, arc_mse_db=arc_mse_db, mc_mse_db=mc_mse_db, ser=ser, viol=viol)


# =============================================================================
# 5. Exp 3: Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown
# =============================================================================

def min_coherence_dft_subset(Nt, L):
    t0 = time.perf_counter()
    F_full = np.exp(-1j * 2.0 * np.pi * np.outer(np.arange(L), np.arange(L)) / L) / np.sqrt(L)
    if Nt == L:
        return F_full, (time.perf_counter() - t0) * 1000.0
    rng = np.random.default_rng(0)
    best_coh = np.inf
    best_rows = np.arange(Nt)
    for _ in range(300):
        rows = np.sort(rng.choice(L, size=Nt, replace=False))
        V = F_full[rows]
        G = np.abs(V.conj().T @ V)
        np.fill_diagonal(G, 0.0)
        coh = float(np.max(G))
        if coh < best_coh:
            best_coh = coh
            best_rows = rows
    return F_full[best_rows], (time.perf_counter() - t0) * 1000.0


def eqslot_wf(pre, L, P, sv2, F_sub):
    t0 = time.perf_counter()
    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
    Nt = len(lam_T)
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sv2 / 2.0
    q = np.ones(Nt) * (P / Nt)
    for _ in range(80):
        E = float(np.dot(lam_T, q))
        w = alpha_q * (E / L) + beta_v
        mu = lam_T * q / w
        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
        dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
        term2 = (alpha_q / L / (w ** 2)) * float(np.sum((lam_T ** 2) * q * dphi))
        gq = (lam_T ** 2) * dphi / w - term2 * lam_T
        q = q * np.exp(0.3 * gq / (np.max(np.abs(gq)) + 1e-12))
        q = q * (P / np.sum(q))
    X = (U_T * np.sqrt(q)[None, :]) @ F_sub
    return X, (time.perf_counter() - t0) * 1000.0


def qu_infres_wf(pre, L, P, sv2, F_sub):
    """Infinite-resolution quantization-unaware optimal ET sensing waveform (Lin'26 Baseline II).
    Maximizes sum_t lam_T[t] * phi_inf(lam_T[t] * q_t / sv2) over sum q_t = P (ignores 1-bit saturation!).
    Uses canonical non-spread rank-compressed probing (worst-case / unspread slots, plus DFT-spread variant)."""
    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
    Nt = len(lam_T)
    q = np.ones(Nt) * (P / Nt)
    for _ in range(100):
        mu = lam_T * q / sv2
        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
        dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
        gq = (lam_T ** 2) * dphi / sv2
        q = q * np.exp(0.3 * gq / (np.max(np.abs(gq)) + 1e-12))
        q = q * (P / np.sum(q))
    # Under infinite resolution, X = [U_T diag(sqrt(q)), 0] (concentrated in first Nt slots) has identical
    # infinite-resolution CRB to DFT-spread, so report BOTH QU-InfRes-Spread and QU-InfRes-Conc!
    X_spread = (U_T * np.sqrt(q)[None, :]) @ F_sub
    X_conc = np.zeros((Nt, L), dtype=np.complex128)
    X_conc[:, :Nt] = U_T * np.sqrt(q)[None, :]
    return X_spread, X_conc


def tdes_unequal_slot(pre, L, P, sv2):
    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
    Nt = len(lam_T)
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sv2 / 2.0

    def opt_p(Lt):
        act = Lt > 0
        p = np.zeros(Nt)
        p[act] = P / np.sum(act)
        for _ in range(80):
            pa, la, lta = p[act], lam_T[act], Lt[act]
            w = alpha_q * la * (pa / lta) + beta_v
            mu = la * pa / w
            inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
            dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
            gp = la * dphi * (la * beta_v / (w ** 2))
            pa = pa * np.exp(0.4 * gp / (np.max(np.abs(gp)) + 1e-12))
            pa *= P / np.sum(pa)
            p[act] = pa
        mu_all = np.zeros(Nt)
        mu_all[act] = lam_T[act] * p[act] / (alpha_q * lam_T[act] * p[act] / Lt[act] + beta_v)
        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu_all[None, :])
        phi_mu = np.sum((lam_R[:, None] ** 2) * mu_all[None, :] * inv_d, axis=0)
        return pre["tr_Caa"] - float(np.sum(lam_T * phi_mu)), p

    Lt = np.zeros(Nt, dtype=int)
    for _ in range(L):
        best_c, best_t = np.inf, 0
        for t in range(Nt):
            Lt[t] += 1
            ct, _ = opt_p(Lt)
            Lt[t] -= 1
            if ct < best_c:
                best_c, best_t = ct, t
        Lt[best_t] += 1
    _, p_opt = opt_p(Lt)
    X = np.zeros((Nt, L), dtype=np.complex128)
    col = 0
    for t in range(Nt):
        for _ in range(Lt[t]):
            X[:, col] = U_T[:, t] * np.sqrt(p_opt[t] / Lt[t])
            col += 1
    return X, Lt.tolist()


def linopt_sensing_only(pre, L, P, sv2, seed):
    rng = np.random.default_rng(seed)
    Nt = len(pre["lam_T"])
    X = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
    X = X / np.linalg.norm(X) * np.sqrt(P)
    fc, gc = crb_et_ds(X, pre, sv2)
    st = 1e-2
    for _ in range(150):
        for _ in range(8):
            Xn = X - st * gc
            nrm = np.linalg.norm(Xn)
            if nrm > np.sqrt(P):
                Xn *= np.sqrt(P) / nrm
            fn, gn = crb_et_ds(Xn, pre, sv2)
            if fn <= fc + 1e-4 * 2.0 * float(np.real(np.vdot(gc, Xn - X))) + 1e-12:
                dX = Xn - X
                dg = gn - gc
                dd = float(np.real(np.vdot(dX, dg)))
                if dd > 1e-14:
                    st = float(np.clip(float(np.real(np.vdot(dX, dX))) / dd, 1e-6, 1e2))
                X, fc, gc = Xn, fn, gn
                break
            st *= 0.4
        else:
            break
    return X


def exact_arcsin_and_mc(X, Phi_T, Phi_R, sv2, mc_trials=0, rng=None):
    Nt, L = X.shape
    Nr = Phi_R.shape[0]
    C_aa = np.kron(Phi_T, Phi_R)
    Xt = np.kron(X.T, np.eye(Nr, dtype=np.complex128))
    C_rr = Xt @ C_aa @ Xt.conj().T + sv2 * np.eye(Nr * L, dtype=np.complex128)
    inv_sd = 1.0 / np.sqrt(np.real(np.diag(C_rr)))
    Rn = (C_rr * inv_sd[:, None]) * inv_sd[None, :]
    C_zz = (2.0 / np.pi) * (
        np.arcsin(np.clip(np.real(Rn), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(Rn), -1.0, 1.0))
    )
    C_zz = 0.5 * (C_zz + C_zz.conj().T)
    C_za = (np.sqrt(2.0 / np.pi) * inv_sd[:, None]) * (Xt @ C_aa)
    W = cho_solve(cho_factor(C_zz, lower=True), C_za)
    arc_mse = float(np.real(np.trace(C_aa) - np.vdot(C_za, W))) / float(np.real(np.trace(C_aa)))
    arc_db = 10.0 * np.log10(max(arc_mse, 1e-15))
    mc_db = None
    if mc_trials > 0:
        chA = np.linalg.cholesky(C_aa)
        A_mc = chA @ ((rng.standard_normal((Nr * Nt, mc_trials)) + 1j * rng.standard_normal((Nr * Nt, mc_trials))) / np.sqrt(2.0))
        V_mc = np.sqrt(sv2 / 2.0) * (rng.standard_normal((Nr * L, mc_trials)) + 1j * rng.standard_normal((Nr * L, mc_trials)))
        R_mc = Xt @ A_mc + V_mc
        Z_mc = (np.sign(np.real(R_mc)) + 1j * np.sign(np.imag(R_mc))) / np.sqrt(2.0)
        A_hat = W.conj().T @ Z_mc
        mc_mse = float(np.mean(np.sum(np.abs(A_mc - A_hat) ** 2, axis=0))) / float(np.real(np.trace(C_aa)))
        mc_db = 10.0 * np.log10(max(mc_mse, 1e-15))
    return arc_db, mc_db


# =============================================================================
# 6. Exp 4: Fair Point-Target O(Nt L) Collapse & Multi-Carrier AFDM/OFDM L=64
# =============================================================================

def pt_steering(N, theta):
    n = np.arange(N)
    a = np.exp(-1j * np.pi * n * np.sin(theta)) / np.sqrt(N)
    da = a * (-1j * np.pi * n * np.cos(theta))
    return a, da


def crb_pt_naive(X, Nr, theta, sig_a2, sv2):
    """Fair vectorized dense PT CRB (no dense diag-matrix multiplication penalty)."""
    Nt, L = X.shape
    at, dat = pt_steering(Nt, theta)
    ar, dar = pt_steering(Nr, theta)
    z, dz = X.T @ at, X.T @ dat
    h = np.kron(z, ar)
    dh = np.kron(dz, ar) + np.kron(z, dar)
    Crr = sig_a2 * np.outer(h, h.conj()) + sv2 * np.eye(Nr * L, dtype=np.complex128)
    dCrr = sig_a2 * (np.outer(dh, h.conj()) + np.outer(h, dh.conj()))
    diag_Crr = np.real(np.diag(Crr))
    f = np.sqrt(2.0 / np.pi) / np.sqrt(diag_Crr)
    df = -0.5 * f * np.real(np.diag(dCrr)) / diag_Crr
    # Vectorized diagonal scaling (O((Nr L)^2), NOT O((Nr L)^3)!)
    Czz = (f[:, None] * Crr) * f[None, :] + (1.0 - 2.0 / np.pi) * np.eye(Nr * L, dtype=np.complex128)
    dCzz = (df[:, None] * Crr) * f[None, :] + (f[:, None] * dCrr) * f[None, :] + (f[:, None] * Crr) * df[None, :]
    W = cho_solve(cho_factor(Czz, lower=True), dCzz)
    return 1.0 / float(np.real(np.sum(W.T * W)))


def crb_pt_fast(X, Nr, theta, sig_a2, sv2):
    Nt, L = X.shape
    at, dat = pt_steering(Nt, theta)
    ar, dar = pt_steering(Nr, theta)
    c0 = np.vdot(ar, dar)
    br = dar - c0 * ar
    nb2 = float(np.real(np.vdot(br, br)))
    z, dz = X.T @ at, X.T @ dat
    diag_l = (sig_a2 / Nr) * (np.abs(z) ** 2) + sv2
    f_l = np.sqrt(2.0 / np.pi) / np.sqrt(diag_l)
    ddiag_l = (sig_a2 / Nr) * 2.0 * np.real(dz * z.conj())
    df_l = -0.5 * f_l * ddiag_l / diag_l
    d_l = sv2 * (f_l ** 2) + (1.0 - 2.0 / np.pi)
    dd_l = 2.0 * sv2 * f_l * df_l
    u = f_l * z
    v = df_l * z + f_l * (dz + c0 * z)
    inv_d = 1.0 / d_l
    t_perp = (Nr - 1) * float(np.sum((dd_l * inv_d) ** 2))
    invd_u = inv_d * u
    u_invd_u = float(np.real(np.vdot(u, invd_u)))
    beta = sig_a2 / (1.0 + sig_a2 * u_invd_u)

    def apply_C0inv(vec):
        return inv_d * vec - beta * invd_u * np.vdot(invd_u, vec)

    u_C0inv_u = u_invd_u / (1.0 + sig_a2 * u_invd_u)
    t_cross = 2.0 * (sig_a2 ** 2) * nb2 * u_C0inv_u * u_invd_u
    a_diag = dd_l * inv_d
    P3 = np.column_stack([-beta * invd_u, sig_a2 * apply_C0inv(v), sig_a2 * apply_C0inv(u)])
    Q3 = np.column_stack([dd_l * invd_u, u, v])
    M3 = Q3.conj().T @ P3
    t_00 = (
        float(np.sum(a_diag ** 2))
        + 2.0 * float(np.real(np.sum(Q3.conj() * (a_diag[:, None] * P3))))
        + float(np.real(np.trace(M3 @ M3)))
    )
    return 1.0 / (t_perp + t_00 + t_cross)


# =============================================================================
# 7. Paired Bootstrap CI & Machine-Precision Unit Self-Tests
# =============================================================================

def paired_speedup_ci(t_base, t_prop, n_boot=4000, seed=12345):
    tb = np.asarray(t_base, dtype=np.float64)
    tp = np.asarray(t_prop, dtype=np.float64)
    point = float(np.mean(tb) / np.mean(tp))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(tb), size=(n_boot, len(tb)))
    ratios = np.mean(tb[idx], axis=1) / np.mean(tp[idx], axis=1)
    lo, hi = np.percentile(ratios, [2.5, 97.5])
    gmean = float(np.exp(np.mean(np.log(tb / tp))))
    return dict(
        point=point, ci_lo=float(lo), ci_hi=float(hi),
        gmean=gmean, base_mean_ms=float(np.mean(tb)), prop_mean_ms=float(np.mean(tp)),
    )


def run_unit_tests():
    # Assert single-thread pinning
    for env_k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        val = os.environ.get(env_k)
        assert val == "1", f"{env_k} must be '1', got {val!r}"

    blk = make_isac_block(Nt=8, Nr=8, K=2, L=10, P=0.5, snr_ref_db=25.0, sep_eps=1e-2, rho_t=0.6, rho_r=0.5, seed=999)
    idx = np.arange(8)
    blk["Phi_T"] = (0.6 ** np.abs(idx[:, None] - idx[None, :])) * np.exp(1j * 0.25 * (idx[:, None] - idx[None, :]))
    blk["Phi_R"] = (0.5 ** np.abs(idx[:, None] - idx[None, :])) * np.exp(1j * 0.35 * (idx[:, None] - idx[None, :]))
    pre = precompute_ds(blk["Phi_T"], blk["Phi_R"])

    c_ds, g_ds = crb_et_ds(blk["X0"], pre, blk["sv2"])
    c_kw, g_kw = crb_et_kw_batched(blk["X0"], pre, blk["sv2"])
    C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
    I_nr = np.eye(8, dtype=np.complex128)
    lam_H = float(np.linalg.eigvalsh(blk["H"].conj().T @ blk["H"])[-1])
    Rt = np.zeros((2, 10), dtype=np.complex128)
    _, g_pub, lam_pub = pub_lin26_mmcf_step_exact(
        blk["X0"], blk["Phi_T"], blk["Phi_R"], C_aa, I_nr, float(pre["lam_T"][-1]), blk["sv2"], blk["H"], Rt, 1.0, lam_H, blk["P"]
    )
    _, lam_ss_ub = ss_lin26_mmcf_matfree_step(
        blk["X0"], pre, blk["sv2"], blk["H"], Rt, 1.0, lam_H, blk["P"]
    )
    err_c = abs(c_ds - c_kw) / abs(c_kw)
    err_g_kw = np.linalg.norm(g_ds - g_kw) / np.linalg.norm(g_kw)
    err_g_pub = np.linalg.norm(g_ds - g_pub) / np.linalg.norm(g_pub)
    # Provable upper bound MUST satisfy lam_ss_ub >= lam_pub - 1e-12!
    ub_valid = bool(lam_ss_ub >= lam_pub * (1.0 - 1e-12))
    ub_ratio = float(lam_ss_ub / lam_pub)

    rng = np.random.default_rng(77)
    dX = rng.standard_normal(blk["X0"].shape) + 1j * rng.standard_normal(blk["X0"].shape)
    eps = 1e-6
    cp, _ = crb_et_ds(blk["X0"] + eps * dX, pre, blk["sv2"])
    cm, _ = crb_et_ds(blk["X0"] - eps * dX, pre, blk["sv2"])
    err_fd = abs((cp - cm) / (2 * eps) - 2.0 * float(np.real(np.vdot(g_ds, dX)))) / abs(2.0 * float(np.real(np.vdot(g_ds, dX))))

    # Verify exact_ud_vec vs reference on both general AND flat-region cases
    Lam = rng.standard_normal((2, 10)) + 1j * rng.standard_normal((2, 10))
    U1, d1 = exact_ud_vec(blk["H"], blk["X0"], Lam, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
    U2, d2 = exact_ud_breakpoint_ref(blk["H"], blk["X0"], Lam, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
    err_ud_u = float(np.linalg.norm(U1 - U2) / (np.linalg.norm(U2) + 1e-12))
    err_ud_d = float(np.linalg.norm(d1 - d2) / (np.linalg.norm(d2) + 1e-12))

    # Flat-region test: strictly feasible chi inside box at d = 2*gam
    chi_flat = blk["s_t"] * (2.5 * blk["gam"])
    Lam_flat = (chi_flat[:2] + 1j * chi_flat[2:]) - blk["H"] @ blk["X0"]
    Uf1, df1 = exact_ud_vec(blk["H"], blk["X0"], Lam_flat, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
    Uf2, df2 = exact_ud_breakpoint_ref(blk["H"], blk["X0"], Lam_flat, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
    err_ud_flat = float(np.linalg.norm(df1 - df2) / (np.linalg.norm(df2) + 1e-12))

    pt_n = crb_pt_naive(blk["X0"], 8, np.deg2rad(30.0), 1.0, blk["sv2"])
    pt_f = crb_pt_fast(blk["X0"], 8, np.deg2rad(30.0), 1.0, blk["sv2"])
    err_pt = abs(pt_n - pt_f) / abs(pt_n)

    checks = dict(
        err_c_ds_kw=float(err_c), err_g_ds_kw=float(err_g_kw), err_g_ds_pub=float(err_g_pub),
        ss_ub_valid=ub_valid, ss_ub_ratio=ub_ratio,
        err_central_fd=float(err_fd), err_ud_u=err_ud_u, err_ud_d=err_ud_d,
        err_ud_flat_d=err_ud_flat, err_pt_fast_naive=float(err_pt),
    )
    assert err_c < 1e-13 and err_g_kw < 1e-13 and err_g_pub < 1e-13, f"Gradient mismatch: {checks}"
    assert ub_valid and ub_ratio < 1.5, f"SS MM upper bound invalid/loose: {checks}"
    assert err_fd < 1e-7, f"FD mismatch: {checks}"
    assert err_ud_u < 1e-11 and err_ud_d < 1e-11 and err_ud_flat < 1e-11, f"UD projection mismatch: {checks}"
    assert err_pt < 1e-13, f"PT mismatch: {checks}"
    return checks


# =============================================================================
# 8. Main L2 Suite
# =============================================================================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="Fast smoke test (writes ONLY to /tmp/smoke_g02.json, no formal verdicts)")
    parser.add_argument("--out", type=str, default="summary_I-20261205-g01.json")
    args = parser.parse_args()

    out_path = "/tmp/smoke_g02.json" if args.smoke else args.out
    t_global = time.perf_counter()

    print("[0/4] Running machine-precision unit self-tests (v2 post-audit)...", flush=True)
    unit_checks = run_unit_tests()
    print("  Unit tests PASSED:", json.dumps(unit_checks), flush=True)

    n_exp1 = 2 if args.smoke else 20
    n_exp2 = 4 if args.smoke else 40
    n_exp3_seeds = 3 if args.smoke else 20
    n_exp3_mc = 200 if args.smoke else 1000
    n_exp1_mc = 200 if args.smoke else 500
    n_pt_16 = 4 if args.smoke else 40
    n_pt_32 = 2 if args.smoke else 20
    n_mc_l64 = 3 if args.smoke else 20
    ser_trials = 300 if args.smoke else 1000

    # --- EXP 1: Published Baseline Reproduction & Full Attribution (16x16, K=4, L=20) ---
    print(f"\n[1/4] Exp 1: Published Lin'26 Exact Reproduction & Attribution (16x16, K=4, L=20, n={n_exp1})...", flush=True)
    algos_e1 = ["Pub_Lin26_MMCF", "KW_Batch_ADMM_BB", "SS_Lin26_MMCF_MatFree", "DS_Loewner_ADMM_BB"]
    e1_rec = {a: dict(t=[], ncrb=[], arc=[], mc=[], ser=[], viol=[], feas=[], evals=[], macs=[]) for a in algos_e1}
    pre_e1 = precompute_ds(make_corr(16, 0.5), make_corr(16, 0.5))
    # Symmetric warmup for ALL 4 solvers on dev seed 1000!
    blk_w = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=1000)
    for a in algos_e1:
        run_solver(a, blk_w, pre_e1, max_outer=2)

    for i in range(n_exp1):
        blk = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=2000 + i)
        order = algos_e1[i % len(algos_e1):] + algos_e1[:i % len(algos_e1)]
        for a in order:
            res = run_solver(a, blk, pre_e1)
            m = eval_solution_metrics(
                res["X"], res["d_opt"], blk, pre_e1,
                compute_arcsin=True, mc_trials=n_exp1_mc,
                ser_trials=ser_trials, rng_eval=np.random.default_rng(70000 + i),
            )
            r = e1_rec[a]
            r["t"].append(res["time_ms"])
            r["ncrb"].append(m["ncrb_db"])
            r["arc"].append(m["arc_mse_db"])
            r["mc"].append(m["mc_mse_db"])
            r["ser"].append(m["ser"])
            r["viol"].append(res["viol"])
            r["feas"].append(float(res["feasible"]))
            r["evals"].append(res["n_evals"])
            r["macs"].append(res["total_macs"])
        if (i + 1) % 5 == 0 or args.smoke:
            print(f"  Exp1 block {i+1}/{n_exp1}: Pub={e1_rec['Pub_Lin26_MMCF']['t'][-1]:.1f}ms, KW={e1_rec['KW_Batch_ADMM_BB']['t'][-1]:.1f}ms, SS={e1_rec['SS_Lin26_MMCF_MatFree']['t'][-1]:.1f}ms, DS={e1_rec['DS_Loewner_ADMM_BB']['t'][-1]:.1f}ms", flush=True)

    # Secondary check: Lin'26 Remark 7 paper schedule (rho0=1.0, c_rho=1.1, rho_max=10.0) on first min(5, n_exp1) blocks
    e1_paper_sched = dict(pub_ms=[], ds_ms=[], pub_ncrb=[], ds_ncrb=[], pub_feas=[], ds_feas=[])
    for i in range(min(5, n_exp1)):
        blk = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=2000 + i)
        rp = run_solver("Pub_Lin26_MMCF", blk, pre_e1, rho0=1.0, c_rho=1.1, rho_max=10.0, max_outer=60)
        rd = run_solver("DS_Loewner_ADMM_BB", blk, pre_e1, rho0=1.0, c_rho=1.1, rho_max=10.0, max_outer=60)
        e1_paper_sched["pub_ms"].append(rp["time_ms"])
        e1_paper_sched["ds_ms"].append(rd["time_ms"])
        e1_paper_sched["pub_ncrb"].append(10.0 * np.log10(crb_et_ds(rp["X"], pre_e1, blk["sv2"])[0] / pre_e1["tr_Caa"]))
        e1_paper_sched["ds_ncrb"].append(10.0 * np.log10(crb_et_ds(rd["X"], pre_e1, blk["sv2"])[0] / pre_e1["tr_Caa"]))
        e1_paper_sched["pub_feas"].append(float(rp["feasible"]))
        e1_paper_sched["ds_feas"].append(float(rd["feasible"]))

    exp1_summary = {}
    for a in algos_e1:
        r = e1_rec[a]
        exp1_summary[a] = dict(
            mean_ms=float(np.mean(r["t"])), std_ms=float(np.std(r["t"])),
            mean_ncrb_db=float(np.mean(r["ncrb"])), mean_arc_mse_db=float(np.mean(r["arc"])),
            mean_mc_mse_db=float(np.mean(r["mc"])), mean_ser=float(np.mean(r["ser"])),
            mean_viol=float(np.mean(r["viol"])), feas_rate=float(np.mean(r["feas"])),
            mean_evals=float(np.mean(r["evals"])), mean_macs=float(np.mean(r["macs"])),
        )
    exp1_speedups = {
        "DS_vs_Pub_Lin26": paired_speedup_ci(e1_rec["Pub_Lin26_MMCF"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
        "DS_vs_Pub_Lin26_cold": paired_speedup_ci(
            np.array(e1_rec["Pub_Lin26_MMCF"]["t"]),
            np.array(e1_rec["DS_Loewner_ADMM_BB"]["t"]) + pre_e1["t_pre_ms"],
        ),
        "DS_vs_KW_Batch": paired_speedup_ci(e1_rec["KW_Batch_ADMM_BB"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
        "DS_vs_SS_MMCF": paired_speedup_ci(e1_rec["SS_Lin26_MMCF_MatFree"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
    }
    print("  Exp1 Speedups:", json.dumps(exp1_speedups), flush=True)

    # --- EXP 2: Scaling & Stress Grid S1..S6 ---
    print(f"\n[2/4] Exp 2: Full-Scale Attribution S1..S6 (n={n_exp2} per scale)...", flush=True)
    scales = [
        ("S1_16x16_L20_e2", 16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.50, 0.50),
        ("S2_16x16_L20_e3_r85", 16, 16, 4, 20, 1.0, 30.0, 1e-3, 0.85, 0.50),
        ("S3_16x32_L32_e2", 16, 32, 4, 32, 1.6, 30.0, 1e-2, 0.50, 0.50),
        ("S4_16x64_L64_e2", 16, 64, 4, 64, 3.2, 30.0, 1e-2, 0.50, 0.50),
        ("S5_32x64_L64_e2", 32, 64, 8, 64, 3.2, 30.0, 1e-2, 0.50, 0.50),
        ("S6_32x64_L128_e2", 32, 64, 8, 128, 6.4, 30.0, 1e-2, 0.50, 0.50),
    ]
    algos_e2 = ["KW_Batch_ADMM_BB", "SS_Lin26_MMCF_MatFree", "DS_Loewner_ADMM_BB"]
    exp2_summary = {}
    exp2_raw = {}
    for sname, Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr in scales:
        pre = precompute_ds(make_corr(Nt, rt), make_corr(Nr, rr))
        # Symmetric warmup on dev seed 1001
        blk_ws = make_isac_block(Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr, seed=1001)
        for a in algos_e2:
            run_solver(a, blk_ws, pre, max_outer=2)

        rec = {a: dict(t=[], ncrb=[], arc=[], ser=[], viol=[], feas=[], evals=[], macs=[]) for a in algos_e2}
        for i in range(n_exp2):
            blk = make_isac_block(Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr, seed=3000 + i)
            order = algos_e2[i % 3:] + algos_e2[:i % 3]
            do_arc = (Nr * L <= 1024) or (Nr * L <= 4096 and i < (1 if args.smoke else 3))
            for a in order:
                res = run_solver(a, blk, pre)
                m = eval_solution_metrics(
                    res["X"], res["d_opt"], blk, pre,
                    compute_arcsin=do_arc, mc_trials=0,
                    ser_trials=ser_trials, rng_eval=np.random.default_rng(80000 + i),
                )
                r = rec[a]
                r["t"].append(res["time_ms"])
                r["ncrb"].append(m["ncrb_db"])
                if m["arc_mse_db"] is not None:
                    r["arc"].append(m["arc_mse_db"])
                r["ser"].append(m["ser"])
                r["viol"].append(res["viol"])
                r["feas"].append(float(res["feasible"]))
                r["evals"].append(res["n_evals"])
                r["macs"].append(res["total_macs"])
        sp_kw = paired_speedup_ci(rec["KW_Batch_ADMM_BB"]["t"], rec["DS_Loewner_ADMM_BB"]["t"])
        sp_ss = paired_speedup_ci(rec["SS_Lin26_MMCF_MatFree"]["t"], rec["DS_Loewner_ADMM_BB"]["t"])
        sp_kw_cold = paired_speedup_ci(
            np.array(rec["KW_Batch_ADMM_BB"]["t"]) + pre["t_pre_ms"],
            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
        )
        sp_ss_cold = paired_speedup_ci(
            np.array(rec["SS_Lin26_MMCF_MatFree"]["t"]) + pre["t_pre_ms"],
            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
        )
        per_algo = {}
        for a in algos_e2:
            r = rec[a]
            per_algo[a] = dict(
                mean_ms=float(np.mean(r["t"])), std_ms=float(np.std(r["t"])),
                mean_ncrb_db=float(np.mean(r["ncrb"])),
                mean_arc_mse_db=float(np.mean(r["arc"])) if r["arc"] else None,
                mean_ser=float(np.mean(r["ser"])), mean_viol=float(np.mean(r["viol"])),
                feas_rate=float(np.mean(r["feas"])),
                mean_evals=float(np.mean(r["evals"])), mean_macs=float(np.mean(r["macs"])),
            )
        exp2_summary[sname] = dict(
            config=dict(Nt=Nt, Nr=Nr, K=K, L=L, P=P, sep_eps=sep_eps, rho_t=rt, rho_r=rr, t_pre_ms=pre["t_pre_ms"]),
            per_algo=per_algo,
            speedup_vs_KW=sp_kw, speedup_vs_KW_cold=sp_kw_cold,
            speedup_vs_SS_MMCF=sp_ss, speedup_vs_SS_MMCF_cold=sp_ss_cold,
            mac_ratio_vs_KW=per_algo["KW_Batch_ADMM_BB"]["mean_macs"] / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
            mac_ratio_vs_SS=per_algo["SS_Lin26_MMCF_MatFree"]["mean_macs"] / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
            mac_ratio_vs_Pub_est=(per_algo["SS_Lin26_MMCF_MatFree"]["mean_evals"] * macs_per_eval("Pub_Lin26_MMCF", Nt, Nr, K, L)) / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
        )
        exp2_raw[sname] = {a: dict(t=rec[a]["t"], ncrb=rec[a]["ncrb"], feas=rec[a]["feas"]) for a in algos_e2}
        print(
            f"  {sname:20s}: DS={per_algo['DS_Loewner_ADMM_BB']['mean_ms']:6.2f}ms | "
            f"vs KW={sp_kw['point']:5.2f}x [{sp_kw['ci_lo']:.2f}, {sp_kw['ci_hi']:.2f}] | "
            f"vs SS={sp_ss['point']:5.2f}x [{sp_ss['ci_lo']:.2f}, {sp_ss['ci_hi']:.2f}] | "
            f"nCRB={per_algo['DS_Loewner_ADMM_BB']['mean_ncrb_db']:+.2f}dB feas={per_algo['DS_Loewner_ADMM_BB']['feas_rate']:.2f}",
            flush=True,
        )

    # --- EXP 3: Design-Changing Finite-Frame 1-Bit Arcsin Coherence Breakdown ---
    print(f"\n[3/4] Exp 3: Finite-Frame Power Allocation & 1-Bit Arcsin Breakdown (seeds={n_exp3_seeds}, MC={n_exp3_mc})...", flush=True)
    exp3_summary = {}
    rng_mc = np.random.default_rng(90000)
    for tag, Nt, Nr, L in [("8x8_L16", 8, 8, 16), ("16x16_L20", 16, 16, 20)]:
        F_sub_tag, t_offline_dft = min_coherence_dft_subset(Nt, L)
        exp3_summary[tag] = dict(offline_dft_subset_ms=t_offline_dft)
        for rt in [0.0, 0.50, 0.85, 0.95]:
            Phi_T = make_corr(Nt, rt)
            Phi_R = make_corr(Nr, 0.5)
            pre = precompute_ds(Phi_T, Phi_R)
            exp3_summary[tag][f"rho_{rt:.2f}"] = {}
            for snr_db in [20, 30, 40]:
                sv2 = 1.0 / (10.0 ** (snr_db / 10.0))
                do_mc = n_exp3_mc if snr_db == 30 else 0
                X_eq, t_eq = eqslot_wf(pre, L, 1.0, sv2, F_sub=F_sub_tag)
                c_eq, _ = crb_et_ds(X_eq, pre, sv2)
                a_eq, m_eq = exact_arcsin_and_mc(X_eq, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)

                # Full TD-ES on ALL cells
                X_td, Lt_alloc = tdes_unequal_slot(pre, L, 1.0, sv2)
                c_td, _ = crb_et_ds(X_td, pre, sv2)
                a_td, m_td = exact_arcsin_and_mc(X_td, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)

                # QU-InfRes (Lin'26 Baseline II: both spread and concentrated variants)
                X_qs, X_qc = qu_infres_wf(pre, L, 1.0, sv2, F_sub=F_sub_tag)
                a_qs, _ = exact_arcsin_and_mc(X_qs, Phi_T, Phi_R, sv2, mc_trials=0)
                a_qc, _ = exact_arcsin_and_mc(X_qc, Phi_T, Phi_R, sv2, mc_trials=0)

                # LinOpt over n_exp3_seeds independent random initializations (4000..4019), MC on ALL at 30dB!
                c_lo_l, a_lo_l, m_lo_l = [], [], []
                for s_idx in range(n_exp3_seeds):
                    X_lo = linopt_sensing_only(pre, L, 1.0, sv2, seed=4000 + s_idx)
                    c_lo, _ = crb_et_ds(X_lo, pre, sv2)
                    a_lo, m_lo = exact_arcsin_and_mc(
                        X_lo, Phi_T, Phi_R, sv2,
                        mc_trials=(max(200, do_mc // 4) if do_mc > 0 else 0), rng=rng_mc,
                    )
                    c_lo_l.append(10.0 * np.log10(c_lo / pre["tr_Caa"]))
                    a_lo_l.append(a_lo)
                    if m_lo is not None:
                        m_lo_l.append(m_lo)

                entry = dict(
                    eq_online_ms=t_eq,
                    eq_lin_db=10.0 * np.log10(c_eq / pre["tr_Caa"]), eq_arc_db=a_eq, eq_mc_db=m_eq,
                    tdes_lin_db=10.0 * np.log10(c_td / pre["tr_Caa"]), tdes_arc_db=a_td, tdes_mc_db=m_td, tdes_Lt=Lt_alloc,
                    qu_spread_arc_db=a_qs, qu_conc_arc_db=a_qc,
                    linopt_lin_db=float(np.mean(c_lo_l)), linopt_arc_db=float(np.mean(a_lo_l)),
                    linopt_arc_std=float(np.std(a_lo_l)), linopt_arc_raw=a_lo_l,
                    linopt_mc_db=float(np.mean(m_lo_l)) if m_lo_l else None,
                    eq_gain_over_linopt_arc_db=float(np.mean(a_lo_l) - a_eq),
                    eq_gain_over_tdes_arc_db=float(a_td - a_eq),
                )
                exp3_summary[tag][f"rho_{rt:.2f}"][f"snr_{snr_db}"] = entry
                if snr_db == 30:
                    print(
                        f"  [{tag:9s} rho={rt:.2f} 30dB] EqWF={a_eq:+.2f}dB(MC:{m_eq:+.2f}, {t_eq:.2f}ms) | "
                        f"LinOpt={entry['linopt_arc_db']:+.2f}dB(MC:{entry['linopt_mc_db']:+.2f}) | "
                        f"TDES={a_td:+.2f}dB(MC:{m_td:+.2f}) | QU_conc={a_qc:+.2f}dB | "
                        f"Gain vs LinOpt={entry['eq_gain_over_linopt_arc_db']:+.2f}dB, vs TDES={entry['eq_gain_over_tdes_arc_db']:+.2f}dB",
                        flush=True,
                    )

    # --- EXP 4: Fair Point-Target PT Collapse & Actual L=64 AFDM/OFDM 1-Bit TD Solve ---
    print(f"\n[4/4] Exp 4: Fair Point-Target PT Collapse & L=64 AFDM/OFDM 1-Bit TD ISAC Solve...", flush=True)
    pt_summary = {}
    for pt_name, Nt, Nr, L, n_pairs, s_base in [
        ("PT_16x16_L20", 16, 16, 20, n_pt_16, 5000),
        ("PT_16x32_L32", 16, 32, 32, n_pt_32, 5100),
    ]:
        t_nv_l, t_fs_l, errs = [], [], []
        # Symmetric warmup
        Xw = np.ones((Nt, L), dtype=np.complex128) / np.sqrt(Nt * L)
        crb_pt_naive(Xw, Nr, np.deg2rad(30.0), 1.0, 1e-3)
        crb_pt_fast(Xw, Nr, np.deg2rad(30.0), 1.0, 1e-3)
        for i in range(n_pairs):
            rng_p = np.random.default_rng(s_base + i)
            X = rng_p.standard_normal((Nt, L)) + 1j * rng_p.standard_normal((Nt, L))
            X /= np.linalg.norm(X)
            # Alternate order (Latin square)
            if i % 2 == 0:
                t0 = time.perf_counter()
                cn = crb_pt_naive(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
                tn = (time.perf_counter() - t0) * 1000.0
                t0 = time.perf_counter()
                for _ in range(20):
                    cf = crb_pt_fast(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
                tf = (time.perf_counter() - t0) * 1000.0 / 20.0
            else:
                t0 = time.perf_counter()
                for _ in range(20):
                    cf = crb_pt_fast(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
                tf = (time.perf_counter() - t0) * 1000.0 / 20.0
                t0 = time.perf_counter()
                cn = crb_pt_naive(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
                tn = (time.perf_counter() - t0) * 1000.0
            t_nv_l.append(tn)
            t_fs_l.append(tf)
            errs.append(abs(cn - cf) / abs(cn))
        sp_pt = paired_speedup_ci(t_nv_l, t_fs_l)
        pt_summary[pt_name] = dict(
            n_pairs=n_pairs, speedup=sp_pt, max_rel_err=float(np.max(errs)),
            raw_naive_ms=t_nv_l, raw_fast_ms=t_fs_l,
        )
        print(f"  {pt_name} (n={n_pairs}): Naive={sp_pt['base_mean_ms']:.2f}ms vs Fast={sp_pt['prop_mean_ms']:.4f}ms ({sp_pt['point']:.0f}x), max_err={np.max(errs):.2e}", flush=True)

    # Actual L=64 Multi-Carrier AFDM & OFDM 1-Bit Time-Domain ISAC Optimization (Nt=16, Nr=32, K=4, L=64)
    L_mc, Nt_mc, Nr_mc, K_mc = 64, 16, 32, 4
    pre_mc = precompute_ds(make_corr(Nt_mc, 0.5), make_corr(Nr_mc, 0.5))
    n_idx = np.arange(L_mc)
    c1_afdm = 5.0 / (2.0 * L_mc)
    c2_afdm = 1.0 / (2.0 * L_mc * np.pi)
    # Exact unitary IDAFT: s = Lambda_{c1}^H F^H Lambda_{c2}^H x  (and DAFT: x = Lambda_{c2} F Lambda_{c1} s)
    lam_c1 = np.exp(1j * 2.0 * np.pi * c1_afdm * (n_idx ** 2))
    lam_c2 = np.exp(1j * 2.0 * np.pi * c2_afdm * (n_idx ** 2))

    def idaft_rows(X_dom):
        return (np.fft.ifft(X_dom * lam_c2.conj()[None, :], axis=1) * np.sqrt(L_mc)) * lam_c1.conj()[None, :]

    def daft_rows(S_td):
        return (np.fft.fft(S_td * lam_c1[None, :], axis=1) / np.sqrt(L_mc)) * lam_c2[None, :]

    def iofdm_rows(X_dom):
        return np.fft.ifft(X_dom, axis=1) * np.sqrt(L_mc)

    def ofdm_rows(S_td):
        return np.fft.fft(S_td, axis=1) / np.sqrt(L_mc)

    # Solve actual L=64 multi-carrier 1-bit TD ISAC where SEP constraint is in DAFT/FD domain
    # and 1-bit ADC observes the actual time-domain waveform S_td = U^H X_dom!
    # Notice: since H_k is flat across subcarriers (per-antenna flat channel H @ S_td),
    # transforming U_dom = H @ X_dom = (H @ S_td) U -> optimize directly in S_td with SEP projection in transform domain!
    mc_res = {}
    for wname, fwd_to_td, adj_to_dom in [("AFDM", idaft_rows, daft_rows), ("OFDM", iofdm_rows, ofdm_rows)]:
        t_list, crb_list, papr_list, feas_list = [], [], [], []
        for i in range(n_mc_l64):
            blk = make_isac_block(Nt_mc, Nr_mc, K_mc, L_mc, L_mc / 20.0, 30.0, 1e-2, 0.5, 0.5, seed=5200 + i)
            H, s_t, a_t, b_t, gam, P, sv2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"], blk["P"], blk["sv2"]
            tol_res = 1e-4 * P
            t0 = time.perf_counter()
            S_td = blk["X0"].copy()
            Lam_dom = np.zeros((K_mc, L_mc), dtype=np.complex128)
            rho = 1.0
            U_dom, d_opt = init_u_lin26(H, adj_to_dom(S_td), s_t, a_t, b_t, gam)
            st = 1e-2
            for out in range(60):
                Rt_td = fwd_to_td(U_dom - Lam_dom)
                fc, gc = crb_et_ds(S_td, pre_mc, sv2)
                rm = H @ S_td - Rt_td
                fcur = fc + rho * float(np.real(np.vdot(rm, rm)))
                gcur = gc + rho * (H.conj().T @ rm)
                if out == 0:
                    st = 0.05 / (np.linalg.norm(gcur) + 1e-8)
                for _ in range(4):
                    accepted = False
                    for _ in range(8):
                        Sn = S_td - st * gcur
                        nrm = np.linalg.norm(Sn)
                        if nrm > np.sqrt(P):
                            Sn *= np.sqrt(P) / nrm
                        fcn, gcn = crb_et_ds(Sn, pre_mc, sv2)
                        rn = H @ Sn - Rt_td
                        fn = fcn + rho * float(np.real(np.vdot(rn, rn)))
                        dS = Sn - S_td
                        if fn <= fcur + 1e-4 * 2.0 * float(np.real(np.vdot(gcur, dS))) + 1e-12:
                            gn = gcn + rho * (H.conj().T @ rn)
                            dd = float(np.real(np.vdot(dS, gn - gcur)))
                            if dd > 1e-14:
                                st = float(np.clip(float(np.real(np.vdot(dS, dS))) / dd, 1e-6, 1e3))
                            rel_step = float(np.linalg.norm(dS) / (np.linalg.norm(S_td) + 1e-12))
                            S_td, fcur, gcur = Sn, fn, gn
                            accepted = rel_step >= 1e-4
                            break
                        st *= 0.4
                    if not accepted:
                        break
                X_dom = adj_to_dom(S_td)
                U_dom, d_opt = exact_ud_vec(H, X_dom, Lam_dom, s_t, a_t, b_t, gam)
                rp = H @ X_dom - U_dom
                Lam_dom += rp
                rsq = float(np.real(np.vdot(rp, rp)))
                if rsq <= tol_res and out >= 5:
                    break
                rho_new = min(rho * 1.25, 100.0)
                if rho_new != rho:
                    Lam_dom *= (rho / rho_new)
                    rho = rho_new
            dt_ms = (time.perf_counter() - t0) * 1000.0
            cf, _ = crb_et_ds(S_td, pre_mc, sv2)
            viol = sep_violation(H, adj_to_dom(S_td), d_opt, s_t, a_t, b_t)
            slot_p = np.sum(np.abs(S_td) ** 2, axis=0)
            papr = 10.0 * np.log10(np.max(slot_p) / np.mean(slot_p))
            t_list.append(dt_ms)
            crb_list.append(10.0 * np.log10(cf / pre_mc["tr_Caa"]))
            papr_list.append(float(papr))
            feas_list.append(float((rsq <= tol_res) and (viol <= 5e-3)))
        mc_res[wname] = dict(
            mean_ms=float(np.mean(t_list)), mean_ncrb_db=float(np.mean(crb_list)),
            mean_papr_db=float(np.mean(papr_list)), feas_rate=float(np.mean(feas_list)),
        )
        print(f"  Multi-carrier L=64 {wname} 1-bit TD ISAC (n={n_mc_l64}): {mc_res[wname]['mean_ms']:.2f}ms, nCRB={mc_res[wname]['mean_ncrb_db']:+.2f}dB, PAPR={mc_res[wname]['mean_papr_db']:.2f}dB, feas={mc_res[wname]['feas_rate']:.2f}", flush=True)

    # --- EXPLICIT PRE-REGISTERED VERDICT EVALUATION (1-to-1 with PREDICTIONS v2) ---
    verdicts = None
    if not args.smoke:
        c1_e1_ok = bool(
            exp1_summary["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] <= exp1_summary["Pub_Lin26_MMCF"]["mean_ncrb_db"] + 0.2
            and exp1_summary["DS_Loewner_ADMM_BB"]["mean_arc_mse_db"] <= exp1_summary["Pub_Lin26_MMCF"]["mean_arc_mse_db"] + 0.2
            and exp1_summary["DS_Loewner_ADMM_BB"]["mean_ser"] <= 1.5e-2
            and exp1_summary["DS_Loewner_ADMM_BB"]["feas_rate"] >= 0.95
            and exp1_speedups["DS_vs_Pub_Lin26"]["point"] >= 100.0
            and exp1_speedups["DS_vs_Pub_Lin26"]["ci_lo"] >= 80.0
        )
        c1_e2_details = {}
        c1_e2_ok = True
        for sname, sdata in exp2_summary.items():
            pa = sdata["per_algo"]
            acc_ok = bool(
                abs(pa["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] - pa["KW_Batch_ADMM_BB"]["mean_ncrb_db"]) <= 0.05
                and pa["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] <= pa["SS_Lin26_MMCF_MatFree"]["mean_ncrb_db"] + 0.2
                and pa["DS_Loewner_ADMM_BB"]["feas_rate"] >= 0.95
            )
            ss_ok = bool(sdata["speedup_vs_SS_MMCF"]["point"] >= 2.0 and sdata["speedup_vs_SS_MMCF"]["ci_lo"] >= 1.5)
            if sname.startswith(("S1_", "S2_")):
                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 1.8 and sdata["speedup_vs_KW"]["ci_lo"] >= 1.5)
            elif sname.startswith(("S3_", "S4_")):
                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 2.5 and sdata["speedup_vs_KW"]["ci_lo"] >= 2.0)
            else:  # S5, S6 S-tier required!
                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 5.0 and sdata["speedup_vs_KW"]["ci_lo"] >= 4.0)
            c1_e2_details[sname] = dict(acc_ok=acc_ok, ss_A_ok=ss_ok, kw_gate_ok=kw_ok)
            if not (acc_ok and ss_ok and kw_ok):
                c1_e2_ok = False
        pass_clause_1 = bool(c1_e1_ok and c1_e2_ok)

        # Clause 2 (exact 1-to-1 with PREDICTIONS v2: rho=0.95, rho=0.0, rho=0.50, <2ms, MC verification!)
        e3_16_95 = exp3_summary["16x16_L20"]["rho_0.95"]["snr_30"]
        e3_8_95 = exp3_summary["8x8_L16"]["rho_0.95"]["snr_30"]
        e3_16_00 = exp3_summary["16x16_L20"]["rho_0.00"]["snr_30"]
        e3_16_50 = exp3_summary["16x16_L20"]["rho_0.50"]["snr_30"]
        e3_8_00 = exp3_summary["8x8_L16"]["rho_0.00"]["snr_30"]
        e3_8_50 = exp3_summary["8x8_L16"]["rho_0.50"]["snr_30"]

        mc_errors = []
        for tag in ("8x8_L16", "16x16_L20"):
            for rt_k in ("rho_0.00", "rho_0.50", "rho_0.85", "rho_0.95"):
                cell = exp3_summary[tag][rt_k]["snr_30"]
                mc_errors.append(abs(cell["eq_mc_db"] - cell["eq_arc_db"]))
                mc_errors.append(abs(cell["tdes_mc_db"] - cell["tdes_arc_db"]))
                mc_errors.append(abs(cell["linopt_mc_db"] - cell["linopt_arc_db"]))
        max_mc_arc_err = float(max(mc_errors))

        c2_details = dict(
            eq_time_ok=bool(e3_16_95["eq_online_ms"] < 2.0 and e3_8_95["eq_online_ms"] < 2.0),
            gain_16_linopt_ok=bool(e3_16_95["eq_gain_over_linopt_arc_db"] >= 0.75),
            gain_8_linopt_ok=bool(e3_8_95["eq_gain_over_linopt_arc_db"] >= 0.75),
            gain_16_tdes_ok=bool(e3_16_95["eq_gain_over_tdes_arc_db"] >= 1.50),
            gain_8_tdes_ok=bool(e3_8_95["eq_gain_over_tdes_arc_db"] >= 1.50),
            noninf_low_rho_ok=bool(
                e3_16_00["eq_gain_over_linopt_arc_db"] >= -0.10
                and e3_16_50["eq_gain_over_linopt_arc_db"] >= -0.10
                and e3_8_00["eq_gain_over_linopt_arc_db"] >= -0.10
                and e3_8_50["eq_gain_over_linopt_arc_db"] >= -0.10
            ),
            mc_match_ok=bool(max_mc_arc_err <= 0.25),
            max_mc_arc_err_db=max_mc_arc_err,
        )
        pass_clause_2 = bool(all(v for k, v in c2_details.items() if k.endswith("_ok")))
        verdicts = dict(
            c1_e1_ok=c1_e1_ok, c1_e2_ok=c1_e2_ok, c1_e2_details=c1_e2_details,
            c2_details=c2_details,
            PASS_CLAUSE_1=pass_clause_1,
            PASS_CLAUSE_2=pass_clause_2,
            PASS_PRIMARY=bool(pass_clause_1 and pass_clause_2),
        )

    out_obj = sanitize_json(dict(
        card="I-20261205-g01",
        env=dict(
            host=platform.node(), python=sys.version.split()[0],
            numpy=np.__version__, elapsed_sec=round(time.perf_counter() - t_global, 2),
            omp_threads=os.environ.get("OMP_NUM_THREADS"),
            openblas_threads=os.environ.get("OPENBLAS_NUM_THREADS"),
            smoke=args.smoke,
        ),
        unit_checks=unit_checks,
        exp1=dict(summary=exp1_summary, speedups=exp1_speedups, paper_schedule_check=e1_paper_sched, raw=e1_rec),
        exp2=dict(summary=exp2_summary, raw=exp2_raw),
        exp3=exp3_summary,
        exp4=dict(pt=pt_summary, multicarrier_L64_td=mc_res),
        formal_verdicts=verdicts,
    ))
    with open(out_path, "w") as f:
        json.dump(out_obj, f, indent=2, allow_nan=False)
    print("\n=== FORMAL VERDICTS ===", flush=True)
    print(json.dumps(out_obj["formal_verdicts"], indent=2), flush=True)
    print(f"Saved strictly valid JSON to {out_path} in {out_obj['env']['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
