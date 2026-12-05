import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3s_true_crb_pdca_probe import build_per_target_V, solve_crb_pdca_mm
from d3t_steelman_crb_stress_probe import make_custom_instance, solve_s1_crb_admm


def compute_exact_crb_exact_alphas(xTs, insts, thetas, alphas2, L_sym=None):
    M = len(thetas)
    L = len(xTs)
    Nt, Ns = insts[0]['Nt'], insts[0]['Ns']
    alphas = np.sqrt(np.array(alphas2)) * np.exp(1j * np.array([0.3, -1.1, 0.8])[:M])
    df, Tsym = 15e3, 1.0 / 15e3
    taus = np.array([1.2e-6, 2.5e-6, 3.8e-6])[:M]
    vs = np.array([120.0, -250.0, 310.0])[:M]
    n_t = np.arange(Nt) - (Nt - 1) / 2.0
    at = np.exp(-1j * np.pi * np.outer(n_t, np.sin(thetas)))
    ar = at
    dat = (-1j * np.pi * np.outer(n_t, np.cos(thetas))) * at
    dar = dat
    F_mat = np.zeros((5 * M, 5 * M))
    n_idx = np.arange(Ns)
    for l_i in range(L):
        xF = np.fft.fft(xTs[l_i], axis=0, norm='ortho')
        atH_x = xF @ np.conj(at)
        datH_x = xF @ np.conj(dat)
        ph = np.exp(-1j * 2 * np.pi * np.outer(n_idx * df, taus) + 1j * 2 * np.pi * l_i * Tsym * vs[None, :])
        J = np.empty((5 * M, Ns * Nt), dtype=np.complex128)
        for m in range(M):
            base_s = (ph[:, m] * atH_x[:, m])[:, None] * ar[:, m][None, :]
            J[m] = (alphas[m] * ((ph[:, m] * atH_x[:, m])[:, None] * dar[:, m][None, :]
                                 + (ph[:, m] * datH_x[:, m])[:, None] * ar[:, m][None, :])).ravel()
            J[M + m] = (alphas[m] * (-1j * 2 * np.pi * n_idx * df)[:, None] * base_s).ravel()
            J[2 * M + m] = (alphas[m] * (1j * 2 * np.pi * l_i * Tsym) * base_s).ravel()
            J[3 * M + m] = base_s.ravel()
            J[4 * M + m] = (1j * base_s).ravel()
        F_mat += (2.0 / 0.1) * np.real(J @ J.conj().T)
    F_tt, F_te, F_ee = F_mat[:M, :M], F_mat[:M, M:], F_mat[M:, M:]
    ds = np.sqrt(np.maximum(np.diag(F_ee), 1e-30))
    efim = F_tt - (F_te / ds[None, :]) @ np.linalg.solve(F_ee / np.outer(ds, ds), (F_te / ds[None, :]).T)
    rcrb_efim = float(np.rad2deg(np.sqrt(np.trace(np.linalg.inv(efim)))))
    rcrb_diag = float(np.rad2deg(np.sqrt(np.sum(1.0 / np.diag(F_tt)))))
    return rcrb_efim, rcrb_diag, float(np.trace(F_tt)), np.diag(F_tt)


