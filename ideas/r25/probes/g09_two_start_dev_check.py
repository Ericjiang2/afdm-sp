#!/usr/bin/env python3
"""
Round 25 Pre-Search Check (<=15 min) for runner g:
Measure 2-start Ours vs 2-start Steel_RiemLBFGS_neg_rot ONLY on dev seeds 1000..1009,
using the exact timing discipline of ideas/r22/l2_I-20261205-g09.py (taskset single physical
core, OMP/OPENBLAS/MKL/NUMEXPR/VECLIB=1, independent verifier outside timer).

Does NOT touch holdout seeds (2000..2049, 3000+) and does NOT modify g09 card or script.
Tests all three honest interpretations of giving Steel_RiemLBFGS_neg_rot 2 starts:
  1. Steel_neg_rot_1start_ref: original 1-start baseline (reference)
  2. Steel_neg_rot_2start_seq_fallback: sequential restart ONLY if start 1 fails to hit S_thresh
     (toughest stopping-event steelman: zero extra cost when start 1 already hits!)
  3. Steel_neg_rot_2start_interleaved: round-robin 1-iter interleaving of both starts, stopping
     as soon as either start hits S_thresh (fair parallel/interleaved early-stop)
  4. Steel_neg_rot_2start_both: runs both starts (sharing ExactCompactifiedMiLACSolver setup,
     matching Ours running both starts) and delivers best valid B
"""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import argparse
import json
import math
import platform
import sys
import time
from pathlib import Path
import numpy as np

# Import frozen functions directly from ideas/r22/l2_I-20261205-g09.py
SCRIPT_DIR = Path(__file__).resolve().parent
R22_DIR = SCRIPT_DIR.parent.parent / "r22"
if not (R22_DIR / "l2_I-20261205-g09.py").exists():
    # Remote standalone directory fallback
    R22_DIR = SCRIPT_DIR
sys.path.insert(0, str(R22_DIR))

import importlib.util
spec = importlib.util.spec_from_file_location("g09_mod", str(R22_DIR / "l2_I-20261205-g09.py"))
g09 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g09)


def _init_X_matrix(m, init_X):
    if init_X == "j_eye":
        return 1j * np.eye(m, dtype=np.complex128)
    elif init_X == "neg_eye":
        return -np.eye(m, dtype=np.complex128)
    elif init_X == "neg_rot":
        return -np.exp(1j * 0.1) * np.eye(m, dtype=np.complex128)
    return np.eye(m, dtype=np.complex128)


