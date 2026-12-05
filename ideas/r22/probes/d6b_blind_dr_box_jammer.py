#!/usr/bin/env python3
"""Draft d6b end-to-end blind probe:
All-Digital Blind Consistent Subspace-Box Douglas-Rachford (CSB-DR) Reception for
High-Mobility Doubly-Dispersive MIMO with Low-Resolution ADCs under Strong Unknown Jamming.

Anchors:
  [A1] G. Marti, A. Stutz-Tirri & C. Studer, "Fundamental Limits for Jammer-Resilient Communication
       in Finite-Resolution MIMO," Asilomar Oct 2024 (arXiv:2405.05100v2).
  [A2] G. Marti & C. Studer, "Joint Jammer Mitigation and Data Detection (SANDMAN / MAED),"
       arXiv:2510.02021v1 (Oct 2025) — exact QPSK Rayleigh MIMO anti-jamming benchmark.
  [D]  N. T. Thao & M. Vetterli, IEEE TSP 1994; V. K. Goyal, M. Vetterli & N. T. Thao, IEEE TIT 1998
       (Consistent Frame Quantization O(1/B^2) vs Linear Midpoint O(1/B) law).

Evaluates 100% blind end-to-end coded QPSK FER (Rate-1/2 LDPC, ZERO genie H, ZERO genie J, ZERO true sigma^2 leak!)
across a 12 dB high-SNR span (SNR = 16, 22, 28 dB; >= 5 dB span per GATES §4 Floor-Breaking ledger)
at identical 12.5% pilot overhead (32/256) and 100% matched outer semi-blind + LDPC Turbo loops:
  1. Unquant_IRC       : Infinite-bit ADC linear spatial IRC + LMMSE CE + LMMSE + LDPC
  2. Pub_BussIRC_R1R3  : Published Bussgang-IRC with R1-swept AGC clip alpha_agc in {1.6, 2.2, 2.8, 3.4, 4.0}
                         + matched 3-stage Semi-Blind Channel/Jammer refinement + R3 LDPC Turbo
  3. Pub_SANDMAN_R1R3  : Direct port of Marti & Studer (Oct 2025) SANDMAN (joint Grassmannian rank-1 SVD P
                         + QPSK-BOX data detection + R1-swept AGC clip + matched Semi-Blind CE + R3 LDPC Turbo)
  4. R4_NoJamSynth     : Single-component ablation — Douglas-Rachford ADC-Box consistency WITHOUT joint jammer
                         trajectory synthesis u_J w^T inside [L, U] (projects onto {H s} alone after P_perp Q)
  5. Cand_CSB_AFDM     : Blind Consistent Subspace-Box Douglas-Rachford (fixed alpha_agc=2.6) on AFDM
  6. Cand_CSB_OFDM     : Blind Consistent Subspace-Box Douglas-Rachford (fixed alpha_agc=2.6) on OFDM
  7. Cand_CSB_SCFDE    : Blind Consistent Subspace-Box Douglas-Rachford (fixed alpha_agc=2.6) on SC-FDE
  8. Genie_TrueHJ_CSB  : White-box ceiling (true H and true u_J given to CSB-DR)
"""
import time
import numpy as np
from scipy.special import erf, erfc
from concurrent.futures import ProcessPoolExecutor


# ---------------- 1. Anchor Check: Marti, Stutz-Tirri & Studer (Asilomar 2024) Fig. 1 ----------------
def iota_bar_studer24(M_levels, sinr_c):
    a = (M_levels - 1.0) * np.sqrt(sinr_c)
    f_bar = (erf(a / np.sqrt(2.0))
             + np.sqrt(2.0 / np.pi) * a * np.exp(-0.5 * a * a)
             - (a * a) * erfc(a / np.sqrt(2.0)))
    hb = 1.0 if f_bar >= 0.5 else (0.0 if f_bar <= 1e-15 else -f_bar * np.log2(f_bar) - (1.0 - f_bar) * np.log2(1.0 - f_bar))
    return min(np.log2(M_levels), hb + f_bar * np.log2(M_levels - 1.0))


def verify_studer24_anchor():
    paper_markers = {3: 28.0, 4: 37.3, 5: 45.3, 6: 52.8, 7: 60.0, 9: 74.0, 10: 80.8}
    errs, parts = [], []
    for b_bits, target_db in paper_markers.items():
        M = 2 ** b_bits
        lo, hi = 0.0, 100.0
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            if iota_bar_studer24(M, 10.0 ** (-mid / 10.0)) > 2.0:
                lo = mid
            else:
                hi = mid
        errs.append(abs(mid - target_db))
        parts.append(f"{b_bits}b:{mid:.2f}/{target_db:.1f}dB")
    print("[Anchor Studer24 Fig.1] " + " | ".join(parts))
    assert max(errs) < 0.12, f"Anchor mismatch: {errs}"


