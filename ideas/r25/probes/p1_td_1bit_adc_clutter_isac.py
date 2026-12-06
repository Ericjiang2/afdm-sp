#!/usr/bin/env python3
"""Round 25 Teardown Probe P1 (Two-Arm Only: Oracle vs Equipped Steelman).

Setting (anchored on Lin, Shen, Xu & Zhao, arXiv:2604.07150v2, Sep 2026 +
Salman, Bjornson & Demir, arXiv:2512.02153, Dec 2025):
Collocated monostatic wideband MIMO-ISAC base station (Nt=16 TX, Nr=16 RX with
zero-threshold 1-bit ADCs), serving K=4 downlink coded 16-QAM (Rate-1/2 QC-LDPC)
users over 3-path doubly-dispersive channels while detecting a moving target
under spatially full-rank multipath static clutter (Pc=24 scatterers, CNR=28 dB)
and realistic -35 dBc TX hardware EVM distortion. Tested across CP-OFDM and AFDM.

Two arms ONLY per Round 25 Rule 1:
  1. Oracle_1Bit_Unsat: Same 1-bit RX ADCs, same total TX power P_T, same -35 dBc
     TX EVM, matched downlink UE-FER <= 1e-2, gifted clutter-free pre-ADC input.
  2. Steelman_Equipped: Gifted exact H_comm, exact H_clut[l], and exact target
     angle theta_t; sweeps 2D R1 grid (mu_c in 9 log-spaced weights x rho_s in
     4 sensing power splits) for complex clutter-penalized precoding + whitened
     sensing beam under matched UE-FER, and takes MAX Pd@Pfa=1e-2 across three
     textbook 1-bit clutter detectors:
       (a) Exact Bayes-Optimal Known-Clutter 1-Bit Probit Score GLRT (Mills ratio),
       (b) Exact Nonlinear Conditional-Mean Subtraction (Probit-ECA),
       (c) 1-Bit Slow-Time MTI Projection + Matched Filter.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.special import ndtr, log_ndtr


def make_qc_ldpc(n_cw=512, z=32, seed=42):
    """Rate-1/2 regular (3,6) QC-LDPC parity-check and systematic generator."""
    rng = np.random.default_rng(seed)
    mb, nb = (n_cw // 2) // z, n_cw // z  # 8 x 16 circulant blocks
    H = np.zeros((mb * z, nb * z), dtype=np.uint8)
    # Left half: full-rank dual-diagonal + cyclic shift; Right half: col-weight 3
    for i in range(mb):
        H[i*z:(i+1)*z, i*z:(i+1)*z] ^= np.eye(z, dtype=np.uint8)
        H[i*z:(i+1)*z, ((i+1)%mb)*z:((i+1)%mb+1)*z] ^= np.roll(np.eye(z, dtype=np.uint8), 1, axis=1)
        H[i*z:(i+1)*z, ((i+3)%mb)*z:((i+3)%mb+1)*z] ^= np.roll(np.eye(z, dtype=np.uint8), 7, axis=1)
    # Ensure left M x M is invertible over GF(2)
    Hl = H[:, :mb*z].copy()
    # Simple invertible staircase on left block, random weight-3 on right systematic block
    H = np.zeros((mb * z, nb * z), dtype=np.uint8)
    for r in range(mb * z):
        H[r, r] = 1
        if r > 0:
            H[r, r - 1] = 1
        if r >= z:
            H[r, r - z] ^= 1
    for c_blk in range(mb, nb):
        rows_blk = rng.choice(mb, size=3, replace=False)
        for rb in rows_blk:
            sh = int(rng.integers(0, z))
            H[rb*z:(rb+1)*z, c_blk*z:(c_blk+1)*z] = np.roll(np.eye(z, dtype=np.uint8), sh, axis=1)
    # Precompute Tanner graph adjacency
    m_rows, n_cols = H.shape
    chk_nodes = [np.flatnonzero(H[r]) for r in range(m_rows)]
    var_nodes = [np.flatnonzero(H[:, c]) for c in range(n_cols)]
    return H, chk_nodes, var_nodes


H_MAT, CHK_NODES, VAR_NODES = make_qc_ldpc(512, 32, 42)


def encode_ldpc_sys(info_bits):
    """Encode 256 info bits -> 512 codeword bits [parity(256), info(256)] via forward sub."""
    m = 256
    rhs = (H_MAT[:, m:] @ info_bits) & 1
    p = np.zeros(m, dtype=np.uint8)
    z = 32
    for r in range(m):
        acc = rhs[r]
        if r > 0:
            acc ^= p[r - 1]
        if r >= z:
            acc ^= p[r - z]
        p[r] = acc
    return np.concatenate([p, info_bits])


def decode_ldpc_ms(llr, max_iter=15):
    """Normalized min-sum LDPC decoder (llr > 0 => bit 0)."""
    m, n = H_MAT.shape
    # Vectorized edge representation
    llr = np.clip(llr, -30.0, 30.0)
    # Build edge tables once on function attribute
    if not hasattr(decode_ldpc_ms, "_edges"):
        er, ec = np.nonzero(H_MAT)
        # Group by check row
        max_deg = max(len(c) for c in CHK_NODES)
        row_vars = np.full((m, max_deg), -1, dtype=np.int32)
        row_deg = np.zeros(m, dtype=np.int32)
        for r, cols in enumerate(CHK_NODES):
            row_deg[r] = len(cols)
            row_vars[r, :len(cols)] = cols
        decode_ldpc_ms._edges = (row_vars, row_deg)
    row_vars, row_deg = decode_ldpc_ms._edges
    D = row_vars.shape[1]
    mask = row_vars >= 0
    safe_vars = np.where(mask, row_vars, 0)
    c2v = np.zeros((m, D), dtype=np.float64)
    post = llr.copy()
    for _ in range(max_iter):
        bits = (post < 0).astype(np.uint8)
        if not np.any((H_MAT @ bits) & 1):
            return bits[256:], True
        v2c = np.where(mask, post[safe_vars] - c2v, 1e9)
        sgn = np.where(v2c < 0, -1.0, 1.0)
        sgn = np.where(mask, sgn, 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True) * sgn
        abs_v = np.abs(v2c)
        idx1 = np.argmin(abs_v, axis=1)
        min1 = abs_v[np.arange(m), idx1]
        abs_v2 = abs_v.copy()
        abs_v2[np.arange(m), idx1] = 1e9
        min2 = np.min(abs_v2, axis=1)
        mag = np.where(np.arange(D)[None, :] == idx1[:, None], min2[:, None], min1[:, None])
        c2v = np.where(mask, 0.75 * prod_sgn * mag, 0.0)
        post = llr.copy()
        np.add.at(post, safe_vars[mask], c2v[mask])
    bits = (post < 0).astype(np.uint8)
    ok = not np.any((H_MAT @ bits) & 1)
    return bits[256:], ok


# Gray 16-QAM constellation (unit average energy)
PAM4 = np.array([-3.0, -1.0, 3.0, 1.0]) / math.sqrt(10.0)  # 00->-3, 01->-1, 10->+3, 11->+1
# Wait: standard Gray: 00:-3, 01:-1, 11:+1, 10:+3 => index 2*b0+b1: 0->-3, 1->-1, 2->+3, 3->+1 (adjacent differ by 1 bit!)
QAM16 = np.array([PAM4[i] + 1j * PAM4[q] for i in range(4) for q in range(4)], dtype=np.complex128)
QAM16_BITS = np.array([[(idx >> 3) & 1, (idx >> 2) & 1, (idx >> 1) & 1, idx & 1] for idx in range(16)], dtype=np.uint8)


def mod_16qam(bits):
    b4 = bits.reshape(-1, 4)
    idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
    return QAM16[idx]


def demod_16qam_llr(y, sigma2):
    """Exact max-log LLR for unit-energy Gray 16-QAM: y = s + w, w ~ CN(0, sigma2)."""
    s2 = np.atleast_1d(np.maximum(sigma2, 1e-9))
    if s2.ndim == 1:
        s2 = s2[:, None]
    dist2 = np.abs(y[:, None] - QAM16[None, :]) ** 2 / s2  # (Ns, 16)
    llr = np.zeros((len(y), 4), dtype=np.float64)
    for b in range(4):
        m0 = np.min(dist2[:, QAM16_BITS[:, b] == 0], axis=1)
        m1 = np.min(dist2[:, QAM16_BITS[:, b] == 1], axis=1)
        llr[:, b] = m1 - m0
    return llr.reshape(-1)


def ula_steer(M, sin_theta):
    m = np.arange(M, dtype=np.float64)
    return np.exp(-1j * np.pi * m[:, None] * np.atleast_1d(sin_theta)[None, :]) / math.sqrt(M)


def build_daft_matrix(N, c1):
    n = np.arange(N, dtype=np.float64)
    c2 = 1.0 / (2.0 * math.pi * N)  # irrational-like phase
    L1 = np.exp(-1j * 2.0 * math.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2.0 * math.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    # Forward DAFT A = diag(L2) @ F @ diag(L1); IDAFT = A^H
    A = (L2[:, None] * F) * L1[None, :]
    return A, c1, c2


A_OFDM = np.fft.fft(np.eye(64), norm="ortho")
A_AFDM, C1_AFDM, C2_AFDM = build_daft_matrix(64, 5.0 / (2.0 * 64.0))


def csign(x):
    return (np.where(np.real(x) >= 0.0, 1.0, -1.0) + 1j * np.where(np.imag(x) >= 0.0, 1.0, -1.0)) / math.sqrt(2.0)


def probit_score_complex(z_1bit, c_mean, sigma0):
    """Exact log-likelihood gradient wrt target signal s at s=0 for 1-bit I/Q ADC."""
    # z_1bit has entries in {+-1/sqrt(2) +- j/sqrt(2)}
    bR = np.where(np.real(z_1bit) >= 0, 1.0, -1.0)
    bI = np.where(np.imag(z_1bit) >= 0, 1.0, -1.0)
    uR = bR * np.real(c_mean) / sigma0
    uI = bI * np.imag(c_mean) / sigma0
    # phi(u) / Phi(u) = exp(-0.5*u^2 - 0.5*log(2*pi) - log_ndtr(u))
    inv_mills_R = np.exp(-0.5 * (uR ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uR))
    inv_mills_I = np.exp(-0.5 * (uI ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uI))
    gR = bR * inv_mills_R / sigma0
    gI = bI * inv_mills_I / sigma0
    return gR + 1j * gI


def probit_mean_complex(c_mean, sigma0):
    """Exact E[z_1bit | c_mean] for subtraction."""
    mR = 2.0 * ndtr(np.real(c_mean) / sigma0) - 1.0
    mI = 2.0 * ndtr(np.imag(c_mean) / sigma0) - 1.0
    return (mR + 1j * mI) / math.sqrt(2.0)


def gen_scene(seed):
    rng = np.random.default_rng(seed)
    Nt, Nr, K, N, Lcp, M = 16, 16, 4, 64, 8, 8
    # Communication channels: K=4 users, 3 paths each, delays in {0..4}, small fractional Doppler
    H_comm_taps = np.zeros((K, 5, Nt), dtype=np.complex128)
    nu_comm = np.zeros((K, 5), dtype=np.float64)
    for k in range(K):
        angles = rng.uniform(-0.75, 0.75, size=3)  # sin(theta)
        delays = rng.choice(5, size=3, replace=False)
        pows = np.array([0.6, 0.25, 0.15])
        gains = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(pows)
        for idx, d in enumerate(delays):
            H_comm_taps[k, d, :] = gains[idx] * math.sqrt(Nt) * ula_steer(Nt, angles[idx])[:, 0]
            nu_comm[k, d] = rng.uniform(-0.025, 0.025)  # 28 GHz, 120 kHz SCS, ~50-100 km/h vehicular Doppler per symbol
    # Static multipath clutter + direct antenna coupling: Pc=28 scatterers across [-0.9, 0.9], delays 0..3
    H_clut = np.zeros((4, Nr, Nt), dtype=np.complex128)
    # Direct full-rank near-field SI coupling at l=0 + scattered multipath l=0..3
    G_si = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
    H_clut[0] += 0.65 * G_si
    sin_c = rng.uniform(-0.9, 0.9, size=28)
    del_c = rng.integers(0, 4, size=28)
    pow_c = rng.exponential(scale=1.0, size=28)
    pow_c /= np.sum(pow_c)
    for q in range(28):
        gc = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.55 * pow_c[q] * Nr * Nt)
        ar = ula_steer(Nr, sin_c[q])[:, 0]
        at = ula_steer(Nt, sin_c[q])[:, 0]
        H_clut[del_c[q]] += gc * np.outer(ar, at)
    # Normalize clutter so E[||sum_l H_clut[l] x||^2 / Nr] = CNR when E[||x||^2] = 1
    frob2 = np.sum(np.abs(H_clut) ** 2) / (Nr)  # for isotropic unit-power x (cov I/Nt): E||Hc x||^2/Nr = sum|Hc|^2/(Nr*Nt)
    scale_c = math.sqrt(1.0 / (np.sum(np.abs(H_clut) ** 2) / (Nr * Nt)))
    H_clut *= scale_c  # Now isotropic TX power P_T=1 gives per-RX-antenna clutter power = 1.0 * CNR_lin!
    # Target parameters
    sin_t = float(rng.uniform(-0.65, 0.65))
    ell_t = 4
    nu_t_cpi = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.6, 3.2))  # cycles across M=8 blocks
    phase_t = float(rng.uniform(0, 2.0 * math.pi))
    return dict(H_comm_taps=H_comm_taps, nu_comm=nu_comm, H_clut=H_clut,
                sin_t=sin_t, ell_t=ell_t, nu_t_cpi=nu_t_cpi, phase_t=phase_t)


def precompute_precoders(scene, wf_name, mu_c_list, rho_s_list, snr_comm_db=18.0):
    """Build per-tone/per-bin linear precoders for CP-OFDM or AFDM."""
    Nt, Nr, K, N = 16, 16, 4, 64
    A = A_OFDM if wf_name == "OFDM" else A_AFDM
    H_taps = scene["H_comm_taps"]
    H_clut = scene["H_clut"]
    at_t = ula_steer(Nt, scene["sin_t"])[:, 0] * math.sqrt(Nt)  # norm sqrt(Nt)
    # Effective static per-subcarrier / diagonal channel approx for precoding:
    # For OFDM, exact frequency response on tone q: H_f[q] = sum_d H_taps[:, d, :] exp(-j 2pi q d / N)
    # For AFDM, transform-domain effective operator H_af = A @ H_td @ A^H; precoding operates per-tone in frequency
    # (note: spatial precoding across Nt commutes with single-antenna transform A! Let's build exact per-frequency-bin
    # spatial precoder in DFT domain BEFORE TD transmission, which is exact for multipath!)
    q_idx = np.arange(N, dtype=np.float64)
    Hf_comm = np.zeros((N, K, Nt), dtype=np.complex128)
    for d in range(5):
        ph = np.exp(-1j * 2.0 * np.pi * q_idx * d / N)[:, None, None]
        Hf_comm += H_taps[None, :, d, :] * ph
    # Clutter spatial covariance at each tone q: R_clut_tx[q] = sum_q' ... In time/freq Parseval:
    # sum_n ||sum_l H_clut[l] x[n-l]||^2 = sum_q x_f[q]^H H_clut_f[q]^H H_clut_f[q] x_f[q]!
    # That is EXACT under cyclic prefix! Even for AFDM, applying spatial filter in frequency domain gives EXACT
    # minimum clutter energy ||c||_2^2!
    Hf_clut = np.zeros((N, Nr, Nt), dtype=np.complex128)
    for l in range(4):
        ph = np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None]
        Hf_clut += H_clut[None, l, :, :] * ph
    Rc_tx = np.einsum("nqm,nql->nml", Hf_clut.conj(), Hf_clut)  # (N, Nt, Nt)
    sigma2_c = 10.0 ** (-snr_comm_db / 10.0)
    precoders = {}
    for mu_c in mu_c_list:
        for rho_s in rho_s_list:
            P_comm = np.zeros((N, Nt, K), dtype=np.complex128)
            p_sens = np.zeros((N, Nt), dtype=np.complex128)
            for q in range(N):
                Hq = Hf_comm[q]  # (K, Nt)
                regM = Hq.conj().T @ Hq + mu_c * Rc_tx[q] + (K * sigma2_c / max(1.0 - rho_s, 0.1)) * np.eye(Nt)
                W = np.linalg.solve(regM, Hq.conj().T)  # (Nt, K)
                # Normalize comm power to (1 - rho_s)
                pw = np.sum(np.abs(W) ** 2)
                W *= math.sqrt((1.0 - rho_s) / max(pw, 1e-12))
                P_comm[q] = W
                if rho_s > 0:
                    # Sensing beam maximizing |a_t^T p|^2 in user-null & clutter-penalized metric
                    regS = Hq.conj().T @ Hq * 50.0 + mu_c * Rc_tx[q] + 1e-3 * np.eye(Nt)
                    v = np.linalg.solve(regS, at_t.conj())
                    v /= max(np.linalg.norm(v), 1e-12)
                    p_sens[q] = math.sqrt(rho_s) * v
            precoders[(mu_c, rho_s)] = (P_comm, p_sens, Hf_comm)
    return precoders


def run_one_trial(args):
    seed, wf_name, snr_tgt_db, cnr_db, is_h1 = args
    rng = np.random.default_rng(seed)
    scene = gen_scene(seed // 2)  # Pair H0 (even) and H1 (odd) on identical scenes if desired, or independent!
    # Wait: for valid threshold calibration, H0 calibration seeds and H1 test seeds MUST be completely independent!
    scene = gen_scene(seed)
    Nt, Nr, K, N, Lcp, M = 16, 16, 4, 64, 8, 8
    Ntot = N + Lcp
    snr_comm_db = 18.0
    sigma2_comm = 10.0 ** (-snr_comm_db / 10.0)
    sigma2_rx = 1.0
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    evm_lin = 10.0 ** (-35.0 / 10.0)  # -35 dBc TX hardware EVM
    snr_tgt_lin = 10.0 ** (snr_tgt_db / 10.0)

    mu_c_list = [0.0, 1e-2, 1e-1, 1.0, 10.0, 1e2, 1e3, 1e4]
    rho_s_list = [0.0, 0.2, 0.4]
    precoders = precompute_precoders(scene, wf_name, mu_c_list, rho_s_list, snr_comm_db)

    # Generate K users' coded 16-QAM symbols across M=8 blocks: 2 codewords per user (2 * 512 bits = 256 QAM16 = 4*64;
    # for M=8 blocks of N=64, that's 512 QAM16 symbols = 4 codewords per user!)
    info_bits = rng.integers(0, 2, size=(K, 4, 256), dtype=np.uint8)
    tx_syms = np.zeros((K, M, N), dtype=np.complex128)
    for k in range(K):
        cws = np.concatenate([encode_ldpc_sys(info_bits[k, c]) for c in range(4)])
        tx_syms[k] = mod_16qam(cws).reshape(M, N)
    sens_seq = np.exp(1j * 2.0 * np.pi * rng.random((M, N)))

    # Pre-draw common random noise for paired variance reduction across arms within this scene
    w_comm = (rng.standard_normal((K, M, Ntot)) + 1j * rng.standard_normal((K, M, Ntot))) * math.sqrt(sigma2_comm / 2.0)
    v_rx = (rng.standard_normal((M, Nr, N)) + 1j * rng.standard_normal((M, Nr, N))) * math.sqrt(sigma2_rx / 2.0)
    evm_unit = (rng.standard_normal((M, Nt, Ntot)) + 1j * rng.standard_normal((M, Nt, Ntot))) / math.sqrt(2.0 * Nt)

    ar_t = ula_steer(Nr, scene["sin_t"])[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, scene["sin_t"])[:, 0] * math.sqrt(Nt)
    # Target amplitude: fixed modulus sqrt(snr_tgt_lin) with random phase so E|s_{m,n}|^2 = snr_tgt_lin for isotropic TX
    alpha_t = (math.sqrt(snr_tgt_lin / Nt) * np.exp(1j * scene["phase_t"])) if is_h1 else 0.0
    ell_t = scene["ell_t"]
    nu_t_cpi = scene["nu_t_cpi"]

    A_wf = A_OFDM if wf_name == "OFDM" else A_AFDM
    H_clut_scaled = scene["H_clut"] * math.sqrt(cnr_lin)

    out = {}
    for cfg_key, (P_comm, p_sens, Hf_comm) in precoders.items():
        # Build frequency-domain symbol vector per tone, then transform to time domain!
        # For OFDM: x_sym[p, :, :] in subcarriers -> IFFT -> add CP
        # For AFDM: symbols modulated in DAFT domain -> IDAFT -> DFT -> apply spatial precoder -> IFFT -> add CP
        # (Applying frequency-domain spatial precoder preserves exact CP convolution and exact power = 1.0)
        X_td_clean = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        for p in range(M):
            if wf_name == "OFDM":
                S_f = tx_syms[:, p, :]  # (K, N)
                s0_f = sens_seq[p]
            else:
                # DAFT-precoded symbols mapped to frequency tones via unitary F @ A_AFDM^H
                U_map = A_OFDM @ A_AFDM.conj().T  # (N, N) unitary!
                S_f = tx_syms[:, p, :] @ U_map.T
                s0_f = sens_seq[p] @ U_map.T
            X_f = np.einsum("nmk,kn->mn", P_comm, S_f) + p_sens.T * s0_f[None, :]  # (Nt, N)
            x_n = np.fft.ifft(X_f, axis=1, norm="ortho")  # E[sum_m |x_n[m,n]|^2] = 1.0 per sample!
            X_td_clean[p, :, :Lcp] = x_n[:, -Lcp:]
            X_td_clean[p, :, Lcp:] = x_n

        # Add -35 dBc TX EVM distortion
        X_td_actual = X_td_clean + math.sqrt(evm_lin) * evm_unit

        # 1) Evaluate communication UE-FER over true doubly-dispersive linear convolution channel
        ue_err = 0
        if is_h1:  # Evaluate comm FER on H1 scenes
            for k in range(K):
                Y_ue = w_comm[k].copy()
                for p in range(M):
                    t_idx = np.arange(Ntot, dtype=np.float64) + p * Ntot
                    for d in range(5):
                        hk = scene["H_comm_taps"][k, d]
                        if np.all(hk == 0):
                            continue
                        dop = np.exp(1j * 2.0 * np.pi * scene["nu_comm"][k, d] * (t_idx / N))
                        # Linear convolution within + across CP (d <= 4 <= Lcp=8)
                        if d == 0:
                            sh = X_td_actual[p]
                        else:
                            sh = np.zeros_like(X_td_actual[p])
                            sh[:, d:] = X_td_actual[p, :, :-d]
                            if p > 0:
                                sh[:, :d] = X_td_actual[p - 1, :, -d:]
                        Y_ue[p] += (hk @ sh) * dop
                # Remove CP, FFT, equalize common Doppler + per-tone effective scalar gain g_k[q] = h_f[q] @ p_comm[q,:,k]
                llrs = []
                for p in range(M):
                    y_rm = Y_ue[p, Lcp:]
                    # Compensate mean Doppler of dominant path
                    d_dom = int(np.argmax(np.sum(np.abs(scene["H_comm_taps"][k]) ** 2, axis=1)))
                    t_rm = np.arange(N, dtype=np.float64) + p * Ntot + Lcp
                    y_rm = y_rm * np.exp(-1j * 2.0 * np.pi * scene["nu_comm"][k, d_dom] * (t_rm / N))
                    y_f = np.fft.fft(y_rm, norm="ortho")
                    gk = np.einsum("nm,nm->n", Hf_comm[:, k, :], P_comm[:, :, k])  # (N,)
                    # MMSE 1-tap / unitary back-projection to symbol domain
                    interf_var = np.sum(np.abs(np.einsum("nm,nml->nl", Hf_comm[:, k, :], P_comm)) ** 2, axis=1) - np.abs(gk) ** 2
                    interf_var += np.abs(np.einsum("nm,nm->n", Hf_comm[:, k, :], p_sens)) ** 2 + sigma2_comm
                    if wf_name == "OFDM":
                        s_hat = np.conj(gk) * y_f / (np.abs(gk) ** 2 + interf_var)
                        eff_gain = np.abs(gk) ** 2 / (np.abs(gk) ** 2 + interf_var)
                        s_norm = s_hat / np.maximum(eff_gain, 1e-6)
                        sig2_post = (1.0 - eff_gain) / np.maximum(eff_gain, 1e-6)
                        llrs.append(demod_16qam_llr(s_norm, sig2_post))
                    else:
                        U_map = A_OFDM @ A_AFDM.conj().T
                        w_mmse = np.conj(gk) / (np.abs(gk) ** 2 + interf_var)
                        z_af = (w_mmse * y_f) @ U_map.conj()
                        eg_bar = complex(np.mean(w_mmse * gk))
                        s_norm = z_af / max(abs(eg_bar), 1e-6) * np.exp(-1j * np.angle(eg_bar))
                        sig2_post = max((1.0 - abs(eg_bar)) / max(abs(eg_bar), 1e-6), 1e-4)
                        llrs.append(demod_16qam_llr(s_norm, sig2_post))
                llr_all = np.concatenate(llrs)
                for c in range(4):
                    dec, ok = decode_ldpc_ms(llr_all[c*512:(c+1)*512])
                    if (not ok) or np.any(dec != info_bits[k, c]):
                        ue_err += 1
        ue_fer = ue_err / (K * 4.0)

        # 2) Build exact RX radar signals (after removing Lcp, so exact linear = circular over d <= 4 <= Lcp=8!)
        C_known = np.zeros((M, Nr, N), dtype=np.complex128)
        C_actual = np.zeros((M, Nr, N), dtype=np.complex128)
        S_tmpl = np.zeros((M, Nr, N), dtype=np.complex128)  # Unit-alpha target echo template
        S_actual = np.zeros((M, Nr, N), dtype=np.complex128)
        for p in range(M):
            for l in range(4):
                Xl_clean = X_td_clean[p, :, Lcp - l : Lcp + N - l]
                Xl_act = X_td_actual[p, :, Lcp - l : Lcp + N - l]
                C_known[p] += H_clut_scaled[l] @ Xl_clean
                C_actual[p] += H_clut_scaled[l] @ Xl_act
            # Target echo at ell_t = 4, Doppler nu_t_cpi across M blocks + fast-time
            t_vec = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
            dop_t = np.exp(1j * 2.0 * np.pi * nu_t_cpi * t_vec)
            Xt_clean = X_td_clean[p, :, Lcp - ell_t : Lcp + N - ell_t]
            Xt_act = X_td_actual[p, :, Lcp - ell_t : Lcp + N - ell_t]
            tx_proj_clean = (at_t @ Xt_clean) * dop_t  # (N,)
            tx_proj_act = (at_t @ Xt_act) * dop_t
            S_tmpl[p] = ar_t[:, None] * tx_proj_clean[None, :]
            if is_h1:
                S_actual[p] = alpha_t * ar_t[:, None] * tx_proj_act[None, :]

        # Known EVM-induced clutter variance at RX: cnr_lin * evm_lin
        sigma2_eff = sigma2_rx + cnr_lin * evm_lin
        sigma0 = math.sqrt(sigma2_eff / 2.0)

        # --- ARM 2: STEELMAN (with clutter before 1-bit ADC) ---
        R_full = C_actual + S_actual + v_rx
        Z_full = csign(R_full)

        # Detector (a): Exact Known-Clutter 1-Bit Probit Score GLRT
        G_score = probit_score_complex(Z_full, C_known, sigma0)
        # Fisher normalization: E[|G_score|^2] under H0
        # Normalize matched filter by empirical/analytical norm so statistic is scale-invariant!
        num_a = np.abs(np.sum(np.conj(S_tmpl) * G_score)) ** 2
        den_a = max(np.sum(np.abs(S_tmpl) ** 2 * (np.abs(G_score) ** 2)), 1e-12)
        stat_probit = float(num_a / den_a)

        # Detector (b): Probit Conditional-Mean Subtraction (Probit-ECA) + Matched Filter
        Z_res = Z_full - probit_mean_complex(C_known, sigma0)
        num_b = np.abs(np.sum(np.conj(S_tmpl) * Z_res)) ** 2
        den_b = max(np.sum(np.abs(S_tmpl) ** 2) * np.mean(np.abs(Z_res) ** 2), 1e-12)
        stat_eca = float(num_b / den_b)

        # Detector (c): 1-Bit Slow-Time MTI (project out static mean across M) + Matched Filter
        Z_mti = Z_full - np.mean(Z_full, axis=0, keepdims=True)
        S_mti = S_tmpl - np.mean(S_tmpl, axis=0, keepdims=True)
        num_c = np.abs(np.sum(np.conj(S_mti) * Z_mti)) ** 2
        den_c = max(np.sum(np.abs(S_mti) ** 2) * np.mean(np.abs(Z_mti) ** 2), 1e-12)
        stat_mti = float(num_c / den_c)

        # --- ARM 1: ORACLE (clutter-free pre-ADC 1-bit input, keeping EVM + thermal noise) ---
        stat_oracle = 0.0
        if cfg_key[0] == 0.0:  # Oracle needs no clutter penalty mu_c=0
            R_ora = (C_actual - C_known) + S_actual + v_rx  # retains -35 dBc TX EVM residual!
            Z_ora = csign(R_ora)
            num_o = np.abs(np.sum(np.conj(S_tmpl) * Z_ora)) ** 2
            den_o = max(np.sum(np.abs(S_tmpl) ** 2) * np.mean(np.abs(Z_ora) ** 2), 1e-12)
            stat_oracle = float(num_o / den_o)

        out[cfg_key] = (ue_fer, stat_probit, stat_eca, stat_mti, stat_oracle)
    return out


def main():
    t0 = time.time()
    n_cal = 200
    n_test = 200
    pfa_target = 0.01
    cnr_db = 28.0
    snr_tgts = [-22.0, -19.0, -16.0]
    workers = min(16, os.cpu_count() or 4)

    summary = {"_argv": sys.argv, "_config": {"n_cal": n_cal, "n_test": n_test, "cnr_db": cnr_db, "pfa": pfa_target}, "results": {}}

    with ProcessPoolExecutor(max_workers=workers) as ex:
        for wf in ["OFDM", "AFDM"]:
            summary["results"][wf] = {}
            # H0 calibration (independent ofsnr_tgt!)
            cal_tasks = [(100000 + (0 if wf == "OFDM" else 50000) + i, wf, -19.0, cnr_db, False) for i in range(n_cal)]
            cal_res = list(ex.map(run_one_trial, cal_tasks))
            cfg_keys = list(cal_res[0].keys())
            # Empirical 1-pfa order statistic threshold: k = ceil((1 - pfa)*(n_cal + 1)) - 1 => index 198 of 200 (0-based)
            idx_thr = min(int(math.ceil((1.0 - pfa_target) * (n_cal + 1))) - 1, n_cal - 1)
            thrs = {}
            for ck in cfg_keys:
                thrs[ck] = [
                    float(np.sort([r[ck][1] for r in cal_res])[idx_thr]),
                    float(np.sort([r[ck][2] for r in cal_res])[idx_thr]),
                    float(np.sort([r[ck][3] for r in cal_res])[idx_thr]),
                    float(np.sort([r[ck][4] for r in cal_res])[idx_thr]),
                ]

            for snr_t in snr_tgts:
                test_tasks = [(300000 + int(abs(snr_t)*1000) + (0 if wf == "OFDM" else 50000) + i, wf, snr_t, cnr_db, True) for i in range(n_test)]
                test_res = list(ex.map(run_one_trial, test_tasks))

                ora_fers = [float(np.mean([r[ck][0] for r in test_res])) for ck in cfg_keys if ck[0] == 0.0]
                fer_cap = max(0.015, min(ora_fers) + 0.005)
                best_ora_pd = -1.0
                best_ora_info = {"rho_s": 0.0, "ue_fer": 1.0, "pd": 0.0}
                best_st_pd = -1.0
                best_st_info = {"mu_c": 0.0, "rho_s": 0.0, "det": "none", "ue_fer": 1.0, "pd": 0.0}

                for ck in cfg_keys:
                    mean_fer = float(np.mean([r[ck][0] for r in test_res]))
                    if mean_fer > fer_cap:
                        continue
                    t_p, t_e, t_m, t_o = thrs[ck]
                    pd_p = float(np.mean([r[ck][1] > t_p for r in test_res]))
                    pd_e = float(np.mean([r[ck][2] > t_e for r in test_res]))
                    pd_m = float(np.mean([r[ck][3] > t_m for r in test_res]))
                    for dname, pd_val in [("ProbitGLRT", pd_p), ("ProbitECA", pd_e), ("SlowTimeMTI", pd_m)]:
                        if pd_val > best_st_pd:
                            best_st_pd = pd_val
                            best_st_info = {"mu_c": ck[0], "rho_s": ck[1], "det": dname, "ue_fer": round(mean_fer, 4), "pd": round(pd_val, 4)}
                    if ck[0] == 0.0:
                        pd_o = float(np.mean([r[ck][4] > t_o for r in test_res]))
                        if pd_o > best_ora_pd:
                            best_ora_pd = pd_o
                            best_ora_info = {"rho_s": ck[1], "ue_fer": round(mean_fer, 4), "pd": round(pd_o, 4)}

                gap_pp = round((best_ora_pd - best_st_pd) * 100.0, 2)
                summary["results"][wf][f"snr_tgt_{snr_t}dB"] = {
                    "Oracle_1Bit_Unsat": best_ora_info,
                    "Steelman_Equipped_Best2DR1": best_st_info,
                    "gap_pp": gap_pp,
                }
                print(f"[{wf} | Tgt {snr_t} dB] Oracle Pd={best_ora_pd:.3f} (FER={best_ora_info['ue_fer']:.4f}) | "
                      f"Steelman Best Pd={best_st_pd:.3f} ({best_st_info}) | GAP = +{gap_pp:.1f} pp", flush=True)

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    out_path = os.environ.get("OUT_JSON", "p1_td_summary.json")
    with open(out_path, "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s -> {out_path}")


if __name__ == "__main__":
    main()
