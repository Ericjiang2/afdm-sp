import time
import numpy as np

t0 = time.time()

# Probe P4h: 4Rx (Nr=4) Continuous Fractional-Delay RRC (beta=0.25) + Rate-1/2 QC-LDPC Coded FER!
# Tests:
#   1. Continuous fractional delays tau_{1,p}, tau_{2,q} in [0, l_max] with bandlimited RC (beta=0.25) filter!
#   2. P1 = 4 desired paths, P2 = 5 > Nr = 4 uncoordinated co-channel doubly-dispersive interferer paths!
#   3. Exact Rate-1/2 QC-LDPC coded FER across SNR = [5, 7, 9, 11] dB at INR = 15 dB:
#      - GivenPrior_H2 (exact C_z + 2-iter LDPC-Turbo)
#      - BlindWeyl_Frac (100% prior-free Fractional-Weyl Blind Subspace EM + 2-iter LDPC-Turbo)
#      - Spatial_IRC_Turbo (3GPP TS 38.214 spatial covariance + R1 diag load + R3 2-iter LDPC-Turbo)
#      - FreqPRB_IRC_Turbo (3GPP Rel-18 Enh-IRC PRB frequency covariance + R1 window + R3 2-iter LDPC-Turbo)
#      - ST_FIR_IRC_Turbo (Space-time multi-tap FIR covariance + R1 tap order + R3 2-iter LDPC-Turbo)

N = 192
Nr = 4
P1 = 4
P2 = 5
l_max = 4.0
k_rc = 3           # [-3 .. l_max+3] -> tap indices 0 .. 10 (total L_tap = 11 << N = 192!)
L_tap_max = int(l_max) + 2 * k_rc  # 10
nu_max = 2.0
beta_rc = 0.25

# With tap span 0..10, set C_af = 5 -> Q_guard = 5*10 + 4 = 54? Wait: for k_rc=2..3, main energy (>99%) is within +-2 taps of tau in [1, 5] -> taps [0..7]!
# Let's check exact tap support: put tau_1, tau_2 in [1.5, 4.5] so causal taps m in [0 .. 6] capture >99.6% of RC(m - tau) energy without negative-lag wrap!
# Wait: even better, standard CP/CPP length L_cp = 8 covers causal filter delay offset d0 = 2 plus tau in [0, 4] plus +2 right tail -> m in [0 .. 8] with ZERO truncation bias!
d0_rc = 2.0  # causal filter group-delay offset so tau_eff = d0_rc + tau in [2.0, 6.0], taps m in [0 .. 8]!
L_cp = 8
C_af = 5
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T


def rc_pulse(x, beta=beta_rc):
    """Exact raised-cosine pulse rc_beta(x)."""
    x = np.asarray(x, dtype=float)
    s = np.sinc(x)
    den = 1.0 - (2.0 * beta * x) ** 2
    out = np.where(np.abs(den) < 1e-8, (np.pi / 4.0) * np.sinc(1.0 / (2.0 * beta)), s * np.cos(np.pi * beta * x) / np.where(np.abs(den) < 1e-8, 1.0, den))
    return out


# Pilot & guard geometry at N=192, L_cp=8, C_af=5:
# Max DAFT shift = C_af * L_cp + ceil(nu_max) + 2 = 40 + 4 = 44?
# Wait: at N = 256, Q_guard = 44 -> 89 guard bins, leaving Nd = 166 -> 160 data bins (640 LDPC bits, Z=32)!
# Let's use N = 256 so guard overhead is realistic (96/256 -> or at N=512 it's 17%) and Nd = 160 = 20*32 bits!
N = 256
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

# Check pilot & data DAFT support:
# Pilot at p = 46; channel shifts m in [0..8], nu in [-2..2] -> shift (5*m + nu) in [-2 .. 42] -> pilot lands in [4 .. 48]!
# Guard mask [0 .. 95] (96 bins): data in [96 .. 255] (Nd = 160 exact!).
# Data shifts (k - (5*m + nu)) mod 256:
#   - from k=96 shifted down by max 42 -> lands at 54 (100% clear of [4..48]!)
#   - from k=255 shifted down -> 213..257 mod 256 -> max wrap to 1 (100% clear of [4..48]!)
pilot_pos = 46
guard_mask = np.zeros(N, dtype=bool)
guard_mask[:96] = True
obs_p_af = np.arange(4, 49)  # 45 data-free pilot observation bins!
data_idx = np.where(~guard_mask)[0]
Nd = len(data_idx)  # 160 symbols = 640 coded bits!
Mp = len(obs_p_af)
A_op = A_mat[obs_p_af, :]
P_op_Nr = np.kron(np.eye(Nr), A_op)

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


