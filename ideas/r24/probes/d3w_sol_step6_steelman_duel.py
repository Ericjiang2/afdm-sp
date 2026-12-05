import time
import numpy as np
from d3_1bit_ofdm_dfrc_probe import eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3s_true_crb_pdca_probe import build_per_target_V
from d3t_steelman_crb_stress_probe import make_custom_instance
from d3u_brutal_steelman_check import compute_exact_crb_exact_alphas


def balanced_init_xT(inst, Vs):
    Ns, Nt, eta = inst['Ns'], inst['Nt'], inst['eta']
    M = len(Vs)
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
    return xT


def eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms):
    M = len(Vs_T)
    Fm = np.empty(M)
    Zs = []
    for m in range(M):
        Zm = xT @ Vs_T[m]
        Zs.append(Zm)
        Fm[m] = float(np.sum(np.abs(Zm)**2)) + 1e-12
    surr = float(np.sum(1.0 / Fm))
    w = 1.0 / (Fm ** 2)
    w = w / (np.sum(w * (norms ** 2)) + 1e-30)
    bT = np.zeros_like(xT)
    for m in range(M):
        bT += w[m] * (Zs[m] @ Vs_conj[m])
    return surr, bT, Fm


# ============================================================
# 1. Faithful Huang'26 Alg. 1 (with exact stopping, rho*=2, C C^H & rho caching!)
# ============================================================
def solve_huang26_faithful(inst, beta0=0.05, rho0=1.05, rho_max=100.0, max_outer=100,
                           I_inner=100, apg_tol_init=1e-2, apg_max=80, eps_stop=1e-3,
                           eps_nu=1e-4, xi=0.95, scale_beta_with_rho=True, Q_override=None,
                           init_xT=None, track_trace=False):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    Q = inst['Q'] if Q_override is None else Q_override
    C_conj = np.ascontiguousarray(np.conj(C))

    # Eigendecompose Q once (low-rank Woodbury + caching!)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    e_pos = eQ[keep]
    V_pos = VQ[:, keep]
    zeta_max = float(e_pos[-1])

    # Precompute C C^H and C V_pos ONCE (Sol's caching point!)
    CC_H = np.matmul(C, np.swapaxes(C_conj, 1, 2))
    CV = np.matmul(C, V_pos)
    CV_CVH = np.matmul(CV, np.swapaxes(np.conj(CV), 1, 2))

    if init_xT is None:
        xT = proj_1bit(np.tile(V_pos[:, -1], (Ns, 1)), eta)
    else:
        xT = init_xT.copy()
    GxT = np.fft.fft(xT, axis=0, norm='ortho')
    xF = GxT.copy()
    lam = np.zeros_like(xF)
    rho = rho0 * zeta_max

    r_prev = float(np.linalg.norm(xF - GxT))
    # If xF == GxT initially, use r0 after first step or large sentinel? Paper sets r0 = ||xF^0 - GxT^0||
    # In paper, xF^0 and xT^0 can differ or start from xF^0 = GxT^0 (then r0=0 so first step always > xi*r0 -> doubles rho once; use r_prev = max(r0, 1e-12) faithfully!)
    cached_rho = -1.0
    M_all = None
    inv_L = None
    w_e = None
    trace = []

    for ell in range(max_outer):
        base_F = lam + rho * xF
        nu = np.zeros((Ns, 2 * K))
        b_scale = beta0 * (rho / zeta_max) if scale_beta_with_rho else beta0
        for it in range(I_inner):
            zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
            xT_cur = proj_1bit(zT, eta)
            GxT_cur = np.fft.fft(xT_cur, axis=0, norm='ortho')
            subg = gamma - fast_C_xF(C, GxT_cur)
            step_i = b_scale / np.sqrt(it + 1.0)
            nu_next = np.maximum(nu + step_i * subg, 0.0)
            dn = float(np.linalg.norm(nu_next - nu))
            nu = nu_next
            if dn < eps_nu:
                break
        # Recover xT^(ell+1) via Eq. (17) from FINAL nu!
        zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
        xT = proj_1bit(zT, eta)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        vio = np.maximum(gamma - fast_C_xF(C, GxT), 0.0)
        delta_ell = float(np.linalg.norm(vio))

        # Cache M_all, L_all whenever rho unchanged!
        if rho != cached_rho:
            w_e = e_pos / (rho * (rho - e_pos))
            M_all = np.real((1.0 / rho) * CC_H + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
            L_all = np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12
            inv_L = 1.0 / L_all[:, None]
            cached_rho = rho

        q_F = lam - rho * GxT
        qV = q_F @ V_pos.conj()
        Ainv_q = (1.0 / rho) * q_F + (qV * w_e[None, :]) @ V_pos.T
        d_all = fast_C_xF(C, Ainv_q) + gamma

        # APG to eps_ell-stationary point
        eps_ell = max(apg_tol_init * (0.85 ** ell), 1e-5)
        mu = np.zeros((Ns, 2 * K))
        y_mu = np.zeros_like(mu)
        t_apg = 1.0
        for it_a in range(apg_max):
            grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
            mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
            if it_a % 5 == 4:
                # Projected gradient stationarity norm
                pg = (mu_next - y_mu) / inv_L
                if float(np.linalg.norm(pg)) < eps_ell:
                    mu = mu_next
                    break
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
            y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
            mu = mu_next
            t_apg = t_next

        rhs = fast_CH_nu(C_conj, mu) - q_F
        rV = rhs @ V_pos.conj()
        xF = (1.0 / rho) * rhs + (rV * w_e[None, :]) @ V_pos.T

        r_cur = float(np.linalg.norm(xF - GxT))
        lam = lam + rho * (xF - GxT)
        if ell > 0 and r_cur > xi * r_prev:
            rho = min(2.0 * rho, rho_max)
        r_prev = r_cur
        if track_trace:
            trace.append((ell, r_cur, delta_ell, rho))
        if r_cur < eps_stop and delta_ell < eps_stop:
            break

    dt = (time.perf_counter() - t0) * 1000.0
    vio_max = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(xT, axis=0, norm='ortho')), 0.0)))
    ev = eval_solution(xT, inst)
    ev.update(t_ms=dt, hit_feas=(vio_max <= 1e-9), max_vio=vio_max, iters=ell + 1, xT=xT, trace=trace)
    return ev


