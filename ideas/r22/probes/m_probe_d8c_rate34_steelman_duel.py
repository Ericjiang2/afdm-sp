import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import numpy as np
from m_probe_d8_keskin_coset_bistatic_isac import (
    NEXT_STATE, PREV_STATES, PREV_BITS, PREV_B0, PREV_B1, G1, G2, N_STATES, bits6_to_sym_idx
)
from m_probe_d8b_clean_verify import (
    CONST_64, BITS_64, MSB_ID_64, COSET_ID_64, MSB_CENTROIDS,
    N_SUB, N_CPP, N_TOT, C1_AFDM, LAM1_A, LAM2_A, LAM1_O, LAM2_O,
    M_PILOT, GUARD_WIN, DATA_IDX, N_DATA, SINR_FLIP_ZERO_FIT_DB,
    idaft, daft, add_cpp, apply_path_td_exact,
    blind_ce_and_eq_exact, bistatic_clutter_cancel_and_glrt,
)

# -------------------------------------------------------------------------
# Rate-3/4 Punctured Tail-Biting Conv Code (Standard 3GPP/IEEE 802.11 [1,1,1,0]
# puncturing of rate-1/2 (23,35)_8: every 3 info bits -> 6 mother bits -> keep 4 bits!)
# With N_DATA = 154 64-QAM symbols -> 154 * 6 = 924 transmitted coded bits
# -> 924 / 4 * 3 = 693 information bits per frame (4.5 info bits/data symbol)!
# -------------------------------------------------------------------------
PUNC_MASK_6 = np.array([1, 1, 1, 0, 1, 0], dtype=bool)  # 4 kept bits per 3 info bits -> exact rate 3/4!

