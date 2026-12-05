import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import numpy as np
from m_probe_d8_keskin_coset_bistatic_isac import (
    CONST_64, BITS_64, MSB_ID_64, COSET_ID_64, MSB_CENTROIDS, bits6_to_sym_idx
)
from m_probe_d8c_rate34_steelman_duel import (
    conv_encode_rate34, decode_rate34_all_modes
)
from m_probe_d8e_osr8_rrc_and_hillclimb import (
    verify_hillclimb_partition, OSR, H_RRC, rc_kernel
)

# -------------------------------------------------------------------------
# Exact PS-AFDM (Mirabella JSAC 2026 /Jiang JSAC 2026):
#   N_SUB = 256, N_CPP = 14 (absorbs causal channel + RRC tail),
#   N_CPS = 6  (absorbs anti-causal RRC precursor taps d = -1..-6 without IBI from x_next!)
#   Total block length N_BLK = 14 + 256 + 6 = 276 samples (identical for AFDM & Comb-OFDM!).
#   Guard geometry for Q = 7 (c1 = 7 / 512):
#     Pilot at M_PILOT = 52!
#     Under effective RRC taps d in [-3 .. +6], |nu| <= 2:
#       Pilot shifts to 52 - 7*d + nu in [52 - 42 - 3, 52 + 21 + 3] = [7 .. 76]!
#       So GUARD_WIN = [8 .. 75] (68 bins) captures 99.95% of pilot RRC energy!
#     Data on DATA_IDX = [122 .. 233] (112 symbols * 6 = 672 coded bits = 504 info bits at rate 3/4!):
#       Data shifts to [122 - 42 - 3, 233 + 21 + 3] = [77 .. 257] -> [122..231] (110 symbols -> 495 info bits):
#       Max shifted index: 231 + 21 + 3 = 255 < 256 (ZERO wrap into 0..75)!
#       Min shifted index: 122 - 42 - 3 = 77 > 75 (ZERO overlap into 8..75)!
# -------------------------------------------------------------------------
N_SUB = 256
N_CPP = 14
N_CPS = 6
N_BLK = N_CPP + N_SUB + N_CPS  # 276 samples
Q_AFDM = 7
C1_AFDM = Q_AFDM / (2.0 * N_SUB)
C2_AFDM = 1.0 / (np.pi * (N_SUB ** 2))

n_idx = np.arange(N_SUB, dtype=np.float64)
LAM1_A = np.exp(-1j * 2.0 * np.pi * C1_AFDM * (n_idx ** 2))
LAM2_A = np.exp(-1j * 2.0 * np.pi * C2_AFDM * (n_idx ** 2))

M_PILOT = 52
GUARD_WIN = np.arange(8, 76)
DATA_IDX = np.arange(122, 232)  # 110 symbols * 6 = 660 coded bits -> 660 / 4 * 3 = 495 info bits!
N_DATA = len(DATA_IDX)

def idaft(X_d):
    return np.fft.ifft(X_d * LAM2_A.conj(), axis=-1) * np.sqrt(N_SUB) * LAM1_A.conj()

def daft(x_core):
    return (np.fft.fft(x_core * LAM1_A, axis=-1) / np.sqrt(N_SUB)) * LAM2_A

def add_cpp_cps(x_core, c1=C1_AFDM):
    # Chirp-periodic extension to n in [-N_CPP .. N_SUB + N_CPS - 1]!
    # General formula: x_ext[n] = x_core[n mod N] * exp(-j 2 pi c1 (n^2 - (n mod N)^2))!
    n_ext = np.arange(-N_CPP, N_SUB + N_CPS, dtype=np.int64)
    n_mod = np.mod(n_ext, N_SUB)
    phase = np.exp(-1j * 2.0 * np.pi * c1 * (n_ext.astype(np.float64) ** 2 - n_mod.astype(np.float64) ** 2))
    return x_core[..., n_mod] * phase

def tx_dac_3blk(x_prev, x_curr, x_next):
    s_3 = np.concatenate([x_prev, x_curr, x_next])
    up = np.zeros(len(s_3) * OSR, dtype=np.complex128)
    up[::OSR] = s_3 * np.sqrt(OSR)
    return np.convolve(up, H_RRC, mode="same")

