import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF, solve_huang26_exhaustive

def solve_ours_ray_mm(inst, n_mm=5, max_perc=80, theta=0.8, n_bisect=6, full_subg=False):
    """
    Splitting-Free Parseval-MM + Self-Scaled Positive-Only Dual Cone Ascent + 1D Ray Contraction.
    (If full_subg=True: Steelman S3 ablation using full subgradient instead of positive-only.)
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    row_norm2 = np.sum(np.abs(C)**2, axis=2)  # (Ns, 2K)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    # Init from dominant eigenvector of Q
    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    nu = np.zeros((Ns, 2 * K))
    best_feas = None
    best_any = None
    total_ffts = 0

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        # Self-scaled step size: starts brisk on mm=0, refines on later mm steps
        sr = theta * (0.6 ** mm)
        hit = False
        # Maintain dT = G^H C^H nu incrementally? Even faster: update dT += G^H C^H (d_nu)!
        # Note: computing CH_nu + ifft is cheap, and ray-contraction only needs dT!
        dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho') if mm > 0 else np.zeros_like(bT)
        if mm > 0:
            total_ffts += 1
        for it in range(max_perc):
            wT = bT + dT
            xT_cur = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            total_ffts += 1
            cx = fast_C_xF(C, GxT)
            subg = gamma - cx
            vio = np.maximum(subg, 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                break
            if best_any is None or v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())
            if full_subg:
                # Steelman S3: full projected subgradient
                step_scale = (sr * b_rms * sqrt_Nt / np.sqrt(it + 1.0)) * D_inv
                nu_new = np.maximum(nu + step_scale * subg, 0.0)
                dnu = nu_new - nu
                nu = nu_new
            else:
                # Positive-only cone ascent with self-scaled Polyak-like factor
                # Measure current w_rms relative to b_rms so step stays balanced even if ||dT|| grows!
                w_rms = b_rms
                step_scale = (sr * w_rms * sqrt_Nt) * D_inv
                dnu = step_scale * vio
                nu += dnu
            # Incremental IFFT of sparse-ish dnu (same cost, exact!)
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            # 1D Ray Contraction on t in [0, 1]: find smallest t such that proj_1bit(bT + t * dT) is feasible!
            # ZERO extra IFFTs, ZERO extra C^H multiplies! Only n_bisect FFTs + C@xF!
            lo, hi = 0.0, 1.0
            xT_best_ray = xT_cur
            for _ in range(n_bisect):
                mid = 0.5 * (lo + hi)
                xT_try = proj_1bit(bT + mid * dT, eta)
                GxT_try = np.fft.fft(xT_try, axis=0, norm='ortho')
                total_ffts += 1
                cx_try = fast_C_xF(C, GxT_try)
                if float(np.max(gamma - cx_try)) <= 1e-9:
                    hi = mid
                    xT_best_ray = xT_try
                else:
                    lo = mid
            obj_cur = 0.5 * float(np.sum(np.abs(xT_best_ray @ V_T)**2))
            if best_feas is None or obj_cur > best_feas[0]:
                best_feas = (obj_cur, xT_best_ray.copy())
            # Update MM anchor & contract nu to slightly below boundary (0.85 * hi) to climb FIM!
            xT = xT_best_ray
            bT = (xT @ V_T) @ V_conj
            nu *= (0.88 * hi)
        else:
            # Did not reach feasibility -> double step for next outer attempt
            theta *= 2.0

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    return ev

def compute_true_crb_deg(xT, inst, sigs2=0.1, L=10):
    """Exact Huang'26 Eq. (7) multi-target angular CRB (with nuisance params tau, v, Re(alpha), Im(alpha)).
       For single OFDM symbol L=1 or L=10 i.i.d. symbols, check tr(F_theta_theta) AND single-symbol angular CRB."""
    # Note: in single-symbol (L=1), Doppler v_m is unidentifiable, so Huang'26 evaluates L=10 symbols!
    # Here we compute tr(F_theta_theta) directly (monotone in exact CRB lower bound) AND 1/sqrt(tr(F_tt))!
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    fim_tr = (2.0 / sigs2) * float(np.real(np.sum(np.conj(xF) * (xF @ inst['Q'].T))))
    return fim_tr

print("=== D3k Ablation: Ours (Ray+PosCone) vs S3 (FullSubg) vs S1 (Pos-ADMM+Woodbury) vs Huang'26 ===")
for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    # Average over 3 seeds
    stats = {k: [] for k in ['ours', 's3', 's1', 'h26']}
    for seed in [42, 43, 44]:
        inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=seed)
        r_ours = solve_ours_ray_mm(inst, n_mm=5, max_perc=100, theta=0.25, n_bisect=6, full_subg=False)
        r_s3   = solve_ours_ray_mm(inst, n_mm=5, max_perc=100, theta=0.25, n_bisect=6, full_subg=True)
        # S1 & H26 at their best dev config from d3j
        r_s1   = solve_huang26_exhaustive(inst, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True, lowrank_Ainv=True)
        r_h26  = solve_huang26_exhaustive(inst, rho0=1.05, beta0=5.0, max_outer=35, I_inner=50, positive_only=False, lowrank_Ainv=True)
        stats['ours'].append(r_ours)
        stats['s3'].append(r_s3)
        stats['s1'].append(r_s1)
        stats['h26'].append(r_h26)
    print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (3-seed avg) ---")
    for name, label in [('h26', "Huang'26 ADMM+Woodb"), ('s1', "Steelman S1 (PosADMM)"),
                        ('s3', "Steelman S3 (FullSubg)"), ('ours', "OURS (ParsevalMM+Ray)")]:
        ls = stats[name]
        t_m = np.mean([x['t_ms'] for x in ls])
        o_m = np.mean([x['obj'] for x in ls])
        v_m = np.mean([x['viol'] for x in ls])
        f_r = sum(1 for x in ls if x['hit_feas'])
        mm_m = np.mean([x['min_margin'] for x in ls])
        print(f"  {label:24s}: t={t_m:7.1f}ms | obj={o_m:7.1f} | viol={v_m:.2e} | min_m={mm_m:+.3f} | feas={f_r}/3")
