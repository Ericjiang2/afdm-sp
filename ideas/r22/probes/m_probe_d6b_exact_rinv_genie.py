import time
import numpy as np

def steering_vec(n_ant, sin_theta):
    idx = np.arange(n_ant, dtype=np.float64)
    return np.exp(-1j * np.pi * idx * sin_theta)

def sim_and_eval(rng, h1=True, n_tx=8, m_rx=6, k_ue=3, n_sub=128, m_sym=14,
                 l_max=14, n_cp=16, p_clut=6, rho_p=0.15, cnr_db=32.0,
                 snr_t_db=-12.0, eps_clut_max=0.10):
    ue_sins = np.array([-0.55, 0.05, 0.50])
    tgt_sin_tx = rng.uniform(-0.65, 0.65)
    tgt_sin_rx = rng.uniform(-0.70, 0.70)
    tgt_delay = int(rng.integers(2, l_max - 1))
    tgt_eps = rng.choice([-1.0, 1.0]) * rng.uniform(0.13, 0.24)

    H_ue = np.column_stack([steering_vec(n_tx, s) / np.sqrt(n_tx) for s in ue_sins])
    F_d = H_ue @ np.linalg.inv(H_ue.conj().T @ H_ue + 0.05 * np.eye(k_ue))
    F_d = F_d / np.linalg.norm(F_d, 'fro') * np.sqrt(1.0 - rho_p)

    qpsk = np.array([1+1j, 1-1j, -1+1j, -1-1j]) / np.sqrt(2.0)
    X_p_freq = rng.choice(qpsk, size=(n_tx, n_sub, m_sym)) * np.sqrt(rho_p / n_tx)
    qam16_1d = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    qam16 = (qam16_1d[:, None] + 1j * qam16_1d[None, :]).ravel()
    S_d = rng.choice(qam16, size=(k_ue, n_sub, m_sym))

    X_d_freq = np.einsum('tk,knm->tnm', F_d, S_d)
    X_tot_freq = X_p_freq + X_d_freq

    def to_stream(Xf):
        xb = np.fft.ifft(Xf, axis=1) * np.sqrt(n_sub)
        xcp = np.concatenate([xb[:, -n_cp:, :], xb], axis=1)
        return xcp.transpose(0, 2, 1).reshape(n_tx, (n_sub + n_cp) * m_sym)

    xp_stream = to_stream(X_p_freq)
    xd_stream = to_stream(X_d_freq)
    x_stream = xp_stream + xd_stream
    n_tot = x_stream.shape[1]
    t_idx = np.arange(n_tot, dtype=np.float64)

    clut_delays = rng.integers(0, l_max, size=p_clut)
    clut_sin_tx = rng.uniform(-0.8, 0.8, size=p_clut)
    clut_sin_rx = rng.uniform(-0.8, 0.8, size=p_clut)
    clut_eps = rng.uniform(-eps_clut_max, eps_clut_max, size=p_clut)
    raw_gains = (rng.standard_normal(p_clut) + 1j * rng.standard_normal(p_clut)) / np.sqrt(2.0)
    raw_gains = raw_gains / np.linalg.norm(raw_gains) * (10.0 ** (cnr_db / 20.0))

    noise = (rng.standard_normal((m_rx, n_tot)) + 1j * rng.standard_normal((m_rx, n_tot))) / np.sqrt(2.0)
    y_clut_p = np.zeros_like(noise)
    y_clut_d = np.zeros_like(noise)
    for c in range(p_clut):
        a_r = steering_vec(m_rx, clut_sin_rx[c]) / np.sqrt(m_rx)
        a_t = steering_vec(n_tx, clut_sin_tx[c])
        d = int(clut_delays[c])
        dop_v = np.exp(1j * 2.0 * np.pi * clut_eps[c] * t_idx / n_sub)
        sp_p = (a_t.conj()[None, :] @ xp_stream).ravel()
        sd_p = (a_t.conj()[None, :] @ xd_stream).ravel()
        sp_del = np.zeros(n_tot, dtype=complex); sd_del = np.zeros(n_tot, dtype=complex)
        sp_del[d:] = sp_p[:n_tot - d] if d > 0 else sp_p
        sd_del[d:] = sd_p[:n_tot - d] if d > 0 else sd_p
        y_clut_p += raw_gains[c] * a_r[:, None] * (sp_del * dop_v)[None, :]
        y_clut_d += raw_gains[c] * a_r[:, None] * (sd_del * dop_v)[None, :]

    y_tgt = np.zeros_like(noise)
    if h1:
        a_rt = steering_vec(m_rx, tgt_sin_rx) / np.sqrt(m_rx)
        a_tt = steering_vec(n_tx, tgt_sin_tx)
        alpha_t = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2*np.pi))
        sp_t = (a_tt.conj()[None, :] @ x_stream).ravel()
        sp_td = np.zeros(n_tot, dtype=complex)
        sp_td[tgt_delay:] = sp_t[:n_tot - tgt_delay]
        dop_t = np.exp(1j * 2.0 * np.pi * tgt_eps * t_idx / n_sub)
        y_tgt = alpha_t * a_rt[:, None] * (sp_td * dop_t)[None, :]

    y_tot = noise + y_clut_p + y_clut_d + y_tgt

    # Search grid for moving target
    eps_grid = np.concatenate([np.linspace(-0.25, -0.12, 7), np.linspace(0.12, 0.25, 7)])
    sin_rx_grid = np.linspace(-0.75, 0.75, 10)
    sin_tx_grid = np.linspace(-0.75, 0.75, 10)
    A_rx = np.column_stack([steering_vec(m_rx, s) / np.sqrt(m_rx) for s in sin_rx_grid])
    A_tx = np.column_stack([steering_vec(n_tx, s) for s in sin_tx_grid])  # norm sqrt(n_tx)
    Ed_tgt = np.exp(-1j * 2.0 * np.pi * (eps_grid * (n_tot / n_sub))[:, None] * t_idx[None, :] / n_tot)
    B_tx = A_tx.conj().T @ xp_stream  # 10 x n_tot

    def glrt_on_whitened_stream(w_stream, denom_per_rx_beam):
        B_rx = A_rx.conj().T @ w_stream  # 10 x n_tot
        best = 0.0
        for d in range(l_max):
            Br_d = B_rx[:, d:]
            Bt_d = B_tx[:, :n_tot - d].conj()
            for ei in range(len(eps_grid)):
                M_rt = (Br_d * Ed_tgt[ei, d:][None, :]) @ Bt_d.T
                val = float(np.max((np.abs(M_rt) ** 2) / (denom_per_rx_beam[:, None] + 1e-12)))
                if val > best: best = val
        return best

    e_pilot = float(np.mean(np.sum(np.abs(B_tx) ** 2, axis=1)))

    # Genie 1: Zero Clutter at all (noise + y_tgt, matched with pilot xp_stream)
    y_clean = noise + y_tgt
    stat_genie_noclut = glrt_on_whitened_stream(y_clean, np.ones(10) * e_pilot)

    # Genie 2: Pilot Clutter Perfectly Subtracted (noise + y_clut_d + y_tgt), THEN Per-Subcarrier Exact R^{-1} SMI/PCI!
    y_nopilclut = noise + y_clut_d + y_tgt
    n_sym_len = n_sub + n_cp
    Y_np_f = np.fft.fft(y_nopilclut.reshape(m_rx, m_sym, n_sym_len)[:, :, n_cp:].transpose(0, 2, 1), axis=1) / np.sqrt(n_sub)

    out = {"Genie_ZeroClutter_Pilot": stat_genie_noclut}
    for r_rank in [3, 4, 5]:
        W_f = np.zeros_like(Y_np_f)
        nrm_g = np.zeros((10, n_sub))
        for n in range(n_sub):
            Rn = (Y_np_f[:, n, :] @ Y_np_f[:, n, :].conj().T) / m_sym
            evals, evecs = np.linalg.eigh(Rn)
            sig2 = max(np.mean(evals[:max(1, m_rx - r_rank)]), 0.05)
            Uk = evecs[:, m_rx - r_rank:]
            lk = np.maximum(evals[m_rx - r_rank:], sig2)
            R_inv = (np.eye(m_rx) - Uk @ np.diag(1.0 - sig2 / lk) @ Uk.conj().T) / sig2
            W_f[:, n, :] = R_inv @ Y_np_f[:, n, :]
            nrm_g[:, n] = np.real(np.sum(A_rx.conj() * (R_inv @ A_rx), axis=0))
        wb = np.fft.ifft(W_f, axis=1) * np.sqrt(n_sub)
        wcp = np.concatenate([np.zeros((m_rx, n_cp, m_sym), dtype=complex), wb], axis=1)
        wst = wcp.transpose(0, 2, 1).reshape(m_rx, n_tot)
        denom = np.mean(nrm_g, axis=1) * e_pilot * (n_sub / n_sym_len)
        out[f"GeniePilSub_PCI_r{r_rank}"] = glrt_on_whitened_stream(wst, denom)

    return out

if __name__ == "__main__":
    t0 = time.time()
    n_cal, n_h1, pfa = 60, 60, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(2026120581)
    rng1 = np.random.default_rng(2026120591)
    h0 = [sim_and_eval(rng0, h1=False) for _ in range(n_cal)]
    h1 = [sim_and_eval(rng1, h1=True) for _ in range(n_h1)]
    for k in h0[0].keys():
        s0 = np.array([x[k] for x in h0])
        s1 = np.array([x[k] for x in h1])
        thr = np.sort(s0)[b_idx - 1]
        pd = np.mean(s1 > thr) * 100.0
        print(f"  {k:26s}: Pd = {pd:5.1f}%  (thr={thr:.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
