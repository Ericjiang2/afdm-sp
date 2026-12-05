#!/usr/bin/env python3
"""Diagnose why Orac had FER=0.28 in d2d: CPP non-periodicity of Tx PN vs LLR scaling vs PA init."""
import numpy as np
from d2d_ldpc_soft_steelman import make_ldpc, ldpc_encode, ldpc_decode_nms

rng = np.random.default_rng(20261211)
N = 256; L_cpp = 6; n_idx = np.arange(N); fs = 30e3 * N
delays = np.array([0, 1, 2, 3, 4]); P = len(delays)
pdp = np.exp(-0.3 * delays); pdp /= pdp.sum()
c1 = 5.0 / (2 * N); c2 = 1.0 / (2 * N)
F = np.fft.fft(np.eye(N), norm="ortho")
A = np.diag(np.exp(-1j * 2 * np.pi * c2 * n_idx**2)) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * n_idx**2))
AH = A.conj().T
mask_g = np.zeros(N, dtype=bool); mask_g[:31] = True; mask_g[N-30:] = True
data_pos = np.where(~mask_g)[0]; Nd = len(data_pos)
Ep = 1.5 * (N - Nd); dscale = np.sqrt((N - Ep) / Nd)

pam_vals = np.array([-7, -5, -3, -1, 1, 3, 5, 7], dtype=float)
gray8 = np.array([[0,0,0],[0,0,1],[0,1,1],[0,1,0],[1,1,0],[1,1,1],[1,0,1],[1,0,0]], dtype=int)
g64 = np.zeros(64, dtype=complex); bits64 = np.zeros((64, 6), dtype=int)
for i in range(8):
    for q in range(8):
        idx = 8*i + q
        g64[idx] = (pam_vals[i] + 1j * pam_vals[q]) / np.sqrt(42.0)
        bits64[idx, :3] = gray8[i]; bits64[idx, 3:] = gray8[q]

def demap_llr(xh, eff_var):
    d2 = np.abs(xh[:, None] - g64[None, :])**2 / max(eff_var, 1e-5)
    llrs = np.zeros((len(xh), 6), dtype=float)
    for b in range(6):
        m0 = (bits64[:, b] == 0)
        llrs[:, b] = np.clip(-np.min(d2[:, m0], axis=1) + np.min(d2[:, ~m0], axis=1), -25.0, 25.0)
    return llrs.ravel()

def soft_symbols_from_llr(post_llr):
    L = post_llr.reshape(-1, 6)
    p1 = 1.0 / (1.0 + np.exp(np.clip(L, -25.0, 25.0))); p0 = 1.0 - p1
    log_ps = np.log(np.maximum(p0, 1e-12)) @ (1 - bits64.T) + np.log(np.maximum(p1, 1e-12)) @ bits64.T
    log_ps -= np.max(log_ps, axis=1, keepdims=True)
    ps = np.exp(log_ps); ps /= np.sum(ps, axis=1, keepdims=True)
    return ps @ g64

def pa_rapp(s, ibo_db):
    k = 10.0 ** (-ibo_db / 20.0); u = k * s; r = np.abs(u)
    return ((1.0 / (1.0 + r**4)**0.25) * np.exp(1j * 0.2 * (r**2) / (1.0 + r**2)) * u) / k

def buss_c(ibo_db):
    k = 10.0 ** (-ibo_db / 20.0); u = np.linspace(1e-6, 25.0, 15000); du = u[1] - u[0]
    pdf = np.exp(-u); r = k * np.sqrt(u); gv = r / (1 + r**4)**0.25; ph = 0.2 * (r**2) / (1 + r**2)
    B = (1 / k) * np.sum(pdf * gv * np.exp(1j * ph) * np.sqrt(u)) * du
    se = (1 / k**2) * np.sum(pdf * gv**2) * du - np.abs(B)**2
    return B, se

B3, se3 = buss_c(3.0)
H_ldpc, A_gf2, k_bits, _, chk_cols = make_ldpc(Nd * 6, rate=2/3, wc=3, seed=2026)
sig_w = np.sqrt(2 * np.pi * 3500.0 / fs)
n_pre = np.arange(-L_cpp, 0)
cpp_ph = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_pre))

def prepend_cpp(s_body):
    return np.concatenate([s_body[N - L_cpp:] * cpp_ph, s_body])

def apply_phys_chan(z_full, nu, h):
    out = np.zeros(N, dtype=complex)
    for l, v, g in zip(delays, nu, h):
        out += g * np.exp(1j * 2 * np.pi * v * n_idx / N) * z_full[L_cpp + n_idx - l]
    return out

def build_H_exact_causal(phi_full, nu, h):
    # Exact N x N linear operator mapping s_body -> apply_phys_chan(exp(j phi_full) * prepend_cpp(s_body))
    H_op = np.zeros((N, N), dtype=complex)
    for l, v, g in zip(delays, nu, h):
        idx_body = (n_idx - l) % N
        ph_true = phi_full[L_cpp + n_idx - l]
        cpp = np.where(n_idx < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l))), 1.0)
        H_op[n_idx, idx_body] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N) * np.exp(1j * ph_true)
    return H_op

def build_H_circ_approx(phi_body, nu, h):
    H_op = np.zeros((N, N), dtype=complex)
    for l, v, g in zip(delays, nu, h):
        idx_body = (n_idx - l) % N
        ph_circ = phi_body[idx_body]
        cpp = np.where(n_idx < l, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l))), 1.0)
        H_op[n_idx, idx_body] += g * cpp * np.exp(1j * 2 * np.pi * v * n_idx / N) * np.exp(1j * ph_circ)
    return H_op

