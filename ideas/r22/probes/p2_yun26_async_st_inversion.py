import time
import numpy as np

t0 = time.time()

c_light = 299792458.0
fc = 20e9
lam = c_light / fc
h_sat = 525e3
v_sat_mag = 7600.0
R_cell = 30e3
Mx, My = 16, 16
M = Mx * My
Gr_lin = 10.0 ** (36.8 / 10.0)
kappa_ric = 10.0 ** (15.0 / 10.0)
BW = 400e6
sigma2_dBm = -174.0 + 10.0 * np.log10(BW)
sigma2 = 10.0 ** ((sigma2_dBm - 30.0) / 10.0)
Tr = 100e-6


def generate_scene(rng, N_sat=7, K_usr=50):
    el = np.deg2rad(rng.uniform(40.0, 85.0, size=N_sat))
    az = rng.uniform(0.0, 2.0 * np.pi, size=N_sat)
    r_center = h_sat / np.sin(el)
    sat_pos = np.stack([
        r_center * np.cos(el) * np.cos(az),
        r_center * np.cos(el) * np.sin(az),
        r_center * np.sin(el),
    ], axis=1)

    heading = rng.choice([0.0, np.pi], size=N_sat) + np.deg2rad(rng.uniform(-37.0, 37.0, size=N_sat))
    sat_vel = v_sat_mag * np.stack([np.cos(heading), np.sin(heading), np.zeros(N_sat)], axis=1)

    rad = R_cell * np.sqrt(rng.uniform(0.0, 1.0, size=K_usr))
    phi_u = rng.uniform(0.0, 2.0 * np.pi, size=K_usr)
    cls = rng.choice([0, 1, 2], size=K_usr, p=[0.5, 0.3, 0.2])
    z_u = np.where(cls == 2, rng.uniform(9e3, 12e3, size=K_usr), 0.0)
    usr_pos = np.stack([rad * np.cos(phi_u), rad * np.sin(phi_u), z_u], axis=1)

    v_u_mag = np.zeros(K_usr)
    v_u_mag[cls == 0] = rng.uniform(0.0, 44.0, size=np.sum(cls == 0))
    v_u_mag[cls == 1] = rng.uniform(0.0, 20.0, size=np.sum(cls == 1))
    v_u_mag[cls == 2] = rng.uniform(200.0, 280.0, size=np.sum(cls == 2))
    v_u_dir = rng.uniform(0.0, 2.0 * np.pi, size=K_usr)
    usr_vel = np.stack([v_u_mag * np.cos(v_u_dir), v_u_mag * np.sin(v_u_dir), np.zeros(K_usr)], axis=1)

    diff = usr_pos[None, :, :] - sat_pos[:, None, :]
    dist = np.linalg.norm(diff, axis=2)
    los_unit = diff / dist[:, :, None]

    dist_center = np.linalg.norm(-sat_pos, axis=1)
    tau_nk = dist / c_light
    tau_n0 = dist_center / c_light
    res_tau_nk = tau_nk - tau_n0[:, None]  # residual delay after cell-center ephemeris pre-comp

    z_loc = -sat_pos / dist_center[:, None]
    ref_x = np.array([1.0, 0.0, 0.0])
    x_loc = ref_x[None, :] - np.sum(ref_x[None, :] * z_loc, axis=1, keepdims=True) * z_loc
    x_loc /= np.linalg.norm(x_loc, axis=1, keepdims=True)
    y_loc = np.cross(z_loc, x_loc)

    ux = 0.5 * np.sum(los_unit * x_loc[:, None, :], axis=2)
    uy = 0.5 * np.sum(los_unit * y_loc[:, None, :], axis=2)

    mx = np.arange(Mx)[None, None, :]
    my = np.arange(My)[None, None, :]
    ax = np.exp(1j * 2.0 * np.pi * ux[:, :, None] * mx) / np.sqrt(Mx)
    ay = np.exp(1j * 2.0 * np.pi * uy[:, :, None] * my) / np.sqrt(My)
    A_steer = (ay[:, :, :, None] * ax[:, :, None, :]).reshape(N_sat, K_usr, M)

    v_rel = sat_vel[:, None, :] - usr_vel[None, :, :]
    nu_raw = np.sum(-v_rel * los_unit, axis=2) / lam
    nu_center = np.sum(-sat_vel * z_loc, axis=1) / lam
    nu_nk = nu_raw - nu_center[:, None]

    eta_nk = Gr_lin * (lam / (4.0 * np.pi * dist)) ** 2
    psi = rng.uniform(0.0, 2.0 * np.pi, size=(N_sat, K_usr))
    w_diff = (rng.standard_normal((N_sat, K_usr)) + 1j * rng.standard_normal((N_sat, K_usr))) / np.sqrt(2.0)
    beta_nk = np.sqrt(eta_nk) * (
        np.sqrt(kappa_ric / (1.0 + kappa_ric)) * np.exp(1j * psi)
        + np.sqrt(1.0 / (1.0 + kappa_ric)) * w_diff
    )
    H_spatial = np.sqrt(M) * beta_nk[:, :, None] * A_steer
    return H_spatial, nu_nk, res_tau_nk


