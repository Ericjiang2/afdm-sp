import time
import numpy as np

t0 = time.time()

# Test Yuan, Guo, Jin, Z. Liu & P. Xiao (Nov 2026, arXiv:2611.14877v1) setting:
# N = 256 (fast <20s probe; scales identically to N=512), P = 4 paths, l_max = 6, alpha_max = 1, kv = 3
# Note: 2 Q_full = 2 * (l_max + 1) * (2*alpha_max + 2*kv + 1) = 2 * 7 * 9 = 126 / 256 = 49.2% guard overhead!
# Check equal-net-throughput coded achievable rate / uncoded & soft-feedback BER across:
#   1. Oracle_CSI (0% guard, Np=24 interleaved pilots known, true H)
#   2. FullGuard_EP (2Q=126 guard + 1 pilot = 49.6% overhead, R1-swept pilot power rho_p, Off-grid NOMP/LS + LMMSE)
#   3. PartialGuard_EP_R1 (R1 sweep over guard width G in {32, 64, 96, 126} AND rho_p + 2-iter soft-symbol JCED!)
#   4. Yuan26_Interleaved_R1 (0% guard, Np=24 interleaved pilots = 9.4% overhead, R1 sweep over pilot boost rho_p + 3-iter soft-JCED)

N = 256
P = 4
l_max = 6
alpha_max = 1
kv = 3
c1 = (2 * (alpha_max + kv) + 1) / (2.0 * N)  # 2*N*c1 = 9
c2 = 1.0 / (2.0 * np.pi * N)  # irrational c2

n_idx = np.arange(N)
Lambda_c1 = np.exp(-1j * 2.0 * np.pi * c1 * (n_idx ** 2))
Lambda_c2 = np.exp(-1j * 2.0 * np.pi * c2 * (n_idx ** 2))


def daft(s_t):
    return Lambda_c2 * np.fft.fft(Lambda_c1 * s_t, norm="ortho")


def idaft(x_af):
    return np.conj(Lambda_c1) * np.fft.ifft(np.conj(Lambda_c2) * x_af, norm="ortho")


def make_channel(rng):
    delays = rng.choice(np.arange(l_max + 1), size=P, replace=False)
    delays.sort()
    delays[0] = 0
    dopplers = rng.integers(-alpha_max, alpha_max + 1, size=P) + rng.uniform(-0.5, 0.5, size=P)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P) + 1j * rng.standard_normal(P))
    # Build exact time-domain N x N channel H_t (with CPP phase)
    H_t = np.zeros((N, N), dtype=complex)
    for l_i, nu_i, h_i in zip(delays, dopplers, gains):
        # y_t[n] = sum_i h_i exp(-j 2pi nu_i n / N) * gamma_i[n] * s[(n - l_i) mod N]
        src = (n_idx - l_i) % N
        cpp_phase = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop_phase = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        H_t[n_idx, src] += h_i * cpp_phase * dop_phase
    # Equivalent DAFT channel H_af = A H_t A^H
    # Compute columns via batched DAFT
    A_H = np.conj(Lambda_c1)[:, None] * np.fft.ifft(np.diag(np.conj(Lambda_c2)), axis=0, norm="ortho")
    HA_H = H_t @ A_H
    H_af = Lambda_c2[:, None] * np.fft.fft(Lambda_c1[:, None] * HA_H, axis=0, norm="ortho")
    return H_t, H_af, delays, dopplers, gains


def atom_time(l_cand, nu_cand, s_known):
    src = (n_idx - l_cand) % N
    cpp_phase = np.where(n_idx < l_cand, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_cand))), 1.0)
    dop_phase = np.exp(-1j * 2.0 * np.pi * nu_cand * n_idx / N)
    return cpp_phase * dop_phase * s_known[src]


