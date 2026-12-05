import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3s_true_crb_pdca_probe import build_per_target_V
from d3t_steelman_crb_stress_probe import make_custom_instance
from d3u_brutal_steelman_check import compute_exact_crb_exact_alphas
from d3w_sol_step6_steelman_duel import (
    balanced_init_xT, eval_harmonic_surr_grad, solve_huang26_faithful
)
from d3z_ours_vs_sfpgd_parity import solve_s1_crb_cached, solve_sf_pgd_posdual_tuned


def fast_CH_nu_sparse(C_conj, nu, act_mask):
    """Only run matvec on violated subcarriers (zeros elsewhere)."""
    out = np.zeros((C_conj.shape[0], C_conj.shape[2]), dtype=np.complex128)
    if np.any(act_mask):
        # C_conj[act]: (Na, 2K, Nt), nu[act]: (Na, 2K) -> (Na, Nt)
        out[act_mask] = np.matmul(nu[act_mask, None, :], C_conj[act_mask])[:, 0, :]
    return out


def solve_crb_pdca_frame_symbol(inst, Vs, Fm_cum=None, n_outer=3, max_first_hit=200, max_refine=60,
                                step_ratio=0.24, nu_decay=0.65, deadzone_init=0.40, init_xT=None):
    """
    Splitting-Free Parseval Harmonic-CRB First-Order Candidate Generation + Positive-Only Dual Cone Ascent:
      - Uses optional frame-accumulated Fisher info Fm_cum from prior symbols in the same frame
        (directly targeting sum_m 1 / (Fm_cum[m] + Fm[m]) at zero extra cost!).
      - Active-subcarrier sparse C^H dnu matvec.
      - Monotone feasible acceptance (only updates best_feas and bT on strictly improving feasible hits).
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    F_base = np.zeros(M) if Fm_cum is None else np.asarray(Fm_cum, dtype=np.float64)

    def eval_surr_grad(xT_c):
        Fm = np.empty(M)
        Zs = []
        for m in range(M):
            Zm = xT_c @ Vs_T[m]
            Zs.append(Zm)
            Fm[m] = float(np.sum(np.abs(Zm)**2)) + 1e-12
        F_tot = F_base + Fm
        surr = float(np.sum(1.0 / F_tot))
        w = 1.0 / (F_tot ** 2)
        w = w / (np.sum(w * (norms ** 2)) + 1e-30)
        bT = np.zeros_like(xT_c)
        for m in range(M):
            bT += w[m] * (Zs[m] @ Vs_conj[m])
        return surr, bT, Fm

    xT = balanced_init_xT(inst, Vs) if init_xT is None else init_xT.copy()
    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    surr0, bT, Fm0 = eval_surr_grad(xT)
    b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
    GxT0 = np.fft.fft(xT, axis=0, norm='ortho')
    ffts = 1
    vio0 = np.maximum(gamma - fast_C_xF(C, GxT0), 0.0)

    best_feas = None
    best_any = (float(np.max(vio0)), xT.copy(), Fm0)
    if float(np.max(vio0)) <= 1e-9:
        best_feas = (surr0, xT.copy(), Fm0)
        nu = np.zeros((Ns, 2 * K))
        dT = np.zeros_like(xT)
    else:
        nu = D_inv * vio0
        act0 = np.any(vio0 > 0.0, axis=1)
        dT = np.fft.ifft(fast_CH_nu_sparse(C_conj, nu, act0), axis=0, norm='ortho')
        ffts += 1
        d_rms = float(np.sqrt(np.mean(np.abs(dT)**2))) + 1e-12
        s0 = (deadzone_init * b_rms) / d_rms
        nu *= s0
        dT *= s0

    sr = step_ratio
    for mm in range(n_outer):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        lim = max_first_hit if best_feas is None else max_refine
        hit = False
        for it in range(lim):
            xT_cur = proj_1bit(bT + dT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            ffts += 1
            vio = np.maximum(gamma - fast_C_xF(C, GxT), 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                break
            if v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy(), None)
            dnu = step * vio
            nu += dnu
            act = np.any(vio > 0.0, axis=1)
            dT += np.fft.ifft(fast_CH_nu_sparse(C_conj, dnu, act), axis=0, norm='ortho')
            ffts += 1

        if hit:
            surr_cur, bT_new, Fm_cur = eval_surr_grad(xT_cur)
            if best_feas is None or surr_cur < best_feas[0]:
                best_feas = (surr_cur, xT_cur.copy(), Fm_cur)
                b_rms_new = float(np.sqrt(np.mean(np.abs(bT_new)**2))) + 1e-12
                ratio_b = b_rms_new / b_rms
                bT = bT_new
                nu *= (nu_decay * ratio_b)
                dT *= (nu_decay * ratio_b)
            else:
                nu *= (0.5 * (1.0 + nu_decay))
                dT *= (0.5 * (1.0 + nu_decay))
        else:
            sr = min(sr * 1.8, 0.8)

    dt = (time.perf_counter() - t0) * 1000.0
    if best_feas is not None:
        x_out, Fm_out = best_feas[1], best_feas[2]
    else:
        x_out = best_any[1]
        Fm_out = np.array([float(np.sum(np.abs(x_out @ Vs_T[m])**2)) + 1e-12 for m in range(M)])
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, hit_feas=(best_feas is not None), ffts=ffts, xT=x_out, Fm=Fm_out)
    return ev


if __name__ == "__main__":
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    a2 = [0.2, 0.1, 0.5]
    for title, Nt, Ns, K, psk in [
        ("16/32/4 QPSK 20dB", 16, 32, 4, 4),
        ("32/64/6 QPSK 20dB", 32, 64, 6, 4),
        ("32/64/4 8PSK 20dB", 32, 64, 4, 8),
        ("64/64/8 QPSK 20dB", 64, 64, 8, 4),
        ("64/128/8 QPSK 20dB", 64, 128, 8, 4),
    ]:
        L = 5
        insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=100.0, eps_c=1e-4, seed=800 + l) for l in range(L)]
        Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
        inits = [balanced_init_xT(ins, Vs) for ins in insts]
        print(f"\n=== {title} ===")

        # S1-CRB-Cached (ADMM)
        xTs_ad, ts_ad, fs_ad = [], [], []
        for ins, x0 in zip(insts, inits):
            r = solve_s1_crb_cached(ins, Vs, max_outer=12, I_inner=50, I_apg=15, init_xT=x0)
            xTs_ad.append(r['xT']); ts_ad.append(r['t_ms']); fs_ad.append(r['hit_feas'])
        rcrb_ad, _, _, _ = compute_exact_crb_exact_alphas(xTs_ad, insts, thetas, a2)
        t_ad = np.mean(ts_ad)
        print(f"  {'S1-CRB-Cached (ADMM)':24s}: t={t_ad:6.1f}ms (1.00x) | RCRB={rcrb_ad:.5f}deg (+0.00dB) | feas={sum(fs_ad)}/{L}")

        for label, n_out, dec, frame_c in [
            ("OURS 1-Step (Sym)", 1, 0.65, False),
            ("OURS 3-Step (Sym,0.65)", 3, 0.65, False),
            ("OURS 3-Step (Frm,0.65)", 3, 0.65, True),
            ("OURS 4-Step (Frm,0.68)", 4, 0.68, True),
        ]:
            xTs, ts, fs = [], [], []
            Fm_cum = np.zeros(len(Vs))
            for ins, x0 in zip(insts, inits):
                r = solve_crb_pdca_frame_symbol(ins, Vs, Fm_cum=(Fm_cum if frame_c else None),
                                                n_outer=n_out, max_first_hit=200, max_refine=60,
                                                step_ratio=0.24, nu_decay=dec, deadzone_init=0.40, init_xT=x0)
                xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
                Fm_cum = Fm_cum + r['Fm']
            rcrb, _, _, _ = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
            tm = np.mean(ts)
            spd = t_ad / tm
            gain = 20.0 * np.log10(rcrb_ad / rcrb)
            print(f"  {label:24s}: t={tm:6.1f}ms ({spd:4.2f}x) | RCRB={rcrb:.5f}deg ({gain:+5.2f}dB) | feas={sum(fs)}/{L}")
