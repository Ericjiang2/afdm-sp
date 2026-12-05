import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3s_true_crb_pdca_probe import build_per_target_V
from d3t_steelman_crb_stress_probe import make_custom_instance
from d3u_brutal_steelman_check import compute_exact_crb_exact_alphas
from d3w_sol_step6_steelman_duel import (
    balanced_init_xT, eval_harmonic_surr_grad, proj_box_ci_dual_apg,
    solve_sf_pgd_continuous, solve_ours_clean
)


def solve_s1_crb_cached(inst, Vs, rho0=1.05, max_outer=12, I_inner=50, I_apg=15, step_ratio=0.22, init_xT=None):
    """
    Upgraded ADMM Steelman (S1-CRB-Cached): Huang'26 ADMM + Woodbury + C C^H & rho caching +
    Harmonic-CRB reweighting + D_inv + warm-start nu + positive-only inner update!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    Qs = [Vm.conj().T @ Vm for Vm in Vs]
    w_static = 1.0 / (norms ** 2)
    Q_cur = sum(w_static[m] * Qs[m] for m in range(M))
    Q_cur = Q_cur / np.linalg.norm(Q_cur, 2)

    # Precompute C C^H ONCE (Sol's caching requirement!)
    CC_H = np.matmul(C, np.swapaxes(C_conj, 1, 2))
    D_inv = 1.0 / np.maximum(np.sum(np.abs(C)**2, axis=2), 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    xT = balanced_init_xT(inst, Vs) if init_xT is None else init_xT.copy()
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    rho = rho0 * 1.0
    rho_max = 100.0
    r_prev = np.inf
    best_feas = None
    best_any = None

    def prep_Q(Qm):
        eQ, VQ = np.linalg.eigh(Qm)
        keep = eQ > 1e-10
        ep, Vp = eQ[keep], VQ[:, keep]
        CV = np.matmul(C, Vp)
        return ep, Vp, CV

    e_pos, V_pos, CV = prep_Q(Q_cur)
    cached_key = None
    M_all = inv_L = w_e = None

    nu = np.zeros((Ns, 2 * K))
    dT = np.zeros_like(xT)
    q_ver = 0
    for ell in range(max_outer):
        base_T = np.fft.ifft(lam + rho * xF, axis=0, norm='ortho')
        b_rms = float(np.sqrt(np.mean(np.abs(base_T)**2))) + 1e-12
        nu *= 0.75
        dT *= 0.75
        step = (step_ratio * b_rms * sqrt_Nt) * D_inv
        best_v = np.inf
        best_xT_in = xT
        for it in range(I_inner):
            xT_cur = proj_1bit(base_T + dT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            vio = np.maximum(gamma - fast_C_xF(C, GxT), 0.0)
            v = float(np.max(vio))
            if v < best_v:
                best_v = v
                best_xT_in = xT_cur
            if v <= 1e-9:
                xT = xT_cur
                break
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
        else:
            xT = best_xT_in
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        Fm = np.array([float(np.sum(np.abs(xT @ Vs_T[m])**2)) + 1e-12 for m in range(M)])
        surr = float(np.sum(1.0 / Fm))
        if best_any is None or best_v < best_any[0]:
            best_any = (best_v, xT.copy())
        if best_v <= 1e-9:
            if best_feas is None or surr < best_feas[0]:
                best_feas = (surr, xT.copy())

        if ell % 3 == 2:
            w = 1.0 / (Fm ** 2)
            Q_cur = sum(w[m] * Qs[m] for m in range(M))
            Q_cur = Q_cur / (np.linalg.norm(Q_cur, 2) + 1e-30)
            e_pos, V_pos, CV = prep_Q(Q_cur)
            rho = max(rho, rho0 * float(e_pos[-1]))
            q_ver += 1

        if cached_key != (rho, q_ver):
            w_e = e_pos / (rho * (rho - e_pos))
            M_all = np.real((1.0 / rho) * CC_H + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
            L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
            inv_L = 1.0 / L_all[:, None]
            cached_key = (rho, q_ver)

        q_F = lam - rho * GxT
        Ainv_q = (1.0 / rho) * q_F + ((q_F @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
        d_all = fast_C_xF(C, Ainv_q) + gamma
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(I_apg):
            grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        rhs = fast_CH_nu(C_conj, mu) - q_F
        xF = (1.0 / rho) * rhs + ((rhs @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
        r = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if r > 0.95 * r_prev:
            rho = min(2.0 * rho, rho_max)
        r_prev = r
        if r < 1e-3 and best_v <= 1e-9:
            break

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), xT=x_out)
    return ev


def solve_sf_pgd_posdual_tuned(inst, Vs, n_pgd=5, apg_it=35, max_repair=200, step_ratio=0.22, deadzone_init=0.40, init_xT=None):
    """SF-PGD + OUR PosDual Repair WITH deadzone scaling (fairly tuned on 8-PSK too!)."""
    t0 = time.perf_counter()
    res_c = solve_sf_pgd_continuous(inst, Vs, n_pgd=n_pgd, pgd_step=0.6, apg_it=apg_it, tol=1e-4, init_xT=init_xT)
    x_cont = res_c['xT']
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    x_bin = proj_1bit(x_cont, eta)
    vio0 = np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)
    hit = float(np.max(vio0)) <= 1e-9
    if not hit:
        D_inv = 1.0 / np.maximum(np.sum(np.abs(C)**2, axis=2), 1e-6)
        b_rms = float(np.sqrt(np.mean(np.abs(x_cont)**2))) + 1e-12
        # Deadzone jump from x_cont!
        nu = D_inv * vio0
        dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
        d_rms = float(np.sqrt(np.mean(np.abs(dT)**2))) + 1e-12
        s0 = (deadzone_init * b_rms) / d_rms
        dT *= s0
        step_p = (step_ratio * b_rms * np.sqrt(Nt)) * D_inv
        for _ in range(max_repair):
            x_bin = proj_1bit(x_cont + dT, eta)
            vio = np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)
            if float(np.max(vio)) <= 1e-9:
                hit = True
                break
            dT += np.fft.ifft(fast_CH_nu(C_conj, step_p * vio), axis=0, norm='ortho')
    dt = (time.perf_counter() - t0) * 1000.0
    ev = eval_solution(x_bin, inst)
    ev.update(t_ms=dt, hit_feas=hit, xT=x_bin)
    return ev


if __name__ == "__main__":
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    a2 = [0.2, 0.1, 0.5]
    for title, Nt, Ns, K, psk in [
        ("16/32/4 QPSK 20dB", 16, 32, 4, 4),
        ("32/64/6 QPSK 20dB", 32, 64, 6, 4),
        ("32/64/4 8PSK 20dB", 32, 64, 4, 8),
        ("64/64/8 QPSK 20dB", 64, 64, 8, 4),
        ("64/128/8 QPSK 20dB", 64, 128, 8, 4),
    ]:
        L = 5
        insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=100.0, eps_c=1e-4, seed=800 + l) for l in range(L)]
        Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
        inits = [balanced_init_xT(ins, Vs) for ins in insts]
        print(f"\n=== {title} ===")
        # Compare S1-CRB-Cached (ADMM) vs SF-PGD+PosDual(tuned) vs OURS (n=1, n=5 dec=0.75, n=6 dec=0.68)!
        for label, fn in [
            ("S1-CRB-Cached (ADMM)", lambda ins, x0: solve_s1_crb_cached(ins, Vs, max_outer=12, I_inner=50, I_apg=15, init_xT=x0)),
            ("SF-PGD+PosDual(tuned)", lambda ins, x0: solve_sf_pgd_posdual_tuned(ins, Vs, n_pgd=5, apg_it=35, init_xT=x0)),
            ("OURS 1-Step", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=1, max_first_hit=200, init_xT=x0)),
            ("OURS 5-Step (dec=0.75)", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=5, max_first_hit=200, max_refine=80, nu_decay=0.75, init_xT=x0)),
            ("OURS 6-Step (dec=0.68)", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=6, max_first_hit=200, max_refine=80, nu_decay=0.68, init_xT=x0)),
        ]:
            xTs, ts, fs = [], [], []
            for ins, x0 in zip(insts, inits):
                r = fn(ins, x0)
                xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
            rcrb, _, _, _ = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
            print(f"  {label:23s}: t={np.mean(ts):6.1f}ms | RCRB={rcrb:.5f}deg | feas={sum(fs)}/{L}")
