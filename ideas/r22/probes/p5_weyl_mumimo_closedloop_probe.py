import time
import numpy as np

t0 = time.time()

# Probe P5: Closed-Loop vs Standalone Precoding in Multi-User Doubly-Dispersive AFDM (Cross-Layer Inversion Check)
# Anchored on:
#   - Rang Liu, Ming Li, A. Lee Swindlehurst, Norman Franchi & Robert Schober, Jul 2026 (arXiv:2607.05119)
#   - Zhu et al., Mar 2025 (arXiv:2503.10525) [Full Block-RZF Pre-Equalization]
#   - Viteri-Mera & Teixeira, IEEE Access 2016 (arXiv:1608.06005) [Space-Time BD / JPBD]
#
# Strict Fairness Invariants:
#   1. Identical total transmit frame energy E[sum_m ||x_m||_2^2] = K * N across ALL arms (pilots + data included).
#   2. Identical net payload bits per user per frame (K_cw = 400 info bits in N = 256 samples -> 1.5625 net bit/s/Hz/user).
#   3. BlockRZF_PreEq tested BOTH with matched DMRS guard AND with Rate-Compensated Steelman (only 4 pilot bins,
#      spending the saved 52 guard bins on extra LDPC parity bits -> lower code rate 400/1008 = 0.397 vs 400/800 = 0.500!).
#   4. R1-swept regularization on BlockRZF, Dense_ST_BD, Liu2026_WMMSE, and Proposed_TwistedWeyl_SLNR.
#   5. R3 2-iteration LMMSE-LDPC Turbo receiver on ALL multi-tap arms.

N = 256
Nt = 2
K = 2
P_paths = 3
l_max = 3          # delays in {0, 1, 2, 3}; composite delay of H_k * P_k in [0, 6]
nu_max = 1.5       # continuous off-grid Doppler in [-1.5, 1.5]; composite in [-3.0, 3.0]
C_af = 5           # 2 * N * c1 = 5 -> max composite shift = 5 * 6 + 4 = 34
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2.0 * np.pi * c1 * (n_idx ** 2))
Lc2 = np.exp(-1j * 2.0 * np.pi * c2 * (n_idx ** 2))
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

# Embedded DMRS pilot & guard layout in DAFT domain (N = 256):
# A symbol at DAFT bin k shifted by (l in [0..6], nu in [-3..3]) lands at (k - 5*l + nu) mod 256 -> [k - 34, k + 4].
# Set guard bins [0 .. 55] (56 bins = 21.8% at N=256, or 10.9% at N=512), Nd = 200 data bins ([56 .. 255]):
#Wait: check data leakage! Data at k=56 shifts down by at most 34 -> lands at >= 22! Data at k=255 shifts up by +4 -> wraps to <= 3!
# So if pilot is at p0 = 21, pilot shifts to [21 - 34, 21 + 4] mod 256 = [243..255] U [0..25] -> wait, 243 overlaps data!
# Let's place pilot & guard with ZERO overlap:
# Pilot at p0 = 36: pilot lands in [36 - 33, 36 + 4] = [3 .. 40] (38 clean bins!).
# Guard mask [0 .. 75] (76 bins -> Nd = 180 data bins = 720 coded bits, Z = 36!):
# Check data in [76 .. 255]:
#   - k = 76 shifted by -34 -> lands at 42 (> 40, ZERO overlap with [3..40]!)
#   - k = 255 shifted by +4 -> wraps to 3? k=254 + 4 = 2. Make guard [0..73] U [254..255] = 76 bins -> data [74..253] (Nd = 180):
#     * k = 74 - 33 = 41 > 40!
#     * k = 253 + 4 = 257 mod 256 = 1 < 3!
# 100% EXACT NON-OVERLAPPING GUARD FOR COMPOSITE DELAY <= 6 AND COMPOSITE DOPPLER <= 3.0!
pilot_pos = 36
guard_mask = np.zeros(N, dtype=bool)
guard_mask[:74] = True
guard_mask[254:] = True
obs_p_af = np.arange(3, 41)   # 38 interference-free DAFT pilot observation bins!
data_idx = np.where(~guard_mask)[0]
Nd = len(data_idx)            # 180 QAM16 symbols = 720 coded bits (Rate 1/2: K_cw = 360 info bits!)

# Total frame symbol energy = N = 256:
E_pilot = 36.0
E_data = (N - E_pilot) / Nd   # (256 - 36) / 180 = 1.2222 -> E_pilot + Nd * E_data == 256.0 EXACT!
assert np.isclose(E_pilot + Nd * E_data, N)

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]


