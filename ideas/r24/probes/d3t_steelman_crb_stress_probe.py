import time
import numpy as np
from scipy.special import erfcinv, erfc
from d3_1bit_ofdm_dfrc_probe import make_instance, eval_solution, proj_1bit
from d3j_fair_benchmark_probe import fast_CH_nu, fast_C_xF
from d3q_clean_algorithm_probe import compute_exact_crb_and_ser
from d3s_true_crb_pdca_probe import build_per_target_V, solve_crb_pdca_mm

def solve_s1_crb_admm(inst, Vs, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True, reweight=True):
    """
    Strongest ADMM Steelman (S1-CRB): Huang'26 ADMM upgraded with:
      (1) positive-only Perceptron in time-domain update (if positive_only=True)
      (2) low-rank Woodbury A^{-1}
      (3) Harmonic-CRB inverse-squared-FIM reweighting Q_eff = sum_m w_m Q_m (or static balanced Q_bal if reweight=False)!
    """
    t0 = time.perf_counter()
    Ns, Nt, K, eta, C, gamma = inst['Ns'], inst['Nt'], inst['K'], inst['eta'], inst['C'], inst['gamma']
    C_conj = np.ascontiguousarray(np.conj(C))
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])

    # Balanced initial Q_bal = sum_m (1 / ||Q_m||) Q_m (static inverse-power balanced)
    Qs = [Vm.conj().T @ Vm for Vm in Vs]
    w_static = 1.0 / (norms ** 2)
    Q_cur = sum(w_static[m] * Qs[m] for m in range(M))
    Q_cur = Q_cur / np.linalg.norm(Q_cur, 2)

    # Balanced multi-target time-sharing init (same fair init as CRB-PDCA-MM!)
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
    rho = rho0 * 1.0
    rho_max = 100.0
    r_prev = np.inf
    best_feas = None
    best_any = None

    eQ, VQ = np.linalg.eigh(Q_cur)
    keep = eQ > 1e-10
    e_pos = eQ[keep]
    V_pos = VQ[:, keep]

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
        Fm = np.array([float(np.sum(np.abs(xT @ Vs_T[m])**2)) + 1e-12 for m in range(M)])
        surr = float(np.sum(1.0 / Fm))
        if best_any is None or best_v < best_any[0]:
            best_any = (best_v, xT.copy())
        if best_v <= 1e-6:
            if best_feas is None or surr < best_feas[0]:
                best_feas = (surr, xT.copy())

        if reweight and ell % 5 == 0 and ell > 0:
            w = 1.0 / (Fm ** 2)
            Q_cur = sum(w[m] * Qs[m] for m in range(M))
            Q_cur = Q_cur / (np.linalg.norm(Q_cur, 2) + 1e-30)
            eQ, VQ = np.linalg.eigh(Q_cur)
            keep = eQ > 1e-10
            e_pos = eQ[keep]
            V_pos = VQ[:, keep]
            rho = max(rho, rho0 * float(e_pos[-1]))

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

def make_custom_instance(Nt, Nr, Ns, K, alphas2, omega_psk=4, P=100.0, eps_c=1e-4, seed=0):
    rng = np.random.default_rng(seed)
    sigc2 = 1.0
    eta = np.sqrt(P / (2.0 * Nt))
    thetas = np.deg2rad([-20.0, 0.0, 35.0])
    n_t = np.arange(Nt) - (Nt - 1) / 2.0
    n_r = np.arange(Nr) - (Nr - 1) / 2.0
    Q = np.zeros((Nt, Nt), dtype=np.complex128)
    for th, a2 in zip(thetas, alphas2):
        at = np.exp(-1j * np.pi * n_t * np.sin(th))
        ar = np.exp(-1j * np.pi * n_r * np.sin(th))
        dat = (-1j * np.pi * n_t * np.cos(th)) * at
        dar = (-1j * np.pi * n_r * np.cos(th)) * ar
        B = np.outer(dar, at.conj()) + np.outer(ar, dat.conj())
        Q += a2 * (B.conj().T @ B)
    Q = Q / np.linalg.norm(Q, 2)
    H = (rng.standard_normal((Ns, K, Nt)) + 1j * rng.standard_normal((Ns, K, Nt))) / np.sqrt(2.0)
    syms = np.exp(1j * (np.pi / omega_psk + 2 * np.pi / omega_psk * rng.integers(0, omega_psk, size=(Ns, K))))
    tan_phi = np.tan(np.pi / omega_psk)
    gamma = np.sqrt(sigc2) * erfcinv(eps_c) / np.cos(np.pi / omega_psk)
    H_tilde = np.conj(syms)[:, :, None] * np.conj(H)
    C = np.zeros((Ns, 2 * K, Nt), dtype=np.complex128)
    C[:, 0::2, :] = (tan_phi - 1j) * H_tilde
    C[:, 1::2, :] = (tan_phi + 1j) * H_tilde
    return dict(Nt=Nt, Nr=Nr, Ns=Ns, K=K, P=P, eta=eta, Q=Q, C=C, gamma=gamma)

