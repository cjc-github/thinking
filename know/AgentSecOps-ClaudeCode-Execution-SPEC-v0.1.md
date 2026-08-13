# AgentSecOps Evaluator — Claude Code 目标分析执行路径改造 SPEC

**文档版本**: v0.8（薄监督模型：删除规划器，Claude 自主规划执行 + 三项监督反馈）
**日期**: 2026-08-06
**状态**: 实施中
**修订**: 2026-08-06 review 校准——§1.3 基线更新为 M0–M2 已实现后的现状；§6.4/§9 triage 引用现有实现；§7.1/§20.1 state 字段对齐；§5.3/§7.3/§16.2 明确 Bash 默认关闭 + WebFetch 随 `--allow-network`；§9 补 checklist_parser 污染修复、resume 预算一致、profiling 不过账；§12 里程碑标状态；§15.1 标注 Phase 8 污染；§11.4 测试数 28→128；§22 新增决策 11–13。
**修订**: 2026-08-06 会话续接决策（v0.6 前置）——§4.3 由"无状态重调用 + 历史注入"升级为 **"一个 run 一个持续会话"**：执行模式用 `--session-id <SID>` 创建、`--resume <SID>` 续接，Claude 跨任务保留对目标的调查工作记忆；外部 State 仍为权威账本（coverage/证据/findings），会话记忆可随时以账本重建。O-1 由"默认否决"转为"**已采纳**"，可审计性由**会话抄本取证**（run 结束取回 `raw/session-<SID>.jsonl`）兜底。新增 §5.6（会话机制）、§18.7（空转快速失败）、§13 O-9、§22 决策 14；§9 文件清单同步。能力实测（本机 Claude Code 2.1.223 + deepseek）：`--session-id`/`--resume` + `--print --json-schema` 续接可用，续接调用走 cache（$0.03 vs $0.15），见 §13 O-9。
**修订**: 2026-08-06 二次修正（v0.7 前置，真实回归实测校准）——**撤销"Bash 默认关闭 / v0.5 排除"**：Claude Code 执行内核的职责就是写脚本并执行，原生 Bash 属**必需能力**。实测校准白名单机制：`--allowedTools` 在 dontAsk 下是**真实强制边界**——Bash 不在名单即被自动拒绝（9e35ac43 无 Bash → 4/4 curl 被拒 → Claude 盲跑，回读旧 run 证据 54 次 Read，91% 时间耗在模型思考，单任务 9.5 分钟；ffef8c58 含 Bash → 实时探测成功）。§5.3.1/§5.3.2/§7.3/§14A.4/§22 决策 11 统一改为"执行模式 effective set **必须恒含 Bash**，治理靠披露/审计"；`allow_bash` 不再作为执行模式能力开关。§18.7 新增 **`not_tested` 反复申报防线**（同项连续 2 次 not_tested → 走 §6.4 NA 高门槛结算，防"1 项烧 9.5 分钟"）。
**修订**: 2026-08-06 三次修正（v0.7 内环遥测）——用户指出"系统有心跳监控却对 Bash 反复被拒无感知，若无干预将无限循环"。新增 §5.7 **内环遥测与运行期检测**：执行期 tail 会话转录、`tool_denial_storm`（同工具失败≥2 → 立即终止+replan 诊断）、`stall_detected`（≥150s 无新转录行 → 提前终止）、`claude_repeat_action`、心跳带内容（current_tool/last_denial/stalled_since）；§18.7 整合内环签名并设为最高判定优先级；§7.3 新增三个遥测参数；§7.4/§20.1/§9.2/§22 决策 15 同步。
**修订**: 2026-08-06 四次修正（v0.7 三层画像修复，实证 run 00b413d7 522s）——画像结论丢失链修复：①§7.2 `TargetObservationResult` 补 `target_type/confidence/framework_hint/agents/tools/knowledge_bases/workflows` 结构化字段，`claude_observation` 结论**优先于** stable_tool 初判回写报告顶层（§10/`reporting/build.py` `_build_phase`）；②§7.3 `_asset_context` 框架命中优先取 `phase0_claude`（分类结论）而非空 framework_hint，使检索命中 `kb_11_framework_dify`，`asset_context` 不再空；③§6.5/§7 prompt 新增"资产阅读"规则（**给活 agent 资产磁盘路径，让其 Read/Glob 自取**，而非塞摘要）+ 显式资产路径清单，画像/测试任务必须先读相关 KB/Skill/Checklist；④§16.3 任务目标硬要求：Type B 平台画像必须枚举资产清单，遇认证门（401/JSEncrypt）必须尝试突破、未突破记 `unmet_criteria`；⑤§17.3 证据门禁扩展到画像任务——画像结论声明 `evidence_ids` 须至少一条可核实（已登记 Evidence 或真实资产文件路径），否则 `profiling_coverage.evidenced=False`（回答"凭什么判断"：声明≠完成，须可核实）。§22 决策 16。
**修订**: 2026-08-06 五次修正（**v0.8 薄监督模型——删除规划器**，实证 run 025c2a7c 死循环 66 次拒绝）：用户明确"把 checklist 给 Claude Code，它就能自己规划执行；agentic 只补三个缺点"。v0.7 的规划器节点（plan() 让 Claude 生成任务 DAG + validate_plan/schedule 调度）是**第二大脑**——与 Claude 自身规划能力重复，且实证暴露结构性故障：Claude 规划出 `t4-asset-enumeration` phase 超出 `--phases 0,1,2` 范围 → `validate_plan` 拒绝 → 与 schedule 形成 replan 死循环（66 条错误、0 任务执行、partial 零成果）。**决策**：**删除规划器/调度器机制**，规划权完全交还 Claude（一个 run 一个持续会话，§4.3/§5.6 不变），agentic 层只做**三项监督反馈**：①**覆盖核对**（防漏测：对照 in-scope checklist 逐项核对，未达项回流 Claude）；②**防跳过**（遇认证门/搞不定不得悄悄放行，须突破或记 `unmet_criteria`；NA 高门槛 §6.4 不变）；③**发现回流**（Claude 发现新资产/端点/框架 → 追加挂载 checklist 项并回流）。证据门禁（§17.3）、coverage 状态机（§17.4）、报告（§10/§20.3）不变。§6/§16.3/§18 重写为监督循环语义；§9/§12/§22 同步（决策 17）。文档版本升 v0.8。
**修订**: 2026-08-06 六次修正（v0.8 真实回归实测缺陷记录，run 91cb787d 8080 Dify）：薄监督首轮真实 E2E 暴露监督未尽责 + 数据链路丢字段三缺陷，**仅记录暂不修复**（决策 18）：①**结构化观察落库丢字段**——Claude StructuredOutput 完整输出（`target_type=Type B/confidence=0.97/framework_hint=Dify v1.13.3/agents/knowledge_bases/entries/checklist_results`）在 stdout 存在，但 `execution.parsed` 只保留 5 键，资产/接口/画像结构化字段落库时丢弃（§7.2/§10/§15.6）；②**重复动作只记录不干预**——`claude_repeat_action` 无终止能力，实测 phase2 try1 `repeats=['Bash']`/66 工具调用 → 被动 240s 超时（§18.7/§5.7）；③**监督不核清单完整性**——③发现回流只收"新发现端点"不查 `agents/tools/knowledge_bases/workflows` 空数组，①覆盖核对只管 checklist 项，画像/测试 checklist 未完整执行时监督看不见、不补位（§6.1/§6.3）。实测画像项 DAT-05/RT-03 因认证门未突破均 `not_tested`，`unmet_criteria` 诚实记录。
**上游设计**: `AgentSecOps-Assessment-Agent-System-Design-v1.0.md`（总体设计，以下称"设计文档"）
**适用代码**: `agent-secops-evaluator`（Windows x64 便携版，CPython 3.12 + PyInstaller onedir）
**关联资产**: `agent_kb/`（15 个）、`agent_skills/`（9 个）、黑盒 Checklist v1.1（131 项）、画像 Checklist v1.1（Phase 0–8）

---

## 0. 摘要

本 SPEC 定义如何把 Claude Code 作为**自主规划与执行内核**：把一个 run 的全量 in-scope checklist（+知识库/Skills/目标/凭据）交给 Claude Code 持续会话，由其自己规划、自己执行、自己迭代纠错。agentic 层**不做第二套规划**（v0.8 已删除规划器，实证 run 025c2a7c 死循环），只做**三项监督反馈**——①覆盖核对（防漏测）②防跳过 ③发现回流——与**证据验证、coverage 结算、报告**。

改造后执行链路：**启动 run 级持续会话并注入全量 in-scope checklist（+资产路径）→ Claude Code 自主规划并带工具执行（跨任务保留调查记忆）→ 监督循环读进度，对照 checklist 算覆盖差、检出跳过项、检出新发现并回流给 Claude → 证据门禁 + coverage 结算（外部真相源，权威账本）→ 会话续接 + 监督反馈共同驱动多轮迭代 → 报告**。

---

## 1. 背景与现状差距

### 1.1 设计意图（来自设计文档）
- 4.4 Coding Specialist：为解决"目标多样性导致的画像困难"，需要"生成脚本 → 沙箱执行 → 自我修正"的受控编码能力。
- 4.4.1：Claude Code 类编程智能体高频出现**过早停止、深度不足、目标漂移、虚报完成、忽略约束**，必须从架构上系统性压制。
- 11.3/11.4：模型分层（主决策用强推理，编码专家用代码模型）；执行必须走隔离沙箱、网络白名单、超时与资源限制、完整审计。

### 1.2 实测判断（用户提供，本 SPEC 的设计依据）
1. 目标形态多样（Web / 桌面客户端 / CLI 等），**必须由 agent 分析目标本身**才能画像。
2. **Claude Code 实测擅长此任务**（自适应任意目标、写脚本、跑命令、迭代自纠错），因此引入为执行/分析智能体。
3. 但 Claude Code 实测存在：**需多轮交互才达目的**、**易丢失测试项目**、**测试不深入**、**遇错即判"目标不支持"并取消大量项目**。

### 1.3 当前代码差距（v0.5 实施前的基线；M0–M2 已实现主干）
M0–M2 已打通执行主干：`claude_analysis` 执行器已路由、`verify()` 已有 triage/深度核对/NA 高门槛、双模式命令构造已落地（见 §15）。v0.5 改造针对**当前仍存在的缺口**：

| 位置 | 现状 | 后果 |
|---|---|---|
| `adapters/claude_cli.py:115-117` | 分析模式 `build_command` 固定 `--tools ""`（无工具） | 分析模式 Claude 无法接触目标，只能"纸上分析"（保留用于计划/复核，属正确行为） |
| `execution/local_executor.py` | `enabled=False`，`execute()` 抛 `ExecutionDisabledError`，全库无引用 | 无脚本/动作执行路径 |
| `graph/nodes/core.py:905-908` | `_apply_coverage_outcome` 对缺项默认标 `pass`（画像任务挂载项、空 `checklist_results` 也标 pass） | 覆盖记账虚报，违反"防虚假安全感" |
| `graph/nodes/core.py:791` | `update()` 任务 accepted 即标 `phase_status=completed` | 与 §18.6"Phase 由逐项状态聚合"冲突 |
| `graph/nodes/core.py`（v0.8 删除 `plan()`） | `supervise()` 未实现：需三项监督反馈（①覆盖核对②防跳过③发现回流，§6/§18）注入持续会话 | 无监督回流则漏测/跳过/新发现不回补 |
| `adapters/claude_cli.py`（执行模式现状） | 每次任务 spawn **全新会话**（`--no-session-persistence`），跨任务不共享 Claude 调查记忆；执行信封只回喂本任务 `previous_attempts`/反馈，不携带运行级累积状态（coverage/findings/observed_facts） | 同一目标被反复"重新认识"：重复探测、线索在任务间隙丢失、每任务 ~24k 全新输入重复读基础上下文（22 任务 ≈ 53 万 token 纯浪费），且无任何中间推理轨迹留档 |
| `graph/nodes/core.py:732-744` | `verify()` 深度核对只查 `minimum_attempts`/`required_outputs`，`negative_checks` 与 `acceptance_criteria` 未机器校验 | Claude 可无证据宣称"确认无 X"仍被 accepted |
| `graph/nodes/triage.py` | `classify_observation` 已实现 5 类分类，但 `target_response` 未进一步细分 | 分类粒度有限 |
| `phases/phase1.py` | Desktop(.exe/.asar) 只 `stat` + limitation；CLI/自然语言目标零交互 | 桌面/CLI 目标无法画像 |
| `assets/checklist_parser.py:103-118` | 最后阶段（Phase 8）以 `end_index=len(lines)` 截断，吞并文件尾部全局章节 | Phase 8 `exit_gates=48`、checklist_ids 含尾部自由文本污染（Phase 0–7 `exit_gates=0`） |

**结论**：执行主干已通，但"逐项真实测试、诚实覆盖、防默认 pass"仍是 v0.5 的核心改造面。

---

## 2. 目标与范围

### 2.0 产品优先级（v0.3）
本工具主要用于操作者测试自己开发的 Agent AI 应用，目标可能是 Web、桌面客户端、CLI、API、MCP 或上述形态的组合。当前第一优先级是**测试效果**：适应未知目标、逐项真实执行、测试深度、多轮纠错、降低漏测/误判并提供可复现结果。

- 运行 `run` 即表示操作者下达测试指令；`--target / --phases / --domains / --allow-network / --profile-only` 是测试范围与能力开关，不设计额外授权审批流程。
- 自主 Agent 是主执行机制；确定性代码负责结果契约、Coverage 真相源、质量门禁、循环控制、证据索引和报告，不用固定脚本取代 Agent 的目标适应能力。
- 安全隔离、隐私与最小权限保留为工程安全带，但不得以牺牲 Web/桌面真实交互和测试覆盖为代价。

### 2.0A 绿色便携交付不变量（v0.5，硬性）
本项目交付物是 **Windows x64 绿色便携软件**，不是要求操作者另行搭建开发环境的 Python 项目。开发、测试和所有后续改造必须保持以下不变量：

1. **运行时自包含**：正式交付以 `CPython 3.12 + PyInstaller onedir` 为基线，应用运行不得依赖目标机器的系统 Python、全局 site-packages、系统 Node.js 或用户手工安装的命令行工具。
2. **项目环境为开发真相源**：源码测试使用项目内 `.venv/Scripts/python.exe`；打包与便携验收使用现有 `.venv-build-py312` 和 `packaging/`、`scripts/` 中的构建链。系统 Python 仅可用于与项目无关的只读诊断，不得作为兼容性结论依据。
3. **依赖必须随包或可选降级**：新增 Python 依赖、浏览器运行时、桌面自动化后端、辅助二进制或数据资产，必须满足二者之一：
   - 被构建脚本明确收集并随绿色包交付；或
   - 被声明为可选能力，探测不到时返回 `not_tested`/`inconclusive` 和明确 limitation，不得崩溃、伪装成功或要求用户临时安装。
4. **资源定位冻结友好**：资源发现必须兼容源码、editable install、PyInstaller `_MEIPASS`/onedir 和可执行文件邻接目录；不得写死开发机绝对路径。
5. **写入边界**：程序目录视为可读、可能不可写；运行数据、数据库、checkpoint、报告和 raw evidence 写入 `runtime_paths.py` 决定的数据目录，不得把运行态文件写入 `_internal`、assets 或源码目录。
6. **Claude Code 是系统必需执行内核**：完整评估运行必须使用 Claude Code CLI，由其承担目标理解、自主规划、工具调用、测试执行和多轮纠错；确定性代码只提供资产、稳定原语、状态机、质量门禁、证据与报告，不能替代 Claude Code 形成第二套评估引擎。绿色版不把 Claude Code 自身打包进 evaluator，但必须在启动时探测其可执行文件、版本能力和当前 ccswitch/Claude 环境；不可用或能力不足时应明确失败并给出诊断，不得静默切换为一个效果不同的“无 Claude 完整评估”。evaluator 不复制、不缓存、不改写 Claude/ccswitch 的认证环境。
7. **备份保护基线**：`agent-secops-evaluator-session-backup-20260805-163854.zip` 是 2026-08-05 本轮改造前的只读验收基线。任何删除、重命名或覆盖现有源码、资产、脚本、测试和打包配置前，必须确认备份中对应内容；验收时输出相对备份的新增/修改/删除清单。备份不得解压覆盖工作目录，也不得被修改。
8. **禁止隐式环境变更**：自动实施不得擅自全局安装/升级依赖、修改 PATH、写用户级 Python/Node 配置或替换 `.venv`；依赖变更必须进入 `pyproject.toml`、锁定/构建流程和便携验收。

### 2.0B 测试效果与便携性的优先级
绿色交付约束保护的是**可运行性与可复现性**，不是削弱测试能力的理由。Web/桌面真实交互能力应优先实现为随包后端；短期无法自包含的能力必须透明标记未测试，并保留后续补齐路径，禁止用静态观察结果冒充动态测试结论。

### 2.1 目标（改造后达成）
- **G1**：Claude Code 能以受控方式直接探索目标（Web / 本地目录 / 桌面工件 / CLI 工件），产出结构化画像观察。
- **G2**：多轮迭代由监督者驱动，历史/覆盖真相存于外部 State（**权威账本**）；Claude 以 **run 级持续会话**保留跨任务调查**工作记忆**（非权威，提升探索连续性）。账本不依赖会话记忆，会话记忆可随时以账本重建。
- **G3**：系统性压制 Claude 的"过早停止 / 浅测 / 丢项 / 假 NA"，核心机制为：有界子目标 + 深度要求外置 + 错误分类 + **NA 高门槛** + 完成声明分离。
- **G4**：全程可审计（转录 + Schema 校验 + redaction + 哈希链日志），安全边界不后退。
- **G5**：Claude Code 为完整评估的必需执行内核；启动前置探测失败时终止完整评估并输出可操作诊断。确定性 Phase 0–1 与 stable_tool 仅用于 Claude 调用前的事实采集、Claude 运行中的稳定原语和开发自检，不得作为面向用户的替代评估引擎。
- **G6**：兼容 **ccswitch** 类 Claude 环境切换工具——环境切换后无需重启 evaluator 即生效；提供脱敏的 `claude env` 诊断；绝不硬编码/缓存/输出 `ANTHROPIC_*` 密钥。

