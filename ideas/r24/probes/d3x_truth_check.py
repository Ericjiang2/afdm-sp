import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3s_true_crb_pdca_probe import build_per_target_V
from d3t_steelman_crb_stress_probe import make_custom_instance
from d3u_brutal_steelman_check import compute_exact_crb_exact_alphas
from d3w_sol_step6_steelman_duel import (
    balanced_init_xT, eval_harmonic_surr_grad, proj_box_ci_dual_apg,
    solve_sf_pgd_continuous, solve_ours_clean, solve_huang26_faithful
)

# Check 1: Why did Huang'26 Faithful stall at max_vio=0.77 in TEST 1?
# Wait: in Huang'26 Fig. 1, Q is UNNORMALIZED (zeta_max(Q) ~ 1e6) or normalized? Scaling Q by alpha just scales (rho, lam, nu, beta) by alpha!
# Wait: in solve_huang26_faithful, look at line 88:
#   if dn < eps_nu: break
# AND look at step_i = b_scale / sqrt(it + 1). What if we try constant step, 1/(it+1), Polyak-like, or I_inner=500, and check if nu actually needs larger I_inner?
thetas = np.deg2rad([-20.0, 0.0, 35.0])
a2 = [0.2, 0.1, 0.5]
inst8 = make_custom_instance(8, 8, 32, 2, a2, omega_psk=4, P=100.0, eps_c=1e-4, seed=600)
Vs8 = build_per_target_V(8, 8, thetas, np.array(a2))

print("=== CHECK 1: Can Huang'26 Faithful hit delta < 1e-4 at Nt=8, Ns=32, K=2? ===")
# First check if seed=600 is 1-bit feasible!
r_o = solve_ours_clean(inst8, Vs8, n_outer=5)
print(f"  OURS on seed=600: feas={r_o['hit_feas']}, t={r_o['t_ms']:.1f}ms")

