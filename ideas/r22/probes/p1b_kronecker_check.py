import numpy as np

rng = np.random.default_rng(2026)
N = 256; L_cp = 8; Q_bem = 5; q_list = np.arange(-2, 3); n = np.arange(N)
F = np.fft.fft(np.eye(N), norm="ortho")
c1 = 5.0 / (2.0 * N); c2 = 1.0 / (2.0 * np.pi * N)
A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n**2))
B_time = np.exp(1j * 2 * np.pi * n[:, None] * q_list[None, :] / N)
W = L_cp * Q_bem; p_pos = W; win_idx = np.arange(2, W + 3)
p_energy = 0.25 * N; xp = np.zeros(N, dtype=complex); xp[p_pos] = np.sqrt(p_energy)
xt_p = A.conj().T @ xp
Phi_p = (A @ np.column_stack([np.roll(xt_p, l) * B_time[:, qi] for l in range(L_cp) for qi in range(Q_bem)]))[win_idx, :]

tau_grid = np.linspace(0.0, 7.0, 29)
l_grid = np.arange(L_cp)
W_tau = []
for tc in tau_grid:
    wl = np.sinc(l_grid - tc) * (0.5 + 0.5 * np.cos(np.pi * np.clip((l_grid - tc) / 2.5, -1, 1)))
    wl /= np.linalg.norm(wl)
    W_tau.append(wl)
W_tau = np.column_stack(W_tau)  # (8, 29)
Phi_fine = Phi_p @ np.kron(W_tau, np.eye(Q_bem))  # (41, 145)

snr_db = 6.0; sigma2 = 10.0 ** (-snr_db / 10.0)
e_gen, e_stat, e_sbl_on, e_sbl_off, e_kron = [], [], [], [], []
R_stat = np.zeros((W, W), dtype=complex)
for _ in range(100):
    ts = rng.uniform(0.3, 6.2, size=3); ps = np.exp(-ts / 3.0); ps /= ps.sum()
    fd = rng.uniform(0.25, 1.25); nu0 = rng.uniform(-0.3, 0.3); th_c = np.linspace(-np.pi, np.pi, 16, endpoint=False)
    for c in range(3):
        wl = np.sinc(l_grid - ts[c]) * (0.5 + 0.5 * np.cos(np.pi * np.clip((l_grid - ts[c]) / 2.5, -1, 1))); wl /= np.linalg.norm(wl)
        Cq = (B_time.conj().T @ np.exp(1j * 2 * np.pi * n[:, None] * (nu0 + fd * np.cos(th_c))[None, :] / N)) / N
        V = np.einsum("l,qr->lqr", wl, Cq).reshape(W, 16)
        R_stat += (ps[c] / 1600.0) * (V @ V.conj().T)

