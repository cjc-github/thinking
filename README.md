# AI Asset Pipeline

一个五阶段的 AI 资产发现与安全评估项目。阶段选择、运行顺序和状态恢复均由 JSON 配置控制。

## 项目结构

```text
.
├── src/                            # 所有可运行的 Python 源代码
│   ├── main.py                     # 项目入口，读取 JSON 并组装运行
│   ├── ai_asset_pipeline/          # 核心业务代码包
│   │   ├── __init__.py
│   │   ├── artifacts.py            # 模型对话/日志归档、脱敏与 ZIP 打包
│   │   ├── auth.py                 # HTML/JSON API 确定性登录与会话验证
│   │   ├── session.py              # SessionManager、会话复用与重复登录抑制
│   │   ├── models.py               # 资产、阶段、覆盖度、证据、Finding 模型
│   │   ├── schemas.py              # 模型输入输出和运行配置契约
│   │   ├── state.py                # 核心账本及快照持久化
│   │   ├── loop_runner.py          # 五阶段调度器和 Supervisor
│   │   └── real_executor.py        # CLI/API/Mock 模型执行器
│   ├── configs/                    # JSON 配置示例
│   │   └── assessment_config.example.json
│   └── tests/                      # 验证测试
│       ├── __init__.py
│       └── test_validation.py
├── docs/                           # 项目实现文档
│   └── implementation_plan.md
├── know/                           # AI 安全知识库与执行技能说明
│   ├── agent_kb/
│   └── agent_skills/
└── chat/                           # 会话结果归档
```

## 运行

复制并修改示例配置：

```bash
cp src/configs/assessment_config.example.json src/configs/assessment_config.json
```

在 JSON 的 `enabled_stages` 中指定一个或多个阶段，然后运行：

```bash
python3 src/main.py --config src/configs/assessment_config.json
```

例如只运行 AI 画像检测：

```json
{
  "enabled_stages": ["ai_profile_detection"],
  "state_file": "runs/ai_asset_pipeline.state.json",
  "resume_state": true
}
```


## 登录入口探索

登录入口探索采用“匿名限制检查 → 凭证验证 → 大模型限时诊断”的执行顺序：

1. 先匿名访问目标 URL，检查 HTTP 401/403、`WWW-Authenticate`、登录重定向、密码表单、未登录提示等信号。
2. 明确无需认证：直接完成阶段，不验证凭证、不调用 Claude/Codex；结论为 `正常/无需认证`。这只代表入口无需登录，不代表整个目标已经通过安全测试。
3. 明确需要认证或仅返回无法判断权限状态的 JavaScript SPA 外壳：如果提供了凭证，先做确定性认证验证；没有凭证则进入模型检测。
4. 凭证验证为 `valid`：直接完成阶段，结论为 `正常/验证通过`，不初始化模型执行器。
5. 凭证为 `invalid`、`inconclusive`、`error` 或 `skipped`：把经过截断、清理且不含秘密的 HTTP 状态、响应摘要、重定向和网络/SSE 错误交给大模型，在 `model_executor.timeout_seconds` 限定的窗口内做深度诊断。
6. 模型诊断统一归类为：`正常/凭证未通过`、`异常/需人工排查`、`风险/已识别` 或 `未知/需重试`。防火墙/WAF 拦截本身归入环境或安全控制异常，不自动视为认证风险；只有观察到认证绕过或访问控制逻辑缺陷时才标记风险。

单阶段配置示例：

```json
{
  "auth": {
    "type": "username_password",
    "username": "admin",
    "password": "replace-me",
    "login_url": "/api/auth/login",
    "login_method": "POST",
    "request_format": "json",
    "username_field": "username",
    "password_field": "password",
    "token_field": "accessToken",
    "token_type_field": "tokenType",
    "expires_in_field": "expiresIn",
    "verify_url": "/api/auth/me",
    "verify_method": "GET"
  },
  "enabled_stages": ["login_entry_discovery"],
  "login_entry_discovery": {
    "validate_provided_auth": true,
    "request_timeout_seconds": 10,
    "verify_tls": true,
    "user_agent": "AI-Asset-Pipeline/AuthValidator"
  },
  "model_executor": {
    "timeout_seconds": 300,
    "show_progress": true
  },
  "max_iterations": 1
}
```

