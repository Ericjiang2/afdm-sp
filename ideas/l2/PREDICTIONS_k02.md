# L2 预注册契约：`I-20261206-k02`（全低位通感空域渐进消零校准与折半碰撞预编码）

- **关联卡片**：[`ideas/cards/I-20261206-k02.md`](../cards/I-20261206-k02.md)（母卡 [`I-20261206-k01.md`](../cards/I-20261206-k01.md)，经 Step 6 [`reviews/r25-sol-step6-k01.md`](../reviews/r25-sol-step6-k01.md)、夹逼探针 [`r25/probes/p8c_summary.json`](../r25/probes/p8c_summary.json) 及 Step 7 首轮预审 [`reviews/r25-sol-step7-k02.md`](../reviews/r25-sol-step7-k02.md) 修正锁死）
- **目标账本**：`GATES.md §4` **检出率（等虚警 $P_{\mathrm{fa}}=10^{-2}$）**
  - **A 档主门槛（`PASS_PRIMARY`）**：点估计 `≥ +8.0 pp` 且场景聚类配对 95% 置信区间下界 `≥ +5.0 pp`
  - **S 档尺寸读数（`SCOPE_READOUTS`，非门控照常读出）**：点估计 `≥ +15.0 pp` 且配对 95% 置信区间下界 `≥ +10.0 pp`
- **评测脚本与防作弊门禁**：[`ideas/l2/l2_k02.py`](l2_k02.py)
  - 正常点与单元测试：`python l2_k02.py --smoke`
  - 开发集：`python l2_k02.py --split dev --out summary_k02_dev.json`
  - 留出集：`python l2_k02.py --split holdout --dev-summary summary_k02_dev.json --out summary_k02_holdout.json`（脚本在创建单次原子锁 `.holdout_k02_once.lock` **之前**强制校验 `summary_k02_dev.json` 存在、`_script_sha256` 完全一致，并从 `summary_k02_dev.json` 保存的原始逐场景向量 `_audit_raw_vectors` 直接调用同一判决函数 `evaluate_verdict_gates("dev", ...)` 完整重算全部置信区间、消融虚警、对手冻结 ID 与 `R5_DEV_GATE == true`，零篡改或留出集挑对手空间）

---

## 1. 物理链路预算与 `R2` 参数依据

1. **射频、子带与物理速度一致性**（对齐 `3GPP TS 38.104` FR2 TDD 子带及 `Baquero Barneto 2019`、`Keskin 2024`、`CISSIR IEEE TWC 2026` 单站实测隔离度）：
   - 载频 $f_c = 28\text{ GHz}$（波长 $\lambda_c = 10.71\text{ mm}$），`3GPP NR` $\Delta f = 30\text{ kHz}$ 子载波间隔、`64` 子载波（约 `5 RB`）通感子带采样率 $B = 64 \times 30\text{ kHz} = 1.92\text{ MHz}$（采样周期 $T_s = 0.5208\ \mu\text{s}$）。
   - 发射 $N_t = 16$ 根逐阵元 `1-bit DAC`（每拍 $\mathbf{x}[t] \in \{\pm 1 \pm j\}^{16}/\sqrt{32}$，$\|\mathbf{x}[t]\|_2^2 = 1$），单站感知接收 $N_r = 8$ 根零阈值 `1-bit ADC` 或严格因果前置功率锁定增益的 `2-bit ADC`；下行服务 $K = 2$ 个单天线双色散用户（`16-QAM`，码率 `1/2` 系统 `LDPC (256, 512)`，$\mathrm{SNR}_{\mathrm{comm}} = 17.5\text{ dB}$）。
   - 下行通信信道状态信息（`CSI`）因果获取与计价：按标准 `3GPP FR2 TDD` 上下行互易性，在每个下行 `CPI` 前实际仿真发射 2 个正交上行 `SRS` 导频块（含接收热噪声，$\mathrm{SNR}_{\mathrm{SRS}} = 22.0\text{ dB}$），估计各径复增益与线性多普勒斜率并因果外推至下行 `4` 块得到 $\hat{\mathbf{H}}_u$；**主工况所有预编码器一律只输入估计信道 $\hat{\mathbf{H}}_u$（绝不输入真信道 $\mathbf{H}_u$）**，而通信误帧率在真实物理信道 $\mathbf{H}_u$ 上评测（另在 `SCOPE_READOUTS` 单列已知真用户信道参考切片与 $\mathrm{SNR}_{\mathrm{SRS}} = 14.0\text{ dB}$ 低信噪比导频恶化切片）。
   - 相干处理间隔（`CPI`）：连续 $M_{\mathrm{sym}} = 4$ 个块，每块 $N_{\mathrm{sub}} = 64$、循环前缀 $L_{\mathrm{CP}} = 4$，整 `CPI` 共 $T_{\mathrm{tot}} = 272$ 拍 $= 141.7\ \mu\text{s}$（**全长连续线性卷积**，内置 $d = 6 > L_{\mathrm{CP}}$ 跨块泄漏单元测试）。
   - 动目标参数：目标位于未知距离门 $d_{\mathrm{tgt}} \in \{3, 4, 5, 6\}$（盲搜全部候选距离门），慢时归一化多普勒 $|\nu_{\mathrm{tgt}}| \in [1.0, 2.2]$ 周/`CPI`，对应真实多普勒频移 $7.06\text{–}15.53\text{ kHz}$ 与**物理径向速度 $v = 37.8\text{–}83.2\text{ m/s}$（高速公路快车至低空高速无人机真实区间）**。
   - 多抽头分数时延静态杂波与近场耦合（$L_c = 3$ 个基带等效抽头 $l \in \{0,1,2\}$）：子带发射功率 `+20 dBm`、热噪底 `-103 dBm`、被动与射频隔离 `87 dB` 时每接收链残余总杂噪比 $\mathrm{CNR}_0 = +36.0\text{ dB}$（抽头 0 秩 2 非共线近场耦合 `+35 dB` + $\tau_1 \in [0.65,1.25]T_s, \tau_2 \in [1.35,1.95]T_s$ 升余弦分数时延双反射体 `+27/+23 dB` + 满秩微弱漫散射底）。
