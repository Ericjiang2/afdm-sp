import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import numpy as np
from m_probe_d8_keskin_coset_bistatic_isac import (
    CONST_64, BITS_64, MSB_ID_64, COSET_ID_64, MSB_CENTROIDS, bits6_to_sym_idx
)
from m_probe_d8b_clean_verify import (
    N_SUB, N_CPP, N_TOT, C1_AFDM, LAM1_A, LAM2_A, LAM1_O, LAM2_O,
    M_PILOT, GUARD_WIN, DATA_IDX, N_DATA, SINR_FLIP_ZERO_FIT_DB,
    idaft, daft, add_cpp
)
from m_probe_d8c_rate34_steelman_duel import (
    conv_encode_rate34, decode_rate34_all_modes
)

# -------------------------------------------------------------------------
# 1. Hill-Climbing / Simulated Annealing Opponent on Arbitrary 64->4 Partitions
#    (FUNNEL.md line 34 requirement for discrete constructions!)
# -------------------------------------------------------------------------
def verify_hillclimb_partition():
    rng = np.random.default_rng(12345)
    # Objective: maximize worst-bin (or harmonic-mean) intra-bin squared minimum distance,
    # AND directly evaluate soft Bayesian MMSE symbol error at SINR = 14 dB!
    z_w = (rng.standard_normal(10000) + 1j * rng.standard_normal(10000)) / np.sqrt(2.0)
    s_true = rng.integers(0, 64, size=10000)
    x_true = CONST_64[s_true]
    v_test = 10.0 ** (-14.0 / 10.0)
    z_obs = x_true + np.sqrt(v_test) * z_w
    dist2_obs = np.abs(z_obs[:, None] - CONST_64[None, :]) ** 2 / v_test

    def eval_mse_partition(part_64):
        b_ids = part_64[s_true]
        mask = (part_64[None, :] == b_ids[:, None])
        dm = np.where(mask, dist2_obs, 1e9)
        dm -= np.min(dm, axis=1, keepdims=True)
        w = np.where(mask, np.exp(-np.clip(dm, 0.0, 40.0)), 0.0)
        xh = (w @ CONST_64) / (np.sum(w, axis=1) + 1e-15)
        return float(np.mean(np.abs(x_true - xh) ** 2))

    # Fast proxy for hill-climbing: min pairwise d^2 across all 4 bins (plus tie-break sum 1/d^2)
    D2_all = np.abs(CONST_64[:, None] - CONST_64[None, :]) ** 2

    def fast_obj(part_64):
        min_d2 = 1e9
        inv_sum = 0.0
        for b in range(4):
            idx = np.where(part_64 == b)[0]
            if len(idx) < 2:
                return -1e9
            sub = D2_all[np.ix_(idx, idx)].copy()
            np.fill_diagonal(sub, 1e9)
            md = float(np.min(sub))
            if md < min_d2:
                min_d2 = md
            inv_sum += float(np.sum(1.0 / sub))
        return min_d2 - 1e-4 * inv_sum

    best_hc_part = None
    best_hc_val = -1e9
    for restart in range(15):
        p = np.repeat(np.arange(4), 16)
        rng.shuffle(p)
        cur_v = fast_obj(p)
        for step in range(800):
            i, j = rng.integers(0, 64, size=2)
            if p[i] == p[j]:
                continue
            p[i], p[j] = p[j], p[i]
            nv = fast_obj(p)
            temp = 0.02 * (1.0 - step / 800.0) + 1e-5
            if nv >= cur_v or rng.random() < np.exp((nv - cur_v) / temp):
                cur_v = nv
            else:
                p[i], p[j] = p[j], p[i]
        if cur_v > best_hc_val:
            best_hc_val = cur_v
            best_hc_part = p.copy()

    mse_msb = eval_mse_partition(MSB_ID_64)
    mse_hc  = eval_mse_partition(best_hc_part)
    mse_cos = eval_mse_partition(COSET_ID_64)
    d2_cos = min(np.min(D2_all[np.ix_(COSET_ID_64==b, COSET_ID_64==b)] + np.eye(16)*1e9) for b in range(4))
    d2_hc  = min(np.min(D2_all[np.ix_(best_hc_part==b, best_hc_part==b)] + np.eye(16)*1e9) for b in range(4))
    print(f"[Hill-Climbing 64->4 Partition Check @ SINR=14dB]:")
    print(f"  Min intra-bin d^2: MSB={2/21:.4f}, HillClimb={d2_hc:.4f}, Exact_GrayCoset={d2_cos:.4f} (= 4*d_min^2 = {8/21:.4f} EXACT UPPER BOUND!)")
    print(f"  Soft Symbol MSE  : MSB={mse_msb:.5f}, HillClimb={mse_hc:.5f}, Exact_GrayCoset={mse_cos:.5f}")
    return best_hc_part

