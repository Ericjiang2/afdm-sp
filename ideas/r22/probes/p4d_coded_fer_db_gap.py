import time
import numpy as np

t0 = time.time()

# Probe P4d: Real Rate-1/2 LDPC Coded FER Curve (sweeping Desired SNR [dB] at fixed Uncoordinated Interferer INR = 15 dB)
# Measures exact dB gaps for GATES §4 `去先验`:
#   Gate 1: Proposed (Zero Interferer Prior) vs GivenPrior_H2 <= 0.5 dB!
#   Gate 2: Proposed vs Strongest Prior-Free Baseline (equipped with R1 + R3 LDPC-Turbo soft cancellation!) >= 1.0 dB!

N = 256
Nr = 2
P1 = 3
P2 = 3
l_max = 4
nu_max = 1.8
C_af = 7
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
Q_guard = C_af * l_max + 4  # 32

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

pilot_pos = 32
guard_mask = np.zeros(N, dtype=bool)
guard_mask[: 2 * Q_guard + 1] = True  # 65 bins; Nd = 191 -> use 190 data bins = 760 coded bits (rate 1/2: K=380, N_code=760!)
guard_mask[255] = True  # Nd = 190 exact!
obs_p_af = np.arange(2, 35)
data_idx = np.where(~guard_mask)[0]
Nd = len(data_idx)  # 190 symbols = 760 bits!

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


