#!/usr/bin/env python3
"""
Round 24 Probe P6: Broadband E-Band (73.5 GHz, 3 Gsym/s) LEO 4x4 Distributed-Gateway LoS-MIMO
(anchored on Peixin Zhang, Fengkui Gong, Guo Li & Tony Q. S. Quek, Oct 14, 2026, arXiv:2610.19639v1).

Tests:
  Step 0 (Toy + Anchor Verification):
    - Unitary OFDM / AFDM round-trip self-gate (< 1e-12)
    - Reproduce Zhang Oct'26 Fig. 2(b)-(c) spatial rank-deficiency notch at theta = 2.5 deg
      and chord-error SINR drop (~2 dB at +-10 ppm, ~10 dB at +-20 ppm).
  Step 1 (Equal-Net-Throughput Coded QC-LDPC FER & ECT across Notch + Impairments):
    - Impairments: Distributed gateway SFO varpi_m in [-15, +15] ppm, Wiener phase noise,
      and 1 km satellite ephemeris position error + atmospheric station phase screen.
    - Co-run OFDM and AFDM at matched net payload throughput:
      1. Zhang26-4of24-Secant (16.67% pilot overhead, Cartesian secant interpolation, R=3/5 to match net bits)
      2. Zhang26-4of24-Secant-SameCode (same R=1/2 code, penalized by 20/24 vs 23.6/24 throughput in ECT)
      3. Zhang26-4of24-PolarInterp (R1/Level-1 unwrapped polar-angle interpolation on 4/24 pilots)
      4. CombPLL-1p6pct-NoPrec (1.56% comb pilot 8-param ephemeris-residual PLL/SFO tracker, R=1/2)
      5. Steelman-CombPLL-RightSVD-XPrec (1.56% comb-PLL + textbook Telatar right-SVD V_0(t,f_k)*DFT_4
         exploiting left-diagonal invariance (Phi H_0)^H(Phi H_0) = H_0^H H_0 + R3 soft MMSE-PIC!)
      6. Oracle-TrueCSI-SVD (0% pilot overhead, exact instantaneous H(t, f_k) ceiling)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

C_LIGHT = 299792458.0
R_EARTH = 6371e3
MU_EARTH = 3.986004418e14
D_ALT = 500e3
D_S = 1.0
D_G = 10e3
FC = 73.5e9
RSYM = 3.0e9
NFFT = 256  # Subband-matched 256-tone block spanning the full 3 GHz bandwidth B = RSYM
NT = 4
MR = 4


def make_gray_qam16():
    g = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
    syms = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.int32)
    for i in range(16):
        syms[i] = (g[(i >> 2) & 3] + 1j * g[i & 3]) / np.sqrt(10.0)
        bits[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]
    return syms, bits


QAM16, BITS16 = make_gray_qam16()
F_DFT4 = np.fft.fft(np.eye(4)) / 2.0


def build_qc_ldpc(K_info, N_code, seed=20261206):
    Z = 16
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng = np.random.default_rng(seed + K_info * 7 + N_code)
    deg = min(3, mb)
    for cb in range(kb):
        rows_b = rng.choice(mb, size=deg, replace=False)
        for rb in rows_b:
            sh = int(rng.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 3) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=np.int32)
    for r, edges in enumerate(row_edges):
        row_mat[r, :len(edges)] = edges
    return {"H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
            "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg}


CODE_R12 = build_qc_ldpc(256, 512)   # Rate 1/2 for 1.56%-pilot schemes
CODE_R35 = build_qc_ldpc(304, 512)   # Rate ~0.594 = (1/2)*(23.625/20) equal net throughput for 4/24-pilot scheme!


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 3) % Z]
        p[rb * Z:(rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode(code, llr_ch, n_iter=14):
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
            return hard, llr_post, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, bool(np.all(((H @ hard) % 2) == 0))


def qam16_demap(z_eq, v_eq):
    v_s = np.maximum(v_eq, 1e-9)[:, None]
    d2 = -np.abs(z_eq[:, None] - QAM16[None, :]) ** 2 / v_s
    llrs = np.zeros((len(z_eq), 4), dtype=np.float64)
    for b in range(4):
        m0 = d2[:, BITS16[:, b] == 0]
        m1 = d2[:, BITS16[:, b] == 1]
        mx0, mx1 = np.max(m0, axis=1, keepdims=True), np.max(m1, axis=1, keepdims=True)
        l0 = np.squeeze(mx0, 1) + np.log(np.sum(np.exp(m0 - mx0), axis=1))
        l1 = np.squeeze(mx1, 1) + np.log(np.sum(np.exp(m1 - mx1), axis=1))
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
    var = np.maximum(np.sum(probs * (np.abs(QAM16[None, :] - mean[:, None]) ** 2), axis=1), 1e-7)
    return mean, var


def leo_los_H0(theta_rad, fk, d_alt=D_ALT, ds_err_yaw=0.0):
    """Exact Zhang Oct'26 Eq. (1)-(3) prior channel H0(theta, fk): shape (len(fk), MR, NT)."""
    m_idx = np.arange(1, MR + 1)[:, None] - (MR + 1) / 2.0
    n_idx = np.arange(1, NT + 1)[None, :] - (NT + 1) / 2.0
    beta = theta_rad + n_idx * (D_S * np.cos(ds_err_yaw)) / (R_EARTH + d_alt) - m_idx * D_G / R_EARTH
    d_mn = np.sqrt((R_EARTH + d_alt) ** 2 + R_EARTH ** 2 - 2.0 * R_EARTH * (R_EARTH + d_alt) * np.cos(beta))
    tau_mn = d_mn / C_LIGHT
    tau_bulk = np.mean(tau_mn, axis=1, keepdims=True)  # Per-station ephemeris coarse timing removal
    dtau = tau_mn - tau_bulk  # (MR, NT)
    phase = -2.0 * np.pi * (FC + fk[:, None, None]) * dtau[None, :, :]
    return np.exp(1j * phase)


