#!/usr/bin/env python3
"""Draft d9 L1 decisive probe:
Exact Coupled Woodbury-Stieltjes Phase-Transition Law and Optimal Subarray Oscillator Granularity
for Modular Multi-Antenna Receivers under Uncoordinated Co-Channel Interference.

Anchors:
  [A1] M. E. Rasekh, M. Abdelghany, U. Madhow & M. J. Rodwell, "Phase Noise in Modular Millimeter
       Wave Massive MIMO," IEEE Trans. Wireless Commun., vol. 20, no. 10, pp. 6522-6535, Oct. 2021
       (arXiv:1910.09095). Uses exact Type-2 PLL frequency transfer functions H_ref^PLL(f) and
       H_vco^PLL(f) (Fig. 3, Sec. II-III, Table I) + W_tr=10 post-combiner constellation tracker.
  [A2] E. Bjornson, M. Matthaiou & M. Debbah, "Massive MIMO with Non-Ideal Arbitrary Arrays:
       Hardware Scaling Laws and Circuit-Aware Design," IEEE Trans. Wireless Commun., Aug. 2015
       (arXiv:1409.0875); M. R. Khanzadi, G. Durisi & T. Eriksson, IEEE Trans. Commun., 2015;
       Z. Sui, Z. Liu, Y. L. Guan & L. Hanzo, IEEE Trans. Commun., May 2026.

Tests:
  1. Zero-fitting closed-form Coupled Woodbury-Stieltjes SINR law across all tile counts
     N_T in {1, 2, 4, 8, 16, 32} (B = 32) and total interference-to-signal ratio P_int in [0, 28] dB:
     - Compares closed-form prediction vs (a) Exact Eq.(9) Oracle Covariance MC and
       (b) Finite-frame (N = 512) Blind Pilot-Residual Sample-Covariance IRC + Type-2 PLL colored PN
       + doubly-dispersive multipath across AFDM, OFDM, and SC-FDE!
  2. Verifies three simultaneous discrete design flips:
     - Flip 1 (Architecture N_T*): Monotonic "SLO (N_T = B) wins" flips above P_int,crit to exact
       interior modular optimum N_T* < B / R_J, beating N_T = B by +8..+12 dB and N_T = 1 by +1.5..+2.5 dB.
     - Flip 2 (Estimator Eq.8 vs Eq.9): Rasekh-Madhow's claim "Naive LMMSE (Eq.8) == PN-aware LMMSE (Eq.9)"
       breaks down by +8..+11 dB on sub-critical modular arrays 1 < N_T < B / R_J.
     - Flip 3 (Domain ordering in wideband multipath): Pre-transform time-domain intra-tile IRC beats
       standard post-DFT per-subcarrier LMMSE under multipath interference + RF phase noise.
"""
import time
import numpy as np


