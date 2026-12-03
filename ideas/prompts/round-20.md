# 第 20 轮：收口轮（v3 规则首轮，Eric 2026-11-30）

本轮不开新切口，只把手上欠的账结掉。规则以 [GATES.md](../GATES.md) 和 [FUNNEL.md](../FUNNEL.md) 为准，本文件不写门槛。A 档尺寸还没校准，按 GATES 开头的"过渡"一行执行：只记读数和 S 判定，按 v2 预注册判过的不改标。

## 每个 runner 第 0 步（同步规则）
```bash
# 在本工作树的 00_Inbox/AFDM-channel-estimation 目录下执行
git checkout main -- ideas/GATES.md ideas/FUNNEL.md ideas/LESSONS.md ideas/PROBLEMS.md ideas/prompts/round-20.md
git commit -m "Sync funnel v3 rules and round-20 prompt from main"
```
注意：只同步这几份文件，不合并 main；不用 `git add .`；不 amend。

## 分工

| runner | 模型 | 任务 | 时间上限 |
|---|---|---|---|
| `g` | Neon high，第二段 Carbon high | 先做 G2B 跨重传查新（已交卷）；第二段重建评测台（见下） | 1.5 小时；第二段 6 小时 |
| `h` | Neon xhigh | P-m-15b-02 已知信道分支：补秩约束干扰抑制合并（IRC）基线和 R2 核对，过开发集闸门才锁台 | 4 小时，deinlab ≤10 核 |
| `f` | 原会话继续 | p15 的 60 km/h 跑完后写报告 | 跑完即止 |
| `k`、`m` | — | 本轮不开 | — |

k 的导频上限测试已出结果（`runner-k` 分支 `42f27a847`，3 dB 和 6 dB 两档都没过联合门）。Claude 已审计，由 Claude 登记，不再追加对照。

### runner g（G2B 查新）
```text
你是 runner g，在 afdm-funnel-g 工作树。先做第 0 步同步，再读 ideas/GATES.md、ideas/runs-g.md 第 813–850 行（G2B-harq-mimo-ir 立题与结果）、afdm-funnel-k 工作树的 ideas/r18/audit_g2b_closure.md。
任务：对 G2B 做跨重传查新，按 GATES §3 第 4 问执行：按数学形式跨领域查，覆盖 IR-HARQ 跨重传联合信道估计与检测、跨包相干合并、双色散 MIMO 短包重传；用 FUNNEL.md「工具」里的 search_papers.py 和 fetch_paper.sh，最接近的 3 篇要读正文。
输出 ideas/r20/g2b_novelty.md：最接近工作表（出处、四轴重叠、级别）、一句 delta、判定（Level 1 杀 / Level 2 只在正面胜过最近先例时放行 / Level ≥3 放行）、读到了什么、没读到什么。不跑仿真。提交后退出。
```

### runner h（m15b02 已知信道分支）
```text
你是 runner h，在 afdm-funnel-h 工作树。先做第 0 步同步，再读 ideas/GATES.md、ideas/r19/closure_m15b02_stage0.md、ideas/r19/audit_nondet_m15b02.md、ideas/PROBLEMS.md 第三节 P-m-15b-02 行，以及第 18 轮已知期望信道分支的结果。
任务：
1. R2：给出单射线与双色散乘积信道、干扰方零导频这些设定的 3GPP 或文献出处；找不到就写明，停在这一步，报告退出。
2. 按 GATES §1 补对手：秩约束干扰抑制合并（IRC），给它同样的已知期望信道、按 R1 在开发集上调参（最优点在网格边就外扩），配对等的数据辅助迭代。
3. 写 ideas/r20/PRE_REG_m15b02_known.md 并提交：开发集闸门（R5），用 GATES §4 的 S 列和账本，种子与历史全部区间互斥。闸门不过就写报告退出，不锁台、不跑 holdout。
4. 报告 ideas/r20/m15b02_known.md：三层写法（观察 / 预注册判定 / 未验证解释）。
远程：/data/guoyikun/tmp/funnel_h_r20/，tmux g_funnel_h_r20，≤10 核，单线程 BLAS；本机不跑 >3 秒的计算。完成后删除 scratch，记 md5。
```

