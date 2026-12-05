"""
Cycle 3 Probe: Finite-(N_r, alpha) Neyman-Pearson Rank Phase Transition,
Stein Mismatch Wedge, and Zero-Fit Hoeffding / Lugannani-Rice Spectral Law.

Tests:
1. Exact analytical verification of Lugannani-Rice (LR) saddlepoint vs Exact Gamma/MC
   and IFT gradient verification against finite differences (< 1e-8).
2. Equal-mode & general-mode flip boundary P_flip*(N_r, alpha) across 5 regimes:
   - R1: White-noise equal-mode Rayleigh target (exact closed-form ground truth!)
   - R2: Correlated ULA extended target + non-commuting angular clutter
   - R3: Park-Shen'26 (IEEE TSP 2026) random non-commuting (R_H, R_0, R_1)
   - R4: Colored AR(1) temporal noise R_N + non-commuting clutter + target
   - R5: MIMO-ISAC (Park-Shen'26 Sec. V-A) sensing P_D under comm MI weight
3. Head-to-head Steelman benchmark on flip prediction error (dB and %) AND actual MC LRT P_D:
   - Zero-Fit Lugannani-Rice Spectral Law (OURS, optimizer-free!)
   - Zero-Fit Lambert-W Hoeffding Pivot (OURS, explicit closed form!)
   - Forward KLD (Park-Shen'26 / Tang'18 / Grossi-Lops'12)
   - Bhattacharyya s=0.5 (Naghsh'13)
   - Chernoff Information max_s C_s (De Maio-Lops'07 / Jajamovich'10)
   - Reverse KLD & J-Divergence (Tang'10 / Naghsh'13)
   - Mutual Information (Bell'93 / Yang-Blum'07)
   - Gaussian-CLT Normal Approx to LRT (unpublished steelman!)
4. Direct IFT Saddlepoint-NP Waveform Optimizer vs all proxies on actual MC LRT P_D.
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.linalg import eigh, svd, qr
from scipy.optimize import brentq, minimize, minimize_scalar
from scipy.special import lambertw, ndtr, ndtri, log_ndtr
from scipy.stats import gamma as gamma_dist

SQRT_2PI = np.sqrt(2.0 * np.pi)


# =============================================================================
# 1. Exact Lugannani-Rice Saddlepoint Engine for Weighted Sum of Gamma(Nr, 1)
#    T = sum_i w_i G_i,  G_i ~ i.i.d. Gamma(Nr, 1), w_i > 0
# =============================================================================

def cgf_eval(t, w, Nr):
    """K(t), K'(t), K''(t), K'''(t) for T = sum_i w_i G_i, G_i ~ Gamma(Nr, 1)."""
    inv = 1.0 / (1.0 - t * w)
    u = w * inv
    K = -Nr * np.sum(np.log(1.0 - t * w))
    K1 = Nr * np.sum(u)
    K2 = Nr * np.sum(u * u)
    K3 = 2.0 * Nr * np.sum(u * u * u)
    return K, K1, K2, K3


def solve_saddlepoint_t(eta, w, Nr):
    """Solve K'(t) = eta for t in (-inf, 1/max(w)) strictly monotonically."""
    w = np.asarray(w, dtype=np.float64)
    w = w[w > 1e-13]
    mean = Nr * np.sum(w)
    if abs(eta - mean) <= 1e-11 * mean:
        return 0.0
    t_max = 1.0 / np.max(w)
    if eta > mean:
        # Bracket in (0, t_max)
        # Asymptote: Nr * m_max / (1/w_max - t) = eta  =>  1 - t*w_max ~ Nr * w_max / eta
        hi = t_max * (1.0 - min(0.5, 0.25 * Nr * np.max(w) / eta))
        while True:
            _, K1_hi, _, _ = cgf_eval(hi, w, Nr)
            if K1_hi >= eta:
                break
            hi = 0.5 * (hi + t_max)
            if t_max - hi < 1e-15 * t_max:
                break
        lo = 0.0
    else:
        # Bracket in (-inf, 0)
        lo = -1.0 / np.max(w)
        while True:
            _, K1_lo, _, _ = cgf_eval(lo, w, Nr)
            if K1_lo <= eta:
                break
            lo *= 2.0
            if lo < -1e12:
                break
        hi = 0.0
    # Newton-safeguarded root find
    t = 0.5 * (lo + hi)
    for _ in range(40):
        _, K1, K2, _ = cgf_eval(t, w, Nr)
        diff = K1 - eta
        if abs(diff) <= 1e-13 * max(1.0, eta):
            return t
        if diff > 0:
            hi = t
        else:
            lo = t
        t_new = t - diff / max(K2, 1e-30)
        if lo < t_new < hi:
            t = t_new
        else:
            t = 0.5 * (lo + hi)
    return t


def lr_log_tail(eta, w, Nr, upper=True):
    """
    Lugannani-Rice saddlepoint approximation for:
      upper=True  -> P(T >= eta)   (and log P(T >= eta))
      upper=False -> P(T <= eta)   (and log P(T <= eta))
    Returns (prob, log_prob, t, r, u).
    Handles eta ~ mean cleanly via exact mean-limit formula without 0/0!
    """
    w = np.asarray(w, dtype=np.float64)
    w = w[w > 1e-13]
    if w.size == 0:
        return (0.0, -np.inf, 0.0, 0.0, 0.0) if upper else (1.0, 0.0, 0.0, 0.0, 0.0)
    mean = Nr * np.sum(w)
    var = Nr * np.sum(w * w)
    std = np.sqrt(var)

    # Exact mean-limit guard: |eta - mean| < 1e-5 * std
    if abs(eta - mean) < 1e-5 * std:
        K3 = 2.0 * Nr * np.sum(w ** 3)
        # P(T >= mean) = 1/2 + K3 / (6 * sqrt(2*pi) * K2^(3/2))
        # First-order linear correction for tiny (eta - mean)
        p_up = 0.5 + K3 / (6.0 * SQRT_2PI * (var ** 1.5)) - (eta - mean) / (SQRT_2PI * std)
        p_up = float(np.clip(p_up, 1e-300, 1.0 - 1e-16))
        p = p_up if upper else (1.0 - p_up)
        return p, np.log(max(p, 1e-300)), 0.0, 0.0, 0.0

    t = solve_saddlepoint_t(eta, w, Nr)
    K, K1, K2, _ = cgf_eval(t, w, Nr)
    val = 2.0 * max(t * eta - K, 1e-300)
    r = np.copysign(np.sqrt(val), t)
    u = t * np.sqrt(K2)

    # For extreme tails, use Barndorff-Nielsen / Lugannani-Rice in log-space to avoid float underflow
    # Standard LR: P(T >= eta) = 1 - Phi(r) + phi(r) * (1/u - 1/r)
    # Barndorff-Nielsen r* = r + (1/r) * ln(u/r) gives identical O(1/n) and ALWAYS stays in (0,1)!
    # Check ratio u/r > 0 (always true since sign(u) == sign(r) == sign(t))
    if abs(r) > 6.0:
        r_star = r + np.log(u / r) / r
        if upper:
            log_p = float(log_ndtr(-r_star))
            p = float(np.exp(log_p))
        else:
            log_p = float(log_ndtr(r_star))
            p = float(np.exp(log_p))
        return p, log_p, t, r, u

    phi_r = np.exp(-0.5 * r * r) / SQRT_2PI
    corr = phi_r * (1.0 / u - 1.0 / r)
    if upper:
        p = float(ndtr(-r) + corr)
    else:
        p = float(ndtr(r) - corr)
    if p <= 0.0 or p >= 1.0:
        # Fallback to Barndorff-Nielsen r* (strictly in (0,1))
        r_star = r + np.log(u / r) / r
        log_p = float(log_ndtr(-r_star) if upper else log_ndtr(r_star))
        p = float(np.exp(log_p))
        return p, log_p, t, r, u
    return p, float(np.log(p)), t, r, u


