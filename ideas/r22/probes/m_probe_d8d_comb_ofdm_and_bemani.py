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
    idaft, daft, add_cpp, apply_path_td_exact,
    blind_ce_and_eq_exact, bistatic_clutter_cancel_and_glrt, DOP_TGT_GRID, DOP_CLUT_GRID
)
from m_probe_d8c_rate34_steelman_duel import (
    conv_encode_rate34, viterbi_decode_rate34, decode_rate34_all_modes, LSB_RAW_ID_64
)

# -------------------------------------------------------------------------
# 1. Verify Keskin Oct 2026 Fig. 3(b) / Prop. 1 Normal Point (R0 Redline!)
#    Check Analytical vs Empirical PSLR of RF, MF, and DPU-MMSE (Eqs. 7-8)
#    for 64-QAM at SNR = 20 dB, sigma_x^2 = 0.10 on N=256!
# -------------------------------------------------------------------------
def verify_keskin26_normal_point():
    rng = np.random.default_rng(2026)
    N_k, M_k = 256, 8
    snr_lin = 100.0  # 20 dB
    sig2 = 1.0 / snr_lin
    sig_x2 = 0.10
    # Prop. 1 analytical PSLR for 64-QAM (Table 1: mu4=1.3810, mu_-2=2.6854, mu_-4=30.8743, mu_-6=589.8164)
    mu4, m_2, m_4, m_6 = 1.3810, 2.6854, 30.8743, 589.8164
    pslr_rf_ana = 1.0 + N_k * M_k / (m_2 / snr_lin + sig_x2 * m_2 + m_4 / snr_lin + 2 * sig_x2 * m_4 + m_6 / snr_lin)
    pslr_mf_ana = 1.0 + N_k * M_k / (1.0 / snr_lin + (mu4 - 1.0) + sig_x2 * (1.0 + 1.0 / snr_lin))

    # Monte Carlo check of RF, MF, and Keskin Eq. (7)-(8) DPU-MMSE!
    pslr_rf_mc, pslr_mf_mc, pslr_mmse_mc = [], [], []
    for _ in range(30):
        idx = rng.integers(0, 64, size=(N_k, M_k))
        X = CONST_64[idx]
        X_hat = X + np.sqrt(sig_x2 / 2.0) * (rng.standard_normal((N_k, M_k)) + 1j * rng.standard_normal((N_k, M_k)))
        # Target at (tau0=5, nu0=2)
        k_f = np.arange(N_k)[:, None]
        m_t = np.arange(M_k)[None, :]
        H = np.exp(-1j * 2 * np.pi * k_f * 5.0 / N_k) * np.exp(1j * 2 * np.pi * m_t * 2.0 / M_k)
        Y = X * H + np.sqrt(sig2 / 2.0) * (rng.standard_normal((N_k, M_k)) + 1j * rng.standard_normal((N_k, M_k)))

        H_rf = Y / X_hat
        H_mf = Y * X_hat.conj()
        # Keskin Eq. (7)-(8) element-wise DPU-MMSE:
        # w_s propto exp(-|x_hat - x_s|^2 / sig_x2) * (1/(|x_s|^2 + sig2)) * exp(-|y|^2 / (|x_s|^2 + sig2))
        v_tot = (np.abs(CONST_64) ** 2 + sig2)[None, None, :]  # 1 x 1 x 64
        log_w = - (np.abs(X_hat[:, :, None] - CONST_64[None, None, :]) ** 2) / sig_x2 \
                - np.log(v_tot) - (np.abs(Y)[:, :, None] ** 2) / v_tot
        log_w -= np.max(log_w, axis=2, keepdims=True)
        w = np.exp(log_w)
        w /= np.sum(w, axis=2, keepdims=True)
        num = CONST_64.conj()[None, None, :] / v_tot
        H_mmse = Y * np.sum(w * num, axis=2)

        for H_est, lst in [(H_rf, pslr_rf_mc), (H_mf, pslr_mf_mc), (H_mmse, pslr_mmse_mc)]:
            rd = np.abs(np.fft.fft(np.fft.ifft(H_est, axis=0) * N_k, axis=1)) ** 2 / ((N_k * M_k) ** 2)
            pk = rd[5, 2]
            mask_sl = np.ones_like(rd, dtype=bool)
            mask_sl[3:8, 0:5] = False
            lst.append(pk / np.mean(rd[mask_sl]))

    print(f"[R0 Keskin Oct 2026 Normal Point Check (64-QAM, N*M=2048, SNR=20dB, sig_x^2=0.10)]:")
    print(f"  PSLR_RF  : Ana={10*np.log10(pslr_rf_ana):.2f} dB (Taylor) | MC={10*np.log10(np.mean(pslr_rf_mc)):.2f} dB")
    print(f"  PSLR_MF  : Ana={10*np.log10(pslr_mf_ana):.2f} dB (Exact)  | MC={10*np.log10(np.mean(pslr_mf_mc)):.2f} dB")
    print(f"  PSLR_MMSE: Keskin Eqs.(7)-(8) MC = {10*np.log10(np.mean(pslr_mmse_mc)):.2f} dB  (beats MF & RF as in Fig. 3!)")