2. **零真值泄漏的严格因果校准与前置增益锁定预算**：
   - **热噪声底归一化与盲标定**：`1-bit RX ADC` 为零阈值符号比较器（无模拟功率计），其 `Probit` 最大后验似然本身对整体尺度不变、直接估计无量纲干噪比归一化杂波抽头 $\mathbf{H}_c / \sigma_r$，故固定采用规范噪声单位 $\hat{\sigma}_r^2 \equiv 1$（**绝不读取量化前热噪声样本**）；仅具备前端模拟功率计/AGC 的 `2-bit RX ADC` 在校准前由该模拟功率计采集 $T_{\mathrm{noise}} = 32$ 拍发射静默功率读数因果标定 $\hat{\sigma}_r^2$（严禁传入仿真真值 `sigma2_r` 或 `is_clut_free` 标签）。
   - **严格配平总发射校准预算 $T_{\mathrm{cal,tx}} = 240$ 拍（含历史与因果前置 AGC 锁定拍，硬断言 `X_cal.shape == (16, 240)`）**：
     - 在 `2-bit RX ADC` 下，每个校准阶段的前 **`10` 拍**仅用于前端模拟功率计锁定该阶段固定量化满度 `vmax_stage`，仅对后续拍做数字拟合（绝不回看；`1-bit RX ADC` 为零阈值固定比较器，无模拟 AGC 电路，`240` 总发射拍中除首 $L_c-1=2$ 拍建立多抽头卷积历史外，其余全部 `238` 拍稳态观测均用于拟合）；
     - `2-bit RX ADC` 在校准末段预留 `16` 拍独立留出探测拍（不参与信道拟合），其前端功率读数直接因果锁定随后整个感知 `CPI` 的固定量化满度 `vmax_cpi`（**彻底杜绝读取含目标回波的 `Y_rx` 自适应调增益**！）。

---

## 2. 参评方法清单（同资源、同接收链、完整 `R1` 调参）

所有连续波方法辐射严格相同的 `CPI` 能量 `272.0`（硬断言 `|E_tx - 272.0| < 1e-9`），在干净无杂波信道上运行**完全同一份无分支算法代码**，并共享完全相同的盲多距离门 `In-Frame Probit-ECA` 检测器：