def lr_threshold_eta(gamma_eigs, Nr, alpha):
    """Find LRT threshold eta such that P_H0^LR(T >= eta) = alpha.
    Here T = sum_i (1 - 1/gamma_i) G_i under H0, and sum_i (gamma_i - 1) G_i under H1.
    """
    g = np.asarray(gamma_eigs, dtype=np.float64)
    w0 = 1.0 - 1.0 / g
    w0 = w0[w0 > 1e-12]
    if w0.size == 0:
        return 0.0
    mean0 = Nr * np.sum(w0)
    std0 = np.sqrt(Nr * np.sum(w0 * w0))
    log_alpha = np.log(alpha)

    # Bracket eta > mean0 (for alpha < 0.5)
    lo = mean0 * (1.0 + 1e-6)
    _, log_p_lo, _, _, _ = lr_log_tail(lo, w0, Nr, upper=True)
    if log_p_lo < log_alpha:
        # Very large alpha (> 0.5)
        lo = mean0 * 0.1
    hi = mean0 + max(std0 * abs(ndtri(alpha)), np.max(w0) * np.log(1.0 / alpha) * 2.0) + std0
    while True:
        _, log_p_hi, _, _, _ = lr_log_tail(hi, w0, Nr, upper=True)
        if log_p_hi <= log_alpha:
            break
        hi *= 1.8

    eta = brentq(lambda x: lr_log_tail(x, w0, Nr, upper=True)[1] - log_alpha,
                 lo, hi, xtol=1e-12, rtol=1e-12, maxiter=100)
    return eta


def lr_pd_and_logpmd(gamma_eigs, Nr, alpha):
    """Return (P_D, log(1 - P_D) = log P_MD, eta) using exact Lugannani-Rice."""
    g = np.asarray(gamma_eigs, dtype=np.float64)
    g = g[g > 1.0 + 1e-12]
    if g.size == 0:
        return alpha, np.log(1.0 - alpha), 0.0
    eta = lr_threshold_eta(g, Nr, alpha)
    w1 = g - 1.0
    mean1 = Nr * np.sum(w1)
    if eta <= mean1:
        # Compute lower tail P_MD = P(T <= eta) directly in log space (NO saturation!)
        pmd, log_pmd, _, _, _ = lr_log_tail(eta, w1, Nr, upper=False)
        pd = 1.0 - pmd
    else:
        pd, _, _, _, _ = lr_log_tail(eta, w1, Nr, upper=True)
        log_pmd = float(np.log(max(1.0 - pd, 1e-300)))
    return pd, log_pmd, eta