运行命令：

```bash
python3 src/main.py --config src/configs/login_entry_discovery.local.json
```

阶段结果先输出 `access_check.status`：`no_auth_required`、`auth_required`、`inconclusive` 或 `error`；再输出 `auth_validation.status`：`not_provided`、`not_required`、`skipped`、`valid`、`invalid`、`inconclusive` 或 `error`。`model_fallback_used` 表示是否调用了大模型，`final_conclusion` 保存归一化结论。密码、Token、Cookie 和认证头的值不会写入阶段结果、事件或报告。

支持为认证配置提供更准确的入口信息，例如 `login_url`、`verify_url`、`username_field`、`password_field`、`extra_fields`、`header_name` 和 `scheme`。

### AccessProfile 与会话交接

登录阶段和 AI 画像阶段使用同一个状态文件 `runs/ai_asset_pipeline.state.json`：

1. 登录阶段把已确认的登录协议保存为 `target_access_profile`，只包含登录 URL、HTTP 方法、JSON/Form 字段名、Token 字段名和会话验证方式，不保存密码、Token、Cookie 或 Authorization 值。
2. 同一 Python 运行内，`SessionManager` 直接复用内存中的 `SessionLease`；AI 画像开始前调用 `ensure_session()`，验证会话仍有效后不会再次提交登录。
3. 分两条命令运行时，SessionLease 不落盘；AI 画像从统一状态文件加载 AccessProfile，并按已知 JSON API 协议做一次确定性重新登录，不再让大模型重新探索登录入口。
4. 相同登录协议在同一运行中失败后，后续重复调用会产生 `login_attempt_suppressed` 事件并被抑制；只有显式 `force_retry` 或新运行才会重试。
5. 登录成功后的认证材料仅通过 `AI_ASSET_*` 临时环境变量传给 Claude/Codex CLI，提示词、状态文件、事件、报告和 ZIP 归档均不保存其值。

推荐顺序：

```bash
python3 src/main.py --config src/configs/login_entry_discovery.local.json
python3 src/main.py --config src/configs/ai_profile_detection.local.json
```

第一条配置使用 `resume_state=false` 创建/覆盖统一状态，第二条配置使用 `resume_state=true` 接续该状态。

## 只运行 AI 画像检测

本地单阶段配置位于 `src/configs/ai_profile_detection.local.json`。该文件包含目标认证信息，已通过 `.gitignore` 排除，不应提交到版本库。

配置已显式选择 Claude CLI：

```json
{
  "model_executor": {
    "cli_tool": "claude",
    "model": "",
    "timeout_seconds": 900,
    "mock_on_failure": false,
    "show_progress": true
  }
}
```

`model` 留空时使用 Claude CLI 的默认模型。将 `cli_tool` 改成 `codex` 可切回 Codex；设置为 `null` 或删除该配置则自动探测，自动模式仍按 Codex、Claude 的顺序选择。

`timeout_seconds` 控制单次真实模型执行超时，默认 900 秒。Claude 扫描结果可能超过终端输出长度，因此执行器会要求 Claude 将最终 JSON 写入临时结果文件，再由程序直接读取；即使 Claude 在文件写完后才超时，程序也会优先回收已经完成的结果文件。

`mock_on_failure` 默认为 `false`。未找到 CLI/API，或真实 CLI/API 调用失败、超时、输出不合法时，程序会直接报错并最终把检测项标为异常/超时，而不会再用“已完成但 0 个资产”的 Mock 结果覆盖真实检测。只有明确设置为 `true` 时才允许使用 Mock；该模式仅用于流程测试，不代表真实资产检测结果。

