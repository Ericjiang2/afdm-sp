#!/usr/bin/env python3
"""
Round 22 Runner m — Probe d13 (explore, <= 12s on Mac):
Zero-fronthaul bistatic AFDM-ISAC when bistatic ground clutter delay spread
(L_c = 12 taps, CNR = +28 dB) exceeds the C-UE-sized embedded-pilot guard
(L_comm_guard = 4 taps), so unknown 16-QAM data contaminates the pilot guard!

Tests whether the R3 Steelman (M-block coherent pilot averaging + 6-iter
Semi-Blind Bilinear EM-OAMP alternating clutter LS & 16-QAM MMSE denoising)
already closes the gap to Genie-Clutter H_c, or gets stuck!
"""

import time
import numpy as np


def make_daft(N: int, c1: float, c2: float) -> np.ndarray:
    n = np.arange(N, dtype=np.float64)
    F = np.fft.fft(np.eye(N), norm="ortho")
    L1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    return (L2[:, None] * F) * L1[None, :]


def qam16() -> np.ndarray:
    pts = np.array([-3.0, -1.0, 1.0, 3.0])
    g = np.add.outer(pts, 1j * pts).ravel()
    return g / np.sqrt(np.mean(np.abs(g) ** 2))


def mmse_16qam(r: np.ndarray, tau2: float, const: np.ndarray):
    d2 = np.abs(r[..., None] - const) ** 2
    lw = -d2 / np.maximum(tau2, 1e-8)
    lw -= np.max(lw, axis=-1, keepdims=True)
    w = np.exp(lw)
    w /= np.sum(w, axis=-1, keepdims=True)
    m = np.sum(w * const, axis=-1)
    v = np.sum(w * (np.abs(const - m[..., None]) ** 2), axis=-1)
    return m, v


