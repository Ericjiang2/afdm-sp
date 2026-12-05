import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box

def solve_parseval_mm_perceptron(inst, n_mm=8, max_perc=150, step_ratio=0.15, nu_shrink=0.75):
    """
    Splitting-Free Parseval MM + Pareto-Frontier Positive-Only Dual Perceptron for 1-Bit MIMO-OFDM DFRC.
    Outer MM: bT = Q xT = (xT V^T) V^*  (Parseval's theorem + rank-2M factorization -> O(Ns Nt M)).
    Inner Pareto-Perceptron: starting from nu (with ||G^H C^H nu|| < ||bT||),
      xT = proj_1bit(bT + G^H C^H nu)
      nu <- nu + step * max(gamma - Re(C G xT), 0)
    Traces from max-FIM boundary until EXACT first 1-bit feasible point (viol == 0),
    then updates MM linearization bT = Q xT and shrinks nu to climb the FIM frontier!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    # Row norm^2 of C for dimensionless normalization
    row_norm2 = np.sum(np.abs(C)**2, axis=2)  # (Ns, 2K) ~ 2*Nt
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)

    # Init from dominant eigenvector of Q (pure sensing max!)
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    bT = (xT @ V.T) @ np.conj(V)
    # Normalize scale: step makes C^H (step * vio) comparable to step_ratio * ||bT||
    nu = np.zeros((Ns, 2 * K))
    best_feas = None
    best_any = None
    total_iters = 0

    for mm in range(n_mm):
        # Measure typical entry magnitude of bT
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        # For a violated constraint (vio ~ 1), |C^H (step * vio)|_rms ~ step * sqrt(2*Nt) / sqrt(Nt) = step * sqrt(2)
        # Wait: one entry of (C^H nu)[n, i] sums over 2K constraints; scale step by step_ratio * b_rms / sqrt(2*K*Nt)
        step = step_ratio * b_rms * np.sqrt(Nt) * D_inv  # dimensionless!
        hit = False
        for it in range(max_perc):
            total_iters += 1
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            xT_cur = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            vio = np.maximum(gamma - cx, 0.0)
            v_norm = float(np.linalg.norm(vio))
            obj_cur = 0.5 * float(np.sum(np.abs(xT_cur @ V.T)**2))
            if best_any is None or v_norm < best_any[0]:
                best_any = (v_norm, obj_cur, xT_cur.copy())
            if v_norm <= 1e-9:
                hit = True
                if best_feas is None or obj_cur > best_feas[0]:
                    best_feas = (obj_cur, xT_cur.copy())
                break
            # Pure positive-only Perceptron (monotone Pareto ascent from pure sensing to exact 1-bit feasibility!)
            nu = nu + step * vio
        if hit:
            # Update MM sensing gradient from best feasible point and shrink nu to push FIM higher!
            xT = xT_cur
            bT = (xT @ V.T) @ np.conj(V)
            nu *= nu_shrink
            step_ratio = max(step_ratio * 0.75, 0.02)
        else:
            # If didn't hit in max_perc, step was too small -> double step!
            step_ratio *= 2.0

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[2]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['total_iters'] = total_iters
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    xT_unq, t_unq = solve_unquantized_box(inst)
    ev_unq = eval_solution(xT_unq, inst)
    r_ours = solve_parseval_mm_perceptron(inst, n_mm=8, max_perc=150, step_ratio=0.15, nu_shrink=0.75)
    print(f"\n=== Nt={Nt:2d}, Ns={Ns:3d}, K={K} (bits={2*Nt*Ns:5d}, CI={2*K*Ns:4d}) ===")
    print(f"  Unquantized Upper Bound: t={t_unq:6.1f} ms | obj={ev_unq['obj']:8.1f} | viol={ev_unq['viol']:.2e}")
    print(f"  Parseval-MM Perceptron:  t={r_ours['t_ms']:6.1f} ms | obj={r_ours['obj']:8.1f} ({100*r_ours['obj']/ev_unq['obj']:5.1f}% unq) | viol={r_ours['viol']:.3e} | min_m={r_ours['min_margin']:+.3f} | feas={r_ours['hit_feas']} | it={r_ours['total_iters']}")
