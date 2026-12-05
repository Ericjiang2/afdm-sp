import time
import numpy as np

t0 = time.time()
rng = np.random.default_rng(2026)
N = 256
L_cp = 8
Q_bem = 5
q_list = np.arange(-2, 3)
n = np.arange(N)
F = np.fft.fft(np.eye(N), norm="ortho")
c1 = 5.0 / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n**2))
B_time = np.exp(1j * 2 * np.pi * n[:, None] * q_list[None, :] / N)

W = L_cp * Q_bem  # 40
oh_bins = 2 * W + 2  # 82 bins (32.0% overhead)
p_pos = W
win_idx = np.arange(2, W + 3)  # 41 clean bins
data_idx = np.arange(oh_bins, N)

p_energy = 0.25 * N
xp = np.zeros(N, dtype=complex)
xp[p_pos] = np.sqrt(p_energy)
dpow = (N - p_energy) / len(data_idx)
x_time_p = A.conj().T @ xp
Phi_full_p = A @ np.column_stack([np.roll(x_time_p, l) * B_time[:, qi] for l in range(L_cp) for qi in range(Q_bem)])
Phi_p = Phi_full_p[win_idx, :]
print("Clean pilot leakage check max off-data:", float(np.max(np.abs(Phi_full_p[data_idx, :]))))