# Rate-1/2 QC-LDPC (N_cw = 640, K_cw = 320, Z = 32):
def build_qc_ldpc(Z=32):
    M_cw, N_cw = 10 * Z, 20 * Z
    H = np.zeros((M_cw, N_cw), dtype=np.uint8)
    rng_c = np.random.default_rng(20261205)
    for cb in range(10):
        rows_b = rng_c.choice(10, size=3, replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(10):
        for z in range(Z):
            H[rb * Z + z, (10 + rb) * Z + z] = 1
            if rb + 1 < 10:
                H[(rb + 1) * Z + z, (10 + rb) * Z + ((z + 5) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    return H, chk_r, var_c


H_LDPC, CHK_R, VAR_C = build_qc_ldpc(32)
M_CW, N_CW = H_LDPC.shape
K_CW = N_CW - M_CW
ROW_EDGES = [np.where(CHK_R == r)[0] for r in range(M_CW)]
MAX_DEG_C = max(len(e) for e in ROW_EDGES)
E_CNT = len(CHK_R)
ROW_MAT = np.full((M_CW, MAX_DEG_C), E_CNT, dtype=int)
for r, edges in enumerate(ROW_EDGES):
    ROW_MAT[r, : len(edges)] = edges


def ldpc_encode(info_bits):
    s = (H_LDPC[:, :K_CW] @ info_bits) % 2
    p = np.zeros(M_CW, dtype=np.uint8)
    Z = 32
    for rb in range(10):
        rhs = s[rb * Z : (rb + 1) * Z].copy()
        if rb > 0:
            rhs ^= p[(rb - 1) * Z : rb * Z][(np.arange(Z) + 5) % Z]
        p[rb * Z : (rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_bp_decode(llr_ch, n_iter=18):
    c2v = np.zeros(E_CNT + 1, dtype=float)
    llr_post = llr_ch.copy()
    valid = ROW_MAT < E_CNT
    for _ in range(n_iter):
        v2c = np.clip(llr_post[VAR_C] - c2v[:E_CNT], -30.0, 30.0)
        t_pad = np.ones(E_CNT + 1, dtype=float)
        t_pad[:E_CNT] = np.tanh(0.5 * v2c)
        T_row = t_pad[ROW_MAT]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, MAX_DEG_C):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, MAX_DEG_C - 1 - j] = suff[:, MAX_DEG_C - j] * T_row[:, MAX_DEG_C - j]
        new_c2v_mat = 2.0 * np.arctanh(np.clip(pref * suff, -0.999999, 0.999999))
        c2v_new = np.zeros(E_CNT, dtype=float)
        c2v_new[ROW_MAT[valid]] = new_c2v_mat[valid]
        c2v[:E_CNT] = 0.85 * c2v_new + 0.15 * c2v[:E_CNT]
        llr_ext = np.bincount(VAR_C, weights=c2v[:E_CNT], minlength=N_CW)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H_LDPC @ hard) % 2) == 0):
            return hard, llr_post, llr_ext, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, llr_post - llr_ch, bool(np.all(((H_LDPC @ hard) % 2) == 0))


m_taps = np.arange(L_cp + 1)  # 0 .. 8


def make_desired_frac_nr(rng):
    # Continuous fractional delays tau in [0, l_max] (shifted by causal filter center d0_rc = 2.0 -> [2.0, 6.0])
    taus = np.sort(rng.uniform(0.0, l_max, size=P1))
    taus[0] = rng.uniform(0.0, 0.4)  # quasi-synchronized desired user within half chip
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P1)
    dopplers = nu_max * np.cos(angles)
    pdp = np.exp(-0.20 * taus)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P1) + 1j * rng.standard_normal(P1))
    H_t = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for tau_i, nu_i, g_i, th_i in zip(taus, dopplers, gains, angles):
        w_rc = rc_pulse(m_taps - (d0_rc + tau_i))
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        vec_r = np.array([np.exp(1j * np.pi * r * np.sin(th_i)) for r in range(Nr)]) + 0.2 * (
            rng.standard_normal(Nr) + 1j * rng.standard_normal(Nr)
        )
        vec_r /= np.linalg.norm(vec_r) / np.sqrt(Nr)
        for m_l, w_m in enumerate(w_rc):
            if abs(w_m) < 1e-5:
                continue
            src = (n_idx - m_l) % N
            cpp = np.where(n_idx < m_l, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - m_l))), 1.0)
            for r in range(Nr):
                H_t[r][n_idx, src] += g_i * vec_r[r] * w_m * cpp * dop
    return H_t


