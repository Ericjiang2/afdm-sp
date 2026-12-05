"""
Cycle 2 Probe 1 — Reyhanian, Ramezani, Björnson (arXiv:2608.03014v1, Aug 2026)
"Mask-Compliant Clipping-Aware Precoding for Multi-User MIMO-OFDM Systems"

Measures on exact Sec. V system parameters (Nt=16, K=4, Nr=2, S=64, ell=4, Ncp=16, B=20MHz, Ps=30dBm):
  1. Scale & active-set structure of power (P^s), clipping (chi), and OOB spectral mask (A_n, r).
  2. Convergence speed & wall-clock time of:
       - Pub_4BlockADMM (Eq. 13-18 with cached Cholesky & SVD of B^s)
       - Steelman_2BlockADMM (W vs (Q,X,T) with adaptive rho / over-relaxation)
       - ScaledMetric_2BlockADMM (block-diagonal penalty rho_q, rho_x, rho_t matching 110dB OOB scale!)
       - SlepianNull_ActiveSet / Exact-Subspace probe
"""
import time
import numpy as np


def build_bjornson26_instance(Nt=16, K=4, Nr=2, S=64, ell=4, Ncp=16, P_dBm=30.0, chi=3.0, seed=42):
    rng = np.random.default_rng(seed)
    B_hz = 20e6
    Fs_ell = ell * B_hz
    L = ell * (S + Ncp)
    P_s = 10.0 ** ((P_dBm - 30.0) / 10.0)  # per-subcarrier W (30 dBm = 1.0 W)

    # Spectral mask matrix A_n (Eq. 7): 90 samples per side on [-18,-10.01] U [10.01,18] MHz
    f_pos = np.linspace(10.01e6, 18.0e6, 90)
    f_mask = np.concatenate([-f_pos[::-1], f_pos])
    gam = (ell * S / Fs_ell) * f_mask
    s_idx = np.arange(-S // 2, S // 2)
    diff = gam[:, None] - s_idx[None, :]
    num = np.sin(np.pi * diff * L / (ell * S))
    den = np.sin(np.pi * diff / (ell * S))
    A_n = (1.0 / np.sqrt(ell * S)) * np.exp(1j * np.pi * diff * (ell * Ncp - ell * S + 1) / (ell * S)) * (num / den)

    # Mask PSD S_max(f): -70 to -80 dBm/100kHz over [10.01, 12.5] MHz, flat -80 dBm/100kHz for |f|>=12.5 MHz
    af = np.abs(f_mask)
    s_dbm_100k = np.where(af < 12.5e6, -70.0 - 10.0 * (af - 10.01e6) / (12.5e6 - 10.01e6), -80.0)
    # Convert dBm/100kHz -> W/Hz: 10^((dBm - 30)/10) / 1e5
    S_max_W_Hz = (10.0 ** ((s_dbm_100k - 30.0) / 10.0)) / 1e5
    r_mask = L * Fs_ell * S_max_W_Hz  # Eq. (8): |A_n g|^2 <= r_mask

    # Channel & effective B^s = [U_1^H H_1; ...; U_K^H H_K] (normalized to unit-scale SNR comparable to Sec. V)
    # Sec V: 300 m at 28 GHz -> PL ~ 22*log10(300)+28+20*log10(28) = 54.5+28+28.9 = 111.4 dB -> g ~ 7e-12
    # Noise PSD -174 dBm/Hz over df=312.5 kHz -> sigma_n^2 ~ 1.24e-15 W -> channel SNR ~ P_s * g / sigma_n^2 ~ 5600 (~37 dB)
    # Normalize H by sqrt(sigma_n^2) so noise variance = 1 and signal power scales naturally:
    df = B_hz / S
    sigma2 = (10.0 ** ((-174.0 - 30.0) / 10.0)) * df
    pl_db = 22.0 * np.log10(300.0) + 28.0 + 20.0 * np.log10(28.0)
    g_path = 10.0 ** (-pl_db / 10.0)

    T_taps = 4
    Hs = np.zeros((S, K * Nr, Nt), dtype=np.complex128)
    for k in range(K):
        # Rician K=10 frequency-selective channel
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

    # Normalized 64-QAM symbols
    qam_lv = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=np.float64) / np.sqrt(42.0)
    om = rng.choice(qam_lv, size=(S, K * Nr)) + 1j * rng.choice(qam_lv, size=(S, K * Nr))

    # Build initial MMSE combiners U_k^s from ZF/RZF precoder so B^s = blkdiag(U_k^H) H^s has exact Sec. V scaling!
    Bs = np.zeros_like(Hs)
    for s in range(S):
        H = Hs[s]  # (KNr, Nt)
        # RZF precoder with total power P_s
        V = H.conj().T @ np.linalg.inv(H @ H.conj().T + (sigma2 / P_s) * np.eye(K * Nr))
        V *= np.sqrt(P_s / (np.sum(np.abs(V) ** 2) + 1e-30))
        R_tt = V @ V.conj().T
        for k in range(K):
            Hk = H[k * Nr:(k + 1) * Nr, :]
            Vk = V[:, k * Nr:(k + 1) * Nr]
            Uk = np.linalg.inv(Hk @ R_tt @ Hk.conj().T + sigma2 * np.eye(Nr)) @ (Hk @ Vk)
            Bs[s, k * Nr:(k + 1) * Nr, :] = Uk.conj().T @ Hk

    # Check unconstrained ZF/MMSE transmit vector scale vs chi and OOB mask!
    T_unc = np.zeros((Nt, S), dtype=np.complex128)
    for s in range(S):
        B = Bs[s]
        t_s = np.linalg.lstsq(B, om[s], rcond=None)[0]
        nrm = np.linalg.norm(t_s)
        if nrm > np.sqrt(P_s):
            t_s *= np.sqrt(P_s) / nrm
        T_unc[:, s] = t_s
    # Note: oversampled IDFT X = T (F_{ell S}^H)^T using centered subcarriers
    return dict(Nt=Nt, K=K, Nr=Nr, S=S, ell=ell, Ncp=Ncp, L=L, P_s=P_s, chi=chi,
                A_n=A_n, r_mask=r_mask, Bs=Bs, om=om, T_unc=T_unc, s_idx=s_idx, sigma2=sigma2)


