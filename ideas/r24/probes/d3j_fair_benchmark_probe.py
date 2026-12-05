import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box

def fast_CH_nu(C_conj, nu):
    # C_conj: (Ns, 2K, Nt), nu: (Ns, 2K) -> (Ns, Nt) using batched matmul!
    return np.matmul(nu[:, None, :], C_conj)[:, 0, :]

def fast_C_xF(C, xF):
    # C: (Ns, 2K, Nt), xF: (Ns, Nt) -> Re(C xF) (Ns, 2K)
    return np.real(np.matmul(C, xF[:, :, None])[:, :, 0])

def solve_huang26_exhaustive(inst, rho0=1.05, beta0=0.5, xi=0.95, max_outer=100, I_inner=80,
                             positive_only=False, lowrank_Ainv=False, init_mode='eigQ'):
    """Huang'26 ADMM (and Steelman S1 if positive_only=True & lowrank_Ainv=True), using fast batched matmul."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    e_pos = eQ[keep]
    V_pos = VQ[:, keep]  # (Nt, R)
    rho = rho0 * float(eQ[-1])
    rho_max = 100.0 * float(eQ[-1])

    if init_mode == 'eigQ':
        xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
        xF = np.fft.fft(xT, axis=0, norm='ortho')
    else:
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
            CH_nu = fast_CH_nu(C_conj, nu)
            zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = fast_C_xF(C, GxT)
            subg = gamma - cx
            vio = np.maximum(subg, 0.0)
            v = float(np.linalg.norm(vio))
            if v < best_v:
                best_v = v
                best_xT_in = xT_cur
            if v <= 1e-6:
                xT = xT_cur
                break
            if positive_only:
                nu = nu + (beta0 / np.sqrt(it + 1.0)) * vio
            else:
                nu = np.maximum(nu + (beta0 / np.sqrt(it + 1.0)) * subg, 0.0)
        else:
            xT = best_xT_in
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        if best_v <= 1e-6:
            obj_c = 0.5 * float(np.sum(np.abs(xT @ (np.sqrt(e_pos)[None, :] * V_pos.conj()))**2))
            if best_feas is None or obj_c > best_feas[0]:
                best_feas = (obj_c, xT.copy())

        # Freq-domain update: A = rho I - Q
        q_F = lam - rho * GxT
        if lowrank_Ainv:
            # Woodbury: (rho I - V diag(e) V^H)^{-1} = (1/rho) I + V diag(e / (rho*(rho - e))) V^H
            w_e = e_pos / (rho * (rho - e_pos))  # (R,)
            CV = np.matmul(C, V_pos)  # (Ns, 2K, R)
            # C A^{-1} C^H = (1/rho) C C^H + CV diag(w_e) CV^H
            M_all = np.real((1.0 / rho) * np.matmul(C, np.swapaxes(C_conj, 1, 2))
                            + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
            # A^{-1} q_F
            qV = q_F @ V_pos.conj()  # (Ns, R)
            Ainv_q = (1.0 / rho) * q_F + (qV * w_e[None, :]) @ V_pos.T
            d_all = fast_C_xF(C, Ainv_q) + gamma
        else:
            inv_e = 1.0 / (rho - eQ)
            A_inv = (VQ * inv_e[None, :]) @ VQ.conj().T
            CAinv = np.matmul(C, A_inv)
            M_all = np.real(np.matmul(CAinv, np.swapaxes(C_conj, 1, 2)))
            d_all = np.real(np.matmul(CAinv, q_F[:, :, None])[:, :, 0]) + gamma

        L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
        inv_L = 1.0 / L_all[:, None]
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(30):
            grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        rhs = fast_CH_nu(C_conj, mu) - q_F
        if lowrank_Ainv:
            rV = rhs @ V_pos.conj()
            xF = (1.0 / rho) * rhs + (rV * w_e[None, :]) @ V_pos.T
        else:
            xF = rhs @ A_inv.T

        r = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if r > xi * r_prev:
            rho = min(1.5 * rho, rho_max)
        r_prev = r
        if r < 1e-3 and best_v < 1e-4:
            break

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else xT
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['iters'] = ell + 1
    ev['hit_feas'] = (best_feas is not None)
    return ev

def solve_fast_parseval_mm_perceptron(inst, n_mm=5, max_perc=80, step_ratio=0.6, nu_shrink=0.65):
    """Fast Batched-BLAS Splitting-Free Parseval-MM + Pareto Perceptron."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)       # (Nt, R)
    V_conj = np.ascontiguousarray(np.conj(V))  # (R, Nt)

    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    # Init from dominant eigenvector of Q
    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    nu = np.zeros((Ns, 2 * K))
    best_feas = None
    best_any = None
    total_iters = 0
    sr = step_ratio

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        hit = False
        for it in range(max_perc):
            total_iters += 1
            CH_nu = fast_CH_nu(C_conj, nu)
            wT = bT + np.fft.ifft(CH_nu, axis=0, norm='ortho')
            xT_cur = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = fast_C_xF(C, GxT)
            vio = np.maximum(gamma - cx, 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                obj_cur = 0.5 * float(np.sum(np.abs(xT_cur @ V_T)**2))
                hit = True
                if best_feas is None or obj_cur > best_feas[0]:
                    best_feas = (obj_cur, xT_cur.copy())
                break
            if best_any is None or v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())
            nu += step * vio
        if hit:
            xT = xT_cur
            bT = (xT @ V_T) @ V_conj
            nu *= nu_shrink
            sr = max(sr * 0.7, 0.08)
        else:
            sr *= 2.0

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['total_iters'] = total_iters
    return ev