def make_interferer_frac_nr(rng, P_int):
    # Continuous fractional delays + asynchronous timing offset + random CFO, true linear convolution!
    L_in = N + L_cp
    taus = np.sort(rng.uniform(0.0, l_max, size=P2))
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P2)
    cfo = rng.uniform(-1.5, 1.5)
    dopplers = cfo + nu_max * np.cos(angles)
    pdp = np.exp(-0.12 * taus)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P2) + 1j * rng.standard_normal(P2))
    H2_lin = [np.zeros((N, L_in), dtype=complex) for _ in range(Nr)]
    for tau_i, nu_i, g_i, th_i in zip(taus, dopplers, gains, angles):
        w_rc = rc_pulse(m_taps - (d0_rc + tau_i))
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        vec_r = np.array([np.exp(1j * np.pi * r * np.sin(th_i)) for r in range(Nr)]) + 0.25 * (
            rng.standard_normal(Nr) + 1j * rng.standard_normal(Nr)
        )
        vec_r /= np.linalg.norm(vec_r) / np.sqrt(Nr)
        for m_l, w_m in enumerate(w_rc):
            if abs(w_m) < 1e-5:
                continue
            col = n_idx + L_cp - m_l
            for r in range(Nr):
                H2_lin[r][n_idx, col] += g_i * vec_r[r] * w_m * dop
    s2 = np.sqrt(P_int) * QAM16[rng.integers(0, 16, size=L_in)]
    z_t = [H2_lin[r] @ s2 for r in range(Nr)]
    return H2_lin, z_t


# Off-grid Fractional-Delay + Continuous-Doppler Whitened NOMP for H1!
tau_grid_1 = np.linspace(0.0, l_max, 17)  # 0.25-chip grid + fine polish!
nu_grid_1 = np.linspace(-nu_max - 0.2, nu_max + 0.2, 33)


def atom_h1_frac(tau_c, nu_c, s_p):
    w_rc = rc_pulse(m_taps - (d0_rc + tau_c))
    dop = np.exp(-1j * 2.0 * np.pi * nu_c * n_idx / N)
    acc = np.zeros(N, dtype=complex)
    for m_l, w_m in enumerate(w_rc):
        if abs(w_m) > 1e-5:
            src = (n_idx - m_l) % N
            cpp = np.where(n_idx < m_l, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - m_l))), 1.0)
            acc += w_m * cpp * s_p[src]
    return A_op @ (dop * acc)


