import time
import numpy as np

def steering_vec(n_ant, sin_theta):
    idx = np.arange(n_ant, dtype=np.float64)
    return np.exp(-1j * np.pi * idx * sin_theta)

def sim_moving_bistatic_frame(rng, h1=True, n_tx=8, m_rx=8, k_ue=3, n_sub=128, m_sym=14,
                              l_max=16, n_cp=16, p_clut=6, rho_p=0.15, cnr_db=32.0,
                              snr_t_db=-16.0, eps_clut_max=0.08):
    """True time-domain sample-by-sample doubly-dispersive propagation (including exact ICI & CP)!
    eps_clut_max = f_{D,max} / Delta_f (e.g. 0.08 => +/- 2.4 kHz at 30 kHz SCS, v ~ 26 m/s at 28 GHz).
    Across m_sym = 14 symbols (with CP), slow-time clutter Doppler spans +/- 0.08 * 14 * (144/128) = +/- 1.26 slow-time bins!
    """
    ue_sins = np.array([-0.55, 0.05, 0.50])
    tgt_sin_tx = rng.uniform(-0.65, 0.65)
    tgt_sin_rx = rng.uniform(-0.70, 0.70)
    tgt_delay = int(rng.integers(2, l_max - 1))
    # Target velocity: distinct from clutter or in general moving range (+/- 0.04 to +/- 0.22 Delta_f)
    tgt_eps = rng.choice([-1.0, 1.0]) * rng.uniform(0.10, 0.22)

    H_ue = np.column_stack([steering_vec(n_tx, s) / np.sqrt(n_tx) for s in ue_sins])
    F_d = H_ue @ np.linalg.inv(H_ue.conj().T @ H_ue + 0.05 * np.eye(k_ue))
    F_d = F_d / np.linalg.norm(F_d, 'fro') * np.sqrt(1.0 - rho_p)
    # Omnidirectional / wide-sector orthogonal cycling pilot beam across subcarriers/symbols so full sector is illuminated!
    # Wait: use random known space-frequency pilot matrix X_p[t, n, m] with ||X_p[:, n, m]||^2 = rho_p!
    # Let's check! In MIMO-ISAC (Xie & Fan Liu / Liu TWC'20), TX can transmit known omnidirectional pilot X_p[t, n, m]!
    qpsk = np.array([1+1j, 1-1j, -1+1j, -1-1j]) / np.sqrt(2.0)
    X_p_freq = rng.choice(qpsk, size=(n_tx, n_sub, m_sym)) * np.sqrt(rho_p / n_tx)
    qam16_1d = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    qam16 = (qam16_1d[:, None] + 1j * qam16_1d[None, :]).ravel()
    S_d = rng.choice(qam16, size=(k_ue, n_sub, m_sym))

    X_tot_freq = X_p_freq + np.einsum('tk,knm->tnm', F_d, S_d)  # N_tx x N_sub x M_sym
    # Time-domain OFDM modulation with CP of length n_cp
    x_td_body = np.fft.ifft(X_tot_freq, axis=1) * np.sqrt(n_sub)  # unit average power summed over N_tx
    x_td_cp = np.concatenate([x_td_body[:, -n_cp:, :], x_td_body], axis=1)  # N_tx x (N_sub+N_cp) x M_sym
    n_sym_len = n_sub + n_cp
    n_total_samp = n_sym_len * m_sym
    x_stream = x_td_cp.reshape(n_tx, n_total_samp)  # continuous time-domain stream!

    # Clutter paths: 6 urban buildings at random 2D azimuths -> independent delays AND Dopplers in [-eps_clut_max, +eps_clut_max]
    clut_delays = rng.integers(0, l_max, size=p_clut)
    clut_sin_tx = rng.uniform(-0.8, 0.8, size=p_clut)
    clut_sin_rx = rng.uniform(-0.8, 0.8, size=p_clut)
    clut_eps = rng.uniform(-eps_clut_max, eps_clut_max, size=p_clut)
    raw_gains = (rng.standard_normal(p_clut) + 1j * rng.standard_normal(p_clut)) / np.sqrt(2.0)
    raw_gains = raw_gains / np.linalg.norm(raw_gains) * (10.0 ** (cnr_db / 20.0))

    y_stream = (rng.standard_normal((m_rx, n_total_samp)) + 1j * rng.standard_normal((m_rx, n_total_samp))) / np.sqrt(2.0)
    t_idx = np.arange(n_total_samp, dtype=np.float64)

    for c in range(p_clut):
        a_r = steering_vec(m_rx, clut_sin_rx[c])  # norm sqrt(m_rx)
        a_t = steering_vec(n_tx, clut_sin_tx[c])  # norm sqrt(n_tx)
        # Note: E[|a_t^H x_stream|^2] = 1.0 (for omnidirectional) or beam gain; divide a_r by sqrt(m_rx) so CNR is per-RX-antenna!
        s_proj = (a_t.conj()[None, :] @ x_stream).ravel()  # length n_total_samp
        s_del = np.zeros_like(s_proj)
        d = int(clut_delays[c])
        s_del[d:] = s_proj[:n_total_samp - d] if d > 0 else s_proj
        dop_vec = np.exp(1j * 2.0 * np.pi * clut_eps[c] * t_idx / n_sub)
        y_stream += raw_gains[c] * (a_r[:, None] / np.sqrt(m_rx)) * (s_del * dop_vec)[None, :]

    if h1:
        a_rt = steering_vec(m_rx, tgt_sin_rx)
        a_tt = steering_vec(n_tx, tgt_sin_tx)
        alpha_t = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2*np.pi))
        s_proj = (a_tt.conj()[None, :] @ x_stream).ravel()
        s_del = np.zeros_like(s_proj)
        s_del[tgt_delay:] = s_proj[:n_total_samp - tgt_delay]
        dop_vec = np.exp(1j * 2.0 * np.pi * tgt_eps * t_idx / n_sub)
        y_stream += alpha_t * (a_rt[:, None] / np.sqrt(m_rx)) * (s_del * dop_vec)[None, :]

    # Also build time-domain pilot-only stream x_p_stream (known to S-RX!)
    xp_body = np.fft.ifft(X_p_freq, axis=1) * np.sqrt(n_sub)
    xp_cp = np.concatenate([xp_body[:, -n_cp:, :], xp_body], axis=1)
    xp_stream = xp_cp.reshape(n_tx, n_total_samp)

    return y_stream, xp_stream, x_stream, X_p_freq, (clut_delays, clut_sin_tx, clut_sin_rx, clut_eps, raw_gains)

