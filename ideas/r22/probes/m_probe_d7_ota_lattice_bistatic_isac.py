import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import time
import itertools
import numpy as np
from scipy.optimize import minimize

# -------------------------------------------------------------------------
# 1. Verify 2D Superposition Packing Optimality (Dyadic [4,2,1] vs Equal-Power
#    Phase Rotation & Unconstrained Continuous Multi-Start Optimization)
# -------------------------------------------------------------------------
def check_superposition_packing():
    qpsk = np.array([1+1j, 1-1j, -1+1j, -1-1j]) / np.sqrt(2.0)
    combos = np.array(list(itertools.product(qpsk, repeat=3)))  # 64 x 3
    diffs = combos[:, None, :] - combos[None, :, :]
    iu = np.triu_indices(64, k=1)
    D_pairs = diffs[iu]  # 2016 x 3

    def score_g(g_vec):
        g_vec = np.asarray(g_vec, dtype=np.complex128)
        pwr = np.sum(np.abs(g_vec) ** 2)
        if pwr < 1e-15:
            return 0.0
        d2 = np.min(np.abs(D_pairs @ g_vec) ** 2)
        return float(d2 / pwr)

    dyadic_ratio = score_g([4.0, 2.0, 1.0])
    grid = np.linspace(0, np.pi, 90, endpoint=False)
    G_eq = np.stack([np.ones(8100), np.exp(1j * np.repeat(grid, 90)), np.exp(1j * np.tile(grid, 90))], axis=1)
    best_eq = float(np.max(np.min(np.abs(D_pairs @ G_eq.T) ** 2, axis=0) / 3.0))

    rng = np.random.default_rng(42)
    best_cont = 0.0
    for s in range(20):
        x0 = np.array([4.0, 0.0, 2.0, 0.0, 1.0, 0.0]) if s == 0 else rng.standard_normal(6)
        res = minimize(lambda x: -score_g(x[0::2] + 1j * x[1::2]), x0, method="Nelder-Mead",
                       options={"maxiter": 500})
        best_cont = max(best_cont, -float(res.fun))

    print(f"[Packing Check K=3 QPSK->64pts] d_min^2 / sum|g_k|^2:")
    print(f"  Dyadic [4,2,1] (64-QAM) : {dyadic_ratio:.5f} ({10*np.log10(dyadic_ratio):.2f} dB)")
    print(f"  Best Equal-Power Rotated: {best_eq:.5f} ({10*np.log10(best_eq):.2f} dB)  [Dyadic gain = {10*np.log10(dyadic_ratio/best_eq):+.2f} dB]")
    print(f"  Best Unconstrained C^3  : {best_cont:.5f} ({10*np.log10(best_cont):.2f} dB)")

# -------------------------------------------------------------------------
# 2. Fast Vectorized Rate-1/2 Tail-Biting Conv Code (16-state [23, 35]_8)
# -------------------------------------------------------------------------
G1, G2 = 0b10011, 0b11101
N_STATES = 16
PREV_STATES = np.zeros((N_STATES, 2), dtype=np.int32)
PREV_BITS = np.zeros((N_STATES, 2), dtype=np.int32)
PREV_B0 = np.zeros((N_STATES, 2), dtype=np.float64)
PREV_B1 = np.zeros((N_STATES, 2), dtype=np.float64)
_cnt = np.zeros(N_STATES, dtype=np.int32)
NEXT_STATE = np.zeros((N_STATES, 2), dtype=np.int32)
for st in range(N_STATES):
    for b in (0, 1):
        reg = (b << 4) | st
        ns = reg >> 1
        NEXT_STATE[st, b] = ns
        idx = _cnt[ns]
        PREV_STATES[ns, idx] = st
        PREV_BITS[ns, idx] = b
        PREV_B0[ns, idx] = 1.0 - 2.0 * (bin(reg & G1).count("1") % 2)
        PREV_B1[ns, idx] = 1.0 - 2.0 * (bin(reg & G2).count("1") % 2)
        _cnt[ns] += 1

def conv_encode_rate12(bits):
    st = 0
    for b in bits[-4:]:
        st = NEXT_STATE[st, int(b)]
    n = len(bits)
    coded = np.empty(2 * n, dtype=np.int32)
    for i, b in enumerate(bits):
        reg = (int(b) << 4) | st
        coded[2 * i] = bin(reg & G1).count("1") % 2
        coded[2 * i + 1] = bin(reg & G2).count("1") % 2
        st = reg >> 1
    return coded