# ============================================================
# 2. Sol's Steelman #2: Splitting-Free PGD on (Box ∩ CI) via Exact Dual APG Projection + Rounding/Repair!
# ============================================================
def proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu_init=None, max_it=80, tol=1e-5):
    """
    Exact Euclidean projection of zT onto {xT in [-eta, eta] : Re(C G xT) >= gamma}
    via dual APG on:
      max_{mu >= 0}  -0.5 ||xT(mu) - zT||^2 + mu^T (gamma - Re(C G xT(mu)))
      where xT(mu) = proj_box(zT + G^H C^H mu), grad_mu = gamma - Re(C G xT(mu)), Lipschitz <= ||C||_2^2!
    """
    mu = np.zeros((C.shape[0], C.shape[1])) if mu_init is None else mu_init.copy()
    y = mu.copy()
    t = 1.0
    ffts = 0
    for it in range(max_it):
        dT = np.fft.ifft(fast_CH_nu(C_conj, y), axis=0, norm='ortho')
        xT = np.clip((zT + dT).real, -eta, eta) + 1j * np.clip((zT + dT).imag, -eta, eta)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        ffts += 2
        g = gamma - fast_C_xF(C, GxT)
        if float(np.max(g)) <= tol and float(np.max(np.abs(np.minimum(y, -g)))) <= tol * 10:
            break
        mu_next = np.maximum(y + inv_L * g, 0.0)
        # Adaptive restart (O'Donoghue-Candes) for fast convergence!
        if float(np.sum(g * (mu_next - mu))) < 0.0:
            t = 1.0
            y = mu_next
        else:
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t * t))
            y = mu_next + ((t - 1.0) / t_next) * (mu_next - mu)
            t = t_next
        mu = mu_next
    dT = np.fft.ifft(fast_CH_nu(C_conj, mu), axis=0, norm='ortho')
    xT = np.clip((zT + dT).real, -eta, eta) + 1j * np.clip((zT + dT).imag, -eta, eta)
    ffts += 1
    return xT, mu, ffts


