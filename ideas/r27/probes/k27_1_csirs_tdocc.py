#!/usr/bin/env python3
"""K27-1 Teardown Probe: 3GPP TS 38.211 Table 7.4.1.5.3-1 Multi-Port CSI-RS TD-OCC Unitary Saturation
(`NonStd_FD8_2sym` vs `Row7_CDM4_TD2` vs `Row8_CDM8_TD4`).

Pre-registered in `ideas/r27/k_predictions.md` (committed before any probe execution).
Strict Contract:
  - Zero-fit pattern invariant (`r_t`, `eta_mix`) asserted from pattern matrices alone before simulation.
  - Exact matched resource budget: 8 logical ports, 16 PRBs (192 subcarriers), 128 CSI-RS REs total,
    unit total transmit power 1.0 per active RE, total energy 16.0 per port across all 3 patterns.
  - Blind Steelman `S(P)`: blind noise variance estimation + R1-tuned 2D-LMMSE + cross-port/antenna
    shared-path continuous Newton `3D-NOMP` (`X7`, selected on disjoint tuning seeds) + 4-round R3 MIMO-PIC.
  - Control `C(P)`: Doppler set to 0 (`v = 0 km/h`) with identical multipath delays, gains, and RNG streams.
  - Diagnostics: `D` (true PDSCH symbols in R3) and `D_probe` (true path `(tau, nu)` init in CSI-RS 3D-NOMP).
"""
import os
for _env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

import argparse
import math
from multiprocessing import Pool
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple
import numpy as np
from scipy.special import j0

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from r27_k_common import (  # noqa: E402
    BatchedSlotCodec16QAM,
    evaluate_pattern_teeth_r27,
    run_pdsch_mimo_r3_slot,
    save_r27_json,
    score_fer,
    soft_demap_16qam,
)

N_FFT = 256
N_RB = 16
N_SC = 12 * N_RB  # 192
N_PORTS = 8
N_RX = 2
N_LAYERS = 2
L_PATHS = 6
SNR_CSI_DB = 15.0
SIGMA2_CSI_TRUE = 10.0 ** (-SNR_CSI_DB / 10.0)
SLOT1_TARGET_SYM = 20  # Slot 1 center symbol (14 + 6)
PDSCH_DMRS_SYMS = (2, 11)
PDSCH_DATA_SYMS = tuple(l for l in range(14) if l not in PDSCH_DMRS_SYMS)  # 12 data symbols

PATTERNS = ("NonStd_FD8_2sym", "Row7_CDM4_TD2", "Row8_CDM8_TD4")  # (P_good, P_mid, P_bad)

# TDL-B 100 ns normalized 6-cluster power profile (3GPP TR 38.901)
_TDL_POW_DB = np.array([0.0, -2.2, -4.0, -3.2, -9.8, -1.2], dtype=np.float64)
TDL_POW = 10.0 ** (_TDL_POW_DB / 10.0)
TDL_POW /= np.sum(TDL_POW)


def zero_fit_invariants(nu0: float = 0.11) -> Dict[str, Dict[str, float]]:
    """Computes pure zero-fit pattern invariants `(r_t, eta_mix)` from pattern specification alone."""
    W4 = np.array([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]], dtype=np.float64) / 2.0
    W2 = np.array([[1, 1], [1, -1]], dtype=np.float64) / math.sqrt(2.0)
    W1 = np.ones((2, 1), dtype=np.float64) / math.sqrt(2.0)
    specs = {
        "Row8_CDM8_TD4": ([4, 5, 6, 7], W4),
        "Row7_CDM4_TD2": ([4, 5], W2),
        "NonStd_FD8_2sym": ([4, 9], W1),
    }
    out = {}
    for name, (syms, W) in specs.items():
        rt = len(syms) - W.shape[1]
        D = np.diag(np.exp(1j * 2.0 * np.pi * nu0 * np.asarray(syms, dtype=np.float64)))
        G = W.T @ D @ W
        eta = float((np.sum(np.abs(G) ** 2) - np.sum(np.abs(np.diag(G)) ** 2)) / W.shape[1])
        out[name] = {"r_t": int(rt), "eta_mix": round(eta, 4)}
    assert out["Row8_CDM8_TD4"]["r_t"] == 0 and out["Row7_CDM4_TD2"]["r_t"] == 0 and out["NonStd_FD8_2sym"]["r_t"] == 1
    assert out["Row8_CDM8_TD4"]["eta_mix"] > out["Row7_CDM4_TD2"]["eta_mix"] > out["NonStd_FD8_2sym"]["eta_mix"] == 0.0
    return out