def viterbi_decode_rate12(llr_coded):
    n = len(llr_coded) // 2
    y0 = llr_coded[0::2]
    y1 = llr_coded[1::2]
    pm = np.zeros(N_STATES, dtype=np.float64)
    tb_state = np.empty((n, N_STATES), dtype=np.int32)
    tb_bit = np.empty((n, N_STATES), dtype=np.int32)
    for pas in range(2):
        for i in range(n):
            cand = pm[PREV_STATES] + PREV_B0 * y0[i] + PREV_B1 * y1[i]  # 16 x 2
            choice = (cand[:, 1] > cand[:, 0]).astype(np.int32)
            rows = np.arange(N_STATES)
            pm = cand[rows, choice]
            pm -= np.max(pm)
            if pas == 1:
                tb_state[i] = PREV_STATES[rows, choice]
                tb_bit[i] = PREV_BITS[rows, choice]
    st = int(np.argmax(pm))
    dec = np.empty(n, dtype=np.int32)
    for i in range(n - 1, -1, -1):
        dec[i] = tb_bit[i, st]
        st = tb_state[i, st]
    return dec

# -------------------------------------------------------------------------
# 3. AFDM / OFDM Operators
# -------------------------------------------------------------------------
def build_daft_matrices(N, c1, c2):
    n = np.arange(N, dtype=np.float64)
    return np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2)), np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))

def idaft(X_daft, lam1, lam2):
    N = X_daft.shape[-1]
    return np.fft.ifft(X_daft * lam2.conj(), axis=-1) * np.sqrt(N) * lam1.conj()

def daft(x_td, lam1, lam2):
    N = x_td.shape[-1]
    return (np.fft.fft(x_td * lam1, axis=-1) / np.sqrt(N)) * lam2

def add_cpp(x_td, N_cpp, c1):
    N = x_td.shape[-1]
    n_pre = np.arange(-N_cpp, 0, dtype=np.float64)
    phase = np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 + 2.0 * N * n_pre))
    return np.concatenate([x_td[..., N - N_cpp:] * phase, x_td], axis=-1)

def apply_path_td(s_cpp, delay_int, dop_norm, N):
    N_tot = s_cpp.shape[-1]
    out = np.zeros_like(s_cpp)
    if delay_int == 0:
        out[...] = s_cpp
    else:
        out[..., delay_int:] = s_cpp[..., :N_tot - delay_int]
    t = np.arange(N_tot, dtype=np.float64)
    return out * np.exp(1j * 2.0 * np.pi * dop_norm * t / N)

def steering_vec(n_ant, sin_th):
    return np.exp(-1j * np.pi * np.arange(n_ant, dtype=np.float64) * sin_th)

# -------------------------------------------------------------------------
# 4. Precoders (Zero MUI + Optional Nullspace LoS Lattice Alignment)
# -------------------------------------------------------------------------
def design_precoders(ue_aods, los_sin, n_tx=10, k_ue=3, rho_align=0.14, mode="dyadic"):
    p_ue = ue_aods.shape[1]
    a_los = steering_vec(n_tx, los_sin)
    A_all = np.column_stack([steering_vec(n_tx, ue_aods[k, p]) / np.sqrt(n_tx)
                             for k in range(k_ue) for p in range(p_ue)])
    U_a, s_a, _ = np.linalg.svd(A_all, full_matrices=False)
    rk_all = int(np.sum(s_a > 1e-6))
    P_ker_all = np.eye(n_tx) - U_a[:, :rk_all] @ U_a[:, :rk_all].conj().T

    W0 = np.zeros((n_tx, k_ue), dtype=np.complex128)
    for k in range(k_ue):
        A_int = np.column_stack([steering_vec(n_tx, ue_aods[j, p]) / np.sqrt(n_tx)
                                 for j in range(k_ue) if j != k for p in range(p_ue)])
        Ui, si, _ = np.linalg.svd(A_int, full_matrices=False)
        rki = int(np.sum(si > 1e-6))
        P_perp = np.eye(n_tx) - Ui[:, :rki] @ Ui[:, :rki].conj().T
        A_own = np.column_stack([steering_vec(n_tx, ue_aods[k, p]) / np.sqrt(n_tx) for p in range(p_ue)])
        evals, evecs = np.linalg.eigh(P_perp @ A_own @ A_own.conj().T @ P_perp)
        w_k = evecs[:, -1]
        W0[:, k] = w_k / np.linalg.norm(w_k) / np.sqrt(k_ue)

    if mode == "std_zf":
        return W0

    v_perp = P_ker_all @ a_los
    v_norm2 = float(np.real(np.vdot(v_perp, v_perp)))
    if v_norm2 < 0.2:
        return W0
    u_perp = v_perp / np.sqrt(v_norm2)
    gain_perp = np.sqrt(v_norm2)

    W_base = W0 * np.sqrt(1.0 - rho_align)
    g0 = a_los.conj().T @ W_base

    if mode == "eq_power_rot":
        proto = np.array([1.0, np.exp(1j * np.pi / 3.0), np.exp(1j * 2.0 * np.pi / 3.0)])
    else:
        proto = np.array([4.0, 2.0, 1.0], dtype=np.complex128)
    proto = proto / np.linalg.norm(proto)

    best_alpha = -1.0
    best_target = None
    budget_g = rho_align * (gain_perp ** 2)
    phis = np.linspace(0, 2 * np.pi, 64, endpoint=False)
    for perm in itertools.permutations(range(k_ue)):
        p_vec = proto[list(perm)]
        for psi in phis:
            u_t = p_vec * np.exp(1j * psi)
            b_lin = float(np.real(np.vdot(u_t, g0)))
            c_con = float(np.sum(np.abs(g0) ** 2)) - budget_g
            disc = b_lin ** 2 - c_con
            if disc >= 0:
                alpha = b_lin + np.sqrt(disc)
                if alpha > best_alpha:
                    best_alpha = alpha
                    best_target = alpha * u_t

    delta_g = best_target - g0
    W_out = W_base + np.outer(u_perp, delta_g / gain_perp)
    return W_out / np.linalg.norm(W_out, "fro")