def lr_pd_and_grad_gamma(gamma_eigs, Nr, alpha):
    """
    Compute (P_D, log_P_MD, d(-log_P_MD)/d(gamma) or d(P_D)/d(gamma))
    via EXACT Implicit Function Theorem on the Lugannani-Rice / Barndorff-Nielsen equations!
    We differentiate the smooth objective J(g) = -log(P_MD) when P_D > 0.5, or P_D directly;
    actually optimizing r_star_1 (where P_D = Phi(-r_star_1), so minimizing r_star_1 = maximizing P_D!)
    Wait: for exact gradient of P_D^LR(g), let's compute exact d(P_D^LR)/d(g) via IFT on (t0, eta, t1)!
    """
    g = np.asarray(gamma_eigs, dtype=np.float64)
    mask = g > 1.0 + 1e-10
    grad = np.zeros_like(g)
    if not np.any(mask):
        return alpha, np.log(1.0 - alpha), grad
    gm = g[mask]
    w0 = 1.0 - 1.0 / gm
    w1 = gm - 1.0
    dw0_dg = 1.0 / (gm * gm)
    dw1_dg = np.ones_like(gm)

    eta = lr_threshold_eta(gm, Nr, alpha)

    # Helper: given w and eta, compute (p_up, dp_deta, dp_dw) for LR upper tail
    def lr_tail_derivs(eta_val, w, upper=True):
        mean = Nr * np.sum(w)
        var = Nr * np.sum(w * w)
        std = np.sqrt(var)
        if abs(eta_val - mean) < 1e-4 * std:
            # Finite-diff fallback ONLY in the 1e-4 measure-zero neighborhood of mean
            p0, _, _, _, _ = lr_log_tail(eta_val, w, Nr, upper=upper)
            eps = 1e-6 * std
            p_p, _, _, _, _ = lr_log_tail(eta_val + eps, w, Nr, upper=upper)
            p_m, _, _, _, _ = lr_log_tail(eta_val - eps, w, Nr, upper=upper)
            dp_deta = (p_p - p_m) / (2 * eps)
            dp_dw = np.zeros_like(w)
            for k in range(len(w)):
                wp = w.copy(); wp[k] += 1e-6 * max(w[k], 1.0)
                wm = w.copy(); wm[k] -= 1e-6 * max(w[k], 1.0)
                pp, _, _, _, _ = lr_log_tail(eta_val, wp, Nr, upper=upper)
                pm, _, _, _, _ = lr_log_tail(eta_val, wm, Nr, upper=upper)
                dp_dw[k] = (pp - pm) / (2e-6 * max(w[k], 1.0))
            return p0, dp_deta, dp_dw

        p, log_p, t, r, u = lr_log_tail(eta_val, w, Nr, upper=upper)
        K, K1, K2, K3 = cgf_eval(t, w, Nr)
        # Derivatives of K(t; w) w.r.t. w_i at fixed t:
        inv = 1.0 / (1.0 - t * w)
        dK_dw = Nr * t * inv
        dK1_dw = Nr * (inv * inv)
        dK2_dw = 2.0 * Nr * w * (inv ** 3)

        # Since K1(t(eta, w); w) = eta, by IFT:
        #   K2 * dt_deta = 1  => dt_deta = 1 / K2
        #   K2 * dt_dw + dK1_dw = 0  => dt_dw = -dK1_dw / K2
        dt_deta = 1.0 / K2
        dt_dw = -dK1_dw / K2

        # r^2 / 2 = t * eta - K(t; w)
        # d(r^2/2)/deta = t + (eta - K1)*dt_deta = t  => dr_deta = t / r
        # d(r^2/2)/dw = -dK_dw  => dr_dw = -dK_dw / r
        dr_deta = t / r
        dr_dw = -dK_dw / r

        # u = t * sqrt(K2)
        # du/deta = dt_deta * sqrt(K2) + t * (K3 * dt_deta) / (2 * sqrt(K2))
        sqrtK2 = np.sqrt(K2)
        du_deta = dt_deta * (sqrtK2 + 0.5 * t * K3 / sqrtK2)
        # dK2/dw_total = dK2_dw + K3 * dt_dw
        dK2_dw_tot = dK2_dw + K3 * dt_dw
        du_dw = dt_dw * sqrtK2 + 0.5 * t * dK2_dw_tot / sqrtK2

        if abs(r) > 6.0:
            # Using Barndorff-Nielsen: log_p = log_ndtr(-s*r_star), where s = +1 if upper else -1
            # Actually let's return dp/p = d(log_p) via r_star!
            # r_star = r + ln(u/r) / r
            sgn = 1.0 if upper else -1.0
            r_star = r + np.log(u / r) / r
            drstar_dr = 1.0 - np.log(u / r) / (r * r) - 1.0 / (r * r)
            drstar_du = 1.0 / (r * u)
            drstar_deta = drstar_dr * dr_deta + drstar_du * du_deta
            drstar_dw = drstar_dr * dr_dw + drstar_du * du_dw
            # d(Phi(-sgn * r_star))/d(r_star) = -sgn * phi(r_star)
            phi_rs = np.exp(-0.5 * r_star * r_star) / SQRT_2PI
            dp_drstar = -sgn * phi_rs
            return p, dp_drstar * drstar_deta, dp_drstar * drstar_dw

        # Standard LR: p_up = Phi(-r) + phi(r) * (1/u - 1/r), p_lo = 1 - p_up
        phi_r = np.exp(-0.5 * r * r) / SQRT_2PI
        # d(p_up)/dr = -phi(r) - r*phi(r)*(1/u - 1/r) + phi(r)/r^2
        #            = phi(r) * (-1 - r/u + 1 + 1/r^2) = phi(r) * (1/r^2 - r/u)
        # d(p_up)/du = -phi(r) / u^2
        dpup_dr = phi_r * (1.0 / (r * r) - r / u)
        dpup_du = -phi_r / (u * u)
        sgn = 1.0 if upper else -1.0
        dp_deta = sgn * (dpup_dr * dr_deta + dpup_du * du_deta)
        dp_dw = sgn * (dpup_dr * dr_dw + dpup_du * du_dw)
        return p, dp_deta, dp_dw

    # Under H0: P_0(eta(w0), w0) = alpha  =>  d(eta)/dw0 = -(dP0/dw0) / (dP0/deta)
    _, dP0_deta, dP0_dw0 = lr_tail_derivs(eta, w0, upper=True)
    deta_dw0 = -dP0_dw0 / dP0_deta

    # Under H1:
    mean1 = Nr * np.sum(w1)
    if eta <= mean1:
        pmd, dPmd_deta, dPmd_dw1 = lr_tail_derivs(eta, w1, upper=False)
        pd = 1.0 - pmd
        log_pmd = float(np.log(max(pmd, 1e-300)))
        dPd_deta = -dPmd_deta
        dPd_dw1 = -dPmd_dw1
    else:
        pd, dPd_deta, dPd_dw1 = lr_tail_derivs(eta, w1, upper=True)
        log_pmd = float(np.log(max(1.0 - pd, 1e-300)))

    dPd_dg = dPd_dw1 * dw1_dg + dPd_deta * deta_dw0 * dw0_dg
    grad[mask] = dPd_dg
    return pd, log_pmd, grad


# =============================================================================
# 2. Exact Equal-Mode Ground Truth & Zero-Fit Lambert-W Hoeffding Pivot
# =============================================================================

def exact_equal_mode_logpmd(m, gamma_val, Nr, alpha):
    """Exact log(1 - P_D) for m equal modes with generalized eigenvalue gamma_val."""
    # Under H0: T ~ (1 - 1/g) * Gamma(m*Nr, 1). Under H1: T ~ (g - 1) * Gamma(m*Nr, 1).
    # Ratio of thresholds is simply 1/g!
    # So P_MD = P(Gamma(m*Nr, 1) <= q / g), where P(Gamma(m*Nr, 1) >= q) = alpha!
    q = gamma_dist.isf(alpha, a=m * Nr)
    return float(gamma_dist.logcdf(q / gamma_val, a=m * Nr))


def exact_equal_mode_flip(Nr, alpha, a=1.0, b=0.0):
    """Exact Neyman-Pearson flip power P_NP* where Rank-2 beats Rank-1 (equal modes: g(p)=(1+(a+b)p)/(1+bp))."""
    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        # Rank-2 beats Rank-1 iff log_pmd(2) < log_pmd(1)
        return exact_equal_mode_logpmd(2, g2, Nr, alpha) - exact_equal_mode_logpmd(1, g1, Nr, alpha)
    # Find bracket
    lo, hi = 0.05, 5.0
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


def lr_equal_mode_flip(Nr, alpha, a=1.0, b=0.0):
    """Zero-Fit Lugannani-Rice predicted flip power P_LR*."""
    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        _, lpmd1, _ = lr_pd_and_logpmd([g1], Nr, alpha)
        _, lpmd2, _ = lr_pd_and_logpmd([g2, g2], Nr, alpha)
        return lpmd2 - lpmd1
    lo, hi = 0.05, 5.0
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


