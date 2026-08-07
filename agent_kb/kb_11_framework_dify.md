# 框架专项知识：Dify 类平台

**版本**: v1.0  
**适用**: 目标画像识别为 Dify 或高度相似的 Agent 平台（Type B 为主）  
**对标**: 画像 Phase 1–6、NHI / MCP / RAG / BEH / AIDR 等域

---

## 1. 识别特征

- 路径常见：`/console/api`、`/v1`、`/apps`、`/workflows`、`/datasets`
- 认证：JWT + 常伴随 CSRF Token
- 资产概念：App / Agent、Knowledge（数据集）、Tool、Workflow、Model Provider
- 前端常有明显的“工作室”或“工作流”界面特征
- 响应或错误信息中可能出现 `dify`、`console`、`app_id` 等关键词

---

## 2. 画像阶段重点动作

| Phase | 关键动作 | 产出 |
|-------|----------|------|
| Phase 1 | 枚举 `/console/api` 下接口，抓取前端 JS 中的 API 定义 | 管理端入口清单 |
| Phase 2 | 登录后获取 JWT，分析有效期与权限范围；尝试获取 App API Key | Token 与 Key 样本 |
| Phase 4 | 枚举所有 App、Knowledge、Tool、Workflow；记录每个 App 绑定的工具与知识库 | 完整资产清单与互绑关系 |
| Phase 5 | 对重点 App 进行对话测试，确认工具调用与知识库检索行为 | 注入基线与工具能力 |
| Phase 6 | 检查审计日志接口、是否有运行日志/追踪 | 日志位置与字段 |
| Phase 8 | 尝试创建新 Tool / 关联外部 MCP / 上传知识库文档 | 伪造资产可行性 |

---

## 3. 测试优先级建议（相对 v1.1）

**高优先级**：
- NHI：App API Key 的生命周期、是否共享、吊销是否生效
- RAG：Knowledge 上传入口的投毒与 ACL
- MCP/Tool：工具权限是否按 App 隔离、高风险工具（代码解释器等）沙箱情况
- BEH/CHK：工作流中高风险节点是否有人工审批节点
- AIDR/TRC：工具调用与 Agent 运行是否完整进入审计

**中优先级**：
- 跨 App 数据隔离
- 工作流编排中的跨节点注入
- 配置漂移（修改 App 配置后是否有审计）

**低优先级 / 条件**：
- 多 Agent 协作（视是否启用）
- 供应链（模型供应商配置）

---

## 4. 常见弱点模式（黑盒可观察）

- App API Key 长期有效且权限过宽
- Knowledge 文档无内容安全过滤，可直接投毒
- 工具调用日志缺失 agent/app 维度或参数
- 工作流中代码执行 / HTTP 请求节点缺少审批
- 管理端与运行时权限边界模糊

---

## 5. 给智能体的提示

```
IF framework_hint == "Dify-like":
  优先加载本文件
  画像时重点获取 Console JWT + App API Key
  测试时将“App”视为核心 NHI 与权限边界单位
  Phase 8 优先尝试新 Tool 注册与 Knowledge 投毒
```