def nomp_frac_nr(y_st, Cz_full, pilot_af, max_paths=6):
    y_op = P_op_Nr @ y_st
    C_op = P_op_Nr @ Cz_full @ P_op_Nr.conj().T + 1e-6 * np.eye(Nr * Mp)
    C_op_inv = np.linalg.inv(0.5 * (C_op + C_op.conj().T))
    s_p = AH_mat @ pilot_af

    C_avg = np.zeros((Nr, Nr), dtype=complex)
    for r1 in range(Nr):
        for r2 in range(Nr):
            C_avg[r1, r2] = np.trace(C_op_inv[r1 * Mp : (r1 + 1) * Mp, r2 * Mp : (r2 + 1) * Mp]) / Mp
    C_avg_inv = np.linalg.inv(0.5 * (C_avg + C_avg.conj().T) + 1e-6 * np.eye(Nr))

    U_dict = np.zeros((len(tau_grid_1) * len(nu_grid_1), Mp), dtype=complex)
    idx_map = []
    k_ptr = 0
    for tc in tau_grid_1:
        for nuc in nu_grid_1:
            U_dict[k_ptr] = atom_h1_frac(float(tc), float(nuc), s_p)
            idx_map.append((float(tc), float(nuc)))
            k_ptr += 1
    nrm2_dict = np.sum(np.abs(U_dict) ** 2, axis=1)

    r_op = y_op.copy()
    est_paths = []
    for _ in range(max_paths):
        v_w = C_op_inv @ r_op
        V_r = v_w.reshape(Nr, Mp)
        Rhs_all = U_dict.conj() @ V_r.T
        sc = np.real(np.sum(np.conj(Rhs_all) * (Rhs_all @ C_avg_inv.T), axis=1)) / np.maximum(nrm2_dict, 1e-12)
        best_tau, best_nu = idx_map[int(np.argmax(sc))]

        # Coordinate polish on tau and nu via exact GLRT:
        best_val = -1.0
        for tf in np.linspace(max(0.0, best_tau - 0.20), min(l_max, best_tau + 0.20), 7):
            u = atom_h1_frac(float(tf), best_nu, s_p)
            U_nr = np.kron(np.eye(Nr), u[:, None])
            CU = C_op_inv @ U_nr
            val = float(np.real((CU.conj().T @ r_op).conj().T @ np.linalg.solve(U_nr.conj().T @ CU + 1e-8 * np.eye(Nr), CU.conj().T @ r_op)))
            if val > best_val:
                best_val, best_tau = val, float(tf)
        best_val = -1.0
        for nuf in np.linspace(best_nu - 0.10, best_nu + 0.10, 9):
            u = atom_h1_frac(best_tau, float(nuf), s_p)
            U_nr = np.kron(np.eye(Nr), u[:, None])
            CU = C_op_inv @ U_nr
            val = float(np.real((CU.conj().T @ r_op).conj().T @ np.linalg.solve(U_nr.conj().T @ CU + 1e-8 * np.eye(Nr), CU.conj().T @ r_op)))
            if val > best_val:
                best_val, best_nu = val, float(nuf)

        if best_val < 13.0 and len(est_paths) >= 1:
            break
        est_paths.append((best_tau, best_nu))
        B_mat = np.hstack([np.kron(np.eye(Nr), atom_h1_frac(tp, nup, s_p)[:, None]) for tp, nup in est_paths])
        CB = C_op_inv @ B_mat
        g_hat = np.linalg.solve(B_mat.conj().T @ CB + 1e-4 * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)
        r_op = y_op - B_mat @ g_hat

    B_mat = np.hstack([np.kron(np.eye(Nr), atom_h1_frac(tp, nup, s_p)[:, None]) for tp, nup in est_paths])
    CB = C_op_inv @ B_mat
    g_hat = np.linalg.solve(B_mat.conj().T @ CB + len(est_paths) * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)
    H1_hat = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for ip, (tp, nup) in enumerate(est_paths):
        w_rc = rc_pulse(m_taps - (d0_rc + tp))
        dop = np.exp(-1j * 2.0 * np.pi * nup * n_idx / N)
        for m_l, w_m in enumerate(w_rc):
            if abs(w_m) > 1e-5:
                src = (n_idx - m_l) % N
                cpp = np.where(n_idx < m_l, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - m_l))), 1.0)
                for r in range(Nr):
                    H1_hat[r][n_idx, src] += g_hat[Nr * ip + r] * w_m * cpp * dop
    return H1_hat