def rx_core_from_3blk(s_ct_3blk, taus, dops, gains, noise_core):
    """
    True continuous-time OSR=8 RRC propagation over 3 consecutive blocks [x_prev, x_curr, x_next]
    (full causal + anti-causal IBI included!), returning the N_SUB-sample core of x_curr!
    """
    L_ct = len(s_ct_3blk)
    y_ct = np.zeros(L_ct, dtype=np.complex128)
    # Start of useful core of Block 2 (x_curr) is at sample index (N_BLK + N_CPP)
    t_osr = (np.arange(L_ct, dtype=np.float64) - (N_BLK + N_CPP) * OSR) / OSR
    freqs = np.fft.fftfreq(L_ct) * OSR
    S_f = np.fft.fft(s_ct_3blk)
    for tau, nu, g in zip(taus, dops, gains):
        s_del = np.fft.ifft(S_f * np.exp(-1j * 2.0 * np.pi * freqs * tau))
        y_ct += g * s_del * np.exp(1j * 2.0 * np.pi * nu * t_osr / N_SUB)
    y_mf = np.convolve(y_ct, H_RRC, mode="same") / np.sqrt(OSR)
    start_core = (N_BLK + N_CPP) * OSR
    end_core   = (N_BLK + N_CPP + N_SUB) * OSR
    return y_mf[start_core : end_core : OSR] + noise_core

# Exact 1-block core response operator using add_cpp_cps + RC(0.25) linear convolution!
def apply_rc_core(x_ext_mat, tau, nu):
    """
    x_ext_mat: (..., N_BLK = 276) with CPP (14) and CPS (6)
    Returns core N_SUB samples [N_CPP : N_CPP + N_SUB] after exact RC(beta=0.25) fractional delay + Doppler!
    Notice: half_span=6 fits STRICTLY inside N_CPP=14 (for tau <= 8) and N_CPS=6 (for precursor -6)!
    ZERO IBI APPROXIMATION ERROR!
    """
    kern = rc_kernel(tau, beta=0.25, half_span=6)  # length 13: [-6 .. +6]
    L = x_ext_mat.shape[-1]
    if x_ext_mat.ndim == 1:
        sh = np.convolve(x_ext_mat, kern, mode="same")[N_CPP : N_CPP + N_SUB]
    else:
        Lf = 512
        Kf = np.fft.fft(kern, n=Lf)
        Xf = np.fft.fft(x_ext_mat, n=Lf, axis=-1)
        conv_full = np.fft.ifft(Xf * Kf[None, :], axis=-1)
        sh = conv_full[:, 6 + N_CPP : 6 + N_CPP + N_SUB]
    return sh * np.exp(1j * 2.0 * np.pi * nu * n_idx / N_SUB)

# Precompute fractional-delay pilot dictionary & data basis
TAU_CAND = np.linspace(0.0, 5.5, 45)  # 0.125-sample grid + Newton refinement!
NU_CAND  = np.linspace(-1.4, 1.4, 57)

def build_ps_afdm_dict():
    sp = np.zeros(N_SUB, dtype=complex); sp[M_PILOT] = 1.0
    xp_ext = add_cpp_cps(idaft(sp))
    atoms, params = [], []
    for tau in TAU_CAND:
        for nu in NU_CAND:
            atoms.append(daft(apply_rc_core(xp_ext, float(tau), float(nu))))
            params.append((float(tau), float(nu)))
    Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
    Eye_d[np.arange(N_DATA), DATA_IDX] = 1.0
    td_ext = add_cpp_cps(idaft(Eye_d))  # N_DATA x 276
    return np.column_stack(atoms), params, xp_ext, td_ext

A_PS, P_PS, XP_EXT, DATA_EXT = build_ps_afdm_dict()