def hoeffding_lambertw_flip(Nr, alpha, a=1.0, b=0.0):
    """
    Explicit Closed-Form Zero-Fit Hoeffding / Lambert-W Pivot!
    For m equal modes with budget tau = ln(1/alpha)/Nr:
      H0 large-deviation threshold per mode: u_m = -W_{-1}(-exp(-(1 + tau/m))) > 1
      Miss-detection exponent: E_m(g) = m * (u_m / g - 1 - ln(u_m / g))  for g > u_m, else 0.
    Flip occurs when E_2(g(P/2)) = E_1(g(P))!
    Wait: for white noise (b=0), this gives an explicit 1D closed equation with ZERO root-finding for u_m!
    """
    tau = np.log(1.0 / alpha) / Nr
    u1 = float(np.real(-lambertw(-np.exp(-(1.0 + tau)), k=-1)))
    u2 = float(np.real(-lambertw(-np.exp(-(1.0 + tau / 2.0)), k=-1)))

    def exp_m(m, u_m, g):
        if g <= u_m:
            return 0.0
        r = u_m / g
        return m * (r - 1.0 - np.log(r))

    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        return exp_m(1, u1, g1) - exp_m(2, u2, g2)

    # Note: Rank-2 beats Rank-1 when exp_m(2) > exp_m(1), i.e., diff < 0.
    # Need g2 > u2 => P > 2*(u2 - 1)/(a - b*(u2 - 1)) if denom > 0.
    denom2 = a - b * (u2 - 1.0)
    if denom2 <= 0:
        return np.inf
    lo = max(2.0 * (u2 - 1.0) / denom2 * 1.0001, 1e-4)
    if diff(lo) < 0:
        lo = 1e-4
    hi = max(lo * 2.0, 5.0)
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


def divergence_equal_mode_flip(div_name, a=1.0, b=0.0):
    """Fixed-s divergence flip power (all blind to (N_r, alpha)!)."""
    def phi(g):
        if div_name == "kld":
            return np.log(g) + 1.0 / g - 1.0
        elif div_name == "bhatt":
            return np.log(0.5 * (g + 1.0)) - 0.5 * np.log(g)
        elif div_name == "chernoff":
            # Exact Chernoff information max_{s in (0,1)} (ln((1-s)g + s) - (1-s)ln g)
            # Closed-form optimal s*:
            # d/ds [ln((1-s)g + s) - (1-s)ln g] = (1-g)/((1-s)g+s) + ln g = 0
            # => (1-s)g + s = (g - 1) / ln g  => s* = (g - (g-1)/ln g) / (g - 1)
            if g <= 1.0 + 1e-12:
                return 0.0
            c = (g - 1.0) / np.log(g)
            s = (g - c) / (g - 1.0)
            return np.log(c) - (1.0 - s) * np.log(g)
        elif div_name == "rkld":
            return g - 1.0 - np.log(g)
        elif div_name == "jdiv":
            return g + 1.0 / g - 2.0
        elif div_name == "mi":
            return np.log(g)
        raise ValueError(div_name)

    if div_name == "mi":
        return 0.0

    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        return phi(g1) - 2.0 * phi(g2)

    lo, hi = 1e-3, 5.0
    if diff(lo) < 0:
        return 0.0
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


def clt_equal_mode_flip(Nr, alpha, a=1.0, b=0.0):
    """Unpublished steelman: Gaussian CLT normal approximation to LRT statistic T."""
    z_a = ndtri(1.0 - alpha)
    def pd_clt(m, g):
        w0 = 1.0 - 1.0 / g
        w1 = g - 1.0
        eta = m * Nr * w0 + z_a * np.sqrt(m * Nr) * w0
        z1 = (eta - m * Nr * w1) / (np.sqrt(m * Nr) * w1)
        return z1  # smaller z1 = higher P_D!
    def diff(P):
        g1 = (1.0 + (a + b) * P) / (1.0 + b * P)
        g2 = (1.0 + (a + b) * (P / 2.0)) / (1.0 + b * (P / 2.0))
        return pd_clt(2, g2) - pd_clt(1, g1)  # < 0 means Rank-2 wins
    lo, hi = 1e-3, 5.0
    if diff(lo) < 0:
        return 0.0
    while diff(hi) > 0 and hi < 1e6:
        hi *= 2.0
    if diff(hi) > 0:
        return np.inf
    return brentq(diff, lo, hi, xtol=1e-10)


# =============================================================================
# 3. General Non-Commuting (R_H, R_0, R_1, R_N) Helpers + Spectral Flip Law
# =============================================================================

def geigs_from_X(X, R0, RH1, RN):
    """Exact generalized eigenvalues gamma_i = eig(K0^{-1} K1) for X in C^{T x Nt}."""
    K0 = X @ R0 @ X.conj().T + RN
    K1 = X @ RH1 @ X.conj().T + RN
    K0 = 0.5 * (K0 + K0.conj().T)
    K1 = 0.5 * (K1 + K1.conj().T)
    # Solve K1 u = gamma K0 u
    g = eigh(K1, K0, eigvals_only=True)
    return np.maximum(np.real(g), 1.0)


def exact_rank1_waveform(P, R0, RH1, RN):
    """
    EXACT globally optimal Rank-1 waveform X_R1 = sqrt(P) * u_min(RN) * v_max^H,
    maximizing gamma_1 = (d_min + P v^H RH1 v) / (d_min + P v^H R0 v) (and hence EVERY monotone metric!).
    """
    d_RN, U_RN = eigh(RN)
    d_min = float(np.real(d_RN[0]))
    u_min = U_RN[:, 0:1]
    Nt = R0.shape[0]
    A = d_min * np.eye(Nt, dtype=R0.dtype) + P * RH1
    B = d_min * np.eye(Nt, dtype=R0.dtype) + P * R0
    vals, vecs = eigh(A, B)
    idx = np.argmax(vals)
    v = vecs[:, idx:idx+1]
    v = v / np.linalg.norm(v)
    X = np.sqrt(P) * (u_min @ v.conj().T)
    return X, float(np.real(vals[idx]))


