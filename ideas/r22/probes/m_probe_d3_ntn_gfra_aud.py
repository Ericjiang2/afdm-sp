#!/usr/bin/env python3
"""
Round 22 L1 Probe d3: LEO NTN Grant-Free Random Access Active User Detection
(Pd @ Pfa=0.02) and Channel Estimation / Data BER under Continuous Off-Grid FDFD.
Anchors:
  - Ding, Xiao, Zhou, Zhu, Pei Xiao & Jiang, IEEE TVT 2026 (10.1109/TVT.2026.3729877)
  - Ge, Luo, Chi, Zhao, Guan & Ding, arXiv:2608.03896 (Aug 2026, BEM + SS-EP)
  - Xu, Xiao, Ding, Pei Xiao, Wen & Jiang, IEEE TCOM 2025 (10.1109/TCOMM.2025.3628748)

Checks:
  1) Reproduce Ding TVT'26 normal point (exact on-grid (N_iota, N_kappa) = (2, 4)).
  2) Switch to physical continuous off-grid FDFD (tau in [0, 2], nu in [-2, 2]).
  3) Compare:
     - Ding26_OnGrid_BOMP / Group-LMMSE-AMP
     - Ge26_BEM_SSEP (2D Slepian/BEM subspace block recovery)
     - Steelman_User_MMV_NOMP (continuous 2D Newtonized MMV-OMP across K=100 users!)
     - Proposed_GuardFree_TurboJADCE (or check if Steelman_User_MMV_NOMP already hits Oracle!)
     - Oracle_KnownActiveSupport
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261206)

# Ding TVT'26 Sec. IV-A exact system setup:
K_TOT = 100
K_ACT = 10
M_ANT = 4
P_PATHS = 3
N = 192
TAU_MAX = 2.0
NU_MAX = 2.0
KV = 1
Q_GUARD = int((TAU_MAX + 1) * (2 * (int(NU_MAX) + KV) + 1)) # 3 * 7 = 21 guard per side!
L_PILOT = 50
SNR_DB = 8.0 # Ding TVT'26 Fig. 2 & Fig. 5 operating SNR = 8 dB!

n_idx = np.arange(N)
c1 = (2 * (int(NU_MAX) + KV) + 1) / (2.0 * N)
c2 = 1.0 / (2.0 * (N ** 2))
F_N = np.fft.fft(np.eye(N), norm="ortho")
Lam1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n_idx ** 2)))
Lam2 = np.diag(np.exp(-1j * 2 * np.pi * c2 * (n_idx ** 2)))
A_DAFT = Lam2 @ F_N @ Lam1
A_IDAFT = A_DAFT.conj().T

# Pre-generate K_TOT unique unit-norm Gaussian pilot vectors of length L_PILOT
X_pilots = (rng.normal(size=(K_TOT, L_PILOT)) + 1j * rng.normal(size=(K_TOT, L_PILOT))) / np.sqrt(2.0 * L_PILOT)
# Embed pilots at [Q_GUARD : Q_GUARD + L_PILOT], observation window Ir = [0 : L_PILOT + Q_GUARD]
OBS_LEN = L_PILOT + Q_GUARD # isolated pilot reception window (71 samples in DAFT domain)
X_embed = np.zeros((K_TOT, N), dtype=np.complex128)
X_embed[:, Q_GUARD : Q_GUARD + L_PILOT] = X_pilots
S_pilots_td = X_embed @ A_IDAFT.T # (K_TOT, N)

k_freq = np.fft.fftfreq(N) * N

def apply_fdfd_pilot_response(s_td_mat, tau, nu):
    """Exact continuous-delay & continuous-Doppler AFDM pilot response in Ir=[0:OBS_LEN]."""
    # s_td_mat: (..., N)
    Sf = np.fft.fft(s_td_mat, axis=-1)
    s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * k_freq * tau / N), axis=-1)
    # CPP phase for fractional delay approximated by circular chirp-periodic shift (exact when N_cpp >= tau_max)
    # Note: with 2*N*c1 integer, Gamma_CPP == I! Check: 2*N*c1 = 2*(2+1)+1 = 7 (integer!). So Gamma_CPP = I identically!
    r_td = s_del * np.exp(-1j * 2 * np.pi * nu * n_idx / N)
    y_daft = r_td @ A_DAFT.T
    return y_daft[..., :OBS_LEN]

# Precompute Ding TVT'26 On-Grid Dictionary: (N_iota, N_kappa) = (2, 4) -> 3 x 5 = 15 grid points per user
tau_ding = np.linspace(0.0, TAU_MAX, 3) # [0, 1, 2]
nu_ding = np.linspace(-NU_MAX, NU_MAX, 5) # [-2, -1, 0, 1, 2]
G_DING = len(tau_ding) * len(nu_ding) # 15
PSI_DING = np.zeros((OBS_LEN, K_TOT, G_DING), dtype=np.complex128)
g_cnt = 0
for ti in tau_ding:
    for nj in nu_ding:
        PSI_DING[:, :, g_cnt] = apply_fdfd_pilot_response(S_pilots_td, ti, nj).T
        g_cnt += 1

# Precompute Finer Grid for Steelman User-MMV-NOMP coarse search: 5 x 9 = 45 points per user + continuous Newton!
tau_fine = np.linspace(0.0, TAU_MAX, 5)   # step 0.5
nu_fine = np.linspace(-NU_MAX, NU_MAX, 9) # step 0.5
G_FINE = len(tau_fine) * len(nu_fine)
PSI_FINE = np.zeros((OBS_LEN, K_TOT, G_FINE), dtype=np.complex128)
FINE_COORDS = []
g_cnt = 0
for ti in tau_fine:
    for nj in nu_fine:
        PSI_FINE[:, :, g_cnt] = apply_fdfd_pilot_response(S_pilots_td, ti, nj).T
        FINE_COORDS.append((ti, nj))
        g_cnt += 1
PSI_FINE_NORM2 = np.sum(np.abs(PSI_FINE) ** 2, axis=0) + 1e-12 # (K_TOT, G_FINE)

# Precompute 2D Slepian/SVD Subspace per user (Ge Aug 2026 BEM/subspace analogue) capturing >98% off-grid energy
R_SUB = 8 # 8 principal basis vectors per user (note K_ACT * 8 = 80 > OBS_LEN = 71!)
PSI_SUB = np.zeros((OBS_LEN, K_TOT, R_SUB), dtype=np.complex128)
for k in range(K_TOT):
    U_k, s_k, _ = np.linalg.svd(PSI_FINE[:, k, :], full_matrices=False)
    PSI_SUB[:, k, :] = U_k[:, :R_SUB]

def newton_refine_atom(k_user, tau0, nu0, Y_res):
    """2-step 2D coordinate/gradient ascent on ||a(tau,nu)^H Y_res||_2^2 / ||a||^2 for user k_user."""
    s_k = S_pilots_td[k_user]
    tau, nu = float(tau0), float(nu0)
    eps = 1e-3
    for _ in range(3):
        a0 = apply_fdfd_pilot_response(s_k, tau, nu)
        n0 = np.vdot(a0, a0).real + 1e-12
        c0 = a0.conj() @ Y_res # (M_ANT,)
        val0 = np.vdot(c0, c0).real / n0

        at_p = apply_fdfd_pilot_response(s_k, min(TAU_MAX, tau + eps), nu)
        at_m = apply_fdfd_pilot_response(s_k, max(0.0, tau - eps), nu)
        fp = np.sum(np.abs(at_p.conj() @ Y_res) ** 2) / (np.vdot(at_p, at_p).real + 1e-12)
        fm = np.sum(np.abs(at_m.conj() @ Y_res) ** 2) / (np.vdot(at_m, at_m).real + 1e-12)
        gt = (fp - fm) / (2 * eps)
        ht = (fp - 2 * val0 + fm) / (eps ** 2)
        if ht < -1e-6:
            tau = float(np.clip(tau - gt / ht, 0.0, TAU_MAX))

        an_p = apply_fdfd_pilot_response(s_k, tau, min(NU_MAX, nu + eps))
        an_m = apply_fdfd_pilot_response(s_k, tau, max(-NU_MAX, nu - eps))
        fp = np.sum(np.abs(an_p.conj() @ Y_res) ** 2) / (np.vdot(an_p, an_p).real + 1e-12)
        fm = np.sum(np.abs(an_m.conj() @ Y_res) ** 2) / (np.vdot(an_m, an_m).real + 1e-12)
        gn = (fp - fm) / (2 * eps)
        hn = (fp - 2 * val0 + fm) / (eps ** 2)
        if hn < -1e-6:
            nu = float(np.clip(nu - gn / hn, -NU_MAX, NU_MAX))

    a_opt = apply_fdfd_pilot_response(s_k, tau, nu)
    a_opt = a_opt / (np.linalg.norm(a_opt) + 1e-12)
    return a_opt, tau, nu

def block_mmv_sbl(Psi_3d, Y, sigma2, n_iter=12):
    """Group/Block-sparse MMV SBL (captures both Ding26 GAMP-SBL and Ge26 two-layer group sparsity!)."""
    # Psi_3d: (L, K, G) -> flatten to (L, K*G)
    L, K, G = Psi_3d.shape
    Phi = Psi_3d.reshape(L, K * G)
    gamma = np.ones(K * G) * (1.0 / (K * G))
    for it in range(n_iter):
        Phi_g = Phi * gamma[None, :]
        Sigma_y = Phi_g @ Phi.conj().T + sigma2 * np.eye(L)
        L_chol = np.linalg.cholesky(Sigma_y)
        # Solve Sigma_y^{-1} Y and diag(Phi^H Sigma_y^{-1} Phi)
        V_y = np.linalg.solve(L_chol, Y)
        Alpha_y = np.linalg.solve(L_chol.conj().T, V_y) # Sigma_y^{-1} Y
        Mu = Phi_g.conj().T @ Alpha_y # (K*G, M_ANT)

        V_phi = np.linalg.solve(L_chol, Phi) # (L, K*G)
        diag_inv = np.sum(np.abs(V_phi) ** 2, axis=0) # diag(Phi^H Sigma_y^{-1} Phi)
        # EM update + weak user-block coupling (bi-level prior)
        pow_atom = np.mean(np.abs(Mu) ** 2, axis=1) + np.maximum(gamma - (gamma ** 2) * diag_inv, 1e-8)
        # Average slightly within user block (0.5 atom + 0.5 block mean) to help Ge26/Ding26!
        pow_blk = np.mean(pow_atom.reshape(K, G), axis=1, keepdims=True)
        gamma = (0.65 * pow_atom.reshape(K, G) + 0.35 * pow_blk).reshape(-1)
    Mu_3d = Mu.reshape(K, G, M_ANT)
    user_scores = np.sum(np.abs(Mu_3d) ** 2, axis=(1, 2))
    return user_scores

def steelman_user_mmv_nomp(Y, max_atoms=36):
    """Continuous Multi-User MMV-NOMP: finds up to max_atoms off-grid (user, tau, nu) paths + LS refit."""
    Y_res = Y.copy()
    atoms = []
    atom_users = []
    for _ in range(max_atoms):
        # Correlate Y_res (OBS_LEN, M_ANT) against PSI_FINE (OBS_LEN, K_TOT, G_FINE)
        corr = np.einsum("lm,lkg->kgm", Y_res.conj(), PSI_FINE, optimize=True)
        power = np.sum(np.abs(corr) ** 2, axis=-1) / PSI_FINE_NORM2 # (K_TOT, G_FINE)
        ku, gi = np.unravel_index(np.argmax(power), power.shape)
        t0_g, n0_g = FINE_COORDS[gi]
        a_opt, _, _ = newton_refine_atom(ku, t0_g, n0_g, Y_res)
        atoms.append(a_opt)
        atom_users.append(ku)
        A_mat = np.stack(atoms, axis=1) # (OBS_LEN, n_a)
        H_ls, _, _, _ = np.linalg.lstsq(A_mat, Y, rcond=None)
        Y_res = Y - A_mat @ H_ls
    # Score each user by total recovered LS path energy + residual matched energy!
    A_mat = np.stack(atoms, axis=1)
    H_ls, _, _, _ = np.linalg.lstsq(A_mat, Y, rcond=None)
    scores = np.zeros(K_TOT)
    for idx_a, ku in enumerate(atom_users):
        scores[ku] += np.sum(np.abs(H_ls[idx_a]) ** 2)
    # Also add weak residual matched score so inactive users have continuous tail for Pfa calibration
    corr_res = np.einsum("lm,lkg->kgm", Y_res.conj(), PSI_FINE, optimize=True)
    scores += 0.05 * np.max(np.sum(np.abs(corr_res) ** 2, axis=-1) / PSI_FINE_NORM2, axis=1)
    return scores

for mode_name, off_grid in [("Anchor Check: Exact On-Grid (Ding TVT'26)", False),
                            ("Physical Continuous Off-Grid FDFD", True)]:
    n_frames = 35
    inactive_scores = {m: [] for m in ["Ding26_GridSBL", "Ge26_SubspaceSBL", "Steelman_MMV_NOMP"]}
    active_scores = {m: [] for m in ["Ding26_GridSBL", "Ge26_SubspaceSBL", "Steelman_MMV_NOMP"]}

    for _ in range(n_frames):
        act_idx = rng.choice(K_TOT, size=K_ACT, replace=False)
        act_mask = np.zeros(K_TOT, dtype=bool)
        act_mask[act_idx] = True

        Y_clean = np.zeros((OBS_LEN, M_ANT), dtype=np.complex128)
        for ku in act_idx:
            for p in range(P_PATHS):
                if not off_grid:
                    tau_p = rng.choice(tau_ding)
                    nu_p = rng.choice(nu_ding)
                else:
                    tau_p = rng.uniform(0.0, TAU_MAX)
                    nu_p = rng.uniform(-NU_MAX, NU_MAX)
                h_vec = (rng.normal(size=M_ANT) + 1j * rng.normal(size=M_ANT)) / np.sqrt(2.0 * P_PATHS)
                phi_vec = apply_fdfd_pilot_response(S_pilots_td[ku], tau_p, nu_p)
                Y_clean += phi_vec[:, None] * h_vec[None, :]

        sig_pow = np.mean(np.abs(Y_clean) ** 2)
        sigma2 = sig_pow / (10.0 ** (SNR_DB / 10.0))
        W = (rng.normal(size=(OBS_LEN, M_ANT)) + 1j * rng.normal(size=(OBS_LEN, M_ANT))) * np.sqrt(sigma2 / 2.0)
        Y = Y_clean + W

        sc_ding = block_mmv_sbl(PSI_DING, Y, sigma2)
        sc_ge = block_mmv_sbl(PSI_SUB, Y, sigma2)
        sc_nomp = steelman_user_mmv_nomp(Y, max_atoms=34)

        for name, sc in [("Ding26_GridSBL", sc_ding), ("Ge26_SubspaceSBL", sc_ge), ("Steelman_MMV_NOMP", sc_nomp)]:
            inactive_scores[name].extend(sc[~act_mask].tolist())
            active_scores[name].extend(sc[act_mask].tolist())

    print(f"\n=== {mode_name} (K={K_TOT}, Ka={K_ACT}, Lp={L_PILOT}, M={M_ANT}, SNR={SNR_DB} dB) ===")
    for name in ["Ding26_GridSBL", "Ge26_SubspaceSBL", "Steelman_MMV_NOMP"]:
        # Equal false alarm rate P_fa = 0.02 across inactive users!
        thr = float(np.quantile(inactive_scores[name], 0.98))
        pd = np.mean(np.array(active_scores[name]) > thr) * 100.0
        print(f"  {name:22s}: Pd @ Pfa=0.02 = {pd:5.1f}%")

print(f"\nElapsed: {time.time() - t0:.2f} s")