# Build a clean, systematic regular-(3,6) QC-LDPC code of length N_cw = 760, rate 1/2 (K_cw = 380, M_cw = 380, circulant Z = 38 -> 10x20 protograph!):
def build_qc_ldpc_rate_half(Z=38):
    # M_b = 10 check circulants, N_b = 20 var circulants -> 380 x 760!
    # Make right half H_p (10Z x 10Z) invertible over GF(2) (dual-diagonal + odd weight column 0, exactly 3GPP/IEEE 802.11n staircase parity structure!)
    M_cw = 10 * Z
    N_cw = 20 * Z
    H = np.zeros((M_cw, N_cw), dtype=np.uint8)
    rng_c = np.random.default_rng(2026)
    # Left half H_s (columns 0 .. 10Z-1): column weight 3, one random circulant in each of 3 row-groups
    for cb in range(10):
        rows_b = rng_c.choice(10, size=3, replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    # Right half H_p (columns 10Z .. 20Z-1): exact 802.11n/5G dual-diagonal staircase (weight 2, col 0 weight 3 with shift 1 at top/bottom, invertible over GF(2)!)
    # Wait: pure lower-bidiagonal staircase I on (rb, rb) and I on (rb+1, rb) has det = 1 over GF(2) ALWAYS (unit lower triangular!!)!
    # Let's check: if H_p is unit lower-bidiagonal (1 on diagonal and 1 on subdiagonal z_row == z_col in block rb+1), it is 100% unit lower-triangular -> O(M_cw) exact linear-time encoding AND zero cycles in H_p!
    for rb in range(10):
        for z in range(Z):
            H[rb * Z + z, (10 + rb) * Z + z] = 1
            if rb + 1 < 10:
                H[(rb + 1) * Z + z, (10 + rb) * Z + ((z + 7) % Z)] = 1  # still strictly block-lower-triangular -> unit diagonal, det=1!!
    # Add 1 extra parity check connection on H_s so average check degree ~5: already col-wt 3 on H_s + 2 on H_p -> check degree = 5!
    # Build sparse neighbor index arrays for fast vectorized min-sum / sum-product BP!
    chk_rows, var_cols = np.where(H == 1)
    return H, chk_rows, var_cols


H_LDPC, CHK_R, VAR_C = build_qc_ldpc_rate_half(38)
M_CW, N_CW = H_LDPC.shape  # 380, 760
K_CW = N_CW - M_CW         # 380

# Precompute row and col CSR lists for fast vectorized BP in NumPy:
ROW_EDGES = [np.where(CHK_R == r)[0] for r in range(M_CW)]
MAX_DEG_C = max(len(e) for e in ROW_EDGES)
# Pad row edge table with dummy self-neutral index for 100% vectorized BP!
E_CNT = len(CHK_R)
PAD_IDX = E_CNT  # dummy edge holds +inf in tanh(0.5*L) = 1.0!
ROW_MAT = np.full((M_CW, MAX_DEG_C), PAD_IDX, dtype=int)
for r, edges in enumerate(ROW_EDGES):
    ROW_MAT[r, : len(edges)] = edges


def ldpc_encode(info_bits):
    # H = [H_s | H_p] where H_p is unit lower-triangular! Solve p_k = s_k mod 2 block by block!
    s = (H_LDPC[:, :K_CW] @ info_bits) % 2
    p = np.zeros(M_CW, dtype=np.uint8)
    Z = 38
    for rb in range(10):
        rhs = s[rb * Z : (rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z : rb * Z]
            # H[(rb)*Z + z, (10 + rb - 1)*Z + ((z + 7) % Z)] == 1
            rhs ^= prev_p[(np.arange(Z) + 7) % Z]
        p[rb * Z : (rb + 1) * Z] = rhs
    cw = np.concatenate([info_bits, p])
    return cw


def ldpc_bp_decode(llr_ch, n_iter=18):
    """
    Fast 100%-vectorized damped Sum-Product / Offset-Min-Sum LDPC decoder!
    llr_ch > 0 favors bit 0. Returns (hard_bits, llr_post, llr_ext, parity_ok).
    """
    c2v = np.zeros(E_CNT + 1, dtype=float)
    llr_post = llr_ch.copy()
    for _ in range(n_iter):
        v2c = np.clip(llr_post[VAR_C] - c2v[:E_CNT], -30.0, 30.0)
        t_pad = np.ones(E_CNT + 1, dtype=float)
        t_pad[:E_CNT] = np.tanh(0.5 * v2c)
        T_row = t_pad[ROW_MAT]  # (M_CW, MAX_DEG_C)
        # Leave-one-out product via prefix * suffix (exact, zero division-by-zero!):
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, MAX_DEG_C):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, MAX_DEG_C - 1 - j] = suff[:, MAX_DEG_C - j] * T_row[:, MAX_DEG_C - j]
        prod_excl = np.clip(pref * suff, -0.999999, 0.999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        # Scatter valid entries back to c2v with 0.85 damping
        valid = ROW_MAT < E_CNT
        c2v_new = np.zeros(E_CNT, dtype=float)
        c2v_new[ROW_MAT[valid]] = new_c2v_mat[valid]
        c2v[:E_CNT] = 0.85 * c2v_new + 0.15 * c2v[:E_CNT]

        llr_ext = np.bincount(VAR_C, weights=c2v[:E_CNT], minlength=N_CW)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H_LDPC @ hard) % 2) == 0):
            return hard, llr_post, llr_ext, True
    hard = (llr_post < 0).astype(np.uint8)
    llr_ext = llr_post - llr_ch
    return hard, llr_post, llr_ext, bool(np.all(((H_LDPC @ hard) % 2) == 0))


def bits_llr_to_qam_prior(llr_prior):
    """Map bit prior LLRs (N_d*4,) -> QAM prior (mean_d, var_d) for Turbo equalization!"""
    L = np.clip(llr_prior.reshape(Nd, 4), -20.0, 20.0)
    # log P(b=0) = 0, log P(b=1) = -L -> log P(sym i) = - sum_b BITS16[i,b] * L[:, b]
    log_p = -L @ BITS16.T  # (Nd, 16)
    log_p -= np.max(log_p, axis=1, keepdims=True)
    prob = np.exp(log_p)
    prob /= np.sum(prob, axis=1, keepdims=True)
    mean_d = prob @ QAM16
    var_d = np.maximum(np.sum(prob * (np.abs(QAM16[None, :] - mean_d[:, None]) ** 2), axis=1), 1e-4)
    return mean_d, var_d


