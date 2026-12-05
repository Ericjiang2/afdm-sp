#!/usr/bin/env python3
"""
Round 22 L1 Probe d2c: Single-Symbol Sub-Nyquist Dechirp ISAC (1/8 Nyquist ADC!)
under Exact Parameters of Zhu, Fan Liu, Zhiqiang Wei & Arslan (IEEE TWC 2026,
10.1109/twc.2026.3706989) + Qu Luo, Pei Xiao & Hanzo (IEEE JSAC 2026, arXiv:2610.40107).

Compares 6 arms at matched net payload rate & matched total frame energy E_tot = Nc = 512:
  1) Zhu26_Dechirp_PO0        (IEEE TWC 2026 dechirp at PO=0, 100% QPSK)
  2) QuLuo26_GuardSPS_Dechirp (IEEE JSAC 2026 isolated pilot + 2*K_LPF guard band, rho_sps=0.20)
  3) SubNyq_OFDM_CCNOMP       (1/8-Nyquist baseband ADC on OFDM + full Steelman CC-NOMP)
  4) SubNyq_OTFS_CCNOMP       (1/8-Nyquist baseband ADC on OTFS + full Steelman CC-NOMP)
  5) Prop_ZeroGuard_AFDM_CCNOMP (PO=0, 100% QPSK, 1/8-Nyquist dechirped ADC + sliding beat CC-NOMP)
  6) Oracle_NoClutter_AFDM1/8 (Genie clutter-free 1/8-Nyquist ADC upper bound)
"""
import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(20261208)

NC = 512
K_PER = 8
NP = 64
DECIM = 8
M_SUB = NP // DECIM   # 8 samples per period -> 64 total ADC samples (vs 512 Nyquist!)
K_LPF = M_SUB // 2    # [-4, +3] beat bins per period

n_idx = np.arange(NC)
c1 = float(K_PER) / (2.0 * NC)
F_NC = np.fft.fft(np.eye(NC), norm="ortho")
Lam1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n_idx ** 2)))
A_DAFT = F_NC @ Lam1
A_IDAFT = A_DAFT.conj().T
s_ref_nyq = np.exp(1j * 2 * np.pi * c1 * (n_idx ** 2))

F_K = np.fft.fft(np.eye(K_PER), norm="ortho")
A_OTFS_TX = np.kron(F_K.conj().T, np.eye(NP))
k_freq = np.fft.fftfreq(NC) * NC

def channel_fdfd(s_td, tau_taps, nu_taps):
    Sf = np.fft.fft(s_td, axis=-1)
    s_del = np.fft.ifft(Sf * np.exp(-1j * 2 * np.pi * k_freq * tau_taps / NC), axis=-1)
    return s_del * np.exp(-1j * 2 * np.pi * nu_taps * n_idx / NC)

def subnyq_rx_dechirp_per_period(r_td, do_dechirp=True):
    mixed = r_td * s_ref_nyq.conj() if do_dechirp else r_td
    mat = mixed.reshape(mixed.shape[:-1] + (K_PER, NP))
    Mf = np.fft.fft(mat, axis=-1, norm="ortho")
    Mlpf = np.concatenate([Mf[..., :K_LPF], Mf[..., NP - K_LPF:]], axis=-1)
    return np.fft.ifft(Mlpf, axis=-1, norm="ortho")

TAU_G = np.linspace(0.0, 16.0, 65)
NU_G = np.linspace(-3.0, 3.0, 25)
B_DEL_AFDM = np.zeros((len(TAU_G), K_PER, M_SUB, NC), dtype=np.complex128)
B_DEL_OFDM = np.zeros((len(TAU_G), K_PER, M_SUB, NC), dtype=np.complex128)
B_DEL_OTFS = np.zeros((len(TAU_G), K_PER, M_SUB, NC), dtype=np.complex128)
for it, tg in enumerate(TAU_G):
    B_DEL_AFDM[it] = np.transpose(subnyq_rx_dechirp_per_period(channel_fdfd(A_IDAFT.T, tg, 0.0), True), (1, 2, 0))
    B_DEL_OFDM[it] = np.transpose(subnyq_rx_dechirp_per_period(channel_fdfd(F_NC.conj(), tg, 0.0), False), (1, 2, 0))
    B_DEL_OTFS[it] = np.transpose(subnyq_rx_dechirp_per_period(channel_fdfd(A_OTFS_TX.T, tg, 0.0), False), (1, 2, 0))

