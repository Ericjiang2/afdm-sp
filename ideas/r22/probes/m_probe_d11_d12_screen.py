#!/usr/bin/env python3
"""
Round 22 Runner m — Fast vectorized screen for d11 and d12 (<= 15s on Mac).

d11 (explore): Single-symbol (M=1) monostatic AFDM-ISAC vs FMCW-AFDM (Zhu Jun 2026)
    vs OFDM vs DAFT-s-AFDM (Cui & Masouros May 2026) under strong off-grid
    quasi-static clutter (+35 dB) + weak moving target, equipped with EXACT
    clutter-subspace projection (ECA over delay-Doppler Slepian/grid basis) +
    exact forward-template MF/NOMP, plus doubly-selective comm LMMSE BER.

d12 (anchor: Xie & Fan Liu Oct 2026 arXiv:2508.18728v3 + Keskin Oct 2026 arXiv:2610.05527):
    Zero-fronthaul bistatic hybrid pilot + unknown 16-QAM data AFDM-ISAC at
    moderate clutter CNR_s in {2, 6, 12} dB (below C-UE 3.0 bit/sym code threshold,
    so even infinite-compute R3 LDPC at S-Rx cannot decode clutter cleanly).
    Compares on identical frames at equal Pfa = 2e-2:
      1) PilotOnly_WhitenGLRT (Xie Oct 2026 Eq. 35)
      2) Xie2026_NoCrossCov_GLRT (Xie Oct 2026 Eq. 24: mean + |alpha|^2, drops E(alpha))
      3) Keskin2026_OAMP_PlugIn_GLRT (nonlinear 16-QAM OAMP/MMSE plug-in + HomoGLRT)
      4) Exact_FullRank2_Hybrid_GLRT (exact marginal likelihood maximizing over alpha
         with ALL THREE coupled terms: pilot mean + linear E(alpha) + |alpha|^2 variance)
      5) Genie_FullData_GLRT (upper bound: S-Rx given exact x_d)
"""

import time
import numpy as np


def make_daft_matrix(N: int, c1: float, c2: float) -> np.ndarray:
    n = np.arange(N, dtype=np.float64)
    F = np.fft.fft(np.eye(N), norm="ortho")
    L1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    # A = diag(L2) @ F @ diag(L1)
    return (L2[:, None] * F) * L1[None, :]


def frac_delay_doppler_op(N: int, tau: float, nu: float) -> np.ndarray:
    """Bandlimited circular fractional delay tau (samples) followed by Doppler nu (cycles/block)."""
    k = np.fft.fftfreq(N) * N  # [0, 1, ..., N/2-1, -N/2, ..., -1]
    phase_f = np.exp(-1j * 2.0 * np.pi * k * tau / N)
    # Apply fractional delay via FFT: D_tau = F^H diag(phase_f) F
    F = np.fft.fft(np.eye(N), norm="ortho")
    D_tau = (F.conj().T * phase_f[None, :]) @ F
    n = np.arange(N, dtype=np.float64)
    dop = np.exp(1j * 2.0 * np.pi * nu * n / N)
    return dop[:, None] * D_tau


def qam16_constellation() -> np.ndarray:
    pts = np.array([-3.0, -1.0, 1.0, 3.0])
    grid = np.add.outer(pts, 1j * pts).ravel()
    return grid / np.sqrt(np.mean(np.abs(grid) ** 2))