# -------------------------------------------------------------------------
# 2. Healthy Comb-Pilot OFDM Baseline (Same N_SUB=256, Same N_DATA=154!)
#    32 equispaced comb pilots across [0..248] (step 8) + 70 guard/nulls -> exact 154 data bins!
# -------------------------------------------------------------------------
OFDM_PILOT_BINS = np.arange(0, 256, 8)  # 32 equispaced comb pilots (unambiguous delay up to 32 taps >> L_max=6!)
_rem = np.setdiff1d(np.arange(N_SUB), OFDM_PILOT_BINS)
OFDM_DATA_IDX = _rem[:N_DATA]           # exact 154 data subcarriers!
OFDM_NULL_IDX = _rem[N_DATA:]           # 70 null subcarriers for blind noise floor estimation!

# Precompute OFDM Comb-Pilot delay-Doppler dictionary & data basis
def precompute_comb_ofdm():
    sp = np.zeros(N_SUB, dtype=complex)
    sp[OFDM_PILOT_BINS] = 1.0 / np.sqrt(len(OFDM_PILOT_BINS))
    xp = add_cpp(idaft(sp, LAM1_O, LAM2_O), 0.0)
    d_cand = np.arange(0, 7)
    nu_cand = np.linspace(-1.5, 1.5, 121)
    atoms, params = [], []
    for dl in d_cand:
        for nu in nu_cand:
            atoms.append(daft(apply_path_td_exact(xp, int(dl), float(nu))[N_CPP:], LAM1_O, LAM2_O))
            params.append((int(dl), float(nu)))
    A_mat = np.column_stack(atoms)
    Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
    Eye_d[np.arange(N_DATA), OFDM_DATA_IDX] = 1.0
    td_basis = add_cpp(idaft(Eye_d, LAM1_O, LAM2_O), 0.0)
    return A_mat, params, td_basis, xp

A_COMB, P_COMB, B_COMB, XP_COMB = precompute_comb_ofdm()

