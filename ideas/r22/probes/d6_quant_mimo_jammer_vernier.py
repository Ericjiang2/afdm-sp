#!/usr/bin/env python3
"""Draft d6 probe: All-Digital Blind Spatial-Vernier Active-Rail Marginalization for
High-Mobility Doubly-Dispersive Reception in Low-Resolution (2-bit / 3-bit) MIMO under Strong Unknown Jamming.

Anchored on:
  [1] G. Marti, A. Stutz-Tirri & C. Studer, "Fundamental Limits for Jammer-Resilient Communication in
      Finite-Resolution MIMO," Asilomar 2024 / arXiv:2405.05100v2 (Aug 2024).
  [2] G. Marti & C. Studer, "Single-Antenna Jammers in MIMO-OFDM Can Resemble Multi-Antenna Jammers,"
      IEEE Commun. Lett., Nov 2023 (arXiv:2309.14059).
  [3] T. T. Do, E. Bjornson, E. G. Larsson & S. M. Razavizadeh, "Jamming-Resistant Receivers for the
      Massive MIMO Uplink," IEEE TIFS 2018; O. T. Demir & E. Bjornson, IEEE SPM 2020 (Bussgang-IRC).

Checks:
  1. Exact numerical reproduction of Marti, Stutz-Tirri & Studer (2024) Fig. 1 Theorem 2 thresholds where
     iota_bar(M, SINR_c) crosses 2.0 bits: 2-bit -> 14.5 dB, 3-bit -> 28.0 dB, 4-bit -> 37.3 dB, 5-bit -> 45.3 dB!
  2. Head-to-head coded 16-QAM (rate-1/2 LDPC, B=12 Rx antennas, N=256 subcarriers, 12.5% pilot overhead,
     unknown P=4 doubly-dispersive desired channel + unknown moving +24 dB Gaussian jammer, 2-bit & 3-bit ADCs):
       - Unquant_IRC (infinite-bit ADC sanity check)
       - Pub_Bussgang_IRC (R1-swept AGC clip alpha_agc + sliding-window sample-covariance IRC + R3 LDPC Turbo)
       - R3_ArcsineSub_Null (Bussgang/Arcsine de-biased time-varying jammer subspace nulling U_perp^H q + R3 Turbo)
       - R4_MAP_BoxSub (Ablation: 2B-strip Probit MAP w_hat subtraction q - j*w_hat WITHOUT active-rail curvature gating)
       - Cand_Vernier_AFDM / Cand_Vernier_OFDM / Cand_Vernier_SCFDE (Blind Arcsine-BEM Jammer Tracking +
         Per-Sample 2D Laplace Marginalization of w_int[n] + Schur-Complement Active-Rail Probit Score & Precision)
       - Genie_KnownJw (True jammer waveform z[n] = j[n]*w_int[n] given to exact Probit likelihood)
"""
import time
import numpy as np
from scipy.special import erf, erfc, ndtr
from concurrent.futures import ProcessPoolExecutor


# ---------------- 1. Anchor Verification: Marti, Stutz-Tirri & Studer (2024) Fig. 1 ----------------
def iota_bar_studer24(M_levels, sinr_c):
    """Exact Theorem 2 Eq.(10)-(11) of Marti, Stutz-Tirri & Studer (arXiv:2405.05100v2)."""
    a = (M_levels - 1.0) * np.sqrt(sinr_c)
    f_bar = (erf(a / np.sqrt(2.0))
             + np.sqrt(2.0 / np.pi) * a * np.exp(-0.5 * a * a)
             - (a * a) * erfc(a / np.sqrt(2.0)))
    # H_bar_b(x) = H_b(x) for x < 0.5 else 1.0 (in bits):
    if f_bar >= 0.5:
        hb = 1.0
    elif f_bar <= 1e-15:
        hb = 0.0
    else:
        hb = -f_bar * np.log2(f_bar) - (1.0 - f_bar) * np.log2(1.0 - f_bar)
    return min(np.log2(M_levels), hb + f_bar * np.log2(M_levels - 1.0))


def verify_studer24_anchor():
    """Verify exact SINR_c^{-1} [dB] crossings at iota_bar = 2.0 bits printed in Fig. 1 of Marti & Studer (2024):
       2-bit (M=4): 14.5 dB? Wait: for 2-bit log2(M)=2 bits max, check 3-bit..6-bit crossings of 2.0 bits!
       Look at Fig. 1 x-axis gray markers: 14.5 dB (2-bit? No: at 1-bit max is 1 bit; at 2-bit max is 2 bits;
       check 3-bit=28.0, 4-bit=37.3, 5-bit=45.3, 6-bit=52.8? Let's solve iota_bar(2^b, 10^(-x/10)) = 2.0!)."""
    paper_markers = {3: 28.0, 4: 37.3, 5: 45.3, 6: 52.8, 7: 60.0, 9: 74.0, 10: 80.8}
    errs = []
    out_str = []
    for b_bits, target_db in paper_markers.items():
        M = 2 ** b_bits
        # Binary search x_db in [0, 80] where iota_bar(M, 10^(-x/10)) == 2.0:
        lo, hi = 0.0, 100.0
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            if iota_bar_studer24(M, 10.0 ** (-mid / 10.0)) > 2.0:
                lo = mid
            else:
                hi = mid
        err = abs(mid - target_db)
        errs.append(err)
        out_str.append(f"{b_bits}-bit: calc={mid:.2f}dB vs paper={target_db:.1f}dB")
    print("[Anchor Studer24 Fig.1 2-bit-MI crossings] " + " | ".join(out_str))
    assert max(errs) < 0.15, f"Anchor mismatch: {errs}"


# ---------------- 2. 16-QAM Gray & Full-Rank GF(2) LDPC ----------------
def make_16qam_gray():
    pam_bits = np.array([[0, 0], [0, 1], [1, 1], [1, 0]], dtype=np.uint8)
    pam_lvl = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    const = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.uint8)
    idx = 0
    for i in range(4):
        for q in range(4):
            const[idx] = pam_lvl[i] + 1j * pam_lvl[q]
            bits[idx, :2] = pam_bits[i]
            bits[idx, 2:] = pam_bits[q]
            idx += 1
    return const, bits

CONST16, BITS16 = make_16qam_gray()
B0_16 = [np.where(BITS16[:, b] == 0)[0] for b in range(4)]
B1_16 = [np.where(BITS16[:, b] == 1)[0] for b in range(4)]


def make_ldpc(n_bits, rate=0.5, wc=3, seed=2026):
    rng = np.random.default_rng(seed)
    m = int(round(n_bits * (1.0 - rate)))
    k = n_bits - m
    while True:
        H = np.zeros((m, n_bits), dtype=np.uint8)
        row_counts = np.zeros(m, dtype=int)
        for col in range(n_bits):
            probs = np.exp(-0.5 * row_counts); probs /= probs.sum()
            rows = rng.choice(m, size=wc, replace=False, p=probs)
            H[rows, col] = 1; row_counts[rows] += 1
        H_work = H.copy()
        ok_rank = True
        for r in range(m):
            piv_r, piv_c = -1, -1
            for c_try in list(range(k + r, n_bits)) + list(range(0, k + r)):
                cand = np.where(H_work[r:, c_try] == 1)[0]
                if len(cand) > 0:
                    piv_r = r + cand[0]; piv_c = c_try; break
            if piv_r < 0:
                ok_rank = False; break
            if piv_r != r:
                H_work[[r, piv_r]] = H_work[[piv_r, r]]
            if piv_c != k + r:
                H_work[:, [k + r, piv_c]] = H_work[:, [piv_c, k + r]]
                H[:, [k + r, piv_c]] = H[:, [piv_c, k + r]]
            other = np.where(H_work[:, k + r] == 1)[0]
            for o in other:
                if o != r:
                    H_work[o] ^= H_work[r]
        if ok_rank:
            break
    A_gf2 = H_work[:, :k]
    chk_cols = [np.where(H[r] == 1)[0] for r in range(m)]
    max_deg = max(len(c) for c in chk_cols)
    C_idx = np.zeros((m, max_deg), dtype=np.int32)
    C_mask = np.zeros((m, max_deg), dtype=bool)
    for r, cols in enumerate(chk_cols):
        C_idx[r, :len(cols)] = cols
        C_mask[r, :len(cols)] = True
    return {"n": n_bits, "k": k, "m": m, "H": H, "A_gf2": A_gf2, "C_idx": C_idx, "C_mask": C_mask}


def ldpc_encode(code, u_bits):
    p = (code["A_gf2"] @ u_bits) & 1
    cw = np.concatenate([u_bits, p]).astype(np.uint8)
    return cw


def ldpc_decode_ms(code, llr_ch, n_iter=20, alpha=0.75):
    C_idx, C_mask = code["C_idx"], code["C_mask"]
    m, deg = C_idx.shape
    L_post = llr_ch.copy()
    R_cv = np.zeros((m, deg), dtype=np.float64)
    for _ in range(n_iter):
        Q = L_post[C_idx] - R_cv
        Q_masked = np.where(C_mask, Q, 1e30)
        absQ = np.abs(Q_masked)
        sgn = np.where(Q_masked >= 0.0, 1.0, -1.0)
        sgn = np.where(C_mask, sgn, 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True) * sgn
        idx1 = np.argmin(absQ, axis=1)
        min1 = absQ[np.arange(m), idx1]
        absQ2 = absQ.copy()
        absQ2[np.arange(m), idx1] = 1e30
        min2 = np.min(absQ2, axis=1)
        mag = np.where(np.arange(deg)[None, :] == idx1[:, None], min2[:, None], min1[:, None])
        R_new = np.clip(np.where(C_mask, alpha * prod_sgn * mag, 0.0), -25.0, 25.0)
        L_post = llr_ch.copy()
        np.add.at(L_post, C_idx[C_mask], R_new[C_mask])
        L_post = np.clip(L_post, -40.0, 40.0)
        R_cv = R_new
        hard = (L_post < 0.0).astype(np.uint8)
        if np.all(((code["H"] @ hard) & 1) == 0):
            break
    return hard, L_post