def solve_sf_pgd_continuous(inst, Vs, n_pgd=12, pgd_step=0.6, apg_it=60, tol=1e-5, init_xT=None):
    """Exact feasible continuous (Box ∩ CI) Harmonic-CRB solver (gives BOTH true continuous reference AND Steelman #2 base!)."""
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

    # Exact dual Lipschitz constant: ||C_n||_2^2 per subcarrier!
    CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
    L_all = np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12
    inv_L = (1.0 / L_all)[:, None]

    xT = balanced_init_xT(inst, Vs) if init_xT is None else init_xT.copy()
    mu = np.zeros((Ns, 2 * K))
    total_ffts = 0
    # First project onto Box ∩ CI
    xT, mu, f0 = proj_box_ci_dual_apg(xT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it * 2, tol=tol)
    total_ffts += f0
    best_xT = xT.copy()
    best_surr, bT, _ = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms)

    for step_idx in range(n_pgd):
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        zT = xT + (pgd_step * eta / b_rms) * bT
        x_cand, mu, fi = proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it, tol=tol)
        total_ffts += fi
        surr_c, bT_c, _ = eval_harmonic_surr_grad(x_cand, Vs_T, Vs_conj, norms)
        if surr_c < best_surr:
            best_surr = surr_c
            best_xT = x_cand.copy()
            xT = x_cand
            bT = bT_c
        else:
            pgd_step *= 0.5

    dt = (time.perf_counter() - t0) * 1000.0
    vio_max = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(best_xT, axis=0, norm='ortho')), 0.0)))
    return dict(xT=best_xT, max_vio=vio_max, hit_feas=(vio_max <= 1e-4), t_ms=dt, ffts=total_ffts, surr=best_surr, mu=mu)


def solve_sf_pgd_repair(inst, Vs, n_pgd=6, apg_it=40, repair_mode='pos_dual', max_repair=200, init_xT=None):
    """
    Sol's Steelman #2: Splitting-Free PGD on (Box ∩ CI) -> 1-bit rounding -> Repair!
    Repair modes: 'none', 'pos_dual' (warm-started from continuous mu!), 'bitflip' (1-bit greedy)!
    """
    t0 = time.perf_counter()
    res_c = solve_sf_pgd_continuous(inst, Vs, n_pgd=n_pgd, pgd_step=0.6, apg_it=apg_it, tol=1e-4, init_xT=init_xT)
    x_cont = res_c['xT']
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    x_bin = proj_1bit(x_cont, eta)
    ffts = res_c['ffts'] + 1
    vio = np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)
    hit = float(np.max(vio)) <= 1e-9

    if not hit and repair_mode == 'pos_dual':
        D_inv = 1.0 / np.maximum(np.sum(np.abs(C)**2, axis=2), 1e-6)
        b_rms = float(np.sqrt(np.mean(np.abs(x_cont)**2))) + 1e-12
        step_p = (0.22 * b_rms * np.sqrt(Nt)) * D_inv
        dT = np.zeros_like(x_cont)
        for _ in range(max_repair):
            x_bin = proj_1bit(x_cont + dT, eta)
            vio = np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)
            ffts += 1
            if float(np.max(vio)) <= 1e-9:
                hit = True
                break
            dT += np.fft.ifft(fast_CH_nu(C_conj, step_p * vio), axis=0, norm='ortho')
            ffts += 1
    elif not hit and repair_mode == 'bitflip':
        x_bin, hit, _ = bitflip_feas_and_opt(x_bin, inst, Vs, max_flips_feas=max_repair, max_flips_opt=0)

    dt = (time.perf_counter() - t0) * 1000.0
    vio_max = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)))
    ev = eval_solution(x_bin, inst)
    ev.update(t_ms=dt, hit_feas=(vio_max <= 1e-9), max_vio=vio_max, ffts=ffts, xT=x_bin)
    return ev