def conv_encode_rate34(bits_info):
    # len(bits_info) must be multiple of 3 (here 693)
    st = 0
    for b in bits_info[-4:]:
        st = NEXT_STATE[st, int(b)]
    n = len(bits_info)
    mother = np.empty(2 * n, dtype=np.int32)
    for i, b in enumerate(bits_info):
        reg = (int(b) << 4) | st
        mother[2 * i] = bin(reg & G1).count("1") % 2
        mother[2 * i + 1] = bin(reg & G2).count("1") % 2
        st = reg >> 1
    mask = np.tile(PUNC_MASK_6, n // 3)
    return mother[mask]

def viterbi_decode_rate34(llr_punc, known_info_prefix=None):
    """
    llr_punc: length 4 * (n/3)
    known_info_prefix: optional exact known info bits (for Slepian-Wolf Raw-Info-Bit Fronthaul Steelman!)
    """
    n_blocks = len(llr_punc) // 4
    n = 3 * n_blocks
    llr_mother = np.zeros(2 * n, dtype=np.float64)
    mask = np.tile(PUNC_MASK_6, n_blocks)
    llr_mother[mask] = llr_punc

    y0, y1 = llr_mother[0::2], llr_mother[1::2]
    pm = np.zeros(N_STATES, dtype=np.float64)
    tb_state = np.empty((n, N_STATES), dtype=np.int32)
    tb_bit = np.empty((n, N_STATES), dtype=np.int32)

    for pas in range(2):
        for i in range(n):
            cand = pm[PREV_STATES] + PREV_B0 * y0[i] + PREV_B1 * y1[i]
            if known_info_prefix is not None and i < len(known_info_prefix):
                kb = int(known_info_prefix[i])
                # Force transition bit == kb!
                cand[PREV_BITS != kb] = -1e18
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

# Also define 2-bit Fine-Bit ID (sending raw bits g_I2, g_Q2 directly instead of XOR parity!)
LSB_RAW_ID_64 = 2 * BITS_64[:, 2] + BITS_64[:, 5]

def decode_rate34_all_modes(z_eq, v_eq, perm, mode="none", side_ids=None, known_info_prefix=None):
    dist2 = np.abs(z_eq[:, None] - CONST_64[None, :]) ** 2 / np.maximum(v_eq[:, None], 1e-5)
    if mode == "msb":
        mask = (MSB_ID_64[None, :] == side_ids[:, None])
    elif mode == "lsb_raw":
        mask = (LSB_RAW_ID_64[None, :] == side_ids[:, None])
    elif mode == "coset":
        mask = (COSET_ID_64[None, :] == side_ids[:, None])
    else:
        mask = np.ones_like(dist2, dtype=bool)

    d_masked = np.where(mask, dist2, 1e9)
    d_shift = d_masked - np.min(d_masked, axis=1, keepdims=True)
    w_post = np.where(mask, np.exp(-np.clip(d_shift, 0.0, 50.0)), 0.0)
    x_soft = (w_post @ CONST_64) / (np.sum(w_post, axis=1) + 1e-15)

    llr_ilv = np.empty(6 * len(z_eq), dtype=np.float64)
    for b_pos in range(6):
        m0 = mask & (BITS_64[None, :, b_pos] == 0)
        m1 = mask & (BITS_64[None, :, b_pos] == 1)
        min0 = np.min(np.where(m0, dist2, 1e9), axis=1)
        min1 = np.min(np.where(m1, dist2, 1e9), axis=1)
        llr_ilv[b_pos::6] = np.clip(min1 - min0, -30.0, 30.0)

    llr_de = np.empty_like(llr_ilv)
    llr_de[perm] = llr_ilv
    b_dec = viterbi_decode_rate34(llr_de, known_info_prefix=known_info_prefix)
    c_re = conv_encode_rate34(b_dec)[perm]
    s_re = bits6_to_sym_idx(c_re.reshape(-1, 6))
    x_r3 = CONST_64[s_re]
    return x_soft, x_r3, b_dec

def run_frame_r34(rng, h1=True, snr_comm_db=25.5, cnr_db=18.5, snr_t_db=-9.5, rho_pil=0.14, static_clutter=False):
    n_info = 693  # 4.5 info bits / data symbol!
    n_fh_bits = 2 * N_DATA  # EXACT 2.0 bits / data symbol = 308 fronthaul bits!
    perm = np.random.default_rng(888).permutation(6 * N_DATA)
    bits_info = rng.integers(0, 2, size=n_info)
    coded = conv_encode_rate34(bits_info)[perm]
    sym_idx = bits6_to_sym_idx(coded.reshape(-1, 6))
    d_true = CONST_64[sym_idx]

    msb_ids = MSB_ID_64[sym_idx]
    lsb_raw_ids = LSB_RAW_ID_64[sym_idx]
    cos_ids = COSET_ID_64[sym_idx]
    info_prefix_308 = bits_info[:n_fh_bits]  # Exact 308 raw info bits for Slepian-Wolf Steelman!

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

    # C-RX doubly-dispersive channel (SNR_comm = 25.5 dB for rate-3/4 64-QAM!)
    c_delays = [0, 2, 4, 6]
    c_dops = rng.uniform(-1.3, 1.3, size=4)
    c_gains = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / np.sqrt(8.0)
    sig_c = 10.0 ** (-snr_comm_db / 20.0)
    w_c = (rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * sig_c

    y_ca = w_c.copy()
    y_co = w_c.copy()
    for p in range(4):
        y_ca += c_gains[p] * apply_path_td_exact(x_afdm, c_delays[p], float(c_dops[p]))
        y_co += c_gains[p] * apply_path_td_exact(x_ofdm, c_delays[p], float(c_dops[p]))

    zca, vca, _ = blind_ce_and_eq_exact(y_ca, rho_pil, True)
    _, _, b_ca = decode_rate34_all_modes(zca, vca, perm, mode="none")
    fer_afdm = float(not np.array_equal(b_ca, bits_info))

    zco, vco, _ = blind_ce_and_eq_exact(y_co, rho_pil, False)
    _, _, b_co = decode_rate34_all_modes(zco, vco, perm, mode="none")
    fer_ofdm = float(not np.array_equal(b_co, bits_info))

    # Bistatic S-RX channel
    cl_delays = [0, 1, 3, 5]
    cl_dops = np.zeros(4) if static_clutter else rng.uniform(-0.25, 0.25, size=4)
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
        sinr_eq_db = float(10.0 * np.log10(1.0 / (np.mean(vs) + 1e-9)))

        xs_0,   xr3_0,   _ = decode_rate34_all_modes(zs, vs, perm, mode="none")
        xs_msb, xr3_msb, _ = decode_rate34_all_modes(zs, vs, perm, mode="msb", side_ids=msb_ids)
        xs_lsb, xr3_lsb, _ = decode_rate34_all_modes(zs, vs, perm, mode="lsb_raw", side_ids=lsb_raw_ids)
        _,      xr3_sw,  _ = decode_rate34_all_modes(zs, vs, perm, mode="none", known_info_prefix=info_prefix_308)
        xs_cos, xr3_cos, _ = decode_rate34_all_modes(zs, vs, perm, mode="coset", side_ids=cos_ids)

        # Zero-fitting adaptive switch (uses MSB below 10.75 dB, Coset above 10.75 dB!)
        use_cos = (sinr_eq_db >= SINR_FLIP_ZERO_FIT_DB)
        xs_adp  = xs_cos  if use_cos else xs_msb
        xr3_adp = xr3_cos if use_cos else xr3_msb

        return {
            "sinr_eq_db": sinr_eq_db,
            "ser_0_r3":   float(np.mean(xr3_0   != d_true)),
            "ser_msb_r3": float(np.mean(xr3_msb != d_true)),
            "ser_lsb_r3": float(np.mean(xr3_lsb != d_true)),
            "ser_sw_r3":  float(np.mean(xr3_sw  != d_true)),
            "ser_cos_r3": float(np.mean(xr3_cos != d_true)),
            "Genie":             bistatic_clutter_cancel_and_glrt(y_s, x_tx),
            "Keskin26_2b_NOMP":  bistatic_clutter_cancel_and_glrt(y_s, build_sig(MSB_CENTROIDS[msb_ids], is_afdm)),
            "Zhao26_0bit_R3":    bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_0, is_afdm)),
            "Steel_MSB_Soft":    bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_msb, is_afdm)),
            "Steel_MSB_R3":      bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_msb, is_afdm)),
            "Steel_RawLSB_R3":   bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_lsb, is_afdm)),
            "Steel_SWInfo_R3":   bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_sw, is_afdm)),
            "Prop_Coset_Soft":   bistatic_clutter_cancel_and_glrt(y_s, build_sig(xs_cos, is_afdm)),
            "Prop_Coset_R3":     bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_cos, is_afdm)),
            "Prop_Adapt_R3":     bistatic_clutter_cancel_and_glrt(y_s, build_sig(xr3_adp, is_afdm)),
        }

    return fer_afdm, fer_ofdm, eval_srx(x_afdm, True), eval_srx(x_ofdm, False)

