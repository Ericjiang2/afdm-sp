import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF, solve_huang26_exhaustive

def solve_gram_parseval_mm_v2(inst, n_mm=4, max_inner=45, theta=0.25, n_bisect=6, shrink=0.78):
    """
    Splitting-Free Parseval-MM + Exact Bussgang-Scaled Gram-Preconditioned Dual Cone Ascent + 1D Ray Contraction.
    Dimensionless physics check:
      Per subcarrier, M_n = Re(C_n C_n^H) ~ 2*Nt * I_{2K}.
      For a continuous step dw_F = C_n^H M_n^{-1} vio_n, Re(C_n dw_F) = vio_n (exact 1-step correction!).
      For 1-bit xT = eta * sign(wT), Bussgang linear gain is g_B = (2 / sqrt(pi)) * eta / w_rms,
      so dw_F needs factor (1 / g_B) = (sqrt(pi) / 2) * (w_rms / eta) -> WAIT:
      Why did d3l fail when w_rms = b_rms?
      CHECK b_rms! xT has |xT[q,i]|^2 = 2*eta^2 = P/Nt.
      bT = Q xT where ||Q||_2 = 1 and rank(Q) = 2M = 6!
      When xT is aligned with v_max(Q), ||bT[q]||^2 ~ P, so b_rms = sqrt(P / Nt) = sqrt(2)*eta!
      So b_rms / eta = sqrt(2) (O(1), NOT O(sqrt(Nt))!).
      WAIT: why was d3l 8x too small at Nt=64?!
      CHECK M_inv @ vio! Because 1-bit quantization only flips entries where |w_i| < |dw_i|!
      At wT = bT (pure rank-1 eigenvector of Q!), ALL entries of bT have CONSTANT magnitude |bT[q,i]| ~ sqrt(P/Nt) = sqrt(2)*eta!
      Meanwhile, ||C_n^H M_n^{-1} vio_n||_2 = sqrt(vio_n^T M_n^{-1} vio_n) ~ ||vio_n|| / sqrt(2*Nt),
      so per-entry magnitude of dw_T is ||vio_n|| / (sqrt(2) * Nt)!!
      Wait: ratio |dw_T| / |b_T| = [ ||vio_n|| / (sqrt(2) Nt) ] / [ sqrt(P/Nt) ] = ||vio_n|| / sqrt(2 P Nt)!!
      At Nt=64, P=100, sqrt(2 P Nt) = 113, whereas ||vio_n|| ~ 10 -> |dw_T|/|b_T| = 0.088!
      Even with Bussgang gain g_B = sqrt(2/pi) * eta / (b_rms/sqrt(2)) = 2/sqrt(pi) ~ 1.13:
      Wait: WHY didn't g_B = 1.13 make Re(C_n G proj_1bit(bT + dw_T)) increase by vio_n?!
      BECAUSE bT is DETERMINISTICALLY aligned with Q (NOT Gaussian independent of C!) and ALL entries sit at |bT| = sqrt(2)*eta away from ZERO!
      No bit flips AT ALL until |dw_T| >= |b_T| (i.e. until sum of steps reaches ~ sqrt(2*P*Nt) / ||vio|| ~ sqrt(Nt) steps)!
      Wait: ONCE bits start flipping, the Bussgang slope IS (1/g_B) * M_inv @ vio, EXCEPT we need a larger initial theta ~ 1.0..2.0 or adaptive Polyak doubling when zero bits flip!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    # Precompute M_n^{-1} ONCE (O(Ns K^3))
    M_all = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))  # (Ns, 2K, 2K)
    M_inv = np.linalg.inv(M_all + 1e-6 * np.eye(2 * K)[None, :, :])

    # Init from dominant eigenvector of Q
    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    nu = np.zeros((Ns, 2 * K))
    dT = np.zeros_like(bT)
    best_feas = None
    best_any = None
    total_ffts = 0

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        # Exact scaling: compensate 1/sqrt(Nt) threshold barrier on mm=0, gentle refinement on mm >= 1!
        # Wait: exact step = theta * (b_rms / eta) * sqrt(Nt / (2*K)) -> let's test adaptive step!
        # Even cleaner: compute unit Gram lift direction `u_dT = G^H C^H [M_inv @ vio]_+`,
        # and scale its step using exact Bussgang + zero-flip boost!
        base_scale = theta * (0.7 ** mm) * (b_rms / eta) * np.sqrt(Nt / 8.0)
        hit = False
        prev_v = np.inf
        cur_scale = base_scale

        for it in range(max_inner):
            wT = bT + dT
            xT_cur = proj_1bit(wT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            total_ffts += 1
            cx = fast_C_xF(C, GxT)
            vio = np.maximum(gamma - cx, 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                break
            if best_any is None or v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())

            # If progress stalled (still below threshold barrier, < 5% reduction), gently accelerate cur_scale!
            v_l2 = float(np.linalg.norm(vio))
            if v_l2 > 0.95 * prev_v:
                cur_scale = min(cur_scale * 1.35, base_scale * 8.0)
            elif v_l2 < 0.75 * prev_v:
                cur_scale = max(cur_scale * 0.85, base_scale * 0.3)
            prev_v = v_l2

            lift = np.matmul(M_inv, vio[:, :, None])[:, :, 0]
            # Hybrid safeguard: mostly Gram-decorrelated [M_inv @ vio]_+, fallback positive where M_inv gave negative on a violated entry
            dnu = cur_scale * np.maximum(lift, 0.0)
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            # 1D Ray Contraction (ZERO IFFTs, ZERO C^H!)
            lo, hi = 0.0, 1.0
            xT_ray = xT_cur
            for _ in range(n_bisect):
                mid = 0.5 * (lo + hi)
                xT_try = proj_1bit(bT + mid * dT, eta)
                GxT_try = np.fft.fft(xT_try, axis=0, norm='ortho')
                total_ffts += 1
                cx_try = fast_C_xF(C, GxT_try)
                if float(np.max(gamma - cx_try)) <= 1e-9:
                    hi = mid
                    xT_ray = xT_try
                else:
                    lo = mid
            obj_cur = 0.5 * float(np.sum(np.abs(xT_ray @ V_T)**2))
            if best_feas is None or obj_cur > best_feas[0]:
                best_feas = (obj_cur, xT_ray.copy())
            xT = xT_ray
            bT = (xT @ V_T) @ V_conj
            factor = shrink * hi
            nu *= factor
            dT *= factor
        else:
            theta *= 1.8

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    return ev

print("=== D3m Adaptive Gram-Preconditioned Parseval-MM + Ray Contraction (3-seed avg) ===")
for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    u_list, o_list, o2_list = [], [], []
    for seed in [42, 43, 44]:
        inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=seed)
        if seed == 42:
            xT_u, t_u = solve_unquantized_box(inst)
            u_obj = eval_solution(xT_u, inst)['obj']
        o_list.append(solve_gram_parseval_mm_v2(inst, n_mm=4, max_inner=45, theta=0.30, n_bisect=6, shrink=0.78))
        o2_list.append(solve_gram_parseval_mm_v2(inst, n_mm=6, max_inner=60, theta=0.18, n_bisect=6, shrink=0.82))
    print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (Unq_s42={u_obj:.1f}) ---")
    for label, ls in [("Gram-MM-v2 Fast (4mm)", o_list), ("Gram-MM-v2 HQ   (6mm)", o2_list)]:
        tm = np.mean([x['t_ms'] for x in ls])
        om = np.mean([x['obj'] for x in ls])
        vm = np.mean([x['viol'] for x in ls])
        fr = sum(1 for x in ls if x['hit_feas'])
        ff = np.mean([x['ffts'] for x in ls])
        print(f"  {label:24s}: t={tm:6.1f}ms | obj={om:7.1f} ({100*ls[0]['obj']/u_obj:5.1f}% s42-unq) | viol={vm:.2e} | feas={fr}/3 | ffts={ff:.0f}")
