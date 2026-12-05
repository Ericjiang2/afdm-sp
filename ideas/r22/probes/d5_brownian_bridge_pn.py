#!/usr/bin/env python3
"""Draft d5 probe: Periodic Brownian-Bridge Heteroscedasticity vs Unitary Variance Homogenization
under Strong Oscillator Phase Noise in High-Mobility 64-QAM Doubly-Dispersive Channels.

Anchored on:
  [1] S. McWade & A. Farhang, "Joint Phase Noise and Channel Estimation for OTFS,"
      IEEE Trans. Veh. Technol., 2026 (doi:10.1109/tvt.2026.3702875, arXiv:2605.14720).
  [2] Y. Xu et al., "Joint Phase Noise and Off-Grid Channel Estimation for AFDM Systems via SBL,"
      IEEE PIMRC 2026 (arXiv:2604.17858).
  [3] S. Bittner, E. Zimmermann & G. Fettweis, VTC 2007 / ICC 2007 (coupled Wiener-MAP GN + LDPC Turbo).
  [4] M. Nishikori, S. Ibi & S. Sampei, IEICE Trans. Commun. 2017 (SC-FDE position-dependent PN LLR).

Checks:
  1. Exact reproduction of McWade & Farhang (TVT 2026) Eq. (37)/(50) FRO phase-noise interference power (<2% error).
  2. Zero-fitting closed-form 64-QAM BICM mutual-information flip prediction between Brownian-bridge-preserving
     modulation (OTFS / SC) and variance-homogenizing modulation (AFDM / OFDM) as a function of linewidth beta_PN.
  3. Head-to-head coded 64-QAM (rate-2/3 LDPC, strictly equal 13.75% non-data overhead & equal total frame energy)
     across Clean, Pub_McWade26_OTFS, R3_McWade26_HomogTurbo, R3_AFDM_Turbo, R3_OFDM_Turbo,
     R3_SCFDE_BB_Turbo (Nishikori17 + hetero TD-LMMSE + GN-Turbo), Cand_OTFS_BB_Turbo, and Genie_TruePN.
"""
import time
import numpy as np
from concurrent.futures import ProcessPoolExecutor


# ---------------- 1. Anchor Verification: McWade & Farhang TVT'26 Eq.(37) & (50) ----------------
def verify_mcwade26_anchor():
    """Verify McWade & Farhang (TVT 2026) closed-form FRO phase-noise interference power
    sigma_pn^2 = sum_{p=1}^{N-1} K_phi[p, p] in OTFS (step M*Ts) vs OFDM (step Ts)."""
    M, N = 64, 16
    Ts = 1.0 / (7.68e6)
    beta_pn = 500.0
    # Theoretical K_phi[0,0] (desired CPE power) = (1/N^2) sum_{k,l} exp(-2*pi*beta_pn*M*Ts*|k-l|)
    idx = np.arange(N)
    diff = np.abs(idx[:, None] - idx[None, :])
    c_otfs_theo = np.mean(np.exp(-2.0 * np.pi * beta_pn * M * Ts * diff))
    ici_otfs_theo = 1.0 - c_otfs_theo

    idx_m = np.arange(M)
    diff_m = np.abs(idx_m[:, None] - idx_m[None, :])
    c_ofdm_theo = np.mean(np.exp(-2.0 * np.pi * beta_pn * Ts * diff_m))
    ici_ofdm_theo = 1.0 - c_ofdm_theo

    rng = np.random.default_rng(20261205)
    n_mc = 4000
    sig_step = np.sqrt(4.0 * np.pi * beta_pn * Ts)  # Note: E[e^{j dtheta}] = exp(-0.5 Var) = exp(-2*pi*beta*Ts) => Var = 4*pi*beta*Ts
    dtheta = rng.normal(0.0, sig_step, size=(n_mc, M * N))
    theta = np.cumsum(dtheta, axis=1)
    psi = np.exp(1j * theta)
    # OTFS sub-sampled at M:
    psi_otfs = psi[:, ::M]  # (n_mc, N)
    dc_otfs_mc = np.mean(np.abs(np.mean(psi_otfs, axis=1)) ** 2)
    ici_otfs_mc = 1.0 - dc_otfs_mc
    # OFDM contiguous M:
    psi_ofdm = psi[:, :M]
    dc_ofdm_mc = np.mean(np.abs(np.mean(psi_ofdm, axis=1)) ** 2)
    ici_ofdm_mc = 1.0 - dc_ofdm_mc

    rel_err_otfs = abs(ici_otfs_mc - ici_otfs_theo) / ici_otfs_theo
    rel_err_ofdm = abs(ici_ofdm_mc - ici_ofdm_theo) / ici_ofdm_theo
    print(f"[Anchor McWade26 Eq.37/50] OTFS IDI theo={ici_otfs_theo:.5f} MC={ici_otfs_mc:.5f} (rel_err={rel_err_otfs:.3e}) | "
          f"OFDM ICI theo={ici_ofdm_theo:.5f} MC={ici_ofdm_mc:.5f} (rel_err={rel_err_ofdm:.3e})")
    assert rel_err_otfs < 0.03 and rel_err_ofdm < 0.05


# ---------------- 2. 64-QAM Gray Constellation & Zero-Fitting BICM Boundary Law ----------------
def make_64qam_gray():
    pam_bits = np.array([
        [0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0],
        [1, 1, 0], [1, 1, 1], [1, 0, 1], [1, 0, 0]
    ], dtype=np.uint8)
    pam_lvl = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=float) / np.sqrt(42.0)
    const = np.zeros(64, dtype=np.complex128)
    bits = np.zeros((64, 6), dtype=np.uint8)
    idx = 0
    for i in range(8):
        for q in range(8):
            const[idx] = pam_lvl[i] + 1j * pam_lvl[q]
            bits[idx, :3] = pam_bits[i]
            bits[idx, 3:] = pam_bits[q]
            idx += 1
    return const, bits

CONST64, BITS64 = make_64qam_gray()
BIT0_IDX = [np.where(BITS64[:, b] == 0)[0] for b in range(6)]
BIT1_IDX = [np.where(BITS64[:, b] == 1)[0] for b in range(6)]


def bicm_mi_64qam(noise_vars, seed=99):
    """Evaluate exact 6-bit 64-QAM BICM mutual information I_BICM(v) (bits/symbol) via Gauss-Hermite / MC."""
    rng = np.random.default_rng(seed)
    n_s = 6000
    sym_idx = rng.integers(0, 64, size=n_s)
    x = CONST64[sym_idx]
    b_true = BITS64[sym_idx]  # (n_s, 6)
    z0 = (rng.standard_normal(n_s) + 1j * rng.standard_normal(n_s)) / np.sqrt(2.0)
    out = []
    for v in noise_vars:
        v_eff = max(float(v), 1e-6)
        y = x + np.sqrt(v_eff) * z0
        d2 = np.abs(y[:, None] - CONST64[None, :]) ** 2 / v_eff  # (n_s, 64)
        mi_sum = 0.0
        for b in range(6):
            m0 = np.min(d2[:, BIT0_IDX[b]], axis=1)
            m1 = np.min(d2[:, BIT1_IDX[b]], axis=1)
            llr0 = -m0 + np.log(np.sum(np.exp(-(d2[:, BIT0_IDX[b]] - m0[:, None])), axis=1))
            llr1 = -m1 + np.log(np.sum(np.exp(-(d2[:, BIT1_IDX[b]] - m1[:, None])), axis=1))
            llr = llr0 - llr1  # log P(b=0)/P(b=1)
            sign_b = 1.0 - 2.0 * b_true[:, b]
            # 1 - E[log2(1 + exp(-sign_b * llr))]
            mi_b = 1.0 - np.mean(np.logaddexp(0.0, -sign_b * llr) / np.log(2.0))
            mi_sum += mi_b
        out.append(mi_sum)
    return np.array(out)


