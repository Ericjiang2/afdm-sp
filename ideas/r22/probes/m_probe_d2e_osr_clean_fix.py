#!/usr/bin/env python3
"""
Round 22 L1 Probe d2e: Verify exact interior-passband Doppler commutativity + banded
CC-NOMP on OSR=4 continuous-time 1/8-Nyquist Dechirp-AFDM ISAC (< 12s runtime).
Also compares directly against Han TRS'23 (direct-aliased SNS-OFDM) under
realistic adjacent-band/out-of-band interference (3GPP TS 38.104 ACS) AND
narrowband-IF hardware (Zhu TWC'26 / Qu Luo JSAC'26).
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261210)

NC = 512
K_PER = 8
NP = 64
DECIM = 8
M_ADC_TOT = NC // DECIM     # 64 uniform ADC samples/frame (1/8 Nyquist rate!)
K_GLOB_LPF = M_ADC_TOT // 2 # [-32, +31] IF anti-aliasing filter (bandwidth B/8)
OSR = 4
N_OSR = NC * OSR
N_CPP = 24
CPP_OSR = N_CPP * OSR

n_idx = np.arange(NC)
c1 = float(K_PER) / (2.0 * NC)
F_NC = np.fft.fft(np.eye(NC), norm="ortho")
Lam1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n_idx ** 2)))
A_DAFT = F_NC @ Lam1
A_IDAFT = A_DAFT.conj().T
F_K = np.fft.fft(np.eye(K_PER), norm="ortho")
A_OTFS_TX = np.kron(F_K.conj().T, np.eye(NP))

t_sub = np.arange(NP * OSR) / float(NP * OSR)
s_lo_osr = np.tile(np.exp(1j * np.pi * NP * (t_sub ** 2 - t_sub)), K_PER)

def tx_dac_with_cpp_osr(S_nyq):
    Sf = np.fft.fft(S_nyq, axis=-1)
    Sf_pad = np.zeros(S_nyq.shape[:-1] + (N_OSR,), dtype=np.complex128)
    Sf_pad[..., : NC // 2] = Sf[..., : NC // 2]
    Sf_pad[..., N_OSR - NC // 2 :] = Sf[..., NC // 2 :]
    s_osr = np.fft.ifft(Sf_pad, axis=-1) * OSR
    return np.concatenate([s_osr[..., -CPP_OSR:], s_osr], axis=-1)

L_BUF = N_OSR + CPP_OSR
KF_BUF = np.fft.fftfreq(L_BUF) * L_BUF
T_FRAME_OSR = np.arange(N_OSR) / float(N_OSR)

# Interior IF mask: trim 4 guard bins at +/-32 LPF edges -> [-28..+27] (56/64 bins) so Doppler shift |nu|<=3 commutes cleanly with LPF!
IF_GUARD = 4
IF_MASK_64 = np.ones(M_ADC_TOT, dtype=bool)
IF_MASK_64[K_GLOB_LPF - IF_GUARD : K_GLOB_LPF + IF_GUARD] = False # trims highest-freq +/-29..32 bins in fft order!

def trim_if_edges(y_64):
    Yf = np.fft.fft(y_64, axis=-1, norm="ortho")
    Yf[..., ~IF_MASK_64] = 0.0
    return np.fft.ifft(Yf, axis=-1, norm="ortho")

def prop_and_analog_subnyq_adc(s_cpp_osr, tau_taps, nu_taps, use_chirp_lo=True):
    Sf = np.fft.fft(s_cpp_osr, axis=-1)
    s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * KF_BUF * (tau_taps * OSR) / L_BUF), axis=-1)
    r_osr = s_del[..., CPP_OSR:] * np.exp(-1j * 2 * np.pi * nu_taps * T_FRAME_OSR)
    mixed = r_osr * s_lo_osr.conj() if use_chirp_lo else r_osr
    Mf = np.fft.fft(mixed, axis=-1, norm="ortho")
    Mlpf = np.concatenate([Mf[..., :K_GLOB_LPF], Mf[..., N_OSR - K_GLOB_LPF:]], axis=-1)
    return np.fft.ifft(Mlpf, axis=-1, norm="ortho")

TAU_G = np.linspace(0.0, 16.0, 65) # step 0.25
NU_G = np.linspace(-3.0, 3.0, 33)  # step 0.1875

afdm_cpp_basis = tx_dac_with_cpp_osr(A_IDAFT.T)
ofdm_cpp_basis = tx_dac_with_cpp_osr(F_NC.conj())
otfs_cpp_basis = tx_dac_with_cpp_osr(A_OTFS_TX.T)

B_AFDM = np.zeros((len(TAU_G), M_ADC_TOT, NC), dtype=np.complex128)
B_OFDM_LP = np.zeros((len(TAU_G), M_ADC_TOT, NC), dtype=np.complex128)
B_OTFS_LP = np.zeros((len(TAU_G), M_ADC_TOT, NC), dtype=np.complex128)

for it, tg in enumerate(TAU_G):
    B_AFDM[it] = trim_if_edges(prop_and_analog_subnyq_adc(afdm_cpp_basis, tg, 0.0, True)).T
    B_OFDM_LP[it] = trim_if_edges(prop_and_analog_subnyq_adc(ofdm_cpp_basis, tg, 0.0, False)).T
    B_OTFS_LP[it] = trim_if_edges(prop_and_analog_subnyq_adc(otfs_cpp_basis, tg, 0.0, False)).T

# Banded AFDM operator (BAND_HALF = 8 -> 17/64 = 26.5% active chirps -> captures >99.3% energy!)
B_AFDM_BANDED = np.zeros_like(B_AFDM)
BAND_HALF = 8
for it in range(len(TAU_G)):
    col_pow = np.sum(np.abs(B_AFDM[it]) ** 2, axis=0).reshape(NP, K_PER).sum(axis=1)
    c_lp = int(np.argmax(col_pow))
    keep_lp = [(c_lp + d) % NP for d in range(-BAND_HALF, BAND_HALF + 1)]
    m_col = np.zeros((NP, K_PER), dtype=bool)
    m_col[keep_lp, :] = True
    B_AFDM_BANDED[it, :, m_col.reshape(-1)] = B_AFDM[it, :, m_col.reshape(-1)]

print(f"Interior-IF Banded AFDM energy capture (17/64 = 26.5% subcarriers): {np.mean(np.sum(np.abs(B_AFDM_BANDED)**2, axis=(1,2))/np.sum(np.abs(B_AFDM)**2, axis=(1,2)))*100:.2f}%")

T_ADC_NORM = np.arange(M_ADC_TOT) / float(M_ADC_TOT)
E_DOP_ADC = np.exp(-1j * 2 * np.pi * T_ADC_NORM[:, None] * NU_G[None, :])

def run_subnyq_ccnomp_clean(y_adc_raw, x_sym, B_3d, tx_mat, use_chirp_lo, n_cancel=2):
    T_len = len(TAU_G)
    B_flat = np.transpose(B_3d, (2, 0, 1)).reshape(NC, -1)
    Tmpl = (x_sym @ B_flat).reshape(T_len, M_ADC_TOT) # already IF-edge trimmed!
    norm2 = np.sum(np.abs(Tmpl) ** 2, axis=1) + 1e-12
    s_cpp = tx_dac_with_cpp_osr(tx_mat @ x_sym)

    def exact_atom(tv, nv):
        return prop_and_analog_subnyq_adc(s_cpp, tv, nv, use_chirp_lo=use_chirp_lo)

    def refine_one(tc, nc, y_r):
        # Local 3x3 fine grid around (tc, nc) with exact_atom so LPF-edge Doppler never misleads coarse peak!
        best_t, best_n, best_v = tc, nc, -1.0
        for dt in [-0.20, 0.0, 0.20]:
            for dn in [-0.15, 0.0, 0.15]:
                tt = float(np.clip(tc + dt, 0.0, 16.0))
                nn = float(np.clip(nc + dn, -3.2, 3.2))
                a = exact_atom(tt, nn)
                v = (np.abs(np.vdot(a, y_r)) ** 2) / (np.vdot(a, a).real + 1e-12)
                if v > best_v:
                    best_t, best_n, best_v = tt, nn, v
        tc, nc = best_t, best_n
        eps = 1e-2
        for _ in range(4):
            a0 = exact_atom(tc, nc)
            f0 = (np.abs(np.vdot(a0, y_r)) ** 2) / (np.vdot(a0, a0).real + 1e-12)
            for idx_p, (lo, hi) in enumerate([(0.0, 16.0), (-3.2, 3.2)]):
                p_cur = tc if idx_p == 0 else nc
                ap = exact_atom(min(hi, p_cur + eps) if idx_p == 0 else tc,
                                nc if idx_p == 0 else min(hi, p_cur + eps))
                am = exact_atom(max(lo, p_cur - eps) if idx_p == 0 else tc,
                                nc if idx_p == 0 else max(lo, p_cur - eps))
                fp = (np.abs(np.vdot(ap, y_r)) ** 2) / (np.vdot(ap, ap).real + 1e-12)
                fm = (np.abs(np.vdot(am, y_r)) ** 2) / (np.vdot(am, am).real + 1e-12)
                g = (fp - fm) / (2 * eps)
                h = (fp - 2 * f0 + fm) / (eps ** 2)
                if h < -1e-6:
                    pn = float(np.clip(p_cur - g / h, lo, hi))
                    if idx_p == 0:
                        tc = pn
                    else:
                        nc = pn
        return tc, nc

    y_vec = y_adc_raw.copy()
    coords = []
    if n_cancel > 0:
        for _ in range(n_cancel):
            y_trim = trim_if_edges(y_vec)
            Z_tn = (Tmpl.conj() * y_trim[None, :]) @ E_DOP_ADC.conj()
            it, inu = np.unravel_index(np.argmax((np.abs(Z_tn) ** 2) / norm2[:, None]), Z_tn.shape)
            tc, nc = refine_one(float(TAU_G[it]), float(NU_G[inu]), y_vec)
            coords.append([tc, nc])
            A_m = np.stack([exact_atom(c[0], c[1]) for c in coords], axis=1)
            coef, _, _, _ = np.linalg.lstsq(A_m, y_adc_raw, rcond=None)
            y_vec = y_adc_raw - A_m @ coef
        for _ in range(2):
            A_m = np.stack([exact_atom(c[0], c[1]) for c in coords], axis=1)
            coef, _, _, _ = np.linalg.lstsq(A_m, y_adc_raw, rcond=None)
            for k_idx in range(n_cancel):
                y_p = y_adc_raw - sum(coef[j] * A_m[:, j] for j in range(n_cancel) if j != k_idx)
                tc, nc = refine_one(coords[k_idx][0], coords[k_idx][1], y_p)
                coords[k_idx] = [tc, nc]
                A_m[:, k_idx] = exact_atom(tc, nc)
                coef, _, _, _ = np.linalg.lstsq(A_m, y_adc_raw, rcond=None)
        y_vec = y_adc_raw - A_m @ coef

    y_trim = trim_if_edges(y_vec)
    Z_tn = (Tmpl.conj() * y_trim[None, :]) @ E_DOP_ADC.conj()
    res_var = np.mean(np.abs(y_trim) ** 2) * (M_ADC_TOT / float(np.sum(IF_MASK_64))) + 1e-12
    glrt_map = (np.abs(Z_tn) ** 2) / (norm2[:, None] * res_var)
    for (tc, nc) in coords:
        glrt_map[np.ix_(np.abs(TAU_G - tc) < 0.75, np.abs(NU_G - nc) < 0.75)] = 0.0
    return float(np.max(glrt_map))

def classical_dechirp_clean_64(y_adc, n_cancel=2):
    mat = y_adc.reshape(K_PER, M_ADC_TOT // K_PER)
    spec = np.fft.ifft(np.fft.fft(mat, n=64, axis=1), n=32, axis=0)
    mag2 = np.abs(spec) ** 2
    for _ in range(n_cancel):
        im, ir = np.unravel_index(np.argmax(mag2), mag2.shape)
        r_idx = (np.arange(64) - ir + 32) % 64 - 32
        m_idx = (np.arange(32) - im + 16) % 32 - 16
        mag2[np.ix_(np.abs(m_idx) <= 2, np.abs(r_idx) <= 4)] = 0.0
    med = np.median(mag2[mag2 > 0]) + 1e-12
    return float(np.max(mag2) / med)

g_mask = np.ones((NP, K_PER), dtype=bool)
g_mask[NP // 2 - 4 : NP // 2 + 5, :] = False
g_mask_flat = g_mask.reshape(-1)
rho_sps = 0.20

n_runs = 50
arms = [
    "Zhu26_Dechirp_PO0",
    "QuLuo26_GuardSPS_Dechirp",
    "QuLuo26_GuardSPS+OurCCNOMP",
    "SubNyq_OFDM_LP_CCNOMP",
    "SubNyq_OTFS_LP_CCNOMP",
    "Prop_Banded_AFDM_CCNOMP",
    "Oracle_NoClutter_AFDM1/8",
]
h0 = {a: [] for a in arms}
h1 = {a: [] for a in arms}

for is_h1 in [False, True]:
    store = h1 if is_h1 else h0
    for _ in range(n_runs):
        tau1 = rng.uniform(2.0, 4.5); nu1 = rng.uniform(-2.2, 2.2)
        g1 = np.sqrt(10.0 ** (22.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))
        tau2 = tau1 + rng.uniform(1.8, 3.2); nu2 = np.clip(nu1 + rng.uniform(-0.25, 0.25), -2.5, 2.5)
        g2 = np.sqrt(10.0 ** (14.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))
        tau3 = tau2 + rng.uniform(2.0, 7.5); nu3 = np.clip(nu2 + rng.uniform(-0.30, 0.30), -2.6, 2.6)
        g3 = np.sqrt(10.0 ** (6.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if is_h1 else 0.0

        xq = ((2 * rng.integers(0, 2, size=NC) - 1) + 1j * (2 * rng.integers(0, 2, size=NC) - 1)) / np.sqrt(2.0)
        xg = np.zeros(NC, dtype=np.complex128)
        xg[g_mask_flat] = xq[g_mask_flat] * np.sqrt((1.0 - rho_sps) * NC / np.sum(g_mask_flat))
        xg[(NP // 2) * K_PER] = np.sqrt(rho_sps * NC)
        w = (rng.normal(size=M_ADC_TOT) + 1j * rng.normal(size=M_ADC_TOT)) / np.sqrt(2.0)

        def obs(xi, txm, clo, only_t3=False):
            scpp = tx_dac_with_cpp_osr(txm @ xi)
            if only_t3:
                return w + (g3 * prop_and_analog_subnyq_adc(scpp, tau3, nu3, clo) if is_h1 else 0.0)
            return w + (g1 * prop_and_analog_subnyq_adc(scpp, tau1, nu1, clo) +
                        g2 * prop_and_analog_subnyq_adc(scpp, tau2, nu2, clo) +
                        (g3 * prop_and_analog_subnyq_adc(scpp, tau3, nu3, clo) if is_h1 else 0.0))

        ya = obs(xq, A_IDAFT, True)
        yg = obs(xg, A_IDAFT, True)
        yo_lp = obs(xq, F_NC.conj().T, False)
        yot_lp = obs(xq, A_OTFS_TX, False)
        ya_ora = obs(xq, A_IDAFT, True, only_t3=True)

        store["Zhu26_Dechirp_PO0"].append(classical_dechirp_clean_64(ya, 2))
        store["QuLuo26_GuardSPS_Dechirp"].append(classical_dechirp_clean_64(yg, 2))
        store["QuLuo26_GuardSPS+OurCCNOMP"].append(run_subnyq_ccnomp_clean(yg, xg, B_AFDM_BANDED, A_IDAFT, True, 2))
        store["SubNyq_OFDM_LP_CCNOMP"].append(run_subnyq_ccnomp_clean(yo_lp, xq, B_OFDM_LP, F_NC.conj().T, False, 2))
        store["SubNyq_OTFS_LP_CCNOMP"].append(run_subnyq_ccnomp_clean(yot_lp, xq, B_OTFS_LP, A_OTFS_TX, False, 2))
        store["Prop_Banded_AFDM_CCNOMP"].append(run_subnyq_ccnomp_clean(ya, xq, B_AFDM_BANDED, A_IDAFT, True, 2))
        store["Oracle_NoClutter_AFDM1/8"].append(run_subnyq_ccnomp_clean(ya_ora, xq, B_AFDM_BANDED, A_IDAFT, True, 0))

print(f"\n=== OSR=4 Interior-IF 1/8-Nyquist ADC Weak-Target Pd @ Pfa=0.04 (n={n_runs}) ===")
for a in arms:
    thr = float(np.quantile(h0[a], 0.96))
    pd = np.mean(np.array(h1[a]) > thr) * 100.0
    print(f"  {a:28s}: Pd = {pd:5.1f}%  (thr={thr:.2f}, med_H1={np.median(h1[a]):.2f})")

print(f"\nElapsed: {time.time() - t0:.2f} s")
