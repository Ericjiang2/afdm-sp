你是独立跨家族挑错审稿人（只读模式，严禁运行长仿真或写项目文件）。请对 runner `g` 的第 27 轮跑前预测初稿做严苛挑错，重点找会改变算法、改变 `U/S/C/D` 公平性、漏掉现成 `X7` 工具或错判 `X1–X7 / L1–L5` 的硬伤。

请直接阅读以下绝对路径文件：
1. 本轮提示与口令：
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/prompts/round-27.md`
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/dispatch.md`
2. 准则与门槛：
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r26/criterion.md`（§2 打勾标准、§3 三线台约定）
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/GATES.md`
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/FUNNEL.md`
3. 查重库：
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/dropped.md`
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/PROBLEMS.md`
4. 待审初稿：
   - `/Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-g/00_Inbox/AFDM-channel-estimation/ideas/r27/g_predictions.md`

请逐项检查并简洁直白输出（不要客套）：
1. **`P1–P4` 的 `X1–X7` 与 `L1–L5` 纸面方程核对**：
   - 每个设定声称的自由度/秩不等式（如 `P1` 的 `668 > 576`、`P4` 的 `256 < 424 < 512`）和相噪功率谱积分（`TR 38.803 Table 6.1.10-3 @ 60 GHz` 与 `Table 6.1.10-1 @ 30 GHz`）数量级算对了没有？有没有哪一项其实 `L3` 不成立（第 0 轮线性前端 + `X7` 已过 `16-QAM R=1/2` 门限）或其实掉进了 `X5`（连全部观测也定不住，全靠 `U` 白送不可辨随机量）？
   - `P1–P4` 的钢人池 `S` 是否漏掉了别的领域里不用改造就能直接套用的现成工具（`X7`）？若有，请点名具体算法并写出如何装进 `S`。
2. **`U / S / C / D` 四臂与命中判读规则核对**：
   - 各设定的 `U` 有没有偷带额外好处（例如白送噪声、不对称消去多径 IBI、或违反 `criterion.md` v2 §3）？
   - `C`（关掉损伤/强干扰的同一个 `S`）与 `D`（软回送换真数据）的定义是否严格对称、有无逻辑漏洞？
   - 3GPP 条款号与参数（如 `TR 38.803` 极零点表、`TS 38.211` DMRS/PT-RS、`TS 38.101-4 Annex B.3`、`TR 38.901 §7.9`）有无引用错漏？
3. **查重与禁区核对**：
   - `P1–P4` 有没有撞上 `dropped.md`、`PROBLEMS.md §3` 停放/证伪项或 `FUNNEL.md` 已结案区（尤其 `P3` 高铁 SFN 是否误触通用双色散结案区，`P2` 与 `h05/K1` 边界是否清楚）？
4. **`WP-05..WP-14` 反向漏杀检查**：
   - 被纸面否掉的 10 个工作点里，有没有哪一个的否决理由算错了、其实比 `P1–P4` 中较弱的一项更满足 `L1–L5`？
5. **总预测概率合理性**：联合概率与 `0/1/2/≥3` 命中分布算术是否自洽？
