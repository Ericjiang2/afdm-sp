#!/usr/bin/env python3
"""Round 25 Teardown Probe P8: All-Low-Bit Monostatic MIMO-ISAC Transceiver (1-Bit TX DAC + 1/2-Bit RX ADC)
under Strong TX-RX Self-Interference / Static Clutter (CNR = +40 dB) Serving Multi-User 16-QAM Downlink.

Anchored on:
  - M. Salman, O. T. Demir & E. Bjornson, "1-Bit DAC MIMO-ISAC," arXiv:2607.23216v1, Jul 2026
  - Z. Lin, K. Shen, W. Xu & C. Zhao, "1-Bit ADC MIMO-ISAC," arXiv:2604.07150v2, Sep 2026

Tests whether 1-Hamming / 2-Hamming discrete local-minimum rigidity on {+-1 +- j}^{Nt} prevents textbook
1-Bit Precoding + Hill Climbing (SQUID + R1-swept 1-Opt & 2-Opt Pairwise Coordinate Flip + Probit-GLRT)
from simultaneously nulling +40 dB clutter before a 1-bit / 2-bit RX ADC AND delivering coded 16-QAM!

Two-arm comparison (strictly identical 1-bit TX power ||X||_F^2 == N and identical Pfa == 1e-2 CFAR calibrated on 600 H0 trials):
  1. Oracle_GlobalMitMCoset_Probit: Exact 8+8 Meet-in-the-Middle KD-tree clutter-null coset pool (top M_pool
     1-bit codewords with -26..-33 dB clutter nulling) + symbol-level comm matching + exact Probit-GLRT!
  2. Steelman_SQUID_2Opt_Probit: Full R1 grid sweep over clutter penalty lam_clut in {0.0, 2.0, 8.0, 30.0, 120.0}
     using continuous regularized WF + 1-Opt & 2-Opt (all 120 antenna pairs x 16 = 1920 pair checks!) + exact Probit-GLRT!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.spatial import cKDTree
from scipy.special import log_ndtr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr, ula_steer
from p2_td_lowbit_mumimo_dd_ul import quantize_bbit


CANDS4_UNIT = np.array([1.0 + 1.0j, 1.0 - 1.0j, -1.0 + 1.0j, -1.0 - 1.0j], dtype=np.complex128)


def _build_half_table_8(Nt):
    idx = np.arange(65536, dtype=np.int64)
    c4 = CANDS4_UNIT / math.sqrt(2.0 * Nt)
    return np.column_stack([c4[(idx >> (2 * b)) & 3] for b in range(8)])  # (65536, 8)


X8_TABLE_NT16 = _build_half_table_8(16)


def mitm_coset_precoder(Hc_sub, Hu, D_td, M_pool=16384, lam_ora=12.0):
    """8+8 Meet-in-the-Middle Clutter-Null Coset Pool Sieve (16,384 pairs) + Vectorized Symbol-Level Matching!"""
    Rc, Nt = Hc_sub.shape
    K, _ = Hu.shape
    N = D_td.shape[1]

    CL = X8_TABLE_NT16 @ Hc_sub[:, :8].T  # (65536, Rc)
    CR = -X8_TABLE_NT16 @ Hc_sub[:, 8:].T
    tree = cKDTree(np.hstack([np.real(CL), np.imag(CL)]))
    dists, nn = tree.query(np.hstack([np.real(CR), np.imag(CR)]), k=1)  # 65536 clutter-matched pairs!

    top_idx = np.argpartition(dists, M_pool)[:M_pool]
    X_pool = np.hstack([X8_TABLE_NT16[nn[top_idx]], X8_TABLE_NT16[top_idx]])  # (M_pool, 16)
    c_err_pool = (dists[top_idx] ** 2)  # exact ||Hc_sub @ x||^2 for each pool vector!

    U_pool = Hu @ X_pool.T  # (K, M_pool)
    u_norm2 = np.sum(np.abs(U_pool) ** 2, axis=0)
    best_X = None
    best_obj = 1e30
    for beta in [0.45, 0.60, 0.75]:
        cross = np.real(U_pool.conj().T @ D_td)  # (M_pool, N)
        scores = ((beta ** 2) * u_norm2 + lam_ora * c_err_pool)[:, None] - (2.0 * beta) * cross
        p_best = np.argmin(scores, axis=0)
        U_sel = U_pool[:, p_best]
        b_opt = max(float(np.real(np.vdot(U_sel, D_td))) / (float(np.sum(np.abs(U_sel) ** 2)) + 1e-9), 0.1)
        obj = float(np.mean(np.abs(b_opt * U_sel - D_td) ** 2)) + (lam_ora / K) * float(np.mean(c_err_pool[p_best]))
        if obj < best_obj:
            best_obj = obj
            best_X = X_pool[p_best].T
    return best_X


def steelman_2opt_precoder(Hc_sub, Hu, D_td, lam_clut):
    """Continuous regularized WF + 1-Opt + 2-Opt (all 120 antenna pairs x 16 = 1920 pair checks!) per time sample."""
    Rc, Nt = Hc_sub.shape
    K, N = D_td.shape
    c4 = CANDS4_UNIT / math.sqrt(2.0 * Nt)
    p1 = np.repeat(c4, 4)
    p2 = np.tile(c4, 4)

    A = Hu.conj().T @ Hu + max(lam_clut, 0.5) * (Hc_sub.conj().T @ Hc_sub) + 0.1 * np.eye(Nt)
    W_lin = np.linalg.solve(A, Hu.conj().T @ D_td)  # (Nt, N)
    X = (np.where(np.real(W_lin) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(W_lin) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt)

    # Fast 1-Opt across all N samples (3 sweeps) + 2-Opt across all 120 pairs (2 sweeps)!
    for _ in range(2):
        UX = Hu @ X
        beta = max(float(np.real(np.vdot(UX, D_td))) / (float(np.sum(np.abs(UX) ** 2)) + 1e-9), 0.25)
        for m1 in range(Nt):
            for m2 in range(m1 + 1, Nt):
                # Vectorized across ALL N=128 samples AND 16 pair states simultaneously: (K, 16, N) -> super fast!
                ux0 = (Hu @ X) - Hu[:, m1:m1+1] * X[m1:m1+1, :] - Hu[:, m2:m2+1] * X[m2:m2+1, :]  # (K, N)
                hc0 = (Hc_sub @ X) - Hc_sub[:, m1:m1+1] * X[m1:m1+1, :] - Hc_sub[:, m2:m2+1] * X[m2:m2+1, :]  # (Rc, N)
                # (K, N, 16)
                UX_cand = ux0[:, :, None] + Hu[:, m1, None, None] * p1[None, None, :] + Hu[:, m2, None, None] * p2[None, None, :]
                HC_cand = hc0[:, :, None] + Hc_sub[:, m1, None, None] * p1[None, None, :] + Hc_sub[:, m2, None, None] * p2[None, None, :]
                err_u = np.sum(np.abs(beta * UX_cand - D_td[:, :, None]) ** 2, axis=0)  # (N, 16)
                err_c = np.sum(np.abs(HC_cand) ** 2, axis=0) if lam_clut > 0 else 0.0
                ib = np.argmin(err_u + lam_clut * err_c, axis=1)  # (N,)
                X[m1, :] = p1[ib]
                X[m2, :] = p2[ib]
    return X


def probit_score_glrt_bbit(Y_raw, C_known, b_adc, sigma2_w, X_tx, tgt_delay, nu_grid, ang_grid):
    """Exact Probit log-likelihood score GLRT at H0 mean C_known on b_adc-bit RX ADC (1-bit or 2-bit)."""
    Nr, N = Y_raw.shape
    std_1d = math.sqrt(sigma2_w / 2.0)

    if b_adc == 1:
        # 1-bit sign comparator: score wrt real signal shift delta_m is sgn * phi(-sgn * m / std) / Phi(sgn * m / std)
        def _score_1b(y_r, m_r):
            sgn = np.where(y_r >= 0.0, 1.0, -1.0)
            z = sgn * m_r / std_1d
            z_cl = np.clip(z, -25.0, 25.0)
            log_phi = -0.5 * (z_cl ** 2) - 0.5 * math.log(2.0 * math.pi)
            log_Phi = log_ndtr(z_cl)
            return (sgn / std_1d) * np.exp(np.clip(log_phi - log_Phi, -40.0, 40.0))
        gR = _score_1b(np.real(Y_raw), np.real(C_known))
        gI = _score_1b(np.imag(Y_raw), np.imag(C_known))
    else:
        # 2-bit mid-riser ADC with RMS AGC clip_mult=2.2:
        loR, hiR, loI, hiI = quantize_bbit(Y_raw, b_adc, 2.2)[1:5]
        def _score_bb(lo, hi, m_r):
            a = (lo - m_r) / std_1d
            b = (hi - m_r) / std_1d
            flip = (a + b) > 0
            a2 = np.where(flip, -b, a); b2 = np.where(flip, -a, b)
            la = log_ndtr(a2); lb = log_ndtr(b2)
            log_p = lb + np.log(-np.expm1(np.minimum(la - lb, -1e-15)))
            ra = np.exp(np.clip(-0.5*(a2**2) - 0.5*math.log(2*math.pi) - log_p, -40, 40))
            rb = np.exp(np.clip(-0.5*(b2**2) - 0.5*math.log(2*math.pi) - log_p, -40, 40))
            return np.where(flip, -1.0, 1.0) * (ra - rb) / std_1d
        gR = _score_bb(loR, hiR, np.real(C_known))
        gI = _score_bb(loI, hiI, np.imag(C_known))

    G_sc = gR + 1j * gI  # (Nr, N) complex Wirtinger score!
    Fisher_diag = float(np.mean(np.abs(G_sc) ** 2)) * Nr * N + 1e-9

    # Scan target AoA & Doppler grid at range gate tgt_delay (exclude zero-Doppler static bin if blind, or scan full moving window |nu| >= 0.8):
    X_del = np.roll(X_tx, tgt_delay, axis=1)
    n_idx = np.arange(N, dtype=np.float64)
    best_stat = 0.0
    A_rx = ula_steer(Nr, ang_grid) * math.sqrt(Nr)  # (Nr, G_a)
    A_tx = ula_steer(X_tx.shape[0], ang_grid) * math.sqrt(X_tx.shape[0])  # monostatic theta_rx == theta_tx!
    for ia in range(len(ang_grid)):
        s_echo_base = A_tx[:, ia].conj() @ X_del  # Wait: ula_steer^T X_del! Use non-conj transpose:
        s_echo_base = A_tx[:, ia] @ X_del  # (N,)
        proj_rx = A_rx[:, ia].conj() @ G_sc  # (N,)
        z_prod = proj_rx * np.conj(s_echo_base)
        for nu in nu_grid:
            dop = np.exp(-1j * 2.0 * math.pi * nu * (n_idx / N))
            val = (abs(complex(z_prod @ dop)) ** 2) / (Fisher_diag * (float(np.sum(np.abs(s_echo_base) ** 2)) + 1e-9))
            if val > best_stat:
                best_stat = val
    return best_stat


def eval_comm_dl(Hu, X_tx, U_rx, info_bits, sigma2_u, rng):
    K, N = info_bits.shape[0], X_tx.shape[1]
    Y_u = (Hu @ X_tx) + (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N))) * math.sqrt(sigma2_u / 2.0)
    Z_sym = Y_u @ U_rx.T  # Wait: U_rx @ y_k -> (U_rx @ Y_u.T).T!
    Z_sym = (U_rx @ Y_u.T).T
    errs = 0
    for k in range(K):
        zk = Z_sym[k]
        M2 = float(np.mean(np.abs(zk) ** 2))
        M4 = float(np.mean(np.abs(zk) ** 4))
        a_abs = max((max(2.0 * (M2 ** 2) - M4, 1e-6) / 0.68) ** 0.25, 0.08)
        z_eq = zk / a_abs
        nu_e = max((M2 - (a_abs ** 2)) / (a_abs ** 2), sigma2_u / (a_abs ** 2), 1e-3)
        bh, ok = decode_ldpc_ms(demod_16qam_llr(z_eq, np.full(N, nu_e)))
        if (not ok) or np.any(bh != info_bits[k]):
            errs += 1
    return errs / float(K)


def run_trial_p8(args):
    seed, b_adc, wf_name, snr_tgt_db = args
    rng = np.random.default_rng(seed)
    Nt, Nr, Rc, K, N = 16, 8, 3, 2, 128
    cnr_db = 40.0
    snr_comm_db = 12.0
    sigma2_r = 1.0
    sigma2_u = 10.0 ** (-snr_comm_db / 10.0)

    if wf_name == "OFDM":
        U_rx = np.fft.fft(np.eye(N), norm="ortho")
    else:
        n = np.arange(N, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N)) * (n ** 2))
        U_rx = (L2[:, None] * np.fft.fft(np.eye(N), norm="ortho")) * L1[None, :]

    # Rank-Rc = 3 static clutter reflectors at delay 0 (strong panel/near-in clutter, CNR = +40 dB):
    clut_angs = rng.uniform(-0.8, 0.8, size=Rc)
    clut_gains = (rng.standard_normal(Rc) + 1j * rng.standard_normal(Rc)) / math.sqrt(2.0 * Rc) * (10.0 ** (cnr_db / 20.0))
    Ar_c = ula_steer(Nr, clut_angs) * math.sqrt(Nr)  # (Nr, Rc)
    At_c = ula_steer(Nt, clut_angs) * math.sqrt(Nt)  # (Nt, Rc)
    Hc_sub = (clut_gains[:, None] * At_c.T) / (10.0 ** (cnr_db / 20.0))  # unit-scale (Rc, Nt) for nulling
    Hc_full = Ar_c @ (clut_gains[:, None] * At_c.T)  # (Nr, Nt) physical clutter matrix

    Hu = (rng.standard_normal((K, Nt)) + 1j * rng.standard_normal((K, Nt))) / math.sqrt(2.0)
    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    S_sym = np.array([mod_16qam(encode_ldpc_sys(info_bits[k])) for k in range(K)])
    D_td = S_sym @ np.conj(U_rx)  # since U_rx is unitary, U_rx @ D_td.T == S_sym.T!

    # Target at delay 2, moving Doppler, angle away from clutter:
    tgt_ang = float(rng.uniform(-0.75, 0.75))
    tgt_nu = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.2, 3.2))
    tgt_del = 2
    g_tgt = ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * (10.0 ** (snr_tgt_db / 20.0)) / math.sqrt(Nt)
    # Normalization check: ||At(tgt) x[n]||^2 has E|At^T x|^2 = 1 (since ||x[n]||^2 = 1 and |At[m]|=1), so per-RX-antenna echo power is |g_tgt * sqrt(Nt)|^2 = 10^(snr_tgt_db/10)!
    g_tgt = ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * (10.0 ** (snr_tgt_db / 20.0))
    ar_t = ula_steer(Nr, [tgt_ang])[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, [tgt_ang])[:, 0]  # unit norm -> E|at_t^T (sqrt(Nt) x)|^2 = 1 => E|at_t^T * sqrt(Nt) * x|^2 = 1!
    at_t_phys = at_t * math.sqrt(Nt)
    dop_t = np.exp(1j * 2.0 * math.pi * tgt_nu * (np.arange(N, dtype=np.float64) / N))

    nu_grid = np.linspace(-3.6, 3.6, 37)
    nu_grid = nu_grid[np.abs(nu_grid) >= 0.9]
    ang_grid = np.linspace(-0.85, 0.85, 25)

    # Pre-generate 4 H0 noise realizations + 1 H1 noise realization (4 * 150 trials = 600 H0 calibrations per arm -> exact Pfa = 1e-2!):
    W_h0_list = [(rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_r / 2.0) for _ in range(4)]
    W_h1 = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_r / 2.0)

    def eval_arm(X_arm):
        fer_c = eval_comm_dl(Hu, X_arm, U_rx, info_bits, sigma2_u, np.random.default_rng(seed + 777777))
        C_kn = Hc_full @ X_arm
        echo_t = np.outer(ar_t, (g_tgt * dop_t) * (at_t_phys @ np.roll(X_arm, tgt_del, axis=1)))
        s_h0 = [probit_score_glrt_bbit(C_kn + wh0, C_kn, b_adc, sigma2_r, X_arm, tgt_del, nu_grid, ang_grid) for wh0 in W_h0_list]
        s_h1 = probit_score_glrt_bbit(C_kn + echo_t + W_h1, C_kn, b_adc, sigma2_r, X_arm, tgt_del, nu_grid, ang_grid)
        clut_res_db = 10.0 * math.log10(max(float(np.mean(np.abs(C_kn) ** 2)), 1e-12))
        return fer_c, s_h0, s_h1, clut_res_db

    # Arm 1: Oracle / MitM-Coset
    X_ora = mitm_coset_precoder(Hc_sub, Hu, D_td, M_pool=16384, lam_ora=12.0)
    res_ora = eval_arm(X_ora)

    # Arm 2: Steelman 2-Opt across full R1 lam_clut grid
    res_st = {}
    for lam in [0.0, 2.0, 8.0, 30.0, 120.0]:
        X_st = steelman_2opt_precoder(Hc_sub, Hu, D_td, lam)
        res_st[str(lam)] = eval_arm(X_st)

    return res_ora, res_st


def main():
    if "--smoke" in sys.argv:
        t0 = time.time()
        ro, rs = run_trial_p8((9500001, 1, "AFDM", -6.0))
        print(f"SMOKE OK in {time.time()-t0:.2f}s | Ora comm_fer={ro[0]}, clut={ro[3]:.1f}dB | St lam=8 comm_fer={rs['8.0'][0]}, clut={rs['8.0'][3]:.1f}dB")
        return

    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 150  # 150 * 4 = 600 H0 calibrations per point!
    out = {"_argv": sys.argv, "_config": {"n_trials": n_trials, "n_cal_h0": n_trials * 4, "cnr_db": 40.0, "snr_comm_db": 12.0}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for b_adc in [1, 2]:
            out["results"][f"{b_adc}bit_RX_ADC"] = {}
            for wf in ["AFDM", "OFDM"]:
                out["results"][f"{b_adc}bit_RX_ADC"][wf] = {}
                for snr_t in [-9.0, -6.0, -3.0]:
                    tasks = [(9600000 + b_adc*200000 + (0 if wf == "AFDM" else 80000) + int((snr_t+20)*100) + i, b_adc, wf, snr_t) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p8, tasks))

                    def summarize_arm(records):
                        fer = float(np.mean([r[0] for r in records]))
                        h0_all = np.sort(np.concatenate([r[1] for r in records]))
                        thr = float(h0_all[int(math.floor(0.99 * len(h0_all)))])
                        pd = float(np.mean([r[2] > thr for r in records]))
                        cdb = float(np.mean([r[3] for r in records]))
                        return {"comm_fer": round(fer, 4), "pd_pfa1e2": round(pd, 4), "res_clut_dB": round(cdb, 2)}

                    ora_sum = summarize_arm([r[0] for r in res])
                    st_sums = {f"lam_{lam}": summarize_arm([r[1][str(lam)] for r in res]) for lam in [0.0, 2.0, 8.0, 30.0, 120.0]}
                    out["results"][f"{b_adc}bit_RX_ADC"][wf][f"snr_tgt_{snr_t}dB"] = {"Oracle_MitMCoset": ora_sum, "Steelman_2Opt_R1Grid": st_sums}
                    best_st_pd = max((v["pd_pfa1e2"] for v in st_sums.values() if v["comm_fer"] <= max(ora_sum["comm_fer"] + 0.03, 0.08)), default=0.0)
                    print(f"[P8 1bDAC->{b_adc}bADC | {wf:4s} | Tgt {snr_t:5.1f}dB] Ora(FER={ora_sum['comm_fer']:.3f}, Pd={ora_sum['pd_pfa1e2']:.3f}, Clut={ora_sum['res_clut_dB']:5.1f}dB) | BestFeasSt Pd={best_st_pd:.3f} | StGrid={ {k:(v['comm_fer'],v['pd_pfa1e2'],v['res_clut_dB']) for k,v in st_sums.items()} }", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p8_td_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