# Blind Fractional-Weyl Subspace Learner (handles arbitrary fractional interferer delays!):
def blind_weyl_frac_nr(y_rem, H1_d, var_d, sig2_true, mse_h1=0.02, K_cand=7):
    # Reference center offset L_c = 6 in L_virt = N + 14 (covers relative fractional delays in [-4.5, +4.5] plus +-2 RC taps!)
    L_pad = 14
    tau_center = 7.0
    m_rel = np.arange(-2, 17)  # relative integer taps
    L_virt = N + L_pad

    sig_eff = max(sig2_true + mse_h1, 1e-4)
    sv = np.sqrt(np.maximum(var_d, 0.0))
    Ad = H1_d * sv[None, :]
    Kd = sig_eff * np.eye(Ad.shape[1]) + Ad.conj().T @ Ad
    B_inv = (np.eye(Nr * N, dtype=complex) - Ad @ np.linalg.solve(Kd, Ad.conj().T)) / sig_eff
    B_inv = 0.5 * (B_inv + B_inv.conj().T)
    B_inv_y = B_inv @ y_rem
    quad_base = float(np.real(np.vdot(y_rem, B_inv_y)))
    B_blocks = [[B_inv[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] for r2 in range(Nr)] for r1 in range(Nr)]
    by_b = [B_inv_y[r * N : (r + 1) * N] for r in range(Nr)]

    def build_path_op(dtau):
        # Returns (taps_idx, weights) for fractional relative delay dtau around tau_center!
        pos = tau_center + dtau
        m0 = int(np.round(pos))
        ms = np.arange(max(0, m0 - 3), min(L_pad, m0 + 3) + 1)
        ws = rc_pulse(ms - pos)
        keep = np.abs(ws) > 1e-4
        return ms[keep], ws[keep]

    def build_H2(plist):
        Hs = [np.zeros((N, L_virt), dtype=complex) for _ in range(Nr)]
        for dtau, dnu, gv in plist:
            ms, ws = build_path_op(dtau)
            dp = np.exp(-1j * 2.0 * np.pi * dnu * n_idx / N)
            for m_l, w_m in zip(ms, ws):
                c = n_idx + L_pad - m_l
                for r in range(Nr):
                    Hs[r][n_idx, c] += gv[r] * w_m * dp
        return np.vstack(Hs)

    def apply_op_vec(dtau, dnu, vec_s):
        ms, ws = build_path_op(dtau)
        acc = np.zeros(N, dtype=complex)
        for m_l, w_m in zip(ms, ws):
            acc += w_m * vec_s[n_idx + L_pad - m_l]
        return np.exp(-1j * 2.0 * np.pi * dnu * n_idx / N) * acc

    def nll(plist):
        Hm = build_H2(plist)
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ (B_inv @ Hm)
        Ls = np.linalg.cholesky(0.5 * (S + S.conj().T))
        v = np.linalg.solve(Ls, Hm.conj().T @ B_inv_y)
        return 2.0 * float(np.sum(np.log(np.real(np.diag(Ls))))) + quad_base - float(np.real(np.vdot(v, v)))

    def em_ref(plist, n_it=3):
        pc = list(plist)
        for _ in range(n_it):
            Hm = build_H2(pc)
            BH = B_inv @ Hm
            S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
            S_inv = np.linalg.inv(0.5 * (S + S.conj().T))
            mu_s = S_inv @ (Hm.conj().T @ B_inv_y)
            Kp = len(pc)
            # Precompute shifted posterior vectors and S_inv filtered blocks per path q:
            ops = [build_path_op(p[0]) for p in pc]
            dps = [np.exp(-1j * 2.0 * np.pi * p[1] * n_idx / N) for p in pc]
            u_mu = []
            # Also compute T_q @ S_inv_half! Let's use Cholesky/eig of S_inv or direct matrix T_q (N x L_virt)!
            T_mats = []
            for q in range(Kp):
                ms, ws = ops[q]
                Tq = np.zeros((N, L_virt), dtype=complex)
                for m_l, w_m in zip(ms, ws):
                    Tq[n_idx, n_idx + L_pad - m_l] += w_m * dps[q]
                T_mats.append(Tq)
                u_mu.append(Tq @ mu_s)

            Mg = np.zeros((Nr * Kp, Nr * Kp), dtype=complex)
            Rg = np.zeros(Nr * Kp, dtype=complex)
            TS_list = [Tq @ S_inv for Tq in T_mats]
            for q1 in range(Kp):
                for r1 in range(Nr):
                    Rg[Nr * q1 + r1] = np.vdot(u_mu[q1], by_b[r1])
                for q2 in range(Kp):
                    # E[(T_q2 s)(T_q1 s)^H] = u_mu[q2] u_mu[q1]^H + T_q2 S_inv T_q1^H!
                    WT = (np.outer(u_mu[q2], np.conj(u_mu[q1])) + TS_list[q2] @ T_mats[q1].conj().T).T
                    for r1 in range(Nr):
                        for r2 in range(Nr):
                            Mg[Nr * q1 + r1, Nr * q2 + r2] = np.sum(B_blocks[r1][r2] * WT)
            gs = np.linalg.solve(Mg + 1e-5 * np.eye(Nr * Kp), Rg)
            pc = [(pc[q][0], pc[q][1], gs[Nr * q : Nr * (q + 1)]) for q in range(Kp)]

            # Coordinate polish on dtau (for q>=0; q=0 in [-0.5, 0.5]) and dnu (for q>=1):
            Hm2 = build_H2(pc)
            w_tot = B_inv_y - (B_inv @ Hm2) @ mu_s
            for q in range(Kp):
                dtq, dnuq, gq = pc[q]
                uq_vec = np.concatenate([gq[r] * apply_op_vec(dtq, dnuq, mu_s) for r in range(Nr)])
                wno = w_tot + B_inv @ uq_vec
                w_proj = sum(np.conj(gq[r]) * wno[r * N : (r + 1) * N] for r in range(Nr))
                # Polish dtau:
                if q == 0:
                    t_cands = np.linspace(-0.45, 0.45, 7)
                else:
                    t_cands = np.linspace(max(-l_max, dtq - 0.35), min(l_max, dtq + 0.35), 7)
                best_t, best_sc = dtq, -1e18
                for tc in t_cands:
                    u_try = apply_op_vec(float(tc), dnuq, mu_s)
                    # Maximize 2 Re <w_proj, u_try> - ||g||^2_B ||u_try||^2 approx:
                    val = 2.0 * float(np.real(np.vdot(u_try, w_proj))) - float(np.linalg.norm(gq) ** 2 / sig_eff) * float(np.vdot(u_try, u_try).real) * 0.25
                    if val > best_sc:
                        best_sc, best_t = val, float(tc)
                dtq = best_t
                if q >= 1:
                    u_base = apply_op_vec(dtq, 0.0, mu_s)
                    cn = w_proj * np.conj(u_base)
                    fl = np.linspace(dnuq - 0.12, dnuq + 0.12, 11)
                    scf = np.real(np.exp(+1j * 2.0 * np.pi * fl[:, None] * n_idx[None, :] / N) @ cn)
                    dnuq = float(fl[int(np.argmax(scf))])
                pc[q] = (dtq, dnuq, gq)
        return pc

    frac_keep = max(float(np.real(np.trace(B_inv)) * sig_eff) / (Nr * N), 0.25)
    Zp = np.vstack([sig_eff * by_b[r] for r in range(Nr)])
    R0 = (Zp @ Zp.conj().T) / (N * frac_keep)
    ev0, U0 = np.linalg.eigh(R0)
    tot_p = max(float(np.sum(np.maximum(ev0, 0.0))), 1e-2)
    g0 = U0[:, -1] * np.sqrt(0.4 * max(ev0[-1], 1e-2))
    paths = [(0.0, 0.0, g0)]
    cur_nll = nll(paths)

    dtau_grid = np.linspace(-l_max, l_max, 17)  # 0.5-chip coarse grid + fractional polish in EM!
    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 41)
    E_dnu = np.exp(+1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)

    for _ in range(1, K_cand):
        Hm = build_H2(paths)
        BH = B_inv @ Hm
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
        mu_s = np.linalg.solve(0.5 * (S + S.conj().T), Hm.conj().T @ B_inv_y)
        w_res = B_inv_y - BH @ mu_s
        ws = [w_res[r * N : (r + 1) * N] for r in range(Nr)]

        cand_list = []
        for dt_c in dtau_grid:
            u0 = apply_op_vec(float(dt_c), 0.0, mu_s)
            ssh = np.conj(u0)
            cs = [E_dnu @ (ws[r] * ssh) for r in range(Nr)]
            sc = sum(np.abs(c) ** 2 for c in cs)
            for dtp, dnup, _ in paths:
                if abs(dtp - dt_c) < 0.45:
                    sc[np.abs(dnu_grid - dnup) < 0.30] = -1.0
            idx = int(np.argmax(sc))
            gv = np.array([cs[r][idx] for r in range(Nr)])
            gv = 0.35 * np.sqrt(tot_p) * gv / max(np.linalg.norm(gv), 1e-12)
            cand_list.append((float(sc[idx]), (float(dt_c), float(dnu_grid[idx]), gv)))
        cand_list.sort(key=lambda x: -x[0])
        best_try = (cur_nll, None)
        for _, cand in cand_list[:2]:
            pc_try = em_ref(paths + [cand], n_it=2)
            v_try = nll(pc_try)
            if v_try < best_try[0]:
                best_try = (v_try, pc_try)
        if best_try[1] is not None and best_try[0] < cur_nll - 3.0:
            paths = best_try[1]
            cur_nll = best_try[0]
        else:
            break

    paths = em_ref(paths, n_it=3)
    Hm = build_H2(paths)
    return Hm @ Hm.conj().T + sig2_true * np.eye(Nr * N)