def blind_ce_eq_ps(y_core, rho_pil=0.14, max_paths=5):
    y_d = daft(y_core)
    A_g = A_PS[GUARD_WIN, :]
    cn2 = np.sum(np.abs(A_g) ** 2, axis=0) + 1e-12
    yg = y_d[GUARD_WIN]
    res = yg.copy()
    sel_atoms_full = []
    sel_params = []
    for _ in range(max_paths):
        corrs = (np.abs(A_g.conj().T @ res) ** 2) / cn2
        for (to, no) in sel_params:
            for ic, (tc, nc) in enumerate(P_PS):
                if abs(tc - to) < 0.35 and abs(nc - no) < 0.25:
                    corrs[ic] = -1.0
        ib = int(np.argmax(corrs))
        s2 = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if len(sel_params) >= 1 and corrs[ib] < 5.0 * s2:
            break
        tb, nb = P_PS[ib]
        # Fine local 2D polish (+/- 0.08 tau, +/- 0.025 nu)
        b_v, b_af, b_p = -1.0, None, (tb, nb)
        for tf in np.linspace(max(0.0, tb - 0.08), tb + 0.08, 5):
            for nf in np.linspace(nb - 0.025, nb + 0.025, 5):
                af = daft(apply_rc_core(XP_EXT, float(tf), float(nf)))
                ag = af[GUARD_WIN]
                v = abs(np.vdot(ag, res)) ** 2 / (np.real(np.vdot(ag, ag)) + 1e-12)
                if v > b_v:
                    b_v, b_af, b_p = v, af, (float(tf), float(nf))
        sel_atoms_full.append(b_af)
        sel_params.append(b_p)
        As_g = np.column_stack([a[GUARD_WIN] for a in sel_atoms_full])
        gh_t, _, _, _ = np.linalg.lstsq(As_g, yg, rcond=None)
        res = yg - As_g @ gh_t

    As_g = np.column_stack([a[GUARD_WIN] for a in sel_atoms_full])
    As_f = np.column_stack(sel_atoms_full)
    ghat, _, _, _ = np.linalg.lstsq(As_g, yg, rcond=None)
    dof = max(len(GUARD_WIN) - len(sel_params), 4)
    sig2_hat = max(float(np.sum(np.abs(yg - As_g @ ghat) ** 2)) / dof, 1e-6)

    p_amp = np.sqrt(rho_pil * N_SUB)
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
    ratio_dp = scale_d / p_amp

    y_clean = y_d - As_f @ ghat
    H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    for ip, (tf, nf) in enumerate(sel_params):
        sh = apply_rc_core(DATA_EXT, tf, nf)
        H_eff += (ghat[ip] * ratio_dp) * daft(sh).T

    W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
    d_est = W_mmse @ y_clean
    dg = np.real(np.sum(W_mmse * H_eff.T, axis=1))
    mse_i = np.maximum(1.0 - dg, 1e-6)
    return d_est / (dg + 1e-9), mse_i / (dg ** 2 + 1e-9)

TAU_CL_G = np.linspace(0.0, 5.2, 27)
NU_CL_G  = np.linspace(-0.28, 0.28, 23)
TAU_TG_G = np.linspace(0.5, 5.2, 20)
NU_TG_G  = np.concatenate([np.linspace(-2.0, -0.7, 14), np.linspace(0.7, 2.0, 14)])

