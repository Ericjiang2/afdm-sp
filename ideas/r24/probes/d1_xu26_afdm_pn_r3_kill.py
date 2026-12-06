#!/usr/bin/env python3
"""Round 24 runner-h Cycle 1 Probe d1:
Test Xu & Zilong Liu (Apr 2026, arXiv:2604.17858, JPNCE-SBL) pain point under
equal total frame energy (eta_p = 0.25, without +30 dB pilot power boost) and
GATES §1 R3 textbook steelman (DAFT Guard-NOMP + 4-round soft-symbol Gauss-Newton
Wiener MAP phase noise tracking).
Result: Clean PN=0 verified (SER=0.0000 at 28 dB); even at PN=3.0 deg/sample,
GuardNOMP_R3 achieves SER=0.0013 (22 dB) and 0.0000 (28 dB), matching TrueH_TruePN
(0.0004 / 0.0000). Zero A-tier headroom remains once R3 is equipped. Dropped.
"""
import numpy as np


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def build_H_td(delays, dopplers, gains, N, c1):
    H = np.zeros((N, N), dtype=complex)
    n = np.arange(N)
    for l, nu, h in zip(delays, dopplers, gains):
        idx = (n - l) % N
        cpp = np.where(n < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 - 2 * N * (l - n))), 1.0)
        H[n, idx] += h * np.exp(1j * 2 * np.pi * nu * n / N) * cpp
    return H


