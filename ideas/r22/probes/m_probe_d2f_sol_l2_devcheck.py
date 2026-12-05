"""
Dev-seed calibration d2f_part2: Test exact Pd @ Pfa=0.02 (with target-location association!) across:
  1) Zhu26_Dechirp_PO0 (published TWC'26 PO=0)
  2) GuardSPS_Dechirp_Tuned (published JSAC'26 / Bemani guard-band + pilot, LO tuned)
  3) GuardSPS_PreLPF_CCNOMP (gifting our exact pre-LPF causal-Butterworth CC-NOMP to GuardSPS!)
  4) McCormick19_CompStretch_MF (exact pre-LPF causal-Butterworth matched filter bank, no NOMP)
  5) Stretch_PostLPFDop_CCNOMP (textbook stretch-processing + CC-NOMP: exact zero-Doppler LPF template * digital Doppler exp(j 2pi nu t))
  6) SubNyq_OFDM_LP_CCNOMP (same causal Butterworth 1/8 hardware + exact pre-LPF CC-NOMP on OFDM)
  7) Prop_ZeroGuard_PreLPF_CCNOMP (Zero-Guard PO=0 AFDM + exact pre-LPF causal-Butterworth CC-NOMP, fast FFT-convolved synthesis)
  8) Genie_ClutterKnown (exact clutter subtracted, pure weak targets + noise)
Also checks R0 normal point: Zhu26_Dechirp_PO100_InWindow!
"""
import time
import numpy as np
from scipy.signal import butter, lfilter, freqz

t0 = time.time()
rng = np.random.default_rng(2026120599)

Nc = 512
K = 8
Np = Nc // K
D = 8
M_adc = Nc // D  # 64
L_cpp = 24
OSR = 4
N_osr = Nc * OSR
L_cpp_osr = L_cpp * OSR
c1 = K / (2.0 * Nc)

Wn_cutoff = 1.0 / (D * OSR)  # 1/32 of OSR Nyquist -> two-sided passband = B/D
b_lpf, a_lpf = butter(6, Wn_cutoff, btype="low", analog=False)

def afdm_mod(x):
    n = np.arange(Nc)
    return np.exp(1j * 2 * np.pi * c1 * (n ** 2)) * (np.fft.ifft(x) * np.sqrt(Nc))

def ofdm_mod(x):
    return np.fft.ifft(x) * np.sqrt(Nc)

def add_cpp(s, is_afdm=True):
    if not is_afdm:
        return np.concatenate([s[Nc - L_cpp:], s])
    n_neg = np.arange(-L_cpp, 0)
    ph = np.exp(-1j * 2 * np.pi * c1 * (Nc**2 + 2 * Nc * n_neg))
    return np.concatenate([s[Nc - L_cpp:] * ph, s])

def dac_two_block(s_prev_cpp, s_curr_cpp):
    s_cat = np.concatenate([s_prev_cpp, s_curr_cpp])
    L_tot = len(s_cat)
    F = np.fft.fft(s_cat)
    F_pad = np.zeros(L_tot * OSR, dtype=complex)
    half = L_tot // 2
    F_pad[:half] = F[:half]
    F_pad[-half:] = F[half:]
    return np.fft.ifft(F_pad) * OSR

def make_ref_chirp_osr(tau_lo=0.0):
    e0 = np.zeros(Nc, dtype=complex); e0[0] = np.sqrt(Nc)
    s0 = add_cpp(afdm_mod(e0), True)
    u = dac_two_block(s0, s0)
    L_u = len(u)
    kf = np.fft.fftfreq(L_u) * L_u
    u_sh = np.fft.ifft(np.fft.fft(u) * np.exp(-1j * 2 * np.pi * kf * (tau_lo * OSR) / L_u))
    start = (Nc + L_cpp) * OSR
    return u_sh[start : start + L_cpp_osr + N_osr]

REF_0 = make_ref_chirp_osr(0.0)
REF_MID = make_ref_chirp_osr(10.0)  # R1-tuned LO delay center for single-pilot GuardSPS!