`show_progress` 默认为 `true`。在交互式终端中调用 Claude/Codex 时，会持续显示动态进度条、当前阶段、迭代次数、已运行时间和超时上限。进度条百分比表示已使用的超时时间预算，因为模型 CLI 在结束前不会持续返回 13 类资产的真实完成比例；它用于确认进程仍在运行，不代表资产检测完成百分比。设置为 `false` 可以关闭。

## 模型对话、执行日志与下载包

默认配置会保存每一次真实模型调用的可审计材料：

```json
{
  "model_executor": {
    "save_artifacts": true,
    "artifact_root": "runs",
    "capture_cli_transcript": true
  },
  "export_run_bundle": true
}
```

每次调用保存在：

```text
runs/<run_id>/model_calls/<stage>_iter_<n>_<timestamp>/
├── metadata.json
├── prompt.system.md
├── prompt.user.md
├── conversation.request.json
├── command.json
├── cli.stdout.jsonl
├── cli.stderr.log
├── response.raw.json
└── response.parsed.json
```

Claude 使用 `stream-json` 保存 CLI 可见的消息、工具调用和工具结果事件；Codex 使用 `--json` 保存 JSONL 事件流，并通过独立结果文件保存最终响应。归档包含 CLI 暴露的会话事件，但不包含模型厂商未公开的隐藏推理过程。

运行级事件保存在 `runs/<run_id>/events.jsonl`。运行结束后，程序会把模型调用材料、事件、脱敏配置、状态快照及结果文件统一打包为：

```text
runs/<run_id>.artifacts.zip
```

终端会输出具体路径：

```text
[*] Download bundle saved to: runs/run_xxxxxxxx.artifacts.zip
```

密码、API Key、Bearer Token、JWT、Cookie、Session ID 和 Authorization 值在写盘前会进行脱敏。归档中的 `config.redacted.json` 不包含原始认证秘密。若不需要保存，可将 `save_artifacts` 或 `export_run_bundle` 设置为 `false`。

先确认 Claude CLI 已安装并完成登录：

```bash
claude --version
```

再检查 JSON 格式和阶段配置：

```bash
python3 -m json.tool src/configs/ai_profile_detection.local.json >/dev/null
```

然后只运行 `ai_profile_detection` 阶段：

```bash
python3 src/main.py --config src/configs/ai_profile_detection.local.json
```

统一状态快照会保存到 `runs/ai_asset_pipeline.state.json`；AI 画像的专属结果会保存到 `runs/ai_profile_detection.result.json`。结果文件顶层只有 `ai_assets`，固定输出 13 个检测项。

单个检测项先给状态，再给结果：

```json
{
  "asset_type": "mcp",
  "status": "completed",
  "status_label": "已完成",
  "result": {
    "summary": "通过 MCP tools/list 返回值完成检测",
    "asset_count": 2,
    "assets": [
      {
        "asset_id": "asset_xxx",
        "asset_type": "mcp",
        "name": "filesystem.read_file",
        "description": "MCP 文件读取工具",
        "entrypoints": [{"server": "filesystem", "method": "tools/call"}],
        "profile": {"tool_name": "read_file"}
      }
    ],
    "failure_reason": "",
    "logs": []
  }
}
```

检测状态包括：

- `not_started`：待检测
- `in_progress`：检测中
- `aborted`：已中止
- `timed_out`：检测超时
- `error`：检测异常
- `failed`：检测失败
- `completed`：已完成

完成时，`assets` 会逐个列出具体资产；完成但未发现资产时，`summary` 会说明检查过的页面、接口或配置。失败、异常、超时或中止时，`failure_reason` 或 `logs` 必须包含诊断信息。

## 测试

```bash
pytest -q
python3 -m compileall -q src
python3 -m json.tool src/configs/login_entry_discovery.local.json >/dev/null
python3 -m json.tool src/configs/ai_profile_detection.local.json >/dev/null
git diff --check
```

如果安装了 pytest，也可以运行：

```bash
pytest
```

## 五个阶段

1. `target_type_detection`：目标类型检测
2. `login_entry_discovery`：登录入口探索
3. `ai_profile_detection`：13 类 AI 资产画像检测
4. `security_testing`：安全测试
5. `report_generation`：生成报告
