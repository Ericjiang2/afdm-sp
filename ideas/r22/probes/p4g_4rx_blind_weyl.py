import time
import numpy as np

t0 = time.time()

# Probe P4g: 3GPP Standard 4Rx Terminal (Nr = 4) under Uncoordinated Multipath Doubly-Dispersive Interferer (P2 = 5 > Nr = 4!)
# Check exact GATES §4 `去先验` gap:
#   - Spatial rank of interferer = min(P2, Nr) = 4 (FULL RANK in C^4 -> Spatial IRC, PRB-Freq IRC, and ST-FIR IRC all lose spatial nullspace!)
#   - BEM rank of interferer = Q_bem * N = 5 * N > 4 * N (BEM subspace also has ZERO left nullspace!)
#   - True Weyl rank of interferer = N + l_max in C^{4N}, and joint (Desired Data + Interferer) rank = 0.75*N + N = 1.75*N << 4*N,
#     leaving 2.25*N CLEAN BLIND DIMENSIONS BEFORE ANY DECODING!

N = 192  # fast <10s probe!
Nr = 4
P1 = 4
P2 = 5
l_max = 4
nu_max = 1.8
C_af = 7
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
Q_guard = C_af * l_max + 4  # 32

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

pilot_pos = 32
guard_mask = np.zeros(N, dtype=bool)
guard_mask[: 2 * Q_guard + 1] = True  # 65/192 (or 65/512 = 12.7% at N=512)
obs_p_af = np.arange(2, 35)           # 33 data-free bins
data_idx = np.where(~guard_mask)[0]
Nd = len(data_idx)

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


def make_desired_nr(rng):
    delays = rng.choice(np.arange(l_max + 1), size=P1, replace=False)
    delays.sort()
    delays[0] = 0
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P1)
    dopplers = nu_max * np.cos(angles)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P1) + 1j * rng.standard_normal(P1))
    H_t = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        src = (n_idx - l_i) % N
        cpp = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        # Rich local scattering around 4-antenna vehicle/UE (independent or ULA Rayleigh/Rician spatial signatures)
        for r in range(Nr):
            steer = np.exp(1j * np.pi * r * np.sin(th_i))
            H_t[r][n_idx, src] += g_i * steer * cpp * dop
    return H_t