def _run_one_riem_traj_on_solver(solver, phi_init, X_init, S_thresh, deadline, t0, mem=5, Y0=1.0, max_it=5000):
    """Exact replica of run_steel_riem_lbfgs trajectory on an already-constructed solver."""
    K, m = solver.K, solver.m
    phi = phi_init.copy()
    X = X_init.copy()

    def eval_fg(ph, Xm):
        x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq = solver._build_LI_blocks(ph)
        if m > 0:
            G = solver.G0 + (solver.U2H * s_O[None, :]) @ solver.U2C
            G = 0.5 * (G + G.T)
            term_OO_2 = 2.0 * float(np.sum(G * Xm.conj()).real)
            diag_ThOO_2 = np.sum((solver.U2 @ Xm) * solver.U2, axis=1)
        else:
            G = solver.G0
            term_OO_2 = 0.0
            diag_ThOO_2 = np.zeros(solver.N, dtype=np.complex128)
        u1T_L_u1_diag = solver.U1T_L0_U1_diag + (s_O @ solver.U1_sq)
        S_val = (2.0 * (float(np.trace(L_II)) + solver.tr_L_OO_const + float(np.sum(s_O)))
                 + 2.0 * float(np.sum(Th_II.real * L_II)) + 4.0 * float(np.sum(solver.FT.real * L_IO))
                 + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) + term_OO_2
                 - sum_dI_sq) / (4.0 * Y0**2)
        W_II = 2.0 * (solver.eyeK + Th_II.real)
        W_OO_diag = 2.0 + 2.0 * ((solver.U1_sq @ x22) + diag_ThOO_2).real
        W_IO = 2.0 * solver.FT.real
        wI_diag = np.diag(W_II)
        a_I_gnd = wI_diag - 2.0 * dI_I
        a_II = (wI_diag[:, None] + wI_diag[None, :] - 2.0 * W_II) - 2.0 * D_I_II
        np.fill_diagonal(a_II, 0.0)
        a_IO = (wI_diag[:, None] + W_OO_diag[None, :] - 2.0 * W_IO) - 2.0 * D_I_IO
        La_II = np.diag(a_I_gnd + np.sum(a_II, axis=1) + np.sum(a_IO, axis=1)) - a_II
        G_ThII = L_II + (IpTh_II @ La_II - solver.FT @ a_IO.T)
        c_II = (solver.VH @ G_ThII.conj().T @ solver.VC).diagonal()
        g_phi = (2.0 * (1j * x11 * c_II).real + 2.0 * (-1j * x22 * u1T_L_u1_diag).real) / (4.0 * Y0**2)
        G_X = G / (2.0 * Y0**2)
        rgrad_X = 0.5 * (G_X - Xm @ G_X.conj().T @ Xm) if m > 0 else G_X
        return float(S_val), g_phi, rgrad_X

    def inner(p1, X1, p2, X2):
        return float(np.dot(p1, p2) + (np.sum(X1.conj() * X2).real if m > 0 else 0.0))

    def proj(Xm, Z):
        return 0.5 * (Z - Xm @ Z.conj().T @ Xm) if m > 0 else Z

    def attempt_deliver(ph, Xm, S_est):
        Th = solver.build_Theta(ph, Xm)
        try:
            B_c, im_err = g09.Theta_to_B(Th, Y0=Y0)
            if np.all(np.isfinite(B_c)) and im_err < 1e-9 and float(np.max(np.abs(B_c))) < 1e6:
                return B_c
        except np.linalg.LinAlgError:
            pass
        cap = S_thresh if S_thresh is not None else S_est * 1.01
        B_c, ok_p = g09.laurent_pole_extract(solver, ph, Xm, S_est, cap)
        return B_c if ok_p else None

    S_cur, gp, gX = eval_fg(phi, X)
    s_h, y_h, r_h = [], [], []
    timed_out = False
    B_delivered = None
    it_done = 0

    for it in range(1, max_it + 1):
        if S_thresh is not None and S_cur <= S_thresh:
            B_try = attempt_deliver(phi, X, S_cur)
            if B_try is not None:
                B_delivered = B_try
                return dict(hit_internal=True, timed_out=False, B=B_delivered, S_cur=S_cur, iters=it_done)
        if time.perf_counter() >= deadline:
            timed_out = True
            break
        it_done = it
        gn2 = inner(gp, gX, gp, gX)
        if math.sqrt(max(gn2, 0.0)) < 1e-7:
            break
        qp, qX = gp.copy(), gX.copy()
        als = []
        for (sp, sX), (yp, yX), rh in zip(reversed(s_h), reversed(y_h), reversed(r_h)):
            a = rh * inner(sp, sX, qp, qX)
            als.append(a)
            qp -= a * yp
            qX -= a * yX
        if s_h:
            (sp, sX), (yp, yX) = s_h[-1], y_h[-1]
            gam = inner(sp, sX, yp, yX) / max(inner(yp, yX, yp, yX), 1e-30)
            rp, rX = gam * qp, gam * qX
        else:
            rp, rX = qp, qX
        for (sp, sX), (yp, yX), rh, a in zip(s_h, y_h, r_h, reversed(als)):
            b_val = rh * inner(yp, yX, rp, rX)
            rp += (a - b_val) * sp
            rX += (a - b_val) * sX
        dp, dX = -rp, -proj(X, rX)
        slope = inner(gp, gX, dp, dX)
        if slope >= 0:
            dp, dX = -gp, -gX
            slope = -gn2

        step = 1.0
        acc = False
        for _ in range(30):
            if time.perf_counter() >= deadline:
                timed_out = True
                break
            pn = phi + step * dp
            Xn = g09.sym_unitary_polar_retract(X + step * dX)
            Sn, gpn, gXn = eval_fg(pn, Xn)
            if Sn <= S_cur + 1e-4 * step * slope:
                acc = True
                break
            step *= 0.5
        if timed_out:
            break
        if not acc:
            if s_h:
                s_h.clear(); y_h.clear(); r_h.clear()
                continue
            break

        new_s, new_y, new_r = [], [], []
        for (ap, aX), (bp, bX) in zip(s_h, y_h):
            t_sX = proj(Xn, aX)
            t_yX = proj(Xn, bX)
            ip = inner(ap, t_sX, bp, t_yX)
            if ip > 1e-12 * math.sqrt(max(inner(ap, t_sX, ap, t_sX) * inner(bp, t_yX, bp, t_yX), 0.0)):
                new_s.append((ap, t_sX)); new_y.append((bp, t_yX)); new_r.append(1.0 / ip)
        sp, sX = step * dp, proj(Xn, step * dX)
        yp, yX = gpn - gp, gXn - proj(Xn, gX)
        sy = inner(sp, sX, yp, yX)
        if sy > 1e-12 * math.sqrt(max(inner(sp, sX, sp, sX) * inner(yp, yX, yp, yX), 0.0)):
            new_s.append((sp, sX)); new_y.append((yp, yX)); new_r.append(1.0 / sy)
        if len(new_s) > mem:
            new_s = new_s[-mem:]; new_y = new_y[-mem:]; new_r = new_r[-mem:]
        s_h, y_h, r_h = new_s, new_y, new_r
        phi, X, S_cur, gp, gX = pn, Xn, Sn, gpn, gXn

    B_fallback = attempt_deliver(phi, X, S_cur)
    return dict(hit_internal=False, timed_out=timed_out, B=B_fallback, S_cur=S_cur, iters=it_done)


