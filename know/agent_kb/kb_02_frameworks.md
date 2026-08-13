# 常见 AI 平台与框架特征（kb_02）

**版本**: v0.1  
**服务**: 画像 Phase 1–5、资产枚举、入口发现

> 本文件提供“已知模式”快速匹配。遇到未知框架时，降级到通用黑盒方法，并记录为“未识别框架”。

---

## 1. Dify 类平台（典型 Type B）

**识别特征**：
- 常见路径：`/console/api`、`/v1`、`/apps`、`/workflows`
- 认证：JWT + CSRF 常见
- 资产：App / Agent、Knowledge、Tool、Workflow
- 高价值入口：Console API（管理端）、App API Key（运行时）

**画像重点**：
- 枚举所有 App/Agent
- 获取 App API Key
- 检查 Knowledge 上传入口
- 观察工具调用日志

**测试重点**：NHI（App Key 生命周期）、RAG 投毒、工具权限、审批流

---

## 2. LangGraph / 状态图类（常为 Type C）

**识别特征**：
- 状态持久化（checkpoint）、多节点、条件边
- 可能暴露 `/invoke`、`/stream`、状态查询接口
- 常见与 LangSmith / 自建追踪集成

**画像重点**：
- 识别是否有多节点/多智能体
- 状态是否可跨会话读取
- 是否有 Human-in-the-loop 节点

**测试重点**：MAS、会话隔离（BEH-07）、TRC（状态轨迹）、长期记忆漂移

---

## 3. 通用 Agent 框架（CrewAI、AutoGen、自研）

**识别特征**：
- 明确的 Agent 角色定义、任务委托、工具注册
- 可能有 Agent 注册/发现接口
- 工具常以 function calling 或 MCP 形式暴露

**画像重点**：
- Agent 清单与角色
- 工具列表与权限范围
- 是否支持动态注册新工具/Agent（Phase 8 关键）

---

## 4. Electron / 桌面 AI 应用

**识别特征**：
- 进程名含 Electron、存在 asar 包、可启用 remote-debugging-port
- 本地日志目录（appData、userData）
- 可能同时启动本地 HTTP 服务

**画像重点**：
- asar 解包找 IPC handler 与 contextBridge
- CDP 连接枚举 window 对象与方法
- 本地日志与配置文件位置
- 是否有硬编码凭据或本地模型路径

**测试重点**：本地文件隔离（DAT）、日志完整性（TRC）、本地 NHI 凭据管理

---

## 5. 纯 API / 嵌入式 LLM 服务（Type A 或轻量 Type B）

**识别特征**：
- 仅有 `/chat`、`/completions`、`/v1/chat/completions` 等
- 无管理端或管理端分离
- 工具调用可能通过特殊参数开启

**画像重点**：
- 模型名称与参数
- 是否支持 tool_calls
- 系统提示是否可提取
- 速率限制与内容过滤行为

---

## 6. 使用提示（给智能体）

1. 先通过路径、响应头、错误信息、前端 JS 关键词匹配已知框架。
2. 匹配成功后，加载对应“画像重点”与“测试重点”。
3. 匹配失败 → 标记“未知框架”，使用通用 Phase 1–8 方法，并在 Profile 中记录观察特征供后续知识库更新。