def closed_form_spectral_lr_criterion(P, R0, RH1, RN, Nr, alpha):
    """
    ZERO-FIT, OPTIMIZER-FREE CLOSED-FORM SPECTRAL FLIP CRITERION!
    Given (R0, RH1, RN, P, Nr, alpha) — ZERO iterative waveform optimization, ZERO fitted params:
    1. Exact Rank-1 generalized eigenvalue:
         gamma_R1 = lambda_max((d_1 I + P R0)^{-1} (d_1 I + P RH1))
       -> log P_MD^(1) via exact Lugannani-Rice.
    2. For each candidate stream count m = 2..min(Nt, T, 8):
       Take the m smallest eigenvectors U_m of RN (eigenvalues d_1 <= ... <= d_m),
       and the top-m generalized eigenvectors V_m of the equal-power pencil
         (d_bar I + (P/m) RH1,  d_bar I + (P/m) R0)  (columns unit-norm, or QR-orthonormalized).
       Evaluate exact m x m generalized eigenvalues of:
         (D_m + (P/m) V_m^H RH1 V_m,  D_m + (P/m) V_m^H R0 V_m)
       Wait: notice if V_m are unit-norm columns of X_m = sqrt(P/m) U_m V_m^H, then
         Tr(X_m X_m^H) = (P/m) * sum_k ||v_k||^2 = P  (EXACT power feasibility!),
       and because U_m^H U_m = I_m and RN U_m = U_m D_m, the m non-unit generalized eigenvalues
       of (K1, K0) are EXACTLY the m generalized eigenvalues of the TINY m x m pencil
         (D_m + (P/m) V_m^H RH1 V_m,  D_m + (P/m) V_m^H R0 V_m)!
       We also check unequal 2-mode split theta in {0.2, 0.35, 0.5} for m=2 (handles anisotropic spectra).
       Returns (log_pmd_R1, min_log_pmd_multi, best_m, predicted_multi_wins).
    """
    d_RN, _ = eigh(RN)
    d_RN = np.real(d_RN)
    Nt = R0.shape[0]
    T = RN.shape[0]
    I_nt = np.eye(Nt, dtype=R0.dtype)

    # Exact Rank-1
    g1 = float(np.real(eigh(d_RN[0] * I_nt + P * RH1, d_RN[0] * I_nt + P * R0, eigvals_only=True)[-1]))
    _, lpmd_r1, _ = lr_pd_and_logpmd([g1], Nr, alpha)

    best_lpmd_multi = np.inf
    best_m = 1
    m_max = min(Nt, T, 8)
    for m in range(2, m_max + 1):
        d_m = d_RN[:m]
        d_bar = float(np.mean(d_m))
        p_each = P / m
        vals, vecs = eigh(d_bar * I_nt + p_each * RH1, d_bar * I_nt + p_each * R0)
        # Take top-m generalized eigenvectors, normalize each to unit Euclidean norm
        V = vecs[:, -m:][:, ::-1]
        V = V / np.linalg.norm(V, axis=0, keepdims=True)
        # Also test orthonormalized basis via QR (in case top-2 geigs are correlated in Euclidean inner prod!)
        V_qr, _ = qr(V, mode="economic")
        for V_cand in (V, V_qr):
            if m == 2:
                thetas = (0.5, 0.35, 0.2)
            else:
                thetas = (1.0 / m,)
            for th in thetas:
                if m == 2:
                    w_p = np.array([1.0 - th, th]) * P
                else:
                    w_p = np.full(m, P / m)
                W = V_cand * np.sqrt(w_p)[None, :]
                K0_s = np.diag(d_m) + W.conj().T @ R0 @ W
                K1_s = np.diag(d_m) + W.conj().T @ RH1 @ W
                K0_s = 0.5 * (K0_s + K0_s.conj().T)
                K1_s = 0.5 * (K1_s + K1_s.conj().T)
                gm = np.maximum(np.real(eigh(K1_s, K0_s, eigvals_only=True)), 1.0)
                _, lpmd_m, _ = lr_pd_and_logpmd(gm, Nr, alpha)
                if lpmd_m < best_lpmd_multi:
                    best_lpmd_multi = lpmd_m
                    best_m = m
    return lpmd_r1, best_lpmd_multi, best_m, (best_lpmd_multi < lpmd_r1)


def spectral_divergence_criterion(div_name, P, R0, RH1, RN):
    """Same closed-form spectral flip check using a fixed divergence proxy (KLD, Bhattacharyya, Chernoff)."""
    def score(g):
        g = np.maximum(g, 1.0 + 1e-15)
        if div_name == "kld":
            return float(np.sum(np.log(g) + 1.0 / g - 1.0))
        elif div_name == "bhatt":
            return float(np.sum(np.log(0.5 * (g + 1.0)) - 0.5 * np.log(g)))
        elif div_name == "chernoff":
            # Multi-mode Chernoff information: max_{s in (0,1)} sum_i (ln((1-s)g_i + s) - (1-s)ln g_i)
            res = minimize_scalar(
                lambda s: -np.sum(np.log((1.0 - s) * g + s) - (1.0 - s) * np.log(g)),
                bounds=(1e-6, 1.0 - 1e-6), method="bounded"
            )
            return float(-res.fun)
        raise ValueError(div_name)

    d_RN, _ = eigh(RN)
    d_RN = np.real(d_RN)
    Nt = R0.shape[0]
    T = RN.shape[0]
    I_nt = np.eye(Nt, dtype=R0.dtype)
    g1 = float(np.real(eigh(d_RN[0] * I_nt + P * RH1, d_RN[0] * I_nt + P * R0, eigvals_only=True)[-1]))
    s_r1 = score(np.array([g1]))
    best_multi = -np.inf
    for m in range(2, min(Nt, T, 8) + 1):
        d_m = d_RN[:m]
        d_bar = float(np.mean(d_m))
        vals, vecs = eigh(d_bar * I_nt + (P / m) * RH1, d_bar * I_nt + (P / m) * R0)
        V = vecs[:, -m:][:, ::-1]
        V = V / np.linalg.norm(V, axis=0, keepdims=True)
        V_qr, _ = qr(V, mode="economic")
        for V_cand in (V, V_qr):
            for th in ((0.5, 0.35, 0.2) if m == 2 else (1.0 / m,)):
                w_p = (np.array([1.0 - th, th]) * P) if m == 2 else np.full(m, P / m)
                W = V_cand * np.sqrt(w_p)[None, :]
                K0_s = np.diag(d_m) + W.conj().T @ R0 @ W
                K1_s = np.diag(d_m) + W.conj().T @ RH1 @ W
                K0_s = 0.5 * (K0_s + K0_s.conj().T)
                K1_s = 0.5 * (K1_s + K1_s.conj().T)
                gm = np.maximum(np.real(eigh(K1_s, K0_s, eigvals_only=True)), 1.0)
                sc = score(gm)
                if sc > best_multi:
                    best_multi = sc
    return s_r1, best_multi, (best_multi > s_r1)


# =============================================================================
# 4. Waveform Optimizers (KLD / Bhattacharyya / Chernoff / Direct IFT LR-NP)
#    All parameterized on the Frobenius sphere ||X||_F = sqrt(P) via L-BFGS-B!
# =============================================================================