def sinkhorn_bmatch(scores, Kn=2, eps=0.1, n_iter=30):
    N_sat, K_usr = scores.shape
    S = np.zeros((N_sat + 1, K_usr + 1))
    S[:N_sat, :K_usr] = scores
    S_shift = (S - np.max(S)) / max(eps, 1e-4)
    K_mat = np.exp(np.clip(S_shift, -60.0, 0.0))
    r = np.full(N_sat + 1, float(Kn))
    r[N_sat] = float(K_usr)
    c = np.ones(K_usr + 1)
    c[K_usr] = float(N_sat * Kn)
    u = np.ones(N_sat + 1)
    v = np.ones(K_usr + 1)
    for _ in range(n_iter):
        u = r / np.maximum(K_mat @ v, 1e-30)
        v = c / np.maximum(K_mat.T @ u, 1e-30)
    P = (u[:, None] * K_mat) * v[None, :]
    return P[:N_sat, :K_usr]


def hard_bmatch_greedy(scores, Kn=2):
    N_sat, K_usr = scores.shape
    X = np.zeros((N_sat, K_usr), dtype=float)
    sat_cnt = np.zeros(N_sat, dtype=int)
    usr_used = np.zeros(K_usr, dtype=bool)
    for idx in np.argsort(-scores.ravel()):
        n, k = divmod(idx, K_usr)
        if scores[n, k] <= 0:
            break
        if sat_cnt[n] < Kn and not usr_used[k]:
            X[n, k] = 1.0
            sat_cnt[n] += 1
            usr_used[k] = True
    for _ in range(2):
        improved = False
        for n in range(N_sat):
            for k_old in np.where(X[n] > 0.5)[0]:
                for k_new in range(K_usr):
                    if not usr_used[k_new] and scores[n, k_new] > scores[n, k_old] + 1e-9:
                        X[n, k_old] = 0.0
                        X[n, k_new] = 1.0
                        usr_used[k_old] = False
                        usr_used[k_new] = True
                        improved = True
                        break
        if not improved:
            break
    return X