# -------------------------------------------------------------------------
# 5. Joint 64-State ML Demapper + Viterbi R3 Reconstruction
# -------------------------------------------------------------------------
QPSK_MAP = np.array([1+1j, 1-1j, -1+1j, -1-1j]) / np.sqrt(2.0)
COMBO_IDX = np.array(list(itertools.product(range(4), repeat=3)))
COMBO_SYMS = QPSK_MAP[COMBO_IDX]
COMBO_B0 = (COMBO_IDX >> 1) & 1
COMBO_B1 = COMBO_IDX & 1

def ota_decode_streams(y_los_data, g_eff, sig2_los, perm_list):
    pts = COMBO_SYMS @ g_eff
    dist2 = np.abs(y_los_data[:, None] - pts[None, :]) ** 2 / max(sig2_los, 1e-6)
    D_hat = np.zeros((3, len(y_los_data)), dtype=np.complex128)
    dec_bits_all = []
    for k in range(3):
        llr_b0 = np.clip(np.min(dist2[:, COMBO_B0[:, k] == 1], axis=1) - np.min(dist2[:, COMBO_B0[:, k] == 0], axis=1), -25.0, 25.0)
        llr_b1 = np.clip(np.min(dist2[:, COMBO_B1[:, k] == 1], axis=1) - np.min(dist2[:, COMBO_B1[:, k] == 0], axis=1), -25.0, 25.0)
        llr_ilv = np.empty(2 * len(y_los_data), dtype=np.float64)
        llr_ilv[0::2] = llr_b0
        llr_ilv[1::2] = llr_b1
        llr_deilv = np.empty_like(llr_ilv)
        llr_deilv[perm_list[k]] = llr_ilv
        b_hat = viterbi_decode_rate12(llr_deilv)
        dec_bits_all.append(b_hat)
        c_re = conv_encode_rate12(b_hat)[perm_list[k]]
        D_hat[k] = QPSK_MAP[2 * c_re[0::2] + c_re[1::2]]
    return D_hat, dec_bits_all

# -------------------------------------------------------------------------
# 6. Precompute Atom Banks & Run Paired Monte Carlo
# -------------------------------------------------------------------------
N_SUB = 128
N_CPP = 12
N_TOT = N_SUB + N_CPP
Q_AFDM = 7
C1_AFDM = Q_AFDM / (2.0 * N_SUB)
C2_AFDM = 1.0 / (np.pi * (N_SUB ** 2))
LAM1_A, LAM2_A = build_daft_matrices(N_SUB, C1_AFDM, C2_AFDM)
LAM1_O, LAM2_O = np.ones(N_SUB, dtype=complex), np.ones(N_SUB, dtype=complex)

# Layout: 32 pilot+guard bins [0..31], 96 data bins [32..127]
# Wait: for 3 precoded pilots separated at S-RX LoS (which has delay=0, dop=0!) AND isolated at each C-UE k
# (where w_{c,j} is nulled at C-UE k for j != k!):
# Put User 0 pilot at m=16, User 1 pilot at m=17, User 2 pilot at m=18!
# Check! At C-UE k, w_{c,j} (j != k) has ZERO spatial projection on C-UE k's paths, so C-UE k ONLY hears its OWN pilot at m = 16+k!
# AND at S-RX along LoS (delay=0, dop=0), bins m=16, 17, 18 give S-RX clean, orthogonal direct measurements of g_0, g_1, g_2!
PILOT_BINS = [16, 17, 18]
GUARD_WIN = np.arange(3, 29)
DATA_IDX = np.arange(32, 128)
N_DATA = len(DATA_IDX)  # 96 QPSK symbols = 96 info bits per user!

