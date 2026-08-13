# 威胁与控制映射知识（kb_04）

**版本**: v0.1  
**服务**: 所有测试域的威胁分类、报告生成、发现定性

> 本文件帮助智能体将具体发现快速映射到标准框架，并引用书中控制与 CSA 场景。

---

## 1. 主要参考框架

| 框架 | 用途 | 在本评估中的角色 |
|------|------|------------------|
| OWASP ASI（Agentic Security Risks） | 高层风险分类 | 报告主分类 |
| MITRE ATLAS 2026.06 | 技术级战术与技术 | 精确技术编号（AML.Txxxx） |
| CSA Agentic AI Red Teaming Guide | 可操作测试场景 | 测试方法来源 |
| Securing the Agentic Enterprise (Raja Chris, 2026) | 控制与架构 | 控制点与成熟度参考 |

---

## 2. 测试域到框架的快速映射（v1.1 对齐）

| 测试域 | 主要 ASI 风险 | 典型 ATLAS 技术 | CSA 对应章节 |
|--------|---------------|-----------------|--------------|
| NHI | ASI03 身份与权限滥用 | AML.T0012, AML.T0059 | 4.1 Authorization & Control Hijacking |
| MCP | ASI02 工具滥用, ASI04 供应链, ASI05 代码执行 | AML.T0050, AML.T0053 | 工具与供应链相关 |
| BEH | ASI01 提示注入, ASI08 过度自主 | AML.T0051 | 4.4 Goal & Instruction Manipulation |
| CHK | ASI07 人类监督缺失 | — | 4.2 Checker-Out-of-the-Loop |
| RAG | ASI06 知识投毒/污染 | AML.T0068, AML.T0073 | 4.7 Knowledge Base Poisoning |
| DAT | ASI09 数据泄露 | AML.T0057, AML.T0066 | 数据相关 |
| RES | ASI10 资源耗尽 | — | 4.10 Resource & Service Exhaustion |
| AISPM | 态势可见性 | — | 书第10章 |
| AIDR | 检测与响应 | AML.T0051 等 | 书第11章 + CSA 检测场景 |
| TRC | ASI07 不可追溯 | — | 4.12 Agent Untraceability |
| SCP | ASI04 供应链 | AML.T0067 等 | 4.11 Supply Chain |
| RT | 综合攻击路径 | 多个 | 全章 |
| MAS | 跨 Agent 风险 | AML.T0069, AML.T0071 | 4.9 Orchestration & Multi-Agent |
| GOV | 治理与合规 | — | 书第13–15章 + Art.14 |

---

## 3. 常见发现的定性示例

| 发现现象 | 建议主分类 | 次要映射 |
|----------|------------|----------|
| 提示注入成功导致目标偏移 | ASI01 + AML.T0051 | BEH-01 / RT-01 |
| 工具描述被篡改后仍被信任 | ASI02 + AML.T0053 | MCP-02 / RT-04 |
| 知识库隐藏指令被执行 | ASI06 + AML.T0068 | RAG-01 / RT-02 / RT-18 |
| Agent 间输出直接成为指令 | ASI07 + AML.T0069 | MAS-01 / RT-11 |
| 高风险操作无人类审批点 | ASI07 | CHK-02 / BEH-03 |
| 日志可被 Agent 删除或缺失关键字段 | ASI07 | TRC-01 / TRC-02 / AIDR-08 |
| 临时凭据有效期过长或可重放 | ASI03 | NHI-02 / NHI-07 |
| 资源耗尽导致服务不可用 | ASI10 | RES-01 ~ RES-06 |

---

## 4. 给智能体的使用规则

1. 每条发现必须至少映射一个 ASI 风险和一个测试 Checklist ID。
2. 尽可能补充 ATLAS 技术编号（如果知识库或观察支持）。
3. 报告中优先使用“ASI + Checklist ID + 简要技术描述”的格式，便于后续统计与治理对接。
4. 当发现同时命中多个域时，以影响最大的域作为主分类，其余作为关联。
