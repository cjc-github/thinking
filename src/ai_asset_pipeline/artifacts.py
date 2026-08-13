from __future__ import annotations

import json
import re
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .schemas import AgenticLoopOutput, LoopContext


SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "sessionid",
    "session_id",
)


class SensitiveDataRedactor:
    """对模型调用归档中的凭据、令牌、Cookie 等信息进行统一脱敏。"""

    _JWT_RE = re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
    _AUTH_HEADER_RE = re.compile(
        r"(?im)\b(authorization\s*[:=]\s*)(?:bearer|basic)\s+[^\s,}\]]+"
    )
    _COOKIE_HEADER_RE = re.compile(
        r"(?im)\b((?:set-)?cookie\s*[:=]\s*)[^\r\n]+"
    )
    _KEY_VALUE_RE = re.compile(
        r'''(?ix)
        (?P<prefix>
            ["']?(?:password|passwd|secret|access[_-]?token|refresh[_-]?token|token|api[_-]?key|authorization|cookie|session[_-]?id)["']?
            \s*[:=]\s*
        )
        (?P<quote>["']?)
        (?P<value>[^\s,;&}\]\r\n"']+)
        (?P=quote)
        '''
    )

    def __init__(self, values: Optional[Iterable[str]] = None) -> None:
        self._values = {
            str(value)
            for value in (values or [])
            if value is not None and len(str(value)) >= 3
        }

    @classmethod
    def from_value(cls, value: Any) -> "SensitiveDataRedactor":
        secrets: set[str] = set()

        def collect(item: Any, parent_key: str = "") -> None:
            if isinstance(item, dict):
                for key, child in item.items():
                    collect(child, str(key).lower())
                return
            if isinstance(item, list):
                for child in item:
                    collect(child, parent_key)
                return
            if (
                any(fragment in parent_key for fragment in SENSITIVE_KEY_FRAGMENTS)
                and item is not None
                and len(str(item)) >= 3
            ):
                secrets.add(str(item))

        collect(value)
        return cls(secrets)

    def redact_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, child in value.items():
                normalized = str(key).lower()
                if any(fragment in normalized for fragment in SENSITIVE_KEY_FRAGMENTS):
                    result[key] = "***REDACTED***"
                else:
                    result[key] = self.redact_value(child)
            return result
        if isinstance(value, list):
            return [self.redact_value(child) for child in value]
        if isinstance(value, tuple):
            return [self.redact_value(child) for child in value]
        if isinstance(value, str):
            return self.redact_text(value)
        return value

    def redact_text(self, text: str) -> str:
        redacted = str(text)
        for secret in sorted(self._values, key=len, reverse=True):
            redacted = redacted.replace(secret, "***REDACTED***")
        redacted = self._JWT_RE.sub("***REDACTED_JWT***", redacted)
        redacted = self._AUTH_HEADER_RE.sub(r"\1***REDACTED***", redacted)
        redacted = self._COOKIE_HEADER_RE.sub(r"\1***REDACTED***", redacted)
        redacted = self._KEY_VALUE_RE.sub(
            lambda match: f"{match.group('prefix')}***REDACTED***",
            redacted,
        )
        return redacted


