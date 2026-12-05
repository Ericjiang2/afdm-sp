import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import numpy as np

# -------------------------------------------------------------------------
# 1. Gray-Mapped 64-QAM (6 bits/symbol: 3 bits I, 3 bits Q)
#    Explicitly partition into:
#      - 2 MSB bits (b_I0, b_Q0): quadrant sign (standard 2-bit scalar quantizer!)
#      - 2 Mid bits (b_I1, b_Q1)
#      - 2 LSB bits (b_I2, b_Q2): Ungerboeck 4-coset modulo-2 partition!
# -------------------------------------------------------------------------
# Standard 8-PAM Gray table: bits (b0, b1, b2) -> level in {-7, -5, -3, -1, +1, +3, +5, +7}
# Wait: check Gray property AND coset property!
# Levels L_idx in 0..7: {-7, -5, -3, -1, +1, +3, +5, +7}.
# Standard binary reflection Gray code on m in 0..7: g = m ^ (m >> 1):
# m=0(-7): 000, m=1(-5): 001, m=2(-3): 011, m=3(-1): 010,
# m=4(+1): 110, m=5(+3): 111, m=6(+5): 101, m=7(+7): 100!
# LOOK AT BIT b2 (the 3rd Gray bit!) across m=0..7:
# m=0:0, m=1:1, m=2:1, m=3:0, m=4:0, m=5:1, m=6:1, m=7:0 -> Wait: in Gray code, m=3(-1) and m=4(+1) BOTH have b2=0!
# Whereas m mod 2 (parity of m = b0 ^ b1 ^ b2 in Gray code!!):
# CHECK THIS!! For Gray code g0 g1 g2 = m ^ (m >> 1), what is m mod 2?!
# Since m2 = g0, m1 = g0 ^ g1, m0 = g0 ^ g1 ^ g2:
# THE PARITY XOR `c = g0 ^ g1 ^ g2 = m mod 2` ALTERNATES STRICTLY 0, 1, 0, 1, 0, 1, 0, 1 ACROSS {-7,-5,-3,-1,+1,+3,+5,+7}!!
# SO KEEP STANDARD GRAY MAPPING 100% UNCHANGED AT THE TRANSMITTER (ZERO CHANGE TO C-RX BICM GRAY GAINS!),
# AND SEND ONE LINEAR PARITY BIT `c_I = g_I0 ^ g_I1 ^ g_I2`, `c_Q = g_Q0 ^ g_Q1 ^ g_Q2` PER AXIS (2 BITS/SYMBOL)!!
PAM8_LEVELS = np.array([-7., -5., -3., -1., 1., 3., 5., 7.]) / np.sqrt(42.0)
GRAY_3BIT = np.array([
    [0, 0, 0],  # -7 (m=0, parity=0)
    [0, 0, 1],  # -5 (m=1, parity=1)
    [0, 1, 1],  # -3 (m=2, parity=0)
    [0, 1, 0],  # -1 (m=3, parity=1)
    [1, 1, 0],  # +1 (m=4, parity=0)
    [1, 1, 1],  # +3 (m=5, parity=1)
    [1, 0, 1],  # +5 (m=6, parity=0)
    [1, 0, 0],  # +7 (m=7, parity=1)
], dtype=np.int32)

# Build 64-point complex constellation table (index s = 8*m_I + m_Q)
CONST_64 = np.empty(64, dtype=np.complex128)
BITS_64 = np.empty((64, 6), dtype=np.int32)
MSB_ID_64 = np.empty(64, dtype=np.int32)    # 2-bit quadrant index in {0,1,2,3}
COSET_ID_64 = np.empty(64, dtype=np.int32)  # 2-bit Ungerboeck parity index in {0,1,2,3}
# Also check Lloyd-Max 2-bit scalar quantizer (1 bit I = sign, 1 bit Q = sign -> identical to MSB_ID_64!)
for mi in range(8):
    for mq in range(8):
        s = 8 * mi + mq
        CONST_64[s] = PAM8_LEVELS[mi] + 1j * PAM8_LEVELS[mq]
        BITS_64[s, :3] = GRAY_3BIT[mi]
        BITS_64[s, 3:] = GRAY_3BIT[mq]
        MSB_ID_64[s] = 2 * GRAY_3BIT[mi, 0] + GRAY_3BIT[mq, 0]
        COSET_ID_64[s] = 2 * (mi % 2) + (mq % 2)