def build_csirs_pattern_tensors() -> Dict[str, Dict[str, np.ndarray]]:
    """Builds exact CSI-RS pilot tensors for all 3 patterns:
    Returns per pattern:
      `k_idx`: shape (128,) subcarrier indices in 0..191
      `l_idx`: shape (128,) OFDM symbol indices in Slot 0
      `C_mat`: shape (128, 8) orthonormal-scaled pilot code matrix such that
               `sum_p |C_mat[r, p]|^2 == 1.0` for every RE `r=0..127`,
               and `sum_r |C_mat[r, p]|^2 == 16.0` for every port `p=0..7`.
    """
    pats = {}

    # 1) Row8_CDM8_TD4: {12n, 12n+1} x {4, 5, 6, 7}, FD2 x TD4
    wf2 = np.array([[1.0, 1.0], [1.0, -1.0]])
    wt4 = np.array([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]], dtype=np.float64)
    k_r8, l_r8, c_r8 = [], [], []
    for n in range(N_RB):
        for kp in (0, 1):
            for lq_idx, l_sym in enumerate((4, 5, 6, 7)):
                k_r8.append(12 * n + kp)
                l_r8.append(l_sym)
                row = np.zeros(8, dtype=np.complex128)
                for p in range(8):
                    pf = p & 1
                    pt = p >> 1
                    row[p] = wf2[pf, kp] * wt4[pt, lq_idx] / math.sqrt(8.0)
                c_r8.append(row)
    pats["Row8_CDM8_TD4"] = {
        "k_idx": np.array(k_r8, dtype=np.int32),
        "l_idx": np.array(l_r8, dtype=np.int32),
        "C_mat": np.array(c_r8, dtype=np.complex128),
    }

    # 2) Row7_CDM4_TD2: group0={12n, 12n+1} (ports 0..3), group1={12n+6, 12n+7} (ports 4..7) x {4, 5}
    wt2 = np.array([[1.0, 1.0], [1.0, -1.0]])
    k_r7, l_r7, c_r7 = [], [], []
    for n in range(N_RB):
        for grp, k_base in ((0, 0), (1, 6)):
            for kp in (0, 1):
                for lq_idx, l_sym in enumerate((4, 5)):
                    k_r7.append(12 * n + k_base + kp)
                    l_r7.append(l_sym)
                    row = np.zeros(8, dtype=np.complex128)
                    for p_loc in range(4):
                        pf = p_loc & 1
                        pt = p_loc >> 1
                        row[4 * grp + p_loc] = wf2[pf, kp] * wt2[pt, lq_idx] / 2.0
                    c_r7.append(row)
    pats["Row7_CDM4_TD2"] = {
        "k_idx": np.array(k_r7, dtype=np.int32),
        "l_idx": np.array(l_r7, dtype=np.int32),
        "C_mat": np.array(c_r7, dtype=np.complex128),
    }

    # 3) NonStd_FD8_2sym: 64 equispaced tones k_m = 3*m (m=0..63) x {4, 9}, cyclic FD-OCC8 x TD1
    k_g, l_g, c_g = [], [], []
    for l_sym in (4, 9):
        for m in range(64):
            k_g.append(3 * m)
            l_g.append(l_sym)
            row = np.exp(1j * 2.0 * np.pi * np.arange(8) * m / 8.0) / math.sqrt(8.0)
            c_g.append(row)
    pats["NonStd_FD8_2sym"] = {
        "k_idx": np.array(k_g, dtype=np.int32),
        "l_idx": np.array(l_g, dtype=np.int32),
        "C_mat": np.array(c_g, dtype=np.complex128),
    }

    # Scramble each RE by a common unit-modulus QPSK base sequence r(m) (identical information)
    rng_seq = np.random.default_rng(38211)
    base_seq = np.exp(1j * (np.pi / 4.0 + (np.pi / 2.0) * rng_seq.integers(0, 4, size=128)))
    for name, d in pats.items():
        d["C_mat"] = d["C_mat"] * base_seq[:, None]
        assert d["C_mat"].shape == (128, 8)
        assert np.allclose(np.sum(np.abs(d["C_mat"]) ** 2, axis=1), 1.0)
        assert np.allclose(np.sum(np.abs(d["C_mat"]) ** 2, axis=0), 16.0)
    return pats


PAT_TENSORS = build_csirs_pattern_tensors()
CODEC_PDSCH = BatchedSlotCodec16QAM(n_data_re=len(PDSCH_DATA_SYMS) * N_SC * N_LAYERS, seed=202701)


def draw_channel(seed: int) -> Dict[str, np.ndarray]:
    ss = np.random.SeedSequence([seed, 2701, 0])
    rng = np.random.default_rng(ss)
    # Delays in normalized cycles/subcarrier: tau_us in [0, 0.48 us] at df=30 kHz => tau*df in [0, 0.0144]
    tau_cyc = np.sort(rng.uniform(0.0, 0.0144, size=L_PATHS))
    fmax_sym = float(rng.uniform(0.074, 0.102))  # v in [160, 220] km/h @ 28 GHz, 60 kHz SCS per k_predictions.md
    aoa = rng.uniform(0.0, 2.0 * np.pi, size=L_PATHS)
    nu_sym = fmax_sym * np.cos(aoa)  # cycles / OFDM symbol

    # Random orthogonal BS 8x8 beamformer (transparent to UE per TS 38.214)
    Z_bs = (rng.standard_normal((N_PORTS, N_PORTS)) + 1j * rng.standard_normal((N_PORTS, N_PORTS))) / math.sqrt(2.0)
    Q_bs, _ = np.linalg.qr(Z_bs)

    # Path gains G_path: shape (L_PATHS, N_RX, N_PORTS), E[sum_l |G_{l,r,p}|^2] = 1
    G_raw = (rng.standard_normal((L_PATHS, N_RX, N_PORTS)) + 1j * rng.standard_normal((L_PATHS, N_RX, N_PORTS))) / math.sqrt(2.0)
    G_raw *= np.sqrt(TDL_POW)[:, None, None]
    G_path = np.einsum("lrq,qp->lrp", G_raw, Q_bs.T)
    return {"tau_cyc": tau_cyc, "nu_sym": nu_sym, "G_path": G_path}


