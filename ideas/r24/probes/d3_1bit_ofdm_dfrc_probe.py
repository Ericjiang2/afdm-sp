import time
import numpy as np
from scipy.special import erfcinv

def make_instance(Nt=16, Nr=16, Ns=32, K=4, M=3, P_dBm=20.0, sigc_dBm=0.0, eps_c=1e-4, seed=0):
    rng = np.random.default_rng(seed)
    P = 10.0 ** ((P_dBm - 30.0) / 10.0)  # Wait: Huang'26 sets P=20 dBm, sigc=0 dBm -> ratio P/sigc^2 = 100
    # Normalize sigc^2 = 1.0, P = 100.0 (exact same ratio 20 dB!)
    P = 100.0
    sigc2 = 1.0
    eta = np.sqrt(P / (2.0 * Nt))

    # Target angles and powers (Huang'26 Sec 4)
    thetas = np.deg2rad([-20.0, 0.0, 35.0][:M])
    alphas2 = np.array([0.2, 0.1, 0.5][:M])
    n_t = np.arange(Nt) - (Nt - 1) / 2.0
    n_r = np.arange(Nr) - (Nr - 1) / 2.0
    Q = np.zeros((Nt, Nt), dtype=np.complex128)
    for th, a2 in zip(thetas, alphas2):
        at = np.exp(-1j * np.pi * n_t * np.sin(th))
        ar = np.exp(-1j * np.pi * n_r * np.sin(th))
        dat = (-1j * np.pi * n_t * np.cos(th)) * at
        dar = (-1j * np.pi * n_r * np.cos(th)) * ar
        B = np.outer(dar, at.conj()) + np.outer(ar, dat.conj())
        Q += a2 * (B.conj().T @ B)
    # Normalize Q scale for clean numerics (doesn't change argmax)
    Q = Q / np.linalg.norm(Q, 2)

    # Channels hk,n ~ CN(0, I) and QPSK symbols
    H = (rng.standard_normal((Ns, K, Nt)) + 1j * rng.standard_normal((Ns, K, Nt))) / np.sqrt(2.0)
    qpsk = np.exp(1j * (np.pi / 4 + np.pi / 2 * rng.integers(0, 4, size=(Ns, K))))
    # Build C_n in C^{2K x Nt} such that Re(C_n x_F[n]) >= gamma
    # Huang'26 eq (4): H_tilde = [s_1 h_1, ..., s_K h_K]^H -> row k is s_k^* h_k^H
    # C_n = H_tilde kron [[tan(pi/4) - j], [tan(pi/4) + j]] = [ (1-j) s_k^* h_k^H ; (1+j) s_k^* h_k^H ]
    # Check: Re((1-j) s^* h^H x) = Re(z) + Im(z) >= gamma, Re((1+j) s^* h^H x) = Re(z) - Im(z) >= gamma
    # Wait: for QPSK, s^* h^H x rotated to positive real axis: decision region is |Im(z)| <= Re(z)*tan(pi/4) - margin
    # That is: Re(z) - Im(z) >= gamma and Re(z) + Im(z) >= gamma! Exact match!
    # Wait: for 1-bit QPSK, gamma = sigma_c * erfcinv(eps_c) / cos(pi/4) = sqrt(2) * erfcinv(eps_c)
    gamma = np.sqrt(sigc2) * erfcinv(eps_c) / np.cos(np.pi / 4.0)
    H_tilde = np.conj(qpsk)[:, :, None] * np.conj(H)  # wait: y = h^H x, so s^* h^H x -> H_tilde[n,k,:] = s^* h^H
    # Careful: in numpy, row @ x = sum_j row[j] x[j]. So row should be s^* * h.conj()!
    C = np.zeros((Ns, 2 * K, Nt), dtype=np.complex128)
    C[:, 0::2, :] = (1.0 - 1j) * H_tilde
    C[:, 1::2, :] = (1.0 + 1j) * H_tilde
    return dict(Nt=Nt, Nr=Nr, Ns=Ns, K=K, P=P, eta=eta, Q=Q, C=C, gamma=gamma)