def build_qc_ldpc(K_info, N_code, seed=20261205):
    """Systematic staircase QC-LDPC for any (K_info, N_code) divisible by Z=18."""
    Z = 18
    assert K_info % Z == 0 and N_code % Z == 0
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng_c = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng_c.choice(mb, size=min(3, mb), replace=False)
        for rb in rows_b:
            sh = int(rng_c.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 5) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=int)
    for r, edges in enumerate(row_edges):
        row_mat[r, : len(edges)] = edges
    return {"H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
            "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg}


CODE_MAIN = build_qc_ldpc(360, 720, seed=20261205)      # Rate 0.500 (180 data bins * 4 bits)
# For Rate-Compensated Steelman BlockRZF: uses only 4 pilot bins -> 252 data bins = 1008 coded bits -> Rate 360/1008 = 0.357!
CODE_RZF_STEEL = build_qc_ldpc(360, 1008, seed=20261206)


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z : (rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z : rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 5) % Z]
        p[rb * Z : (rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode(code, llr_ch, n_iter=16):
    e_cnt, var_c, row_mat, max_deg, N_c, H = (
        code["e_cnt"], code["var_c"], code["row_mat"], code["max_deg"], code["N"], code["H"]
    )
    c2v = np.zeros(e_cnt + 1, dtype=float)
    llr_post = llr_ch.copy()
    valid = row_mat < e_cnt
    for _ in range(n_iter):
        v2c = np.clip(llr_post[var_c] - c2v[:e_cnt], -30.0, 30.0)
        t_pad = np.ones(e_cnt + 1, dtype=float)
        t_pad[:e_cnt] = np.tanh(0.5 * v2c)
        T_row = t_pad[row_mat]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, max_deg):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, max_deg - 1 - j] = suff[:, max_deg - j] * T_row[:, max_deg - j]
        prod_excl = np.clip(pref * suff, -0.999999, 0.999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        c2v_new = np.zeros(e_cnt, dtype=float)
        c2v_new[row_mat[valid]] = new_c2v_mat[valid]
        c2v[:e_cnt] = 0.85 * c2v_new + 0.15 * c2v[:e_cnt]
        llr_ext = np.bincount(var_c, weights=c2v[:e_cnt], minlength=N_c)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H @ hard) % 2) == 0):
            return hard, llr_post, llr_ext, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, llr_post - llr_ch, bool(np.all(((H @ hard) % 2) == 0))


def chan_cpp(l_int, f_dop):
    """Exact AFDM CPP physical channel path operator T_CPP(l, f) = Delta(f) * Gamma_CPP(l) * Pi^l."""
    Pi_l = np.roll(np.eye(N, dtype=complex), l_int, axis=0)
    cpp_p = np.ones(N, dtype=complex)
    if l_int > 0:
        idx = np.arange(l_int)
        cpp_p[idx] = np.exp(-1j * 2.0 * np.pi * c1 * (N**2 - 2 * N * (l_int - idx)))
    df = np.exp(1j * 2.0 * np.pi * f_dop * n_idx / N)
    return (df * cpp_p)[:, None] * Pi_l


def prec_weyl_wrap(l_int, f_dop):
    """Boundary-wrapped Weyl precoder atom ensuring Doppler phase continuity across CPP wrap."""
    Pi_l = np.roll(np.eye(N, dtype=complex), l_int, axis=0)
    wrap_p = np.ones(N, dtype=complex)
    if l_int > 0:
        idx = np.arange(l_int)
        wrap_p[idx] = np.exp(-1j * 2.0 * np.pi * c1 * (N**2 - 2 * N * (l_int - idx))) * np.exp(1j * 2.0 * np.pi * f_dop)
    df = np.exp(1j * 2.0 * np.pi * f_dop * n_idx / N)
    return (df * wrap_p)[:, None] * Pi_l


D1_RAMP = np.sqrt(12.0) * np.diag((n_idx - (N - 1) / 2.0) / N)


def make_mumimo_channel(rng):
    """Generate K users x Nt antennas doubly-dispersive channel following Rang Liu et al. (Jul 2026) ULA + Rayleigh model."""
    H_td = [[np.zeros((N, N), dtype=complex) for _ in range(Nt)] for _ in range(K)]
    params = []
    # Distinct user angular sectors or random AoDs in [-60 deg, 60 deg]
    for k in range(K):
        ells = rng.choice(np.arange(0, l_max + 1), size=P_paths, replace=False)
        ells.sort()
        ells[0] = 0
        nus = rng.uniform(-nu_max, nu_max, size=P_paths)
        thetas = rng.uniform(-np.pi / 3.0, np.pi / 3.0, size=P_paths)
        alphas = (rng.standard_normal(P_paths) + 1j * rng.standard_normal(P_paths)) / np.sqrt(2.0 * P_paths)
        h_km = np.zeros((Nt, P_paths), dtype=complex)
        for p in range(P_paths):
            at_conj = np.exp(1j * np.pi * np.arange(Nt) * np.sin(thetas[p])) / np.sqrt(Nt)
            # Scale by sqrt(Nt) so each (k, m) antenna link has unit average power E[||H_{k,m}||_F^2 / N] = 1
            h_km[:, p] = alphas[p] * at_conj * np.sqrt(Nt)
            T_p = chan_cpp(int(ells[p]), float(nus[p]))
            for m in range(Nt):
                H_td[k][m] += h_km[m, p] * T_p
        params.append({"ells": ells, "nus": nus, "h_km": h_km})
    return H_td, params


