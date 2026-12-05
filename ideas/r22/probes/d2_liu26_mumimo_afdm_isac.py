"""Draft D2 probe: MU-MIMO-AFDM ISAC WMMSE-MM beamforming (arXiv:2607.05119, Rang Liu et al., Jul 2026).

Result: DROPPED.
- Under same_angle per user, bin-invariant AFDM equals bin-invariant OFDM by unitary invariance:
  nu_max=0.1: AFDM 114.785 bps vs OFDM 114.906 bps; nu_max=1.0: AFDM 114.633 vs OFDM 113.634 bps.
- Under distinct_wide per-path angles (comm-only check): per-bin OFDM (111.75 bps) beats per-bin AFDM
  (92.39 bps) by +21%, while per-bin AFDM barely beats bin-invariant AFDM (92.14 bps, +0.27%).
- With sensing constraint (this script), bin-invariant AFDM == bin-invariant OFDM (95.992 vs 96.011
  at nu_max=0.1; 105.774 vs 105.774 at nu_max=1.0). Thus accelerating per-bin AFDM WMMSE-MM has no
  non-trivial AFDM-specific value over bin-invariant / OFDM beamforming.
"""
import numpy as np
import scipy.linalg as la
import scipy.optimize as opt

rng = np.random.default_rng(42)
N = 64
Nt = 6
K = 3
Ls = 3
Q = 8
lmax = 8
Ncpp = 10
P_path = 3
Pmax = 10 ** (15 / 10)
sig2 = 1.0
thetas_sen = np.linspace(30.0, 50.0, 5)


def steering(theta, nt):
    return np.exp(-1j * np.pi * np.arange(nt) * np.sin(np.deg2rad(theta)))


A_sen = np.array([steering(th, Nt) for th in thetas_sen])


def make_A(n, c1, c2):
    idx = np.arange(n)
    l1 = np.exp(-1j * 2 * np.pi * c1 * idx**2)
    l2 = np.exp(-1j * 2 * np.pi * c2 * idx**2)
    f = np.fft.fft(np.eye(n), norm="ortho")
    return (l2[:, None] * f) * l1[None, :]


def solve_dual_qcqp_bin_inv(tw_sum, bk_sum, wc_ref, ws_ref, a_sen, gamma_s, pmax, n):
    w_ref = np.hstack([wc_ref.T, ws_ref])
    b0 = np.hstack([bk_sum.T, np.zeros((Nt, Ls), dtype=complex)])
    n_th = a_sen.shape[0]
    gs = [n * np.outer(a_sen[i], a_sen[i].conj() @ w_ref) for i in range(n_th)]
    rhs_s = np.array(
        [gamma_s + n * float(np.sum(np.abs(a_sen[i].conj() @ w_ref) ** 2)) for i in range(n_th)]
    )
    evals, evecs = la.eigh(tw_sum)
    evals = np.maximum(evals, 1e-12)
    b_e = evecs.conj().T @ b0
    gs_e = [evecs.conj().T @ g for g in gs]

    def dual_neg_fg(z):
        lam = z[:n_th]
        mu = z[n_th]
        r_mat = b_e.copy()
        for i in range(n_th):
            r_mat += lam[i] * gs_e[i]
        inv_d = 1.0 / (evals + mu * n)
        w_e = inv_d[:, None] * r_mat
        val = (
            -float(np.sum((np.abs(r_mat) ** 2) * inv_d[:, None]))
            + float(np.dot(lam, rhs_s))
            - mu * pmax
        )
        g_lam = np.array(
            [-2.0 * float(np.vdot(w_e, gs_e[i]).real) + rhs_s[i] for i in range(n_th)]
        )
        g_mu = n * float(np.sum(np.abs(w_e) ** 2)) - pmax
        return -val, np.concatenate([-g_lam, [-g_mu]])

    res = opt.minimize(
        dual_neg_fg,
        np.zeros(n_th + 1),
        jac=True,
        method="L-BFGS-B",
        bounds=[(0.0, None)] * (n_th + 1),
        options={"ftol": 1e-12, "gtol": 1e-8},
    )
    lam = res.x[:n_th]
    mu = res.x[n_th]
    r_mat = b_e.copy()
    for i in range(n_th):
        r_mat += lam[i] * gs_e[i]
    w_opt = evecs @ ((1.0 / (evals + mu * n))[:, None] * r_mat)
    return w_opt[:, :K].T, w_opt[:, K:]