def eval_channel_grid(ch: Dict[str, np.ndarray], k_vec: np.ndarray, l_vec: np.ndarray, scale_nu: float = 1.0) -> np.ndarray:
    """Evaluates H[m, r, p] for paired vectors `(k_vec[m], l_vec[m])`: returns shape `(M, N_RX, N_PORTS)`."""
    tau = ch["tau_cyc"]  # (L,)
    nu = ch["nu_sym"] * scale_nu  # (L,)
    G = ch["G_path"]  # (L, R, P)
    ph = np.exp(1j * 2.0 * np.pi * (l_vec[:, None] * nu[None, :] - k_vec[:, None] * tau[None, :]))  # (M, L)
    return np.einsum("ml,lrp->mrp", ph, G)


def eval_channel_full_slot(ch: Dict[str, np.ndarray], sym_indices: Sequence[int], scale_nu: float = 1.0) -> np.ndarray:
    """Evaluates H[s_idx, k, r, p] for `s_idx` in `sym_indices`, `k=0..N_SC-1`: shape `(S, N_SC, N_RX, N_PORTS)`."""
    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu
    G = ch["G_path"]
    l_arr = np.asarray(sym_indices, dtype=np.float64)
    k_arr = np.arange(N_SC, dtype=np.float64)
    ph_t = np.exp(1j * 2.0 * np.pi * l_arr[:, None] * nu[None, :])  # (S, L)
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[:, None] * tau[None, :])  # (K, L)
    return np.einsum("sl,kl,lrp->skrp", ph_t, ph_f, G)


def estimate_blind_sigma2_csirs(Y_csi: np.ndarray, pat_name: str) -> float:
    """Blindly estimates CSI-RS noise variance without reading `SIGMA2_CSI_TRUE`, using high-order
    frequency second-differences across adjacent/comb PRBs after de-scrambling base sequence.
    """
    d = PAT_TENSORS[pat_name]
    C = d["C_mat"]
    k_idx = d["k_idx"]
    l_idx = d["l_idx"]
    # Pick one symbol slice with >= 16 PRB samples along frequency and take 3rd-order finite differences
    l0 = int(l_idx[0])
    # In Row8/Row7, take k mod 12 == 0 at l == l0 (16 equispaced PRB samples, spacing 12 subcarriers: max phase step 12*0.0144 = 0.173 cyc)
    if pat_name in ("Row8_CDM8_TD4", "Row7_CDM4_TD2"):
        sel = np.flatnonzero((l_idx == l0) & ((k_idx % 12) == 0))
    else:
        sel = np.flatnonzero(l_idx == l0)  # 64 samples, spacing 3*8 = 24 for each cyclic shift -> use IDFT tail [24..40]
        # De-rotate base sequence and take 64-pt IFFT; cyclic shifts occupy [m*8 : m*8+3], tail indices [4,5,6,7]+8*m are pure noise!
        y_de = Y_csi[sel] * np.conj(C[sel, 0:1]) * math.sqrt(8.0)  # unit-norm base sequence removed
        z_ifft = np.fft.ifft(y_de, axis=0) * math.sqrt(64.0)
        noise_bins = []
        for m in range(8):
            noise_bins.extend([8 * m + 4, 8 * m + 5, 8 * m + 6])
        return float(max(np.mean(np.abs(z_ifft[noise_bins]) ** 2), 1e-4))

    # For Row8/Row7: 16 PRB samples at k = 12*n, l = 4 -> IFFT bins [5..13] are strictly outside max delay (16 * 12 * 0.0144 = 2.76 bins)!
    # Remove base sequence phase: C[sel] has constant port signs (+1/sqrt(8) or +1/2) times base_seq[sel]
    ref_sign = C[sel, 0] / np.abs(C[sel, 0])
    y_16 = Y_csi[sel] * np.conj(ref_sign)[:, None]
    z_ifft = np.fft.ifft(y_16, axis=0) * math.sqrt(len(sel))
    return float(max(np.mean(np.abs(z_ifft[6:13]) ** 2), 1e-4))


# Precompute 2D-LMMSE operators per (pat_name, fd_hyp, tau_max_hyp, sig2_quant)
_LMMSE_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray]] = {}