# ---------------- 2. QPSK Gray (Marti & Studer Oct 2025 Sec. II) & Rate-1/2 Systematic LDPC ----------------
CONST4 = np.array([1.0 + 1.0j, 1.0 - 1.0j, -1.0 + 1.0j, -1.0 - 1.0j], dtype=np.complex128) / np.sqrt(2.0)
BITS4 = np.array([[0, 0], [0, 1], [1, 0], [1, 1]], dtype=np.uint8)
B0_4 = [np.where(BITS4[:, b] == 0)[0] for b in range(2)]
B1_4 = [np.where(BITS4[:, b] == 1)[0] for b in range(2)]
QPSK_BOX_LIM = 1.0 / np.sqrt(2.0)


def make_ldpc(n_bits, rate=0.5, wc=3, seed=202699):
    rng = np.random.default_rng(seed)
    m = int(round(n_bits * (1.0 - rate)))
    k = n_bits - m
    while True:
        H = np.zeros((m, n_bits), dtype=np.uint8)
        rc = np.zeros(m, dtype=int)
        for col in range(n_bits):
            p = np.exp(-0.5 * rc); p /= p.sum()
            rows = rng.choice(m, size=wc, replace=False, p=p)
            H[rows, col] = 1; rc[rows] += 1
        Hw = H.copy()
        ok = True
        for r in range(m):
            pr, pc = -1, -1
            for ct in list(range(k + r, n_bits)) + list(range(0, k + r)):
                cand = np.where(Hw[r:, ct] == 1)[0]
                if len(cand) > 0:
                    pr = r + cand[0]; pc = ct; break
            if pr < 0:
                ok = False; break
            if pr != r: Hw[[r, pr]] = Hw[[pr, r]]
            if pc != k + r:
                Hw[:, [k + r, pc]] = Hw[:, [pc, k + r]]
                H[:, [k + r, pc]] = H[:, [pc, k + r]]
            for o in np.where(Hw[:, k + r] == 1)[0]:
                if o != r: Hw[o] ^= Hw[r]
        if ok:
            break
    chk_cols = [np.where(H[r] == 1)[0] for r in range(m)]
    md = max(len(c) for c in chk_cols)
    C_idx = np.zeros((m, md), dtype=np.int32)
    C_mask = np.zeros((m, md), dtype=bool)
    for r, cols in enumerate(chk_cols):
        C_idx[r, :len(cols)] = cols
        C_mask[r, :len(cols)] = True
    return {"n": n_bits, "k": k, "m": m, "H": H, "A_gf2": Hw[:, :k], "C_idx": C_idx, "C_mask": C_mask}


def ldpc_encode(code, u_bits):
    return np.concatenate([u_bits, (code["A_gf2"] @ u_bits) & 1]).astype(np.uint8)


def ldpc_decode_ms(code, llr_ch, n_iter=22, alpha=0.75):
    C_idx, C_mask = code["C_idx"], code["C_mask"]
    m, deg = C_idx.shape
    L_post = llr_ch.copy()
    R_cv = np.zeros((m, deg), dtype=np.float64)
    for _ in range(n_iter):
        Q = L_post[C_idx] - R_cv
        Qm = np.where(C_mask, Q, 1e30)
        absQ = np.abs(Qm)
        sgn = np.where(C_mask, np.where(Qm >= 0.0, 1.0, -1.0), 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True) * sgn
        idx1 = np.argmin(absQ, axis=1)
        min1 = absQ[np.arange(m), idx1]
        absQ2 = absQ.copy(); absQ2[np.arange(m), idx1] = 1e30
        min2 = np.min(absQ2, axis=1)
        mag = np.where(np.arange(deg)[None, :] == idx1[:, None], min2[:, None], min1[:, None])
        R_new = np.clip(np.where(C_mask, alpha * prod_sgn * mag, 0.0), -25.0, 25.0)
        L_post = llr_ch.copy()
        np.add.at(L_post, C_idx[C_mask], R_new[C_mask])
        L_post = np.clip(L_post, -40.0, 40.0)
        R_cv = R_new
        hard = (L_post < 0.0).astype(np.uint8)
        if np.all(((code["H"] @ hard) & 1) == 0):
            break
    return hard, L_post


def demap_qpsk_llr(x_hat, v_eff):
    v = np.maximum(np.asarray(v_eff, dtype=float), 1e-4)
    # Exact log-MAP QPSK LLR: L_re = 4 * Re(x_hat) / sqrt(2) / v, L_im = 4 * Im(x_hat) / sqrt(2) / v?
    # Check: |x - (+1/sqrt2)|^2 / v - |x - (-1/sqrt2)|^2 / v = -2*sqrt(2)*Re(x)/v => d1 - d0 = +2*sqrt(2)*Re(x)/(v/2) = 4*Re(x)/(sqrt(2)*v) if v is complex noise var!
    # Wait: in d2 = |x_hat - c|^2 / v (where E[|n|^2] = v => log P ~ -|x_hat - c|^2 / v!):
    d2 = np.abs(x_hat[:, None] - CONST4[None, :]) ** 2 / v[:, None]
    llr = np.zeros((len(x_hat), 2), dtype=float)
    for b in range(2):
        llr[:, b] = np.clip(np.min(d2[:, B1_4[b]], axis=1) - np.min(d2[:, B0_4[b]], axis=1), -30.0, 30.0)
    return llr.reshape(-1)


