# `I-20261205-h05` 第 25 轮结果：PT-RS 钢人补测 + holdout2 + 机械判定

接手说明：runner h（Gemini）在冻结 holdout2 预注册并写好 `ptrs_check.md` 后停止；本文件之后的全部 h05 工作由 Claude Opus 5.5 会话完成（2026-12-05 23:38 起）。§6 健康读数所需信息集中在第 5 节。

## 1. PT-RS 钢人补测（规则 [`ptrs_check.md`](ptrs_check.md)，提交 `879f2a8e3`，跑前冻结）

- 脚本 [`ptrs_check_h05.py`](ptrs_check_h05.py)（提交 `5bd147a5e`）。`Prop_MultiLag_CrossLink` 走**未改动的冻结模块**；6 个全双工钢人与半双工核验臂走同一冻结源码的 10 处字符串补丁（每处断言恰好命中一次），钢人代码逐行仍是冻结版本。回归：关闭 PT-RS 时补丁模块与冻结代码逐帧 `FER/BER` 完全一致（19 dB、22 dB 各 2 帧）。
- 实现：每符号腾出 8 个 DAFT 数据位（205 → 197，置零，导频幅度不变，发射功率仍归一为 1）；沿用冻结的 13120 位交织器，在交织后比特流上等距打孔 512 位（发 12608 位，信息位仍 6554，等效码率 0.520），收端零 LLR 补位后解交织。锚点位置 `n = 16, 48, …, 240`，解缠绕 + 线性插值、减去首锚点后作为每次调用 `blind_ul_tridiag_rx` 的 `theta_sym` 初值，再跑冻结的三对角 Wiener 高斯-牛顿精修（即每个外环轮次都重新取锚点，按 `ptrs_check.md` §2.2 原文）。
- 锚点测量（预注册主读法 `residual`）：在各钢人自身的消杂波残差（经其自身 `ul_ph` 预消旋）上，以真实无相噪上行样点为参考做 8 天线最大比合并取相位——参考用真信道、真符号（免除上行自身符号间干扰，偏向钢人），干扰含真实残余杂波 + 目标回波 + 热噪 + ADC 量化。
- 补充读法 `genie_thermal`（**非预注册**，仅作观测）：锚点 = 真实残余相位 + 方差 `1/(2·M_R·P_ul)` 的热噪（即诊断脚本的模型，残余杂波碰不到锚点）。
- 种子：只用 `dev` 20261220（块 20262920 / 20263120 / 20263420，`CRAP` 流 +777777），每点 `n_H1 = 64`；脚本白名单断言，未触碰 20269901 / 20279901 派生的任何种子。
- 跨家族静态审查：`gpt-6.2-sol`（`codex exec --sandbox read-only`，约 1.5 min），全文 [`ptrs_check_h05_sol_audit.txt`](ptrs_check_h05_sol_audit.txt)，判 `FIX-FIRST`。处理：① 打孔顺序改为在交织后比特流上打孔（照 `ptrs_check.md` 原文，已改）；② 比值分母下限——保留冻结门估计器 `sum(best)/max(sum(Prop), 0.5)`，另记原始错帧数并设 `zero_prop_error_edge_case` 标记（实际三点 Prop 错帧 11/8/2，边界情况未出现）；③ 锚点幅度随随机载荷起伏、多径分数时延混入相邻样点相位——属真实测量物理，保留主读法，用 `genie_thermal` 给乐观上界；④ 路径布局——部署按 `l2/` 同级目录，非缺陷。
- 运行：`deinlab` tmux `g_funnel_h_r25_ptrs`，4 核，`638 s`（≈ `0.71` 核时）。结果 [`ptrs_check_h05_summary.json`](ptrs_check_h05_summary.json)（MD5 `0fe05308091430da78f45eb2e37ee4b6`）、[`ptrs_check_h05.log`](ptrs_check_h05.log)（MD5 `9d78935afca93678ff4ec660e0f35de3`），远端=本地；JSON 内含 `_argv`、`_config`、冻结脚本 MD5 `d9f238d3…`、冻结配置 MD5 `584a733d…`。