def _get_lmmse_covs(pat_name: str, fd_hyp: float, tau_max_hyp: float) -> Tuple[np.ndarray, np.ndarray]:
    key = (pat_name, round(fd_hyp, 4), round(tau_max_hyp, 5))
    if key in _LMMSE_CACHE:
        return _LMMSE_CACHE[key]
    d = PAT_TENSORS[pat_name]
    k_p = d["k_idx"].astype(np.float64)
    l_p = d["l_idx"].astype(np.float64)
    C = d["C_mat"]  # (128, 8)

    # Uniform delay prior on [0, tau_max_hyp]: R_f(dk) = exp(-j pi dk tau_max) * sinc(dk * tau_max)
    dk_pp = k_p[:, None] - k_p[None, :]
    Rf_pp = np.exp(-1j * np.pi * dk_pp * tau_max_hyp) * np.sinc(dk_pp * tau_max_hyp)
    dl_pp = l_p[:, None] - l_p[None, :]
    Rt_pp = j0(2.0 * np.pi * fd_hyp * dl_pp)
    code_gram = C @ C.conj().T  # (128, 128)
    R_yy_sig = Rf_pp * Rt_pp * code_gram  # (128, 128)

    # Cross-covariance to PRB centers k_rb = 12*b + 5.5 at target symbol l_target = SLOT1_TARGET_SYM for each port p=0..7
    k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5  # (16,)
    dk_tp = k_rb[:, None] - k_p[None, :]  # (16, 128)
    Rf_tp = np.exp(-1j * np.pi * dk_tp * tau_max_hyp) * np.sinc(dk_tp * tau_max_hyp)
    dl_tp = float(SLOT1_TARGET_SYM) - l_p[None, :]  # (1, 128)
    Rt_tp = j0(2.0 * np.pi * fd_hyp * dl_tp)  # (1, 128)
    base_tp = Rf_tp * Rt_tp  # (16, 128)
    # For port p: R_{h(b, p), y(m)} = base_tp[b, m] * conj(C[m, p]) -> shape (16, 8, 128)
    R_hy = base_tp[:, None, :] * np.conj(C.T)[None, :, :]
    _LMMSE_CACHE[key] = (R_yy_sig, R_hy.reshape(N_RB * N_PORTS, 128))
    return _LMMSE_CACHE[key]


def estimate_slot1_csirs_2dlmmse(Y_csi: np.ndarray, pat_name: str, sigma2_hat: float, fd_hyp: float, tau_max_hyp: float, ridge_mul: float) -> np.ndarray:
    """Returns predicted Slot-1 PRB channel `H_pred` of shape `(N_RB, N_RX, N_PORTS)`."""
    R_yy_sig, R_hy_flat = _get_lmmse_covs(pat_name, fd_hyp, tau_max_hyp)
    reg = max(sigma2_hat * ridge_mul, 1e-5)
    W = np.linalg.solve(R_yy_sig + reg * np.eye(128), R_hy_flat.conj().T).conj().T  # (128_target, 128_obs)
    H_flat = W @ Y_csi  # (16*8, N_RX)
    return H_flat.reshape(N_RB, N_PORTS, N_RX).transpose(0, 2, 1)


