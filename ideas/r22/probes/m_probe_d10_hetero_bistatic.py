#!/usr/bin/env python3
"""
Fast 15-second probe d10 (Round 22, runner m):
Zero-Fronthaul Semi-Blind Bistatic ISAC under Moderate/Threshold Clutter-to-Noise Ratio (CNR)
where S-RX CANNOT reliably decode the high-rate communication codeword (e.g. 64-QAM rate-3/4 or 5/6,
intended for a close-in C-UE at high SNR), so R3 hard/soft decoding leaves random per-symbol posterior
uncertainty v_{m,k} = Var(x_{m,k} | y_m, H_c).

Tests whether:
  (1) Instantaneous Posterior-Covariance Whitened GLRT (Omega_m^{-1}) beats Keskin Oct 2026 DPU-MMSE
      (homoscedastic scalar variance) + Zhao Jul 2026 R3 Soft-SIC + Bemani Pilot-Only by >= +8 pp;
  (2) Or whether scalar LMMSE residual y_m - H_c x_hat already captures most of Omega_m^{-1}.
"""
import time
import numpy as np

t0 = time.time()

# 64-QAM unit-energy constellation
pam8 = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=np.float64) / np.sqrt(42.0)
qam64 = (pam8[:, None] + 1j * pam8[None, :]).ravel()


def bayes_mmse_64qam(z_eq, var_eq):
    """Exact symbol-by-symbol conditional mean and conditional variance for 64-QAM under z = x + e, e ~ CN(0, var_eq)."""
    # Vectorized over array z_eq, var_eq (shape (N,))
    diff2 = np.abs(z_eq[:, None] - qam64[None, :]) ** 2
    log_w = -diff2 / np.maximum(var_eq[:, None], 1e-9)
    log_w -= np.max(log_w, axis=1, keepdims=True)
    w = np.exp(log_w)
    w /= np.sum(w, axis=1, keepdims=True)
    mean = w @ qam64
    ex2 = w @ (np.abs(qam64) ** 2)
    var = np.maximum(ex2 - np.abs(mean) ** 2, 1e-6)
    return mean, var


