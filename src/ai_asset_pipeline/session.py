from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from .auth import (
    AuthValidationResult,
    AuthValidationStatus,
    AuthValidator,
    SessionLease,
    SessionStatus,
)
from .models import (
    AccessProfileStatus,
    EventLevel,
    EventType,
    TargetAccessProfile,
)
from .state import StateManager


class LoginAttemptStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    SUPPRESSED = "suppressed"


@dataclass
class LoginAttemptRecord:
    key: str
    status: LoginAttemptStatus = LoginAttemptStatus.IN_PROGRESS
    attempt_count: int = 0
    failure_category: str = ""
    message: str = ""
    started_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None


@dataclass
class EnsureSessionResult:
    validation: AuthValidationResult
    lease: Optional[SessionLease] = None
    reused: bool = False
    suppressed: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.validation.valid and self.lease and self.lease.active)


class SessionManager:
    """统一管理确定性登录、进程内会话复用和重复尝试抑制。"""

    def __init__(
        self,
        validator: AuthValidator,
        state: Optional[StateManager] = None,
    ) -> None:
        self.validator = validator
        self.state = state
        self._lease: Optional[SessionLease] = None
        self._attempts: dict[str, LoginAttemptRecord] = {}
        self._last_results: dict[str, AuthValidationResult] = {}
        self._lock = threading.RLock()

    @property
    def active_lease(self) -> Optional[SessionLease]:
        if self._lease is None:
            return None
        if not self._lease.active:
            self._emit(
                EventType.SESSION_EXPIRED,
                EventLevel.WARNING,
                "运行时登录会话已过期",
            )
            return None
        return self._lease

    def _emit(
        self,
        event_type: EventType,
        level: EventLevel,
        message: str,
        **metadata: Any,
    ) -> None:
        if self.state is not None:
            self.state._emit_event(event_type, level=level, message=message, **metadata)

    @staticmethod
    def _attempt_key(
        target_info: dict[str, Any],
        profile: Optional[TargetAccessProfile],
    ) -> str:
        locator = str(target_info.get("locator") or "")
        if profile is not None:
            # 去掉 status/source/timestamp 等生命周期字段，只以登录协议结构生成键。
            # 否则一次失败把 profile.status 改为 invalid 后，下一次会生成新键，
            # 从而绕过“同一协议本轮只尝试一次”的抑制逻辑。
            protocol = {
                "version": profile.version,
                "target_origin": profile.target_origin,
                "auth_method": profile.auth_method,
                "login_request": (
                    profile.login_request.model_dump(mode="json")
                    if profile.login_request is not None
                    else None
                ),
                "login_response": (
                    profile.login_response.model_dump(mode="json")
                    if profile.login_response is not None
                    else None
                ),
                "session_verification": (
                    profile.session_verification.model_dump(mode="json")
                    if profile.session_verification is not None
                    else None
                ),
            }
        else:
            auth = target_info.get("auth") or {}
            protocol = {
                "type": auth.get("type") or auth.get("method"),
                "login_url": auth.get("login_url"),
                "verify_url": auth.get("verify_url"),
                "request_format": auth.get("request_format"),
                "username_field": auth.get("username_field"),
                "password_field": auth.get("password_field"),
                "token_field": auth.get("token_field"),
            }
        raw = json.dumps(
            {"locator": locator, "protocol": protocol},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def adopt_validation(self, result: AuthValidationResult) -> None:
        """接收外部/测试注入的验证结果。"""
        if not result.valid:
            return
        lease = result.session_lease
        if lease is None and result.session_established:
            lease = SessionLease()
        if lease is not None:
            if self._lease is lease:
                return
            self._lease = lease
            self._emit(
                EventType.SESSION_CREATED,
                EventLevel.INFO,
                "已从认证验证结果创建运行时会话",
            )

    def ensure_session(
        self,
        target_info: dict[str, Any],
        profile: Optional[TargetAccessProfile] = None,
        *,
        force_retry: bool = False,
    ) -> EnsureSessionResult:
        """优先复用会话，其次按 AccessProfile 确定性登录，并抑制重复失败。"""
        with self._lock:
            current = self.active_lease
            if current is not None:
                verified = True
                if profile is not None:
                    verified = self.validator.verify_session(target_info, profile, current)
                if verified:
                    self._emit(
                        EventType.SESSION_REUSED,
                        EventLevel.INFO,
                        "复用已建立的运行时登录会话，未重复提交登录",
                        profile_version=(profile.version if profile else current.profile_version),
                    )
                    return EnsureSessionResult(
                        validation=AuthValidationResult(
                            status=AuthValidationStatus.VALID,
                            auth_type=(profile.auth_method if profile else "session"),
                            message="运行时登录会话仍然有效，已直接复用",
                            session_established=True,
                            access_profile=profile,
                            session_lease=current,
                        ),
                        lease=current,
                        reused=True,
                    )
                current.status = SessionStatus.INVALID
                self._lease = None
                self._emit(
                    EventType.SESSION_EXPIRED,
                    EventLevel.WARNING,
                    "现有运行时会话校验失败，将按已知登录协议刷新",
                )

            key = self._attempt_key(target_info, profile)
            previous = self._attempts.get(key)
            if (
                previous is not None
                and previous.status in {
                    LoginAttemptStatus.FAILED,
                    LoginAttemptStatus.TIMED_OUT,
                    LoginAttemptStatus.IN_PROGRESS,
                }
                and not force_retry
            ):
                previous_result = self._last_results.get(key) or AuthValidationResult(
                    status=AuthValidationStatus.INCONCLUSIVE,
                    auth_type=(profile.auth_method if profile else "configured"),
                    message="相同登录协议在本轮运行中已经失败，已抑制重复尝试",
                )
                self._emit(
                    EventType.LOGIN_ATTEMPT_SUPPRESSED,
                    EventLevel.WARNING,
                    "相同登录协议在本轮运行中已经尝试，已阻止重复登录",
                    attempt_status=previous.status.value,
                    attempt_count=previous.attempt_count,
                )
                return EnsureSessionResult(
                    validation=previous_result,
                    suppressed=True,
                )

            attempt = previous or LoginAttemptRecord(key=key)
            attempt.status = LoginAttemptStatus.IN_PROGRESS
            attempt.attempt_count += 1
            attempt.started_at = time.time()
            self._attempts[key] = attempt
            self._emit(
                EventType.DETERMINISTIC_RELOGIN_STARTED,
                EventLevel.INFO,
                "开始按照已知登录协议建立运行时会话",
                access_profile_available=profile is not None,
                attempt_count=attempt.attempt_count,
            )

            try:
                if profile is not None:
                    result = self.validator.validate_with_access_profile(target_info, profile)
                else:
                    result = self.validator.validate(target_info)
            except Exception as exc:
                result = AuthValidationResult(
                    status=AuthValidationStatus.ERROR,
                    auth_type=(profile.auth_method if profile else "configured"),
                    message="确定性登录发生异常",
                    logs=[f"{type(exc).__name__}: {exc}"],
                    access_profile=profile,
                )

            self._last_results[key] = result
            attempt.completed_at = time.time()
            if result.valid:
                attempt.status = LoginAttemptStatus.SUCCEEDED
                lease = result.session_lease
                if lease is None and result.session_established:
                    lease = SessionLease(
                        profile_version=(result.access_profile or profile).version
                        if (result.access_profile or profile)
                        else 1
                    )
                self._lease = lease
                if lease is not None:
                    event_type = (
                        EventType.SESSION_REFRESHED
                        if previous is not None
                        else EventType.SESSION_CREATED
                    )
                    self._emit(
                        event_type,
                        EventLevel.INFO,
                        "确定性登录成功，已建立运行时会话",
                    )
                self._emit(
                    EventType.DETERMINISTIC_RELOGIN_COMPLETED,
                    EventLevel.INFO,
                    "确定性登录完成",
                    validation_status=result.status.value,
                )
                return EnsureSessionResult(validation=result, lease=lease)

            attempt.status = (
                LoginAttemptStatus.TIMED_OUT
                if any("timeout" in item.lower() for item in result.logs)
                else LoginAttemptStatus.FAILED
            )
            attempt.failure_category = result.status.value
            attempt.message = result.message
            if profile is not None and result.status == AuthValidationStatus.INVALID:
                profile.status = AccessProfileStatus.INVALID
            self._emit(
                EventType.DETERMINISTIC_RELOGIN_COMPLETED,
                EventLevel.WARNING,
                "确定性登录未能建立会话",
                validation_status=result.status.value,
            )
            return EnsureSessionResult(validation=result)

    def runtime_environment(self, target_info: dict[str, Any]) -> dict[str, str]:
        """返回模型 CLI 的临时认证环境；不会被归档。"""
        env: dict[str, str] = {}
        auth = target_info.get("auth") or {}
        if isinstance(auth, dict):
            if auth.get("username") is not None:
                env["AI_ASSET_AUTH_USERNAME"] = str(auth.get("username"))
            if auth.get("password") is not None:
                env["AI_ASSET_AUTH_PASSWORD"] = str(auth.get("password"))
            if auth.get("token") or auth.get("access_token") or auth.get("bearer_token"):
                env["AI_ASSET_CONFIGURED_TOKEN"] = str(
                    auth.get("token") or auth.get("access_token") or auth.get("bearer_token")
                )
            if auth.get("api_key") is not None:
                env["AI_ASSET_CONFIGURED_API_KEY"] = str(auth.get("api_key"))
        lease = self.active_lease
        if lease is not None:
            env.update(lease.runtime_environment())
        return env

    def get_attempt_records(self) -> list[LoginAttemptRecord]:
        return list(self._attempts.values())
