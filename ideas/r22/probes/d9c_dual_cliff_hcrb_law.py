#!/usr/bin/env python3
"""5-second exact check of the TWO-CLIFF Fundamental Theorem for Modular Oscillator Arrays:
  Cliff 1 (Linear Combiner Cliff):       N_T,lin_cliff = B / R_J           (complex subspace rank min(B, N_T R_J))
  Cliff 2 (Universal ML / Nonlinear PR): N_T,NL_cliff  = 2*(B - R_J)       (real Jacobian rank 2*R_J + N_T - 1 <= 2*B - 2)
    => Whenever R_J >= B / 2 (e.g., B=32, R_J=16, load factor 1/2), Separate LOs (N_T = B) has
       D_real = 2*B - 2*R_J - (B - 1) = B - 2*R_J + 1 <= 1 < 2 real DOFs for complex s_0 in C,
       so EVERY receiver (including Oracle ML / Gauss-Newton gifted exact H_0, H_J!) collapses at N_T = B,
       whereas modular sub-tiling N_T in {4, 8} preserves D_real = 25..29 real DOFs!
Also checks exact Hybrid Fisher / Schur-complement SINR law vs Monte Carlo across R_J in {4, 8, 12, 16}!
"""
import time
import numpy as np
from d9b_revival_phase_retrieval_test import (
    build_rasekh_exact_psd, sample_pll_trajectories, qpsk_syms, qpsk_ber, causal_dd_track, gn_tile_phase_and_amp
)


def exact_hybrid_fim_sinr_mc(rng, B, NT, RJ, P_int, sigma2, sigma_phi2_inno, sigma_phi2_hp, n_mc=80):
    """Computes exact snapshot-by-snapshot Hybrid Fisher Information (HCRB) effective SINR for s_0 in C,
    and compares with closed-form Real-DOF law:
       At high P_int, each Complex symbol s_0 has 2 real components with average Fisher precision per component:
      J_eff_per_real_comp approx (1 / sigma2) * ((2*B - 2*R_J - (NT - 1)) / 2)_+  (when phase prior is weak vs P_int)!
    """
    N0 = B // NT
    rho_j = P_int / RJ
    E_T = np.kron(np.eye(NT), np.ones((N0, 1)))  # B x NT
    sinrs_fim = []
    for _ in range(n_mc):
        h0 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(2.0)
        H_j = (rng.standard_normal((B, RJ)) + 1j * rng.standard_normal((B, RJ))) / np.sqrt(2.0)
        w_j = np.sqrt(rho_j / 2.0) * (rng.standard_normal(RJ) + 1j * rng.standard_normal(RJ))
        u = H_j @ w_j  # strong interference vector at snapshot n
        # Real observation model: y_r = [Re(y); Im(y)] in R^{2B}, noise cov = (sigma2 / 2) I_{2B}
        # Jacobian wrt s0_r = [Re(s0), Im(s0)] (2 cols):
        A_s = np.block([[np.real(h0)[:, None], -np.imag(h0)[:, None]],
                        [np.imag(h0)[:, None],  np.real(h0)[:, None]]])  # 2B x 2
        # Jacobian wrt w_j_r (2*RJ cols):
        A_j = np.block([[np.real(H_j), -np.imag(H_j)],
                        [np.imag(H_j),  np.real(H_j)]])  # 2B x 2RJ
        # Jacobian wrt relative tile phases delta_phi in R^{NT} (in zero-sum subspace orthogonal to 1_NT!):
        # j * diag(u) * E_T -> Re = -diag(Im(u)) E_T, Im = diag(Re(u)) E_T
        A_phi_full = np.vstack([-np.imag(u)[:, None] * E_T, np.real(u)[:, None] * E_T])  # 2B x NT
        # Project onto zero-mean tile phases (since mean tile phase (1/NT) sum phi_t is tracked / common self-noise!)
        # Wait: keep full NT phases with prior precision (1 / sigma_phi2_inno) I_NT, EXCEPT common mode 1_NT/sqrt(NT)
        # is absorbed into s0 phase and contributes bar_alpha_hp / NT multiplicative self-noise!
        # Let U_orth be NT x (NT - 1) orthonormal basis orthogonal to 1_NT:
        if NT > 1:
            Q_nt, _ = np.linalg.qr(np.column_stack([np.ones(NT), np.eye(NT)[:, :-1]]))
            U_rel = Q_nt[:, 1:]  # NT x (NT - 1)
            A_phi = A_phi_full @ U_rel  # 2B x (NT - 1)
            A_nuis = np.hstack([A_j, A_phi])  # 2B x (2RJ + NT - 1)
            P_prior = np.diag(np.concatenate([np.zeros(2 * RJ), np.full(NT - 1, 1.0 / max(sigma_phi2_inno, 1e-6))]))
        else:
            A_nuis = A_j
            P_prior = np.zeros((2 * RJ, 2 * RJ))

        inv_s2 = 2.0 / sigma2  # precision per real dimension!
        J_ss = inv_s2 * (A_s.T @ A_s)  # 2 x 2
        J_sn = inv_s2 * (A_s.T @ A_nuis)
        J_nn = inv_s2 * (A_nuis.T @ A_nuis) + P_prior + 1e-9 * np.eye(A_nuis.shape[1])
        J_schur = J_ss - J_sn @ np.linalg.solve(J_nn, J_sn.T)  # 2 x 2 precision on [Re s0, Im s0]
        cov_s0 = np.linalg.inv(J_schur + 1e-12 * np.eye(2))
        mse_add = float(np.trace(cov_s0))  # E[|s0_hat - s0|^2] = Var(Re) + Var(Im)!
        alpha_hp = np.exp(-sigma_phi2_hp)
        sinr_snap = alpha_hp / ((1.0 - alpha_hp) / NT + mse_add)
        sinrs_fim.append(sinr_snap)
    return 10.0 * np.log10(np.mean(sinrs_fim))


