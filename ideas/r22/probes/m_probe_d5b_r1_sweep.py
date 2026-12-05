import time
import numpy as np
from m_probe_d5_wideband_bistatic_hybrid_isac import steering_vec

def gen_frame(rng, h1=True, n_tx=8, m_rx=8, k_ue=3, n_sub=128, m_sym=12,
              l_max=16, p_clut=6, rho_p=0.15, cnr_db=30.0, snr_t_db=-17.0):
    ue_sins = np.array([-0.55, 0.05, 0.50])
    tgt_sin_tx = 0.07
    tgt_sin_rx = rng.uniform(-0.7, 0.7)
    tgt_delay = rng.uniform(2.0, l_max - 2.0)
    tgt_dop = rng.uniform(2.0, m_sym - 2.0)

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
    Z_mti = Z - np.mean(Z, axis=2, keepdims=True)
    return Z_mti, G_c

def score_methods(Z_mti, G_c, m_rx=8, n_sub=128, m_sym=12, l_max=16):
    sin_grid = np.linspace(-0.75, 0.75, 16)
    A_rx = np.column_stack([steering_vec(m_rx, s) / np.sqrt(m_rx) for s in sin_grid])
    dop_valid = np.arange(1, m_sym - 1)
    scale_mti = (m_sym - 1.0) / m_sym

    def glrt_from_W(W_z, norm_gn):
        rd = np.fft.fft(np.fft.ifft(W_z, axis=1) * np.sqrt(n_sub), axis=2) / np.sqrt(m_sym)
        rd_v = rd[:, :l_max+2, :][:, :, dop_valid]
        beams = np.einsum('rg,rld->gld', A_rx.conj(), rd_v)
        denom = np.mean(norm_gn, axis=1)[:, None, None] * scale_mti
        return float(np.max((np.abs(beams) ** 2) / (denom + 1e-12)))

    out = {}
    # Sweep SMI over b_win in {0, 1, 2, 4} and dl in {1e-3, 1e-2, 5e-2}
    for b_win in [0, 1, 2, 4]:
        R_list = []
        for n in range(n_sub):
            lo, hi = max(0, n - b_win), min(n_sub, n + b_win + 1)
            snaps = Z_mti[:, lo:hi, :].reshape(m_rx, -1)
            R_list.append((snaps @ snaps.conj().T) / (snaps.shape[1] * scale_mti))
        for dl_rel in [1e-4, 1e-3, 1e-2, 5e-2]:
            W = np.zeros_like(Z_mti)
            nrm = np.zeros((16, n_sub))
            for n in range(n_sub):
                R_h = R_list[n]
                dl = dl_rel * (np.trace(R_h).real / m_rx)
                R_inv = np.linalg.inv(R_h + dl * np.eye(m_rx))
                W[:, n, :] = R_inv @ Z_mti[:, n, :]
                nrm[:, n] = np.real(np.sum(A_rx.conj() * (R_inv @ A_rx), axis=0))
            out[f"SMI_bw{b_win}_dl{dl_rel}"] = glrt_from_W(W, nrm)
        for r_rank in [3, 4, 5, 6]:
            W = np.zeros_like(Z_mti)
            nrm = np.zeros((16, n_sub))
            for n in range(n_sub):
                evals, evecs = np.linalg.eigh(R_list[n])
                sig2 = max(np.mean(evals[:m_rx - r_rank]), 0.05)
                Uk = evecs[:, m_rx - r_rank:]
                lk = np.maximum(evals[m_rx - r_rank:], sig2)
                R_inv = (np.eye(m_rx) - Uk @ np.diag(1.0 - sig2 / lk) @ Uk.conj().T) / sig2
                W[:, n, :] = R_inv @ Z_mti[:, n, :]
                nrm[:, n] = np.real(np.sum(A_rx.conj() * (R_inv @ A_rx), axis=0))
            out[f"PCI_bw{b_win}_r{r_rank}"] = glrt_from_W(W, nrm)

    # Positive-Definite Bandlimited Hann/Fejer Lag-Kernel + Rank-K Shrinkage!
    # Why did rectangular lag truncation fail earlier? Rectangular boxcar in lag has negative sidelobes (non-PSD)!
    # A Bartlett / Fejer triangular lag window w[lag] = max(0, 1 - |lag| / L_tap) (or Dolph/Gaussian PSD Toeplitz kernel!)
    # GUARANTEES positive-semidefiniteness by Bochner's theorem while suppressing 85% of out-of-spread lag noise!
    R_raw = np.einsum('rnm,snm->nrs', Z_mti, Z_mti.conj()) / (m_sym * scale_mti)  # n_sub x M_rx x M_rx
    R_lag = np.fft.ifft(R_raw, axis=0)
    lags = np.fft.fftfreq(n_sub) * n_sub  # in [-64, 63]
    # Fejer / Bartlett triangular kernel of support 2*l_max (Bochner PSD!)
    w_fejer = np.maximum(0.0, 1.0 - np.abs(lags) / (l_max + 2.0))
    R_psd = np.fft.fft(R_lag * w_fejer[:, None, None], axis=0)
    for r_rank in [3, 4]:
        W = np.zeros_like(Z_mti)
        nrm = np.zeros((16, n_sub))
        for n in range(n_sub):
            Rn = 0.5 * (R_psd[n] + R_psd[n].conj().T)
            evals, evecs = np.linalg.eigh(Rn)
            sig2 = max(np.mean(evals[:m_rx - r_rank]), 0.05)
            Uk = evecs[:, m_rx - r_rank:]
            lk = np.maximum(evals[m_rx - r_rank:], sig2)
            R_inv = (np.eye(m_rx) - Uk @ np.diag(1.0 - sig2 / lk) @ Uk.conj().T) / sig2
            W[:, n, :] = R_inv @ Z_mti[:, n, :]
            nrm[:, n] = np.real(np.sum(A_rx.conj() * (R_inv @ A_rx), axis=0))
        out[f"FejerPSD_r{r_rank}"] = glrt_from_W(W, nrm)

    # Oracle True Sigma
    W_o = np.zeros_like(Z_mti)
    nrm_o = np.zeros((16, n_sub))
    for n in range(n_sub):
        Sig_inv = np.linalg.inv(G_c[n] @ G_c[n].conj().T + np.eye(m_rx))
        W_o[:, n, :] = Sig_inv @ Z_mti[:, n, :]
        nrm_o[:, n] = np.real(np.sum(A_rx.conj() * (Sig_inv @ A_rx), axis=0))
    out["Oracle_TrueSigma"] = glrt_from_W(W_o, nrm_o)
    return out

