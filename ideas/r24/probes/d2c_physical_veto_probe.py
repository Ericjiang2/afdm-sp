#!/usr/bin/env python3
"""Round 24 runner-h Cycle 2 Veto Probe d2c (3GPP RRC Continuous-Time Physical Model):
Tests ALL gpt-6.2-sol physical & baseline vetoes with clean f3dB=0 verification:
1. Causal finite-length 4x-oversampled Root-Raised-Cosine (RRC, roll-off beta=0.22, span +/-6 Ts,
   3GPP TS 38.104) TX DAC & RX anti-aliasing filters at f_sim = 4*B = 122.88 MHz:
   - Oscillator phase random walk evolves at fine step dt = Ts/4 (includes irreducible sub-sample Brownian bridge!)
   - Continuous random fractional clutter delays tau_q in R_+ (evaluated via exact continuous shift on fine grid + linear sub-grid interpolation!)
   - Realistic DPD-residual cubic PA nonlinearity (-38 dBc EVM) + 12-bit RX ADC quantization!
2. ALL Uplink arms equipped symmetrically with Intra-Symbol Blind UL Phase-Noise + CFO Ramp Tracking
   (5-mode DCT-Wiener MAP intra-symbol PN tracker on pilots + R3 soft data, Mathecken 2016 / Li-Masmoudi 2018)!
3. Strongest Published & Adapted Baselines:
   - HalfDuplex_UL_IntraPN (clean zero-clutter half-duplex with intra-symbol UL PN+CFO tracking)
   - Oracle_SampledBSLO (genie knows 1x-sampled phi_BS[n], faces 4x sub-sample Brownian bridge + PA + 12b ADC)
   - LinSIC_UL_IntraPN (36-tap FIR clutter cancellation [-5..+30] + Spatial IRC + Slow-Time DPSS + UL IntraPN)
   - LiMasmoudi18_R3 (Li-Masmoudi-LeNgoc TVT 2018 / Shehata-Khattab 2017 joint SI/UL PN + Spatial IRC + R3)
   - Keskin_Dom1_R3 (Keskin TSP 2023 MAP-ISAA adapted to strongest delayed clutter reflection + UL IntraPN + R3)
   - Abl_IntTap_MultiLag (Integer-tap FIR multi-lag innovation solver under true fractional clutter delays)
   - Prop_FracBB_MultiLag (Blind NOMP fractional clutter + Brownian-bridge multi-lag banded solver + Gauge fix!)
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.linalg import solveh_banded
from scipy.signal.windows import dpss


def make_rrc_filter(osr=4, beta=0.22, span_sym=8):
    """Unit-energy Root-Raised-Cosine pulse at oversampling factor osr."""
    t = np.arange(-span_sym * osr, span_sym * osr + 1, dtype=float) / osr
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 + beta * (4.0 / np.pi - 1.0)
        elif abs(abs(4.0 * beta * ti) - 1.0) < 1e-9:
            h[i] = (beta / np.sqrt(2.0)) * (
                (1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * beta))
                + (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * beta))
            )
        else:
            num = np.sin(np.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * np.cos(np.pi * ti * (1.0 + beta))
            den = np.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den
    # Kaiser window taper to suppress edge truncation below -75 dB
    win = np.kaiser(len(h), 6.0)
    h *= win
    h /= np.sqrt(np.sum(h**2))
    return h


H_RRC = make_rrc_filter(osr=4, beta=0.22, span_sym=8)
RRC_DELAY_4X = (len(H_RRC) - 1) // 2  # 32 samples at 4x


def tx_dac_rrc(x_1x, osr=4):
    """Upsample by osr and apply TX RRC reconstruction filter (zero group delay aligned)."""
    up = np.zeros(len(x_1x) * osr, dtype=complex)
    up[::osr] = x_1x * np.sqrt(osr)
    y_full = np.convolve(up, H_RRC, mode="full")
    return y_full[RRC_DELAY_4X : RRC_DELAY_4X + len(up)]


def rx_adc_lpf_decim(y_4x, osr=4):
    """Apply matched RX RRC anti-aliasing filter and decimate to 1x rate."""
    z_full = np.convolve(y_4x, H_RRC, mode="full") / np.sqrt(osr)
    z_aligned = z_full[RRC_DELAY_4X : RRC_DELAY_4X + len(y_4x)]
    return z_aligned[::osr]


def shift_4x_cubic(sig_4x, tau_4x):
    """Continuous shift sig_4x(t - tau_4x) on already-4x-oversampled smooth RRC waveform via Catmull-Rom cubic."""
    L = len(sig_4x)
    x_pad = np.pad(sig_4x, (4, 4), mode="constant")
    pos = np.arange(L, dtype=float) - tau_4x + 4.0
    i1 = np.clip(np.floor(pos).astype(int), 1, L + 5)
    f = pos - np.floor(pos)
    p0 = x_pad[i1 - 1]
    p1 = x_pad[i1]
    p2 = x_pad[i1 + 1]
    p3 = x_pad[i1 + 2]
    # Catmull-Rom cubic interpolation (error < -80 dB at 4x oversampling!)
    return p1 + 0.5 * f * (
        (p2 - p0) + f * ((2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) + f * (3.0 * (p1 - p2) + p3 - p0))
    )


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def ula_steering(M_ant, theta_rad):
    return np.exp(1j * np.pi * np.arange(M_ant) * np.sin(theta_rad))


def quantize_adc(Y, n_bits=12):
    if n_bits >= 16:
        return Y.copy()
    rms = np.sqrt(np.mean(np.abs(Y) ** 2, axis=1, keepdims=True) / 2.0) + 1e-12
    vmax = 3.8 * rms
    q_levels = 2 ** (n_bits - 1)
    step = vmax / q_levels

    def q_real(u):
        u_clip = np.clip(u, -vmax, vmax - step)
        return (np.floor(u_clip / step) + 0.5) * step

    return q_real(Y.real) + 1j * q_real(Y.imag)


def make_rc_waveform_atom_fn(x_dl_1x, L_lead, Ntot, osr=4):
    """Exact raised-cosine pulse-shaped waveform dictionary atom a(tau)[n] = (g_RC * x_dl)(n - tau)
    and analytic derivatives da/dtau, d2a/dtau2 via 4x RRC waveform!
    Because TX has H_RRC and RX has H_RRC, in absence of PN a scatterer at tau_ts produces
    rx_adc_lpf_decim(shift_4x_cubic(tx_dac_rrc(x_dl_1x), tau_ts * osr))!
    Notice g_RC = conv(H_RRC, H_RRC) is known to the receiver (standard transceiver filter calibration)!
    """
    G_RC = np.convolve(H_RRC, H_RRC) / osr  # length 129 at 4x (span +/-16 Ts, zero at integer != 0!)
    rc_center = (len(G_RC) - 1) // 2  # 64
    # Precompute continuous waveform u_rc_4x[k] = sum_m x_dl_1x[m] * G_RC[k - 4*m]
    up = np.zeros(len(x_dl_1x) * osr, dtype=complex)
    up[::osr] = x_dl_1x * osr
    u_rc_4x = np.convolve(up, G_RC, mode="full")[rc_center : rc_center + len(up)]
    # Derivative at 4x via central finite difference in Ts units
    du_rc_4x = np.gradient(u_rc_4x) * (-osr)
    d2u_rc_4x = np.gradient(du_rc_4x) * (-osr)
    base_pos_4x = np.arange(L_lead, L_lead + Ntot, dtype=float) * osr

    def eval_atom(tau_ts, with_deriv=False):
        # At 1x sample n (4x index 4*n), delayed by tau_ts * osr -> evaluate u_rc_4x at 4*n - 0?
        # Wait: shift_4x_cubic(x_4x, tau*4) followed by H_RRC decimation equals evaluating u_rc_4x at (4*n - tau*4)!
        # Let's use shift_4x_cubic at the decimated instants directly!
        L4 = len(u_rc_4x)
        pos = base_pos_4x - tau_ts * osr + 4.0

        def interp1(arr):
            pad = np.pad(arr, (4, 4), mode="constant")
            i1 = np.clip(np.floor(pos).astype(int), 1, L4 + 5)
            f = pos - np.floor(pos)
            p0, p1, p2, p3 = pad[i1 - 1], pad[i1], pad[i1 + 1], pad[i1 + 2]
            return p1 + 0.5 * f * (
                (p2 - p0) + f * ((2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) + f * (3.0 * (p1 - p2) + p3 - p0))
            )

        a = interp1(u_rc_4x)
        if not with_deriv:
            return a
        return a, interp1(du_rc_4x), interp1(d2u_rc_4x)

    return eval_atom


def blind_nomp_rc_clutter(Y_obs, eval_atom, max_tau=25.0, K_max=11):
    """100% blind continuous-delay NOMP for RRC pulse-shaped static clutter."""
    tau_grid = np.linspace(0.0, max_tau, int(max_tau * 4) + 1)
    Dict_c = np.column_stack([eval_atom(tg, False) for tg in tau_grid])
    col_n2 = np.sum(np.abs(Dict_c) ** 2, axis=0) + 1e-12

    Res = Y_obs.copy()
    taus_est = []
    init_e = float(np.sum(np.abs(Y_obs) ** 2))

    for _ in range(K_max):
        corr = Res @ np.conj(Dict_c)
        scores = np.sum(np.abs(corr) ** 2, axis=0) / col_n2
        for t_prev in taus_est:
            scores[np.abs(tau_grid - t_prev) < 0.25] = 0.0
        best_g = int(np.argmax(scores))
        if scores[best_g] <= 0.0:
            break
        tau_k = float(tau_grid[best_g])

        for _ in range(4):
            a_k, da_k, d2a_k = eval_atom(tau_k, True)
            na2 = float(np.vdot(a_k, a_k).real) + 1e-12
            z_v = Res @ np.conj(a_k)
            dz_v = Res @ np.conj(da_k)
            d2z_v = Res @ np.conj(d2a_k)
            f1 = 2.0 * float(np.real(np.vdot(z_v, dz_v))) / na2
            f2 = 2.0 * float(np.real(np.vdot(dz_v, dz_v) + np.vdot(z_v, d2z_v))) / na2
            if f2 < -1e-6:
                tau_k = float(np.clip(tau_k + np.clip(-f1 / f2, -0.30, 0.30), 0.0, max_tau))

        taus_est.append(tau_k)
        # Cyclic coordinate refinement of all found delays (1 pass NOMP cyclic polish!)
        for idx_r in range(len(taus_est)):
            if len(taus_est) > 1:
                others = [j for j in range(len(taus_est)) if j != idx_r]
                A_oth = np.column_stack([eval_atom(taus_est[j], False) for j in others])
                C_oth = (np.linalg.lstsq(A_oth, Y_obs.T, rcond=None)[0]).T
                R_sub = Y_obs - C_oth @ A_oth.T
            else:
                R_sub = Y_obs
            tk = taus_est[idx_r]
            for _ in range(2):
                a_k, da_k, d2a_k = eval_atom(tk, True)
                na2 = float(np.vdot(a_k, a_k).real) + 1e-12
                z_v = R_sub @ np.conj(a_k)
                dz_v = R_sub @ np.conj(da_k)
                d2z_v = R_sub @ np.conj(d2a_k)
                f1 = 2.0 * float(np.real(np.vdot(z_v, dz_v))) / na2
                f2 = 2.0 * float(np.real(np.vdot(dz_v, dz_v) + np.vdot(z_v, d2z_v))) / na2
                if f2 < -1e-6:
                    tk = float(np.clip(tk + np.clip(-f1 / f2, -0.20, 0.20), 0.0, max_tau))
            taus_est[idx_r] = tk

        A_mat = np.column_stack([eval_atom(t, False) for t in taus_est])
        C_ls = (np.linalg.lstsq(A_mat, Y_obs.T, rcond=None)[0]).T
        Res = Y_obs - C_ls @ A_mat.T
        if float(np.sum(np.abs(Res) ** 2)) < 1e-6 * init_e:
            break

    taus_arr = np.sort(np.array(taus_est))
    A_mat = np.column_stack([eval_atom(t, False) for t in taus_arr])
    C_ls = (np.linalg.lstsq(A_mat, Y_obs.T, rcond=None)[0]).T
    return taus_arr, A_mat, C_ls


def refine_taus_given_phi(Y_si_obs, taus_cur, phi_1x, n_idx, eval_atom):
    """2-step Newton polish of continuous delays tau_k after de-rotating PN & subtracting UL!"""
    taus_new = taus_cur.copy()
    K = len(taus_new)
    for idx_r in range(K):
        B_all = []
        for j, tk in enumerate(taus_new):
            l0 = int(np.floor(tk))
            ep = tk - l0
            dph = (1.0 - ep) * phi_1x[n_idx - l0] + ep * phi_1x[n_idx - l0 - 1] - phi_1x[n_idx]
            B_all.append(eval_atom(tk, False) * np.exp(1j * dph))
        if K > 1:
            others = [j for j in range(K) if j != idx_r]
            B_oth = np.column_stack([B_all[j] for j in others])
            C_oth = (np.linalg.lstsq(B_oth, Y_si_obs.T, rcond=None)[0]).T
            R_sub = Y_si_obs - C_oth @ B_oth.T
        else:
            R_sub = Y_si_obs
        tk = taus_new[idx_r]
        for _ in range(2):
            l0 = int(np.floor(tk))
            ep = tk - l0
            dph = (1.0 - ep) * phi_1x[n_idx - l0] + ep * phi_1x[n_idx - l0 - 1] - phi_1x[n_idx]
            ph_fac = np.exp(1j * dph)
            a0, da0, d2a0 = eval_atom(tk, True)
            a_k = a0 * ph_fac
            da_k = da0 * ph_fac
            d2a_k = d2a0 * ph_fac
            na2 = float(np.vdot(a_k, a_k).real) + 1e-12
            z_v = R_sub @ np.conj(a_k)
            dz_v = R_sub @ np.conj(da_k)
            d2z_v = R_sub @ np.conj(d2a_k)
            f1 = 2.0 * float(np.real(np.vdot(z_v, dz_v))) / na2
            f2 = 2.0 * float(np.real(np.vdot(dz_v, dz_v) + np.vdot(z_v, d2z_v))) / na2
            if f2 < -1e-6:
                tk = float(np.clip(tk + np.clip(-f1 / f2, -0.15, 0.15), 0.0, 26.0))
        taus_new[idx_r] = tk
    return np.sort(taus_new)


def run_veto_probe(waveform="AFDM", n_trials=8, f3db_bs=30e3, pa_evm_dbc=-38.0, adc_bits=12, seed=20261210):
    t0 = time.time()
    N = 256
    Ncp = 32
    Nsym = N + Ncp
    M = 8
    Ntot = M * Nsym
    M_R = 8
    osr = 4
    Ts = 1.0 / 30.72e6
    dt = Ts / osr

    # UL fractional RRC taps span [-2 .. +6] (9 taps total: captures precursor & postcursor RRC sidelobes cleanly!)
    ul_tap_lags = np.arange(-2, 7)  # 9 taps
    n_ul_taps = len(ul_tap_lags)
    kmax_ul = 1
    if waveform == "AFDM":
        c1 = (2 * (kmax_ul + 1) + 1) / (2 * N)  # step = 5 per lag -> lags [-2..+6] span [+10 .. -30]
        c2 = 1.0 / (2 * N * np.pi)
        A_mod = make_daft(N, c1, c2)
        step_l = int(round(2 * N * c1))  # 5
        # Pilot at 0 shifts to [-6*5 - 1 .. +2*5 + 1] = [-31 .. +11] (43 obs slots).
        # To keep shifted data out of [-31 .. +11], data cannot occupy [-31 - 10 .. +11 + 30] -> wait:
        # Let's check exact non-overlap: data at index q shifted by lag l in [-2..6] lands at q - 5*l in [q - 30, q + 10].
        # We require [q - 30, q + 10] disjoint from [-31, +11] mod 256 -> q not in [-41 .. +41] -> 83 guard+pilot slots?
        # Even better: with c1 = 3 / (2*N) (step = 3 per lag, enough for kmax=1 fractional Doppler!),
        # lags [-2..6] shift pilot to [-19 .. +7] (27 obs slots), and guard is [-25 .. +25] = 51 slots (data = 205/256 = 80.1%)!
        c1 = 3.0 / (2.0 * N)  # step = 3 per lag!
        A_mod = make_daft(N, c1, c2)
        step_l = 3
        obs_list = [(idx_o % N) for idx_o in range(-6 * step_l - 1, 2 * step_l + 2)]  # [-19..+7] = 27 slots
        obs_win = np.array(obs_list, dtype=int)
        guard_mask = np.zeros(N, dtype=bool)
        # Data at q shifts by -3*l for l in [-2..6] -> lands in [q - 18, q + 6].
        # Disjoint from [-19, +7] requires q not in [-25 .. +25] -> 51 slots!
        for idx_g in range(-25, 26):
            guard_mask[idx_g % N] = True
        data_idx = np.where(~guard_mask)[0]
    else:
        c1 = 0.0
        c2 = 0.0
        A_mod = np.fft.fft(np.eye(N), norm="ortho")
        pilot_idx = np.round(np.linspace(0, N - 1, 51)).astype(int)
        pilot_mask = np.zeros(N, dtype=bool)
        pilot_mask[pilot_idx] = True
        data_idx = np.where(~pilot_mask)[0]
        obs_win = pilot_idx

    AH_mod = A_mod.conj().T
    N_data = len(data_idx)
    assert N_data == 205, f"Expected 205 data subcarriers, got {N_data}"

    pts1d = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    const = np.array([x + 1j * y for x in pts1d for y in pts1d])
    dpss_mat = dpss(M, NW=1.5, Kmax=3).T

    D_dct = 5
    n_loc = np.arange(N)
    B_dct = np.zeros((N, D_dct))
    B_dct[:, 0] = 1.0 / np.sqrt(N)
    for k_d in range(1, D_dct):
        B_dct[:, k_d] = np.sqrt(2.0 / N) * np.cos(np.pi * k_d * (n_loc + 0.5) / N)

    def mod_frame(X_grid):
        out = np.zeros(Ntot, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_mat = AH_mod @ X_grid
        for m in range(M):
            s = S_mat[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_phase
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    def cpp_factor(n_arr, l_val):
        """Exact chirp-periodic wrap factor when (n - l_val) wraps below 0 or above N-1."""
        res = np.ones(len(n_arr), dtype=complex)
        low = (n_arr - l_val) < 0
        high = (n_arr - l_val) >= N
        if np.any(low):
            res[low] = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[low] - l_val)))
        if np.any(high):
            res[high] = np.exp(+1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[high] - l_val - N)))
        return res

    def build_pilot_basis(x_pilot_vec):
        s_p = AH_mod @ x_pilot_vec
        cols = []
        for l_p in ul_tap_lags:
            y_l = s_p[(n_loc - l_p) % N] * cpp_factor(n_loc, l_p)
            cols.append(A_mod @ y_l)
        return np.column_stack(cols)

    rng_p = np.random.default_rng(777)
    X_pilot_tmpl = np.zeros((N, M), dtype=complex)
    if waveform == "AFDM":
        X_pilot_tmpl[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    else:
        X_pilot_tmpl[obs_win, :] = np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=(51, M)))
    B_pilot_per_sym = [build_pilot_basis(X_pilot_tmpl[:, m]) for m in range(M)]

    AD = AH_mod[:, data_idx]
    AD_lags = np.zeros((n_ul_taps, N, N_data), dtype=complex)
    for idx_t, l_p in enumerate(ul_tap_lags):
        idx_l = (n_loc - l_p) % N
        AD_lags[idx_t] = cpp_factor(n_loc, l_p)[:, None] * AD[idx_l, :]
    Cross_AD = np.zeros((n_ul_taps, n_ul_taps, N_data, N_data), dtype=complex)
    for i1 in range(n_ul_taps):
        for i2 in range(n_ul_taps):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]

    L_lead = 40
    L_tail = 16
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    fir_lags = np.arange(-6, 31)  # 37 FIR taps covering full RRC precursor+postcursor span [-6..+30]!

    snr_ul_db = 18.0
    cnr_db = 40.0
    snr_tgt_db = -15.0
    sigma2_w = 1.0
    P_ul = 10 ** (snr_ul_db / 10.0)
    P_clut = 10 ** (cnr_db / 10.0)
    P_tgt = 10 ** (snr_tgt_db / 10.0)

    sig2_bs_1x = 2 * np.pi * f3db_bs * Ts
    sig2_bs_dt = 2 * np.pi * f3db_bs * dt
    sig2_ue_dt = 2 * np.pi * (1.5e3 if f3db_bs > 0 else 0.0) * dt

    beam_grid = np.linspace(-0.95, 0.95, 16)
    A_beams = np.array([ula_steering(M_R, th) for th in beam_grid])
    dop_grid = np.concatenate([np.linspace(-3.8, -1.5, 10), np.linspace(1.5, 3.8, 10)])
    D_mat = np.exp(-1j * 2 * np.pi * dop_grid[:, None] * np.arange(Ntot)[None, :] / Ntot)

    arms = [
        "HalfDuplex_UL_IntraPN",
        "Oracle_SampledBSLO",
        "LinSIC_UL_IntraPN",
        "LiMasmoudi18_R3",
        "Keskin_Dom1_R3",
        "Abl_IntTap_MultiLag",
        "Prop_FracBB_MultiLag",
    ]
    ser_d = {a: [] for a in arms}
    sinr_d = {a: [] for a in arms if a != "HalfDuplex_UL_IntraPN"}
    h1_d = {a: [] for a in arms if a != "HalfDuplex_UL_IntraPN"}
    h0_d = {a: [] for a in arms if a != "HalfDuplex_UL_IntraPN"}

    rng = np.random.default_rng(seed)
    for _ in range(n_trials):
        X_dl = const[rng.integers(0, 16, size=(N, M))]
        x_dl_1x = np.concatenate([np.zeros(L_lead), mod_frame(X_dl), np.zeros(L_tail)])
        x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
        eval_rc_atom = make_rc_waveform_atom_fn(x_dl_1x, L_lead, Ntot, osr=osr)

        if pa_evm_dbc > -90.0:
            act_sl = slice(L_lead * osr, (L_lead + Ntot) * osr)
            p_x = float(np.mean(np.abs(x_dl_4x[act_sl]) ** 2))
            raw_d3 = x_dl_4x * (np.abs(x_dl_4x) ** 2 - p_x)
            p_d3 = float(np.mean(np.abs(raw_d3[act_sl]) ** 2)) + 1e-15
            scale_pa = np.sqrt(p_x * (10 ** (pa_evm_dbc / 10.0)) / p_d3)
            x_tx_4x = x_dl_4x + scale_pa * np.exp(1j * 0.4) * raw_d3
        else:
            x_tx_4x = x_dl_4x

        M_up = M_len * osr
        delta_bs_4x = rng.normal(0.0, np.sqrt(sig2_bs_dt), size=M_up) if sig2_bs_dt > 0 else np.zeros(M_up)
        phi_bs_4x = np.cumsum(delta_bs_4x)
        phi_bs_1x = phi_bs_4x[::osr]

        delta_ue_4x = rng.normal(0.0, np.sqrt(sig2_ue_dt), size=M_up) if sig2_ue_dt > 0 else np.zeros(M_up)
        phi_ue_4x = np.cumsum(delta_ue_4x)

        # Continuous-Time Fractional-Delay Full-Rank Clutter (Q=9 well-separated physical scatterers)
        Q_c = 9
        base_grid_c = np.linspace(2.2, 23.8, Q_c - 1) + rng.uniform(-0.65, 0.65, size=Q_c - 1)
        taus_clut_ts = np.concatenate([[0.20], np.sort(base_grid_c)])
        p_w = np.exp(-0.08 * np.arange(Q_c))
        p_w[0] = 0.08 * np.sum(p_w[1:])
        p_w /= np.sum(p_w)
        thetas_c = np.linspace(-1.05, 1.05, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)

        Y_clut_4x = np.zeros((M_R, M_up), dtype=complex)
        for q_i in range(Q_c):
            tau_4x = taus_clut_ts[q_i] * osr
            amp_q = np.sqrt(P_clut * p_w[q_i] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            c_vec = amp_q * ula_steering(M_R, thetas_c[q_i])
            idx_f = np.arange(M_up) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_up - 1)
            i1 = np.clip(i0 + 1, 0, M_up - 1)
            frac_f = idx_f - np.floor(idx_f)
            phi_del = (1.0 - frac_f) * phi_bs_4x[i0] + frac_f * phi_bs_4x[i1]
            sig_q_4x = shift_4x_cubic(x_tx_4x, tau_4x) * np.exp(1j * (phi_del - phi_bs_4x))
            Y_clut_4x += c_vec[:, None] * sig_q_4x[None, :]
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        tau_tgt_ts = float(rng.uniform(8.5, 22.5))
        nu_tgt_cpi = float(rng.choice([-1, 1]) * rng.uniform(1.8, 3.3))
        theta_tgt = float(rng.uniform(-0.85, 0.85))
        alpha_tgt = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
        a_tgt = ula_steering(M_R, theta_tgt)
        tau_t4 = tau_tgt_ts * osr
        idx_ft = np.arange(M_up) - tau_t4
        i0t = np.clip(np.floor(idx_ft).astype(int), 0, M_up - 1)
        i1t = np.clip(i0t + 1, 0, M_up - 1)
        fr_t = idx_ft - np.floor(idx_ft)
        phi_del_t = (1.0 - fr_t) * phi_bs_4x[i0t] + fr_t * phi_bs_4x[i1t]
        dop_4x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * (np.arange(M_up) - L_lead * osr) / (Ntot * osr))
        sig_t_4x = shift_4x_cubic(x_tx_4x, tau_t4) * dop_4x * np.exp(1j * (phi_del_t - phi_bs_4x))
        sig_t_1x = rx_adc_lpf_decim(sig_t_4x, osr=osr)[n_idx]
        Y_tgt = alpha_tgt * a_tgt[:, None] * sig_t_1x[None, :]

        # Uplink continuous-time fractional multipath (delays in [0.15 .. 3.6] Ts -> RRC support inside [-2..+6]!)
        sym_ul = rng.integers(0, 16, size=(N_data, M))
        X_ul = X_pilot_tmpl.copy()
        X_ul[data_idx, :] = const[sym_ul]
        s_ul_1x = np.concatenate([np.zeros(L_lead), mod_frame(X_ul), np.zeros(L_tail)])
        s_ul_4x = tx_dac_rrc(s_ul_1x, osr=osr) * np.exp(1j * phi_ue_4x)

        ul_taus_ts = np.array([0.20, float(rng.uniform(1.1, 2.2)), float(rng.uniform(2.5, 3.6))])
        ul_dops = rng.uniform(-0.04, 0.04, size=3)
        thetas_ul = rng.uniform(-0.9, 0.9, size=3)
        gains_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))
        Y_ul_4x = np.zeros((M_R, M_up), dtype=complex)
        for p_i in range(3):
            a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])
            dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))
            sig_u4 = shift_4x_cubic(s_ul_4x, ul_taus_ts[p_i] * osr) * dop_u4 * np.exp(-1j * phi_bs_4x)
            Y_ul_4x += a_p[:, None] * sig_u4[None, :]
        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        W_noise = np.sqrt(sigma2_w / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
        Y_rx_H1 = quantize_adc(Y_clut + Y_tgt + Y_ul + W_noise, n_bits=adc_bits)
        Y_rx_H0 = quantize_adc(Y_clut + Y_ul + W_noise, n_bits=adc_bits)
        Y_hd_rx = quantize_adc(Y_ul + W_noise, n_bits=adc_bits)

        X_fir = np.column_stack([x_dl_1x[n_idx - l] for l in fir_lags])  # (Ntot, 37)
        X_fir_pinv = np.linalg.pinv(X_fir)

        def blind_ul_rx_with_intrapn(Y_in, phi_bs_est, prev_X_soft=None):
            Y_derot = Y_in * np.exp(1j * phi_bs_est)[None, :]
            H_hat = np.zeros((M, M_R, n_ul_taps), dtype=complex)
            theta_intra = np.zeros((M, N))
            n_cp_arr = np.arange(-Ncp, 0)
            cpp_p = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp_arr))
            pilot_res_list = []

            # Precompute full time-domain frame of prev_X_soft if available (handles precursor taps l=-2,-1 cleanly!)
            if prev_X_soft is not None:
                s_soft_frame = mod_frame(prev_X_soft)  # (Ntot,)

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                if prev_X_soft is not None:
                    # Extract exact linear-convolution columns for lags [-2..+6] around symbol m!
                    s_pad = np.pad(s_soft_frame, (10, 10), mode="constant")
                    base_m = 10 + m * Nsym + Ncp + n_loc
                    B_td = np.column_stack([s_pad[base_m - l_p] for l_p in ul_tap_lags])  # (N, 9)
                    gram_b = B_td.conj().T @ B_td + 1e-4 * np.eye(n_ul_taps)
                    th_m = np.zeros(N)
                    for _ in range(2):
                        Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                        H_m = (np.linalg.solve(gram_b, B_td.conj().T @ Ym_corr.T)).T
                        U_m = H_m @ B_td.T
                        w_n = np.sum(np.abs(U_m) ** 2, axis=0)
                        g_n = np.imag(np.sum(np.conj(U_m) * Ym_corr, axis=0))
                        bg_v = max(float(np.mean(np.abs(Ym_corr - U_m) ** 2)), 1.0)
                        prior_prec = np.array([1e-4, 0.3, 1.5, 4.0, 9.0]) * bg_v
                        H_dct = B_dct.T @ (w_n[:, None] * B_dct) + np.diag(prior_prec)
                        th_m += 0.85 * (B_dct @ np.linalg.solve(H_dct, B_dct.T @ g_n))
                    theta_intra[m] = th_m
                    Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                    H_m = (np.linalg.solve(gram_b, B_td.conj().T @ Ym_corr.T)).T
                    pilot_res_list.append(Ym_corr - H_m @ B_td.T)
                else:
                    Ym_mod = Ym_td @ A_mod.T
                    Y_obs = Ym_mod[:, obs_win]
                    B_obs = B_pilot_per_sym[m][obs_win, :]
                    gram_b = B_obs.conj().T @ B_obs + 1e-4 * np.eye(n_ul_taps)
                    H_m = (np.linalg.solve(gram_b, B_obs.conj().T @ Y_obs.T)).T
                    pilot_res_list.append(Y_obs - H_m @ B_obs.T)
                H_hat[m] = H_m

            R_pil = np.hstack(pilot_res_list)
            dof = max(1, R_pil.shape[1] - n_ul_taps * M)
            Sigma_raw = (R_pil @ R_pil.conj().T) / dof
            tr_mean = float(np.real(np.trace(Sigma_raw)) / M_R)
            Sigma_hat = 0.80 * Sigma_raw + 0.20 * max(tr_mean, 1e-3) * np.eye(M_R)
            eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
            eig_vals = np.maximum(eig_vals, 1e-4)
            W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            tot_sym_err = 0
            X_soft = X_pilot_tmpl.copy()

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_intra[m])[None, :]
                H_m = H_hat[m]
                H_w = W_whiten @ H_m
                Ym_pil_mod = H_m @ B_pilot_per_sym[m].T
                Y_data_w = W_whiten @ (Ym_td - Ym_pil_mod @ np.conj(A_mod))

                K_mat = H_w.conj().T @ H_w
                Gram_d = np.tensordot(K_mat, Cross_AD, axes=([0, 1], [0, 1])) + np.eye(N_data)
                z_lags = H_w.conj().T @ Y_data_w
                rhs_d = sum(AD_lags[i_t].conj().T @ z_lags[i_t] for i_t in range(n_ul_taps))

                G_inv = np.linalg.inv(Gram_d)
                x_hat_d = G_inv @ rhs_d
                post_var = np.real(np.diag(G_inv))
                gain_d = np.maximum(1.0 - post_var, 1e-3)
                x_est_unb = x_hat_d / gain_d
                eff_var = np.maximum(post_var / gain_d, 0.012)

                dec_idx = np.argmin(np.abs(x_est_unb[:, None] - const[None, :]) ** 2, axis=1)
                tot_sym_err += int(np.sum(dec_idx != sym_ul[:, m]))

                d2 = np.abs(x_est_unb[:, None] - const[None, :]) ** 2
                lw = -d2 / eff_var[:, None]
                lw -= np.max(lw, axis=1, keepdims=True)
                pr = np.exp(lw)
                pr /= np.sum(pr, axis=1, keepdims=True)
                X_soft[data_idx, m] = pr @ const

            # Reconstruct full UL frame across [-2..+6] lags cleanly!
            s_full_hat = mod_frame(X_soft)
            # Apply intra-symbol phase modulation per symbol
            th_frame = np.zeros(Ntot)
            for m in range(M):
                th_frame[m * Nsym : m * Nsym + Ncp] = theta_intra[m, 0]
                th_frame[m * Nsym + Ncp : (m + 1) * Nsym] = theta_intra[m]
            s_full_pad = np.pad(s_full_hat, (10, 10), mode="constant")
            Y_ul_recon = np.zeros((M_R, Ntot), dtype=complex)
            for m in range(M):
                sl = slice(m * Nsym, (m + 1) * Nsym)
                idx_sl = 10 + np.arange(m * Nsym, (m + 1) * Nsym)
                B_sl = np.column_stack([s_full_pad[idx_sl - l_p] for l_p in ul_tap_lags])  # (Nsym, 9)
                Y_ul_recon[:, sl] = (H_hat[m] @ B_sl.T) * np.exp(1j * th_frame[sl])[None, :]
            Y_ul_recon *= np.exp(-1j * phi_bs_est)[None, :]
            return tot_sym_err / (N_data * M), Y_ul_recon, Sigma_hat, X_soft

        def radar_glrt(Y_rad_res, phi_1x_est, r_dpss=0, compute_sinr=True):
            B_zero = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_1x_est[n_idx - max(l, 0)] - phi_1x_est[n_idx]))
                for l in fir_lags
            ])
            Y_clean = Y_rad_res - (Y_rad_res @ np.conj(B_zero)) @ np.linalg.pinv(B_zero.T @ np.conj(B_zero)) @ B_zero.T
            if r_dpss > 0:
                U_d = dpss_mat[:, :r_dpss]
                Yr_3d = Y_clean.reshape(M_R, M, Nsym)
                proj = np.einsum("rmn,mk->rkn", Yr_3d, U_d.conj())
                Y_clean = (Yr_3d - np.einsum("rkn,mk->rmn", proj, U_d)).reshape(M_R, Ntot)

            sinr_db = 0.0
            if compute_sinr:
                l0_t = int(np.floor(tau_tgt_ts))
                ep_t = tau_tgt_ts - l0_t
                dphi_t = (1.0 - ep_t) * phi_1x_est[n_idx - l0_t] + ep_t * phi_1x_est[n_idx - l0_t - 1] - phi_1x_est[n_idx]
                tmpl_t = eval_rc_atom(tau_tgt_ts, False) * np.exp(1j * dphi_t)
                norm_t2 = float(np.linalg.norm(tmpl_t) ** 2) * M_R
                sig_vec = a_tgt.conj() @ Y_clean
                dop_1x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * np.arange(Ntot) / Ntot)
                peak_p = float(np.abs(np.vdot(tmpl_t * dop_1x, sig_vec)) ** 2) / norm_t2
                bg_p = [
                    float(
                        np.abs(
                            np.vdot(
                                tmpl_t * np.exp(1j * 2 * np.pi * (nu_tgt_cpi + d_nu) * np.arange(Ntot) / Ntot),
                                sig_vec,
                            )
                        )
                        ** 2
                    )
                    / norm_t2
                    for d_nu in list(range(-18, -3)) + list(range(4, 19))
                ]
                sinr_db = 10.0 * np.log10(peak_p / (np.mean(bg_p) + 1e-15))

            bg_energy = float(np.mean(np.abs(Y_clean) ** 2)) * Ntot * M_R + 1e-12
            Y_beams = A_beams.conj() @ Y_clean
            cand_taus = np.linspace(8.0, 23.0, 31)
            T_cands = []
            for tc in cand_taus:
                l0c = int(np.floor(tc))
                epc = tc - l0c
                dph_c = (1.0 - epc) * phi_1x_est[n_idx - l0c] + epc * phi_1x_est[n_idx - l0c - 1] - phi_1x_est[n_idx]
                T_cands.append(np.conj(eval_rc_atom(tc, False) * np.exp(1j * dph_c)))
            T_cands = np.array(T_cands)
            TY_flat = (T_cands[:, None, :] * Y_beams[None, :, :]).reshape(31 * 16, Ntot)
            Z_all = TY_flat @ D_mat.T
            max_glrt = float(np.max(np.abs(Z_all) ** 2)) / bg_energy
            return sinr_db, max_glrt

        def run_arm(Y_frame, mode, is_h0=False):
            if mode == "HalfDuplex_UL_IntraPN":
                X_s = None
                for _ in range(3):
                    ser_hd, _, _, X_s = blind_ul_rx_with_intrapn(Y_hd_rx, np.zeros(Ntot), X_s)
                return ser_hd, 0.0, 0.0

            if mode == "Oracle_SampledBSLO":
                taus_o, _, _ = blind_nomp_rc_clutter(Y_frame, eval_rc_atom, K_max=11)
                B_stat = np.column_stack([x_dl_1x[n_idx - l] for l in [-2, -1, 0, 1]])
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                for it in range(4):
                    if it == 1:
                        taus_o = refine_taus_given_phi(Y_frame - Y_ul_hat, taus_o, phi_bs_1x, n_idx, eval_rc_atom)
                    B_o = []
                    for tk in taus_o:
                        l0 = int(np.floor(tk))
                        ep = tk - l0
                        dph = (1.0 - ep) * phi_bs_1x[n_idx - l0] + ep * phi_bs_1x[n_idx - l0 - 1] - phi_bs_1x[n_idx]
                        B_o.append(eval_rc_atom(tk, False) * np.exp(1j * dph))
                    B_tot = np.hstack([np.column_stack(B_o), B_stat])
                    C_hat = (np.linalg.lstsq(B_tot, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_hat @ B_tot.T
                    ser_o, Y_ul_hat, _, X_s = blind_ul_rx_with_intrapn(
                        Y_frame - Y_c_hat, phi_bs_1x[n_idx] - phi_bs_1x[L_lead], X_s
                    )
                sinr_o, glrt_o = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_bs_1x, r_dpss=0, compute_sinr=not is_h0)
                return ser_o, sinr_o, glrt_o

            if mode == "LinSIC_UL_IntraPN":
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                for _ in range(4):
                    C_hat = (Y_frame - Y_ul_hat) @ X_fir_pinv.T
                    Y_c_hat = C_hat @ X_fir.T
                    ser_l, Y_ul_hat, _, X_s = blind_ul_rx_with_intrapn(Y_frame - Y_c_hat, np.zeros(Ntot), X_s)
                sinr_l, glrt_l = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=1, compute_sinr=not is_h0)
                return ser_l, sinr_l, glrt_l

            if mode == "LiMasmoudi18_R3":
                theta_si = np.zeros(Ntot)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                sig2_p = max(sig2_bs_1x, 1e-8)
                ab_tri = np.zeros((2, Ntot))
                ab_tri[0, 1:] = -1.0 / sig2_p
                ab_tri[1, :] = 2.0 / sig2_p
                ab_tri[1, 0] = 1.0 / sig2_p + 1.0
                ab_tri[1, -1] = 1.0 / sig2_p
                C_0 = Y_frame @ X_fir_pinv.T
                Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1.0)
                for _ in range(4):
                    Y_obs = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                    C_hat = Y_obs @ X_fir_pinv.T
                    U_c = C_hat @ X_fir.T
                    if sig2_bs_1x > 0:
                        SU = Sigma_inv @ U_c
                        w_diag = np.real(np.sum(np.conj(U_c) * SU, axis=0))
                        for _ in range(2):
                            Z_cur = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                            grad = np.imag(np.sum(np.conj(SU) * Z_cur, axis=0))
                            l_th = np.zeros(Ntot)
                            l_th[:-1] += (theta_si[:-1] - theta_si[1:]) / sig2_p
                            l_th[1:] += (theta_si[1:] - theta_si[:-1]) / sig2_p
                            l_th[0] += theta_si[0]
                            ab_c = ab_tri.copy()
                            ab_c[1, :] += w_diag
                            theta_si += 0.8 * solveh_banded(ab_c, grad - l_th, lower=False)
                    Y_c_hat = U_c * np.exp(1j * theta_si)[None, :]
                    ser_lm, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_with_intrapn(Y_frame - Y_c_hat, -theta_si, X_s)
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))
                sinr_lm, glrt_lm = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=1, compute_sinr=not is_h0)
                return ser_lm, sinr_lm, glrt_lm

            if mode == "Keskin_Dom1_R3":
                taus_k, A_k, C_k0 = blind_nomp_rc_clutter(Y_frame, eval_rc_atom, K_max=11)
                B_stat = np.column_stack([x_dl_1x[n_idx - l] for l in [-2, -1, 0, 1]])
                valid_mask = taus_k >= 1.0
                dom_idx = int(np.where(valid_mask)[0][np.argmax(np.sum(np.abs(C_k0[:, valid_mask]) ** 2, axis=0))])
                delta_1 = np.zeros(M_len)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_k0 @ A_k.T) ** 2)), 1.0)
                for it in range(4):
                    phi_1 = np.cumsum(delta_1)
                    if it == 1:
                        taus_k = refine_taus_given_phi(Y_frame - Y_ul_hat, taus_k, phi_1, n_idx, eval_rc_atom)
                        A_k = np.column_stack([eval_rc_atom(t, False) for t in taus_k])
                    tau_dom = float(taus_k[dom_idx])
                    l_dom = int(np.floor(tau_dom))
                    ep_dom = tau_dom - l_dom
                    bw_dom = l_dom + 1
                    B_k = np.column_stack([
                        A_k[:, j_t]
                        * np.exp(
                            1j
                            * (
                                (1.0 - (tk - int(np.floor(tk)))) * phi_1[n_idx - int(np.floor(tk))]
                                + (tk - int(np.floor(tk))) * phi_1[n_idx - int(np.floor(tk)) - 1]
                                - phi_1[n_idx]
                            )
                        )
                        for j_t, tk in enumerate(taus_k)
                    ])
                    B_tot = np.hstack([B_k, B_stat])
                    C_tot = (np.linalg.lstsq(B_tot, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    C_hat = C_tot[:, : len(taus_k)]
                    Y_stat = C_tot[:, len(taus_k) :] @ B_stat.T
                    if sig2_bs_1x > 0:
                        others = [j_t for j_t in range(len(taus_k)) if j_t != dom_idx]
                        Y_other = Y_stat + C_hat[:, others] @ B_k[:, others].T
                        U_dom = C_hat[:, dom_idx : dom_idx + 1] * B_k[:, dom_idx][None, :]
                        Res_dom = (Y_frame - Y_ul_hat - Y_other) - U_dom
                        SU = Sigma_inv @ U_dom
                        w_dom = np.real(np.sum(np.conj(U_dom) * SU, axis=0))
                        g_dom = -np.imag(np.sum(np.conj(SU) * Res_dom, axis=0))
                        weights_r = np.array([1.0] * l_dom + [ep_dom])
                        ab1 = np.zeros((bw_dom, M_len))
                        ab1[-1, :] = 1.0 / sig2_bs_1x
                        rhs1 = -delta_1 / sig2_bs_1x
                        for r1 in range(bw_dom):
                            idx_m = n_idx - r1
                            rhs1[idx_m] += weights_r[r1] * g_dom
                            ab1[-1, idx_m] += (weights_r[r1] ** 2) * w_dom
                            for r2 in range(r1 + 1, bw_dom):
                                ab1[bw_dom - 1 - (r2 - r1), idx_m] += weights_r[r1] * weights_r[r2] * w_dom
                        delta_1 += 0.75 * solveh_banded(ab1, rhs1, lower=False)
                        delta_1[L_lead : L_lead + Ntot] -= np.mean(delta_1[L_lead : L_lead + Ntot])
                    phi_1 = np.cumsum(delta_1)
                    B_k = np.column_stack([
                        A_k[:, j_t]
                        * np.exp(
                            1j
                            * (
                                (1.0 - (tk - int(np.floor(tk)))) * phi_1[n_idx - int(np.floor(tk))]
                                + (tk - int(np.floor(tk))) * phi_1[n_idx - int(np.floor(tk)) - 1]
                                - phi_1[n_idx]
                            )
                        )
                        for j_t, tk in enumerate(taus_k)
                    ])
                    B_tot = np.hstack([B_k, B_stat])
                    C_tot = (np.linalg.lstsq(B_tot, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_tot @ B_tot.T
                    ser_k, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_with_intrapn(
                        Y_frame - Y_c_hat, phi_1[n_idx] - phi_1[L_lead], X_s
                    )
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.1 * np.eye(M_R))
                sinr_k, glrt_k = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_1, r_dpss=0, compute_sinr=not is_h0)
                return ser_k, sinr_k, glrt_k

            if mode == "Abl_IntTap_MultiLag":
                pre_lags = np.arange(-6, 0)
                pos_lags = np.arange(0, 31)
                L_max_i = 30
                delta_i = np.zeros(M_len)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                C_0 = Y_frame @ X_fir_pinv.T
                Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1.0)
                B_pre = np.column_stack([x_dl_1x[n_idx - l] for l in pre_lags])
                for _ in range(4):
                    phi_i = np.cumsum(delta_i)
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    C_pos = C_all[:, len(pre_lags) :]
                    if sig2_bs_1x > 0:
                        for _ in range(2):
                            phi_i = np.cumsum(delta_i)
                            S_lags = np.array([
                                x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                            ])
                            Comp = C_pos.T[:, :, None] * S_lags[:, None, :]
                            Y_c_cur = C_all[:, : len(pre_lags)] @ B_pre.T + np.sum(Comp, axis=0)
                            Res_c = (Y_frame - Y_ul_hat) - Y_c_cur
                            V = np.cumsum(Comp[1:][::-1], axis=0)[::-1]
                            V_2d = np.transpose(V, (1, 0, 2)).reshape(M_R, L_max_i * Ntot)
                            SV = np.transpose((Sigma_inv @ V_2d).reshape(M_R, L_max_i, Ntot), (1, 0, 2))
                            SRes = Sigma_inv @ Res_c
                            grad_r = -np.imag(np.sum(np.conj(V) * SRes[None, :, :], axis=1))
                            G_mat = np.einsum("rmn,smn->rsn", V.conj(), SV, optimize=True).real
                            ab = np.zeros((L_max_i, M_len))
                            ab[-1, :] = 1.0 / sig2_bs_1x
                            rhs = -delta_i / sig2_bs_1x
                            for r1 in range(L_max_i):
                                idx_m = n_idx - r1
                                rhs[idx_m] += grad_r[r1]
                                ab[-1, idx_m] += G_mat[r1, r1]
                                for d_off in range(1, L_max_i - r1):
                                    ab[L_max_i - 1 - d_off, idx_m] += G_mat[r1 + d_off, r1]
                            delta_i += 0.85 * solveh_banded(ab, rhs, lower=False)
                            delta_i[L_lead : L_lead + Ntot] -= np.mean(delta_i[L_lead : L_lead + Ntot])
                    phi_i = np.cumsum(delta_i)
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_all @ B_all.T
                    ser_i, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_with_intrapn(
                        Y_frame - Y_c_hat, phi_i[n_idx] - phi_i[L_lead], X_s
                    )
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))
                sinr_i, glrt_i = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_i, r_dpss=0, compute_sinr=not is_h0)
                return ser_i, sinr_i, glrt_i

            # Proposed: Blind Continuous-Delay RRC Clutter NOMP + Brownian-Bridge Multi-Lag Banded Solver + Gauge Fix
            taus_p, A_p, C_p0 = blind_nomp_rc_clutter(Y_frame, eval_rc_atom, K_max=11)
            B_stat = np.column_stack([x_dl_1x[n_idx - l] for l in [-2, -1, 0, 1]])
            delta_hat = np.zeros(M_len)
            Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
            X_s = None
            Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_p0 @ A_p.T) ** 2)), 1.0)

            for it in range(4):
                phi_h = np.cumsum(delta_hat)
                if it == 1:
                    taus_p = refine_taus_given_phi(Y_frame - Y_ul_hat, taus_p, phi_h, n_idx, eval_rc_atom)
                    A_p = np.column_stack([eval_rc_atom(t, False) for t in taus_p])

                K_sc = len(taus_p)
                L_bw = int(np.ceil(np.max(taus_p))) + 1
                W_bb = np.zeros((K_sc, L_bw))
                for k_s, tk in enumerate(taus_p):
                    l0 = int(np.floor(tk))
                    ep = tk - l0
                    if l0 > 0:
                        W_bb[k_s, :l0] = 1.0
                    if l0 < L_bw:
                        W_bb[k_s, l0] = ep

                B_dyn = np.column_stack([
                    A_p[:, k_s]
                    * np.exp(
                        1j
                        * (
                            (1.0 - (tk - int(np.floor(tk)))) * phi_h[n_idx - int(np.floor(tk))]
                            + (tk - int(np.floor(tk))) * phi_h[n_idx - int(np.floor(tk)) - 1]
                            - phi_h[n_idx]
                        )
                    )
                    for k_s, tk in enumerate(taus_p)
                ])
                B_tot = np.hstack([B_dyn, B_stat])
                C_tot = (np.linalg.lstsq(B_tot, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                C_dyn = C_tot[:, :K_sc]
                Y_stat = C_tot[:, K_sc:] @ B_stat.T

                if sig2_bs_1x > 0:
                    for _ in range(2):
                        phi_h = np.cumsum(delta_hat)
                        Comp = np.zeros((K_sc, M_R, Ntot), dtype=complex)
                        for k_s, tk in enumerate(taus_p):
                            l0 = int(np.floor(tk))
                            ep = tk - l0
                            dph = (1.0 - ep) * phi_h[n_idx - l0] + ep * phi_h[n_idx - l0 - 1] - phi_h[n_idx]
                            Comp[k_s] = C_dyn[:, k_s : k_s + 1] * (A_p[:, k_s] * np.exp(1j * dph))[None, :]
                        Y_c_cur = Y_stat + np.sum(Comp, axis=0)
                        Res_c = (Y_frame - Y_ul_hat) - Y_c_cur

                        V = np.tensordot(W_bb.T, Comp, axes=([1], [0]))
                        V_2d = np.transpose(V, (1, 0, 2)).reshape(M_R, L_bw * Ntot)
                        SV = np.transpose((Sigma_inv @ V_2d).reshape(M_R, L_bw, Ntot), (1, 0, 2))
                        SRes = Sigma_inv @ Res_c
                        grad_r = -np.imag(np.sum(np.conj(V) * SRes[None, :, :], axis=1))
                        G_mat = np.einsum("rmn,smn->rsn", V.conj(), SV, optimize=True).real

                        ab = np.zeros((L_bw, M_len))
                        ab[-1, :] = 1.0 / sig2_bs_1x
                        rhs = -delta_hat / sig2_bs_1x
                        for r1 in range(L_bw):
                            idx_m = n_idx - r1
                            rhs[idx_m] += grad_r[r1]
                            ab[-1, idx_m] += G_mat[r1, r1]
                            for d_off in range(1, L_bw - r1):
                                ab[L_bw - 1 - d_off, idx_m] += G_mat[r1 + d_off, r1]
                        delta_hat += 0.85 * solveh_banded(ab, rhs, lower=False)
                        delta_hat[L_lead : L_lead + Ntot] -= np.mean(delta_hat[L_lead : L_lead + Ntot])

                phi_h = np.cumsum(delta_hat)
                B_dyn = np.column_stack([
                    A_p[:, k_s]
                    * np.exp(
                        1j
                        * (
                            (1.0 - (tk - int(np.floor(tk)))) * phi_h[n_idx - int(np.floor(tk))]
                            + (tk - int(np.floor(tk))) * phi_h[n_idx - int(np.floor(tk)) - 1]
                            - phi_h[n_idx]
                        )
                    )
                    for k_s, tk in enumerate(taus_p)
                ])
                B_tot = np.hstack([B_dyn, B_stat])
                C_tot = (np.linalg.lstsq(B_tot, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                Y_c_hat = C_tot @ B_tot.T
                ser_p, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_with_intrapn(
                    Y_frame - Y_c_hat, phi_h[n_idx] - phi_h[L_lead], X_s
                )
                Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))

            sinr_p, glrt_p = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_h, r_dpss=0, compute_sinr=not is_h0)
            return ser_p, sinr_p, glrt_p

        for a in arms:
            s_1, snr_1, g_1 = run_arm(Y_rx_H1, a, is_h0=False)
            ser_d[a].append(s_1)
            if a != "HalfDuplex_UL_IntraPN":
                sinr_d[a].append(snr_1)
                h1_d[a].append(g_1)
                _, _, g_0 = run_arm(Y_rx_H0, a, is_h0=True)
                h0_d[a].append(g_0)

    print(
        f"\n=== VETO PROBE v2 [{waveform}] f3dB={f3db_bs/1e3:.0f}kHz | 3GPP RRC Frac-Delay (4x OSR) | "
        f"PA={pa_evm_dbc:.0f}dBc | ADC={adc_bits}b | ALL UL w/ IntraSym DCT-PN ==="
    )
    print(f"  {'HalfDuplex_UL_IntraPN':22s} | UL SER = {np.mean(ser_d['HalfDuplex_UL_IntraPN']):.5f}")
    for a in sinr_d:
        thr_90 = float(np.percentile(h0_d[a], 90))
        pd_10 = float(np.mean(np.array(h1_d[a]) > thr_90))
        thr_max = float(np.max(h0_d[a]))
        pd_max = float(np.mean(np.array(h1_d[a]) > thr_max))
        print(
            f"  {a:22s} | UL SER = {np.mean(ser_d[a]):.5f} | Tgt SINR = {np.mean(sinr_d[a]):+6.2f} dB "
            f"| Pd(Pfa=0.10)={pd_10:.2f} Pd(>maxH0)={pd_max:.2f}"
        )
    print(f"[Elapsed: {time.time() - t0:.1f}s]")


if __name__ == "__main__":
    run_veto_probe("AFDM", n_trials=6, f3db_bs=0.0, pa_evm_dbc=-100.0, adc_bits=16, seed=20261210)
    run_veto_probe("AFDM", n_trials=8, f3db_bs=30e3, pa_evm_dbc=-38.0, adc_bits=12, seed=20261210)
    run_veto_probe("OFDM", n_trials=8, f3db_bs=30e3, pa_evm_dbc=-38.0, adc_bits=12, seed=20261210)