def make_interferer_nr(rng, P_int):
    L_in = N + l_max
    delays = rng.choice(np.arange(l_max + 1), size=P2, replace=False)
    delays.sort()
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P2)
    cfo = rng.uniform(-1.5, 1.5)
    dopplers = cfo + nu_max * np.cos(angles)
    pdp = np.exp(-0.12 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P2) + 1j * rng.standard_normal(P2))
    H2_lin = [np.zeros((N, L_in), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        col = n_idx + l_max - l_i
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        # Include realistic per-scatterer angular spread / polarization so spatial covariance across P2=5 rays is full 4x4 rank!
        vec_r = np.array([np.exp(1j * np.pi * r * np.sin(th_i)) for r in range(Nr)]) + 0.25 * (
            rng.standard_normal(Nr) + 1j * rng.standard_normal(Nr)
        )
        vec_r /= np.linalg.norm(vec_r) / np.sqrt(Nr)
        for r in range(Nr):
            H2_lin[r][n_idx, col] += g_i * vec_r[r] * dop
    s2 = np.sqrt(P_int) * QAM16[rng.integers(0, 16, size=L_in)]
    z_t = [H2_lin[r] @ s2 for r in range(Nr)]
    return H2_lin, z_t


A_op = A_mat[obs_p_af, :]
Mp = len(obs_p_af)
P_op_Nr = np.kron(np.eye(Nr), A_op)


def nomp_pilot_nr(y_st, Cz_full, pilot_af, max_paths=6):
    y_op = P_op_Nr @ y_st
    C_op = P_op_Nr @ Cz_full @ P_op_Nr.conj().T + 1e-6 * np.eye(Nr * Mp)
    C_op_inv = np.linalg.inv(0.5 * (C_op + C_op.conj().T))
    s_p = AH_mat @ pilot_af
    nu_grid = np.linspace(-nu_max - 0.25, nu_max + 0.25, 37)

    def atom_1d(l_c, nu_c):
        src = (n_idx - l_c) % N
        cpp = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_c))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nu_c * n_idx / N)
        return A_op @ (cpp * dop * s_p[src])

    # Average Nr x Nr inverse block for fast coarse scan, then exact Nr x Nr GLRT on top candidates!
    C_avg = np.zeros((Nr, Nr), dtype=complex)
    for r1 in range(Nr):
        for r2 in range(Nr):
            C_avg[r1, r2] = np.trace(C_op_inv[r1 * Mp : (r1 + 1) * Mp, r2 * Mp : (r2 + 1) * Mp]) / Mp
    C_avg_inv = np.linalg.inv(0.5 * (C_avg + C_avg.conj().T) + 1e-6 * np.eye(Nr))

    U_dict = np.zeros(((l_max + 1) * len(nu_grid), Mp), dtype=complex)
    idx_map = []
    k_ptr = 0
    for l_c in range(l_max + 1):
        for nu_c in nu_grid:
            U_dict[k_ptr] = atom_1d(l_c, float(nu_c))
            idx_map.append((l_c, float(nu_c)))
            k_ptr += 1
    nrm2_dict = np.sum(np.abs(U_dict) ** 2, axis=1)

    r_op = y_op.copy()
    est_paths = []
    for _ in range(max_paths):
        v_w = C_op_inv @ r_op
        V_r = v_w.reshape(Nr, Mp)
        Rhs_all = U_dict.conj() @ V_r.T  # (L*G, Nr)
        sc = np.real(np.sum(np.conj(Rhs_all) * (Rhs_all @ C_avg_inv.T), axis=1)) / np.maximum(nrm2_dict, 1e-12)
        top_idx = int(np.argmax(sc))
        best_l, best_nu = idx_map[top_idx]

        # Exact Nr x Nr GLRT fine search on nu
        best_val = -1.0
        for nu_f in np.linspace(best_nu - 0.08, best_nu + 0.08, 13):
            u = atom_1d(best_l, float(nu_f))
            U_nr = np.kron(np.eye(Nr), u[:, None])  # (Nr*Mp, Nr)
            CU = C_op_inv @ U_nr
            val = float(np.real((CU.conj().T @ r_op).conj().T @ np.linalg.solve(U_nr.conj().T @ CU + 1e-8 * np.eye(Nr), CU.conj().T @ r_op)))
            if val > best_val:
                best_val = val
                best_nu = float(nu_f)

        if best_val < 12.5 and len(est_paths) >= 1:  # Chi2_{2*Nr=8}/2 99.5% quantile ~ 11.0
            break
        est_paths.append((best_l, best_nu))
        B_mat = np.hstack([np.kron(np.eye(Nr), atom_1d(lp, nup)[:, None]) for lp, nup in est_paths])
        CB = C_op_inv @ B_mat
        g_hat = np.linalg.solve(B_mat.conj().T @ CB + 1e-4 * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)
        r_op = y_op - B_mat @ g_hat

    B_mat = np.hstack([np.kron(np.eye(Nr), atom_1d(lp, nup)[:, None]) for lp, nup in est_paths])
    CB = C_op_inv @ B_mat
    g_hat = np.linalg.solve(B_mat.conj().T @ CB + len(est_paths) * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)
    H1_hat = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for ip, (lp, nup) in enumerate(est_paths):
        src = (n_idx - lp) % N
        cpp = np.where(n_idx < lp, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - lp))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nup * n_idx / N)
        for r in range(Nr):
            H1_hat[r][n_idx, src] += g_hat[Nr * ip + r] * cpp * dop
    return H1_hat


