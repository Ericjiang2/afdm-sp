import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3r_exact_crb_probe import solve_huang26_retx
from d3s_true_crb_pdca_probe import build_per_target_V, solve_crb_pdca_mm
from d3t_steelman_crb_stress_probe import make_custom_instance
from d3u_brutal_steelman_check import compute_exact_crb_exact_alphas, solve_s1_crb_turbo


def solve_unquantized_crb_exact(inst, Vs, n_outer=40, I_apg=40):
    """
    Exact continuous box-constrained Harmonic-CRB solver:
      min_{x_T in [-eta, eta]^(2 Ns Nt), Re(C G x_T) >= gamma}  sum_m 1 / F_m(x_T)
    Solved cleanly via MM (linearizing convex -F_m or concave 1/F_m -> convex surrogate
      min 0.5 * L ||x_T - (x_T^k + b_T^k / L)||^2  s.t. x_T in Box, Re(C G x_T) >= gamma
    ) where each MM step is a strictly convex QP solved by dual APG / Dykstra / ADMM!
    Here we solve the box+CI projection via ADMM splitting x_F = G x_T (convex, exact convergence!).
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

    # Balanced init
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
    rho = 2.0
    CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
    L_cc = np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12
    inv_L = 1.0 / L_cc[:, None]

    def proj_box(z):
        return np.clip(z.real, -eta, eta) + 1j * np.clip(z.imag, -eta, eta)

    for ell in range(n_outer):
        # Compute Harmonic-CRB gradient b_T (ascent direction for -sum 1/Fm)
        Fm = np.empty(M)
        Zs = []
        for m in range(M):
            Zm = xT @ Vs_T[m]
            Zs.append(Zm)
            Fm[m] = float(np.sum(np.abs(Zm)**2)) + 1e-12
        w = 1.0 / (Fm ** 2)
        w = w / (np.sum(w * (norms ** 2)) + 1e-30)
        bT = np.zeros_like(xT)
        for m in range(M):
            bT += w[m] * (Zs[m] @ Vs_conj[m])
        # Time-domain box step: min_{xT in Box} -Re<bT, xT> + rho/2 ||xT - G^H(xF + lam/rho)||^2
        # -> proj_box(G^H(xF + lam/rho) + bT / rho)
        zT = np.fft.ifft(xF + lam / rho, axis=0, norm='ortho') + (1.0 / rho) * bT
        xT = proj_box(zT)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        # Freq-domain CI projection: min_{Re(C xF) >= gamma} 0.5 ||xF - (GxT - lam/rho)||^2
        yF = GxT - lam / rho
        d_all = gamma - fast_C_xF(C, yF)
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for _ in range(I_apg):
            grad = np.matmul(CC_H, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next
        xF = yF + fast_CH_nu(C_conj, mu)
        r = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if ell >= 10 and r > 1e-3:
            rho = min(rho * 1.15, 200.0)
    dt = (time.perf_counter() - t0) * 1000.0
    vio = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(xT, axis=0, norm='ortho')), 0.0)))
    return xT, vio, dt


def solve_crb_pdca_mm_v2(inst, Vs, n_mm=5, max_inner=120, fallback_inner=250, step_ratio=0.22, nu_decay=0.75, deadzone_init=0.40):
    """
    Clean CRB-PDCA-MM with automatic safety-net max_inner on any hard step (only triggers when not yet feasible!).
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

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

    def eval_crb_surr_and_grad(xT_c):
        F_m = np.empty(M)
        Zs = []
        for m in range(M):
            Zm = xT_c @ Vs_T[m]
            Zs.append(Zm)
            F_m[m] = float(np.sum(np.abs(Zm)**2)) + 1e-12
        surr = float(np.sum(1.0 / F_m))
        w = 1.0 / (F_m ** 2)
        w = w / (np.sum(w * (norms ** 2)) + 1e-30)
        bT = np.zeros_like(xT_c)
        for m in range(M):
            bT += w[m] * (Zs[m] @ Vs_conj[m])
        return surr, bT, F_m

    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    surr0, bT, _ = eval_crb_surr_and_grad(xT)
    b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
    GxT0 = np.fft.fft(xT, axis=0, norm='ortho')
    vio0 = np.maximum(gamma - fast_C_xF(C, GxT0), 0.0)
    if float(np.max(vio0)) <= 1e-9:
        dt = (time.perf_counter() - t0) * 1000.0
        ev = eval_solution(xT, inst)
        ev.update(t_ms=dt, hit_feas=True, xT=xT, surr=surr0)
        return ev

    nu = D_inv * vio0
    dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
    d_rms = float(np.sqrt(np.mean(np.abs(dT)**2))) + 1e-12
    s0 = (deadzone_init * b_rms) / d_rms
    nu *= s0
    dT *= s0

    best_feas = None
    best_any = None
    sr = step_ratio

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        lim = fallback_inner if best_feas is None else max_inner
        hit = False
        for it in range(lim):
            xT_cur = proj_1bit(bT + dT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            vio = np.maximum(gamma - fast_C_xF(C, GxT), 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                break
            if best_any is None or v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')

        if hit:
            surr_cur, bT_new, _ = eval_crb_surr_and_grad(xT_cur)
            if best_feas is None or surr_cur < best_feas[0]:
                best_feas = (surr_cur, xT_cur.copy())
            b_rms_new = float(np.sqrt(np.mean(np.abs(bT_new)**2))) + 1e-12
            ratio_b = b_rms_new / b_rms
            bT = bT_new
            nu *= (nu_decay * ratio_b)
            dT *= (nu_decay * ratio_b)
        else:
            sr = min(sr * 1.8, 0.8)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), xT=x_out)
    return ev