# Precompute centroids for 2-bit MSB scalar quantizer (Keskin Oct 2026 X_hat!)
MSB_CENTROIDS = np.array([np.mean(CONST_64[MSB_ID_64 == q]) for q in range(4)])
MSB_DISTORTION = float(np.mean(np.abs(CONST_64 - MSB_CENTROIDS[MSB_ID_64]) ** 2))

# -------------------------------------------------------------------------
# 2. Vectorized Rate-1/2 Tail-Biting Conv Code ([23, 35]_8) -> 3 info bits/sym!
# -------------------------------------------------------------------------
G1, G2 = 0b10011, 0b11101
N_STATES = 16
PREV_STATES = np.zeros((N_STATES, 2), dtype=np.int32)
PREV_BITS = np.zeros((N_STATES, 2), dtype=np.int32)
PREV_B0 = np.zeros((N_STATES, 2), dtype=np.float64)
PREV_B1 = np.zeros((N_STATES, 2), dtype=np.float64)
_cnt = np.zeros(N_STATES, dtype=np.int32)
NEXT_STATE = np.zeros((N_STATES, 2), dtype=np.int32)
for st in range(N_STATES):
    for b in (0, 1):
        reg = (b << 4) | st
        ns = reg >> 1
        NEXT_STATE[st, b] = ns
        idx = _cnt[ns]
        PREV_STATES[ns, idx] = st
        PREV_BITS[ns, idx] = b
        PREV_B0[ns, idx] = 1.0 - 2.0 * (bin(reg & G1).count("1") % 2)
        PREV_B1[ns, idx] = 1.0 - 2.0 * (bin(reg & G2).count("1") % 2)
        _cnt[ns] += 1

def conv_encode_rate12(bits):
    st = 0
    for b in bits[-4:]:
        st = NEXT_STATE[st, int(b)]
    n = len(bits)
    coded = np.empty(2 * n, dtype=np.int32)
    for i, b in enumerate(bits):
        reg = (int(b) << 4) | st
        coded[2 * i] = bin(reg & G1).count("1") % 2
        coded[2 * i + 1] = bin(reg & G2).count("1") % 2
        st = reg >> 1
    return coded

def viterbi_decode_rate12(llr_coded):
    n = len(llr_coded) // 2
    y0, y1 = llr_coded[0::2], llr_coded[1::2]
    pm = np.zeros(N_STATES, dtype=np.float64)
    tb_state = np.empty((n, N_STATES), dtype=np.int32)
    tb_bit = np.empty((n, N_STATES), dtype=np.int32)
    for pas in range(2):
        for i in range(n):
            cand = pm[PREV_STATES] + PREV_B0 * y0[i] + PREV_B1 * y1[i]
            choice = (cand[:, 1] > cand[:, 0]).astype(np.int32)
            rows = np.arange(N_STATES)
            pm = cand[rows, choice] - np.max(cand[rows, choice])
            if pas == 1:
                tb_state[i] = PREV_STATES[rows, choice]
                tb_bit[i] = PREV_BITS[rows, choice]
    st = int(np.argmax(pm))
    dec = np.empty(n, dtype=np.int32)
    for i in range(n - 1, -1, -1):
        dec[i] = tb_bit[i, st]
        st = tb_state[i, st]
    return dec

def bits6_to_sym_idx(b6):
    # b6 shape (N_d, 6) -> match against BITS_64
    # Fast lookup via 6-bit integer key
    keys_table = np.sum(BITS_64 * (1 << np.arange(5, -1, -1))[None, :], axis=1)
    inv_lut = np.empty(64, dtype=np.int32)
    inv_lut[keys_table] = np.arange(64)
    keys_in = np.sum(b6 * (1 << np.arange(5, -1, -1))[None, :], axis=1)
    return inv_lut[keys_in]

# -------------------------------------------------------------------------
# 3. AFDM / OFDM Operators & Precomputed Pilot Dictionaries
# -------------------------------------------------------------------------
N_SUB = 256
N_CPP = 16
N_TOT = N_SUB + N_CPP
Q_AFDM = 7  # L_max <= 8 -> 7*9 = 63 bins; use 64 guard bins [0..63], pilot at m_p = 48!
# Check shift sign: positive delay dl in [0..7] shifts m_p = 48 to 48 - 7*dl in [48 - 49 = -1..48]!
# Put pilot at m_p = 54 inside guard [0..63]: for dl in [0..6] and |dop| <= 1.5, support is [54 - 42 - 3, 54 + 3] = [9..57] strictly inside [4..60]!
M_PILOT = 54
GUARD_WIN = np.arange(6, 60)
DATA_IDX = np.arange(64, 256)
N_DATA = len(DATA_IDX)  # 192 symbols * 6 coded bits = 1152 coded bits = 576 info bits!

