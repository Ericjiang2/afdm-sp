import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit

def test_pure_perceptron(inst, max_it=400):
    """Pure 1-bit Perceptron feasibility test (bT = 0, nu_0 = 0, positive-only update)."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    nu = np.zeros((Ns, 2 * K))
    # Initialize with 1 step so wT != 0
    nu[:] = 1.0
    best_v = np.inf
    best_xT = None
    for it in range(max_it):
        CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
        xT = proj_1bit(np.fft.ifft(CH_nu, axis=0, norm='ortho'), eta)
        cx = np.real(np.einsum('nki,ni->nk', C, np.fft.fft(xT, axis=0, norm='ortho')))
        vio = np.maximum(gamma - cx, 0.0)
        v = float(np.linalg.norm(vio))
        if v < best_v:
            best_v = v
            best_xT = xT
        if v <= 1e-9:
            break
        nu += vio
    dt = (time.perf_counter() - t0) * 1000.0
    ev = eval_solution(best_xT, inst)
    return dict(it=it+1, t_ms=dt, viol=ev['viol'], min_m=ev['min_margin'], obj=ev['obj'])

def solve_adaptive_margin_admm(inst, max_outer=40, rho=1.5, comp_step=0.7):
    """
    Fast Splitting ADMM (1 FFT pair per iter!) with:
      - Frequency-domain exact projection onto Re(C_n x_F[n]) >= g_eff[n] via closed-form/5-step dual APG
      - Time-domain Parseval sensing step + concave push onto [-eta, eta]
      - Closed-loop quantization-residual margin adaptation on g_eff!
    Wait: Compare continuous-box ADMM with closed-loop g_eff vs hard-1bit ADMM with closed-loop g_eff!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    # Precompute M_n = Re(C_n C_n^H) (Ns, 2K, 2K) -> ONLY ONCE! (Because Q is in time domain via Parseval!)
    M_all = np.real(np.einsum('nki,nli->nkl', C, np.conj(C)))
    L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
    inv_L = 1.0 / L_all[:, None]

    # Init from dominant eig of Q
    v0 = VQ[:, -1]
    xT = np.tile(proj_1bit(v0, eta)[None, :], (Ns, 1))
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    u_dual = np.zeros_like(xF)  # scaled dual lambda / rho
    mu = np.zeros((Ns, 2 * K))
    g_eff = np.full((Ns, 2 * K), gamma)
    best_feas = None
    best_any = None

    for it in range(max_outer):
        # 1) Frequency-domain projection: min 0.5 ||xF - (GxT - u)||^2 s.t. Re(C_n xF[n]) >= g_eff[n]
        # Dual: min_{mu >= 0} 0.5 mu^T M mu - mu^T (g_eff - Re(C z_F)) where z_F = GxT - u
        # Warm-started FISTA (10 steps, NO FFTs, tiny 2K x 2K matvecs!)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        zF = GxT - u_dual
        d_all = g_eff - np.real(np.einsum('nki,ni->nk', C, zF))
        y_mu = mu
        t_f = 1.0
        for _ in range(15):
            grad = np.einsum('nkl,nl->nk', M_all, y_mu) - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_f * t_f))
            y_mu = mu_next + ((t_f - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_f = t_next
        xF = zF + np.einsum('nki,nk->ni', np.conj(C), mu)

        # 2) Time-domain update (PARSEVAL!): min_{xT in [-eta, eta]} -0.5 xT^H Q xT - 0.5*lam_c*||xT||^2 + 0.5*rho*||xT - G^H(xF + u)||^2
        # Linearized MM on -0.5 xT^H Q xT - 0.5 lam_c ||xT||^2 -> 1-line CLOSED FORM!
        # Wait: exact quadratic min: (rho I - Q - lam_c I) xT = rho zT, or gradient/MM step:
        zT = np.fft.ifft(xF + u_dual, axis=0, norm='ortho')
        QxT = (xT @ V.T) @ np.conj(V)
        lam_c = 0.3 * rho * min(1.0, (it + 1) / 10.0)
        # MM majorizer of -0.5 x^H Q x - 0.5 lam_c ||x||^2 at xT: -(Q xT + lam_c xT)^H x
        # So min 0.5 rho ||x - zT||^2 - Re<(QxT + lam_c xT), x> => x = clip(zT + (QxT + lam_c xT)/rho, -eta, eta)
        wT = zT + (QxT + lam_c * xT) / rho
        xT = np.clip(np.real(wT), -eta, eta) + 1j * np.clip(np.imag(wT), -eta, eta)

        # 3) Dual update
        GxT_new = np.fft.fft(xT, axis=0, norm='ortho')
        u_dual = u_dual + (xF - GxT_new)

        # 4) Check 1-bit rounded candidate & update closed-loop margin compensation every 2 iters
        if it >= 3:
            xT_bin = proj_1bit(wT, eta)
            xF_bin = np.fft.fft(xT_bin, axis=0, norm='ortho')
            cx_bin = np.real(np.einsum('nki,ni->nk', C, xF_bin))
            vio_vec = np.maximum(gamma - cx_bin, 0.0)
            v_bin = float(np.linalg.norm(vio_vec))
            obj_bin = 0.5 * float(np.sum(np.abs(xT_bin @ V.T)**2))
            if best_any is None or v_bin < best_any[0]:
                best_any = (v_bin, obj_bin, xT_bin.copy())
            if v_bin <= 1e-9:
                if best_feas is None or obj_bin > best_feas[0]:
                    best_feas = (obj_bin, xT_bin.copy())
                # Gently relax margin where excessive
                excess = np.maximum(cx_bin - gamma, 0.0)
                g_eff = np.maximum(gamma, g_eff - 0.15 * np.minimum(excess, g_eff - gamma))
            else:
                g_eff = g_eff + comp_step * vio_vec

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[2]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    rp = test_pure_perceptron(inst, max_it=400)
    ra = solve_adaptive_margin_admm(inst, max_outer=50, rho=1.5, comp_step=0.6)
    print(f"\n=== Nt={Nt:2d}, Ns={Ns:3d}, K={K} (bits={2*Nt*Ns:5d}, CI={2*K*Ns:4d}) ===")
    print(f"  Pure Perceptron (b=0): it={rp['it']:3d} t={rp['t_ms']:6.1f} ms | obj={rp['obj']:7.1f} | viol={rp['viol']:.3e} | min_m={rp['min_m']:+.3f}")
    print(f"  Adaptive-Margin ADMM:  it= 50 t={ra['t_ms']:6.1f} ms | obj={ra['obj']:7.1f} | viol={ra['viol']:.3e} | min_m={ra['min_margin']:+.3f} | feas={ra['hit_feas']}")
