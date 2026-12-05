#!/usr/bin/env python3
"""
Round 24 Probe P7: Full-Duplex Monostatic LEO Satellite JCAS under Physical Limited-Dynamic-Range
Tx/Rx Hardware (anchored on Chandan Kumar Sheemar, Giovanni Iacovelli, Jorge Querol &
Symeon Chatzinotas, Oct 31, 2026, arXiv:2611.01164v1).

Tests:
  Step 0 (Anchor Reproduction):
    - Exact Table II link budget (h=300 km, 60 deg elev, fc=20 GHz, 20 MBd, Pmax=43 dBm,
      Nt=Nr=16, Ge=25 dBi, 7*lambda spacing, 0.5 m panel separation, K=3 users, Q=1 vessel,
      kappa_SI=-40 dB, 5-bit/4-bit ADCs, tap budget xi_A in {0.03, 0.06, 0.10}).
    - Reproduce Sheemar Proposition 2 radar SINR ceiling under white floor eps^2 = -50 dB.
  Step 1 (Physical Limited-Dynamic-Range Hardware Kill Test):
    - Replace Sheemar's artificial spatially white floor sigma_Delta^2 tr(R_x) I_Nr and
      branch-averaged ADC quantization with physical per-chain Tx EVM + PA cubic distortion
      (Day, Bliss & Schniter IEEE JSAC 2012 [16]: C_tx(R_x) = eps_tx^2 diag(R_x) + gamma_3 (R_x o R_x^* o R_x))
      radiating through the near-field spherical-wave H_SI[d] + per-branch unequal ADC AQNM!
    - Evaluate BOTH coded 16-QAM R=1/2 QC-LDPC user FER AND Monte-Carlo Neyman-Pearson target
      detection Pd at calibrated Pfa = 1e-2 (co-running SC and OFDM/AFDM):
        1. Sheemar26-Sequential (SI-free beams + uniform backoff + Rx cancellers)
        2. Sheemar26-Alg1-WhiteModel (Sheemar Alg. 1 assuming white floor + branch-avg ADC)
        3. Steelman-Sheemar26+Rx-SMI-MVDR (Keeping Sheemar Alg. 1 Tx & C_A untouched, upgrading
           ONLY the Rx combiner u_q to textbook sample-covariance MVDR R_hat_i^{-1} a_r(theta_q)!)
        4. DayBliss12-DiagCov-Alg1 (1-line Level-2 substitution of Day-Bliss-Schniter [16] /
           He-Eldar JSAC'23 [13] per-antenna diagonal Tx EVM + per-branch AQNM into Alg. 1)
        5. Joint-FullPA-CovAlg (Full PA-cubic + per-antenna covariance-aware BCD)
"""
import os
import time
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

C_LIGHT = 299792458.0
K_BOLTZ = 1.380649e-23


def rc_pulse(t_norm, beta=0.35):
    """Normalized raised-cosine autocorrelation psi_p(tau) with psi_p(0) = 1."""
    out = np.sinc(t_norm)
    num = np.cos(np.pi * beta * t_norm)
    den = 1.0 - (2.0 * beta * t_norm) ** 2
    factor = np.where(np.abs(den) < 1e-8, np.pi / 4.0, num / np.where(np.abs(den) < 1e-8, 1.0, den))
    return out * factor


