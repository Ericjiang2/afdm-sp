# A 档性能行重拟草案（GPT-6.2 Sol，Codex，2026-12-05）

- 起因：两篇正例实测都"余量没了"（[RESULT.md](RESULT.md)）；Eric 12-05 定"请隔离模型起草"。
- 模型：gpt-6.2-sol，推理强度 xhigh，`codex exec --sandbox read-only`，工作目录在 vault 外。
- 隔离：工作目录只放了 `GATES.md` 副本和 [sol_gate_brief.md](sol_gate_brief.md)；运行日志显示它只执行了
  `cat BRIEF.md` 和 `cat GATES.md`，没有接触漏斗卡片或读数，也没看到 Claude 的预测和解释。
- 状态：草案，未改 GATES.md，待 Eric 决定。Claude 的审阅意见见对话。

---

**Lower the A-tier signal-to-noise ratio (SNR) gate to a point estimate of at least +0.50 dB and a paired 95% confidence interval (CI) lower bound of at least +0.25 dB.** Keep S at +1.50 dB / +1.00 dB and leave every other §4 row unchanged. Treat the new numbers as a provisional screening policy for Eric to approve between rounds.

### Why lower it

Both papers missed the current A gate in the pre-registered check. P-A retained a positive gain of +0.34 dB after the rival received the same information, resources, and detector iterations. P-B’s earlier detector, adapted to the same waveform, recovered essentially all of the reported gain. Giving each paper method full credit for its reproduction shortfall moves the point estimates to about +0.54 and +0.37 dB. Both still fall below the current +0.75 dB cutoff.

That supports trying a smaller cutoff. The two measurements come from one waveform family and cover detection and multiple access. The 14 text-only replays add no measured margins against fully equipped rivals. Half a decibel is a policy choice that lowers the point threshold by a third and still requires evidence for at least a quarter-decibel gain. Both papers’ observed point estimates miss the proposed cutoff.

### How the gate would run

Use zero gain as the reference for the A SNR threshold distance. The 25% precision rule then requires a CI half-width of about **0.125 dB**. The 4,000 paired frames in P-B already achieved that precision. If CI width scales roughly with the inverse square root of the frame count, P-A would need about **55,000 paired frames**, or 2.3 times its original run. That precision is feasible for P-B-sized runs and materially more expensive in P-A’s setting. Pre-register the frame count from development-set variability and park a screen if the required precision exceeds its compute budget. If §4 intends the distance *between* the two cutoffs, the limit is about **0.063 dB**, implying roughly 8,000 and 220,000 frames, respectively. Confirm the interpretation before adopting the draft.

A new system with a dB-gain claim uses the same gate. Compare it against the closest published method adapted to the same setting, with matched information, resources, and feedback. When the claim credits a new module, run the existing single-module replacement check against its classical counterpart. A system earns A by showing an attributable gain that clears the row, or by independently satisfying an existing row for a different payoff such as overhead. P-B’s measured gain against the adapted detector fails the SNR route. The two-paper check measured only SNR margins, so it gives no basis for moving the other rows.

### What would overturn the draft

- **Too permissive.** Apply §8’s blind review to the first five fresh candidates admitted by the new SNR row that would have missed the old one. If at least three reviewers give confident votes and a majority of those votes say the gain is too small for the target tier, restore the old SNR row.
- **Still too strict.** Pre-register six fresh accepted dB-gain papers across at least two topic families and have an independent analyst remeasure them with fixed rival and attribution checks. If at least four have positive CIs entirely below +0.50 dB and blind reviewers judge the attributable SNR contribution sufficient for the target tier, draft a lower cutoff for a separate forward test. Preserve all prior verdicts.

The main uncertainties are rival adaptation, the non-blind measurement, the reproduction shortfalls, the incomplete attribution and sensitivity checks, and the narrow sample. The assumption that matters most is that an attributable gain around half a decibel against a fully equipped rival can carry a paper at the target tier. If blind reviewers consistently judge that gain too small, keep the current row.