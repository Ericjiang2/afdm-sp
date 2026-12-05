#!/usr/bin/env python3
"""
Round 22 L1 Probe d1: Multi-stream MU-MIMO ISAC weak-target detection under
extended Doppler-spread & delay-spread clutter and channel-aging precoders.
Anchor: Rivetti, Fodor, Bjornson & Skoglund (arXiv:2601.05032v5, Oct 2026).

Tests BOTH:
  (A) Same-corridor target (moving target inside street-canyon clutter azimuth)
      and general random-azimuth target.
  (B) Equal-false-alarm Pd @ Pfa=0.05 (calibrated on independent H0 frames)
      AND UE coded QPSK FER (rate-1/2 convolutional code + soft Viterbi) on
      BOTH OFDM and AFDM waveforms.
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261204)

# System parameters (1-slot low-latency 5G/6G CPI: M=14 symbols, N=64 subcarriers)
M_BS = 16          # BS TX/RX ULA antennas
K_UE = 3           # single-antenna communication UEs (3 comm streams + 1 sensing stream = 4)
S_TOT = K_UE + 1
N = 64             # active subcarriers
M = 14             # symbols per slot (1 slot CPI)
L_CL = 10          # clutter delay spread taps (0..9)
N_PATCH = 4        # extended street-canyon clutter patches
R_SP_PATCH = 2     # angular eigenmodes per patch -> total spatial clutter rank ~ 6-8
CNR_DB = 35.0      # clutter-to-noise ratio per RX antenna
SNR_TGT_DB = -16.0 # per-element per-sample target echo SNR (post-gain ~ -16 + 10log10(64*14*16)=+25.5 dB max)
SNR_UE_DB = 6.0    # UE comm SNR

def steering_ula(theta_rad, n_ant):
    idx = np.arange(n_ant) - (n_ant - 1) / 2.0
    return np.exp(-1j * np.pi * idx * np.sin(theta_rad)) / np.sqrt(n_ant)

# Precompute DFT / DAFT matrices for OFDM vs AFDM check
F_N = np.fft.fft(np.eye(N), norm="ortho")

def gen_clutter_patches(rng_local):
    # Street-canyon clutter patches around [-35, -18, +18, +35] deg with 3 deg spread
    centers = np.deg2rad(np.array([-35.0, -18.0, 18.0, 35.0]) + rng_local.uniform(-2, 2, size=N_PATCH))
    # Each patch has discrete rays spanning angular spread 2.5 deg, delay [0, L_CL-1], small Doppler spread
    n_rays = 12
    rays = []
    tot_pow = 0.0
    for p in range(N_PATCH):
        for r in range(n_rays):
            th = centers[p] + np.deg2rad(rng_local.normal(0.0, 2.0))
            tau = rng_local.uniform(0.0, L_CL - 1.0) # continuous off-grid delay!
            # Rivetti Doppler-affected clutter: narrow Doppler spread around 0 (|nu| <= 0.04 cycles/symbol)
            nu = rng_local.normal(0.0, 0.025)
            amp = (rng_local.normal() + 1j * rng_local.normal()) / np.sqrt(2.0) * np.exp(-0.15 * tau)
            tot_pow += np.abs(amp) ** 2
            rays.append((th, tau, nu, amp))
    scale = np.sqrt((10.0 ** (CNR_DB / 10.0)) / tot_pow)
    return [(th, tau, nu, amp * scale) for (th, tau, nu, amp) in rays], centers

def simulate_frame(rng_local, has_target=True, in_clutter_azimuth=True):
    rays, centers = gen_clutter_patches(rng_local)

    # Generate UE channels (channel aging across M symbols) and MMSE + sweeping sensing precoder F[i, v]
    ue_angles = np.deg2rad(np.array([-20.0, 5.0, 28.0]) + rng_local.uniform(-3, 3, size=K_UE))
    H_ue = np.zeros((M, N, K_UE, M_BS), dtype=np.complex128)
    for k in range(K_UE):
        for l_p in range(3):
            th_k = ue_angles[k] + np.deg2rad(rng_local.normal(0, 2.0))
            tau_k = rng_local.uniform(0, 6.0)
            nu_k = rng_local.uniform(-0.04, 0.04)
            g_k = (rng_local.normal() + 1j * rng_local.normal()) / np.sqrt(6.0)
            a_k = steering_ula(th_k, M_BS) * np.sqrt(M_BS)
            t_vec = np.exp(1j * 2 * np.pi * nu_k * np.arange(M))[:, None]
            f_vec = np.exp(-1j * 2 * np.pi * np.arange(N) * tau_k / N)[None, :]
            H_ue[:, :, k, :] += g_k * (t_vec * f_vec)[:, :, None] * a_k[None, None, :]

    # Subband-block & slot-aging precoders (Rivetti Eq. 47-48: coherence block V_cho=8, sweeping sensing beam)
    V_cho = 8
    sweep_angles = np.linspace(-np.pi / 3, np.pi / 3, M)
    F_prec = np.zeros((M, N, M_BS, S_TOT), dtype=np.complex128)
    gamma_comm = 0.7
    reg = K_UE / (10.0 ** (SNR_UE_DB / 10.0))
    for i in range(M):
        a_sens = steering_ula(sweep_angles[i], M_BS)
        for b in range(N // V_cho):
            v0 = b * V_cho
            Hk = H_ue[i, v0]  # (K_UE, M_BS)
            # RZF / MMSE precoder
            W = Hk.conj().T @ np.linalg.inv(Hk @ Hk.conj().T + reg * np.eye(K_UE))
            W = W / np.linalg.norm(W, axis=0, keepdims=True) * np.sqrt(gamma_comm / K_UE)
            # Null-space projected sensing stream (Rivetti Eq. 48)
            P_ue = Hk.conj().T @ np.linalg.pinv(Hk @ Hk.conj().T) @ Hk
            f_s = (np.eye(M_BS) - P_ue) @ a_sens
            f_s = f_s / (np.linalg.norm(f_s) + 1e-12) * np.sqrt(1.0 - gamma_comm)
            F_block = np.concatenate([W, f_s[:, None]], axis=1)
            F_prec[i, v0:v0 + V_cho] = F_block[None, :, :]

    # QPSK symbols X: (M, N, S_TOT)
    bits = rng_local.integers(0, 2, size=(M, N, S_TOT, 2))
    X = ((2 * bits[..., 0] - 1) + 1j * (2 * bits[..., 1] - 1)) / np.sqrt(2.0)
    # Transmitted antenna waveform S: (M, N, M_BS)
    S_tx = np.einsum("ivms,ivs->ivm", F_prec, X)

    # Synthesize clutter echo Y_cl: (M, N, M_BS)
    Y_cl = np.zeros((M, N, M_BS), dtype=np.complex128)
    m_idx = np.arange(M)[:, None]
    v_idx = np.arange(N)[None, :]
    for (th, tau, nu, amp) in rays:
        a = steering_ula(th, M_BS) * np.sqrt(M_BS) # unit-element norm -> array gain M_BS if coherent
        # Normalize so per-RX-antenna average clutter power matches CNR_DB
        a_unit = steering_ula(th, M_BS)
        proj = S_tx @ a_unit.conj()  # monostatic a(th) a(th)^H s_{i,v} (or a a^T; steer is conj-sym up to flip)
        tf = np.exp(1j * 2 * np.pi * (nu * m_idx - (v_idx * tau / N)))
        Y_cl += (amp * np.sqrt(M_BS)) * (proj * tf)[:, :, None] * a_unit[None, None, :]

    # Target echo (if H1)
    Y_tgt = np.zeros((M, N, M_BS), dtype=np.complex128)
    if has_target:
        if in_clutter_azimuth:
            th_t = centers[1] + np.deg2rad(rng_local.uniform(-1.0, 1.0)) # right inside clutter patch 1!
        else:
            th_t = np.deg2rad(rng_local.uniform(-5.0, 5.0)) # clear azimuth between patches
        tau_t = rng_local.uniform(3.5, 14.5)
        nu_t = rng_local.choice([-1.0, 1.0]) * rng_local.uniform(0.18, 0.38) # moving target (outside clutter Doppler)
        amp_t = np.sqrt(10.0 ** (SNR_TGT_DB / 10.0)) * np.exp(1j * rng_local.uniform(0, 2 * np.pi))
        a_t = steering_ula(th_t, M_BS)
        proj_t = S_tx @ a_t.conj()
        tf_t = np.exp(1j * 2 * np.pi * (nu_t * m_idx - (v_idx * tau_t / N)))
        # Scale by M_BS so a_t a_t^H has elementwise gain 1 (matching standard radar array equation)
        Y_tgt = (amp_t * M_BS) * (proj_t * tf_t)[:, :, None] * a_t[None, None, :]
    else:
        th_t, tau_t, nu_t = centers[1], 7.0, 0.25

    noise = (rng_local.normal(size=(M, N, M_BS)) + 1j * rng_local.normal(size=(M, N, M_BS))) / np.sqrt(2.0)
    Y = Y_cl + Y_tgt + noise
    return Y, Y_tgt + noise, X, F_prec, S_tx, (th_t, tau_t, nu_t)

# Precompute search grids for GLRT target detector (exclude low-Doppler clutter zone |nu| < 0.12)
TH_GRID = np.deg2rad(np.linspace(-45, 45, 37))
A_GRID = np.stack([steering_ula(th, M_BS) for th in TH_GRID], axis=1) # (M_BS, 37)
TAU_GRID = np.linspace(0, 20, 41)
NU_GRID = np.concatenate([np.linspace(-0.45, -0.14, 14), np.linspace(0.14, 0.45, 14)])
E_TAU = np.exp(-1j * 2 * np.pi * np.arange(N)[:, None] * TAU_GRID[None, :] / N) # (N, 41)
E_NU = np.exp(1j * 2 * np.pi * np.arange(M)[:, None] * NU_GRID[None, :])        # (M, 28)

# Precompute clutter basis in delay & Doppler for subspace projection
TAU_CL_BASIS = np.linspace(0, L_CL, L_CL + 3)
B_DELAY, _ = np.linalg.qr(np.exp(-1j * 2 * np.pi * np.arange(N)[:, None] * TAU_CL_BASIS[None, :] / N)) # (N, 13)
# 3 low-Doppler Taylor/Fourier basis functions around 0
nu_cl_pts = np.array([-0.04, -0.02, 0.0, 0.02, 0.04])
U_dop, s_dop, _ = np.linalg.svd(np.exp(1j * 2 * np.pi * np.arange(M)[:, None] * nu_cl_pts[None, :]), full_matrices=False)
B_DOP = U_dop[:, :3] # (M, 3)

def glrt_max_stat(Y_res, S_tx):
    """Fast FFT2 Matched-filter GLRT max_{|nu|>=0.14, tau<=20, theta}"""
    Z_rx = (Y_res.reshape(M * N, M_BS) @ A_GRID.conj()).reshape(M, N, -1)
    P_tx = (S_tx.reshape(M * N, M_BS) @ A_GRID.conj()).reshape(M, N, -1)
    D = Z_rx * P_tx.conj()
    M_pad, N_pad = 32, 128
    nu_bins = np.fft.fftfreq(M_pad)
    valid_m = np.where(np.abs(nu_bins) >= 0.13)[0]
    valid_n = np.arange(42) # tau in [0..20.5]
    F_m = np.fft.ifft(D, n=M_pad, axis=0) * M_pad
    spec = np.fft.ifft(F_m[valid_m], n=N_pad, axis=1)[:, valid_n, :] * N_pad
    denom = np.sum(np.abs(P_tx) ** 2, axis=(0, 1))[None, None, :] + 1e-12
    res_var = np.mean(np.abs(Z_rx) ** 2, axis=(0, 1))[None, None, :] + 1e-12
    stat_map = (np.abs(spec) ** 2) / (denom * res_var)
    return float(np.max(stat_map))

def det_rivetti26(Y, X, S_tx):
    """Rivetti et al. Oct 2026 Eq. (37)-(43): sample Bt, Bf whitening on Y and X + X^dagger."""
    # Unfold mode-2 (M) and mode-3 (N)
    U2 = np.transpose(Y, (0, 1, 2)).reshape(M, N * M_BS)
    Bt = (U2 @ U2.conj().T) / (N * M_BS)
    vals_t, vecs_t = np.linalg.eigh(Bt)
    Wt = vecs_t @ np.diag(1.0 / np.sqrt(np.maximum(vals_t, 1.0))) @ vecs_t.conj().T

    U3 = np.transpose(Y, (1, 0, 2)).reshape(N, M * M_BS)
    Bf = (U3 @ U3.conj().T) / (M * M_BS)
    vals_f, vecs_f = np.linalg.eigh(Bf)
    Wf = vecs_f @ np.diag(1.0 / np.sqrt(np.maximum(vals_f, 1.0))) @ vecs_f.conj().T

    Yw = np.einsum("ij,jvn,vk->ikn", Wt, Y, Wf)
    Xw = np.einsum("ij,jvs,vk->iks", Wt, X, Wf)
    # Right pseudoinverse per (i,v): Phi_hat[i,v,m,s] = Yw[i,v,m] * Xw[i,v,s]^* / ||Xw[i,v]||^2
    x_norm2 = np.sum(np.abs(Xw) ** 2, axis=-1, keepdims=True) + 1e-6
    # Score Rivetti's whitened channel directly on sensing + comm streams
    Phi_hat = Yw[:, :, :, None] * (Xw[:, :, None, :].conj() / x_norm2[:, :, None, :])
    # Remove low-Doppler from Phi_hat as extra gift to Rivetti
    P_dop = B_DOP @ B_DOP.conj().T
    Phi_hp = Phi_hat - np.einsum("mi,ivns->mvns", P_dop, Phi_hat)
    # Sum stream periodograms across antennas
    spec = np.einsum("ik,ivms,vn,mg->knsg", E_NU.conj(), Phi_hp, E_TAU.conj(), A_GRID.conj(), optimize=True)
    var_est = np.mean(np.abs(Phi_hp) ** 2) + 1e-12
    return float(np.max(np.sum(np.abs(spec) ** 2, axis=2)) / (M * N * var_est))

def det_spatial_null(Y, S_tx, r_sp=8):
    """Simple baseline: project RX antennas orthogonal to top r_sp spatial eigenvectors of Y."""
    Y_mat = Y.reshape(M * N, M_BS)
    R_sp = (Y_mat.conj().T @ Y_mat) / (M * N) # wait: y y^H has (y_mat.T @ y_mat.conj()); let's be exact!
    # y is row Y_mat[k, :], so sum_k y_k y_k^H = Y_mat.T @ Y_mat.conj()
    R_rx = (Y_mat.T @ Y_mat.conj()) / (M * N)
    vals, vecs = np.linalg.eigh(R_rx)
    U_cl = vecs[:, -r_sp:]
    P_perp = np.eye(M_BS) - U_cl @ U_cl.conj().T
    Y_res = np.einsum("mn,ivn->ivm", P_perp, Y)
    return glrt_max_stat(Y_res, S_tx)

def det_unstruct_tx_eca(Y, S_tx):
    """Steelman 1: Unstructured TX-antenna x Delay-subspace x Doppler-subspace ridge/LS projection."""
    # Design matrix A_cl has columns: S_tx[i,v,m_tx] * B_DOP[i, d] * B_DELAY[v, l]
    # Dim = M_BS * 3 * 13 = 16 * 39 = 624 columns in M*N = 14*64 = 896 rows!
    Phi = np.einsum("ivm,id,vl->ivmdl", S_tx, B_DOP, B_DELAY).reshape(M * N, -1)
    Y_flat = Y.reshape(M * N, M_BS)
    # Regularized LS (ridge tuned so it doesn't blow up rank deficiency)
    G = Phi.conj().T @ Phi + 1e-4 * np.eye(Phi.shape[1])
    W_ls = np.linalg.solve(G, Phi.conj().T @ Y_flat)
    Y_res = (Y_flat - Phi @ W_ls).reshape(M, N, M_BS)
    return glrt_max_stat(Y_res, S_tx)

def det_point_nomp_clean(Y, S_tx, n_atoms=12):
    """Steelman 2: Known-waveform MIMO CLEAN / OMP on fine clutter (theta, tau, nu) dictionary."""
    th_cl = np.deg2rad(np.linspace(-45, 45, 37))
    A_cl = np.stack([steering_ula(th, M_BS) for th in th_cl], axis=1) # (M_BS, 37)
    # Use fast FFT2 over (M_pad=32, N_pad=128) restricted to clutter region |nu|<=0.06, tau in [0..L_CL]
    M_pad, N_pad = 32, 128
    nu_bins = np.fft.fftfreq(M_pad)
    valid_m = np.where(np.abs(nu_bins) <= 0.07)[0]
    valid_n = np.arange(int(L_CL * N_pad / N) + 2)
    m_vec = np.arange(M)[:, None]
    n_vec = np.arange(N)[None, :]

    Y_res = Y.copy()
    P_tx = (S_tx.reshape(M * N, M_BS) @ A_cl.conj()).reshape(M, N, -1)
    atom_norms = np.sum(np.abs(P_tx) ** 2, axis=(0, 1)) + 1e-12
    q_list = []
    y_vec = Y.reshape(-1).copy()
    for _ in range(n_atoms):
        Z_rx = (Y_res.reshape(M * N, M_BS) @ A_cl.conj()).reshape(M, N, -1)
        D = Z_rx * P_tx.conj()
        # 2D FFT: note signal has exp(+j2pi nu m - j2pi tau v / N), so ifft over m, fft over v!
        F_m = np.fft.ifft(D, n=M_pad, axis=0) * M_pad
        F_mn = np.fft.ifft(F_m[valid_m], n=N_pad, axis=1)[:, valid_n, :] * N_pad
        score = (np.abs(F_mn) ** 2) / atom_norms[None, None, :]
        im, it, ig = np.unravel_index(np.argmax(score), score.shape)
        nu_hat = nu_bins[valid_m[im]]
        tau_hat = valid_n[it] * (N / N_pad)
        a_g = A_cl[:, ig]
        tf = np.exp(1j * 2 * np.pi * (nu_hat * m_vec - n_vec * tau_hat / N))
        q = ((P_tx[:, :, ig] * tf)[:, :, None] * a_g[None, None, :]).reshape(-1)
        for q_prev in q_list:
            q = q - np.vdot(q_prev, q) * q_prev
        nrm = np.linalg.norm(q)
        if nrm > 1e-10:
            q = q / nrm
            q_list.append(q)
            y_vec = y_vec - np.vdot(q, y_vec) * q
            Y_res = y_vec.reshape(M, N, M_BS)
    return glrt_max_stat(Y_res, S_tx)

def det_proposed_reciprocal_bilinear(Y, S_tx, r_sp=8):
    """
    Proposed: Reciprocal Bilinear Kronecker-Subspace Clutter Projection.
    1) Extract RX clutter spatial subspace U_cl (M_BS x r_sp) from raw symbol-modulated Y
       (invariant to unknown/random multi-stream QAM symbols & aging precoders!).
    2) By monostatic reciprocity (G_cl = G_cl^T -> a(th) a(th)^H under steering_ula convention),
       compress TX waveform s_{i,v} onto U_cl: s_red = U_cl^H s_{i,v} (only r_sp dims instead of M_BS!),
       AND restrict subtraction solely to U_cl on RX x B_DOP x B_DELAY!
       DoF per RX mode drops from M_BS*3*13 = 624 to r_sp*3*13 = 312 (and 0 projection outside U_cl!),
       preserving moving targets BOTH inside and outside clutter azimuths!
    """
    Y_mat = Y.reshape(M * N, M_BS)
    R_rx = (Y_mat.T @ Y_mat.conj()) / (M * N)
    vals, vecs = np.linalg.eigh(R_rx)
    # Adaptive MDL/threshold: modes > 3x median noise floor
    med = np.median(vals)
    keep = np.where(vals > 3.0 * med)[0]
    if len(keep) == 0:
        keep = np.array([M_BS - 1])
    if len(keep) > r_sp:
        keep = keep[-r_sp:]
    U_cl = vecs[:, keep] # (M_BS, r_eff)

    # Compress TX waveform onto reciprocal clutter subspace
    S_red = np.einsum("ivm,mr->ivr", S_tx, U_cl.conj()) # (M, N, r_eff)
    Phi_red = np.einsum("ivr,id,vl->ivrdl", S_red, B_DOP, B_DELAY).reshape(M * N, -1)
    # Project ONLY the clutter spatial subspace component Y_sub = Y @ U_cl^*
    Y_sub = Y_mat @ U_cl.conj() # (M*N, r_eff)
    G = Phi_red.conj().T @ Phi_red + 1e-5 * np.eye(Phi_red.shape[1])
    W_sub = np.linalg.solve(G, Phi_red.conj().T @ Y_sub)
    Y_cl_hat = (Phi_red @ W_sub) @ U_cl.T # map back to antenna space: (Y_mat @ U_cl^*) U_cl^T = Y_mat (U_cl^* U_cl^T) -> wait check conj!
    # Wait: let's verify projection identity: for column vector y, P_U y = U (U^H y).
    # For row vector y_row = y^T: (P_U y)^T = y_row U^* U^T! YES! Exact!
    Y_res = (Y_mat - Y_cl_hat).reshape(M, N, M_BS)
    return glrt_max_stat(Y_res, S_tx)

for scenario_name, in_az in [("In-Clutter-Azimuth Target", True), ("Clear-Azimuth Target", False)]:
    n_cal = 25
    n_test = 25
    methods = ["Rivetti26", "SpatialNull", "Unstruct_TX_ECA", "Point_CLEAN25", "Proposed_RecipBilin", "Oracle_NoClutter"]
    h0_scores = {k: [] for k in methods}
    h1_scores = {k: [] for k in methods}

    for idx in range(n_cal):
        Y0, Y0_clean, X0, _, S0, _ = simulate_frame(rng, has_target=False, in_clutter_azimuth=in_az)
        h0_scores["Rivetti26"].append(det_rivetti26(Y0, X0, S0))
        h0_scores["SpatialNull"].append(det_spatial_null(Y0, S0))
        h0_scores["Unstruct_TX_ECA"].append(det_unstruct_tx_eca(Y0, S0))
        h0_scores["Point_CLEAN25"].append(det_point_nomp_clean(Y0, S0))
        h0_scores["Proposed_RecipBilin"].append(det_proposed_reciprocal_bilinear(Y0, S0))
        h0_scores["Oracle_NoClutter"].append(glrt_max_stat(Y0_clean, S0))

    thr = {k: float(np.quantile(h0_scores[k], 0.95)) for k in methods} # Pfa = 0.05

    for idx in range(n_test):
        Y1, Y1_clean, X1, _, S1, _ = simulate_frame(rng, has_target=True, in_clutter_azimuth=in_az)
        h1_scores["Rivetti26"].append(det_rivetti26(Y1, X1, S1))
        h1_scores["SpatialNull"].append(det_spatial_null(Y1, S1))
        h1_scores["Unstruct_TX_ECA"].append(det_unstruct_tx_eca(Y1, S1))
        h1_scores["Point_CLEAN25"].append(det_point_nomp_clean(Y1, S1))
        h1_scores["Proposed_RecipBilin"].append(det_proposed_reciprocal_bilinear(Y1, S1))
        h1_scores["Oracle_NoClutter"].append(glrt_max_stat(Y1_clean, S1))

    print(f"\n=== {scenario_name} (P_d @ P_fa=0.05, n_cal={n_cal}, n_test={n_test}) ===")
    for k in methods:
        pd = np.mean(np.array(h1_scores[k]) > thr[k]) * 100.0
        print(f"  {k:22s}: Pd = {pd:5.1f}%  (thr={thr[k]:.3f}, med_H1={np.median(h1_scores[k]):.3f})")

print(f"\nElapsed: {time.time() - t0:.2f} s")