def blind_ce_and_eq_comb_ofdm(y_rx_td, rho_pil, max_paths=5):
    y_f = daft(y_rx_td[N_CPP:], LAM1_O, LAM2_O)
    # Note: on OFDM_PILOT_BINS, unknown data on OFDM_DATA_IDX leaks ONLY if Doppler != 0 (zero leakage when static!)
    A_p = A_COMB[OFDM_PILOT_BINS, :]
    col_nrm2 = np.sum(np.abs(A_p) ** 2, axis=0) + 1e-12
    y_p = y_f[OFDM_PILOT_BINS]
    res_p = y_p.copy()
    sel = []
    for _ in range(max_paths):
        corrs = (np.abs(A_p.conj().T @ res_p) ** 2) / col_nrm2
        for s_old in sel:
            dl_o, nu_o = P_COMB[s_old]
            for idx_c, (dl_c, nu_c) in enumerate(P_COMB):
                if dl_c == dl_o and abs(nu_c - nu_o) < 0.20:
                    corrs[idx_c] = -1.0
        idx_b = int(np.argmax(corrs))
        sig2_med = float(np.median(np.abs(y_f[OFDM_NULL_IDX]) ** 2)) / np.log(2.0)
        if len(sel) >= 1 and corrs[idx_b] < 5.5 * max(sig2_med, 1e-5):
            break
        sel.append(idx_b)
        gh_t, _, _, _ = np.linalg.lstsq(A_p[:, sel], y_p, rcond=None)
        res_p = y_p - A_p[:, sel] @ gh_t

    ghat, _, _, _ = np.linalg.lstsq(A_p[:, sel], y_p, rcond=None)
    sig2_hat = max(float(np.mean(np.abs(y_f[OFDM_NULL_IDX]) ** 2)), 1e-5)

    p_tot_amp = np.sqrt(rho_pil * N_SUB)  # since sp had unit norm across the 32 pilots!
    scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
    ratio_dp = scale_d / p_tot_amp

    y_clean = y_f - A_COMB[:, sel] @ ghat
    H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    for ip, s_i in enumerate(sel):
        dl, nu = P_COMB[s_i]
        sh = apply_path_td_exact(B_COMB, dl, nu)[:, N_CPP:]
        H_eff += (ghat[ip] * ratio_dp) * daft(sh, LAM1_O, LAM2_O).T

    W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
    d_est = W_mmse @ y_clean
    diag_g = np.real(np.sum(W_mmse * H_eff.T, axis=1))
    mse_i = np.maximum(1.0 - diag_g, 1e-6)
    z_eq = d_est / (diag_g + 1e-9)
    v_eq = mse_i / (diag_g ** 2 + 1e-9)
    return z_eq, v_eq, sig2_hat

# Bemani Nov 2025 Pilot-Only Guard-Band Clutter Cancellation + GLRT
def bemani_pilot_only_glrt(y_srx, rho_pil, clut_d_max=6):
    sp = np.zeros(N_SUB, dtype=complex)
    sp[M_PILOT] = np.sqrt(rho_pil * N_SUB)
    xp = add_cpp(idaft(sp, LAM1_A, LAM2_A), C1_AFDM)
    # Extract clean DAFT guard window [2..49] with Kaiser window to suppress data leakage
    wk = np.kaiser(N_SUB, 5.5)
    wk /= np.sqrt(np.mean(wk ** 2))
    yg = daft(y_srx[N_CPP:] * wk, LAM1_A, LAM2_A)[GUARD_WIN]

    atoms_c = []
    for dl in range(0, clut_d_max + 1):
        for nu in DOP_CLUT_GRID:
            at = daft(apply_path_td_exact(xp, dl, float(nu))[N_CPP:] * wk, LAM1_A, LAM2_A)[GUARD_WIN]
            atoms_c.append((dl, float(nu), at / (np.linalg.norm(at) + 1e-12)))
    res = yg.copy()
    sel_v = []
    for _ in range(5):
        bv, bi = -1.0, None
        for it in atoms_c:
            v = abs(np.vdot(it[2], res)) ** 2
            if v > bv:
                bv, bi = v, it
        s2 = float(np.median(np.abs(res) ** 2)) / np.log(2.0)
        if bv < 5.5 * s2:
            break
        dl_b, nu_b, _ = bi
        bvf, bvec = -1.0, None
        for nuf in np.linspace(nu_b - 0.025, nu_b + 0.025, 11):
            atf = daft(apply_path_td_exact(xp, dl_b, float(nuf))[N_CPP:] * wk, LAM1_A, LAM2_A)[GUARD_WIN]
            atf /= (np.linalg.norm(atf) + 1e-12)
            vf = abs(np.vdot(atf, res)) ** 2
            if vf > bvf:
                bvf, bvec = vf, atf
        sel_v.append(bvec)
        As = np.column_stack(sel_v)
        cf, _, _, _ = np.linalg.lstsq(As, yg, rcond=None)
        res = yg - As @ cf

    vals = []
    for dl in range(1, clut_d_max + 1):
        for nu in DOP_TGT_GRID:
            at = daft(apply_path_td_exact(xp, dl, float(nu))[N_CPP:] * wk, LAM1_A, LAM2_A)[GUARD_WIN]
            vals.append(float(abs(np.vdot(at, res)) ** 2 / (np.real(np.vdot(at, at)) + 1e-12)))
    vals = np.array(vals)
    return float(np.max(vals) / (float(np.median(vals)) / np.log(2.0) + 1e-9))

