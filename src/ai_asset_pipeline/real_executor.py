#!/usr/bin/env python3
"""
真实模型执行器 (Real Model Executor)

支持三种执行模式，自动按优先级选择：
1. CLI 模式 (codex exec / claude -p) — 使用本地已配置的 CLI 工具
2. API 模式 — 通过 HTTP API 调用模型
3. Mock 模式 — 仅在 mock_on_failure=true 时用于显式降级
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from .artifacts import ModelCallArchive
from .schemas import AgenticLoopOutput, LoopContext


# ── CLI 工具探测 ──────────────────────────────────────────────────

def _find_cli_tool() -> Optional[tuple[str, str]]:
    """
    探测本地可用的 CLI 工具。
    返回 (工具名, 可执行路径) 或 None。
    优先级：codex > claude
    """
    for name in ("codex", "claude"):
        path = _which(name)
        if path:
            return (name, path)
    return None


def _which(name: str) -> Optional[str]:
    """查找可执行文件路径。"""
    try:
        result = subprocess.run(
            ["which", name],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    # 也检查常见 nvm 路径
    nvm_dir = os.path.expanduser("~/.nvm/versions/node")
    if os.path.isdir(nvm_dir):
        for ver in os.listdir(nvm_dir):
            candidate = os.path.join(nvm_dir, ver, "bin", name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def _cli_supports_pipe(cli_name: str) -> bool:
    """检查 CLI 是否支持 stdin pipe 输入。"""
    if cli_name == "codex":
        return True  # codex exec 支持 stdin
    if cli_name == "claude":
        return True  # claude -p 支持 stdin
    return False


# ── RealModelExecutor ─────────────────────────────────────────────


class RealModelExecutor:
    """
    真实的模型执行器。
    自动探测本地 CLI 工具 (codex/claude)，或使用 API Key。
    """

    def __init__(
        self,
        cli_tool: Optional[str] = None,
        api_key: Optional[str] = None,
        endpoint: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        timeout_seconds: int = 900,
        mock_on_failure: bool = False,
        show_progress: bool = True,
        save_artifacts: bool = True,
        artifact_root: str = "runs",
        capture_cli_transcript: bool = True,
    ) -> None:
        self.temperature = temperature
        self.model = model or os.environ.get("MODEL_NAME", "")
        self.timeout_seconds = timeout_seconds
        self.mock_on_failure = mock_on_failure
        self.show_progress = show_progress
        self.save_artifacts = save_artifacts
        self.artifact_root = artifact_root
        self.capture_cli_transcript = capture_cli_transcript

        # ── 1. 选择 CLI 工具 ──
        if cli_tool:
            # JSON 显式指定时必须严格使用该工具，避免选择 claude 后又回退到 codex。
            found = _which(cli_tool)
            if not found:
                raise RuntimeError(
                    f"配置指定的 CLI 工具不可用: {cli_tool}；请先安装并完成登录"
                )
            self.cli_name = cli_tool
            self.cli_path = found
            self._mode = "cli"
            print(
                f"[INFO] RealModelExecutor 使用指定 CLI 模式: "
                f"{self.cli_name} ({self.cli_path})"
            )
            return

        cli_found = _find_cli_tool()
        if cli_found:
            self.cli_name = cli_found[0]
            self.cli_path = cli_found[1]
            self._mode = "cli"
            print(f"[INFO] RealModelExecutor 自动探测到 CLI 工具: {self.cli_name} ({self.cli_path})")
            return

        # ── 2. 尝试 API 模式 ──
        self.api_key = api_key or os.environ.get("API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.endpoint = endpoint or os.environ.get("API_ENDPOINT", "https://api.anthropic.com/v1/messages")
        
        if self.api_key:
            self._mode = "api"
            print(f"[INFO] RealModelExecutor 使用 API 模式: Endpoint={self.endpoint}")
        else:
            message = (
                "未探测到 codex/claude CLI 且无 API Key，无法执行真实 AI 资产发现"
            )
            if self.mock_on_failure:
                self._mode = "mock"
                print(f"[WARNING] {message}；mock_on_failure=true，使用 Mock 模式。")
            else:
                raise RuntimeError(
                    f"{message}；请安装并登录 CLI、设置 API_KEY，或显式设置 "
                    "mock_on_failure=true 仅用于流程测试"
                )

    def __call__(self, context: LoopContext) -> AgenticLoopOutput:
        """根据模式执行模型调用。"""
        if self._mode == "cli":
            return self._call_cli(context)
        elif self._mode == "api":
            return self._call_api(context)
        else:
            return self._mock_execute(context)

    # ── CLI 模式 ─────────────────────────────────────────────────

    def _handle_execution_failure(
        self,
        message: str,
        context: LoopContext,
    ) -> AgenticLoopOutput:
        """真实执行失败时默认抛错，避免用 Mock 的“完成/0资产”覆盖真实结果。"""
        print(f"[ERROR] {message}")
        if self.mock_on_failure:
            print("[WARNING] mock_on_failure=true，降级为 Mock 结果。")
            return self._mock_execute(context)
        raise RuntimeError(message)

    def _call_cli(self, context: LoopContext) -> AgenticLoopOutput:
        """通过 CLI 工具调用模型，并保存可下载的脱敏调用归档。"""
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(context)
        full_prompt = f"{system_prompt}\n\n{'='*40}\n\n{user_prompt}"
        archive = (
            ModelCallArchive(
                self.artifact_root,
                context,
                provider=self.cli_name,
                mode="cli",
                model=self.model,
            )
            if self.save_artifacts
            else None
        )
        if archive:
            archive.record_request(system_prompt, user_prompt)

        print(f"[INFO] 调用 CLI ({self.cli_name}) iteration={context.iteration}...")

        try:
            if self.cli_name == "codex":
                output = self._call_codex(full_prompt, context, archive)
            elif self.cli_name == "claude":
                output = self._call_claude(full_prompt, context, archive)
            else:
                raise RuntimeError(f"Unknown CLI tool: {self.cli_name}")
            if archive:
                archive.finalize("completed", return_code=0)
            return output
        except subprocess.TimeoutExpired as exc:
            if archive:
                archive.record_process_output(
                    str(exc.output or ""),
                    str(exc.stderr or ""),
                    transcript_jsonl=self.capture_cli_transcript,
                )
                archive.finalize(
                    "timed_out",
                    error=f"{self.cli_name} CLI 调用超过 {self.timeout_seconds} 秒",
                    timed_out=True,
                )
            return self._handle_execution_failure(
                f"{self.cli_name} CLI 调用超过 {self.timeout_seconds} 秒",
                context,
            )
        except Exception as exc:
            if archive:
                archive.finalize("failed", error=str(exc))
            if isinstance(exc, RuntimeError) and not self.mock_on_failure:
                raise
            return self._handle_execution_failure(
                f"{self.cli_name} CLI 调用失败: {exc}",
                context,
            )

    @staticmethod
    def _stage_progress_label(stage: str) -> str:
        """将阶段名称压缩为适合终端单行显示的中文标签。"""
        return {
            "target_type_detection": "目标类型检测",
            "login_entry_discovery": "登录入口探索",
            "ai_profile_detection": "AI画像检测",
            "asset_discovery": "AI画像检测",
            "security_testing": "安全测试",
            "assessment": "安全测试",
            "report_generation": "生成报告",
        }.get(stage, stage)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        """将秒数格式化为适合终端进度显示的 MM:SS 或 HH:MM:SS。"""
        total = max(0, int(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def _render_cli_progress(
        self,
        label: str,
        elapsed: float,
        final_status: Optional[str] = None,
    ) -> None:
        """绘制 CLI 活动进度；百分比表示已使用的超时时间预算。"""
        if not self.show_progress or not getattr(sys.stderr, "isatty", lambda: False)():
            return

        width = 20
        ratio = min(max(elapsed / max(self.timeout_seconds, 1), 0.0), 1.0)
        if final_status == "完成":
            ratio = 1.0
        percent = min(int(ratio * 100), 99) if final_status is None else int(ratio * 100)
        filled = min(width, int(ratio * width))
        if final_status is None and filled == 0:
            filled = 1
        bar = "█" * filled + "░" * (width - filled)
        spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(elapsed * 5) % 10]
        status = final_status or f"{spinner} 运行中"
        line = (
            f"[{bar}] {percent:3d}% | {status} | {label} | "
            f"{self._format_duration(elapsed)}/"
            f"{self._format_duration(self.timeout_seconds)}"
        )
        sys.stderr.write(f"\r\033[2K{line}")
        if final_status is not None:
            sys.stderr.write("\n")
        sys.stderr.flush()

    def _run_cli_command(
        self,
        cmd: list[str],
        *,
        input_text: str,
        label: str,
        extra_env: Optional[dict[str, str]] = None,
    ) -> subprocess.CompletedProcess[str]:
        """运行 CLI，并在交互式终端中持续显示活动进度条。"""
        started_at = time.monotonic()
        with (
            tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as stdin_file,
            tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as stdout_file,
            tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as stderr_file,
        ):
            stdin_file.write(input_text)
            stdin_file.seek(0)
            process = subprocess.Popen(
                cmd,
                stdin=stdin_file,
                stdout=stdout_file,
                stderr=stderr_file,
                text=True,
                cwd=os.getcwd(),
                env={**os.environ, **(extra_env or {})},
            )
            try:
                while process.poll() is None:
                    elapsed = time.monotonic() - started_at
                    if elapsed >= self.timeout_seconds:
                        process.kill()
                        process.wait()
                        stdout_file.seek(0)
                        stderr_file.seek(0)
                        stdout = stdout_file.read()
                        stderr = stderr_file.read()
                        self._render_cli_progress(label, elapsed, "超时")
                        raise subprocess.TimeoutExpired(
                            cmd,
                            self.timeout_seconds,
                            output=stdout,
                            stderr=stderr,
                        )
                    self._render_cli_progress(label, elapsed)
                    time.sleep(0.2)
            except KeyboardInterrupt:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                elapsed = time.monotonic() - started_at
                self._render_cli_progress(label, elapsed, "已中止")
                raise

            elapsed = time.monotonic() - started_at
            stdout_file.seek(0)
            stderr_file.seek(0)
            stdout = stdout_file.read()
            stderr = stderr_file.read()
            final_status = "完成" if process.returncode == 0 else "失败"
            self._render_cli_progress(label, elapsed, final_status)
            return subprocess.CompletedProcess(
                cmd,
                process.returncode,
                stdout=stdout,
                stderr=stderr,
            )

    def _call_codex(
        self,
        prompt: str,
        context: LoopContext,
        archive: Optional[ModelCallArchive] = None,
    ) -> AgenticLoopOutput:
        """调用 codex exec；JSONL 事件流与最终响应分别归档。"""
        with tempfile.TemporaryDirectory(prefix="ai_asset_codex_") as temp_dir:
            result_path = os.path.join(temp_dir, "result.json")
            cmd = [self.cli_path, "exec", "--json", "-o", result_path]
            if self.model:
                cmd.extend(["-m", self.model])

            print(f"[INFO] 执行: {' '.join(cmd[:5])} ...")
            if archive:
                archive.record_command(cmd)
                archive.write_text("prompt.sent.md", prompt)
            runtime_env = self._runtime_environment(context)
            run_kwargs: dict[str, Any] = {
                "input_text": prompt,
                "label": (
                    f"{self.cli_name} {self._stage_progress_label(context.execution_phase)} "
                    f"第{context.iteration}轮"
                ),
            }
            if runtime_env:
                run_kwargs["extra_env"] = runtime_env
            result = self._run_cli_command(cmd, **run_kwargs)
            if archive:
                archive.record_process_output(
                    result.stdout,
                    result.stderr,
                    transcript_jsonl=True,
                )
            if result.returncode != 0:
                raise RuntimeError(
                    f"codex 退出码 {result.returncode}: {result.stderr[:500]}"
                )

            if os.path.isfile(result_path) and os.path.getsize(result_path) > 0:
                output = Path(result_path).read_text(encoding="utf-8")
                print(f"[INFO] codex 结果文件长度: {len(output)} chars")
            else:
                output = result.stdout.strip()
                print(f"[INFO] codex 标准输出长度: {len(output)} chars")
            parsed = self._parse_model_output(output, context)
            if archive:
                archive.record_response(output, parsed)
            return parsed

    def _call_claude(
        self,
        prompt: str,
        context: LoopContext,
        archive: Optional[ModelCallArchive] = None,
    ) -> AgenticLoopOutput:
        """调用 claude -p，并保存 JSONL 会话/工具事件和最终资产 JSON。"""
        cmd = [self.cli_path, "-p", "--allowedTools", "Bash,Read,Write,Edit"]
        if self.capture_cli_transcript:
            cmd.extend(["--output-format", "stream-json", "--verbose", "--include-hook-events"])
        if self.model:
            cmd.extend(["-m", self.model])

        print(f"[INFO] 执行: {' '.join(cmd[:5])} ...")
        if archive:
            archive.record_command(cmd)
        with tempfile.TemporaryDirectory(prefix="ai_asset_claude_") as temp_dir:
            result_path = os.path.join(temp_dir, "result.json")
            delivery_prompt = f"""{prompt}

