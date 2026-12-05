import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3q_clean_algorithm_probe import compute_exact_crb_and_ser
from d3r_exact_crb_probe import solve_huang26_retx, solve_pdca_mm_pure

def build_per_target_V(Nt, Nr, thetas, alphas2):
    """Return list of (2, Nt) factors V_m such that Q_m = |alpha_m|^2 B(theta_m)^H B(theta_m) = V_m^H V_m."""
    n_t = np.arange(Nt) - (Nt - 1) / 2.0
    n_r = np.arange(Nr) - (Nr - 1) / 2.0
    Vs = []
    for th, a2 in zip(thetas, alphas2):
        at = np.exp(-1j * np.pi * n_t * np.sin(th))
        ar = np.exp(-1j * np.pi * n_r * np.sin(th))
        dat = (-1j * np.pi * n_t * np.cos(th)) * at
        dar = (-1j * np.pi * n_r * np.cos(th)) * ar
        # B = dar at^H + ar dat^H; since dar^H ar = 0 (centered ULA!), B^H B = ||dar||^2 at at^H + Nr dat dat^H!
        # Exact rank-2 Cholesky/SVD factor V_m in C^{2 x Nt}:
        v1 = np.sqrt(a2) * np.linalg.norm(dar) * at.conj()
        v2 = np.sqrt(a2 * Nr) * dat.conj()
        Vm = np.vstack([v1, v2])  # (2, Nt) -> ||Vm @ x||^2 = x^H Q_m x!
        Vs.append(Vm)
    return Vs