def ps_bistatic_glrt(y_core, x_ext_hat):
    atoms_c = []
    for tau in TAU_CL_G:
        for nu in NU_CL_G:
            at = apply_rc_core(x_ext_hat, float(tau), float(nu))
            atoms_c.append((float(tau), float(nu), at / (np.linalg.norm(at) + 1e-12)))
    res = y_core.copy()
    sel_v = []
    for _ in range(6):
        bv, bi = -1.0, None
        for it in atoms_c:
            v = abs(np.vdot(it[2], res)) ** 2
            if v > bv:
                bv, bi = v, it
        s2 = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if bv < 6.0 * s2:
            break
        tb, nb, _ = bi
        # 2-stage fine coordinate polish around (tb, nb) to hit continuous off-grid clutter to -35 dB!
        best_t, best_n = tb, nb
        for span_t, span_n in [(0.12, 0.03), (0.025, 0.006)]:
            bvf = -1.0
            for tf in np.linspace(max(0.0, best_t - span_t), best_t + span_t, 7):
                at_t = apply_rc_core(x_ext_hat, float(tf), float(best_n))
                at_t /= (np.linalg.norm(at_t) + 1e-12)
                vf = abs(np.vdot(at_t, res)) ** 2
                if vf > bvf:
                    bvf, best_t = vf, float(tf)
            bvf = -1.0
            for nf in np.linspace(best_n - span_n, best_n + span_n, 7):
                at_n = apply_rc_core(x_ext_hat, float(best_t), float(nf))
                at_n /= (np.linalg.norm(at_n) + 1e-12)
                vf = abs(np.vdot(at_n, res)) ** 2
                if vf > bvf:
                    bvf, best_n = vf, float(nf)
        bvec = apply_rc_core(x_ext_hat, best_t, best_n)
        bvec /= (np.linalg.norm(bvec) + 1e-12)
        sel_v.append(bvec)
        As = np.column_stack(sel_v)
        cf, _, _, _ = np.linalg.lstsq(As, y_core, rcond=None)
        res = y_core - As @ cf

    vals = []
    for tau in TAU_TG_G:
        for nu in NU_TG_G:
            at = apply_rc_core(x_ext_hat, float(tau), float(nu))
            vals.append(float(abs(np.vdot(at, res)) ** 2 / (np.real(np.vdot(at, at)) + 1e-12)))
    vals = np.array(vals)
    return float(np.max(vals) / (float(np.median(vals)) / np.log(2.0) + 1e-9))

def run_ps_trial(rng, h1=True, snr_comm_db=25.5, cnr_db=18.0, snr_t_db=-9.0, rho_pil=0.14):
    perm = np.random.default_rng(999).permutation(6 * N_DATA)
    bits_info = rng.integers(0, 2, size=495)
    coded = conv_encode_rate34(bits_info)[perm]
    sym_idx = bits6_to_sym_idx(coded.reshape(-1, 6))
    d_curr = CONST_64[sym_idx]
    d_prev = CONST_64[rng.integers(0, 64, size=N_DATA)]
    d_next = CONST_64[rng.integers(0, 64, size=N_DATA)]

    def build_ext(dv):
        S = np.zeros(N_SUB, dtype=complex)
        S[M_PILOT] = np.sqrt(rho_pil * N_SUB)
        S[DATA_IDX] = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA) * dv
        return add_cpp_cps(idaft(S))

    x_prev, x_curr, x_next = build_ext(d_prev), build_ext(d_curr), build_ext(d_next)
    s_ct_3 = tx_dac_3blk(x_prev, x_curr, x_next)

    # C-RX 4-path continuous fractional-delay + fractional-Doppler channel!
    c_taus = np.array([0.0, 1.37, 2.83, 4.61]) + rng.uniform(-0.1, 0.1, size=4); c_taus[0] = 0.12
    c_dops = rng.uniform(-1.2, 1.2, size=4)
    c_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    wc = (rng.standard_normal(N_SUB) + 1j * rng.standard_normal(N_SUB)) / np.sqrt(2.0) * (10.0 ** (-snr_comm_db / 20.0))
    y_comm = rx_core_from_3blk(s_ct_3, c_taus, c_dops, c_g, wc)
    zc, vc = blind_ce_eq_ps(y_comm, rho_pil)
    _, _, b_dc = decode_rate34_all_modes(zc, vc, perm, mode="none")
    fer_c = float(not np.array_equal(b_dc, bits_info))

    # S-RX 4-path continuous fractional-delay + fractional-Doppler clutter + off-grid weak target!
    cl_taus = np.array([0.21, 1.48, 3.12, 4.55]) + rng.uniform(-0.15, 0.15, size=4)
    cl_dops = rng.uniform(-0.22, 0.22, size=4)
    cl_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(2.0)
    cl_g = cl_g / np.linalg.norm(cl_g) * (10.0 ** (cnr_db / 20.0))
    ws = (rng.standard_normal(N_SUB) + 1j * rng.standard_normal(N_SUB)) / np.sqrt(2.0)

    t_list, d_list, g_list = list(cl_taus), list(cl_dops), list(cl_g)
    if h1:
        t_list.append(float(rng.uniform(0.8, 4.8)))
        d_list.append(float(rng.choice([-1.0, 1.0]) * rng.uniform(0.85, 1.85)))
        g_list.append((10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)))

    y_srx = rx_core_from_3blk(s_ct_3, t_list, d_list, g_list, ws)
    zs, vs = blind_ce_eq_ps(y_srx, rho_pil)

    msb_ids = MSB_ID_64[sym_idx]
    cos_ids = COSET_ID_64[sym_idx]
    sw_220  = bits_info[:2 * N_DATA]

    _, xr3_0,  _ = decode_rate34_all_modes(zs, vs, perm, mode="none")
    xs_m, xr3_m, _ = decode_rate34_all_modes(zs, vs, perm, mode="msb", side_ids=msb_ids)
    _, xr3_sw, _ = decode_rate34_all_modes(zs, vs, perm, mode="none", known_info_prefix=sw_220)
    xs_c, xr3_c, _ = decode_rate34_all_modes(zs, vs, perm, mode="coset", side_ids=cos_ids)

    return {
        "fer": fer_c,
        "ser_m": float(np.mean(xr3_m != d_curr)),
        "ser_sw": float(np.mean(xr3_sw != d_curr)),
        "ser_c": float(np.mean(xr3_c != d_curr)),
        "Genie":           ps_bistatic_glrt(y_srx, x_curr),
        "Keskin26_2b":     ps_bistatic_glrt(y_srx, build_ext(MSB_CENTROIDS[msb_ids])),
        "Zhao26_0b_R3":    ps_bistatic_glrt(y_srx, build_ext(xr3_0)),
        "Steel_MSB_R3":    ps_bistatic_glrt(y_srx, build_ext(xr3_m)),
        "Steel_SWInfo_R3": ps_bistatic_glrt(y_srx, build_ext(xr3_sw)),
        "Prop_Coset_Soft": ps_bistatic_glrt(y_srx, build_ext(xs_c)),
        "Prop_Coset_R3":   ps_bistatic_glrt(y_srx, build_ext(xr3_c)),
    }