E_DOP_COARSE = np.exp(-1j * 2 * np.pi * (np.arange(K_PER)[:, None] + 0.5) * (NP / float(NC)) * NU_G[None, :])

def cc_nomp_subnyq(y_adc, x_sym, B_del_3d, tx_mat, n_cancel=2):
    T_len = len(TAU_G)
    B_flat = np.transpose(B_del_3d, (3, 0, 1, 2)).reshape(NC, -1)
    Tmpl = (x_sym @ B_flat).reshape(T_len, K_PER, M_SUB)
    norm2 = np.sum(np.abs(Tmpl) ** 2, axis=(1, 2)) + 1e-12
    s_td_full = tx_mat @ x_sym
    do_dech = (B_del_3d is B_DEL_AFDM)

    def exact_atom(tv, nv):
        return subnyq_rx_dechirp_per_period(channel_fdfd(s_td_full, tv, nv), do_dech).reshape(-1)

    def refine_one(tc, nc, y_r):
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

    y_full = y_adc.reshape(-1)
    y_vec = y_full.copy()
    coords = []
    if n_cancel > 0:
        for _ in range(n_cancel):
            y_km = y_vec.reshape(K_PER, M_SUB)
            C_tq = np.sum(y_km[None, :, :] * Tmpl.conj(), axis=-1)
            Z_tn = C_tq @ E_DOP_COARSE.conj()
            it, inu = np.unravel_index(np.argmax((np.abs(Z_tn) ** 2) / norm2[:, None]), Z_tn.shape)
            tc, nc = refine_one(float(TAU_G[it]), float(NU_G[inu]), y_vec)
            coords.append([tc, nc])
            A_m = np.stack([exact_atom(c[0], c[1]) for c in coords], axis=1)
            coef, _, _, _ = np.linalg.lstsq(A_m, y_full, rcond=None)
            y_vec = y_full - A_m @ coef
        for _ in range(2):
            A_m = np.stack([exact_atom(c[0], c[1]) for c in coords], axis=1)
            coef, _, _, _ = np.linalg.lstsq(A_m, y_full, rcond=None)
            for k_idx in range(n_cancel):
                y_partial = y_full - sum(coef[j] * A_m[:, j] for j in range(n_cancel) if j != k_idx)
                tc, nc = refine_one(coords[k_idx][0], coords[k_idx][1], y_partial)
                coords[k_idx] = [tc, nc]
                A_m[:, k_idx] = exact_atom(tc, nc)
                coef, _, _, _ = np.linalg.lstsq(A_m, y_full, rcond=None)
        y_vec = y_full - A_m @ coef

    y_km = y_vec.reshape(K_PER, M_SUB)
    C_tq = np.sum(y_km[None, :, :] * Tmpl.conj(), axis=-1)
    Z_tn = C_tq @ E_DOP_COARSE.conj()
    res_var = np.mean(np.abs(y_vec) ** 2) + 1e-12
    glrt_map = (np.abs(Z_tn) ** 2) / (norm2[:, None] * res_var)
    for (tc, nc) in coords:
        glrt_map[np.ix_(np.abs(TAU_G - tc) < 0.75, np.abs(NU_G - nc) < 0.75)] = 0.0
    return float(np.max(glrt_map))

def classical_dechirp_clean_stat(y_adc, n_cancel=2):
    spec = np.fft.ifft(np.fft.fft(y_adc, n=64, axis=1), n=32, axis=0)
    mag2 = np.abs(spec) ** 2
    for _ in range(n_cancel):
        im, ir = np.unravel_index(np.argmax(mag2), mag2.shape)
        r_idx = (np.arange(64) - ir + 32) % 64 - 32
        m_idx = (np.arange(32) - im + 16) % 32 - 16
        mag2[np.ix_(np.abs(m_idx) <= 2, np.abs(r_idx) <= 4)] = 0.0
    med_floor = np.median(mag2[mag2 > 0]) + 1e-12
    return float(np.max(mag2) / med_floor)

guard_mask = np.ones((NP, K_PER), dtype=bool)
guard_mask[: K_LPF + 1, :] = False
guard_mask[NP - K_LPF :, :] = False
guard_mask_flat = guard_mask.reshape(-1)
rho_sps = 0.20