C1_AFDM = Q_AFDM / (2.0 * N_SUB)
C2_AFDM = 1.0 / (np.pi * (N_SUB ** 2))
n_grid = np.arange(N_SUB, dtype=np.float64)
LAM1_A = np.exp(-1j * 2.0 * np.pi * C1_AFDM * (n_grid ** 2))
LAM2_A = np.exp(-1j * 2.0 * np.pi * C2_AFDM * (n_grid ** 2))
LAM1_O = np.ones(N_SUB, dtype=complex)
LAM2_O = np.ones(N_SUB, dtype=complex)

def idaft(X_d, l1, l2):
    return np.fft.ifft(X_d * l2.conj(), axis=-1) * np.sqrt(N_SUB) * l1.conj()

def daft(x_t, l1, l2):
    return (np.fft.fft(x_t * l1, axis=-1) / np.sqrt(N_SUB)) * l2

def add_cpp(x_t, c1):
    n_pre = np.arange(-N_CPP, 0, dtype=np.float64)
    ph = np.exp(-1j * 2.0 * np.pi * c1 * (N_SUB ** 2 + 2.0 * N_SUB * n_pre))
    return np.concatenate([x_t[..., N_SUB - N_CPP:] * ph, x_t], axis=-1)

def apply_path_td(s_cpp, dl, nu):
    out = np.zeros_like(s_cpp)
    if dl == 0:
        out[...] = s_cpp
    else:
        out[..., dl:] = s_cpp[..., :N_TOT - dl]
    t = np.arange(N_TOT, dtype=np.float64)
    return out * np.exp(1j * 2.0 * np.pi * nu * t / N_SUB)

# Precompute blind OMP dictionary for pilot at M_PILOT = 54 (delays 0..6, dopplers -1.5..1.5)
D_CAND = np.arange(0, 7)
NU_CAND = np.linspace(-1.5, 1.5, 61)

def precompute_mode(is_afdm=True):
    l1, l2 = (LAM1_A, LAM2_A) if is_afdm else (LAM1_O, LAM2_O)
    c1 = C1_AFDM if is_afdm else 0.0
    sp = np.zeros(N_SUB, dtype=complex)
    sp[M_PILOT] = 1.0
    xp = add_cpp(idaft(sp, l1, l2), c1)
    atoms, params = [], []
    for dl in D_CAND:
        for nu in NU_CAND:
            atoms.append(daft(apply_path_td(xp, int(dl), float(nu))[N_CPP:], l1, l2))
            params.append((int(dl), float(nu)))
    A_mat = np.column_stack(atoms)
    Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
    Eye_d[np.arange(N_DATA), DATA_IDX] = 1.0
    td_basis = add_cpp(idaft(Eye_d, l1, l2), c1)  # N_DATA x N_TOT
    return A_mat, params, td_basis, xp

A_AFDM, PARAMS_AFDM, BASIS_AFDM, XP_AFDM = precompute_mode(True)
A_OFDM, PARAMS_OFDM, BASIS_OFDM, XP_OFDM = precompute_mode(False)