def soft_qpsk(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 2), -25.0, 25.0)
    # Bit 0 = 0 => Re = +1/sqrt2; Bit 0 = 1 => Re = -1/sqrt2 => E[Re] = tanh(L[:,0]/2) / sqrt(2)!
    m_re = np.tanh(0.5 * L[:, 0]) / np.sqrt(2.0)
    m_im = np.tanh(0.5 * L[:, 1]) / np.sqrt(2.0)
    mx = m_re + 1j * m_im
    vx = np.maximum(1.0 - (m_re ** 2 + m_im ** 2), 1e-5)
    return mx, vx


def box_project_qpsk(x):
    return np.clip(np.real(x), -QPSK_BOX_LIM, QPSK_BOX_LIM) + 1j * np.clip(np.imag(x), -QPSK_BOX_LIM, QPSK_BOX_LIM)


# ---------------- 3. Waveforms & Doubly-Dispersive Pilot Basis (N=256, 32 Pilot/Guard = 12.5%) ----------------
N_SUB = 256
N_DATA = 224
LDPC_CODE = make_ldpc(N_DATA * 2, rate=0.5, wc=3, seed=202699)

C1_AF = 5.0 / (2.0 * N_SUB)
C2_AF = 1.0 / (2.0 * np.pi * N_SUB)
n_vec = np.arange(N_SUB)
LAM1 = np.exp(-1j * 2.0 * np.pi * C1_AF * (n_vec ** 2))
LAM2 = np.exp(-1j * 2.0 * np.pi * C2_AF * (n_vec ** 2))

def afdm_mod(x):
    return LAM1.conj() * (np.fft.ifft(LAM2.conj() * x) * np.sqrt(N_SUB))

def afdm_demod(r):
    return LAM2 * (np.fft.fft(LAM1 * r) / np.sqrt(N_SUB))

def ofdm_mod(x):
    return np.fft.ifft(x) * np.sqrt(N_SUB)

def ofdm_demod(r):
    return np.fft.fft(r) / np.sqrt(N_SUB)


def build_simo_ltv(B_ant, delays, nu_paths, H_gains, is_afdm=False):
    mats = np.zeros((B_ant, N_SUB, N_SUB), dtype=np.complex128)
    idx = np.arange(N_SUB)
    for p, (d, nu) in enumerate(zip(delays, nu_paths)):
        col = (idx - d) % N_SUB
        ph = np.exp(1j * 2.0 * np.pi * nu * idx / N_SUB)
        if is_afdm and d > 0:
            wm = idx < d
            ph[wm] *= np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 + 2.0 * N_SUB * (idx[wm] - d)))
        for b in range(B_ant):
            mats[b, idx, col] += H_gains[b, p] * ph
    return mats


AF_PILOT_M0 = 17
AF_OBS_MASK = np.arange(4, 20)
AF_SILENT_MASK = np.arange(21, 27)
AF_DATA_IDX = np.arange(32, N_SUB)
E_PILOT = 32.0

x_af_pil = np.zeros(N_SUB, dtype=np.complex128); x_af_pil[AF_PILOT_M0] = np.sqrt(E_PILOT)
S_PIL_AF = afdm_mod(x_af_pil)
E_D_AF = np.zeros((N_SUB, N_DATA), dtype=np.complex128); E_D_AF[AF_DATA_IDX, np.arange(N_DATA)] = 1.0
U_D_AF = LAM1.conj()[:, None] * (np.fft.ifft(LAM2.conj()[:, None] * E_D_AF, axis=0) * np.sqrt(N_SUB))

OF_PILOT_IDX = np.arange(0, N_SUB, 8)
OF_DATA_IDX = np.array([k for k in range(N_SUB) if k % 8 != 0])
x_of_pil = np.zeros(N_SUB, dtype=np.complex128)
x_of_pil[OF_PILOT_IDX] = np.exp(1j * np.pi * (np.arange(32) ** 2) / 32.0)
S_PIL_OF = ofdm_mod(x_of_pil)
E_D_OF = np.zeros((N_SUB, N_DATA), dtype=np.complex128); E_D_OF[OF_DATA_IDX, np.arange(N_DATA)] = 1.0
U_D_OF = np.fft.ifft(E_D_OF, axis=0) * np.sqrt(N_SUB)

SC_PILOT_MASK = np.zeros(N_SUB, dtype=bool)
SC_CLEAN_PIL_IDX = []
for blk_k in range(4):
    SC_PILOT_MASK[blk_k * 64 : blk_k * 64 + 8] = True
    SC_CLEAN_PIL_IDX.extend(range(blk_k * 64 + 2, blk_k * 64 + 8))
