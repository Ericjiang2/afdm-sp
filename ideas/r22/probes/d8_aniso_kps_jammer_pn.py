#!/usr/bin/env python3
"""Draft d8 L1 decisive probe:
Anisotropic Desired-Subspace Kronecker Phase Smoother (AKPS) for Separate-LO / Modular
Multi-Antenna Doubly-Dispersive Reception under Strong Mobile Wideband Jamming.

Anchors:
  [A1] M. E. Rasekh, M. Abdelghany, U. Madhow & M. J. Rodwell, "Phase Noise in Modular
       Millimeter Wave Massive MIMO," IEEE Trans. Wireless Commun., 2021 (arXiv:1910.09095).
       First reproduces Theorem 1 & Theorem 2 self-noise (sigma_phi^2 / N_T) and equal-power
       cross-talk (beta * sigma_phi^2), plus our exact finite-tile zero-sum correction (1 - 1/N_T).
  [A2] G. Marti & C. Studer, "Joint Jammer Mitigation and Data Detection (SANDMAN),"
       arXiv:2510.02021v1 (Oct 2025) & IEEE Commun. Lett. Nov 2023 (arXiv:2309.14059).
  [D]  C. Tasse, A&A 2014 (arXiv:1410.8706 / arXiv:1403.6308, Radio Interferometry Wirtinger/Kalman
       Peeling) — included as R1-swept isotropic Wirtinger-GN + R3 soft-data subtraction (`NaivePort_IsoGN_R1R3`)
       to test whether coherent O(B) desired-signal quadrature self-erasure traps isotropic peeling in a floor!
"""
import os
import sys
import time
import numpy as np
from scipy.linalg import solve_banded
from scipy.special import erfc
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d6b_blind_dr_box_jammer as base


def verify_rasekh_madhow_anchor():
    """Reproduces Rasekh, Abdelghany, Madhow & Rodwell (arXiv:1910.09095) Theorem 1 & Theorem 2."""
    rng = np.random.default_rng(191009095)
    N_ant = 256
    N_T = 16
    N_0 = N_ant // N_T
    K_u = 64  # beta = 1/4 nominal configuration (Sec. II, p. 8)
    beta = K_u / N_ant
    sigma_phi2 = 0.04  # rad^2 VCO phase noise variance

    # LoS steering vectors with minimum spacing 2*pi/N (Sec. II, Eq. 245)
    grid_om = np.linspace(-np.pi, np.pi, N_ant, endpoint=False)
    sel_u = rng.choice(N_ant, size=K_u, replace=False)
    om = grid_om[sel_u]
    n_idx = np.arange(N_ant)[:, None]
    H = np.exp(1j * n_idx * om[None, :])  # N_ant x K_u
    # LMMSE / ZF combiner at high SNR: Gamma = (H^H H)^{-1} H^H = (1/N_ant) H^H for DFT grid!
    Gamma = np.linalg.pinv(H)  # K_u x N_ant

    psi_vars, cross_vars = [], []
    for _ in range(400):
        phi_tiles = np.sqrt(sigma_phi2) * rng.standard_normal(N_T)
        phi_ant = np.repeat(phi_tiles, N_0)
        D_phi = np.exp(1j * phi_ant)
        G_eff = Gamma @ (D_phi[:, None] * H)  # K_u x K_u
        diag_g = np.diag(G_eff)
        psi_vars.append(float(np.mean(np.angle(diag_g) ** 2)))
        off_g = G_eff - np.diag(diag_g)
        cross_vars.append(np.mean(np.sum(np.abs(off_g) ** 2, axis=1)))

    mc_self = float(np.mean(psi_vars))
    th_self = sigma_phi2 / N_T
    mc_cross = float(np.mean(cross_vars))
    # Exact zero-sum tile factor (1 - 1/N_T) * ((K-1)/N) * sigma_phi^2 vs Rasekh beta * sigma_phi^2
    th_cross_rasekh = ((K_u - 1) / N_ant) * sigma_phi2
    th_cross_exact = (1.0 - 1.0 / N_T) * ((K_u - 1) / N_ant) * sigma_phi2
    print(f"[Anchor Rasekh-Madhow Thm.2] self-var MC={mc_self:.5f} vs sigma^2/N_T={th_self:.5f} | "
          f"cross-talk MC={mc_cross:.5f} vs Rasekh={th_cross_rasekh:.5f} (exact zero-sum={th_cross_exact:.5f})")
    assert abs(mc_self - th_self) / th_self < 0.08

    # Also check 5-line complex row-LS identity!
    Ct = rng.standard_normal((5, 3)) + 1j * rng.standard_normal((5, 3))
    Dt = rng.standard_normal((20, 3)) + 1j * rng.standard_normal((20, 3))
    Yt = Ct @ Dt.T
    Gt = Dt.conj().T @ Dt
    Ch = np.linalg.solve(Gt, (Yt @ Dt.conj()).T).T
    assert np.max(np.abs(Ch - Ct)) < 1e-13