1. `Oracle_PreADC_ClutFree`：量化前理想无杂波上界（接收端量化前令 $\mathbf{H}_c = \mathbf{0}$）。
2. `Ref_TrueClut_MitM`：白送真杂波 $\mathbf{H}_c$ 的 `MitM + MAGIQ` 参考线。
3. **`Prop_ZoomMitM`（本卡候选）**：`240` 总发射拍三阶空域渐进消零校准（`ZoomCal`）+ 纯数组 14 层束搜索平衡 `KD-Tree` 奇异值加权 `8+8` 折半碰撞码本（16,384 叶 × 4 点，每右半向量按真实子树中位数束搜索探查 `K_beam=4` 个近邻叶共 16 个候选点，**精确显式计数 `1,048,576` 次欧氏距离评估**，硬断言 `mitm_dist_evals == 1,048,576`，每右半留最优 2 对再截取 `M_pool=36,864`）+ 子空间一致块维纳初值 + `MAGIQ` 多抽头坐标下降。
4. **`Abl_1StageCal_MitM`（`R4` 消融 A：去空域渐进校准）**：同 `240` 总发射拍单阶段随机探测校准 + 完全相同的显式计数 `MitM + MAGIQ`。
5. **`Abl_ZoomCal_RandDedup`（`R4` 消融 B：去折半碰撞筛，严格配平 `1,048,576` 次完整候选评估预算与同一归一化罚项公式）**：保留 `ZoomCal` 与完全同一方向归一化杂波代理罚项 `7 * lam_c_rel * ||W_n x||_2^2`（其中 `W_n = W_modes / max(||W_modes||_F / sqrt(N_t), 60 sqrt(sigma2_r_hat))` 在强杂波下保留相对奇异值比并归一整体幅度、在无杂波热噪下自动压至 `< 0.04`，同一码字在折半与随机码本中罚值恒等），将码本替换为完整 `W_modes` 矩阵精确共轭零空间 $\mathbf{V}_{\mathrm{null}}^* = \mathbf{V}_{[r_w:, :]}^*$ 随机抖动采样并按**原始随机到达顺序无偏去重**收集满 **`1,048,576` 个唯一全长候选码字**（硬断言 `rand_evals == mitm_dist_evals == 1,048,576`；零矩阵快捷分支仅限 `allow_zero_shortcut=True` 的 `Ref_TrueClut_MitM` 真值参考臂使用并诚实记 `0` 次）后截取最优 `36,864` 码字。
6. **`St_ZoomGifted_2Opt_lam{2,6,18}`（`R4` 消融 C：白送三阶校准 + 全 120 对最速 `2-Opt` `R1` 网格）**：白送 `ZoomCal`，扫描 $\lambda \in \{2.0, 6.0, 18.0\}$。
7. **`St_ZoomGifted_LLL_Babai_2Opt`（白送三阶校准 + 格基约简 `LLL+Babai+2Opt`）**：修正实虚部行对齐与 `0.65` 目标同尺度缩放。
8. **`St_End2End_2Opt_lam{0.5,2,6,18,50}`（标准端到端级联钢人：单阶段校准 $\to$ 全 120 对多起点 `2-Opt` 完整 5 点 `R1` 网格，覆盖无惩罚边到过惩罚边）**。
9. **`St_End2End_LLL_Babai_2Opt` & `St_End2End_SA`**：单阶段校准端到端格基约简钢人与模拟退火钢人。
10. **`Pub_Sun26_ADMM_lam{1.5,8.0}`（已发表 `Sun et al. IEEE TCOM 2026` 惩罚递增 `ADMM` 双端一比特联合设计，`R1` 网格）**。
11. **`Pub_Wang26_MM_ILP_lam{1.5,8.0}`（已发表 `Wang et al. IEEE TVT 2026` 主化最小化线性代理 + 统一 `solve_wang26_qos_ilp_step` `HiGHS` 分支定界整数线性规划求解器：原文 Fig. 3 四用户 `8-PSK` $M_T=128$ 正常点按无松弛硬约束 `allow_slack=False, time_limit=0.35s` 校验最优性差距；宽带逐拍 $N_t=16$ 正式臂按 `allow_slack=True, time_limit=0.006s` 先解硬框约束再在深衰落不可行拍启用最小违约松弛，逐拍复核取整后线性约束残差，并将硬约束取整可行率、非空解 `mip_gap` 与无解回退次数分开汇总记录）**。
12. **`Pub_SQUID_OFDM_lam{1.5,8.0}`（已发表 `Jacobsson et al. 2018 / Salman Jul 2026` 宽带 `SQUID` 分裂法，`R1` 网格）**。
13. **`Pub_Liu24_PhaseRot_MAGIQ`（已发表 `Liu et al. IEEE SPL 2024` 逐阵元峰值最小化全局相旋初始化 + 零旁路信息无旋转 `1-Opt` 精修，收端盲均衡与其余各臂 100% 相同）**。

（注：能量严格配平至 `272.0` 的脉冲静默窗系统替代方案 `Sys_TDM_SilentWin_EqEnergy`、`+40 dB` 高杂波点、有效秩 `R_eff=8` 漫散射失效边界与真/恶化用户信道切片全部实测并记录于 `SCOPE_READOUTS`。）

---

## 3. 冻结主判据（`PASS_PRIMARY`，严格 2 条，开发集锁死对手 ID）

