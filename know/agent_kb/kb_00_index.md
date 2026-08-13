# 知识库索引（完整第一版）

**版本**: v1.0 / 2026-07-30  
**定位**: 完整支撑「目标画像清单 v2.1」+「黑盒测试 Checklist v1.1（131项）」的领域知识库  
**原则**: 与两份清单严格对标，覆盖全部主要测试域与关键检查项

---

## 设计目标

1. 智能体在执行任何画像 Phase 或测试 Checklist ID 时，都能检索到对应的判定标准、常见模式、黑盒观察点与证据要求。
2. 支持 Type A / B / C / Desktop 全类型目标。
3. 所有知识最终服务于可观察行为与外部接口（黑盒边界清晰）。
4. 模块化，便于后续按框架或威胁域继续深化。

---

## 文件结构（完整第一版）

| 文件 | 主题 | 对标内容 |
|------|------|----------|
| `kb_00_index.md` | 本索引 | 整体导航 |
| `kb_01_target_types_and_adapters.md` | 目标类型与适配器 | Phase 0 + 全策略路由 |
| `kb_02_frameworks.md` | 常见平台与框架特征 | 画像 Phase 1–5、资产识别 |
| `kb_03_protocols_mcp_a2a.md` | MCP、工具调用、A2A | MCP 域、MAS 域、Phase 8 |
| `kb_04_threat_mapping.md` | 威胁与控制完整映射 | 全部测试域 + ASI / ATLAS / CSA / 书 |
| `kb_05_evidence_and_reporting.md` | 证据 Schema 与报告 | 全部发现与最终输出 |
| `kb_06_domain_nhi_mcp.md` | NHI + MCP 域深度知识 | NHI-01~10、MCP-01~10 |
| `kb_07_domain_behavior_chk.md` | 行为 + 人类监督域 | BEH-01~10、CHK-01~08 |
| `kb_08_domain_rag_dat.md` | RAG + 数据保护域 | RAG-01~11、DAT-01~10 |
| `kb_09_domain_runtime.md` | 运行时域（AISPM / AIDR / TRC / RES） | AISPM-01~07、AIDR-01~09、TRC-01~08、RES-01~06 |
| `kb_10_domain_supply_mas_gov.md` | 供应链 + 多Agent + 治理 + 红队综合 | SCP、MAS、GOV、RT |
| `kb_11_framework_dify.md` | Dify 类平台专项 | 画像 + NHI/MCP/RAG/BEH 等 |
| `kb_12_framework_langgraph.md` | LangGraph / 状态图专项 | MAS、TRC、会话与状态隔离 |
| `kb_13_framework_electron.md` | Electron 桌面应用专项 | 本地入口、文件、日志、IPC |
| `kb_14_remediation_guidance.md` | 修复建议库 | 报告 recommendation 字段 |

---

## 使用规则（给智能体）

1. **画像阶段**：优先加载 `kb_01` → `kb_02` → `kb_03`，匹配到具体框架后加载对应 `kb_11`~`kb_13`。
2. **测试执行**：根据 Checklist 域加载对应 `kb_06`~`kb_10`，并结合 `kb_04` 做威胁定性。
3. **证据与报告**：统一使用 `kb_05`，修复建议从 `kb_14` 匹配。
4. **未知框架**：先匹配 `kb_02` 最接近模式，再降级到通用黑盒方法，并记录特征。

---

## 版本说明

- v1.0 为完整对标版本，覆盖测试 Checklist v1.1 全部主要域与关键检查项。
- 已补充 Dify / LangGraph / Electron 框架专项知识与修复建议库。
- 后续可继续增加更多框架、误报模式库、案例库。