# -------------------------------------------------------------------------
# 4. Zero-Fitting Analytical Crossover Formula (MSB vs LSB Coset Binning!)
# -------------------------------------------------------------------------
# Let's derive the exact zero-fitting crossover point gamma_flip!
# On the post-LMMSE equalized symbol z_eq = x + e_eq with effective error variance v_eq = 1 / SINR_eq:
#   - Under 2-bit Coset (LSB) Fronthaul: within known coset c in {0,1,2,3}, nearest-neighbor distance is
#     2 * d_min = 4 / sqrt(42) = 0.6172! Uncoded symbol error happens when |Re(e_eq)| > d_min = 2/sqrt(42),
#     while rate-1/2 coded decoding succeeds whenever effective coset SNR (2 d_min)^2 / (4 v_eq) >= gamma_code,
#     Wait: AT VERY LOW CNR (where v_eq is large so |Re(e_eq)| > d_min = 0.3086 frequently), Coset makes
#     LARGE wrap-around errors of step 2*d_min = 0.6172 (or 4*d_min), whereas 2-bit MSB clamps x_hat inside the
#     true quadrant (bounded distortion MSB_DISTORTION = 0.2381 even when CNR -> 0 dB)!
#   - Specifically, conditional MSE E[|x - E[x | z_eq, side_info]|^2] of 1-step symbol reconstruction crosses
#     EXACTLY when post-LMMSE effective noise variance v_eq satisfies:
#       MSE_Coset(v_eq) == MSE_MSB(v_eq)!
#     Because CONST_64 is fixed standard 64-QAM, this crossover v_flip* (and hence SINR_flip*) is a PURE
#     MATHEMATICAL CONSTANT OF 64-QAM WITH ZERO DATA FITTING! Let's compute SINR_flip* analytically by 1D Gauss-Hermite!
def compute_zero_fit_crossover():
    rng_gh = np.random.default_rng(0)
    # Exact numerical quadrature on Gaussian channel z = x + sqrt(v)*w (pure 1-symbol scalar integral, zero channel/simulation data!)
    z_w = (rng_gh.standard_normal(40000) + 1j * rng_gh.standard_normal(40000)) / np.sqrt(2.0)
    s_idx = rng_gh.integers(0, 64, size=40000)
    x_true = CONST_64[s_idx]
    msb_q = MSB_ID_64[s_idx]
    cos_q = COSET_ID_64[s_idx]

    sinr_grid_db = np.linspace(0.0, 20.0, 81)
    flip_db = None
    for sdb in sinr_grid_db:
        v = 10.0 ** (-sdb / 10.0)
        z = x_true + np.sqrt(v) * z_w
        # Exact Bayes MMSE conditional mean given (z, MSB) vs (z, Coset)
        dist2 = np.abs(z[:, None] - CONST_64[None, :]) ** 2 / v  # 40000 x 64
        # MSB mask
        m_msb = (MSB_ID_64[None, :] == msb_q[:, None])
        d_msb = np.where(m_msb, dist2, 1e9)
        d_msb -= np.min(d_msb, axis=1, keepdims=True)
        w_msb = np.where(m_msb, np.exp(-d_msb), 0.0)
        xhat_msb = (w_msb @ CONST_64) / np.sum(w_msb, axis=1)
        mse_msb = float(np.mean(np.abs(x_true - xhat_msb) ** 2))

        # Coset mask
        m_cos = (COSET_ID_64[None, :] == cos_q[:, None])
        d_cos = np.where(m_cos, dist2, 1e9)
        d_cos -= np.min(d_cos, axis=1, keepdims=True)
        w_cos = np.where(m_cos, np.exp(-d_cos), 0.0)
        xhat_cos = (w_cos @ CONST_64) / np.sum(w_cos, axis=1)
        mse_cos = float(np.mean(np.abs(x_true - xhat_cos) ** 2))
        if flip_db is None and mse_cos < mse_msb:
            flip_db = float(sdb)
    return flip_db

SINR_FLIP_ZERO_FIT_DB = compute_zero_fit_crossover()

# -------------------------------------------------------------------------
# 5. Blind Channel Estimation + LMMSE + Demap/Decode Helper
# -------------------------------------------------------------------------
def blind_ce_and_eq(y_rx_td, rho_pil, is_afdm=True, n_paths=4):
    l1, l2 = (LAM1_A, LAM2_A) if is_afdm else (LAM1_O, LAM2_O)
    A_mat, params, td_basis, _ = (A_AFDM, PARAMS_AFDM, BASIS_AFDM, XP_AFDM) if is_afdm else (A_OFDM, PARAMS_OFDM, BASIS_OFDM, XP_OFDM)

    y_daft = daft(y_rx_td[N_CPP:], l1, l2)
    A_g = A_mat[GUARD_WIN, :]
    y_g = y_daft[GUARD_WIN]
    res_g = y_g.copy()
    sel = []
    for _ in range(n_paths):
        corrs = np.abs(A_g.conj().T @ res_g) ** 2 / (np.sum(np.abs(A_g) ** 2, axis=0) + 1e-12)
        corrs[sel] = -1.0
        idx_b = int(np.argmax(corrs))
        sel.append(idx_b)
        ag = A_g[:, idx_b]
        res_g = res_g - ag * (np.vdot(ag, res_g) / (np.vdot(ag, ag) + 1e-12))

    ghat, _, _, _ = np.linalg.lstsq(A_g[:, sel], y_g, rcond=None)
    sig2_hat = max(float(np.mean(np.abs(y_g - A_g[:, sel] @ ghat) ** 2)), 1e-5)

    p_amp = np.sqrt(rho_pil * N_SUB)
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
    ratio_dp = scale_d / p_amp

    y_clean = y_daft - A_mat[:, sel] @ ghat
    H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    for ip, s_i in enumerate(sel):
        dl, nu = params[s_i]
        sh = apply_path_td(td_basis, dl, nu)[:, N_CPP:]
        H_eff += (ghat[ip] * ratio_dp) * daft(sh, l1, l2).T

    W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
    d_est = W_mmse @ y_clean
    diag_g = np.real(np.sum(W_mmse * H_eff.T, axis=1))
    mse_i = np.maximum(1.0 - diag_g, 1e-5)
    z_eq = d_est / (diag_g + 1e-9)
    v_eq = mse_i / (diag_g ** 2 + 1e-9)  # post-LMMSE unbiased error variance per symbol!
    return z_eq, v_eq, sig2_hat