def closed_form_nl_sinr_db(B, NT, RJ, P_int, sigma2, sigma_phi2_inno, sigma_phi2_hp):
    """Zero-fitting closed-form Universal Nonlinear / HCRB SINR Law!
    Real observation space has dimension 2*B; coherent rank-RJ interference removes 2*R_J real dims,
    leaving 2*(B - R_J) real dims. Each of the (NT - 1) relative tile phases has real Fisher norm
    (2/sigma2) * (1 - R_J/B) * (P_int / NT) vs prior precision 1 / sigma_phi2_inno:
      eta_phase = gamma_phi / (1 + gamma_phi),  where gamma_phi = (2 * (1 - R_J/B) * P_int * sigma_phi2_inno) / (NT * sigma2).
    Effective complex array gain S1_NL = ((2*B - 2*R_J - (NT - 1) * eta_phase) / 2) / sigma2  (Wait: for 2x2 inverse trace:
    if Re and Im of s_0 see random projection into D_r = 2*B - 2*R_J - (NT - 1)*eta_phase real dimensions out of 2*B:
    Wait — for 2x2 Wishart W_2(D_r, sigma2/2), E[tr(W_2^{-1})] = 2 * (sigma2/2) / (D_r - 2 - 1)? Let's check both D_r/2 and Wishart (D_r - 2)/2!)
    """
    gamma_phi = (2.0 * max(1.0 - RJ / B, 0.05) * P_int * sigma_phi2_inno) / (NT * sigma2)
    eta_ph = (gamma_phi / (1.0 + gamma_phi)) if NT > 1 else 0.0
    D_real = 2.0 * B - 2.0 * RJ - (NT - 1.0) * eta_ph
    # Exact inverse-Wishart expectation for 2 real dims projected into D_real real Gaussian dims:
    # Let Z_proj be D_real x 2 standard real normal (each entry var 1/2 => col norm^2 ~ (1/2) chi^2_{D_real}, E = D_real/2).
    # For 2x2 real Wishart S = G^T G with G ~ N(0, (1/2) I_{D_real x 2}): E[tr(S^{-1})] = 4 / (D_real - 3) for D_real > 3!
    eff_complex_dof = max((D_real - 3.0) / 2.0, 0.05) if NT > 1 else float(B - RJ)
    mse_add = sigma2 / eff_complex_dof
    alpha_hp = np.exp(-sigma_phi2_hp)
    sinr = alpha_hp / ((1.0 - alpha_hp) / NT + mse_add)
    return 10.0 * np.log10(sinr)


