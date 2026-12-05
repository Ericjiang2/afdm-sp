import time
import numpy as np

def steering_vec(n_ant, sin_theta):
    idx = np.arange(n_ant, dtype=np.float64)
    return np.exp(-1j * np.pi * idx * sin_theta)  # norm = sqrt(n_ant), standard physical array factor!

def run_trial(rng, h1=True, n_tx=8, m_rx=8, k_ue=3, n_sub=128, m_sym=12,
              l_max=16, p_clut=6, rho_p=0.15, cnr_db=30.0, snr_t_db=-16.0):
    ue_sins = np.array([-0.55, 0.05, 0.50])
    tgt_sin_tx = 0.07  # near UE 1 -> strong data illumination!
    tgt_sin_rx = rng.uniform(-0.7, 0.7)
    tgt_delay = rng.uniform(2.0, l_max - 2.0)
    tgt_dop = rng.uniform(2.0, m_sym - 2.0)

    # Unit-power transmit precoders: ||f_p||^2 + ||F_d||_F^2 = 1.0 per subcarrier-symbol
    H_ue = np.column_stack([steering_vec(n_tx, s) / np.sqrt(n_tx) for s in ue_sins])
    F_d = H_ue @ np.linalg.inv(H_ue.conj().T @ H_ue + 0.05 * np.eye(k_ue))
    F_d = F_d / np.linalg.norm(F_d, 'fro') * np.sqrt(1.0 - rho_p)
    f_p = (steering_vec(n_tx, tgt_sin_tx) / np.sqrt(n_tx)) * np.sqrt(rho_p)

    qpsk = np.array([1+1j, 1-1j, -1+1j, -1-1j]) / np.sqrt(2.0)
    s_p = rng.choice(qpsk, size=(n_sub, m_sym))
    qam16_1d = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    qam16 = (qam16_1d[:, None] + 1j * qam16_1d[None, :]).ravel()
    S_d = rng.choice(qam16, size=(k_ue, n_sub, m_sym))

    clut_delays = rng.uniform(0.0, l_max - 1.0, size=p_clut)
    clut_sin_tx = rng.uniform(-0.8, 0.8, size=p_clut)
    clut_sin_rx = rng.uniform(-0.8, 0.8, size=p_clut)
    raw_gains = (rng.standard_normal(p_clut) + 1j * rng.standard_normal(p_clut)) / np.sqrt(2.0)
    raw_gains = raw_gains / np.linalg.norm(raw_gains) * (10.0 ** (cnr_db / 20.0))

    Y = (rng.standard_normal((m_rx, n_sub, m_sym)) + 1j * rng.standard_normal((m_rx, n_sub, m_sym))) / np.sqrt(2.0)
    k_freq = np.arange(n_sub, dtype=np.float64)
    m_time = np.arange(m_sym, dtype=np.float64)

    G_c = np.zeros((n_sub, m_rx, k_ue), dtype=np.complex128)
    for c in range(p_clut):
        a_r = steering_vec(m_rx, clut_sin_rx[c]) / np.sqrt(m_rx)
        a_t = steering_vec(n_tx, clut_sin_tx[c])
        f_phase = np.exp(-1j * 2.0 * np.pi * k_freq * clut_delays[c] / n_sub)
        tx_p = np.vdot(a_t, f_p)
        tx_d = (a_t.conj()[None, :] @ F_d).ravel()
        sig_nm = (tx_p * s_p + np.tensordot(tx_d, S_d, axes=(0, 0))) * f_phase[:, None]
        Y += raw_gains[c] * np.sqrt(m_rx) * a_r[:, None, None] * sig_nm[None, :, :]
        G_c += raw_gains[c] * np.sqrt(m_rx) * f_phase[:, None, None] * (a_r[:, None] @ tx_d[None, :])

    if h1:
        a_rt = steering_vec(m_rx, tgt_sin_rx) / np.sqrt(m_rx)
        a_tt = steering_vec(n_tx, tgt_sin_tx)
        alpha_t = (10.0 ** (snr_t_db / 20.0)) * np.exp(1j * rng.uniform(0, 2*np.pi))
        f_pt = np.exp(-1j * 2.0 * np.pi * k_freq * tgt_delay / n_sub)
        t_pt = np.exp(1j * 2.0 * np.pi * m_time * tgt_dop / m_sym)
        tx_pt = np.vdot(a_tt, f_p)
        tx_dt = (a_tt.conj()[None, :] @ F_d).ravel()
        sig_t = (tx_pt * s_p + np.tensordot(tx_dt, S_d, axes=(0, 0))) * f_pt[:, None] * t_pt[None, :]
        Y += alpha_t * np.sqrt(m_rx) * a_rt[:, None, None] * sig_t[None, :, :]

    Z = Y * s_p.conj()[None, :, :]
    Z_mti = Z - np.mean(Z, axis=2, keepdims=True)  # exact null on static pilot clutter; (m_sym-1)/m_sym scaling on noise

    sin_grid = np.linspace(-0.75, 0.75, 16)
    A_rx_grid = np.column_stack([steering_vec(m_rx, s) / np.sqrt(m_rx) for s in sin_grid])  # unit-norm columns
    dop_valid = np.arange(1, m_sym - 1)

    def eval_whitened_pilot_glrt(W_z, norm_gn):
        # Unitary FFT along m_sym (/sqrt(m_sym)) and unitary IFFT along n_sub (*sqrt(n_sub))
        rd = (np.fft.ifft(W_z, axis=1) * np.sqrt(n_sub))
        rd = (np.fft.fft(rd, axis=2) / np.sqrt(m_sym))
        rd_v = rd[:, :l_max+2, :][:, :, dop_valid]
        beams = np.einsum('rg,rld->gld', A_rx_grid.conj(), rd_v)
        denom = np.mean(norm_gn, axis=1)[:, None, None] * ((m_sym - 1.0) / m_sym)
        return (np.abs(beams) ** 2) / (denom + 1e-12)

    # 1) Pilot_MF (Xie-FanLiu Remark 1 Pilot-Only)
    pwr_b1 = np.mean(np.abs(Z_mti) ** 2) / ((m_sym - 1.0) / m_sym)
    stat_b1 = float(np.max(eval_whitened_pilot_glrt(Z_mti, np.ones((16, n_sub)) * pwr_b1)))

    # 2) Subband_SMI (window +/- 3 subcarriers -> 7 * 12 = 84 snapshots)
    b_win = 3
    W_smi = np.zeros_like(Z_mti)
    norm_smi = np.zeros((16, n_sub))
    for n in range(n_sub):
        lo, hi = max(0, n - b_win), min(n_sub, n + b_win + 1)
        snaps = Z_mti[:, lo:hi, :].reshape(m_rx, -1)
        R_hat = (snaps @ snaps.conj().T) / (snaps.shape[1] * (m_sym - 1.0) / m_sym)
        dl = 0.02 * np.trace(R_hat).real / m_rx
        R_inv = np.linalg.inv(R_hat + dl * np.eye(m_rx))
        W_smi[:, n, :] = R_inv @ Z_mti[:, n, :]
        norm_smi[:, n] = np.real(np.sum(A_rx_grid.conj() * (R_inv @ A_rx_grid), axis=0))
    stat_smi = float(np.max(eval_whitened_pilot_glrt(W_smi, norm_smi)))

    # 3) Steelman_Subband_PCI (Kirsteins-Tufts Rank-K Woodbury on Subband)
    W_pci = np.zeros_like(Z_mti)
    norm_pci = np.zeros((16, n_sub))
    for n in range(n_sub):
        lo, hi = max(0, n - b_win), min(n_sub, n + b_win + 1)
        snaps = Z_mti[:, lo:hi, :].reshape(m_rx, -1)
        R_hat = (snaps @ snaps.conj().T) / (snaps.shape[1] * (m_sym - 1.0) / m_sym)
        evals, evecs = np.linalg.eigh(R_hat)
        sig2_hat = max(np.mean(evals[:m_rx - k_ue]), 0.1)
        U_k = evecs[:, m_rx - k_ue:]
        lam_k = np.maximum(evals[m_rx - k_ue:], sig2_hat)
        R_inv_k = (np.eye(m_rx) - U_k @ np.diag(1.0 - sig2_hat / lam_k) @ U_k.conj().T) / sig2_hat
        W_pci[:, n, :] = R_inv_k @ Z_mti[:, n, :]
        norm_pci[:, n] = np.real(np.sum(A_rx_grid.conj() * (R_inv_k @ A_rx_grid), axis=0))
    stat_pci = float(np.max(eval_whitened_pilot_glrt(W_pci, norm_pci)))

    # 4) Oracle_TrueSigma_Pilot (Xie & Fan Liu Oct 2026 Known-Sigma GLRT: Pilot + Covariance Energy Jump!)
    W_os = np.zeros_like(Z_mti)
    norm_os = np.zeros((16, n_sub))
    cov_jump_os = np.zeros(16)
    for n in range(n_sub):
        Sig_t = G_c[n] @ G_c[n].conj().T + np.eye(m_rx)
        Sig_inv = np.linalg.inv(Sig_t)
        W_os[:, n, :] = Sig_inv @ Z_mti[:, n, :]
        norm_os[:, n] = np.real(np.sum(A_rx_grid.conj() * (Sig_inv @ A_rx_grid), axis=0))
        proj_g = A_rx_grid.conj().T @ W_os[:, n, :]
        e_g = np.sum(np.abs(proj_g) ** 2, axis=1) / (norm_os[:, n] * (m_sym - 1.0) + 1e-12)
        cov_jump_os += (e_g - 1.0)
    glrt_os_pilot = eval_whitened_pilot_glrt(W_os, norm_os)
    stat_ora_pilot = float(np.max(glrt_os_pilot))
    stat_ora_hybrid = float(np.max(glrt_os_pilot + 0.5 * np.maximum(cov_jump_os, 0.0)[:, None, None]))

    return {
        "Pilot_MF": stat_b1,
        "Subband_SMI": stat_smi,
        "Steelman_Subband_PCI": stat_pci,
        "Oracle_TrueSigma_Pilot": stat_ora_pilot,
        "Oracle_TrueSigma_Hybrid": stat_ora_hybrid,
    }

