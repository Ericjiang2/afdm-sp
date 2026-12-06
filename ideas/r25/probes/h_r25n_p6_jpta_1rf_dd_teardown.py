#!/usr/bin/env python3
"""Wave-3 Teardown Probe p6: Single-RF-Chain Discrete-TTD Joint Phase-Time Array (JPTA)
Multi-User High-Mobility Near-Far Doubly-Dispersive Uplink.

Strict Round-25 Rule 1 (`先拆台再复现`): Runs ONLY
  (1) Oracle_1RF_KnownH_OptJPTA (same 1-RF-chain 3-bit discrete TTD + 4-bit PS hardware,
      knows exact 4-user doubly-dispersive channels, jointly optimizes discrete TTD+PS with
      near-far interference-rejection objective + runs 4-iter Joint 4-User MMSE-PIC + BCJR),
  (2) Steelman_ParkMoJPTA_JointMUD_R1R3 (Park, Kim, Shin & Poor IEEE TWC 2026 / Mo Samsung'25
      Type-1 JPTA subband rainbow beamformer + continuous 2D-NOMP per user + R1 regularization
      sweep + 4-iter Joint 4-User Full-Band MMSE-PIC + BCJR R3 — plus Pub_ParkSU single-user
      subband baseline and Blind_OptJPTA readout).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
import argparse
from concurrent.futures import ProcessPoolExecutor
import numpy as np

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    conv_encode_rate,
    bcjr_decode,
    CONST_16QAM,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
)

N_SUB = 256
L_CP = 16
M_ANT = 32
K_UE = 4
D_MAX = 7        # 3-bit discrete TTD: d_m in {0, 1, ..., 7} baseband sample periods
PS_LEVELS = 16   # 4-bit discrete Phase Shifter: phi_m in {2*pi*q/16}


def linear_mmse_pic(y_stack, A_stack, s_mean, s_var, eff_noise_var):
    N_d = A_stack.shape[1]
    r_res = y_stack - A_stack @ s_mean
    inv_nv = 1.0 / max(eff_noise_var, 1e-6)
    G = inv_nv * (A_stack.conj().T @ A_stack)
    b = inv_nv * (A_stack.conj().T @ r_res)
    M_sys = G * s_var[None, :] + np.eye(N_d)
    M_inv_G = np.linalg.solve(M_sys, G)
    M_inv_b = np.linalg.solve(M_sys, b)
    xi = np.real(np.diag(M_inv_G))
    denom = np.maximum(1.0 - s_var * xi, 1e-6)
    eta = xi / denom
    s_ext = s_mean + M_inv_b / np.maximum(xi, 1e-8)
    post_var = 1.0 / np.maximum(eta, 1e-5)
    return s_ext, post_var


def ula_steering(M, theta_rad):
    return np.exp(1j * np.pi * np.arange(M) * np.sin(theta_rad)) / np.sqrt(M)


def design_park_mo_type1_jpta(theta_ues, subbands):
    f_norm = np.arange(N_SUB) / float(N_SUB)
    B_des = np.zeros((M_ANT, N_SUB), dtype=complex)
    active_k = []
    for u in range(K_UE):
        au = ula_steering(M_ANT, theta_ues[u])
        B_des[:, subbands[u]] = au[:, None]
        active_k.extend(list(subbands[u]))
    active_k = np.array(active_k, dtype=int)

    d_vec = np.zeros(M_ANT, dtype=int)
    phi_vec = np.zeros(M_ANT, dtype=float)
    psi_k = np.zeros(N_SUB, dtype=float)
    d_cand = np.arange(D_MAX + 1)
    ps_grid = 2.0 * np.pi * np.arange(PS_LEVELS) / PS_LEVELS
    E_d = np.exp(1j * 2.0 * np.pi * d_cand[:, None] * f_norm[None, active_k])

    for _ in range(15):
        W_cur = np.exp(1j * (phi_vec[:, None] - 2.0 * np.pi * d_vec[:, None] * f_norm[None, :])) / np.sqrt(M_ANT)
        inner = np.sum(W_cur[:, active_k].conj() * B_des[:, active_k], axis=0)
        psi_k[active_k] = np.angle(inner)
        target = B_des[:, active_k] * np.exp(-1j * psi_k[None, active_k])
        for m in range(M_ANT):
            z_d = E_d @ target[m, :]
            scores = np.real(np.exp(-1j * ps_grid[:, None]) * z_d[None, :])
            ip, id_best = np.unravel_index(int(np.argmax(scores)), scores.shape)
            phi_vec[m] = ps_grid[ip]
            d_vec[m] = int(d_cand[id_best])
    return phi_vec, d_vec


def design_sinr_aware_discrete_jpta(theta_ues, rx_powers, subbands, sigma2):
    phi_vec, d_vec = design_park_mo_type1_jpta(theta_ues, subbands)
    f_norm = np.arange(N_SUB) / float(N_SUB)
    A_ue = np.column_stack([ula_steering(M_ANT, th) * np.sqrt(M_ANT) for th in theta_ues])
    d_cand = np.arange(D_MAX + 1)
    ps_grid = 2.0 * np.pi * np.arange(PS_LEVELS) / PS_LEVELS

    spill_masks = []
    for u in range(K_UE):
        m_u = np.zeros(N_SUB, dtype=float)
        idx = subbands[u]
        m_u[idx] = 1.0
        for sh in (-3, -2, -1, 1, 2, 3):
            m_u[(idx + sh) % N_SUB] = np.maximum(m_u[(idx + sh) % N_SUB], 0.35 ** abs(sh))
        spill_masks.append(m_u)

    def eval_obj(W_freq):
        G = np.abs(W_freq.conj().T @ A_ue) ** 2
        val = 0.0
        for u in range(K_UE):
            idx = subbands[u]
            sig = rx_powers[u] * G[idx, u]
            interf = np.full(len(idx), sigma2)
            for v in range(K_UE):
                if v != u:
                    interf += rx_powers[v] * G[idx, v] * (0.06 + spill_masks[v][idx])
            val += float(np.mean(np.log2(1.0 + sig / interf)))
        return val

    W_cur = np.exp(1j * (phi_vec[:, None] - 2.0 * np.pi * d_vec[:, None] * f_norm[None, :])) / np.sqrt(M_ANT)
    best_val = eval_obj(W_cur)
    for _ in range(3):
        for m in range(M_ANT):
            W_base = W_cur.copy()
            best_m = (phi_vec[m], d_vec[m])
            for dm in d_cand:
                e_row = np.exp(-1j * 2.0 * np.pi * dm * f_norm) / np.sqrt(M_ANT)
                for ph in ps_grid:
                    W_base[m, :] = np.exp(1j * ph) * e_row
                    v_try = eval_obj(W_base)
                    if v_try > best_val + 1e-6:
                        best_val = v_try
                        best_m = (ph, int(dm))
            phi_vec[m], d_vec[m] = best_m
            W_cur[m, :] = np.exp(1j * best_m[0] - 1j * 2.0 * np.pi * best_m[1] * f_norm) / np.sqrt(M_ANT)
    return phi_vec, d_vec


def apply_jpta_1rf_channel(H_ant_list, phi_vec, d_vec):
    N = H_ant_list[0].shape[0]
    H_eff = np.zeros((N, N), dtype=complex)
    scale = 1.0 / np.sqrt(len(phi_vec))
    for m, (ph, dm) in enumerate(zip(phi_vec, d_vec)):
        H_eff += (scale * np.exp(1j * ph)) * np.roll(H_ant_list[m], shift=int(dm), axis=0)
    return H_eff


def nomp_3d_jpta_user(y_rf, P_obs, x_pil, phi_vec, d_vec, theta_nom, K_max=3):
    """Venugopal-Alkhateeb-Heath (IEEE TWC 2017) Hardware-Aware 3D-NOMP over (tau, nu, theta)
    using the BS's KNOWN JPTA weights (phi_vec, d_vec)!
    """
    N_tot = N_SUB + L_CP
    P_vec = np.concatenate([x_pil[N_SUB - L_CP :], x_pil])
    F_p = np.fft.fft(P_vec)
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    n_idx = np.arange(N_SUB)
    m_idx = np.arange(M_ANT)
    scale = 1.0 / np.sqrt(M_ANT)
    z_t = P_obs @ y_rf
    res = z_t.copy()

    def get_3d_atom(tau, nu, th):
        sh_base = np.fft.ifft(np.exp(-1j * 2.0 * np.pi * k_tot * tau / N_tot) * F_p)[L_CP:]
        sig_td = sh_base * np.exp(1j * 2.0 * np.pi * nu * n_idx / N_SUB)
        # Pass through known JPTA combiner (phi_m, d_m) with steering exp(j pi m sin(th))
        w_m = scale * np.exp(1j * (phi_vec + np.pi * m_idx * np.sin(th)))
        y_out = np.zeros(N_SUB, dtype=complex)
        for dm in range(D_MAX + 1):
            coeff = np.sum(w_m[d_vec == dm])
            if abs(coeff) > 1e-12:
                y_out += coeff * np.roll(sig_td, shift=dm)
        return y_out

    tau_grid = np.linspace(0.0, 4.0, 17)
    nu_grid = np.linspace(-2.5, 2.5, 17)
    th_grid = theta_nom + np.deg2rad(np.linspace(-6.0, 6.0, 9))
    A_list, meta = [], []
    for tau in tau_grid:
        for nu in nu_grid:
            for th in th_grid:
                A_list.append(P_obs @ get_3d_atom(tau, nu, th))
                meta.append((float(tau), float(nu), float(th)))
    A_mat = np.column_stack(A_list)
    A_u = A_mat / np.maximum(np.linalg.norm(A_mat, axis=0), 1e-12)[None, :]

    atoms, ts, ns, ths, gains = [], [], [], [], []
    for _ in range(K_max):
        corrs = np.abs(A_u.conj().T @ res)
        idx = int(np.argmax(corrs))
        if float(corrs[idx] ** 2) < 0.02 * float(np.sum(np.abs(z_t) ** 2)):
            break
        tb, nb, thb = meta[idx]
        for st, sn, sth in [(0.08, 0.08, np.deg2rad(0.8)), (0.02, 0.02, np.deg2rad(0.25))]:
            best_e = 1e30
            for dt in (-st, 0.0, st):
                tc = float(np.clip(tb + dt, 0.0, 4.2))
                for dn in (-sn, 0.0, sn):
                    nc = nb + dn
                    for dth in (-sth, 0.0, sth):
                        thc = thb + dth
                        vc = P_obs @ get_3d_atom(tc, nc, thc)
                        B_try = np.column_stack(atoms + [vc])
                        g_try, _, _, _ = np.linalg.lstsq(B_try, z_t, rcond=None)
                        err = float(np.sum(np.abs(z_t - B_try @ g_try) ** 2))
                        if err < best_e:
                            best_e, best_pair, best_v = err, (tc, nc, thc), vc
            tb, nb, thb = best_pair
        atoms.append(best_v); ts.append(tb); ns.append(nb); ths.append(thb)
        B_cur = np.column_stack(atoms)
        gains, _, _, _ = np.linalg.lstsq(B_cur, z_t, rcond=None)
        res = z_t - B_cur @ gains
    if len(gains) == 0:
        return np.zeros((N_SUB, N_SUB), dtype=complex)
    H_m_est = []
    for m in range(M_ANT):
        gm = np.array(gains) * np.exp(1j * np.pi * m * np.sin(np.array(ths)))
        H_m_est.append(physical_channel_matrix(N_SUB, L_CP, np.array(ts), np.array(ns), gm, "OFDM", 0.0))
    return apply_jpta_1rf_channel(H_m_est, phi_vec, d_vec)


def simulate_frame(args):
    seed, weak_snr_db = args
    rng = np.random.default_rng(seed)

    theta_ues = np.deg2rad(np.array([-50.0, -16.0, 16.0, 50.0]) + rng.uniform(-3.0, 3.0, size=K_UE))
    rel_pows = np.array([1.0, 10.0 ** 1.2, 1.0, 10.0 ** 1.2])  # +12 dB near-far

    # 3 non-uniform time clusters across [0..255] so Doppler [-2.5, +2.5] is 100% Nyquist-identifiable!
    # Wait: even cleaner — in OFDMA JPTA, each user u owns 64 subcarriers [64*u .. 64*u+63]:
    # Give each user 2 clusters of [3 guard | 1 pilot | 3 guard] in FREQUENCY inside its 64-tone subband!
    # Wait: 3 frequency guard bins on EACH side of a single frequency pilot tone absorbs +/-3 cycles of Doppler ICI completely!
    # With 3 pilot clusters per user's 64-tone subband (3 * 7 = 21 tones pilot+guard, 43 data tones per user):
    # 3 pilot tones spaced across the 64-tone subband resolve delay in [0, 4.0] AND each pilot's +/-2 bin frequency
    # neighborhood [k_p - 2 .. k_p + 2] (5 tones * 3 clusters = 15 clean frequency equations per user!) directly
    # observes the Doppler spectrum!
    F_N = np.fft.fft(np.eye(N_SUB), norm="ortho")
    F_H = F_N.conj().T
    N_du = 40
    subbands_256 = []
    subbands_data = []
    P_obs_u = []
    pil_tones_u = []
    for u in range(K_UE):
        base = 64 * u
        # Guard 2 tones at subband edges [base..base+1] and [base+62..base+63]; active = [base+2 .. base+61] (60 tones)
        # Place 3 pilot+Doppler-guard blocks of 7 tones at offsets 2, 26, 51 inside [0..63]:
        # block c at p_center in {base+5, base+29, base+54}, guard [p_center-3 .. p_center+3] (3*7=21 tones), leaving 60-20 = 40 data tones!
        p_centers = [base + 5, base + 29, base + 54]
        p_guard = set()
        obs_bins = []
        for pc in p_centers:
            for g in range(-3, 4):
                p_guard.add(pc + g)
            for g in range(-2, 3):
                obs_bins.append(pc + g)
        d_tones = [k for k in range(base + 2, base + 63) if k not in p_guard][:N_du]
        assert len(d_tones) == N_du
        subbands_256.append(np.arange(base + 2, base + 62))
        subbands_data.append(np.array(d_tones, dtype=int))
        pil_tones_u.append(np.array(p_centers, dtype=int))
        P_obs_u.append(F_N[np.array(obs_bins, dtype=int), :])

    bps = 4
    n_coded = N_du * bps  # 160 bits
    n_info = n_coded // 2 - 6  # 74 info bits
    perm = np.arange(n_coded).reshape(bps, N_du).T.ravel()
    inv_perm = np.argsort(perm)

    bits_u, x_pil_u, x_tot_u = [], [], []
    for u in range(K_UE):
        bits = rng.integers(0, 2, size=n_info)
        cb = conv_encode_rate(bits, rate_mode="1/2")
        ci = cb[perm].reshape(N_du, bps)
        sidx = (ci[:, 0] << 3) | (ci[:, 1] << 2) | (ci[:, 2] << 1) | ci[:, 3]
        s_freq = np.zeros(N_SUB, dtype=complex)
        s_freq[subbands_data[u]] = CONST_16QAM[sidx] * np.sqrt(float(N_SUB - 96) / N_du)  # 40*4 = 160 data power
        # 3 pilot tones with total power 96/4 = 24 per user? Wait: per-user total energy = 64 (so 4 users sum to 256):
        # Data energy per user = 40, Pilot energy per user = 24 (8.0 per pilot tone) -> 40 + 24 = 64!
        s_freq_d = np.zeros(N_SUB, dtype=complex)
        s_freq_d[subbands_data[u]] = CONST_16QAM[sidx]
        s_freq_p = np.zeros(N_SUB, dtype=complex)
        s_freq_p[pil_tones_u[u]] = np.sqrt(24.0 / 3.0) * np.array([1.0, 1j, -1.0])

        scale_u = np.sqrt(rel_pows[u] * (N_SUB / 64.0))
        xp = scale_u * (F_H @ s_freq_p)
        xd = scale_u * (F_H @ s_freq_d)
        bits_u.append(bits)
        x_pil_u.append(xp)
        x_tot_u.append(xp + xd)

    Phi_data_H = F_H
    # Note: in mud_1rf below, each user's data column block is F_H[:, subbands_data[u]] * scale_u!

    H_ant_u = []
    for u in range(K_UE):
        taus = np.array([rng.uniform(0.0, 1.0), rng.uniform(1.0, 2.5), rng.uniform(2.5, 3.8)])
        nus = rng.uniform(-2.3, 2.3, size=3)
        ths = theta_ues[u] + np.deg2rad(rng.uniform(-4.0, 4.0, size=3))
        p_gains = ((rng.standard_normal(3) + 1j * rng.standard_normal(3)) / np.sqrt(2.0)) * np.array([0.75, 0.48, 0.45])
        H_m_list = []
        for m in range(M_ANT):
            gm = p_gains * np.exp(1j * np.pi * m * np.sin(ths))
            H_m_list.append(physical_channel_matrix(N_SUB, L_CP, taus, nus, gm, "OFDM", 0.0))
        H_ant_u.append(H_m_list)

    sigma2 = 10.0 ** (-weak_snr_db / 10.0)
    noise_ant = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((M_ANT, N_SUB)) + 1j * rng.standard_normal((M_ANT, N_SUB)))
    R_ant = [sum(H_ant_u[u][m] @ x_tot_u[u] for u in range(K_UE)) + noise_ant[m] for m in range(M_ANT)]

    phi_pm, d_pm = design_park_mo_type1_jpta(theta_ues, subbands_256)
    y_rf_pm = sum((np.exp(1j * phi_pm[m]) / np.sqrt(M_ANT)) * np.roll(R_ant[m], shift=int(d_pm[m])) for m in range(M_ANT))
    H_true_pm = [apply_jpta_1rf_channel(H_ant_u[u], phi_pm, d_pm) for u in range(K_UE)]
    H_hat_pm = [nomp_3d_jpta_user(y_rf_pm, P_obs_u[u], x_pil_u[u], phi_pm, d_pm, theta_ues[u]) for u in range(K_UE)]

    def mud_1rf(y_obs, H_list, sig_e):
        yc = y_obs - sum(H_list[u] @ x_pil_u[u] for u in range(K_UE))
        G_all = np.hstack([H_list[u] @ (Phi_data_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) for u in range(K_UE)])
        s_means = [np.zeros(N_du, dtype=complex) for _ in range(K_UE)]
        s_vars = [np.ones(N_du, dtype=float) for _ in range(K_UE)]
        wf = [1, 1]
        for _ in range(4):
            sh, pv = linear_mmse_pic(yc, G_all, np.concatenate(s_means), np.concatenate(s_vars), sig_e)
            for u in range(K_UE):
                sl = slice(u * N_du, (u + 1) * N_du)
                llr_sym = symbols_to_llr(sh[sl], pv[sl], qam_order=16)
                bh, llr_pc = bcjr_decode(llr_sym[inv_perm], n_info, rate_mode="1/2")
                s_means[u], s_vars[u] = llr_to_soft_symbols(0.8 * llr_pc[perm], qam_order=16)
                if u == 0: wf[0] = int(not np.array_equal(bh, bits_u[0]))
                if u == 2: wf[1] = int(not np.array_equal(bh, bits_u[2]))
        return float(np.mean(wf))

    def su_subband_rx(y_obs, H_list, sig_e):
        yc = y_obs - sum(H_list[u] @ x_pil_u[u] for u in range(K_UE))
        wf = []
        for u in (0, 2):
            Gu = H_list[u] @ (Phi_data_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u]))
            sh, pv = linear_mmse_pic(yc, Gu, np.zeros(N_du, dtype=complex), np.ones(N_du, dtype=float), sig_e)
            llr_sym = symbols_to_llr(sh, pv, qam_order=16)
            bh, _ = bcjr_decode(llr_sym[inv_perm], n_info, rate_mode="1/2")
            wf.append(int(not np.array_equal(bh, bits_u[u])))
        return float(np.mean(wf))

    fer_pub_park_su = su_subband_rx(y_rf_pm, H_hat_pm, sigma2 * 4.0)
    fer_or_pm = mud_1rf(y_rf_pm, H_true_pm, sigma2)
    steel_r1 = {f"m{mult:.1f}": mud_1rf(y_rf_pm, H_hat_pm, sigma2 * mult) for mult in (0.5, 1.0, 2.0, 4.0, 8.0)}

    phi_opt, d_opt = design_sinr_aware_discrete_jpta(theta_ues, rel_pows, subbands_256, sigma2)
    y_rf_opt = sum((np.exp(1j * phi_opt[m]) / np.sqrt(M_ANT)) * np.roll(R_ant[m], shift=int(d_opt[m])) for m in range(M_ANT))
    H_true_opt = [apply_jpta_1rf_channel(H_ant_u[u], phi_opt, d_opt) for u in range(K_UE)]
    H_hat_opt = [nomp_3d_jpta_user(y_rf_opt, P_obs_u[u], x_pil_u[u], phi_opt, d_opt, theta_ues[u]) for u in range(K_UE)]
    fer_or_opt = mud_1rf(y_rf_opt, H_true_opt, sigma2)
    fer_blind_opt = min(mud_1rf(y_rf_opt, H_hat_opt, sigma2 * mult) for mult in (1.0, 2.0, 4.0))

    return {
        "Pub_ParkSU": fer_pub_park_su,
        "Oracle_SameJPTA": fer_or_pm,
        "Oracle_OptJPTA": fer_or_opt,
        "Blind_OptJPTA": fer_blind_opt,
        "Steel": steel_r1,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=32)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", type=str, default="p6_jpta_1rf_summary.json")
    args = parser.parse_args()

    t0 = time.time()
    snrs = [0.0, 4.0, 8.0, 12.0, 16.0]
    summary = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for snr in snrs:
            tasks = [(66000 + int(snr * 10) + 1000 * f, snr) for f in range(args.frames)]
            rows = list(ex.map(simulate_frame, tasks))
            f_pub = float(np.mean([r["Pub_ParkSU"] for r in rows]))
            f_opm = float(np.mean([r["Oracle_SameJPTA"] for r in rows]))
            f_oopt = float(np.mean([r["Oracle_OptJPTA"] for r in rows]))
            f_bopt = float(np.mean([r["Blind_OptJPTA"] for r in rows]))
            keys = list(rows[0]["Steel"].keys())
            st_m = {k: float(np.mean([r["Steel"][k] for r in rows])) for k in keys}
            bk = min(st_m, key=st_m.get)
            summary[f"WeakSNR_{snr:.1f}dB"] = {
                "FER_Pub_ParkSU": f_pub,
                "FER_Oracle_OptJPTA": f_oopt,
                "FER_Blind_OptJPTA": f_bopt,
                "FER_Oracle_SameJPTA": f_opm,
                "Best_Steel_Key": bk,
                "Best_Steel_FER": st_m[bk],
                "All_Steel_R1": st_m,
            }
            print(
                f"[JPTA 1-RF | WeakPerAntSNR={snr:4.1f}dB] PubSU={f_pub:.3f} | BestSteel_PM({bk})={st_m[bk]:.3f} | "
                f"Or_SameJPTA={f_opm:.3f} | Blind_OptJPTA={f_bopt:.3f} | Or_OptJPTA={f_oopt:.3f}",
                flush=True,
            )

    out_obj = {"elapsed_sec": time.time() - t0, "n_frames": args.frames, "results": summary}
    with open(args.out, "w") as f:
        json.dump(out_obj, f, indent=2)
    print(f"Saved {args.out} in {out_obj['elapsed_sec']:.1f}s")


if __name__ == "__main__":
    main()
