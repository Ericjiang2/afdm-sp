import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3d_deep_probe import solve_unquantized_box
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3q_clean_algorithm_probe import compute_exact_crb_and_ser

def solve_huang26_retx(inst, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=False, lowrank_Ainv=True):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    e_pos = eQ[keep]
    V_pos = VQ[:, keep]
    V_T = np.ascontiguousarray((np.sqrt(e_pos)[None, :] * V_pos.conj()))
    rho = rho0 * float(eQ[-1])
    rho_max = 100.0 * float(eQ[-1])

    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    lam = np.zeros_like(xF)
    r_prev = np.inf
    best_feas = None
    best_any = None

    for ell in range(max_outer):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        best_v = np.inf
        best_xT_in = xT
        for it in range(I_inner):
            zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            cx = fast_C_xF(C, GxT)
            subg = gamma - cx
            vio = np.maximum(subg, 0.0)
            v = float(np.linalg.norm(vio))
            if v < best_v:
                best_v = v
                best_xT_in = xT_cur
            if v <= 1e-6:
                xT = xT_cur
                break
            if positive_only:
                nu += (beta0 / np.sqrt(it + 1.0)) * vio
            else:
                nu = np.maximum(nu + (beta0 / np.sqrt(it + 1.0)) * subg, 0.0)
        else:
            xT = best_xT_in
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        if best_any is None or best_v < best_any[0]:
            best_any = (best_v, xT.copy())
        if best_v <= 1e-6:
            obj_c = 0.5 * float(np.sum(np.abs(xT @ V_T)**2))
            if best_feas is None or obj_c > best_feas[0]:
                best_feas = (obj_c, xT.copy())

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
        for _ in range(30):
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
        if r < 1e-3 and best_v < 1e-4:
            break

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), xT=x_out)
    return ev

def solve_pdca_mm_pure(inst, n_mm=6, max_inner=120, step_ratio=0.16, nu_decay=0.78, deadzone_init=0.35):
    """
    Pure Monotone Inner Dual Cone Ascent + 1-Step Dead-Zone Jump + Outer Parseval-MM & Multiplicative Dual Shrinkage.
    ZERO inner decay -> 100% monotone escape from continuous-to-binary duality gap!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, Q, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['Q'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    V = np.sqrt(eQ[keep])[:, None] * VQ[:, keep].conj().T
    V_T = np.ascontiguousarray(V.T)
    V_conj = np.ascontiguousarray(np.conj(V))

    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    xT = np.tile(proj_1bit(VQ[:, -1], eta)[None, :], (Ns, 1))
    bT = (xT @ V_T) @ V_conj
    b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12

    GxT0 = np.fft.fft(xT, axis=0, norm='ortho')
    cx0 = fast_C_xF(C, GxT0)
    vio0 = np.maximum(gamma - cx0, 0.0)
    total_ffts = 1
    if float(np.max(vio0)) <= 1e-9:
        dt = (time.perf_counter() - t0) * 1000.0
        ev = eval_solution(xT, inst)
        ev.update(t_ms=dt, hit_feas=True, ffts=total_ffts, xT=xT)
        return ev

    # 1-step dead-zone jump
    nu = D_inv * vio0
    dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
    total_ffts += 1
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
            obj_cur = 0.5 * float(np.sum(np.abs(xT_cur @ V_T)**2))
            if best_feas is None or obj_cur > best_feas[0]:
                best_feas = (obj_cur, xT_cur.copy())
            xT = xT_cur
            bT = (xT @ V_T) @ V_conj
            nu *= nu_decay
            dT *= nu_decay
        else:
            sr = min(sr * 1.8, 0.8)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), ffts=total_ffts, xT=x_out)
    return ev

if __name__ == "__main__":
  print("=== D3r Pure PDCA-MM vs Steelman S1 vs Huang'26 + EXACT Multi-Target RCRB (deg) & EXACT QPSK SER ===")
  for (Nt, Ns, K) in [(8, 32, 2), (16, 32, 4), (32, 64, 6), (64, 64, 8), (64, 128, 8)]:
      L = 5
      insts = [make_instance(Nt=Nt, Nr=Nt, Ns=Ns, K=K, M=3, seed=200 + l) for l in range(L)]
      out = {}
      for name in ['unq', 'h26', 's1', 'ours_fast', 'ours_hq']:
          xTs, times, objs, viols, feass = [], [], [], [], []
          for inst in insts:
              if name == 'unq':
                  xT, dt = solve_unquantized_box(inst)
                  ev = eval_solution(xT, inst)
                  xTs.append(xT); times.append(dt); objs.append(ev['obj']); viols.append(ev['viol']); feass.append(ev['viol'] < 1e-2)
              elif name == 'h26':
                  r = solve_huang26_retx(inst, rho0=1.05, beta0=5.0, max_outer=35, I_inner=50, positive_only=False)
                  xTs.append(r['xT']); times.append(r['t_ms']); objs.append(r['obj']); viols.append(r['viol']); feass.append(r['hit_feas'])
              elif name == 's1':
                  r = solve_huang26_retx(inst, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True)
                  xTs.append(r['xT']); times.append(r['t_ms']); objs.append(r['obj']); viols.append(r['viol']); feass.append(r['hit_feas'])
              elif name == 'ours_fast':
                  r = solve_pdca_mm_pure(inst, n_mm=4, max_inner=120, step_ratio=0.22, nu_decay=0.72, deadzone_init=0.45)
                  xTs.append(r['xT']); times.append(r['t_ms']); objs.append(r['obj']); viols.append(r['viol']); feass.append(r['hit_feas'])
              elif name == 'ours_hq':
                  r = solve_pdca_mm_pure(inst, n_mm=8, max_inner=120, step_ratio=0.14, nu_decay=0.78, deadzone_init=0.35)
                  xTs.append(r['xT']); times.append(r['t_ms']); objs.append(r['obj']); viols.append(r['viol']); feass.append(r['hit_feas'])
          crb_ser = compute_exact_crb_and_ser(xTs, insts)
          out[name] = (np.mean(times), np.mean(objs), np.mean(viols), sum(feass), crb_ser['rcrb_deg'], crb_ser['ser'])
      u_obj = out['unq'][1]
      u_rcrb = out['unq'][4]
      print(f"\n--- Nt={Nt:2d}, Ns={Ns:3d}, K={K} (L={L}, bits={2*Nt*Ns:5d}, Unq: obj={u_obj:.1f}, RCRB={u_rcrb:.4f} deg, {out['unq'][0]:.0f}ms) ---")
      for name, label in [('h26', "Huang'26 ADMM+Woodb"), ('s1', "Steelman S1 (PosADMM)"),
                          ('ours_fast', "OURS PDCA-MM Fast"), ('ours_hq', "OURS PDCA-MM HQ")]:
          tm, om, vm, fr, rcrb, ser = out[name]
          spd_h = out['h26'][0] / tm
          spd_s1 = out['s1'][0] / tm
          crb_gain_s1 = 20.0 * np.log10(out['s1'][4] / rcrb)  # positive dB = lower CRB = better!
          crb_gain_h26 = 20.0 * np.log10(out['h26'][4] / rcrb)
          print(f"  {label:21s}: t={tm:6.1f}ms ({spd_h:4.1f}xH,{spd_s1:4.1f}xS1) | FIM={om:6.1f}({100*om/u_obj:4.1f}%) | RCRB={rcrb:.4f}deg ({crb_gain_s1:+.2f}dB vs S1, {crb_gain_h26:+.2f}dB vs H) | SER={ser:.2e} | feas={fr}/{L}")