# ---------------- 64-QAM Gray & Rate-3/4 LDPC Setup ----------------
N_SUB = 256
N_DATA = 224
N_BITS = N_DATA * 6
CODE64 = base.make_ldpc(N_BITS, rate=0.75, wc=3, seed=202699)

PAM8_MAP = {0: -7.0, 1: -5.0, 3: -3.0, 2: -1.0, 6: 1.0, 7: 3.0, 5: 5.0, 4: 7.0}
CONST64 = np.zeros(64, dtype=np.complex128)
BIT_LABELS64 = np.zeros((64, 6), dtype=np.uint8)
for _idx in range(64):
    _bi = [(_idx >> (5 - k)) & 1 for k in range(6)]
    CONST64[_idx] = (PAM8_MAP[(_bi[0] << 2) | (_bi[1] << 1) | _bi[2]]
                     + 1j * PAM8_MAP[(_bi[3] << 2) | (_bi[4] << 1) | _bi[5]]) / np.sqrt(42.0)
    BIT_LABELS64[_idx] = _bi
QAM64_BOX = 7.0 / np.sqrt(42.0)


def mod64(bits):
    b6 = bits.reshape(-1, 6)
    idx = np.zeros(len(b6), dtype=int)
    for k in range(6):
        idx = (idx << 1) | b6[:, k]
    return CONST64[idx]


def demap64(s_hat, nv):
    nv_v = np.maximum(nv, 1e-5)
    d2 = np.abs(s_hat[:, None] - CONST64[None, :]) ** 2 / (nv_v if np.ndim(nv_v) == 0 else nv_v[:, None])
    llr = np.zeros((len(s_hat), 6))
    for k in range(6):
        m0 = BIT_LABELS64[:, k] == 0
        llr[:, k] = np.clip(np.min(d2[:, ~m0], axis=1) - np.min(d2[:, m0], axis=1), -25.0, 25.0)
    return llr.reshape(-1)


def soft64(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 6), -20.0, 20.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1
    probs = np.ones((len(L), 64))
    for k in range(6):
        probs *= np.where(BIT_LABELS64[None, :, k] == 1, p1[:, k:k + 1], p0[:, k:k + 1])
    probs /= np.sum(probs, axis=1, keepdims=True)
    sm = probs @ CONST64
    sv = np.maximum(np.sum(probs * (np.abs(CONST64[None, :]) ** 2), axis=1) - np.abs(sm) ** 2, 1e-5)
    return sm, sv


# ---------------- Waveforms: AFDM, Clustered-Guard OFDM, SC-FDE (all 32/256 = 12.5% pilot+guard, E_tot = N) ----------------
B_ANT = 16
L_MAX = 3
ETA_P = 0.20
n_idx = np.arange(N_SUB)
F_DFT = np.fft.fft(np.eye(N_SUB), norm="ortho")
F_IDFT = F_DFT.conj().T

# 1) AFDM
C1_AF = 5.0 / (2.0 * N_SUB)
C2_AF = 1.0 / (2.0 * np.pi * N_SUB)
L1_AF = np.exp(-1j * 2.0 * np.pi * C1_AF * (n_idx ** 2))
L2_AF = np.exp(-1j * 2.0 * np.pi * C2_AF * (n_idx ** 2))
A_AF = (L2_AF[:, None] * F_DFT) * L1_AF[None, :]
AH_AF = A_AF.conj().T
AF_PIL_POS = 16
AF_OBS = np.arange(0, 32)
AF_DAT = np.arange(32, N_SUB)

# 2) Clustered-Pilot OFDM: 4 equally-spaced 8-subcarrier pilot+guard clusters (total 32 subcarriers = 12.5%!)
# Inside each 8-bin cluster [c0..c0+7]: guard [c0, c0+1], active ZC/BPSK pilot [c0+2, c0+3, c0+4, c0+5], guard [c0+6, c0+7]!
OF_CLUSTERS = [np.arange(k * 64, k * 64 + 8) for k in range(4)]
OF_OBS = np.concatenate(OF_CLUSTERS)  # 32 bins
OF_ACT_PIL = np.concatenate([c[2:6] for c in OF_CLUSTERS])  # 16 active pilot bins protected by +-2 Doppler guard bins!
OF_DAT = np.setdiff1d(np.arange(N_SUB), OF_OBS)  # 224 data subcarriers

