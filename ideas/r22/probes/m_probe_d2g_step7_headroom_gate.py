"""
Step 7 Gate #1 Headroom Check for I-20261204-m01 (following Sol r22-sol-step6-m-batch1.md §L2-1 & §L2-2):
On identical D=8 causal 6th-order Butterworth anti-aliasing LPF + two-block linear convolution hardware,
with 2 off-grid moving clutter scatterers (+38 dB, +31 dB) + 1 near weak target + 1 far weak target (tau > 4.0 beat cutoff):
Compare with identical grid, initialization, cyclic refinement budget (n_peel=3, n_cyc=2), and H0 calibration:
  1) Genie_ClutterKnown (true clutter support & complex gains gifted)
  2) Steelman_FullTemplate_PreLPF (Sol's exact same-hardware steelman: full known PO=0 waveform passed through delay -> Doppler -> mixer -> causal LPF -> 1/8 ADC)
  3) Banded_DAFT_PreLPF (banded contiguous DAFT subcarrier subset +-64 cols = 25.2% columns, no IF trim)
  4) Banded_DAFT_InteriorTrim (banded contiguous DAFT subset +-64 cols + interior-IF frequency edge trim +-3 bins)
Also measure per-frame template + refinement runtime of FullTemplate vs Banded!
"""
import time
import numpy as np
from scipy.signal import butter, lfilter

t0 = time.time()
rng = np.random.default_rng(2026120577)

Nc = 512
K = 8
D = 8
M_adc = Nc // D  # 64
L_cpp = 24
OSR = 4
N_osr = Nc * OSR
L_cpp_osr = L_cpp * OSR
c1 = K / (2.0 * Nc)

b_lpf, a_lpf = butter(6, 1.0 / (D * OSR), btype="low")


def afdm_mod(x):
    n = np.arange(Nc)
    return np.exp(1j * 2 * np.pi * c1 * (n ** 2)) * (np.fft.ifft(x) * np.sqrt(Nc))


def add_cpp(s):
    n_neg = np.arange(-L_cpp, 0)
    ph = np.exp(-1j * 2 * np.pi * c1 * (Nc**2 + 2 * Nc * n_neg))
    return np.concatenate([s[Nc - L_cpp:] * ph, s])


def dac_two_block(s1, s2):
    sc = np.concatenate([s1, s2])
    F = np.fft.fft(sc)
    Fp = np.zeros(len(sc) * OSR, dtype=complex)
    h = len(sc) // 2
    Fp[:h] = F[:h]
    Fp[-h:] = F[h:]
    return np.fft.ifft(Fp) * OSR


e0 = np.zeros(Nc, dtype=complex)
e0[0] = np.sqrt(Nc)
u0 = dac_two_block(add_cpp(afdm_mod(e0)), add_cpp(afdm_mod(e0)))
START = (Nc + L_cpp) * OSR
WIN = L_cpp_osr + N_osr
REF_0 = u0[START : START + WIN]
T_IDX = np.arange(-L_cpp_osr, N_osr) / float(N_osr)

nw_ref = (rng.standard_normal((200, WIN)) + 1j * rng.standard_normal((200, WIN))) / np.sqrt(2.0)
SIG_ADC = np.sqrt(np.mean(np.abs(lfilter(b_lpf, a_lpf, nw_ref * REF_0.conj()[None, :], axis=-1)[:, L_cpp_osr :: (D * OSR)]) ** 2))

