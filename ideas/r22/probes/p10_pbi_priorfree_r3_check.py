#!/usr/bin/env python3
"""Round 22 Runner-k Probe D10 (Free-Cut / 自由切口, 去先验):
Removing the Partial-Band / Subband Interference PSD Prior in Doubly-Dispersive AFDM.

Compares:
1. Homo_LMMSE: Homoscedastic LMMSE (ignores colored interference).
2. BlindPSD_LMMSE (Stage 0) & BlindPSD_LDPC_R3: Textbook RB-smoothed PSD whitening
   (subtracting known expected signal power E[|(H s)_f|^2] = ||H[f,:]||_2^2 V + R3 LDPC feedback).
3. GivenPrior_LMMSE & GivenPrior_LDPC_R3: Oracle exact subband interference PSD whitening.
"""
import time
import numpy as np


def build_qc_ldpc(rng):
    # Regular (3,6) rate-1/2 QC-LDPC of blocklength 1024 (Z=32, 16x32 protograph)
    Z = 32
    mb, nb = 16, 32
    H = np.zeros((mb * Z, nb * Z), dtype=np.uint8)
    col_wt = np.zeros(nb, dtype=int)
    for r in range(mb):
        avail = np.where(col_wt < 3)[0]
        if len(avail) >= 6:
            chosen = rng.choice(avail, 6, replace=False)
        else:
            chosen = rng.choice(nb, 6, replace=False)
        col_wt[chosen] += 1
        for c in chosen:
            sh = int(rng.integers(0, Z))
            for z in range(Z):
                H[r * Z + z, c * Z + ((z + sh) % Z)] = 1
    # Check rows/cols lists for fast min-sum BP
    chk_cols = [np.where(H[r] == 1)[0] for r in range(mb * Z)]
    var_rows = [np.where(H[:, v] == 1)[0] for v in range(nb * Z)]
    return H, chk_cols, var_rows


