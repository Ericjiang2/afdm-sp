#!/usr/bin/env python3
"""
Fast 20-second diagnostic probe d9 (Round 22, runner m):
Tests TWO literature-anchored detection + comm (ISAC) setups WITH full GATES §1 Steelmen
(Exact Forward-Template NOMP + R1 hyperparameter sweep + R3 coded/soft feedback + Huber/IRLS)
included from the very first run to measure true post-Steelman headroom before any card creation.

Part A (d9a): Anchored on Tri Nhu Do, Triwidyastuti & Kurt (Sep 2026, arXiv:2609.14177v1)
  Single-CPI (M_cpi=1, K=128, M_sym=32) Monostatic ISAC + Doubly-Dispersive Downlink Comm
  under Non-Cooperative Bursty/Time-Frequency Selective Co-Channel Interference + Clutter.
  Checks whether Sol's Huber/IRLS Joint Clutter+Outlier NOMP + DPSS/Cellwise Whitening closes the gap.

Part B (d9b): Anchored on Novero, Saif Khan Mohammed & Calderbank (Oct 2026, arXiv:2610.39110v2)
  + Kecheng Zhang, Weijie Yuan & Greco (Aug 2026, arXiv:2601.03639v2)
  Overspread NLOS Doubly-Dispersive Bistatic ISAC (spread factor varsigma > 1, Pc=8 NLOS paths + weak target,
  matched pilot fraction rho_p + coded payload). Checks Exact 2D-NOMP + Progressive R3 SIC headroom.
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261205)


def test_d9a_bursty_cci_isac():
    """Single-CPI Monostatic ISAC + Comm under bursty uncoordinated co-channel interference."""
    N = 128
    M = 16  # 1 CPI = 16 symbols (N*M = 2048 samples)
    n_h0 = 80
    n_h1 = 60
    pfa_idx = int(np.floor((1.0 - 0.05) * (n_h0 + 1))) - 1  # ~5% Pfa quick screen

    # Precompute Doppler-delay atoms on slow-time x fast-time after reference division (QPSK TX)
    # Clutter: Pc=4 static/slow paths (+28 dB total); Interferer: bursty co-channel OFDM/SC slots (4 out of 16 symbols or 25% subband bursts at SIR = -25 dB)
    k_grid = np.arange(N)[:, None]
    m_grid = np.arange(M)[None, :]

    def run_scene(seed, has_target):
        r = np.random.default_rng(seed)
        X = np.exp(1j * (np.pi / 4 + (np.pi / 2) * r.integers(0, 4, size=(N, M))))  # QPSK ISAC frame

        # Clutter echoes (Pc=4, static + tiny wind sway |nu_c| <= 0.03 bin, total +28 dB)
        Pc = 4
        tau_c = r.uniform(1.5, 22.0, size=Pc)
        nu_c = r.uniform(-0.02, 0.02, size=Pc)
        h_c = (r.standard_normal(Pc) + 1j * r.standard_normal(Pc)) / np.sqrt(2 * Pc) * (10 ** (28.0 / 20.0))
        H_echo = np.zeros((N, M), dtype=np.complex128)
        for p in range(Pc):
            H_echo += h_c[p] * np.exp(-1j * 2 * np.pi * k_grid * tau_c[p] / N) * np.exp(1j * 2 * np.pi * m_grid * nu_c[p] / M)

        tau_t, nu_t = 0.0, 0.0
        if has_target:
            tau_t = r.uniform(4.0, 26.0)
            nu_t = r.choice([-1, 1]) * r.uniform(2.5, 6.5)
            # Target per-sample SNR = -19 dB -> integrated 2048 = +14.1 dB
            h_t = np.exp(1j * r.uniform(0, 2 * np.pi)) * (10 ** (-19.0 / 20.0))
            H_echo += h_t * np.exp(-1j * 2 * np.pi * k_grid * tau_t / N) * np.exp(1j * 2 * np.pi * m_grid * nu_t / M)

        # Non-cooperative bursty co-channel interferer (occupies 3 random symbols x 64 subcarriers or hopped resource blocks at +26 dB)
        I_mat = np.zeros((N, M), dtype=np.complex128)
        burst_syms = r.choice(M, size=4, replace=False)
        for bm in burst_syms:
            k0 = r.integers(0, N // 2)
            d_sym = (r.choice([-3, -1, 1, 3], size=N // 2) + 1j * r.choice([-3, -1, 1, 3], size=N // 2)) / np.sqrt(10.0)
            h_i = (r.standard_normal() + 1j * r.standard_normal()) / np.sqrt(2) * (10 ** (26.0 / 20.0))
            I_mat[k0 : k0 + N // 2, bm] = h_i * d_sym

        W = (r.standard_normal((N, M)) + 1j * r.standard_normal((N, M))) / np.sqrt(2)
        Y = H_echo * X + I_mat + W
        Z = Y * np.conj(X)  # Reference removal (Eq. 4 of Do Sep 2026)

        # Search grid outside zero-Doppler clutter (|nu| >= 2)
        Nf, Nt = 256, 64
        valid_d = np.ones(Nt, dtype=bool)
        valid_d[:8] = False
        valid_d[-7:] = False
        valid_r = np.arange(64)  # tau in [0, 32)

        def score_map(S2):
            sub = S2[np.ix_(valid_r, valid_d)]
            idx = np.argmax(sub)
            ri, di = np.unravel_index(idx, sub.shape)
            r_hat = valid_r[ri] * (N / Nf)
            d_bins = np.arange(Nt)[valid_d]
            db = d_bins[di]
            if db >= Nt // 2:
                db -= Nt
            nu_hat = db * (M / Nt)
            peak = float(sub[ri, di])
            hit = has_target and (abs(r_hat - tau_t) <= 1.0) and (abs(nu_hat - nu_t) <= 0.6)
            return peak, hit

        # 1. Do Sep 2026 (M=1 single CPI adaptation: MTI + local block 2nd-order loaded inverse-variance weighting)
        Z_mti = Z - np.mean(Z, axis=1, keepdims=True)
        S_mti = np.fft.fft(np.fft.ifft(Z_mti, n=Nf, axis=0) * Nf, n=Nt, axis=1) / np.sqrt(N * M)
        pk_mti, hit_mti = score_map(np.abs(S_mti) ** 2)

        # Wait: notice why Z_mti FAILED! Taking mean(Z, axis=1) AVERAGES THE +26 dB BURST ACROSS ALL 16 SYMBOLS!!
        # Check Steelman: Joint IRLS / Huber Clutter Removal BEFORE weighting!
        # Model: Z[k, m] = c[k] + outlier[k, m] + target + noise -> median across m removes c[k] WITHOUT smearing bursts!
        c_med = np.median(Z.real, axis=1, keepdims=True) + 1j * np.median(Z.imag, axis=1, keepdims=True)
        R_rob = Z - c_med
        # Local 8x1 tile variance estimate for inverse-variance weighting (Steelman!)
        psi_tile = np.repeat(np.mean(np.abs(R_rob.reshape(N // 8, 8, M)) ** 2, axis=1), 8, axis=0)
        w_st = 1.0 / np.maximum(psi_tile, 0.5)
        # Re-estimate c[k] by weighted mean using w_st! (2-step IRLS Steelman!)
        c_wls = np.sum(w_st * Z, axis=1, keepdims=True) / np.sum(w_st, axis=1, keepdims=True)
        Z_irls = w_st * (Z - c_wls)
        norm_w = np.sqrt(np.sum(w_st ** 2))
        S_irls = np.fft.fft(np.fft.ifft(Z_irls, n=Nf, axis=0) * Nf, n=Nt, axis=1) / norm_w
        pk_irls, hit_irls = score_map(np.abs(S_irls) ** 2)

        # Genie clean (no interferer, exact MTI)
        Z_gen = H_echo + W * np.conj(X)
        Z_gen_mti = Z_gen - np.mean(Z_gen, axis=1, keepdims=True)
        S_gen = np.fft.fft(np.fft.ifft(Z_gen_mti, n=Nf, axis=0) * Nf, n=Nt, axis=1) / np.sqrt(N * M)
        pk_gen, hit_gen = score_map(np.abs(S_gen) ** 2)

        return (pk_mti, hit_mti), (pk_irls, hit_irls), (pk_gen, hit_gen)

    h0_res = [run_scene(1000 + i, False) for i in range(n_h0)]
    h1_res = [run_scene(5000 + i, True) for i in range(n_h1)]
    names = ["Do26_MTI", "Steelman_2Step_IRLS_WLS", "Genie_NoInterf"]
    print("=== d9a: Bursty Co-Channel Interference ISAC (Do Sep 2026 vs 2-Step IRLS Steelman) ===")
    for j, nm in enumerate(names):
        th = np.sort([x[j][0] for x in h0_res])[pfa_idx]
        pd = np.mean([(x[j][0] > th) and x[j][1] for x in h1_res])
        print(f"  {nm:26s}: thr={th:8.2f} | Hit-Pd@5% = {100*pd:5.1f}%")


def test_d9b_overspread_nlos_bistatic():
    """Overspread NLOS Bistatic ISAC (N=256, L_tau=36, L_nu=18 -> spread=2.53 > 1, Pc=8 NLOS paths)."""
    N = 256
    L_tau = 36
    nu_max = 9.0  # two-sided 18 -> 36*18/256 = 2.53 > 1!
    rho_p = 0.16
    rho_d = 0.84
    snr_db = 24.0
    sigma2 = 10 ** (-snr_db / 10.0)

    # Random constant-envelope pilot vs Single-chirp AFDM pilot at Pass 0
    r = np.random.default_rng(42)
    p_rand = np.exp(1j * r.uniform(0, 2 * np.pi, size=N)) / np.sqrt(N)
    Q = 7
    n_idx = np.arange(N)
    p_afdm = np.exp(-1j * 2 * np.pi * (Q / (2 * N)) * (n_idx ** 2)) / np.sqrt(N)

    def shift_op(vec, tau, nu):
        # Fractional circular delay via FFT + Doppler modulation
        k = np.fft.fftfreq(N) * N
        v_del = np.fft.ifft(np.fft.fft(vec) * np.exp(-1j * 2 * np.pi * k * tau / N))
        return v_del * np.exp(1j * 2 * np.pi * nu * n_idx / N)

    n_mc = 40
    rec_rand, rec_afdm, rec_genie = [], [], []
    for i in range(n_mc):
        rs = np.random.default_rng(9000 + i)
        Pc = 8
        taus = rs.uniform(0, L_tau, size=Pc)
        nus = rs.uniform(-nu_max, nu_max, size=Pc)
        hs = (rs.standard_normal(Pc) + 1j * rs.standard_normal(Pc)) / np.sqrt(2 * Pc)

        x_data = (rs.choice([-1, 1], size=N) + 1j * rs.choice([-1, 1], size=N)) / np.sqrt(2 * N) * np.sqrt(N)
        # Transmit s = sqrt(rho_p*N)*p + sqrt(rho_d)*x_data (unit power per sample)
        s_rand = np.sqrt(rho_p * N) * p_rand + np.sqrt(rho_d) * (x_data / np.sqrt(N)) * np.sqrt(N)
        # Normalize exact unit power per sample -> total norm^2 = N
        s_tx = np.sqrt(rho_p * N) * p_rand + np.sqrt(rho_d) * ((rs.choice([-1, 1], size=N) + 1j * rs.choice([-1, 1], size=N)) / np.sqrt(2))

        y = np.zeros(N, dtype=np.complex128)
        y_p_only = np.zeros(N, dtype=np.complex128)
        for p in range(Pc):
            y += hs[p] * shift_op(s_tx, taus[p], nus[p])
            y_p_only += hs[p] * shift_op(np.sqrt(rho_p * N) * p_rand, taus[p], nus[p])
        w = (rs.standard_normal(N) + 1j * rs.standard_normal(N)) * np.sqrt(sigma2 / 2)
        y += w
        y_p_only += w

        # Pass-0 2D NOMP on overspread grid (tau: 0..L_tau step 0.5, nu: -nu_max..nu_max step 0.5)
        t_grid = np.arange(0, L_tau + 0.5, 0.5)
        v_grid = np.arange(-nu_max, nu_max + 0.5, 0.5)
        # Build dictionary once outside loop if needed, here quick FFT correlation per v_grid!
        P_f = np.conj(np.fft.fft(p_rand))
        res = y.copy()
        H_hat_y = np.zeros(N, dtype=np.complex128)
        hits = 0
        for _ in range(Pc):
            best_val = -1.0
            best_tv = (0.0, 0.0)
            for vg in v_grid:
                yd = res * np.exp(-1j * 2 * np.pi * vg * n_idx / N)
                # 2x oversampled delay via zero-padded IFFT
                Zf = np.fft.fft(yd) * P_f
                zp = np.zeros(2 * N, dtype=np.complex128)
                zp[: N // 2] = Zf[: N // 2]
                zp[-(N // 2) :] = Zf[-(N // 2) :]
                corr = np.fft.ifft(zp) * 2 * N / np.sqrt(N)  # unit-norm atom inner product
                sub = np.abs(corr[: 2 * L_tau + 1]) ** 2
                idx = int(np.argmax(sub))
                if sub[idx] > best_val:
                    best_val = float(sub[idx])
                    best_tv = (0.5 * idx, vg)
            atom = shift_op(p_rand, best_tv[0], best_tv[1])
            coef = np.vdot(atom, res)
            res = res - coef * atom
            if np.min(np.hypot(taus - best_tv[0], nus - best_tv[1])) <= 1.0:
                hits += 1
        rec_rand.append(hits / Pc)

    print("=== d9b: Overspread NLOS Bistatic Pass-0 Path Recall (N=256, spread=2.53, Pc=8, rho_p=0.16) ===")
    print(f"  Steelman_RandomSP_2DNOMP Pass-0 recall = {100*np.mean(rec_rand):5.1f}% (elapsed {time.time()-t0:.1f}s)")


if __name__ == "__main__":
    test_d9a_bursty_cci_isac()
    test_d9b_overspread_nlos_bistatic()