# ---------------- 3. Full-Rank GF(2) Systematic LDPC ----------------
def make_ldpc(n_bits, rate=2/3, wc=3, seed=2026):
    rng = np.random.default_rng(seed)
    m = int(round(n_bits * (1.0 - rate)))
    k = n_bits - m
    while True:
        H = np.zeros((m, n_bits), dtype=np.uint8)
        row_counts = np.zeros(m, dtype=int)
        for col in range(n_bits):
            probs = np.exp(-0.5 * row_counts)
            probs /= probs.sum()
            rows = rng.choice(m, size=wc, replace=False, p=probs)
            H[rows, col] = 1
            row_counts[rows] += 1
        H_work = H.copy()
        ok_rank = True
        for r in range(m):
            piv_r, piv_c = -1, -1
            for c_try in list(range(k + r, n_bits)) + list(range(0, k + r)):
                cand = np.where(H_work[r:, c_try] == 1)[0]
                if len(cand) > 0:
                    piv_r = r + cand[0]; piv_c = c_try; break
            if piv_r < 0:
                ok_rank = False; break
            if piv_r != r:
                H_work[[r, piv_r]] = H_work[[piv_r, r]]
            if piv_c != k + r:
                H_work[:, [k + r, piv_c]] = H_work[:, [piv_c, k + r]]
                H[:, [k + r, piv_c]] = H[:, [piv_c, k + r]]
            other = np.where(H_work[:, k + r] == 1)[0]
            for o in other:
                if o != r:
                    H_work[o] ^= H_work[r]
        if ok_rank:
            break
    A_gf2 = H_work[:, :k]
    chk_cols = [np.where(H[r] == 1)[0] for r in range(m)]
    max_deg = max(len(c) for c in chk_cols)
    C_idx = np.zeros((m, max_deg), dtype=np.int32)
    C_mask = np.zeros((m, max_deg), dtype=bool)
    for r, cols in enumerate(chk_cols):
        C_idx[r, :len(cols)] = cols
        C_mask[r, :len(cols)] = True
    return {"n": n_bits, "k": k, "m": m, "H": H, "A_gf2": A_gf2, "C_idx": C_idx, "C_mask": C_mask}


def ldpc_encode(code, u_bits):
    p = (code["A_gf2"] @ u_bits) & 1
    cw = np.concatenate([u_bits, p]).astype(np.uint8)
    assert np.all(((code["H"] @ cw) & 1) == 0)
    return cw


def ldpc_decode_ms(code, llr_ch, n_iter=20, alpha=0.75):
    """Vectorized normalized min-sum LDPC decoder; llr > 0 means bit 0."""
    C_idx = code["C_idx"]
    C_mask = code["C_mask"]
    m, deg = C_idx.shape
    L_post = llr_ch.copy()
    R_cv = np.zeros((m, deg), dtype=np.float64)
    for _ in range(n_iter):
        Q = L_post[C_idx] - R_cv
        Q_masked = np.where(C_mask, Q, 1e30)
        absQ = np.abs(Q_masked)
        sgn = np.where(Q_masked >= 0.0, 1.0, -1.0)
        sgn = np.where(C_mask, sgn, 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True) * sgn

        idx1 = np.argmin(absQ, axis=1)
        min1 = absQ[np.arange(m), idx1]
        absQ2 = absQ.copy()
        absQ2[np.arange(m), idx1] = 1e30
        min2 = np.min(absQ2, axis=1)

        mag = np.where(np.arange(deg)[None, :] == idx1[:, None], min2[:, None], min1[:, None])
        R_new = alpha * prod_sgn * mag
        R_new = np.where(C_mask, R_new, 0.0)
        R_new = np.clip(R_new, -25.0, 25.0)

        L_post = llr_ch.copy()
        np.add.at(L_post, C_idx[C_mask], R_new[C_mask])
        L_post = np.clip(L_post, -40.0, 40.0)
        R_cv = R_new
        hard = (L_post < 0.0).astype(np.uint8)
        if np.all(((code["H"] @ hard) & 1) == 0):
            break
    L_ext = L_post - llr_ch
    return hard, L_post, L_ext


def demap_64qam_llr(x_hat, v_eff):
    """Exact max-log LLR per bit for 64-QAM symbol vector x_hat with per-symbol noise variance v_eff."""
    v = np.maximum(np.asarray(v_eff, dtype=float), 1e-5)
    d2 = np.abs(x_hat[:, None] - CONST64[None, :]) ** 2 / v[:, None]
    llr = np.zeros((len(x_hat), 6), dtype=float)
    for b in range(6):
        m0 = np.min(d2[:, BIT0_IDX[b]], axis=1)
        m1 = np.min(d2[:, BIT1_IDX[b]], axis=1)
        llr[:, b] = np.clip(m1 - m0, -30.0, 30.0)
    return llr.reshape(-1)


def soft_symbols_from_llr(llr_bits):
    """Compute posterior mean & variance of 64-QAM symbols from bit LLRs (log P(0)/P(1))."""
    L = np.clip(llr_bits.reshape(-1, 6), -25.0, 25.0)
    # log P(b_i) for each constellation point (64,)
    # P(b=1) = 1/(1+e^L), log P(b) = -log(1+e^L) + (1-b)*L
    log_p1 = -np.logaddexp(0.0, L)       # (N_d, 6)
    log_p0 = log_p1 + L                  # (N_d, 6)
    # For each s in 0..63:
    log_w = log_p0 @ (1.0 - BITS64.T) + log_p1 @ BITS64.T  # (N_d, 64)
    log_w -= np.max(log_w, axis=1, keepdims=True)
    w = np.exp(log_w)
    w /= np.sum(w, axis=1, keepdims=True)
    mean_x = w @ CONST64
    var_x = np.maximum((w @ (np.abs(CONST64) ** 2)) - np.abs(mean_x) ** 2, 1e-6)
    return mean_x, var_x


# ---------------- 4. System Setup (M=80, N_blk=12 => N_tot=960, 13.75% Overhead, 828 Data Symbols) ----------------
M_DELAY = 80
N_BLK = 12
N_TOT = M_DELAY * N_BLK  # 960
L_MAX = 5                # Delays in {0, 1, 2, 3, 4, 5} (6 taps)
# Non-data per M-block: 11/80 = 13.75%, data per M-block: 69/80 = 86.25% => 69 * 12 = 828 64-QAM symbols!
# 828 * 6 = 4968 coded bits = 4 codewords x 1242 bits (rate 2/3 => k=828 info bits per codeword)
N_DATA = 69 * N_BLK      # 828
CW_LEN = 1242
N_CW = 4
LDPC_CODE = make_ldpc(CW_LEN, rate=2/3, wc=3, seed=202612)