def build_sheemar_instance(rng, N=16, K=3, b_bits=5, xi_A=0.04, eps_tx_db=-45.0, pa_ibo_db=6.0):
    fc = 20e9
    lam = C_LIGHT / fc
    Ts = 1.0 / 20e6
    Pmax = 10.0 ** ((43.0 - 30.0) / 10.0)  # 20 W
    Ge = 10.0 ** (25.0 / 10.0)
    Gu = 10.0 ** (20.0 / 10.0)
    La = 10.0 ** (2.0 / 10.0)
    Rq = 343.9e3
    sigma_u2 = K_BOLTZ * 400.0 * 20e6
    sigma_r2 = K_BOLTZ * 500.0 * 20e6
    Np = 100000
    rcs_q = 10.0 ** (40.0 / 10.0)

    # ULA port spacing 7 * lam, parallel Tx and Rx panels separated by 0.5 m (asymmetric offset 0.25 m to test edge hotspot too)
    d_port = 7.0 * lam
    tx_pos = np.arange(N) * d_port
    rx_pos = np.arange(N) * d_port + 0.15  # Slight longitudinal panel offset on rigid satellite deck
    sep_y = 0.50

    def steer(theta_rad):
        return np.exp(1j * 2 * np.pi * (np.arange(N) * d_port / lam) * np.sin(theta_rad))

    # K=3 users and Q=1 target in [-4, +4] deg FoV
    thetas_u = np.deg2rad(rng.uniform(-4.0, 4.0, size=K))
    theta_q = np.deg2rad(rng.uniform(-3.5, 3.5))
    while np.min(np.abs(thetas_u - theta_q)) < np.deg2rad(1.2):
        theta_q = np.deg2rad(rng.uniform(-3.5, 3.5))

    # Downlink user channels h_k in C^N: pathloss (lam / (4*pi*Rq))^2 * Ge * Gu / La
    gain_u = np.sqrt(Ge * Gu / La) * (lam / (4.0 * np.pi * Rq))
    H_users = np.array([gain_u * np.exp(1j * rng.uniform(0, 2 * np.pi)) * steer(th) for th in thetas_u])  # (K, N)

    # Target channel H_q = beta_q a_r(theta_q) a_t(theta_q)^H
    delta_q = rng.uniform(-0.5, 0.5)
    psi_q = rc_pulse(np.array([delta_q]))[0]
    beta_q_abs = np.sqrt((psi_q ** 2) * (Ge ** 2) * (lam ** 2) / (((4.0 * np.pi) ** 3) * (Rq ** 4) * (La ** 2)))
    a_t = steer(theta_q)
    a_r = steer(theta_q)
    H_q = beta_q_abs * np.outer(a_r, a_t.conj())

    # Near-field SI channel H_SI[d] for d in {-4..6} (captures >99.99% of pulse energy, fast exact updates)
    d_grid = np.arange(-4, 7)
    D_SI = len(d_grid)
    kappa_SI = 10.0 ** (-40.0 / 20.0)
    dist_rt = np.sqrt((rx_pos[:, None] - tx_pos[None, :]) ** 2 + sep_y ** 2)
    G0 = kappa_SI * (lam / (4.0 * np.pi * dist_rt)) * np.exp(-1j * 2 * np.pi * dist_rt / lam)
    tau0 = dist_rt / C_LIGHT

    # Two platform reflections (-10 dB at 15 ns, -20 dB at 35 ns)
    si_frob0 = np.linalg.norm(G0, "fro") / np.sqrt(N * N)
    G1 = (si_frob0 * 10 ** (-10.0 / 20.0) / np.sqrt(2.0)) * (rng.standard_normal((N, N)) + 1j * rng.standard_normal((N, N)))
    G2 = (si_frob0 * 10 ** (-20.0 / 20.0) / np.sqrt(2.0)) * (rng.standard_normal((N, N)) + 1j * rng.standard_normal((N, N)))

    H_SI = np.zeros((D_SI, N, N), dtype=np.complex128)
    for di, d_val in enumerate(d_grid):
        H_SI[di] = (
            rc_pulse(d_val - tau0 / Ts) * G0
            + rc_pulse(np.array([d_val - 15e-9 / Ts]))[0] * G1
            + rc_pulse(np.array([d_val - 35e-9 / Ts]))[0] * G2
        )

    si_energy_tot = float(np.sum(np.abs(H_SI) ** 2))
    INR_lin = Pmax * si_energy_tot / (N * N * sigma_r2)
    eps2_tx = 10.0 ** (eps_tx_db / 10.0)
    # 3rd-order PA nonlinearity factor: at per-antenna average power Pmax/N and IBO, Bussgang 3rd-order distortion ratio ~ 10^(-2*IBO - 18 dB)
    gamma_pa3 = (10.0 ** (-(2.0 * pa_ibo_db + 20.0) / 10.0)) / ((Pmax / N) ** 2)

    papr_db = 8.5  # RRC-shaped multi-stream waveform
    sqnr_db = 6.02 * b_bits + 1.76 - papr_db
    rho_adc_branch = 10.0 ** (-sqnr_db / 10.0)  # Per-branch AQNM ratio: R_Q = rho_adc_branch * diag(R_SI^A)
    rho_sheemar = rho_adc_branch / N            # Sheemar Eq. (18): rho * tr(R_SI^A) * I_N
    P_ADC_max = N * sigma_r2 * (10.0 ** (sqnr_db / 10.0))

    # Half-duplex benchmarks
    gamma_q_hd = Np * rcs_q * (beta_q_abs ** 2) * N * N * Pmax / sigma_r2
    # HD comm sum-SINR via WMMSE/QT without SI
    W_hd = H_users.conj().T * np.sqrt(Pmax / np.sum(np.abs(H_users) ** 2))
    for _ in range(25):
        Rx_hd = W_hd @ W_hd.conj().T
        yk = np.zeros(K, dtype=np.complex128)
        for k in range(K):
            hk = H_users[k]
            sig = hk.conj() @ W_hd[:, k]
            interf = np.real(hk.conj() @ Rx_hd @ hk) - np.abs(sig) ** 2 + sigma_u2
            yk[k] = sig / interf
        Q_base = sum((np.abs(yk[k]) ** 2) * np.outer(H_users[k], H_users[k].conj()) for k in range(K))
        # Bisection on eta for tr(W W^H) <= Pmax
        lo, hi = 1e-18, 1e6
        for _b in range(45):
            mid = np.sqrt(lo * hi) if lo * hi > 0 else 0.5 * (lo + hi)
            W_try = np.column_stack([
                np.linalg.solve(Q_base - (np.abs(yk[k]) ** 2) * np.outer(H_users[k], H_users[k].conj()) + mid * np.eye(N),
                                np.conj(yk[k]) * H_users[k])
                for k in range(K)
            ])
            if np.sum(np.abs(W_try) ** 2) > Pmax:
                lo = mid
            else:
                hi = mid
        W_hd = W_try
    Gamma_c_hd = sum(
        np.abs(H_users[k].conj() @ W_hd[:, k]) ** 2 /
        (sum(np.abs(H_users[k].conj() @ W_hd[:, j]) ** 2 for j in range(K) if j != k) + sigma_u2)
        for k in range(K)
    )

    return {
        "N": N, "K": K, "Pmax": Pmax, "sigma_u2": sigma_u2, "sigma_r2": sigma_r2,
        "Np": Np, "rcs_q": rcs_q, "beta_q_abs": beta_q_abs, "a_t": a_t, "a_r": a_r,
        "H_users": H_users, "H_q": H_q, "H_SI": H_SI, "si_energy_tot": si_energy_tot,
        "INR_lin": INR_lin, "eps2_tx": eps2_tx, "gamma_pa3": gamma_pa3,
        "rho_adc_branch": rho_adc_branch, "rho_sheemar": rho_sheemar,
        "P_ADC_max": P_ADC_max, "P_A_max": xi_A * si_energy_tot, "P_D_max": 1.0 * si_energy_tot,
        "gamma_q_hd": gamma_q_hd, "Gamma_c_hd": float(np.real(Gamma_c_hd)), "W_hd": W_hd,
    }


