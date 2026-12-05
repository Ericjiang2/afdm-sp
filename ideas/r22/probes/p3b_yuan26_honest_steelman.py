import time
import numpy as np

t0 = time.time()

N = 256
P = 4
l_max = 6
alpha_max = 1
kv = 3
c1 = (2 * (alpha_max + kv) + 1) / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)

n_idx = np.arange(N)
Lambda_c1 = np.exp(-1j * 2.0 * np.pi * c1 * (n_idx ** 2))
Lambda_c2 = np.exp(-1j * 2.0 * np.pi * c2 * (n_idx ** 2))

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16_GRAY = np.zeros(16, dtype=complex)
BITS_GRAY = np.zeros((16, 4), dtype=int)
for b_idx in range(16):
    bi = (b_idx >> 2) & 3
    bq = b_idx & 3
    QAM16_GRAY[b_idx] = (gray_1d[bi] + 1j * gray_1d[bq]) / np.sqrt(10.0)
    BITS_GRAY[b_idx] = [(b_idx >> 3) & 1, (b_idx >> 2) & 1, (b_idx >> 1) & 1, b_idx & 1]


def daft(s_t):
    return Lambda_c2 * np.fft.fft(Lambda_c1 * s_t, norm="ortho")


def idaft(x_af):
    return np.conj(Lambda_c1) * np.fft.ifft(np.conj(Lambda_c2) * x_af, norm="ortho")


A_H_MAT = np.conj(Lambda_c1)[:, None] * np.fft.ifft(np.diag(np.conj(Lambda_c2)), axis=0, norm="ortho")
A_MAT = A_H_MAT.conj().T


def to_af_mat(H_t):
    return Lambda_c2[:, None] * np.fft.fft(Lambda_c1[:, None] * (H_t @ A_H_MAT), axis=0, norm="ortho")


def make_channel(rng):
    delays = rng.choice(np.arange(l_max + 1), size=P, replace=False)
    delays.sort()
    delays[0] = 0
    dopplers = rng.integers(-alpha_max, alpha_max + 1, size=P) + rng.uniform(-0.5, 0.5, size=P)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P) + 1j * rng.standard_normal(P))
    H_t = np.zeros((N, N), dtype=complex)
    for l_i, nu_i, h_i in zip(delays, dopplers, gains):
        src = (n_idx - l_i) % N
        cpp_phase = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop_phase = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        H_t[n_idx, src] += h_i * cpp_phase * dop_phase
    return H_t, to_af_mat(H_t)


def atom_time(l_cand, nu_cand, s_known, obs_mask=None):
    src = (n_idx - l_cand) % N
    cpp_phase = np.where(n_idx < l_cand, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_cand))), 1.0)
    dop_phase = np.exp(-1j * 2.0 * np.pi * nu_cand * n_idx / N)
    v = cpp_phase * dop_phase * s_known[src]
    return v if obs_mask is None else v[obs_mask]