def run_steel_riem_2start(F_star, S_thresh, T_max=1.5, mem=5, mode="seq_fallback", Y0=1.0):
    """
    2-start Steel_RiemLBFGS_neg_rot with identical two phi starts as Ours:
      starts_phi = [np.linspace(0.37, 1.13, K), np.linspace(-1.21, -0.43, K)]
      init_X = -exp(j*0.1)*I (and also supports pairing neg_rot + j_eye in mode='both_mixed')
    Modes:
      - 'seq_fallback': run start 1; ONLY if start 1 fails to hit S_thresh, run start 2.
      - 'both_phi': run BOTH phi starts unconditionally (sharing solver setup, matching Ours(n_starts=2))
                    each stopping at S_thresh, and deliver the lower-S valid B.
      - 'both_mixed_X': run BOTH X starts (neg_rot and j_eye) unconditionally, sharing solver setup.
    """
    t0 = time.perf_counter()
    deadline = t0 + T_max
    solver = g09.ExactCompactifiedMiLACSolver(F_star, Y0=Y0)
    K, m = solver.K, solver.m
    starts_phi = [np.linspace(0.37, 1.13, K), np.linspace(-1.21, -0.43, K)]
    X_nr = _init_X_matrix(m, "neg_rot")

    if mode == "seq_fallback":
        r1 = _run_one_riem_traj_on_solver(solver, starts_phi[0], X_nr, S_thresh, deadline, t0, mem=mem, Y0=Y0)
        if r1["hit_internal"]:
            raw_el = time.perf_counter() - t0
            B_del = r1["B"]
            it_tot = r1["iters"]
        else:
            r2 = _run_one_riem_traj_on_solver(solver, starts_phi[1], X_nr, S_thresh, deadline, t0, mem=mem, Y0=Y0)
            raw_el = time.perf_counter() - t0
            it_tot = r1["iters"] + r2["iters"]
            if r2["hit_internal"] or (r2["B"] is not None and (r1["B"] is None or r2["S_cur"] < r1["S_cur"])):
                B_del = r2["B"]
            else:
                B_del = r1["B"]
    elif mode == "both_phi":
        r1 = _run_one_riem_traj_on_solver(solver, starts_phi[0], X_nr, S_thresh, deadline, t0, mem=mem, Y0=Y0)
        r2 = _run_one_riem_traj_on_solver(solver, starts_phi[1], X_nr, S_thresh, deadline, t0, mem=mem, Y0=Y0)
        raw_el = time.perf_counter() - t0
        it_tot = r1["iters"] + r2["iters"]
        cands = [r for r in (r1, r2) if r["B"] is not None]
        B_del = min(cands, key=lambda r: r["S_cur"])["B"] if cands else None
    elif mode == "both_mixed_X":
        X_je = _init_X_matrix(m, "j_eye")
        r1 = _run_one_riem_traj_on_solver(solver, starts_phi[0], X_nr, S_thresh, deadline, t0, mem=mem, Y0=Y0)
        r2 = _run_one_riem_traj_on_solver(solver, starts_phi[1], X_je, S_thresh, deadline, t0, mem=mem, Y0=Y0)
        raw_el = time.perf_counter() - t0
        it_tot = r1["iters"] + r2["iters"]
        cands = [r for r in (r1, r2) if r["B"] is not None]
        B_del = min(cands, key=lambda r: r["S_cur"])["B"] if cands else None
    else:
        raise ValueError(mode)

    ver = g09.verify_delivery_eq14(B_del, F_star, Y0=Y0)
    hit = bool((raw_el <= T_max) and ver["valid"] and ver["S_eq14"] <= S_thresh and ver["rel_err"] <= 1e-12)
    return dict(
        raw_elapsed_s=float(raw_el),
        elapsed_s=float(raw_el if hit else T_max),
        hit=hit,
        iters=int(it_tot),
        S_eq14=ver["S_eq14"],
        rel_err=ver["rel_err"],
    )