for _ in range(40):
    ts = rng.uniform(0.3, 6.2, size=3); ps = np.exp(-ts / 3.0); ps /= ps.sum()
    fd = rng.uniform(0.25, 1.25); nu0 = rng.uniform(-0.3, 0.3); th_c = np.linspace(-np.pi, np.pi, 32, endpoint=False)
    R_g = np.zeros((W, W), dtype=complex); g_true = np.zeros(W, dtype=complex)
    for c in range(3):
        wl = np.sinc(l_grid - ts[c]) * (0.5 + 0.5 * np.cos(np.pi * np.clip((l_grid - ts[c]) / 2.5, -1, 1))); wl /= np.linalg.norm(wl)
        Cq = (B_time.conj().T @ np.exp(1j * 2 * np.pi * n[:, None] * (nu0 + fd * np.cos(th_c))[None, :] / N)) / N
        V = np.einsum("l,qr->lqr", wl, Cq).reshape(W, 32)
        R_g += (ps[c] / 32.0) * (V @ V.conj().T)
        ths = rng.uniform(-np.pi, np.pi, size=16); amps = (rng.standard_normal(16) + 1j * rng.standard_normal(16)) * np.sqrt(ps[c] / 32.0)
        cq_r = (B_time.conj().T @ (np.exp(1j * 2 * np.pi * n[:, None] * (nu0 + fd * np.cos(ths))[None, :] / N) @ amps)) / N
        g_true += np.kron(wl, cq_r)
    yw = Phi_p @ g_true + np.sqrt(sigma2 / 2) * (rng.standard_normal(len(win_idx)) + 1j * rng.standard_normal(len(win_idx)))
    nrm = np.linalg.norm(g_true)**2
    gg = R_g @ Phi_p.conj().T @ np.linalg.solve(Phi_p @ R_g @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)), yw)
    gs = R_stat @ Phi_p.conj().T @ np.linalg.solve(Phi_p @ R_stat @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)), yw)
    gam = np.ones(W) / W
    for _ in range(10):
        Rs = np.diag(gam); Ks = Rs @ Phi_p.conj().T @ np.linalg.inv(Phi_p @ Rs @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)))
        go = Ks @ yw; gam = np.maximum(np.abs(go)**2 + np.real(gam - np.sum(Ks * (Phi_p @ Rs).T, axis=1)), 1e-7)
    a_t = np.ones(29) / 29.0; b_q = np.ones(Q_bem) / Q_bem
    for _ in range(12):
        Rk = np.kron(np.diag(a_t), np.diag(b_q))
        Kk = Rk @ Phi_fine.conj().T @ np.linalg.inv(Phi_fine @ Rk @ Phi_fine.conj().T + sigma2 * np.eye(len(win_idx)))
        gk_f = Kk @ yw
        post_d = np.abs(gk_f)**2 + np.real(np.diag(Rk) - np.sum(Kk * (Phi_fine @ Rk).T, axis=1))
        P_mat = post_d.reshape(29, Q_bem)
        a_t = np.maximum(np.mean(P_mat / np.maximum(b_q[None, :], 1e-6), axis=1), 1e-7)
        b_q = np.maximum(np.mean(P_mat / np.maximum(a_t[:, None], 1e-6), axis=0), 1e-7)
        b_q /= np.sum(b_q)
    gk = np.kron(W_tau, np.eye(Q_bem)) @ gk_f
    a_t2 = np.ones(29) / 29.0
    for _ in range(12):
        Rk2 = np.kron(np.diag(a_t2), np.eye(Q_bem) / Q_bem)
        Kk2 = Rk2 @ Phi_fine.conj().T @ np.linalg.inv(Phi_fine @ Rk2 @ Phi_fine.conj().T + sigma2 * np.eye(len(win_idx)))
        gf2 = Kk2 @ yw
        post_d2 = np.abs(gf2)**2 + np.real(np.diag(Rk2) - np.sum(Kk2 * (Phi_fine @ Rk2).T, axis=1))
        a_t2 = np.maximum(np.sum(post_d2.reshape(29, Q_bem), axis=1), 1e-7)
    goff = np.kron(W_tau, np.eye(Q_bem)) @ gf2
    e_gen.append(np.linalg.norm(gg - g_true)**2 / nrm)
    e_stat.append(np.linalg.norm(gs - g_true)**2 / nrm)
    e_sbl_on.append(np.linalg.norm(go - g_true)**2 / nrm)
    e_sbl_off.append(np.linalg.norm(goff - g_true)**2 / nrm)
    e_kron.append(np.linalg.norm(gk - g_true)**2 / nrm)
print(
    f"SNR=6dB NMSE(dB): InstGenie={10*np.log10(np.mean(e_gen)):.2f}, StatPDP_LMMSE={10*np.log10(np.mean(e_stat)):.2f}, "
    f"OnGridSBL={10*np.log10(np.mean(e_sbl_on)):.2f}, OffGridGroupSBL={10*np.log10(np.mean(e_sbl_off)):.2f}, KronSBL={10*np.log10(np.mean(e_kron)):.2f}"
)