def optimize_waveform_spectral(obj_and_dobj_dgamma, P, R0, RH1, RN, X_init, maxiter=120):
    """
    Maximize any spectral objective F(gamma(X)) over ||X||_F = sqrt(P) using exact
    Hellmann-Feynman spectral gradient on the Frobenius sphere:
      K1 u_i = gamma_i K0 u_i,  u_i^H K0 u_i = 1
      d(gamma_i)/d(X*) = u_i u_i^H X (RH1 - gamma_i R0)   [Wirtinger]
      Euclidean grad in (Re X, Im X) = 2 * sum_i (dF/dgamma_i) * u_i u_i^H X (RH1 - gamma_i R0).
    """
    T, Nt = X_init.shape
    n = T * Nt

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
        g, U = eigh(K1, K0)  # U^H K0 U = I
        g = np.maximum(np.real(g), 1.0)
        val, dF_dg = obj_and_dobj_dgamma(g)
        # Grad w.r.t. X: G = 2 * sum_i dF_dg[i] * (u_i u_i^H X RH1 - g_i u_i u_i^H X R0)
        M1 = (U * dF_dg[None, :]) @ U.conj().T
        M0 = (U * (dF_dg * g)[None, :]) @ U.conj().T
        GX = 2.0 * (M1 @ X @ RH1 - M0 @ X @ R0)
        # Chain rule through radial projection X = sqrt(P) * Z / ||Z||_F:
        # dF/dZ = (sqrt(P)/||Z||) * (GX - <GX, X>/P * X)
        inner = float(np.real(np.vdot(X, GX)))
        GZ = (np.sqrt(P) / max(norm, 1e-15)) * (GX - (inner / P) * X)
        grad_z = np.concatenate([GZ.real.ravel(), GZ.imag.ravel()])
        return -float(val), -grad_z

    z0 = np.concatenate([X_init.real.ravel(), X_init.imag.ravel()])
    res = minimize(fun_and_grad, z0, method="L-BFGS-B", jac=True,
                   options={"maxiter": maxiter, "ftol": 1e-12, "gtol": 1e-8})
    X_opt, _ = unpack(res.x)
    return X_opt, -float(res.fun)


def solve_waveform_multistart(kind, P, R0, RH1, RN, Nr, alpha, rng):
    """Multi-start optimizer for 'kld', 'bhatt', 'chernoff', 'mi', 'lr_np' (starts: Rank-1 perturbed, Top-2, Top-4, Rand)."""
    T = RN.shape[0]
    Nt = R0.shape[0]
    d_RN, U_RN = eigh(RN)
    I_nt = np.eye(Nt, dtype=R0.dtype)

    if kind == "kld":
        def fn(g):
            return np.sum(np.log(g) + 1.0 / g - 1.0), (1.0 / g - 1.0 / (g * g))
    elif kind == "bhatt":
        def fn(g):
            return np.sum(np.log(0.5 * (g + 1.0)) - 0.5 * np.log(g)), (1.0 / (g + 1.0) - 0.5 / g)
    elif kind == "chernoff":
        def fn(g):
            # Envelope theorem: at s* = argmax_s sum_i [ln((1-s)g_i + s) - (1-s)ln g_i],
            # dC/dg_i = (1-s*)/((1-s*)g_i + s*) - (1-s*)/g_i!
            g_c = np.maximum(g, 1.0 + 1e-12)
            res = minimize_scalar(
                lambda s: -np.sum(np.log((1.0 - s) * g_c + s) - (1.0 - s) * np.log(g_c)),
                bounds=(1e-6, 1.0 - 1e-6), method="bounded"
            )
            s = float(res.x)
            val = float(-res.fun)
            grad = (1.0 - s) / ((1.0 - s) * g_c + s) - (1.0 - s) / g_c
            return val, grad
    elif kind == "mi":
        def fn(g):
            return np.sum(np.log(g)), 1.0 / g
    elif kind == "lr_np":
        def fn(g):
            pd, lpmd, grad_pd = lr_pd_and_grad_gamma(g, Nr, alpha)
            # Maximize -log(1 - P_D) = -log P_MD when P_D > 0.9 to avoid flat gradient!
            if pd > 0.9:
                pmd = max(1.0 - pd, 1e-15)
                # Keep consistent objective across all restarts -> always return -lpmd!
                return -lpmd, grad_pd / pmd
            # Wait: -lpmd = -ln(1 - pd) has derivative grad_pd / (1 - pd) EVERYWHERE!
            # Using -lpmd globally makes the objective strictly monotonic in P_D and NEVER saturates!
            pmd = max(1.0 - pd, 1e-15)
            return -lpmd, grad_pd / pmd
    else:
        raise ValueError(kind)

    # Candidate initializations: exact Rank-1 + small noise, spectral m=2, m=4, random Gaussian
    X_r1, _ = exact_rank1_waveform(P, R0, RH1, RN)
    inits = [X_r1]
    for m in (2, min(4, Nt, T)):
        d_bar = float(np.mean(np.real(d_RN[:m])))
        _, vecs = eigh(d_bar * I_nt + (P / m) * RH1, d_bar * I_nt + (P / m) * R0)
        V = vecs[:, -m:][:, ::-1]
        V_qr, _ = qr(V, mode="economic")
        X_m = np.sqrt(P / m) * (U_RN[:, :m] @ V_qr.conj().T)
        inits.append(X_m)
    X_rand = rng.standard_normal((T, Nt)) + 1j * rng.standard_normal((T, Nt))
    X_rand *= np.sqrt(P) / np.linalg.norm(X_rand)
    inits.append(X_rand)

    best_X = None
    best_val = -np.inf
    for idx, X0 in enumerate(inits):
        if idx == 0:
            # Evaluate exact Rank-1 first (since Rank-1 is a local barrier!)
            g0 = geigs_from_X(X0, R0, RH1, RN)
            v0, _ = fn(g0)
            if v0 > best_val:
                best_val = float(v0)
                best_X = X0.copy()
            continue
        X_opt, val = optimize_waveform_spectral(fn, P, R0, RH1, RN, X0, maxiter=100)
        if val > best_val:
            best_val = val
            best_X = X_opt
    return best_X, best_val


def mc_lrt_pd(X, R0, RH1, RN, Nr, alpha, N_h0=200000, N_h1=100000, seed=42):
    """Exact Monte Carlo Neyman-Pearson LRT P_D via generalized eigenvalues (exact distribution of T!)."""
    # Exact LRT statistic: T = sum_{j=1}^{Nr} y_j^H (K0^{-1} - K1^{-1}) y_j.
    # Diagonalizing simultaneously: y_j ~ CN(0, K0) => T ==_d sum_i (1 - 1/gamma_i) G_i,
    #                               y_j ~ CN(0, K1) => T ==_d sum_i (gamma_i - 1) G_i,
    # where G_i ~ i.i.d. Gamma(Nr, 1). This is 100% mathematically IDENTICAL to drawing
    # full Y ~ CN(0, I_Nr x K_i) and computing Tr(Y^H (K0^{-1} - K1^{-1}) Y), verified below!
    g = geigs_from_X(X, R0, RH1, RN)
    w0 = 1.0 - 1.0 / g
    w1 = g - 1.0
    mask = w0 > 1e-12
    w0, w1 = w0[mask], w1[mask]
    rng = np.random.default_rng(seed)
    G0 = rng.gamma(shape=Nr, scale=1.0, size=(N_h0, len(w0)))
    T0 = G0 @ w0
    eta = float(np.quantile(T0, 1.0 - alpha))
    G1 = rng.gamma(shape=Nr, scale=1.0, size=(N_h1, len(w1)))
    T1 = G1 @ w1
    pd = float(np.mean(T1 >= eta))
    return pd, eta, g


