You are an independent, rigorous cross-family reviewer (`gpt-6.2-sol` in read-only mode) performing **Step 6 (Novelty, Public-Pain, Ledger & Intrinsic-Importance Pre-Screen before L2 simulation)** for Round 22 of the AFDM/ISAC idea funnel.

IMPORTANT PROTOCOL RULES (v3, approved by Eric 2026-11-30 / 2026-12-03 — these override any older Nov-24/25 v2 wording):
1. Read `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/GATES.md` and `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md` FIRST. Those two files are the sole source of truth for thresholds, rival rules, and scope boundaries:
   - Primary target is **A-tier** (mid-upper IEEE Transactions level); **S-tier** is recorded as bonus readout if reached.
   - For the **检出率（等虚警）** ledger (`GATES.md` §4): **A-tier** = point estimate `>= +8 pp` AND paired 95% CI lower bound `>= +5 pp` against the strongest published method / matched textbook Steelman; **S-tier** = `>= +15 pp` / `>= +10 pp`.
   - ISAC cards MUST jointly evaluate both communication metrics (e.g. coded `FER` at matched net payload bits & matched total energy) and sensing metrics (`Pd @ Pfa`) with genuine coupling.
   - Cross-waveform rule (`GATES.md` §1 line 17): A-tier does NOT require beating mainstream waveforms (`OFDM/OTFS`), only running them alongside on equal terms and reporting honestly.
   - Anti-false-kill symmetry (`SKILL.md` Step 6): Do NOT kill a card by abstract tool name alone (e.g. "NOMP exists") or by inventing an unpublished cross-paper hybrid system. Classify as **(1a)** (novel operator/structure), **(1b)** (non-trivial target-structure adaptation / interface-deadlock resolution where `naive_port` or published methods break down by >= the ledger threshold), **(2)** (trivial symbol swap `F_N -> A`, already solved in an isomorphic setting in a single published paper, or a static 5-min offline 1D parameter sweep), or **(3)** (blocked by hidden cost). Only `(1a)` and `(1b)` advance to Step 7 L2.
2. Do NOT modify any files. You may read any file in `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/` and `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/`, and you may run read-only `python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/search_papers.py` if needed.

## Candidate Card to Audit (Batch 1)
- Card file: `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/cards/I-20261204-m01.md`
- Executed L1 probe scripts:
  - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d2e_osr_clean_fix.py`
  - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d2d_osr_full_isac_audit.py`
  - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-m/00_Inbox/AFDM-channel-estimation/ideas/r22/probes/m_probe_d2b_osr_dechirp_clutter_res.py`
- Cached full texts of anchor & closest papers (already extracted for verification):
  - `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/m_r22_zhu_twc26_fmcw_afdm_2511_12308.txt` (Zhu, Fan Liu & Arslan, *IEEE TWC* 2026)
  - `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/r22_luo26_ca_afdm_isac.txt` or search `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/` for `2610.40107` / `luo_jstsp26` (Qu Luo, Pei Xiao & Hanzo, *IEEE JSAC* 2026 & *IEEE JSTSP* 2026)
  - `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/m_r22_han_trs23_subnyq_ofdm_2308_02076.txt` (Han, Kang & Hong, *IEEE TRS* 2023)
  - `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/m_r22_pu_jsac25_subnyq_otfs_2502_04663.txt` (Pu et al., *IEEE JSAC* 2025)
  - `/Users/guoyikun/.cache/idea-funnel/pdf_cache/papers/li_2608_afdm_isac_fdd.txt` (Li, Pan et al., Aug 2026)

## Required Output Format (in Chinese, technical citations/identifiers in English)
- 一句话结论：**值得进 L2 仿真（1a 或 1b） / 有条件值得做 / 不值得做（省去 L2）**
- 固有重要性（抛开先例，按 IEEE TWC/TCOM/JSAC 标准）：**高 / 中 / 低** — <一句理由>
- 白话 + 一个类比（3–5 句）
- 最接近的工作（≥5 篇，每篇一句“做了什么、与本卡差在哪”，带 DOI/arXiv，注明读了全文还是摘要；特别跨领域核查 FMCW/Stretch Processing 雷达与 Sub-Nyquist 雷达是否已有单篇同构解）
- 查新与直套判断：**未见 (1a) / 跨体制已有但非平凡适配成立 (1b) / 硬套或同设定已占或静态扫参伪痛点 (2) / 隐性开销受阻 (3)**
- 为什么没人做或直套为何失效：(1a)/(1b)/(2)/(3) 之一 + 具体算子/物理证据
- 真实系统里的影响：会改变什么设计决定、量级、物理前提（模拟去斜率 + 窄带抗混叠 LPF + 1/D 低速 ADC）是否成立
- 最强的反对意见（一句，供 L2 预注册重点设防）
- 顶刊痛点出处：成立 / 不成立（核对 Zhu TWC'26 与 Qu Luo JSAC'26 原文陈述与参数）；账本与门槛：检出率（等虚警）+ ISAC 通信编码 FER 够得着 / 够不着
- 如果进 L2，最便宜且最致命的 L2 检验设计建议（必含需要补齐的最强同硬件钢人基线、单因子消融、模拟滤波器现实性及任何潜在漏洞提醒）
- 末尾单列一行：`STEP6_VERDICT [I-20261204-m01]: (1a) / (1b) / (2) / (3)`
