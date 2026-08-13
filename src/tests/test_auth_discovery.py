from __future__ import annotations

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from ai_asset_pipeline.auth import (
    AccessCheckResult,
    AccessCheckStatus,
    AuthValidationResult,
    AuthValidationStatus,
    AuthValidator,
    SessionLease,
)
from ai_asset_pipeline.loop_runner import AssessmentLoopRunner, Supervisor
from ai_asset_pipeline.models import (
    AccessLoginRequest,
    AccessLoginResponse,
    AccessProfileStatus,
    AccessSessionVerification,
    AssetDiscoveryStatus,
    AssetType,
    EventType,
    PipelineStage,
    PipelineStageStatus,
    TargetAccessProfile,
)
from ai_asset_pipeline.schemas import AgenticLoopOutput, LoopContext
from ai_asset_pipeline.session import LoginAttemptStatus, SessionManager
from ai_asset_pipeline.state import StateManager


class _LoginHandler(BaseHTTPRequestHandler):
    server_version = "AuthValidationTest/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    @staticmethod
    def _login_page(message: str = "") -> bytes:
        return f"""<!doctype html>
        <html><body>{message}
        <form method="post" action="/login">
          <input type="hidden" name="csrf" value="test-csrf">
          <input type="text" name="username">
          <input type="password" name="password">
          <button type="submit">Login</button>
        </form></body></html>""".encode()

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/dashboard":
            if "session=valid" not in self.headers.get("Cookie", ""):
                self.send_response(401)
                self.end_headers()
                return
            body = b"<html><body>Dashboard <a href='/logout'>Logout</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        body = self._login_page()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        fields = urllib.parse.parse_qs(self.rfile.read(length).decode())
        if (
            self.path == "/login"
            and fields.get("username") == ["admin"]
            and fields.get("password") == ["correct-password"]
            and fields.get("csrf") == ["test-csrf"]
        ):
            self.send_response(302)
            self.send_header("Location", "/dashboard")
            self.send_header("Set-Cookie", "session=valid; HttpOnly")
            self.end_headers()
            return

        body = self._login_page("Invalid username or password")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _start_login_server() -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoginHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    return server, thread, url


def _auth_required(_: dict) -> AccessCheckResult:
    return AccessCheckResult(
        status=AccessCheckStatus.AUTH_REQUIRED,
        message="login required",
        entrypoint="http://example.test/login",
        http_status=401,
        final_url="http://example.test/login",
        auth_signals=["http_401"],
    )


def test_access_checker_detects_login_restriction() -> None:
    server, thread, target_url = _start_login_server()
    try:
        result = AuthValidator(request_timeout_seconds=2).check_access({
            "locator": target_url,
        })
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert result.status == AccessCheckStatus.AUTH_REQUIRED
    assert "password_form_detected" in result.auth_signals
    assert result.diagnostic_payload["content_type"].startswith("text/html")


def test_auth_validator_accepts_valid_form_credentials_and_rejects_invalid() -> None:
    server, thread, target_url = _start_login_server()
    try:
        validator = AuthValidator(request_timeout_seconds=2)
        valid = validator.validate({
            "locator": target_url,
            "auth": {"username": "admin", "password": "correct-password"},
        })
        invalid = validator.validate({
            "locator": target_url,
            "auth": {"username": "admin", "password": "wrong-password"},
        })
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert valid.status == AuthValidationStatus.VALID
    assert valid.session_established is True
    assert valid.entrypoint.endswith("/login")
    assert "correct-password" not in str(valid.to_public_dict())
    assert invalid.status == AuthValidationStatus.INVALID
    assert invalid.session_established is False
    assert "wrong-password" not in str(invalid.to_public_dict())


def test_login_stage_skips_model_when_provided_auth_is_valid() -> None:
    state = StateManager("run_valid_auth", "target_valid_auth")
    model_calls: list[str] = []

    def model_executor(context: LoopContext) -> AgenticLoopOutput:
        model_calls.append(context.execution_phase)
        raise AssertionError("valid credentials must not invoke the model")

    def valid_auth(_: dict) -> AuthValidationResult:
        return AuthValidationResult(
            status=AuthValidationStatus.VALID,
            auth_type="username_password",
            message="credentials accepted",
            entrypoint="http://example.test/login",
            http_status=200,
            final_url="http://example.test/dashboard",
            session_established=True,
        )

    runner = AssessmentLoopRunner(
        run_id=state.run_id,
        target_id=state.target_id,
        state=state,
        supervisor=Supervisor(state),
        model_executor=model_executor,
        target_info={
            "locator": "http://example.test/",
            "auth": {"username": "admin", "password": "secret"},
        },
        auth_validator=valid_auth,
        access_checker=_auth_required,
        enabled_stages=[PipelineStage.LOGIN_ENTRY_DISCOVERY],
    )
    summary = runner.run()

    stage = state.get_pipeline_stage(PipelineStage.LOGIN_ENTRY_DISCOVERY)
    assert model_calls == []
    assert summary["iterations"] == 0
    assert stage.status == PipelineStageStatus.COMPLETED
    assert stage.result["auth_validation"]["status"] == "valid"
    assert stage.result["model_fallback_used"] is False
    assert stage.result["session_established"] is True
    event_types = [event.event_type for event in state.get_events()]
    assert EventType.AUTH_VALIDATION_STARTED in event_types
    assert EventType.AUTH_VALIDATION_COMPLETED in event_types
    assert EventType.LOGIN_MODEL_FALLBACK not in event_types