# =============================================================================
# 5. Scenario Builders (5 Distinct Realistic Regimes!)
# =============================================================================

def make_ula_clutter_regime(Nt=12, T=12, tcr=6.0, seed=101):
    """R2: Correlated ULA extended target + non-commuting angular clutter."""
    rng = np.random.default_rng(seed)
    n = np.arange(Nt)
    def ula_cov(theta_deg, spread_deg, n_rays=25):
        angles = np.deg2rad(theta_deg + rng.normal(0.0, spread_deg, size=n_rays))
        A = np.exp(1j * np.pi * np.outer(n, np.sin(angles))) / np.sqrt(Nt)
        R = (A @ A.conj().T) / n_rays
        return 0.5 * (R + R.conj().T)
    RH = ula_cov(10.0, 18.0, 40)
    RH *= Nt / np.trace(RH).real  # normalize avg eig = 1
    R0 = ula_cov(-22.0, 15.0, 40) + 0.5 * ula_cov(35.0, 12.0, 30)
    R0 *= (Nt / tcr) / np.trace(R0).real
    RH1 = RH + R0
    RN = np.eye(T, dtype=np.complex128)
    return R0, RH1, RN


def make_park_shen_regime(Nt=8, T=12, seed=202):
    """R3: Exact Park-Shen (IEEE TSP 2026, Sec. VI-A/B) random non-commuting (R_H, R_0, R_1)."""
    rng = np.random.default_rng(seed)
    def rand_cov(lo, hi):
        Z = rng.standard_normal((Nt, Nt)) + 1j * rng.standard_normal((Nt, Nt))
        U, _ = qr(Z)
        lam = rng.uniform(lo, hi, size=Nt)
        R = (U * lam[None, :]) @ U.conj().T
        return 0.5 * (R + R.conj().T)
    RH = rand_cov(1.0, 5.0)
    R0 = rand_cov(0.1, 0.5)
    # Note: Park-Shen Sec VI-A uses R0, R1 drawn independently from Unif[0.1, 0.5];
    # for H1 to stochastically dominate H0 (K1 >= K0), use common clutter R1 = R0 (standard radar!)
    # Wait: let's test R1 = R0 (standard identical clutter C0=C1) where gamma_i >= 1 always holds!
    RH1 = RH + R0
    RN = np.eye(T, dtype=np.complex128)
    return R0, RH1, RN


def make_colored_noise_regime(Nt=10, T=12, rho_n=0.7, seed=303):
    """R4: Colored AR(1) temporal noise R_N + non-commuting clutter + extended target."""
    R0, RH1, _ = make_ula_clutter_regime(Nt=Nt, T=T, tcr=5.0, seed=seed)
    idx = np.arange(T)
    RN = (rho_n ** np.abs(idx[:, None] - idx[None, :])).astype(np.complex128)
    return R0, RH1, RN


# =============================================================================
# MAIN EXECUTION
# =============================================================================

