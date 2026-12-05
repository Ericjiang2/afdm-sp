#!/usr/bin/env python3
"""
Round 22 Runner m — Probe d15 (explore, <= 12s vectorized on Mac):
Head-to-head matched-throughput (2.0 net bits/sample), matched-energy (E = N*M)
duel between:
  Arm A: Embedded-Pilot AFDM (EP-AFDM, Bemani TWC 2023): 50% pilot+guard? No,
         realistic 33.3% pilot+guard overhead + 8-PSK / 16-QAM (3.0 bits/sym * 2/3 = 2.0 net bits/samp;
         here test exact matched uncoded/BICM constellation: EP uses 50% guard + 16-QAM (4*0.5 = 2.0 bits/samp)
         AND 25% guard + 8-QAM/QPSK-equiv, vs SP uses 100% QPSK (2.0 bits/samp) + superimposed pilot rho_p!).
Wait: exact clean matched net rate = 2.0 bits/sample:
  - EP_50Guard_16QAM: 50% subcarriers = pilot+guard (rho_p swept by R1 in {0.10, 0.20, 0.30}),
    remaining 50% subcarriers = 16-QAM (4 bits/sym * 0.5 = 2.0 bits/sample!).
  - SP_FullBand_QPSK: 100% subcarriers = QPSK (2 bits/sym * 1.0 = 2.0 bits/sample!)
    superimposed with full-band pilot at power fraction rho_p swept by R1 in {0.10, 0.20, 0.30}!
Both arms get FULL R3 (5-iteration Joint Bilinear EM-OAMP blind CE + symbol denoising)
at BOTH C-UE (doubly-selective comm BER) AND zero-fronthaul S-Rx (bistatic Hit-Pd @ Pfa=4%)!
"""

import time
import numpy as np


def make_daft(N: int, c1: float, c2: float) -> np.ndarray:
    n = np.arange(N, dtype=np.float64)
    F = np.fft.fft(np.eye(N), norm="ortho")
    L1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    return (L2[:, None] * F) * L1[None, :]


def const_qpsk() -> np.ndarray:
    pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128)
    return pts / np.sqrt(2.0)


def const_16qam() -> np.ndarray:
    p = np.array([-3.0, -1.0, 1.0, 3.0])
    g = np.add.outer(p, 1j * p).ravel()
    return g / np.sqrt(np.mean(np.abs(g) ** 2))


def gray_bits_qpsk() -> np.ndarray:
    return np.array([[0, 0], [0, 1], [1, 0], [1, 1]], dtype=int)


def gray_bits_16qam() -> np.ndarray:
    # 2D Gray on {-3,-1,1,3}: 00, 01, 11, 10
    g1 = [[0, 0], [0, 1], [1, 1], [1, 0]]
    out = []
    for r in range(4):
        for c in range(4):
            out.append(g1[r] + g1[c])
    return np.array(out, dtype=int)


def mmse_const(r: np.ndarray, tau2: np.ndarray, const: np.ndarray):
    d2 = np.abs(r[..., None] - const) ** 2
    lw = -d2 / np.maximum(tau2[..., None], 1e-8)
    lw -= np.max(lw, axis=-1, keepdims=True)
    w = np.exp(lw)
    w /= np.sum(w, axis=-1, keepdims=True)
    m = np.sum(w * const, axis=-1)
    v = np.sum(w * (np.abs(const - m[..., None]) ** 2), axis=-1)
    return m, v


