#!/usr/bin/env python3
"""Round 24 runner-h Cycle 2 Probe d2:
In-Band Full-Duplex Monostatic ISAC with Shared Noisy Local Oscillator:
Multi-Lag Banded Innovation Deconvolution & Cross-Link BS-LO De-Rotation.
"""
import numpy as np
from scipy.linalg import solveh_banded


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def verify_jacobian_toy():
    rng_toy = np.random.default_rng(42)
    L_lead_t, N_t = 10, 40
    lags_t = [0, 3, 7]
    L_max_t = 7
    x_t = rng_toy.standard_normal(L_lead_t + N_t) + 1j * rng_toy.standard_normal(L_lead_t + N_t)
    a_t = rng_toy.standard_normal(3) + 1j * rng_toy.standard_normal(3)
    d0 = 0.05 * rng_toy.standard_normal(L_lead_t + N_t)
    eps = 1e-6 * rng_toy.standard_normal(L_lead_t + N_t)

    def yc_fn(d):
        ph = np.cumsum(d)
        ni = np.arange(L_lead_t, L_lead_t + N_t)
        return sum(a_t[q] * x_t[ni - lags_t[q]] * np.exp(1j * (ph[ni - lags_t[q]] - ph[ni])) for q in range(3))

    ph0 = np.cumsum(d0)
    ni = np.arange(L_lead_t, L_lead_t + N_t)
    comp_t = [a_t[q] * x_t[ni - lags_t[q]] * np.exp(1j * (ph0[ni - lags_t[q]] - ph0[ni])) for q in range(3)]
    dy_lin = sum(-1j * sum(comp_t[q] for q in range(3) if lags_t[q] > r) * eps[ni - r] for r in range(L_max_t))
    rel_err = np.linalg.norm((yc_fn(d0 + eps) - yc_fn(d0)) - dy_lin) / np.linalg.norm(dy_lin)

    res_t = rng_toy.standard_normal(N_t) + 1j * rng_toy.standard_normal(N_t)
    V_t = [sum(comp_t[q] for q in range(3) if lags_t[q] > r) for r in range(L_max_t)]
    lhs_ip = np.real(np.vdot(dy_lin, res_t))
    rhs_ip = sum(np.dot(eps[ni - r], -np.imag(np.conj(V_t[r]) * res_t)) for r in range(L_max_t))
    print(f"[Toy Check] Jacobian rel_err = {rel_err:.3e}, Adjoint sign diff = {abs(lhs_ip - rhs_ip):.3e}")