# 3) SC-FDE with 4-burst PT-RS/DMRS (4 x 8 = 32 samples = 12.5% total overhead, tracking FR2 CPE across frame!):
# Each 8-sample burst at b*64 + [0..7]: guard [0, 1], 4-chip ZC/QPSK pilot [2, 3, 4, 5], guard [6, 7]
SC_CLUSTERS = [np.arange(k * 64, k * 64 + 8) for k in range(4)]
SC_GUARDS = np.concatenate(SC_CLUSTERS)  # 32 samples (12.5%)
SC_OBS = np.concatenate([c[2:8] for c in SC_CLUSTERS])  # 24 clean pilot+tail observation samples across all 4 quarters!
SC_DAT = np.setdiff1d(np.arange(N_SUB), SC_GUARDS)  # 224 data samples

# 4) Zak-OTFS (16 x 16 DD grid, unitary Zak = kron(F_16^H, I_16), 32/256 = 12.5% embedded DD pilot+guard!)
F16_OTFS = np.fft.fft(np.eye(16), norm="ortho")
U_OTFS = np.kron(F16_OTFS.conj().T, np.eye(16))
X_OTFS = U_OTFS.conj().T
OTFS_OBS = np.array(sorted([kv * 16 + el for el in [6, 7, 8, 9, 10] for kv in [5, 6, 7, 8, 9, 10]] + [4 * 16 + 8, 11 * 16 + 8]))
OTFS_PIL_POS = 8 * 16 + 8
OTFS_DAT = np.setdiff1d(np.arange(N_SUB), OTFS_OBS)


def make_waveform_spec(wf):
    ed_scale = np.sqrt((1.0 - ETA_P) * N_SUB / N_DATA)
    if wf == "afdm":
        s_pil = np.sqrt(ETA_P * N_SUB) * AH_AF[:, AF_PIL_POS]
        U_dat = ed_scale * AH_AF[:, AF_DAT]
        return s_pil, U_dat, A_AF, AF_OBS, True
    elif wf == "ofdm":
        xp = np.zeros(N_SUB, dtype=complex)
        zc16 = np.exp(-1j * np.pi * 3.0 * np.arange(16) * (np.arange(16) + 1) / 16.0)
        xp[OF_ACT_PIL] = zc16 * np.sqrt(ETA_P * N_SUB / 16.0)
        s_pil = F_IDFT @ xp
        U_dat = ed_scale * F_IDFT[:, OF_DAT]
        return s_pil, U_dat, F_DFT, OF_OBS, False
    elif wf == "scfde":
        sp = np.zeros(N_SUB, dtype=complex)
        zc4 = np.array([1.0, 1.0j, -1.0, 1.0j])
        for k, c in enumerate(SC_CLUSTERS):
            sp[c[2:6]] = zc4 * np.exp(1j * 0.7 * k) * np.sqrt(ETA_P * N_SUB / 16.0)
        # DFT-s-OFDM / frequency-spread SC onto the 224 data time positions so 3-path nulls do not erase single QAM symbols!
        F224_H = np.fft.ifft(np.eye(N_DATA), norm="ortho")
        U_dat = np.zeros((N_SUB, N_DATA), dtype=complex)
        U_dat[SC_DAT, :] = ed_scale * F224_H  # unitary spreading on SC_DAT? Wait: F_DFT(224) spreads symbols -> high PAPR!
        # Wait: in SC-FDE, symbols ARE time-domain QAM (U_dat[SC_DAT, i] = ed_scale), and MMSE-FDE equalizes in frequency!
        U_dat = np.zeros((N_SUB, N_DATA), dtype=complex)
        U_dat[SC_DAT, np.arange(N_DATA)] = ed_scale
        return sp, U_dat, np.eye(N_SUB, dtype=complex), SC_OBS, False
    elif wf == "otfs":
        s_pil = np.sqrt(ETA_P * N_SUB) * U_OTFS[:, OTFS_PIL_POS]
        U_dat = ed_scale * U_OTFS[:, OTFS_DAT]
        return s_pil, U_dat, X_OTFS, OTFS_OBS, False
    raise ValueError(wf)