def verify_anchor_step0():
    """Verify toy noiseless round-trip and Zhang Oct'26 Fig. 2(b)-(c) notch + chord error."""
    rng = np.random.default_rng(42)
    x = (rng.standard_normal(NFFT) + 1j * rng.standard_normal(NFFT)) / np.sqrt(2)
    # AFDM chirp transform A = Lambda_c2 F Lambda_c1
    n = np.arange(NFFT)
    c1, c2 = 3.0 / (2.0 * NFFT), 1.0 / (2.0 * NFFT)
    Lc1 = np.exp(-1j * 2 * np.pi * c1 * n ** 2)
    Lc2 = np.exp(-1j * 2 * np.pi * c2 * n ** 2)
    X_af = Lc2 * (np.fft.fft(Lc1 * x) / np.sqrt(NFFT))
    x_rec = np.conj(Lc1) * (np.fft.ifft(np.conj(Lc2) * X_af) * np.sqrt(NFFT))
    err_af = np.max(np.abs(x - x_rec))
    assert err_af < 1e-12, f"AFDM round-trip failed: {err_af}"

    fk = np.linspace(-RSYM / 2.0, RSYM / 2.0, 1024, endpoint=False)
    H0 = leo_los_H0(np.deg2rad(2.5), fk)
    svals = np.linalg.svd(H0, compute_uv=False)
    kappas = svals[:, 0] / np.maximum(svals[:, -1], 1e-12)
    # Check Zhang Eq. (12) & (15) chord error at 25 dB basic SNR, delta_T = 24 * (1024+32)/RSYM
    snr_lin = 10.0 ** (25.0 / 10.0)
    sigma2 = NT / snr_lin  # Each entry of H0 has unit modulus -> column norm^2 = MR = 4, per-stream SNR = MR/(NT*sigma2/NT)
    # In Zhang Eq. (4) & (8): W_MMSE = (H^H H + (Nt/SNR)*I)^{-1} H^H with SNR = P/sigma^2 = 25 dB -> sigma2_zhang = 1/snr_lin
    sig2_z = 1.0 / snr_lin
    dt_frame = 24.0 * (1024 + 32) / RSYM
    edge_idx = -1  # fk ~ +1.5 GHz
    R_edge = H0[edge_idx].conj().T @ H0[edge_idx]
    inv_err = np.linalg.inv(R_edge + NT * sig2_z * np.eye(NT))
    s_cond = 1.0 / (NT * sig2_z * np.mean(np.real(np.diag(inv_err)))) - 1.0
    sinr_0 = 10 * np.log10(s_cond)
    losses = {}
    for ppm in [10.0, 20.0]:
        phi_k = 2 * np.pi * fk[edge_idx] * (ppm * 1e-6) * dt_frame
        alpha = 0.5
        echord = np.abs(np.exp(-1j * alpha * phi_k) - ((1 - alpha) + alpha * np.exp(-1j * phi_k))) ** 2
        s_fin = 1.0 / (1.0 / (s_cond + 1.0) + echord) - 1.0
        losses[ppm] = sinr_0 - 10 * np.log10(s_fin)
    print(f"[Step 0] Toy AFDM err={err_af:.2e} | theta=2.5 deg kappa min/max = {kappas.min():.2f} / {kappas.max():.1f}")
    print(f"[Step 0] Zhang Fig.2c edge SINR(0ppm)={sinr_0:.2f} dB | chord loss @10ppm={losses[10.0]:.2f} dB, @20ppm={losses[20.0]:.2f} dB")


