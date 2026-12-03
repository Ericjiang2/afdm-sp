"""Integration check for runner g's CDL harness (Claude, 2026-11-30, round-20 audit).

Question: is S4's 64/64 failure on UL CDL-C caused by the channel, or by how the new harness feeds S4?
Runs the frozen arms (oracle, s4, opp2) through runner-g's unmodified H-g-harq-mimo-ir-cdl.py on two profiles:
  SPARSE3   3 specular clusters spread over 0.3-2.2 chips (shaped like the old harness, but shared across TX);
            if S4 decodes here, the harness feeds S4 correctly.
  CDLC_1RAY CDL-C table with one specular ray per cluster (runner g's undocumented ladder level L2).
Only CDL_PROFILES gets one added entry at run time; no runner file is edited. Seeds: harness "tune" mode
(diagnostic only, disjoint from the R5 dev gate).
"""
import argparse, importlib.util, json, sys
from pathlib import Path
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('--code', required=True, help='ideas/ directory of the runner-g checkout')
ap.add_argument('--scenes', type=int, default=16)
ap.add_argument('--workers', type=int, default=10)
ap.add_argument('--out', required=True)
a = ap.parse_args()
code = Path(a.code)
for sub in ('harnesses', 'r16', 'r20'):
    sys.path.insert(0, str(code / sub))
spec = importlib.util.spec_from_file_location('H_cdl_mod', str(code / 'harnesses' / 'H-g-harq-mimo-ir-cdl.py'))
H = importlib.util.module_from_spec(spec)
sys.modules['H_cdl_mod'] = H
spec.loader.exec_module(H)
import schemes_g2b_cdl as S

# columns: normalized delay, power dB, AOD(BS), AOA(UT), ZOD, ZOA; chips = norm_delay * DS*N*df (= 0.4349 at 302 ns)
cpn = H.phys_to_harness_scales(15e9, 15e3, 500.0, 302.0)[1]
H.CDL_PROFILES['SPARSE3'] = dict(
    table=np.array([[0.3 / cpn, 0.0, -40.0, 30.0, 90.0, 90.0],
                    [1.2 / cpn, -3.0, 10.0, -60.0, 90.0, 90.0],
                    [2.2 / cpn, -6.0, 55.0, 120.0, 90.0, 90.0]]),
    c_asd_bs=0.0, c_asa_ut=0.0, c_zsd_bs=0.0, c_zsa_ut=0.0)

arms = S.get_scheme_dict()
facs = [arms['oracle'], arms['s4'], arms['opp2']]
snrs = [14.0, 18.0, 22.0]
rows = {}
for name, cfg in (('SPARSE3', dict(profile='SPARSE3', n_rays=1)), ('CDLC_1RAY', dict(profile='CDL-C', n_rays=1))):
    res = H.evaluate_schemes_cdl(facs, mode='tune', scenes=a.scenes, workers=a.workers, snrs_db=snrs, phys_cfg=cfg)
    rows[name] = {arm: s['fixed_2pkt_fer'] for arm, s in res['summary'].items()}
    print(name, json.dumps(rows[name]))
json.dump(dict(_argv=sys.argv, _config=vars(a), snrs_db=snrs, cdl_harness_md5=res.get('_harness_cdl_md5'), rows=rows),
          open(a.out, 'w'), indent=1)
