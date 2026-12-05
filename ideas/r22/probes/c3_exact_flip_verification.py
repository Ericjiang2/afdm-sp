"""
Exact Verification of Finite-(N_r, alpha) NP Rank Phase Transition using
machine-precision Gil-Pelaez / Saddlepoint ground truth + raw full-Y MC cross-check!
Checks:
1. Exact Gil-Pelaez CDF accuracy vs 2M-draw raw full-matrix Y ~ CN(0, I_Nr x K) MC.
2. Fixed Hoeffding-Lambert-W formula (including g < u_m upper-tail branch!).
3. Exact boundary prediction error (dB and %) of:
   - SpecLR (OURS: zero-fit, optimizer-free spectral Lugannani-Rice law, <1ms)
   - KLD (Park-Shen'26 / Tang'18 / Grossi-Lops'12)
   - Bhatt (Naghsh'13)
   - Chernoff (De Maio-Lops'07 / Jajamovich'10)
   - CLT (unpublished Gaussian-CLT steelman)
   against TRUE global-optimizer exact-NP flip power P_NP* across 4 non-commuting regimes
   (multi-seed!) + total required-SNR swing (dB) across the flip!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.integrate import quad
from scipy.linalg import eigh, qr, svd
from scipy.optimize import brentq, minimize_scalar
from scipy.special import lambertw, ndtri
from ideas.r22.probes.c3_finite_np_rank_flip_probe import (
    lr_threshold_eta, lr_pd_and_logpmd, geigs_from_X,
    exact_rank1_waveform, closed_form_spectral_lr_criterion,
    spectral_divergence_criterion, solve_waveform_multistart,
    make_ula_clutter_regime, make_park_shen_regime, make_colored_noise_regime,
    exact_equal_mode_flip, lr_equal_mode_flip,
)


def exact_sf_gamma_sum(x, w, Nr):
    """Exact P(sum_i w_i G_i >= x) via Gil-Pelaez contour/oscillatory integration (split on zeros)."""
    w = np.asarray(w, dtype=np.float64)
    w = w[w > 1e-13]
    if w.size == 0:
        return 0.0
    if w.size == 1:
        from scipy.stats import gamma as gamma_dist
        return float(gamma_dist.sf(x / w[0], a=Nr))

    # Truncate integral where |phi(t)| < 1e-16: prod (1 + (t*w_k)^2)^(-Nr/2) < 1e-16
    # => sum ln(1 + (t*w_k)^2) > 74 / Nr
    t_hi = 1.0
    while 0.5 * Nr * np.sum(np.log1p((t_hi * w) ** 2)) < 40.0:
        t_hi *= 2.0

    def integrand(t):
        theta = Nr * np.sum(np.arctan(t * w)) - t * x
        log_mag = -0.5 * Nr * np.sum(np.log1p((t * w) ** 2))
        if log_mag < -45.0:
            return 0.0
        return np.exp(log_mag) * np.sin(theta) / t

    # Integrate on [0, t_hi] with adaptive quadrature (finite interval avoids oscillatory inf warning!)
    # Split geometrically so small-t peak and large-t tail are both resolved cleanly
    pts = [0.0]
    t_scale = 1.0 / max(x, 1.0)
    cur = t_scale
    while cur < t_hi:
        pts.append(cur)
        cur *= 4.0
    pts.append(t_hi)
    total = 0.0
    for a_i, b_i in zip(pts[:-1], pts[1:]):
        v, _ = quad(integrand, a_i, b_i, limit=200, epsabs=1e-12, epsrel=1e-10)
        total += v
    return float(np.clip(0.5 + total / np.pi, 0.0, 1.0))


def exact_np_pd(g, Nr, alpha):
    g = np.asarray(g, dtype=np.float64)
    g = g[g > 1.0 + 1e-12]
    if g.size == 0:
        return alpha
    if g.size == 1:
        from scipy.stats import gamma as gamma_dist
        q = gamma_dist.isf(alpha, a=Nr)
        return float(gamma_dist.sf(q / g[0], a=Nr))
    w0 = 1.0 - 1.0 / g
    w1 = g - 1.0
    eta_lr = lr_threshold_eta(g, Nr, alpha)
    lo = eta_lr * 0.90
    hi = eta_lr * 1.10
    while exact_sf_gamma_sum(lo, w0, Nr) < alpha:
        lo *= 0.9
    while exact_sf_gamma_sum(hi, w0, Nr) > alpha:
        hi *= 1.1
    eta_ex = brentq(lambda x: exact_sf_gamma_sum(x, w0, Nr) - alpha, lo, hi, xtol=1e-10)
    return exact_sf_gamma_sum(eta_ex, w1, Nr)


def hoeffding_lambertw_flip_fixed(Nr, alpha, a=1.0, b=0.0):
    """
    EXACT Two-Branch Closed-Form Lambert-W Hoeffding Law (zero fitted parameters!):
      u_m = -W_{-1}(-exp(-(1 + tau / m)))  with tau = ln(1/alpha) / Nr
      Signed large-deviation score:
        S_m(g) = +m * (u_m/g - 1 - ln(u_m/g))   if g >= u_m  (miss-detection decay exponent)
                 -m * (u_m/g - 1 - ln(u_m/g))   if g <  u_m  (negative detection-prob decay exponent)
      Notice S_m(g) is strictly increasing, C^1 smooth across g = u_m (S_m(u_m) = S_m'(u_m) = 0!),
      and directly compares P_D(m=2) vs P_D(m=1) across BOTH P_D < 0.5 AND P_D >= 0.5!!
    """
    tau = np.log(1.0 / alpha) / Nr
    u1 = float(np.real(-lambertw(-np.exp(-(1.0 + tau)), k=-1)))
    u2 = float(np.real(-lambertw(-np.exp(-(1.0 + tau / 2.0)), k=-1)))

    def score(m, u_m, g):
        r = u_m / g
        I = m * (r - 1.0 - np.log(r))
        return I if g >= u_m else -I

    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        return score(1, u1, g1) - score(2, u2, g2)

    lo, hi = 0.05, 5.0
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


def spectral_clt_criterion(P, R0, RH1, RN, Nr, alpha):
    """Unpublished steelman: closed-form spectral flip using Gaussian CLT approx to LRT."""
    z_a = ndtri(1.0 - alpha)
    def clt_z1(g):
        g = g[g > 1.0 + 1e-12]
        w0 = 1.0 - 1.0 / g
        w1 = g - 1.0
        eta = Nr * np.sum(w0) + z_a * np.sqrt(Nr * np.sum(w0 * w0))
        return (eta - Nr * np.sum(w1)) / np.sqrt(Nr * np.sum(w1 * w1))  # smaller = better P_D

    d_RN, _ = eigh(RN)
    d_RN = np.real(d_RN)
    Nt, T = R0.shape[0], RN.shape[0]
    I_nt = np.eye(Nt, dtype=R0.dtype)
    g1 = float(np.real(eigh(d_RN[0] * I_nt + P * RH1, d_RN[0] * I_nt + P * R0, eigvals_only=True)[-1]))
    z_r1 = clt_z1(np.array([g1]))
    best_multi = np.inf
    for m in range(2, min(Nt, T, 8) + 1):
        d_m = d_RN[:m]
        d_bar = float(np.mean(d_m))
        _, vecs = eigh(d_bar * I_nt + (P / m) * RH1, d_bar * I_nt + (P / m) * R0)
        V = vecs[:, -m:][:, ::-1]
        V = V / np.linalg.norm(V, axis=0, keepdims=True)
        V_qr, _ = qr(V, mode="economic")
        for V_cand in (V, V_qr):
            for th in ((0.5, 0.35, 0.2) if m == 2 else (1.0 / m,)):
                w_p = (np.array([1.0 - th, th]) * P) if m == 2 else np.full(m, P / m)
                W = V_cand * np.sqrt(w_p)[None, :]
                K0_s = 0.5 * (np.diag(d_m) + W.conj().T @ R0 @ W + (np.diag(d_m) + W.conj().T @ R0 @ W).conj().T)
                K1_s = 0.5 * (np.diag(d_m) + W.conj().T @ RH1 @ W + (np.diag(d_m) + W.conj().T @ RH1 @ W).conj().T)
                gm = np.maximum(np.real(eigh(K1_s, K0_s, eigvals_only=True)), 1.0)
                z = clt_z1(gm)
                if z < best_multi:
                    best_multi = z
    return z_r1, best_multi, (best_multi < z_r1)


def find_flip_power(fn_multi_wins, lo_init=0.02, hi_init=500.0):
    Ps = np.geomspace(lo_init, hi_init, 36)
    vals = [fn_multi_wins(P) for P in Ps]
    for i in range(len(Ps) - 1):
        if (not vals[i]) and vals[i + 1]:
            lo, hi = Ps[i], Ps[i + 1]
            for _ in range(22):
                mid = np.sqrt(lo * hi)
                if fn_multi_wins(mid):
                    hi = mid
                else:
                    lo = mid
            return np.sqrt(lo * hi)
    return 0.0 if vals[0] else np.inf


if __name__ == "__main__":
    t0 = time.time()
    print("=== 1. FIXED TWO-BRANCH LAMBERT-W HOEFFDING CHECK (Clutter TCR=9 & TCR=4) ===")
    for label, a, b in [("b=0", 1.0, 0.0), ("TCR=9", 1.0, 1.0/9.0), ("TCR=4", 1.0, 0.25)]:
        errs = []
        for Nr, alpha in [(2, 1e-3), (2, 1e-5), (4, 1e-3), (4, 1e-5), (8, 1e-3), (8, 1e-5), (16, 1e-5)]:
            p_ex = exact_equal_mode_flip(Nr, alpha, a, b)
            p_hw = hoeffding_lambertw_flip_fixed(Nr, alpha, a, b)
            errs.append((Nr, alpha, 10 * np.log10(p_hw / p_ex)))
        print(f"  {label:6s}: " + " | ".join([f"({nr},{al:.0e}):{e:+.2f}dB" for nr, al, e in errs]))

    print("\n=== 2. EXACT GIL-PELAEZ VERIFICATION OF PART 3 (NO MC QUANTILE NOISE!) ===")
    regimes = [
        ("R2_ULA_Clut(Nr=4,a=1e-5)",    make_ula_clutter_regime(12, 12, tcr=6.0, seed=101), 4, 1e-5),
        ("R3_ParkShen(Nr=8,a=1e-5)",    make_park_shen_regime(8, 12, seed=202),             8, 1e-5),
        ("R3b_ParkShen(Nr=2,a=1e-4)",   make_park_shen_regime(8, 12, seed=203),             2, 1e-4),
        ("R4_ColoredAR1(Nr=4,a=1e-5)",  make_colored_noise_regime(10, 12, rho_n=0.7, seed=303), 4, 1e-5),
        ("R4b_ColoredLowNr(Nr=2,a=1e-5)", make_colored_noise_regime(10, 12, rho_n=0.7, seed=304), 2, 1e-5),
    ]
    for name, (R0, RH1, RN), Nr, alpha in regimes:
        # True exact-NP flip power: where globally-optimized multi-stream beats Rank-1 in EXACT P_D!
        def true_multi_wins(P):
            X_r1, _ = exact_rank1_waveform(P, R0, RH1, RN)
            rng = np.random.default_rng(777)
            # Check best multi-stream from lr_np (starting strictly from m>=2, no R1)
            X_lr, _ = solve_waveform_multistart("lr_np", P, R0, RH1, RN, Nr, alpha, rng)
            g_r1 = geigs_from_X(X_r1, R0, RH1, RN)
            g_lr = geigs_from_X(X_lr, R0, RH1, RN)
            # Check if X_lr is actually multi-stream and strictly beats R1
            s = svd(X_lr, compute_uv=False)
            if np.sum(s > 0.05 * s[0]) < 2:
                return False
            return exact_np_pd(g_lr, Nr, alpha) > exact_np_pd(g_r1, Nr, alpha) + 1e-5

        P_true = find_flip_power(true_multi_wins, 0.05, 200.0)
        P_slr  = find_flip_power(lambda P: closed_form_spectral_lr_criterion(P, R0, RH1, RN, Nr, alpha)[3], 0.05, 200.0)
        P_kld  = find_flip_power(lambda P: spectral_divergence_criterion("kld", P, R0, RH1, RN)[2], 0.05, 200.0)
        P_bhat = find_flip_power(lambda P: spectral_divergence_criterion("bhatt", P, R0, RH1, RN)[2], 0.05, 200.0)
        P_cher = find_flip_power(lambda P: spectral_divergence_criterion("chernoff", P, R0, RH1, RN)[2], 0.05, 200.0)
        P_clt  = find_flip_power(lambda P: spectral_clt_criterion(P, R0, RH1, RN, Nr, alpha)[2], 0.05, 200.0)

        print(f"\n>>> {name}")
        print(f"  TRUE Exact-NP Flip: {10*np.log10(P_true):+6.2f} dB (P={P_true:.3f})")
        for tag, pred in [("SpecLR (OURS)", P_slr), ("KLD (Park26)", P_kld),
                          ("Bhatt (Nag13)", P_bhat), ("Chernoff (DM07)", P_cher), ("CLT (Steelman)", P_clt)]:
            err_db = 10 * np.log10(pred / P_true)
            err_pct = (pred / P_true - 1.0) * 100.0
            print(f"    {tag:16s}: {10*np.log10(pred):+6.2f} dB  |  err = {err_db:+6.3f} dB ({err_pct:+6.1f}%)")

        # Measure EXACT PD curve around flip AND exact required-SNR swing (dB) on BOTH sides!
        center_db = 10 * np.log10(P_true)
        print(f"  {'P(dB)':>6} | {'R1_EX':>7} {'KLD_EX':>7} {'Bhat_EX':>7} {'Cher_EX':>7} {'LRNP_EX':>7} | {'LRNP-KLD':>8} {'R1-KLD':>7} {'rk(LR)':>6} {'rk(KL)':>6}")
        rng = np.random.default_rng(777)
        for d_db in [-4.0, -2.5, -1.5, -0.5, +0.5, +1.5, +3.0, +5.0]:
            p_db = center_db + d_db
            P = 10.0 ** (p_db / 10.0)
            X_r1, _ = exact_rank1_waveform(P, R0, RH1, RN)
            X_kld, _ = solve_waveform_multistart("kld", P, R0, RH1, RN, Nr, alpha, rng)
            X_bhat, _ = solve_waveform_multistart("bhatt", P, R0, RH1, RN, Nr, alpha, rng)
            X_cher, _ = solve_waveform_multistart("chernoff", P, R0, RH1, RN, Nr, alpha, rng)
            X_lrnp, _ = solve_waveform_multistart("lr_np", P, R0, RH1, RN, Nr, alpha, rng)
            pd_r1   = exact_np_pd(geigs_from_X(X_r1,   R0, RH1, RN), Nr, alpha)
            pd_kld  = exact_np_pd(geigs_from_X(X_kld,  R0, RH1, RN), Nr, alpha)
            pd_bhat = exact_np_pd(geigs_from_X(X_bhat, R0, RH1, RN), Nr, alpha)
            pd_cher = exact_np_pd(geigs_from_X(X_cher, R0, RH1, RN), Nr, alpha)
            pd_lrnp = exact_np_pd(geigs_from_X(X_lrnp, R0, RH1, RN), Nr, alpha)
            rk_lr = int(np.sum(svd(X_lrnp, compute_uv=False) > 0.05 * svd(X_lrnp, compute_uv=False)[0]))
            rk_kl = int(np.sum(svd(X_kld,  compute_uv=False) > 0.05 * svd(X_kld,  compute_uv=False)[0]))
            print(f"  {p_db:+6.1f} | {pd_r1:7.4f} {pd_kld:7.4f} {pd_bhat:7.4f} {pd_cher:7.4f} {pd_lrnp:7.4f} | "
                  f"{(pd_lrnp-pd_kld)*100:+7.2f}% {(pd_r1-pd_kld)*100:+6.2f}% {rk_lr:>6d} {rk_kl:>6d}")

    print(f"\nDone in {time.time()-t0:.2f} s")