# ============================================================
# 3. Sol's Steelman #3: Cached 1-Bit Coordinate Descent (Bit-Flipping) for Feasibility + Harmonic CRB!
# ============================================================
def bitflip_feas_and_opt(xT_init, inst, Vs, max_flips_feas=400, max_flips_opt=300):
    """
    Exact cached incremental 1-bit flipping (same language: pure vectorized NumPy!):
      - Flipping bit (q, a, ri in {0:real, 1:imag}) changes xT[q, a] by delta = -2 * (Re or Im)
      - Change in cx[n, j] = Re(C[n, j, a] * F[n, q] * delta)  -> computed across all (n, j) in O(Ns K)!
      - Instead of checking all 2*Ns*Nt bits individually (which would cost O(Ns^2 Nt K) per flip),
        we use exact gradient-of-violation screening to pick top-B candidate bits in 1 IFFT (O(Ns Nt log Ns + Ns Nt K)),
        then compute exact change for top-B (or exact single-pass sweep for small scale)!
      - Actually let's test BOTH: exact gradient-guided 1-bit flip (super fast!) AND pure random/cyclic exact 1-bit sweep!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]

    # Precompute unitary DFT matrix F_Ns for fast rank-1 column update of GxT: (Ns, Ns)
    idx = np.arange(Ns)
    F_mat = np.exp(-2j * np.pi * np.outer(idx, idx) / Ns) / np.sqrt(Ns)

    xT = xT_init.copy()
    GxT = np.fft.fft(xT, axis=0, norm='ortho')
    cx = fast_C_xF(C, GxT)  # (Ns, 2K)

    # Phase A: Feasibility via steepest-descent-of-sum-squared-violation 1-bit flips
    # Gradient of 0.5 * ||[gamma - cx]_+||^2 wrt xT is -G^H C^H [gamma - cx]_+!
    # A flip of coordinate i with sign s_i changes linear term by -2 * eta * s_i * g_i -> pick largest positive improvement!
    hit = False
    flips = 0
    for step in range(max_flips_feas):
        vio = np.maximum(gamma - cx, 0.0)
        v_max = float(np.max(vio))
        if v_max <= 1e-9:
            hit = True
            break
        # Gradient of 0.5 ||vio||^2 wrt xT (exact 1 IFFT)
        gT = np.fft.ifft(fast_CH_nu(C_conj, vio), axis=0, norm='ortho')
        # Score for flipping real part of (q,a): change in <gT, xT> is -2 * xT.real * gT.real (positive means reduces loss!)
        sc_re = -2.0 * xT.real * gT.real
        sc_im = -2.0 * xT.imag * gT.imag
        # Evaluate top-8 candidate flips exactly and take best true violation reduction!
        flat_re = sc_re.ravel()
        flat_im = sc_im.ravel()
        all_sc = np.concatenate([flat_re, flat_im])
        top_k = min(8, all_sc.size)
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
            # Exact incremental update of cx: d_cx[n, j] = Re(C[n, j, a] * F_mat[n, q] * delta)
            dcx = np.real(C[:, :, a] * (F_mat[:, q] * delta)[:, None])
            vio_new = np.maximum(gamma - (cx + dcx), 0.0)
            loss_new = 0.5 * float(np.sum(vio_new * vio_new))
            if loss_new < best_loss - 1e-12:
                best_loss = loss_new
                best_move = (q, a, delta, dcx)
        if best_move is None:
            break
        q, a, delta, dcx = best_move
        xT[q, a] += delta
        cx += dcx
        flips += 1

    # Phase B: Feasible Harmonic-CRB improvement via cached 1-bit flips!
    if hit and max_flips_opt > 0:
        Zs = [xT @ Vs_T[m] for m in range(M)]  # each (Ns, 2)
        Fm = np.array([float(np.sum(np.abs(Zs[m])**2)) + 1e-12 for m in range(M)])
        surr = float(np.sum(1.0 / Fm))
        for step in range(max_flips_opt):
            # Exact gradient of -surr wrt xT
            w = 1.0 / (Fm ** 2)
            bT = np.zeros_like(xT)
            for m in range(M):
                bT += w[m] * (Zs[m] @ Vs_conj[m])
            # Flipping bit (q, a, ri) increases Re<bT, xT> by -2 * Re/Im(xT) * Re/Im(bT)
            sc_re = -2.0 * xT.real * bT.real
            sc_im = -2.0 * xT.imag * bT.imag
            all_sc = np.concatenate([sc_re.ravel(), sc_im.ravel()])
            # Check top-16 candidates for feasibility + true surr decrease!
            top_k = min(16, all_sc.size)
            cand_idx = np.argpartition(all_sc, -top_k)[-top_k:]
            cand_idx = cand_idx[np.argsort(-all_sc[cand_idx])]
            N_tot = Ns * Nt
            accepted = False
            for ci in cand_idx:
                if all_sc[ci] <= 0:
                    break
                is_im = ci >= N_tot
                rem = ci - N_tot if is_im else ci
                q, a = divmod(int(rem), Nt)
                delta = (-2j * xT[q, a].imag) if is_im else (-2.0 * xT[q, a].real)
                dcx = np.real(C[:, :, a] * (F_mat[:, q] * delta)[:, None])
                if float(np.min(cx + dcx - gamma)) < -1e-9:
                    continue
                # Exact O(M) incremental update of Fm!
                Fm_new = Fm.copy()
                for m in range(M):
                    z_old = Zs[m][q]
                    z_new = z_old + delta * Vs[m][:, a]
                    Fm_new[m] += float(np.sum(np.abs(z_new)**2) - np.sum(np.abs(z_old)**2))
                surr_new = float(np.sum(1.0 / Fm_new))
                if surr_new < surr - 1e-12 * surr:
                    xT[q, a] += delta
                    cx += dcx
                    for m in range(M):
                        Zs[m][q] += delta * Vs[m][:, a]
                    Fm = Fm_new
                    surr = surr_new
                    flips += 1
                    accepted = True
                    break
            if not accepted:
                break

    dt = (time.perf_counter() - t0) * 1000.0
    return xT, hit, dt


# ============================================================
# 4. Clean OURS (with Sol's fix: ONLY update bT from accepted improving feasible points! + equal budget 1-step vs 5-step!)
# ============================================================
def solve_ours_clean(inst, Vs, n_outer=5, max_first_hit=200, max_refine=80,
                     step_ratio=0.22, nu_decay=0.75, deadzone_init=0.40,
                     positive_only=True, init_xT=None, target_surr=None):
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

    xT = balanced_init_xT(inst, Vs) if init_xT is None else init_xT.copy()
    row_norm2 = np.sum(np.abs(C)**2, axis=2)
    D_inv = 1.0 / np.maximum(row_norm2, 1e-6)
    sqrt_Nt = np.sqrt(Nt)

    surr0, bT, _ = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms)
    b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
    GxT0 = np.fft.fft(xT, axis=0, norm='ortho')
    ffts = 1
    vio0 = np.maximum(gamma - fast_C_xF(C, GxT0), 0.0)

    best_feas = None
    best_any = (float(np.max(vio0)), xT.copy())
    if float(np.max(vio0)) <= 1e-9:
        best_feas = (surr0, xT.copy())
        nu = np.zeros((Ns, 2 * K))
        dT = np.zeros_like(xT)
    else:
        nu = D_inv * vio0
        dT = np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
        ffts += 1
        d_rms = float(np.sqrt(np.mean(np.abs(dT)**2))) + 1e-12
        s0 = (deadzone_init * b_rms) / d_rms
        nu *= s0
        dT *= s0

    sr = step_ratio
    t_first_feas = None
    for mm in range(n_outer):
        if best_feas is not None and target_surr is not None and best_feas[0] <= target_surr:
            break
        b_rms = float(np.sqrt(np.mean(np.abs(bT)**2))) + 1e-12
        step = (sr * b_rms * sqrt_Nt) * D_inv
        lim = max_first_hit if best_feas is None else max_refine
        hit = False
        for it in range(lim):
            xT_cur = proj_1bit(bT + dT, eta)
            GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
            ffts += 1
            subg = gamma - fast_C_xF(C, GxT)
            vio = np.maximum(subg, 0.0)
            v_max = float(np.max(vio))
            if v_max <= 1e-9:
                hit = True
                if t_first_feas is None:
                    t_first_feas = (time.perf_counter() - t0) * 1000.0
                break
            if v_max < best_any[0]:
                best_any = (v_max, xT_cur.copy())
            if positive_only:
                dnu = step * vio
                nu += dnu
                dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            else:
                nu_new = np.maximum(nu + step * subg, 0.0)
                dnu = nu_new - nu
                nu = nu_new
                dT += np.fft.ifft(fast_CH_nu(C_conj, dnu), axis=0, norm='ortho')
            ffts += 1

        if hit:
            surr_cur, bT_new, _ = eval_harmonic_surr_grad(xT_cur, Vs_T, Vs_conj, norms)
            # MONOTONE FEASIBLE ACCEPTANCE (Sol's Fix #1!):
            # Only update bT if improving (or first feasible hit); otherwise shrink nu gently from best_feas!
            if best_feas is None or surr_cur < best_feas[0]:
                best_feas = (surr_cur, xT_cur.copy())
                b_rms_new = float(np.sqrt(np.mean(np.abs(bT_new)**2))) + 1e-12
                ratio_b = b_rms_new / b_rms
                bT = bT_new
                nu *= (nu_decay * ratio_b)
                dT *= (nu_decay * ratio_b)
            else:
                # Backtrack: keep best_feas's bT and shrink nu slightly less aggressively
                nu *= (0.5 * (1.0 + nu_decay))
                dT *= (0.5 * (1.0 + nu_decay))
        else:
            sr = min(sr * 1.8, 0.8)

    dt = (time.perf_counter() - t0) * 1000.0
    x_out = best_feas[1] if best_feas is not None else best_any[1]
    ev = eval_solution(x_out, inst)
    ev.update(t_ms=dt, t_first=t_first_feas, hit_feas=(best_feas is not None), ffts=ffts, xT=x_out)
    return ev


if __name__ == "__main__":
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    a2 = [0.2, 0.1, 0.5]

    print("=== TEST 1: Faithful Huang'26 Fig. 1/2 Beta Sweep (Nt=8, Ns=32, K=2, QPSK 20dB, seed=600) ===")
    inst8 = make_custom_instance(8, 8, 32, 2, a2, omega_psk=4, P=100.0, eps_c=1e-4, seed=600)
    for b0 in [0.005, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0]:
        r = solve_huang26_faithful(inst8, beta0=b0, rho0=1.05, max_outer=60, I_inner=80, apg_max=40, scale_beta_with_rho=True)
        print(f"  beta0={b0:5.3f}: t={r['t_ms']:6.1f}ms | iters={r['iters']:2d} | max_vio={r['max_vio']:.3e} | feas={r['hit_feas']} | fim={r.get('fim', 0):.3e}")

    print("\n=== TEST 2: Sol's Step 6 Head-to-Head Duel (ALL Splitting-Free & Splitting Rivals, OMP=1) ===")
    for title, Nt, Ns, K, psk in [
        ("16/32/4 QPSK 20dB", 16, 32, 4, 4),
        ("32/64/6 QPSK 20dB", 32, 64, 6, 4),
        ("32/64/4 8PSK 20dB", 32, 64, 4, 8),
        ("64/64/8 QPSK 20dB", 64, 64, 8, 4),
    ]:
        L = 5
        insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=100.0, eps_c=1e-4, seed=800 + l) for l in range(L)]
        Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
        inits = [balanced_init_xT(ins, Vs) for ins in insts]
        print(f"\n--- {title} ---")

        # 0. Exact Feasible Continuous Box-CI Reference
        x_c, tc, vc, fc = [], [], [], []
        for ins, x0 in zip(insts, inits):
            rc = solve_sf_pgd_continuous(ins, Vs, n_pgd=12, apg_it=60, tol=1e-5, init_xT=x0)
            x_c.append(rc['xT']); tc.append(rc['t_ms']); vc.append(rc['max_vio']); fc.append(rc['hit_feas'])
        rcrb_c, _, _, _ = compute_exact_crb_exact_alphas(x_c, insts, thetas, a2)
        print(f"  {'Continuous Box-CI Ref':25s}: t={np.mean(tc):6.1f}ms | RCRB={rcrb_c:.5f}deg | max_vio={max(vc):.2e} | feas={sum(fc)}/{L}")

        rivals = [
            ("Huang26 Faithful (b=0.1)", lambda ins, x0: solve_huang26_faithful(ins, beta0=0.1, rho0=1.05, max_outer=60, I_inner=80, apg_max=40, init_xT=x0)),
            ("SF-PGD + PosDual Repair", lambda ins, x0: solve_sf_pgd_repair(ins, Vs, n_pgd=5, apg_it=35, repair_mode='pos_dual', max_repair=200, init_xT=x0)),
            ("SF-PGD + BitFlip Repair", lambda ins, x0: solve_sf_pgd_repair(ins, Vs, n_pgd=5, apg_it=35, repair_mode='bitflip', max_repair=300, init_xT=x0)),
            ("Direct BitFlip-CD (Init)", lambda ins, x0: (lambda xb, h, dt: dict(xT=xb, hit_feas=h, t_ms=dt, ffts=0))(*bitflip_feas_and_opt(x0, ins, Vs, max_flips_feas=400, max_flips_opt=250))),
            ("OURS 1-Step (EqualInit)", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=1, max_first_hit=200, positive_only=True, init_xT=x0)),
            ("OURS 5-Step FullSubgrad", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=5, max_first_hit=200, max_refine=80, positive_only=False, init_xT=x0)),
            ("OURS 5-Step PosOnly", lambda ins, x0: solve_ours_clean(ins, Vs, n_outer=5, max_first_hit=200, max_refine=80, positive_only=True, init_xT=x0)),
        ]
        for label, fn in rivals:
            xTs, ts, fs = [], [], []
            for ins, x0 in zip(insts, inits):
                r = fn(ins, x0)
                xTs.append(r['xT']); ts.append(r['t_ms']); fs.append(r['hit_feas'])
            rcrb, _, _, _ = compute_exact_crb_exact_alphas(xTs, insts, thetas, a2)
            gap = 20.0 * np.log10(rcrb / rcrb_c)
            print(f"  {label:25s}: t={np.mean(ts):6.1f}ms | RCRB={rcrb:.5f}deg ({gap:+5.2f}dB vs Cont) | feas={sum(fs)}/{L}")