def blind_weyl_nr(y_rem, H1_d, var_d, sig2_true, mse_h1=0.02, K_cand=6):
    L_virt = N + 2 * l_max
    sig_eff = max(sig2_true + mse_h1, 1e-4)
    sv = np.sqrt(np.maximum(var_d, 0.0))
    Ad = H1_d * sv[None, :]
    Kd = sig_eff * np.eye(Ad.shape[1]) + Ad.conj().T @ Ad
    B_inv = (np.eye(Nr * N, dtype=complex) - Ad @ np.linalg.solve(Kd, Ad.conj().T)) / sig_eff
    B_inv = 0.5 * (B_inv + B_inv.conj().T)
    B_inv_y = B_inv @ y_rem
    quad_base = float(np.real(np.vdot(y_rem, B_inv_y)))
    B_blocks = [[B_inv[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] for r2 in range(Nr)] for r1 in range(Nr)]
    by_b = [B_inv_y[r * N : (r + 1) * N] for r in range(Nr)]

    def build_H2(plist):
        Hs = [np.zeros((N, L_virt), dtype=complex) for _ in range(Nr)]
        for lr, nur, gv in plist:
            c = n_idx + 2 * l_max - lr
            dp = np.exp(-1j * 2.0 * np.pi * nur * n_idx / N)
            for r in range(Nr):
                Hs[r][n_idx, c] += gv[r] * dp
        return np.vstack(Hs)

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
            Mg = np.zeros((Nr * Kp, Nr * Kp), dtype=complex)
            Rg = np.zeros(Nr * Kp, dtype=complex)
            for q1 in range(Kp):
                um1 = dp[q1] * mu_s[cp[q1]]
                for r1 in range(Nr):
                    Rg[Nr * q1 + r1] = np.vdot(um1, by_b[r1])
                for q2 in range(Kp):
                    Es = np.outer(mu_s[cp[q2]], np.conj(mu_s[cp[q1]])) + S_inv[np.ix_(cp[q2], cp[q1])]
                    WT = ((dp[q2][:, None] * Es) * np.conj(dp[q1])[None, :]).T
                    for r1 in range(Nr):
                        for r2 in range(Nr):
                            Mg[Nr * q1 + r1, Nr * q2 + r2] = np.sum(B_blocks[r1][r2] * WT)
            gs = np.linalg.solve(Mg + 1e-5 * np.eye(Nr * Kp), Rg)
            pc = [(pc[q][0], pc[q][1], gs[Nr * q : Nr * (q + 1)]) for q in range(Kp)]
            Hm2 = build_H2(pc)
            w_tot = B_inv_y - (B_inv @ Hm2) @ mu_s
            for q in range(1, Kp):
                lq, nuq, gq = pc[q]
                cq = cp[q]
                uqv = np.concatenate([gq[r] * dp[q] * mu_s[cq] for r in range(Nr)])
                wno = w_tot + B_inv @ uqv
                cn = sum(np.conj(gq[r]) * wno[r * N : (r + 1) * N] for r in range(Nr)) * np.conj(mu_s[cq])
                fl = np.linspace(nuq - 0.10, nuq + 0.10, 11)
                scf = np.real(np.exp(+1j * 2.0 * np.pi * fl[:, None] * n_idx[None, :] / N) @ cn)
                pc[q] = (lq, float(fl[int(np.argmax(scf))]), gq)
        return pc

    frac_keep = max(float(np.real(np.trace(B_inv)) * sig_eff) / (Nr * N), 0.25)
    Zp = np.vstack([sig_eff * by_b[r] for r in range(Nr)])
    R0 = (Zp @ Zp.conj().T) / (N * frac_keep)
    ev0, U0 = np.linalg.eigh(R0)
    tot_p = max(float(np.sum(np.maximum(ev0, 0.0))), 1e-2)
    # Conservative initial amplitude on path 0 so remaining paths stay clearly visible in mu_s & w_res!
    g0 = U0[:, -1] * np.sqrt(0.4 * max(ev0[-1], 1e-2))
    paths = [(l_max, 0.0, g0)]
    cur_nll = nll(paths)

    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 45)
    E_dnu = np.exp(+1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)

    for _ in range(1, K_cand):
        Hm = build_H2(paths)
        BH = B_inv @ Hm
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
        mu_s = np.linalg.solve(0.5 * (S + S.conj().T), Hm.conj().T @ B_inv_y)
        w_res = B_inv_y - BH @ mu_s
        ws = [w_res[r * N : (r + 1) * N] for r in range(Nr)]

        cand_list = []
        for l_r in range(0, 2 * l_max + 1):
            col = n_idx + 2 * l_max - l_r
            ssh = np.conj(mu_s[col])
            cs = [E_dnu @ (ws[r] * ssh) for r in range(Nr)]  # each (G,)
            sc = sum(np.abs(c) ** 2 for c in cs)
            for lp_ex, nup_ex, _ in paths:
                if lp_ex == l_r:
                    sc[np.abs(dnu_grid - nup_ex) < 0.25] = -1.0
            idx = int(np.argmax(sc))
            gv = np.array([cs[r][idx] for r in range(Nr)])
            gv = 0.35 * np.sqrt(tot_p) * gv / max(np.linalg.norm(gv), 1e-12)
            cand_list.append((float(sc[idx]), (l_r, float(dnu_grid[idx]), gv)))
        cand_list.sort(key=lambda x: -x[0])
        best_try = (cur_nll, None)
        for _, cand in cand_list[:2]:
            pc_try = em_ref(paths + [cand], n_it=2)
            v_try = nll(pc_try)
            if v_try < best_try[0]:
                best_try = (v_try, pc_try)
        if best_try[1] is not None and best_try[0] < cur_nll - 3.0:
            paths = best_try[1]
            cur_nll = best_try[0]
        else:
            break

    paths = em_ref(paths, n_it=4)
    Hm = build_H2(paths)
    return Hm @ Hm.conj().T + sig2_true * np.eye(Nr * N)


