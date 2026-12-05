import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def solve_huang26_tuned(inst, max_outer=100, I_inner=50, beta0=0.05, rho0=2.0, rho_max=200.0):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    rho = max(rho0, 1.5 * float(eQ[-1]))
    # Better init: continuous ZF-like or zero
    xF = np.zeros((Ns, Nt), dtype=np.complex128)
    xT = proj_1bit(np.ones((Ns, Nt), dtype=np.complex128), eta)
    lam = np.zeros_like(xF)
    r_prev = np.inf
    nu = np.zeros((Ns, 2 * K))
    for ell in range(max_outer):
        base_F = lam + rho * xF
        # Warm-start nu or reset? Paper Alg 1 line 4 says nu^(ell,0) <- 0
        nu = np.zeros((Ns, 2 * K))
        best_xT = xT
        best_viol = np.inf
        for it in range(I_inner):
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            subg = gamma - cx
            v = float(np.linalg.norm(np.maximum(subg, 0.0)))
            if v < best_viol:
                best_viol = v
                best_xT = xT_cur
            if v <= 1e-6:
                xT = xT_cur
                break
            # Polyak-like or diminishing step size scaled by rho
            step = beta0 * rho / np.sqrt(it + 1.0)
            nu = np.maximum(nu + step * subg, 0.0)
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
        for _ in range(50):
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
        if r < 1e-3 and best_viol < 1e-4:
            break
    elapsed = time.perf_counter() - t0
    ev = eval_solution(xT, inst)
    ev['time_ms'] = elapsed * 1000.0
    ev['iters'] = ell + 1
    ev['r'] = r
    return ev