R_box = np.eye(W) / W
for snr_db in [4.0, 8.0, 12.0]:
    sigma2 = 10.0 ** (-snr_db / 10.0)
    res = {k: [] for k in ["TrueH", "Genie", "Box", "ThrLS", "SBL", "SBL_R2", "Genie_R2"]}
    nmses = {k: [] for k in ["Genie", "Box", "ThrLS", "SBL", "SBL_R2", "Genie_R2"]}
    for _ in range(30):
        taus = rng.uniform(0.3, 6.2, size=3)
        pows = np.exp(-taus / 3.0)
        pows /= pows.sum()
        fd = rng.uniform(0.25, 1.25)
        nu0 = rng.uniform(-0.3, 0.3)
        l_grid = np.arange(L_cp)
        th_cov = np.linspace(-np.pi, np.pi, 32, endpoint=False)
        R_g = np.zeros((W, W), dtype=complex)
        H_T = np.zeros((N, N), dtype=complex)
        for c in range(3):
            wl = np.sinc(l_grid - taus[c]) * (0.5 + 0.5 * np.cos(np.pi * np.clip((l_grid - taus[c]) / 2.5, -1, 1)))
            wl /= np.linalg.norm(wl)
            Cq = (B_time.conj().T @ np.exp(1j * 2 * np.pi * n[:, None] * (nu0 + fd * np.cos(th_cov))[None, :] / N)) / N
            V = np.einsum("l,qr->lqr", wl, Cq).reshape(W, 32)
            R_g += (pows[c] / 32.0) * (V @ V.conj().T)
            ths = rng.uniform(-np.pi, np.pi, size=16)
            amps = (rng.standard_normal(16) + 1j * rng.standard_normal(16)) * np.sqrt(pows[c] / 32.0)
            d_sum = np.exp(1j * 2 * np.pi * n[:, None] * (nu0 + fd * np.cos(ths))[None, :] / N) @ amps
            for l in range(L_cp):
                H_T[n, (n - l) % N] += wl[l] * d_sum
        H_af = A @ H_T @ A.conj().T
        xd = (rng.choice([1.0, -1.0], len(data_idx)) + 1j * rng.choice([1.0, -1.0], len(data_idx))) / np.sqrt(2.0)
        x = xp.copy()
        x[data_idx] = xd * np.sqrt(dpow)
        y = H_af @ x + np.sqrt(sigma2 / 2) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        yw = y[win_idx]

        def eval_H(H_h, mse_h):
            yd = y - H_h @ xp
            Hd = H_h[:, data_idx] * np.sqrt(dpow)
            G_eq = Hd.conj().T @ np.linalg.inv(Hd @ Hd.conj().T + (sigma2 + mse_h * dpow) * np.eye(N))
            xe = G_eq @ yd
            dg = np.real(np.sum(G_eq * Hd.T, axis=1))
            mu = xe / np.maximum(dg, 1e-4)
            var = np.maximum((1 - dg) / np.maximum(dg, 1e-4), 1e-4)
            lr = np.clip(2 * np.sqrt(2) * np.real(mu) / var, -25, 25)
            li = np.clip(2 * np.sqrt(2) * np.imag(mu) / var, -25, 25)
            mi = (1 - np.mean(np.log2(1 + np.exp(-np.sign(np.real(xd)) * lr)))) + (1 - np.mean(np.log2(1 + np.exp(-np.sign(np.imag(xd)) * li))))
            sx = (np.tanh(lr / 2) + 1j * np.tanh(li / 2)) / np.sqrt(2.0)
            sv = 1.0 - np.abs(sx) ** 2
            return mi, sx, sv

        def g2H(gv):
            D_all = B_time @ gv.reshape(L_cp, Q_bem).T
            HT = np.zeros((N, N), dtype=complex)
            for l in range(L_cp):
                HT[n, (n - l) % N] = D_all[:, l]
            return A @ HT @ A.conj().T

        res["TrueH"].append(eval_H(H_af, 0.0)[0])
        gg = R_g @ Phi_p.conj().T @ np.linalg.solve(Phi_p @ R_g @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)), yw)
        Hg = g2H(gg); mg = np.linalg.norm(Hg - H_af)**2 / N; nmses["Genie"].append(mg)
        mig, sxg, svg = eval_H(Hg, mg); res["Genie"].append(mig)

        gb = R_box @ Phi_p.conj().T @ np.linalg.solve(Phi_p @ R_box @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)), yw)
        Hb = g2H(gb); mb = np.linalg.norm(Hb - H_af)**2 / N; nmses["Box"].append(mb); res["Box"].append(eval_H(Hb, mb)[0])

        gls = np.linalg.lstsq(Phi_p, yw, rcond=None)[0]
        gls[np.abs(gls)**2 < 2.5 * sigma2 / p_energy] = 0.0
        Ht = g2H(gls); mt = np.linalg.norm(Ht - H_af)**2 / N; nmses["ThrLS"].append(mt); res["ThrLS"].append(eval_H(Ht, mt)[0])

        gam = np.ones(W) / W
        for _ in range(8):
            Rs = np.diag(gam)
            Ks = Rs @ Phi_p.conj().T @ np.linalg.inv(Phi_p @ Rs @ Phi_p.conj().T + sigma2 * np.eye(len(win_idx)))
            gs = Ks @ yw
            sd = np.real(gam - np.sum(Ks * (Phi_p @ Rs).T, axis=1))
            gam = np.maximum(np.abs(gs)**2 + sd, 1e-7)
        Hs = g2H(gs); ms = np.linalg.norm(Hs - H_af)**2 / N; nmses["SBL"].append(ms)
        mis, sxs, svs = eval_H(Hs, ms); res["SBL"].append(mis)

        # R3 iterative soft data feedback (1 round) for Genie and SBL
        for name, sx_cur, sv_cur, R_prior in [("Genie_R2", sxg, svg, R_g), ("SBL_R2", sxs, svs, np.diag(gam))]:
            xh = xp.copy(); xh[data_idx] = sx_cur * np.sqrt(dpow)
            xt_h = A.conj().T @ xh
            Phi_f = A @ np.column_stack([np.roll(xt_h, l) * B_time[:, qi] for l in range(L_cp) for qi in range(Q_bem)])
            en_f = sigma2 + dpow * float(np.mean(sv_cur)) * (len(data_idx) / N)
            gf = R_prior @ Phi_f.conj().T @ np.linalg.solve(Phi_f @ R_prior @ Phi_f.conj().T + en_f * np.eye(N), y)
            Hf = g2H(gf); mf = np.linalg.norm(Hf - H_af)**2 / N
            nmses[name].append(mf); res[name].append(eval_H(Hf, mf)[0])

    print(
        f"SNR={snr_db:4.1f} | MI: TrueH={np.mean(res['TrueH']):.3f} Genie={np.mean(res['Genie']):.3f}/{np.mean(res['Genie_R2']):.3f} "
        f"Box={np.mean(res['Box']):.3f} ThrLS={np.mean(res['ThrLS']):.3f} SBL={np.mean(res['SBL']):.3f}/{np.mean(res['SBL_R2']):.3f} "
        f"| NMSE(dB): Genie={10*np.log10(np.mean(nmses['Genie'])):.1f} Box={10*np.log10(np.mean(nmses['Box'])):.1f} SBL={10*np.log10(np.mean(nmses['SBL'])):.1f}"
    )
print(f"Done in {time.time()-t0:.2f}s")