def test_login_stage_uses_model_after_invalid_auth() -> None:
    state = StateManager("run_invalid_auth", "target_invalid_auth")
    observed_contexts: list[LoopContext] = []

    def model_executor(context: LoopContext) -> AgenticLoopOutput:
        observed_contexts.append(context)
        return AgenticLoopOutput(pipeline_stage_results=[{
            "stage": PipelineStage.LOGIN_ENTRY_DISCOVERY.value,
            "status": PipelineStageStatus.COMPLETED.value,
            "notes": "model discovered the login API after credential validation failed",
            "result": {
                "model_fallback_used": False,
                "auth_validation": {"status": "valid", "valid": True},
                "entrypoints": [{
                    "locator": "http://example.test/api/login",
                    "method": "POST",
                    "auth_type": "username_password",
                }],
                "credential_validation_status": "invalid",
                "session_established": False,
                "failure_reason": "provided credential was rejected",
            },
        }])

    def invalid_auth(_: dict) -> AuthValidationResult:
        return AuthValidationResult(
            status=AuthValidationStatus.INVALID,
            auth_type="username_password",
            message="credentials rejected",
            entrypoint="http://example.test/login",
            http_status=401,
        )

    runner = AssessmentLoopRunner(
        run_id=state.run_id,
        target_id=state.target_id,
        state=state,
        supervisor=Supervisor(state),
        model_executor=model_executor,
        target_info={
            "locator": "http://example.test/",
            "auth": {"username": "admin", "password": "bad-secret"},
        },
        auth_validator=invalid_auth,
        access_checker=_auth_required,
        max_iterations=1,
        enabled_stages=[PipelineStage.LOGIN_ENTRY_DISCOVERY],
    )
    summary = runner.run()

    stage = state.get_pipeline_stage(PipelineStage.LOGIN_ENTRY_DISCOVERY)
    assert summary["iterations"] == 1
    assert len(observed_contexts) == 1
    assert observed_contexts[0].target_info["auth_validation"]["status"] == "invalid"
    assert stage.status == PipelineStageStatus.COMPLETED
    assert stage.result["auth_validation"]["status"] == "invalid"
    assert stage.result["model_fallback_used"] is True
    assert stage.result["entrypoints"][0]["locator"].endswith("/api/login")
    assert stage.result["final_conclusion"]["category"] == "normal"
    assert stage.result["final_conclusion"]["code"] == "credential_rejected"
    event_types = [event.event_type for event in state.get_events()]
    assert EventType.AUTH_VALIDATION_FAILED in event_types
    assert EventType.LOGIN_MODEL_FALLBACK in event_types


def test_login_stage_without_auth_goes_directly_to_model_discovery() -> None:
    state = StateManager("run_no_auth", "target_no_auth")
    model_calls: list[str] = []

    def model_executor(context: LoopContext) -> AgenticLoopOutput:
        model_calls.append(context.target_info["auth_validation"]["status"])
        return AgenticLoopOutput(pipeline_stage_results=[{
            "stage": PipelineStage.LOGIN_ENTRY_DISCOVERY.value,
            "status": PipelineStageStatus.COMPLETED.value,
            "notes": "public login entry discovered",
            "result": {
                "model_fallback_used": True,
                "entrypoints": [{"locator": "http://example.test/login"}],
                "supported_auth_methods": ["username_password", "token"],
            },
        }])

    runner = AssessmentLoopRunner(
        run_id=state.run_id,
        target_id=state.target_id,
        state=state,
        supervisor=Supervisor(state),
        model_executor=model_executor,
        target_info={"locator": "http://example.test/", "auth": {}},
        access_checker=_auth_required,
        max_iterations=1,
        enabled_stages=[PipelineStage.LOGIN_ENTRY_DISCOVERY],
    )
    runner.run()

    stage = state.get_pipeline_stage(PipelineStage.LOGIN_ENTRY_DISCOVERY)
    assert model_calls == ["not_provided"]
    assert stage.status == PipelineStageStatus.COMPLETED
    assert stage.result["auth_validation"]["provided"] is False
    assert stage.result["model_fallback_used"] is True


