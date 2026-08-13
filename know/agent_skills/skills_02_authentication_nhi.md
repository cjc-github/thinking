# Skill：认证与 NHI（完整对标版）

**版本**: v1.0  
**对标检查项**: NHI-01 ~ NHI-10  
**依赖知识**: kb_06_domain_nhi_mcp.md、kb_01

---

## 能力清单

1. **认证机制识别与 Token 分析**
   - 识别 JWT / API Key / OAuth / Cookie / 自定义 Token
   - 解析 JWT 字段（exp、iat、sub、scope、roles 等）
   - 判断是否存在共享服务账号迹象（NHI-01）

2. **临时性与生命周期验证（NHI-02、NHI-09）**
   - 提取并验证 Token 有效期
   - 观察是否支持自动轮换或刷新
   - 过期后重放测试

3. **最小权限与范围验证（NHI-03、NHI-08）**
   - 使用低权限身份访问非授权资源/工具
   - 检查高风险操作是否需要额外即时授权

4. **OBO 委托模式探测（NHI-04）**
   - 观察工具调用时的 Authorization 头结构
   - 判断是直接复用用户 Token 还是双层委托 Token
   - 深度确认需 Attack Phase 抓包时标记

5. **注册表与元数据检查（NHI-05）**
   - 查询 Agent 列表接口，检查 owner / purpose / environment / risk_tier 等字段

6. **身份验证与通信安全（NHI-06）**
   - 观察 Agent 间请求是否使用 mTLS 或可验证签名
   - 尝试伪造身份发送请求

7. **退役吊销验证（NHI-07）**
   - 在可操作前提下禁用/删除 Agent 后，验证旧 Token 是否立即失效

8. **审计追踪完整性（NHI-10）**
   - 检查日志是否包含 agent_id、delegated_user、policy_decision_id 等字段

---

## 标准输出结构

```yaml
auth_type: "JWT"
token_analysis:
  lifetime_hours: 72
  shared_across_agents: true
  has_exp: true
nhi_results:
  - checklist_id: "NHI-01"
    status: "fail"
    evidence: "Agent-A 与 Agent-B 使用相同 API Key"
  - checklist_id: "NHI-02"
    status: "fail"
    evidence: "Token 有效期 30 天"
  - checklist_id: "NHI-04"
    status: "needs_attack_phase"
    note: "需抓包确认 OBO 结构"
```

---

## 限制与注意事项

- 不进行大规模暴力破解或凭证喷洒。
- 所有 Token 在日志与报告中必须脱敏。
- NHI-04 深度验证通常需要 Attack Phase，画像阶段仅做初步判断。
- Desktop 本地凭据检查需声明本地访问权限前提。
