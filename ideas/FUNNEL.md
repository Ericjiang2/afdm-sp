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
- 远程运行遵守项目 CLAUDE.md：在 deinlab 的 `/data/guoyikun/tmp/funnel_<runner>_r<n>/` 下，用 `g_funnel_*` 命名 tmux，跑 GPU 前先看 `nvidia-smi`，整机留约 16 核。进程上限（Eric 2026-12-07）：开跑前看 `uptime` 的 1 分钟负载，< 32 时每路 ≤ 32 进程、我们各路合计 ≤ 96；≥ 32 时每路回到 ≤ 16。本机只做 ≤30 秒的估算。草稿在杀与留之间、本机精度分不清时，可在 deinlab 跑一次 ≤10 核分钟的探针（不需卡片和快检，记在 runs 里）；它只决定建不建卡，不作通过的证据。
- 跨家族评审：L2 前的第 6 步查新和 L2 后的第 8 步终审都交另一家族的模型；同家族兜底只能 KILL 或 REVISE。具体派给谁见当轮提示。
- 镜像 `Ericjiang2/afdm-sp`：每轮开始前、以及云端执行队列有新请求时，由 Claude 运行 `sync.sh`；云端只写 `funnel/*` 分支上的 `ideas/`。
- 执行（Eric 2026-12-07）：有活就跑。本地执行助手有任务在跑时等它结束即醒，空闲时每 10 分钟查一次队列。云端执行通道（Devin）只接自包含的 CPU 请求，只执行和客观记录，判读归发起方；规则与口令见 [cloud/README.md](cloud/README.md)。
- 每张卡的第一行筛选记录写明赛道和账本（`[传统-纯通信] 账本：…`）。账本建卡时写死；事后换账本按收窄处理（GATES §5：交 Eric，每卡一次）。

## 工具（旧「第 7 轮原生工具链」）
- 文献检索：`python3 ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/search_papers.py --query "<关键词>" --start-year 2022 --end-year 2026 --max-papers 10 --sources open_alex crossref`；要查预印本时加 `arxiv`。
- 全文提取：`CLAUDE_PROJECT_DIR="$HOME/.cache/idea-funnel/pdf_cache" bash ~/.codex/skills/scoop-check/scripts/fetch_paper.sh "<PDF_URL>" "<slug>"`（缓存目录，不入库）。
- 构造类对手：`~/.local/share/uv/tools/openevolve/bin/python ~/projects/personal-ai-workflow/skills/idea-funnel/scripts/evolve_cli.py <initial.py> <eval.py> -i 10 -o ~/.cache/idea-funnel/evolve_<slug> --backend agy|codex|claude`。
