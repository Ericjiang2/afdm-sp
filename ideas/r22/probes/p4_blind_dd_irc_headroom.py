import time
import numpy as np

t0 = time.time()

# GATES §3 Question 3 Headroom Check (Probe P4):
# Scenario: High-mobility SIMO/MIMO receiver (Nr = 2 antennas, e.g. vehicular/rail/NTN terminal at 300-500 km/h)
# Desired signal x1 (AFDM or OFDM, N=256, P1=3 paths, l_max=6, nu_max=2.0) with normal pilot overhead
# Uncoordinated co-channel interferer x2 (100% unknown random QAM data, NO interferer pilot, NO muted CSI-IM!)
# arriving via P2=3 local scatterers around the vehicle (distinct AoAs, delays in [0..6], Jakes Dopplers in [-2.0, +2.0]), SIR = 0 dB (equal power!), SNR = 18 dB.
#
# First test EVEN WITH KNOWN H1 (pure detection headroom first, then imperfect CE!) so we isolate whether Steelman IRC
# (Spatial IRC, R1-tuned Sliding-Frequency-Window PRB-IRC, R1-tuned Space-Time FIR ST-IRC) can whiten H2*x2!

N = 256
Nr = 2
P1 = 3
P2 = 3
l_max = 6
nu_max = 2.0  # e.g. fc=5.9 GHz V2X or 7 GHz FR3 at 350-500 km/h with 15 kHz SCS -> nu_max = 1.5..2.3
c1 = (2 * int(np.ceil(nu_max) + 2) + 1) / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


def make_simo_dd_channel(rng, P_paths):
    """Generate Nr x N time-domain channel matrices [H_t^{(0)}, ..., H_t^{(Nr-1)}] (CP/CPP circular)."""
    delays = rng.choice(np.arange(l_max + 1), size=P_paths, replace=False)
    delays.sort()
    delays[0] = 0
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P_paths)
    # Physical Jakes coupling: UE velocity induces nu_p = nu_max * cos(angle_p), AoA steering a_R(angle_p)
    dopplers = nu_max * np.cos(angles)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P_paths) + 1j * rng.standard_normal(P_paths))
    H_t_list = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        src = (n_idx - l_i) % N
        dop = np.exp(1j * 2.0 * np.pi * nu_i * n_idx / N)
        # Use standard CP (both desired and interferer use standard CP-multicarrier / ZP-block!)
        for r in range(Nr):
            steer_r = np.exp(1j * np.pi * r * np.sin(th_i))
            H_t_list[r][n_idx, src] += g_i * steer_r * dop
    return H_t_list, delays, dopplers, gains, angles


def eval_gmi_from_linear_mmse(H1_stack, y_stack, C_inv_H1, C_inv_y, sym_idx):
    # Effective unbiased LMMSE for unit-energy x1:
    # W = (H1^H C_z^{-1} H1 + I)^{-1} H1^H C_z^{-1}? Wait: exact Woodbury LMMSE!
    # Posterior precision of x1 given Gaussian prior I_N: J_post = I_N + H1^H C_z^{-1} H1
    G = H1_stack.conj().T @ C_inv_H1  # (N, N)
    rhs = H1_stack.conj().T @ C_inv_y  # (N,)
    post_cov = np.linalg.inv(np.eye(N) + G)
    x_mmse = post_cov @ rhs
    # Extrinsic mean and variance for symbol m:
    # post_cov[m,m] = 1 / (1 + gamma_ext[m]) -> gamma_ext[m] = 1/post_cov[m,m] - 1
    diag_p = np.real(np.diag(post_cov))
    v_ext = np.maximum(diag_p / np.maximum(1.0 - diag_p, 1e-6), 1e-5)
    z_ext = x_mmse / np.maximum(1.0 - diag_p, 1e-6)

    d2 = np.abs(z_ext[:, None] - QAM16[None, :]) ** 2 / v_ext[:, None]
    d2 -= np.min(d2, axis=1, keepdims=True)
    prob = np.exp(-d2)
    prob /= np.sum(prob, axis=1, keepdims=True)
    true_bits = BITS16[sym_idx]
    gmi = 0.0
    for b in range(4):
        p1 = np.clip(np.sum(prob[:, BITS16[:, b] == 1], axis=1), 1e-12, 1.0 - 1e-12)
        llr = np.log((1.0 - p1) / p1)
        sign = np.where(true_bits[:, b] == 0, 1.0, -1.0)
        gmi += max(0.0, 1.0 - float(np.mean(np.log2(1.0 + np.exp(np.clip(-sign * llr, -40.0, 40.0))))))
    ser = float(np.mean(np.argmax(prob, axis=1) != sym_idx))
    return gmi, ser