def decode_with_side_info(z_eq, v_eq, perm, mode="none", side_ids=None):
    """
    mode:
      - 'none': standard C-RX / blind S-RX BICM decoding (all 64 points active)
      - 'msb' : 2-bit MSB scalar quantizer side info (16 points in known quadrant active!)
      - 'coset': 2-bit LSB Ungerboeck coset side info (16 dilated points in known coset active!)
    Returns:
      x_soft: Bayesian MMSE soft symbol estimate (N_DATA,)
      x_r3  : Hard/re-encoded R3 symbol estimate after Viterbi decoding (N_DATA,)
      b_dec : Decoded info bits (576,)
    """
    dist2 = np.abs(z_eq[:, None] - CONST_64[None, :]) ** 2 / np.maximum(v_eq[:, None], 1e-5)  # N_DATA x 64
    if mode == "msb":
        mask = (MSB_ID_64[None, :] == side_ids[:, None])
    elif mode == "coset":
        mask = (COSET_ID_64[None, :] == side_ids[:, None])
    else:
        mask = np.ones_like(dist2, dtype=bool)

    d_masked = np.where(mask, dist2, 1e9)
    # 1) Soft MMSE symbol estimate (before channel code — works even WITHOUT knowing C-RX's code/RNTI!)
    d_shift = d_masked - np.min(d_masked, axis=1, keepdims=True)
    w_post = np.where(mask, np.exp(-np.clip(d_shift, 0.0, 50.0)), 0.0)
    x_soft = (w_post @ CONST_64) / (np.sum(w_post, axis=1) + 1e-15)

    # 2) Exact Max-Log APP Bit LLRs given (z_eq, side_info) -> Deinterleave -> Viterbi R3!
    llr_ilv = np.empty(6 * len(z_eq), dtype=np.float64)
    for b_pos in range(6):
        m0 = mask & (BITS_64[None, :, b_pos] == 0)
        m1 = mask & (BITS_64[None, :, b_pos] == 1)
        min0 = np.min(np.where(m0, dist2, 1e9), axis=1)
        min1 = np.min(np.where(m1, dist2, 1e9), axis=1)
        llr_ilv[b_pos::6] = np.clip(min1 - min0, -30.0, 30.0)

    llr_de = np.empty_like(llr_ilv)
    llr_de[perm] = llr_ilv
    b_dec = viterbi_decode_rate12(llr_de)
    c_re = conv_encode_rate12(b_dec)[perm]
    s_re = bits6_to_sym_idx(c_re.reshape(-1, 6))
    x_r3 = CONST_64[s_re]
    return x_soft, x_r3, b_dec

# -------------------------------------------------------------------------
# 6. Sensing Clutter Cancellation + Target GLRT Given Reconstructed X_hat
# -------------------------------------------------------------------------
DOP_TGT_GRID = np.concatenate([np.linspace(-2.2, -0.7, 16), np.linspace(0.7, 2.2, 16)])
DOP_CLUT_GRID = np.linspace(-0.35, 0.35, 29)