if __name__ == "__main__":
    for nu_max in [0.1, 1.0]:
        for mode in ["same_angle", "distinct_wide"]:
            user_thetas = [-45.0, -10.0, 20.0]
            user_data = []
            for k in range(K):
                ls = rng.choice(lmax + 1, P_path, replace=False)
                nus = rng.uniform(-nu_max, nu_max, P_path)
                alphas = (
                    rng.standard_normal(P_path) + 1j * rng.standard_normal(P_path)
                ) / np.sqrt(2 * P_path)
                ths = (
                    np.full(P_path, user_thetas[k])
                    if mode == "same_angle"
                    else rng.uniform(-60, 60, P_path)
                )
                user_data.append((ls, nus, alphas, ths))
            for wf, c1, c2 in [("AFDM", (2 * nu_max + 1) / (2 * N), 1 / (2 * N)), ("OFDM", 0.0, 0.0)]:
                a_mat = make_A(N, c1, c2)
                h_list = []
                for ls, nus, alphas, ths in user_data:
                    es = []
                    for l_tap, nu in zip(ls, nus):
                        rows = np.arange(N)
                        cols = (rows - l_tap) % N
                        cpp = np.where(
                            rows < l_tap,
                            np.exp(-1j * 2 * np.pi * c1 * (N**2 - 2 * N * (l_tap - rows))),
                            1.0,
                        )
                        t_mat = np.zeros((N, N), dtype=complex)
                        t_mat[rows, cols] = cpp * np.exp(1j * 2 * np.pi * nu * rows / N)
                        es.append(a_mat @ t_mat @ a_mat.conj().T)
                    as_v = [steering(th, Nt).conj() for th in ths]
                    hq_l = []
                    for q in range(Q):
                        hq = np.zeros((N, N, Nt), dtype=complex)
                        for p in range(P_path):
                            bq = np.exp(1j * 2 * np.pi * nus[p] * q * (N + Ncpp) / N)
                            hq += (alphas[p] * bq) * es[p][:, :, None] * as_v[p][None, None, :]
                        hq_l.append(hq)
                    h_list.append(hq_l)
                gamma_s = 0.25 * Pmax * Nt
                a_mid = steering(40.0, Nt) / np.sqrt(Nt)
                wc = np.zeros((K, Nt), dtype=complex)
                ws = np.zeros((Nt, Ls), dtype=complex)
                ws[:, 0] = a_mid * np.sqrt(0.6 * Pmax / N)
                for k in range(K):
                    wc[k] = steering(user_thetas[k], Nt) / np.sqrt(Nt) * np.sqrt(0.4 * Pmax / (N * K))
                rx0 = N * (wc.T @ wc.conj() + ws @ ws.conj().T)
                p_sen0 = [float(np.real(A_sen[i].conj() @ rx0 @ A_sen[i])) for i in range(len(thetas_sen))]
                if min(p_sen0) < gamma_s:
                    ws[:, 0] *= np.sqrt(gamma_s / min(p_sen0) * 1.05)
                    sc = np.sqrt(Pmax / (N * (np.sum(np.abs(wc) ** 2) + np.sum(np.abs(ws) ** 2))))
                    wc *= sc
                    ws *= sc
                for _ in range(15):
                    tw_sum = np.zeros((Nt, Nt), dtype=complex)
                    bk_sum = np.zeros((K, Nt), dtype=complex)
                    for k in range(K):
                        for q in range(Q):
                            hk = h_list[k][q]
                            hwc = [np.einsum("nmt,t->nm", hk, wc[j]) for j in range(K)]
                            hws = [np.einsum("nmt,t->nm", hk, ws[:, l_idx]) for l_idx in range(Ls)]
                            c_mat = sig2 * np.eye(N, dtype=complex)
                            for m_mat in hwc + hws:
                                c_mat += m_mat @ m_mat.conj().T
                            uk = np.linalg.solve(c_mat, hwc[k])
                            ek = np.eye(N, dtype=complex) - hwc[k].conj().T @ uk
                            mk = np.linalg.inv(ek)
                            um = uk @ mk
                            hu = np.einsum("rmt,rn->mtn", hk.conj(), uk)
                            hum = np.einsum("mtn,nj->mtj", hu, mk)
                            tw_sum += np.einsum("mtj,msj->ts", hum, hu.conj()) / (Q * np.log(2))
                            bk_sum[k] += np.einsum("rmt,rm->t", hk.conj(), um) / (Q * np.log(2))
                    wc, ws = solve_dual_qcqp_bin_inv(tw_sum, bk_sum, wc, ws, A_sen, gamma_s, Pmax, N)
                rate = 0.0
                for k in range(K):
                    for q in range(Q):
                        hk = h_list[k][q]
                        hwc = [np.einsum("nmt,t->nm", hk, wc[j]) for j in range(K)]
                        hws = [np.einsum("nmt,t->nm", hk, ws[:, l_idx]) for l_idx in range(Ls)]
                        sig = sig2 * np.eye(N, dtype=complex)
                        for j in range(K):
                            if j != k:
                                sig += hwc[j] @ hwc[j].conj().T
                        for m_mat in hws:
                            sig += m_mat @ m_mat.conj().T
                        c_mat = sig + hwc[k] @ hwc[k].conj().T
                        _, ld1 = np.linalg.slogdet(c_mat)
                        _, ld2 = np.linalg.slogdet(sig)
                        rate += (ld1 - ld2) / (np.log(2) * Q)
                rx = N * (wc.T @ wc.conj() + ws @ ws.conj().T)
                min_p = min(
                    float(np.real(A_sen[i].conj() @ rx @ A_sen[i])) for i in range(len(thetas_sen))
                )
                print(
                    f"nu_max={nu_max:.1f} {mode:13s} {wf}: bin_inv R={rate:.3f} bps "
                    f"(min_psen={min_p:.1f} / {gamma_s:.1f})"
                )