rng = np.random.default_rng(20261205)
for sir_db in [0.0, -3.0]:
    P_int = 10.0 ** (-sir_db / 10.0)
    sigma2 = 10.0 ** (-18.0 / 10.0)  # SNR = 18 dB
    res = {k: [] for k in [
        "Genie_H2_Whitened",
        "White_IgnoreInt",
        "Exact_Spatial_IRC",
        "FreqPRB_IRC_GenieZ",  # EVEN CHEATING: give FreqPRB_IRC the EXACT clean interference realization z = H2*s2 + w!!
        "ST_FIR5_IRC_GenieZ",  # EVEN CHEATING: give stationary 5-tap Space-Time IRC the EXACT clean z = H2*s2 + w!!
    ]}
    for tr in range(15):
        H1_t, _, _, _, _ = make_simo_dd_channel(rng, P1)
        H2_t, _, _, _, _ = make_simo_dd_channel(rng, P2)

        sym_idx = rng.integers(0, 16, size=N)
        x1_af = QAM16[sym_idx]
        s1_t = AH_mat @ x1_af

        s2_t = QAM16[rng.integers(0, 16, size=N)] * np.sqrt(P_int)  # interferer symbols (unknown!)
        # Note unitary transform of i.i.d. QAM has covariance P_int * I_N
        s2_t = (F_mat.conj().T @ QAM16[rng.integers(0, 16, size=N)]) * np.sqrt(P_int)

        w_t = [np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N)) for _ in range(Nr)]
        z_t = [H2_t[r] @ s2_t + w_t[r] for r in range(Nr)]
        y_t = [H1_t[r] @ s1_t + z_t[r] for r in range(Nr)]

        # Stack time-domain 2N x N effective channels onto x1_af:
        H1_st = np.vstack([H1_t[r] @ AH_mat for r in range(Nr)])  # (2N, N)
        H2_st = np.vstack([H2_t[r] for r in range(Nr)])            # (2N, N)
        y_st = np.concatenate(y_t)
        z_st = np.concatenate(z_t)

        # 1. Genie_H2_Whitened (knows H2_t, NOT s2_t!)
        Cz_true = P_int * (H2_st @ H2_st.conj().T) + sigma2 * np.eye(Nr * N)
        res["Genie_H2_Whitened"].append(eval_gmi_from_linear_mmse(
            H1_st, y_st, np.linalg.solve(Cz_true, H1_st), np.linalg.solve(Cz_true, y_st), sym_idx
        ))

        # 2. White_IgnoreInt
        sig_iso = P_int + sigma2
        res["White_IgnoreInt"].append(eval_gmi_from_linear_mmse(
            H1_st, y_st, H1_st / sig_iso, y_st / sig_iso, sym_idx
        ))

        # 3. Exact_Spatial_IRC (2x2 instantaneous spatial covariance R_spat = E[z_t[n] z_t[n]^H])
        Z_mat_t = np.vstack(z_t)  # (2, N)
        R_spat = (Z_mat_t @ Z_mat_t.conj().T) / N + 1e-4 * np.eye(Nr)
        R_spat_inv = np.linalg.inv(R_spat)
        # Apply R_spat_inv at every time sample n: kron(R_spat_inv, I_N)
        C_inv_spat = np.kron(R_spat_inv, np.eye(N))
        res["Exact_Spatial_IRC"].append(eval_gmi_from_linear_mmse(
            H1_st, y_st, C_inv_spat @ H1_st, C_inv_spat @ y_st, sym_idx
        ))

        # 4. FreqPRB_IRC_GenieZ (R1 best frequency window W_f=9 on EXACT interference z_f = F z_t!)
        Z_mat_f = np.vstack([F_mat @ z_t[r] for r in range(Nr)])  # (2, N)
        H1_f = np.vstack([F_mat @ H1_t[r] @ AH_mat for r in range(Nr)])
        y_f = np.concatenate([F_mat @ y_t[r] for r in range(Nr)])
        # Build block-diagonal 2x2 inverse covariance per frequency k using sliding window W_f = 9 + R1 shrinkage
        Wf = 9
        C_inv_H1_f = np.zeros_like(H1_f)
        C_inv_y_f = np.zeros_like(y_f)
        for k in range(N):
            win = (k + np.arange(-(Wf // 2), Wf // 2 + 1)) % N
            Zs = Z_mat_f[:, win]
            Rk = (Zs @ Zs.conj().T) / Wf + 0.05 * P_int * np.eye(Nr)
            Rk_inv = np.linalg.inv(Rk)
            idx_pair = [k, N + k]
            C_inv_H1_f[idx_pair, :] = Rk_inv @ H1_f[idx_pair, :]
            C_inv_y_f[idx_pair] = Rk_inv @ y_f[idx_pair]
        res["FreqPRB_IRC_GenieZ"].append(eval_gmi_from_linear_mmse(
            H1_f, y_f, C_inv_H1_f, C_inv_y_f, sym_idx
        ))

        # 5. Stationary Space-Time Multi-Tap IRC (L_lag = 5 taps -> block-Toeplitz 2N x 2N covariance estimated from EXACT z_t!)
        # Estimate stationary cross-lag covariance R_lag[d] = (1/N) sum_n z_t[n] z_t[n-d]^H for |d| <= 6!
        L_lag = 6
        Cz_stat = np.zeros((Nr * N, Nr * N), dtype=complex)
        for r1 in range(Nr):
            for r2 in range(Nr):
                blk = np.zeros((N, N), dtype=complex)
                for d in range(-L_lag, L_lag + 1):
                    src = (n_idx - d) % N
                    c_d = np.mean(z_t[r1] * np.conj(z_t[r2][src]))
                    blk[n_idx, src] = c_d
                Cz_stat[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] = blk
        # Project Cz_stat to PSD + R1 diagonal loading so it's valid covariance
        evals_c, V_c = np.linalg.eigh(Cz_stat)
        Cz_stat_psd = (V_c * np.maximum(evals_c, sigma2)[None, :]) @ V_c.conj().T + 0.03 * P_int * np.eye(Nr * N)
        res["ST_FIR5_IRC_GenieZ"].append(eval_gmi_from_linear_mmse(
            H1_st, y_st, np.linalg.solve(Cz_stat_psd, H1_st), np.linalg.solve(Cz_stat_psd, y_st), sym_idx
        ))

    print(f"=== Nr=2, P1=3, P2=3, nu_max=2.0, SNR=18 dB, SIR = {sir_db:.0f} dB ===")
    for k, v in res.items():
        arr = np.array(v)
        print(f"  {k:24s}: GMI = {np.mean(arr[:,0]):.3f} bit/sym, SER = {np.mean(arr[:,1]):.4f}")

print(f"Elapsed: {time.time() - t0:.2f}s")