def solve_precoder_coh(G_n, u_sens, w_lin, x_n, Pn_W):
    """Solve (G_n^H diag(u_sens) G_n + mu I) f_k = w_lin[k] G_n[k] s.t. sum_k x_n[k] ||f_k||^2 <= Pn_W."""
    K_usr, D = G_n.shape
    act = np.where(x_n > 1e-6)[0]
    if len(act) == 0:
        return np.zeros_like(G_n)
    # In subspace of G_n (size K_usr x K_usr):
    # Let Gram = G_n @ G_n^H. Note f_k lies in row-space of G_n: f_k = G_n^H c_k!
    # Wait: (G^H U G + mu I) G^H c_k = G^H (U Gram + mu I) c_k = w_lin[k] G^H e_k!
    # Thus c_k = w_lin[k] (U Gram + mu I)^{-1} e_k, or symmetrically:
    # Let s = sqrt(u_sens). Note if u_sens[k] == 0 for some k with w_lin[k] != 0, handle directly via SVD of S G_n:
    # Even simpler & exact for ALL u_sens >= 0: Gram = G_n @ G_n^H; solve (diag(u_sens) @ Gram + mu I) c_k = w_lin[k] e_k!
    # Let's check! G^H (U G G^H + mu I) c_k = (G^H U G + mu I) G^H c_k — EXACT ALGEBRAIC IDENTITY FOR ANY G_n!!
    # And power ||f_k||^2 = c_k^H Gram c_k!
    Gram = G_n @ G_n.conj().T  # (K, K), Hermitian PSD
    # Symmetrize via eigendecomposition of Gram^{1/2}? Even simpler: K=50, solve 50x50 linear system in microseconds!
    # To bisect mu cleanly in O(K^3) ONCE:
    # Let Gram = V diag(lam) V^H (lam >= 0). Write f_k in orthonormal basis Q = diag(lam^{-1/2}) V^H G_n (rank r <= K):
    evals_g, V_g = np.linalg.eigh(Gram)
    keep = evals_g > 1e-12 * max(np.max(evals_g), 1e-30)
    if not np.any(keep):
        return np.zeros_like(G_n)
    s_g = np.sqrt(evals_g[keep])
    V_k = V_g[:, keep]  # (K, r)
    # Orthonormal basis of row(G_n): Q_basis = (V_k / s_g)^H @ G_n -> shape (r, D), Q_basis @ Q_basis^H = I_r!
    Q_basis = (V_k / s_g[None, :]).conj().T @ G_n  # (r, D)
    # In Q_basis coordinates, G_n = (V_k * s_g) @ Q_basis! Let B = V_k * s_g (K x r).
    B = V_k * s_g[None, :]  # (K, r)
    # Then G_n^H diag(u_sens) G_n in Q_basis is B^H diag(u_sens) B (r x r Hermitian PSD!!)!
    H_r = B.conj().T @ (u_sens[:, None] * B)
    lam_r, U_r = np.linalg.eigh(H_r)
    lam_r = np.maximum(lam_r, 0.0)
    # Right-hand side for active k in Q_basis: R_act = B[act]^H * w_lin[act] -> shape (r, n_act)
    R_rot = U_r.conj().T @ (B[act].conj().T * w_lin[act][None, :])  # (r, n_act)
    weights_x = x_n[act]  # (n_act,)
    num_sq = np.sum((np.abs(R_rot) ** 2) * weights_x[None, :], axis=1)  # (r,)

    # Power(mu) = sum_i num_sq[i] / (lam_r[i] + mu)^2
    mu_min = 1e-15 * max(np.max(lam_r), 1.0)
    if np.sum(num_sq / np.maximum(lam_r + mu_min, 1e-30) ** 2) <= Pn_W:
        mu = mu_min
    else:
        lo, hi = mu_min, np.sqrt(np.sum(num_sq) / Pn_W) + np.max(lam_r)
        for _ in range(28):
            mid = 0.5 * (lo + hi)
            if np.sum(num_sq / (lam_r + mid) ** 2) > Pn_W:
                lo = mid
            else:
                hi = mid
        mu = hi

    F_rot = R_rot / (lam_r[:, None] + mu)  # (r, n_act)
    F_act = (U_r @ F_rot).T @ Q_basis  # (n_act, D)
    F_out = np.zeros_like(G_n)
    F_out[act] = F_act
    return F_out