# -------------------------------------------------------------------------
# 2. True Continuous-Time OSR=8 RRC(beta=0.25) Two-Block Linear Convolution!
#    Continuous non-integer fractional delays tau in [0.0, 5.5] samples + IBI from previous block!
# -------------------------------------------------------------------------
OSR = 8
SPAN_SYM = 8  # +/- 8 symbols RRC filter

def rrc_filter(beta=0.25, osr=OSR, span=SPAN_SYM):
    t = np.arange(-span * osr, span * osr + 1, dtype=np.float64) / osr
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 - beta + 4.0 * beta / np.pi
        elif abs(abs(ti) - 1.0 / (4.0 * beta)) < 1e-12:
            h[i] = (beta / np.sqrt(2.0)) * ((1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * beta)) + (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * beta)))
        else:
            num = np.sin(np.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * np.cos(np.pi * ti * (1.0 + beta))
            den = np.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den
    return h / np.sqrt(np.sum(h ** 2))

H_RRC = rrc_filter(0.25)
GRP_DELAY = len(H_RRC) // 2  # 64 OSR samples

def tx_dac_rrc(x_2blocks):
    # x_2blocks: length 2 * N_TOT -> upsample by OSR & filter by H_RRC
    up = np.zeros(len(x_2blocks) * OSR, dtype=np.complex128)
    up[::OSR] = x_2blocks * np.sqrt(OSR)
    return np.convolve(up, H_RRC, mode="same")

def channel_and_rx_adc_rrc(s_ct, delays_frac, dops_norm, gains, noise_1block):
    """
    s_ct: continuous OSR=8 stream covering [prev_block, curr_block] (length 2 * N_TOT * OSR)
    delays_frac: continuous fractional delays in baseband sample units (e.g. 2.37 samples -> round(2.37*8) OSR samples + Lagrange interp!)
    Returns sampled baseband block 2 of length N_TOT!
    """
    L_ct = len(s_ct)
    y_ct = np.zeros(L_ct, dtype=np.complex128)
    # Time index relative to start of useful part of Block 2 (at index (N_TOT + N_CPP) * OSR)
    t_osr = (np.arange(L_ct, dtype=np.float64) - (N_TOT + N_CPP) * OSR) / OSR
    for tau, nu, g in zip(delays_frac, dops_norm, gains):
        # Exact fractional delay via FFT phase ramp on s_ct (sub-OSR continuous precision!)
        freqs = np.fft.fftfreq(L_ct) * OSR  # cycles per baseband sample
        s_del = np.fft.ifft(np.fft.fft(s_ct) * np.exp(-1j * 2.0 * np.pi * freqs * tau))
        # Zero causal boundary before start of Block 1
        n_zero = int(np.ceil(max(tau, 0.0) * OSR))
        if n_zero > 0:
            s_del[:n_zero] = 0.0
        y_ct += g * s_del * np.exp(1j * 2.0 * np.pi * nu * t_osr / N_SUB)

    # Matched RX RRC filter + downsample at OSR=8 for Block 2 [N_TOT .. 2*N_TOT - 1]
    y_mf = np.convolve(y_ct, H_RRC, mode="same") / np.sqrt(OSR)
    y_blk2 = y_mf[N_TOT * OSR : 2 * N_TOT * OSR : OSR]
    return y_blk2 + noise_1block

# Build fractional-delay dictionary for blind pilot CE under OSR=8 RRC!
TAU_CAND_FRAC = np.linspace(0.0, 6.0, 25)  # 0.25-sample resolution for fractional RRC taps!
NU_CAND_FRAC  = np.linspace(-1.4, 1.4, 57)

def build_ct_pilot_dict():
    sp = np.zeros(N_SUB, dtype=complex)
    sp[M_PILOT] = 1.0
    xp = add_cpp(idaft(sp, LAM1_A, LAM2_A), C1_AFDM)
    xp_2blk = np.concatenate([np.zeros(N_TOT, dtype=complex), xp])
    s_ct_p = tx_dac_rrc(xp_2blk)
    atoms, params = [], []
    zero_n = np.zeros(N_TOT, dtype=complex)
    for tau in TAU_CAND_FRAC:
        # Fast FFT shift once per tau!
        freqs = np.fft.fftfreq(len(s_ct_p)) * OSR
        s_del = np.fft.ifft(np.fft.fft(s_ct_p) * np.exp(-1j * 2.0 * np.pi * freqs * tau))
        t_osr = (np.arange(len(s_ct_p), dtype=np.float64) - (N_TOT + N_CPP) * OSR) / OSR
        for nu in NU_CAND_FRAC:
            y_mf = np.convolve(s_del * np.exp(1j * 2.0 * np.pi * nu * t_osr / N_SUB), H_RRC, mode="same") / np.sqrt(OSR)
            yb = y_mf[N_TOT * OSR : 2 * N_TOT * OSR : OSR]
            atoms.append(daft(yb[N_CPP:], LAM1_A, LAM2_A))
            params.append((float(tau), float(nu)))
    return np.column_stack(atoms), params

print("Building OSR=8 RRC fractional-delay dictionary...")
A_CT_AFDM, P_CT_AFDM = build_ct_pilot_dict()

# Precompute OSR=8 RRC continuous-time data basis (for block 2)
Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
Eye_d[np.arange(N_DATA), DATA_IDX] = 1.0
TD_DATA_1BLK = add_cpp(idaft(Eye_d, LAM1_A, LAM2_A), C1_AFDM)  # N_DATA x N_TOT

# Raised-Cosine impulse response g_RC(t; beta=0.25) evaluated at t = k - tau (exact match to TX_RRC + RX_RRC!)
def rc_kernel(tau, beta=0.25, half_span=10):
    k = np.arange(-half_span, half_span + 1, dtype=np.float64) - tau
    h = np.sinc(k) * np.cos(np.pi * beta * k)
    denom = 1.0 - (2.0 * beta * k) ** 2
    # Handle 1 - (2*beta*k)^2 == 0 -> |k| = 1/(2*beta) = 2.0: limit of cos(pi*b*k)/(1-(2*b*k)^2) is pi/4!
    near = np.abs(denom) < 1e-10
    out = np.empty_like(k)
    out[~near] = h[~near] / denom[~near]
    out[near] = np.sinc(k[near]) * (np.pi / 4.0)
    return out

def shift_block_frac(x_1blk_mat, tau, nu):
    # Exact Raised-Cosine (beta=0.25) fractional-delay linear convolution + Doppler!
    kern = rc_kernel(tau, beta=0.25, half_span=10)  # length 21 centered at 0
    L = x_1blk_mat.shape[-1]
    if x_1blk_mat.ndim == 1:
        sh = np.convolve(x_1blk_mat, kern, mode="same")
    else:
        # Vectorized FFT linear convolution for matrix (M, L)
        Lf = 512
        Kf = np.fft.fft(kern, n=Lf)
        Xf = np.fft.fft(x_1blk_mat, n=Lf, axis=-1)
        conv_full = np.fft.ifft(Xf * Kf[None, :], axis=-1)
        sh = conv_full[:, 10 : 10 + L]
    n_time = np.arange(L, dtype=np.float64) - N_CPP
    return sh * np.exp(1j * 2.0 * np.pi * nu * n_time / N_SUB)

def blind_ce_eq_ct(y_rx, rho_pil=0.14, max_taps=7):
    y_d = daft(y_rx[N_CPP:], LAM1_A, LAM2_A)
    A_g = A_CT_AFDM[GUARD_WIN, :]
    cn2 = np.sum(np.abs(A_g) ** 2, axis=0) + 1e-12
    yg = y_d[GUARD_WIN]
    res = yg.copy()
    sel = []
    for _ in range(max_taps):
        corrs = (np.abs(A_g.conj().T @ res) ** 2) / cn2
        corrs[sel] = -1.0
        ib = int(np.argmax(corrs))
        s2 = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if len(sel) >= 2 and corrs[ib] < 4.5 * s2:
            break
        sel.append(ib)
        gh_t, _, _, _ = np.linalg.lstsq(A_g[:, sel], yg, rcond=None)
        res = yg - A_g[:, sel] @ gh_t

    ghat, _, _, _ = np.linalg.lstsq(A_g[:, sel], yg, rcond=None)
    dof = max(len(GUARD_WIN) - len(sel), 4)
    sig2_hat = max(float(np.sum(np.abs(yg - A_g[:, sel] @ ghat) ** 2)) / dof, 1e-5)

    p_amp = np.sqrt(rho_pil * N_SUB)
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
    ratio_dp = scale_d / p_amp

    y_clean = y_d - A_CT_AFDM[:, sel] @ ghat
    H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    for ip, si in enumerate(sel):
        tau, nu = P_CT_AFDM[si]
        sh = shift_block_frac(TD_DATA_1BLK, tau, nu)[:, N_CPP:]
        H_eff += (ghat[ip] * ratio_dp) * daft(sh, LAM1_A, LAM2_A).T

    W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
    d_est = W_mmse @ y_clean
    dg = np.real(np.sum(W_mmse * H_eff.T, axis=1))
    mse_i = np.maximum(1.0 - dg, 1e-5)
    return d_est / (dg + 1e-9), mse_i / (dg ** 2 + 1e-9)

TAU_CLUT_GRID = np.linspace(0.0, 5.5, 23)
DOP_CLUT_GRID = np.linspace(-0.30, 0.30, 25)
TAU_TGT_GRID  = np.linspace(0.5, 5.5, 11)
DOP_TGT_GRID  = np.concatenate([np.linspace(-2.0, -0.7, 14), np.linspace(0.7, 2.0, 14)])

def ct_bistatic_glrt(y_srx, x_hat_1blk):
    xh_mat = x_hat_1blk[None, :]
    atoms_c = []
    for tau in TAU_CLUT_GRID:
        for nu in DOP_CLUT_GRID:
            at = shift_block_frac(xh_mat, float(tau), float(nu)).ravel()
            atoms_c.append((float(tau), float(nu), at / (np.linalg.norm(at) + 1e-12)))
    res = y_srx.copy()
    sel_v = []
    for _ in range(7):
        bv, bi = -1.0, None
        for it in atoms_c:
            v = abs(np.vdot(it[2], res)) ** 2
            if v > bv:
                bv, bi = v, it
        s2 = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if bv < 6.0 * s2:
            break
        tb, nb, _ = bi
        # Local 2D fractional refinement around (tb, nb)
        bvf, bvec = -1.0, None
        for tf in np.linspace(max(0.0, tb - 0.2), tb + 0.2, 5):
            for nf in np.linspace(nb - 0.025, nb + 0.025, 7):
                atf = shift_block_frac(xh_mat, float(tf), float(nf)).ravel()
                atf /= (np.linalg.norm(atf) + 1e-12)
                vf = abs(np.vdot(atf, res)) ** 2
                if vf > bvf:
                    bvf, bvec = vf, atf
        sel_v.append(bvec)
        As = np.column_stack(sel_v)
        cf, _, _, _ = np.linalg.lstsq(As, y_srx, rcond=None)
        res = y_srx - As @ cf

    vals = []
    for tau in TAU_TGT_GRID:
        for nu in DOP_TGT_GRID:
            at = shift_block_frac(xh_mat, float(tau), float(nu)).ravel()
            vals.append(float(abs(np.vdot(at, res)) ** 2 / (np.real(np.vdot(at, at)) + 1e-12)))
    vals = np.array(vals)
    return float(np.max(vals) / (float(np.median(vals)) / np.log(2.0) + 1e-9))

def run_ct_frame(rng, hc_part, h1=True, snr_comm_db=26.5, cnr_db=18.5, snr_t_db=-9.0, rho_pil=0.14):
    perm = np.random.default_rng(888).permutation(6 * N_DATA)
    # Previous random AFDM block (for genuine continuous-time inter-block interference IBI!)
    d_prev = CONST_64[rng.integers(0, 64, size=N_DATA)]
    bits_info = rng.integers(0, 2, size=693)
    coded = conv_encode_rate34(bits_info)[perm]
    sym_idx = bits6_to_sym_idx(coded.reshape(-1, 6))
    d_curr = CONST_64[sym_idx]

    def build_blk(dv):
        S = np.zeros(N_SUB, dtype=complex)
        S[M_PILOT] = np.sqrt(rho_pil * N_SUB)
        S[DATA_IDX] = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA) * dv
        return add_cpp(idaft(S, LAM1_A, LAM2_A), C1_AFDM)

    x_prev = build_blk(d_prev)
    x_curr = build_blk(d_curr)
    s_ct = tx_dac_rrc(np.concatenate([x_prev, x_curr]))

    # Continuous fractional delays & Dopplers for C-RX!
    c_taus = rng.uniform(0.0, 5.2, size=4); c_taus[0] = 0.0
    c_dops = rng.uniform(-1.2, 1.2, size=4)
    c_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    wc = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * (10.0 ** (-snr_comm_db / 20.0))
    y_comm = channel_and_rx_adc_rrc(s_ct, c_taus, c_dops, c_g, wc)
    zc, vc = blind_ce_eq_ct(y_comm, rho_pil)
    _, _, b_dec_c = decode_rate34_all_modes(zc, vc, perm, mode="none")
    fer_comm = float(not np.array_equal(b_dec_c, bits_info))

    # Continuous fractional delays & Dopplers for Bistatic S-RX!
    cl_taus = rng.uniform(0.0, 4.8, size=4); cl_taus[0] = 0.15
    cl_dops = rng.uniform(-0.22, 0.22, size=4)
    cl_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(2.0)
    cl_g = cl_g / np.linalg.norm(cl_g) * (10.0 ** (cnr_db / 20.0))

    ws = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0)
    taus_all = list(cl_taus)
    dops_all = list(cl_dops)
    g_all = list(cl_g)
    if h1:
        taus_all.append(float(rng.uniform(0.8, 5.0)))
        dops_all.append(float(rng.choice([-1.0, 1.0]) * rng.uniform(0.85, 1.85)))
        g_all.append((10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)))

    y_srx = channel_and_rx_adc_rrc(s_ct, taus_all, dops_all, g_all, ws)
    zs, vs = blind_ce_eq_ct(y_srx, rho_pil)

    msb_ids = MSB_ID_64[sym_idx]
    cos_ids = COSET_ID_64[sym_idx]
    sw_308  = bits_info[:2 * N_DATA]

    _, xr3_0,   _ = decode_rate34_all_modes(zs, vs, perm, mode="none")
    xs_m, xr3_m, _ = decode_rate34_all_modes(zs, vs, perm, mode="msb", side_ids=msb_ids)
    _, xr3_sw,  _ = decode_rate34_all_modes(zs, vs, perm, mode="none", known_info_prefix=sw_308)
    xs_c, xr3_c, _ = decode_rate34_all_modes(zs, vs, perm, mode="coset", side_ids=cos_ids)

    return {
        "fer": fer_comm,
        "ser_m": float(np.mean(xr3_m != d_curr)),
        "ser_sw": float(np.mean(xr3_sw != d_curr)),
        "ser_c": float(np.mean(xr3_c != d_curr)),
        "Genie":           ct_bistatic_glrt(y_srx, x_curr),
        "Keskin26_2b":     ct_bistatic_glrt(y_srx, build_blk(MSB_CENTROIDS[msb_ids])),
        "Zhao26_0b_R3":    ct_bistatic_glrt(y_srx, build_blk(xr3_0)),
        "Steel_MSB_R3":    ct_bistatic_glrt(y_srx, build_blk(xr3_m)),
        "Steel_SWInfo_R3": ct_bistatic_glrt(y_srx, build_blk(xr3_sw)),
        "Prop_Coset_Soft": ct_bistatic_glrt(y_srx, build_blk(xs_c)),
        "Prop_Coset_R3":   ct_bistatic_glrt(y_srx, build_blk(xr3_c)),
    }