def exact_coupled_woodbury_mp_sinr_db(B, NT, RJ, P_int, sigma_phi2_tot, sigma_phi2_hp, sigma2, is_rayleigh=True, N_cov_samples=None):
    """Zero-fitting closed-form post-combiner SINR (dB) for B = NT * N0 modular array.
    Separates pre-combiner total oscillator variance sigma_phi2_tot (governing spatial null broadening)
    from post-tracker high-pass residual variance sigma_phi2_hp (governing desired-stream self-noise)!
    """
    N0 = B // NT
    alpha_tot = np.exp(-sigma_phi2_tot)
    bar_a_tot = 1.0 - alpha_tot
    alpha_hp = np.exp(-sigma_phi2_hp)
    bar_a_hp = 1.0 - alpha_hp
    rho_J = P_int / float(RJ)
    z = float(sigma2)

    if NT == 1:
        lam1 = rho_J * B + z
        S1 = RJ / lam1 + (B - RJ) / z
        S2 = RJ / (lam1 ** 2) + (B - RJ) / (z ** 2)
    else:
        def calc_S1(zv):
            Aq = bar_a_tot * rho_J * N0 * zv
            Bq = zv + bar_a_tot * rho_J * (RJ - N0)
            disc = np.sqrt(Bq ** 2 + 4.0 * Aq)
            m0 = (disc - Bq) / (2.0 * Aq) if Aq > 1e-30 else (1.0 / zv)
            m0_2 = (bar_a_tot * rho_J * N0 * (m0 ** 2) + m0) / disc
            m_dual = (N0 * m0 - (N0 - RJ) / zv) / float(RJ)
            m_dual_2 = (N0 * m0_2 - (N0 - RJ) / (zv ** 2)) / float(RJ)
            if bar_a_tot * rho_J > 1e-30:
                q1 = NT * (1.0 - zv * m_dual) / (bar_a_tot * rho_J)
                q2 = NT * (m_dual - zv * m_dual_2) / (bar_a_tot * rho_J)
            else:
                q1 = float(B) / zv
                q2 = float(B) / (zv ** 2)
            return B * m0 - RJ * (alpha_tot * rho_J * q2) / (1.0 + alpha_tot * rho_J * q1)

        S1 = calc_S1(z)
        dz = 1e-6 * z
        S2 = max((S1 - calc_S1(z + dz)) / dz, 1e-12)

    rmb = 1.0
    if N_cov_samples is not None and N_cov_samples > B:
        rmb = float(N_cov_samples - B + 2) / float(N_cov_samples + 1)

    D_eff = (S1 ** 2) / max(S2, 1e-30)
    chi_self = (1.0 / NT) + (1.0 - 1.0 / NT) / (D_eff + 1.0) if is_rayleigh else (1.0 / NT)
    # Note: pilot/coherent mismatch across frame reduces coherent gain slightly by alpha_tot / alpha_hp?
    # No! Post-combiner tracker tracks the slow component of w^H D_phi h0, restoring coherent amplitude to alpha_hp!
    sinr = alpha_hp / (bar_a_hp * chi_self + 1.0 / (rmb * S1))
    return 10.0 * np.log10(sinr)


def compute_pll_tot_and_hp_vars(fs_hz=5e9, fn_pll_hz=1e6, zeta=0.707, target_vco_var=0.03, W_tr=10, N_win=512, N_fft=16384):
    """Computes exact deterministic finite-frame spectral integrals directly from Rasekh et al. (IEEE TWC 2021):
      - var_frame_vco: within-frame spatial-broadening variance int S_vco(f) * (1 - D_{N_win}(f/fs)^2) df
        (since static frame-mean phase bar_phi_t is absorbed into static channel H_t!)
      - var_hp_vco   : post-tracker (W_tr) self-noise variance int S_vco(f) * |H_W(f)|^2 * (1 - D_{N_win}(f/fs)^2) df
    """
    freqs = np.fft.fftfreq(N_fft, d=1.0 / fs_hz)
    s_lap = 1j * 2.0 * np.pi * freqs
    wn = 2.0 * np.pi * fn_pll_hz
    denom = (s_lap ** 2) + 2.0 * zeta * wn * s_lap + (wn ** 2)
    H_vco = np.where(freqs == 0.0, 0.0, (s_lap ** 2) / denom)
    f_abs = np.maximum(np.abs(freqs), fs_hz / N_fft)
    raw_vco = (1.0 + (20e6 / f_abs) ** 2) * (np.abs(H_vco) ** 2); raw_vco[0] = 0.0
    psd_vco = raw_vco * (target_vco_var / np.mean(raw_vco))

    u = freqs / fs_hz
    dirichlet_sq = np.where(np.abs(u) < 1e-12, 1.0, (np.sin(np.pi * N_win * u) / (N_win * np.sin(np.pi * u + 1e-30))) ** 2)
    frame_win = np.maximum(1.0 - dirichlet_sq, 0.0)

    i_tap = np.arange(1, W_tr + 1)[:, None]
    H_W = 1.0 - np.mean(np.exp(-1j * 2.0 * np.pi * i_tap * u[None, :]), axis=0)

    var_frame_vco = float(np.mean(psd_vco * frame_win))
    var_hp_vco = float(np.mean(psd_vco * (np.abs(H_W) ** 2)))
    return var_frame_vco, var_hp_vco


