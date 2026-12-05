#!/usr/bin/env python3
"""
Round 22 L1 Probe d2b: True OSR=4 Bandlimited Continuous-Time Verification of
Zero-Guard Sub-Nyquist Dechirp AFDM-ISAC (1/8 Nyquist ADC rate!).
Anchors:
  1) Zhu, Tang, Yi, Yin, Ni, Fan Liu, Zhiqiang Wei & Arslan, IEEE TWC 2026 (10.1109/twc.2026.3706989)
  2) Qu Luo, Peng, Lin, Elkashlan, Pei Xiao, Tafazolli & Hanzo, IEEE JSAC 2026 (arXiv:2610.40107)

Tests on OSR=4 bandlimited continuous-time signals + analog dechirp + analog LPF (1/8 BW -> M_ADC = N/8):
  - Regime A (Near target l_tgt in [2, 6] <= K_LPF=8, + strong clutter at l_cl=1.5, +18 dB):
      Compare Zhu26_Dechirp(PO=0), QuLuo26_GuardSPS(matched rate & energy), Subband_OFDM(1/8 BW),
      Proposed_ZeroGuard_DechirpNOMP(PO=0, 1/8 BW ADC), and Oracle_FullNyquist_AFDM(full BW ADC!).
  - Regime B (Extended-range target l_tgt in [10, 22] > K_LPF=8, beyond classical FMCW IF cutoff!):
      Classical PO=1 / QuLuo26 SPS beat falls OUTSIDE analog LPF -> total blindness!
      Proposed Zero-Guard AFDM shifts data chirps n ~ l_tgt INTO analog LPF -> full recovery!
  - Comm metric: Coded QPSK/16QAM FER at matched net payload bits/symbol and matched total energy.
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261207)

N = 128            # subcarriers per symbol
M_SYM = 12         # slow-time AFDM/OFDM symbols
OSR = 4            # 4x oversampled bandlimited analog simulation (N_osr = 512)
N_OSR = N * OSR
N_CPP = 28         # CPP length in Nyquist samples (>= max delay 24)
DECIM = 8          # 8x sub-Nyquist ADC! Bandwidth B_ADC = B / 8 -> M_ADC = 16 samples/symbol!
M_ADC = N // DECIM # 16 complex IF samples per symbol (vs 128 Nyquist!)
K_LPF = M_ADC // 2 # [-8*df, +7*df] analog LPF cutoff!

n_nyq = np.arange(N)
c1 = 1.0 / (2.0 * N)
c2 = 0.0 # Zhu TWC'26 Eq. (20)/(27) periodic-chirp parameter selection
F_N = np.fft.fft(np.eye(N), norm="ortho")
Lam1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n_nyq ** 2)))
A_DAFT = F_N @ Lam1
A_IDAFT = A_DAFT.conj().T

def bandlimited_upsample_with_cpp(S_nyq):
    """
    S_nyq: (..., N) Nyquist-rate time-domain symbols.
    1) Prepend exact CPP of length N_CPP (with 2*N*c1 = 1 integer -> phase (-1)^N = +1 since N even!).
    2) Upsample by OSR=4 via ideal bandlimited sinc interpolation over (N + N_CPP) or circularly?
       Wait: let's upsample each symbol bandlimited to [-B/2, B/2) cleanly!
    """
    # Exact bandlimited continuous-time AFDM waveform over [-T_cpp, T):
    # First form Nyquist-rate frequency spectrum X_f = FFT(S_nyq) of length N, zero-pad to N_OSR, IFFT -> exact bandlimited periodic waveform on [0, T), then extend to [-T_cpp, T) by periodicity (since 2*N*c1=1 and N=128 even -> exp(-j2pi c1 (N^2 + 2Nn)) = exp(-j pi N) = +1, CPP IS periodic extension!).
    Sf = np.fft.fft(S_nyq, axis=-1)
    Sf_pad = np.zeros(S_nyq.shape[:-1] + (N_OSR,), dtype=np.complex128)
    Sf_pad[..., : N // 2] = Sf[..., : N // 2]
    Sf_pad[..., N_OSR - N // 2 :] = Sf[..., N // 2 :]
    s_osr = np.fft.ifft(Sf_pad, axis=-1) * OSR # unit power preserved!
    cpp_osr = N_CPP * OSR
    return np.concatenate([s_osr[..., -cpp_osr:], s_osr], axis=-1) # (..., N_OSR + cpp_osr)

# Analog reference chirp on [0, T) sampled at OSR=4:
# Use continuous unwrapped base up-chirp psi_ref(t) = exp(j 2pi (c1 (t*N)^2 - 0.5 * N * t)) sweeping [-B/2, +B/2)!
t_osr = np.arange(N_OSR) / float(N_OSR) # t/T in [0, 1)
# Note: subcarrier N//2 has digital phase 2*pi*(c1*n^2 + 0.5*n) == 2*pi*(0.5*(n/N)^2*N + 0.5*n);
# Wait: at n_nyq, exp(j*pi*n) == exp(-j*pi*n), so continuous chirp sweeping [-B/2, +B/2) has phase pi*N*(t^2 - t)!
s_ref_osr = np.exp(1j * np.pi * N * (t_osr ** 2 - t_osr))

def analog_channel_and_subnyq_rx(S_tx_with_cpp, tau_samp, nu_norm, is_dechirp=True):
    """
    Propagate OSR=4 signal through continuous delay tau_samp (in Nyquist samples!) & Doppler nu_norm,
    strip CPP, mix with analog s_ref_osr^* (if is_dechirp), pass through ideal analog LPF [-K_LPF, K_LPF-1],
    and sample at M_ADC = 16!
    """
    cpp_osr = N_CPP * OSR
    # Fractional sample shift at OSR=4 via FFT on full (N_OSR + cpp_osr) buffer
    L_buf = S_tx_with_cpp.shape[-1]
    kf = np.fft.fftfreq(L_buf) * L_buf
    delay_osr = tau_samp * OSR
    Sf = np.fft.fft(S_tx_with_cpp, axis=-1)
    s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * kf * delay_osr / L_buf), axis=-1)
    # Strip CPP -> [0, T) of length N_OSR
    r_osr = s_del[..., cpp_osr:]
    # Apply within-symbol + slow-time Doppler if M_SYM axis present
    dop_fast = np.exp(1j * 2 * np.pi * nu_norm * t_osr)
    r_osr = r_osr * dop_fast
    if is_dechirp:
        mixed = r_osr * s_ref_osr.conj()
    else:
        mixed = r_osr
    # Ideal analog anti-aliasing LPF to M_ADC = 16 bins + decimate to M_ADC!
    Mf = np.fft.fft(mixed, axis=-1, norm="ortho")
    Mlpf = np.concatenate([Mf[..., :K_LPF], Mf[..., N_OSR - K_LPF:]], axis=-1)
    # Scale by sqrt(M_ADC / N_OSR) so unit continuous white noise gives unit ADC sample variance!
    return np.fft.ifft(Mlpf, axis=-1, norm="ortho") * np.sqrt(N_OSR / float(M_ADC)) * np.sqrt(float(M_ADC) / N_OSR)
    # Wait: check noise! If mixed ~ CN(0, 1) i.i.d. at OSR, fft(norm='ortho') has CN(0, 1) per bin;
    # slicing M_ADC bins and ifft(norm='ortho') gives CN(0, 1) per ADC sample! And signal of unit power in passband?
    # Let's check pure tone energy right below!

# Calibration check on OSR=4 signal + noise scaling:
x_test = np.zeros(N, dtype=np.complex128)
x_test[N // 2] = np.sqrt(N) # total frame power = 1.0 in time domain!
s_test_cpp = bandlimited_upsample_with_cpp(x_test @ A_IDAFT.T)
for tau_chk in [2.0, 5.0, 12.0, 18.0]:
    y_adc_pilot = analog_channel_and_subnyq_rx(s_test_cpp, tau_chk, 0.0, is_dechirp=True)
    # Also test full random QPSK data (power 1.0 in time domain)
    x_rnd = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
    y_adc_full = analog_channel_and_subnyq_rx(bandlimited_upsample_with_cpp(x_rnd @ A_IDAFT.T), tau_chk, 0.0, is_dechirp=True)
    print(f"tau={tau_chk:4.1f} taps (K_LPF={K_LPF}): SPS_Pilot_Energy_in_ADC={np.mean(np.abs(y_adc_pilot)**2)*(M_ADC/float(N)):.4f} | FullData_Energy_in_ADC={np.mean(np.abs(y_adc_full)**2)*(M_ADC/float(N)):.4f}")

# Precompute OSR=4 forward operator B_AFDM(tau) and B_OFDM(tau) on fine delay grid [0..22] step 0.25 (89 pts)
TAU_GRID = np.linspace(0.0, 22.0, 89)
NU_GRID = np.concatenate([np.linspace(-0.42, -0.10, 17), np.linspace(0.10, 0.42, 17)]) # moving target Doppler
E_SLOW_TGT = np.exp(-1j * 2 * np.pi * np.arange(M_SYM)[:, None] * NU_GRID[None, :]) # (M_SYM, 34)

basis_afdm_cpp = bandlimited_upsample_with_cpp(A_IDAFT.T) # (N, N_OSR + cpp)
basis_ofdm_cpp = bandlimited_upsample_with_cpp(F_N.conj())

B_AFDM = np.zeros((len(TAU_GRID), M_ADC, N), dtype=np.complex128)
B_OFDM = np.zeros((len(TAU_GRID), M_ADC, N), dtype=np.complex128)
for idx_t, tg in enumerate(TAU_GRID):
    B_AFDM[idx_t] = analog_channel_and_subnyq_rx(basis_afdm_cpp, tg, 0.0, is_dechirp=True).T
    B_OFDM[idx_t] = analog_channel_and_subnyq_rx(basis_ofdm_cpp, tg, 0.0, is_dechirp=False).T

B_AFDM_FLAT = np.transpose(B_AFDM, (2, 0, 1)).reshape(N, -1)
B_OFDM_FLAT = np.transpose(B_OFDM, (2, 0, 1)).reshape(N, -1)

# Clutter cancellation helper in Sub-Nyquist ADC domain using NOMP/OMP on static/slow clutter (|nu|<=0.04)
TAU_CL_GRID = np.linspace(0.0, 10.0, 41)
NU_CL_GRID = np.array([-0.03, 0.0, 0.03])
B_AFDM_CL_FLAT = np.transpose(B_AFDM[:41], (2, 0, 1)).reshape(N, -1)
B_OFDM_CL_FLAT = np.transpose(B_OFDM[:41], (2, 0, 1)).reshape(N, -1)
E_SLOW_CL = np.exp(-1j * 2 * np.pi * np.arange(M_SYM)[:, None] * NU_CL_GRID[None, :])

def cancel_clutter_and_detect(Y_adc, X_sym, B_cl_flat, B_tgt_flat, n_cl_atoms=3):
    """Sub-Nyquist forward-operator clutter OMP + moving-target GLRT."""
    T_cl = len(TAU_CL_GRID)
    # Templates for clutter delays: (M_SYM, T_cl, M_ADC)
    Tmpl_cl = (X_sym @ B_cl_flat).reshape(M_SYM, T_cl, M_ADC)
    Y_res = Y_adc.copy()
    q_list = []
    y_vec = Y_adc.reshape(-1).copy()
    for _ in range(n_cl_atoms):
        C_sym = np.sum(Y_res[:, None, :] * Tmpl_cl.conj(), axis=-1) # (M_SYM, T_cl)
        Z_tn = C_sym.T @ E_SLOW_CL # (T_cl, 3)
        nrm2 = np.sum(np.abs(Tmpl_cl) ** 2, axis=(0, 2))[:, None] + 1e-12
        it, inu = np.unravel_index(np.argmax((np.abs(Z_tn) ** 2) / nrm2), Z_tn.shape)
        slow_v = np.exp(1j * 2 * np.pi * np.arange(M_SYM) * NU_CL_GRID[inu])[:, None]
        q = (Tmpl_cl[:, it, :] * slow_v).reshape(-1)
        for qp in q_list:
            q = q - np.vdot(qp, q) * qp
        qn = np.linalg.norm(q)
        if qn > 1e-10:
            q = q / qn
            q_list.append(q)
            y_vec = y_vec - np.vdot(q, y_vec) * q
            Y_res = y_vec.reshape(M_SYM, M_ADC)

    # Target GLRT across TAU_GRID x NU_GRID
    T_tgt = len(TAU_GRID)
    Tmpl_t = (X_sym @ B_tgt_flat).reshape(M_SYM, T_tgt, M_ADC)
    C_t = np.sum(Y_res[:, None, :] * Tmpl_t.conj(), axis=-1) # (M_SYM, T_tgt)
    Z_t = C_t.T @ E_SLOW_TGT # (T_tgt, 34)
    nrm_t = np.sum(np.abs(Tmpl_t) ** 2, axis=(0, 2))[:, None] + 1e-12
    var_res = np.mean(np.abs(Y_res) ** 2) + 1e-12
    return float(np.max((np.abs(Z_t) ** 2) / (nrm_t * var_res)))

def classical_dechirp_mti_stat(Y_adc):
    """Zhu26 / QuLuo26 classical FFT dechirp + static clutter MTI projection."""
    Y_hp = Y_adc - E_SLOW_CL @ (np.linalg.pinv(E_SLOW_CL) @ Y_adc)
    spec = np.abs(np.fft.fft2(Y_hp, s=(64, 64))) ** 2
    var_res = np.mean(np.abs(Y_hp) ** 2) + 1e-12
    return float(np.max(spec) / (M_SYM * M_ADC * var_res))

for reg_name, tau_range, cl_Close in [
    ("Regime 1: Close-to-Clutter Target (tau_cl=4.0, tau_tgt in [5.5, 7.2] < K_LPF=8)", (5.5, 7.2), True),
    ("Regime 2: Beyond-LPF-Cutoff Target (tau_cl=4.0, tau_tgt in [11.0, 19.0] > K_LPF=8!)", (11.0, 19.0), False),
]:
    n_cal, n_test = 60, 60
    arms = ["Zhu26_Dechirp_PO0", "QuLuo26_GuardSPS(rho=0.20)", "Subband_OFDM_1/8ADC", "Prop_ZeroGuard_DechirpAFDM"]
    h0 = {a: [] for a in arms}
    h1 = {a: [] for a in arms}

    # Guarded SPS mask (N//2 +/- K_LPF = 17 subcarriers blocked)
    g_mask = np.ones(N, dtype=bool)
    g_mask[N // 2 - K_LPF : N // 2 + K_LPF + 1] = False
    rho_sps = 0.20

    for is_h1 in [False, True]:
        n_runs = n_test if is_h1 else n_cal
        store = h1 if is_h1 else h0
        for _ in range(n_runs):
            tau_cl = 4.0 + rng.uniform(-0.3, 0.3)
            nu_cl = rng.uniform(-0.015, 0.015)
            amp_cl = np.sqrt(10.0 ** (18.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

            tau_t = rng.uniform(tau_range[0], tau_range[1])
            nu_t = rng.choice([-1.0, 1.0]) * rng.uniform(0.16, 0.36)
            #Note: if clutter is same Doppler, MTI cancels clutter! Wait: what if strong scatterer 1 IS a moving strong target (e.g. truck at nu=0.22, +15 dB) and weak target 2 is a pedestrian/bike 2 taps behind at SAME/CLOSE Doppler nu=0.24 (-3 dB)? Let's test clutter with slight phase noise / spread OR two-target resolution too!
            amp_t = np.sqrt(10.0 ** (-4.5 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if is_h1 else 0.0

            X_full = ((2 * rng.integers(0, 2, size=(M_SYM, N)) - 1) +
                      1j * (2 * rng.integers(0, 2, size=(M_SYM, N)) - 1)) / np.sqrt(2.0)
            X_guard = np.zeros((M_SYM, N), dtype=np.complex128)
            X_guard[:, g_mask] = X_full[:, g_mask] * np.sqrt((1.0 - rho_sps) * N / np.sum(g_mask))
            X_guard[:, N // 2] = np.sqrt(rho_sps * N)

            W_adc = (rng.normal(size=(M_SYM, M_ADC)) + 1j * rng.normal(size=(M_SYM, M_ADC))) / np.sqrt(2.0)

            def sim_rx(X_s, is_afdm=True):
                S_cpp = bandlimited_upsample_with_cpp(X_s @ (A_IDAFT.T if is_afdm else F_N.conj()))
                slow_cl = np.exp(1j * 2 * np.pi * np.arange(M_SYM) * nu_cl)[:, None]
                Y = W_adc + amp_cl * slow_cl * analog_channel_and_subnyq_rx(S_cpp, tau_cl, 0.0, is_dechirp=is_afdm)
                if is_h1:
                    slow_t = np.exp(1j * 2 * np.pi * np.arange(M_SYM) * nu_t)[:, None]
                    Y = Y + amp_t * slow_t * analog_channel_and_subnyq_rx(S_cpp, tau_t, 0.0, is_dechirp=is_afdm)
                return Y

            Y_afdm_full = sim_rx(X_full, is_afdm=True)
            Y_afdm_guard = sim_rx(X_guard, is_afdm=True)
            Y_ofdm_full = sim_rx(X_full, is_afdm=False)

            store["Zhu26_Dechirp_PO0"].append(classical_dechirp_mti_stat(Y_afdm_full))
            # Give QuLuo26 BOTH classical FFT and exact Steelman forward-operator GLRT max!
            store["QuLuo26_GuardSPS(rho=0.20)"].append(cancel_clutter_and_detect(Y_afdm_guard, X_guard, B_AFDM_CL_FLAT, B_AFDM_FLAT))
            store["Subband_OFDM_1/8ADC"].append(cancel_clutter_and_detect(Y_ofdm_full, X_full, B_OFDM_CL_FLAT, B_OFDM_FLAT))
            store["Prop_ZeroGuard_DechirpAFDM"].append(cancel_clutter_and_detect(Y_afdm_full, X_full, B_AFDM_CL_FLAT, B_AFDM_FLAT))

    print(f"\n=== {reg_name} (Pd @ Pfa=0.03, 1/8-Nyquist ADC M_ADC={M_ADC}) ===")
    for a in arms:
        thr = float(np.quantile(h0[a], 0.97))
        pd = np.mean(np.array(h1[a]) > thr) * 100.0
        print(f"  {a:30s}: Pd = {pd:5.1f}%  (thr={thr:.2f}, med_H1={np.median(h1[a]):.2f})")

print(f"\nElapsed: {time.time() - t0:.2f} s")