if __name__ == "__main__":
  # First: check Nt=8, Ns=32, K=2 thoroughly for Huang'26 reproduction!
  print("=== Exhaustive Huang'26 Reproduction Check (Nt=8, Ns=32, K=2) ===")
  inst8 = make_instance(Nt=8, Nr=8, Ns=32, K=2, M=3, seed=42)
  xT_u8, t_u8 = solve_unquantized_box(inst8)
  ev_u8 = eval_solution(xT_u8, inst8)
  print(f"Unquantized: obj={ev_u8['obj']:.1f} (t={t_u8:.1f}ms)")
  for rho0 in [1.02, 1.1, 1.5, 3.0]:
      for beta0 in [0.5, 2.0, 10.0]:
          r = solve_huang26_exhaustive(inst8, rho0=rho0, beta0=beta0, max_outer=60, I_inner=80, positive_only=False)
          if r['hit_feas'] or rho0 == 1.02:
              print(f"  Huang'26 rho0={rho0:.2f} b={beta0:4.1f}: t={r['t_ms']:6.1f}ms it={r['iters']:2d} obj={r['obj']:6.1f} ({100*r['obj']/ev_u8['obj']:5.1f}%) viol={r['viol']:.2e} feas={r['hit_feas']}")
  
  print("\n=== Scaling Benchmark: Ours vs Huang'26 vs Steelman-S1 (Pos-ADMM+Woodbury) ===")
  for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
      inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
      xT_u, t_u = solve_unquantized_box(inst)
      ev_u = eval_solution(xT_u, inst)
      r_ours = solve_fast_parseval_mm_perceptron(inst, n_mm=5, max_perc=80, step_ratio=0.6, nu_shrink=0.65)
      # Best of Huang'26 (original subg)
      best_h = None
      for rho0, b0 in [(1.05, 1.0), (1.05, 5.0), (1.5, 5.0), (1.5, 20.0)]:
          rh = solve_huang26_exhaustive(inst, rho0=rho0, beta0=b0, max_outer=50, I_inner=60, positive_only=False, lowrank_Ainv=True)
          if best_h is None or (rh['hit_feas'] and (not best_h[1]['hit_feas'] or rh['obj'] > best_h[1]['obj'])) or (not best_h[1]['hit_feas'] and rh['viol'] < best_h[1]['viol']):
              best_h = ((rho0, b0), rh)
      # Steelman S1: Huang'26 upgraded with positive-only Perceptron + Woodbury!
      best_s1 = None
      for rho0, b0 in [(1.05, 0.5), (1.05, 2.0), (1.5, 1.0), (1.5, 5.0)]:
          rs = solve_huang26_exhaustive(inst, rho0=rho0, beta0=b0, max_outer=40, I_inner=60, positive_only=True, lowrank_Ainv=True)
          if best_s1 is None or (rs['hit_feas'] and (not best_s1[1]['hit_feas'] or rs['obj'] > best_s1[1]['obj'])) or (not best_s1[1]['hit_feas'] and rs['viol'] < best_s1[1]['viol']):
              best_s1 = ((rho0, b0), rs)
      print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (Unq={ev_u['obj']:.1f}, {t_u:.1f}ms) ---")
      print(f"  Huang'26 ADMM {best_h[0]}:  t={best_h[1]['t_ms']:7.1f}ms | obj={best_h[1]['obj']:7.1f} ({100*best_h[1]['obj']/ev_u['obj']:5.1f}%) | viol={best_h[1]['viol']:.2e} | feas={best_h[1]['hit_feas']} | it={best_h[1]['iters']}")
      print(f"  Steelman S1   {best_s1[0]}:  t={best_s1[1]['t_ms']:7.1f}ms | obj={best_s1[1]['obj']:7.1f} ({100*best_s1[1]['obj']/ev_u['obj']:5.1f}%) | viol={best_s1[1]['viol']:.2e} | feas={best_s1[1]['hit_feas']} | it={best_s1[1]['iters']}")
      print(f"  OURS Parseval-MM-Perc:   t={r_ours['t_ms']:7.1f}ms | obj={r_ours['obj']:7.1f} ({100*r_ours['obj']/ev_u['obj']:5.1f}%) | viol={r_ours['viol']:.2e} | feas={r_ours['hit_feas']} | it={r_ours['total_iters']}")
