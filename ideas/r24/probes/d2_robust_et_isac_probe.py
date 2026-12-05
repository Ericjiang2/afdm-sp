import numpy as np
from scipy.optimize import minimize

def unpack_herm_psd(vec, K):
    L = np.zeros((K, K), dtype=np.complex128)
    idx = 0
    for i in range(K):
        L[i, i] = vec[idx]
        idx += 1
        for j in range(i):
            L[i, j] = vec[idx] + 1j * vec[idx + 1]
            idx += 2
    return L @ L.conj().T

def pack_mat(M):
    K = M.shape[0]
    L = np.linalg.cholesky(M + 1e-12 * np.eye(K))
    v = []
    for i in range(K):
        v.append(np.real(L[i, i]))
        for j in range(i):
            v.append(np.real(L[i, j]))
            v.append(np.imag(L[i, j]))
    return np.array(v)

def solve_reduced_sdp(H_tilde, Nt, P_T, gamma, sigma2, eps2, forbid_null_Wk=False):
    K = H_tilde.shape[1]
    n_mat = K * K
    H_pinv = np.linalg.pinv(H_tilde.conj().T)  # H_tilde^H @ H_pinv = I
    p_comm = 0.90 * P_T / K
    W_init = []
    for k in range(K):
        v = H_pinv[:, k]
        v = v / np.linalg.norm(v) * np.sqrt(p_comm)
        W_init.append(np.outer(v, v.conj()) + 1e-5 * np.eye(K))
    R0_init = 1e-5 * np.eye(K)
    alpha_tot_init = 0.05 * P_T / (Nt - K)
    alpha0_init = alpha_tot_init * (1.0 if forbid_null_Wk else 0.5)
    alphak_init = 0.0 if forbid_null_Wk else 0.5 * alpha_tot_init / K

    x0_parts = [pack_mat(W) for W in W_init] + [pack_mat(R0_init)]
    R_init = sum(W_init) + R0_init
    mu_init = []
    for k in range(K):
        Psi = (1.0 + 1.0 / gamma) * W_init[k] - R_init
        eigs = np.linalg.eigvalsh(Psi)
        lb = max(0.0, -eigs[0], alpha_tot_init - (1.0 + 1.0 / gamma) * alphak_init) + 1e-4
        found = None
        for cand in np.geomspace(lb, lb + 1e5, 400):
            hk = H_tilde[:, k]
            Mk = np.zeros((K + 1, K + 1), dtype=np.complex128)
            Mk[:K, :K] = cand * np.eye(K) + Psi
            Mk[:K, K] = Psi @ hk
            Mk[K, :K] = (Psi @ hk).conj()
            Mk[K, K] = np.real(hk.conj() @ Psi @ hk) - sigma2 - cand * eps2
            if np.linalg.eigvalsh(Mk)[0] > 1e-6:
                found = cand
                break
        if found is None:
            return None
        mu_init.append(found)

    x0_parts.append(np.log(mu_init))
    x0_parts.append(np.array([np.log(alpha0_init)]))
    if not forbid_null_Wk:
        x0_parts.append(np.log(np.full(K, alphak_init)))
    x = np.concatenate(x0_parts)

    def decode(x):
        Ws = [unpack_herm_psd(x[k*n_mat:(k+1)*n_mat], K) for k in range(K)]
        R0 = unpack_herm_psd(x[K*n_mat:(K+1)*n_mat], K)
        pos = (K + 1) * n_mat
        mu = np.exp(np.clip(x[pos:pos+K], -25, 25))
        pos += K
        a0 = float(np.exp(np.clip(x[pos], -25, 25)))
        pos += 1
        if forbid_null_Wk:
            ak = np.zeros(K)
        else:
            ak = np.exp(np.clip(x[pos:pos+K], -25, 25))
        return Ws, R0, mu, a0, ak

    def barrier_obj(x, t_bar):
        Ws, R0, mu, a0, ak = decode(x)
        R_tilde = sum(Ws) + R0
        a_tot = a0 + float(np.sum(ak))
        p_slack = P_T - float(np.real(np.trace(R_tilde))) - (Nt - K) * a_tot
        if p_slack <= 0:
            return 1e12
        eR = np.linalg.eigvalsh(R_tilde)
        if eR[0] <= 1e-12:
            return 1e12
        crb = float(np.sum(1.0 / eR)) + (Nt - K) / a_tot
        bar = -np.log(p_slack) - np.sum(np.log(mu)) - np.log(a0)
        if not forbid_null_Wk:
            bar -= np.sum(np.log(ak))
        for k in range(K):
            null_slack = mu[k] + (1.0 + 1.0 / gamma) * ak[k] - a_tot
            if null_slack <= 0:
                return 1e12
            bar -= np.log(null_slack)
            Psi = (1.0 + 1.0 / gamma) * Ws[k] - R_tilde
            hk = H_tilde[:, k]
            Mk = np.empty((K + 1, K + 1), dtype=np.complex128)
            Mk[:K, :K] = mu[k] * np.eye(K) + Psi
            Mk[:K, K] = Psi @ hk
            Mk[K, :K] = Mk[:K, K].conj()
            Mk[K, K] = np.real(hk.conj() @ Psi @ hk) - sigma2 - mu[k] * eps2
            eM = np.linalg.eigvalsh(Mk)
            if eM[0] <= 0:
                return 1e12
            bar -= np.sum(np.log(eM))
        return crb + t_bar * bar

    for t_bar in [1e-1, 1e-2, 1e-3, 1e-4, 1e-5, 1e-6]:
        res = minimize(barrier_obj, x, args=(t_bar,), method='BFGS', options={'maxiter': 500, 'gtol': 1e-6})
        x = res.x

    Ws, R0, mu, a0, ak = decode(x)
    R_tilde = sum(Ws) + R0
    a_tot = a0 + float(np.sum(ak))
    crb = float(np.real(np.trace(np.linalg.inv(R_tilde)))) + (Nt - K) / a_tot
    ratios = []
    for k in range(K):
        ev = np.sort(np.linalg.eigvalsh(Ws[k]))[::-1]
        ratios.append(ev[1] / max(ev[0], 1e-12))
    return dict(crb=crb, Ws=Ws, R0=R0, R_tilde=R_tilde, mu=mu, a0=a0, ak=ak, a_tot=a_tot,
                subspace_ev_ratio=ratios)