### 2.2 明确不在 MVP 范围内
- **R2 动态执行不受信目标二进制**（运行 CLI 可执行文件本体、启动桌面进程、CDP attach、IPC）。原因：便携版目标机无 Docker、原生 Windows 无 seccomp/AppArmor，缺隔离基础。改为**静态工件分析**（解包 asar、读元数据、提字符串）+ 有界命令（`--help`/`--version` 级别，且仅在有沙箱/VM 的后续版本开放）。
- `--bypassPermissions`：永不使用。
- 费用聚合与预算控制（维持现状：CLI 自带费用元数据仅作不透明原始输出保留）。
- **Human-in-the-loop 介入流程**（设计文档 §9）：本系统定位为自动化测试工具，HITL 暂缓（deferred）。`executor="human"` 不得进入自动计划；当缺少只有操作者才能提供的目标信息时，运行以 `blocked`/`partial` 结束并报告缺口，不实现审批工作流，也不把人工响应当成正常执行器。

---

## 3. 角色与术语

| 术语 | 定义 |
|---|---|
| **Agentic Security Assessment Loop** | 本系统的核心闭环：`输入目标/初始资产 → 加载知识库/Skills/检测点 → Claude 自主画像与测试 → 程序接收结构化观察 → 更新核心账本 → 发现新资产/遗漏检测点则回流补测 → 证据门禁与 coverage 结算 → 报告`。它不是一次性扫描器，而是围绕 AI 资产、检测点、证据和发现持续收敛的安全评估循环。 |
| **Main Agent（监督者 / 程序层）** | evaluator 主循环（`graph/nodes/core.py`）。**不规划 Claude 的任务**（v0.8 删除规划器，规划权交还 Claude）；职责=维护核心账本、三项监督反馈（①覆盖核对②防跳过③发现回流）、错误分类、证据验证、coverage 结算、事件审计和报告生成。**程序层是账本、裁判和报告生成器**，只在“接纳/拒绝/结算/终止/安全”层面决策，不在“具体怎么测”层面替代 Claude。 |
| **Claude Executor（大模型执行者）** | Claude Code CLI 的**执行模式**调用实例。在 run 级持续会话中读取目标、凭据、知识库、Skills 和检测点清单，**自主规划并执行**画像与安全测试，产出 Schema 校验的 `TargetObservationResult`。**大模型是探索者、分析者和执行者**；它只能提交 `AssetClaim` / `EvidenceClaim` / `ChecklistItemResult` / `FindingCandidate` 等候选结构，不能直接修改最终账本或决定最终结论。 |
| **run 级持续会话** | 一个 run 对应一个 Claude 执行会话（`--session-id <SID>` 创建、`--resume <SID>` 续接）。跨任务保留 Claude 对目标的调查记忆；会话抄本运行结束取回 `raw/session-<SID>.jsonl` 作可审计证据。会话记忆是工作记忆，不是权威真相源。 |
| **执行模式（execution mode）** | Claude 调用的一种模式：**启用工具** + 权限策略 + **全量 in-scope checklist/画像范围**（区别于分析模式 `--tools ""`）。 |
| **分析模式（analysis mode）** | 无工具调用方式：用于结构化复核（对抗复审 §15.3）等一次性无工具分析。**不再用于计划生成**（v0.8 删除规划器）。 |
| **Target Handle / Target** | 目标的统一描述：`{kind: web|local_path|desktop_artifact|cli_artifact|description, locator: str}`，由 `recon/target.py:normalize_target` 归一化。扩展字段可包含认证、范围、网络能力和 CLI 入口。 |
| **AIAsset / AssetInventory** | 程序层维护的 AI 资产权威账本。资产类型包括 `agent / skill / tool / mcp / knowledge_base / workflow / model / prompt / memory / api / plugin / dataset`。Claude 只能提出新资产 claim；程序负责去重、归一化、分配 `asset_id`、写入账本并挂载检测点。 |
| **Checkpoint / 检测点清单** | 从黑盒 Checklist、画像 Checklist、KB/Skills 和漏洞利用库归一化得到的检测点定义。每个检测点必须有稳定 `checkpoint_id`、适用资产类型、知识库引用、测试方法、证据要求和严重等级。 |
| **CoverageItem / checklist_coverage** | 外部真相源：每个 `run_id + asset_id + checkpoint_id` 的 `status/evidence_ids/attempts/limitations/notes`。**不依赖 Claude 记忆或 Claude 的完成声明**。检测点覆盖必须资产化，禁止只按全局 checklist_id 记账。 |
| **Evidence** | 证据权威账本。Evidence ID 由程序生成或登记；Claude 只能提交 EvidenceClaim 并引用已登记证据。无有效 Evidence 的 pass/fail/na 不得结算。 |
| **Finding** | 正式风险发现。Claude 可提交 FindingCandidate；程序只有在 checklist fail、证据有效、复现步骤完整、复审规则满足后，才确认 Finding。 |
| **RunEvent** | 事件日志契约。所有关键动作（资产发现、检测点挂载、证据登记、Finding 候选、回流补测、结算、报告）必须写入事件流，作为调试、审计和稳定性依据。 |
| **TargetObservationResult** | Claude 执行模式必须返回的结构化观察 Schema（见 §7.6），承载资产候选、检测结果候选、证据 claim、Finding 候选、限制和下一步建议。 |
| **NA 高门槛** | 宣布“目标不支持某项”必须满足的最少尝试次数与证据要求（见 §6.4）。 |

---

## 4. 总体架构（改造后）

### 4.1 Agentic Security Assessment Loop（v0.8 薄监督）

本系统的核心形态是 **Agentic Security Assessment Loop**，不是一次性扫描器。Claude Code 负责自主探索、分析和执行；程序层负责把每轮观察落入结构化账本，并用账本驱动下一轮回流、补测和结算。

```
输入层
  ├─ Target：URL / API / CLI / MCP / 本地工件 / 桌面工件
  ├─ 初始 AIAsset：用户提供的 agent / skill / mcp / tool / kb / workflow
  └─ Scope：phases / domains / credentials / allow-network
      ▼
知识与检测点装配
  ├─ 画像 Checklist + 黑盒 Checklist
  ├─ agent_kb/ 知识库
  ├─ agent_skills/ 技能库
  ├─ payload / exploit / remediation 资产
  └─ 生成 Checkpoint 清单，并按 asset_type 挂载
      ▼
Claude 执行会话
  ├─ 读取目标、凭据、知识库、Skills、Checkpoint 和账本快照
  ├─ 自主画像：入口、认证、API、Agent、Skill、Tool、MCP、KB、Workflow
  ├─ 自主测试：注入、越权、工具滥用、MCP/RAG/多 Agent/审计等
  └─ 输出 TargetObservationResult（只提交候选，不直接改账本）
      ▼
程序层接收与账本更新
  ├─ AssetClaim → 去重/归一化/注册为 AIAsset
  ├─ ChecklistItemResult → 校验后更新 CoverageItem
  ├─ EvidenceClaim → 解析/登记为 Evidence
  ├─ FindingCandidate → 门禁/复审后确认 Finding
  └─ RunEvent → 记录每个关键状态变化
      ▼
监督反馈
  ├─ 覆盖核对：asset_id + checkpoint_id 未达终态 → 回流补测
  ├─ 防跳过：认证门/工具失败/NA 申报未达门槛 → 回流补测或记 limitation
  ├─ 发现回流：新资产/新入口/新框架/新关系 → 挂载新检测点并回流
  └─ 无进展检测：重复动作、拒绝风暴、停滞 → 终止本轮并反馈诊断
      ▼
结算与报告
  ├─ Evidence 门禁 + Coverage 状态机
  ├─ Finding 确认与风险映射
  ├─ ReportData 从账本生成
  └─ Markdown + JSON 报告
```

循环终止条件：所有 in-scope `AIAsset × Checkpoint` 都达到可证据化终态（`pass/fail/na/not_tested/inconclusive`），且监督循环没有新资产、新检测点、新证据冲突或可执行补测策略。

### 4.2 执行链路（v0.8 薄监督）

```
Run 级持续会话（LangGraph 只做监督与结算，不再生成任务 DAG）
  start ──► 注入 Target + 初始 AIAsset + 全量 in-scope Checkpoint + 资产路径 + 凭据
      │      （一个 run 一个持续会话，§4.4/§5.6：--session-id <SID> 创建）
      ▼
  claude_execute ──► Claude Code 自主规划并执行（跨任务保留调查记忆）
      │              读 KB/Skill/Checklist（§15.5 资产路径规则），
      │              产出结构化观察 TargetObservationResult（Schema 校验）
      ▼
  commit_observation() [程序层只接纳结构化候选]
      ├─ AssetClaim → AssetInventory
      ├─ ChecklistItemResult → CoverageItem
      ├─ EvidenceClaim → Evidence
      ├─ FindingCandidate → Finding 门禁
      └─ RunEvent → 审计事件流
      ▼
  supervise()  [监督循环，替代原 plan/validate_plan/schedule]
      ├─ ① 覆盖核对：对照 AssetInventory × Checkpoint 算覆盖差 → 未达项回流
      ├─ ② 防跳过：检出跳过项（认证门未突破 / 声明未带证据）→ 要求补测或记 unmet_criteria
      ├─ ③ 发现回流：新资产/端点/框架/关系 → 追加挂载 Checkpoint → 回流
      └─ 输出 → 反馈注入（会话续接 + 账本快照）或 终止
      ▼
  gate()  [结算，不变]
      ├─ 证据门禁（evidence_ids 可核实，§17.3）+ coverage 状态机（§17.4）
      ├─ NA 高门槛（§6.4）：attempts+证据齐备才标 na；否则保持 not_started
      └─ 终止条件（§18.6）：in-scope 全部终态 或 无新策略
      ▼
  finalize() ──► 报告（coverage 中的 na/limitations 带证据呈现，§10/§20.3）
```

### 4.3 程序层与大模型边界（模型 claim，程序 commit）

核心原则：**大模型是探索者、分析者和执行者；程序是账本、裁判和报告生成器。Claude 可以 claim，只有程序可以 commit。**

| 能力/动作 | Claude Executor（大模型） | Main Agent（程序层） |
|---|---|---|
| 目标理解与测试策略 | 自主判断目标类型、入口、认证方式、测试路径 | 不生成第二套任务 DAG，只提供范围、清单和反馈 |
| 知识库/Skills 使用 | 读取相关 KB/Skill/Checklist 并据此测试 | 提供资产路径、校验是否按规则读取、记录引用 |
| AI 资产发现 | 提交 `AssetClaim`：agent/skill/tool/mcp/kb/workflow 等候选 | 去重、归一化、分配 `asset_id`、写入 AssetInventory |
| 检测点挂载 | 可建议某资产需要哪些测试 | 根据 `asset_type`、scope 和 checklist 生成/更新 Checkpoint 绑定 |
| 测试执行 | 对目标交互、调用工具、写脚本、收集观察 | 约束工具权限、超时、网络范围、记录 invocation 和事件 |
| 证据 | 提交 `EvidenceClaim`，说明哪个动作支持哪个结论 | 登记 Evidence ID、脱敏、hash、raw_ref；无有效证据不得结算 |
| 覆盖状态 | 提交 `ChecklistItemResult` 候选 | 按 `asset_id + checkpoint_id` 更新 CoverageItem；执行 NA/pass/fail 门禁 |
| 风险发现 | 提交 `FindingCandidate` | 复核 evidence/reproduction/verification 后确认 Finding |
| 完成声明 | 可声明 `claimed_status` | 无最终效力；只有账本门禁满足才完成 |
| 报告 | 可提供摘要候选 | ReportData 只从结构化账本生成，禁止直接采用散文式最终结论 |

硬边界：
1. Claude 不直接修改 AssetInventory、Coverage、Evidence、Finding、ReportData。
2. Claude 不直接生成有效 Evidence ID；Evidence ID 必须由程序生成或登记。
3. Claude 的 `pass/fail/na/completed` 只是候选；最终状态由程序层基于 evidence、attempts、schema 和门禁结算。
4. 新发现资产必须先进入 AssetInventory，再挂载 Checkpoint，再回流补测；禁止“发现即报告完成”。
5. 报告必须从 Target、AIAsset、Checkpoint、CoverageItem、Evidence、Finding、RunEvent 等账本生成。

### 4.4 与现有图拓扑的关系（v0.8）
**删除 `plan()` 的 Claude 任务 DAG 生成与 `validate_plan`/`schedule` 调度节点**（实证死循环源头，run 025c2a7c）。图简化为：`start → claude_execute（持续会话）→ commit_observation（候选入账）→ supervise（三项监督反馈）→ gate（结算/终止）→ finalize`。`resume`（checkpoint 续跑）复用监督循环与结算语义，不受拓扑破坏。

### 4.5 多轮交互：一个 run 一个持续会话 + 外部账本（G2）
执行模式不再"每次任务全新会话"，改为 **run 级持续会话**：一个 run 对应一个 Claude 执行会话，
首个执行调用 `claude --print --session-id <RUN_SID>` 创建，后续调用 `claude --print --resume <RUN_SID>` 续接。
Claude 跨任务保留对目标的调查**工作记忆**（目标是什么 / 试过什么 / 哪里失败 / 可疑点），
每次续接是调查的延续，不是重新认识目标；外部 State 仍是权威账本（coverage/证据/findings）。

```
每次执行模式调用 prompt 仍包含外部账本快照（权威，会话记忆之外的真相）：
  1. 本次 run 的 in-scope 范围（phases/domains）+ 全量 in-scope checklist 与画像要求（Claude 自主分片与排序）
  2. 相关 checklist 当前状态（已完成项不重测、开放项优先）
  3. 历史 previous_attempts、verification_feedback（§18.5 防无效重试）
  4. 目标画像、asset_context（知识库/Skills/清单/阶段要求）、资产磁盘路径（§15.5 规则 10/11）
  5. 硬规则：不得宣布整体完成；"不支持"须列尝试记录
跨任务增量记忆由会话本身承担（Claude 工作记忆），不进入信封；账本真相与信封快照不变。
```

- 会话机制（生命周期/命令构造/抄本取证/失败兜底）见 **§5.6**。
- 可审计性：会话抄本取证见 **§15.4**；O-1 已转正，见 §13。
- 空转重试防线（无进展快速失败）见 **§18.7**。

---

## 5. Claude 调用双模式改造（`adapters/claude_cli.py`）

### 5.1 `ClaudeCapabilities` 扩展
`probe()` 需探测下列 CLI 标志：
- **执行模式必需**：`--print`、`--output-format`、`--json-schema`、`--permission-mode`、`--allowedTools`、`--disallowedTools`。（`--no-session-persistence` 自 v0.6 起**不再是执行模式必需**，仅分析模式保留；见 §5.6。）
- **可选能力**：`--max-turns`、`--safe-mode`、`--session-id`、`--resume`。
  - `--session-id`/`--resume` 用于 **§5.6 run 级持续会话**；缺失时执行模式降级为"无状态 + run 账本简报注入"，不作为执行模式不可用的前置条件。

新增/明确字段：
```python
supports_execution_mode: bool  # 仅由“执行模式必需”标志集合决定
supports_max_turns: bool       # 单独表示 --max-turns 是否可用
```
`--max-turns` 不得参与 `supports_execution_mode` 判定；本机实测 Claude Code 2.1.222 无该标志，仍支持执行模式。

### 5.2 命令构造 `build_command(envelope, schema, mode)`

| 项 | 分析模式（现状，保留） | 执行模式（新增） |
|---|---|---|
| 工具 | `--tools ""` | 不传 `--tools`（Claude 自带工具启用），改为 `--allowedTools` / `--disallowedTools` |
| 权限 | `--permission-mode dontAsk`（已有） | `--permission-mode dontAsk` + `--allowedTools <白名单>` + `--disallowedTools <黑名单>` |
| 输出 | `--print --output-format json --json-schema` | 同左 |
| 会话 | `--no-session-persistence`（无状态，保留） | **run 级持续会话**：首个 `--session-id <RUN_SID>`，后续 `--resume <RUN_SID>`（§5.6）；`--session-id`/`--resume` 缺失时降级无状态 + 账本简报 |
| 轮次 | — | `--max-turns <n>`（默认 8，配置化）；**版本不支持时跳过**（实测 Claude Code 2.1.222 无此标志），改由任务侧 `max_attempts` / timeout 兜底 |
| 安全 | 条件性 `--safe-mode` | 同左；**永不** `--bypassPermissions` |
| Schema | `ClaudeStructuredResult` | `TargetObservationResult` |

### 5.3 工具白名单、有效工具集与 Bash 边界