def apply_ltv(X, ell, nu, is_afdm):
    Xs = np.roll(X, ell, axis=0)
    if ell > 0 and is_afdm:
        ph = np.ones(N_SUB, dtype=complex)
        mw = n_idx < ell
        ph[mw] = np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 - 2.0 * N_SUB * (ell - n_idx[mw])))
        Xs = Xs * (ph[:, None] if Xs.ndim == 2 else ph)
    dop = np.exp(1j * 2.0 * np.pi * nu * n_idx / N_SUB)
    return Xs * (dop[:, None] if Xs.ndim == 2 else dop)


NU_GRID = np.linspace(-1.5, 1.5, 41)
PAIRS = [(ell, nu) for ell in range(L_MAX) for nu in NU_GRID]
WF_SPECS = {}
for _wf in ["afdm", "ofdm", "scfde", "otfs"]:
    _sp, _Ud, _Xf, _obs, _is_af = make_waveform_spec(_wf)
    _Dpil = np.column_stack([(_Xf @ apply_ltv(_sp, ell, nu, _is_af))[_obs] for (ell, nu) in PAIRS])
    WF_SPECS[_wf] = {"s_pil": _sp, "U_dat": _Ud, "Xf": _Xf, "obs": _obs, "is_af": _is_af, "D_pil": _Dpil}


def detect_dd_turbo(Y_eff, wf, perm, inv_perm, n_turbo=3):
    spec = WF_SPECS[wf]
    Xf, obs, D_pil, s_pil, U_dat, is_af = (
        spec["Xf"], spec["obs"], spec["D_pil"], spec["s_pil"], spec["U_dat"], spec["is_af"]
    )
    Y_dom = Y_eff @ Xf.T
    Obs_p = Y_dom[:, obs]
    K_supp = 7
    Dn = D_pil / (np.linalg.norm(D_pil, axis=0, keepdims=True) + 1e-12)
    R_res = Obs_p.copy()
    supp = []
    C_est = None
    for _ in range(K_supp):
        corr = np.sum(np.abs(R_res @ Dn.conj()) ** 2, axis=0)
        corr[supp] = -1.0
        supp.append(int(np.argmax(corr)))
        Ds = D_pil[:, supp]
        G = Ds.conj().T @ Ds + 1e-6 * np.eye(len(supp))
        C_est = np.linalg.solve(G, (Obs_p @ Ds.conj()).T).T
        R_res = Obs_p - C_est @ Ds.T
    dof_left = max(len(obs) - K_supp, 4)
    nv_est = max(float(np.mean(np.abs(R_res) ** 2)) * (len(obs) / dof_left), 1e-4)

    Phi_k = [apply_ltv(U_dat, PAIRS[i][0], PAIRS[i][1], is_af) for i in supp]
    p_k = np.array([apply_ltv(s_pil, PAIRS[i][0], PAIRS[i][1], is_af) for i in supp])
    Phi_cross = [[Phi_k[i].conj().T @ Phi_k[j] for j in range(K_supp)] for i in range(K_supp)]

    llr_ext_cw = np.zeros(N_BITS)
    s_soft = np.zeros(N_DATA, dtype=complex)
    hard_cw = np.zeros(N_BITS, dtype=np.uint8)
    for tur in range(n_turbo):
        if tur > 0:
            X_atom = (p_k + np.array([Phi_k[i] @ s_soft for i in range(K_supp)])).T
            Gt = X_atom.conj().T @ X_atom + 1e-4 * np.eye(K_supp)
            C_est = np.linalg.solve(Gt, (Y_eff @ X_atom.conj()).T).T
            nv_est = max(float(np.mean(np.abs(Y_eff - C_est @ X_atom.T) ** 2)), 1e-4)
        Gc = C_est.conj().T @ C_est
        CY = C_est.conj().T @ (Y_eff - C_est @ p_k)
        rhs = sum(Phi_k[i].conj().T @ CY[i] for i in range(K_supp))
        AHA = sum(Gc[i, j] * Phi_cross[i][j] for i in range(K_supp) for j in range(K_supp))
        if tur == 0:
            M = AHA / nv_est + np.eye(N_DATA)
            Minv = np.linalg.inv(M)
            xm = Minv @ (rhs / nv_est)
            g = np.maximum(np.real(1.0 - np.diag(Minv)), 1e-3)
            llr_ch = demap64(xm / g, np.real(np.diag(Minv)) / (g ** 2))[inv_perm]
        else:
            sp, vp = soft64(llr_ext_cw[perm])
            vb = max(float(np.mean(vp)), 0.02)
            M = (vb / nv_est) * AHA + np.eye(N_DATA)
            Minv = np.linalg.inv(M)
            dx = (vb / nv_est) * (Minv @ (rhs - AHA @ sp))
            g = np.maximum(np.real(1.0 - np.diag(Minv)), 1e-3)
            llr_ch = demap64(sp + dx / g, vb * (1.0 - g) / g)[inv_perm]
        hard_cw, L_post = base.ldpc_decode_ms(CODE64, llr_ch + llr_ext_cw)
        llr_ext_cw = np.clip(L_post - (llr_ch + llr_ext_cw), -20.0, 20.0)
        s_soft, _ = soft64(L_post[perm])
        if np.all(((CODE64["H"] @ hard_cw) & 1) == 0):
            break
    X_atom_f = (p_k + np.array([Phi_k[i] @ s_soft for i in range(K_supp)])).T
    return hard_cw, C_est @ X_atom_f.T