def oversampled_idft(W, ell):
    # W: (Nt, S) corresponding to centered subcarriers [-S/2 .. S/2-1]
    # Matches Eq. (5) F_{ell S}^H g where F^H[n, s] = exp(j 2 pi n s / (ell S)) / sqrt(ell S)
    Nt, S = W.shape
    N_os = ell * S
    buf = np.zeros((Nt, N_os), dtype=np.complex128)
    buf[:, :S // 2] = W[:, S // 2:]          # s = 0 .. S/2-1
    buf[:, N_os - S // 2:] = W[:, :S // 2]   # s = -S/2 .. -1
    # np.fft.ifft(buf, norm='ortho') computes sum_k buf[k] exp(j 2pi n k / N_os) / sqrt(N_os) -> EXACT!
    return np.fft.ifft(buf, axis=1, norm='ortho')


def oversampled_dft_adj(X, S, ell):
    # Adjoint of oversampled_idft: F_{ell S} X
    N_os = ell * S
    Y = np.fft.fft(X, axis=1, norm='ortho')
    return np.concatenate([Y[:, N_os - S // 2:], Y[:, :S // 2]], axis=1)


def eval_solution(T, inst):
    Bs, om, P_s, chi, A_n, r_mask, ell = inst['Bs'], inst['om'], inst['P_s'], inst['chi'], inst['A_n'], inst['r_mask'], inst['ell']
    # Sum-MSE (per subcarrier)
    err = np.einsum('skn,ns->sk', Bs, T) - om
    mse_per_sc = float(np.sum(np.abs(err) ** 2) / inst['S'])
    # Power violation
    pow_ratio = float(np.max(np.sum(np.abs(T) ** 2, axis=0) / P_s))
    # Clipping violation
    X = oversampled_idft(T, ell)
    clip_ratio = float(np.max(np.abs(X)) / chi)
    # Mask violation (dB over mask)
    Q = T @ A_n.T
    mask_ratio = float(np.max((np.abs(Q) ** 2) / r_mask[None, :]))
    mask_excess_db = 10.0 * np.log10(max(mask_ratio, 1e-30))
    return dict(mse=mse_per_sc, pow_r=pow_ratio, clip_r=clip_ratio, mask_db=mask_excess_db,
                n_clip_act=int(np.sum(np.abs(X) >= 0.99 * chi)),
                n_mask_act=int(np.sum((np.abs(Q) ** 2) >= 0.99 * r_mask[None, :])))


def solve_admm_bjorn26(inst, rho_q=1.0, rho_x=1.0, rho_t=1.0, eta_g=1e-4, eta_t=1e-4,
                       max_it=500, over_relax=1.0, tol=1e-4, two_block=False):
    """
    Unified ADMM for Björnson'26 Eq. (11)-(18):
      - rho_q=rho_x=rho_t=rho, over_relax=1.0, two_block=False -> exact Eq. (13) 4-block ADMM (with cached Cholesky & SVD!)
      - two_block=True -> exact 2-block consensus (W vs (Q,X,T)) with optional over-relaxation & block-scaled penalties (rho_q, rho_x, rho_t)!
    """
    t0 = time.perf_counter()
    Nt, S, ell = inst['Nt'], inst['S'], inst['ell']
    A_n, r_mask, chi, P_s = inst['A_n'], inst['r_mask'], inst['chi'], inst['P_s']
    sqrt_r = np.sqrt(r_mask)[None, :]
    Bs, om = inst['Bs'], inst['om']
    G = A_n.shape[0]

    # Precompute Cholesky of M_g = (eta_g + rho_x + rho_t) I_S + rho_q A_n^H A_n
    Mg = (eta_g + rho_x + rho_t) * np.eye(S, dtype=np.complex128) + rho_q * (A_n.conj().T @ A_n)
    Lg = np.linalg.cholesky(Mg)

    # Precompute thin SVD of each B^s (rank <= K*Nr = 8 << Nt) for O(Nt*r) exact T-subproblem!
    # 2 B^H B + (eta_t + rho_t + 2 mu) I = V diag(2 s^2 + d) V^H + d (I - V V^H)
    svd_V = []
    svd_s2 = []
    b_rhs0 = np.zeros((Nt, S), dtype=np.complex128)
    for s in range(S):
        _, sv, Vh = np.linalg.svd(Bs[s], full_matrices=False)
        svd_V.append(Vh.conj().T)  # (Nt, r)
        svd_s2.append(2.0 * (sv ** 2))
        b_rhs0[:, s] = 2.0 * (Bs[s].conj().T @ om[s])

    t_setup = (time.perf_counter() - t0) * 1000.0

    # Init
    W = np.zeros((Nt, S), dtype=np.complex128)
    T = np.zeros((Nt, S), dtype=np.complex128)
    Q = np.zeros((Nt, G), dtype=np.complex128)
    X = np.zeros((Nt, ell * S), dtype=np.complex128)
    Lq = np.zeros_like(Q)
    Lx = np.zeros_like(X)
    Lt = np.zeros_like(T)

    # Precompute F_adj(X) helper
    for it in range(max_it):
        # 1. Q, X, (and T if two_block) updates given W!
        AW = W @ A_n.T
        Zq = AW - Lq / rho_q
        aq = np.abs(Zq)
        Q = Zq * np.minimum(1.0, sqrt_r / np.maximum(aq, 1e-30))

        FW = oversampled_idft(W, ell)
        Zx = FW - Lx / rho_x
        ax = np.abs(Zx)
        X = Zx * np.minimum(1.0, chi / np.maximum(ax, 1e-30))

        if two_block:
            # Update T in parallel with Q, X using W (exact 2-block consensus!)
            rhs_T = b_rhs0 + rho_t * W + Lt
            d0 = eta_t + rho_t
            for s in range(S):
                V = svd_V[s]
                s2 = svd_s2[s]
                r_vec = rhs_T[:, s]
                c_par = V.conj().T @ r_vec
                r_perp = r_vec - V @ c_par
                perp_n2 = float(np.real(np.vdot(r_perp, r_perp)))
                # Check mu = 0
                c0 = c_par / (s2 + d0)
                n2_0 = float(np.sum(np.abs(c0) ** 2)) + perp_n2 / (d0 * d0)
                if n2_0 <= P_s:
                    T[:, s] = V @ c0 + r_perp / d0
                else:
                    # 1D Newton/bisection on f(mu) = sum |c_par|^2/(s2+d0+2mu)^2 + perp_n2/(d0+2mu)^2 - P_s = 0
                    lo, hi = 0.0, max(1.0, np.sqrt(float(np.real(np.vdot(r_vec, r_vec))) / P_s))
                    for _ in range(30):
                        mid = 0.5 * (lo + hi)
                        dm = d0 + 2.0 * mid
                        val = float(np.sum(np.abs(c_par) ** 2 / ((s2 + dm) ** 2))) + perp_n2 / (dm * dm)
                        if val > P_s:
                            lo = mid
                        else:
                            hi = mid
                    dm = d0 + 2.0 * hi
                    T[:, s] = V @ (c_par / (s2 + dm)) + r_perp / dm

        # 3. W-update: M_g W^T = A_n^H (rho_q Q + Lq)^T + F (rho_x X + Lx)^T + (rho_t T - Lt)^T
        # Using over-relaxed Q, X, T if two_block and over_relax != 1.0:
        if two_block and over_relax != 1.0:
            Qr = over_relax * Q + (1.0 - over_relax) * AW
            Xr = over_relax * X + (1.0 - over_relax) * FW
            Tr = over_relax * T + (1.0 - over_relax) * W
        else:
            Qr, Xr, Tr = Q, X, T

        rhs_W = (rho_q * Qr + Lq) @ A_n.conj() + oversampled_dft_adj(rho_x * Xr + Lx, S, ell) + (rho_t * Tr - Lt)
        # Solve M_g W^T = rhs_W^T via cached Cholesky
        y_tmp = np.linalg.solve(Lg, rhs_W.T)
        W = np.linalg.solve(Lg.conj().T, y_tmp).T

        if not two_block:
            # 4. Sequential T-update (Eq. 13 4-block ADMM)
            rhs_T = b_rhs0 + rho_t * W + Lt
            d0 = eta_t + rho_t
            for s in range(S):
                V = svd_V[s]
                s2 = svd_s2[s]
                r_vec = rhs_T[:, s]
                c_par = V.conj().T @ r_vec
                r_perp = r_vec - V @ c_par
                perp_n2 = float(np.real(np.vdot(r_perp, r_perp)))
                c0 = c_par / (s2 + d0)
                n2_0 = float(np.sum(np.abs(c0) ** 2)) + perp_n2 / (d0 * d0)
                if n2_0 <= P_s:
                    T[:, s] = V @ c0 + r_perp / d0
                else:
                    lo, hi = 0.0, max(1.0, np.sqrt(float(np.real(np.vdot(r_vec, r_vec))) / P_s))
                    for _ in range(30):
                        mid = 0.5 * (lo + hi)
                        dm = d0 + 2.0 * mid
                        val = float(np.sum(np.abs(c_par) ** 2 / ((s2 + dm) ** 2))) + perp_n2 / (dm * dm)
                        if val > P_s:
                            lo = mid
                        else:
                            hi = mid
                    dm = d0 + 2.0 * hi
                    T[:, s] = V @ (c_par / (s2 + dm)) + r_perp / dm

        # Dual updates
        AW_new = W @ A_n.T
        FW_new = oversampled_idft(W, ell)
        rq = Q - AW_new
        rx = X - FW_new
        rt = W - T
        Lq += rho_q * rq
        Lx += rho_x * rx
        Lt += rho_t * rt

        if (it + 1) % 25 == 0:
            # Check relative feasibility of W directly
            ev = eval_solution(W, inst)
            if ev['pow_r'] <= 1.002 and ev['clip_r'] <= 1.002 and ev['mask_db'] <= 0.1 and float(np.linalg.norm(rt)) < tol:
                break

    dt_ms = (time.perf_counter() - t0) * 1000.0
    evW = eval_solution(W, inst)
    evT = eval_solution(T, inst)
    return dict(iters=it + 1, t_ms=dt_ms, t_setup_ms=t_setup, evW=evW, evT=evT)


if __name__ == '__main__':
    inst = build_bjornson26_instance(Nt=16, K=4, Nr=2, S=64, ell=4, Ncp=16, P_dBm=30.0, chi=3.0, seed=42)
    print("Unconstrained ZF/MMSE:", eval_solution(inst['T_unc'], inst))
    print(f"sqrt(r_mask) range: [{np.sqrt(inst['r_mask'].min()):.3e}, {np.sqrt(inst['r_mask'].max()):.3e}], ||T_unc||_F={np.linalg.norm(inst['T_unc']):.3f}, max|X_unc|={np.max(np.abs(oversampled_idft(inst['T_unc'], 4))):.3f}")
    for rho in [0.1, 1.0, 10.0, 100.0]:
        r4 = solve_admm_bjorn26(inst, rho_q=rho, rho_x=rho, rho_t=rho, max_it=400, two_block=False)
        print(f"4Block rho={rho:6.1f} | it={r4['iters']:3d} t={r4['t_ms']:6.1f}ms | W: mse={r4['evW']['mse']:.4f} pow={r4['evW']['pow_r']:.3f} clip={r4['evW']['clip_r']:.3f} mask={r4['evW']['mask_db']:+6.2f}dB (act m={r4['evW']['n_mask_act']} c={r4['evW']['n_clip_act']})")
    for rho in [0.1, 1.0, 10.0, 100.0]:
        r2 = solve_admm_bjorn26(inst, rho_q=rho, rho_x=rho, rho_t=rho, max_it=400, over_relax=1.6, two_block=True)
        print(f"2Block rho={rho:6.1f} | it={r2['iters']:3d} t={r2['t_ms']:6.1f}ms | W: mse={r2['evW']['mse']:.4f} pow={r2['evW']['pow_r']:.3f} clip={r2['evW']['clip_r']:.3f} mask={r2['evW']['mask_db']:+6.2f}dB")
    for (rq, rx, rt) in [(100.0, 1.0, 1.0), (1000.0, 1.0, 1.0), (10000.0, 1.0, 1.0), (1000.0, 10.0, 1.0)]:
        rs = solve_admm_bjorn26(inst, rho_q=rq, rho_x=rx, rho_t=rt, max_it=400, over_relax=1.6, two_block=True)
        print(f"Scaled ({rq:6.0f},{rx:3.0f},{rt:3.0f}) | it={rs['iters']:3d} t={rs['t_ms']:6.1f}ms | W: mse={rs['evW']['mse']:.4f} pow={rs['evW']['pow_r']:.3f} clip={rs['evW']['clip_r']:.3f} mask={rs['evW']['mask_db']:+6.2f}dB")