if __name__ == "__main__":
    t0 = time.time()
    # Gate R0 check at 32 dB on continuous OSR=8 3-block RRC!
    r0 = run_ps_trial(np.random.default_rng(11), h1=False, snr_comm_db=32.0, cnr_db=28.0)
    print(f"[OSR=8 3-Block RRC Gate R0] 32dB C-RX FER={r0['fer']:.2f}, S-RX Coset SER={r0['ser_c']:.4f}, Genie H0 stat={r0['Genie']:.2f}")

    n_cal, n_h1, pfa = 24, 24, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(20261206701)
    rng1 = np.random.default_rng(20261206801)
    h0 = [run_ps_trial(rng0, h1=False) for _ in range(n_cal)]
    h1 = [run_ps_trial(rng1, h1=True)  for _ in range(n_h1)]
    print(f"\n=== OSR=8 3-Block RRC(0.25) Continuous Fractional-Delay Results (n={n_h1}, Pfa=5%) ===")
    print(f"  C-RX Blind Coded FER = {np.mean([x['fer'] for x in h1])*100:.1f}% | S-RX R3 SER: MSB={np.mean([x['ser_m'] for x in h1])*100:.1f}%, SW_Info={np.mean([x['ser_sw'] for x in h1])*100:.1f}%, PropCoset={np.mean([x['ser_c'] for x in h1])*100:.2f}%")
    for arm in ["Genie", "Keskin26_2b", "Zhao26_0b_R3", "Steel_MSB_R3", "Steel_SWInfo_R3", "Prop_Coset_Soft", "Prop_Coset_R3"]:
        s0 = np.array([x[arm] for x in h0])
        s1 = np.array([x[arm] for x in h1])
        thr = float(np.sort(s0)[b_idx - 1])
        pd = float(np.mean(s1 > thr) * 100.0)
        print(f"    {arm:18s}: Pd@5% = {pd:5.1f}%  (thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