### 观测

| UL SNR | Prop（无 PT-RS） | 最强钢人+PT-RS（`residual`） | 比值 [对 6 钢人最差 95% CI] | 最强钢人+PT-RS（`genie_thermal`） | 比值 [最差 CI] | HD+PT-RS |
|---|---|---|---|---|---|---|
| 17 dB | 0.1719（11/64） | `Keskin_DomTap` 0.8125（52/64） | 4.73× [3.06×, 9.17×] | `Keskin_DomTap` 0.6094 | 3.55× [2.33×, 6.80×] | 0（两种读法） |
| 19 dB | 0.1250（8/64） | `Keskin_DomTap` 0.6719（43/64） | 5.38× [3.20×, 13.0×] | `Keskin_DomTap` 0.3750 | 3.00× [1.91×, 6.67×] | 0 |
| 22 dB | 0.0312（2/64） | `Keskin_DomTap` 0.4688（30/64） | 15.0× [6.00×, 64.0×] | `Keskin_DomTap` 0.3125 | 10.0× [4.00×, 44.0×] | 0 |

- 其余 5 个钢人加 PT-RS 后仍在 `0.86~1.00`（`residual`）/ `0.75~1.00`（`genie_thermal`）。
- `Prop` 19 dB 复现 dev 主网格的 `0.125`（同种子同代码），种子派生核对一致。
- 对照不加 PT-RS 的 dev 读数（19 dB `Keskin_DomTap = 0.5625`）：`residual` 锚点下 `Keskin_DomTap` 反而升到 `0.672`；`genie_thermal` 下降到 `0.375`。

### 预注册判读（`ptrs_check.md` §3）

三点上最强「钢人 + PT-RS」均 `FER ≥ 10⁻²` 且比值点估计均 `≥ 2.5×` → **「钢人配 PT-RS 后追平」= false**。补充读法 `genie_thermal` 同样三点均未追平（不作判读依据）。

### 未检验的解释

- [M] 钢人的地板主要来自残余杂波功率（其中 4 个钢人的上行有效信干比太低，任何相位参考都救不回 16-QAM），而非缺少符号内相位锚点；`genie_thermal` 下仍在地板支持这一点。
- [M] `residual` 锚点使 `Keskin_DomTap` 变差，可能是三项叠加：512 位打孔的码率代价、锚点被其残余杂波污染、每轮从锚点重新初始化丢掉上一轮精修结果；本次未分离。
- [L] 若改为「锚点修正上一轮估计」而非「每轮重置」，`Keskin_DomTap` 可能更接近 `genie_thermal` 读数；属规则外设计，未跑。

### 需要记录的预注册文本问题

- `ptrs_check.md` §2.2 称打孔方案「已在半双工无杂波对照 `HD_With8TimePTRS_SameRate` 核验 `17/19/22 dB FER = 0`」。实际诊断脚本的该臂**没有打孔、没有速率代价**，锚点是「真实相位 + 热噪」的 genie 初值，且只跑了 16/19/22 dB。本次补测中带打孔的 HD+PT-RS 臂在 17/19/22 dB 实测 0 错，事后补上了这一核验，但原文表述不实。
- 诊断脚本自称「与主脚本相同 RNG 序列」，但其杂波功率分布（`exp(-0.11 q)`、角度 ±1.15）与主脚本（`exp(-0.08 q)` 且首径单独设定、角度 ±1.05）不同；诊断里的 FD 臂读数因此不是主脚本物理下的读数。本次补测全部用主脚本物理。

## 2. holdout2（预注册 [`../r24/PREDICTIONS_h05.md`](../r24/PREDICTIONS_h05.md) §5，单次运行）

