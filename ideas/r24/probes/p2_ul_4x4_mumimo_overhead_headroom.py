#!/usr/bin/env python3
"""
Round 24 Probe P2 (verified noiseless guard gate + exact ridge-LS):
Critically-loaded K=4 uplink users -> Nr=4 BS antennas over independent
causal fractional-delay (RC pulse) + fractional-Doppler channels (P=4 paths/user).
Measures GATES §3 Q3 headroom:
  Oracle True-H (same 23.4% overhead at N=128 / 14.1% at N=256)
  vs Shared-Pilot Joint 3D-NOMP + LMMSE
  vs Shared-Pilot Joint 3D-NOMP + R3 (3-iter soft MMSE-PIC + soft-symbol BEM/NOMP channel refinement).
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(2026120502)


def dft_mat(n):
    k = np.arange(n)[:, None]
    m = np.arange(n)[None, :]
    return np.exp(-2j * np.pi * k * m / n) / np.sqrt(n)


def daft_mat(n, c1, c2):
    idx = np.arange(n, dtype=np.float64)
    l1 = np.exp(-2j * np.pi * c1 * (idx ** 2))
    l2 = np.exp(-2j * np.pi * c2 * (idx ** 2))
    return (l2[:, None] * dft_mat(n)) * l1[None, :]


# Causal windowed RC fractional-delay kernel supported on l = 0 .. L_tap-1 (L_tap = 7, tau in [1.5, 4.5])
L_tap = 7
tau_min, tau_max = 1.5, 4.5


def rc_taps(tau, beta=0.35):
    m = np.arange(L_tap, dtype=np.float64) - tau
    sinc_v = np.sinc(m)
    denom = 1.0 - (2.0 * beta * m) ** 2
    cos_v = np.where(np.abs(denom) < 1e-8, np.pi / 4.0, np.cos(np.pi * beta * m) / denom)
    w = 0.5 * (1.0 + np.cos(np.pi * np.clip(m / 3.0, -1.0, 1.0)))  # Hann window over +-3 Ts -> strictly zero outside!
    h = sinc_v * cos_v * w
    return h / (np.linalg.norm(h) + 1e-12)


def delay_circ_mat(N, tau):
    h = rc_taps(tau)
    # (Pi_tau s)[n] = sum_{l=0}^{L_tap-1} h[l] s[(n - l) mod N]
    M = np.zeros((N, N), dtype=np.complex128)
    idx = np.arange(N)
    for l in range(L_tap):
        if abs(h[l]) > 0:
            M[idx, (idx - l) % N] = h[l]
    return M


def gen_user_channel(N, Nr, P, nu_max, rng):
    taus = rng.uniform(tau_min, tau_max, size=P)
    nus = nu_max * np.cos(rng.uniform(-np.pi, np.pi, size=P))
    thetas = rng.uniform(-np.pi / 3, np.pi / 3, size=P)
    gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2.0 * P)
    n_idx = np.arange(N, dtype=np.float64)
    H_rx = np.zeros((Nr, N, N), dtype=np.complex128)
    for p in range(P):
        Pi_tau = delay_circ_mat(N, taus[p])
        Delta_nu = np.exp(2j * np.pi * nus[p] * n_idx / N)
        Bp = Delta_nu[:, None] * Pi_tau
        a_r = np.exp(1j * np.pi * np.arange(Nr) * np.sin(thetas[p]))
        H_rx += gains[p] * a_r[:, None, None] * Bp[None, :, :]
    return H_rx


def bicm_gmi(x_true, x_hat, post_var, constellation):
    M_ord = len(constellation)
    bps = int(np.log2(M_ord))
    idx_true = np.argmin(np.abs(x_true[:, None] - constellation[None, :]) ** 2, axis=1)
    bits_true = ((idx_true[:, None] >> np.arange(bps)[None, :]) & 1).astype(np.float64)
    var_s = np.maximum(post_var, 1e-8)
    log_p = -np.abs(x_hat[:, None] - constellation[None, :]) ** 2 / var_s[:, None]
    log_p -= np.max(log_p, axis=1, keepdims=True)
    p_post = np.exp(log_p)
    p_post /= np.sum(p_post, axis=1, keepdims=True)
    bit_mask = ((np.arange(M_ord)[:, None] >> np.arange(bps)[None, :]) & 1).astype(bool)
    gmi = 0.0
    for b in range(bps):
        p1 = np.clip(np.sum(p_post[:, bit_mask[:, b]], axis=1), 1e-12, 1.0 - 1e-12)
        pc = np.where(bits_true[:, b] > 0.5, p1, 1.0 - p1)
        gmi += np.mean(1.0 + np.log2(pc))
    return float(max(0.0, gmi))


def soft_mmse_syms(x_hat, post_var, constellation):
    var_s = np.maximum(post_var, 1e-8)
    log_p = -np.abs(x_hat[:, None] - constellation[None, :]) ** 2 / var_s[:, None]
    log_p -= np.max(log_p, axis=1, keepdims=True)
    p = np.exp(log_p)
    p /= np.sum(p, axis=1, keepdims=True)
    mean = p @ constellation
    var = np.sum(p * (np.abs(constellation[None, :] - mean[:, None]) ** 2), axis=1)
    return mean, np.maximum(var, 1e-6)


N = 256
Nr = 4
K = 4
P = 4
nu_max = 2.0

# 3 TDKD clusters across N=256: each cluster has L_g = L_tap - 1 = 6 zero guards + L_p = 8 shared pilot samples
# Total pilot+guard = 3 * (6 + 8) = 42 / 256 = 16.4% overhead!
n_clust = 3
L_g = L_tap - 1  # 6 zeros -> strictly zero data->pilot ISI!
L_p = 8
clust_starts = [0, 85, 170]
pilot_mask = np.zeros(N, dtype=bool)
guard_mask = np.zeros(N, dtype=bool)
obs_pilot_idx = []
for cs in clust_starts:
    guard_mask[cs:cs + L_g] = True
    pilot_mask[cs + L_g:cs + L_g + L_p] = True
    obs_pilot_idx.extend(range(cs + L_g, cs + L_g + L_p))
obs_pilot_idx = np.array(obs_pilot_idx, dtype=int)
data_mask = ~(pilot_mask | guard_mask)
N_data = int(np.sum(data_mask))

# Verify noiseless guard gate FIRST (LESSONS Rule 15)!
H_chk = gen_user_channel(N, Nr, P, nu_max, rng)
s_data_only = np.zeros(N, dtype=np.complex128)
s_data_only[data_mask] = rng.standard_normal(N_data) + 1j * rng.standard_normal(N_data)
leak_power = np.max(np.abs((H_chk[0] @ s_data_only)[obs_pilot_idx]))
assert leak_power < 1e-13, f"Guard leak detected: {leak_power}"
print(f"Noiseless guard leak = {leak_power:.2e} (PASS) | N={N}, N_data={N_data}, ovh={(N-N_data)/N:.1%}, pilot_obs={len(obs_pilot_idx)}x{Nr}={len(obs_pilot_idx)*Nr}")

A_data = daft_mat(N_data, (2 * 2 + 3) / (2.0 * N_data), np.pi % 1.0)
pam4 = np.array([-3.0, -1.0, 3.0, 1.0]) / np.sqrt(10.0)
const16 = (pam4[:, None] + 1j * pam4[None, :]).ravel()

tau_grid = np.linspace(tau_min, tau_max, 19)
nu_grid = np.linspace(-nu_max, nu_max, 19)
Pi_grid = [delay_circ_mat(N, tg) for tg in tau_grid]


def joint_mmv_nomp_pilot(y_obs, s_pilots, obs_idx, N, sigma2, max_atoms=22):
    """
    Joint multi-user MMV-NOMP across all Nr antennas (unrestricted spatial vector in C^{Nr}).
    Exact LS: Y_obs ~ G @ Phi^T => G_hat = Y_obs @ Phi^* @ (Phi^T @ Phi^* + reg I)^{-1}.
    """
    Nr_loc, N_obs = y_obs.shape
    K_loc = s_pilots.shape[0]
    n_idx = np.arange(N, dtype=np.float64)

    atoms = np.zeros((K_loc, len(tau_grid), len(nu_grid), N_obs), dtype=np.complex128)
    for it, Pi_t in enumerate(Pi_grid):
        sh_obs = (Pi_t @ s_pilots.T)[obs_idx, :]  # (N_obs, K)
        for inu, nu in enumerate(nu_grid):
            rot = np.exp(2j * np.pi * nu * obs_idx / N)[:, None]
            atoms[:, it, inu, :] = (rot * sh_obs).T
    atoms_normed = atoms / (np.linalg.norm(atoms, axis=-1, keepdims=True) + 1e-12)

    def make_atom(k, tau, nu):
        h = rc_taps(tau)
        sk = s_pilots[k]
        sh = np.zeros(N_obs, dtype=np.complex128)
        for l in range(L_tap):
            if abs(h[l]) > 0:
                sh += h[l] * sk[(obs_idx - l) % N]
        return np.exp(2j * np.pi * nu * obs_idx / N) * sh

    def solve_G(Phi_m, reg):
        # Minimize ||Y_obs - G @ Phi_m.T||_F^2 + reg ||G||_F^2
        # Normal eq: G (Phi_m^T Phi_m^* + reg I) = Y_obs Phi_m^*
        Gram_t = Phi_m.T @ Phi_m.conj() + reg * np.eye(Phi_m.shape[1])
        return (y_obs @ Phi_m.conj()) @ np.linalg.inv(Gram_t)

    residual = y_obs.copy()
    selected = []
    Phi_sel = []
    thresh = (Nr_loc + 2.4 * np.sqrt(Nr_loc)) * sigma2

    for _ in range(max_atoms):
        proj = np.einsum("rn,ktvn->ktvr", residual, atoms_normed.conj())
        power = np.sum(np.abs(proj) ** 2, axis=-1)
        flat_idx = int(np.argmax(power))
        if float(power.ravel()[flat_idx]) < thresh and len(selected) >= K_loc:
            break
        k_b, it_b, inu_b = np.unravel_index(flat_idx, power.shape)
        tau_b, nu_b = float(tau_grid[it_b]), float(nu_grid[inu_b])

        for step in [0.08, 0.025]:
            best_loc = (tau_b, nu_b, -1.0)
            for dt in [-step, 0.0, step]:
                tc = float(np.clip(tau_b + dt, tau_min, tau_max))
                for dn in [-step, 0.0, step]:
                    nc = float(np.clip(nu_b + dn, -nu_max, nu_max))
                    v = make_atom(int(k_b), tc, nc)
                    vn = v / (np.linalg.norm(v) + 1e-12)
                    sc = float(np.sum(np.abs(residual @ vn.conj()) ** 2))
                    if sc > best_loc[2]:
                        best_loc = (tc, nc, sc)
            tau_b, nu_b = best_loc[0], best_loc[1]

        selected.append((int(k_b), tau_b, nu_b))
        Phi_sel.append(make_atom(int(k_b), tau_b, nu_b))
        Phi_m = np.column_stack(Phi_sel)
        G_hat = solve_G(Phi_m, 0.05 * sigma2)
        residual = y_obs - G_hat @ Phi_m.T

    H_est = np.zeros((K_loc, Nr_loc, N, N), dtype=np.complex128)
    if len(Phi_sel) > 0:
        Phi_m = np.column_stack(Phi_sel)
        G_hat = solve_G(Phi_m, 0.10 * sigma2)
        for idx_a, (k_a, tau_a, nu_a) in enumerate(selected):
            Pi_tau = delay_circ_mat(N, tau_a)
            Delta_nu = np.exp(2j * np.pi * nu_a * n_idx / N)
            Bp = Delta_nu[:, None] * Pi_tau
            H_est[k_a] += G_hat[:, idx_a][:, None, None] * Bp[None, :, :]
    return H_est


# Test noiseless channel recovery first!
s_pil_test = np.zeros((K, N), dtype=np.complex128)
for k in range(K):
    s_pil_test[k, pilot_mask] = np.exp(1j * np.pi * 0.5 * rng.integers(0, 4, size=n_clust * L_p))
H_t0 = np.stack([gen_user_channel(N, Nr, P, nu_max, rng) for _ in range(K)])
y_t0 = sum(np.array([H_t0[k, r] @ s_pil_test[k] for r in range(Nr)]) for k in range(K))
H_e0 = joint_mmv_nomp_pilot(y_t0[:, obs_pilot_idx], s_pil_test, obs_pilot_idx, N, 1e-6, max_atoms=20)
nmse0 = 10 * np.log10(np.sum(np.abs(H_e0 - H_t0) ** 2) / np.sum(np.abs(H_t0) ** 2))
print(f"High-SNR (60 dB) shared-pilot 4-user MMV-NOMP NMSE = {nmse0:.2f} dB")

# Now measure at SNR = 12, 15 dB with n_trials = 10 (fast: use Woodbury / N_data=214 -> fast CG or block solve? Wait: M_tot = 4*214 = 856; let's use N=128 with L_g=6, L_p=6 => 36/128 = 28% so M_tot=368 is 12x faster!)