def main():
    t0 = time.time()
    rng = np.random.default_rng(2026120588)
    _, vb_vco, vb_ref, _ = build_rasekh_exact_psd(N_fft=16384, scale_mask=1.0)
    B = 32; snr_db = 20.0; sigma2 = (10.0 ** (-snr_db / 10.0)) * B
    P_int = 10.0 ** (28.0 / 10.0)
    NTs = [1, 2, 4, 8, 16, 32]
    # Rasekh Table I: VCO total var = 0.130, 1-step innovation / W=10 HP var ~ 0.130 (since fn=1MHz << Fs=5GHz!)
    s_phi2 = float(np.sum(vb_vco))

    for RJ in [4, 8, 12, 16]:
        rho_j = P_int / RJ
        mc_nl = {nt: [] for nt in NTs}
        mc_lin = {nt: [] for nt in NTs}
        for _ in range(24):
            h0 = (rng.standard_normal(B) + 1j * rng.standard_normal(B)) / np.sqrt(2.0)
            H_i = (rng.standard_normal((B, RJ)) + 1j * rng.standard_normal((B, RJ))) / np.sqrt(2.0)
            N_pil, N_dat = 64, 192
            s_all, _ = qpsk_syms(rng, N_pil + N_dat)
            S_i = np.sqrt(rho_j / 2.0) * (rng.standard_normal((RJ, N_pil + N_dat)) + 1j * rng.standard_normal((RJ, N_pil + N_dat)))
            Z = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((B, N_pil + N_dat)) + 1j * rng.standard_normal((B, N_pil + N_dat)))
            X_c = np.outer(h0, s_all) + H_i @ S_i
            phi_all = sample_pll_trajectories(rng, 32, N_pil + N_dat, vb_vco, vb_ref)
            s_p, s_d = s_all[:N_pil], s_all[N_pil:]
            G_true = np.column_stack([h0, H_i])
            for nt in NTs:
                n0 = B // nt
                Dp = np.exp(1j * np.repeat(phi_all[:nt, :], n0, axis=0))
                Y = Dp * X_c + Z
                # Oracle NL GN (increase n_iter=15 so convergence is never limited by iterations!)
                _, Xp, _ = gn_tile_phase_and_amp(Y[:, :N_pil], G_true, nt, sigma2_noise=sigma2, sigma_phi2_prior=s_phi2, n_iter=15)
                _, Xd, _ = gn_tile_phase_and_amp(Y[:, N_pil:], G_true, nt, sigma2_noise=sigma2, sigma_phi2_prior=s_phi2, n_iter=15)
                yc = causal_dd_track(Xp[0], s_p, Xd[0], W_tr=10)
                ge = np.mean(yc * s_d.conj())
                mc_nl[nt].append((np.abs(ge) ** 2) / max(np.mean(np.abs(yc - ge * s_d) ** 2), 1e-12))
                # Oracle Linear Eq.(9)
                bar_p = np.mean(np.repeat(phi_all[:nt, :N_pil], n0, axis=0), axis=1)
                h0e = h0 * np.exp(1j * bar_p); Hie = H_i * np.exp(1j * bar_p[:, None])
                Hc = rho_j * (Hie @ Hie.conj().T)
                same = ((np.arange(B) // n0)[:, None] == (np.arange(B) // n0)[None, :])
                R9 = np.where(same, Hc, np.exp(-s_phi2) * Hc) + sigma2 * np.eye(B)
                w9 = np.linalg.solve(R9, h0e)
                ycl = causal_dd_track(w9.conj() @ Y[:, :N_pil], s_p, w9.conj() @ Y[:, N_pil:], W_tr=10)
                gel = np.mean(ycl * s_d.conj())
                mc_lin[nt].append((np.abs(gel) ** 2) / max(np.mean(np.abs(ycl - gel * s_d) ** 2), 1e-12))

        print(f"\n=== B=32, R_J={RJ:2d} (Lin cliff B/R_J={B/RJ:.1f}, Real-DOF at NT=32: 2B-2RJ-31={2*B-2*RJ-31:2d}) ===")
        print("  ClosedNL: " + " | ".join(f"NT={nt:2d}:{closed_form_nl_sinr_db(B, nt, RJ, P_int, sigma2, s_phi2, s_phi2):6.2f}" for nt in NTs))
        print("  ExactFIM: " + " | ".join(f"NT={nt:2d}:{exact_hybrid_fim_sinr_mc(rng, B, nt, RJ, P_int, sigma2, s_phi2, s_phi2):6.2f}" for nt in NTs))
        print("  OracNLGN: " + " | ".join(f"NT={nt:2d}:{10*np.log10(np.mean(mc_nl[nt])):6.2f}" for nt in NTs))
        print("  OracLin9: " + " | ".join(f"NT={nt:2d}:{10*np.log10(np.mean(mc_lin[nt])):6.2f}" for nt in NTs))

    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