def solve_precoder_split(G_n, H_spat_n, u_other, w_intra, w_lin, x_n, Pn_W, L):
    r"""
    Solve (I_L \otimes Q_spat + G_n^H diag(w_intra) G_n + mu I) f_k = w_lin[k] G_n[k]
    s.t. sum_k x_n[k] ||f_k||^2 <= Pn_W!
    Notice: ALL vectors H_spat_n (K x M) live in span(H_spat_n) of rank r_s <= K <= 50!
    """
    K_usr, M_ant = H_spat_n.shape
    act = np.where(x_n > 1e-6)[0]
    if len(act) == 0:
        return np.zeros_like(G_n)
    # Orthonormalize spatial subspace of H_spat_n (rank r_s <= K_usr <= 50, NOT M=256!)
    Gram_s = H_spat_n @ H_spat_n.conj().T
    evals_s, V_s = np.linalg.eigh(Gram_s)
    keep = evals_s > 1e-12 * max(np.max(evals_s), 1e-30)
    if not np.any(keep):
        return np.zeros_like(G_n)
    s_s = np.sqrt(evals_s[keep])
    V_sk = V_s[:, keep]
    Q_spat_basis = (V_sk / s_s[None, :]).conj().T @ H_spat_n  # (r_s, M_ant), orthonormal rows!
    B_spat = V_sk * s_s[None, :]  # (K, r_s): H_spat_n = B_spat @ Q_spat_basis!
    r_s = Q_spat_basis.shape[0]

    # Project G_n (K, L*M) into I_L \otimes Q_spat_basis -> shape (K, L*r_s)! Exact, zero loss!
    G_reshaped = G_n.reshape(K_usr, L, M_ant)
    B_st = np.einsum("klm,rm->klr", G_reshaped, Q_spat_basis.conj()).reshape(K_usr, L * r_s)

    # Spatial inter-sat penalty matrix in r_s space: H_inter = B_spat^H diag(u_other) B_spat (r_s x r_s)
    H_inter = B_spat.conj().T @ (u_other[:, None] * B_spat)
    # Full penalty matrix in L*r_s space (size <= 150 x 150 — eigendecomp takes 0.4 ms!!):
    H_tot = np.kron(np.eye(L), H_inter) + B_st.conj().T @ (w_intra[:, None] * B_st)
    lam_t, U_t = np.linalg.eigh(H_tot)
    lam_t = np.maximum(lam_t, 0.0)

    R_rot = U_t.conj().T @ (B_st[act].conj().T * w_lin[act][None, :])  # (L*r_s, n_act)
    weights_x = x_n[act]
    num_sq = np.sum((np.abs(R_rot) ** 2) * weights_x[None, :], axis=1)

    mu_min = 1e-15 * max(np.max(lam_t), 1.0)
    if np.sum(num_sq / np.maximum(lam_t + mu_min, 1e-30) ** 2) <= Pn_W:
        mu = mu_min
    else:
        lo, hi = mu_min, np.sqrt(np.sum(num_sq) / Pn_W) + np.max(lam_t)
        for _ in range(28):
            mid = 0.5 * (lo + hi)
            if np.sum(num_sq / (lam_t + mid) ** 2) > Pn_W:
                lo = mid
            else:
                hi = mid
        mu = hi

    F_st_act = (U_t @ (R_rot / (lam_t[:, None] + mu))).T  # (n_act, L*r_s)
    # Lift back to L*M_ant
    F_full_act = np.einsum("alr,rm->alm", F_st_act.reshape(len(act), L, r_s), Q_spat_basis).reshape(len(act), L * M_ant)
    F_out = np.zeros_like(G_n)
    F_out[act] = F_full_act
    return F_out


