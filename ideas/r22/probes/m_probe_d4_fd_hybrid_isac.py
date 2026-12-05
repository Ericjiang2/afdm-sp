"""
Cycle 2 Fast L1 Probe d4: Full-Duplex Hybrid mmWave Multiuser ISAC
Anchored on Bayraktar, Gonzalez-Prelcic & Valkama, IEEE TWC 2026 (arXiv:2405.09079).
Tests:
  1) Bayraktar26_MVDR_Recip (published Eq. 37 combiner + Eq. 43 MVDR + Eq. 49 reciprocal radar)
  2) Bayraktar26_OrthRF_MF (fix rank-1 W_RF^rad -> 1 radar col + 3 orth UL cols, linear MVDR + MF)
  3) Steelman_R3_SeqSIC (OrthRF + Pass-1 clutter CC-LS -> 3-UE UL LMMSE + soft/hard R3 SIC -> Pass-2 clutter CC-LS + GLRT)
  4) Joint_Alternating_ISAC (Joint clutter-UL-target iterative projection + soft variance whitening GLRT)
  5) Genie_NoUL_NoClut (Oracle upper bound: exact UL symbols & exact clutter subtracted)
Evaluates BOTH Uplink Multiuser SER/BER AND Monostatic Target Detection Pd @ Pfa=0.05 (independent H0 calibration).
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(2026120504)

N_R = 32
N_T = 32
N_RF = 4
U_UL = 3
N = 256  # subcarriers / fast-time samples per block
M_sym = 8  # symbols in short low-latency CPI

def steering(N_a, deg):
    rad = np.deg2rad(deg)
    n = np.arange(N_a)
    return np.exp(-1j * np.pi * n * np.sin(rad)) / np.sqrt(N_a)

def qpsk_mod(rng_loc, shape):
    b0 = rng_loc.integers(0, 2, size=shape)
    b1 = rng_loc.integers(0, 2, size=shape)
    return ((1 - 2 * b0) + 1j * (1 - 2 * b1)) / np.sqrt(2.0), b0, b1

def qpsk_hard(z):
    b0 = (np.real(z) < 0).astype(int)
    b1 = (np.imag(z) < 0).astype(int)
    s_hat = ((1 - 2 * b0) + 1j * (1 - 2 * b1)) / np.sqrt(2.0)
    return s_hat, b0, b1

def design_combiners(ul_angles, theta_tar, H_SI_eff, mode="bayraktar"):
    # Unit-modulus phase-shifter analog combiner W_RF in C^{N_R x N_RF}, |W_RF[p,q]| = 1/sqrt(N_R)
    A_ul = np.column_stack([steering(N_R, ang) for ang in ul_angles])  # (N_R, U_UL)
    a_tar = steering(N_R, theta_tar)
    # Project out dominant SI left singular vectors before phase extraction (SI suppression Eq. 36)
    U_si, _, _ = np.linalg.svd(H_SI_eff, full_matrices=False)
    P_perp = np.eye(N_R) - U_si[:, :2] @ U_si[:, :2].conj().T

    if mode == "bayraktar":
        # Eq. (37): W_RF_init = kappa2 * W_com + (1 - kappa2) * [a_tar, ..., a_tar]
        W_com = np.zeros((N_R, N_RF), dtype=complex)
        W_com[:, :U_UL] = A_ul
        W_com[:, U_UL:] = A_ul[:, :1]
        W_rad = np.tile(a_tar[:, None], (1, N_RF))
        W_raw = P_perp @ (0.5 * W_com + 0.5 * W_rad)
    else:
        # Clean orthogonal-role analog combiner: 3 columns dedicated to UL UEs + 1 column dedicated to target
        W_raw = np.zeros((N_R, N_RF), dtype=complex)
        W_raw[:, :U_UL] = P_perp @ A_ul
        W_raw[:, U_UL] = P_perp @ a_tar
        # Gram-Schmidt before unit-modulus projection so columns span 4 distinct directions
        Q_orth, _ = np.linalg.qr(W_raw)
        W_raw = Q_orth

    W_RF = np.exp(1j * np.angle(W_raw)) / np.sqrt(N_R)
    return W_RF

def sim_trial(rng_loc, has_target, snr_ul_db=14.0, cnr_db=28.0, snr_tar_int_db=13.5):
    # Geometry
    theta_tar = 25.0
    ul_angles = [-40.0, -5.0, 18.0]  # note UE #3 at 18 deg is fairly close to target 25 deg
    clut_angles = [23.0, 26.5, -15.0]
    clut_delays = [4, 9, 14]
    clut_dops = [0.0, 0.08, -0.05]

    tar_delay = 11  # distinct from clutter delays [4, 9, 14]
    tar_dop = 2.35  # off-grid Doppler bin across M_sym=8

    # Direct SI residual rank-2 coupling (before analog suppression +45 dB)
    U_si_l = steering(N_R, 60.0)[:, None] @ steering(N_T, -60.0)[None, :].conj()
    U_si_2 = steering(N_R, -55.0)[:, None] @ steering(N_T, 55.0)[None, :].conj()
    H_SI = 10**(45.0 / 20.0) * (U_si_l + 0.4 * U_si_2)

    # Downlink TX beamformer (serves 2 DL UEs at -30, +45 deg + sensing beam at 25 deg, nulled against dominant SI)
    _, _, Vh_si = np.linalg.svd(H_SI, full_matrices=False)
    P_tx = np.eye(N_T) - Vh_si[:2, :].conj().T @ Vh_si[:2, :]
    f_dl1 = P_tx @ steering(N_T, -30.0); f_dl1 /= np.linalg.norm(f_dl1)
    f_dl2 = P_tx @ steering(N_T, 45.0);  f_dl2 /= np.linalg.norm(f_dl2)
    f_rad = P_tx @ steering(N_T, theta_tar); f_rad /= np.linalg.norm(f_rad)
    F_tx = np.column_stack([f_dl1, f_dl2, f_rad]) / np.sqrt(3.0)  # total TX power = 1 per (k, m)

    # DL symbols d_dl: (3, N, M_sym)
    d_dl, _, _ = qpsk_mod(rng_loc, (3, N, M_sym))
    # X_dl in frequency-slowtime: (N_T, N, M_sym)
    X_dl = np.einsum("ts,snm->tnm", F_tx, d_dl)

    # UL symbols s_ul: (U_UL, N, M_sym), first symbol m=0 has pilot for CE or known channel per Bayraktar Sec II
    s_ul, b0_ul, b1_ul = qpsk_mod(rng_loc, (U_UL, N, M_sym))
    ul_amp = 10**(snr_ul_db / 20.0)

    # Frequency-selective UL channels G_ul: (U_UL, N_R, N) (2 paths per UE)
    k_vec = np.arange(N)
    m_vec = np.arange(M_sym)
    G_ul = np.zeros((U_UL, N_R, N), dtype=complex)
    for u in range(U_UL):
        a1 = steering(N_R, ul_angles[u]) * np.sqrt(N_R)  # array norm N_R so E|w^H a|^2 ~ 1..N_R
        a2 = steering(N_R, ul_angles[u] + 6.0) * np.sqrt(N_R)
        tau1 = rng_loc.uniform(1.0, 12.0)
        tau2 = tau1 + rng_loc.uniform(1.5, 6.0)
        g1 = (rng_loc.standard_normal() + 1j * rng_loc.standard_normal()) / np.sqrt(2.0) * 0.85
        g2 = (rng_loc.standard_normal() + 1j * rng_loc.standard_normal()) / np.sqrt(2.0) * 0.52
        # Normalize so per-antenna rx SNR = snr_ul_db (array gain comes from W_RF)
        G_ul[u] = (ul_amp / np.sqrt(N_R)) * (
            g1 * a1[:, None] * np.exp(-1j * 2 * np.pi * k_vec[None, :] * tau1 / N)
            + g2 * a2[:, None] * np.exp(-1j * 2 * np.pi * k_vec[None, :] * tau2 / N)
        )

    # Full-antenna received signal Y_ant: (N_R, N, M_sym)
    Noise_ant = (rng_loc.standard_normal((N_R, N, M_sym)) + 1j * rng_loc.standard_normal((N_R, N, M_sym))) / np.sqrt(2.0)
    Y_ul = np.einsum("urn,unm->rnm", G_ul, s_ul)
    Y_si = np.einsum("rt,tnm->rnm", H_SI, X_dl)

    # Clutter echo
    Y_clut = np.zeros((N_R, N, M_sym), dtype=complex)
    cnr_lin = 10**(cnr_db / 10.0)
    for idx_c in range(len(clut_angles)):
        ang_c = clut_angles[idx_c]
        a_rc = steering(N_R, ang_c) * np.sqrt(N_R)
        a_tc = steering(N_T, ang_c) * np.sqrt(N_T)
        tx_wav_c = np.einsum("t,tnm->nm", a_tc.conj(), X_dl) / np.sqrt(N_T)  # unit varianceish
        gc = (rng_loc.standard_normal() + 1j * rng_loc.standard_normal()) / np.sqrt(2.0) * np.sqrt(cnr_lin / len(clut_angles) / N_R)
        ph_k = np.exp(-1j * 2 * np.pi * k_vec[:, None] * clut_delays[idx_c] / N)
        ph_m = np.exp(1j * 2 * np.pi * m_vec[None, :] * clut_dops[idx_c] / M_sym)
        Y_clut += gc * a_rc[:, None, None] * (tx_wav_c * ph_k * ph_m)[None, :, :]

    # Target echo
    Y_tar = np.zeros((N_R, N, M_sym), dtype=complex)
    a_rt = steering(N_R, theta_tar) * np.sqrt(N_R)
    a_tt = steering(N_T, theta_tar) * np.sqrt(N_T)
    tx_wav_tar = np.einsum("t,tnm->nm", a_tt.conj(), X_dl) / np.sqrt(N_T)
    if has_target:
        # Target integrated SNR after N*M_sym integration and array gain:
        # Per-(n,m) per-antenna power so that Genie matched filter output SNR = snr_tar_int_db
        # We calibrate amplitude directly from tx_wav_tar energy for exact physical SNR control:
        tar_int_lin = 10**(snr_tar_int_db / 10.0)
        ph_tar = np.exp(-1j * 2 * np.pi * k_vec[:, None] * tar_delay / N) * np.exp(1j * 2 * np.pi * m_vec[None, :] * tar_dop / M_sym)
        # Under orth combiner, |w^H a_rt|^2 ~ N_R * 0.5; normalize wrt single isotropic antenna x N*M_sym:
        amp_tar = np.sqrt(tar_int_lin / (N * M_sym * 0.35 * N_R)) * np.exp(1j * rng_loc.uniform(0, 2 * np.pi))
        Y_tar = amp_tar * a_rt[:, None, None] * (tx_wav_tar * ph_tar)[None, :, :]

    Y_tot_ant = Y_ul + Y_si + Y_clut + Y_tar + Noise_ant

    scores = {}
    ber_out = {}

    for comb_mode in ["bayraktar", "orth"]:
        W_RF = design_combiners(ul_angles, theta_tar, H_SI @ F_tx, mode=comb_mode)
        # Whiten analog combiner noise covariance (W_RF^H W_RF)^{-1/2}
        R_w = W_RF.conj().T @ W_RF
        L_w = np.linalg.cholesky(R_w + 1e-12 * np.eye(N_RF))
        Linv = np.linalg.inv(L_w)
        W_eff = W_RF @ Linv.conj().T  # orthonormal columns: W_eff^H W_eff = I_{N_RF}!

        Y_rf = np.einsum("rn,rkm->nkm", W_eff.conj(), Y_tot_ant)  # (N_RF, N, M_sym)
        G_rf = np.einsum("rn,urk->unk", W_eff.conj(), G_ul)       # (U_UL, N_RF, N) -> transpose to (N_RF, U_UL, N)
        G_rf = np.transpose(G_rf, (1, 0, 2))                      # (N_RF, U_UL, N)
        h_tar_rf = W_eff.conj().T @ a_rt                          # (N_RF,)

        if comb_mode == "bayraktar":
            # 1) Bayraktar TWC'26 UL LMMSE (ignoring clutter/SI in Eq. 38)
            errs = 0
            tot_b = U_UL * N * M_sym * 2
            for k in range(N):
                Gk = G_rf[:, :, k]  # (N_RF, U_UL)
                R_in = Gk @ Gk.conj().T + np.eye(N_RF)
                W_bb = np.linalg.solve(R_in, Gk)  # (N_RF, U_UL)
                z_hat = W_bb.conj().T @ Y_rf[:, k, :]  # (U_UL, M_sym)
                _, b0h, b1h = qpsk_hard(z_hat)
                errs += np.sum(b0h != b0_ul[:, k, :]) + np.sum(b1h != b1_ul[:, k, :])
            ber_out["Bayraktar26"] = errs / tot_b

            # Bayraktar TWC'26 Radar MVDR (Eq. 43) + Reciprocal filter (Eq. 49) + 2D FFT peak outside clutter?
            # Wait: give Bayraktar a fair delay search window [6..30] & non-zero Doppler bins [1..M_sym-1] so static clutter DC doesn't blind it!
            Z_img = np.zeros((N, M_sym), dtype=complex)
            for k in range(N):
                Gk = G_rf[:, :, k]
                R_n0 = Gk @ Gk.conj().T + np.eye(N_RF)
                num = np.linalg.solve(R_n0, h_tar_rf)
                w_m = num / (h_tar_rf.conj() @ num + 1e-12)
                y_rad = w_m.conj() @ Y_rf[:, k, :]  # (M_sym,)
                c_mn = (w_m.conj() @ h_tar_rf) * tx_wav_tar[k, :]
                # Regularized reciprocal filter + pure matched filter comparison
                Z_img[k, :] = (c_mn.conj() / (np.abs(c_mn)**2 + 1e-3)) * y_rad
            # 2D periodogram (delay IFFT * N, Doppler FFT)
            RD = np.fft.fft(np.fft.ifft(Z_img, axis=0) * N, axis=1, n=32)
            # Search target region: delays [2..24], Doppler bins avoiding 0-Doppler clutter? Wait: clutter has fractional Doppler [0, 0.08, -0.05] leaking across Doppler!
            # Search non-zero Doppler region |v| >= 1.2 bins -> indices 5..27 of 32-pt Doppler FFT
            scores["Bayraktar26_MVDR_Recip"] = float(np.max(np.abs(RD[2:25, 5:28])**2))

        else:
            # 2) OrthRF + MVDR + Matched Filter (no reciprocal division explosion, still no clutter/UL SIC)
            Z_mf = np.zeros((N, M_sym), dtype=complex)
            for k in range(N):
                Gk = G_rf[:, :, k]
                R_n0 = Gk @ Gk.conj().T + np.eye(N_RF)
                num = np.linalg.solve(R_n0, h_tar_rf)
                w_m = num / np.sqrt(np.real(h_tar_rf.conj() @ num) + 1e-12)
                y_rad = w_m.conj() @ Y_rf[:, k, :]
                Z_mf[k, :] = tx_wav_tar[k, :].conj() * y_rad
            RD_mf = np.fft.fft(np.fft.ifft(Z_mf, axis=0) * N, axis=1, n=32)
            scores["OrthRF_MVDR_MF"] = float(np.max(np.abs(RD_mf[2:25, 5:28])**2) / (N * M_sym))

            # 3) FULL STEELMAN R3:
            # Pass 1: Estimate & subtract multi-bounce clutter + residual SI using KNOWN X_dl (3 streams x L_tap=18 delay taps x slow-time basis)
            # Build known DL regression dictionary across (k, m):
            # In time domain or subcarrier domain: at each symbol m, Y_rf[:, :, m] has clutter sum_{l=0..17} H_c[l, m] X_dl_td[n-l, m].
            # Wait: across M_sym=8 symbols, static/slow clutter has rank <= 3 in slow time, OR per-symbol LS over L_tap=16 taps x 3 TX beams = 48 unknowns out of N=256 subcarriers!
            L_tap = 16
            # Construct frequency-domain delay-TX dictionary Psi_dl of shape (N, 3 * L_tap) for each symbol m?
            # Wait: X_dl has shape (N_T, N, M_sym), projected onto its 3 active TX beams F_tx -> d_dl of shape (3, N, M_sym)!
            # Any linear LTI channel from TX to RX RF chains over delays 0..L_tap-1 has exact representation in frequency k:
            # Y_si_clut[:, k, m] = sum_{b=0..2} sum_{l=0..L_tap-1} C_{rf, b, l, m} e^{-j 2 pi k l / N} d_dl[b, k, m]!
            # WAIT A SECOND! Check if target delay tar_delay=11 is ALSO inside delays 0..15!
            # YES!! If you project out ALL delays 0..15 per symbol m independently, you project out a moving target at delay 11 too!
            # Clutter is SLOW-MOVING (|dop| <= 0.15 bins, spanned by slow-time subspace [1, m - M/2] of rank 2 out of M_sym=8!), whereas moving target has dop=2.35 bins!
            B_slow = np.column_stack([
                np.ones(M_sym),
                (m_vec - (M_sym - 1) / 2.0) / M_sym,
            ])  # (M_sym, 2) slow-clutter subspace
            Q_slow, _ = np.linalg.qr(B_slow)  # (M_sym, 2)

            # Build joint spatio-temporal clutter dictionary D_clut over (N * M_sym, 3 * L_tap * 2):
            # 3*16*2 = 96 columns out of 256*8 = 2048 observations!
            F_delay = np.exp(-1j * 2 * np.pi * k_vec[:, None] * np.arange(L_tap)[None, :] / N)  # (N, L_tap)
            # Basis columns: d_dl[b, k, m] * F_delay[k, l] * Q_slow[m, r]
            D_cols = []
            for b_idx in range(3):
                for r_idx in range(2):
                    # (N, M_sym, L_tap)
                    blk = (d_dl[b_idx, :, :, None] * F_delay[:, None, :]) * Q_slow[None, :, r_idx, None]
                    D_cols.append(blk.reshape(N * M_sym, L_tap))
            D_clut = np.hstack(D_cols)  # (2048, 96)
            Q_clut, _ = np.linalg.qr(D_clut, mode="reduced")  # (2048, 96) orthonormal basis of ALL slow clutter + SI!

            Y_flat = Y_rf.reshape(N_RF, N * M_sym)
            # For row vectors in Y_flat, orthogonal projection onto span(Q_clut) is (Y_flat @ Q_clut.conj()) @ Q_clut.T
            Y_after_clut1 = (Y_flat - (Y_flat @ Q_clut.conj()) @ Q_clut.T).reshape(N_RF, N, M_sym)

            # Pass 2 of Steelman: UL LMMSE + R3 hard/soft QPSK reconstruction & subtraction!
            s_hat_all = np.zeros_like(s_ul)
            errs_s = 0
            for k in range(N):
                Gk = G_rf[:, :, k]
                R_in = Gk @ Gk.conj().T + np.eye(N_RF)
                W_bb = np.linalg.solve(R_in, Gk)
                z_k = W_bb.conj().T @ Y_after_clut1[:, k, :]
                # Soft tanh MMSE symbol estimate for QPSK in unit noise variance:
                sinr_u = np.real(np.sum(W_bb.conj() * Gk, axis=0)) / np.maximum(
                    1e-6, 1.0 - np.real(np.sum(W_bb.conj() * Gk, axis=0))
                )
                # Hard count for BER
                sh, b0h, b1h = qpsk_hard(z_k)
                errs_s += np.sum(b0h != b0_ul[:, k, :]) + np.sum(b1h != b1_ul[:, k, :])
                # Soft symbol estimate E[s | z_k]
                scale = sinr_u[:, None] * np.sqrt(2.0)
                s_soft = (np.tanh(scale * np.real(z_k)) + 1j * np.tanh(scale * np.imag(z_k))) / np.sqrt(2.0)
                s_hat_all[:, k, :] = s_soft
            ber_out["Steelman_ClutProj_LMMSE"] = errs_s / (U_UL * N * M_sym * 2)

            # Subtract reconstructed UL from ORIGINAL Y_rf, then re-project Q_clut!
            Y_ul_hat = np.einsum("ruk,ukm->rkm", G_rf, s_hat_all)
            Y_res_flat = (Y_rf - Y_ul_hat).reshape(N_RF, N * M_sym)
            Y_res = (Y_res_flat - (Y_res_flat @ Q_clut.conj()) @ Q_clut.T).reshape(N_RF, N, M_sym)

            # 2nd iteration (Alternating Joint Clutter-UL refinement):
            Y_for_ul2 = (Y_flat - ((Y_rf - Y_ul_hat).reshape(N_RF, N * M_sym) @ Q_clut.conj()) @ Q_clut.T).reshape(N_RF, N, M_sym)
            errs_2 = 0
            s_hat_2 = np.zeros_like(s_ul)
            res_var_u = np.zeros((U_UL, N, M_sym))
            for k in range(N):
                Gk = G_rf[:, :, k]
                R_in = Gk @ Gk.conj().T + np.eye(N_RF)
                W_bb = np.linalg.solve(R_in, Gk)
                z_k = W_bb.conj().T @ Y_for_ul2[:, k, :]
                sh, b0h, b1h = qpsk_hard(z_k)
                errs_2 += np.sum(b0h != b0_ul[:, k, :]) + np.sum(b1h != b1_ul[:, k, :])
                sinr_u = np.real(np.sum(W_bb.conj() * Gk, axis=0)) / np.maximum(
                    1e-6, 1.0 - np.real(np.sum(W_bb.conj() * Gk, axis=0))
                )
                scale = sinr_u[:, None] * np.sqrt(2.0)
                re_s = np.tanh(scale * np.real(z_k))
                im_s = np.tanh(scale * np.imag(z_k))
                s_hat_2[:, k, :] = (re_s + 1j * im_s) / np.sqrt(2.0)
                res_var_u[:, k, :] = 1.0 - 0.5 * (re_s**2 + im_s**2)
            ber_out["Joint_Iter2"] = errs_2 / (U_UL * N * M_sym * 2)

            Y_ul_hat2 = np.einsum("ruk,ukm->rkm", G_rf, s_hat_2)
            Y_res2_flat = (Y_rf - Y_ul_hat2).reshape(N_RF, N * M_sym)
            Y_res2 = (Y_res2_flat - (Y_res2_flat @ Q_clut.conj()) @ Q_clut.T).reshape(N_RF, N, M_sym)

            # Radar GLRT on Steelman Pass-1 residual vs Joint Pass-2 residual with residual-UL covariance whitening:
            w_rad_mrc = h_tar_rf / (np.linalg.norm(h_tar_rf) + 1e-12)
            Z_s1 = tx_wav_tar.conj() * np.einsum("r,rkm->km", w_rad_mrc.conj(), Y_res)
            RD_s1 = np.fft.fft(np.fft.ifft(Z_s1, axis=0) * N, axis=1, n=32)
            scores["Steelman_R3_Pass1"] = float(np.max(np.abs(RD_s1[2:25, 5:28])**2) / (N * M_sym))

            # Residual-variance whitened combiner on Pass 2:
            Z_s2 = np.zeros((N, M_sym), dtype=complex)
            for k in range(N):
                Gk = G_rf[:, :, k]
                v_avg = np.mean(res_var_u[:, k, :], axis=1)
                R_res = (Gk * v_avg[None, :]) @ Gk.conj().T + np.eye(N_RF)
                num = np.linalg.solve(R_res, h_tar_rf)
                w_k = num / np.sqrt(np.real(h_tar_rf.conj() @ num) + 1e-12)
                Z_s2[k, :] = tx_wav_tar[k, :].conj() * (w_k.conj() @ Y_res2[:, k, :])
            RD_s2 = np.fft.fft(np.fft.ifft(Z_s2, axis=0) * N, axis=1, n=32)
            scores["Joint_Iter2_ResWhiten"] = float(np.max(np.abs(RD_s2[2:25, 5:28])**2) / (N * M_sym))

            # Genie Upper Bound (true Y_tar + Noise_ant only!)
            Y_genie_rf = np.einsum("rn,rkm->nkm", W_eff.conj(), Y_tar + Noise_ant)
            Z_g = tx_wav_tar.conj() * np.einsum("r,rkm->km", w_rad_mrc.conj(), Y_genie_rf)
            RD_g = np.fft.fft(np.fft.ifft(Z_g, axis=0) * N, axis=1, n=32)
            scores["Genie_Clean"] = float(np.max(np.abs(RD_g[2:25, 5:28])**2) / (N * M_sym))

    return scores, ber_out

if __name__ == "__main__":
    n_cal = 120
    n_h1 = 120
    arms = ["Bayraktar26_MVDR_Recip", "OrthRF_MVDR_MF", "Steelman_R3_Pass1", "Joint_Iter2_ResWhiten", "Genie_Clean"]
    h0_scores = {a: [] for a in arms}
    h1_scores = {a: [] for a in arms}
    bers = {"Bayraktar26": [], "Steelman_ClutProj_LMMSE": [], "Joint_Iter2": []}

    for _ in range(n_cal):
        sc, _ = sim_trial(rng, has_target=False)
        for a in arms:
            h0_scores[a].append(sc[a])

    for _ in range(n_h1):
        sc, bo = sim_trial(rng, has_target=True)
        for a in arms:
            h1_scores[a].append(sc[a])
        for k, v in bo.items():
            bers[k].append(v)

    pfa = 0.05
    b_idx = n_cal + 1 - max(1, int(round(pfa * (n_cal + 1))))  # 1-indexed order stat
    print(f"Elapsed: {time.time() - t0:.2f}s | N_R={N_R}, N_RF={N_RF}, U_UL={U_UL}, CNR=28dB, UL=14dB")
    for k, v in bers.items():
        print(f"  UL BER [{k:24s}]: {np.mean(v):.5f}")
    print("  Detection Pd @ Pfa=0.05 (exact order-stat H0 threshold):")
    for a in arms:
        thr = np.sort(h0_scores[a])[b_idx - 1]
        pd = np.mean(np.array(h1_scores[a]) > thr)
        print(f"    {a:24s}: thr={thr:9.3f} | Pd={100*pd:5.1f}%")