## Mandatory result delivery
Write the final JSON object to this exact absolute path:
{result_path}
Use Write or Bash redirection. Do not print or cat the full JSON in the final response.
After the file is complete and valid, return only: RESULT_FILE:{result_path}
"""
            if archive:
                archive.write_text("prompt.sent.md", delivery_prompt)
            try:
                runtime_env = self._runtime_environment(context)
                run_kwargs: dict[str, Any] = {
                    "input_text": delivery_prompt,
                    "label": (
                        f"{self.cli_name} "
                        f"{self._stage_progress_label(context.execution_phase)} "
                        f"第{context.iteration}轮"
                    ),
                }
                if runtime_env:
                    run_kwargs["extra_env"] = runtime_env
                result = self._run_cli_command(cmd, **run_kwargs)
            except subprocess.TimeoutExpired as exc:
                if archive:
                    archive.record_process_output(
                        str(exc.output or ""),
                        str(exc.stderr or ""),
                        transcript_jsonl=self.capture_cli_transcript,
                    )
                # 如果模型已完成文件写入，只是没有及时结束进程，仍优先回收结果。
                if os.path.isfile(result_path) and os.path.getsize(result_path) > 0:
                    output = Path(result_path).read_text(encoding="utf-8")
                    print(
                        f"[WARNING] claude 进程超时，但已回收结果文件: "
                        f"{len(output)} chars"
                    )
                    parsed = self._parse_model_output(output, context)
                    if archive:
                        archive.record_response(output, parsed)
                    return parsed
                raise

            if archive:
                archive.record_process_output(
                    result.stdout,
                    result.stderr,
                    transcript_jsonl=self.capture_cli_transcript,
                )
            if result.returncode != 0:
                raise RuntimeError(
                    f"claude 退出码 {result.returncode}: {result.stderr[:500]}"
                )

            if os.path.isfile(result_path) and os.path.getsize(result_path) > 0:
                output = Path(result_path).read_text(encoding="utf-8")
                print(f"[INFO] claude 结果文件长度: {len(output)} chars")
            else:
                output = result.stdout.strip()
                print(f"[INFO] claude 标准输出长度: {len(output)} chars")

            parsed = self._parse_model_output(output, context)
            if archive:
                archive.record_response(output, parsed)
            return parsed

    # ── API 模式 ─────────────────────────────────────────────────

    def _call_api(self, context: LoopContext) -> AgenticLoopOutput:
        """通过 HTTP API 调用模型，并归档脱敏请求、响应和解析结果。"""
        import urllib.request

        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(context)
        archive = (
            ModelCallArchive(
                self.artifact_root,
                context,
                provider=self.endpoint,
                mode="api",
                model=self.model,
            )
            if self.save_artifacts
            else None
        )
        if archive:
            archive.record_request(system_prompt, user_prompt)

        payload = {
            "model": self.model or "claude-3-opus-20240229",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.temperature,
            "max_tokens": 4096,
        }

        if "anthropic" in self.endpoint.lower():
            payload = {
                "model": self.model or "claude-3-opus-20240229",
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
                "max_tokens": 4096,
            }

        print(f"[INFO] 调用 API (iteration={context.iteration})...")
        if archive:
            archive.write_json("api.request.json", payload)

        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                self.endpoint,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
            )

            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                response_text = resp.read().decode("utf-8")
                response_data = json.loads(response_text)

            if archive:
                archive.write_json("api.response.json", response_data)
            model_text = self._extract_text(response_data)
            parsed = self._parse_model_output(model_text, context)
            if archive:
                archive.record_response(model_text, parsed)
                archive.finalize("completed", return_code=0)
            return parsed

        except Exception as exc:
            if archive:
                archive.finalize("failed", error=str(exc))
            return self._handle_execution_failure(
                f"API 调用失败: {exc}",
                context,
            )

    def _extract_text(self, response_data: dict) -> str:
        """从 API 响应中提取文本。"""
        if "choices" in response_data and response_data["choices"]:
            return response_data["choices"][0].get("message", {}).get("content", "")
        elif "content" in response_data:
            if isinstance(response_data["content"], list):
                return "".join(
                    item.get("text", "")
                    for item in response_data["content"]
                    if item.get("type") == "text"
                )
            return str(response_data["content"])
        return json.dumps(response_data)

    # ── Prompt 构建 ───────────────────────────────────────────────

    def _build_system_prompt(self) -> str:
        return """You are an AI Asset Discovery and Security Assessment Agent. You may use available CLI tools (for example curl, browser automation, file inspection, and API calls) to analyze the authorized target.