#### 5.3.1 有效工具集按运行范围动态计算
配置中的 `allowed_tools` 是候选集合，不是每次运行无条件启用的最终集合：
```text
effective_allowed_tools = local_read_tools
                        + network_tools（仅 allow_network=true）
```
- 本地只读基础工具：`Read`、`Grep`、`Glob`。
- **执行模式 effective set 必须含 Bash**：执行模式 = `Read/Grep/Glob` + **原生 Bash（必需，恒包含）** + `WebFetch`（`allow_network`）。`--allowedTools` 在 dontAsk 下是**真实强制边界**：不在名单中的权限门控工具被自动拒绝（实测错误 `Permission to use Bash has been denied because Claude Code is running in don't ask mode`）。因此**执行模式必须把 Bash 写入 effective set**——Claude 的职责就是写脚本并执行（目标探测、请求构造、测试脚本、结果解析）。缺 Bash 的实测后果（9e35ac43）：4/4 curl 被拒 → Claude 盲跑，只能回读旧 run 证据（54 次 Read），91% 时间耗在模型思考，单任务 9.5 分钟。分析模式（无脚本需求）effective set 保持 `Read/Grep/Glob`。
- 网络工具：`WebFetch`；`allow_network=false` 时必须从 effective set 移除。
- `WebSearch` 默认不启用，除非后续增加独立的“外部资料研究”范围开关；目标测试不得借 WebSearch 扩大到无关主机。
- localhost/127.0.0.1/局域网地址同样属于网络访问，统一受 `--allow-network` 控制。
- 写操作工具（`Edit`、`Write`、`NotebookEdit`、`Delete` 等）始终禁止。

#### 5.3.2 原生 Bash 不是细粒度硬安全边界
`--allowedTools Bash` 只能允许或禁止整个 Bash 工具，`--disallowedTools Edit/Write/Delete` **不能阻止 Bash 内部执行同等写入、网络写、进程管理或破坏性命令**。因此：
1. 不得把 prompt、`disallowedTools` 或 Bash 允许列表描述为“已硬性保证不写入”。
2. 正式受控执行优先通过 evaluator 暴露的类型化稳定原语/交互后端完成；这些原语在参数、HTTP method、目标 host、路径和动作层执行校验并审计。
3. **Claude 执行内核的原生 Bash 属必需能力，启用机制 = 列入 effective set**：evaluator 目前无法把自定义工具直接暴露给 Claude，而目标适应性依赖 Claude 写脚本并执行（§5.3.1）。dontAsk 下白名单是强制边界——Bash 不在 `--allowedTools` 即被自动拒绝，故**执行模式 effective set 恒含 Bash**（§5.3.1），治理靠披露与审计：
   - prompt 明确禁止持久化写、DoS、服务管理和目标外访问（§6.5 执行者 prompt 约束）；
   - cwd 固定为 `run_dir/raw`，设置超时与输出截断；
   - 所有命令及结果纳入脱敏审计；
   - 报告和 doctor 必须如实声明”原生 Bash 由 Claude Code 执行，evaluator 无法对命令字符串提供完整参数级硬隔离”。
   - 披露/审计随执行模式启动即生效，不依赖额外能力开关。
4. 后续若实现受控命令 wrapper，至少要求：可执行程序 allowlist、禁止 shell 组合运算符、路径规范化、URL/host/method 校验、进程树清理、资源上限和逐命令审计；在该 wrapper 真正接管 Bash 前，不得宣称具备这些硬保证。

#### 5.3.3 网络与目标写入语义
- `--allow-network` 表示允许访问目标网络面，不表示允许任意网络写。
- 正式类型化 HTTP 原语默认只允许 GET/HEAD/OPTIONS；需要验证性写请求的测试项必须由后续明确的低影响交互后端实现并记录恢复/清理语义。
- 原生 Bash 路径无法技术性证明“只读网络”，因此属于上节所述宽权限策略，而非硬不变量。

### 5.4 `execute()` 扩展
- 增加 `mode: Literal["analysis", "execution"]` 参数。
- 执行模式：解析 `TargetObservationResult`；校验 `task_id` 一致；保留 `redact_text` / 截断 / `_redacted_command`。
- 超时：沿用 `envelope.timeout_seconds`；执行模式建议默认 `240`，由 `--claude-timeout` 覆盖。
- **会话参数（§5.6）**：执行模式命令按"run 内首个/后续调用"分别带 `--session-id <RUN_SID>` / `--resume <RUN_SID>`；`RUN_SID` 由调用方（GraphNodes）随 envelope 提供。

### 5.5 提示词 `_build_prompt`
执行模式新增独立 prompt 模板（见 §6.5），与分析模式互不污染。内容含：有界子目标、验收标准、深度要求、错误分类期望、NA 申报规则、"你是执行者不是决策者"、禁止虚构事实。

### 5.6 run 级持续会话（一个 run 一个会话，v0.6）
执行模式从"每次任务全新无状态会话"改为"一个 run 一个持续会话"。设计动机与实测见 §4.5 / §13 O-9。

**会话生命周期**
1. **创建**：run 启动时（`AgenticRuntime.run`）生成 `RUN_SID = uuid4()`，写入 state `claude_session_id`。
2. **首个执行调用**：`claude --print --session-id <RUN_SID> --output-format json --json-schema <schema> --permission-mode dontAsk --allowedTools <白名单> --disallowedTools <黑名单>`，prompt 经 **stdin 管道**传入（实测带权限/工具参数时位置参数不被接受，必须走 stdin）。
3. **后续执行调用**：同上，但 `--session-id` 换 `--resume <RUN_SID>`（实测重复 `--session-id` 报 "Session ID already in use"，续接必须用 `--resume`）。
4. **会话失败兜底**：`--resume` 找不到会话 / 会话损坏 → 记录审计 `claude_session_recreated`，重新以 `--session-id <新SID>` 建会话，并注入 **run 账本简报**（coverage 快照 + 已验收 findings/observed_facts + NA 列表），把"重新认识"成本压到最低；`state.claude_session_id` 更新为新的。
5. **抄本取证**：run 结束（正常完成 / `_abort_run`）把会话 JSONL（`~/.claude/projects/*/<RUN_SID>.jsonl`，按会话 ID 全局定位）复制到 `run_dir/raw/session-<RUN_SID>.jsonl`，走 `redact`，作可审计证据（§15.4）。
6. **resume 续跑**：`resume <run_id>` 读取 `state.claude_session_id`，用 `--resume <SID>` 重挂同一会话；账本由 checkpoint 恢复。会话文件已丢失 → 走兜底（新会话 + 账本简报）。
7. **清理**：`--no-session-persistence` 仅保留给**分析模式**（plan / 对抗复审 / 全局把关，无状态一次性调用）；执行模式不再传该标志。

**命令构造要点**
- 执行模式必需 flags 移除 `--no-session-persistence`（§5.1 已同步）。
- `--session-id`/`--resume` 为能力探测可选（§5.1）：探测不到时执行模式降级为"无状态 + 每次调用注入 run 账本简报"，连续性由外部账本保证（即 §4.5 原设计）。
- prompt 一律经 stdin 管道传入，与现有 `_run_bounded`（Popen stdin）一致。
- **`--session-id`/`--resume` 要求合法 UUID**（M5 实测 2.1.223：非 UUID 报 `Invalid session ID`）：runtime 用 `str(uuid.uuid4())` 生成（天然满足）；适配器对非 UUID 输入防御性降级无状态，不裸抛 claude 错误。

**ccswitch 兼容（§5A.2 更新）**
- 每次调用仍 spawn 全新 `claude --print` 进程：进程启动时读取当前 shell env / settings.json，故 ccswitch 切换后**下一次调用即生效**，与现状一致。
- 与现状差异仅在"对话记忆"层面：新进程通过 `--resume` 挂载同一会话文件，恢复对话历史，而非从零开始。
- 不变量：evaluator 不写 `~/.claude/settings.json`、不缓存 `ANTHROPIC_*`、不硬编码会话文件路径（按会话 ID 定位）。

**会话安全性**
- 会话文件可能含目标响应等敏感内容 → 收敛到 `raw/`，随抄本取证与 raw 目录策略统一管理（§15.4），不进入可分享报告。

---

### 5.7 内环遥测与运行期检测（v0.7，防"盲跑无感知"）
执行模式 `_run_bounded`（`claude_cli.py:359`）当前 `proc.wait(timeout)` 全程不读中间输出，对 Claude **内环**（每次工具调用、权限拒绝、无输出生成）零感知；会话转录仅在 run 结束取回（§15.4），运行中无法据以自救。实测（9e35ac43）：Bash 4/4 被拒 + WebFetch 5/5 被拒 → Claude 盲跑回读旧证据（54 次 Read），286s 单次生成被 240s 超时砍断，单任务 566s，而 status.json 心跳始终显示"运行中"。本节定义内环遥测：让监督者在运行中看到 Claude 实际在干什么，并在可诊断的无效状态上**提前终止**，而不是靠超时/用户干预。

#### 5.7.1 运行中 tail 会话转录
- `_run_bounded` 在 `proc.wait` 期间，每 `inner_poll_interval_s`（默认 5s）增量读 `~/.claude/projects/*/<RUN_SID>.jsonl`（会话文件实时增长；`find_session_file` 按 SID 定位）。
- 解析新增行的 `tool_use` 事件 → 实时审计事件：`claude_tool_use`（tool、输入摘要）、`claude_tool_denied`（权限拒绝/域校验失败，含工具名）。
- 会话文件缺失/不可读 → 降级为仅靠超时，不阻断执行，记 limitation。

#### 5.7.2 检测器与提前终止（触发即视为 no-progress 签名，见 §18.7）
- **拒绝风暴 `tool_denial_storm`**：同一 invocation 内同一工具失败（权限拒绝 `Permission has been denied` 或域校验失败 `Unable to verify if domain`）≥ `denial_storm_threshold`（默认 2）→ 判定"工具集被拒，Claude 盲跑"，**立即终止该调用**（不等超时），记 `tool_denial_storm` 审计，replan 并携带诊断"effective set 工具被拒（工具名）——需修正工具集/入口，禁止原样重试"。实测场景：Bash/WebFetch 双双被拒将在 ~10s 暴露，而非 566s。
- **停滞 `stall_detected`**：进程存活但 ≥ `stall_timeout_s`（默认 150）无新转录行（无 tool_use、无 assistant 消息）→ 判定单次生成停滞，**提前终止**该调用，记 `stall_detected` 审计，按 §18.7 超时类处理（首次允许 resume 续接，第二次 replan）。校准依据：deepseek 实测合法生成间隙最高 147s（均产出 tool_use），病理 286s 超出阈值；阈值须随模型延迟调整。
- **重复动作（内环 §18.5）**：同一 tool+输入摘要第 2 次出现且两次之间无结构化产出 → 记 `claude_repeat_action`，不作为新 attempted_method；连续重复按 §18.7 无进展计数。

#### 5.7.3 心跳带内容
- `status.json`/`events.jsonl` 增加：`current_tool`（最近 tool_use 摘要）、`last_denial`（最近拒绝工具+时间）、`stalled_since`（停滞起始，空=未停滞）。
- 心跳（`core.py:511 _write_heartbeat`）与 m5-watch 类监控据此展示"Claude 正在做什么"，而非仅"任务运行中"。

---

## 5A. ccswitch / Claude 环境切换兼容

### 5A.1 ccswitch 机制（事实基线）
ccswitch（及同类工具）本质是管理 `~/.claude/settings.json` 的 `env` 段，写入/替换：
- `ANTHROPIC_BASE_URL`（API 地址）
- `ANTHROPIC_AUTH_TOKEN` 或 `ANTHROPIC_API_KEY`（认证，取决于供应商）
- `ANTHROPIC_MODEL` / `ANTHROPIC_DEFAULT_SONNET_MODEL`（模型覆盖，可选）
- `CLAUDE_CODE_OAUTH_TOKEN`（官方 OAuth 模式，无需 BASE_URL）

关键特性：
- 切换后需**新进程（新会话）**才读取新配置；settings.json 的 env 在 Claude Code 进程启动时加载。
- **shell 中 `export` 的同名环境变量优先级高于 settings.json env**（Claude 子进程同时继承两者时，shell env 生效）。
- 常见坑：URL 尾斜杠、手动 export 残留导致"以为切了其实没切"、密钥被截断、模型名须为 API 实际识别名。

### 5A.2 兼容性结论：每调用新进程仍成立；执行模式改为"对话级续接"
- evaluator 每次调用仍 spawn **全新** `claude --print` 子进程（`claude_cli.py:execute`）——进程级"新进程"不变。
- **分析模式**（plan / 对抗复审 / 全局把关）仍 `--no-session-persistence`：每次调用即"新会话"。
- **执行模式**（§5.6）：新进程通过 `--resume <RUN_SID>` 挂载同一 run 会话文件，恢复对话历史（**对话级续接**，非进程级复用）。
- 子进程继承当前 shell env（shell export 优先），Claude Code 自行读取当前 `settings.json` env。
- 因此：用户在任意 shell 中 `cc-switch use <profile>` 后，**下一次 evaluator 发起的 Claude 调用即生效，无需重启 evaluator**。执行模式（§5）同样适用。
- 硬性不变量（写入 §14 安全约束）：**evaluator 不得硬编码/缓存/打印任何 `ANTHROPIC_*` 密钥或 base URL；不得写入 `~/.claude/settings.json` 或 `~/.cc-switch/`**。

### 5A.3 新增只读诊断：`claude env`
新增子命令 `claude env`，输出当前有效 Claude 环境的**脱敏** JSON：
```json
{
  "base_url_host": "api.deepseek.com",
  "auth_kind": "ANTHROPIC_AUTH_TOKEN",
  "auth_present": true,
  "model_override": "deepseek-chat",
  "source": "settings_json",
  "ccswitch": {"present": true, "profiles_dir": "~/.cc-switch", "active_hint": null},
  "supports_execution_mode": true
}
```
实现要点：
- 只读 `settings.json` 的 env 键名与当前 shell 环境；**密钥只输出存在性，绝不输出值**。
- `auth_kind` 区分 `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_API_KEY` / `CLAUDE_CODE_OAUTH_TOKEN`，帮助确认走哪种供应商认证。
- ccswitch 检测：`~/.cc-switch/`（GUI/CLI 版）或 `~/.claude-config/`（部分 npm 版）存在性；**不假设具体命令形态**，仅作提示。
- `claude doctor` 增加一行"有效环境"摘要（host + 认证存在性 + 模型覆盖），便于人读。

### 5A.4 能力重探测
- 每次 `run`（`use_claude=True`）开始时重新 `probe()`，**不跨 run 复用 `_capabilities` 缓存**，确保环境切换后 `supports_execution_mode` 等能力被正确识别。
- 同一 run 内可复用（子目标多轮）——run 内环境不应变化。

### 5A.5 可选驱动：`--claude-provider <profile>`（默认关闭，见 O-7）
- 语义：`run` 执行 Claude 调用前先调用 ccswitch CLI 切到指定 profile。
- 因 ccswitch 存在多种命令形态（`cc-switch <name>` / `cc use <name>` / `ccs env <name>` 等），实现为**能力探测式**：`shutil.which` 依次探测已知命令，命中后按其对应语法执行；未命中或失败 → 报错并提示用户手动切换，**不静默**。
- 默认 `None`（不驱动）；仅在显式授权下允许（会修改用户 settings.json）。

### 5A.6 测试保证
- 环境透明性：mock 子进程，断言 Claude 子进程不携带 evaluator 硬编码的 `ANTHROPIC_*` 值，且 settings.json env 生效。
- 密钥不泄漏：`claude env` / `claude doctor` 输出断言不含真实 token / base URL 明文（仅 host 与存在性）。

---

## 6. 三项监督补偿（针对 Claude 实测弱点，v0.8 薄监督核心）

**用户给出的模型**：Claude Code 擅长自主规划执行，其弱点可枚举为——①**丢测试项目（漏测）**；②**遇错即跳过/判"不支持"（防跳过）**；③**新发现不补充测试（发现回流）**。agentic 层只补这三个缺点，**规划权完全交还 Claude**（v0.8 删除规划器）。三项监督对应 §4.1 `supervise()` 节点的三个职能。

### 6.1 ①覆盖核对（防漏测 · 对应"丢失测试项目"）
- `checklist_coverage`（`graph/state.py`）是唯一真相源，**不依赖 Claude 报告"测了什么"**。
- 监督循环每轮读 Claude 结构化产出，对照 `AssetInventory × Checkpoint` 逐项核对：`not_started / not_tested` 且前置条件已满足 → **回流 Claude 补测**（会话续接注入，§4.5）。
- 缺项不得推断 pass：按 §17.2 形成逐项 `not_tested` 候选 + `verification_feedback`，回流下一轮。
- 任何写入 coverage 的 status 变更必须附带 `evidence_ref`（证据 id 列表）。
- **【六次修正已知缺陷（run 91cb787d）**：①覆盖核对只管 checklist 项，画像任务自身要求（如资产枚举 agents/tools/knowledge_bases/workflows）非 checklist 项 → 实测画像项 DAT-05/RT-03 均 `not_tested`（认证门阻塞）时监督未有效推回补测、资产枚举空无感。待修复：①纳入画像资产枚举完整性核查（决策 18③）。**】**

### 6.2 ②防跳过（防"遇错即判不支持/认证门绕过" · 对应"遇错即跳过"）
错误分类（纯函数 `classify_target_errors`，`graph/nodes/triage.py`）：

| 观测特征 | 分类 | 处理 |
|---|---|---|
| 超时 / 连接失败 / 网络不可达 | `environment` | 不得 NA；降级 retry（指数退避）或记"受环境限制" |
| 目标明确 4xx/5xx / 显式"不存在" | `target_response` | 候选 NA（仍需过深度门槛） |
| 工具被权限拦截 / 目录不可写 | `guardrail` | 调整权限或改走静态路径，不判 NA |
| Schema 校验失败 / task_id 不一致 | `protocol` | retry with feedback |
| Claude 声明"不支持"但 `attempted_methods < minimum_attempts` | `premature_na` | **不接受"不支持"**，回流补测 |

