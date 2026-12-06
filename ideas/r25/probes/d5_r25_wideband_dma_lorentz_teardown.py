#!/usr/bin/env python3
"""
Round 25 Runner-g Wave-2 Teardown Probe d5:
Wideband High-Q Discrete-Varactor Dynamic Metasurface Antenna (DMA) MU-MIMO-OFDM Uplink
under Frequency-Selective Lorentzian Resonance & Waveguide Dispersion.

Anchor papers:
  1. I. Gavras & G. C. Alexandropoulos, "Wideband Sensing with Dynamic Metasurface Antennas
     under Realistic Phase Response Modeling," arXiv:2604.11580v1, Apr. 13, 2026 (Table I:
     fc = 20 GHz, B = 500-600 MHz, Qc = 100 -> 200 MHz Lorentzian linewidth, N=32, NRF=4).
  2. A. Sakhaei Gharagezlou et al., "Deep-Unfolded Wideband ISAC Beamforming for DMA Under
     Frequency-Selective Lorentzian Model," arXiv:2607.03389v1, Jul. 3, 2026.

Teardown-First Rule (round-25.md):
  Under the EXACT SAME N=32, NRF=4, b_DMA=2 bit discrete-varactor Lorentzian DMA hardware
  (K=4 concurrent 16-QAM R=1/2 LDPC uplink users, B=600 MHz, N_sc=256 subcarriers, Qc=100,
  J_p=4 compressed DMA sounding symbols):
    1. Genie_WidebandDMA: Gifted true 32 x 4 x 256 wideband multipath channel; selects optimal
       2-bit discrete DMA state via multi-start Wideband-MI Coordinate Descent (CCD) across all
       subcarriers, and decodes K=4 users with true composite CSI + 4-round R3 MMSE-PIC.
    2. Steel_LorentzOMP_CCD_R3:
       - Balanced broadband-staggered 2-bit DMA sounding states across J_p=4 pilot symbols;
       - Exact Frequency-Selective Lorentzian-Manifold 2D Delay-Angle MMV-OMP channel estimation;
       - Multi-start Wideband-MI CCD over 2-bit varactor states + 1 composite pilot refinement;
       - 4-round R3 Semi-Blind Composite LMMSE Re-estimation + Wideband MMSE-PIC + LDPC.
       (Also logs NarrowbandFlat_CCD diagnostic readout.)
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import math
import multiprocessing as mp
import sys
import json
import time
import argparse
from pathlib import Path
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc

_PAM4 = np.array([3.0, 1.0, -3.0, -1.0], dtype=np.float64) / math.sqrt(10.0)


def qam16_map(bits):
    b = np.asarray(bits, dtype=np.int64).reshape(-1, 4)
    return _PAM4[(b[:, 0] << 1) | b[:, 1]] + 1j * _PAM4[(b[:, 2] << 1) | b[:, 3]]


def qam16_demap_llr(mu, var_c, clip=22.0):
    mu = np.asarray(mu, dtype=np.complex128)
    v2 = np.maximum(np.broadcast_to(np.asarray(var_c, dtype=np.float64), mu.shape), 1e-8) * 0.5
    out = np.empty((mu.size, 4), dtype=np.float64)
    for ci, xr in enumerate((mu.real.ravel(), mu.imag.ravel())):
        d2 = -((xr[:, None] - _PAM4[None, :]) ** 2) / (2.0 * v2.ravel()[:, None])
        m0 = np.maximum(d2[:, 0], d2[:, 1]); l0 = m0 + np.log(np.exp(d2[:, 0] - m0) + np.exp(d2[:, 1] - m0))
        m1 = np.maximum(d2[:, 2], d2[:, 3]); l1 = m1 + np.log(np.exp(d2[:, 2] - m1) + np.exp(d2[:, 3] - m1))
        out[:, 2 * ci] = np.clip(l0 - l1, -clip, clip)
        n0 = np.maximum(d2[:, 0], d2[:, 2]); k0 = n0 + np.log(np.exp(d2[:, 0] - n0) + np.exp(d2[:, 2] - n0))
        n1 = np.maximum(d2[:, 1], d2[:, 3]); k1 = n1 + np.log(np.exp(d2[:, 1] - n1) + np.exp(d2[:, 3] - n1))
        out[:, 2 * ci + 1] = np.clip(k0 - k1, -clip, clip)
    return out.ravel()


def qam16_soft_moments(llr):
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 4), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _m(a0, a1, b0, b1):
        pr = np.stack([a0 * b0, a0 * b1, a1 * b0, a1 * b1], axis=1)
        mn = pr @ _PAM4
        return mn, np.maximum(pr @ (_PAM4 ** 2) - mn ** 2, 1e-12)

    mi, vi = _m(p0[:, 0], p1[:, 0], p0[:, 1], p1[:, 1])
    mq, vq = _m(p0[:, 2], p1[:, 2], p0[:, 3], p1[:, 3])
    return mi + 1j * mq, vi + vq


class WidebandDMAModel:
    """Exact Gavras & Alexandropoulos (Apr 2026) Eq. (3)-(5) Wideband Lorentzian DMA."""
    def __init__(self, fc=20e9, B=600e6, N_sc=256, N_RF=4, N_E=8, Qc=100.0, b_dma=2, leak_frac=0.8):
        self.c = 3e8
        self.fc = fc
        self.B = B
        self.N_sc = N_sc
        self.N_RF = N_RF
        self.N_E = N_E
        self.N = N_RF * N_E
        self.Qc = Qc
        self.Gamma = 2.0 * np.pi * fc / Qc
        self.dx = 0.5 * (self.c / fc)
        self.fk = fc + (np.arange(N_sc) - 0.5 * (N_sc - 1)) * (B / N_sc)  # (N_sc,)
        self.n_states = 2 ** b_dma
        # Discrete resonant frequencies spanning [fc - 0.42*B, fc + 0.42*B]
        self.fr_table = np.linspace(fc - 0.42 * B, fc + 0.42 * B, self.n_states)

        # Microstrip propagation along each strip of N_E elements
        eps_eff = 2.2
        alpha_g = -np.log(1.0 - leak_frac) / (2.0 * N_E * self.dx)
        l_elem = np.arange(N_E) * self.dx  # distance along microstrip
        beta_g = 2.0 * np.pi * self.fk[:, None] * np.sqrt(eps_eff) / self.c  # (N_sc, 1)
        # Waveguide factor wg[k, e] for subcarrier k, element e in strip
        self.wg = np.exp(-(alpha_g + 1j * beta_g) * l_elem[None, :]) / np.sqrt(N_E)  # (N_sc, N_E)

        # Precompute element Lorentzian response table lorentz[s, k] for state s in 0..n_states-1
        # Eq. (3)-(4): alpha_bar_M(f, fr) = (j * Gamma * f) / (2*pi*(fr^2 - f^2) + j * Gamma * f)
        fk_row = self.fk[None, :]
        fr_col = self.fr_table[:, None]
        num = 1j * self.Gamma * fk_row
        den = 2.0 * np.pi * (fr_col ** 2 - fk_row ** 2) + 1j * self.Gamma * fk_row
        self.lorentz = num / den  # (n_states, N_sc), peak magnitude 1 at f = fr

    def build_W(self, state_idx):
        """
        state_idx: integer array of length N = N_RF * N_E in {0..n_states-1}.
        Returns W_freq of shape (N_sc, N, N_RF) where W_freq[k] is block-diagonal combiner.
        """
        st = state_idx.reshape(self.N_RF, self.N_E)  # (N_RF, N_E)
        W = np.zeros((self.N_sc, self.N, self.N_RF), dtype=np.complex128)
        for m in range(self.N_RF):
            resp = self.lorentz[st[m], :].T * self.wg  # (N_sc, N_E)
            W[:, m * self.N_E : (m + 1) * self.N_E, m] = resp
        return W

    def steering_wideband(self, sin_phi):
        """Beam-squint-exact ULA steering vector a(phi, fk) of shape (N_sc, N)."""
        x_pos = np.arange(self.N) * self.dx
        phase = 2.0 * np.pi * (self.fk[:, None] / self.c) * (x_pos[None, :] * sin_phi)
        return np.exp(1j * phase) / np.sqrt(self.N)


def gen_wideband_user_channel(rng, dma: WidebandDMAModel, L_paths=4, tau_max=40e-9, snr_lin=10.0):
    """Generate L_paths wideband beam-squint-exact channel H_u of shape (N_sc, N)."""
    taus = rng.uniform(0.0, tau_max, size=L_paths)
    sin_phis = rng.uniform(-0.85, 0.85, size=L_paths)
    gains = (rng.standard_normal(L_paths) + 1j * rng.standard_normal(L_paths)) * np.sqrt(
        snr_lin * dma.N / (2.0 * L_paths)
    )
    H_u = np.zeros((dma.N_sc, dma.N), dtype=np.complex128)
    df = dma.fk - dma.fc  # baseband frequency offset
    for ell in range(L_paths):
        a_fk = dma.steering_wideband(sin_phis[ell])  # (N_sc, N)
        delay_ph = np.exp(-1j * 2.0 * np.pi * df * taus[ell])[:, None]
        H_u += gains[ell] * delay_ph * a_fk
    return H_u


def wideband_mi_objective(H_all, W_freq, sigma_ant2, sigma_lna2, tone_stride=4):
    """
    Compute wideband post-whitened sum mutual information across subsampled tones (stride=4 -> 64 tones).
    H_all: (N_sc, N, K), W_freq: (N_sc, N, N_RF).
    Post-combining y[k] = W^H[k] H[k] s[k] + W^H[k] n_ant + n_lna.
    Noise covariance per strip m: sigma_ant2 * ||w_m[k]||^2 + sigma_lna2.
    """
    idx = slice(0, H_all.shape[0], tone_stride)
    Wk = W_freq[idx]           # (M_s, N, N_RF)
    Hk = H_all[idx]            # (M_s, N, K)
    Heff = np.einsum("mni,mnk->mik", np.conj(Wk), Hk)  # (M_s, N_RF, K)
    w_norm2 = np.sum(np.abs(Wk) ** 2, axis=1)          # (M_s, N_RF)
    noise_diag = sigma_ant2 * w_norm2 + sigma_lna2     # (M_s, N_RF)
    inv_sqrt = 1.0 / np.sqrt(np.maximum(noise_diag, 1e-9))
    Hw = Heff * inv_sqrt[:, :, None]                   # whitened (M_s, N_RF, K)
    gram = np.eye(Hw.shape[1])[None, :, :] + np.einsum("mik,mjk->mij", Hw, np.conj(Hw))
    _, logdet = np.linalg.slogdet(gram)
    return float(np.mean(np.real(logdet)))


def optimize_dma_ccd(H_all, dma: WidebandDMAModel, sigma_ant2, sigma_lna2, rng, n_starts=2, n_sweeps=2, narrowband_only=False):
    """Multi-start Discrete Coordinate Descent over b_DMA-bit varactor states {0..n_states-1}^N."""
    if narrowband_only:
        mid = dma.N_sc // 2
        H_eval = H_all[mid : mid + 1]
        stride = 1
    else:
        H_eval = H_all
        stride = 4

    idx_tones = slice(0, dma.N_sc, stride) if not narrowband_only else slice(dma.N_sc // 2, dma.N_sc // 2 + 1)
    Hk = H_eval if narrowband_only else H_all[idx_tones]  # (M_s, N, K)
    wg_k = dma.wg[idx_tones]                              # (M_s, N_E)
    lor_k = dma.lorentz[:, idx_tones]                     # (n_states, M_s)
    M_s = Hk.shape[0]

    best_global_val = -1e18
    best_global_state = np.zeros(dma.N, dtype=np.int64)

    for st_i in range(n_starts):
        if st_i == 0:
            # Staggered broadband initialization across each strip
            state = np.tile(np.arange(dma.N_E) % dma.n_states, dma.N_RF)
        else:
            state = rng.integers(0, dma.n_states, size=dma.N)

        # Maintain strip-wise combined channel Heff[m_s, r, k] and strip norm2[m_s, r]
        Heff = np.zeros((M_s, dma.N_RF, Hk.shape[2]), dtype=np.complex128)
        wnorm2 = np.zeros((M_s, dma.N_RF), dtype=np.float64)
        for r in range(dma.N_RF):
            st_r = state[r * dma.N_E : (r + 1) * dma.N_E]
            w_r = lor_k[st_r, :].T * wg_k  # (M_s, N_E)
            H_r = Hk[:, r * dma.N_E : (r + 1) * dma.N_E, :]
            Heff[:, r, :] = np.einsum("me,mek->mk", np.conj(w_r), H_r)
            wnorm2[:, r] = np.sum(np.abs(w_r) ** 2, axis=1)

        for _ in range(n_sweeps):
            for r in range(dma.N_RF):
                H_r = Hk[:, r * dma.N_E : (r + 1) * dma.N_E, :]
                for e in range(dma.N_E):
                    idx_el = r * dma.N_E + e
                    cur_s = state[idx_el]
                    w_old = lor_k[cur_s, :] * wg_k[:, e]  # (M_s,)
                    base_h = Heff[:, r, :] - np.conj(w_old)[:, None] * H_r[:, e, :]
                    base_n = np.maximum(wnorm2[:, r] - np.abs(w_old) ** 2, 0.0)

                    best_s = cur_s
                    best_v = -1e18
                    best_hr = None
                    best_nr = None
                    for cand_s in range(dma.n_states):
                        w_new = lor_k[cand_s, :] * wg_k[:, e]
                        cand_hr = base_h + np.conj(w_new)[:, None] * H_r[:, e, :]
                        cand_nr = base_n + np.abs(w_new) ** 2
                        Heff[:, r, :] = cand_hr
                        wnorm2[:, r] = cand_nr
                        inv_sq = 1.0 / np.sqrt(sigma_ant2 * wnorm2 + sigma_lna2)
                        Hw = Heff * inv_sq[:, :, None]
                        gram = np.eye(dma.N_RF)[None, :, :] + np.einsum("mik,mjk->mij", Hw, np.conj(Hw))
                        _, ld = np.linalg.slogdet(gram)
                        val = float(np.mean(np.real(ld)))
                        if val > best_v:
                            best_v = val
                            best_s = cand_s
                            best_hr = cand_hr
                            best_nr = cand_nr
                    state[idx_el] = best_s
                    Heff[:, r, :] = best_hr
                    wnorm2[:, r] = best_nr

        if narrowband_only:
            full_val = wideband_mi_objective(H_all, dma.build_W(state), sigma_ant2, sigma_lna2, tone_stride=4)
        else:
            full_val = best_v
        if full_val > best_global_val:
            best_global_val = full_val
            best_global_state = state.copy()

    return best_global_state


def estimate_wideband_dma_omp(Y_sound, pilot_states, dma: WidebandDMAModel, tau_max=40e-9, G_phi=96, G_tau=64, L_est=6):
    """
    Exact Frequency-Selective Lorentzian-Manifold 2D Delay-Angle NOMP (fine 96x64 grid + continuous
    2D coordinate-wise Gauss-Newton off-grid refinement!) for a single user's sounding observations.
    """
    J_p = len(pilot_states)
    tone_idx = np.arange(0, dma.N_sc, 4)
    M_t = len(tone_idx)
    fk_sub = dma.fk[tone_idx]
    df_sub = fk_sub - dma.fc
    x_pos = np.arange(dma.N) * dma.dx

    W_sub = np.stack([dma.build_W(st)[tone_idx] for st in pilot_states], axis=0)  # (J_p, M_t, N, N_RF)
    y_vec = np.transpose(Y_sound[:, tone_idx, :], (0, 2, 1)).reshape(-1)          # (J_p * N_RF * M_t,)

    phi_grid = np.linspace(-0.92, 0.92, G_phi)
    tau_grid = np.linspace(0.0, tau_max * 1.15, G_tau)

    G_sp = np.zeros((G_phi, J_p, dma.N_RF, M_t), dtype=np.complex128)
    for gp, sphi in enumerate(phi_grid):
        a_sub = dma.steering_wideband(sphi)[tone_idx]
        G_sp[gp] = np.einsum("jmnr,mn->jrm", np.conj(W_sub), a_sub)
    G_flat = G_sp.reshape(G_phi, J_p * dma.N_RF, M_t)
    atom_norm2 = np.sum(np.abs(G_flat) ** 2, axis=(1, 2))[:, None]
    Delay_mat = np.exp(-1j * 2.0 * np.pi * df_sub[:, None] * tau_grid[None, :])

    def make_atom_and_derivs(sphi, tau):
        ph_sp = 2.0 * np.pi * (fk_sub[:, None] / dma.c) * (x_pos[None, :] * sphi)
        a_m = np.exp(1j * ph_sp) / np.sqrt(dma.N)  # (M_t, N)
        da_m = 1j * (2.0 * np.pi * (fk_sub[:, None] / dma.c) * x_pos[None, :]) * a_m
        g_jr_m = np.einsum("jmnr,mn->jrm", np.conj(W_sub), a_m).reshape(J_p * dma.N_RF, M_t)
        dg_jr_m = np.einsum("jmnr,mn->jrm", np.conj(W_sub), da_m).reshape(J_p * dma.N_RF, M_t)
        d_vec = np.exp(-1j * 2.0 * np.pi * df_sub * tau)
        dd_vec = -1j * 2.0 * np.pi * df_sub * d_vec
        atom = (g_jr_m * d_vec[None, :]).reshape(-1)
        d_phi = (dg_jr_m * d_vec[None, :]).reshape(-1)
        d_tau = (g_jr_m * dd_vec[None, :]).reshape(-1)
        return atom, d_phi, d_tau

    r_res = y_vec.copy()
    atoms_full = []
    chosen_params = []

    for _ in range(L_est):
        R_reshaped = r_res.reshape(J_p * dma.N_RF, M_t)
        inner_m = np.einsum("gjm,jm->gm", np.conj(G_flat), R_reshaped)
        score = (np.abs(inner_m @ np.conj(Delay_mat)) ** 2) / np.maximum(atom_norm2, 1e-12)
        best_flat = int(np.argmax(score))
        gp_b, gt_b = divmod(best_flat, G_tau)
        sphi_cur, tau_cur = float(phi_grid[gp_b]), float(tau_grid[gt_b])

        # 4-step 2D Gauss-Newton continuous off-grid refinement on (sphi, tau)!
        for _ in range(4):
            at, dp, dt = make_atom_and_derivs(sphi_cur, tau_cur)
            n2 = float(np.real(np.vdot(at, at))) + 1e-12
            c_val = np.vdot(at, r_res) / n2
            # Residual wrt current single atom r_res - c_val * at:
            res1 = r_res - c_val * at
            J2 = np.column_stack([c_val * dp, c_val * dt])
            Jr = np.vstack([J2.real, J2.imag])
            rr = np.concatenate([res1.real, res1.imag])
            delta, _, _, _ = np.linalg.lstsq(Jr.T @ Jr + 1e-9 * np.eye(2), Jr.T @ rr, rcond=None)
            sphi_cur = float(np.clip(sphi_cur + np.clip(delta[0], -0.04, 0.04), -0.95, 0.95))
            tau_cur = float(np.clip(tau_cur + np.clip(delta[1], -3e-9, 3e-9), 0.0, tau_max * 1.2))

        at_fin, _, _ = make_atom_and_derivs(sphi_cur, tau_cur)
        chosen_params.append((sphi_cur, tau_cur))
        atoms_full.append(at_fin)
        A_mat = np.column_stack(atoms_full)
        coef, _, _, _ = np.linalg.lstsq(A_mat, y_vec, rcond=None)
        r_res = y_vec - A_mat @ coef

    A_mat = np.column_stack(atoms_full)
    coef, _, _, _ = np.linalg.lstsq(A_mat, y_vec, rcond=None)
    H_hat = np.zeros((dma.N_sc, dma.N), dtype=np.complex128)
    df_all = dma.fk - dma.fc
    for idx_l, (sphi_b, tau_b) in enumerate(chosen_params):
        a_all = dma.steering_wideband(sphi_b)
        d_all = np.exp(-1j * 2.0 * np.pi * df_all * tau_b)[:, None]
        H_hat += coef[idx_l] * d_all * a_all
    return H_hat


def wideband_mumimo_r3_decode(Y_data, Y_comp_pil, X_comp_pil, Heff_init, W_lock, sigma_ant2, sigma_lna2, code, n_rounds=4, true_csi=False):
    """
    Decode K=4 concurrent wideband 16-QAM R=1/2 LDPC users across N_sc=256 subcarriers (1 codeword/UE/symbol).
    """
    N_sc, N_RF, K = Heff_init.shape
    w_norm2 = np.sum(np.abs(W_lock) ** 2, axis=1)
    noise_var = sigma_ant2 * w_norm2 + sigma_lna2
    inv_sqrt = 1.0 / np.sqrt(np.maximum(noise_var, 1e-9))

    Yw = Y_data * inv_sqrt
    if true_csi:
        Hw = Heff_init * inv_sqrt[:, :, None]
        mse_h = 0.0
    else:
        Ypw = Y_comp_pil * inv_sqrt[:, :, None]
        Hw_prior = Heff_init * inv_sqrt[:, :, None]
        Diff = Ypw - Hw_prior
        diff_dft = np.fft.ifft(Diff, axis=0)
        win = np.zeros(N_sc)
        win[:38] = 1.0
        win[-18:] = 1.0
        sig_p = max(float(np.mean(np.abs(diff_dft[win > 0]) ** 2)) - 1.0 / N_sc, 0.0)
        shrink = sig_p / (sig_p + 1.0 / N_sc)
        Diff_smooth = np.fft.fft(diff_dft * (win[:, None, None] * shrink), axis=0)
        Hw = Hw_prior + Diff_smooth
        mse_h = float(56.0 / N_sc) * 0.25

    S_mean = np.zeros((N_sc, K), dtype=np.complex128)
    S_var = np.ones((N_sc, K), dtype=np.float64)
    decoded_cbs = [np.zeros(code["n"], dtype=np.int64) for _ in range(K)]
    decoded_ok = [False] * K

    for rd in range(n_rounds):
        if (not true_csi) and rd >= 1:
            Res_pil = Yw - np.einsum("mrk,mk->mr", Hw, S_mean)
            delta_H = 0.35 * (Res_pil[:, :, None] * np.conj(S_mean)[:, None, :]) / (1.0 + np.sum(np.abs(S_mean) ** 2, axis=1))[:, None, None]
            dh_dft = np.fft.ifft(delta_H, axis=0)
            dh_dft[38:-18] = 0.0
            Hw = Hw + np.fft.fft(dh_dft, axis=0)

        for u in range(K):
            if decoded_ok[u]:
                continue
            interf = np.einsum("mrk,mk->mr", Hw, S_mean) - Hw[:, :, u] * S_mean[:, u][:, None]
            y_u = Yw - interf
            C_k = (1.0 + mse_h) * np.eye(N_RF)[None, :, :]
            for j in range(K):
                if j != u:
                    hj = Hw[:, :, j]
                    C_k = C_k + S_var[:, j][:, None, None] * (hj[:, :, None] * np.conj(hj[:, None, :]))
            hu = Hw[:, :, u]
            w_mmse = np.linalg.solve(C_k, hu[:, :, None])[:, :, 0]
            gain = np.real(np.sum(np.conj(w_mmse) * hu, axis=1))
            gain_safe = np.maximum(gain, 1e-6)
            z_ext = np.sum(np.conj(w_mmse) * y_u, axis=1) / gain_safe
            v_ext = 1.0 / gain_safe

            llrs_ch = qam16_demap_llr(z_ext, v_ext)
            dec = e1_ldpc.decode_soft_messages(code, llrs_ch, maxiter=35)
            decoded_cbs[u] = dec["decoded"]
            if dec["decode_ok"]:
                decoded_ok[u] = True
                S_mean[:, u] = qam16_map(dec["decoded"])
                S_var[:, u] = 1e-6
            else:
                llr_e = np.clip(dec["raw_app"] - llrs_ch, -18.0, 18.0)
                m_u, v_u = qam16_soft_moments(0.75 * llr_e)
                S_mean[:, u] = m_u
                S_var[:, u] = np.maximum(v_u, 1e-4)

        if all(decoded_ok):
            break

    return decoded_cbs


_G_D5 = {}


def _init_d5(ctx):
    global _G_D5
    _G_D5 = ctx


def eval_single_frame(args_tuple):
    seed, snr_db = args_tuple
    rng = np.random.default_rng(seed)
    dma = _G_D5["dma"]
    code = _G_D5["code"]
    K = 4
    J_p = 4
    snr_lin = 10.0 ** (snr_db / 10.0)
    sigma_ant2 = 0.5
    sigma_lna2 = 0.5

    H_true = np.stack([gen_wideband_user_channel(rng, dma, L_paths=4, tau_max=40e-9, snr_lin=snr_lin) for _ in range(K)], axis=-1)

    cbs_true = [e1_ldpc.encode(code, rng.integers(0, 2, size=code["k"], dtype=np.uint8)) for _ in range(K)]
    S_true = np.column_stack([qam16_map(cb) for cb in cbs_true])

    n_ant_data = (rng.standard_normal((dma.N_sc, dma.N)) + 1j * rng.standard_normal((dma.N_sc, dma.N))) * np.sqrt(sigma_ant2 / 2.0)
    n_lna_data = (rng.standard_normal((dma.N_sc, dma.N_RF)) + 1j * rng.standard_normal((dma.N_sc, dma.N_RF))) * np.sqrt(sigma_lna2 / 2.0)
    R_ant_data = np.einsum("mnk,mk->mn", H_true, S_true) + n_ant_data

    # 1. GENIE_WidebandDMA
    st_genie = optimize_dma_ccd(H_true, dma, sigma_ant2, sigma_lna2, rng, n_starts=2, n_sweeps=2, narrowband_only=False)
    W_genie = dma.build_W(st_genie)
    Heff_genie = np.einsum("mnr,mnk->mrk", np.conj(W_genie), H_true)
    Y_data_genie = np.einsum("mnr,mn->mr", np.conj(W_genie), R_ant_data) + n_lna_data
    dec_g = wideband_mumimo_r3_decode(Y_data_genie, None, None, Heff_genie, W_genie, sigma_ant2, sigma_lna2, code, n_rounds=4, true_csi=True)
    fer_genie = float(np.mean([not np.array_equal(dec_g[u], cbs_true[u]) for u in range(K)]))

    # 2. STEELMAN: Broadband-Staggered Sounding + Exact Lorentzian 2D-OMP + Wideband CCD + R3
    base_perm = rng.integers(0, dma.n_states, size=dma.N)
    pilot_states = [(base_perm + j) % dma.n_states for j in range(J_p)]
    Y_sound_per_u = [np.zeros((J_p, dma.N_sc, dma.N_RF), dtype=np.complex128) for _ in range(K)]
    for j in range(J_p):
        Wj = dma.build_W(pilot_states[j])
        for u in range(K):
            n_a = (rng.standard_normal((dma.N_sc, dma.N)) + 1j * rng.standard_normal((dma.N_sc, dma.N))) * np.sqrt(sigma_ant2 / 2.0)
            n_l = (rng.standard_normal((dma.N_sc, dma.N_RF)) + 1j * rng.standard_normal((dma.N_sc, dma.N_RF))) * np.sqrt(sigma_lna2 / 2.0)
            r_u = H_true[:, :, u] + n_a
            Y_sound_per_u[u][j] = np.einsum("mnr,mn->mr", np.conj(Wj), r_u) + n_l

    H_hat_omp = np.stack([estimate_wideband_dma_omp(Y_sound_per_u[u], pilot_states, dma, tau_max=40e-9) for u in range(K)], axis=-1)

    st_steel = optimize_dma_ccd(H_hat_omp, dma, sigma_ant2, sigma_lna2, rng, n_starts=2, n_sweeps=2, narrowband_only=False)
    W_steel = dma.build_W(st_steel)
    Heff_steel_prior = np.einsum("mnr,mnk->mrk", np.conj(W_steel), H_hat_omp)
    Heff_steel_true = np.einsum("mnr,mnk->mrk", np.conj(W_steel), H_true)
    Y_comp_pil = np.zeros((dma.N_sc, dma.N_RF, K), dtype=np.complex128)
    for u in range(K):
        n_a = (rng.standard_normal((dma.N_sc, dma.N)) + 1j * rng.standard_normal((dma.N_sc, dma.N))) * np.sqrt(sigma_ant2 / 2.0)
        n_l = (rng.standard_normal((dma.N_sc, dma.N_RF)) + 1j * rng.standard_normal((dma.N_sc, dma.N_RF))) * np.sqrt(sigma_lna2 / 2.0)
        Y_comp_pil[:, :, u] = Heff_steel_true[:, :, u] + np.einsum("mnr,mn->mr", np.conj(W_steel), n_a) + n_l

    Y_data_steel = np.einsum("mnr,mn->mr", np.conj(W_steel), R_ant_data) + n_lna_data
    dec_s = wideband_mumimo_r3_decode(Y_data_steel, Y_comp_pil, None, Heff_steel_prior, W_steel, sigma_ant2, sigma_lna2, code, n_rounds=4, true_csi=False)
    fer_steel = float(np.mean([not np.array_equal(dec_s[u], cbs_true[u]) for u in range(K)]))

    st_nb = optimize_dma_ccd(H_hat_omp, dma, sigma_ant2, sigma_lna2, rng, n_starts=2, n_sweeps=2, narrowband_only=True)
    W_nb = dma.build_W(st_nb)
    Heff_nb_prior = np.einsum("mnr,mnk->mrk", np.conj(W_nb), H_hat_omp)
    Heff_nb_true = np.einsum("mnr,mnk->mrk", np.conj(W_nb), H_true)
    Y_comp_nb = np.zeros((dma.N_sc, dma.N_RF, K), dtype=np.complex128)
    for u in range(K):
        n_a = (rng.standard_normal((dma.N_sc, dma.N)) + 1j * rng.standard_normal((dma.N_sc, dma.N))) * np.sqrt(sigma_ant2 / 2.0)
        n_l = (rng.standard_normal((dma.N_sc, dma.N_RF)) + 1j * rng.standard_normal((dma.N_sc, dma.N_RF))) * np.sqrt(sigma_lna2 / 2.0)
        Y_comp_nb[:, :, u] = Heff_nb_true[:, :, u] + np.einsum("mnr,mn->mr", np.conj(W_nb), n_a) + n_l
    Y_data_nb = np.einsum("mnr,mn->mr", np.conj(W_nb), R_ant_data) + n_lna_data
    dec_nb = wideband_mumimo_r3_decode(Y_data_nb, Y_comp_nb, None, Heff_nb_prior, W_nb, sigma_ant2, sigma_lna2, code, n_rounds=4, true_csi=False)
    fer_nb = float(np.mean([not np.array_equal(dec_nb[u], cbs_true[u]) for u in range(K)]))

    return {
        "Genie_WidebandDMA": fer_genie,
        "Steel_LorentzOMP_CCD_R3": fer_steel,
        "Diag_NarrowbandDMA": fer_nb,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--out", type=str, default="d5_out.json")
    args = ap.parse_args()

    snr_grid = [4.0, 7.0, 10.0, 13.0, 16.0]
    t0 = time.time()
    cache_dir = Path(args.out).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=256 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)
    dma = WidebandDMAModel(fc=20e9, B=600e6, N_sc=256, N_RF=4, N_E=8, Qc=100.0, b_dma=2, leak_frac=0.8)
    ctx = dict(dma=dma, code=code)

    results = {"_config": vars(args), "_argv": sys.argv, "snr_grid_dB": snr_grid, "curves": {}}
    keys = ["Genie_WidebandDMA", "Steel_LorentzOMP_CCD_R3", "Diag_NarrowbandDMA"]
    for k in keys:
        results["curves"][k] = []

    with mp.get_context("fork").Pool(min(args.workers, 12), initializer=_init_d5, initargs=(ctx,)) as pool:
        for snr_db in snr_grid:
            tasks = [(40000 + int(snr_db * 100) + f, snr_db) for f in range(args.frames)]
            outs = pool.map(eval_single_frame, tasks)
            row = {k: float(np.mean([o[k] for o in outs])) for k in keys}
            for k in keys:
                results["curves"][k].append(row[k])
            print(
                f"SNR={snr_db:4.1f} dB | Genie_WB={row['Genie_WidebandDMA']:.4f} | "
                f"Steel_WB_R3={row['Steel_LorentzOMP_CCD_R3']:.4f} | Diag_NB={row['Diag_NarrowbandDMA']:.4f}",
                flush=True,
            )

    results["elapsed_sec"] = round(time.time() - t0, 2)
    with open(args.out, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Saved {args.out} in {results['elapsed_sec']}s")


if __name__ == "__main__":
    main()