- 运行：`deinlab` 20 核，tmux `g_funnel_h_r25_holdout2`（runner h 于 23:01 启动），`2516 s`（≈ `14.0` 核时分配）；`--split holdout2`，`base_seed = 20279901`，`n_H1 = 160, n_H0_cal = 300, n_H0_val = 150`。
- 结果：[`../l2/l2_h05_holdout2_summary.json`](../l2/l2_h05_holdout2_summary.json)（MD5 `837854d7acb91672d33e4d08746a65ec`）、[`../l2/l2_h05_holdout2.log`](../l2/l2_h05_holdout2.log)（MD5 `fea1493c38f4704387b9b9a5efa4f140`），远端=本地，提交 `dad407abd`；`_argv` 与 `_config` 均在；远端脚本与冻结配置 MD5 与本地提交版一致。

### 观测

| UL SNR | Prop FER | 最强 FD 钢人（FER） | 比值点估计 | 对 6 钢人最差 95% CI | 半双工 FER | Oracle FER |
|---|---|---|---|---|---|---|
| 17 dB | 0.1750 | `Keskin_DomTap` 0.6562 | 3.75× | [2.84×, 5.40×] | 0.9812 | 0 |
| 19 dB | 0.1187 | `Keskin_DomTap` 0.5437 | 4.58× | [3.29×, 7.50×] | 0.9938 | 0 |
| 22 dB | 0.0250 | `Keskin_DomTap` 0.3500 | 14.0× | [6.87×, 62.0×] | 0.9875 | 0 |

- 17 dB 等虚警（`Pfa = 6/300`）：Prop `Pd = 0.7375` vs 最强钢人 `Keskin_IndepMulti_R3` `0.050`，`ΔPd = +68.75 pp`，最差 95% CI `[+60.0, +77.5] pp`。
- 消融（不进判决）：`Abl2` / `Abl3` 的 FER 为 `0.169/0.125/0.031` 与 `0.156/0.106/0.031`，与 Prop 无净差；`Abl1` ≈ 1。真值余量（17 dB）比 `210×`。

### 预注册判决

`verdicts.PASS_PRIMARY = true`：`PASS_PRIMARY_1_FER_FLOOR_A = true`（三点均满足钢人 `FER ≥ 0.01`、点比值 `≥ 2.5×`、最差 CI 下界 `≥ 2.0×`），`PASS_PRIMARY_2_PD_EQUAL_PFA_A = true`。S 档：`PASS_PRIMARY_1_FER_FLOOR_S_ALL3 = false`（17/19 dB 未到 5.0× / 3.5×），`PASS_PRIMARY_2_PD_EQUAL_PFA_S = true`。原留出集（20269901）的 `PASS_PRIMARY = false` 与 16 dB `2.44× [2.00×, 3.08×]` 原样保留，不改标。

### 未检验的解释

- [M] 17 dB 已出 16-QAM 热噪瀑布尾段，比值从原留出集 16 dB 的 2.44× 升到 3.75×，与「窗口左端落在瀑布尾」的解释一致；但窗口是看过第一次留出集后收窄的，这一点只能由新种子上的单次运行支撑，不能反推原窗口本应如此。

## 3. 机械判定

- PT-RS 补测未追平 → 不触发停放条款。
- holdout2 `PASS_PRIMARY = true` → 按 `PREDICTIONS_h05.md` §5 第 5 条与 idea-funnel `SKILL.md` Step 8，送跨家族终审（Gemini 生成卡、非 `pit` → `gpt-6.2-astra` high）。终审材料写明：窗口是在看过第一次留出集结果后收窄的；附半双工诊断与本次 PT-RS 补测。

## 4. Step 8 跨家族终审