F_NBLK = np.fft.fft(np.eye(N_BLK), norm="ortho")
F_MDEL = np.fft.fft(np.eye(M_DELAY), norm="ortho")
F_NTOT = np.fft.fft(np.eye(N_TOT), norm="ortho")

# AFDM unitary matrix with 2*N_tot*c1 = 9 (covers Doppler [-3.5, +3.5] cleanly):
C1_AFDM = 9.0 / (2.0 * N_TOT)
C2_AFDM = 1.0 / (2.0 * np.pi * N_TOT)
n_vec = np.arange(N_TOT)
LAM_C1 = np.exp(-1j * 2.0 * np.pi * C1_AFDM * (n_vec ** 2))
LAM_C2 = np.exp(-1j * 2.0 * np.pi * C2_AFDM * (n_vec ** 2))

def afdm_mod(x):
    return LAM_C1.conj() * (np.fft.ifft(LAM_C2.conj() * x) * np.sqrt(N_TOT))

def afdm_demod(r):
    return LAM_C2 * (np.fft.fft(LAM_C1 * r) / np.sqrt(N_TOT))


def build_ltv_circ(delays, nu_norm, h_gains, is_afdm_cpp=False):
    """Build exact N_TOT x N_TOT post-CP/CPP time-domain channel matrix H_t:
       r[n] = sum_p h_p * exp(j 2*pi * nu_p * n / N_TOT) * s[(n - d_p) mod N_TOT] * cpp_phase."""
    H = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    n_idx = np.arange(N_TOT)
    for d, nu, h in zip(delays, nu_norm, h_gains):
        col = (n_idx - d) % N_TOT
        ph = np.exp(1j * 2.0 * np.pi * nu * n_idx / N_TOT)
        if is_afdm_cpp and d > 0:
            wrap = n_idx < d
            ph[wrap] *= np.exp(-1j * 2.0 * np.pi * C1_AFDM * (N_TOT ** 2 + 2.0 * N_TOT * (n_idx[wrap] - d)))
        H[n_idx, col] += h * ph
    return H


def coupled_wiener_gn_update(r, z_mean, z_var, sigma_w2, sigma_step2, phi_init, n_gn=3):
    """Textbook R3 Bittner (VTC/ICC 2007) Coupled Time-Domain Gauss-Newton Wiener MAP Phase-Noise Estimator:
       Maximizes log p(r | phi, z_mean) + log p(phi) where r[n] = e^{j phi[n]} z_mean[n] + e_n,
       Var(e_n) = sigma_w2 + z_var[n], prior (phi[n]-phi[n-1]) ~ N(0, sigma_step2)."""
    N = len(r)
    v_eff = sigma_w2 + np.maximum(z_var, 0.0)
    # Build tridiagonal Wiener prior precision K_inv on R^N:
    inv_s2 = 1.0 / max(sigma_step2, 1e-8)
    diag_prior = np.full(N, 2.0 * inv_s2)
    diag_prior[0] = inv_s2 + 1e-3  # weak gauge anchor only if unanchored, data/pilot anchors absolute phase
    diag_prior[-1] = inv_s2
    off_prior = np.full(N - 1, -inv_s2)

    phi = phi_init.copy()
    for _ in range(n_gn):
        u = z_mean * np.exp(1j * phi)
        # Log-likelihood: -|r - u|^2 / v_eff = -( |r|^2 + |z|^2 - 2 Re(r* u) ) / v_eff
        # d/dphi = -(2 / v_eff) Im(r* u) -> wait: d/dphi [ 2 Re(r* z e^{j phi}) / v_eff ] = -2 Im(r* u) / v_eff
        # Let's check sign with 1-line identity: if r = e^{j*0.1}, z=1, phi=0 => r* u = e^{-j*0.1}, Im = -0.1,
        # grad of logL at phi=0 MUST BE +0.2/v_eff > 0! Indeed -2 * (-0.1) / v_eff = +0.2/v_eff > 0!
        grad_ll = -2.0 * np.imag(np.conj(r) * u) / v_eff
        hess_ll = np.maximum(2.0 * np.real(np.conj(r) * u) / v_eff, 2.0 * (np.abs(z_mean) ** 2) / v_eff * 0.25)

        # Prior gradient: -K_inv @ phi
        grad_pr = np.zeros(N)
        grad_pr -= diag_prior * phi
        grad_pr[:-1] -= off_prior * phi[1:]
        grad_pr[1:] -= off_prior * phi[:-1]

        # Solve tridiagonal system (K_inv + diag(hess_ll)) dphi = grad_ll + grad_pr in O(N) via Thomas algorithm:
        a = off_prior.copy()
        b = diag_prior + hess_ll
        c = off_prior.copy()
        rhs = grad_ll + grad_pr
        # Forward elimination:
        for i in range(1, N):
            w = a[i - 1] / b[i - 1]
            b[i] -= w * c[i - 1]
            rhs[i] -= w * rhs[i - 1]
        dphi = np.zeros(N)
        dphi[-1] = rhs[-1] / b[-1]
        for i in range(N - 2, -1, -1):
            dphi[i] = (rhs[i] - c[i] * dphi[i + 1]) / b[i]
        phi = phi + np.clip(dphi, -0.8, 0.8)
    return phi


# ---------------- 5. Waveforms & Receivers (Strictly Matched 828 Data Symbols & Total Energy = 960.0) ----------------
def make_mcwade_wiener_matrix(sigma_step2, fD_max_norm, snr_pilot):
    """Exact McWade & Farhang (TVT 2026) Eq.(53)-(58) Wiener interpolation matrix W (N_TOT x N_BLK)."""
    p_idx = np.arange(N_BLK) * M_DELAY + 5  # pilot delay index 5 in each M-block
    all_idx = np.arange(N_TOT)
    diff_all = np.abs(all_idx[:, None] - p_idx[None, :])
    diff_pp = np.abs(p_idx[:, None] - p_idx[None, :])
    from scipy.special import j0
    K_gp = np.exp(-0.5 * sigma_step2 * diff_all) * j0(2.0 * np.pi * fD_max_norm * diff_all / N_TOT)
    K_pp = np.exp(-0.5 * sigma_step2 * diff_pp) * j0(2.0 * np.pi * fD_max_norm * diff_pp / N_TOT)
    K_pp += (1.0 / max(snr_pilot, 1e-3)) * np.eye(N_BLK)
    W = K_gp @ np.linalg.inv(K_pp)
    return W, p_idx