def nomp_channel_est(y_t, x_ref_af, sigma2_eff, K_max=6):
    """Clean continuous-Doppler NOMP on known/soft-reconstructed reference signal s_ref = A^H x_ref_af."""
    s_ref = idaft(x_ref_af)
    r = y_t.copy()
    nu_grid = np.linspace(-(alpha_max + 0.5), alpha_max + 0.5, 25)
    est_paths = []
    for _ in range(K_max):
        best_val = -1.0
        best_l, best_nu = 0, 0.0
        for l_c in range(l_max + 1):
            src = (n_idx - l_c) % N
            cpp_s = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_c))), 1.0) * s_ref[src]
            # Vectorized correlation over nu_grid
            E = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)  # (G, N)
            corrs = E @ (np.conj(cpp_s) * r)
            norms2 = np.sum(np.abs(cpp_s) ** 2)
            scores = (np.abs(corrs) ** 2) / max(norms2, 1e-30)
            idx = int(np.argmax(scores))
            if scores[idx] > best_val:
                best_val = scores[idx]
                best_l = l_c
                best_nu = nu_grid[idx]
        # 5-point local Golden/fine search on nu around best_nu
        fine_nu = np.linspace(max(-(alpha_max + 0.5), best_nu - 0.12), min(alpha_max + 0.5, best_nu + 0.12), 17)
        src = (n_idx - best_l) % N
        cpp_s = np.where(n_idx < best_l, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - best_l))), 1.0) * s_ref[src]
        corrs = np.exp(1j * 2.0 * np.pi * fine_nu[:, None] * n_idx[None, :] / N) @ (np.conj(cpp_s) * r)
        best_nu = float(fine_nu[int(np.argmax(np.abs(corrs)))])

        # CFAR stopping threshold against effective interference+noise
        if best_val < 3.2 * sigma2_eff and len(est_paths) >= 1:
            break
        est_paths.append((best_l, best_nu))
        # Refit all selected path gains via regularized LS
        Phi = np.column_stack([atom_time(lp, nup, s_ref) for lp, nup in est_paths])
        h_hat = np.linalg.solve(Phi.conj().T @ Phi + 1e-6 * np.eye(len(est_paths)), Phi.conj().T @ y_t)
        r = y_t - Phi @ h_hat

    # Construct H_t_hat and H_af_hat
    Phi = np.column_stack([atom_time(lp, nup, s_ref) for lp, nup in est_paths])
    # Regularized MMSE gain given average path variance 1/len(est_paths)
    h_hat = np.linalg.solve(Phi.conj().T @ Phi + sigma2_eff * len(est_paths) * np.eye(len(est_paths)), Phi.conj().T @ y_t)
    H_t_hat = np.zeros((N, N), dtype=complex)
    for (l_i, nu_i), h_i in zip(est_paths, h_hat):
        src = (n_idx - l_i) % N
        cpp_phase = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop_phase = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        H_t_hat[n_idx, src] += h_i * cpp_phase * dop_phase
    A_H = np.conj(Lambda_c1)[:, None] * np.fft.ifft(np.diag(np.conj(Lambda_c2)), axis=0, norm="ortho")
    H_af_hat = Lambda_c2[:, None] * np.fft.fft(Lambda_c1[:, None] * (H_t_hat @ A_H), axis=0, norm="ortho")
    return H_af_hat


# 16-QAM constellation (unit average energy)
pts_1d = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
QAM16 = np.array([x + 1j * y for x in pts_1d for y in pts_1d])


def soft_qam_mmse(z_eq, v_eq, const=QAM16):
    # Posterior mean and variance on 16-QAM
    d2 = np.abs(z_eq[:, None] - const[None, :]) ** 2 / np.maximum(v_eq[:, None], 1e-6)
    d2 -= np.min(d2, axis=1, keepdims=True)
    prob = np.exp(-d2)
    prob /= np.sum(prob, axis=1, keepdims=True)
    mean = prob @ const
    var = np.sum(prob * (np.abs(const[None, :] - mean[:, None]) ** 2), axis=1)
    # Achievable symbol-wise GMI / Gaussian MI proxy & symbol error rate
    return mean, var, prob


print("Script written; ready to run after P2 finishes.")