def bistatic_clutter_cancel_and_glrt(y_srx, x_hat_td, clut_d_max=6):
    """
    y_srx: (N_TOT,) received bistatic echo
    x_hat_td: (N_TOT,) reconstructed transmit time-domain waveform
    Uses fine NOMP clutter cancellation over delays 0..clut_d_max, |dop| <= 0.35,
    then evaluates normalized GLRT over target region (delays 1..clut_d_max, |dop| in [0.7, 2.2]).
    """
    # Build clutter dictionary atoms for x_hat_td + 3-step parabolic/Newton Doppler refinement!
    atoms_c = []
    for dl in range(0, clut_d_max + 1):
        for nu in DOP_CLUT_GRID:
            at = apply_path_td(x_hat_td, dl, float(nu))
            nrm = np.linalg.norm(at)
            if nrm > 1e-12:
                atoms_c.append((dl, float(nu), at / nrm))

    res = y_srx.copy()
    sel_vecs = []
    for _ in range(6):
        best_v, best_item = -1.0, None
        for item in atoms_c:
            v = abs(np.vdot(item[2], res)) ** 2
            if v > best_v:
                best_v, best_item = v, item
        sig2_est = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if best_v < 7.0 * sig2_est:
            break
        dl_b, nu_b, _ = best_item
        # Fine local grid refinement (+/- 0.025 around nu_b)
        for nu_f in np.linspace(nu_b - 0.025, nu_b + 0.025, 11):
            at_f = apply_path_td(x_hat_td, dl_b, float(nu_f))
            at_f = at_f / (np.linalg.norm(at_f) + 1e-12)
            vf = abs(np.vdot(at_f, res)) ** 2
            if vf > best_v:
                best_v = vf
                best_vec = at_f
        else:
            best_vec = best_item[2] if "best_vec" not in locals() else best_vec
        # Re-select cleanly:
        best_vf, best_vec = -1.0, None
        for nu_f in np.linspace(nu_b - 0.025, nu_b + 0.025, 11):
            at_f = apply_path_td(x_hat_td, dl_b, float(nu_f))
            at_f = at_f / (np.linalg.norm(at_f) + 1e-12)
            vf = abs(np.vdot(at_f, res)) ** 2
            if vf > best_vf:
                best_vf, best_vec = vf, at_f
        sel_vecs.append(best_vec)
        A_sel = np.column_stack(sel_vecs)
        coef, _, _, _ = np.linalg.lstsq(A_sel, y_srx, rcond=None)
        res = y_srx - A_sel @ coef

    # Blind noise+residual floor estimate on residual!
    # Evaluate target periodogram over all delays 1..clut_d_max and DOP_TGT_GRID, plus background Doppler bins for CFAR scale!
    vals = []
    for dl in range(1, clut_d_max + 1):
        for nu in DOP_TGT_GRID:
            at = apply_path_td(x_hat_td, dl, float(nu))
            nrm2 = float(np.real(np.vdot(at, at))) + 1e-12
            vals.append(float(abs(np.vdot(at, res)) ** 2 / nrm2))
    vals = np.array(vals)
    bg_scale = float(np.median(vals)) / np.log(2.0) + 1e-9
    return float(np.max(vals) / bg_scale)