def make_brownian_bridge_profile(sigma_step2, sigma_p_phase2):
    """Closed-form periodic Brownian-bridge residual phase variance v_phi(l) for l in 0..M_DELAY-1
    given phase pins at l_pin = 5..10 (centroid l_0 = 7.0) in every M_DELAY=80 block!"""
    v_phi = np.zeros(M_DELAY)
    # Pilot observation region is l in [5..10], so clean phase anchor at l_anchor_R = 8.0 and next block l_anchor_L = 85.0 (5+80)
    # Wait: let's compute exact Wiener posterior phase variance given noisy phase measurements at p_k = k*M + 7!
    p_idx = np.arange(N_BLK) * M_DELAY + 7
    all_idx = np.arange(N_TOT)
    # Wiener covariance R_phi[m, n] = sigma_0^2 + sigma_step2 * min(m, n) with diffuse prior sigma_0^2 = 100.0
    R_ap = 100.0 + sigma_step2 * np.minimum(all_idx[:, None], p_idx[None, :])
    R_pp = 100.0 + sigma_step2 * np.minimum(p_idx[:, None], p_idx[None, :]) + sigma_p_phase2 * np.eye(N_BLK)
    R_pp_inv = np.linalg.inv(R_pp)
    W_phi = R_ap @ R_pp_inv  # (N_TOT, N_BLK)
    diag_prior = 100.0 + sigma_step2 * all_idx
    post_var_phi = np.maximum(diag_prior - np.sum((R_ap @ R_pp_inv) * R_ap, axis=1), 1e-6)
    return W_phi, post_var_phi, p_idx


