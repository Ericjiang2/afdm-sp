import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def test_huang26_grid(inst):
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    # Try different beta0, rho0, and check if ANY 1-bit feasible point exists!
    for beta0 in [0.1, 0.5, 2.0, 10.0]:
        for rho0 in [1.5, 5.0]:
            t0 = time.perf_counter()
            rho = rho0
            xF = np.zeros((Ns, Nt), dtype=np.complex128)
            xT = proj_1bit(np.ones((Ns, Nt), dtype=np.complex128), eta)
            lam = np.zeros_like(xF)
            r_prev = np.inf
            for ell in range(100):
                base_F = lam + rho * xF
                nu = np.zeros((Ns, 2 * K))
                for it in range(100):
                    CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
                    zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
                    xT = proj_1bit(zT, eta)
                    GxT = np.fft.fft(xT, axis=0, norm='ortho')
                    cx = np.real(np.einsum('nki,ni->nk', C, GxT))
                    subg = gamma - cx
                    if np.max(subg) <= 1e-6:
                        break
                    nu = np.maximum(nu + (beta0 / (it + 1.0)**0.5) * subg, 0.0)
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
                    rho = min(2.0 * rho, 200.0)
                r_prev = r
                if r < 1e-4 and delta < 1e-4:
                    break
            dt = (time.perf_counter() - t0) * 1000.0
            ev = eval_solution(xT, inst)
            print(f"  ADMM beta0={beta0:4.1f} rho0={rho0:3.1f}: it={ell+1:3d} t={dt:6.1f}ms obj={ev['obj']:7.1f} viol={ev['viol']:.3e} min_m={ev['min_margin']:+.3f} r={r:.2e}")

def test_feasibility_only(inst):
    """Test how big a 1-bit CI margin is even achievable by minimizing max(gamma - Re(C G xT), 0)^2 via strong penalty!"""
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    # Direct dual ascent on min_{xT in X} -nu^T (Re(C G xT) - gamma) (pure feasibility, base_F = 0!)
    nu = np.ones((Ns, 2 * K))
    best_v = np.inf
    best_m = -1e9
    for it in range(500):
        CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
        xT = proj_1bit(np.fft.ifft(CH_nu, axis=0, norm='ortho'), eta)
        cx = np.real(np.einsum('nki,ni->nk', C, np.fft.fft(xT, axis=0, norm='ortho')))
        v = float(np.linalg.norm(np.maximum(gamma - cx, 0.0)))
        mm = float(np.min(cx - gamma))
        if v < best_v:
            best_v = v
            best_m = mm
        if v == 0.0:
            print(f"  Feasibility-only dual ascent hit 0 viol at iter {it}!")
            break
        nu = np.maximum(nu + (1.0 / np.sqrt(it + 1.0)) * (gamma - cx), 0.0)
    print(f"  Feasibility-only best: viol={best_v:.3e}, min_margin={best_m:+.3f} (gamma={gamma:.3f})")

def test_homotopy_alm(inst):
    """Homotopy ALM-SPG with increasing concave penalty lambda and/or margin buffer."""
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    for buf in [0.0, 0.3, 0.6, 1.0]:
        t0 = time.perf_counter()
        g_eff = gamma + buf
        xT = np.zeros((Ns, Nt), dtype=np.complex128)
        u = np.zeros((Ns, 2 * K))
        rho = 1.0
        for ell in range(25):
            lam_c = 0.5 * (1.25 ** ell)
            alpha = 0.05
            def fg(xT_c):
                xF = np.fft.fft(xT_c, axis=0, norm='ortho')
                cx = np.real(np.einsum('nki,ni->nk', C, xF))
                vio = np.maximum(g_eff - cx + u / rho, 0.0)
                Z = xT_c @ V.T
                Qx = Z @ np.conj(V)
                val = (-0.5 * float(np.sum(np.abs(Z)**2))
                       - 0.5 * lam_c * float(np.sum(np.abs(xT_c)**2))
                       + 0.5 * rho * float(np.sum(vio**2)))
                g_ci = -rho * np.fft.ifft(np.einsum('nki,nk->ni', np.conj(C), vio), axis=0, norm='ortho')
                return val, -Qx - lam_c * xT_c + g_ci, cx
            val, grad, _ = fg(xT)
            f_hist = [val]
            for m in range(40):
                x_p = np.clip(np.real(xT - grad), -eta, eta) + 1j * np.clip(np.imag(xT - grad), -eta, eta)
                if np.linalg.norm(x_p - xT) < 1e-3: break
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
            u = np.clip(np.maximum(u + rho * (g_eff - cx), 0.0), 0.0, 1e4)
            if float(np.max(np.maximum(g_eff - cx, 0.0))) > 1e-3:
                rho = min(rho * 2.0, 1e4)
        dt = (time.perf_counter() - t0) * 1000.0
        nonbin = int(np.sum((np.abs(np.abs(np.real(xT)) - eta) > 1e-3 * eta)) +
                     np.sum((np.abs(np.abs(np.imag(xT)) - eta) > 1e-3 * eta)))
        ev = eval_solution(proj_1bit(xT, eta), inst)
        print(f"  Homotopy ALM buf={buf:.1f}: t={dt:6.1f}ms nonbin={nonbin:3d} obj={ev['obj']:7.1f} viol={ev['viol']:.3e} min_m={ev['min_margin']:+.3f}")

for (Nt, Ns, K) in [(8, 32, 2), (32, 64, 6)]:
    print(f"\n=== Nt={Nt}, Ns={Ns}, K={K} ===")
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    test_feasibility_only(inst)
    if Nt == 8:
        test_huang26_grid(inst)
    test_homotopy_alm(inst)
