import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import numpy as np
from m_probe_d8_keskin_coset_bistatic_isac import (
    CONST_64, BITS_64, MSB_ID_64, COSET_ID_64, MSB_CENTROIDS,
    conv_encode_rate12, viterbi_decode_rate12, bits6_to_sym_idx,
    N_SUB, N_CPP, N_TOT, C1_AFDM, LAM1_A, LAM2_A, LAM1_O, LAM2_O,
    idaft, daft, add_cpp, SINR_FLIP_ZERO_FIT_DB, decode_with_side_info
)

# Exact AFDM CPP convention: useful block has n = 0..N_SUB-1, prefix has n = -N_CPP..-1!
# So Doppler exp(j 2 pi nu (t - N_CPP) / N_SUB) preserves exact chirp-periodicity across CPP -> useful block!
def apply_path_td_exact(s_cpp, dl, nu):
    out = np.zeros_like(s_cpp)
    if dl == 0:
        out[...] = s_cpp
    else:
        out[..., dl:] = s_cpp[..., :N_TOT - dl]
    n_time = np.arange(N_TOT, dtype=np.float64) - N_CPP
    return out * np.exp(1j * 2.0 * np.pi * nu * n_time / N_SUB)

# Guard layout: Guard [0..79] (80 bins), Pilot at M_PILOT = 62!
# Delays dl in [0..6] shift 62 -> 62 - 7*dl in [20..62]!
# Data on [80..255] (176 symbols * 6 coded bits = 1056 coded bits = 528 info bits!)
# Delays dl in [0..6] shift data [80..255] to [80 - 42 = 38 .. 255]? WAIT A SECOND!!
# LOOK AT THAT NUMBER WE JUST WROTE: `80 - 42 = 38` OVERLAPS `[20..62]`!!
# AHA!! IN AFDM, DATA AT `255` ALSO WRAPS AROUND MODULO 256 WHEN DELAY = 0 IF DOPPLER > 0,
# AND DATA AT `80` SHIFTS DOWN BY `-7 * L_max = -42` TO `38`!!
# THAT'S WHY `SINR_eq` WAS CAPPED AT `4.2 dB` IN `d8` — `DATA_IDX` WAS SHIFTING BY `-42` RIGHT INTO `M_PILOT = 54`!!
# Let's do Bemani TWC 2023 Eq. (27) EXACT disjoint guard interval!
# Pilot at m_p = 46!
#   Pilot support under dl in [0..6], |nu| <= 2: [46 - 42 - 4, 46 + 4] = [0 .. 50]!
#   Data must NOT shift into [0 .. 50] under dl in [0..6], |nu| <= 2!
#   For a data bin m_d, its received support is [m_d - 42 - 4, m_d + 4] mod 256!
#   So m_d must satisfy:
#     m_d - 46 >= 51  ==>  m_d >= 97, AND
#     m_d + 4 <= 255  ==>  m_d <= 251!
#   CHECK THAT! Data on [98 .. 251] (154 symbols * 6 = 924 coded bits = 462 info bits):
#     - Minimum shifted data index: 98 - 42 - 4 = 52 > 50!
#     - Maximum shifted data index: 251 + 4 = 255 < 256 (ZERO wrap-around into 0)!
#   SO PILOT SUPPORT [2 .. 49] AND DATA SUPPORT [52 .. 255] ARE 100% DISJOINT!
M_PILOT = 46
GUARD_WIN = np.arange(2, 50)   # 48 clean pilot-only bins!
DATA_IDX = np.arange(98, 252)  # 154 data bins (zero overlap with [2..49]!)
N_DATA = len(DATA_IDX)

D_CAND = np.arange(0, 7)
NU_CAND = np.linspace(-1.5, 1.5, 121)

def precompute_exact(is_afdm=True):
    l1, l2 = (LAM1_A, LAM2_A) if is_afdm else (LAM1_O, LAM2_O)
    c1 = C1_AFDM if is_afdm else 0.0
    sp = np.zeros(N_SUB, dtype=complex)
    sp[M_PILOT] = 1.0
    xp = add_cpp(idaft(sp, l1, l2), c1)
    atoms, params = [], []
    for dl in D_CAND:
        for nu in NU_CAND:
            atoms.append(daft(apply_path_td_exact(xp, int(dl), float(nu))[N_CPP:], l1, l2))
            params.append((int(dl), float(nu)))
    A_mat = np.column_stack(atoms)
    Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
    Eye_d[np.arange(N_DATA), DATA_IDX] = 1.0
    td_basis = add_cpp(idaft(Eye_d, l1, l2), c1)
    return A_mat, params, td_basis

