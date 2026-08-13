from __future__ import annotations

import json
import zipfile
from pathlib import Path

from ai_asset_pipeline.artifacts import (
    ModelCallArchive,
    SensitiveDataRedactor,
    export_run_bundle,
)
from ai_asset_pipeline.real_executor import RealModelExecutor
from ai_asset_pipeline.schemas import AgenticLoopOutput, LoopContext


def _context(secret: str = "super-secret-password") -> LoopContext:
    return LoopContext(
        run_id="run_artifact_test",
        iteration=1,
        execution_phase="login_entry_discovery",
        target_info={
            "locator": "http://example.test/",
            "auth": {
                "type": "username_password",
                "username": "admin",
                "password": secret,
            },
        },
    )


def test_model_call_archive_saves_redacted_conversation_and_outputs(tmp_path: Path) -> None:
    secret = "super-secret-password"
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.signature123"
    context = _context(secret)
    archive = ModelCallArchive(
        str(tmp_path),
        context,
        provider="claude",
        mode="cli",
        model="test-model",
    )
    archive.record_request(
        "system prompt",
        f'login with {{"username":"admin","password":"{secret}"}}',
    )
    archive.record_command(["/usr/bin/claude", "-p", "--verbose"])
    archive.record_process_output(
        json.dumps({
            "type": "tool_result",
            "content": f"Authorization: Bearer {jwt}",
        }),
        f"password={secret}",
        transcript_jsonl=True,
    )
    parsed = AgenticLoopOutput(
        pipeline_stage_results=[{
            "stage": "login_entry_discovery",
            "status": "completed",
            "result": {"session_established": True},
        }]
    )
    archive.record_response(
        json.dumps({"accessToken": jwt, "status": "ok"}),
        parsed,
    )
    archive.finalize("completed", return_code=0)

    combined = "\n".join(
        path.read_text(encoding="utf-8")
        for path in archive.root.rglob("*")
        if path.is_file()
    )
    assert secret not in combined
    assert jwt not in combined
    assert "***REDACTED***" in combined or "***REDACTED_JWT***" in combined
    metadata = json.loads((archive.root / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["status"] == "completed"
    assert "prompt.user.md" in metadata["files"]
    assert "cli.stdout.jsonl" in metadata["files"]
    assert "response.parsed.json" in metadata["files"]


def test_export_run_bundle_contains_state_events_and_model_calls(tmp_path: Path) -> None:
    artifact_root = tmp_path / "runs"
    context = _context()
    archive = ModelCallArchive(
        str(artifact_root),
        context,
        provider="codex",
        mode="cli",
        model="",
    )
    archive.record_request("system", "user")
    archive.record_response("{}", AgenticLoopOutput())
    archive.finalize("completed", return_code=0)

    run_dir = artifact_root / context.run_id
    (run_dir / "events.jsonl").write_text('{"event":"done"}\n', encoding="utf-8")
    state_file = tmp_path / "state.json"
    state_file.write_text('{"run_id":"run_artifact_test"}', encoding="utf-8")
    result_file = tmp_path / "result.json"
    result_file.write_text('{"ok":true}', encoding="utf-8")

    bundle = export_run_bundle(
        run_id=context.run_id,
        artifact_root=str(artifact_root),
        state_file=str(state_file),
        config_payload={
            "target_locator": "http://example.test/",
            "auth": {"username": "admin", "password": "super-secret-password"},
        },
        extra_files=[str(result_file)],
    )

    assert bundle.is_file()
    with zipfile.ZipFile(bundle) as zipped:
        names = set(zipped.namelist())
        prefix = f"{context.run_id}/"
        assert prefix + "manifest.json" in names
        assert prefix + "config.redacted.json" in names
        assert prefix + "events.jsonl" in names
        assert prefix + "state.json" in names
        assert prefix + "results/result.json" in names
        assert any("model_calls/" in name and name.endswith("metadata.json") for name in names)
        config_text = zipped.read(prefix + "config.redacted.json").decode("utf-8")
        assert "super-secret-password" not in config_text
        assert "***REDACTED***" in config_text


def test_redactor_removes_cookie_authorization_and_password() -> None:
    redactor = SensitiveDataRedactor(["known-secret"])
    text = (
        "password=known-secret\n"
        "Authorization: Bearer abc.def.ghi\n"
        "Set-Cookie: session=secret-cookie; HttpOnly\n"
    )
    safe = redactor.redact_text(text)
    assert "known-secret" not in safe
    assert "abc.def.ghi" not in safe
    assert "secret-cookie" not in safe


def test_model_prompt_uses_auth_metadata_but_not_secret_values() -> None:
    password = "prompt-password-value"
    token = "prompt-token-value"
    cookie = "session=prompt-cookie-value"
    context = LoopContext(
        run_id="run_prompt_redaction",
        iteration=1,
        execution_phase="ai_profile_detection",
        target_info={
            "locator": "http://example.test/",
            "auth": {
                "type": "username_password",
                "username": "admin",
                "password": password,
                "login_url": "/api/auth/login",
            },
            "_runtime_auth_env": {
                "AI_ASSET_AUTH_HEADER_VALUE": f"Bearer {token}",
                "AI_ASSET_AUTH_COOKIE": cookie,
            },
        },
    )
    executor = object.__new__(RealModelExecutor)
    prompt = executor._build_user_prompt(context)
    runtime_env = executor._runtime_environment(context)

    assert password not in prompt
    assert token not in prompt
    assert cookie not in prompt
    assert '"password_provided": true' in prompt
    assert runtime_env["AI_ASSET_AUTH_HEADER_VALUE"] == f"Bearer {token}"
    assert runtime_env["AI_ASSET_AUTH_COOKIE"] == cookie
