import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF

def solve_d3i_fast(inst, n_mm=6, max_perc=150, step_ratio=0.15, nu_shrink=0.75, use_ray=True, verbose=False):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    nu = np.zeros((Ns, 2 * K))
    dT = np.zeros_like(bT)
    best_feas = None
    best_any = None
    total_ffts = 0
    sr = step_ratio

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        hit = False
        iters_mm = 0
        for it in range(max_perc):
            iters_mm += 1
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
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            xT_best_mm = xT_cur
            hi = 1.0
            if use_ray:
                lo, hi = 0.0, 1.0
                for _ in range(5):
                    mid = 0.5 * (lo + hi)
                    xT_try = proj_1bit(bT + mid * dT, eta)
                    GxT_try = np.fft.fft(xT_try, axis=0, norm='ortho')
                    total_ffts += 1
                    cx_try = fast_C_xF(C, GxT_try)
                    if float(np.max(gamma - cx_try)) <= 1e-9:
                        hi = mid
                        xT_best_mm = xT_try
                    else:
                        lo = mid
            obj_cur = 0.5 * float(np.sum(np.abs(xT_best_mm @ V_T)**2))
            if best_feas is None or obj_cur > best_feas[0]:
                best_feas = (obj_cur, xT_best_mm.copy())
            if verbose:
                dt_now = (time.perf_counter() - t0) * 1000.0
                print(f"    mm={mm}: it={iters_mm:3d} t={dt_now:6.1f}ms obj={obj_cur:7.1f} hi={hi:.3f} ffts={total_ffts}")
            xT = xT_best_mm
            bT = (xT @ V_T) @ V_conj
            factor = nu_shrink * hi
            nu *= factor
            dT *= factor
            sr = max(sr * 0.75, 0.03)
        else:
            if verbose:
                print(f"    mm={mm}: NO HIT (v_max={v_max:.3f}) -> double sr")
            sr *= 2.0

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    return ev

for (Nt, Ns, K) in [(8, 32, 2), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    xT_u, _ = solve_unquantized_box(inst)
    u_obj = eval_solution(xT_u, inst)['obj']
    print(f"\n=== Nt={Nt:2d}, Ns={Ns:3d}, K={K} (Unq={u_obj:.1f}) ===")
    r = solve_d3i_fast(inst, n_mm=6, max_perc=150, step_ratio=0.15, nu_shrink=0.80, use_ray=True, verbose=True)
    print(f"  FINAL (Ray=True): t={r['t_ms']:6.1f}ms | obj={r['obj']:7.1f} ({100*r['obj']/u_obj:5.1f}% unq) | viol={r['viol']:.2e} | min_m={r['min_margin']:+.3f}")