def run_trial_scheme(H_t, H_af, w_af, scheme, rho_p, guard_G=0, n_jced=2, rng=None):
    w_t = idaft(w_af)
    sigma2 = float(np.mean(np.abs(w_af) ** 2))
    if scheme == "ep":
        # 1 pilot at index 0, guard_G/2 zeros on each side -> total overhead = guard_G + 1
        half_G = guard_G // 2
        pilot_idx = np.array([0])
        guard_mask = np.zeros(N, dtype=bool)
        guard_mask[: half_G + 1] = True
        if half_G > 0:
            guard_mask[N - half_G :] = True
        data_idx = np.where(~guard_mask)[0]
    elif scheme == "interleaved":
        # Np = 24 uniformly interleaved pilots, 0 guard -> overhead = 24/256 = 9.38%
        Np = 24
        pilot_idx = np.round(np.linspace(0, N - N / Np, Np)).astype(int)
        guard_mask = np.zeros(N, dtype=bool)
        guard_mask[pilot_idx] = True
        data_idx = np.where(~guard_mask)[0]
    else:
        raise ValueError(scheme)

    N_d = len(data_idx)
    # Total frame energy = N! Pilot energy = rho_p * N, Data energy = (1 - rho_p) * N
    E_p_each = (rho_p * N) / len(pilot_idx)
    E_d_each = ((1.0 - rho_p) * N) / N_d

    x_af = np.zeros(N, dtype=complex)
    p_seq = np.exp(1j * 2.0 * np.pi * np.arange(len(pilot_idx)) ** 2 / max(len(pilot_idx), 1))
    x_af[pilot_idx] = np.sqrt(E_p_each) * p_seq
    sym_idx = rng.integers(0, 16, size=N_d)
    d_true = QAM16[sym_idx]  # unit energy
    x_af[data_idx] = np.sqrt(E_d_each) * d_true

    y_af = H_af @ x_af + w_af
    y_t = H_t @ idaft(x_af) + w_t

    if scheme == "ep" and guard_G == 126 and n_jced == -1:
        # Oracle CSI control on interleaved layout
        pass

    # Iteration 0 channel estimation
    x_ref = np.zeros(N, dtype=complex)
    x_ref[pilot_idx] = x_af[pilot_idx]
    sigma2_init = sigma2 + (1.0 - rho_p) * (1.0 if scheme == "interleaved" else max(0.0, 1.0 - guard_G / 126.0))
    H_hat = nomp_channel_est(y_t, x_ref, sigma2_init)

    # Iterative LMMSE + soft-symbol JCED (R3 equal feedback!)
    mean_d = np.zeros(N_d, dtype=complex)
    var_d = np.ones(N_d)
    for it in range(n_jced + 1):
        # Cancel pilot + current soft data mean
        x_mean = np.zeros(N, dtype=complex)
        x_mean[pilot_idx] = x_af[pilot_idx]
        x_mean[data_idx] = np.sqrt(E_d_each) * mean_d
        res_y = y_af - H_hat @ x_mean

        H_d = H_hat[:, data_idx] * np.sqrt(E_d_each)  # effective channel on unit-energy d_true
        # Diagonal prior variance v_prior = var_d; compute unbiased LMMSE!
        # Cov_y = H_d diag(var_d) H_d^H + sigma2_res I
        nmse_proxy = max(sigma2 / max(rho_p * N / P, 1.0), 1e-4) if it == 0 else sigma2 / (N / P)
        sig_eff = sigma2 + nmse_proxy * (1.0 - rho_p) * float(np.mean(var_d))
        C_y = (H_d * var_d[None, :]) @ H_d.conj().T + sig_eff * np.eye(N)
        W = np.linalg.solve(C_y, H_d)  # N x N_d, W^H res_y
        gain = np.real(np.sum(np.conj(W) * H_d, axis=0))  # diag(W^H H_d), not multiplied by var_d yet
        # Unbiased estimate z_eq = mean_d + (W^H res_y) / gain, extrinsic variance v_ext = 1/gain - var_d
        raw = W.conj().T @ res_y
        z_eq = mean_d + raw / np.maximum(gain, 1e-6)
        v_eq = np.maximum(1.0 / np.maximum(gain, 1e-6) - var_d, 1e-4)
        mean_d, var_d, prob = soft_qam_mmse(z_eq, v_eq)

        if it < n_jced:
            x_ref_it = np.zeros(N, dtype=complex)
            x_ref_it[pilot_idx] = x_af[pilot_idx]
            x_ref_it[data_idx] = np.sqrt(E_d_each) * mean_d
            sig_re = sigma2 + (1.0 - rho_p) * float(np.mean(var_d))
            H_hat = nomp_channel_est(y_t, x_ref_it, sig_re)

    # Compute true-symbol log-likelihood (achievable coded rate in bits per block / N = net SE [bit/s/Hz]!)
    p_true = np.clip(prob[np.arange(N_d), sym_idx], 1e-12, 1.0)
    # GMI / pragmatic coded mutual information per symbol: 4 + E[log2 p(d_true | z_eq)]
    mi_sym = max(0.0, 4.0 + float(np.mean(np.log2(p_true))))
    net_se = (N_d / N) * mi_sym
    ser = float(np.mean(np.argmax(prob, axis=1) != sym_idx))
    nmse = float(np.linalg.norm(H_hat - H_af) ** 2 / np.linalg.norm(H_af) ** 2)
    return net_se, ser, nmse


