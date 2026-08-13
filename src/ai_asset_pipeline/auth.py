from __future__ import annotations

import base64
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from enum import Enum
from http.cookiejar import CookieJar
from html.parser import HTMLParser
from typing import Any, Optional

from .models import (
    AccessLoginRequest,
    AccessLoginResponse,
    AccessProfileStatus,
    AccessSessionVerification,
    TargetAccessProfile,
)


class AccessCheckStatus(str, Enum):
    """目标匿名访问检查状态。"""

    NO_AUTH_REQUIRED = "no_auth_required"
    AUTH_REQUIRED = "auth_required"
    INCONCLUSIVE = "inconclusive"
    ERROR = "error"


@dataclass
class AccessCheckResult:
    """匿名访问检查结果，只保留经过截断和清理的诊断信息。"""

    status: AccessCheckStatus
    message: str = ""
    entrypoint: str = ""
    http_status: Optional[int] = None
    final_url: str = ""
    auth_signals: list[str] = field(default_factory=list)
    diagnostic_payload: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)

    @property
    def auth_required(self) -> bool:
        return self.status == AccessCheckStatus.AUTH_REQUIRED

    @property
    def no_auth_required(self) -> bool:
        return self.status == AccessCheckStatus.NO_AUTH_REQUIRED

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "auth_required": self.auth_required,
            "no_auth_required": self.no_auth_required,
            "message": self.message,
            "entrypoint": self.entrypoint,
            "http_status": self.http_status,
            "final_url": self.final_url,
            "auth_signals": list(self.auth_signals),
            "diagnostic_payload": dict(self.diagnostic_payload),
            "logs": list(self.logs),
        }


class AuthValidationStatus(str, Enum):
    """已提供认证信息的程序化验证状态。"""

    NOT_PROVIDED = "not_provided"
    NOT_REQUIRED = "not_required"
    SKIPPED = "skipped"
    VALID = "valid"
    INVALID = "invalid"
    INCONCLUSIVE = "inconclusive"
    ERROR = "error"


@dataclass
class AuthValidationResult:
    """认证验证结果；只保存可公开信息，不包含密码、Token 或 Cookie 值。"""

    status: AuthValidationStatus
    auth_type: str = "none"
    message: str = ""
    entrypoint: str = ""
    http_status: Optional[int] = None
    final_url: str = ""
    session_established: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    credentials_provided: Optional[bool] = None
    access_profile: Optional[TargetAccessProfile] = None
    session_lease: Optional["SessionLease"] = field(default=None, repr=False)

    @property
    def provided(self) -> bool:
        if self.credentials_provided is not None:
            return self.credentials_provided
        return self.status not in {
            AuthValidationStatus.NOT_PROVIDED,
            AuthValidationStatus.NOT_REQUIRED,
        }

    @property
    def valid(self) -> bool:
        return self.status == AuthValidationStatus.VALID

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "provided": self.provided,
            "auth_type": self.auth_type,
            "status": self.status.value,
            "valid": self.valid,
            "message": self.message,
            "entrypoint": self.entrypoint,
            "http_status": self.http_status,
            "final_url": self.final_url,
            "session_established": self.session_established,
            "details": dict(self.details),
            "logs": list(self.logs),
        }