# Trim projection in 64-pt IF FFT domain (removing +-3 edge bins around Nyquist +-32):
TRIM_MASK = np.ones(M_adc, dtype=float)
TRIM_MASK[M_adc // 2 - 3 : M_adc // 2 + 4] = 0.0


def apply_if_trim(vec_or_arr):
    F = np.fft.fft(vec_or_arr, axis=-1)
    F *= TRIM_MASK
    return np.fft.ifft(F, axis=-1)


TAU_G = np.linspace(0.8, 19.6, 48)
NU_G = np.linspace(-3.0, 3.0, 25)


class ModelRunner:
    def __init__(self, xp, xc, banded_halfwidth=None, if_trim=False):
        self.if_trim = if_trim
        self.banded_hw = banded_halfwidth
        self.xp = xp
        self.xc = xc
        if banded_halfwidth is None:
            u = dac_two_block(add_cpp(afdm_mod(xp)), add_cpp(afdm_mod(xc)))
            self.Uf = np.fft.fft(u)
            self.L_u = len(u)
            self.kf = np.fft.fftfreq(self.L_u) * self.L_u
        else:
            # Banded DAFT subset synthesis centered at m_c(tau, nu) = round(K*tau - nu) mod Nc
            self._band_cache = {}

    def _get_banded_uf(self, tau, nu):
        mc = int(np.round(K * tau - nu)) % Nc
        if mc not in self._band_cache:
            idx = (mc + np.arange(-self.banded_hw, self.banded_hw + 1)) % Nc
            xb_p = np.zeros(Nc, dtype=complex)
            xb_c = np.zeros(Nc, dtype=complex)
            xb_p[idx] = self.xp[idx]
            xb_c[idx] = self.xc[idx]
            ub = dac_two_block(add_cpp(afdm_mod(xb_p)), add_cpp(afdm_mod(xb_c)))
            self._band_cache[mc] = np.fft.fft(ub)
            self.L_u = len(ub)
            self.kf = np.fft.fftfreq(self.L_u) * self.L_u
        return self._band_cache[mc]

    def atom(self, tau, nu):
        Uf = self.Uf if self.banded_hw is None else self._get_banded_uf(tau, nu)
        ud = np.fft.ifft(Uf * np.exp(-1j * 2 * np.pi * self.kf * (tau * OSR) / self.L_u))
        seg = ud[START : START + WIN] * np.exp(1j * 2 * np.pi * nu * T_IDX) * REF_0.conj()
        out = lfilter(b_lpf, a_lpf, seg)[L_cpp_osr :: (D * OSR)]
        return apply_if_trim(out) if self.if_trim else out

    def build_bank(self):
        atoms = np.zeros((len(TAU_G), len(NU_G), M_adc), dtype=complex)
        if self.banded_hw is None:
            for it, tau in enumerate(TAU_G):
                ud = np.fft.ifft(self.Uf * np.exp(-1j * 2 * np.pi * self.kf * (tau * OSR) / self.L_u))[START : START + WIN]
                segs = ud[None, :] * np.exp(1j * 2 * np.pi * NU_G[:, None] * T_IDX[None, :]) * REF_0.conj()[None, :]
                out = lfilter(b_lpf, a_lpf, segs, axis=-1)[:, L_cpp_osr :: (D * OSR)]
                atoms[it] = apply_if_trim(out) if self.if_trim else out
        else:
            for it, tau in enumerate(TAU_G):
                for inu, nu in enumerate(NU_G):
                    atoms[it, inu] = self.atom(tau, nu)
        norms = np.linalg.norm(atoms, axis=-1, keepdims=True) + 1e-12
        return atoms / norms


def peel_and_score_far(y_in, mr, cu, n_peel=3, n_cyc=2):
    y = apply_if_trim(y_in) if mr.if_trim else y_in.copy()
    res = y.copy()
    est = []
    for p in range(n_peel):
        # Peel clutter & any strong near target first; restrict first 2 peels to full map, 3rd peel to near window <4.2!
        sc = np.abs(np.einsum("tnm,m->tn", cu.conj(), res)) ** 2
        if p == 2:
            sc[TAU_G >= 4.3, :] = 0.0
        for tp, np_ in est:
            sc[(np.abs(TAU_G[:, None] - tp) < 0.8) & (np.abs(NU_G[None, :] - np_) < 0.8)] = 0.0
        it, inu = np.unravel_index(np.argmax(sc), sc.shape)
        tc, nc = float(TAU_G[it]), float(NU_G[inu])
        for st in [0.14, 0.05, 0.018]:
            for ct in np.clip(tc + np.array([-st, 0.0, st]), 0.4, 21.0):
                a = mr.atom(ct, nc)
                a0 = mr.atom(tc, nc)
                if np.abs(np.vdot(a, res)) ** 2 / (np.vdot(a, a).real + 1e-12) > np.abs(np.vdot(a0, res)) ** 2 / (np.vdot(a0, a0).real + 1e-12):
                    tc = float(ct)
            for cn in np.clip(nc + np.array([-st, 0.0, st]), -3.5, 3.5):
                a = mr.atom(tc, cn)
                a0 = mr.atom(tc, nc)
                if np.abs(np.vdot(a, res)) ** 2 / (np.vdot(a, a).real + 1e-12) > np.abs(np.vdot(a0, res)) ** 2 / (np.vdot(a0, a0).real + 1e-12):
                    nc = float(cn)
        est.append([tc, nc])
        A = np.column_stack([mr.atom(tp, np_) for tp, np_ in est])
        if len(est) > 1 and p < 2:
            for _ in range(n_cyc):
                for idx in range(len(est)):
                    oth = [j for j in range(len(est)) if j != idx]
                    Ao = A[:, oth]
                    ro = y - Ao @ np.linalg.lstsq(Ao, y, rcond=None)[0]
                    tc, nc = est[idx]
                    for st in [0.05, 0.015]:
                        for ct in np.clip(tc + np.array([-st, 0.0, st]), 0.4, 21.0):
                            a = mr.atom(ct, nc); a0 = mr.atom(tc, nc)
                            if np.abs(np.vdot(a, ro))**2/(np.vdot(a,a).real+1e-12) > np.abs(np.vdot(a0, ro))**2/(np.vdot(a0,a0).real+1e-12):
                                tc = float(ct)
                        for cn in np.clip(nc + np.array([-st, 0.0, st]), -3.5, 3.5):
                            a = mr.atom(tc, cn); a0 = mr.atom(tc, nc)
                            if np.abs(np.vdot(a, ro))**2/(np.vdot(a,a).real+1e-12) > np.abs(np.vdot(a0, ro))**2/(np.vdot(a0,a0).real+1e-12):
                                nc = float(cn)
                    est[idx] = [tc, nc]
                    A[:, idx] = mr.atom(tc, nc)
        res = y - A @ np.linalg.lstsq(A, y, rcond=None)[0]

    sc_far = np.abs(np.einsum("tnm,m->tn", cu.conj(), res)) ** 2
    sc_far[TAU_G < 4.5, :] = 0.0
    for tp, np_ in est[:2]:
        sc_far[(np.abs(TAU_G[:, None] - tp) < 1.0) & (np.abs(NU_G[None, :] - np_) < 1.0)] = 0.0
    itf, inf = np.unravel_index(np.argmax(sc_far), sc_far.shape)
    return float(sc_far[itf, inf]), float(TAU_G[itf]), float(NU_G[inf])


arms = ["Genie_ClutterKnown", "Steelman_FullTemplate_PreLPF", "Banded_DAFT_PreLPF", "Banded_DAFT_InteriorTrim"]
h0 = {a: [] for a in arms}
h1 = {a: [] for a in arms}
times = {a: 0.0 for a in arms}

n_trials = 12
for mode_h1 in [False, True]:
    for _ in range(n_trials):
        tc1, nc1 = rng.uniform(1.5, 3.5), rng.uniform(1.5, 2.8) * rng.choice([-1, 1])
        tc2, nc2 = rng.uniform(10.5, 14.5), rng.uniform(1.5, 2.8) * rng.choice([-1, 1])
        gc1 = 10 ** (38.0 / 20.0) * SIG_ADC / 2.85 * np.exp(1j * rng.uniform(0, 2 * np.pi))
        gc2 = 10 ** (31.0 / 20.0) * SIG_ADC / 2.85 * np.exp(1j * rng.uniform(0, 2 * np.pi))
        tn, nn = rng.uniform(1.2, 3.8), rng.uniform(-2.2, 2.2)
        tf, nf = rng.uniform(5.0, 18.5), rng.uniform(-2.2, 2.2)
        while abs(tf - tc2) < 1.5 and abs(nf - nc2) < 1.5:
            tf = rng.uniform(5.0, 18.5)
        gn = np.sqrt(10 ** (13.0 / 10.0)) * SIG_ADC / 2.85 * np.exp(1j * rng.uniform(0, 2 * np.pi)) if mode_h1 else 0.0
        gf = np.sqrt(10 ** (13.0 / 10.0)) * SIG_ADC / 2.85 * np.exp(1j * rng.uniform(0, 2 * np.pi)) if mode_h1 else 0.0

        clut = [(gc1, tc1, nc1), (gc2, tc2, nc2)]
        weak = [(gn, tn, nn), (gf, tf, nf)] if mode_h1 else []
        nw = (rng.standard_normal(WIN) + 1j * rng.standard_normal(WIN)) / np.sqrt(2.0)

        xp = ((1 - 2 * rng.integers(0, 2, Nc)) + 1j * (1 - 2 * rng.integers(0, 2, Nc))) / np.sqrt(2.0)
        xc = ((1 - 2 * rng.integers(0, 2, Nc)) + 1j * (1 - 2 * rng.integers(0, 2, Nc))) / np.sqrt(2.0)
        u = dac_two_block(add_cpp(afdm_mod(xp)), add_cpp(afdm_mod(xc)))
        Uf = np.fft.fft(u); kf = np.fft.fftfreq(len(u)) * len(u)

        def rx_sim(ps):
            r = nw.copy()
            for g, t, n in ps:
                r += g * np.fft.ifft(Uf * np.exp(-1j * 2 * np.pi * kf * (t * OSR) / len(u)))[START : START + WIN] * np.exp(1j * 2 * np.pi * n * T_IDX)
            return lfilter(b_lpf, a_lpf, r * REF_0.conj())[L_cpp_osr :: (D * OSR)]

        y_full = rx_sim(clut + weak)
        y_gen = rx_sim(weak)

        # 1) FullTemplate Steelman
        ta = time.time()
        mr_full = ModelRunner(xp, xc, banded_halfwidth=None, if_trim=False)
        cu_full = mr_full.build_bank()
        sc_f, th_f, nh_f = peel_and_score_far(y_full, mr_full, cu_full)
        times["Steelman_FullTemplate_PreLPF"] += time.time() - ta

        # 2) Genie ClutterKnown (still peels near weak target, or direct score on y_gen)
        sc_g_map = np.abs(np.einsum("tnm,m->tn", cu_full.conj(), y_gen)) ** 2
        sc_g_map[TAU_G < 4.5, :] = 0.0
        for tp, np_ in [(tc1, nc1), (tc2, nc2)]:
            sc_g_map[(np.abs(TAU_G[:, None] - tp) < 1.0) & (np.abs(NU_G[None, :] - np_) < 1.0)] = 0.0
        itg, ing = np.unravel_index(np.argmax(sc_g_map), sc_g_map.shape)
        sc_g, th_g, nh_g = float(sc_g_map[itg, ing]), float(TAU_G[itg]), float(NU_G[ing])

        # 3) Banded PreLPF (+-64 cols)
        ta = time.time()
        mr_band = ModelRunner(xp, xc, banded_halfwidth=64, if_trim=False)
        cu_band = mr_band.build_bank()
        sc_b, th_b, nh_b = peel_and_score_far(y_full, mr_band, cu_band)
        times["Banded_DAFT_PreLPF"] += time.time() - ta

        # 4) Banded + InteriorTrim
        ta = time.time()
        mr_trim = ModelRunner(xp, xc, banded_halfwidth=64, if_trim=True)
        cu_trim = mr_trim.build_bank()
        sc_t, th_t, nh_t = peel_and_score_far(y_full, mr_trim, cu_trim)
        times["Banded_DAFT_InteriorTrim"] += time.time() - ta

        res_d = {
            "Genie_ClutterKnown": (sc_g, th_g, nh_g),
            "Steelman_FullTemplate_PreLPF": (sc_f, th_f, nh_f),
            "Banded_DAFT_PreLPF": (sc_b, th_b, nh_b),
            "Banded_DAFT_InteriorTrim": (sc_t, th_t, nh_t),
        }
        for a in arms:
            sv, tv, nv = res_d[a]
            if not mode_h1:
                h0[a].append(sv)
            else:
                h1[a].append((sv, abs(tv - tf) <= 1.0 and abs(nv - nf) <= 1.0))

print(f"Total elapsed: {time.time() - t0:.2f}s")
for a in arms:
    thr = np.sort(h0[a])[-1]
    pd = np.mean([s > thr and ok for s, ok in h1[a]])
    print(f"  {a:30s}: thr={thr:.3f} | FarPd_hit={100*pd:5.1f}% | total_time={times[a]:.2f}s")
