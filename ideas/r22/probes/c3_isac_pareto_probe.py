"""
Probe: MIMO-ISAC Rate-Detection Pareto Frontier under Finite-(N_r, alpha) Neyman-Pearson Criterion
Exact Park-Shen (IEEE TSP 2026, Sec. V-A & VI-E) ISAC model:
  Sensing: H0: Y = X C0 + N,  H1: Y = X H + X C1 + N,  K0 = X R0 X^H + RN,  K1 = X RH1 X^H + RN
  Comm:    Yc = Hc X^H + Nc,  Rc(X) = log2 |I + (1/sigma_c^2) Hc X^H X Hc^H|  [bits/block]
  Constraint: Tr(X X^H) <= P_t

Compares on IDENTICAL (Rc, exact NP P_D) plane:
  1. KLD-ISAC (Park-Shen'26, maximizing (1-rho)*KLD(X) + rho*MI(X))
  2. Bhatt-ISAC (Naghsh'13, maximizing (1-rho)*Bhatt(X) + rho*MI(X))
  3. Chernoff-ISAC (maximizing (1-rho)*Chernoff(X) + rho*MI(X))
  4. LR-NP-ISAC (OURS: maximizing (1-rho)*(-log P_MD^LR(X)) + rho*MI(X) via exact IFT + Hellmann-Feynman!)
  5. Also checks Rank-1 Sensing + Comm vs Multi-Stream Sensing + Comm flip as function of P_t and target Rc!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.linalg import eigh, qr, svd, inv
from scipy.optimize import minimize, minimize_scalar
from ideas.r22.probes.c3_finite_np_rank_flip_probe import (
    lr_pd_and_logpmd, lr_pd_and_grad_gamma, geigs_from_X,
    exact_rank1_waveform, make_park_shen_regime, make_ula_clutter_regime
)
from ideas.r22.probes.c3_exact_flip_verification import exact_np_pd


def comm_mi_and_grad(X, Hc, sigma_c2):
    """
    I(X; Yc) = ln det(I + (1/sigma_c^2) Hc X^H X Hc^H)  [nats]
    Wait: Park-Shen eq (60) uses log |I + R_nc^{-1} Hc X^H X Hc^H|.
    Let A = I + (1/sigma_c^2) Hc X^H X Hc^H (Nc x Nc Hermitian PD).
    d(ln det A) / d(X*) = (1/sigma_c^2) X Hc^H A^{-1} Hc   (Wirtinger)
    Euclidean grad in (Re X, Im X) = 2 * (1/sigma_c^2) X Hc^H A^{-1} Hc.
    """
    HX = Hc @ X.conj().T  # Nc x T
    Nc = Hc.shape[0]
    A = np.eye(Nc, dtype=np.complex128) + (HX @ HX.conj().T) / sigma_c2
    A = 0.5 * (A + A.conj().T)
    sign, logdet = np.linalg.slogdet(A)
    Ainv_Hc = np.linalg.solve(A, Hc)  # Nc x Nt
    GX = (2.0 / sigma_c2) * (X @ (Hc.conj().T @ Ainv_Hc))
    return float(logdet), GX


def optimize_isac(sens_kind, weight_comm, P, R0, RH1, RN, Hc, sigma_c2, Nr, alpha, inits, maxiter=140):
    """Maximize sens_obj(X) + weight_comm * comm_mi(X) over ||X||_F = sqrt(P)."""
    T, Nt = inits[0].shape
    n = T * Nt

    def sens_fn(g):
        if sens_kind == "kld":
            return float(np.sum(np.log(g) + 1.0 / g - 1.0)), (1.0 / g - 1.0 / (g * g))
        elif sens_kind == "bhatt":
            return float(np.sum(np.log(0.5 * (g + 1.0)) - 0.5 * np.log(g))), (1.0 / (g + 1.0) - 0.5 / g)
        elif sens_kind == "chernoff":
            gc = np.maximum(g, 1.0 + 1e-12)
            res = minimize_scalar(
                lambda s: -np.sum(np.log((1.0 - s) * gc + s) - (1.0 - s) * np.log(gc)),
                bounds=(1e-6, 1.0 - 1e-6), method="bounded"
            )
            s = float(res.x)
            return float(-res.fun), (1.0 - s) / ((1.0 - s) * gc + s) - (1.0 - s) / gc
        elif sens_kind == "lr_np":
            pd, lpmd, grad_pd = lr_pd_and_grad_gamma(g, Nr, alpha)
            pmd = max(1.0 - pd, 1e-15)
            # Maximize -log P_MD (strictly monotone in P_D, smooth across all P_D in (0,1))
            return float(-lpmd), grad_pd / pmd
        raise ValueError(sens_kind)

    def unpack(z):
        X = (z[:n] + 1j * z[n:]).reshape(T, Nt)
        norm = np.linalg.norm(X)
        return X * (np.sqrt(P) / max(norm, 1e-15)), norm

    def fun_and_grad(z):
        X, norm = unpack(z)
        K0 = X @ R0 @ X.conj().T + RN
        K1 = X @ RH1 @ X.conj().T + RN
        K0 = 0.5 * (K0 + K0.conj().T)
        K1 = 0.5 * (K1 + K1.conj().T)
        g, U = eigh(K1, K0)
        g = np.maximum(np.real(g), 1.0)
        sv, dS_dg = sens_fn(g)
        M1 = (U * dS_dg[None, :]) @ U.conj().T
        M0 = (U * (dS_dg * g)[None, :]) @ U.conj().T
        GX = 2.0 * (M1 @ X @ RH1 - M0 @ X @ R0)
        val = sv
        if weight_comm > 0.0:
            mi, GX_c = comm_mi_and_grad(X, Hc, sigma_c2)
            val += weight_comm * mi
            GX += weight_comm * GX_c
        inner = float(np.real(np.vdot(X, GX)))
        GZ = (np.sqrt(P) / max(norm, 1e-15)) * (GX - (inner / P) * X)
        grad_z = np.concatenate([GZ.real.ravel(), GZ.imag.ravel()])
        return -val, -grad_z

    best_X, best_val = None, -np.inf
    for X0 in inits:
        z0 = np.concatenate([X0.real.ravel(), X0.imag.ravel()])
        res = minimize(fun_and_grad, z0, method="L-BFGS-B", jac=True,
                       options={"maxiter": maxiter, "ftol": 1e-12, "gtol": 1e-8})
        X_opt, _ = unpack(res.x)
        v = -float(res.fun)
        if v > best_val:
            best_val = v
            best_X = X_opt
    return best_X


def make_isac_inits(P, R0, RH1, RN, Hc, rng):
    T, Nt = RN.shape[0], R0.shape[0]
    d_RN, U_RN = eigh(RN)
    X_r1, _ = exact_rank1_waveform(P, R0, RH1, RN)
    # Comm water-filling SVD start
    _, _, Vh_c = svd(Hc, full_matrices=False)
    r_c = min(Hc.shape[0], T, Nt)
    X_comm = np.sqrt(P / r_c) * (U_RN[:, :r_c] @ Vh_c[:r_c, :])
    # Hybrid: 50% sensing R1 + 50% comm
    X_hyb = 0.7 * X_r1 + 0.7 * X_comm
    X_hyb *= np.sqrt(P) / np.linalg.norm(X_hyb)
    # Random full-rank start
    X_rand = rng.standard_normal((T, Nt)) + 1j * rng.standard_normal((T, Nt))
    X_rand *= np.sqrt(P) / np.linalg.norm(X_rand)
    return [X_r1, X_hyb, X_comm, X_rand]


def eval_pareto_at_rc(pts_rc, pts_pd, rc_targets):
    """Upper Pareto envelope of (rc, pd) evaluated by monotone interpolation at rc_targets."""
    # Sort by rc ascending, take suffix max of pd (Pareto frontier)
    order = np.argsort(pts_rc)
    rc = np.asarray(pts_rc)[order]
    pd = np.asarray(pts_pd)[order]
    # Suffix max ensures Pareto dominance
    for i in range(len(pd) - 2, -1, -1):
        pd[i] = max(pd[i], pd[i + 1])
    out = []
    for rt in rc_targets:
        if rt < rc[0] - 1e-6 or rt > rc[-1] + 1e-6:
            out.append(np.nan)
        else:
            out.append(float(np.interp(rt, rc, pd)))
    return out


if __name__ == "__main__":
    t0 = time.time()
    # Two realistic MIMO-ISAC setups:
    # Setup 1: Park-Shen'26 Sec VI-E style (Nt=8, Nr=4, Nc=4, T=12, alpha=1e-5, P=0 dB, comm_snr=10 dB)
    # Setup 2: Correlated ULA Sensing+Clutter + Rayleigh Comm (Nt=10, Nr=4, Nc=4, T=12, alpha=1e-5, P=4 dB, comm_snr=10 dB)
    for tag, (R0, RH1, RN), Nc, Nr, alpha, P_db, sigma_c2, seed in [
        ("ISAC_1_ParkShen(Nt=8,Nr=4,Nc=4,P=0dB,a=1e-5)",  make_park_shen_regime(8, 12, seed=202),       4, 4, 1e-5, 0.0, 0.1, 501),
        ("ISAC_2_ParkShen(Nt=8,Nr=2,Nc=4,P=2dB,a=1e-4)",  make_park_shen_regime(8, 12, seed=203),       4, 2, 1e-4, 2.0, 0.1, 502),
        ("ISAC_3_ULAClut(Nt=10,Nr=4,Nc=4,P=4.5dB,a=1e-5)", make_ula_clutter_regime(10, 12, 6.0, seed=101), 4, 4, 1e-5, 4.5, 0.1, 503),
    ]:
        rng = np.random.default_rng(seed)
        Nt = R0.shape[0]
        P = 10.0 ** (P_db / 10.0)
        # Communication channel Hc (Nc x Nt), partially correlated with target subspace + independent multipath
        Hc = (rng.standard_normal((Nc, Nt)) + 1j * rng.standard_normal((Nc, Nt))) / np.sqrt(2.0 * Nt)
        inits = make_isac_inits(P, R0, RH1, RN, Hc, rng)

        print(f"\n{'='*86}\n>>> {tag}\n{'='*86}")
        # Sweep trade-off weights for each method to trace full Pareto frontier!
        weights = [0.0, 0.01, 0.03, 0.08, 0.2, 0.5, 1.2, 3.0, 8.0, 25.0]
        frontiers = {}
        for kind in ["kld", "bhatt", "chernoff", "lr_np"]:
            rcs, pds, rks = [], [], []
            for w in weights:
                X = optimize_isac(kind, w, P, R0, RH1, RN, Hc, sigma_c2, Nr, alpha, inits, maxiter=120)
                mi_nats, _ = comm_mi_and_grad(X, Hc, sigma_c2)
                rc_bits = mi_nats / np.log(2.0)
                pd_lr, _, _ = lr_pd_and_logpmd(geigs_from_X(X, R0, RH1, RN), Nr, alpha)
                s = svd(X, compute_uv=False)
                rk = int(np.sum(s > 0.05 * s[0]))
                rcs.append(rc_bits); pds.append(pd_lr); rks.append(rk)
            frontiers[kind] = (rcs, pds, rks)

        # Evaluate ALL frontiers at identical communication rates Rc (bits/block)!
        rc_min = max(min(frontiers[k][0]) for k in frontiers)
        rc_max = min(max(frontiers[k][0]) for k in frontiers)
        rc_grid = np.linspace(rc_min, rc_max * 0.95, 7)
        print(f"  Exact-NP P_D at IDENTICAL Communication Rate Rc (bits/block):")
        print(f"  {'Rc(bits)':>9} | {'KLD-ISAC':>9} {'Bhat-ISAC':>9} {'Cher-ISAC':>9} {'LRNP-ISAC':>9} | {'vs KLD':>8} {'vs Cher':>8}")
        interp = {k: eval_pareto_at_rc(frontiers[k][0], frontiers[k][1], rc_grid) for k in frontiers}
        for i, rt in enumerate(rc_grid):
            pk, pb, pc, pl = interp["kld"][i], interp["bhatt"][i], interp["chernoff"][i], interp["lr_np"][i]
            print(f"  {rt:9.2f} | {pk:9.4f} {pb:9.4f} {pc:9.4f} {pl:9.4f} | {(pl-pk)*100:+7.2f}% {(pl-pc)*100:+7.2f}%")
        # Also print raw rank behavior at w=0 vs moderate w
        for k in ["kld", "lr_np"]:
            print(f"  {k:6s} raw (Rc, PD, rk): " + " | ".join(
                [f"({rc:.1f},{pd:.3f},r{rk})" for rc, pd, rk in zip(frontiers[k][0][::2], frontiers[k][1][::2], frontiers[k][2][::2])]
            ))
    print(f"\nElapsed: {time.time() - t0:.2f} s")
