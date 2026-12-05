#!/usr/bin/env python3
"""Draft d6c L1 decisive probe:
Verifies Blind Consistent Subspace-Box Douglas-Rachford (CSB-DR) with analytical pilot-data energy allocation
against 16-point 2D R1-swept (alpha_agc x eta_p) Published Bussgang-IRC + R3 Turbo AND
16-point 2D R1-swept Published SANDMAN (Marti & Studer Oct 2025) + R3 Turbo, plus R4 ablations,
across AFDM, OFDM, and SC-FDE over a 12 dB high-SNR span (16, 22, 28 dB).
"""
import os
import sys
import time
import numpy as np
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d6b_blind_dr_box_jammer as base


def est_ch_scaled(Yn, wf_mode, e_pil, n_paths=3):
    B = Yn.shape[0]
    scale_p = np.sqrt(e_pil / base.E_PILOT)
    if wf_mode == "afdm":
        Y_xf = np.array([base.afdm_demod(Yn[b]) for b in range(B)])
        Obs = Y_xf[:, base.AF_OBS_MASK]
        sig2_q = max(float(np.mean(np.abs(Y_xf[:, base.AF_SILENT_MASK]) ** 2)), 1e-4)
        Dict = base.PHI_DAFT_AF[base.AF_OBS_MASK, :] * scale_p
        meta, is_af = base.META_AF, True
    elif wf_mode == "ofdm":
        Y_xf = np.array([base.ofdm_demod(Yn[b]) for b in range(B)])
        Obs = Y_xf[:, base.OF_PILOT_IDX]
        d2_obs = Obs[:, 2:] - 2.0 * Obs[:, 1:-1] + Obs[:, :-2]
        sig2_q = max(float(np.mean(np.abs(d2_obs) ** 2) / 6.0), 1e-4)
        Dict = base.PHI_DFT_OF[base.OF_PILOT_IDX, :] * scale_p
        meta, is_af = base.META_OF, False
    else:
        Obs = Yn[:, base.SC_CLEAN_PIL_IDX]
        Dict = base.PHI_TD_SC[base.SC_CLEAN_PIL_IDX, :] * scale_p
        # Use top-12 SVD of Dict so orthogonal complement has >=12 clean noise DoFs!
        ud, sd, _ = np.linalg.svd(Dict, full_matrices=False)
        U12 = ud[:, :12]
        res_orth = Obs - (Obs @ U12.conj()) @ U12.T
        sig2_q = max(float(np.mean(np.sum(np.abs(res_orth) ** 2, axis=1) / 12.0)), 1e-4)
        meta, is_af = base.META_SC, False

    cn2 = np.sum(np.abs(Dict) ** 2, axis=0) + 1e-12
    sel, res = [], Obs.copy()
    Cs = None
    for _ in range(n_paths):
        corr = np.sum(np.abs(res @ Dict.conj()) ** 2, axis=0) / cn2
        for s0 in sel:
            corr[s0] = -1.0
        sel.append(int(np.argmax(corr)))
        Ds = Dict[:, sel]
        Cs = (Obs @ Ds.conj()) @ np.linalg.inv(Ds.conj().T @ Ds + (sig2_q * len(sel)) * np.eye(len(sel)))
        res = Obs - Cs @ Ds.T
    H_est = base.build_simo_ltv(B, [meta[k][0] for k in sel], [meta[k][1] for k in sel], Cs, is_afdm=is_af)
    return H_est, sig2_q, sel


def make_pil_and_ud(wf_mode, eta_p):
    e_pil = eta_p * base.N_SUB
    e_dat_sym = (1.0 - eta_p) * base.N_SUB / base.N_DATA
    sp_scale = np.sqrt(e_pil / base.E_PILOT)
    sd_scale = np.sqrt(e_dat_sym)
    if wf_mode == "afdm":
        return base.S_PIL_AF * sp_scale, base.U_D_AF * sd_scale, e_pil
    elif wf_mode == "ofdm":
        return base.S_PIL_OF * sp_scale, base.U_D_OF * sd_scale, e_pil
    else:
        return base.S_PIL_SC * sp_scale, base.U_D_SC * sd_scale, e_pil


