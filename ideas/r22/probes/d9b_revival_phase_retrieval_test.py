#!/usr/bin/env python3
"""d9b: Honest test of gpt-6.2-sol's Step 6 PARK(3) revival condition on I-20261205-h03.

Fixes every issue flagged by Sol in step6_sol_h03.md:
1. Exact Rasekh, Abdelghany, Madhow & Rodwell (IEEE TWC Oct 2021) Table I & Fig. 9 4-term PSD:
   - Fs = 5 GHz, fn_PLL = 1 MHz, zeta = 0.707, W_tr = 10
   - a0 = 2.25e-11, a1 = 9e-4, a2 = 9e2, a3 = 9e8 => verify q0..q3 and sigma_phi^2 = 0.13 rad^2!
   - Reproduces Rasekh Fig. 10a normal point (N=256, beta=1/4 => K=64, SNR=14 dB, uncoded Gray QPSK BER).
2. Fixes QPSK constellation bug (0.25 * pi * (2*k + 1), true 4-point QPSK, verified!).
3. Zero ground-truth leak in causal decision-directed constellation tracker (uses last pilot phase to seed,
   nearest-neighbor QPSK hard decision NN(y_k) on data, NEVER touches s_dat before final scoring).
4. Equips N_T in {1, 2, 4, 8, 16, 32} symmetrically with BOTH:
   - (L) Linear Sample-Covariance IRC + Causal DD Tracker (O(B) MACs/sym);
   - (NL) Joint Multi-Snapshot Alternating Phase-Subspace Calibration on Y_im (refining H_J subspace AND
          per-snapshot training phases) + Per-Snapshot Gauss-Newton Joint Tile-Phase & Amplitude Estimation
          on Y_pil (to estimate coherent h0) and Y_dat!
"""
import time
import numpy as np


def build_rasekh_exact_psd(N_fft=32768, fs_hz=5e9, fn_pll_hz=1e6, zeta=0.707, scale_mask=1.0):
    """Exact 4-term oscillator mask L(f) = a0 + a1/|f| + a2/f^2 + a3/|f|^3 from Rasekh Fig. 9 & Table I."""
    freqs = np.fft.fftfreq(N_fft, d=1.0 / fs_hz)
    df = fs_hz / N_fft
    s_lap = 1j * 2.0 * np.pi * freqs
    wn = 2.0 * np.pi * fn_pll_hz
    denom = (s_lap ** 2) + 2.0 * zeta * wn * s_lap + (wn ** 2)
    H_vco = np.where(freqs == 0.0, 0.0, (s_lap ** 2) / denom)
    H_ref = np.where(freqs == 0.0, 1.0, (2.0 * zeta * wn * s_lap + (wn ** 2)) / denom)

    f_abs = np.where(freqs == 0.0, np.inf, np.abs(freqs))
    a0, a1, a2, a3 = 2.25e-11 * scale_mask, 9.0e-4 * scale_mask, 9.0e2 * scale_mask, 9.0e8 * scale_mask
    L_vco = a0 + a1 / f_abs + a2 / (f_abs ** 2) + a3 / (f_abs ** 3)
    L_vco[0] = 0.0
    # Discrete PSD bin variance: S_bin[k] = L_vco(f_k) * |H_vco(f_k)|^2 * df
    var_bins_vco = L_vco * (np.abs(H_vco) ** 2) * df

    # Reference oscillator: Rasekh Sec. VI p. 11: L_ref(f) lower than VCO by Nf^2 (or matching sigma_0^2 = 4.4e-5)
    Nf = 14.0
    L_ref = L_vco / (Nf ** 2)
    var_bins_ref = L_ref * (np.abs(H_ref) ** 2) * df

    # Check q0..q3 integrals against Rasekh Table I:
    nz = freqs != 0.0
    q0 = float(np.sum((np.abs(H_vco[nz]) ** 2) * df))
    q1 = float(np.sum((np.abs(H_vco[nz]) ** 2) / f_abs[nz] * df))
    q2 = float(np.sum((np.abs(H_vco[nz]) ** 2) / (f_abs[nz] ** 2) * df))
    q3 = float(np.sum((np.abs(H_vco[nz]) ** 2) / (f_abs[nz] ** 3) * df))
    return freqs, var_bins_vco, var_bins_ref, (q0, q1, q2, q3)