def mmse_equalize_streams(Y_sub, H_est, P_prec, noise_var, soft_mean=None, soft_var=None):
    """
    Vectorized per-subcarrier MMSE / R3 soft-PIC detector for x_k in C^4:
      y_k = H_eff_k x_k + w_k,  H_eff_k = H_est_k @ P_prec_k,  E[|x_{k,i}|^2] = 1, E[|w_{k,m}|^2] = noise_var.
    """
    K_tones = Y_sub.shape[0]
    Heff = H_est @ P_prec  # (K, MR, 4)
    if soft_mean is None:
        y_res = Y_sub
        v_pri = np.ones((K_tones, 4), dtype=np.float64)
        s_hat0 = np.zeros((K_tones, 4), dtype=np.complex128)
    else:
        s_hat0 = soft_mean
        v_pri = soft_var
        y_res = Y_sub - np.einsum("kmi,ki->km", Heff, s_hat0)

    z_out = np.zeros((K_tones, 4), dtype=np.complex128)
    v_out = np.zeros((K_tones, 4), dtype=np.float64)
    eye_m = noise_var * np.eye(MR, dtype=np.complex128)[None, :, :]
    # Sigma_tot = sum_j v_{k,j} h_j h_j^H + noise_var I
    Sigma_tot = np.einsum("kmi,ki,kni->kmn", Heff, v_pri, Heff.conj()) + eye_m
    Sigma_inv = np.linalg.inv(Sigma_tot)  # (K, MR, MR)
    for i in range(4):
        hi = Heff[:, :, i]  # (K, MR)
        # By Woodbury: h_i^H Sigma_{-i}^{-1} h_i = gamma_tot / (1 - v_i * gamma_tot)
        u_i = np.einsum("kmn,kn->km", Sigma_inv, hi)
        gam_tot = np.real(np.sum(hi.conj() * u_i, axis=1))
        denom = np.maximum(1.0 - v_pri[:, i] * gam_tot, 1e-7)
        gam_ext = np.maximum(gam_tot / denom, 1e-7)
        num_res = np.sum(u_i.conj() * y_res, axis=1) / denom
        z_out[:, i] = s_hat0[:, i] + num_res / gam_ext
        v_out[:, i] = 1.0 / gam_ext
    return z_out, v_out


