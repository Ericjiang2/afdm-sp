# A 档尺寸草案（GPT-6.2 Sol，Codex，2026-12-03）

- 模型：gpt-6.2-sol，推理强度 xhigh，`codex exec --sandbox read-only`。
- 隔离：工作目录只放了 `GATES.md` 副本和 `codex_a_size_brief.md`；运行日志显示它只读过这两份文件，没有接触任何池内读数。
- 状态：草案，待 Eric 决定（D5）。Claude 的审阅意见见对话。

---

| Ledger | A point threshold | A paired 95% CI lower-bound floor |
|---|---:|---:|
| SNR gain at target frame error rate (FER) | ≥ +0.75 dB | ≥ +0.50 dB |
| Error-floor reduction | ≥ 2.5× | ≥ 2.0× |
| Detection gain at equal false-alarm rate | ≥ +8 percentage points | ≥ +5 percentage points |
| Classical compute speed-up | ≥ 2.0× | ≥ 1.5× |
| Neural amortized compute speed-up | ≥ 8.0× | ≥ 6.0× |

These are policy thresholds. A smaller gain can carry more weight when it survives comparison with a fully tuned published rival given the same information, resources, and feedback. The evaluation conventions come from §4. Use its pre-registered confidence-interval precision rule for all five rows.

### Five quantitative gates

- **SNR.** A 0.75 dB gain cuts required signal power by about 16% at fixed noise and target FER. Bracket the target for both receivers and recompute both SNR crossings in paired resamples of independent channel trials. A shallow FER curve needs more trials to resolve the 0.50 dB floor.
- **Error floor.** At a rival floor of 1%, a 2.5× reduction brings FER to 0.4%, and the 2× floor still requires halving the error rate. Pre-register where to evaluate the ratio within the qualifying plateau and size the paired run from the rarer arm’s error count. A run with zero observed errors still needs a finite confidence bound.
- **Detection.** Going from 80% to 88% detection cuts misses by 40% at the same false-alarm rate. Estimate the difference on paired signal-present trials and include uncertainty from calibrating the detection thresholds on signal-absent trials. At very low false-alarm rates, calibration can dominate the run budget.
- **Classical compute.** A 2× speed-up halves runtime, and the 1.5× floor still saves a third against the fastest published rival within §4’s accuracy tolerance. Time both methods end to end on the same inputs, machine, and thread count, using repeated paired timing batches to measure run-to-run noise.
- **Neural compute.** An 8× gain leaves substantial margin for changes in deployment cost. Even at the 6× floor, tripling the candidate’s charged cost would leave a 2× gain. Charge both arms for inference and any training or updates over a pre-registered deployment horizon, then estimate uncertainty across paired workload batches and training repeats where training variation matters.

### Legacy gates

- **Cross-layer inversion — adjust.** Keep the ≥0.5 dB closed-loop loss and ≥0.8 dB recovery against the independently selected component combination. The first shows that component selection can hurt the link, and the second requires a recovery comparable to the main SNR gate. Verify both contrasts with paired trials and apply the published-rival rule to the final design. Accept 0.05 bit per symbol as a rate-based criterion only when it changes a supported operating mode.
- **Overhead, hardware, and prior removal — adjust.** Keep the ≥15% relative overhead cut at equal net throughput, with the paired SNR interval inside the ±0.2 dB equivalence margin at target FER. A 15% cut releases three points of the total resource budget when the rival spends 20% on overhead. For hardware, require a concrete saving, such as fewer radio-frequency chains, with matched diversity and link reliability over the tested range. For prior removal, keep ≤0.5 dB from the oracle and ≥1 dB from the oracle for the best no-prior rival. Paired gaps to the same oracle establish at least a 0.5 dB separation if both criteria hold.
- **Tight bounds and design boundaries — adjust.** Keep the zero-fit boundary rule with ≤20% relative error or ≤1 dB location error, whichever applies to the pre-registered coordinate, and ≥1 dB total performance swing. Check the design choice on fresh points on both sides, since a location error within tolerance can still select the wrong design. Keep a proved law that forces a discrete design change. Drop ≥30% or ≥1 dB bound tightening as standalone criteria. Require the tightening to change a feasibility or design decision, since even a large tightening can leave the decision unchanged.

### Forward validation

Review the **first 12 A passes** alongside 12 prospectively logged ideas that miss only quantitative cutoffs and come within 10% of each missed cutoff. Give two independent physical-layer specialists per idea the same development-stage evidence. Show the mechanism, closest prior work, comparator, paired result, and operating range. Hide the gate verdict. Ask whether the idea is worth developing into an IEEE Transactions paper and why. Use a third specialist to break split votes.

If **≥9 of 12 passes** are rejected primarily because the gain is too small, treat A as too low for the ledgers implicated. If **≥9 of 12 near misses** are endorsed despite their smaller gains, treat A as too high for the ledgers implicated. Otherwise retain the thresholds. If both triggers fire, inspect the ledger and operating regime before changing any cutoff.

### Main uncertainties

The main uncertainties are operating-point sensitivity, the number of frames served before a learned receiver needs retraining, and reviewer agreement. The pivotal assumption is that the published rival is genuinely near its best matched-resource operating point. If independent retuning repeatedly recovers gains of A-tier size, repair the comparison first and revisit the thresholds using the residual gains.