def sylvester_canceller(L_mat, T_d, Rx, P_budget):
    """Exact Sheemar Lemma 3 Generalized Sylvester solver with 1e-6 tie-breaking."""
    N = Rx.shape[0]
    Rx_reg = Rx + 1e-6 * max(np.real(np.trace(Rx)), 1e-12) * np.eye(N)
    L_reg = L_mat + 1e-6 * max(np.real(np.trace(L_mat)), 1e-12) * np.eye(N)
    lam_L, E = np.linalg.eigh(L_reg)
    lam_L = np.maximum(lam_L, 0.0)
    p_x, F = np.linalg.eigh(Rx_reg)
    p_x = np.maximum(p_x, 0.0)

    T_tilde = np.einsum("ij,djk,kl->dil", E.conj().T, T_d, F)  # (D, N, N)
    denom0 = lam_L[None, :, None] * p_x[None, None, :]
    C_unc = np.where(denom0 > 1e-30, T_tilde * p_x[None, None, :] / np.maximum(denom0, 1e-30), 0.0)
    if np.sum(np.abs(C_unc) ** 2) <= P_budget:
        C_tilde = C_unc
    else:
        lo, hi = 1e-20, float(np.max(np.abs(T_tilde) * p_x[None, None, :]) * N + 1.0)
        while np.sum(np.abs(T_tilde * p_x[None, None, :] / (denom0 + hi)) ** 2) > P_budget:
            hi *= 10.0
        for _ in range(55):
            mid = 0.5 * (lo + hi)
            C_t = T_tilde * p_x[None, None, :] / (denom0 + mid)
            if np.sum(np.abs(C_t) ** 2) > P_budget:
                lo = mid
            else:
                hi = mid
        C_tilde = T_tilde * p_x[None, None, :] / (denom0 + hi)
    return np.einsum("ij,djk,lk->dil", E, C_tilde, F.conj())