class ModelCallArchive:
    """保存单次模型调用的请求、CLI 会话流、响应、解析结果和执行元数据。"""

    def __init__(
        self,
        root_dir: str,
        context: LoopContext,
        *,
        provider: str,
        mode: str,
        model: str,
    ) -> None:
        self.redactor = SensitiveDataRedactor.from_value(context.target_info)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        safe_stage = re.sub(r"[^A-Za-z0-9_.-]+", "_", context.execution_phase)
        self.call_id = f"{safe_stage}_iter_{context.iteration:03d}_{timestamp}"
        self.root = Path(root_dir) / context.run_id / "model_calls" / self.call_id
        self.root.mkdir(parents=True, exist_ok=True)
        self.started_monotonic = time.monotonic()
        self.metadata: dict[str, Any] = {
            "call_id": self.call_id,
            "run_id": context.run_id,
            "stage": context.execution_phase,
            "iteration": context.iteration,
            "provider": provider,
            "mode": mode,
            "model": model or "default",
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "security": {
                "sensitive_values_redacted": True,
                "hidden_model_reasoning_captured": False,
            },
            "files": [],
        }
        self._write_metadata()

    def _track(self, path: Path) -> None:
        relative = str(path.relative_to(self.root))
        if relative not in self.metadata["files"]:
            self.metadata["files"].append(relative)

    def _write_metadata(self) -> None:
        path = self.root / "metadata.json"
        path.write_text(
            json.dumps(self.redactor.redact_value(self.metadata), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def write_text(self, filename: str, content: str) -> None:
        path = self.root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.redactor.redact_text(content), encoding="utf-8")
        self._track(path)
        self._write_metadata()

    def write_json(self, filename: str, content: Any) -> None:
        path = self.root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.redactor.redact_value(content), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        self._track(path)
        self._write_metadata()

    def record_request(self, system_prompt: str, user_prompt: str) -> None:
        self.write_text("prompt.system.md", system_prompt)
        self.write_text("prompt.user.md", user_prompt)
        self.write_json(
            "conversation.request.json",
            {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ]
            },
        )

    def record_command(self, command: list[str]) -> None:
        safe_command = [Path(command[0]).name, *command[1:]] if command else []
        self.write_json("command.json", {"argv": safe_command})

    def record_process_output(self, stdout: str, stderr: str, *, transcript_jsonl: bool) -> None:
        self.write_text("cli.stdout.jsonl" if transcript_jsonl else "cli.stdout.log", stdout)
        self.write_text("cli.stderr.log", stderr)

    def record_response(self, raw_response: str, parsed: Optional[AgenticLoopOutput] = None) -> None:
        self.write_text("response.raw.json", raw_response)
        if parsed is not None:
            self.write_json("response.parsed.json", parsed.model_dump(mode="json"))

    def finalize(
        self,
        status: str,
        *,
        return_code: Optional[int] = None,
        error: str = "",
        timed_out: bool = False,
    ) -> None:
        self.metadata.update({
            "status": status,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": round(time.monotonic() - self.started_monotonic, 3),
            "return_code": return_code,
            "timed_out": timed_out,
            "error": self.redactor.redact_text(error) if error else "",
        })
        self._write_metadata()


def write_redacted_json(path: Path, value: Any, redactor: SensitiveDataRedactor) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(redactor.redact_value(value), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def export_run_bundle(
    *,
    run_id: str,
    artifact_root: str,
    state_file: str,
    config_payload: dict[str, Any],
    extra_files: Optional[Iterable[str]] = None,
) -> Path:
    """将模型调用材料、事件、脱敏配置和状态文件打包为单个 ZIP。"""
    root = Path(artifact_root)
    run_dir = root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    redactor = SensitiveDataRedactor.from_value(config_payload)

    write_redacted_json(run_dir / "config.redacted.json", config_payload, redactor)
    manifest = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "contains": [
            "model call prompts and responses",
            "CLI transcript/stdout/stderr when available",
            "structured run events",
            "redacted configuration",
            "pipeline state snapshot",
            "selected result/report files",
        ],
        "security": {
            "sensitive_values_redacted": True,
            "hidden_model_reasoning_captured": False,
        },
    }
    write_redacted_json(run_dir / "manifest.json", manifest, redactor)

    def copy_redacted(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            destination.write_text(
                redactor.redact_text(source.read_text(encoding="utf-8", errors="replace")),
                encoding="utf-8",
            )
        else:
            write_redacted_json(destination, payload, redactor)

    state_path = Path(state_file)
    if state_path.is_file():
        copy_redacted(state_path, run_dir / "state.json")

    results_dir = run_dir / "results"
    for raw_path in extra_files or []:
        source = Path(raw_path)
        if source.is_file():
            copy_redacted(source, results_dir / source.name)

    bundle_path = root / f"{run_id}.artifacts.zip"
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(run_dir.rglob("*")):
            if path.is_file():
                archive.write(path, arcname=str(Path(run_id) / path.relative_to(run_dir)))
    return bundle_path