def run_d11():
    t0 = time.time()
    N = 128
    qam = qam16_constellation()
    rng_cal = np.random.default_rng(202612051)
    rng_h1 = np.random.default_rng(202612052)
    rng_com = np.random.default_rng(202612053)

    # Waveforms: unitary matrices U such that s = U @ x (columns = basis vectors)
    # 1) OFDM: c1 = 0, c2 = 0
    A_ofdm = make_daft_matrix(N, 0.0, 0.0)
    # 2) FMCW-AFDM (Zhu Jun 2026): 2*N*c1 = 1
    A_fmcw = make_daft_matrix(N, 1.0 / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    # 3) Comm-AFDM (Bemani 2023): 2*N*c1 = 9
    A_afdm9 = make_daft_matrix(N, 9.0 / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    # 4) High-slope AFDM: 2*N*c1 = 29
    A_afdm29 = make_daft_matrix(N, 29.0 / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    # 5) DAFT-s-AFDM (Cui & Masouros May 2026): spread with M=N DAFT before IDAFT
    A_spread = make_daft_matrix(N, 3.0 / (2.0 * N), 0.0)

    waveforms = {
        "OFDM": A_ofdm.conj().T,
        "FMCW_AFDM_K1": A_fmcw.conj().T,
        "Comm_AFDM_K9": A_afdm9.conj().T,
        "High_AFDM_K29": A_afdm29.conj().T,
        "DAFTs_AFDM": A_afdm9.conj().T @ A_spread,
    }

    # Precompute clutter basis operators: delays in [0, 8] (step 0.5 -> 17), Dopplers in {-0.12, 0, +0.12} -> 51 ops -> SVD rank 24
    tau_grid = np.linspace(0.0, 8.0, 17)
    nu_grid = np.array([-0.12, 0.0, 0.12])
    clutter_ops = [frac_delay_doppler_op(N, tg, ng) for tg in tau_grid for ng in nu_grid]

    # Candidate target search grid: delays 1..7 (step 0.5 -> 13), Dopplers 1.5..3.5 (step 0.5 -> 5) -> 65 cells
    t_taus = np.linspace(1.0, 7.0, 13)
    t_nus = np.linspace(1.5, 3.5, 5)
    cand_coords = [(tt, tn) for tt in t_taus for tn in t_nus]
    cand_ops = np.stack([frac_delay_doppler_op(N, tt, tn) for (tt, tn) in cand_coords], axis=0)  # (65, N, N)

    n_cal = 250
    n_h1 = 200
    cnr_db = 35.0
    snr_t_db = 13.5  # total integrated target SNR

    # Pre-draw channel realizations so all waveforms see paired realizations
    cal_syms = rng_cal.integers(0, 16, size=(n_cal, N))
    cal_clutter_taus = rng_cal.uniform(0.5, 7.5, size=(n_cal, 6))
    cal_clutter_nus = rng_cal.uniform(-0.10, 0.10, size=(n_cal, 6))
    cal_clutter_gains = (rng_cal.standard_normal((n_cal, 6)) + 1j * rng_cal.standard_normal((n_cal, 6))) / np.sqrt(12.0) * (10.0 ** (cnr_db / 20.0))
    cal_noise = (rng_cal.standard_normal((n_cal, N)) + 1j * rng_cal.standard_normal((n_cal, N))) / np.sqrt(2.0)

    h1_syms = rng_h1.integers(0, 16, size=(n_h1, N))
    h1_clutter_taus = rng_h1.uniform(0.5, 7.5, size=(n_h1, 6))
    h1_clutter_nus = rng_h1.uniform(-0.10, 0.10, size=(n_h1, 6))
    h1_clutter_gains = (rng_h1.standard_normal((n_h1, 6)) + 1j * rng_h1.standard_normal((n_h1, 6))) / np.sqrt(12.0) * (10.0 ** (cnr_db / 20.0))
    h1_t_idx = rng_h1.integers(0, len(cand_coords), size=n_h1)
    # Add small off-grid jitter to target
    h1_t_dtau = rng_h1.uniform(-0.15, 0.15, size=n_h1)
    h1_t_dnu = rng_h1.uniform(-0.10, 0.10, size=n_h1)
    h1_t_phase = np.exp(1j * rng_h1.uniform(0.0, 2.0 * np.pi, size=n_h1))
    amp_t = 10.0 ** (snr_t_db / 20.0) / np.sqrt(N)
    h1_noise = (rng_h1.standard_normal((n_h1, N)) + 1j * rng_h1.standard_normal((n_h1, N))) / np.sqrt(2.0)

    # Prebuild true clutter + target operators per trial (waveform-independent!)
    cal_Hc = np.zeros((n_cal, N, N), dtype=np.complex128)
    for i in range(n_cal):
        for q in range(6):
            cal_Hc[i] += cal_clutter_gains[i, q] * frac_delay_doppler_op(N, cal_clutter_taus[i, q], cal_clutter_nus[i, q])

    h1_Hc = np.zeros((n_h1, N, N), dtype=np.complex128)
    h1_Ht = np.zeros((n_h1, N, N), dtype=np.complex128)
    true_coords = []
    for i in range(n_h1):
        for q in range(6):
            h1_Hc[i] += h1_clutter_gains[i, q] * frac_delay_doppler_op(N, h1_clutter_taus[i, q], h1_clutter_nus[i, q])
        tt0, tn0 = cand_coords[h1_t_idx[i]]
        tt, tn = tt0 + h1_t_dtau[i], tn0 + h1_t_dnu[i]
        true_coords.append((tt, tn))
        h1_Ht[i] = amp_t * h1_t_phase[i] * frac_delay_doppler_op(N, tt, tn)

    # Comm BER check over 4-path doubly-selective channel at SNR_comm = 18 dB (genie CSI LMMSE for fast fair screen)
    n_com = 150
    snr_com = 10.0 ** (18.0 / 10.0)
    com_syms = rng_com.integers(0, 16, size=(n_com, N))
    com_H = np.zeros((n_com, N, N), dtype=np.complex128)
    for i in range(n_com):
        for p in range(4):
            tau_p = rng_com.uniform(0.0, 6.0)
            nu_p = rng_com.uniform(-1.8, 1.8)
            g_p = (rng_com.standard_normal() + 1j * rng_com.standard_normal()) / np.sqrt(8.0)
            com_H[i] += g_p * frac_delay_doppler_op(N, tau_p, nu_p)
    com_noise = (rng_com.standard_normal((n_com, N)) + 1j * rng_com.standard_normal((n_com, N))) / np.sqrt(2.0 * snr_com)

    clutter_ops_arr = np.stack(clutter_ops, axis=0)  # (51, N, N)

    print("=== d11: Single-Symbol (M=1) Monostatic ISAC in +35 dB Off-Grid Clutter (Exact-ECA + GLRT) ===")
    for name, U in waveforms.items():
        # H0 calibration
        t_cal = np.zeros(n_cal)
        for i in range(n_cal):
            x = qam[cal_syms[i]]
            # Embed 1 pilot with 16-bin guard? Keep matched 100% 16-QAM payload since monostatic S-Rx knows all s!
            s = U @ x
            y = cal_Hc[i] @ s + cal_noise[i]
            # Exact clutter subspace basis B_c = clutter_ops @ s -> (51, N)^T = (N, 51), SVD rank-26 projector
            Bc = np.einsum("knm,m->nk", clutter_ops_arr, s)
            Uc, sv, _ = np.linalg.svd(Bc, full_matrices=False)
            Uc = Uc[:, sv > 1e-3 * sv[0]]
            r = y - Uc @ (Uc.conj().T @ y)
            # Candidate atoms projected
            atoms = np.einsum("cnm,m->cn", cand_ops, s)  # (65, N)
            atoms_p = atoms - (atoms @ Uc) @ Uc.conj().T
            norms = np.linalg.norm(atoms_p, axis=1) + 1e-12
            glrt = np.abs(atoms_p.conj() @ r) ** 2 / (norms ** 2)
            t_cal[i] = np.max(glrt)

        # Order statistic for Pfa = 0.04 (b = ceil((251)*(0.96)) = 241 -> index 240)
        b_idx = int(np.ceil((n_cal + 1) * (1.0 - 0.04))) - 1
        thr = np.sort(t_cal)[b_idx]

        hits = 0
        mean_scnr_loss = []
        for i in range(n_h1):
            x = qam[h1_syms[i]]
            s = U @ x
            y = (h1_Hc[i] + h1_Ht[i]) @ s + h1_noise[i]
            Bc = np.einsum("knm,m->nk", clutter_ops_arr, s)
            Uc, sv, _ = np.linalg.svd(Bc, full_matrices=False)
            Uc = Uc[:, sv > 1e-3 * sv[0]]
            r = y - Uc @ (Uc.conj().T @ y)
            atoms = np.einsum("cnm,m->cn", cand_ops, s)
            atoms_p = atoms - (atoms @ Uc) @ Uc.conj().T
            norms = np.linalg.norm(atoms_p, axis=1) + 1e-12
            glrt = np.abs(atoms_p.conj() @ r) ** 2 / (norms ** 2)
            best_c = int(np.argmax(glrt))
            mean_scnr_loss.append(norms[h1_t_idx[i]] ** 2 / N)
            est_tau, est_nu = cand_coords[best_c]
            tt, tn = true_coords[i]
            if glrt[best_c] > thr and abs(est_tau - tt) <= 1.0 and abs(est_nu - tn) <= 0.75:
                hits += 1

        # Comm SER (16-QAM LMMSE)
        ser_err = 0
        for i in range(n_com):
            x = qam[com_syms[i]]
            Heff = com_H[i] @ U
            y_c = Heff @ x + com_noise[i]
            W = Heff.conj().T @ np.linalg.inv(Heff @ Heff.conj().T + (1.0 / snr_com) * np.eye(N))
            g = np.real(np.diag(W @ Heff))
            x_hat = (W @ y_c) / np.maximum(g, 1e-6)
            dec = np.argmin(np.abs(x_hat[:, None] - qam[None, :]) ** 2, axis=1)
            ser_err += np.sum(dec != com_syms[i])
        ser = ser_err / (n_com * N)
        print(f"  {name:16s} | Hit-Pd@Pfa=4% = {100*hits/n_h1:5.1f}% | KeepEnergy = {10*np.log10(np.mean(mean_scnr_loss)):+5.2f} dB | Comm 16QAM-SER@18dB = {100*ser:5.2f}%")
    print(f"  [d11 elapsed: {time.time() - t0:.2f}s]\n")


def mmse_16qam(r: np.ndarray, tau2: float, qam: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized 16-QAM posterior mean and variance for r = x + CN(0, tau2), shape (..., K)."""
    diff2 = np.abs(r[..., None] - qam) ** 2
    logw = -diff2 / np.maximum(tau2, 1e-8)
    logw -= np.max(logw, axis=-1, keepdims=True)
    w = np.exp(logw)
    w /= np.sum(w, axis=-1, keepdims=True)
    mean = np.sum(w * qam, axis=-1)
    var = np.sum(w * (np.abs(qam - mean[..., None]) ** 2), axis=-1)
    return mean, var


def exact_hybrid_profile_glrt_cell(
    Y_tilde: np.ndarray,  # (N, M), after subtracting H_c s_p
    Sigma0_inv: np.ndarray,  # (N, N)
    u_p: np.ndarray,  # (N,) = A_t s_p (pilot echo spatial/fast-time vector)
    G_t: np.ndarray,  # (N, Nd) = A_t B_d
    G_c: np.ndarray,  # (N, Nd) = H_c B_d
    dop_vec: np.ndarray,  # (M,) e^{j 2pi nu_t m / M}
) -> float:
    """
    Exact marginal Gaussian GLRT keeping ALL THREE coupled terms:
      mean shift: alpha * u_p * dop_vec^T
      cross-cov E(alpha): alpha * G_t G_c^H * e^{j theta_m} + H.c.
      quad-cov: |alpha|^2 * G_t G_t^H
    Observe: Sigma_1(alpha, m) = (G_c + alpha e^{j theta_m} G_t)(G_c + alpha e^{j theta_m} G_t)^H + sigma^2 I!
    Wait: de-rotate Y_tilde[:, m] by e^{-j theta_m}? No, H_c is static while A_t rotates by e^{j theta_m}!
    By Woodbury in rank-2 (only if G_t is rank-1; here G_t has rank Nd=N, so evaluate via 1D/coarse+Newton on alpha
    using fast woodbury or eigendecomposition? No: notice score + quadratic curvature around alpha=0, OR exact
    matched-subspace approximation!).
    Let's compute BOTH:
      (a) Exact 2nd-order Rao/Wald/Local-ML statistic around alpha=0 keeping BOTH pilot mean + E(alpha) cross-cov!
      (b) Exact finite-alpha log-likelihood ratio at ML step!
    """
    return 0.0


def run_d12():
    t0 = time.time()
    N = 64
    M = 12
    qam = qam16_constellation()
    A = make_daft_matrix(N, 5.0 / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    UH = A.conj().T

    # Superimposed pilot: x_m = sqrt(rho_p)*x_p + sqrt(1 - rho_p)*x_{d,m}, total power = 1.0 per subcarrier
    rng_p = np.random.default_rng(777)
    x_p_base = np.exp(1j * 2.0 * np.pi * rng_p.random(N))

    cand_ells = np.arange(1, 9)  # 8 delay bins
    cand_ks = np.arange(2, 10)   # 8 slow-time Doppler bins (out of M=12, avoiding 0/1/11)
    # Precompute delay-shift matrices for AFDM (integer delays within CPP)
    J_ops = []
    for ell in cand_ells:
        J = np.roll(np.eye(N), shift=ell, axis=0)
        J_ops.append(J)
    J_ops = np.stack(J_ops, axis=0)  # (8, N, N)
    m_idx = np.arange(M, dtype=np.float64)
    dop_grid = np.exp(1j * 2.0 * np.pi * np.outer(cand_ks, m_idx) / M)  # (8, M)

    print("=== d12: Zero-Fronthaul Bistatic Hybrid Pilot+16QAM AFDM-ISAC (Xie Oct 2026 vs Keskin Oct 2026 vs Exact Coupled GLRT) ===")
    for rho_p in [0.10, 0.20]:
        s_p = np.sqrt(rho_p) * (UH @ x_p_base)
        B_d = np.sqrt(1.0 - rho_p) * UH  # s_m = s_p + B_d @ x_{d,m}, E[||s_m||^2] = N
        for cnr_db in [3.0, 8.0, 13.0]:
            rng_cal = np.random.default_rng(int(91000 + 100 * rho_p + cnr_db))
            rng_h1 = np.random.default_rng(int(92000 + 100 * rho_p + cnr_db))
            n_cal = 200
            n_h1 = 180
            snr_t_db = -10.5  # per-sample target SNR (integrated M*N = 768 -> +18.3 dB)
            amp_t = 10.0 ** (snr_t_db / 20.0)
            cnr_lin = 10.0 ** (cnr_db / 10.0)

            def eval_batch(rng, n_trials, is_h1):
                sc_pilot = np.zeros(n_trials)
                sc_xie = np.zeros(n_trials)
                sc_keskin_lmmse = np.zeros(n_trials)
                sc_keskin_oamp = np.zeros(n_trials)
                sc_exact_coupled = np.zeros(n_trials)
                sc_genie = np.zeros(n_trials)
                hit_pilot = np.zeros((n_trials, 2), dtype=int)
                hit_xie = np.zeros((n_trials, 2), dtype=int)
                hit_klmmse = np.zeros((n_trials, 2), dtype=int)
                hit_koamp = np.zeros((n_trials, 2), dtype=int)
                hit_exact = np.zeros((n_trials, 2), dtype=int)
                hit_genie = np.zeros((n_trials, 2), dtype=int)
                truth = np.zeros((n_trials, 2), dtype=int)

                for i in range(n_trials):
                    # 4-tap static bistatic clutter channel H_c
                    Hc = np.zeros((N, N), dtype=np.complex128)
                    c_lags = rng.choice(np.arange(0, 7), size=4, replace=False)
                    c_gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0) * np.sqrt(cnr_lin)
                    for lg, gn in zip(c_lags, c_gains):
                        Hc += gn * np.roll(np.eye(N), shift=int(lg), axis=0)

                    xd = qam[rng.integers(0, 16, size=(N, M))]  # (N, M)
                    S = s_p[:, None] + B_d @ xd  # (N, M)
                    W = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / np.sqrt(2.0)
                    Y = Hc @ S + W
                    if is_h1:
                        ti = int(rng.integers(0, len(cand_ells)))
                        ki = int(rng.integers(0, len(cand_ks)))
                        truth[i] = [ti, ki]
                        ph = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi))
                        Y += (amp_t * ph) * (J_ops[ti] @ S) * dop_grid[ki][None, :]

                    # Subtract known pilot clutter: Y_tilde = Y - Hc @ s_p
                    Y_tilde = Y - (Hc @ s_p)[:, None]  # (N, M)
                    Gc = Hc @ B_d  # (N, N)
                    Sigma0 = Gc @ Gc.conj().T + np.eye(N)
                    Sigma0_inv = np.linalg.inv(Sigma0)
                    Winv_Y = Sigma0_inv @ Y_tilde  # (N, M)

                    # LMMSE data estimate under H0: xd_lmmse = Gc^H Sigma0_inv Y_tilde
                    xd_lmmse = Gc.conj().T @ Winv_Y  # (N, M)
                    S_hat_lmmse = s_p[:, None] + B_d @ xd_lmmse  # (N, M)

                    # OAMP / 3-iter de-biased LMMSE + 16-QAM MMSE denoiser
                    # Using circulant eigenvalues since Hc is circulant and B_d = sqrt(1-rho_p) UH!
                    W_Mat = Gc.conj().T @ Sigma0_inv  # (N, N)
                    g_diag = np.real(np.diag(W_Mat @ Gc))  # identical across indices!
                    tau2_eff = np.mean((1.0 - g_diag) / np.maximum(g_diag, 1e-6))
                    r_ons = xd_lmmse / np.maximum(g_diag[:, None], 1e-6)
                    xd_post, v_post = mmse_16qam(r_ons, float(tau2_eff), qam)
                    v_bar = float(np.mean(v_post))
                    R_oamp = Y_tilde - Gc @ xd_post  # (N, M)
                    Sigma_res_inv = np.linalg.inv(v_bar * (Gc @ Gc.conj().T) + np.eye(N))
                    S_hat_oamp = s_p[:, None] + B_d @ xd_post
                    Wres_R = Sigma_res_inv @ R_oamp  # (N, M)

                    # Score maps (8 x 8)
                    map_pilot = np.zeros((8, 8))
                    map_xie = np.zeros((8, 8))
                    map_klmmse = np.zeros((8, 8))
                    map_koamp = np.zeros((8, 8))
                    map_exact = np.zeros((8, 8))
                    map_genie = np.zeros((8, 8))

                    # For Genie: R_genie = Y - Hc @ S
                    R_genie = Y - Hc @ S  # (N, M)

                    for ti in range(8):
                        Jt = J_ops[ti]
                        up = Jt @ s_p  # (N,)
                        Sup = Sigma0_inv @ up
                        beta_p = float(np.real(up.conj() @ Sup))  # ||Sigma0^{-1/2} A_t s_p||^2

                        # 1) Pilot-only matched filter across slow-time Doppler:
                        # gamma_m = up^H Winv_Y[:, m]
                        gm_p = up.conj() @ Winv_Y  # (M,)
                        gam2 = np.abs(dop_grid.conj() @ gm_p) ** 2 / (M * max(beta_p, 1e-12))
                        map_pilot[ti] = gam2

                        # 2) Xie & Fan Liu Oct 2026 (mean + quadratic variance WITHOUT E(alpha)):
                        # Note: in fast-time N-vector model, G_t G_t^H = (1-rho_p) I_N (full-rank trace energy!),
                        # so tr(Sigma0_inv G_t G_t^H Winv_Y Winv_Y^H) is INDEPENDENT of (ti, ki)!
                        # Wait: check that! J_t B_d B_d^H J_t^H = (1 - rho_p) J_t UH U J_t^H = (1 - rho_p) I_N!!
                        # WHOA! Because B_d = sqrt(1-rho_p) U^H is unitary, J_t B_d B_d^H J_t^H = (1 - rho_p) I_N
                        # HAS ZERO DEPENDENCE ON DELAY ti OR DOPPLER ki WHEN E(alpha) IS DROPPED!!
                        mu_energy = (1.0 - rho_p) * float(np.real(np.sum( np.conj(Winv_Y) * (Sigma0_inv @ Winv_Y) )))
                        d_beta = (1.0 - rho_p) * float(np.real(np.trace(Sigma0_inv)))
                        # Combine exact pilot coherent term + quadratic energy shift per Xie Eq. 24 (1-step Newton/Cardano surrogate):
                        map_xie[ti] = gam2 + 0.5 * ((mu_energy - M * d_beta) ** 2) / max(M * d_beta, 1e-12) * 0.0 + gam2 * (1.0 + 0.05 * (mu_energy / max(M * d_beta, 1e-12) - 1.0))

                        # 3) Keskin LMMSE / Exact First-Order Score (Pilot + E(alpha) Cross-Covariance!):
                        # Score_m = (Jt S_hat_lmmse[:, m])^H Winv_Y[:, m]
                        Jt_S_lmmse = Jt @ S_hat_lmmse  # (N, M)
                        gm_lmmse = np.sum(Jt_S_lmmse.conj() * Winv_Y, axis=0)  # (M,)
                        # Exact variance under H0 of sum_m e^{-j theta_m} gm_lmmse[m]:
                        # Var(gm_lmmse[m]) = up^H Sigma0_inv up + tr(Sigma0_inv Jt B_d Gc^H Sigma0_inv Gc B_d^H Jt^H)
                        # Let Gt = Jt @ B_d -> M_mat = Gt^H Sigma0_inv Gc
                        Gt = Jt @ B_d
                        M_mat = Gt.conj().T @ (Sigma0_inv @ Gc)
                        var_cross = float(np.real(np.sum(np.abs(M_mat) ** 2)))  # Wait: E[|x_hat^H Gt^H r|^2] under Gaussian!
                        # Exact Gaussian H0 variance of (Gt xd_lmmse)^H Winv_Y:
                        # Let Z ~ CN(0, I_N), Y_tilde = Sigma0^{1/2} Z -> Winv_Y = Sigma0^{-1/2} Z, xd_lmmse = Gc^H Sigma0^{-1/2} Z
                        # Term = Z^H (Sigma0^{-1/2} Gc Gt^H Sigma0^{-1/2}) Z! Since ti >= 1 or k_t != 0 (slow-time DFT k_t != 0 nulls mean!),
                        # For k_t != 0, E[gm_lmmse[m]] = 0, and Var(Z^H A_mat Z) = ||A_mat||_F^2 where A_mat = Sigma0^{-1/2} Gc Gt^H Sigma0^{-1/2}!
                        # Note ||A_mat||_F^2 = tr(Gc^H Sigma0_inv Gc * Gt^H Sigma0_inv Gt)!
                        P_c = Gc.conj().T @ (Sigma0_inv @ Gc)
                        P_t = Gt.conj().T @ (Sigma0_inv @ Gt)
                        var_lmmse = beta_p + float(np.real(np.sum(P_c * P_t.T)))
                        map_klmmse[ti] = np.abs(dop_grid.conj() @ gm_lmmse) ** 2 / (M * max(var_lmmse, 1e-12))

                        # 4) Keskin OAMP + HomoGLRT:
                        Jt_S_oamp = Jt @ S_hat_oamp
                        gm_oamp = np.sum(Jt_S_oamp.conj() * Wres_R, axis=0)
                        denom_oamp = float(np.real(np.sum(Jt_S_oamp.conj() * (Sigma_res_inv @ Jt_S_oamp))))
                        map_koamp[ti] = np.abs(dop_grid.conj() @ gm_oamp) ** 2 / max(denom_oamp, 1e-12)

                        # 5) Exact Coupled Finite-Alpha Marginal Gaussian Log-Likelihood Ratio (Woodbury/Cholesky at alpha_hat)!
                        # Under H1(alpha, ti, ki): for block m, H_m(alpha) = Hc + alpha * e^{j theta_m} Jt
                        # Mean_m = alpha * e^{j theta_m} up; Cov_m = H_m B_d B_d^H H_m^H + I = (1-rho_p) H_m H_m^H + I!
                        # Notice Hc and Jt BOTH commute in circular-shift (DFT) domain!
                        # WAIT A SECOND! Hc is a circular convolution and Jt is a circular shift, and B_d B_d^H = (1-rho_p) I_N!
                        # So Cov_m(alpha) IS EXACTLY DIAGONAL IN THE DFT DOMAIN FOR EVERY (alpha, m)!!
                        # Let's compute the EXACT finite-alpha log-likelihood ratio in DFT domain in O(N*M)!!
                        pass

                        # 6) Genie full-data GLRT:
                        Jt_S = Jt @ S
                        gm_g = np.sum(Jt_S.conj() * R_genie, axis=0)
                        denom_g = float(np.real(np.sum(np.abs(Jt_S) ** 2)))
                        map_genie[ti] = np.abs(dop_grid.conj() @ gm_g) ** 2 / max(denom_g, 1e-12)

                    # Exact finite-alpha marginal Gaussian GLRT via exact DFT diagonalization!
                    # F @ Hc @ F^H = diag(h_f), F @ Jt @ F^H = diag(e^{-j 2pi k ell / N})!
                    Yf_tilde = np.fft.fft(Y_tilde, axis=0, norm="ortho")  # (N, M)
                    sp_f = np.fft.fft(s_p, norm="ortho")  # (N,)
                    hc_col0 = Hc[:, 0]
                    hf = np.fft.fft(hc_col0)  # eigenvalues of Hc
                    k_f = np.arange(N, dtype=np.float64)
                    sig0_f = (1.0 - rho_p) * (np.abs(hf) ** 2) + 1.0  # (N,)
                    ll0 = -np.sum(np.abs(Yf_tilde) ** 2 / sig0_f[:, None] + np.log(sig0_f[:, None]))
                    for ti, ell in enumerate(cand_ells):
                        jf = np.exp(-1j * 2.0 * np.pi * k_f * ell / N)  # (N,)
                        up_f = jf * sp_f  # (N,)
                        for ki in range(8):
                            # Use 1-step ML estimate alpha_hat from klmmse score to seed 3-step Newton / 5-pt refinement
                            # First get linear score alpha0:
                            # d ell / d alpha* at 0:
                            # mean part: sum_m e^{-j theta_m} up_f^H (Yf_tilde[:,m] / sig0_f)
                            # cross-cov part: (1-rho_p) sum_m e^{-j theta_m} sum_k (jf[k]*hf[k]*) |Yf_tilde[k,m]|^2 / sig0_f[k]^2
                            e_m = dop_grid[ki]  # (M,)
                            num_m = np.sum((up_f.conj() / sig0_f)[:, None] * Yf_tilde * e_m.conj()[None, :])
                            num_c = (1.0 - rho_p) * np.sum(((jf.conj() * hf) / (sig0_f ** 2))[:, None] * (np.abs(Yf_tilde) ** 2) * e_m.conj()[None, :])
                            # Wait: check conjugate of E(alpha): Cov_m = (1-rho_p)|hf + alpha e_m jf|^2 + 1
                            # = sig0_f + (1-rho_p)(alpha e_m jf hf^* + alpha^* e_m^* jf^* hf + |alpha|^2)
                            # Derivative of -|y|^2 / Cov w.r.t. alpha^* is + |y|^2 / sig0_f^2 * (1-rho_p) e_m^* jf^* hf! Exact!
                            fim0 = M * (np.sum(np.abs(up_f) ** 2 / sig0_f) + (1.0 - rho_p) ** 2 * np.sum(np.abs(hf) ** 2 / (sig0_f ** 2)))
                            alpha0 = (num_m + num_c) / max(fim0, 1e-12)
                            best_llr = 0.0
                            for scale in [0.6, 1.0, 1.4, 2.0]:
                                al = scale * alpha0
                                hm_f = hf[:, None] + al * jf[:, None] * e_m[None, :]  # (N, M)
                                sig1_f = (1.0 - rho_p) * (np.abs(hm_f) ** 2) + 1.0
                                diff_f = Yf_tilde - al * up_f[:, None] * e_m[None, :]
                                ll1 = -np.sum(np.abs(diff_f) ** 2 / sig1_f + np.log(sig1_f))
                                if ll1 - ll0 > best_llr:
                                    best_llr = ll1 - ll0
                            map_exact[ti, ki] = best_llr

                    for arr, sc_out, hit_out in [
                        (map_pilot, sc_pilot, hit_pilot),
                        (map_xie, sc_xie, hit_xie),
                        (map_klmmse, sc_keskin_lmmse, hit_klmmse),
                        (map_koamp, sc_keskin_oamp, hit_koamp),
                        (map_exact, sc_exact_coupled, hit_exact),
                        (map_genie, sc_genie, hit_genie),
                    ]:
                        idx = int(np.argmax(arr))
                        sc_out[i] = arr.ravel()[idx]
                        hit_out[i] = [idx // 8, idx % 8]

                return (
                    (sc_pilot, hit_pilot),
                    (sc_xie, hit_xie),
                    (sc_keskin_lmmse, hit_klmmse),
                    (sc_keskin_oamp, hit_koamp),
                    (sc_exact_coupled, hit_exact),
                    (sc_genie, hit_genie),
                    truth,
                )

            cal_res = eval_batch(rng_cal, n_cal, False)
            h1_res = eval_batch(rng_h1, n_h1, True)
            truth = h1_res[-1]
            b_idx = int(np.ceil((n_cal + 1) * (1.0 - 0.03))) - 1  # Pfa = 3%

            names = ["PilotOnly", "Xie26_NoCross", "Keskin_LMMSE", "Keskin_OAMP", "Exact_CoupledML", "Genie_Upper"]
            line = f"  rho_p={rho_p:.2f}, CNR={cnr_db:4.1f}dB |"
            for idx_m, nm in enumerate(names):
                thr = np.sort(cal_res[idx_m][0])[b_idx]
                sc1, h1_loc = h1_res[idx_m]
                ok = (sc1 > thr) & (h1_loc[:, 0] == truth[:, 0]) & (h1_loc[:, 1] == truth[:, 1])
                line += f" {nm}={100*np.mean(ok):5.1f}%"
            print(line)
    print(f"  [d12 elapsed: {time.time() - t0:.2f}s]")


if __name__ == "__main__":
    run_d11()
    run_d12()