def greedy_1flip_repair_and_ascent(xT_init, inst, max_passes=5, weight_viol=1e3):
    """Fast incremental O(K*Ns) per accepted flip greedy 1-bit repair + FIM ascent."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    xT = xT_init.copy()
    # Low-rank factor of Q
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = (np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T)  # (R, Nt)
    Qdiag = np.real(np.diag(Q))
    Z = xT @ V.T  # wait: V @ xT[q] -> Z[q] = xT[q] @ V.T, shape (Ns, R)
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    cx = np.real(np.einsum('nki,ni->nk', C, xF))  # (Ns, 2K)
    # Precompute DFT phases E[q, n] = exp(-2j pi n q / Ns) / sqrt(Ns)
    n_idx = np.arange(Ns)
    E = np.exp(-2j * np.pi * np.outer(n_idx, n_idx) / Ns) / np.sqrt(Ns)  # (Ns, Ns)

    flips = 0
    for p in range(max_passes):
        changed = 0
        # Compute gradient of violation penalty to prioritize entries!
        vio = np.maximum(gamma - cx, 0.0)
        # If feasible, just do FIM-improving feasible flips on subset? Let's sweep all or violated-guided
        for a in range(Nt):
            Ca = C[:, :, a]  # (Ns, 2K)
            va = V[:, a]     # (R,)
            qaa = Qdiag[a]
            for q in range(Ns):
                # Check both real and imag flip
                eq = E[q, :, None]  # (Ns, 1)
                c_shift = Ca * eq   # (Ns, 2K)
                for is_imag in (False, True):
                    if not is_imag:
                        delta = -2.0 * np.real(xT[q, a])
                        dcx = delta * np.real(c_shift)
                        dfim = np.real(np.conj(delta) * np.vdot(va, Z[q])) + 0.5 * (delta * delta) * qaa
                    else:
                        d_im = -2.0 * np.imag(xT[q, a])
                        delta = 1j * d_im
                        dcx = -d_im * np.imag(c_shift)
                        dfim = np.real(np.conj(delta) * np.vdot(va, Z[q])) + 0.5 * (d_im * d_im) * qaa
                    # Wait: check sign of Re(1j * d_im * c_shift) = -d_im * Im(c_shift) - YES!
                    # Check FIM sign: Z[q] = V @ xT[q], so (Q xT[q])_a = (V^H Z[q])_a = sum_r conj(V[r,a]) Z[q,r] = vdot(va, Z[q])!
                    # Wait: np.vdot(va, Z[q]) = sum conj(va) * Z[q] = (V^H Z[q])_a! YES!
                    cx_new = cx + dcx
                    v_old = float(np.sum(np.maximum(gamma - cx, 0.0) ** 2))
                    v_new = float(np.sum(np.maximum(gamma - cx_new, 0.0) ** 2))
                    # Accept if strictly reduces violation (when infeasible) or stays feasible & improves FIM
                    if (v_old > 1e-12 and v_new < v_old - 1e-12) or (v_old <= 1e-12 and v_new <= 1e-12 and dfim > 1e-9):
                        xT[q, a] += delta
                        Z[q] += delta * va
                        cx = cx_new
                        changed += 1
                        flips += 1
        if changed == 0:
            break
    elapsed = time.perf_counter() - t0
    ev = eval_solution(xT, inst)
    ev['repair_ms'] = elapsed * 1000.0
    ev['flips'] = flips
    return ev

def solve_fast_alm_spg(inst, lam_pen=2.0, max_outer=20, max_spg=50):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    xT = np.zeros((Ns, Nt), dtype=np.complex128)
    u = np.zeros((Ns, 2 * K))
    rho = 1.0

    def fg(xT_c, u_c, rho_c, lam_c):
        xF = np.fft.fft(xT_c, axis=0, norm='ortho')
        cx = np.real(np.einsum('nki,ni->nk', C, xF))
        vio = np.maximum(gamma - cx + u_c / rho_c, 0.0)
        Z = xT_c @ V.T
        Qx = Z @ np.conj(V)
        val = (-0.5 * float(np.sum(np.abs(Z) ** 2))
               - 0.5 * lam_c * float(np.sum(np.abs(xT_c) ** 2))
               + 0.5 * rho_c * float(np.sum(vio ** 2)))
        CH_vio = np.einsum('nki,nk->ni', np.conj(C), vio)
        g_ci = -rho_c * np.fft.ifft(CH_vio, axis=0, norm='ortho')
        grad = -Qx - lam_c * xT_c + g_ci
        return val, grad, cx

    def box_proj(z):
        return np.clip(np.real(z), -eta, eta) + 1j * np.clip(np.imag(z), -eta, eta)

    for ell in range(max_outer):
        lam_c = lam_pen * min(1.0, (ell + 1) / 5.0)
        alpha = 0.05
        val, grad, _ = fg(xT, u, rho, lam_c)
        f_hist = [val]
        for m in range(max_spg):
            pg = box_proj(xT - grad) - xT
            if np.linalg.norm(pg) < 1e-3:
                break
            f_max = max(f_hist[-5:])
            step = alpha
            for _ in range(12):
                x_new = box_proj(xT - step * grad)
                dx = x_new - xT
                v_new, g_new, _ = fg(x_new, u, rho, lam_c)
                if v_new <= f_max + 1e-4 * float(np.real(np.sum(np.conj(grad) * dx))):
                    break
                step *= 0.5
            dg = g_new - grad
            sy = float(np.real(np.sum(np.conj(dx) * dg)))
            ss = float(np.sum(np.abs(dx) ** 2))
            alpha = np.clip(ss / sy, 1e-6, 1e2) if sy > 1e-12 else 1.0
            xT, val, grad = x_new, v_new, g_new
            f_hist.append(val)
        _, _, cx = fg(xT, u, rho, lam_c)
        u = np.clip(np.maximum(u + rho * (gamma - cx), 0.0), 0.0, 1e4)
        vio_inf = float(np.max(np.maximum(gamma - cx, 0.0)))
        if vio_inf > 1e-3:
            rho = min(rho * 2.0, 1e4)
        if vio_inf < 1e-4:
            nonbin = int(np.sum((np.abs(np.abs(np.real(xT)) - eta) > 1e-3 * eta)) +
                         np.sum((np.abs(np.abs(np.imag(xT)) - eta) > 1e-3 * eta)))
            if nonbin == 0:
                break
    elapsed = time.perf_counter() - t0
    return xT, elapsed * 1000.0

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    r_admm = solve_huang26_tuned(inst, max_outer=80, I_inner=50, beta0=0.05)
    xT_cont, t_alm = solve_fast_alm_spg(inst)
    xT_bin = proj_1bit(xT_cont, inst['eta'])
    ev_raw = eval_solution(xT_bin, inst)
    ev_rep = greedy_1flip_repair_and_ascent(xT_bin, inst, max_passes=2)
    print(f"\n=== Nt={Nt}, Ns={Ns}, K={K} ===")
    print(f"  Huang'26 ADMM (tuned): t={r_admm['time_ms']:6.1f} ms | obj={r_admm['obj']:7.1f} | viol={r_admm['viol']:.3e} | min_m={r_admm['min_margin']:+.3f}")
    print(f"  Fast ALM-SPG + round:  t={t_alm:6.1f} ms | obj={ev_raw['obj']:7.1f} | viol={ev_raw['viol']:.3e} | min_m={ev_raw['min_margin']:+.3f}")
    print(f"  + 1-flip repair (2p):  t={t_alm+ev_rep['repair_ms']:6.1f} ms (rep={ev_rep['repair_ms']:.1f}ms, flips={ev_rep['flips']}) | obj={ev_rep['obj']:7.1f} | viol={ev_rep['viol']:.3e} | min_m={ev_rep['min_margin']:+.3f}")