def blind_block_init_and_allan_kappa(Y_slo, blk=8):
    n_blk = N_SUB // blk
    U_blk = np.zeros((B_ANT, n_blk), dtype=complex)
    for k in range(n_blk):
        Yb = Y_slo[:, k * blk:(k + 1) * blk]
        _, Vb = np.linalg.eigh((Yb @ Yb.conj().T) / blk)
        ub = Vb[:, -1]
        if k > 0:
            ub = ub * np.exp(-1j * np.angle(np.vdot(U_blk[:, k - 1], ub)))
        U_blk[:, k] = ub
    ang_blk = np.unwrap(np.angle(U_blk * U_blk[:, 0:1].conj()), axis=1)
    v1 = np.mean((ang_blk[:, 1:] - ang_blk[:, :-1]) ** 2)
    v2 = np.mean((ang_blk[:, 2:] - ang_blk[:, :-2]) ** 2)
    kap_h = float(np.clip((v2 - v1) / float(blk), 2e-4, 2e-2))
    psi0 = np.array([np.interp(np.arange(N_SUB), np.arange(n_blk) * blk + 0.5 * (blk - 1), ang_blk[b]) for b in range(B_ANT)])
    return psi0, kap_h


def run_iso_gn(Y_j, ps, kap, alpha_reg):
    psi = ps.copy()
    lam = 1.0 / kap
    mb = np.full(N_SUB, 2.0 * lam); mb[0] = lam; mb[-1] = lam
    for _ in range(5):
        Y_de = Y_j * np.exp(-1j * psi)
        _, Vj = np.linalg.eigh((Y_de @ Y_de.conj().T) / N_SUB)
        j0 = Vj[:, -1] * np.sqrt(B_ANT)
        ud = j0 / np.sqrt(B_ANT)
        Pjp = np.eye(B_ANT) - np.outer(ud, ud.conj())
        sig_i = alpha_reg * max(float(np.real(np.trace(Pjp @ (Y_de @ Y_de.conj().T) / N_SUB))) / (B_ANT - 1), 1e-4)
        wt = np.abs(j0) ** 2 / B_ANT
        wh = (j0.conj() @ Y_de) / B_ANT
        for b in range(B_ANT):
            zm = np.conj(j0[b]) * np.conj(wh) * Y_de[b]
            ab = np.zeros((3, N_SUB))
            ab[0, 1:] = -lam
            ab[1, :] = mb + np.maximum((2.0 / sig_i) * np.real(zm), 0.0) + 1e-8
            ab[2, :-1] = -lam
            lap = np.zeros(N_SUB)
            lap[0] = psi[b, 0] - psi[b, 1]
            lap[1:-1] = 2 * psi[b, 1:-1] - psi[b, :-2] - psi[b, 2:]
            lap[-1] = psi[b, -1] - psi[b, -2]
            psi[b] += np.clip(solve_banded((1, 1), ab, (2.0 / sig_i) * np.imag(zm) - lam * lap), -0.8, 0.8)
        psi -= np.sum(wt[:, None] * psi, axis=0, keepdims=True)
    return psi