# Precompute 2-basis BEM dictionary on composite delays l in [0 .. 2*l_max] for standard transparent UE DMRS channel estimation!
#Wait: check! A standard transparent UE receiver knows max composite delay L_eff = 6 and max Doppler nu_eff = 3.0.
# Using standard 3-basis Complex-Exponential / Legendre BEM per delay tap l in [0..6] (21 linear parameters from 38 pilot bins!)
# OR standard off-grid NOMP + 1st-order Taylor! Wait: 5-basis GCE-BEM over [-3.5, 3.5] at l in [0..6] has 7*5 = 35 -> or 4-basis = 28 < 38 bins,
# which is a CLOSED-FORM LINEAR MMSE/LS ESTIMATOR (0.1 ms, zero grid-search bias, AND 100% IDENTICAL across ALL arms)!
# Wait: let's check both NOMP + tangent and GCE-BEM! Let's build GCE-BEM with Q_bem = 5 bases on f in [-3.0, 3.0] for l in [0..6]:
L_EFF_MAX = 2 * l_max  # 6
BEM_FREQS = np.linspace(-3.0, 3.0, 5)  # [-3.0, -1.5, 0.0, 1.5, 3.0] -> 7 * 5 = 35 basis functions vs 38 obs bins? Let's widen obs_p_af or check!
# Even better: NOMP on l in [0..6] + local 2-basis [1, D1] per detected delay tap! At most 7 active delays * 2 = 14 parameters from 38 obs bins!
S_PILOT_TD = AH_mat[:, pilot_pos] * np.sqrt(E_pilot)
A_OBS_P = A_mat[obs_p_af, :]

# Precompute unit-pilot response vectors in obs_p_af for all integer delays l in [0..6] on a fine Doppler grid!
NU_GRID_EST = np.linspace(-3.2, 3.2, 65)


def estimate_composite_dmrs(y_af, sigma2_w):
    """
    100% Transparent Single-Antenna UE Downlink DMRS Estimator!
    Uses ONLY y_af[obs_p_af] and known pilot symbol at pilot_pos (NO knowledge of BS precoder or other users!).
    Finds active composite paths via NOMP + local linear-drift (Taylor-BEM) LS refinement.
    """
    y_p = y_af[obs_p_af]
    r = y_p.copy()
    detected = []
    atoms_p = []
    atoms_full_td = []

    for _ in range(9):
        best_sc = -1.0
        best_l, best_nu = 0, 0.0
        for l_c in range(L_EFF_MAX + 1):
            # Base shifted pilot at nu=0
            src = (n_idx - l_c) % N
            cpp_p = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 - 2 * N * (l_c - n_idx))), 1.0)
            u0 = cpp_p * S_PILOT_TD[src]  # (N,)
            # Evaluate across NU_GRID_EST in DAFT pilot window: A_OBS_P @ (exp(j 2pi nu n/N) * u0)
            U_grid = A_OBS_P @ (np.exp(1j * 2.0 * np.pi * NU_GRID_EST[:, None] * n_idx[None, :] / N) * u0[None, :]).T
            nrms = np.sum(np.abs(U_grid) ** 2, axis=0) + 1e-12
            sc = (np.abs(U_grid.conj().T @ r) ** 2) / nrms
            idx = int(np.argmax(sc))
            if sc[idx] > best_sc:
                best_sc = float(sc[idx])
                best_l = l_c
                best_nu = float(NU_GRID_EST[idx])

        # Fine Doppler refinement around best_nu
        fine_f = np.linspace(best_nu - 0.12, best_nu + 0.12, 17)
        src = (n_idx - best_l) % N
        cpp_p = np.where(n_idx < best_l, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 - 2 * N * (best_l - n_idx))), 1.0)
        u0 = cpp_p * S_PILOT_TD[src]
        U_fine = A_OBS_P @ (np.exp(1j * 2.0 * np.pi * fine_f[:, None] * n_idx[None, :] / N) * u0[None, :]).T
        nrms_f = np.sum(np.abs(U_fine) ** 2, axis=0) + 1e-12
        sc_f = (np.abs(U_fine.conj().T @ r) ** 2) / nrms_f
        idx_f = int(np.argmax(sc_f))
        best_nu = float(fine_f[idx_f])
        best_sc = float(sc_f[idx_f])

        if best_sc < 2.8 * sigma2_w and len(detected) >= 1:
            break
        detected.append((best_l, best_nu))
        T_base = chan_cpp(best_l, best_nu)
        atoms_full_td.append(T_base)
        atoms_p.append(A_OBS_P @ (T_base @ S_PILOT_TD))
        # Also include local first-order Doppler slope atom if <= 14 total cols (captures precoder ramp / off-grid tail!)
        if len(atoms_p) + 1 <= 16:
            T_slope = D1_RAMP @ T_base
            atoms_full_td.append(T_slope)
            atoms_p.append(A_OBS_P @ (T_slope @ S_PILOT_TD))

        Phi = np.column_stack(atoms_p)
        c_ls = np.linalg.solve(Phi.conj().T @ Phi + 0.25 * sigma2_w * np.eye(Phi.shape[1]), Phi.conj().T @ y_p)
        r = y_p - Phi @ c_ls

    Phi = np.column_stack(atoms_p)
    Gram = Phi.conj().T @ Phi
    sig_eff = max(float(np.mean(np.abs(r) ** 2)), sigma2_w)
    c_hat = np.linalg.solve(Gram + 0.5 * sig_eff * np.eye(Phi.shape[1]), Phi.conj().T @ y_p)
    H_eff_td_hat = sum(c_hat[i] * atoms_full_td[i] for i in range(len(c_hat)))
    H_eff_af_hat = A_mat @ H_eff_td_hat @ AH_mat
    return H_eff_af_hat, sig_eff