def main():
    N = 256
    P = 4
    lmax, kmax = 8, 2
    c1 = (2 * (kmax + 2) + 1) / (2 * N)
    c2 = 1.0 / (2 * N * np.pi)
    A = make_daft(N, c1, c2)
    AH = A.conj().T
    shift_per_l = -int(round(2 * N * c1))
    pilot_idx = N // 2

    est_mask = np.zeros(N, dtype=bool)
    for l in range(lmax + 1):
        center = (pilot_idx + shift_per_l * l) % N
        for g in range(-(kmax + 2), (kmax + 2) + 1):
            est_mask[(center + g) % N] = True
    est_indices = np.where(est_mask)[0]

    forbid = np.zeros(N, dtype=bool)
    forbid[pilot_idx] = True
    for l in range(lmax + 1):
        for g in range(-(kmax + 2), (kmax + 2) + 1):
            for idx_e in est_indices:
                forbid[(idx_e - shift_per_l * l - g) % N] = True
    data_idx = np.where(~forbid)[0]
    Nd = len(data_idx)
    print(f"N={N}, Nd={Nd} (overhead={(N-Nd)/N:.1%}), est_bins={len(est_indices)}")

    pts1d = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    const = np.array([x + 1j * y for x in pts1d for y in pts1d])

    nu_grid = np.linspace(-kmax - 0.2, kmax + 0.2, 33)
    A_est = A[est_indices, :]
    s_p_unit = AH[:, pilot_idx]
    atoms_daft, meta = [], []
    for l in range(lmax + 1):
        for nu in nu_grid:
            H1 = build_H_td([l], [nu], [1.0], N, c1)
            atoms_daft.append(A_est @ (H1 @ s_p_unit))
            meta.append((l, nu))
    D_est = np.column_stack(atoms_daft)
    Dn_est = D_est / (np.linalg.norm(D_est, axis=0) + 1e-12)

    def blind_guard_nomp(y_td, Ep, P_est):
        y_est = A_est @ y_td
        res = y_est.copy()
        sel_l, sel_nu = [], []
        for _ in range(P_est):
            corr = np.abs(Dn_est.conj().T @ res)
            for sl, snu in zip(sel_l, sel_nu):
                for idx_m, (ml, mnu) in enumerate(meta):
                    if ml == sl and abs(mnu - snu) < 0.45:
                        corr[idx_m] = -1.0
            best = int(np.argmax(corr))
            l_b, nu_b = meta[best]
            fine_nus = np.linspace(nu_b - 0.12, nu_b + 0.12, 17)
            prev_cols = [
                A_est @ (build_H_td([sl], [snu], [1.0], N, c1) @ (s_p_unit * np.sqrt(Ep)))
                for sl, snu in zip(sel_l, sel_nu)
            ]
            best_val, best_nu = -1.0, nu_b
            for fn in fine_nus:
                col = A_est @ (build_H_td([l_b], [fn], [1.0], N, c1) @ (s_p_unit * np.sqrt(Ep)))
                B_try = np.column_stack(prev_cols + [col])
                val = np.linalg.norm(B_try @ np.linalg.lstsq(B_try, y_est, rcond=None)[0])
                if val > best_val:
                    best_val, best_nu = val, fn
            sel_l.append(l_b)
            sel_nu.append(best_nu)
            B_cur = np.column_stack([
                A_est @ (build_H_td([sl], [snu], [1.0], N, c1) @ (s_p_unit * np.sqrt(Ep)))
                for sl, snu in zip(sel_l, sel_nu)
            ])
            h_cur = np.linalg.lstsq(B_cur, y_est, rcond=None)[0]
            res = y_est - B_cur @ h_cur
        return np.array(sel_l), np.array(sel_nu), h_cur

    rng = np.random.default_rng(20261207)
    P_orth = np.eye(N) - np.ones((N, N)) / N
    for sigma_pn_deg in [0.0, 1.5, 3.0]:
        sig_delta = np.deg2rad(sigma_pn_deg)
        if sig_delta > 0:
            R_phi = sig_delta**2 * (np.minimum.outer(np.arange(N), np.arange(N)) + 1.0)
            K_inv = np.linalg.pinv(P_orth @ R_phi @ P_orth + 1e-6 * np.eye(N))
        else:
            K_inv = 1e6 * np.eye(N)
        for snr_db in [22, 28]:
            sigma2 = 10 ** (-snr_db / 10.0)
            eta_p = 0.25
            Ep = eta_p * N
            Ed = (1.0 - eta_p) * N / Nd
            err = {"TrueH_TruePN": 0.0, "OracleSupp_R3": 0.0, "GuardNOMP_NoPN": 0.0, "GuardNOMP_R3": 0.0}
            nf = 25
            for _ in range(nf):
                delays = rng.choice(lmax + 1, size=P, replace=False)
                delays[0] = 0
                dopplers = rng.uniform(-kmax, kmax, size=P)
                gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2 * P)
                H_td = build_H_td(delays, dopplers, gains, N, c1)
                phi = np.cumsum(rng.normal(0.0, sig_delta, size=N)) if sig_delta > 0 else np.zeros(N)
                sym_idx = rng.integers(0, 16, size=Nd)
                x = np.zeros(N, dtype=complex)
                x[pilot_idx] = np.sqrt(Ep)
                x[data_idx] = np.sqrt(Ed) * const[sym_idx]
                s_td = AH @ x
                w = np.sqrt(sigma2 / 2) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
                r = np.exp(1j * phi) * (H_td @ s_td) + w

                G_t = H_td @ AH[:, data_idx] * np.sqrt(Ed)
                xh_t = np.linalg.solve(G_t.conj().T @ G_t + sigma2 * np.eye(Nd), G_t.conj().T) @ (
                    r * np.exp(-1j * phi) - H_td @ (s_p_unit * np.sqrt(Ep))
                )
                err["TrueH_TruePN"] += np.mean(np.argmin(np.abs(xh_t[:, None] - const[None, :]) ** 2, axis=1) != sym_idx)

                def run_r3(init_l, init_nu):
                    sl, snu = init_l.copy(), init_nu.copy()
                    phi_h = np.zeros(N)
                    for it in range(5):
                        r_d = r * np.exp(-1j * phi_h)
                        if it == 0:
                            B0 = np.column_stack([
                                A_est @ (build_H_td([l_i], [nu_i], [1.0], N, c1) @ (s_p_unit * np.sqrt(Ep)))
                                for l_i, nu_i in zip(sl, snu)
                            ])
                            h_h = np.linalg.lstsq(B0, A_est @ r_d, rcond=None)[0]
                        else:
                            s_soft = AH @ x_soft
                            Bf = np.column_stack([
                                build_H_td([l_i], [nu_i], [1.0], N, c1) @ s_soft for l_i, nu_i in zip(sl, snu)
                            ])
                            h_h = np.linalg.lstsq(Bf, r_d, rcond=None)[0]
                        H_h = build_H_td(sl, snu, h_h, N, c1)
                        G = H_h @ AH[:, data_idx] * np.sqrt(Ed)
                        y_res = r_d - H_h @ (s_p_unit * np.sqrt(Ep))
                        sig_e = sigma2 + (0.06 if (it == 0 and sig_delta > 0) else 0.008)
                        W = np.linalg.solve(G.conj().T @ G + sig_e * np.eye(Nd), G.conj().T)
                        xh = W @ y_res
                        d2 = np.abs(xh[:, None] - const[None, :]) ** 2
                        if it == 4:
                            return np.mean(np.argmin(d2, axis=1) != sym_idx)
                        lw = -d2 / (sig_e + 0.025)
                        lw -= np.max(lw, axis=1, keepdims=True)
                        pr = np.exp(lw)
                        pr /= np.sum(pr, axis=1, keepdims=True)
                        x_soft = np.zeros(N, dtype=complex)
                        x_soft[pilot_idx] = np.sqrt(Ep)
                        x_soft[data_idx] = np.sqrt(Ed) * (pr @ const)
                        u_h = H_h @ (AH @ x_soft)
                        if sig_delta > 0:
                            for _ in range(2):
                                z = r * np.exp(-1j * phi_h)
                                g = np.imag(np.conj(u_h) * z) / (sigma2 + 0.008) - K_inv @ phi_h
                                H_gn = np.diag(np.abs(u_h) ** 2 / (sigma2 + 0.008)) + K_inv
                                phi_h += 0.8 * np.linalg.solve(H_gn, g)
                                phi_h -= np.mean(phi_h)

                err["OracleSupp_R3"] += run_r3(delays, dopplers)
                bl, bnu, bh = blind_guard_nomp(r, Ep, P + 1)
                H_b0 = build_H_td(bl, bnu, bh, N, c1)
                G0 = H_b0 @ AH[:, data_idx] * np.sqrt(Ed)
                xh0 = np.linalg.solve(G0.conj().T @ G0 + (sigma2 + 0.04) * np.eye(Nd), G0.conj().T) @ (
                    r - H_b0 @ (s_p_unit * np.sqrt(Ep))
                )
                err["GuardNOMP_NoPN"] += np.mean(np.argmin(np.abs(xh0[:, None] - const[None, :]) ** 2, axis=1) != sym_idx)
                err["GuardNOMP_R3"] += run_r3(bl, bnu)
            print(f"PN={sigma_pn_deg}deg SNR={snr_db}dB | " + " ".join(f"{k}:{v/nf:.4f}" for k, v in err.items()))


if __name__ == "__main__":
    main()