def solve_s1_crb_turbo(inst, Vs, rho0=1.05, max_outer=12, I_inner=50, I_apg=15, step_ratio=0.22):
    """
    Brutal Steelman A: Huang'26 ADMM upgraded with EVERYTHING:
      - Harmonic-CRB reweighting
      - Balanced time-sharing init
      - Woodbury low-rank A^{-1}
      - Diagonal preconditioning D_inv + warm-start nu + positive-only Perceptron in time-domain step!
      - Tuned early stopping (max_outer=12, I_apg=15)!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    Qs = [Vm.conj().T @ Vm for Vm in Vs]
    w_static = 1.0 / (norms ** 2)
    Q_cur = sum(w_static[m] * Qs[m] for m in range(M))
    Q_cur = Q_cur / np.linalg.norm(Q_cur, 2)

    inv_n = 1.0 / norms
    probs = inv_n / np.sum(inv_n)
    counts = np.maximum(1, np.round(probs * Ns).astype(int))
    counts[np.argmax(counts)] += Ns - int(np.sum(counts))
    xT = np.empty((Ns, Nt), dtype=np.complex128)
    pos = 0
    for m in range(M):
        _, _, Vh = np.linalg.svd(Vs[m], full_matrices=False)
        xT[pos:pos + counts[m]] = proj_1bit(Vh[0].conj(), eta)[None, :]
        pos += counts[m]

    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    rho = rho0 * 1.0
    rho_max = 100.0
    r_prev = np.inf
    best_feas = None
    best_any = None

    eQ, VQ = np.linalg.eigh(Q_cur)
    keep = eQ > 1e-10
    e_pos, V_pos = eQ[keep], VQ[:, keep]
    D_inv = 1.0 / np.maximum(np.sum(np.abs(C)**2, axis=2), 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    nu = np.zeros((Ns, 2 * K))
    dT = np.zeros_like(xT)
    for ell in range(max_outer):
        base_T = np.fft.ifft(lam + rho * xF, axis=0, norm='ortho')
        b_rms = float(np.sqrt(np.mean(np.abs(base_T)**2))) + 1e-12
        # Decay warm-started nu gently to match new outer step
        nu *= 0.75
        dT *= 0.75
        step = (step_ratio * b_rms * sqrt_Nt) * D_inv
        best_v = np.inf
        best_xT_in = xT
        for it in range(I_inner):
            xT_cur = proj_1bit(base_T + dT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = fast_C_xF(C, GxT)
            vio = np.maximum(gamma - cx, 0.0)
            v = float(np.max(vio))
            if v < best_v:
                best_v = v
                best_xT_in = xT_cur
            if v <= 1e-9:
                xT = xT_cur
                break
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
        else:
            xT = best_xT_in
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        Fm = np.array([float(np.sum(np.abs(xT @ Vs_T[m])**2)) + 1e-12 for m in range(M)])
        surr = float(np.sum(1.0 / Fm))
        if best_any is None or best_v < best_any[0]:
            best_any = (best_v, xT.copy())
        if best_v <= 1e-9:
            if best_feas is None or surr < best_feas[0]:
                best_feas = (surr, xT.copy())

        if ell % 3 == 2:
            w = 1.0 / (Fm ** 2)
            Q_cur = sum(w[m] * Qs[m] for m in range(M))
            Q_cur = Q_cur / (np.linalg.norm(Q_cur, 2) + 1e-30)
            eQ, VQ = np.linalg.eigh(Q_cur)
            keep = eQ > 1e-10
            e_pos, V_pos = eQ[keep], VQ[:, keep]
            rho = max(rho, rho0 * float(e_pos[-1]))

        q_F = lam - rho * GxT
        w_e = e_pos / (rho * (rho - e_pos))
        CV = np.matmul(C, V_pos)
        M_all = np.real((1.0 / rho) * np.matmul(C, np.swapaxes(C_conj, 1, 2))
                        + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
        qV = q_F @ V_pos.conj()
        Ainv_q = (1.0 / rho) * q_F + (qV * w_e[None, :]) @ V_pos.T
        d_all = fast_C_xF(C, Ainv_q) + gamma
        L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
        inv_L = 1.0 / L_all[:, None]
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(I_apg):
            grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        rhs = fast_CH_nu(C_conj, mu) - q_F
        rV = rhs @ V_pos.conj()
        xF = (1.0 / rho) * rhs + (rV * w_e[None, :]) @ V_pos.T
        r = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if r > 0.95 * r_prev:
            rho = min(1.5 * rho, rho_max)
        r_prev = r
        if r < 1e-3 and best_v <= 1e-9:
            break

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), xT=x_out)
    return ev


def solve_box_penalty_alm_spg(inst, Vs, n_outer=15, n_inner=40, pen_bin=0.5, repair=True):
    """
    Brutal Steelman B: Wu-Liu-Masouros (JSAC'25) / Huang-Shao-Liu (Jul'26) continuous box relaxation +
    concave quadratic binary penalty (-pen_bin/2 * ||x_T||^2) + Parseval Harmonic-CRB via PHR-ALM + BB-SPG!
    Optional 1-pass Perceptron rounding repair if rounding violates CI!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

    # Same balanced init
    inv_n = 1.0 / norms
    probs = inv_n / np.sum(inv_n)
    counts = np.maximum(1, np.round(probs * Ns).astype(int))
    counts[np.argmax(counts)] += Ns - int(np.sum(counts))
    xT = np.empty((Ns, Nt), dtype=np.complex128)
    pos = 0
    for m in range(M):
        _, _, Vh = np.linalg.svd(Vs[m], full_matrices=False)
        xT[pos:pos + counts[m]] = proj_1bit(Vh[0].conj(), eta)[None, :]
        pos += counts[m]

    def proj_box(z):
        return np.clip(z.real, -eta, eta) + 1j * np.clip(z.imag, -eta, eta)

    # Scale objective so gradient is O(1)
    F0 = np.array([float(np.sum(np.abs(xT @ Vs_T[m])**2)) + 1e-12 for m in range(M)])
    obj_scale = 1.0 / float(np.sum(1.0 / F0))

    lam = np.zeros((Ns, 2 * K))
    rho = 1.0
    pb = 0.0
    for out_it in range(n_outer):
        # Escalate binary penalty after first 3 outer iters
        if out_it >= 3:
            pb = pen_bin * (1.3 ** (out_it - 3))
        step = 0.05
        prev_x = None
        prev_g = None
        for it in range(n_inner):
            GxT = np.fft.fft(xT, axis=0, norm='ortho')
            cx = fast_C_xF(C, GxT)
            eff = np.maximum(lam + rho * (gamma - cx), 0.0)
            # Grad of ALM CI penalty wrt xT^*: -G^H C^H eff
            g_ci = -np.fft.ifft(fast_CH_nu(C_conj, eff), axis=0, norm='ortho')
            # Grad of obj_scale * sum 1/Fm - pb/2 ||xT||^2 wrt xT^*
            g_crb = np.zeros_like(xT)
            for m in range(M):
                Zm = xT @ Vs_T[m]
                Fm = float(np.sum(np.abs(Zm)**2)) + 1e-12
                g_crb -= (obj_scale / (Fm ** 2)) * (Zm @ Vs_conj[m])
            g = g_ci + g_crb - pb * xT
            if prev_x is not None:
                dx = xT - prev_x
                dg = g - prev_g
                num = float(np.real(np.vdot(dx, dx)))
                den = float(np.real(np.vdot(dx, dg)))
                if den > 1e-12:
                    step = np.clip(num / den, 1e-5, 2.0)
            prev_x = xT.copy()
            prev_g = g.copy()
            xT = proj_box(xT - step * g)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        cx = fast_C_xF(C, GxT)
        vio_box = np.maximum(gamma - cx, 0.0)
        lam = np.maximum(lam + rho * (gamma - cx), 0.0)
        if float(np.max(vio_box)) > 1e-3:
            rho = min(rho * 2.0, 200.0)

    # Check fractionality before rounding
    frac_cnt = int(np.sum(np.abs(np.abs(xT.real) - eta) > 1e-3 * eta)
                   + np.sum(np.abs(np.abs(xT.imag) - eta) > 1e-3 * eta))
    x_bin = proj_1bit(xT, eta)
    Gx = np.fft.fft(x_bin, axis=0, norm='ortho')
    vio = np.maximum(gamma - fast_C_xF(C, Gx), 0.0)
    hit = float(np.max(vio)) <= 1e-9
    if repair and not hit:
        # Try 1-pass positive-only Perceptron repair from xT!
        D_inv = 1.0 / np.maximum(np.sum(np.abs(C)**2, axis=2), 1e-6)
        b_rms = float(np.sqrt(np.mean(np.abs(xT)**2))) + 1e-12
        step_p = (0.22 * b_rms * np.sqrt(Nt)) * D_inv
        dT = np.zeros_like(xT)
        for _ in range(120):
            x_bin = proj_1bit(xT + dT, eta)
            Gx = np.fft.fft(x_bin, axis=0, norm='ortho')
            vio = np.maximum(gamma - fast_C_xF(C, Gx), 0.0)
            if float(np.max(vio)) <= 1e-9:
                hit = True
                break
            dT += np.fft.ifft(fast_CH_nu(C_conj, step_p * vio), axis=0, norm='ortho')
    dt = (time.perf_counter() - t0) * 1000.0
    ev = eval_solution(x_bin, inst)
    ev.update(t_ms=dt, hit_feas=hit, xT=x_bin, frac_cnt=frac_cnt, x_box=xT)
    return ev