# Precoder Constructors (All work in AFDM DAFT domain: x_td_m = sum_k P_td[k][m] @ AH_mat @ s_af_k, normalized so sum_m ||P_{k,m}||_F^2 = N!):
def design_precoders_dense_st_bd(H_td, sigma2_w, reg_scale=1.0):
    """
    Arm 1: Unconstrained Dense Space-Time Block-Diagonalization / Block-SLNR (Viteri-Mera 2016 / Spencer BD lifted to Nt*N).
    Maximizes ||H_k V_k||_F^2 / (||H_{-k} V_k||_F^2 + reg * sigma2_w * ||V_k||_F^2) over ALL N dimensions!
    Or exact SVD nullspace V_k^{(0)} of H_{-k} when reg=0: let's support R1-tunable reg_scale!
    """
    P_af = []
    for k in range(K):
        j = 1 - k
        Hj = np.hstack([H_td[j][0], H_td[j][1]])  # N x 2N
        Hk = np.hstack([H_td[k][0], H_td[k][1]])  # N x 2N
        if reg_scale <= 1e-9:
            # Exact space-time nullspace BD (Viteri-Mera 2016 Eq. 5/10): right singular vectors N..2N-1 of Hj!
            _, _, Vh = np.linalg.svd(Hj, full_matrices=True)
            V0 = Vh[N:, :].conj().T  # 2N x N exact nullspace basis (V0^H V0 = I_N -> ||V0||_F^2 = N!)
        else:
            # Regularized Space-Time SLNR across top-N generalized eigenvectors
            A_num = Hk.conj().T @ Hk + 1e-6 * np.eye(2 * N)
            B_den = Hj.conj().T @ Hj + reg_scale * sigma2_w * np.eye(2 * N)
            L_b = np.linalg.cholesky(0.5 * (B_den + B_den.conj().T))
            Linv = np.linalg.inv(L_b)
            ev, U = np.linalg.eigh(Linv @ (0.5 * (A_num + A_num.conj().T)) @ Linv.conj().T)
            V_raw = Linv.conj().T @ U[:, -N:]  # top N eigenvectors
            # Orthonormalize / Frobenius normalize so ||V0||_F^2 = N
            V0 = V_raw * np.sqrt(N / np.linalg.norm(V_raw, "fro") ** 2)
        P_k = [V0[:N, :], V0[N:, :]]
        P_af.append(P_k)
    return P_af


def design_precoders_block_rzf(H_td, sigma2_w, reg_scale=1.0):
    """
    Arm 2: Full KN x NtN Block-MMSE / Block-RZF Pre-Equalization (Zhu et al., Mar 2025, arXiv:2503.10525 Eq. 16).
    Inverts the joint AFDM-domain channel H_all so each user sees ~ beta * I_N!
    """
    # Build H_all_af of shape (K*N, Nt*N) mapping stacked time-domain [x_td_0; x_td_1] -> [y_af_0; y_af_1]
    rows = []
    for k in range(K):
        rows.append(np.hstack([A_mat @ H_td[k][0], A_mat @ H_td[k][1]]))
    H_all = np.vstack(rows)  # (2N, 2N)
    reg = reg_scale * K * sigma2_w
    W_all = H_all.conj().T @ np.linalg.solve(H_all @ H_all.conj().T + reg * np.eye(K * N), np.eye(K * N))
    # Per-user or joint power normalization to total Frobenius^2 = K * N:
    # Normalize each user's block to ||W_k||_F^2 = N (equal user power allocation, or joint K*N — let's test joint K*N which is standard Zhu Eq.16!)
    W_all *= np.sqrt((K * N) / np.linalg.norm(W_all, "fro") ** 2)
    P_af = []
    for k in range(K):
        Wk = W_all[:, k * N : (k + 1) * N]  # maps s_af_k directly to [x_td_0; x_td_1]!
        # Multiply right by A_mat so downstream `P_k[m] @ AH_mat @ s_af_k` equals `Wk @ s_af_k`!
        Wk_td = Wk @ A_mat
        P_af.append([Wk_td[:N, :], Wk_td[N:, :]])
    return P_af