if __name__ == "__main__":
    t0 = time.time()
    n_cal, n_h1, pfa = 100, 100, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    keys = ["Pilot_MF", "Subband_SMI", "Steelman_Subband_PCI", "Oracle_TrueSigma_Pilot", "Oracle_TrueSigma_Hybrid"]
    for snr_t in [-20.0, -17.0]:
        rng0 = np.random.default_rng(2026120511)
        rng1 = np.random.default_rng(2026120522 + int(abs(snr_t)))
        h0 = {k: [] for k in keys}
        h1 = {k: [] for k in keys}
        for _ in range(n_cal):
            r = run_trial(rng0, h1=False, snr_t_db=snr_t)
            for k in keys: h0[k].append(r[k])
        for _ in range(n_h1):
            r = run_trial(rng1, h1=True, snr_t_db=snr_t)
            for k in keys: h1[k].append(r[k])
        print(f"\n=== SNR_target = {snr_t:.1f} dB (Pfa={pfa}, n={n_h1}) ===")
        for k in keys:
            thr = np.sort(h0[k])[b_idx - 1]
            pd = np.mean(np.array(h1[k]) > thr) * 100.0
            print(f"  {k:24s}: Pd = {pd:5.1f}%  (thr={thr:.2f})")
    print(f"\nElapsed: {time.time() - t0:.2f}s")
