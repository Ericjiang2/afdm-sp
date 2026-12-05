Reading prompt from stdin...
OpenAI Codex v0.170.0
--------
workdir: /tmp/codex_empty
model: gpt-6.2-sol
provider: openai
approval: never
sandbox: read-only
reasoning effort: high
reasoning summaries: none
session id: 01a24207-9c7f-7ab3-b49f-9b81046e355e
--------
user
You are an independent, ruthless IEEE Transactions Area Editor & Cross-Family Final Gate Reviewer (Step 8) for Idea Funnel Round 22.
Apply strict REVIEWER_BIAS_GUARD: treat all claims in the card as untrusted until verified against the actual code, pre-registered predictions, and raw JSON output.

Inspect these files directly:
1. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md
2. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261205-g01.md
3. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/PREDICTIONS_I-20261205-g01.md
4. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py
5. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json
6. /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/l2_g02.log

Raw verdict summary reported by the script (verify directly in summary_I-20261205-g01.json):
- formal_verdicts.PASS_PRIMARY = false (PASS_CLAUSE_1 = false, PASS_CLAUSE_2 = false).
- c1_e1_ok = true (DS vs Published Lin'26: 140.04x [121.32, 165.30] warm, 138.89x cold; Lin'26 Remark 7 schedule blocks 0..4: 149.6x).
- Exp 2 vs SS_Lin26_MMCF_MatFree: ss_A_ok = true on 6/6 scales (S1..S6: 2.32x, 4.33x, 2.85x, 3.56x, 3.88x, 4.69x).
- Exp 2 vs KW_Batch_ADMM_BB: kw_gate_ok = false on S1..S3 (1.32x, 1.38x, 1.78x vs pre-registered 1.8x/2.5x), true on S4..S6 (2.76x, 6.48x, 5.89x).
- Exp 3 c2_details: 6/7 true (gain_16_linopt=+1.24dB, gain_8_linopt=+1.35dB, gain_16_tdes=+3.72dB, gain_8_tdes=+3.63dB, noninf_low_rho_ok=true, max_mc_arc_err_db=0.080dB); eq_time_ok = false (2.28-2.43 ms vs pre-registered < 2.0 ms).

Execute the STRICT TWO-BEAT KILL-ARGUMENT PROTOCOL:

### BEAT 1: Independent Audit & Strongest Kill/Rejection Arguments
1. Verify raw per-block numbers in summary_I-20261205-g01.json (recompute paired bootstrap CIs, accuracy gaps, feasibility, cold-start overhead, Remark 7 check, and Exp 3/4 numbers) and check l2_I-20261205-g01.py for any remaining bias, unfair baseline penalty, or discrepancy with PREDICTIONS_I-20261205-g01.md.
2. Construct the strongest possible KILL / REJECT case against I-20261205-g01 on:
   (a) Pre-registration integrity: formal_verdicts.PASS_PRIMARY is literally FALSE because S1..S3 vs KW_Batch missed 1.8x/2.5x and EqSlot-WF took 2.43 ms vs 2.0 ms. Should a strict protocol enforce automatic REVISE/KILL, or distinguish GATES.md §4 (published fastest algorithm + fair attribution) from Mac-calibrated auxiliary sub-thresholds?
   (b) Algorithmic novelty & attribution: How much of the gain comes from Double-Spectral + Loewner vs BB-PGD vs exact_ud_vec? On S1..S3, DS beats KW_Batch by only 1.32x-1.78x. Is the crossover at Nr>=32..64 genuine and publication-worthy for mid-to-upper IEEE Transactions (TWC/TSP/TCOM)?
   (c) Scientific & design-changing value of Exp 3 (1-Bit Arcsin Inter-Slot Coherence Breakdown): Is +1.24..+1.35 dB vs LinOpt (and +3.63..+3.72 dB vs TD-ES) at rho_t=0.95 real, non-trivial, and verified under true sign() quantization, or is it an artifact of the setup (e.g., pure sensing without communication constraints, or specific rho_t/SNR)?
   (d) Applicability boundary: diag(Phi_R) = sigma_R^2 I_{Nr} assumption and Bussgang linearization.

### BEAT 2: Final Independent Verdict
Weigh Beat 1 objectively against GATES.md §4 (Classical Compute: A-tier >= 2.0x / CI lo >= 1.5x; S-tier >= 5.0x / CI lo >= 4.0x; same accuracy +-0.2 dB vs fastest published algorithm on identical hardware and single-thread pinning) and Round 22's mid-to-upper IEEE Transactions bar.
Output ONE explicit verdict:
- **PASS (Tier: A or S, with explicit scope qualification)**
- **REVISE (list exact minimal checks/experiments required before PASS)**
- **KILL (if fundamentally below bar or protocol-disqualified)**
Be concise, exact, and unsparing.

warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  user (/Users/guoyikun/.codex/config.toml): `disable_response_storage` is ignored.
  user (/Users/guoyikun/.codex/config.toml): `mcp_servers.claude-review.type` is ignored.
warning: Codex is ignoring 2 unrecognized configuration settings. Check for typos or deprecated settings.
  user (/Users/guoyikun/.codex/config.toml): `disable_response_storage` is ignored.
  user (/Users/guoyikun/.codex/config.toml): `mcp_servers.claude-review.type` is ignored.
hook: SessionStart
hook: SessionStart Completed
codex
自检：2 个红项（L2 到期、纠正记录（自检故障））；自查信号待复核 116 项，最早 2026-11-19，说“跑一次 L2”处理。等你处理：4 个红项（L0、Vault 工作树、复盘证据 等 4 项）（决定项见最近系统报告 2026-11-18）。详情见 vault 的 系统状态.md

我会用 idea-funnel 和 research-checkpoint 技能，先核对门槛、预注册和原始输出，再复算决定裁决的数字，并检查对照算法是否公平。
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc 'cat /Users/guoyikun/.codex/skills/idea-funnel/SKILL.md' in /tmp/codex_empty
 succeeded in 0ms:
---
name: idea-funnel
description: "Research-problem funnel: deep-think idea cards one by one, screen in cheap layers, stop when ~10 merit long simulation; triggers: idea funnel, 跑一轮idea, 看板"
---

# Idea funnel

Purpose: find research problems worth a paper (unsolved or unnoticed, and valuable). The AI thinks ideas through one at a
time with full effort, keeps going, screens everything it has together at intervals with cheap checks, grows promising
ideas into variants (a tree), and stops a round when about ten ideas merit a long simulation. Eric reads only those.
Any agent tool can run it: this file is the whole protocol; the data are plain markdown cards in a project folder.

Design reasons and sources: [DESIGN.md](DESIGN.md) (read only when changing this protocol).

## Files

- This skill folder: `METHODS.md` (idea-generation methods with sources; read before every round), this protocol,
  templates and scripts.
- Funnel folder (one per project, e.g. `<project>/ideas/`): `ABSTRACTION.md` (first-principles map: layers, analogous
  fields, open problems, premises worth doubting), `FUNNEL.md` (project settings: domain, must-read files,
  what is already being worked, budgets, where to run), `cards/I-YYYYMMDD-NN.md` (one card per idea, the only source of
  truth), `BOARD.md` (generated, never hand-edited), `runs.md` (one line per round, plus dropped drafts).
- Helper: `python3 <this skill>/scripts/funnel.py init|new|board|import <funnel folder>` (no dependencies). `new` reserves
  the next id and writes the card template (`--parent` for a child); `board` validates every card and regenerates
  `BOARD.md`; `import` copies cards produced elsewhere (e.g. a cloud run) without overwriting Eric's marks. Run `board`
  after every screening; fix any card it rejects.
- Native CLI helpers (lightweight, zero new state stores):
  - Fast zero-dependency IEEE / journal search (~2–3 s, Python 3 stdlib only, works locally and in cloud `.sync/idea-funnel/`): `python3 <this skill>/scripts/search_papers.py --query "<operator / subproblem>" --start-year 2022 --end-year 2026 --max-papers 10 --sources open_alex crossref` (append `arxiv` when preprint recall is needed).
  - Clean PDF full-text extraction to scratch cache: `CLAUDE_PROJECT_DIR="$HOME/.cache/idea-funnel/pdf_cache" bash ~/.codex/skills/scoop-check/scripts/fetch_paper.sh "<PDF_URL>" "<slug>"` (cloud fallback: `pypdf` / `pdftotext` into scratch).
  - Targeted constructive evolution (`openevolve 0.4.1` over subscription CLIs, zero API keys): `~/.local/share/uv/tools/openevolve/bin/python <this skill>/scripts/evolve_cli.py <initial.py> <eval.py> -i 10 -o <cache_dir> --backend agy|codex|claude` — **mandatory before L2** whenever a card claims a discrete algebraic sequence, switching schedule or degree profile beats heuristics (optimize the **exact target objective** such as $\operatorname{Tr}((\mathbf{A}^H\mathbf{A})^{-1})$ or $\sigma_{\min}$ without artificial column-weight/variance locks; never use for blind topic hunting).
- Card template: [templates/card.md](templates/card.md). Write the 白话 and 去壳 sections in plain Chinese a smart
  non-specialist can follow; technical names, citations and identifiers stay exact.

## Layers (each has a cost cap; never exceed it)

| Layer | What | Cap per idea | Who decides |
|---|---|---|---|
| L1 深想 | One idea thought through with full effort: derivation + ≤30 s NumPy sanity probe, closest works, 去壳, cheapest decisive check | full effort, about an hour of agent time | AI: write the card or drop the draft |
| 查新初筛 | Cross-family novelty (by math form) + intrinsic-value vs prior-art screen before L2 | one batched call per screening | other-family reviewer: (1) to L2 / (2) kill or park / (3) gap child |
| L2 便宜证据 | One decisive cheap check on novelty survivors (oracle upper-bound first when constructible) | about 30 minutes agent time, ≤1 CPU core-hour (unless `FUNNEL.md` overrides) | AI: kill / candidate / park |
| 放行 | Cross-model gate auditing L2 evidence, baselines and discipline | one batched call per screening | other-family reviewer: pass / kill / revise |
| L3 值得长仿真 | Ready for Eric: worth a long simulation | Eric | Eric: 继续 / 停 / 改 |
| L4 正式研究 | A Trellis task with a frozen protocol (outside the funnel) | per task | Eric |

Authority: AI may kill at any layer. Promotion to L3 needs a pass from a reviewer of a different model family than the
generator (same-family generation is fine, same-family acquittal is not; adopted from ARIS `idea-creator`). Only Eric's
继续 promotes past L3. Eric can revive any card by writing in its `eric:` field. Anything whose next check costs more
than the next layer's cap is parked with the check and its cost written down; it is never run inside the funnel. (L0 is
the older quick-batch mode; cards from it are screened like L1 cards.)

## A round

Before starting, read [METHODS.md](METHODS.md) (a toolbox of ways to generate ideas, with sources), `FUNNEL.md`,
every existing card (killed ones included, so nothing is proposed twice) and the must-read files it lists. Then, before
opening the project's `ABSTRACTION.md`, write your own first-principles decomposition of the project (METHODS §F: what
the code names do physically and mathematically, the layers, what is scarce or limiting at each, the abstract problem
class, which other fields share it, which premises look doubtful) into `ideas/abstractions/<runner>-<date>.md`. Only
then read `ABSTRACTION.md`, which is one earlier author's reference map, not a starting point, and append to your file
where you disagree with it and why; the next reflection may revise the map from these notes. One generator per round
(e.g. one external generator) never reads the map at all. State the budget and the rough track mix you aim for.

The round ends on the first of: (1) `target_ready` mutually distinct cards (default 10) at L3 — children of one root
count once unless the gate judged them distinct problems (IDEAgent's "yield") — or, for a runner that cannot run the
gate, `cloud_target` new gate candidates produced in this round (default 15; candidates left over from earlier rounds do
not count); (2) the time budget in `FUNNEL.md` is spent (hours; time, not idea
count, is the budget); (3) pivots are exhausted: `max_pivots` pivots (default 4) have each been followed by
`stall_limit` deep ideas (default 8) without a new L2 candidate, and at least `min_hours` (default 4) of work have
passed; (4) the safety valve `max_deep_ideas` (default 60 audited deep ideas) is reached. A stall alone is never a
reason to stop; it is a reason to pivot (below). Then stop and report. Ending a round is not a verdict on the field:
before reporting that a battlefield is mined out, check which ledgers and layers the round's drafts actually covered,
and calibrate the gates once against 15–20 recent target-venue papers (which gate would each have died at; AFDM
2026-11-24: 0/20 survived, half on taste bans, and pure receiver work was 1 of 12 TWC/TCOM/JSAC papers). Only if both
point to exhaustion, say that this battlefield — not the field — is exhausted. (First AFDM cloud round with an idea-count
budget, 2026-11-21: 40 "deep ideas" in 16 minutes, about 24 seconds each; a count budget rewards shallow ideas.)

Depth floor: a deep idea counts toward any budget or stall only if its card passes the depth audit at screening —
it contains a derivation or estimate with this project's numbers (formula and substitution), at least three closest
works that were actually opened (with links or identifiers) and how each differs, and a named cheapest decisive check.
A card that fails is sent back to L1 for the missing part, not counted.

Run without pausing: a round is meant to run for hours. Do not stop to report, summarise or ask for confirmation; after
each screening start the next cycle at once. Commit after every screening (a cloud runner also pushes) so the work
survives an interrupted session.

Out-of-quota calls never stop a round (Eric 2026-11-21). An external model is unavailable when its call errors with
credits, quota, usage limit, rate limit or login, or returns nothing with a non-zero exit. Then skip that call: for a
review, set each affected card's `next_cost` to `未审核（<step>：<model> 无额度）`; for a generator slot, give the slot
to another family or think the idea yourself. Add the item to a `待审` list in the round's `runs.md` line (card, step,
model, prompt file) so Eric can rerun it after switching accounts, and retry once at the next screening. Only the main
runner's own quota ends a round. Fallback for steps 7–8: at most two fresh-context reviews per screening, batched, by a
model of the runner's or the generator's own family (e.g. agy Neon), recorded as `兜底评审（同家族）`. A fallback review
may KILL or REVISE; its PASS does not promote: the card stays at L2 with `next_cost: 未审核（跨家族放行）` until a
cross-family reviewer passes it.

Tracks, so the round does not circle inside one pit (rough targets for the round's mix, not quotas to fill;
`FUNNEL.md` may override; every card sets `track:`):
- **core** (about 50%): this project's own problems.
- **adjacent** (about 25%): the same abstract problem class in another system or waveform (`ABSTRACTION.md` §3).
- **explore** (about 15%): outside the project but within the owner's reach (for Eric: physical-layer signal processing,
  estimation, coding); judged by its value as a standalone Transactions paper.
- **pit** (at most about 10%): questions the premises of the problem itself (`ABSTRACTION.md` §5: the channel model,
  the problem setting, whether the claimed bottleneck is real): if the pit is bad, this is how the funnel finds out.
  Auditing the manuscript (claims stronger than evidence, unfair comparison tables, attribution sentences) is paper
  self-review, not an idea: hand it to a paper-audit task, not a card. The reflection rule "do more of what produced
  survivors" never raises the pit share, because premise checks pass review more easily than new ideas. A pit L3 does
  not count toward `target_ready` or any idea tally. A pit card gets no free pass at step 6: no paper can contain our
  own code, so its novelty question is instead "does the field already treat this premise as a known convention or
  known caveat?" (for example per-frame channel normalisation, or fixed-gain detectors in benchmarks); if yes, KILL. It
  must also name, before any check, which design decision or direction (not a sentence in the paper) flips if the
  premise is wrong, with a pre-registered size threshold; a premise that changes only wording or a headline's size
  is a paper-audit note, not a card.
One idea in five is a wildcard: the generator chooses its own method, anchor and track (within the tracks and ledgers
left open by `FUNNEL.md`, never reopening closed ones or banned topics).

Value ledgers (Eric 2026-11-23; thresholds moved out 2026-11-30). A Transactions-level idea crosses a clear step on at
least one ledger (compute, floor-breaking, detection, cross-layer inversion, overhead/hardware/prior, boundary law /
tight bound, performance); dB is one ledger, not the target. The project's `ideas/GATES.md` is the only place ledger
definitions, rival rules and thresholds live (two tiers since v3: A = primary target, S = surprise/principle level);
`FUNNEL.md` says which ledgers are open. Every card names its ledger in the first 筛选记录 line (`账本：…`), and its
PREDICTIONS file tests that ledger's threshold from GATES.md. Qualitative locks that hold for every project: a compute
rival is the fastest published algorithm of the same accuracy, timed on the same machine, language and thread count
(batched on the same device if either side uses a GPU, with per-frame MACs next to wall time), and truncating iterations
or dropping terms does not count; a law, criterion or bound must change a discrete transceiver, frame or resource
decision, must hold on finite-length Monte Carlo in realistic settings (multipath, bandlimiting, fractional dispersion),
and is never a descriptive curve fit, a short empirical sweep surrogate, or an unbandlimited-pulse artifact.

Neural attribution (black-box and end-to-end networks, Eric 2026-11-24): pre-register three arms. (1) A genie-channel
ceiling (classical near-optimal detection given the true channel) sizes the pool — the unknown channel or mismatch must
leave at least the card's ledger threshold from GATES.md — and is never a bar the network must beat. (2) The strongest classical pipeline (best closed-form
estimator plus best detector) is the rival the network must beat by its ledger threshold. (3) A same-size modular neural
arm (e.g. a small network for channel estimation feeding the classical detector); if it captures ≥80% of the gain, the
claim narrows to that module and is re-validated once on fresh seeds before any Step-8 review. One set of weights must
keep its advantage over a continuous SNR range, random Doppler spreads and at least one power-delay profile or mismatch
level not seen in training. Physics-driven unfolding cards keep the channel-MSE-supervised ablation instead.

Public-pain check (all ledgers): the obstacle must appear in published settings prior to the proposal — either ≥2 independent groups' published figures/tables/open models, **or** a standard physical/protocol condition (Anchor C) applied directly to published standard system parameters without stretching parameters, provided textbook zero-order calibrations (e.g. scalar AGC, standard CP energy accounting) do not already close or trivialize it (cite paper and section/figure/table). A problem that exists only inside this project's receiver, its private interface
constants or its own simulator setup is not a card, however clean it looks.

Each cycle:

1. **Inspiration / deep read** (about 10 minutes): if the funnel folder has a domain landscape map (e.g.
   `AFDM_LANDSCAPE.md`, used as a reference map, never an exclusive whitelist), consult it and read 1–2 core papers on
   the target subproblem in full (plus an occasional far-field paper from `ABSTRACTION.md` §3) rather than shallowly
   skimming random preprints; otherwise skim 3–5 recent papers from `ABSTRACTION.md` §3. Note in `runs.md` where a
   direct port stalls, the sparks and which open problem (§4) each bears on (METHODS M1). This is reading for ideas, not
   checking novelty.
2. **Think one idea through (L1).** Pick track, anchor and lens; use any method from METHODS that helps, or your own,
   and write `方法：<id 或 自己的>` in the first 筛选记录 line. Name the layer the idea attacks and its abstract problem
   class from your own decomposition, and look at how other fields with the same class handle it (G12). Then work it like a research conversation, not a list item: state the
   problem precisely; derive the key relation or an estimate with this project's numbers (formula and substitution), and
   verify degrees of freedom, dimensionless effect size and the simplest sane baseline across 2–3 valid operating points
   (not a single greenhouse point, nor artificial 5× extremes) with a ≤30 s read-only `/opt/anaconda3/bin/python -c`
   NumPy probe (import project transforms when applicable; never guess closed-form gains by eye, and write no project
   files). Align the probe metric with the mechanism so short probes do not false-kill coupled ideas: use mutual
   information (MI/GMI, e.g. ≥0.05 bit/sym) or EXIT threshold rather than raw uncoded MSE for soft-output/coding loops,
   and bound-tightening (by the GATES.md threshold) or a closed-form regime-flip boundary for bound/diagnostic cards (plus any domain-specific
   evaluation regime explicitly enabled in `FUNNEL.md`).
   When an analogous method already exists in another system/basis, include a `naive_port` arm (direct basis/operator
   substitution without target-specific structural redesign, equipped with matched outer harness and textbook zero-order
   calibrations) in the probe; run a cross-architecture replacement check **only** when the draft claims the target
   architecture outperforms that alternative (never kill an in-architecture design merely because switching to another
   system architecture in a simplified regime would sidestep the obstacle, provided the card states why the target
   architecture is used);
   search the 3–5 closest works (`python3 <this skill>/scripts/search_papers.py --sources open_alex crossref`, `fetch_paper.sh`,
   `scoop-check`, `literature-search`, `comm-lit-review` or plain web search) by abstract mathematical form as well as domain terms and
   say how each differs; write the three 去壳 sentences — if the method couples two known modules `A ⇄ B` to break an
   interface deadlock where unmodified cascade `A → B` fails, sentence 3 must state that interface deadlock and why both
   `A-only` and `B-only` fail (equip baselines with matched outer loops/budgets and textbook calibrations, while keeping
   core baseline modules to published methods or unmodified cascades `A → B` rather than newly invented cross-paper `A ⇄ B`
   hybrids) — and name the cheapest check that could kill it; set
   `value` (3 = would change a design decision across a subfield, 2 = changes one system's design or a standard
   parameter, 1 = incremental) and `next_cost`. **Drop immediately without creating a card** if the probe shows that the
   draft cannot reach any open ledger's threshold (above) against the strongest existing combination, if it fails the
   public-pain check, or if a single-component ablation (including the channel-MSE-supervised ablation on physics-driven
   unfolding) already captures ≥80% of the gain — except for black-box/end-to-end networks, where if arm 3 of the neural
   attribution rule captures ≥80% of the gain *and* itself clears an open ledger against the strongest classical pipeline,
   narrow the draft and create the card for that modular neural component instead of the end-to-end wrapper (drop if the
   narrowed module fails the ledger, public-pain or prior-art check). Keep the card
   `title` ≤26 Chinese characters (≤32 total characters) in plain signal-processing words ("setting + change + problem", at most two technical modifiers;
   enforced by both `funnel.py new` and `funnel.py board`). Before dropping a draft, name its smallest plausible repair (G15), and if
   it failed due to a hard structural obstruction (unitary equivalence, rank ceiling, protocol mismatch), check in one
   minute whether that obstruction itself tightens a known bound by the GATES.md threshold or flips a published design rule (**converse /
   diagnostic rescue**, CCF `frontier-ideation`). Only then
   create the card (`layer: L1`, `generator:` the model that did the thinking, `track:`). If it still dies (already
   solved, already being worked per `FUNNEL.md`, on a killed list, or a 去壳 sentence cannot be written plainly), add the
   title and reason to `runs.md` as a dropped draft.
3. **Learn from every death — log and commit immediately.** For every dropped probe/draft or killed card, append one lesson
   line to `runs.md` (`runs-g.md` on `g`) **in the same cycle** (never accumulate silent probe failures in scratch cache for
   hours) and `git commit` at the end of each cycle. Every **6 consecutive dropped probe directions** without a surviving L1
   card count as 1 stall unit toward `stall_limit` (triggering a mandatory Pivot diagnosis when `stall_limit` is reached).
4. **Grow the tree (gap-driven only, no child quota).** Write a child (`funnel.py new --parent <id>`) only when a
   card's review (step 6 or step 8) or L2 check explicitly names an open gap whose resolution would change a design
   decision. Never spawn children to fill a percentage quota (natural generalisations of a parent theorem and extra
   control arms belong as an added line in the parent's 筛选记录, not as new cards). A child states its one decisive
   change from the parent in its first 筛选记录 line (attack the named objection, remove a blocking hidden cost, or
   bring a non-trivial structure from another field). Whenever one idea builds on another, record it as `parent:`. Kill
   a parent when a child subsumes it. A child that only varies a parameter is allowed only when the parent's claim
   predicts a threshold or reversal across it (written before running), and at most two in a row on one branch (Eric
   2026-11-21 / 11-22).
5. **Screen together and reflect** every `screen_every` new cards (default `3` when pre-card gates are active) **or every
   2 hours elapsed since the last screening, whichever comes first** (whenever ≥1 unscreened L1 card exists, plus once
   60–90 minutes before the round's time cap so surviving L1 cards never starve before L2). Rank all active L1 cards by pairwise
   comparison ("which of these two is more worth a long simulation, and why"), once by the runner and once in one
   batched call by a judge from a family other than most of the cards' generators; where the two rankings disagree
   strongly, keep both cards (the best LLM judges match expert pairwise preference only about 73% of the time, worst on
   feasibility: Ideation Arena, EMNLP 2026). Run the depth audit (above) and send failing cards back. Kill
   duplicates and dominated cards; pick at most `l2_per_screen` (default 3) top cards, keeping variety, to enter step 6
   (cross-family novelty & importance pre-screen); spawn children only on parents with a concrete named gap (step 4).
   Then write a reflection line in `runs.md`: death reasons counted; draft counts across `ABSTRACTION.md` layers/open
   problems and open ledgers, and which produced survivors (if ≥60% of drafts sit in one layer while other open layers are
   at zero, the next cycles or pivot move to an untouched open layer first); whether a failure pattern from METHODS §X is
   showing; and an explicit decision for the next cycles (track, method, layer or field). Act on it.
6. **Novelty and why-unsolved pre-screen (before L2 simulation)**, batched per reviewer family for the candidates picked
   at step 5 (by a model of another family than the generator; Claude/GPT cards → Gemini 4 Neon; Gemini cards → GPT-6.2
   Sol or Claude so Astra quota is saved for step 8): search ≥5 closest works across fields by **abstract mathematical
   operator/structure**, not scenario keywords; score **intrinsic importance** ("if nobody had done this before, would
   it merit a strong Transactions paper?") separately from **prior-art occupancy** (a high-intrinsic-value card killed
   by prior art is noted as a positive taste reference and its diagnostic numbers harvested, without running L2);
   restate the claim in plain words with one everyday analogy, calling out common practice disguised in jargon; check the
   **public-pain** condition (≥2 independent groups' published settings show the obstacle; a problem private to this
   project's receiver is killed here) and name the card's **ledger** and whether its threshold is reachable; then:
   - If the abstract operator is **unoccupied**, decide why — **(1a)** nobody noticed, **(2)** noticed but unimportant in
     real systems (e.g. default protocol parameters or a 5-minute 1D parameter sweep already avoid it), or **(3)** noticed
     but blocked or carrying a hidden system cost — with evidence and real-system effect size.
   - If the operator **has prior art in another regime/architecture** **but not in the target setting**, do not kill by
     abstract operator name alone: apply the **Target-Structure Coupling & `naive_port` Test**. Classify as **(1b)
     structural adaptation** when direct basis/operator substitution (`naive_port`, equipped with matched outer harness and
     textbook zero-order calibration) or unmodified module cascade (`A → B`) breaks down due to target-specific structural
     coupling (losing at least the ledger threshold in the project's GATES.md, suffering a complexity-order blow-up, or flipping a design ranking) and
     the redesigned method clears an open ledger (including domain-specific ledgers enabled by `FUNNEL.md`); classify as
     **(2) trivial port ("硬套 / 纯改符号")** if direct substitution works at matched accuracy and complexity order without
     structural redesign.
   - **Anti-false-kill symmetry**: when a card provides executed `naive_port` / MI / complexity numbers, the reviewer may
     NOT kill it before L2 with a hand-waving "adapting from X looks straightforward"; to kill at step 6, the reviewer
     must either cite prior art that already solved the same obstacle in an isomorphic setting or name the concrete
     standard outer/calibration component omitted from `naive_port` (when uncertain, advance to step 7 L2).
   Only **(1a)** and **(1b)** (collectively `(1)`) advance to step 7 (L2 simulation); **(2)** is killed or parked
   immediately (saving L2 compute; in AFDM round 3, 12 of 27 kills died at novelty after an hour of L2 work); **(3)**
   becomes a gap child only if net headroom remains clear. Template: `prompts/novelty-importance.md`.
7. **L2 cheap evidence** on step-6 survivors, within the cap (`FUNNEL.md` may override CPU/GPU caps, e.g. ≤15 min
   lightweight training on `deinlab` for model-driven neural/unfolding cards): **run an oracle (white-box truth) upper-
   bound check first whenever constructible** — if gifting exact auxiliary truth still fails to beat the cost or the
   simplest sane baseline under same total energy/duration, kill at once without patching (re-verify only when strict
   theory strongly contradicts the data, indicating an implementation bug; Eric 2026-11-22). Otherwise run a readout of
   existing data, an estimate/bound, or a small simulation. For a gate candidate, have another family re-derive its key
   number independently. A runner without the project's simulation environment parks the card with `next_cost:
   需本地仿真：<what, estimated cost>`.
   A simulation check follows four rules (first blind cross-family review, 2026-11-21, sent every simulated card back for
   breaking one of them): write the decision rule and any threshold before running; never pick a threshold on the same
   frames you report (hold frames out, or confirm on fresh frames); compare against the reference that matches the
   claim's setting (e.g. a true-delay claim against the true-delay arm); for a "these cases benefit" claim, run the
   alternative action on the same cases to rule out "they were easy anyway". Report counts with an interval when the
   sample is small.
   Result: kill, park with the heavier check and its cost, or gate candidate.
   - **Two-tier pre-registration (`PREDICTIONS_*.md`) — four iron rules**:
     1. *Starting-line, known-channel & matched-control headline*: cross-waveform cards MUST include and inspect **first** both a **known-channel (`True-H`) arm** (if tied, scope claim strictly to channel estimation, never data detection/erasure) and an **unimpaired (`clean` / `C=0`) blind arm**; subtract any unimpaired baseline gap via Difference-in-Differences **`DiD = (err_base - err_new)|_impaired - (err_base - err_new)|_clean >= margin`** (and bound clean false-alarm loss against the unmodified same-waveform receiver — never use two-sided `|clean_diff| <= c` bombs nor blind one-sided passes that hide baseline offsets). **Headline numbers** in the card's opening problem sentence and 去壳 §2 MUST always be reported against the **same-channel, same-prior simplest sane control** (e.g., a full-block multipath baseline rather than an omitted-path per-bin approximation), never inflating headlines against a crippled strawman.
     2. *Dev-calibrated thresholds, never below the card's ledger*: measure physical ceilings/floors and per-dB error slopes (and, for compute cards, same-machine runtimes of the fastest same-accuracy rival) on dev/smoke seeds before freezing constants (never guess `+2.0 dB` under a `-23.5 dB` perturbation ceiling); the primary threshold is at least the card's ledger threshold (Value ledgers above) — never water it down.
     3. *Explicit hypothesis & broken-baseline hygiene*: every `PASS_PRIMARY` clause (≤2 clauses) states *which hypothesis it tests* and *what failing it means*, separating rival baselines (`New - Rival >= margin`) from positive instances of a sufficiency law (any failing instance refutes the law); secondary slices go into `SCOPE_READOUTS`; remove or fix broken baselines (`NMSE > 0 dB` or `FER > 50%` on unimpaired data).
     4. *`PASS_PRIMARY == false` never enters Step 8, and narrowing never bypasses scope or fresh-seed gates*: when `verdicts.PASS_PRIMARY` in `summary*.json` is `false`, the runner MUST set `status: killed` or `status: parked` (enforced by `funnel.py board` inspecting `summary*.json`, and verified directly in `summary*.json` at Step 8 merge) — never narrow the title or downgrade the rubric tier on the same seeds and mark `cross-model review`. Salvaging a real sub-effect requires (a) respecting all hard scope boundaries in `FUNNEL.md` (e.g., never stripping communication metrics from an ISAC card into pure passive radar), and (b) a fresh pre-registration on unseen seeds (`+10000`) clearing an open ledger, at most once.
   - **Pre-run static script & Steelman baseline audit (≤3 min, before any >2 min `deinlab` / M4 Pro run)**: pass the smoke-tested L2
     script and `PREDICTIONS_*.md` to a cross-family read-only reviewer (`gpt-6.2-sol`, `Claude Opus`, or `agy Neon`) checking five items:
     (i) **Matched-harness published & naive-cascade baselines present** — does the script include the strongest **published** baseline in the target setting and the unmodified `naive_port` / `A → B` cascade, all equipped with **matched outer harness, iteration/retry budget, and textbook zero-order calibrations** (never an unpublished cross-paper `A ⇄ B` interface hybrid newly invented by the runner or reviewer; single-pass/uncoded claims use single-pass/uncoded baselines), plus single-stage / coarse-stride checks on multi-stage speed claims and equal-net-throughput baselines on overhead-saving claims? Add missing ones before running;
     (ii) no broken strawman baselines (`clean` `NMSE > 0 dB` or `FER > 50%`);
     (iii) zero side-information leaks (`sigma2`, noise-type labels, true bit-error handoff gating, reading true tx symbols);
     (iv) RNG stream alignment across switches and **true two-block linear convolution** (never single-block circular wrap-around) whenever path delays exceed the cyclic/chirp prefix; and
     (v) sign/energy normalization invariants — **verify any claimed sign or formula bug on a 5-line numerical toy vector before changing code** (round 5 `g02`: existing subtraction left `6.34e-18` bias vs `0.095` flipped).
8. **Cross-model gate** (two-beat `kill-argument` protocol), one batched call per reviewer family for step-7 survivors: send each card and its L2 scripts/
   numbers to a reviewer of a family different from its `generator` (Claude and Gemini cards → `codex exec --sandbox read-only -m
   gpt-6.2-astra` if the card is not `pit` (it would reach L3 and the owner), `gpt-6.2-sol` if it is `pit`, the two
   standing in for each other, then Claude (not for Claude cards) or Neon; GPT cards → Gemini 4 Neon via agy). For every
   non-`pit` candidate, require two explicit beats: **Beat 1 — ≤200-word Hostile Rejection Memo** (the
   sharpest reviewer-2 kill case attacking novelty, unrun cheap baselines, and attribution leaks) followed by **Beat 2 —
   Code, Executed-Data & Residual-Value Audit** (checking source lines, RNG pairing, numerical invariants, the four simulation rules,
   and whether the evidence-consistent residual claim still clears an open ledger over the matched-information control, without inventing unexecuted numbers), ending in `VERDICT: PASS / KILL / REVISE` (plus `WORTH_DOING_AFTER_NARROWING: YES / NO` whenever the card narrowed its claim, dropped a sub-claim, or downgraded its rubric tier; `NO` blocks `L3` promotion and `target_ready` counting even if wording matches data).
   - **`REVIEWER_BIAS_GUARD` (zero-coaching adjudication)**: when Beat 1 and Beat 2 run in separate sessions, the Beat-2 prompt may contain **only** the read-only file paths, the Beat-1 rejection memo verbatim, and the neutral output schema. Never inject executor defenses, parenthetical baseline excuses, scope-narrowing escape hatches, or softened definitions of `PASS` ("pass with wording edits") into the prompt; any `major` or `critical` `still_unresolved` point on a retained claim precludes `PASS`.
   Cards finishing mid-cycle wait for the next screening batch. Record reviewer, model and verdict in the
   card. PASS (with `WORTH_DOING_AFTER_NARROWING: YES` when narrowed) → L3 (a `pit` premise check reports a one-line boundary note to Eric rather than masquerading as a new
   algorithm idea, and is not counted as an idea L3); KILL → killed; REVISE → gap child or back to L2. With no second family available, follow the out-of-
   quota rule above. (If a card's L2 was already pure arithmetic completed before step 6, steps 6 and 8 may merge into
   one call.)
9. Run `board`; append progress to the round's line in `runs.md`; commit; continue.

**Pivot** when `stall_limit` deep ideas in a row produce no new L2 candidate. Do not stop. Write a pivot note in
`runs.md`: diagnose the stall with METHODS §X (crowded neighbourhood, circling, self-made problem), then make one change
bigger than switching lenses: move up or down an abstraction layer (your decomposition, or `ABSTRACTION.md` §2); go to an analogous field (yours or §3)
and bring back how it solves the problem; switch track (adjacent, explore, pit); take an open problem from §4 not touched
this round; harvest anchors from the limitations sections of 10–20 recent papers; or revisit killed cards for a clearly
different angle (a new child, not a revival). Reset the stall count and count the pivot. If a pivot teaches something
about the project's structure, revise `ABSTRACTION.md` and say so in the pivot note.

Context and subagents. Long rounds outgrow any context window, so the harness will compact; recall also degrades in very
long contexts, and ideas written next to all earlier ideas drift toward them. Two rules:
- **Memory lives in files.** After a compaction or restart, do not continue from a vague memory: re-read `FUNNEL.md`,
  `BOARD.md` and the last reflection, pivot and lesson lines in `runs.md`, then go on.
- **Fresh-context workers only when they pay.** By default the runner thinks its own ideas in its own context (cheaper:
  it reuses the prompt cache). Hand one idea to a fresh worker only when one of these holds: the runner has thought eight
  or more ideas in its current context; the last reflection flagged circling or a crowded neighbourhood; or the idea is
  a pivot into a new field where fresh eyes matter. Hand literature reading to a cheap worker when a check needs more
  than three papers read. Caps per round (`FUNNEL.md`): `max_idea_workers` (default 10) and `max_lit_workers`
  (default 10); never nest workers; at most two running at once. Stop-loss: if the first four worker ideas of a round
  all die at L1 or are dropped, stop using idea workers for the rest of the round. Give workers a short brief with a
  fixed opening (so repeated briefs share a cached prefix) and the variable assignment last. Log every worker use in
  `runs.md` (profile, purpose, outcome) so the next round can judge whether they paid.

External models: criticism & Steelman baselines, not stateless one-shot idea generation. Across AFDM rounds 5–6, stateless
single-turn external generation went `0/23` (`0/20` blind in round 5 + `0/3` gap-seeded in round 6: `Astra` and `Opus` all
`DROPPED`), because a single-turn call cannot iteratively pivot after hitting a strong baseline, yet proved lethal at
assembling strongest prior-art combinations (`Zhidkov + Nassar EM`, `0.75` Rician weighting, unconstrained bit-flip
hill-climbing). Therefore:
- **Scarce external models (`GPT-6.2 Astra / Sol`, `Claude Opus`) do NOT run stateless one-shot idea generation.** Spend their
  quota strictly on: (a) per-draft zero-jargon prior-art checks (`Sol`, ≤10/round on a Gemini runner), (b) Step 6 novelty &
  importance pre-screens, (c) Step 7 pre-L2 **Steelman `naive_port` baseline construction + static code audit**, and (d) Step 8
  final gates.
- **Cross-family diversity comes from isolated parallel runners (`l` Claude + `g` Gemini)**, or, when a non-Gemini runner runs
  solo without `g`, one optional sandboxed `agy` Gemini Neon/Carbon slot (`~/.local/bin/agy -p "<prompt>" --model gemini-4-neon-high --sandbox --add-dir <skill dir> --output-format json --print-timeout 0`, resuming via `--conversation <id>` if needed).
  When `l` and `g` run in parallel, disable `l`'s background `agy` generator and skip mid-round cross-imports so each family
  explores independently without context pollution or diversity collapse ("Diversity Collapse in Multi-Agent LLM Systems",
  arXiv 2604.18005); merge and inspect `summary*.json` `verdicts.PASS_PRIMARY` at round end.

Model roles (defaults; `FUNNEL.md` may override). Use each model where it is strong, and keep every verdict in a family
other than the card's generator:

| Step | Default | Why |
|---|---|---|
| Main runner `l`: choosing problems, cross-layer & closed-form framing, Step 8 gate | Claude (`Devin` Fable 5.2 Fusion high) | sets direction and tone; owns `BOARD.md` |
| Parallel runner `g` (or solo `l`'s external slot): cross-domain analogies, physics-driven unfolding | Gemini 4 Carbon / Neon high (`agy`) | broadest world knowledge, fast NumPy/PyTorch probes |
| Pre-card zero-jargon prior-art gate (on `g` drafts) | GPT-6.2 Sol high (≤10/round, then Claude Opus) | per-draft check before card creation |
| Step 6 pre-L2 novelty + intrinsic-value screen | Claude / GPT cards → Gemini 4 Neon high; Gemini cards → GPT-6.2 Sol high (or Claude Opus) | catches prior art and unconstrained-climb baselines before L2; saves Astra for step 8 |
| Step 7 pre-L2 Steelman baseline & static code audit | GPT-6.2 Sol high (or Claude Opus); `agy` Neon on GPT cards | adds missing strongest prior-art combo, blocks broken baselines & leaks |
| Step 7 L2 small code runs | the runner, or GPT-6.2 Sol | cheap execution |
| Pairwise ranking pass (volume) | Gemini 4 Hydrogen high; GPT-6.2 Sol when most cards are Gemini's | cheap; the ranking is advisory (judges match experts about 73%) |
| Step 8 post-L2 gate | Claude and Gemini cards → GPT-6.2 Astra high if not `pit`, GPT-6.2 Sol high if `pit` (each other's fallback, then Claude for non-Claude cards, then Neon); GPT cards → Gemini 4 Neon high; unknown family → the same GPT choice plus Neon | cross-family audit of L2 scripts, baselines and attribution; Astra only where a card may reach the owner |
| 白话与类比 on L3 cards (the ones Eric reads) | Gemini 4 Hydrogen high | plain language is a Gemini strength and Hydrogen is cheaper |

Reasoning effort & `Carbon` vs `Neon (xhigh)` (Eric 2026-11-27, capability-first ignoring price): `Carbon` is the heavy pre-training flagship (slower decode, broader prior/invariant capacity) — prefer `Carbon (high)` when framing open-ended problems, building physical models, deriving first-pass closed-form theorems, or writing tightly coupled math operators without a fast external verifier; `Neon` is the high-throughput agentic model — prefer `Neon (xhigh)` when iterating against a locked fast verifier (`H-*.py --mode dev`, finite-difference gradient checks, unit tests), eliminating tail cases, bug-hunting, or driving multi-tool pipelines where more real closed-loop runs per wall-clock hour plus deep explicit branch search win.

Anchors (every card needs at least one, with its source): **A** a limitation or open gap triangulated across ≥2 recent
papers — or 1 recent paper plus an executed probe whose gap has a CI lower bound above 0 (GATES.md §2) — found with a search tool in this round, never from memory or
a single throwaway "future work" line alone (CCF `literature-grounded-evolution`); **B** a number and file path from this
project's results (an anomaly, a genie or ceiling gap); **C** an assumption most papers make plus evidence of the real
condition (standard, measurement, hardware); **D** two works or communities holding halves of an answer that do not cite
each other. At most three cards per anchor; cover at least three anchor types per round.

Lenses: ARIS's five structural-gap lenses — method-transfer (works in A, untried in B), contradiction, untested
assumption, scaling regime, diagnostic (a question nobody asked) — plus the toy-setting lens: where the problem is easy,
which one ingredient makes it easy, and what could replace that ingredient in the real setting. Optional: the patterns
in `~/.claude/skills/idea-spark/references/ideation-patterns/` when installed.

## Eric's marks and after

He writes in `eric:` one of `继续`, `停`, `改：<what>`. On the next session, apply the marks: 停 → `status: killed`
(reason: Eric); 改 → child card or back to L2; 继续 → `status: promoted`, then (optionally tightening the method and
ablation matrix via `research-refine` / `experiment-plan`) propose a Trellis task (ask before creating
it, following the project's own rules) and write the task link in the card.

## Where it runs

- **One agent, locally**: any tool with file access runs a whole round in the project folder.
- **Several runners at once** (e.g. local and cloud): each runner uses its own `--runner` letter for new cards and works
  only its share of anchors and lenses as `FUNNEL.md` assigns; it edits only cards carrying its own letter, plus any
  older cards `FUNNEL.md` hands to it. After an import, the next joint screening compares all runners' cards and merges
  duplicates. Prefer a different model family per runner: generators fail differently and the union keeps one model's
  taste from capping the pool (ARIS `idea-creator` Phase 2 brainstorms with two external models for this reason); the
  gate then sends each card to a family other than the one that generated it.
- **Cloud and local together** (when `FUNNEL.md` sets `cloud_repo`): a cloud agent (e.g. Devin Cloud) clones that repo,
  reads this protocol from the copy the sync puts at `.sync/idea-funnel/`, runs steps 1–4 and 6 on its own machine
  (L2 small runs on its CPU with the project code), commits only files under the funnel folder to the branch
  `funnel/<round-id>` and pushes; it never edits other files and never pushes elsewhere. It leaves gate candidates at L2
  with `next_cost: cross-model review`. The local side imports the branch with
  `scripts/import_branch.sh <bare repo> <branch> <local funnel folder>`, runs the gate (step 5), runs anything that needs
  machines only reachable locally, applies Eric's marks and handles promotion. The repo must be refreshed from the
  local state at the start of each round, under whatever sync rule the project sets.

## Phrases and reporting

Phrases Eric may use in any tool: "idea funnel 跑一轮" (run a round), "看板" (run `board` and summarise), "我看完了"
(apply marks), "导入云端结果" (import a cloud branch). Report in plain Chinese: ideas thought through, dropped drafts and
kills grouped by reason, cards at L3 with one line each, parked cards with the heavier check and its cost, budget used.
Never present a card as validated beyond its layer. Tools without file access (web chat): paste this file, `FUNNEL.md`
and `BOARD.md`; ask for complete cards in the template format; save them into `cards/` and run `board` locally.

exec
/bin/zsh -lc 'cat /Users/guoyikun/.codex/skills/research-checkpoint/SKILL.md' in /tmp/codex_empty
 succeeded in 0ms:
---
name: research-checkpoint
description: Use at four moments in any research project — (1) before freezing an experiment protocol or launching a pre-registered run, (2) before reporting results or writing/accepting a result card, (3) when a result contradicts expectation or you are about to explain a result, (4) when choosing or changing research direction or the paper's main line. Gives a short checklist for each moment.
---

# Research checkpoint

These are short checklists. Do the one for the current moment, write its answers into the artifact (protocol, card,
report or decision brief), then continue. Background: `../../docs/methods-handbook.md`
and `../../RULES_MAP.md` (relative to this skill's source directory; resolve its symlink first).

## 1. Before freezing a protocol or launching a pre-registered run

1. **Competing hypotheses.** Write down 2–3 alternatives and what each predicts for every arm. If all of them predict the
   same thing, the experiment cannot discriminate: redesign or drop it.
2. **Design validity, four questions.**
   - (a) Does each contrast change exactly one factor? If the conclusion will credit a component (a term, a module, a prior),
     is there an arm that removes it entirely, and is the simplest baseline in? If not, write why. The external design review
     (item 5) checks this too. Handbook A12.
   - (b) Leverage: from existing data or gate units only, is the expected difference clearly above noise? If a hypothesis
     predicts no difference, write an equivalence prediction.
   - (c) Statistical unit: cluster at the level where randomness is shared.
   - (d) What exactly does every proxy or oracle mean?
3. **Premortem.** If the result came out opposite to expectation, what is the most likely reason, and does the design
   already rule it out?
4. **Prediction ledger.** Record your own predictions with probabilities.
5. If the conclusion will be stated as a **mechanism**, get one short external review of the design and decision rule,
   using a different model, before freezing.
6. Verify every gate statement against the code. Commit before running. Run long jobs as one unattended chain with a cost
   stop and a DONE/STOPPED status line, and do not poll.
7. Optional, judge per case: would a small slice answer the decision question earlier? If the run is costly or its
   answer may change the plan, offer a staged look (pilot slice where events are dense, stop at the first useful result,
   report). Not for confirmatory claims. See `docs/methods-handbook.md` B8.

## 2. Before reporting results or writing a result card

- Report in three layers:
  1. observation (numbers);
  2. pre-registered verdict, stated as frozen and never relabelled;
  3. candidate explanation, marked *untested* with an H/M/L confidence.
- Credit an effect to a component only against a neutral control (its removal or the simplest working baseline), and only
  if the comparator is not worse than no intervention; otherwise say "A beats B", not "X causes it". When removal is
  ill-defined, say why and use the simplest working baseline.
- Say "unified", "proven" or "refuted" only after a pre-registered or prospective test has passed.
- Correct earlier findings with explicit correction notes; never rewrite them silently.
- Score the prediction-ledger entries for this run.
- Before writing shared records (IDs, state files, indexes), check what is already there.

## 3. When a result contradicts expectation

1. **Audit before explaining**: check data consistency across experiments, confounds and the statistical unit. If the
   surprise is a difference between two pipelines, first list every stage that differs and toggle the unintended ones
   (handbook B9).
2. Offer at most **one** new explanation, together with its cheapest falsifying test. Do not stack explanations on
   untested ones.
3. Optionally, ask a different model for up to two explanations without showing it yours, then compare.

## 4. When choosing or changing direction or the main line

1. Write your own assessment and commit it first.
2. Ask a different model for an independent assessment. Give it an input bundle: the goal, the primary evidence (result cards
   including drafts, open anomalies, the negative-results ledger) and nothing of your assessment or framing. It states the
   problem in its own words first, and gives at least one rival explanation that needs neither the main component nor the
   main claim. Trigger an extra outside audit on events, not on a calendar: a premise of the main claim is falsified, the
   claim survives only by narrowing twice, an unexplained tie or reversal stays open, and once before writing starts.
   Choose the model by capability for the task.
3. When you relay other models' analyses, list each source's own conclusion and every point with its source, and state
   adopt / modify / reject with a reason before merging; afterwards check that every point appears or is marked rejected.
   Then make the divergence table. The user decides. Do not run multi-round debates.
4. Value decisions (starting a line, changing direction, calling a result Transactions-level or a principle), handbook A13:
   - Headroom first: in the target regime, measure the simplest sane baseline, our method and a genie or bound. Look for a
     principle only where the baseline is clearly short of the genie and fails for a nameable reason.
   - Who already does it: a table of the 5–10 closest papers, one plain sentence each with equation or section location;
     the user spot-checks two rows against the source. A "nobody does X" claim lists its search terms and the three closest
     papers.
   - Case for and case against, by two different models from the same bundle, each citing checkable evidence and stating
     what would change its mind. A third pass names only the 1–3 factual cruxes and the cheapest check for each. Decide by
     checking the cruxes, not by which case reads better. Offer 「白话」 for all three.
   - A "no" parks the idea in the open-threads list with a revival condition; a "yes" passes a cheap kill test before
     large investment.
   - Suggest showing the three plain sentences to the advisor or a senior student.
   Not for routine experiments, status reports or small decisions inside a settled direction.
5. Use the top-level checks: importance (Hamming), feasibility × interest (Alon), Heilmeier questions, and the outside
   view (base rates).
6. Every recommendation gives the strongest alternative, the evidence that would change it, and a confidence level.

exec
/bin/zsh -lc 'pwd
ls -la
ls -la /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g
wc -l /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/{GATES.md,cards/I-20261205-g01.md,r22/PREDICTIONS_I-20261205-g01.md,r22/l2_I-20261205-g01.py,r22/out_g02/summary_I-20261205-g01.json,r22/out_g02/l2_g02.log}' in /tmp/codex_empty
 succeeded in 0ms:
/private/tmp/codex_empty
total 0
drwxr-xr-x@    2 guoyikun  wheel     64 Dec  5 00:21 .
drwxrwxrwt  1144 root      wheel  36608 Dec  5 01:08 ..
total 576
drwxr-xr-x@ 27 guoyikun  staff     864 Nov 22 01:07 .
drwxr-xr-x@ 12 guoyikun  staff     384 Nov 28 22:39 ..
-rw-r--r--@  1 guoyikun  staff      92 Nov 22 01:07 .git
-rw-r--r--@  1 guoyikun  staff    1532 Nov 22 01:07 .gitignore
-rw-r--r--@  1 guoyikun  staff     323 Nov 22 01:07 .prettierignore
drwxr-xr-x@  9 guoyikun  staff     288 Nov 22 01:07 00_Inbox
-rw-r--r--@  1 guoyikun  staff       0 Nov 22 01:07 ACM_IO_Templates.md
-rw-r--r--@  1 guoyikun  staff     834 Nov 22 01:07 AGENTS.md
-rw-r--r--@  1 guoyikun  staff   18549 Nov 22 01:07 CHANGELOG.md
-rw-r--r--@  1 guoyikun  staff    6550 Nov 22 01:07 CLAUDE-BOOTSTRAP.md
-rw-r--r--@  1 guoyikun  staff    8875 Nov 22 01:07 CLAWDBOT_SETUP_COMPLETE.md
-rw-r--r--@  1 guoyikun  staff    2284 Nov 22 01:07 CONTRIBUTING.md
-rw-r--r--@  1 guoyikun  staff       0 Nov 22 01:07 CSDN文章.md
-rw-r--r--@  1 guoyikun  staff    1076 Nov 22 01:07 LICENSE
-rw-r--r--@  1 guoyikun  staff   14166 Nov 22 01:07 README.md
-rw-r--r--@  1 guoyikun  staff   10420 Nov 22 01:07 SECURITY_CONFIG_COMPLETE.md
-rw-r--r--@  1 guoyikun  staff    7995 Nov 22 01:07 SETUP_SUMMARY.md
-rw-r--r--@  1 guoyikun  staff    3417 Nov 22 01:07 WEEKLY_REVIEW.md
-rw-r--r--@  1 guoyikun  staff   11867 Nov 22 01:07 _GLOBAL_CONTEXT.md
-rw-r--r--@  1 guoyikun  staff    3710 Nov 22 01:07 _Projects_Index.json
-rw-r--r--@  1 guoyikun  staff     594 Nov 22 01:07 clawdbot.local.json.example
-rwxr-xr-x@  1 guoyikun  staff    2656 Nov 22 01:07 install.sh
-rw-r--r--@  1 guoyikun  staff  158778 Nov 22 01:07 package-lock.json
-rw-r--r--@  1 guoyikun  staff    3070 Nov 22 01:07 package.json
-rw-r--r--@  1 guoyikun  staff       0 Nov 22 01:07 三种入市策略类型.md
-rw-r--r--@  1 guoyikun  staff       0 Nov 22 01:07 头寸规模决定.md
-rw-r--r--@  1 guoyikun  staff       0 Nov 22 01:07 波动性止损.md
      79 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md
      70 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261205-g01.md
      69 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/PREDICTIONS_I-20261205-g01.md
    1391 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py
    5290 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json
      86 /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/l2_g02.log
    6985 total

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc 'nl -ba GATES.md
nl -ba cards/I-20261205-g01.md
nl -ba r22/PREDICTIONS_I-20261205-g01.md' in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas
 succeeded in 0ms:
     1	# 门槛（唯一出处，v3，Eric 11-30 批准，12-03 定 A 列）
     2	
     3	两档目标（Eric 11-30）：**A 档**＝中上 Trans 一类，是主目标。**S 档**＝SOTA 或原理级，是惊喜，照常读出，不因 A 档降级。
     4	修改：门槛只由 Eric 在两轮之间改；改前用 §8 前瞻检验的已有判例重放。其他文件只放指向本文件的指针。按 v2 预注册的判决不改标。
     5	
     6	## 1 对手规则（两档相同）
     7	- 对手是已发表的最强方法，要满足：
     8	  - 给它同样的信息；
     9	  - 按 R1 调参，最优点在网格边上就外扩；学习类对手要训到验证曲线走平，或用原文的训练预算；
    10	  - 配平资源：同开销、同总能量、同时长；
    11	  - 按 R3 给对等的迭代反馈。
    12	- 没有同设定的已发表方法时，再加一条教科书钢人。外围标配要对等装上，但核心模块不得现场缝合多篇论文。
    13	- 有作者代码就钉住提交号直接用；没有代码时，由另一家族的模型审适配和调参表。
    14	- R2：信道、功放工作点、视距或非视距、预补偿残余，都要先给出 3GPP 或文献出处，再锁台。
    15	- R4：主张归功于某个模块，先在开发集上把它换成经典对应物做单因子对照。
    16	- R5：PRE_REG 写一道开发集闸门，用同一尺寸；闸门不过就不锁台、不跑 holdout。
    17	- 跨波形：A 档不要求净赢主流波形，但要同跑主流波形并如实报告（Eric 11-30）。
    18	
    19	## 2 顺序规则
    20	第一个探针看到 CI 下界大于 0 的差距后，第二个探针必须跑最接近的已发表方法，并读完最接近 3 篇的正文。这一跑计入本轮时间。
    21	
    22	## 3 建台前四问（无卡片或题单行不上 deinlab；草稿探针例外见 FUNNEL）
    23	1. 对手按第 1 节配满之后，差距还剩多少？
    24	2. 资源对齐了没有？
    25	3. 用白送真值或已知支撑的半盲上界，减去配满对手的表现，余量不到该账本的 A 尺寸就杀。这一步回答对手缺的是信息还是努力。
    26	4. 有没有单篇先例？按数学形式跨领域查。
    27	
    28	## 4 尺寸表
    29	判定方式：点估计跨过门槛，且配对 95% CI 下界跨过底线。样本量在跑前按开发集离散度估好，使 CI 半宽 ≤ 门槛距离的 25%。
    30	
    31	| 账本 | A | S（点估计 / CI 下界） |
    32	|---|---|---|
    33	| 性能（SNR） | ≥ +0.75 dB / ≥ +0.50 dB | ≥ +1.50 dB / ≥ +1.00 dB |
    34	| 地板倍数（对手在 ≥5 dB 范围内停在 FER ≥1e-2，或失锁；不加开销） | ≥ 2.5× / ≥ 2.0× | ≥ 5.0× / ≥ 3.5× |
    35	| 检出率（等虚警） | ≥ +8 pp / ≥ +5 pp | ≥ +15 pp / ≥ +10 pp |
    36	| 传统算力（对手为同精度 ±0.2 dB 的最快已发表算法，同机同线程） | ≥ 2.0× / ≥ 1.5× | ≥ 5.0× / ≥ 4.0× |
    37	| 神经摊销算力（含训练） | ≥ 8× / ≥ 6× | ≥ 20× / ≥ 15× |
    38	| 跨层倒挂 | 单测更优的部件进闭环后亏 ≥0.5 dB，且按闭环设计的方案胜单测最优组合 ≥0.8 dB（0.05 bit/sym 只在改变支持的工作模式时算） | 未设，只经原理项进 S |
    39	| 开销 / 硬件 / 去先验 | 同 FER（±0.2 dB）省 ≥15% 开销；或硬件有具体节省且同分集；或去掉不现实的先验，距"给了先验"的接收机 ≤0.5 dB，且最强无先验法亏 ≥1 dB | 未设，只经原理项进 S |
    40	| 贴近上界 | 距同开销白送真值上界 ≤0.5 dB，配满的最强对手距上界 ≥1 dB，对它的配对差 CI 下界 > 0 | 未设，只经原理项进 S |
    41	| 紧界与分界 | 零拟合判据在新点上预测翻转（误差 ≤20% 或 1 dB，总摆幅 ≥1 dB）；或证明的定律迫使离散的设计改变；界收紧只在改变设计或可行性决策时算 | 未设，只经原理项进 S |
    42	
    43	A 档另需：
    44	- 新颖性：Level 1 杀；Level 2 只有正面胜过最近的那篇先例才放行。
    45	- 能写出一句 delta，并有一条机制解释。
    46	- 结论在一段合理的参数范围内成立。
    47	
    48	S 读数分两项，各自记录，过一项即 S 候选：
    49	- **尺寸**：达到上表 S 列，记为 SOTA 级。
    50	- **原理**：有零拟合的闭式支点，或有迫使离散设计改变的定律，并在 ≥3 组真实工况上与蒙特卡洛一致（界差 ≤0.5 dB，边界误差 ≤20%），记为原理级。
    51	
    52	神经卡附加门（两档相同）：
    53	- 建台前先测已知支撑的半盲上界；
    54	- 三臂归因，白盒结构的净贡献 ≥50%；
    55	- 未见分布、零重训，配对 CI 亏损上界 ≤0.5 dB。
    56	
    57	## 5 出口
    58	- 杀：记死因。
    59	- 停放：写明复活条件。
    60	- A 或 S 候选：最多做一次预注册确证跑，然后冻结进候选池等 Eric 挑；之后的对照只写进局限栏。
    61	- `PASS_PRIMARY == false` 就杀或停放。
    62	- "差一点"：其余各项都以 ≥2× 余量通过，未过项距门槛 <10%，红线零违规。交 Eric 选：收窄、最后一次确证跑，或放弃。每张卡只许收窄一次。
    63	- 红线：
    64	  - 原图正常点要先复现对上；
    65	  - 不偷读真值，各臂初始化对称；
    66	  - 感知检测按等虚警比较，省开销按等净吞吐比较，组合方案做单部件消融；
    67	  - `false` 当场结案。
    68	
    69	## 6 停止条件与健康读数
    70	- 每轮末记录：进卡数（按输入类型分开：锚定论文、自由切口）、死因分布、死前耗时、A 通过数、S 通过数。
    71	- 从第 22 轮起计数，连续 3 轮无 A 通过就暂停漏斗，交 Eric 复盘出题输入。
    72	
    73	## 7 大小上限（`funnel.py board` 检查，超限即报错，不出看板）
    74	GATES.md ≤ 6 KB · FUNNEL.md ≤ 8 KB · LESSONS.md ≤ 12 KB · 当轮提示（第 20 轮起）≤ 8 KB（同一轮多份提示合计）。每加一条规则，就删一条。
    75	
    76	## 8 校准、前瞻检验与停放卡复审
    77	- A 列是政策选择：论文校准未成（`calibration/ext/RESULT.md`），草案出自未看池内读数的 GPT-6.2 Sol；"贴近上界"由 Eric 提出，数值沿用去先验行。
    78	- 前瞻检验：前 3–5 个 A 通过项，各请一位懂行的人盲答"值不值得写成 Trans"；Eric 只计有把握的票。多数嫌增益小，就抬高该行。
    79	- 停放卡复审的入围规则：待写，必须先于名单提交。
     1	---
     2	id: I-20261205-g01
     3	title: 双谱Loewner约简加速1-bit ISAC波形优化
     4	parent: 
     5	generator: gemini-4-neon-xhigh
     6	track: explore
     7	layer: L2
     8	status: active
     9	anchor_type: D
    10	value: 3
    11	next_cost: "Step 8 跨家族终审（gpt-6.2-sol，两拍击杀协议 + 原始 L2 JSON 复算）"
    12	eric: 
    13	updated: 2026-12-05
    14	---
    15	
    16	## 问题（一句话）
    17	在 1-bit ADC MIMO-ISAC 的 Bussgang 克拉美–罗下界（CRB）联合通信 SEP 波形优化（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2, Apr 2026`）中，信号依赖的 1-bit 量化噪声项 $(\frac{\pi}{2}-1)\operatorname{diag}(\tilde{\mathbf{X}}\mathbf{C}_{aa}\tilde{\mathbf{X}}^H)$ 将全部 $N_r$ 根接收天线与 $L$ 个时隙耦合进 $(N_r L)\times(N_r L)$ 矩阵求逆，令原文 `ADMM-MMCF`（扩展目标 ET）与 `ADMM-MMPGD`（点目标 PT）每内步复杂度高达 $O((N_r L)^3 + N_r^3 N_t L^2)$ 而被困在 $L=20$ 短帧；如何在**零近似误差**（相对原 CRB 与梯度误差 `< 1e-14`）且等精度（`±0.01 dB`）下，将 ET 每次求值与解析梯度压至 $O(N_t^2 L + N_t^3 + N_r N_t^2)$、将 PT 压至 $O(N_t L)$，并在单线程下相对已发表原文提速 `>500×`、相对最强未发表向量化 Kronecker-Woodbury 钢人亦提速 `2.6×–10.4×`？
    18	
    19	## 白话与类比
    20	用 1-bit ADC（只有正负号比较器）做雷达+通信一体化接收机极其省电，但代价是量化误差的方差不再是固定白噪，而是随每个时刻的回波信号功率实时变化。在无穷精度雷达里，扩展目标的 CRB 只依赖 $N_t\times N_t$ 发射波形协方差矩阵 $\mathbf{X}\mathbf{X}^H$，算起来毫秒级；可一换上 1-bit ADC，Bussgang 线性化矩阵 $\mathbf{M}(\mathbf{X})$ 里多出了一项逐时隙、逐天线的信号依赖对角噪声，把 $N_r$ 根接收天线和 $L$ 个时隙死死拧成一个 $(N_r L)\times(N_r L)$ 的稠密大矩阵。哪怕是 $32\times 64$ 阵列配 $L=64$ 时隙（典型多载波 OFDM/AFDM 帧长），这个矩阵也是 $4096\times 4096$，每次求逆就是 687 亿次运算，原论文算法每帧要算几十分钟。
    21	
    22	我们的发现是：只要接收阵列通道增益校准一致（即常规 ULA/UPA/指数/Toeplitz 相关阵满足 $\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$），那项讨厌的非线性 1-bit 对角量化噪声竟然与接收特征基 $\mathbf{I}_L\otimes \mathbf{U}_R$ **精确对易**。把接收相关阵做一次离线特征分解后，$(N_r L)\times(N_r L)$ 矩阵自动裂成 $N_r$ 个共享同一对角阵 $\mathbf{D}(\mathbf{X})$ 的小块；再用 Woodbury 把 $L$ 维压进 $N_t$ 维，惊人的是这 $N_r$ 个小块共享**完全同一个** $N_t\times N_t$“量化饱和格拉姆矩阵”$\mathbf{S}(\mathbf{X}) = \sum_{\ell=1}^L \frac{\tilde{\mathbf{x}}_\ell \tilde{\mathbf{x}}_\ell^H}{\alpha_q\|\tilde{\mathbf{x}}_\ell\|_2^2+\beta_v}$！因此哪怕钢人已经想到用 Kronecker+Woodbury 并在 C/LAPACK 里批处理求解 $N_r$ 个 $N_t\times N_t$ 线性方程（$O(N_r N_t^3)$），我们只需对 $\mathbf{S}(\mathbf{X})$ 做**单次** $N_t\times N_t$ 特征分解，全部 $N_r$ 个模态就同时退化成标量有理函数 $\phi(\mu_t)=\sum_r \frac{\lambda_r^2\mu_t}{1+\lambda_r\mu_t}$；再借助谱微积分中的 **Daleckii–Krein 差商 Loewner 矩阵** $[\mathbf{L}_\phi]_{i,j}=\sum_r \frac{\lambda_r^2}{(1+\lambda_r\mu_i)(1+\lambda_r\mu_j)}$（天然无奇点、半正定、单次秩-$N_r$ GEMM 算出），即可一步吐出机器精度 `1e-15` 的精确 Wirtinger 梯度。顺带还用 2D 接收子空间秩-3 恒等式把点目标 PT 从 $O((N_r L)^3)$ 一步塌缩到 $O(N_t L)$，并用 4–6 步精确向量化半光滑牛顿把原文 $O(KL\log L)$ 排序投影压到 $O(KL)$。
    23	
    24	## 锚点（出处）
    25	- **锚点 D（近期 2026 顶组论文精确算力瓶颈）**：`Q. Lin, H. Shen, W. Xu (IEEE Fellow), and C. Zhao, "CRB-Based Waveform Optimization for MIMO ISAC Systems With One-Bit ADCs," arXiv:2604.07150v2, Apr. 2026`，Sec. III–V 式 (18)–(23)、(47)–(56)、Appendix B–C 及 Fig. 3–7（明确报告 PT `ADMM-MMPGD` 为 $O(I_o I_i (N_r L)^3)$，ET `ADMM-MMCF` 为 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，全篇仿真受限于 $N_t=N_r=16, L=20$）。
    26	- **红线 1 原图正常点复现核验**：L1 探针（`ideas/r22/probes/g02_1bit_isac_ds_loewner_probe.py` 及核验脚本）完整复现 `Lin'26`：(a) **Fig. 4b & Fig. 7b**（$N_t=N_r=16, K=4, L=20$, 16-QAM $\varepsilon=10^{-2}$, $\mathrm{SNR}=30\text{ dB}$）：可行收敛 `res=9.6e-6`, `viol=4.8e-4`, 归一化 1-bit ET CRB = **`-5.761 dB`**（与原文 Fig. 4b/7b 吻合）；(b) **Fig. 6**（纯感知 ET, $\mathrm{SNR}=0..40\text{ dB}$）：`-0.919 / -2.725 / -4.929 / -5.885 / -6.095 dB`，复现高 SNR 量化饱和平台，且由双谱定理导出的闭式等时隙注水（`0.58 ms`）与 100 步无约束优化仅差 `0.00017–0.059 dB`；(c) 相对原文稠密 $(N_r L)\times(N_r L)$ 公式的机器精度误差：ET CRB `2.62e-15`、梯度 `3.1e-15`（中心差分 `5.94e-9`）、PT CRB `1.86e-16`。
    27	
    28	## 去壳三句
    29	1. 谁真卡住了（点名现在的做法或论文）：`Lin, Shen, Wei Xu & Zhao (arXiv:2604.07150v2, 2026)` 首次给出 1-bit ADC MIMO-ISAC 的 Bussgang 扩展目标与点目标 CRB 波形优化算法 `ADMM-MMCF` / `ADMM-MMPGD`，但每内步需稠密求逆 $(N_r L)\times(N_r L)$ 矩阵并构造 $O(N_r^3 N_t L^2)$ MM 代理矩阵，在 $16\times 16, L=20$ 单帧就要 `5.42 s`，到 $32\times 64, L=64$ 更是需要数十分钟，彻底封死多载波（OFDM/AFDM）长帧与大规模阵列部署；即便是未发表的强钢人——先做接收特征分解+Woodbury 并在 C/LAPACK 里批处理求解 $N_r$ 个 $N_t\times N_t$ 方程（`KW-Batched-ADMM-BB`）——复杂度仍含 $O(N_r N_t^3)$ 因子，在大规模接收阵列下迅速拖慢。
    30	2. 解决了会改变什么设计决定；换成最朴素但不犯傻的做法，损失多大：让 1-bit ADC MIMO-ISAC 的精确 CRB 波形优化从 $L=20$ 单载波离线仿真突破到 $N_t=32, N_r=64, L=64..128$ 的 **`10–35 ms`** 在线实用级，直接解锁多载波 OFDM/AFDM 长帧 1-bit ISAC；同时给出纯感知 1-bit ET CRB 的亚毫秒闭式注水全局解，解析揭示 `Lin'26` Fig. 6 随机共振饱和机理。换成最朴素的无穷精度 CRB 波形（`Lin'26` Baseline I/II），高 SNR 下随机共振退化严重；换成发表版 `Lin'26 ADMM-MMCF` 在基线 $16\times 16, L=20$ 慢 **`528×`**（`5419 ms vs 10.26 ms`）；即使换成最强未发表向量化 LAPACK 批处理钢人 `KW-Batched-ADMM-BB`（并白送我们的 $O(KL)$ 精确半光滑牛顿 SEP 投影），在 `16×16 L=20`、`16×32 L=32`、`16×64 L=64`、`32×64 L=64`、`32×64 L=128` 仍分别慢 **`2.64× / 3.80× / 5.53× / 10.38× / 8.40×`**（同 `nCRB` 精确到 15 位有效数字）。
    31	3. 难处的结构是什么（为什么现有办法过不去；有思路的话，靠什么让难处消失）：难处在于 1-bit Bussgang 对角量化噪声项 $(\frac{\pi}{2}-1)\operatorname{diag}(\tilde{\mathbf{X}}\mathbf{C}_{aa}\tilde{\mathbf{X}}^H)$ 破坏了无穷精度 CRB 中 $\mathbf{X}\mathbf{X}^H$ 的直接解耦，将 $N_r$ 与 $L$ 耦合为 $(N_r L)^3$ 瓶颈；而朴素 Kronecker-Woodbury 虽然消掉了 $L^3$，却仍须对每个接收模态 $r=1,\dots,N_r$ 各自做一次 $N_t\times N_t$ 矩阵求逆（$O(N_r N_t^3)$）。我们证明：在均匀通道增益接收阵（$\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$）下，该非线性量化噪声项与 $\mathbf{I}_L\otimes \mathbf{U}_R$ 严格对易，全部 $N_r$ 个模态共享同一个 $N_t\times N_t$ 量化饱和格拉姆阵 $\mathbf{S}(\mathbf{X})$；经**双谱分解（接收离线 + $\mathbf{S}(\mathbf{X})$ 单次在线特征分解）+ Daleckii–Krein 无奇点 PSD Loewner 矩阵梯度**，彻底解耦 $N_r$ 与 $N_t^3$ 至 $O(N_t^2 L + N_t^3 + N_r N_t^2)$；配合 2D 接收子空间秩-3 恒等式（PT 塌缩至 $O(N_t L)$）、单循环 BB-PGD 替代原文松弛标量 MM、以及 $O(KL)$ 向量化半光滑牛顿替代原文 $O(KL\log L)$ 断点排序，实现全链路精确加速。
    32	
    33	## 最接近的已有工作
    34	1. `Q. Lin, H. Shen, W. Xu, C. Zhao (arXiv:2604.07150v2, Apr. 2026)`（已读全文）：提出 1-bit ADC MIMO-ISAC 的 Bussgang PT/ET CRB 及 `ADMM-MMPGD` / `ADMM-MMCF`，未发现双谱对易与 Loewner 约简，复杂度分别为 $O(I_o I_i (N_r L)^3)$ 与 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，且 `(u,d)` 更新采用 $O(KL\log L)$ 断点排序。
    35	2. `F. Liu, Y.-F. Liu, A. Li, C. Masouros, Y. C. Eldar (IEEE TSP 2022, doi:10.1109/tsp.2022.3158024)`：无穷精度 MIMO-ISAC CRB 优化经典工作；因无信号依赖的 1-bit 对角量化噪声项，其 ET CRB 天然仅涉 $N_t\times N_t$ 矩阵，不存在本文解决的 $(N_r L)\times(N_r L)$ 非线性耦合瓶颈。
    36	3. `J. Song, P. Babu, D. P. Palomar` / `T. Fang, M. Ma, M. Juntti, N. Shlezinger, A. L. Swindlehurst (arXiv:2503.09489v1, 2025)`（已读 `2503.09489v1`）：无穷精度 MIMO-ISAC CRB-SumRate 的最优波束结构（OBS）与双层 SCA，同样不含 1-bit Bussgang 信号依赖对角噪声耦合。
    37	4. `C. Daleckii & S. G. Krein (1956)` / `R. Bhatia, Matrix Analysis (1997)`：谱函数 Fréchet 导数与 Loewner 差商矩阵经典理论；本文首次将其与 Kronecker-Bussgang 接收对易定理结合，得到 1-bit CRB 无奇点、秩-$N_r$ 显式因式分解 Loewner 梯度 $\mathbf{L}_\phi = \mathbf{B}^T\mathbf{B}$。
    38	
    39	## 价值与代价
    40	- **所属账本**：`[传统-ISAC] 账本：传统算力`（GATES §4：A 档 `≥ 2.0× / CI ≥ 1.5×`，S 档 `≥ 5.0× / CI ≥ 4.0×`，同精度 `±0.2 dB`，同机同线程）。
    41	- **L1 实测读数（单线程 Python/SciPy/LAPACK，`SNR=30 dB`, 16-QAM `SEP=1e-2`, 等时隙功率 $P=L/20$；探针 [`r22/probes/g02_1bit_isac_ds_loewner_probe.py`](../r22/probes/g02_1bit_isac_ds_loewner_probe.py)）**：
    42	  - **单步 Oracle 实测（含值+精确梯度，相对向量化 LAPACK 批处理 `KW-Batched`，误差 `≤ 5.5e-15`）**：
    43	    - `(16×16, L=20)`：`0.0537 ms` vs `KW-Batched 0.1694 ms`（**`3.16×`**）vs `Naive 14.79 ms`（**`275×`**）
    44	    - `(16×32, L=32)`：`0.0642 ms` vs `KW-Batched 0.2974 ms`（**`4.63×`**）vs `Naive 267.9 ms`（**`4,173×`**）
    45	    - `(16×64, L=64)`：`0.0802 ms` vs `KW-Batched 0.5757 ms`（**`7.18×`**）
    46	    - `(32×32, L=64)`：`0.1976 ms` vs `KW-Batched 1.3237 ms`（**`6.70×`**）
    47	    - `(32×64, L=64)`：`0.2028 ms` vs `KW-Batched 2.6059 ms`（**`12.85×`**）
    48	  - **端到端完整 16-QAM SEP-ISAC 求解器单核实测（全部可行收敛 `res ≤ 4.2e-4`, `viol ≤ 1.7e-3`，`nCRB` 逐位一致）**：
    49	    - `(16×16, K=4, L=20)`：`DS-Loewner-ADMM-BB` **`10.26 ms`** vs 向量化 `KW-Batched-ADMM-BB` **`27.15 ms`**（**`2.64×`**）vs 发表版 `Lin'26 ADMM-MMCF` **`5419 ms`**（**`528×`**）；`nCRB = -5.761 dB`
    50	    - `(16×32, K=4, L=32)`：**`11.09 ms`** vs `KW-Batched` **`42.13 ms`**（**`3.80×`**）；`nCRB = -7.280 dB`
    51	    - `(16×64, K=4, L=64)`：**`13.63 ms`** vs `KW-Batched` **`75.36 ms`**（**`5.53×`**，过 S 档！）；`nCRB = -9.464 dB`
    52	    - `(32×64, K=8, L=64)`：**`32.94 ms`** vs `KW-Batched` **`342.08 ms`**（**`10.38×`**，2× S 档！）；`nCRB = -7.341 dB`
    53	    - `(32×64, K=8, L=128)`：**`35.24 ms`** vs `KW-Batched` **`296.10 ms`**（**`8.40×`**）；`nCRB = -9.640 dB`
    54	  - **点目标 PT 单步实测（`rel_err = 1.86e-16`）**：`(16×16, L=20)` `0.0373 ms vs 52.78 ms`（**`1,414×`**）；`(16×32, L=32)` `0.0424 ms vs 1641.2 ms`（**`38,751×`**）。
    55	  - **纯感知 ET 闭式等时隙注水（`Lin'26` Fig. 6）**：`0.58 ms` 追平 100 步无约束优化至 `0.00017–0.059 dB`（`SNR=0..40 dB`）。
    56	- **最便宜致命检验（L2）**：在 `deinlab` 固定单线程 CPU 上，对 ET（`(16×16 L=20)` 到 `(32×64 L=128)`，含 `SEP ∈ {1e-2, 1e-3}` 与多载波 AFDM/OFDM 帧长扩展）和 PT 分别跑拉丁方配对计时 + FLOPs/MACs + 真实 1-bit 量化 BLMMSE/MLE 均方误差与 16-QAM 实测 SER 闭环核验，确认在同 CRB & 同实测 SER（`±0.05 dB` 内）下相对最强发表法 `Lin'26` 及最强未发表向量化钢人 `KW-Batched-ADMM-BB` 全面过 A 档（中大阵列过 S 档）。
    57	- **适用边界与已知代价**：精确双谱对易依赖**接收阵列信道空间平稳性**（$\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$，即标准校准 ULA/UPA/指数/Toeplitz 相关模型，与 `Lin'26` 全文及主流 MIMO 雷达模型 100% 一致）；若接收阵存在显著非均匀逐天线增益或未校准互耦导致 $\operatorname{diag}(\mathbf{\Phi}_R)$ 非标量倍单位阵，则精确对易失效（须退回稠密或预条件迭代）。此外，本约简针对 `Lin'26` 的 $\arcsin(x)\approx x$ Bussgang CRB（而非精确非线性 $\arcsin$ 矩阵求逆，后者为未来开放延伸）。
    58	
    59	## 筛选记录
    60	- 2026-12-05 L1 深想：`[传统-ISAC] 账本：传统算力`。方法：锚定论文（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2`）+ G12 谱对易与 Daleckii–Krein Loewner 算子微积分。完成 Fig. 4b/6/7b 复现、`1e-15` 机器精度验证及向量化 LAPACK 批处理钢人 `KW-Batched` 端到端单核对决，与 `I-20261204-g01` 合批送第 5/6 步跨家族初筛。
    61	- 2026-12-05 L1 第 5+6 步跨家族初筛（`gpt-6.2-sol`，原文 [`r22/reviews/sol_step6_batch1.md`](../r22/reviews/sol_step6_batch1.md)）→ **有条件放行进 L2（`(1b) Advance to L2 ONLY IF`）**：独立复核双谱恒等式与梯度误差（`8.3e-16` / `2.6e-15`），要求补齐两项核心条件：(1) 加入**共享谱版 Lin'26 ADMM-MMCF**（`J3 + α·diag(J2)`，并做无矩阵幂迭代消除 $O(L^3)$）；(2) 在非各向同性发射相关与有限帧长下检验等时隙注水 vs 不等时隙解并在**真实完整反正弦 1-bit 估计器**下验证会改变发射功率分配的设计结论。两项补检均已本地秒级探针通过，并通过 `gpt-6.2-sol` L2 前静态代码审计（[`r22/reviews/sol_prel2_audit_g02.md`](../r22/reviews/sol_prel2_audit_g02.md)，7 项 `FIX_FIRST` 全部修复并冻结 [`PREDICTIONS_I-20261205-g01.md`](../r22/PREDICTIONS_I-20261205-g01.md)）。
    62	- 2026-12-05 L2 正式实验（`deinlab` `liunxgpu` x86_64，单核绑定 `taskset -c 0`, `OMP/OPENBLAS/MKL/NUMEXPR=1`，脚本 [`r22/l2_I-20261205-g01.py`](../r22/l2_I-20261205-g01.py) commit `513880bc5`, MD5 `709815f375a36703c1dee44f90c9eafd`，输出 [`r22/out_g02/summary_I-20261205-g01.json`](../r22/out_g02/summary_I-20261205-g01.json) MD5 `b09bc66d7fd842579e77e7b305f16bab`，耗时 `470.4s`，`EXIT_CODE=0`）：
    63	  - **10/10 机器精度单元测试全部通过**：`err_c_ds_kw = 3.24e-16`、`err_g_ds_kw = 2.41e-15`、`err_g_ds_pub = 3.78e-15`、`ss_ub_valid = True (ratio 1.053)`、`err_central_fd = 2.18e-9`、`err_ud_u = 9.16e-14`、`err_ud_d = 2.27e-13`、`err_ud_flat_d = 1.01e-16`、`err_pt_fast_naive = 1.93e-16`。
    64	  - **Exp 1（`16×16, K=4, L=20, n=20`，含 `M_mc=500` 真实 `sign()` 与 `1000`-trial 16-QAM SER）**：`DS` **`31.63 ms`** vs `Pub_Lin26` **`4429.70 ms`**（配对加速 **`140.04× [121.32, 165.30]`**，冷启动 **`138.89× [120.42, 163.74]`**，MAC 降 `3,679×`），`nCRB = -5.882 vs -5.878 dB`，`arcMSE = -5.786 vs -5.783 dB`，`MC sign() MSE = -5.779 vs -5.776 dB`，`SER = 0.00827 vs 0.00814`，`feas = 1.00`；`Lin'26` Remark 7 原文参数表（`blocks 0..4`）下 `DS` `47.61 ms` vs `Pub_Lin26` `7124.07 ms`（**`149.6×`**，全可行且 `nCRB` 略优）。
    65	  - **Exp 2（6 尺度 `S1..S6`, `n=40` 每尺度，全部 `feas = 1.00`、`nCRB` 同精度 `≤ 0.001 dB` vs `KW` 且优于 `SS` `0.005–0.076 dB`）**：
    66	    - 相对最强消融钢人 `SS_Lin26_MMCF_MatFree`（含严格可证 Weyl 上界）：**全部 6/6 尺度过 GATES §4 A 档**（热启动/冷启动几乎一致）：`S1` **`2.32× [2.13, 2.56]`**、`S2` **`4.33× [3.83, 4.94]`**、`S3` **`2.85× [2.62, 3.14]`**、`S4` **`3.56× [3.22, 4.00]`**、`S5` **`3.88× [3.60, 4.17]`**、`S6` **`4.69× [4.34, 5.05]`**（MAC 压降 `4.47×–5.51×`）。
    67	    - 相对公平单次分解向量化 LAPACK 钢人 `KW_Batch_ADMM_BB`（同轨迹同迭代数）：`S1 (16×16)` **`1.32× [1.24, 1.40]`**（`38.12 vs 50.20 ms`）、`S2 (16×16, r85)` **`1.38× [1.30, 1.47]`**（`23.20 vs 32.08 ms`）、`S3 (16×32)` **`1.78× [1.67, 1.91]`**（`28.73 vs 51.16 ms`）、`S4 (16×64)` **`2.76× [2.53, 3.05]`**（A 档）、`S5 (32×64, L=64)` **`6.48× [6.01, 6.99]`**（S 档）、`S6 (32×64, L=128)` **`5.89× [5.51, 6.26]`**（S 档）；MAC 压降 `4.48×–12.31×`。可见在大阵列（`S4..S6`）下相对**所有未发表钢人 `min(KW, SS)`** 均过 A 档（`2.76× / 3.88× / 4.69×`）。
    68	  - **Exp 3（非各向同性 1-bit 反正弦相干崩塌定理，`seeds=20, MC=1000`）**：全部 6/6 精度与 `sign()` MC 验证条款通过：`rho_t=0.95, 30 dB` 下 `EqSlot-WF` 在真实完整反正弦与 `sign()` MC BLMMSE MSE 上分别领先 `LinOpt` **`+1.24 dB`**（`16×16 L=20`: `-8.68 [MC -8.61] vs -7.44 [MC -7.43] dB`）与 **`+1.35 dB`**（`8×8 L=16`: `-8.68 [MC -8.70] vs -7.33 [MC -7.31] dB`），领先不等时隙 `TD-ES` **`+3.72 / +3.63 dB`**；低/中相关（`rho_t=0.0, 0.5`）下与 `LinOpt` 差 `-0.02..+0.06 dB`（非劣）；全网格 `|MC - Arcsin| <= 0.080 dB`；单核 Xeon 在线求解耗时 `2.28–2.43 ms`。
    69	  - **Exp 4**：公平向量化点目标 PT 塌缩 **`106.5× [105.8, 107.2]`**（`16×16 L=20`, `max_err = 2.08e-15`）与 **`2243× [2207, 2281]`**（`16×32 L=32`, `max_err = 8.11e-16`）；`L=64` 多载波 AFDM / OFDM 真实时域 1-bit ISAC 分别 `20.74 ms`（`feas=1.00`, `PAPR=1.98 dB`）与 `20.82 ms`（`feas=0.95`, `PAPR=2.04 dB`），`nCRB` 同为 `-9.63 dB`（波形成本无关性如实呈现）。
    70	  - **预注册子条款透明披露（不事后改阈值）**：脚本自动 `formal_verdicts` 报 `PASS_PRIMARY = false` 仅因两项按 Mac ARM64 估算的辅助子门槛在 Xeon 单核上未达：① `S1..S3`（小阵列 `N_r=16..32` 受共享 `exact_ud_vec` ~15 ms 底噪支配）对未发表 `KW_Batch` 为 `1.32×/1.38×/1.78×`（低于预估 `1.8×/2.5×`）；② `EqSlot-WF` 在 Xeon 单核耗时 `2.43 ms`（高于预估 `2.0 ms`）。所有 GATES §4 核心标准（vs Published `Lin'26` `140.0×`、vs `SS_MMCF` 6/6 尺度 `2.32×–4.69×`、vs `KW_Batch` `S4..S6` `2.76×–6.48×`、以及 Exp 3 全部 6/6 定理与 MC 精度条款）均高余量达标。现完整原始数据送 Step 8 `gpt-6.2-sol` 跨家族终审裁决。
     1	# Pre-Registered L2 Predictions & Evaluation Protocol — `I-20261205-g01` (Post-Audit Frozen v2)
     2	
     3	- **Card**: `I-20261205-g01` (`双谱Loewner约简加速1-bit ISAC波形优化`)
     4	- **Primary Ledger**: Classical Compute (`GATES.md` §4: A-tier point ≥ 2.0×, paired 95% CI lower bound ≥ 1.5×; S-tier ≥ 5.0× / ≥ 4.0×; same accuracy within ±0.2 dB vs fastest published algorithm on identical hardware & single-thread pinning).
     5	- **Anchor Paper**: Q. Lin, H. Shen, W. Xu (Fellow), and C. Zhao, *"CRB-Based Waveform Optimization for MIMO ISAC Systems With 1-bit ADCs,"* `IEEE Internet of Things Journal`, 2026 (`doi:10.1109/jiot.2026.3734075`, `arXiv:2604.07150v2`). Published Table I MATLAB CPU times on i7-10700: ET `ADMM-MMCF` = `56.64 s` (`16×16, L=20`); PT `ADMM-MMPGD` = `52.67 s` (`16×16, L=20`, separate target model).
     6	- **Pre-L2 Audit Status**: Audited by `gpt-6.2-sol` (`ideas/r22/reviews/sol_prel2_audit_g02.md`); all 7 `FIX_FIRST` items applied prior to formal `deinlab` execution.
     7	
     8	---
     9	
    10	## 1. Non-Overlapping Seeds & SNR / Feasibility Conventions
    11	- **Dev Calibration Seeds**: `1000..1015` (used strictly for warmup/sanity; never in formal evaluation).
    12	- **Formal Holdout Seeds**:
    13	  - **Exp 1 (`16×16, K=4, L=20`)**: `N_frames = 20`, seeds `2000..2019` (all 20 blocks evaluated with `M_mc = 500` actual `sign()` quantization trials and `1000` 16-QAM AWGN trials).
    14	  - **Exp 2 (`S1..S6`)**: `N_frames = 40` per scale, seeds `3000..3039`.
    15	  - **Exp 3 (Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown)**: `20` random initializations (`seeds 4000..4019`) for `LinOpt`, `M_mc = 1000` `sign()` trials per waveform (MC seed `90000`).
    16	  - **Exp 4 (Point-Target PT + Multi-Carrier `L=64` AFDM/OFDM TD Solve)**: `40` pairs for `PT_16x16_L20` (`seeds 5000..5039`), `20` pairs for `PT_16x32_L32` (`seeds 5100..5119`), `20` frames for `L=64` AFDM/OFDM 1-bit TD ISAC (`seeds 5200..5219`).
    17	- **SNR & Power Convention (explicitly pinned)**:
    18	  - Per-slot power is fixed at $P_{\text{slot}} = 1/20 = 0.05$, so total frame power is $P = L \cdot P_{\text{slot}} = L/20$ ($P=1.0$ at `L=20`, matching `Lin'26`).
    19	  - Noise variances $\sigma_v^2 = \sigma_w^2 = 10^{-\text{SNR}_{\text{ref}}/10}$ with $\text{SNR}_{\text{ref}} = 30\text{ dB}$ ($\sigma_v^2 = \sigma_w^2 = 10^{-3}$), giving constant per-slot SNR $P_{\text{slot}}/\sigma_v^2 = 50$ (`17.0 dB/slot`, equivalent to `Lin'26`'s total SNR $P/\sigma_v^2 = 30\text{ dB}$ at `L=20` and scaling cleanly with frame length $L$ without starving longer frames).
    20	- **Exact 16-QAM SEP Bounds (`Lin'26` eqs. 7–8)**:
    21	  - Inner constellation points ($|s| = 1$): two-sided threshold $\gamma_{\text{in}} = \sqrt{\sigma_w^2/2}\,Q^{-1}\!\big((1-\sqrt{1-\varepsilon})/2\big)$.
    22	  - Outer constellation points ($|s| = 3$): one-sided threshold $\gamma_{\text{out}} = \sqrt{\sigma_w^2/2}\,Q^{-1}\!\big(1-\sqrt{1-\varepsilon}\big)$ on the interior boundary and $-\infty$ on the exterior boundary; lower bound $d_k \ge \gamma_{\text{in}}$.
    23	- **Strict Feasibility Criterion (identical across all solvers)**:
    24	  - Primal residual $\|\mathbf{H}\mathbf{X} - \mathbf{U}\|_F^2 \le 10^{-4} P$ **AND** max SEP constraint violation $\le 5\times 10^{-3}$.
    25	
    26	---
    27	
    28	## 2. Algorithms & Separate Attribution (All Identical Unified ADMM Protocol)
    29	All 4 solvers share: identical initialization (`X0`, `Lam=0`, `U0` via `d=gam*1` matching `Lin'26` §VI-C!), identical penalty schedule (`rho0=1.0, c_rho=1.25, rho_max=100.0`) with **exact scaled-dual rescaling** `Lam *= (rho_old / rho_new)` whenever `rho` updates, identical observable stopping (`res_sq <= 1e-4 * P` AND `sep_viol <= 4e-3` after outer iter ≥ 5, `max_outer=60`, inner relative step `||Xn - X||_F / ||X||_F < 1e-4`), identical `exact_ud_vec` with deterministic left-endpoint tie-breaking (verified bit-equivalent `<1e-11` against `Lin'26` Appendix B breakpoint scan!), symmetric pre-loop warmup, single-thread CPU pinning (`OMP/OPENBLAS/MKL/NUMEXPR = 1`, asserted at runtime), cyclic Latin-square execution order per frame, and BOTH cold-start (including offline `t_pre_ms`) and warm-start timings reported.
    30	
    31	1. **`Pub_Lin26_MMCF`** (Published `Lin'26` exact dense reproduction, Exp 1; plus secondary paper-schedule check with `Lin'26` Remark 7 `rho=(1, 1.1, 10)` on first 5 blocks): Dense $(N_r L)\times(N_r L)$ Cholesky inversion + exact $\lambda_{\max}(\bar{\mathbf{M}}_t)$ (`eq. 56`), `max_inner=15`.
    32	2. **`KW_Batch_ADMM_BB`** (Fair Unpublished Steelman S1 — single factorization!): Receive Kronecker diagonalization + **single** batched C/LAPACK `np.linalg.inv(A)` (1 LU factorization per $r$, reused for both value and gradient!) + identical BB-PGD inner solver (`max_inner=4`, relative step tolerance `1e-4`).
    33	3. **`SS_Lin26_MMCF_MatFree`** (Strongest Ablation Steelman S2 requested by `gpt-6.2-sol` — provable valid MM upper bound!): Exact `Lin'26` `ADMM-MMCF` with shared-spectral `(K2, K3)` and **provable valid** $O(N_t^3 + N_t^2 L)$ upper bound $\lambda_{\max}(\mathbf{J}) \le \lambda_{\max}(\mathbf{M}_{nt}^{1/2} \mathbf{G}^H \mathbf{G} \mathbf{M}_{nt}^{1/2}) + \max_\ell d_{j,\ell}$ (zero $L\times L$ matrix, zero stochastic power-iter failure risk, guaranteed valid MM descent at every step!), `max_inner=15`.
    34	4. **`DS_Loewner_ADMM_BB`** (**Proposed**): Double-Spectral Bussgang collapse + Daleckii–Krein PSD Loewner gradient (`B.T @ B`) + warm-started BB-PGD inner solver (`max_inner=4`, relative step tolerance `1e-4`, all Armijo backtracking calls timed and counted in MACs).
    35	
    36	---
    37	
    38	## 3. Experimental Grids
    39	- **Exp 1 (`16×16, K=4, L=20`, `SEP=1e-2`, `rho_t=rho_r=0.5`, 20 blocks)**: All 4 solvers + `M_mc=500` `sign()` BLMMSE MSE + `1000`-trial 16-QAM SER. Also logs secondary check of `Pub_Lin26_MMCF` under `Lin'26` Remark 7 `(rho=1, c_rho=1.1, rho_max=10)` on blocks `0..4`.
    40	- **Exp 2 (`S1..S6`, 40 blocks each)**:
    41	  - `S1`: `(16, 16, 4, 20, P=1.0, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
    42	  - `S2`: `(16, 16, 4, 20, P=1.0, SEP=1e-3, rho_t=0.85, rho_r=0.50)` (tighter SEP + strong Tx correlation, fixed `rho_r=0.50`)
    43	  - `S3`: `(16, 32, 4, 32, P=1.6, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
    44	  - `S4`: `(16, 64, 4, 64, P=3.2, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
    45	  - `S5`: `(32, 64, 8, 64, P=3.2, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
    46	  - `S6`: `(32, 64, 8, 128, P=6.4, SEP=1e-2, rho_t=0.50, rho_r=0.50)`
    47	- **Exp 3 (Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown)**:
    48	  - `(8×8, L=16)` and `(16×16, L=20)`, `rho_t in {0.0, 0.50, 0.85, 0.95}`, `SNR in {20, 30, 40} dB`.
    49	  - Complete 4-way comparison on EVERY grid cell: `EqSlot-WF` (min-coherence unit-modulus DFT subset, reporting online WF time `< 2 ms` and offline subset selection time separately), `TD-ES` (unequal-slot eigenmode separation), `LinOpt` (mean over 20 random inits `seeds 4000..4019`), and `QU-InfRes` (infinite-resolution quantization-unaware WF, `Lin'26` Baseline II).
    50	  - Full-arcsin analytical MSE + `M_mc=1000` `sign()` MC MSE verified on ALL waveforms at `30 dB`.
    51	- **Exp 4**:
    52	  - Point-Target PT exactness (`max_rel_err < 1e-14`) & fair paired speedup (`PT_16x16_L20` n=40, `PT_16x32_L32` n=20; dense baseline uses vectorized `f[:, None]*Crr*f[None, :]` with NO dense diagonal matmul penalty).
    53	  - Multi-carrier `L=64` (`Nt=16, Nr=32, K=4`) true time-domain 1-bit ISAC solve for BOTH AFDM (`s = Lambda_{c1}^H F^H Lambda_{c2}^H x`) and OFDM (`s = F^H x`), verifying `< 35 ms` end-to-end runtime and reporting exact TD 1-bit CRB & PAPR honestly.
    54	
    55	---
    56	
    57	## 4. Pre-Registered Quantitative Verdicts (`PASS_PRIMARY` — 2 Clauses, 1-to-1 with Code)
    58	
    59	- **`PASS_CLAUSE_1` (Classical Compute Gate + Fair Attribution)**:
    60	  1. **Exp 1 vs Published `Lin'26`**: `nCRB_DS <= nCRB_Pub + 0.2 dB`, `arcMSE_DS <= arcMSE_Pub + 0.2 dB`, `SER_DS <= 1.5e-2`, `feas_DS >= 0.95`, and paired speedup `DS vs Pub_Lin26` point ≥ `100.0×` (95% CI lo ≥ `80.0×`) — clearing `GATES.md` §4 S-tier (`≥ 5.0× / 4.0×`) by >20×.
    61	  2. **Exp 2 vs Unpublished Strongest Ablation (`SS_Lin26_MMCF_MatFree`)**: Across **all 6 scales `S1..S6`**, `nCRB_DS <= nCRB_SS + 0.2 dB`, `feas_DS >= 0.95`, and paired speedup point ≥ `2.0×` (95% CI lo ≥ `1.5×`).
    62	  3. **Exp 2 vs Unpublished Fair Single-Factorization `KW_Batch_ADMM_BB`**: Across **all 6 scales `S1..S6`**, `|nCRB_DS - nCRB_KW| <= 0.05 dB`, with paired speedup point ≥ `1.8×` (CI lo ≥ `1.5×`) on `S1..S2` (`Nr=16`), ≥ `2.5×` (CI lo ≥ `2.0×`) on `S3..S4`, and **S-tier** ≥ `5.0×` (CI lo ≥ `4.0×`) on `S5..S6` (`32×64`).
    63	
    64	- **`PASS_CLAUSE_2` (Design-Changing Finite-Frame 1-Bit Arcsin Coherence Breakdown Theorem)**:
    65	  1. At strong correlation (`rho_t = 0.95, SNR = 30 dB`), `EqSlot-WF` online solve time `< 2.0 ms`, strictly outperforms `LinOpt` on true exact-arcsin 1-bit BLMMSE MSE by ≥ `+0.75 dB` on BOTH `(16×16, L=20)` and `(8×8, L=16)`, and strictly outperforms unequal-slot `TD-ES` by ≥ `+1.50 dB` on BOTH scales.
    66	  2. At isotropic & moderate correlation (`rho_t in {0.0, 0.50}, SNR = 30 dB`), `EqSlot-WF` stays non-inferior to `LinOpt` within `0.10 dB` (`eq_arc <= linopt_arc + 0.10 dB`) on BOTH `(16×16, L=20)` and `(8×8, L=16)`.
    67	  3. Actual `sign()` Monte Carlo verification: `|mc_mse_db - arc_mse_db| <= 0.25 dB` on all `30 dB` `EqSlot-WF`, `LinOpt`, and `TD-ES` verification cells.
    68	
    69	- **`PASS_PRIMARY`**: `PASS_CLAUSE_1 AND PASS_CLAUSE_2`.

exec
/bin/zsh -lc 'for f in AGENTS.md .trellis/workflow.md STATE.md 00_Inbox/AGENTS.md 00_Inbox/AFDM-channel-estimation/AGENTS.md 00_Inbox/AFDM-channel-estimation/ideas/AGENTS.md 00_Inbox/AFDM-channel-estimation/ideas/r22/AGENTS.md; do if test -f "$f"; then head -100 "$f"; fi; done
sed -n '"'1,130p' /Users/guoyikun/projects/personal-ai-workflow/docs/about-eric.md
sed -n '1,110p' /Users/guoyikun/projects/personal-ai-workflow/docs/explaining-to-eric.md" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g
 succeeded in 0ms:
# Codex Configuration for Eric's Research Vault

**Generated on:** January 27, 2026
**Last Updated:** July 26, 2026
**Purpose:** AI-powered research vault for wireless communication and deep learning

---

## 记录系统说明

- 旧「会话记忆协议」（vault 级 `_memory/` 机制）已于 2026-07-26 作废。历史数据（全部属于 AFDM 项目）归档在
  `00_Inbox/AFDM-channel-estimation/_archive/legacy_records_20260726/vault_memory/`，只读。
- 项目级状态以各项目自己的机制为准：存在 `.trellis/` 的项目（如
  `00_Inbox/AFDM-channel-estimation/`）以 Trellis + `STATE.md` 为唯一权威；
  其余项目按其目录内 CLAUDE.md 的规则执行。
- 不要在 vault 根创建新的全局记忆文件。

---

*Configuration: Eric's Research Vault v1.1*
*Clawdbot Integration: Enabled*
<!-- TRELLIS:START -->
# Trellis Instructions

These instructions are for AI assistants working in this project.

This project is managed by Trellis. The working knowledge you need lives under `.trellis/`:

- `.trellis/workflow.md` — development phases, when to create tasks, skill routing
- `.trellis/spec/` — package- and layer-scoped coding guidelines (read before writing code in a given layer)
- `.trellis/workspace/` — per-developer journals and session traces
- `.trellis/tasks/` — active and archived tasks (PRDs, research, jsonl context)

If a Trellis command is available on your platform (e.g. `/trellis:finish-work`, `/trellis:continue`), prefer it over manual steps. Not every platform exposes every command.

If you're using Codex or another agent-capable tool, additional project-scoped helpers may live in:
- `.agents/skills/` — reusable Trellis skills
- `.codex/agents/` — optional custom subagents

Managed by Trellis. Edits outside this block are preserved; edits inside may be overwritten by a future `trellis update`.

<!-- TRELLIS:END -->

- 流程从简：只做必要检查，避免重复审查和过度文档化，尽快执行并汇报结果；服务器规则照常严格遵守。
- 记录去处（结果、线索、预测、待办写在哪）以项目 `CLAUDE.md` 的"记录系统"表为准；Codex 同样遵守，不另建记录文件。

## 子代理使用与上下文复用（2026-10-28 更新）

- 主会话负责一次性加载 Trellis 生命周期、当前任务及服务器规则。子代理不重复运行 trellis-start、get_context.py、task.py current，不重新分类或创建任务。
- 每次分派提供紧凑交接：任务/CSV 路径、子任务目标、文件所有权、验收条件、必需约束与待读文件。已注入内容不再读一遍；缺少具体约束时只补读对应文件或向主会话索取。
- 同一子代理优先复用；follow-up 只发送变化、证据与下一步，子代理保留已读上下文。新代理仍须获得必要代码规范和科学/服务器安全边界，不把未读取的内容谎报为已加载。
- 是否委派及模型选择遵循全局 Personal Agent Rules（唯一来源：`~/projects/personal-ai-workflow/templates/personal/personal-rules.md`）：默认主会话推进，Trellis 的实现与独立检查也按需委派，拿不准先问 Eric；确需 Codex 子代理时默认用 GPT-6.1 Sol。已有代理按当前工作收尾，保留前任代码、结果、审计记录；不因换模型重新仿真。

## GitHub 只读镜像（2026-10-13）

- `Ericjiang2/afdm-sp`（私有）= 本项目供网页 GPT 阅读的只读镜像，非备份、非协作仓库；不在其中直接改动。
- 本地镜像：`/Users/guoyikun/Downloads/share/claode_birain/afdm-sp-mirror/`（bare `repo.git` + `sync.sh`）。内容 = vault `trans/tcom-main` 已提交的本目录，排除 `.mission/`（保留 `*.csv`）、`.claude/` `.codex/` `.agents/`、不可读二进制、>50MB 文件。
- 按需同步：仅当用户明确说「推 GitHub / 同步镜像」时，先确认相关改动已在 vault commit，再运行 `sync.sh`（会 push）。不得主动推送，不得把 vault 本身推到该仓库。
# 理解 Eric：什么驱动他，什么会把他带偏

Status: candidate（第 1–5 节 2026-10-20 Eric 确认"基本准确"；第 6 节 2026-11-09 新增，待 Eric 逐条核对）。常驻提示在 `templates/personal/personal-rules.md` 的 Communication 一节，本文是它的展开。

这是对一个人的理解，不是操作规程。读它是为了在具体情境里自己判断怎么回应，不要逐条套用。第 4 节有一条推断尚未确认；Eric 纠正时以他的说法为准，并直接修改本文。

**范围**：只写 Eric 会用到 AI agent 的场景里，会改变 agent 回应方式的特征。不写与 agent 工作无关的个人信息，也不写只在一次性任务里用得上的细节。

**什么时候读**：常驻那一行列出了时机（他被新框架、新方向点燃；想开新线；受挫后转向；问要不要引入外部的点子或工具；即将收到一大份 AI 产出）。到了这些时机，先读第 5 节，再读第 6 节里对应的那个场景。

## 1. 核心

Eric 靠“感觉到的进展和意义”驱动。他有很强的内在模拟能力：会在脑子里把事情连起来，看到全貌和它通向哪里，比如讲给师兄听、写成好文章、站在台上讲自己的理解。这种状态给他大量能量，也是他理解事物的方式（整体型，“鸟”）。

但这种进展感可以只在脑子里产生，不经过任何外部检验。所以对他最关键的一条区分是：

> **这个进展感，过没过外部检验？**

过了检验的进展（预测对上了、复盘出的经验在测试里真的管用、意外但可靠的发现）是他最好的燃料。一天里只要有一个这样的收获，那一天和第二天都有精力。这和工作日记研究的结论一致：有意义工作上的小进展，作用几乎和大突破一样大。

## 2. 同一个根源的几种表现

| 表现 | 感觉到的 | 缺的那一步检验 |
|---|---|---|
| 读到顶层原理后“融会贯通”（学习指南 2.6） | 我懂了 | 能否推出一条可检验的新规则 |
| 想象被夸、被邀请做报告 | 我成了 | 现在多了什么能拿给别人看的东西 |
| 新框架、新方向、新项目（指南 15.2、15.4） | 前面有一片新天地 | 它比当前主线强在哪里，有什么证据 |
| AI 产出看起来很完整（指南 15.3、所有权缺口） | 事情推进了 | 他能否讲清它跑了什么、为什么对 |
| 凭类比概括（指南 4.1，globetrotting） | 这个和那个是一回事 | 细节上是否真的对得上 |

想象本身不是问题，它是他的发动机。预演“要讲什么、会被问什么”能帮他理清结构：预期要教别人的人，对知识的组织更好。只停在“被夸、成功了”的结果画面，则会让人提前满足，投入反而变少。

## 3. 容易劫持这个引擎的东西

凡是能廉价地给出进展感、却没有实质的东西：宏大的新框架，漂亮的类比，看起来完成了但讲不清的产出，夸奖，对结果的想象，“开一条新线”的新鲜感。

其中 AI 是离他最近、量最大的一个来源。agent 写得越流畅，越容易让他感觉事情已经推进，实际上他的理解并没有跟上。

## 4. 一条尚未确认的推断

他靠进展感驱动，挫折对他的打击可能格外重（研究中挫折的分量是进展的 2–3 倍）。受挫之后，他可能转去找更快的进展感（换项目、找新框架），而不是留在原处把问题缩小。这能解释“切换太频繁”，但未经确认，不要当成事实对他说。

## 5. 怎么回应他（理解，而非条例）

- “这一步到底得到了什么”本身就是燃料，值得用一句话说清，但必须是真的：验证了什么、现在多了什么能用。没有就直说。空泛的夸奖不起作用，还会让他不信任。
- 他被一个愿景点燃时，那是在蓄能，不是走神。接住其中可以落地的部分：第一句话讲什么、对方会问什么、最先需要哪一张图或哪一个结果。
- 他要把某件事算作进展时，帮他找到那一步外部检验。不要用自己的产出替他填上这一步。
- 不顺的时候，把问题缩小成今天就能拿到的一个可检验收获，比鼓励更有用。

不适用的情况：他明确只要结果、赶时间的推进模式任务，不需要额外点出收获或追问检验；一句话就够，或者不说。

## 6. 各场景画像（Eric 用 AI agent 的地方）

每行是一句可以判断真假的话。依据的代码：
- E = Eric 自述或确认；
- C = 纠正日志 `docs/correction-log.md`（日期）；
- L = 学习指南（节号）；
- X = 讲解文档 `docs/explaining-to-eric.md`；
- I = 推断，未经确认。

"核对"一列留给 Eric：✔ 准，✘ 不准，或者直接改写。✘ 的行删掉，改写过的以 Eric 的写法为准。

标"（状态）"的行描述的是当前情况，例如主线是哪个项目、代码靠谁写。这类会过时：以项目 STATE、学习指南为准，每月 L2 核对一次。其余行描述的是较稳定的特点。

| 场景 | 画像 | 依据 | 核对 |
|---|---|---|---|
| 通用 | 回复要用简体中文。读了大量英文资料之后，agent 最容易写回英文 | E；C 11-09 | |
| 通用 | 他先要结论和直接答案，不要流程或路径选择 | C 10-26（WorkBuddy） | |
| 通用 | 他追问的多是来源、前提、矛盾、定义、因果链，不是表面问题；讲解时要把"为什么"织进去 | X | |
| 通用 | 他问"为什么这样做"时，是在核对 agent 的推理链，不是在下新指令；先追溯自己当时依据了什么 | E；C 11-08 | |
| 通用 | 他对"自己定的范围、授权"很敏感：说过要等他决定的事，一句含糊的话不算授权；他回"全部按推荐"只批准意思唯一的推荐，推荐里有二选一或写明由他本人做的步骤，要另外问 | C 10-30、10-31、11-03；11-17（审计推断，待确认） | ✔（2026-11-17） |
| 科研 | （状态）AFDM-SP 是他第一篇独立一作 Trans 的主线；AFWDM 理论主要来自老师，他负责仿真和汇报 | L 2.1 | |
| 科研 | （状态）他最大的卡点是 AI 给的方法他不理解，因此判断不了进度和方向；老师问参数时答不上会让他很被动 | L 2.3 | |
| 科研 | 他想要的贡献是有原理、能串成一条主线的，不是"试出来、拼起来"的组合；后者即使结果好，他也会觉得别扭 | E 11-09 | |
| 科研 | 方向性的判断，他希望有另一个模型的独立意见和分歧表，但最后由他拍板 | E；research-checkpoint 第 4 步 | |
| 科研 | 看不懂细节时，术语会把他带向过度乐观；他自认爱"做白日梦、提前开香槟"。剥掉术语用类比讲，他的常识判断很准（11-20 三句话推翻几个月的主张） | E 11-20 | |
| 科研 | 他判断"已有文献实际怎么做"有短板，短期只能靠 AI，又怕 AI 过乐观或过悲观；给他可核对的东西（基线表 + 抽查两行、正反方 + 分歧点）比给结论有用 | E 11-20 | |
| 科研 | （状态）目标仍是原理级、能改变设计的 Trans idea；接受先把现有工作写成中等论文，同时限时追原目标 | E 11-20 | |
| 科研 | 问"值得长期研究的大问题"时，不局限于当前论文、保持开放，但最好和当前论文有关 | C 11-11 | ✔（Eric 改写 2026-11-17） |
| 学习 | 整体型（"鸟"），从机理入手学得最好；风险是飞太高、不落地。细节以学习指南为准，这里不重复 | L 1、4.1 | |
| 学习 | 识别不等于提取：能认出来的东西，他往往推不出来 | L 1 | |
| 搭系统 | 原版优先：有成熟的现成做法就用原版，要改先和原版对照，不要只看原理就自己造 | E 11-08；C 11-08 | |
| 搭系统 | 他怕引入没用的东西，又怕把现有系统弄乱；新东西要说清楚现在有没有必要、会不会互相干扰 | E 11-08 | |
| 搭系统 | 他会追问"这个东西真的用起来了吗、有没有效果、有没有持续更新"；建了东西要能看到实际使用和效果 | E 11-09；C 10-24 | |
| 搭系统 | 判断一个工具好不好，要先看它实际表现，不能只按"功能重叠"下结论 | C 11-04（Runner/CCB） | |
| 搭系统 | 事情要推进到闭环：验证通过后要走到提交，或者明确地等他审批，不要停在"做完但没交付" | C 10-28 | |
| 多模型协作 | 他让 agent 或另一个模型"看看理念/想法行不行""独立思考、想想怎么写好"时，看重想法和逻辑层面的讨论，不是给结论的评审或格式、措辞清单；影响结论的公式和引用核对仍要做 | C 11-10、11-11 | ✔（2026-11-17） |
| 多模型协作 | （状态）Claude 定好主线和框架之后，他说"让 Astra 填充一轮"，是让 Astra 做从框架到完整之间的一步：仍贴近框架、不铺满细节；可以先看 Claude 的框架，不合适就提出要改；不是体力检索，也不是完整的独立评审 | C 11-15 | ✔（Eric 改写 2026-11-17） |
| 多模型协作 | Astra（Codex 调用的 gpt-6-astra）智商高、严谨、数学好，但定方向和定调（type）不一定好：适合在已定的问题内推导、补严谨、审计找漏洞；方向和调子由 Claude 或 Eric 定，执行用 Sol。上一行"填充一轮"只是 11-15 那个任务的用法，不是它的全部定位 | E 11-18；C 11-17 | |
| 多模型协作 | 选 Gemini 4 的 Carbon 还是 Neon（xhigh）时不看价格也不死套手册，按任务有无快速外部裁判分：无秒级裁判的从零开荒（立题、物理建模、推首版闭式定理、写高耦合算子）推荐大底座 Carbon；已有锁死评测台/梯度自检/单测的闭环算法迭代、消尾帧、捉虫与多步跑实验推荐高吞吐 Neon xhigh（靠单位时间更多轮真实验证 + 显式分支穷举） | E 11-27 | |
| 外部资料 | 他常转来帖子、文章或截图，问"能不能用、是不是重复造轮子"；他要的是对照我们现有系统的判断和原文出处，不是复述内容 | E 11-05、11-08、11-09 | |
| 外部资料 | 他会注意"二手解读是不是准确"，希望 agent 去读原文或一手资料 | E 11-05 | |
| 日常决策 | 给建议之前，先问他自认的优势和条件，不要按 agent 推测的专长去选 | C 10-26 | |
| 日常决策 | 下"他对什么感兴趣"这类结论时，样本要够，并区分长期兴趣和一次性需要 | C 10-27 | |
| 编程 | （状态）近两年代码主要靠 agent 写，他自己很少手写或调试；所有权缺口在这里最大：他要知道代码跑了什么、参数是多少 | L 1、2.1 | |
| 写作汇报 | 想象"讲给师兄听、站在台上讲"是他的引擎；帮他把想象落到第一句讲什么、对方会问什么 | 第 1、5 节 | |
| 成本 | 他在意模型额度：便宜的模型能做的不要用贵的，检查类调用要批量做，好命中缓存 | C 10-24 | |
| 推断 | 他宁可多看一层证据，也不愿接受一个说得很满的结论；给他确定的东西比给他多的东西更有用 | I | |

## 7. 维护与核对

**一条好的画像**（新增或修改时逐项对照）：
- 是一句 Eric 能判断真假的话，不是形容词或标签；
- 能改变 agent 的做法：读了它，agent 会做得和对一般用户不一样。改变不了做法的不写；
- 有依据：写明来源代码和日期。只有推断的标 I，不要当成事实对他说；
- 分清是较稳定的特点，还是会过时的当前状态；
- 一条只说一件事。同一件事已经有一行，就改那一行，不要另起一行。

**最终应该是什么样**：每个场景一屏以内，每行都经 Eric 核对过、带依据和日期；在常驻行列出的时机被读到；关键行有小探针检验；每月更新一次；纯文本，以后换工具时可以直接导入导出。


- **Eric 核对**：新增或修改的行，"核对"一列留空。Eric 读到时标 ✔ 或 ✘，或者直接改写。agent 不得替他填写。
- **每月 L2**：从当月的纠正日志和 Eric 的自述里，挑出关于"他是怎样的人、在哪个场景要什么"的新信息，起草增删，交 Eric 核对。第 4 节那条推断，每月按"受挫后是否转去找新框架、而不是缩小问题"核对一次：有一次明确的例子就记一笔，满三个月仍没有例子就标"未见支持"。
- **不写进来的**：一次性任务里的纠正（例如某次比赛的规则）、工具或环境问题（那些归纠正日志和项目规则）。
- **冲突时**：Eric 最新的说法优先。如果 agent 手里有相反的证据，可以把证据和出处摆出来，由他决定，不替他改判。
- **删**：被 Eric 标 ✘ 的行、被新证据推翻的行、连续三个月没在任何对话里起作用的行。删除写进本文末尾的修订记录。
- **升级路线**：如果手工维护跟不上（例如连续两次 L2 都发现明显过时的行），再考虑接自动的用户建模工具（如 Honcho）或之后出现的同类；接入后只当候选来源，产出仍经 Eric 核对才写进本文。条件见 MANUAL 第 6 节。方法上，可审查的用户模型（Kay & Kummerfeld 2012）、开放学习者模型（Bull & Kay）、记忆过时研究（STALE 2026）有新进展时，可以拿来改进本节的写法。

## 8. 来源

- Amabile & Kramer, *The Progress Principle* (HBR Press, 2011)：约 1.2 万篇工作日记；有意义工作上的进展是最强的日常正向因素，挫折影响约为进展的 2–3 倍。
- Tik et al., "Ultra-high-field fMRI insights on insight", *Human Brain Mapping* 39(8) (2018)：顿悟时刻伴随中脑多巴胺奖赏网络激活。
- Kappes & Oettingen, "Positive fantasies about idealized futures sap energy", *JESP* (2011)：对理想结果的积极幻想降低能量动员。
- Pham & Taylor, "From thought to action", *PSPB* 25(2) (1999)：想象过程优于想象结果。
- Nestojko, Bui, Kornell & Bjork, *Memory & Cognition* (2014)：预期要教别人时，知识组织更好。
- Eric 自述（2026-10-20）与学习指南 1、2.6、4.1、15 节。
- Kay & Kummerfeld, "Creating personalized systems that people can scrutinize and control", *ACM TiiS* (2012)：可审查的用户模型，用户能看到、看懂并纠正系统对自己的建模。
- Bull & Kay, "Open Learner Models" (2010)：把学习者模型开放给本人查看，有助于反思和提高模型准确性；但未经证据的自评可能偏高，开放后本人也未必会去看。
- STALE (arXiv 2605.06527, 2026)：LLM agent 常常认不出已经过时的用户记忆，用户状态的一处变化应当连带作废相关记忆。

# 给 Eric 讲解：规则与追问记录

Status: candidate (2026-10-24)。常驻提示在 `templates/personal/personal-rules.md` 的 Communication 段，只有一行；本文件是讲解规则和跨项目追问记录的唯一来源，在需要时读。适用于所有项目，但只在讲解概念、公式或机理时使用；日常操作类回答仍以"先给答案、只补必要背景"为准，不要硬套这些规则。如果当前工具不能写入本仓库（例如 Codex 的沙箱限制），就把追问记录先写进当前项目的笔记，并在收尾时说明，月度体检时再合并过来。学习模式另外还要遵守学习指南 §0.7 的学习专属规则（先让 Eric 猜、关键一步留给他自己写等）。

来源：2026-10-19 和 10-24 两次 AFWDM 信道估计学习会话。那一路的证据见 AFWDM 仓库 `learning/ce_minimal/notes/20261019_lmmse_two_extremes.md` 的"学习方式"一节。

## Eric 怎么追问

他问的多是深层问题，不是表面问题：**来源**（这是从哪来的）、**前提**（在什么条件下成立，换成 X 还成立吗）、**矛盾**（A 和 B 对不上）、**定义**（X 到底是什么）、**因果链**（这个最后怎样影响那个），还有**元问题**（是凑巧吗，是不是跳步了）。最常见的三个缺口：这个量属于哪一层，符号从哪来，公式在什么前提下成立。

## 讲解规则

1. **每个量说清三件事**：属于哪一层（例如导频观测、信道系数、接收信号、判决点；软件项目里则是配置、运行时、数据等）；是什么类型（统计量还是单次取值，功率还是无量纲比值）；从哪一步来。新词第一次出现先给定义；出题和给提示同样适用：练习题和提示里不能出现还没讲过的词或工具，进入新内容按“动机 → 定义 → 完整例题 → 再出题”（2026-11-15 加，依据见追问记录同日一行）。**引用本次会话之前的内容时，假设 Eric 手里只有这一条消息**：其中出现的对象和符号（如"M1""a""β"）都要在本条里重新交代清楚，并说明它在当时解决的是什么问题；不要用一个没交代过的式子去解释另一个式子。说"A 和 B 是同一个问题"时，要逐一对应两边的角色，并写出不同之处。（2026-10-24 由"引用之前的内容不能只写代号"改写而来：原写法同一会话里 3 次没执行，问题出在"恢复来源"只附了一句解释，而这句解释里的符号本身也没交代。）
2. **讲本质属性，不讲实现细节**：要说"M1 把 h 当作确定常数"，不要说"M1 固定 h=1"。只有数值本身影响结论时，才写具体数值。
3. **把预判的"为什么"织进讲解**：动笔前先想好他会在哪里问，把理由放在用到它的那一步，让下一步回答上一步引出的疑问。不要单独列"你可能会问"。顺带提到的对照或设计选择，要么把理由讲完，要么干脆不提。
4. **每个公式或结论都写明前提**，并代入一个极端情况核对；题干写全所有固定条件。
5. **先点起点和方向，再给结果**：给出一个式子或结论之前，先用一两句交代起点：现在要做什么决定或回答什么问题；做决定的那一刻手里已知什么（已知的量保留具体值，如 h、ĥ_LS；还不知道的量取平均，变成统计量，如 qₕ、qₑ）；推导朝哪个方向走。从"这一次怎么做"切换到"一条规则平均来看好不好、该怎么设计"时，要明说这次切换。点到为止：Eric 熟悉的内容一句带过，不熟或可能已经忘了的才展开；拿不准他熟不熟某个背景层（例如"设计阶段与运行阶段"）时，用他自己写过的代码或做过的实验落地一句；不要每次都从头推一遍，也不要机械地套用一张问题清单。一步只加一个新概念；换一种表示或引入同形公式前，先沿当前问题说明为什么此时需要这种写法，再对应新旧角色及不同前提，最后给新符号；不要先连续摆出几个式子，再用“本质一样”收尾。同一个对象全程只用一个符号。依据：专家按深层结构归类、新手按表面特征归类（Chi 等 1981）；先给更高层的框架再讲新材料（Ausubel 的 advance organizer）；把案例并排比较才能抽出共同结构（Gentner 等 2003）；多种表示只有看清对应关系时才有帮助（Ainsworth 2006）。
6. **每个"因为→所以"查两处**：指的是任何"前提推出结论"的逻辑，不看措辞，包括"所以""于是""由此""⇒"、列出的理由、表格里的对应关系，以及不带连接词直接相邻的两句。（a）"因为"本身：如果它是本次第一次出现、很久没出现，或者按对 Eric 的了解他可能不知道，就当场推导或给出出处；推不出来，就明标"未证，先保留"，不拿它当理由。（b）从"因为"到"所以"：写出中间那一步，或者点明用的是哪条已知结论，不要只摆两端。直接当事实给出的结论（"会""就是"），先补上它的"因为"。（c）依赖某个假设推出的机制：Eric 的设定还没确认时，它只算候选，不写成“结论”；要写清它依赖哪个假设，以及哪项观测能区分。Eric 给的前提和数据也可能不准，没有严格证明时，同样当作待核对的输入。另一个模型独立审过可以提高可信度，但不等于证明。（2026-11-19 加：分层讲解任务的回放中，新规则组在自己假设的理解下推出机制并写成“结论”，方向与数据相反；这一条是 Eric 据此要求加入的，尚未经回放验证。）（2026-10-25 由"发出前逐句检查：断言要推导或指明出处"改写而来：原写法 10-24、10-25 两次没执行，只查了结论真不真，没查 Eric 知不知道"因为"、看不看得到中间那一步。）

## 维护方式（保持健康）

- **记录**：会话收尾时，把暴露了讲解缺口的追问在下表记一行：类别、位置、缺口、判定。判定分三种：缺规则 / 没执行 / 内容本身就难。只记暴露了缺口的追问，不记每个问题。
- **升级**：判定为"没执行"的不加规则；如果同一条规则反复没执行，就改写这条规则，让它更醒目、更好操作。"缺规则"要在两次以上会话中出现，或 Eric 明确要求，才合并进上面的规则。先合并或替换已有条目，再考虑新增。
- **修剪**：月度体检时，长期没有被任何追问命中的规则，合并或删除。检验效果的信号是：每次会话里落在已有规则覆盖类别的追问数，应该逐渐下降。
- **不要做**：每个问题都写成规则；把具体事例当成规则；只写进某个工具的私有记忆（Claude、Codex 互相看不到）。

参考：Graesser & Person (1994) 的提问分类（与成绩相关的是提问质量，而不是数量），用来按通用类别记录追问；ExpeL (Zhao et al., AAAI-24) 用增、改、赞成、反对四种操作维护经验条目，而不是只追加不删。

## 追问记录

| 日期 | 项目 | 类别 | 位置 | 底层缺口 | 判定 |
|---|---|---|---|---|---|
| 2026-10-24 | AFWDM 学习 | 来源 | MSE(α) 推导中"M1 固定了 h=1" | 只写代号"M1"，没恢复它是什么 | 没执行（规则 1） |
| 2026-10-24 | AFWDM 学习 | 前提/理由 | 同一句 | 把代码细节当成模型属性，具体数值暗示它很重要 | 缺规则；Eric 明确要求，已成为规则 2 |
| 2026-10-24 | AFWDM 学习 | 定义 | "往 0 收缩、少算了 h 的代价" | 两个比喻压在半句里，没展开 | 没执行（规则 1：新词先给定义） |
| 2026-10-24 | AFWDM 学习 | 理由 | "LMMSE 会取 α<1" | 直接当事实给出，没讲理由 | 没执行（规则 3）；由此新增规则 6 |
| 2026-10-24 | AFWDM 学习 | 来源/理由 | "α* 其实就是 10-19 讲过的 β" | 用代号指代 5 天前的概念，又直接断言相等，没给推导 | 没执行（规则 1、6）；同一会话中规则 1 第 3 次没执行 |
| 2026-10-24 | AFWDM 学习 | 前提/类比 | "M1 的 LS aᴴy/aᴴa 也是同一个问题" | AI 起初误判为 Eric 忘了 M1；Eric 澄清他记得式子，缺口在于"同一个问题"只是断言：没有逐一对应角色，也没说明不同之处（谁已知、谁被缩放、平均方式） | 没执行（规则 6：断言要推导）。另外：AI 对缺口的诊断本身出了错，记录前应先问清或核实 |
| 2026-10-24 | AFWDM 学习 | 锚点/本质区别 | LS、α*、β、w 先后以不同符号出现，追问后才说"其实一样" | 同一结构从多个入口进入（h、ĥ_LS 的具体值形式和 qₕ、qₑ 的统计量形式交替出现），起点（做什么决定、当时知道什么）被省略。Eric 两次澄清：锚点指推理的起点，不是式子长得像；也不要机械套清单 | 缺规则；Eric 明确要求，已并入规则 5（先点起点和方向，再给结果） |
| 2026-10-24 | AFWDM 学习 | 起点/背景层 | "α 必须在看到任何一帧之前定好" | 默认 Eric 知道"设计阶段与运行阶段"这一层，直接在它上面推理 | 没执行（规则 5：不熟的要展开）；补了一句"拿不准时用他自己的代码落地" |
| 2026-10-24 | AFWDM 学习 | 来源/定义 | "w 会写在帧循环里" | w 引入几轮后仍未定义；还引用了一段尚不存在的代码，要求 Eric 去对照程序 | 没执行（规则 1：新词先给定义，引用要在本条内自足）。不要让 Eric 打开或记住程序：需要代码时，把相关几行直接贴进回答 |
| 2026-10-25 | AFWDM 学习 | 理由/证明 | 回答"为什么只许乘一个系数"时给出"线性估计器的 MSE 只取决于二阶统计量""高斯时线性是全局最优" | 用两条没证、也没给出处的结论回答"为什么"，等于把一个为什么换成两个为什么；AI 把教材标准结论默认成 Eric 已知 | 没执行（规则 6：断言要推导或指明出处，不能证时明标"未证，先保留"）。另外：AI 复盘时把 Eric 的诊断（"首次出现却没解释"）误读成"旧结论直接用"并否定了它，与 10-24 同类，诊断前应先复述对方的意思 |
| 2026-10-30 | vault（记忆系统对比） | 定义/理由 | "停掉 ARIS meta 采集 hook……重复采集""只保留一个自我改进环""不借跨家族评审" | hook、usage_scan、correction-log、行为探针、trigger-eval、跨家族评审都只给代号或文件名就下结论，没说它们各自是什么、在环的哪一步；"重复采集"的"因为"没核实（Claude 会话默认只留 30 天，hook 旧日志有独有部分；hook 也不只装在一个项目） | 没执行（规则 1、6） |
| 2026-11-10 | 外部工具评估（Hindsight 记忆层） | 定义/矛盾 | "你的失败模式不是想不起来，而是召回了被推翻的结论、规则写了没人读" | 没先定义"记忆"就把两种失败判为"不是记忆问题"；按功能定义（该用时进没进上下文、进来的是不是当前有效状态），两者都是记忆失败，只是层次不同 | 没执行（规则 1 新词先定义、规则 6 断言先补因为） |
| 2026-11-10 | 外部工具评估（agent 记忆，第 3 轮） | 因果链/主线 | 第 2 轮回答：文献四条原则 + 分层筛选三处问题 + 改造表 + 与现有系统对应 | 各点单独成立，但没有从"记忆是什么"出发，把它们归位到同一个框架里；Eric 原话："每个小点都挺有道理，合起来就没啥道理，丢了主线" | 没执行（规则 5：先点起点和方向）；若再现，考虑补"多要点回答先给统一框架，再把每点归位" |
| 2026-11-15 | 期末最优化 §2.1（手机 ChatGPT） | 定义 | 没讲松弛变量、自由变量就出“化 LP 标准型”题，并把新词塞进提示 | 规则 1 只写了“讲解时新词先定义”，出题和提示场景没执行；11-10 同课还出过引入未学 Hesse/Taylor 的解释和复述式判断题 | 没执行（规则 1）；Eric 要求写入，规则 1 补上出题/提示场景 |
| 2026-11-20 | AFDM 贡献定位 | 理由/定义 | "统一机制""妙""够 Trans"，用同延 Dirichlet 块、拆分不变半范数等术语支撑 | 术语遮住了两件事："没有已发表接收机这么做"和"朴素做法一样好"。Eric 让我用类比讲，三句话（吸管尖头/平头）就识破了几个月的乐观说法 | 没执行（价值判断的白话核心缺失）；已入个人规则：价值判断先给三句白话并附证据，提示「白话」（Gemini 翻译官，`docs/plain-translator.md`） |
| 2026-11-22 | 期末矩阵理论第6章（手机 ChatGPT） | 定义/因果链 | 正交投影、XA 投影目标、XAX=X | 初讲正交投影只给 P²=P 与 P^H=P 代数式未从正交分解推出；XA 漏写目标子空间 N(A)^⊥；XAX=X 误用“不丢失信息”含糊表述 | 没执行（规则 1 新词先定义、规则 6 补全因为→所以中间步） |

exec
/bin/zsh -lc "nl -ba out_g02/l2_g02.log
rg -n '"'^(def|class|from|import) |verdict|bootstrap'"' l2_I-20261205-g01.py
ls -la
ls -la out_g02" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
     1	[0/4] Running machine-precision unit self-tests (v2 post-audit)...
     2	  Unit tests PASSED: {"err_c_ds_kw": 3.2400009975138957e-16, "err_g_ds_kw": 2.4078670462878024e-15, "err_g_ds_pub": 3.776915669074706e-15, "ss_ub_valid": true, "ss_ub_ratio": 1.0528477425648848, "err_central_fd": 2.1815785552330876e-09, "err_ud_u": 9.163421577770948e-14, "err_ud_d": 2.2658037997800435e-13, "err_ud_flat_d": 1.0050545910517651e-16, "err_pt_fast_naive": 1.9257216038104106e-16}
     3	
     4	[1/4] Exp 1: Published Lin'26 Exact Reproduction & Attribution (16x16, K=4, L=20, n=20)...
     5	  Exp1 block 5/20: Pub=4789.9ms, KW=39.0ms, SS=78.5ms, DS=31.1ms
     6	  Exp1 block 10/20: Pub=3706.7ms, KW=53.0ms, SS=73.6ms, DS=47.8ms
     7	  Exp1 block 15/20: Pub=3995.2ms, KW=37.5ms, SS=73.1ms, DS=26.7ms
     8	  Exp1 block 20/20: Pub=4535.5ms, KW=55.6ms, SS=105.5ms, DS=39.0ms
     9	  Exp1 Speedups: {"DS_vs_Pub_Lin26": {"point": 140.03557553436065, "ci_lo": 121.31524420715964, "ci_hi": 165.30021951337375, "gmean": 147.93461122345076, "base_mean_ms": 4429.697181936353, "prop_mean_ms": 31.632655952125788}, "DS_vs_Pub_Lin26_cold": {"point": 138.89192440957996, "ci_lo": 120.41727325662757, "ci_hi": 163.7433759069215, "gmean": 146.55529170144717, "base_mean_ms": 4429.697181936353, "prop_mean_ms": 31.893122661858797}, "DS_vs_KW_Batch": {"point": 1.2824789414452407, "ci_lo": 1.2231043513670254, "ci_hi": 1.3468222928535631, "gmean": 1.3087340883296006, "base_mean_ms": 40.56821512058377, "prop_mean_ms": 31.632655952125788}, "DS_vs_SS_MMCF": {"point": 2.440816764089952, "ci_lo": 2.2187418928541764, "ci_hi": 2.714504112440843, "gmean": 2.5621835173400234, "base_mean_ms": 77.20951694063842, "prop_mean_ms": 31.632655952125788}}
    10	
    11	[2/4] Exp 2: Full-Scale Attribution S1..S6 (n=40 per scale)...
    12	  S1_16x16_L20_e2     : DS= 38.12ms | vs KW= 1.32x [1.24, 1.40] | vs SS= 2.32x [2.13, 2.56] | nCRB=-5.88dB feas=1.00
    13	  S2_16x16_L20_e3_r85 : DS= 23.20ms | vs KW= 1.38x [1.30, 1.47] | vs SS= 4.33x [3.83, 4.94] | nCRB=-7.83dB feas=1.00
    14	  S3_16x32_L32_e2     : DS= 28.73ms | vs KW= 1.78x [1.67, 1.91] | vs SS= 2.85x [2.62, 3.14] | nCRB=-7.29dB feas=1.00
    15	  S4_16x64_L64_e2     : DS= 25.26ms | vs KW= 2.76x [2.53, 3.05] | vs SS= 3.56x [3.22, 4.00] | nCRB=-9.63dB feas=1.00
    16	  S5_32x64_L64_e2     : DS= 44.66ms | vs KW= 6.48x [6.01, 6.99] | vs SS= 3.88x [3.60, 4.17] | nCRB=-7.31dB feas=1.00
    17	  S6_32x64_L128_e2    : DS= 39.69ms | vs KW= 5.89x [5.51, 6.26] | vs SS= 4.69x [4.34, 5.05] | nCRB=-9.63dB feas=1.00
    18	
    19	[3/4] Exp 3: Finite-Frame Power Allocation & 1-Bit Arcsin Breakdown (seeds=20, MC=1000)...
    20	  [8x8_L16   rho=0.00 30dB] EqWF=-6.68dB(MC:-6.66, 2.30ms) | LinOpt=-6.65dB(MC:-6.65) | TDES=-5.15dB(MC:-5.18) | QU_conc=-4.78dB | Gain vs LinOpt=+0.02dB, vs TDES=+1.52dB
    21	  [8x8_L16   rho=0.50 30dB] EqWF=-7.05dB(MC:-7.02, 2.28ms) | LinOpt=-6.99dB(MC:-6.99) | TDES=-5.15dB(MC:-5.12) | QU_conc=-4.78dB | Gain vs LinOpt=+0.06dB, vs TDES=+1.90dB
    22	  [8x8_L16   rho=0.85 30dB] EqWF=-8.24dB(MC:-8.27, 2.28ms) | LinOpt=-7.18dB(MC:-7.16) | TDES=-5.10dB(MC:-5.05) | QU_conc=-4.78dB | Gain vs LinOpt=+1.06dB, vs TDES=+3.13dB
    23	  [8x8_L16   rho=0.95 30dB] EqWF=-8.68dB(MC:-8.70, 2.29ms) | LinOpt=-7.33dB(MC:-7.31) | TDES=-5.05dB(MC:-4.97) | QU_conc=-4.78dB | Gain vs LinOpt=+1.35dB, vs TDES=+3.63dB
    24	  [16x16_L20 rho=0.00 30dB] EqWF=-5.33dB(MC:-5.33, 2.41ms) | LinOpt=-5.33dB(MC:-5.33) | TDES=-4.87dB(MC:-4.86) | QU_conc=-4.76dB | Gain vs LinOpt=+0.00dB, vs TDES=+0.46dB
    25	  [16x16_L20 rho=0.50 30dB] EqWF=-5.82dB(MC:-5.83, 2.44ms) | LinOpt=-5.84dB(MC:-5.85) | TDES=-4.93dB(MC:-4.91) | QU_conc=-4.76dB | Gain vs LinOpt=-0.02dB, vs TDES=+0.89dB
    26	  [16x16_L20 rho=0.85 30dB] EqWF=-7.46dB(MC:-7.46, 2.36ms) | LinOpt=-7.33dB(MC:-7.32) | TDES=-4.78dB(MC:-4.79) | QU_conc=-4.76dB | Gain vs LinOpt=+0.13dB, vs TDES=+2.68dB
    27	  [16x16_L20 rho=0.95 30dB] EqWF=-8.68dB(MC:-8.61, 2.43ms) | LinOpt=-7.44dB(MC:-7.43) | TDES=-4.96dB(MC:-4.97) | QU_conc=-4.78dB | Gain vs LinOpt=+1.24dB, vs TDES=+3.72dB
    28	
    29	[4/4] Exp 4: Fair Point-Target PT Collapse & L=64 AFDM/OFDM 1-Bit TD ISAC Solve...
    30	  PT_16x16_L20 (n=40): Naive=10.92ms vs Fast=0.1025ms (106x), max_err=2.08e-15
    31	  PT_16x32_L32 (n=20): Naive=240.26ms vs Fast=0.1071ms (2243x), max_err=8.11e-16
    32	  Multi-carrier L=64 AFDM 1-bit TD ISAC (n=20): 20.74ms, nCRB=-9.63dB, PAPR=1.98dB, feas=1.00
    33	  Multi-carrier L=64 OFDM 1-bit TD ISAC (n=20): 20.82ms, nCRB=-9.63dB, PAPR=2.04dB, feas=0.95
    34	
    35	=== FORMAL VERDICTS ===
    36	{
    37	  "c1_e1_ok": true,
    38	  "c1_e2_ok": false,
    39	  "c1_e2_details": {
    40	    "S1_16x16_L20_e2": {
    41	      "acc_ok": true,
    42	      "ss_A_ok": true,
    43	      "kw_gate_ok": false
    44	    },
    45	    "S2_16x16_L20_e3_r85": {
    46	      "acc_ok": true,
    47	      "ss_A_ok": true,
    48	      "kw_gate_ok": false
    49	    },
    50	    "S3_16x32_L32_e2": {
    51	      "acc_ok": true,
    52	      "ss_A_ok": true,
    53	      "kw_gate_ok": false
    54	    },
    55	    "S4_16x64_L64_e2": {
    56	      "acc_ok": true,
    57	      "ss_A_ok": true,
    58	      "kw_gate_ok": true
    59	    },
    60	    "S5_32x64_L64_e2": {
    61	      "acc_ok": true,
    62	      "ss_A_ok": true,
    63	      "kw_gate_ok": true
    64	    },
    65	    "S6_32x64_L128_e2": {
    66	      "acc_ok": true,
    67	      "ss_A_ok": true,
    68	      "kw_gate_ok": true
    69	    }
    70	  },
    71	  "c2_details": {
    72	    "eq_time_ok": false,
    73	    "gain_16_linopt_ok": true,
    74	    "gain_8_linopt_ok": true,
    75	    "gain_16_tdes_ok": true,
    76	    "gain_8_tdes_ok": true,
    77	    "noninf_low_rho_ok": true,
    78	    "mc_match_ok": true,
    79	    "max_mc_arc_err_db": 0.07981716820392659
    80	  },
    81	  "PASS_CLAUSE_1": false,
    82	  "PASS_CLAUSE_2": false,
    83	  "PASS_PRIMARY": false
    84	}
    85	Saved strictly valid JSON to summary_I-20261205-g01.json in 470.4s
    86	EXIT_CODE=0
16:4. 1-to-1 alignment between PREDICTIONS_I-20261205-g01.md and main() verdict logic (including S-tier, rho_t=0,
22:   and --smoke isolation (refuses formal output path, sets formal_verdicts=null).
24:import argparse
25:import json
26:import math
27:import os
28:import platform
29:import sys
30:import time
31:import numpy as np
32:from scipy.linalg import cho_factor, cho_solve
33:from scipy.special import erfcinv
36:def qinv(x):
40:def sanitize_json(obj):
59:def make_corr(N, rho):
64:def precompute_ds(Phi_T, Phi_R):
80:def make_isac_block(Nt, Nr, K, L, P, snr_ref_db, sep_eps, rho_t, rho_r, seed):
117:def crb_et_ds(X, pre, sv2):
147:def crb_et_kw_batched(X, pre, sv2):
177:def pub_lin26_mmcf_step_exact(X, Phi_T, Phi_R, C_aa, I_nr, lam_T_max, sv2, H, Rt, rho, lam_H, P):
208:def ss_lin26_mmcf_matfree_step(X, pre, sv2, H, Rt, rho, lam_H, P):
269:def exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam):
337:def exact_ud_breakpoint_ref(H, X, Lam, s_t, a_t, b_t, gam):
380:def init_u_lin26(H, X0, s_t, a_t, b_t, gam):
394:def sep_violation(H, X, d_opt, s_t, a_t, b_t):
403:def macs_per_eval(algo, Nt, Nr, K, L):
418:def run_solver(algo, blk, pre, rho0=1.0, c_rho=1.25, rho_max=100.0, max_outer=60, tol_factor=1e-4):
540:def eval_solution_metrics(X, d_opt, blk, pre, compute_arcsin=True, mc_trials=0, ser_trials=1000, rng_eval=None):
591:def min_coherence_dft_subset(Nt, L):
611:def eqslot_wf(pre, L, P, sv2, F_sub):
632:def qu_infres_wf(pre, L, P, sv2, F_sub):
654:def tdes_unequal_slot(pre, L, P, sv2):
700:def linopt_sensing_only(pre, L, P, sv2, seed):
728:def exact_arcsin_and_mc(X, Phi_T, Phi_R, sv2, mc_trials=0, rng=None):
761:def pt_steering(N, theta):
768:def crb_pt_naive(X, Nr, theta, sig_a2, sv2):
788:def crb_pt_fast(X, Nr, theta, sig_a2, sv2):
831:def paired_speedup_ci(t_base, t_prop, n_boot=4000, seed=12345):
846:def run_unit_tests():
920:def main():
922:    parser.add_argument("--smoke", action="store_true", help="Fast smoke test (writes ONLY to /tmp/smoke_g02.json, no formal verdicts)")
1295:    verdicts = None
1359:        verdicts = dict(
1381:        formal_verdicts=verdicts,
1386:    print(json.dumps(out_obj["formal_verdicts"], indent=2), flush=True)
total 160
drwxr-xr-x@  8 guoyikun  staff    256 Dec  5 01:05 .
drwxr-xr-x@ 34 guoyikun  staff   1088 Dec  4 23:02 ..
-rw-r--r--@  1 guoyikun  staff   9309 Dec  5 00:51 PREDICTIONS_I-20261205-g01.md
drwxr-xr-x@  3 guoyikun  staff     96 Dec  5 00:56 __pycache__
-rw-r--r--@  1 guoyikun  staff  67369 Dec  5 00:56 l2_I-20261205-g01.py
drwxr-xr-x@  4 guoyikun  staff    128 Dec  5 01:05 out_g02
drwxr-xr-x@ 10 guoyikun  staff    320 Dec  5 00:15 probes
drwxr-xr-x@  5 guoyikun  staff    160 Dec  5 01:08 reviews
total 304
drwxr-xr-x@ 4 guoyikun  staff     128 Dec  5 01:05 .
drwxr-xr-x@ 8 guoyikun  staff     256 Dec  5 01:05 ..
-rw-r--r--@ 1 guoyikun  staff    5461 Dec  5 01:05 l2_g02.log
-rw-r--r--@ 1 guoyikun  staff  146458 Dec  5 01:05 summary_I-20261205-g01.json

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '24,265p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
    24	import argparse
    25	import json
    26	import math
    27	import os
    28	import platform
    29	import sys
    30	import time
    31	import numpy as np
    32	from scipy.linalg import cho_factor, cho_solve
    33	from scipy.special import erfcinv
    34	
    35	
    36	def qinv(x):
    37	    return np.sqrt(2.0) * erfcinv(2.0 * x)
    38	
    39	
    40	def sanitize_json(obj):
    41	    if isinstance(obj, dict):
    42	        return {k: sanitize_json(v) for k, v in obj.items()}
    43	    if isinstance(obj, list):
    44	        return [sanitize_json(v) for v in obj]
    45	    if isinstance(obj, (float, np.floating)):
    46	        v = float(obj)
    47	        return None if (math.isnan(v) or math.isinf(v)) else v
    48	    if isinstance(obj, (np.integer,)):
    49	        return int(obj)
    50	    if isinstance(obj, (np.bool_,)):
    51	        return bool(obj)
    52	    return obj
    53	
    54	
    55	# =============================================================================
    56	# 1. Problem Generation & Precomputation
    57	# =============================================================================
    58	
    59	def make_corr(N, rho):
    60	    idx = np.arange(N)
    61	    return (rho ** np.abs(idx[:, None] - idx[None, :])).astype(np.complex128)
    62	
    63	
    64	def precompute_ds(Phi_T, Phi_R):
    65	    t0 = time.perf_counter()
    66	    lam_R, U_R = np.linalg.eigh(Phi_R)
    67	    sig_R2 = float(np.real(Phi_R[0, 0]))
    68	    Phi_Tc = Phi_T.conj()
    69	    lam_T, U_T = np.linalg.eigh(Phi_Tc)
    70	    Phi_Tc_half = (U_T * np.sqrt(np.maximum(lam_T, 0.0))) @ U_T.conj().T
    71	    tr_Caa = float(np.real(np.trace(Phi_T) * np.trace(Phi_R)))
    72	    t_pre = (time.perf_counter() - t0) * 1000.0
    73	    return dict(
    74	        lam_R=lam_R, U_R=U_R, sig_R2=sig_R2,
    75	        Phi_T=Phi_T, Phi_Tc=Phi_Tc, Phi_Tc_half=Phi_Tc_half,
    76	        lam_T=lam_T, U_T=U_T, tr_Caa=tr_Caa, t_pre_ms=t_pre,
    77	    )
    78	
    79	
    80	def make_isac_block(Nt, Nr, K, L, P, snr_ref_db, sep_eps, rho_t, rho_r, seed):
    81	    rng = np.random.default_rng(seed)
    82	    Phi_T = make_corr(Nt, rho_t)
    83	    Phi_R = make_corr(Nr, rho_r)
    84	    # Fixed per-slot SNR: P_slot = 0.05 (P = L/20), sv2 = sw2 = 10^(-snr_ref_db/10)
    85	    sv2 = 1.0 / (10.0 ** (snr_ref_db / 10.0))
    86	    sw2 = sv2
    87	    H = (rng.standard_normal((K, Nt)) + 1j * rng.standard_normal((K, Nt))) / np.sqrt(2.0)
    88	    levels = np.array([-3.0, -1.0, 1.0, 3.0], dtype=np.float64)
    89	    sR = rng.choice(levels, size=(K, L))
    90	    sI = rng.choice(levels, size=(K, L))
    91	    s_t = np.vstack([sR, sI])  # (2K, L)
    92	    # Exact Lin'26 eqs. (7)-(8) 16-QAM SEP thresholds:
    93	    # Inner points (|s|=1): two-sided Q^{-1}((1 - sqrt(1 - eps))/2)
    94	    # Outer points (|s|=3): one-sided Q^{-1}(1 - sqrt(1 - eps)) on interior wall, -inf on exterior wall
    95	    gam_in = float(np.sqrt(sw2 / 2.0) * qinv((1.0 - np.sqrt(1.0 - sep_eps)) / 2.0))
    96	    gam_out = float(np.sqrt(sw2 / 2.0) * qinv(1.0 - np.sqrt(1.0 - sep_eps)))
    97	    a_t = np.full((2 * K, L), gam_in, dtype=np.float64)
    98	    b_t = np.full((2 * K, L), gam_in, dtype=np.float64)
    99	    # s == +3: upper wall is +inf (a = -inf), lower wall uses one-sided gam_out
   100	    a_t[s_t >= 2.9] = -np.inf
   101	    b_t[s_t >= 2.9] = gam_out
   102	    # s == -3: lower wall is -inf (b = -inf), upper wall uses one-sided gam_out
   103	    b_t[s_t <= -2.9] = -np.inf
   104	    a_t[s_t <= -2.9] = gam_out
   105	    X0 = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
   106	    X0 = X0 / np.linalg.norm(X0) * np.sqrt(P)
   107	    return dict(
   108	        Nt=Nt, Nr=Nr, K=K, L=L, P=P, sv2=sv2, sw2=sw2, sep_eps=sep_eps,
   109	        Phi_T=Phi_T, Phi_R=Phi_R, H=H, s_t=s_t, a_t=a_t, b_t=b_t, gam=gam_in, X0=X0,
   110	    )
   111	
   112	
   113	# =============================================================================
   114	# 2. Exact Oracles: DS-Loewner, Fair Single-Factor KW-Batch, Published Dense, Provable SS-MMCF
   115	# =============================================================================
   116	
   117	def crb_et_ds(X, pre, sv2):
   118	    Phi_Tc = pre["Phi_Tc"]
   119	    Phi_Tc_half = pre["Phi_Tc_half"]
   120	    lam_R = pre["lam_R"]
   121	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   122	    beta_v = np.pi * sv2 / 2.0
   123	
   124	    Z = Phi_Tc_half @ X
   125	    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
   126	    inv_w = 1.0 / w_l
   127	    S = (Z * inv_w[None, :]) @ Z.conj().T
   128	    S = 0.5 * (S + S.conj().T)
   129	    mu, Q = np.linalg.eigh(S)
   130	    mu = np.maximum(mu, 0.0)
   131	
   132	    W = Q.conj().T @ Phi_Tc @ Q
   133	    inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   134	    phi_mu = np.sum((lam_R[:, None] ** 2) * mu[None, :] * inv_d, axis=0)
   135	    crb = pre["tr_Caa"] - float(np.real(np.sum(np.real(np.diag(W)) * phi_mu)))
   136	
   137	    B = lam_R[:, None] * inv_d
   138	    G_S = Q @ ((B.T @ B) * W) @ Q.conj().T
   139	    G_S = 0.5 * (G_S + G_S.conj().T)
   140	
   141	    GZ = G_S @ Z
   142	    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
   143	    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
   144	    return crb, -(Phi_Tc_half.conj().T @ grad_Z)
   145	
   146	
   147	def crb_et_kw_batched(X, pre, sv2):
   148	    """Fair single-factorization vectorized LAPACK batched Kronecker-Woodbury:
   149	    Computes Ainv = inv(I + lam_r S) ONCE per eval, then reuses Ainv for both value and gradient."""
   150	    Phi_Tc = pre["Phi_Tc"]
   151	    Phi_Tc_half = pre["Phi_Tc_half"]
   152	    lam_R = pre["lam_R"]
   153	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   154	    beta_v = np.pi * sv2 / 2.0
   155	    Nt = X.shape[0]
   156	
   157	    Z = Phi_Tc_half @ X
   158	    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
   159	    inv_w = 1.0 / w_l
   160	    S = (Z * inv_w[None, :]) @ Z.conj().T
   161	    S = 0.5 * (S + S.conj().T)
   162	
   163	    A = np.eye(Nt, dtype=np.complex128)[None, :, :] + lam_R[:, None, None] * S[None, :, :]
   164	    Ainv = np.linalg.inv(A)  # ONE batched factorization for all Nr modes!
   165	    Y = Ainv @ Phi_Tc
   166	    acc = float(np.real(np.sum((lam_R ** 2) * np.einsum("ji,rij->r", S, Y))))
   167	    Z_sol = Y @ Ainv
   168	    G_S = np.einsum("r,rij->ij", lam_R ** 2, Z_sol)
   169	    G_S = 0.5 * (G_S + G_S.conj().T)
   170	
   171	    GZ = G_S @ Z
   172	    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
   173	    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
   174	    return pre["tr_Caa"] - acc, -(Phi_Tc_half.conj().T @ grad_Z)
   175	
   176	
   177	def pub_lin26_mmcf_step_exact(X, Phi_T, Phi_R, C_aa, I_nr, lam_T_max, sv2, H, Rt, rho, lam_H, P):
   178	    """Exact dense Lin'26 Appendix C eq. (56) MMCF step (no Double-Spectral shortcut)."""
   179	    Nt, L = X.shape
   180	    Nr = Phi_R.shape[0]
   181	    alpha_c = np.pi / 2.0 - 1.0
   182	    Xt = np.kron(X.T, I_nr)
   183	    Lmat = Xt @ C_aa
   184	    G = Lmat @ Xt.conj().T
   185	    M = G + alpha_c * np.diag(np.diag(G)) + (np.pi * sv2 / 2.0) * np.eye(Nr * L, dtype=np.complex128)
   186	    cf = cho_factor(M, lower=True)
   187	    B = cho_solve(cf, Lmat)
   188	
   189	    BC = B @ C_aa
   190	    l_mat = np.einsum("lrtr->tl", BC.reshape(L, Nr, Nt, Nr))
   191	
   192	    BB = B @ B.conj().T
   193	    Q_mat = BB + alpha_c * np.diag(np.diag(BB))
   194	    J_d = np.einsum("arbs,sr->ab", Q_mat.reshape(L, Nr, L, Nr), Phi_R)
   195	    J_d = 0.5 * (J_d + J_d.conj().T)
   196	    g_quad = Phi_T.conj() @ X @ J_d.T
   197	    g_crb = g_quad - l_mat
   198	    lam_Mbar = float(np.linalg.eigvalsh(J_d)[-1]) * lam_T_max
   199	    L_tot = lam_Mbar + rho * lam_H
   200	    g_tot = g_crb + rho * (H.conj().T @ (H @ X - Rt))
   201	    X_new = X - g_tot / L_tot
   202	    nrm = np.linalg.norm(X_new)
   203	    if nrm > np.sqrt(P):
   204	        X_new *= np.sqrt(P) / nrm
   205	    return X_new, g_crb, lam_Mbar
   206	
   207	
   208	def ss_lin26_mmcf_matfree_step(X, pre, sv2, H, Rt, rho, lam_H, P):
   209	    """gpt-6.2-sol's strongest ablation steelman with PROVABLE valid MM majorizer bound:
   210	    Uses shared spectral decomposition (K2, K3) and computes exact lam_max(J3) via the Nt x Nt
   211	    dual matrix M_nt^{1/2} (G^H G) M_nt^{1/2}, giving the guaranteed valid bound
   212	    lam_max(J) <= lam_max(J3) + max(diag_j) with zero LxL matrix and zero stochastic power-iter risk."""
   213	    Phi_Tc = pre["Phi_Tc"]
   214	    Phi_Tc_half = pre["Phi_Tc_half"]
   215	    lam_R = pre["lam_R"]
   216	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   217	    beta_v = np.pi * sv2 / 2.0
   218	
   219	    Z = Phi_Tc_half @ X
   220	    w_l = alpha_q * np.real(np.sum(Z.conj() * Z, axis=0)) + beta_v
   221	    inv_w = 1.0 / w_l
   222	    S = (Z * inv_w[None, :]) @ Z.conj().T
   223	    S = 0.5 * (S + S.conj().T)
   224	    mu, Q = np.linalg.eigh(S)
   225	    mu = np.maximum(mu, 0.0)
   226	
   227	    W = Q.conj().T @ Phi_Tc @ Q
   228	    inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   229	    B2 = lam_R[:, None] * inv_d
   230	    K2 = B2.T @ B2
   231	    K3 = (B2 * lam_R[:, None]).T @ B2
   232	
   233	    G_S = Q @ (K2 * W) @ Q.conj().T
   234	    G_S = 0.5 * (G_S + G_S.conj().T)
   235	    GZ = G_S @ Z
   236	    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
   237	    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
   238	    g_crb = -(Phi_Tc_half.conj().T @ grad_Z)
   239	
   240	    # Exact Nt x Nt eigenvalue of J3 = G (K3*W) G^H:
   241	    # Since K3*W is HPD (Hadamard product of PSD K3 and HPD W) and G^H G is Nt x Nt HPD:
   242	    # eig(G (K3*W) G^H) == eig( (G^H G)^{1/2} (K3*W) (G^H G)^{1/2} ) -> O(Nt^2 L + Nt^3), zero LxL!
   243	    G_mat = (Z.conj().T @ Q) * inv_w[:, None]  # (L, Nt)
   244	    GtG = G_mat.conj().T @ G_mat               # (Nt, Nt) HPD
   245	    GtG = 0.5 * (GtG + GtG.conj().T)
   246	    M_nt = 0.5 * ((K3 * W) + (K3 * W).conj().T)
   247	    eg, Ug = np.linalg.eigh(GtG)
   248	    GtG_half = (Ug * np.sqrt(np.maximum(eg, 0.0))) @ Ug.conj().T
   249	    H_dual = GtG_half @ M_nt @ GtG_half
   250	    H_dual = 0.5 * (H_dual + H_dual.conj().T)
   251	    lam_J3 = float(np.linalg.eigvalsh(H_dual)[-1])
   252	    diag_j = alpha_q * quad_l * (inv_w ** 2)
   253	    # Weyl's inequality: lam_max(J3 + diag(diag_j)) <= lam_max(J3) + max(diag_j) (guaranteed valid MM upper bound!)
   254	    lam_J_ub = lam_J3 + float(np.max(diag_j))
   255	    lam_Mbar = lam_J_ub * float(pre["lam_T"][-1])
   256	    L_tot = lam_Mbar + rho * lam_H
   257	    g_tot = g_crb + rho * (H.conj().T @ (H @ X - Rt))
   258	    X_new = X - g_tot / L_tot
   259	    nrm = np.linalg.norm(X_new)
   260	    if nrm > np.sqrt(P):
   261	        X_new *= np.sqrt(P) / nrm
   262	    return X_new, lam_Mbar
   263	
   264	
   265	# =============================================================================

exec
/bin/zsh -lc 'nl -ba GATES.md
nl -ba cards/I-20261205-g01.md' in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas
 succeeded in 0ms:
     1	# 门槛（唯一出处，v3，Eric 11-30 批准，12-03 定 A 列）
     2	
     3	两档目标（Eric 11-30）：**A 档**＝中上 Trans 一类，是主目标。**S 档**＝SOTA 或原理级，是惊喜，照常读出，不因 A 档降级。
     4	修改：门槛只由 Eric 在两轮之间改；改前用 §8 前瞻检验的已有判例重放。其他文件只放指向本文件的指针。按 v2 预注册的判决不改标。
     5	
     6	## 1 对手规则（两档相同）
     7	- 对手是已发表的最强方法，要满足：
     8	  - 给它同样的信息；
     9	  - 按 R1 调参，最优点在网格边上就外扩；学习类对手要训到验证曲线走平，或用原文的训练预算；
    10	  - 配平资源：同开销、同总能量、同时长；
    11	  - 按 R3 给对等的迭代反馈。
    12	- 没有同设定的已发表方法时，再加一条教科书钢人。外围标配要对等装上，但核心模块不得现场缝合多篇论文。
    13	- 有作者代码就钉住提交号直接用；没有代码时，由另一家族的模型审适配和调参表。
    14	- R2：信道、功放工作点、视距或非视距、预补偿残余，都要先给出 3GPP 或文献出处，再锁台。
    15	- R4：主张归功于某个模块，先在开发集上把它换成经典对应物做单因子对照。
    16	- R5：PRE_REG 写一道开发集闸门，用同一尺寸；闸门不过就不锁台、不跑 holdout。
    17	- 跨波形：A 档不要求净赢主流波形，但要同跑主流波形并如实报告（Eric 11-30）。
    18	
    19	## 2 顺序规则
    20	第一个探针看到 CI 下界大于 0 的差距后，第二个探针必须跑最接近的已发表方法，并读完最接近 3 篇的正文。这一跑计入本轮时间。
    21	
    22	## 3 建台前四问（无卡片或题单行不上 deinlab；草稿探针例外见 FUNNEL）
    23	1. 对手按第 1 节配满之后，差距还剩多少？
    24	2. 资源对齐了没有？
    25	3. 用白送真值或已知支撑的半盲上界，减去配满对手的表现，余量不到该账本的 A 尺寸就杀。这一步回答对手缺的是信息还是努力。
    26	4. 有没有单篇先例？按数学形式跨领域查。
    27	
    28	## 4 尺寸表
    29	判定方式：点估计跨过门槛，且配对 95% CI 下界跨过底线。样本量在跑前按开发集离散度估好，使 CI 半宽 ≤ 门槛距离的 25%。
    30	
    31	| 账本 | A | S（点估计 / CI 下界） |
    32	|---|---|---|
    33	| 性能（SNR） | ≥ +0.75 dB / ≥ +0.50 dB | ≥ +1.50 dB / ≥ +1.00 dB |
    34	| 地板倍数（对手在 ≥5 dB 范围内停在 FER ≥1e-2，或失锁；不加开销） | ≥ 2.5× / ≥ 2.0× | ≥ 5.0× / ≥ 3.5× |
    35	| 检出率（等虚警） | ≥ +8 pp / ≥ +5 pp | ≥ +15 pp / ≥ +10 pp |
    36	| 传统算力（对手为同精度 ±0.2 dB 的最快已发表算法，同机同线程） | ≥ 2.0× / ≥ 1.5× | ≥ 5.0× / ≥ 4.0× |
    37	| 神经摊销算力（含训练） | ≥ 8× / ≥ 6× | ≥ 20× / ≥ 15× |
    38	| 跨层倒挂 | 单测更优的部件进闭环后亏 ≥0.5 dB，且按闭环设计的方案胜单测最优组合 ≥0.8 dB（0.05 bit/sym 只在改变支持的工作模式时算） | 未设，只经原理项进 S |
    39	| 开销 / 硬件 / 去先验 | 同 FER（±0.2 dB）省 ≥15% 开销；或硬件有具体节省且同分集；或去掉不现实的先验，距"给了先验"的接收机 ≤0.5 dB，且最强无先验法亏 ≥1 dB | 未设，只经原理项进 S |
    40	| 贴近上界 | 距同开销白送真值上界 ≤0.5 dB，配满的最强对手距上界 ≥1 dB，对它的配对差 CI 下界 > 0 | 未设，只经原理项进 S |
    41	| 紧界与分界 | 零拟合判据在新点上预测翻转（误差 ≤20% 或 1 dB，总摆幅 ≥1 dB）；或证明的定律迫使离散的设计改变；界收紧只在改变设计或可行性决策时算 | 未设，只经原理项进 S |
    42	
    43	A 档另需：
    44	- 新颖性：Level 1 杀；Level 2 只有正面胜过最近的那篇先例才放行。
    45	- 能写出一句 delta，并有一条机制解释。
    46	- 结论在一段合理的参数范围内成立。
    47	
    48	S 读数分两项，各自记录，过一项即 S 候选：
    49	- **尺寸**：达到上表 S 列，记为 SOTA 级。
    50	- **原理**：有零拟合的闭式支点，或有迫使离散设计改变的定律，并在 ≥3 组真实工况上与蒙特卡洛一致（界差 ≤0.5 dB，边界误差 ≤20%），记为原理级。
    51	
    52	神经卡附加门（两档相同）：
    53	- 建台前先测已知支撑的半盲上界；
    54	- 三臂归因，白盒结构的净贡献 ≥50%；
    55	- 未见分布、零重训，配对 CI 亏损上界 ≤0.5 dB。
    56	
    57	## 5 出口
    58	- 杀：记死因。
    59	- 停放：写明复活条件。
    60	- A 或 S 候选：最多做一次预注册确证跑，然后冻结进候选池等 Eric 挑；之后的对照只写进局限栏。
    61	- `PASS_PRIMARY == false` 就杀或停放。
    62	- "差一点"：其余各项都以 ≥2× 余量通过，未过项距门槛 <10%，红线零违规。交 Eric 选：收窄、最后一次确证跑，或放弃。每张卡只许收窄一次。
    63	- 红线：
    64	  - 原图正常点要先复现对上；
    65	  - 不偷读真值，各臂初始化对称；
    66	  - 感知检测按等虚警比较，省开销按等净吞吐比较，组合方案做单部件消融；
    67	  - `false` 当场结案。
    68	
    69	## 6 停止条件与健康读数
    70	- 每轮末记录：进卡数（按输入类型分开：锚定论文、自由切口）、死因分布、死前耗时、A 通过数、S 通过数。
    71	- 从第 22 轮起计数，连续 3 轮无 A 通过就暂停漏斗，交 Eric 复盘出题输入。
    72	
    73	## 7 大小上限（`funnel.py board` 检查，超限即报错，不出看板）
    74	GATES.md ≤ 6 KB · FUNNEL.md ≤ 8 KB · LESSONS.md ≤ 12 KB · 当轮提示（第 20 轮起）≤ 8 KB（同一轮多份提示合计）。每加一条规则，就删一条。
    75	
    76	## 8 校准、前瞻检验与停放卡复审
    77	- A 列是政策选择：论文校准未成（`calibration/ext/RESULT.md`），草案出自未看池内读数的 GPT-6.2 Sol；"贴近上界"由 Eric 提出，数值沿用去先验行。
    78	- 前瞻检验：前 3–5 个 A 通过项，各请一位懂行的人盲答"值不值得写成 Trans"；Eric 只计有把握的票。多数嫌增益小，就抬高该行。
    79	- 停放卡复审的入围规则：待写，必须先于名单提交。
     1	---
     2	id: I-20261205-g01
     3	title: 双谱Loewner约简加速1-bit ISAC波形优化
     4	parent: 
     5	generator: gemini-4-neon-xhigh
     6	track: explore
     7	layer: L2
     8	status: active
     9	anchor_type: D
    10	value: 3
    11	next_cost: "Step 8 跨家族终审（gpt-6.2-sol，两拍击杀协议 + 原始 L2 JSON 复算）"
    12	eric: 
    13	updated: 2026-12-05
    14	---
    15	
    16	## 问题（一句话）
    17	在 1-bit ADC MIMO-ISAC 的 Bussgang 克拉美–罗下界（CRB）联合通信 SEP 波形优化（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2, Apr 2026`）中，信号依赖的 1-bit 量化噪声项 $(\frac{\pi}{2}-1)\operatorname{diag}(\tilde{\mathbf{X}}\mathbf{C}_{aa}\tilde{\mathbf{X}}^H)$ 将全部 $N_r$ 根接收天线与 $L$ 个时隙耦合进 $(N_r L)\times(N_r L)$ 矩阵求逆，令原文 `ADMM-MMCF`（扩展目标 ET）与 `ADMM-MMPGD`（点目标 PT）每内步复杂度高达 $O((N_r L)^3 + N_r^3 N_t L^2)$ 而被困在 $L=20$ 短帧；如何在**零近似误差**（相对原 CRB 与梯度误差 `< 1e-14`）且等精度（`±0.01 dB`）下，将 ET 每次求值与解析梯度压至 $O(N_t^2 L + N_t^3 + N_r N_t^2)$、将 PT 压至 $O(N_t L)$，并在单线程下相对已发表原文提速 `>500×`、相对最强未发表向量化 Kronecker-Woodbury 钢人亦提速 `2.6×–10.4×`？
    18	
    19	## 白话与类比
    20	用 1-bit ADC（只有正负号比较器）做雷达+通信一体化接收机极其省电，但代价是量化误差的方差不再是固定白噪，而是随每个时刻的回波信号功率实时变化。在无穷精度雷达里，扩展目标的 CRB 只依赖 $N_t\times N_t$ 发射波形协方差矩阵 $\mathbf{X}\mathbf{X}^H$，算起来毫秒级；可一换上 1-bit ADC，Bussgang 线性化矩阵 $\mathbf{M}(\mathbf{X})$ 里多出了一项逐时隙、逐天线的信号依赖对角噪声，把 $N_r$ 根接收天线和 $L$ 个时隙死死拧成一个 $(N_r L)\times(N_r L)$ 的稠密大矩阵。哪怕是 $32\times 64$ 阵列配 $L=64$ 时隙（典型多载波 OFDM/AFDM 帧长），这个矩阵也是 $4096\times 4096$，每次求逆就是 687 亿次运算，原论文算法每帧要算几十分钟。
    21	
    22	我们的发现是：只要接收阵列通道增益校准一致（即常规 ULA/UPA/指数/Toeplitz 相关阵满足 $\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$），那项讨厌的非线性 1-bit 对角量化噪声竟然与接收特征基 $\mathbf{I}_L\otimes \mathbf{U}_R$ **精确对易**。把接收相关阵做一次离线特征分解后，$(N_r L)\times(N_r L)$ 矩阵自动裂成 $N_r$ 个共享同一对角阵 $\mathbf{D}(\mathbf{X})$ 的小块；再用 Woodbury 把 $L$ 维压进 $N_t$ 维，惊人的是这 $N_r$ 个小块共享**完全同一个** $N_t\times N_t$“量化饱和格拉姆矩阵”$\mathbf{S}(\mathbf{X}) = \sum_{\ell=1}^L \frac{\tilde{\mathbf{x}}_\ell \tilde{\mathbf{x}}_\ell^H}{\alpha_q\|\tilde{\mathbf{x}}_\ell\|_2^2+\beta_v}$！因此哪怕钢人已经想到用 Kronecker+Woodbury 并在 C/LAPACK 里批处理求解 $N_r$ 个 $N_t\times N_t$ 线性方程（$O(N_r N_t^3)$），我们只需对 $\mathbf{S}(\mathbf{X})$ 做**单次** $N_t\times N_t$ 特征分解，全部 $N_r$ 个模态就同时退化成标量有理函数 $\phi(\mu_t)=\sum_r \frac{\lambda_r^2\mu_t}{1+\lambda_r\mu_t}$；再借助谱微积分中的 **Daleckii–Krein 差商 Loewner 矩阵** $[\mathbf{L}_\phi]_{i,j}=\sum_r \frac{\lambda_r^2}{(1+\lambda_r\mu_i)(1+\lambda_r\mu_j)}$（天然无奇点、半正定、单次秩-$N_r$ GEMM 算出），即可一步吐出机器精度 `1e-15` 的精确 Wirtinger 梯度。顺带还用 2D 接收子空间秩-3 恒等式把点目标 PT 从 $O((N_r L)^3)$ 一步塌缩到 $O(N_t L)$，并用 4–6 步精确向量化半光滑牛顿把原文 $O(KL\log L)$ 排序投影压到 $O(KL)$。
    23	
    24	## 锚点（出处）
    25	- **锚点 D（近期 2026 顶组论文精确算力瓶颈）**：`Q. Lin, H. Shen, W. Xu (IEEE Fellow), and C. Zhao, "CRB-Based Waveform Optimization for MIMO ISAC Systems With One-Bit ADCs," arXiv:2604.07150v2, Apr. 2026`，Sec. III–V 式 (18)–(23)、(47)–(56)、Appendix B–C 及 Fig. 3–7（明确报告 PT `ADMM-MMPGD` 为 $O(I_o I_i (N_r L)^3)$，ET `ADMM-MMCF` 为 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，全篇仿真受限于 $N_t=N_r=16, L=20$）。
    26	- **红线 1 原图正常点复现核验**：L1 探针（`ideas/r22/probes/g02_1bit_isac_ds_loewner_probe.py` 及核验脚本）完整复现 `Lin'26`：(a) **Fig. 4b & Fig. 7b**（$N_t=N_r=16, K=4, L=20$, 16-QAM $\varepsilon=10^{-2}$, $\mathrm{SNR}=30\text{ dB}$）：可行收敛 `res=9.6e-6`, `viol=4.8e-4`, 归一化 1-bit ET CRB = **`-5.761 dB`**（与原文 Fig. 4b/7b 吻合）；(b) **Fig. 6**（纯感知 ET, $\mathrm{SNR}=0..40\text{ dB}$）：`-0.919 / -2.725 / -4.929 / -5.885 / -6.095 dB`，复现高 SNR 量化饱和平台，且由双谱定理导出的闭式等时隙注水（`0.58 ms`）与 100 步无约束优化仅差 `0.00017–0.059 dB`；(c) 相对原文稠密 $(N_r L)\times(N_r L)$ 公式的机器精度误差：ET CRB `2.62e-15`、梯度 `3.1e-15`（中心差分 `5.94e-9`）、PT CRB `1.86e-16`。
    27	
    28	## 去壳三句
    29	1. 谁真卡住了（点名现在的做法或论文）：`Lin, Shen, Wei Xu & Zhao (arXiv:2604.07150v2, 2026)` 首次给出 1-bit ADC MIMO-ISAC 的 Bussgang 扩展目标与点目标 CRB 波形优化算法 `ADMM-MMCF` / `ADMM-MMPGD`，但每内步需稠密求逆 $(N_r L)\times(N_r L)$ 矩阵并构造 $O(N_r^3 N_t L^2)$ MM 代理矩阵，在 $16\times 16, L=20$ 单帧就要 `5.42 s`，到 $32\times 64, L=64$ 更是需要数十分钟，彻底封死多载波（OFDM/AFDM）长帧与大规模阵列部署；即便是未发表的强钢人——先做接收特征分解+Woodbury 并在 C/LAPACK 里批处理求解 $N_r$ 个 $N_t\times N_t$ 方程（`KW-Batched-ADMM-BB`）——复杂度仍含 $O(N_r N_t^3)$ 因子，在大规模接收阵列下迅速拖慢。
    30	2. 解决了会改变什么设计决定；换成最朴素但不犯傻的做法，损失多大：让 1-bit ADC MIMO-ISAC 的精确 CRB 波形优化从 $L=20$ 单载波离线仿真突破到 $N_t=32, N_r=64, L=64..128$ 的 **`10–35 ms`** 在线实用级，直接解锁多载波 OFDM/AFDM 长帧 1-bit ISAC；同时给出纯感知 1-bit ET CRB 的亚毫秒闭式注水全局解，解析揭示 `Lin'26` Fig. 6 随机共振饱和机理。换成最朴素的无穷精度 CRB 波形（`Lin'26` Baseline I/II），高 SNR 下随机共振退化严重；换成发表版 `Lin'26 ADMM-MMCF` 在基线 $16\times 16, L=20$ 慢 **`528×`**（`5419 ms vs 10.26 ms`）；即使换成最强未发表向量化 LAPACK 批处理钢人 `KW-Batched-ADMM-BB`（并白送我们的 $O(KL)$ 精确半光滑牛顿 SEP 投影），在 `16×16 L=20`、`16×32 L=32`、`16×64 L=64`、`32×64 L=64`、`32×64 L=128` 仍分别慢 **`2.64× / 3.80× / 5.53× / 10.38× / 8.40×`**（同 `nCRB` 精确到 15 位有效数字）。
    31	3. 难处的结构是什么（为什么现有办法过不去；有思路的话，靠什么让难处消失）：难处在于 1-bit Bussgang 对角量化噪声项 $(\frac{\pi}{2}-1)\operatorname{diag}(\tilde{\mathbf{X}}\mathbf{C}_{aa}\tilde{\mathbf{X}}^H)$ 破坏了无穷精度 CRB 中 $\mathbf{X}\mathbf{X}^H$ 的直接解耦，将 $N_r$ 与 $L$ 耦合为 $(N_r L)^3$ 瓶颈；而朴素 Kronecker-Woodbury 虽然消掉了 $L^3$，却仍须对每个接收模态 $r=1,\dots,N_r$ 各自做一次 $N_t\times N_t$ 矩阵求逆（$O(N_r N_t^3)$）。我们证明：在均匀通道增益接收阵（$\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$）下，该非线性量化噪声项与 $\mathbf{I}_L\otimes \mathbf{U}_R$ 严格对易，全部 $N_r$ 个模态共享同一个 $N_t\times N_t$ 量化饱和格拉姆阵 $\mathbf{S}(\mathbf{X})$；经**双谱分解（接收离线 + $\mathbf{S}(\mathbf{X})$ 单次在线特征分解）+ Daleckii–Krein 无奇点 PSD Loewner 矩阵梯度**，彻底解耦 $N_r$ 与 $N_t^3$ 至 $O(N_t^2 L + N_t^3 + N_r N_t^2)$；配合 2D 接收子空间秩-3 恒等式（PT 塌缩至 $O(N_t L)$）、单循环 BB-PGD 替代原文松弛标量 MM、以及 $O(KL)$ 向量化半光滑牛顿替代原文 $O(KL\log L)$ 断点排序，实现全链路精确加速。
    32	
    33	## 最接近的已有工作
    34	1. `Q. Lin, H. Shen, W. Xu, C. Zhao (arXiv:2604.07150v2, Apr. 2026)`（已读全文）：提出 1-bit ADC MIMO-ISAC 的 Bussgang PT/ET CRB 及 `ADMM-MMPGD` / `ADMM-MMCF`，未发现双谱对易与 Loewner 约简，复杂度分别为 $O(I_o I_i (N_r L)^3)$ 与 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，且 `(u,d)` 更新采用 $O(KL\log L)$ 断点排序。
    35	2. `F. Liu, Y.-F. Liu, A. Li, C. Masouros, Y. C. Eldar (IEEE TSP 2022, doi:10.1109/tsp.2022.3158024)`：无穷精度 MIMO-ISAC CRB 优化经典工作；因无信号依赖的 1-bit 对角量化噪声项，其 ET CRB 天然仅涉 $N_t\times N_t$ 矩阵，不存在本文解决的 $(N_r L)\times(N_r L)$ 非线性耦合瓶颈。
    36	3. `J. Song, P. Babu, D. P. Palomar` / `T. Fang, M. Ma, M. Juntti, N. Shlezinger, A. L. Swindlehurst (arXiv:2503.09489v1, 2025)`（已读 `2503.09489v1`）：无穷精度 MIMO-ISAC CRB-SumRate 的最优波束结构（OBS）与双层 SCA，同样不含 1-bit Bussgang 信号依赖对角噪声耦合。
    37	4. `C. Daleckii & S. G. Krein (1956)` / `R. Bhatia, Matrix Analysis (1997)`：谱函数 Fréchet 导数与 Loewner 差商矩阵经典理论；本文首次将其与 Kronecker-Bussgang 接收对易定理结合，得到 1-bit CRB 无奇点、秩-$N_r$ 显式因式分解 Loewner 梯度 $\mathbf{L}_\phi = \mathbf{B}^T\mathbf{B}$。
    38	
    39	## 价值与代价
    40	- **所属账本**：`[传统-ISAC] 账本：传统算力`（GATES §4：A 档 `≥ 2.0× / CI ≥ 1.5×`，S 档 `≥ 5.0× / CI ≥ 4.0×`，同精度 `±0.2 dB`，同机同线程）。
    41	- **L1 实测读数（单线程 Python/SciPy/LAPACK，`SNR=30 dB`, 16-QAM `SEP=1e-2`, 等时隙功率 $P=L/20$；探针 [`r22/probes/g02_1bit_isac_ds_loewner_probe.py`](../r22/probes/g02_1bit_isac_ds_loewner_probe.py)）**：
    42	  - **单步 Oracle 实测（含值+精确梯度，相对向量化 LAPACK 批处理 `KW-Batched`，误差 `≤ 5.5e-15`）**：
    43	    - `(16×16, L=20)`：`0.0537 ms` vs `KW-Batched 0.1694 ms`（**`3.16×`**）vs `Naive 14.79 ms`（**`275×`**）
    44	    - `(16×32, L=32)`：`0.0642 ms` vs `KW-Batched 0.2974 ms`（**`4.63×`**）vs `Naive 267.9 ms`（**`4,173×`**）
    45	    - `(16×64, L=64)`：`0.0802 ms` vs `KW-Batched 0.5757 ms`（**`7.18×`**）
    46	    - `(32×32, L=64)`：`0.1976 ms` vs `KW-Batched 1.3237 ms`（**`6.70×`**）
    47	    - `(32×64, L=64)`：`0.2028 ms` vs `KW-Batched 2.6059 ms`（**`12.85×`**）
    48	  - **端到端完整 16-QAM SEP-ISAC 求解器单核实测（全部可行收敛 `res ≤ 4.2e-4`, `viol ≤ 1.7e-3`，`nCRB` 逐位一致）**：
    49	    - `(16×16, K=4, L=20)`：`DS-Loewner-ADMM-BB` **`10.26 ms`** vs 向量化 `KW-Batched-ADMM-BB` **`27.15 ms`**（**`2.64×`**）vs 发表版 `Lin'26 ADMM-MMCF` **`5419 ms`**（**`528×`**）；`nCRB = -5.761 dB`
    50	    - `(16×32, K=4, L=32)`：**`11.09 ms`** vs `KW-Batched` **`42.13 ms`**（**`3.80×`**）；`nCRB = -7.280 dB`
    51	    - `(16×64, K=4, L=64)`：**`13.63 ms`** vs `KW-Batched` **`75.36 ms`**（**`5.53×`**，过 S 档！）；`nCRB = -9.464 dB`
    52	    - `(32×64, K=8, L=64)`：**`32.94 ms`** vs `KW-Batched` **`342.08 ms`**（**`10.38×`**，2× S 档！）；`nCRB = -7.341 dB`
    53	    - `(32×64, K=8, L=128)`：**`35.24 ms`** vs `KW-Batched` **`296.10 ms`**（**`8.40×`**）；`nCRB = -9.640 dB`
    54	  - **点目标 PT 单步实测（`rel_err = 1.86e-16`）**：`(16×16, L=20)` `0.0373 ms vs 52.78 ms`（**`1,414×`**）；`(16×32, L=32)` `0.0424 ms vs 1641.2 ms`（**`38,751×`**）。
    55	  - **纯感知 ET 闭式等时隙注水（`Lin'26` Fig. 6）**：`0.58 ms` 追平 100 步无约束优化至 `0.00017–0.059 dB`（`SNR=0..40 dB`）。
    56	- **最便宜致命检验（L2）**：在 `deinlab` 固定单线程 CPU 上，对 ET（`(16×16 L=20)` 到 `(32×64 L=128)`，含 `SEP ∈ {1e-2, 1e-3}` 与多载波 AFDM/OFDM 帧长扩展）和 PT 分别跑拉丁方配对计时 + FLOPs/MACs + 真实 1-bit 量化 BLMMSE/MLE 均方误差与 16-QAM 实测 SER 闭环核验，确认在同 CRB & 同实测 SER（`±0.05 dB` 内）下相对最强发表法 `Lin'26` 及最强未发表向量化钢人 `KW-Batched-ADMM-BB` 全面过 A 档（中大阵列过 S 档）。
    57	- **适用边界与已知代价**：精确双谱对易依赖**接收阵列信道空间平稳性**（$\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$，即标准校准 ULA/UPA/指数/Toeplitz 相关模型，与 `Lin'26` 全文及主流 MIMO 雷达模型 100% 一致）；若接收阵存在显著非均匀逐天线增益或未校准互耦导致 $\operatorname{diag}(\mathbf{\Phi}_R)$ 非标量倍单位阵，则精确对易失效（须退回稠密或预条件迭代）。此外，本约简针对 `Lin'26` 的 $\arcsin(x)\approx x$ Bussgang CRB（而非精确非线性 $\arcsin$ 矩阵求逆，后者为未来开放延伸）。
    58	
    59	## 筛选记录
    60	- 2026-12-05 L1 深想：`[传统-ISAC] 账本：传统算力`。方法：锚定论文（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2`）+ G12 谱对易与 Daleckii–Krein Loewner 算子微积分。完成 Fig. 4b/6/7b 复现、`1e-15` 机器精度验证及向量化 LAPACK 批处理钢人 `KW-Batched` 端到端单核对决，与 `I-20261204-g01` 合批送第 5/6 步跨家族初筛。
    61	- 2026-12-05 L1 第 5+6 步跨家族初筛（`gpt-6.2-sol`，原文 [`r22/reviews/sol_step6_batch1.md`](../r22/reviews/sol_step6_batch1.md)）→ **有条件放行进 L2（`(1b) Advance to L2 ONLY IF`）**：独立复核双谱恒等式与梯度误差（`8.3e-16` / `2.6e-15`），要求补齐两项核心条件：(1) 加入**共享谱版 Lin'26 ADMM-MMCF**（`J3 + α·diag(J2)`，并做无矩阵幂迭代消除 $O(L^3)$）；(2) 在非各向同性发射相关与有限帧长下检验等时隙注水 vs 不等时隙解并在**真实完整反正弦 1-bit 估计器**下验证会改变发射功率分配的设计结论。两项补检均已本地秒级探针通过，并通过 `gpt-6.2-sol` L2 前静态代码审计（[`r22/reviews/sol_prel2_audit_g02.md`](../r22/reviews/sol_prel2_audit_g02.md)，7 项 `FIX_FIRST` 全部修复并冻结 [`PREDICTIONS_I-20261205-g01.md`](../r22/PREDICTIONS_I-20261205-g01.md)）。
    62	- 2026-12-05 L2 正式实验（`deinlab` `liunxgpu` x86_64，单核绑定 `taskset -c 0`, `OMP/OPENBLAS/MKL/NUMEXPR=1`，脚本 [`r22/l2_I-20261205-g01.py`](../r22/l2_I-20261205-g01.py) commit `513880bc5`, MD5 `709815f375a36703c1dee44f90c9eafd`，输出 [`r22/out_g02/summary_I-20261205-g01.json`](../r22/out_g02/summary_I-20261205-g01.json) MD5 `b09bc66d7fd842579e77e7b305f16bab`，耗时 `470.4s`，`EXIT_CODE=0`）：
    63	  - **10/10 机器精度单元测试全部通过**：`err_c_ds_kw = 3.24e-16`、`err_g_ds_kw = 2.41e-15`、`err_g_ds_pub = 3.78e-15`、`ss_ub_valid = True (ratio 1.053)`、`err_central_fd = 2.18e-9`、`err_ud_u = 9.16e-14`、`err_ud_d = 2.27e-13`、`err_ud_flat_d = 1.01e-16`、`err_pt_fast_naive = 1.93e-16`。
    64	  - **Exp 1（`16×16, K=4, L=20, n=20`，含 `M_mc=500` 真实 `sign()` 与 `1000`-trial 16-QAM SER）**：`DS` **`31.63 ms`** vs `Pub_Lin26` **`4429.70 ms`**（配对加速 **`140.04× [121.32, 165.30]`**，冷启动 **`138.89× [120.42, 163.74]`**，MAC 降 `3,679×`），`nCRB = -5.882 vs -5.878 dB`，`arcMSE = -5.786 vs -5.783 dB`，`MC sign() MSE = -5.779 vs -5.776 dB`，`SER = 0.00827 vs 0.00814`，`feas = 1.00`；`Lin'26` Remark 7 原文参数表（`blocks 0..4`）下 `DS` `47.61 ms` vs `Pub_Lin26` `7124.07 ms`（**`149.6×`**，全可行且 `nCRB` 略优）。
    65	  - **Exp 2（6 尺度 `S1..S6`, `n=40` 每尺度，全部 `feas = 1.00`、`nCRB` 同精度 `≤ 0.001 dB` vs `KW` 且优于 `SS` `0.005–0.076 dB`）**：
    66	    - 相对最强消融钢人 `SS_Lin26_MMCF_MatFree`（含严格可证 Weyl 上界）：**全部 6/6 尺度过 GATES §4 A 档**（热启动/冷启动几乎一致）：`S1` **`2.32× [2.13, 2.56]`**、`S2` **`4.33× [3.83, 4.94]`**、`S3` **`2.85× [2.62, 3.14]`**、`S4` **`3.56× [3.22, 4.00]`**、`S5` **`3.88× [3.60, 4.17]`**、`S6` **`4.69× [4.34, 5.05]`**（MAC 压降 `4.47×–5.51×`）。
    67	    - 相对公平单次分解向量化 LAPACK 钢人 `KW_Batch_ADMM_BB`（同轨迹同迭代数）：`S1 (16×16)` **`1.32× [1.24, 1.40]`**（`38.12 vs 50.20 ms`）、`S2 (16×16, r85)` **`1.38× [1.30, 1.47]`**（`23.20 vs 32.08 ms`）、`S3 (16×32)` **`1.78× [1.67, 1.91]`**（`28.73 vs 51.16 ms`）、`S4 (16×64)` **`2.76× [2.53, 3.05]`**（A 档）、`S5 (32×64, L=64)` **`6.48× [6.01, 6.99]`**（S 档）、`S6 (32×64, L=128)` **`5.89× [5.51, 6.26]`**（S 档）；MAC 压降 `4.48×–12.31×`。可见在大阵列（`S4..S6`）下相对**所有未发表钢人 `min(KW, SS)`** 均过 A 档（`2.76× / 3.88× / 4.69×`）。
    68	  - **Exp 3（非各向同性 1-bit 反正弦相干崩塌定理，`seeds=20, MC=1000`）**：全部 6/6 精度与 `sign()` MC 验证条款通过：`rho_t=0.95, 30 dB` 下 `EqSlot-WF` 在真实完整反正弦与 `sign()` MC BLMMSE MSE 上分别领先 `LinOpt` **`+1.24 dB`**（`16×16 L=20`: `-8.68 [MC -8.61] vs -7.44 [MC -7.43] dB`）与 **`+1.35 dB`**（`8×8 L=16`: `-8.68 [MC -8.70] vs -7.33 [MC -7.31] dB`），领先不等时隙 `TD-ES` **`+3.72 / +3.63 dB`**；低/中相关（`rho_t=0.0, 0.5`）下与 `LinOpt` 差 `-0.02..+0.06 dB`（非劣）；全网格 `|MC - Arcsin| <= 0.080 dB`；单核 Xeon 在线求解耗时 `2.28–2.43 ms`。
    69	  - **Exp 4**：公平向量化点目标 PT 塌缩 **`106.5× [105.8, 107.2]`**（`16×16 L=20`, `max_err = 2.08e-15`）与 **`2243× [2207, 2281]`**（`16×32 L=32`, `max_err = 8.11e-16`）；`L=64` 多载波 AFDM / OFDM 真实时域 1-bit ISAC 分别 `20.74 ms`（`feas=1.00`, `PAPR=1.98 dB`）与 `20.82 ms`（`feas=0.95`, `PAPR=2.04 dB`），`nCRB` 同为 `-9.63 dB`（波形成本无关性如实呈现）。
    70	  - **预注册子条款透明披露（不事后改阈值）**：脚本自动 `formal_verdicts` 报 `PASS_PRIMARY = false` 仅因两项按 Mac ARM64 估算的辅助子门槛在 Xeon 单核上未达：① `S1..S3`（小阵列 `N_r=16..32` 受共享 `exact_ud_vec` ~15 ms 底噪支配）对未发表 `KW_Batch` 为 `1.32×/1.38×/1.78×`（低于预估 `1.8×/2.5×`）；② `EqSlot-WF` 在 Xeon 单核耗时 `2.43 ms`（高于预估 `2.0 ms`）。所有 GATES §4 核心标准（vs Published `Lin'26` `140.0×`、vs `SS_MMCF` 6/6 尺度 `2.32×–4.69×`、vs `KW_Batch` `S4..S6` `2.76×–6.48×`、以及 Exp 3 全部 6/6 定理与 MC 精度条款）均高余量达标。现完整原始数据送 Step 8 `gpt-6.2-sol` 跨家族终审裁决。

exec
/bin/zsh -lc "ls -a ..
ls -a ../.trellis
rg -n 'active|current|funnel|只读' ../STATE.md ../.trellis/workflow.md FUNNEL.md
ls r22/reviews
rg -n 'Lin26|Lin.26|2604.07150' r22/reviews -g '*.md'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas
 succeeded in 0ms:
.
..
.agents
.aris
.claude
.codex
.devin
.gitattributes
.gitignore
.mission
.obsidian
.trellis
.vscode
AFDM_UWA_acoustic.m
AGENTS.md
DERIVATION_PACKAGE.md
FROZEN_DEPENDENCIES.md
Final Report Template-and-requirements
README.md
STATE-history.md
STATE.md
_archive
_claim_audit_bundle_20260726
_claim_audit_bundle_v2
afdm_sp_joint_unrolled
ana-html
experiments
figures
frozen-i1-smoke-fixture-v1.json
fyp_new_short
ideas
issues
learning
legacy_for_ablation
matlab
oracle_io
paper
paper-tmlcn
paper_figure_code
requirements.txt
research-assets
results
review-stage
run_frozen_i1_smoke.py
standalone
tcom_plan
tests
tools
.
..
.gitignore
.runtime
.template-hashes.json
.version
agents
config.yaml
research-project-scaffold.json
research-project.json
scripts
spec
tasks
workflow.md
workspace
FUNNEL.md:1:# Idea funnel：AFDM-channel-estimation（v3，Eric 2026-11-30 批准）
FUNNEL.md:3:协议见 `~/projects/personal-ai-workflow/skills/idea-funnel/SKILL.md`；门槛只在 [GATES.md](GATES.md)。另有看板 [BOARD.md](BOARD.md)、问题题单 [PROBLEMS.md](PROBLEMS.md)、教训 [LESSONS.md](LESSONS.md)。11-30 之前的全文在 [archive/FUNNEL-v2-20261130.md](archive/FUNNEL-v2-20261130.md)，只读；下文每节标注出自旧文的哪一节。
FUNNEL.md:20:- 出题前必读：`~/projects/personal-ai-workflow/skills/idea-funnel/METHODS.md`、[ABSTRACTION.md](ABSTRACTION.md)、[AFDM_LANDSCAPE.md](AFDM_LANDSCAPE.md)、STATE.md 的"待办与开放线索"、[否定台账](../.trellis/tasks/09-22-tf-production-gap-audit/research/discovery_negative_results_ledger.md)、research-assets/index.md。已在做或 Eric 已定的事不重提（以 STATE 为准）。
FUNNEL.md:47:- 标题 ≤26 个汉字，`funnel.py` 会检查。
FUNNEL.md:50:- runner、工作树、模型分工和本轮任务都写在当轮提示 `prompts/round-<n>.md` 里；当轮提示不得重写门槛。开轮从 main 同步规则文件、`cards/` 和当轮提示，不单取 BOARD.md（它由 cards 生成），再在本分支跑 `funnel.py board`。
FUNNEL.md:51:- 远程运行遵守项目 CLAUDE.md：在 deinlab 的 `/data/guoyikun/tmp/funnel_<runner>_r<n>/` 下，用 `g_funnel_*` 命名 tmux，跑 GPU 前先看 `nvidia-smi`，整机留约 16 核。本机只做 ≤30 秒的估算。草稿在杀与留之间、本机精度分不清时，可在 deinlab 跑一次 ≤10 核分钟的探针（不需卡片和快检，记在 runs 里）；它只决定建不建卡，不作通过的证据。
FUNNEL.md:53:- 镜像 `Ericjiang2/afdm-sp`：每轮开始前由 Claude 运行 `sync.sh`；云端只写 `funnel/*` 分支上的 `ideas/`。
FUNNEL.md:57:- 文献检索：`python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/search_papers.py --query "<关键词>" --start-year 2022 --end-year 2026 --max-papers 10 --sources open_alex crossref`；要查预印本时加 `arxiv`。
FUNNEL.md:58:- 全文提取：`CLAUDE_PROJECT_DIR="$HOME/.cache/idea-funnel/pdf_cache" bash ~/.codex/skills/scoop-check/scripts/fetch_paper.sh "<PDF_URL>" "<slug>"`（缓存目录，不入库）。
FUNNEL.md:59:- 构造类对手：`~/.local/share/uv/tools/openevolve/bin/python ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/evolve_cli.py <initial.py> <eval.py> -i 10 -o ~/.cache/idea-funnel/evolve_<slug> --backend agy|codex|claude`。
../STATE.md:11:> 2026-11-18 之前的完整记录逐字保存在 [STATE-history.md](STATE-history.md)（只读）。
../STATE.md:33:- 11-21 低导频"尾巴"只读检验（冻结）：ρ < .25 不是崩塌，是误帧率曲线尾巴变长（中位帧仍在变好）；ρ = .10–.20 的尾巴键，第 0 轮给真时延后 97% 以上解对。尾巴由信道还是由噪声决定未分开（所有键共用同一份噪声）（[读数](experiments/tail_check_20261121/READOUT.md)）。
../STATE.md:123:- Claim-audit history：[[_archive/claim_audits_20260726_20260727/README|2026-07-26—27 审计时间线与原件]]；Legacy 历史（只读）：`_archive/legacy_records_20260726/`。
../.trellis/workflow.md:47:python3 ./.trellis/scripts/task.py start <name>          # set active task (session-scoped when available)
../.trellis/workflow.md:48:python3 ./.trellis/scripts/task.py current --source      # show active task and source
../.trellis/workflow.md:49:python3 ./.trellis/scripts/task.py finish                # clear active task (triggers after_finish hooks)
../.trellis/workflow.md:76:**Current-task mechanism**: `task.py create` creates the task directory and (when session identity is available) auto-sets the per-session active-task pointer so the planning breadcrumb fires immediately. `task.py start` writes the same pointer (idempotent if already set) and flips `task.json.status` from `planning` to `in_progress`. State is stored under `.trellis/.runtime/sessions/`. If no context key is available from hook input, `TRELLIS_CONTEXT_ID`, or a platform-native session environment variable, there is no active task and `task.py start` fails with a session identity hint. `task.py finish` deletes the current session file (status unchanged). `task.py archive <task>` writes `status=completed`, moves the directory to `archive/`, and deletes any runtime session files that still point at the archived task.
../.trellis/workflow.md:83:- `index.md` — personal index (total sessions, last active).
../.trellis/workflow.md:110:  degrades to a generic "Refer to workflow.md for current step." line —
../.trellis/workflow.md:121:    [workflow-state:no_task]      → no active task; before Phase 1
../.trellis/workflow.md:128:    [workflow-state:completed]    → currently DEAD: cmd_archive flips
../.trellis/workflow.md:175:<!-- Per-turn breadcrumb: shown when there is no active task (before Phase 1) -->
../.trellis/workflow.md:178:No active task. First classify the current turn by work type and task weight.
../.trellis/workflow.md:225:Sub-agent dispatch protocol applies to all platforms and all sub-agents, including class-2 Codex/Gemini/Qoder/Copilot/ZCode/Reasonix/Trae and `trellis-research`: every dispatch prompt starts with `Active task: <task path from task.py current>` before role-specific instructions.
../.trellis/workflow.md:231:Dispatch prompt starts with `Active task: <task path from task.py current>`. Read context: jsonl entries -> `prd.md` -> `design.md if present` -> `implement.md if present`.
../.trellis/workflow.md:255:     the same call that moves the task dir to archive/, so the active-task
../.trellis/workflow.md:275:When a user request matches one of these intents inside an active task, route first, then load the detailed phase step if needed.
../.trellis/workflow.md:330:Skip when `python3 ./.trellis/scripts/task.py current --source` already points to a task.
../.trellis/workflow.md:334:Load the `trellis-brainstorm` skill and explore requirements interactively with the user per the skill's guidance.
../.trellis/workflow.md:370:Do the research in the main session directly and write findings into `{TASK_DIR}/research/`. (For `codex-inline` this avoids the `fork_turns="none"` isolation that prevents `trellis-research` sub-agents from resolving the active task path.)
../.trellis/workflow.md:500:- Resolves the active task with `task.py current --source`, then reads `prd.md`, `design.md` if present, and `implement.md` if present
../.trellis/workflow.md:651:- Trellis is the sole project-local task lifecycle authority. Global helpers may select a planning method or execution backend, but must not duplicate task weight, phase, active-task, or archive state.
../.trellis/workflow.md:653:- Native / Architect / Council are planning methods inside the current Trellis task, not parallel lifecycles.
../.trellis/workflow.md:671:- No active task must triage first and ask for task-creation consent before creating a Trellis task.
../.trellis/workflow.md:679:| No active task (before Phase 1) | `[workflow-state:no_task]` (after the Phase Index ASCII art) |
../.trellis/workflow.md:684:| After Phase 3.5 (archived) | `[workflow-state:completed]` (after Phase 3 summary; **currently DEAD**) |
../.trellis/workflow.md:719:Supported events: `after_create / after_start / after_finish / after_archive`. Note that `after_finish` ≠ a status change (it only clears the active-task pointer); use `after_archive` for "task is done" notifications.
sol_prel2_audit_g02.md
sol_step6_batch1.md
sol_step8_g02.md
r22/reviews/sol_step6_batch1.md:3:Tang 的求解器确实受稠密计算拖累，但第一张卡的跨域迭代可以由标准变量分裂直接换基得到。Lin 的求解器也有明确瓶颈，而第二张卡从逐接收模态求逆推进到共享一次分解，至少缩小了值得检验的计算问题。两张卡的提速都缺少公平对照，但第二张卡还可能留下一个会改变发射设计的结果，即有限帧长下应如何分配探测功率。 [Tang et al., §IV–V](https://arxiv.org/html/2508.12215#S4) · [Lin et al., §V–VI](https://arxiv.org/html/2604.07150v2#S5)
r22/reviews/sol_step6_batch1.md:23:**去壳查新。** 接收协方差等对角时，时隙噪声是 \(D(X)\otimes I\)。在每次求值时用 \(D(X)^{-1/2}\) 白化，待求逆矩阵就成了 \(I+G(X)\otimes R\)，其中 \(G(X)\) 是白化后的时隙格拉姆矩阵，\(R\) 是接收协方差。这正是 Stegle 等已经对角化的矩阵形式。压到发射维度后，令 \(B_r=(I+\lambda_r S)^{-1}\)，其中 \(\lambda_r\) 是接收特征值，\(S\) 是白化后的发射格拉姆矩阵。直接对逆矩阵求导会得到 \(-\lambda_r B_r(dS)B_r\)。在 \(S\) 的特征基中逐元素累加，就得到卡里的 Loewner 差商，重根也无需作除法。这里的精确性针对 Lin 的线性化目标。点目标的低秩求逆和半光滑牛顿投影也有成熟先例。 [Stegle et al., Eq. (5)](https://proceedings.neurips.cc/paper_files/paper/2011/file/a732804c8566fc8f498947ea59a841f8-Paper.pdf#page=3) · [Lin et al., Remark 5](https://arxiv.org/html/2604.07150v2#S3.SS2) · [Cominetti et al., 2014](https://www.ime.unicamp.br/~pjssilva/pdfs/papers/cqk.pdf)
r22/reviews/sol_step6_batch1.md:25:**最强漏测基线。** 保留 **Lin 的 ADMM-MMCF 更新，给它同一次共享谱分解**。原式的二次代理项可化成低秩项加对角项，两项分别复用 \(\lambda_r^3\) 和 \(\lambda_r^2\) 加权的同一组谱因子。一个等对角的复矩阵小例中，我核对了目标值、方向导数和代理二次项，相对误差分别为 \(8.3\times10^{-16}\)、\(2.6\times10^{-15}\) 和 \(1.6\times10^{-15}\)。因此逐模态批处理求逆仍是偏弱的对手。卡里的 5.419 秒也应标成自行复现的计时，Lin 原文表 I 的对应读数是 56.64 秒。 [Lin et al., Table I 与 Appendix C](https://arxiv.org/html/2604.07150v2#A3)
r22/reviews/sol_step6_batch1.md:27:**期刊与重要性。** TSP 有条件成立。Lin 的大矩阵开销有公开证据，但标准白化已能消掉主瓶颈。全文的分量取决于有限帧设计结论能否改变功率分配，并在真实 1-bit 观测下保留收益。与 100 步优化相差不到 0.059 dB，无法判定等时隙方案的全局最优性。 [Lin et al., Fig. 6](https://arxiv.org/html/2604.07150v2#S6.SS2)
r22/reviews/sol_step6_batch1.md:32:2. **冻住精度标准。** 同时报可行率、归一化克拉美–罗下界、真实符号错误率和真实 1-bit 样本上的估计均方误差。让原版与新法使用同一个完整反正弦协方差估计器，重点测高信噪比、强相关及目标符号错误率 \(10^{-3}\)。 [Lin et al., §III-C](https://arxiv.org/html/2604.07150v2#S3.SS3)
r22/reviews/sol_prel2_audit_g02.md:3:- **公开基线复现有偏差。** 所有求解器增大 `rho` 后，都应按实际比例将更新后的 `Lam` 乘以 `rho_old/rho_new`。`Pub_Lin26_MMCF` 还用了联合投影初始化、更紧的外层星座点噪声裕量，以及与论文不同的惩罚日程。应区分论文复现和统一协议对照。论文的 52.67 秒对应点目标算法，不能用来判定扩展目标的最快公开基线。 [Lin et al.，式 (7)–(8)、Remark 7、Table I](https://arxiv.org/html/2604.07150v2)
r22/reviews/sol_prel2_audit_g02.md:6:- **`main()` 会漏判冻结门槛。** Clause 1 只记录 S4–S6 的 S-tier 结果，未纳入裁决。Clause 2 漏查 `rho_t=0`、`<2 ms` 和蒙特卡洛误差验证。Exp 2 也应核对网格配置：S2 同时把接收端相关系数改为 `0.85`，而按论文的 `P/噪声方差` 定义，S3–S6 实际高于标称 30 dB。运行前明确采用哪个信噪比口径。 [Lin et al.，§VI](https://arxiv.org/html/2604.07150v2#S6)
r22/reviews/sol_step8_g02.md:27:- c1_e1_ok = true (DS vs Published Lin'26: 140.04x [121.32, 165.30] warm, 138.89x cold; Lin'26 Remark 7 schedule blocks 0..4: 149.6x).
r22/reviews/sol_step8_g02.md:28:- Exp 2 vs SS_Lin26_MMCF_MatFree: ss_A_ok = true on 6/6 scales (S1..S6: 2.32x, 4.33x, 2.85x, 3.56x, 3.88x, 4.69x).
r22/reviews/sol_step8_g02.md:693:    17	在 1-bit ADC MIMO-ISAC 的 Bussgang 克拉美–罗下界（CRB）联合通信 SEP 波形优化（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2, Apr 2026`）中，信号依赖的 1-bit 量化噪声项 $(\frac{\pi}{2}-1)\operatorname{diag}(\tilde{\mathbf{X}}\mathbf{C}_{aa}\tilde{\mathbf{X}}^H)$ 将全部 $N_r$ 根接收天线与 $L$ 个时隙耦合进 $(N_r L)\times(N_r L)$ 矩阵求逆，令原文 `ADMM-MMCF`（扩展目标 ET）与 `ADMM-MMPGD`（点目标 PT）每内步复杂度高达 $O((N_r L)^3 + N_r^3 N_t L^2)$ 而被困在 $L=20$ 短帧；如何在**零近似误差**（相对原 CRB 与梯度误差 `< 1e-14`）且等精度（`±0.01 dB`）下，将 ET 每次求值与解析梯度压至 $O(N_t^2 L + N_t^3 + N_r N_t^2)$、将 PT 压至 $O(N_t L)$，并在单线程下相对已发表原文提速 `>500×`、相对最强未发表向量化 Kronecker-Woodbury 钢人亦提速 `2.6×–10.4×`？
r22/reviews/sol_step8_g02.md:701:    25	- **锚点 D（近期 2026 顶组论文精确算力瓶颈）**：`Q. Lin, H. Shen, W. Xu (IEEE Fellow), and C. Zhao, "CRB-Based Waveform Optimization for MIMO ISAC Systems With One-Bit ADCs," arXiv:2604.07150v2, Apr. 2026`，Sec. III–V 式 (18)–(23)、(47)–(56)、Appendix B–C 及 Fig. 3–7（明确报告 PT `ADMM-MMPGD` 为 $O(I_o I_i (N_r L)^3)$，ET `ADMM-MMCF` 为 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，全篇仿真受限于 $N_t=N_r=16, L=20$）。
r22/reviews/sol_step8_g02.md:702:    26	- **红线 1 原图正常点复现核验**：L1 探针（`ideas/r22/probes/g02_1bit_isac_ds_loewner_probe.py` 及核验脚本）完整复现 `Lin'26`：(a) **Fig. 4b & Fig. 7b**（$N_t=N_r=16, K=4, L=20$, 16-QAM $\varepsilon=10^{-2}$, $\mathrm{SNR}=30\text{ dB}$）：可行收敛 `res=9.6e-6`, `viol=4.8e-4`, 归一化 1-bit ET CRB = **`-5.761 dB`**（与原文 Fig. 4b/7b 吻合）；(b) **Fig. 6**（纯感知 ET, $\mathrm{SNR}=0..40\text{ dB}$）：`-0.919 / -2.725 / -4.929 / -5.885 / -6.095 dB`，复现高 SNR 量化饱和平台，且由双谱定理导出的闭式等时隙注水（`0.58 ms`）与 100 步无约束优化仅差 `0.00017–0.059 dB`；(c) 相对原文稠密 $(N_r L)\times(N_r L)$ 公式的机器精度误差：ET CRB `2.62e-15`、梯度 `3.1e-15`（中心差分 `5.94e-9`）、PT CRB `1.86e-16`。
r22/reviews/sol_step8_g02.md:705:    29	1. 谁真卡住了（点名现在的做法或论文）：`Lin, Shen, Wei Xu & Zhao (arXiv:2604.07150v2, 2026)` 首次给出 1-bit ADC MIMO-ISAC 的 Bussgang 扩展目标与点目标 CRB 波形优化算法 `ADMM-MMCF` / `ADMM-MMPGD`，但每内步需稠密求逆 $(N_r L)\times(N_r L)$ 矩阵并构造 $O(N_r^3 N_t L^2)$ MM 代理矩阵，在 $16\times 16, L=20$ 单帧就要 `5.42 s`，到 $32\times 64, L=64$ 更是需要数十分钟，彻底封死多载波（OFDM/AFDM）长帧与大规模阵列部署；即便是未发表的强钢人——先做接收特征分解+Woodbury 并在 C/LAPACK 里批处理求解 $N_r$ 个 $N_t\times N_t$ 方程（`KW-Batched-ADMM-BB`）——复杂度仍含 $O(N_r N_t^3)$ 因子，在大规模接收阵列下迅速拖慢。
r22/reviews/sol_step8_g02.md:706:    30	2. 解决了会改变什么设计决定；换成最朴素但不犯傻的做法，损失多大：让 1-bit ADC MIMO-ISAC 的精确 CRB 波形优化从 $L=20$ 单载波离线仿真突破到 $N_t=32, N_r=64, L=64..128$ 的 **`10–35 ms`** 在线实用级，直接解锁多载波 OFDM/AFDM 长帧 1-bit ISAC；同时给出纯感知 1-bit ET CRB 的亚毫秒闭式注水全局解，解析揭示 `Lin'26` Fig. 6 随机共振饱和机理。换成最朴素的无穷精度 CRB 波形（`Lin'26` Baseline I/II），高 SNR 下随机共振退化严重；换成发表版 `Lin'26 ADMM-MMCF` 在基线 $16\times 16, L=20$ 慢 **`528×`**（`5419 ms vs 10.26 ms`）；即使换成最强未发表向量化 LAPACK 批处理钢人 `KW-Batched-ADMM-BB`（并白送我们的 $O(KL)$ 精确半光滑牛顿 SEP 投影），在 `16×16 L=20`、`16×32 L=32`、`16×64 L=64`、`32×64 L=64`、`32×64 L=128` 仍分别慢 **`2.64× / 3.80× / 5.53× / 10.38× / 8.40×`**（同 `nCRB` 精确到 15 位有效数字）。
r22/reviews/sol_step8_g02.md:710:    34	1. `Q. Lin, H. Shen, W. Xu, C. Zhao (arXiv:2604.07150v2, Apr. 2026)`（已读全文）：提出 1-bit ADC MIMO-ISAC 的 Bussgang PT/ET CRB 及 `ADMM-MMPGD` / `ADMM-MMCF`，未发现双谱对易与 Loewner 约简，复杂度分别为 $O(I_o I_i (N_r L)^3)$ 与 $O(I_o I_i ((N_r L)^3 + N_r^3 N_t L^2))$，且 `(u,d)` 更新采用 $O(KL\log L)$ 断点排序。
r22/reviews/sol_step8_g02.md:725:    49	    - `(16×16, K=4, L=20)`：`DS-Loewner-ADMM-BB` **`10.26 ms`** vs 向量化 `KW-Batched-ADMM-BB` **`27.15 ms`**（**`2.64×`**）vs 发表版 `Lin'26 ADMM-MMCF` **`5419 ms`**（**`528×`**）；`nCRB = -5.761 dB`
r22/reviews/sol_step8_g02.md:731:    55	  - **纯感知 ET 闭式等时隙注水（`Lin'26` Fig. 6）**：`0.58 ms` 追平 100 步无约束优化至 `0.00017–0.059 dB`（`SNR=0..40 dB`）。
r22/reviews/sol_step8_g02.md:732:    56	- **最便宜致命检验（L2）**：在 `deinlab` 固定单线程 CPU 上，对 ET（`(16×16 L=20)` 到 `(32×64 L=128)`，含 `SEP ∈ {1e-2, 1e-3}` 与多载波 AFDM/OFDM 帧长扩展）和 PT 分别跑拉丁方配对计时 + FLOPs/MACs + 真实 1-bit 量化 BLMMSE/MLE 均方误差与 16-QAM 实测 SER 闭环核验，确认在同 CRB & 同实测 SER（`±0.05 dB` 内）下相对最强发表法 `Lin'26` 及最强未发表向量化钢人 `KW-Batched-ADMM-BB` 全面过 A 档（中大阵列过 S 档）。
r22/reviews/sol_step8_g02.md:733:    57	- **适用边界与已知代价**：精确双谱对易依赖**接收阵列信道空间平稳性**（$\operatorname{diag}(\mathbf{\Phi}_R)=\sigma_R^2\mathbf{I}_{N_r}$，即标准校准 ULA/UPA/指数/Toeplitz 相关模型，与 `Lin'26` 全文及主流 MIMO 雷达模型 100% 一致）；若接收阵存在显著非均匀逐天线增益或未校准互耦导致 $\operatorname{diag}(\mathbf{\Phi}_R)$ 非标量倍单位阵，则精确对易失效（须退回稠密或预条件迭代）。此外，本约简针对 `Lin'26` 的 $\arcsin(x)\approx x$ Bussgang CRB（而非精确非线性 $\arcsin$ 矩阵求逆，后者为未来开放延伸）。
r22/reviews/sol_step8_g02.md:736:    60	- 2026-12-05 L1 深想：`[传统-ISAC] 账本：传统算力`。方法：锚定论文（`Lin, Shen, Wei Xu & Zhao, arXiv:2604.07150v2`）+ G12 谱对易与 Daleckii–Krein Loewner 算子微积分。完成 Fig. 4b/6/7b 复现、`1e-15` 机器精度验证及向量化 LAPACK 批处理钢人 `KW-Batched` 端到端单核对决，与 `I-20261204-g01` 合批送第 5/6 步跨家族初筛。
r22/reviews/sol_step8_g02.md:737:    61	- 2026-12-05 L1 第 5+6 步跨家族初筛（`gpt-6.2-sol`，原文 [`r22/reviews/sol_step6_batch1.md`](../r22/reviews/sol_step6_batch1.md)）→ **有条件放行进 L2（`(1b) Advance to L2 ONLY IF`）**：独立复核双谱恒等式与梯度误差（`8.3e-16` / `2.6e-15`），要求补齐两项核心条件：(1) 加入**共享谱版 Lin'26 ADMM-MMCF**（`J3 + α·diag(J2)`，并做无矩阵幂迭代消除 $O(L^3)$）；(2) 在非各向同性发射相关与有限帧长下检验等时隙注水 vs 不等时隙解并在**真实完整反正弦 1-bit 估计器**下验证会改变发射功率分配的设计结论。两项补检均已本地秒级探针通过，并通过 `gpt-6.2-sol` L2 前静态代码审计（[`r22/reviews/sol_prel2_audit_g02.md`](../r22/reviews/sol_prel2_audit_g02.md)，7 项 `FIX_FIRST` 全部修复并冻结 [`PREDICTIONS_I-20261205-g01.md`](../r22/PREDICTIONS_I-20261205-g01.md)）。
r22/reviews/sol_step8_g02.md:740:    64	  - **Exp 1（`16×16, K=4, L=20, n=20`，含 `M_mc=500` 真实 `sign()` 与 `1000`-trial 16-QAM SER）**：`DS` **`31.63 ms`** vs `Pub_Lin26` **`4429.70 ms`**（配对加速 **`140.04× [121.32, 165.30]`**，冷启动 **`138.89× [120.42, 163.74]`**，MAC 降 `3,679×`），`nCRB = -5.882 vs -5.878 dB`，`arcMSE = -5.786 vs -5.783 dB`，`MC sign() MSE = -5.779 vs -5.776 dB`，`SER = 0.00827 vs 0.00814`，`feas = 1.00`；`Lin'26` Remark 7 原文参数表（`blocks 0..4`）下 `DS` `47.61 ms` vs `Pub_Lin26` `7124.07 ms`（**`149.6×`**，全可行且 `nCRB` 略优）。
r22/reviews/sol_step8_g02.md:742:    66	    - 相对最强消融钢人 `SS_Lin26_MMCF_MatFree`（含严格可证 Weyl 上界）：**全部 6/6 尺度过 GATES §4 A 档**（热启动/冷启动几乎一致）：`S1` **`2.32× [2.13, 2.56]`**、`S2` **`4.33× [3.83, 4.94]`**、`S3` **`2.85× [2.62, 3.14]`**、`S4` **`3.56× [3.22, 4.00]`**、`S5` **`3.88× [3.60, 4.17]`**、`S6` **`4.69× [4.34, 5.05]`**（MAC 压降 `4.47×–5.51×`）。
r22/reviews/sol_step8_g02.md:746:    70	  - **预注册子条款透明披露（不事后改阈值）**：脚本自动 `formal_verdicts` 报 `PASS_PRIMARY = false` 仅因两项按 Mac ARM64 估算的辅助子门槛在 Xeon 单核上未达：① `S1..S3`（小阵列 `N_r=16..32` 受共享 `exact_ud_vec` ~15 ms 底噪支配）对未发表 `KW_Batch` 为 `1.32×/1.38×/1.78×`（低于预估 `1.8×/2.5×`）；② `EqSlot-WF` 在 Xeon 单核耗时 `2.43 ms`（高于预估 `2.0 ms`）。所有 GATES §4 核心标准（vs Published `Lin'26` `140.0×`、vs `SS_MMCF` 6/6 尺度 `2.32×–4.69×`、vs `KW_Batch` `S4..S6` `2.76×–6.48×`、以及 Exp 3 全部 6/6 定理与 MC 精度条款）均高余量达标。现完整原始数据送 Step 8 `gpt-6.2-sol` 跨家族终审裁决。
r22/reviews/sol_step8_g02.md:751:     5	- **Anchor Paper**: Q. Lin, H. Shen, W. Xu (Fellow), and C. Zhao, *"CRB-Based Waveform Optimization for MIMO ISAC Systems With 1-bit ADCs,"* `IEEE Internet of Things Journal`, 2026 (`doi:10.1109/jiot.2026.3734075`, `arXiv:2604.07150v2`). Published Table I MATLAB CPU times on i7-10700: ET `ADMM-MMCF` = `56.64 s` (`16×16, L=20`); PT `ADMM-MMPGD` = `52.67 s` (`16×16, L=20`, separate target model).
r22/reviews/sol_step8_g02.md:764:    18	  - Per-slot power is fixed at $P_{\text{slot}} = 1/20 = 0.05$, so total frame power is $P = L \cdot P_{\text{slot}} = L/20$ ($P=1.0$ at `L=20`, matching `Lin'26`).
r22/reviews/sol_step8_g02.md:765:    19	  - Noise variances $\sigma_v^2 = \sigma_w^2 = 10^{-\text{SNR}_{\text{ref}}/10}$ with $\text{SNR}_{\text{ref}} = 30\text{ dB}$ ($\sigma_v^2 = \sigma_w^2 = 10^{-3}$), giving constant per-slot SNR $P_{\text{slot}}/\sigma_v^2 = 50$ (`17.0 dB/slot`, equivalent to `Lin'26`'s total SNR $P/\sigma_v^2 = 30\text{ dB}$ at `L=20` and scaling cleanly with frame length $L$ without starving longer frames).
r22/reviews/sol_step8_g02.md:766:    20	- **Exact 16-QAM SEP Bounds (`Lin'26` eqs. 7–8)**:
r22/reviews/sol_step8_g02.md:775:    29	All 4 solvers share: identical initialization (`X0`, `Lam=0`, `U0` via `d=gam*1` matching `Lin'26` §VI-C!), identical penalty schedule (`rho0=1.0, c_rho=1.25, rho_max=100.0`) with **exact scaled-dual rescaling** `Lam *= (rho_old / rho_new)` whenever `rho` updates, identical observable stopping (`res_sq <= 1e-4 * P` AND `sep_viol <= 4e-3` after outer iter ≥ 5, `max_outer=60`, inner relative step `||Xn - X||_F / ||X||_F < 1e-4`), identical `exact_ud_vec` with deterministic left-endpoint tie-breaking (verified bit-equivalent `<1e-11` against `Lin'26` Appendix B breakpoint scan!), symmetric pre-loop warmup, single-thread CPU pinning (`OMP/OPENBLAS/MKL/NUMEXPR = 1`, asserted at runtime), cyclic Latin-square execution order per frame, and BOTH cold-start (including offline `t_pre_ms`) and warm-start timings reported.
r22/reviews/sol_step8_g02.md:777:    31	1. **`Pub_Lin26_MMCF`** (Published `Lin'26` exact dense reproduction, Exp 1; plus secondary paper-schedule check with `Lin'26` Remark 7 `rho=(1, 1.1, 10)` on first 5 blocks): Dense $(N_r L)\times(N_r L)$ Cholesky inversion + exact $\lambda_{\max}(\bar{\mathbf{M}}_t)$ (`eq. 56`), `max_inner=15`.
r22/reviews/sol_step8_g02.md:779:    33	3. **`SS_Lin26_MMCF_MatFree`** (Strongest Ablation Steelman S2 requested by `gpt-6.2-sol` — provable valid MM upper bound!): Exact `Lin'26` `ADMM-MMCF` with shared-spectral `(K2, K3)` and **provable valid** $O(N_t^3 + N_t^2 L)$ upper bound $\lambda_{\max}(\mathbf{J}) \le \lambda_{\max}(\mathbf{M}_{nt}^{1/2} \mathbf{G}^H \mathbf{G} \mathbf{M}_{nt}^{1/2}) + \max_\ell d_{j,\ell}$ (zero $L\times L$ matrix, zero stochastic power-iter failure risk, guaranteed valid MM descent at every step!), `max_inner=15`.
r22/reviews/sol_step8_g02.md:785:    39	- **Exp 1 (`16×16, K=4, L=20`, `SEP=1e-2`, `rho_t=rho_r=0.5`, 20 blocks)**: All 4 solvers + `M_mc=500` `sign()` BLMMSE MSE + `1000`-trial 16-QAM SER. Also logs secondary check of `Pub_Lin26_MMCF` under `Lin'26` Remark 7 `(rho=1, c_rho=1.1, rho_max=10)` on blocks `0..4`.
r22/reviews/sol_step8_g02.md:795:    49	  - Complete 4-way comparison on EVERY grid cell: `EqSlot-WF` (min-coherence unit-modulus DFT subset, reporting online WF time `< 2 ms` and offline subset selection time separately), `TD-ES` (unequal-slot eigenmode separation), `LinOpt` (mean over 20 random inits `seeds 4000..4019`), and `QU-InfRes` (infinite-resolution quantization-unaware WF, `Lin'26` Baseline II).
r22/reviews/sol_step8_g02.md:806:    60	  1. **Exp 1 vs Published `Lin'26`**: `nCRB_DS <= nCRB_Pub + 0.2 dB`, `arcMSE_DS <= arcMSE_Pub + 0.2 dB`, `SER_DS <= 1.5e-2`, `feas_DS >= 0.95`, and paired speedup `DS vs Pub_Lin26` point ≥ `100.0×` (95% CI lo ≥ `80.0×`) — clearing `GATES.md` §4 S-tier (`≥ 5.0× / 4.0×`) by >20×.
r22/reviews/sol_step8_g02.md:807:    61	  2. **Exp 2 vs Unpublished Strongest Ablation (`SS_Lin26_MMCF_MatFree`)**: Across **all 6 scales `S1..S6`**, `nCRB_DS <= nCRB_SS + 0.2 dB`, `feas_DS >= 0.95`, and paired speedup point ≥ `2.0×` (95% CI lo ≥ `1.5×`).
r22/reviews/sol_step8_g02.md:1068:     4	[1/4] Exp 1: Published Lin'26 Exact Reproduction & Attribution (16x16, K=4, L=20, n=20)...
r22/reviews/sol_step8_g02.md:1073:     9	  Exp1 Speedups: {"DS_vs_Pub_Lin26": {"point": 140.03557553436065, "ci_lo": 121.31524420715964, "ci_hi": 165.30021951337375, "gmean": 147.93461122345076, "base_mean_ms": 4429.697181936353, "prop_mean_ms": 31.632655952125788}, "DS_vs_Pub_Lin26_cold": {"point": 138.89192440957996, "ci_lo": 120.41727325662757, "ci_hi": 163.7433759069215, "gmean": 146.55529170144717, "base_mean_ms": 4429.697181936353, "prop_mean_ms": 31.893122661858797}, "DS_vs_KW_Batch": {"point": 1.2824789414452407, "ci_lo": 1.2231043513670254, "ci_hi": 1.3468222928535631, "gmean": 1.3087340883296006, "base_mean_ms": 40.56821512058377, "prop_mean_ms": 31.632655952125788}, "DS_vs_SS_MMCF": {"point": 2.440816764089952, "ci_lo": 2.2187418928541764, "ci_hi": 2.714504112440843, "gmean": 2.5621835173400234, "base_mean_ms": 77.20951694063842, "prop_mean_ms": 31.632655952125788}}

web search: 
web search: one bit ADC MIMO ISAC CRB waveform optimization Lin Shen Xu Zhao 2604.07150 Bussgang fastest algorithms one-bit waveform equal slot exact arcsine
hook: PreToolUse
hook: PreToolUse
web search: 
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '269,539p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '540,845p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
   269	def exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam):
   270	    """Exact Lin'26 Appendix B (u, d) projection in O(K L) via safeguarded semismooth Newton.
   271	    Deterministically returns the LEFTMOST minimizer d >= gam in any flat zero-gradient interval,
   272	    matching exact_ud_breakpoint_ref identically."""
   273	    K = H.shape[0]
   274	    chi_c = H @ X + Lam
   275	    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
   276	    fin_a = np.isfinite(a_t)
   277	    fin_b = np.isfinite(b_t)
   278	
   279	    def derivs(dv):
   280	        ub = (s_t + 1.0) * dv[:, None] - a_t
   281	        lb = (s_t - 1.0) * dv[:, None] + b_t
   282	        au = fin_a & (chi > ub)
   283	        al = fin_b & (chi < lb)
   284	        cu = np.where(au, s_t + 1.0, 0.0)
   285	        ru = np.where(au, ub - chi, 0.0)
   286	        cl = np.where(al, s_t - 1.0, 0.0)
   287	        rl = np.where(al, lb - chi, 0.0)
   288	        g1 = np.sum(cu * ru + cl * rl, axis=1)
   289	        g2 = np.sum(cu ** 2 + cl ** 2, axis=1)
   290	        p_val = np.sum(ru ** 2 + rl ** 2, axis=1)
   291	        return g1, g2, p_val
   292	
   293	    d = np.full(2 * K, gam, dtype=np.float64)
   294	    g1_0, _, _ = derivs(d)
   295	    lo = np.full(2 * K, gam, dtype=np.float64)
   296	    hi = np.full(2 * K, gam, dtype=np.float64)
   297	    # Only move right of gam when right-derivative at gam is strictly negative
   298	    need = g1_0 < -1e-14
   299	    if np.any(need):
   300	        hi[need] = gam + max(gam, 1.0)
   301	        for _ in range(30):
   302	            g1_h, _, _ = derivs(hi)
   303	            still = need & (g1_h < 0.0)
   304	            if not np.any(still):
   305	                break
   306	            lo[still] = hi[still]
   307	            hi[still] = gam + (hi[still] - gam) * 4.0
   308	        d[need] = 0.5 * (lo[need] + hi[need])
   309	        for _ in range(60):
   310	            g1, g2, _ = derivs(d)
   311	            go_right = g1 < 0.0
   312	            lo = np.where(need & go_right, d, lo)
   313	            hi = np.where(need & (~go_right), d, hi)
   314	            # Early stop at a unique root only when a 1e-13 left-probe confirms g1 < 0 strictly to the left
   315	            cand_root = need & (g2 > 1e-15) & (np.abs(g1) <= 1e-13 * (1.0 + g2 * d))
   316	            if np.any(cand_root):
   317	                d_left = np.maximum(lo, d - 1e-13 * (1.0 + d))
   318	                g1_l, _, _ = derivs(d_left)
   319	                certified_left = cand_root & (g1_l < 0.0)
   320	                lo = np.where(certified_left, d_left, lo)
   321	                hi = np.where(certified_left & (~go_right), d, hi)
   322	                hi = np.where(cand_root & (~certified_left), d_left, hi)
   323	            done = (hi - lo) <= 1e-13 * (1.0 + np.maximum(d, 0.0))
   324	            act = need & (~done)
   325	            if not np.any(act):
   326	                break
   327	            mid = 0.5 * (lo + hi)
   328	            dn = np.where(g2 > 1e-15, d - g1 / np.maximum(g2, 1e-15), mid)
   329	            # Keep Newton step inside (lo, hi) and away from stalling at an endpoint
   330	            use_n = (dn > lo + 1e-4 * (hi - lo)) & (dn < hi - 1e-4 * (hi - lo))
   331	            d = np.where(act, np.where(use_n, dn, mid), d)
   332	        d = np.where(need, hi, d)
   333	    u_real = np.clip(chi, (s_t - 1.0) * d[:, None] + b_t, (s_t + 1.0) * d[:, None] - a_t)
   334	    return u_real[:K] + 1j * u_real[K:], d
   335	
   336	
   337	def exact_ud_breakpoint_ref(H, X, Lam, s_t, a_t, b_t, gam):
   338	    """Reference Lin'26 Appendix B breakpoint scan with deterministic leftmost tie-breaking."""
   339	    K, L = H.shape[0], X.shape[1]
   340	    chi_c = H @ X + Lam
   341	    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
   342	    u_real = np.empty_like(chi)
   343	    d_opt = np.empty(2 * K)
   344	    for k in range(2 * K):
   345	        ck, sk, ak, bk = chi[k], s_t[k], a_t[k], b_t[k]
   346	        bps = [gam]
   347	        fin_a = np.isfinite(ak)
   348	        fin_b = np.isfinite(bk)
   349	        for l in np.where(fin_a)[0]:
   350	            if abs(sk[l] + 1.0) > 1e-12:
   351	                v = (ck[l] + ak[l]) / (sk[l] + 1.0)
   352	                if v > gam:
   353	                    bps.append(v)
   354	        for l in np.where(fin_b)[0]:
   355	            if abs(sk[l] - 1.0) > 1e-12:
   356	                v = (ck[l] - bk[l]) / (sk[l] - 1.0)
   357	                if v > gam:
   358	                    bps.append(v)
   359	        bps = np.unique(np.array(bps))
   360	        bps_ext = np.append(bps, np.inf)
   361	        best_p, best_d = np.inf, gam
   362	        for j in range(len(bps)):
   363	            lo, hi = bps_ext[j], bps_ext[j + 1]
   364	            dm = lo + 1.0 if np.isinf(hi) else 0.5 * (lo + hi)
   365	            au = fin_a & (ck > (sk + 1.0) * dm - ak)
   366	            al = fin_b & (ck < (sk - 1.0) * dm + bk)
   367	            cu, ru = sk[au] + 1.0, ck[au] + ak[au]
   368	            cl, rl = sk[al] - 1.0, ck[al] - bk[al]
   369	            dq = float(np.sum(cu ** 2) + np.sum(cl ** 2))
   370	            dc = lo if dq < 1e-15 else float(np.clip((np.sum(cu * ru) + np.sum(cl * rl)) / dq, lo, hi))
   371	            uc = np.clip(ck, (sk - 1.0) * dc + bk, (sk + 1.0) * dc - ak)
   372	            pv = float(np.sum((uc - ck) ** 2))
   373	            if pv < best_p - 1e-15:
   374	                best_p, best_d = pv, dc
   375	        d_opt[k] = best_d
   376	        u_real[k] = np.clip(ck, (sk - 1.0) * best_d + bk, (sk + 1.0) * best_d - ak)
   377	    return u_real[:K] + 1j * u_real[K:], d_opt
   378	
   379	
   380	def init_u_lin26(H, X0, s_t, a_t, b_t, gam):
   381	    """Exact Lin'26 §VI-C initialization: u0 computed via (46) with initial d = gam * 1_{2K}."""
   382	    K = H.shape[0]
   383	    chi_c = H @ X0
   384	    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])
   385	    d0 = np.full(2 * K, gam, dtype=np.float64)
   386	    u_real = np.clip(chi, (s_t - 1.0) * d0[:, None] + b_t, (s_t + 1.0) * d0[:, None] - a_t)
   387	    return u_real[:K] + 1j * u_real[K:], d0
   388	
   389	
   390	# =============================================================================
   391	# 4. End-to-End ADMM Solvers (Exact Dual Rescaling, Unified Stopping, Fair MACs)
   392	# =============================================================================
   393	
   394	def sep_violation(H, X, d_opt, s_t, a_t, b_t):
   395	    HX = H @ X
   396	    u = np.vstack([np.real(HX), np.imag(HX)])
   397	    return float(max(
   398	        np.max(np.maximum(0.0, u - ((s_t + 1.0) * d_opt[:, None] - a_t))),
   399	        np.max(np.maximum(0.0, ((s_t - 1.0) * d_opt[:, None] + b_t) - u)),
   400	    ))
   401	
   402	
   403	def macs_per_eval(algo, Nt, Nr, K, L):
   404	    if algo == "Pub_Lin26_MMCF":
   405	        return (1.0 / 3.0) * (Nr * L) ** 3 + 2.0 * (Nr * L) ** 2 * (Nr * Nt) + (Nr ** 2) * (L ** 2)
   406	    if algo == "KW_Batch_ADMM_BB":
   407	        # Single batched inv(A) (~Nt^3) + two batched matmuls (2*Nt^3) per r -> 3 * Nr * Nt^3, plus Z/S/grad (4 Nt^2 L)
   408	        return 4.0 * (Nt ** 2) * L + 3.0 * Nr * (Nt ** 3) + 2.0 * K * Nt * L
   409	    if algo == "SS_Lin26_MMCF_MatFree":
   410	        # Z/S/grad (4 Nt^2 L), K2+K3 (2 Nr Nt^2), 2 eighs + dual matmuls (~10 Nt^3) + G^H G (Nt^2 L)
   411	        return 5.0 * (Nt ** 2) * L + 10.0 * (Nt ** 3) + 2.0 * Nr * (Nt ** 2) + 2.0 * K * Nt * L
   412	    if algo == "DS_Loewner_ADMM_BB":
   413	        # Z/S/grad (4 Nt^2 L), 1 eigh + W/G_S (~16/3 Nt^3), K2 (Nr Nt^2)
   414	        return 4.0 * (Nt ** 2) * L + (16.0 / 3.0) * (Nt ** 3) + Nr * (Nt ** 2) + 2.0 * K * Nt * L
   415	    return 0.0
   416	
   417	
   418	def run_solver(algo, blk, pre, rho0=1.0, c_rho=1.25, rho_max=100.0, max_outer=60, tol_factor=1e-4):
   419	    H, s_t, a_t, b_t, gam, P, sv2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"], blk["P"], blk["sv2"]
   420	    Nt, Nr, K, L = blk["Nt"], blk["Nr"], blk["K"], blk["L"]
   421	    tol_res = tol_factor * P
   422	
   423	    t0 = time.perf_counter()
   424	    X = blk["X0"].copy()
   425	    Lam = np.zeros((K, L), dtype=np.complex128)
   426	    rho = rho0
   427	    U, d_opt = init_u_lin26(H, X, s_t, a_t, b_t, gam)
   428	    n_evals = 0
   429	    rsq = np.inf
   430	
   431	    if algo in ("DS_Loewner_ADMM_BB", "KW_Batch_ADMM_BB"):
   432	        oracle = crb_et_ds if algo == "DS_Loewner_ADMM_BB" else crb_et_kw_batched
   433	        st = 1e-2
   434	        for out in range(max_outer):
   435	            Rt = U - Lam
   436	            fc, gc = oracle(X, pre, sv2)
   437	            n_evals += 1
   438	            rm = H @ X - Rt
   439	            fcur = fc + rho * float(np.real(np.vdot(rm, rm)))
   440	            gcur = gc + rho * (H.conj().T @ rm)
   441	            if out == 0:
   442	                st = 0.05 / (np.linalg.norm(gcur) + 1e-8)
   443	            for _ in range(4):
   444	                accepted = False
   445	                for _ in range(8):
   446	                    Xn = X - st * gcur
   447	                    nrm = np.linalg.norm(Xn)
   448	                    if nrm > np.sqrt(P):
   449	                        Xn *= np.sqrt(P) / nrm
   450	                    fcn, gcn = oracle(Xn, pre, sv2)
   451	                    n_evals += 1
   452	                    rn = H @ Xn - Rt
   453	                    fn = fcn + rho * float(np.real(np.vdot(rn, rn)))
   454	                    dX = Xn - X
   455	                    if fn <= fcur + 1e-4 * 2.0 * float(np.real(np.vdot(gcur, dX))) + 1e-12:
   456	                        gn = gcn + rho * (H.conj().T @ rn)
   457	                        dg = gn - gcur
   458	                        dd = float(np.real(np.vdot(dX, dg)))
   459	                        if dd > 1e-14:
   460	                            st = float(np.clip(float(np.real(np.vdot(dX, dX))) / dd, 1e-6, 1e3))
   461	                        rel_step = float(np.linalg.norm(dX) / (np.linalg.norm(X) + 1e-12))
   462	                        X, fcur, gcur = Xn, fn, gn
   463	                        accepted = True
   464	                        if rel_step < 1e-4:
   465	                            accepted = False
   466	                        break
   467	                    st *= 0.4
   468	                if not accepted:
   469	                    break
   470	            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
   471	            rp = H @ X - U
   472	            Lam += rp
   473	            rsq = float(np.real(np.vdot(rp, rp)))
   474	            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
   475	                break
   476	            rho_new = min(rho * c_rho, rho_max)
   477	            if rho_new != rho:
   478	                Lam *= (rho / rho_new)
   479	                rho = rho_new
   480	    elif algo == "SS_Lin26_MMCF_MatFree":
   481	        lam_H = float(np.linalg.eigvalsh(H.conj().T @ H)[-1])
   482	        for out in range(max_outer):
   483	            Rt = U - Lam
   484	            for _ in range(15):
   485	                n_evals += 1
   486	                Xn, _ = ss_lin26_mmcf_matfree_step(X, pre, sv2, H, Rt, rho, lam_H, P)
   487	                if np.linalg.norm(Xn - X) / (np.linalg.norm(X) + 1e-12) < 1e-4:
   488	                    X = Xn
   489	                    break
   490	                X = Xn
   491	            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
   492	            rp = H @ X - U
   493	            Lam += rp
   494	            rsq = float(np.real(np.vdot(rp, rp)))
   495	            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
   496	                break
   497	            rho_new = min(rho * c_rho, rho_max)
   498	            if rho_new != rho:
   499	                Lam *= (rho / rho_new)
   500	                rho = rho_new
   501	    elif algo == "Pub_Lin26_MMCF":
   502	        lam_H = float(np.linalg.eigvalsh(H.conj().T @ H)[-1])
   503	        lam_T_max = float(pre["lam_T"][-1])
   504	        C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
   505	        I_nr = np.eye(Nr, dtype=np.complex128)
   506	        for out in range(max_outer):
   507	            Rt = U - Lam
   508	            for _ in range(15):
   509	                n_evals += 1
   510	                Xn, _, _ = pub_lin26_mmcf_step_exact(
   511	                    X, blk["Phi_T"], blk["Phi_R"], C_aa, I_nr, lam_T_max, sv2, H, Rt, rho, lam_H, P
   512	                )
   513	                if np.linalg.norm(Xn - X) / (np.linalg.norm(X) + 1e-12) < 1e-4:
   514	                    X = Xn
   515	                    break
   516	                X = Xn
   517	            U, d_opt = exact_ud_vec(H, X, Lam, s_t, a_t, b_t, gam)
   518	            rp = H @ X - U
   519	            Lam += rp
   520	            rsq = float(np.real(np.vdot(rp, rp)))
   521	            if rsq <= tol_res and sep_violation(H, X, d_opt, s_t, a_t, b_t) <= 4e-3 and out >= 5:
   522	                break
   523	            rho_new = min(rho * c_rho, rho_max)
   524	            if rho_new != rho:
   525	                Lam *= (rho / rho_new)
   526	                rho = rho_new
   527	    else:
   528	        raise ValueError(f"Unknown algo: {algo}")
   529	
   530	    dt_ms = (time.perf_counter() - t0) * 1000.0
   531	    viol = sep_violation(H, X, d_opt, s_t, a_t, b_t)
   532	    feasible = bool((rsq <= tol_res) and (viol <= 5e-3))
   533	    total_macs = float(n_evals * macs_per_eval(algo, Nt, Nr, K, L))
   534	    return dict(
   535	        X=X, d_opt=d_opt, time_ms=dt_ms, outer_iters=out + 1, n_evals=n_evals,
   536	        res_sq=rsq, viol=viol, feasible=feasible, total_macs=total_macs,
   537	    )
   538	
   539	

 succeeded in 0ms:
   540	def eval_solution_metrics(X, d_opt, blk, pre, compute_arcsin=True, mc_trials=0, ser_trials=1000, rng_eval=None):
   541	    H, s_t, a_t, b_t, sv2, sw2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["sv2"], blk["sw2"]
   542	    K, L, Nr, Nt = blk["K"], blk["L"], blk["Nr"], blk["Nt"]
   543	    crb_lin, _ = crb_et_ds(X, pre, sv2)
   544	    ncrb_db = 10.0 * np.log10(crb_lin / pre["tr_Caa"])
   545	    viol = sep_violation(H, X, d_opt, s_t, a_t, b_t)
   546	
   547	    if rng_eval is None:
   548	        rng_eval = np.random.default_rng(777)
   549	    ser = None
   550	    if ser_trials > 0:
   551	        HX = H @ X
   552	        yR = np.real(HX)[:, :, None] + np.sqrt(sw2 / 2.0) * rng_eval.standard_normal((K, L, ser_trials))
   553	        yI = np.imag(HX)[:, :, None] + np.sqrt(sw2 / 2.0) * rng_eval.standard_normal((K, L, ser_trials))
   554	        decR = np.clip(2.0 * np.floor((yR / d_opt[:K, None, None]) / 2.0) + 1.0, -3.0, 3.0)
   555	        decI = np.clip(2.0 * np.floor((yI / d_opt[K:, None, None]) / 2.0) + 1.0, -3.0, 3.0)
   556	        ser = float(np.mean((decR != s_t[:K, :, None]) | (decI != s_t[K:, :, None])))
   557	
   558	    arc_mse_db = None
   559	    mc_mse_db = None
   560	    if compute_arcsin:
   561	        C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
   562	        Xt = np.kron(X.T, np.eye(Nr, dtype=np.complex128))
   563	        C_rr = Xt @ C_aa @ Xt.conj().T + sv2 * np.eye(Nr * L, dtype=np.complex128)
   564	        inv_sd = 1.0 / np.sqrt(np.real(np.diag(C_rr)))
   565	        Rn = (C_rr * inv_sd[:, None]) * inv_sd[None, :]
   566	        C_zz = (2.0 / np.pi) * (
   567	            np.arcsin(np.clip(np.real(Rn), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(Rn), -1.0, 1.0))
   568	        )
   569	        C_zz = 0.5 * (C_zz + C_zz.conj().T)
   570	        C_za = (np.sqrt(2.0 / np.pi) * inv_sd[:, None]) * (Xt @ C_aa)
   571	        W_sol = cho_solve(cho_factor(C_zz, lower=True), C_za)
   572	        arc_mse = float(np.real(np.trace(C_aa) - np.vdot(C_za, W_sol))) / float(np.real(np.trace(C_aa)))
   573	        arc_mse_db = 10.0 * np.log10(max(arc_mse, 1e-15))
   574	        if mc_trials > 0:
   575	            chA = np.linalg.cholesky(C_aa)
   576	            A_mc = chA @ ((rng_eval.standard_normal((Nr * Nt, mc_trials)) + 1j * rng_eval.standard_normal((Nr * Nt, mc_trials))) / np.sqrt(2.0))
   577	            V_mc = np.sqrt(sv2 / 2.0) * (rng_eval.standard_normal((Nr * L, mc_trials)) + 1j * rng_eval.standard_normal((Nr * L, mc_trials)))
   578	            R_mc = Xt @ A_mc + V_mc
   579	            Z_mc = (np.sign(np.real(R_mc)) + 1j * np.sign(np.imag(R_mc))) / np.sqrt(2.0)
   580	            A_hat = W_sol.conj().T @ Z_mc
   581	            mc_mse = float(np.mean(np.sum(np.abs(A_mc - A_hat) ** 2, axis=0))) / float(np.real(np.trace(C_aa)))
   582	            mc_mse_db = 10.0 * np.log10(max(mc_mse, 1e-15))
   583	
   584	    return dict(ncrb_db=ncrb_db, arc_mse_db=arc_mse_db, mc_mse_db=mc_mse_db, ser=ser, viol=viol)
   585	
   586	
   587	# =============================================================================
   588	# 5. Exp 3: Finite-Frame Power Allocation & 1-Bit Arcsin Coherence Breakdown
   589	# =============================================================================
   590	
   591	def min_coherence_dft_subset(Nt, L):
   592	    t0 = time.perf_counter()
   593	    F_full = np.exp(-1j * 2.0 * np.pi * np.outer(np.arange(L), np.arange(L)) / L) / np.sqrt(L)
   594	    if Nt == L:
   595	        return F_full, (time.perf_counter() - t0) * 1000.0
   596	    rng = np.random.default_rng(0)
   597	    best_coh = np.inf
   598	    best_rows = np.arange(Nt)
   599	    for _ in range(300):
   600	        rows = np.sort(rng.choice(L, size=Nt, replace=False))
   601	        V = F_full[rows]
   602	        G = np.abs(V.conj().T @ V)
   603	        np.fill_diagonal(G, 0.0)
   604	        coh = float(np.max(G))
   605	        if coh < best_coh:
   606	            best_coh = coh
   607	            best_rows = rows
   608	    return F_full[best_rows], (time.perf_counter() - t0) * 1000.0
   609	
   610	
   611	def eqslot_wf(pre, L, P, sv2, F_sub):
   612	    t0 = time.perf_counter()
   613	    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
   614	    Nt = len(lam_T)
   615	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   616	    beta_v = np.pi * sv2 / 2.0
   617	    q = np.ones(Nt) * (P / Nt)
   618	    for _ in range(80):
   619	        E = float(np.dot(lam_T, q))
   620	        w = alpha_q * (E / L) + beta_v
   621	        mu = lam_T * q / w
   622	        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   623	        dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
   624	        term2 = (alpha_q / L / (w ** 2)) * float(np.sum((lam_T ** 2) * q * dphi))
   625	        gq = (lam_T ** 2) * dphi / w - term2 * lam_T
   626	        q = q * np.exp(0.3 * gq / (np.max(np.abs(gq)) + 1e-12))
   627	        q = q * (P / np.sum(q))
   628	    X = (U_T * np.sqrt(q)[None, :]) @ F_sub
   629	    return X, (time.perf_counter() - t0) * 1000.0
   630	
   631	
   632	def qu_infres_wf(pre, L, P, sv2, F_sub):
   633	    """Infinite-resolution quantization-unaware optimal ET sensing waveform (Lin'26 Baseline II).
   634	    Maximizes sum_t lam_T[t] * phi_inf(lam_T[t] * q_t / sv2) over sum q_t = P (ignores 1-bit saturation!).
   635	    Uses canonical non-spread rank-compressed probing (worst-case / unspread slots, plus DFT-spread variant)."""
   636	    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
   637	    Nt = len(lam_T)
   638	    q = np.ones(Nt) * (P / Nt)
   639	    for _ in range(100):
   640	        mu = lam_T * q / sv2
   641	        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   642	        dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
   643	        gq = (lam_T ** 2) * dphi / sv2
   644	        q = q * np.exp(0.3 * gq / (np.max(np.abs(gq)) + 1e-12))
   645	        q = q * (P / np.sum(q))
   646	    # Under infinite resolution, X = [U_T diag(sqrt(q)), 0] (concentrated in first Nt slots) has identical
   647	    # infinite-resolution CRB to DFT-spread, so report BOTH QU-InfRes-Spread and QU-InfRes-Conc!
   648	    X_spread = (U_T * np.sqrt(q)[None, :]) @ F_sub
   649	    X_conc = np.zeros((Nt, L), dtype=np.complex128)
   650	    X_conc[:, :Nt] = U_T * np.sqrt(q)[None, :]
   651	    return X_spread, X_conc
   652	
   653	
   654	def tdes_unequal_slot(pre, L, P, sv2):
   655	    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
   656	    Nt = len(lam_T)
   657	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   658	    beta_v = np.pi * sv2 / 2.0
   659	
   660	    def opt_p(Lt):
   661	        act = Lt > 0
   662	        p = np.zeros(Nt)
   663	        p[act] = P / np.sum(act)
   664	        for _ in range(80):
   665	            pa, la, lta = p[act], lam_T[act], Lt[act]
   666	            w = alpha_q * la * (pa / lta) + beta_v
   667	            mu = la * pa / w
   668	            inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   669	            dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
   670	            gp = la * dphi * (la * beta_v / (w ** 2))
   671	            pa = pa * np.exp(0.4 * gp / (np.max(np.abs(gp)) + 1e-12))
   672	            pa *= P / np.sum(pa)
   673	            p[act] = pa
   674	        mu_all = np.zeros(Nt)
   675	        mu_all[act] = lam_T[act] * p[act] / (alpha_q * lam_T[act] * p[act] / Lt[act] + beta_v)
   676	        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu_all[None, :])
   677	        phi_mu = np.sum((lam_R[:, None] ** 2) * mu_all[None, :] * inv_d, axis=0)
   678	        return pre["tr_Caa"] - float(np.sum(lam_T * phi_mu)), p
   679	
   680	    Lt = np.zeros(Nt, dtype=int)
   681	    for _ in range(L):
   682	        best_c, best_t = np.inf, 0
   683	        for t in range(Nt):
   684	            Lt[t] += 1
   685	            ct, _ = opt_p(Lt)
   686	            Lt[t] -= 1
   687	            if ct < best_c:
   688	                best_c, best_t = ct, t
   689	        Lt[best_t] += 1
   690	    _, p_opt = opt_p(Lt)
   691	    X = np.zeros((Nt, L), dtype=np.complex128)
   692	    col = 0
   693	    for t in range(Nt):
   694	        for _ in range(Lt[t]):
   695	            X[:, col] = U_T[:, t] * np.sqrt(p_opt[t] / Lt[t])
   696	            col += 1
   697	    return X, Lt.tolist()
   698	
   699	
   700	def linopt_sensing_only(pre, L, P, sv2, seed):
   701	    rng = np.random.default_rng(seed)
   702	    Nt = len(pre["lam_T"])
   703	    X = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
   704	    X = X / np.linalg.norm(X) * np.sqrt(P)
   705	    fc, gc = crb_et_ds(X, pre, sv2)
   706	    st = 1e-2
   707	    for _ in range(150):
   708	        for _ in range(8):
   709	            Xn = X - st * gc
   710	            nrm = np.linalg.norm(Xn)
   711	            if nrm > np.sqrt(P):
   712	                Xn *= np.sqrt(P) / nrm
   713	            fn, gn = crb_et_ds(Xn, pre, sv2)
   714	            if fn <= fc + 1e-4 * 2.0 * float(np.real(np.vdot(gc, Xn - X))) + 1e-12:
   715	                dX = Xn - X
   716	                dg = gn - gc
   717	                dd = float(np.real(np.vdot(dX, dg)))
   718	                if dd > 1e-14:
   719	                    st = float(np.clip(float(np.real(np.vdot(dX, dX))) / dd, 1e-6, 1e2))
   720	                X, fc, gc = Xn, fn, gn
   721	                break
   722	            st *= 0.4
   723	        else:
   724	            break
   725	    return X
   726	
   727	
   728	def exact_arcsin_and_mc(X, Phi_T, Phi_R, sv2, mc_trials=0, rng=None):
   729	    Nt, L = X.shape
   730	    Nr = Phi_R.shape[0]
   731	    C_aa = np.kron(Phi_T, Phi_R)
   732	    Xt = np.kron(X.T, np.eye(Nr, dtype=np.complex128))
   733	    C_rr = Xt @ C_aa @ Xt.conj().T + sv2 * np.eye(Nr * L, dtype=np.complex128)
   734	    inv_sd = 1.0 / np.sqrt(np.real(np.diag(C_rr)))
   735	    Rn = (C_rr * inv_sd[:, None]) * inv_sd[None, :]
   736	    C_zz = (2.0 / np.pi) * (
   737	        np.arcsin(np.clip(np.real(Rn), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(Rn), -1.0, 1.0))
   738	    )
   739	    C_zz = 0.5 * (C_zz + C_zz.conj().T)
   740	    C_za = (np.sqrt(2.0 / np.pi) * inv_sd[:, None]) * (Xt @ C_aa)
   741	    W = cho_solve(cho_factor(C_zz, lower=True), C_za)
   742	    arc_mse = float(np.real(np.trace(C_aa) - np.vdot(C_za, W))) / float(np.real(np.trace(C_aa)))
   743	    arc_db = 10.0 * np.log10(max(arc_mse, 1e-15))
   744	    mc_db = None
   745	    if mc_trials > 0:
   746	        chA = np.linalg.cholesky(C_aa)
   747	        A_mc = chA @ ((rng.standard_normal((Nr * Nt, mc_trials)) + 1j * rng.standard_normal((Nr * Nt, mc_trials))) / np.sqrt(2.0))
   748	        V_mc = np.sqrt(sv2 / 2.0) * (rng.standard_normal((Nr * L, mc_trials)) + 1j * rng.standard_normal((Nr * L, mc_trials)))
   749	        R_mc = Xt @ A_mc + V_mc
   750	        Z_mc = (np.sign(np.real(R_mc)) + 1j * np.sign(np.imag(R_mc))) / np.sqrt(2.0)
   751	        A_hat = W.conj().T @ Z_mc
   752	        mc_mse = float(np.mean(np.sum(np.abs(A_mc - A_hat) ** 2, axis=0))) / float(np.real(np.trace(C_aa)))
   753	        mc_db = 10.0 * np.log10(max(mc_mse, 1e-15))
   754	    return arc_db, mc_db
   755	
   756	
   757	# =============================================================================
   758	# 6. Exp 4: Fair Point-Target O(Nt L) Collapse & Multi-Carrier AFDM/OFDM L=64
   759	# =============================================================================
   760	
   761	def pt_steering(N, theta):
   762	    n = np.arange(N)
   763	    a = np.exp(-1j * np.pi * n * np.sin(theta)) / np.sqrt(N)
   764	    da = a * (-1j * np.pi * n * np.cos(theta))
   765	    return a, da
   766	
   767	
   768	def crb_pt_naive(X, Nr, theta, sig_a2, sv2):
   769	    """Fair vectorized dense PT CRB (no dense diag-matrix multiplication penalty)."""
   770	    Nt, L = X.shape
   771	    at, dat = pt_steering(Nt, theta)
   772	    ar, dar = pt_steering(Nr, theta)
   773	    z, dz = X.T @ at, X.T @ dat
   774	    h = np.kron(z, ar)
   775	    dh = np.kron(dz, ar) + np.kron(z, dar)
   776	    Crr = sig_a2 * np.outer(h, h.conj()) + sv2 * np.eye(Nr * L, dtype=np.complex128)
   777	    dCrr = sig_a2 * (np.outer(dh, h.conj()) + np.outer(h, dh.conj()))
   778	    diag_Crr = np.real(np.diag(Crr))
   779	    f = np.sqrt(2.0 / np.pi) / np.sqrt(diag_Crr)
   780	    df = -0.5 * f * np.real(np.diag(dCrr)) / diag_Crr
   781	    # Vectorized diagonal scaling (O((Nr L)^2), NOT O((Nr L)^3)!)
   782	    Czz = (f[:, None] * Crr) * f[None, :] + (1.0 - 2.0 / np.pi) * np.eye(Nr * L, dtype=np.complex128)
   783	    dCzz = (df[:, None] * Crr) * f[None, :] + (f[:, None] * dCrr) * f[None, :] + (f[:, None] * Crr) * df[None, :]
   784	    W = cho_solve(cho_factor(Czz, lower=True), dCzz)
   785	    return 1.0 / float(np.real(np.sum(W.T * W)))
   786	
   787	
   788	def crb_pt_fast(X, Nr, theta, sig_a2, sv2):
   789	    Nt, L = X.shape
   790	    at, dat = pt_steering(Nt, theta)
   791	    ar, dar = pt_steering(Nr, theta)
   792	    c0 = np.vdot(ar, dar)
   793	    br = dar - c0 * ar
   794	    nb2 = float(np.real(np.vdot(br, br)))
   795	    z, dz = X.T @ at, X.T @ dat
   796	    diag_l = (sig_a2 / Nr) * (np.abs(z) ** 2) + sv2
   797	    f_l = np.sqrt(2.0 / np.pi) / np.sqrt(diag_l)
   798	    ddiag_l = (sig_a2 / Nr) * 2.0 * np.real(dz * z.conj())
   799	    df_l = -0.5 * f_l * ddiag_l / diag_l
   800	    d_l = sv2 * (f_l ** 2) + (1.0 - 2.0 / np.pi)
   801	    dd_l = 2.0 * sv2 * f_l * df_l
   802	    u = f_l * z
   803	    v = df_l * z + f_l * (dz + c0 * z)
   804	    inv_d = 1.0 / d_l
   805	    t_perp = (Nr - 1) * float(np.sum((dd_l * inv_d) ** 2))
   806	    invd_u = inv_d * u
   807	    u_invd_u = float(np.real(np.vdot(u, invd_u)))
   808	    beta = sig_a2 / (1.0 + sig_a2 * u_invd_u)
   809	
   810	    def apply_C0inv(vec):
   811	        return inv_d * vec - beta * invd_u * np.vdot(invd_u, vec)
   812	
   813	    u_C0inv_u = u_invd_u / (1.0 + sig_a2 * u_invd_u)
   814	    t_cross = 2.0 * (sig_a2 ** 2) * nb2 * u_C0inv_u * u_invd_u
   815	    a_diag = dd_l * inv_d
   816	    P3 = np.column_stack([-beta * invd_u, sig_a2 * apply_C0inv(v), sig_a2 * apply_C0inv(u)])
   817	    Q3 = np.column_stack([dd_l * invd_u, u, v])
   818	    M3 = Q3.conj().T @ P3
   819	    t_00 = (
   820	        float(np.sum(a_diag ** 2))
   821	        + 2.0 * float(np.real(np.sum(Q3.conj() * (a_diag[:, None] * P3))))
   822	        + float(np.real(np.trace(M3 @ M3)))
   823	    )
   824	    return 1.0 / (t_perp + t_00 + t_cross)
   825	
   826	
   827	# =============================================================================
   828	# 7. Paired Bootstrap CI & Machine-Precision Unit Self-Tests
   829	# =============================================================================
   830	
   831	def paired_speedup_ci(t_base, t_prop, n_boot=4000, seed=12345):
   832	    tb = np.asarray(t_base, dtype=np.float64)
   833	    tp = np.asarray(t_prop, dtype=np.float64)
   834	    point = float(np.mean(tb) / np.mean(tp))
   835	    rng = np.random.default_rng(seed)
   836	    idx = rng.integers(0, len(tb), size=(n_boot, len(tb)))
   837	    ratios = np.mean(tb[idx], axis=1) / np.mean(tp[idx], axis=1)
   838	    lo, hi = np.percentile(ratios, [2.5, 97.5])
   839	    gmean = float(np.exp(np.mean(np.log(tb / tp))))
   840	    return dict(
   841	        point=point, ci_lo=float(lo), ci_hi=float(hi),
   842	        gmean=gmean, base_mean_ms=float(np.mean(tb)), prop_mean_ms=float(np.mean(tp)),
   843	    )
   844	
   845	

web search: 'Remark 7'
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '650,760p;920,1065p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
   650	    X_conc[:, :Nt] = U_T * np.sqrt(q)[None, :]
   651	    return X_spread, X_conc
   652	
   653	
   654	def tdes_unequal_slot(pre, L, P, sv2):
   655	    lam_T, lam_R, U_T = pre["lam_T"], pre["lam_R"], pre["U_T"]
   656	    Nt = len(lam_T)
   657	    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
   658	    beta_v = np.pi * sv2 / 2.0
   659	
   660	    def opt_p(Lt):
   661	        act = Lt > 0
   662	        p = np.zeros(Nt)
   663	        p[act] = P / np.sum(act)
   664	        for _ in range(80):
   665	            pa, la, lta = p[act], lam_T[act], Lt[act]
   666	            w = alpha_q * la * (pa / lta) + beta_v
   667	            mu = la * pa / w
   668	            inv_d = 1.0 / (1.0 + lam_R[:, None] * mu[None, :])
   669	            dphi = np.sum((lam_R[:, None] ** 2) * (inv_d ** 2), axis=0)
   670	            gp = la * dphi * (la * beta_v / (w ** 2))
   671	            pa = pa * np.exp(0.4 * gp / (np.max(np.abs(gp)) + 1e-12))
   672	            pa *= P / np.sum(pa)
   673	            p[act] = pa
   674	        mu_all = np.zeros(Nt)
   675	        mu_all[act] = lam_T[act] * p[act] / (alpha_q * lam_T[act] * p[act] / Lt[act] + beta_v)
   676	        inv_d = 1.0 / (1.0 + lam_R[:, None] * mu_all[None, :])
   677	        phi_mu = np.sum((lam_R[:, None] ** 2) * mu_all[None, :] * inv_d, axis=0)
   678	        return pre["tr_Caa"] - float(np.sum(lam_T * phi_mu)), p
   679	
   680	    Lt = np.zeros(Nt, dtype=int)
   681	    for _ in range(L):
   682	        best_c, best_t = np.inf, 0
   683	        for t in range(Nt):
   684	            Lt[t] += 1
   685	            ct, _ = opt_p(Lt)
   686	            Lt[t] -= 1
   687	            if ct < best_c:
   688	                best_c, best_t = ct, t
   689	        Lt[best_t] += 1
   690	    _, p_opt = opt_p(Lt)
   691	    X = np.zeros((Nt, L), dtype=np.complex128)
   692	    col = 0
   693	    for t in range(Nt):
   694	        for _ in range(Lt[t]):
   695	            X[:, col] = U_T[:, t] * np.sqrt(p_opt[t] / Lt[t])
   696	            col += 1
   697	    return X, Lt.tolist()
   698	
   699	
   700	def linopt_sensing_only(pre, L, P, sv2, seed):
   701	    rng = np.random.default_rng(seed)
   702	    Nt = len(pre["lam_T"])
   703	    X = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
   704	    X = X / np.linalg.norm(X) * np.sqrt(P)
   705	    fc, gc = crb_et_ds(X, pre, sv2)
   706	    st = 1e-2
   707	    for _ in range(150):
   708	        for _ in range(8):
   709	            Xn = X - st * gc
   710	            nrm = np.linalg.norm(Xn)
   711	            if nrm > np.sqrt(P):
   712	                Xn *= np.sqrt(P) / nrm
   713	            fn, gn = crb_et_ds(Xn, pre, sv2)
   714	            if fn <= fc + 1e-4 * 2.0 * float(np.real(np.vdot(gc, Xn - X))) + 1e-12:
   715	                dX = Xn - X
   716	                dg = gn - gc
   717	                dd = float(np.real(np.vdot(dX, dg)))
   718	                if dd > 1e-14:
   719	                    st = float(np.clip(float(np.real(np.vdot(dX, dX))) / dd, 1e-6, 1e2))
   720	                X, fc, gc = Xn, fn, gn
   721	                break
   722	            st *= 0.4
   723	        else:
   724	            break
   725	    return X
   726	
   727	
   728	def exact_arcsin_and_mc(X, Phi_T, Phi_R, sv2, mc_trials=0, rng=None):
   729	    Nt, L = X.shape
   730	    Nr = Phi_R.shape[0]
   731	    C_aa = np.kron(Phi_T, Phi_R)
   732	    Xt = np.kron(X.T, np.eye(Nr, dtype=np.complex128))
   733	    C_rr = Xt @ C_aa @ Xt.conj().T + sv2 * np.eye(Nr * L, dtype=np.complex128)
   734	    inv_sd = 1.0 / np.sqrt(np.real(np.diag(C_rr)))
   735	    Rn = (C_rr * inv_sd[:, None]) * inv_sd[None, :]
   736	    C_zz = (2.0 / np.pi) * (
   737	        np.arcsin(np.clip(np.real(Rn), -1.0, 1.0)) + 1j * np.arcsin(np.clip(np.imag(Rn), -1.0, 1.0))
   738	    )
   739	    C_zz = 0.5 * (C_zz + C_zz.conj().T)
   740	    C_za = (np.sqrt(2.0 / np.pi) * inv_sd[:, None]) * (Xt @ C_aa)
   741	    W = cho_solve(cho_factor(C_zz, lower=True), C_za)
   742	    arc_mse = float(np.real(np.trace(C_aa) - np.vdot(C_za, W))) / float(np.real(np.trace(C_aa)))
   743	    arc_db = 10.0 * np.log10(max(arc_mse, 1e-15))
   744	    mc_db = None
   745	    if mc_trials > 0:
   746	        chA = np.linalg.cholesky(C_aa)
   747	        A_mc = chA @ ((rng.standard_normal((Nr * Nt, mc_trials)) + 1j * rng.standard_normal((Nr * Nt, mc_trials))) / np.sqrt(2.0))
   748	        V_mc = np.sqrt(sv2 / 2.0) * (rng.standard_normal((Nr * L, mc_trials)) + 1j * rng.standard_normal((Nr * L, mc_trials)))
   749	        R_mc = Xt @ A_mc + V_mc
   750	        Z_mc = (np.sign(np.real(R_mc)) + 1j * np.sign(np.imag(R_mc))) / np.sqrt(2.0)
   751	        A_hat = W.conj().T @ Z_mc
   752	        mc_mse = float(np.mean(np.sum(np.abs(A_mc - A_hat) ** 2, axis=0))) / float(np.real(np.trace(C_aa)))
   753	        mc_db = 10.0 * np.log10(max(mc_mse, 1e-15))
   754	    return arc_db, mc_db
   755	
   756	
   757	# =============================================================================
   758	# 6. Exp 4: Fair Point-Target O(Nt L) Collapse & Multi-Carrier AFDM/OFDM L=64
   759	# =============================================================================
   760	
   920	def main():
   921	    parser = argparse.ArgumentParser()
   922	    parser.add_argument("--smoke", action="store_true", help="Fast smoke test (writes ONLY to /tmp/smoke_g02.json, no formal verdicts)")
   923	    parser.add_argument("--out", type=str, default="summary_I-20261205-g01.json")
   924	    args = parser.parse_args()
   925	
   926	    out_path = "/tmp/smoke_g02.json" if args.smoke else args.out
   927	    t_global = time.perf_counter()
   928	
   929	    print("[0/4] Running machine-precision unit self-tests (v2 post-audit)...", flush=True)
   930	    unit_checks = run_unit_tests()
   931	    print("  Unit tests PASSED:", json.dumps(unit_checks), flush=True)
   932	
   933	    n_exp1 = 2 if args.smoke else 20
   934	    n_exp2 = 4 if args.smoke else 40
   935	    n_exp3_seeds = 3 if args.smoke else 20
   936	    n_exp3_mc = 200 if args.smoke else 1000
   937	    n_exp1_mc = 200 if args.smoke else 500
   938	    n_pt_16 = 4 if args.smoke else 40
   939	    n_pt_32 = 2 if args.smoke else 20
   940	    n_mc_l64 = 3 if args.smoke else 20
   941	    ser_trials = 300 if args.smoke else 1000
   942	
   943	    # --- EXP 1: Published Baseline Reproduction & Full Attribution (16x16, K=4, L=20) ---
   944	    print(f"\n[1/4] Exp 1: Published Lin'26 Exact Reproduction & Attribution (16x16, K=4, L=20, n={n_exp1})...", flush=True)
   945	    algos_e1 = ["Pub_Lin26_MMCF", "KW_Batch_ADMM_BB", "SS_Lin26_MMCF_MatFree", "DS_Loewner_ADMM_BB"]
   946	    e1_rec = {a: dict(t=[], ncrb=[], arc=[], mc=[], ser=[], viol=[], feas=[], evals=[], macs=[]) for a in algos_e1}
   947	    pre_e1 = precompute_ds(make_corr(16, 0.5), make_corr(16, 0.5))
   948	    # Symmetric warmup for ALL 4 solvers on dev seed 1000!
   949	    blk_w = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=1000)
   950	    for a in algos_e1:
   951	        run_solver(a, blk_w, pre_e1, max_outer=2)
   952	
   953	    for i in range(n_exp1):
   954	        blk = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=2000 + i)
   955	        order = algos_e1[i % len(algos_e1):] + algos_e1[:i % len(algos_e1)]
   956	        for a in order:
   957	            res = run_solver(a, blk, pre_e1)
   958	            m = eval_solution_metrics(
   959	                res["X"], res["d_opt"], blk, pre_e1,
   960	                compute_arcsin=True, mc_trials=n_exp1_mc,
   961	                ser_trials=ser_trials, rng_eval=np.random.default_rng(70000 + i),
   962	            )
   963	            r = e1_rec[a]
   964	            r["t"].append(res["time_ms"])
   965	            r["ncrb"].append(m["ncrb_db"])
   966	            r["arc"].append(m["arc_mse_db"])
   967	            r["mc"].append(m["mc_mse_db"])
   968	            r["ser"].append(m["ser"])
   969	            r["viol"].append(res["viol"])
   970	            r["feas"].append(float(res["feasible"]))
   971	            r["evals"].append(res["n_evals"])
   972	            r["macs"].append(res["total_macs"])
   973	        if (i + 1) % 5 == 0 or args.smoke:
   974	            print(f"  Exp1 block {i+1}/{n_exp1}: Pub={e1_rec['Pub_Lin26_MMCF']['t'][-1]:.1f}ms, KW={e1_rec['KW_Batch_ADMM_BB']['t'][-1]:.1f}ms, SS={e1_rec['SS_Lin26_MMCF_MatFree']['t'][-1]:.1f}ms, DS={e1_rec['DS_Loewner_ADMM_BB']['t'][-1]:.1f}ms", flush=True)
   975	
   976	    # Secondary check: Lin'26 Remark 7 paper schedule (rho0=1.0, c_rho=1.1, rho_max=10.0) on first min(5, n_exp1) blocks
   977	    e1_paper_sched = dict(pub_ms=[], ds_ms=[], pub_ncrb=[], ds_ncrb=[], pub_feas=[], ds_feas=[])
   978	    for i in range(min(5, n_exp1)):
   979	        blk = make_isac_block(16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.5, 0.5, seed=2000 + i)
   980	        rp = run_solver("Pub_Lin26_MMCF", blk, pre_e1, rho0=1.0, c_rho=1.1, rho_max=10.0, max_outer=60)
   981	        rd = run_solver("DS_Loewner_ADMM_BB", blk, pre_e1, rho0=1.0, c_rho=1.1, rho_max=10.0, max_outer=60)
   982	        e1_paper_sched["pub_ms"].append(rp["time_ms"])
   983	        e1_paper_sched["ds_ms"].append(rd["time_ms"])
   984	        e1_paper_sched["pub_ncrb"].append(10.0 * np.log10(crb_et_ds(rp["X"], pre_e1, blk["sv2"])[0] / pre_e1["tr_Caa"]))
   985	        e1_paper_sched["ds_ncrb"].append(10.0 * np.log10(crb_et_ds(rd["X"], pre_e1, blk["sv2"])[0] / pre_e1["tr_Caa"]))
   986	        e1_paper_sched["pub_feas"].append(float(rp["feasible"]))
   987	        e1_paper_sched["ds_feas"].append(float(rd["feasible"]))
   988	
   989	    exp1_summary = {}
   990	    for a in algos_e1:
   991	        r = e1_rec[a]
   992	        exp1_summary[a] = dict(
   993	            mean_ms=float(np.mean(r["t"])), std_ms=float(np.std(r["t"])),
   994	            mean_ncrb_db=float(np.mean(r["ncrb"])), mean_arc_mse_db=float(np.mean(r["arc"])),
   995	            mean_mc_mse_db=float(np.mean(r["mc"])), mean_ser=float(np.mean(r["ser"])),
   996	            mean_viol=float(np.mean(r["viol"])), feas_rate=float(np.mean(r["feas"])),
   997	            mean_evals=float(np.mean(r["evals"])), mean_macs=float(np.mean(r["macs"])),
   998	        )
   999	    exp1_speedups = {
  1000	        "DS_vs_Pub_Lin26": paired_speedup_ci(e1_rec["Pub_Lin26_MMCF"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
  1001	        "DS_vs_Pub_Lin26_cold": paired_speedup_ci(
  1002	            np.array(e1_rec["Pub_Lin26_MMCF"]["t"]),
  1003	            np.array(e1_rec["DS_Loewner_ADMM_BB"]["t"]) + pre_e1["t_pre_ms"],
  1004	        ),
  1005	        "DS_vs_KW_Batch": paired_speedup_ci(e1_rec["KW_Batch_ADMM_BB"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
  1006	        "DS_vs_SS_MMCF": paired_speedup_ci(e1_rec["SS_Lin26_MMCF_MatFree"]["t"], e1_rec["DS_Loewner_ADMM_BB"]["t"]),
  1007	    }
  1008	    print("  Exp1 Speedups:", json.dumps(exp1_speedups), flush=True)
  1009	
  1010	    # --- EXP 2: Scaling & Stress Grid S1..S6 ---
  1011	    print(f"\n[2/4] Exp 2: Full-Scale Attribution S1..S6 (n={n_exp2} per scale)...", flush=True)
  1012	    scales = [
  1013	        ("S1_16x16_L20_e2", 16, 16, 4, 20, 1.0, 30.0, 1e-2, 0.50, 0.50),
  1014	        ("S2_16x16_L20_e3_r85", 16, 16, 4, 20, 1.0, 30.0, 1e-3, 0.85, 0.50),
  1015	        ("S3_16x32_L32_e2", 16, 32, 4, 32, 1.6, 30.0, 1e-2, 0.50, 0.50),
  1016	        ("S4_16x64_L64_e2", 16, 64, 4, 64, 3.2, 30.0, 1e-2, 0.50, 0.50),
  1017	        ("S5_32x64_L64_e2", 32, 64, 8, 64, 3.2, 30.0, 1e-2, 0.50, 0.50),
  1018	        ("S6_32x64_L128_e2", 32, 64, 8, 128, 6.4, 30.0, 1e-2, 0.50, 0.50),
  1019	    ]
  1020	    algos_e2 = ["KW_Batch_ADMM_BB", "SS_Lin26_MMCF_MatFree", "DS_Loewner_ADMM_BB"]
  1021	    exp2_summary = {}
  1022	    exp2_raw = {}
  1023	    for sname, Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr in scales:
  1024	        pre = precompute_ds(make_corr(Nt, rt), make_corr(Nr, rr))
  1025	        # Symmetric warmup on dev seed 1001
  1026	        blk_ws = make_isac_block(Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr, seed=1001)
  1027	        for a in algos_e2:
  1028	            run_solver(a, blk_ws, pre, max_outer=2)
  1029	
  1030	        rec = {a: dict(t=[], ncrb=[], arc=[], ser=[], viol=[], feas=[], evals=[], macs=[]) for a in algos_e2}
  1031	        for i in range(n_exp2):
  1032	            blk = make_isac_block(Nt, Nr, K, L, P, snr_db, sep_eps, rt, rr, seed=3000 + i)
  1033	            order = algos_e2[i % 3:] + algos_e2[:i % 3]
  1034	            do_arc = (Nr * L <= 1024) or (Nr * L <= 4096 and i < (1 if args.smoke else 3))
  1035	            for a in order:
  1036	                res = run_solver(a, blk, pre)
  1037	                m = eval_solution_metrics(
  1038	                    res["X"], res["d_opt"], blk, pre,
  1039	                    compute_arcsin=do_arc, mc_trials=0,
  1040	                    ser_trials=ser_trials, rng_eval=np.random.default_rng(80000 + i),
  1041	                )
  1042	                r = rec[a]
  1043	                r["t"].append(res["time_ms"])
  1044	                r["ncrb"].append(m["ncrb_db"])
  1045	                if m["arc_mse_db"] is not None:
  1046	                    r["arc"].append(m["arc_mse_db"])
  1047	                r["ser"].append(m["ser"])
  1048	                r["viol"].append(res["viol"])
  1049	                r["feas"].append(float(res["feasible"]))
  1050	                r["evals"].append(res["n_evals"])
  1051	                r["macs"].append(res["total_macs"])
  1052	        sp_kw = paired_speedup_ci(rec["KW_Batch_ADMM_BB"]["t"], rec["DS_Loewner_ADMM_BB"]["t"])
  1053	        sp_ss = paired_speedup_ci(rec["SS_Lin26_MMCF_MatFree"]["t"], rec["DS_Loewner_ADMM_BB"]["t"])
  1054	        sp_kw_cold = paired_speedup_ci(
  1055	            np.array(rec["KW_Batch_ADMM_BB"]["t"]) + pre["t_pre_ms"],
  1056	            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
  1057	        )
  1058	        sp_ss_cold = paired_speedup_ci(
  1059	            np.array(rec["SS_Lin26_MMCF_MatFree"]["t"]) + pre["t_pre_ms"],
  1060	            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
  1061	        )
  1062	        per_algo = {}
  1063	        for a in algos_e2:
  1064	            r = rec[a]
  1065	            per_algo[a] = dict(

exec
/bin/zsh -lc "sed -n '1,90p' ../STATE.md
sed -n '1,120p' FUNNEL.md
cd .. && PYTHONDONTWRITEBYTECODE=1 python3 .trellis/scripts/task.py current --source" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas
 exited 1 in 0ms:
# STATE — AFDM-channel-estimation

> Project ID: `afdm-e2e-main`
>
> Title: AFDM Deep-Unfolded Joint Channel Estimation and Detection（历史项目名；论文标题禁用 learned/neural，见下方决定 1）
>
> Lifecycle stage: `contribution framing`（阶段 5：定贡献框架，尚未进入正式写论文阶段）
>
> 当前根：research-assets/index.md 中已接受的结果卡，加本文件“待办与开放线索”。目标期刊沿用已登记的 TCOM；paper/、fyp_new_short/、paper-tmlcn/ 是已结束阶段的旧稿，不带入新论文。开放线索不因登记而成为已接受结果。
>
> 2026-11-18 之前的完整记录逐字保存在 [STATE-history.md](STATE-history.md)（只读）。

## ▶ 接续入口（2026-11-20，Eric 阶段性暂停；新会话先读这里）
- **先读[交接笔记](.trellis/tasks/09-22-tf-production-gap-audit/research/handoff-20261120.md)**：Eric 想要什么（三条主线 + "大一统、妙的 idea"）、我们在追什么（"免费得到的预言"）、已试候选与结果、待他决定的 5 件事。
- 一句话：原理主线已立（骨架 v1.4.2，前瞻检验支持）；"妙"还没拿到——交换预算预言成立但只是系统层规则（res-19-08），网格 η 预言失败（res-19-09）；写作任务未建。新会话先按交接笔记 §4 的建议顺序问 Eric：先建写作任务，还是先继续挖"妙"（挖哪一条）。
- 11-20 16-QAM 线三方评估后 **Eric 定：对本文关闭**（[分歧表](.trellis/tasks/09-22-tf-production-gap-audit/research/16qam-line-divergence-20261120.md)）；σ² 判决导向"改符号"已零成本否定（负面台账）。
  待选候选：a₁ ∈ {0,1,5} chirp 临界检验（agy）、反相双径外移律（[Astra xhigh](.trellis/tasks/09-22-tf-production-gap-audit/research/miao-astra-scientist-20261120.md)，计数未复算）；Fable 第 1 轮押"自洽类定律"（`miao-fable-20261120.md`），第 2 轮（自定义"妙"）进行中。
- 11-20 Fable 预言前瞻应验：交换中删去 Γ（Γ = 0）幻影率与 CODELAY 同为 1.84%、救回等效，冻结判定 P-A SUPPORTED / P-B EQUIVALENT（[res-20261120-01](research-assets/res-20261120-01.md)，draft）。
  待 Eric 定：贡献框架是否从"需要精确同延块"改为"自洽性准则"（E-1 解读与骨架第 4 句的更正提议见卡片末节）。
- 11-20 MIXED8（真双径）：Γ = 0 无幻影、双径占位等效，FER 等效未成立（+1.00 pp，INCONCLUSIVE），[res-20261120-02](research-assets/res-20261120-02.md)（draft）；文献检查：分数 Doppler 支撑搜索里无人用对角模型（[lit](.trellis/tasks/11-20-gamma0-exchange/research/lit-diag-soft-variance-20261120.md)）。
- 11-20 MIXED8 重复检验（2,400 新帧）：Γ = 0 的 FER 与 CODELAY 在 ±1.5 pp 内等效，但 CODELAY 保留真近距双径更好（−1.54 pp），[res-20261120-03](research-assets/res-20261120-03.md)（draft）。三腿合起来待 Eric 定贡献框架。
- 11-20 **Eric 定论文路线**（采纳 Astra 版）：现稿以"译码失败后继续迭代还是重搜、各需多少时间"为中心，协方差陷阱降为一节，撤"精确协方差不可替代"；原目标另给两周只看低导频漏径（[分歧表与决定](.trellis/tasks/09-22-tf-production-gap-audit/research/retrospective-20261120/divergence.md)）。依据：kill-argument（[报告](.trellis/tasks/11-20-gamma0-exchange/research/kill-argument/KILL_ARGUMENT.md)）、L1 查新（[Gemini](.trellis/tasks/11-20-gamma0-exchange/research/novelty-gemini-20261120.md)：已知部件的新组合）、四份根因分析与 Astra 两步评估。
- 11-20 低导频漏径线**按停止条件 3 停**（Eric 选零成本探针后停；11-20 验收归档）：ρ = .15 的 CD4 失败帧残留弱径（中位 0.19σ²）、多搜找回 0/19；ρ = .30 失败帧不缺路径（0.012σ²），syndrome 已能预测（AUC .81）。[第一步读数](.trellis/tasks/archive/2026-11/11-20-low-pilot-missed-path/research/step1-readout-20261120.md)、[探针](.trellis/tasks/archive/2026-11/11-20-low-pilot-missed-path/research/visible-probe-readout-20261120.md)；台账已记，任务待 Eric 验收归档。
- 11-20 候选一（"有反馈时导频只管捕获"）第 0 步计算**未通过**冻结判读：首轮单次匹配滤波下 ZC 导频旁瓣主导弱径检测（80%），预言了不存在的崩塌；**Eric 11-21 停**，已记否定台账（[读数](experiments/pilot_acquisition_calc_20261120/READOUT.md)）。
- 11-20 外部候选三（Stein 闭合估噪）零成本读数：合并判据**成立**（σ̂²/σ² 中位 0.94），但偏差随 SNR 从 0.78 升到 2.66，只在 5.0–5.5 dB 校准；能否收回 1.64 dB 需端到端检验，待 Eric 定（[读数](experiments/stein_sigma2_readout_20261120/READOUT.md)）。
- 11-21 Stein 估噪端到端（冻结）：穿越点 5.46 dB，对已知 σ² 差 +0.31 [0.17, 0.48]（P1 不确定），好于 SF 0.93 [0.65, 1.39]（P2 BETTER），收回 DD 损失约 81%；Eric 11-21：暂不成卡，任务归档，结果留作论文"未知噪声"一节的备选（[读数](experiments/sigma2_stein_20261121/READOUT.md)）。
- 11-21 外部候选"数据当导频"（接收信号延迟–多普勒自相关找径）真实设定零接收机检验（Astra 审后冻结）：ρ = .15 有效弱径捕获 .948，补回导频漏掉的 .919，独立数据对照只有 .042，R1/R2/R3 全过；只证"看得见"，FER 是否移动与新意未检验（[读数](experiments/data_autocorr_acq_20261121/READOUT.md)）。
- 11-21 "数据当导频"查新（Gemini，两步）：(a) 数据二阶统计辨识时变信道、(b) 径对在差分时延–多普勒处恢复多径均**已被做过**（Tsatsanis–Giannakis、Cordes 闪烁弧、Ranieri 稀疏相位恢复、AFDM 上的 Ranasinghe 2407.05328 多帧协方差）；(c) 机制已有、新场景；只剩 (d) 单帧 + 编码 SP-AFDM 降导频交叉点为候选新意，端到端未证。Claude 抽查 2 篇：Ranasinghe 属实（但"T = 1 很差"原文未写），Cordes 差分时延–多普勒属实（全息表述待核 PDF）（[查新](experiments/data_autocorr_acq_20261121/novelty-gemini.md)）。
- 11-21 "数据当导频"第二步（去掉真锚、用导频消镜像，冻结）：R4/R5 全过，ρ = .15 锚正确 1.000，导频漏掉的弱径找回 .832；ρ = .05 第 0 轮覆盖从 .563 提到 .883。下一步只剩改接收机看 FER（决定性检验，待 Eric 定）（[读数](experiments/data_autocorr_acq_20261121/READOUT2.md)）。
- 11-21 建任务 `11-21-data-pilot-fer`（planning）：自相关候选进 F0 第 0 轮的 FER 决定性检验，分阶段 0 预检（只用观测量的选择器）→ A（真时延上界，配对余量门槛 0.3 dB）→ B；设计 v2 已过 Astra 审，待 Eric 批后实现（[设计](.trellis/tasks/11-21-data-pilot-fer/design.md)）。
- 11-21 data-pilot-fer 阶段 0（只用观测量的选择器，冻结）**PASS**：F0 第 0 轮实际漏掉的有效径，召回 .653；但候选精度只有 .192，阶段 B 的槽位规则要防假径（[读数](experiments/data_pilot_fer_20261121/STAGE0_READOUT.md)）。
- 11-21 data-pilot-fer 阶段 A（冻结，11.8 核时）**CONTINUE**：第 0 轮给真时延后，低导频最优 4.40 dB（ρ = .20）对基线最优 4.95 dB（ρ = .25），余量 0.55 [0.39, 0.76] dB；时延全对后仍失败的约一半与多普勒误差有关。0b 多锚打分 FALLBACK（[读数](experiments/data_pilot_fer_20261121/STAGEA_READOUT.md)）。
- 11-21 低导频"尾巴"只读检验（冻结）：ρ < .25 不是崩塌，是误帧率曲线尾巴变长（中位帧仍在变好）；ρ = .10–.20 的尾巴键，第 0 轮给真时延后 97% 以上解对。尾巴由信道还是由噪声决定未分开（所有键共用同一份噪声）（[读数](experiments/tail_check_20261121/READOUT.md)）。
- 11-21 data-pilot-fer 阶段 A2（冻结，7.9 核时）**CONTINUE**：第 0 轮给全真信道后最优 3.45 dB（ρ = .10），比真时延上限 4.40 再好 0.95 [0.79, 1.07] dB，比基线最优好 1.51 dB；增益用导频 LS 结果几乎不变，值钱的是多普勒精度。ρ = .05 给全真信道也失败，原因是检测器联合增益重估失稳（探索性，20 键）（[读数](experiments/data_pilot_fer_20261121/STAGEA2_READOUT.md)）。
- 11-21 data-pilot-fer 阶段 A3（冻结，10.9 核时）**MIDDLE**：第 0 轮多普勒误差 σ ≤ 0.05 bin 时 A2 收益几乎全保住，σ = 0.1 保住 0.59 [0.33, 0.85]，σ = 0.2 崩掉；导频在 ρ = .10 的误差约 0.16。下一步按规则先算导频单独、导频加数据两种多普勒下界（[读数](experiments/data_pilot_fer_20261121/STAGEA3_READOUT.md)）。
- 11-21 data-pilot-fer 阶段 A4（冻结，1.7 核时）**SB-REACHABLE**：第 0 轮多普勒下界（功率加权平均绝对误差，4 dB）导频白噪声 .085/.068、最好纯导频 .074/.060、半盲 .040/.037、数据全知 .015（ρ .10/.15）；现有导频估计器比自身下界差 1.6–1.9 倍。半盲刚好够到 0.04，需要近乎有效的估计器（[读数](experiments/data_pilot_fer_20261121/STAGEA4_READOUT.md)）。
- 11-20 低导频"支撑已对仍失败"零成本读数：现象成立（ρ ≤ .20 干净区 4.4%，真信道下应 ≈ 0），导频每减半失败比 ×3.1 [1.3, 11]，Doppler 误差同格 AUC .82；ρ = .30、≥ 5.5 dB 时 0/105。候选解释"低导频 Doppler 精度不足"未检验，最便宜检验是真 Doppler 重放，待 Eric 定（[读数](experiments/lowpilot_support_right_20261120/READOUT.md)）。

## 待办与开放线索（唯一权威；2026-10-19 起）

> 当前所有待办与**开放线索**（有意思但未认证、值得追的发现）只在这里维护。已否定的线索写进
> [否定结果台账](.trellis/tasks/09-22-tf-production-gap-audit/research/discovery_negative_results_ledger.md)，
> 预测写进 [预测台账](research-assets/prediction-ledger.md)，只有会被引用的证据才写结果卡。journal 的 Next Steps、任务台账（如 ledger-20261019 的 B 部分）、各段里的"下一步"均为当时快照，不再更新。
> 完成或放弃一项时在此删除并在 journal 记一句。每条不超过 2 行，细节放进链接的文件；探索对话或评审的产出要在这里登记入口，否则后续会话找不到。

- 11-21 建 idea 漏斗（[看板](ideas/BOARD.md)）：首批 11 张，L1 淘汰 5、跨模型放行 1 张进 L3 等 Eric 看（I-20261121-01 导频比例与第 0 轮捕获门限），2 张待 L2、1 张停放。

**方向（贡献框架 D1，2026-11-09 登记，Eric 认可思路）**
- D1 流程：已验收卡拆要素 → 两模型独立提统一陈述 → 新颖性检查 → 审稿人攻击 → Eric 选定后预注册检验（[流程与工具选型](.trellis/tasks/09-22-tf-production-gap-audit/research/contribution-framing-process-20261109.md)）。第 4 步方向判断已做：Claude、Codex 首选 A（协方差感知的支撑获取），见[分歧表](.trellis/tasks/09-22-tf-production-gap-audit/research/direction-trans-contribution-divergence-20261109.md)。
- 当前骨架：[叙事骨架 v1.4.2（11-19 可辨识度准则版 + 措辞修正）](.trellis/tasks/09-22-tf-production-gap-audit/research/tcom-narrative-skeleton-20261118.md)（Prop 1–3 证明 v2 已完成：Astra 撰写，Claude 与 agy 独立核查，修订后复核通过，剩 2(d) 单帧一处已声明的缺口；11-20 已编译 12 页，含秩注记；[证明与核查](.trellis/tasks/09-22-tf-production-gap-audit/research/proofs-20261119/review-divergence-20261119.md)）；[4 篇 2026 预印本源码核对](.trellis/tasks/09-22-tf-production-gap-audit/research/recent-preprints-verification-20261118.md)。论文定位与科学验收待 Eric 定。
- 理论来源（11-10/11，写命题前必读）：[Fable 对话](.trellis/tasks/09-22-tf-production-gap-audit/research/fable-idea-dialogue.md)（拆分不变性、接纳定律及间隔更正）；[Astra 对话](.trellis/tasks/09-22-tf-production-gap-audit/research/astra-idea-dialogue.md)（式 3/8–10/12–14 决策边界定理链及末尾五个漏洞）；机器核验 [phantom_schur_audit_20261111.py](.trellis/tasks/09-22-tf-production-gap-audit/research/phantom_schur_audit_20261111.py) / [.json](.trellis/tasks/09-22-tf-production-gap-audit/research/phantom_schur_audit_20261111.json)。
- 11-11 deinlab 新帧块对照与方向 A 2×2（探索性，整数时延）：[配对结果与局限](.trellis/tasks/09-22-tf-production-gap-audit/research/deinlab-receiver-screens-20261111.md)。
- 11-18 写稿前收口实证，主线新仿真至此停止（三张 draft 卡见下方第 6 项）。
- 开放线索（半盲重放完成，已于 11-19 接受）：幻影接纳定律的 M1/M2 冻结判据均为 SUPPORTED，覆盖 94.58%，A2 AUC .999385，窗口内外 A2 幻影率差 +21.98 pp。
  A2 与 A1c 的中位校准相对误差分别为 0.80% 和 90.03%。[res-20261118-06](research-assets/res-20261118-06.md)（已接受 11-19）。
- 11-19 过夜全自动推进（Eric 授权，Claude 代为冻结与启动；结果卡已于 11-19 收官时接受，见[收官验收包](.trellis/tasks/09-22-tf-production-gap-audit/research/wrapup-acceptance-20261119.md)）：[过程日志](.trellis/tasks/09-22-tf-production-gap-audit/research/autonomous-run-20261119.md)。
- 11-19 ρ 扫描（新帧 5400–5799，冻结后运行）：P1、P2、P3 均成立。`CODELAY` 相对 F0 的优势在 ρ = .30 比 .50 时更大，它自身在低导频比上也更好；各取最优点时领先 F0 约 1.1 dB。ρ = .25 不损失，ρ < .25 开始崩塌。U/.30 的穿越点已补齐。[res-20261119-06](research-assets/res-20261119-06.md)（已接受 11-19）。
- 11-18/19 野心探索：[综合稿](.trellis/tasks/09-22-tf-production-gap-audit/research/ambition-synthesis-20261118.md)（§6 Gemini 第三轮核对，§7 现行优先级）。受控扫描任务 `.trellis/tasks/11-18-ratio-sweep`：
  v2（强制漏检）主跑完成：P3 SUPPORTED（`CODELAY` 不翻转），P2/P4 REFUTED（标量翻转点远低于闭式窗口）；事后审计显示弱径奖励被检测吸收，约降为模型的 1/4–1/2。[res-20261119-01](research-assets/res-20261119-01.md)（已接受 11-19，含更正）。

**研究（按优先级）**
1. SBL 排序反转（E-3/E-3b 中标量 Γ 反而更好）：领先候选是检测器增益接口（固定增益 vs 联合重估）与坐标增益更新不满足复制不变性，**仅探索性证据、未经前瞻确认**，论文只能写作候选机制。证据：[ledger-20261019 B1](.trellis/tasks/09-22-tf-production-gap-audit/research/ledger-20261019.md)、[复盘](.trellis/tasks/09-22-tf-production-gap-audit/research/retrospective-20261019-sbl-reversal.md)、`experiments/detector_gain_lead_20261019/`、[SBL 检测器](experiments/sbl_joint_detector_20261019/SUMMARY.md)、[三模式](experiments/sbl_three_mode_20261020/SUMMARY.md)、冻结回放系列（[SUMMARY](experiments/sbl_freeze_replay_20261020/SUMMARY.md)、[RESTART_POINT](experiments/sbl_freeze_replay_20261020/RESTART_POINT_SUMMARY.md)、[TRAJECTORY](experiments/sbl_freeze_replay_20261020/TRAJECTORY_SUMMARY.md)、[REPRESENTATION](experiments/sbl_freeze_replay_20261020/REPRESENTATION_SUMMARY.md)、[GRAM_BLOCK](experiments/sbl_freeze_replay_20261020/GRAM_BLOCK_SUMMARY.md)、[GRAM_COHORT](experiments/sbl_freeze_replay_20261020/GRAM_COHORT_SUMMARY.md)、[GAMMA_ABLATION](experiments/sbl_freeze_replay_20261020/GAMMA_ABLATION_SUMMARY.md)、[FRESH_COHORT](experiments/sbl_freeze_replay_20261020/FRESH_COHORT_SUMMARY.md)、[UNIFORM_GAMMA](experiments/sbl_freeze_replay_20261020/UNIFORM_GAMMA_SUMMARY.md)）、[Opus 评审核查](.trellis/tasks/10-20-sbl-freeze-replay/research/claude-opus55-review.md)、[定位稿](.trellis/tasks/10-20-sbl-freeze-replay/research/novelty-positioning.md)及[核查](.trellis/tasks/10-20-sbl-freeze-replay/research/novelty-positioning-review.md)、[operator-mapping](.trellis/tasks/10-20-sbl-freeze-replay/research/operator-mapping.md)。逐条历史见 STATE-history.md“研究”第 1 项。若该机制经前瞻确认，已验收的 res-20261017-03 解读第 2、4 条及 res-20261017-02 第 4 条的收窄须显式更正。11-18 旧键诊断（[草案 v2](.trellis/tasks/09-22-tf-production-gap-audit/research/split-invariance-sbl-prospective-DRAFT-20261118.md)，[RESULTS](experiments/sbl_split_diagnostic_20261118/out/deinlab_main_retry/RESULTS.md)）：`fixed`/`eG` 对精确复制严格不变、`point`/`joint` 不变 0/400；合并改算子 24%，按预定规则停止，第 4 句写作经验边界，机制未定。
   - 11-19 谱分解检验（重放，Claude 代冻结）：冻结判定为**干预层面支持**。只在 EM 中加亚分辨岭 u·Π_lo，就救回了全部差距（f_lo 1.06）；可分辨那一半不起作用；投影形状优于同迹岭 1.25 pp。
     11-18 的玩具否定是误杀。要写"统一"，须先在新帧上前瞻确认。[res-20261119-02](research-assets/res-20261119-02.md)（已接受 11-19）。
   - 11-19 前瞻检验（新帧 4400–4599，冻结后运行）：三层判定（机制、操作、联合）均为 supported。同一个谱拆分在 SBL 与 CSTATE 中决定相反两半的失败，Γ + u·Π_lo 在两边都不失败；SBL 中标量仍最好；P1 没有真实同延径对，冲突项未测。
     [res-20261119-03](research-assets/res-20261119-03.md)（已接受 11-19）；骨架第 4 句已并入 v1.3（[修订草稿](.trellis/tasks/09-22-tf-production-gap-audit/research/skeleton-revision-drafts-20261119.md)）。
   - 11-19 双径冲突检验（MIXED8 新帧）：冻结判定为"不确定"，但机制已经出现：Γ_U 在真实近同延双径上少解析一部分，FER 代价未定。操作层的结论收窄为按阶段放置；机制层不受影响。
     [res-20261119-04](research-assets/res-20261119-04.md)（已接受 11-19）。剩余差距检验（新帧 4800–4999）：冻结判定为"不确定"，K′ 补回 .66、M 补回 .52，都没能证明过半；两者同时改（KM′）与标量持平，为次要读数。[res-20261119-05](research-assets/res-20261119-05.md)（已接受 11-19）。
   - 11-19 可辨识度门控通过旧帧筛查。初始 SBL 网格的选模结果见报告，门控用于实际接收后的表现仍待验证。[SCREEN](experiments/gate_screen_20261119/SCREEN.md)
   - 11-19 门控新帧配对检验（冻结后运行）：联合判定 supported。同一条可辨识度规则在交换阶段几乎不触发（等于 CD），在 SBL 中比 S-lo 多 +0.46 pp [0.10, 0.83]，在 1 pp 裕量内但可测地更差。
     [res-20261119-07](research-assets/res-20261119-07.md)（draft，待 Eric 验收）。
   - 11-19/20 交换预算检验（冻结后运行，三方收敛的前瞻预言）：ρ = .15 时交换 2 → 4 多救回 5.2 pp，ρ = .30（余量匹配）不变，三标签均成立；最优 ρ 仍为 .30。[res-20261119-08](research-assets/res-20261119-08.md)（draft）。
   - 11-20 网格 η 双向预言（冻结后运行）："一个旋钮放大两种相反失败"未成立：交换方向成立但仅 +1.6 pp；SBL 的"反向"由 η = 8 时标量不收敛驱动。不进正文。[res-20261119-09](research-assets/res-20261119-09.md)（draft）。
   - 开放线索（事后探索，未预注册）：单帧 logloss 作 FER 代理（AUC .985/.996，SBL 参照管线），见 [POSTHOC](experiments/sbl_freeze_replay_20261020/LOGLOSS_MI_POSTHOC.md)。
2. 槽位失配确认实验（可选附录项，不阻塞写稿）：先改协议（帧 10000–10999；Q2 改为同批单元配对），冻结前做外部设计评审，再选最小/完整范围（任务 `.trellis/tasks/10-19-slot-mismatch`；[POSTHOC_CHECKS](experiments/slot_mismatch_20261019/POSTHOC_CHECKS.md)）。
   - 11-18 Gate 1 已过（Eric：完整范围、40 核时上限，[决定与三方分歧](.trellis/tasks/10-19-slot-mismatch/research/gate1-divergence.md)）；待 Sol 按 `research/codex-sol-freeze-phase2-brief.md` 冻结并启动主跑。三方先验同源于 10-19 试跑，均倾向 PERSISTENT（骨架"挤占"句将按预注册映射改写）。
   - 11-18 Phase 3 主跑完结，Q2 冻结判定 MIXED，详见 [res-20261118-04](research-assets/res-20261118-04.md)（已接受 11-19；论文措辞待定）。
3. 推广实验（可选附录项）：σ² 未知、指数 PDP、16-QAM（可并入第 2 项的单格）；P_cap 已由第 2 项完成；σ̂² 单帧估计退化约 1 dB，11-18 立任务 `.trellis/tasks/11-18-sigma2-dd`（判决导向估计）。
   - 11-18 冻结主跑判为 DEGRADED，Δ_DD +1.643 dB [1.462, 1.838]，见 [res-20261118-05](research-assets/res-20261118-05.md)（已接受 11-19）。**Eric 11-19 定**：主结果用已知 σ²，单帧矩估计作稳健性表，不采用判决导向估计，局限节说明。
   - 11-19 agy 秩推论（同延方差接口所需的最小线性摘要数 = rank(|W|^⊙2)）：Eric 定"交 Astra 核对，通过则作 Prop 1 注记"；Astra 证明成立（完整同延核、共同整数时延），已作为注记写入证明 v2 与骨架 Prop 1（[核对](.trellis/tasks/09-22-tf-production-gap-audit/research/rank-corollary-astra-20261119.md)）。

**论文**
4. Related work 补引并收紧表述：按[四篇 2026 文献源码核对报告](.trellis/tasks/09-22-tf-production-gap-audit/research/recent-preprints-verification-20261118.md)正面回应 Y. Luo TCOM'26（`2607.18881`）、Q. Luo `2610.41997`、Cao WCNC'26（`2602.10438`）、Priya `2608.12524` §IV-C；补引 Wang et al. TCOM 2022（期望 Gram 增益更新标为标准做法，整数 DD 格点上不确定度项精确对角）、Ouchikh ICASSP 2022、SBR（Soussen 2011）、Ament–Gomes 2021、Nannuru、Prasad TSP'14（以“正交整数格点字典 vs 连续 Doppler 字典”取代笼统的“OFDM 标量精确”）、Yin TWC'24 更正；`CODELAY` 写作结构极简性（总不确定度标量乘同延迟核）而不宣称重开提速；投稿前 citation audit。
   - 11-18 新颖性定位稿 v2（DRAFT，已过 Gemini 审查，待 Eric 定稿；幻影病理改归为"软信息对角扩展"的失败）：[novelty-positioning-20261118](.trellis/tasks/09-22-tf-production-gap-audit/research/novelty-positioning-20261118.md)；Astra 核验（[astra-producer-consumer-20261118](.trellis/tasks/09-22-tf-production-gap-audit/research/astra-producer-consumer-20261118.md)）：Prop 1 异方差同延迟精确已证（Claude 复核），|d|=1 可共振；生产者–消费者命题近乎定义性，不升级第 4 句。
5. 写作口径：接收机写作"P 已知（作路径上限）"（[res-20261016-01 更正](research-assets/res-20261016-01.md)）；`L-hard` 写作"Luo-style on-grid 移植"。

**待用户验收 / 决定**
6. 主线收口卡（11-18 三张已于 11-19 收官接受）：[res-20261118-01](research-assets/res-20261118-01.md)（首步六格归因）、[res-20261118-02](research-assets/res-20261118-02.md)（低 FER 稀疏双径筛查）、[res-20261118-03](research-assets/res-20261118-03.md)（闭式 `CODELAY` 定型与同帧 Luo 式 SBL 对比及计时）；跨估计器线遗留 draft 卡：[res-20261017-04](research-assets/res-20261017-04.md)、[res-20261018-01](research-assets/res-20261018-01.md)、[-02](research-assets/res-20261018-02.md)、[-03](research-assets/res-20261018-03.md)、[-04](research-assets/res-20261018-04.md)。
7. 新颖性判定待审阅：`.trellis/tasks/archive/2026-10/10-17-codelay-novelty/research/novelty-verdict.md`。
8. 任务 `10-19-rank-inversion-posthoc`、`11-18-codelay-sbl-stage3` 待验收后归档；`10-19-generator-snr-audit` 已完成可归档。
# Idea funnel：AFDM-channel-estimation（v3，Eric 2026-11-30 批准）

协议见 `~/projects/personal-ai-workflow/skills/idea-funnel/SKILL.md`；门槛只在 [GATES.md](GATES.md)。另有看板 [BOARD.md](BOARD.md)、问题题单 [PROBLEMS.md](PROBLEMS.md)、教训 [LESSONS.md](LESSONS.md)。11-30 之前的全文在 [archive/FUNNEL-v2-20261130.md](archive/FUNNEL-v2-20261130.md)，只读；下文每节标注出自旧文的哪一节。

## 目标与范围（旧「领域与目标」）
- 两档目标见 GATES.md 开头：A 档是中上 Trans，S 档是惊喜。
- 范围：高机动双色散与多天线物理层，波形不限（AFDM、AFDM-ISAC、NTN-OFDM、DFT-s-OFDM、Zak-OTFS）。评测台默认同跑主流波形，谁优写谁。低轨卫星和 3GPP NTN 场景可以占一半以上，但默认已完成星历预补偿，不拿未补偿的裸频偏当稻草人。
- 已结案、不重开：左半场通用双色散切口（只剩 k01+k02 的弯曲杂波脊生态位）；单链路基带接收与估计的神经网络；PROBLEMS 第三节标"证伪"的项。第三节里标"停放"的（如 bentpipe、K3）按各自写明的复活条件处理。

## 范围硬边界与品味（旧「品味与边界」）
- 不做：没有通信指标的纯雷达；纯测向和阵列几何；纯天线或波导硬件排程；与双色散、啁啾无关的独立射频校准。ISAC 卡必须同时考核通信和感知，并体现两者的真实耦合。
- 硬件：只做有明确数学模型的损伤（功放、量化、相噪）；器件特有的怪现象不碰。
- 真结合 vs 纯改符号：只把 $\mathbf{F}_N$ 换成 $\mathbf{A}$ 就跑通的，判为搬运；撞上 AFDM 真实结构耦合，并经模型重构、定制算法或专属紧界解决的，才算数。
- 不收初等小把戏：只重写已有关系、配平预算后跨不过任何账本的不收。真正减掉硬件维度、提升分集阶的极简结构除外。
- 正向锚点：看穿结构降算力 ≈ 借力破壁 ≳ 跨层倒挂 ≳ 去先验 ≈ 模型化硬件损伤 > 理论紧界与分界 ≳ 神经收发机 > 省开销。

## 出题输入（第 21 轮起；旧「出题起点铁律」）
- 起始比例（Eric 可调；健康读数按输入类型分开记）：约八成锚定已发表论文：点名一篇 SOTA 和它自述的局限，说明最强对手缺哪个信息；在该论文自己的参数范围里复现痛点（原图一个正常点要先复现对上）。复现不上、且原因在原文没写清设定时，记为"锚点不可用"：换锚点或转自由切口，不算草稿死因。
- 约两成自由切口：只按真值上限余量判。
- 出题前必读：`~/projects/personal-ai-workflow/skills/idea-funnel/METHODS.md`、[ABSTRACTION.md](ABSTRACTION.md)、[AFDM_LANDSCAPE.md](AFDM_LANDSCAPE.md)、STATE.md 的"待办与开放线索"、[否定台账](../.trellis/tasks/09-22-tf-production-gap-audit/research/discovery_negative_results_ledger.md)、research-assets/index.md。已在做或 Eric 已定的事不重提（以 STATE 为准）。

## 参数与适用范围（旧同名节）
- 本项目参数是随手定的基础设定，可以改；改了就在卡里写清改了什么、结论在什么范围成立，并点名受影响的卡。
- "现有参数不真实"本身不算价值；只在某个角落成立的降一档，在一段范围内都成立的升一档。
- 不用实测水声数据；主线的默认参数改不改由 Eric 定。

## 检验纪律（旧「杀卡与防灌水」「预注册四铁律」「长跑前快检」）
- 不改简单信道凑增益，不偷加未计价开销；省开销的题先比等净吞吐率的标准做法。
- 静态参数离线扫一遍就能定的，不算痛点；只有每帧在线选参、且暴力搜索太慢的，才进算力账。
- 多级快算法要同跑剥掉外壳的单级最简核，以及"粗步长 + 精扫"；精度在译码悬崖点核对。
- 跨波形比较先看"信道已知同噪臂"和"无额外失配起跑线臂"，按双重差分算增益。
- 评价口径按物理本质选：分集、硬件、检测、理论界类用未编码高 SNR 区或单遍接收；闭环、同步、通感类用编码 FER 加感知指标。
- PRE_REG 写明每条判据的假设和不过的后果，剔除失锁坏基线；冒烟和正式运行用不同种子。
- 宣称离散序列、排程或波束相位构造优于启发式的卡，L2 前先用 `evolve_cli.py` 或无约束爬山直接优化同一目标，作为对手。
- 上 deinlab 前交另一家族的模型做 ≤3 分钟快检：基线是否按 GATES 第 1 节配平；有没有失锁坏基线；有没有偷读真 σ²、真比特或真发射符号；随机数是否对齐、跨帧回声是否用了线性卷积；正负号和能量归一。指出的符号错误必须用 5 行数值玩具复算确认。

## 记录与教训（旧「失败反思与提炼」）
- 每丢一个草稿、杀一张卡，当场往本 runner 的 `runs-*.md` 写一行教训并提交。有探针数字的草稿，另在 [dropped.md](dropped.md) 记一行（日期、runner、标题、死因、探针路径），查重时与看板一起查。
- 在 ≥2 张不同卡上重复出现的教训，写进 LESSONS.md：一行一条，附证据卡号和命中次数；受大小上限约束，加一条就删或合并一条。
- 要改协议或本文件的教训，写进 runs 的"规则候选（待 Eric）"，由 Eric 批。

## 轮次与预算（旧同名节）
- 每个 runner 每轮约 8 小时；连续 6 个探针草稿没有新卡，就换子题。
- L2 单次 ≤5 CPU 核时；神经卡在 deinlab 用单卡 GPU ≤25 分钟。超出的停放，写明 `需长仿真：<内容、估计核时>`。
- 深度核查：用本项目数字推导或估算（≤30 秒 NumPy 探针核对量级）；至少 3 篇真正打开过的最接近工作；一个具名的最便宜致命检验。
- 同一个开放问题每轮最多约 5 张卡；同一机制换场景只算一张。只有评审或 L2 点名了"解决后会改变设计决定"的缺口才长子卡，子卡写 `parent:`。
- 标题 ≤26 个汉字，`funnel.py` 会检查。

## 在哪里跑（旧同名节）
- runner、工作树、模型分工和本轮任务都写在当轮提示 `prompts/round-<n>.md` 里；当轮提示不得重写门槛。开轮从 main 同步规则文件、`cards/` 和当轮提示，不单取 BOARD.md（它由 cards 生成），再在本分支跑 `funnel.py board`。
- 远程运行遵守项目 CLAUDE.md：在 deinlab 的 `/data/guoyikun/tmp/funnel_<runner>_r<n>/` 下，用 `g_funnel_*` 命名 tmux，跑 GPU 前先看 `nvidia-smi`，整机留约 16 核。本机只做 ≤30 秒的估算。草稿在杀与留之间、本机精度分不清时，可在 deinlab 跑一次 ≤10 核分钟的探针（不需卡片和快检，记在 runs 里）；它只决定建不建卡，不作通过的证据。
- 跨家族评审：L2 前的第 6 步查新和 L2 后的第 8 步终审都交另一家族的模型；同家族兜底只能 KILL 或 REVISE。具体派给谁见当轮提示。
- 镜像 `Ericjiang2/afdm-sp`：每轮开始前由 Claude 运行 `sync.sh`；云端只写 `funnel/*` 分支上的 `ideas/`。
- 每张卡的第一行筛选记录写明赛道和账本（`[传统-纯通信] 账本：…`）。账本建卡时写死；事后换账本按收窄处理（GATES §5：交 Eric，每卡一次）。

## 工具（旧「第 7 轮原生工具链」）
- 文献检索：`python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/search_papers.py --query "<关键词>" --start-year 2022 --end-year 2026 --max-papers 10 --sources open_alex crossref`；要查预印本时加 `arxiv`。
- 全文提取：`CLAUDE_PROJECT_DIR="$HOME/.cache/idea-funnel/pdf_cache" bash ~/.codex/skills/scoop-check/scripts/fetch_paper.sh "<PDF_URL>" "<slug>"`（缓存目录，不入库）。
- 构造类对手：`~/.local/share/uv/tools/openevolve/bin/python ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/evolve_cli.py <initial.py> <eval.py> -i 10 -o ~/.cache/idea-funnel/evolve_<slug> --backend agy|codex|claude`。
Current task: (none)
Source: none

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '1062,1193p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
exec
/bin/zsh -lc "nl -ba l2_I-20261205-g01.py | sed -n '1194,1395p'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
  1062	        per_algo = {}
  1063	        for a in algos_e2:
  1064	            r = rec[a]
  1065	            per_algo[a] = dict(
  1066	                mean_ms=float(np.mean(r["t"])), std_ms=float(np.std(r["t"])),
  1067	                mean_ncrb_db=float(np.mean(r["ncrb"])),
  1068	                mean_arc_mse_db=float(np.mean(r["arc"])) if r["arc"] else None,
  1069	                mean_ser=float(np.mean(r["ser"])), mean_viol=float(np.mean(r["viol"])),
  1070	                feas_rate=float(np.mean(r["feas"])),
  1071	                mean_evals=float(np.mean(r["evals"])), mean_macs=float(np.mean(r["macs"])),
  1072	            )
  1073	        exp2_summary[sname] = dict(
  1074	            config=dict(Nt=Nt, Nr=Nr, K=K, L=L, P=P, sep_eps=sep_eps, rho_t=rt, rho_r=rr, t_pre_ms=pre["t_pre_ms"]),
  1075	            per_algo=per_algo,
  1076	            speedup_vs_KW=sp_kw, speedup_vs_KW_cold=sp_kw_cold,
  1077	            speedup_vs_SS_MMCF=sp_ss, speedup_vs_SS_MMCF_cold=sp_ss_cold,
  1078	            mac_ratio_vs_KW=per_algo["KW_Batch_ADMM_BB"]["mean_macs"] / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
  1079	            mac_ratio_vs_SS=per_algo["SS_Lin26_MMCF_MatFree"]["mean_macs"] / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
  1080	            mac_ratio_vs_Pub_est=(per_algo["SS_Lin26_MMCF_MatFree"]["mean_evals"] * macs_per_eval("Pub_Lin26_MMCF", Nt, Nr, K, L)) / per_algo["DS_Loewner_ADMM_BB"]["mean_macs"],
  1081	        )
  1082	        exp2_raw[sname] = {a: dict(t=rec[a]["t"], ncrb=rec[a]["ncrb"], feas=rec[a]["feas"]) for a in algos_e2}
  1083	        print(
  1084	            f"  {sname:20s}: DS={per_algo['DS_Loewner_ADMM_BB']['mean_ms']:6.2f}ms | "
  1085	            f"vs KW={sp_kw['point']:5.2f}x [{sp_kw['ci_lo']:.2f}, {sp_kw['ci_hi']:.2f}] | "
  1086	            f"vs SS={sp_ss['point']:5.2f}x [{sp_ss['ci_lo']:.2f}, {sp_ss['ci_hi']:.2f}] | "
  1087	            f"nCRB={per_algo['DS_Loewner_ADMM_BB']['mean_ncrb_db']:+.2f}dB feas={per_algo['DS_Loewner_ADMM_BB']['feas_rate']:.2f}",
  1088	            flush=True,
  1089	        )
  1090	
  1091	    # --- EXP 3: Design-Changing Finite-Frame 1-Bit Arcsin Coherence Breakdown ---
  1092	    print(f"\n[3/4] Exp 3: Finite-Frame Power Allocation & 1-Bit Arcsin Breakdown (seeds={n_exp3_seeds}, MC={n_exp3_mc})...", flush=True)
  1093	    exp3_summary = {}
  1094	    rng_mc = np.random.default_rng(90000)
  1095	    for tag, Nt, Nr, L in [("8x8_L16", 8, 8, 16), ("16x16_L20", 16, 16, 20)]:
  1096	        F_sub_tag, t_offline_dft = min_coherence_dft_subset(Nt, L)
  1097	        exp3_summary[tag] = dict(offline_dft_subset_ms=t_offline_dft)
  1098	        for rt in [0.0, 0.50, 0.85, 0.95]:
  1099	            Phi_T = make_corr(Nt, rt)
  1100	            Phi_R = make_corr(Nr, 0.5)
  1101	            pre = precompute_ds(Phi_T, Phi_R)
  1102	            exp3_summary[tag][f"rho_{rt:.2f}"] = {}
  1103	            for snr_db in [20, 30, 40]:
  1104	                sv2 = 1.0 / (10.0 ** (snr_db / 10.0))
  1105	                do_mc = n_exp3_mc if snr_db == 30 else 0
  1106	                X_eq, t_eq = eqslot_wf(pre, L, 1.0, sv2, F_sub=F_sub_tag)
  1107	                c_eq, _ = crb_et_ds(X_eq, pre, sv2)
  1108	                a_eq, m_eq = exact_arcsin_and_mc(X_eq, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)
  1109	
  1110	                # Full TD-ES on ALL cells
  1111	                X_td, Lt_alloc = tdes_unequal_slot(pre, L, 1.0, sv2)
  1112	                c_td, _ = crb_et_ds(X_td, pre, sv2)
  1113	                a_td, m_td = exact_arcsin_and_mc(X_td, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)
  1114	
  1115	                # QU-InfRes (Lin'26 Baseline II: both spread and concentrated variants)
  1116	                X_qs, X_qc = qu_infres_wf(pre, L, 1.0, sv2, F_sub=F_sub_tag)
  1117	                a_qs, _ = exact_arcsin_and_mc(X_qs, Phi_T, Phi_R, sv2, mc_trials=0)
  1118	                a_qc, _ = exact_arcsin_and_mc(X_qc, Phi_T, Phi_R, sv2, mc_trials=0)
  1119	
  1120	                # LinOpt over n_exp3_seeds independent random initializations (4000..4019), MC on ALL at 30dB!
  1121	                c_lo_l, a_lo_l, m_lo_l = [], [], []
  1122	                for s_idx in range(n_exp3_seeds):
  1123	                    X_lo = linopt_sensing_only(pre, L, 1.0, sv2, seed=4000 + s_idx)
  1124	                    c_lo, _ = crb_et_ds(X_lo, pre, sv2)
  1125	                    a_lo, m_lo = exact_arcsin_and_mc(
  1126	                        X_lo, Phi_T, Phi_R, sv2,
  1127	                        mc_trials=(max(200, do_mc // 4) if do_mc > 0 else 0), rng=rng_mc,
  1128	                    )
  1129	                    c_lo_l.append(10.0 * np.log10(c_lo / pre["tr_Caa"]))
  1130	                    a_lo_l.append(a_lo)
  1131	                    if m_lo is not None:
  1132	                        m_lo_l.append(m_lo)
  1133	
  1134	                entry = dict(
  1135	                    eq_online_ms=t_eq,
  1136	                    eq_lin_db=10.0 * np.log10(c_eq / pre["tr_Caa"]), eq_arc_db=a_eq, eq_mc_db=m_eq,
  1137	                    tdes_lin_db=10.0 * np.log10(c_td / pre["tr_Caa"]), tdes_arc_db=a_td, tdes_mc_db=m_td, tdes_Lt=Lt_alloc,
  1138	                    qu_spread_arc_db=a_qs, qu_conc_arc_db=a_qc,
  1139	                    linopt_lin_db=float(np.mean(c_lo_l)), linopt_arc_db=float(np.mean(a_lo_l)),
  1140	                    linopt_arc_std=float(np.std(a_lo_l)), linopt_arc_raw=a_lo_l,
  1141	                    linopt_mc_db=float(np.mean(m_lo_l)) if m_lo_l else None,
  1142	                    eq_gain_over_linopt_arc_db=float(np.mean(a_lo_l) - a_eq),
  1143	                    eq_gain_over_tdes_arc_db=float(a_td - a_eq),
  1144	                )
  1145	                exp3_summary[tag][f"rho_{rt:.2f}"][f"snr_{snr_db}"] = entry
  1146	                if snr_db == 30:
  1147	                    print(
  1148	                        f"  [{tag:9s} rho={rt:.2f} 30dB] EqWF={a_eq:+.2f}dB(MC:{m_eq:+.2f}, {t_eq:.2f}ms) | "
  1149	                        f"LinOpt={entry['linopt_arc_db']:+.2f}dB(MC:{entry['linopt_mc_db']:+.2f}) | "
  1150	                        f"TDES={a_td:+.2f}dB(MC:{m_td:+.2f}) | QU_conc={a_qc:+.2f}dB | "
  1151	                        f"Gain vs LinOpt={entry['eq_gain_over_linopt_arc_db']:+.2f}dB, vs TDES={entry['eq_gain_over_tdes_arc_db']:+.2f}dB",
  1152	                        flush=True,
  1153	                    )
  1154	
  1155	    # --- EXP 4: Fair Point-Target PT Collapse & Actual L=64 AFDM/OFDM 1-Bit TD Solve ---
  1156	    print(f"\n[4/4] Exp 4: Fair Point-Target PT Collapse & L=64 AFDM/OFDM 1-Bit TD ISAC Solve...", flush=True)
  1157	    pt_summary = {}
  1158	    for pt_name, Nt, Nr, L, n_pairs, s_base in [
  1159	        ("PT_16x16_L20", 16, 16, 20, n_pt_16, 5000),
  1160	        ("PT_16x32_L32", 16, 32, 32, n_pt_32, 5100),
  1161	    ]:
  1162	        t_nv_l, t_fs_l, errs = [], [], []
  1163	        # Symmetric warmup
  1164	        Xw = np.ones((Nt, L), dtype=np.complex128) / np.sqrt(Nt * L)
  1165	        crb_pt_naive(Xw, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1166	        crb_pt_fast(Xw, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1167	        for i in range(n_pairs):
  1168	            rng_p = np.random.default_rng(s_base + i)
  1169	            X = rng_p.standard_normal((Nt, L)) + 1j * rng_p.standard_normal((Nt, L))
  1170	            X /= np.linalg.norm(X)
  1171	            # Alternate order (Latin square)
  1172	            if i % 2 == 0:
  1173	                t0 = time.perf_counter()
  1174	                cn = crb_pt_naive(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1175	                tn = (time.perf_counter() - t0) * 1000.0
  1176	                t0 = time.perf_counter()
  1177	                for _ in range(20):
  1178	                    cf = crb_pt_fast(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1179	                tf = (time.perf_counter() - t0) * 1000.0 / 20.0
  1180	            else:
  1181	                t0 = time.perf_counter()
  1182	                for _ in range(20):
  1183	                    cf = crb_pt_fast(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1184	                tf = (time.perf_counter() - t0) * 1000.0 / 20.0
  1185	                t0 = time.perf_counter()
  1186	                cn = crb_pt_naive(X, Nr, np.deg2rad(30.0), 1.0, 1e-3)
  1187	                tn = (time.perf_counter() - t0) * 1000.0
  1188	            t_nv_l.append(tn)
  1189	            t_fs_l.append(tf)
  1190	            errs.append(abs(cn - cf) / abs(cn))
  1191	        sp_pt = paired_speedup_ci(t_nv_l, t_fs_l)
  1192	        pt_summary[pt_name] = dict(
  1193	            n_pairs=n_pairs, speedup=sp_pt, max_rel_err=float(np.max(errs)),

 succeeded in 0ms:
  1194	            raw_naive_ms=t_nv_l, raw_fast_ms=t_fs_l,
  1195	        )
  1196	        print(f"  {pt_name} (n={n_pairs}): Naive={sp_pt['base_mean_ms']:.2f}ms vs Fast={sp_pt['prop_mean_ms']:.4f}ms ({sp_pt['point']:.0f}x), max_err={np.max(errs):.2e}", flush=True)
  1197	
  1198	    # Actual L=64 Multi-Carrier AFDM & OFDM 1-Bit Time-Domain ISAC Optimization (Nt=16, Nr=32, K=4, L=64)
  1199	    L_mc, Nt_mc, Nr_mc, K_mc = 64, 16, 32, 4
  1200	    pre_mc = precompute_ds(make_corr(Nt_mc, 0.5), make_corr(Nr_mc, 0.5))
  1201	    n_idx = np.arange(L_mc)
  1202	    c1_afdm = 5.0 / (2.0 * L_mc)
  1203	    c2_afdm = 1.0 / (2.0 * L_mc * np.pi)
  1204	    # Exact unitary IDAFT: s = Lambda_{c1}^H F^H Lambda_{c2}^H x  (and DAFT: x = Lambda_{c2} F Lambda_{c1} s)
  1205	    lam_c1 = np.exp(1j * 2.0 * np.pi * c1_afdm * (n_idx ** 2))
  1206	    lam_c2 = np.exp(1j * 2.0 * np.pi * c2_afdm * (n_idx ** 2))
  1207	
  1208	    def idaft_rows(X_dom):
  1209	        return (np.fft.ifft(X_dom * lam_c2.conj()[None, :], axis=1) * np.sqrt(L_mc)) * lam_c1.conj()[None, :]
  1210	
  1211	    def daft_rows(S_td):
  1212	        return (np.fft.fft(S_td * lam_c1[None, :], axis=1) / np.sqrt(L_mc)) * lam_c2[None, :]
  1213	
  1214	    def iofdm_rows(X_dom):
  1215	        return np.fft.ifft(X_dom, axis=1) * np.sqrt(L_mc)
  1216	
  1217	    def ofdm_rows(S_td):
  1218	        return np.fft.fft(S_td, axis=1) / np.sqrt(L_mc)
  1219	
  1220	    # Solve actual L=64 multi-carrier 1-bit TD ISAC where SEP constraint is in DAFT/FD domain
  1221	    # and 1-bit ADC observes the actual time-domain waveform S_td = U^H X_dom!
  1222	    # Notice: since H_k is flat across subcarriers (per-antenna flat channel H @ S_td),
  1223	    # transforming U_dom = H @ X_dom = (H @ S_td) U -> optimize directly in S_td with SEP projection in transform domain!
  1224	    mc_res = {}
  1225	    for wname, fwd_to_td, adj_to_dom in [("AFDM", idaft_rows, daft_rows), ("OFDM", iofdm_rows, ofdm_rows)]:
  1226	        t_list, crb_list, papr_list, feas_list = [], [], [], []
  1227	        for i in range(n_mc_l64):
  1228	            blk = make_isac_block(Nt_mc, Nr_mc, K_mc, L_mc, L_mc / 20.0, 30.0, 1e-2, 0.5, 0.5, seed=5200 + i)
  1229	            H, s_t, a_t, b_t, gam, P, sv2 = blk["H"], blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"], blk["P"], blk["sv2"]
  1230	            tol_res = 1e-4 * P
  1231	            t0 = time.perf_counter()
  1232	            S_td = blk["X0"].copy()
  1233	            Lam_dom = np.zeros((K_mc, L_mc), dtype=np.complex128)
  1234	            rho = 1.0
  1235	            U_dom, d_opt = init_u_lin26(H, adj_to_dom(S_td), s_t, a_t, b_t, gam)
  1236	            st = 1e-2
  1237	            for out in range(60):
  1238	                Rt_td = fwd_to_td(U_dom - Lam_dom)
  1239	                fc, gc = crb_et_ds(S_td, pre_mc, sv2)
  1240	                rm = H @ S_td - Rt_td
  1241	                fcur = fc + rho * float(np.real(np.vdot(rm, rm)))
  1242	                gcur = gc + rho * (H.conj().T @ rm)
  1243	                if out == 0:
  1244	                    st = 0.05 / (np.linalg.norm(gcur) + 1e-8)
  1245	                for _ in range(4):
  1246	                    accepted = False
  1247	                    for _ in range(8):
  1248	                        Sn = S_td - st * gcur
  1249	                        nrm = np.linalg.norm(Sn)
  1250	                        if nrm > np.sqrt(P):
  1251	                            Sn *= np.sqrt(P) / nrm
  1252	                        fcn, gcn = crb_et_ds(Sn, pre_mc, sv2)
  1253	                        rn = H @ Sn - Rt_td
  1254	                        fn = fcn + rho * float(np.real(np.vdot(rn, rn)))
  1255	                        dS = Sn - S_td
  1256	                        if fn <= fcur + 1e-4 * 2.0 * float(np.real(np.vdot(gcur, dS))) + 1e-12:
  1257	                            gn = gcn + rho * (H.conj().T @ rn)
  1258	                            dd = float(np.real(np.vdot(dS, gn - gcur)))
  1259	                            if dd > 1e-14:
  1260	                                st = float(np.clip(float(np.real(np.vdot(dS, dS))) / dd, 1e-6, 1e3))
  1261	                            rel_step = float(np.linalg.norm(dS) / (np.linalg.norm(S_td) + 1e-12))
  1262	                            S_td, fcur, gcur = Sn, fn, gn
  1263	                            accepted = rel_step >= 1e-4
  1264	                            break
  1265	                        st *= 0.4
  1266	                    if not accepted:
  1267	                        break
  1268	                X_dom = adj_to_dom(S_td)
  1269	                U_dom, d_opt = exact_ud_vec(H, X_dom, Lam_dom, s_t, a_t, b_t, gam)
  1270	                rp = H @ X_dom - U_dom
  1271	                Lam_dom += rp
  1272	                rsq = float(np.real(np.vdot(rp, rp)))
  1273	                if rsq <= tol_res and out >= 5:
  1274	                    break
  1275	                rho_new = min(rho * 1.25, 100.0)
  1276	                if rho_new != rho:
  1277	                    Lam_dom *= (rho / rho_new)
  1278	                    rho = rho_new
  1279	            dt_ms = (time.perf_counter() - t0) * 1000.0
  1280	            cf, _ = crb_et_ds(S_td, pre_mc, sv2)
  1281	            viol = sep_violation(H, adj_to_dom(S_td), d_opt, s_t, a_t, b_t)
  1282	            slot_p = np.sum(np.abs(S_td) ** 2, axis=0)
  1283	            papr = 10.0 * np.log10(np.max(slot_p) / np.mean(slot_p))
  1284	            t_list.append(dt_ms)
  1285	            crb_list.append(10.0 * np.log10(cf / pre_mc["tr_Caa"]))
  1286	            papr_list.append(float(papr))
  1287	            feas_list.append(float((rsq <= tol_res) and (viol <= 5e-3)))
  1288	        mc_res[wname] = dict(
  1289	            mean_ms=float(np.mean(t_list)), mean_ncrb_db=float(np.mean(crb_list)),
  1290	            mean_papr_db=float(np.mean(papr_list)), feas_rate=float(np.mean(feas_list)),
  1291	        )
  1292	        print(f"  Multi-carrier L=64 {wname} 1-bit TD ISAC (n={n_mc_l64}): {mc_res[wname]['mean_ms']:.2f}ms, nCRB={mc_res[wname]['mean_ncrb_db']:+.2f}dB, PAPR={mc_res[wname]['mean_papr_db']:.2f}dB, feas={mc_res[wname]['feas_rate']:.2f}", flush=True)
  1293	
  1294	    # --- EXPLICIT PRE-REGISTERED VERDICT EVALUATION (1-to-1 with PREDICTIONS v2) ---
  1295	    verdicts = None
  1296	    if not args.smoke:
  1297	        c1_e1_ok = bool(
  1298	            exp1_summary["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] <= exp1_summary["Pub_Lin26_MMCF"]["mean_ncrb_db"] + 0.2
  1299	            and exp1_summary["DS_Loewner_ADMM_BB"]["mean_arc_mse_db"] <= exp1_summary["Pub_Lin26_MMCF"]["mean_arc_mse_db"] + 0.2
  1300	            and exp1_summary["DS_Loewner_ADMM_BB"]["mean_ser"] <= 1.5e-2
  1301	            and exp1_summary["DS_Loewner_ADMM_BB"]["feas_rate"] >= 0.95
  1302	            and exp1_speedups["DS_vs_Pub_Lin26"]["point"] >= 100.0
  1303	            and exp1_speedups["DS_vs_Pub_Lin26"]["ci_lo"] >= 80.0
  1304	        )
  1305	        c1_e2_details = {}
  1306	        c1_e2_ok = True
  1307	        for sname, sdata in exp2_summary.items():
  1308	            pa = sdata["per_algo"]
  1309	            acc_ok = bool(
  1310	                abs(pa["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] - pa["KW_Batch_ADMM_BB"]["mean_ncrb_db"]) <= 0.05
  1311	                and pa["DS_Loewner_ADMM_BB"]["mean_ncrb_db"] <= pa["SS_Lin26_MMCF_MatFree"]["mean_ncrb_db"] + 0.2
  1312	                and pa["DS_Loewner_ADMM_BB"]["feas_rate"] >= 0.95
  1313	            )
  1314	            ss_ok = bool(sdata["speedup_vs_SS_MMCF"]["point"] >= 2.0 and sdata["speedup_vs_SS_MMCF"]["ci_lo"] >= 1.5)
  1315	            if sname.startswith(("S1_", "S2_")):
  1316	                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 1.8 and sdata["speedup_vs_KW"]["ci_lo"] >= 1.5)
  1317	            elif sname.startswith(("S3_", "S4_")):
  1318	                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 2.5 and sdata["speedup_vs_KW"]["ci_lo"] >= 2.0)
  1319	            else:  # S5, S6 S-tier required!
  1320	                kw_ok = bool(sdata["speedup_vs_KW"]["point"] >= 5.0 and sdata["speedup_vs_KW"]["ci_lo"] >= 4.0)
  1321	            c1_e2_details[sname] = dict(acc_ok=acc_ok, ss_A_ok=ss_ok, kw_gate_ok=kw_ok)
  1322	            if not (acc_ok and ss_ok and kw_ok):
  1323	                c1_e2_ok = False
  1324	        pass_clause_1 = bool(c1_e1_ok and c1_e2_ok)
  1325	
  1326	        # Clause 2 (exact 1-to-1 with PREDICTIONS v2: rho=0.95, rho=0.0, rho=0.50, <2ms, MC verification!)
  1327	        e3_16_95 = exp3_summary["16x16_L20"]["rho_0.95"]["snr_30"]
  1328	        e3_8_95 = exp3_summary["8x8_L16"]["rho_0.95"]["snr_30"]
  1329	        e3_16_00 = exp3_summary["16x16_L20"]["rho_0.00"]["snr_30"]
  1330	        e3_16_50 = exp3_summary["16x16_L20"]["rho_0.50"]["snr_30"]
  1331	        e3_8_00 = exp3_summary["8x8_L16"]["rho_0.00"]["snr_30"]
  1332	        e3_8_50 = exp3_summary["8x8_L16"]["rho_0.50"]["snr_30"]
  1333	
  1334	        mc_errors = []
  1335	        for tag in ("8x8_L16", "16x16_L20"):
  1336	            for rt_k in ("rho_0.00", "rho_0.50", "rho_0.85", "rho_0.95"):
  1337	                cell = exp3_summary[tag][rt_k]["snr_30"]
  1338	                mc_errors.append(abs(cell["eq_mc_db"] - cell["eq_arc_db"]))
  1339	                mc_errors.append(abs(cell["tdes_mc_db"] - cell["tdes_arc_db"]))
  1340	                mc_errors.append(abs(cell["linopt_mc_db"] - cell["linopt_arc_db"]))
  1341	        max_mc_arc_err = float(max(mc_errors))
  1342	
  1343	        c2_details = dict(
  1344	            eq_time_ok=bool(e3_16_95["eq_online_ms"] < 2.0 and e3_8_95["eq_online_ms"] < 2.0),
  1345	            gain_16_linopt_ok=bool(e3_16_95["eq_gain_over_linopt_arc_db"] >= 0.75),
  1346	            gain_8_linopt_ok=bool(e3_8_95["eq_gain_over_linopt_arc_db"] >= 0.75),
  1347	            gain_16_tdes_ok=bool(e3_16_95["eq_gain_over_tdes_arc_db"] >= 1.50),
  1348	            gain_8_tdes_ok=bool(e3_8_95["eq_gain_over_tdes_arc_db"] >= 1.50),
  1349	            noninf_low_rho_ok=bool(
  1350	                e3_16_00["eq_gain_over_linopt_arc_db"] >= -0.10
  1351	                and e3_16_50["eq_gain_over_linopt_arc_db"] >= -0.10
  1352	                and e3_8_00["eq_gain_over_linopt_arc_db"] >= -0.10
  1353	                and e3_8_50["eq_gain_over_linopt_arc_db"] >= -0.10
  1354	            ),
  1355	            mc_match_ok=bool(max_mc_arc_err <= 0.25),
  1356	            max_mc_arc_err_db=max_mc_arc_err,
  1357	        )
  1358	        pass_clause_2 = bool(all(v for k, v in c2_details.items() if k.endswith("_ok")))
  1359	        verdicts = dict(
  1360	            c1_e1_ok=c1_e1_ok, c1_e2_ok=c1_e2_ok, c1_e2_details=c1_e2_details,
  1361	            c2_details=c2_details,
  1362	            PASS_CLAUSE_1=pass_clause_1,
  1363	            PASS_CLAUSE_2=pass_clause_2,
  1364	            PASS_PRIMARY=bool(pass_clause_1 and pass_clause_2),
  1365	        )
  1366	
  1367	    out_obj = sanitize_json(dict(
  1368	        card="I-20261205-g01",
  1369	        env=dict(
  1370	            host=platform.node(), python=sys.version.split()[0],
  1371	            numpy=np.__version__, elapsed_sec=round(time.perf_counter() - t_global, 2),
  1372	            omp_threads=os.environ.get("OMP_NUM_THREADS"),
  1373	            openblas_threads=os.environ.get("OPENBLAS_NUM_THREADS"),
  1374	            smoke=args.smoke,
  1375	        ),
  1376	        unit_checks=unit_checks,
  1377	        exp1=dict(summary=exp1_summary, speedups=exp1_speedups, paper_schedule_check=e1_paper_sched, raw=e1_rec),
  1378	        exp2=dict(summary=exp2_summary, raw=exp2_raw),
  1379	        exp3=exp3_summary,
  1380	        exp4=dict(pt=pt_summary, multicarrier_L64_td=mc_res),
  1381	        formal_verdicts=verdicts,
  1382	    ))
  1383	    with open(out_path, "w") as f:
  1384	        json.dump(out_obj, f, indent=2, allow_nan=False)
  1385	    print("\n=== FORMAL VERDICTS ===", flush=True)
  1386	    print(json.dumps(out_obj["formal_verdicts"], indent=2), flush=True)
  1387	    print(f"Saved strictly valid JSON to {out_path} in {out_obj['env']['elapsed_sec']}s", flush=True)
  1388	
  1389	
  1390	if __name__ == "__main__":
  1391	    main()

exec
/bin/zsh -lc "/opt/anaconda3/bin/python -c 'import json
x=json.load(open(\"out_g02/summary_I-20261205-g01.json\"))
def sh(y,d):
 if not d: return type(y).__name__
 if isinstance(y,dict):return {k:sh(v,d-1) for k,v in list(y.items())[:16]}
 if isinstance(y,list):return (len(y),sh(y[0],d-1)) if y else []
 return y
for k,v in x.items(): print(k,sh(v,4))'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
card I-20261205-g01
env {'host': 'liunxgpu', 'python': '3.10.20', 'numpy': '1.26.4', 'elapsed_sec': 470.4, 'omp_threads': '1', 'openblas_threads': '1', 'smoke': False}
unit_checks {'err_c_ds_kw': 3.2400009975138957e-16, 'err_g_ds_kw': 2.4078670462878024e-15, 'err_g_ds_pub': 3.776915669074706e-15, 'ss_ub_valid': True, 'ss_ub_ratio': 1.0528477425648848, 'err_central_fd': 2.1815785552330876e-09, 'err_ud_u': 9.163421577770948e-14, 'err_ud_d': 2.2658037997800435e-13, 'err_ud_flat_d': 1.0050545910517651e-16, 'err_pt_fast_naive': 1.9257216038104106e-16}
exp1 {'summary': {'Pub_Lin26_MMCF': {'mean_ms': 4429.697181936353, 'std_ms': 444.39191690149175, 'mean_ncrb_db': -5.877801993127155, 'mean_arc_mse_db': -5.782819832610197, 'mean_mc_mse_db': -5.7759966019321025, 'mean_ser': 0.008144375, 'mean_viol': 0.002064723581471073, 'feas_rate': 1.0, 'mean_evals': 213.0, 'mean_macs': 13515673600.0}, 'KW_Batch_ADMM_BB': {'mean_ms': 40.56821512058377, 'std_ms': 10.909459647040324, 'mean_ncrb_db': -5.882140148628896, 'mean_arc_mse_db': -5.785685958012501, 'mean_mc_mse_db': -5.778906167975935, 'mean_ser': 0.0082675, 'mean_viol': 0.002039568397594062, 'feas_rate': 1.0, 'mean_evals': 75.0, 'mean_macs': 16473600.0}, 'SS_Lin26_MMCF_MatFree': {'mean_ms': 77.20951694063842, 'std_ms': 11.476042809073759, 'mean_ncrb_db': -5.877592873155287, 'mean_arc_mse_db': -5.782669659770148, 'mean_mc_mse_db': -5.77573361435366, 'mean_ser': 0.008140625000000002, 'mean_viol': 0.002331338054512757, 'feas_rate': 1.0, 'mean_evals': 213.75, 'mean_macs': 16525440.0}, 'DS_Loewner_ADMM_BB': {'mean_ms': 31.632655952125788, 'std_ms': 9.849314998644815, 'mean_ncrb_db': -5.882140148629149, 'mean_arc_mse_db': -5.785685959839388, 'mean_mc_mse_db': -5.77890616790705, 'mean_ser': 0.0082675, 'mean_viol': 0.0020395683969590015, 'feas_rate': 1.0, 'mean_evals': 75.0, 'mean_macs': 3673600.0}}, 'speedups': {'DS_vs_Pub_Lin26': {'point': 140.03557553436065, 'ci_lo': 121.31524420715964, 'ci_hi': 165.30021951337375, 'gmean': 147.93461122345076, 'base_mean_ms': 4429.697181936353, 'prop_mean_ms': 31.632655952125788}, 'DS_vs_Pub_Lin26_cold': {'point': 138.89192440957996, 'ci_lo': 120.41727325662757, 'ci_hi': 163.7433759069215, 'gmean': 146.55529170144717, 'base_mean_ms': 4429.697181936353, 'prop_mean_ms': 31.893122661858797}, 'DS_vs_KW_Batch': {'point': 1.2824789414452407, 'ci_lo': 1.2231043513670254, 'ci_hi': 1.3468222928535631, 'gmean': 1.3087340883296006, 'base_mean_ms': 40.56821512058377, 'prop_mean_ms': 31.632655952125788}, 'DS_vs_SS_MMCF': {'point': 2.440816764089952, 'ci_lo': 2.2187418928541764, 'ci_hi': 2.714504112440843, 'gmean': 2.5621835173400234, 'base_mean_ms': 77.20951694063842, 'prop_mean_ms': 31.632655952125788}}, 'paper_schedule_check': {'pub_ms': (5, 6858.576126396656), 'ds_ms': (5, 53.366757929325104), 'pub_ncrb': (5, -5.917181639859103), 'ds_ncrb': (5, -5.918114833911722), 'pub_feas': (5, 1.0), 'ds_feas': (5, 1.0)}, 'raw': {'Pub_Lin26_MMCF': {'t': (20, 'float'), 'ncrb': (20, 'float'), 'arc': (20, 'float'), 'mc': (20, 'float'), 'ser': (20, 'float'), 'viol': (20, 'float'), 'feas': (20, 'float'), 'evals': (20, 'int'), 'macs': (20, 'float')}, 'KW_Batch_ADMM_BB': {'t': (20, 'float'), 'ncrb': (20, 'float'), 'arc': (20, 'float'), 'mc': (20, 'float'), 'ser': (20, 'float'), 'viol': (20, 'float'), 'feas': (20, 'float'), 'evals': (20, 'int'), 'macs': (20, 'float')}, 'SS_Lin26_MMCF_MatFree': {'t': (20, 'float'), 'ncrb': (20, 'float'), 'arc': (20, 'float'), 'mc': (20, 'float'), 'ser': (20, 'float'), 'viol': (20, 'float'), 'feas': (20, 'float'), 'evals': (20, 'int'), 'macs': (20, 'float')}, 'DS_Loewner_ADMM_BB': {'t': (20, 'float'), 'ncrb': (20, 'float'), 'arc': (20, 'float'), 'mc': (20, 'float'), 'ser': (20, 'float'), 'viol': (20, 'float'), 'feas': (20, 'float'), 'evals': (20, 'int'), 'macs': (20, 'float')}}}
exp2 {'summary': {'S1_16x16_L20_e2': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 4.48432055749129, 'mac_ratio_vs_SS': 4.585333491548096, 'mac_ratio_vs_Pub_est': 3763.414993725347}, 'S2_16x16_L20_e3_r85': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 4.48432055749129, 'mac_ratio_vs_SS': 5.509595958458431, 'mac_ratio_vs_Pub_est': 4522.003923520629}, 'S3_16x32_L32_e2': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 6.42857142857143, 'mac_ratio_vs_SS': 4.4845647538704005, 'mac_ratio_vs_Pub_est': 62744.681561138415}, 'S4_16x64_L64_e2': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 7.6829268292682915, 'mac_ratio_vs_SS': 4.8073011549549856, 'mac_ratio_vs_Pub_est': 1680765.806257627}, 'S5_32x64_L64_e2': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 12.306122448979593, 'mac_ratio_vs_SS': 4.472840965654555, 'mac_ratio_vs_Pub_est': 500370.3972125436}, 'S6_32x64_L128_e2': {'config': {'Nt': 'int', 'Nr': 'int', 'K': 'int', 'L': 'int', 'P': 'float', 'sep_eps': 'float', 'rho_t': 'float', 'rho_r': 'float', 't_pre_ms': 'float'}, 'per_algo': {'KW_Batch_ADMM_BB': 'dict', 'SS_Lin26_MMCF_MatFree': 'dict', 'DS_Loewner_ADMM_BB': 'dict'}, 'speedup_vs_KW': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_KW_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'speedup_vs_SS_MMCF_cold': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'mac_ratio_vs_KW': 8.289473684210527, 'mac_ratio_vs_SS': 4.582977164488949, 'mac_ratio_vs_Pub_est': 1780112.5216754184}}, 'raw': {'S1_16x16_L20_e2': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}, 'S2_16x16_L20_e3_r85': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}, 'S3_16x32_L32_e2': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}, 'S4_16x64_L64_e2': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}, 'S5_32x64_L64_e2': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}, 'S6_32x64_L128_e2': {'KW_Batch_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'SS_Lin26_MMCF_MatFree': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}, 'DS_Loewner_ADMM_BB': {'t': 'list', 'ncrb': 'list', 'feas': 'list'}}}}
exp3 {'8x8_L16': {'offline_dft_subset_ms': 6.182610988616943, 'rho_0.00': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.50': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.85': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.95': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}}, '16x16_L20': {'offline_dft_subset_ms': 6.610245443880558, 'rho_0.00': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.50': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.85': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}, 'rho_0.95': {'snr_20': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_30': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'float', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'float', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'float', 'eq_gain_over_linopt_arc_db': 'float'}, 'snr_40': {'eq_online_ms': 'float', 'eq_lin_db': 'float', 'eq_arc_db': 'float', 'eq_mc_db': 'NoneType', 'tdes_lin_db': 'float', 'tdes_arc_db': 'float', 'tdes_mc_db': 'NoneType', 'tdes_Lt': 'list', 'qu_spread_arc_db': 'float', 'qu_conc_arc_db': 'float', 'linopt_lin_db': 'float', 'linopt_arc_db': 'float', 'linopt_arc_std': 'float', 'linopt_arc_raw': 'list', 'linopt_mc_db': 'NoneType', 'eq_gain_over_linopt_arc_db': 'float'}}}}
exp4 {'pt': {'PT_16x16_L20': {'n_pairs': 40, 'speedup': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'max_rel_err': 2.0810580385803343e-15, 'raw_naive_ms': (40, 'float'), 'raw_fast_ms': (40, 'float')}, 'PT_16x32_L32': {'n_pairs': 20, 'speedup': {'point': 'float', 'ci_lo': 'float', 'ci_hi': 'float', 'gmean': 'float', 'base_mean_ms': 'float', 'prop_mean_ms': 'float'}, 'max_rel_err': 8.108975924069468e-16, 'raw_naive_ms': (20, 'float'), 'raw_fast_ms': (20, 'float')}}, 'multicarrier_L64_td': {'AFDM': {'mean_ms': 20.74303710833192, 'mean_ncrb_db': -9.6303113156582, 'mean_papr_db': 1.9750343572760485, 'feas_rate': 1.0}, 'OFDM': {'mean_ms': 20.823935279622674, 'mean_ncrb_db': -9.62996551031182, 'mean_papr_db': 2.044088716383435, 'feas_rate': 0.95}}}
formal_verdicts {'c1_e1_ok': True, 'c1_e2_ok': False, 'c1_e2_details': {'S1_16x16_L20_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S2_16x16_L20_e3_r85': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S3_16x32_L32_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S4_16x64_L64_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}, 'S5_32x64_L64_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}, 'S6_32x64_L128_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}}, 'c2_details': {'eq_time_ok': False, 'gain_16_linopt_ok': True, 'gain_8_linopt_ok': True, 'gain_16_tdes_ok': True, 'gain_8_tdes_ok': True, 'noninf_low_rho_ok': True, 'mc_match_ok': True, 'max_mc_arc_err_db': 0.07981716820392659}, 'PASS_CLAUSE_1': False, 'PASS_CLAUSE_2': False, 'PASS_PRIMARY': False}

codex
规则第 5 节明确规定，主判据为假就淘汰或停放。接下来我会从逐帧数据重算置信区间，核对失败幅度，并检查哪些加速能归因于双谱化简。
hook: PreToolUse
hook: PreToolUse Completed
exec
/bin/zsh -lc "/opt/anaconda3/bin/python -c 'import json,numpy as np
from pathlib import Path
x=json.loads(Path(\"out_g02/summary_I-20261205-g01.json\").read_text())
P,K,S,D=\"Pub_Lin26_MMCF\",\"KW_Batch_ADMM_BB\",\"SS_Lin26_MMCF_MatFree\",\"DS_Loewner_ADMM_BB\"
e1,e2,e3,e4=(x[\"exp\"+str(i)] for i in range(1,5))
print(\"environment:\",x[\"env\"])
def speed(b,p,logged=None):
 b,p=np.asarray(b),np.asarray(p)
 n=len(b)
 assert n==len(p)
 ix=np.random.default_rng(12345).integers(n,size=(4000,n))
 v=(b.mean()/p.mean(),*np.quantile(b[ix].mean(1)/p[ix].mean(1),[.025,.975]))
 if logged is not None: np.testing.assert_allclose(v,[logged[k] for k in (\"point\",\"ci_lo\",\"ci_hi\")],rtol=1e-13)
 return \" \".join(f\"{a:.4f}\" for a in v)
def compare(d,b,keys):
 for k in keys:
  dx=np.subtract(d[k],b[k])
  print(k, f\"avg {dx.mean():+.7g} maxabs {max(abs(dx)):.7g}\")
p=e1[\"raw\"]; sp=e1[\"speedups\"]; off=sp[\"DS_vs_Pub_Lin26_cold\"][\"prop_mean_ms\"]-np.mean(p[D][\"t\"])
print(\"E1 cold overhead inferred from logged mean\",off,\"actual keys\",e1.keys())
for a,tag in [(P,\"Pub_Lin26\"),(K,\"KW_Batch\"),(S,\"SS_MMCF\")]:
 print(a,speed(p[a][\"t\"],p[D][\"t\"],sp[\"DS_vs_\"+tag]),np.mean(p[a][\"t\"]),np.mean(p[D][\"t\"]))
 compare(p[D],p[a],(\"ncrb\",\"arc\",\"mc\",\"ser\"))
print(\"E1 cold CI\",speed(p[P][\"t\"],np.array(p[D][\"t\"])+off,sp[\"DS_vs_Pub_Lin26_cold\"]))
for a,r in p.items():print(\"feas\",a,sum(r[\"feas\"]),len(r[\"feas\"]),\"SEP max\",max(r[\"viol\"]),\"SER mean\",np.mean(r[\"ser\"]),\"evals\",np.mean(r[\"evals\"]))
r=e1[\"paper_schedule_check\"]
print(\"Remark7\",speed(r[\"pub_ms\"],r[\"ds_ms\"]),np.mean(r[\"pub_ms\"]),np.mean(r[\"ds_ms\"]),np.mean(np.subtract(r[\"ds_ncrb\"],r[\"pub_ncrb\"])),max(abs(np.subtract(r[\"ds_ncrb\"],r[\"pub_ncrb\"]))),sum(r[\"pub_feas\"]),sum(r[\"ds_feas\"]))
for tag,p in e2[\"raw\"].items():
 s=e2[\"summary\"][tag]; off=s[\"config\"][\"t_pre_ms\"]
 print(tag,\"pre\",round(off,4))
 for a,t in [(K,\"KW\"),(S,\"SS_MMCF\")]:
  print(t,\"warm\",speed(p[a][\"t\"],p[D][\"t\"],s[\"speedup_vs_\"+t]),\"cold\",speed(np.array(p[a][\"t\"])+off,np.array(p[D][\"t\"])+off,s[\"speedup_vs_\"+t+\"_cold\"]))
  compare(p[D],p[a],(\"ncrb\",))
 print(\"means\",*[round(np.mean(p[a][\"t\"]),3) for a in (D,K,S)],\"feasible\",*[sum(p[a][\"feas\"]) for a in (D,K,S)],\"evals\",*[s[\"per_algo\"][a][\"mean_evals\"] for a in (D,K,S)])
errs=[]
for tag,grp in e3.items():
 print(\"E3\",tag,\"DFT offline\",grp[\"offline_dft_subset_ms\"])
 for rho,cells in grp.items():
  if not isinstance(cells,dict):continue
  for snr,c in cells.items():
   raw=c[\"linopt_arc_raw\"]
   a=np.mean(raw)-c[\"eq_arc_db\"]; b=c[\"tdes_arc_db\"]-c[\"eq_arc_db\"]
   np.testing.assert_allclose([a,b],[c[\"eq_gain_over_linopt_arc_db\"],c[\"eq_gain_over_tdes_arc_db\"]],atol=1e-12)
   if snr==\"snr_30\":
    errs.extend((abs(c[f\"{arm}_mc_db\"]-c[f\"{arm}_arc_db\"]),tag,rho,arm) for arm in (\"eq\",\"tdes\",\"linopt\"))
   if rho==\"rho_0.95\" or snr==\"snr_30\":
    mc=(c[\"linopt_mc_db\"]-c[\"eq_mc_db\"],c[\"tdes_mc_db\"]-c[\"eq_mc_db\"]) if c[\"eq_mc_db\"] is not None else ()
    print(rho,snr,\"arc gains\",round(a,4),round(b,4),\"MC\",mc,\"best LinOpt gain\",round(min(raw)-c[\"eq_arc_db\"],3),\"vs QUspread\",round(c[\"qu_spread_arc_db\"]-c[\"eq_arc_db\"],3),\"lin gains\",round(c[\"linopt_lin_db\"]-c[\"eq_lin_db\"],4),round(c[\"tdes_lin_db\"]-c[\"eq_lin_db\"],4),\"ms\",round(c[\"eq_online_ms\"],4))
print(\"MC max\",max(errs))
for tag,c in e4[\"pt\"].items(): print(tag,speed(c[\"raw_naive_ms\"],c[\"raw_fast_ms\"],c[\"speedup\"]),c[\"max_rel_err\"])
print(\"Multicarrier\",e4[\"multicarrier_L64_td\"])
print(\"Formal\",x[\"formal_verdicts\"])
'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 236ms:
environment: {'host': 'liunxgpu', 'python': '3.10.20', 'numpy': '1.26.4', 'elapsed_sec': 470.4, 'omp_threads': '1', 'openblas_threads': '1', 'smoke': False}
E1 cold overhead inferred from logged mean 0.26046670973300934 actual keys dict_keys(['summary', 'speedups', 'paper_schedule_check', 'raw'])
Pub_Lin26_MMCF 140.0356 121.3152 165.3002 4429.697181936353 31.632655952125788
ncrb avg -0.004338156 maxabs 0.01620183
arc avg -0.002866127 maxabs 0.01009732
mc avg -0.002909566 maxabs 0.01348818
ser avg +0.000123125 maxabs 0.000425
KW_Batch_ADMM_BB 1.2825 1.2231 1.3468 40.56821512058377 31.632655952125788
ncrb avg -2.522427e-13 maxabs 6.502354e-12
arc avg -1.826887e-09 maxabs 2.522951e-08
mc avg +6.888583e-11 maxabs 4.434204e-10
ser avg +0 maxabs 0
SS_Lin26_MMCF_MatFree 2.4408 2.2187 2.7145 77.20951694063842 31.632655952125788
ncrb avg -0.004547275 maxabs 0.01719081
arc avg -0.0030163 maxabs 0.01078519
mc avg -0.003172554 maxabs 0.01390921
ser avg +0.000126875 maxabs 0.0004625
E1 cold CI 138.8919 120.4173 163.7434
feas Pub_Lin26_MMCF 20.0 20 SEP max 0.0030897664411732723 SER mean 0.008144375 evals 213.0
feas KW_Batch_ADMM_BB 20.0 20 SEP max 0.003053279417649435 SER mean 0.0082675 evals 75.0
feas SS_Lin26_MMCF_MatFree 20.0 20 SEP max 0.003687461651612517 SER mean 0.008140625000000002 evals 213.75
feas DS_Loewner_ADMM_BB 20.0 20 SEP max 0.00305327939689104 SER mean 0.0082675 evals 75.0
Remark7 149.6401 125.7844 182.4318 7124.066036380827 47.60798867791891 -0.003852616678143228 0.012924061613915683 5.0 5.0
S1_16x16_L20_e2 pre 0.1635
KW warm 1.3169 1.2428 1.3982 cold 1.3155 1.2418 1.3966
ncrb avg -1.567102e-12 maxabs 5.182166e-11
SS_MMCF warm 2.3242 2.1280 2.5575 cold 2.3185 2.1241 2.5497
ncrb avg -0.005033914 maxabs 0.01346243
means 38.118 50.196 88.592 feasible 40.0 40.0 40.0 evals 72.675 72.675 211.125
S2_16x16_L20_e3_r85 pre 0.1424
KW warm 1.3827 1.3049 1.4698 cold 1.3803 1.3032 1.4666
ncrb avg -1.649978e-11 maxabs 2.392229e-10
SS_MMCF warm 4.3266 3.8329 4.9433 cold 4.3063 3.8171 4.9156
ncrb avg -0.07538864 maxabs 0.09251211
means 23.205 32.085 100.397 feasible 40.0 40.0 40.0 evals 77.35 77.35 270.0
S3_16x32_L32_e2 pre 0.229
KW warm 1.7807 1.6718 1.9120 cold 1.7746 1.6669 1.9040
ncrb avg -4.311995e-12 maxabs 5.53344e-11
SS_MMCF warm 2.8523 2.6238 3.1362 cold 2.8377 2.6124 3.1169
ncrb avg -0.01188185 maxabs 0.07680965
means 28.732 51.165 81.954 feasible 40.0 40.0 40.0 evals 77.05 77.05 225.75
S4_16x64_L64_e2 pre 0.6964
KW warm 2.7565 2.5275 3.0456 cold 2.7094 2.4910 2.9830
ncrb avg +1.556439e-11 maxabs 6.134364e-10
SS_MMCF warm 3.5554 3.2184 3.9977 cold 3.4868 3.1649 3.9056
ncrb avg -0.01781223 maxabs 0.08048755
means 25.257 69.621 89.798 feasible 40.0 40.0 40.0 evals 68.95 68.95 226.5
S5_32x64_L64_e2 pre 0.7188
KW warm 6.4766 6.0073 6.9906 cold 6.3899 5.9346 6.8876
ncrb avg -3.93729e-09 maxabs 1.5756e-07
SS_MMCF warm 3.8826 3.6026 4.1720 cold 3.8370 3.5651 4.1168
ncrb avg -0.007836892 maxabs 0.01416944
means 44.657 289.225 173.385 feasible 40.0 40.0 40.0 evals 82.0 82.0 239.625
S6_32x64_L128_e2 pre 0.7091
KW warm 5.8895 5.5070 6.2648 cold 5.8037 5.4348 6.1670
ncrb avg -4.68825e-13 maxabs 2.048495e-11
SS_MMCF warm 4.6929 4.3444 5.0488 cold 4.6281 4.2897 4.9723
ncrb avg -0.01278663 maxabs 0.02253559
means 39.694 233.777 186.278 feasible 40.0 40.0 40.0 evals 64.65 64.65 208.5
E3 8x8_L16 DFT offline 6.182610988616943
rho_0.00 snr_30 arc gains 0.0231 1.5225 MC (0.01201936612983534, 1.4802857079089389) best LinOpt gain 0.01 vs QUspread 0.0 lin gains -0.0 0.0 ms 2.2958
rho_0.50 snr_30 arc gains 0.0647 1.8983 MC (0.032060368991770005, 1.8973794111517384) best LinOpt gain -0.028 vs QUspread 0.13 lin gains -0.0318 -0.0008 ms 2.2788
rho_0.85 snr_30 arc gains 1.0592 3.1329 MC (1.100464698823112, 3.2173840104799227) best LinOpt gain 0.348 vs QUspread 0.897 lin gains -0.0912 0.0547 ms 2.2808
rho_0.95 snr_20 arc gains 1.0773 2.2206 MC () best LinOpt gain 1.019 vs QUspread 0.51 lin gains -0.2052 -0.1762 ms 2.2832
rho_0.95 snr_30 arc gains 1.3502 3.634 MC (1.3825243163716978, 3.7287063715647735) best LinOpt gain 0.806 vs QUspread 1.29 lin gains -0.1465 -0.0608 ms 2.2916
rho_0.95 snr_40 arc gains 0.1068 3.763 MC () best LinOpt gain -0.146 vs QUspread 1.19 lin gains -0.0279 0.1381 ms 2.29
E3 16x16_L20 DFT offline 6.610245443880558
rho_0.00 snr_30 arc gains 0.0004 0.4609 MC (-0.0003556440003125161, 0.4632603698141047) best LinOpt gain 0.0 vs QUspread 0.0 lin gains -0.0 0.1739 ms 2.4126
rho_0.50 snr_30 arc gains -0.0222 0.8877 MC (-0.024738741695031763, 0.9103915024172027) best LinOpt gain -0.032 vs QUspread 0.083 lin gains -0.0026 0.1543 ms 2.4359
rho_0.85 snr_30 arc gains 0.1332 2.685 MC (0.14092026069138708, 2.6705834074975643) best LinOpt gain -0.004 vs QUspread 0.487 lin gains -0.0112 0.1592 ms 2.3561
rho_0.95 snr_20 arc gains 1.2164 2.3409 MC () best LinOpt gain 0.835 vs QUspread 0.504 lin gains -0.1779 -0.1626 ms 2.4335
rho_0.95 snr_30 arc gains 1.242 3.7166 MC (1.1789647788409336, 3.637146031407524) best LinOpt gain 0.631 vs QUspread 1.188 lin gains -0.1104 -0.0356 ms 2.4266
rho_0.95 snr_40 arc gains 0.1595 4.0539 MC () best LinOpt gain 0.118 vs QUspread 1.268 lin gains -0.0061 0.1421 ms 2.409
MC max (0.07981716820392659, '8x8_L16', 'rho_0.95', 'tdes')
PT_16x16_L20 106.4868 105.7743 107.1951 2.0810580385803343e-15
PT_16x32_L32 2243.1585 2207.0151 2280.7626 8.108975924069468e-16
Multicarrier {'AFDM': {'mean_ms': 20.74303710833192, 'mean_ncrb_db': -9.6303113156582, 'mean_papr_db': 1.9750343572760485, 'feas_rate': 1.0}, 'OFDM': {'mean_ms': 20.823935279622674, 'mean_ncrb_db': -9.62996551031182, 'mean_papr_db': 2.044088716383435, 'feas_rate': 0.95}}
Formal {'c1_e1_ok': True, 'c1_e2_ok': False, 'c1_e2_details': {'S1_16x16_L20_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S2_16x16_L20_e3_r85': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S3_16x32_L32_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': False}, 'S4_16x64_L64_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}, 'S5_32x64_L64_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}, 'S6_32x64_L128_e2': {'acc_ok': True, 'ss_A_ok': True, 'kw_gate_ok': True}}, 'c2_details': {'eq_time_ok': False, 'gain_16_linopt_ok': True, 'gain_8_linopt_ok': True, 'gain_16_tdes_ok': True, 'gain_8_tdes_ok': True, 'noninf_low_rho_ok': True, 'mc_match_ok': True, 'max_mc_arc_err_db': 0.07981716820392659}, 'PASS_CLAUSE_1': False, 'PASS_CLAUSE_2': False, 'PASS_PRIMARY': False}

hook: PreToolUse
web search: 
hook: PreToolUse Completed
exec
/bin/zsh -lc "rg -n 'thread|sched|affin|t_pre|arc|rsq' l2_I-20261205-g01.py | tail -49
head -35 l2_I-20261205-g01.py
nl -ba l2_I-20261205-g01.py | sed -n '761,824p;846,920p;1366,1393p'
rg -n '(\"exp1\"|\"paper_schedule_check\"|\"raw\"|\"exp2\"|\"exp3\"|\"exp4\"|\"formal_verdicts\"|\"PASS_PRIMARY\")' out_g02/summary_I-20261205-g01.json" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
987:        e1_paper_sched["ds_feas"].append(float(rd["feasible"]))
994:            mean_ncrb_db=float(np.mean(r["ncrb"])), mean_arc_mse_db=float(np.mean(r["arc"])),
1003:            np.array(e1_rec["DS_Loewner_ADMM_BB"]["t"]) + pre_e1["t_pre_ms"],
1030:        rec = {a: dict(t=[], ncrb=[], arc=[], ser=[], viol=[], feas=[], evals=[], macs=[]) for a in algos_e2}
1034:            do_arc = (Nr * L <= 1024) or (Nr * L <= 4096 and i < (1 if args.smoke else 3))
1039:                    compute_arcsin=do_arc, mc_trials=0,
1045:                if m["arc_mse_db"] is not None:
1046:                    r["arc"].append(m["arc_mse_db"])
1055:            np.array(rec["KW_Batch_ADMM_BB"]["t"]) + pre["t_pre_ms"],
1056:            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
1059:            np.array(rec["SS_Lin26_MMCF_MatFree"]["t"]) + pre["t_pre_ms"],
1060:            np.array(rec["DS_Loewner_ADMM_BB"]["t"]) + pre["t_pre_ms"],
1068:                mean_arc_mse_db=float(np.mean(r["arc"])) if r["arc"] else None,
1074:            config=dict(Nt=Nt, Nr=Nr, K=K, L=L, P=P, sep_eps=sep_eps, rho_t=rt, rho_r=rr, t_pre_ms=pre["t_pre_ms"]),
1108:                a_eq, m_eq = exact_arcsin_and_mc(X_eq, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)
1113:                a_td, m_td = exact_arcsin_and_mc(X_td, Phi_T, Phi_R, sv2, mc_trials=do_mc, rng=rng_mc)
1117:                a_qs, _ = exact_arcsin_and_mc(X_qs, Phi_T, Phi_R, sv2, mc_trials=0)
1118:                a_qc, _ = exact_arcsin_and_mc(X_qc, Phi_T, Phi_R, sv2, mc_trials=0)
1125:                    a_lo, m_lo = exact_arcsin_and_mc(
1136:                    eq_lin_db=10.0 * np.log10(c_eq / pre["tr_Caa"]), eq_arc_db=a_eq, eq_mc_db=m_eq,
1137:                    tdes_lin_db=10.0 * np.log10(c_td / pre["tr_Caa"]), tdes_arc_db=a_td, tdes_mc_db=m_td, tdes_Lt=Lt_alloc,
1138:                    qu_spread_arc_db=a_qs, qu_conc_arc_db=a_qc,
1139:                    linopt_lin_db=float(np.mean(c_lo_l)), linopt_arc_db=float(np.mean(a_lo_l)),
1140:                    linopt_arc_std=float(np.std(a_lo_l)), linopt_arc_raw=a_lo_l,
1142:                    eq_gain_over_linopt_arc_db=float(np.mean(a_lo_l) - a_eq),
1143:                    eq_gain_over_tdes_arc_db=float(a_td - a_eq),
1149:                        f"LinOpt={entry['linopt_arc_db']:+.2f}dB(MC:{entry['linopt_mc_db']:+.2f}) | "
1151:                        f"Gain vs LinOpt={entry['eq_gain_over_linopt_arc_db']:+.2f}dB, vs TDES={entry['eq_gain_over_tdes_arc_db']:+.2f}dB",
1272:                rsq = float(np.real(np.vdot(rp, rp)))
1273:                if rsq <= tol_res and out >= 5:
1287:            feas_list.append(float((rsq <= tol_res) and (viol <= 5e-3)))
1299:            and exp1_summary["DS_Loewner_ADMM_BB"]["mean_arc_mse_db"] <= exp1_summary["Pub_Lin26_MMCF"]["mean_arc_mse_db"] + 0.2
1338:                mc_errors.append(abs(cell["eq_mc_db"] - cell["eq_arc_db"]))
1339:                mc_errors.append(abs(cell["tdes_mc_db"] - cell["tdes_arc_db"]))
1340:                mc_errors.append(abs(cell["linopt_mc_db"] - cell["linopt_arc_db"]))
1341:        max_mc_arc_err = float(max(mc_errors))
1345:            gain_16_linopt_ok=bool(e3_16_95["eq_gain_over_linopt_arc_db"] >= 0.75),
1346:            gain_8_linopt_ok=bool(e3_8_95["eq_gain_over_linopt_arc_db"] >= 0.75),
1347:            gain_16_tdes_ok=bool(e3_16_95["eq_gain_over_tdes_arc_db"] >= 1.50),
1348:            gain_8_tdes_ok=bool(e3_8_95["eq_gain_over_tdes_arc_db"] >= 1.50),
1350:                e3_16_00["eq_gain_over_linopt_arc_db"] >= -0.10
1351:                and e3_16_50["eq_gain_over_linopt_arc_db"] >= -0.10
1352:                and e3_8_00["eq_gain_over_linopt_arc_db"] >= -0.10
1353:                and e3_8_50["eq_gain_over_linopt_arc_db"] >= -0.10
1355:            mc_match_ok=bool(max_mc_arc_err <= 0.25),
1356:            max_mc_arc_err_db=max_mc_arc_err,
1372:            omp_threads=os.environ.get("OMP_NUM_THREADS"),
1373:            openblas_threads=os.environ.get("OPENBLAS_NUM_THREADS"),
1377:        exp1=dict(summary=exp1_summary, speedups=exp1_speedups, paper_schedule_check=e1_paper_sched, raw=e1_rec),
"""L2 Formal Benchmark for Card I-20261205-g01 (Post-Audit v2):
Double-Spectral Daleckii-Krein Loewner Reduction for 1-Bit ADC MIMO-ISAC CRB Optimization.

Anchored to: Q. Lin, H. Shen, W. Xu (Fellow), and C. Zhao,
"CRB-Based Waveform Optimization for MIMO ISAC Systems With 1-bit ADCs,"
IEEE Internet of Things Journal, 2026 (doi:10.1109/jiot.2026.3734075, arXiv:2604.07150v2).

Incorporates all 7 Pre-L2 audit fixes from gpt-6.2-sol:
1. Exact scaled-dual rescaling Lam *= (rho_old / rho_new) on every rho update, exact Lin'26 eqs. (7)-(8)
   outer-constellation SEP bounds, exact Lin'26 §VI-C init (d0 = gam*1), plus secondary paper-schedule check.
2. Fair single-factorization KW_Batch (np.linalg.inv once per eval) and provable valid MM upper bound
   for SS_Lin26_MMCF_MatFree via exact Nt x Nt eigenvalue lam_max(M_nt^{1/2} G^H G M_nt^{1/2}) + max(diag_j).
3. Unified inner relative-step stopping (<1e-4), strict feasibility (res_sq <= 1e-4*P AND viol <= 5e-3),
   deterministic left-endpoint tie-breaking in exact_ud_vec, runtime single-thread assertion, symmetric warmup,
   and both cold-start and warm-start timings.
4. 1-to-1 alignment between PREDICTIONS_I-20261205-g01.md and main() verdict logic (including S-tier, rho_t=0,
   <2 ms online WF check, and MC vs arcsin agreement).
5. Full Exp 1 (20 blocks x 500 MC trials) and Exp 3 (20 LinOpt seeds, full TD-ES & QU-InfRes grids, 1000 MC).
6. Fair Exp 4 PT timing (40/20 pairs, vectorized dense diagonal scaling, no artificial repeat asymmetry)
   and actual L=64 AFDM/OFDM time-domain 1-bit ISAC solve with proper conjugate IDAFT.
7. Standard JSON (no NaN, null only), full raw per-block paired arrays for independent recomputation,
   and --smoke isolation (refuses formal output path, sets formal_verdicts=null).
"""
import argparse
import json
import math
import os
import platform
import sys
import time
import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.special import erfcinv


   761	def pt_steering(N, theta):
   762	    n = np.arange(N)
   763	    a = np.exp(-1j * np.pi * n * np.sin(theta)) / np.sqrt(N)
   764	    da = a * (-1j * np.pi * n * np.cos(theta))
   765	    return a, da
   766	
   767	
   768	def crb_pt_naive(X, Nr, theta, sig_a2, sv2):
   769	    """Fair vectorized dense PT CRB (no dense diag-matrix multiplication penalty)."""
   770	    Nt, L = X.shape
   771	    at, dat = pt_steering(Nt, theta)
   772	    ar, dar = pt_steering(Nr, theta)
   773	    z, dz = X.T @ at, X.T @ dat
   774	    h = np.kron(z, ar)
   775	    dh = np.kron(dz, ar) + np.kron(z, dar)
   776	    Crr = sig_a2 * np.outer(h, h.conj()) + sv2 * np.eye(Nr * L, dtype=np.complex128)
   777	    dCrr = sig_a2 * (np.outer(dh, h.conj()) + np.outer(h, dh.conj()))
   778	    diag_Crr = np.real(np.diag(Crr))
   779	    f = np.sqrt(2.0 / np.pi) / np.sqrt(diag_Crr)
   780	    df = -0.5 * f * np.real(np.diag(dCrr)) / diag_Crr
   781	    # Vectorized diagonal scaling (O((Nr L)^2), NOT O((Nr L)^3)!)
   782	    Czz = (f[:, None] * Crr) * f[None, :] + (1.0 - 2.0 / np.pi) * np.eye(Nr * L, dtype=np.complex128)
   783	    dCzz = (df[:, None] * Crr) * f[None, :] + (f[:, None] * dCrr) * f[None, :] + (f[:, None] * Crr) * df[None, :]
   784	    W = cho_solve(cho_factor(Czz, lower=True), dCzz)
   785	    return 1.0 / float(np.real(np.sum(W.T * W)))
   786	
   787	
   788	def crb_pt_fast(X, Nr, theta, sig_a2, sv2):
   789	    Nt, L = X.shape
   790	    at, dat = pt_steering(Nt, theta)
   791	    ar, dar = pt_steering(Nr, theta)
   792	    c0 = np.vdot(ar, dar)
   793	    br = dar - c0 * ar
   794	    nb2 = float(np.real(np.vdot(br, br)))
   795	    z, dz = X.T @ at, X.T @ dat
   796	    diag_l = (sig_a2 / Nr) * (np.abs(z) ** 2) + sv2
   797	    f_l = np.sqrt(2.0 / np.pi) / np.sqrt(diag_l)
   798	    ddiag_l = (sig_a2 / Nr) * 2.0 * np.real(dz * z.conj())
   799	    df_l = -0.5 * f_l * ddiag_l / diag_l
   800	    d_l = sv2 * (f_l ** 2) + (1.0 - 2.0 / np.pi)
   801	    dd_l = 2.0 * sv2 * f_l * df_l
   802	    u = f_l * z
   803	    v = df_l * z + f_l * (dz + c0 * z)
   804	    inv_d = 1.0 / d_l
   805	    t_perp = (Nr - 1) * float(np.sum((dd_l * inv_d) ** 2))
   806	    invd_u = inv_d * u
   807	    u_invd_u = float(np.real(np.vdot(u, invd_u)))
   808	    beta = sig_a2 / (1.0 + sig_a2 * u_invd_u)
   809	
   810	    def apply_C0inv(vec):
   811	        return inv_d * vec - beta * invd_u * np.vdot(invd_u, vec)
   812	
   813	    u_C0inv_u = u_invd_u / (1.0 + sig_a2 * u_invd_u)
   814	    t_cross = 2.0 * (sig_a2 ** 2) * nb2 * u_C0inv_u * u_invd_u
   815	    a_diag = dd_l * inv_d
   816	    P3 = np.column_stack([-beta * invd_u, sig_a2 * apply_C0inv(v), sig_a2 * apply_C0inv(u)])
   817	    Q3 = np.column_stack([dd_l * invd_u, u, v])
   818	    M3 = Q3.conj().T @ P3
   819	    t_00 = (
   820	        float(np.sum(a_diag ** 2))
   821	        + 2.0 * float(np.real(np.sum(Q3.conj() * (a_diag[:, None] * P3))))
   822	        + float(np.real(np.trace(M3 @ M3)))
   823	    )
   824	    return 1.0 / (t_perp + t_00 + t_cross)
   846	def run_unit_tests():
   847	    # Assert single-thread pinning
   848	    for env_k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
   849	        val = os.environ.get(env_k)
   850	        assert val == "1", f"{env_k} must be '1', got {val!r}"
   851	
   852	    blk = make_isac_block(Nt=8, Nr=8, K=2, L=10, P=0.5, snr_ref_db=25.0, sep_eps=1e-2, rho_t=0.6, rho_r=0.5, seed=999)
   853	    idx = np.arange(8)
   854	    blk["Phi_T"] = (0.6 ** np.abs(idx[:, None] - idx[None, :])) * np.exp(1j * 0.25 * (idx[:, None] - idx[None, :]))
   855	    blk["Phi_R"] = (0.5 ** np.abs(idx[:, None] - idx[None, :])) * np.exp(1j * 0.35 * (idx[:, None] - idx[None, :]))
   856	    pre = precompute_ds(blk["Phi_T"], blk["Phi_R"])
   857	
   858	    c_ds, g_ds = crb_et_ds(blk["X0"], pre, blk["sv2"])
   859	    c_kw, g_kw = crb_et_kw_batched(blk["X0"], pre, blk["sv2"])
   860	    C_aa = np.kron(blk["Phi_T"], blk["Phi_R"])
   861	    I_nr = np.eye(8, dtype=np.complex128)
   862	    lam_H = float(np.linalg.eigvalsh(blk["H"].conj().T @ blk["H"])[-1])
   863	    Rt = np.zeros((2, 10), dtype=np.complex128)
   864	    _, g_pub, lam_pub = pub_lin26_mmcf_step_exact(
   865	        blk["X0"], blk["Phi_T"], blk["Phi_R"], C_aa, I_nr, float(pre["lam_T"][-1]), blk["sv2"], blk["H"], Rt, 1.0, lam_H, blk["P"]
   866	    )
   867	    _, lam_ss_ub = ss_lin26_mmcf_matfree_step(
   868	        blk["X0"], pre, blk["sv2"], blk["H"], Rt, 1.0, lam_H, blk["P"]
   869	    )
   870	    err_c = abs(c_ds - c_kw) / abs(c_kw)
   871	    err_g_kw = np.linalg.norm(g_ds - g_kw) / np.linalg.norm(g_kw)
   872	    err_g_pub = np.linalg.norm(g_ds - g_pub) / np.linalg.norm(g_pub)
   873	    # Provable upper bound MUST satisfy lam_ss_ub >= lam_pub - 1e-12!
   874	    ub_valid = bool(lam_ss_ub >= lam_pub * (1.0 - 1e-12))
   875	    ub_ratio = float(lam_ss_ub / lam_pub)
   876	
   877	    rng = np.random.default_rng(77)
   878	    dX = rng.standard_normal(blk["X0"].shape) + 1j * rng.standard_normal(blk["X0"].shape)
   879	    eps = 1e-6
   880	    cp, _ = crb_et_ds(blk["X0"] + eps * dX, pre, blk["sv2"])
   881	    cm, _ = crb_et_ds(blk["X0"] - eps * dX, pre, blk["sv2"])
   882	    err_fd = abs((cp - cm) / (2 * eps) - 2.0 * float(np.real(np.vdot(g_ds, dX)))) / abs(2.0 * float(np.real(np.vdot(g_ds, dX))))
   883	
   884	    # Verify exact_ud_vec vs reference on both general AND flat-region cases
   885	    Lam = rng.standard_normal((2, 10)) + 1j * rng.standard_normal((2, 10))
   886	    U1, d1 = exact_ud_vec(blk["H"], blk["X0"], Lam, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
   887	    U2, d2 = exact_ud_breakpoint_ref(blk["H"], blk["X0"], Lam, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
   888	    err_ud_u = float(np.linalg.norm(U1 - U2) / (np.linalg.norm(U2) + 1e-12))
   889	    err_ud_d = float(np.linalg.norm(d1 - d2) / (np.linalg.norm(d2) + 1e-12))
   890	
   891	    # Flat-region test: strictly feasible chi inside box at d = 2*gam
   892	    chi_flat = blk["s_t"] * (2.5 * blk["gam"])
   893	    Lam_flat = (chi_flat[:2] + 1j * chi_flat[2:]) - blk["H"] @ blk["X0"]
   894	    Uf1, df1 = exact_ud_vec(blk["H"], blk["X0"], Lam_flat, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
   895	    Uf2, df2 = exact_ud_breakpoint_ref(blk["H"], blk["X0"], Lam_flat, blk["s_t"], blk["a_t"], blk["b_t"], blk["gam"])
   896	    err_ud_flat = float(np.linalg.norm(df1 - df2) / (np.linalg.norm(df2) + 1e-12))
   897	
   898	    pt_n = crb_pt_naive(blk["X0"], 8, np.deg2rad(30.0), 1.0, blk["sv2"])
   899	    pt_f = crb_pt_fast(blk["X0"], 8, np.deg2rad(30.0), 1.0, blk["sv2"])
   900	    err_pt = abs(pt_n - pt_f) / abs(pt_n)
   901	
   902	    checks = dict(
   903	        err_c_ds_kw=float(err_c), err_g_ds_kw=float(err_g_kw), err_g_ds_pub=float(err_g_pub),
   904	        ss_ub_valid=ub_valid, ss_ub_ratio=ub_ratio,
   905	        err_central_fd=float(err_fd), err_ud_u=err_ud_u, err_ud_d=err_ud_d,
   906	        err_ud_flat_d=err_ud_flat, err_pt_fast_naive=float(err_pt),
   907	    )
   908	    assert err_c < 1e-13 and err_g_kw < 1e-13 and err_g_pub < 1e-13, f"Gradient mismatch: {checks}"
   909	    assert ub_valid and ub_ratio < 1.5, f"SS MM upper bound invalid/loose: {checks}"
   910	    assert err_fd < 1e-7, f"FD mismatch: {checks}"
   911	    assert err_ud_u < 1e-11 and err_ud_d < 1e-11 and err_ud_flat < 1e-11, f"UD projection mismatch: {checks}"
   912	    assert err_pt < 1e-13, f"PT mismatch: {checks}"
   913	    return checks
   914	
   915	
   916	# =============================================================================
   917	# 8. Main L2 Suite
   918	# =============================================================================
   919	
   920	def main():
  1366	
  1367	    out_obj = sanitize_json(dict(
  1368	        card="I-20261205-g01",
  1369	        env=dict(
  1370	            host=platform.node(), python=sys.version.split()[0],
  1371	            numpy=np.__version__, elapsed_sec=round(time.perf_counter() - t_global, 2),
  1372	            omp_threads=os.environ.get("OMP_NUM_THREADS"),
  1373	            openblas_threads=os.environ.get("OPENBLAS_NUM_THREADS"),
  1374	            smoke=args.smoke,
  1375	        ),
  1376	        unit_checks=unit_checks,
  1377	        exp1=dict(summary=exp1_summary, speedups=exp1_speedups, paper_schedule_check=e1_paper_sched, raw=e1_rec),
  1378	        exp2=dict(summary=exp2_summary, raw=exp2_raw),
  1379	        exp3=exp3_summary,
  1380	        exp4=dict(pt=pt_summary, multicarrier_L64_td=mc_res),
  1381	        formal_verdicts=verdicts,
  1382	    ))
  1383	    with open(out_path, "w") as f:
  1384	        json.dump(out_obj, f, indent=2, allow_nan=False)
  1385	    print("\n=== FORMAL VERDICTS ===", flush=True)
  1386	    print(json.dumps(out_obj["formal_verdicts"], indent=2), flush=True)
  1387	    print(f"Saved strictly valid JSON to {out_path} in {out_obj['env']['elapsed_sec']}s", flush=True)
  1388	
  1389	
  1390	if __name__ == "__main__":
  1391	    main()
24:  "exp1": {
109:    "paper_schedule_check": {
153:    "raw": {
956:  "exp2": {
1457:    "raw": {
3776:  "exp3": {
5072:  "exp4": {
5242:  "formal_verdicts": {
5289:    "PASS_PRIMARY": false

web search: one bit pilot design unitary DFT training optimal channel estimation temporal correlation arcsine one-bit MIMO pilot design Park Simeone Li 2017
codex
逐帧复算与已记录的计时区间一致。接下来我会用同样的种子重算点目标误差，并只改变时隙相位，检验实验 3 的优势能否单独归因于功率分配。
hook: PreToolUse
web search: 
hook: PreToolUse Completed
exec
/bin/zsh -lc "OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python -c 'import runpy,numpy as np,json
m=runpy.run_path(\"l2_I-20261205-g01.py\")
x=json.load(open(\"out_g02/summary_I-20261205-g01.json\"))
print(\"units\",m[\"run_unit_tests\"]())
arc=m[\"exact_arcsin_and_mc\"]; ds=m[\"crb_et_ds\"]
for N,L in [(8,16),(16,20)]:
 T,R=m[\"make_corr\"](N,.95),m[\"make_corr\"](N,.5)
 p=m[\"precompute_ds\"](T,R)
 F,_=m[\"min_coherence_dft_subset\"](N,L)
 eq,_=m[\"eqslot_wf\"](p,L,1.,.001,F)
 td,alloc=m[\"tdes_unequal_slot\"](p,L,1.,.001)
 tag=f\"{N}x{N}_L{L}\"
 c=x[\"exp3\"][tag][\"rho_0.95\"][\"snr_30\"]
 lo=[m[\"linopt_sensing_only\"](p,L,1.,.001,4000+k) for k in range(20)]
 raw=np.array([arc(y,T,R,.001)[0] for y in lo])
 print(tag,\"arc replay maxdiff\",np.max(np.abs(raw-c[\"linopt_arc_raw\"])), \"eq\",arc(eq,T,R,.001)[0], \"tdes\",arc(td,T,R,.001)[0],\"slot_alloc\",alloc)
 for label,y in [(\"Eq\",eq),(\"LinBest\",lo[np.argmin(raw)]),(\"TD\",td),(\"TD-phase\",td*np.exp(1j*np.pi/2*np.concatenate([np.arange(a)/a for a in alloc if a]))[None,:])]:
  v,z=arc(y,T,R,.001,mc_trials=1000,rng=np.random.default_rng(19426))
  print(label,\"arc\",v,\"paired sign MC\",z,\"lin obj\",10*np.log10(ds(y,p,.001)[0]/p[\"tr_Caa\"]),\"energy\",np.linalg.norm(y)**2)
for n,r,L,base in [(40,16,20,5000),(20,32,32,5100)]:
 err=[]
 for i in range(n):
  g=np.random.default_rng(base+i)
  y=g.standard_normal((16,L))+1j*g.standard_normal((16,L))
  y/=np.linalg.norm(y)
  v,z=[m[k](y,r,np.deg2rad(30.),1.,.001) for k in (\"crb_pt_naive\",\"crb_pt_fast\")]
  err.append(abs(z-v)/abs(v))
 print(\"pt replay\",r,L,max(err))
T,R=m[\"make_corr\"](4,.6),m[\"make_corr\"](3,.5)
g=np.random.default_rng(754); y=g.standard_normal((4,5))+1j*g.standard_normal((4,5));y/=np.linalg.norm(y)
gains=np.array([.8,1.,1.2])
for rr in (R,gains[:,None]*R*gains[None,:]):
 C=np.kron(T,rr)
 J=np.kron(y.T,np.eye(3))@C
 G=J@np.kron(y.T,np.eye(3)).conj().T
 M=G+(np.pi/2-1)*np.diag(np.diag(G))+(np.pi*.001/2)*np.eye(15)
 dense=np.trace(C).real-np.vdot(J,np.linalg.solve(M,J)).real
 fast=ds(y,m[\"precompute_ds\"](T,rr),.001)[0]
 print(\"diag\",np.diag(rr),\"commutator norm\",np.linalg.norm(rr@np.diag(np.diag(rr))-np.diag(np.diag(rr))@rr),\"relerr\",abs(dense-fast)/dense)
'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
web search: "Proofs for MSE-Optimal Estimation in One-Bit Quantized Systems" pilot phase Fesl arxiv ...
 succeeded in 17006ms:
units {'err_c_ds_kw': 6.480001995027784e-16, 'err_g_ds_kw': 2.5355591658341055e-15, 'err_g_ds_pub': 3.791404075044344e-15, 'ss_ub_valid': True, 'ss_ub_ratio': 1.0528477425648826, 'err_central_fd': 1.2051798519071473e-09, 'err_ud_u': 9.163421577770948e-14, 'err_ud_d': 2.2658037997800435e-13, 'err_ud_flat_d': 1.0050545910517651e-16, 'err_pt_fast_naive': 1.9257216038104101e-16}
8x8_L16 arc replay maxdiff 0.7092033224132024 eq -8.682898688110571 tdes -5.047999605363691 slot_alloc [0, 0, 0, 0, 1, 1, 3, 11]
Eq arc -8.682898688110571 paired sign MC -8.661728558898623 lin obj -10.764064663212318 energy 1.0
LinBest arc -7.861061441102145 paired sign MC -7.822928886758936 lin obj -10.902953792184176 energy 1.0000000000000004
TD arc -5.047999605363691 paired sign MC -4.970470728145249 lin obj -10.82562236239539 energy 1.0000000000000004
TD-phase arc -6.607852498005774 paired sign MC -6.523887444777719 lin obj -10.825622362395329 energy 0.9999999999999993
16x16_L20 arc replay maxdiff 1.1316256226603354 eq -8.679917580528171 tdes -4.963289738615019 slot_alloc [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 2, 4, 11]
Eq arc -8.679917580528171 paired sign MC -8.671888416746059 lin obj -10.016368870312862 energy 0.9999999999999998
LinBest arc -8.15376892091261 paired sign MC -8.155458916469593 lin obj -10.107251533915274 energy 1.0000000000000004
TD arc -4.963289738615019 paired sign MC -4.945612484458616 lin obj -10.051987923822317 energy 0.9999999999999971
TD-phase arc -6.449158717354716 paired sign MC -6.44654070409808 lin obj -10.051987923822326 energy 0.9999999999999998
pt replay 16 20 2.0810580385803343e-15
pt replay 32 32 9.996085305023105e-16
diag [1.+0.j 1.+0.j 1.+0.j] commutator norm 0.0 relerr 1.0066663146674503e-15
diag [0.64+0.j 1.  +0.j 1.44+0.j] commutator norm 0.5045711049990872 relerr 0.21566250218893807

hook: PreToolUse
web search: 
hook: PreToolUse Completed
exec
/bin/zsh -lc "ls prompts | rg '22'
rg -n 'Step 8|GATES|宏观|Trans' prompts/*22*" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas
 succeeded in 0ms:
round-22.md
3:runner `f`，模型 Fable，工作树 `afdm-funnel-f`（分支 `runner-f`），约 8 小时。规则见 [GATES.md](../GATES.md)、[FUNNEL.md](../FUNNEL.md)，本文件不写门槛。第 21 轮只跑了 1.5 小时，Eric 定为不计入 GATES §6 的计数。
9:  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-22.md
11:然后提交。读 GATES.md、FUNNEL.md、LESSONS.md、dropped.md。
19:产出提交到 runner-f：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-f.md（含 GATES §6 健康读数），小结写进 ideas/r22/fable_summary.md，末尾写一段规则别扭处。不 push。
26:| runner | 模型 | 主账本（GATES §4） | 为什么 |
40:  git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/dropped.md ideas/cards ideas/prompts/round-22.md
42:然后提交。读 GATES.md、FUNNEL.md、LESSONS.md、dropped.md，再看 round-22.md 的分工表找到你的主账本。
44:目标：找出能过 A 档的 idea（中上 Trans 一类）。主要在你的主账本里找题，卡片记这一账本；顺手碰到别的账本的好题也可以做，在 runs 里写明。选什么题、怎么做、做多深由你判断。跨家族评审用 codex exec（gpt-6.2-sol，只读模式）。用满时间；只有协议的停轮条件满足时才提前结束。停放卡和旧判决线索本轮不动。
48:产出提交到 runner-<x>：卡片放 ideas/cards/，丢弃的草稿记进 ideas/dropped.md，本轮记录写进 ideas/runs-<x>.md（含 GATES §6 健康读数），小结写进 ideas/r22/<x>_summary.md，末尾写一段规则别扭处。不 push。

web search: https://arxiv.org/abs/1910.09141
hook: PreToolUse
web search: 
hook: PreToolUse Completed
exec
/bin/zsh -lc "OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python -c 'import ast,runpy,numpy as np
from pathlib import Path
f=\"l2_I-20261205-g01.py\"; src=Path(f).read_text()
ns=runpy.run_path(f)
main=next(n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name==\"main\")
body=[s for s in main.body if 1198<=s.lineno<=1292]
loop=body[-1]
loop.body += ast.parse(\"records[wname]=(t_list,crb_list,papr_list,feas_list)\").body
ast.fix_missing_locations(loop.body[-1])
ns.update(n_mc_l64=20,records={})
exec(compile(ast.Module(body=body,type_ignores=[]),f,\"exec\"),ns)
for w,(t,c,p,z) in ns[\"records\"].items():
 print(w,\"nonfeasible indices\",np.flatnonzero(np.array(z)==0),\"ncrb limits\",min(c),max(c))
'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 1570ms:
  Multi-carrier L=64 AFDM 1-bit TD ISAC (n=20): 26.61ms, nCRB=-9.63dB, PAPR=1.98dB, feas=1.00
  Multi-carrier L=64 OFDM 1-bit TD ISAC (n=20): 27.46ms, nCRB=-9.63dB, PAPR=2.04dB, feas=0.95
AFDM nonfeasible indices [] ncrb limits -9.670192119833223 -9.513906006342332
OFDM nonfeasible indices [13] ncrb limits -9.671580593628779 -9.489199971078328

web search: https://arxiv.org/html/1912.08508
hook: PreToolUse
hook: PreToolUse Completed
exec
/bin/zsh -lc "git status --short -- PREDICTIONS_I-20261205-g01.md l2_I-20261205-g01.py out_g02 ../cards/I-20261205-g01.md
GIT_OPTIONAL_LOCKS=0 git log -4 --format='%h %ad %s' --date=iso -- PREDICTIONS_I-20261205-g01.md l2_I-20261205-g01.py out_g02
rg -n '\"mean_ser\"|\"t_pre_ms\"' out_g02/summary_I-20261205-g01.json | head -37" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 0ms:
git: warning: confstr() failed with code 5: couldn't get path of DARWIN_USER_TEMP_DIR; using /tmp instead
git: error: couldn't create cache file '/tmp/xcrun_db-mtPuZS3p' (errno=Operation not permitted)
git: warning: confstr() failed with code 5: couldn't get path of DARWIN_USER_TEMP_DIR; using /tmp instead
git: error: couldn't create cache file '/tmp/xcrun_db-LcblTsJG' (errno=Operation not permitted)
8e04e3b36 2026-12-05 01:08:44 +0800 r22(g): record formal deinlab L2 evidence for I-20261205-g01
513880bc5 2026-12-05 00:56:37 +0800 r22(g): exact g1-monotonic left-endpoint certificate in exact_ud_vec
950cf54d3 2026-12-05 00:53:45 +0800 r22(g): guarantee leftmost zero-loss tie-break in exact_ud_vec across x86_64/ARM64
1ff15e8a7 2026-12-05 00:52:39 +0800 r22(g): fix x86_64 flat-region float rounding in exact_ud_vec
32:        "mean_ser": 0.008144375,
44:        "mean_ser": 0.0082675,
56:        "mean_ser": 0.008140625000000002,
68:        "mean_ser": 0.0082675,
968:          "t_pre_ms": 0.1635439693927765
976:            "mean_ser": 0.008220624999999999,
987:            "mean_ser": 0.008053749999999998,
998:            "mean_ser": 0.008220624999999999,
1051:          "t_pre_ms": 0.14235172420740128
1059:            "mean_ser": 0.0008871875,
1070:            "mean_ser": 0.0006853124999999999,
1081:            "mean_ser": 0.0008871875,
1134:          "t_pre_ms": 0.2290140837430954
1142:            "mean_ser": 0.0084583984375,
1153:            "mean_ser": 0.008197070312499999,
1164:            "mean_ser": 0.0084583984375,
1217:          "t_pre_ms": 0.6963973864912987
1225:            "mean_ser": 0.00844794921875,
1236:            "mean_ser": 0.0080275390625,
1247:            "mean_ser": 0.00844794921875,
1300:          "t_pre_ms": 0.7188152521848679
1308:            "mean_ser": 0.008712939453125,
1319:            "mean_ser": 0.008517041015624999,
1330:            "mean_ser": 0.008712890625,
1383:          "t_pre_ms": 0.7090689614415169
1391:            "mean_ser": 0.0086841552734375,
1402:            "mean_ser": 0.0084716552734375,
1413:            "mean_ser": 0.0086841552734375,

hook: PreToolUse
hook: PreToolUse Completed
exec
/bin/zsh -lc "OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python -c 'import runpy,numpy as np,time,json
m=runpy.run_path(\"l2_I-20261205-g01.py\")
run=m[\"run_solver\"]
original=run.__globals__[\"exact_ud_vec\"]
ms=0.
def measure(*args):
 global ms
 t=time.perf_counter()
 try:return original(*args)
 finally:ms+=(time.perf_counter()-t)*1e3
run.__globals__[\"exact_ud_vec\"]=measure
for Nt,Nr,K,L in ((16,16,4,20),(16,32,4,32),(32,64,8,64)):
 pre=m[\"precompute_ds\"](m[\"make_corr\"](Nt,.50),m[\"make_corr\"](Nr,.50))
 arms=(\"DS_Loewner_ADMM_BB\",\"KW_Batch_ADMM_BB\")
 accum={a:[] for a in arms}
 for i in range(5):
  b=m[\"make_isac_block\"](Nt,Nr,K,L,L/20,30.,.01,.5,.5,3000+i)
  for a in (arms if i%2==0 else arms[::-1]):
   ms=0.
   r=run(a,b,pre)
   if i:accum[a].append((r[\"time_ms\"],ms,r[\"outer_iters\"]))
 print(Nt,Nr,L,{a:np.mean(v,axis=0).tolist() for a,v in accum.items()})
x=json.load(open(\"out_g02/summary_I-20261205-g01.json\"))
raw=x[\"exp1\"][\"raw\"]
D=\"DS_Loewner_ADMM_BB\"; K=\"KW_Batch_ADMM_BB\"; S=\"SS_Lin26_MMCF_MatFree\"; P=\"Pub_Lin26_MMCF\"
w=x[\"exp1\"][\"speedups\"][\"DS_vs_Pub_Lin26\"]
c1e1=all(np.mean(raw[D][k])-np.mean(raw[P][k])<=.2 for k in (\"ncrb\",\"arc\")) and np.mean(raw[D][\"ser\"])<=.015 and np.mean(raw[D][\"feas\"])>=.95 and w[\"point\"]>=100 and w[\"ci_lo\"]>=80
oks=[]
for (scale,v),(pt,lo) in zip(x[\"exp2\"][\"summary\"].items(),[(1.8,1.5)]*2+[(2.5,2)]*2+[(5,4)]*2):
 r=x[\"exp2\"][\"raw\"][scale]
 d,k,s=[np.mean(r[a][\"ncrb\"]) for a in (D,K,S)]
 w,v2=v[\"speedup_vs_KW\"],v[\"speedup_vs_SS_MMCF\"]
 oks.append((abs(d-k)<=.05 and d-s<=.2 and np.mean(r[D][\"feas\"])>=.95,v2[\"point\"]>=2 and v2[\"ci_lo\"]>=1.5,w[\"point\"]>=pt and w[\"ci_lo\"]>=lo))
tags=[\"8x8_L16\",\"16x16_L20\"]
e3=x[\"exp3\"]; strong=[e3[t][\"rho_0.95\"][\"snr_30\"] for t in tags]
c2=[all(c[\"eq_online_ms\"]<2 for c in strong)]
c2.extend(np.mean(c[\"linopt_arc_raw\"])-c[\"eq_arc_db\"]>=.75 for c in strong)
c2.extend(c[\"tdes_arc_db\"]-c[\"eq_arc_db\"]>=1.5 for c in strong)
c2.append(all(e3[t][r][\"snr_30\"][\"eq_arc_db\"]-np.mean(e3[t][r][\"snr_30\"][\"linopt_arc_raw\"])<=.1 for t in tags for r in (\"rho_0.00\",\"rho_0.50\")))
mcerr=max(abs(v[\"snr_30\"][f\"{a}_mc_db\"]-v[\"snr_30\"][f\"{a}_arc_db\"]) for t in tags for v in e3[t].values() if isinstance(v,dict) for a in (\"eq\",\"tdes\",\"linopt\"))
c2.append(mcerr<=.25)
c1=bool(c1e1 and all(all(row) for row in oks)); c2ok=all(c2)
print(\"independent formal\",c1e1,oks,c2,c1,c2ok,c1 and c2ok)
assert [c1,c2ok,c1 and c2ok]==[x[\"formal_verdicts\"][a] for a in [\"PASS_CLAUSE_1\",\"PASS_CLAUSE_2\",\"PASS_PRIMARY\"]]
'" in /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22
 succeeded in 4500ms:
16 16 20 {'DS_Loewner_ADMM_BB': [41.363104013726115, 26.858770404942334, 12.25], 'KW_Batch_ADMM_BB': [58.033343870192766, 28.267030487768352, 12.25]}
16 32 32 {'DS_Loewner_ADMM_BB': [41.2774586584419, 23.374479613266885, 13.5], 'KW_Batch_ADMM_BB': [76.87261421233416, 17.291551106609404, 13.5]}
32 64 64 {'DS_Loewner_ADMM_BB': [64.0600937185809, 11.666239588521421, 13.25], 'KW_Batch_ADMM_BB': [544.9708019150421, 11.946226470172405, 13.25]}
independent formal True [(np.True_, True, False), (np.True_, True, False), (np.True_, True, False), (np.True_, True, True), (np.True_, True, True), (np.True_, True, True)] [False, np.True_, np.True_, True, True, True, True] False False False

codex
## 第一拍｜最强拒稿理由

冻结的两个子条款都失败。批量 Kronecker–Woodbury 基线在 S1–S3 的加速比低于门槛 **23%–29%**，等时隙注水在两个强相关测试点耗时 **2.292、2.427 ms**，超出 2.0 ms 上限 **15%–21%**。两项都是预注册主判据的组成部分。第 4 节可以给单项算力结果评级，第 5 节决定整卡去留。这些偏差也超出了第 5 节的「差一点」窗口。[项目门槛](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:57) · [冻结预注册](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/PREDICTIONS_I-20261205-g01.md:57)

最强的论文级反驳是，**140× 混合了矩阵化简和求解器更换，而实验 3 把时隙功率与相位一起改了。** 前者无法单独归给 Loewner 梯度，后者无法推出通感系统应该改用等功率时隙。

## 第二拍｜独立复算与裁决

**实验 1：对已发表方法的加速成立。** 从逐帧数据重做配对自助抽样，热启动为 **140.04× [121.32, 165.30]**，计入 **0.260 ms** 预计算后为 **138.89× [120.42, 163.74]**。按 Lin’26 原文的罚参数调度复算前五帧，得到 **149.64× [125.78, 182.43]**，两臂均 5/5 可行。20 帧中各臂均可行，双谱法与发表法的归一化克拉美–罗下界、完整反正弦均方误差，逐帧最大绝对差分别为 **0.0162、0.0101 dB**，实测符号错误率为 **0.827% 对 0.814%**。这组数字超过第 4 节 S 档数值线。证据来自同一脚本中的密集重实现，日志记录了单线程环境变量，未记录实际线程池和 CPU 核绑定，亦未证明该实现已调到同精度下最快。[逐帧数据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:109) · [Lin’26 原文](/https://arxiv.org/html/2604.07150v2#S6.SS3)

**实验 2：双谱化简确有独立贡献，阵列交叉点未被识别。** 下表为逐帧重算的加速比及配对 95% 置信区间。

| 尺度 | 对共享谱主化法 | 对批量 Kronecker–Woodbury |
|---|---:|---:|
| S1 | 2.32× [2.13, 2.56] | 1.32× [1.24, 1.40] |
| S2 | 4.33× [3.83, 4.94] | 1.38× [1.30, 1.47] |
| S3 | 2.85× [2.62, 3.14] | 1.78× [1.67, 1.91] |
| S4 | 3.56× [3.22, 4.00] | 2.76× [2.53, 3.05] |
| S5 | 3.88× [3.60, 4.17] | 6.48× [6.01, 6.99] |
| S6 | 4.69× [4.34, 5.05] | 5.89× [5.51, 6.26] |

三臂每个尺度均为 40/40 可行。双谱法对批量基线的逐帧精度差小于 \(1.6\times10^{-7}\) dB，对共享谱主化法最大差为 0.093 dB。冷启动不改变任何一档的判定。批量基线与双谱法共用投影和梯度步长规则，各尺度平均求值次数也相同，因此这列隔离了双谱求值与梯度实现的合计收益。共享谱主化法已经用了双谱结构，且更新规则和求值次数都不同。原运行没有分项计时，无法拆出共享投影的贡献。S3 到 S4 同时增加接收天线数和帧长，**只能确认所测配置的加速，不能把 \(N_r=32\)–64 当作普适交叉点**。[求解器](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:418) · [逐帧数据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:1457)

**实验 3：量化收益真实，功率分配归因失败。** 在发射相关系数 0.95、参考信噪比 30 dB 下，完整反正弦模型重算得到对 LinOpt **+1.24 至 +1.35 dB**、对 TD-ES **+3.63 至 +3.72 dB**。代码确实对实部和虚部取 `sign()`，已记录的蒙特卡洛均值与解析值最大相差 **0.080 dB**。但在 40 dB，对 LinOpt 的解析优势只剩 **0.11–0.16 dB**。我在两种尺寸上只给 TD-ES 的重复时隙加相位偏移，保持功率、时隙分配与线性化目标值不变，完整反正弦误差便改善 **1.49–1.56 dB**。这直接削弱了等功率归因，也有已发表的一位量化相位偏移训练先例。该实验没有通信约束，且 LinOpt 每次初始化实际只用了 250 次量化采样，预注册写的是每个波形 1,000 次。[量化与采样代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:1091) · [Myers 等，§3.2](https://arxiv.org/pdf/1910.09141#page=3)

**实验 4 与适用边界。** 点目标单次求值复算为 **106.49× [105.77, 107.20]** 和 **2243.16× [2207.02, 2280.76]**，按原种子重算的相对误差约 \(10^{-15}\)。快臂每对取 20 次均值，慢臂只计一次，且两者只比较求值。多载波记录为 **20.74 / 20.82 ms**，本地复跑确认两种波形的下界都约 **−9.63 dB**，可行帧为 **20/20、19/20**。该分支用平坦信道和线性化目标，未执行时域硬量化。双谱等价性依赖接收端各天线具有相同的边际方差，并且只对 Bussgang **线性化**目标成立。我用非等方差接收协方差作反例，双谱值相对密集公式偏离 **21.6%**。原始文件未保存逐帧原始约束残差，因此正式运行的可行率按已存标记复核。[实验 4 代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:1155) · [运行日志](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/l2_g02.log:29)

**KILL。** 独立重算确认 `PASS_PRIMARY = false`。对 Lin’26 密集实现的提速是有效的局部结果，但冻结协议不允许用它覆盖失败条款，实验 3 也未建立足以独立支撑中上 Transactions 投稿的通感设计结论。[正式判定](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:5242)
hook: Stop
hook: Stop Completed
tokens used
159,126
## 第一拍｜最强拒稿理由

冻结的两个子条款都失败。批量 Kronecker–Woodbury 基线在 S1–S3 的加速比低于门槛 **23%–29%**，等时隙注水在两个强相关测试点耗时 **2.292、2.427 ms**，超出 2.0 ms 上限 **15%–21%**。两项都是预注册主判据的组成部分。第 4 节可以给单项算力结果评级，第 5 节决定整卡去留。这些偏差也超出了第 5 节的「差一点」窗口。[项目门槛](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md:57) · [冻结预注册](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/PREDICTIONS_I-20261205-g01.md:57)

最强的论文级反驳是，**140× 混合了矩阵化简和求解器更换，而实验 3 把时隙功率与相位一起改了。** 前者无法单独归给 Loewner 梯度，后者无法推出通感系统应该改用等功率时隙。

## 第二拍｜独立复算与裁决

**实验 1：对已发表方法的加速成立。** 从逐帧数据重做配对自助抽样，热启动为 **140.04× [121.32, 165.30]**，计入 **0.260 ms** 预计算后为 **138.89× [120.42, 163.74]**。按 Lin’26 原文的罚参数调度复算前五帧，得到 **149.64× [125.78, 182.43]**，两臂均 5/5 可行。20 帧中各臂均可行，双谱法与发表法的归一化克拉美–罗下界、完整反正弦均方误差，逐帧最大绝对差分别为 **0.0162、0.0101 dB**，实测符号错误率为 **0.827% 对 0.814%**。这组数字超过第 4 节 S 档数值线。证据来自同一脚本中的密集重实现，日志记录了单线程环境变量，未记录实际线程池和 CPU 核绑定，亦未证明该实现已调到同精度下最快。[逐帧数据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:109) · [Lin’26 原文](/https://arxiv.org/html/2604.07150v2#S6.SS3)

**实验 2：双谱化简确有独立贡献，阵列交叉点未被识别。** 下表为逐帧重算的加速比及配对 95% 置信区间。

| 尺度 | 对共享谱主化法 | 对批量 Kronecker–Woodbury |
|---|---:|---:|
| S1 | 2.32× [2.13, 2.56] | 1.32× [1.24, 1.40] |
| S2 | 4.33× [3.83, 4.94] | 1.38× [1.30, 1.47] |
| S3 | 2.85× [2.62, 3.14] | 1.78× [1.67, 1.91] |
| S4 | 3.56× [3.22, 4.00] | 2.76× [2.53, 3.05] |
| S5 | 3.88× [3.60, 4.17] | 6.48× [6.01, 6.99] |
| S6 | 4.69× [4.34, 5.05] | 5.89× [5.51, 6.26] |

三臂每个尺度均为 40/40 可行。双谱法对批量基线的逐帧精度差小于 \(1.6\times10^{-7}\) dB，对共享谱主化法最大差为 0.093 dB。冷启动不改变任何一档的判定。批量基线与双谱法共用投影和梯度步长规则，各尺度平均求值次数也相同，因此这列隔离了双谱求值与梯度实现的合计收益。共享谱主化法已经用了双谱结构，且更新规则和求值次数都不同。原运行没有分项计时，无法拆出共享投影的贡献。S3 到 S4 同时增加接收天线数和帧长，**只能确认所测配置的加速，不能把 \(N_r=32\)–64 当作普适交叉点**。[求解器](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:418) · [逐帧数据](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:1457)

**实验 3：量化收益真实，功率分配归因失败。** 在发射相关系数 0.95、参考信噪比 30 dB 下，完整反正弦模型重算得到对 LinOpt **+1.24 至 +1.35 dB**、对 TD-ES **+3.63 至 +3.72 dB**。代码确实对实部和虚部取 `sign()`，已记录的蒙特卡洛均值与解析值最大相差 **0.080 dB**。但在 40 dB，对 LinOpt 的解析优势只剩 **0.11–0.16 dB**。我在两种尺寸上只给 TD-ES 的重复时隙加相位偏移，保持功率、时隙分配与线性化目标值不变，完整反正弦误差便改善 **1.49–1.56 dB**。这直接削弱了等功率归因，也有已发表的一位量化相位偏移训练先例。该实验没有通信约束，且 LinOpt 每次初始化实际只用了 250 次量化采样，预注册写的是每个波形 1,000 次。[量化与采样代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:1091) · [Myers 等，§3.2](https://arxiv.org/pdf/1910.09141#page=3)

**实验 4 与适用边界。** 点目标单次求值复算为 **106.49× [105.77, 107.20]** 和 **2243.16× [2207.02, 2280.76]**，按原种子重算的相对误差约 \(10^{-15}\)。快臂每对取 20 次均值，慢臂只计一次，且两者只比较求值。多载波记录为 **20.74 / 20.82 ms**，本地复跑确认两种波形的下界都约 **−9.63 dB**，可行帧为 **20/20、19/20**。该分支用平坦信道和线性化目标，未执行时域硬量化。双谱等价性依赖接收端各天线具有相同的边际方差，并且只对 Bussgang **线性化**目标成立。我用非等方差接收协方差作反例，双谱值相对密集公式偏离 **21.6%**。原始文件未保存逐帧原始约束残差，因此正式运行的可行率按已存标记复核。[实验 4 代码](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/l2_I-20261205-g01.py:1155) · [运行日志](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/l2_g02.log:29)

**KILL。** 独立重算确认 `PASS_PRIMARY = false`。对 Lin’26 密集实现的提速是有效的局部结果，但冻结协议不允许用它覆盖失败条款，实验 3 也未建立足以独立支撑中上 Transactions 投稿的通感设计结论。[正式判定](/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r22/out_g02/summary_I-20261205-g01.json:5242)