在 `--split dev` 上，对每个主工况 $g \in \{\text{1bADC-AFDM}, \text{1bADC-OFDM}, \text{2bADC-AFDM}, \text{2bADC-OFDM}\}$：
- 在全部端到端对手（含全部 `R1` $\lambda$ 网格臂）中，筛选满足 `comm_fer <= comm_fer(Prop) + 0.015` 者中 `pd_avg` 最高的一条臂，**冻结为 `R_e2e_frozen[g]`**；在白送 `ZoomCal` 的离散局部/格对手池中，按同一通信合规条件筛选满足 `comm_fer <= comm_fer(Prop) + 0.015` 者中 `pd_avg` 最高的一条臂，**冻结为 `R_zg_frozen[g]`**（两类筛选池任一在开发集为空均直接判负阻断；同时固定最低误码钢人 `R_comm_low = St_End2End_2Opt_lam0.5`）。
- 在 `--split holdout` 上**不再重新挑选对手**，直接对 `dev` 冻结的 `R_e2e_frozen[g]` 与 `R_zg_frozen[g]` 计分！
- 双重差分 `DiD` 采用**双样本场景聚类自助法（2,000 次重采样同时重抽有杂波测试场景与无杂波干净测试场景，完整计入干净起跑线不确定性）**：
  $$\mathrm{DiD}_g = (\overline{P}_d(\text{Prop}) - \overline{P}_d(R))_{g,\text{clutter}} - (\overline{P}_d(\text{Prop}) - \overline{P}_d(R))_{g,\text{clean}}.$$

1. **`C1_FrozenRival_DiD_Pd_And_PerRegime_FER_Lock`**：
   - 在全部 4 个主工况 $g$ 上，`Prop_ZoomMitM` 相对开发集冻结对手 `R_e2e_frozen[g]` 逐工况满足 **`DiD_mean_pp >= +8.0`** 且双样本聚类 95% CI 下界 **`DiD_ci95_lo_pp >= +5.0`**；
   - **逐工况通信误帧率与对称虚警硬锁**：在全部 4 个主工况 $g$ 上，必须存在满足筛选条件的端到端对手（空集直接判负），逐工况满足 `FER_Prop(g) <= FER_R_e2e_frozen(g)` 且相对低误码钢人 `St_End2End_2Opt_lam0.5` 的配对误帧率差 95% CI 上界 `<= +0.010`；同时每个未见测试场景独立评测 `6` 帧无目标 `H0` 回波，`Prop_ZoomMitM` 与 `R_e2e_frozen[g]` 的合并未见测试帧实测虚警率**双双**落在 `[0.004, 0.020]` 内且满足 `Pfa_pooled(Prop) <= Pfa_pooled(R_e2e_frozen) + 0.006`，逐工况双双落在 `[0.002, 0.026]` 内且满足 `Pfa_unseen(Prop) <= Pfa_unseen(R_e2e_frozen) + 0.008`。
2. **`C2_TwoFactor_R4_Synergy_Frozen`**：
   - 在 4 个主工况合并聚类配对比较中，`Prop_ZoomMitM` 同时净赢：(a) `Abl_1StageCal_MitM`、(b) `Abl_ZoomCal_RandDedup`、(c) 开发集冻结的白送三阶校准最强对手 `R_zg_frozen[g]`，三项均满足 **`mean_pp >= +8.0` 且 `ci95_lo_pp >= +5.0`**，合并通信误帧率 `FER_Prop <= FER_R_zg_frozen`（零放宽），且上述三条消融/白送对手各自的合并未见实测虚警率均落在 `[0.004, 0.020]` 内并满足 `Pfa_pooled(Prop) <= Pfa_pooled(Abl) + 0.006`。

- **开发集闸门（`R5_DEV_GATE`）**：要求 `--split dev` 上 `C1` 与 `C2` 全过，全部 21 条离散搜索/码本/整数规划/增广拉格朗日方法（含 `Prop`、全部消融、`2-Opt`、`LLL`、`SA`、`Sun26`、`Wang26`、`Liu24`）在干净无杂波信道上实测 `comm_fer < 0.05`（`< 5%` 门禁，仅纯 $\ell_\infty^2$ 连续松弛一次符号截断法 `SQUID` 因 $N_t=16$ 多径 `OFDM` 已知 `16-QAM` 误码平层按 `SKILL.md` 坏基线红线约束 `< 0.50`），且 `End2End_2Opt` 自身在合规区间内的最优 $\lambda$ 严禁落在或并列落在右边界 $\lambda=50$（含并列第一即判阻断）。未过则严禁运行 `holdout`。