def estimate_slot1_csirs_3dnomp(
    Y_csi: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    n_paths_max: int = 4,
    ridge_gain: float = 1.0,
    init_truth_tau_nu: Tuple[np.ndarray, np.ndarray] = None,
) -> np.ndarray:
    """Cross-frequency, cross-antenna, 8-port shared-path continuous Newton 3D-NOMP (`X7`!).
    Exploits shared `(tau_l, nu_l)` across all 8 ports and `N_RX` receive antennas simultaneously.
    """
    d = PAT_TENSORS[pat_name]
    k_p = d["k_idx"].astype(np.float64)
    l_p = d["l_idx"].astype(np.float64)
    C = d["C_mat"]  # (128, 8)

    tau_grid = np.linspace(0.0, 0.016, 25)
    nu_grid = np.linspace(-0.14, 0.14, 29)
    reg = max(sigma2_hat * ridge_gain, 1e-4)

    def atom_mat(tau: float, nu: float) -> np.ndarray:
        ph = np.exp(1j * 2.0 * np.pi * (l_p * nu - k_p * tau))
        return C * ph[:, None]  # (128, 8)

    def score_tau_nu(tau: float, nu: float, R_res: np.ndarray) -> float:
        A = atom_mat(tau, nu)  # (128, 8)
        # Profile likelihood score: tr(R_res^H A (A^H A + reg I)^-1 A^H R_res)
        AhR = A.conj().T @ R_res  # (8, N_RX)
        gram = A.conj().T @ A + reg * np.eye(N_PORTS)
        sol = np.linalg.solve(gram, AhR)
        return float(np.real(np.sum(AhR.conj() * sol)))

    R_res = Y_csi.copy()
    found_tau, found_nu = [], []

    if init_truth_tau_nu is not None:
        t_init, n_init = init_truth_tau_nu
        order = np.argsort(-TDL_POW)[:n_paths_max]
        cand_inits = [(float(t_init[i]), float(n_init[i])) for i in order]
    else:
        cand_inits = None

    for p_idx in range(n_paths_max):
        if cand_inits is not None and p_idx < len(cand_inits):
            best_t, best_n = cand_inits[p_idx]
        else:
            # Coarse 2D grid search
            best_val = -1.0
            best_t, best_n = 0.005, 0.0
            # Fast separable screen: precompute C^H diag(ph_f*) R_res? Direct vectorized batch over grid
            for t_c in tau_grid:
                ph_f = np.exp(-1j * 2.0 * np.pi * k_p * t_c)[:, None] * C  # (128, 8)
                for n_c in nu_grid:
                    A = ph_f * np.exp(1j * 2.0 * np.pi * l_p * n_c)[:, None]
                    AhR = A.conj().T @ R_res
                    # Since sum_r |C|^2 = 16 I_8 approximately, fast proxy ||AhR||_F^2
                    val = float(np.sum(np.abs(AhR) ** 2))
                    if val > best_val:
                        best_val, best_t, best_n = val, float(t_c), float(n_c)

        # Coordinate Newton / golden local refinement around (best_t, best_n)
        step_t, step_n = 0.0006, 0.008
        for _ in range(4):
            for dt in (-step_t, 0.0, step_t):
                tc = float(np.clip(best_t + dt, 0.0, 0.020))
                if score_tau_nu(tc, best_n, R_res) > score_tau_nu(best_t, best_n, R_res):
                    best_t = tc
            for dn in (-step_n, 0.0, step_n):
                nc = float(np.clip(best_n + dn, -0.18, 0.18))
                if score_tau_nu(best_t, nc, R_res) > score_tau_nu(best_t, best_n, R_res):
                    best_n = nc
            step_t *= 0.5
            step_n *= 0.5

        found_tau.append(best_t)
        found_nu.append(best_n)
        # Joint LS/ridge projection of all found paths so far
        A_all = np.hstack([atom_mat(t_i, n_i) for t_i, n_i in zip(found_tau, found_nu)])  # (128, 8*K)
        gram_all = A_all.conj().T @ A_all + reg * np.eye(A_all.shape[1])
        G_est = np.linalg.solve(gram_all, A_all.conj().T @ Y_csi)  # (8*K, N_RX)
        R_res = Y_csi - A_all @ G_est

    # Extrapolate estimated paths to Slot 1 PRB centers at SLOT1_TARGET_SYM
    k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5
    K_found = len(found_tau)
    G_reshaped = G_est.reshape(K_found, N_PORTS, N_RX)
    H_pred = np.zeros((N_RB, N_RX, N_PORTS), dtype=np.complex128)
    for idx_f, (t_i, n_i) in enumerate(zip(found_tau, found_nu)):
        ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * n_i - k_rb * t_i))  # (16,)
        H_pred += ph_ext[:, None, None] * G_reshaped[idx_f].T[None, :, :]
    return H_pred


def estimate_slot1_csirs_genie_u(Y_csi: np.ndarray, pat_name: str, ch: Dict[str, np.ndarray], scale_nu: float) -> np.ndarray:
    """Genie Upper Bound `U(P)`: gifts ONLY the true path delay-Doppler basis `{(tau_l, nu_l)}`
    (equivalently exact path Doppler rotations `{e^{j2pi nu_l l}}` & path delays) when solving for
    port complex gains from the SAME noisy CSI-RS observations `Y_csi`.
    """
    d = PAT_TENSORS[pat_name]
    k_p = d["k_idx"].astype(np.float64)
    l_p = d["l_idx"].astype(np.float64)
    C = d["C_mat"]
    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu

    cols = []
    for ell in range(L_PATHS):
        ph = np.exp(1j * 2.0 * np.pi * (l_p * nu[ell] - k_p * tau[ell]))
        cols.append(C * ph[:, None])
    A_true = np.hstack(cols)  # (128, 8*L)
    # Bayesian MMSE given path power prior TDL_POW and CSI noise variance
    prior_prec = np.repeat(1.0 / np.maximum(TDL_POW, 1e-6), N_PORTS) * SIGMA2_CSI_TRUE
    gram = A_true.conj().T @ A_true + np.diag(prior_prec)
    G_hat = np.linalg.solve(gram, A_true.conj().T @ Y_csi).reshape(L_PATHS, N_PORTS, N_RX)

    k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5
    H_pred = np.zeros((N_RB, N_RX, N_PORTS), dtype=np.complex128)
    for ell in range(L_PATHS):
        ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * nu[ell] - k_rb * tau[ell]))
        H_pred += ph_ext[:, None, None] * G_hat[ell].T[None, :, :]
    return H_pred


def compute_prb_precoder(H_pred: np.ndarray) -> np.ndarray:
    """Ideal CSI feedback right-singular 2-layer precoder per PRB: `W_dl` shape `(N_RB, N_PORTS, 2)`,
    normalized so `||W_dl[b]||_F^2 == 1.0` (total transmit power 1.0 per subcarrier).
    """
    W_dl = np.zeros((N_RB, N_PORTS, N_LAYERS), dtype=np.complex128)
    for b in range(N_RB):
        _, _, Vh = np.linalg.svd(H_pred[b], full_matrices=False)
        W_dl[b] = Vh[:N_LAYERS, :].conj().T / math.sqrt(N_LAYERS)
    return W_dl