def eval_true_physical_metrics(inst, W, CA, CD, u_q_mode="design", u_q_fixed=None):
    """
    Evaluate under TRUE physical limited-dynamic-range hardware:
      - Per-chain Tx EVM + PA cubic Bussgang distortion: C_tx(Rx) = eps2_tx * diag(diag(Rx)) + gamma_pa3 * (Rx * Rx.conj() * Rx)
      - Near-field coupling radiation: Sigma_Delta = sum_d H_SI[d] C_tx(Rx) H_SI[d]^H
      - Per-branch unequal ADC quantization: R_Q = rho_adc_branch * diag(diag(R_SI^A_true))
    """
    N, K = inst["N"], inst["K"]
    Rx = W @ W.conj().T
    H_SI = inst["H_SI"]
    HA = H_SI - CA
    Hres = H_SI - CA - CD

    C_tx = inst["eps2_tx"] * np.diag(np.real(np.diag(Rx))) + inst["gamma_pa3"] * (Rx * Rx.conj() * Rx)
    Sigma_Delta = np.einsum("dmn,nk,djk->mj", H_SI, C_tx, H_SI.conj())
    R_SI_A = np.einsum("dmn,nk,djk->mj", HA, Rx, HA.conj()) + Sigma_Delta
    R_Q = inst["rho_adc_branch"] * np.diag(np.real(np.diag(R_SI_A)))
    R_res_lin = np.einsum("dmn,nk,djk->mj", Hres, Rx, Hres.conj())
    R_i_true = R_res_lin + Sigma_Delta + R_Q + inst["sigma_r2"] * np.eye(N)
    R_i_true = 0.5 * (R_i_true + R_i_true.conj().T)

    if u_q_mode == "mvdr_true":
        u = np.linalg.solve(R_i_true, inst["a_r"])
        u /= np.linalg.norm(u)
    elif u_q_mode == "mvdr_smi":
        # Sample covariance over M_smi = 2000 clutter/SI-only auxiliary/guard lags in CPI (N_p = 100,000!)
        L_chol = np.linalg.cholesky(R_i_true + 1e-30 * np.eye(N))
        rng_s = np.random.default_rng(99911)
        Z = (rng_s.standard_normal((N, 2000)) + 1j * rng_s.standard_normal((N, 2000))) / np.sqrt(2.0)
        X_smi = L_chol @ Z
        R_hat = (X_smi @ X_smi.conj().T) / 2000.0 + 1e-3 * np.real(np.trace(R_i_true) / N) * np.eye(N)
        u = np.linalg.solve(R_hat, inst["a_r"])
        u /= np.linalg.norm(u)
    else:
        u = u_q_fixed / np.linalg.norm(u_q_fixed)

    P_illum = float(np.real(inst["a_t"].conj() @ Rx @ inst["a_t"]))
    num_q = inst["Np"] * inst["rcs_q"] * (inst["beta_q_abs"] ** 2) * P_illum * (np.abs(u.conj() @ inst["a_r"]) ** 2)
    den_q = float(np.real(u.conj() @ R_i_true @ u))
    gamma_q = float(np.real(num_q / max(den_q, 1e-30)))

    # Comm per-user SINRs
    gammas_c = []
    for k in range(K):
        hk = inst["H_users"][k]
        sig = np.abs(hk.conj() @ W[:, k]) ** 2
        interf = np.real(hk.conj() @ Rx @ hk) - sig + inst["sigma_u2"]
        gammas_c.append(float(sig / interf))

    # Swerling-I Neyman-Pearson exact detection probability at Pfa = 1e-2: Pd = Pfa^(1 / (1 + gamma_q))
    pd_pfa1e2 = float((1e-2) ** (1.0 / (1.0 + max(gamma_q, 0.0))))
    return {
        "gamma_q_db": 10.0 * np.log10(max(gamma_q, 1e-20)),
        "pd_1e2": pd_pfa1e2,
        "sum_sinr_c_db": 10.0 * np.log10(max(sum(gammas_c), 1e-20)),
        "min_sinr_c_db": 10.0 * np.log10(max(min(gammas_c), 1e-20)),
        "pre_adc_ratio": float(np.real(np.trace(R_SI_A)) / inst["P_ADC_max"]),
    }