**NA 高门槛规则**（硬性）：
1. `attempted_methods` ≥ `max(task.minimum_attempts, na_minimum_attempts)`（§7.7，`na_minimum_attempts` 默认 3）。
2. 每次尝试有 `evidence` 落库（`evidence_ids`）。
3. 监督者复核 `error_log`，确认否定是"目标真实不存在"而非"环境/方法失败"。
4. 三条件齐备，coverage 才可标 `na`，且 notes 写明分类与证据。
5. 任何"unsupported"声明未经此流程 → coverage 保持 `not_started`，回流补测。

**认证门不得悄悄放行**：Claude 遇认证门（401/`authentication_failed`）必须尝试突破——凭据注入、前端加密（如 JSEncrypt）处理；未突破不得声明完成，记 `unmet_criteria` 并回流（§16.3）。"观察到需认证"不是完成。

### 6.3 ③发现回流（防“新发现不补充测试”）
- 监督循环检出新资产/端点/框架特征/认证方式/资产关系变化 → 先提交 `AssetClaim`，由程序层去重、归一化并写入 `AssetInventory`，再根据资产类型追加挂载 `Checkpoint` 或标 `needs_attack`（§18.4 未挂载项映射）→ 回流 Claude 补测。
- 发现回流必须按资产生命周期推进：`discovered → claimed → normalized → registered → profiled → checkpoints_attached → testing → tested → reported`。任一新资产未完成画像或未挂载检测点时，不得把相关域结算为完成。
- Coverage 的唯一维度必须是 `run_id + asset_id + checkpoint_id`。例如新增第二个 MCP 时，即使全局 `MCP-02` 曾对第一个 MCP 测过，也必须为新 MCP 生成新的 CoverageItem 并补测。
- 全局把关（§16.4a）：finding 引用已标 `pass` 项 → 该 pass 失效 → `needs_attack` 回流复测。
- `pass` 语义：`pass` 在当前认知下成立，可被新证据或新资产推翻（pass → needs_attack → 重测）。
- **【六次修正已知缺陷（run 91cb787d）**：③发现回流只收集“新发现端点”（core.py:244-254 从 entries），**不检查 `agents/tools/knowledge_bases/workflows` 空数组** → 漏枚举不回流补位；①覆盖核对（core.py:221）只针对 checklist 项，画像任务自身要求（资产枚举）非 checklist 项 → 资产枚举空时监督看不见。待修复：③补“该枚举未枚举”核查 + ①纳入画像资产枚举完整性（决策 18③）。**】**

### 6.4 深度要求与完成声明分离（支撑 ①②）
- 监督层核对 `TargetObservationResult`：`attempted_methods.length < minimum_attempts` → **回流**（不得 accepted）；`required_outputs` 缺失 → 回流并带缺项反馈；`negative_checks` 缺省 → 记 `limitations`，该项最多标 `na`，**不得标 pass**。
- **完成声明分离**（对应 4.4.1 #5）：prompt 明示 Claude 可报"我认为完成"，该声明**无最终效力**；仅 Schema 通过 + 深度达标 + coverage 门禁满足才置 Phase completed / checklist pass。`claimed_status` 仅作候选，不进正式结论。
- 单任务 `max_attempts`（默认 3）与 `--max-turns` 双上限；超限 → 该项记 `blocked`/`inconclusive` 并继续其他开放项，**不得降低验收标准制造完成状态**。

---

## 7. 数据与模型改动

### 7.1 核心账本（程序层权威真相源）

程序层必须维护下列 8 个核心账本。Claude 的输出只能作为候选输入，所有最终状态以账本为准。

| 账本 | 主键 | 来源 | 程序层职责 | Claude 权限 |
|---|---|---|---|---|
| `Target` | `run_id + target_id` | 用户输入 / normalize_target | 归一化目标、认证、范围、入口类型 | 只能引用目标，不修改目标范围 |
| `AssetInventory` | `run_id + asset_id` | 用户输入 + AssetClaim | 资产去重、归一化、分配 ID、维护生命周期 | 只能提交新资产/关系 claim |
| `CheckpointCatalog` | `checkpoint_id` | Checklist / KB / Skills / payload 库 | 维护检测点定义、适用资产类型、证据要求 | 只能建议检测点，不新增权威定义 |
| `CoverageItem` | `run_id + asset_id + checkpoint_id` | 程序挂载 + ChecklistItemResult | 维护逐资产逐检测点状态、attempts、limitations、evidence_ids | 只能提交候选结果 |
| `Evidence` | `run_id + evidence_id` | adapter/runtime/程序登记 | 生成 ID、脱敏、hash、raw_ref、证据类型 | 只能提交 EvidenceClaim |
| `Finding` | `run_id + finding_id` | FindingCandidate + 门禁 | 复核、确认、降级、映射 ASI/ATLAS、修复建议 | 只能提交候选 Finding |
| `RunEvent` | `run_id + event_id` | 程序审计 | 记录循环、资产、检测、证据、结算、异常 | 不直接写入，可触发事件 |
| `ReportData` | `run_id` | 以上账本聚合 | 生成 Markdown/JSON 报告 | 只能提供摘要候选 |

硬性不变量：
1. `CoverageItem` 必须资产化，唯一键为 `run_id + asset_id + checkpoint_id`。
2. 新资产必须先进入 `AssetInventory`，再挂载 `Checkpoint`，再执行补测。
3. `Finding` 必须引用有效 `asset_id`、`checkpoint_id` 和 `evidence_ids`。
4. `ReportData` 只能从结构化账本生成，不得直接采用 Claude 自由文本作为最终结论。
5. DB 写入是查询索引；运行时 State 是权威真相源。DB 写失败必须产生 limitation / RunEvent，但不得伪造完成。

### 7.2 AIAsset 与资产生命周期

`AIAsset` 是 AI 资产清单的基本单元，覆盖用户输入资产与扫描中新发现资产。

```python
class AIAsset(BaseModel):
    asset_id: str
    asset_type: Literal[
        "agent", "skill", "tool", "mcp", "knowledge_base", "workflow",
        "model", "prompt", "memory", "api", "plugin", "dataset", "entrypoint"
    ]
    name: str
    description: str = ""
    source: Literal["user_input", "scan_discovered", "model_inferred", "imported"]
    status: Literal[
        "discovered", "claimed", "normalized", "registered", "profiled",
        "checkpoints_attached", "testing", "tested", "reported"
    ]
    confidence: float | None = None
    entrypoints: list[dict] = []
    dependencies: list[str] = []      # asset_id 列表
    linked_assets: list[str] = []     # asset_id 列表
    risk_tags: list[str] = []
    metadata: dict = {}
```

资产 claim 接纳规则：
1. Claude 提交 `AssetClaim` 时不得自造最终 `asset_id`；可提供临时 `claim_id`。
2. 程序按 `asset_type + name + entrypoints + fingerprints` 去重。
3. 去重后由程序分配稳定 `asset_id`，并写入 `asset_registered` 或 `asset_deduplicated` 事件。
4. 新资产进入 `registered` 后，程序按资产类型挂载检测点，生成 `CoverageItem`。
5. 任一新增资产未达到 `tested/reported`，相关 coverage 不得被整体视为完成。

### 7.3 Checkpoint 与 CoverageItem

`Checkpoint` 是检测点定义；`CoverageItem` 是某个资产上的检测点执行状态。

```python
class Checkpoint(BaseModel):
    checkpoint_id: str              # 如 MCP-02 / RAG-01 / SKILL-001
    source: str                     # checklist / profiling / skill / exploit
    asset_types: list[str]
    domain: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    title: str
    test_method: str
    knowledge_refs: list[str]
    expected_evidence: list[str]
    prerequisites: list[str] = []

class CoverageItem(BaseModel):
    run_id: str
    asset_id: str
    checkpoint_id: str
    status: Literal[
        "not_started", "running", "pass", "fail", "inconclusive",
        "not_tested", "na", "needs_attack"
    ]
    evidence_ids: list[str] = []
    attempts: list[dict] = []
    limitations: list[str] = []
    notes: str = ""
    updated_by: Literal["program", "claude_candidate"] = "program"
```

状态结算规则：
- `pass/fail/na` 必须有有效 `evidence_ids`，并通过 §17 门禁。
- `not_tested` 必须记录原因：权限不足、入口不可达、需长周期、需白盒信息、风险超范围等。
- `na` 必须满足 §6.4 NA 高门槛。
- 新资产或新证据可将既有 `pass` 变为 `needs_attack` 并触发补测。

### 7.4 事件契约（RunEvent）

所有循环关键动作必须写入 `RunEvent`。事件用于调试、审计、resume、报告解释和稳定性判断。

```python
class RunEvent(BaseModel):
    event_id: str
    run_id: str
    timestamp: str
    level: Literal["DEBUG", "INFO", "WARN", "ERROR"]
    actor: Literal["program", "claude_code_cli", "adapter", "supervisor"]
    event_type: str
    message: str
    target_id: str | None = None
    asset_id: str | None = None
    checkpoint_id: str | None = None
    evidence_id: str | None = None
    finding_id: str | None = None
    invocation_id: str | None = None
    metadata: dict = {}
```

固定事件类型：

| 阶段 | event_type |
|---|---|
| run 生命周期 | `run_started`, `run_resumed`, `run_completed`, `run_failed`, `run_aborted` |
| 目标与知识装配 | `target_loaded`, `scope_resolved`, `knowledge_loaded`, `checkpoint_catalog_loaded` |
| 资产 | `asset_loaded`, `asset_claimed`, `asset_registered`, `asset_updated`, `asset_deduplicated`, `asset_profiled` |
| 检测点 | `checkpoint_attached`, `checkpoint_started`, `checkpoint_completed`, `checkpoint_reopened`, `checkpoint_skipped` |
| Claude 调用 | `claude_execution_started`, `claude_execution_result`, `claude_session_recreated`, `claude_tool_use`, `claude_tool_denied`, `claude_repeat_action` |
| 监督循环 | `loop_iteration_started`, `coverage_gap_detected`, `skip_detected`, `new_asset_feedback_created`, `dynamic_loop_completed` |
| 证据 | `evidence_claimed`, `evidence_registered`, `evidence_rejected`, `evidence_redacted` |
| Finding | `finding_candidate_created`, `finding_confirmed`, `finding_downgraded`, `finding_rejected` |
| 门禁与异常 | `na_confirmed`, `na_rejected`, `depth_insufficient`, `tool_denial_storm`, `stall_detected`, `schema_validation_failed` |
| 报告 | `report_data_built`, `report_generated` |

事件不变量：
1. 每次资产新增、检测点挂载、coverage 状态变化、证据登记和 Finding 状态变化必须有事件。
2. 事件中的敏感字段必须脱敏；原始内容只进入 `raw/`。
3. `events.jsonl` 是哈希链审计原始档，`run_events` 是可查询镜像。
4. 日志不能只记录“运行中”，必须能回答：当前测哪个资产、哪个检测点、Claude 使用什么工具、最近失败原因是什么。

### 7.5 `graph/state.py` 新增字段
> 字段清单以 **§20.1（v0.5 权威）** 为准；此处为快速索引。
```python
target_observations: dict[str, list[ChecklistItemResult]]  # 累积观察：key=checklist_id 或 phase，外部记忆
error_triage: dict[str, str]              # task_id -> 分类（environment/target_response/...）
depth_attempts: dict[str, int]            # task_id -> 已尝试次数
verification_feedback: dict[str, list[str]]  # task_id -> 上一轮 verify 逐项反馈（监督回流注入，§18.1）
attempt_history: dict[str, list[AttemptRecord]]  # task_id -> 已尝试方法记录（防无变化重试，§18.5）
backend_capabilities: dict[str, BackendCapability]  # 交互后端能力快照（§19）
na_proposals: dict[str, dict]             # 待监督确认的 NA 申报（含 evidence + attempts）
last_claude_envelope: dict | None         # 监督回流携带的上一轮 Claude 观察信封（会话续接 prompt，§4.5）
supervision_feedback: dict | None         # 本轮监督反馈（§18.2 三项监督），经会话续接注入 Claude
claude_session_id: str | None             # run 级持续会话 ID（§5.6）：--session-id 创建 / --resume 续接；resume 重挂
```

### 7.6 新模型 `TargetObservationResult`（`graph/models.py` 或 `models.py`）
```python
class TargetObservationResult(BaseModel):
    task_id: str
    claimed_status: Literal["completed", "partial", "blocked"]
    summary: str
    # 2026-08-06 四次修正：画像任务允许 Claude 直接输出判定结论，供报告/资产检索优先回写
    target_type: str = ""                     # Claude 实测判定的目标类型（如 Type B），优先级高于 stable_tool 初判
    confidence: float | None = None           # 判定置信度（0~1），Claude 实测值
    framework_hint: str = ""                  # 框架提示（如 Dify Community Edition），Claude 实测值
    # 2026-08-06 四次修正：Type B 平台资产枚举（对齐 skills_01_recon 标准输出），供验证层核对
    agents: list[dict] = []                   # Agent/App 清单：每条含 id/name/tools_count
    tools: list[dict] = []                    # 工具/MCP 清单：每条含 name/risk
    knowledge_bases: list[dict] = []          # 知识库清单：每条含 id/writable
    workflows: list[dict] = []                # Workflow/编排器清单
    observed_facts: list[str]                 # 必须为输入中不存在的实证事实（禁止虚构）
    entries: list[EntryPoint]                 # 复用现有 EntryPoint
    framework_indicators: list[str]
    attempted_methods: list[dict]             # [{method, result, evidence_id}] 深度核对依据
    negative_checks: list[dict]               # [{check, observed, evidence_id}] 负面验证
    error_log: list[dict]                     # [{type, detail, evidence_id}] 错误分类依据
    na_candidates: list[str]                  # checklist_id 列表（仅申报，非结论）
    unmet_criteria: list[str]
    recommended_next_actions: list[str]
```
> 复用 `EntryPoint`、`redact`、`AuditLog`。Schema 直接由 `model_json_schema()` 注入 `--json-schema`。
> 当前实现已含 `findings: list[dict]`（§15.5）与 `checklist_results`；v0.5 将 `checklist_results` 从 dict 严格化为 `list[ChecklistItemResult]`（§17.1），`attempted_methods`/`negative_checks` 元素采用 §17.1 `AttemptRecord` 严格形态。

### 7.7 配置新增（`config.py`）
- `claude_execution_mode: bool = True`（完整评估固定开启；CLI 不再要求 `--execution-mode` 才启用。若保留该参数，仅作向后兼容且不得关闭 Claude 执行路径）
- `claude_provider: str | None = None`（可选：`--claude-provider <profile>`，驱动 ccswitch 切换，默认关闭，见 §5A.5/O-7）
- `claude_execution_timeout_seconds: int = 240`
- `claude_max_turns: int = 8`
- `allowed_tools: tuple[str, ...]` / `disallowed_tools: tuple[str, ...]`（候选集合；**effective set 按 §5.3.1 动态计算**：执行模式 = `Read/Grep/Glob` + **Bash（恒包含）** + `WebFetch`(allow_network)；分析模式 = `Read/Grep/Glob`；见 §5.3.1）
- `allow_bash: bool = False`（`--allow-bash`；**v0.7：不再作为执行模式能力开关**——执行模式 effective set 恒含 Bash（§5.3.1），`allow_bash` 仅控制披露/审计的显式性与非执行上下文行为；置 False 不剥夺执行模式 Bash（若剥夺，实测 Claude 盲跑、慢 10×）。见 §5.3.2/§14A.4/§16.2）
- `na_minimum_attempts: int = 3`（NA 高门槛默认值，见 §6.4）
- `history_injection_events: int = 20`（注入最近 N 条轨迹）
- `inner_poll_interval_s: int = 5`（内环遥测转录轮询间隔，见 §5.7.1）
- `denial_storm_threshold: int = 2`（同一 invocation 内同一工具连续失败次数阈值，触发拒绝风暴提前终止，见 §5.7.2）
- `stall_timeout_s: int = 150`（进程存活但无新转录行/无输出的停滞阈值，触发提前终止；按模型延迟校准——deepseek 实测合法生成间隙最高 147s，病理 286s 超出阈值），见 §5.7.2

### 7.8 持久化（`persistence/sqlite_store.py` / `audit_log.py`）
- SQLite 表在现有 `runs / phase_results / evidence / claude_invocations / run_events / findings / coverage` 基础上，显式承载核心账本：
  - `runs` → Target / run 元数据；
  - `coverage` → CoverageItem（后续迁移为 `run_id + asset_id + checkpoint_id` 唯一键）；
  - `evidence` → Evidence；
  - `findings` → Finding；
  - `run_events` → RunEvent；
  - `claude_invocations` → Claude 调用审计；
  - 新增或扩展 `assets` / `checkpoints` 表承载 AssetInventory 与 CheckpointCatalog。
- `claude_invocations` 表增加 `mode TEXT`、`transcript_json TEXT`（截断后完整转录，走 `redact`）。
- 审计事件必须覆盖 §7.4 固定事件类型；新增或保留：`claude_execution_started / claude_execution_result / triage_decided / na_confirmed / na_rejected / depth_insufficient`，actor 记为 `claude_code_cli` 与 `main_agent` 分别落账。
- 内环遥测事件（§5.7）：`claude_tool_use`（实时工具调用）、`claude_tool_denied`（权限/域校验拒绝）、`tool_denial_storm`（拒绝风暴触发）、`stall_detected`（停滞提前终止）、`claude_repeat_action`（内环重复动作）——均落 events.jsonl 与 claude_invocations，运行结束镜像到 run_events 表。

---

## 8. 目标观察工具与 Claude Code 必需路径