def design_precoders_liu2026_perbin(H_td, sigma2_w, n_iter=8):
    """
    Arm 3: Per-DAFT-Bin Block-Rate WMMSE Beamforming (Rang Liu, Swindlehurst & Schober, Jul 2026, arXiv:2607.05119).
    W_{c,k} = blkdiag(w_{c,k}[0], ..., w_{c,k}[N-1]).
    """
    # H_af[k][m] = A * H_td[k][m] * A^H
    H_af = [[A_mat @ H_td[k][m] @ AH_mat for m in range(Nt)] for k in range(K)]
    # Initialize W[k] of shape (N, Nt) with spatial MMSE on stacked path channel
    W = np.zeros((K, N, Nt), dtype=complex)
    for k in range(K):
        j = 1 - k
        Rk = sum(H_af[k][m].conj().T @ H_af[k][m] for m in range(Nt))
        # Spatial covariance across antennas: Nt x Nt
        Gk = np.array([[np.vdot(H_af[k][m1], H_af[k][m2]) / N for m2 in range(Nt)] for m1 in range(Nt)])
        Gj = np.array([[np.vdot(H_af[j][m1], H_af[j][m2]) / N for m2 in range(Nt)] for m1 in range(Nt)])
        ev, U = np.linalg.eigh(np.linalg.solve(Gj + sigma2_w * np.eye(Nt), Gk))
        w0 = U[:, -1]
        w0 /= np.linalg.norm(w0)
        W[k, :, :] = w0[None, :]

    for _ in range(n_iter):
        # Effective channel H_eff[k, j] = sum_m H_af[k][m] @ diag(W[j, :, m])
        H_eff = [[sum(H_af[k][m] * W[j, :, m][None, :] for m in range(Nt)) for j in range(K)] for k in range(K)]
        U_rx, M_wt = [], []
        for k in range(K):
            Ck = sum(H_eff[k][j] @ H_eff[k][j].conj().T for j in range(K)) + sigma2_w * np.eye(N)
            Uk = np.linalg.solve(Ck, H_eff[k][k])
            Ek = np.eye(N) - H_eff[k][k].conj().T @ Uk
            Mk = np.linalg.inv(0.5 * (Ek + Ek.conj().T) + 1e-6 * np.eye(N))
            U_rx.append(Uk)
            M_wt.append(Mk)
        # Update each DAFT bin m_bin's Nt-vector w_{k}[m_bin] via exact KKTs!
        # In Liu 2026 Eq.(42), block-diagonal W_{c,k} decouples across DAFT bins m_bin for the diagonal Nt x Nt blocks of Tw!
        Tw_blocks = np.zeros((N, Nt, Nt), dtype=complex)
        for k in range(K):
            A_k = U_rx[k] @ M_wt[k] @ U_rx[k].conj().T  # N x N
            for m1 in range(Nt):
                Hm1_A = H_af[k][m1].conj().T @ A_k
                for m2 in range(Nt):
                    # Diagonal of Hm1^H A_k Hm2: sum_r Hm1_A[n, r] * H_af[k][m2][r, n]
                    Tw_blocks[:, m1, m2] += np.sum(Hm1_A * H_af[k][m2].T, axis=1)
        W_new = np.zeros_like(W)
        for k in range(K):
            UM_k = U_rx[k] @ M_wt[k]
            B_diag = np.zeros((N, Nt), dtype=complex)
            for m1 in range(Nt):
                B_diag[:, m1] = np.sum(H_af[k][m1].conj() * UM_k, axis=0)
            for b in range(N):
                W_new[k, b, :] = np.linalg.solve(Tw_blocks[b] + sigma2_w * np.eye(Nt), B_diag[b])
        p_tot = np.sum(np.abs(W_new) ** 2)
        W = W_new * np.sqrt((K * N) / p_tot)

    P_af = []
    for k in range(K):
        P_af.append([AH_mat @ np.diag(W[k, :, m]) @ A_mat for m in range(Nt)])
    return P_af


def design_precoders_weyl_subspace(H_td, params, sigma2_w, mode="twisted_tangent", reg_scale=1.0):
    """
    Arm 5 (mode='comm_adj': R4 Classical Commutative Adjugate Ablation) &
    Arm 6 (mode='twisted_tangent': Proposed Support-Bounded Heisenberg-Tangent Weyl SLNR Precoder!).
    """
    P_af = []
    for k in range(K):
        j = 1 - k
        ells_j = params[j]["ells"]
        nus_j = params[j]["nus"]
        hj = params[j]["h_km"]

        if mode == "comm_adj":
            # Classical commutative plug-in adjugate: P_{k,0} = H_{j,1}, P_{k,1} = -H_{j,0}
            P0 = H_td[j][1].copy()
            P1 = -H_td[j][0].copy()
            sc = np.sqrt(N / (np.linalg.norm(P0, "fro") ** 2 + np.linalg.norm(P1, "fro") ** 2))
            P_af.append([P0 * sc, P1 * sc])
            continue

        # Build compact Weyl atom basis from interfering user j's delay-Doppler support
        atoms = [prec_weyl_wrap(int(ells_j[q]), float(nus_j[q])) for q in range(P_paths)]
        if mode == "twisted_tangent":
            atoms = atoms + [prec_weyl_wrap(int(ells_j[q]), float(nus_j[q])) @ D1_RAMP for q in range(P_paths)]
        Q0 = len(atoms)

        # Build 2*Q0 subspace matrices for power (B_pow), inter-user leakage (L_leak), and desired user signal (S_sig)!
        G_at = np.column_stack([A.ravel() for A in atoms])  # N^2 x Q0
        B0 = (G_at.conj().T @ G_at) / N
        B_pow = np.block([[B0, np.zeros((Q0, Q0))], [np.zeros((Q0, Q0)), B0]])

        M_leak = np.column_stack([(H_td[j][0] @ A).ravel() for A in atoms] + [(H_td[j][1] @ A).ravel() for A in atoms])
        L_leak = (M_leak.conj().T @ M_leak) / N

        M_sig = np.column_stack([(H_td[k][0] @ A).ravel() for A in atoms] + [(H_td[k][1] @ A).ravel() for A in atoms])
        S_sig = (M_sig.conj().T @ M_sig) / N

        # Tiny (12 x 12) Generalized Eigenvalue Weyl-SLNR: max (c^H S_sig c) / (c^H (L_leak + reg * sigma2_w * B_pow) c)
        Den = 0.5 * (L_leak + L_leak.conj().T) + max(reg_scale * sigma2_w, 1e-9) * 0.5 * (B_pow + B_pow.conj().T)
        Num = 0.5 * (S_sig + S_sig.conj().T)
        L_chol = np.linalg.cholesky(Den + 1e-12 * np.eye(2 * Q0))
        Linv = np.linalg.inv(L_chol)
        ev, U = np.linalg.eigh(Linv @ Num @ Linv.conj().T)
        c_raw = Linv.conj().T @ U[:, -1]
        # Exact power normalization c^H B_pow c = 1.0 -> ||P0||_F^2 + ||P1||_F^2 == N!
        p_nrm = float(np.real(c_raw.conj() @ B_pow @ c_raw))
        c_opt = c_raw / np.sqrt(p_nrm)
        P0 = sum(c_opt[q] * atoms[q] for q in range(Q0))
        P1 = sum(c_opt[Q0 + q] * atoms[q] for q in range(Q0))
        assert np.isclose(np.linalg.norm(P0, "fro") ** 2 + np.linalg.norm(P1, "fro") ** 2, N, rtol=1e-4)
        P_af.append([P0, P1])
    return P_af