def run_aniso_kps(Y_j, ps, kap):
    psi = ps.copy()
    lam = 1.0 / kap
    mb = np.full(N_SUB, 2.0 * lam); mb[0] = lam; mb[-1] = lam
    for _ in range(5):
        Y_de = Y_j * np.exp(-1j * psi)
        Rt = (Y_de @ Y_de.conj().T) / N_SUB
        _, Vj = np.linalg.eigh(Rt)
        j0 = Vj[:, -1] * np.sqrt(B_ANT)
        ud = j0 / np.sqrt(B_ANT)
        Pjp = np.eye(B_ANT) - np.outer(ud, ud.conj())
        Rp = Pjp @ Rt @ Pjp
        er, _ = np.linalg.eigh(Rp)
        sbg = max(float(np.median(er[1:max(B_ANT // 2, 4)])), 1e-4)
        Wp = Pjp @ np.linalg.inv(Rp + sbg * np.eye(B_ANT)) @ Pjp
        Mr = 2.0 * np.real(np.conj(j0[:, None]) * Wp * j0[None, :])
        em, Qm = np.linalg.eigh(Mr)
        em = np.maximum(em, 0.0)
        wh = (j0.conj() @ Y_de) / B_ANT
        WY = Wp @ Y_de
        gm = 2.0 * np.imag(np.conj(j0[:, None]) * np.conj(wh[None, :]) * WY)
        pe = Qm.T @ psi
        ge = Qm.T @ gm
        wa2 = np.abs(wh) ** 2
        dpe = np.zeros_like(pe)
        for m in range(B_ANT):
            if em[m] < 1e-7:
                dpe[m] = -pe[m]
                continue
            lap = np.zeros(N_SUB)
            lap[0] = pe[m, 0] - pe[m, 1]
            lap[1:-1] = 2 * pe[m, 1:-1] - pe[m, :-2] - pe[m, 2:]
            lap[-1] = pe[m, -1] - pe[m, -2]
            ab = np.zeros((3, N_SUB))
            ab[0, 1:] = -lam
            ab[1, :] = mb + em[m] * wa2 + 1e-8
            ab[2, :-1] = -lam
            dpe[m] = solve_banded((1, 1), ab, ge[m] - lam * lap)
        psi += np.clip(Qm @ dpe, -0.8, 0.8)
        wt = np.abs(j0) ** 2 / B_ANT
        psi -= np.sum(wt[:, None] * psi, axis=0, keepdims=True)
    return psi


ISO_ALPHAS = [0.05, 0.2, 0.5, 1.0, 3.0, 10.0, 30.0, 100.0]
SLIDE_WS = [4, 8, 16, 32, 64, 256]


def sim_one_frame(args):
    seed_f, snr_db, jsr_db, kappa = args
    rng = np.random.default_rng(seed_f)
    perm = rng.permutation(N_BITS)
    inv_perm = np.argsort(perm)
    sigma2 = 10.0 ** (-snr_db / 10.0)
    rho = 10.0 ** (jsr_db / 10.0)

    u_b = rng.integers(0, 2, size=CODE64["k"], dtype=np.uint8)
    cw_b = base.ldpc_encode(CODE64, u_b)
    x_d = mod64(cw_b[perm])

    pdp = np.array([0.5, 0.3, 0.2])
    dops = rng.uniform(-1.25, 1.25, size=3)
    hps = [np.sqrt(pdp[p] / 2.0) * (rng.standard_normal(B_ANT) + 1j * rng.standard_normal(B_ANT)) for p in range(3)]

    # Moving jammer (continuous angular drift across frame + Rayleigh envelope shadow per antenna)
    theta0 = rng.uniform(-0.8, 0.8)
    dtheta = rng.uniform(-0.008, 0.008)
    b_arr = np.arange(B_ANT)[:, None]
    env_j = np.sqrt(0.5 * (rng.standard_normal((B_ANT, 1)) ** 2 + rng.standard_normal((B_ANT, 1)) ** 2))
    J_mat = env_j * np.exp(1j * np.pi * b_arr * np.sin(theta0 + dtheta * (n_idx[None, :] / N_SUB)))
    J_mat *= np.sqrt(B_ANT / np.mean(np.sum(np.abs(J_mat) ** 2, axis=0)))
    w_jam = np.sqrt(rho / 2.0) * (rng.standard_normal(N_SUB) + 1j * rng.standard_normal(N_SUB))
    z_th = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((B_ANT, N_SUB)) + 1j * rng.standard_normal((B_ANT, N_SUB)))
    dphi = np.sqrt(kappa) * rng.standard_normal((B_ANT, N_SUB)); dphi[:, 0] = 0.0
    phi = np.cumsum(dphi, axis=1)
    D_slo = np.exp(1j * phi)

    out = {}
    for wf in ["afdm", "ofdm", "scfde", "otfs"]:
        spec = WF_SPECS[wf]
        s_tx = spec["s_pil"] + spec["U_dat"] @ x_d
        Y_des = sum(hps[p][:, None] * apply_ltv(s_tx, p, dops[p], spec["is_af"])[None, :] for p in range(3))
        Y_clean = D_slo * Y_des + z_th
        Y_slo = D_slo * (Y_des + J_mat * w_jam[None, :]) + z_th

        out[f"{wf}_Clean"] = float(not np.array_equal(detect_dd_turbo(Y_clean, wf, perm, inv_perm)[0], cw_b))
        # Exact Genie: gift true per-antenna PN phi AND true instantaneous jammer vector J_mat[:, n]!
        Yg0 = Y_slo * D_slo.conj()
        Yg_proj = np.zeros_like(Yg0)
        for n in range(N_SUB):
            jn = J_mat[:, n]
            jn = jn / np.linalg.norm(jn)
            Yg_proj[:, n] = Yg0[:, n] - jn * np.vdot(jn, Yg0[:, n])
        out[f"{wf}_GeniePN"] = float(not np.array_equal(detect_dd_turbo(Yg_proj, wf, perm, inv_perm)[0], cw_b))

        psi0, kap_h = blind_block_init_and_allan_kappa(Y_slo, blk=8)

        if wf == "afdm":
            for W in SLIDE_WS:
                Yw = np.zeros_like(Y_slo)
                for st in range(0, N_SUB, W):
                    ed = min(N_SUB, st + W)
                    Yb = Y_slo[:, st:ed]
                    _, Vb = np.linalg.eigh((Yb @ Yb.conj().T) / (ed - st))
                    ub = Vb[:, -1:]
                    Yw[:, st:ed] = Yb - ub @ (ub.conj().T @ Yb)
                out[f"afdm_Slide_W{W}"] = float(not np.array_equal(detect_dd_turbo(Yw, "afdm", perm, inv_perm)[0], cw_b))

            for a_reg in ISO_ALPHAS:
                pi1 = run_iso_gn(Y_slo, psi0, kap_h, a_reg)
                Ydi1 = Y_slo * np.exp(-1j * pi1)
                _, Vi1 = np.linalg.eigh((Ydi1 @ Ydi1.conj().T) / N_SUB)
                bi1, Yhat_i = detect_dd_turbo((np.eye(B_ANT) - Vi1[:, -1:] @ Vi1[:, -1:].conj().T) @ Ydi1, "afdm", perm, inv_perm)
                if not np.array_equal(bi1, cw_b):
                    pi2 = run_iso_gn(Y_slo - np.exp(1j * pi1) * Yhat_i, pi1, kap_h, max(a_reg * 0.25, 0.05))
                    Ydi2 = Y_slo * np.exp(-1j * pi2)
                    _, Vi2 = np.linalg.eigh((Ydi2 @ Ydi2.conj().T) / N_SUB)
                    bi1, _ = detect_dd_turbo((np.eye(B_ANT) - Vi2[:, -1:] @ Vi2[:, -1:].conj().T) @ Ydi2, "afdm", perm, inv_perm)
                out[f"afdm_Iso_a{a_reg}"] = float(not np.array_equal(bi1, cw_b))
        else:
            # Also run best W=8 Slide and Iso_a1.0 + Iso_a10.0 on OFDM & SC-FDE!
            Yw = np.zeros_like(Y_slo)
            for st in range(0, N_SUB, 8):
                Yb = Y_slo[:, st:st + 8]
                _, Vb = np.linalg.eigh((Yb @ Yb.conj().T) / 8.0)
                ub = Vb[:, -1:]
                Yw[:, st:st + 8] = Yb - ub @ (ub.conj().T @ Yb)
            out[f"{wf}_Slide_W8"] = float(not np.array_equal(detect_dd_turbo(Yw, wf, perm, inv_perm)[0], cw_b))
            for a_reg in [1.0, 10.0]:
                pi1 = run_iso_gn(Y_slo, psi0, kap_h, a_reg)
                Ydi1 = Y_slo * np.exp(-1j * pi1)
                _, Vi1 = np.linalg.eigh((Ydi1 @ Ydi1.conj().T) / N_SUB)
                bi1, Yhat_i = detect_dd_turbo((np.eye(B_ANT) - Vi1[:, -1:] @ Vi1[:, -1:].conj().T) @ Ydi1, wf, perm, inv_perm)
                if not np.array_equal(bi1, cw_b):
                    pi2 = run_iso_gn(Y_slo - np.exp(1j * pi1) * Yhat_i, pi1, kap_h, max(a_reg * 0.25, 0.05))
                    Ydi2 = Y_slo * np.exp(-1j * pi2)
                    _, Vi2 = np.linalg.eigh((Ydi2 @ Ydi2.conj().T) / N_SUB)
                    bi1, _ = detect_dd_turbo((np.eye(B_ANT) - Vi2[:, -1:] @ Vi2[:, -1:].conj().T) @ Ydi2, wf, perm, inv_perm)
                out[f"{wf}_Iso_a{a_reg}"] = float(not np.array_equal(bi1, cw_b))

        # Proposed Aniso-KPS (1-pass and R3 2-pass) on ALL waveforms!
        pa1 = run_aniso_kps(Y_slo, psi0, kap_h)
        Yda1 = Y_slo * np.exp(-1j * pa1)
        _, Va1 = np.linalg.eigh((Yda1 @ Yda1.conj().T) / N_SUB)
        ba1, Yhat_a = detect_dd_turbo((np.eye(B_ANT) - Va1[:, -1:] @ Va1[:, -1:].conj().T) @ Yda1, wf, perm, inv_perm)
        out[f"{wf}_Aniso1p"] = float(not np.array_equal(ba1, cw_b))
        ba2 = ba1
        if not np.array_equal(ba1, cw_b):
            pa2 = run_aniso_kps(Y_slo - np.exp(1j * pa1) * Yhat_a, pa1, kap_h)
            Yda2 = Y_slo * np.exp(-1j * pa2)
            _, Va2 = np.linalg.eigh((Yda2 @ Yda2.conj().T) / N_SUB)
            ba2, _ = detect_dd_turbo((np.eye(B_ANT) - Va2[:, -1:] @ Va2[:, -1:].conj().T) @ Yda2, wf, perm, inv_perm)
        out[f"{wf}_AnisoR3"] = float(not np.array_equal(ba2, cw_b))

    return out


if __name__ == "__main__":
    t0 = time.time()
    verify_rasekh_madhow_anchor()
    n_frames = 32
    jsr_db = 30.0
    kappa = 3.0e-3
    for snr_db in [25.0, 29.0, 33.0]:
        tasks = [(80000 + int(snr_db) * 1000 + f, snr_db, jsr_db, kappa) for f in range(n_frames)]
        with ProcessPoolExecutor(max_workers=16) as ex:
            rows = list(ex.map(sim_one_frame, tasks))
        mean_k = {k: float(np.mean([r[k] for r in rows])) for k in rows[0]}
        best_slide = min(mean_k[f"afdm_Slide_W{W}"] for W in SLIDE_WS)
        best_iso = min(mean_k[f"afdm_Iso_a{a}"] for a in ISO_ALPHAS)
        iso_grid_str = " ".join(f"{a}:{mean_k[f'afdm_Iso_a{a}']:.3f}" for a in ISO_ALPHAS)
        print(f"\n=== SNR = {snr_db:.1f} dB (n={n_frames}, JSR=+{jsr_db:.0f} dB, kappa={kappa:.1e}) ===")
        print(f"  AFDM  : Clean={mean_k['afdm_Clean']:.3f} GeniePN={mean_k['afdm_GeniePN']:.3f} | "
              f"BestSlideR1={best_slide:.3f} | BestIsoR1={best_iso:.3f} [{iso_grid_str}] | "
              f"Aniso1p={mean_k['afdm_Aniso1p']:.3f} AnisoR3={mean_k['afdm_AnisoR3']:.3f}")
        for wf_lbl, wf_k in [("OFDM_C", "ofdm"), ("SC-FDE", "scfde"), ("OTFS  ", "otfs")]:
            print(f"  {wf_lbl}: Clean={mean_k[f'{wf_k}_Clean']:.3f} GeniePN={mean_k[f'{wf_k}_GeniePN']:.3f} | "
                  f"SlideW8={mean_k[f'{wf_k}_Slide_W8']:.3f} Iso1={mean_k[f'{wf_k}_Iso_a1.0']:.3f} Iso10={mean_k[f'{wf_k}_Iso_a10.0']:.3f} | "
                  f"Aniso1p={mean_k[f'{wf_k}_Aniso1p']:.3f} AnisoR3={mean_k[f'{wf_k}_AnisoR3']:.3f}")
    print(f"\nTotal d8 probe elapsed: {time.time() - t0:.2f}s")