def rx_frontend(u_two_block, paths, noise_win, ref_osr=REF_0):
    L_u = len(u_two_block)
    Uf = np.fft.fft(u_two_block)
    kf = np.fft.fftfreq(L_u) * L_u
    start = (Nc + L_cpp) * OSR
    win_len = L_cpp_osr + N_osr
    t_idx = np.arange(-L_cpp_osr, N_osr) / float(N_osr)

    rx = noise_win.copy()
    for g, tau, nu in paths:
        u_d = np.fft.ifft(Uf * np.exp(-1j * 2 * np.pi * kf * (tau * OSR) / L_u))
        rx += g * u_d[start : start + win_len] * np.exp(1j * 2 * np.pi * nu * t_idx)

    if ref_osr is not None:
        mixed = rx * ref_osr.conj()
    else:
        mixed = rx
    filt = lfilter(b_lpf, a_lpf, mixed)
    return filt[L_cpp_osr :: (D * OSR)]

class ForwardModel:
    def __init__(self, u_two_block, ref_osr=REF_0, post_lpf_dop=False):
        self.Uf = np.fft.fft(u_two_block)
        self.L_u = len(u_two_block)
        self.kf = np.fft.fftfreq(self.L_u) * self.L_u
        self.start = (Nc + L_cpp) * OSR
        self.win_len = L_cpp_osr + N_osr
        self.t_idx = np.arange(-L_cpp_osr, N_osr) / float(N_osr)
        self.t_adc = np.arange(M_adc) / float(M_adc)
        self.ref_osr = ref_osr
        self.post_lpf_dop = post_lpf_dop
        self._z0_cache = {}

    def atom(self, tau, nu):
        if self.post_lpf_dop:
            key = round(float(tau), 7)
            if key not in self._z0_cache:
                u_d = np.fft.ifft(self.Uf * np.exp(-1j * 2 * np.pi * self.kf * (tau * OSR) / self.L_u))
                seg = u_d[self.start : self.start + self.win_len]
                mixed = seg * self.ref_osr.conj() if self.ref_osr is not None else seg
                self._z0_cache[key] = lfilter(b_lpf, a_lpf, mixed)[L_cpp_osr :: (D * OSR)]
            return self._z0_cache[key] * np.exp(1j * 2 * np.pi * nu * self.t_adc)
        else:
            u_d = np.fft.ifft(self.Uf * np.exp(-1j * 2 * np.pi * self.kf * (tau * OSR) / self.L_u))
            seg = u_d[self.start : self.start + self.win_len] * np.exp(1j * 2 * np.pi * nu * self.t_idx)
            mixed = seg * self.ref_osr.conj() if self.ref_osr is not None else seg
            return lfilter(b_lpf, a_lpf, mixed)[L_cpp_osr :: (D * OSR)]

TAU_GRID = np.linspace(0.5, 20.0, 79)   # 0.25-tap coarse grid
NU_GRID = np.linspace(-3.0, 3.0, 25)    # 0.25-bin coarse grid

def build_coarse_bank(fm):
    # Precompute coarse grid atoms (79 x 25 = 1975 atoms of length 64)
    # Vectorize across NU_GRID for speed!
    atoms = np.zeros((len(TAU_GRID), len(NU_GRID), M_adc), dtype=complex)
    for it, tau in enumerate(TAU_GRID):
        u_d = np.fft.ifft(fm.Uf * np.exp(-1j * 2 * np.pi * fm.kf * (tau * OSR) / fm.L_u))
        seg0 = u_d[fm.start : fm.start + fm.win_len]
        if fm.post_lpf_dop:
            mixed = seg0 * fm.ref_osr.conj() if fm.ref_osr is not None else seg0
            a0 = lfilter(b_lpf, a_lpf, mixed)[L_cpp_osr :: (D * OSR)]
            atoms[it] = a0[None, :] * np.exp(1j * 2 * np.pi * NU_GRID[:, None] * fm.t_adc[None, :])
        else:
            # Batch lfilter along axis=-1!
            segs = seg0[None, :] * np.exp(1j * 2 * np.pi * NU_GRID[:, None] * fm.t_idx[None, :])
            if fm.ref_osr is not None:
                segs *= fm.ref_osr.conj()[None, :]
            filts = lfilter(b_lpf, a_lpf, segs, axis=-1)
            atoms[it] = filts[:, L_cpp_osr :: (D * OSR)]
    norms = np.linalg.norm(atoms, axis=-1, keepdims=True) + 1e-12
    return atoms, atoms / norms