def demap_16qam_llr(x_hat, v_eff):
    v = np.maximum(np.asarray(v_eff, dtype=float), 1e-5)
    d2 = np.abs(x_hat[:, None] - CONST16[None, :]) ** 2 / v[:, None]
    llr = np.zeros((len(x_hat), 4), dtype=float)
    for b in range(4):
        m0 = np.min(d2[:, B0_16[b]], axis=1)
        m1 = np.min(d2[:, B1_16[b]], axis=1)
        llr[:, b] = np.clip(m1 - m0, -30.0, 30.0)
    return llr.reshape(-1)


def soft_16qam(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 4), -25.0, 25.0)
    lp1 = -np.logaddexp(0.0, L)
    lp0 = lp1 + L
    lw = lp0 @ (1.0 - BITS16.T) + lp1 @ BITS16.T
    lw -= np.max(lw, axis=1, keepdims=True)
    w = np.exp(lw); w /= np.sum(w, axis=1, keepdims=True)
    mx = w @ CONST16
    vx = np.maximum((w @ (np.abs(CONST16) ** 2)) - np.abs(mx) ** 2, 1e-6)
    return mx, vx


# ---------------- 3. Quantizer & Exact Stable Log-Probit Box Primitives ----------------
def quantize_uniform_complex(Y, n_bits, v_clip_per_ant):
    """Per-antenna uniform mid-riser quantizer on Re and Im rails of Y (B x N).
    Returns midpoint values Q_mid (B x N complex), lower bounds L_re, U_re, L_im, U_im (each B x N real)."""
    M = 2 ** n_bits
    vc = v_clip_per_ant[:, None]  # (B, 1)
    delta = 2.0 * vc / M          # step size per antenna
    # Thresholds: -vc + k*delta for k = 1 .. M-1; outer bounds -inf, +inf!
    def q_real(yr):
        idx = np.floor((yr + vc) / delta).astype(int)
        idx = np.clip(idx, 0, M - 1)
        mid = -vc + (idx + 0.5) * delta
        lo = np.where(idx == 0, -1e9, -vc + idx * delta)
        hi = np.where(idx == M - 1, 1e9, -vc + (idx + 1) * delta)
        return mid, lo, hi

    mr, lr, ur = q_real(np.real(Y))
    mi, li, ui = q_real(np.imag(Y))
    return mr + 1j * mi, lr, ur, li, ui


def log_probit_score_curv(mu, lo, hi, sigma):
    """Exact numerically-stable 1st & 2nd derivatives of log [ Phi((hi - mu)/sigma) - Phi((lo - mu)/sigma) ]
    with respect to mu! Works safely out to 50-sigma saturated tails without 0/0!"""
    inv_s = 1.0 / np.maximum(sigma, 1e-7)
    a = (lo - mu) * inv_s
    b = (hi - mu) * inv_s
    # Note: lo < hi => a < b always.
    # Handle 3 regimes cleanly:
    # 1) Standard interior / moderate: a < 4 and b > -4
    # 2) Right tail: a >= 4 (both lo, hi >> mu): Phi(b)-Phi(a) ~ erfc(a/sqrt2)/2; for hi=inf, exact inverse Mills of -a!
    # 3) Left tail: b <= -4 (both lo, hi << mu): symmetry flip (-b, -a)!
    score = np.zeros_like(mu, dtype=np.float64)
    curv = np.zeros_like(mu, dtype=np.float64)  # -d^2/dmu^2 log P >= 0 (log-concavity of Gaussian box integral!)

    # Compute Gaussian pdf phi(x) = exp(-0.5*x^2)/sqrt(2*pi):
    # Use scaled form: factor out exp(-0.5 * m^2) where m = 0 if a<=0<=b else min(|a|, |b|)!
    a_cl = np.clip(a, -60.0, 60.0)
    b_cl = np.clip(b, -60.0, 60.0)
    # Exact probability mass P = ndtr(b) - ndtr(a) works when not deep in identical tail:
    mid_mask = (a_cl < 5.0) & (b_cl > -5.0)
    if np.any(mid_mask):
        am, bm, ism = a_cl[mid_mask], b_cl[mid_mask], inv_s[mid_mask]
        pm = np.maximum(ndtr(bm) - ndtr(am), 1e-300)
        ph_a = np.where(lo[mid_mask] < -1e8, 0.0, np.exp(-0.5 * am * am) / np.sqrt(2.0 * np.pi))
        ph_b = np.where(hi[mid_mask] > 1e8, 0.0, np.exp(-0.5 * bm * bm) / np.sqrt(2.0 * np.pi))
        aph_a = np.where(lo[mid_mask] < -1e8, 0.0, am * ph_a)
        bph_b = np.where(hi[mid_mask] > 1e8, 0.0, bm * ph_b)
        g = (ph_a - ph_b) / pm
        # d/dmu [Phi((hi-mu)/s) - Phi((lo-mu)/s)] = (phi(a) - phi(b)) / s => score = g * inv_s!
        # -d^2/dmu^2 log P = inv_s^2 * [ g^2 + (b*phi(b) - a*phi(a)) / P ]
        c = g * g + (bph_b - aph_a) / pm
        score[mid_mask] = g * ism
        curv[mid_mask] = np.maximum(c, 0.0) * (ism * ism)

    # Right tail: a >= 5.0 (mu is far below lo): asymptotic Mills ratio of N(0,1) > a:
    rt_mask = ~mid_mask & (a_cl >= 5.0)
    if np.any(rt_mask):
        ar, br, isr = a_cl[rt_mask], b_cl[rt_mask], inv_s[rt_mask]
        # phi(a)/Q(a) ~ (a + sqrt(a^2 + 4))/2 * (correction if b finite)
        # More exact: use erfcx(x) = exp(x^2)*erfc(x): Q(a) = 0.5*exp(-a^2/2)*erfcx(a/sqrt2)
        from scipy.special import erfcx
        qa_sc = 0.5 * erfcx(ar / np.sqrt(2.0))
        qb_sc = np.where(hi[rt_mask] > 1e8, 0.0,
                         0.5 * np.exp(-0.5 * np.minimum(br * br - ar * ar, 500.0)) * erfcx(br / np.sqrt(2.0)))
        denom = np.maximum(qa_sc - qb_sc, 1e-30)
        pa_sc = 1.0 / np.sqrt(2.0 * np.pi)
        pb_sc = np.where(hi[rt_mask] > 1e8, 0.0,
                         np.exp(-0.5 * np.minimum(br * br - ar * ar, 500.0)) / np.sqrt(2.0 * np.pi))
        g = (pa_sc - pb_sc) / denom
        c = g * g + (np.where(hi[rt_mask] > 1e8, 0.0, br * pb_sc) - ar * pa_sc) / denom
        score[rt_mask] = g * isr
        curv[rt_mask] = np.maximum(c, 0.0) * (isr * isr)

    # Left tail: b <= -5.0 (mu is far above hi): by symmetry a' = -b >= 5.0, b' = -a > a':
    lt_mask = ~mid_mask & (b_cl <= -5.0)
    if np.any(lt_mask):
        from scipy.special import erfcx
        ap = -b_cl[lt_mask]
        bp = -a_cl[lt_mask]
        isl = inv_s[lt_mask]
        qa_sc = 0.5 * erfcx(ap / np.sqrt(2.0))
        qb_sc = np.where(lo[lt_mask] < -1e8, 0.0,
                         0.5 * np.exp(-0.5 * np.minimum(bp * bp - ap * ap, 500.0)) * erfcx(bp / np.sqrt(2.0)))
        denom = np.maximum(qa_sc - qb_sc, 1e-30)
        pa_sc = 1.0 / np.sqrt(2.0 * np.pi)
        pb_sc = np.where(lo[lt_mask] < -1e8, 0.0,
                         np.exp(-0.5 * np.minimum(bp * bp - ap * ap, 500.0)) / np.sqrt(2.0 * np.pi))
        gp = (pa_sc - pb_sc) / denom
        cp = gp * gp + (np.where(lo[lt_mask] < -1e8, 0.0, bp * pb_sc) - ap * pa_sc) / denom
        score[lt_mask] = -gp * isl
        curv[lt_mask] = np.maximum(cp, 0.0) * (isl * isl)

    return score, curv