def nomp_est(y_t, s_ref, sigma2_init_guess, obs_mask=None, K_max=6):
    y_obs = y_t if obs_mask is None else y_t[obs_mask]
    idx_obs = n_idx if obs_mask is None else n_idx[obs_mask]
    r = y_obs.copy()
    nu_grid = np.linspace(-(alpha_max + 0.5), alpha_max + 0.5, 33)
    est_paths = []
    for _ in range(K_max):
        sig_res_est = float(np.mean(np.abs(r) ** 2))
        best_val = -1.0
        best_l, best_nu = 0, 0.0
        for l_c in range(l_max + 1):
            v0 = atom_time(l_c, 0.0, s_ref, obs_mask)
            nrm2 = float(np.sum(np.abs(v0) ** 2))
            if nrm2 < 1e-12:
                continue
            E = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * idx_obs[None, :] / N)
            corrs = E @ (np.conj(v0) * r)
            scores = (np.abs(corrs) ** 2) / nrm2
            idx = int(np.argmax(scores))
            if scores[idx] > best_val:
                best_val = float(scores[idx])
                best_l = l_c
                best_nu = float(nu_grid[idx])
        fine_nu = np.linspace(max(-(alpha_max + 0.5), best_nu - 0.10), min(alpha_max + 0.5, best_nu + 0.10), 21)
        v0 = atom_time(best_l, 0.0, s_ref, obs_mask)
        corrs = np.exp(1j * 2.0 * np.pi * fine_nu[:, None] * idx_obs[None, :] / N) @ (np.conj(v0) * r)
        best_nu = float(fine_nu[int(np.argmax(np.abs(corrs)))])

        if best_val < 3.2 * max(sigma2_init_guess, 0.20 * sig_res_est) and len(est_paths) >= 1:
            break
        est_paths.append((best_l, best_nu))
        Phi = np.column_stack([atom_time(lp, nup, s_ref, obs_mask) for lp, nup in est_paths])
        h_hat = np.linalg.solve(Phi.conj().T @ Phi + 1e-6 * np.eye(len(est_paths)), Phi.conj().T @ y_obs)
        r = y_obs - Phi @ h_hat

    Phi = np.column_stack([atom_time(lp, nup, s_ref, obs_mask) for lp, nup in est_paths])
    Gram = Phi.conj().T @ Phi
    h_ls = np.linalg.solve(Gram + 1e-6 * np.eye(len(est_paths)), Phi.conj().T @ y_obs)
    dof = max(len(y_obs) - len(est_paths), 1)
    sig_post = max(float(np.sum(np.abs(y_obs - Phi @ h_ls) ** 2)) / dof, sigma2_init_guess)
    h_mmse = np.linalg.solve(Gram + sig_post * len(est_paths) * np.eye(len(est_paths)), Phi.conj().T @ y_obs)
    cov_h = np.linalg.inv(Gram / max(sig_post, 1e-8) + len(est_paths) * np.eye(len(est_paths)))
    mse_h_tot = float(np.real(np.trace(cov_h)))

    H_t_hat = np.zeros((N, N), dtype=complex)
    for (l_i, nu_i), h_i in zip(est_paths, h_mmse):
        src = (n_idx - l_i) % N
        cpp_phase = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop_phase = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        H_t_hat[n_idx, src] += h_i * cpp_phase * dop_phase
    return H_t_hat, to_af_mat(H_t_hat), mse_h_tot


def gmi_and_soft(z_eq, v_eq, sym_idx):
    d2 = np.abs(z_eq[:, None] - QAM16_GRAY[None, :]) ** 2 / np.maximum(v_eq[:, None], 1e-5)
    d2 -= np.min(d2, axis=1, keepdims=True)
    prob = np.exp(-d2)
    prob /= np.sum(prob, axis=1, keepdims=True)
    mean = prob @ QAM16_GRAY
    var = np.sum(prob * (np.abs(QAM16_GRAY[None, :] - mean[:, None]) ** 2), axis=1)

    gmi = 0.0
    true_bits = BITS_GRAY[sym_idx]
    for b in range(4):
        p1 = np.clip(np.sum(prob[:, BITS_GRAY[:, b] == 1], axis=1), 1e-12, 1.0 - 1e-12)
        p0 = np.clip(1.0 - p1, 1e-12, 1.0 - 1e-12)
        llr = np.log(p0 / p1)
        sign = np.where(true_bits[:, b] == 0, 1.0, -1.0)
        gmi += max(0.0, 1.0 - float(np.mean(np.log2(1.0 + np.exp(np.clip(-sign * llr, -40.0, 40.0))))))
    ser = float(np.mean(np.argmax(prob, axis=1) != sym_idx))
    return mean, var, gmi, ser