### runner f（p15 收尾）
```text
在原会话继续。60 km/h 的 Sang 档跑完后，写 ideas/r19/fable/p15_sang_track.md：90 和 60 km/h 两档的 P 判定、配对 CI、训练是否收敛（预注册的 0.03 标记及最后 630 步的增益）、按三层写法给出解释。按 GATES §5，不再追加新的对照：图样与估计器拆开的 2×2、分布外格子、标准信道这三项只写进局限栏。提交后退出。
```

### runner g 第二段（G2B 评测台重建，Eric 11-30 定）
起因：[R2 探针](../r20/claude_g2b_r2_probe.md)显示，旧评测台"独立复高斯接收向量 + 跨 20 帧原样保留"没有对应的物理区间。模型建议用 Carbon high（物理建模没有秒级裁判）；时间上限 6 小时；deinlab ≤10 核。
```text
你是 runner g，在 afdm-funnel-g 工作树。先重新同步：git checkout main -- ideas/GATES.md ideas/prompts/round-20.md ideas/r20/claude_g2b_r2_probe.md，然后提交。读 GATES.md、claude_g2b_r2_probe.md、你的 r20/g2b_novelty.md、harnesses/H-g-harq-mimo-ir.py。旧评测台已按 MD5 锁定，不得修改。
1. R2（先写 ideas/r20/g2b_cdl_physics.md 并提交，再写代码）：主场景定为上行（终端 4 发、基站 4 收，ULA）。按 TR 38.901 CDL 的射线级模型建：路径在各发射天线之间共享，每条射线带发射和接收导向向量，并按 7.5 节随时间演化多普勒。逐项写出所用表号和数值（簇时延与功率、角度、c_ASA/c_ASD、Table 7.5-3 射线偏移），以及载频、子载波间隔、速度、时延扩展换算成本台 ν、τ 的过程。下行（终端接收）只作次要读数。查不到出处的写明，并停在这一步。
2. 新建 harnesses/H-g-harq-mimo-ir-cdl.py：能 import 旧台的就 import，只替换信道生成；两包取同一组射线在 t 和 t+ΔT 的值，再乘 φ_LO。文件开头写一行：来源、改了什么、为什么不能直接调用旧台。功率、带宽、导频、码字契约不变。单测：单射线、零角度扩展时退化为 g1 = u·g0；复现 R2 探针的 ρ 表，误差 ≤0.02。
3. 对手按 GATES §1 配满，三条：①旧的解耦 MMV 钢人；②参数化多包估计器：时延、多普勒、到达角、离开角跨包共享，各包每径复增益各自估，带离网细化；③最接近的已发表方法（Hu TSP'20 / Yi-Myers 的部分相干估计）按原法移植，带离网 ν 细化。全部按 R1 在开发集上调参，按 R3 给同样轮数的 Turbo 反馈，导频相同。
4. 候选 S4、S5 代码不改。R4 单因子归因：S4 只把"秩 1 锁定"换成"共享角度锁定"。
5. 写 ideas/r20/PRE_REG_g2b_cdl.md 并提交后再跑：开发集闸门（R5），用 GATES §4 的 S 列性能账，对三条对手中最强的那条判；附跑前预测；种子与历史全部区间互斥。闸门不过就写报告退出，不跑 holdout。
6. 报告 ideas/r20/g2b_cdl.md，按三层写法。远程目录 /data/guoyikun/tmp/funnel_g_r20/，tmux 会话 g_funnel_g_r20，单线程 BLAS；本机不跑超过 3 秒的计算。完成后删除 scratch，记下 md5。
```

## Claude 合流（各 runner 交卷后）
1. 审计 f、g、h 的报告：原始 JSON 与报告是否一致，判定是否按预注册执行。
2. 登记进 PROBLEMS.md 和卡片：k01+k02 写进导频上限的结果；S1、G2B、m15b02 按审计结果写明状态。
3. STATE.md 补第 15–19 轮入口；重新生成 BOARD；运行镜像 `sync.sh`。
4. 第 20 轮的健康读数写进 runs.md（GATES §6）。

## 本轮结束条件
三项都交卷，或者到了各自的时间上限。之后在 A 档尺寸校准完成之前，不开第 21 轮。