def eval_gmi_nr(H1_d, res_p, Cz, sym_idx):
    Cz_inv = np.linalg.inv(0.5 * (Cz + Cz.conj().T))
    CH = Cz_inv @ H1_d
    G = H1_d.conj().T @ CH
    post_cov = np.linalg.inv(np.eye(Nd) + 0.5 * (G + G.conj().T))
    post_mean = post_cov @ (CH.conj().T @ res_p)
    dp_v = np.real(np.diag(post_cov))
    v_ext = np.maximum(dp_v / np.maximum(1.0 - dp_v, 1e-6), 1e-5)
    z_ext = post_mean / np.maximum(1.0 - dp_v, 1e-6)
    d2 = np.abs(z_ext[:, None] - QAM16[None, :]) ** 2 / v_ext[:, None]
    d2 -= np.min(d2, axis=1, keepdims=True)
    prob = np.exp(-d2)
    prob /= np.sum(prob, axis=1, keepdims=True)
    tb = BITS16[sym_idx]
    gmi = 0.0
    for b in range(4):
        p1 = np.clip(np.sum(prob[:, BITS16[:, b] == 1], axis=1), 1e-12, 1.0 - 1e-12)
        llr = np.log((1.0 - p1) / p1)
        sign = np.where(tb[:, b] == 0, 1.0, -1.0)
        gmi += max(0.0, 1.0 - float(np.mean(np.log2(1.0 + np.exp(np.clip(-sign * llr, -40.0, 40.0))))))
    return gmi, float(np.mean(np.argmax(prob, axis=1) != sym_idx))


