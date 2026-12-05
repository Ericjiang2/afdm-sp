import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def solve_unquantized_box(inst, max_outer=15, max_spg=40):
    """Unquantized conv(X) relaxation: lam_pen=0."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    # Init with dominant eigenvector of Q per time slot
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    u = np.zeros((Ns, 2 * K))
    rho = 1.0
    for ell in range(max_outer):
        alpha = 0.05
        def fg(xT_c):
            xF = np.fft.fft(xT_c, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, xF))
            vio = np.maximum(gamma - cx + u / rho, 0.0)
            Z = xT_c @ V.T
            Qx = Z @ np.conj(V)
            val = -0.5 * float(np.sum(np.abs(Z)**2)) + 0.5 * rho * float(np.sum(vio**2))
            g_ci = -rho * np.fft.ifft(np.einsum('nki,nk->ni', np.conj(C), vio), axis=0, norm='ortho')
            return val, -Qx + g_ci, cx
        val, grad, _ = fg(xT)
        f_hist = [val]
        for m in range(max_spg):
            xp = np.clip(np.real(xT - grad), -eta, eta) + 1j * np.clip(np.imag(xT - grad), -eta, eta)
            if np.linalg.norm(xp - xT) < 1e-3: break
            f_max = max(f_hist[-5:])
            step = alpha
            for _ in range(10):
                xn = np.clip(np.real(xT - step*grad), -eta, eta) + 1j * np.clip(np.imag(xT - step*grad), -eta, eta)
                dx = xn - xT
                vn, gn, _ = fg(xn)
                if vn <= f_max + 1e-4 * float(np.real(np.sum(np.conj(grad) * dx))): break
                step *= 0.5
            dg = gn - grad
            sy = float(np.real(np.sum(np.conj(dx) * dg)))
            ss = float(np.sum(np.abs(dx)**2))
            alpha = np.clip(ss / sy, 1e-6, 1e2) if sy > 1e-12 else 1.0
            xT, val, grad = xn, vn, gn
            f_hist.append(val)
        _, _, cx = fg(xT)
        u = np.clip(np.maximum(u + rho * (gamma - cx), 0.0), 0.0, 1e4)
        vio_inf = float(np.max(np.maximum(gamma - cx, 0.0)))
        if vio_inf > 1e-3:
            rho = min(rho * 2.0, 1e4)
        elif vio_inf < 1e-4:
            break
    dt = (time.perf_counter() - t0) * 1000.0
    return xT, dt

def solve_huang26_warm(inst, xT_init=None, max_outer=100, I_inner=100, beta0=10.0, rho0=2.0, rho_max=200.0):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    rho = max(rho0, 1.05 * float(eQ[-1]))
    if xT_init is None:
        v0 = VQ[:, -1]
        xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    else:
        xT = xT_init.copy()
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    r_prev = np.inf
    for ell in range(max_outer):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        for it in range(I_inner):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
            xT = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            subg = gamma - cx
            if np.max(subg) <= 1e-6:
                break
            nu = np.maximum(nu + (beta0 / np.sqrt(it + 1.0)) * subg, 0.0)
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
        for _ in range(40):
            grad = np.einsum('nkl,nl->nk', M_all, y_mu) - d_all
            mu_next = np.maximum(y_mu - grad / L_all[:, None], 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        CH_mu = np.einsum('nki,nk->ni', np.conj(C), mu)
        xF = (CH_mu - q_F) @ A_inv.T
        r = float(np.linalg.norm(xF - GxT))
        cxT = np.real(np.einsum('nki,ni->nk', C, GxT))
        delta = float(np.linalg.norm(np.maximum(gamma - cxT, 0.0)))
        lam = lam + rho * (xF - GxT)
        if r > 0.9 * r_prev:
            rho = min(2.0 * rho, rho_max)
        r_prev = r
        if r < 1e-4 and delta < 1e-4:
            break
    dt = (time.perf_counter() - t0) * 1000.0
    ev = eval_solution(xT, inst)
    ev['time_ms'] = dt
    ev['iters'] = ell + 1
    ev['r'] = r
    return ev

if __name__ == "__main__":
  for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8)]:
      inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
      xT_unq, t_unq = solve_unquantized_box(inst)
      ev_unq = eval_solution(xT_unq, inst)
      print(f"\n=== Nt={Nt}, Ns={Ns}, K={K} (Unq: t={t_unq:.1f}ms, obj={ev_unq['obj']:.1f}, viol={ev_unq['viol']:.2e}) ===")
      for init_name, init_x in [("eigQ", None), ("warm_unq", xT_unq)]:
          best = None
          for beta0 in [2.0, 5.0, 10.0, 25.0]:
              for rho0 in [1.5, 5.0]:
                  res = solve_huang26_warm(inst, xT_init=init_x, max_outer=60, I_inner=80, beta0=beta0, rho0=rho0)
                  if best is None or (res['viol'] < 1e-3 and (best[2]['viol'] >= 1e-3 or res['obj'] > best[2]['obj'])) or (best[2]['viol'] >= 1e-3 and res['viol'] < best[2]['viol']):
                      best = (beta0, rho0, res)
          b0, r0, res = best
          print(f"  Huang'26 ({init_name:8s}, b={b0:4.1f}, r0={r0:3.1f}): it={res['iters']:2d} t={res['time_ms']:7.1f}ms obj={res['obj']:7.1f} ({100*res['obj']/ev_unq['obj']:5.1f}% unq) viol={res['viol']:.3e} min_m={res['min_margin']:+.3f}")