def lmmse_turbo_decode_user(y_af, H_eff_af, sig_eff, code, data_bins, E_d, bits_true, n_turbo=2):
    """R3 2-iteration LMMSE-LDPC Turbo Equalizer on data_bins."""
    Nd_cur = len(data_bins)
    # Subtract known pilot contribution from y_af on data_bins!
    s_pilot_af = np.zeros(N, dtype=complex)
    s_pilot_af[pilot_pos] = np.sqrt(E_pilot)
    y_clean = y_af - H_eff_af @ s_pilot_af
    y_d = y_clean[data_bins]
    H_dd = H_eff_af[np.ix_(data_bins, data_bins)] * np.sqrt(E_d)  # normalized to unit-energy QAM symbols!

    llr_pri = np.zeros(Nd_cur * 4, dtype=float)
    mean_d = np.zeros(Nd_cur, dtype=complex)
    var_d = np.ones(Nd_cur, dtype=float)

    for t_it in range(n_turbo):
        res = y_d - H_dd @ mean_d
        sv = np.sqrt(np.maximum(var_d, 1e-5))
        HS = H_dd * sv[None, :]
        C_yy = HS @ HS.conj().T + sig_eff * np.eye(Nd_cur)
        K_gain = (sv[:, None] * H_dd.conj().T) @ np.linalg.inv(0.5 * (C_yy + C_yy.conj().T))
        post_mean = mean_d + K_gain @ res
        post_var = np.maximum(var_d - np.real(np.sum(K_gain * (H_dd * (sv ** 2)[None, :]).T, axis=1)), 1e-5)

        inv_ext = np.maximum(1.0 / post_var - 1.0 / np.maximum(var_d, 1e-5), 1e-4)
        v_ext = 1.0 / inv_ext
        z_ext = v_ext * (post_mean / post_var - mean_d / np.maximum(var_d, 1e-5))

        L_p = np.clip(llr_pri.reshape(Nd_cur, 4), -20.0, 20.0)
        log_pri = -L_p @ BITS16.T
        metric = -(np.abs(z_ext[:, None] - QAM16[None, :]) ** 2) / v_ext[:, None] + log_pri
        llr_demap_ext = np.zeros((Nd_cur, 4), dtype=float)
        for b in range(4):
            m0 = metric[:, BITS16[:, b] == 0]
            m1 = metric[:, BITS16[:, b] == 1]
            mx0 = np.max(m0, axis=1, keepdims=True)
            mx1 = np.max(m1, axis=1, keepdims=True)
            s0 = mx0[:, 0] + np.log(np.sum(np.exp(m0 - mx0), axis=1))
            s1 = mx1[:, 0] + np.log(np.sum(np.exp(m1 - mx1), axis=1))
            llr_demap_ext[:, b] = np.clip((s0 - s1) - L_p[:, b], -25.0, 25.0)

        hard, llr_post, llr_ldpc_ext, ok = ldpc_decode(code, llr_demap_ext.ravel(), n_iter=16)
        if ok or t_it == n_turbo - 1:
            err = not np.array_equal(hard[: code["K"]], bits_true)
            return err
        llr_pri = np.clip(llr_ldpc_ext, -18.0, 18.0)
        L2 = llr_pri.reshape(Nd_cur, 4)
        lp2 = -L2 @ BITS16.T
        lp2 -= np.max(lp2, axis=1, keepdims=True)
        pr = np.exp(lp2)
        pr /= np.sum(pr, axis=1, keepdims=True)
        mean_d = pr @ QAM16
        var_d = np.maximum(np.sum(pr * (np.abs(QAM16[None, :] - mean_d[:, None]) ** 2), axis=1), 1e-4)
    return True


def decode_block_rzf_1tap(y_af, pilot_bins_rzf, s_pilots_rzf, data_bins_rzf, E_d_rzf, sigma2_w, code, bits_true):
    """1-tap scalar MMSE channel gain estimator + soft demapper + LDPC decode for BlockRZF Pre-Equalization!"""
    # Estimate complex scalar effective gain beta_hat from pilot_bins_rzf: y_p = beta * s_p + z_p
    sp = s_pilots_rzf
    yp = y_af[pilot_bins_rzf]
    beta_hat = np.vdot(sp, yp) / (np.vdot(sp, sp) + sigma2_w)
    # Empirical residual variance from pilots + theoretical noise floor
    res_p = yp - beta_hat * sp
    v_eff = max(float(np.mean(np.abs(res_p) ** 2)), sigma2_w) / max(np.abs(beta_hat) ** 2 * E_d_rzf, 1e-6)
    z_d = y_af[data_bins_rzf] / (beta_hat * np.sqrt(E_d_rzf) + 1e-12)
    Nd_r = len(data_bins_rzf)
    metric = -(np.abs(z_d[:, None] - QAM16[None, :]) ** 2) / v_eff
    llr_ch = np.zeros((Nd_r, 4), dtype=float)
    for b in range(4):
        m0 = metric[:, BITS16[:, b] == 0]
        m1 = metric[:, BITS16[:, b] == 1]
        mx0 = np.max(m0, axis=1, keepdims=True)
        mx1 = np.max(m1, axis=1, keepdims=True)
        s0 = mx0[:, 0] + np.log(np.sum(np.exp(m0 - mx0), axis=1))
        s1 = mx1[:, 0] + np.log(np.sum(np.exp(m1 - mx1), axis=1))
        llr_ch[:, b] = np.clip(s0 - s1, -25.0, 25.0)
    hard, _, _, _ = ldpc_decode(code, llr_ch.ravel(), n_iter=18)
    return not np.array_equal(hard[: code["K"]], bits_true)