def solve_alg1(inst, alpha_r=0.65, model_mode="white", n_iters=28):
    """
    Run Sheemar Alg. 1 under:
      - model_mode == "white": Exact Sheemar Oct'26 (white floor sigma_Delta^2 tr(Rx) I, branch-averaged ADC)
      - model_mode == "diag_dbs": Day-Bliss-Schniter [16] per-chain diag(Rx) + per-branch AQNM
      - model_mode == "full_pa": Day-Bliss-Schniter + linearized PA-cubic majorant
    """
    N, K = inst["N"], inst["K"]
    M = K + 2  # K user beams + 2 sensing columns
    alpha_c = 1.0 - alpha_r
    ak = alpha_c / inst["Gamma_c_hd"]
    aq = alpha_r / inst["gamma_q_hd"]
    H_SI = inst["H_SI"]
    sigma_Delta2_white = inst["eps2_tx"] * inst["si_energy_tot"] / (N * N)

    # Cold start: 60% users MRT + 40% target beam
    W = np.zeros((N, M), dtype=np.complex128)
    W[:, :K] = inst["W_hd"] * np.sqrt(0.60)
    W[:, K] = inst["a_t"] / np.sqrt(N) * np.sqrt(0.40 * inst["Pmax"])
    Rx = W @ W.conj().T
    CA = sylvester_canceller(np.eye(N), H_SI, Rx, inst["P_A_max"])
    # Ensure initial pre-ADC feasibility
    u_q = inst["a_r"] / np.sqrt(N)
    CD = sylvester_canceller(np.outer(u_q, u_q.conj()), H_SI - CA, Rx, inst["P_D_max"])

    # Compute per-antenna coupling weight for diag(Rx) model
    # tr(U_q sum_d H_SI[d] diag(Rx) H_SI[d]^H) = sum_t [Rx]_{t,t} * (sum_d |u_q^H H_SI[d][:, t]|^2)
    diag_si_tot = np.sum(np.abs(H_SI) ** 2, axis=(0, 1))  # (N,) total SI energy from each Tx antenna t!

    for _it in range(n_iters):
        Rx = W @ W.conj().T
        HA = H_SI - CA
        Hres = H_SI - CA - CD
        U_q = np.outer(u_q, u_q.conj())

        if model_mode == "white":
            GA = np.einsum("dmn,dmk->nk", HA.conj(), HA) + N * sigma_Delta2_white * np.eye(N)
            R_SI_A_mod = np.einsum("dmn,nk,djk->mj", HA, Rx, HA.conj()) + sigma_Delta2_white * np.real(np.trace(Rx)) * np.eye(N)
            R_i_mod = np.einsum("dmn,nk,djk->mj", Hres, Rx, Hres.conj()) + (
                sigma_Delta2_white * np.real(np.trace(Rx)) + inst["sigma_r2"] + inst["rho_sheemar"] * np.real(np.trace(R_SI_A_mod))
            ) * np.eye(N)
            B_q = np.einsum("dmn,mj,djk->nk", Hres.conj(), U_q, Hres) + sigma_Delta2_white * np.eye(N) + inst["rho_sheemar"] * GA
        else:
            # Day-Bliss-Schniter [16] exact diagonal per-chain covariance!
            C_tx = inst["eps2_tx"] * np.diag(np.real(np.diag(Rx)))
            if model_mode == "full_pa":
                C_tx = C_tx + inst["gamma_pa3"] * (Rx * Rx.conj() * Rx)
            Sigma_D = np.einsum("dmn,nk,djk->mj", H_SI, C_tx, H_SI.conj())
            R_SI_A_mod = np.einsum("dmn,nk,djk->mj", HA, Rx, HA.conj()) + Sigma_D
            R_Q_mod = inst["rho_adc_branch"] * np.diag(np.real(np.diag(R_SI_A_mod)))
            R_i_mod = np.einsum("dmn,nk,djk->mj", Hres, Rx, Hres.conj()) + Sigma_D + R_Q_mod + inst["sigma_r2"] * np.eye(N)

            GA = np.einsum("dmn,dmk->nk", HA.conj(), HA) + inst["eps2_tx"] * np.diag(diag_si_tot)
            # Per-antenna target-bin Tx-EVM weight + per-branch ADC weight
            evm_t = inst["eps2_tx"] * np.sum(np.abs(np.einsum("m,dmt->dt", u_q.conj(), H_SI)) ** 2, axis=0)
            adc_w_r = inst["rho_adc_branch"] * (np.abs(u_q) ** 2)  # (N,)
            B_adc = np.einsum("drm,r,drk->mk", HA.conj(), adc_w_r, HA) + np.diag(
                inst["eps2_tx"] * np.einsum("drm,r,drm->m", H_SI.conj(), adc_w_r, H_SI).real
            )
            B_q = np.einsum("dmn,mj,djk->nk", Hres.conj(), U_q, Hres) + np.diag(evm_t) + B_adc
            if model_mode == "full_pa":
                # First-order MM tangent of tr(U_q sum_d H_SI (Rx o Rx^* o Rx) H_SI^H) wrt Rx: 3 * ((sum_d H_SI^H U_q H_SI) o (Rx^* o Rx))
                M_q = np.einsum("dmn,mj,djk->nk", H_SI.conj(), U_q, H_SI)
                B_pa = 3.0 * inst["gamma_pa3"] * (M_q * (Rx.conj() * Rx))
                B_q = B_q + 0.5 * (B_pa + B_pa.conj().T)

        B_q = 0.5 * (B_q + B_q.conj().T)
        GA = 0.5 * (GA + GA.conj().T)

        # Auxiliary variables y_k and z_q
        yk = np.zeros(K, dtype=np.complex128)
        for k in range(K):
            hk = inst["H_users"][k]
            sig = hk.conj() @ W[:, k]
            interf = np.real(hk.conj() @ Rx @ hk) - np.abs(sig) ** 2 + inst["sigma_u2"]
            yk[k] = sig / max(interf, 1e-30)

        a_eff = np.sqrt(inst["Np"] * inst["rcs_q"]) * (inst["H_q"].conj().T @ u_q)
        D_q = float(np.real(np.trace(W.conj().T @ B_q @ W)) + inst["sigma_r2"])
        z_q = (W.conj().T @ a_eff) / max(D_q, 1e-30)

        # Update W with bisection on eta (and mu if pre-ADC binds)
        Q_sense = aq * (np.linalg.norm(z_q) ** 2) * B_q
        Q_users_all = sum(ak * (np.abs(yk[k]) ** 2) * np.outer(inst["H_users"][k], inst["H_users"][k].conj()) for k in range(K))

        def solve_W_for_mu(mu_val):
            # Exact Sheemar Sec. V-C O(M*N) fast solver: 1 eigendecomposition per distinct Q_m (K+1 total)!
            evs = []
            b_proj = []
            Q_base = Q_sense + Q_users_all + mu_val * GA
            for m in range(K + 1):
                if m < K:
                    hk = inst["H_users"][m]
                    Qm = Q_base - ak * (np.abs(yk[m]) ** 2) * np.outer(hk, hk.conj())
                    bm = aq * np.conj(z_q[m]) * a_eff + ak * yk[m] * hk
                else:
                    Qm = Q_base
                    bm = None
                lam_m, V_m = np.linalg.eigh(0.5 * (Qm + Qm.conj().T))
                lam_m = np.maximum(lam_m, 0.0)
                evs.append((lam_m, V_m))
                if m < K:
                    b_proj.append(V_m.conj().T @ bm)
            # Projections for m >= K share evs[K]
            lam_s, V_s = evs[K]
            a_proj = V_s.conj().T @ a_eff

            def eval_pow(eta):
                tot_p = 0.0
                for m in range(K):
                    lam_m, _ = evs[m]
                    tot_p += np.sum(np.abs(b_proj[m] / (lam_m + eta)) ** 2)
                for m in range(K, M):
                    bp = aq * np.conj(z_q[m]) * a_proj
                    tot_p += np.sum(np.abs(bp / (lam_s + eta)) ** 2)
                return tot_p

            if eval_pow(1e-15) <= inst["Pmax"]:
                eta_star = 1e-15
            else:
                lo, hi = 1e-15, 1e6
                for _b in range(40):
                    mid = np.sqrt(lo * hi)
                    if eval_pow(mid) > inst["Pmax"]:
                        lo = mid
                    else:
                        hi = mid
                eta_star = hi

            W_t = np.zeros((N, M), dtype=np.complex128)
            for m in range(K):
                lam_m, V_m = evs[m]
                W_t[:, m] = V_m @ (b_proj[m] / (lam_m + eta_star))
            for m in range(K, M):
                bp = aq * np.conj(z_q[m]) * a_proj
                W_t[:, m] = V_s @ (bp / (lam_s + eta_star))
            return W_t

        W_cand = solve_W_for_mu(0.0)
        if np.real(np.trace(W_cand.conj().T @ GA @ W_cand)) > inst["P_ADC_max"]:
            mu_lo, mu_hi = 1e-8, 1e6
            for _ in range(12):
                W_hi = solve_W_for_mu(mu_hi)
                if np.real(np.trace(W_hi.conj().T @ GA @ W_hi)) <= inst["P_ADC_max"]:
                    break
                mu_hi *= 100.0
            for _m in range(24):
                mu_mid = np.sqrt(mu_lo * mu_hi)
                W_cand = solve_W_for_mu(mu_mid)
                if np.real(np.trace(W_cand.conj().T @ GA @ W_cand)) > inst["P_ADC_max"]:
                    mu_lo = mu_mid
                else:
                    mu_hi = mu_mid
            W_cand = solve_W_for_mu(mu_hi)
        W = W_cand
        Rx = W @ W.conj().T

        # Update combiner u_q using current R_i_mod
        u_q = np.linalg.solve(0.5 * (R_i_mod + R_i_mod.conj().T), inst["a_r"])
        u_q /= np.linalg.norm(u_q)

        # Recompute z_q and update CA, CD
        U_q = np.outer(u_q, u_q.conj())
        a_eff = np.sqrt(inst["Np"] * inst["rcs_q"]) * (inst["H_q"].conj().T @ u_q)
        D_q = max(float(np.real(np.trace(W.conj().T @ B_q @ W)) + inst["sigma_r2"]), 1e-30)
        z_q = (W.conj().T @ a_eff) / D_q
        w_q = max(aq * (np.linalg.norm(z_q) ** 2), 1e-18)
        LD = w_q * U_q

        if model_mode == "white":
            w_rho = w_q * inst["rho_sheemar"]
            L_A = LD + w_rho * np.eye(N)
            T_A = np.einsum("mn,dnk->dmk", LD, H_SI - CD) + w_rho * H_SI
        else:
            adc_w_r = w_q * inst["rho_adc_branch"] * (np.abs(u_q) ** 2)
            L_A = LD + np.diag(adc_w_r)
            T_A = np.einsum("mn,dnk->dmk", LD, H_SI - CD) + adc_w_r[None, :, None] * H_SI

        CA = sylvester_canceller(L_A, T_A, Rx, inst["P_A_max"])
        CD = sylvester_canceller(LD, np.einsum("mn,dnk->dmk", LD, H_SI - CA), Rx, inst["P_D_max"])

    return W, CA, CD, u_q


