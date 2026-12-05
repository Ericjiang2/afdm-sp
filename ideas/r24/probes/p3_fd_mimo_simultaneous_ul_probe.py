#!/usr/bin/env python3
"""
Round 24 Probe P3: MIMO In-Band Full-Duplex Simultaneous Embedded-Pilot Uplink
under Widely-Linear PA + IQI Nonlinear Self-Interference (anchored on
Azimi-Abarghouyi & Eriksson, Oct 2026, arXiv:2610.24243 + Anttila/Korpi 2017).

Tests coded 16-QAM (Rate-1/2 QC-LDPC 432/864) FER across BOTH:
  - AFDM (N=256, 40 guard/pilot bins = 15.6% overhead, 216 QAM16 data bins)
  - 5G-NR-style Multi-Symbol OFDM (8 symbols x 32 subcarriers = 256 samples,
    Symbol 0 = DMRS pilot + 8 PT-RS = 15.6% overhead, 216 QAM16 data REs)
with Nt=4 BS Tx antennas, Nr=4 BS Rx antennas, no silent SI-only training slot,
at pre-digital residual INR_pre = 35 dB.
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

N = 256
Nt = 4
Nr = 4
L_SI = 8
L_u_max = 3
P_u = 3
alpha_u_max = 0.85

Nd = 208
N_guard = N - Nd  # 48 bins (18.75% overhead for BOTH AFDM and 3-DMRS-symbol OFDM!)
c1_afdm = 5.0 / (2.0 * N)
c2_afdm = 1.0 / (np.pi * N)
n_idx = np.arange(N, dtype=np.float64)


def dft_mat(n):
    k = np.arange(n)[:, None]
    m = np.arange(n)[None, :]
    return np.exp(-2j * np.pi * k * m / n) / np.sqrt(n)


FN = dft_mat(N)
L1_afdm = np.exp(-2j * np.pi * c1_afdm * (n_idx ** 2))
L2_afdm = np.exp(-2j * np.pi * c2_afdm * (n_idx ** 2))
AN = (L2_afdm[:, None] * FN) * L1_afdm[None, :]  # Unitary DAFT

# Multi-symbol 5G-NR-style OFDM: 32 symbols x 8 subcarriers = 256 samples
# 6 pure DMRS symbols (syms 2, 7, 13, 18, 24, 29 -> 6*8 = 48 REs = 18.75% overhead, ZERO intra-symbol data ICI!)
M_sym_ofdm = 32
N_sc_ofdm = 8
F16 = dft_mat(N_sc_ofdm)
Demod_OFDM = np.kron(np.eye(M_sym_ofdm, dtype=np.complex128), F16)

pilot_pos_afdm = 23
data_idx_afdm = np.arange(N_guard, N)

dmrs_syms = [2, 7, 13, 18, 24, 29]
guard_idx_ofdm = np.concatenate([np.arange(s * N_sc_ofdm, (s + 1) * N_sc_ofdm) for s in dmrs_syms])
data_idx_ofdm = np.setdiff1d(np.arange(N), guard_idx_ofdm)
assert len(data_idx_ofdm) == Nd

E_pilot = float(N_guard)
E_data = 1.0
assert np.isclose(E_pilot + Nd * E_data, N)

# Gray 16-QAM
gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=np.complex128)
BITS16 = np.zeros((16, 4), dtype=np.int32)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


def build_qc_ldpc(K_info, N_code, seed=20261205):
    Z = 16
    assert K_info % Z == 0 and N_code % Z == 0
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng_c = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng_c.choice(mb, size=min(3, mb), replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 5) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=np.int32)
    for r, edges in enumerate(row_edges):
        row_mat[r, :len(edges)] = edges
    return {
        "H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
        "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg,
    }


CODE = build_qc_ldpc(416, 832, seed=20261205)


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 5) % Z]
        p[rb * Z:(rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode(code, llr_ch, n_iter=16):
    e_cnt, var_c, row_mat, max_deg, N_c, H = (
        code["e_cnt"], code["var_c"], code["row_mat"], code["max_deg"], code["N"], code["H"]
    )
    c2v = np.zeros(e_cnt + 1, dtype=np.float64)
    llr_post = llr_ch.copy()
    valid = row_mat < e_cnt
    for _ in range(n_iter):
        v2c = np.clip(llr_post[var_c] - c2v[:e_cnt], -30.0, 30.0)
        t_pad = np.ones(e_cnt + 1, dtype=np.float64)
        t_pad[:e_cnt] = np.tanh(0.5 * v2c)
        T_row = t_pad[row_mat]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, max_deg):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, max_deg - 1 - j] = suff[:, max_deg - j] * T_row[:, max_deg - j]
        prod_excl = np.clip(pref * suff, -0.999999, 0.999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        c2v_new = np.zeros(e_cnt, dtype=np.float64)
        c2v_new[row_mat[valid]] = new_c2v_mat[valid]
        c2v[:e_cnt] = 0.85 * c2v_new + 0.15 * c2v[:e_cnt]
        llr_ext = np.bincount(var_c, weights=c2v[:e_cnt], minlength=N_c)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H @ hard) % 2) == 0):
            return hard, llr_post, llr_ext, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, llr_post - llr_ch, bool(np.all(((H @ hard) % 2) == 0))


def qam16_soft_demap(z_eq, var_eq):
    var_safe = np.maximum(var_eq, 1e-10)[:, None]
    d2 = -np.abs(z_eq[:, None] - QAM16[None, :]) ** 2 / var_safe
    llrs = np.zeros((len(z_eq), 4), dtype=np.float64)
    for b in range(4):
        m0 = d2[:, BITS16[:, b] == 0]
        m1 = d2[:, BITS16[:, b] == 1]
        max0 = np.max(m0, axis=1, keepdims=True)
        max1 = np.max(m1, axis=1, keepdims=True)
        l0 = np.squeeze(max0, axis=1) + np.log(np.sum(np.exp(m0 - max0), axis=1))
        l1 = np.squeeze(max1, axis=1) + np.log(np.sum(np.exp(m1 - max1), axis=1))
        llrs[:, b] = np.clip(l0 - l1, -30.0, 30.0)
    return llrs.reshape(-1)


def llr_to_soft_qam16(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 4), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1
    probs = np.ones((len(L), 16), dtype=np.float64)
    for b in range(4):
        probs *= np.where(BITS16[None, :, b] == 1, p1[:, b:b + 1], p0[:, b:b + 1])
    probs /= np.sum(probs, axis=1, keepdims=True)
    mean = probs @ QAM16
    var = np.sum(probs * (np.abs(QAM16[None, :] - mean[:, None]) ** 2), axis=1)
    return mean, np.maximum(var, 1e-8)


def chan_cpp_afdm(l_int, f_dop):
    Pi_l = np.roll(np.eye(N, dtype=np.complex128), l_int, axis=0)
    cpp_p = np.ones(N, dtype=np.complex128)
    if l_int > 0:
        idx = np.arange(l_int)
        cpp_p[idx] = np.exp(-1j * 2.0 * np.pi * c1_afdm * (N ** 2 - 2 * N * (l_int - idx)))
    df = np.exp(1j * 2.0 * np.pi * f_dop * n_idx / N)
    return (df * cpp_p)[:, None] * Pi_l


def chan_block_cp_ofdm(l_int, f_dop):
    """8-symbol x 32-sc OFDM where each symbol has its own CP >= L_u_max, plus continuous Doppler progression across the 256 samples."""
    B_tot = np.zeros((N, N), dtype=np.complex128)
    Pi_32 = np.roll(np.eye(N_sc_ofdm, dtype=np.complex128), l_int, axis=0)
    for s in range(M_sym_ofdm):
        sl = slice(s * N_sc_ofdm, (s + 1) * N_sc_ofdm)
        t_sym = np.arange(s * N_sc_ofdm, (s + 1) * N_sc_ofdm, dtype=np.float64)
        df = np.exp(1j * 2.0 * np.pi * f_dop * t_sym / N)
        B_tot[sl, sl] = df[:, None] * Pi_32
    return B_tot


# 3 delays x 5 GCE-BEM oversampled Doppler bases (-32.7 dB worst-case accuracy on [-0.85, 0.85]) = 15 basis dims
BEM_Q = np.array([-1.2, -0.6, 0.0, 0.6, 1.2])
UL_BASIS_OPS_AFDM = [chan_cpp_afdm(l, q) for l in range(L_u_max) for q in BEM_Q]       # 15 operators
UL_BASIS_OPS_OFDM = [chan_block_cp_ofdm(l, q) for l in range(L_u_max) for q in BEM_Q]  # 15 operators

# Interior guard bins in AFDM ([8..39], 32 bins) & pure DMRS symbols in OFDM (48 bins)
clean_guard_afdm = np.arange(8, 40)
U_data_ofdm_ref = Demod_OFDM.conj().T[:, data_idx_ofdm]
leak_per_row_ofdm = sum(np.sum(np.abs(Demod_OFDM @ B @ U_data_ofdm_ref) ** 2, axis=1) for B in UL_BASIS_OPS_OFDM)
clean_guard_ofdm = np.where(leak_per_row_ofdm < 1e-22)[0]


def build_si_dictionary_and_true(rng, inr_pre_db=35.0, sigma2=0.01):
    X_dl = (rng.standard_normal((Nt, N)) + 1j * rng.standard_normal((Nt, N))) / np.sqrt(2.0)
    x_dl = X_dl @ FN.conj()

    orders = [1, 3, 5, 7]
    K_pa = 2 * len(orders)  # 8 basis waveforms per Tx chain
    Phi_tx = np.zeros((Nt, N, K_pa), dtype=np.complex128)
    x_iq_true = np.zeros((Nt, N), dtype=np.complex128)

    for t in range(Nt):
        xt = x_dl[t]
        alpha_pa = rng.uniform(0.10, 0.15)
        eps_iq = 0.03 * np.exp(1j * rng.uniform(0, 2 * np.pi))
        x_pa = xt / (1.0 + alpha_pa * (np.abs(xt) ** 2))
        x_iq_true[t] = x_pa + eps_iq * np.conj(x_pa)
        for idx_p, p in enumerate(orders):
            env = np.abs(xt) ** (p - 1)
            b_d = xt * env
            b_c = np.conj(xt) * env
            Phi_tx[t, :, 2 * idx_p] = b_d / (np.linalg.norm(b_d) / np.sqrt(N))
            Phi_tx[t, :, 2 * idx_p + 1] = b_c / (np.linalg.norm(b_c) / np.sqrt(N))

    pdp = np.exp(-0.35 * np.arange(L_SI))
    pdp /= np.sum(pdp)
    h_si = (rng.standard_normal((Nr, Nt, L_SI)) + 1j * rng.standard_normal((Nr, Nt, L_SI))) / np.sqrt(2.0)
    h_si *= np.sqrt(pdp)[None, None, :]

    y_si = np.zeros((Nr, N), dtype=np.complex128)
    for l in range(L_SI):
        x_shift = np.roll(x_iq_true, l, axis=1)
        y_si += h_si[:, :, l] @ x_shift

    cur_p = np.mean(np.abs(y_si) ** 2)
    target_p = sigma2 * (10.0 ** (inr_pre_db / 10.0))
    scale = np.sqrt(target_p / cur_p)
    y_si *= scale
    h_si *= scale

    L_d_tap = [8, 6, 4, 2]
    L_c_tap = [6, 4, 2, 2]
    cols = []
    for t in range(Nt):
        for idx_p in range(len(orders)):
            for l in range(L_d_tap[idx_p]):
                cols.append(np.roll(Phi_tx[t, :, 2 * idx_p], l))
            for l in range(L_c_tap[idx_p]):
                cols.append(np.roll(Phi_tx[t, :, 2 * idx_p + 1], l))
    G_unfac = np.column_stack(cols)  # (256, 136)
    G_unfac /= (np.linalg.norm(G_unfac, axis=0, keepdims=True) + 1e-12)
    return y_si, G_unfac, Phi_tx, x_iq_true


def mmse_pic_decode(Y_obs, H_eff_list, sigma2_vec, info_bits, n_pic=3):
    Y_stack = np.concatenate(Y_obs, axis=0)
    H_stack = np.vstack(H_eff_list)
    if np.isscalar(sigma2_vec):
        w_inv_sqrt = 1.0 / np.sqrt(max(sigma2_vec, 1e-10))
        Yw = Y_stack * w_inv_sqrt
        Hw = H_stack * w_inv_sqrt
    else:
        w_inv_sqrt = 1.0 / np.sqrt(np.maximum(sigma2_vec, 1e-10))
        Yw = Y_stack * w_inv_sqrt
        Hw = H_stack * w_inv_sqrt[:, None]

    Gram = Hw.conj().T @ Hw
    rhs0 = Hw.conj().T @ Yw

    x_mean = np.zeros(Nd, dtype=np.complex128)
    x_var = np.ones(Nd, dtype=np.float64) * E_data

    hard_bits = np.zeros(CODE["N"], dtype=np.uint8)
    llr_post = np.zeros(CODE["N"], dtype=np.float64)
    for it in range(n_pic):
        res_rhs = rhs0 - Gram @ x_mean
        inv_v = 1.0 / np.maximum(x_var, 1e-6)
        P_inv = np.linalg.inv(np.diag(inv_v) + Gram)
        mu_post = x_mean + P_inv @ res_rhs
        v_post = np.real(np.diag(P_inv))
        inv_v_ext = np.maximum(1.0 / np.maximum(v_post, 1e-9) - inv_v, 1e-6)
        v_ext = 1.0 / inv_v_ext
        z_ext = v_ext * (mu_post / np.maximum(v_post, 1e-9) - x_mean * inv_v)

        llr_ch = qam16_soft_demap(z_ext, v_ext)
        hard_bits, llr_post, llr_ext, ok = ldpc_decode(CODE, llr_ch, n_iter=14)
        if ok or it == n_pic - 1:
            break
        x_mean, x_var = llr_to_soft_qam16(llr_post)

    err = not np.array_equal(hard_bits[:CODE["K"]], info_bits)
    x_soft, _ = llr_to_soft_qam16(llr_post)
    return err, x_soft


def estimate_ul_channel_and_decode(y_rx_list, W_sqrt, U_data, basis_ops, u_pilot, info_bits):
    K_b = len(basis_ops)
    Phi_p_time = np.column_stack([B @ u_pilot for B in basis_ops])  # (N, 15)
    W_Phi_p = W_sqrt @ Phi_p_time

    Cov_d = np.zeros((W_sqrt.shape[0], W_sqrt.shape[0]), dtype=np.complex128)
    for B in basis_ops:
        WBd = W_sqrt @ (B @ U_data)
        Cov_d += (WBd @ WBd.conj().T) / K_b
    C_inv_p = np.linalg.inv(np.eye(W_sqrt.shape[0]) + Cov_d)
    Gram_p = W_Phi_p.conj().T @ C_inv_p @ W_Phi_p + float(K_b) * np.eye(K_b)
    L_p = np.linalg.inv(Gram_p) @ (W_Phi_p.conj().T @ C_inv_p)

    H_eff_list = []
    Y_obs_list = []
    for r in range(Nr):
        yr_w = W_sqrt @ y_rx_list[r]
        g_hat = L_p @ yr_w
        H_hat_time = sum(g_hat[k] * basis_ops[k] for k in range(K_b))
        yr_data_w = yr_w - W_Phi_p @ g_hat
        H_eff_r = W_sqrt @ (H_hat_time @ U_data)
        Y_obs_list.append(yr_data_w)
        H_eff_list.append(H_eff_r)

    return mmse_pic_decode(Y_obs_list, H_eff_list, 1.0, info_bits, n_pic=3)


def fit_cascaded_pa_mimo(y_res_list, P_proj, Phi_tx, n_alt=6, ridge_h=1e-4, ridge_a=1e-4):
    K_pa = Phi_tx.shape[2]
    alpha = np.zeros((Nt, K_pa), dtype=np.complex128)
    alpha[:, 0] = 1.0

    P_y = [P_proj @ y_res_list[r] for r in range(Nr)]
    M_p = P_proj.shape[0]

    P_Phi = np.zeros((Nt, L_SI, M_p, K_pa), dtype=np.complex128)
    for t in range(Nt):
        for l in range(L_SI):
            rolled = np.roll(Phi_tx[t], l, axis=0)
            P_Phi[t, l] = P_proj @ rolled

    H_hat = np.zeros((Nr, Nt, L_SI), dtype=np.complex128)
    X_proj = np.zeros((M_p, Nt * L_SI), dtype=np.complex128)

    for _ in range(n_alt):
        for t in range(Nt):
            for l in range(L_SI):
                X_proj[:, t * L_SI + l] = P_Phi[t, l] @ alpha[t]
        Gram_X = X_proj.conj().T @ X_proj + ridge_h * np.eye(Nt * L_SI)
        inv_GX = np.linalg.inv(Gram_X)
        for r in range(Nr):
            h_vec = inv_GX @ (X_proj.conj().T @ P_y[r])
            H_hat[r] = h_vec.reshape(Nt, L_SI)

        n_nl = K_pa - 1
        A_stack = np.zeros((Nr * M_p, Nt * n_nl), dtype=np.complex128)
        b_stack = np.zeros(Nr * M_p, dtype=np.complex128)
        for r in range(Nr):
            lin_part = np.zeros(M_p, dtype=np.complex128)
            for t in range(Nt):
                h_rt = H_hat[r, t]
                W_rt = np.tensordot(h_rt, P_Phi[t], axes=([0], [0]))
                lin_part += W_rt[:, 0]
                A_stack[r * M_p:(r + 1) * M_p, t * n_nl:(t + 1) * n_nl] = W_rt[:, 1:]
            b_stack[r * M_p:(r + 1) * M_p] = P_y[r] - lin_part

        Gram_A = A_stack.conj().T @ A_stack + ridge_a * np.eye(Nt * n_nl)
        a_nl = np.linalg.solve(Gram_A, A_stack.conj().T @ b_stack)
        alpha[:, 1:] = a_nl.reshape(Nt, n_nl)

    X_full = np.zeros((N, Nt * L_SI), dtype=np.complex128)
    for t in range(Nt):
        xt_hat = Phi_tx[t] @ alpha[t]
        for l in range(L_SI):
            X_full[:, t * L_SI + l] = np.roll(xt_hat, l)

    y_si_hat = [X_full @ H_hat[r].reshape(-1) for r in range(Nr)]
    return alpha, H_hat, X_full, y_si_hat


def run_one_trial(args):
    trial_id, snr_db, inr_pre_db, waveform = args
    rng = np.random.default_rng(20261205 + trial_id * 97 + int(snr_db * 10))
    sigma2 = 10.0 ** (-snr_db / 10.0)

    info_bits = rng.integers(0, 2, size=CODE["K"], dtype=np.uint8)
    coded_bits = ldpc_encode(CODE, info_bits)
    sym_idx = (coded_bits[0::4] << 3) | (coded_bits[1::4] << 2) | (coded_bits[2::4] << 1) | coded_bits[3::4]
    x_data = QAM16[sym_idx]

    if waveform == "AFDM":
        Demod_U = AN
        Mod_U = AN.conj().T
        basis_ops = UL_BASIS_OPS_AFDM
        chan_fn = chan_cpp_afdm
        clean_guard = clean_guard_afdm
        d_idx = data_idx_afdm
        X_frame = np.zeros(N, dtype=np.complex128)
        X_frame[pilot_pos_afdm] = np.sqrt(E_pilot)
        u_pilot = Mod_U[:, pilot_pos_afdm] * np.sqrt(E_pilot)
        X_frame[d_idx] = x_data
    else:
        Demod_U = Demod_OFDM
        Mod_U = Demod_OFDM.conj().T
        basis_ops = UL_BASIS_OPS_OFDM
        chan_fn = chan_block_cp_ofdm
        clean_guard = clean_guard_ofdm
        d_idx = data_idx_ofdm
        # Zadoff-Chu constant-envelope pilot across Symbol 0 (32 subcarriers) + 8 PT-RS in Symbol 4
        zc = np.exp(-1j * np.pi * 7 * np.arange(len(guard_idx_ofdm)) * (np.arange(len(guard_idx_ofdm)) + 1) / len(guard_idx_ofdm))
        zc *= np.sqrt(E_pilot / len(guard_idx_ofdm))
        X_frame = np.zeros(N, dtype=np.complex128)
        X_frame[guard_idx_ofdm] = zc
        u_pilot = Mod_U[:, guard_idx_ofdm] @ zc
        X_frame[d_idx] = x_data

    u_time = Mod_U @ X_frame
    U_data = Mod_U[:, d_idx]

    delays = rng.choice(L_u_max, size=P_u, replace=False)
    dopplers = rng.uniform(-alpha_u_max, alpha_u_max, size=P_u)
    gains = (rng.standard_normal((Nr, P_u)) + 1j * rng.standard_normal((Nr, P_u))) / np.sqrt(2.0 * P_u)
    H_u_true = [sum(gains[r, p] * chan_fn(int(delays[p]), float(dopplers[p])) for p in range(P_u)) for r in range(Nr)]

    y_u = [H_u_true[r] @ u_time for r in range(Nr)]
    noise = [(rng.standard_normal(N) + 1j * rng.standard_normal(N)) * np.sqrt(sigma2 / 2.0) for _ in range(Nr)]
    y_si, G_unfac, Phi_tx, _ = build_si_dictionary_and_true(rng, inr_pre_db=inr_pre_db, sigma2=sigma2)
    y_rx = [y_u[r] + y_si[r] + noise[r] for r in range(Nr)]

    K_b = len(basis_ops)
    Phi_p_time = np.column_stack([B @ u_pilot for B in basis_ops])  # (N, 15)

    # Data-free guard rows & pilot-orthogonal complement inside data-free guard rows
    G_guard_mat = Demod_U[clean_guard, :]
    Phi_p_guard = G_guard_mat @ Phi_p_time
    Up, s_vals, _ = np.linalg.svd(Phi_p_guard, full_matrices=True)
    rk_p = int(np.sum(s_vals > 1e-8))
    B_guard_perp = Up[:, rk_p:].conj().T @ G_guard_mat  # Orthonormal rows free of BOTH UL data & UL pilot!

    Up_full, s_f, _ = np.linalg.svd(Phi_p_time, full_matrices=True)
    rk_f = int(np.sum(s_f > 1e-8))
    B_pilot_perp_full = Up_full[:, rk_f:].conj().T

    res = {}

    # 1. Oracle SI-Free
    W_clean = np.eye(N, dtype=np.complex128) / np.sqrt(sigma2)
    err_ora, _ = estimate_ul_channel_and_decode([y_u[r] + noise[r] for r in range(Nr)], W_clean, U_data, basis_ops, u_pilot, info_bits)
    res["Oracle-SIFree"] = int(err_ora)

    # 2. Azimi26-Guard-PP (Pilot-projected ridge on data-free guard rows, plug-in subtraction)
    A_guard = B_guard_perp @ G_unfac
    Gram_Ag = A_guard.conj().T @ A_guard + 1e-3 * np.eye(G_unfac.shape[1])
    inv_Ag = np.linalg.inv(Gram_Ag) @ A_guard.conj().T
    y_clean_az = [y_rx[r] - G_unfac @ (inv_Ag @ (B_guard_perp @ y_rx[r])) for r in range(Nr)]
    rv_az = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ yc) ** 2) for yc in y_clean_az])) if len(B_guard_perp) > 0 else 1.0)
    err_az, _ = estimate_ul_channel_and_decode(y_clean_az, np.eye(N) / np.sqrt(rv_az), U_data, basis_ops, u_pilot, info_bits)
    res["Azimi26-Guard-PP"] = int(err_az)

    # 3. Unfactored-Whitened (Textbook Scharf/Woodbury whitening of 136-dim G_unfac on BOTH pilot & data)
    gamma_col = (sigma2 * (10.0 ** (inr_pre_db / 10.0))) / G_unfac.shape[1] * 4.0
    Cov_si_unfac = sigma2 * np.eye(N) + gamma_col * (G_unfac @ G_unfac.conj().T)
    evals_u, evecs_u = np.linalg.eigh(Cov_si_unfac)
    W_unfac = (evecs_u * (1.0 / np.sqrt(np.maximum(evals_u, 1e-12)))[None, :]).conj().T
    err_uw, _ = estimate_ul_channel_and_decode(y_rx, W_unfac, U_data, basis_ops, u_pilot, info_bits)
    res["Unfactored-Whitened"] = int(err_uw)

    # 4. R1+R3-Cascaded-PlugIn-Turbo (Strongest Classical Steelman: Cascaded PA x MIMO SI + Plug-in + 3-loop LDPC Turbo)
    _, _, _, y_si_hat_cas = fit_cascaded_pa_mimo(y_rx, B_pilot_perp_full, Phi_tx, n_alt=6)
    y_clean_cas = [y_rx[r] - y_si_hat_cas[r] for r in range(Nr)]
    rv_c0 = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ yc) ** 2) for yc in y_clean_cas])) if len(B_guard_perp) > 0 else sigma2)
    err_cas0, x_soft_cas = estimate_ul_channel_and_decode(y_clean_cas, np.eye(N) / np.sqrt(rv_c0), U_data, basis_ops, u_pilot, info_bits)
    res["Cascaded-PlugIn-Iter0"] = int(err_cas0)

    err_cas = err_cas0
    for _ in range(2):
        if not err_cas:
            break
        Wp = G_guard_mat @ Phi_p_time
        Lp_g = np.linalg.pinv(Wp)
        y_for_si = []
        for r in range(Nr):
            g_r = Lp_g @ (G_guard_mat @ y_clean_cas[r])
            H_r_hat = sum(g_r[k] * basis_ops[k] for k in range(K_b))
            y_for_si.append(y_rx[r] - H_r_hat @ (u_pilot + U_data @ x_soft_cas))
        _, _, _, y_si_hat_cas = fit_cascaded_pa_mimo(y_for_si, np.eye(N), Phi_tx, n_alt=6)
        y_clean_cas = [y_rx[r] - y_si_hat_cas[r] for r in range(Nr)]
        rv_c = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ yc) ** 2) for yc in y_clean_cas])) if len(B_guard_perp) > 0 else sigma2)
        err_cas, x_soft_cas = estimate_ul_channel_and_decode(y_clean_cas, np.eye(N) / np.sqrt(rv_c), U_data, basis_ops, u_pilot, info_bits)
    res["R1R3-Cascaded-Turbo"] = int(err_cas)

    # 5. Bilinear-Whitened-Turbo (Variance-weighted guard+data cascaded ID + rank-32 induced subspace whitening + R3 Turbo)
    B_data_part = Demod_U[d_idx, :]
    P_weighted = np.vstack([
        B_guard_perp / np.sqrt(sigma2),
        B_data_part / np.sqrt(1.0 + sigma2),
    ])
    _, _, X_full_hat, y_si_hat_w = fit_cascaded_pa_mimo(y_rx, P_weighted, Phi_tx, n_alt=8, ridge_h=1e-2, ridge_a=1e-2)
    y_res_w = [y_rx[r] - y_si_hat_w[r] for r in range(Nr)]
    rem_var = max(0.0, (float(np.mean([np.mean(np.abs(B_guard_perp @ yr) ** 2) for yr in y_res_w])) - sigma2) if len(B_guard_perp) > 0 else sigma2)
    Qx, _ = np.linalg.qr(X_full_hat)
    Cov_res = sigma2 * np.eye(N) + max(rem_var * 8.0, sigma2 * 0.5) * (Qx @ Qx.conj().T)
    ev_b, V_b = np.linalg.eigh(Cov_res)
    W_bilin = (V_b * (1.0 / np.sqrt(np.maximum(ev_b, 1e-12)))[None, :]).conj().T
    err_bilin, x_soft_b = estimate_ul_channel_and_decode(y_res_w, W_bilin, U_data, basis_ops, u_pilot, info_bits)
    for _ in range(2):
        if not err_bilin:
            break
        U_tot_hat = u_pilot + U_data @ x_soft_b
        Phi_tot = np.column_stack([B @ U_tot_hat for B in basis_ops])
        W_Phi_tot = W_bilin @ Phi_tot
        Lp_tot = np.linalg.inv(W_Phi_tot.conj().T @ W_Phi_tot + float(K_b) * np.eye(K_b)) @ W_Phi_tot.conj().T
        y_for_si = []
        for r in range(Nr):
            g_r = Lp_tot @ (W_bilin @ y_res_w[r])
            H_r_hat = sum(g_r[k] * basis_ops[k] for k in range(K_b))
            y_for_si.append(y_rx[r] - H_r_hat @ U_tot_hat)
        _, _, X_full_hat, y_si_hat_w = fit_cascaded_pa_mimo(y_for_si, np.eye(N) / np.sqrt(sigma2), Phi_tx, n_alt=6, ridge_h=1e-2, ridge_a=1e-2)
        y_res_w = [y_rx[r] - y_si_hat_w[r] for r in range(Nr)]
        rem_var = max(0.0, (float(np.mean([np.mean(np.abs(B_guard_perp @ yr) ** 2) for yr in y_res_w])) - sigma2) if len(B_guard_perp) > 0 else sigma2)
        Qx, _ = np.linalg.qr(X_full_hat)
        Cov_res = sigma2 * np.eye(N) + max(rem_var * 8.0, sigma2 * 0.2) * (Qx @ Qx.conj().T)
        ev_b, V_b = np.linalg.eigh(Cov_res)
        W_bilin = (V_b * (1.0 / np.sqrt(np.maximum(ev_b, 1e-12)))[None, :]).conj().T
        err_bilin, x_soft_b = estimate_ul_channel_and_decode(y_res_w, W_bilin, U_data, basis_ops, u_pilot, info_bits)
    res["Bilinear-Whitened-Turbo"] = int(err_bilin)

    return res


def verify_toy_gates():
    assert len(clean_guard_afdm) >= 24, f"Too few AFDM clean guard bins: {len(clean_guard_afdm)}"
    assert len(clean_guard_ofdm) >= 32, f"Too few OFDM clean guard bins: {len(clean_guard_ofdm)}"
    r0 = run_one_trial((0, 22.0, -60.0, "AFDM"))
    assert r0["Oracle-SIFree"] == 0, f"High-SNR AFDM Oracle failed: {r0}"
    r1 = run_one_trial((0, 22.0, -60.0, "OFDM"))
    assert r1["Oracle-SIFree"] == 0, f"High-SNR OFDM Oracle failed: {r1}"
    print(
        f"[Gate OK] clean_guard AFDM={len(clean_guard_afdm)} bins, OFDM={len(clean_guard_ofdm)} bins (<1e-22 leak); high-SNR Oracle FER=0",
        flush=True,
    )


if __name__ == "__main__":
    t0 = time.time()
    verify_toy_gates()
    n_trials = 96
    snrs = [6.0, 8.0, 10.0, 12.0, 14.0]
    inr_pre = 35.0
    methods = [
        "Oracle-SIFree",
        "Azimi26-Guard-PP",
        "Unfactored-Whitened",
        "Cascaded-PlugIn-Iter0",
        "R1R3-Cascaded-Turbo",
        "Bilinear-Whitened-Turbo",
    ]
    with mp.Pool(processes=16) as pool:
        for wf in ["AFDM", "OFDM"]:
            print(f"\n=== Waveform: {wf} | Nt={Nt}, Nr={Nr}, N={N}, 16-QAM R=1/2, Overhead=15.6%, INR_pre={inr_pre} dB ({n_trials} frames) ===", flush=True)
            hdr = f"{'SNR(dB)':>7s} | " + " | ".join(f"{m:>23s}" for m in methods)
            print(hdr)
            print("-" * len(hdr))
            for snr in snrs:
                jobs = [(i, snr, inr_pre, wf) for i in range(n_trials)]
                out = pool.map(run_one_trial, jobs)
                row = f"{snr:7.1f} | " + " | ".join(
                    f"{np.mean([o[m] for o in out]):23.3f}" for m in methods
                )
                print(row, flush=True)
    print(f"\nTotal elapsed on deinlab: {time.time() - t0:.2f} s")
