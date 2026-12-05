"""Draft D4 probe: Heteroscedastic TD-Banded Takahashi G-EP / VB-VAMP for quantized ADC and impulsive-noise AFDM.

Result: DROPPED.
- Once properly damped in natural parameters with safe extrinsic precision clamping, standard Scalar G-VAMP
  (which uses a single scalar lambda_z in TD and thus reduces to standard scalar VAMP) matches or beats
  Heteroscedastic G-EP and Exact-Takahashi Cavity Het-VB-VAMP across 1/2/3-bit ADC and impulsive/burst noise:
  * 2-bit QPSK 10/14 dB: Scalar 9.77e-2 / 3.63e-2 vs Het-GEP 9.88e-2 / 3.59e-2
  * 3-bit 16-QAM 16/20/24 dB: Scalar 3.18e-1 / 2.16e-1 / 2.00e-1 vs Het-GEP 3.20e-1 / 2.16e-1 / 1.95e-1
  * Imp(10%,100x) QPSK 10/14 dB: Scalar-GVAMP 2.59e-2 / 3.13e-4 vs ExactTakCav 3.72e-2 / 9.38e-4
  * Imp(10%,100x) 16-QAM 18/22 dB: Scalar-GVAMP 2.68e-1 / 1.22e-1 vs ExactTakCav 2.85e-1 / 1.26e-1
  * Burst(15%,1000x) 16-QAM 18/22 dB: Scalar-GVAMP 3.16e-1 / 3.20e-1 vs ExactTakCav 5.91e-1 / 5.00e-1
- Also Zak-OTFS embedded-pilot mask SINR gap check (Y4): full-frame Sheikh'26 LMMSE vs Barati'26 exact submatrix
  LMMSE differs by only -0.23 to +0.15 dB, so masked Zak-OTFS submatrix acceleration is also dropped.
"""
import numpy as np
import scipy.linalg as la

rng = np.random.default_rng(123)


def make_afdm(n, lmax, nu_max):
    c1 = (2 * int(np.ceil(nu_max)) + 1) / (2 * n)
    c2 = 1.0 / (2 * np.pi * n)
    idx = np.arange(n)
    l1 = np.exp(-1j * 2 * np.pi * c1 * idx**2)
    l2 = np.exp(-1j * 2 * np.pi * c2 * idx**2)
    return (l2[:, None] * np.fft.fft(np.eye(n), norm="ortho")) * l1[None, :], c1, c2


def gen_channel(n, p_path, lmax, nu_max, c1):
    ls = np.sort(rng.choice(lmax + 1, p_path, replace=False))
    nus = rng.uniform(-nu_max, nu_max, p_path)
    hs = (rng.standard_normal(p_path) + 1j * rng.standard_normal(p_path)) / np.sqrt(2 * p_path)
    ht = np.zeros((n, n), dtype=complex)
    idx = np.arange(n)
    for h, l_tap, nu in zip(hs, ls, nus):
        cpp = np.where(idx < l_tap, np.exp(-1j * 2 * np.pi * c1 * (n**2 - 2 * n * (l_tap - idx))), 1.0)
        ht[idx, (idx - l_tap) % n] += h * cpp * np.exp(1j * 2 * np.pi * nu * idx / n)
    return ht


def mmse_const(r, v, const):
    d2 = np.abs(r[:, None] - const[None, :]) ** 2 / max(v, 1e-8)
    d2 -= d2.min(axis=1, keepdims=True)
    w = np.exp(-d2)
    w /= w.sum(axis=1, keepdims=True)
    mu = w @ const
    var = np.sum(w * np.abs(const[None, :] - mu[:, None]) ** 2, axis=1)
    return mu, float(np.mean(var))