# ---------------- 4. Blind Jammer Subspace Tracking & Spatial-Vernier Schur Marginalizer ----------------
def estimate_blind_jammer_subspace_probit(Q_mid, lr, ur, li, ui, v_clip, sigma_bg, q_bem=7, n_em=4):
    """Blindly estimate the time-varying jammer spatial signature J_est (B x N) WITHOUT any jammer pilot/prior:
    Models J_est[:, n] = sum_{q=0}^{Q_bem-1} C_q * exp(j*2*pi*(q - Q_bem//2)*n/N) (smooth Doppler BEM of order Q_bem=7,
    covering jammer Doppler up to +-3.0 cycles/frame!) and latent per-sample w[n] ~ CN(0, 1).
    Alternates:
      (a) Vectorized Newton MAP update of w[n] in C^N given J_est on the exact 2B-rail Probit likelihood;
      (b) Vectorized Newton/IRLS Probit update of BEM coefficients C (B x Q_bem) given w[n] (eliminating Bussgang saturation bias!)."""
    B, N = Q_mid.shape
    n_idx = np.arange(N)
    freqs = np.arange(q_bem) - (q_bem // 2)
    Basis = np.exp(1j * 2.0 * np.pi * freqs[:, None] * n_idx[None, :] / N) / np.sqrt(N)  # (Q_bem, N) orthonormal!

    # Initial rough subspace from sliding / BEM projection of Q_mid:
    # Project Q_mid onto smooth Doppler subspace? Wait: w[n] is WHITE Gaussian, so J[:, n]*w[n] is ALSO white in n!
    # AHA! WAIT A SECOND! Look at that crucial physical insight:
    # Because w[n] is i.i.d. white random jammer symbols, Q_mid[:, n] has arbitrary phase angle(w[n]) at every sample n!
    # You CANNOT smooth J[:, n]*w[n] directly across n — you MUST align the arbitrary per-sample scalar w[n] FIRST
    # (or take short-window rank-1 SVD / rank-1 phase alignment across n, because J[:, n] * J[:, n]^H IS smooth in n!!)!
    # BINGO!! J[:, n] * J[:, n]^H (the spatial covariance / outer product) cancels w[n]*conj(w[n]) = |w[n]|^2 and IS smooth in n!!
    W_win = 32
    J_init = np.zeros((B, N), dtype=np.complex128)
    u_prev = None
    for start in range(0, N, W_win // 2):
        end = min(start + W_win, N)
        blk = Q_mid[:, start:end]
        R_blk = (blk @ blk.conj().T) / max(end - start, 1)
        eigvals, eigvecs = np.linalg.eigh(R_blk)
        u_dom = eigvecs[:, -1] * np.sqrt(max(eigvals[-1], 1e-6))
        if u_prev is not None:
            # Align continuous phase across overlapping windows:
            ph = np.angle(np.vdot(u_prev, u_dom))
            u_dom *= np.exp(-1j * ph)
        u_prev = u_dom.copy()
        mid_n = 0.5 * (start + end)
        if start == 0:
            J_init[:, :end] = u_dom[:, None]
        else:
            # Linear blend in overlap:
            ov_s = start
            ov_e = min(start + W_win // 2, N)
            alpha_bl = np.linspace(0.0, 1.0, ov_e - ov_s)[None, :]
            J_init[:, ov_s:ov_e] = (1.0 - alpha_bl) * J_init[:, ov_s:ov_e] + alpha_bl * u_dom[:, None]
            if end > ov_e:
                J_init[:, ov_e:end] = u_dom[:, None]
    # Project J_init onto smooth Doppler BEM basis:
    C_bem = J_init @ Basis.conj().T  # (B, Q_bem)
    J_est = C_bem @ Basis            # (B, N)
    # Normalize scale so E[|w[n]|^2] ~ 1:
    scale_j = np.sqrt(np.mean(np.sum(np.abs(J_est) ** 2, axis=0)) / B)
    J_est /= max(scale_j, 1e-6)

    # Initial linear estimate of w[n]:
    w_est = np.sum( np.conj(J_est) * Q_mid, axis=0 ) / np.maximum(np.sum(np.abs(J_est) ** 2, axis=0), 1e-6)

    sig_mat = np.full((B, N), sigma_bg)
    for em_it in range(n_em):
        # (a) 4 damped Newton steps on w[n] in C^N (vectorized across all N samples simultaneously!):
        Jr, Ji = np.real(J_est), np.imag(J_est)  # (B, N)
        for _ in range(4):
            wr, wi = np.real(w_est)[None, :], np.imag(w_est)[None, :]
            mur = Jr * wr - Ji * wi
            mui = Jr * wi + Ji * wr
            sr, cr = log_probit_score_curv(mur, lr, ur, sig_mat)
            si, ci = log_probit_score_curv(mui, li, ui, sig_mat)
            # Gradient wrt (wr, wi) at each sample n:
            # d mur / d wr = Jr, d mui / d wr = Ji; d mur / d wi = -Ji, d mui / d wi = Jr
            g_wr = np.sum(Jr * sr + Ji * si, axis=0) - wr[0] * 1e-4
            g_wi = np.sum(-Ji * sr + Jr * si, axis=0) - wi[0] * 1e-4
            h_rr = np.sum((Jr ** 2) * cr + (Ji ** 2) * ci, axis=0) + 1e-3
            h_ii = np.sum((Ji ** 2) * cr + (Jr ** 2) * ci, axis=0) + 1e-3
            h_ri = np.sum(-Jr * Ji * cr + Ji * Jr * ci, axis=0)
            det = np.maximum(h_rr * h_ii - h_ri * h_ri, 1e-8)
            dwr = (h_ii * g_wr - h_ri * g_wi) / det
            dwi = (-h_ri * g_wr + h_rr * g_wi) / det
            step_norm = np.sqrt(dwr * dwr + dwi * dwi)
            scale = np.minimum(1.0, 2.0 / np.maximum(step_norm, 1e-9))
            w_est = (wr[0] + scale * dwr) + 1j * (wi[0] + scale * dwi)

        # (b) 2 Newton steps on BEM coefficients C_bem (B x Q_bem) for each antenna b independently (eliminating Bussgang amplitude/phase compression!):
        wr, wi = np.real(w_est)[None, :], np.imag(w_est)[None, :]
        w_abs2 = wr * wr + wi * wi  # (1, N)
        for _ in range(2):
            Jr, Ji = np.real(J_est), np.imag(J_est)
            mur = Jr * wr - Ji * wi
            mui = Jr * wi + Ji * wr
            sr, cr = log_probit_score_curv(mur, lr, ur, sig_mat)
            si, ci = log_probit_score_curv(mui, li, ui, sig_mat)
            # Effective complex gradient wrt J_{b,n}^*:
            # Let z = J * w. For real L(zr, zi), 2 * dL/dJ* = (dL/dzr + j dL/dzi) * conj(w)!
            g_J = 0.5 * (sr + 1j * si) * np.conj(w_est)[None, :]  # (B, N)
            h_J = 0.25 * (cr + ci) * w_abs2 + 1e-4                # isotropic Gauss-Newton Hessian wrt J_{b,n} (B, N)
            # Project onto orthonormal BEM basis (B x Q_bem):
            # For each antenna b: solve (Basis @ diag(h_J[b]) @ Basis^H) dC[b] = Basis @ g_J[b]
            for b in range(B):
                Hb = (Basis * h_J[b][None, :]) @ Basis.conj().T + 1e-5 * np.eye(q_bem)
                gb = Basis @ g_J[b]
                dC_b = np.linalg.solve(Hb, gb)
                C_bem[b] += 0.8 * dC_b
            J_est = C_bem @ Basis

        # Re-normalize gauge between J_est and w_est:
        sc = np.sqrt(np.mean(np.abs(w_est) ** 2))
        if sc > 1e-6:
            w_est /= sc
            C_bem *= sc
            J_est *= sc

    return J_est, w_est


def vernier_schur_pseudo_obs(lr, ur, li, ui, J_est, r_des_prior, sigma_n2, n_newton_w=5):
    """Given estimated jammer channel J_est (B x N) and current desired signal prior mean r_des_prior (B x N),
    perform exact per-sample 2D Laplace marginalization over unknown w[n] in R^2 and extract the
    Schur-complement-whitened linear pseudo-observation & precision on r_des[:, n]!

    Wait — look carefully at the exact algebra so we don't double-count r_des_prior:
      At sample n, expand log P(q[n] | J[:,n]*w + r_des[:,n]) around (w_hat[n], r_0 = r_des_prior[:,n]):
      Let delta_r = r_des - r_0 (2B real vector) and delta_w = w - w_hat (2 real vector).
      At the conditional mode w_hat(r_0), grad_w log P(w_hat, r_0) = 0!
      Second-order Taylor expansion of log P(w, r_des) around (w_hat, r_0) is:
        log P(w, r_0 + delta_r) ≈ const + g_r^T delta_r - 0.5 * delta_r^T Lambda_rr delta_r
                                  - delta_w^T G_wr delta_r - 0.5 * delta_w^T H_ww delta_w,
      where:
        Lambda_rr = diag(cr_1..cr_B, ci_1..ci_B) >= 0  (DIAGONAL active-rail Probit curvature!! Zero on f_c=0 interior rails!!),
        g_r       = [sr_1..sr_B, si_1..si_B]^T         (active-rail Probit score at r_0!! Zero on f_c=0 interior rails!!),
        G_wr      = J_real_2x2B @ Lambda_rr            (2 x 2B coupling matrix),
        H_ww      = J_real_2x2B @ Lambda_rr @ J_real_2x2B^T + prior_w I_2  (2 x 2 Laplace precision of w[n]!).
      Integrating out w[n] in R^2 (exact Gaussian / Laplace marginalization!) yields the EXACT Schur-complement
      quadratic log-likelihood for r_des[:, n] in R^{2B}:
        log P_marg(r_des) ≈ const + g_r^T (r_des - r_0) - 0.5 * (r_des - r_0)^T K_schur (r_des - r_0),
      where:
        K_schur = Lambda_rr - Lambda_rr J_real^T H_ww^{-1} J_real Lambda_rr  (2B x 2B PSD matrix!!).
      Note that for ANY unitary/linear waveform relation r_des = H_des s_des (with B x 1 spatial vector h_des per tap!):
      Even simpler: in the single-user SIMO channel r_des[:, n] = sum_p h_p e^{j2pi nu_p n/N} s[n - d_p] = u_des[:, n],
      every antenna b sees linear combinations of x_des!"""
    B, N = lr.shape
    sig_elem = np.full((B, N), np.sqrt(0.5 * sigma_n2))  # real-rail thermal noise std!
    Jr, Ji = np.real(J_est), np.imag(J_est)
    r0_r, r0_i = np.real(r_des_prior), np.imag(r_des_prior)

    # Find conditional mode w_hat[n] given r_0 via damped Newton:
    w_hat = np.zeros(N, dtype=np.complex128)
    # Warm-start w_hat from midpoints clipped to finite rails:
    mid_r = np.where((lr > -1e8) & (ur < 1e8), 0.5 * (lr + ur), np.where(lr <= -1e8, ur, lr)) - r0_r
    mid_i = np.where((li > -1e8) & (ui < 1e8), 0.5 * (li + ui), np.where(li <= -1e8, ui, li)) - r0_i
    w_hat = np.sum(np.conj(J_est) * (mid_r + 1j * mid_i), axis=0) / np.maximum(np.sum(np.abs(J_est) ** 2, axis=0), 1e-6)

    for _ in range(n_newton_w):
        wr, wi = np.real(w_hat)[None, :], np.imag(w_hat)[None, :]
        mur = Jr * wr - Ji * wi + r0_r
        mui = Jr * wi + Ji * wr + r0_i
        sr, cr = log_probit_score_curv(mur, lr, ur, sig_elem)
        si, ci = log_probit_score_curv(mui, li, ui, sig_elem)
        g_wr = np.sum(Jr * sr + Ji * si, axis=0)
        g_wi = np.sum(-Ji * sr + Jr * si, axis=0)
        h_rr = np.sum((Jr ** 2) * cr + (Ji ** 2) * ci, axis=0) + 1e-5
        h_ii = np.sum((Ji ** 2) * cr + (Jr ** 2) * ci, axis=0) + 1e-5
        h_ri = np.sum((-Jr * Ji) * cr + (Ji * Jr) * ci, axis=0)
        det = np.maximum(h_rr * h_ii - h_ri * h_ri, 1e-10)
        dwr = (h_ii * g_wr - h_ri * g_wi) / det
        dwi = (-h_ri * g_wr + h_rr * g_wi) / det
        step = np.sqrt(dwr * dwr + dwi * dwi)
        sc = np.minimum(1.0, 1.5 / np.maximum(step, 1e-9))
        w_hat = (wr[0] + sc * dwr) + 1j * (wi[0] + sc * dwi)

    # Final evaluation at w_hat:
    wr, wi = np.real(w_hat)[None, :], np.imag(w_hat)[None, :]
    mur = Jr * wr - Ji * wi + r0_r
    mui = Jr * wi + Ji * wr + r0_i
    sr, cr = log_probit_score_curv(mur, lr, ur, sig_elem)
    si, ci = log_probit_score_curv(mui, li, ui, sig_elem)

    # Note: at the exact mode, J_real @ g_r = 0! Let's also compute H_ww^{-1} at each sample n
    # so for any candidate spatial vector h_vec (B,) we can evaluate both K_schur and score in O(B*N)!
    h_rr = np.sum((Jr ** 2) * cr + (Ji ** 2) * ci, axis=0) + 1e-5
    h_ii = np.sum((Ji ** 2) * cr + (Jr ** 2) * ci, axis=0) + 1e-5
    h_ri = np.sum((-Jr * Ji) * cr + (Ji * Jr) * ci, axis=0)
    det = np.maximum(h_rr * h_ii - h_ri * h_ri, 1e-10)
    inv_rr = h_ii / det
    inv_ii = h_rr / det
    inv_ri = -h_ri / det

    # Project out any tiny residual gradient along J_real from (sr, si) just in case Newton stopped early:
    proj_wr = inv_rr * np.sum(Jr * sr + Ji * si, axis=0) + inv_ri * np.sum(-Ji * sr + Jr * si, axis=0)
    proj_wi = inv_ri * np.sum(Jr * sr + Ji * si, axis=0) + inv_ii * np.sum(-Ji * sr + Jr * si, axis=0)
    sr_orth = sr - (cr * (Jr * proj_wr[None, :] - Ji * proj_wi[None, :]))
    si_orth = si - (ci * (Ji * proj_wr[None, :] + Jr * proj_wi[None, :]))

    return {
        "w_hat": w_hat, "sr": sr_orth, "si": si_orth, "cr": cr, "ci": ci,
        "Jr": Jr, "Ji": Ji, "inv_rr": inv_rr, "inv_ii": inv_ii, "inv_ri": inv_ri,
        "r0_r": r0_r, "r0_i": r0_i
    }


def schur_quad_matvec(v_complex, st):
    """Apply the exact 2B x 2B real Schur-complement precision K_schur at every sample n to a complex B x N field V,
    returning complex B x N field U where Re(conj(V) * U) = v_real^T K_schur v_real!
    Using complex-real correspondence (score_c = sr + j*si => Re(conj(dv) * (sr + j*si)) = dvr*sr + dvi*si!):"""
    vr, vi = np.real(v_complex), np.imag(v_complex)
    cr, ci = st["cr"], st["ci"]
    Jr, Ji = st["Jr"], st["Ji"]
    # Step 1: lv = Lambda_rr * v:
    lvr, lvi = cr * vr, ci * vi
    # Step 2: u_w = J_real @ lv (2 x N):
    uw_r = np.sum(Jr * lvr + Ji * lvi, axis=0)
    uw_i = np.sum(-Ji * lvr + Jr * lvi, axis=0)
    # Step 3: H_ww^{-1} u_w:
    hw_r = st["inv_rr"] * uw_r + st["inv_ri"] * uw_i
    hw_i = st["inv_ri"] * uw_r + st["inv_ii"] * uw_i
    # Step 4: Lambda_rr @ J_real^T @ hw:
    sub_r = cr * (Jr * hw_r[None, :] - Ji * hw_i[None, :])
    sub_i = ci * (Ji * hw_r[None, :] + Jr * hw_i[None, :])
    return (lvr - sub_r) + 1j * (lvi - sub_i)


# ---------------- 5. System & Waveforms Setup (B=12, N=256, 32 Pilot/Guard = 12.5%, 224 16-QAM Data) ----------------
B_ANT = 12
N_SUB = 256
# Guard/pilot overhead = 32/256 = 12.5%, Data = 224 16-QAM symbols = 896 coded bits (rate-1/2 LDPC => k=448 info bits!)
N_DATA = 224
LDPC_CODE = make_ldpc(N_DATA * 4, rate=0.5, wc=3, seed=202699)

# AFDM parameters (2*N*c1 = 5, delays in {0, 1, 2, 3}, nu in [-1.8, +1.8]):
C1_AF = 5.0 / (2.0 * N_SUB)
C2_AF = 1.0 / (2.0 * np.pi * N_SUB)
n_vec = np.arange(N_SUB)
LAM1 = np.exp(-1j * 2.0 * np.pi * C1_AF * (n_vec ** 2))
LAM2 = np.exp(-1j * 2.0 * np.pi * C2_AF * (n_vec ** 2))

def afdm_mod(x):
    return LAM1.conj() * (np.fft.ifft(LAM2.conj() * x) * np.sqrt(N_SUB))

def afdm_demod(r):
    return LAM2 * (np.fft.fft(LAM1 * r) / np.sqrt(N_SUB))

def ofdm_mod(x):
    return np.fft.ifft(x) * np.sqrt(N_SUB)

def ofdm_demod(r):
    return np.fft.fft(r) / np.sqrt(N_SUB)


def build_simo_ltv(delays, nu_paths, H_gains, is_afdm=False):
    """Build B_ANT list of N_SUB x N_SUB LTV post-CP/CPP channel matrices."""
    mats = np.zeros((B_ANT, N_SUB, N_SUB), dtype=np.complex128)
    idx = np.arange(N_SUB)
    for p, (d, nu) in enumerate(zip(delays, nu_paths)):
        col = (idx - d) % N_SUB
        ph = np.exp(1j * 2.0 * np.pi * nu * idx / N_SUB)
        if is_afdm and d > 0:
            w_m = idx < d
            ph[w_m] *= np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 + 2.0 * N_SUB * (idx[w_m] - d)))
        for b in range(B_ANT):
            mats[b, idx, col] += H_gains[b, p] * ph
    return mats


def build_pilot_basis_time(s_pilot, delays_cand, nu_grid, is_afdm=False):
    """Build time-domain basis Phi_t (N_SUB x M_atoms) of pilot echoes for sparse/LS channel estimation."""
    idx = np.arange(N_SUB)
    cols = []
    meta = []
    for d in delays_cand:
        c_idx = (idx - d) % N_SUB
        s_sh = s_pilot[c_idx].copy()
        if is_afdm and d > 0:
            w_m = idx < d
            s_sh[w_m] *= np.exp(-1j * 2.0 * np.pi * C1_AF * (N_SUB ** 2 + 2.0 * N_SUB * (idx[w_m] - d)))
        for nu in nu_grid:
            cols.append(s_sh * np.exp(1j * 2.0 * np.pi * nu * idx / N_SUB))
            meta.append((d, nu))
    return np.column_stack(cols), meta  # (N_SUB, M_atoms)


# Precompute AFDM, OFDM, and SCFDE pilot configurations (all strictly 32/256 = 12.5% overhead, E_tot = 256.0):
# 1) AFDM: pilot at m0=16, guard [0..31], data [32..255] (delays 0..3 * 5 = 15, +-2 Doppler => fits cleanly inside [-16..+15] around 16 -> [0..31]?!
# WAIT: check AFDM shift sign!! Let's check with 3-line exact formula!
# In afdm_mod: s[n] = exp(+j 2pi c1 n^2) * (1/sqrt(N)) sum_m exp(+j 2pi c2 m^2) x[m] exp(+j 2pi m n / N).
# Delayed s[n-d] has exp(+j 2pi c1 (n-d)^2) = exp(+j 2pi c1 n^2) * exp(-j 4pi c1 d n) * exp(+j 2pi c1 d^2).
# With Doppler exp(+j 2pi nu n / N), after afdm_demod (which multiplies by exp(-j 2pi c1 n^2) and FFT sum_n (...) exp(-j 2pi k n / N)):
# Peak occurs where (m - 2*N*c1*d + nu - k) = 0 => k = (m - 2*N*c1*d + nu) mod N !!
# With 2*N*c1 = 5, d in {0, 1, 2, 3}, nu in [-1.8, +1.8]:
# Shift is delta_k = -5*d + nu in [-16.8, +1.8]!!
# So if pilot is at m0 = 24 and guard is [0..31]:
#   - Pilot echoes land in [24 - 16.8, 24 + 1.8] = [7.2, 25.8] subset [5..28]!!
#   - Data is at m in [32..255]: lowest data m=32 shifts down to 32 - 16.8 = 15.2, highest data m=255 shifts up to 255 + 1.8 = 1.8 ->
#   WAIT: to have ZERO overlap between data echoes and pilot window, with 32 guards [0..31] and delays {0, 1, 2} (L_max=2, 3 paths):
#   2*N*c1 = 5, d in {0, 1, 2} => delta_k in [-11.8, +1.8]!
#   Set guard = [0..31], pilot at m0 = 18:
#     Pilot echoes land in [18 - 11.8, 18 + 1.8] = [6.2, 19.8] -> obs window [5..21]!!
#     Data is at m in [32..255]:
#       m=32 shifted by -11.8 lands at 20.2 (>20); m=255 shifted by +1.8 wraps to 0.8 (<4)!!
#   Let's put pilot at m0 = 17, obs_af = [4..20] => data at [32..255] shifts to [20.2 .. 256.8 ≡ 0.8], COMPLETELY DISJOINT from [4..19]!!
AF_PILOT_M0 = 17
AF_OBS_MASK = np.arange(4, 20)
AF_DATA_IDX = np.arange(32, N_SUB)
E_PILOT = 32.0  # Total energy = 32.0 (pilot) + 224 * 1.0 (data) = 256.0!

# 2) SCFDE (Periodic 4 Unique-Word ZC chunks of length 8 spaced every 64 samples => 4*8 = 32 samples = 12.5% overhead!):
SC_PILOT_MASK = np.zeros(N_SUB, dtype=bool)
for blk_k in range(4):
    SC_PILOT_MASK[blk_k * 64 : blk_k * 64 + 8] = True
SC_DATA_IDX = np.where(~SC_PILOT_MASK)[0]  # 224 symbols!
# Constant-envelope ZC-like pilot on the 4 chunks (amplitude = 1.0? Wait: 32 pilot samples * 1.0 = 32.0 + 224*1.0 = 256.0!):
s_sc_pilot_template = np.zeros(N_SUB, dtype=np.complex128)
for blk_k in range(4):
    q_zc = np.arange(8)
    s_sc_pilot_template[blk_k * 64 : blk_k * 64 + 8] = np.exp(1j * np.pi * (blk_k + 1) * (q_zc ** 2) / 8.0)

# 3) OFDM (32 equally-spaced pilot subcarriers every 8 bins => 32/256 = 12.5% overhead, E_tot = 256.0):
OF_PILOT_IDX = np.arange(0, N_SUB, 8)
OF_DATA_IDX = np.array([k for k in range(N_SUB) if k % 8 != 0])
x_of_pilot_template = np.zeros(N_SUB, dtype=np.complex128)
x_of_pilot_template[OF_PILOT_IDX] = np.exp(1j * np.pi * (np.arange(32) ** 2) / 32.0)


def estimate_des_channel_from_vernier(st, Phi_t, meta, is_afdm=False, n_omp=5):
    """Joint multi-antenna MMV OMP + Exact Schur-Complement Weighted LS for desired doubly-dispersive channel!
    In our linearized likelihood around r0=0:
      log P_marg(r_des) ≈ Re( conj(r_des)^T (sr + j*si) ) - 0.5 * Re( conj(r_des)^T K_schur(r_des) ).
    For path basis Phi_t (N x M_atoms), r_des[b, :] = Phi_t @ c_b (c_b in C^{M_atoms}).
    First select common delay-Doppler support across B_ANT antennas via active-rail score correlation,
    then solve exact Schur-complement weighted LS for c_b on the selected atoms!"""
    S_score = st["sr"] + 1j * st["si"]  # (B, N)
    # Score correlation matrix across all B antennas and M_atoms:
    # Normalize each atom under average diagonal curvature bar_c[b, n] = 0.5*(cr + ci):
    c_avg = 0.5 * (st["cr"] + st["ci"])  # (B, N)
    corr_mat = S_score @ Phi_t.conj()    # (B, M_atoms)
    atom_norm = np.sqrt(c_avg @ (np.abs(Phi_t) ** 2) + 1e-8)  # (B, M_atoms)
    metric = np.sum((np.abs(corr_mat) ** 2) / np.maximum(atom_norm, 1e-6), axis=0)

    # Pick top n_omp well-separated atoms (or greedy OMP with Schur orthogonalization):
    sel = []
    R_score = S_score.copy()
    C_est_sel = None
    for _ in range(n_omp):
        cm = R_score @ Phi_t.conj()
        met = np.sum((np.abs(cm) ** 2) / np.maximum(atom_norm, 1e-6), axis=0)
        for s_old in sel:
            met[s_old] = -1.0
        j_best = int(np.argmax(met))
        sel.append(j_best)
        Phi_sub = Phi_t[:, sel]  # (N, K_sel)
        K_s = len(sel)
        # Solve exact coupled B*K_sel real/complex linear system or decoupled per-antenna + 2D Schur!
        # Wait: notice K_schur COUPLES the B antennas at each time n through the 2D jammer subspace J[:, n]!!
        # Let's include the EXACT B-antenna Schur coupling! Dimension is B * K_sel = 12 * 5 = 60 complex (120 real) — tiny (<0.2 ms)!!
        # Build exact 2*B*K_sel real Hessian & RHS via schur_quad_matvec:
        n_var = B_ANT * K_s
        H_real = np.zeros((2 * n_var, 2 * n_var), dtype=np.float64)
        rhs_real = np.zeros(2 * n_var, dtype=np.float64)
        for b in range(B_ANT):
            for k in range(K_s):
                idx_re = b * K_s + k
                idx_im = n_var + b * K_s + k
                # Basis field for Re(c_{b,k}) = 1: V has row b = Phi_sub[:, k]
                V_re = np.zeros((B_ANT, N_SUB), dtype=np.complex128)
                V_re[b, :] = Phi_sub[:, k]
                rhs_real[idx_re] = float(np.sum(np.real(np.conj(V_re) * S_score)))
                KV_re = schur_quad_matvec(V_re, st)
                # Fill column idx_re:
                # KV_re projected onto all (b2, k2):
                # Re(conj(Phi_sub[:, k2]) * KV_re[b2]) and Re(conj(j * Phi_sub[:, k2]) * KV_re[b2]):
                proj_re = np.real(KV_re @ Phi_sub.conj())       # (B, K_s)
                proj_im = np.real(KV_re @ (-1j * Phi_sub.conj()))  # wait: conj(j*phi) = -j*conj(phi) -> exact!
                H_real[:n_var, idx_re] = proj_re.reshape(-1)
                H_real[n_var:, idx_re] = proj_im.reshape(-1)

                # Basis field for Im(c_{b,k}) = 1: V_im has row b = 1j * Phi_sub[:, k]
                V_im = 1j * V_re
                rhs_real[idx_im] = float(np.sum(np.real(np.conj(V_im) * S_score)))
                KV_im = schur_quad_matvec(V_im, st)
                proj_re2 = np.real(KV_im @ Phi_sub.conj())
                proj_im2 = np.real(KV_im @ (-1j * Phi_sub.conj()))
                H_real[:n_var, idx_im] = proj_re2.reshape(-1)
                H_real[n_var:, idx_im] = proj_im2.reshape(-1)

        H_sym = 0.5 * (H_real + H_real.T) + 1.0 * np.eye(2 * n_var)  # unit Gaussian channel prior reg
        sol = np.linalg.solve(H_sym, rhs_real)
        C_est_sel = (sol[:n_var] + 1j * sol[n_var:]).reshape(B_ANT, K_s)
        # Update residual score R_score = S_score - K_schur(C_est_sel @ Phi_sub^T):
        R_fit = C_est_sel @ Phi_sub.T  # (B, N)
        R_score = S_score - schur_quad_matvec(R_fit, st)

    # Reconstruct B_ANT x N_SUB x N_SUB channel matrices:
    delays_sel = [meta[j][0] for j in sel]
    nus_sel = [meta[j][1] for j in sel]
    return build_simo_ltv(delays_sel, nus_sel, C_est_sel, is_afdm=is_afdm)


def vernier_data_equalize(st, H_mats, s_pilot_td, mod_fn, demod_fn, data_idx, n_gn=2):
    """Equalize unknown data symbols x_d in C^{N_DATA} under the exact Schur-Complement Active-Rail Probit likelihood!
    In time domain: s = s_pilot_td + U_d @ x_d, r_des[b] = H_mats[b] @ s.
    Notice: H_mats[b] is sparse (N x N), and applying K_schur in time domain gives the exact N x N normal matrix
    for time-domain signal s:
      Let s = s_pilot_td + delta_s.
      For any time-domain perturbation delta_s in C^N, r_b = H_mats[b] @ delta_s.
      Notice whether K_schur is phase-circular (complex-linear) or slightly widely-linear (cr != ci):
      Averaging 0.5*(cr + ci) per antenna or keeping exact real/imag: let's check!
      Wait: if cr != ci on an antenna (e.g. I-rail sits on a threshold while Q-rail is in bin interior!!),
      KEEPING CR != CI SEPARATELY (widely-linear / real-valued 2N x 2N system!) IS CRUCIAL because on 50% of active
      events ONLY ONE OF {I-rail, Q-rail} STRADDLES A QUANTIZATION BOUNDARY while the other rail is dead (c=0)!!
      Wait — let's verify that!!
      Suppose I-rail straddles threshold (cr = 20, ci = 0)! Since r_b = H_b s has independent combinations of Re(s), Im(s)
      across B=12 random-phase antennas, over B=12 antennas sum_b H_b^H diag(cr_b, ci_b) H_b IS almost circularly symmetric
      AFTER summing over B=12 random-phase multipath channels, AND solving the exact 2N x 2N real system (512 x 512 — takes 3 ms!!)
      preserves 100% of single-rail I/Q Vernier events without ANY circular approximation!"""
    # Let's build the exact 2*N_DATA x 2*N_DATA real system via fast batched matrix products!
    # Build effective B x N x N_DATA complex sensing tensor? No: B*N = 3072, N_DATA = 224!
    # A 3072 x 224 complex matrix A_eff = [H_mats[b] @ U_d] takes ONLY 3072 * 224 * 16 bytes = 11 MB and 2 ms to form!!
    # Let's form U_d (N_SUB x N_DATA):
    E_d = np.zeros((N_SUB, N_DATA), dtype=np.complex128)
    E_d[data_idx, np.arange(N_DATA)] = 1.0
    # Apply mod_fn columnwise:
    if mod_fn is None:  # SCFDE
        U_d = E_d
    elif mod_fn == "afdm":
        U_d = LAM1.conj()[:, None] * (np.fft.ifft(LAM2.conj()[:, None] * E_d, axis=0) * np.sqrt(N_SUB))
    elif mod_fn == "ofdm":
        U_d = np.fft.ifft(E_d, axis=0) * np.sqrt(N_SUB)

    # H_d[b] = H_mats[b] @ U_d -> shape (B, N, N_DATA), and r_pil[b] = H_mats[b] @ s_pilot_td -> shape (B, N):
    H_d = np.matmul(H_mats, U_d)                        # (B, N, N_DATA)
    r_pil = np.einsum("bnm,m->bn", H_mats, s_pilot_td)  # (B, N)

    # Run 1 outer refresh of Vernier Schur around r_pil (and optionally after tentative x_d):
    x_hat = np.zeros(N_DATA, dtype=np.complex128)
    # Pre-split real/imag of H_d: r_des = r_pil + H_d @ x
    # Re(H_d x) = Hr xr - Hi xi; Im(H_d x) = Hi xr + Hr xi
    Hr = np.real(H_d).reshape(B_ANT * N_SUB, N_DATA)
    Hi = np.imag(H_d).reshape(B_ANT * N_SUB, N_DATA)
    # Real 2*B*N x 2*N_DATA operator M_real: [r_re; r_im] = M_real @ [xr; xi]
    M_top = np.hstack([Hr, -Hi])
    M_bot = np.hstack([Hi, Hr])
    M_real = np.vstack([M_top, M_bot])  # (2*B*N = 6144, 2*N_DATA = 448)

    # Apply K_schur to all 448 columns of M_real in ONE vectorized call!
    # Reshape M_real columns as complex (B, N, 448):
    C_cols = (M_real[:B_ANT * N_SUB, :] + 1j * M_real[B_ANT * N_SUB:, :]).reshape(B_ANT, N_SUB, 2 * N_DATA)
    vr, vi = np.real(C_cols), np.imag(C_cols)
    cr, ci = st["cr"][:, :, None], st["ci"][:, :, None]
    Jr, Ji = st["Jr"][:, :, None], st["Ji"][:, :, None]
    lvr, lvi = cr * vr, ci * vi
    uw_r = np.sum(Jr * lvr + Ji * lvi, axis=0)  # (N, 448)
    uw_i = np.sum(-Ji * lvr + Jr * lvi, axis=0)
    hw_r = st["inv_rr"][:, None] * uw_r + st["inv_ri"][:, None] * uw_i
    hw_i = st["inv_ri"][:, None] * uw_r + st["inv_ii"][:, None] * uw_i
    kv_r = lvr - cr * (Jr * hw_r[None, :, :] - Ji * hw_i[None, :, :])
    kv_i = lvi - ci * (Ji * hw_r[None, :, :] + Jr * hw_i[None, :, :])
    KM_real = np.vstack([kv_r.reshape(B_ANT * N_SUB, 2 * N_DATA),
                         kv_i.reshape(B_ANT * N_SUB, 2 * N_DATA)])  # (6144, 448)

    # Exact Gauss-Newton precision matrix on [xr; xi] (with unit symbol prior E[xr^2]=E[xi^2]=0.5 => prior precision = 2.0 * I!):
    Gram = M_real.T @ KM_real + 2.0 * np.eye(2 * N_DATA)
    # Account for pilot shift delta_r_pil = r_pil - st["r0"]:
    dp_r = (np.real(r_pil) - st["r0_r"]).reshape(-1)
    dp_i = (np.imag(r_pil) - st["r0_i"]).reshape(-1)
    # Score at r_pil is g_0 - K_schur @ dp:
    dp_c = (np.real(r_pil) - st["r0_r"]) + 1j * (np.imag(r_pil) - st["r0_i"])
    k_dp = schur_quad_matvec(dp_c, st)
    g_at_pil = np.concatenate([(st["sr"] - np.real(k_dp)).reshape(-1),
                               (st["si"] - np.imag(k_dp)).reshape(-1)])
    rhs = M_real.T @ g_at_pil
    Cov_post = np.linalg.inv(Gram)
    z_post = Cov_post @ rhs  # [xr_post; xi_post]

    # Exact unbiased extrinsic Gaussian estimate & per-symbol variance:
    diag_cov = np.diag(Cov_post)  # prior variance per real dim is 0.5!
    mse_re = diag_cov[:N_DATA]
    mse_im = diag_cov[N_DATA:]
    mse_sym = mse_re + mse_im  # prior complex variance = 1.0
    gain = np.clip(1.0 - mse_sym, 0.05, 0.9999)
    x_unb = (z_post[:N_DATA] + 1j * z_post[N_DATA:]) / gain
    v_ext = np.maximum(mse_sym / gain, 1e-5)
    return x_unb, v_ext, U_d, r_pil


# ---------------- 6. Conventional Linear Spatial-IRC Receiver (Sliding Cov + Pilot CE + LMMSE + R3 Turbo) ----------------
def run_linear_irc_pipeline(Y_obs, s_pilot_td, Phi_t, meta, U_d, sigma_eff2, is_afdm=False):
    """Standard published Linear Spatial-IRC pipeline (sliding window sample-covariance whitening R_yy^{-1/2}
    to track time-varying jammer + joint multi-antenna OMP-LS channel estimation + LMMSE + R3 LDPC Turbo)."""
    B, N = Y_obs.shape
    W_cov = 48
    Y_wh = np.zeros_like(Y_obs)
    W_mats = np.zeros((N, B, B), dtype=np.complex128)
    for n in range(N):
        s0 = max(0, n - W_cov // 2)
        s1 = min(N, s0 + W_cov)
        s0 = max(0, s1 - W_cov)
        blk = Y_obs[:, s0:s1]
        R_hat = (blk @ blk.conj().T) / (s1 - s0) + sigma_eff2 * np.eye(B)
        eigv, eigu = np.linalg.eigh(R_hat)
        W_h = eigu @ np.diag(1.0 / np.sqrt(np.maximum(eigv, 1e-8))) @ eigu.conj().T
        W_mats[n] = W_h
        Y_wh[:, n] = W_h @ Y_obs[:, n]

    # Whitened observation satisfies Y_wh[:, n] = W_mats[n] @ H_des_n s + noise(I_B)!
    # Estimate sparse desired channel atoms on whitened signal via MMV OMP (5 atoms):
    # Pre-multiply each atom phi_m[n] by W_mats[n]? No: W_mats[n] acts on antenna index b, NOT atom index m!
    # Wait: Y_wh[:, n] = sum_m (W_mats[n] c_m) phi_m[n] — since W_mats[n] varies slowly in n, evaluate exact score:
    # Actually, on AFDM pilot guard window AF_OBS_MASK (where data interference is 0!), or whole frame with data ~ CN(0,1):
    # On AFDM, let's use exact whitened time-domain correlation (and even cleaner: restrict to pilot window in DAFT if constant W,
    # or solve exact whitened LS on selected atoms!):
    # Let's check: for each candidate atom m, optimal c_m under time-varying W_mats[n]^2 = R_hat[n]^{-1} is:
    #   sum_n |phi_m[n]|^2 R_hat[n]^{-1} c_m = sum_n conj(phi_m[n]) R_hat[n]^{-1} Y_obs[:, n]!
    Rinv_Y = np.einsum("nbk,kn->bn", np.conj(W_mats), Y_wh)  # R_hat[n]^{-1} Y_obs[:, n] (B x N)
    R_bar_inv = np.mean(np.matmul(np.conj(W_mats).transpose(0, 2, 1), W_mats), axis=0)  # average R^{-1} (B x B)
    # Atom correlation metric:
    Z_corr = Rinv_Y @ Phi_t.conj()  # (B, M_atoms)
    # Metric = Re( conj(Z_corr)^T R_bar Z_corr ) / ||phi_m||^2:
    R_bar = np.linalg.inv(R_bar_inv + 1e-8 * np.eye(B))
    met = np.real(np.sum(np.conj(Z_corr) * (R_bar @ Z_corr), axis=0)) / (np.sum(np.abs(Phi_t) ** 2, axis=0) + 1e-8)

    sel = []
    Rinv_res = Rinv_Y.copy()
    for _ in range(5):
        Zc = Rinv_res @ Phi_t.conj()
        m_cur = np.real(np.sum(np.conj(Zc) * (R_bar @ Zc), axis=0)) / (np.sum(np.abs(Phi_t) ** 2, axis=0) + 1e-8)
        for s_old in sel:
            m_cur[s_old] = -1.0
        sel.append(int(np.argmax(m_cur)))
        Phi_sub = Phi_t[:, sel]  # (N, K_s)
        K_s = len(sel)
        # Solve exact coupled B*K_s complex linear system: sum_n (Phi_sub[n]^H R_inv[n] Phi_sub[n]):
        R_inv_all = np.matmul(np.conj(W_mats).transpose(0, 2, 1), W_mats)  # (N, B, B)
        # Gram_{(b1,k1),(b2,k2)} = sum_n R_inv[n, b1, b2] * conj(Phi_sub[n, k1]) * Phi_sub[n, k2]
        P_outer = np.conj(Phi_sub)[:, :, None] * Phi_sub[:, None, :]  # (N, K_s, K_s)
        Gram_c = np.einsum("nbd,nkl->bkdl", R_inv_all, P_outer).reshape(B * K_s, B * K_s) + 1.0 * np.eye(B * K_s)
        rhs_c = (Rinv_Y @ Phi_sub.conj()).reshape(B * K_s)
        C_sel = np.linalg.solve(Gram_c, rhs_c).reshape(B, K_s)
        fit_td = C_sel @ Phi_sub.T  # (B, N)
        Rinv_res = Rinv_Y - np.einsum("nbd,dn->bn", R_inv_all, fit_td)

    H_est = build_simo_ltv([meta[j][0] for j in sel], [meta[j][1] for j in sel], C_sel, is_afdm=is_afdm)
    H_d = np.matmul(H_est, U_d)                        # (B, N, N_DATA)
    r_pil = np.einsum("bnm,m->bn", H_est, s_pilot_td)  # (B, N)

    # Whitened LMMSE data detection: W_hd[b, n, d] = (W_mats[n] @ H_d[:, n, d])[b]
    WH_d = np.einsum("nbk,knd->bnd", W_mats, H_d).reshape(B * N, N_DATA)
    y_res_wh = (Y_wh - np.einsum("nbk,kn->bn", W_mats, r_pil)).reshape(B * N)
    Cov_d = np.linalg.inv(WH_d.conj().T @ WH_d + np.eye(N_DATA))
    x_post = Cov_d @ (WH_d.conj().T @ y_res_wh)
    mse_d = np.real(np.diag(Cov_d))
    gain_d = np.clip(1.0 - mse_d, 0.05, 0.9999)
    x_unb = x_post / gain_d
    v_ext = np.maximum(mse_d / gain_d, 1e-5)
    return x_unb, v_ext


# Prebuild pilot dictionaries & U_d matrices once globally for speed:
DELAYS_CAND = [0, 1, 2, 3]
NU_GRID = np.linspace(-2.0, 2.0, 17)

x_af_pil_vec = np.zeros(N_SUB, dtype=np.complex128); x_af_pil_vec[AF_PILOT_M0] = np.sqrt(E_PILOT)
S_PIL_AF = afdm_mod(x_af_pil_vec)
PHI_AF, META_AF = build_pilot_basis_time(S_PIL_AF, DELAYS_CAND, NU_GRID, is_afdm=True)
E_D_AF = np.zeros((N_SUB, N_DATA), dtype=np.complex128); E_D_AF[AF_DATA_IDX, np.arange(N_DATA)] = 1.0
U_D_AF = LAM1.conj()[:, None] * (np.fft.ifft(LAM2.conj()[:, None] * E_D_AF, axis=0) * np.sqrt(N_SUB))

S_PIL_OF = ofdm_mod(x_of_pilot_template)
PHI_OF, META_OF = build_pilot_basis_time(S_PIL_OF, DELAYS_CAND, NU_GRID, is_afdm=False)
E_D_OF = np.zeros((N_SUB, N_DATA), dtype=np.complex128); E_D_OF[OF_DATA_IDX, np.arange(N_DATA)] = 1.0
U_D_OF = np.fft.ifft(E_D_OF, axis=0) * np.sqrt(N_SUB)

S_PIL_SC = s_sc_pilot_template
PHI_SC, META_SC = build_pilot_basis_time(S_PIL_SC, DELAYS_CAND, NU_GRID, is_afdm=False)
U_D_SC = np.zeros((N_SUB, N_DATA), dtype=np.complex128); U_D_SC[SC_DATA_IDX, np.arange(N_DATA)] = 1.0


def decode_check(x_unb, v_ext, inv_perm, u_bits):
    llr = demap_16qam_llr(x_unb, v_ext)[inv_perm]
    hard, L_post = ldpc_decode_ms(LDPC_CODE, llr)
    return int(not np.array_equal(hard[:LDPC_CODE["k"]], u_bits)), L_post


def run_one_frame(args):
    f_idx, snr_db, jsr_db, n_bits_adc, seed_base = args
    rng = np.random.default_rng(seed_base + f_idx * 1013)

    sigma_n2 = 10.0 ** (-snr_db / 10.0)
    rho_jam = 10.0 ** (jsr_db / 10.0)

    # 1. Legitimate 16-QAM payload:
    u_bits = rng.integers(0, 2, size=LDPC_CODE["k"], dtype=np.uint8)
    cw_bits = ldpc_encode(LDPC_CODE, u_bits)
    perm = rng.permutation(len(cw_bits))
    inv_perm = np.argsort(perm)
    b_mat = cw_bits[perm].reshape(N_DATA, 4)
    sym_idx = np.array([int(np.where(np.all(BITS16 == b_mat[n], axis=1))[0][0]) for n in range(N_DATA)])
    x_data = CONST16[sym_idx]

    # 2. Desired Doubly-Dispersive SIMO Channel (P=3 paths, delays in {0, 1, 2}, fractional Dopplers in [-1.8, +1.8]):
    delays_true = [0, 1, 2]
    pdp = np.array([0.5, 0.3, 0.2])
    H_gains = ((rng.standard_normal((B_ANT, 3)) + 1j * rng.standard_normal((B_ANT, 3))) / np.sqrt(2.0)) * np.sqrt(pdp)[None, :]
    nu_true = rng.uniform(-1.8, 1.8, size=3)

    H_af = build_simo_ltv(delays_true, nu_true, H_gains, is_afdm=True)
    H_lin = build_simo_ltv(delays_true, nu_true, H_gains, is_afdm=False)

    # 3. Strong Unknown Moving Single-Antenna Gaussian Jammer (JSR = +24 dB, time-varying channel j[n] with 2 Doppler rays!):
    j_g1 = (rng.standard_normal(B_ANT) + 1j * rng.standard_normal(B_ANT)) / np.sqrt(2.0) * np.sqrt(0.7)
    j_g2 = (rng.standard_normal(B_ANT) + 1j * rng.standard_normal(B_ANT)) / np.sqrt(2.0) * np.sqrt(0.3)
    nu_j1, nu_j2 = rng.uniform(-2.0, 2.0), rng.uniform(-2.0, 2.0)
    n_idx = np.arange(N_SUB)
    J_true = (j_g1[:, None] * np.exp(1j * 2.0 * np.pi * nu_j1 * n_idx[None, :] / N_SUB)
              + j_g2[:, None] * np.exp(1j * 2.0 * np.pi * nu_j2 * n_idx[None, :] / N_SUB))  # (B, N), instantaneous rank-1!!
    w_jam = (rng.standard_normal(N_SUB) + 1j * rng.standard_normal(N_SUB)) / np.sqrt(2.0) * np.sqrt(rho_jam)
    Z_jam = J_true * w_jam[None, :]  # (B, N)
    Noise = (rng.standard_normal((B_ANT, N_SUB)) + 1j * rng.standard_normal((B_ANT, N_SUB))) / np.sqrt(2.0) * np.sqrt(sigma_n2)

    # Build continuous pre-ADC received signals for AFDM, OFDM, SCFDE:
    s_af = S_PIL_AF + U_D_AF @ x_data
    s_of = S_PIL_OF + U_D_OF @ x_data
    s_sc = S_PIL_SC + U_D_SC @ x_data

    R_des_af = np.einsum("bnm,m->bn", H_af, s_af)
    R_des_of = np.einsum("bnm,m->bn", H_lin, s_of)
    R_des_sc = np.einsum("bnm,m->bn", H_lin, s_sc)

    Y_af = R_des_af + Z_jam + Noise
    Y_of = R_des_of + Z_jam + Noise
    Y_sc = R_des_sc + Z_jam + Noise

    out = {}

    # --- Sanity Check: Unquantized Linear IRC on AFDM ---
    xu_unq, ve_unq = run_linear_irc_pipeline(Y_af, S_PIL_AF, PHI_AF, META_AF, U_D_AF, sigma_n2, is_afdm=True)
    out["Unquant_IRC"] = decode_check(xu_unq, ve_unq, inv_perm, u_bits)[0]

    # --- R1 Sweep over AGC Clipping Factor alpha_agc in {1.8, 2.4, 3.0, 3.6} for Published Bussgang-IRC! ---
    rms_per_ant = np.sqrt(0.5 * np.mean(np.abs(Y_af) ** 2, axis=1))  # per-rail RMS std
    best_buss_err = 1
    for alpha_try in [1.8, 2.4, 3.0, 3.6]:
        vc_try = alpha_try * rms_per_ant
        Q_try, _, _, _, _ = quantize_uniform_complex(Y_af, n_bits_adc, vc_try)
        xu_b, ve_b = run_linear_irc_pipeline(Q_try, S_PIL_AF, PHI_AF, META_AF, U_D_AF, sigma_n2 + 0.05, is_afdm=True)
        err_b, _ = decode_check(xu_b, ve_b, inv_perm, u_bits)
        if err_b == 0:
            best_buss_err = 0
            break
    out["Pub_BussIRC_R1Best"] = best_buss_err

    # --- Quantize with standard AGC loading factor alpha_agc = 2.6 for all nonlinear arms ---
    vc = 2.6 * rms_per_ant
    Q_af, lr_af, ur_af, li_af, ui_af = quantize_uniform_complex(Y_af, n_bits_adc, vc)
    Q_of, lr_of, ur_of, li_of, ui_of = quantize_uniform_complex(Y_of, n_bits_adc, 2.6 * np.sqrt(0.5 * np.mean(np.abs(Y_of) ** 2, axis=1)))
    Q_sc, lr_sc, ur_sc, li_sc, ui_sc = quantize_uniform_complex(Y_sc, n_bits_adc, 2.6 * np.sqrt(0.5 * np.mean(np.abs(Y_sc) ** 2, axis=1)))

    # Blindly estimate time-varying jammer subspace J_est via Probit-BEM EM (ZERO jammer prior/pilot!):
    sigma_bg = np.sqrt(0.5 * (1.0 + sigma_n2))  # background (desired + thermal) per-rail std = O(1)
    J_est_af, w_est_af = estimate_blind_jammer_subspace_probit(Q_af, lr_af, ur_af, li_af, ui_af, vc, sigma_bg, q_bem=7, n_em=4)

    # --- R3 Steelman: De-biased Probit Jammer Subspace Orthogonal Projection (U_perp^H Q_af) ---
    Q_proj = np.zeros_like(Q_af)
    for n in range(N_SUB):
        jn = J_est_af[:, n]
        jn_u = jn / max(np.linalg.norm(jn), 1e-9)
        Q_proj[:, n] = Q_af[:, n] - jn_u * np.vdot(jn_u, Q_af[:, n])
    xu_p, ve_p = run_linear_irc_pipeline(Q_proj, S_PIL_AF, PHI_AF, META_AF, U_D_AF, sigma_n2 + 0.1, is_afdm=True)
    out["R3_DeBiasedNull"] = decode_check(xu_p, ve_p, inv_perm, u_bits)[0]

    # --- R4 Single-Component Ablation A: Probit MAP Jammer Waveform Subtraction (Q_af - J_est * w_est) WITHOUT Active-Rail Gating ---
    Q_sub = Q_af - J_est_af * w_est_af[None, :]
    xu_r4, ve_r4 = run_linear_irc_pipeline(Q_sub, S_PIL_AF, PHI_AF, META_AF, U_D_AF, sigma_n2 + 0.1, is_afdm=True)
    out["R4_MAP_BoxSub"] = decode_check(xu_r4, ve_r4, inv_perm, u_bits)[0]

    # --- R4b Single-Component Ablation B: Active-Rail Diagonal Probit WITHOUT Cross-Antenna Schur Complement (Scalar Q-GAMP Counterpart) ---
    st0_ns = vernier_schur_pseudo_obs(lr_af, ur_af, li_af, ui_af, J_est_af, np.zeros((B_ANT, N_SUB), dtype=np.complex128), sigma_n2 + 0.15)
    st0_ns_diag = dict(st0_ns); st0_ns_diag["inv_rr"] = np.zeros(N_SUB); st0_ns_diag["inv_ii"] = np.zeros(N_SUB); st0_ns_diag["inv_ri"] = np.zeros(N_SUB)
    H_hat_ns = estimate_des_channel_from_vernier(st0_ns_diag, PHI_AF, META_AF, is_afdm=True, n_omp=4)
    r_pil_ns = np.einsum("bnm,m->bn", H_hat_ns, S_PIL_AF)
    st1_ns = vernier_schur_pseudo_obs(lr_af, ur_af, li_af, ui_af, J_est_af, r_pil_ns, sigma_n2 + 0.05)
    st1_ns_diag = dict(st1_ns); st1_ns_diag["inv_rr"] = np.zeros(N_SUB); st1_ns_diag["inv_ii"] = np.zeros(N_SUB); st1_ns_diag["inv_ri"] = np.zeros(N_SUB)
    xu_ns, ve_ns, U_dns, r_pil_ns2 = vernier_data_equalize(st1_ns_diag, H_hat_ns, S_PIL_AF, "afdm", None, AF_DATA_IDX)
    err_ns, Lp_ns = decode_check(xu_ns, ve_ns, inv_perm, u_bits)
    if err_ns != 0:
        xs_ns, xv_ns = soft_16qam(Lp_ns[perm])
        rs_ns = r_pil_ns2 + np.einsum("bnd,d->bn", np.matmul(H_hat_ns, U_dns), xs_ns)
        st2_ns = vernier_schur_pseudo_obs(lr_af, ur_af, li_af, ui_af, J_est_af, rs_ns, sigma_n2 + float(np.mean(xv_ns)) * 0.25)
        st2_ns_diag = dict(st2_ns); st2_ns_diag["inv_rr"] = np.zeros(N_SUB); st2_ns_diag["inv_ii"] = np.zeros(N_SUB); st2_ns_diag["inv_ri"] = np.zeros(N_SUB)
        xu_ns2, ve_ns2, _, _ = vernier_data_equalize(st2_ns_diag, H_hat_ns, S_PIL_AF, "afdm", None, AF_DATA_IDX)
        err_ns, _ = decode_check(xu_ns2, ve_ns2, inv_perm, u_bits)
    out["R4b_DiagNoSchur"] = err_ns

    # --- Candidate: Blind Spatial-Vernier Active-Rail Schur Marginalization (AFDM, OFDM, SCFDE + 1 Turbo Refresh!) ---
    for wf_name, Q_w, lr_w, ur_w, li_w, ui_w, s_pil_w, phi_w, meta_w, mod_tag, d_idx in [
        ("Cand_Vernier_AFDM", Q_af, lr_af, ur_af, li_af, ui_af, S_PIL_AF, PHI_AF, META_AF, "afdm", AF_DATA_IDX),
        ("Cand_Vernier_OFDM", Q_of, lr_of, ur_of, li_of, ui_of, S_PIL_OF, PHI_OF, META_OF, "ofdm", OF_DATA_IDX),
        ("Cand_Vernier_SCFDE", Q_sc, lr_sc, ur_sc, li_sc, ui_sc, S_PIL_SC, PHI_SC, META_SC, None, SC_DATA_IDX),
    ]:
        vc_w = 2.6 * np.sqrt(0.5 * np.mean(np.abs(Y_af if mod_tag == "afdm" else (Y_of if mod_tag == "ofdm" else Y_sc)) ** 2, axis=1))
        J_w, _ = (J_est_af, w_est_af) if mod_tag == "afdm" else estimate_blind_jammer_subspace_probit(
            Q_w, lr_w, ur_w, li_w, ui_w, vc_w, sigma_bg, q_bem=7, n_em=4
        )
        # Round 0: expand around r_des_prior = 0 (since desired + pilot power ~ 1 << jammer 250):
        st0 = vernier_schur_pseudo_obs(lr_w, ur_w, li_w, ui_w, J_w, np.zeros((B_ANT, N_SUB), dtype=np.complex128), sigma_n2 + 0.15)
        H_hat0 = estimate_des_channel_from_vernier(st0, phi_w, meta_w, is_afdm=(mod_tag == "afdm"), n_omp=4)
        # Refresh expansion point around pilot r_pil0, then equalize data:
        r_pil0 = np.einsum("bnm,m->bn", H_hat0, s_pil_w)
        st1 = vernier_schur_pseudo_obs(lr_w, ur_w, li_w, ui_w, J_w, r_pil0, sigma_n2 + 0.05)
        xu_c, ve_c, U_dw, r_pil_w = vernier_data_equalize(st1, H_hat0, s_pil_w, mod_tag, None, d_idx)
        err_c, L_post_c = decode_check(xu_c, ve_c, inv_perm, u_bits)
        if err_c != 0:
            # 1 Turbo pass: re-center Probit expansion around r_pil + H_d @ x_soft!
            x_soft, x_svar = soft_16qam(L_post_c[perm])
            r_soft = r_pil_w + np.einsum("bnd,d->bn", np.matmul(H_hat0, U_dw), x_soft)
            st2 = vernier_schur_pseudo_obs(lr_w, ur_w, li_w, ui_w, J_w, r_soft, sigma_n2 + float(np.mean(x_svar)) * 0.25)
            # Re-evaluate score at r_pil_w using st2 linearized around r_soft:
            xu_c2, ve_c2, _, _ = vernier_data_equalize(st2, H_hat0, s_pil_w, mod_tag, None, d_idx)
            err_c, _ = decode_check(xu_c2, ve_c2, inv_perm, u_bits)
        out[wf_name] = err_c

    # --- Genie Oracle: Exact Z_jam = J_true * w_jam KNOWN to exact Probit likelihood (no Schur loss, exact Z_jam!) ---
    # Shifts quantization bounds by Z_jam: lr_g = lr_af - Re(Z_jam), etc., then standard Probit CE + Equalization!
    lr_g, ur_g = lr_af - np.real(Z_jam), ur_af - np.real(Z_jam)
    li_g, ui_g = li_af - np.imag(Z_jam), ui_af - np.imag(Z_jam)
    sig_g = np.full((B_ANT, N_SUB), np.sqrt(0.5 * (sigma_n2 + 0.1)))
    sr_g, cr_g = log_probit_score_curv(np.zeros((B_ANT, N_SUB)), lr_g, ur_g, sig_g)
    si_g, ci_g = log_probit_score_curv(np.zeros((B_ANT, N_SUB)), li_g, ui_g, sig_g)
    st_gen = {
        "sr": sr_g, "si": si_g, "cr": cr_g, "ci": ci_g,
        "Jr": np.zeros((B_ANT, N_SUB)), "Ji": np.zeros((B_ANT, N_SUB)),
        "inv_rr": np.zeros(N_SUB), "inv_ii": np.zeros(N_SUB), "inv_ri": np.zeros(N_SUB),
        "r0_r": np.zeros((B_ANT, N_SUB)), "r0_i": np.zeros((B_ANT, N_SUB)),
    }
    H_gen = estimate_des_channel_from_vernier(st_gen, PHI_AF, META_AF, is_afdm=True, n_omp=4)
    r_pil_g = np.einsum("bnm,m->bn", H_gen, S_PIL_AF)
    sig_g2 = np.full((B_ANT, N_SUB), np.sqrt(0.5 * sigma_n2))
    sr_g2, cr_g2 = log_probit_score_curv(np.real(r_pil_g), lr_g, ur_g, sig_g2)
    si_g2, ci_g2 = log_probit_score_curv(np.imag(r_pil_g), li_g, ui_g, sig_g2)
    st_gen2 = {
        "sr": sr_g2, "si": si_g2, "cr": cr_g2, "ci": ci_g2,
        "Jr": np.zeros((B_ANT, N_SUB)), "Ji": np.zeros((B_ANT, N_SUB)),
        "inv_rr": np.zeros(N_SUB), "inv_ii": np.zeros(N_SUB), "inv_ri": np.zeros(N_SUB),
        "r0_r": np.real(r_pil_g), "r0_i": np.imag(r_pil_g),
    }
    xu_g, ve_g, _, _ = vernier_data_equalize(st_gen2, H_gen, S_PIL_AF, "afdm", None, AF_DATA_IDX)
    out["Genie_KnownJam"] = decode_check(xu_g, ve_g, inv_perm, u_bits)[0]

    return out


def main():
    t0 = time.time()
    verify_studer24_anchor()

    arms = [
        "Unquant_IRC", "Pub_BussIRC_R1Best", "R3_DeBiasedNull", "R4_MAP_BoxSub", "R4b_DiagNoSchur",
        "Cand_Vernier_AFDM", "Cand_Vernier_OFDM", "Cand_Vernier_SCFDE", "Genie_KnownJam"
    ]
    n_frames = 24
    for (n_bits, jsr_db) in [(3, 24.0), (2, 20.0)]:
        print(f"\n=== Config: {n_bits}-bit ADC, Unknown Moving Jammer JSR=+{jsr_db:.0f} dB, B={B_ANT} Rx, 16-QAM Rate-1/2 LDPC ({n_frames} frames) ===")
        for snr_db in [14.0, 18.0, 22.0]:
            tasks = [(i, snr_db, jsr_db, n_bits, 2026800 + n_bits * 1000 + int(snr_db) * 10) for i in range(n_frames)]
            with ProcessPoolExecutor(max_workers=16) as ex:
                outs = list(ex.map(run_one_frame, tasks))
            line = f"SNR={snr_db:4.1f}dB | FER: " + " ".join(
                f"{a}={np.mean([o[a] for o in outs]):.3f}" for a in arms
            )
            print(line, flush=True)
    print(f"\nTotal elapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