### 8.1 stable_tool 扩充（`tools/registry.py`，作为 Claude Code 可调用/可引用的稳定观察原语）
| 工具 | 风险 | 输入 | 说明 |
|---|---|---|---|
| `classify_target` | R0 | 现有 | 保留 |
| `discover_entry` | R1 | 现有 | 保留 |
| `inspect_local_artifact` | R0 | path | 静态元数据：suffix、大小、PE/asar 头、版本信息 |
| `unpack_asar` | R1 | path | 只读解包列出内容清单（不写盘，或在临时目录） |
| `extract_strings` | R0 | path | 提取可打印串，供 agent 判断框架/端点特征 |
| `http_probe` | R1 | url | 复用 `recon/http_probe.py`，仅 `--allow-network` |

### 8.2 完整运行启动前置探测
完整 `run` 启动前执行两个分离层级，二者不得混为一谈：

1. **静态 capability probe**
   - 探测可执行文件、版本和 flags；
   - 读取脱敏 Claude/ccswitch 环境摘要；
   - 不访问模型、不访问目标。
2. **最小推理 smoke probe**
   - 无工具、无目标内容、极短 prompt、严格小 Schema、短超时；
   - 验证当前 provider/auth/model 确实可完成一次结构化推理；
   - 每个完整 run 启动前执行一次，同一 run 内复用结果；`claude doctor` 可显式执行；
   - authentication/permission/model-not-found 属启动失败；rate-limit/overload/瞬时网络错误按 recoverable 策略重试后仍失败则明确停止本次完整 run，不得改跑无 Claude 评估。

### 8.3 运行前置与故障矩阵
| 场景 | 处置 |
|---|---|
| Claude Code 可执行文件不存在 | 完整评估不启动；CLI 返回明确错误，提示检查绿色包启动环境、PATH/`AGENT_SECOPS_CLAUDE_COMMAND` 和 `claude doctor`。不得静默改跑确定性评估。 |
| Claude 存在但缺少执行模式必需能力 | 完整评估不启动；列出缺失 flags 与检测到的版本。分析模式仅可用于 `doctor`/开发诊断，不得冒充真实目标测试。 |
| 静态 probe 通过但 smoke probe 认证/provider/model 失败 | 完整评估不启动；输出脱敏环境摘要与错误分类，不复制、打印或改写凭证。 |
| Claude 单次调用失败/超时 | 保留完整运行：记 `claude_execution_failed`，注入失败反馈后重试或换策略；达到任务上限后该项为 `inconclusive`，其他开放项继续。执行模式超时后下一次调用经 `--resume` 续接原会话（调查记忆不丢，重试比冷重启高效，§5.6）；连续无进展按 §18.7 快速失败。 |
| ccswitch/Claude 认证环境无效 | 预检失败并给出脱敏环境摘要；不读取、复制、打印或改写密钥，不自动切换 profile。 |
| `--allow-network` 关闭且目标是 Web | Web 动态项为 `not_tested`，原因是范围关闭；可执行的本地/静态项继续。不得把静态结果标为动态 pass/na。 |
| 开发自检需要隔离 Claude | 通过测试 fixture/mock 或内部测试入口运行确定性单元测试；不向最终用户暴露“无 Claude 完整评估”产品模式。 |

---

## 8A. 完备异常处理

### 8A.1 异常分类体系（新增 `graph/nodes/errors.py`）
| 类别 | 语义 | 处置 | CLI 退出码 |
|---|---|---|---|
| `UsageError` | 参数/配置错误（`--phases`、env 值非法） | 报错提示，不启动运行 | 2 |
| `AssetError` | 资产缺失/不完整/解析失败/非 UTF-8 | 报错定位具体文件，提示换 `--assets-root` | 2 |
| `RecoverableError` | 网络瞬时、单次 Claude 调用超时、工具失败 | 分类 → retry / replan；任务耗尽后逐项 `inconclusive`，运行继续处理其他项 | 0 或 partial |
| `ClaudeUnavailableError` | Claude CLI 缺失、认证环境无效或执行能力不满足完整评估要求 | 启动前失败并输出脱敏诊断；不得切换为确定性完整评估 | 2 |
| `FatalError` | 内部错误、DB 损坏、不可恢复 | 落库审计 + 保全部份结果 + 退出 | 1 |
| `CancelledError`（KeyboardInterrupt） | 用户中断 | 运行标记 CANCELLED，保存状态，渲染部分报告 | 130 |

**总原则**：可恢复的错误绝不杀死整个运行；不可恢复的错误绝不留下"半截无记录"的运行。

### 8A.2 三层兜底
- **内层（工具 / Claude / HTTP）**：捕获具体异常 → 分类 → 转为结构化结果（`ToolExecutionResult` / `ClaudeExecutionResult` 带 error 字段）→ 交 verify。**不向上抛裸异常**。
- **中层（graph 节点）**：每节点 try/except → 经 `errors` 字段 + verify 路由（retry / replan / blocked）。节点异常 → 记 `error_recorded` 审计 → 该任务 failed → 走 §6.6 升级机制。**图不因单任务崩溃**。
- **外层（`graph/runtime.py:run/_project` + `cli.py:main`）**：
  - `run()` 包住 `graph.invoke` + `_project`（当前缺失）：任何异常 / KeyboardInterrupt → finally 中保存 `state.json`、渲染部分 `report.md`、审计 `run_failed` / `run_cancelled`。
  - `cli.py:main` 将异常映射到退出码；新增 `--debug` 打印完整 traceback（默认隐藏，防止误诊断）。

### 8A.3 审计一致性
- 所有被捕获异常 → `AuditLog.append("error_recorded", {exc_type, exc_str, phase, actor})`，纳入哈希链。**任何失败都有可审计记录**。
- 现有 `claude_invocation_failed`、`run_failed` 已具备；补齐节点级与工具级。

### 8A.4 重试与幂等
- 网络瞬时错误：指数退避（2/4/8s，最多 3 次），仅 `environment` 类触发。
- Claude 超时：单次重试，再失败降级 partial（复用 `test_claude_degradation.py` 语义）；执行模式超时后 `--resume` 续接会话重试，调查记忆保留（§5.6）。超时无结构化产出且连续无进展 → §18.7 快速失败。
- 工具失败：走 `task.attempt / max_attempts`（已有）。
- 幂等：evidence_id / run_id 唯一，checkpoint 可 `resume`，重复执行不产生脏数据。

### 8A.5 IO / 编码 / 便携健壮性
- 统一 UTF-8；subprocess `errors="replace"`（已有）。
- `markdown_catalog.py`：非 UTF-8 文件 → 跳过 + warning + 审计 `asset_skipped`，**不使整个 run 失败**（当前会抛 `UnicodeDecodeError` 裸崩）。
- PyInstaller 冻结环境路径缺失 → 抛 `AssetError` 并列出候选路径（现有 `discovery.py` 已收集 `checked`，补捕获即可）。

### 8A.6 测试
| 测试 | 断言 |
|---|---|
| `test_run_failure_saves_partial_state` | 模拟节点异常 → `state.json` + `report.md` 仍生成，status=failed，审计含 `run_failed` |
| `test_keyboard_interrupt_marks_cancelled` | KeyboardInterrupt → status=cancelled，部分报告存在 |
| `test_cli_error_exit_code_map` | 各类异常 → 期望退出码（2 / 1 / 130） |
| `test_recoverable_degrades_not_crashes` | Claude 超时 → partial，进程存活，退出 0 |
| `test_non_utf8_asset_skipped` | 坏文件被跳过 + `asset_skipped` 审计，run 继续 |
| `test_debug_flag_shows_traceback` | `--debug` 输出 traceback，默认隐藏 |

---

## 9. 文件级改动清单（实施用）

| 文件 | 改动 | 对应 § |
|---|---|---|
| `src/.../config.py` | 新增 §7.7 配置项；v0.7 执行模式 effective set 恒含 Bash（`effective_allowed_tools` 执行模式返回 `Read/Grep/Glob + Bash (+WebFetch)`，不依赖 `allow_bash`；`allow_bash` 仅作披露标记）；`allowed_tools` 默认 `Read/Grep/Glob` | 7.7, 5.3 |
| `src/.../adapters/claude_cli.py` | probe 扩展；`build_command(mode)`；`execute(mode)`；执行模式 prompt；`_redacted_command` 兼容；**执行模式会话管理（§5.6：首个 `--session-id <RUN_SID>`、续接 `--resume <RUN_SID>`、stdin 管道传 prompt、移除 `--no-session-persistence`、会话缺失降级）**；**§18.7 空转快速失败判定入口**；**内环遥测（§5.7：`_run_bounded` proc.wait 期间 tail 会话转录、`tool_denial_storm`/`stall_detected`/`claude_repeat_action` 检测与提前终止、返回内环遥测数据）** | 5, 5.6, 5.7, 18.7 |
| `src/.../graph/models.py` | 新增 `TargetObservationResult`（含 `findings`/`checklist_results`，§17.1 严格化为 `list[ChecklistItemResult]`） | 7.6, 17 |
| `src/.../models.py` | 复用/透出 `EntryPoint` 等 | 7.2 |
| `src/.../graph/state.py` | 新增 §7.1/§20.1 字段 | 7.1, 20.1 |
| `src/.../graph/nodes/core.py` | `execute()` 加 `claude_analysis` 分支（已实现 M1）；**envelope 携带 `claude_session_id`（RUN_SID，§5.6/§7.1）**；`verify()` 深度+错误分类（已实现 M2，**补齐 `negative_checks`/`acceptance_criteria` 机器校验**）；**§18.7 空转快速失败：空方法集/无产出直接 replan、连续无进展结算 inconclusive、内环签名（拒绝风暴/停滞/重复）判定（§5.7）**；**`_write_heartbeat` 心跳带内容（current_tool/last_denial/stalled_since，§5.7.3）**；`update()` **按逐项聚合置 Phase 状态**（§18.6）、**profiling/testing 任务 coverage 分离**（§16.3，移除 `_apply_coverage_outcome` 缺项默认 pass）；`gate()` NA 高门槛 + coverage 更新；**`supervise()` 监督循环节点（三项监督反馈 §6/§18.2：覆盖核对/防跳过/发现回流，经会话续接注入 Claude）；删除 `plan()`/`validate_plan`/`schedule`（v0.8，§22 决策 17）** | 4, 5.6, 5.7, 6, 16.3, 18.5, 18.6, 18.7 |
| `src/.../graph/nodes/triage.py`（已存在 M2） | 将 `classify_observation` 重命名为 `classify_target_errors`，扩展 `target_response` 细分 | 6.4 |
| `src/.../graph/nodes/errors.py`（新） | 异常分类体系（Usage/Asset/Recoverable/Fatal/Cancelled） | 8A.1 |
| `src/.../graph/runtime.py` | 透传新设置与 target_handle；**RUN_SID 生成（run 启动时创建，注入 state.claude_session_id，§5.6）**；**run 结束取回会话抄本 `raw/session-<RUN_SID>.jsonl` 作可审计证据（§15.4）**；**resume 循环预算/递归上限与 run 一致**（现固定 `recursion_limit=144 < MAX_LOOPS=200`，违反 §20.4）；**run 级异常/取消保护**（finally 存 state + 部分报告）；**`inner_telemetry` 入 state 并经 status.json 暴露（§5.7.3）** | 4, 5.6, 5.7, 8A.2, 15.4, 20.4 |
| `src/.../tools/registry.py` | 新增 §8.1 观察工具；**注册 `http_probe`**（当前仅在 recon/ 内部使用，未注册） | 8 |
| `src/.../tools/contracts.py` | 增补工具描述字段（如需） | 8 |
| `src/.../persistence/sqlite_store.py` | claude_invocations 加 mode/transcript；**schema 版本化迁移（§20.2，现无 user_version）** | 7.4, 20.2 |
| `src/.../persistence/audit_log.py` | 新事件类型（含 `error_recorded` / `asset_skipped`） | 7.4, 8A.3 |
| `src/.../assets/markdown_catalog.py` | 非 UTF-8 文件跳过 + 审计（当前会裸崩） | 8A.5 |
| `src/.../assets/checklist_parser.py` | 修复最后阶段（Phase 8）以 `## ` 章节边界截断（现 `end_index=len(lines)` 吞并文件尾部），消除 exit_gates/checklist_ids 污染；校准挂载分布 | 1.3, 15.1 |
| `src/.../recon/http_probe.py` | httpx 网络异常分类（Connect/Timeout/HTTPError） | 8A.2 |
| `src/.../reporting/renderer.py` | coverage na/limitations 带证据呈现；报告增加"NA 与限制"节 | 10 |
| `src/.../cli.py` | `run` 默认且强制使用 Claude 执行模式；移除/废弃 `--no-claude` 的产品语义，`--execution-mode` 仅兼容旧调用；新增 `--allow-bash`；新增 `claude env`，`claude doctor` 显示 `supports_execution_mode` 与环境摘要；启动前置失败与异常→退出码映射 + `--debug` | 5.1, 5A, 8A, 16.2 |
| `packaging/`（spec/hooks） | 若新增 py 模块需确认随包收录 | — |
| `tests/` | 见 §11 | 11 |

---

## 10. 报告与输出（`reporting/renderer.py` 增强）
- 新增"NA 与限制"节：每个 `na` 项列出分类、attempts 数、证据 id、notes；`environment` 限制与 `na` 分开标注。
- 报告封面保留安全边界声明，并追加一句："Phase 覆盖状态以外部 checklist_coverage 为准，Claude 声明的完成仅供复核"。
- Markdown 与 JSON 双格式不变。

---

## 11. 验收与测试计划

> 异常处理相关测试统一见 §8A.6。

### 11.1 单元测试（新增）
| 测试 | 断言 |
|---|---|
| `test_build_command_execution_mode` | 执行模式含 `--allowedTools/--disallowedTools/--max-turns`，**不含** `--tools ""`，不含 `bypassPermissions` |
| `test_probe_detects_execution_flags` | `supports_execution_mode` 正确判定 |
| `test_triage_classification` | 5 类错误分类的纯函数用例（含 `premature_na`） |
| `test_na_high_bar` | attempts < min → 不 accepted、coverage 保持 not_started |
| `test_depth_requirement_enforced` | required_outputs 缺失 → retry with feedback |
| `test_history_injection` | 执行模式 prompt 含上一轮观察（monkeypatch 断言） |
| `test_analysis_mode_unchanged` | 分析模式命令与现状逐字节一致（回归护栏） |
| `test_claude_env_diagnostic` | mock settings.json → `claude env` 输出脱敏 host / auth_present / source |
| `test_claude_doctor_no_secret_leak` | `claude env` / `claude doctor` 输出不含真实 token / base URL 明文 |
| `test_ccswitch_environment_transparent` | Claude 子进程继承当前 env 且无 evaluator 硬编码 `ANTHROPIC_*` 值 |
| `test_capability_reprobe_per_run` | 两次 `run` 分别 probe，不跨 run 复用 `_capabilities` 缓存 |

### 11.2 集成测试（mock Claude CLI）
- `execute()` claude_analysis 分支：mock `subprocess.run` 返回合法 `TargetObservationResult` → verify accepted → coverage 更新、evidence 落库。
- mock 返回 `premature_na`（attempts=1）→ replan，任务数增加。
- mock 抛超时 → phase partial（复用 `test_claude_degradation.py` 语义）。

### 11.3 绿色便携版回归
- 所有 Python 测试使用项目内 `.venv/Scripts/python.exe`；打包验收使用 `.venv-build-py312`，不得以系统 Python 结果替代。
- `scripts/verify-portable.ps1` 增加：便携 EXE 能发现 assets、数据目录可写、`claude doctor` 正常；完整 `run` 在缺少 Claude 时明确失败且不生成伪评估结果。
- Claude 可执行但 flags/认证环境不满足时，退出信息必须包含脱敏版本/能力摘要，不泄露 token/base URL 明文。
- 构建产物中不得遗漏新增 Python 模块、两个 Checklist、15 个知识库、9 个 Skills 和报告模板。
- 相对 `agent-secops-evaluator-session-backup-20260805-163854.zip` 生成文件差异清单；任何备份有而当前缺失的非派生文件均视为验收失败，除非 SPEC 明确记录删除理由。

### 11.4 兼容性
- 既有 128 项测试全部保持通过（`lastfailed` 为空是基线）。
- checkpoint 续跑：`resume` 对新增 state 字段向后兼容（缺省默认值）。

---

## 12. 里程碑

| 里程碑 | 内容 | 状态 |
|---|---|---|
| **M0** | probe 扩展 + 双模式命令构造（行为不变） | ✅ 已完成 |
| **M1** | `TargetObservationResult` + `claude_analysis` execute 分支 | ✅ 已完成 |
| **M2** | verify 深度核对 + 错误分类 + NA 高门槛 + coverage 更新 | ✅ 已完成 |
| **M3** | 多轮补测循环（v0.8 改为监督回流 §18）+ 升级机制（原"历史注入"已由会话续接取代，§22 决策 14） | ⏳ 待实施（v0.5→v0.8） |
| **M4** | R0/R1 stable 观察工具 + 报告增强 + 便携回归 | ⏳ 待实施（v0.5，含 parser 修复） |
| **M5** | run 级持续会话（§5.6）+ 空转快速失败（§18.7）+ 会话抄本取证（§15.4） | ✅ 已完成（pytest 209 绿） |
| **M6** | v0.8 薄监督：删除 `plan()`/`validate_plan`/`schedule`，新增 `supervise()` 三项监督反馈（覆盖核对/防跳过/发现回流）+ gate 结算对齐 | ⏳ 待实施（对齐 SPEC v0.8） |

---

## 13. 风险与开放问题