def run_design(H_spatial, nu_nk, Pn_W, L=3, mode="sync_design", Kn=2, n_outer=16):
    N_sat, K_usr, M_ant = H_spatial.shape
    if mode == "L1_spatial":
        L = 1
    ell = np.arange(L)[None, None, :, None]
    omega = nu_nk * Tr
    phase = np.exp(1j * 2.0 * np.pi * omega[:, :, None, None] * ell)
    G_stack = (H_spatial[:, :, None, :] * phase).reshape(N_sat, K_usr, L * M_ant)

    X_tilde = np.full((N_sat, K_usr), min(1.0 / N_sat, Kn / K_usr))
    norms = np.linalg.norm(G_stack, axis=2, keepdims=True)
    F_bar = G_stack / np.maximum(norms, 1e-30)
    p_init = Pn_W / np.maximum(np.sum(X_tilde, axis=1, keepdims=True), 1e-12)
    F_bar = F_bar * np.sqrt(p_init)[:, :, None]

    eps = 1.0
    scores = np.zeros((N_sat, K_usr))
    for it in range(n_outer):
        C_coh = np.einsum("mjd,mkd->mjk", G_stack.conj(), F_bar, optimize=True)
        P_coh = np.abs(C_coh) ** 2
        weighted_coh = np.einsum("mk,mjk->mj", X_tilde, P_coh)
        tot_coh_at_j = np.sum(weighted_coh, axis=0)

        if mode == "async_aware" and L > 1:
            F_reshaped = F_bar.reshape(N_sat, K_usr, L, M_ant)
            C_snap = np.einsum("sja,skla->sjkl", H_spatial.conj(), F_reshaped, optimize=True)
            P_incoh = np.sum(np.abs(C_snap) ** 2, axis=3)
            weighted_inc = np.einsum("mk,mjk->mj", X_tilde, P_incoh)
            tot_inc_at_j = np.sum(weighted_inc, axis=0)

        gamma = np.zeros((N_sat, K_usr))
        alpha = np.zeros((N_sat, K_usr), dtype=complex)
        for n in range(N_sat):
            S_n = np.diag(P_coh[n])
            if mode == "async_aware" and L > 1:
                I_intra = weighted_coh[n] - X_tilde[n] * S_n
                I_inter = tot_inc_at_j - weighted_inc[n]
                I_n = np.maximum(I_intra + I_inter, 0.0) + sigma2
            else:
                I_n = np.maximum(tot_coh_at_j - X_tilde[n] * S_n, 0.0) + sigma2
            gamma[n] = S_n / I_n
            alpha[n] = np.sqrt(1.0 + gamma[n]) * np.diag(C_coh[n]) / (S_n + I_n)

        w_rx = X_tilde * (np.abs(alpha) ** 2)
        u_sens = np.sum(w_rx, axis=0)
        w_lin = np.sqrt(1.0 + gamma) * np.conj(alpha)

        for n in range(N_sat):
            if mode == "async_aware" and L > 1:
                u_other = np.maximum(u_sens - w_rx[n], 0.0)
                F_bar[n] = solve_precoder_split(
                    G_stack[n], H_spatial[n], u_other, w_rx[n], w_lin[n], X_tilde[n], Pn_W, L
                )
            else:
                F_bar[n] = solve_precoder_coh(G_stack[n], u_sens, w_lin[n], X_tilde[n], Pn_W)

        C_coh = np.einsum("mjd,mkd->mjk", G_stack.conj(), F_bar, optimize=True)
        P_coh = np.abs(C_coh) ** 2
        if mode == "async_aware" and L > 1:
            F_reshaped = F_bar.reshape(N_sat, K_usr, L, M_ant)
            C_snap = np.einsum("sja,skla->sjkl", H_spatial.conj(), F_reshaped, optimize=True)
            P_incoh = np.sum(np.abs(C_snap) ** 2, axis=3)
            for n in range(N_sat):
                pen_intra = np.einsum("j,jk->k", w_rx[n], P_coh[n]) - w_rx[n] * np.diag(P_coh[n])
                u_other = np.maximum(u_sens - w_rx[n], 0.0)
                pen_inter = np.einsum("j,jk->k", u_other, P_incoh[n])
                scores[n] = (
                    np.log(1.0 + gamma[n]) - gamma[n]
                    + 2.0 * np.real(w_lin[n] * np.diag(C_coh[n]))
                    - np.abs(alpha[n]) ** 2 * (sigma2 + np.diag(P_coh[n]))
                    - pen_intra - pen_inter
                ) / L
        else:
            for n in range(N_sat):
                pen_all = np.einsum("j,jk->k", u_sens, P_coh[n]) - w_rx[n] * np.diag(P_coh[n])
                scores[n] = (
                    np.log(1.0 + gamma[n]) - gamma[n]
                    + 2.0 * np.real(w_lin[n] * np.diag(C_coh[n]))
                    - np.abs(alpha[n]) ** 2 * (sigma2 + np.diag(P_coh[n]))
                    - pen_all
                ) / L

        if it < n_outer - 1:
            X_tilde = sinkhorn_bmatch(scores, Kn=Kn, eps=eps)
            eps = max(eps / 1.45, 5e-3)

    X_star = hard_bmatch_greedy(scores, Kn=Kn)
    for _ in range(6):
        C_coh = np.einsum("mjd,mkd->mjk", G_stack.conj(), F_bar, optimize=True)
        P_coh = np.abs(C_coh) ** 2
        weighted_coh = np.einsum("mk,mjk->mj", X_star, P_coh)
        tot_coh_at_j = np.sum(weighted_coh, axis=0)
        if mode == "async_aware" and L > 1:
            F_reshaped = F_bar.reshape(N_sat, K_usr, L, M_ant)
            C_snap = np.einsum("sja,skla->sjkl", H_spatial.conj(), F_reshaped, optimize=True)
            P_incoh = np.sum(np.abs(C_snap) ** 2, axis=3)
            weighted_inc = np.einsum("mk,mjk->mj", X_star, P_incoh)
            tot_inc_at_j = np.sum(weighted_inc, axis=0)

        gamma = np.zeros((N_sat, K_usr))
        alpha = np.zeros((N_sat, K_usr), dtype=complex)
        for n in range(N_sat):
            S_n = np.diag(P_coh[n])
            if mode == "async_aware" and L > 1:
                I_intra = weighted_coh[n] - X_star[n] * S_n
                I_inter = tot_inc_at_j - weighted_inc[n]
                I_n = np.maximum(I_intra + I_inter, 0.0) + sigma2
            else:
                I_n = np.maximum(tot_coh_at_j - X_star[n] * S_n, 0.0) + sigma2
            gamma[n] = X_star[n] * S_n / I_n
            alpha[n] = X_star[n] * np.sqrt(1.0 + gamma[n]) * np.diag(C_coh[n]) / (S_n + I_n)

        w_rx = X_star * (np.abs(alpha) ** 2)
        u_sens = np.sum(w_rx, axis=0)
        w_lin = np.sqrt(1.0 + gamma) * np.conj(alpha)
        for n in range(N_sat):
            if mode == "async_aware" and L > 1:
                u_other = np.maximum(u_sens - w_rx[n], 0.0)
                F_bar[n] = solve_precoder_split(
                    G_stack[n], H_spatial[n], u_other, w_rx[n], w_lin[n], X_star[n], Pn_W, L
                )
            else:
                F_bar[n] = solve_precoder_coh(G_stack[n], u_sens, w_lin[n], X_star[n], Pn_W)

    return X_star, F_bar, L