def run_oracle(H_af, w_af, rng):
    # Same 9.38% pilot overhead or 0% overhead Oracle CSI LMMSE
    sigma2 = float(np.mean(np.abs(w_af) ** 2))
    Np = 24
    N_d = N - Np
    sym_idx = rng.integers(0, 16, size=N_d)
    d_true = QAM16[sym_idx]
    data_idx = np.arange(N_d)
    E_d_each = N / N_d
    H_d = H_af[:, data_idx] * np.sqrt(E_d_each)
    y_af = H_d @ d_true + w_af
    C_y = H_d @ H_d.conj().T + sigma2 * np.eye(N)
    W = np.linalg.solve(C_y, H_d)
    gain = np.real(np.sum(np.conj(W) * H_d, axis=0))
    z_eq = (W.conj().T @ y_af) / np.maximum(gain, 1e-6)
    v_eq = np.maximum(1.0 / np.maximum(gain, 1e-6) - 1.0, 1e-4)
    _, _, prob = soft_qam_mmse(z_eq, v_eq)
    p_true = np.clip(prob[np.arange(N_d), sym_idx], 1e-12, 1.0)
    net_se = (N_d / N) * max(0.0, 4.0 + float(np.mean(np.log2(p_true))))
    ser = float(np.mean(np.argmax(prob, axis=1) != sym_idx))
    return net_se, ser


if __name__ == "__main__":
    rng = np.random.default_rng(42)
    for snr_db in [10.0, 14.0, 18.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        stats = {}
        for tr in range(12):
            H_t, H_af, _, _, _ = make_channel(rng)
            w_af = np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
            stats.setdefault("Oracle_9pct", []).append(run_oracle(H_af, w_af, np.random.default_rng(1000 + tr)))
            for G in [126, 64, 32]:
                for rho in [0.15, 0.25]:
                    key = f"EP_G{G}_rho{int(rho*100)}"
                    res = run_trial_scheme(H_t, H_af, w_af, "ep", rho, guard_G=G, n_jced=2, rng=np.random.default_rng(1000 + tr))
                    stats.setdefault(key, []).append(res[:2])
            for rho in [0.094, 0.20, 0.30]:
                key = f"Inter_Np24_rho{int(rho*100)}"
                res = run_trial_scheme(H_t, H_af, w_af, "interleaved", rho, n_jced=3, rng=np.random.default_rng(1000 + tr))
                stats.setdefault(key, []).append(res[:2])
        print(f"=== 16-QAM SNR = {snr_db:.0f} dB ===")
        for k, v in stats.items():
            arr = np.array(v)
            print(f"  {k:22s}: NetSE = {np.mean(arr[:,0]):.3f} bit/s/Hz, SER = {np.mean(arr[:,1]):.4f}")
    print(f"Total elapsed: {time.time() - t0:.2f}s")