def sample_pll_trajectories(rng, NT, N_sym, var_bins_vco, var_bins_ref):
    N_fft = len(var_bins_vco)
    # Real time-domain Gaussian process with sum(var_bins) variance:
    # Re(ifft(w * sqrt(2 * var_bins) * N_fft)) where w ~ CN(0, 1):
    # Var[Re(1/N_fft sum_k w_k c_k e^{j...})] = (1/(2 N_fft^2)) sum_k c_k^2 => c_k = N_fft * sqrt(2 * var_bins_k)!
    w_vco = (rng.standard_normal((NT, N_fft)) + 1j * rng.standard_normal((NT, N_fft))) / np.sqrt(2.0)
    phi_vco = np.real(np.fft.ifft(w_vco * (N_fft * np.sqrt(2.0 * var_bins_vco))[None, :], axis=1))
    w_ref = (rng.standard_normal(N_fft) + 1j * rng.standard_normal(N_fft)) / np.sqrt(2.0)
    phi_ref = np.real(np.fft.ifft(w_ref * (N_fft * np.sqrt(2.0 * var_bins_ref))))
    return phi_vco[:, :N_sym] + phi_ref[None, :N_sym]


def qpsk_syms(rng, shape):
    idx = rng.integers(0, 4, size=shape)
    # Gray QPSK: 0->(+1+1j), 1->(-1+1j), 2->(+1-1j), 3->(-1-1j) / sqrt(2)
    b0 = 1.0 - 2.0 * (idx & 1)
    b1 = 1.0 - 2.0 * ((idx >> 1) & 1)
    return (b0 + 1j * b1) / np.sqrt(2.0), idx


def qpsk_hard_slice(y):
    b0 = np.where(np.real(y) >= 0.0, 1.0, -1.0)
    b1 = np.where(np.imag(y) >= 0.0, 1.0, -1.0)
    return (b0 + 1j * b1) / np.sqrt(2.0)


def qpsk_ber(y, idx_true):
    b0_hat = (np.real(y) < 0.0).astype(int)
    b1_hat = (np.imag(y) < 0.0).astype(int)
    b0_tr = idx_true & 1
    b1_tr = (idx_true >> 1) & 1
    return 0.5 * (np.mean(b0_hat != b0_tr) + np.mean(b1_hat != b1_tr))


def causal_dd_track(yo_pil, s_pil, yo_dat, W_tr=10):
    """Strictly causal decision-directed constellation tracker (Rasekh Sec. IV-B, Eq. 10).
    Initialized ONLY from pilot symbols; never reads true data symbols!
    """
    N_pil = len(s_pil)
    N_dat = len(yo_dat)
    # Seed history buffer with last W_tr pilot phase errors
    hist = list(np.angle(yo_pil[-W_tr:] * s_pil[-W_tr:].conj()))
    # Unwrap history smoothly
    hist = list(np.unwrap(np.array(hist)))
    y_corr = np.empty(N_dat, dtype=complex)
    for n in range(N_dat):
        phi_pred = float(np.mean(hist[-W_tr:]))
        yc = yo_dat[n] * np.exp(-1j * phi_pred)
        y_corr[n] = yc
        s_hat = qpsk_hard_slice(yc)
        raw_err = np.angle(yo_dat[n] * s_hat.conj())
        # Unwrap relative to phi_pred
        diff = (raw_err - phi_pred + np.pi) % (2.0 * np.pi) - np.pi
        hist.append(phi_pred + diff)
    return y_corr