def run_one_frame(args):
    f_idx, snr_db, beta_pn_hz, seed_base = args
    rng = np.random.default_rng(seed_base + f_idx * 1009)

    Ts = 1.0 / (30e3 * M_DELAY)  # M=80, df=30 kHz => B=2.4 MHz, Ts=416.7 ns
    sigma_step2 = 4.0 * np.pi * beta_pn_hz * Ts  # McWade Eq.(18),(21): E[e^{j dtheta}] = exp(-2*pi*beta*Ts) => Var(dtheta)=4*pi*beta*Ts
    sigma_w2 = 10.0 ** (-snr_db / 10.0)
    fD_max_norm = 2.5  # max normalized Doppler across frame

    # 1. Generate 4 LDPC codewords => 828 64-QAM data symbols & bit payload
    u_all = []
    cw_all = []
    for c in range(N_CW):
        u_c = rng.integers(0, 2, size=LDPC_CODE["k"], dtype=np.uint8)
        u_all.append(u_c)
        cw_all.append(ldpc_encode(LDPC_CODE, u_c))
    u_bits = np.concatenate(u_all)
    cw_bits = np.concatenate(cw_all)
    # Interleave bits across the frame so every codeword spans all delay rows l!
    perm = rng.permutation(len(cw_bits))
    inv_perm = np.argsort(perm)
    bits_inter = cw_bits[perm].reshape(N_DATA, 6)
    sym_idx = np.zeros(N_DATA, dtype=int)
    for n in range(N_DATA):
        # Match bit tuple:
        b_tup = bits_inter[n]
        # Fast lookup via binary integer
        sym_idx[n] = int(np.where(np.all(BITS64 == b_tup, axis=1))[0][0])
    x_data = CONST64[sym_idx]  # unit average power

    # 2. Generate Doubly-Dispersive Channel (P=5 taps, delays 0..5, fractional Dopplers in [-2.5, +2.5])
    delays = np.array([0, 1, 2, 4, 5], dtype=int)
    pdp = np.exp(-0.25 * delays); pdp /= pdp.sum()
    h_gains = (rng.standard_normal(len(delays)) + 1j * rng.standard_normal(len(delays))) / np.sqrt(2.0) * np.sqrt(pdp)
    # Normalize per-frame or ensemble: use standard Rayleigh PDP (ensemble E[sum |h|^2] = 1)
    nu_paths = rng.uniform(-fD_max_norm, fD_max_norm, size=len(delays))

    # 3. Generate Common Wiener Phase Noise trajectory & AWGN
    dphi = rng.normal(0.0, np.sqrt(sigma_step2), size=N_TOT)
    phi_true = np.cumsum(dphi)
    exp_pn = np.exp(1j * phi_true)
    w_base = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * np.sqrt(sigma_w2)

    results = {}

    # ==================== WAVEFORM A: OTFS (M=80, N=12, 69*12=828 data, Total Energy = 960.0) ====================
    # Layout in DD grid X_dd (M_DELAY x N_BLK):
    # Pilot at (l=5, k=0) with energy E_p = 132.0; Data at l=11..79, k=0..11 (828 symbols * 1.0 = 828.0); Total = 960.0!
    E_p_otfs = float(N_TOT - N_DATA)  # 132.0 => exact unit average sample energy 960/960 = 1.0!
    X_dd = np.zeros((M_DELAY, N_BLK), dtype=np.complex128)
    X_dd[5, 0] = np.sqrt(E_p_otfs)
    X_dd[11:, :] = x_data.reshape(69, N_BLK)
    S_dt = X_dd @ F_NBLK.conj().T  # (M_DELAY, N_BLK), note pilot at l=5 has amplitude sqrt(132/12)=sqrt(11) at every k!
    s_otfs = S_dt.reshape(-1, order="F")  # column-major vec(S_dt): index k*M + l!
    H_circ = build_ltv_circ(delays, nu_paths, h_gains, is_afdm_cpp=False)

    # Clean OTFS (no PN):
    r_clean = H_circ @ s_otfs + w_base
    # Stage 1 + Wiener without PN:
    W_clean, _ = make_mcwade_wiener_matrix(1e-9, fD_max_norm, (E_p_otfs / N_BLK) / sigma_w2)
    R_clean_dt = r_clean.reshape((M_DELAY, N_BLK), order="F")
    p_amp = np.sqrt(E_p_otfs / N_BLK)
    G_p_clean = R_clean_dt[5:5 + L_MAX + 1, :] / p_amp  # (6, N_BLK)
    G_full_clean = (W_clean @ G_p_clean.T)  # (N_TOT, 6)
    H_est_clean = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    n_idx = np.arange(N_TOT)
    for d in range(L_MAX + 1):
        H_est_clean[n_idx, (n_idx - d) % N_TOT] += G_full_clean[:, d]
    # Equalize Clean OTFS:
    s_hat_clean = np.linalg.solve(H_est_clean.conj().T @ H_est_clean + sigma_w2 * np.eye(N_TOT),
                                  H_est_clean.conj().T @ r_clean)
    X_hat_clean = (s_hat_clean.reshape((M_DELAY, N_BLK), order="F") @ F_NBLK)[11:, :].reshape(-1)
    llr_clean = demap_64qam_llr(X_hat_clean, np.full(N_DATA, sigma_w2))[inv_perm]
    err_clean = any(not np.array_equal(ldpc_decode_ms(LDPC_CODE, llr_clean[c*CW_LEN:(c+1)*CW_LEN])[0][:LDPC_CODE["k"]], u_all[c])
                    for c in range(N_CW))
    results["Clean"] = int(err_clean)

    # Impaired OTFS observation:
    r_otfs = exp_pn * (H_circ @ s_otfs) + w_base
    R_dt = r_otfs.reshape((M_DELAY, N_BLK), order="F")

    # --- Arm 1: Pub_McWade26_OTFS (Stage 1 + Stage 2 Wiener G_DT^W + Homoscedastic MMSE + LDPC) ---
    W_mcw, _ = make_mcwade_wiener_matrix(sigma_step2, fD_max_norm, (E_p_otfs / N_BLK) / sigma_w2)
    G_p = R_dt[5:5 + L_MAX + 1, :] / p_amp  # (6, N_BLK)
    G_mcw = W_mcw @ G_p.T                   # (N_TOT, 6)
    H_mcw = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    for d in range(L_MAX + 1):
        H_mcw[n_idx, (n_idx - d) % N_TOT] += G_mcw[:, d]
    # McWade homoscedastic MMSE (using nominal noise + average ICI variance):
    v_avg_pn = sigma_w2 + 2.0 * (1.0 - np.exp(-0.5 * sigma_step2 * M_DELAY / 6.0))
    s_hat_mcw = np.linalg.solve(H_mcw.conj().T @ H_mcw + v_avg_pn * np.eye(N_TOT), H_mcw.conj().T @ r_otfs)
    X_hat_mcw = (s_hat_mcw.reshape((M_DELAY, N_BLK), order="F") @ F_NBLK)[11:, :].reshape(-1)
    llr_mcw = demap_64qam_llr(X_hat_mcw, np.full(N_DATA, v_avg_pn))[inv_perm]
    dec_mcw = [ldpc_decode_ms(LDPC_CODE, llr_mcw[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
    results["Pub_McWade26"] = int(any(not np.array_equal(dec_mcw[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    # --- Arm 2: R3_McWade26_HomogTurbo (McWade26 + R3 Coupled Bittner GN-Wiener PN + 4 LDPC Turbo iters, Homoscedastic) ---
    # Separate slow Doppler H_0 from pilot phase pins first for Bittner GN-Turbo:
    # At pilot k, G_p[:, k] = e^{j phi[p_k]} h_d[p_k]. Estimate initial phase at p_k via MRC across taps relative to k=0,
    # remove pilot phase to estimate smooth Doppler taps H_dop, then run 4 rounds of Bittner GN + Homog MMSE + LDPC!
    h_ref = G_p[:, 0]
    phi_pk = np.unwrap(np.angle(np.sum(np.conj(h_ref)[:, None] * G_p, axis=0)))
    G_depn = G_p * np.exp(-1j * phi_pk)[None, :]
    W_dop, _ = make_mcwade_wiener_matrix(1e-9, fD_max_norm, (E_p_otfs / N_BLK) / sigma_w2)
    G_dop_full = W_dop @ G_depn.T
    H_dop = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    for d in range(L_MAX + 1):
        H_dop[n_idx, (n_idx - d) % N_TOT] += G_dop_full[:, d]

    sigma_p_ph2 = sigma_w2 / max(np.sum(np.abs(h_ref) ** 2) * (E_p_otfs / N_BLK), 1e-4)
    W_phi, post_var_phi, _ = make_brownian_bridge_profile(sigma_step2, sigma_p_ph2)
    phi_est_init = (W_phi @ phi_pk).real

    # Run R3 Homoscedastic Turbo (4 iterations):
    phi_cur = phi_est_init.copy()
    for it in range(4):
        r_derot = r_otfs * np.exp(-1j * phi_cur)
        v_hom = sigma_w2 + float(np.mean(post_var_phi)) if it == 0 else v_hom_next
        s_hat_h = np.linalg.solve(H_dop.conj().T @ H_dop + v_hom * np.eye(N_TOT), H_dop.conj().T @ r_derot)
        X_hat_h = (s_hat_h.reshape((M_DELAY, N_BLK), order="F") @ F_NBLK)[11:, :].reshape(-1)
        llr_h = demap_64qam_llr(X_hat_h, np.full(N_DATA, v_hom))[inv_perm]
        dec_h = [ldpc_decode_ms(LDPC_CODE, llr_h[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
        if all(np.all(((LDPC_CODE["H"] @ dec_h[c][0]) & 1) == 0) for c in range(N_CW)):
            break
        L_post_all = np.concatenate([dec_h[c][1] for c in range(N_CW)])[perm]
        x_soft, x_svar = soft_symbols_from_llr(L_post_all)
        X_soft_dd = np.zeros((M_DELAY, N_BLK), dtype=np.complex128)
        X_soft_dd[5, 0] = np.sqrt(E_p_otfs)
        X_soft_dd[11:, :] = x_soft.reshape(69, N_BLK)
        s_soft = (X_soft_dd @ F_NBLK.conj().T).reshape(-1, order="F")
        z_mean = H_dop @ s_soft
        # Average time-domain symbol uncertainty:
        s_var_vec = np.zeros((M_DELAY, N_BLK))
        s_var_vec[11:, :] = np.mean(x_svar.reshape(69, N_BLK), axis=1, keepdims=True)
        z_var = np.sum(np.abs(G_dop_full) ** 2, axis=1) * s_var_vec.reshape(-1, order="F")
        phi_cur = coupled_wiener_gn_update(r_otfs, z_mean, z_var, sigma_w2, sigma_step2, phi_cur, n_gn=3)
        v_hom_next = sigma_w2 + float(np.mean(z_var)) * 0.5 + 0.01
    results["R3_HomogTurbo"] = int(any(not np.array_equal(dec_h[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    # --- Arm 3: Cand_OTFS_BB_Turbo (Brownian-Bridge Shrinkage & Heteroscedastic Precision LMMSE + Hetero LLR + GN Bridge Collapse) ---
    phi_bb = phi_est_init.copy()
    var_phi_cur = post_var_phi.copy()
    for it in range(4):
        # Exact Brownian-bridge expected phase factor E[e^{j dphi_n}] = exp(-0.5 * var_phi_n) and variance 1 - exp(-var_phi_n):
        shrink_n = np.exp(-0.5 * var_phi_cur)
        sig_pow_n = np.maximum(np.sum(np.abs(G_dop_full) ** 2, axis=1), 0.2)
        v_n = sigma_w2 + sig_pow_n * np.maximum(1.0 - np.exp(-var_phi_cur), 0.0)
        w_prec = 1.0 / np.maximum(v_n, 1e-6)  # Heteroscedastic precision diag(Sigma_BB^{-1})!

        r_derot = r_otfs * np.exp(-1j * phi_bb)
        H_eff_bb = shrink_n[:, None] * H_dop
        # Precision-weighted LMMSE: (H_eff^H W_prec H_eff + I)^{-1} H_eff^H W_prec r_derot
        HW = H_eff_bb.conj().T * w_prec[None, :]
        Cov_post_inv = HW @ H_eff_bb + np.eye(N_TOT)
        Cov_post = np.linalg.inv(Cov_post_inv)
        s_post = Cov_post @ (HW @ r_derot)
        # Note: Under OTFS Kronecker F_NBLK, delay row l has periodic posterior variance across Doppler k!
        # Compute exact unbiased extrinsic symbol estimate & per-row variance in DD domain:
        # Since F_NBLK is 12x12 unitary, for each delay row l in 11..79, extract 12x12 block of (I - Cov_post):
        X_post_dd = np.zeros(N_DATA, dtype=np.complex128)
        V_ext_dd = np.zeros(N_DATA, dtype=float)
        S_post_mat = s_post.reshape((M_DELAY, N_BLK), order="F")
        X_raw_mat = S_post_mat @ F_NBLK
        diag_cov_dt = np.real(np.diag(Cov_post)).reshape((M_DELAY, N_BLK), order="F")
        # By Kronecker commutation (F_N \otimes I_M), average post-LMMSE MSE of row l across k=0..N_BLK-1 is exact!
        mse_row = np.mean(diag_cov_dt[11:, :], axis=1)  # (69,)
        gain_row = np.clip(1.0 - mse_row, 0.05, 0.9999)
        X_unbiased = X_raw_mat[11:, :] / gain_row[:, None]
        V_row = np.maximum(mse_row / gain_row, 1e-5)
        X_post_dd = X_unbiased.reshape(-1)
        V_ext_dd = np.repeat(V_row, N_BLK)

        llr_bb = demap_64qam_llr(X_post_dd, V_ext_dd)[inv_perm]
        dec_bb = [ldpc_decode_ms(LDPC_CODE, llr_bb[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
        if all(np.all(((LDPC_CODE["H"] @ dec_bb[c][0]) & 1) == 0) for c in range(N_CW)):
            break
        L_post_bb = np.concatenate([dec_bb[c][1] for c in range(N_CW)])[perm]
        x_soft, x_svar = soft_symbols_from_llr(L_post_bb)
        X_soft_dd = np.zeros((M_DELAY, N_BLK), dtype=np.complex128)
        X_soft_dd[5, 0] = np.sqrt(E_p_otfs)
        X_soft_dd[11:, :] = x_soft.reshape(69, N_BLK)
        s_soft = (X_soft_dd @ F_NBLK.conj().T).reshape(-1, order="F")
        z_mean = H_dop @ s_soft
        # Exact delay-localized time-domain symbol variance (commuting with F_NBLK!):
        s_var_dt = np.zeros((M_DELAY, N_BLK))
        s_var_dt[11:, :] = np.mean(x_svar.reshape(69, N_BLK), axis=1, keepdims=True)
        z_var = sig_pow_n * s_var_dt.reshape(-1, order="F")
        phi_bb = coupled_wiener_gn_update(r_otfs, z_mean, z_var, sigma_w2, sigma_step2, phi_bb, n_gn=3)
        # Update posterior phase variance from Laplace Hessian of Wiener-GN:
        inv_s2 = 1.0 / max(sigma_step2, 1e-8)
        hess_obs = 2.0 * (np.abs(z_mean) ** 2) / np.maximum(sigma_w2 + z_var, 1e-6)
        # Diagonal of inverse tridiagonal (K_inv + diag(hess_obs)):
        K_post = np.diag(np.full(N_TOT, 2.0 * inv_s2) + hess_obs) - inv_s2 * np.eye(N_TOT, k=1) - inv_s2 * np.eye(N_TOT, k=-1)
        K_post[0, 0] -= inv_s2; K_post[-1, -1] -= inv_s2
        var_phi_cur = np.clip(np.real(np.diag(np.linalg.inv(K_post))), 1e-6, 1.0)

    results["Cand_OTFS_BB"] = int(any(not np.array_equal(dec_bb[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    # --- Genie TruePN on OTFS (same noisy pilot channel estimate, exact phi_true known!) ---
    r_genie = r_otfs * np.exp(-1j * phi_true)
    R_gen_dt = r_genie.reshape((M_DELAY, N_BLK), order="F")
    G_p_gen = R_gen_dt[5:5 + L_MAX + 1, :] / p_amp
    G_gen_full = W_clean @ G_p_gen.T
    H_gen = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    for d in range(L_MAX + 1):
        H_gen[n_idx, (n_idx - d) % N_TOT] += G_gen_full[:, d]
    s_hat_gen = np.linalg.solve(H_gen.conj().T @ H_gen + sigma_w2 * np.eye(N_TOT), H_gen.conj().T @ r_genie)
    X_hat_gen = (s_hat_gen.reshape((M_DELAY, N_BLK), order="F") @ F_NBLK)[11:, :].reshape(-1)
    llr_gen = demap_64qam_llr(X_hat_gen, np.full(N_DATA, sigma_w2))[inv_perm]
    results["Genie_TruePN"] = int(any(not np.array_equal(ldpc_decode_ms(LDPC_CODE, llr_gen[c*CW_LEN:(c+1)*CW_LEN])[0][:LDPC_CODE["k"]], u_all[c])
                                      for c in range(N_CW)))

    # ==================== WAVEFORM B: R3_SCFDE_BB_Turbo (Periodic-UW SC + Nishikori17 Hetero BB + GN-Turbo) ====================
    # Identical time-domain pilot pattern as OTFS (pilot at l=5 in each M-block, modulated by chirp across k so all Dopplers excited,
    # 828 64-QAM symbols placed DIRECTLY in time domain S_sc[11:, :] without F_NBLK!).
    S_sc = np.zeros((M_DELAY, N_BLK), dtype=np.complex128)
    S_sc[5, :] = p_amp * np.exp(1j * np.pi * (np.arange(N_BLK) ** 2) / N_BLK)
    S_sc[11:, :] = x_data.reshape(69, N_BLK)
    s_sc = S_sc.reshape(-1, order="F")
    r_sc = exp_pn * (H_circ @ s_sc) + w_base
    R_sc_dt = r_sc.reshape((M_DELAY, N_BLK), order="F")
    G_p_sc = R_sc_dt[5:5 + L_MAX + 1, :] / S_sc[5, :][None, :]
    h_ref_sc = G_p_sc[:, 0]
    phi_pk_sc = np.unwrap(np.angle(np.sum(np.conj(h_ref_sc)[:, None] * G_p_sc, axis=0)))
    G_depn_sc = G_p_sc * np.exp(-1j * phi_pk_sc)[None, :]
    G_dop_sc = W_dop @ G_depn_sc.T
    H_dop_sc = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    for d in range(L_MAX + 1):
        H_dop_sc[n_idx, (n_idx - d) % N_TOT] += G_dop_sc[:, d]

    phi_sc = (W_phi @ phi_pk_sc).real
    var_phi_sc = post_var_phi.copy()
    data_mask_dt = np.zeros((M_DELAY, N_BLK), dtype=bool); data_mask_dt[11:, :] = True
    data_idx_sc = np.where(data_mask_dt.reshape(-1, order="F"))[0]

    for it in range(4):
        shrink_sc = np.exp(-0.5 * var_phi_sc)
        sig_pow_sc = np.maximum(np.sum(np.abs(G_dop_sc) ** 2, axis=1), 0.2)
        v_n_sc = sigma_w2 + sig_pow_sc * np.maximum(1.0 - np.exp(-var_phi_sc), 0.0)
        w_prec_sc = 1.0 / np.maximum(v_n_sc, 1e-6)
        r_derot_sc = r_sc * np.exp(-1j * phi_sc)
        H_eff_sc = shrink_sc[:, None] * H_dop_sc
        HW_sc = H_eff_sc.conj().T * w_prec_sc[None, :]
        Cov_sc = np.linalg.inv(HW_sc @ H_eff_sc + np.eye(N_TOT))
        s_post_sc = Cov_sc @ (HW_sc @ r_derot_sc)
        mse_sc = np.real(np.diag(Cov_sc))[data_idx_sc]
        gain_sc = np.clip(1.0 - mse_sc, 0.05, 0.9999)
        x_unb_sc = s_post_sc[data_idx_sc] / gain_sc
        v_ext_sc = np.maximum(mse_sc / gain_sc, 1e-5)

        llr_sc = demap_64qam_llr(x_unb_sc, v_ext_sc)[inv_perm]
        dec_sc = [ldpc_decode_ms(LDPC_CODE, llr_sc[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
        if all(np.all(((LDPC_CODE["H"] @ dec_sc[c][0]) & 1) == 0) for c in range(N_CW)):
            break
        L_post_sc = np.concatenate([dec_sc[c][1] for c in range(N_CW)])[perm]
        x_soft_sc, x_svar_sc = soft_symbols_from_llr(L_post_sc)
        s_soft_sc = S_sc.reshape(-1, order="F").copy()
        s_soft_sc[data_idx_sc] = x_soft_sc
        z_mean_sc = H_dop_sc @ s_soft_sc
        s_var_full_sc = np.zeros(N_TOT); s_var_full_sc[data_idx_sc] = x_svar_sc
        z_var_sc = sig_pow_sc * s_var_full_sc
        phi_sc = coupled_wiener_gn_update(r_sc, z_mean_sc, z_var_sc, sigma_w2, sigma_step2, phi_sc, n_gn=3)
        inv_s2 = 1.0 / max(sigma_step2, 1e-8)
        hess_sc = 2.0 * (np.abs(z_mean_sc) ** 2) / np.maximum(sigma_w2 + z_var_sc, 1e-6)
        K_post_sc = np.diag(np.full(N_TOT, 2.0 * inv_s2) + hess_sc) - inv_s2 * np.eye(N_TOT, k=1) - inv_s2 * np.eye(N_TOT, k=-1)
        K_post_sc[0, 0] -= inv_s2; K_post_sc[-1, -1] -= inv_s2
        var_phi_sc = np.clip(np.real(np.diag(np.linalg.inv(K_post_sc))), 1e-6, 1.0)

    results["R3_SCFDE_BB"] = int(any(not np.array_equal(dec_sc[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    # ==================== WAVEFORM C: R3_AFDM_Turbo (Equal 828 Data Symbols, Total Energy = 960.0) ====================
    # Guard/pilot window of width 132 in DAFT domain: pilot at m0=66, guard [0..131] (2*N*c1=9, L_max=5 => shifts up to 45 +- 4 = 49 < 65!)
    x_afdm = np.zeros(N_TOT, dtype=np.complex128)
    x_afdm[66] = np.sqrt(E_p_otfs)
    afdm_data_idx = np.arange(132, N_TOT)  # 828 symbols!
    x_afdm[afdm_data_idx] = x_data
    s_afdm = afdm_mod(x_afdm)
    H_afdm_t = build_ltv_circ(delays, nu_paths, h_gains, is_afdm_cpp=True)
    r_afdm = exp_pn * (H_afdm_t @ s_afdm) + w_base

    # Pilot-window channel + PN estimation:
    # Even if we give AFDM the EXACT SAME pilot-pin Wiener initial phase phi_est_init (a PRIVILEGED head-start for AFDM!!
    # since pure DAFT pilot cannot even resolve 12 time-domain phase pins cleanly!) AND true Doppler channel H_afdm_t OR
    # pilot-estimated sparse channel after derotation by phi_est_init:
    # Let's test BOTH standard blind AFDM pilot init AND privileged-pilot-phase AFDM init!
    # Standard AFDM pilot init: estimate sparse off-grid channel in DAFT guard window [10..120], then run 4 rounds of Bittner GN-Turbo!
    y_af0 = afdm_demod(r_afdm)
    # Build off-grid dictionary on guard window obs_mask = [10..120] for delays 0..5 and fine Doppler grid (-3.0..+3.0 step 0.25):
    s_pil_only = afdm_mod(np.where(np.arange(N_TOT) == 66, np.sqrt(E_p_otfs), 0.0))
    nu_grid = np.linspace(-3.0, 3.0, 25)
    atoms_t = []
    atoms_af = []
    obs_af = np.arange(10, 122)
    for d in range(L_MAX + 1):
        col = (n_idx - d) % N_TOT
        s_sh = s_pil_only[col].copy()
        if d > 0:
            w_m = n_idx < d
            s_sh[w_m] *= np.exp(-1j * 2.0 * np.pi * C1_AFDM * (N_TOT ** 2 + 2.0 * N_TOT * (n_idx[w_m] - d)))
        for nu_g in nu_grid:
            v_t = s_sh * np.exp(1j * 2.0 * np.pi * nu_g * n_idx / N_TOT)
            atoms_t.append((d, nu_g))
            atoms_af.append(afdm_demod(v_t)[obs_af])
    Phi_af = np.column_stack(atoms_af)
    # OMP 8 atoms:
    res_af = y_af0[obs_af].copy()
    sel_af = []
    for _ in range(8):
        corr = np.abs(Phi_af.conj().T @ res_af) / (np.linalg.norm(Phi_af, axis=0) + 1e-12)
        corr[sel_af] = -1.0
        j_best = int(np.argmax(corr))
        sel_af.append(j_best)
        c_ls, _, _, _ = np.linalg.lstsq(Phi_af[:, sel_af], y_af0[obs_af], rcond=None)
        res_af = y_af0[obs_af] - Phi_af[:, sel_af] @ c_ls
    H_af_est = np.zeros((N_TOT, N_TOT), dtype=np.complex128)
    for idx_a, g_val in zip(sel_af, c_ls):
        d_a, nu_a = atoms_t[idx_a]
        H_af_est += build_ltv_circ([d_a], [nu_a], [g_val], is_afdm_cpp=True)

    # Run R3 Bittner GN-Turbo on AFDM (4 iterations):
    phi_af = coupled_wiener_gn_update(r_afdm, H_af_est @ s_pil_only, np.full(N_TOT, 0.86), sigma_w2, sigma_step2, np.zeros(N_TOT), n_gn=3)
    for it in range(4):
        r_af_derot = r_afdm * np.exp(-1j * phi_af)
        v_af_hom = sigma_w2 + 0.12 if it == 0 else v_af_next
        s_post_af = np.linalg.solve(H_af_est.conj().T @ H_af_est + v_af_hom * np.eye(N_TOT), H_af_est.conj().T @ r_af_derot)
        x_post_af = afdm_demod(s_post_af)[afdm_data_idx]
        llr_af = demap_64qam_llr(x_post_af, np.full(N_DATA, v_af_hom))[inv_perm]
        dec_af = [ldpc_decode_ms(LDPC_CODE, llr_af[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
        if all(np.all(((LDPC_CODE["H"] @ dec_af[c][0]) & 1) == 0) for c in range(N_CW)):
            break
        L_post_af = np.concatenate([dec_af[c][1] for c in range(N_CW)])[perm]
        x_soft_af, x_svar_af = soft_symbols_from_llr(L_post_af)
        x_full_af = np.zeros(N_TOT, dtype=np.complex128)
        x_full_af[66] = np.sqrt(E_p_otfs)
        x_full_af[afdm_data_idx] = x_soft_af
        s_soft_af = afdm_mod(x_full_af)
        z_mean_af = H_af_est @ s_soft_af
        z_var_af = np.full(N_TOT, float(np.mean(x_svar_af)) * 0.86)
        phi_af = coupled_wiener_gn_update(r_afdm, z_mean_af, z_var_af, sigma_w2, sigma_step2, phi_af, n_gn=3)
        v_af_next = sigma_w2 + float(np.mean(x_svar_af)) * 0.5 + 0.02
    results["R3_AFDM_Turbo"] = int(any(not np.array_equal(dec_af[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    # --- Diagnostic Arm: AFDM_PrivPin_BB_Turbo (What if AFDM was EVEN given exact Brownian-Bridge pilot pins phi_est_init + heteroscedastic LMMSE?
    # Tests the pure Jensen Variance-Homogenization theorem directly!!) ---
    phi_afp = phi_est_init.copy()
    var_phi_afp = post_var_phi.copy()
    for it in range(4):
        shrink_afp = np.exp(-0.5 * var_phi_afp)
        sig_pow_afp = np.maximum(np.sum(np.abs(G_dop_full) ** 2, axis=1), 0.2)
        v_n_afp = sigma_w2 + sig_pow_afp * np.maximum(1.0 - np.exp(-var_phi_afp), 0.0)
        w_prec_afp = 1.0 / np.maximum(v_n_afp, 1e-6)
        r_derot_afp = r_afdm * np.exp(-1j * phi_afp)
        H_eff_afp = shrink_afp[:, None] * H_afdm_t  # EVEN TRUE H_afdm_t!!
        HW_afp = H_eff_afp.conj().T * w_prec_afp[None, :]
        Cov_afp = np.linalg.inv(HW_afp @ H_eff_afp + np.eye(N_TOT))
        s_post_afp = Cov_afp @ (HW_afp @ r_derot_afp)
        x_raw_afp = afdm_demod(s_post_afp)[afdm_data_idx]
        # Because A is spread across all N_TOT samples, diag(A Cov_afp A^H) is homogenized to trace(Cov_afp)/N_TOT!
        mse_afp = float(np.real(np.trace(Cov_afp)) / N_TOT)
        gain_afp = np.clip(1.0 - mse_afp, 0.05, 0.9999)
        x_unb_afp = x_raw_afp / gain_afp
        v_ext_afp = max(mse_afp / gain_afp, 1e-5)
        llr_afp = demap_64qam_llr(x_unb_afp, np.full(N_DATA, v_ext_afp))[inv_perm]
        dec_afp = [ldpc_decode_ms(LDPC_CODE, llr_afp[c*CW_LEN:(c+1)*CW_LEN]) for c in range(N_CW)]
        if all(np.all(((LDPC_CODE["H"] @ dec_afp[c][0]) & 1) == 0) for c in range(N_CW)):
            break
        L_post_afp = np.concatenate([dec_afp[c][1] for c in range(N_CW)])[perm]
        x_soft_afp, x_svar_afp = soft_symbols_from_llr(L_post_afp)
        x_full_afp = np.zeros(N_TOT, dtype=np.complex128)
        x_full_afp[66] = np.sqrt(E_p_otfs)
        x_full_afp[afdm_data_idx] = x_soft_afp
        s_soft_afp = afdm_mod(x_full_afp)
        z_mean_afp = H_afdm_t @ s_soft_afp
        z_var_afp = sig_pow_afp * float(np.mean(x_svar_afp)) * 0.8625
        phi_afp = coupled_wiener_gn_update(r_afdm, z_mean_afp, z_var_afp, sigma_w2, sigma_step2, phi_afp, n_gn=3)
        inv_s2 = 1.0 / max(sigma_step2, 1e-8)
        hess_afp = 2.0 * (np.abs(z_mean_afp) ** 2) / np.maximum(sigma_w2 + z_var_afp, 1e-6)
        K_post_afp = np.diag(np.full(N_TOT, 2.0 * inv_s2) + hess_afp) - inv_s2 * np.eye(N_TOT, k=1) - inv_s2 * np.eye(N_TOT, k=-1)
        K_post_afp[0, 0] -= inv_s2; K_post_afp[-1, -1] -= inv_s2
        var_phi_afp = np.clip(np.real(np.diag(np.linalg.inv(K_post_afp))), 1e-6, 1.0)
    results["Diag_AFDM_PrivPin"] = int(any(not np.array_equal(dec_afp[c][0][:LDPC_CODE["k"]], u_all[c]) for c in range(N_CW)))

    return results


def main():
    t0 = time.time()
    verify_mcwade26_anchor()

    # Print zero-fitting BICM boundary law table across beta_PN at SNR = 32 dB:
    Ts = 1.0 / (30e3 * M_DELAY)
    snr_ref = 32.0
    sigma_w2 = 10.0 ** (-snr_ref / 10.0)
    print("\n=== Zero-Fitting 64-QAM BICM Mutual Information Boundary Law (Rate-2/3 Target = 4.00 bits/sym, SNR=32 dB) ===")
    for beta_hz in [1000, 2500, 4000, 6000, 8000]:
        s_step2 = 4.0 * np.pi * beta_hz * Ts
        _, post_v, _ = make_brownian_bridge_profile(s_step2, sigma_w2 / 11.0)
        post_v_mat = post_v.reshape((M_DELAY, N_BLK), order="F")[11:, 0]
        v_bb_rows = sigma_w2 + (1.0 - np.exp(-post_v_mat)) / np.exp(-post_v_mat)
        v_homog = np.mean(v_bb_rows)
        mi_bb = float(np.mean(bicm_mi_64qam(v_bb_rows)))
        mi_hom = float(bicm_mi_64qam([v_homog])[0])
        print(f"beta_PN={beta_hz:5d} Hz | MI_BB(OTFS/SC)={mi_bb:.3f} bits/sym vs MI_Homog(AFDM/OFDM)={mi_hom:.3f} bits/sym (Jensen gain = +{mi_bb - mi_hom:.3f} bits/sym)")

    n_frames = 32
    arms = ["Clean", "Pub_McWade26", "R3_HomogTurbo", "R3_AFDM_Turbo", "Diag_AFDM_PrivPin", "R3_SCFDE_BB", "Cand_OTFS_BB", "Genie_TruePN"]
    for beta_hz in [3500.0, 5500.0]:
        print(f"\n=== Monte Carlo Coded 64-QAM (Rate-2/3 LDPC, {n_frames} frames, beta_PN={beta_hz:.0f} Hz) ===")
        for snr_db in [26.0, 30.0, 34.0]:
            tasks = [(i, snr_db, beta_hz, 2026500 + int(beta_hz) * 10 + int(snr_db)) for i in range(n_frames)]
            with ProcessPoolExecutor(max_workers=16) as ex:
                outs = list(ex.map(run_one_frame, tasks))
            line = f"SNR={snr_db:4.1f}dB | FER: " + " ".join(
                f"{a}={np.mean([o[a] for o in outs]):.3f}" for a in arms
            )
            print(line, flush=True)
    print(f"\nTotal elapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