def bits_llr_to_qam_prior(llr_prior):
    L = np.clip(llr_prior.reshape(Nd, 4), -20.0, 20.0)
    log_p = -L @ BITS16.T
    log_p -= np.max(log_p, axis=1, keepdims=True)
    prob = np.exp(log_p)
    prob /= np.sum(prob, axis=1, keepdims=True)
    mean_d = prob @ QAM16
    var_d = np.maximum(np.sum(prob * (np.abs(QAM16[None, :] - mean_d[:, None]) ** 2), axis=1), 1e-4)
    return mean_d, var_d


def lmmse_demap_llrs(H1_d_st, res_p_st, C_z_full, mean_d, var_d, llr_prior_bits):
    res_d_st = res_p_st - H1_d_st @ mean_d
    C_z_inv = np.linalg.inv(0.5 * (C_z_full + C_z_full.conj().T))
    CH = C_z_inv @ H1_d_st
    G = H1_d_st.conj().T @ CH
    rhs = CH.conj().T @ res_d_st
    sv = np.sqrt(np.maximum(var_d, 1e-6))
    M_sym = np.eye(Nd) + (sv[:, None] * G) * sv[None, :]
    M_inv = np.linalg.inv(0.5 * (M_sym + M_sym.conj().T))
    post_var = (sv**2) * np.real(np.diag(M_inv))
    post_mean = mean_d + sv * (M_inv @ (sv * rhs))

    inv_ext = np.maximum(1.0 / np.maximum(post_var, 1e-6) - 1.0 / np.maximum(var_d, 1e-6), 1e-4)
    v_ext = 1.0 / inv_ext
    z_ext = v_ext * (post_mean / np.maximum(post_var, 1e-6) - mean_d / np.maximum(var_d, 1e-6))

    L_pri = np.clip(llr_prior_bits.reshape(Nd, 4), -20.0, 20.0)
    log_pri_sym = -L_pri @ BITS16.T
    metric = -np.abs(z_ext[:, None] - QAM16[None, :]) ** 2 / v_ext[:, None] + log_pri_sym
    llr_demap_ext = np.zeros((Nd, 4), dtype=float)
    for b in range(4):
        m0 = metric[:, BITS16[:, b] == 0]
        m1 = metric[:, BITS16[:, b] == 1]
        max0 = np.max(m0, axis=1) + np.log(np.sum(np.exp(m0 - np.max(m0, axis=1, keepdims=True)), axis=1))
        max1 = np.max(m1, axis=1) + np.log(np.sum(np.exp(m1 - np.max(m1, axis=1, keepdims=True)), axis=1))
        llr_demap_ext[:, b] = np.clip((max0 - max1) - L_pri[:, b], -25.0, 25.0)
    return llr_demap_ext.ravel()


