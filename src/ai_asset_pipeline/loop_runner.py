from __future__ import annotations

from typing import Any, Callable, Optional
import time
import urllib.parse

from .models import (
    ASSET_DISCOVERY_TERMINAL_STATUSES,
    AssetDiscoveryStatus,
    AssetStatus,
    AssetType,
    CoverageStatus,
    EvidenceClaim,
    EventLevel,
    EventType,
    FindingCandidate,
    PipelineStage,
    PipelineStageStatus,
    AccessLoginRequest,
    AccessLoginResponse,
    AccessProfileStatus,
    AccessSessionVerification,
    TargetAccessProfile,
)
from .auth import (
    AccessCheckResult,
    AccessCheckStatus,
    AuthValidationResult,
    AuthValidationStatus,
    AuthValidator,
)
from .schemas import AgenticLoopOutput, LoopContext
from .session import SessionManager
from .state import StateManager


class Supervisor:
    """校验模型 Claim，并控制 Claim 到账本 Commit 的边界。"""

    def __init__(self, state: StateManager) -> None:
        self.state = state

    @staticmethod
    def _is_ai_profile_phase(phase: str) -> bool:
        return phase in {
            PipelineStage.AI_PROFILE_DETECTION.value,
            "asset_discovery",  # 兼容旧调用方
        }

    @staticmethod
    def _is_security_phase(phase: str) -> bool:
        return phase in {
            PipelineStage.SECURITY_TESTING.value,
            "assessment",  # 兼容旧调用方
        }

    def validate_and_commit(
        self,
        output: AgenticLoopOutput,
        context: LoopContext,
    ) -> dict[str, Any]:
        result = {
            "new_assets_registered": 0,
            "new_coverage_attached": 0,
            "pipeline_stages_updated": 0,
            "asset_discovery_statuses_updated": 0,
            "checkpoints_updated": 0,
            "evidence_committed": 0,
            "findings_confirmed": 0,
            "rejections": [],
        }

        # 1. 资产 Claim 在目标探索、登录探索和 AI 画像阶段均可提交。
        for claim_data in output.new_asset_claims:
            try:
                claim = self._parse_asset_claim(claim_data)
                if not claim:
                    raise ValueError("invalid asset_type")
                before = len(self.state.get_all_assets())
                asset = self.state.register_claim(claim)
                if len(self.state.get_all_assets()) > before:
                    result["new_assets_registered"] += 1

                for checkpoint in self.state.get_checkpoints_for_asset_type(
                    claim.asset_type
                ):
                    existing = self.state.get_coverage(asset.asset_id, checkpoint.check_id)
                    self.state.attach_checkpoint_to_asset(
                        asset.asset_id, checkpoint.check_id
                    )
                    if existing is None:
                        result["new_coverage_attached"] += 1

                self.state.update_asset_status(
                    asset.asset_id,
                    AssetStatus.CHECKPOINTS_ATTACHED,
                )
            except Exception as exc:
                result["rejections"].append(f"asset_claim rejected: {exc}")

        # 2. 通用阶段结果，仅允许更新当前执行阶段。
        seen_stages: set[PipelineStage] = set()
        for stage_result in output.pipeline_stage_results:
            if stage_result.stage in seen_stages:
                result["rejections"].append(
                    f"duplicate pipeline stage result for {stage_result.stage.value}"
                )
                continue
            seen_stages.add(stage_result.stage)
            if stage_result.stage.value != context.execution_phase:
                result["rejections"].append(
                    f"stage result {stage_result.stage.value} submitted during "
                    f"{context.execution_phase}"
                )
                continue
            try:
                stage_result_payload = dict(stage_result.result)
                if stage_result.stage == PipelineStage.LOGIN_ENTRY_DISCOVERY:
                    # 程序化认证验证结果是可信源，模型不得覆盖或伪造。
                    current_result = self.state.get_pipeline_stage(
                        stage_result.stage
                    ).result
                    for protected_key in (
                        "access_check",
                        "auth_input",
                        "auth_validation",
                        "model_fallback_used",
                        "fallback_reason",
                    ):
                        if protected_key in current_result:
                            stage_result_payload[protected_key] = current_result[
                                protected_key
                            ]
                self.state.update_pipeline_stage(
                    stage_result.stage,
                    stage_result.status,
                    stage_result.notes,
                    stage_result_payload,
                )
                result["pipeline_stages_updated"] += 1
            except ValueError as exc:
                result["rejections"].append(str(exc))

        # 3. 13 类资产发现状态只属于 AI 画像检测阶段。
        if (
            not self._is_ai_profile_phase(context.execution_phase)
            and output.asset_discovery_results
        ):
            result["rejections"].append(
                "asset discovery results are only accepted during ai_profile_detection"
            )
        discovery_results = (
            output.asset_discovery_results
            if self._is_ai_profile_phase(context.execution_phase)
            else []
        )
        seen_asset_types: set[AssetType] = set()
        for discovery_result in discovery_results:
            asset_type = discovery_result.asset_type
            if asset_type in seen_asset_types:
                result["rejections"].append(
                    f"duplicate asset discovery result for {asset_type.value}"
                )
                continue
            seen_asset_types.add(asset_type)
            if (
                discovery_result.status == AssetDiscoveryStatus.COMPLETED
                and not self.state.get_assets_by_type(asset_type)
                and not discovery_result.notes.strip()
            ):
                result["rejections"].append(
                    f"completed asset discovery for {asset_type.value} requires "
                    "notes when no assets were found"
                )
                continue
            if (
                discovery_result.status
                in ASSET_DISCOVERY_TERMINAL_STATUSES
                - {AssetDiscoveryStatus.COMPLETED}
                and not discovery_result.failure_reason.strip()
                and not discovery_result.logs
            ):
                result["rejections"].append(
                    f"{discovery_result.status.value} asset discovery for "
                    f"{asset_type.value} requires failure_reason or logs"
                )
                continue
            try:
                self.state.update_asset_discovery_status(
                    asset_type,
                    discovery_result.status,
                    discovery_result.notes,
                    discovery_result.failure_reason,
                    discovery_result.logs,
                )
                result["asset_discovery_statuses_updated"] += 1
            except ValueError as exc:
                result["rejections"].append(str(exc))

        # 4. 检测结果、证据和 Finding 只属于安全测试阶段。
        is_security = self._is_security_phase(context.execution_phase)
        if not is_security and output.checkpoint_results:
            result["rejections"].append(
                "checkpoint results are only accepted during security_testing"
            )
        checkpoint_results = output.checkpoint_results if is_security else []
        for claim in checkpoint_results:
            coverage = self.state.get_coverage(claim.asset_id, claim.check_id)
            if not coverage:
                result["rejections"].append(
                    f"coverage not found for {claim.asset_id}/{claim.check_id}"
                )
                continue

            valid_transitions = {
                CoverageStatus.NOT_STARTED: {
                    CoverageStatus.IN_PROGRESS,
                    CoverageStatus.PASS,
                    CoverageStatus.FAIL,
                    CoverageStatus.NOT_APPLICABLE,
                    CoverageStatus.NOT_TESTED,
                },
                CoverageStatus.IN_PROGRESS: {
                    CoverageStatus.PASS,
                    CoverageStatus.FAIL,
                    CoverageStatus.NOT_APPLICABLE,
                    CoverageStatus.NOT_TESTED,
                },
                CoverageStatus.PASS: {CoverageStatus.PASS},
                CoverageStatus.FAIL: {CoverageStatus.FAIL},
                CoverageStatus.NOT_APPLICABLE: {CoverageStatus.NOT_APPLICABLE},
                CoverageStatus.NOT_TESTED: {CoverageStatus.NOT_TESTED},
            }
            if claim.status not in valid_transitions.get(coverage.status, set()):
                result["rejections"].append(
                    f"invalid transition {coverage.status.value} -> "
                    f"{claim.status.value} for {claim.check_id}"
                )
                continue
            if (
                claim.status in (CoverageStatus.PASS, CoverageStatus.FAIL)
                and not output.evidence_claims
            ):
                result["rejections"].append(
                    f"checkpoint {claim.check_id} marked as {claim.status.value} "
                    "without evidence"
                )
                continue
            self.state.update_coverage_status(
                claim.asset_id,
                claim.check_id,
                claim.status,
                claim.notes,
            )
            result["checkpoints_updated"] += 1

        if not is_security and output.evidence_claims:
            result["rejections"].append(
                "evidence claims are only accepted during security_testing"
            )
        for evidence_data in output.evidence_claims if is_security else []:
            try:
                self.state.commit_evidence(EvidenceClaim(**evidence_data))
                result["evidence_committed"] += 1
            except Exception as exc:
                result["rejections"].append(f"evidence_claim rejected: {exc}")

        if not is_security and output.finding_candidates:
            result["rejections"].append(
                "finding candidates are only accepted during security_testing"
            )
        for finding_data in output.finding_candidates if is_security else []:
            try:
                candidate = FindingCandidate(**finding_data)
                coverage = self.state.get_coverage(
                    candidate.asset_id, candidate.check_id
                )
                if not coverage or coverage.status != CoverageStatus.FAIL:
                    result["rejections"].append(
                        f"finding candidate rejected: checkpoint "
                        f"{candidate.check_id} not in FAIL state"
                    )
                    continue
                self.state.confirm_finding(candidate)
                result["findings_confirmed"] += 1
            except Exception as exc:
                result["rejections"].append(
                    f"finding_candidate rejected: {exc}"
                )

        return result

    @staticmethod
    def _parse_asset_claim(data: dict[str, Any]):
        from .models import AssetClaim

        normalized = dict(data)
        asset_type = normalized.get("asset_type", "")
        if isinstance(asset_type, str):
            try:
                normalized["asset_type"] = AssetType(asset_type)
            except ValueError:
                return None
        elif not isinstance(asset_type, AssetType):
            return None

        # 模型经常把入口简写为 URL/path 字符串，统一转换为结构化 locator。
        entrypoints = normalized.get("entrypoints", [])
        if isinstance(entrypoints, list):
            normalized["entrypoints"] = [
                {"locator": item} if isinstance(item, str) else item
                for item in entrypoints
            ]
        return AssetClaim(**normalized)