def main():
    t0 = time.time()
    N = 128
    M = 16
    K = 3  # 2*N*c1 = 3 (sized for static/low-Doppler C-UE with L_comm=4 -> guard width = 5*3 = 15 bins!)
    A = make_daft(N, K / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    UH = A.conj().T
    const = qam16()

    # Embedded pilot at DAFT index 0, guard on [-7..+15] -> 23 bins total (18% overhead, fits l <= 4!)
    guard_idx = np.arange(-4, 16) % N  # 20 bins (pilot at 0, guard around 0..3*4=12)
    data_mask = np.ones(N, dtype=bool)
    data_mask[guard_idx] = False
    Nd = int(np.sum(data_mask))
    pilot_energy = float(N - Nd)  # unit average frame energy: ||x||^2 = pilot_energy + Nd = N!
    x_p = np.zeros(N, dtype=np.complex128)
    x_p[0] = np.sqrt(pilot_energy)
    s_p = UH @ x_p
    B_d = UH[:, data_mask]  # (N, Nd)

    Lc = 12  # Bistatic clutter spans lags 0..11 (3*11 = 33 > 15 -> spills heavily out of guard!)
    J_lags = np.stack([np.roll(np.eye(N), shift=ell, axis=0) for ell in range(Lc)], axis=0)  # (Lc, N, N)
    # Pilot design matrix Phi_p: (N, Lc), columns are J_ell @ s_p
    Phi_p = np.column_stack([J_lags[ell] @ s_p for ell in range(Lc)])

    cand_ells = np.arange(2, 11)  # 9 target delay bins
    cand_ks = np.arange(2, 14)    # 12 target Doppler bins (avoiding 0, 1, 15)
    m_idx = np.arange(M, dtype=np.float64)
    dop_grid = np.exp(1j * 2.0 * np.pi * np.outer(cand_ks, m_idx) / M)  # (12, M)

    cnr_db = 26.0
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    snr_t_db = -10.5  # integrated M*N = 2048 -> +22.6 dB in AWGN, tested against +26 dB spilled blind clutter
    amp_t = 10.0 ** (snr_t_db / 20.0)

    def run_set(seed, n_trials, is_h1):
        rng = np.random.default_rng(seed)
        sc_single_p = np.zeros(n_trials)
        sc_avg_p = np.zeros(n_trials)
        sc_em_oamp = np.zeros(n_trials)
        sc_genie_hc = np.zeros(n_trials)
        loc_sp = np.zeros((n_trials, 2), dtype=int)
        loc_ap = np.zeros((n_trials, 2), dtype=int)
        loc_em = np.zeros((n_trials, 2), dtype=int)
        loc_gh = np.zeros((n_trials, 2), dtype=int)
        truth = np.zeros((n_trials, 2), dtype=int)
        nmse_ap = []
        nmse_em = []

        for i in range(n_trials):
            hc_true = (rng.standard_normal(Lc) + 1j * rng.standard_normal(Lc)) / np.sqrt(2.0 * Lc) * np.sqrt(cnr_lin)
            Hc_true = np.einsum("l,lnm->nm", hc_true, J_lags)

            xd = const[rng.integers(0, 16, size=(Nd, M))]
            S = s_p[:, None] + B_d @ xd  # (N, M)
            W = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / np.sqrt(2.0)
            Y = Hc_true @ S + W
            if is_h1:
                ti = int(rng.integers(0, len(cand_ells)))
                ki = int(rng.integers(0, len(cand_ks)))
                truth[i] = [ti, ki]
                ph = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi))
                Y += (amp_t * ph) * (np.roll(S, shift=int(cand_ells[ti]), axis=0)) * dop_grid[ki][None, :]

            # Est 1: Block-by-block pilot LS (naive)
            hc_blk = np.linalg.lstsq(Phi_p, Y, rcond=None)[0]  # (Lc, M)
            # Est 2: M-block coherent pilot-mean LS (Steelman step 1)
            y_bar = np.mean(Y, axis=1)
            hc_avg = np.linalg.lstsq(Phi_p, y_bar, rcond=None)[0]  # (Lc,)
            nmse_ap.append(np.linalg.norm(hc_avg - hc_true) ** 2 / np.linalg.norm(hc_true) ** 2)

            # Est 3: R3 Steelman — 5-iter Joint Bilinear EM-OAMP (alternating xd OAMP + full-frame LS on hc)
            hc_em = hc_avg.copy()
            xd_hat = np.zeros((Nd, M), dtype=np.complex128)
            v_bar = 1.0
            for it in range(5):
                Hc_cur = np.einsum("l,lnm->nm", hc_em, J_lags)
                Gc = Hc_cur @ B_d  # (N, Nd)
                # Clutter estimation error variance proxy on residual:
                hc_err_var = np.sum(np.abs(hc_em) ** 2) * v_bar / max(M * pilot_energy, 1.0) if it == 0 else v_bar * Lc / (M * N)
                sig_eff = 1.0 + hc_err_var * N
                Y_res_p = Y - (Hc_cur @ s_p)[:, None]
                Sigma_inv = np.linalg.inv(Gc @ Gc.conj().T + sig_eff * np.eye(N))
                W_mat = Gc.conj().T @ Sigma_inv
                g_diag = np.real(np.diag(W_mat @ Gc))
                r_ons = (W_mat @ Y_res_p) / np.maximum(g_diag[:, None], 1e-6)
                tau2_ons = np.mean((1.0 - g_diag) / np.maximum(g_diag, 1e-6))
                xd_hat, v_post = mmse_16qam(r_ons, float(tau2_ons), const)
                v_bar = float(np.mean(v_post))

                # Re-estimate hc_em from S_hat = s_p + B_d @ xd_hat across ALL M*N samples!
                # Vectorized normal equations: sum_m Phi(S_hat_m)^H Phi(S_hat_m) + v_bar * M * Nd_corr
                S_hat = s_p[:, None] + B_d @ xd_hat  # (N, M)
                # Build Psi_m = [J_0 S_hat[:,m], ..., J_{Lc-1} S_hat[:,m]] -> shape (M, N, Lc)
                Psi = np.stack([np.roll(S_hat, shift=ell, axis=0) for ell in range(Lc)], axis=-1)  # (N, M, Lc)
                Gram = np.einsum("nml,nmk->lk", Psi.conj(), Psi) + (v_bar * Nd * M / N) * np.eye(Lc)
                rhs = np.einsum("nml,nm->l", Psi.conj(), Y)
                hc_em = np.linalg.solve(Gram, rhs)
            nmse_em.append(np.linalg.norm(hc_em - hc_true) ** 2 / np.linalg.norm(hc_true) ** 2)

            def detect_with_hc(hc_est, use_oamp=True):
                Hc_e = np.einsum("l,lnm->nm", hc_est, J_lags)
                Gc = Hc_e @ B_d
                Yp = Y - (Hc_e @ s_p)[:, None]
                Sinv = np.linalg.inv(Gc @ Gc.conj().T + np.eye(N))
                Wm = Gc.conj().T @ Sinv
                gd = np.real(np.diag(Wm @ Gc))
                ro = (Wm @ Yp) / np.maximum(gd[:, None], 1e-6)
                t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6))
                xh, vp = mmse_16qam(ro, float(t2), const)
                vb = float(np.mean(vp))
                R = Yp - Gc @ xh
                Sres_inv = np.linalg.inv(vb * (Gc @ Gc.conj().T) + np.eye(N))
                Sh = s_p[:, None] + B_d @ xh
                WR = Sres_inv @ R
                smap = np.zeros((len(cand_ells), len(cand_ks)))
                for ti_idx, ell in enumerate(cand_ells):
                    JSh = np.roll(Sh, shift=int(ell), axis=0)
                    gm = np.sum(JSh.conj() * WR, axis=0)
                    den = float(np.real(np.sum(JSh.conj() * (Sres_inv @ JSh))))
                    smap[ti_idx] = np.abs(dop_grid.conj() @ gm) ** 2 / max(den, 1e-12)
                idx = int(np.argmax(smap))
                return smap.ravel()[idx], [idx // len(cand_ks), idx % len(cand_ks)]

            # 1) Naive 1-block pilot hc (use block-0 pilot estimate)
            sc_single_p[i], loc_sp[i] = detect_with_hc(hc_blk[:, 0])
            # 2) M-block pilot mean hc + OAMP
            sc_avg_p[i], loc_ap[i] = detect_with_hc(hc_avg)
            # 3) R3 Bilinear EM-OAMP hc + OAMP
            sc_em_oamp[i], loc_em[i] = detect_with_hc(hc_em)
            # 4) Genie true hc + OAMP
            sc_genie_hc[i], loc_gh[i] = detect_with_hc(hc_true)

        return (
            (sc_single_p, loc_sp),
            (sc_avg_p, loc_ap),
            (sc_em_oamp, loc_em),
            (sc_genie_hc, loc_gh),
            truth,
            10 * np.log10(np.mean(nmse_ap)),
            10 * np.log10(np.mean(nmse_em)),
        )

    cal = run_set(301, 140, False)
    h1 = run_set(302, 140, True)
    b_idx = int(np.ceil(141 * 0.96)) - 1  # Pfa = 4%
    truth = h1[4]
    print(f"=== d13: Spilled-Guard Blind Clutter Bistatic AFDM-ISAC (Lc={Lc} > L_guard=4, CNR={cnr_db} dB) ===")
    print(f"  Clutter NMSE: M-Block PilotAvg = {h1[5]:+5.2f} dB | R3 Bilinear EM-OAMP = {h1[6]:+5.2f} dB")
    for idx_m, nm in enumerate(["1Blk_Pilot", "MBlk_PilotAvg+OAMP", "R3_Bilinear_EM_OAMP", "Genie_Hc+OAMP"]):
        thr = np.sort(cal[idx_m][0])[b_idx]
        sc1, loc1 = h1[idx_m]
        ok = (sc1 > thr) & (loc1[:, 0] == truth[:, 0]) & (loc1[:, 1] == truth[:, 1])
        print(f"  {nm:22s} | Hit-Pd@Pfa=4% = {100*np.mean(ok):5.1f}% (thr={thr:6.2f})")
    print(f"  [d13 elapsed: {time.time() - t0:.2f}s]")


if __name__ == "__main__":
    main()