# Precompute C-UE blind OMP dictionary for pilot at m_p in {16, 17, 18} (AFDM & OFDM)
D_CAND = np.arange(0, 5)
NU_CAND = np.linspace(-1.4, 1.4, 29)

def build_omp_dict(is_afdm=True):
    l1 = LAM1_A if is_afdm else LAM1_O
    l2 = LAM2_A if is_afdm else LAM2_O
    c1_u = C1_AFDM if is_afdm else 0.0
    dicts = []
    for mp in PILOT_BINS:
        sp = np.zeros(N_SUB, dtype=complex)
        sp[mp] = 1.0
        xp = add_cpp(idaft(sp, l1, l2), N_CPP, c1_u)
        atoms_full = []
        params = []
        for dl in D_CAND:
            for nu in NU_CAND:
                af = daft(apply_path_td(xp, int(dl), float(nu), N_SUB)[N_CPP:], l1, l2)
                atoms_full.append(af)
                params.append((int(dl), float(nu)))
        A_mat = np.column_stack(atoms_full)  # N_SUB x M_cand
        dicts.append((A_mat, params))
    # Also precompute data basis in time domain (N_DATA x N_TOT)
    Eye_d = np.zeros((N_DATA, N_SUB), dtype=complex)
    Eye_d[np.arange(N_DATA), DATA_IDX] = 1.0
    td_data_basis = add_cpp(idaft(Eye_d, l1, l2), N_CPP, c1_u)
    return dicts, td_data_basis

DICT_AFDM, TD_BASIS_AFDM = build_omp_dict(True)
DICT_OFDM, TD_BASIS_OFDM = build_omp_dict(False)

SIN_RX_GRID = np.linspace(-0.75, 0.75, 13)
A_RX_GRID = np.column_stack([steering_vec(4, s) / 2.0 for s in SIN_RX_GRID])  # 4 x 13
DOP_TGT_GRID = np.concatenate([np.linspace(-1.4, -0.5, 10), np.linspace(0.5, 1.4, 10)])
DOP_CLUT_GRID = np.linspace(-0.28, 0.28, 15)

def sensing_ota_subspace_glrt(Y_srx, a_r_los, s_streams_hat, clut_delay_max=7):
    """
    Y_srx: (M_R=4, N_TOT) received bistatic + LoS signal
    s_streams_hat: (3, N_TOT) reconstructed stream waveforms [s_0, s_1, s_2] in time domain!
    1) Cancel LoS (delay=0, dop=0) + moving clutter across delays 0..clut_delay_max and |dop| <= 0.28
       via greedy multi-stream NOMP / subspace projection using s_streams_hat!
    2) Evaluate Rank-3 Subspace GLRT over target region (delay in 1..7, |dop| in [0.5, 1.4], rx angle)!
    """
    Y_res = Y_srx.copy()
    # Step 1a: Exact LS subtraction of delay=0, dop=0 LoS component on all RX antennas
    Q0, _ = np.linalg.qr(s_streams_hat.T, mode="reduced")  # N_TOT x 3 orthonormal basis!
    Y_res = Y_res - (Y_res @ Q0) @ Q0.conj().T

    # Step 1b: Greedy block-OMP over clutter region (delays 1..clut_delay_max, dop in DOP_CLUT_GRID)
    # Build candidate 3-dim orthonormal bases for clutter (7 * 15 = 105 candidates)
    cand_bases = []
    for dl in range(1, clut_delay_max + 1):
        for nu in DOP_CLUT_GRID:
            B = apply_path_td(s_streams_hat, dl, float(nu), N_SUB).T  # N_TOT x 3
            Qb, _ = np.linalg.qr(B, mode="reduced")
            cand_bases.append(Qb)

    selected_cols = [Q0]
    for _ in range(6):  # extract up to 6 dominant clutter paths
        best_e = -1.0
        best_Q = None
        for Qb in cand_bases:
            proj = Y_res @ Qb  # 4 x 3
            e = float(np.real(np.sum(proj * proj.conj())))
            if e > best_e:
                best_e = e
                best_Q = Qb
        # Stop if energy <= 3.2x noise floor estimate
        sig2_est = float(np.median(np.abs(Y_res) ** 2)) / np.log(2.0)
        if best_e < 4.0 * 3.0 * 4.0 * sig2_est:
            break
        selected_cols.append(best_Q)
        U_all, s_all, _ = np.linalg.svd(np.hstack(selected_cols), full_matrices=False)
        U_use = U_all[:, s_all > 1e-7]
        Y_res = Y_srx - (Y_srx @ U_use) @ U_use.conj().T

    # Step 2: Estimate residual noise floor blindly & compute Subspace GLRT on target search region!
    # Beamform across RX grid: B_rx = A_RX_GRID^H @ Y_res (13 x N_TOT)
    B_rx = A_RX_GRID.conj().T @ Y_res
    # Per-RX-beam noise variance estimate via robust median
    sig2_beam = np.median(np.abs(B_rx) ** 2, axis=1) / np.log(2.0) + 1e-9  # (13,)

    best_glrt = 0.0
    for dl in range(1, clut_delay_max + 1):
        for nu in DOP_TGT_GRID:
            Bt = apply_path_td(s_streams_hat, dl, float(nu), N_SUB).T  # N_TOT x 3
            Qt, _ = np.linalg.qr(Bt, mode="reduced")
            proj_t = B_rx @ Qt  # 13 x 3
            stat = np.sum(np.abs(proj_t) ** 2, axis=1) / sig2_beam
            mval = float(np.max(stat))
            if mval > best_glrt:
                best_glrt = mval
    return best_glrt