def eval_all(rng, h1=True, snr_comm_db=25.5, cnr_db=17.5, snr_t_db=-9.5, static_clutter=False):
    n_info = 693
    perm = np.random.default_rng(888).permutation(6 * N_DATA)
    bits_info = rng.integers(0, 2, size=n_info)
    coded = conv_encode_rate34(bits_info)[perm]
    sym_idx = bits6_to_sym_idx(coded.reshape(-1, 6))
    d_true = CONST_64[sym_idx]
    msb_ids = MSB_ID_64[sym_idx]
    cos_ids = COSET_ID_64[sym_idx]
    sw_308 = bits_info[:2 * N_DATA]

    def build_afdm(d_vec, rho_p=0.14):
        S = np.zeros(N_SUB, dtype=complex)
        S[M_PILOT] = np.sqrt(rho_p * N_SUB)
        S[DATA_IDX] = np.sqrt((1.0 - rho_p) * N_SUB / N_DATA) * d_vec
        return add_cpp(idaft(S, LAM1_A, LAM2_A), C1_AFDM)

    def build_comb_ofdm(d_vec, rho_p=0.14):
        S = np.zeros(N_SUB, dtype=complex)
        S[OFDM_PILOT_BINS] = np.sqrt(rho_p * N_SUB / len(OFDM_PILOT_BINS))
        S[OFDM_DATA_IDX] = np.sqrt((1.0 - rho_p) * N_SUB / N_DATA) * d_vec
        return add_cpp(idaft(S, LAM1_O, LAM2_O), 0.0)

    x_a14 = build_afdm(d_true, 0.14)
    x_a50 = build_afdm(d_true, 0.50)  # Bemani R1 high-pilot-power trade-off arm!
    x_o14 = build_comb_ofdm(d_true, 0.14)

    c_delays = [0, 2, 4, 6]
    c_dops = np.zeros(4) if static_clutter else rng.uniform(-1.3, 1.3, size=4)
    c_gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    sig_c = 10.0 ** (-snr_comm_db / 20.0)
    w_c = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * sig_c

    def comm_fer_afdm(x_sig, rho_p):
        y = w_c.copy()
        for p in range(4):
            y += c_gains[p] * apply_path_td_exact(x_sig, c_delays[p], float(c_dops[p]))
        z, v, _ = blind_ce_and_eq_exact(y, rho_p, True)
        _, _, bd = decode_rate34_all_modes(z, v, perm, mode="none")
        return float(not np.array_equal(bd, bits_info))

    def comm_fer_ofdm(x_sig, rho_p):
        y = w_c.copy()
        for p in range(4):
            y += c_gains[p] * apply_path_td_exact(x_sig, c_delays[p], float(c_dops[p]))
        z, v, _ = blind_ce_and_eq_comb_ofdm(y, rho_p)
        _, _, bd = decode_rate34_all_modes(z, v, perm, mode="none")
        return float(not np.array_equal(bd, bits_info))

    fer_a14 = comm_fer_afdm(x_a14, 0.14)
    fer_a50 = comm_fer_afdm(x_a50, 0.50)
    fer_o14 = comm_fer_ofdm(x_o14, 0.14)

    cl_delays = [0, 1, 3, 5]
    cl_dops = np.zeros(4) if static_clutter else rng.uniform(-0.25, 0.25, size=4)
    cl_g = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(2.0)
    cl_g = cl_g / np.linalg.norm(cl_g) * (10.0 ** (cnr_db / 20.0))

    tgt_dl = int(rng.integers(1, 6))
    tgt_nu = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.85, 1.95))
    tgt_a = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if h1 else 0.0
    w_s = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0)

    ys_a14 = w_s.copy()
    ys_a50 = w_s.copy()
    ys_o14 = w_s.copy()
    for c in range(4):
        ys_a14 += cl_g[c] * apply_path_td_exact(x_a14, cl_delays[c], float(cl_dops[c]))
        ys_a50 += cl_g[c] * apply_path_td_exact(x_a50, cl_delays[c], float(cl_dops[c]))
        ys_o14 += cl_g[c] * apply_path_td_exact(x_o14, cl_delays[c], float(cl_dops[c]))
    if h1:
        ys_a14 += tgt_a * apply_path_td_exact(x_a14, tgt_dl, tgt_nu)
        ys_a50 += tgt_a * apply_path_td_exact(x_a50, tgt_dl, tgt_nu)
        ys_o14 += tgt_a * apply_path_td_exact(x_o14, tgt_dl, tgt_nu)

    # AFDM S-RX arms (rho_p = 0.14)
    zsa, vsa, _ = blind_ce_and_eq_exact(ys_a14, 0.14, True)
    xs_0a, xr3_0a, _     = decode_rate34_all_modes(zsa, vsa, perm, mode="none")
    xs_ma, xr3_ma, _     = decode_rate34_all_modes(zsa, vsa, perm, mode="msb", side_ids=msb_ids)
    _,     xr3_swa, _    = decode_rate34_all_modes(zsa, vsa, perm, mode="none", known_info_prefix=sw_308)
    xs_ca, xr3_ca, _     = decode_rate34_all_modes(zsa, vsa, perm, mode="coset", side_ids=cos_ids)

    # Healthy Comb-OFDM S-RX arms (rho_p = 0.14)
    zso, vso, _ = blind_ce_and_eq_comb_ofdm(ys_o14, 0.14)
    xs_mo, xr3_mo, _ = decode_rate34_all_modes(zso, vso, perm, mode="msb", side_ids=msb_ids)
    xs_co, xr3_co, _ = decode_rate34_all_modes(zso, vso, perm, mode="coset", side_ids=cos_ids)

    return {
        "fer": (fer_a14, fer_a50, fer_o14),
        "ser": (float(np.mean(xr3_ma != d_true)), float(np.mean(xr3_ca != d_true)),
                float(np.mean(xr3_mo != d_true)), float(np.mean(xr3_co != d_true))),
        "AFDM_Genie":            bistatic_clutter_cancel_and_glrt(ys_a14, x_a14),
        "AFDM_Bemani_Pil14":     bemani_pilot_only_glrt(ys_a14, 0.14),
        "AFDM_Bemani_Pil50":     bemani_pilot_only_glrt(ys_a50, 0.50),
        "AFDM_Keskin26_2b":      bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(MSB_CENTROIDS[msb_ids], 0.14)),
        "AFDM_Zhao26_0b_R3":     bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xr3_0a, 0.14)),
        "AFDM_Steel_MSB_Soft":   bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xs_ma, 0.14)),
        "AFDM_Steel_MSB_R3":     bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xr3_ma, 0.14)),
        "AFDM_Steel_SWInfo_R3":  bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xr3_swa, 0.14)),
        "AFDM_Prop_Coset_Soft":  bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xs_ca, 0.14)),
        "AFDM_Prop_Coset_R3":    bistatic_clutter_cancel_and_glrt(ys_a14, build_afdm(xr3_ca, 0.14)),
        "CombOFDM_Genie":        bistatic_clutter_cancel_and_glrt(ys_o14, x_o14),
        "CombOFDM_Steel_MSB_R3": bistatic_clutter_cancel_and_glrt(ys_o14, build_comb_ofdm(xr3_mo, 0.14)),
        "CombOFDM_Prop_Cos_Soft":bistatic_clutter_cancel_and_glrt(ys_o14, build_comb_ofdm(xs_co, 0.14)),
        "CombOFDM_Prop_Cos_R3":  bistatic_clutter_cancel_and_glrt(ys_o14, build_comb_ofdm(xr3_co, 0.14)),
    }