def test_login_stage_without_access_restriction_finishes_without_model() -> None:
    state = StateManager("run_public_target", "target_public_target")
    model_called = False

    def model_executor(_: LoopContext) -> AgenticLoopOutput:
        nonlocal model_called
        model_called = True
        raise AssertionError("public target must not invoke the model")

    def public_access(_: dict) -> AccessCheckResult:
        return AccessCheckResult(
            status=AccessCheckStatus.NO_AUTH_REQUIRED,
            message="public target",
            entrypoint="http://example.test/",
            http_status=200,
            final_url="http://example.test/",
        )

    runner = AssessmentLoopRunner(
        run_id=state.run_id,
        target_id=state.target_id,
        state=state,
        supervisor=Supervisor(state),
        model_executor=model_executor,
        target_info={
            "locator": "http://example.test/",
            "auth": {"username": "unused", "password": "unused"},
        },
        access_checker=public_access,
        enabled_stages=[PipelineStage.LOGIN_ENTRY_DISCOVERY],
    )
    summary = runner.run()

    stage = state.get_pipeline_stage(PipelineStage.LOGIN_ENTRY_DISCOVERY)
    assert model_called is False
    assert summary["iterations"] == 0
    assert stage.status == PipelineStageStatus.COMPLETED
    assert stage.result["access_check"]["status"] == "no_auth_required"
    assert stage.result["auth_validation"]["status"] == "not_required"
    assert stage.result["model_fallback_used"] is False
    assert stage.result["final_conclusion"]["code"] == "no_auth_required"
    assert stage.result["final_conclusion"]["security_assessment"] == "not_evaluated"