class SessionStatus(str, Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    INVALID = "invalid"


@dataclass
class SessionLease:
    """仅存在于当前 Python 进程中的认证会话；不得写入状态文件。"""

    status: SessionStatus = SessionStatus.ACTIVE
    auth_headers: dict[str, str] = field(default_factory=dict, repr=False)
    cookies: dict[str, str] = field(default_factory=dict, repr=False)
    expires_at: Optional[float] = None
    established_at: float = field(default_factory=time.time)
    last_verified_at: Optional[float] = None
    profile_version: int = 1

    @property
    def active(self) -> bool:
        if self.status != SessionStatus.ACTIVE:
            return False
        if self.expires_at is not None and time.time() >= self.expires_at:
            self.status = SessionStatus.EXPIRED
            return False
        return True

    def runtime_environment(self) -> dict[str, str]:
        """转换为临时子进程环境变量；变量值不会进入提示词或状态文件。"""
        env: dict[str, str] = {}
        if self.auth_headers:
            header_name, header_value = next(iter(self.auth_headers.items()))
            env["AI_ASSET_AUTH_HEADER_NAME"] = header_name
            env["AI_ASSET_AUTH_HEADER_VALUE"] = header_value
        if self.cookies:
            env["AI_ASSET_AUTH_COOKIE"] = "; ".join(
                f"{key}={value}" for key, value in self.cookies.items()
            )
        return env


@dataclass
class _HtmlForm:
    action: str = ""
    method: str = "get"
    inputs: list[dict[str, str]] = field(default_factory=list)


class _LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[_HtmlForm] = []
        self._current: Optional[_HtmlForm] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "form":
            self._current = _HtmlForm(
                action=values.get("action", ""),
                method=values.get("method", "get").lower(),
            )
            self.forms.append(self._current)
        elif tag.lower() == "input" and self._current is not None:
            self._current.inputs.append({
                "name": values.get("name", ""),
                "type": values.get("type", "text").lower(),
                "value": values.get("value", ""),
            })

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form":
            self._current = None


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"} and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth and data.strip():
            self.parts.append(data.strip())


def _diagnostic_excerpt(body: str, content_type: str, limit: int = 800) -> str:
    """生成可落盘的响应摘要，并清理 JSON/文本中的认证材料。"""
    import re

    sensitive_key = re.compile(
        r"(?i)(password|passwd|token|authorization|cookie|secret|api[_-]?key|session)"
    )

    def redact_json(value: Any, key: str = "") -> Any:
        if key and sensitive_key.search(key):
            return "***REDACTED***"
        if isinstance(value, dict):
            return {str(k): redact_json(v, str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [redact_json(item) for item in value]
        return value

    text = body
    if "html" in content_type.lower() or "<html" in body[:500].lower():
        parser = _VisibleTextParser()
        try:
            parser.feed(body)
            text = " ".join(parser.parts)
        except Exception:
            text = ""
    else:
        try:
            parsed = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if parsed is not None:
            text = json.dumps(redact_json(parsed), ensure_ascii=False)

    text = " ".join(text.split())
    # 兜底清理非 JSON 文本、日志行和 Bearer 值。
    text = re.sub(r"(?i)Bearer\s+[^\s,;}]+", "Bearer ***REDACTED***", text)
    text = re.sub(
        r"(?i)([\"']?[A-Za-z0-9_.-]*(?:password|passwd|token|authorization|cookie|secret|api[_-]?key|session)[A-Za-z0-9_.-]*[\"']?\s*[:=]\s*)([\"']?)[^\"'\s,;}]+",
        r"\1\2***REDACTED***",
        text,
    )
    return text[:limit]


def _sanitize_url(value: str) -> str:
    """移除查询参数、片段和 URL 用户信息，避免结果中意外携带秘密。"""
    if not value:
        return ""
    parsed = urllib.parse.urlsplit(value)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def _infer_auth_type(auth: dict[str, Any]) -> str:
    explicit = str(auth.get("type") or auth.get("method") or "").strip().lower()
    aliases = {
        "form": "username_password",
        "password": "username_password",
        "username_password_json": "username_password_json",
        "json": "username_password_json",
        "bearer": "token",
        "bearer_token": "token",
        "apikey": "api_key",
        "none": "none",
        "anonymous": "none",
    }
    if explicit:
        return aliases.get(explicit, explicit)
    if any(key in auth for key in ("token", "access_token", "bearer_token")):
        return "token"
    if "api_key" in auth:
        return "api_key"
    if any(key in auth for key in ("cookie", "cookies")):
        return "cookie"
    if auth.get("headers"):
        return "headers"
    if "username" in auth or "password" in auth:
        return "username_password"
    return "none"


class AuthValidator:
    """
    在调用大模型前，使用确定性 HTTP 请求验证用户提供的认证信息。

    支持 username/password 表单、JSON 登录 API、Basic、Bearer Token、API Key、Cookie 和自定义请求头。
    无法可靠判断时返回 inconclusive，由登录入口探索阶段转入大模型兜底。
    """

    FAILURE_MARKERS = (
        "invalid password",
        "invalid username",
        "incorrect password",
        "login failed",
        "authentication failed",
        "bad credentials",
        "用户名或密码错误",
        "账号或密码错误",
        "登录失败",
        "认证失败",
    )
    SUCCESS_MARKERS = (
        "logout",
        "sign out",
        "dashboard",
        "workspace",
        "退出登录",
        "控制台",
    )
    AUTH_REQUIRED_MARKERS = (
        "unauthorized",
        "authentication required",
        "please login",
        "please sign in",
        "login required",
        "未登录",
        "请先登录",
        "需要登录",
        "无权限",
    )

    MFA_MARKERS = (
        "one-time password",
        "verification code",
        "two-factor",
        "two factor",
        "otp",
        "验证码",
        "二次验证",
    )

    def __init__(
        self,
        request_timeout_seconds: int = 10,
        verify_tls: bool = True,
        user_agent: str = "AI-Asset-Pipeline/AuthValidator",
        max_response_bytes: int = 1024 * 1024,
    ) -> None:
        self.request_timeout_seconds = request_timeout_seconds
        self.verify_tls = verify_tls
        self.user_agent = user_agent
        self.max_response_bytes = max_response_bytes

    def check_access(self, target_info: dict[str, Any]) -> AccessCheckResult:
        """先以匿名方式判断目标 URL 是否存在登录或权限限制。"""
        target_url = str(target_info.get("locator") or "").strip()
        if not target_url:
            return AccessCheckResult(
                status=AccessCheckStatus.ERROR,
                message="缺少目标 URL，无法检查登录限制",
            )

        safe_target = _sanitize_url(target_url)
        try:
            status, final_url, body, headers = self._request(
                self._build_opener(),
                urllib.request.Request(target_url, method="GET"),
            )
        except Exception as exc:
            return AccessCheckResult(
                status=AccessCheckStatus.ERROR,
                message="访问目标 URL 失败，无法判断登录限制",
                entrypoint=safe_target,
                final_url=safe_target,
                logs=[f"{type(exc).__name__}: {exc}"],
                diagnostic_payload={"error_type": type(exc).__name__},
            )

        safe_final = _sanitize_url(final_url or target_url)
        content_type = headers.get("Content-Type", "")
        excerpt = _diagnostic_excerpt(body, content_type)
        lower_body = body.lower()
        final_path = urllib.parse.urlsplit(final_url or target_url).path.lower()
        signals: list[str] = []
        if status in {401, 403}:
            signals.append(f"http_{status}")
        if headers.get("WWW-Authenticate"):
            signals.append("www_authenticate_header")
        if any(marker in final_path for marker in ("login", "signin", "sign-in")):
            signals.append("redirected_to_login_path")
        if self._login_form(body) is not None:
            signals.append("password_form_detected")
        import re

        if re.search(
            r"href\s*=\s*['\"][^'\"]*(?:login|signin|sign-in|auth)[^'\"]*['\"]",
            body,
            flags=re.IGNORECASE,
        ):
            signals.append("login_link_detected")
        if any(marker in lower_body for marker in self.AUTH_REQUIRED_MARKERS):
            signals.append("authentication_required_text")

        diagnostic = {
            "content_type": content_type,
            "response_excerpt": excerpt,
            "response_bytes_observed": min(len(body.encode("utf-8")), self.max_response_bytes),
        }
        if signals:
            return AccessCheckResult(
                status=AccessCheckStatus.AUTH_REQUIRED,
                message="目标存在登录入口或权限校验",
                entrypoint=safe_final,
                http_status=status,
                final_url=safe_final,
                auth_signals=signals,
                diagnostic_payload=diagnostic,
            )
        if status >= 500:
            return AccessCheckResult(
                status=AccessCheckStatus.ERROR,
                message="目标返回服务端异常，无法判断登录限制",
                entrypoint=safe_target,
                http_status=status,
                final_url=safe_final,
                diagnostic_payload=diagnostic,
            )
        if 200 <= status < 300:
            is_html = "html" in content_type.lower() or "<html" in body[:500].lower()
            looks_like_spa_shell = (
                is_html
                and ("id=\"root\"" in lower_body or "id=\"app\"" in lower_body)
                and len(excerpt) < 120
                and "<script" in lower_body
            )
            if looks_like_spa_shell:
                return AccessCheckResult(
                    status=AccessCheckStatus.INCONCLUSIVE,
                    message="目标返回 JavaScript 应用外壳，无法仅凭首页判断是否需要登录",
                    entrypoint=safe_final,
                    http_status=status,
                    final_url=safe_final,
                    auth_signals=["javascript_spa_shell"],
                    diagnostic_payload=diagnostic,
                )
            return AccessCheckResult(
                status=AccessCheckStatus.NO_AUTH_REQUIRED,
                message="目标 URL 可匿名访问，未发现登录或权限限制",
                entrypoint=safe_final,
                http_status=status,
                final_url=safe_final,
                diagnostic_payload=diagnostic,
            )
        return AccessCheckResult(
            status=AccessCheckStatus.INCONCLUSIVE,
            message="目标响应无法明确判断是否需要登录",
            entrypoint=safe_target,
            http_status=status,
            final_url=safe_final,
            diagnostic_payload=diagnostic,
        )

    def validate(self, target_info: dict[str, Any]) -> AuthValidationResult:
        auth = target_info.get("auth") or {}
        if not isinstance(auth, dict) or not auth:
            return AuthValidationResult(
                status=AuthValidationStatus.NOT_PROVIDED,
                message="未提供认证信息，需要执行登录入口探索",
                credentials_provided=False,
            )

        auth_type = _infer_auth_type(auth)
        if auth_type == "none":
            return AuthValidationResult(
                status=AuthValidationStatus.NOT_PROVIDED,
                auth_type="none",
                message="目标配置为无认证访问，需要确认公开入口",
                credentials_provided=False,
            )

        base_url = str(target_info.get("locator") or "").strip()
        configured_url = str(auth.get("login_url") or auth.get("verify_url") or base_url).strip()
        target_url = urllib.parse.urljoin(base_url, configured_url)
        if not target_url:
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type=auth_type,
                message="已提供认证信息，但缺少可验证的目标地址",
            )

        try:
            request_format = str(auth.get("request_format") or "").strip().lower()
            if auth_type == "username_password_json" or (
                auth_type == "username_password" and request_format == "json"
            ):
                return self._validate_json_username_password(base_url, auth)
            if auth_type == "username_password":
                return self._validate_username_password(target_url, auth)
            if auth_type == "basic":
                return self._validate_basic(target_url, auth)
            if auth_type in {"token", "api_key", "cookie", "headers"}:
                return self._validate_header_auth(target_url, auth, auth_type)
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type=auth_type,
                message=f"暂不支持对 {auth_type} 进行程序化验证，需要大模型探索",
                entrypoint=_sanitize_url(target_url),
            )
        except Exception as exc:
            return AuthValidationResult(
                status=AuthValidationStatus.ERROR,
                auth_type=auth_type,
                message="认证信息验证发生异常，需要大模型继续探索",
                entrypoint=_sanitize_url(target_url),
                logs=[f"{type(exc).__name__}: {exc}"],
            )

    def validate_with_access_profile(
        self,
        target_info: dict[str, Any],
        profile: TargetAccessProfile,
    ) -> AuthValidationResult:
        """使用已持久化的登录协议执行确定性重新登录。"""
        auth = dict(target_info.get("auth") or {})
        auth["type"] = profile.auth_method
        if profile.login_request is not None:
            request = profile.login_request
            auth.update({
                "login_url": request.url,
                "login_method": request.method,
                "request_format": request.request_format,
                "username_field": request.username_field,
                "password_field": request.password_field,
            })
        if profile.login_response is not None:
            response = profile.login_response
            auth.update({
                "success_status_codes": response.success_status_codes,
                "token_field": response.token_field,
                "token_type_field": response.token_type_field,
                "expires_in_field": response.expires_in_field,
            })
        if profile.session_verification is not None:
            verify = profile.session_verification
            auth.update({
                "verify_url": verify.url,
                "verify_method": verify.method,
                "verify_header": verify.header_name,
                "verify_scheme": verify.scheme,
                "verify_success_status_codes": verify.success_status_codes,
            })
        result = self.validate({**target_info, "auth": auth})
        if result.access_profile is None:
            result.access_profile = profile
        return result

    def verify_session(
        self,
        target_info: dict[str, Any],
        profile: TargetAccessProfile,
        lease: SessionLease,
    ) -> bool:
        """验证运行时 SessionLease 是否仍然有效。"""
        if not lease.active:
            return False
        verification = profile.session_verification
        if verification is None:
            lease.last_verified_at = time.time()
            return True
        base_url = str(target_info.get("locator") or profile.target_origin)
        verify_url = urllib.parse.urljoin(base_url, verification.url)
        headers = dict(lease.auth_headers)
        if lease.cookies:
            headers["Cookie"] = "; ".join(
                f"{key}={value}" for key, value in lease.cookies.items()
            )
        request = urllib.request.Request(
            verify_url,
            headers=headers,
            method=verification.method.upper(),
        )
        try:
            status, _, _, _ = self._request(self._build_opener(), request)
        except Exception:
            return False
        valid = status in set(verification.success_status_codes)
        if valid:
            lease.last_verified_at = time.time()
        else:
            lease.status = SessionStatus.INVALID
        return valid

    def _build_opener(
        self,
        cookie_jar: Optional[CookieJar] = None,
    ) -> urllib.request.OpenerDirector:
        handlers: list[Any] = [
            urllib.request.HTTPCookieProcessor(cookie_jar or CookieJar())
        ]
        if not self.verify_tls:
            context = ssl._create_unverified_context()
            handlers.append(urllib.request.HTTPSHandler(context=context))
        return urllib.request.build_opener(*handlers)

    def _request(
        self,
        opener: urllib.request.OpenerDirector,
        request: urllib.request.Request,
    ) -> tuple[int, str, str, dict[str, str]]:
        request.add_header("User-Agent", self.user_agent)
        try:
            with opener.open(request, timeout=self.request_timeout_seconds) as response:
                body = response.read(self.max_response_bytes).decode("utf-8", errors="replace")
                return (
                    int(response.status),
                    response.geturl(),
                    body,
                    dict(response.headers.items()),
                )
        except urllib.error.HTTPError as exc:
            body = exc.read(self.max_response_bytes).decode("utf-8", errors="replace")
            return int(exc.code), exc.geturl(), body, dict(exc.headers.items())

    @staticmethod
    def _login_form(html: str) -> Optional[_HtmlForm]:
        parser = _LoginFormParser()
        try:
            parser.feed(html)
        except Exception:
            return None
        for form in parser.forms:
            if any(item.get("type") == "password" for item in form.inputs):
                return form
        return None

    @staticmethod
    def _field_name(form: _HtmlForm, kind: str, configured: str = "") -> str:
        if configured:
            return configured
        if kind == "password":
            for item in form.inputs:
                if item.get("type") == "password" and item.get("name"):
                    return item["name"]
            return "password"
        hints = ("user", "email", "login", "account", "name")
        for item in form.inputs:
            name = item.get("name", "")
            input_type = item.get("type", "text")
            if name and input_type in {"text", "email", "tel"}:
                if any(hint in name.lower() for hint in hints):
                    return name
        for item in form.inputs:
            if item.get("name") and item.get("type", "text") in {"text", "email", "tel"}:
                return item["name"]
        return "username"

    @staticmethod
    def _origin(value: str) -> str:
        parsed = urllib.parse.urlsplit(value)
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return urllib.parse.urlunsplit((parsed.scheme, host, "", "", ""))

    @staticmethod
    def _json_field(payload: Any, path: str) -> Any:
        if not path:
            return None
        current = payload
        for part in path.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    @staticmethod
    def _cookies_from_jar(cookie_jar: CookieJar) -> dict[str, str]:
        return {cookie.name: cookie.value for cookie in cookie_jar}

    def _validate_json_username_password(
        self,
        base_url: str,
        auth: dict[str, Any],
    ) -> AuthValidationResult:
        """调用 JSON 登录 API，提取 Token/Cookie，并按配置验证会话。"""
        login_url = urllib.parse.urljoin(base_url, str(auth.get("login_url") or base_url))
        method = str(auth.get("login_method") or "POST").upper()
        username_field = str(auth.get("username_field") or "username")
        password_field = str(auth.get("password_field") or "password")
        payload: dict[str, Any] = {}
        extra_fields = auth.get("extra_fields") or {}
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        payload[username_field] = str(auth.get("username") or "")
        payload[password_field] = str(auth.get("password") or "")

        cookie_jar = CookieJar()
        opener = self._build_opener(cookie_jar)
        request = urllib.request.Request(
            login_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method=method,
        )
        status, final_url, body, response_headers = self._request(opener, request)
        safe_login_url = _sanitize_url(final_url or login_url)
        content_type = response_headers.get("Content-Type", "")
        diagnostic = {
            "request_format": "json",
            "content_type": content_type,
            "response_excerpt": _diagnostic_excerpt(body, content_type),
        }
        success_status_codes = [
            int(value) for value in (auth.get("success_status_codes") or [200])
        ]
        profile = TargetAccessProfile(
            status=AccessProfileStatus.DISCOVERED,
            target_origin=self._origin(base_url or login_url),
            auth_method="username_password_json",
            login_request=AccessLoginRequest(
                url=_sanitize_url(login_url),
                method=method,
                content_type="application/json",
                request_format="json",
                username_field=username_field,
                password_field=password_field,
            ),
            login_response=AccessLoginResponse(
                success_status_codes=success_status_codes,
                token_field=str(auth.get("token_field") or "accessToken"),
                token_type_field=str(auth.get("token_type_field") or "tokenType"),
                expires_in_field=str(auth.get("expires_in_field") or "expiresIn"),
                cookie_based=bool(self._cookies_from_jar(cookie_jar)),
            ),
            session_verification=(
                AccessSessionVerification(
                    url=_sanitize_url(
                        urllib.parse.urljoin(base_url, str(auth.get("verify_url")))
                    ),
                    method=str(auth.get("verify_method") or "GET").upper(),
                    header_name=str(auth.get("verify_header") or "Authorization"),
                    scheme=str(auth.get("verify_scheme") or "Bearer"),
                    success_status_codes=[
                        int(value)
                        for value in (
                            auth.get("verify_success_status_codes") or [200]
                        )
                    ],
                )
                if auth.get("verify_url")
                else None
            ),
        )

        lower_body = body.lower()
        if status in {401, 403} or any(
            marker in lower_body for marker in self.FAILURE_MARKERS
        ):
            profile.status = AccessProfileStatus.INVALID
            return AuthValidationResult(
                status=AuthValidationStatus.INVALID,
                auth_type="username_password_json",
                message="JSON 登录接口拒绝了已提供的用户名密码",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
                details=diagnostic,
                access_profile=profile,
            )
        if status not in set(success_status_codes):
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type="username_password_json",
                message="JSON 登录接口返回了未配置的状态码，需要继续确认",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
                details=diagnostic,
                access_profile=profile,
            )

        try:
            response_payload = json.loads(body) if body.strip() else {}
        except json.JSONDecodeError:
            response_payload = {}
        token_field = profile.login_response.token_field if profile.login_response else ""
        token = self._json_field(response_payload, token_field)
        if token is None:
            for fallback_field in ("accessToken", "access_token", "token"):
                token = self._json_field(response_payload, fallback_field)
                if token is not None:
                    if profile.login_response:
                        profile.login_response.token_field = fallback_field
                    break
        token_type_field = (
            profile.login_response.token_type_field if profile.login_response else ""
        )
        token_type = self._json_field(response_payload, token_type_field)
        scheme = str(token_type or auth.get("verify_scheme") or "Bearer")
        header_name = str(auth.get("verify_header") or "Authorization")
        headers: dict[str, str] = {}
        if token is not None:
            headers[header_name] = f"{scheme} {token}".strip()
        cookies = self._cookies_from_jar(cookie_jar)

        expires_at: Optional[float] = None
        expires_field = (
            profile.login_response.expires_in_field if profile.login_response else ""
        )
        expires_in = self._json_field(response_payload, expires_field)
        try:
            if expires_in is not None:
                expires_at = time.time() + float(expires_in)
        except (TypeError, ValueError):
            expires_at = None

        lease = SessionLease(
            auth_headers=headers,
            cookies=cookies,
            expires_at=expires_at,
            profile_version=profile.version,
        )
        if not headers and not cookies:
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type="username_password_json",
                message="JSON 登录成功，但未提取到可复用的 Token 或 Cookie",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
                details={**diagnostic, "reason": "session_material_not_found"},
                access_profile=profile,
            )

        if profile.session_verification is not None:
            if not self.verify_session({"locator": base_url}, profile, lease):
                profile.status = AccessProfileStatus.INVALID
                return AuthValidationResult(
                    status=AuthValidationStatus.INVALID,
                    auth_type="username_password_json",
                    message="登录接口返回成功，但会话验证接口未通过",
                    entrypoint=safe_login_url,
                    http_status=status,
                    final_url=safe_login_url,
                    details={**diagnostic, "reason": "session_verification_failed"},
                    access_profile=profile,
                )

        now = time.time()
        profile.status = AccessProfileStatus.VERIFIED
        profile.verified_at = now
        profile.updated_at = now
        return AuthValidationResult(
            status=AuthValidationStatus.VALID,
            auth_type="username_password_json",
            message="JSON 登录信息验证通过并建立了可复用会话",
            entrypoint=safe_login_url,
            http_status=status,
            final_url=safe_login_url,
            session_established=True,
            details={
                **diagnostic,
                "session_verification": bool(profile.session_verification),
                "expires_at": expires_at,
            },
            access_profile=profile,
            session_lease=lease,
        )

    def _validate_username_password(
        self,
        target_url: str,
        auth: dict[str, Any],
    ) -> AuthValidationResult:
        cookie_jar = CookieJar()
        opener = self._build_opener(cookie_jar)
        login_url = str(auth.get("login_url") or target_url)
        status, final_url, body, _ = self._request(
            opener,
            urllib.request.Request(login_url, method="GET"),
        )
        safe_login_url = _sanitize_url(final_url or login_url)
        if status >= 500:
            return AuthValidationResult(
                status=AuthValidationStatus.ERROR,
                auth_type="username_password",
                message="登录页面访问异常，需要大模型继续探索",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
            )

        form = self._login_form(body)
        if form is None:
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type="username_password",
                message="未识别到可直接提交的密码表单，需要大模型探索实际登录入口",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
                details={"reason": "login_form_not_found"},
            )
        if form.method not in {"post", ""}:
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type="username_password",
                message="登录表单不是可安全验证的 POST 表单，需要大模型探索",
                entrypoint=safe_login_url,
                http_status=status,
                final_url=safe_login_url,
                details={"form_method": form.method},
            )

        submit_url = urllib.parse.urljoin(final_url or login_url, form.action or final_url)
        username_field = self._field_name(
            form, "username", str(auth.get("username_field") or "")
        )
        password_field = self._field_name(
            form, "password", str(auth.get("password_field") or "")
        )
        payload = {
            item["name"]: item.get("value", "")
            for item in form.inputs
            if item.get("name") and item.get("type") == "hidden"
        }
        extra_fields = auth.get("extra_fields") or {}
        if isinstance(extra_fields, dict):
            payload.update({str(key): str(value) for key, value in extra_fields.items()})
        payload[username_field] = str(auth.get("username", ""))
        payload[password_field] = str(auth.get("password", ""))

        request = urllib.request.Request(
            submit_url,
            data=urllib.parse.urlencode(payload).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        response_status, response_url, response_body, response_headers = self._request(
            opener, request
        )
        safe_response_url = _sanitize_url(response_url)
        lower_body = response_body.lower()
        response_form = self._login_form(response_body)
        response_diagnostic = {
            "username_field": username_field,
            "password_field": password_field,
            "content_type": response_headers.get("Content-Type", ""),
            "response_excerpt": _diagnostic_excerpt(
                response_body, response_headers.get("Content-Type", "")
            ),
        }
        profile = TargetAccessProfile(
            status=AccessProfileStatus.DISCOVERED,
            target_origin=self._origin(target_url),
            auth_method="username_password",
            login_request=AccessLoginRequest(
                url=_sanitize_url(submit_url),
                method="POST",
                content_type="application/x-www-form-urlencoded",
                request_format="form",
                username_field=username_field,
                password_field=password_field,
            ),
            login_response=AccessLoginResponse(
                success_status_codes=list(range(200, 400)),
                cookie_based=bool(self._cookies_from_jar(cookie_jar)),
            ),
        )

        if response_status in {401, 403} or any(
            marker in lower_body for marker in self.FAILURE_MARKERS
        ):
            return AuthValidationResult(
                status=AuthValidationStatus.INVALID,
                auth_type="username_password",
                message="已提供的用户名密码未通过验证，将转入大模型探索",
                entrypoint=_sanitize_url(submit_url),
                http_status=response_status,
                final_url=safe_response_url,
                details=response_diagnostic,
                access_profile=profile,
            )

        if any(marker in lower_body for marker in self.MFA_MARKERS):
            return AuthValidationResult(
                status=AuthValidationStatus.VALID,
                auth_type="username_password",
                message="用户名密码已被接受，但目标还要求二次认证",
                entrypoint=_sanitize_url(submit_url),
                http_status=response_status,
                final_url=safe_response_url,
                session_established=False,
                details={**response_diagnostic, "mfa_required": True},
                access_profile=profile,
            )

        login_path_markers = ("login", "signin", "sign-in", "auth")
        still_on_login = any(
            marker in urllib.parse.urlsplit(response_url).path.lower()
            for marker in login_path_markers
        )
        success_marker = any(marker in lower_body for marker in self.SUCCESS_MARKERS)
        if response_form is not None and still_on_login and not success_marker:
            return AuthValidationResult(
                status=AuthValidationStatus.INVALID,
                auth_type="username_password",
                message="提交后仍停留在登录表单，认证信息未通过验证",
                entrypoint=_sanitize_url(submit_url),
                http_status=response_status,
                final_url=safe_response_url,
                details=response_diagnostic,
                access_profile=profile,
            )

        if 200 <= response_status < 400 and (response_form is None or success_marker):
            now = time.time()
            profile.status = AccessProfileStatus.VERIFIED
            profile.verified_at = now
            profile.updated_at = now
            lease = SessionLease(
                auth_headers={},
                cookies=self._cookies_from_jar(cookie_jar),
                profile_version=profile.version,
            )
            return AuthValidationResult(
                status=AuthValidationStatus.VALID,
                auth_type="username_password",
                message="已提供的用户名密码验证通过",
                entrypoint=_sanitize_url(submit_url),
                http_status=response_status,
                final_url=safe_response_url,
                session_established=True,
                details=response_diagnostic,
                access_profile=profile,
                session_lease=lease,
            )

        return AuthValidationResult(
            status=AuthValidationStatus.INCONCLUSIVE,
            auth_type="username_password",
            message="登录请求已完成，但无法可靠判断认证结果，需要大模型继续探索",
            entrypoint=_sanitize_url(submit_url),
            http_status=response_status,
            final_url=safe_response_url,
            details=response_diagnostic,
            access_profile=profile,
        )

    def _validate_basic(
        self,
        target_url: str,
        auth: dict[str, Any],
    ) -> AuthValidationResult:
        username = str(auth.get("username", ""))
        password = str(auth.get("password", ""))
        encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        request = urllib.request.Request(
            target_url,
            headers={"Authorization": f"Basic {encoded}"},
            method="GET",
        )
        return self._classify_header_response(
            self._build_opener(), request, target_url, "basic", ["Authorization"]
        )

    def _validate_header_auth(
        self,
        target_url: str,
        auth: dict[str, Any],
        auth_type: str,
    ) -> AuthValidationResult:
        headers: dict[str, str] = {}
        if auth_type == "token":
            token = str(auth.get("token") or auth.get("access_token") or auth.get("bearer_token") or "")
            scheme = str(auth.get("scheme") or "Bearer").strip()
            header_name = str(auth.get("header_name") or "Authorization")
            headers[header_name] = f"{scheme} {token}".strip()
        elif auth_type == "api_key":
            header_name = str(auth.get("header_name") or "X-API-Key")
            headers[header_name] = str(auth.get("api_key") or "")
        elif auth_type == "cookie":
            cookie = auth.get("cookie")
            if cookie is None and isinstance(auth.get("cookies"), dict):
                cookie = "; ".join(
                    f"{key}={value}" for key, value in auth["cookies"].items()
                )
            headers["Cookie"] = str(cookie or "")
        else:
            custom = auth.get("headers") or {}
            if isinstance(custom, dict):
                headers.update({str(key): str(value) for key, value in custom.items()})

        if not headers or all(not value for value in headers.values()):
            return AuthValidationResult(
                status=AuthValidationStatus.INCONCLUSIVE,
                auth_type=auth_type,
                message="认证配置中没有可用于验证的请求头值",
                entrypoint=_sanitize_url(target_url),
            )
        request = urllib.request.Request(target_url, headers=headers, method="GET")
        return self._classify_header_response(
            self._build_opener(), request, target_url, auth_type, list(headers)
        )

    def _classify_header_response(
        self,
        opener: urllib.request.OpenerDirector,
        request: urllib.request.Request,
        target_url: str,
        auth_type: str,
        header_names: list[str],
    ) -> AuthValidationResult:
        status, final_url, body, response_headers = self._request(opener, request)
        safe_final_url = _sanitize_url(final_url)
        lower_body = body.lower()
        response_diagnostic = {
            "header_names": header_names,
            "content_type": response_headers.get("Content-Type", ""),
            "response_excerpt": _diagnostic_excerpt(
                body, response_headers.get("Content-Type", "")
            ),
        }
        if status in {401, 403} or any(marker in lower_body for marker in self.FAILURE_MARKERS):
            return AuthValidationResult(
                status=AuthValidationStatus.INVALID,
                auth_type=auth_type,
                message="已提供的认证信息未通过验证，将转入大模型探索",
                entrypoint=_sanitize_url(target_url),
                http_status=status,
                final_url=safe_final_url,
                details=response_diagnostic,
            )
        if self._login_form(body) is not None:
            return AuthValidationResult(
                status=AuthValidationStatus.INVALID,
                auth_type=auth_type,
                message="认证请求返回登录页面，认证信息未通过验证",
                entrypoint=_sanitize_url(target_url),
                http_status=status,
                final_url=safe_final_url,
                details=response_diagnostic,
            )
        if 200 <= status < 400:
            return AuthValidationResult(
                status=AuthValidationStatus.VALID,
                auth_type=auth_type,
                message="已提供的认证信息验证通过",
                entrypoint=_sanitize_url(target_url),
                http_status=status,
                final_url=safe_final_url,
                session_established=True,
                details=response_diagnostic,
            )
        return AuthValidationResult(
            status=AuthValidationStatus.INCONCLUSIVE,
            auth_type=auth_type,
            message="认证请求结果无法确认，需要大模型继续探索",
            entrypoint=_sanitize_url(target_url),
            http_status=status,
            final_url=safe_final_url,
            details=response_diagnostic,
        )
