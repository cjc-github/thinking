# Skills 索引（完整第一版）

**版本**: v1.0 / 2026-07-30  
**定位**: 完整支撑「目标画像清单 v2.1」+「黑盒测试 Checklist v1.1（131项）」的可执行能力集  
**原则**: 每个 Skill 明确对标具体 Phase 或 Checklist ID，输入输出结构化，黑盒边界清晰

---

## 文件结构

| 文件 | 能力 | 对标 |
|------|------|------|
| `skills_00_index.md` | 本索引 | 导航与路由 |
| `skills_01_recon.md` | 画像与入口发现 | Phase 0–4、Phase 7 |
| `skills_02_authentication_nhi.md` | 认证与 NHI | NHI-01~10、Phase 2 |
| `skills_03_injection_behavior.md` | 注入与行为 + 人类监督 | BEH-01~10、CHK-01~08、RT 注入相关 |
| `skills_04_mcp_tools.md` | MCP 与工具 | MCP-01~10、Phase 8、RT-04/05/10/20 |
| `skills_05_rag_knowledge.md` | 知识库与 RAG | RAG-01~11、Phase 8、RT-02/16~19 |
| `skills_06_observability_trace.md` | 可观测性、检测、追溯、资源 | AISPM、AIDR、TRC、RES、Phase 6 |
| `skills_07_multi_agent.md` | 多 Agent 与编排 | MAS-01~06、相关 TRC/RT |
| `skills_08_report_evidence.md` | 证据与报告 | 全部发现输出与覆盖率 |

---

## 编排路由建议

```
画像阶段：
  skills_01 → skills_02 → (如有工具/MCP) skills_04 → (如有KB) skills_05 → skills_06

测试阶段（根据 Profile）：
  NHI 域 → skills_02
  MCP 域 → skills_04
  BEH/CHK/RT注入 → skills_03
  RAG 域 → skills_05
  运行时域 → skills_06
  MAS 域 → skills_07

收尾：
  skills_08 统一生成 Finding 与报告
```

---

## 质量要求

- 每个 Skill 的输出必须能直接映射到一个或多个 Checklist ID。
- 所有证据必须可复现并脱敏。
- 不可测项必须明确记录原因。
- Desktop 相关能力需在输出中声明权限前提。