def make_afdm_mat(N, c1, c2):
    n = np.arange(N)
    k = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (k ** 2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    # IDAFT: s = L1 * F^H * (L2 * x) -> A = diag(conj(L2)) @ F @ diag(conj(L1))
    A = (np.conj(L2)[:, None]) * F * (np.conj(L1)[None, :])
    return A


def run_test():
    N = 128
    M = 12  # 12 blocks -> 1536 samples
    Q = 5
    c1 = Q / (2.0 * N)
    c2 = 1.0 / (2.0 * np.pi * N)
    A = make_afdm_mat(N, c1, c2)
    AH = A.conj().T

    # Pilot + guard: 28 bins, data: 100 bins (rate ~78%)
    guard_bins = np.arange(28)
    pilot_bin = 14
    data_bins = np.arange(28, N)
    E_pilot = 16.0  # out of N=128 (12.5% pilot energy)
    E_data_per_sym = (N - E_pilot) / len(data_bins)

    n_idx = np.arange(N)

    def build_H_mat(taus, nus, hs):
        H = np.zeros((N, N), dtype=np.complex128)
        k_f = np.fft.fftfreq(N) * N
        # Fractional shift operator columns via FFT
        Eye_f = np.fft.fft(np.eye(N), axis=0)
        for tau, nu, h in zip(taus, nus, hs):
            shift_f = np.exp(-1j * 2 * np.pi * k_f[:, None] * tau / N)
            del_mat = np.fft.ifft(Eye_f * shift_f, axis=0)
            dop = np.exp(1j * 2 * np.pi * nu * n_idx / N)[:, None]
            H += h * (dop * del_mat)
        return H

    for cnr_db in [14.0, 18.0, 22.0]:
        n_h0, n_h1 = 60, 50
        pfa_idx = int(np.floor(0.95 * (n_h0 + 1))) - 1

        def sim_one(seed, has_tgt):
            r = np.random.default_rng(seed)
            Pc = 4
            taus_c = r.uniform(0.5, 4.0, size=Pc)
            nus_c = r.uniform(-0.08, 0.08, size=Pc)
            hs_c = (r.standard_normal(Pc) + 1j * r.standard_normal(Pc)) / np.sqrt(2 * Pc) * (10 ** (cnr_db / 20.0))

            tau_t = r.uniform(1.0, 8.0)
            nu_t_slow = r.choice([-1, 1]) * r.uniform(2.0, 4.5)  # cycles across M blocks
            # Target integrated SNR ~ +14.5 dB
            h_t = np.exp(1j * r.uniform(0, 2 * np.pi)) * (10 ** (-17.0 / 20.0)) if has_tgt else 0.0

            # AssumeGenie H_c first (GATES §3 Q3 check: how much gap exists even with exact H_c?)
            H_c0 = build_H_mat(taus_c, nus_c, hs_c)
            H_t0 = build_H_mat([tau_t], [0.0], [1.0])

            Y_list, S_pilot_list, S_hat_list, R_homo_list, R_whiten_list, S_true_list = [], [], [], [], [], []
            v_bar_list = []

            for m in range(M):
                # Slow-time rotation of clutter and target
                rot_c = np.exp(1j * 2 * np.pi * nus_c * m)  # wait: nus_c per block
                H_cm = build_H_mat(taus_c, nus_c, hs_c * rot_c)

                x_daft = np.zeros(N, dtype=np.complex128)
                x_daft[pilot_bin] = np.sqrt(E_pilot)
                syms = qam64[r.integers(0, 64, size=len(data_bins))]
                x_daft[data_bins] = np.sqrt(E_data_per_sym) * syms
                s_tx = AH @ x_daft

                w = (r.standard_normal(N) + 1j * r.standard_normal(N)) / np.sqrt(2)
                y_m = H_cm @ s_tx + w
                if has_tgt:
                    y_m += h_t * np.exp(1j * 2 * np.pi * nu_t_slow * m / M) * (H_t0 @ s_tx)

                # Subtract known pilot clutter
                x_p_vec = np.zeros(N, dtype=np.complex128)
                x_p_vec[pilot_bin] = np.sqrt(E_pilot)
                s_p = AH @ x_p_vec
                y_nop = y_m - H_cm @ s_p

                # Effective data matrix B = H_cm @ AH[:, data_bins] * sqrt(E_data_per_sym)
                B = H_cm @ AH[:, data_bins] * np.sqrt(E_data_per_sym)
                # Linear MMSE for unit-power syms: W_mmse = (B^H B + I)^{-1} B^H
                G_mat = B.conj().T @ B + np.eye(len(data_bins))
                # Solve G_mat @ W_H = B^H
                W_H = np.linalg.solve(G_mat, B.conj().T)
                d_est = W_H @ y_nop
                g_diag = np.real(np.sum(W_H * B.T, axis=1))
                g_diag = np.clip(g_diag, 1e-4, 1.0 - 1e-6)
                z_eq = d_est / g_diag
                var_eq = (1.0 - g_diag) / g_diag  # Exact Sol-verified unbiased variance!

                x_hat, v_post = bayes_mmse_64qam(z_eq, var_eq)
                # 1 pass of soft-IC (R3)
                s_d_hat = AH[:, data_bins] @ (np.sqrt(E_data_per_sym) * x_hat)
                s_hat = s_p + s_d_hat
                r_raw = y_m - H_cm @ s_hat

                # Exact instantaneous residual covariance Omega_m = B diag(v_post) B^H + I
                Omega_m = (B * v_post[None, :]) @ B.conj().T + np.eye(N)
                r_whitened = np.linalg.solve(Omega_m, r_raw)

                # Keskin DPU-MMSE homoscedastic covariance: B * mean(v_post) * B^H + I
                v_mean = float(np.mean(v_post))
                Omega_homo = v_mean * (B @ B.conj().T) + np.eye(N)
                r_homo = np.linalg.solve(Omega_homo, r_raw)

                S_pilot_list.append((s_p, r_raw))
                R_homo_list.append((s_hat, r_raw, r_homo, Omega_homo))
                R_whiten_list.append((s_hat, r_whitened, Omega_m))
                S_true_list.append((s_tx, y_m - H_cm @ s_tx))

            # Evaluate 2D Range-Doppler GLRT over tau in [0.5, 9.0] step 0.5, Doppler bins |d| in [2..M-2]
            tau_grid = np.arange(0.5, 9.5, 0.5)
            d_grid = [d for d in range(M) if 2 <= d <= M - 2]
            k_f = np.fft.fftfreq(N) * N

            def eval_det(mode):
                best = -1.0
                best_td = (0.0, 0.0)
                for tg in tau_grid:
                    shift_f = np.exp(-1j * 2 * np.pi * k_f * tg / N)
                    num_m = np.zeros(M, dtype=np.complex128)
                    den_acc = 0.0
                    for m in range(M):
                        if mode == "raw_mf":
                            sh, rr, _, _ = R_homo_list[m]
                            at = np.fft.ifft(np.fft.fft(sh) * shift_f)
                            num_m[m] = np.vdot(at, rr)
                            den_acc += np.real(np.vdot(at, at))
                        elif mode == "keskin_homo":
                            sh, rr, rh, Om_h = R_homo_list[m]
                            at = np.fft.ifft(np.fft.fft(sh) * shift_f)
                            num_m[m] = np.vdot(at, rh)
                            den_acc += np.real(np.vdot(at, np.linalg.solve(Om_h, at)))
                        elif mode == "hetero_whiten":
                            sh, rw, Om = R_whiten_list[m]
                            at = np.fft.ifft(np.fft.fft(sh) * shift_f)
                            num_m[m] = np.vdot(at, rw)
                            den_acc += np.real(np.vdot(at, np.linalg.solve(Om, at)))
                        elif mode == "genie":
                            st, rg = S_true_list[m]
                            at = np.fft.ifft(np.fft.fft(st) * shift_f)
                            num_m[m] = np.vdot(at, rg)
                            den_acc += np.real(np.vdot(at, at))
                    spec = np.fft.ifft(num_m) * M  # sum_m num_m * exp(-j 2pi d m / M) -> wait: target has +nu_t_slow -> use fft of conj or conj phase!
                    # num_m[m] = <at, r_m> ~ h_t * exp(+j 2pi nu_t m / M), so sum_m num_m * exp(-j 2pi d m / M) = np.fft.fft(num_m)!
                    spec = np.fft.fft(num_m)
                    for d in d_grid:
                        val = float(np.abs(spec[d]) ** 2 / max(den_acc, 1e-9))
                        if val > best:
                            best = val
                            nu_signed = d if d <= M // 2 else d - M
                            best_td = (tg, float(nu_signed))
                hit = has_tgt and (abs(best_td[0] - tau_t) <= 0.75) and (abs(best_td[1] - nu_t_slow) <= 1.0)
                return best, hit

            return [eval_det(md) for md in ["raw_mf", "keskin_homo", "hetero_whiten", "genie"]]

        h0 = [sim_one(10000 + int(100 * cnr_db) + i, False) for i in range(n_h0)]
        h1 = [sim_one(20000 + int(100 * cnr_db) + i, True) for i in range(n_h1)]
        print(f"=== CNR = {cnr_db:.1f} dB (64-QAM zero-fronthaul bistatic) ===")
        for j, nm in enumerate(["RawRes_MF", "Keskin_HomoGLRT", "Hetero_WhitenGLRT", "Genie_KnownX"]):
            th = np.sort([x[j][0] for x in h0])[pfa_idx]
            pd = np.mean([(x[j][0] > th) and x[j][1] for x in h1])
            print(f"  {nm:20s}: thr={th:7.2f} | Hit-Pd@5% = {100*pd:5.1f}%")
    print(f"Elapsed: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    run_test()