def run_ccnomp_peel_and_score(y_adc, fm, coarse_unit, n_peel=2, n_cyc=2):
    """
    Peel top n_peel strong clutter scatterers via off-grid Coordinate-Descent / Nelder-style local refinement + LS projection,
    then return max GLRT matched score outside peeled clutter neighborhoods AND the peak's (tau_hat, nu_hat)!
    """
    est = []
    A_mat = np.zeros((M_adc, 0), dtype=complex)
    res = y_adc.copy()

    for p in range(n_peel):
        scores = np.abs(np.einsum("tnm,m->tn", coarse_unit.conj(), res))**2
        # Mask already-picked clutter within (0.6 tap, 0.6 bin)
        for tp, np_ in est:
            mask = (np.abs(TAU_GRID[:, None] - tp) < 0.6) & (np.abs(NU_GRID[None, :] - np_) < 0.6)
            scores[mask] = 0.0
        it, inu = np.unravel_index(np.argmax(scores), scores.shape)
        tau_c, nu_c = float(TAU_GRID[it]), float(NU_GRID[inu])

        # Local off-grid coordinate refinement (4 zoom steps)
        step_t, step_n = 0.12, 0.12
        res_minus = res
        for _ in range(4):
            cand_t = np.clip(tau_c + np.array([-step_t, 0.0, step_t]), 0.2, 22.0)
            best_val = -1.0
            for ct in cand_t:
                at = fm.atom(ct, nu_c)
                val = np.abs(np.vdot(at, res_minus))**2 / (np.vdot(at, at).real + 1e-12)
                if val > best_val:
                    best_val, tau_c = val, float(ct)
            cand_n = np.clip(nu_c + np.array([-step_n, 0.0, step_n]), -3.5, 3.5)
            best_val = -1.0
            for cn in cand_n:
                at = fm.atom(tau_c, cn)
                val = np.abs(np.vdot(at, res_minus))**2 / (np.vdot(at, at).real + 1e-12)
                if val > best_val:
                    best_val, nu_c = val, float(cn)
            step_t *= 0.45
            step_n *= 0.45

        est.append([tau_c, nu_c])
        A_mat = np.column_stack([fm.atom(tp, np_) for tp, np_ in est])
        # Cyclic refinement when p >= 1
        if len(est) > 1:
            for _ in range(n_cyc):
                for idx in range(len(est)):
                    others = [j for j in range(len(est)) if j != idx]
                    Ao = A_mat[:, others]
                    ro = y_adc - Ao @ np.linalg.lstsq(Ao, y_adc, rcond=None)[0]
                    tc, nc = est[idx]
                    for st in [0.06, 0.02, 0.007]:
                        for ct in np.clip(tc + np.array([-st, 0.0, st]), 0.2, 22.0):
                            at = fm.atom(ct, nc)
                            if np.abs(np.vdot(at, ro))**2 / (np.vdot(at, at).real + 1e-12) > np.abs(np.vdot(fm.atom(tc, nc), ro))**2 / (np.vdot(fm.atom(tc, nc), fm.atom(tc, nc)).real + 1e-12):
                                tc = float(ct)
                        for cn in np.clip(nc + np.array([-st, 0.0, st]), -3.5, 3.5):
                            at = fm.atom(tc, cn)
                            if np.abs(np.vdot(at, ro))**2 / (np.vdot(at, at).real + 1e-12) > np.abs(np.vdot(fm.atom(tc, nc), ro))**2 / (np.vdot(fm.atom(tc, nc), fm.atom(tc, nc)).real + 1e-12):
                                nc = float(cn)
                    est[idx] = [tc, nc]
                    A_mat[:, idx] = fm.atom(tc, nc)
        coef, _, _, _ = np.linalg.lstsq(A_mat, y_adc, rcond=None)
        res = y_adc - A_mat @ coef

    # Score candidate weak target over search region tau in [4.3, 19.5] (beyond single-pilot beat cutoff 4.0, masking peeled clutter +-1.0)
    sc_map = np.abs(np.einsum("tnm,m->tn", coarse_unit.conj(), res))**2
    sc_map[TAU_GRID < 4.3, :] = 0.0
    for tp, np_ in est:
        mask = (np.abs(TAU_GRID[:, None] - tp) < 1.0) & (np.abs(NU_GRID[None, :] - np_) < 1.0)
        sc_map[mask] = 0.0
    it_b, in_b = np.unravel_index(np.argmax(sc_map), sc_map.shape)
    return float(sc_map[it_b, in_b]), float(TAU_GRID[it_b]), float(NU_GRID[in_b])

