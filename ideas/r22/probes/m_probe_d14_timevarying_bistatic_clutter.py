#!/usr/bin/env python3
"""
Round 22 Runner m — Probe d14 (explore, <= 12s on Mac):
Zero-fronthaul bistatic AFDM-ISAC under TIME-VARYING foliage/vehicle clutter
(h_c[m, l] has AR(1) / continuous wind-sway Doppler spread across M=16 blocks,
CNR = +26 dB, AND clutter delay L_c = 10 > C-UE embedded-pilot guard L_guard = 4!).

Tests whether static-clutter EM-OAMP (from d13) and 1-block pilot fail, AND
whether the textbook R3 Rank-R Slow-Time Basis (DCT/Slepian R=3) Bilinear EM-OAMP
Steelman closes the gap to Genie H_c[m]!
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


def low_freq_basis(M: int, R: int) -> np.ndarray:
    """Orthonormal slow-time low-pass Fourier/DCT basis of rank R over M blocks."""
    m = np.arange(M, dtype=np.float64)
    cols = [np.ones(M)]
    for k in range(1, R):
        f = ((k + 1) // 2) * 0.5 / M  # half-bin spacing around 0 Doppler
        if k % 2 == 1:
            cols.append(np.cos(2.0 * np.pi * f * (m - (M - 1) / 2.0)))
        else:
            cols.append(np.sin(2.0 * np.pi * f * (m - (M - 1) / 2.0)))
    B = np.column_stack(cols)
    Q, _ = np.linalg.qr(B)
    return Q.astype(np.complex128)  # (M, R)


def main():
    t0 = time.time()
    N = 128
    M = 16
    K = 3
    A = make_daft(N, K / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    UH = A.conj().T
    const = qam16()

    guard_idx = np.arange(-4, 16) % N  # 20 bins (15.6% overhead, fits l <= 4)
    data_mask = np.ones(N, dtype=bool)
    data_mask[guard_idx] = False
    Nd = int(np.sum(data_mask))
    pilot_energy = float(N - Nd)
    x_p = np.zeros(N, dtype=np.complex128)
    x_p[0] = np.sqrt(pilot_energy)
    s_p = UH @ x_p
    B_d = UH[:, data_mask]  # (N, Nd)

    Lc = 10  # Clutter spans lags 0..9 (> guard 4)
    J_lags = np.stack([np.roll(np.eye(N), shift=ell, axis=0) for ell in range(Lc)], axis=0)
    Phi_p = np.column_stack([J_lags[ell] @ s_p for ell in range(Lc)])  # (N, Lc)

    cand_ells = np.arange(2, 10)  # 8 target delay bins
    cand_ks = np.arange(3, 14)    # 11 target Doppler bins (outside clutter sway [-1, +1])
    m_idx = np.arange(M, dtype=np.float64)
    dop_grid = np.exp(1j * 2.0 * np.pi * np.outer(cand_ks, m_idx) / M)  # (11, M)

    R_basis = 4
    U_slow = low_freq_basis(M, R_basis)  # (M, 4)

    cnr_db = 26.0
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    snr_t_db = -10.0  # integrated M*N = 2048 -> +23.1 dB
    amp_t = 10.0 ** (snr_t_db / 20.0)

    def run_set(seed, n_trials, is_h1):
        rng = np.random.default_rng(seed)
        sc_static_em = np.zeros(n_trials)
        sc_1blk_em = np.zeros(n_trials)
        sc_basis_em = np.zeros(n_trials)
        sc_genie = np.zeros(n_trials)
        loc_st = np.zeros((n_trials, 2), dtype=int)
        loc_1b = np.zeros((n_trials, 2), dtype=int)
        loc_bs = np.zeros((n_trials, 2), dtype=int)
        loc_gn = np.zeros((n_trials, 2), dtype=int)
        truth = np.zeros((n_trials, 2), dtype=int)
        nmse_st, nmse_bs = [], []

        for i in range(n_trials):
            # Each clutter tap l has 3 sub-scatterers with random sway Doppler in [-0.45, +0.45] cycles/CPI!
            hc_m = np.zeros((Lc, M), dtype=np.complex128)
            for ell in range(Lc):
                sub_g = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / np.sqrt(6.0 * Lc) * np.sqrt(cnr_lin)
                sub_nu = rng.uniform(-0.45, 0.45, size=3)
                hc_m[ell] = np.sum(sub_g[:, None] * np.exp(1j * 2.0 * np.pi * np.outer(sub_nu, m_idx) / M), axis=0)

            xd = const[rng.integers(0, 16, size=(Nd, M))]
            S = s_p[:, None] + B_d @ xd  # (N, M)
            W = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / np.sqrt(2.0)
            Y = np.zeros((N, M), dtype=np.complex128)
            for m in range(M):
                Hc_m_mat = np.einsum("l,lnm->nm", hc_m[:, m], J_lags)
                Y[:, m] = Hc_m_mat @ S[:, m] + W[:, m]

            if is_h1:
                ti = int(rng.integers(0, len(cand_ells)))
                ki = int(rng.integers(0, len(cand_ks)))
                truth[i] = [ti, ki]
                ph = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi))
                Y += (amp_t * ph) * np.roll(S, shift=int(cand_ells[ti]), axis=0) * dop_grid[ki][None, :]

            # Initial pilot LS per block: (Lc, M)
            hc_p_blk = np.linalg.lstsq(Phi_p, Y, rcond=None)[0]  # (Lc, M)

            # Method 1: Static-Clutter EM-OAMP (assumes hc constant across m)
            hc_st = np.mean(hc_p_blk, axis=1)
            v_bar = 1.0
            for it in range(4):
                Hc_c = np.einsum("l,lnm->nm", hc_st, J_lags)
                Gc = Hc_c @ B_d
                Sinv = np.linalg.inv(Gc @ Gc.conj().T + (1.0 + v_bar * 2.0) * np.eye(N))
                Wm = Gc.conj().T @ Sinv
                gd = np.real(np.diag(Wm @ Gc))
                Yp = Y - (Hc_c @ s_p)[:, None]
                ro = (Wm @ Yp) / np.maximum(gd[:, None], 1e-6)
                t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6))
                xh, vp = mmse_16qam(ro, float(t2), const)
                v_bar = float(np.mean(vp))
                Sh = s_p[:, None] + B_d @ xh
                Psi = np.stack([np.roll(Sh, shift=ell, axis=0) for ell in range(Lc)], axis=-1)
                Gram = np.einsum("nml,nmk->lk", Psi.conj(), Psi) + (v_bar * Nd * M / N) * np.eye(Lc)
                rhs = np.einsum("nml,nm->l", Psi.conj(), Y)
                hc_st = np.linalg.solve(Gram, rhs)
            hc_st_m = np.repeat(hc_st[:, None], M, axis=1)
            nmse_st.append(np.linalg.norm(hc_st_m - hc_m) ** 2 / np.linalg.norm(hc_m) ** 2)

            # Method 3: R3 Steelman — Rank-R Slow-Time Basis Bilinear EM-OAMP (estimates Lc*R = 40 coeffs out of M*N = 2048 samples!)
            # Initialize by projecting hc_p_blk onto U_slow: C_init = hc_p_blk @ U_slow.conj() -> hc_bs = C_init @ U_slow.T
            hc_bs = (hc_p_blk @ U_slow.conj()) @ U_slow.T  # (Lc, M)
            v_bar = 1.0
            for it in range(5):
                xh_all = np.zeros((Nd, M), dtype=np.complex128)
                vp_list = []
                # Circulant FFT OAMP per block m for extreme speed!
                for m in range(M):
                    hc_pad = np.zeros(N, dtype=np.complex128)
                    hc_pad[:Lc] = hc_bs[:, m]
                    hf = np.fft.fft(hc_pad)  # eigenvalues of Hc_m
                    # Wait: Hc_m @ B_d has B_d = UH[:, data_mask]; use exact Hc_m Hc_m^H diagonal in DFT!
                    # Notice (Gc Gc^H + sig I)^{-1}: since B_d B_d^H = UH diag(data_mask) U != I,
                    # compute exact 128x128 solve via WoodBury on the 20 guard columns!
                    # Gc Gc^H + sig I = Hc_m (I - UH_g UH_g^H) Hc_m^H + sig I! Even faster: N=128 cholesky takes 0.05 ms!
                    Hc_m_mat = np.einsum("l,lnm->nm", hc_bs[:, m], J_lags)
                    Gc = Hc_m_mat @ B_d
                    sig_e = 1.0 + (2.0 * v_bar if it == 0 else 0.2 * v_bar)
                    Sinv = np.linalg.inv(Gc @ Gc.conj().T + sig_e * np.eye(N))
                    Wm = Gc.conj().T @ Sinv
                    gd = np.real(np.diag(Wm @ Gc))
                    yp = Y[:, m] - Hc_m_mat @ s_p
                    ro = (Wm @ yp) / np.maximum(gd, 1e-6)
                    t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6))
                    xh_m, vp_m = mmse_16qam(ro, float(t2), const)
                    xh_all[:, m] = xh_m
                    vp_list.append(np.mean(vp_m))
                v_bar = float(np.mean(vp_list))
                Sh = s_p[:, None] + B_d @ xh_all  # (N, M)
                Psi = np.stack([np.roll(Sh, shift=ell, axis=0) for ell in range(Lc)], axis=-1)  # (N, M, Lc)
                # Parameterize hc_bs[l, m] = sum_{r=0}^{R-1} Theta[l, r] * U_slow[m, r] -> 40 unknowns!
                # Design tensor Z[n, m, l, r] = Psi[n, m, l] * U_slow[m, r] -> reshape (N*M, Lc*R)
                Z = (Psi[:, :, :, None] * U_slow[None, :, None, :]).reshape(N * M, Lc * R_basis)
                Gram = Z.conj().T @ Z + (v_bar * Nd / N) * np.eye(Lc * R_basis)
                rhs = Z.conj().T @ Y.ravel()
                theta = np.linalg.solve(Gram, rhs).reshape(Lc, R_basis)
                hc_bs = theta @ U_slow.T  # (Lc, M)
            nmse_bs.append(np.linalg.norm(hc_bs - hc_m) ** 2 / np.linalg.norm(hc_m) ** 2)

            def detect_tv(hc_est_m):
                R_mat = np.zeros((N, M), dtype=np.complex128)
                Sh_mat = np.zeros((N, M), dtype=np.complex128)
                W_R = np.zeros((N, M), dtype=np.complex128)
                Sinv_list = []
                for m in range(M):
                    Hc_e = np.einsum("l,lnm->nm", hc_est_m[:, m], J_lags)
                    Gc = Hc_e @ B_d
                    yp = Y[:, m] - Hc_e @ s_p
                    Sinv = np.linalg.inv(Gc @ Gc.conj().T + np.eye(N))
                    Wm = Gc.conj().T @ Sinv
                    gd = np.real(np.diag(Wm @ Gc))
                    ro = (Wm @ yp) / np.maximum(gd, 1e-6)
                    t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6))
                    xh, vp = mmse_16qam(ro, float(t2), const)
                    vb = float(np.mean(vp))
                    rm = yp - Gc @ xh
                    Sres_inv = np.linalg.inv(vb * (Gc @ Gc.conj().T) + np.eye(N))
                    R_mat[:, m] = rm
                    Sh_mat[:, m] = s_p + B_d @ xh
                    W_R[:, m] = Sres_inv @ rm
                    Sinv_list.append(Sres_inv)
                # Project residual across slow-time orthogonal to U_slow? Target ks in 3..13 is already nearly orthogonal!
                smap = np.zeros((len(cand_ells), len(cand_ks)))
                for ti_idx, ell in enumerate(cand_ells):
                    JSh = np.roll(Sh_mat, shift=int(ell), axis=0)
                    gm = np.sum(JSh.conj() * W_R, axis=0)
                    den = 0.0
                    for m in range(M):
                        den += float(np.real(JSh[:, m].conj() @ (Sinv_list[m] @ JSh[:, m])))
                    smap[ti_idx] = np.abs(dop_grid.conj() @ gm) ** 2 / max(den, 1e-12)
                idx = int(np.argmax(smap))
                return smap.ravel()[idx], [idx // len(cand_ks), idx % len(cand_ks)]

            sc_static_em[i], loc_st[i] = detect_tv(hc_st_m)
            sc_1blk_em[i], loc_1b[i] = detect_tv(hc_p_blk)
            sc_basis_em[i], loc_bs[i] = detect_tv(hc_bs)
            sc_genie[i], loc_gn[i] = detect_tv(hc_m)

        return (
            (sc_static_em, loc_st),
            (sc_1blk_em, loc_1b),
            (sc_basis_em, loc_bs),
            (sc_genie, loc_gn),
            truth,
            10 * np.log10(np.mean(nmse_st)),
            10 * np.log10(np.mean(nmse_bs)),
        )

    cal = run_set(401, 80, False)
    h1 = run_set(402, 80, True)
    b_idx = int(np.ceil(81 * 0.95)) - 1  # Pfa = 5%
    truth = h1[4]
    print(f"=== d14: Time-Varying Foliage Clutter Spilled-Guard Bistatic AFDM-ISAC (Lc={Lc} > 4, sway=[-0.45,+0.45], CNR={cnr_db} dB) ===")
    print(f"  Clutter NMSE: Static EM-OAMP = {h1[5]:+5.2f} dB | R3 SlowTime-Basis(R={R_basis}) EM-OAMP = {h1[6]:+5.2f} dB")
    for idx_m, nm in enumerate(["Static_EM_OAMP", "1Blk_Pilot+OAMP", "R3_SlowBasis_EM_OAMP", "Genie_Hc_m+OAMP"]):
        thr = np.sort(cal[idx_m][0])[b_idx]
        sc1, loc1 = h1[idx_m]
        ok = (sc1 > thr) & (loc1[:, 0] == truth[:, 0]) & (loc1[:, 1] == truth[:, 1])
        print(f"  {nm:22s} | Hit-Pd@Pfa=5% = {100*np.mean(ok):5.1f}% (thr={thr:6.2f})")
    print(f"  [d14 elapsed: {time.time() - t0:.2f}s]")


if __name__ == "__main__":
    main()