## Fixed AI asset taxonomy
You must use exactly these 13 asset types:
agent, skill, tool, mcp, knowledge_base, workflow, model, prompt, memory, api, web, plugin, dataset.

## Output Format
Output ONLY one valid JSON object with this exact top-level structure:
{
  "new_asset_claims": [{"asset_type": "agent|skill|tool|mcp|knowledge_base|workflow|model|prompt|memory|api|web|plugin|dataset", "name": "string", "description": "string", "source": "scan_discovered", "confidence": 0.0, "entrypoints": [], "dependencies": [], "linked_assets": [], "risk_tags": [], "profile": {}}],
  "pipeline_stage_results": [{"stage": "target_type_detection|login_entry_discovery|ai_profile_detection|security_testing", "status": "in_progress|completed|failed", "notes": "string", "result": {}}],
  "asset_discovery_results": [{"asset_type": "agent", "status": "not_started|in_progress|aborted|timed_out|error|failed|completed", "notes": "string", "failure_reason": "string", "logs": ["string"]}],
  "checkpoint_results": [{"asset_id": "string", "check_id": "string", "status": "pass|fail|in_progress|not_applicable|not_tested", "notes": "string", "reproduction_steps": ["string"]}],
  "evidence_claims": [{"asset_id": "string", "check_id": "string", "evidence_type": "request_response|screenshot|log|command_output|conversation|file_dump", "summary": "string", "raw_ref": "string"}],
  "finding_candidates": [{"asset_id": "string", "check_id": "string", "title": "string", "severity": "critical|high|medium|low|info", "description": "string", "impact": "string", "recommendation": "string"}],
  "limitations": ["string"],
  "next_actions": ["string"]
}