def run_buss_r3_scaled(Q_obs, wf_mode, eta_p, inv_perm, perm, n_stages=4):
    s_pil, Ud, e_pil = make_pil_and_ud(wf_mode, eta_p)
    B = Q_obs.shape[0]
    R_qq = (Q_obs @ Q_obs.conj().T) / base.N_SUB
    _, eu = np.linalg.eigh(R_qq)
    u_b = eu[:, -1]
    Ppb = np.eye(B) - np.outer(u_b, u_b.conj())
    Yn = Ppb @ Q_obs
    Hc, sq, sel = est_ch_scaled(Yn, wf_mode, e_pil)
    hard = None
    for _ in range(n_stages):
        Hd = np.matmul(Hc, Ud)
        rp = np.einsum("bnm,m->bn", Hc, s_pil)
        PHd = np.einsum("bk,knd->bnd", Ppb, Hd).reshape(B * base.N_SUB, base.N_DATA)
        AHA = PHd.conj().T @ PHd
        yp = (Yn - Ppb @ rp).reshape(-1)
        xm = np.linalg.solve(AHA + sq * np.eye(base.N_DATA), PHd.conj().T @ yp)
        hard, Lp = base.decode_from_symbol_est(xm, PHd, yp, inv_perm)
        if np.all(((base.LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard
        xs, _ = base.soft_qpsk(Lp[perm])
        sh = s_pil + Ud @ xs
        Ej = Q_obs - np.einsum("bnm,m->bn", Hc, sh)
        us, _, _ = np.linalg.svd(Ej, full_matrices=False)
        u_b = us[:, 0]
        Ppb = np.eye(B) - np.outer(u_b, u_b.conj())
        Yn = Ppb @ Q_obs
        _, _, sel = est_ch_scaled(Ppb @ (Q_obs - np.einsum("bnd,d->bn", Hd, xs)), wf_mode, e_pil)
        Hc = base.refine_channel_semiblind(Yn, sh, sel, wf_mode, sig2_reg=max(sq, 0.5))
    return hard


def run_sand_r3_scaled(Q_obs, wf_mode, eta_p, inv_perm, perm, n_stages=4):
    s_pil, Ud, e_pil = make_pil_and_ud(wf_mode, eta_p)
    B = Q_obs.shape[0]
    R_qq = (Q_obs @ Q_obs.conj().T) / base.N_SUB
    _, eu = np.linalg.eigh(R_qq)
    u_s = eu[:, -1]
    Pps = np.eye(B) - np.outer(u_s, u_s.conj())
    Hc, sq, sel = est_ch_scaled(Pps @ Q_obs, wf_mode, e_pil)
    xc = np.zeros(base.N_DATA, dtype=np.complex128)
    hard = None
    for _ in range(n_stages):
        Hd = np.matmul(Hc, Ud)
        rp = np.einsum("bnm,m->bn", Hc, s_pil)
        PHd = np.einsum("bk,knd->bnd", Pps, Hd).reshape(B * base.N_SUB, base.N_DATA)
        AHA = PHd.conj().T @ PHd
        L_lip = float(np.max(np.linalg.eigvalsh(AHA))) + 1e-6
        yp = (Pps @ (Q_obs - rp)).reshape(-1)
        AHy = PHd.conj().T @ yp
        for _ in range(15):
            xc = base.box_project_qpsk(xc - (1.0 / L_lip) * (AHA @ xc - AHy))
        hard, Lp = base.decode_from_symbol_est(xc, PHd, yp, inv_perm)
        if np.all(((base.LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard
        xs, _ = base.soft_qpsk(Lp[perm])
        xc = 0.5 * xc + 0.5 * xs
        sh = s_pil + Ud @ xc
        Ej = Q_obs - np.einsum("bnm,m->bn", Hc, sh)
        us, _, _ = np.linalg.svd(Ej, full_matrices=False)
        u_s = us[:, 0]
        Pps = np.eye(B) - np.outer(u_s, u_s.conj())
        _, _, sel = est_ch_scaled(Pps @ (Q_obs - np.einsum("bnd,d->bn", Hd, xc)), wf_mode, e_pil)
        Hc = base.refine_channel_semiblind(Pps @ Q_obs, sh, sel, wf_mode, sig2_reg=max(sq, 0.5))
    return hard


def run_csb_dr_scaled(Q_mid, lr, ur, li, ui, wf_mode, eta_p, inv_perm, perm,
                      true_H=None, true_uJ=None, no_jam_synth=False, n_stages=4, dr_iters=30):
    s_pil, Ud, e_pil = make_pil_and_ud(wf_mode, eta_p)
    B = Q_mid.shape[0]
    if true_uJ is not None:
        u_c = true_uJ / np.linalg.norm(true_uJ)
    else:
        R_qq = (Q_mid @ Q_mid.conj().T) / base.N_SUB
        _, eu = np.linalg.eigh(R_qq)
        u_c = eu[:, -1]
    Ppc = np.eye(B) - np.outer(u_c, u_c.conj())

    if true_H is not None:
        Hc = true_H.copy()
        sel = None
    else:
        Hc, _, sel = est_ch_scaled(Ppc @ Q_mid, wf_mode, e_pil)

    Z = Q_mid.copy()
    hard = None
    eff_stages = 1 if (true_H is not None and true_uJ is not None) else n_stages
    for stg in range(eff_stages):
        Hd = np.matmul(Hc, Ud)
        rp = np.einsum("bnm,m->bn", Hc, s_pil)
        PHd = np.einsum("bk,knd->bnd", Ppc, Hd).reshape(B * base.N_SUB, base.N_DATA)
        reg_s = 0.4 if (stg == 0 and true_H is None) else 0.05
        P_inv = np.linalg.solve(PHd.conj().T @ PHd + reg_s * np.eye(base.N_DATA), PHd.conj().T)
        n_it = dr_iters * 2 if eff_stages == 1 else dr_iters
        for _ in range(n_it):
            Yb = np.clip(np.real(Z), lr, ur) + 1j * np.clip(np.imag(Z), li, ui)
            Rr = 2.0 * Yb - Z
            xls = P_inv @ (Ppc @ (Rr - rp)).reshape(-1)
            Hs = rp + np.einsum("bnd,d->bn", Hd, xls)
            Y_sub = Hs if no_jam_synth else (Hs + np.outer(u_c, np.conj(u_c) @ (Rr - Hs)))
            Z = Z + 0.9 * (Y_sub - Yb)
        Yb = np.clip(np.real(Z), lr, ur) + 1j * np.clip(np.imag(Z), li, ui)
        yp = (Ppc @ (Yb - rp)).reshape(-1)
        xc = P_inv @ yp
        hard, Lp = base.decode_from_symbol_est(xc, PHd, yp, inv_perm)
        if np.all(((base.LDPC_CODE["H"] @ hard) & 1) == 0):
            return hard
        if stg < eff_stages - 1:
            xs, _ = base.soft_qpsk(Lp[perm])
            xn = xc / np.sqrt(max(float(np.mean(np.abs(xc) ** 2)), 0.05))
            x_comb = base.box_project_qpsk(0.5 * xn + 0.5 * xs)
            sh = s_pil + Ud @ x_comb
            if true_uJ is None:
                Ej = Yb - np.einsum("bnm,m->bn", Hc, sh)
                us, _, _ = np.linalg.svd(Ej, full_matrices=False)
                u_c = us[:, 0]
                Ppc = np.eye(B) - np.outer(u_c, u_c.conj())
            if true_H is None:
                _, _, sel = est_ch_scaled(Ppc @ (Yb - np.einsum("bnd,d->bn", Hd, x_comb)), wf_mode, e_pil)
                Hc = base.refine_channel_semiblind(Ppc @ Yb, sh, sel, wf_mode, sig2_reg=1.0)
    return hard


def eval_frame(args):
    f_idx, B_ant, n_bits, jsr_db, snr_db, seed_base = args
    rng = np.random.default_rng(seed_base + f_idx * 1009)
    sigma_n2 = 10.0 ** (-snr_db / 10.0)
    rho_jam = 10.0 ** (jsr_db / 10.0)

    u_bits = rng.integers(0, 2, size=base.LDPC_CODE["k"], dtype=np.uint8)
    cw_bits = base.ldpc_encode(base.LDPC_CODE, u_bits)
    perm = rng.permutation(len(cw_bits))
    inv_perm = np.argsort(perm)
    b_mat = cw_bits[perm].reshape(base.N_DATA, 2)
    sym_idx = np.array([int(np.where(np.all(base.BITS4 == b_mat[n], axis=1))[0][0]) for n in range(base.N_DATA)])
    x_unit = base.CONST4[sym_idx]

    pdp = np.array([0.5, 0.3, 0.2])
    H_gains = ((rng.standard_normal((B_ant, 3)) + 1j * rng.standard_normal((B_ant, 3))) / np.sqrt(2.0)) * np.sqrt(pdp)[None, :]
    nu_true = rng.uniform(-1.8, 1.8, size=3)
    H_af = base.build_simo_ltv(B_ant, [0, 1, 2], nu_true, H_gains, is_afdm=True)
    H_lin = base.build_simo_ltv(B_ant, [0, 1, 2], nu_true, H_gains, is_afdm=False)

    j_vec = (rng.standard_normal(B_ant) + 1j * rng.standard_normal(B_ant)) / np.sqrt(2.0)
    nu_j = rng.uniform(-2.0, 2.0)
    w_jam = (rng.standard_normal(base.N_SUB) + 1j * rng.standard_normal(base.N_SUB)) / np.sqrt(2.0) * np.sqrt(rho_jam)
    Z_jam = np.outer(j_vec, w_jam * np.exp(1j * 2.0 * np.pi * nu_j * np.arange(base.N_SUB) / base.N_SUB))
    Noise = (rng.standard_normal((B_ant, base.N_SUB)) + 1j * rng.standard_normal((B_ant, base.N_SUB))) / np.sqrt(2.0) * np.sqrt(sigma_n2)

    def is_err(hcw):
        return int(not np.array_equal(hcw[:base.LDPC_CODE["k"]], u_bits))

    out = {}
    # 16-point 2D R1 grid (4 alphas x 4 eta_p) for BOTH Pub_BussIRC_R3 and Pub_SANDMAN_R3!
    alphas = [1.8, 2.4, 3.0, 3.6]
    etas = [0.125, 0.25, 0.35, 0.45]
    for ei, eta_try in enumerate(etas):
        sp_try, Ud_try, _ = make_pil_and_ud("afdm", eta_try)
        Y_try = np.einsum("bnm,m->bn", H_af, sp_try + Ud_try @ x_unit) + Z_jam + Noise
        if ei == 2:  # eta_p = 0.35 unquantized check
            out["Unquant_IRC"] = is_err(run_buss_r3_scaled(Y_try, "afdm", eta_try, inv_perm, perm, n_stages=1))
        for ai, alpha_try in enumerate(alphas):
            Q_t, _, _, _, _ = base.quantize_adc(Y_try, n_bits, alpha_try)
            out[f"Buss_{ei}_{ai}"] = is_err(run_buss_r3_scaled(Q_t, "afdm", eta_try, inv_perm, perm))
            out[f"SAND_{ei}_{ai}"] = is_err(run_sand_r3_scaled(Q_t, "afdm", eta_try, inv_perm, perm))

    # Fixed (alpha_agc = 2.6, eta_p = 0.35) for R4 ablations, Candidates (AFDM, OFDM, SCFDE), and GenieHJ:
    eta_cand = 0.35
    sp_af, Ud_af, _ = make_pil_and_ud("afdm", eta_cand)
    sp_of, Ud_of, _ = make_pil_and_ud("ofdm", eta_cand)
    sp_sc, Ud_sc, _ = make_pil_and_ud("scfde", eta_cand)

    Y_af = np.einsum("bnm,m->bn", H_af, sp_af + Ud_af @ x_unit) + Z_jam + Noise
    Y_of = np.einsum("bnm,m->bn", H_lin, sp_of + Ud_of @ x_unit) + Z_jam + Noise
    Y_sc = np.einsum("bnm,m->bn", H_lin, sp_sc + Ud_sc @ x_unit) + Z_jam + Noise

    Q_af, lr_af, ur_af, li_af, ui_af = base.quantize_adc(Y_af, n_bits, 2.6)
    Q_of, lr_of, ur_of, li_of, ui_of = base.quantize_adc(Y_of, n_bits, 2.6)
    Q_sc, lr_sc, ur_sc, li_sc, ui_sc = base.quantize_adc(Y_sc, n_bits, 2.6)

    # R4a: DR-Box WITHOUT joint jammer synthesis inside [L, U] (at eta_p=0.35):
    out["R4a_NoJamSynth"] = is_err(run_csb_dr_scaled(Q_af, lr_af, ur_af, li_af, ui_af, "afdm", eta_cand, inv_perm, perm, no_jam_synth=True))
    # R4b: CSB-DR WITHOUT energy re-allocation (at naive uniform eta_p=0.125):
    sp_af0, Ud_af0, _ = make_pil_and_ud("afdm", 0.125)
    Y_af0 = np.einsum("bnm,m->bn", H_af, sp_af0 + Ud_af0 @ x_unit) + Z_jam + Noise
    Q_af0, lr0, ur0, li0, ui0 = base.quantize_adc(Y_af0, n_bits, 2.6)
    out["R4b_NaiveEta0125"] = is_err(run_csb_dr_scaled(Q_af0, lr0, ur0, li0, ui0, "afdm", 0.125, inv_perm, perm))

    out["Cand_CSB_AFDM"] = is_err(run_csb_dr_scaled(Q_af, lr_af, ur_af, li_af, ui_af, "afdm", eta_cand, inv_perm, perm))
    out["Cand_CSB_OFDM"] = is_err(run_csb_dr_scaled(Q_of, lr_of, ur_of, li_of, ui_of, "ofdm", eta_cand, inv_perm, perm))
    out["Cand_CSB_SCFDE"] = is_err(run_csb_dr_scaled(Q_sc, lr_sc, ur_sc, li_sc, ui_sc, "scfde", eta_cand, inv_perm, perm))
    out["Genie_TrueHJ"] = is_err(run_csb_dr_scaled(
        Q_af, lr_af, ur_af, li_af, ui_af, "afdm", eta_cand, inv_perm, perm, true_H=H_af, true_uJ=j_vec
    ))
    return out


def main():
    t0 = time.time()
    base.verify_studer24_anchor()
    n_frames = 48
    for (B_ant, n_bits, jsr_db) in [(32, 3, 27.0), (32, 2, 21.0)]:
        print(f"\n=== 2D-R1 Verified Blind QPSK: B={B_ant} Rx, {n_bits}-bit ADC, JSR=+{jsr_db:.0f}dB ({n_frames} frames) ===")
        for snr_db in [16.0, 22.0, 28.0]:
            tasks = [(i, B_ant, n_bits, jsr_db, snr_db, 2026980 + n_bits * 1000 + int(snr_db) * 10) for i in range(n_frames)]
            with ProcessPoolExecutor(max_workers=16) as ex:
                outs = list(ex.map(eval_frame, tasks))
            buss_best = min(np.mean([o[f"Buss_{ei}_{ai}"] for o in outs]) for ei in range(4) for ai in range(4))
            sand_best = min(np.mean([o[f"SAND_{ei}_{ai}"] for o in outs]) for ei in range(4) for ai in range(4))
            csb_af = np.mean([o["Cand_CSB_AFDM"] for o in outs])
            csb_of = np.mean([o["Cand_CSB_OFDM"] for o in outs])
            csb_sc = np.mean([o["Cand_CSB_SCFDE"] for o in outs])
            rival_best = min(buss_best, sand_best)
            mult_af = rival_best / max(csb_af, 1.0 / (2 * n_frames))
            print(
                f"SNR={snr_db:4.1f}dB | Unq={np.mean([o['Unquant_IRC'] for o in outs]):.3f} "
                f"BestBuss(16pt)={buss_best:.3f} BestSAND(16pt)={sand_best:.3f} "
                f"R4a_NoJam={np.mean([o['R4a_NoJamSynth'] for o in outs]):.3f} "
                f"R4b_Eta125={np.mean([o['R4b_NaiveEta0125'] for o in outs]):.3f} | "
                f"CSB_AFDM={csb_af:.3f} CSB_OFDM={csb_of:.3f} CSB_SCFDE={csb_sc:.3f} | "
                f"GenieHJ={np.mean([o['Genie_TrueHJ'] for o in outs]):.3f} | FloorMult>={mult_af:.2f}x",
                flush=True
            )
    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