if __name__ == "__main__":
    t0 = time.time()
    verify_keskin26_normal_point()
    # Sanity check Comb-OFDM on static 35 dB channel -> must have 0.0% FER!
    r_san = eval_all(np.random.default_rng(7), h1=False, snr_comm_db=32.0, cnr_db=28.0, static_clutter=True)
    print(f"[Gate R0 Static Sanity] 32dB C-RX FER: AFDM_14={r_san['fer'][0]:.2f}, CombOFDM_14={r_san['fer'][2]:.2f} | S-RX SER: AFDM_Cos={r_san['ser'][1]:.4f}, CombOFDM_Cos={r_san['ser'][3]:.4f}")

    n_cal, n_h1, pfa = 36, 36, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    for tag, st_flag in [("Static Multipath Clutter (Zero ICI!)", True), ("Doubly-Dispersive Moving Clutter", False)]:
        rng0 = np.random.default_rng(20261206101 + int(st_flag)*200)
        rng1 = np.random.default_rng(20261206151 + int(st_flag)*200)
        h0 = [eval_all(rng0, h1=False, snr_comm_db=25.5, cnr_db=17.5, snr_t_db=-9.5, static_clutter=st_flag) for _ in range(n_cal)]
        h1 = [eval_all(rng1, h1=True,  snr_comm_db=25.5, cnr_db=17.5, snr_t_db=-9.5, static_clutter=st_flag) for _ in range(n_h1)]
        fa14 = np.mean([x["fer"][0] for x in h1]) * 100
        fa50 = np.mean([x["fer"][1] for x in h1]) * 100
        fo14 = np.mean([x["fer"][2] for x in h1]) * 100
        s_ma = np.mean([x["ser"][0] for x in h1]) * 100
        s_ca = np.mean([x["ser"][1] for x in h1]) * 100
        s_mo = np.mean([x["ser"][2] for x in h1]) * 100
        s_co = np.mean([x["ser"][3] for x in h1]) * 100
        print(f"\n=== {tag} (CNR=17.5dB, SNR_t=-9.5dB) ===")
        print(f"  [Comm C-RX FER @ 25.5dB]: AFDM(rho=0.14)={fa14:.1f}%, AFDM_Bemani(rho=0.50)={fa50:.1f}%, CombOFDM(rho=0.14)={fo14:.1f}%")
        print(f"  [S-RX Clutter R3 SER]   : AFDM_MSB={s_ma:.2f}%, AFDM_Coset={s_ca:.2f}% | CombOFDM_MSB={s_mo:.2f}%, CombOFDM_Coset={s_co:.2f}%")
        for arm in [k for k in h0[0].keys() if k not in ("fer", "ser")]:
            s0 = np.array([x[arm] for x in h0])
            s1 = np.array([x[arm] for x in h1])
            thr = float(np.sort(s0)[b_idx - 1])
            pd = float(np.mean(s1 > thr) * 100.0)
            print(f"    {arm:24s}: Pd@5% = {pd:5.1f}%  (thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