# Test Huang'26 with large I_inner=400, different beta schedules, and check r_ell and delta_ell!
for I_in, b0, sched in [(400, 0.2, 'sqrt'), (400, 0.5, 'sqrt'), (400, 1.0, 'lin'), (400, 0.1, 'const'), (400, 0.3, 'const')]:
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst8['Ns'], inst8['Nt'], inst8['K'], inst8['eta'], inst8['C'], inst8['gamma']
    Q = inst8['Q']
    C_conj = np.ascontiguousarray(np.conj(C))
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    e_pos, V_pos = eQ[keep], VQ[:, keep]
    zeta_max = float(e_pos[-1])
    CC_H = np.matmul(C, np.swapaxes(C_conj, 1, 2))
    CV = np.matmul(C, V_pos)
    xT = proj_1bit(np.tile(V_pos[:, -1], (Ns, 1)), eta)
    GxT = np.fft.fft(xT, axis=0, norm='ortho')
    xF = GxT.copy()
    lam = np.zeros_like(xF)
    rho = 1.05 * zeta_max
    r_prev = 1e9
    for ell in range(80):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        b_scale = b0 * (rho / zeta_max)
        for it in range(I_in):
            zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT_cur = np.fft.fft(xT_cur, axis=0, norm='ortho')
            subg = gamma - fast_C_xF(C, GxT_cur)
            if sched == 'sqrt':
                st = b_scale / np.sqrt(it + 1.0)
            elif sched == 'lin':
                st = b_scale / (it + 1.0)
            else:
                st = b_scale
            nu_next = np.maximum(nu + st * subg, 0.0)
            if float(np.linalg.norm(nu_next - nu)) < 1e-6:
                nu = nu_next
                break
            nu = nu_next
        xT = proj_1bit(np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho'), eta)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        delta = float(np.linalg.norm(np.maximum(gamma - fast_C_xF(C, GxT), 0.0)))
        w_e = e_pos / (rho * (rho - e_pos))
        M_all = np.real((1.0 / rho) * CC_H + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
        L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
        inv_L = 1.0 / L_all[:, None]
        q_F = lam - rho * GxT
        qV = q_F @ V_pos.conj()
        Ainv_q = (1.0 / rho) * q_F + (qV * w_e[None, :]) @ V_pos.T
        d_all = fast_C_xF(C, Ainv_q) + gamma
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(40):
            grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        rhs = fast_CH_nu(C_conj, mu) - q_F
        rV = rhs @ V_pos.conj()
        xF = (1.0 / rho) * rhs + (rV * w_e[None, :]) @ V_pos.T
        r_cur = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if r_cur > 0.95 * r_prev:
            rho = min(2.0 * rho, 200.0)
        r_prev = r_cur
        if r_cur < 1e-4 and delta < 1e-4:
            break
    dt = (time.perf_counter() - t0) * 1000.0
    print(f"  I={I_in} b0={b0:.2f} {sched:5s}: it={ell+1:2d} t={dt:6.1f}ms | r={r_cur:.3e} | delta={delta:.3e} | rho={rho:.1f}")


# Check 2: SF-PGD with negative-quadratic binary penalty (Wu'25 / Huang'26-Jul style, SPLITTING-FREE via dual APG!)
# + Full BitFlip repair (with larger flip budget & exact check!)
def solve_sf_penalty_pgd(inst, Vs, n_pgd=12, apg_it=40, pen_max=4.0, init_xT=None):
    """
    Splitting-Free Penalty-PGD (Wu'25/Huang'26-Jul negative quadratic -pen/2 ||x||^2 on exact Box ∩ CI via Dual APG!):
      At each step: zT = xT + alpha * (bT_scaled + pen * xT), then exact Dual-APG projection onto (Box ∩ CI)!
      Then 1-bit sign rounding + check fractionality & feasibility!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
    L_all = np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12
    inv_L = (1.0 / L_all)[:, None]

    xT = balanced_init_xT(inst, Vs) if init_xT is None else init_xT.copy()
    mu = np.zeros((Ns, 2 * K))
    xT, mu, _ = proj_box_ci_dual_apg(xT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it * 2, tol=1e-4)
    for k in range(n_pgd):
        _, bT, _ = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms)
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        # Ramp binary penalty from 0 to pen_max
        pen = pen_max * max(0.0, (k - 2) / max(1, n_pgd - 3))
        zT = xT + (0.6 * eta / b_rms) * bT + pen * xT
        xT, mu, _ = proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it, tol=1e-4)
    frac_cnt = int(np.sum(np.abs(np.abs(xT.real) - eta) > 1e-3 * eta)
                   + np.sum(np.abs(np.abs(xT.imag) - eta) > 1e-3 * eta))
    x_bin = proj_1bit(xT, eta)
    vio_max = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)))
    dt = (time.perf_counter() - t0) * 1000.0
    return dict(xT=x_bin, x_cont=xT, frac_cnt=frac_cnt, max_vio=vio_max, hit_feas=(vio_max <= 1e-9), t_ms=dt)


def exact_bitflip_feas(xT_init, inst, max_flips=2000):
    """Exact greedy bit-flip trying up to 32 steepest gradient candidates per flip (pure vectorized NumPy)."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    idx = np.arange(Ns)
    F_mat = np.exp(-2j * np.pi * np.outer(idx, idx) / Ns) / np.sqrt(Ns)
    xT = xT_init.copy()
    cx = fast_C_xF(C, np.fft.fft(xT, axis=0, norm='ortho'))
    hit = False
    flips = 0
    for _ in range(max_flips):
        vio = np.maximum(gamma - cx, 0.0)
        v_max = float(np.max(vio))
        if v_max <= 1e-9:
            hit = True
            break
        gT = np.fft.ifft(fast_CH_nu(C_conj, vio), axis=0, norm='ortho')
        all_sc = np.concatenate([(-2.0 * xT.real * gT.real).ravel(), (-2.0 * xT.imag * gT.imag).ravel()])
        top_k = min(32, all_sc.size)
        cand_idx = np.argpartition(all_sc, -top_k)[-top_k:]
        cur_loss = 0.5 * float(np.sum(vio * vio))
        best_loss = cur_loss
        best_move = None
        N_tot = Ns * Nt
        for ci in cand_idx:
            if all_sc[ci] <= 0:
                continue
            is_im = ci >= N_tot
            rem = ci - N_tot if is_im else ci
            q, a = divmod(int(rem), Nt)
            delta = (-2j * xT[q, a].imag) if is_im else (-2.0 * xT[q, a].real)
            dcx = np.real(C[:, :, a] * (F_mat[:, q] * delta)[:, None])
            vn = np.maximum(gamma - (cx + dcx), 0.0)
            ln = 0.5 * float(np.sum(vn * vn))
            if ln < best_loss - 1e-12:
                best_loss = ln
                best_move = (q, a, delta, dcx)
        if best_move is None:
            break
        q, a, delta, dcx = best_move
        xT[q, a] += delta
        cx += dcx
        flips += 1
    dt = (time.perf_counter() - t0) * 1000.0
    vio_max = float(np.max(np.maximum(gamma - cx, 0.0)))
    return xT, hit, vio_max, flips, dt


print("\n=== CHECK 2: Splitting-Free Penalty-PGD (Wu25/Huang26-Jul) + Exact 2000-Flip Repair ===")
for title, Nt, Ns, K, psk in [
    ("16/32/4 QPSK", 16, 32, 4, 4),
    ("32/64/6 QPSK", 32, 64, 6, 4),
    ("32/64/4 8PSK", 32, 64, 4, 8),
]:
    L = 3
    insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=100.0, eps_c=1e-4, seed=800 + l) for l in range(L)]
    Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
    print(f"\n--- {title} ---")
    for l_i, ins in enumerate(insts):
        x0 = balanced_init_xT(ins, Vs)
        rp = solve_sf_penalty_pgd(ins, Vs, n_pgd=12, apg_it=40, pen_max=4.0, init_xT=x0)
        xb, h_bf, v_bf, nfl, t_bf = exact_bitflip_feas(rp['xT'], ins, max_flips=2000)
        ro = solve_ours_clean(ins, Vs, n_outer=5, init_xT=x0)
        print(f"  seed={800+l_i}: PenPGD frac={rp['frac_cnt']:4d} vio={rp['max_vio']:.2f} ({rp['t_ms']:.1f}ms) -> +BitFlip({nfl:3d} flips, +{t_bf:.1f}ms): feas={h_bf} vio={v_bf:.2e} | OURS: feas={ro['hit_feas']} ({ro['t_ms']:.1f}ms)")