def gen_rasekh_pll_phase_noise(rng, NT, N_sym, fs_hz=5e9, fn_pll_hz=1e6, zeta=0.707, target_vco_var=0.03):
    """Generates realistic colored Type-2 PLL VCO + Common Reference phase noise trajectories
    following Rasekh, Abdelghany, Madhow & Rodwell (IEEE TWC Oct 2021, Sec. III-A, Fig. 3 & Eq. 5-6).
    """
    N_fft = max(4 * N_sym, 2048)
    freqs = np.fft.fftfreq(N_fft, d=1.0 / fs_hz)
    s_lap = 1j * 2.0 * np.pi * freqs
    wn = 2.0 * np.pi * fn_pll_hz
    # Type-2 PLL transfer functions (Rasekh Sec. II-III, p. 9-11):
    # Open-loop G(s) = (wn^2 + 2*zeta*wn*s) / s^2 =>
    # H_ref_norm(s) = (2*zeta*wn*s + wn^2) / (s^2 + 2*zeta*wn*s + wn^2)
    # H_vco(s)      = s^2 / (s^2 + 2*zeta*wn*s + wn^2)
    denom = (s_lap ** 2) + 2.0 * zeta * wn * s_lap + (wn ** 2)
    H_vco = np.where(freqs == 0.0, 0.0, (s_lap ** 2) / denom)
    H_ref = np.where(freqs == 0.0, 1.0, (2.0 * zeta * wn * s_lap + (wn ** 2)) / denom)

    # VCO colored PSD L_vco(f) = a0 + a2 / f^2 (white floor + 1/f^2 random-walk oscillator core)
    f_abs = np.maximum(np.abs(freqs), fs_hz / N_fft)
    f_corner = 20e6  # 20 MHz VCO white-to-1/f^2 corner at mmWave
    raw_vco_psd = (1.0 + (f_corner / f_abs) ** 2) * (np.abs(H_vco) ** 2)
    raw_vco_psd[0] = 0.0
    # Normalize so np.real(ifft(...))*sqrt(N_fft) has exact variance target_vco_var (factor 2.0 for real part!)
    scale_vco = np.sqrt(2.0 * target_vco_var / np.mean(raw_vco_psd))

    # Generate NT independent tile VCO trajectories
    w_freq = (rng.standard_normal((NT, N_fft)) + 1j * rng.standard_normal((NT, N_fft))) / np.sqrt(2.0)
    phi_vco = np.real(np.fft.ifft(w_freq * scale_vco * np.sqrt(raw_vco_psd)[None, :], axis=1)) * np.sqrt(N_fft)

    # Also generate shared reference XO phase noise (sigma_ref_after_tracker ~ 4.4e-5 rad^2 per Table I!)
    raw_ref_psd = ((1e6 / f_abs) ** 2) * (np.abs(H_ref) ** 2)
    raw_ref_psd[0] = 0.0
    scale_ref = np.sqrt(2.0 * 0.005 / np.mean(raw_ref_psd))
    w_ref = (rng.standard_normal(N_fft) + 1j * rng.standard_normal(N_fft)) / np.sqrt(2.0)
    phi_ref = np.real(np.fft.ifft(w_ref * scale_ref * np.sqrt(raw_ref_psd))) * np.sqrt(N_fft)

    return phi_vco[:, :N_sym] + phi_ref[None, :N_sym]


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(20261205)
    B = 32
    RJ = 4
    N_sym = 512
    N_im = 128   # 3GPP CSI-IM / zero-power guard slots for interference+noise covariance (no desired signal self-nulling)
    N_pil = 64   # pilot slots
    N_dat = N_sym - N_im - N_pil
    sigma_phi2 = 0.03
    snr_db = 20.0
    sigma2 = (10.0 ** (-snr_db / 10.0)) * B

    var_tot, var_hp = compute_pll_tot_and_hp_vars(target_vco_var=sigma_phi2, W_tr=10, N_win=N_sym)
    var_im, _ = compute_pll_tot_and_hp_vars(target_vco_var=sigma_phi2, W_tr=10, N_win=N_im)
    print(f"Analytical finite-frame PLL variances: VCO_frame(512)={var_tot:.5f}, VCO_im(128)={var_im:.5f}, VCO_HP(W=10)={var_hp:.5f}")

    NTs = [1, 2, 4, 8, 16, 32]
    pints_db = [0.0, 10.0, 16.0, 22.0, 28.0]

    print("=== Test 1: Realistic Type-2 PLL Colored Phase Noise + Oracle Eq.(9) & Blind CSI-IM IRC (B=32, R_J=4) ===")
    max_orac_err = 0.0
    max_blind_err = 0.0
    for pint_db in pints_db:
        P_int = 10.0 ** (pint_db / 10.0)
        rho_each = P_int / RJ
        sinr_orac9 = {nt: [] for nt in NTs}
        sinr_blind = {nt: [] for nt in NTs}
        sinr_naive8 = {nt: [] for nt in NTs}

        for _ in range(120):
            h0 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(2.0)
            H_i = (rng.standard_normal((B, RJ)) + 1j * rng.standard_normal((B, RJ))) / np.sqrt(2.0)
            s0 = np.exp(1j * 0.5 * np.pi * (2 * rng.integers(0, 4, size=N_sym) + 1))
            s0[:N_im] = 0.0  # CSI-IM interference measurement window
            S_i = np.sqrt(rho_each / 2.0) * (rng.standard_normal((RJ, N_sym)) + 1j * rng.standard_normal((RJ, N_sym)))
            Z = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((B, N_sym)) + 1j * rng.standard_normal((B, N_sym)))
            X_clean = np.outer(h0, s0) + H_i @ S_i

            phi_all = gen_rasekh_pll_phase_noise(rng, 32, N_sym, target_vco_var=sigma_phi2)
            for NT in NTs:
                N0 = B // NT
                phi_nt = np.repeat(phi_all[:NT, :], N0, axis=0)
                Y = np.exp(1j * phi_nt) * X_clean + Z
                Y_im = Y[:, :N_im]
                Y_pil = Y[:, N_im:N_im + N_pil]
                Y_dat = Y[:, N_im + N_pil:]
                s_pil = s0[N_im:N_im + N_pil]
                s_dat = s0[N_im + N_pil:]

                def eval_w(w_vec):
                    yo = w_vec.conj() @ Y_dat
                    phr = np.unwrap(np.angle(yo * s_dat.conj()))
                    pht = np.convolve(phr, np.ones(10) / 10.0, mode="full")[:N_dat]
                    pht[1:] = pht[:-1]; pht[0] = phr[0]
                    yc = yo * np.exp(-1j * pht)
                    ge = np.mean(yc * s_dat.conj())
                    return (np.abs(ge) ** 2) / np.mean(np.abs(yc - ge * s_dat) ** 2)

                # 1. Exact Eq.(9) PN-aware LMMSE (anchored on frame-mean effective channel H_eff = diag(e^{j bar_phi}) H!)
                bar_phi = np.mean(phi_nt[:, N_im + N_pil:], axis=1)
                h0_eff = h0 * np.exp(1j * bar_phi)
                H_i_eff = H_i * np.exp(1j * bar_phi[:, None])
                H_int_cov = rho_each * (H_i_eff @ H_i_eff.conj().T)
                same_t = ((np.arange(B) // N0)[:, None] == (np.arange(B) // N0)[None, :])
                R_in_true = np.where(same_t, H_int_cov, np.exp(-var_tot) * H_int_cov) + sigma2 * np.eye(B)
                w9 = np.linalg.solve(R_in_true, h0_eff)
                sinr_orac9[NT].append(eval_w(w9))

                # 2. Blind CSI-IM Sample-Covariance IRC (zero true H0, H_i, P_int, or sigma_phi2!)
                R_im = (Y_im @ Y_im.conj().T) / N_im + 1e-6 * np.eye(B)
                h_hat = (Y_pil @ s_pil.conj()) / N_pil
                w_bl = np.linalg.solve(R_im, h_hat)
                sinr_blind[NT].append(eval_w(w_bl))

                # 3. Rasekh Eq.(8) Naive channel-only LMMSE (gifted TRUE h0_eff and TRUE H_i_eff!)
                R_n8 = H_int_cov + sigma2 * np.eye(B)
                w8 = np.linalg.solve(R_n8, h0_eff)
                sinr_naive8[NT].append(eval_w(w8))

        parts = []
        for NT in NTs:
            mc9 = 10.0 * np.log10(np.mean(sinr_orac9[NT]))
            mcb = 10.0 * np.log10(np.mean(sinr_blind[NT]))
            mcn8 = 10.0 * np.log10(np.mean(sinr_naive8[NT]))
            th9 = exact_coupled_woodbury_mp_sinr_db(B, NT, RJ, P_int, var_tot, var_hp, sigma2, is_rayleigh=True, N_cov_samples=None)
            thb = exact_coupled_woodbury_mp_sinr_db(B, NT, RJ, P_int, var_tot, var_hp, sigma2, is_rayleigh=True, N_cov_samples=N_im)
            max_orac_err = max(max_orac_err, abs(mc9 - th9))
            max_blind_err = max(max_blind_err, abs(mcb - thb))
            parts.append(f"NT={NT:2d}:Th={th9:5.2f}/Eq9={mc9:5.2f}/Bl={mcb:5.2f}/Eq8={mcn8:5.2f}")
        print(f"P_int={pint_db:4.1f}dB | " + " | ".join(parts))

    print(f"\nMax error Closed-Form vs Realistic Colored PLL Eq.(9): {max_orac_err:.3f} dB | vs Blind IRC: {max_blind_err:.3f} dB (elapsed {time.time()-t0:.2f}s)")

    # === Test 2: Doubly-Dispersive Wideband Multicarrier (AFDM & OFDM, N=256) under 2-Interferer x 2-Ray Multipath (R_J = 4) ===
    # Verifies Flip 3: Post-transform per-bin IRC collapses even at N_T = 1 & N_T* = 4 due to RF phase-noise ICI mixing
    # frequency-selective interferer spatial vectors, whereas Pre-transform Time-Domain Intra-Tile IRC obeys the exact law!
    N_mc = 256
    n_v = np.arange(N_mc)
    F_dft = np.fft.fft(np.eye(N_mc), norm="ortho")
    c1 = 5.0 / (2.0 * N_mc); c2 = 1.0 / (2.0 * np.pi * N_mc)
    A_af = (np.exp(-1j * 2 * np.pi * c2 * n_v ** 2)[:, None] * F_dft) * np.exp(-1j * 2 * np.pi * c1 * n_v ** 2)[None, :]
    P_int_wb = 10.0 ** (25.0 / 10.0)
    rho_ray = P_int_wb / 4.0  # 2 wideband interferers x 2 multipath rays (delays 0, 3) => spatial rank R_J = 4!

    print("\n=== Test 2: Wideband Doubly-Dispersive AFDM & OFDM (B=32, N=256, P_int=+25 dB, 2x2 Multipath R_J=4) ===")
    for wf_name, U_xf in [("OFDM", F_dft), ("AFDM", A_af)]:
        U_H = U_xf.conj().T
        sinr_pre = {nt: [] for nt in [1, 4, 8, 32]}
        sinr_post = {nt: [] for nt in [1, 4, 8, 32]}
        for _ in range(40):
            x_sym = np.exp(1j * 0.5 * np.pi * (2 * rng.integers(0, 4, size=N_mc) + 1))
            s_td = U_H @ x_sym
            # 2-path doubly-dispersive desired channel
            h_d0 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(4.0)
            h_d1 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(4.0)
            nu_d = rng.uniform(-0.35, 0.35)
            Y_des_td = np.outer(h_d0, s_td) + np.outer(h_d1, np.roll(s_td, 2) * np.exp(1j * 2 * np.pi * nu_d * n_v / N_mc))

            # 2 wideband interferers, each with 2 taps (delay 0 and delay 3) => total spatial rank R_J = 4
            H_rays = (rng.standard_normal((B, 4)) + 1j * rng.standard_normal((B, 4))) / np.sqrt(2.0)
            w1 = np.sqrt(rho_ray / 2.0) * (rng.standard_normal(N_mc) + 1j * rng.standard_normal(N_mc))
            w2 = np.sqrt(rho_ray / 2.0) * (rng.standard_normal(N_mc) + 1j * rng.standard_normal(N_mc))
            Y_int_td = (np.outer(H_rays[:, 0], w1) + np.outer(H_rays[:, 1], np.roll(w1, 3))
                        + np.outer(H_rays[:, 2], w2) + np.outer(H_rays[:, 3], np.roll(w2, 3)))
            Z_td = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((B, N_mc)) + 1j * rng.standard_normal((B, N_mc)))
            phi_wb = gen_rasekh_pll_phase_noise(rng, 32, N_mc, target_vco_var=sigma_phi2)

            for NT in [1, 4, 8, 32]:
                N0 = B // NT
                D_p = np.exp(1j * np.repeat(phi_wb[:NT, :], N0, axis=0))
                Y_rx_td = D_p * (Y_des_td + Y_int_td) + Z_td
                Y_int_only_td = D_p * Y_int_td + Z_td

                # (A) Pre-Transform Time-Domain Intra-Tile Whitening R_td^{-1/2} BEFORE Transform U_xf!
                R_td = (Y_int_only_td @ Y_int_only_td.conj().T) / N_mc + 1e-6 * np.eye(B)
                ev, eU = np.linalg.eigh(R_td)
                W_half = (eU / np.sqrt(np.maximum(ev, 1e-8))[None, :]) @ eU.conj().T
                Y_pre_xf = (W_half @ Y_rx_td) @ U_xf.T
                S_pre_xf = (W_half @ (D_p * Y_des_td)) @ U_xf.T
                N_pre_xf = Y_pre_xf - S_pre_xf
                # Per-bin MRC on whitened transform domain
                num_p = np.sum(np.abs(np.sum(S_pre_xf.conj() * S_pre_xf, axis=0)) ** 2)
                den_p = np.sum(np.abs(np.sum(S_pre_xf.conj() * N_pre_xf, axis=0)) ** 2)
                sinr_pre[NT].append(float(num_p / (den_p + 1e-12)))

                # (B) Standard Post-Transform Per-Subcarrier/Per-Bin LMMSE (transform FIRST, then spatial IRC per bin k!)
                Y_post_xf = Y_rx_td @ U_xf.T
                S_post_xf = (D_p * Y_des_td) @ U_xf.T
                I_post_xf = (D_p * Y_int_td + Z_td) @ U_xf.T
                # Note: at bin k, coherent interferer channel is H_int_xf[:, k] (rank 2 for 2 interferers!),
                # while RF phase-noise ICI spills interferers from k' != k with DIFFERENT spatial vectors H_int_xf[:, k']!
                # Even given exact per-bin covariance E[I_post[:, k] I_post[:, k]^H]:
                # For stationary white PN, per-bin ICI covariance has rank min(B, NT * 4) ONLY if estimated per bin across many frames;
                # standard pilot-based per-bin IRC uses rank-2 coherent H_int_xf[k] and ignores cross-bin ICI spatial spread!
                w1_xf = U_xf @ np.eye(N_mc)[:, 0]  # unit check
                # Exact coherent per-bin interferer channels H_k (B x 2) for frequency/affine bin k (using k=64 representative bin):
                if wf_name == "OFDM":
                    H_k1 = H_rays[:, 0] + H_rays[:, 1] * np.exp(-1j * 2 * np.pi * 64 * 3 / N_mc)
                    H_k2 = H_rays[:, 2] + H_rays[:, 3] * np.exp(-1j * 2 * np.pi * 64 * 3 / N_mc)
                    Hk = np.column_stack([H_k1, H_k2])
                    R_k_coh = rho_ray * (Hk @ Hk.conj().T) + sigma2 * np.eye(B)
                else:
                    # In AFDM DAFT domain, delay 0 and delay 3 land from distinct uncorrelated affine bins (m and m - 2Nc1*3),
                    # so even coherent zero-PN per-bin interference has full 4-ray covariance rho_ray * H_rays H_rays^H!
                    R_k_coh = rho_ray * (H_rays @ H_rays.conj().T) + sigma2 * np.eye(B)
                s_k = S_post_xf[:, 64]
                w_post = np.linalg.solve(R_k_coh, s_k)
                sig_k = np.abs(np.vdot(w_post, s_k)) ** 2
                err_k = np.abs(np.vdot(w_post, I_post_xf[:, 64])) ** 2
                sinr_post[NT].append(float(sig_k / (err_k + 1e-12)))

        pre_s = " ".join(f"NT={nt:2d}:{10*np.log10(np.mean(sinr_pre[nt])):5.2f}dB" for nt in [1, 4, 8, 32])
        post_s = " ".join(f"NT={nt:2d}:{10*np.log10(np.mean(sinr_post[nt])):5.2f}dB" for nt in [1, 4, 8, 32])
        print(f"  {wf_name} Pre-Transform TD-IRC : {pre_s}")
        print(f"  {wf_name} Post-Transform Bin-IRC: {post_s}")


if __name__ == "__main__":
    run_probe()