def run_slot1_pdsch_r3(
    H_slot1: np.ndarray,  # (14, N_SC, N_RX, N_PORTS)
    W_dl: np.ndarray,     # (N_RB, N_PORTS, 2)
    tx_syms_data: np.ndarray,  # (12, N_SC, 2)
    info_bits: np.ndarray,
    noise_unit: np.ndarray,  # (14, N_SC, N_RX) CN(0, 1)
    snr_db: float,
    use_true_data_in_r3: bool = False,
) -> int:
    """Transmits 2-layer PDSCH in Slot 1 with DMRS `{2, 11}` (Type 1 Comb-2 FD-OCC2) and runs
    shared blind Wiener + 4-round R3 bandlimited Doppler-basis MIMO-PIC receiver.
    """
    W_sc = np.repeat(W_dl, 12, axis=0)  # (192, 8, 2)
    H_eff = np.einsum("skrp,kpl->skrl", H_slot1, W_sc)  # (14, 192, 2, 2)
    return run_pdsch_mimo_r3_slot(
        H_eff,
        tx_syms_data,
        info_bits,
        noise_unit,
        snr_db,
        CODEC_PDSCH,
        dmrs_syms=PDSCH_DMRS_SYMS,
        use_true_data_in_r3=use_true_data_in_r3,
    )


def tune_steelman_per_pattern(tune_seeds: Sequence[int], snr_tune_db: float = 10.0) -> Dict[str, Dict[str, object]]:
    """R1 hyperparameter tuning on disjoint tuning seeds (`20271000+`), selecting the best among
    R1-grid `2D-LMMSE` and `3D-NOMP` per pattern. Auto-expands if ridge hits boundary.
    """
    fd_grid = [0.0, 0.04, 0.08, 0.11, 0.14, 0.18]
    tau_grid = [0.008, 0.016, 0.028]
    ridge_grid = [0.25, 1.0, 4.0, 16.0]

    chosen = {}
    for p_idx, pat in enumerate(PATTERNS):
        d = PAT_TENSORS[pat]
        best_cfg = None
        best_gain = -1e9

        # Pre-generate tuning frames for this pattern
        frames = []
        for s in tune_seeds:
            ch = draw_channel(s)
            H_csi = eval_channel_grid(ch, d["k_idx"], d["l_idx"], scale_nu=1.0)  # (128, 2, 8)
            ss_n = np.random.SeedSequence([s, 2701, 1, p_idx])
            rng_n = np.random.default_rng(ss_n)
            w_csi = (rng_n.standard_normal((128, N_RX)) + 1j * rng_n.standard_normal((128, N_RX))) / math.sqrt(2.0)
            Y_csi = np.einsum("mrp,mp->mr", H_csi, d["C_mat"]) + math.sqrt(SIGMA2_CSI_TRUE) * w_csi
            sig2_hat = estimate_blind_sigma2_csirs(Y_csi, pat)
            H_slot1_mid = eval_channel_full_slot(ch, [SLOT1_TARGET_SYM], scale_nu=1.0)[0]  # (192, 2, 8)
            frames.append((Y_csi, sig2_hat, H_slot1_mid))

        def eval_cfg(kind: str, params: Tuple) -> float:
            # Objective: average effective Slot-1 precoded dual-stream log-det SNR at snr_tune_db
            snr_lin = 10.0 ** (snr_tune_db / 10.0)
            tot = 0.0
            for Y_csi, sig2_hat, H_mid in frames:
                if kind == "lmmse":
                    fd_h, tm_h, r_m = params
                    H_p = estimate_slot1_csirs_2dlmmse(Y_csi, pat, sig2_hat, fd_h, tm_h, r_m)
                else:
                    n_p, r_g = params
                    H_p = estimate_slot1_csirs_3dnomp(Y_csi, pat, sig2_hat, n_paths_max=n_p, ridge_gain=r_g)
                W_dl = compute_prb_precoder(H_p)
                W_sc = np.repeat(W_dl, 12, axis=0)
                He = np.einsum("krp,kpl->krl", H_mid, W_sc)  # (192, 2, 2)
                # Sum log2 det(I + snr_lin * He He^H)
                gram = np.einsum("krl,ksm->krsm", He, He.conj())  # wait: He @ He^H is (192, 2, 2)
                G2 = np.einsum("krl,ksl->krs", He, He.conj())
                det = np.real((1.0 + snr_lin * G2[:, 0, 0]) * (1.0 + snr_lin * G2[:, 1, 1]) - (snr_lin ** 2) * (np.abs(G2[:, 0, 1]) ** 2))
                tot += float(np.mean(np.log2(np.maximum(det, 1.0))))
            return tot / len(frames)

        for fd_h in fd_grid:
            for tm_h in tau_grid:
                for r_m in ridge_grid:
                    sc = eval_cfg("lmmse", (fd_h, tm_h, r_m))
                    if sc > best_gain:
                        best_gain, best_cfg = sc, {"kind": "lmmse", "fd_hyp": fd_h, "tau_max_hyp": tm_h, "ridge_mul": r_m}

        # Auto-expand if ridge hit boundary
        if best_cfg["kind"] == "lmmse" and best_cfg["ridge_mul"] in (ridge_grid[0], ridge_grid[-1]):
            ext_ridges = [0.0625] if best_cfg["ridge_mul"] == ridge_grid[0] else [64.0]
            for r_m in ext_ridges:
                sc = eval_cfg("lmmse", (best_cfg["fd_hyp"], best_cfg["tau_max_hyp"], r_m))
                if sc > best_gain:
                    best_gain, best_cfg = sc, {"kind": "lmmse", "fd_hyp": best_cfg["fd_hyp"], "tau_max_hyp": best_cfg["tau_max_hyp"], "ridge_mul": r_m}

        # Evaluate 3D-NOMP X7 candidates
        best_nomp_gain, best_nomp_cfg = -1e9, None
        for n_p in (3, 5):
            for r_g in (0.5, 2.0, 8.0):
                sc = eval_cfg("3dnomp", (n_p, r_g))
                if sc > best_nomp_gain:
                    best_nomp_gain, best_nomp_cfg = sc, {"kind": "3dnomp", "n_paths_max": n_p, "ridge_gain": r_g}

        if best_nomp_gain > best_gain:
            best_gain, best_cfg = best_nomp_gain, dict(best_nomp_cfg)

        best_cfg["tune_rate_bps_hz"] = round(best_gain, 4)
        best_cfg["nomp_best_cfg"] = dict(best_nomp_cfg)
        best_cfg["nomp_tune_rate_bps_hz"] = round(best_nomp_gain, 4)
        chosen[pat] = best_cfg
    return chosen