def eval_solution(xT, inst):
    # xT: (Ns, Nt) complex
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    obj = 0.5 * float(np.real(np.sum(np.conj(xF) * (xF @ inst['Q'].T))))
    # Check CI: Re(C_n x_F[n])
    cx = np.real(np.einsum('nki,ni->nk', inst['C'], xF))
    min_margin = float(np.min(cx - inst['gamma']))
    viol = float(np.linalg.norm(np.maximum(inst['gamma'] - cx, 0.0)))
    is_1bit = (np.max(np.abs(np.abs(np.real(xT)) - inst['eta'])) < 1e-6 and
               np.max(np.abs(np.abs(np.imag(xT)) - inst['eta'])) < 1e-6)
    return dict(obj=obj, min_margin=min_margin, viol=viol, is_1bit=is_1bit)

def proj_1bit(z, eta):
    return eta * (np.where(np.real(z) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(z) >= 0, 1.0, -1.0))

def solve_huang26_admm(inst, max_outer=100, I_inner=30, beta0=0.5, rho0=1.5, rho_max=100.0):
    """Huang-Shao-Liu (arXiv:2609.36745) Alg. 1: Inexact ADMM with dual subgradient time-domain update."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    eQ, VQ = np.linalg.eigh(Q)
    zeta_max = float(eQ[-1])
    rho = max(rho0, 1.2 * zeta_max)

    # Init: random or feasible continuous? Paper doesn't specify exact init; use 1-bit sign of matched Q
    rng = np.random.default_rng(1)
    xT = proj_1bit(rng.standard_normal((Ns, Nt)) + 1j * rng.standard_normal((Ns, Nt)), eta)
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    r_prev = np.inf

    for ell in range(max_outer):
        # 1) Time-domain update via dual projected subgradient on nu >= 0 (Ns, 2K)
        # g_ell(nu): xT*(nu) = P_X( G^H (lam + rho xF + C^H nu) )
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        for it in range(I_inner):
            # C^H nu: shape (Ns, Nt)
            CH_nu = np.einsum('nki,nk->ni', np.conj(C), nu)
            zT = np.fft.ifft(base_F + CH_nu, axis=0, norm='ortho')
            xT = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT, axis=0, norm='ortho')
            cx = np.real(np.einsum('nki,ni->nk', C, GxT))
            subg = gamma - cx
            if np.max(subg) <= 1e-6:
                break
            step = beta0 / np.sqrt(it + 1.0)
            nu_new = np.maximum(nu + step * subg, 0.0)
            if np.linalg.norm(nu_new - nu) < 1e-5:
                nu = nu_new
                break
            nu = nu_new
        GxT = np.fft.fft(xT, axis=0, norm='ortho')

        # 2) Freq-domain update: N_s independent QPs min 0.5 x^H A x + Re(q^H x) s.t. Re(C_n x) >= gamma
        # A = rho I - Q; dual max_{mu>=0} -0.5 mu^T M mu + d^T mu via APG
        inv_e = 1.0 / (rho - eQ)
        A_inv = (VQ * inv_e[None, :]) @ VQ.conj().T  # Nt x Nt
        q_F = lam - rho * GxT  # (Ns, Nt)
        # M_n = Re(C_n A^{-1} C_n^H) (Ns, 2K, 2K)
        CAinv = np.einsum('nki,ij->nkj', C, A_inv)
        M_all = np.real(np.einsum('nkj,nlj->nkl', CAinv, np.conj(C)))
        d_all = np.real(np.einsum('nkj,nj->nk', CAinv, q_F)) + gamma
        # Lipschitz per subcarrier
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
        if r < 1e-3 and delta < 1e-4:
            break
    elapsed = time.perf_counter() - t0
    ev = eval_solution(xT, inst)
    ev['time_ms'] = elapsed * 1000.0
    ev['iters'] = ell + 1
    ev['r'] = r
    return ev

def solve_steelman_alm_spg(inst, lam_pen=2.0, max_outer=25, max_spg=80):
    """Textbook Steelman: Box-relaxed negative-L2 penalty + PHR-ALM + BB-SPG (Huang-Shao-Liu'26 Jul style) + sign round."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    # Objective in xT (using Parseval!): -0.5 sum_q xT[q]^H Q xT[q] - 0.5*lam_pen*||xT||^2
    # + 0.5*rho * ||max(gamma - Re(C G xT) + u/rho, 0)||^2
    # Box: Re(xT), Im(xT) in [-eta, eta]
    xT = np.zeros((Ns, Nt), dtype=np.complex128)
    u = np.zeros((Ns, 2 * K))
    rho = 1.0

    def fg(xT_c, u_c, rho_c, lam_c):
        xF = np.fft.fft(xT_c, axis=0, norm='ortho')
        cx = np.real(np.einsum('nki,ni->nk', C, xF))
        vio = np.maximum(gamma - cx + u_c / rho_c, 0.0)
        Qx = xT_c @ Q.T
        val = (-0.5 * float(np.real(np.sum(np.conj(xT_c) * Qx)))
               - 0.5 * lam_c * float(np.sum(np.abs(xT_c) ** 2))
               + 0.5 * rho_c * float(np.sum(vio ** 2)))
        # grad w.r.t. xT^* (Wirtinger * 2 -> Euclidean real/imag grad):
        # d/dxT [-0.5 xT^H Q xT] = -Q xT; d/dxT [0.5 rho ||max(gamma - Re(C G xT) + u/rho,0)||^2] = -rho G^H C^H vio
        CH_vio = np.einsum('nki,nk->ni', np.conj(C), vio)
        g_ci = -rho_c * np.fft.ifft(CH_vio, axis=0, norm='ortho')
        grad = -Qx - lam_c * xT_c + g_ci
        return val, grad, cx

    def box_proj(z):
        return np.clip(np.real(z), -eta, eta) + 1j * np.clip(np.imag(z), -eta, eta)

    for ell in range(max_outer):
        lam_c = lam_pen * min(1.0, (ell + 1) / 5.0)
        alpha = 0.05
        f_hist = []
        val, grad, _ = fg(xT, u, rho, lam_c)
        f_hist.append(val)
        for m in range(max_spg):
            # Projected grad check
            pg = box_proj(xT - grad) - xT
            if np.linalg.norm(pg) < 1e-4:
                break
            f_max = max(f_hist[-5:])
            step = alpha
            for _ in range(15):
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
        nonbin = int(np.sum((np.abs(np.abs(np.real(xT)) - eta) > 1e-3 * eta)) +
                     np.sum((np.abs(np.abs(np.imag(xT)) - eta) > 1e-3 * eta)))
        if vio_inf > 1e-3:
            rho = min(rho * 2.0, 1e4)
        if vio_inf < 1e-4 and nonbin == 0:
            break
    elapsed = time.perf_counter() - t0
    ev_cont = eval_solution(xT, inst)
    xT_bin = proj_1bit(xT, eta)
    ev_bin = eval_solution(xT_bin, inst)
    return dict(time_ms=elapsed*1000.0, nonbin=nonbin, total_bits=2*Ns*Nt,
                cont_obj=ev_cont['obj'], cont_viol=ev_cont['viol'],
                bin_obj=ev_bin['obj'], bin_viol=ev_bin['viol'], bin_min_margin=ev_bin['min_margin'])

if __name__ == "__main__":
    for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8)]:
      inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
      r_admm = solve_huang26_admm(inst, max_outer=60, I_inner=30)
      r_alm  = solve_steelman_alm_spg(inst, lam_pen=2.0, max_outer=25, max_spg=60)
      print(f"\n=== Nt={Nt}, Ns={Ns}, K={K} (bits={2*Nt*Ns}, CI={2*K*Ns}) ===")
      print(f"  Huang'26 ADMM:     time={r_admm['time_ms']:7.1f} ms | obj={r_admm['obj']:8.2f} | viol={r_admm['viol']:.3e} | min_m={r_admm['min_margin']:+.3f} | iters={r_admm['iters']} | r={r_admm['r']:.2e}")
      print(f"  Steelman ALM-SPG:  time={r_alm['time_ms']:7.1f} ms | nonbin={r_alm['nonbin']:4d}/{r_alm['total_bits']} | cont_obj={r_alm['cont_obj']:8.2f} (viol={r_alm['cont_viol']:.2e}) | rounded_obj={r_alm['bin_obj']:8.2f} | rounded_viol={r_alm['bin_viol']:.3e} (min_m={r_alm['bin_min_margin']:+.3f})")