def main():
    t0 = time.time()
    N = 64
    M = 12
    K = 5
    A = make_daft(N, K / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    UH = A.conj().T
    c4 = const_qpsk()
    c16 = const_16qam()
    b4 = gray_bits_qpsk()
    b16 = gray_bits_16qam()

    # Exact 128 payload bits per block (2.0 bits/sample) for BOTH schemes!
    # Scheme EP: 32 guard+pilot bins (pilot at 0), 32 data bins carrying 16-QAM (32 * 4 = 128 bits/block!)
    ep_guard = np.arange(-12, 20) % N  # 32 bins
    ep_dmask = np.ones(N, dtype=bool)
    ep_dmask[ep_guard] = False  # 32 data bins

    # Scheme SP: 0 guard bins, all 64 bins carry QPSK (64 * 2 = 128 bits/block!) + ZC pilot
    rng_p = np.random.default_rng(12345)
    sp_xp_unit = np.exp(1j * 2.0 * np.pi * rng_p.random(N))  # ||sp_xp_unit||^2 = N

    Lc = 5  # 5-tap static bistatic clutter (fits inside EP's 32-bin guard: 5*5 = 25 < 32!)
    J_lags = np.stack([np.roll(np.eye(N), shift=ell, axis=0) for ell in range(Lc)], axis=0)
    cand_ells = np.arange(1, 8)  # 7 target delays
    cand_ks = np.arange(2, 10)   # 8 target Dopplers
    m_idx = np.arange(M, dtype=np.float64)
    dop_grid = np.exp(1j * 2.0 * np.pi * np.outer(cand_ks, m_idx) / M)

    def eval_scheme(mode: str, rho_p: float, cnr_db: float, snr_ue_db: float):
        # Total block energy E[||s_m||^2] = N identically!
        if mode == "EP":
            xp = np.zeros(N, dtype=np.complex128)
            xp[0] = np.sqrt(rho_p * N)
            s_p = UH @ xp
            # Remaining (1 - rho_p)*N energy spread across 32 data subcarriers -> scale sqrt((1-rho_p)*N / 32)
            B_d = np.sqrt((1.0 - rho_p) * N / 32.0) * UH[:, ep_dmask]
            const, bits_tbl, Nd = c16, b16, 32
        else:
            s_p = np.sqrt(rho_p) * (UH @ sp_xp_unit)
            B_d = np.sqrt(1.0 - rho_p) * UH
            const, bits_tbl, Nd = c4, b4, 64

        Phi_p = np.column_stack([J_lags[ell] @ s_p for ell in range(Lc)])
        cnr_lin = 10.0 ** (cnr_db / 10.0)
        snr_ue_lin = 10.0 ** (snr_ue_db / 10.0)
        amp_t = 10.0 ** (-12.5 / 20.0)  # target per-sample SNR = -12.5 dB (integrated 768 -> +16.4 dB)

        def run_radar(seed, n_tr, is_h1):
            rng = np.random.default_rng(seed)
            sc = np.zeros(n_tr)
            loc = np.zeros((n_tr, 2), dtype=int)
            tr = np.zeros((n_tr, 2), dtype=int)
            for i in range(n_tr):
                hc = (rng.standard_normal(Lc) + 1j * rng.standard_normal(Lc)) / np.sqrt(2.0 * Lc) * np.sqrt(cnr_lin)
                Hc = np.einsum("l,lnm->nm", hc, J_lags)
                idx_s = rng.integers(0, len(const), size=(Nd, M))
                xd = const[idx_s]
                S = s_p[:, None] + B_d @ xd
                W = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / np.sqrt(2.0)
                Y = Hc @ S + W
                if is_h1:
                    ti = int(rng.integers(0, len(cand_ells)))
                    ki = int(rng.integers(0, len(cand_ks)))
                    tr[i] = [ti, ki]
                    ph = np.exp(1j * rng.uniform(0.0, 2.0 * np.pi))
                    Y += (amp_t * ph) * np.roll(S, shift=int(cand_ells[ti]), axis=0) * dop_grid[ki][None, :]

                # Blind M-block pilot avg + 5-iter R3 Bilinear EM-OAMP!
                hc_hat = np.linalg.lstsq(Phi_p, np.mean(Y, axis=1), rcond=None)[0]
                vb = 1.0
                xh = np.zeros((Nd, M), dtype=np.complex128)
                for it in range(5):
                    Hc_e = np.einsum("l,lnm->nm", hc_hat, J_lags)
                    Gc = Hc_e @ B_d
                    sig_e = 1.0 + (1.5 * vb if it == 0 else 0.1 * vb)
                    Sinv = np.linalg.inv(Gc @ Gc.conj().T + sig_e * np.eye(N))
                    Wm = Gc.conj().T @ Sinv
                    gd = np.real(np.diag(Wm @ Gc))
                    Yp = Y - (Hc_e @ s_p)[:, None]
                    ro = (Wm @ Yp) / np.maximum(gd[:, None], 1e-6)
                    t2 = np.mean((1.0 - gd) / np.maximum(gd, 1e-6)) * np.ones((1, M))
                    xh, vp = mmse_const(ro.T, t2.T, const)
                    xh = xh.T
                    vb = float(np.mean(vp))
                    Sh = s_p[:, None] + B_d @ xh
                    Psi = np.stack([np.roll(Sh, shift=ell, axis=0) for ell in range(Lc)], axis=-1)
                    Gram = np.einsum("nml,nmk->lk", Psi.conj(), Psi) + (vb * Nd * M / N) * np.eye(Lc)
                    hc_hat = np.linalg.solve(Gram, np.einsum("nml,nm->l", Psi.conj(), Y))

                Hc_e = np.einsum("l,lnm->nm", hc_hat, J_lags)
                Gc = Hc_e @ B_d
                Yp = Y - (Hc_e @ s_p)[:, None]
                R_res = Yp - Gc @ xh
                Sres_inv = np.linalg.inv(vb * (Gc @ Gc.conj().T) + np.eye(N))
                Sh = s_p[:, None] + B_d @ xh
                WR = Sres_inv @ R_res
                smap = np.zeros((len(cand_ells), len(cand_ks)))
                for ti_idx, ell in enumerate(cand_ells):
                    JSh = np.roll(Sh, shift=int(ell), axis=0)
                    gm = np.sum(JSh.conj() * WR, axis=0)
                    den = float(np.real(np.sum(JSh.conj() * (Sres_inv @ JSh))))
                    smap[ti_idx] = np.abs(dop_grid.conj() @ gm) ** 2 / max(den, 1e-12)
                best = int(np.argmax(smap))
                sc[i] = smap.ravel()[best]
                loc[i] = [best // len(cand_ks), best % len(cand_ks)]
            return sc, loc, tr

        cal = run_radar(701, 140, False)
        h1 = run_radar(702, 140, True)
        b_idx = int(np.ceil(141 * 0.96)) - 1
        thr = np.sort(cal[0])[b_idx]
        pd = float(np.mean((h1[0] > thr) & (h1[1][:, 0] == h1[2][:, 0]) & (h1[1][:, 1] == h1[2][:, 1])))

        # Blind-CE C-UE Comm BER over 3-path doubly-selective channel (single block M_ue=1 blind CE + 4-iter EM-OAMP!)
        rng_u = np.random.default_rng(703)
        n_ue = 160
        bit_err, bit_tot = 0, 0
        # 3 paths at lags (0, 2, 4) with integer Dopplers (-1, 0, +1) -> 3*3 = 9 linear params in 1 block!
        ue_atoms = []
        for ell in [0, 2, 4]:
            J = np.roll(np.eye(N), shift=ell, axis=0)
            for k_d in [-1, 0, 1]:
                dop = np.exp(1j * 2.0 * np.pi * k_d * np.arange(N) / N)
                ue_atoms.append(dop[:, None] * J)
        ue_atoms = np.stack(ue_atoms, axis=0)  # (9, N, N)
        Phi_ue_p = np.column_stack([op @ s_p for op in ue_atoms])  # (N, 9)

        for i in range(n_ue):
            g_true = np.zeros(9, dtype=np.complex128)
            sel = [0 * 3 + rng_u.integers(0, 3), 1 * 3 + rng_u.integers(0, 3), 2 * 3 + rng_u.integers(0, 3)]
            g_true[sel] = (rng_u.standard_normal(3) + 1j * rng_u.standard_normal(3)) / np.sqrt(6.0)
            H_ue = np.einsum("p,pnm->nm", g_true, ue_atoms)
            idx_s = rng_u.integers(0, len(const), size=Nd)
            xd = const[idx_s]
            y_u = H_ue @ (s_p + B_d @ xd) + (rng_u.standard_normal(N) + 1j * rng_u.standard_normal(N)) / np.sqrt(2.0 * snr_ue_lin)

            # Iter 0 pilot LS + 4-iter R3 Bilinear EM-OAMP at C-UE!
            g_hat = np.linalg.lstsq(Phi_ue_p, y_u, rcond=None)[0]
            vb = 1.0
            xh = np.zeros(Nd, dtype=np.complex128)
            for it in range(4):
                He = np.einsum("p,pnm->nm", g_hat, ue_atoms)
                Gu = He @ B_d
                sig_u = (1.0 / snr_ue_lin) + (0.5 * (1.0 - rho_p) * vb if (mode == "SP" and it == 0) else 0.05 * vb)
                Sinv = np.linalg.inv(Gu @ Gu.conj().T + sig_u * np.eye(N))
                Wm = Gu.conj().T @ Sinv
                gd = np.real(np.diag(Wm @ Gu))
                ro = (Wm @ (y_u - He @ s_p)) / np.maximum(gd, 1e-6)
                t2 = np.array([np.mean((1.0 - gd) / np.maximum(gd, 1e-6))])
                xh_2d, vp = mmse_const(ro[None, :], t2[:, None], const)
                xh = xh_2d[0]
                vb = float(np.mean(vp))
                sh = s_p + B_d @ xh
                Psi_u = np.column_stack([op @ sh for op in ue_atoms])
                g_hat = np.linalg.solve(Psi_u.conj().T @ Psi_u + (vb / snr_ue_lin + 1e-4) * np.eye(9), Psi_u.conj().T @ y_u)

            dec = np.argmin(np.abs(ro[:, None] - const[None, :]) ** 2, axis=1)
            bit_err += int(np.sum(bits_tbl[dec] != bits_tbl[idx_s]))
            bit_tot += Nd * bits_tbl.shape[1]
        return pd, bit_err / bit_tot

    print("=== d15: Matched 2.0 bit/samp R1+R3 Duel: Embedded-Pilot (16QAM) vs Superimposed-Pilot (QPSK) AFDM-ISAC ===")
    for cnr_db in [4.0, 9.0, 15.0]:
        best_ep = max([( eval_scheme("EP", rp, cnr_db, 18.0), rp ) for rp in [0.12, 0.22, 0.32]], key=lambda z: z[0][0])
        best_sp = max([( eval_scheme("SP", rp, cnr_db, 18.0), rp ) for rp in [0.12, 0.22, 0.32]], key=lambda z: z[0][0])
        print(
            f"  CNR={cnr_db:4.1f}dB | EP(R1 best rho={best_ep[1]:.2f}): Hit-Pd={100*best_ep[0][0]:5.1f}%, UE-BlindBER@18dB={100*best_ep[0][1]:5.2f}% "
            f"| SP(R1 best rho={best_sp[1]:.2f}): Hit-Pd={100*best_sp[0][0]:5.1f}%, UE-BlindBER@18dB={100*best_sp[0][1]:5.2f}%"
        )
    print(f"  [d15 elapsed: {time.time() - t0:.2f}s]")


if __name__ == "__main__":
    main()