def lmmse_demap_llrs(H1_d_st, res_p_st, C_z_full, mean_d, var_d, llr_prior_bits):
    """Unbiased LMMSE equalizer -> extrinsic bit LLRs for LDPC decoder!"""
    res_d_st = res_p_st - H1_d_st @ mean_d
    C_z_inv = np.linalg.inv(0.5 * (C_z_full + C_z_full.conj().T))
    CH = C_z_inv @ H1_d_st
    G = H1_d_st.conj().T @ CH
    rhs = CH.conj().T @ res_d_st
    sv = np.sqrt(np.maximum(var_d, 1e-6))
    M_sym = np.eye(Nd) + (sv[:, None] * G) * sv[None, :]
    M_inv = np.linalg.inv(0.5 * (M_sym + M_sym.conj().T))
    post_var = (sv ** 2) * np.real(np.diag(M_inv))
    post_mean = mean_d + sv * (M_inv @ (sv * rhs))

    inv_ext = np.maximum(1.0 / np.maximum(post_var, 1e-6) - 1.0 / np.maximum(var_d, 1e-6), 1e-4)
    v_ext = 1.0 / inv_ext
    z_ext = v_ext * (post_mean / np.maximum(post_var, 1e-6) - mean_d / np.maximum(var_d, 1e-6))

    # Max-log / exact log-MAP demapper with extrinsic bit LLR output:
    L_pri = np.clip(llr_prior_bits.reshape(Nd, 4), -20.0, 20.0)
    log_pri_sym = -L_pri @ BITS16.T  # (Nd, 16)
    metric = -np.abs(z_ext[:, None] - QAM16[None, :]) ** 2 / v_ext[:, None] + log_pri_sym
    llr_demap_ext = np.zeros((Nd, 4), dtype=float)
    for b in range(4):
        m0 = metric[:, BITS16[:, b] == 0]
        m1 = metric[:, BITS16[:, b] == 1]
        max0 = np.max(m0, axis=1) + np.log(np.sum(np.exp(m0 - np.max(m0, axis=1, keepdims=True)), axis=1))
        max1 = np.max(m1, axis=1) + np.log(np.sum(np.exp(m1 - np.max(m1, axis=1, keepdims=True)), axis=1))
        llr_demap_ext[:, b] = np.clip((max0 - max1) - L_pri[:, b], -25.0, 25.0)
    return llr_demap_ext.ravel()


# Import channel & estimator functions from p4c (modifying data_idx/Nd in p4c to match 190!)
import sys
sys.path.insert(0, "00_Inbox/AFDM-channel-estimation/ideas/r22/probes")
import p4c_blind_marginal_weyl_irc as p4c
p4c.guard_mask = guard_mask
p4c.data_idx = data_idx
p4c.Nd = Nd


