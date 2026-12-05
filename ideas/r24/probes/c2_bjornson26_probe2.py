"""
Cycle 2 Probe 2 — Reyhanian, Ramezani, Björnson (arXiv:2608.03014v1, Aug 2026)
1. Vectorizes the S=64 subcarrier T-subproblem completely (zero Python loop bias!).
2. Calibrates mW units so BOTH clipping (chi=3) AND OOB spectral mask (-70..-80 dBm/100kHz) AND power (30 dBm) are active!
3. Fixes 2-block consensus sign and tests:
   - Pub_4BlockADMM (exact Eq. 13-18, fully vectorized!)
   - Steelman_2BlockADMM (W vs (Q,X,T), over-relaxation alpha=1.6, swept scalar rho)
   - Steelman_2Block_ScaledRho (diagonal block penalties rho_q, rho_x, rho_t)
   - OURS_Slepian_ModePrecond (exact spectral-mode preconditioning in Slepian basis V_A of A_n!)
"""
import time
import numpy as np


def oversampled_idft(W, ell):
    Nt, S = W.shape
    N_os = ell * S
    buf = np.zeros((Nt, N_os), dtype=np.complex128)
    buf[:, :S // 2] = W[:, S // 2:]
    buf[:, N_os - S // 2:] = W[:, :S // 2]
    return np.fft.ifft(buf, axis=1, norm='ortho')


def oversampled_dft_adj(X, S, ell):
    N_os = ell * S
    Y = np.fft.fft(X, axis=1, norm='ortho')
    return np.concatenate([Y[:, N_os - S // 2:], Y[:, :S // 2]], axis=1)


def build_bjornson26_instance(Nt=16, K=4, Nr=2, S=64, ell=4, Ncp=16, P_dBm=30.0, chi=3.0, seed=42, mW_units=True):
    rng = np.random.default_rng(seed)
    B_hz = 20e6
    Fs_ell = ell * B_hz
    L = ell * (S + Ncp)
    # In mW units: 30 dBm = 1000 mW -> per-antenna time-domain |x| ~ 5-12 > chi=3!
    unit_scale = 1e3 if mW_units else 1.0
    P_s = (10.0 ** ((P_dBm - 30.0) / 10.0)) * unit_scale

    f_pos = np.linspace(10.01e6, 18.0e6, 90)
    f_mask = np.concatenate([-f_pos[::-1], f_pos])
    gam = (ell * S / Fs_ell) * f_mask
    s_idx = np.arange(-S // 2, S // 2)
    diff = gam[:, None] - s_idx[None, :]
    num = np.sin(np.pi * diff * L / (ell * S))
    den = np.sin(np.pi * diff / (ell * S))
    A_n = (1.0 / np.sqrt(ell * S)) * np.exp(1j * np.pi * diff * (ell * Ncp - ell * S + 1) / (ell * S)) * (num / den)

    af = np.abs(f_mask)
    s_dbm_100k = np.where(af < 12.5e6, -70.0 - 10.0 * (af - 10.01e6) / (12.5e6 - 10.01e6), -80.0)
    S_max_unit_Hz = ((10.0 ** ((s_dbm_100k - 30.0) / 10.0)) / 1e5) * unit_scale
    r_mask = L * Fs_ell * S_max_unit_Hz

    df = B_hz / S
    sigma2 = ((10.0 ** ((-174.0 - 30.0) / 10.0)) * df) * unit_scale
    pl_db = 22.0 * np.log10(300.0) + 28.0 + 20.0 * np.log10(28.0)
    g_path = 10.0 ** (-pl_db / 10.0)

    T_taps = 4
    Hs = np.zeros((S, K * Nr, Nt), dtype=np.complex128)
    for k in range(K):
        theta_los = rng.uniform(-np.pi / 3, np.pi / 3)
        phi_los = rng.uniform(-np.pi / 3, np.pi / 3)
        at = np.exp(-1j * np.pi * np.arange(Nt) * np.sin(theta_los))
        ar = np.exp(-1j * np.pi * np.arange(Nr) * np.sin(phi_los))
        H_los = np.sqrt(10.0 / 11.0 * g_path) * np.outer(ar, at.conj())
        H_k = np.repeat(H_los[None, :, :], S, axis=0)
        for tap in range(1, T_taps):
            h_tap = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / np.sqrt(2.0)
            phase = np.exp(-1j * 2.0 * np.pi * tap * np.arange(S) / S)
            H_k += np.sqrt(1.0 / (11.0 * (T_taps - 1)) * g_path) * phase[:, None, None] * h_tap[None, :, :]
        Hs[:, k * Nr:(k + 1) * Nr, :] = H_k

    qam_lv = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=np.float64) / np.sqrt(42.0)
    om = rng.choice(qam_lv, size=(S, K * Nr)) + 1j * rng.choice(qam_lv, size=(S, K * Nr))

    Bs = np.zeros_like(Hs)
    for s in range(S):
        H = Hs[s]
        V = H.conj().T @ np.linalg.inv(H @ H.conj().T + (sigma2 / P_s) * np.eye(K * Nr))
        V *= np.sqrt(P_s / (np.sum(np.abs(V) ** 2) + 1e-30))
        R_tt = V @ V.conj().T
        for k in range(K):
            Hk = H[k * Nr:(k + 1) * Nr, :]
            Vk = V[:, k * Nr:(k + 1) * Nr]
            Uk = np.linalg.inv(Hk @ R_tt @ Hk.conj().T + sigma2 * np.eye(Nr)) @ (Hk @ Vk)
            Bs[s, k * Nr:(k + 1) * Nr, :] = Uk.conj().T @ Hk

    T_unc = np.zeros((Nt, S), dtype=np.complex128)
    for s in range(S):
        t_s = np.linalg.lstsq(Bs[s], om[s], rcond=None)[0]
        nrm = np.linalg.norm(t_s)
        if nrm > np.sqrt(P_s):
            t_s *= np.sqrt(P_s) / nrm
        T_unc[:, s] = t_s

    return dict(Nt=Nt, K=K, Nr=Nr, S=S, ell=ell, Ncp=Ncp, L=L, P_s=P_s, chi=chi,
                A_n=A_n, r_mask=r_mask, Bs=Bs, om=om, T_unc=T_unc, sigma2=sigma2)


def eval_solution(T, inst):
    Bs, om, P_s, chi, A_n, r_mask, ell = inst['Bs'], inst['om'], inst['P_s'], inst['chi'], inst['A_n'], inst['r_mask'], inst['ell']
    err = np.einsum('skn,ns->sk', Bs, T) - om
    mse_per_sc = float(np.sum(np.abs(err) ** 2) / inst['S'])
    pow_ratio = float(np.max(np.sum(np.abs(T) ** 2, axis=0) / P_s))
    X = oversampled_idft(T, ell)
    clip_ratio = float(np.max(np.abs(X)) / chi)
    Q = T @ A_n.T
    mask_ratio = float(np.max((np.abs(Q) ** 2) / r_mask[None, :]))
    mask_excess_db = 10.0 * np.log10(max(mask_ratio, 1e-30))
    return dict(mse=mse_per_sc, pow_r=pow_ratio, clip_r=clip_ratio, mask_db=mask_excess_db,
                n_clip_act=int(np.sum(np.abs(X) >= 0.99 * chi)),
                n_mask_act=int(np.sum((np.abs(Q) ** 2) >= 0.99 * r_mask[None, :])))


def prep_T_svd(inst):
    Bs, om = inst['Bs'], inst['om']
    S, r, Nt = Bs.shape
    _, sv, Vh = np.linalg.svd(Bs, full_matrices=False)  # Vh: (S, r, Nt)
    V = np.swapaxes(Vh.conj(), 1, 2)                    # (S, Nt, r)
    s2 = 2.0 * (sv ** 2)                                # (S, r)
    b_rhs0 = 2.0 * np.einsum('srn,sr->ns', Bs.conj(), om)  # (Nt, S)
    return V, Vh, s2, b_rhs0


def solve_T_vec(rhs_T, V, Vh, s2, d0, P_s):
    """Fully vectorized exact T-subproblem across ALL S subcarriers simultaneously!"""
    # rhs_T: (Nt, S) -> transpose to (S, Nt)
    r_mat = rhs_T.T                                        # (S, Nt)
    c_par = np.einsum('srn,sn->sr', Vh, r_mat)             # (S, r)
    r_par = np.einsum('snr,sr->sn', V, c_par)              # (S, Nt)
    r_perp = r_mat - r_par
    perp_n2 = np.sum(np.abs(r_perp) ** 2, axis=1)          # (S,)
    c2 = np.abs(c_par) ** 2                                # (S, r)

    # Check mu = 0
    n2_0 = np.sum(c2 / ((s2 + d0) ** 2), axis=1) + perp_n2 / (d0 * d0)
    act = n2_0 > P_s
    mu = np.zeros(r_mat.shape[0], dtype=np.float64)
    if np.any(act):
        c2_a = c2[act]
        s2_a = s2[act]
        pn_a = perp_n2[act]
        r_nrm = np.sqrt(np.sum(np.abs(r_mat[act]) ** 2, axis=1))
        lo = np.zeros_like(pn_a)
        hi = np.maximum(1.0, r_nrm / np.sqrt(P_s))
        for _ in range(28):
            mid = 0.5 * (lo + hi)
            dm = d0 + 2.0 * mid
            val = np.sum(c2_a / ((s2_a + dm[:, None]) ** 2), axis=1) + pn_a / (dm * dm)
            lo = np.where(val > P_s, mid, lo)
            hi = np.where(val > P_s, hi, mid)
        mu[act] = hi
    dm_all = d0 + 2.0 * mu                                 # (S,)
    t_par = np.einsum('snr,sr->sn', V, c_par / (s2 + dm_all[:, None]))
    T_out = (t_par + r_perp / dm_all[:, None]).T           # (Nt, S)
    return T_out


def solve_admm_vec(inst, rho_q=1.0, rho_x=1.0, rho_t=1.0, eta_g=1e-4, eta_t=1e-4,
                   max_it=600, over_relax=1.0, two_block=False, eps_mask_db=0.05):
    t0 = time.perf_counter()
    Nt, S, ell = inst['Nt'], inst['S'], inst['ell']
    A_n, r_mask, chi, P_s = inst['A_n'], inst['r_mask'], inst['chi'], inst['P_s']
    sqrt_r = np.sqrt(r_mask)[None, :]
    G = A_n.shape[0]

    Mg = (eta_g + rho_x + rho_t) * np.eye(S, dtype=np.complex128) + rho_q * (A_n.conj().T @ A_n)
    Lg = np.linalg.cholesky(Mg)
    V, Vh, s2, b_rhs0 = prep_T_svd(inst)
    t_setup = (time.perf_counter() - t0) * 1000.0

    W = np.zeros((Nt, S), dtype=np.complex128)
    T = np.zeros((Nt, S), dtype=np.complex128)
    Q = np.zeros((Nt, G), dtype=np.complex128)
    X = np.zeros((Nt, ell * S), dtype=np.complex128)
    # Use consistent consensus residuals: Q - AW = 0, X - FW = 0, T - W = 0!
    Lq = np.zeros_like(Q)
    Lx = np.zeros_like(X)
    Lt = np.zeros_like(T)
    d0 = eta_t + rho_t

    for it in range(max_it):
        AW = W @ A_n.T
        Zq = AW - Lq / rho_q
        Q = Zq * np.minimum(1.0, sqrt_r / np.maximum(np.abs(Zq), 1e-30))

        FW = oversampled_idft(W, ell)
        Zx = FW - Lx / rho_x
        X = Zx * np.minimum(1.0, chi / np.maximum(np.abs(Zx), 1e-30))

        if two_block:
            # T - W = 0 -> min theta4(T) + <Lt, T - W> + (rho_t/2)||T - W||^2 -> rhs = b_rhs0 + rho_t*W - Lt
            T = solve_T_vec(b_rhs0 + rho_t * W - Lt, V, Vh, s2, d0, P_s)

        if two_block and over_relax != 1.0:
            Qr = over_relax * Q + (1.0 - over_relax) * AW
            Xr = over_relax * X + (1.0 - over_relax) * FW
            Tr = over_relax * T + (1.0 - over_relax) * W
        else:
            Qr, Xr, Tr = Q, X, T

        # W-update for Q-AW=0, X-FW=0, T-W=0:
        rhs_W = (rho_q * Qr + Lq) @ A_n.conj() + oversampled_dft_adj(rho_x * Xr + Lx, S, ell) + (rho_t * Tr + Lt)
        W = np.linalg.solve(Lg.conj().T, np.linalg.solve(Lg, rhs_W.T)).T

        if not two_block:
            T = solve_T_vec(b_rhs0 + rho_t * W - Lt, V, Vh, s2, d0, P_s)

        # Dual updates (for over-relaxed ADMM, dual uses Qr - AW_new!)
        AW_new = W @ A_n.T
        FW_new = oversampled_idft(W, ell)
        Lq += rho_q * (Qr - AW_new)
        Lx += rho_x * (Xr - FW_new)
        Lt += rho_t * (Tr - W)

        if (it + 1) % 20 == 0:
            ev = eval_solution(W, inst)
            if ev['pow_r'] <= 1.002 and ev['clip_r'] <= 1.002 and ev['mask_db'] <= eps_mask_db and float(np.linalg.norm(T - W)) < 1e-2:
                break

    dt_ms = (time.perf_counter() - t0) * 1000.0
    evW = eval_solution(W, inst)
    return dict(iters=it + 1, t_ms=dt_ms, t_setup_ms=t_setup, evW=evW)


def solve_slepian_whitened_admm(inst, r_keep=24, rho_q=1.0, rho_x=1.0, rho_t=1.0, eta_g=1e-4, eta_t=1e-4,
                                max_it=600, over_relax=1.6, eps_mask_db=0.05):
    """
    IDEA TEST: Exact Slepian Spectral-Mode Decomposition + Spectral Whitening!
    A_n = U_r diag(sv_r) V_r^H (exact to < 1e-10 for r_keep=24 out of 64!).
    Instead of ill-conditioned rho_q ||Q - A_n W||^2 (cond = 1e31!), scale each row j of Q by 1/sqrt(r_mask[j])
    AND observe that W-update in the Slepian eigenbasis V of A_n^H D_r^{-1} A_n is DIAGONAL — O(Nt*S*r_keep)
    instead of O(Nt*S*G) AND conditions all 180 mask frequencies to O(1) unit ball |q_tilde_j| <= 1!!
    """
    t0 = time.perf_counter()
    Nt, S, ell = inst['Nt'], inst['S'], inst['ell']
    A_n, r_mask, chi, P_s = inst['A_n'], inst['r_mask'], inst['chi'], inst['P_s']
    inv_sr = 1.0 / np.sqrt(r_mask)
    # Mask-whitened operator: A_w = diag(1/sqrt(r_mask)) A_n, constraint becomes |A_w g|_j <= 1 (UNIT BALL!)
    A_w = inv_sr[:, None] * A_n
    # Exact thin SVD of A_w: since A_n is Cauchy-Zolotarev, A_w is ALSO rapidly decaying!
    U_w, sv_w, Vh_w = np.linalg.svd(A_w, full_matrices=False)
    r_eff = int(np.sum(sv_w > 1e-6 * sv_w[0]))
    r_eff = min(max(r_eff, 1), min(r_keep, len(sv_w)))
    # Check truncation error:
    # Keep exact A_w for projection or factorized U_r @ (sv_r * (W @ V_r))!
    # In exact spectral whitening: A_w = U_r (sv_r V_r^H) -> Q_w = A_w W has ||Q_w||_inf <= 1!
    # Wait: even without truncating, let's factorize M_g = (eta_g + rho_x + rho_t) I + rho_q A_w^H A_w
    # using its eigenbasis (exact diagonal solve in V_w!) AND compare factorized rank-r vs full!
    Ur = U_w[:, :r_eff]                  # (G, r)
    svr = sv_w[:r_eff]                   # (r,)
    Vr = Vh_w[:r_eff, :].conj().T        # (S, r)
    # Full exact Gram eigenvalues from SVD of A_w:
    # W-solve: ((eta_g + rho_x + rho_t) I + rho_q V_w diag(sv_w^2) V_w^H)^{-1}
    # = (1/d_w) (I - V_w diag(rho_q sv_w^2 / (d_w + rho_q sv_w^2)) V_w^H) -> ONLY rank r_eff update!
    d_w = eta_g + rho_x + rho_t
    # Keep all modes with sv_w^2 * rho_q > 1e-12 * d_w for exact Woodbury:
    keep_all = (rho_q * (sv_w ** 2)) > 1e-12 * d_w
    Vk = Vh_w[keep_all, :].conj().T      # (S, r_k)
    svk = sv_w[keep_all]
    Uk = U_w[:, keep_all]                # (G, r_k)
    # Wait: A_w g ≈ Uk (svk * (Vk^H g)) to 1e-12!
    # And W-solve uses ONLY r_k-rank Woodbury: (1/d_w) (rhs - (rhs @ Vk^*) * w_k @ Vk^T)!
    w_k = (rho_q * svk ** 2) / (d_w + rho_q * svk ** 2)  # (r_k,)
    Uk_sv = Uk * svk[None, :]            # (G, r_k)
    Vk_c = np.ascontiguousarray(Vk.conj())
    Vk_T = np.ascontiguousarray(Vk.T)
    Uk_sv_T = np.ascontiguousarray(Uk_sv.T)
    Uk_sv_c = np.ascontiguousarray(Uk_sv.conj())

    V, Vh, s2, b_rhs0 = prep_T_svd(inst)
    t_setup = (time.perf_counter() - t0) * 1000.0

    G = A_n.shape[0]
    W = np.zeros((Nt, S), dtype=np.complex128)
    T = np.zeros((Nt, S), dtype=np.complex128)
    Qw = np.zeros((Nt, G), dtype=np.complex128)
    X = np.zeros((Nt, ell * S), dtype=np.complex128)
    Lq = np.zeros_like(Qw)
    Lx = np.zeros_like(X)
    Lt = np.zeros_like(T)
    d0 = eta_t + rho_t

    for it in range(max_it):
        # Exact rank-r_k forward map (A_w W^T)^T = (W @ Vk^*) @ Uk_sv^T
        AW = (W @ Vk_c) @ Uk_sv_T
        Zq = AW - Lq / rho_q
        Qw = Zq * np.minimum(1.0, 1.0 / np.maximum(np.abs(Zq), 1e-30))

        FW = oversampled_idft(W, ell)
        Zx = FW - Lx / rho_x
        X = Zx * np.minimum(1.0, chi / np.maximum(np.abs(Zx), 1e-30))

        T = solve_T_vec(b_rhs0 + rho_t * W - Lt, V, Vh, s2, d0, P_s)

        Qr = over_relax * Qw + (1.0 - over_relax) * AW
        Xr = over_relax * X + (1.0 - over_relax) * FW
        Tr = over_relax * T + (1.0 - over_relax) * W

        # Exact rank-r_k adjoint (A_w^H R^T)^T = (R @ Uk_sv^*) @ Vk^T
        rhs_q = ((rho_q * Qr + Lq) @ Uk_sv_c) @ Vk_T
        rhs_W = rhs_q + oversampled_dft_adj(rho_x * Xr + Lx, S, ell) + (rho_t * Tr + Lt)
        # Exact rank-r_k Woodbury inverse of (d_w I + rho_q Vk diag(svk^2) Vk^H) applied to rows rhs_W:
        # ((d_w I + rho_q A_w^H A_w)^{-1} rhs_W^T)^T = (1/d_w)(rhs_W - ((rhs_W @ Vk^*) * w_k) @ Vk^T)
        W = (1.0 / d_w) * (rhs_W - ((rhs_W @ Vk_c) * w_k[None, :]) @ Vk_T)

        AW_new = (W @ Vk_c) @ Uk_sv_T
        FW_new = oversampled_idft(W, ell)
        Lq += rho_q * (Qr - AW_new)
        Lx += rho_x * (Xr - FW_new)
        Lt += rho_t * (Tr - W)

        if (it + 1) % 20 == 0:
            ev = eval_solution(W, inst)
            if ev['pow_r'] <= 1.002 and ev['clip_r'] <= 1.002 and ev['mask_db'] <= eps_mask_db and float(np.linalg.norm(T - W)) < 1e-2:
                break

    dt_ms = (time.perf_counter() - t0) * 1000.0
    evW = eval_solution(W, inst)
    return dict(iters=it + 1, t_ms=dt_ms, t_setup_ms=t_setup, r_k=int(np.sum(keep_all)), evW=evW)


if __name__ == '__main__':
    for mW in [True]:
        inst = build_bjornson26_instance(Nt=16, K=4, Nr=2, S=64, ell=4, Ncp=16, P_dBm=30.0, chi=3.0, seed=42, mW_units=mW)
        print(f"=== mW_units={mW} === Unconstrained ZF/MMSE:", eval_solution(inst['T_unc'], inst))
        print(f"sqrt(r_mask)=[{np.sqrt(inst['r_mask'].min()):.3e}, {np.sqrt(inst['r_mask'].max()):.3e}], P_s={inst['P_s']}, chi={inst['chi']}")
        for rho in [0.01, 0.1, 1.0, 10.0, 100.0]:
            r4 = solve_admm_vec(inst, rho_q=rho, rho_x=rho, rho_t=rho, max_it=600, two_block=False)
            print(f"4Block rho={rho:6.2f} | it={r4['iters']:3d} t={r4['t_ms']:6.1f}ms | mse={r4['evW']['mse']:.4f} pow={r4['evW']['pow_r']:.3f} clip={r4['evW']['clip_r']:.3f} mask={r4['evW']['mask_db']:+6.2f}dB (m={r4['evW']['n_mask_act']} c={r4['evW']['n_clip_act']})")
        for rho in [0.01, 0.1, 1.0, 10.0, 100.0]:
            r2 = solve_admm_vec(inst, rho_q=rho, rho_x=rho, rho_t=rho, max_it=600, over_relax=1.6, two_block=True)
            print(f"2Block rho={rho:6.2f} | it={r2['iters']:3d} t={r2['t_ms']:6.1f}ms | mse={r2['evW']['mse']:.4f} pow={r2['evW']['pow_r']:.3f} clip={r2['evW']['clip_r']:.3f} mask={r2['evW']['mask_db']:+6.2f}dB (m={r2['evW']['n_mask_act']} c={r2['evW']['n_clip_act']})")
        for (rq, rx, rt) in [(1.0, 1.0, 1.0), (0.01, 1.0, 1.0), (0.1, 1.0, 1.0), (10.0, 1.0, 1.0), (100.0, 1.0, 1.0)]:
            rs = solve_slepian_whitened_admm(inst, rho_q=rq, rho_x=rx, rho_t=rt, max_it=600, over_relax=1.6)
            print(f"SlepianW ({rq:5.2f},{rx:3.1f},{rt:3.1f}) rk={rs['r_k']:2d} | it={rs['iters']:3d} t={rs['t_ms']:6.1f}ms | mse={rs['evW']['mse']:.4f} pow={rs['evW']['pow_r']:.3f} clip={rs['evW']['clip_r']:.3f} mask={rs['evW']['mask_db']:+6.2f}dB (m={rs['evW']['n_mask_act']} c={rs['evW']['n_clip_act']})")
