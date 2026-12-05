import time
import sys
import numpy as np

sys.path.insert(0, "00_Inbox/AFDM-channel-estimation/ideas/r22/probes")
import p4c_blind_marginal_weyl_irc as p4c
import p4d_coded_fer_db_gap as p4d

t0 = time.time()
N = p4d.N
Nr = p4d.Nr
l_max = p4d.l_max
nu_max = p4d.nu_max
n_idx = p4d.n_idx


def fast_exact_blind_weyl(y_rem, H1_d, var_d, sig2_true, mse_h1=0.02, K_cand=4):
    L_virt = N + 2 * l_max
    sig_eff = max(sig2_true + mse_h1, 1e-4)
    sv = np.sqrt(np.maximum(var_d, 0.0))
    Ad = H1_d * sv[None, :]
    Kd = sig_eff * np.eye(Ad.shape[1]) + Ad.conj().T @ Ad
    B_inv = (np.eye(2 * N, dtype=complex) - Ad @ np.linalg.solve(Kd, Ad.conj().T)) / sig_eff
    B_inv = 0.5 * (B_inv + B_inv.conj().T)
    B_inv_y = B_inv @ y_rem
    quad_base = float(np.real(np.vdot(y_rem, B_inv_y)))
    B_blocks = [[B_inv[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] for r2 in range(2)] for r1 in range(2)]
    by_b = [B_inv_y[:N], B_inv_y[N:]]

    def build_H2(plist):
        H0 = np.zeros((N, L_virt), dtype=complex)
        H1m = np.zeros((N, L_virt), dtype=complex)
        for lr, nur, gv in plist:
            c = n_idx + 2 * l_max - lr
            dp = np.exp(-1j * 2.0 * np.pi * nur * n_idx / N)
            H0[n_idx, c] += gv[0] * dp
            H1m[n_idx, c] += gv[1] * dp
        return np.vstack([H0, H1m])

    def nll(plist):
        Hm = build_H2(plist)
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ (B_inv @ Hm)
        Ls = np.linalg.cholesky(0.5 * (S + S.conj().T))
        v = np.linalg.solve(Ls, Hm.conj().T @ B_inv_y)
        return 2.0 * float(np.sum(np.log(np.real(np.diag(Ls))))) + quad_base - float(np.real(np.vdot(v, v)))

    def em_ref(plist, n_it=3):
        pc = list(plist)
        for _ in range(n_it):
            Hm = build_H2(pc)
            BH = B_inv @ Hm
            S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
            S_inv = np.linalg.inv(0.5 * (S + S.conj().T))
            mu_s = S_inv @ (Hm.conj().T @ B_inv_y)
            Kp = len(pc)
            cp = [n_idx + 2 * l_max - p[0] for p in pc]
            dp = [np.exp(-1j * 2.0 * np.pi * p[1] * n_idx / N) for p in pc]
            Mg = np.zeros((2 * Kp, 2 * Kp), dtype=complex)
            Rg = np.zeros(2 * Kp, dtype=complex)
            for q1 in range(Kp):
                um1 = dp[q1] * mu_s[cp[q1]]
                Rg[2 * q1] = np.vdot(um1, by_b[0])
                Rg[2 * q1 + 1] = np.vdot(um1, by_b[1])
                for q2 in range(Kp):
                    Es = np.outer(mu_s[cp[q2]], np.conj(mu_s[cp[q1]])) + S_inv[np.ix_(cp[q2], cp[q1])]
                    WT = ((dp[q2][:, None] * Es) * np.conj(dp[q1])[None, :]).T
                    for r1 in range(2):
                        for r2 in range(2):
                            Mg[2 * q1 + r1, 2 * q2 + r2] = np.sum(B_blocks[r1][r2] * WT)
            gs = np.linalg.solve(Mg + 1e-5 * np.eye(2 * Kp), Rg)
            pc = [(pc[q][0], pc[q][1], np.array([gs[2 * q], gs[2 * q + 1]])) for q in range(Kp)]
            Hm2 = build_H2(pc)
            w_tot = B_inv_y - (B_inv @ Hm2) @ mu_s
            for q in range(1, Kp):
                lq, nuq, gq = pc[q]
                cq = cp[q]
                uqv = np.concatenate([gq[0] * dp[q] * mu_s[cq], gq[1] * dp[q] * mu_s[cq]])
                wno = w_tot + B_inv @ uqv
                cn = (np.conj(gq[0]) * wno[:N] + np.conj(gq[1]) * wno[N:]) * np.conj(mu_s[cq])
                fl = np.linspace(nuq - 0.10, nuq + 0.10, 11)
                scf = np.real(np.exp(+1j * 2.0 * np.pi * fl[:, None] * n_idx[None, :] / N) @ cn)
                pc[q] = (lq, float(fl[int(np.argmax(scf))]), gq)
        return pc

    frac_keep = max(float(np.real(np.trace(B_inv)) * sig_eff) / (2.0 * N), 0.25)
    zp = np.vstack([sig_eff * by_b[0], sig_eff * by_b[1]])
    R0 = (zp @ zp.conj().T) / (N * frac_keep)
    ev0, U0 = np.linalg.eigh(R0)
    tot_p = max(float(np.sum(np.maximum(ev0, 0.0))), 1e-2)
    paths = em_ref([(l_max, 0.0, U0[:, -1] * np.sqrt(max(ev0[-1], 1e-2)))], n_it=2)

    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 49)
    # Wait: check sign of E_dnu!
    # In build_H2, row n has g * exp(-j 2pi nu_r n/N) * s[col[n]].
    # Derivative of H2 s wrt g* has inner product sum_n conj(exp(-j 2pi nu_r n/N) s[col[n]]) * w_res[n]
    # = sum_n exp(+j 2pi nu_r n/N) * conj(s[col[n]]) * w_res[n]! YES, +1j!
    E_dnu = np.exp(+1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)

    cur_nll = nll(paths)
    for _ in range(1, K_cand):
        Hm = build_H2(paths)
        BH = B_inv @ Hm
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
        mu_s = np.linalg.solve(0.5 * (S + S.conj().T), Hm.conj().T @ B_inv_y)
        w_res = B_inv_y - BH @ mu_s
        w0, w1 = w_res[:N], w_res[N:]
        cand_list = []
        for l_r in range(0, 2 * l_max + 1):
            col = n_idx + 2 * l_max - l_r
            ssh = np.conj(mu_s[col])
            c0 = E_dnu @ (w0 * ssh)
            c1v = E_dnu @ (w1 * ssh)
            sc = np.abs(c0) ** 2 + np.abs(c1v) ** 2
            for lp_ex, nup_ex, _ in paths:
                if lp_ex == l_r:
                    sc[np.abs(dnu_grid - nup_ex) < 0.25] = -1.0
            idx = int(np.argmax(sc))
            gv = np.array([c0[idx], c1v[idx]])
            gv = 0.4 * np.sqrt(tot_p) * gv / max(np.linalg.norm(gv), 1e-12)
            cand_list.append((float(sc[idx]), (l_r, float(dnu_grid[idx]), gv)))
        cand_list.sort(key=lambda x: -x[0])
        best_try = (cur_nll, None)
        for _, cand in cand_list[:2]:
            pc_try = em_ref(paths + [cand], n_it=2)
            v_try = nll(pc_try)
            if v_try < best_try[0]:
                best_try = (v_try, pc_try)
        if best_try[1] is not None and best_try[0] < cur_nll - 1.8:
            paths = best_try[1]
            cur_nll = best_try[0]
        else:
            break
    paths = em_ref(paths, n_it=3)
    Hm = build_H2(paths)
    return Hm @ Hm.conj().T + sig2_true * np.eye(2 * N)