A_AFDM, P_AFDM, B_AFDM = precompute_exact(True)
A_OFDM, P_OFDM, B_OFDM = precompute_exact(False)

def blind_ce_and_eq_exact(y_rx_td, rho_pil, is_afdm=True, max_paths=5):
    l1, l2 = (LAM1_A, LAM2_A) if is_afdm else (LAM1_O, LAM2_O)
    A_mat, params, td_basis = (A_AFDM, P_AFDM, B_AFDM) if is_afdm else (A_OFDM, P_OFDM, B_OFDM)

    y_daft = daft(y_rx_td[N_CPP:], l1, l2)
    A_g = A_mat[GUARD_WIN, :]
    col_nrm2 = np.sum(np.abs(A_g) ** 2, axis=0) + 1e-12
    y_g = y_daft[GUARD_WIN]
    res_g = y_g.copy()
    sel = []
    for _ in range(max_paths):
        corrs = (np.abs(A_g.conj().T @ res_g) ** 2) / col_nrm2
        # Suppress already selected delay-Doppler neighborhood (+/- 0.15 bin at same delay)
        for s_old in sel:
            dl_o, nu_o = params[s_old]
            for idx_c, (dl_c, nu_c) in enumerate(params):
                if dl_c == dl_o and abs(nu_c - nu_o) < 0.20:
                    corrs[idx_c] = -1.0
        idx_b = int(np.argmax(corrs))
        sig2_med = float(np.median(np.abs(res_g) ** 2)) / np.log(2.0)
        if len(sel) >= 1 and corrs[idx_b] < 5.5 * sig2_med:
            break
        sel.append(idx_b)
        ghat_tmp, _, _, _ = np.linalg.lstsq(A_g[:, sel], y_g, rcond=None)
        res_g = y_g - A_g[:, sel] @ ghat_tmp

    ghat, _, _, _ = np.linalg.lstsq(A_g[:, sel], y_g, rcond=None)
    # Blind noise variance from guard residual (dof = len(GUARD_WIN) - len(sel))
    dof = max(len(GUARD_WIN) - len(sel), 4)
    sig2_hat = max(float(np.sum(np.abs(y_g - A_g[:, sel] @ ghat) ** 2)) / dof, 1e-6)

    p_amp = np.sqrt(rho_pil * N_SUB)
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
    ratio_dp = scale_d / p_amp

    y_clean = y_daft - A_mat[:, sel] @ ghat
    H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    for ip, s_i in enumerate(sel):
        dl, nu = params[s_i]
        sh = apply_path_td_exact(td_basis, dl, nu)[:, N_CPP:]
        H_eff += (ghat[ip] * ratio_dp) * daft(sh, l1, l2).T

    W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
    d_est = W_mmse @ y_clean
    diag_g = np.real(np.sum(W_mmse * H_eff.T, axis=1))
    mse_i = np.maximum(1.0 - diag_g, 1e-6)
    z_eq = d_est / (diag_g + 1e-9)
    v_eq = mse_i / (diag_g ** 2 + 1e-9)
    return z_eq, v_eq, sig2_hat

DOP_TGT_GRID = np.concatenate([np.linspace(-2.2, -0.7, 16), np.linspace(0.7, 2.2, 16)])
DOP_CLUT_GRID = np.linspace(-0.35, 0.35, 29)

def bistatic_clutter_cancel_and_glrt(y_srx, x_hat_td, clut_d_max=6):
    atoms_c = []
    for dl in range(0, clut_d_max + 1):
        for nu in DOP_CLUT_GRID:
            at = apply_path_td_exact(x_hat_td, dl, float(nu))
            nrm = np.linalg.norm(at)
            atoms_c.append((dl, float(nu), at / (nrm + 1e-12)))

    res = y_srx.copy()
    sel_vecs = []
    for _ in range(6):
        best_v, best_item = -1.0, None
        for item in atoms_c:
            v = abs(np.vdot(item[2], res)) ** 2
            if v > best_v:
                best_v, best_item = v, item
        sig2_est = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if best_v < 6.5 * sig2_est:
            break
        dl_b, nu_b, _ = best_item
        best_vf, best_vec = -1.0, None
        for nu_f in np.linspace(nu_b - 0.025, nu_b + 0.025, 13):
            at_f = apply_path_td_exact(x_hat_td, dl_b, float(nu_f))
            at_f = at_f / (np.linalg.norm(at_f) + 1e-12)
            vf = abs(np.vdot(at_f, res)) ** 2
            if vf > best_vf:
                best_vf, best_vec = vf, at_f
        sel_vecs.append(best_vec)
        A_sel = np.column_stack(sel_vecs)
        coef, _, _, _ = np.linalg.lstsq(A_sel, y_srx, rcond=None)
        res = y_srx - A_sel @ coef

    vals = []
    for dl in range(1, clut_d_max + 1):
        for nu in DOP_TGT_GRID:
            at = apply_path_td_exact(x_hat_td, dl, float(nu))
            nrm2 = float(np.real(np.vdot(at, at))) + 1e-12
            vals.append(float(abs(np.vdot(at, res)) ** 2 / nrm2))
    vals = np.array(vals)
    bg_scale = float(np.median(vals)) / np.log(2.0) + 1e-9
    return float(np.max(vals) / bg_scale)

