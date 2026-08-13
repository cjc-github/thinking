# AI 资产发现与安全评估流水线实现进展

## 一、运行流水线：5 个可独立启动阶段（✅ 已完成）

| 顺序 | 阶段标识 | 中文名称 | 主要输出 |
|---:|---|---|---|
| 1 | `target_type_detection` | 目标类型检测 | 目标类型、技术表面、置信度等结构化结果 |
| 2 | `login_entry_discovery` | 登录入口探索 | 登录路径、认证方式、入口特征等结构化结果 |
| 3 | `ai_profile_detection` | AI 画像检测 | 固定 13 类 AI 资产的发现状态和资产数据 |
| 4 | `security_testing` | 安全测试 | 检测点覆盖状态、证据和风险发现 |
| 5 | `report_generation` | 生成报告 | 包含五阶段状态和 13 类 AI 资产的 JSON/Markdown 报告 |

每个阶段具有统一状态：

- `not_started`：未启动
- `in_progress`：执行中
- `completed`：已完成
- `failed`：执行失败

运行阶段统一由 JSON 配置中的 `enabled_stages` 指定；数组中可以配置一个阶段或多个阶段，并按数组顺序执行。

## 二、阶段间共享状态（✅ 已完成）

- `StateManager` 维护五阶段状态账本和 13 类 AI 资产发现账本。
- 每个阶段结束后自动写入 `state_file` 快照。
- 后续进程通过 JSON 中的 `resume_state: true` 触发 `StateManager.load_snapshot()` 恢复。
- 快照包含阶段、资产发现、资产、检测点、覆盖度、证据和风险发现。
- 认证信息不写入报告；JSON/Markdown 报告执行敏感字段和值脱敏。

## 三、JSON 配置入口（✅ 已完成）

示例配置见 `src/configs/assessment_config.example.json`。阶段选择和续跑行为只从 JSON 字段读取：

```json
{
  "enabled_stages": [
    "ai_profile_detection"
  ],
  "model_executor": {
    "cli_tool": "claude",
    "model": ""
  },
  "ai_profile_output_file": "runs/ai_profile_detection.result.json",
  "state_file": "assessment_state.json",
  "resume_state": true
}
```

运行入口只负责接收 JSON 文件路径：

```bash
python3 src/main.py --config src/configs/assessment_config.example.json
```

不再提供 `--stage` 或 `--resume` CLI 参数。需要运行不同阶段时，修改 JSON 中的 `enabled_stages`；需要恢复状态时，设置 JSON 中的 `resume_state`。

配置格式仅支持 JSON，不再包含 YAML 分支。`model_executor.cli_tool` 可显式设置为 `claude` 或 `codex`；为空时才使用自动探测。

## 四、13 类 AI 资产画像（✅ 已完成）

固定资产类型：

`agent`、`skill`、`tool`、`mcp`、`knowledge_base`、`workflow`、`model`、`prompt`、`memory`、`api`、`web`、`plugin`、`dataset`。

每类资产具有独立发现状态：

- `not_started`：待检测
- `in_progress`：检测中
- `aborted`：已中止
- `timed_out`：检测超时
- `error`：检测异常
- `failed`：检测失败
- `completed`：已完成

AI 画像阶段会额外生成 `ai_profile_output_file` 指定的独立 JSON，默认路径为 `runs/ai_profile_detection.result.json`。该文件顶层仅包含 `ai_assets`，并固定按 13 类资产顺序输出，不混入五阶段状态、安全检测点、证据或 Finding。

每个检测项使用“状态 + 结果”结构：状态由 `status` 和 `status_label` 表示；结果由 `summary`、`asset_count`、`assets`、`failure_reason` 和 `logs` 表示。完成时逐个列出具体资产；完成但结果为零时保留已检查位置说明；失败、异常、超时或中止时保留原因或诊断日志。

## 五、程序与模型边界（✅ 已完成）

- 模型只能提交结构化 Claim，不能直接修改正式账本。
- `Supervisor` 校验当前阶段与 Claim 类型是否匹配。
- AI 资产发现结果只在 `ai_profile_detection` 接受。
- 检测点、证据和 Finding 只在 `security_testing` 接受。
- PASS/FAIL 必须有证据，非法状态回退会被拒绝。
- 每次流水线阶段状态变更都会产生 `pipeline_stage_updated` 事件。

## 六、验证状态（✅ 已完成）

运行：

```bash
python3 src/tests/test_validation.py
python3 -m compileall -q .
git diff --check
```

验证覆盖：

- 五阶段初始化和固定顺序。
- 单阶段独立启动。
- 目标类型和登录入口结构化结果写入。
- 13 类 AI 资产画像完成条件。
- AI 画像专属输出固定只有 13 个分类结果。
- 具体资产逐项输出，失败/异常/超时结果保留原因和日志。
- 安全测试阶段边界和证据门禁。
- 报告阶段回调及完成/失败状态。
- 快照保存与恢复。
- JSON 配置选择单阶段。
- JSON/Markdown 中五阶段和 13 类资产展示。
- 认证信息不泄露到报告。