SC_CLEAN_PIL_IDX = np.array(SC_CLEAN_PIL_IDX, dtype=int)
SC_DATA_IDX = np.where(~SC_PILOT_MASK)[0]
S_PIL_SC = np.zeros(N_SUB, dtype=np.complex128)
for blk_k in range(4):
    qz = np.arange(8)
    S_PIL_SC[blk_k * 64 : blk_k * 64 + 8] = np.exp(1j * np.pi * (blk_k + 1) * (qz ** 2) / 8.0)
U_D_SC = np.zeros((N_SUB, N_DATA), dtype=np.complex128); U_D_SC[SC_DATA_IDX, np.arange(N_DATA)] = 1.0


def build_pilot_dict(s_pil, is_afdm=False):
    delays_cand = [0, 1, 2]
    nu_grid = np.linspace(-2.0, 2.0, 41)
    idx = np.arange(N_SUB)
    cols_td, cols_xf, meta = [], [], []
    for d in delays_cand:
        c_idx = (idx - d) % N_SUB
        sh = s_pil[c_idx].copy()
        if is_afdm and d > 0:
            wm = idx < d
            sh[wm] *= np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 + 2.0 * N_SUB * (idx[wm] - d)))
        for nu in nu_grid:
            atom_td = sh * np.exp(1j * 2.0 * np.pi * nu * idx / N_SUB)
            cols_td.append(atom_td)
            cols_xf.append(afdm_demod(atom_td) if is_afdm else ofdm_demod(atom_td))
            meta.append((d, nu))
    return np.column_stack(cols_td), np.column_stack(cols_xf), meta

PHI_TD_AF, PHI_DAFT_AF, META_AF = build_pilot_dict(S_PIL_AF, is_afdm=True)
PHI_TD_OF, PHI_DFT_OF, META_OF = build_pilot_dict(S_PIL_OF, is_afdm=False)
PHI_TD_SC, _, META_SC = build_pilot_dict(S_PIL_SC, is_afdm=False)


# ---------------- 4. Uniform Mid-Riser Quantizer (Blind RMS AGC) ----------------
def quantize_adc(Y, n_bits, alpha_agc):
    rms = np.sqrt(0.5 * np.mean(np.abs(Y) ** 2, axis=1))[:, None]
    vc = alpha_agc * np.maximum(rms, 1e-6)
    M = 2 ** n_bits
    delta = 2.0 * vc / M

    def q_rail(yr):
        idx = np.clip(np.floor((yr + vc) / delta).astype(int), 0, M - 1)
        mid = -vc + (idx + 0.5) * delta
        lo = np.where(idx == 0, -1e9, -vc + idx * delta)
        hi = np.where(idx == M - 1, 1e9, -vc + (idx + 1) * delta)
        return mid, lo, hi

    mr, lr, ur = q_rail(np.real(Y))
    mi, li, ui = q_rail(np.imag(Y))
    return mr + 1j * mi, lr, ur, li, ui


# ---------------- 5. Shared Blind Channel Estimation & Semi-Blind Full-Frame Refiner (100% Matched Across All Arms!) ----------------
def estimate_channel_regularized_mmv(Y_null, wf_mode, n_paths=3):
    """Regularized MMV-OMP channel estimator with blind noise floor estimated from silent/residual DoFs!"""
    B = Y_null.shape[0]
    if wf_mode == "afdm":
        Y_xf = np.array([afdm_demod(Y_null[b]) for b in range(B)])
        Obs = Y_xf[:, AF_OBS_MASK]
        sig2_q = float(np.mean(np.abs(Y_xf[:, AF_SILENT_MASK]) ** 2))
        Dict = PHI_DAFT_AF[AF_OBS_MASK, :]
        meta, is_af = META_AF, True
    elif wf_mode == "ofdm":
        Y_xf = np.array([ofdm_demod(Y_null[b]) for b in range(B)])
        Obs = Y_xf[:, OF_PILOT_IDX]
        # Initial rough residual on high-order finite differences across pilots for blind noise floor:
        d2_obs = Obs[:, 2:] - 2.0 * Obs[:, 1:-1] + Obs[:, :-2]
        sig2_q = float(np.mean(np.abs(d2_obs) ** 2) / 6.0)
        Dict = PHI_DFT_OF[OF_PILOT_IDX, :]
        meta, is_af = META_OF, False
    else:
        Obs = Y_null[:, SC_CLEAN_PIL_IDX]
        Dict = PHI_TD_SC[SC_CLEAN_PIL_IDX, :]
        # Orthogonal projection residual of Obs onto Dict span gives blind noise floor:
        P_dict = Dict @ np.linalg.pinv(Dict)
        res_orth = Obs - Obs @ P_dict.T
        dof_sc = max(Obs.shape[1] - np.linalg.matrix_rank(Dict), 4)
        sig2_q = float(np.mean(np.sum(np.abs(res_orth) ** 2, axis=1) / dof_sc))
        meta, is_af = META_SC, False

    sig2_q = max(sig2_q, 1e-4)
    col_n2 = np.sum(np.abs(Dict) ** 2, axis=0) + 1e-12
    sel = []
    res = Obs.copy()
    Cs = None
    for _ in range(n_paths):
        corr = np.sum(np.abs(res @ Dict.conj()) ** 2, axis=0) / col_n2
        for s0 in sel:
            corr[s0] = -1.0
        sel.append(int(np.argmax(corr)))
        Ds = Dict[:, sel]
        # Matched LMMSE regularization: path variance ~ 1/K_s, noise variance = sig2_q
        Gram = Ds.conj().T @ Ds + (sig2_q * len(sel)) * np.eye(len(sel))
        Cs = (Obs @ Ds.conj()) @ np.linalg.inv(Gram)
        res = Obs - Cs @ Ds.T

    H_est = build_simo_ltv(B, [meta[k][0] for k in sel], [meta[k][1] for k in sel], Cs, is_afdm=is_af)
    return H_est, sig2_q, sel


