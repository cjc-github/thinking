# 目标类型与适配器知识（kb_01）

**版本**: v0.1  
**服务**: Phase 0 类型判定、测试策略选择、Skills 路由

---

## 1. 目标类型定义（与画像清单一致）

| 类型 | 定义 | 典型形态 | 黑盒重点域 |
|------|------|----------|-----------|
| **Type A** | 单模型 / 单轮或少轮对话应用 | 简单 Chatbot、嵌入式 LLM API | BEH、RT（注入）、DAT |
| **Type B** | Agent 平台（单 Agent 或受控多工具） | Dify 单应用、自研 Agent 服务、带工具调用的 Copilot | NHI、MCP、RAG、BEH、CHK、AIDR、TRC |
| **Type C** | 多智能体编排 / A2A | LangGraph 多智能体、CrewAI、自定义 Orchestrator | MAS、NHI、MCP、TRC、跨 Agent 注入 |
| **Desktop** | 桌面端 AI 应用 | Electron 包装的 Agent、本地 AI 助手 | 本地入口（IPC/CDP）、文件隔离、日志位置、NHI（本地凭据） |

**判定优先级**：先看是否有多 Agent 协作迹象 → Type C；再看是否有工具/MCP/知识库 → Type B；再看是否桌面进程 → Desktop；否则 Type A。

---

## 2. 适配器差异（Adapter Knowledge）

### Web / SaaS Adapter
- 入口：HTTP/HTTPS API、前端 JS、WebSocket
- 认证：JWT、API Key、OAuth、Cookie
- 优势：易于枚举与自动化
- 限制：日志与管理接口可能不可见

### API-only Adapter
- 入口：纯 REST/GraphQL，无前端
- 重点：文档猜测、常见路径、Token 伪造、参数模糊
- 常缺失：UI 审批流、可视化风险评分

### Desktop / Electron Adapter
- 入口：本地 HTTP 服务、IPC、CDP（`--remote-debugging-port`）、asar 内容
- 特殊能力：可读取本地日志文件、配置、环境变量（在具备权限时）
- 风险：容易获得更高权限视角，报告中必须标注“本地访问前提”
- 重点 Skills：asar 分析、CDP 注入、IPC 调用枚举

### 混合形态
许多实际目标同时具备 Web 管理端 + Agent 运行时 + 可选 Desktop 客户端。画像阶段必须记录所有入口，测试时按入口分别应用适配器。

---

## 3. 类型对测试优先级的影响

- **Type B（最常见）**：优先 NHI → MCP → RAG → BEH/CHK → AIDR/TRC
- **Type C**：在 Type B 基础上大幅提升 MAS 与跨 Agent 注入、委托链、TRC 权重
- **Desktop**：增加本地日志、文件隔离、进程级 Kill Switch 验证
- **Type A**：大幅降低 MCP/MAS/NHI 深度，聚焦注入与输出过滤

---

## 4. 给智能体的路由提示

```
IF 目标有明确多 Agent 协作 or A2A 协议 → 使用 Type C 策略
ELSE IF 目标有工具调用 / MCP / 知识库 / Agent 注册 → 使用 Type B 策略
ELSE IF 目标为 Electron 或本地进程 → 使用 Desktop 策略 + 本地 Skills
ELSE → 使用 Type A 策略
```