def evaluate_se(H_spatial, nu_nk, res_tau_nk, X_star, F_bar, L, eval_mode="sync", T_unit=8.92e-6, rx_mmse=False):
    """
    Evaluate true achievable sum SE [bit/s/Hz]:
      - eval_mode == 'sync': Idealized synchronous snapshot model (Yun Nov 2026 Eq. 46)
      - eval_mode == 'async': Exact post-cell-center-ephemeris physical arrival model with symbol duration T_unit!
      - rx_mmse: Steelman receiver upgrade! Instead of Yun's fixed v_k = [1,..,1]/sqrt(L),
        give User k the optimal LxL MMSE temporal combiner v_k = R_{y_k}^{-1} h_{eff,k}!!
    """
    N_sat, K_usr, M_ant = H_spatial.shape
    ell = np.arange(L)[None, None, :, None]
    omega = nu_nk * Tr
    phase = np.exp(1j * 2.0 * np.pi * omega[:, :, None, None] * ell)
    # Per-snapshot channel g_{m,j}[l] = H_spatial[m,j] * phase[m,j,l], and per-snapshot precoder f_{m,k}[l] = sqrt(L) F_bar_l
    G_snap = H_spatial[:, :, None, :] * phase  # (N, K, L, M)
    F_snap = np.sqrt(L) * F_bar.reshape(N_sat, K_usr, L, M_ant)  # (N, K, L, M)

    # Complex scalar gain at snapshot l: A[m, j, k, l] = g_{m,j}[l]^H f_{m,k}[l]
    A_snap = np.einsum("sjla,skla->sjkl", G_snap.conj(), F_snap, optimize=True)  # (N_tx, K_rx, K_tx, L)

    sum_se = 0.0
    for n in range(N_sat):
        for k in np.where(X_star[n] > 0.5)[0]:
            # Desired vector across L snapshots at user k: d_vec in C^L
            d_vec = A_snap[n, k, k, :]  # (L,)
            # Build exact LxL interference-plus-noise covariance R_in at user k
            R_in = sigma2 * np.eye(L, dtype=complex)
            for m in range(N_sat):
                for kp in np.where(X_star[m] > 0.5)[0]:
                    if m == n and kp == k:
                        continue
                    v_mkp = A_snap[m, k, kp, :]  # (L,)
                    if eval_mode == "sync" or m == n:
                        eta_coh = 1.0
                    else:
                        dtau = abs(res_tau_nk[m, k] - res_tau_nk[n, k])
                        eta_coh = max(0.0, 1.0 - dtau / T_unit) ** 2
                    # Exact covariance across L snapshots: eta_coh * v v^H + (1 - eta_coh) * diag(|v|^2)!
                    R_in += eta_coh * np.outer(v_mkp, v_mkp.conj()) + (1.0 - eta_coh) * np.diag(np.abs(v_mkp) ** 2)

            if rx_mmse and L > 1:
                # Optimal L-tap MMSE receive temporal filter (Steelman R1/R3 upgrade!)
                sinr = np.real(d_vec.conj() @ np.linalg.solve(R_in, d_vec))
            else:
                # Yun Nov 2026 Eq. (46) combiner w = 1_L / sqrt(L)
                w = np.ones(L, dtype=complex) / np.sqrt(L)
                S_pow = np.abs(np.vdot(w, d_vec)) ** 2
                I_pow = np.real(w.conj() @ R_in @ w)
                sinr = S_pow / max(I_pow, 1e-30)
            sum_se += np.log2(1.0 + max(sinr, 0.0)) / L
    return sum_se