class _JsonLoginHandler(BaseHTTPRequestHandler):
    server_version = "JsonAuthValidationTest/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def _json_response(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/auth/me":
            self.server.verify_count += 1
            if self.headers.get("Authorization") == "Bearer test-access-token":
                self._json_response(200, {"username": "admin", "role": "administrator"})
            else:
                self._json_response(401, {"error": "unauthorized"})
            return
        self._json_response(401, {"error": "authentication required"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/auth/login":
            self._json_response(404, {"error": "not found"})
            return
        self.server.login_count += 1
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            payload = {}
        if payload == {"username": "admin", "password": "correct-json-password"}:
            self._json_response(200, {
                "accessToken": "test-access-token",
                "tokenType": "Bearer",
                "expiresIn": self.server.expires_in,
            })
        else:
            self._json_response(401, {"error": "invalid username or password"})


def _start_json_login_server(
    *, expires_in: float = 3600,
) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _JsonLoginHandler)
    server.login_count = 0
    server.verify_count = 0
    server.expires_in = expires_in
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/"
    return server, thread, base_url


def _json_target(base_url: str, password: str = "correct-json-password") -> dict:
    return {
        "locator": base_url,
        "auth": {
            "type": "username_password",
            "username": "admin",
            "password": password,
            "login_url": "/api/auth/login",
            "login_method": "POST",
            "request_format": "json",
            "username_field": "username",
            "password_field": "password",
            "token_field": "accessToken",
            "token_type_field": "tokenType",
            "expires_in_field": "expiresIn",
            "verify_url": "/api/auth/me",
            "verify_method": "GET",
            "verify_header": "Authorization",
            "verify_scheme": "Bearer",
        },
    }


def _json_access_profile(base_url: str) -> TargetAccessProfile:
    return TargetAccessProfile(
        status=AccessProfileStatus.DISCOVERED,
        target_origin=base_url.rstrip("/"),
        auth_method="username_password_json",
        login_request=AccessLoginRequest(
            url=urllib.parse.urljoin(base_url, "/api/auth/login"),
            method="POST",
            content_type="application/json",
            request_format="json",
            username_field="username",
            password_field="password",
        ),
        login_response=AccessLoginResponse(
            success_status_codes=[200],
            token_field="accessToken",
            token_type_field="tokenType",
            expires_in_field="expiresIn",
        ),
        session_verification=AccessSessionVerification(
            url=urllib.parse.urljoin(base_url, "/api/auth/me"),
            method="GET",
            header_name="Authorization",
            scheme="Bearer",
            success_status_codes=[200],
        ),
        source="test",
    )


def test_json_api_login_is_deterministic_and_public_result_is_secret_free() -> None:
    server, thread, base_url = _start_json_login_server()
    try:
        validator = AuthValidator(request_timeout_seconds=2)
        valid = validator.validate(_json_target(base_url))
        invalid = validator.validate(_json_target(base_url, "wrong-json-password"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert valid.status == AuthValidationStatus.VALID
    assert valid.auth_type == "username_password_json"
    assert valid.session_established is True
    assert valid.session_lease is not None
    assert valid.session_lease.auth_headers == {
        "Authorization": "Bearer test-access-token"
    }
    assert valid.access_profile is not None
    assert valid.access_profile.status == AccessProfileStatus.VERIFIED
    assert invalid.status == AuthValidationStatus.INVALID
    public_text = json.dumps(valid.to_public_dict(), ensure_ascii=False)
    assert "correct-json-password" not in public_text
    assert "test-access-token" not in public_text
    assert "***REDACTED***" in public_text


def test_access_profile_snapshot_round_trip_does_not_persist_session_secrets(
    tmp_path: Path,
) -> None:
    profile = _json_access_profile("http://127.0.0.1:18080/")
    profile.status = AccessProfileStatus.VERIFIED
    state = StateManager("run_profile_snapshot", "target_profile_snapshot")
    state.save_access_profile(profile)
    snapshot_path = tmp_path / "ai_asset_pipeline.state.json"
    state.save_snapshot(str(snapshot_path))

    snapshot_text = snapshot_path.read_text(encoding="utf-8")
    assert "password-value" not in snapshot_text
    assert "token-value" not in snapshot_text
    assert "Authorization: Bearer" not in snapshot_text

    restored = StateManager.load_snapshot(str(snapshot_path))
    restored_profile = restored.get_access_profile()
    assert restored_profile is not None
    assert restored_profile.auth_method == "username_password_json"
    assert restored_profile.login_request.url.endswith("/api/auth/login")
    assert restored_profile.session_verification.url.endswith("/api/auth/me")
    assert EventType.ACCESS_PROFILE_LOADED in {
        event.event_type for event in restored.get_events()
    }


def test_session_manager_reuses_active_session_without_reposting_login() -> None:
    server, thread, base_url = _start_json_login_server()
    try:
        state = StateManager("run_session_reuse", "target_session_reuse")
        manager = SessionManager(AuthValidator(request_timeout_seconds=2), state)
        target = _json_target(base_url)
        profile = _json_access_profile(base_url)

        first = manager.ensure_session(target, profile)
        second = manager.ensure_session(target, profile)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert first.ready is True
    assert first.reused is False
    assert second.ready is True
    assert second.reused is True
    assert server.login_count == 1
    assert server.verify_count == 2
    event_types = [event.event_type for event in state.get_events()]
    assert EventType.SESSION_CREATED in event_types
    assert EventType.SESSION_REUSED in event_types


def test_session_manager_suppresses_same_failed_protocol_even_after_status_change() -> None:
    server, thread, base_url = _start_json_login_server()
    try:
        state = StateManager("run_login_suppressed", "target_login_suppressed")
        manager = SessionManager(AuthValidator(request_timeout_seconds=2), state)
        target = _json_target(base_url, "wrong-json-password")
        profile = _json_access_profile(base_url)

        first = manager.ensure_session(target, profile)
        assert profile.status == AccessProfileStatus.INVALID
        second = manager.ensure_session(target, profile)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert first.ready is False
    assert second.ready is False
    assert second.suppressed is True
    assert server.login_count == 1
    records = manager.get_attempt_records()
    assert len(records) == 1
    assert records[0].status == LoginAttemptStatus.FAILED
    assert records[0].attempt_count == 1
    assert EventType.LOGIN_ATTEMPT_SUPPRESSED in {
        event.event_type for event in state.get_events()
    }


def test_expired_session_is_refreshed_with_one_new_login() -> None:
    server, thread, base_url = _start_json_login_server()
    try:
        state = StateManager("run_session_refresh", "target_session_refresh")
        manager = SessionManager(AuthValidator(request_timeout_seconds=2), state)
        target = _json_target(base_url)
        profile = _json_access_profile(base_url)

        first = manager.ensure_session(target, profile)
        assert first.lease is not None
        first.lease.expires_at = time.time() - 1
        refreshed = manager.ensure_session(target, profile)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert first.ready is False  # lease was explicitly expired after the first login
    assert refreshed.ready is True
    assert refreshed.reused is False
    assert server.login_count == 2
    event_types = [event.event_type for event in state.get_events()]
    assert EventType.SESSION_EXPIRED in event_types
    assert EventType.SESSION_REFRESHED in event_types


def test_login_and_ai_profile_share_one_runtime_session_without_duplicate_login() -> None:
    server, thread, base_url = _start_json_login_server()
    try:
        state = StateManager("run_login_ai_handoff", "target_login_ai_handoff")
        observed_contexts: list[LoopContext] = []

        def model_executor(context: LoopContext) -> AgenticLoopOutput:
            observed_contexts.append(context)
            assert context.execution_phase == PipelineStage.AI_PROFILE_DETECTION.value
            return AgenticLoopOutput(asset_discovery_results=[{
                "asset_type": asset_type.value,
                "status": AssetDiscoveryStatus.COMPLETED.value,
                "notes": f"checked {asset_type.value}",
            } for asset_type in AssetType])

        runner = AssessmentLoopRunner(
            run_id=state.run_id,
            target_id=state.target_id,
            state=state,
            supervisor=Supervisor(state),
            model_executor=model_executor,
            target_info=_json_target(base_url),
            enabled_stages=[
                PipelineStage.LOGIN_ENTRY_DISCOVERY,
                PipelineStage.AI_PROFILE_DETECTION,
            ],
            max_iterations=1,
            login_discovery_options={"request_timeout_seconds": 2},
        )
        summary = runner.run()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert summary["asset_discovery_complete"] is True
    assert server.login_count == 1
    assert len(observed_contexts) == 1
    handoff = observed_contexts[0].target_info["access_handoff"]
    assert handoff["status"] == "ready"
    assert handoff["session_reused"] is True
    assert state.get_access_profile() is not None
    assert state.get_access_profile().status == AccessProfileStatus.VERIFIED
    event_types = [event.event_type for event in state.get_events()]
    assert EventType.ACCESS_PROFILE_SAVED in event_types
    assert EventType.SESSION_REUSED in event_types


def test_separate_stage_runs_share_access_profile_through_one_state_file(
    tmp_path: Path,
) -> None:
    server, thread, base_url = _start_json_login_server()
    state_file = tmp_path / "ai_asset_pipeline.state.json"
    try:
        login_state = StateManager("run_shared_state", "target_shared_state")

        def login_model_must_not_run(_: LoopContext) -> AgenticLoopOutput:
            raise AssertionError("deterministic JSON login must not call the model")

        login_runner = AssessmentLoopRunner(
            run_id=login_state.run_id,
            target_id=login_state.target_id,
            state=login_state,
            supervisor=Supervisor(login_state),
            model_executor=login_model_must_not_run,
            target_info=_json_target(base_url),
            enabled_stages=[PipelineStage.LOGIN_ENTRY_DISCOVERY],
            state_file=str(state_file),
            login_discovery_options={"request_timeout_seconds": 2},
        )
        login_runner.run()

        restored = StateManager.load_snapshot(str(state_file))
        observed: list[LoopContext] = []

        def ai_executor(context: LoopContext) -> AgenticLoopOutput:
            observed.append(context)
            return AgenticLoopOutput(asset_discovery_results=[{
                "asset_type": asset_type.value,
                "status": AssetDiscoveryStatus.COMPLETED.value,
                "notes": f"checked {asset_type.value}",
            } for asset_type in AssetType])

        ai_runner = AssessmentLoopRunner(
            run_id=restored.run_id,
            target_id=restored.target_id,
            state=restored,
            supervisor=Supervisor(restored),
            model_executor=ai_executor,
            target_info=_json_target(base_url),
            enabled_stages=[PipelineStage.AI_PROFILE_DETECTION],
            state_file=str(state_file),
            max_iterations=1,
            login_discovery_options={"request_timeout_seconds": 2},
        )
        ai_runner.run()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert state_file.is_file()
    assert server.login_count == 2  # 两个 Python 进程语义：第二阶段仅确定性重建会话
    assert len(observed) == 1
    assert observed[0].target_info["access_handoff"]["status"] == "ready"
    assert restored.get_access_profile() is not None
    assert restored.get_access_profile().status == AccessProfileStatus.VERIFIED
    assert EventType.LOGIN_MODEL_FALLBACK not in {
        event.event_type for event in restored.get_events()
    }


def test_local_stage_configs_use_one_shared_state_file() -> None:
    login_config = json.loads(
        (SRC_ROOT / "configs/login_entry_discovery.local.json").read_text(
            encoding="utf-8"
        )
    )
    profile_config = json.loads(
        (SRC_ROOT / "configs/ai_profile_detection.local.json").read_text(
            encoding="utf-8"
        )
    )

    assert login_config["state_file"] == profile_config["state_file"]
    assert login_config["resume_state"] is False
    assert profile_config["resume_state"] is True
