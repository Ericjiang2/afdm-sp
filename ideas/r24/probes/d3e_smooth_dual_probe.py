import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def solve_huang26_fair(inst, max_outer=80, I_inner=60, alpha_step=0.2, rho0=1.5, rho_max=100.0):
    """Fairly tuned Huang'26 ADMM: step size normalized by rho / ||C||_F^2 per subcarrier, warm-start from eigQ."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    rho = max(rho0, 1.1 * float(eQ[-1]))
    # Normalization constant: each subcarrier C_n has ||C_n||_2^2 ~ 2*Nt
    scale_C = float(np.mean(np.sum(np.abs(C)**2, axis=(1, 2)))) / (2 * K)  # ~ 2*Nt
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    r_prev = np.inf

    for ell in range(max_outer):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        best_xT = xT
        best_v = np.inf
        # Scale step with rho / scale_C
        step0 = alpha_step * rho / max(scale_C, 1.0)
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
                best_xT = xT_cur
            if v <= 1e-6:
                xT = xT_cur
                break
            nu = np.maximum(nu + (step0 / np.sqrt(it + 1.0)) * subg, 0.0)
        else:
            xT = best_xT
        GxT = np.fft.fft(xT, axis=0, norm='ortho')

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
            rho = min(1.5 * rho, rho_max)
        r_prev = r
        if r < 1e-3 and best_v < 1e-4:
            break
    dt = (time.perf_counter() - t0) * 1000.0
    ev = eval_solution(xT, inst)
    ev['time_ms'] = dt
    ev['iters'] = ell + 1
    return ev

def solve_smooth_dual_mm(inst, n_mm=6, inner_fista=35, tau0=0.5, tau_decay=0.35, margin_comp=0.5):
    """
    Splitting-free Low-Rank MM + Moreau-Smoothed FISTA Dual + Closed-Loop Quantization Margin Compensation.
    Outer MM: b = Q xT (rank 2M: O(Ns Nt M)).
    Inner smooth dual: max_{nu>=0} nu^T g_eff - sum phi_tau(b + G^H C^H nu),
      with xT(nu) = clip_{[-eta,eta]}((b + G^H C^H nu) / tau),
      Lipschitz of grad g_tau is L_dual = ||C||_2^2 / tau!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    # Exact Lipschitz constant per subcarrier: L_C = max_n ||Re_op(C_n)||_2^2
    # Wait: for complex linear map x -> Re(C_n x), operator norm^2 is lambda_max(Re(C_n C_n^H))
    CC = np.real(np.einsum('nki,nli->nkl', C, np.conj(C)))
    L_C = float(np.max(np.linalg.norm(CC, ord=2, axis=(1, 2))))

    # Init from dominant eigenvector of Q
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    nu = np.zeros((Ns, 2 * K))
    g_eff = np.full((Ns, 2 * K), gamma)
    best_feas = None
    best_any = None

    tau = tau0
    for outer in range(n_mm):
        # Low-rank MM linearization b = Q xT
        Z = xT @ V.T
        bT = Z @ np.conj(V)  # (Ns, Nt)
        # Dual FISTA on max_{nu>=0} g_tau(nu) with Lipschitz L_C / tau
        L_dual = L_C / tau
        inv_L = 1.0 / L_dual
        y_nu = nu.copy()
        t_f = 1.0
        for it in range(inner_fista):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), y_nu)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            s = wT / tau
            xT_cont = np.clip(np.real(s), -eta, eta) + 1j * np.clip(np.imag(s), -eta, eta)
            xF_cont = np.fft.fft(xT_cont, axis=0, norm='ortho')
            cx_cont = np.real(np.einsum('nki,ni->nk', C, xF_cont))
            grad = g_eff - cx_cont  # ascent direction
            nu_next = np.maximum(y_nu + inv_L * grad, 0.0)
            # Adaptive restart (O'Donoghue-Candes) if momentum opposes gradient
            if float(np.sum((y_nu - nu_next) * (nu_next - nu))) > 0:
                t_f = 1.0
                y_nu = nu_next
            else:
                t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_f * t_f))
                y_nu = nu_next + ((t_f - 1.0) / t_next) * (nu_next - nu)
                t_f = t_next
            nu = nu_next
            if it >= 5 and float(np.max(np.maximum(g_eff - cx_cont, 0.0))) < 1e-3:
                # Check if gradient norm on active set is small
                if float(np.linalg.norm(nu_next - y_nu)) < 1e-4:
                    break

        # Evaluate 1-bit projection at current dual iterate
        CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
        wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
        xT_bin = proj_1bit(wT, eta)
        xF_bin = np.fft.fft(xT_bin, axis=0, norm='ortho')
        cx_bin = np.real(np.einsum('nki,ni->nk', C, xF_bin))
        viol_bin = float(np.linalg.norm(np.maximum(gamma - cx_bin, 0.0)))
        obj_bin = 0.5 * float(np.sum(np.abs(xT_bin @ V.T)**2))

        if viol_bin <= 1e-6:
            if best_feas is None or obj_bin > best_feas[0]:
                best_feas = (obj_bin, xT_bin.copy())
        if best_any is None or viol_bin < best_any[0]:
            best_any = (viol_bin, obj_bin, xT_bin.copy())

        # Closed-loop quantization margin compensation:
        # Where binary projection lost margin relative to continuous, bump g_eff!
        shortfall = np.maximum(gamma - cx_bin, 0.0)
        if viol_bin > 1e-6:
            g_eff = g_eff + margin_comp * shortfall
        else:
            # Feasible! Gently relax excess buffer to reclaim FIM!
            excess = np.maximum(cx_bin - gamma, 0.0)
            g_eff = np.maximum(gamma, g_eff - 0.25 * np.minimum(excess, g_eff - gamma))

        # Use continuous or binary for next MM linearization? Continuous keeps smooth ascent, binary locks in!
        xT = xT_cont if outer < n_mm - 2 else xT_bin
        tau = max(tau * tau_decay, 1e-2)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[2]
    ev = eval_solution(x_out, inst)
    ev['time_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    # Test fair Huang'26 over a small alpha grid
    best_h = None
    for a in [0.05, 0.2, 0.8, 3.0]:
        r = solve_huang26_fair(inst, max_outer=60, I_inner=50, alpha_step=a, rho0=1.5)
        if best_h is None or (r['viol'] < 1e-3 and (best_h[1]['viol'] >= 1e-3 or r['obj'] > best_h[1]['obj'])) or (best_h[1]['viol'] >= 1e-3 and r['viol'] < best_h[1]['viol']):
            best_h = (a, r)
    r_ours = solve_smooth_dual_mm(inst, n_mm=8, inner_fista=40, tau0=0.5, tau_decay=0.45, margin_comp=0.6)
    print(f"\n=== Nt={Nt}, Ns={Ns}, K={K} (bits={2*Nt*Ns}, CI={2*K*Ns}) ===")
    a, rh = best_h
    print(f"  Huang'26 Fair (a={a:4.2f}): t={rh['time_ms']:7.1f} ms | obj={rh['obj']:8.1f} | viol={rh['viol']:.3e} | min_m={rh['min_margin']:+.3f} | it={rh['iters']}")
    print(f"  Smooth-Dual MM+Comp:     t={r_ours['time_ms']:7.1f} ms | obj={r_ours['obj']:8.1f} | viol={r_ours['viol']:.3e} | min_m={r_ours['min_margin']:+.3f} | feas={r_ours['hit_feas']}")
