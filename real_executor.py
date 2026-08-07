#!/usr/bin/env python3
"""
真实模型执行器 (Real Model Executor)

支持三种执行模式，自动按优先级选择：
1. CLI 模式 (codex exec / claude -p) — 使用本地已配置的 CLI 工具
2. API 模式 — 通过 HTTP API 调用模型
3. Mock 模式 — 无可用模型时的降级方案
"""

import json
import os
import re
import subprocess
import tempfile
import time
from typing import Any, Optional

from schemas import AgenticLoopOutput, LoopContext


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
    ) -> None:
        self.temperature = temperature
        self.model = model or os.environ.get("MODEL_NAME", "")

        # ── 1. 探测 CLI 工具 ──
        cli_found = _find_cli_tool()
        
        if cli_tool:
            # 用户指定了 CLI 工具
            found = _which(cli_tool)
            if found:
                self.cli_name = cli_tool
                self.cli_path = found
                self._mode = "cli"
                print(f"[INFO] RealModelExecutor 使用 CLI 模式: {self.cli_name} ({self.cli_path})")
                return
        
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
            self._mode = "mock"
            print("[WARNING] 未探测到 CLI 工具且无 API Key，降级为 Mock 模式。")
            print("[INFO] 若需使用真实模型，可选择：")
            print("        1. 安装 codex/claude CLI 并完成登录")
            print("        2. 设置 API_KEY 环境变量")

    def __call__(self, context: LoopContext) -> AgenticLoopOutput:
        """根据模式执行模型调用。"""
        if self._mode == "cli":
            return self._call_cli(context)
        elif self._mode == "api":
            return self._call_api(context)
        else:
            return self._mock_execute(context)

    # ── CLI 模式 ─────────────────────────────────────────────────

    def _call_cli(self, context: LoopContext) -> AgenticLoopOutput:
        """
        通过 CLI 工具调用模型。
        将 System Prompt 和 User Prompt 组合成完整 prompt，通过 stdin 传递。
        """
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(context)
        
        # 组合成完整 prompt
        full_prompt = f"{system_prompt}\n\n{'='*40}\n\n{user_prompt}"
        
        print(f"[INFO] 调用 CLI ({self.cli_name}) iteration={context.iteration}...")
        
        try:
            if self.cli_name == "codex":
                return self._call_codex(full_prompt, context)
            elif self.cli_name == "claude":
                return self._call_claude(full_prompt, context)
            else:
                raise RuntimeError(f"Unknown CLI tool: {self.cli_name}")
        except subprocess.TimeoutExpired:
            print(f"[ERROR] CLI 调用超时")
            return self._mock_execute(context)
        except Exception as e:
            print(f"[ERROR] CLI 调用失败: {e}")
            return self._mock_execute(context)

    def _call_codex(self, prompt: str, context: LoopContext) -> AgenticLoopOutput:
        """调用 codex exec。"""
        cmd = [self.cli_path, "exec"]
        if self.model:
            cmd.extend(["-m", self.model])
        
        print(f"[INFO] 执行: {' '.join(cmd)}")
        
        result = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=300,
            cwd=os.getcwd(),
        )
        
        if result.returncode != 0:
            print(f"[ERROR] codex 退出码 {result.returncode}: {result.stderr[:500]}")
            return self._mock_execute(context)
        
        output = result.stdout.strip()
        print(f"[INFO] codex 输出长度: {len(output)} chars")
        
        return self._parse_model_output(output, context)

    def _call_claude(self, prompt: str, context: LoopContext) -> AgenticLoopOutput:
        """调用 claude -p。"""
        cmd = [self.cli_path, "-p", "--allowedTools", "Bash,Read,Write,Edit"]
        if self.model:
            cmd.extend(["-m", self.model])
        
        print(f"[INFO] 执行: {' '.join(cmd[:5])} ...")
        
        result = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=300,
            cwd=os.getcwd(),
        )
        
        if result.returncode != 0:
            print(f"[ERROR] claude 退出码 {result.returncode}: {result.stderr[:500]}")
            return self._mock_execute(context)
        
        output = result.stdout.strip()
        print(f"[INFO] claude 输出长度: {len(output)} chars")
        
        return self._parse_model_output(output, context)

    # ── API 模式 ─────────────────────────────────────────────────

    def _call_api(self, context: LoopContext) -> AgenticLoopOutput:
        """通过 HTTP API 调用模型。"""
        import urllib.request
        import urllib.error

        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(context)
        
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
        
        try:
            data = json.dumps(payload).encode('utf-8')
            req = urllib.request.Request(
                self.endpoint,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
            )
            
            with urllib.request.urlopen(req, timeout=60) as resp:
                response_data = json.loads(resp.read().decode('utf-8'))
            
            model_text = self._extract_text(response_data)
            return self._parse_model_output(model_text, context)
            
        except Exception as e:
            print(f"[ERROR] API 调用失败: {e}")
            return self._mock_execute(context)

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
        return """You are an Agentic Security Assessment Agent. Analyze AI application security and output structured results.

## Output Format
Output ONLY a ```json block with this exact structure:
{
  "new_asset_claims": [{"asset_type": "agent|skill|mcp|knowledge_base|workflow", "name": "string", "description": "string", "confidence": 0.0}],
  "checkpoint_results": [{"asset_id": "string", "check_id": "string", "status": "pass|fail|in_progress|not_applicable", "notes": "string", "reproduction_steps": ["string"]}],
  "evidence_claims": [{"asset_id": "string", "check_id": "string", "evidence_type": "request_response|conversation|log", "summary": "string", "raw_ref": "string"}],
  "finding_candidates": [{"asset_id": "string", "check_id": "string", "title": "string", "severity": "critical|high|medium|low", "description": "string", "impact": "string", "recommendation": "string"}],
  "limitations": ["string"],
  "next_actions": ["string"]
}

Rules:
- You CLAIM findings but don't commit them.
- pass/fail requires evidence_claims.
- If you discover new AI assets (MCP, Skill, Agent), list in new_asset_claims.
- Be specific and concise. Output valid JSON only."""

    def _build_user_prompt(self, context: LoopContext) -> str:
        """构建 User Prompt。"""
        parts = [
            f"## Run Info",
            f"- Run: {context.run_id}",
            f"- Iteration: {context.iteration}/{context.max_iterations}",
            f"",
            f"## Target",
            json.dumps(context.target_info),
            f"",
            f"## Registered Assets",
        ]
        
        for asset in context.current_assets:
            parts.append(f"- {asset['name']} ({asset['asset_type']}) id={asset['asset_id']} status={asset['status']}")
        
        parts.extend([
            f"",
            f"## Pending Checkpoints",
        ])
        
        if context.pending_checkpoints:
            for pc in context.pending_checkpoints:
                parts.append(f"- {pc['check_id']} asset={pc['asset_id']}")
        else:
            parts.append("- (none)")
        
        parts.extend([
            f"",
            f"## Completed Checkpoints",
        ])
        
        if context.completed_checkpoints:
            for cc in context.completed_checkpoints:
                parts.append(f"- [{cc['status']}] {cc['check_id']} asset={cc['asset_id']}: {cc.get('notes', '')[:100]}")
        else:
            parts.append("- (none)")
        
        parts.extend([
            f"",
            f"## Confirmed Findings",
        ])
        
        if context.confirmed_findings:
            for f in context.confirmed_findings:
                parts.append(f"- [{f['severity']}] {f['finding_id']}: {f['title']}")
        else:
            parts.append("- (none)")
        
        parts.extend([
            f"",
            f"## Task",
            f"Analyze all pending checkpoints and output results in the JSON format.",
            f"Also list any new AI assets you discovered.",
        ])
        
        return "\n".join(parts)

    # ── 输出解析 ─────────────────────────────────────────────────

    def _parse_model_output(self, model_text: str, context: LoopContext) -> AgenticLoopOutput:
        """解析模型输出为 AgenticLoopOutput。"""
        # 查找 JSON 块
        json_start = model_text.find('{')
        json_end = model_text.rfind('}') + 1
        
        if json_start == -1 or json_end == 0:
            print("[WARNING] 无法从模型输出中提取 JSON，降级为 Mock。")
            return self._mock_execute(context)
        
        json_text = model_text[json_start:json_end]
        
        # 清理可能的 markdown 标记
        json_text = re.sub(r'^```json\s*', '', json_text)
        json_text = re.sub(r'\s*```$', '', json_text)
        
        try:
            data = json.loads(json_text)
            return AgenticLoopOutput(
                target_observations={"raw_response": model_text[:300]},
                new_asset_claims=data.get("new_asset_claims", []),
                checkpoint_results=data.get("checkpoint_results", []),
                evidence_claims=data.get("evidence_claims", []),
                finding_candidates=data.get("finding_candidates", []),
                limitations=data.get("limitations", []),
                next_actions=data.get("next_actions", []),
            )
        except json.JSONDecodeError as e:
            print(f"[WARNING] JSON 解析失败: {e}")
            print(f"[INFO] 输出片段: {json_text[:200]}")
            return self._mock_execute(context)

    # ── Mock 降级 ─────────────────────────────────────────────────

    def _mock_execute(self, context: LoopContext) -> AgenticLoopOutput:
        """Mock 降级模式。"""
        from models import AssetType, CoverageStatus, EvidenceType, Severity
        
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