if __name__ == "__main__":
    # Fixed INR = 15 dB, test SIR = -3 dB (SNR = 12 dB) and SIR = 0 dB (SNR = 15 dB)!
    for snr_db in [10.0, 13.0]:
        P_des = 10.0 ** (snr_db / 10.0)
        sig2 = 1.0 / P_des
        Pint = (10.0 ** 1.5) / P_des
        Ep = 0.15 * N
        Ed = (0.85 * N) / Nd

        res = {k: [] for k in ["GivenPrior_H2", "BlindWeyl_Nr4", "Spatial_IRC", "FreqPRB_IRC_GenieZ"]}
        for fr in range(8):
            H1_t = make_desired_nr(np.random.default_rng(100 + fr))
            H2_lin, z_int = make_interferer_nr(np.random.default_rng(200 + fr), Pint)
            rw = np.random.default_rng(300 + fr)
            wt = [np.sqrt(sig2 / 2) * (rw.standard_normal(N) + 1j * rw.standard_normal(N)) for _ in range(Nr)]
            sidx = np.random.default_rng(400 + fr).integers(0, 16, size=Nd)
            x1 = np.zeros(N, dtype=complex)
            x1[pilot_pos] = np.sqrt(Ep)
            x1[data_idx] = np.sqrt(Ed) * QAM16[sidx]
            yt = [H1_t[r] @ (AH_mat @ x1) + z_int[r] + wt[r] for r in range(Nr)]
            yst = np.concatenate(yt)
            p_af = np.zeros(N, dtype=complex)
            p_af[pilot_pos] = np.sqrt(Ep)
            sp = AH_mat @ p_af

            H2_full = np.vstack(H2_lin)
            Cz_true = Pint * (H2_full @ H2_full.conj().T) + sig2 * np.eye(Nr * N)
            H1_gp = nomp_pilot_nr(yst, Cz_true, p_af)
            res_gp = np.concatenate([yt[r] - H1_gp[r] @ sp for r in range(Nr)])
            H1d_gp = np.vstack([H1_gp[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            res["GivenPrior_H2"].append(eval_gmi_nr(H1d_gp, res_gp, Cz_true + 0.008 * np.eye(Nr * N), sidx))

            # Initial unbiased R_sp0 on quiet guard bins
            Yg_op = np.vstack([(A_mat @ yt[r])[obs_p_af] for r in range(Nr)])
            quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:20]
            # For chi2_{2*Nr=8}/2, bottom 20/33 mean ratio is ~0.62 -> factor 1.61
            R_sp0 = 1.61 * (Yg_op[:, quiet] @ Yg_op[:, quiet].conj().T) / 20 + sig2 * np.eye(Nr)
            Cz_sp0 = np.kron(R_sp0, np.eye(N))
            H1_0 = nomp_pilot_nr(yst, Cz_sp0, p_af)
            res_0 = np.concatenate([yt[r] - H1_0[r] @ sp for r in range(Nr)])
            H1d_0 = np.vstack([H1_0[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            res["Spatial_IRC"].append(eval_gmi_nr(H1d_0, res_0, Cz_sp0 + 0.01 * np.eye(Nr * N), sidx))

            # Genie-Z FreqPRB_IRC (even given exact interference z_int + wt and exact H1_gp!!)
            Zf = np.vstack([F_mat @ (z_int[r] + wt[r]) for r in range(Nr)])
            FNr = np.kron(np.eye(Nr), F_mat)
            Cz_f = np.zeros((Nr * N, Nr * N), dtype=complex)
            wf = 9
            for k in range(N):
                win = (k + np.arange(-(wf // 2), wf // 2 + 1)) % N
                Zs = Zf[:, win]
                idx_k = [r * N + k for r in range(Nr)]
                Cz_f[np.ix_(idx_k, idx_k)] = (Zs @ Zs.conj().T) / wf + 0.05 * Pint * np.eye(Nr)
            res["FreqPRB_IRC_GenieZ"].append(eval_gmi_nr(H1d_gp, res_gp, FNr.conj().T @ Cz_f @ FNr, sidx))

            # Proposed BlindWeyl_Nr4 (100% blind, zero interferer prior!)
            H1_w = H1_0
            for pre in range(2):
                res_w0 = np.concatenate([yt[r] - H1_w[r] @ sp for r in range(Nr)])
                H1d_w0 = np.vstack([H1_w[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                Cz_w = blind_weyl_nr(res_w0, H1d_w0, np.ones(Nd), sig2, mse_h1=0.025 if pre == 0 else 0.008, K_cand=6)
                H1_w = nomp_pilot_nr(yst, Cz_w, p_af)
            res_w = np.concatenate([yt[r] - H1_w[r] @ sp for r in range(Nr)])
            H1d_w = np.vstack([H1_w[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            res["BlindWeyl_Nr4"].append(eval_gmi_nr(H1d_w, res_w, Cz_w + 0.008 * np.eye(Nr * N), sidx))

        print(f"=== 4Rx (Nr=4, P1=4, P2=5 > Nr), INR=15 dB, SNR={snr_db:.0f} dB (SIR={snr_db-15:.0f} dB) ===")
        for k, v in res.items():
            arr = np.array(v)
            print(f"  {k:20s}: GMI = {np.mean(arr[:,0]):.3f} bit/sym, SER = {np.mean(arr[:,1]):.4f}")
    print(f"Elapsed: {time.time() - t0:.1f}s")