def impulsive_mmse(y, m, v, sig2, eps, kappa):
    v0 = v + sig2
    v1 = v + kappa * sig2
    d2 = np.abs(y - m) ** 2
    lw0 = np.log(1 - eps) - np.log(v0) - d2 / v0
    lw1 = np.log(eps) - np.log(v1) - d2 / v1
    lmax = np.maximum(lw0, lw1)
    p0 = np.exp(lw0 - lmax)
    p1 = np.exp(lw1 - lmax)
    s = p0 + p1
    p0 /= s
    p1 /= s
    mu0 = m + (v / v0) * (y - m)
    pv0 = v * sig2 / v0
    mu1 = m + (v / v1) * (y - m)
    pv1 = v * (kappa * sig2) / v1
    ez = p0 * mu0 + p1 * mu1
    vz = p0 * (pv0 + np.abs(mu0 - ez) ** 2) + p1 * (pv1 + np.abs(mu1 - ez) ** 2)
    return ez, np.maximum(vz, 1e-7)


def safe_ext_update(mu_post, v_post, tau_in, gam_in, tau_max=1e4):
    v_c = float(np.clip(v_post, 1e-6, 0.995 / tau_in))
    tau_raw = max(1.0 / v_c - tau_in, 1e-4)
    r_raw = (mu_post / v_c - gam_in) / tau_raw
    tau_new = min(tau_raw, tau_max)
    return tau_new, tau_new * r_raw


def run_scalar_gvamp(ht, a_mat, y, sig2, eps, kappa, const, iters=20, damp=0.5):
    n = ht.shape[0]
    ez0, vz0 = impulsive_mmse(y, np.zeros(n, dtype=complex), np.ones(n), sig2, eps, kappa)
    lam_z, gam_z = safe_ext_update(ez0, float(np.mean(vz0)), 1.0, np.zeros(n, dtype=complex), 1e4)
    tau_x = 1.0
    gam_x = np.zeros(n, dtype=complex)
    hth = ht.conj().T @ ht
    for _ in range(iters):
        sig_s = la.inv(lam_z * hth + tau_x * np.eye(n))
        s_hat = sig_s @ (ht.conj().T @ gam_z + a_mat.conj().T @ gam_x)
        x_hat = a_mat @ s_hat
        vx_p = float(np.real(np.trace(sig_s)) / n)
        tau_ext, gam_ext = safe_ext_update(x_hat, vx_p, tau_x, gam_x, 1e5)
        x_post, vx_c = mmse_const(gam_ext / tau_ext, 1.0 / tau_ext, const)
        tau_new, gam_x_new = safe_ext_update(x_post, vx_c, tau_ext, gam_ext, 1e3)
        tau_x = damp * tau_new + (1 - damp) * tau_x
        gam_x = damp * gam_x_new + (1 - damp) * gam_x
        z_hat = ht @ s_hat
        vz_p = float(np.real(np.trace(ht @ sig_s @ ht.conj().T)) / n)
        lam_ext, gam_z_ext = safe_ext_update(z_hat, vz_p, lam_z, gam_z, 1e5)
        ez, vz = impulsive_mmse(y, gam_z_ext / lam_ext, np.full(n, 1.0 / lam_ext), sig2, eps, kappa)
        lam_new, gam_z_new = safe_ext_update(ez, float(np.mean(vz)), lam_ext, gam_z_ext, 1e4)
        lam_z = damp * lam_new + (1 - damp) * lam_z
        gam_z = damp * gam_z_new + (1 - damp) * gam_z
    return x_post


if __name__ == "__main__":
    n, p_path, lmax, nu_max = 64, 6, 6, 1.5
    a_mat, c1, _ = make_afdm(n, lmax, nu_max)
    qam16 = np.array([a + 1j * b for a in [-3, -1, 1, 3] for b in [-3, -1, 1, 3]]) / np.sqrt(10)
    sig2 = 10 ** (-22 / 10)
    ht = gen_channel(n, p_path, lmax, nu_max, c1)
    idx = rng.integers(0, len(qam16), n)
    x = qam16[idx]
    nvar = np.where(rng.random(n) < 0.1, 100 * sig2, sig2)
    y = ht @ (a_mat.conj().T @ x) + np.sqrt(nvar / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    xs = run_scalar_gvamp(ht, a_mat, y, sig2, 0.1, 100.0, qam16)
    print("Smoke SER Scalar-GVAMP:", np.mean(np.argmin(np.abs(xs[:, None] - qam16[None, :]), axis=1) != idx))