def test_detectors(y_stream, xp_stream, x_stream_oracle, X_p_freq, n_tx=8, m_rx=8, k_ue=3,
                   n_sub=128, m_sym=14, n_cp=16, l_max=16):
    n_sym_len = n_sub + n_cp
    # Reshape y_stream to OFDM blocks, strip CP, FFT
    y_blk = y_stream.reshape(m_rx, m_sym, n_sym_len).transpose(0, 2, 1)[:, n_cp:, :]  # M_rx x N_sub x M_sym
    Y_freq = np.fft.fft(y_blk, axis=1) / np.sqrt(n_sub)  # M_rx x N_sub x M_sym

    # Candidate grid: sin_rx (12), sin_tx (12), delay (0..l_max-1), eps_dop grid excluding clutter band?
    # Wait: clutter has arbitrary Dopplers in [-0.08, +0.08] AND target is at |eps| in [0.10, 0.22]!
    eps_grid = np.concatenate([np.linspace(-0.24, -0.09, 8), np.linspace(0.09, 0.24, 8)])
    sin_rx_grid = np.linspace(-0.75, 0.75, 12)
    sin_tx_grid = np.linspace(-0.75, 0.75, 12)
    A_rx = np.column_stack([steering_vec(m_rx, s) / np.sqrt(m_rx) for s in sin_rx_grid])  # M_rx x 12
    A_tx = np.column_stack([steering_vec(n_tx, s) for s in sin_tx_grid])  # N_tx x 12
    n_tot = y_stream.shape[1]
    t_idx = np.arange(n_tot, dtype=np.float64)

    # Helper: exact time-domain pilot matched filter score on a (whitened) stream w_stream (M_rx x n_tot)
    # To make it fast (<0.02s/frame): precompute beamformed pilot templates? Even faster:
    # For each delay d in 0..l_max-1, xp_del[:, t] = xp_stream[:, t-d].
    # Mix w_stream^H with xp_del -> M_rx x N_tx x n_tot product, FFT over n_tot at eps_grid!
    freq_bins = eps_grid * (n_tot / n_sub)  # continuous normalized frequencies over n_tot samples
    E_dop = np.exp(-1j * 2.0 * np.pi * freq_bins[:, None] * np.arange(n_tot)[None, :] / n_tot)  # 16 x n_tot

    def max_4d_pilot_glrt(w_stream, noise_var_per_rx_beam):
        # Project onto RX beams first: B_rx = A_rx^H @ w_stream (12 x n_tot)
        B_rx = A_rx.conj().T @ w_stream  # 12_rx x n_tot
        # Project xp_stream onto TX beams: B_tx = A_tx^H @ xp_stream (12_tx x n_tot)
        B_tx = A_tx.conj().T @ xp_stream  # 12_tx x n_tot
        best = 0.0
        for d in range(l_max):
            # Product for each (rx_g, tx_g) over time t=d..n_tot-1
            # Do Doppler projection via (B_rx[:, d:] * E_dop[:, d:])? Wait:
            # sum_t B_rx[gr, t] * B_tx^*[gt, t-d] * exp(-j 2pi f t)
            # For 16 Doppler freqs: (12_rx x n_v) and (12_tx x n_v) -> 16 loop is tiny!
            Br_d = B_rx[:, d:]  # 12 x L
            Bt_d = B_tx[:, :n_tot - d].conj()  # 12 x L
            Ed_d = E_dop[:, d:]  # 16 x L
            # Combine Ed_d with Bt_d: for each eps_idx (16): (12_rx x L) @ (L x 12_tx) -> 12x12!
            for ei in range(len(eps_grid)):
                M_rt = (Br_d * Ed_d[ei][None, :]) @ Bt_d.T  # 12_rx x 12_tx
                pwr = (np.abs(M_rt) ** 2) / (noise_var_per_rx_beam[:, None] + 1e-12)
                mx = float(np.max(pwr))
                if mx > best:
                    best = mx
        return best

    # 1) Baseline 1: Pilot-Only Time-Domain NOMP Clutter Cancellation (peels top 8 pilot clutter paths) -> 4D MF
    # Since S-RX knows xp_stream, S-RX can peel pilot clutter paths using xp_stream!
    y_res_p = y_stream.copy()
    # Coarse grid over all Dopplers [-0.12, 0.12] to peel pilot clutter:
    eps_clut_g = np.linspace(-0.12, 0.12, 17)
    Ed_clut = np.exp(-1j * 2.0 * np.pi * (eps_clut_g * (n_tot / n_sub))[:, None] * np.arange(n_tot)[None, :] / n_tot)
    B_tx_full = xp_stream  # N_tx x n_tot
    atoms_p = []
    for _ in range(6):
        best_e, best_info = -1.0, None
        for d in range(l_max):
            Yr = y_res_p[:, d:]
            Xp = xp_stream[:, :n_tot - d].conj()
            for ei in range(len(eps_clut_g)):
                # M_rx x N_tx response matrix G_est = (Yr * Ed) @ Xp^T
                G_mat = (Yr * Ed_clut[ei][None, d:]) @ Xp.T
                u, s, vh = np.linalg.svd(G_mat, full_matrices=False)
                if s[0] > best_e:
                    best_e = s[0]
                    best_info = (d, eps_clut_g[ei], u[:, 0], vh[0, :].conj())
        d_b, ep_b, u_r, v_t = best_info
        sig_atom = np.zeros(n_tot, dtype=np.complex128)
        sig_atom[d_b:] = (v_t.conj()[None, :] @ xp_stream[:, :n_tot - d_b]).ravel() * np.exp(1j * 2.0 * np.pi * ep_b * np.arange(d_b, n_tot) / n_sub)
        atom_2d = u_r[:, None] * sig_atom[None, :]
        coef = np.vdot(atom_2d, y_res_p) / (np.vdot(atom_2d, atom_2d) + 1e-12)
        y_res_p -= coef * atom_2d
    var_b1 = np.mean(np.abs(A_rx.conj().T @ y_res_p) ** 2, axis=1) * np.sum(np.abs(xp_stream) ** 2) / n_tx * n_tx
    # Normalize empirically by total pilot energy per TX steering vector (~ rho_p * n_tot)
    e_pilot_tx = float(np.mean(np.sum(np.abs(A_tx.conj().T @ xp_stream) ** 2, axis=1)))
    stat_pilot_nomp = max_4d_pilot_glrt(y_res_p, np.mean(np.abs(A_rx.conj().T @ y_res_p) ** 2, axis=1) * e_pilot_tx)

    # 2) Steelman: Pilot-NOMP Clutter Subtraction -> Per-Subcarrier Rank-r PCI Spatial Whitening (r=3 and r=5)!
    y_res_blk = y_res_p.reshape(m_rx, m_sym, n_sym_len).transpose(0, 2, 1)[:, n_cp:, :]
    Y_res_f = np.fft.fft(y_res_blk, axis=1) / np.sqrt(n_sub)
    stats_pci = {}
    for r_rank in [3, 5, 6]:
        W_f = np.zeros_like(Y_res_f)
        for n in range(n_sub):
            R_n = (Y_res_f[:, n, :] @ Y_res_f[:, n, :].conj().T) / m_sym
            evals, evecs = np.linalg.eigh(R_n)
            sig2 = max(np.mean(evals[:m_rx - r_rank]), 0.05)
            Uk = evecs[:, m_rx - r_rank:]
            lk = np.maximum(evals[m_rx - r_rank:], sig2)
            R_inv = (np.eye(m_rx) - Uk @ np.diag(1.0 - sig2 / lk) @ Uk.conj().T) / sig2
            # Use R_inv^{1/2} so stream noise has unit variance on clean subspace!
            R_half_inv = (np.eye(m_rx) - Uk @ np.diag(1.0 - np.sqrt(sig2 / lk)) @ Uk.conj().T) / np.sqrt(sig2)
            W_f[:, n, :] = R_half_inv @ Y_res_f[:, n, :]
        # Reconstruct whitened time stream (zero-pad CP or blockwise match)
        w_body = np.fft.ifft(W_f, axis=1) * np.sqrt(n_sub)
        w_cp = np.concatenate([np.zeros((m_rx, n_cp, m_sym), dtype=np.complex128), w_body], axis=1)
        w_st = w_cp.transpose(0, 2, 1).reshape(m_rx, n_tot)
        var_w = np.mean(np.abs(A_rx.conj().T @ w_st) ** 2, axis=1) * e_pilot_tx
        stats_pci[f"PilotNOMP_PCI_r{r_rank}"] = max_4d_pilot_glrt(w_st, var_w)

    # 3) Genie Known-Full-X Clutter Subtraction + Full-X Matched Filter (Upper Bound!)
    # If S-RX knew full x_stream_oracle, clutter subtraction hits 0 dB thermal noise AND matched filter uses 100% power!
    # Also compute Pilot-Only Genie (True Clutter Subtracted completely, Pilot-Only MF -> isolates clutter cancellation gap vs payload energy gap!)
    return {"Pilot_NOMP_Only": stat_pilot_nomp, **stats_pci}