def sensing_pilot_only_glrt(Y_srx, xp_streams, clut_delay_max=7):
    """
    Bemani Nov 2025 style Pilot-Only Subspace Clutter Cancellation + GLRT!
    xp_streams: (3, N_TOT) KNOWN pilot-only time-domain waveforms!
    """
    # Apply Kaiser window in time to suppress unknown data outside guard? Wait:
    # In AFDM, pilot and data overlap in time and separate in DAFT!
    # So Bemani Nov 2025 extracts the DAFT guard window FIRST!
    w_kaiser = np.kaiser(N_SUB, 5.5)
    w_kaiser = w_kaiser / np.sqrt(np.mean(w_kaiser ** 2))
    Y_core = Y_srx[:, N_CPP:] * w_kaiser[None, :]
    Y_daft = daft(Y_core, LAM1_A, LAM2_A)[:, GUARD_WIN]  # 4 x 26 clean guard band!

    # Build pilot atom basis inside GUARD_WIN!
    Q0_list = []
    for k in range(3):
        pk_c = xp_streams[k, N_CPP:] * w_kaiser
        Q0_list.append(daft(pk_c, LAM1_A, LAM2_A)[GUARD_WIN])
    Q0, _ = np.linalg.qr(np.column_stack(Q0_list), mode="reduced")
    Y_res = Y_daft - (Y_daft @ Q0) @ Q0.conj().T

    cand_bases = []
    for dl in range(1, clut_delay_max + 1):
        for nu in DOP_CLUT_GRID:
            B = apply_path_td(xp_streams, dl, float(nu), N_SUB)[:, N_CPP:] * w_kaiser[None, :]
            Bd = daft(B, LAM1_A, LAM2_A)[:, GUARD_WIN].T  # 26 x 3
            Qb, _ = np.linalg.qr(Bd, mode="reduced")
            cand_bases.append(Qb)

    selected_cols = [Q0]
    for _ in range(5):
        best_e, best_Q = -1.0, None
        for Qb in cand_bases:
            proj = Y_res @ Qb
            e = float(np.real(np.sum(proj * proj.conj())))
            if e > best_e:
                best_e, best_Q = e, Qb
        sig2_est = float(np.median(np.abs(Y_res) ** 2)) / np.log(2.0)
        if best_e < 3.5 * 3.0 * 4.0 * sig2_est or len( selected_cols ) * 3 >= 21:
            break
        selected_cols.append(best_Q)
        U_all, s_all, _ = np.linalg.svd(np.hstack(selected_cols), full_matrices=False)
        U_use = U_all[:, s_all > 1e-7]
        Y_res = Y_daft - (Y_daft @ U_use) @ U_use.conj().T

    B_rx = A_RX_GRID.conj().T @ Y_res  # 13 x 26
    sig2_beam = np.median(np.abs(B_rx) ** 2, axis=1) / np.log(2.0) + 1e-9
    best_glrt = 0.0
    for dl in range(1, clut_delay_max + 1):
        for nu in DOP_TGT_GRID:
            Bt = apply_path_td(xp_streams, dl, float(nu), N_SUB)[:, N_CPP:] * w_kaiser[None, :]
            Btd = daft(Bt, LAM1_A, LAM2_A)[:, GUARD_WIN].T
            Qt, _ = np.linalg.qr(Btd, mode="reduced")
            proj_t = B_rx @ Qt
            stat = np.sum(np.abs(proj_t) ** 2, axis=1) / sig2_beam
            best_glrt = max(best_glrt, float(np.max(stat)))
    return best_glrt