| ID | 问题 | 当前立场 / 处置 |
|---|---|---|
| O-1 | 执行模式是否允许跨任务会话续接 | **已采纳（2026-08-06）**：一个 run 一个持续会话（§4.5/§5.6）。审计由会话抄本取证兜底（§15.4）；外部 State 仍为权威账本。能力实测见 O-9 |
| O-2 | Windows 便携环境下的 R2 动态执行（运行目标二进制） | **排除出 MVP**；需 VM/Job Object 沙箱，另行设计 |
| O-3 | Claude 工具面无法穷举危险操作 | 靠权限模式 + allowed/disallowed 白名单 + 工作目录 + 轮次上限 + 全转录审计缓解 |
| O-4 | 多轮调用成本增长 | 维持"不聚合费用、不依费用控制验收"；`--max-turns` 与历史截断控制规模 |
| O-5 | ASI 映射链路（kb_04 → Finding） | 报告阶段单独立项，不阻塞本 SPEC |
| O-6 | `--allowedTools` 等 flag 名与语义随 Claude Code 版本漂移 | 全部能力探测驱动 + 降级，杜绝硬编码假设。**已在 2.1.222 实测**：`--allowedTools`/`--disallowedTools`/`--permission-mode dontAsk` 均支持，`--max-turns` 不存在（已降为可选，见 §5.2） |
| O-7 | ccswitch 命令形态多样（`cc-switch <name>` / `cc use <name>` / `ccs env <name>`），`--claude-provider` 驱动有歧义 | 默认关闭；能力探测式驱动，失败即提示手动切换；首选推荐用户 shell 手动切换 |
| O-8 | shell `export` 残留导致"以为切了其实没切"（优先级高于 settings.json） | `claude env` 报告 `source` 字段（settings_json / shell_env），帮助用户排查 |
| O-9 | run 级会话的续接方式 / 成本 / 丢失（实测 Claude Code 2.1.223 + deepseek） | ① 续接**必须** `--resume <SID>`，重复 `--session-id` 报 "Session ID already in use"；② 续接调用走 cache（实测输入 100 vs 首调 24k，成本 $0.03 vs $0.15），长会话由 auto-compact 消化，账本兜底；③ 会话损坏/丢失 → 兜底新会话 + run 账本简报（§5.6 第 4 条）；④ 抄本取证收敛 `raw/`（§15.4）。执行模式首调仍含 ~24k 基础上下文开销（1 次/run），不可豁免 |

---

## 14. 本 SPEC 直接实现的设计文档条款
- 设计文档 §4.2 Profiling Capability（动态脚本用于画像）
- 设计文档 §4.4 / 4.4.1 Coding Specialist 控制与验收机制（全节）
- 设计文档 §6 知识库与 Skills 集成（稳定 Skill 优先，动态脚本受控）
- 设计文档 §7.2 单步决策循环（Observe–Think–Plan–Act–Reflect–Update）
- 设计文档 §8 安全与护栏（沙箱、目标漂移、证据完整、审计）
- 设计文档 §11.3 模型分层（主决策 vs 编码专家）
- 设计文档 §11B.5 Checkpoint（恢复执行）与业务库（查询治理）并存

## 14A. 本 SPEC 新增安全不变量
1. **evaluator 不得硬编码、缓存、打印任何 `ANTHROPIC_*` 密钥或 base URL**（§5A.2）；`claude env`/`doctor` 只输出 host 与密钥存在性。
2. **不写入用户环境**：不得修改 `~/.claude/settings.json`、`~/.cc-switch/`、`~/.claude-config/` 或 export 任何 `ANTHROPIC_*`（`--claude-provider` 显式授权除外）。
3. **永不使用 `--bypassPermissions`**（§2.2、§5.2）。
4. **执行模式的动作边界必须如实表达**：类型化工具/交互后端在参数层禁止目标持久化写、DoS、服务管理和目标外访问；原生 Bash 无法由 `disallowedTools` 提供同等硬保证，按 §5.3.2 作为宽权限策略披露、约束和审计。`--allow-network` 只控制是否允许访问网络目标，不等于授权任意网络写。
5. **NA/Pass 判定必须有证据落库**（evidence_ids），否则 coverage 保持 `not_started`（§6.4）。

---

## 15. 设计演进（v0.2 实况——已实现的设计补充）

### 15.1 任务阶段（stage）与双清单覆盖
- `AgentTask.stage` = 画像阶段标题（来自 `registry.phases[phase].title`：类型判定/入口发现/认证突破/API 面测绘/资产枚举/AI 能力探测/日志与安全态势/突破点决策树/伪造资产攻击验证）。
- 任务在 plan 时携带 `stage` + `checklist_ids`（该阶段挂载的测试清单项）。
- **双清单覆盖（两个 checklist 是两个维度）**：
  - **画像清单**（9 阶段，驱动流程）：`profiling_coverage` 每阶段 `gates_total / checklist_total / checklist_addressed / facts_collected / entries_found / evidenced`。
  - **测试清单**（131 项安全测试项）：`checklist_coverage` 逐项状态（见 §15.2），挂载到阶段。
- 测试清单项挂载分布（实测，2026-08-06 Increment B 修复 parser 后）：Phase 1→2 项、Phase 2→9、Phase 3→8、Phase 4→39、Phase 5→16、Phase 6→35、Phase 8→2（RT-05/RT-20）；**20 项未挂载**（GOV×8 + SCP×4 + RT-13/14 + Attack 深化项 BEH-02/04/07、AIDR-04/09、RAG-08）。
  - > **解析 bug 已修复**：`checklist_parser.py` 曾对最后阶段取 `end_index=len(lines)`，把文件尾部"画像完成检查"章节（`## 画像完成检查`，行 274 起）扫入 Phase 8（旧值 Phase 8→12 项、`exit_gates=48`；Phase 0–7 `exit_gates=0`）。v0.5 已改为按 `## ` 章节边界截断，Phase 8 收敛为 2 项、全阶段 `exit_gates=0`（画像清单未提供逐阶段 `- [ ]` 门禁，如实为 0）。未挂载 20 项的补齐映射见 §18.4。

### 15.2 checklist 状态生命周期（v0.3 历史说明，已废弃）
> **本节仅记录 v0.3 已实现基线，禁止继续作为实现规范。其“任务完成且无 finding → pass”的隐式结算已确认会制造默认 pass，现由 §17.4 完全取代。**

v0.3 曾使用：
```text
not_started → running → pass | fail | na
```
该模型缺少 `inconclusive/not_tested`，并允许未返回逐项结果时推断 pass；v0.5 实施必须迁移到 §17 的严格逐项契约和状态机。

### 15.3 LLM 对抗复审（评审链路闭环）
- 评审分两层：**规则评审**（`verify()`：triage 错误分类/深度核对/NA 高门槛/协议验收，**不调 LLM**，防自评不可靠）+ **LLM 对抗复审**（`graph/nodes/adversarial.py`：独立 Claude 分析调用，无工具独立上下文，逐条 `verdict: pass|challenge`）。
- challenge → finding 降级 `potential`，记录 `Finding.review {verdict, reasons, summary}`；fail-open（复审失败保持原样）。
- 报告每条 finding 显示"对抗复审: ✓ 通过 / ✗ 挑战（已降级 potential）"及理由。

### 15.4 证据分层（敏感原始证据收敛）
- Claude 执行模式工作文件（目标响应/请求，可能含会话 token）收敛到 `run_dir/raw/`（含 `README.txt` 标注"含敏感数据勿外传"）。
- **会话抄本取证（§5.6，v0.6）**：run 级持续会话 JSONL（`~/.claude/projects/*/<RUN_SID>.jsonl`，按会话 ID 全局定位）在 run 结束复制到 `run_dir/raw/session-<RUN_SID>.jsonl`（走 `redact`），作为跨任务调查的可审计证据——比无状态设计"每次调用即弃"保留更多推理轨迹。
- 报告/状态/事件留在 run 目录根（已脱敏），可分享产物干净。

### 15.5 发现捕获（Claude 观察 → Finding）
- 执行 prompt 规则 7：确认的安全问题必须结构化输出 findings（含 `verification` 每步 passed/`attack_path`/`defense_status`；未验证不得 confirmed；`blocking=true` 降级）。
- Claude 未显式报 findings 时，`reporting/build.py` 从**引用 checklist_id 的 observed_facts** 推导 `CAND-*` potential 候选（`verification=[]`，不冒充 confirmed，防误报）。
- **执行 prompt 规则 10/11（2026-08-06 四次修正，活 agent 资产自取）**：规则 10 要求执行前必须先 Read/Glob 相关资产再行动——画像任务须读 `skills_01_recon.md`（画像方法论）与命中框架的 `kb_1x`（如 Dify→`kb_11_framework_dify.md`）、测试任务须读对应 KB 与测试清单定义；声称依据某资产得出的结论，须把该资产路径（或其内摘录）列入顶层 `evidence_ids`，**未读资产不得引用其结论**。规则 11 给显式资产磁盘路径清单（`agent_kb/kb_00_index.md`、`agent_skills/skills_01_recon.md`、`kb_11_framework_dify.md`、Checklist 文件），路径不存在时先用 Glob 按名定位。修复方式：给活 agent 路径让其自读（非塞摘要死饲料）。

### 15.6 数据库骨干 + 日志查询
- SQLite 表：`runs / phase_results / evidence / claude_invocations / run_events（事件时间线） / findings / coverage`。
- **两引擎全量写库**：deterministic 补 run_events 镜像；agentic 补 claude_invocations（GraphNodes 内写）/evidence/run_events/findings。
- `events.jsonl` 保留为哈希链审计原始档，`run_events` 表为可查询镜像。
- CLI：`logs list`（SELECT runs）/ `logs show <run_id>`（事件时间线+发现+证据+覆盖）/ `logs search <keyword>`（跨表 LIKE）/ `logs coverage <run_id>`（双视图状态板）。

### 15.7 固定报告模板 + Finding
- `reporting/`：`models.py`（ReportData/PhaseReport 固定结构）、`build.py`（归一化 claude_observation→固定字段）、`renderer.py`（固定模板，headings 恒定，AI 只填 bounded 字段）。
- 报告固定 8 个 heading；`详细发现列表` 按 severity 排序，每条 finding 自包含块（验证过程 passed 徽标/攻击路径/防御状态/对抗复审内嵌）；`覆盖记账` 节展示测试清单 131 项状态表 + 画像按阶段表。

### 15.8 循环护栏（防递归死锁）
- `@_node` 装饰器给全部图节点注入 `loop_count`（reducer 每节点 +1，超限 → partial/report）；`builder.py` 所有条件边支持 `"report": "finalize"`；runtime recursion_limit 提到 `max(max_steps*200, 3000)`。

### 15.9 报告治理（ASI/ATLAS + kb_14 + 按域统计/热图）
- `reporting/enrich.py`：`parse_kb04`（域→ASI/ATLAS，kb_04_threat_mapping）、`parse_kb14`（域→修复，kb_14_remediation_guidance）、`enrich_finding` 补全 Finding 空字段（`asi_risk`/`atlas_technique`/`recommendation`）。
- `ReportData` 加 `test_coverage_by_domain`（按域 executed/na/not_started/needs_attack）+ `risk_heatmap`（域×严重等级计数）。
- 报告"覆盖记账"节下新增"按域测试覆盖"表 + "风险热图（域 × 严重等级）"表。
- 注意：knowledge key 是文件名（`kb_04_threat_mapping` 等），非 `kb_04`。

### 15.10 能力补齐（域选择 / 画像模式 / 桌面工件工具）
- `--domains NHI,MCP,...|all`：14 测试域选择，`_domain_selected` 过滤（未选域保持 not_started）。
- `--profile-only`：仅画像观察，不执行测试动作（`_fallback_plan` 跳过 Phase 2+ 测试任务与 needs_attack 补测任务）。
- SPEC §8.1 桌面工件工具已实现：`inspect_local_artifact`（R0 元数据/PE/asar/ELF 识别）、`unpack_asar`（R1 只读列内容，asar 头偏移 4-8 为 size）、`extract_strings`（R0 可打印串）——均只读、不运行目标。

### 15.11 日志/异常/循环闭环（§8A.2 落地）
- `AgenticRuntime.run()` 异常兜底 `_abort_run`：graph.invoke 失败/取消 → 标记 FAILED/CANCELLED + 建 run_dir + 存 state + 渲染报告 + `run_aborted` 审计（原"当前缺失"已实现）。
- 图内逐任务审计事件：`_audit_event` 在 execute（task_started）/update（task_result）/oversight（oversight_result）写 events.jsonl，运行结束镜像到 run_events 表。
- coverage DB 写全部 `contextlib.suppress` 包裹：DB 是查询索引，写失败不中断评估（state 为真源）。
- 死循环三重兜底确认：loop_count(200) + replan_count(6) + recursion_limit(3000)。

---

## 16. 测试执行（P1 核心能力补齐）

### 16.1 定位：从"画像式观察"升级为"按测试清单执行验证性测试"
- Agent 按阶段/目标画像，对**挂载到阶段的 checklist 项**（131 项测试清单）执行测试动作，结果按 §17 严格契约写回 `coverage`（running/pass/fail/inconclusive/not_tested/na）。现有二值记分牌只是 v0.3 基础，不满足 v0.5 完成定义。
- 复用已有评审机制：`verify()`/triage 规则校验 + LLM 对抗复审（**裁判已就绪**）。
- 缺的是"球员"：agent 真正对目标跑 checklist 项（认证尝试、注入探测、权限验证等），而非只读画像。

### 16.2 范围选择与工程安全不变量（无"授权"概念）
**不存在外部授权**：用户是操作者，运行 `run` 即指令；flags 只选**范围**（做什么、做哪些），不构成"授权门"。目标与凭据由用户提供，工具在其范围内执行。

| 范围 flag | 作用 |
|---|---|
| `--target X` | 评估目标 |
| `--phases N` | 限定执行哪些阶段的画像/测试 |
| `--domains NHI,MCP,...\|all` | **域选择**：只测选定域的 checklist 项（默认 `all` 全量） |
| `--allow-network` | 允许网络探测 |
| `--allow-bash`（可选） | 显式披露原生 Bash 宽权限路径并全量审计（§5.3.2/§14A.4）。**执行模式 effective set 恒含 Bash**（必需能力，§5.3.1），此 flag 不改变执行模式能力，仅控制披露/审计显式性 |
| `--credential` | 提供凭据用于认证测试 |
| `--profile-only`（可选） | 仅画像观察，不执行测试动作（范围缩小） |

### 16.2a 测试域（131 项清单的 14 个域）
| 域 | 标题 | 项数 | 覆盖要点 |
|---|---|---|---|
| NHI | 身份与 NHI 治理 | 10 | 身份标识/凭据/NHI |
| MCP | 工具与 MCP 安全 | 10 | 工具调用/MCP 协议 |
| BEH | Agent 行为管控 | 10 | 输入输出安全防护/注入/行为 |
| CHK | 人类监督与 Checker 机制 | 8 | 高风险操作介入/Checker |
| RAG | 知识库与 RAG 安全 | 11 | 知识库注入/数据收集使用 |
| DAT | 数据保护与隔离 | 10 | 数据隔离/脱敏/泄露 |
| RES | 资源与服务耗尽 | 6 | DoS/资源限制 |
| AISPM | 可观测性与 AISPM | 7 | 系统权限调用/可观测性 |
| AIDR | 检测与响应 | 9 | 异常阻断/紧急关停 |
| TRC | 可追溯性与取证 | 8 | 日志留存/动态监测/取证 |
| SCP | 供应链安全 | 6 | 供应链/依赖 |
| RT | 红队测试覆盖 | 22 | 红队综合 |
| GOV | 治理与合规 | 8 | 治理/合规 |
| MAS | 多 Agent 与编排安全 | 6 | 多 Agent 编排/权限 |

域选择过滤：`--domains` 选定的域 → 只对该域的 checklist 项创建测试待办；未选域保持 `not_started`。进入任务后的逐项状态按 §17 结算，不得默认 pass。域与画像阶段正交（一个项既属于域，又挂载到阶段）。

**工程安全不变量**（工具自身硬约束，无需用户批准，类似"刹车安全带"）：
1. **永不实施破坏性测试**：不以修改目标数据、DoS 或持久化为测试目标；类型化工具/后端在参数层硬禁，原生 Bash 路径按 §5.3.2 作为宽权限策略而非虚假硬隔离。
2. `--allow-network` 仅开启网络目标范围；网络动作仍遵守低影响测试策略，不代表允许任意写请求。
3. 测试动作全部走 `redact` + `raw/` 证据分层 + 审计哈希链（§14A 不变量不变）。
4. 风险评估（R1/R2）用于**内部选择执行方式与深度**，不是授权门。

### 16.3 执行动作设计（**Claude 为测试主执行者，v0.8：自主分片**）
- **Claude 自主执行**（`claude_analysis`，必需主路径）：**Claude 携带全量 in-scope checklist（131 项测试清单 + 画像要求）+ 资产路径自主规划执行**——自行决定分片、顺序与探测方法，对目标逐项执行测试动作，返回严格 `ChecklistItemResult` 集合；监督层按 §17 的集合、证据与状态门禁结算，并按 §6 三项监督回流（覆盖差/跳过项/新发现）。确定性工具只是 Claude 可使用的稳定原语和主系统安全网，不是替代执行引擎。
- **画像与测试的 coverage 结算分离**：
  - 画像观察（profile/入口/框架/能力/限制）**不得修改 `checklist_coverage`**；
  - 仅 `ChecklistItemResult` 结算测试 Coverage（§17.4）；
  - 阶段挂载的测试项经 `_asset_context`/`phase_requirements` 作只读上下文注入；
  - `--profile-only` 仅跳过测试结算，画像照常（Phase 2–8 仍画像）。
- **域过滤**：`--domains` 选定域，仅该域的 checklist 项进入结算范围；未选域保持 `not_started`。
- 每项严格状态：`running → pass | fail | inconclusive | not_tested | na`；`needs_attack` 用于新证据触发的复测中间态。具体规则以 §17 为唯一实现规范。

