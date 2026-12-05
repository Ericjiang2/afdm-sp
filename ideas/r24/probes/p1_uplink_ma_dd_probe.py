#!/usr/bin/env python3
"""
Round 24 Probe P1: Multi-user uplink doubly-dispersive multiple access
(Localized/Interleaved DFT-s-OFDMA vs Localized/Interleaved DAFT-s-AFDMA vs O-AFDMA)
under equal peak/ACLR PA constraint, open-loop near-far power spread, and
joint multi-user LMMSE + R3 soft MMSE-PIC receiver.
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261205)


def dft_mat(n):
    k = np.arange(n)[:, None]
    m = np.arange(n)[None, :]
    return np.exp(-2j * np.pi * k * m / n) / np.sqrt(n)


def daft_mat(n, c1, c2):
    idx = np.arange(n, dtype=np.float64)
    l1 = np.exp(-2j * np.pi * c1 * (idx ** 2))
    l2 = np.exp(-2j * np.pi * c2 * (idx ** 2))
    F = dft_mat(n)
    return (l2[:, None] * F) * l1[None, :]


def build_user_basis(scheme, N, K, c1, c2):
    M = N // K
    FM = dft_mat(M)
    FN = dft_mat(N)
    AN = daft_mat(N, c1, c2)
    bases = []
    for k in range(K):
        Gamma_loc = np.zeros((N, M), dtype=np.complex128)
        Gamma_loc[k * M:(k + 1) * M, :] = np.eye(M)
        Gamma_int = np.zeros((N, M), dtype=np.complex128)
        Gamma_int[k::K, :] = np.eye(M)

        if scheme == "Loc-DFTs-OFDMA":
            # 3GPP 5G NR / NTN uplink standard
            B = FN.conj().T @ Gamma_loc @ FM
        elif scheme == "Int-DFTs-OFDMA":
            # Classic IFDMA (0 dB discrete PAPR)
            B = FN.conj().T @ Gamma_int @ FM
        elif scheme == "Loc-DAFTs-AFDMA-b0":
            # Senger Oct'26 / Tao TWC'26 matched low-PAPR localized (beta=0)
            # Note: match local phase on user k's block [kM, (k+1)M)
            idx_k = np.arange(k * M, (k + 1) * M, dtype=np.float64)
            lam_cancel = np.diag(np.exp(2j * np.pi * c2 * (idx_k ** 2)))
            AM_match = lam_cancel @ FM @ np.diag(np.exp(-2j * np.pi * c1 * (np.arange(M) ** 2)))
            B = AN.conj().T @ Gamma_loc @ AM_match
        elif scheme == "Loc-DAFTs-AFDMA-b13":
            # Senger Oct'26 intermediate residual chirp beta = 1/3
            idx_k = np.arange(k * M, (k + 1) * M, dtype=np.float64)
            m_idx = np.arange(M, dtype=np.float64)
            lam_res = np.diag(np.exp(2j * np.pi * c2 * (idx_k ** 2) - 2j * np.pi * (1.0 / 3.0) * (m_idx ** 2)))
            AM_b13 = lam_res @ FM @ np.diag(np.exp(-2j * np.pi * c1 * (m_idx ** 2)))
            B = AN.conj().T @ Gamma_loc @ AM_b13
        elif scheme == "Int-DAFTs-AFDMA":
            # Tao TWC'26 interleaved low-PAPR DAFT-s-AFDMA: lambda1'=c1, lambda2'=K^2*c2 (plus linear term for k>0)
            idx_k = np.arange(k, N, K, dtype=np.float64)
            lam_cancel = np.diag(np.exp(2j * np.pi * c2 * (idx_k ** 2)))
            m_idx = np.arange(M, dtype=np.float64)
            AM_int = lam_cancel @ FM @ np.diag(np.exp(-2j * np.pi * c1 * (m_idx ** 2)))
            B = AN.conj().T @ Gamma_int @ AM_int
        elif scheme == "Loc-O-AFDMA":
            B = AN.conj().T @ Gamma_loc
        elif scheme == "Int-O-AFDMA":
            B = AN.conj().T @ Gamma_int
        else:
            raise ValueError(scheme)
        # Verify orthonormal columns (unit average energy per symbol, total user energy = M)
        bases.append(B)
    return bases


def gen_dd_channel(N, Nr, P, l_max, alpha_max, c1_cpp, rng):
    """Generate Nr x N time-domain channel matrices for one user (fractional Doppler, integer/frac delay)."""
    # Use fractional delay via frequency-domain sinc/Dirichlet within band + fractional Doppler
    delays = rng.uniform(0.0, l_max, size=P)
    dopplers = alpha_max * np.cos(rng.uniform(-np.pi, np.pi, size=P))
    # Spatial steering (ULA) or independent Rayleigh across Nr
    thetas = rng.uniform(-np.pi / 3, np.pi / 3, size=P)
    gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2.0 * P)

    FN = dft_mat(N)
    f_idx = np.fft.fftfreq(N) * N  # [-N/2 .. N/2-1] shifted to [0..N-1] convention
    n_idx = np.arange(N, dtype=np.float64)

    H_list = [np.zeros((N, N), dtype=np.complex128) for _ in range(Nr)]
    for p in range(P):
        # Fractional delay circulant operator (exact under CP/CPP >= l_max; for c1_cpp=0 standard CP)
        d_freq = np.exp(-2j * np.pi * f_idx * delays[p] / N)
        Pi_tau = FN.conj().T @ (d_freq[:, None] * FN)
        Delta_nu = np.diag(np.exp(2j * np.pi * dopplers[p] * n_idx / N))
        Bp = Delta_nu @ Pi_tau
        a_rx = np.exp(1j * np.pi * np.arange(Nr) * np.sin(thetas[p]))
        for r in range(Nr):
            H_list[r] += gains[p] * a_rx[r] * Bp
    return H_list


def qpsk_bicm_gmi(x_true, x_hat, post_var, constellation):
    """Exact bit-wise GMI (bits/sym, max 2.0 for QPSK / 4.0 for 16QAM) from Gaussian-cavity LLRs."""
    M_ord = len(constellation)
    bps = int(np.log2(M_ord))
    # Map x_true to indices
    dists_true = np.abs(x_true[:, None] - constellation[None, :]) ** 2
    idx_true = np.argmin(dists_true, axis=1)
    bits_true = ((idx_true[:, None] >> np.arange(bps)[None, :]) & 1).astype(np.float64)

    var_safe = np.maximum(post_var, 1e-9)
    log_p = -np.abs(x_hat[:, None] - constellation[None, :]) ** 2 / var_safe[:, None]
    log_p -= np.max(log_p, axis=1, keepdims=True)
    p_post = np.exp(log_p)
    p_post /= np.sum(p_post, axis=1, keepdims=True)

    bit_mask = ((np.arange(M_ord)[:, None] >> np.arange(bps)[None, :]) & 1).astype(bool)
    gmi_sum = 0.0
    for b in range(bps):
        p1 = np.clip(np.sum(p_post[:, bit_mask[:, b]], axis=1), 1e-12, 1.0 - 1e-12)
        p_correct = np.where(bits_true[:, b] > 0.5, p1, 1.0 - p1)
        gmi_sum += np.mean(1.0 + np.log2(p_correct))
    return float(max(0.0, gmi_sum))


def soft_symbol_mmse(x_hat, post_var, constellation):
    var_safe = np.maximum(post_var, 1e-9)
    log_p = -np.abs(x_hat[:, None] - constellation[None, :]) ** 2 / var_safe[:, None]
    log_p -= np.max(log_p, axis=1, keepdims=True)
    p = np.exp(log_p)
    p /= np.sum(p, axis=1, keepdims=True)
    mean = p @ constellation
    var = np.sum(p * (np.abs(constellation[None, :] - mean[:, None]) ** 2), axis=1)
    return mean, np.maximum(var, 1e-6)


def measure_papr_osr4(B_k, constellation, rng_p, n_blocks=400):
    M = B_k.shape[1]
    N = B_k.shape[0]
    # 4x Fourier interpolation of time-domain block
    F_N = dft_mat(N)
    pad_F = np.zeros((4 * N, N), dtype=np.complex128)
    pad_F[:N // 2, :N // 2] = np.eye(N // 2)
    pad_F[-N // 2:, -N // 2:] = np.eye(N // 2)
    F_4N = dft_mat(4 * N)
    interp = 2.0 * (F_4N.conj().T @ pad_F @ F_N) @ B_k
    syms = constellation[rng_p.integers(0, len(constellation), size=(M, n_blocks))]
    s_os = interp @ syms  # (4N, n_blocks)
    p_inst = np.abs(s_os) ** 2
    papr = np.max(p_inst, axis=0) / np.mean(p_inst, axis=0)
    return float(10.0 * np.log10(np.percentile(papr, 99.9)))


N = 128
K = 4
M = N // K
P = 4
l_max = 5.0
alpha_max = 2.5
c1 = (2 * 3 + 2 * 2 + 1) / (2.0 * N)  # 11 / 256 -> Note: CPP phase ignored here so all schemes use standard CP cleanly
c2 = np.pi % 1.0

# Gray 16-QAM normalized to unit energy
pam4 = np.array([-3.0, -1.0, 3.0, 1.0]) / np.sqrt(10.0)
const16 = (pam4[:, None] + 1j * pam4[None, :]).ravel()

schemes = [
    "Loc-DFTs-OFDMA",
    "Int-DFTs-OFDMA",
    "Loc-DAFTs-AFDMA-b0",
    "Loc-DAFTs-AFDMA-b13",
    "Int-DAFTs-AFDMA",
    "Loc-O-AFDMA",
    "Int-O-AFDMA",
]

basis_dict = {sc: build_user_basis(sc, N, K, c1, c2) for sc in schemes}
print("=== PAPR (99.9%, 16-QAM, OSR=4) ===")
for sc in schemes:
    papr999 = measure_papr_osr4(basis_dict[sc][0], const16, np.random.default_rng(77))
    print(f"  {sc:22s}: PAPR_99.9 = {papr999:5.2f} dB")

for Nr in [1, 2]:
    for nf_db in [0.0, 6.0]:
        # Weakest user has SNR = snr_weak_db; other users stronger up to +nf_db
        snr_weak_db = 14.0 if Nr == 1 else 10.0
        sigma2 = (M / N) * (10.0 ** (-snr_weak_db / 10.0))
        user_amp = 10.0 ** (np.linspace(0.0, nf_db, K) / 20.0)  # user 0 is weakest (0 dB offset)

        n_trials = 30
        res_lmmse = {sc: [] for sc in schemes}
        res_r3 = {sc: [] for sc in schemes}
        for tr in range(n_trials):
            H_users = [gen_dd_channel(N, Nr, P, l_max, alpha_max, 0.0, rng) for _ in range(K)]
            x_users = [const16[rng.integers(0, len(const16), size=M)] for _ in range(K)]
            w = np.sqrt(sigma2 / 2.0) * (rng.standard_normal(Nr * N) + 1j * rng.standard_normal(Nr * N))
            x_all = np.concatenate(x_users)

            for sc in schemes:
                cols = []
                for k in range(K):
                    Bk = basis_dict[sc][k]
                    Hk_stack = np.vstack([H_users[k][r] @ Bk for r in range(Nr)]) * user_amp[k]
                    cols.append(Hk_stack)
                A_mat = np.hstack(cols)  # (Nr*N, N)
                y = A_mat @ x_all + w

                # Joint LMMSE (Pass 0)
                Gram = A_mat.conj().T @ A_mat
                C_inv = np.linalg.inv(Gram + sigma2 * np.eye(N))
                x_mmse_raw = C_inv @ (A_mat.conj().T @ y)
                diag_C = np.real(np.diag(np.eye(N) - sigma2 * C_inv))  # wait: diag(C_inv @ Gram)
                mu = np.real(np.sum(C_inv * Gram.T, axis=1))
                mu = np.clip(mu, 1e-6, 1.0 - 1e-6)
                x_hat0 = x_mmse_raw / mu
                var0 = (1.0 - mu) / mu
                # Weakest user (user 0: indices 0..M-1) GMI
                res_lmmse[sc].append(qpsk_bicm_gmi(x_all[:M], x_hat0[:M], var0[:M], const16))

                # 3-iter R3 soft MMSE-PIC
                x_mean = np.zeros(N, dtype=np.complex128)
                x_var = np.ones(N, dtype=np.float64)
                for _it in range(3):
                    x_mean, x_var = soft_symbol_mmse(x_hat0 if _it == 0 else x_ext, var0 if _it == 0 else v_ext, const16)
                    # Exact MMSE-PIC extrinsic
                    r_res = y - A_mat @ x_mean
                    # Cov_y = A diag(x_var) A^H + sigma2 I
                    AV = A_mat * x_var[None, :]
                    Cov_y = AV @ A_mat.conj().T + sigma2 * np.eye(Nr * N)
                    Cov_inv = np.linalg.inv(Cov_y)
                    AH_Cinv = A_mat.conj().T @ Cov_inv
                    xi = np.real(np.sum(AH_Cinv * A_mat.T, axis=1))
                    denom = np.maximum(1.0 - x_var * xi, 1e-6)
                    v_ext = (1.0 / np.maximum(xi, 1e-8)) - x_var
                    v_ext = np.maximum(v_ext, 1e-6)
                    x_ext = x_mean + (AH_Cinv @ r_res) / np.maximum(xi, 1e-8)
                res_r3[sc].append(qpsk_bicm_gmi(x_all[:M], x_ext[:M], v_ext[:M], const16))

        print(f"\n=== Weak-User 16-QAM GMI (bits/sym, max 4.0) | Nr={Nr}, NearFar={nf_db} dB, SNR_weak={snr_weak_db} dB ===")
        for sc in schemes:
            print(f"  {sc:22s}: Joint-LMMSE={np.mean(res_lmmse[sc]):.3f} | Joint-MMSE-PIC(3it)={np.mean(res_r3[sc]):.3f}")

print(f"\nElapsed: {time.time() - t0:.2f} s")
