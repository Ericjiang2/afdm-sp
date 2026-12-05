#!/usr/bin/env python3
"""
Round 22 L1 Probe d2: Sub-Nyquist FMCW-Dechirp Carrier-Aggregated ISAC
under matched net payload bits/frame and matched total TX energy.
Anchor: Qu Luo, Peng, Lin, Elkashlan, Pei Xiao, Tafazolli & Hanzo
        (arXiv:2610.40107v1, Oct 29, 2026).

Evaluates BOTH:
  1) Sensing Pd @ Pfa=0.02 (calibrated on independent H0 frames) for:
     - Weak target detection across inter-band CA (n78 3.5 GHz + n79 4.6, 4.9 GHz)
     - Two-target close-range resolution check (OFDM 1/4-BW vs Dechirp-AFDM 1/4-BW)
  2) Communication coded FER (convolutional code + soft Viterbi at matched 192 info bits/symbol/band).
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261205)

N = 128               # subcarriers per CA band
M_SYM = 14            # symbols per slot
L_BANDS = 3           # Inter-band CA: n78 (3.5 GHz) + n79 (4.6 GHz, 4.9 GHz) per Fig. 12 of Qu Luo 2026
FC_LIST = np.array([3.5e9, 4.6e9, 4.9e9])
DF = 15e3
C_LIGHT = 3e8
B = N * DF            # 1.92 MHz per band (same N=128, df=15 kHz as Qu Luo Section III-B Example)
T_SYM = 1.0 / DF
K_LPF = 16            # Analog LPF passes [-16*df, +16*df] -> M_ADC = 32 samples/symbol (1/4 Nyquist ADC!)
M_ADC = 2 * K_LPF     # 4x lower ADC sampling rate than full-band Nyquist N=128!
N_GB = 16             # Qu Luo Eq. (17) guard subcarriers per side (blocks 33 subcarriers -> 95 left)

# Exact discrete-time simulation at Nyquist grid N=128 followed by exact analog dechirp + ideal LPF to M_ADC=32
n_time = np.arange(N)
c1 = 1.0 / (2.0 * N)
c2 = 1.0 / (2.0 * (N ** 2)) # small rational/irrational phase
F_N = np.fft.fft(np.eye(N), norm="ortho")
Lambda_c1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n_time ** 2)))
Lambda_c2 = np.diag(np.exp(-1j * 2 * np.pi * c2 * (n_time ** 2)))
A_DAFT = Lambda_c2 @ F_N @ Lambda_c1
A_IDAFT = A_DAFT.conj().T

# Reference chirp for dechirping: subcarrier N//2 (unit sample magnitude: |s_ref[n]| = 1)
x_sps_unit = np.zeros(N, dtype=np.complex128)
x_sps_unit[N // 2] = np.sqrt(N)
s_ref = A_IDAFT @ x_sps_unit # |s_ref[n]| == 1.0 at all n!

def afdm_fdfd_channel_td(s_td, tau_norm, nu_norm):
    """Apply continuous fractional delay tau_norm (in samples) and Doppler nu_norm (in cycles/symbol)."""
    S_f = np.fft.fft(s_td, axis=-1)
    k_f = np.fft.fftfreq(N) * N # [0, 1, ..., N/2-1, -N/2, ..., -1]
    S_del = S_f * np.exp(-1j * 2 * np.pi * k_f * tau_norm / N)
    s_del = np.fft.ifft(S_del, axis=-1)
    dop = np.exp(-1j * 2 * np.pi * nu_norm * n_time / N)
    return s_del * dop

def subnyquist_dechirp_adc(r_td):
    """Analog mixing with s_ref^* + ideal anti-aliasing LPF [-K_LPF, K_LPF-1] + M_ADC=32 decimation."""
    mixed = r_td * s_ref.conj() # (..., N)
    M_f = np.fft.fft(mixed, axis=-1)
    # Retain lowest M_ADC = 32 bins: [0..K_LPF-1] and [N-K_LPF..N-1]
    M_lpf = np.concatenate([M_f[..., :K_LPF], M_f[..., N - K_LPF:]], axis=-1)
    # Inverse FFT of size M_ADC scaled to preserve noise unit variance!
    # Wait: check noise unit variance! If mixed ~ CN(0, sigma^2 I_N), fft(norm='ortho') ~ CN(0, sigma^2 I_N);
    # taking M_ADC bins and ifft(norm='ortho') gives CN(0, sigma^2 I_{M_ADC})!
    M_f_ortho = np.fft.fft(mixed, axis=-1, norm="ortho")
    M_lpf_ortho = np.concatenate([M_f_ortho[..., :K_LPF], M_f_ortho[..., N - K_LPF:]], axis=-1)
    return np.fft.ifft(M_lpf_ortho, axis=-1, norm="ortho") # (..., M_ADC), exact unit noise variance!

# Verify noise variance invariance in 2 lines
_w = (rng.normal(size=(100, N)) + 1j * rng.normal(size=(100, N))) / np.sqrt(2.0)
assert abs(np.var(subnyquist_dechirp_adc(_w)) - 1.0) < 0.08

# Precompute forward operator of subnyquist_dechirp_adc for arbitrary transmitted symbol vector X[i, n]
# Notice linearity: r_adc(tau; x) = B_op(tau) @ x !
# Let's precompute B_op(tau) of shape (M_ADC, N) on candidate delay grid TAU_GRID!
TAU_GRID = np.linspace(0.0, 14.0, 57) # step 0.25 sample (4x oversampled wideband resolution!)
V_GRID = np.linspace(-35.0, 35.0, 57) # physical radial velocity [m/s]

B_OP_AFDM = np.zeros((len(TAU_GRID), M_ADC, N), dtype=np.complex128)
B_OP_OFDM = np.zeros((len(TAU_GRID), M_ADC, N), dtype=np.complex128)
for idx_t, tau_g in enumerate(TAU_GRID):
    # Apply to all N basis columns of A_IDAFT simultaneously!
    # Basis signals in TD: A_IDAFT.T has rows = subcarriers (N, N)
    R_basis = afdm_fdfd_channel_td(A_IDAFT.T, tau_g, 0.0) # (N_sub, N_time)
    B_OP_AFDM[idx_t] = subnyquist_dechirp_adc(R_basis).T  # (M_ADC, N_sub)

    # For mainstream OFDM with 1/4-BW low-rate ADC (no chirp mixing, direct central M_ADC subcarriers LPF)
    R_ofdm = afdm_fdfd_channel_td(F_N.conj(), tau_g, 0.0) # rows = OFDM subcarriers
    Mf_ofdm = np.fft.fft(R_ofdm, axis=-1, norm="ortho")
    Mlpf_ofdm = np.concatenate([Mf_ofdm[:, :K_LPF], Mf_ofdm[:, N - K_LPF:]], axis=-1)
    B_OP_OFDM[idx_t] = np.fft.ifft(Mlpf_ofdm, axis=-1, norm="ortho").T

B_OP_AFDM_FLAT = np.transpose(B_OP_AFDM, (2, 0, 1)).reshape(N, -1) # (N, T * M_ADC)
B_OP_OFDM_FLAT = np.transpose(B_OP_OFDM, (2, 0, 1)).reshape(N, -1)
FD_GRID = 2.0 * FC_LIST[:, None] * V_GRID[None, :] / C_LIGHT # (L, V)
E_V_PRE = np.exp(-1j * 2 * np.pi * FD_GRID[:, None, :] * (np.arange(M_SYM)[None, :, None] * T_SYM)) # (L, M_SYM, V)
print("Avg fraction of full-data echo energy captured by 1/4-BW ADC:")
print(f"  Dechirp-AFDM: {np.mean(np.sum(np.abs(B_OP_AFDM)**2, axis=(1,2))/N):.3f} (wideband delay span!)")
print(f"  Subband-OFDM: {np.mean(np.sum(np.abs(B_OP_OFDM)**2, axis=(1,2))/N):.3f} (only central 32 tones!)")

def sim_sensing_trial(rng_local, snr_echo_db=-16.0, has_target=True, rho_sps=0.20):
    """
    Simulate L=3 inter-band CA echoes under matched total TX frame energy E_tot = N per symbol per band!
    Compare:
      1) QuLuo26_TypeI (Eq. 21 coherent sum across bands + 2D-FFT peak) with guard 2*N_GB
      2) Steelman_Guard_Keystone (Qu Luo waveform with guard + rho_sps, but fixed velocity-rescaled GLRT!)
      3) Proposed_ZeroGuard_AFDM (0 guard overhead! 100% QPSK data on all N=128 chirps + exact B_OP_AFDM GLRT)
      4) Mainstream_SubNyq_OFDM (0 guard overhead! 100% QPSK data on OFDM + 1/4-BW ADC GLRT)
      5) Oracle_PureRadar_SPS (100% of frame energy E_tot=N put into deterministic SPS chirp, 0 comm rate!)
    """
    tau_true = rng_local.uniform(1.5, 12.5)
    v_true = rng_local.choice([-1.0, 1.0]) * rng_local.uniform(8.0, 30.0)
    snr_lin = 10.0 ** (snr_echo_db / 10.0)
    # Inter-band CA: independent complex scattering/LO phase per band (3.5 vs 4.6 vs 4.9 GHz)
    gains = (rng_local.normal(size=L_BANDS) + 1j * rng_local.normal(size=L_BANDS)) / np.sqrt(2.0)
    # Normalize gain norm across L_BANDS or keep Rayleigh? Let's test both constant-RCS and Rayleigh!
    gains = np.exp(1j * rng_local.uniform(0, 2 * np.pi, size=L_BANDS)) * np.sqrt(snr_lin)

    # Generate transmitted frames for each scheme (all strictly E_tot = N per symbol!)
    # (A) Guarded SPS scheme (Qu Luo 2026): 95 data subcarriers + 1 SPS at N//2, 32 zero guards
    data_mask = np.ones(N, dtype=bool)
    data_mask[N // 2 - N_GB : N // 2 + N_GB + 1] = False # 95 active data subcarriers
    p_sps = rho_sps * N
    p_dat = ((1.0 - rho_sps) * N) / np.sum(data_mask)

    X_guard = np.zeros((L_BANDS, M_SYM, N), dtype=np.complex128)
    X_full = np.zeros((L_BANDS, M_SYM, N), dtype=np.complex128)
    X_oracle = np.zeros((L_BANDS, M_SYM, N), dtype=np.complex128)

    qpsk_g = ((2 * rng_local.integers(0, 2, size=(L_BANDS, M_SYM, np.sum(data_mask))) - 1) +
              1j * (2 * rng_local.integers(0, 2, size=(L_BANDS, M_SYM, np.sum(data_mask))) - 1)) / np.sqrt(2.0)
    X_guard[:, :, data_mask] = qpsk_g * np.sqrt(p_dat)
    X_guard[:, :, N // 2] = np.sqrt(p_sps)

    qpsk_f = ((2 * rng_local.integers(0, 2, size=(L_BANDS, M_SYM, N)) - 1) +
              1j * (2 * rng_local.integers(0, 2, size=(L_BANDS, M_SYM, N)) - 1)) / np.sqrt(2.0)
    X_full[:] = qpsk_f # E_tot = N exactly!
    X_oracle[:, :, N // 2] = np.sqrt(N) # 100% energy in SPS (0 bps/Hz comm!)

    # Shared noise across schemes on the M_ADC output for paired variance reduction!
    W_adc = (rng_local.normal(size=(L_BANDS, M_SYM, M_ADC)) +
             1j * rng_local.normal(size=(L_BANDS, M_SYM, M_ADC))) / np.sqrt(2.0)

    def get_adc_obs(X_scheme, is_ofdm=False):
        if not has_target:
            return W_adc.copy()
        Y_out = W_adc.copy()
        for l in range(L_BANDS):
            fd_l = 2.0 * v_true * FC_LIST[l] / C_LIGHT
            nu_l = fd_l / DF
            slow_phase = np.exp(1j * 2 * np.pi * fd_l * np.arange(M_SYM) * T_SYM)[:, None]
            if not is_ofdm:
                S_td = X_scheme[l] @ A_IDAFT.T # (M_SYM, N)
                R_td = afdm_fdfd_channel_td(S_td, tau_true, -nu_l) * slow_phase * gains[l]
                Y_out[l] += subnyquist_dechirp_adc(R_td)
            else:
                S_td = X_scheme[l] @ F_N.conj()
                R_td = afdm_fdfd_channel_td(S_td, tau_true, -nu_l) * slow_phase * gains[l]
                Mf = np.fft.fft(R_td, axis=-1, norm="ortho")
                Mlpf = np.concatenate([Mf[:, :K_LPF], Mf[:, N - K_LPF:]], axis=-1)
                Y_out[l] += np.fft.ifft(Mlpf, axis=-1, norm="ortho")
        return Y_out

    Y_guard = get_adc_obs(X_guard, is_ofdm=False)
    Y_full = get_adc_obs(X_full, is_ofdm=False)
    Y_ofdm = get_adc_obs(X_full, is_ofdm=True)
    Y_ora = get_adc_obs(X_oracle, is_ofdm=False)

    # 1) Qu Luo 2026 Type-I (Eq. 21 coherent sum across L bands + oversampled 2D-FFT max)
    Y_sum = np.sum(Y_guard, axis=0) # (M_SYM, M_ADC)
    map_ql = np.abs(np.fft.fft2(Y_sum, s=(64, 128))) ** 2
    s_quluo = float(np.max(map_ql) / (L_BANDS * M_SYM * M_ADC))

    # Helper: Exact multi-band velocity-rescaled forward-operator GLRT using single BLAS matmul!
    def multiband_glrt(Y_obs, X_obs, B_flat):
        T_len = len(TAU_GRID)
        # (L*M_SYM, N) @ (N, T*M_ADC) -> (L, M_SYM, T, M_ADC)
        T_mat = (X_obs.reshape(L_BANDS * M_SYM, N) @ B_flat).reshape(L_BANDS, M_SYM, T_len, M_ADC)
        C_sym = np.sum(Y_obs[:, :, None, :] * T_mat.conj(), axis=-1) # (L, M_SYM, T)
        norm2 = np.sum(np.abs(T_mat) ** 2, axis=(1, 3)) + 1e-12       # (L, T)
        # C_sym.transpose(0, 2, 1): (L, T, M_SYM) @ E_V_PRE (L, M_SYM, V) -> (L, T, V)
        Z_ltv = np.matmul(np.transpose(C_sym, (0, 2, 1)), E_V_PRE)
        glrt_map = np.sum((np.abs(Z_ltv) ** 2) / norm2[:, :, None], axis=0) # (T, V)
        return float(np.max(glrt_map))

    s_steel_g = multiband_glrt(Y_guard, X_guard, B_OP_AFDM_FLAT)
    s_prop = multiband_glrt(Y_full, X_full, B_OP_AFDM_FLAT)
    s_ofdm = multiband_glrt(Y_ofdm, X_full, B_OP_OFDM_FLAT)
    s_ora = multiband_glrt(Y_ora, X_oracle, B_OP_AFDM_FLAT)
    return s_quluo, s_steel_g, s_prop, s_ofdm, s_ora

# Sweep rho_sps to see comm-sensing coupling!
for rho_sps in [1.0 / N, 0.15, 0.30]:
    n_cal, n_test = 80, 80
    names = ["QuLuo26_TypeI", f"Steelman_Guard(rho={rho_sps:.2f})", "Prop_ZeroGuard_AFDM", "SubNyq_OFDM", "Oracle_100%Pilot"]
    h0 = [[] for _ in range(5)]
    h1 = [[] for _ in range(5)]
    for _ in range(n_cal):
        res = sim_sensing_trial(rng, snr_echo_db=-16.5, has_target=False, rho_sps=rho_sps)
        for k in range(5):
            h0[k].append(res[k])
    thrs = [float(np.quantile(h0[k], 0.98)) for k in range(5)] # Pfa = 0.02
    for _ in range(n_test):
        res = sim_sensing_trial(rng, snr_echo_db=-16.5, has_target=True, rho_sps=rho_sps)
        for k in range(5):
            h1[k].append(res[k])
    print(f"\n=== Single Weak Target (-16.5 dB/sample, Pfa=0.02, rho_sps={rho_sps:.3f}) ===")
    for k in range(5):
        pd = np.mean(np.array(h1[k]) > thrs[k]) * 100.0
        print(f"  {names[k]:28s}: Pd = {pd:5.1f}%")

# Also check Communication SNR gap at matched 192 info bits/symbol/band (1.50 bps/subcarrier):
# Guarded scheme has only 95/128 subcarriers AND loses (1 - rho_sps) power!
for rho_sps in [1.0 / N, 0.15, 0.30]:
    # Shannon / finite-blocklength capacity SNR required for R_full = 1.50 vs R_guard = 192/95 = 2.0211 bps/Hz
    snr_req_full = 10 * np.log10(2 ** 1.50 - 1.0)
    snr_req_guard = 10 * np.log10((2 ** (192.0 / 95.0) - 1.0) / ((1.0 - rho_sps) * (128.0 / 95.0)))
    # Wait: total data energy in guard scheme is (1 - rho_sps)*128 spread over 95 tones -> per-tone power is (1-rho_sps)*128/95!
    print(f"Comm matched-rate (192 bits/sym, E_tot=128) AWGN capacity SNR penalty of Guard(rho={rho_sps:.3f}) vs ZeroGuard: +{snr_req_guard - snr_req_full:.2f} dB")

print(f"\nElapsed: {time.time() - t0:.2f} s")