if __name__ == "__main__":
    P_des = 10.0 ** 1.5
    sig2 = 1.0 / P_des
    Pint = 10.0 ** 1.5 / P_des
    Ep = 0.15 * p4d.N
    Ed = (0.85 * p4d.N) / p4d.Nd
    g_gp, g_bw, g_st = [], [], []
    for fr in range(8):
        H1_t = p4c.make_desired_channel(np.random.default_rng(1000 + fr))
        H2_lin, z_int = p4c.make_async_interferer(np.random.default_rng(2000 + fr), Pint)
        rw = np.random.default_rng(3000 + fr)
        wt = [np.sqrt(sig2 / 2) * (rw.standard_normal(N) + 1j * rw.standard_normal(N)) for _ in range(2)]
        sidx = np.random.default_rng(4000 + fr).integers(0, 16, size=p4d.Nd)
        x1 = np.zeros(N, dtype=complex)
        x1[p4d.pilot_pos] = np.sqrt(Ep)
        x1[p4d.data_idx] = np.sqrt(Ed) * p4d.QAM16[sidx]
        yt = [H1_t[r] @ (p4d.AH_mat @ x1) + z_int[r] + wt[r] for r in range(2)]
        yst = np.concatenate(yt)
        p_af = np.zeros(N, dtype=complex)
        p_af[p4d.pilot_pos] = np.sqrt(Ep)
        sp = p4d.AH_mat @ p_af

        H2_full = np.vstack(H2_lin)
        Cz_true = Pint * (H2_full @ H2_full.conj().T) + sig2 * np.eye(2 * N)
        H1_gp = p4c.nomp_pilot_window_whitened(yst, Cz_true, p_af)
        res_gp = np.concatenate([yt[r] - H1_gp[r] @ sp for r in range(2)])
        H1d_gp = np.vstack([H1_gp[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed) for r in range(2)])
        _, _, ggp, _ = p4c.soft_qam_step(H1d_gp, res_gp, Cz_true + 0.01 * np.eye(2 * N), np.zeros(p4d.Nd, dtype=complex), np.ones(p4d.Nd), sidx)
        g_gp.append(ggp)

        y_af_r = [p4d.A_mat @ yt[r] for r in range(2)]
        Yg_op = np.vstack([y_af_r[0][p4d.obs_p_af], y_af_r[1][p4d.obs_p_af]])
        quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:20]
        R_sp0 = 2.06 * (Yg_op[:, quiet] @ Yg_op[:, quiet].conj().T) / 20 + sig2 * np.eye(2)
        H1_w = p4c.nomp_pilot_window_whitened(yst, np.kron(R_sp0, np.eye(N)), p_af)
        for pre in range(2):
            res_0 = np.concatenate([yt[r] - H1_w[r] @ sp for r in range(2)])
            H1d_0 = np.vstack([H1_w[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed) for r in range(2)])
            Cz_w = fast_exact_blind_weyl(res_0, H1d_0, np.ones(p4d.Nd), sig2, mse_h1=0.03 if pre == 0 else 0.01)
            H1_w = p4c.nomp_pilot_window_whitened(yst, Cz_w, p_af)
        res_w = np.concatenate([yt[r] - H1_w[r] @ sp for r in range(2)])
        H1d_w = np.vstack([H1_w[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed) for r in range(2)])
        _, _, gbw, _ = p4c.soft_qam_step(H1d_w, res_w, Cz_w + 0.01 * np.eye(2 * N), np.zeros(p4d.Nd, dtype=complex), np.ones(p4d.Nd), sidx)
        g_bw.append(gbw)

        _, _, gst, _ = p4c.soft_qam_step(H1d_0, res_0, np.kron(R_sp0, np.eye(N)) + 0.01 * np.eye(2 * N), np.zeros(p4d.Nd, dtype=complex), np.ones(p4d.Nd), sidx)
        g_st.append(gst)

    print(f"8-frame Iter-0 GMI: GivenPrior={np.mean(g_gp):.3f} | BlindWeyl_Exact={np.mean(g_bw):.3f} (gap={np.mean(g_gp)-np.mean(g_bw):.3f}) | SpatialIRC={np.mean(g_st):.3f} | Elapsed={time.time()-t0:.1f}s")