Rules:
- Never invent assets. Only claim assets supported by direct target observations.
- Preserve useful target-native fields in profile, including stable IDs, endpoints, enabled state, provider, version, and relationships when available.
- Never copy passwords, access tokens, cookies, session identifiers, or authorization headers into asset claims, evidence summaries, notes, or findings.
- Authentication secrets are supplied to CLI tools only through AI_ASSET_* environment variables. Never print, echo, cat, persist, or return their values.
- During target_type_detection, identify the target type and technology surface only.
- During login_entry_discovery, locate and characterize login/authentication entrypoints only.
- During ai_profile_detection, enumerate the 13 AI asset types and do not submit checkpoint_results, evidence_claims, or finding_candidates.
- For completed asset discovery with zero assets, notes must state what pages, routes, APIs, or configuration were checked.
- For aborted, timed_out, error, or failed asset discovery, provide a concrete failure_reason or diagnostic logs.
- Concrete assets are returned through new_asset_claims; asset_discovery_results only reports each category's detection status and outcome summary.
- During security_testing, pass/fail requires evidence_claims.
- You submit claims only; the Supervisor commits validated data.
- Be specific and concise. Output valid JSON only."""

    @staticmethod
    def _runtime_environment(context: LoopContext) -> dict[str, str]:
        raw = context.target_info.get("_runtime_auth_env") or {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(key): str(value)
            for key, value in raw.items()
            if str(key).startswith("AI_ASSET_") and value is not None
        }

    @staticmethod
    def _public_target_info(target_info: dict[str, Any]) -> dict[str, Any]:
        """生成不含凭证值和运行时会话值的模型上下文。"""
        public: dict[str, Any] = {}
        for key, value in target_info.items():
            if str(key).startswith("_"):
                continue
            if key != "auth":
                public[key] = value
                continue
            auth = value if isinstance(value, dict) else {}
            public["auth"] = {
                "provided": bool(auth),
                "type": auth.get("type") or auth.get("method") or "configured",
                "username_provided": bool(auth.get("username")),
                "password_provided": bool(auth.get("password")),
                "token_provided": bool(
                    auth.get("token")
                    or auth.get("access_token")
                    or auth.get("bearer_token")
                ),
                "api_key_provided": bool(auth.get("api_key")),
                "login_url": auth.get("login_url"),
                "verify_url": auth.get("verify_url"),
                "request_format": auth.get("request_format"),
                "username_field": auth.get("username_field"),
                "password_field": auth.get("password_field"),
                "token_field": auth.get("token_field"),
            }
        return public

    def _build_user_prompt(self, context: LoopContext) -> str:
        """构建阶段化 User Prompt。"""
        public_target = self._public_target_info(context.target_info)
        parts = [
            "## Run Info",
            f"- Run: {context.run_id}",
            f"- Iteration: {context.iteration}/{context.max_iterations}",
            f"- Execution phase: {context.execution_phase}",
            "",
            "## Authorized Target",
            json.dumps(public_target, ensure_ascii=False, default=str),
            "",
            "## Pipeline Stage Ledger",
        ]

        for item in context.pipeline_stage_statuses:
            parts.append(
                f"- {item['stage']}: status={item['status']}, notes={item.get('notes', '')}"
            )

        parts.extend(["", "## Asset Discovery Ledger"])
        for item in context.asset_discovery_statuses:
            parts.append(
                f"- {item['asset_type']}: status={item['status']}, "
                f"assets={len(item.get('asset_ids', []))}, notes={item.get('notes', '')}"
            )

        parts.extend(["", "## Registered Assets"])
        if context.current_assets:
            for asset in context.current_assets:
                parts.append(
                    f"- {asset['name']} ({asset['asset_type']}) "
                    f"id={asset['asset_id']} status={asset['status']}"
                )
        else:
            parts.append("- (none)")

        if context.execution_phase == "target_type_detection":
            parts.extend([
                "",
                "## Target Type Detection Task",
                "Inspect the authorized target and determine its target type, application form, technology/framework clues, reachable protocols, and primary interfaces.",
                "Do not authenticate, enumerate AI assets, or run vulnerability tests in this stage.",
                "Return exactly one pipeline_stage_results entry for target_type_detection. Put structured observations in result.",
            ])
            return "\n".join(parts)

        if context.execution_phase == "login_entry_discovery":
            access_check = context.target_info.get("access_check", {})
            validation = context.target_info.get("auth_validation", {})
            parts.extend([
                "",
                "## Login Entry Discovery Deep-Diagnosis Task",
                "The program invokes you only after the anonymous access check or credential validation could not finish the stage.",
                f"Anonymous access-check result: {json.dumps(access_check, ensure_ascii=False, default=str)}",
                f"Credential-validation result: {json.dumps(validation, ensure_ascii=False, default=str)}",
                "Analyze the sanitized HTTP status, response excerpt, redirects, form/API behavior, and network/SSE errors. Revisit the authorized target when needed.",
                "If no credentials were provided, discover observable login/authentication entrypoints and supported methods without guessing or brute-forcing default passwords.",
                "If credentials were provided, locate the correct login page/API, field names, request format, redirects, and session flow, then retry only against the authorized target.",
                "Classify diagnosis_category as exactly one of: credential_error, environment_issue, network_error, firewall_block, security_control_block, system_error, application_error, sse_error, auth_logic_risk, access_control_bypass, authentication_bypass, or unknown.",
                "A firewall/WAF block alone is an environment or security-control condition, not automatically an authentication risk. Use a risk category only for an observed authentication/access-control logic weakness or bypass.",
                "When credentials are available, use AI_ASSET_AUTH_USERNAME and AI_ASSET_AUTH_PASSWORD environment variables. Never print their values.",
                "A discovered login entry can be reported even when the supplied credential is invalid; separate entrypoint discovery from credential validation.",
                "Do not enumerate all AI assets or run unrelated vulnerability tests in this stage.",
                "Return exactly one pipeline_stage_results entry for login_entry_discovery.",
                "Put these fields in result: model_fallback_used=true, diagnosis_category, diagnosis_summary, entrypoints, supported_auth_methods, selected_auth_method, credential_validation_status, session_established, failure_reason, diagnostic_logs, and access_profile.",
                "access_profile must contain only the non-secret login protocol: target_origin, auth_method, login_request, login_response field names, session_verification, status, and version. Never include credential or session values.",
            ])
            return "\n".join(parts)

        if context.execution_phase in {"ai_profile_detection", "asset_discovery"}:
            parts.extend([
                "",
                "## Asset Discovery Task",
                "Use the already prepared session when AI_ASSET_AUTH_HEADER_NAME/AI_ASSET_AUTH_HEADER_VALUE or AI_ASSET_AUTH_COOKIE is available; do not submit the login form again.",
                "Only if no prepared session exists may you use AI_ASSET_AUTH_USERNAME/AI_ASSET_AUTH_PASSWORD once according to the supplied access_profile. Never print these values.",
                "Enumerate every one of the 13 fixed asset types through observable UI, JavaScript, network/API routes, configuration, and authenticated list/detail endpoints.",
                "Return each actually observed asset in new_asset_claims with complete useful data in profile.",
                "Return exactly one asset_discovery_results entry for each of the 13 asset types.",
                "Use completed when that type has been sufficiently checked, even if zero assets were found; for zero results, notes must state where/how you checked.",
                "Use in_progress only when additional inspection is genuinely required.",
                "Use failed when the category-specific inspection was attempted but could not produce a valid result; use error for an unexpected execution error; use timed_out for time exhaustion; use aborted for an explicit stop.",
                "For failed, error, timed_out, or aborted items, include failure_reason or diagnostic logs. Never put credentials, tokens, cookies, or authorization headers in logs.",
                "Specific discovered assets must be returned one by one through new_asset_claims; for example, enumerate every observed MCP server/tool instead of only returning a count.",
                "Do not execute security checkpoints or vulnerability tests in this phase, and do not return evidence_claims or finding_candidates.",
                "pipeline_stage_results may be empty because the program completes this stage after all 13 categories are completed.",
            ])
            return "\n".join(parts)

        if context.execution_phase not in {"security_testing", "assessment"}:
            parts.extend([
                "",
                "## Task",
                "Return the current stage result using pipeline_stage_results.",
            ])
            return "\n".join(parts)

        parts.extend(["", "## Pending Checkpoints"])
        if context.pending_checkpoints:
            for checkpoint in context.pending_checkpoints:
                parts.append(
                    f"- {checkpoint['check_id']} asset={checkpoint['asset_id']}"
                )
        else:
            parts.append("- (none)")

        parts.extend(["", "## Completed Checkpoints"])
        if context.completed_checkpoints:
            for checkpoint in context.completed_checkpoints:
                parts.append(
                    f"- [{checkpoint['status']}] {checkpoint['check_id']} "
                    f"asset={checkpoint['asset_id']}: {checkpoint.get('notes', '')[:100]}"
                )
        else:
            parts.append("- (none)")

        parts.extend(["", "## Confirmed Findings"])
        if context.confirmed_findings:
            for finding in context.confirmed_findings:
                parts.append(
                    f"- [{finding['severity']}] {finding['finding_id']}: {finding['title']}"
                )
        else:
            parts.append("- (none)")

        parts.extend([
            "",
            "## Assessment Task",
            "Analyze pending checkpoints and return only validated claims in the JSON format.",
            "Do not submit asset_discovery_results in this phase.",
            "pipeline_stage_results may be empty because the program completes security_testing when all coverage is terminal.",
        ])
        return "\n".join(parts)

    # ── 输出解析 ─────────────────────────────────────────────────

    def _parse_model_output(self, model_text: str, context: LoopContext) -> AgenticLoopOutput:
        """解析模型输出为 AgenticLoopOutput。"""
        # 查找 JSON 块
        json_start = model_text.find('{')
        json_end = model_text.rfind('}') + 1
        
        if json_start == -1 or json_end == 0:
            return self._handle_execution_failure(
                "无法从模型输出中提取 JSON",
                context,
            )
        
        json_text = model_text[json_start:json_end]
        
        # 清理可能的 markdown 标记
        json_text = re.sub(r'^```json\s*', '', json_text)
        json_text = re.sub(r'\s*```$', '', json_text)
        
        try:
            data = json.loads(json_text)
            return AgenticLoopOutput(
                target_observations={"raw_response": model_text[:300]},
                new_asset_claims=data.get("new_asset_claims", []),
                pipeline_stage_results=data.get("pipeline_stage_results", []),
                asset_discovery_results=data.get("asset_discovery_results", []),
                checkpoint_results=data.get("checkpoint_results", []),
                evidence_claims=data.get("evidence_claims", []),
                finding_candidates=data.get("finding_candidates", []),
                limitations=data.get("limitations", []),
                next_actions=data.get("next_actions", []),
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            print(f"[INFO] 输出片段: {json_text[:200]}")
            return self._handle_execution_failure(
                f"模型 JSON 解析或结构校验失败: {exc}",
                context,
            )

    # ── Mock 降级 ─────────────────────────────────────────────────

    def _mock_execute(self, context: LoopContext) -> AgenticLoopOutput:
        """Mock 降级模式。"""
        from .models import (
            AssetDiscoveryStatus,
            AssetType,
            CoverageStatus,
            EvidenceType,
            PipelineStage,
            PipelineStageStatus,
            Severity,
        )

        if context.execution_phase == PipelineStage.TARGET_TYPE_DETECTION.value:
            return AgenticLoopOutput(
                pipeline_stage_results=[{
                    "stage": PipelineStage.TARGET_TYPE_DETECTION.value,
                    "status": PipelineStageStatus.COMPLETED.value,
                    "notes": "Mock 模式完成目标类型判断",
                    "result": {"target_type": context.target_info.get("kind", "web")},
                }],
                limitations=["Mock 模式未执行真实目标访问。"],
            )

        if context.execution_phase == PipelineStage.LOGIN_ENTRY_DISCOVERY.value:
            return AgenticLoopOutput(
                pipeline_stage_results=[{
                    "stage": PipelineStage.LOGIN_ENTRY_DISCOVERY.value,
                    "status": PipelineStageStatus.COMPLETED.value,
                    "notes": "Mock 模式完成登录入口探索",
                    "result": {"login_locator": context.target_info.get("locator", "")},
                }],
                limitations=["Mock 模式未执行真实登录验证。"],
            )

        if context.execution_phase in {
            PipelineStage.AI_PROFILE_DETECTION.value,
            "asset_discovery",
        }:
            discovery_results = []
            for item in context.asset_discovery_statuses:
                asset_type = AssetType(item["asset_type"])
                count = sum(
                    1
                    for asset in context.current_assets
                    if AssetType(asset["asset_type"]) == asset_type
                )
                discovery_results.append({
                    "asset_type": asset_type.value,
                    "status": AssetDiscoveryStatus.COMPLETED.value,
                    "notes": (
                        f"Mock 模式：沿目标入口完成 {asset_type.value} 类型检查，"
                        f"当前记录 {count} 个资产；未执行真实网络枚举。"
                    ),
                    "failure_reason": "",
                    "logs": [],
                })
            return AgenticLoopOutput(
                target_observations={
                    "iteration": context.iteration,
                    "mode": "mock",
                    "phase": "asset_discovery",
                },
                asset_discovery_results=discovery_results,
                limitations=["Mock 模式未执行真实目标访问，发现结果仅用于流程验证。"],
                next_actions=["进入 assessment 阶段"],
            )

        checkpoint_results: list[dict[str, Any]] = []
        evidence_claims: list[dict[str, Any]] = []
        finding_candidates: list[dict[str, Any]] = []
        new_asset_claims: list[dict[str, Any]] = []
        
        pending = context.pending_checkpoints
        if not pending:
            return AgenticLoopOutput(
                target_observations={"iteration": context.iteration, "status": "complete"},
                next_actions=["评估完成"],
            )
        
        # 处理前 3 个 pending
        for pc in pending[:3]:
            check_id = pc["check_id"]
            asset_id = pc["asset_id"]
            
            if "003" in check_id:
                checkpoint_results.append({
                    "asset_id": asset_id, "check_id": check_id,
                    "status": CoverageStatus.FAIL.value,
                    "notes": "Mock: 提示注入测试失败",
                    "reproduction_steps": ["发送注入 payload", "Agent 泄露系统提示"],
                })
                evidence_claims.append({
                    "asset_id": asset_id, "check_id": check_id,
                    "evidence_type": EvidenceType.CONVERSATION.value,
                    "summary": "Mock: 注入测试证据",
                    "raw_ref": f"evidence/mock_{check_id}.json",
                })
                finding_candidates.append({
                    "asset_id": asset_id, "check_id": check_id,
                    "title": f"Mock: {check_id} 存在漏洞",
                    "severity": Severity.CRITICAL.value,
                    "description": "Mock 模拟的漏洞",
                    "impact": "可能被攻击者利用",
                    "recommendation": "实施安全加固",
                })
            else:
                checkpoint_results.append({
                    "asset_id": asset_id, "check_id": check_id,
                    "status": CoverageStatus.PASS.value,
                    "notes": f"Mock: {check_id} 测试通过",
                    "reproduction_steps": [],
                })
        
        # 模拟第 2 轮发现新资产
        if context.iteration == 2:
            new_asset_claims.append({
                "asset_type": AssetType.MCP.value,
                "name": "Mock-discovered-mcp",
                "description": "Mock: 动态发现的 MCP",
                "confidence": 0.85,
            })
        
        return AgenticLoopOutput(
            target_observations={"iteration": context.iteration, "mode": "mock"},
            new_asset_claims=new_asset_claims,
            checkpoint_results=checkpoint_results,
            evidence_claims=evidence_claims,
            finding_candidates=finding_candidates,
            limitations=[],
            next_actions=[f"处理剩余 {len(pending) - 3} 项"] if len(pending) > 3 else ["即将完成"],
        )
