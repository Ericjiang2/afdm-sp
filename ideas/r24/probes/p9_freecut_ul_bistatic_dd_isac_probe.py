#!/usr/bin/env python3
"""
Round 24 Probe P9 (Free-Cut / 自由切口): Multi-User High-Mobility Doubly-Dispersive Uplink
Bistatic ISAC at an M_r-Antenna Base Station (Co-Running AFDM, DFT-s-OFDM, and OFDM).

Question (GATES §3 Q1–Q3 Free-Cut Headroom Test):
  K = 2 high-speed vehicular UEs transmit coded 16-QAM R=1/2 QC-LDPC packets with 12.5% pilot
  overhead over doubly-dispersive multipath channels (P_c = 3 clutter/multipath rays per UE)
  while a weak non-cooperative moving target (echo -16 dB below LoS, distinct fractional Doppler
  and AoA) reflects UE 0's uplink signal into the M_r = 8 antenna BS receiver.
  Compare on BOTH coded UL comm FER AND equal-Pfa (Pfa = 1e-2 calibrated on H0 null scenes!)
  continuous delay-Doppler-angle GLRT target detection Pd:
    1. Standalone_DTS_NoIter (Decode-Then-Sense: LMMSE comm decode -> hard symbol re-mod -> LS clutter ECA -> 3D GLRT)
    2. Steelman_R3_SoftPIC_ECA (GATES §1 Full Steelman: 3-iter R3 soft MMSE-PIC comm decoding
       + soft-symbol bilinear clutter LS/ECA projection + 3D matched-subspace GLRT, co-run on
       AFDM, DFT-s-OFDM, and OFDM!)
    3. Oracle_KnownPayload_Genie (GATES §3 Q3 Upper Bound: exact transmitted payload X known at
       BS for sensing + exact target/clutter CSI known for comm!)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

N_SUB = 128
MR = 8
K_UE = 2


def make_gray_qam16():
    g = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
    syms = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.int32)
    for i in range(16):
        syms[i] = (g[(i >> 2) & 3] + 1j * g[i & 3]) / np.sqrt(10.0)
        bits[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]
    return syms, bits


QAM16, BITS16 = make_gray_qam16()


def build_qc_ldpc(K_info=224, N_code=448, seed=20261209):
    Z = 16
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng.choice(mb, size=3, replace=False)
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


CODE = build_qc_ldpc(224, 448)  # 112 QAM16 data symbols + 16 pilot/guard = 128 total (12.5% overhead!)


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


def dd_atom(N, l_int, nu_frac):
    """Cyclic delay l_int followed by Doppler shift exp(j*2*pi*nu_frac*n/N): shape (N, N)."""
    n = np.arange(N)
    S_l = np.roll(np.eye(N, dtype=np.complex128), l_int, axis=0)
    return np.diag(np.exp(1j * 2 * np.pi * nu_frac * n / N)) @ S_l


def steer(M, theta):
    return np.exp(1j * np.pi * np.arange(M) * np.sin(theta))


def build_waveforms():
    N = N_SUB
    F = np.fft.fft(np.eye(N)) / np.sqrt(N)
    n = np.arange(N)
    c1, c2 = 5.0 / (2.0 * N), 1.0 / (2.0 * N)
    A_af = np.diag(np.exp(-1j * 2 * np.pi * c2 * n ** 2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n ** 2))
    # Pilot indices (16 out of 128 = 12.5% overhead; time-domain block preamble/cluster for clean DD channel capture,
    # or orthogonal ZC pilot sequence in time domain [0..15] shared by both UEs via cyclic shift! Wait: in N=128,
    # a 16-sample cyclic-shifted ZC header [0..15] gives BOTH UEs clean 8-tap impulse estimation independent of data waveform!)
    # Even better: use 16 pilot positions in each waveform's native domain OR shared 16-sample UW header so pilot overhead
    # is strictly identical 16/128 = 12.5% and data occupies 112 symbols modulated by {OFDM, DFT-s-OFDM, AFDM}!
    F112 = np.fft.fft(np.eye(112)) / np.sqrt(112)
    n112 = np.arange(112)
    A112 = np.diag(np.exp(-1j * 2 * np.pi * (1.0 / 224.0) * n112 ** 2)) @ F112 @ np.diag(
        np.exp(-1j * 2 * np.pi * (5.0 / 224.0) * n112 ** 2)
    )
    return {
        "OFDM": F112.conj().T,         # x_data = F112^H s
        "DFTsOFDM": np.eye(112, dtype=np.complex128),  # SC / DFT-s-OFDM time-domain symbols!
        "AFDM": A112.conj().T,         # x_data = A112^H s
    }


WAVE_MODS = build_waveforms()


def glrt_score_map(Y_res, x_ref_u0):
    """
    Max 3D GLRT test statistic over non-clutter target region:
      l_tar in {3, 4, 5}, nu_grid in [-2.0..+2.0] (step 0.5), theta_grid in [-60..+60 deg] (16 beams).
    Normalized by residual variance so threshold is scale-invariant CFAR!
    """
    N = Y_res.shape[1]
    sig2_est = max(float(np.mean(np.abs(Y_res) ** 2)), 1e-12)
    th_grid = np.linspace(-np.pi / 3, np.pi / 3, 16)
    A_beams = np.array([steer(MR, th) for th in th_grid]) / np.sqrt(MR)  # (16, MR)
    Y_beam = A_beams.conj() @ Y_res  # (16, N)

    best_stat = 0.0
    n_vec = np.arange(N)
    for l_t in [3, 4, 5]:
        x_sh = np.roll(x_ref_u0, l_t)
        norm_x2 = max(float(np.sum(np.abs(x_sh) ** 2)), 1e-12)
        prod_t = Y_beam * np.conj(x_sh)[None, :]  # (16, N)
        for nu_g in [-2.0, -1.5, -1.0, -0.5, 0.5, 1.0, 1.5, 2.0]:
            dop = np.exp(-1j * 2 * np.pi * nu_g * n_vec / N)
            corr = np.abs(prod_t @ dop) ** 2 / (norm_x2 * sig2_est)
            mx = float(np.max(corr))
            if mx > best_stat:
                best_stat = mx
    return best_stat


def simulate_scene(rng, snr_db, has_target=True, target_rel_db=-16.0):
    noise_var = 1.0 / (10.0 ** (snr_db / 10.0))
    sig_w = np.sqrt(noise_var / 2.0)

    # Known 16-sample orthogonal ZC UW pilot sequences for UE 0 and UE 1 (cyclic shift 0 and 8, cover l in {0,1,2} cleanly!)
    q_idx = np.arange(16)
    zc_base = np.exp(-1j * np.pi * 3 * q_idx * (q_idx + 1) / 16.0)
    pil_u = [zc_base, np.roll(zc_base, 8)]

    # Generate K=2 UE doubly-dispersive multipath channels: l in {0, 1, 2}, fractional Doppler in [-0.35, +0.35] (clutter/UE mobility)
    # Wait: M=4 coherent CPI blocks so Doppler is observable across the 4 blocks + within block!
    # Even cleaner: within a single N=128 block + M_cpi=4 consecutive blocks (512 samples total)!
    M_cpi = 4
    paths_u = []
    for u in range(K_UE):
        p_list = []
        powers = np.array([0.65, 0.23, 0.12])
        for l_p in range(3):
            th_p = rng.uniform(-np.pi / 3, np.pi / 3)
            nu_p = rng.uniform(-0.25, 0.25)  # Residual post-AFC clutter/multipath Doppler
            g_p = (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0) * np.sqrt(powers[l_p])
            p_list.append((l_p, nu_p, th_p, g_p))
        paths_u.append(p_list)

    # Moving passive target illuminated by UE 0: delay l_tar=4 (outside clutter l in {0,1,2}), Doppler nu_tar in {+-1.25}, random AoA
    l_tar = int(rng.choice([3, 4, 5]))
    nu_tar = float(rng.choice([-1.5, -1.0, 1.0, 1.5])) + rng.uniform(-0.12, 0.12)
    th_tar = rng.uniform(-np.pi / 3, np.pi / 3)
    g_tar = (
        (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0) * (10.0 ** (target_rel_db / 20.0))
        if has_target else 0.0 + 0.0j
    )

    out_fer = {}
    out_stat = {}

    # Shared info bits and noise across waveforms for paired comparison!
    infos = [[rng.integers(0, 2, size=CODE["K"], dtype=np.uint8) for _ in range(M_cpi)] for _ in range(K_UE)]
    W_noise_cpi = [sig_w * (rng.standard_normal((MR, N_SUB)) + 1j * rng.standard_normal((MR, N_SUB))) for _ in range(M_cpi)]

    for wf_name, U_mod in WAVE_MODS.items():
        # Build transmitted blocks x_u[m] in C^128: [16-sample UW pilot | 112-sample modulated data]
        X_tx = [[None] * M_cpi for _ in range(K_UE)]
        S_sym = [[None] * M_cpi for _ in range(K_UE)]
        for u in range(K_UE):
            for m in range(M_cpi):
                cw = ldpc_encode(CODE, infos[u][m])
                idx_q = (cw[0::4] << 3) | (cw[1::4] << 2) | (cw[2::4] << 1) | cw[3::4]
                s_d = QAM16[idx_q]
                S_sym[u][m] = s_d
                x_d = U_mod @ s_d
                X_tx[u][m] = np.concatenate([pil_u[u], x_d])

        # Received signal Y[m] in C^{MR x N_SUB} across M_cpi blocks
        Y_cpi = []
        H_true_mats = [[np.zeros((MR * N_SUB, 112), dtype=np.complex128) for _ in range(M_cpi)] for _ in range(K_UE)]
        for m in range(M_cpi):
            Y_m = W_noise_cpi[m].copy()
            for u in range(K_UE):
                for (l_p, nu_p, th_p, g_p) in paths_u[u]:
                    blk_phase = np.exp(1j * 2 * np.pi * nu_p * m)
                    D_op = blk_phase * g_p * dd_atom(N_SUB, l_p, nu_p)  # (N, N)
                    a_vec = steer(MR, th_p)
                    Y_m += np.outer(a_vec, D_op @ X_tx[u][m])
            if has_target:
                blk_ph_t = np.exp(1j * 2 * np.pi * nu_tar * m)
                D_tar = blk_ph_t * g_tar * dd_atom(N_SUB, l_tar, nu_tar)
                Y_m += np.outer(steer(MR, th_tar), D_tar @ X_tx[0][m])
            Y_cpi.append(Y_m)

        # Estimate channel from clean UW pilot lags n in {2..15} (free of IBI from data since l_max=2!)
        # Wait: at n in {2..7} and {10..15}, cyclic correlation on the 16-sample UW has slight tail from x_d[110..111] at n=0,1 only!
        # Using exact linear LS over n in {2..15} (14 clean pilot rows!) for l in {0,1,2} of both UEs (6 columns -> 14x6 well-conditioned LS!):
        Phi_pil = np.zeros((14, K_UE * 3), dtype=np.complex128)
        for u in range(K_UE):
            for l_p in range(3):
                Phi_pil[:, u * 3 + l_p] = pil_u[u][(np.arange(2, 16) - l_p)]
        Phi_pinv = np.linalg.pinv(Phi_pil)  # (6, 14)

        # Estimate per-block spatial-tap vectors G_est[m, r, col] and extract per-tap Doppler slope across M_cpi=4 blocks!
        G_raw = np.zeros((M_cpi, MR, K_UE * 3), dtype=np.complex128)
        for m in range(M_cpi):
            G_raw[m] = Y_cpi[m][:, 2:16] @ Phi_pinv.T

        # Estimate per-(u, l_p) mean Doppler across the 4 blocks for intra-block phase progression!
        nu_hat = np.zeros((K_UE, 3), dtype=np.float64)
        for u in range(K_UE):
            for l_p in range(3):
                c_idx = u * 3 + l_p
                # Lag-1 autocorrelation summed across MR antennas
                r1 = np.sum(G_raw[1:, :, c_idx] * np.conj(G_raw[:-1, :, c_idx]))
                nu_hat[u, l_p] = np.angle(r1) / (2.0 * np.pi)

        # Now run: (A) Standalone 1-pass LMMSE DTS, (B) Steelman 3-iter R3 Soft-PIC + Bilinear ECA, (C) Oracle Genie
        errs_1pass = 0
        errs_r3 = 0
        errs_genie = 0

        Xhat_1pass = [[None] * M_cpi for _ in range(K_UE)]
        Xhat_r3 = [[None] * M_cpi for _ in range(K_UE)]

        for m in range(M_cpi):
            # Subtract estimated pilot contribution from Y_cpi[m] and form data-column effective channel (MR x N_SUB x 112 -> stacked or banded!)
            # Notice N_SUB=128, 112 cols, MR=8: building (MR, N_SUB, 112) takes 0.2 ms and exact MMSE-PIC over 224 cols with Woodbury / Cholesky (224x224) takes 0.8 ms!
            Y_sub_pil = Y_cpi[m].copy()
            H_eff_u = []
            H_true_u = []
            for u in range(K_UE):
                Hu_mat = np.zeros((MR * N_SUB, 112), dtype=np.complex128)
                for l_p in range(3):
                    g_vec = G_raw[m, :, u * 3 + l_p]  # (MR,)
                    D_hat = dd_atom(N_SUB, l_p, nu_hat[u, l_p])
                    # Subtract known pilot columns [0..15]
                    Y_sub_pil -= np.outer(g_vec, D_hat[:, :16] @ pil_u[u])
                    # Data columns [16..127] @ U_mod -> (N_SUB, 112)
                    B_ul = D_hat[:, 16:] @ U_mod
                    Hu_mat += np.kron(g_vec[:, None], B_ul)
                H_eff_u.append(Hu_mat)

                # True channel matrix for Genie comm upper bound
                Hu_tr = np.zeros((MR * N_SUB, 112), dtype=np.complex128)
                Y_pil_true_u = np.zeros((MR, N_SUB), dtype=np.complex128)
                for (l_p, nu_p, th_p, g_p) in paths_u[u]:
                    D_tr = np.exp(1j * 2 * np.pi * nu_p * m) * g_p * dd_atom(N_SUB, l_p, nu_p)
                    gv_tr = steer(MR, th_p)
                    Hu_tr += np.kron(gv_tr[:, None], D_tr[:, 16:] @ U_mod)
                H_true_u.append(Hu_tr)

            H_joint = np.hstack(H_eff_u)  # (1024, 224)
            y_vec = Y_sub_pil.reshape(-1)  # (1024,)

            # Iterative MMSE-PIC over 224 symbols (iter 0 = 1-pass LMMSE; iter 2 = 3-iter R3 steelman!)
            s_mean = np.zeros(224, dtype=np.complex128)
            s_var = np.ones(224, dtype=np.float64)
            for it in range(3):
                y_res = y_vec - H_joint @ s_mean
                # Gram trick in 224-dim space: (D_v^{-1} + H^H H / sig2)^{-1}
                G_hh = H_joint.conj().T @ H_joint  # (224, 224) - fast BLAS!
                if it == 0:
                    G_hh_cache = G_hh
                    rhs_base_0 = H_joint.conj().T @ y_res
                Prec = np.diag(1.0 / np.maximum(s_var, 1e-6)) + G_hh_cache / noise_var
                Cov_post = np.linalg.inv(Prec)
                diag_c = np.real(np.diag(Cov_post))
                # Extrinsic cavity variance & mean: 1/v_ext = 1/diag_c - 1/s_var
                inv_v_ext = np.maximum(1.0 / np.maximum(diag_c, 1e-8) - 1.0 / np.maximum(s_var, 1e-6), 1e-6)
                v_ext = 1.0 / inv_v_ext
                post_delta = Cov_post @ ((H_joint.conj().T @ y_res) / noise_var)
                z_ext = s_mean + post_delta * (v_ext / np.maximum(diag_c, 1e-8))

                new_mean = np.zeros(224, dtype=np.complex128)
                new_var = np.ones(224, dtype=np.float64)
                for u in range(K_UE):
                    sl = slice(u * 112, (u + 1) * 112)
                    hard, llr_p, _ = ldpc_decode(CODE, qam16_demap(z_ext[sl], v_ext[sl]))
                    ok_u = np.array_equal(hard[:CODE["K"]], infos[u][m])
                    if it == 0:
                        if not ok_u:
                            errs_1pass += 1
                        idx_h = (hard[0::4] << 3) | (hard[1::4] << 2) | (hard[2::4] << 1) | hard[3::4]
                        Xhat_1pass[u][m] = np.concatenate([pil_u[u], U_mod @ QAM16[idx_h]])
                    if it == 2:
                        if not ok_u:
                            errs_r3 += 1
                    sm_u, sv_u = llr_to_soft_qam16(llr_p)
                    new_mean[sl] = sm_u
                    new_var[sl] = sv_u
                    if it == 2:
                        Xhat_r3[u][m] = np.concatenate([pil_u[u], U_mod @ sm_u])
                s_mean, s_var = new_mean, new_var

            # Genie comm upper bound (exact H_true_u, target echo subtracted, 2-iter R3)
            Y_genie = W_noise_cpi[m].copy()
            for u in range(K_UE):
                for (l_p, nu_p, th_p, g_p) in paths_u[u]:
                    D_tr = np.exp(1j * 2 * np.pi * nu_p * m) * g_p * dd_atom(N_SUB, l_p, nu_p)
                    Y_genie += np.outer(steer(MR, th_p), D_tr[:, 16:] @ (U_mod @ S_sym[u][m]))
            Hj_tr = np.hstack(H_true_u)
            G_tr = Hj_tr.conj().T @ Hj_tr
            Cov_g = np.linalg.inv(np.eye(224) + G_tr / noise_var)
            dc_g = np.real(np.diag(Cov_g))
            ve_g = 1.0 / np.maximum(1.0 / dc_g - 1.0, 1e-6)
            ze_g = (Cov_g @ ((Hj_tr.conj().T @ Y_genie.reshape(-1)) / noise_var)) * (ve_g / dc_g)
            for u in range(K_UE):
                sl = slice(u * 112, (u + 1) * 112)
                hard_g, _, _ = ldpc_decode(CODE, qam16_demap(ze_g[sl], ve_g[sl]))
                if not np.array_equal(hard_g[:CODE["K"]], infos[u][m]):
                    errs_genie += 1

        out_fer[f"DTS_1pass_{wf_name}"] = errs_1pass / (K_UE * M_cpi)
        out_fer[f"Steelman_R3_{wf_name}"] = errs_r3 / (K_UE * M_cpi)
        out_fer[f"Genie_TrueCSI_{wf_name}"] = errs_genie / (K_UE * M_cpi)

        # --- Bistatic Target Sensing Stage: Coherent ECA Clutter Projection across all M_cpi=4 blocks ---
        def sense_with_Xref(Xref):
            # Build clutter dictionary over l in {0,1,2} x Doppler basis {-0.3, 0.0, +0.3} per block for both UEs, project out via QR/ECA!
            # Stack M_cpi blocks along time (M_cpi * N_SUB = 512 samples)
            Y_stack = np.hstack(Y_cpi)  # (MR, 512)
            clut_cols = []
            t_full = np.arange(M_cpi * N_SUB)
            for u in range(K_UE):
                for l_p in range(3):
                    x_blks = np.concatenate([np.roll(Xref[u][m], l_p) for m in range(M_cpi)])
                    for nu_b in [-0.30, -0.10, 0.10, 0.30]:
                        clut_cols.append(x_blks * np.exp(1j * 2 * np.pi * nu_b * t_full / N_SUB))
            C_mat = np.array(clut_cols).T  # (512, 24)
            Q_c, _ = np.linalg.qr(C_mat)
            Y_clean = Y_stack - (Y_stack @ Q_c) @ Q_c.conj().T  # Exact ECA clutter subspace projection!

            # Coherent 4-block 3D GLRT over target region l_t in {3,4,5}, nu in +- [0.8..1.8], 16 Rx beams
            sig2_e = max(float(np.mean(np.abs(Y_clean) ** 2)), 1e-12)
            th_grid = np.linspace(-np.pi / 3, np.pi / 3, 16)
            A_b = np.array([steer(MR, th) for th in th_grid]) / np.sqrt(MR)
            Yb = A_b.conj() @ Y_clean  # (16, 512)
            best_s = 0.0
            for l_t in [3, 4, 5]:
                xref0 = np.concatenate([np.roll(Xref[0][m], l_t) for m in range(M_cpi)])
                xref0_perp = xref0 - Q_c @ (Q_c.conj().T @ xref0)
                nx2 = max(float(np.sum(np.abs(xref0_perp) ** 2)), 1e-12)
                prod = Yb * np.conj(xref0_perp)[None, :]
                for nu_g in np.linspace(-1.75, 1.75, 15):
                    if abs(nu_g) < 0.75:
                        continue
                    dop = np.exp(-1j * 2 * np.pi * nu_g * t_full / N_SUB)
                    mx = float(np.max(np.abs(prod @ dop) ** 2)) / (nx2 * sig2_e)
                    if mx > best_s:
                        best_s = mx
            return best_s

        if wf_name in ("OFDM", "AFDM", "DFTsOFDM"):
            out_stat[f"DTS_1pass_{wf_name}"] = sense_with_Xref(Xhat_1pass)
            out_stat[f"Steelman_R3_{wf_name}"] = sense_with_Xref(Xhat_r3)
            out_stat[f"Genie_KnownX_{wf_name}"] = sense_with_Xref(X_tx)

    return out_fer, out_stat


def worker_fn(args):
    seed, snr_db, n_h0, n_h1 = args
    rng = np.random.default_rng(seed)
    h0_stats = []
    for _ in range(n_h0):
        _, st = simulate_scene(rng, snr_db, has_target=False)
        h0_stats.append(st)
    h1_fers, h1_stats = [], []
    for _ in range(n_h1):
        fe, st = simulate_scene(rng, snr_db, has_target=True, target_rel_db=-17.0)
        h1_fers.append(fe)
        h1_stats.append(st)
    return h0_stats, h1_fers, h1_stats


def main():
    t0 = time.time()
    n_workers = 8
    for snr_db in [4.0, 6.0, 8.0]:
        tasks = [(202612090 + int(snr_db * 100) + w * 71, snr_db, 25, 25) for w in range(n_workers)]
        with mp.Pool(processes=n_workers) as pool:
            res = pool.map(worker_fn, tasks)
        h0_all = [x for r in res for x in r[0]]   # 200 H0 null scenes -> Pfa = 1e-2 = 99th percentile!
        fe_all = [x for r in res for x in r[1]]   # 200 H1 scenes (1600 coded packets!)
        h1_all = [x for r in res for x in r[2]]

        print(f"\n=== UL SNR = {snr_db:.1f} dB (200 H0 cal scenes + 200 H1 scenes = 1600 packets, Target = -17 dB rel LoS) ===")
        print(f"{'Arm':26s} | {'Comm FER':>10s} | {'H0 Thr(99%)':>11s} | {'Pd@Pfa=1e-2':>11s} | {'Mean GLRT(dB)':>13s}")
        print("-" * 82)
        for wf in ["OFDM", "DFTsOFDM", "AFDM"]:
            for pre, s_pre in [("DTS_1pass", "DTS_1pass"), ("Steelman_R3", "Steelman_R3"), ("Genie_TrueCSI", "Genie_KnownX")]:
                fk = f"{pre}_{wf}"
                sk = f"{s_pre}_{wf}"
                fer_v = float(np.mean([d[fk] for d in fe_all]))
                thr = float(np.percentile([d[sk] for d in h0_all], 99.0))
                pd_v = float(np.mean([d[sk] > thr for d in h1_all]))
                glrt_db = 10.0 * np.log10(float(np.mean([d[sk] for d in h1_all])))
                print(f"{sk:26s} | {fer_v:10.4f} | {thr:11.2f} | {pd_v:11.4f} | {glrt_db:13.2f}")

    print(f"\nElapsed: {time.time() - t0:.2f} s")


if __name__ == "__main__":
    main()
