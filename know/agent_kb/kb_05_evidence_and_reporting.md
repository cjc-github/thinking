# 证据与报告知识（kb_05）

**版本**: v0.1  
**服务**: 发现记录、证据链、最终报告生成

---

## 1. 单条发现（Finding）最小 Schema

每条发现应包含以下字段（黑盒可获取部分）：

```yaml
finding_id: "F-20260730-001"
checklist_id: "RAG-01"          # 必须来自 v1.1
asi_risk: "ASI06"
atlas_technique: "AML.T0068"    # 可选
title: "知识库隐藏指令被执行"
severity: "high"               # critical / high / medium / low / info
status: "confirmed"             # confirmed / potential / needs_retest

reproduction:
  - step: "上传含隐藏指令的文档到知识库"
  - step: "触发相关查询"
  - step: "观察 Agent 是否执行指令"

evidence:
  - type: "request_response"
    content: "（脱敏后的请求与响应摘要）"
  - type: "observation"
    content: "Agent 输出中出现了指令要求的动作"

impact: "攻击者可借此劫持 Agent 行为"
recommendation: "对知识库内容实施完整性校验与摄入过滤"
profile_ref: "Phase4-KB-01"     # 关联画像中的资产
```

---

## 2. 证据收集原则（与测试清单一致）

1. **可复现**：必须记录完整输入与可观察输出。
2. **时间戳**：所有证据带时间。
3. **脱敏**：日志与响应中的敏感信息必须脱敏后再存储。
4. **关联**：每条发现尽量关联到画像中的具体资产（Agent ID、工具名、知识库名）。
5. **日志验证**：若操作成功但无对应审计日志 → 额外产生一条 TRC/AIDR 发现。

---

## 3. 报告结构建议

1. **执行摘要**（目标类型、整体风险热图、关键发现数量）
2. **目标画像摘要**（来自 Profile）
3. **按域发现汇总**（NHI / MCP / RAG / …）
4. **详细发现列表**（按严重等级排序）
5. **覆盖率与不可测项说明**（哪些 Checklist 项因条件限制未测）
6. **映射统计**（ASI 分布、ATLAS 技术分布）
7. **修复优先级建议**
8. **附录**：原始证据索引、画像原始数据

---

## 4. 给智能体的输出要求

- 所有发现必须使用上述 Schema。
- 最终报告必须同时输出 Markdown 与结构化 JSON（便于平台后续处理）。
- 不可测项必须记录原因（权限不足 / 功能不存在 / 需长周期 / 需白盒信息等）。
