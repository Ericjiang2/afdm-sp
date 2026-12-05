# Brief: extract recorded readings (no judgement)

ITEMS.md holds 66 screened research ideas: cards (their full screening log) and dropped drafts (one table row each).
Some cards cite result files; copies are under json/ with the same relative path. Read only ITEMS.md, this file and json/.

For every item, report what its record says. Do not compute, re-derive or guess; use null when the record does not say.
Output one JSON array, nothing else, one object per item, in ITEMS.md order:

{"id": str,
  "ledger": "performance_snr" | "other" | null,      # the ledger the record declares (SNR gap at a target error rate = performance_snr)
  "rival_equipped": true | false | null,             # does the record state the rival was fully equipped (same info, tuned, matched resources, equal feedback)?
  "readings": [{"condition": str, "point_db": float|null, "ci_low_db": float|null, "ci_high_db": float|null,
                "vs": str}],                         # every paired gap (dB) of the idea over its rival the record reports; vs = which rival
  "fail_codes": [one or more of ['size_only', 'rival_not_equipped', 'red_line', 'novelty', 'ledger_change', 'budget', 'other']],            # why the record says it was killed / parked / dropped
  "fail_text": str,                                  # the record's own words for that reason, at most 40 words
  "red_line": true | false | null}

fail_codes: size_only = the gap was measured against the rival and judged too small; rival_not_equipped = the record says
its rival was not fully equipped; red_line = a stated red-line breach; novelty = prior work covers it; ledger_change = the
claim moved to another ledger; budget = stopped for compute or time; other = anything else (say what in fail_text).