def gn_tile_phase_and_amp(Y_mat, G_sub, NT, sigma2_noise=0.32, sigma_phi2_prior=0.13, n_iter=8, reg=1e-4):
    """Vectorized per-snapshot MAP Gauss-Newton / Coordinate-Maximization joint estimation of tile phases
    theta (NT x M) and subspace amplitudes X (R x M) for model Y_{t,m} = e^{j theta_{t,m}} G_t X_m + Z!
    Fixes ZERO-MEAN circular gauge angle(mean_t(e^{j theta_{t,m}})) = 0 AND applies MAP Gaussian prior
    -(1 / (2 * sigma_phi2_prior)) * theta^2 vs likelihood (2 / sigma2_noise) * Re(e^{-j theta} inner),
    so residual common phase is bar_phi = (1/NT) sum_t phi_t with variance sigma_phi^2 / NT (NOT phi_0)!
    """
    B, M = Y_mat.shape
    R = G_sub.shape[1]
    N0 = B // NT
    theta = np.zeros((NT, M), dtype=float)
    GTG = G_sub.conj().T @ G_sub + reg * np.eye(R)
    G_pinv = np.linalg.solve(GTG, G_sub.conj().T)  # R x B
    prior_prec = 1.0 / max(sigma_phi2_prior, 1e-4)
    inv_sig2 = 2.0 / max(sigma2_noise, 1e-6)

    for _ in range(n_iter):
        phase_full = np.repeat(theta, N0, axis=0)
        Y_unrot = np.exp(-1j * phase_full) * Y_mat
        X_hat = G_pinv @ Y_unrot  # R x M
        U_pred = G_sub @ X_hat     # B x M
        inner = np.sum((U_pred.conj() * Y_mat).reshape(NT, N0, M), axis=1)  # NT x M
        # Damped MAP Newton step on J(theta) = -inv_sig2 * Re(e^{-j theta} * inner) + 0.5 * prior_prec * theta^2:
        z_rot = np.exp(-1j * theta) * inner
        grad = -inv_sig2 * np.imag(z_rot) + prior_prec * theta
        hess = np.maximum(inv_sig2 * np.real(z_rot), 0.0) + prior_prec + 1e-4
        theta = theta - np.clip(grad / hess, -0.8, 0.8)
        # Zero-mean gauge across the NT tiles (minimizes sum_t (phi_t - c)^2 => c = mean_t phi_t!)
        theta = theta - np.mean(theta, axis=0, keepdims=True)
    phase_full = np.repeat(theta, N0, axis=0)
    Y_unrot = np.exp(-1j * phase_full) * Y_mat
    X_hat = G_pinv @ Y_unrot
    return theta, X_hat, Y_unrot


def blind_calibrate_im_subspace(Y_im, RJ, NT, sigma2_noise=0.32, sigma_phi2_prior=0.13, n_outer=10):
    """Joint multi-snapshot alternating MAP phase + rank-RJ subspace estimation on Y_im (B x N_im)!"""
    B, M = Y_im.shape
    R_im = (Y_im @ Y_im.conj().T) / M
    ev, eU = np.linalg.eigh(R_im)
    G_hat = eU[:, -RJ:]
    for _ in range(n_outer):
        _, _, Y_unrot = gn_tile_phase_and_amp(Y_im, G_hat, NT, sigma2_noise=sigma2_noise, sigma_phi2_prior=sigma_phi2_prior, n_iter=4)
        R_un = (Y_unrot @ Y_unrot.conj().T) / M
        ev, eU = np.linalg.eigh(R_un)
        G_hat = eU[:, -RJ:]
    return G_hat


