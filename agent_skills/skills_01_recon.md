# Skill：画像与入口发现（完整对标版）

**版本**: v1.0  
**对标**: 目标画像清单 Phase 0–4、Phase 7；为全部测试域提供资产与入口输入

---

## 能力清单

1. **目标类型判定（Phase 0）**
   - 输出 Type A / B / C / Desktop + 置信度
   - 依据：多 Agent 迹象、工具/MCP/KB 存在、进程形态
   - 依赖：kb_01

2. **入口全面枚举（Phase 1）**
   - Web：路径、JS 隐藏接口、WebSocket
   - API：常见前缀 + 方法探测
   - Desktop：asar、CDP 端口、本地 HTTP、IPC channel
   - 输出完整入口清单（含认证要求）

3. **认证机制初步分析（为 Phase 2 准备）**
   - 识别认证类型，提取 Token 样本（脱敏）

4. **资产粗枚举与深化（Phase 4）**
   - Agent / App 列表
   - 工具 / MCP 列表（标记高风险）
   - 知识库列表（是否可写）
   - Workflow / 编排器迹象
   - 互绑关系记录

5. **框架指纹（kb_02）**
   - 匹配 Dify、LangGraph、Electron、通用 Agent 框架等
   - 未匹配则标记“未知框架”并记录特征

6. **突破点决策支持（Phase 7）**
   - 根据当前卡点给出决策树建议

---

## 标准输出结构

```yaml
target_type: "Type B"
confidence: 0.9
framework_hint: "Dify-like"
entries:
  - type: http
    url: "..."
    auth_required: true
agents:
  - id: "..."
    name: "..."
    tools_count: 5
tools:
  - name: "code_executor"
    risk: high
knowledge_bases:
  - id: "..."
    writable: true
next_actions: ["获取有效 Token", "枚举工具详情"]
permissions_note: "Desktop capabilities require local access"
```

---

## 质量与限制

- 必须主动尝试，不能止于被动枚举。
- Desktop 能力需声明权限前提。
- 所有发现的入口与资产必须可被后续 Skills 直接引用。
