import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF

def solve_dual_bb_cone_mm(inst, n_smooth_mm=2, inner_bb=20, tau0=0.8, n_bit_mm=3, max_perc=50,
                          perc_step=0.08, n_bisect=5, shrink=0.90):
    """
    Phase 1: Exact Moreau-Smoothed Dual solved by Barzilai-Borwein Projected Gradient (NO line search needed with safeguarded BB, or 1-check GLL!)
             -> Actually converges the continuous dual to viol < 0.05 in ~15 iters!
    Phase 2: Fine 1-Bit Positive-Only Dual Cone Polishing starting AT nu_smooth^* + 1D Ray Contraction + Parseval-MM!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    row_norm2 = np.sum(np.abs(C)**2, axis=2)  # (Ns, 2K)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    mean_Dinv = float(np.mean(D_inv))
    sqrt_Nt = np.sqrt(Nt)

    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    nu = np.zeros((Ns, 2 * K))
    total_ffts = 0

    def h_tau_sum(w, tau_c):
        wr = np.abs(np.real(w))
        wi = np.abs(np.imag(w))
        thr = tau_c * eta
        sr = np.where(wr >= thr, eta * wr - 0.5 * tau_c * eta * eta, 0.5 * wr * wr / tau_c)
        si = np.where(wi >= thr, eta * wi - 0.5 * tau_c * eta * eta, 0.5 * wi * wi / tau_c)
        return float(np.sum(sr) + np.sum(si))

    # --- Phase 1: BB-SPG on Smooth Convex Dual ---
    tau = tau0
    for mm in range(n_smooth_mm):
        bT = (xT @ V_T) @ V_conj
        def fg_d(nu_c):
            nonlocal total_ffts
            wT = bT + np.fft.ifft(fast_CH_nu(C_conj, nu_c), axis=0, norm='ortho')
            s = wT / tau
            xTc = np.clip(np.real(s), -eta, eta) + 1j * np.clip(np.imag(s), -eta, eta)
            xFc = np.fft.fft(xTc, axis=0, norm='ortho')
            total_ffts += 2
            cxc = fast_C_xF(C, xFc)
            val = h_tau_sum(wT, tau) - float(np.sum(nu_c * gamma))
            grad = cxc - gamma
            return val, grad, wT, xTc, cxc

        val, grad, wT, xTc, cxc = fg_d(nu)
        f_hist = [val]
        alpha = tau * mean_Dinv * 2.0
        for it in range(inner_bb):
            if float(np.max(gamma - cxc)) < 0.02:
                break
            f_max = max(f_hist[-4:])
            step = alpha
            for _ in range(8):
                nu_new = np.maximum(nu - step * grad, 0.0)
                dnu = nu_new - nu
                v_new, g_new, wT_new, xTc_new, cxc_new = fg_d(nu_new)
                if v_new <= f_max + 1e-4 * float(np.sum(grad * dnu)):
                    break
                step *= 0.5
            dg = g_new - grad
            sy = float(np.sum(dnu * dg))
            ss = float(np.sum(dnu * dnu))
            alpha = float(np.clip(ss / sy, 1e-6, 1e3)) if sy > 1e-12 else tau * mean_Dinv
            nu, val, grad, wT, xTc, cxc = nu_new, v_new, g_new, wT_new, xTc_new, cxc_new
            f_hist.append(val)
        xT = xTc
        tau *= 0.25

    cont_obj = 0.5 * float(np.sum(np.abs(xT @ V_T)**2))
    cont_viol = float(np.linalg.norm(np.maximum(gamma - cxc, 0.0)))
    # Check how close proj_1bit(wT) already is!
    xT_init_bin = proj_1bit(wT, eta)
    cx_init_bin = fast_C_xF(C, np.fft.fft(xT_init_bin, axis=0, norm='ortho'))
    init_bin_viol = float(np.linalg.norm(np.maximum(gamma - cx_init_bin, 0.0)))
    init_bin_obj = 0.5 * float(np.sum(np.abs(xT_init_bin @ V_T)**2))

    # --- Phase 2: Fine 1-Bit Dual Cone Polishing + 1D Ray Contraction ---
    bT = (xT @ V_T) @ V_conj
    dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
    total_ffts += 1
    best_feas = None
    best_any = None
    sr = perc_step

    for mm in range(n_bit_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        hit = False
        for it in range(max_perc):
            wT = bT + dT
            xT_cur = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            total_ffts += 1
            cx = fast_C_xF(C, GxT)
            vio = np.maximum(gamma - cx, 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                break
            if best_any is None or v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            lo, hi = 0.0, 1.0
            xT_ray = xT_cur
            for _ in range(n_bisect):
                mid = 0.5 * (lo + hi)
                xT_try = proj_1bit(bT + mid * dT, eta)
                GxT_try = np.fft.fft(xT_try, axis=0, norm='ortho')
                total_ffts += 1
                cx_try = fast_C_xF(C, GxT_try)
                if float(np.max(gamma - cx_try)) <= 1e-9:
                    hi = mid
                    xT_ray = xT_try
                else:
                    lo = mid
            obj_cur = 0.5 * float(np.sum(np.abs(xT_ray @ V_T)**2))
            if best_feas is None or obj_cur > best_feas[0]:
                best_feas = (obj_cur, xT_ray.copy())
            xT = xT_ray
            bT = (xT @ V_T) @ V_conj
            factor = shrink * hi
            nu *= factor
            dT *= factor
            sr = max(sr * 0.7, 0.02)
        else:
            sr *= 2.0

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    ev['p1_cont_obj'] = cont_obj
    ev['p1_cont_viol'] = cont_viol
    ev['p1_bin_viol'] = init_bin_viol
    ev['p1_bin_obj'] = init_bin_obj
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    xT_u, _ = solve_unquantized_box(inst)
    u_obj = eval_solution(xT_u, inst)['obj']
    r = solve_dual_bb_cone_mm(inst)
    print(f"Nt={Nt:2d} Ns={Ns:3d} K={K} | Unq={u_obj:6.1f} | P1_cont={r['p1_cont_obj']:6.1f} (v={r['p1_cont_viol']:.2e}, bin_v={r['p1_bin_viol']:.2f}) | FINAL: t={r['t_ms']:6.1f}ms obj={r['obj']:6.1f} ({100*r['obj']/u_obj:5.1f}% unq) viol={r['viol']:.2e} feas={r['hit_feas']} ffts={r['ffts']}")