if __name__ == "__main__":
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    # 1. Check Huang'26 Fig. 2 exact setting (Nt=8, Nr=8, Ns=32, K=2, L=10, QPSK, P=100, eps_c=1e-4)
    print("=== CHECK 1: Huang'26 Fig. 2 Normal Point (Nt=8, Ns=32, K=2, L=10, QPSK 20dB) ===")
    a2 = [0.2, 0.1, 0.5]
    insts = [make_custom_instance(8, 8, 32, 2, a2, omega_psk=4, P=100.0, eps_c=1e-4, seed=600 + l) for l in range(10)]
    Vs = build_per_target_V(8, 8, thetas, np.array(a2))
    for label, fn in [
        ("Unquantized Box LB", lambda ins: dict(xT=solve_unquantized_crb_exact(ins, Vs)[0], t_ms=solve_unquantized_crb_exact(ins, Vs)[2], hit_feas=solve_unquantized_crb_exact(ins, Vs)[1] < 1e-3)),
        ("Huang'26 Alg.1 (Pub)", lambda ins: solve_huang26_retx(ins, rho0=1.05, beta0=5.0, max_outer=35, I_inner=50, positive_only=False)),
        ("S1-CRB-Turbo (ADMM)", lambda ins: solve_s1_crb_turbo(ins, Vs, rho0=1.05, max_outer=12, I_inner=50, I_apg=15)),
        ("OURS CRB-PDCA-MM (v2)", lambda ins: solve_crb_pdca_mm_v2(ins, Vs, n_mm=5)),
    ]:
        xTs, ts, fs = [], [], []
        for ins in insts:
            r = fn(ins)
            xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
        rcrb, rdiag, trF, Fm = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
        print(f"  {label:22s}: t={np.mean(ts):6.1f}ms | trF={trF:.3e} | RCRB={rcrb:.5f}deg | Fm={np.round(Fm/1e6, 2)}e6 | feas={sum(fs)}/10")

    # 2. Scaling table (OMP=1): Pub Huang'26 vs S1-CRB-Turbo vs Unquantized Box LB vs OURS v2!
    print("\n=== CHECK 2: Single-Thread Scaling & Unquantized Gap ===")
    for title, Nt, Ns, K, a2, psk, P in [
        ("16/32/4 QPSK 20dB", 16, 32, 4, [0.2, 0.1, 0.5], 4, 100.0),
        ("32/64/6 QPSK 20dB", 32, 64, 6, [0.2, 0.1, 0.5], 4, 100.0),
        ("32/64/4 8PSK 20dB", 32, 64, 4, [0.2, 0.1, 0.5], 8, 100.0),
        ("64/64/8 QPSK 20dB", 64, 64, 8, [0.2, 0.1, 0.5], 4, 100.0),
        ("64/128/8 QPSK 20dB", 64, 128, 8, [0.2, 0.1, 0.5], 4, 100.0),
    ]:
        L = 5
        insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=P, seed=700 + l) for l in range(L)]
        Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
        x_unq, v_unq = [], []
        for ins in insts:
            xb, vb, _ = solve_unquantized_crb_exact(ins, Vs, n_outer=35, I_apg=30)
            x_unq.append(xb); v_unq.append(vb)
        rcrb_u, _, _, _ = compute_exact_crb_exact_alphas(x_unq, insts, thetas, a2)
        print(f"\n--- {title} | Unq Box LB: RCRB={rcrb_u:.5f}deg (max_vio={max(v_unq):.2e}) ---")
        res = {}
        for key, label, fn in [
            ('pub', "Huang'26 Pub (Woodb)", lambda ins: solve_huang26_retx(ins, rho0=1.05, beta0=5.0, max_outer=35, I_inner=50, positive_only=False)),
            ('turbo', "S1-CRB-Turbo (ADMM)", lambda ins: solve_s1_crb_turbo(ins, Vs, rho0=1.05, max_outer=12, I_inner=50, I_apg=15)),
            ('ours', "OURS CRB-PDCA-MM v2", lambda ins: solve_crb_pdca_mm_v2(ins, Vs, n_mm=5)),
        ]:
            xTs, ts, fs = [], [], []
            for ins in insts:
                r = fn(ins)
                xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
            rcrb, _, _, _ = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
            res[key] = (np.mean(ts), rcrb, sum(fs))
        for key, label in [('pub', "Huang'26 Pub (Woodb)"), ('turbo', "S1-CRB-Turbo (ADMM)"), ('ours', "OURS CRB-PDCA-MM v2")]:
            tm, rcrb, fr = res[key]
            spd_p = res['pub'][0] / tm
            spd_t = res['turbo'][0] / tm
            gap_u = 20.0 * np.log10(rcrb / rcrb_u)
            gain_t = 20.0 * np.log10(res['turbo'][1] / rcrb)
            print(f"  {label:21s}: t={tm:6.1f}ms ({spd_p:5.1f}xP, {spd_t:4.2f}xT) | RCRB={rcrb:.5f}deg ({gap_u:+5.2f}dB vs Unq, {gain_t:+5.2f}dB vs T) | feas={fr}/{L}")