_G_TUNED: Dict[str, Dict[str, object]] = {}
_G_SNRS: List[float] = []


def _init_worker(tuned: Dict[str, Dict[str, object]], snrs: List[float]):
    global _G_TUNED, _G_SNRS
    _G_TUNED = tuned
    _G_SNRS = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_channel(seed)
    # Shared Slot-1 payload and Slot-1 unit noise across all patterns & arms (exact RNG pairing!)
    rng_bits = np.random.default_rng(np.random.SeedSequence([seed, 2701, 2]))
    info_bits, flat_syms = CODEC_PDSCH.encode(rng_bits)
    tx_syms_data = flat_syms.reshape(len(PDSCH_DATA_SYMS), N_SC, N_LAYERS)

    rng_w1 = np.random.default_rng(np.random.SeedSequence([seed, 2701, 3]))
    noise_slot1_unit = (rng_w1.standard_normal((14, N_SC, N_RX)) + 1j * rng_w1.standard_normal((14, N_SC, N_RX))) / math.sqrt(2.0)

    slot1_global_syms = [14 + l_s for l_s in range(14)]
    H_slot1_imp = eval_channel_full_slot(ch, slot1_global_syms, scale_nu=1.0)
    H_slot1_ctl = eval_channel_full_slot(ch, slot1_global_syms, scale_nu=0.0)

    out_frame: Dict[str, Dict[str, Dict[float, int]]] = {}
    for p_idx, pat in enumerate(PATTERNS):
        d = PAT_TENSORS[pat]
        cfg = _G_TUNED[pat]
        rng_w0 = np.random.default_rng(np.random.SeedSequence([seed, 2701, 1, p_idx]))
        w_csi = (rng_w0.standard_normal((128, N_RX)) + 1j * rng_w0.standard_normal((128, N_RX))) / math.sqrt(2.0)

        # Impaired CSI-RS observation
        H_csi_imp = eval_channel_grid(ch, d["k_idx"], d["l_idx"], scale_nu=1.0)
        Y_csi_imp = np.einsum("mrp,mp->mr", H_csi_imp, d["C_mat"]) + math.sqrt(SIGMA2_CSI_TRUE) * w_csi
        sig2_imp = estimate_blind_sigma2_csirs(Y_csi_imp, pat)

        # Control (v=0) CSI-RS observation (same w_csi!)
        H_csi_ctl = eval_channel_grid(ch, d["k_idx"], d["l_idx"], scale_nu=0.0)
        Y_csi_ctl = np.einsum("mrp,mp->mr", H_csi_ctl, d["C_mat"]) + math.sqrt(SIGMA2_CSI_TRUE) * w_csi
        sig2_ctl = estimate_blind_sigma2_csirs(Y_csi_ctl, pat)

        # Precoder U(P)
        H_pred_u = estimate_slot1_csirs_genie_u(Y_csi_imp, pat, ch, scale_nu=1.0)
        W_u = compute_prb_precoder(H_pred_u)

        # Precoder U_clean(P) (sanity check at v=0)
        H_pred_uc = estimate_slot1_csirs_genie_u(Y_csi_ctl, pat, ch, scale_nu=0.0)
        W_uc = compute_prb_precoder(H_pred_uc)

        # Precoder S(P) & C(P) (exact same blind estimator!)
        def run_s_est(Y_in: np.ndarray, sig2_in: float) -> np.ndarray:
            if cfg["kind"] == "lmmse":
                return estimate_slot1_csirs_2dlmmse(Y_in, pat, sig2_in, cfg["fd_hyp"], cfg["tau_max_hyp"], cfg["ridge_mul"])
            return estimate_slot1_csirs_3dnomp(Y_in, pat, sig2_in, cfg["n_paths_max"], cfg["ridge_gain"])

        W_s = compute_prb_precoder(run_s_est(Y_csi_imp, sig2_imp))
        W_c = compute_prb_precoder(run_s_est(Y_csi_ctl, sig2_ctl))

        # Diagnostic D_probe: 3D-NOMP initialized at true (tau_cyc, nu_sym)
        nomp_c = cfg["nomp_best_cfg"]
        H_pred_dp = estimate_slot1_csirs_3dnomp(
            Y_csi_imp, pat, sig2_imp, nomp_c["n_paths_max"], nomp_c["ridge_gain"],
            init_truth_tau_nu=(ch["tau_cyc"], ch["nu_sym"]),
        )
        W_dp = compute_prb_precoder(H_pred_dp)

        arms_res = {a: {} for a in ("U", "S", "C", "D", "D_probe", "U_clean")}
        for snr_db in _G_SNRS:
            arms_res["U"][snr_db] = run_slot1_pdsch_r3(H_slot1_imp, W_u, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms_res["S"][snr_db] = run_slot1_pdsch_r3(H_slot1_imp, W_s, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms_res["C"][snr_db] = run_slot1_pdsch_r3(H_slot1_ctl, W_c, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms_res["D"][snr_db] = run_slot1_pdsch_r3(H_slot1_imp, W_s, tx_syms_data, info_bits, noise_slot1_unit, snr_db, True)
            arms_res["D_probe"][snr_db] = run_slot1_pdsch_r3(H_slot1_imp, W_dp, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms_res["U_clean"][snr_db] = run_slot1_pdsch_r3(H_slot1_ctl, W_uc, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
        out_frame[pat] = arms_res
    return seed, out_frame


def run_batch(eval_seeds: Sequence[int], tuned: Dict[str, Dict[str, object]], snrs: List[float], procs: int) -> Dict[str, Dict[str, Dict[float, List[int]]]]:
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "D_probe", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_worker(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_worker, initargs=(tuned, snrs)) as pool:
            rows = pool.map(eval_one_frame, eval_seeds)
    rows.sort(key=lambda x: x[0])
    for _, f_dict in rows:
        for p in PATTERNS:
            for a in agg[p]:
                for s in snrs:
                    agg[p][a][s].append(int(f_dict[p][a][s]))
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["smoke", "full"], default="smoke")
    ap.add_argument("--procs", type=int, default=16)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    t0 = time.time()
    zf = zero_fit_invariants()

    if args.mode == "smoke":
        tune_seeds = list(range(20271000, 20271004))
        eval_seeds = list(range(20272000, 20272006))
        snrs = [0.0, 6.0, 12.0, 18.0]
    else:
        tune_seeds = list(range(20271000, 20271024))
        eval_seeds = list(range(20272000, 20272200))  # N = 200 paired frames
        snrs = [float(x) for x in range(0, 22, 2)]    # 0..20 dB step 2 dB

    tuned = tune_steelman_per_pattern(tune_seeds, snr_tune_db=10.0)
    agg = run_batch(eval_seeds, tuned, snrs, args.procs)

    # Pre-registered left-censoring extension rule (Section 1): if any participating (U, S, C) curve has FER < 0.10 at snrs[0], extend leftward by -2 dB down to -12 dB
    if args.mode == "full":
        while snrs[0] > -12.0 + 1e-9:
            need_left = any(
                np.mean(agg[p][a][snrs[0]]) < 0.10
                for p in PATTERNS
                for a in ("U", "S", "C")
            )
            if not need_left:
                break
            new_s = float(snrs[0] - 2.0)
            ext_agg = run_batch(eval_seeds, tuned, [new_s], args.procs)
            snrs = [new_s] + snrs
            for p in PATTERNS:
                for a in agg[p]:
                    agg[p][a][new_s] = ext_agg[p][a][new_s]

    verdict = evaluate_pattern_teeth_r27(
        patterns_ordered=PATTERNS,
        snr_grid_db=snrs,
        results_by_pat=agg,
        min_n_frames=200 if args.mode == "full" else 4,
    )
    elapsed = time.time() - t0

    cfg = {
        "probe_id": "K27-1",
        "mode": args.mode,
        "procs": args.procs,
        "N_FFT": N_FFT,
        "N_RB": N_RB,
        "N_PORTS": N_PORTS,
        "N_RX": N_RX,
        "N_LAYERS": N_LAYERS,
        "L_PATHS": L_PATHS,
        "snr_csi_db": SNR_CSI_DB,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-1 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}")
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
        print("  Flip check:", verdict["ranking_flip_check"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