def solve_crb_pdca_mm(inst, Vs, n_mm=6, max_inner=100, step_ratio=0.18, nu_decay=0.78, deadzone_init=0.35):
    """
    Splitting-Free Harmonic-CRB Parseval-MM + Monotone Positive-Only Dual Cone Ascent (CRB-PDCA-MM):
      Minimizes sum_{m=1}^M 1 / F_m(X_T), where F_m(X_T) = sum_q ||V_m x_T[q]||^2 (exact Parseval!).
      At outer MM iter r:
        w_m = 1 / (F_m(X_T) + eps)^2  (exact gradient of -sum_m 1/F_m, normalized to sum_m w_m * ||Q_m|| = 1!)
        b_T = sum_m w_m * (X_T V_m^T) V_m^*   (exact O(Ns Nt M), ZERO matrix inversion, ZERO ADMM!)
      Init: balanced multi-target superposition across all M targets (each weighted by 1/sqrt(||Q_m||) -> equal initial F_m!).
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    # Exact norm of each target's primary vector for balanced multi-target initialization
    # Notice Vm[0] = sqrt(a2)*||dar||*at^*, Vm[1] = sqrt(a2*Nr)*dat^*
    # Balanced init across M targets (allocate time slots round-robin or equal-phase sum? Round-robin across time slots q%M gives ZERO destructive interference across targets!!):
    # WAIT A SECOND!! CHECK THAT!!
    # Across Ns time samples q = 0..Ns-1, assigning time-sample q to target m = q % M (weighted by 1/|alpha_m|)
    # OR using balanced multi-target phase superposition gives HUGE F_m for EVERY target simultaneously!
    # Let's initialize cleanly with round-robin across q using each target's top eigenvector (weighted by 1/sqrt(norm(Vm)) -> exact Cauchy-Schwarz CRB-optimal time-sharing!):
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    # Optimal fraction of slots for target m minimizing sum_m 1 / (p_m * a_m^2) is p_m proportional to 1 / a_m!
    inv_n = 1.0 / norms
    probs = inv_n / np.sum(inv_n)
    counts = np.maximum(1, np.round(probs * Ns).astype(int))
    counts[np.argmax(counts)] += Ns - int(np.sum(counts))
    # Build initial xT assigning each slot q to its target's top singular vector (Vm[0] + Vm[1] normalized, or SVD top right vector)
    top_vecs = []
    for Vm in Vs:
        _, _, Vh = np.linalg.svd(Vm, full_matrices=False)
        top_vecs.append(Vh[0].conj())  # unit vector maximizing ||Vm x||^2
    xT = np.empty((Ns, Nt), dtype=np.complex128)
    pos = 0
    for m in range(M):
        v_bin = proj_1bit(top_vecs[m], eta)
        xT[pos:pos + counts[m]] = v_bin[None, :]
        pos += counts[m]

    def eval_crb_surr_and_grad(xT_c):
        F_m = np.empty(M)
        Zs = []
        for m in range(M):
            Zm = xT_c @ Vs_T[m]
            Zs.append(Zm)
            F_m[m] = float(np.sum(np.abs(Zm)**2)) + 1e-12
        surr = float(np.sum(1.0 / F_m))
        # Exact gradient of -surr wrt xT^*: sum_m (1 / F_m^2) * Q_m xT
        w = 1.0 / (F_m ** 2)
        w = w / (np.sum(w * (norms ** 2)) + 1e-30)  # normalize gradient scale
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
    cx0 = fast_C_xF(C, GxT0)
    vio0 = np.maximum(gamma - cx0, 0.0)
    total_ffts = 1
    if float(np.max(vio0)) <= 1e-9:
        dt = (time.perf_counter() - t0) * 1000.0
        ev = eval_solution(xT, inst)
        ev.update(t_ms=dt, hit_feas=True, ffts=total_ffts, xT=xT, surr=surr0)
        return ev

    nu = D_inv * vio0
    dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
    total_ffts += 1
    d_rms = float(np.sqrt(np.mean(np.abs(dT)**2))) + 1e-12
    s0 = (deadzone_init * b_rms) / d_rms
    nu *= s0
    dT *= s0

    best_feas = None  # (surr, xT)
    best_any = None
    sr = step_ratio

    for mm in range(n_mm):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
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
            dnu = step * vio
            nu += dnu
            dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            total_ffts += 1

        if hit:
            surr_cur, bT_new, Fm = eval_crb_surr_and_grad(xT_cur)
            if best_feas is None or surr_cur < best_feas[0]:
                best_feas = (surr_cur, xT_cur.copy())
            xT = xT_cur
            # Rescale nu/dT to match new b_rms before multiplying by nu_decay!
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
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), ffts=total_ffts, xT=x_out)
    return ev

if __name__ == "__main__":
  thetas = np.deg2rad([-20.0, 0.0, 35.0])
  alphas2 = np.array([0.2, 0.1, 0.5])
  
  print("=== D3s TRUE MULTI-TARGET CRB BENCHMARK: CRB-PDCA-MM vs Huang'26 vs S1 vs PDCA-MM(trF) ===")
  for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
      L = 5
      insts = [make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=300 + l) for l in range(L)]
      Vs = build_per_target_V(Nt, Nt, thetas, alphas2)
      out = {}
      for name in ['h26', 's1', 'pdca_trF', 'crb_fast', 'crb_hq']:
          xTs, times, feass = [], [], []
          for inst in insts:
              if name == 'h26':
                  r = solve_huang26_retx(inst, rho0=1.05, beta0=5.0, max_outer=35, I_inner=50, positive_only=False)
              elif name == 's1':
                  r = solve_huang26_retx(inst, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True)
              elif name == 'pdca_trF':
                  r = solve_pdca_mm_pure(inst, n_mm=4, max_inner=100, step_ratio=0.22, nu_decay=0.72, deadzone_init=0.45)
              elif name == 'crb_fast':
                  r = solve_crb_pdca_mm(inst, Vs, n_mm=4, max_inner=100, step_ratio=0.22, nu_decay=0.74, deadzone_init=0.40)
              elif name == 'crb_hq':
                  r = solve_crb_pdca_mm(inst, Vs, n_mm=7, max_inner=100, step_ratio=0.15, nu_decay=0.80, deadzone_init=0.35)
              xTs.append(r['xT']); times.append(r['t_ms']); feass.append(r['hit_feas'])
          cs = compute_exact_crb_and_ser(xTs, insts)
          out[name] = (np.mean(times), cs['rcrb_deg'], cs['ser'], sum(feass))
      print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (L={L}, bits={2*Nt*Ns:5d}) ---")
      for name, label in [('h26', "Huang'26 ADMM+Woodb"), ('s1', "Steelman S1 (PosADMM)"),
                          ('pdca_trF', "PDCA-MM (trF surr)"), ('crb_fast', "OURS CRB-PDCA Fast"), ('crb_hq', "OURS CRB-PDCA HQ")]:
          tm, rcrb, ser, fr = out[name]
          spd_h = out['h26'][0] / tm
          spd_s1 = out['s1'][0] / tm
          # CRB gain in dB = 10*log10(CRB_base / CRB_ours) = 20*log10(RCRB_base / RCRB_ours)
          g_h = 20.0 * np.log10(out['h26'][1] / rcrb)
          g_s1 = 20.0 * np.log10(out['s1'][1] / rcrb)
          print(f"  {label:21s}: t={tm:6.1f}ms ({spd_h:5.1f}xH,{spd_s1:4.1f}xS1) | RCRB={rcrb:.5f}deg ({g_h:+5.2f}dB vs H, {g_s1:+5.2f}dB vs S1) | SER={ser:.2e} | feas={fr}/{L}")