def solve_unquantized_crb(inst, Vs, n_outer=15, n_inner=40):
    """Continuous box lower bound (no 1-bit quantization, no binary penalty)."""
    r = solve_box_penalty_alm_spg(inst, Vs, n_outer=n_outer, n_inner=n_inner, pen_bin=0.0, repair=False)
    Gx = np.fft.fft(r['x_box'], axis=0, norm='ortho')
    vio = float(np.max(np.maximum(inst['gamma'] - fast_C_xF(inst['C'], Gx), 0.0)))
    return r['x_box'], vio, r['t_ms']


if __name__ == "__main__":
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    scenarios = [
        ("Nt=16 Ns=32 K=4 QPSK 20dB Unequal", 16, 32, 4, [0.2, 0.1, 0.5], 4, 100.0),
        ("Nt=32 Ns=64 K=6 QPSK 20dB Unequal", 32, 64, 6, [0.2, 0.1, 0.5], 4, 100.0),
        ("Nt=32 Ns=64 K=4 8PSK 20dB Unequal", 32, 64, 4, [0.2, 0.1, 0.5], 8, 100.0),
        ("Nt=64 Ns=64 K=8 QPSK 20dB Unequal", 64, 64, 8, [0.2, 0.1, 0.5], 4, 100.0),
    ]
    for title, Nt, Ns, K, a2, psk, P in scenarios:
        L = 5
        insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=P, seed=500 + l) for l in range(L)]
        Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
        print(f"\n=== {title} ===")
        # Unquantized lower bound
        x_unq = []
        v_unq = []
        for inst in insts:
            xb, vb, _ = solve_unquantized_crb(inst, Vs, n_outer=12, n_inner=40)
            x_unq.append(xb); v_unq.append(vb)
        rcrb_u, rdiag_u, trF_u, _ = compute_exact_crb_exact_alphas(x_unq, insts, thetas, a2)
        print(f"  {'Unquantized Box LB':26s}: RCRB={rcrb_u:.5f}deg (diag={rdiag_u:.5f}) | max_vio={max(v_unq):.2e}")

        for name, fn in [
            ("S1-CRB (ADMM)", lambda ins: solve_s1_crb_admm(ins, Vs, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True, reweight=True)),
            ("S1-CRB-Turbo (12out+Dinv)", lambda ins: solve_s1_crb_turbo(ins, Vs, rho0=1.05, max_outer=12, I_inner=50, I_apg=15)),
            ("BoxPen-ALM (no repair)", lambda ins: solve_box_penalty_alm_spg(ins, Vs, n_outer=12, n_inner=35, pen_bin=0.5, repair=False)),
            ("BoxPen-ALM (+PercRepair)", lambda ins: solve_box_penalty_alm_spg(ins, Vs, n_outer=12, n_inner=35, pen_bin=0.5, repair=True)),
            ("OURS CRB-PDCA-MM (4-MM)", lambda ins: solve_crb_pdca_mm(ins, Vs, n_mm=4, max_inner=120, step_ratio=0.22, nu_decay=0.74, deadzone_init=0.40)),
        ]:
            xTs, ts, fs, fracs = [], [], [], []
            for inst in insts:
                r = fn(inst)
                xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
                fracs.append(r.get('frac_cnt', 0))
            rcrb, rdiag, _, _ = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
            gap_u = 20.0 * np.log10(rcrb / rcrb_u)
            extra = f" | frac={np.mean(fracs):.0f}" if 'BoxPen' in name else ""
            print(f"  {name:26s}: t={np.mean(ts):6.1f}ms | RCRB={rcrb:.5f}deg (diag={rdiag:.5f}, {gap_u:+5.2f}dB vs Unq) | feas={sum(fs)}/{L}{extra}")