def eval_trial(rng, h1=True, snr_ue_db=13.5, snr_los_db=27.0, cnr_db=32.0, snr_t_db=-12.0):
    n_tx, m_rx, k_ue, p_ue = 10, 4, 3, 2
    ue_aods = np.array([[-0.65, -0.52], [-0.12, 0.04], [0.42, 0.56]]) + rng.uniform(-0.04, 0.04, size=(k_ue, p_ue))
    los_sin = -0.32 + rng.uniform(-0.03, 0.03)
    los_rx_sin = 0.25

    perm_list = [np.random.default_rng(1000 + k).permutation(2 * N_DATA) for k in range(k_ue)]
    bits_true = [rng.integers(0, 2, size=N_DATA) for k in range(k_ue)]
    D_syms = np.zeros((k_ue, N_DATA), dtype=np.complex128)
    for k in range(k_ue):
        cb = conv_encode_rate12(bits_true[k])[perm_list[k]]
        D_syms[k] = QPSK_MAP[2 * cb[0::2] + cb[1::2]]

    W_zf = design_precoders(ue_aods, los_sin, n_tx, k_ue, rho_align=0.0, mode="std_zf")
    W_eq = design_precoders(ue_aods, los_sin, n_tx, k_ue, rho_align=0.14, mode="eq_power_rot")
    W_dy = design_precoders(ue_aods, los_sin, n_tx, k_ue, rho_align=0.14, mode="dyadic")

    ue_delays = np.zeros((k_ue, p_ue), dtype=int)
    ue_delays[:, 1] = rng.integers(1, 5, size=k_ue)
    ue_dops = rng.uniform(-1.3, 1.3, size=(k_ue, p_ue))
    ue_gains = (rng.standard_normal((k_ue, p_ue)) + 1j * rng.standard_normal((k_ue, p_ue))) / np.sqrt(2.0 * p_ue)
    sig_ue = 10.0 ** (-snr_ue_db / 20.0)
    ue_noise = [(rng.standard_normal(N_TOT) + 1j * rng.standard_normal(N_TOT)) / np.sqrt(2.0) * sig_ue for _ in range(k_ue)]

    a_r_los = steering_vec(m_rx, los_rx_sin) / np.sqrt(m_rx)
    a_t_los = steering_vec(n_tx, los_sin)
    beta_los = (10.0 ** (snr_los_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

    p_clut = 5
    clut_delays = rng.integers(1, 7, size=p_clut)
    clut_dops = rng.uniform(-0.22, 0.22, size=p_clut)
    clut_t_sin = rng.uniform(-0.75, 0.75, size=p_clut)
    clut_r_sin = rng.uniform(-0.75, 0.75, size=p_clut)
    clut_g = (rng.standard_normal(p_clut) + 1j * rng.standard_normal(p_clut)) / np.sqrt(2.0)
    clut_g = clut_g / np.linalg.norm(clut_g) * (10.0 ** (cnr_db / 20.0))

    tgt_delay = int(rng.integers(2, 7))
    tgt_dop = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.60, 1.30))
    tgt_t_sin = float(rng.uniform(-0.65, 0.65))
    tgt_r_sin = float(rng.uniform(-0.70, 0.70))
    tgt_alpha = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi)) if h1 else 0.0
    srx_noise = (rng.standard_normal((m_rx, N_TOT)) + 1j * rng.standard_normal((m_rx, N_TOT))) / np.sqrt(2.0)

    def run_arm(W_c, rho_pil=0.10, is_afdm=True, mode_sense="ota"):
        l1 = LAM1_A if is_afdm else LAM1_O
        l2 = LAM2_A if is_afdm else LAM2_O
        c1_u = C1_AFDM if is_afdm else 0.0
        dicts, td_basis = (DICT_AFDM, TD_BASIS_AFDM) if is_afdm else (DICT_OFDM, TD_BASIS_OFDM)

        # Build stream-level DAFT blocks S_streams (3 x N_SUB)
        S_st = np.zeros((k_ue, N_SUB), dtype=np.complex128)
        scale_d = np.sqrt((1.0 - rho_pil) * N_SUB / N_DATA)
        S_st[:, DATA_IDX] = scale_d * D_syms
        p_amp = np.sqrt(rho_pil * N_SUB)  # since ||W_c||_F^2 = 1, sum_k ||w_k||^2 * (rho_pil*N_SUB)/1? Wait: sum_k ||w_k||^2 = 1!
        for k in range(k_ue):
            S_st[k, PILOT_BINS[k]] = p_amp

        td_st = add_cpp(idaft(S_st, l1, l2), N_CPP, c1_u)  # 3 x N_TOT
        X_tx = W_c @ td_st  # n_tx x N_TOT
        en_norm = np.sqrt(N_TOT) / np.linalg.norm(X_tx, "fro")
        X_tx = X_tx * en_norm
        td_st = td_st * en_norm

        # Pilot-only waveforms for Bemani arm
        Sp_only = np.zeros((k_ue, N_SUB), dtype=np.complex128)
        for k in range(k_ue):
            Sp_only[k, PILOT_BINS[k]] = p_amp
        xp_st = add_cpp(idaft(Sp_only, l1, l2), N_CPP, c1_u) * en_norm

        # 1) C-UE Blind Channel Estimation + LMMSE + Viterbi FER
        ue_word_errs = 0
        for k in range(k_ue):
            y_u = ue_noise[k].copy()
            for p in range(p_ue):
                a_tp = steering_vec(n_tx, ue_aods[k, p])
                s_proj = (a_tp.conj()[None, :] @ X_tx).ravel()
                y_u += ue_gains[k, p] * apply_path_td(s_proj, int(ue_delays[k, p]), float(ue_dops[k, p]), N_SUB)
            y_daft = daft(y_u[N_CPP:], l1, l2)
            A_mat, params = dicts[k]
            A_g = A_mat[GUARD_WIN, :]
            y_g = y_daft[GUARD_WIN]
            res_g = y_g.copy()
            sel = []
            for _ in range(p_ue):
                corrs = np.abs(A_g.conj().T @ res_g) ** 2 / (np.sum(np.abs(A_g) ** 2, axis=0) + 1e-12)
                idx_b = int(np.argmax(corrs))
                sel.append(idx_b)
                ag = A_g[:, idx_b]
                res_g = res_g - ag * (np.vdot(ag, res_g) / (np.vdot(ag, ag) + 1e-12))
            ghat, _, _, _ = np.linalg.lstsq(A_g[:, sel], y_g, rcond=None)
            # Subtract estimated pilot
            y_clean = y_daft - A_mat[:, sel] @ ghat
            # Effective channel on DATA_IDX: note pilot had amplitude p_amp * en_norm, data has scale_d * en_norm!
            ratio_dp = scale_d / p_amp
            H_eff = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
            for idx_p, s_i in enumerate(sel):
                dl, nu = params[s_i]
                shifted = apply_path_td(td_basis, dl, nu, N_SUB)[:, N_CPP:]
                H_eff += (ghat[idx_p] * ratio_dp) * daft(shifted, l1, l2).T
            # Blind noise estimate from guard residual
            sig2_hat = max(float(np.mean(np.abs(y_g - A_g[:, sel] @ ghat) ** 2)), 1e-4)
            W_mmse = np.linalg.solve(H_eff.conj().T @ H_eff + sig2_hat * np.eye(N_DATA), H_eff.conj().T)
            d_est = W_mmse @ y_clean
            # Post-MMSE effective gain & variance per symbol
            diag_g = np.real(np.sum(W_mmse * H_eff.T, axis=1))
            mse_i = np.maximum(1.0 - diag_g, 1e-4)
            z_eq = d_est / (diag_g + 1e-9)
            snr_i = (diag_g ** 2) / mse_i
            llr0 = np.clip(2.0 * np.sqrt(2.0) * np.real(z_eq) * snr_i, -25.0, 25.0)
            llr1 = np.clip(-2.0 * np.sqrt(2.0) * np.imag(z_eq) * snr_i, -25.0, 25.0)
            llr_ilv = np.empty(2 * N_DATA, dtype=np.float64)
            llr_ilv[0::2] = llr0
            llr_ilv[1::2] = llr1
            llr_de = np.empty_like(llr_ilv)
            llr_de[perm_list[k]] = llr_ilv
            b_dec = viterbi_decode_rate12(llr_de)
            if not np.array_equal(b_dec, bits_true[k]):
                ue_word_errs += 1

        # 2) Bistatic S-RX Received Signal
        Y_srx = srx_noise.copy()
        # Direct LoS (delay=0, dop=0)
        s_los = (a_t_los.conj()[None, :] @ X_tx).ravel()
        Y_srx += beta_los * a_r_los[:, None] * s_los[None, :]
        # Moving Clutter
        for c in range(p_clut):
            a_rc = steering_vec(m_rx, clut_r_sin[c]) / np.sqrt(m_rx)
            a_tc = steering_vec(n_tx, clut_t_sin[c])
            sc = (a_tc.conj()[None, :] @ X_tx).ravel()
            Y_srx += clut_g[c] * a_rc[:, None] * apply_path_td(sc, int(clut_delays[c]), float(clut_dops[c]), N_SUB)[None, :]
        # Weak Target
        if h1:
            a_rt = steering_vec(m_rx, tgt_r_sin) / np.sqrt(m_rx)
            a_tt = steering_vec(n_tx, tgt_t_sin)
            st_w = (a_tt.conj()[None, :] @ X_tx).ravel()
            Y_srx += tgt_alpha * a_rt[:, None] * apply_path_td(st_w, tgt_delay, tgt_dop, N_SUB)[None, :]

        if mode_sense == "genie":
            stat = sensing_ota_subspace_glrt(Y_srx, a_r_los, td_st)
            return stat, ue_word_errs / k_ue, 0.0

        if mode_sense == "pilot_only":
            stat = sensing_pilot_only_glrt(Y_srx, xp_st)
            return stat, ue_word_errs / k_ue, 1.0

        # OTA LoS Decoding at S-RX!
        # Beamform toward estimated/known LoS RX direction (blindly principal eigenvector of Y_srx works too since LoS/clutter!)
        # Wait: use blind spatial beam toward strongest delay=0 pilot peak!
        Y_srx_daft = daft(Y_srx[:, N_CPP:], l1, l2)  # 4 x N_SUB
        P_mat = Y_srx_daft[:, PILOT_BINS]  # 4 x 3
        u_rx, _, _ = np.linalg.svd(P_mat, full_matrices=False)
        w_rx_los = u_rx[:, 0]  # completely blind RX LoS spatial combiner!
        y_los_daft = w_rx_los.conj().T @ Y_srx_daft  # (N_SUB,)
        # Blind estimate of effective LoS stream gains on DATA_IDX from PILOT_BINS [16, 17, 18]!
        ratio_dp = scale_d / p_amp
        g_eff_hat = y_los_daft[PILOT_BINS] * ratio_dp
        # Blind noise+clutter variance on empty guard bins [3..13, 21..28]
        empty_g = np.concatenate([np.arange(3, 14), np.arange(21, 29)])
        sig2_los_hat = max(float(np.median(np.abs(y_los_daft[empty_g]) ** 2)) / np.log(2.0), 1e-3)

        D_hat_ota, b_ota = ota_decode_streams(y_los_daft[DATA_IDX], g_eff_hat, sig2_los_hat, perm_list)
        ota_ser = float(np.mean(D_hat_ota != D_syms))

        S_hat = np.zeros((k_ue, N_SUB), dtype=np.complex128)
        S_hat[:, DATA_IDX] = scale_d * D_hat_ota
        for k in range(k_ue):
            S_hat[k, PILOT_BINS[k]] = p_amp
        td_st_hat = add_cpp(idaft(S_hat, l1, l2), N_CPP, c1_u) * en_norm
        stat = sensing_ota_subspace_glrt(Y_srx, w_rx_los, td_st_hat)
        return stat, ue_word_errs / k_ue, ota_ser

    out = {}
    out["Genie_FullFronthaul_AFDM"] = run_arm(W_dy, rho_pil=0.10, is_afdm=True, mode_sense="genie")
    out["Prop_DyadicNull_OTA_AFDM"] = run_arm(W_dy, rho_pil=0.10, is_afdm=True, mode_sense="ota")
    out["Abl_EqPowerRot_OTA_AFDM"]  = run_arm(W_eq, rho_pil=0.10, is_afdm=True, mode_sense="ota")
    out["Abl_StdZF_OTA_AFDM"]       = run_arm(W_zf, rho_pil=0.10, is_afdm=True, mode_sense="ota")
    out["Bemani25_GuardPil10_AFDM"] = run_arm(W_zf, rho_pil=0.10, is_afdm=True, mode_sense="pilot_only")
    out["Bemani25_GuardPil35_AFDM"] = run_arm(W_zf, rho_pil=0.35, is_afdm=True, mode_sense="pilot_only")
    out["Prop_DyadicNull_OTA_OFDM"] = run_arm(W_dy, rho_pil=0.10, is_afdm=False, mode_sense="ota")
    return out