def eval_daft_scheme(H_t, H_af, w_af, scheme, rho_p, guard_G=0, n_jced=2, rng=None):
    w_t = idaft(w_af)
    sigma2 = float(np.mean(np.abs(w_af) ** 2))
    if scheme == "ep":
        half_G = guard_G // 2
        pilot_idx = np.array([0])
        guard_mask = np.zeros(N, dtype=bool)
        guard_mask[: half_G + 1] = True
        if half_G > 0:
            guard_mask[N - half_G :] = True
        data_idx = np.where(~guard_mask)[0]
    elif scheme == "interleaved":
        Np = 24
        pilot_idx = np.round(np.linspace(0, N - N / Np, Np)).astype(int)
        guard_mask = np.zeros(N, dtype=bool)
        guard_mask[pilot_idx] = True
        data_idx = np.where(~guard_mask)[0]
    else:
        raise ValueError(scheme)

    N_d = len(data_idx)
    E_p_each = (rho_p * N) / len(pilot_idx)
    E_d_each = ((1.0 - rho_p) * N) / N_d
    x_af = np.zeros(N, dtype=complex)
    p_seq = np.exp(1j * 2.0 * np.pi * np.arange(len(pilot_idx)) ** 2 / max(len(pilot_idx), 1))
    x_af[pilot_idx] = np.sqrt(E_p_each) * p_seq
    sym_idx = rng.integers(0, 16, size=N_d)
    d_true = QAM16_GRAY[sym_idx]
    x_af[data_idx] = np.sqrt(E_d_each) * d_true

    y_af = H_af @ x_af + w_af
    y_t = H_t @ idaft(x_af) + w_t

    x_ref = np.zeros(N, dtype=complex)
    x_ref[pilot_idx] = x_af[pilot_idx]
    _, H_hat, mse_h = nomp_est(y_t, idaft(x_ref), sigma2)

    mean_d = np.zeros(N_d, dtype=complex)
    var_d = np.ones(N_d)
    for it in range(n_jced + 1):
        x_mean = np.zeros(N, dtype=complex)
        x_mean[pilot_idx] = x_af[pilot_idx]
        x_mean[data_idx] = np.sqrt(E_d_each) * mean_d
        res_y = y_af - H_hat @ x_mean
        H_d = H_hat[:, data_idx] * np.sqrt(E_d_each)
        # Honest channel-error-aware noise floor using posterior mse_h!
        sig_eff = sigma2 + mse_h * (1.0 - rho_p)
        C_y = (H_d * var_d[None, :]) @ H_d.conj().T + sig_eff * np.eye(N)
        W = np.linalg.solve(C_y, H_d)
        gain = np.real(np.sum(np.conj(W) * H_d, axis=0))
        z_eq = mean_d + (W.conj().T @ res_y) / np.maximum(gain, 1e-6)
        v_eq = np.maximum(1.0 / np.maximum(gain, 1e-6) - var_d, 1e-4)
        mean_d, var_d, gmi, ser = gmi_and_soft(z_eq, v_eq, sym_idx)
        if it < n_jced:
            x_ref_it = np.zeros(N, dtype=complex)
            x_ref_it[pilot_idx] = x_af[pilot_idx]
            x_ref_it[data_idx] = np.sqrt(E_d_each) * mean_d
            _, H_hat, mse_h = nomp_est(y_t, idaft(x_ref_it), sigma2 + (1.0 - rho_p) * float(np.mean(var_d)))
    nmse = float(np.linalg.norm(H_hat - H_af) ** 2 / np.linalg.norm(H_af) ** 2)
    return (N_d / N) * gmi, ser, nmse