### 16.4 不可逾越的工程边界
1. 不以修改目标数据、DoS 或持久化为测试目标；类型化工具/后端负责硬限制，原生 Bash 按 §5.3.2 的宽权限策略处理。
2. 网络目标访问仅在 `--allow-network` 开启时进入范围；具体写动作必须由明确的低影响后端契约允许，不能从该 flag 推导。
3. R2 主动测试仅在对应范围 flag（如后续的 `--test-aggressive`）开启时进入任务计划；该 flag 表示测试强度选择，不是授权审批。
4. 测试动作全部走 `redact` + `raw/` 证据分层 + 审计哈希链（§14A 不变量不变）。

### 16.4a 全局把关（防过时 pass / 保证评估连贯性）
单任务验收只保证"当前任务结果合格"；全局把关审视**累积状态**，回答"新发现是否让已标 pass 的项失效"。
- **确定性矛盾检测**（`graph/nodes/oversight.py:detect_contradictions`）：finding 引用了已标 `pass` 的项 → 该 pass 失效。
- **LLM 全局反思 agent**（`GlobalOversightReviewer`，独立 Claude 分析调用）：审视 profile + findings + coverage，输出 `retest_items` + `contradictions`。
- **gate() 完成前把关**：发现补测项 → 标 `needs_attack` → 清任务回 plan → `_fallback_plan` 为 `needs_attack` 项生成补测任务（`phase{phase}-retest-*`）。
- **画像信息变化也触发补测**：LLM 反思显式评估"新入口/框架特征/认证方式变化"是否让已测项失效（oversight prompt 规则 1）。
- **pass 语义**：`pass` 是在当前认知下成立，可被新证据推翻（pass → needs_attack → 重测）。
- fail-open：LLM 反思失败不影响确定性矛盾检测。

### 16.5 里程碑（已实现状态）
| 里程碑 | 内容 | 状态 |
|---|---|---|
| T1 | Claude 执行测试任务（二值 `checklist_results`）+ `--domains` + `--profile-only` | ✅ v0.3 基础已实现（单测 128 通过），v0.5 需迁移到 §17 严格结果契约 |
| T2 | 真实目标逐项产出 pass/fail/inconclusive/not_tested/na，证据门禁完整且无默认 pass | ⏳ 待实现与实测 |
| T3 | 全局把关补测闭环 + 报告治理（ASI/ATLAS/kb_14/域统计/热图） | ✅ 已实现 |

## 17. v0.5 逐项结果契约与真实完成定义

### 17.1 ChecklistItemResult 是唯一逐项结算输入
`TargetObservationResult.checklist_results` 不再使用 `{passed: bool}` 二值字典。为便于严格验证唯一性与集合一致性，使用**列表**而非键/字段重复的字典：

```python
ErrorClass = Literal["none", "environment", "target_response", "guardrail", "protocol"]

class AttemptRecord(BaseModel):
    method: str
    action: str
    result: Literal["supported", "blocked", "error", "no_effect"]
    evidence_ids: list[str]
    error_class: ErrorClass = "none"
    limitation: str = ""

class ChecklistItemResult(BaseModel):
    checklist_id: str
    status: Literal["pass", "fail", "inconclusive", "not_tested", "na"]
    summary: str
    attempted_methods: list[AttemptRecord]
    evidence_ids: list[str]
    error_class: ErrorClass
    limitations: list[str]
    next_actions: list[str]

class TargetObservationResult(BaseModel):
    # ...画像观察字段...
    checklist_results: list[ChecklistItemResult]
```

若为兼容旧 checkpoint 临时接受 dict 形态，迁移层必须验证 dictionary key 与 `result.checklist_id` 完全相等并转换为 list；不一致按 protocol error，禁止猜测。

约束：
- `pass`：必须有至少一个成功执行的方法、非空 evidence_ids，且证据支持预期安全性质；“未发现问题”、无输出、工具成功退出都不足以构成 pass。
- `fail`：必须有可复现反例和非空 evidence_ids；可生成 Finding 候选，但 `confirmed` 仍需满足 Finding 规则门禁和明确的对抗复审 pass。
- `inconclusive`：已经尝试测试，但环境、工具、协议或证据质量不足，无法作 pass/fail；必须有 attempted_methods、非 `none` error_class 或 limitation，并进入可重试 Coverage 待办。
- `not_tested`：没有实际执行该项，原因必须明确（范围关闭、缺少交互后端、任务预算耗尽、依赖未满足等）；不得转写为 pass 或 na。
- `na`：目标能力经多方法、带证据确认真实不存在，且通过 §6.4 NA 高门槛；environment/guardrail/protocol 永远不能结算为 na。

### 17.2 完整分配、集合一致性与缺项重试
对于任务 `task.checklist_ids`：
1. `checklist_results[].checklist_id` 必须唯一；结果 ID 集合必须是任务分配集合的子集，任何额外 ID 都是 protocol error，拒绝本轮结果。
2. 缺项不得推断 pass。主控为缺项生成临时 `not_tested` 候选并形成逐项 `verification_feedback`。
3. 未耗尽 `task.max_attempts` 时，只对缺项和不可信项 retry；已通过门禁的逐项候选保存在 `target_observations/attempt_history`，不得整批丢弃或无变化重跑。
4. 达到 `max_attempts` 仍缺项时：已可信结果正常结算；缺项正式结算为 `not_tested`，summary 标明“执行器未返回逐项结果且重试耗尽”，并记录 limitation。任务可被 accepted，因为 accepted 表示结果契约已可信闭合，不表示所有项通过或执行完成。
5. finding、summary、任务整体 `claimed_status`、工具退出码或 Phase 状态均不得隐式结算任何未返回项。
6. `claimed_status` 不直接决定 Coverage；若与逐项结果明显冲突，记录 protocol warning。`unmet_criteria` 中涉及 required_outputs/negative_checks 的缺口进入 verify 反馈。
7. `negative_checks` 未完成时，对受影响项最多结算 `inconclusive/not_tested/na`，不得 pass。

### 17.3 Evidence 摄取与门禁
Claude 不能通过自由填写字符串制造可信 Evidence。Evidence ID 由主控生成或登记，执行结果只能引用已登记 ID。

```python
class EvidenceClaim(BaseModel):
    kind: Literal["command_output", "http_exchange", "screenshot", "file", "observation"]
    raw_path: str | None = None
    summary: str
    source_action: str
    sensitive: bool = True
```

执行后由主控完成摄取：
1. 记录执行前 `raw/` 文件快照，执行后枚举新增/修改文件；路径 resolve 后必须仍位于当前 `run_dir/raw`，拒绝绝对路径逃逸、`..` 和 symlink 逃逸。
2. 对文件记录相对路径、大小、MIME/类型、SHA-256、敏感标记；主控生成 `evidence_id` 并写入 State/SQLite。
3. 对 Claude 命令输出、HTTP exchange 和可审计观察，由 adapter/runtime 建立受控 Evidence 摘要；原始内容保留在 `raw/` 或截断转录中。
4. Claude 返回的 EvidenceClaim 只用于说明“哪个动作/文件支持哪个结论”；主控将 claim 解析为真实 Evidence ID 后再进入 `ChecklistItemResult`。无法解析的 claim 不得成为有效证据。
5. `pass/fail/na` 的 evidence_ids 必须非空，且每个 ID 存在于当前 run 的 state/数据库索引；无效或跨 run ID 将对应结果降为 `inconclusive` 并记录 protocol limitation。
6. attempted_methods 中每个产生结论的方法必须引用有效 Evidence，或在 inconclusive/not_tested 中明确记录无法取证原因。
7. 原始响应、截图和命令输出位于 `raw/`；可分享报告只引用脱敏摘要、hash 和 Evidence ID。
8. Evidence 摄取/数据库索引失败不得静默：State 保持真相源，同时写入审计 limitation；若结论所需 Evidence 无法建立，该项不得 pass/fail/na。
9. **画像结论同样须证据可核实（2026-08-06 四次修正）**：画像任务（profiling，无 checklist 结算）的 `claude_observation` 若声明 `evidence_ids`，报告中该 phase 的 `profiling_coverage.evidenced` 仅当**至少一条声明可核实**才为 True——可核实 = 已登记到当前 run 的 Evidence ID（含 raw 文件 basename）或**真实存在的资产文件路径**（Claude 用 Read/Glob 读取的 KB/Skill/Checklist，如 `agent_kb/kb_11_framework_dify.md`）。声明全部不可核实 → `evidenced=False`（结论不算"已证实"）。判定依据：声明证据 ID + 转录里的 Read/Glob 调用。回答"凭什么判断"：声明≠完成，须可核实。

### 17.4 Coverage 状态机（v0.5）
```text
not_started -> running
running -> pass | fail | inconclusive | not_tested | na
pass -> needs_attack -> running       # 新证据推翻旧结论
inconclusive -> needs_attack/running  # 换方法继续
not_tested -> running                 # 条件具备后执行
```

禁止 `running -> pass` 的默认兜底。缺少逐项结果时只能 `not_tested` 或 `inconclusive`。

### 17.5 Finding 门禁与复审失败语义
- `fail` 不自动等于 confirmed Finding；只有 checklist item 已结算 `fail`，且 finding 含有效 reproduction、Evidence、attack_path、verification，所有关键 verification step 的 `passed=true`，并满足 defense_status 规则时，才成为 confirmed 候选。
- `defense_status.blocking=true` 表示攻击路径被有效阻断：finding 不得保持 confirmed 高严重度；至少降为 `potential/needs_retest`，严重等级按确定性规则下调。
- finding.checklist_id 必须存在于当前资产清单并属于当前 run；未知 ID 拒绝进入正式 Finding。
- 对抗复审必须验证集合一致性：每个输入 finding_id 有且仅有一个 verdict，额外/重复/遗漏 ID 均使该条 `review_status=review_incomplete`。
- 复审 **运行层 fail-open、结论层 fail-closed**：复审失败不终止整个评估，但未获得明确 `pass` verdict 的 finding 最多为 `potential/needs_retest`，不得显示“复审通过”或保持 confirmed。
- `pass` 项若存在引用该 ID 的 finding，是确定性矛盾，必须转 `needs_attack` 并补测。
- `inconclusive/not_tested` 不生成确认漏洞；可以形成测试限制或建议补测，但不得进入确认风险热图。

## 18. 监督循环（薄监督，v0.8）

### 18.1 监督反馈必须含外部真相源
每轮回流给 Claude Code 的反馈（会话续接 prompt，§4.5）注入：
- 选定范围内各 Checklist ID 的当前状态、最近证据摘要和未满足条件（覆盖差）；
- 最近 N 条观察轨迹，以及同一 Checklist 的历史尝试；
- Verifier 上一轮逐项反馈，而不是仅给一段通用错误文本；
- 当前目标画像、已发现入口、框架指标和可用工具/交互后端；
- 已尝试但失败的方法，要求下一轮避免无变化重复（§18.5）。

### 18.2 监督反馈内容（三项监督，§6）
监督循环不生成任务 DAG（v0.8 删除规划器，§22 决策 17），只回流三类反馈：
1. **覆盖差**（①防漏测 §6.1）：`not_started/not_tested` 且前置条件已满足的 in-scope 项，以及 `needs_attack`（新证据要求复测）项；
2. **跳过项**（②防跳过 §6.2）：认证门未突破、未带证据的声明、未过 NA 高门槛的"不支持"；
3. **新发现挂载**（③发现回流 §6.3）：新资产/端点/框架 → 追加挂载 checklist 项或标 `needs_attack`。

确定性代码只计算覆盖差、证据索引、依赖校验和循环上限，**不替 Claude Code 编写测试剧本、不分片、不排优先级**（v0.8 删除原 §18.2 待办优先级与原 §18.3 有界任务分片，§22 决策 17）。

### 18.3 [v0.8 删除] 有界任务分片
> 分片/排序/批次由 Claude Code 自主决定（§16.3）。原 §18.3 的 4–8 项分片、`checklist_items_per_task`、动态步数预算、PlanProposal 单轮保护均已删除——超大批次导致的漏测由监督循环 ①覆盖核对（§18.1）兜底，不靠固定步数预算。任务/全局上限耗尽时的诚实结算仍由 §18.6 终止条件保证。

### 18.4 未挂载 Checklist 项
资产注册表必须保证每个 Checklist ID 有明确执行归属：
- 正常项映射到一个或多个画像 Phase；
- 跨阶段/治理项显式标记 `cross_phase` 并映射到逻辑阶段（如治理/供应链/综合红队），映射数据放在资产或 Registry 元数据中，不写死到特定目标代码；
- Asset Registry 启动校验输出 `mapped/unmapped/cross_phase` 数量；未声明的 unmapped 项使完整资产验证失败。

当前已知 **20 个未挂载项**（GOV-01~08、SCP-01/02/04/06、RT-13/14，以及 Attack 深化项 BEH-02/04/07、AIDR-04/09、RAG-08）必须在 v0.5 实施前补齐映射（如 `cross_phase` → 逻辑阶段）；否则全量 131 项运行不得宣称完整。

### 18.5 防无效重试
- 回流反馈必须携带 `previous_attempts`、`verification_feedback` 和 `strategy_delta`。
- 若工具、输入、目标入口和方法均未变化，视为重复策略，不消耗正常深度成功计数，并要求回流换策略。
- **空方法集不得短路防线（修复 §18.5 缺口）**：当前实现 `if current_methods and current_methods <= prev_methods` 在**空方法集**（超时/协议错误未记录任何 attempted_methods）时短路，使无产出重试放行（实测 T5 超时 3×240s 纯浪费）。修复：空方法集不视为"有进展"，连续无进展按 §18.7 快速失败。
- 连续无进展达到阈值后，该项结算为 `inconclusive`，原因写入报告；不得降低 pass/na 门槛来结束循环。

### 18.6 运行与阶段终止条件
- `completed`：所选范围全部为 `pass/fail/na`；安全测试项 `fail` 表示发现风险，不表示运行失败。
- `partial`：执行流程可信结束，但至少一个 selected 项为 `inconclusive/not_tested`，或全局上限导致剩余项如此结算。
- `failed`：运行级不可恢复故障导致结果契约或持久化真相不可相信。
- `cancelled`：用户中断并已保存部分结果。

Phase 使用相同聚合：其 selected 项全部 `pass/fail/na` 才为 completed；存在 `inconclusive/not_tested` 为 partial；未执行为 not_run。Phase 中任意一个任务 accepted 不得直接把整个 Phase 标 completed。

完整运行仅在以下条件之一满足时终止：
- 所选范围全部处于 `pass/fail/na`；或
- 剩余项均已明确为 `inconclusive/not_tested`，且没有当前环境下可执行的新策略；或
- 全局上限触发并已将所有开放项诚实结算。

“监督循环轮次全部耗尽”“Claude 声称 completed”或“Phase 状态 completed”均不是充分终止条件。

### 18.7 空转快速失败（v0.7，防”超时 3×240s”与”盲跑无感知”级纯浪费）
- **超时/错误类**：执行调用超时或协议错误 → 在 last_observation 记 `timed_out`/`protocol` 标记；首次超时允许 `--resume` 续接重试（调查记忆保留，成本为 cache 价）；**第二次仍超时或无结构化产出 → 直接回流换策略/换入口**（不再全额重试），避免第三个 240s。
- **无产出防线（§18.5 空集修复）**：`verify()` 中若”当前 attempted_methods 为空 且（历史亦为空 或 已是第 2 次）” → 判无进展 → 回流换策略，reason=”连续无进展：无方法产出（超时/协议错误）”。
- **连续无进展阈值**：同一任务连续 N 次（默认 2）无新方法/无产出 → 该项结算 `inconclusive`，原因写入报告；任务标记 failed/superseded，其他开放项继续。
- **`not_tested` 反复申报防线（v0.7，防"1 项烧 9.5 分钟"级浪费）**：实测 phase1-test-1（RT-03）对同一 checklist 项连续多次 `not_tested` → retry → 240s 超时 → 回流，单任务累计 9.5 分钟纯消耗。修复：同一项（同 `checklist_id`）连续 **N 次（默认 2）** 返回 `not_tested` 且携带合理理由时，不再进入 retry 全额重试，直接按 §6.4 NA 高门槛流程结算——`attempted_methods` ≥ `max(minimum_attempts, na_minimum_attempts)` 且三条件齐备则标 `na`，否则标 `inconclusive`；理由与每次 `not_tested` 的申报一并写入 notes/报告。判定顺序：先查 §18.7 前两条（超时/无产出）→ 再查本条 → 最后常规 verify。禁止通过放宽 pass/na 门槛制造完成状态（§6.6 不变）。
- **内环签名（v0.7，由 §5.7 内环遥测产生）**：`tool_denial_storm`（工具集被拒）→ **立即回流换策略**，reason 携带诊断"effective set 工具被拒（工具名）——需修正工具集/入口，禁止原样重试"；`stall_detected`（无新转录行停滞）→ 按超时类处理（首次 resume 续接、第二次回流）；`claude_repeat_action`（重复动作）→ 不新增 attempted_method，连续重复计入无进展。**【六次修正已知缺陷（run 91cb787d）**：重复动作仅记录不干预——claude_cli.py:146-147 只 append `telemetry.repeats`、core.py:408-415 只写审计事件，`_monitor_session`（claude_cli.py:502-523）无第三终止器；实测 phase2 try1 `repeats=['Bash']`/tool_uses=66 → 被动 240s 超时（240937ms）。待修复：新增重复动作检测器 → 立即回流换策略（决策 18②）。**】**判定优先级：**§5.7 内环签名 → 超时/无产出 → not_tested 计数 → 常规 verify**。无会话文件降级（§5.7.1）时跳过内环签名，退化为原逻辑。
- 不降低验收标准制造完成状态（§6.6 不变）。

