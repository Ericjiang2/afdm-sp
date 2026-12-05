#!/usr/bin/env python3
"""Draft d2 probe: Reproduce Tasin & Rahman (arXiv:2610.33672) Table I, then test Ka/FR2 linewidth + PA."""
import time
import numpy as np

def main():
    t0 = time.time()
    rng = np.random.default_rng(7)

    # 16-QAM Gray (unit power) and 64-QAM Gray
    pam16 = np.array([-3, -1, 1, 3], dtype=float)
    g16 = (pam16[:, None] + 1j * pam16[None, :]).ravel() / np.sqrt(10.0)
    # Gray bits for 4-PAM: -3->00, -1->01, +1->11, +3->10
    gray4 = np.array([[0,0],[0,1],[1,1],[1,0]], dtype=int)
    bits16 = np.array([np.concatenate([gray4[i], gray4[j]]) for i in range(4) for j in range(4)])

    N = 256
    n_idx = np.arange(N)
    fs = 30e3 * N  # 7.68 MHz (Tasin Section II-A)
    delays = np.array([0, 1, 2, 4, 6, 9])
    P = len(delays)
    # Exponential power profile (Tasin Section II-B)
    pdp = np.exp(-0.2 * delays)
    pdp /= pdp.sum()

    def make_A(c1, c2):
        F = np.fft.fft(np.eye(N), norm="ortho")
        return np.diag(np.exp(-1j * 2 * np.pi * c2 * n_idx**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n_idx**2))

    def pa_rapp(s, ibo_db):
        kappa = 10.0 ** (-ibo_db / 20.0)
        u = kappa * s
        r = np.abs(u)
        # Tasin Eq. (3): p=2, alpha=0.1 rad
        g = 1.0 / (1.0 + r**4)**0.25
        phi = 0.1 * (r**2) / (1.0 + r**2)
        return (g * np.exp(1j * phi) * u) / kappa

    # Bussgang constants B and sigma_eta^2 (Tasin Eq. 9)
    def bussgang_consts(ibo_db):
        kappa = 10.0 ** (-ibo_db / 20.0)
        u = np.linspace(1e-6, 25.0, 20000)
        du = u[1] - u[0]
        pdf = np.exp(-u)
        r = kappa * np.sqrt(u)
        g_val = r / (1.0 + r**4)**0.25
        phi = 0.1 * (r**2) / (1.0 + r**2)
        B = (1.0 / kappa) * np.sum(pdf * g_val * np.exp(1j * phi) * np.sqrt(u)) * du
        p_out = (1.0 / kappa**2) * np.sum(pdf * (g_val**2)) * du
        sig_eta2 = p_out - np.abs(B)**2
        return B, sig_eta2

    B5, se5 = bussgang_consts(5.0)
    print(f"Check Tasin Sec IV-B (IBO=5dB): |B|={abs(B5):.3f} (paper 0.914), argB={np.degrees(np.angle(B5)):.1f}deg (paper 1.9deg), sig_eta2={se5:.4f} (paper 0.0069)")

    def build_Ht(nu, h, c1):
        Ht = np.zeros((N, N), dtype=complex)
        for l, v, g in zip(delays, nu, h):
            idx = (n_idx - l) % N
            cpp = np.where(n_idx < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l))), 1.0)
            Ht[n_idx, idx] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N)
        return Ht

    # Step 1: Reproduce Tasin Table I (IBO=5 dB, df=100 Hz, nu_max=1, Eb/N0=24 dB -> Es/N0=30 dB)
    c1_afdm = (2 * (1 + 2) + 1) / (2 * N)  # Eq. (1): 7/(2N)
    c2_afdm = 1.0 / (2 * N)
    A_afdm = make_A(c1_afdm, c2_afdm)
    A_ofdm = make_A(0.0, 0.0)

    for name, A, c1 in [("AFDM", A_afdm, c1_afdm), ("OFDM", A_ofdm, 0.0)]:
        AH = A.conj().T
        B, se2 = bussgang_consts(5.0)
        W_gain = np.conj(B) / (np.abs(B)**2 + se2)
        ber_lmmse, ber_trk, ber_post, ber_pre = [], [], [], []
        for ch in range(25):
            r_ch = np.random.default_rng(13 * ch + 7)
            h = (r_ch.standard_normal(P) + 1j * r_ch.standard_normal(P)) / np.sqrt(2) * np.sqrt(pdp)
            h /= np.linalg.norm(h)
            nu = 1.0 * np.cos(r_ch.uniform(0, 2 * np.pi, P))
            Ht = build_Ht(nu, h, c1)
            # Idealized sounding with one shared PN and PA-compressed single-subcarrier pilots
            sig_w = np.sqrt(2 * np.pi * 100.0 / fs)
            phi_snd = np.cumsum(r_ch.normal(0, sig_w, N))
            Phi_snd = np.diag(np.exp(1j * phi_snd))
            sigma2 = 10.0 ** (-30.0 / 10.0)  # Es/N0 = 24 + 6 = 30 dB
            H_hat = np.zeros((N, N), dtype=complex)
            for m in range(N):
                em = np.zeros(N, dtype=complex); em[m] = np.sqrt(N)
                sm = AH @ em
                zm = Phi_snd @ pa_rapp(sm, 5.0)
                ym = A @ (Ht @ zm + (r_ch.standard_normal(N)+1j*r_ch.standard_normal(N))*np.sqrt(sigma2/2))
                H_hat[:, m] = ym / np.sqrt(N)
            G_eq = np.linalg.solve(H_hat.conj().T @ H_hat + sigma2 * np.eye(N), H_hat.conj().T)
            for fr in range(8):
                si = r_ch.integers(0, 16, N)
                x = g16[si]
                phi_f = np.cumsum(r_ch.normal(0, sig_w, N))
                z = np.exp(1j * phi_f) * pa_rapp(AH @ x, 5.0)
                y = A @ (Ht @ z + (r_ch.standard_normal(N)+1j*r_ch.standard_normal(N))*np.sqrt(sigma2/2))
                sh = G_eq @ y
                ber_lmmse.append(np.mean(bits16[np.argmin(np.abs(sh[:,None]-g16[None,:]),axis=1)] != bits16[si]))
                # Tracker only
                v = sh.copy()
                for _ in range(3):
                    ck = g16[np.argmin(np.abs(v[:,None]-g16[None,:]),axis=1)]
                    v = v * np.exp(-1j * np.angle(np.vdot(ck, v)))
                ber_trk.append(np.mean(bits16[np.argmin(np.abs(v[:,None]-g16[None,:]),axis=1)] != bits16[si]))
                # Post (tracker -> gain)
                vp = v * (1.0 / np.abs(B))  # Wait: check W_gain vs 1/|B|! Note H_hat already scaled by B(pilot)!
                # Wait: in Tasin single-subcarrier pilot has |sm|=1 constant envelope!
                # Let's check what B_pilot is: g(kappa)/kappa! So H_hat = B_pilot * Heff, whereas data sees B_data * Heff!
                bp = np.abs(pa_rapp(np.ones(1), 5.0)[0])
                g_ratio = bp / np.abs(B)
                vp = v * g_ratio
                ber_post.append(np.mean(bits16[np.argmin(np.abs(vp[:,None]-g16[None,:]),axis=1)] != bits16[si]))
                # Pre (gain -> tracker)
                v2 = sh * g_ratio
                for _ in range(3):
                    ck = g16[np.argmin(np.abs(v2[:,None]-g16[None,:]),axis=1)]
                    v2 = v2 * np.exp(-1j * np.angle(np.vdot(ck, v2)))
                ber_pre.append(np.mean(bits16[np.argmin(np.abs(v2[:,None]-g16[None,:]),axis=1)] != bits16[si]))
        print(f"Tasin Table I {name} (x1e-2): LMMSE={100*np.mean(ber_lmmse):.2f} Trk={100*np.mean(ber_trk):.2f} Post={100*np.mean(ber_post):.2f} Pre={100*np.mean(ber_pre):.2f}")

    # Step 2: Now test Ka/FR2 linewidth (df = 2 kHz, 5 kHz) + IBO = 3 dB (16-QAM & 64-QAM) with Tx-side PN (Eq. 4)!
    pam64 = np.array([-7,-5,-3,-1,1,3,5,7], dtype=float)
    g64 = (pam64[:,None]+1j*pam64[None,:]).ravel()/np.sqrt(42.0)
    B3, se3 = bussgang_consts(3.0)
    bp3 = pa_rapp(np.ones(1), 3.0)[0]

    for df_hz in [1500.0, 4000.0]:
        sig_w = np.sqrt(2 * np.pi * df_hz / fs)
        # Wiener covariance for LMMSE/MAP phase smoother
        idx_mat = np.minimum.outer(n_idx, n_idx) + 1
        R_phi = (sig_w**2) * idx_mat
        s_tasin, s_dar_only, s_rxpn_dar_alt, s_txpn_dar_orac = [], [], [], []
        for ch in range(25):
            r_ch = np.random.default_rng(1000 + ch)
            h = (r_ch.standard_normal(P)+1j*r_ch.standard_normal(P))/np.sqrt(2)*np.sqrt(pdp); h/=np.linalg.norm(h)
            nu = 1.0 * np.cos(r_ch.uniform(0, 2*np.pi, P))
            Ht = build_Ht(nu, h, c1_afdm)
            Heff = A_afdm @ Ht @ A_afdm.conj().T
            AH = A_afdm.conj().T
            si = r_ch.integers(0, 64, N)
            x = g64[si]
            s = AH @ x
            phi_tx = np.cumsum(r_ch.normal(0, sig_w, N))
            z_pa = pa_rapp(s, 3.0)
            z = np.exp(1j * phi_tx) * z_pa
            sigma2 = 10.0 ** (-32.0 / 10.0)
            r = Ht @ z + (r_ch.standard_normal(N)+1j*r_ch.standard_normal(N))*np.sqrt(sigma2/2)
            y = A_afdm @ r

            # Gift exact Heff to ALL arms first to check if Tx-PN + PA breaks even with known H!
            G_buss = np.linalg.solve(np.abs(B3)**2 * (Heff.conj().T @ Heff) + (se3 + sigma2)*np.eye(N), np.conj(B3)*Heff.conj().T)
            xh = G_buss @ y
            # 1) Tasin Gain + CPE
            v = xh.copy()
            for _ in range(3):
                ck = g64[np.argmin(np.abs(v[:,None]-g64[None,:]),axis=1)]
                v = v * np.exp(-1j * np.angle(np.vdot(ck, v)))
            dec1 = np.argmin(np.abs(v[:,None]-g64[None,:]),axis=1)
            s_tasin.append(np.mean(dec1 != si))

            # 2) DAR + CPE (no time-varying PN)
            cur = dec1.copy()
            th_cpe = np.angle(np.vdot(g64[dec1], G_buss @ y))
            for _ in range(4):
                sr = AH @ g64[cur]
                dr = pa_rapp(sr, 3.0) - B3 * sr
                rc = r * np.exp(-1j * th_cpe) - Ht @ dr
                xh_d = np.linalg.solve(np.abs(B3)**2*(Heff.conj().T@Heff) + max(sigma2,1e-4)*np.eye(N), np.conj(B3)*Heff.conj().T @ (A_afdm @ rc))
                ck = g64[np.argmin(np.abs(xh_d[:,None]-g64[None,:]),axis=1)]
                th_cpe += np.angle(np.vdot(ck, xh_d))
                cur = np.argmin(np.abs((xh_d*np.exp(-1j*np.angle(np.vdot(ck,xh_d))))[:,None]-g64[None,:]),axis=1)
            s_dar_only.append(np.mean(cur != si))

            # 3) Naive Alternating Rx-side Kalman/MAP PN + Zhidkov DAR (standard single-end PN assumption r ≈ Phi_rx H z_pa)
            cur_a = dec1.copy()
            phi_est = np.zeros(N)
            for _ in range(6):
                sr = AH @ g64[cur_a]
                zr = pa_rapp(sr, 3.0)
                u_ref = Ht @ zr  # assumes r ≈ diag(exp(j phi)) * (Ht @ zr)
                # Reliability-weighted MAP Laplace / GN step for Wiener phi_est
                res_phase = np.angle(r * np.exp(-1j * phi_est) * np.conj(u_ref))
                w_obs = np.abs(u_ref)**2 / (sigma2 + 0.01)
                # Solve (diag(w_obs) + R_phi^(-1)) dphi = w_obs * res_phase
                dphi = np.linalg.solve(np.eye(N) + R_phi @ np.diag(w_obs), R_phi @ (w_obs * res_phase))
                phi_est = phi_est + dphi
                # De-rotate r as if Rx-PN and subtract DAR
                dr = zr - B3 * sr
                rc = r * np.exp(-1j * phi_est) - Ht @ dr
                xh_a = np.linalg.solve(np.abs(B3)**2*(Heff.conj().T@Heff) + max(sigma2,5e-4)*np.eye(N), np.conj(B3)*Heff.conj().T @ (A_afdm @ rc))
                cur_a = np.argmin(np.abs(xh_a[:,None]-g64[None,:]),axis=1)
            s_rxpn_dar_alt.append(np.mean(cur_a != si))

            # 4) Oracle True phi_tx + DAR
            cur_o = np.argmin(np.abs((np.linalg.solve(np.abs(B3)**2*(Heff.conj().T@Heff)+(se3+sigma2)*np.eye(N),
                    np.conj(B3)*(A_afdm @ np.diag(np.exp(-1j*phi_tx)) @ Ht.conj().T @ r)))[:,None]-g64[None,:]),axis=1)
            for _ in range(5):
                sr = AH @ g64[cur_o]
                dr = pa_rapp(sr, 3.0) - B3 * sr
                ro = r - Ht @ (np.exp(1j * phi_tx) * dr)
                H_txpn = Ht @ np.diag(np.exp(1j * phi_tx)) @ AH * B3
                xh_o = np.linalg.solve(H_txpn.conj().T @ H_txpn + sigma2*np.eye(N), H_txpn.conj().T @ ro)
                cur_o = np.argmin(np.abs(xh_o[:,None]-g64[None,:]),axis=1)
            s_txpn_dar_orac.append(np.mean(cur_o != si))

        print(f"64QAM IBO=3dB df={df_hz:.0f}Hz SNR=32dB | Tasin={np.mean(s_tasin):.4f} DAR+CPE={np.mean(s_dar_only):.4f} Alt_RxPN+DAR={np.mean(s_rxpn_dar_alt):.4f} Orac={np.mean(s_txpn_dar_orac):.4f}")
    print(f"Elapsed: {time.time()-t0:.2f}s")

if __name__ == "__main__":
    main()