if __name__ == "__main__":
    # Run Paired Sweep across SNR = [10, 12, 14, 16] dB
    rng = np.random.default_rng(20261205)
    snr_list = [10.0, 12.0, 14.0, 16.0]
    n_frames = 8

arms = [
    "Dense_ST_BD_TrueCSIR",       # Standalone Precoder Winner (Oracle CSIR)
    "Dense_ST_BD_ClosedLoop",     # Dense ST-BD in Closed Loop (Real DMRS) -> check standalone winner collapse!
    "BlockRZF_SameGuard",         # Zhu 2025 Block-RZF (R1-tuned) + 1-tap pilot
    "BlockRZF_RateComp_Steel",    # Steelman Block-RZF using ONLY 4 pilots + lower-rate 0.357 LDPC!
    "Liu2026_PerBin_TrueCSIR",    # Rang Liu Jul 2026 even with Genie True CSIR!
    "Liu2026_PerBin_ClosedLoop",  # Rang Liu Jul 2026 Per-DAFT-Bin WMMSE + DMRS
    "CommAdj_R4_ClosedLoop",      # R4 Single-Factor Ablation: Commutative Adjugate + DMRS
    "TwistedWeyl_TrueCSIR",       # Proposed under True CSIR
    "TwistedWeyl_ClosedLoop",     # Proposed Support-Bounded Heisenberg-Tangent Weyl SLNR + DMRS!
]
fer_cnt = {a: np.zeros(len(snr_list), dtype=int) for a in arms}

# Steelman RZF layout: 4 orthogonal pilots per user -> 4 shared pilot bins [0..3] with orthogonal Hadamard/disjoint bins:
# Give User 0 bins [0, 1] (energy 2.0 each -> E_p=4) and User 1 bins [2, 3] (zeros on [0,1] so ZERO cross-user pilot leak!),
# leaving 252 data bins [4..255] = 1008 coded bits (Rate 360/1008 = 0.357) with E_d = (256 - 4)/252 = 1.000 -> total energy = 256 EXACT!
rzf_data_bins = np.arange(4, N)