def main():
    verify_jacobian_toy()
    N = 256
    Ncp = 32
    Nsym = N + Ncp
    M = 8
    Ntot = M * Nsym
    Ts = 1.0 / 30.72e6
    lmax_ul, kmax_ul = 6, 2
    c1 = (2 * (kmax_ul + 2) + 1) / (2 * N)
    c2 = 1.0 / (2 * N * np.pi)
    A = make_daft(N, c1, c2)
    AH = A.conj().T
    pts1d = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    const = np.array([x + 1j * y for x in pts1d for y in pts1d])

    def mod_afdm_frame(X_syms):
        out = np.zeros(Ntot, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        for m in range(M):
            s = AH @ X_syms[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_phase
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    rng = np.random.default_rng(20261208)
    for f3db_bs in [0.0, 15e3, 40e3]:
        sig2_bs = 2 * np.pi * f3db_bs * Ts
        sig2_ue = 2 * np.pi * (1.5e3 if f3db_bs > 0 else 0.0) * Ts
        L_lead = 30
        clut_lags = np.array([0, 5, 12, 19, 27])
        Q = len(clut_lags)
        L_max = int(np.max(clut_lags))
        l_tgt = 15
        nu_tgt_cpi = 2.35
        snr_ul_db = 25.0
        sigma2_w = 1.0
        P_ul = 10 ** (snr_ul_db / 10.0)
        P_clut = 10 ** (38.0 / 10.0)
        P_tgt = 10 ** (-8.0 / 10.0)

        n_trials = 10
        ul_ser = {
            "NoClut_CPEonly": [],
            "Oracle_TruePN": [],
            "LinSIC_R3": [],
            "SepLO_PN_R3": [],
            "Cooper1Tap_R3": [],
            "Prop_BandedInv": [],
        }
        tgt_sinr = {k: [] for k in ul_ser if k != "NoClut_CPEonly"}

        for _ in range(n_trials):
            X_dl = const[rng.integers(0, 16, size=(N, M))]
            x_dl_full = np.concatenate([np.zeros(L_lead, dtype=complex), mod_afdm_frame(X_dl)])
            delta_bs = rng.normal(0.0, np.sqrt(sig2_bs), size=L_lead + Ntot) if sig2_bs > 0 else np.zeros(L_lead + Ntot)
            phi_bs = np.cumsum(delta_bs)
            delta_ue = rng.normal(0.0, np.sqrt(sig2_ue), size=L_lead + Ntot) if sig2_ue > 0 else np.zeros(L_lead + Ntot)
            phi_ue = np.cumsum(delta_ue)

            p_weights = np.array([0.05, 0.30, 0.25, 0.22, 0.18])
            alpha_c = np.sqrt(P_clut * p_weights / 2.0) * (rng.standard_normal(Q) + 1j * rng.standard_normal(Q))
            n_idx = np.arange(L_lead, L_lead + Ntot)
            y_clut = sum(
                alpha_c[q_i] * x_dl_full[n_idx - l_q] * np.exp(1j * (phi_bs[n_idx - l_q] - phi_bs[n_idx]))
                for q_i, l_q in enumerate(clut_lags)
            )

            alpha_t = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
            dop_t = np.exp(1j * 2 * np.pi * nu_tgt_cpi * np.arange(Ntot) / Ntot)
            y_tgt = alpha_t * x_dl_full[n_idx - l_tgt] * dop_t * np.exp(1j * (phi_bs[n_idx - l_tgt] - phi_bs[n_idx]))

            ul_lags = np.array([0, 3, 6])
            ul_dops = rng.uniform(-1.8, 1.8, size=3)
            h_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))
            sym_ul = rng.integers(0, 16, size=(N, M))
            X_ul = const[sym_ul]
            s_ul_full = np.concatenate([np.zeros(L_lead, dtype=complex), mod_afdm_frame(X_ul)])
            y_ul_clean_lo = sum(
                h_ul[p_i]
                * s_ul_full[n_idx - ul_lags[p_i]]
                * np.exp(1j * phi_ue[n_idx - ul_lags[p_i]])
                * np.exp(1j * 2 * np.pi * ul_dops[p_i] * np.arange(Ntot) / N)
                for p_i in range(3)
            )
            y_ul = y_ul_clean_lo * np.exp(-1j * phi_bs[n_idx])
            w = np.sqrt(sigma2_w / 2.0) * (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot))
            y_rx = y_clut + y_tgt + y_ul + w

            G_list = []
            for m in range(M):
                n_loc = np.arange(N)
                n_abs = m * Nsym + Ncp + n_loc
                Hm = np.zeros((N, N), dtype=complex)
                for p_i in range(3):
                    l_p = ul_lags[p_i]
                    idx = (n_loc - l_p) % N
                    cpp = np.where(n_loc < l_p, np.exp(-1j * 2 * np.pi * c1 * (N**2 - 2 * N * (l_p - n_loc))), 1.0)
                    Hm[n_loc, idx] += h_ul[p_i] * np.exp(1j * 2 * np.pi * ul_dops[p_i] * n_abs / N) * cpp
                G_list.append(Hm @ AH)

            def eval_ul_and_tgt(y_res_clut, phi_bs_est):
                s_errs = 0
                s_ul_recon = np.zeros(L_lead + Ntot, dtype=complex)
                y_ul_derot = y_res_clut * np.exp(1j * phi_bs_est)
                for m in range(M):
                    ym = y_ul_derot[m * Nsym + Ncp : (m + 1) * Nsym]
                    G = G_list[m]
                    u_true_m = G @ X_ul[:, m]
                    cpe = np.angle(np.vdot(u_true_m, ym))
                    ym_cpe = ym * np.exp(-1j * cpe)
                    sig_eff = max(sigma2_w, float(np.mean(np.abs(ym_cpe - u_true_m) ** 2)))
                    xh = np.linalg.solve(G.conj().T @ G + sig_eff * np.eye(N), G.conj().T @ ym_cpe)
                    dec_idx = np.argmin(np.abs(xh[:, None] - const[None, :]) ** 2, axis=1)
                    s_errs += int(np.sum(dec_idx != sym_ul[:, m]))
                    d2 = np.abs(xh[:, None] - const[None, :]) ** 2
                    lw = -d2 / (sig_eff / P_ul + 0.015)
                    lw -= np.max(lw, axis=1, keepdims=True)
                    pr = np.exp(lw)
                    pr /= np.sum(pr, axis=1, keepdims=True)
                    s_m = AH @ (pr @ const)
                    n_cp_arr = np.arange(-Ncp, 0)
                    s_ul_recon[L_lead + m * Nsym : L_lead + m * Nsym + Ncp] = (
                        s_m[N - Ncp :] * np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp_arr)) * np.exp(1j * cpe)
                    )
                    s_ul_recon[L_lead + m * Nsym + Ncp : L_lead + (m + 1) * Nsym] = s_m * np.exp(1j * cpe)
                y_ul_hat = (
                    sum(
                        h_ul[p_i]
                        * s_ul_recon[n_idx - ul_lags[p_i]]
                        * np.exp(1j * 2 * np.pi * ul_dops[p_i] * np.arange(Ntot) / N)
                        for p_i in range(3)
                    )
                    * np.exp(-1j * phi_bs_est)
                )
                return s_errs / (N * M), y_ul_hat

            def eval_radar_sinr(y_radar_res, dphi_tgt_est):
                B_clut = np.column_stack([x_dl_full[n_idx - l] for l in range(L_max + 1)])
                y_proj = y_radar_res - B_clut @ np.linalg.lstsq(B_clut, y_radar_res, rcond=None)[0]
                tmpl = x_dl_full[n_idx - l_tgt] * np.exp(1j * dphi_tgt_est)
                peak_p = np.abs(np.vdot(tmpl * dop_t, y_proj)) ** 2 / (np.linalg.norm(tmpl) ** 2)
                bg_list = [
                    np.abs(np.vdot(tmpl * np.exp(1j * 2 * np.pi * (nu_tgt_cpi + d_nu) * np.arange(Ntot) / Ntot), y_proj)) ** 2
                    / (np.linalg.norm(tmpl) ** 2)
                    for d_nu in list(range(-22, -3)) + list(range(4, 23))
                ]
                return 10 * np.log10(peak_p / (np.mean(bg_list) + 1e-15))

            ser_hd, _ = eval_ul_and_tgt(y_ul + w, np.zeros(Ntot))
            ul_ser["NoClut_CPEonly"].append(ser_hd)

            ser0, _ = eval_ul_and_tgt(y_rx - y_clut, phi_bs[n_idx] - phi_bs[L_lead])
            ul_ser["Oracle_TruePN"].append(ser0)
            tgt_sinr["Oracle_TruePN"].append(eval_radar_sinr(y_rx - y_clut - y_ul, phi_bs[n_idx - l_tgt] - phi_bs[n_idx]))

            B_c = np.column_stack([x_dl_full[n_idx - l_q] for l_q in clut_lags])
            y_ul_est = np.zeros(Ntot, dtype=complex)
            for _ in range(4):
                a_hat = np.linalg.lstsq(B_c, y_rx - y_ul_est, rcond=None)[0]
                ser1, y_ul_est = eval_ul_and_tgt(y_rx - B_c @ a_hat, np.zeros(Ntot))
            ul_ser["LinSIC_R3"].append(ser1)
            tgt_sinr["LinSIC_R3"].append(eval_radar_sinr(y_rx - B_c @ a_hat - y_ul_est, np.zeros(Ntot)))

            theta_sep = np.zeros(Ntot)
            y_ul_est2 = np.zeros(Ntot, dtype=complex)
            sig2_prior = max(sig2_bs, 1e-8)
            ab_tri = np.zeros((2, Ntot))
            ab_tri[0, 1:] = -1.0 / sig2_prior
            ab_tri[1, :] = 2.0 / sig2_prior
            ab_tri[1, 0] = 1.0 / sig2_prior + 1.0
            ab_tri[1, -1] = 1.0 / sig2_prior
            ser2 = 0.5
            for it in range(4):
                y_si_obs = y_rx - y_ul_est2
                a_hat2 = np.linalg.lstsq(B_c, y_si_obs * np.exp(-1j * theta_sep), rcond=None)[0]
                u_c2 = B_c @ a_hat2
                if sig2_bs > 0:
                    sig_bg = sigma2_w + P_ul * (1.0 if it == 0 else max(0.02, ser2 * 2.0))
                    for _ in range(2):
                        z2 = y_si_obs * np.exp(-1j * theta_sep)
                        ab_cur = ab_tri.copy()
                        ab_cur[1, :] += np.abs(u_c2) ** 2 / sig_bg
                        grad2 = np.imag(np.conj(u_c2) * z2) / sig_bg
                        l_th = np.zeros(Ntot)
                        l_th[:-1] += (theta_sep[:-1] - theta_sep[1:]) / sig2_prior
                        l_th[1:] += (theta_sep[1:] - theta_sep[:-1]) / sig2_prior
                        l_th[0] += theta_sep[0]
                        theta_sep += 0.8 * solveh_banded(ab_cur, grad2 - l_th, lower=False)
                ser2, y_ul_est2 = eval_ul_and_tgt(y_rx - u_c2 * np.exp(1j * theta_sep), -theta_sep)
            ul_ser["SepLO_PN_R3"].append(ser2)
            tgt_sinr["SepLO_PN_R3"].append(eval_radar_sinr(y_rx - u_c2 * np.exp(1j * theta_sep) - y_ul_est2, np.zeros(Ntot)))

            dom_idx = 1
            l_dom = clut_lags[dom_idx]
            delta_1tap = np.zeros(L_lead + Ntot)
            y_ul_est3 = np.zeros(Ntot, dtype=complex)
            M_len = L_lead + Ntot
            ser3 = 0.5
            for it in range(4):
                phi_1 = np.cumsum(delta_1tap)
                B_c3 = np.column_stack([
                    x_dl_full[n_idx - l_q] * np.exp(1j * (phi_1[n_idx - l_q] - phi_1[n_idx])) for l_q in clut_lags
                ])
                a_hat3 = np.linalg.lstsq(B_c3, y_rx - y_ul_est3, rcond=None)[0]
                if sig2_bs > 0:
                    other_c = sum(
                        a_hat3[q_i] * x_dl_full[n_idx - clut_lags[q_i]] * np.exp(1j * (phi_1[n_idx - clut_lags[q_i]] - phi_1[n_idx]))
                        for q_i in range(Q)
                        if q_i != dom_idx
                    )
                    y_dom = y_rx - y_ul_est3 - other_c
                    u_dom = a_hat3[dom_idx] * x_dl_full[n_idx - l_dom] * np.exp(1j * (phi_1[n_idx - l_dom] - phi_1[n_idx]))
                    sig_bg3 = sigma2_w + P_ul * (1.0 if it == 0 else max(0.02, ser3 * 2.0)) + 0.5 * P_clut * sig2_bs * 10
                    res_dom = y_dom - u_dom
                    ab3 = np.zeros((l_dom, M_len))
                    ab3[-1, :] = 1.0 / sig2_bs
                    rhs3 = -delta_1tap / sig2_bs
                    w_dom = np.abs(u_dom) ** 2 / sig_bg3
                    g_dom = -np.imag(np.conj(u_dom) * res_dom) / sig_bg3
                    for r1 in range(l_dom):
                        idx_m = n_idx - r1
                        rhs3[idx_m] += g_dom
                        ab3[-1, idx_m] += w_dom
                        for r2 in range(r1 + 1, l_dom):
                            ab3[l_dom - 1 - (r2 - r1), idx_m] += w_dom
                    delta_1tap += 0.7 * solveh_banded(ab3, rhs3, lower=False)
                phi_1 = np.cumsum(delta_1tap)
                y_c3 = sum(
                    a_hat3[q_i] * x_dl_full[n_idx - clut_lags[q_i]] * np.exp(1j * (phi_1[n_idx - clut_lags[q_i]] - phi_1[n_idx]))
                    for q_i in range(Q)
                )
                ser3, y_ul_est3 = eval_ul_and_tgt(y_rx - y_c3, phi_1[n_idx] - phi_1[L_lead])
            ul_ser["Cooper1Tap_R3"].append(ser3)
            tgt_sinr["Cooper1Tap_R3"].append(eval_radar_sinr(y_rx - y_c3 - y_ul_est3, phi_1[n_idx - l_tgt] - phi_1[n_idx]))

            delta_hat = np.zeros(M_len)
            y_ul_est4 = np.zeros(Ntot, dtype=complex)
            ser4 = 0.5
            for it in range(4):
                phi_h = np.cumsum(delta_hat)
                B_c4 = np.column_stack([
                    x_dl_full[n_idx - l_q] * np.exp(1j * (phi_h[n_idx - l_q] - phi_h[n_idx])) for l_q in clut_lags
                ])
                a_hat4 = np.linalg.lstsq(B_c4, y_rx - y_ul_est4, rcond=None)[0]
                if sig2_bs > 0:
                    sig_bg4 = sigma2_w + (P_ul if it == 0 else P_ul * max(0.01, ser4 * 2.5))
                    for _ in range(2):
                        phi_h = np.cumsum(delta_hat)
                        comp_q = [
                            a_hat4[q_i] * x_dl_full[n_idx - l_q] * np.exp(1j * (phi_h[n_idx - l_q] - phi_h[n_idx]))
                            for q_i, l_q in enumerate(clut_lags)
                        ]
                        res_c = (y_rx - y_ul_est4) - sum(comp_q)
                        V = np.zeros((L_max, Ntot), dtype=complex)
                        for r_lag in range(L_max):
                            for q_i, l_q in enumerate(clut_lags):
                                if l_q > r_lag:
                                    V[r_lag, :] += comp_q[q_i]
                        ab4 = np.zeros((L_max, M_len))
                        ab4[-1, :] = 1.0 / sig2_bs
                        rhs4 = -delta_hat / sig2_bs
                        for r1 in range(L_max):
                            idx_m = n_idx - r1
                            rhs4[idx_m] += -np.imag(np.conj(V[r1, :]) * res_c) / sig_bg4
                            ab4[-1, idx_m] += np.abs(V[r1, :]) ** 2 / sig_bg4
                            for r2 in range(r1 + 1, L_max):
                                ab4[L_max - 1 - (r2 - r1), idx_m] += np.real(np.conj(V[r2, :]) * V[r1, :]) / sig_bg4
                        delta_hat += 0.85 * solveh_banded(ab4, rhs4, lower=False)
                phi_h = np.cumsum(delta_hat)
                y_c4 = sum(
                    a_hat4[q_i] * x_dl_full[n_idx - clut_lags[q_i]] * np.exp(1j * (phi_h[n_idx - clut_lags[q_i]] - phi_h[n_idx]))
                    for q_i in range(Q)
                )
                ser4, y_ul_est4 = eval_ul_and_tgt(y_rx - y_c4, phi_h[n_idx] - phi_h[L_lead])
            ul_ser["Prop_BandedInv"].append(ser4)
            tgt_sinr["Prop_BandedInv"].append(eval_radar_sinr(y_rx - y_c4 - y_ul_est4, phi_h[n_idx - l_tgt] - phi_h[n_idx]))

        print(f"\n=== f3dB_BS = {f3db_bs/1e3:.0f} kHz (UL SNR={snr_ul_db}dB, CNR=38dB) ===")
        print(f"  NoClut_HalfDuplex_CPEonly | UL 16QAM SER = {np.mean(ul_ser['NoClut_CPEonly']):.4f}")
        for k in tgt_sinr:
            print(f"  {k:25s} | UL 16QAM SER = {np.mean(ul_ser[k]):.4f} | Radar Tgt SINR = {np.mean(tgt_sinr[k]):+6.2f} dB")


if __name__ == "__main__":
    main()
