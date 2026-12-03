"""R2 probe for G2B-harq-mimo-ir (Claude, 2026-11-30, round 20).

Question: the locked harness (runner-g ideas/harnesses/H-g-harq-mimo-ir.py, lines 331-333) draws each path's 4-antenna
receive vector g0 as i.i.d. complex Gaussian and sets the retransmission vector to g1 = g0 * exp(j*(2*pi*nu*DT/N + phi_lo)),
i.e. the vector survives a 20-frame round trip up to one phase. G2B's core gain rests on that rank-1 persistence.
Under a 3GPP TR 38.901 CDL-style cluster (20 equal-power rays, ray AoA offsets from Table 7.5-3 scaled by the cluster
angle spread c_ASA, per-ray Doppler nu_max*cos(phi_ray - phi_v)), how much of g1 does u*g0 explain?

Readout per setting: rho = |g0^H g1| / (|g0| |g1|) and the residual 1 - rho^2 (fraction of retransmission-path power the
rank-1 model leaves unexplained). c_ASA = 0 is a single specular ray (the harness's assumption holds exactly).
Harness constants: N_RX = 4, DT/N = 22.5, nu in cycles per 96-sample block, |nu| <= 1.25 (holdout mode).
"""
import argparse, json, sys
import numpy as np

ALPHA = np.array([0.0447, 0.1413, 0.2492, 0.3715, 0.5129, 0.6797, 0.8844, 1.1481, 1.5195, 2.1551])
ALPHA = np.concatenate([ALPHA, -ALPHA])  # TR 38.901 Table 7.5-3 ray offset angles (20 rays, unit RMS spread)


def trial(rng, n, n_rx, c_asa_deg, nu_max, dt_over_n):
    phi_c = rng.uniform(-np.pi, np.pi, size=(n, 1))
    phi_v = rng.uniform(-np.pi, np.pi, size=(n, 1))
    phi = phi_c + np.deg2rad(c_asa_deg) * ALPHA[None, :]                     # (n, 20) ray AoAs
    psi = rng.uniform(-np.pi, np.pi, size=phi.shape)                          # random initial ray phases
    nu = nu_max * np.cos(phi - phi_v)                                         # per-ray Doppler (cycles / block)
    a = np.exp(1j * np.pi * np.arange(n_rx)[None, None, :] * np.sin(phi)[..., None])  # half-wavelength ULA
    g0 = np.sum(np.exp(1j * psi)[..., None] * a, axis=1)
    g1 = np.sum(np.exp(1j * (psi + 2 * np.pi * nu * dt_over_n))[..., None] * a, axis=1)
    rho = np.abs(np.sum(np.conj(g0) * g1, axis=1)) / (np.linalg.norm(g0, axis=1) * np.linalg.norm(g1, axis=1))
    return rho


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=20000)
    ap.add_argument('--seed', type=int, default=20261130)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    rows = []
    for nu_max in (0.25, 0.5, 1.25):
        for c_asa in (0.0, 1.0, 2.0, 5.0, 11.0, 22.0):
            rho = trial(rng, a.n, 4, c_asa, nu_max, 22.5)
            res = 1 - rho ** 2
            rows.append(dict(nu_max=nu_max, c_asa_deg=c_asa, rho_median=float(np.median(rho)),
                             rho_p10=float(np.quantile(rho, 0.10)),
                             residual_median_db=float(10 * np.log10(np.median(res) + 1e-15)),
                             frac_residual_above_m10db=float(np.mean(res > 0.1))))
    out = dict(_argv=sys.argv, _config=vars(a), n_rx=4, dt_over_n=22.5, rows=rows)
    json.dump(out, open(a.out, 'w'), indent=1)
    print(f"{'nu_max':>6} {'c_ASA':>6} {'rho_med':>8} {'rho_p10':>8} {'resid_med_dB':>12} {'P(resid>-10dB)':>15}")
    for r in rows:
        print(f"{r['nu_max']:6.2f} {r['c_asa_deg']:6.1f} {r['rho_median']:8.3f} {r['rho_p10']:8.3f} "
              f"{r['residual_median_db']:12.1f} {r['frac_residual_above_m10db']:15.3f}")


if __name__ == '__main__':
    main()