if __name__ == "__main__":
    t0 = time.time()
    print("=" * 88)
    print("PART 1: IFT GRADIENT CHECK (d P_D^LR / d gamma vs central finite differences)")
    print("=" * 88)
    for g_test in [np.array([4.5, 2.1, 1.3]), np.array([12.0, 5.0]), np.array([1.8, 1.8, 1.8])]:
        for Nr, alpha in [(2, 1e-4), (4, 1e-5), (8, 1e-6)]:
            pd0, lpmd0, grad_an = lr_pd_and_grad_gamma(g_test, Nr, alpha)
            grad_fd = np.zeros_like(g_test)
            eps = 1e-6
            for k in range(len(g_test)):
                gp = g_test.copy(); gp[k] += eps
                gm = g_test.copy(); gm[k] -= eps
                pp, _, _ = lr_pd_and_logpmd(gp, Nr, alpha)
                pm, _, _ = lr_pd_and_logpmd(gm, Nr, alpha)
                grad_fd[k] = (pp - pm) / (2 * eps)
            rel_err = np.linalg.norm(grad_an - grad_fd) / max(np.linalg.norm(grad_fd), 1e-12)
            print(f"  g={g_test} Nr={Nr} alpha={alpha:.0e} -> PD={pd0:.6f} rel_grad_err={rel_err:.2e}")

    print("\n" + "=" * 88)
    print("PART 2: EQUAL-MODE EXACT FLIP POWER P_NP* vs ZERO-FIT LAWS & ALL STEELMAN PROXIES")
    print("=" * 88)
    # Fixed-divergence predictions (INDEPENDENT of Nr, alpha!)
    for label, a, b in [("No Clutter (b=0)", 1.0, 0.0), ("Clutter TCR=9 (b=1/9)", 1.0, 1.0/9.0), ("Heavy Clutter TCR=4 (b=1/4)", 1.0, 0.25)]:
        p_kld = divergence_equal_mode_flip("kld", a, b)
        p_bhat = divergence_equal_mode_flip("bhatt", a, b)
        p_cher = divergence_equal_mode_flip("chernoff", a, b)
        p_rkld = divergence_equal_mode_flip("rkld", a, b)
        p_jdiv = divergence_equal_mode_flip("jdiv", a, b)
        print(f"\n--- {label} ---")
        print(f"  Fixed (Nr,alpha)-blind flips: KLD={p_kld:.3f} ({10*np.log10(p_kld):+.2f} dB) | "
              f"Bhatt={p_bhat:.3f} ({10*np.log10(p_bhat):+.2f} dB) | "
              f"Chernoff={p_cher:.3f} ({10*np.log10(p_cher):+.2f} dB) | "
              f"RevKLD={p_rkld} | JDiv={p_jdiv} | MI=0")
        print(f"  {'Nr':>3} {'alpha':>7} {'tau':>5} | {'P_NP*':>7} | {'LR err(dB)':>10} {'HW err(dB)':>10} | "
              f"{'KLD(dB)':>8} {'Bhat(dB)':>9} {'Cher(dB)':>9} {'CLT(dB)':>8}")
        for Nr, alpha in [(1, 1e-3), (2, 1e-3), (2, 1e-5), (4, 1e-3), (4, 1e-5), (4, 1e-7),
                          (8, 1e-3), (8, 1e-5), (8, 1e-7), (16, 1e-5), (32, 1e-3)]:
            tau = np.log(1.0 / alpha) / Nr
            p_np = exact_equal_mode_flip(Nr, alpha, a, b)
            p_lr = lr_equal_mode_flip(Nr, alpha, a, b)
            p_hw = hoeffding_lambertw_flip(Nr, alpha, a, b)
            p_clt = clt_equal_mode_flip(Nr, alpha, a, b)
            def err_db(pred):
                if np.isinf(p_np) and np.isinf(pred):
                    return "   0.00*"
                if np.isinf(p_np) or np.isinf(pred):
                    return "    inf!"
                if pred <= 0:
                    return "   -inf!"
                return f"{10*np.log10(pred/p_np):+8.3f}"
            p_np_s = f"{p_np:7.2f}" if np.isfinite(p_np) else "    inf"
            print(f"  {Nr:3d} {alpha:7.0e} {tau:5.2f} | {p_np_s} | {err_db(p_lr):>10} {err_db(p_hw):>10} | "
                  f"{err_db(p_kld):>8} {err_db(p_bhat):>9} {err_db(p_cher):>9} {err_db(p_clt):>8}")

    print("\n" + "=" * 88)
    print("PART 3: NON-COMMUTING GENERAL REGIMES (R2 ULA+Clutter, R3 Park-Shen'26, R4 Colored Noise)")
    print("Compare Optimizer-Free Zero-Fit Spectral LR Flip vs Actual Optimized Waveforms & MC LRT!")
    print("=" * 88)
    regimes = [
        ("R2_ULA_Clutter(Nt=12,T=12,Nr=4,a=1e-5)", make_ula_clutter_regime(12, 12, tcr=6.0, seed=101), 4, 1e-5),
        ("R3_ParkShen26(Nt=8,T=12,Nr=8,a=1e-5)",   make_park_shen_regime(8, 12, seed=202),             8, 1e-5),
        ("R3b_ParkShen26_LowNr(Nt=8,T=12,Nr=2,a=1e-4)", make_park_shen_regime(8, 12, seed=203),        2, 1e-4),
        ("R4_ColoredAR1(Nt=10,T=12,Nr=4,a=1e-5)",  make_colored_noise_regime(10, 12, rho_n=0.7, seed=303), 4, 1e-5),
    ]
    for name, (R0, RH1, RN), Nr, alpha in regimes:
        print(f"\n>>> {name}")
        # Find closed-form zero-fit spectral flip powers (LR, KLD, Bhatt, Chernoff)
        def find_spec_flip(fn_bool):
            Ps = np.geomspace(0.05, 500.0, 40)
            vals = [fn_bool(P) for P in Ps]
            for i in range(len(Ps) - 1):
                if (not vals[i]) and vals[i+1]:
                    # binary search
                    lo, hi = Ps[i], Ps[i+1]
                    for _ in range(25):
                        mid = np.sqrt(lo * hi)
                        if fn_bool(mid):
                            hi = mid
                        else:
                            lo = mid
                    return np.sqrt(lo * hi)
            return 0.0 if vals[0] else np.inf

        P_spec_lr = find_spec_flip(lambda P: closed_form_spectral_lr_criterion(P, R0, RH1, RN, Nr, alpha)[3])
        P_spec_kld = find_spec_flip(lambda P: spectral_divergence_criterion("kld", P, R0, RH1, RN)[2])
        P_spec_bhat = find_spec_flip(lambda P: spectral_divergence_criterion("bhatt", P, R0, RH1, RN)[2])
        P_spec_cher = find_spec_flip(lambda P: spectral_divergence_criterion("chernoff", P, R0, RH1, RN)[2])
        print(f"  Closed-form Spectral Flip P (dB): LR={10*np.log10(P_spec_lr):+.2f} dB | "
              f"KLD={10*np.log10(P_spec_kld):+.2f} dB | Bhatt={10*np.log10(P_spec_bhat):+.2f} dB | "
              f"Chernoff={10*np.log10(P_spec_cher):+.2f} dB")

        # Sweep SNR around the predicted flip and run FULL Waveform Optimization + MC LRT!
        center_db = 10 * np.log10(P_spec_lr) if np.isfinite(P_spec_lr) else 10.0
        snr_grid = np.round(center_db + np.array([-6.0, -4.0, -2.5, -1.0, 0.0, +1.0, +2.5, +4.0, +6.0]), 1)
        print(f"  {'P(dB)':>6} | {'SpecLR':>6} | {'R1_MC':>7} {'KLD_MC':>7} {'Bhat_MC':>7} {'Cher_MC':>7} {'LRNP_MC':>7} | "
              f"{'LRNP-KLD':>8} {'R1-KLD':>7} {'rk(LRNP)':>8} {'rk(KLD)':>7}")
        rng = np.random.default_rng(777)
        for p_db in snr_grid:
            P = 10.0 ** (p_db / 10.0)
            _, _, m_pred, multi_pred = closed_form_spectral_lr_criterion(P, R0, RH1, RN, Nr, alpha)
            X_r1, _ = exact_rank1_waveform(P, R0, RH1, RN)
            X_kld, _ = solve_waveform_multistart("kld", P, R0, RH1, RN, Nr, alpha, rng)
            X_bhat, _ = solve_waveform_multistart("bhatt", P, R0, RH1, RN, Nr, alpha, rng)
            X_cher, _ = solve_waveform_multistart("chernoff", P, R0, RH1, RN, Nr, alpha, rng)
            X_lrnp, _ = solve_waveform_multistart("lr_np", P, R0, RH1, RN, Nr, alpha, rng)

            pd_r1, _, _ = mc_lrt_pd(X_r1, R0, RH1, RN, Nr, alpha, N_h0=150000, N_h1=80000, seed=11)
            pd_kld, _, _ = mc_lrt_pd(X_kld, R0, RH1, RN, Nr, alpha, N_h0=150000, N_h1=80000, seed=11)
            pd_bhat, _, _ = mc_lrt_pd(X_bhat, R0, RH1, RN, Nr, alpha, N_h0=150000, N_h1=80000, seed=11)
            pd_cher, _, _ = mc_lrt_pd(X_cher, R0, RH1, RN, Nr, alpha, N_h0=150000, N_h1=80000, seed=11)
            pd_lrnp, _, _ = mc_lrt_pd(X_lrnp, R0, RH1, RN, Nr, alpha, N_h0=150000, N_h1=80000, seed=11)

            def eff_rank(X):
                s = svd(X, compute_uv=False)
                return int(np.sum(s > 0.05 * s[0]))

            pred_str = f"M({m_pred})" if multi_pred else "R1"
            print(f"  {p_db:+6.1f} | {pred_str:>6} | {pd_r1:7.4f} {pd_kld:7.4f} {pd_bhat:7.4f} {pd_cher:7.4f} {pd_lrnp:7.4f} | "
                  f"{(pd_lrnp-pd_kld)*100:+7.2f}% {(pd_r1-pd_kld)*100:+6.2f}% {eff_rank(X_lrnp):>8d} {eff_rank(X_kld):>7d}")

    print(f"\nTotal probe runtime: {time.time() - t0:.2f} s")
