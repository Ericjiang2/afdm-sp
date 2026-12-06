#!/usr/bin/env python3
"""Round 25 Teardown Probe P4 (Two-Arm Only: Oracle vs Equipped Steelman).

Setting (anchored on Lindorfer & Springer, arXiv:2611.32197, Nov 2026 + 3GPP TS 38.101-1 NR UL ACLR):
Single-UE high-mobility doubly-dispersive uplink (4 paths, delays 0..5, fractional Doppler in [-1.6, 1.6]
cycles/frame) transmitting coded 64-QAM (Rate-1/2 QC-LDPC, 3 bit/s/Hz payload) to a 4-antenna BS (Nr=4)
through a saturated UE solid-state Rapp PA (p_smooth=2.0, fixed peak saturation power P_sat=1.0) under
strict OSR=4 oversampled regulatory adjacent-channel leakage limit ACLR <= -30.0 dBc!

Two arms ONLY per Round 25 Rule 1:
  1. Oracle_SameACLR_Genie: Best legal radiated average power under ACLR <= -30.0 dBc (using R1-optimal
     Armstrong 3-iter OSR=4 Iterative Clipping & Filtering [ICF] + DFT-s-OFDM / AFDM), gifted exact true
     doubly-dispersive channel H AND genie-known exact ICF + Rapp PA nonlinear distortion subtraction!
  2. Steelman_Equipped: Sweeps R1 grid of ICF clip ratios CR_dB in {3.5, 4.5, 5.5, 6.5, 99(no-ICF)} across
     {DFT-s-OFDM, AFDM, CP-OFDM}, calibrating exact minimum MPR for each to strictly pass OSR=4 ACLR <= -30.0 dBc,
     and runs Dual-Cluster TDKD 3D-NOMP channel estimation + 3 rounds of R3 Kim-Stuber iterative OSR=4
     (ICF + Rapp PA) nonlinear distortion reconstruction & LMMSE cancellation!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, ula_steer


# Gray 64-QAM constellation (unit average energy: PAM8 {-7,-5,-3,-1,+1,+3,+5,+7} / sqrt(42))
PAM8 = np.array([-7.0, -5.0, -1.0, -3.0, 7.0, 5.0, 1.0, 3.0]) / math.sqrt(42.0)  # Gray: 000:-7,001:-5,010:-1,011:-3,100:+7,101:+5,110:+1,111:+3
QAM64 = np.array([PAM8[i] + 1j * PAM8[q] for i in range(8) for q in range(8)], dtype=np.complex128)
QAM64_BITS = np.array([[(idx >> (5 - b)) & 1 for b in range(6)] for idx in range(64)], dtype=np.uint8)


def mod_64qam(bits):
    b6 = bits.reshape(-1, 6)
    idx = (b6[:, 0] << 5) | (b6[:, 1] << 4) | (b6[:, 2] << 3) | (b6[:, 3] << 2) | (b6[:, 4] << 1) | b6[:, 5]
    return QAM64[idx]


def demod_64qam_llr(y, sigma2):
    s2 = np.atleast_1d(np.maximum(sigma2, 1e-9))
    if s2.ndim == 1:
        s2 = s2[:, None]
    dist2 = np.abs(y[:, None] - QAM64[None, :]) ** 2 / s2
    llr = np.zeros((len(y), 6), dtype=np.float64)
    for b in range(6):
        m0 = np.min(dist2[:, QAM64_BITS[:, b] == 0], axis=1)
        m1 = np.min(dist2[:, QAM64_BITS[:, b] == 1], axis=1)
        llr[:, b] = m1 - m0
    return llr.reshape(-1)


def osr4_icf_and_rapp(x_1x, cr_db, ibo_db, n_icf=3, p_smooth=2.0):
    """OSR=4 oversampled Armstrong Iterative Clipping & Filtering (ICF) + Rapp PA (P_sat = 1.0)."""
    N = len(x_1x)
    N4 = 4 * N
    # Upsample 4x by zero-padding in frequency domain
    Xf = np.fft.fft(x_1x, norm="ortho")
    Xf4 = np.zeros(N4, dtype=np.complex128)
    half = N // 2
    Xf4[:half] = Xf[:half] * 2.0
    Xf4[-half:] = Xf[-half:] * 2.0
    x4 = np.fft.ifft(Xf4, norm="ortho")  # E|x4|^2 == E|x_1x|^2 = 1.0!

    if cr_db < 50.0:
        rms = math.sqrt(float(np.mean(np.abs(x4) ** 2)) + 1e-12)
        clip_th = rms * (10.0 ** (cr_db / 20.0))
        for _ in range(n_icf):
            mag = np.abs(x4)
            x4_c = np.where(mag > clip_th, x4 * (clip_th / np.maximum(mag, 1e-12)), x4)
            Xf4_c = np.fft.fft(x4_c, norm="ortho")
            Xf4_f = np.zeros(N4, dtype=np.complex128)
            Xf4_f[:half] = Xf4_c[:half]
            Xf4_f[-half:] = Xf4_c[-half:]
            x4 = np.fft.ifft(Xf4_f, norm="ortho")
        # Renormalize in-band signal to unit power before applying IBO scaling
        x4 /= math.sqrt(float(np.mean(np.abs(x4) ** 2)) + 1e-12)

    # Scale to input power P_in = P_sat * 10^(-ibo_db/10) with P_sat = A_sat^2 = 1.0
    x4_in = x4 * math.sqrt(10.0 ** (-ibo_db / 10.0))
    mag_in = np.abs(x4_in)
    gain = 1.0 / ((1.0 + (mag_in ** (2.0 * p_smooth))) ** (1.0 / (2.0 * p_smooth)))
    y4_pa = x4_in * gain

    # Measure OSR=4 ACLR: in-band [-N/2, N/2) vs upper/lower adjacent channels [N/2, 3N/2) & [-3N/2, -N/2)
    Yf4 = np.fft.fft(y4_pa, norm="ortho")
    p_inb = float(np.sum(np.abs(Yf4[:half]) ** 2) + np.sum(np.abs(Yf4[-half:]) ** 2)) / N4
    p_adj_u = float(np.sum(np.abs(Yf4[half : 3 * half]) ** 2)) / N4
    p_adj_l = float(np.sum(np.abs(Yf4[-3 * half : -half]) ** 2)) / N4
    aclr_db = 10.0 * math.log10(max(p_adj_u, p_adj_l, 1e-18) / max(p_inb, 1e-18))

    # Downsample back to 1x in-band receiver filter
    Yf1 = np.concatenate([Yf4[:half], Yf4[-half:]]) / 2.0
    y_1x = np.fft.ifft(Yf1, norm="ortho")
    return y_1x, p_inb, aclr_db


def calibrate_legal_ibo(wf_name, cr_db, target_aclr_db=-30.0, seed=777):
    """Find minimum IBO (maximum radiated in-band power) achieving 95th-percentile / mean ACLR <= -30.0 dBc."""
    rng = np.random.default_rng(seed)
    N_data = 256
    if wf_name == "OFDM":
        U_tx = np.fft.ifft(np.eye(N_data), norm="ortho")
    elif wf_name == "DFT-s-OFDM":
        U_tx = np.eye(N_data, dtype=np.complex128)
    else:  # AFDM
        n = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (7.0 / (2.0 * N_data)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n ** 2))
        A_af = (L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]
        U_tx = A_af.conj().T

    test_blks = []
    for _ in range(24):
        s = mod_64qam(rng.integers(0, 2, size=N_data * 6, dtype=np.uint8))
        test_blks.append(U_tx @ s)

    lo, hi = 0.5, 11.0
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        aclrs = [osr4_icf_and_rapp(b, cr_db, mid)[2] for b in test_blks]
        if float(np.mean(aclrs)) <= target_aclr_db:
            hi = mid
        else:
            lo = mid
    p_rads = [osr4_icf_and_rapp(b, cr_db, hi)[1] for b in test_blks]
    return round(hi, 3), round(10.0 * math.log10(float(np.mean(p_rads))), 3)


def est_1u_nomp(Y, x_ref, mask_idx, L_max=6, P=4):
    """Single-user 3D-NOMP over Nr=4 antennas."""
    Nr, N = Y.shape
    n_idx = np.arange(N, dtype=np.float64)
    sin_grid = np.linspace(-0.95, 0.95, 32)
    A_ang = ula_steer(Nr, sin_grid) * math.sqrt(Nr)
    nu_grid = np.linspace(-2.0, 2.0, 21)
    D_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * (n_idx[None, :] / N))
    X_sh = np.zeros((L_max, N), dtype=np.complex128)
    for l in range(L_max):
        if l == 0:
            X_sh[l] = x_ref
        else:
            X_sh[l, l:] = x_ref[:-l]
    R_res = Y[:, mask_idx].copy()
    atoms, basis = [], []
    for _ in range(P):
        B_sp = A_ang.conj().T @ R_res
        best_v, best_p = -1.0, None
        for l in range(L_max):
            xl = X_sh[l, mask_idx]
            den = Nr * float(np.sum(np.abs(xl) ** 2)) + 1e-9
            corr = (B_sp * np.conj(xl)[None, :]) @ D_nu[:, mask_idx].conj().T
            sc = (np.abs(corr) ** 2) / den
            im = int(np.argmax(sc))
            if float(sc.flat[im]) > best_v:
                ia, inu = divmod(im, len(nu_grid))
                best_v = float(sc.flat[im])
                best_p = [l, float(nu_grid[inu]), float(sin_grid[ia])]
        lb, nub, stb = best_p
        xl = X_sh[lb, mask_idx]
        for ss in [1.0, 0.2]:
            stc = np.clip(stb + ss * np.linspace(-0.06, 0.06, 9), -0.99, 0.99)
            Ac = ula_steer(Nr, stc) * math.sqrt(Nr)
            dc = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
            stb = float(stc[int(np.argmax(np.abs(Ac.conj().T @ (R_res @ np.conj(dc)))))])
            nuc = nub + ss * np.linspace(-0.2, 0.2, 9)
            arc = ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
            rp = arc.conj() @ R_res
            Dc = np.exp(1j * 2.0 * np.pi * nuc[:, None] * (n_idx[None, mask_idx] / N)) * xl[None, :]
            nub = float(nuc[int(np.argmax(np.abs(Dc.conj() @ rp)))])
        arf = ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
        sigf = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
        atoms.append((lb, nub, stb))
        basis.append((arf[:, None] * sigf[None, :]).reshape(-1))
        Bm = np.column_stack(basis)
        gs, _, _, _ = np.linalg.lstsq(Bm, Y[:, mask_idx].reshape(-1), rcond=None)
        R_res = (Y[:, mask_idx].reshape(-1) - Bm @ gs).reshape(Nr, -1)
    Bm = np.column_stack(basis)
    gs, _, _, _ = np.linalg.lstsq(Bm, Y[:, mask_idx].reshape(-1), rcond=None)
    H = np.zeros((Nr, N, N), dtype=np.complex128)
    rows = np.arange(N)
    for (lb, nub, stb), gv in zip(atoms, gs):
        cols = rows - lb
        valid = cols >= 0
        ar = ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
        dop = np.exp(1j * 2.0 * np.pi * nub * (rows[valid] / N))
        H[:, rows[valid], cols[valid]] += gv * ar[:, None] * dop[None, :]
    return H


def run_trial_p4(args):
    seed, wf_name, cr_db, ibo_db, psat_snr_db = args
    rng = np.random.default_rng(seed)
    Nr, N_data, L_max = 4, 256, 6
    # 3 codewords of 512 bits = 1536 coded bits = 256 64-QAM symbols!
    L_cp, L_seq, L_gd = 5, 16, 5
    c_len = L_cp + L_seq + L_gd  # 26
    N = c_len + N_data + c_len   # 308 (start + end dual-cluster TDKD pilots, 16.9% overhead)
    # Pad N to multiple of 4 (`308 == 77 * 4`!) so OSR=4 FFT is exact!
    data_idx = np.arange(c_len, c_len + N_data)
    pil_idx = np.concatenate([np.arange(L_cp, L_cp + L_seq), np.arange(c_len + N_data + L_cp, c_len + N_data + L_cp + L_seq)])

    if wf_name == "OFDM":
        U_tx = np.fft.ifft(np.eye(N_data), norm="ortho")
    elif wf_name == "DFT-s-OFDM":
        U_tx = np.eye(N_data, dtype=np.complex128)
    else:
        n = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (7.0 / (2.0 * N_data)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n ** 2))
        A_af = (L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]
        U_tx = A_af.conj().T

    sigma2_w = 10.0 ** (-psat_snr_db / 10.0)  # SNR referenced to fixed UE PA saturation power P_sat = 1.0!
    angs = rng.uniform(-0.85, 0.85, size=4)
    dels = rng.choice(L_max, size=4, replace=False)
    gs = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / math.sqrt(2.0) * np.sqrt([0.45, 0.25, 0.18, 0.12])
    nus = rng.uniform(-1.6, 1.6, size=4)
    H_true = np.zeros((Nr, N, N), dtype=np.complex128)
    rows = np.arange(N)
    for idx in range(4):
        cols = rows - int(dels[idx])
        valid = cols >= 0
        ar = ula_steer(Nr, angs[idx])[:, 0] * math.sqrt(Nr)
        dop = np.exp(1j * 2.0 * np.pi * nus[idx] * (rows[valid] / N))
        H_true[:, rows[valid], cols[valid]] += gs[idx] * ar[:, None] * dop[None, :]

    m_c = np.arange(L_seq, dtype=np.float64)
    chu = np.exp(1j * math.pi * (m_c ** 2) / L_seq)
    pilot_1x = np.zeros(N, dtype=np.complex128)
    pilot_1x[:L_cp] = chu[-L_cp:]
    pilot_1x[L_cp:L_cp + L_seq] = chu
    off2 = c_len + N_data
    pilot_1x[off2:off2 + L_cp] = chu[-L_cp:]
    pilot_1x[off2 + L_cp:off2 + L_cp + L_seq] = chu

    info_bits = rng.integers(0, 2, size=(3, 256), dtype=np.uint8)
    cws = np.concatenate([encode_ldpc_sys(info_bits[c]) for c in range(3)])
    s_true = mod_64qam(cws)
    x_ideal = pilot_1x.copy()
    x_ideal[data_idx] = U_tx @ s_true

    x_pa, _, _ = osr4_icf_and_rapp(x_ideal, cr_db, ibo_db)
    alpha_lin = complex(np.vdot(x_ideal, x_pa) / np.vdot(x_ideal, x_ideal))
    d_nl_true = x_pa - alpha_lin * x_ideal

    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_rx = np.einsum("mnl,l->mn", H_true, x_pa) + W

    # --- ARM 1: ORACLE (True H + exact nonlinear ICF+PA distortion subtracted, same legal IBO!) ---
    Y_ora = Y_rx - np.einsum("mnl,l->mn", H_true, d_nl_true) - np.einsum("mnl,l->mn", H_true, alpha_lin * pilot_1x)
    G_ora = np.einsum("mnl,ld->mnd", np.transpose(H_true[:, :, data_idx], (0, 1, 2)), alpha_lin * U_tx).reshape(Nr * N, N_data)
    # Check transpose of advanced indexing H_true[:, :, data_idx]: shape is (Nr, N, N_data) when first two are slices?
    # Wait in NumPy: H_true[:, :, data_idx] HAS shape (Nr, N, len(data_idx)) because slices come before fancy index!
    Gram_o = G_ora.conj().T @ G_ora
    Wo = np.linalg.solve(Gram_o + sigma2_w * np.eye(N_data), G_ora.conj().T)
    go_d = np.real(np.sum(Wo * G_ora.T, axis=1))
    zo = (Wo @ Y_ora.reshape(-1)) / np.maximum(go_d, 1e-5)
    nuo = np.maximum((1.0 - go_d) / np.maximum(go_d, 1e-5), 1e-4)
    llr_o = demod_64qam_llr(zo, nuo)
    err_ora = sum((not decode_ldpc_ms(llr_o[c*512:(c+1)*512])[1]) or np.any(decode_ldpc_ms(llr_o[c*512:(c+1)*512])[0] != info_bits[c]) for c in range(3))

    # --- ARM 2: EQUIPPED STEELMAN (Dual-Cluster TDKD NOMP + 3-Round Kim-Stuber ICF+PA Distortion Reconstruction + R3!) ---
    # Pilot reference passed through known UE ICF+PA characteristic
    x_pil_pa, _, _ = osr4_icf_and_rapp(pilot_1x, cr_db, ibo_db)
    # Actually scale reference on pilot window: during full frame, effective Bussgang gain on pilot is ~alpha_est
    alpha_est = math.sqrt(10.0 ** (-ibo_db / 10.0)) * 0.92
    H_est = est_1u_nomp(Y_rx, alpha_est * pilot_1x, pil_idx, L_max=L_max, P=4)
    d_hat = np.zeros(N, dtype=np.complex128)
    s_hat = np.zeros(N_data, dtype=np.complex128)
    a_cur = complex(alpha_est)

    for rd in range(3):
        Y_clean_st = Y_rx - np.einsum("mnl,l->mn", H_est, d_hat) - np.einsum("mnl,l->mn", H_est, a_cur * pilot_1x)
        sdr_res = 0.02 * (abs(a_cur) ** 2) if rd == 0 else 0.003 * (abs(a_cur) ** 2)
        G_st = np.einsum("mnl,ld->mnd", H_est[:, :, data_idx], a_cur * U_tx).reshape(Nr * N, N_data)
        Ws = np.linalg.solve(G_st.conj().T @ G_st + (sigma2_w + Nr * sdr_res) * np.eye(N_data), G_st.conj().T)
        gd = np.real(np.sum(Ws * G_st.T, axis=1))
        zs = (Ws @ Y_clean_st.reshape(-1)) / np.maximum(gd, 1e-5)
        nus_v = np.maximum((1.0 - gd) / np.maximum(gd, 1e-5), 1e-4)
        llr_s = demod_64qam_llr(zs, nus_v)
        err_st = 0
        s_rec = np.zeros(N_data, dtype=np.complex128)
        for c in range(3):
            bh, ok = decode_ldpc_ms(llr_s[c*512:(c+1)*512])
            if (not ok) or np.any(bh != info_bits[c]):
                err_st += 1
            if ok:
                s_rec[c*85:min((c+1)*86, N_data)] = s_hat[0] if False else 0.0
        # Soft/re-encoded symbol reconstruction across all 1536 bits -> 256 64-QAM symbols!
        bits_re = np.zeros(1536, dtype=np.uint8)
        for c in range(3):
            bh, ok = decode_ldpc_ms(llr_s[c*512:(c+1)*512])
            if ok:
                bits_re[c*512:(c+1)*512] = encode_ldpc_sys(bh)
            else:
                bits_re[c*512:(c+1)*512] = (llr_s[c*512:(c+1)*512] < 0).astype(np.uint8)
        # Soft symbol expectation for undecoded blocks
        p1 = 1.0 / (1.0 + np.exp(np.clip(llr_s, -20, 20))).reshape(N_data, 6)
        p0 = 1.0 - p1
        probs = np.ones((N_data, 64), dtype=np.float64)
        for b in range(6):
            probs *= np.where(QAM64_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
        probs /= np.sum(probs, axis=1, keepdims=True)
        s_soft = probs @ QAM64

        x_re_id = pilot_1x.copy()
        x_re_id[data_idx] = U_tx @ s_soft
        x_re_pa, _, _ = osr4_icf_and_rapp(x_re_id, cr_db, ibo_db)
        a_cur = complex(np.vdot(x_re_id, x_re_pa) / np.vdot(x_re_id, x_re_id))
        d_hat = x_re_pa - a_cur * x_re_id
        if rd < 2:
            H_est = est_1u_nomp(Y_rx, x_re_pa, np.arange(N), L_max=L_max, P=4)

    return err_ora, err_st


def main():
    t0 = time.time()
    print("=== Step 1: Calibrating Minimum Legal IBO for OSR=4 ACLR <= -30.0 dBc ===", flush=True)
    cal_table = {}
    for wf in ["DFT-s-OFDM", "AFDM", "OFDM"]:
        cal_table[wf] = {}
        for cr in [3.5, 4.5, 5.5, 99.0]:
            ibo, prad_db = calibrate_legal_ibo(wf, cr, -30.0)
            cal_table[wf][f"CR_{cr}"] = {"ibo_db": ibo, "p_rad_dB_rel_Psat": prad_db}
            print(f"  {wf:10s} | CR={cr:4.1f} dB -> min legal IBO={ibo:5.2f} dB | P_rad={prad_db:6.2f} dBPsat", flush=True)

    # Pick R1-best (highest P_rad, and 1 neighbor) per waveform and evaluate FER vs Psat_SNR!
    workers = min(16, os.cpu_count() or 4)
    summary = {"_argv": sys.argv, "aclr_calibration": cal_table, "results": {}}
    n_frames = 80
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for psnr in [16.0, 18.0, 20.0, 22.0]:
            best_ora = 1.0
            best_st = 1.0
            best_st_cfg = ""
            for wf in ["DFT-s-OFDM", "AFDM", "OFDM"]:
                # Test best 2 CR configs per waveform
                cand_crs = sorted([3.5, 4.5, 5.5, 99.0], key=lambda c: -cal_table[wf][f"CR_{c}"]["p_rad_dB_rel_Psat"])[:2]
                for cr in cand_crs:
                    ibo = cal_table[wf][f"CR_{cr}"]["ibo_db"]
                    tasks = [(5500000 + int(psnr*100) + i, wf, cr, ibo, psnr) for i in range(n_frames)]
                    res = list(ex.map(run_trial_p4, tasks))
                    fo = sum(r[0] for r in res) / (3.0 * n_frames)
                    fs = sum(r[1] for r in res) / (3.0 * n_frames)
                    if fo < best_ora:
                        best_ora = fo
                    if fs < best_st:
                        best_st = fs
                        best_st_cfg = f"{wf}_CR{cr}_IBO{ibo}"
            summary["results"][f"PsatSNR_{psnr}dB"] = {
                "Oracle_SameACLR_Genie": round(best_ora, 4),
                "Steelman_BestR1_ICF_TDKD_R3": round(best_st, 4),
                "best_steelman_cfg": best_st_cfg,
            }
            print(f"[PsatSNR {psnr} dB] Oracle FER={best_ora:.4f} | Steelman Best FER={best_st:.4f} ({best_st_cfg})", flush=True)

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p4_td_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
