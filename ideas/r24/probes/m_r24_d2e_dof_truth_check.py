#!/usr/bin/env python3
"""
Round 24 Probe d2e (8-second truth test on deinlab):
Isolates whether d2d's drop (Pd_win 22.7%, DD UE-FER 0.24 vs RangLiu26 0.024) under realistic 2.0 deg
continuous clutter + 3-path angular-spread UEs at Nt=16 was caused by:
  (a) the 3e-4 SVD cutoff + soft-symbol shrinkage in d2d, OR
  (b) a fundamental spatial DoF pinch (9 Slepian clutter modes + 4x2.5 multipath UE modes > Nt=16)
      that forces Quotient precoding to either leak clutter OR sacrifice >2 dB communication SINR!
Tests exact clutter-whitened dark-space MMSE + exact hard re-encoded DMR across Spread = 0.0, 1.0, 2.5 deg!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np
from m_r24_d2d_afdm_dd_ablation_duel import (
    conv_encode_r34, bcjr_decode_r34, gray_16qam_mod, gray_16qam_llr,
    ula_steer, build_mod_matrix, dd_channel_matrix_td, user_sinrs_lin
)


def design_quotient_whitened(R_ue_list, H_sp_dom, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    """Exact clutter-whitened Quotient Precoding in ker(a_d^H) without arbitrary 3e-4 rank cutoff!"""
    Nt, C = H_sp_dom.shape[1], H_sp_dom.shape[0]
    # Exact 1D null of a_d so ||W_dark^H a_d|| = 0 strictly!
    u_d = a_d / np.linalg.norm(a_d)
    P_nd = np.eye(Nt) - np.outer(u_d, u_d.conj())
    Ud, Sd, _ = np.linalg.svd(P_nd)
    B_nd = Ud[:, :Nt - 1]  # (Nt, Nt-1) exact basis of ker(a_d^H)

    # Inside ker(a_d^H), whiten R_clut + multipath IUI to User 0 (R_ue_list[0]) + Users 1..3!
    R_clut_b = B_nd.conj().T @ R_clut @ B_nd
    R_u0_b = B_nd.conj().T @ R_ue_list[0] @ B_nd
    Ho_b = H_sp_dom[1:, :] @ B_nd  # (C-1, Nt-1)

    # For w_par: orthogonalize against ALL 3 paths (R_ue_list[1..3]) of dark users!
    R_other = sum(R_ue_list[k] for k in range(1, C))
    best_W, best_obj = None, -1e18
    for mu_c in [1.0, 10.0, 100.0]:
        for mu_iui in [10.0, 100.0]:
            M_dark = Ho_b.conj().T @ Ho_b + mu_c * R_clut_b + mu_iui * R_u0_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
            V_dark = np.linalg.solve(M_dark, Ho_b.conj().T)
            W_dark_raw = B_nd @ V_dark
            W_dark_raw /= np.sqrt(max(np.real(np.trace(W_dark_raw @ W_dark_raw.conj().T)), 1e-12))

            M_par = mu_iui * R_other + sigma2_cu * np.eye(Nt)
            h0_w = np.linalg.solve(M_par, H_sp_dom[0].conj()); h0_w /= (np.linalg.norm(h0_w) + 1e-12)
            at_w = np.linalg.solve(M_par, a_t); at_w /= (np.linalg.norm(at_w) + 1e-12)
            ad_w = np.linalg.solve(M_par, a_d); ad_w /= (np.linalg.norm(ad_w) + 1e-12)

            for pf in [0.35, 0.50, 0.65]:
                W_dark = W_dark_raw * np.sqrt(P_tot * (1.0 - pf))
                cl_leak = float(np.real(np.trace(W_dark.conj().T @ R_clut @ W_dark)))
                for bt in [0.3, 0.8, 1.5]:
                    for bd in [0.5, 1.1]:
                        pht = np.exp(1j * np.angle(np.vdot(at_w, h0_w) + 1e-12))
                        phd = np.exp(1j * np.angle(np.vdot(ad_w, h0_w) + 1e-12))
                        w_par = h0_w + bt * at_w * pht + bd * ad_w * phd
                        w_par = w_par / np.linalg.norm(w_par) * np.sqrt(P_tot * pf)
                        Wt = np.column_stack([w_par, W_dark])
                        # Check true multipath SINR of all 4 UEs using R_ue_list!
                        sinrs = []
                        for k in range(C):
                            sig = float(np.real(Wt[:, k].conj().T @ R_ue_list[k] @ Wt[:, k])) * (np.abs(H_sp_dom[k] @ Wt[:, k]) ** 2) / (np.abs(H_sp_dom[k] @ Wt[:, k]) ** 2 + 1e-12)
                            tot = float(np.real(np.trace(Wt.conj().T @ R_ue_list[k] @ Wt)))
                            # Desired rank-1 dominant vs total multipath + IUI:
                            des = float(np.real(Wt[:, k].conj().T @ R_ue_list[k] @ Wt[:, k]))
                            sinrs.append(des / max(tot - des + sigma2_cu, 1e-12))
                        snr_r0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                        gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                        if min(sinrs) >= gamma_req_lin and snr_r0 >= 10.0 ** (13.0 / 10.0):
                            sc = gt0 / (cl_leak + 1.0)
                            if sc > best_obj:
                                best_obj, best_W = sc, Wt
    if best_W is None:
        # Relax gamma_req to best achievable min-SINR
        M_dark = Ho_b.conj().T @ Ho_b + 10.0 * R_clut_b + 20.0 * R_u0_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
        W_dark = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
        W_dark = W_dark / np.sqrt(np.real(np.trace(W_dark @ W_dark.conj().T))) * np.sqrt(0.55 * P_tot)
        M_par = 20.0 * R_other + sigma2_cu * np.eye(Nt)
        w_par = np.linalg.solve(M_par, H_sp_dom[0].conj() + 0.6 * a_t + 0.8 * a_d)
        w_par = w_par / np.linalg.norm(w_par) * np.sqrt(0.45 * P_tot)
        best_W = np.column_stack([w_par, W_dark])
    return best_W


def _worker_e(args):
    g_seed, spread_deg, perms, inv_perms, pilot_idx, pilot_vals = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_eca = 16, 4, 256, 8
    N_data = N - len(pilot_idx)
    L_info = 3 * N_data - 2
    P_tot = 1.0
    sigma2_cu = 10.0 ** (-19.0 / 10.0)
    gamma_req_lin = 10.0 ** (14.0 / 10.0)
    snr_dir_scale = 10.0 ** (14.5 / 10.0)
    cnr_cluster_iso = 10.0 ** (35.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (16.0 / 10.0)) / N
    M_mod, c1 = build_mod_matrix(N, "AFDM")
    data_mask = np.ones(N, dtype=bool); data_mask[pilot_idx] = False

    th_us = [rng.uniform(-46.0, -34.0), rng.uniform(-16.0, -5.0), rng.uniform(7.0, 18.0), rng.uniform(35.0, 47.0)]
    th_d, th_t = rng.uniform(-26.0, -20.0), rng.uniform(21.0, 29.0)
    clut_centers = [th_us[0] - 2.0, th_us[0] + 2.0, rng.uniform(55.0, 65.0)]

    ue_H_td, R_ue_list, H_sp_dom = [], [], np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate(th_us):
        pw = np.array([0.65, 0.22, 0.13])
        dk = [0, int(rng.integers(1, 4)), int(rng.integers(4, 7))]
        fk = [float(rng.uniform(-2.2, 2.2)) for _ in range(3)]
        ak = [thu, thu + float(rng.uniform(-3.0, 3.0)), thu + float(rng.uniform(-5.0, 5.0))]
        gk = [np.sqrt(w / 2.0) * (rng.normal() + 1j * rng.normal()) for w in pw]
        nk = np.sqrt(sum(np.abs(g) ** 2 for g in gk) + 1e-12)
        gk = [g / nk for g in gk]
        avk = [ula_steer(Nt, a).conj() * np.sqrt(Nt) for a in ak]
        R_uk = sum((np.abs(g) ** 2) * np.outer(av.conj(), av) for g, av in zip(gk, avk))
        R_ue_list.append(R_uk)
        ev, evec = np.linalg.eigh(R_uk)
        H_sp_dom[k] = (evec[:, -1] * np.sqrt(max(ev[-1], 1e-9))).conj()
        ue_H_td.append(([dd_channel_matrix_td(N, c1, [dk[p]], [fk[p]], [gk[p]]) for p in range(3)], avk))

    a_t, a_d = ula_steer(Nt, th_t) * np.sqrt(Nt), ula_steer(Nt, th_d) * np.sqrt(Nt)
    N_sub = 15 if spread_deg > 0 else 1
    R_clut = np.zeros((Nt, Nt), dtype=np.complex128)
    H_clut_td = np.zeros((L_eca, Nt), dtype=np.complex128)
    for tc in clut_centers:
        db = int(rng.integers(1, 6))
        ps = (cnr_cluster_iso / N_sub) / Nt
        angs = [tc] if N_sub == 1 else (tc + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub))
        for ang in angs:
            asub = ula_steer(Nt, ang) * np.sqrt(Nt)
            R_clut += ps * np.outer(asub, asub.conj())
            gsub = np.sqrt(ps / 2.0) * (rng.normal() + 1j * rng.normal())
            H_clut_td[int(np.clip(db + rng.choice([0, 0, 1]), 1, L_eca - 2))] += gsub * asub.conj()

    # Compare RangLiu26/MMSE vs QuotientWhitened!
    M_rl = sum(R_ue_list) + (C * sigma2_cu / P_tot) * np.eye(Nt)
    W_rl = np.linalg.solve(M_rl, H_sp_dom.conj().T)
    W_rl = W_rl / np.sqrt(np.real(np.trace(W_rl @ W_rl.conj().T))) * np.sqrt(0.82 * P_tot)
    W_rl[:, 0] += np.sqrt(0.18 * P_tot) * (a_t / np.linalg.norm(a_t))
    W_rl *= np.sqrt(P_tot / np.real(np.trace(W_rl @ W_rl.conj().T)))

    W_qw = design_quotient_whitened(R_ue_list, H_sp_dom, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale)
    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))

    res = {a: {"h0": [], "h1_s": [], "h1_w": [], "fer": [], "sr": []} for a in ["RangLiu_MMSE", "QuotWhitened+DMR", "ActiveOracle"]}
    for pk, Warm in [("RangLiu_MMSE", W_rl), ("QuotWhitened+DMR", W_qw)]:
        eqs, sr_s = [], 0.0
        for k in range(C):
            pl, avk = ue_H_td[k]
            Hkj = [M_mod @ sum(pl[p] * complex(avk[p] @ Warm[:, j]) for p in range(3)) @ M_mod.conj().T for j in range(C)]
            Sig = sigma2_cu * np.eye(N, dtype=np.complex128) + sum(Hkj[j] @ Hkj[j].conj().T for j in range(C) if j != k)
            Hkd = Hkj[k][:, data_mask]
            Wl = np.linalg.solve(Sig + Hkd @ Hkd.conj().T, Hkd)
            gd = np.real(np.sum(Wl.conj() * Hkd, axis=0))
            sr_s += float(np.mean(np.log2(1.0 / np.maximum(1.0 - gd, 1e-6))))
            eqs.append((Hkj, Wl, gd))

        for _ in range(3):
            ib = rng.integers(0, 2, size=(C, L_info))
            Ds = np.zeros((C, N), dtype=np.complex128)
            for k in range(C):
                Ds[k, pilot_idx] = pilot_vals[k]
                Ds[k, data_mask] = gray_16qam_mod(conv_encode_r34(ib[k])[perms[k]])
            Std = Ds @ M_mod.conj()
            nsym = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))
            errs = 0
            for k in range(C):
                Hkj, Wl, gd = eqs[k]
                zk = sum(Hkj[j] @ Ds[j] for j in range(C)) + nsym[k] - Hkj[k][:, pilot_idx] @ pilot_vals[k]
                dh = (Wl.conj().T @ zk) / np.maximum(gd, 1e-6)
                du, _ = bcjr_decode_r34(gray_16qam_llr(dh, np.maximum((1.0 - gd) / np.maximum(gd, 1e-6), 1e-4))[inv_perms[k]])
                if np.any(du != ib[k]):
                    errs += 1
            res[pk]["fer"].append(errs / C); res[pk]["sr"].append(sr_s)

            X = Warm @ Std
            y_ref = alpha_d * (a_d.conj() @ X) + (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
            y_clut = sum(np.roll(H_clut_td[dt] @ X, dt) for dt in range(L_eca) if np.any(H_clut_td[dt] != 0))
            st_sig = a_t.conj() @ X
            lt = int(rng.integers(2, 6)); nut = float(rng.uniform(4.0, 12.0)) * rng.choice([-1.0, 1.0])
            nubin = int(np.round(nut)) % N
            ytar = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal()) * np.exp(1j * 2 * np.pi * nut * np.arange(N) / N) * np.roll(st_sig, lt)
            ns0 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
            ns1 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)

            # Hard re-encoded DMR on Stream 0!
            z_sym = M_mod @ y_ref
            zp = z_sym[pilot_idx]
            g0h = np.vdot(pilot_vals[0], zp) / np.real(np.vdot(pilot_vals[0], pilot_vals[0]))
            s2h = max(float(np.mean(np.abs(zp - g0h * pilot_vals[0]) ** 2)), 1e-4)
            hu0, post0 = bcjr_decode_r34(gray_16qam_llr(z_sym[data_mask] / (g0h + 1e-12), s2h / (np.abs(g0h) ** 2 + 1e-12))[inv_perms[0]])
            if float(np.mean(np.abs(post0))) > 4.0:
                d0h = np.zeros(N, dtype=np.complex128)
                d0h[pilot_idx] = pilot_vals[0]
                # Exact DMR re-encoding!
                d0h[data_mask] = gray_16qam_mod(conv_encode_r34(hu0)[perms[0]])
                x0h = M_mod.conj().T @ d0h
                B_e = np.column_stack([np.roll(x0h, dl) for dl in range(L_eca)])
                ref_u = g0h * x0h
            else:
                B_e = np.column_stack([np.roll(y_ref, dl) for dl in range(L_eca)])
                ref_u = y_ref
            Qe, _ = np.linalg.qr(B_e, mode="reduced")
            nrm = float(np.real(np.vdot(ref_u, ref_u))) + 1e-12
            for hyp, ys in [(0, y_clut + ns0), (1, y_clut + ytar + ns1)]:
                yr = ys - Qe @ (Qe.conj().T @ ys)
                rd = np.zeros((L_eca - 1, N))
                for idd, dl in enumerate(range(1, L_eca)):
                    rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(yr * np.conj(np.roll(ref_u, dl)))) ** 2) / nrm)[2:N - 1]
                nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
                di, fi = divmod(int(np.argmax(nm)), N)
                if hyp == 0:
                    res[pk]["h0"].append(float(nm[di, fi]))
                else:
                    res[pk]["h1_s"].append(float(nm[di, fi]))
                    res[pk]["h1_w"].append((abs(di + 1 - lt) <= 1) and (min(abs(fi - nubin), N - abs(fi - nubin)) <= 1))

            if pk == "QuotWhitened+DMR":
                res["ActiveOracle"]["fer"].append(errs / C); res["ActiveOracle"]["sr"].append(sr_s)
                Ba = np.vstack([np.roll(X, dl, axis=1) for dl in range(L_eca)]).T
                Qa, _ = np.linalg.qr(Ba, mode="reduced")
                nt = float(np.real(np.vdot(st_sig, st_sig))) + 1e-12
                for hyp, ys in [(0, y_clut + ns0), (1, y_clut + ytar + ns1)]:
                    yr = ys - Qa @ (Qa.conj().T @ ys)
                    rd = np.zeros((L_eca - 1, N))
                    for idd, dl in enumerate(range(1, L_eca)):
                        rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(yr * np.conj(np.roll(st_sig, dl)))) ** 2) / nt)[2:N - 1]
                    nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
                    di, fi = divmod(int(np.argmax(nm)), N)
                    if hyp == 0:
                        res["ActiveOracle"]["h0"].append(float(nm[di, fi]))
                    else:
                        res["ActiveOracle"]["h1_s"].append(float(nm[di, fi]))
                        res["ActiveOracle"]["h1_w"].append((abs(di + 1 - lt) <= 1) and (min(abs(fi - nubin), N - abs(fi - nubin)) <= 1))
    return res


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(777)
    C, N, Np = 4, 256, 24
    pidx = np.linspace(0, N - 1, Np, endpoint=False, dtype=int)
    pvals = np.exp(1j * 2 * np.pi * rng.uniform(size=(C, Np)))
    perms = np.array([rng.permutation(4 * (N - Np)) for _ in range(C)])
    inv_p = np.argsort(perms, axis=1)
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for sp in [0.0, 1.0, 2.5]:
            cal = list(ex.map(_worker_e, [(60000 + int(sp * 100) + g, sp, perms, inv_p, pidx, pvals) for g in range(48)]))
            tes = list(ex.map(_worker_e, [(70000 + int(sp * 100) + g, sp, perms, inv_p, pidx, pvals) for g in range(48)]))
            print(f"\n=== Probe d2e Truth Check (Nt=16, C=4, 3-path DD UEs) | Clutter Spread = {sp:.1f} deg ===", flush=True)
            for a in ["RangLiu_MMSE", "QuotWhitened+DMR", "ActiveOracle"]:
                h0c = np.sort(np.concatenate([r[a]["h0"] for r in cal]))
                thr = float(h0c[min(int(np.ceil(0.99 * (len(h0c) + 1))) - 1, len(h0c) - 1)])
                h0t = np.concatenate([r[a]["h0"] for r in tes])
                h1s = np.concatenate([r[a]["h1_s"] for r in tes])
                h1w = np.concatenate([r[a]["h1_w"] for r in tes])
                fer = np.concatenate([r[a]["fer"] for r in tes])
                sr = np.concatenate([r[a]["sr"] for r in tes])
                print(
                    f"  {a:18s}: Pd_win = {100*np.mean((h1s > thr) & h1w):5.1f}% (Pfa={np.mean(h0t > thr):.3f}) | "
                    f"DD UE-FER = {np.mean(fer):.4f} | SumRate = {np.mean(sr):5.2f}",
                    flush=True,
                )
    print(f"\nElapsed: {time.time() - t0:.2f} s", flush=True)