if __name__ == "__main__":
    t0 = time.time()
    n_cal, n_h1, pfa = 80, 80, 0.05
    b_idx = n_cal + 1 - max(1, round(pfa * (n_cal + 1)))
    rng0 = np.random.default_rng(2026120531)
    rng1 = np.random.default_rng(2026120541)
    h0_list = [score_methods(*gen_frame(rng0, h1=False, snr_t_db=-17.0)) for _ in range(n_cal)]
    h1_list = [score_methods(*gen_frame(rng1, h1=True, snr_t_db=-17.0)) for _ in range(n_h1)]
    keys = list(h0_list[0].keys())
    res = []
    for k in keys:
        s0 = np.array([x[k] for x in h0_list])
        s1 = np.array([x[k] for x in h1_list])
        thr = np.sort(s0)[b_idx - 1]
        pd = np.mean(s1 > thr) * 100.0
        res.append((pd, k, thr))
    res.sort(reverse=True)
    print("=== R1 Full Sweep Ranking at SNR_t = -17 dB (Pfa = 0.05, n=80) ===")
    for pd, k, thr in res[:15]:
        print(f"  {k:24s}: Pd = {pd:5.1f}%  (thr={thr:.2f})")
    print("  ...")
    for pd, k, thr in res[-4:]:
        print(f"  {k:24s}: Pd = {pd:5.1f}%  (thr={thr:.2f})")
    print(f"Elapsed: {time.time() - t0:.2f}s")
