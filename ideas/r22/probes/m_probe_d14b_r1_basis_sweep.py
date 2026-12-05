#!/usr/bin/env python3
"""
Round 22 Runner m — Probe d14b (<= 10s vectorized R1 sweep on d14):
Checks why R3_SlowBasis_EM_OAMP had H0 thr = 46.33 vs Genie 6.91 in d14:
Sweeps R_basis in {3, 5, 7} AND adds slow-time subspace projection (I - U_slow U_slow^H)
at weak target SNR (snr_t_db = -15.5 dB, integrated +17.6 dB).
Fully batched over (M, N, N) so runtime is < 10s on Mac.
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


def mmse_16qam(r: np.ndarray, tau2: np.ndarray, const: np.ndarray):
    # r: (M, Nd), tau2: (M, 1)
    d2 = np.abs(r[..., None] - const) ** 2
    lw = -d2 / np.maximum(tau2[..., None], 1e-8)
    lw -= np.max(lw, axis=-1, keepdims=True)
    w = np.exp(lw)
    w /= np.sum(w, axis=-1, keepdims=True)
    m = np.sum(w * const, axis=-1)
    v = np.sum(w * (np.abs(const - m[..., None]) ** 2), axis=-1)
    return m, v


def dp_slepian_basis(M: int, W_half: float, R: int) -> np.ndarray:
    """Exact DPSS (Slepian) prolate spheroidal basis on M samples for [-W_half, +W_half] cycles/CPI."""
    idx = np.arange(M, dtype=np.float64)
    diff = idx[:, None] - idx[None, :]
    bw = W_half / M  # cycles/sample
    # Kernel K[m, n] = sin(2*pi*bw*(m-n)) / (pi*(m-n)), diag = 2*bw
    with np.errstate(divide="ignore", invalid="ignore"):
        Kmat = np.where(diff == 0, 2.0 * bw, np.sin(2.0 * np.pi * bw * diff) / (np.pi * diff))
    vals, vecs = np.linalg.eigh(Kmat)
    return vecs[:, ::-1][:, :R].astype(np.complex128)


def main():
    t0 = time.time()
    N = 128
    M = 16
    K = 3
    A = make_daft(N, K / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    UH = A.conj().T
    const = qam16()

    guard_idx = np.arange(-4, 16) % N
    data_mask = np.ones(N, dtype=bool)
    data_mask[guard_idx] = False
    Nd = int(np.sum(data_mask))
    pilot_energy = float(N - Nd)
    x_p = np.zeros(N, dtype=np.complex128)
    x_p[0] = np.sqrt(pilot_energy)
    s_p = UH @ x_p
    B_d = UH[:, data_mask]  # (N, Nd)

    Lc = 10
    J_lags = np.stack([np.roll(np.eye(N), shift=ell, axis=0) for ell in range(Lc)], axis=0)  # (Lc, N, N)
    Phi_p = np.column_stack([J_lags[ell] @ s_p for ell in range(Lc)])

    cand_ells = np.arange(2, 10)
    cand_ks = np.arange(3, 14)
    m_idx = np.arange(M, dtype=np.float64)
    dop_grid = np.exp(1j * 2.0 * np.pi * np.outer(cand_ks, m_idx) / M)  # (11, M)

    bases = {R: dp_slepian_basis(M, 0.50, R) for R in [3, 5, 7]}

    cnr_lin = 10.0 ** (26.0 / 10.0)
    amp_t = 10.0 ** (-15.5 / 20.0)  # integrated +17.6 dB

    def batched_oamp_and_detect(Y, hc_est_m, U_proj=None):
        # hc_est_m: (Lc, M) -> build Hc_all: (M, N, N)
        Hc_all = np.einsum("lm,lnr->mnr", hc_est_m, J_lags)  # (M, N, N)
        Gc_all = Hc_all @ B_d  # (M, N, Nd)
        Yp = Y.T - np.einsum("mnr,r->mn", Hc_all, s_p)  # (M, N)
        Sig = Gc_all @ np.conj(np.transpose(Gc_all, (0, 2, 1))) + np.eye(N)[None, :, :]
        Sinv = np.linalg.inv(Sig)  # batched (M, N, N)!
        Wm = np.conj(np.transpose(Gc_all, (0, 2, 1))) @ Sinv  # (M, Nd, N)
        gd = np.real(np.einsum("mkn,mnk->mk", Wm, Gc_all))  # (M, Nd)
        ro = np.einsum("mkn,mn->mk", Wm, Yp) / np.maximum(gd, 1e-6)
        t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6), axis=1, keepdims=True)  # (M, 1)
        xh, vp = mmse_16qam(ro, t2, const)  # (M, Nd)
        vb = np.mean(vp, axis=1)  # (M,)
        R_res = Yp - np.einsum("mnk,mk->mn", Gc_all, xh)  # (M, N)
        if U_proj is not None:
            # Project R_res across slow-time orthogonal to U_proj: (I - U U^H) R_res
            R_res = R_res - U_proj @ (U_proj.conj().T @ R_res)
        Sig_res = vb[:, None, None] * (Gc_all @ np.conj(np.transpose(Gc_all, (0, 2, 1)))) + np.eye(N)[None, :, :]
        Sres_inv = np.linalg.inv(Sig_res)  # (M, N, N)
        Sh = s_p[None, :] + (xh @ B_d.T)  # (M, N)
        WR = np.einsum("mnr,mr->mn", Sres_inv, R_res)  # (M, N)

        smap = np.zeros((len(cand_ells), len(cand_ks)))
        for ti_idx, ell in enumerate(cand_ells):
            JSh = np.roll(Sh, shift=int(ell), axis=1)  # (M, N)
            gm = np.sum(JSh.conj() * WR, axis=1)  # (M,)
            if U_proj is not None:
                dop_eff = dop_grid - (dop_grid @ U_proj) @ U_proj.conj().T
                norm_fac = np.sum(np.abs(dop_eff) ** 2, axis=1) / M
            else:
                dop_eff = dop_grid
                norm_fac = 1.0
            den = float(np.real(np.einsum("mn,mnr,mr->", JSh.conj(), Sres_inv, JSh)))
            smap[ti_idx] = (np.abs(dop_eff.conj() @ gm) ** 2) / (max(den, 1e-12) * norm_fac)
        idx = int(np.argmax(smap))
        return smap.ravel()[idx], [idx // len(cand_ks), idx % len(cand_ks)]

    def run_em_slepian(Y, hc_p_blk, U_sl):
        R_b = U_sl.shape[1]
        hc_bs = (hc_p_blk @ U_sl.conj()) @ U_sl.T  # (Lc, M)
        v_bar = 1.0
        for it in range(6):
            Hc_all = np.einsum("lm,lnr->mnr", hc_bs, J_lags)  # (M, N, N)
            Gc_all = Hc_all @ B_d  # (M, N, Nd)
            sig_e = 1.0 + (2.0 * v_bar if it == 0 else 0.15 * v_bar)
            Sinv = np.linalg.inv(Gc_all @ np.conj(np.transpose(Gc_all, (0, 2, 1))) + sig_e * np.eye(N)[None, :, :])
            Wm = np.conj(np.transpose(Gc_all, (0, 2, 1))) @ Sinv
            gd = np.real(np.einsum("mkn,mnk->mk", Wm, Gc_all))
            Yp = Y.T - np.einsum("mnr,r->mn", Hc_all, s_p)
            ro = np.einsum("mkn,mn->mk", Wm, Yp) / np.maximum(gd, 1e-6)
            t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6), axis=1, keepdims=True)
            xh, vp = mmse_16qam(ro, t2, const)  # (M, Nd)
            v_bar = float(np.mean(vp))
            Sh = s_p[:, None] + B_d @ xh.T  # (N, M)
            Psi = np.stack([np.roll(Sh, shift=ell, axis=0) for ell in range(Lc)], axis=-1)  # (N, M, Lc)
            Z = (Psi[:, :, :, None] * U_sl[None, :, None, :]).reshape(N * M, Lc * R_b)
            Gram = Z.conj().T @ Z + (v_bar * Nd / N) * np.eye(Lc * R_b)
            theta = np.linalg.solve(Gram, Z.conj().T @ Y.ravel()).reshape(Lc, R_b)
            hc_bs = theta @ U_sl.T
        return hc_bs

    def eval_all(seed, n_tr, is_h1):
        rng = np.random.default_rng(seed)
        keys = ["DPSS_R3", "DPSS_R5", "DPSS_R5_Proj", "DPSS_R7_Proj", "Genie_Hc_m"]
        sc = {k: np.zeros(n_tr) for k in keys}
        lc = {k: np.zeros((n_tr, 2), dtype=int) for k in keys}
        tr = np.zeros((n_tr, 2), dtype=int)
        nmse = {R: [] for R in [3, 5, 7]}

        for i in range(n_tr):
            hc_m = np.zeros((Lc, M), dtype=np.complex128)
            for ell in range(Lc):
                sg = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / np.sqrt(6.0 * Lc) * np.sqrt(cnr_lin)
                sn = rng.uniform(-0.45, 0.45, size=3)
                hc_m[ell] = np.sum(sg[:, None] * np.exp(1j * 2.0 * np.pi * np.outer(sn, m_idx) / M), axis=0)
            xd = const[rng.integers(0, 16, size=(Nd, M))]
            S = s_p[:, None] + B_d @ xd
            W = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / np.sqrt(2.0)
            Hc_true_all = np.einsum("lm,lnr->mnr", hc_m, J_lags)
            Y = np.einsum("mnr,rm->nm", Hc_true_all, S) + W
            if is_h1:
                ti = int(rng.integers(0, len(cand_ells)))
                ki = int(rng.integers(0, len(cand_ks)))
                tr[i] = [ti, ki]
                ph = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi))
                Y += (amp_t * ph) * np.roll(S, shift=int(cand_ells[ti]), axis=0) * dop_grid[ki][None, :]

            hc_p_blk = np.linalg.lstsq(Phi_p, Y, rcond=None)[0]
            h3 = run_em_slepian(Y, hc_p_blk, bases[3])
            h5 = run_em_slepian(Y, hc_p_blk, bases[5])
            h7 = run_em_slepian(Y, hc_p_blk, bases[7])
            for R_v, h_v in [(3, h3), (5, h5), (7, h7)]:
                nmse[R_v].append(np.linalg.norm(h_v - hc_m) ** 2 / np.linalg.norm(hc_m) ** 2)

            sc["DPSS_R3"][i], lc["DPSS_R3"][i] = batched_oamp_and_detect(Y, h3, None)
            sc["DPSS_R5"][i], lc["DPSS_R5"][i] = batched_oamp_and_detect(Y, h5, None)
            sc["DPSS_R5_Proj"][i], lc["DPSS_R5_Proj"][i] = batched_oamp_and_detect(Y, h5, bases[5])
            sc["DPSS_R7_Proj"][i], lc["DPSS_R7_Proj"][i] = batched_oamp_and_detect(Y, h7, bases[7])
            sc["Genie_Hc_m"][i], lc["Genie_Hc_m"][i] = batched_oamp_and_detect(Y, hc_m, None)
        return sc, lc, tr, {R_v: 10 * np.log10(np.mean(nmse[R_v])) for R_v in [3, 5, 7]}

    cal = eval_all(501, 100, False)
    h1 = eval_all(502, 100, True)
    b_idx = int(np.ceil(101 * 0.95)) - 1
    print("=== d14b: R1 DPSS Basis Sweep + Slow-Time Projection @ Weak Target SNR (-15.5 dB/samp) ===")
    print("  Clutter NMSE:", h1[3])
    for k in ["DPSS_R3", "DPSS_R5", "DPSS_R5_Proj", "DPSS_R7_Proj", "Genie_Hc_m"]:
        thr = np.sort(cal[0][k])[b_idx]
        ok = (h1[0][k] > thr) & (h1[1][k][:, 0] == h1[2][:, 0]) & (h1[1][k][:, 1] == h1[2][:, 1])
        print(f"  {k:16s} | Hit-Pd@Pfa=5% = {100*np.mean(ok):5.1f}% (thr={thr:6.2f})")
    print(f"  [d14b elapsed: {time.time() - t0:.2f}s]")


if __name__ == "__main__":
    main()