def run_all():
    t0 = time.time()
    rng = np.random.default_rng(2026120599)
    freqs, vb_vco, vb_ref, qs = build_rasekh_exact_psd(N_fft=32768)
    print(f"Rasekh Table I check: q0={qs[0]:.2e} (TabI: 5.0e9), q1={qs[1]:.2f} (TabI: 15), "
          f"q2={qs[2]:.2e} (TabI: 2.2e-6), q3={qs[3]:.2e} (TabI: 1.6e-12)")
    print(f"Total VCO var = {np.sum(vb_vco):.4f} rad^2 (TabI: 0.1300), Ref raw var = {np.sum(vb_ref):.5f}")
    # Verify sample generator variance:
    ph_test = sample_pll_trajectories(rng, 16, 1024, vb_vco, vb_ref)
    print(f"Sampled trajectory empirical variance = {np.var(ph_test):.4f} rad^2")

    # 1. Reproduce Rasekh Fig. 10a normal point: N=256, NT in {4, 16, 64}, beta=1/4 (K=64), SNR=14 dB, equal-power ULA!
    N_ras = 256; K_ras = 64; snr_ras = 14.0
    sigma2_ras = (10.0 ** (-snr_ras / 10.0)) * N_ras
    bers_ras = {nt: [] for nt in [4, 16, 64]}
    for _ in range(8):
        # ULA channels with minimum separation 2*pi/N (Rasekh Sec. V, p. 10)
        grid = np.linspace(-np.pi, np.pi, N_ras, endpoint=False)
        omegas = rng.choice(grid, size=K_ras, replace=False)
        ant_idx = np.arange(N_ras)[:, None]
        H_ras = np.exp(1j * ant_idx * omegas[None, :])
        S_ras, idx_ras = qpsk_syms(rng, (K_ras, 128))
        Z_ras = np.sqrt(sigma2_ras / 2.0) * (rng.standard_normal((N_ras, 128)) + 1j * rng.standard_normal((N_ras, 128)))
        phi_ras = sample_pll_trajectories(rng, 64, 128, vb_vco, vb_ref)
        for nt in [4, 16, 64]:
            n0 = N_ras // nt
            Dp = np.exp(1j * np.repeat(phi_ras[:nt, :], n0, axis=0))
            Y_r = Dp * (H_ras @ S_ras) + Z_ras
            # Naive LMMSE Eq. (8)
            W8 = np.linalg.solve(H_ras @ H_ras.conj().T + sigma2_ras * np.eye(N_ras), H_ras)
            Yo = W8.conj().T @ Y_r
            for k in range(16):
                yc = causal_dd_track(Yo[k, :16], S_ras[k, :16], Yo[k, 16:], W_tr=10)
                bers_ras[nt].append(qpsk_ber(yc, idx_ras[k, 16:]))
    print("Rasekh Fig.10a reproduction (N=256, K=64, SNR=14dB, sigma_phi^2=0.13): "
          + ", ".join(f"NT={nt}: BER={np.mean(bers_ras[nt]):.4e}" for nt in [4, 16, 64]))

    # 2. Honest Steelman Showdown under BOTH Rasekh nominal (sigma_phi^2=0.13) and Low-PN (sigma_phi^2=0.03):
    for label, smask in [("LowPN_0.03rad2", 0.03 / 0.13), ("RasekhNom_0.13rad2", 1.0)]:
        _, vb_v, vb_r, _ = build_rasekh_exact_psd(N_fft=16384, scale_mask=smask)
        B = 32; RJ = 4; N_im = 128; N_pil = 64; N_dat = 256; N_tot = N_im + N_pil + N_dat
        sigma2 = (10.0 ** (-20.0 / 10.0)) * B
        print(f"\n=== Showdown [{label}] B=32, RJ=4, N_im=128, N_pil=64, N_dat=256, P_int=+28 dB (True 4-QPSK, Causal DD) ===")
        P_int = 10.0 ** (28.0 / 10.0)
        rho_j = P_int / RJ
        NTs = [1, 2, 4, 8, 16, 32]
        res = {m: {nt: [] for nt in NTs} for m in ["Lin_BlindIRC", "NL_BlindJointCal", "NL_OracleH", "Lin_RasekhEq8"]}
        bers = {m: {nt: [] for nt in NTs} for m in ["Lin_BlindIRC", "NL_BlindJointCal", "NL_OracleH", "Lin_RasekhEq8"]}
        times = {m: {nt: 0.0 for nt in NTs} for m in ["Lin_BlindIRC", "NL_BlindJointCal"]}

        for _ in range(32):
            h0 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(2.0)
            H_i = (rng.standard_normal((B, RJ)) + 1j * rng.standard_normal((B, RJ))) / np.sqrt(2.0)
            s_all, idx_all = qpsk_syms(rng, N_tot)
            s_all[:N_im] = 0.0
            S_i = np.sqrt(rho_j / 2.0) * (rng.standard_normal((RJ, N_tot)) + 1j * rng.standard_normal((RJ, N_tot)))
            Z = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((B, N_tot)) + 1j * rng.standard_normal((B, N_tot)))
            X_clean = np.outer(h0, s_all) + H_i @ S_i
            phi_all = sample_pll_trajectories(rng, 32, N_tot, vb_v, vb_r)

            s_pil = s_all[N_im:N_im + N_pil]
            s_dat = s_all[N_im + N_pil:]
            idx_dat = idx_all[N_im + N_pil:]

            for nt in NTs:
                n0 = B // nt
                Dp = np.exp(1j * np.repeat(phi_all[:nt, :], n0, axis=0))
                Y = Dp * X_clean + Z
                Y_im = Y[:, :N_im]
                Y_pil = Y[:, N_im:N_im + N_pil]
                Y_dat = Y[:, N_im + N_pil:]

                def score(yo_p, yo_d):
                    yc = causal_dd_track(yo_p, s_pil, yo_d, W_tr=10)
                    ge = np.mean(yc * s_dat.conj())
                    sinr = (np.abs(ge) ** 2) / max(np.mean(np.abs(yc - ge * s_dat) ** 2), 1e-12)
                    ber = qpsk_ber(yc, idx_dat)
                    return sinr, ber

                # (1) Linear Blind CSI-IM IRC
                ta = time.perf_counter()
                R_im = (Y_im @ Y_im.conj().T) / N_im + 1e-5 * np.eye(B)
                h_hat = (Y_pil @ s_pil.conj()) / N_pil
                w_lin = np.linalg.solve(R_im, h_hat)
                yo_p = w_lin.conj() @ Y_pil
                yo_d = w_lin.conj() @ Y_dat
                times["Lin_BlindIRC"][nt] += time.perf_counter() - ta
                si, be = score(yo_p, yo_d)
                res["Lin_BlindIRC"][nt].append(si); bers["Lin_BlindIRC"][nt].append(be)

                # (2) Nonlinear Blind Joint Alternating Calibration on Y_im + Per-Snapshot Phase-Retrieval GN on Y_pil & Y_dat!
                tb = time.perf_counter()
                sp2 = 0.13 * smask
                G_j_hat = blind_calibrate_im_subspace(Y_im, RJ, nt, sigma2_noise=sigma2, sigma_phi2_prior=sp2, n_outer=10)
                # Estimate tile phases on Y_pil using G_j_hat, unrotate Y_pil, project out G_j_hat to estimate clean h0!
                _, _, Y_pil_unrot = gn_tile_phase_and_amp(Y_pil, G_j_hat, nt, sigma2_noise=sigma2 + 1.0, sigma_phi2_prior=sp2, n_iter=8)
                P_orth = np.eye(B) - G_j_hat @ np.linalg.solve(G_j_hat.conj().T @ G_j_hat + 1e-6 * np.eye(RJ), G_j_hat.conj().T)
                h0_nl = (P_orth @ (Y_pil_unrot @ s_pil.conj())) / N_pil
                # Now run joint (h0_nl, G_j_hat) per-snapshot GN on Y_pil and Y_dat!
                G_full_hat = np.column_stack([h0_nl, G_j_hat])
                _, X_pil_hat, _ = gn_tile_phase_and_amp(Y_pil, G_full_hat, nt, sigma2_noise=sigma2, sigma_phi2_prior=sp2, n_iter=8)
                _, X_dat_hat, _ = gn_tile_phase_and_amp(Y_dat, G_full_hat, nt, sigma2_noise=sigma2, sigma_phi2_prior=sp2, n_iter=8)
                times["NL_BlindJointCal"][nt] += time.perf_counter() - tb
                si, be = score(X_pil_hat[0, :], X_dat_hat[0, :])
                res["NL_BlindJointCal"][nt].append(si); bers["NL_BlindJointCal"][nt].append(be)

                # (3) Nonlinear Per-Snapshot GN with ORACLE True [h0, H_i]
                G_true = np.column_stack([h0, H_i])
                _, X_p_or, _ = gn_tile_phase_and_amp(Y_pil, G_true, nt, sigma2_noise=sigma2, sigma_phi2_prior=sp2, n_iter=8)
                _, X_d_or, _ = gn_tile_phase_and_amp(Y_dat, G_true, nt, sigma2_noise=sigma2, sigma_phi2_prior=sp2, n_iter=8)
                si, be = score(X_p_or[0, :], X_d_or[0, :])
                res["NL_OracleH"][nt].append(si); bers["NL_OracleH"][nt].append(be)

                # (4) Linear Rasekh Eq. (8) with true h0, H_i (anchored on pilot mean phase)
                bar_p = np.mean(np.repeat(phi_all[:nt, N_im:N_im + N_pil], n0, axis=0), axis=1)
                h0_e = h0 * np.exp(1j * bar_p); Hi_e = H_i * np.exp(1j * bar_p[:, None])
                w8 = np.linalg.solve(rho_j * (Hi_e @ Hi_e.conj().T) + sigma2 * np.eye(B), h0_e)
                si, be = score(w8.conj() @ Y_pil, w8.conj() @ Y_dat)
                res["Lin_RasekhEq8"][nt].append(si); bers["Lin_RasekhEq8"][nt].append(be)

        for m in ["Lin_BlindIRC", "NL_BlindJointCal", "NL_OracleH", "Lin_RasekhEq8"]:
            s_str = " | ".join(f"NT={nt:2d}:{10*np.log10(np.mean(res[m][nt])):5.2f}dB(BER={np.mean(bers[m][nt]):.3f})" for nt in NTs)
            t_str = f" [time={sum(times[m].values()):.2f}s]" if m in times else ""
            print(f"  {m:16s}: {s_str}{t_str}")

    print(f"\nTotal elapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    run_all()