if __name__ == "__main__":
    t0 = time.time()
    n_cal, n_h1, pfa = 40, 40, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))

    for label_case, cnr_val, st_clut in [
        ("Moving Clutter (CNR=17.5dB, Rate-3/4 64-QAM)", 17.5, False),
        ("Static Clutter Zero-ICI (CNR=17.5dB, Rate-3/4 64-QAM)", 17.5, True),
    ]:
        rng0 = np.random.default_rng(20261205901 + int(st_clut)*100)
        rng1 = np.random.default_rng(20261205951 + int(st_clut)*100)
        h0 = [run_frame_r34(rng0, h1=False, snr_comm_db=25.5, cnr_db=cnr_val, snr_t_db=-9.5, static_clutter=st_clut) for _ in range(n_cal)]
        h1 = [run_frame_r34(rng1, h1=True,  snr_comm_db=25.5, cnr_db=cnr_val, snr_t_db=-9.5, static_clutter=st_clut) for _ in range(n_h1)]
        fer_a = np.mean([x[0] for x in h1]) * 100.0
        fer_o = np.mean([x[1] for x in h1]) * 100.0
        print(f"\n=== {label_case} | C-RX FER: AFDM={fer_a:.1f}%, OFDM={fer_o:.1f}% ===")
        for wf_label, idx_wf in [("AFDM", 2), ("OFDM", 3)]:
            print(f"  [{wf_label}] R3 SER: 0b={np.mean([x[idx_wf]['ser_0_r3'] for x in h1])*100:.1f}%, MSB={np.mean([x[idx_wf]['ser_msb_r3'] for x in h1])*100:.1f}%, RawLSB={np.mean([x[idx_wf]['ser_lsb_r3'] for x in h1])*100:.1f}%, SW_Info={np.mean([x[idx_wf]['ser_sw_r3'] for x in h1])*100:.1f}%, PropCoset={np.mean([x[idx_wf]['ser_cos_r3'] for x in h1])*100:.2f}%")
            for arm in ["Genie", "Keskin26_2b_NOMP", "Zhao26_0bit_R3", "Steel_MSB_Soft", "Steel_MSB_R3", "Steel_RawLSB_R3", "Steel_SWInfo_R3", "Prop_Coset_Soft", "Prop_Coset_R3"]:
                s0 = np.array([x[idx_wf][arm] for x in h0])
                s1 = np.array([x[idx_wf][arm] for x in h1])
                thr = float(np.sort(s0)[b_idx - 1])
                pd = float(np.mean(s1 > thr) * 100.0)
                print(f"    {wf_label}_{arm:18s}: Pd@5% = {pd:5.1f}%  (thr={thr:6.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