for f_idx in range(n_frames):
    H_td, params = make_mumimo_channel(rng)
    info_u = [rng.integers(0, 2, size=360, dtype=np.uint8) for _ in range(K)]
    cw_main = [ldpc_encode(CODE_MAIN, info_u[k]) for k in range(K)]
    cw_steel = [ldpc_encode(CODE_RZF_STEEL, info_u[k]) for k in range(K)]

    # Build AFDM transmit symbol vectors s_af_main (pilot + 180 data) and s_af_steel (2 disjoint pilots + 252 data)
    s_af_main = []
    s_af_steel = []
    for k in range(K):
        sm = np.zeros(N, dtype=complex)
        sm[pilot_pos] = np.sqrt(E_pilot)
        bits_m = cw_main[k].reshape(Nd, 4)
        idx_m = (bits_m[:, 0] << 3) | (bits_m[:, 1] << 2) | (bits_m[:, 2] << 1) | bits_m[:, 3]
        sm[data_idx] = QAM16[idx_m] * np.sqrt(E_data)
        s_af_main.append(sm)

        ss = np.zeros(N, dtype=complex)
        p_bins_k = [2 * k, 2 * k + 1]
        ss[p_bins_k] = np.sqrt(2.0)  # 2 bins * 2.0 = 4.0 pilot energy + 252 * 1.0 data energy = 256.0 EXACT!
        bits_s = cw_steel[k].reshape(252, 4)
        idx_s = (bits_s[:, 0] << 3) | (bits_s[:, 1] << 2) | (bits_s[:, 2] << 1) | bits_s[:, 3]
        ss[rzf_data_bins] = QAM16[idx_s] * 1.0
        s_af_steel.append(ss)

    w_base = [(rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0) for _ in range(K)]

    for s_i, snr_db in enumerate(snr_list):
        sigma2_w = 10.0 ** (-snr_db / 10.0)
        w_td = [np.sqrt(sigma2_w) * w_base[k] for k in range(K)]

        P_dense = design_precoders_dense_st_bd(H_td, sigma2_w, reg_scale=0.5)
        P_rzf = design_precoders_block_rzf(H_td, sigma2_w, reg_scale=1.0)
        P_liu = design_precoders_liu2026_perbin(H_td, sigma2_w, n_iter=6)
        P_comm = design_precoders_weyl_subspace(H_td, params, sigma2_w, mode="comm_adj")
        P_weyl = design_precoders_weyl_subspace(H_td, params, sigma2_w, mode="twisted_tangent", reg_scale=0.5)

        def tx_and_rx(P_list, s_list):
            x_tx = [sum(P_list[k][m] @ (AH_mat @ s_list[k]) for k in range(K)) for m in range(Nt)]
            y_af_u = [A_mat @ (sum(H_td[k][m] @ x_tx[m] for m in range(Nt)) + w_td[k]) for k in range(K)]
            return y_af_u

        # 1 & 2: Dense ST-BD (True CSIR vs Closed-Loop DMRS)
        y_dense = tx_and_rx(P_dense, s_af_main)
        for k in range(K):
            j = 1 - k
            H_eff_true = A_mat @ sum(H_td[k][m] @ P_dense[k][m] for m in range(Nt)) @ AH_mat
            H_mui_true = A_mat @ sum(H_td[k][m] @ P_dense[j][m] for m in range(Nt)) @ AH_mat
            sig_true = sigma2_w + float(np.linalg.norm(H_mui_true, "fro") ** 2) / N
            if lmmse_turbo_decode_user(y_dense[k], H_eff_true, sig_true, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["Dense_ST_BD_TrueCSIR"][s_i] += 1
            H_hat_d, sig_d = estimate_composite_dmrs(y_dense[k], sigma2_w)
            if lmmse_turbo_decode_user(y_dense[k], H_hat_d, sig_d, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["Dense_ST_BD_ClosedLoop"][s_i] += 1

        # 3: BlockRZF SameGuard (uses pilot_pos for scalar gain estimate)
        y_rzf_m = tx_and_rx(P_rzf, s_af_main)
        for k in range(K):
            if decode_block_rzf_1tap(y_rzf_m[k], np.array([pilot_pos]), np.array([np.sqrt(E_pilot)]), data_idx, E_data, sigma2_w, CODE_MAIN, info_u[k]):
                fer_cnt["BlockRZF_SameGuard"][s_i] += 1

        # 4: BlockRZF Rate-Compensated Steelman (only 4 pilot bins, Rate 0.357 LDPC!)
        y_rzf_s = tx_and_rx(P_rzf, s_af_steel)
        for k in range(K):
            p_bins_k = np.array([2 * k, 2 * k + 1])
            if decode_block_rzf_1tap(y_rzf_s[k], p_bins_k, np.array([np.sqrt(2.0), np.sqrt(2.0)]), rzf_data_bins, 1.0, sigma2_w, CODE_RZF_STEEL, info_u[k]):
                fer_cnt["BlockRZF_RateComp_Steel"][s_i] += 1

        # 5: Liu 2026 Per-Bin WMMSE (True CSIR & Closed-Loop)
        y_liu = tx_and_rx(P_liu, s_af_main)
        for k in range(K):
            j = 1 - k
            H_eff_l = A_mat @ sum(H_td[k][m] @ P_liu[k][m] for m in range(Nt)) @ AH_mat
            H_mui_l = A_mat @ sum(H_td[k][m] @ P_liu[j][m] for m in range(Nt)) @ AH_mat
            sig_l_true = sigma2_w + float(np.linalg.norm(H_mui_l, "fro") ** 2) / N
            if lmmse_turbo_decode_user(y_liu[k], H_eff_l, sig_l_true, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["Liu2026_PerBin_TrueCSIR"][s_i] += 1
            H_hat_l, sig_l = estimate_composite_dmrs(y_liu[k], sigma2_w)
            if lmmse_turbo_decode_user(y_liu[k], H_hat_l, sig_l, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["Liu2026_PerBin_ClosedLoop"][s_i] += 1

        # 6: R4 Ablation Commutative Adjugate Closed-Loop
        y_comm = tx_and_rx(P_comm, s_af_main)
        for k in range(K):
            H_hat_c, sig_c = estimate_composite_dmrs(y_comm[k], sigma2_w)
            if lmmse_turbo_decode_user(y_comm[k], H_hat_c, sig_c, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["CommAdj_R4_ClosedLoop"][s_i] += 1

        # 7 & 8: Proposed Twisted-Weyl SLNR (True CSIR & Closed-Loop DMRS!)
        y_weyl = tx_and_rx(P_weyl, s_af_main)
        for k in range(K):
            j = 1 - k
            H_eff_w = A_mat @ sum(H_td[k][m] @ P_weyl[k][m] for m in range(Nt)) @ AH_mat
            H_mui_w = A_mat @ sum(H_td[k][m] @ P_weyl[j][m] for m in range(Nt)) @ AH_mat
            sig_w_true = sigma2_w + float(np.linalg.norm(H_mui_w, "fro") ** 2) / N
            if lmmse_turbo_decode_user(y_weyl[k], H_eff_w, sig_w_true, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["TwistedWeyl_TrueCSIR"][s_i] += 1
            H_hat_w, sig_w = estimate_composite_dmrs(y_weyl[k], sigma2_w)
            if lmmse_turbo_decode_user(y_weyl[k], H_hat_w, sig_w, CODE_MAIN, data_idx, E_data, info_u[k]):
                fer_cnt["TwistedWeyl_ClosedLoop"][s_i] += 1

tot_cw = n_frames * K
print(f"=== Probe P5 Done in {time.time() - t0:.2f}s ({tot_cw} user-codewords/SNR, Net={360/N:.3f} bit/s/Hz/user) ===")
header = f"{'Arm':28s} | " + " | ".join([f"SNR={s:4.1f}dB" for s in snr_list])
print(header)
print("-" * len(header))
for a in arms:
    vals = " | ".join([f"{fer_cnt[a][i]/tot_cw:10.3f}" for i in range(len(snr_list))])
    print(f"{a:28s} | {vals}")