rng = np.random.default_rng(20261204)
n_trials = 10

for Pn_dBm in [35.0, 40.0, 45.0]:
    Pn_W = 10.0 ** ((Pn_dBm - 30.0) / 10.0)
    res = {k: [] for k in [
        "L1_sync", "YunL3_sync", "SplitL3_sync",
        "L1_async_8u9", "YunL3_async_8u9", "YunL3_rxMMSE_8u9", "SplitL3_async_8u9", "SplitL3_rxMMSE_8u9",
        "YunL3_async_100u", "SplitL3_async_100u",
    ]}
    dtau_list = []
    for tr in range(n_trials):
        Hs, nu, rtau = generate_scene(rng, N_sat=7, K_usr=50)
        # Record inter-sat |Delta tau| stats
        dtau_all = np.abs(rtau[:, None, :] - rtau[None, :, :])
        dtau_list.append(np.median(dtau_all[np.triu_indices(7, k=1)]) * 1e6)

        X_l1, F_l1, _ = run_design(Hs, nu, Pn_W, L=1, mode="L1_spatial", Kn=2)
        X_y3, F_y3, _ = run_design(Hs, nu, Pn_W, L=3, mode="sync_design", Kn=2)
        X_s3, F_s3, _ = run_design(Hs, nu, Pn_W, L=3, mode="async_aware", Kn=2)

        res["L1_sync"].append(evaluate_se(Hs, nu, rtau, X_l1, F_l1, 1, "sync"))
        res["YunL3_sync"].append(evaluate_se(Hs, nu, rtau, X_y3, F_y3, 3, "sync"))
        res["SplitL3_sync"].append(evaluate_se(Hs, nu, rtau, X_s3, F_s3, 3, "sync"))

        res["L1_async_8u9"].append(evaluate_se(Hs, nu, rtau, X_l1, F_l1, 1, "async", T_unit=8.92e-6))
        res["YunL3_async_8u9"].append(evaluate_se(Hs, nu, rtau, X_y3, F_y3, 3, "async", T_unit=8.92e-6, rx_mmse=False))
        res["YunL3_rxMMSE_8u9"].append(evaluate_se(Hs, nu, rtau, X_y3, F_y3, 3, "async", T_unit=8.92e-6, rx_mmse=True))
        res["SplitL3_async_8u9"].append(evaluate_se(Hs, nu, rtau, X_s3, F_s3, 3, "async", T_unit=8.92e-6, rx_mmse=False))
        res["SplitL3_rxMMSE_8u9"].append(evaluate_se(Hs, nu, rtau, X_s3, F_s3, 3, "async", T_unit=8.92e-6, rx_mmse=True))

        res["YunL3_async_100u"].append(evaluate_se(Hs, nu, rtau, X_y3, F_y3, 3, "async", T_unit=100e-6, rx_mmse=False))
        res["SplitL3_async_100u"].append(evaluate_se(Hs, nu, rtau, X_s3, F_s3, 3, "async", T_unit=100e-6, rx_mmse=False))

    print(f"=== Pn = {Pn_dBm:.0f} dBm (median inter-sat |Delta_tau| = {np.mean(dtau_list):.1f} us) ===")
    for k, v in res.items():
        print(f"  {k:22s}: {np.mean(v):6.2f} +/- {np.std(v)/np.sqrt(len(v)):4.2f} bit/s/Hz")

print(f"Elapsed: {time.time() - t0:.2f}s")
