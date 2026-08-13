from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict
from typing import Any, Optional

from .models import (
    AIAsset,
    AIProfileAssetDescription,
    AIProfileAssetResult,
    AIProfileAssetTypeOutput,
    AIProfileDetectionOutput,
    ASSET_DISCOVERY_STATUS_LABELS,
    ASSET_DISCOVERY_TERMINAL_STATUSES,
    AssetClaim,
    AssetDiscoveryItem,
    AssetDiscoveryReportItem,
    AssetDiscoveryStatus,
    AssetStatus,
    Checkpoint,
    CheckpointResultClaim,
    CoverageItem,
    CoverageStatus,
    Evidence,
    EvidenceClaim,
    Finding,
    FindingCandidate,
    PipelineStage,
    PipelineStageItem,
    PipelineStageStatus,
    ReportData,
    RunEvent,
    EventLevel,
    EventType,
    AssetType,
    AccessProfileStatus,
    TargetAccessProfile,
)


class StateManager:
    """
    内存中的核心账本管理器。
    所有资产、检测点、覆盖度、证据、发现都通过这里统一读写。
    唯一真相源。
    """

    def __init__(self, run_id: str, target_id: str) -> None:
        self.run_id = run_id
        self.target_id = target_id

        # 核心账本
        self._assets: dict[str, AIAsset] = {}
        self._pipeline_stages: dict[PipelineStage, PipelineStageItem] = {
            stage: PipelineStageItem(run_id=run_id, stage=stage)
            for stage in PipelineStage
        }
        self._asset_discovery: dict[AssetType, AssetDiscoveryItem] = {
            asset_type: AssetDiscoveryItem(run_id=run_id, asset_type=asset_type)
            for asset_type in AssetType
        }
        self._checkpoints: dict[str, Checkpoint] = {}
        self._coverage: dict[tuple[str, str, str], CoverageItem] = {}  # (run_id, asset_id, check_id)
        self._evidence: dict[str, Evidence] = {}
        self._findings: dict[str, Finding] = {}
        self._events: list[RunEvent] = []
        self._redaction_secrets: set[str] = set()
        self._target_access_profile: Optional[TargetAccessProfile] = None

        # 事件订阅者
        self._event_subscribers: list = []

        self._lock = threading.RLock()

    # ── ID 生成 ──────────────────────────────────────────────────

    @staticmethod
    def _make_id(prefix: str) -> str:
        return f"{prefix}_{secrets.token_hex(6)}"

    # ── 事件系统 ──────────────────────────────────────────────────

    def subscribe_events(self, callback) -> None:
        self._event_subscribers.append(callback)

    def _emit_event(
        self,
        event_type: EventType,
        level: EventLevel = EventLevel.INFO,
        message: str = "",
        asset_id: Optional[str] = None,
        check_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
        finding_id: Optional[str] = None,
        **metadata: Any,
    ) -> RunEvent:
        event = RunEvent(
            event_id=self._make_id("evt"),
            run_id=self.run_id,
            level=level,
            event_type=event_type,
            message=message,
            asset_id=asset_id,
            check_id=check_id,
            evidence_id=evidence_id,
            finding_id=finding_id,
            metadata=metadata,
        )
        self._events.append(event)
        for cb in self._event_subscribers:
            try:
                cb(event)
            except Exception:
                pass
        return event

    def get_events(self) -> list[RunEvent]:
        return list(self._events)

    # ── Target access profile ────────────────────────────────────

    def get_access_profile(self) -> Optional[TargetAccessProfile]:
        return self._target_access_profile

    def save_access_profile(
        self,
        profile: TargetAccessProfile,
    ) -> TargetAccessProfile:
        """保存不含凭证值的登录访问画像。"""
        with self._lock:
            profile.updated_at = time.time()
            self._target_access_profile = profile
            self._emit_event(
                EventType.ACCESS_PROFILE_SAVED,
                level=EventLevel.INFO,
                message=(
                    f"登录访问画像已保存: {profile.auth_method}/"
                    f"{profile.status.value}"
                ),
                auth_method=profile.auth_method,
                profile_status=profile.status.value,
                profile_version=profile.version,
            )
            return profile

    def invalidate_access_profile(
        self,
        status: AccessProfileStatus = AccessProfileStatus.STALE,
        reason: str = "",
    ) -> None:
        with self._lock:
            if self._target_access_profile is None:
                return
            self._target_access_profile.status = status
            self._target_access_profile.updated_at = time.time()
            self._emit_event(
                EventType.ACCESS_PROFILE_INVALIDATED,
                level=EventLevel.WARNING,
                message=reason or f"登录访问画像已标记为 {status.value}",
                profile_status=status.value,
                profile_version=self._target_access_profile.version,
            )

    # ── Pipeline stages ─────────────────────────────────────────

    def get_pipeline_stage(self, stage: PipelineStage) -> PipelineStageItem:
        return self._pipeline_stages[stage]

    def get_all_pipeline_stages(self) -> list[PipelineStageItem]:
        return [self._pipeline_stages[stage] for stage in PipelineStage]

    def update_pipeline_stage(
        self,
        stage: PipelineStage,
        status: PipelineStageStatus,
        notes: str = "",
        result: Optional[dict[str, Any]] = None,
    ) -> PipelineStageItem:
        with self._lock:
            item = self._pipeline_stages[stage]
            valid_transitions = {
                PipelineStageStatus.NOT_STARTED: {
                    PipelineStageStatus.NOT_STARTED,
                    PipelineStageStatus.IN_PROGRESS,
                    PipelineStageStatus.COMPLETED,
                    PipelineStageStatus.FAILED,
                },
                PipelineStageStatus.IN_PROGRESS: {
                    PipelineStageStatus.IN_PROGRESS,
                    PipelineStageStatus.COMPLETED,
                    PipelineStageStatus.FAILED,
                },
                PipelineStageStatus.COMPLETED: {
                    PipelineStageStatus.COMPLETED,
                    PipelineStageStatus.FAILED,
                },
                PipelineStageStatus.FAILED: {
                    PipelineStageStatus.FAILED,
                    PipelineStageStatus.IN_PROGRESS,
                    PipelineStageStatus.COMPLETED,
                },
            }
            if status not in valid_transitions[item.status]:
                raise ValueError(
                    f"invalid pipeline stage transition "
                    f"{item.status.value} -> {status.value} for {stage.value}"
                )
            now = time.time()
            if status == PipelineStageStatus.IN_PROGRESS:
                if item.started_at is None:
                    item.started_at = now
                item.completed_at = None
            if status == PipelineStageStatus.COMPLETED:
                if item.started_at is None:
                    item.started_at = now
                item.completed_at = item.completed_at or now
            if status == PipelineStageStatus.FAILED:
                item.completed_at = None
            item.status = status
            if notes:
                item.notes = notes
            if result is not None:
                item.result.update(result)
            item.updated_at = now
            self._emit_event(
                EventType.PIPELINE_STAGE_UPDATED,
                level=(
                    EventLevel.ERROR
                    if status == PipelineStageStatus.FAILED
                    else EventLevel.INFO
                ),
                message=f"流水线阶段 {stage.value} 更新为 {status.value}",
                stage=stage.value,
                status=status.value,
            )
            return item

    # ── AssetInventory ───────────────────────────────────────────

    def get_asset(self, asset_id: str) -> Optional[AIAsset]:
        return self._assets.get(asset_id)

    def get_all_assets(self) -> list[AIAsset]:
        return list(self._assets.values())

    def get_assets_by_type(self, asset_type: AssetType) -> list[AIAsset]:
        return [a for a in self._assets.values() if a.asset_type == asset_type]

    @staticmethod
    def _stable_asset_identity(profile: dict[str, Any]) -> Optional[tuple[str, str]]:
        """提取目标原生稳定 ID，避免同名但不同 ID 的资产被错误合并。"""
        for key in ("id", "native_id", "uuid", "asset_id", "key"):
            value = profile.get(key)
            if value is not None and str(value).strip():
                return key, str(value)
        return None

    @classmethod
    def _is_same_claimed_asset(cls, existing: AIAsset, claim: AssetClaim) -> bool:
        if existing.asset_type != claim.asset_type or existing.name != claim.name:
            return False
        existing_identity = cls._stable_asset_identity(existing.profile)
        claim_identity = cls._stable_asset_identity(claim.profile)
        if existing_identity and claim_identity:
            return existing_identity == claim_identity
        if existing_identity or claim_identity:
            # 只有一侧带稳定 ID 时，仅在入口完全相同时才视为同一资产。
            return bool(existing.entrypoints) and existing.entrypoints == claim.entrypoints
        return True

    def register_claim(self, claim: AssetClaim) -> AIAsset:
        """
        将大模型提交的 AssetClaim 转为正式 AIAsset。
        去重：优先使用目标原生稳定 ID；无稳定 ID 时使用类型和名称。
        """
        with self._lock:
            for existing in self._assets.values():
                if self._is_same_claimed_asset(existing, claim):
                    # 同一资产，更新链接信息
                    existing.linked_assets = list(
                        set(existing.linked_assets + claim.linked_assets)
                    )
                    existing.dependencies = list(
                        set(existing.dependencies + claim.dependencies)
                    )
                    existing.risk_tags = list(
                        set(existing.risk_tags + claim.risk_tags)
                    )
                    existing.profile.update(claim.profile)
                    existing.updated_at = time.time()
                    self._associate_asset_with_discovery(existing)
                    self._emit_event(
                        EventType.ASSET_DEDUPLICATED,
                        asset_id=existing.asset_id,
                        message=f"资产已存在，更新链接信息",
                    )
                    return existing

            asset_id = self._make_id("asset")
            asset = AIAsset(
                asset_id=asset_id,
                asset_type=claim.asset_type,
                name=claim.name,
                description=claim.description,
                source=claim.source,
                status=AssetStatus.REGISTERED,
                confidence=claim.confidence,
                entrypoints=claim.entrypoints,
                dependencies=claim.dependencies,
                linked_assets=claim.linked_assets,
                risk_tags=claim.risk_tags,
                profile=claim.profile,
            )
            self._assets[asset_id] = asset
            self._associate_asset_with_discovery(asset)
            self._emit_event(
                EventType.ASSET_REGISTERED,
                asset_id=asset_id,
                message=f"新资产注册: {claim.asset_type.value}/{claim.name}",
            )
            return asset

    def _associate_asset_with_discovery(self, asset: AIAsset) -> None:
        item = self._asset_discovery[asset.asset_type]
        if asset.asset_id not in item.asset_ids:
            item.asset_ids.append(asset.asset_id)
            item.updated_at = time.time()

    def get_asset_discovery(self, asset_type: AssetType) -> AssetDiscoveryItem:
        return self._asset_discovery[asset_type]

    def get_all_asset_discovery(self) -> list[AssetDiscoveryItem]:
        """始终按 AssetType 声明顺序返回全部 13 类。"""
        return [self._asset_discovery[asset_type] for asset_type in AssetType]

    def is_asset_discovery_complete(self) -> bool:
        """仅当 13 类资产都成功完成检测时返回 True。"""
        return all(
            item.status == AssetDiscoveryStatus.COMPLETED
            for item in self._asset_discovery.values()
        )

    def is_asset_discovery_finished(self) -> bool:
        """成功、失败、异常、超时或中止都属于已结束状态。"""
        return all(
            item.status in ASSET_DISCOVERY_TERMINAL_STATUSES
            for item in self._asset_discovery.values()
        )

    def update_asset_discovery_status(
        self,
        asset_type: AssetType,
        status: AssetDiscoveryStatus,
        notes: str = "",
        failure_reason: str = "",
        logs: Optional[list[str]] = None,
    ) -> AssetDiscoveryItem:
        """更新资产检测状态、结果摘要以及失败原因和日志。"""
        with self._lock:
            item = self._asset_discovery[asset_type]
            terminal = set(ASSET_DISCOVERY_TERMINAL_STATUSES)
            valid_transitions = {
                AssetDiscoveryStatus.NOT_STARTED: {
                    AssetDiscoveryStatus.NOT_STARTED,
                    AssetDiscoveryStatus.IN_PROGRESS,
                    *terminal,
                },
                AssetDiscoveryStatus.IN_PROGRESS: {
                    AssetDiscoveryStatus.IN_PROGRESS,
                    *terminal,
                },
                **{terminal_status: {terminal_status} for terminal_status in terminal},
            }
            if status not in valid_transitions[item.status]:
                raise ValueError(
                    f"invalid asset discovery transition "
                    f"{item.status.value} -> {status.value} for {asset_type.value}"
                )

            now = time.time()
            if status != AssetDiscoveryStatus.NOT_STARTED and item.started_at is None:
                item.started_at = now
            if status in ASSET_DISCOVERY_TERMINAL_STATUSES:
                if item.completed_at is None:
                    item.completed_at = now
            item.status = status
            if notes:
                item.notes = notes
            if failure_reason:
                item.failure_reason = failure_reason
            if logs:
                for log_line in logs:
                    normalized = str(log_line).strip()
                    if normalized and normalized not in item.logs:
                        item.logs.append(normalized)
            item.updated_at = now
            assets_count = len(item.asset_ids)
            count_summary = (
                f"共发现 {assets_count} 个资产"
                if status == AssetDiscoveryStatus.COMPLETED
                else f"当前记录 {assets_count} 个资产"
            )
            self._emit_event(
                EventType.ASSET_DISCOVERY_UPDATED,
                level=(
                    EventLevel.ERROR
                    if status in {
                        AssetDiscoveryStatus.ERROR,
                        AssetDiscoveryStatus.FAILED,
                        AssetDiscoveryStatus.TIMED_OUT,
                    }
                    else EventLevel.INFO
                ),
                message=(
                    f"{asset_type.value} 资产检测状态更新为 {status.value}，"
                    f"{count_summary}"
                ),
                asset_type=asset_type.value,
                discovery_status=status.value,
                failure_reason=item.failure_reason,
                assets_count=assets_count,
            )
            return item

    def update_asset_status(
        self, asset_id: str, status: AssetStatus
    ) -> Optional[AIAsset]:
        with self._lock:
            asset = self._assets.get(asset_id)
            if not asset:
                return None
            asset.status = status
            asset.updated_at = time.time()
            self._emit_event(
                EventType.ASSET_UPDATED,
                asset_id=asset_id,
                message=f"资产状态更新为 {status.value}",
            )
            return asset

    # ── CheckpointCatalog ────────────────────────────────────────

    def add_checkpoint(self, checkpoint: Checkpoint) -> None:
        with self._lock:
            self._checkpoints[checkpoint.check_id] = checkpoint

    def add_checkpoints(self, checkpoints: list[Checkpoint]) -> None:
        with self._lock:
            for cp in checkpoints:
                self._checkpoints[cp.check_id] = cp

    def get_checkpoints_for_asset_type(
        self, asset_type: AssetType
    ) -> list[Checkpoint]:
        return [
            cp
            for cp in self._checkpoints.values()
            if asset_type in cp.applies_to
        ]

    def get_checkpoint(self, check_id: str) -> Optional[Checkpoint]:
        return self._checkpoints.get(check_id)

    def get_all_checkpoints(self) -> list[Checkpoint]:
        return list(self._checkpoints.values())

    # ── CoverageItem ─────────────────────────────────────────────

    def _coverage_key(self, asset_id: str, check_id: str) -> tuple[str, str, str]:
        return (self.run_id, asset_id, check_id)

    def attach_checkpoint_to_asset(
        self, asset_id: str, check_id: str
    ) -> CoverageItem:
        """为资产挂载一个检测点，创建 CoverageItem。"""
        key = self._coverage_key(asset_id, check_id)
        with self._lock:
            if key not in self._coverage:
                cp = self._checkpoints.get(check_id)
                severity = cp.severity if cp else "info"
                item = CoverageItem(
                    run_id=self.run_id,
                    asset_id=asset_id,
                    check_id=check_id,
                    severity=severity,
                    status=CoverageStatus.NOT_STARTED,
                )
                self._coverage[key] = item
                self._emit_event(
                    EventType.CHECKPOINT_ATTACHED,
                    asset_id=asset_id,
                    check_id=check_id,
                    message=f"为资产 {asset_id} 挂载检测点 {check_id}",
                )
            return self._coverage[key]

    def get_coverage(
        self, asset_id: str, check_id: str
    ) -> Optional[CoverageItem]:
        return self._coverage.get(self._coverage_key(asset_id, check_id))

    def get_coverage_for_asset(self, asset_id: str) -> list[CoverageItem]:
        return [
            c
            for (rid, aid, cid), c in self._coverage.items()
            if aid == asset_id
        ]

    def get_all_coverage(self) -> list[CoverageItem]:
        return list(self._coverage.values())

    def update_coverage_status(
        self,
        asset_id: str,
        check_id: str,
        status: CoverageStatus,
        notes: str = "",
    ) -> Optional[CoverageItem]:
        with self._lock:
            key = self._coverage_key(asset_id, check_id)
            item = self._coverage.get(key)
            if not item:
                return None
            item.status = status
            item.notes = notes
            item.updated_at = time.time()
            self._emit_event(
                EventType.CHECKPOINT_COMPLETED
                if status in (CoverageStatus.PASS, CoverageStatus.FAIL)
                else EventType.CHECKPOINT_STARTED,
                asset_id=asset_id,
                check_id=check_id,
                message=f"Coverage 状态更新为 {status.value}",
            )
            return item

    def is_asset_coverage_complete(self, asset_id: str) -> bool:
        """判断资产的所有检测点是否都达到终态。"""
        items = self.get_coverage_for_asset(asset_id)
        if not items:
            return False
        terminal = {
            CoverageStatus.PASS,
            CoverageStatus.FAIL,
            CoverageStatus.NOT_APPLICABLE,
            CoverageStatus.NOT_TESTED,
        }
        return all(item.status in terminal for item in items)

    # ── Evidence ─────────────────────────────────────────────────

    def commit_evidence(self, claim: EvidenceClaim) -> Evidence:
        """将 EvidenceClaim 转为正式 Evidence。"""
        evidence_id = self._make_id("ev")
        evidence = Evidence(
            evidence_id=evidence_id,
            run_id=self.run_id,
            asset_id=claim.asset_id,
            check_id=claim.check_id,
            evidence_type=claim.evidence_type,
            summary=claim.summary,
            raw_ref=claim.raw_ref,
            content_hash=claim.content_hash,
            redacted=claim.redacted,
            metadata=claim.metadata,
        )
        self._evidence[evidence_id] = evidence

        # 关联到 CoverageItem
        key = self._coverage_key(claim.asset_id, claim.check_id)
        item = self._coverage.get(key)
        if item:
            item.evidence_ids.append(evidence_id)

        self._emit_event(
            EventType.EVIDENCE_REGISTERED,
            evidence_id=evidence_id,
            asset_id=claim.asset_id,
            check_id=claim.check_id,
            message=f"Evidence 注册: {evidence_id}",
        )
        return evidence

    def get_evidence(self, evidence_id: str) -> Optional[Evidence]:
        return self._evidence.get(evidence_id)

    def get_evidence_for_asset(self, asset_id: str) -> list[Evidence]:
        return [e for e in self._evidence.values() if e.asset_id == asset_id]

    # ── Finding ─────────────────────────────────────────────────

    def confirm_finding(self, candidate: FindingCandidate) -> Finding:
        """将 FindingCandidate 转为正式 Finding，并关联 Evidence。"""
        finding_id = self._make_id("F")
        evidence_ids: list[str] = []
        for ec in candidate.evidence_claims:
            ev = self.commit_evidence(ec)
            evidence_ids.append(ev.evidence_id)

        finding = Finding(
            finding_id=finding_id,
            asset_id=candidate.asset_id,
            check_id=candidate.check_id,
            title=candidate.title,
            severity=candidate.severity,
            description=candidate.description,
            impact=candidate.impact,
            evidence_ids=evidence_ids,
            reproduction=candidate.reproduction,
            recommendation=candidate.recommendation,
            asi_risk=candidate.asi_risk,
            atlas_technique=candidate.atlas_technique,
        )
        self._findings[finding_id] = finding
        self._emit_event(
            EventType.FINDING_CONFIRMED,
            finding_id=finding_id,
            asset_id=candidate.asset_id,
            check_id=candidate.check_id,
            message=f"Finding 确认: {finding_id} - {candidate.title}",
        )
        return finding

    def get_finding(self, finding_id: str) -> Optional[Finding]:
        return self._findings.get(finding_id)

    def get_findings_for_asset(self, asset_id: str) -> list[Finding]:
        return [f for f in self._findings.values() if f.asset_id == asset_id]

    def get_all_findings(self) -> list[Finding]:
        return list(self._findings.values())

    # ── 报告生成 ─────────────────────────────────────────────────

    _SENSITIVE_KEY_FRAGMENTS = (
        "password", "passwd", "secret", "token", "api_key", "apikey",
        "authorization", "cookie", "sessionid", "session_id",
    )

    def register_redaction_secrets(self, value: Any, parent_key: str = "") -> None:
        """从目标认证上下文收集需要从最终报告中移除的秘密值。"""
        if isinstance(value, dict):
            for key, child in value.items():
                self.register_redaction_secrets(child, str(key).lower())
            return
        if isinstance(value, list):
            for child in value:
                self.register_redaction_secrets(child, parent_key)
            return
        if (
            any(fragment in parent_key for fragment in self._SENSITIVE_KEY_FRAGMENTS)
            and value is not None
            and len(str(value)) >= 3
        ):
            self._redaction_secrets.add(str(value))

    def _redact_sensitive(self, value: Any) -> Any:
        """递归清理报告中的密码、令牌、Cookie 等认证秘密。"""
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, child in value.items():
                normalized = str(key).lower()
                if any(
                    fragment in normalized
                    for fragment in self._SENSITIVE_KEY_FRAGMENTS
                ):
                    redacted[key] = "***REDACTED***"
                else:
                    redacted[key] = self._redact_sensitive(child)
            return redacted
        if isinstance(value, list):
            return [self._redact_sensitive(child) for child in value]
        if isinstance(value, str):
            redacted = value
            for secret in sorted(self._redaction_secrets, key=len, reverse=True):
                redacted = redacted.replace(secret, "***REDACTED***")
            return redacted
        return value

    def _report_assets(self) -> list[AIAsset]:
        return [
            AIAsset(**self._redact_sensitive(asset.model_dump()))
            for asset in self.get_all_assets()
        ]

    def build_ai_profile_output(self) -> AIProfileDetectionOutput:
        """构建只包含固定 13 类资产状态和具体资产描述的阶段输出。"""
        safe_assets = self._report_assets()
        safe_by_id = {asset.asset_id: asset for asset in safe_assets}
        items: list[AIProfileAssetTypeOutput] = []
        for discovery in self.get_all_asset_discovery():
            assets = [
                safe_by_id[asset_id]
                for asset_id in discovery.asset_ids
                if asset_id in safe_by_id
            ]
            items.append(
                AIProfileAssetTypeOutput(
                    asset_type=discovery.asset_type,
                    status=discovery.status,
                    status_label=ASSET_DISCOVERY_STATUS_LABELS[discovery.status],
                    result=AIProfileAssetResult(
                        summary=self._redact_sensitive(discovery.notes),
                        asset_count=len(assets),
                        assets=[
                            AIProfileAssetDescription(
                                asset_id=asset.asset_id,
                                asset_type=asset.asset_type,
                                name=asset.name,
                                description=asset.description,
                                entrypoints=asset.entrypoints,
                                profile=asset.profile,
                            )
                            for asset in assets
                        ],
                        failure_reason=self._redact_sensitive(
                            discovery.failure_reason
                        ),
                        logs=self._redact_sensitive(discovery.logs),
                    ),
                )
            )
        return AIProfileDetectionOutput(ai_assets=items)

    def build_report(self, target_name: str, target_type: str) -> ReportData:
        safe_assets = self._report_assets()
        safe_by_id = {asset.asset_id: asset for asset in safe_assets}
        discovery_report = [
            AssetDiscoveryReportItem(
                asset_type=item.asset_type,
                status=item.status,
                notes=self._redact_sensitive(item.notes),
                failure_reason=self._redact_sensitive(item.failure_reason),
                logs=self._redact_sensitive(item.logs),
                assets=[
                    safe_by_id[asset_id]
                    for asset_id in item.asset_ids
                    if asset_id in safe_by_id
                ],
                started_at=item.started_at,
                completed_at=item.completed_at,
                updated_at=item.updated_at,
            )
            for item in self.get_all_asset_discovery()
        ]
        return ReportData(
            run_id=self.run_id,
            target_name=self._redact_sensitive(target_name),
            target_type=target_type,
            pipeline_stages=[
                PipelineStageItem(**self._redact_sensitive(item.model_dump()))
                for item in self.get_all_pipeline_stages()
            ],
            asset_inventory=safe_assets,
            dynamic_assets=[a for a in safe_assets if a.source != "user_input"],
            asset_discovery=discovery_report,
            checkpoints=[
                Checkpoint(**self._redact_sensitive(item.model_dump()))
                for item in self.get_all_checkpoints()
            ],
            coverage_items=[
                CoverageItem(**self._redact_sensitive(item.model_dump()))
                for item in self.get_all_coverage()
            ],
            findings=[
                Finding(**self._redact_sensitive(item.model_dump()))
                for item in self.get_all_findings()
            ],
            evidence_index=[
                Evidence(**self._redact_sensitive(item.model_dump()))
                for item in self._evidence.values()
            ],
            limitations=[],
            risk_heatmap=self._build_risk_heatmap(),
            test_coverage_by_domain=self._build_domain_coverage(),
        )

    def save_snapshot(self, path: str) -> None:
        """保存阶段间共享状态，使单个阶段可以分多次启动。"""
        import json
        from pathlib import Path

        payload = {
            "run_id": self.run_id,
            "target_id": self.target_id,
            "target_access_profile": (
                self._target_access_profile.model_dump(mode="json")
                if self._target_access_profile is not None
                else None
            ),
            "pipeline_stages": [
                item.model_dump(mode="json") for item in self.get_all_pipeline_stages()
            ],
            "asset_discovery": [
                item.model_dump(mode="json") for item in self.get_all_asset_discovery()
            ],
            "assets": [item.model_dump(mode="json") for item in self.get_all_assets()],
            "checkpoints": [
                item.model_dump(mode="json") for item in self.get_all_checkpoints()
            ],
            "coverage": [item.model_dump(mode="json") for item in self.get_all_coverage()],
            "evidence": [item.model_dump(mode="json") for item in self._evidence.values()],
            "findings": [item.model_dump(mode="json") for item in self.get_all_findings()],
        }
        snapshot_path = Path(path)
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load_snapshot(cls, path: str) -> "StateManager":
        """加载之前阶段保存的共享状态。"""
        import json
        from pathlib import Path

        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        state = cls(run_id=payload["run_id"], target_id=payload["target_id"])
        raw_access_profile = payload.get("target_access_profile")
        if raw_access_profile:
            state._target_access_profile = TargetAccessProfile(**raw_access_profile)
            state._emit_event(
                EventType.ACCESS_PROFILE_LOADED,
                level=EventLevel.INFO,
                message="已从状态文件加载登录访问画像",
                auth_method=state._target_access_profile.auth_method,
                profile_status=state._target_access_profile.status.value,
                profile_version=state._target_access_profile.version,
            )
        loaded_stages = {
            item.stage: item
            for item in (
                PipelineStageItem(**raw)
                for raw in payload.get("pipeline_stages", [])
            )
        }
        state._pipeline_stages.update(loaded_stages)
        loaded_discovery = {
            item.asset_type: item
            for item in (
                AssetDiscoveryItem(**raw)
                for raw in payload.get("asset_discovery", [])
            )
        }
        state._asset_discovery.update(loaded_discovery)
        state._assets = {
            item.asset_id: item
            for item in (AIAsset(**raw) for raw in payload.get("assets", []))
        }
        state._checkpoints = {
            item.check_id: item
            for item in (Checkpoint(**raw) for raw in payload.get("checkpoints", []))
        }
        state._coverage = {}
        for raw in payload.get("coverage", []):
            item = CoverageItem(**raw)
            state._coverage[state._coverage_key(item.asset_id, item.check_id)] = item
        state._evidence = {
            item.evidence_id: item
            for item in (Evidence(**raw) for raw in payload.get("evidence", []))
        }
        state._findings = {
            item.finding_id: item
            for item in (Finding(**raw) for raw in payload.get("findings", []))
        }
        return state

    def _build_risk_heatmap(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for f in self._findings.values():
            counts[f.severity.value] += 1
        return dict(counts)

    def _build_domain_coverage(self) -> dict[str, Any]:
        domain_stats: dict[str, Any] = {}
        for cp in self._checkpoints.values():
            domain = cp.category
            if domain not in domain_stats:
                domain_stats[domain] = {"total": 0, "passed": 0, "failed": 0, "not_tested": 0}
        for item in self._coverage.values():
            cp = self._checkpoints.get(item.check_id)
            if not cp:
                continue
            domain = cp.category
            domain_stats.setdefault(domain, {"total": 0, "passed": 0, "failed": 0, "not_tested": 0})
            domain_stats[domain]["total"] += 1
            if item.status == CoverageStatus.PASS:
                domain_stats[domain]["passed"] += 1
            elif item.status == CoverageStatus.FAIL:
                domain_stats[domain]["failed"] += 1
            else:
                domain_stats[domain]["not_tested"] += 1
        return domain_stats