- 审查者：`gpt-6.2-astra`，reasoning high，`codex exec --sandbox read-only`，单次调用两拍（约 3.8 min）。全文 [`step8_astra_h05.md`](step8_astra_h05.md)。提示只给文件路径与中性事实（含：窗口是看过第一次留出集后收窄的；半双工诊断；PT-RS 补测），未加执行方辩护。
- 判决：**`VERDICT: REVISE`，`WORTH_DOING_AFTER_NARROWING: YES`**。理由原文：收窄后的编码 FER 增益在等信息对照下成立，但两个并列最强感知钢人下的等虚警检出率增益未经核实。
- 已解决（major，对收窄后主张）：窗口选择、新颖性与部件归因（白化与斜率投影无独立贡献）、半双工参考弱（不宣称超越半双工）、8 点 PT-RS 全双工替代（仅限本次 dev 预注册检查）。
- 未解决（major）：① `CRAP_Subspace_TridiagUL` 的学习投影只作用于雷达数据（`l2_h05_fd_isac_common_lo.py` 第 965–972 行），候选模板及其能量归一（第 984–988 行）只经公共投影——我已核对源码属实；② `Keskin_IndepMulti_R3` 选中 `keskin_ind_k = 8`，是扫描网格 `{2, 3, 5, 8}` 的边界值，按 GATES 应外扩——已核对冻结配置属实；③ 等虚警只在标定集上成立，独立验证集实际虚警 Prop `10/150`、`Keskin_IndepMulti_R3` `7/150`、`CRAP` `2/150`（已核对 JSON 属实），汇总数据无法还原共同实际虚警率下的检出率。
- 另记（非阻断）：所有主臂的接收基都用到按发送载荷算出的逐帧上行功率归一标量，「完全盲」需加此限定。

## 5. 供第 25 轮 §6 健康读数

- 卡片：`I-20261205-h05`，生成者 `gemini-4-carbon-high`，`track: core`，锚点类型 `A`，2026-12-05 建卡。
- 最终状态：**`layer: L2`，`status: parked`**（Step 8 `REVISE` → 回 L2；开缺口子卡还是回 L2 补感知侧对照、以及是否允许新种子运行，待 Eric 定）。不计入 A 通过 / S 通过的 L3 晋升。
- 判决链：dev `PASS_PRIMARY = false`（13 dB 1.79×）→ 原留出集 20269901 `false`（16 dB 2.44×，差一点）→ 收窄 holdout2 20279901 `true`（A 档；S 档 P1 false、P2 true）→ PT-RS 补测未追平 → Step 8 `REVISE`。
- 未死亡；距建卡到 Step 8 约 1 天。
- 算力（墙钟 × 核数）：tune+dev `4003 s × 16 ≈ 17.8` 核时；原留出集 `7230 s × 20 ≈ 40.2` 核时；半双工诊断 `0.93` 核时；holdout2 `2516 s × 20 ≈ 14.0` 核时；PT-RS 补测 `638 s × 4 ≈ 0.71` 核时。第 25 轮 h05 合计约 `15.6` 核时。
- 模型调用（第 25 轮 h05）：`gpt-6.2-sol` ×2（runner h 的 holdout2 跑前审查 [`pre_holdout2_sol_audit.md`](pre_holdout2_sol_audit.md)；本会话 PT-RS 脚本审查）；`gpt-6.2-astra` high ×1（Step 8）。第 24 轮另有 `gpt-6.2-sol` Step 6/7 一次。
- 提交：`5bd147a5e`（PT-RS 脚本 + Sol 审查）、`dad407abd`（holdout2 归档）、`362aaae29`（PT-RS 结果）、本文件与卡片的提交见 git log。

## 6. 待 Eric 定

1. 感知侧要不要另立新协议补跑（修 `CRAP` 模板投影、`k` 外扩、在独立验证集的共同实际虚警率下比 Pd）。本卡唯一一次收窄配额已用完，新种子运行需要你批准；也可以开缺口子卡，或只保留通信 FER 主张。
2. `ptrs_check.md` §2.2 对诊断臂「已带打孔核验 17 dB」的不实表述，是否在该文件补勘误注（本次未改冻结文件，只在本文第 1 节记录）。