if __name__ == "__main__":
    t0 = time.time()
    hc_part = verify_hillclimb_partition()
    n_cal, n_h1, pfa = 24, 24, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(20261206501)
    rng1 = np.random.default_rng(20261206601)
    h0 = [run_ct_frame(rng0, hc_part, h1=False) for _ in range(n_cal)]
    h1 = [run_ct_frame(rng1, hc_part, h1=True)  for _ in range(n_h1)]
    print(f"\n=== OSR=8 RRC(0.25) Continuous Fractional-Delay + 2-Block IBI Results (n={n_h1}, Pfa=5%) ===")
    print(f"  C-RX Blind Coded FER = {np.mean([x['fer'] for x in h1])*100:.1f}% | S-RX R3 SER: MSB={np.mean([x['ser_m'] for x in h1])*100:.1f}%, SW_Info={np.mean([x['ser_sw'] for x in h1])*100:.1f}%, PropCoset={np.mean([x['ser_c'] for x in h1])*100:.2f}%")
    for arm in ["Genie", "Keskin26_2b", "Zhao26_0b_R3", "Steel_MSB_R3", "Steel_SWInfo_R3", "Prop_Coset_Soft", "Prop_Coset_R3"]:
        s0 = np.array([x[arm] for x in h0])
        s1 = np.array([x[arm] for x in h1])
        thr = float(np.sort(s0)[b_idx - 1])
        pd = float(np.mean(s1 > thr) * 100.0)
        print(f"    {arm:18s}: Pd@5% = {pd:5.1f}%  (thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