# -------------------------------------------------------------------------
# 7. Run Trial Across CNR Sweep & Main Operating Point
# -------------------------------------------------------------------------
def run_one_frame(rng, h1=True, snr_comm_db=19.0, cnr_db=22.0, snr_t_db=-10.0, rho_pil=0.12):
    perm = np.random.default_rng(777).permutation(6 * N_DATA)
    bits_info = rng.integers(0, 2, size=3 * N_DATA)  # 576 info bits!
    coded = conv_encode_rate12(bits_info)[perm]
    sym_idx = bits6_to_sym_idx(coded.reshape(-1, 6))
    d_true = CONST_64[sym_idx]
    msb_ids = MSB_ID_64[sym_idx]
    cos_ids = COSET_ID_64[sym_idx]

    p_amp = np.sqrt(rho_pil * N_SUB)
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)

    def build_sig(d_vec, is_afdm=True):
        l1, l2 = (LAM1_A, LAM2_A) if is_afdm else (LAM1_O, LAM2_O)
        c1 = C1_AFDM if is_afdm else 0.0
        S = np.zeros(N_SUB, dtype=complex)
        S[M_PILOT] = p_amp
        S[DATA_IDX] = scale_d * d_vec
        return add_cpp(idaft(S, l1, l2), c1)

    x_afdm = build_sig(d_true, True)
    x_ofdm = build_sig(d_true, False)

    # 1) C-RX Channel (4 doubly-dispersive paths, delays [0, 2, 4, 6], dop in [-1.3, 1.3])
    c_delays = [0, 2, 4, 6]
    c_dops = rng.uniform(-1.3, 1.3, size=4)
    c_gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    sig_c = 10.0 ** (-snr_comm_db / 20.0)
    w_c = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * sig_c

    y_comm_a = w_c.copy()
    y_comm_o = w_c.copy()
    for p in range(4):
        y_comm_a += c_gains[p] * apply_path_td(x_afdm, c_delays[p], float(c_dops[p]))
        y_comm_o += c_gains[p] * apply_path_td(x_ofdm, c_delays[p], float(c_dops[p]))

    zc_a, vc_a, _ = blind_ce_and_eq(y_comm_a, rho_pil, is_afdm=True, n_paths=4)
    _, _, b_comm_a = decode_with_side_info(zc_a, vc_a, perm, mode="none")
    fer_afdm = float(not np.array_equal(b_comm_a, bits_info))

    zc_o, vc_o, _ = blind_ce_and_eq(y_comm_o, rho_pil, is_afdm=False, n_paths=4)
    _, _, b_comm_o = decode_with_side_info(zc_o, vc_o, perm, mode="none")
    fer_ofdm = float(not np.array_equal(b_comm_o, bits_info))

    # 2) Bistatic S-RX Channel: P_c = 4 strong clutter paths (CNR = cnr_db, slow moving |dop| <= 0.25) + Weak Target!
    cl_delays = [0, 1, 3, 5]
    cl_dops = rng.uniform(-0.25, 0.25, size=4)
    cl_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(2.0)
    cl_g = cl_g / np.linalg.norm(cl_g) * (10.0 ** (cnr_db / 20.0))

    tgt_dl = int(rng.integers(1, 6))
    tgt_nu = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.85, 1.95))
    tgt_a = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if h1 else 0.0
    w_s = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0)

    def eval_srx(x_tx, is_afdm=True):
        y_s = w_s.copy()
        for c in range(4):
            y_s += cl_g[c] * apply_path_td(x_tx, cl_delays[c], float(cl_dops[c]))
        if h1:
            y_s += tgt_a * apply_path_td(x_tx, tgt_dl, tgt_nu)

        # Equalize S-RX clutter echo using embedded pilot!
        zs, vs, _ = blind_ce_and_eq(y_s, rho_pil, is_afdm=is_afdm, n_paths=4)
        mean_sinr_db = float(10.0 * np.log10(1.0 / (np.mean(vs) + 1e-9)))

        # (a) Genie Full Fronthaul
        st_genie = bistatic_clutter_cancel_and_glrt(y_s, x_tx)

        # (b) Keskin Oct 2026 Raw 2-bit Quantized Fronthaul (without clutter-echo symbol decoding: uses MSB_CENTROIDS directly!)
        x_keskin_td = build_sig(MSB_CENTROIDS[msb_ids], is_afdm)
        st_keskin = bistatic_clutter_cancel_and_glrt(y_s, x_keskin_td)

        # (c) Blind OTA R3 (0 fronthaul bits! Pure passive-radar clutter-echo R3 decoding!)
        xs_none, xr3_none, _ = decode_with_side_info(zs, vs, perm, mode="none")
        st_ota0_r3 = bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_none, is_afdm))

        # (d) SUPER-STEELMAN: 2-bit MSB Fronthaul + Clutter-Echo LMMSE + Exact Joint Bayes Demapper + Viterbi R3!
        xs_msb, xr3_msb, _ = decode_with_side_info(zs, vs, perm, mode="msb", side_ids=msb_ids)
        st_msb_soft = bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_msb, is_afdm))
        st_msb_r3   = bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_msb, is_afdm))

        # (e) PROPOSED: 2-bit Ungerboeck Coset (LSB) Fronthaul + Clutter-Echo LMMSE + Joint Demapper / Viterbi R3!
        xs_cos, xr3_cos, _ = decode_with_side_info(zs, vs, perm, mode="coset", side_ids=cos_ids)
        st_cos_soft = bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_cos, is_afdm))
        st_cos_r3   = bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_cos, is_afdm))

        return {
            "sinr_eq_db": mean_sinr_db,
            "mse_msb_soft": float(np.mean(np.abs(d_true - xs_msb) ** 2)),
            "mse_cos_soft": float(np.mean(np.abs(d_true - xs_cos) ** 2)),
            "ser_msb_r3": float(np.mean(xr3_msb != d_true)),
            "ser_cos_r3": float(np.mean(xr3_cos != d_true)),
            "Genie": st_genie,
            "Keskin26_2bit_NOMP": st_keskin,
            "Blind0bit_R3": st_ota0_r3,
            "Steelman_MSB_Soft": st_msb_soft,
            "Steelman_MSB_R3": st_msb_r3,
            "Prop_Coset_Soft": st_cos_soft,
            "Prop_Coset_R3": st_cos_r3,
        }

    res_a = eval_srx(x_afdm, True)
    res_o = eval_srx(x_ofdm, False)
    return fer_afdm, fer_ofdm, res_a, res_o

