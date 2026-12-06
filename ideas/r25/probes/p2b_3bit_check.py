#!/usr/bin/env python3
"""G15 minimal rescue check on P2: upgrade 2-bit ADC -> 3-bit ADC (80 frames/point)."""
import json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p2_td_lowbit_mumimo_dd_ul import run_ul_frame

def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    out = {"_argv": sys.argv, "_config": {"b_bits": 3, "n_frames": 80}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for wf in ["OFDM", "AFDM"]:
            out["results"][wf] = {}
            for snr in [6.0, 9.0, 12.0, 15.0]:
                tasks = [(600000 + int(snr*100) + i + (0 if wf == "OFDM" else 10000), wf, snr, 3, 2.5) for i in range(80)]
                res = list(ex.map(run_ul_frame, tasks))
                fo = sum(r[0] for r in res) / 160.0
                fs = sum(r[1] for r in res) / 160.0
                out["results"][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman": round(fs, 4)}
                print(f"[3-bit | {wf} | {snr} dB] Oracle={fo:.4f} | Steelman={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p2b_3bit_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)

if __name__ == "__main__":
    main()