snr_db = 31.0; sigma2 = 10.0**(-snr_db/10.0)
f_circ, f_exact_1, f_exact_dar, f_genie_dar = 0, 0, 0, 0
for _ in range(40):
    h = (rng.standard_normal(P)+1j*rng.standard_normal(P))/np.sqrt(2)*np.sqrt(pdp); h/=np.linalg.norm(h)
    nu = 1.0 * np.cos(rng.uniform(0, 2*np.pi, P))
    msg = rng.integers(0, 2, size=k_bits, dtype=np.uint8)
    cw = ldpc_encode(msg, A_gf2); cw_mat = cw.reshape(Nd, 6)
    si = np.zeros(Nd, dtype=int)
    for idx_s in range(64):
        si[np.all(cw_mat == bits64[idx_s], axis=1)] = idx_s
    x = np.zeros(N, dtype=complex); x[0] = np.sqrt(Ep); x[data_pos] = dscale * g64[si]
    s = AH @ x; s_full = prepend_cpp(s)
    phi_full = np.cumsum(rng.normal(0, sig_w, L_cpp + N)); phi_body = phi_full[L_cpp:]
    w_n = (rng.standard_normal(N)+1j*rng.standard_normal(N))*np.sqrt(sigma2/2)
    r = apply_phys_chan(np.exp(1j*phi_full)*pa_rapp(s_full, 3.0), nu, h) + w_n

    # A: Circ approx + DAR (what d2d called Orac!)
    Hc = build_H_circ_approx(phi_body, nu, h) @ AH; Hdc = dscale*B3*Hc[:, data_pos]
    xh = np.linalg.solve(Hdc.conj().T@Hdc+(se3+sigma2)*np.eye(Nd), Hdc.conj().T@(r-B3*Hc[:,0]*np.sqrt(Ep)))
    b, post, ok = ldpc_decode_nms(demap_llr(xh, (se3+sigma2)/(dscale**2*np.abs(B3)**2)), H_ldpc, chk_cols)
    for _ in range(3):
        if ok: break
        mu = soft_symbols_from_llr(post)
        xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu
        sr_full = prepend_cpp(AH @ xr)
        ro = r - apply_phys_chan(np.exp(1j*phi_full)*(pa_rapp(sr_full,3.0)-B3*sr_full), nu, h)
        xh = np.linalg.solve(Hdc.conj().T@Hdc+sigma2*np.eye(Nd), Hdc.conj().T@(ro-B3*Hc[:,0]*np.sqrt(Ep)))
        b, post, ok = ldpc_decode_nms(demap_llr(xh, sigma2/(dscale**2*np.abs(B3)**2)), H_ldpc, chk_cols)
    f_circ += int(np.any(b[:k_bits] != msg))

    # B: Exact causal operator (no DAR)
    He = build_H_exact_causal(phi_full, nu, h) @ AH; Hde = dscale*B3*He[:, data_pos]
    xh_e = np.linalg.solve(Hde.conj().T@Hde+(se3+sigma2)*np.eye(Nd), Hde.conj().T@(r-B3*He[:,0]*np.sqrt(Ep)))
    b_e1, post_e, ok_e = ldpc_decode_nms(demap_llr(xh_e, (se3+sigma2)/(dscale**2*np.abs(B3)**2)), H_ldpc, chk_cols)
    f_exact_1 += int(np.any(b_e1[:k_bits] != msg))

    # C: Exact causal operator + soft DAR
    for _ in range(3):
        if ok_e: break
        mu = soft_symbols_from_llr(post_e)
        xr = np.zeros(N,dtype=complex); xr[0]=np.sqrt(Ep); xr[data_pos]=dscale*mu
        sr_full = prepend_cpp(AH @ xr)
        ro = r - apply_phys_chan(np.exp(1j*phi_full)*(pa_rapp(sr_full,3.0)-B3*sr_full), nu, h)
        xh_e = np.linalg.solve(Hde.conj().T@Hde+sigma2*np.eye(Nd), Hde.conj().T@(ro-B3*He[:,0]*np.sqrt(Ep)))
        b_e1, post_e, ok_e = ldpc_decode_nms(demap_llr(xh_e, sigma2/(dscale**2*np.abs(B3)**2)), H_ldpc, chk_cols)
    f_exact_dar += int(np.any(b_e1[:k_bits] != msg))

    # D: Genie PA subtraction + Exact causal operator
    ro_g = r - apply_phys_chan(np.exp(1j*phi_full)*(pa_rapp(s_full,3.0)-B3*s_full), nu, h)
    xh_g = np.linalg.solve(Hde.conj().T@Hde+sigma2*np.eye(Nd), Hde.conj().T@(ro_g-B3*He[:,0]*np.sqrt(Ep)))
    b_g, _, _ = ldpc_decode_nms(demap_llr(xh_g, sigma2/(dscale**2*np.abs(B3)**2)), H_ldpc, chk_cols)
    f_genie_dar += int(np.any(b_g[:k_bits] != msg))

print(f"SNR=31dB (40 frames) | Circ+DAR={f_circ/40:.3f} Exact_noDAR={f_exact_1/40:.3f} Exact+SoftDAR={f_exact_dar/40:.3f} Exact+GenieDAR={f_genie_dar/40:.3f}")