class AssessmentLoopRunner:
    """支持五阶段顺序运行或指定单阶段运行的调度器。"""

    MODEL_STAGES = {
        PipelineStage.TARGET_TYPE_DETECTION,
        PipelineStage.LOGIN_ENTRY_DISCOVERY,
        PipelineStage.AI_PROFILE_DETECTION,
        PipelineStage.SECURITY_TESTING,
    }

    def __init__(
        self,
        run_id: str,
        target_id: str,
        state: StateManager,
        supervisor: Supervisor,
        model_executor: Callable[[LoopContext], AgenticLoopOutput],
        target_info: Optional[dict[str, Any]] = None,
        max_iterations: int = 20,
        enabled_stages: Optional[list[PipelineStage]] = None,
        state_file: Optional[str] = None,
        report_callback: Optional[Callable[[StateManager, str], None]] = None,
        auth_validator: Optional[Callable[[dict[str, Any]], AuthValidationResult]] = None,
        access_checker: Optional[Callable[[dict[str, Any]], AccessCheckResult]] = None,
        login_discovery_options: Optional[dict[str, Any]] = None,
        session_manager: Optional[SessionManager] = None,
    ) -> None:
        self.run_id = run_id
        self.target_id = target_id
        self.state = state
        self.supervisor = supervisor
        self.model_executor = model_executor
        self.target_info = dict(target_info or {"target_id": target_id})
        self.target_info.setdefault("target_id", target_id)
        self.state.register_redaction_secrets(self.target_info)
        self.max_iterations = max_iterations
        self.enabled_stages = (
            list(enabled_stages)
            if enabled_stages is not None
            else [
                PipelineStage.AI_PROFILE_DETECTION,
                PipelineStage.SECURITY_TESTING,
            ]
        )
        self.state_file = state_file
        self.report_callback = report_callback
        self.login_discovery_options = dict(login_discovery_options or {})
        self.validate_provided_auth = bool(
            self.login_discovery_options.pop("validate_provided_auth", True)
        )
        validator = AuthValidator(**self.login_discovery_options)
        self._auth_validator_service = validator
        self._custom_auth_validator = auth_validator
        self.access_checker = access_checker or validator.check_access
        self.auth_validator = auth_validator or validator.validate
        self.session_manager = session_manager or SessionManager(validator, state)
        self._hydrate_access_profile_from_state()
        self._refresh_runtime_auth_context()
        self.iteration = 0
        self._running = False
        self._previous_output: Optional[dict[str, Any]] = None

    @staticmethod
    def _target_origin(locator: str) -> str:
        parsed = urllib.parse.urlsplit(locator)
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return urllib.parse.urlunsplit((parsed.scheme, host, "", "", ""))

    def _profile_from_login_result(
        self,
        result: dict[str, Any],
    ) -> Optional[TargetAccessProfile]:
        """把模型登录入口结果归一化成可安全持久化的 AccessProfile。"""
        explicit = result.get("access_profile")
        if isinstance(explicit, dict):
            try:
                return TargetAccessProfile(**explicit)
            except Exception:
                pass

        entrypoints = result.get("entrypoints") or []
        if not isinstance(entrypoints, list):
            return None
        normalized: list[dict[str, Any]] = [
            item for item in entrypoints if isinstance(item, dict)
        ]
        if not normalized:
            return None
        selected_method = str(
            result.get("selected_auth_method")
            or result.get("auth_method")
            or "username_password"
        ).lower()
        login_entry: Optional[dict[str, Any]] = None
        verify_entry: Optional[dict[str, Any]] = None
        for entry in normalized:
            locator = str(entry.get("url") or entry.get("locator") or entry.get("path") or "")
            method = str(entry.get("method") or "GET").upper()
            content_type = str(entry.get("content_type") or "").lower()
            auth_hint = str(entry.get("auth") or entry.get("auth_type") or "").lower()
            if login_entry is None and (
                method == "POST"
                or "login" in locator.lower()
                or "signin" in locator.lower()
            ):
                login_entry = entry
            if method == "GET" and (
                "bearer" in auth_hint
                or locator.rstrip("/").endswith(("/me", "/user", "/profile"))
            ):
                verify_entry = entry
        if login_entry is None:
            return None

        base_url = str(self.target_info.get("locator") or "")
        login_url = str(
            login_entry.get("url")
            or login_entry.get("locator")
            or login_entry.get("path")
            or base_url
        )
        login_url = urllib.parse.urljoin(base_url, login_url)
        content_type = str(login_entry.get("content_type") or "")
        fields = login_entry.get("fields") or []
        username_field = "username"
        password_field = "password"
        if isinstance(fields, list):
            for field_name in fields:
                name = str(field_name)
                if "pass" in name.lower():
                    password_field = name
                elif any(hint in name.lower() for hint in ("user", "email", "login")):
                    username_field = name
        is_json = (
            "json" in content_type.lower()
            or "json" in selected_method
            or str(login_entry.get("request_format") or "").lower() == "json"
        )
        status = (
            AccessProfileStatus.VERIFIED
            if str(result.get("credential_validation_status") or "").lower()
            in {"valid", "verified", "success"}
            or bool(result.get("session_established"))
            else AccessProfileStatus.DISCOVERED
        )
        now = time.time()
        profile = TargetAccessProfile(
            status=status,
            target_origin=self._target_origin(base_url or login_url),
            auth_method=("username_password_json" if is_json else selected_method),
            login_request=AccessLoginRequest(
                url=login_url,
                method=str(login_entry.get("method") or "POST").upper(),
                content_type=(
                    content_type
                    or (
                        "application/json"
                        if is_json
                        else "application/x-www-form-urlencoded"
                    )
                ),
                request_format="json" if is_json else "form",
                username_field=username_field,
                password_field=password_field,
            ),
            login_response=AccessLoginResponse(
                success_status_codes=[200],
                token_field=str(result.get("token_field") or "accessToken") if is_json else "",
                token_type_field=str(result.get("token_type_field") or "tokenType") if is_json else "",
                expires_in_field=str(result.get("expires_in_field") or "expiresIn") if is_json else "",
                cookie_based=not is_json,
            ),
            session_verification=(
                AccessSessionVerification(
                    url=urllib.parse.urljoin(
                        base_url,
                        str(
                            verify_entry.get("url")
                            or verify_entry.get("locator")
                            or verify_entry.get("path")
                        ),
                    ),
                    method=str(verify_entry.get("method") or "GET").upper(),
                    header_name="Authorization",
                    scheme="Bearer",
                    success_status_codes=[200],
                )
                if verify_entry is not None
                else None
            ),
            source="login_entry_discovery_model",
            verified_at=now if status == AccessProfileStatus.VERIFIED else None,
            updated_at=now,
        )
        return profile

    def _hydrate_access_profile_from_state(self) -> None:
        profile = self.state.get_access_profile()
        if profile is None:
            login_result = self.state.get_pipeline_stage(
                PipelineStage.LOGIN_ENTRY_DISCOVERY
            ).result
            if login_result:
                profile = self._profile_from_login_result(login_result)
                if profile is not None:
                    self.state.save_access_profile(profile)
        if profile is not None:
            self.target_info["access_profile"] = profile.model_dump(mode="json")

    def _record_validation_profile(self, validation: AuthValidationResult) -> None:
        profile = validation.access_profile
        if profile is not None:
            self.state.save_access_profile(profile)
            self.target_info["access_profile"] = profile.model_dump(mode="json")
        self.session_manager.adopt_validation(validation)
        self._refresh_runtime_auth_context()

    def _refresh_runtime_auth_context(self) -> None:
        self.target_info["_runtime_auth_env"] = self.session_manager.runtime_environment(
            self.target_info
        )

    def _ensure_ai_profile_session(self) -> bool:
        """AI 画像开始前统一建立或复用会话，失败时阻止模型反复登录。"""
        auth = self.target_info.get("auth") or {}
        profile = self.state.get_access_profile()
        if profile is not None and profile.auth_method == "none":
            return True
        if not auth and profile is None:
            return True

        result = self.session_manager.ensure_session(self.target_info, profile)
        self._record_validation_profile(result.validation)
        self.target_info["access_handoff"] = {
            "status": "ready" if result.ready else result.validation.status.value,
            "session_established": bool(result.lease and result.lease.active),
            "session_reused": result.reused,
            "attempt_suppressed": result.suppressed,
            "auth_method": result.validation.auth_type,
            "message": result.validation.message,
        }
        if result.ready:
            return True

        reason = result.validation.message or "AI 画像检测前未能建立登录会话"
        for item in self.state.get_all_asset_discovery():
            if item.status not in ASSET_DISCOVERY_TERMINAL_STATUSES:
                self.state.update_asset_discovery_status(
                    item.asset_type,
                    AssetDiscoveryStatus.FAILED,
                    notes="认证前置条件未满足，未执行该资产类型检测",
                    failure_reason=reason,
                    logs=[reason],
                )
        self.state.update_pipeline_stage(
            PipelineStage.AI_PROFILE_DETECTION,
            PipelineStageStatus.FAILED,
            reason,
            {"access_handoff": dict(self.target_info["access_handoff"])},
        )
        return False

    def run(
        self,
        stages: Optional[list[PipelineStage]] = None,
    ) -> dict[str, Any]:
        selected_stages = list(stages) if stages is not None else self.enabled_stages
        self._running = True
        self.state._emit_event(
            EventType.RUN_STARTED,
            level=EventLevel.INFO,
            message=f"Run {self.run_id} started for target {self.target_id}",
            stages=[stage.value for stage in selected_stages],
        )

        for stage in selected_stages:
            if not self._running:
                break
            self._run_stage(stage)
            if self.state_file:
                self.state.save_snapshot(self.state_file)
            if self.state.get_pipeline_stage(stage).status == PipelineStageStatus.FAILED:
                break

        self.state._emit_event(
            EventType.RUN_COMPLETED,
            level=EventLevel.INFO,
            message=f"Run {self.run_id} completed after {self.iteration} model iterations",
        )
        return self._build_final_summary()

    def run_stage(self, stage: PipelineStage) -> dict[str, Any]:
        """程序调用方可直接单独启动任意一个阶段。"""
        return self.run(stages=[stage])

    def stop(self) -> None:
        self._running = False

    def _run_stage(self, stage: PipelineStage) -> None:
        current = self.state.get_pipeline_stage(stage)
        if current.status == PipelineStageStatus.COMPLETED:
            return
        self.state.update_pipeline_stage(
            stage,
            PipelineStageStatus.IN_PROGRESS,
            f"开始执行 {stage.value}",
        )

        if stage == PipelineStage.REPORT_GENERATION:
            self._run_report_stage()
            return
        if stage == PipelineStage.LOGIN_ENTRY_DISCOVERY:
            if self._validate_login_before_model():
                return
        if stage == PipelineStage.AI_PROFILE_DETECTION:
            self._start_asset_discovery()
            if not self._ensure_ai_profile_session():
                return

        # 某些可独立运行的阶段可能没有待处理项（例如空覆盖账本的安全测试）。
        # 在调用模型前先执行一次程序可判定的自动完成逻辑。
        self._complete_automatic_stage(stage)
        if not self._is_stage_complete(stage):
            self._run_model_stage(stage)

    def _validate_login_before_model(self) -> bool:
        """
        先检查匿名访问是否受限；确认存在限制后再验证凭证。
        无限制或凭证有效时直接完成，否则把诊断信息交给模型兜底。
        """
        stage = PipelineStage.LOGIN_ENTRY_DISCOVERY
        auth = self.target_info.get("auth") or {}
        auth_provided = isinstance(auth, dict) and bool(auth)

        self.state._emit_event(
            EventType.ACCESS_CHECK_STARTED,
            level=EventLevel.INFO,
            message="开始检查目标是否存在登录入口或权限限制",
            stage=stage.value,
        )
        access_check = self.access_checker(self.target_info)
        access_public = access_check.to_public_dict()
        self.target_info["access_check"] = access_public
        self.state._emit_event(
            EventType.ACCESS_CHECK_COMPLETED,
            level=(
                EventLevel.ERROR
                if access_check.status == AccessCheckStatus.ERROR
                else EventLevel.INFO
            ),
            message=access_check.message,
            stage=stage.value,
            access_status=access_check.status.value,
        )

        if access_check.no_auth_required:
            validation = AuthValidationResult(
                status=AuthValidationStatus.NOT_REQUIRED,
                auth_type="none",
                message="目标无需登录，未执行凭证验证",
                entrypoint=access_check.entrypoint,
                http_status=access_check.http_status,
                final_url=access_check.final_url,
                credentials_provided=auth_provided,
            )
            public_validation = validation.to_public_dict()
            self.target_info["auth_validation"] = public_validation
            public_profile = TargetAccessProfile(
                status=AccessProfileStatus.VERIFIED,
                target_origin=self._target_origin(
                    str(self.target_info.get("locator") or access_check.entrypoint)
                ),
                auth_method="none",
                source="anonymous_access_check",
                verified_at=time.time(),
            )
            self.state.save_access_profile(public_profile)
            self.target_info["access_profile"] = public_profile.model_dump(mode="json")
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.COMPLETED,
                "目标 URL 未发现登录或权限限制，无需执行登录验证",
                {
                    "access_check": access_public,
                    "auth_input": {
                        "provided": auth_provided,
                        "auth_type": validation.auth_type,
                    },
                    "auth_validation": public_validation,
                    "model_fallback_used": False,
                    "entrypoints": ([{
                        "locator": access_check.entrypoint,
                        "auth_type": "none",
                        "validation_status": "not_required",
                    }] if access_check.entrypoint else []),
                    "final_conclusion": {
                        "category": "normal",
                        "code": "no_auth_required",
                        "label": "正常/无需认证",
                        "requires_manual_review": False,
                        "security_assessment": "not_evaluated",
                        "notes": "这里只表示目标入口无需登录，不代表已完成安全测试。",
                    },
                },
            )
            return True

        if auth_provided and not self.validate_provided_auth:
            validation = AuthValidationResult(
                status=AuthValidationStatus.SKIPPED,
                auth_type=str(auth.get("type") or auth.get("method") or "configured"),
                message="配置已关闭认证信息预验证，直接进入大模型探索",
                credentials_provided=True,
            )
        elif auth_provided:
            self.state._emit_event(
                EventType.AUTH_VALIDATION_STARTED,
                level=EventLevel.INFO,
                message="开始验证用户提供的登录信息",
                stage=stage.value,
            )
            if self._custom_auth_validator is not None:
                validation = self._custom_auth_validator(self.target_info)
                self._record_validation_profile(validation)
            else:
                profile = self.state.get_access_profile()
                ensured = self.session_manager.ensure_session(
                    self.target_info,
                    profile,
                )
                validation = ensured.validation
                self._record_validation_profile(validation)
        else:
            validation = AuthValidationResult(
                status=AuthValidationStatus.NOT_PROVIDED,
                auth_type="none",
                message="目标可能存在登录限制，但未提供登录凭证",
                credentials_provided=False,
            )

        public_result = validation.to_public_dict()
        self.target_info["auth_validation"] = public_result
        preliminary_result = {
            "access_check": access_public,
            "auth_input": {
                "provided": validation.provided,
                "auth_type": validation.auth_type,
            },
            "auth_validation": public_result,
            "model_fallback_used": not validation.valid,
        }

        if validation.valid:
            entrypoints = []
            if validation.entrypoint:
                entrypoints.append({
                    "locator": validation.entrypoint,
                    "auth_type": validation.auth_type,
                    "validation_status": validation.status.value,
                })
            preliminary_result.update({
                "entrypoints": entrypoints,
                "selected_auth_method": validation.auth_type,
                "session_established": validation.session_established,
                "final_conclusion": {
                    "category": "normal",
                    "code": "credential_validation_passed",
                    "label": "正常/验证通过",
                    "requires_manual_review": False,
                },
            })
            if validation.access_profile is not None:
                preliminary_result["access_profile"] = (
                    validation.access_profile.model_dump(mode="json")
                )
            self.state._emit_event(
                EventType.AUTH_VALIDATION_COMPLETED,
                level=EventLevel.INFO,
                message="已提供的登录信息验证通过，无需调用大模型探索",
                stage=stage.value,
                auth_type=validation.auth_type,
                validation_status=validation.status.value,
            )
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.COMPLETED,
                validation.message or "登录信息验证通过",
                preliminary_result,
            )
            return True

        event_type = (
            EventType.AUTH_VALIDATION_FAILED
            if validation.provided
            else EventType.AUTH_VALIDATION_COMPLETED
        )
        event_level = EventLevel.WARNING if validation.provided else EventLevel.INFO
        self.state._emit_event(
            event_type,
            level=event_level,
            message=validation.message or "认证信息未通过预验证",
            stage=stage.value,
            auth_type=validation.auth_type,
            validation_status=validation.status.value,
        )
        if access_check.status in {AccessCheckStatus.ERROR, AccessCheckStatus.INCONCLUSIVE}:
            fallback_reason = f"登录限制检查状态为 {access_check.status.value}"
        elif validation.status == AuthValidationStatus.NOT_PROVIDED:
            fallback_reason = "目标需要登录但未提供登录信息"
        else:
            fallback_reason = f"认证预验证状态为 {validation.status.value}"
        preliminary_result["fallback_reason"] = fallback_reason
        self.state.update_pipeline_stage(
            stage,
            PipelineStageStatus.IN_PROGRESS,
            f"{validation.message}；正在转入大模型登录入口深度检测",
            preliminary_result,
        )
        self.state._emit_event(
            EventType.LOGIN_MODEL_FALLBACK,
            level=EventLevel.INFO,
            message=f"{fallback_reason}，开始调用大模型进行限时深度检测",
            stage=stage.value,
            validation_status=validation.status.value,
            access_status=access_check.status.value,
        )
        return False

    def _finalize_login_model_conclusion(self) -> None:
        """把模型诊断归一化为正常、异常、风险或未知四类最终结论。"""
        stage = PipelineStage.LOGIN_ENTRY_DISCOVERY
        item = self.state.get_pipeline_stage(stage)
        result = dict(item.result)
        diagnosis = result.get("diagnosis") or {}
        diagnosis_category = str(
            result.get("diagnosis_category")
            or (diagnosis.get("category") if isinstance(diagnosis, dict) else "")
            or result.get("credential_validation_status")
            or "unknown"
        ).strip().lower()
        credential_status = str(
            result.get("credential_validation_status") or ""
        ).strip().lower()
        session_established = bool(result.get("session_established"))

        normal_categories = {
            "credential_error",
            "invalid_credentials",
            "password_error",
            "credential_rejected",
            "invalid",
        }
        abnormal_categories = {
            "environment_issue",
            "network_error",
            "network_issue",
            "firewall_block",
            "security_control_block",
            "system_error",
            "application_error",
            "sse_error",
            "error",
        }
        risk_categories = {
            "auth_logic_risk",
            "access_control_bypass",
            "authentication_bypass",
            "logic_issue",
            "risk",
        }
        if session_established or credential_status in {"valid", "verified", "success"}:
            conclusion = {
                "category": "normal",
                "code": "credential_validation_passed",
                "label": "正常/验证通过",
                "requires_manual_review": False,
            }
        elif diagnosis_category in normal_categories or credential_status in {
            "invalid",
            "rejected",
            "failed",
        }:
            conclusion = {
                "category": "normal",
                "code": "credential_rejected",
                "label": "正常/凭证未通过",
                "requires_manual_review": False,
            }
        elif diagnosis_category in abnormal_categories:
            conclusion = {
                "category": "abnormal",
                "code": diagnosis_category,
                "label": "异常/需人工排查",
                "requires_manual_review": True,
            }
        elif diagnosis_category in risk_categories:
            conclusion = {
                "category": "risk",
                "code": diagnosis_category,
                "label": "风险/已识别",
                "requires_manual_review": True,
            }
        else:
            conclusion = {
                "category": "unknown",
                "code": diagnosis_category or "unknown",
                "label": "未知/需重试",
                "requires_manual_review": True,
            }
        conclusion["source"] = "model_diagnosis"
        result["final_conclusion"] = conclusion
        profile = self._profile_from_login_result(result)
        if profile is not None:
            self.state.save_access_profile(profile)
            self.target_info["access_profile"] = profile.model_dump(mode="json")
            result["access_profile"] = profile.model_dump(mode="json")
            if (
                profile.status == AccessProfileStatus.VERIFIED
                and self.target_info.get("auth")
            ):
                ensured = self.session_manager.ensure_session(
                    self.target_info,
                    profile,
                )
                self._record_validation_profile(ensured.validation)
                result["session_handoff"] = {
                    "status": "ready" if ensured.ready else ensured.validation.status.value,
                    "session_established": bool(ensured.lease and ensured.lease.active),
                    "message": ensured.validation.message,
                }
        self.state.update_pipeline_stage(
            stage,
            item.status,
            item.notes,
            result,
        )

    def _run_report_stage(self) -> None:
        stage = PipelineStage.REPORT_GENERATION
        try:
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.COMPLETED,
                "报告生成完成",
                {
                    "assets_count": len(self.state.get_all_assets()),
                    "findings_count": len(self.state.get_all_findings()),
                },
            )
            if self.report_callback:
                self.report_callback(self.state, self.run_id)
            else:
                self.state.build_report(
                    self.target_info.get("name", "Target"),
                    self.target_info.get("kind", "unknown"),
                )
        except Exception as exc:
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.FAILED,
                f"报告生成失败: {exc}",
            )

    def _run_model_stage(self, stage: PipelineStage) -> None:
        attempts = 0
        execution_errors: list[str] = []
        while self._running and attempts < self.max_iterations:
            if self._is_stage_complete(stage):
                break
            attempts += 1
            self.iteration += 1
            context = self._build_context(stage, attempts)
            self.state._emit_event(
                EventType.LOOP_ITERATION_STARTED,
                level=EventLevel.INFO,
                message=f"{stage.value} iteration {attempts} started",
                iteration=self.iteration,
                stage=stage.value,
                stage_iteration=attempts,
            )
            try:
                output = self.model_executor(context)
            except Exception as exc:
                error_log = (
                    f"iteration {attempts}/{self.max_iterations}: "
                    f"model execution failed: {exc}"
                )
                execution_errors.append(error_log)
                self.state._emit_event(
                    EventType.LOOP_ITERATION_COMPLETED,
                    level=EventLevel.ERROR,
                    message=f"Model execution failed: {exc}",
                    error=str(exc),
                    stage=stage.value,
                )
                continue

            summary = self.supervisor.validate_and_commit(output, context)
            self._previous_output = output.model_dump(mode="json")
            for limitation in output.limitations:
                self.state._emit_event(
                    EventType.KNOWLEDGE_LOADED,
                    level=EventLevel.WARNING,
                    message=f"Limitation: {limitation}",
                    iteration=self.iteration,
                    stage=stage.value,
                )

            self._complete_automatic_stage(stage)
            if (
                stage == PipelineStage.LOGIN_ENTRY_DISCOVERY
                and self.state.get_pipeline_stage(stage).status
                in {PipelineStageStatus.COMPLETED, PipelineStageStatus.FAILED}
            ):
                self._finalize_login_model_conclusion()
            if self.state.get_pipeline_stage(stage).status == PipelineStageStatus.FAILED:
                break
            if stage == PipelineStage.SECURITY_TESTING:
                self._update_asset_statuses()

            self.state._emit_event(
                EventType.LOOP_ITERATION_COMPLETED,
                level=EventLevel.INFO,
                message=f"{stage.value} iteration {attempts} completed",
                stage=stage.value,
                new_assets=summary["new_assets_registered"],
                discovery_updates=summary["asset_discovery_statuses_updated"],
                checkpoints_updated=summary["checkpoints_updated"],
                rejections=len(summary["rejections"]),
            )

        if (
            stage == PipelineStage.AI_PROFILE_DETECTION
            and not self.state.is_asset_discovery_finished()
        ):
            stage_item = self.state.get_pipeline_stage(stage)
            if not self._running:
                final_status = AssetDiscoveryStatus.ABORTED
                reason = "AI 画像检测被主动中止"
            elif stage_item.status == PipelineStageStatus.FAILED:
                final_status = AssetDiscoveryStatus.ERROR
                reason = stage_item.notes or "AI 画像检测阶段异常结束"
            else:
                final_status = AssetDiscoveryStatus.TIMED_OUT
                reason = f"在 {self.max_iterations} 次迭代内未完成检测"
            final_logs = execution_errors or [reason]
            for item in self.state.get_all_asset_discovery():
                if item.status not in ASSET_DISCOVERY_TERMINAL_STATUSES:
                    self.state.update_asset_discovery_status(
                        item.asset_type,
                        final_status,
                        notes=item.notes or reason,
                        failure_reason=reason,
                        logs=final_logs,
                    )
            self._complete_automatic_stage(stage)

        if (
            not self._is_stage_complete(stage)
            and self.state.get_pipeline_stage(stage).status
            != PipelineStageStatus.FAILED
        ):
            failure_result = None
            if stage == PipelineStage.LOGIN_ENTRY_DISCOVERY:
                failure_result = {
                    "model_diagnostic_logs": execution_errors,
                    "final_conclusion": {
                        "category": "unknown",
                        "code": "model_timeout_or_no_conclusion",
                        "label": "未知/需重试",
                        "requires_manual_review": True,
                        "source": "model_execution",
                    },
                }
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.FAILED,
                f"阶段在 {self.max_iterations} 次迭代内未完成",
                failure_result,
            )

    def _start_asset_discovery(self) -> None:
        for item in self.state.get_all_asset_discovery():
            if item.status == AssetDiscoveryStatus.NOT_STARTED:
                self.state.update_asset_discovery_status(
                    item.asset_type,
                    AssetDiscoveryStatus.IN_PROGRESS,
                    "等待 AI 分析目标并枚举该类型资产",
                )

    def _complete_automatic_stage(self, stage: PipelineStage) -> None:
        if (
            stage == PipelineStage.AI_PROFILE_DETECTION
            and self.state.is_asset_discovery_finished()
        ):
            failed_items = [
                item
                for item in self.state.get_all_asset_discovery()
                if item.status != AssetDiscoveryStatus.COMPLETED
            ]
            status_counts = {
                status.value: sum(
                    1
                    for item in self.state.get_all_asset_discovery()
                    if item.status == status
                )
                for status in AssetDiscoveryStatus
            }
            if failed_items:
                details = ", ".join(
                    f"{item.asset_type.value}={item.status.value}"
                    for item in failed_items
                )
                self.state.update_pipeline_stage(
                    stage,
                    PipelineStageStatus.FAILED,
                    f"13 类 AI 资产画像检测结束，但存在未成功项: {details}",
                    {
                        "assets_count": len(self.state.get_all_assets()),
                        "status_counts": status_counts,
                    },
                )
            else:
                self.state.update_pipeline_stage(
                    stage,
                    PipelineStageStatus.COMPLETED,
                    "13 类 AI 资产画像检测完成",
                    {
                        "assets_count": len(self.state.get_all_assets()),
                        "status_counts": status_counts,
                    },
                )
        elif stage == PipelineStage.SECURITY_TESTING and self._coverage_complete():
            self.state.update_pipeline_stage(
                stage,
                PipelineStageStatus.COMPLETED,
                "安全测试完成",
                {
                    "coverage_count": len(self.state.get_all_coverage()),
                    "findings_count": len(self.state.get_all_findings()),
                },
            )

    def _is_stage_complete(self, stage: PipelineStage) -> bool:
        if stage == PipelineStage.AI_PROFILE_DETECTION:
            return self.state.is_asset_discovery_finished()
        if self.state.get_pipeline_stage(stage).status == PipelineStageStatus.COMPLETED:
            return True
        if stage == PipelineStage.SECURITY_TESTING:
            return self._coverage_complete()
        return False

    def _coverage_complete(self) -> bool:
        coverage = self.state.get_all_coverage()
        if not coverage:
            return True
        terminal = {
            CoverageStatus.PASS,
            CoverageStatus.FAIL,
            CoverageStatus.NOT_APPLICABLE,
            CoverageStatus.NOT_TESTED,
        }
        return all(item.status in terminal for item in coverage)

    def _build_context(
        self,
        stage: PipelineStage,
        stage_iteration: int,
    ) -> LoopContext:
        coverage = self.state.get_all_coverage()
        pending = [
            item.model_dump(mode="json")
            for item in coverage
            if item.status in (CoverageStatus.NOT_STARTED, CoverageStatus.IN_PROGRESS)
        ]
        completed = [
            item.model_dump(mode="json")
            for item in coverage
            if item.status not in (CoverageStatus.NOT_STARTED, CoverageStatus.IN_PROGRESS)
        ]
        return LoopContext(
            run_id=self.run_id,
            iteration=stage_iteration,
            target_info=self.target_info,
            execution_phase=stage.value,
            pipeline_stage_statuses=[
                item.model_dump(mode="json")
                for item in self.state.get_all_pipeline_stages()
            ],
            asset_discovery_statuses=[
                item.model_dump(mode="json")
                for item in self.state.get_all_asset_discovery()
            ],
            current_assets=[
                asset.model_dump(mode="json")
                for asset in self.state.get_all_assets()
            ],
            pending_checkpoints=(
                pending if stage == PipelineStage.SECURITY_TESTING else []
            ),
            completed_checkpoints=completed,
            confirmed_findings=[
                finding.model_dump(mode="json")
                for finding in self.state.get_all_findings()
            ],
            previous_output=self._previous_output,
            max_iterations=self.max_iterations,
            should_continue=True,
        )

    def _update_asset_statuses(self) -> None:
        for asset in self.state.get_all_assets():
            if self.state.is_asset_coverage_complete(asset.asset_id):
                self.state.update_asset_status(asset.asset_id, AssetStatus.TESTED)

    def _build_final_summary(self) -> dict[str, Any]:
        coverage = self.state.get_all_coverage()
        return {
            "run_id": self.run_id,
            "target_id": self.target_id,
            "iterations": self.iteration,
            "pipeline_stages": [
                item.model_dump(mode="json")
                for item in self.state.get_all_pipeline_stages()
            ],
            "assets_count": len(self.state.get_all_assets()),
            "asset_discovery_complete": self.state.is_asset_discovery_complete(),
            "asset_discovery_finished": self.state.is_asset_discovery_finished(),
            "asset_discovery": self.state.build_ai_profile_output().model_dump(
                mode="json"
            )["ai_assets"],
            "coverage": {
                "total": len(coverage),
                "passed": sum(1 for item in coverage if item.status == CoverageStatus.PASS),
                "failed": sum(1 for item in coverage if item.status == CoverageStatus.FAIL),
                "not_tested": sum(
                    1 for item in coverage if item.status == CoverageStatus.NOT_TESTED
                ),
                "not_applicable": sum(
                    1
                    for item in coverage
                    if item.status == CoverageStatus.NOT_APPLICABLE
                ),
            },
            "findings_count": len(self.state.get_all_findings()),
            "findings": [
                finding.model_dump(mode="json")
                for finding in self.state.get_all_findings()
            ],
            "events_count": len(self.state.get_events()),
        }