def bp_decode_zero_cw(llr_ch, chk_cols, var_rows, n_iter=12):
    # All-zero codeword symmetry check (linear code + symmetric QAM constellation mapping via random bit XOR scrambling!)
    m = len(chk_cols)
    n = len(var_rows)
    # Edge messages c2v stored in dict or dense matrix? Sparse matrix m x n for speed on small m=512, n=1024
    # Even faster: vectorized padded array since row degree == 6!
    deg_c = 6
    C_idx = np.array(chk_cols)  # 512 x 6
    c2v = np.zeros((m, deg_c))
    v_tot = llr_ch.copy()
    for _ in range(n_iter):
        v2c = v_tot[C_idx] - c2v  # 512 x 6
        sgn = np.sign(v2c)
        sgn[sgn == 0] = 1.0
        prod_sgn = np.prod(sgn, axis=1, keepdims=True)
        ab = np.abs(v2c)
        idx1 = np.argmin(ab, axis=1)
        min1 = ab[np.arange(m), idx1]
        ab_mod = ab.copy()
        ab_mod[np.arange(m), idx1] = 1e30
        min2 = np.min(ab_mod, axis=1)
        mag = np.broadcast_to(min1[:, None], (m, deg_c)).copy()
        mag[np.arange(m), idx1] = min2
        c2v_new = 0.75 * (prod_sgn * sgn) * mag
        # Accumulate extrinsic back to v_tot
        v_tot = llr_ch.copy()
        np.add.at(v_tot, C_idx, c2v_new)
        c2v = c2v_new
    llr_ext = v_tot - llr_ch
    hard = (v_tot < 0).astype(np.uint8)
    syn_ok = bool(np.all(np.sum(hard[C_idx], axis=1) % 2 == 0))
    return v_tot, llr_ext, hard, syn_ok


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(202612)
    N = 256  # 256 16-QAM symbols = 1024 coded bits!
    P = 4
    c1 = 5.0 / (2.0 * N)
    n = np.arange(N)
    D1 = np.diag(np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2)))
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = F @ D1
    AH = A.conj().T

    H_ldpc, chk_cols, var_rows = build_qc_ldpc(rng)

    pts = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    qam = (pts[:, None] + 1j * pts[None, :]).ravel()
    pam_bits = np.array([[0, 0], [0, 1], [1, 1], [1, 0]])
    qam_bits = np.zeros((16, 4), dtype=np.uint8)
    for i in range(4):
        for q in range(4):
            qam_bits[i * 4 + q] = [pam_bits[i, 0], pam_bits[i, 1], pam_bits[q, 0], pam_bits[q, 1]]

    # Map 4 bits -> qam index
    bits_to_idx = {}
    for idx in range(16):
        bits_to_idx[tuple(qam_bits[idx])] = idx

    def demap_llrs(z, sinr_vec, scram):
        # Returns channel LLRs for unscrambled all-zero codeword bits (positive = bit 0)
        d2 = (np.abs(z[:, None] - qam[None, :]) ** 2) * sinr_vec[:, None]
        llrs = np.empty(4 * N)
        for b in range(4):
            m0 = qam_bits[:, b] == 0
            m1 = ~m0
            a0 = -d2[:, m0]
            mx0 = np.max(a0, axis=1, keepdims=True)
            l0 = mx0[:, 0] + np.log(np.sum(np.exp(a0 - mx0), axis=1))
            a1 = -d2[:, m1]
            mx1 = np.max(a1, axis=1, keepdims=True)
            l1 = mx1[:, 0] + np.log(np.sum(np.exp(a1 - mx1), axis=1))
            raw = l0 - l1  # positive -> physical bit b == 0
            # Since physical_bit = code_bit XOR scram, if scram==1 then code_bit==0 <-> physical_bit==1!
            llrs[b::4] = np.where(scram[b::4] == 0, raw, -raw)
        return np.clip(llrs, -25.0, 25.0)

    def soft_symbols_from_llr(llr_post_code, scram):
        # Convert posterior code LLRs back to physical bit probabilities -> E[s], Var[s]
        llr_phys = np.where(scram == 0, llr_post_code, -llr_post_code)
        p0 = 1.0 / (1.0 + np.exp(-np.clip(llr_phys, -20.0, 20.0)))  # 4N
        p0_mat = p0.reshape(N, 4)
        # Compute symbol probabilities N x 16
        prob = np.ones((N, 16))
        for b in range(4):
            pb0 = p0_mat[:, b : b + 1]
            mask0 = (qam_bits[:, b] == 0)[None, :]
            prob *= np.where(mask0, pb0, 1.0 - pb0)
        s_hat = prob @ qam
        v_hat = np.maximum(np.sum(prob * (np.abs(qam[None, :] - s_hat[:, None]) ** 2), axis=1), 1e-4)
        return s_hat, v_hat

    for sir_db in [-3.0, -6.0]:
        for snr_db in [14.0, 16.0, 18.0, 20.0]:
            sig2_w = 10.0 ** (-snr_db / 10.0)
            # 12.5% subband interference (32/256 bins = 2 RBs) so Rate-1/2 16-QAM crosses waterfall cleanly!
            p_int_bin = 8.0 * (10.0 ** (-sir_db / 10.0))
            fers = {k: [] for k in ["Homo_R3", "BlindPSD_R3", "GivenPrior_R3"]}
            gmis = {k: [] for k in ["Homo_0", "BlindPSD_0", "GivenPrior_0"]}
            for _ in range(25):
                # All-zero LDPC codeword + i.i.d. random bit coset scrambler (exact ensemble distribution!)
                scram = rng.integers(0, 2, 4 * N, dtype=np.uint8)
                phys_bits = scram.reshape(N, 4)
                idx_t = np.array([bits_to_idx[tuple(row)] for row in phys_bits])
                s = qam[idx_t]

                H_td = np.zeros((N, N), dtype=complex)
                gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2.0 * P)
                for p in range(P):
                    l = p * 2
                    nu = rng.uniform(-1.5, 1.5)
                    idx = (n - l) % N
                    cpp = np.where(n < l, np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 - 2.0 * N * (l - n))), 1.0)
                    H_td[n, idx] += gains[p] * cpp * np.exp(1j * 2.0 * np.pi * nu * n / N)

                start_f = int(rng.integers(0, 8)) * (N // 8)
                psd_true = np.full(N, sig2_w)
                psd_true[start_f : start_f + N // 8] += p_int_bin
                w_fd = np.sqrt(psd_true / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
                H_fd = F @ H_td @ AH
                y_fd = H_fd @ s + w_fd
                H_abs2 = np.abs(H_fd) ** 2

                for mode in ["Homo", "BlindPSD", "GivenPrior"]:
                    s_hat = np.zeros(N, dtype=complex)
                    v_hat = np.ones(N)
                    dec_ok = False
                    for it in range(3):
                        r_fd = y_fd - H_fd @ s_hat
                        if mode == "Homo":
                            psd_use = np.full(N, float(np.mean(np.abs(r_fd) ** 2) - np.mean(H_abs2 @ v_hat)))
                            psd_use = np.maximum(psd_use, sig2_w)
                        elif mode == "BlindPSD":
                            sig_exp = H_abs2 @ v_hat  # exact expected signal residual power per FD bin!
                            rb_obs = np.mean((np.abs(r_fd) ** 2).reshape(16, 16), axis=1)
                            rb_sig = np.mean(sig_exp.reshape(16, 16), axis=1)
                            # R1-tuned chi-square outlier threshold (mean + 2.2*std of 16-bin RB signal power = 1 + 2.2/4 = 1.55)
                            is_jam = rb_obs > (1.60 * rb_sig + 2.5 * sig2_w)
                            rb_est = np.where(is_jam, np.maximum(rb_obs - rb_sig, sig2_w), sig2_w)
                            psd_use = np.repeat(rb_est, 16)
                        else:
                            psd_use = psd_true

                        Sigma = (H_fd * v_hat[None, :]) @ H_fd.conj().T + np.diag(psd_use)
                        SinvH = np.linalg.solve(Sigma, H_fd)
                        denom = np.real(np.sum(H_fd.conj() * SinvH, axis=0))
                        z = s_hat + (SinvH.conj().T @ r_fd) / (denom + 1e-12)
                        sinr = denom / np.maximum(1.0 - v_hat * denom, 1e-6)
                        llr_ch = demap_llrs(z, sinr, scram)
                        if it == 0:
                            g0 = 4.0 * (1.0 - np.mean(np.log2(1.0 + np.exp(-llr_ch))))
                            gmis[f"{mode}_0"].append(g0)
                        llr_post, llr_ext, hard, syn_ok = bp_decode_zero_cw(llr_ch, chk_cols, var_rows, n_iter=12)
                        if np.all(hard == 0):
                            dec_ok = True
                            break
                        s_hat, v_hat = soft_symbols_from_llr(llr_ext, scram)
                    fers[f"{mode}_R3"].append(0.0 if dec_ok else 1.0)

            print(
                f"SIR={sir_db:4.1f} SNR={snr_db:4.1f} | GMI0: "
                + " ".join(f"{k}={np.mean(v):.3f}" for k, v in gmis.items())
                + " | FER_R3: "
                + " ".join(f"{k}={np.mean(v):.2f}" for k, v in fers.items())
            )
    print(f"Elapsed: {time.time()-t0:.2f}s")


if __name__ == "__main__":
    run_probe()