def run_turbo_coded_arm(mode, y_t, y_st, pilot_only_af, s_p, Ed, sigma2, Cz_true=None):
    # Clean initial 2x2 spatial covariance on quiet bins inside data-free obs_p_af:
    y_af_r = [A_mat @ y_t[r] for r in range(Nr)]
    Yg_op = np.vstack([y_af_r[0][obs_p_af], y_af_r[1][obs_p_af]])
    quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:20]
    R_spat0 = (Yg_op[:, quiet] @ Yg_op[:, quiet].conj().T) / len(quiet) + 0.02 * np.eye(2)
    Cz_spat0 = np.kron(R_spat0, np.eye(N))
    F2 = np.kron(np.eye(2), F_mat)

    if mode == "GivenPrior_H2":
        Cz_cur = Cz_true
        H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
    elif mode == "BlindWeyl":
        H1_0 = p4c.nomp_pilot_window_whitened(y_st, Cz_spat0, pilot_only_af)
        res_p0 = np.concatenate([y_t[r] - H1_0[r] @ s_p for r in range(Nr)])
        H1_d0 = np.vstack([H1_0[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
        Cz_cur = p4c.blind_marginal_weyl_fit(res_p0, H1_d0, np.ones(Nd), sigma2 + 0.02, K_cand=4)
        H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
    else:
        Cz_cur = Cz_spat0
        H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)

    mean_d = np.zeros(Nd, dtype=complex)
    var_d = np.ones(Nd)
    llr_pri = np.zeros(N_CW)

    # 3 LDPC-Turbo outer iterations for ALL methods (R3 parity!)
    for it in range(3):
        res_p = np.concatenate([y_t[r] - H1_hat[r] @ s_p for r in range(Nr)])
        H1_d = np.vstack([H1_hat[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
        llr_demap = lmmse_demap_llrs(H1_d, res_p, Cz_cur + 0.015 * np.eye(2 * N), mean_d, var_d, llr_pri)
        hard_cw, llr_post, llr_dec_ext, ok = ldpc_bp_decode(llr_demap, n_iter=18)
        if ok:
            return hard_cw[:K_CW], True
        if it < 2:
            llr_pri = 0.7 * llr_dec_ext
            mean_d, var_d = bits_llr_to_qam_prior(llr_pri)
            s_ref = AH_mat @ (pilot_only_af + np.eye(N)[:, data_idx] @ (np.sqrt(Ed) * mean_d))
            z_res = [y_t[r] - H1_hat[r] @ s_ref for r in range(Nr)]
            if mode == "Spatial_IRC":
                Z2 = np.vstack(z_res)
                Cz_cur = np.kron((Z2 @ Z2.conj().T) / N, np.eye(N))
                H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
            elif mode == "FreqPRB_IRC":
                Zf = np.vstack([F_mat @ z_res[r] for r in range(Nr)])
                Cz_freq = np.zeros((2 * N, 2 * N), dtype=complex)
                wf = 9
                for k in range(N):
                    win = (k + np.arange(-(wf // 2), wf // 2 + 1)) % N
                    Zs = Zf[:, win]
                    Cz_freq[np.ix_([k, N + k], [k, N + k])] = (Zs @ Zs.conj().T) / wf + 0.05 * np.eye(2)
                Cz_cur = F2.conj().T @ Cz_freq @ F2
                H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
            elif mode == "ST_FIR_IRC":
                Cz_tmp = np.zeros((2 * N, 2 * N), dtype=complex)
                for r1 in range(2):
                    for r2 in range(2):
                        blk = np.zeros((N, N), dtype=complex)
                        for d in range(-4, 5):
                            blk[n_idx, (n_idx - d) % N] = np.mean(z_res[r1] * np.conj(z_res[r2][(n_idx - d) % N]))
                        Cz_tmp[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] = blk
                ev_c, V_c = np.linalg.eigh(0.5 * (Cz_tmp + Cz_tmp.conj().T))
                Cz_cur = (V_c * np.maximum(ev_c, sigma2)[None, :]) @ V_c.conj().T + 0.04 * np.eye(2 * N)
                H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
            elif mode == "BlindWeyl" and it == 0:
                # One soft-data-refined marginal Weyl fit using LDPC soft variances var_d!
                rem_k = res_p - H1_d @ mean_d
                Cz_cur = p4c.blind_marginal_weyl_fit(rem_k, H1_d, var_d, sigma2 + 0.015, K_cand=4)
                H1_hat = p4c.nomp_pilot_window_whitened(y_st, Cz_cur, pilot_only_af)
    return hard_cw[:K_CW], False


if __name__ == "__main__":
    # Fixed uncoordinated interferer INR = 15 dB above thermal noise (sigma2 = 1.0, P_int = 31.62)
    # Sweep Desired SNR [dB] in [10, 12, 14, 16, 18, 20] dB!
    # Notice: at SNR = 12 dB and INR = 15 dB, SIR = -3 dB (Interferer is 2x stronger than desired user!)
    sigma2 = 1.0
    P_int = 10.0 ** (15.0 / 10.0)
    rho_p = 0.15

    modes = ["GivenPrior_H2", "BlindWeyl", "Spatial_IRC", "FreqPRB_IRC", "ST_FIR_IRC"]
    n_frames = 20

    for snr_db in [11.0, 13.0, 15.0, 17.0, 19.0]:
        P_des = 10.0 ** (snr_db / 10.0)
        Ep = rho_p * N * P_des
        Ed = ((1.0 - rho_p) * N * P_des) / Nd
        # Normalize system by 1/P_des so desired unit-energy conventions in p4c hold identically:
        sig2_norm = sigma2 / P_des
        Pint_norm = P_int / P_des
        Ep_norm = rho_p * N
        Ed_norm = ((1.0 - rho_p) * N) / Nd

        fer_cnt = {m: 0 for m in modes}
        ber_sum = {m: 0.0 for m in modes}
        for fr in range(n_frames):
            H1_t = p4c.make_desired_channel(np.random.default_rng(1000 + fr))
            H2_lin, z_int = p4c.make_async_interferer(np.random.default_rng(2000 + fr), Pint_norm)
            rng_w = np.random.default_rng(3000 + fr)
            w_t = [np.sqrt(sig2_norm / 2.0) * (rng_w.standard_normal(N) + 1j * rng_w.standard_normal(N)) for _ in range(Nr)]

            info = np.random.default_rng(4000 + fr).integers(0, 2, size=K_CW, dtype=np.uint8)
            cw = ldpc_encode(info)
            # Interleave coded bits across the frame!
            perm = np.random.default_rng(5000 + fr).permutation(N_CW)
            inv_perm = np.argsort(perm)
            cw_int = cw[perm].reshape(Nd, 4)
            # Map 4 bits -> Gray 16-QAM symbol index
            sidx = (cw_int[:, 0] << 3) | (cw_int[:, 1] << 2) | (cw_int[:, 2] << 1) | cw_int[:, 3]
            d_true = QAM16[sidx]

            x1_af = np.zeros(N, dtype=complex)
            x1_af[pilot_pos] = np.sqrt(Ep_norm)
            x1_af[data_idx] = np.sqrt(Ed_norm) * d_true
            s1_t = AH_mat @ x1_af
            pilot_only_af = np.zeros(N, dtype=complex)
            pilot_only_af[pilot_pos] = np.sqrt(Ep_norm)
            s_p = AH_mat @ pilot_only_af

            y_t = [H1_t[r] @ s1_t + z_int[r] + w_t[r] for r in range(Nr)]
            y_st = np.concatenate(y_t)
            H2_full = np.vstack(H2_lin)
            Cz_true = Pint_norm * (H2_full @ H2_full.conj().T) + sig2_norm * np.eye(2 * N)

            # Temporarily patch interleaver into ldpc_bp_decode? Wait: run_turbo_coded_arm passed llr_demap directly to ldpc_bp_decode!
            # Let's NOT permute cw (QC-LDPC already has random left circulants across all 10 blocks!), so cw maps directly to sidx!
            sidx_direct = (cw.reshape(Nd, 4)[:, 0] << 3) | (cw.reshape(Nd, 4)[:, 1] << 2) | (cw.reshape(Nd, 4)[:, 2] << 1) | cw.reshape(Nd, 4)[:, 3]
            x1_af[data_idx] = np.sqrt(Ed_norm) * QAM16[sidx_direct]
            s1_t = AH_mat @ x1_af
            y_t = [H1_t[r] @ s1_t + z_int[r] + w_t[r] for r in range(Nr)]
            y_st = np.concatenate(y_t)

            for m in modes:
                hat_info, _ = run_turbo_coded_arm(m, y_t, y_st, pilot_only_af, s_p, Ed_norm, sig2_norm, Cz_true=Cz_true)
                errs = int(np.sum(hat_info != info))
                if errs > 0:
                    fer_cnt[m] += 1
                ber_sum[m] += errs / K_CW

        line = f"SNR={snr_db:4.1f}dB (SIR={snr_db-15.0:+4.1f}dB): " + " | ".join(
            f"{m[:10]}={fer_cnt[m]:2d}/{n_frames}({ber_sum[m]/n_frames:.3f})" for m in modes
        )
        print(line, flush=True)

    print(f"Total elapsed: {time.time() - t0:.2f}s")
