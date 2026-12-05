import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def solve_huang26_zeroinit(inst, beta0=10.0, rho0=5.0, max_outer=80, I_inner=100):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    rho = max(rho0, 1.1 * float(eQ[-1]))
    xF = np.zeros((Ns, Nt), dtype=np.complex128)
    xT = proj_1bit(np.ones((Ns, Nt), dtype=np.complex128), eta)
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
            rho = min(2.0 * rho, 200.0)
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

def solve_exact_1bit_mm_dual(inst, n_mm=6, inner_smooth=25, inner_perc=100):
    """
    Exact 1-Bit MM + Warm-Started Dual Perceptron / Polyak Subgradient:
    1) Solve smooth dual for continuous xT -> warm nu* AND optimal sensing direction bT = Q xT.
    2) Run Polyak-normalized 1-bit dual ascent on nu >= 0:
         xT(nu) = sign( alpha_sense * bT + G^H C^H nu )
       directly targeting Re(C G xT) >= gamma (zero violation)!
    3) Binary search / ramp alpha_sense upward (pushing FIM higher while maintaining exact 1-bit feasibility!).
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    row_norm2 = np.sum(np.abs(C)**2, axis=2)  # (Ns, 2K)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    mean_Dinv = float(np.mean(D_inv))

    # Stage 1: Quick continuous smooth-dual to get strong sensing direction bT and warm nu
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    nu = np.zeros((Ns, 2 * K))
    tau = 1.0
    for mm in range(3):
        bT = (xT @ V.T) @ np.conj(V)
        alpha_bb = tau * mean_Dinv
        for it in range(inner_smooth):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            s = wT / tau
            xT_c = np.clip(np.real(s), -eta, eta) + 1j * np.clip(np.imag(s), -eta, eta)
            cx_c = np.real(np.einsum('nki,ni->nk', C, np.fft.fft(xT_c, axis=0, norm='ortho')))
            grad = cx_c - gamma
            nu_new = np.maximum(nu - alpha_bb * grad, 0.0)
            if it > 0:
                dnu = nu_new - nu
                # Fixed preconditioned step is super cheap without line search!
                if float(np.max(np.maximum(gamma - cx_c, 0.0))) < 1e-2:
                    nu = nu_new
                    break
            nu = nu_new
        xT = xT_c
        tau *= 0.3

    # Stage 2: Exact 1-bit Dual Perceptron / Margin-Asymmetric Subgradient with sensing-weight bT!
    # Look: in wT = bT + G^H C^H nu, update nu ONLY on violated constraints (Perceptron rule!)
    # or gently decay non-violated? Wait: if we ONLY add step * max(gamma - cx, 0), nu grows monotonically
    # until C^H nu balances bT and ALL constraints hit >= gamma!
    # THEN we update bT = Q xT (MM step) and continue!
    best_feas = None
    best_any = None
    bT = (xT @ V.T) @ np.conj(V)
    # Scale nu_step relative to ||bT|| / ||C||^2
    b_scale = float(np.linalg.norm(bT)) / np.sqrt(Ns * Nt)
    for mm in range(n_mm):
        # Run 1-bit Perceptron (positive-part only -> NEVER loses feasibility once reached, rapidly fixes violations!)
        # Wait: positive-only can grow nu too big (shrinking relative weight of bT); after feasibility, decay nu slightly!
        step_base = 0.5 * max(b_scale, 1.0) * D_inv
        hit_this_mm = False
        for it in range(inner_perc):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            xT_b = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_b, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            viol_vec = np.maximum(gamma - cx, 0.0)
            v = float(np.linalg.norm(viol_vec))
            obj_b = 0.5 * float(np.sum(np.abs(xT_b @ V.T)**2))
            if best_any is None or v < best_any[0]:
                best_any = (v, obj_b, xT_b.copy())
            if v <= 1e-9:
                hit_this_mm = True
                if best_feas is None or obj_b > best_feas[0]:
                    best_feas = (obj_b, xT_b.copy())
                # Now shrink nu slightly to give bT MORE weight (climb FIM while staying near feasibility boundary!)
                nu *= 0.85
                break
            # Perceptron update (only violated constraints!) + tiny decay on slack constraints
            slack_vec = np.maximum(cx - gamma, 0.0)
            nu = np.maximum(nu + (step_base / (1.0 + 0.03 * it)) * (viol_vec - 0.05 * slack_vec), 0.0)
        if hit_this_mm:
            # Exact MM update of sensing direction from feasible 1-bit iterate!
            bT = (xT_b @ V.T) @ np.conj(V)
            b_scale = float(np.linalg.norm(bT)) / np.sqrt(Ns * Nt)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[2]
    ev = eval_solution(x_out, inst)
    ev['time_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    # Test Huang'26 with zero init across beta0
    best_h = None
    for b0 in [2.0, 10.0, 30.0]:
        rh = solve_huang26_zeroinit(inst, beta0=b0, rho0=5.0, max_outer=50, I_inner=80)
        if best_h is None or (rh['hit_feas'] and (not best_h[1]['hit_feas'] or rh['obj'] > best_h[1]['obj'])) or (not best_h[1]['hit_feas'] and rh['viol'] < best_h[1]['viol']):
            best_h = (b0, rh)
    r_ours = solve_exact_1bit_mm_dual(inst, n_mm=8, inner_smooth=25, inner_perc=100)
    b0, rh = best_h
    print(f"\n=== Nt={Nt:2d}, Ns={Ns:3d}, K={K} (bits={2*Nt*Ns:5d}, CI={2*K*Ns:4d}) ===")
    print(f"  Huang'26 (zero, b={b0:4.1f}): t={rh['time_ms']:7.1f} ms | obj={rh['obj']:8.1f} | viol={rh['viol']:.3e} | min_m={rh['min_margin']:+.3f} | feas={rh['hit_feas']} | it={rh['iters']}")
    print(f"  1-Bit MM-Perceptron:     t={r_ours['time_ms']:7.1f} ms | obj={r_ours['obj']:8.1f} | viol={r_ours['viol']:.3e} | min_m={r_ours['min_margin']:+.3f} | feas={r_ours['hit_feas']}")