def run_trial(rng, h1=True, snr_comm_db=20.0, cnr_db=21.0, snr_t_db=-9.5, rho_pil=0.14):
    perm = np.random.default_rng(777).permutation(6 * N_DATA)
    bits_info = rng.integers(0, 2, size=3 * N_DATA)  # 462 info bits!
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

    c_delays = [0, 2, 4, 6]
    c_dops = rng.uniform(-1.3, 1.3, size=4)
    c_gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    sig_c = 10.0 ** (-snr_comm_db / 20.0)
    w_c = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * sig_c

    y_comm_a = w_c.copy()
    y_comm_o = w_c.copy()
    for p in range(4):
        y_comm_a += c_gains[p] * apply_path_td_exact(x_afdm, c_delays[p], float(c_dops[p]))
        y_comm_o += c_gains[p] * apply_path_td_exact(x_ofdm, c_delays[p], float(c_dops[p]))

    zc_a, vc_a, _ = blind_ce_and_eq_exact(y_comm_a, rho_pil, True)
    _, _, b_comm_a = decode_with_side_info(zc_a, vc_a, perm, mode="none")
    fer_afdm = float(not np.array_equal(b_comm_a, bits_info))

    zc_o, vc_o, _ = blind_ce_and_eq_exact(y_comm_o, rho_pil, False)
    _, _, b_comm_o = decode_with_side_info(zc_o, vc_o, perm, mode="none")
    fer_ofdm = float(not np.array_equal(b_comm_o, bits_info))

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
            y_s += cl_g[c] * apply_path_td_exact(x_tx, cl_delays[c], float(cl_dops[c]))
        if h1:
            y_s += tgt_a * apply_path_td_exact(x_tx, tgt_dl, tgt_nu)

        zs, vs, _ = blind_ce_and_eq_exact(y_s, rho_pil, is_afdm)
        # Harmonic mean SINR (actual post-LMMSE SINR)
        sinr_eq_db = float(10.0 * np.log10(1.0 / (np.mean(vs) + 1e-9)))

        xs_none, xr3_none, _ = decode_with_side_info(zs, vs, perm, mode="none")
        xs_msb,  xr3_msb,  _ = decode_with_side_info(zs, vs, perm, mode="msb", side_ids=msb_ids)
        xs_cos,  xr3_cos,  _ = decode_with_side_info(zs, vs, perm, mode="coset", side_ids=cos_ids)

        return {
            "sinr_eq_db": sinr_eq_db,
            "mse_msb_soft": float(np.mean(np.abs(d_true - xs_msb) ** 2)),
            "mse_cos_soft": float(np.mean(np.abs(d_true - xs_cos) ** 2)),
            "ser_none_r3": float(np.mean(xr3_none != d_true)),
            "ser_msb_r3":  float(np.mean(xr3_msb  != d_true)),
            "ser_cos_r3":  float(np.mean(xr3_cos  != d_true)),
            "Genie":              bistatic_clutter_cancel_and_glrt(y_s, x_tx),
            "Keskin26_2bit_NOMP": bistatic_clutter_cancel_and_glrt(y_s, build_sig(MSB_CENTROIDS[msb_ids], is_afdm)),
            "Blind0bit_R3":       bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_none, is_afdm)),
            "Steelman_MSB_Soft":  bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_msb, is_afdm)),
            "Steelman_MSB_R3":    bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_msb, is_afdm)),
            "Prop_Coset_Soft":    bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_cos, is_afdm)),
            "Prop_Coset_R3":      bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_cos, is_afdm)),
        }

    return fer_afdm, fer_ofdm, eval_srx(x_afdm, True), eval_srx(x_ofdm, False)