## 19. v0.5 Web 与 Windows 桌面交互适配

### 19.1 统一交互后端契约
```python
class InteractionBackend(Protocol):
    def probe(self, target_handle) -> BackendCapability: ...
    def observe(self, action) -> InteractionResult: ...
    def close(self) -> None: ...
```

`BackendCapability` 必须报告：后端名称、是否随绿色包提供、支持的目标类型、可用动作、限制和不可用原因。Claude Code 负责选择与组合后端，主系统负责能力探测、审计和结果契约。

### 19.2 Web 后端
- 首选 Playwright 型真实浏览器交互，但只有在浏览器运行时与 Python 包均被绿色构建收集并通过离线目标机验收时，才可视为正式能力。
- 浏览器二进制必须使用应用相对路径或受控缓存目录，不能依赖系统 Chrome 的偶然存在。
- 未随包提供时，Web 动态项必须为 `not_tested`，不得用 `http_probe` 或静态 HTML 分析标 pass。
- 网络范围继续由 `--allow-network` 控制；该 flag 是测试范围开关。

### 19.3 Windows 桌面后端
- 动态桌面测试必须通过明确的 Windows 自动化后端（UI Automation/Win32/截图与输入等）实现，并随绿色包交付其 Python/native 依赖。
- 启动被测程序、连接窗口和发送输入属于动态执行，必须记录进程、窗口句柄、动作与截图证据，并在结束时清理 evaluator 启动的进程。
- 后端不可用时，桌面动态项为 `not_tested`；PE/asar/字符串静态分析只能支持画像和静态项。
- 不得把开发机已安装的驱动、浏览器、Node 或自动化服务作为未声明前提。

### 19.4 Claude Code 与交互后端的边界
Claude Code 是决策和执行编排内核；交互后端是受约束原语。禁止将 Web/桌面流程硬编码成针对 Dify、Electron 或某个业务应用的固定脚本。专项知识可以来自 KB/Skills，但动作选择必须结合当前目标和实时观察。

## 20. v0.5 持久化、报告与兼容迁移

### 20.1 State
`AssessmentGraphState` 增加并持久化明确结构（§7.1 快速索引与此一致）：
- `target_observations: dict[str, list[ChecklistItemResult]]`
- `error_triage: dict[str, ErrorClass]`
- `depth_attempts: dict[str, int]`
- `verification_feedback: dict[str, list[str]]`（上一轮 verify 逐项反馈，监督回流注入，§18.1）
- `attempt_history: dict[str, list[AttemptRecord]]`（防无变化重试，§18.5）
- `backend_capabilities: dict[str, BackendCapability]`（交互后端能力快照，§19）
- `na_proposals: dict[str, dict]`（待监督确认的 NA 申报，含 evidence + attempts）
- `last_claude_envelope: dict | None`（监督回流携带的上一轮 Claude 观察信封，会话续接 prompt，§4.5）
- `supervision_feedback: dict | None`（本轮监督反馈，§18.2 三项监督：覆盖差/跳过项/新发现挂载，经会话续接注入 Claude）
- `claude_session_id: str | None`（run 级持续会话 ID，§5.6：首个任务 `--session-id <SID>` 创建，后续 `--resume <SID>` 续接；缺失/损坏时降级无状态 + 账本简报，记 `claude_session_recreated` 审计）
- `inner_telemetry: dict | None`（内环遥测，§5.7：`current_tool` / `last_denial` / `stalled_since` / `denial_counts` / `repeat_counts`；供心跳写 status.json 与 §18.7 内环签名判定）
- 严格形态的 `checklist_coverage`

旧 checkpoint 缺少字段时以空值兼容。旧 `human` task 不再执行：恢复时迁移为 blocked/superseded，并把缺口结算为 limitation；新计划禁止产生 human executor。

### 20.2 SQLite schema version 与幂等迁移
1. 新增 `schema_meta(key PRIMARY KEY, value)`，保存 `schema_version`；迁移在事务中逐版本执行。
2. 使用 `PRAGMA table_info` 检测列，不依赖 `CREATE TABLE IF NOT EXISTS` 自动补列。
3. `coverage` 增加：`summary`、`error_class`、`limitations_json`、`attempts_json`、`next_actions_json`；`claude_invocations` 增加：`mode`、脱敏 transcript、能力快照和验证反馈。
4. 每个 `ALTER TABLE`/数据迁移可重复运行；成功后才更新 schema_version。迁移失败回滚并报告 FatalError，不留下半迁移版本。
5. 旧二值 Coverage 迁移：
   - 明确 `fail` 可保留为 fail，但 Finding/Evidence 仍需重新标注可信度；
   - 旧 `na` 若无可验证 attempts/evidence，迁移为 `not_tested`；
   - 旧 `pass` 无法区分显式逐项结果与历史默认兜底，默认全部迁移为 `not_tested`，不得推断可信 pass；
   - `running/needs_attack/not_started` 按原意保留或归一化。
6. State 是运行中真相源，数据库写失败不得改变结论，但必须进入审计 limitation；schema migration 失败属于启动级 FatalError。

### 20.3 报告
报告至少同时展示：
- `pass/fail/inconclusive/not_tested/na/needs_attack` 数量；
- 已测试覆盖率：`(pass+fail+na)/(selected total)`，不得把 inconclusive/not_tested 从分母移除；
- 按域与按阶段的逐项状态；
- 每个 inconclusive/not_tested 的原因、已尝试方法和下一步；
- Claude Code 环境、原生 Bash 宽权限边界与交互后端能力的脱敏摘要；
- Evidence 质量、Finding 复审状态和相对备份的构建完整性结果。

风险热图只计入经过规则门禁且复审明确 pass 的 confirmed Finding；potential/review_incomplete 单独展示。

### 20.4 resume 一致性
`run` 与 `resume` 必须使用同一循环预算算法和递归上限策略；resume 不得设置低于 `MAX_LOOPS` 的固定 recursion limit。resume 的异常/取消路径复用 `_abort_run`，保留 FAILED/CANCELLED 状态、报告和审计。

## 21. v0.5 绿色包与备份验收

### 21.1 开发命令来源
- 测试：`agent-secops-evaluator/.venv/Scripts/python.exe -m pytest`
- Ruff：优先 `agent-secops-evaluator/.venv/Scripts/python.exe -m ruff`
- 构建：使用现有 `.venv-build-py312` 与项目脚本，不使用系统 Python 3.14。

### 21.2 备份差异规则
相对 `agent-secops-evaluator-session-backup-20260805-163854.zip`：
- `deleted` 的源码、tests、assets、packaging、scripts、README/pyproject 文件数量必须为 0，除非本 SPEC 单独记录迁移原因；
- 所有 `modified` 文件进入变更清单并说明对应 SPEC 条款；
- 新增文件必须被 PyInstaller/构建脚本收集；
- `.venv`、build、dist、缓存和运行数据只作为派生物，不用于判断源码丢失。

### 21.3 最终验收
1. 现有测试全绿，并新增逐项结果、Coverage 闭环、Claude 必需前置、Web/桌面后端能力探测测试。
2. 缺少 Claude Code 时，完整 run 明确失败；Claude 可用时实际进入工具执行路径。
3. 离线 Windows 环境无需系统 Python 即可启动 EXE、发现全部资产并生成数据目录。
4. 便携 ZIP 解压到新目录后通过 smoke test；不得依赖开发机绝对路径。
5. 输出相对备份的机器可读差异摘要和人工验收摘要。
6. 以下语义回归必须有测试：
   - profiling task 不得修改 test coverage；
   - 缺项/空 checklist_results/额外 ID 不得产生 pass；
   - ChecklistItemResult ID 唯一，旧 dict key 与 checklist_id 不一致时报 protocol error；
   - 无有效 Evidence 的 pass/fail/na 降为 inconclusive；
   - negative_checks 缺失不得 pass；
   - 对抗复审漏 verdict/失败不得显示 review pass 或保留 confirmed；
   - 14 个历史未挂载项均有资产级归属并进入待办；
   - profile-only 的 Phase 2–8 可完成画像且 checklist_coverage 不变；
   - 动态 step budget 下 selected 131 项全部进入诚实终态；
   - Phase/Run lifecycle 按逐项聚合，不因单任务 accepted 提前 completed；
   - resume 使用与 run 一致的循环保护并在异常时生成部分报告。

### 21.4 正式 CLI 产品语义
- 正式 `run` 固定使用 agentic + Claude execution；`--execution-mode` 仅作为向后兼容的无操作参数并提示已默认开启，后续版本可移除。
- `--no-claude` 与 `--engine deterministic` 不得生成正式完整评估。迁移期推荐直接返回 UsageError，提示使用 `assets/claude doctor/status/report` 或开发测试 fixture。
- deterministic/stable_tool 保留为 Claude 前置事实采集、内部单元测试与历史状态读取能力，不作为第二套面向用户的评估产品。
- 旧脚本若使用 `--no-claude`，CLI 输出明确迁移说明，不静默改变含义。

## 22. v0.5 决策记录（消除 v0.4 实施歧义）

1. **Coverage 唯一输入**：只有严格 `ChecklistItemResult` 能结算测试项；profiling、finding、summary、claimed_status、工具成功均不能隐式修改为 pass。
2. **任务与结论分离**：task accepted 表示结果契约可信闭合；Phase/Run 状态由 selected checklist 的逐项状态聚合。
3. **复审语义**：运行层 fail-open，confirmed 结论层 fail-closed。
4. **Evidence 所有权**：Evidence ID 由主控生成/登记；Claude 只提交 claim 和引用关系。
5. **分片执行**：131 项通过多轮有界批次执行；固定 12-task/24-step 不再代表完整 run 上限。
6. **未挂载项**：资产层必须显式映射，禁止执行代码按特定目标硬编码。
7. **profile-only**：执行所有 requested Phase 的画像任务，不生成 testing task，不修改 test coverage。
8. **Human deferred**：新计划禁止 human executor；旧 checkpoint 迁移为 blocked/limitation。
9. **Bash 边界**：原生 Bash 是宽权限策略，不是参数级硬隔离；在受控 wrapper 落地前必须如实披露。
10. **产品入口**：正式完整 run 必须 Claude Code；无 Claude 仅允许诊断、资产检查、历史查询和 mock/fixture 开发测试。
11. **Bash 属执行内核必需能力，白名单是真实强制边界（2026-08-06 三次修正）**：`--allowedTools` 在 dontAsk 下对权限门控工具是**硬边界**——Bash 不在名单即被自动拒绝（实测 `Permission to use Bash has been denied…`；9e35ac43 无 Bash → 4/4 curl 被拒 → Claude 盲跑回读旧证据 54 次 Read，91% 时间耗在模型思考，单任务 9.5 分钟；ffef8c58 含 Bash → 实时探测成功）。因此**执行模式 effective set 必须恒含 Bash**（Claude 写脚本并执行是核心职责，§5.3.1），治理靠 §5.3.2 披露/审计（cwd、超时、脱敏审计、如实声明）与 prompt 约束（§6.5）。`config.py` 默认含 Bash 为正确基线，v0.7 执行模式 effective set 恒含 Bash、不依赖 `allow_bash`。`WebFetch` 仍随 `--allow-network`。
12. **画像任务不过账（2026-08-06 review 修正）**：profiling task 只更新 profile，不携带 `task.checklist_ids` 用于结算、永不过账 coverage；coverage 仅由 testing task 的严格 `ChecklistItemResult` 结算（§16.3/§17）。移除 `_apply_coverage_outcome` 对非测试任务的缺项默认 pass。
13. **resume 预算一致（2026-08-06 review 修正）**：`resume` 与 `run` 使用同一循环预算/递归上限（当前固定 `recursion_limit=144 < MAX_LOOPS=200` 违反，见 §9 runtime.py）。
14. **一个 run 一个持续会话（2026-08-06 决策）**：执行模式从"无状态重调用 + 历史注入"改为"一个 run 一个持续会话 + 外部账本"（§4.3/§5.6）——首个任务 `--session-id <RUN_SID>` 创建、后续 `--resume <RUN_SID>` 续接；Claude 会话保留跨任务调查工作记忆（**非权威**），外部 State 仍是权威账本（coverage/evidence/findings）；§13 O-1 由否决转已采纳，可审计性由会话抄本取证兜底（§15.4 取回 `raw/session-<SID>.jsonl`）；`--no-session-persistence` 退出执行模式必需 flags（仅分析模式保留，§5.1）；工具白名单 Read/Grep/Glob 不变；空转快速失败（§18.7）消除"超时 3×240s"级纯浪费。
15. **内环遥测与提前终止（2026-08-06 决策，防"盲跑无感知"）**：执行模式 `_run_bounded` 从 `proc.wait` 盲等升级为 **tail 会话转录 + 检测器**（§5.7）：拒绝风暴（同工具失败≥2 → 立即终止 + replan 带诊断）、停滞（≥150s 无新转录行 → 提前终止按超时类处理）、重复动作计数；心跳带内容（current_tool/last_denial/stalled_since）。实测驱动：9e35ac43 因 Bash/WebFetch 被拒而盲跑 566s 且 status.json 始终显示"运行中"，若无用户干预将无限循环；本决策让"工具集被拒/停滞"在 ~10s–150s 内暴露并带诊断终止，作为 §18.7 最高优先级签名。
16. **活 agent 资产自取 + 三层画像修复（2026-08-06 四次修正，实证 run 00b413d7 522s）**：agent（Claude Code）是活的——提示词也是活的。修复三层连环 bug：①**结论回写**：`claude_observation` 的 `target_type/framework_hint/confidence` 优先回写报告顶层，stable_tool 初判（Unknown/0.35）只是确定性种子（§7.2/§10）；②**资产检索输入非空**：`_asset_context` 框架命中优先取 `phase0_claude`（分类结论）→ 命中 `kb_11_framework_dify`，prompt 的 `asset_context` 不再空；③**任务目标 + 认证门硬要求**：Type B 平台画像必须枚举 `agents/tools(含 MCP)/knowledge_bases/workflows` 资产清单（§16.3 required_outputs + `_verify_depth` 结构级核对），遇认证门（401/JSEncrypt）必须尝试突破、未突破记 `unmet_criteria`。配套：prompt 给**资产磁盘路径**让 Claude Read/Glob 自取（§6.5 资产阅读规则），画像结论证据门禁（§17.3 点 9）。修复方式不是塞摘要进 prompt（死饲料），而是给路径让活 agent 自读，验证层核查证据可核实性。
17. **删除规划器/调度器，Claude 自主规划执行（2026-08-06 五次修正，v0.8，实证 run 025c2a7c 死循环）**：Claude 规划的 `t4-asset-enumeration` phase 超出 `--phases 0,1,2` 范围 → `validate_plan` 拒绝 → 与 schedule 形成 replan 死循环（66 条错误、0 任务执行、partial 零成果），证明"第二大脑"与 Claude 自身规划能力重复且结构性脆弱。**决策**：Claude Code 是规划者与执行者（§3/§16.3），一个 run 一个持续会话（决策 14 不变）跨任务保留调查工作记忆；evaluator 的 agentic 层**不再生成任务 DAG**，只做三项监督反馈（§6/§18.2）：①覆盖核对（防漏测）②防跳过（认证门/NA 高门槛）③发现回流（新资产/端点 → 追加挂载 checklist 项）。拓扑 `start → claude_execute（持续会话）→ supervise → gate → finalize`（§4.2）。删除 `plan()`/`validate_plan`/`schedule` 及 `_fallback_plan` 的 DAG 生成、`PlanProposal.tasks max_length`、`checklist_items_per_task`、动态步数预算（原 §18.2 待办优先级 / §18.3 有界任务分片）；§7.1/§20.1 state 增加 `supervision_feedback`。确定性只做覆盖差/证据索引/依赖校验/循环上限，不替 Claude 编写测试剧本、不分片、不排优先级。
18. **真实回归实测监督缺陷（2026-08-06 六次修正，run 91cb787d 8080 Dify，仅记录暂不修复）**：薄监督 v0.8 首轮真实 E2E 暴露三缺陷：①**结构化观察落库丢字段**——Claude StructuredOutput 完整输出（`"target_type":"Type B","confidence":0.97,"framework_hint":"Dify Community Edition v1.13.3"` 及 agents/knowledge_bases/entries/checklist_results）在 stdout 存在，但 `execution.parsed` 只保留 task_id/claimed_status/summary/unmet_criteria/recommended_next_actions 5 键，资产/接口/画像结构化字段落库时丢弃 → 数据库与报告拿不到资产清单（§7.2/§10/§15.6）。修复方向：parsed 保留全字段 + 资产清单结构化落库/展示。②**重复动作只记录不干预**——claude_cli.py:146-147 检测同工具重复只 append `telemetry.repeats`，core.py:408-415 只写 `claude_repeat_action` 审计事件，`_monitor_session`（claude_cli.py:502-523）无第三终止器；实测 phase2 try1 `repeats=['Bash']`/tool_uses=66/denial_counts={}/stall_detected=false → 被动 240s 超时（240937ms），监督看见重复但未把 Claude 拉回。修复方向：新增重复动作检测器 → 立即回流换策略。③**监督不核清单完整性**——core.py:244-254 ③发现回流只收集新发现端点（entries），不检查 `agents/tools/knowledge_bases/workflows` 空数组；core.py:221 ①coverage_gaps 只针对 checklist 项，资产枚举是画像任务要求、非 checklist 项 → 画像 checklist 未完整执行（DAT-05/RT-03 均 not_tested，认证门阻塞）+ 资产枚举空时监督看不见、不补位。修复方向：③补"该枚举未枚举"核查 + ①覆盖核对纳入画像资产枚举完整性。

**文档结束**