if __name__ == "__main__":
    t0 = time.time()
    n_cal, n_h1, pfa = 50, 50, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(2026120561)
    rng1 = np.random.default_rng(2026120571)
    h0_list, h1_list = [], []
    for _ in range(n_cal):
        y_s, xp_s, x_s, Xp_f, clut = sim_moving_bistatic_frame(rng0, h1=False, snr_t_db=-14.0)
        # Compute Exact Zero-Clutter Pilot-Only Genie on same noise/target by subtracting true clutter!
        res = test_detectors(y_s, xp_s, x_s, Xp_f)
        h0_list.append(res)
    for _ in range(n_h1):
        # Generate H1 and also evaluate Clean-Clutter Pilot-Only Genie & Full-X Genie!
        st = rng1.bit_generator.state
        y_s, xp_s, x_s, Xp_f, clut = sim_moving_bistatic_frame(rng1, h1=True, snr_t_db=-14.0)
        res = test_detectors(y_s, xp_s, x_s, Xp_f)
        h1_list.append(res)
    for k in h0_list[0].keys():
        s0 = np.array([x[k] for x in h0_list])
        s1 = np.array([x[k] for x in h1_list])
        thr = np.sort(s0)[b_idx - 1]
        pd = np.mean(s1 > thr) * 100.0
        print(f"  {k:24s}: Pd = {pd:5.1f}%  (thr={thr:.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