if __name__ == "__main__":
  thetas = np.deg2rad([-20.0, 0.0, 35.0])
  scenarios = [
      ("Unequal RCS (0.2,0.1,0.5) QPSK 20dB Nt=32 Ns=64 K=6", 32, 64, 6, [0.2, 0.1, 0.5], 4, 100.0),
      ("Equal RCS   (0.3,0.3,0.3) QPSK 20dB Nt=32 Ns=64 K=6", 32, 64, 6, [0.3, 0.3, 0.3], 4, 100.0),
      ("Unequal RCS (0.2,0.1,0.5) 8PSK 20dB Nt=32 Ns=64 K=4", 32, 64, 4, [0.2, 0.1, 0.5], 8, 100.0),
      ("Unequal RCS (0.2,0.1,0.5) QPSK 15dB Nt=32 Ns=64 K=4", 32, 64, 4, [0.2, 0.1, 0.5], 4, 31.62),
      ("Large Scale (0.2,0.1,0.5) QPSK 20dB Nt=64 Ns=128 K=8", 64, 128, 8, [0.2, 0.1, 0.5], 4, 100.0),
  ]

  for title, Nt, Ns, K, a2, psk, P in scenarios:
      L = 5
      insts = [make_custom_instance(Nt, Nt, Ns, K, a2, omega_psk=psk, P=P, seed=400 + l) for l in range(L)]
      Vs = build_per_target_V(Nt, Nt, thetas, np.array(a2))
      out = {}
      for name in ['s1_crb', 'ours_1mm', 'ours_4mm']:
          xTs, times, feass = [], [], []
          for inst in insts:
              if name == 's1_crb':
                  r = solve_s1_crb_admm(inst, Vs, rho0=1.05, beta0=1.0, max_outer=35, I_inner=50, positive_only=True, reweight=True)
              elif name == 'ours_1mm':
                  r = solve_crb_pdca_mm(inst, Vs, n_mm=1, max_inner=120, step_ratio=0.22, nu_decay=0.74, deadzone_init=0.40)
              elif name == 'ours_4mm':
                  r = solve_crb_pdca_mm(inst, Vs, n_mm=4, max_inner=120, step_ratio=0.22, nu_decay=0.74, deadzone_init=0.40)
              xTs.append(r['xT']); times.append(r['t_ms']); feass.append(r['hit_feas'])
          M = 3
          alphas = np.sqrt(np.array(a2)) * np.exp(1j * np.array([0.3, -1.1, 0.8]))
          df, Tsym = 15e3, 1.0 / 15e3
          taus = np.array([1.2e-6, 2.5e-6, 3.8e-6])
          vs = np.array([120.0, -250.0, 310.0])
          n_t = np.arange(Nt) - (Nt - 1) / 2.0
          at = np.exp(-1j * np.pi * np.outer(n_t, np.sin(thetas)))
          ar = at
          dat = (-1j * np.pi * np.outer(n_t, np.cos(thetas))) * at
          dar = dat
          F_mat = np.zeros((5 * M, 5 * M))
          n_idx = np.arange(Ns)
          for l_i in range(L):
              xF = np.fft.fft(xTs[l_i], axis=0, norm='ortho')
              atH_x = xF @ np.conj(at)
              datH_x = xF @ np.conj(dat)
              ph = np.exp(-1j * 2 * np.pi * np.outer(n_idx * df, taus) + 1j * 2 * np.pi * l_i * Tsym * vs[None, :])
              J = np.empty((5 * M, Ns * Nt), dtype=np.complex128)
              for m in range(M):
                  base_s = (ph[:, m] * atH_x[:, m])[:, None] * ar[:, m][None, :]
                  J[m] = (alphas[m] * ((ph[:, m] * atH_x[:, m])[:, None] * dar[:, m][None, :]
                                       + (ph[:, m] * datH_x[:, m])[:, None] * ar[:, m][None, :])).ravel()
                  J[M + m] = (alphas[m] * (-1j * 2 * np.pi * n_idx * df)[:, None] * base_s).ravel()
                  J[2 * M + m] = (alphas[m] * (1j * 2 * np.pi * l_i * Tsym) * base_s).ravel()
                  J[3 * M + m] = base_s.ravel()
                  J[4 * M + m] = (1j * base_s).ravel()
              F_mat += (2.0 / 0.1) * np.real(J @ J.conj().T)
          F_tt, F_te, F_ee = F_mat[:M, :M], F_mat[:M, M:], F_mat[M:, M:]
          ds = np.sqrt(np.maximum(np.diag(F_ee), 1e-30))
          efim = F_tt - (F_te / ds[None, :]) @ np.linalg.solve(F_ee / np.outer(ds, ds), (F_te / ds[None, :]).T)
          rcrb = float(np.rad2deg(np.sqrt(np.trace(np.linalg.inv(efim)))))
          out[name] = (np.mean(times), rcrb, sum(feass))
      print(f"\n=== {title} ===")
      for name, label in [('s1_crb', 'Steelman S1-CRB (ADMM)'), ('ours_1mm', 'Ablation CRB-PDCA 1-MM'), ('ours_4mm', 'OURS CRB-PDCA 4-MM')]:
          tm, rcrb, fr = out[name]
          spd = out['s1_crb'][0] / tm
          gain = 20.0 * np.log10(out['s1_crb'][1] / rcrb)
          print(f"  {label:24s}: t={tm:6.1f}ms ({spd:4.1f}x S1-CRB) | RCRB={rcrb:.5f}deg ({gain:+5.2f}dB vs S1-CRB) | feas={fr}/{L}")