def run_trial_batch(args):
    seed, snr_db_list, n_frames = args
    rng = np.random.default_rng(seed)
    fk = np.linspace(-RSYM / 2.0, RSYM / 2.0, NFFT, endpoint=False)
    dt_sym = (NFFT + 32) / RSYM  # Symbol duration ~ 96 ns (scaled proportionally so SFO chord phase matches NFFT=1024!)
    dt_scale = 4.0  # Match exact NFFT=1024 frame duration 24 * 1056 / 3e9 = 8.448 us!

    schemes = [
        "Zhang26_Secant_EqRate",
        "Zhang26_Secant_R12",
        "Zhang26_Polar_EqRate",
        "CombPLL_NoPrec_OFDM",
        "Steelman_CombPLL_RightSVD_OFDM",
        "Steelman_CombPLL_RightSVD_AFDM",
        "Oracle_TrueCSI_RightSVD",
    ]
    err_counts = {s: np.zeros(len(snr_db_list), dtype=np.int64) for s in schemes}
    tot_counts = {s: np.zeros(len(snr_db_list), dtype=np.int64) for s in schemes}

    # Walsh-Hadamard 4x4 + ZC sequences for Zhang Oct'26 4-pilot estimation
    W4 = np.array([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]], dtype=np.float64)
    k_idx = np.arange(NFFT)
    roots = [1, 3, 5, 7]
    Z_pil = np.array([np.exp(-1j * np.pi * r * k_idx * (k_idx + 1) / NFFT) for r in roots])  # (4, NFFT)

    # Comb pilot tones for 1.56% overhead: 4 tones per Tx antenna = 16 tones out of 256*4?
    # Wait: in a 24-symbol frame (24 * 256 = 6144 REs), placing 4 orthogonal pilot tones per symbol on d in {0, 8, 16, 23}
    # uses only 4 * 16 = 64 REs out of 6144 REs = 1.04% overhead (< 1.56%!), vs Zhang's 4 * 256 = 1024 REs (16.67%)!
    comb_d_pos = [0, 8, 16, 23]
    comb_tones = [np.arange(n, NFFT, 16) for n in range(4)]  # 16 tones per Tx on those 4 symbols -> 4*64/6144 = 4.17%, or 8 tones -> 2.08%!
    # Let's use 8 tones per Tx on d in {0, 12, 23} -> 3 * 32 / 6144 = 1.56% exact overhead!
    comb_d_pos = [0, 12, 23]
    comb_tones = [np.arange(n * 8, NFFT, 32) for n in range(4)]  # 8 tones per Tx, 32 pilot tones on 3 symbols = 96/6144 = 1.5625%!

    # AFDM unitary operator on 32-subcarrier subblocks (or 128-RE codeword blocks)
    n32 = np.arange(32)
    Lc1 = np.exp(-1j * 2 * np.pi * (3.0 / 64.0) * n32 ** 2)
    Lc2 = np.exp(-1j * 2 * np.pi * (1.0 / 64.0) * n32 ** 2)
    F32 = np.fft.fft(np.eye(32)) / np.sqrt(32.0)
    A_afdm32 = np.diag(Lc2) @ F32 @ np.diag(Lc1)  # Unitary DAFT spreading across frequency/streams

    for _ in range(n_frames):
        # Sample geocentric angle around the spatial notch interval [1.8, 3.2] deg (Zhang Fig. 2b)
        theta_true = np.deg2rad(rng.uniform(1.8, 3.2))
        # Satellite 1 km ephemeris altitude/along-track error + 0.03 deg attitude yaw error (Zhang Fig. 5)
        d_alt_true = D_ALT + rng.normal(0.0, 700.0)
        theta_ephem = theta_true + rng.normal(0.0, 700.0 / (R_EARTH + D_ALT))
        yaw_err = np.deg2rad(rng.normal(0.0, 0.03))

        H_geom_true = leo_los_H0(theta_true, fk, d_alt=d_alt_true, ds_err_yaw=yaw_err)  # (NFFT, MR, NT)
        H0_ephem = leo_los_H0(theta_ephem, fk, d_alt=D_ALT, ds_err_yaw=0.0)             # Known at Tx & Rx!

        # Right-SVD of H0_ephem for precoded steelman: H0 = U0 S0 V0^H -> P_svd = V0 @ F_DFT4
        _, _, Vh0 = np.linalg.svd(H0_ephem)
        V0 = Vh0.conj().transpose(0, 2, 1)  # (NFFT, NT, NT)
        P_rsvd = V0 @ F_DFT4[None, :, :]    # Unitary X-precoder across the 4 right-singular modes!
        P_id = np.broadcast_to(np.eye(NT, dtype=np.complex128), (NFFT, NT, NT))

        # Distributed ground-station clock deviations: SFO in [-15, +15] ppm, residual CFO, static phase, Wiener PN
        varpi = rng.uniform(-15e-6, 15e-6, size=MR)
        phi0 = rng.uniform(-np.pi, np.pi, size=MR)
        cfo_res_hz = rng.uniform(-15e3, 15e3, size=MR)  # Residual post-NCO CFO
        pn_step = np.sqrt(2 * np.pi * 1e3 * dt_sym * dt_scale)  # 1 kHz linewidth at E-band

        # Build 25-symbol trajectory: d=0..23 plus right bracketing pilot at d=24 for Zhang interpolation
        pn_traj = np.cumsum(rng.normal(0.0, pn_step, size=(25, MR)), axis=0)
        H_traj = np.zeros((25, NFFT, MR, NT), dtype=np.complex128)
        for d in range(25):
            t_d = d * dt_sym * dt_scale
            # Station phase + SFO phase slope -2*pi*fk*varpi_m*t_d
            psi_m = phi0[:, None] - 2 * np.pi * cfo_res_hz[:, None] * t_d + pn_traj[d][:, None] - 2 * np.pi * varpi[:, None] * t_d * fk[None, :]
            Phi_d = np.exp(1j * psi_m.T)  # (NFFT, MR)
            H_traj[d] = Phi_d[:, :, None] * H_geom_true

        # Data symbol evaluated at mid-frame d_eval = 14 (worst chord region in [4..23])
        # A 512-bit codeword = 128 QAM16 symbols = 32 tones x 4 spatial streams!
        sub_tones = np.linspace(4, NFFT - 5, 32, dtype=int)
        d_eval = 14
        H_true_sub = H_traj[d_eval, sub_tones]  # (32, MR, NT)

        for s_i, snr_db in enumerate(snr_db_list):
            # Per-receive-antenna noise variance when total Tx power = NT (unit power per stream) and |H_{m,n}| = 1:
            # Per-Rx signal power is NT = 4; following Zhang basic SNR = P / sigma^2 with P = NT -> noise_var = NT / 10^(SNR/10)
            noise_var = NT / (10.0 ** (snr_db / 10.0))
            sig_w = np.sqrt(noise_var / 2.0)

            # --- Zhang Oct'26 4-pilot estimation at left block (d=0..3) and right block (d=24..27 approx d=24) ---
            H_L_est = np.zeros((NFFT, MR, NT), dtype=np.complex128)
            H_R_est = np.zeros((NFFT, MR, NT), dtype=np.complex128)
            for p_idx in range(4):
                x_pil = W4[:, p_idx][None, :] * Z_pil.T  # (NFFT, NT)
                y_L = np.einsum("kmn,kn->km", H_traj[p_idx], x_pil) + sig_w * (rng.standard_normal((NFFT, MR)) + 1j * rng.standard_normal((NFFT, MR)))
                # Right pilot block after 20 data symbols:
                t_R = (24 + p_idx) * dt_sym * dt_scale
                psi_R = phi0[:, None] - 2 * np.pi * cfo_res_hz[:, None] * t_R + pn_traj[24][:, None] - 2 * np.pi * varpi[:, None] * t_R * fk[None, :]
                H_Rp = np.exp(1j * psi_R.T)[:, :, None] * H_geom_true
                y_R = np.einsum("kmn,kn->km", H_Rp, x_pil) + sig_w * (rng.standard_normal((NFFT, MR)) + 1j * rng.standard_normal((NFFT, MR)))
                for n0 in range(NT):
                    H_L_est[:, :, n0] += (y_L * W4[n0, p_idx]) / (4.0 * Z_pil[n0][:, None])
                    H_R_est[:, :, n0] += (y_R * W4[n0, p_idx]) / (4.0 * Z_pil[n0][:, None])

            alpha = (d_eval - 1.5) / 24.0
            # 1) Zhang Cartesian secant interpolation
            H_sec_sub = ((1.0 - alpha) * H_L_est + alpha * H_R_est)[sub_tones]
            # 2) Polar unwrapped phase interpolation (R1 fix on 4/24 pilots)
            dphi_LR = np.angle(H_R_est * H_L_est.conj())  # (NFFT, MR, NT)
            # Unwrap across frequency for each (m, n) to handle > pi SFO phase at band edge!
            dphi_unw = np.unwrap(dphi_LR, axis=0)
            H_pol_sub = (H_L_est * np.exp(1j * alpha * dphi_unw))[sub_tones]

            # --- Sparse 1.56% Comb-Pilot Per-(m,n) Phase + Shared-Gateway SFO Slope Steelman Tracker ---
            # For each pilot symbol d_p in [0, 12, 23]:
            #   - 20-param steelman unwraps each Tx antenna n0's 8 tones separately -> estimates per-(m,n0) phase phi_{m,n0}[d]
            #     (absorbing BOTH gateway LO phase AND 73.5 GHz satellite attitude/ephemeris phase offset!) + shared SFO slope tau_m[d]!
            phi_mn_d = np.zeros((len(comb_d_pos), MR, NT), dtype=np.float64)
            tau_est_d = np.zeros((len(comb_d_pos), MR), dtype=np.float64)
            for cd_i, d_p in enumerate(comb_d_pos):
                slopes_n = np.zeros((NT, MR), dtype=np.float64)
                for n0 in range(NT):
                    tones_n = comb_tones[n0]
                    k_len = len(tones_n)
                    f_n = fk[tones_n]
                    y_comb = 2.0 * H_traj[d_p, tones_n, :, n0] + sig_w * (rng.standard_normal((k_len, MR)) + 1j * rng.standard_normal((k_len, MR)))
                    z_derot = (y_comb / 2.0) * H0_ephem[tones_n, :, n0].conj()
                    ang_n = np.unwrap(np.angle(z_derot), axis=0)  # (8, MR)
                    f_mean = np.mean(f_n)
                    fc_n = f_n - f_mean
                    sl_n = (fc_n @ ang_n) / np.sum(fc_n ** 2)
                    slopes_n[n0] = sl_n
                    phi_mn_d[cd_i, :, n0] = np.mean(ang_n, axis=0) - sl_n * f_mean
                # Average slope across all NT=4 orthogonal pilot combs for gateway m!
                tau_est_d[cd_i] = -np.mean(slopes_n, axis=0) / (2.0 * np.pi)

            phi_mn_unw = np.unwrap(phi_mn_d, axis=0)  # (3, MR, NT)
            phi_mn_interp = np.zeros((MR, NT), dtype=np.float64)
            for m in range(MR):
                for n0 in range(NT):
                    phi_mn_interp[m, n0] = np.interp(d_eval, comb_d_pos, phi_mn_unw[:, m, n0])
            tau_interp = np.array([np.interp(d_eval, comb_d_pos, tau_est_d[:, m]) for m in range(MR)])
            H_comb_sub = (
                np.exp(1j * (phi_mn_interp[None, :, :] - 2 * np.pi * fk[sub_tones, None, None] * tau_interp[None, :, None]))
                * H0_ephem[sub_tones]
            )

            # --- Transmit & Decode Coded Packets ---
            info_12 = rng.integers(0, 2, size=CODE_R12["K"], dtype=np.uint8)
            cw_12 = ldpc_encode(CODE_R12, info_12)
            idx_12 = (cw_12[0::4] << 3) | (cw_12[1::4] << 2) | (cw_12[2::4] << 1) | cw_12[3::4]
            s_12 = QAM16[idx_12].reshape(32, 4)

            info_35 = rng.integers(0, 2, size=CODE_R35["K"], dtype=np.uint8)
            cw_35 = ldpc_encode(CODE_R35, info_35)
            idx_35 = (cw_35[0::4] << 3) | (cw_35[1::4] << 2) | (cw_35[2::4] << 1) | cw_35[3::4]
            s_35 = QAM16[idx_35].reshape(32, 4)

            w_sub = sig_w * (rng.standard_normal((32, MR)) + 1j * rng.standard_normal((32, MR)))

            # Unprecoded observations (R=3/5 and R=1/2)
            Y_unp_35 = np.einsum("kmn,kn->km", H_true_sub, s_35) + w_sub
            Y_unp_12 = np.einsum("kmn,kn->km", H_true_sub, s_12) + w_sub

            # 1) Zhang26_Secant_EqRate (R=3/5)
            z, v = mmse_equalize_streams(Y_unp_35, H_sec_sub, P_id[sub_tones], noise_var)
            hard, _, _ = ldpc_decode(CODE_R35, qam16_demap(z.reshape(-1), v.reshape(-1)))
            if not np.array_equal(hard[:CODE_R35["K"]], info_35):
                err_counts["Zhang26_Secant_EqRate"][s_i] += 1

            # 2) Zhang26_Secant_R12 (unequal lower net throughput, R=1/2)
            z, v = mmse_equalize_streams(Y_unp_12, H_sec_sub, P_id[sub_tones], noise_var)
            hard, _, _ = ldpc_decode(CODE_R12, qam16_demap(z.reshape(-1), v.reshape(-1)))
            if not np.array_equal(hard[:CODE_R12["K"]], info_12):
                err_counts["Zhang26_Secant_R12"][s_i] += 1

            # 3) Zhang26_Polar_EqRate (R=3/5)
            z, v = mmse_equalize_streams(Y_unp_35, H_pol_sub, P_id[sub_tones], noise_var)
            hard, _, _ = ldpc_decode(CODE_R35, qam16_demap(z.reshape(-1), v.reshape(-1)))
            if not np.array_equal(hard[:CODE_R35["K"]], info_35):
                err_counts["Zhang26_Polar_EqRate"][s_i] += 1

            # 4) CombPLL_NoPrec_OFDM (1.56% pilot, R=1/2)
            z, v = mmse_equalize_streams(Y_unp_12, H_comb_sub, P_id[sub_tones], noise_var)
            hard, _, _ = ldpc_decode(CODE_R12, qam16_demap(z.reshape(-1), v.reshape(-1)))
            if not np.array_equal(hard[:CODE_R12["K"]], info_12):
                err_counts["CombPLL_NoPrec_OFDM"][s_i] += 1

            # 5) Steelman_CombPLL_RightSVD_OFDM (1.56% pilot + Right-SVD X-precoder + 2-iter R3 soft MMSE-PIC!)
            P_sub = P_rsvd[sub_tones]
            Y_svd = np.einsum("kmn,knj,kj->km", H_true_sub, P_sub, s_12) + w_sub
            sm, sv = None, None
            ok_svd = False
            for _it in range(2):
                z, v = mmse_equalize_streams(Y_svd, H_comb_sub, P_sub, noise_var, sm, sv)
                hard, llr_p, ok_c = ldpc_decode(CODE_R12, qam16_demap(z.reshape(-1), v.reshape(-1)))
                if ok_c and np.array_equal(hard[:CODE_R12["K"]], info_12):
                    ok_svd = True
                    break
                sm_flat, sv_flat = llr_to_soft_qam16(llr_p)
                sm, sv = sm_flat.reshape(32, 4), sv_flat.reshape(32, 4)
            if not ok_svd and not np.array_equal(hard[:CODE_R12["K"]], info_12):
                err_counts["Steelman_CombPLL_RightSVD_OFDM"][s_i] += 1

            # 6) Steelman_CombPLL_RightSVD_AFDM (co-running AFDM chirp spreading across the 32 subcarriers + R3!)
            s_af = A_afdm32.conj().T @ s_12  # Spread across all 32 tones via IDAFT!
            Y_af = np.einsum("kmn,knj,kj->km", H_true_sub, P_sub, s_af) + w_sub
            # Per-tone LMMSE on s_af followed by DAFT de-spreading + exact diagonal variance transfer
            Heff_c = H_comb_sub @ P_sub
            eye_m = noise_var * np.eye(MR)[None, :, :]
            G_mmse = np.einsum("kni,kmn->kim", Heff_c.conj(), np.linalg.inv(Heff_c @ Heff_c.conj().transpose(0, 2, 1) + eye_m))
            s_af_hat = np.einsum("kim,km->ki", G_mmse, Y_af)
            GH = G_mmse @ Heff_c  # (32, 4, 4)
            # Post-DAFT symbol estimate on s_12: z_daft = A_afdm32 @ s_af_hat
            z_daft = A_afdm32 @ s_af_hat
            gain_bar = np.mean(np.real(np.diagonal(GH, axis1=1, axis2=2)), axis=0)  # (4,)
            mse_bar = np.mean(np.real(1.0 - np.diagonal(GH, axis1=1, axis2=2)), axis=0)
            v_daft = np.broadcast_to(np.maximum(mse_bar / np.maximum(gain_bar ** 2, 1e-6), 1e-6)[None, :], (32, 4))
            z_daft_unb = z_daft / np.maximum(gain_bar[None, :], 1e-6)
            hard_af, _, _ = ldpc_decode(CODE_R12, qam16_demap(z_daft_unb.reshape(-1), v_daft.reshape(-1)))
            if not np.array_equal(hard_af[:CODE_R12["K"]], info_12):
                err_counts["Steelman_CombPLL_RightSVD_AFDM"][s_i] += 1

            # 7) Oracle_TrueCSI_RightSVD (0% pilot overhead, exact H_true_sub + R3!)
            sm, sv = None, None
            ok_or = False
            for _it in range(2):
                z, v = mmse_equalize_streams(Y_svd, H_true_sub, P_sub, noise_var, sm, sv)
                hard, llr_p, ok_c = ldpc_decode(CODE_R12, qam16_demap(z.reshape(-1), v.reshape(-1)))
                if ok_c and np.array_equal(hard[:CODE_R12["K"]], info_12):
                    ok_or = True
                    break
                sm_flat, sv_flat = llr_to_soft_qam16(llr_p)
                sm, sv = sm_flat.reshape(32, 4), sv_flat.reshape(32, 4)
            if not ok_or and not np.array_equal(hard[:CODE_R12["K"]], info_12):
                err_counts["Oracle_TrueCSI_RightSVD"][s_i] += 1

            for sc in schemes:
                tot_counts[sc][s_i] += 1

    return err_counts, tot_counts


def main():
    t0 = time.time()
    verify_anchor_step0()
    snr_db_list = [10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0]
    n_workers = 8
    frames_per_worker = 75  # 600 frames per SNR point!
    tasks = [(202612060 + w * 97, snr_db_list, frames_per_worker) for w in range(n_workers)]
    with mp.Pool(processes=n_workers) as pool:
        res = pool.map(run_trial_batch, tasks)

    schemes = list(res[0][0].keys())
    print("\n=== Step 1: Coded Packet FER across LEO Spatial Notch [1.8, 3.2] deg + +-15 ppm SFO + 1km Ephem Err (600 frames/pt) ===")
    header = "SNR(dB) | " + " | ".join(f"{s[:22]:>22s}" for s in schemes)
    print(header)
    print("-" * len(header))
    for s_i, snr_db in enumerate(snr_db_list):
        vals = []
        for sc in schemes:
            e = sum(r[0][sc][s_i] for r in res)
            t = sum(r[1][sc][s_i] for r in res)
            vals.append(f"{e/t:22.4f}")
        print(f"{snr_db:7.1f} | " + " | ".join(vals))
    print(f"\nElapsed: {time.time() - t0:.2f} s")


if __name__ == "__main__":
    main()