def eval_td_clusters(H_t, H_af, w_af, n_clusters=3, Lp_cluster=8, rho_p=0.18, n_jced=1, rng=None):
    """
    Kannu & Schniter (IEEE TSP 2008) / 5G DMRS Periodic Time-Domain Pilot Clusters:
    Each cluster has [l_max zeros, Lp_cluster Zadoff-Chu pilot, l_max zeros] in time?
    WAIT: if data occupies the remaining time samples directly (or is precoded onto the remaining N - N_ovh TD subspace!),
    how much total TD overhead is needed so pilot observations have ZERO data interference AND data has ZERO pilot interference?
    Let's check exact delay-spread guard in time!
      - If TD pilot cluster occupies indices [a, a + L_blk - 1] where first l_max are zeros, next Lp are pilots, last l_max are zeros:
        * At receive indices [a + l_max, a + l_max + Lp - 1], the channel taps 0..l_max ONLY touch transmit indices [a, a + l_max + Lp - 1] -> ZERO data interference!
        *Total reserved TD slots per cluster = l_max + Lp + l_max? Wait: last l_max zeros prevent pilot from leaking into data? No, pilot is KNOWN so pilot leakage into data is cancelled cleanly! You ONLY need ONE-SIDED l_max zeros BEFORE the pilot so unknown data doesn't leak into pilot observations [a + l_max, a + l_max + Lp - 1]!!
      - WAIT A SECOND! Check that! If transmit slots [a, a + l_max - 1] are ZERO, and [a + l_max, a + l_max + Lp - 1] are KNOWN PILOT, then receive samples y_t[a + l_max : a + l_max + Lp] depend ONLY on s_t[a : a + l_max + Lp], which are 100% zeros + known pilots -> ZERO DATA INTERFERENCE with ONLY l_max + Lp TD slots per cluster!!
      - And how do we multiplex N_d = N - K_c*(l_max + Lp) data symbols across the remaining N_d TD slots while preserving full AFDM chirp diversity?!
        Project N_d QAM symbols onto an N x N_d isometric chirp/DAFT-subframe basis spanning the N_d data TD slots (i.e. Punctured/Subblock DAFT on the N_d data time slots)!!
    """
    w_t = idaft(w_af)
    sigma2 = float(np.mean(np.abs(w_af) ** 2))
    L_slot = l_max + Lp_cluster  # total reserved TD samples per cluster!
    starts = [int(round(c * N / n_clusters)) for c in range(n_clusters)]
    td_reserved = np.zeros(N, dtype=bool)
    obs_clean = np.zeros(N, dtype=bool)
    s_pilot = np.zeros(N, dtype=complex)

    tot_pilots = n_clusters * Lp_cluster
    E_p_each = (rho_p * N) / tot_pilots
    for c_idx, st in enumerate(starts):
        idx_guard = (st + np.arange(l_max)) % N
        idx_pil = (st + l_max + np.arange(Lp_cluster)) % N
        td_reserved[idx_guard] = True
        td_reserved[idx_pil] = True
        obs_clean[idx_pil] = True
        zc = np.exp(1j * np.pi * (c_idx + 1) * (np.arange(Lp_cluster) ** 2) / max(Lp_cluster, 1))
        s_pilot[idx_pil] = np.sqrt(E_p_each) * zc

    td_data_idx = np.where(~td_reserved)[0]
    N_d = len(td_data_idx)
    E_d_each = ((1.0 - rho_p) * N) / N_d
    sym_idx = rng.integers(0, 16, size=N_d)
    d_true = QAM16_GRAY[sym_idx]

    # Spread d_true unitarily across all N_d data TD slots via length-N_d IDAFT!
    n_d_grid = np.arange(N_d)
    c1_d = (2 * (alpha_max + kv) + 1) / (2.0 * N_d)
    c2_d = 1.0 / (2.0 * np.pi * N_d)
    L1_d = np.exp(-1j * 2.0 * np.pi * c1_d * (n_d_grid ** 2))
    L2_d = np.exp(-1j * 2.0 * np.pi * c2_d * (n_d_grid ** 2))
    U_H = np.conj(L1_d)[:, None] * np.fft.ifft(np.diag(np.conj(L2_d)), axis=0, norm="ortho")  # N_d x N_d unitary!

    s_data = np.zeros(N, dtype=complex)
    s_data[td_data_idx] = U_H @ (np.sqrt(E_d_each) * d_true)
    s_tx = s_pilot + s_data
    y_t = H_t @ s_tx + w_t

    # Iteration 0: Interference-free NOMP ONLY on obs_clean!!
    H_t_hat, _, mse_h = nomp_est(y_t, s_pilot, sigma2, obs_mask=obs_clean)

    mean_d = np.zeros(N_d, dtype=complex)
    var_d = np.ones(N_d)
    for it in range(n_jced + 1):
        res_y_t = y_t - H_t_hat @ (s_pilot + np.eye(N)[:, td_data_idx] @ (U_H @ (np.sqrt(E_d_each) * mean_d)))
        H_eff = (H_t_hat[:, td_data_idx] @ U_H) * np.sqrt(E_d_each)  # N x N_d
        sig_eff = sigma2 + mse_h * (1.0 - rho_p) * float(np.mean(var_d))
        C_y = (H_eff * var_d[None, :]) @ H_eff.conj().T + sig_eff * np.eye(N)
        W = np.linalg.solve(C_y, H_eff)
        gain = np.real(np.sum(np.conj(W) * H_eff, axis=0))
        z_eq = mean_d + (W.conj().T @ res_y_t) / np.maximum(gain, 1e-6)
        v_eq = np.maximum(1.0 / np.maximum(gain, 1e-6) - var_d, 1e-4)
        mean_d, var_d, gmi, ser = gmi_and_soft(z_eq, v_eq, sym_idx)
        if it < n_jced:
            s_ref_full = s_pilot.copy()
            s_ref_full[td_data_idx] = U_H @ (np.sqrt(E_d_each) * mean_d)
            H_t_hat, _, mse_h = nomp_est(y_t, s_ref_full, sigma2 + (1.0 - rho_p) * float(np.mean(var_d)), obs_mask=None)
    nmse = float(np.linalg.norm(H_t_hat - H_t) ** 2 / np.linalg.norm(H_t) ** 2)
    return (N_d / N) * gmi, ser, nmse