FNr = np.kron(np.eye(Nr), F_mat)


def cov_prb_nr(res_st, W_f=8):
    R_f = np.vstack([F_mat @ res_st[r * N : (r + 1) * N] for r in range(Nr)])
    blocks = []
    for k in range(N):
        idx = (np.arange(k - W_f // 2, k + W_f // 2 + 1)) % N
        W = R_f[:, idx]
        Rk = (W @ W.conj().T) / len(idx) + 0.05 * np.eye(Nr)
        blocks.append(Rk)
    C_f = np.zeros((Nr * N, Nr * N), dtype=complex)
    for r1 in range(Nr):
        for r2 in range(Nr):
            C_f[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] = np.diag([b[r1, r2] for b in blocks])
    return FNr.conj().T @ C_f @ FNr


def cov_st_fir_nr(res_st, L_lag=5):
    rs = [res_st[r * N : (r + 1) * N] for r in range(Nr)]
    C = np.zeros((Nr * N, Nr * N), dtype=complex)
    for r1 in range(Nr):
        for r2 in range(Nr):
            B = np.zeros((N, N), dtype=complex)
            for d in range(-L_lag, L_lag + 1):
                if d >= 0:
                    val = np.vdot(rs[r2][: N - d], rs[r1][d:]) / (N - d)
                    idx = np.arange(N - d)
                    B[idx + d, idx] = val * (1.0 - 0.1 * abs(d))
                else:
                    dd = -d
                    val = np.vdot(rs[r2][dd:], rs[r1][: N - dd]) / (N - dd)
                    idx = np.arange(N - dd)
                    B[idx, idx + dd] = val * (1.0 - 0.1 * dd)
            C[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] = B
    ev, U = np.linalg.eigh(0.5 * (C + C.conj().T))
    return (U * np.maximum(ev, 0.05)[None, :]) @ U.conj().T


# Quick 12-frame paired sweep across SNR = [5, 7, 9, 11] dB at INR = 15 dB:
SNR_LIST = [5.0, 7.0, 9.0, 11.0]
INR_dB = 15.0
N_FRAMES = 10
pilot_ratio = 0.28

arms = ["GivenPrior_H2", "BlindWeyl_Frac", "Spatial_IRC_Turbo", "FreqPRB_IRC_Turbo", "ST_FIR_IRC_Turbo"]
fer_tab = {a: [] for a in arms}
ber_tab = {a: [] for a in arms}

for snr_db in SNR_LIST:
    rng = np.random.default_rng(9100 + int(snr_db * 10))
    SNR_lin = 10.0 ** (snr_db / 10.0)
    sigma2 = 1.0 / SNR_lin
    P_int = sigma2 * (10.0 ** (INR_dB / 10.0))
    Ep = pilot_ratio * N
    Ed = (1.0 - pilot_ratio) * N / Nd

    f_cnt = {a: 0 for a in arms}
    b_cnt = {a: 0.0 for a in arms}

    for fn in range(N_FRAMES):
        info_bits = rng.integers(0, 2, size=K_CW, dtype=np.uint8)
        cw_bits = ldpc_encode(info_bits)
        sym_idx = (cw_bits[0::4] << 3) | (cw_bits[1::4] << 2) | (cw_bits[2::4] << 1) | cw_bits[3::4]
        x_d = QAM16[sym_idx]

        x_af = np.zeros(N, dtype=complex)
        x_af[pilot_pos] = np.sqrt(Ep)
        x_af[data_idx] = np.sqrt(Ed) * x_d
        s1 = AH_mat @ x_af
        pilot_only_af = np.zeros(N, dtype=complex)
        pilot_only_af[pilot_pos] = np.sqrt(Ep)
        s_p = AH_mat @ pilot_only_af

        H1_t = make_desired_frac_nr(rng)
        H2_lin, z_t = make_interferer_frac_nr(rng, P_int)
        w_t = [np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N)) for _ in range(Nr)]
        y_t = [H1_t[r] @ s1 + z_t[r] + w_t[r] for r in range(Nr)]
        y_st = np.concatenate(y_t)

        H2_st = np.vstack(H2_lin)
        Cz_true = P_int * (H2_st @ H2_st.conj().T) + sigma2 * np.eye(Nr * N)

        # Unbiased order-statistic spatial init on quiet guard bins (25/45 -> chi2_8 truncated factor 0.61 -> 1.64x):
        Yg_op = np.vstack([(A_mat @ y_t[r])[obs_p_af] for r in range(Nr)])
        quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:25]
        R_spat0 = 1.64 * (Yg_op[:, quiet] @ Yg_op[:, quiet].conj().T) / len(quiet) + sigma2 * np.eye(Nr)
        Cz_spat0 = np.kron(R_spat0, np.eye(N))

        H1_0_spat = nomp_frac_nr(y_st, Cz_spat0, pilot_only_af)

        for a in arms:
            if a == "GivenPrior_H2":
                Cz_cur = Cz_true
                H1_hat = nomp_frac_nr(y_st, Cz_cur, pilot_only_af)
            elif a == "BlindWeyl_Frac":
                res_p0 = np.concatenate([y_t[r] - H1_0_spat[r] @ s_p for r in range(Nr)])
                H1_d0 = np.vstack([H1_0_spat[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                Cz_cur = blind_weyl_frac_nr(res_p0, H1_d0, np.ones(Nd), sigma2, mse_h1=0.025, K_cand=6)
                H1_hat = nomp_frac_nr(y_st, Cz_cur, pilot_only_af)
            else:
                Cz_cur = Cz_spat0
                H1_hat = H1_0_spat

            mean_d = np.zeros(Nd, dtype=complex)
            var_d = np.ones(Nd)
            llr_pri = np.zeros(N_CW)
            # 2 outer LDPC-Turbo iterations for ALL methods (R3 parity!):
            for it_outer in range(2):
                res_p = np.concatenate([y_t[r] - H1_hat[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_hat[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                llr_ext_eq = lmmse_demap_llrs(H1_d, res_p, Cz_cur, mean_d, var_d, llr_pri)
                hard_cw, llr_post, llr_ext_dec, ok = ldpc_bp_decode(llr_ext_eq, n_iter=18)
                if ok or it_outer == 1:
                    break
                llr_pri = np.clip(0.75 * llr_ext_dec, -15.0, 15.0)
                mean_d, var_d = bits_llr_to_qam_prior(llr_pri)
                res_soft = res_p - H1_d @ mean_d
                if a == "Spatial_IRC_Turbo":
                    Rm = res_soft.reshape(Nr, N)
                    Rs = (Rm @ Rm.conj().T) / N + 0.03 * np.eye(Nr)
                    Cz_cur = np.kron(Rs, np.eye(N))
                    H1_hat = nomp_frac_nr(y_st, Cz_cur, pilot_only_af)
                elif a == "FreqPRB_IRC_Turbo":
                    Cz_cur = cov_prb_nr(res_soft, W_f=9)
                    H1_hat = nomp_frac_nr(y_st, Cz_cur, pilot_only_af)
                elif a == "ST_FIR_IRC_Turbo":
                    Cz_cur = cov_st_fir_nr(res_soft, L_lag=5)
                    H1_hat = nomp_frac_nr(y_st, Cz_cur, pilot_only_af)

            info_hat = hard_cw[:K_CW]
            if not np.array_equal(info_hat, info_bits):
                f_cnt[a] += 1
            b_cnt[a] += float(np.mean(info_hat != info_bits))

    for a in arms:
        fer_tab[a].append(f_cnt[a] / N_FRAMES)
        ber_tab[a].append(b_cnt[a] / N_FRAMES)
    print(f"SNR={snr_db:4.1f} dB | " + " | ".join(f"{a[:11]}: FER={fer_tab[a][-1]:.2f} (BER={ber_tab[a][-1]:.3f})" for a in arms), flush=True)

print(f"\nElapsed: {time.time() - t0:.1f}s")