def worst_case_sinr_rank1(H_tilde, W_vecs, R_tilde, a_tot, sigma2, eps2):
    K = H_tilde.shape[1]
    wc_sinrs = []
    for k in range(K):
        hk = H_tilde[:, k]
        wk = W_vecs[:, k]
        Wk = np.outer(wk, wk.conj())
        lo, hi = 1e-6, 1e4
        for _ in range(45):
            mid = 0.5 * (lo + hi)
            Psi = (1.0 + 1.0 / mid) * Wk - R_tilde
            eP, VP = np.linalg.eigh(Psi)
            mu_lb = max(a_tot, -eP[0]) + 1e-12
            c = VP.conj().T @ (Psi @ hk)
            c2 = np.abs(c) ** 2
            base = float(np.real(hk.conj() @ Psi @ hk)) - sigma2
            def g(mu_val):
                return base - mu_val * eps2 - float(np.sum(c2 / (mu_val + eP)))
            gprime_lb = -eps2 + float(np.sum(c2 / (mu_lb + eP) ** 2))
            if gprime_lb <= 0:
                mu_star = mu_lb
            else:
                ml, mh = mu_lb, mu_lb + 1.0
                while -eps2 + float(np.sum(c2 / (mh + eP) ** 2)) > 0:
                    mh *= 2.0
                    if mh > 1e12: break
                for _ in range(50):
                    mm = 0.5 * (ml + mh)
                    if -eps2 + float(np.sum(c2 / (mm + eP) ** 2)) > 0:
                        ml = mm
                    else:
                        mh = mm
                mu_star = 0.5 * (ml + mh)
            if g(mu_star) >= 0:
                lo = mid
            else:
                hi = mid
        wc_sinrs.append(lo)
    return np.array(wc_sinrs)

rng = np.random.default_rng(42)
Nt, K = 32, 3
P_T = 10.0
sigma2 = 0.1
gamma_dB = 10.0
gamma = 10.0 ** (gamma_dB / 10.0)

H = (rng.standard_normal((Nt, K)) + 1j * rng.standard_normal((Nt, K))) / np.sqrt(2.0)
U, H_tilde = np.linalg.qr(H)
avg_norm2 = np.mean(np.sum(np.abs(H_tilde)**2, axis=0))

for eps_rel in [0.05, 0.10, 0.15, 0.20, 0.25]:
    eps2 = (eps_rel ** 2) * avg_norm2
    sol_full = solve_reduced_sdp(H_tilde, Nt, P_T, gamma, sigma2, eps2, forbid_null_Wk=False)
    sol_r1   = solve_reduced_sdp(H_tilde, Nt, P_T, gamma, sigma2, eps2, forbid_null_Wk=True)
    if sol_full is None or sol_r1 is None:
        print(f"eps_rel={eps_rel:.2f}: infeasible init (full={sol_full is not None}, r1={sol_r1 is not None})")
        continue

    W_lm = np.zeros((K, K), dtype=np.complex128)
    for k in range(K):
        hk = H_tilde[:, k]
        v = sol_full['Ws'][k] @ hk
        W_lm[:, k] = v / np.sqrt(np.real(hk.conj() @ v))
    wc_lm = worst_case_sinr_rank1(H_tilde, W_lm, sol_full['R_tilde'], sol_full['a_tot'], sigma2, eps2)

    W_r1 = np.zeros((K, K), dtype=np.complex128)
    for k in range(K):
        ev, evec = np.linalg.eigh(sol_r1['Ws'][k])
        W_r1[:, k] = np.sqrt(max(ev[-1], 0.0)) * evec[:, -1]
    wc_r1 = worst_case_sinr_rank1(H_tilde, W_r1, sol_r1['R_tilde'], sol_r1['a_tot'], sigma2, eps2)

    print(f"=== eps_rel={eps_rel:.2f} (Nt={Nt}, K={K}, target={gamma_dB:.1f} dB) ===")
    print(f"  Full SDR:    CRB={sol_full['crb']:.4f}, a_tot={sol_full['a_tot']:.4f}, a0={sol_full['a0']:.3e}, ak={[round(x,4) for x in sol_full['ak']]}, mu={[round(x,4) for x in sol_full['mu']]}, sub_ev2/ev1={[round(r,5) for r in sol_full['subspace_ev_ratio']]}")
    print(f"    -> LM rank-1 WC-SINR (dB): {[round(10*np.log10(x), 2) for x in wc_lm]}  (DROP = {[round(10*np.log10(x)-gamma_dB, 2) for x in wc_lm]} dB!)")
    print(f"  No-Null SDR: CRB={sol_r1['crb']:.4f} (+{10*np.log10(sol_r1['crb']/sol_full['crb']):.2f} dB vs fake SDR), a_tot={sol_r1['a_tot']:.4f}, mu={[round(x,4) for x in sol_r1['mu']]}, sub_ev2/ev1={[round(r,6) for r in sol_r1['subspace_ev_ratio']]}")
    print(f"    -> Rank-1 WC-SINR (dB):    {[round(10*np.log10(x), 2) for x in wc_r1]}")