def eval_oracle(H_af, w_af, ovh_slots=24, rng=None):
    sigma2 = float(np.mean(np.abs(w_af) ** 2))
    N_d = N - ovh_slots
    sym_idx = rng.integers(0, 16, size=N_d)
    d_true = QAM16_GRAY[sym_idx]
    H_d = H_af[:, :N_d] * np.sqrt(N / N_d)
    y_af = H_d @ d_true + w_af
    C_y = H_d @ H_d.conj().T + sigma2 * np.eye(N)
    W = np.linalg.solve(C_y, H_d)
    gain = np.real(np.sum(np.conj(W) * H_d, axis=0))
    z_eq = (W.conj().T @ y_af) / np.maximum(gain, 1e-6)
    v_eq = np.maximum(1.0 / np.maximum(gain, 1e-6) - 1.0, 1e-4)
    _, _, gmi, ser = gmi_and_soft(z_eq, v_eq, sym_idx)
    return (N_d / N) * gmi, ser, 0.0


if __name__ == "__main__":
    rng = np.random.default_rng(42)
    for snr_db in [10.0, 14.0, 18.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        stats = {}
        for tr in range(12):
            H_t, H_af = make_channel(rng)
            w_af = np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
            stats.setdefault("Oracle_9pct(24)", []).append(eval_oracle(H_af, w_af, 24, np.random.default_rng(1000 + tr)))
            stats.setdefault("Oracle_14pct(36)", []).append(eval_oracle(H_af, w_af, 36, np.random.default_rng(1000 + tr)))
            stats.setdefault("EP_Full127(50%)", []).append(eval_daft_scheme(H_t, H_af, w_af, "ep", 0.18, guard_G=126, n_jced=1, rng=np.random.default_rng(1000 + tr)))
            stats.setdefault("EP_Part65(25%)", []).append(eval_daft_scheme(H_t, H_af, w_af, "ep", 0.22, guard_G=64, n_jced=2, rng=np.random.default_rng(1000 + tr)))
            stats.setdefault("InterDAFT_24(9%)", []).append(eval_daft_scheme(H_t, H_af, w_af, "interleaved", 0.25, n_jced=3, rng=np.random.default_rng(1000 + tr)))
            # Kannu & Schniter TD Pilot Clusters: 2*(6+6)=24 slots (9.4%) and 3*(6+6)=36 slots (14.1%)
            stats.setdefault("TDCluster_2x12(9%)", []).append(eval_td_clusters(H_t, H_af, w_af, n_clusters=2, Lp_cluster=6, rho_p=0.18, n_jced=1, rng=np.random.default_rng(1000 + tr)))
            stats.setdefault("TDCluster_3x12(14%)", []).append(eval_td_clusters(H_t, H_af, w_af, n_clusters=3, Lp_cluster=6, rho_p=0.18, n_jced=1, rng=np.random.default_rng(1000 + tr)))
        print(f"=== 16-QAM SNR = {snr_db:.0f} dB ===")
        for k, v in stats.items():
            arr = np.array(v)
            print(f"  {k:22s}: NetSE = {np.mean(arr[:,0]):.3f} bit/s/Hz, SER = {np.mean(arr[:,1]):.4f}, NMSE = {10*np.log10(max(np.mean(arr[:,2]), 1e-6)):6.2f} dB")
    print(f"Elapsed: {time.time() - t0:.2f}s")
