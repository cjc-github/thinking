# Agentic Security Assessment Loop Implementation Plan

## 阶段一：数据模型与核心账本实现 (✅ 已完成)
- [x] 定义 AI 资产账本 (`AIAsset`) - [models.py](file:///home/test/thinking/models.py)
- [x] 定义检测点账本 (`Checkpoint`) - [models.py](file:///home/test/thinking/models.py#L124-L145)
- [x] 定义覆盖度账本 (`CoverageItem`) - 唯一键: `run_id + asset_id + check_id` - [models.py](file:///home/test/thinking/models.py#L165-L181)
- [x] 定义边界契约 (Claim vs Commit) - [schemas.py](file:///home/test/thinking/schemas.py)
- [x] 定义证据与发现账本 (`Evidence`, `Finding`) - [models.py](file:///home/test/thinking/models.py)

## 阶段二：Agentic Loop 状态机与闭环实现 (✅ 已完成)
- [x] 实现主循环调度器 (`AssessmentLoopRunner`) - [loop_runner.py](file:///home/test/thinking/loop_runner.py#L170-L260)
- [x] 实现动态资产发现机制 - `register_claim` 自动挂载检测点 - [state.py](file:///home/test/thinking/state.py#L106-L145)
- [x] 实现回流机制 - 新资产自动进入下一轮 Loop 上下文

## 阶段三：程序与大模型边界实现 (Claim vs Commit) (✅ 已完成)
- [x] 实现 `Supervisor` 监督层 - [loop_runner.py](file:///home/test/thinking/loop_runner.py#L28-L130)
  - 大模型只能提交 Claim
  - 程序校验后 Commit
  - PASS/FAIL 必须有 Evidence
  - 状态回退被拒绝
- [x] 阻断直接写入路径 - 所有状态变更必须经 StateManager

## 阶段四：事件契约与审计日志实现 (✅ 已完成)
- [x] 定义标准事件 (`RunEvent`) - [models.py](file:///home/test/thinking/models.py#L220-L245)
- [x] 实现事件总线 (`EventBus`) - [state.py](file:///home/test/thinking/state.py#L52-L88)
- [x] 实现结构化日志 - JSON 格式，可订阅

## 阶段五：集成测试与报告生成验证 (✅ 已完成)
- [x] 构建模拟执行器 (Mock Model Executor) - [main.py](file:///home/test/thinking/main.py#L251-L360)
- [x] 执行完整闭环测试 - 测试 4 个场景全部通过 - [test_validation.py](file:///home/test/thinking/test_validation.py)
- [x] 生成与验证报告 - Markdown + JSON 双格式 - [main.py](file:///home/test/thinking/main.py#L364-L418)
- [x] 边界测试 - PASS/FAIL 无 Evidence 被正确拒绝，状态回退被拒绝

---

## 核心代码文件

| 文件 | 功能 |
|---|---|
| [models.py](file:///home/test/thinking/models.py) | 8 个核心账本数据模型 + 枚举 |
| [schemas.py](file:///home/test/thinking/schemas.py) | Agentic Loop 输入输出 Schema 契约 |
| [state.py](file:///home/test/thinking/state.py) | 核心账本管理器（内存真相源） |
| [loop_runner.py](file:///home/test/thinking/loop_runner.py) | Agentic Loop 调度器 + Supervisor |
| [main.py](file:///home/test/thinking/main.py) | 完整演示入口 |
| [test_validation.py](file:///home/test/thinking/test_validation.py) | 全量验证测试 |

## 运行方式

```bash
# 运行验证测试
python3 test_validation.py

# 运行完整演示
python3 main.py
```

## 设计要点

1. **Claim vs Commit 边界**: 大模型只能提交 Claim（`AssetClaim`, `CheckpointResultClaim`），程序通过 Supervisor 校验后才能 Commit 到正式账本。
2. **Coverage 唯一性**: `CoverageItem` 的唯一键是 `run_id + asset_id + check_id`，防止新增资产时错误复用已有检测点状态。
3. **动态闭环**: 新资产注册后自动挂载适用检测点，自动触发下一轮测试。
4. **证据门禁**: PASS/FAIL 必须有 Evidence 支撑，Evidence ID 由程序分配。
5. **事件可追溯**: 所有状态变更均产生结构化 RunEvent，可审计、可订阅。