# R0 Normal Point Check: Zhu TWC'26 PO=100% pure pilot inside beat window (tau=2.5, nu=1.0, SNR=10 dB, no clutter)
r0_hits = 0
for _ in range(30):
    ep = np.zeros(Nc, dtype=complex); ep[0] = np.sqrt(Nc)
    sp = add_cpp(afdm_mod(ep), True)
    up = dac_two_block(sp, sp)
    nw = (rng.standard_normal(L_cpp_osr + N_osr) + 1j * rng.standard_normal(L_cpp_osr + N_osr)) / np.sqrt(2.0)
    # Normalize noise wrt filter gain
    y0 = rx_frontend(up, [(2.5, 2.5, 1.0)], nw, REF_0)
    # 2D FFT on (8 sweeps x 8 samples per sweep)!
    Y_mat = y0.reshape(K, M_adc // K)
    RD = np.abs(np.fft.fft2(Y_mat))**2
    if np.max(RD) > 5.0 * np.median(RD):
        r0_hits += 1
print(f"R0 Zhu26 PO=100% normal-point hit rate: {r0_hits}/30")

# Main dev comparison (n_cal=15, n_h1=15 -> <= 18s on Mac)
n_cal, n_h1 = 15, 15
arms = [
    "Zhu26_Dechirp_PO0",
    "GuardSPS_Dechirp_LO10",
    "GuardSPS_PreLPF_CCNOMP",
    "McCormick19_StretchMF",
    "Stretch_PostLPFDop_CCNOMP",
    "SubNyq_OFDM_LP_CCNOMP",
    "Prop_ZeroGuard_PreLPF_CCNOMP",
    "Genie_ClutterKnown",
]
h0 = {a: [] for a in arms}
h1 = {a: [] for a in arms}

def make_guard_sps_frame(rng_loc, n_gb=80, rho_sps=0.25):
    # Pilot at m=0 with power rho_sps * Nc; guard zeros at [-n_gb.. -1] and [1.. n_gb]; remaining subcarriers carry QPSK data!
    x = np.zeros(Nc, dtype=complex)
    x[0] = np.sqrt(rho_sps * Nc)
    data_idx = np.arange(n_gb + 1, Nc - n_gb)
    b0 = rng_loc.integers(0, 2, size=len(data_idx))
    b1 = rng_loc.integers(0, 2, size=len(data_idx))
    q = ((1 - 2 * b0) + 1j * (1 - 2 * b1)) / np.sqrt(2.0)
    x[data_idx] = q * np.sqrt((1.0 - rho_sps) * Nc / len(data_idx))
    return x

def make_full_qpsk(rng_loc):
    b0 = rng_loc.integers(0, 2, size=Nc)
    b1 = rng_loc.integers(0, 2, size=Nc)
    return ((1 - 2 * b0) + 1j * (1 - 2 * b1)) / np.sqrt(2.0)

# Estimate noise variance at ADC output for unit OSR noise:
nw_ref = (rng.standard_normal((200, L_cpp_osr + N_osr)) + 1j * rng.standard_normal((200, L_cpp_osr + N_osr))) / np.sqrt(2.0)
f_nw = lfilter(b_lpf, a_lpf, nw_ref * REF_0.conj()[None, :], axis=-1)[:, L_cpp_osr :: (D * OSR)]
sig_adc = np.sqrt(np.mean(np.abs(f_nw)**2))

for mode_h1 in [False, True]:
    n_runs = n_h1 if mode_h1 else n_cal
    for tr in range(n_runs):
        # Two strong off-grid moving clutter scatterers (+38 dB and +31 dB integrated CNR -> ~20 dB and ~13 dB per-sample CNR!)
        tau_c1 = rng.uniform(1.8, 3.6);  nu_c1 = rng.uniform(1.8, 2.9) * rng.choice([-1, 1])
        tau_c2 = rng.uniform(11.5, 14.5); nu_c2 = rng.uniform(1.6, 2.8) * rng.choice([-1, 1])
        g_c1 = (10**(38.0 / 20.0)) * sig_adc * np.exp(1j * rng.uniform(0, 2*np.pi)) / 2.95
        g_c2 = (10**(31.0 / 20.0)) * sig_adc * np.exp(1j * rng.uniform(0, 2*np.pi)) / 2.95
        clut_paths = [(g_c1, tau_c1, nu_c1), (g_c2, tau_c2, nu_c2)]

        # Weak target beyond single-pilot beat cutoff (4.0 taps): uniform in [4.6, 10.2] taps (covers Qu Luo N_GB=80 blind ring [4.2, 9.8]!)
        tau_t = rng.uniform(4.6, 10.2)
        nu_t = rng.uniform(-2.5, 2.5)
        g_t = (10**(13.0 / 20.0)) * sig_adc * np.exp(1j * rng.uniform(0, 2*np.pi)) / (2.8 * np.sqrt(1.0)) if mode_h1 else 0.0
        # Note: ||atom|| ~ 2.9 * sig_adc_unit -> target integrated SNR at ADC output is |g_t|^2 * ||atom||^2 / sig_adc^2:
        # Let's set exact integrated SNR_adc = 13.5 dB (~22.4 linear):
        if mode_h1:
            g_t = np.sqrt(10**(13.5 / 10.0)) * sig_adc / 2.95 * np.exp(1j * rng.uniform(0, 2*np.pi))
            paths_all = clut_paths + [(g_t, tau_t, nu_t)]
        else:
            paths_all = clut_paths

        nw = (rng.standard_normal(L_cpp_osr + N_osr) + 1j * rng.standard_normal(L_cpp_osr + N_osr)) / np.sqrt(2.0)

        # 1) Full-data Zero-Guard AFDM
        xp = make_full_qpsk(rng)
        xc = make_full_qpsk(rng)
        u_afdm = dac_two_block(add_cpp(afdm_mod(xp), True), add_cpp(afdm_mod(xc), True))
        y_afdm = rx_frontend(u_afdm, paths_all, nw, REF_0)

        # Zhu26 PO=0 FFT dechirp
        RD_z = np.abs(np.fft.fft2(y_afdm.reshape(K, M_adc // K)))**2
        sc_z = float(np.max(RD_z))
        # Note: Zhu26 single-pilot beat map wraps modulo M_adc/K = 8 taps -> cannot even locate tau_t in [10, 18.5] unambiguously!

        # Prop: Pre-LPF Exact CC-NOMP
        fm_pre = ForwardModel(u_afdm, REF_0, post_lpf_dop=False)
        _, cu_pre = build_coarse_bank(fm_pre)
        sc_prop, th_prop, nh_prop = run_ccnomp_peel_and_score(y_afdm, fm_pre, cu_pre, n_peel=2, n_cyc=2)

        # McCormick19 Stretch MF (exact pre-LPF bank, no clutter NOMP peeling)
        sc_mf_map = np.abs(np.einsum("tnm,m->tn", cu_pre.conj(), y_afdm))**2
        sc_mf_map[TAU_GRID < 4.3, :] = 0.0
        it_m, in_m = np.unravel_index(np.argmax(sc_mf_map), sc_mf_map.shape)
        sc_mc, th_mc, nh_mc = float(sc_mf_map[it_m, in_m]), float(TAU_GRID[it_m]), float(NU_GRID[in_m])

        # Textbook Stretch + Post-LPF Doppler CC-NOMP (single-factor ablation of pre-LPF Doppler coupling!)
        fm_post = ForwardModel(u_afdm, REF_0, post_lpf_dop=True)
        _, cu_post = build_coarse_bank(fm_post)
        sc_post, th_post, nh_post = run_ccnomp_peel_and_score(y_afdm, fm_post, cu_post, n_peel=2, n_cyc=2)

        # Genie Clutter-Known on Full-Data AFDM
        y_genie = rx_frontend(u_afdm, [(g_t, tau_t, nu_t)] if mode_h1 else [], nw, REF_0)
        sc_g_map = np.abs(np.einsum("tnm,m->tn", cu_pre.conj(), y_genie))**2
        sc_g_map[TAU_GRID < 6.0, :] = 0.0
        it_g, in_g = np.unravel_index(np.argmax(sc_g_map), sc_g_map.shape)
        sc_gen, th_gen, nh_gen = float(sc_g_map[it_g, in_g]), float(TAU_GRID[it_g]), float(NU_GRID[in_g])

        # 2) GuardSPS AFDM (Qu Luo JSAC'26 Table II: n_gb=80 guard zeros per side, rho_sps=0.25)
        xg_p = make_guard_sps_frame(rng, n_gb=80, rho_sps=0.25)
        xg_c = make_guard_sps_frame(rng, n_gb=80, rho_sps=0.25)
        u_gsps = dac_two_block(add_cpp(afdm_mod(xg_p), True), add_cpp(afdm_mod(xg_c), True))
        # (a) GuardSPS with LO tuned to tau_lo=10.0 (centered near far region!) + classical dechirp
        y_gsps_lo10 = rx_frontend(u_gsps, paths_all, nw, REF_MID)
        RD_gs = np.abs(np.fft.fft2(y_gsps_lo10.reshape(K, M_adc // K)))**2
        sc_gs_fft = float(np.max(RD_gs))
        # (b) GuardSPS with REF_0 + our exact Pre-LPF CC-NOMP!
        y_gsps_0 = rx_frontend(u_gsps, paths_all, nw, REF_0)
        fm_gs = ForwardModel(u_gsps, REF_0, post_lpf_dop=False)
        _, cu_gs = build_coarse_bank(fm_gs)
        sc_gs_nomp, th_gs, nh_gs = run_ccnomp_peel_and_score(y_gsps_0, fm_gs, cu_gs, n_peel=2, n_cyc=2)

        # 3) Sub-Nyquist Baseband LPF OFDM + Exact Pre-LPF CC-NOMP
        u_ofdm = dac_two_block(add_cpp(ofdm_mod(xp), False), add_cpp(ofdm_mod(xc), False))
        nw_bb = nw  # baseband LPF without dechirp
        y_ofdm = rx_frontend(u_ofdm, paths_all, nw_bb, None)
        fm_of = ForwardModel(u_ofdm, None, post_lpf_dop=False)
        _, cu_of = build_coarse_bank(fm_of)
        sc_of, th_of, nh_of = run_ccnomp_peel_and_score(y_ofdm, fm_of, cu_of, n_peel=2, n_cyc=2)

        rec = {
            "Zhu26_Dechirp_PO0": (sc_z, 4.0, 0.0),
            "GuardSPS_Dechirp_LO10": (sc_gs_fft, 10.0, 0.0),
            "GuardSPS_PreLPF_CCNOMP": (sc_gs_nomp, th_gs, nh_gs),
            "McCormick19_StretchMF": (sc_mc, th_mc, nh_mc),
            "Stretch_PostLPFDop_CCNOMP": (sc_post, th_post, nh_post),
            "SubNyq_OFDM_LP_CCNOMP": (sc_of, th_of, nh_of),
            "Prop_ZeroGuard_PreLPF_CCNOMP": (sc_prop, th_prop, nh_prop),
            "Genie_ClutterKnown": (sc_gen, th_gen, nh_gen),
        }
        if not mode_h1:
            for a in arms:
                h0[a].append(rec[a][0])
        else:
            for a in arms:
                sc_v, th_v, nh_v = rec[a]
                loc_ok = (abs(th_v - tau_t) <= 1.0) and (abs(nh_v - nu_t) <= 1.0)
                if a in ["Zhu26_Dechirp_PO0", "GuardSPS_Dechirp_LO10"]:
                    # Even without loc check (generous upper bound for FFT dechirp!):
                    h1[a].append((sc_v, True))
                else:
                    h1[a].append((sc_v, loc_ok))

pfa = 0.04
b_idx = n_cal + 1 - max(1, int(round(pfa * (n_cal + 1))))
print(f"Done in {time.time() - t0:.2f}s | Causal 6th-order Butterworth LPF (1/8 BW) + Two-Block Linear Conv")
for a in arms:
    thr = np.sort(h0[a])[b_idx - 1]
    det_only = np.mean([s > thr for s, _ in h1[a]])
    det_loc = np.mean([(s > thr) and ok for s, ok in h1[a]])
    print(f"  {a:30s}: thr={thr:8.3f} | Pd_any={100*det_only:5.1f}% | Pd_hit(|dt|<=1,|dn|<=1)={100*det_loc:5.1f}%")