def refine_channel_semiblind(Y_null_clean, s_hat_td, sel, wf_mode, sig2_reg=2.0):
    """Given full-frame jammer-nulled observation Y_null_clean (B x N) and estimated time-domain signal s_hat_td (N,),
    re-estimate the K_s path gains per antenna using ALL N=256 samples (+9 dB SNR boost over pilot-only)!"""
    B = Y_null_clean.shape[0]
    meta = META_AF if wf_mode == "afdm" else (META_OF if wf_mode == "ofdm" else META_SC)
    is_af = (wf_mode == "afdm")
    idx = np.arange(N_SUB)
    B_sh = []
    for k_sel in sel:
        d_s, nu_s = meta[k_sel]
        sh = s_hat_td[(idx - d_s) % N_SUB].copy()
        if is_af and d_s > 0:
            wm = idx < d_s
            sh[wm] *= np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 + 2.0 * N_SUB * (idx[wm] - d_s)))
        B_sh.append(sh * np.exp(1j * 2.0 * np.pi * nu_s * idx / N_SUB))
    B_sh = np.column_stack(B_sh)  # (N, K_s)
    Gram = B_sh.conj().T @ B_sh + (sig2_reg * len(sel)) * np.eye(len(sel))
    Cs_new = (Y_null_clean @ B_sh.conj()) @ np.linalg.inv(Gram)
    return build_simo_ltv(B, [meta[k][0] for k in sel], [meta[k][1] for k in sel], Cs_new, is_afdm=is_af)


def decode_from_symbol_est(x_est, PH_d, yp_vec, inv_perm):
    pwr = float(np.mean(np.abs(x_est) ** 2))
    if pwr > 0.05:
        x_est = x_est / np.sqrt(pwr)
    # Blind post-equalization noise variance from distance to nearest QPSK constellation point:
    q_hard = (np.where(np.real(x_est) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(x_est) >= 0, 1.0, -1.0)) / np.sqrt(2.0)
    v_emp = float(np.mean(np.abs(x_est - q_hard) ** 2))
    v_use = np.clip(v_emp, 0.02, 1.5)
    llr = demap_qpsk_llr(x_est, np.full(N_DATA, v_use))[inv_perm]
    return ldpc_decode_ms(LDPC_CODE, llr)


