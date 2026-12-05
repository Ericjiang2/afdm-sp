import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def solve_smooth_dual_bb(inst, n_outer=10, inner_bb=40, tau0=2.0, tau_min=0.02, comp_gain=0.8):
    """
    Splitting-free Low-Rank MM + Per-Subcarrier Preconditioned BB-SPG on Moreau-Smoothed Dual
    + Closed-Loop Quantization-Residual Margin Compensation.
    Wait: Look at the exact Moreau-smoothed dual of:
      min_{xT in [-eta, eta]^{2 Ns Nt}} -Re<bT, xT> + (tau/2) ||xT||^2  s.t. Re(C G xT) >= g_eff
    Dual:
      min_{nu >= 0}  phi(nu) := sum_{i} h_tau(w_i(nu)) - <nu, g_eff>,
    where w(nu) = bT + G^H C^H nu,
      h_tau(w) = eta*|w| - 0.5*tau*eta^2 if |w| >= tau*eta else w^2 / (2*tau),
      grad_nu phi(nu) = Re(C G xT_cont(nu)) - g_eff,
      xT_cont(nu) = clip_{[-eta, eta]}(w(nu) / tau).
    Convex C^1-smooth with Lipschitz gradient! Solve via nonmonotone BB-SPG on nu >= 0!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    # Diagonal preconditioner: row norms of C
    row_norm2 = np.sum(np.abs(C)**2, axis=2)  # (Ns, 2K), ~ 2*Nt
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)

    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    nu = np.zeros((Ns, 2 * K))
    g_eff = np.full((Ns, 2 * K), gamma)
    best_feas = None
    best_any = None

    def h_tau_sum(w, tau_c):
        # w complex -> real and imag separately
        wr = np.abs(np.real(w))
        wi = np.abs(np.imag(w))
        thr = tau_c * eta
        sr = np.where(wr >= thr, eta * wr - 0.5 * tau_c * eta * eta, 0.5 * wr * wr / tau_c)
        si = np.where(wi >= thr, eta * wi - 0.5 * tau_c * eta * eta, 0.5 * wi * wi / tau_c)
        return float(np.sum(sr) + np.sum(si))

    tau = tau0
    total_ffts = 0
    for outer in range(n_outer):
        # Update sensing linearization bT = Q xT (rank 2M)
        Z = xT @ V.T
        bT = Z @ np.conj(V)

        def fg_dual(nu_c):
            nonlocal total_ffts
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu_c)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            s = wT / tau
            xT_c = np.clip(np.real(s), -eta, eta) + 1j * np.clip(np.imag(s), -eta, eta)
            xF_c = np.fft.fft(xT_c, axis=0, norm='ortho')
            total_ffts += 2
            cx_c = np.real(np.einsum('nki,ni->nk', C, xF_c))
            val = h_tau_sum(wT, tau) - float(np.sum(nu_c * g_eff))
            grad = cx_c - g_eff  # minimize phi(nu) -> descend along -grad
            return val, grad, wT, xT_c, cx_c

        val, grad, wT, xT_c, cx_c = fg_dual(nu)
        f_hist = [val]
        alpha = tau * float(np.mean(D_inv))
        for it in range(inner_bb):
            # Stopping check on dual optimality / primal feasibility
            pg = np.maximum(nu - alpha * grad, 0.0) - nu
            if float(np.max(np.maximum(g_eff - cx_c, 0.0))) < 1e-3 and float(np.linalg.norm(pg)) < 1e-3:
                break
            f_max = max(f_hist[-5:])
            step = alpha
            for _ in range(10):
                nu_new = np.maximum(nu - step * grad, 0.0)
                dnu = nu_new - nu
                v_new, g_new, wT_new, xTc_new, cxc_new = fg_dual(nu_new)
                if v_new <= f_max + 1e-4 * float(np.sum(grad * dnu)):
                    break
                step *= 0.5
            dg = g_new - grad
            sy = float(np.sum(dnu * dg))
            ss = float(np.sum(dnu * dnu))
            alpha = float(np.clip(ss / sy, 1e-6, 1e3)) if sy > 1e-12 else tau * float(np.mean(D_inv))
            nu, val, grad, wT, xT_c, cx_c = nu_new, v_new, g_new, wT_new, xTc_new, cxc_new
            f_hist.append(val)

        # Evaluate 1-bit binary projection of current wT
        xT_bin = proj_1bit(wT, eta)
        xF_bin = np.fft.fft(xT_bin, axis=0, norm='ortho')
        total_ffts += 1
        cx_bin = np.real(np.einsum('nki,ni->nk', C, xF_bin))
        viol_bin = float(np.linalg.norm(np.maximum(gamma - cx_bin, 0.0)))
        obj_bin = 0.5 * float(np.sum(np.abs(xT_bin @ V.T)**2))

        if viol_bin <= 1e-6:
            if best_feas is None or obj_bin > best_feas[0]:
                best_feas = (obj_bin, xT_bin.copy())
        if best_any is None or viol_bin < best_any[0]:
            best_any = (viol_bin, obj_bin, xT_bin.copy())

        # Closed-loop quantization margin compensation!
        if viol_bin > 1e-6:
            shortfall = np.maximum(gamma - cx_bin, 0.0)
            g_eff = g_eff + comp_gain * shortfall
        else:
            # Feasible! Shrink unnecessary buffer slightly to boost FIM
            excess = np.maximum(cx_bin - gamma, 0.0)
            g_eff = np.maximum(gamma, g_eff - 0.3 * np.minimum(excess, g_eff - gamma))

        # Update MM anchor xT
        xT = xT_bin if (viol_bin <= 1e-6 or outer >= n_outer - 3) else xT_c
        tau = max(tau * 0.5, tau_min)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[2]
    ev = eval_solution(x_out, inst)
    ev['time_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    return ev

def solve_huang26_wide(inst, beta0=20.0, rho0=3.0, max_outer=80, I_inner=80):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    rho = max(rho0, 1.1 * float(eQ[-1]))
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    r_prev = np.inf
    best_feas = None
    for ell in range(max_outer):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        best_v = np.inf
        best_xT_in = xT
        for it in range(I_inner):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            subg = gamma - cx
            v = float(np.linalg.norm(np.maximum(subg, 0.0)))
            if v < best_v:
                best_v = v
                best_xT_in = xT_cur
            if v <= 1e-6:
                xT = xT_cur
                break
            nu = np.maximum(nu + (beta0 / np.sqrt(it + 1.0)) * subg, 0.0)
        else:
            xT = best_xT_in
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        if best_v <= 1e-6:
            obj_c = 0.5 * float(np.real(np.sum(np.conj(GxT) * (GxT @ Q.T))))
            if best_feas is None or obj_c > best_feas[0]:
                best_feas = (obj_c, xT.copy())

        inv_e = 1.0 / (rho - eQ)
        A_inv = (VQ * inv_e[None, :]) @ VQ.conj().T
        q_F = lam - rho * GxT
        CAinv = np.einsum('nki,ij->nkj', C, A_inv)
        M_all = np.real(np.einsum('nkj,nlj->nkl', CAinv, np.conj(C)))
        d_all = np.real(np.einsum('nkj,nj->nk', CAinv, q_F)) + gamma
        L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(30):
            grad = np.einsum('nkl,nl->nk', M_all, y_mu) - d_all
            mu_next = np.maximum(y_mu - grad / L_all[:, None], 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        CH_mu = np.einsum('nki,nk->ni', np.conj(C), mu)
        xF = (CH_mu - q_F) @ A_inv.T
        r = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if r > 0.9 * r_prev:
            rho = min(1.5 * rho, 200.0)
        r_prev = r
        if r < 1e-3 and best_v < 1e-4:
            break
    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else xT
    ev = eval_solution(x_out, inst)
    ev['time_ms'] = dt
    ev['iters'] = ell + 1
    ev['hit_feas'] = (best_feas is not None)
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    r_ours = solve_smooth_dual_bb(inst, n_outer=10, inner_bb=40, tau0=2.0, tau_min=0.05, comp_gain=1.0)
    # Also check best of Huang'26 over wide beta0
    best_h = None
    for b0 in [5.0, 20.0, 60.0]:
        rh = solve_huang26_wide(inst, beta0=b0, rho0=3.0, max_outer=50, I_inner=60)
        if best_h is None or (rh['hit_feas'] and (not best_h[1]['hit_feas'] or rh['obj'] > best_h[1]['obj'])) or (not best_h[1]['hit_feas'] and rh['viol'] < best_h[1]['viol']):
            best_h = (b0, rh)
    b0, rh = best_h
    print(f"\n=== Nt={Nt:2d}, Ns={Ns:3d}, K={K} (bits={2*Nt*Ns:5d}, CI={2*K*Ns:4d}) ===")
    print(f"  Huang'26 (b={b0:4.1f}):   t={rh['time_ms']:7.1f} ms | obj={rh['obj']:8.1f} | viol={rh['viol']:.3e} | min_m={rh['min_margin']:+.3f} | feas={rh['hit_feas']} | it={rh['iters']}")
    print(f"  SmoothDual-BB+Comp:  t={r_ours['time_ms']:7.1f} ms | obj={r_ours['obj']:8.1f} | viol={r_ours['viol']:.3e} | min_m={r_ours['min_margin']:+.3f} | feas={r_ours['hit_feas']} | ffts={r_ours['ffts']}")