if __name__ == "__main__":
    t0 = time.time()
    check_superposition_packing()
    n_cal, n_h1, pfa = 40, 40, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(20261205101)
    rng1 = np.random.default_rng(20261205202)
    h0 = [eval_trial(rng0, h1=False) for _ in range(n_cal)]
    h1 = [eval_trial(rng1, h1=True) for _ in range(n_h1)]
    print(f"\n=== Paired Bistatic MU-MIMO ISAC Results (Pfa={pfa}, n_cal={n_cal}, n_h1={n_h1}) ===")
    print(f"{'Method':28s} | {'Pd@Pfa=5%':>10s} | {'C-UE FER':>10s} | {'S-RX OTA SER':>12s} | {'H0 Thr':>8s}")
    print("-" * 78)
    for k in h0[0].keys():
        s0 = np.array([x[k][0] for x in h0])
        s1 = np.array([x[k][0] for x in h1])
        fer = np.mean([x[k][1] for x in h1]) * 100.0
        oser = np.mean([x[k][2] for x in h1]) * 100.0
        thr = float(np.sort(s0)[b_idx - 1])
        pd = float(np.mean(s1 > thr) * 100.0)
        print(f"{k:28s} | {pd:9.1f}% | {fer:9.1f}% | {oser:11.2f}% | {thr:8.2f}")
    print(f"Elapsed: {time.time() - t0:.2f}s")