n_runs = 75
arms = [
    "Zhu26_Dechirp_PO0",
    "QuLuo26_GuardSPS(matched)",
    "SubNyq_OFDM_CCNOMP(1/8ADC)",
    "SubNyq_OTFS_CCNOMP(1/8ADC)",
    "Prop_ZeroGuard_AFDM_CCNOMP",
    "Oracle_NoClutter_AFDM1/8",
]
h0 = {a: [] for a in arms}
h1 = {a: [] for a in arms}

for is_h1 in [False, True]:
    store = h1 if is_h1 else h0
    for _ in range(n_runs):
        tau1 = rng.uniform(2.0, 4.5)
        nu1 = rng.uniform(-2.0, 2.0)
        g1 = np.sqrt(10.0 ** (22.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

        tau2 = tau1 + rng.uniform(1.8, 3.2) # 1.8..3.2 taps (< 8-tap subband OFDM Rayleigh limit!)
        nu2 = np.clip(nu1 + rng.uniform(-0.25, 0.25), -2.5, 2.5)
        g2 = np.sqrt(10.0 ** (14.0 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

        tau3 = tau2 + rng.uniform(2.0, 7.5) # spans both near & beyond K_LPF=4!
        nu3 = np.clip(nu2 + rng.uniform(-0.30, 0.30), -2.6, 2.6)
        g3 = np.sqrt(10.0 ** (5.5 / 10.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if is_h1 else 0.0

        x_q = ((2 * rng.integers(0, 2, size=NC) - 1) + 1j * (2 * rng.integers(0, 2, size=NC) - 1)) / np.sqrt(2.0)
        x_g = np.zeros(NC, dtype=np.complex128)
        x_g[guard_mask_flat] = x_q[guard_mask_flat] * np.sqrt((1.0 - rho_sps) * NC / np.sum(guard_mask_flat))
        x_g[0] = np.sqrt(rho_sps * NC)
        w = (rng.normal(size=(K_PER, M_SUB)) + 1j * rng.normal(size=(K_PER, M_SUB))) / np.sqrt(2.0)

        def obs(xi, txm, dech, clean_only_tgt=False):
            s = txm @ xi
            if clean_only_tgt:
                rt = g3 * channel_fdfd(s, tau3, nu3) if is_h1 else np.zeros(NC, dtype=np.complex128)
            else:
                rt = (g1 * channel_fdfd(s, tau1, nu1) +
                      g2 * channel_fdfd(s, tau2, nu2) +
                      (g3 * channel_fdfd(s, tau3, nu3) if is_h1 else 0.0))
            return w + subnyq_rx_dechirp_per_period(rt, dech)

        ya = obs(x_q, A_IDAFT, True)
        yg = obs(x_g, A_IDAFT, True)
        yo = obs(x_q, F_NC.conj().T, False)
        yot = obs(x_q, A_OTFS_TX, False)
        ya_ora = obs(x_q, A_IDAFT, True, clean_only_tgt=True)

        store["Zhu26_Dechirp_PO0"].append(classical_dechirp_clean_stat(ya, 2))
        store["QuLuo26_GuardSPS(matched)"].append(classical_dechirp_clean_stat(yg, 2))
        store["SubNyq_OFDM_CCNOMP(1/8ADC)"].append(cc_nomp_subnyq(yo, x_q, B_DEL_OFDM, F_NC.conj().T, 2))
        store["SubNyq_OTFS_CCNOMP(1/8ADC)"].append(cc_nomp_subnyq(yot, x_q, B_DEL_OTFS, A_OTFS_TX, 2))
        store["Prop_ZeroGuard_AFDM_CCNOMP"].append(cc_nomp_subnyq(ya, x_q, B_DEL_AFDM, A_IDAFT, 2))
        store["Oracle_NoClutter_AFDM1/8"].append(cc_nomp_subnyq(ya_ora, x_q, B_DEL_AFDM, A_IDAFT, 0))

print(f"\n=== Single-Symbol 1/8-Nyquist ADC Weak-Target Detection (Pd @ Pfa=0.04, n={n_runs}) ===")
for a in arms:
    thr = float(np.quantile(h0[a], 0.96))
    pd = np.mean(np.array(h1[a]) > thr) * 100.0
    print(f"  {a:28s}: Pd = {pd:5.1f}%  (thr={thr:.2f}, med_H1={np.median(h1[a]):.2f})")

print(f"\nElapsed: {time.time() - t0:.2f} s")
