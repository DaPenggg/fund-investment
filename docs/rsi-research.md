# 「自我进化（RSI）」基金投资系统调研

- 调研日期：2026-12-31
- 目标：围绕「能够自我进化（RSI，Recursive Self-Improvement，递归自我进化）」的基金组合/投研系统，系统调研 GitHub 上的优秀项目，提炼可落地的架构与路线。
- 说明：这里的 **RSI = Recursive Self-Improvement（递归自我进化）**，不是技术指标 RSI（相对强弱指标）。两者在投研里都可能出现，本项目按前者调研。

## 一、什么是 RSI（术语与判断标准）

参考 [lobehub/awesome-rsi](https://github.com/lobehub/awesome-rsi)（1.4k★）的定义与分类：

- **Self-refinement（自我精炼）**：只改进当前输出，不产生持久变化。
- **Persistent self-improvement（持久自我改进）**：对权重、记忆、技能、提示词、harness 或代码的修改会带入下一轮。
- **Recursive self-improvement（递归自我进化）**：产生改进的机制本身也成为被改进的对象。
- 一个可信的自我进化系统应能被度量：**有基线、有测试、有保留/回滚机制、提升能跨任务保留，而不是一次性调参。**

awesome-rsi 的分类覆盖：模型级（自训练、自奖励、自博弈）、Harness 级（提示/程序优化、上下文与记忆演化、脚手架演化、自验证与自纠错、自进化 Agent 框架）、多 Agent 共演化、代码自修改、自动化 AI 研发、基础设施级、进化与开放式 RSI、安全与对齐等。

## 二、通用 RSI 框架与基础设施

| 项目 | Stars | 语言 | 定位 | 关键机制 / 可借鉴点 |
| --- | ---: | --- | --- | --- |
| [lobehub/awesome-rsi](https://github.com/lobehub/awesome-rsi) | 1.4k | - | RSI 研究地图与论文索引 | 术语体系、证据对比（是否真的保留提升、是否逐轮加速） |
| [EvoMap/evolver](https://github.com/EvoMap/evolver) | 8.7k | JS | Agent 自我进化引擎 | **GEP 协议**：`genes.json` / `capsules.json` / `events.jsonl`，把经验资产化为 Gene（策略基因）/Capsule（经验胶囊）/Event（可审计事件）；策略预设 balanced/innovate/harden/repair-only；Mutation + PersonalityState；受保护源码不被自动改写 |
| [rsi-gear/gear](https://github.com/rsi-gear/gear) | 818 | Python | 进化 Agent harness / 模型 / 训练数据的模块化框架 | 先准备带明确成功标准的任务基准，再用任务反馈优化指令、工具与工作流；Python SDK 与 Refine Skill |
| [ARSI-LAB/ARSI](https://github.com/ARSI-LAB/ARSI) | 106 | TypeScript | 可插拔 RSI 实验框架 | **Recipe 驱动**：Application（优化对象+可编辑边界）+ Policy（策略+预算+停止条件）+ Evaluator + Proposer/Selector；内置 Harness²、WikiSkill、GEPA、参数搜索；Memory + Reflection 指导后续轮次；每个候选需独立评估与提交 |
| [LilMGenius/paperthin](https://github.com/LilMGenius/paperthin) | 1.5k | Markdown | RSI 技能手册（skillbook） | 面向 Codex/Claude Code/OpenCode 的 Markdown 技能；低层设计模式、可组合技能 |
| [algorithmicsuperintelligence/openevolve](https://github.com/algorithmicsuperintelligence/openevolve) | 8.2k | Python | 开源 AlphaEvolve：进化式编码 Agent | 种群 + 程序变异 + 评估器打分 + 档案库（archive）选择父母；可迁移到策略代码/参数进化 |
| [gepa-ai/gepa](https://github.com/gepa-ai/gepa) | 8.1k | Jupyter | 反思式提示/代码优化（GEPA） | 用反馈反思并变异提示，Pareto 前沿采样父母；适合做投研 Agent 提示与规则文本的进化 |
| [jennyzzt/dgm](https://github.com/jennyzzt/dgm) | 2.7k | Python | Darwin Gödel Machine | 开放式自修改 Agent：维护历史版本档案，实证验证通过才保留 |
| [skillberry-ai/cap-evolve](https://github.com/skillberry-ai/cap-evolve) | 73 | Python | 演化 Agent 技能/工具/提示 | 针对自有 evals 优化 skill、tool/MCP、prompt |
| [sentrux/sentrux](https://github.com/sentrux/sentrux) | 3.4k | Rust | 实时架构传感器 | 帮 Agent 闭合反馈回路，让代码自改进可度量 |
| [Prism-Shadow/penguin-harness](https://github.com/Prism-Shadow/penguin-harness) | 4.2k | TypeScript | 多模型自进化 Agent harness | 低成本 harness 自进化 |
| [zhayujie/CowAgent](https://github.com/zhayujie/CowAgent) | 48.6k | Python | 个人 AI 助理 & Agent Harness | 通过记忆与知识自我进化；工程化成熟 |
| [lsdefine/GenericAgent](https://github.com/lsdefine/GenericAgent) | 14.6k | Python | 自进化 Agent | 从 3.3K 行种子长出技能树，强调技能复用与低 token 消耗 |
| [volcengine/OpenViking](https://github.com/volcengine/OpenViking) | 44.3k | Python | 自进化上下文数据库 | 统一 Agent 记忆、知识 RAG 与技能 |
| [MemTensor/MemOS](https://github.com/MemTensor/MemOS) | 12.7k | TypeScript | 自进化记忆 OS | 超持久记忆、混合检索、跨任务技能复用 |
| [EverMind-AI/Raven](https://github.com/EverMind-AI/Raven) | 6.5k | Python | 自进化多 Agent 生态 | 持久、自进化多 Agent 协作 |
| [aiwaves-cn/agents](https://github.com/aiwaves-cn/agents) | 6.0k | Python | 数据中心的自进化自主 Agent 框架 | 经验数据驱动 Agent 自进化 |
| [zhengkid/Dream-RSI](https://github.com/zhengkid/Dream-RSI) | 1.7k | - | Dream-RSI 论文代码 | 通过「不断演化的世界」实现 RSI |
| [FrontisAI/OpenRSI](https://github.com/FrontisAI/OpenRSI) | 969 | Python | 可执行、可度量的 AI4AI | 面向 RSI 的可复现实验平台（OpenMLE） |

## 三、金融 / 投资领域的「自进化」项目（最直接相关）

| 项目 | Stars | 语言 | 定位 | 关键机制 / 可借鉴点 |
| --- | ---: | --- | --- | --- |
| [chrisworsey55/atlas-gic](https://github.com/chrisworsey55/atlas-gic) | 2.5k | Python | 自我进化的 AI 交易 Agent 团队 | **「Agent 提示词就是权重，夏普比率就是损失函数」**：分层多 Agent（宏观/行业/大师/决策）每日辩论；每个建议按真实结果打分；滚动夏普最差的 Agent 提示词被定向修改，**跑 5 个交易日 → 改善则 git commit 保留，否则 git revert**；达尔文权重区间 0.3–2.5，头部每日 ×1.05、尾部 ×0.95；历史回测 18 个月 54 次修改、保留 16 次（30%），进化确实大部分被回滚 |
| [minihellboy/factorminer](https://github.com/minihellboy/factorminer) | 140 | Python | 自进化的因子挖掘 Agent | 生成可解释公式 → 可复现评估 → 记录血统/指标/准入决策；**Research Skills** 带适用性、不确定性、矛盾追踪；证据包（公式血统、试验账本、内容寻址）可验证；训练/验证切分与 purge 防前视；支持 DeepSeek 等 LLM 作为行动规划器 |
| [0xSanei/darwinia](https://github.com/0xSanei/darwinia) | 85 | Python | 达尔文式自进化交易策略 | 50 个随机 DNA 的 Agent 在真实 BTC 数据上竞争，弱者淘汰、强者繁殖；17 个「基因」、6 类对抗攻击（假突破、插针、震荡洗盘等）；提供 OpenClaw / Claude Code skill 与交互式仪表盘；口号直指「手写 `RSI > 70 = sell` 的规则会失效」 |
| [jiayx01/evostock-lab](https://github.com/jiayx01/evostock-lab) | 2 | Python | 给自身历史判断打分的股票研究循环 | **完整治理闭环**：每轮研究写入不可变决策记录（当时可见事实、推理、条件行动）→ 在固定窗口（1h/收盘/1/5/20 交易日）相对三个基线（实际操作、持有不动、仅建议）打分 → 教训进入隔离区 → 必须通过明确门控并经你批准才能晋升为约束未来决策的规则；门槛示例：≥20 个独立信号、跨多个市场状态、扣费后风险调整收益提升、最大回撤不恶化；四层记忆：追加式事实源 / 可重建派生状态 / 治理隔离区 / 只读使用层；fail closed；默认 plug in Claude Code/Codex，不自动下单 |
| [KairosPan/gravit-agent](https://github.com/KairosPan/gravit-agent) | 4 | TypeScript | 随投资经验成长的自进化投研 Agent | 持续 harness（H=(p,G,K,M)）双环路自改进；研究 + 模拟盘（paper trading）；市场/账户/策略三层；人工保留最终决策；强调可审计与前瞻模拟 |
| [tarsyang/quantevolve](https://github.com/tarsyang/quantevolve) | 58 | Python | 进化式量化策略开发系统（OpenEvolve 分支） | 市场数据 → LLM 策略生成 → 回测评估（PnL/夏普/最大回撤）→ 策略库（遗传物质）循环；经典进化回测闭环 |
| [virattt/ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) | 65.4k | Python | AI 对冲基金多 Agent 团队 | 多角色（价值/成长/情绪/风险等）协作范式，可做投研多角色参考；本身不是自进化 |
| [moss-site/moss-trade-bot-skills](https://github.com/moss-site/moss-trade-bot-skills) | 392 | Python | 自然语言驱动的交易 Agent 技能 | 五支柱策略（趋势、均值回归等），技能化组织 |
| [Shelpid/SETS](https://github.com/Shelpid/SETS) | 311 | JS | 自我改进的交易机器 | 交易策略自改进工程实现 |
| [howdymary/autopredict](https://github.com/howdymary/autopredict) | 112 | Python | 自改进预测市场 Agent 框架 | 结果驱动的策略自改进 |
| [guixu-project/guixu](https://github.com/guixu-project/guixu) | 7 | Rust | 自主数据发现与交易的自进化 Agent（VLDB 2026） | 数据发现 → 因子/策略一体化自进化 |

## 四、提炼出的六条设计原则

1. **先定义可度量的目标函数与基线**
   - 没有基线的「进化」无法证明有效。ATLAS 用滚动夏普；EvoStock 用三个基线（实际操作 / 持有不动 / 仅建议）；QuantEvolve 用 PnL、夏普、最大回撤。
   - 基金组合场景建议：年化收益、夏普、最大回撤、换手/交易成本、相对「持有不动」和「60/40 基准」的超额。

2. **决策账本（append-only）是一切的地基**
   - EvoStock：决策时可见事实 + 推理 + 条件行动先落账，之后按固定窗口打分，绝不事后改写。
   - 关键：**无前视偏差**（outcome 计算必须带 `as_of`），事实与结论分离。

3. **经验资产化，但必须经过「隔离 → 证据门控 → 人工批准 → 晋升」**
   - Evolver 的 Gene/Capsule/Event、FactorMiner 的 Research Skills（适用性/不确定性/矛盾）、ARSI 的 Memory + Reflection、paperthin 的 skillbook。
   - 候选教训/规则不能直接改变决策，必须通过明确门控：独立样本数、跨市场状态、扣费后风险调整提升、回撤不恶化（EvoStock 的 ≥20 信号、多 regime 是很好的起点）。

4. **进化采用「变异 → 评估 → 选择 → 保留/回滚」并可审计**
   - ATLAS：一次只改一处，观察 5 个交易日，改善才 `git commit`，否则 `git revert`；保留率 30% 说明严格门控是必要的。
   - OpenEvolve/QuantEvolve/DGM：维护历史版本档案与谱系，用验证集/实证结果选择。
   - Evolver：结构化 `genes.json` / `capsules.json` / `events.jsonl` 记录每次变异与理由。

5. **防止过拟合与「数据窥探」**
   - 训练/验证/留出切分、purge（FactorMiner）；固定窗口、多市场状态、跨 regime（EvoStock）；交易成本与换手约束；多角色对抗评审与延迟验证。
   - 应避免：在全样本上同时搜索规则和参数再报同一段样本的收益。

6. **安全边界：只研究/模拟盘，不下单；人工保留最终决策权**
   - EvoStock、gravit、FactorMiner 都不自动交易；Evolver 保护核心源码；EvoStock fail-closed；ARSI 明确编辑边界与预算上限。
   - 对我们：纯本地、标准库、可离线复现；任何自动晋升默认需用户审批（或显式 `--auto-promote` 仅限模拟模式）。

## 五、落到 fund-investment 项目：升级方案

现有 MVP 已有：组合配置、收益/风险指标、相关性、再平衡、Markdown 报告（纯 Python 标准库、49 测试）。在此基础上增加 `evolution` 子系统，把项目从「分析工具」升级为「自进化基金组合研究系统」：

### P1 决策账本 + 评估器（MVP 核心）
- `evolution/ledger.jsonl`：append-only 事件流。每轮记录：
  - 时间 `as_of`、组合快照、市场状态标签（如趋势/震荡/高波动，用可复现规则判定）
  - 当时的判断/候选规则（含条件与置信度）、基线快照
- 评估器：在固定前瞻窗口（如 5/20/60 交易日）对比实际组合、持有不动、基准组合的收益/夏普/最大回撤，写入 `outcomes`。
- 单元测试验证：无前视（as_of 之后的数据不进入决策记录）、可重放。

### P2 经验隔离区 + 证据门控
- `evolution/lessons.json`（候选教训，带 `status: quarantined|approved|rejected`、证据统计）
- 门控规则（可配置）：独立信号数 ≥ 20、覆盖 ≥ 2 种市场状态、扣费后风险调整收益提升、最大回撤不恶化、样本外确认。
- CLI：`python3 -m fund_portfolio evolve review` 展示候选证据；`evolve approve <id>` 人工批准后晋升为 `rules`；默认只读隔离区不能约束决策。
- 结构化资产借鉴 Evolver：`genes`（可复用规则/策略基因）、`capsules`（经验胶囊/案例）、`events`（审计事件）。

### P3 规则/权重进化器
- 候选假设来源：
  - 规则模板变异（如再平衡阈值 ±3%/±5%/±10%、动量/均值回归/波动率目标、**RSI 超买超卖择时**等作为候选特征而非硬编码）
  - 参数网格/随机搜索（标准库 `random` + 固定种子，可复现）
  - 组合权重进化（遗传算法/进化策略：种群、交叉、变异、选择）
- 评估：仅在训练窗口选择；验证窗口确认；留出窗口最终检验；全部记录谱系（父代、变异点、指标）。
- 接受准则：相对当前生产版本，验证集风险调整收益提升且最大回撤不恶化才「commit」到新版本（类比 ATLAS git commit/revert，本地版本 JSON 快照 + 报告）。

### P4 报告/界面与可选 LLM 提案器
- 在 Web 仪表盘增加「进化」页：当前生产规则版本、候选池、证据、事件时间线、净值 vs 基线。
- 可选 LLM 提案器（ARSI/GEPA/ATLAS 式）：用反馈生成规则/提示变异候选，但评估与门控全部由本地确定性代码完成；不联网也能跑默认模式。
- 可选 `serve` API 增加 `/api/evolution`。

### 不做（保持边界）
- 不自动下单、不接券商、不抓实时行情（CSV 输入）；不做黑箱「越调越好」的全样本参数搜索。

## 六、参考清单（快速链接）

- 地图：https://github.com/lobehub/awesome-rsi
- 框架：https://github.com/ARSI-LAB/ARSI · https://github.com/rsi-gear/gear · https://github.com/EvoMap/evolver · https://github.com/algorithmicsuperintelligence/openevolve · https://github.com/gepa-ai/gepa · https://github.com/jennyzzt/dgm
- 金融 RSI：https://github.com/chrisworsey55/atlas-gic · https://github.com/minihellboy/factorminer · https://github.com/0xSanei/darwinia · https://github.com/jiayx01/evostock-lab · https://github.com/KairosPan/gravit-agent · https://github.com/tarsyang/quantevolve