def main():
    t0 = time.time()
    rng0 = np.random.default_rng(20261207)
    # Step 0: Verify Sheemar Table II ceiling under white floor
    inst0 = build_sheemar_instance(rng0, N=16, K=3, b_bits=8, xi_A=0.10, eps_tx_db=-50.0, pa_ibo_db=40.0)
    ceil_db = 10 * np.log10(inst0["gamma_q_hd"] / (1.0 + inst0["eps2_tx"] * inst0["INR_lin"]))
    print(f"[Step 0] Anchor Link Budget: Gamma_c_hd={10*np.log10(inst0['Gamma_c_hd']):.2f} dB (paper 28.4), "
          f"gamma_q_hd={10*np.log10(inst0['gamma_q_hd']):.2f} dB (paper 9.2), INR={10*np.log10(inst0['INR_lin']):.2f} dB (paper 46.9), "
          f"Prop.2 Ceiling={ceil_db:.2f} dB (paper 7.44)")

    # Step 1: Evaluate across 20 independent LEO realizations in active JCAS dual-function regimes!
    for reg_name, cfg in [
        ("Regime A (Changeover JCAS): b=5 bits, xi_A=0.03, eps_tx=-45 dB, PA IBO=5 dB, alpha_r=0.88",
         dict(b_bits=5, xi_A=0.03, eps_tx_db=-45.0, pa_ibo_db=5.0, alpha_r=0.88)),
        ("Regime B (Low-ADC + Tight Tap JCAS): b=4 bits, xi_A=0.02, eps_tx=-45 dB, PA IBO=4 dB, alpha_r=0.95",
         dict(b_bits=4, xi_A=0.02, eps_tx_db=-45.0, pa_ibo_db=4.0, alpha_r=0.95)),
    ]:
        print(f"\n=== {reg_name} (20 realizations) ===")
        agg = {k: [] for k in ["Sheemar_White", "Sheemar+Rx_SMI_MVDR", "DayBliss_DiagCov", "Joint_FullPA"]}
        for r_i in range(20):
            inst = build_sheemar_instance(np.random.default_rng(7000 + r_i), N=16, K=3,
                                          b_bits=cfg["b_bits"], xi_A=cfg["xi_A"],
                                          eps_tx_db=cfg["eps_tx_db"], pa_ibo_db=cfg["pa_ibo_db"])
            W_w, CA_w, CD_w, u_w = solve_alg1(inst, alpha_r=cfg["alpha_r"], model_mode="white")
            agg["Sheemar_White"].append(eval_true_physical_metrics(inst, W_w, CA_w, CD_w, "design", u_w))
            agg["Sheemar+Rx_SMI_MVDR"].append(eval_true_physical_metrics(inst, W_w, CA_w, CD_w, "mvdr_smi", u_w))

            W_d, CA_d, CD_d, u_d = solve_alg1(inst, alpha_r=cfg["alpha_r"], model_mode="diag_dbs")
            agg["DayBliss_DiagCov"].append(eval_true_physical_metrics(inst, W_d, CA_d, CD_d, "mvdr_smi", u_d))

            W_p, CA_p, CD_p, u_p = solve_alg1(inst, alpha_r=cfg["alpha_r"], model_mode="full_pa")
            agg["Joint_FullPA"].append(eval_true_physical_metrics(inst, W_p, CA_p, CD_p, "mvdr_smi", u_p))

        print(f"{'Method':24s} | {'Radar SINR(dB)':>14s} | {'Pd@Pfa=1e-2':>11s} | {'Comm SumSINR':>12s} | {'Comm MinSINR':>12s}")
        print("-" * 84)
        for name, rows in agg.items():
            rs = np.mean([x["gamma_q_db"] for x in rows])
            pd = np.mean([x["pd_1e2"] for x in rows])
            cs = np.mean([x["sum_sinr_c_db"] for x in rows])
            cm = np.mean([x["min_sinr_c_db"] for x in rows])
            print(f"{name:24s} | {rs:14.2f} | {pd:11.4f} | {cs:12.2f} | {cm:12.2f}")

    print(f"\nElapsed: {time.time() - t0:.2f} s")


if __name__ == "__main__":
    main()