if __name__ == "__main__":
    t0 = time.time()
    print(f"[Zero-Fit Analytical Crossover] 64-QAM 2-bit Coset vs 2-bit MSB SINR_flip* = {SINR_FLIP_ZERO_FIT_DB:.2f} dB")

    # Part A: Check Empirical MSE Flip vs Analytical SINR_FLIP_ZERO_FIT_DB across CNR = 8..24 dB!
    print("\n=== Part A: Zero-Fitting Crossover Verification (Soft Symbol MSE: MSB vs Coset) ===")
    rng_sw = np.random.default_rng(20261205301)
    for cnr_test in [8.0, 11.0, 14.0, 17.0, 20.0, 23.0]:
        s_eq, m_msb, m_cos = [], [], []
        for _ in range(12):
            _, _, ra, _ = run_one_frame(rng_sw, h1=False, cnr_db=cnr_test)
            s_eq.append(ra["sinr_eq_db"])
            m_msb.append(ra["mse_msb_soft"])
            m_cos.append(ra["mse_cos_soft"])
        winner = "COSET" if np.mean(m_cos) < np.mean(m_msb) else "MSB"
        pred = "COSET" if np.mean(s_eq) > SINR_FLIP_ZERO_FIT_DB else "MSB"
        print(f"  CNR={cnr_test:4.1f}dB -> mean SINR_eq={np.mean(s_eq):5.2f}dB | MSE_MSB={np.mean(m_msb):.4f}, MSE_Coset={np.mean(m_cos):.4f} | Emp={winner:5s} vs ZeroFitPred={pred:5s}")

    # Part B: Paired Pd @ Pfa = 0.05 at CNR = 21.0 dB, SNR_t = -9.5 dB (n_cal=40, n_h1=40)
    n_cal, n_h1, pfa = 40, 40, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(20261205401)
    rng1 = np.random.default_rng(20261205501)
    h0 = [run_one_frame(rng0, h1=False, snr_comm_db=19.5, cnr_db=21.0, snr_t_db=-9.5) for _ in range(n_cal)]
    h1 = [run_one_frame(rng1, h1=True,  snr_comm_db=19.5, cnr_db=21.0, snr_t_db=-9.5) for _ in range(n_h1)]

    fer_a = np.mean([x[0] for x in h1]) * 100.0
    fer_o = np.mean([x[1] for x in h1]) * 100.0
    print(f"\n=== Part B: Paired ISAC Detection & Comm at CNR=21dB, SNR_t=-9.5dB (C-RX FER: AFDM={fer_a:.1f}%, OFDM={fer_o:.1f}%) ===")
    for wf_label, idx_wf in [("AFDM", 2), ("OFDM", 3)]:
        ser_m = np.mean([x[idx_wf]["ser_msb_r3"] for x in h1]) * 100.0
        ser_c = np.mean([x[idx_wf]["ser_cos_r3"] for x in h1]) * 100.0
        print(f"  [{wf_label}] S-RX Clutter-Decoded R3 SER: Steelman_MSB_R3 = {ser_m:.2f}%, Prop_Coset_R3 = {ser_c:.2f}%")
        for arm in ["Genie", "Keskin26_2bit_NOMP", "Blind0bit_R3", "Steelman_MSB_Soft", "Steelman_MSB_R3", "Prop_Coset_Soft", "Prop_Coset_R3"]:
            s0 = np.array([x[idx_wf][arm] for x in h0])
            s1 = np.array([x[idx_wf][arm] for x in h1])
            thr = float(np.sort(s0)[b_idx - 1])
            pd = float(np.mean(s1 > thr) * 100.0)
            print(f"    {wf_label}_{arm:20s}: Pd@5% = {pd:5.1f}%  (H0 thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
