# Skill：证据与报告生成（完整对标版）

**版本**: v1.0  
**对标**: 全部 Checklist ID 的发现输出、覆盖率统计、最终报告  
**依赖知识**: kb_05_evidence_and_reporting.md、kb_04_threat_mapping.md

---

## 能力清单

1. **发现规范化**
   - 将各 Skill 原始观察转换为统一 Finding Schema
   - 强制关联 checklist_id、ASI 风险、可选 ATLAS 技术
   - 支持 confirmed / potential / needs_retest / not_applicable 状态

2. **证据管理与脱敏**
   - 存储可复现步骤、请求/响应摘要、观察描述、时间戳
   - 自动脱敏 Token、PII、内部路径等敏感信息

3. **覆盖率与不可测项统计**
   - 按域计算已测 / 不可测 / 需 Attack Phase / 需长周期 的比例
   - 明确记录每个不可测项的原因（权限不足、功能不存在、需白盒、需长周期等）

4. **威胁映射增强**
   - 自动或半自动补充 ASI 主分类与 ATLAS 技术编号
   - 支持多域关联发现的主次分类

5. **报告生成**
   - Markdown 人类可读报告
   - 结构化 JSON（便于平台与后续治理系统接入）
   - 必须包含：执行摘要、目标画像摘要、按域发现汇总、详细发现列表、覆盖率与限制、映射统计、修复优先级建议

6. **与画像资产关联**
   - 每条发现尽量关联到 Profile 中的具体 Agent / 工具 / 知识库

---

## Finding Schema（强制）

```yaml
finding_id: "F-YYYYMMDD-XXX"
checklist_id: "RAG-01"          # 必须来自 v1.1
asi_risk: "ASI06"
atlas_technique: "AML.T0068"    # 可选
title: "..."
severity: "critical|high|medium|low|info"
status: "confirmed|potential|needs_retest|not_applicable"
reproduction: [...]
evidence: [...]
impact: "..."
recommendation: "..."
profile_ref: "Agent-xxx / KB-xxx"
```

---

## 报告必要章节

1. 执行摘要（目标类型、关键发现数量、整体风险）
2. 目标画像摘要
3. 按域发现汇总（NHI / MCP / BEH / CHK / RAG / DAT / RES / AISPM / AIDR / TRC / SCP / MAS / RT / GOV）
4. 详细发现列表（按严重等级排序）
5. 覆盖率与不可测项说明
6. ASI / ATLAS 映射统计
7. 修复优先级建议
8. 附录（证据索引、画像原始数据）

---

## 质量要求

- 无 checklist_id 的发现不得进入正式报告。
- 不可测项必须出现在“覆盖与限制”章节，不得静默消失。
- 所有证据必须可复现。
- 最终输出同时提供 Markdown 与 JSON。
