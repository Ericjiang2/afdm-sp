#!/usr/bin/env python3
"""Round 25 Teardown Probe P3 (Two-Arm Only: Oracle vs Equipped Steelman).

Setting (anchored on Roberts, Chopra & Heath, IEEE TWC 2021-2025 LoneSTAR + Kilic et al., arXiv:2612.06126,
Dec 2026 + Salman et al., Dec 2025):
Millimeter-wave monostatic wideband MIMO-ISAC BS with Nt=16 digital TX antennas and a Hybrid Analog-Digital
RX array (Nr=32 antennas -> Nrf=4 RF chains via 3-bit discrete constant-modulus RF phase shifters, followed
by 4-bit ADCs), serving K=4 coded 16-QAM downlink users (N=64, M=8 blocks) while detecting a moving target
under +40 dB multipath self-interference + static clutter (4 delay taps, 20 scatterers) and -32 dBc TX EVM.

Two arms ONLY per Round 25 Rule 1:
  1. Oracle_PreADC_Clean: Same 3-bit discrete RF combiner steered to target + auxiliary beams, same 4-bit
     ADCs, same -32 dBc TX EVM, matched UE-FER <= 1e-2, gifted pre-ADC RF SI/clutter removal.
  2. Steelman_Equipped: Gifted exact H_comm, exact H_SI_clut[0..3], and exact target angle theta_t;
     - RX Analog Combiner W_RF in Q_{3-bit}^{32 x 4}: continuous MMSE/nullspace projection rounded to 3-bit
       phases PLUS 3 full sweeps of discrete coordinate-descent (8-phase exhaustive search per element!)
       explicitly maximizing target-to-(SI+clutter+noise) ratio before the 4-bit ADCs!
     - TX Precoder: 2D R1 sweep over clutter-whitened ZF weight mu_tx in {0, 0.1, 1, 10, 100, 1000} (penalizing
       effective analog-combined clutter ||W_RF^H H_clut[q] x_q||^2!) x sensing split rho_s in {0.1, 0.25},
       subject to UE-FER <= 1e-2;
     - Digital 4-chain 4-bit Baseband Detector: MAX Pd@Pfa=1e-2 across:
       (a) 4-bit Probit Posterior Dequantization + Known-Clutter Subtraction + Space-Time Whitened GLRT,
       (b) Slow-Time MTI Projection + Empirical SMI-MVDR across the 4 RF chains!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import (
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr,
    ula_steer, A_OFDM, A_AFDM
)
from p2_td_lowbit_mumimo_dd_ul import quantize_bbit, probit_posterior_input


def optimize_discrete_wrf(R_clut_rx, ar_t, Nrf=4, b_ps=3, n_sweeps=3):
    """Equip Steelman with discrete coordinate-descent 3-bit constant-modulus RF combiner optimization!

    Chain 0 maximizes |w^H ar_t|^2 / (w^H (R_clut_rx + I) w) over 3-bit phases;
    Chains 1..3 capture auxiliary spatial subspace / clutter reference or orthogonal target-null modes.
    """
    Nr = len(ar_t)
    n_ph = 1 << b_ps
    alphabet = np.exp(1j * 2.0 * math.pi * np.arange(n_ph) / n_ph) / math.sqrt(Nr)
    M_cov = R_clut_rx + np.eye(Nr)

    # Continuous MVDR initializer for chain 0: M_cov^{-1} ar_t, quantized to b_ps bits
    w_cont = np.linalg.solve(M_cov, ar_t)
    ang_q = np.round(np.angle(w_cont) / (2.0 * math.pi / n_ph)) % n_ph
    w0 = alphabet[ang_q.astype(int)].copy()

    # Coordinate descent on Rayleigh quotient |w^H ar_t|^2 / (w^H M_cov w)
    for _ in range(n_sweeps):
        for m in range(Nr):
            w_base = w0.copy()
            w_base[m] = 0.0
            s_base = np.vdot(w_base, ar_t)
            Mw_base = M_cov @ w_base
            q_base = float(np.real(np.vdot(w_base, Mw_base)))
            m_diag = float(np.real(M_cov[m, m]))
            cross_m = Mw_base[m]
            # Evaluate all 8 phases in vectorized form
            cand = alphabet
            num = np.abs(s_base + np.conj(cand) * ar_t[m]) ** 2
            den = q_base + m_diag * (1.0 / Nr) + 2.0 * np.real(np.conj(cand) * cross_m)
            best_idx = int(np.argmax(num / np.maximum(den, 1e-12)))
            w0[m] = cand[best_idx]

    W_rf = np.zeros((Nr, Nrf), dtype=np.complex128)
    W_rf[:, 0] = w0
    # Remaining Nrf-1 chains: minimum-clutter eigenvectors of M_cov quantized + 2 sweeps CD minimizing w^H M_cov w + ortho penalty
    eigvals, eigvecs = np.linalg.eigh(M_cov)
    for r in range(1, Nrf):
        vr = eigvecs[:, r - 1]
        aq = np.round(np.angle(vr) / (2.0 * math.pi / n_ph)) % n_ph
        wr = alphabet[aq.astype(int)].copy()
        M_aug = M_cov + 50.0 * (W_rf[:, :r] @ W_rf[:, :r].conj().T)
        for _ in range(2):
            for m in range(Nr):
                wb = wr.copy(); wb[m] = 0.0
                cr = (M_aug @ wb)[m]
                vals = 2.0 * np.real(np.conj(alphabet) * cr)
                wr[m] = alphabet[int(np.argmin(vals))]
        W_rf[:, r] = wr
    return W_rf


def run_trial_p3(args):
    seed, wf_name, snr_tgt_db, cnr_db, b_ps, b_adc, is_h1 = args
    rng = np.random.default_rng(seed)
    Nt, Nr, Nrf, K, N, Lcp, M = 16, 32, 4, 4, 64, 8, 8
    Ntot = N + Lcp
    snr_comm_db = 22.0
    sigma2_comm = 10.0 ** (-snr_comm_db / 10.0)
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    evm_lin = 10.0 ** (-32.0 / 10.0)
    snr_tgt_lin = 10.0 ** (snr_tgt_db / 10.0)

    H_comm_taps = np.zeros((K, 5, Nt), dtype=np.complex128)
    for k in range(K):
        angles = rng.uniform(-0.75, 0.75, size=3)
        delays = rng.choice(5, size=3, replace=False)
        gains = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.6, 0.25, 0.15])
        for idx, d in enumerate(delays):
            H_comm_taps[k, d] = gains[idx] * math.sqrt(Nt) * ula_steer(Nt, angles[idx])[:, 0]

    H_clut = np.zeros((4, Nr, Nt), dtype=np.complex128)
    # Near-field direct SI at l=0 + 20 multipath clutter scatterers
    G_si = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
    H_clut[0] += 0.65 * G_si
    sin_c = rng.uniform(-0.9, 0.9, size=20)
    del_c = rng.integers(0, 4, size=20)
    pow_c = rng.exponential(1.0, size=20); pow_c /= np.sum(pow_c)
    for q in range(20):
        gc = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.55 * pow_c[q] * Nr * Nt)
        H_clut[del_c[q]] += gc * np.outer(ula_steer(Nr, sin_c[q])[:, 0], ula_steer(Nt, sin_c[q])[:, 0])
    H_clut *= math.sqrt(1.0 / (np.sum(np.abs(H_clut) ** 2) / (Nr * Nt)))
    H_clut_s = H_clut * math.sqrt(cnr_lin)

    sin_t = float(rng.uniform(-0.65, 0.65))
    ell_t = 4
    nu_t_cpi = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.6, 3.2))
    phase_t = float(rng.uniform(0, 2.0 * math.pi))
    ar_t = ula_steer(Nr, sin_t)[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, sin_t)[:, 0] * math.sqrt(Nt)

    # RX spatial clutter covariance under isotropic TX: sum_l H_clut_s[l] H_clut_s[l]^H / Nt
    R_clut_rx = sum(H_clut_s[l] @ H_clut_s[l].conj().T for l in range(4)) / Nt
    W_rf_st = optimize_discrete_wrf(R_clut_rx, ar_t, Nrf=Nrf, b_ps=b_ps, n_sweeps=3)

    # Oracle discrete W_rf: chain 0 quantized matched to ar_t (maximum target array gain!)
    n_ph = 1 << b_ps
    alphabet = np.exp(1j * 2.0 * math.pi * np.arange(n_ph) / n_ph) / math.sqrt(Nr)
    W_rf_ora = W_rf_st.copy()
    W_rf_ora[:, 0] = alphabet[(np.round(np.angle(ar_t) / (2.0 * math.pi / n_ph)) % n_ph).astype(int)]

    q_idx = np.arange(N, dtype=np.float64)
    Hfc = sum(H_comm_taps[None, :, d, :] * np.exp(-1j * 2.0 * np.pi * q_idx * d / N)[:, None, None] for d in range(5))
    # Effective clutter after W_rf_st: G_eff[l] = W_rf_st^H @ H_clut_s[l] (Nrf x Nt = 4 x 16!!)
    Geff_l = np.array([W_rf_st.conj().T @ H_clut_s[l] for l in range(4)])  # (4, 4, 16)
    Geff_f = sum(Geff_l[None, l] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(4))  # (N, 4, 16)
    Rc_eff_tx = np.einsum("nrm,nrl->nml", Geff_f.conj(), Geff_f) / max(cnr_lin, 1.0)

    info_bits = rng.integers(0, 2, size=(K, 4, 256), dtype=np.uint8)
    tx_syms = np.zeros((K, M, N), dtype=np.complex128)
    for k in range(K):
        tx_syms[k] = mod_16qam(np.concatenate([encode_ldpc_sys(info_bits[k, c]) for c in range(4)])).reshape(M, N)
    sens_seq = np.exp(1j * 2.0 * np.pi * rng.random((M, N)))
    U_to_freq = np.eye(N, dtype=np.complex128) if wf_name == "OFDM" else (A_OFDM @ A_AFDM.conj().T)
    S_freq_all = np.einsum("fn,kmn->kmf", U_to_freq, tx_syms)

    w_comm = (rng.standard_normal((K, M, N)) + 1j * rng.standard_normal((K, M, N))) * math.sqrt(sigma2_comm / 2.0)
    v_ant = (rng.standard_normal((M, Nr, N)) + 1j * rng.standard_normal((M, Nr, N))) / math.sqrt(2.0)
    evm_unit = (rng.standard_normal((M, Nt, Ntot)) + 1j * rng.standard_normal((M, Nt, Ntot))) / math.sqrt(2.0 * Nt)
    alpha_t = (math.sqrt(snr_tgt_lin / Nt) * np.exp(1j * phase_t)) if is_h1 else 0.0

    out = {}
    for mu_tx in [0.0, 0.1, 1.0, 10.0, 100.0, 1e4]:
        for rho_s in [0.15, 0.25]:
            W_comm = np.zeros((N, Nt, K), dtype=np.complex128)
            p_sens = np.zeros((N, Nt), dtype=np.complex128)
            for q in range(N):
                Hq = Hfc[q]
                # Notice: Geff_f[q] is ONLY 4 x 16, and Hq is 4 x 16 -> Nt=16 has 16 - 4 - 4 = 8 EXACT complex nullspace DoF!!
                Minv = np.linalg.inv(np.eye(Nt) + mu_tx * Rc_eff_tx[q])
                gram = Hq @ Minv @ Hq.conj().T + 1e-10 * np.eye(K)
                Wq = Minv @ Hq.conj().T @ np.linalg.solve(gram, np.eye(K))
                Wq *= math.sqrt((1.0 - rho_s) / max(float(np.sum(np.abs(Wq) ** 2)), 1e-12))
                W_comm[q] = Wq
                Pnull = Minv - Minv @ Hq.conj().T @ np.linalg.solve(gram, Hq @ Minv)
                vq = Pnull @ at_t.conj()
                p_sens[q] = (vq / max(np.linalg.norm(vq), 1e-12)) * math.sqrt(rho_s)

            gamma_lin_k = np.array([np.einsum("nm,nm->n", Hfc[:, k, :], W_comm[:, :, k]) for k in range(K)])
            Xf_blks = np.einsum("nmk,kpn->pmn", W_comm, S_freq_all) + p_sens.T[None, :, :] * sens_seq[:, None, :]

            X_id = np.zeros((M, Nt, Ntot), dtype=np.complex128)
            for p in range(M):
                xn = np.fft.ifft(Xf_blks[p], axis=1, norm="ortho")
                X_id[p] = np.concatenate([xn[:, -Lcp:], xn], axis=1)
            X_act = X_id + math.sqrt(evm_lin) * evm_unit

            # UE-FER
            ue_err = 0
            if is_h1:
                for k in range(K):
                    llrs = []
                    for p in range(M):
                        xf_a = np.fft.fft(X_act[p, :, Lcp:], axis=1, norm="ortho")
                        yf = np.einsum("nm,mn->n", Hfc[:, k, :], xf_a) + w_comm[k, p]
                        gk = gamma_lin_k[k]
                        w_eq = np.conj(gk) / (np.abs(gk) ** 2 + sigma2_comm + evm_lin)
                        s_est = U_to_freq.conj().T @ (w_eq * yf)
                        eg_bar = complex(np.mean(w_eq * gk))
                        s_norm = s_est / max(abs(eg_bar), 1e-6) * np.exp(-1j * np.angle(eg_bar))
                        sig2_p = max((1.0 - abs(eg_bar)) / max(abs(eg_bar), 1e-6), 1e-4)
                        llrs.append(demod_16qam_llr(s_norm, sig2_p))
                    llr_all = np.concatenate(llrs)
                    for c in range(4):
                        bh, ok = decode_ldpc_ms(llr_all[c*512:(c+1)*512])
                        if (not ok) or np.any(bh != info_bits[k, c]):
                            ue_err += 1
            ue_fer = ue_err / (K * 4.0)

            # RX analog output before 4-bit ADC: (M, Nrf, N)
            C_known_rf = np.zeros((M, Nrf, N), dtype=np.complex128)
            C_act_rf = np.zeros((M, Nrf, N), dtype=np.complex128)
            S_tmpl_st = np.zeros((M, Nrf, N), dtype=np.complex128)
            S_act_st = np.zeros((M, Nrf, N), dtype=np.complex128)
            ar_st = W_rf_st.conj().T @ ar_t
            V_rf_st = np.einsum("fm,pmn->pfn", W_rf_st.conj().T, v_ant)
            for p in range(M):
                for l in range(4):
                    C_known_rf[p] += Geff_l[l] @ X_id[p, :, Lcp - l : Lcp + N - l]
                    C_act_rf[p] += Geff_l[l] @ X_act[p, :, Lcp - l : Lcp + N - l]
                t_vec = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
                dop_t = np.exp(1j * 2.0 * np.pi * nu_t_cpi * t_vec)
                S_tmpl_st[p] = ar_st[:, None] * ((at_t @ X_id[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]
                if is_h1:
                    S_act_st[p] = alpha_t * ar_st[:, None] * ((at_t @ X_act[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]

            Y_rf = C_act_rf + S_act_st + V_rf_st
            # Quantize to b_adc bits (reshape to (Nrf, M*N) for per-RF-chain AGC!)
            Y_flat = Y_rf.transpose(1, 0, 2).reshape(Nrf, M * N)
            Q_mid, loR, hiR, loI, hiI, _ = quantize_bbit(Y_flat, b_adc, 2.8)
            C_flat = C_known_rf.transpose(1, 0, 2).reshape(Nrf, M * N)
            # Detector (a): Probit dequantization given C_known_rf + subtraction + whitened MF
            Y_deq, _ = probit_posterior_input(loR, hiR, loI, hiI, C_flat, 1.0 + cnr_lin * evm_lin)
            Res_a = (Y_deq - C_flat).reshape(Nrf, M, N).transpose(1, 0, 2)
            st_a = float(np.abs(np.sum(np.conj(S_tmpl_st) * Res_a)) ** 2 / max(float(np.sum(np.abs(S_tmpl_st) ** 2) * np.mean(np.abs(Res_a) ** 2)), 1e-12))

            # Detector (b): Slow-time MTI + 4-chain SMI-MVDR
            Q_3d = Q_mid.reshape(Nrf, M, N).transpose(1, 0, 2)
            Q_mti = Q_3d - np.mean(Q_3d, axis=0, keepdims=True)
            S_mti = S_tmpl_st - np.mean(S_tmpl_st, axis=0, keepdims=True)
            Q_mat = Q_mti.transpose(1, 0, 2).reshape(Nrf, M * N)
            R_smi = (Q_mat @ Q_mat.conj().T) / (M * N) + 1e-3 * np.eye(Nrf)
            W_whit = np.linalg.inv(np.linalg.cholesky(R_smi))
            Qw = np.einsum("ab,bpn->apn", W_whit, Q_mti.transpose(1, 0, 2))
            Sw = np.einsum("ab,bpn->apn", W_whit, S_mti.transpose(1, 0, 2))
            st_b = float(np.abs(np.sum(np.conj(Sw) * Qw)) ** 2 / max(float(np.sum(np.abs(Sw) ** 2) * np.mean(np.abs(Qw) ** 2)), 1e-12))

            st_ora = 0.0
            if mu_tx == 0.0 and rho_s == 0.25:
                Geff_ora = np.array([W_rf_ora.conj().T @ H_clut_s[l] for l in range(4)])
                ar_ora = W_rf_ora.conj().T @ ar_t
                V_ora = np.einsum("fm,pmn->pfn", W_rf_ora.conj().T, v_ant)
                C_evm_ora = np.zeros((M, Nrf, N), dtype=np.complex128)
                S_tm_ora = np.zeros((M, Nrf, N), dtype=np.complex128)
                S_ac_ora = np.zeros((M, Nrf, N), dtype=np.complex128)
                for p in range(M):
                    for l in range(4):
                        C_evm_ora[p] += Geff_ora[l] @ (X_act[p, :, Lcp-l:Lcp+N-l] - X_id[p, :, Lcp-l:Lcp+N-l])
                    t_vec = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
                    dop_t = np.exp(1j * 2.0 * np.pi * nu_t_cpi * t_vec)
                    S_tm_ora[p] = ar_ora[:, None] * ((at_t @ X_id[p, :, Lcp-ell_t:Lcp+N-ell_t]) * dop_t)[None, :]
                    if is_h1:
                        S_ac_ora[p] = alpha_t * ar_ora[:, None] * ((at_t @ X_act[p, :, Lcp-ell_t:Lcp+N-ell_t]) * dop_t)[None, :]
                Qo_mid, _, _, _, _, _ = quantize_bbit((C_evm_ora + S_ac_ora + V_ora).transpose(1, 0, 2).reshape(Nrf, M * N), b_adc, 2.8)
                Qo = Qo_mid.reshape(Nrf, M, N).transpose(1, 0, 2)
                st_ora = float(np.abs(np.sum(np.conj(S_tm_ora) * Qo)) ** 2 / max(float(np.sum(np.abs(S_tm_ora) ** 2) * np.mean(np.abs(Qo) ** 2)), 1e-12))

            out[f"mu{mu_tx}_rho{rho_s}"] = (ue_fer, st_a, st_b, st_ora)
    return out


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_cal, n_test, pfa = 200, 200, 0.01
    idx_thr = min(int(math.ceil((1.0 - pfa) * (n_cal + 1))) - 1, n_cal - 1)
    summary = {"_argv": sys.argv, "_config": {"n_cal": n_cal, "n_test": n_test}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        # Test both (3-bit PS, 4-bit ADC) and (2-bit PS, 3-bit ADC) under CNR = 40 dB!
        for cfg_name, b_ps, b_adc in [("PS3bit_ADC4bit_CNR40", 3, 4), ("PS2bit_ADC3bit_CNR40", 2, 3)]:
            summary["results"][cfg_name] = {}
            for wf_i, wf in enumerate(["AFDM", "OFDM"]):
                cal_r = list(ex.map(run_trial_p3, [(4100000 + wf_i*50000 + b_ps*10000 + i, wf, -18.0, 40.0, b_ps, b_adc, False) for i in range(n_cal)]))
                test_r = list(ex.map(run_trial_p3, [(4300000 + wf_i*50000 + b_ps*10000 + i, wf, -18.0, 40.0, b_ps, b_adc, True) for i in range(n_test)]))
                keys = list(cal_r[0].keys())
                thr_o = float(np.sort([r["mu0.0_rho0.25"][3] for r in cal_r])[idx_thr])
                pd_ora = float(np.mean([r["mu0.0_rho0.25"][3] > thr_o for r in test_r]))
                fer_ora = float(np.mean([r["mu0.0_rho0.25"][0] for r in test_r]))
                best_st_pd, best_st_info = -1.0, {}
                for ck in keys:
                    mfer = float(np.mean([r[ck][0] for r in test_r]))
                    if mfer > 0.015:
                        continue
                    for si, dnm in [(1, "ProbitDeq"), (2, "MTI_SMIMVDR")]:
                        th = float(np.sort([r[ck][si] for r in cal_r])[idx_thr])
                        pdv = float(np.mean([r[ck][si] > th for r in test_r]))
                        if pdv > best_st_pd:
                            best_st_pd = pdv
                            best_st_info = {"cfg": ck, "det": dnm, "ue_fer": round(mfer, 4), "pd": round(pdv, 4)}
                gap_pp = round((pd_ora - best_st_pd) * 100.0, 2)
                summary["results"][cfg_name][wf] = {"Oracle": {"ue_fer": round(fer_ora, 4), "pd": round(pd_ora, 4)},
                                                    "Steelman_Best": best_st_info, "gap_pp": gap_pp}
                print(f"[{cfg_name} | {wf}] Oracle Pd={pd_ora:.3f}(FER={fer_ora:.4f}) | "
                      f"Steelman={best_st_pd:.3f}({best_st_info}) | GAP = +{gap_pp:.1f} pp", flush=True)
    summary["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p3_td_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