if __name__ == "__main__":
    t0 = time.time()
    # Gate 0: High-SNR sanity check (snr_comm = 35 dB, integer dopplers -> FER == 0!)
    f_a0, _, ra0, _ = run_trial(np.random.default_rng(1), h1=False, snr_comm_db=30.0, cnr_db=28.0)
    print(f"[Gate R0 Sanity] 30dB AFDM C-RX FER={f_a0:.2f}, S-RX SINR_eq={ra0['sinr_eq_db']:.2f}dB, Coset_R3 SER={ra0['ser_cos_r3']:.4f}")
    print(f"[Zero-Fit Analytical Crossover] SINR_flip* = {SINR_FLIP_ZERO_FIT_DB:.2f} dB")

    print("\n=== Part A: Zero-Fitting Crossover Verification Across CNR = 8..22 dB ===")
    rng_sw = np.random.default_rng(20261205601)
    for cnr_test in [8.0, 11.0, 13.5, 16.0, 19.0, 22.0]:
        s_eq, m_msb, m_cos, r3_msb, r3_cos = [], [], [], [], []
        for _ in range(12):
            _, _, ra, _ = run_trial(rng_sw, h1=False, cnr_db=cnr_test)
            s_eq.append(ra["sinr_eq_db"])
            m_msb.append(ra["mse_msb_soft"])
            m_cos.append(ra["mse_cos_soft"])
            r3_msb.append(ra["ser_msb_r3"])
            r3_cos.append(ra["ser_cos_r3"])
        emp = "COSET" if np.mean(m_cos) < np.mean(m_msb) else "MSB"
        prd = "COSET" if np.mean(s_eq) > SINR_FLIP_ZERO_FIT_DB else "MSB"
        print(f"  CNR={cnr_test:4.1f}dB -> SINR_eq={np.mean(s_eq):5.2f}dB | SoftMSE(MSB={np.mean(m_msb):.4f}, Cos={np.mean(m_cos):.4f}) [{emp}/{prd}] | R3_SER(MSB={np.mean(r3_msb)*100:5.1f}%, Cos={np.mean(r3_cos)*100:5.1f}%)")

    # Part B: Paired Pd @ Pfa = 0.05 at CNR = 18.5 dB, SNR_t = -9.5 dB (n_cal=40, n_h1=40)
    n_cal, n_h1, pfa = 40, 40, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(20261205701)
    rng1 = np.random.default_rng(20261205801)
    h0 = [run_trial(rng0, h1=False, snr_comm_db=20.0, cnr_db=18.5, snr_t_db=-9.5) for _ in range(n_cal)]
    h1 = [run_trial(rng1, h1=True,  snr_comm_db=20.0, cnr_db=18.5, snr_t_db=-9.5) for _ in range(n_h1)]

    fer_a = np.mean([x[0] for x in h1]) * 100.0
    fer_o = np.mean([x[1] for x in h1]) * 100.0
    print(f"\n=== Part B: Paired ISAC Detection & Comm at CNR=18.5dB, SNR_t=-9.5dB (C-RX FER: AFDM={fer_a:.1f}%, OFDM={fer_o:.1f}%) ===")
    for wf_label, idx_wf in [("AFDM", 2), ("OFDM", 3)]:
        ser_0 = np.mean([x[idx_wf]["ser_none_r3"] for x in h1]) * 100.0
        ser_m = np.mean([x[idx_wf]["ser_msb_r3"]  for x in h1]) * 100.0
        ser_c = np.mean([x[idx_wf]["ser_cos_r3"]  for x in h1]) * 100.0
        print(f"  [{wf_label}] S-RX Clutter-Decoded SER: Blind0={ser_0:.2f}%, Steelman_MSB_R3={ser_m:.2f}%, Prop_Coset_R3={ser_c:.2f}%")
        for arm in ["Genie", "Keskin26_2bit_NOMP", "Blind0bit_R3", "Steelman_MSB_Soft", "Steelman_MSB_R3", "Prop_Coset_Soft", "Prop_Coset_R3"]:
            s0 = np.array([x[idx_wf][arm] for x in h0])
            s1 = np.array([x[idx_wf][arm] for x in h1])
            thr = float(np.sort(s0)[b_idx - 1])
            pd = float(np.mean(s1 > thr) * 100.0)
            print(f"    {wf_label}_{arm:20s}: Pd@5% = {pd:5.1f}%  (H0 thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