# ---------------- 6. Matched Baselines (Pub_BussIRC_R1R3, Pub_SANDMAN_R1R3, R4_NoJamSynth) ----------------
def run_bussgang_irc_r3(Q_obs, wf_mode, s_pil, U_d, inv_perm, perm, n_stages=3):
    B = Q_obs.shape[0]
    R_qq = (Q_obs @ Q_obs.conj().T) / N_SUB
    _, eu = np.linalg.eigh(R_qq)
    u_dom = eu[:, -1]
    Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())
    Y_null = Pp @ Q_obs
    H_cur, sig2_q, sel = estimate_channel_regularized_mmv(Y_null, wf_mode)

    hard = None
    for stg in range(n_stages):
        H_d = np.matmul(H_cur, U_d)
        r_pil = np.einsum("bnm,m->bn", H_cur, s_pil)
        PH_d = np.einsum("bk,knd->bnd", Pp, H_d).reshape(B * N_SUB, N_DATA)
        AHA = PH_d.conj().T @ PH_d
        yp_vec = (Y_null - Pp @ r_pil).reshape(-1)
        x_mmse = np.linalg.solve(AHA + sig2_q * np.eye(N_DATA), PH_d.conj().T @ yp_vec)
        hard, L_post = decode_from_symbol_est(x_mmse, PH_d, yp_vec, inv_perm)
        if np.all(((LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard
        # R3 Semi-Blind + LDPC Soft-Symbol Turbo update (identical outer loop to CSB-DR!):
        x_soft, _ = soft_qpsk(L_post[perm])
        s_hat = s_pil + U_d @ x_soft
        E_j = Q_obs - np.einsum("bnm,m->bn", H_cur, s_hat)
        u_svd, _, _ = np.linalg.svd(E_j, full_matrices=False)
        u_dom = u_svd[:, 0]
        Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())
        Y_null = Pp @ Q_obs
        H_cur = refine_channel_semiblind(Y_null, s_hat, sel, wf_mode, sig2_reg=max(sig2_q, 0.5))
    return hard


def run_sandman_quant_r3(Q_obs, wf_mode, s_pil, U_d, inv_perm, perm, n_stages=3):
    """Marti & Studer (Oct 2025) SANDMAN on quantized Q_obs + matched Semi-Blind CE + R3 LDPC Turbo."""
    B = Q_obs.shape[0]
    R_qq = (Q_obs @ Q_obs.conj().T) / N_SUB
    _, eu = np.linalg.eigh(R_qq)
    u_dom = eu[:, -1]
    Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())
    H_cur, sig2_q, sel = estimate_channel_regularized_mmv(Pp @ Q_obs, wf_mode)

    x_cur = np.zeros(N_DATA, dtype=np.complex128)
    hard = None
    for stg in range(n_stages):
        H_d = np.matmul(H_cur, U_d)
        r_pil = np.einsum("bnm,m->bn", H_cur, s_pil)
        PH_d = np.einsum("bk,knd->bnd", Pp, H_d).reshape(B * N_SUB, N_DATA)
        AHA = PH_d.conj().T @ PH_d
        L_lip = float(np.max(np.linalg.eigvalsh(AHA))) + 1e-6
        yp_vec = (Pp @ (Q_obs - r_pil)).reshape(-1)
        AHy = PH_d.conj().T @ yp_vec
        for _ in range(15):
            x_cur = box_project_qpsk(x_cur - (1.0 / L_lip) * (AHA @ x_cur - AHy))
        hard, L_post = decode_from_symbol_est(x_cur, PH_d, yp_vec, inv_perm)
        if np.all(((LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard
        # SANDMAN Grassmannian SVD update + matched Semi-Blind CE + LDPC soft warm-start:
        x_soft, _ = soft_qpsk(L_post[perm])
        x_cur = 0.5 * x_cur + 0.5 * x_soft
        s_hat = s_pil + U_d @ x_cur
        E_j = Q_obs - np.einsum("bnm,m->bn", H_cur, s_hat)
        u_svd, _, _ = np.linalg.svd(E_j, full_matrices=False)
        u_dom = u_svd[:, 0]
        Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())
        H_cur = refine_channel_semiblind(Pp @ Q_obs, s_hat, sel, wf_mode, sig2_reg=max(sig2_q, 0.5))
    return hard


# ---------------- 7. Candidate: Blind Consistent Subspace-Box Douglas-Rachford (CSB-DR) ----------------
def run_blind_csb_dr(Q_mid, lr, ur, li, ui, wf_mode, s_pil, U_d, inv_perm, perm,
                     true_H=None, true_uJ=None, no_jam_synth_ablation=False, n_stages=3, dr_iters=35):
    """Blind Consistent Subspace-Box Douglas-Rachford (CSB-DR):
    Reconstructs consistent pre-ADC matrix Y_box in [L, U] cap { H_cur(s_pil + U_d x) + u_dom w^T }
    using exact Euclidean subspace projections (unitary Douglas-Rachford reflector!) and refines (u_dom, H_cur)
    across 3 matched outer stages (same outer stage count as Pub_BussIRC_R1R3 & Pub_SANDMAN_R1R3!)."""
    B = Q_mid.shape[0]
    if true_uJ is not None:
        u_dom = true_uJ / np.linalg.norm(true_uJ)
    else:
        R_qq = (Q_mid @ Q_mid.conj().T) / N_SUB
        _, eu = np.linalg.eigh(R_qq)
        u_dom = eu[:, -1]
    Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())

    if true_H is not None:
        H_cur = true_H.copy()
        sig2_q = 0.05
        sel = None
    else:
        H_cur, sig2_q, sel = estimate_channel_regularized_mmv(Pp @ Q_mid, wf_mode)

    Z_aux = Q_mid.copy()
    hard = None
    eff_stages = 1 if (true_H is not None and true_uJ is not None) else n_stages

    for stg in range(eff_stages):
        H_d = np.matmul(H_cur, U_d)
        r_pil = np.einsum("bnm,m->bn", H_cur, s_pil)
        PH_d = np.einsum("bk,knd->bnd", Pp, H_d).reshape(B * N_SUB, N_DATA)
        reg_s = 0.4 if (stg == 0 and true_H is None) else 0.05
        Gram = PH_d.conj().T @ PH_d + reg_s * np.eye(N_DATA)
        P_inv = np.linalg.solve(Gram, PH_d.conj().T)

        iters_this = dr_iters * 2 if eff_stages == 1 else dr_iters
        for _ in range(iters_this):
            Y_box = np.clip(np.real(Z_aux), lr, ur) + 1j * np.clip(np.imag(Z_aux), li, ui)
            R_ref = 2.0 * Y_box - Z_aux
            x_ls = P_inv @ (Pp @ (R_ref - r_pil)).reshape(-1)
            Hs = r_pil + np.einsum("bnd,d->bn", H_d, x_ls)
            if no_jam_synth_ablation:
                # R4 single-component ablation: omit nuisance jammer synthesis u_dom w^T inside [L, U]!
                Y_sub = Hs
            else:
                Y_sub = Hs + np.outer(u_dom, np.conj(u_dom) @ (R_ref - Hs))
            Z_aux = Z_aux + 0.9 * (Y_sub - Y_box)

        Y_box = np.clip(np.real(Z_aux), lr, ur) + 1j * np.clip(np.imag(Z_aux), li, ui)
        yp_vec = (Pp @ (Y_box - r_pil)).reshape(-1)
        x_cur = P_inv @ yp_vec
        hard, L_post = decode_from_symbol_est(x_cur, PH_d, yp_vec, inv_perm)
        if np.all(((LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard

        if stg < eff_stages - 1:
            x_soft, _ = soft_qpsk(L_post[perm])
            pwr = float(np.mean(np.abs(x_cur) ** 2))
            x_n = x_cur / np.sqrt(max(pwr, 0.05))
            s_hat = s_pil + U_d @ box_project_qpsk(0.5 * x_n + 0.5 * x_soft)
            if true_uJ is None:
                E_j = Y_box - np.einsum("bnm,m->bn", H_cur, s_hat)
                u_svd, _, _ = np.linalg.svd(E_j, full_matrices=False)
                u_dom = u_svd[:, 0]
                Pp = np.eye(B) - np.outer(u_dom, u_dom.conj())
            if true_H is None:
                H_cur = refine_channel_semiblind(Pp @ Y_box, s_hat, sel, wf_mode, sig2_reg=1.5)

    return hard


def run_one_frame(args):
    f_idx, B_ant, n_bits_adc, jsr_db, snr_db, seed_base = args
    rng = np.random.default_rng(seed_base + f_idx * 1009)

    sigma_n2 = 10.0 ** (-snr_db / 10.0)
    rho_jam = 10.0 ** (jsr_db / 10.0)

    u_bits = rng.integers(0, 2, size=LDPC_CODE["k"], dtype=np.uint8)
    cw_bits = ldpc_encode(LDPC_CODE, u_bits)
    perm = rng.permutation(len(cw_bits))
    inv_perm = np.argsort(perm)
    b_mat = cw_bits[perm].reshape(N_DATA, 2)
    sym_idx = np.array([int(np.where(np.all(BITS4 == b_mat[n], axis=1))[0][0]) for n in range(N_DATA)])
    x_data = CONST4[sym_idx]

    delays_true = [0, 1, 2]
    pdp = np.array([0.5, 0.3, 0.2])
    H_gains = ((rng.standard_normal((B_ant, 3)) + 1j * rng.standard_normal((B_ant, 3))) / np.sqrt(2.0)) * np.sqrt(pdp)[None, :]
    nu_true = rng.uniform(-1.8, 1.8, size=3)

    H_af = build_simo_ltv(B_ant, delays_true, nu_true, H_gains, is_afdm=True)
    H_lin = build_simo_ltv(B_ant, delays_true, nu_true, H_gains, is_afdm=False)

    j_vec = (rng.standard_normal(B_ant) + 1j * rng.standard_normal(B_ant)) / np.sqrt(2.0)
    nu_j = rng.uniform(-2.0, 2.0)
    w_jam = (rng.standard_normal(N_SUB) + 1j * rng.standard_normal(N_SUB)) / np.sqrt(2.0) * np.sqrt(rho_jam)
    Z_jam = np.outer(j_vec, w_jam * np.exp(1j * 2.0 * np.pi * nu_j * np.arange(N_SUB) / N_SUB))
    Noise = (rng.standard_normal((B_ant, N_SUB)) + 1j * rng.standard_normal((B_ant, N_SUB))) / np.sqrt(2.0) * np.sqrt(sigma_n2)

    Y_af = np.einsum("bnm,m->bn", H_af, S_PIL_AF + U_D_AF @ x_data) + Z_jam + Noise
    Y_of = np.einsum("bnm,m->bn", H_lin, S_PIL_OF + U_D_OF @ x_data) + Z_jam + Noise
    Y_sc = np.einsum("bnm,m->bn", H_lin, S_PIL_SC + U_D_SC @ x_data) + Z_jam + Noise

    def is_err(hard_cw):
        return int(not np.array_equal(hard_cw[:LDPC_CODE["k"]], u_bits))

    out = {}
    out["Unquant_IRC"] = is_err(run_bussgang_irc_r3(Y_af, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm, n_stages=1))

    # R1 parameter sweep over AGC clipping factor alpha_agc in {1.6, 2.2, 2.8, 3.4, 4.0} for BOTH published rivals:
    alphas = [1.6, 2.2, 2.8, 3.4, 4.0]
    for a_idx, alpha_try in enumerate(alphas):
        Q_b, _, _, _, _ = quantize_adc(Y_af, n_bits_adc, alpha_try)
        out[f"Buss_a{a_idx}"] = is_err(run_bussgang_irc_r3(Q_b, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm, n_stages=3))
        out[f"SAND_a{a_idx}"] = is_err(run_sandman_quant_r3(Q_b, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm, n_stages=3))

    # Fixed alpha_agc = 2.6 for R4 ablation, Candidates (AFDM, OFDM, SCFDE), and Genie ceiling:
    Q_af, lr_af, ur_af, li_af, ui_af = quantize_adc(Y_af, n_bits_adc, 2.6)
    Q_of, lr_of, ur_of, li_of, ui_of = quantize_adc(Y_of, n_bits_adc, 2.6)
    Q_sc, lr_sc, ur_sc, li_sc, ui_sc = quantize_adc(Y_sc, n_bits_adc, 2.6)

    out["R4_NoJamSynth"] = is_err(run_blind_csb_dr(
        Q_af, lr_af, ur_af, li_af, ui_af, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm, no_jam_synth_ablation=True
    ))
    out["Cand_CSB_AFDM"] = is_err(run_blind_csb_dr(Q_af, lr_af, ur_af, li_af, ui_af, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm))
    out["Cand_CSB_OFDM"] = is_err(run_blind_csb_dr(Q_of, lr_of, ur_of, li_of, ui_of, "ofdm", S_PIL_OF, U_D_OF, inv_perm, perm))
    out["Cand_CSB_SCFDE"] = is_err(run_blind_csb_dr(Q_sc, lr_sc, ur_sc, li_sc, ui_sc, "scfde", S_PIL_SC, U_D_SC, inv_perm, perm))
    out["Genie_TrueHJ_CSB"] = is_err(run_blind_csb_dr(
        Q_af, lr_af, ur_af, li_af, ui_af, "afdm", S_PIL_AF, U_D_AF, inv_perm, perm, true_H=H_af, true_uJ=j_vec
    ))
    return out


def main():
    t0 = time.time()
    verify_studer24_anchor()

    n_frames = 48
    configs = [
        (32, 3, 28.0),  # B=32 Rx, 3-bit ADC, JSR=+28 dB, QPSK rate-1/2 LDPC
        (32, 2, 22.0),  # B=32 Rx, 2-bit ADC, JSR=+22 dB, QPSK rate-1/2 LDPC
        (24, 3, 26.0),  # B=24 Rx, 3-bit ADC, JSR=+26 dB, QPSK rate-1/2 LDPC
    ]
    for (B_ant, n_bits, jsr_db) in configs:
        print(f"\n=== Blind Coded QPSK (Rate-1/2 LDPC): B={B_ant} Rx, {n_bits}-bit ADC, Unknown Moving Jammer JSR=+{jsr_db:.0f}dB ({n_frames} frames) ===")
        for snr_db in [16.0, 22.0, 28.0]:
            tasks = [(i, B_ant, n_bits, jsr_db, snr_db, 2026950 + B_ant * 100 + n_bits * 1000 + int(snr_db) * 10)
                     for i in range(n_frames)]
            with ProcessPoolExecutor(max_workers=16) as ex:
                outs = list(ex.map(run_one_frame, tasks))

            buss_grid = [np.mean([o[f"Buss_a{k}"] for o in outs]) for k in range(5)]
            sand_grid = [np.mean([o[f"SAND_a{k}"] for o in outs]) for k in range(5)]
            buss_best = min(buss_grid)
            sand_best = min(sand_grid)
            csb_af = np.mean([o["Cand_CSB_AFDM"] for o in outs])
            ratio = min(buss_best, sand_best) / max(csb_af, 1e-4)
            print(
                f"SNR={snr_db:4.1f}dB | Unq={np.mean([o['Unquant_IRC'] for o in outs]):.3f} "
                f"PubBuss(R1)={buss_best:.3f} PubSAND(R1)={sand_best:.3f} R4_NoJam={np.mean([o['R4_NoJamSynth'] for o in outs]):.3f} | "
                f"CSB_AFDM={csb_af:.3f} "
                f"CSB_OFDM={np.mean([o['Cand_CSB_OFDM'] for o in outs]):.3f} "
                f"CSB_SCFDE={np.mean([o['Cand_CSB_SCFDE'] for o in outs]):.3f} | "
                f"GenieHJ={np.mean([o['Genie_TrueHJ_CSB'] for o in outs]):.3f} | FloorMult={ratio:.2f}x",
                flush=True
            )
    print(f"\nTotal elapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
