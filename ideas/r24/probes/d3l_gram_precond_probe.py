import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF, solve_huang26_exhaustive

def solve_gram_parseval_mm(inst, n_mm=4, max_inner=40, step_theta=0.35, n_bisect=6, shrink=0.72):
    """
    Splitting-Free Parseval-MM + Per-Subcarrier Gram-Preconditioned Dual Cone Ascent + 1D Ray Contraction.
    Precompute M_n^{-1} = (Re(C_n C_n^H) + eps I)^{-1} ONCE (tiny 2K x 2K per subcarrier, O(Ns K^3))!
    At each inner step:
      dnu_n = step * [ M_n^{-1} vio_n ]_+  (minimum-norm decorrelated dual lift per subcarrier!)
      -> ZERO over-counting of paired CI faces / correlated users!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.conj(C)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T  # (R, Nt)
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    # Precompute per-subcarrier 2K x 2K Gram matrix M_n = Re(C_n C_n^H) and its inverse ONCE!
    M_all = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))  # (Ns, 2K, 2K)
    # Regularize lightly in case K approaches Nt
    M_inv = np.linalg.inv(M_all + 1e-6 * np.eye(2 * K)[None, :, :])  # (Ns, 2K, 2K)

    # Init from dominant eigenvector of Q
    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    nu = np.zeros((Ns, 2 * K))
    dT = np.zeros_like(bT)
    best_feas = None
    best_any = None
    total_ffts = 0

    for mm in range(n_mm):
        # Physical scale: to change Re(C_n x_F[n]) by +vio_n when x_T = eta * sign(wT),
        # the Bussgang / linearized gain of eta * sign(wT) is g_B ~ sqrt(2/pi) * eta / w_rms (real part std = w_rms / sqrt(2))
        # Exact Bussgang gain for complex 1-bit sign(Re)+j sign(Im) with Re(w), Im(w) ~ std s = w_rms/sqrt(2):
        # E[proj_1bit(w) * w^*] / E[|w|^2] = sqrt(2/pi) * eta / (w_rms / sqrt(2)) = (2 / sqrt(pi)) * eta / w_rms!
        # So to shift Re(C_n G x_T) by +theta * vio_n, we need delta(w_F) = (theta / g_B) * C_n^H M_n^{-1} vio_n
        # i.e. dnu_n = (theta * sqrt(pi) / 2) * (w_rms / eta) * [M_n^{-1} vio_n]_+ !!
        # Wait: use fixed b_rms on mm=0 (or clamped w_rms <= 3*b_rms) so it never blows up!
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        scale_buss = (step_theta * (0.75 ** mm) * (np.sqrt(np.pi) / 2.0)) * (b_rms / eta)
        hit = False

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

            # Gram-preconditioned minimum-norm dual lift per subcarrier!
            # Note: clamp [M_inv @ vio]_+ so dual stays nonnegative cone!
            # Wait: if M_inv @ vio has small negative entries on inactive constraints, taking max(..., 0)
            # keeps strictly nonnegative cone lift while preserving decorrelation!
            # Check: even better, restrict M_inv to active or just take M_inv @ vio clipped to >= 0
            # Wait: check if (M_inv @ vio)_k could be negative on a violated row? Almost never since M is diagonally dominant;
            # safeguard with max(M_inv @ vio, 0.1 * vio / diag(M))? Let's test pure np.maximum(M_inv @ vio, 0.0) first!
            lift = np.matmul(M_inv, vio[:, :, None])[:, :, 0]
            dnu = scale_buss * np.maximum(lift, 0.0)
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            # 1D Ray Contraction on t in [0, 1] (ZERO IFFTs, ZERO C^H multiplies!)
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
            # Update MM anchor & contract nu/dT (note: dT scales linearly with nu -> ZERO IFFT needed!)
            xT = xT_ray
            bT = (xT @ V_T) @ V_conj
            factor = shrink * hi
            nu *= factor
            dT *= factor
        else:
            step_theta *= 1.8

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev['t_ms'] = dt
    ev['hit_feas'] = (best_feas is not None)
    ev['ffts'] = total_ffts
    return ev

print("=== D3l Gram-Preconditioned Bussgang-Scaled Parseval-MM vs Unquantized & Steelman S1 & Huang'26 ===")
for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
    inst = make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=42)
    xT_u, t_u = solve_unquantized_box(inst)
    ev_u = eval_solution(xT_u, inst)
    r_g1 = solve_gram_parseval_mm(inst, n_mm=4, max_inner=40, step_theta=0.35, n_bisect=6, shrink=0.72)
    r_g2 = solve_gram_parseval_mm(inst, n_mm=6, max_inner=50, step_theta=0.20, n_bisect=6, shrink=0.78)
    print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (bits={2*Nt*Ns:5d}, Unq={ev_u['obj']:.1f} in {t_u:.1f}ms) ---")
    print(f"  Gram-MM Fast (4mm): t={r_g1['t_ms']:6.1f}ms | obj={r_g1['obj']:7.1f} ({100*r_g1['obj']/ev_u['obj']:5.1f}% unq) | viol={r_g1['viol']:.2e} | min_m={r_g1['min_margin']:+.3f} | feas={r_g1['hit_feas']} | ffts={r_g1['ffts']}")
    print(f"  Gram-MM HQ   (6mm): t={r_g2['t_ms']:6.1f}ms | obj={r_g2['obj']:7.1f} ({100*r_g2['obj']/ev_u['obj']:5.1f}% unq) | viol={r_g2['viol']:.2e} | min_m={r_g2['min_margin']:+.3f} | feas={r_g2['hit_feas']} | ffts={r_g2['ffts']}")