def run_steel_riem_2start_interleaved(F_star, S_thresh, T_max=1.5, mem=5, Y0=1.0, max_it=5000):
    """
    Round-robin interleaved 2-start Steel_RiemLBFGS_neg_rot:
    Advances start 0 (phi_0, neg_rot) and start 1 (phi_1, neg_rot) by 1 iteration per round,
    stopping immediately when EITHER start hits S <= S_thresh.
    """
    t0 = time.perf_counter()
    deadline = t0 + T_max
    solver = g09.ExactCompactifiedMiLACSolver(F_star, Y0=Y0)
    K, m = solver.K, solver.m

    def eval_fg(ph, Xm):
        x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq = solver._build_LI_blocks(ph)
        if m > 0:
            G = solver.G0 + (solver.U2H * s_O[None, :]) @ solver.U2C
            G = 0.5 * (G + G.T)
            term_OO_2 = 2.0 * float(np.sum(G * Xm.conj()).real)
            diag_ThOO_2 = np.sum((solver.U2 @ Xm) * solver.U2, axis=1)
        else:
            G = solver.G0; term_OO_2 = 0.0; diag_ThOO_2 = np.zeros(solver.N, dtype=np.complex128)
        u1T_L_u1_diag = solver.U1T_L0_U1_diag + (s_O @ solver.U1_sq)
        S_val = (2.0 * (float(np.trace(L_II)) + solver.tr_L_OO_const + float(np.sum(s_O)))
                 + 2.0 * float(np.sum(Th_II.real * L_II)) + 4.0 * float(np.sum(solver.FT.real * L_IO))
                 + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) + term_OO_2
                 - sum_dI_sq) / (4.0 * Y0**2)
        W_II = 2.0 * (solver.eyeK + Th_II.real)
        W_OO_diag = 2.0 + 2.0 * ((solver.U1_sq @ x22) + diag_ThOO_2).real
        W_IO = 2.0 * solver.FT.real
        wI_diag = np.diag(W_II)
        a_I_gnd = wI_diag - 2.0 * dI_I
        a_II = (wI_diag[:, None] + wI_diag[None, :] - 2.0 * W_II) - 2.0 * D_I_II
        np.fill_diagonal(a_II, 0.0)
        a_IO = (wI_diag[:, None] + W_OO_diag[None, :] - 2.0 * W_IO) - 2.0 * D_I_IO
        La_II = np.diag(a_I_gnd + np.sum(a_II, axis=1) + np.sum(a_IO, axis=1)) - a_II
        G_ThII = L_II + (IpTh_II @ La_II - solver.FT @ a_IO.T)
        c_II = (solver.VH @ G_ThII.conj().T @ solver.VC).diagonal()
        g_phi = (2.0 * (1j * x11 * c_II).real + 2.0 * (-1j * x22 * u1T_L_u1_diag).real) / (4.0 * Y0**2)
        G_X = G / (2.0 * Y0**2)
        rgrad_X = 0.5 * (G_X - Xm @ G_X.conj().T @ Xm) if m > 0 else G_X
        return float(S_val), g_phi, rgrad_X

    def inner(p1, X1, p2, X2):
        return float(np.dot(p1, p2) + (np.sum(X1.conj() * X2).real if m > 0 else 0.0))

    def proj(Xm, Z):
        return 0.5 * (Z - Xm @ Z.conj().T @ Xm) if m > 0 else Z

    def attempt_deliver(ph, Xm, S_est):
        Th = solver.build_Theta(ph, Xm)
        try:
            B_c, im_err = g09.Theta_to_B(Th, Y0=Y0)
            if np.all(np.isfinite(B_c)) and im_err < 1e-9 and float(np.max(np.abs(B_c))) < 1e6:
                return B_c
        except np.linalg.LinAlgError:
            pass
        B_c, ok_p = g09.laurent_pole_extract(solver, ph, Xm, S_est, S_thresh)
        return B_c if ok_p else None

    starts_phi = [np.linspace(0.37, 1.13, K), np.linspace(-1.21, -0.43, K)]
    states = []
    for p0 in starts_phi:
        X0 = _init_X_matrix(m, "neg_rot")
        Sc, gp, gX = eval_fg(p0, X0)
        states.append(dict(phi=p0.copy(), X=X0, S_cur=Sc, gp=gp, gX=gX, s_h=[], y_h=[], r_h=[], active=True))

    B_del = None
    it_tot = 0
    for _ in range(max_it):
        if not any(st["active"] for st in states):
            break
        for st in states:
            if not st["active"]:
                continue
            if st["S_cur"] <= S_thresh:
                Bt = attempt_deliver(st["phi"], st["X"], st["S_cur"])
                if Bt is not None:
                    B_del = Bt
                    break
            if time.perf_counter() >= deadline:
                st["active"] = False
                break
            it_tot += 1
            gn2 = inner(st["gp"], st["gX"], st["gp"], st["gX"])
            if math.sqrt(max(gn2, 0.0)) < 1e-7:
                st["active"] = False
                continue
            qp, qX = st["gp"].copy(), st["gX"].copy()
            als = []
            for (sp, sX), (yp, yX), rh in zip(reversed(st["s_h"]), reversed(st["y_h"]), reversed(st["r_h"])):
                a = rh * inner(sp, sX, qp, qX)
                als.append(a); qp -= a * yp; qX -= a * yX
            if st["s_h"]:
                (sp, sX), (yp, yX) = st["s_h"][-1], st["y_h"][-1]
                gam = inner(sp, sX, yp, yX) / max(inner(yp, yX, yp, yX), 1e-30)
                rp, rX = gam * qp, gam * qX
            else:
                rp, rX = qp, qX
            for (sp, sX), (yp, yX), rh, a in zip(st["s_h"], st["y_h"], st["r_h"], reversed(als)):
                bv = rh * inner(yp, yX, rp, rX)
                rp += (a - bv) * sp; rX += (a - bv) * sX
            dp, dX = -rp, -proj(st["X"], rX)
            slope = inner(st["gp"], st["gX"], dp, dX)
            if slope >= 0:
                dp, dX = -st["gp"], -st["gX"]; slope = -gn2
            step = 1.0; acc = False
            for _ in range(30):
                pn = st["phi"] + step * dp
                Xn = g09.sym_unitary_polar_retract(st["X"] + step * dX)
                Sn, gpn, gXn = eval_fg(pn, Xn)
                if Sn <= st["S_cur"] + 1e-4 * step * slope:
                    acc = True; break
                step *= 0.5
            if not acc:
                if st["s_h"]:
                    st["s_h"].clear(); st["y_h"].clear(); st["r_h"].clear()
                    continue
                st["active"] = False
                continue
            ns, ny, nr = [], [], []
            for (ap, aX), (bp, bX) in zip(st["s_h"], st["y_h"]):
                tsX, tyX = proj(Xn, aX), proj(Xn, bX)
                ip = inner(ap, tsX, bp, tyX)
                if ip > 1e-12 * math.sqrt(max(inner(ap, tsX, ap, tsX) * inner(bp, tyX, bp, tyX), 0.0)):
                    ns.append((ap, tsX)); ny.append((bp, tyX)); nr.append(1.0 / ip)
            sp, sX = step * dp, proj(Xn, step * dX)
            yp, yX = gpn - st["gp"], gXn - proj(Xn, st["gX"])
            sy = inner(sp, sX, yp, yX)
            if sy > 1e-12 * math.sqrt(max(inner(sp, sX, sp, sX) * inner(yp, yX, yp, yX), 0.0)):
                ns.append((sp, sX)); ny.append((yp, yX)); nr.append(1.0 / sy)
            st["s_h"], st["y_h"], st["r_h"] = ns[-mem:], ny[-mem:], nr[-mem:]
            st["phi"], st["X"], st["S_cur"], st["gp"], st["gX"] = pn, Xn, Sn, gpn, gXn
        if B_del is not None or time.perf_counter() >= deadline:
            break

    raw_el = time.perf_counter() - t0
    if B_del is None:
        best_st = min(states, key=lambda st: st["S_cur"])
        B_del = attempt_deliver(best_st["phi"], best_st["X"], best_st["S_cur"])
        raw_el = time.perf_counter() - t0
    ver = g09.verify_delivery_eq14(B_del, F_star, Y0=Y0)
    hit = bool((raw_el <= T_max) and ver["valid"] and ver["S_eq14"] <= S_thresh and ver["rel_err"] <= 1e-12)
    return dict(
        raw_elapsed_s=float(raw_el),
        elapsed_s=float(raw_el if hit else T_max),
        hit=hit,
        iters=int(it_tot),
        S_eq14=ver["S_eq14"],
        rel_err=ver["rel_err"],
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--n-repeats", type=int, default=3, help="Repeat full 10-seed pass to stabilize ms jitter")
    args = ap.parse_args()

    dev_seeds = list(range(1000, 1010))
    T_max = 1.5
    riem_mem = 5

    # Warmup JIT / BLAS caches on dummy seed 999 (not a holdout seed!)
    _, F_warm = g09.make_zhang26_channel_and_target(64, 4, seed=999)
    _ = g09.solve_ours_end2end(F_warm, eps_db_budget=0.05, n_starts=2)
    _ = g09.run_steel_riem_lbfgs(F_warm, S_thresh=50.0, T_max=T_max, mem=riem_mem, init_X="neg_rot")

    # Precompute common S_ref on dev seeds 1000..1009 (exactly as in g09)
    instances = []
    for s in dev_seeds:
        _, F = g09.make_zhang26_channel_and_target(64, 4, seed=s)
        S_ref, ref_src, _, _ = g09.compute_common_S_ref(F)
        S_thresh = S_ref * (10.0 ** (0.20 / 10.0))
        instances.append(dict(seed=s, F=F, S_ref=S_ref, S_thresh=S_thresh))

    per_seed = []
    for inst in instances:
        s, F, S_ref, S_thresh = inst["seed"], inst["F"], inst["S_ref"], inst["S_thresh"]
        # Run args.n_repeats back-to-back and take median elapsed per seed per arm to remove OS tick jitter
        arms = {
            "ours_1start": [],
            "ours_2start": [],
            "steel_neg_rot_1start": [],
            "steel_neg_rot_2start_seq_fallback": [],
            "steel_neg_rot_2start_interleaved": [],
            "steel_neg_rot_2start_both_phi": [],
            "steel_neg_rot_2start_both_mixed_X": [],
        }
        last_res = {}
        for _ in range(args.n_repeats):
            r_o1 = g09.solve_ours_end2end(F, eps_db_budget=0.05, n_starts=1)
            r_o2 = g09.solve_ours_end2end(F, eps_db_budget=0.05, n_starts=2)
            r_s1 = g09.run_steel_riem_lbfgs(F, S_thresh, T_max=T_max, mem=riem_mem, init_X="neg_rot")
            r_sf = run_steel_riem_2start(F, S_thresh, T_max=T_max, mem=riem_mem, mode="seq_fallback")
            r_si = run_steel_riem_2start_interleaved(F, S_thresh, T_max=T_max, mem=riem_mem)
            r_sb = run_steel_riem_2start(F, S_thresh, T_max=T_max, mem=riem_mem, mode="both_phi")
            r_sm = run_steel_riem_2start(F, S_thresh, T_max=T_max, mem=riem_mem, mode="both_mixed_X")

            arms["ours_1start"].append(r_o1["raw_elapsed_s"])
            arms["ours_2start"].append(r_o2["raw_elapsed_s"])
            arms["steel_neg_rot_1start"].append(r_s1["elapsed_s"])
            arms["steel_neg_rot_2start_seq_fallback"].append(r_sf["elapsed_s"])
            arms["steel_neg_rot_2start_interleaved"].append(r_si["elapsed_s"])
            arms["steel_neg_rot_2start_both_phi"].append(r_sb["elapsed_s"])
            arms["steel_neg_rot_2start_both_mixed_X"].append(r_sm["elapsed_s"])
            last_res = dict(o1=r_o1, o2=r_o2, s1=r_s1, sf=r_sf, si=r_si, sb=r_sb, sm=r_sm)

        o2 = last_res["o2"]
        o2_hit = bool(o2["valid"] and o2["S_eq14"] <= S_thresh and o2["rel_err"] <= 1e-12)
        o1 = last_res["o1"]
        o1_hit = bool(o1["valid"] and o1["S_eq14"] <= S_thresh and o1["rel_err"] <= 1e-12)

        row = dict(
            seed=s,
            S_ref=S_ref,
            S_thresh=S_thresh,
            ours_1start_ms=float(np.median(arms["ours_1start"]) * 1e3),
            ours_1start_hit=o1_hit,
            ours_2start_ms=float(np.median(arms["ours_2start"]) * 1e3),
            ours_2start_hit=o2_hit,
            ours_2start_delta_db=float(10.0 * math.log10(o2["S_eq14"] / S_ref)),
            steel_1start_ms=float(np.median(arms["steel_neg_rot_1start"]) * 1e3),
            steel_1start_hit=bool(last_res["s1"]["hit"]),
            steel_2start_seq_fallback_ms=float(np.median(arms["steel_neg_rot_2start_seq_fallback"]) * 1e3),
            steel_2start_seq_fallback_hit=bool(last_res["sf"]["hit"]),
            steel_2start_interleaved_ms=float(np.median(arms["steel_neg_rot_2start_interleaved"]) * 1e3),
            steel_2start_interleaved_hit=bool(last_res["si"]["hit"]),
            steel_2start_both_phi_ms=float(np.median(arms["steel_neg_rot_2start_both_phi"]) * 1e3),
            steel_2start_both_phi_hit=bool(last_res["sb"]["hit"]),
            steel_2start_both_mixed_X_ms=float(np.median(arms["steel_neg_rot_2start_both_mixed_X"]) * 1e3),
            steel_2start_both_mixed_X_hit=bool(last_res["sm"]["hit"]),
        )
        per_seed.append(row)
        print(
            f"[Seed {s}] Ours2={row['ours_2start_ms']:5.2f}ms (hit={o2_hit}, +{row['ours_2start_delta_db']:.4f}dB) | "
            f"Steel_SeqFB={row['steel_2start_seq_fallback_ms']:5.2f}ms | "
            f"Steel_Inter={row['steel_2start_interleaved_ms']:5.2f}ms | "
            f"Steel_BothPhi={row['steel_2start_both_phi_ms']:5.2f}ms",
            flush=True,
        )

    t_o2 = np.array([r["ours_2start_ms"] * 1e-3 for r in per_seed])
    comparisons = {}
    for k in (
        "steel_1start_ms",
        "steel_2start_seq_fallback_ms",
        "steel_2start_interleaved_ms",
        "steel_2start_both_phi_ms",
        "steel_2start_both_mixed_X_ms",
    ):
        tb = np.array([r[k] * 1e-3 for r in per_seed])
        st = g09.paired_speedup_stats(tb, t_o2, bonferroni_M=6, n_boot=5000, seed=20261205)
        st95 = g09.paired_speedup_stats(tb, t_o2, bonferroni_M=1, n_boot=5000, seed=20261205)
        comparisons[k] = dict(
            base_median_ms=float(np.median(tb) * 1e3),
            ours_2start_median_ms=float(np.median(t_o2) * 1e3),
            gmean_speedup=st["gmean"],
            median_speedup=st["median"],
            ci95_unadjusted=[st95["gmean_ci_lo"], st95["gmean_ci_hi"]],
            ci95_bonf_M6=[st["gmean_ci_lo"], st["gmean_ci_hi"]],
        )
        print(
            f"[SUMMARY vs {k:30s}] base_med={np.median(tb)*1e3:6.2f}ms / ours2_med={np.median(t_o2)*1e3:5.2f}ms | "
            f"gmean={st['gmean']:.3f}x (med={st['median']:.3f}x) | "
            f"95%CI=[{st95['gmean_ci_lo']:.3f}x, {st95['gmean_ci_hi']:.3f}x] | "
            f"BonfM6=[{st['gmean_ci_lo']:.3f}x, {st['gmean_ci_hi']:.3f}x]",
            flush=True,
        )

    out = dict(
        _argv=sys.argv,
        _config=dict(seeds=dev_seeds, n_repeats=args.n_repeats, T_max=T_max, riem_mem=riem_mem),
        host=platform.node(),
        python=sys.version.split()[0],
        numpy=np.__version__,
        ours_1start_hits=int(sum(r["ours_1start_hit"] for r in per_seed)),
        ours_2start_hits=int(sum(r["ours_2start_hit"] for r in per_seed)),
        ours_1start_median_ms=float(np.median([r["ours_1start_ms"] for r in per_seed])),
        ours_2start_median_ms=float(np.median([r["ours_2start_ms"] for r in per_seed])),
        comparisons_vs_ours_2start=comparisons,
        per_seed=per_seed,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w") as f:
        json.dump(out, f, indent=2, allow_nan=False)
    print(f"Wrote {args.out_json}", flush=True)


if __name__ == "__main__":
    main()
